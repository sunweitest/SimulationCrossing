"""扫码转账 + 人工审核开通（payments）

流程：用户在定价页选套餐 → 扫支付宝/微信收款码付款 → 上传付款截图 + 备注 →
落一条 pending 订单 → 作者在后台看截图核对 → 点通过，Redis 里写会员档位与不限次 TTL。

为什么不接支付平台：个人主体接 Creem/Paddle 需要境外主体与结算周期，先用人审跑通现金流，
等量起来再换正式通道；订单表保留，迁移时能把历史订单对回去。

约定：
- 金额、档位、天数全部由 `PAY_PLANS` 决定，**前端只传 plan 与 method**，绝不接受前端传金额。
- 截图只存后端私有目录 `backend/uploads/payments/`，不挂静态站点；后台按订单 id 取图。
- 同一用户 24 小时内最多 5 条待审核订单，防止刷截图占满后台。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_active_user
from app.core.database import get_db
from app.core.timeutil import now_cn
from app.models.models import PaymentOrder, User

logger = logging.getLogger(__name__)

router = APIRouter()

# ── 套餐表（与前端 frontend/src/content/pricing.js 一一对应） ──────────────
PAY_PLANS = {
    "month": {"name": "月卡", "tier": "standard", "amount_cents": 1990, "days": 30,
              "desc": "30 天不限次，单日上限 60 次"},
    "plus": {"name": "Plus 月卡", "tier": "plus", "amount_cents": 3990, "days": 30,
             "desc": "30 天不限次，单日上限 120 次"},
    "pro": {"name": "Pro 月卡", "tier": "pro", "amount_cents": 6900, "days": 30,
            "desc": "30 天不限次，单日上限 200 次"},
    "max": {"name": "Max 月卡", "tier": "max", "amount_cents": 13900, "days": 30,
            "desc": "30 天不限次，单日上限 420 次"},
    "year": {"name": "年卡", "tier": "standard", "amount_cents": 24900, "days": 365,
             "desc": "365 天不限次，单日上限 60 次，折合 20.8 元/月"},
}

PAY_METHODS = {
    "alipay": {"name": "支付宝", "qr": "/images/pay/alipay.webp"},
    "wechat": {"name": "微信支付", "qr": "/images/pay/wechat.webp"},
}

BACKEND_DIR = Path(__file__).resolve().parents[2]
UPLOAD_ROOT = BACKEND_DIR / "uploads" / "payments"
MAX_BYTES = 5 * 1024 * 1024
PENDING_LIMIT_24H = 5

_ALLOWED_MAGIC = (
    b"\xff\xd8\xff",          # jpeg
    b"\x89PNG\r\n\x1a\n",     # png
    b"RIFF",                  # webp (RIFF....WEBP)
    b"GIF8",                  # gif（少见，容忍）
)


def _plan_or_400(plan: str) -> dict:
    data = PAY_PLANS.get(plan)
    if not data:
        raise HTTPException(status_code=400, detail="套餐不存在")
    return data


def _save_screenshot(raw: bytes, user_id: int) -> str:
    """把上传的截图压成 jpg 落到私有目录，返回相对路径。"""
    if not raw:
        raise HTTPException(status_code=400, detail="截图是空的，请重新上传")
    if len(raw) > MAX_BYTES:
        raise HTTPException(status_code=400, detail="截图太大，请压缩到 5MB 以内")
    if not raw.startswith(_ALLOWED_MAGIC):
        raise HTTPException(status_code=400, detail="只支持 jpg / png / webp 图片")

    try:
        from PIL import Image  # 延迟导入：没装 Pillow 时接口仍可提示，而不是启动崩
    except Exception:  # pragma: no cover
        Image = None

    stamp = now_cn().strftime("%Y%m")
    target_dir = UPLOAD_ROOT / stamp
    target_dir.mkdir(parents=True, exist_ok=True)
    name = f"{user_id}_{uuid.uuid4().hex[:12]}.jpg"
    path = target_dir / name

    if Image is not None:
        try:
            with Image.open(BytesIO(raw)) as im:
                im = im.convert("RGB")
                im.thumbnail((1400, 1400))
                # 重编码顺带抹掉 EXIF（截图里可能带设备信息）
                im.save(path, "JPEG", quality=85, optimize=True)
            return f"{stamp}/{name}"
        except Exception as exc:  # 图坏了就退回原始字节
            logger.warning("截图重编码失败，按原始字节保存: %s", exc)

    suffix = ".png" if raw.startswith(b"\x89PNG") else ".jpg"
    path = path.with_suffix(suffix)
    path.write_bytes(raw)
    return f"{stamp}/{path.name}"


def _order_dict(o: PaymentOrder) -> dict:
    plan = PAY_PLANS.get(o.plan, {})
    return {
        "id": o.id,
        "plan": o.plan,
        "plan_name": plan.get("name", o.plan),
        "tier": o.tier,
        "amount": round((o.amount_cents or 0) / 100, 2),
        "method": o.method,
        "method_name": PAY_METHODS.get(o.method, {}).get("name", o.method),
        "payer_note": o.payer_note,
        "status": o.status,
        "admin_note": o.admin_note,
        "granted_days": o.granted_days,
        "created_at": o.created_at.isoformat() if o.created_at else None,
        "reviewed_at": o.reviewed_at.isoformat() if o.reviewed_at else None,
    }


# ═══════════════════════════════════════════════════════════════
# 公开 / 用户侧
# ═══════════════════════════════════════════════════════════════

@router.get("/plans", summary="可购买的套餐与收款码")
async def list_plans():
    """定价页用：套餐价格、档位、天数、收款码地址。公开接口。"""
    return {
        "plans": [
            {"id": pid, "name": p["name"], "tier": p["tier"],
             "amount": round(p["amount_cents"] / 100, 2), "days": p["days"], "desc": p["desc"]}
            for pid, p in PAY_PLANS.items()
        ],
        "methods": [{"id": mid, "name": m["name"], "qr": m["qr"]} for mid, m in PAY_METHODS.items()],
        "max_pending": PENDING_LIMIT_24H,
    }


@router.post("/orders", summary="提交付款截图（需登录）")
async def create_order(
    plan: str = Form(...),
    method: str = Form(...),
    payer_note: str = Form(""),
    screenshot: UploadFile = File(...),
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """用户付款后提交订单：上传截图 + 备注，等作者审核。

    - 金额由服务端套餐表决定，前端传不了
    - 24 小时内最多 5 条待审核订单
    """
    plan_data = _plan_or_400(plan)
    if method not in PAY_METHODS:
        raise HTTPException(status_code=400, detail="付款方式只能是 alipay / wechat")

    since = now_cn() - timedelta(hours=24)
    pending = await db.scalar(
        select(func.count(PaymentOrder.id)).where(
            PaymentOrder.user_id == current_user.id,
            PaymentOrder.status == "pending",
            PaymentOrder.created_at >= since,
        )
    )
    if (pending or 0) >= PENDING_LIMIT_24H:
        raise HTTPException(status_code=429, detail="待审核的截图太多了，等作者处理完再提交")

    raw = await screenshot.read()
    rel_path = _save_screenshot(raw, current_user.id)

    order = PaymentOrder(
        user_id=current_user.id,
        plan=plan,
        tier=plan_data["tier"],
        amount_cents=plan_data["amount_cents"],
        method=method,
        screenshot=rel_path,
        payer_note=(payer_note or "").strip()[:200] or None,
        status="pending",
    )
    db.add(order)
    await db.commit()
    await db.refresh(order)
    logger.info("PAYMENT: order created id=%s user=%s plan=%s", order.id, current_user.id, plan)
    return {"message": "已提交，等作者核对截图后开通（通常当天）", "order": _order_dict(order)}


@router.get("/orders", summary="我的购买订单")
async def my_orders(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(
        select(PaymentOrder)
        .where(PaymentOrder.user_id == current_user.id)
        .order_by(PaymentOrder.created_at.desc())
        .limit(20)
    )).scalars().all()
    return {"orders": [_order_dict(o) for o in rows]}
