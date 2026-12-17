"""管理后台 API

提供用户查询、追加次数、包月不限次数等功能。
使用 Redis 存储额外配额和包月标记。

新增：小说/时间节点/预设角色 CRUD 管理。
新增：角色批量导入（xlsx 模板下载/上传）。
"""
import logging
import io
from fastapi import APIRouter, Depends, HTTPException, Header, status, Query, UploadFile, File
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from app.core.database import get_db
from app.core.config import settings
from app.core.timeutil import now_cn
from app.services.quota import resolve_tier, tier_cap, user_tier_key, grant_tier  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402

from app.models.models import User, GameSession, PresetCharacter, CharacterTimeline, NovelConfig, TimelineConfig, PaymentOrder, SceneHistory, CustomWorld, WorldReview
from app.schemas.schemas import (
    NovelCreate, NovelUpdate, NovelResponse,
    TimelineCreate, TimelineUpdate, TimelineResponse,
    PresetCharacterAdminCreate, PresetCharacterAdminUpdate, PresetCharacterAdminResponse,
    TimelineEntrySchema,
)
from datetime import date, datetime, time as dtime, timedelta
from sqlalchemy import text
from typing import Optional
import redis.asyncio as redis

try:
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    HAS_OPENPYXL = True
except ImportError:
    HAS_OPENPYXL = False

logger = logging.getLogger("admin_api")

router = APIRouter(prefix="/api/admin", tags=["管理后台"])

_redis: redis.Redis = None


def _get_redis():
    global _redis
    if _redis is None:
        _redis = redis.Redis(
            host=settings.REDIS_HOST,
            port=settings.REDIS_PORT,
            db=settings.REDIS_DB,
            decode_responses=True,
        )
    return _redis


async def _verify_admin(x_admin_key: str = Header(...)):
    """验证管理后台密钥
    """
    if x_admin_key != settings.ADMIN_KEY:
        raise HTTPException(status_code=403, detail="无效的管理密钥")
    return True


def _extra_quota_key(user_id: int) -> str:
    return f"rate_limit:user:{user_id}:extra"


def _unlimited_key(user_id: int) -> str:
    """包月不限次数标记，30 天过期
    """
    return f"rate_limit:user:{user_id}:unlimited"


# ── 用户查询 ──────────────────────────────────────────────

@router.get("/lookup", summary="按邮箱/手机号查用户")
async def lookup_user(
    q: str,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    管理后台：精确查找用户及其配额状态。

    - **权限**：`X-Admin-Key` 头必须与 `ADMIN_KEY` 一致
    - **参数**：`q` 邮箱或手机号
    - **错误**：`401` 管理密钥错误；`404` 用户不存在
    """
    result = await db.execute(
        select(User).where((User.email == q) | (User.phone == q))
    )
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(status_code=404, detail="未找到该用户")

    r = _get_redis()

    # 查询当前额外配额和包月状态
    extra = await r.get(_extra_quota_key(user.id)) or "0"
    unlimited_key = _unlimited_key(user.id)
    unlimited_ttl = await r.ttl(unlimited_key)

    return {
        "id": user.id,
        "email": user.email,
        "phone": user.phone,
        "is_active": user.is_active,
        "created_at": user.created_at.isoformat(),
        "extra_quota": int(extra),
        "is_unlimited": unlimited_ttl > 0,
        "unlimited_days_left": max(0, unlimited_ttl // 86400) if unlimited_ttl > 0 else 0,
    }


# ── 用户列表 ──────────────────────────────────────────────

@router.get("/users", summary="用户列表")
async def list_users(
    q: Optional[str] = Query(None, description="按昵称/邮箱/手机号模糊搜索"),
    sort: Optional[str] = Query(None, description="sessions_asc / sessions_desc（按会话数排序）"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    分页 + 关键字过滤的用户列表。

    - **权限**：`X-Admin-Key`
    - **参数**：`page`（默认 1）、`size`（默认 20）、`q` 模糊匹配邮箱/手机号
    - **返回**：用户列表（含额外次数、包月不限、会话数）与总数
    """
    cond = None
    if q and q.strip():
        kw = f"%{q.strip()}%"
        cond = (User.email.ilike(kw)) | (User.phone.ilike(kw)) | (User.nickname.ilike(kw))

    count_stmt = select(func.count(User.id))
    if cond is not None:
        count_stmt = count_stmt.where(cond)
    total = (await db.execute(count_stmt)).scalar() or 0

    # 会话数排序要用相关子查询，才能在分页前排出全库顺序
    sess_count = (
        select(func.count(GameSession.id))
        .where(GameSession.user_id == User.id)
        .correlate(User)
        .scalar_subquery()
    )
    if sort == "sessions_asc":
        order = (sess_count.asc(), User.id.desc())
    elif sort == "sessions_desc":
        order = (sess_count.desc(), User.id.desc())
    else:
        order = (User.id.desc(),)

    list_stmt = select(User).order_by(*order)
    if cond is not None:
        list_stmt = list_stmt.where(cond)
    list_stmt = list_stmt.offset((page - 1) * page_size).limit(page_size)
    users = (await db.execute(list_stmt)).scalars().all()

    # 本页用户的会话数，一次分组查询搞定
    session_counts: dict = {}
    ids = [u.id for u in users]
    if ids:
        rows = await db.execute(
            select(GameSession.user_id, func.count(GameSession.id))
            .where(GameSession.user_id.in_(ids))
            .group_by(GameSession.user_id)
        )
        session_counts = {uid: cnt for uid, cnt in rows.all()}

    r = _get_redis()
    items = []
    for u in users:
        try:
            extra = int(await r.get(_extra_quota_key(u.id)) or 0)
        except (TypeError, ValueError):
            extra = 0
        ttl = await r.ttl(_unlimited_key(u.id))
        tier = await resolve_tier(r, u.id) if ttl > 0 else ""
        items.append({
            "id": u.id,
            "email": u.email,
            "phone": u.phone,
            "nickname": u.nickname,
            "banned": not bool(u.is_active),
            "ban_reason": u.ban_reason,
            "banned_at": u.banned_at.isoformat() if u.banned_at else None,
            "is_active": u.is_active,
            "created_at": u.created_at.isoformat() if u.created_at else None,
            "extra_quota": extra,
            "is_unlimited": ttl > 0,
            "unlimited_days_left": max(0, ttl // 86400) if ttl > 0 else 0,
            "tier": tier or None,
            "daily_cap": tier_cap(tier) if tier else None,
            "session_count": session_counts.get(u.id, 0),
        })

    return {"total": total, "page": page, "page_size": page_size, "items": items}


@router.post("/ban", summary="封禁用户")
async def ban_user(
    user_id: int = Query(..., description="用户 ID"),
    reason: str = Query("manual", description="封禁原因（不填则记为 manual）"),
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """后台封禁：禁止登录与行动，前端会提示联系作者 QQ 申诉。"""
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    from datetime import datetime
    user.is_active = False
    user.banned_at = datetime.now()
    user.ban_reason = (reason or "manual")[:200]
    await db.commit()
    return {"ok": True, "user_id": user_id, "banned": True, "reason": user.ban_reason}


@router.post("/unban", summary="解封用户")
async def unban_user(
    user_id: int = Query(..., description="用户 ID"),
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    user.is_active = True
    user.banned_at = None
    user.ban_reason = None
    await db.commit()
    return {"ok": True, "user_id": user_id, "banned": False}


# ── 追加次数 ──────────────────────────────────────────────

@router.post("/add-quota", summary="追加次数")
async def add_quota(
    user_id: int,
    amount: int,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    给用户增加额外可用次数（Redis 计数，按月失效）。

    - **权限**：`X-Admin-Key`
    - **请求体**：`identifier`、`count`
    - **错误**：`404` 用户不存在
    """
    if amount <= 0:
        raise HTTPException(status_code=400, detail="次数必须大于0")

    # 确认用户存在
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    r = _get_redis()
    key = _extra_quota_key(user_id)
    new_total = await r.incrby(key, amount)
    # 额外配额 30 天过期
    await r.expire(key, 86400 * 30)
    # 清除当天的计数缓存，让用户立即生效
    today_key = f"rate_limit:user:{user_id}:{date.today()}"
    await r.delete(today_key)

    logger.info("ADMIN: add_quota user=%s amount=%d total_extra=%d", user_id, amount, new_total)

    return {
        "message": f"已为用户 {user.email or user.phone} 追加 {amount} 次",
        "extra_quota": new_total,
    }


# ── 包月不限次数 ──────────────────────────────────────────

TIER_LABELS = {"standard": "标准会员（月卡/年卡）", "plus": "Plus 会员", "pro": "Pro 会员", "max": "Max 会员"}
TIER_KEYS = ("plus", "pro", "max")


@router.post("/set-tier", summary="开通/升级会员档位")
async def set_user_tier(
    user_id: int,
    tier: str = "standard",
    days: int = 30,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """给用户开通或升级会员：standard / plus / pro / max。

    会清掉其它档位标记，避免 plus + max 同时存在导致额度计算混乱。
    """
    if tier not in TIER_LABELS:
        raise HTTPException(status_code=400, detail="tier 只能是 standard / plus / pro / max")
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    r = _get_redis()
    days = await grant_tier(r, user_id, tier, days)

    logger.info("ADMIN: set_tier user=%s tier=%s days=%s", user_id, tier, days)
    return {
        "message": f"已为 {user.email or user.phone} 开通 {TIER_LABELS[tier]} {days} 天（单日上限 {tier_cap(tier)} 次）",
        "tier": tier,
        "daily_cap": tier_cap(tier),
        "days_left": days,
    }


@router.delete("/set-tier", summary="取消会员（含所有档位）")
async def cancel_user_tier(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    r = _get_redis()
    for key in TIER_KEYS:
        await r.delete(user_tier_key(user_id, key))
    await r.delete(_unlimited_key(user_id))
    logger.info("ADMIN: cancel_tier user=%s", user_id)
    return {"message": f"已取消 {user.email or user.phone} 的会员"}


@router.post("/monthly-unlimited", summary="开通本月不限次")
async def set_monthly_unlimited(
    user_id: int,
    days: int = 30,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    给用户标记本月不限次数。

    - **权限**：`X-Admin-Key`
    - **请求体**：`identifier`
    """
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    r = _get_redis()
    key = _unlimited_key(user_id)

    # 30 天月卡 / 365 天年卡，都走同一个标记
    days = max(1, min(int(days), 400))
    ttl = days * 86400

    await r.set(key, "1", ex=ttl)
    # 清除当天的计数缓存
    today_key = f"rate_limit:user:{user_id}:{date.today()}"
    await r.delete(today_key)

    logger.info("ADMIN: unlimited user=%s days=%s", user_id, days)

    return {
        "message": f"已为用户 {user.email or user.phone} 开通 {days} 天不限次数",
        "days_left": days,
    }


@router.delete("/monthly-unlimited", summary="取消本月不限次")
async def cancel_monthly_unlimited(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    取消用户的本月不限次数标记。

    - **权限**：`X-Admin-Key`
    - **参数**：`identifier` 查询参数
    """
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    r = _get_redis()
    key = _unlimited_key(user_id)
    await r.delete(key)

    logger.info("ADMIN: cancel_unlimited user=%s", user_id)

    return {"message": f"已取消用户 {user.email or user.phone} 的本月不限次数"}


# ═══════════════════════════════════════════════════════════════
# 小说/历史背景 CRUD
# ═══════════════════════════════════════════════════════════════

@router.get("/novels", response_model=list[NovelResponse], summary="小说列表")
async def list_novels(db: AsyncSession = Depends(get_db), _: bool = Depends(_verify_admin)):
    """
    管理后台的世界列表。

    - **权限**：`X-Admin-Key`
    - **返回**：`NovelResponse[]`（含时间节点）
    """
    result = await db.execute(
        select(NovelConfig)
        .options(selectinload(NovelConfig.timelines))
        .order_by(NovelConfig.sort_order, NovelConfig.id)
    )
    novels = result.scalars().all()
    return [
        NovelResponse(
            id=n.id,
            name=n.name,
            description=n.description,
            sort_order=n.sort_order, is_active=n.is_active,
            timeline_count=len(n.timelines) if n.timelines else 0,
            character_count=0,
            created_at=n.created_at,
        )
        for n in novels
    ]


@router.post("/novels", response_model=NovelResponse, status_code=201, summary="新建小说")
async def create_novel(
    data: NovelCreate,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    新增一个世界。

    - **权限**：`X-Admin-Key`
    - **返回**：`201` + `NovelResponse`
    - **错误**：`400` 同名世界已存在
    - **注意**：线上内容以 `content/worlds/*.json` 为准，后台改动会被下次导入覆盖
    """
    existing = await db.execute(select(NovelConfig).where(NovelConfig.name == data.name))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="该小说名称已存在")
    novel = NovelConfig(name=data.name, description=data.description, sort_order=data.sort_order)
    db.add(novel)
    await db.commit()
    await db.refresh(novel)
    return NovelResponse(
        id=novel.id, name=novel.name, description=novel.description,
        sort_order=novel.sort_order, is_active=novel.is_active, timeline_count=0, character_count=0, created_at=novel.created_at,
    )


@router.get("/novels/{novel_id}", response_model=NovelResponse, summary="小说详情")
async def get_novel(
    novel_id: int,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    按 id 取世界及其时间节点。

    - **权限**：`X-Admin-Key`；`404` 不存在
    """
    result = await db.execute(
        select(NovelConfig).options(selectinload(NovelConfig.timelines)).where(NovelConfig.id == novel_id)
    )
    novel = result.scalar_one_or_none()
    if not novel:
        raise HTTPException(status_code=404, detail="小说不存在")
    return NovelResponse(
        id=novel.id, name=novel.name, description=novel.description,
        sort_order=novel.sort_order, is_active=novel.is_active,
        timeline_count=len(novel.timelines) if novel.timelines else 0,
        character_count=0,
        created_at=novel.created_at,
    )


@router.put("/novels/{novel_id}", response_model=NovelResponse, summary="更新小说")
async def update_novel(
    novel_id: int,
    data: NovelUpdate,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    修改世界名称/描述/排序/封面。

    - **权限**：`X-Admin-Key`；`404` 不存在
    """
    result = await db.execute(
        select(NovelConfig).options(selectinload(NovelConfig.timelines)).where(NovelConfig.id == novel_id)
    )
    novel = result.scalar_one_or_none()
    if not novel:
        raise HTTPException(status_code=404, detail="小说不存在")
    if data.name is not None:
        novel.name = data.name
    if data.description is not None:
        novel.description = data.description
    if data.sort_order is not None:
        novel.sort_order = data.sort_order
    if data.is_active is not None:
        novel.is_active = data.is_active
    await db.commit()
    await db.refresh(novel)
    return NovelResponse(
        id=novel.id, name=novel.name, description=novel.description,
        sort_order=novel.sort_order, is_active=novel.is_active,
        timeline_count=len(novel.timelines) if novel.timelines else 0,
        character_count=0,
        created_at=novel.created_at,
    )


@router.delete("/novels/{novel_id}", summary="删除小说")
async def delete_novel(
    novel_id: int,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    删除世界，级联删除其时间节点。

    - **权限**：`X-Admin-Key`
    - **错误**：`400` 仍有角色引用该世界；`404` 不存在
    """
    result = await db.execute(select(NovelConfig).where(NovelConfig.id == novel_id))
    novel = result.scalar_one_or_none()
    if not novel:
        raise HTTPException(status_code=404, detail="小说不存在")
    # 检查是否有角色引用此小说名称
    char_count = await db.execute(
        select(func.count(PresetCharacter.id)).where(PresetCharacter.novel == novel.name)
    )
    if char_count.scalar() > 0:
        raise HTTPException(status_code=409, detail=f"该小说下有 {char_count.scalar()} 个角色，请先删除角色")
    # 检查是否有游戏会话引用
    session_count = await db.execute(
        select(func.count(GameSession.id)).where(GameSession.novel == novel.name)
    )
    if session_count.scalar() > 0:
        raise HTTPException(status_code=409, detail=f"存在 {session_count.scalar()} 个游戏会话引用该小说，无法删除")
    await db.delete(novel)
    await db.commit()
    return {"message": "已删除"}


# ═══════════════════════════════════════════════════════════════
# 时间节点 CRUD
# ═══════════════════════════════════════════════════════════════

@router.get("/timelines", response_model=list[TimelineResponse], summary="时间节点列表")
async def list_timelines(
    novel_id: int = Query(...),
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    某个世界下的时间节点。

    - **权限**：`X-Admin-Key`
    - **参数**：`novel` 世界名
    """
    result = await db.execute(
        select(TimelineConfig)
        .where(TimelineConfig.novel_id == novel_id)
        .order_by(TimelineConfig.sort_order, TimelineConfig.id)
    )
    timelines = result.scalars().all()
    return [
        TimelineResponse(
            id=t.id, novel_id=t.novel_id, novel_name="",
            name=t.name, description=t.description, sort_order=t.sort_order, created_at=t.created_at,
        )
        for t in timelines
    ]


@router.post("/timelines", response_model=TimelineResponse, status_code=201, summary="新建时间节点")
async def create_timeline(
    data: TimelineCreate,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    给某个世界加一个时间节点。

    - **权限**：`X-Admin-Key`
    - **返回**：`201` + `TimelineResponse`
    """
    # 验证小说存在
    novel = await db.get(NovelConfig, data.novel_id)
    if not novel:
        raise HTTPException(status_code=404, detail="小说不存在")
    existing = await db.execute(
        select(TimelineConfig).where(
            TimelineConfig.novel_id == data.novel_id,
            TimelineConfig.name == data.name,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="该时间节点已存在")
    timeline = TimelineConfig(
        novel_id=data.novel_id, name=data.name,
        description=data.description, sort_order=data.sort_order,
    )
    db.add(timeline)
    await db.commit()
    await db.refresh(timeline)
    return TimelineResponse(
        id=timeline.id, novel_id=timeline.novel_id, novel_name=novel.name,
        name=timeline.name, description=timeline.description,
        sort_order=timeline.sort_order, created_at=timeline.created_at,
    )


@router.put("/timelines/{timeline_id}", response_model=TimelineResponse, summary="更新时间节点")
async def update_timeline(
    timeline_id: int,
    data: TimelineUpdate,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    修改时间节点的背景/排序。

    - **权限**：`X-Admin-Key`；`404` 不存在
    """
    timeline = await db.get(TimelineConfig, timeline_id)
    if not timeline:
        raise HTTPException(status_code=404, detail="时间节点不存在")
    if data.name is not None:
        timeline.name = data.name
    if data.description is not None:
        timeline.description = data.description
    if data.sort_order is not None:
        timeline.sort_order = data.sort_order
    await db.commit()
    await db.refresh(timeline)
    novel = await db.get(NovelConfig, timeline.novel_id)
    return TimelineResponse(
        id=timeline.id, novel_id=timeline.novel_id, novel_name=novel.name if novel else "",
        name=timeline.name, description=timeline.description,
        sort_order=timeline.sort_order, created_at=timeline.created_at,
    )


@router.delete("/timelines/{timeline_id}", summary="删除时间节点")
async def delete_timeline(
    timeline_id: int,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    删除时间节点。

    - **权限**：`X-Admin-Key`
    - **错误**：`400` 仍有角色引用；`404` 不存在
    """
    timeline = await db.get(TimelineConfig, timeline_id)
    if not timeline:
        raise HTTPException(status_code=404, detail="时间节点不存在")
    # 检查角色时间线引用
    ct_count = await db.execute(
        select(func.count(CharacterTimeline.id)).where(CharacterTimeline.timeline == timeline.name)
    )
    if ct_count.scalar() > 0:
        raise HTTPException(status_code=409, detail=f"有 {ct_count.scalar()} 个角色引用该时间节点，请先删除角色")
    await db.delete(timeline)
    await db.commit()
    return {"message": "已删除"}


# ═══════════════════════════════════════════════════════════════
# 预设角色 CRUD
# ═══════════════════════════════════════════════════════════════

@router.get("/characters", response_model=list[PresetCharacterAdminResponse], summary="预设角色列表（管理）")
async def list_admin_characters(
    novel: Optional[str] = None,
    timeline: Optional[str] = None,
    search: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    管理后台用的角色列表，含完整时间线条目。

    - **权限**：`X-Admin-Key`
    - **参数**：`novel`、`timeline` 可选过滤
    """
    stmt = select(PresetCharacter).options(selectinload(PresetCharacter.timelines))
    if novel:
        stmt = stmt.where(PresetCharacter.novel == novel)
    if search:
        stmt = stmt.where(PresetCharacter.name.ilike(f"%{search}%"))
    stmt = stmt.order_by(PresetCharacter.novel, PresetCharacter.id)
    result = await db.execute(stmt)
    characters = result.scalars().all()

    def filter_timelines(char):
        if not timeline:
            return char.timelines
        return [t for t in char.timelines if t.timeline == timeline]

    return [
        PresetCharacterAdminResponse(
            id=c.id, novel=c.novel, name=c.name,
            gender=c.gender, age=c.age, rank=c.rank,
            background=c.background, starting_points=c.starting_points,
            timelines=[
                TimelineEntrySchema(timeline=t.timeline, background=t.background, initial_scene=t.initial_scene)
                for t in filter_timelines(c)
            ],
        )
        for c in characters
    ]


@router.post("/characters", response_model=PresetCharacterAdminResponse, status_code=201, summary="新建预设角色")
async def create_admin_character(
    data: PresetCharacterAdminCreate,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    创建角色并一次性写入其时间线条目。

    - **权限**：`X-Admin-Key`
    - **返回**：`201` + `PresetCharacterAdminResponse`
    - **错误**：`400` 同名角色在该世界已存在
    """
    char = PresetCharacter(
        novel=data.novel, name=data.name,
        gender=data.gender, age=data.age, rank=data.rank,
        background=data.background, starting_points=data.starting_points,
    )
    for tl in data.timelines:
        char.timelines.append(CharacterTimeline(
            timeline=tl.timeline, background=tl.background, initial_scene=tl.initial_scene,
        ))
    db.add(char)
    await db.commit()
    await db.refresh(char)
    return PresetCharacterAdminResponse(
        id=char.id, novel=char.novel, name=char.name,
        gender=char.gender, age=char.age, rank=char.rank,
        background=char.background, starting_points=char.starting_points,
        timelines=[
            TimelineEntrySchema(timeline=t.timeline, background=t.background, initial_scene=t.initial_scene)
            for t in char.timelines
        ],
    )


@router.get("/characters/{char_id}", response_model=PresetCharacterAdminResponse, summary="角色详情（管理）")
async def get_admin_character(
    char_id: int,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    按 id 取角色及时间线条目。

    - **权限**：`X-Admin-Key`；`404` 不存在
    """
    result = await db.execute(
        select(PresetCharacter).options(selectinload(PresetCharacter.timelines)).where(PresetCharacter.id == char_id)
    )
    char = result.scalar_one_or_none()
    if not char:
        raise HTTPException(status_code=404, detail="角色不存在")
    return PresetCharacterAdminResponse(
        id=char.id, novel=char.novel, name=char.name,
        gender=char.gender, age=char.age, rank=char.rank,
        background=char.background, starting_points=char.starting_points,
        timelines=[
            TimelineEntrySchema(timeline=t.timeline, background=t.background, initial_scene=t.initial_scene)
            for t in char.timelines
        ],
    )


@router.put("/characters/{char_id}", response_model=PresetCharacterAdminResponse, summary="更新角色（管理）")
async def update_admin_character(
    char_id: int,
    data: PresetCharacterAdminUpdate,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    更新角色字段，`timelines` 为**整体替换**语义。

    - **权限**：`X-Admin-Key`；`404` 不存在
    """
    result = await db.execute(
        select(PresetCharacter).options(selectinload(PresetCharacter.timelines)).where(PresetCharacter.id == char_id)
    )
    char = result.scalar_one_or_none()
    if not char:
        raise HTTPException(status_code=404, detail="角色不存在")

    # 更新基本字段
    for field in ("novel", "name", "gender", "age", "rank", "background", "starting_points"):
        val = getattr(data, field)
        if val is not None:
            setattr(char, field, val)

    # 替换时间线条目
    if data.timelines is not None:
        for old_tl in list(char.timelines):
            await db.delete(old_tl)
        for tl in data.timelines:
            new_tl = CharacterTimeline(
                character_id=char.id, timeline=tl.timeline,
                background=tl.background, initial_scene=tl.initial_scene,
            )
            db.add(new_tl)

    await db.commit()
    await db.refresh(char)
    return PresetCharacterAdminResponse(
        id=char.id, novel=char.novel, name=char.name,
        gender=char.gender, age=char.age, rank=char.rank,
        background=char.background, starting_points=char.starting_points,
        timelines=[
            TimelineEntrySchema(timeline=t.timeline, background=t.background, initial_scene=t.initial_scene)
            for t in char.timelines
        ],
    )


@router.delete("/characters/{char_id}", summary="删除角色（管理）")
async def delete_admin_character(
    char_id: int,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    删除角色及其时间线条目。

    - **权限**：`X-Admin-Key`；`404` 不存在
    """
    char = await db.get(PresetCharacter, char_id)
    if not char:
        raise HTTPException(status_code=404, detail="角色不存在")
    await db.delete(char)
    await db.commit()
    return {"message": "已删除"}


# ═══════════════════════════════════════════════════════════════
# 角色批量导入（xlsx）— 必须在 /characters/{char_id} 之前注册
# ═══════════════════════════════════════════════════════════════

_XLSX_HEADERS = [
    "小说", "姓名", "性别", "年龄", "身份",
    "角色背景", "初始积分",
    "时间节点", "时间节点背景", "初始场景描述",
]

_XLSX_SAMPLE = [
    ["三国演义", "诸葛亮", "男性", 28, "军师",
     "字孔明，号卧龙，三国时期蜀汉丞相", 80,
     "赤壁之战", "与周瑜联手，借东风火烧曹营", "江边祭坛上，你手持羽扇，东南风渐起..."],
    ["三国演义", "诸葛亮", "男性", 28, "军师",
     "字孔明，号卧龙，三国时期蜀汉丞相", 80,
     "北伐中原", "六出祁山，鞠躬尽瘁", "祁山大营中，你看着地图上的五丈原..."],
]


@router.get("/character-template", summary="下载角色导入模板")
async def download_character_template(_: bool = Depends(_verify_admin)):
    """
    下载 xlsx 导入模板（含表头与示例行）。

    - **权限**：`X-Admin-Key`
    - **返回**：`application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`
    - **错误**：`500` 服务端缺少 openpyxl
    """
    if not HAS_OPENPYXL:
        raise HTTPException(status_code=500, detail="openpyxl 未安装")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "角色导入"

    # 样式
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    thin_border = Border(
        left=Side(style="thin"), right=Side(style="thin"),
        top=Side(style="thin"), bottom=Side(style="thin"),
    )

    # 标题行
    for col, h in enumerate(_XLSX_HEADERS, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align
        cell.border = thin_border

    # 示例数据（2 行，展示同一角色多时间节点）
    for r, row_data in enumerate(_XLSX_SAMPLE, 2):
        for c, val in enumerate(row_data, 1):
            cell = ws.cell(row=r, column=c, value=val)
            cell.border = thin_border
            cell.alignment = Alignment(vertical="center", wrap_text=True)

    # 列宽
    col_widths = [14, 10, 8, 8, 10, 30, 10, 16, 30, 40]
    for i, w in enumerate(col_widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w

    # 冻结首行
    ws.freeze_panes = "A2"

    # Sheet2: 说明
    ws2 = wb.create_sheet("填写说明")
    notes = [
        ["字段", "说明"],
        ["小说", "必须与系统中已有小说名称一致"],
        ["姓名", "角色姓名，与年龄一起作为唯一标识"],
        ["性别", "男性 或 女性"],
        ["年龄", "整数，≥18"],
        ["身份", "如：将军、军师、士兵、读书人、文官、小吏、商人"],
        ["角色背景", "可选，角色的背景故事描述"],
        ["初始积分", "整数，默认0"],
        ["时间节点", "该角色所属的时间节点名称"],
        ["时间节点背景", "可选，该时间节点下的角色背景"],
        ["初始场景描述", "该时间节点下的开场场景文字"],
        ["", ""],
        ["注意", "同一角色如有多个时间节点，请在多行中重复填写（小说/姓名/性别/年龄/身份/背景/积分保持一致）"],
        ["导入规则", "姓名+年龄相同的视为同一角色，导入时会替换已有角色的全部数据"],
    ]
    for r, row_data in enumerate(notes, 1):
        for c, val in enumerate(row_data, 1):
            cell = ws2.cell(row=r, column=c, value=val)
            if r == 1:
                cell.font = Font(bold=True)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=character_import_template.xlsx"},
    )


@router.post("/character-import", summary="批量导入角色")
async def import_characters(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """
    上传 xlsx 批量创建/更新角色。

    - **权限**：`X-Admin-Key`
    - **请求**：`multipart/form-data`，字段名 `file`
    - **返回**：成功/失败计数与逐行错误信息
    - **错误**：`400` 文件格式不支持；`500` 缺少 openpyxl
    """
    if not HAS_OPENPYXL:
        raise HTTPException(status_code=500, detail="openpyxl 未安装")

    if not file.filename.endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="请上传 .xlsx 文件")

    try:
        contents = await file.read()
        wb = openpyxl.load_workbook(io.BytesIO(contents), read_only=True)
        ws = wb.active
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"无法读取 xlsx 文件: {e}")

    rows = list(ws.iter_rows(min_row=2, values_only=True))  # 跳过标题行
    if not rows:
        raise HTTPException(status_code=400, detail="文件中没有数据")

    # 按 (novel, name, age) 分组
    groups: dict = {}
    for row in rows:
        if not row[0] or not row[1]:
            continue  # 跳过空行
        novel = str(row[0]).strip()
        name = str(row[1]).strip()
        gender = str(row[2]).strip() if row[2] else None
        try:
            age = int(row[3]) if row[3] else 0
        except (ValueError, TypeError):
            age = 0
        rank = str(row[4]).strip() if row[4] else None
        background = str(row[5]).strip() if row[5] else None
        try:
            starting_points = int(row[6]) if row[6] else 0
        except (ValueError, TypeError):
            starting_points = 0
        timeline_name = str(row[7]).strip() if row[7] else None
        timeline_bg = str(row[8]).strip() if row[8] else None
        initial_scene = str(row[9]).strip() if row[9] else ""

        key = (novel, name, age)
        if key not in groups:
            groups[key] = {
                "novel": novel,
                "name": name,
                "gender": gender,
                "age": age,
                "rank": rank,
                "background": background,
                "starting_points": starting_points,
                "timelines": [],
            }
        if timeline_name:
            groups[key]["timelines"].append({
                "timeline": timeline_name,
                "background": timeline_bg,
                "initial_scene": initial_scene,
            })

    created = 0
    updated = 0
    errors = []

    for key, data in groups.items():
        novel, name, age = key
        try:
            # 查找是否已存在同名同年龄角色
            result = await db.execute(
                select(PresetCharacter).options(selectinload(PresetCharacter.timelines))
                .where(
                    PresetCharacter.novel == data["novel"],
                    PresetCharacter.name == data["name"],
                    PresetCharacter.age == data["age"],
                )
            )
            existing = result.scalar_one_or_none()

            if existing:
                # 更新已有角色
                existing.novel = data["novel"]
                existing.gender = data["gender"]
                existing.rank = data["rank"]
                existing.background = data["background"]
                existing.starting_points = data["starting_points"]
                # 替换时间线条目
                for old_tl in list(existing.timelines):
                    await db.delete(old_tl)
                for tl in data["timelines"]:
                    existing.timelines.append(CharacterTimeline(
                        timeline=tl["timeline"],
                        background=tl["background"],
                        initial_scene=tl["initial_scene"],
                    ))
                updated += 1
            else:
                # 创建新角色
                char = PresetCharacter(
                    novel=data["novel"], name=data["name"],
                    gender=data["gender"], age=data["age"],
                    rank=data["rank"], background=data["background"],
                    starting_points=data["starting_points"],
                )
                for tl in data["timelines"]:
                    char.timelines.append(CharacterTimeline(
                        timeline=tl["timeline"],
                        background=tl["background"],
                        initial_scene=tl["initial_scene"],
                    ))
                db.add(char)
                created += 1
        except Exception as e:
            errors.append(f"{name}({novel}): {e}")

    await db.commit()

    return {
        "message": f"导入完成：新建 {created} 个角色，更新 {updated} 个角色",
        "created": created,
        "updated": updated,
        "errors": errors,
    }

# ── 可观测性：一次行动的全链路 ────────────────────────────────

def _pct(values, p):
    if not values:
        return 0
    values = sorted(values)
    k = min(len(values) - 1, int(round((p / 100) * (len(values) - 1))))
    return values[k]


@router.get("/trace/{session_id}", summary="存档全链路追踪", tags=["admin"])
async def trace_session(
    session_id: int,
    limit: int = Query(120, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """给排查用：存档状态 + 逐回合剧情 + 每次 LLM 调用的 prompt/响应/耗时。

    一次行动就是一个 trace_id，可以用它把日志（journalctl 里的 [trace] 前缀）
    和这里的 llm_calls 对上。
    """
    session = await db.get(GameSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="存档不存在")

    from app.models.models import SceneHistory, ChoiceHistory, LLMCall

    scenes = (await db.execute(
        select(SceneHistory).where(SceneHistory.game_session_id == session_id)
        .order_by(SceneHistory.turn_index)
    )).scalars().all()
    choices = (await db.execute(
        select(ChoiceHistory).where(ChoiceHistory.game_session_id == session_id)
        .order_by(ChoiceHistory.turn_index)
    )).scalars().all()
    action_by_turn = {c.turn_index: c.choice for c in choices}

    calls = (await db.execute(
        select(LLMCall).where(LLMCall.session_id == session_id)
        .order_by(LLMCall.id.desc()).limit(limit)
    )).scalars().all()

    return {
        "session": {
            "id": session.id, "user_id": session.user_id, "novel": session.novel,
            "timeline": session.timeline, "character": session.character_name,
            "mode": session.mode, "points": session.points,
            "summary_turn_count": session.summary_turn_count,
            "running_summary": session.running_summary,
            "characters_state": session.characters_state,
            "campaign_state": session.campaign_state,
        },
        "turns": [
            {
                "turn_index": s.turn_index,
                "action": action_by_turn.get(s.turn_index),
                "scene": s.scene_description,
                "image": s.scene_image,
                "points": s.points_awarded,
                "created_at": s.created_at.isoformat() if s.created_at else None,
            }
            for s in scenes
        ],
        "llm_calls": [
            {
                "id": c.id, "trace_id": c.trace_id, "turn_request_id": c.turn_request_id,
                "stage": c.stage, "model": c.model,
                "latency_ms": c.latency_ms, "ok": c.ok, "error": c.error,
                "prompt_tokens": c.prompt_tokens, "completion_tokens": c.completion_tokens,
                "prompt": c.prompt, "response": c.response,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
            for c in calls
        ],
    }


@router.get("/metrics", summary="运行指标", tags=["admin"])
async def metrics(
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """HTTP 计数/延迟 + 最近 24 小时 LLM 调用统计。"""
    import redis.asyncio as aioredis
    from datetime import timedelta
    from app.models.models import LLMCall
    from app.core.timeutil import now_cn

    r = aioredis.Redis(host=settings.REDIS_HOST, port=settings.REDIS_PORT,
                       db=settings.REDIS_DB, decode_responses=True)
    try:
        raw = await r.mget("obs:req:total", "obs:req:2xx", "obs:req:4xx",
                           "obs:req:5xx", "obs:slow")
        lat = [int(x) for x in await r.lrange("obs:latency", 0, 999)]
    finally:
        await r.aclose()

    since = now_cn() - timedelta(hours=24)
    total, failed = (await db.execute(
        select(func.count(LLMCall.id), func.count(LLMCall.id).filter(LLMCall.ok.is_(False)))
        .where(LLMCall.created_at >= since)
    )).one()
    p95, avg = (await db.execute(
        select(func.percentile_cont(0.95).within_group(LLMCall.latency_ms.asc()),
               func.avg(LLMCall.latency_ms))
        .where(LLMCall.created_at >= since)
    )).one()
    tokens_in, tokens_out = (await db.execute(
        select(func.coalesce(func.sum(LLMCall.prompt_tokens), 0),
               func.coalesce(func.sum(LLMCall.completion_tokens), 0))
        .where(LLMCall.created_at >= since)
    )).one()

    return {
        "http": {
            "total": int(raw[0] or 0), "2xx": int(raw[1] or 0), "4xx": int(raw[2] or 0),
            "5xx": int(raw[3] or 0), "slow_3s": int(raw[4] or 0),
            "latency_ms": {"p50": _pct(lat, 50), "p95": _pct(lat, 95), "p99": _pct(lat, 99)},
        },
        "llm_24h": {
            "calls": int(total or 0), "failed": int(failed or 0),
            "p95_ms": int(p95 or 0), "avg_ms": int(avg or 0),
            "prompt_tokens": int(tokens_in or 0), "completion_tokens": int(tokens_out or 0),
        },
    }


@router.get("/user/{user_id}/sessions", summary="用户存档列表（后台）")
async def admin_user_sessions(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """后台：某用户全部存档（世界、角色、回合数、模式、更新时间）。"""
    from app.models.models import GameSession, SceneHistory

    rows = (await db.execute(
        select(GameSession).where(GameSession.user_id == user_id)
        .order_by(GameSession.updated_at.desc())
    )).scalars().all()

    counts = dict((await db.execute(
        select(SceneHistory.game_session_id, func.count(SceneHistory.id))
        .where(SceneHistory.game_session_id.in_([r.id for r in rows] or [-1]))
        .group_by(SceneHistory.game_session_id)
    )).all())

    return [{
        "id": r.id,
        "novel": r.novel,
        "character": r.character_name,
        "timeline": r.timeline,
        "mode": r.mode,
        "campaign_id": r.campaign_id,
        "points": r.points,
        "turns": counts.get(r.id, 0),
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
    } for r in rows]


@router.get("/session/{session_id}/turns", summary="存档逐回合输入输出（后台）")
async def admin_session_turns(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """后台：一局游戏每一回合「玩家输入 → 系统输出」。"""
    from app.models.models import GameSession, SceneHistory, ChoiceHistory

    sess = await db.get(GameSession, session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="存档不存在")

    scenes = (await db.execute(
        select(SceneHistory).where(SceneHistory.game_session_id == session_id)
        .order_by(SceneHistory.turn_index)
    )).scalars().all()
    choices = (await db.execute(
        select(ChoiceHistory).where(ChoiceHistory.game_session_id == session_id)
        .order_by(ChoiceHistory.turn_index)
    )).scalars().all()
    by_turn = {c.turn_index: c.choice for c in choices}

    return {
        "session": {
            "id": sess.id, "user_id": sess.user_id, "novel": sess.novel,
            "character": sess.character_name, "timeline": sess.timeline,
            "mode": sess.mode, "points": sess.points,
            "turn_index": sess.turn_index if hasattr(sess, "turn_index") else None,
        },
        "turns": [{
            "turn_index": s.turn_index,
            "input": by_turn.get(s.turn_index),
            "output": s.scene_description,
            "image": s.scene_image,
            "points": s.points_awarded,
            "created_at": s.created_at.isoformat() if getattr(s, "created_at", None) else None,
        } for s in scenes],
    }


# ═══════════════════════════════════════════════════════════════
# 扫码付款审核（用户上传截图 → 作者核对 → 点通过才开通）
# ═══════════════════════════════════════════════════════════════

def _pay_order_row(o: PaymentOrder, user: Optional[User]) -> dict:
    from app.api.payments import PAY_METHODS, PAY_PLANS

    plan = PAY_PLANS.get(o.plan, {})
    return {
        "id": o.id,
        "user_id": o.user_id,
        "user_email": (user.email if user else None),
        "user_phone": (user.phone if user else None),
        "user_nickname": (user.nickname if user else None),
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


@router.get("/payments/stats", summary="付款订单统计")
async def payment_stats(db: AsyncSession = Depends(get_db), _: bool = Depends(_verify_admin)):
    rows = (await db.execute(
        select(PaymentOrder.status, func.count(PaymentOrder.id)).group_by(PaymentOrder.status)
    )).all()
    counts = {status: n for status, n in rows}
    return {
        "pending": counts.get("pending", 0),
        "approved": counts.get("approved", 0),
        "rejected": counts.get("rejected", 0),
    }


@router.get("/payments", summary="付款订单列表（默认待审核）")
async def list_payments(
    status: str = "pending",
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """按状态列出订单：pending（待审核）/ approved / rejected / all。"""
    limit = max(1, min(int(limit), 200))
    stmt = (
        select(PaymentOrder, User)
        .outerjoin(User, User.id == PaymentOrder.user_id)
        .order_by(PaymentOrder.created_at.desc())
        .limit(limit)
        .offset(max(0, int(offset)))
    )
    if status and status != "all":
        stmt = stmt.where(PaymentOrder.status == status)
    rows = (await db.execute(stmt)).all()
    return {"orders": [_pay_order_row(o, u) for o, u in rows]}


@router.get("/payments/{order_id}/screenshot", summary="查看付款截图")
async def payment_screenshot(
    order_id: int,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    from app.api.payments import UPLOAD_ROOT

    order = await db.get(PaymentOrder, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    path = (UPLOAD_ROOT / order.screenshot).resolve()
    # 防目录穿越：必须落在截图目录里
    if not str(path).startswith(str(UPLOAD_ROOT.resolve())) or not path.exists():
        raise HTTPException(status_code=404, detail="截图文件不存在")
    media = "image/png" if path.suffix == ".png" else "image/jpeg"
    return FileResponse(path, media_type=media)


@router.post("/payments/{order_id}/approve", summary="审核通过并开通")
async def approve_payment(
    order_id: int,
    days: Optional[int] = None,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    """通过订单：按套餐档位写 Redis（tier + 不限次 TTL），订单置为 approved。

    可选 `days` 覆盖默认天数（例如补 7 天），不传就用套餐里的天数。
    """
    from app.api.payments import PAY_PLANS

    order = await db.get(PaymentOrder, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    if order.status == "approved":
        raise HTTPException(status_code=400, detail="这单已经通过了")
    if order.status == "rejected":
        raise HTTPException(status_code=400, detail="这单已被驳回，要开通请让用户重新提交")

    grant_days = int(days) if days else int(PAY_PLANS.get(order.plan, {}).get("days", 30))
    r = _get_redis()
    granted = await grant_tier(r, order.user_id, order.tier, grant_days)

    order.status = "approved"
    order.granted_days = granted
    order.reviewed_at = datetime.now()
    order.reviewer = "admin"
    order.admin_note = order.admin_note or None
    await db.commit()

    logger.info("ADMIN: payment approved order=%s user=%s tier=%s days=%s",
                order.id, order.user_id, order.tier, granted)
    return {
        "message": f"已通过并开通 {order.tier} 档 {granted} 天",
        "order": _pay_order_row(order, await db.get(User, order.user_id)),
        "tier": order.tier,
        "days": granted,
    }


@router.post("/payments/{order_id}/reject", summary="驳回订单")
async def reject_payment(
    order_id: int,
    reason: str = "",
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(_verify_admin),
):
    order = await db.get(PaymentOrder, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    if order.status == "approved":
        raise HTTPException(status_code=400, detail="这单已经通过并开通了，要收回请到用户管理里取消会员")

    order.status = "rejected"
    order.admin_note = (reason or "").strip()[:200] or "截图无法核对，请重新提交"
    order.reviewed_at = datetime.now()
    order.reviewer = "admin"
    await db.commit()
    logger.info("ADMIN: payment rejected order=%s reason=%s", order.id, order.admin_note)
    return {"message": "已驳回", "order": _pay_order_row(order, await db.get(User, order.user_id))}

# ═══════════════════════════════════════════════════════════════
# 活跃用户趋势（登录用户 + 未登录游客）
# ═══════════════════════════════════════════════════════════════
_ACTIVE_SQL_BASE = """
    FROM scene_history sh
    JOIN game_sessions gs ON gs.id = sh.game_session_id
    WHERE sh.turn_index >= 1
      AND sh.created_at >= :start
      AND sh.created_at < :end
"""


async def _active_distinct(db: AsyncSession, start: datetime, end: datetime) -> tuple[int, int]:
    """区间内去重活跃数：登录用户按 user_id 去重，游客按对局（session）去重。"""
    row = (
        await db.execute(
            text(
                "SELECT "
                "count(DISTINCT gs.user_id) FILTER (WHERE gs.user_id IS NOT NULL) AS reg, "
                "count(DISTINCT gs.id) FILTER (WHERE gs.user_id IS NULL) AS guest "
                + _ACTIVE_SQL_BASE
            ),
            {"start": start, "end": end},
        )
    ).one()
    return int(row.reg or 0), int(row.guest or 0)


@router.get("/active-users", summary="活跃用户趋势（今日 / 近7日 / 近30日，含游客）")
async def active_users(
    period: str = Query("7d", alias="range", pattern="^(today|7d|30d)$"),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(_verify_admin),
):
    """活跃口径：当天产生过「对话回合」的用户。

    - 只统计真实回合（`scene_history.turn_index >= 1`），开局那一幕不算对话；
    - 登录用户按 `user_id` 去重；未登录用户没有账号，按对局（`game_sessions.id`）去重；
    - 时间切分按存库的北京时间（`now_cn()` 写入的就是北京时间 naive），日界线是北京时间 0 点。

    `range=today` 返回今日按小时（0–23）的序列；`7d` / `30d` 返回按天序列（含今天）。
    `summary` 里始终给出今日/昨日去重总数与近 7 / 30 日日均。
    """
    now = now_cn()
    today = now.date()
    day0 = datetime.combine(today, dtime.min)

    series: list[dict] = []
    if period == "today":
        rows = (
            await db.execute(
                text(
                    "SELECT extract(hour FROM sh.created_at)::int AS h, "
                    "count(DISTINCT gs.user_id) FILTER (WHERE gs.user_id IS NOT NULL) AS reg, "
                    "count(DISTINCT gs.id) FILTER (WHERE gs.user_id IS NULL) AS guest "
                    + _ACTIVE_SQL_BASE
                    + " GROUP BY 1"
                ),
                {"start": day0, "end": day0 + timedelta(days=1)},
            )
        ).all()
        by_hour = {int(r.h): (int(r.reg or 0), int(r.guest or 0)) for r in rows}
        for h in range(24):
            reg, guest = by_hour.get(h, (0, 0))
            series.append(
                {
                    "label": f"{h:02d}",
                    "date": f"{today.isoformat()}T{h:02d}",
                    "registered": reg,
                    "guests": guest,
                    "total": reg + guest,
                }
            )
    else:
        days = 7 if period == "7d" else 30
        start_day = today - timedelta(days=days - 1)
        rows = (
            await db.execute(
                text(
                    "SELECT date(sh.created_at) AS d, "
                    "count(DISTINCT gs.user_id) FILTER (WHERE gs.user_id IS NOT NULL) AS reg, "
                    "count(DISTINCT gs.id) FILTER (WHERE gs.user_id IS NULL) AS guest "
                    + _ACTIVE_SQL_BASE
                    + " GROUP BY 1"
                ),
                {"start": datetime.combine(start_day, dtime.min), "end": day0 + timedelta(days=1)},
            )
        ).all()
        by_day = {r.d: (int(r.reg or 0), int(r.guest or 0)) for r in rows}
        for i in range(days):
            d = start_day + timedelta(days=i)
            reg, guest = by_day.get(d, (0, 0))
            series.append(
                {
                    "label": d.strftime("%m-%d"),
                    "date": d.isoformat(),
                    "registered": reg,
                    "guests": guest,
                    "total": reg + guest,
                }
            )

    # 汇总：今日 / 昨日 / 近7日日均 / 近30日日均
    t_reg, t_guest = await _active_distinct(db, day0, day0 + timedelta(days=1))
    y0 = day0 - timedelta(days=1)
    y_reg, y_guest = await _active_distinct(db, y0, day0)

    async def _daily_series(days: int) -> list[int]:
        start_day = today - timedelta(days=days - 1)
        rows = (
            await db.execute(
                text(
                    "SELECT date(sh.created_at) AS d, "
                    "count(DISTINCT gs.user_id) FILTER (WHERE gs.user_id IS NOT NULL) AS reg, "
                    "count(DISTINCT gs.id) FILTER (WHERE gs.user_id IS NULL) AS guest "
                    + _ACTIVE_SQL_BASE
                    + " GROUP BY 1"
                ),
                {"start": datetime.combine(start_day, dtime.min), "end": day0 + timedelta(days=1)},
            )
        ).all()
        m = {r.d: int(r.reg or 0) + int(r.guest or 0) for r in rows}
        return [m.get(start_day + timedelta(days=i), 0) for i in range(days)]

    d7 = await _daily_series(7)
    d30 = await _daily_series(30)

    return {
        "range": period,
        "generated_at": now.isoformat(timespec="seconds"),
        "note": "活跃 = 当天产生过对话回合（turn_index>=1）；登录用户按账号去重，游客按对局去重",
        "series": series,
        "summary": {
            "today": {"total": t_reg + t_guest, "registered": t_reg, "guests": t_guest},
            "yesterday": {"total": y_reg + y_guest, "registered": y_reg, "guests": y_guest},
            "avg_7d": round(sum(d7) / 7, 1),
            "avg_30d": round(sum(d30) / 30, 1),
            "peak_30d": {
                "date": (
                    today - timedelta(days=29) + timedelta(days=max(range(30), key=lambda i: d30[i]))
                ).isoformat(),
                "total": d30[max(range(30), key=lambda i: d30[i])] if d30 else 0,
            },
        },
    }

# ═══════════════════════════════════════════════════════════════
# 用户自建世界管理
# ═══════════════════════════════════════════════════════════════
def _admin_world_out(w: CustomWorld, user: Optional[User] = None) -> dict:
    return {
        "id": w.id,
        "user_id": w.user_id,
        "user_email": user.email if user else None,
        "user_phone": user.phone if user else None,
        "name": w.name,
        "tagline": w.tagline or "",
        "worldview": w.worldview,
        "timelines": w.timelines or [],
        "characters": w.characters or [],
        "status": w.status,
        "review_category": w.review_category,
        "review_reason": w.review_reason,
        "reviewed_by": w.reviewed_by,
        "reviewed_at": w.reviewed_at.isoformat() if w.reviewed_at else None,
        "created_at": w.created_at.isoformat() if w.created_at else None,
        "updated_at": w.updated_at.isoformat() if w.updated_at else None,
    }


@router.get("/custom-worlds/stats", summary="自建世界状态统计")
async def custom_world_stats(
    db: AsyncSession = Depends(get_db),
    _: None = Depends(_verify_admin),
):
    rows = (
        await db.execute(
            select(CustomWorld.status, func.count(CustomWorld.id)).group_by(CustomWorld.status)
        )
    ).all()
    data = {"pending_review": 0, "approved": 0, "rejected": 0, "takedown": 0}
    for st, n in rows:
        data[st] = int(n)
    return data


@router.get("/custom-worlds", summary="自建世界列表（按状态筛选 / 搜索）")
async def list_custom_worlds(
    status: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(_verify_admin),
):
    conds = []
    if status:
        conds.append(CustomWorld.status == status)
    if q:
        like = f"%{q.strip()}%"
        conds.append(
            CustomWorld.name.ilike(like)
            | CustomWorld.worldview.ilike(like)
        )
    stmt = (
        select(CustomWorld, User)
        .join(User, User.id == CustomWorld.user_id, isouter=True)
        .where(*conds)
        .order_by(CustomWorld.updated_at.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = (await db.execute(stmt)).all()
    total = (
        await db.execute(select(func.count(CustomWorld.id)).where(*conds))
    ).scalar_one()
    return {
        "total": int(total),
        "worlds": [_admin_world_out(w, u) for w, u in rows],
    }


@router.post("/custom-worlds/{world_id}/approve", summary="人工通过自建世界")
async def approve_custom_world(
    world_id: int,
    db: AsyncSession = Depends(get_db),
    _: None = Depends(_verify_admin),
):
    w = await db.get(CustomWorld, world_id)
    if not w:
        raise HTTPException(status_code=404, detail="世界不存在")
    w.status = "approved"
    w.review_category = "manual_approve"
    w.review_reason = None
    w.reviewed_by = "admin"
    w.reviewed_at = now_cn()
    await db.commit()
    return {"message": f"已通过「{w.name}」，用户现在可以游玩", "world": _admin_world_out(w)}


@router.post("/custom-worlds/{world_id}/reject", summary="人工驳回自建世界")
async def reject_custom_world(
    world_id: int,
    reason: str = Query("内容不符合规范，请修改后重新提交"),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(_verify_admin),
):
    w = await db.get(CustomWorld, world_id)
    if not w:
        raise HTTPException(status_code=404, detail="世界不存在")
    w.status = "rejected"
    w.review_category = "manual_reject"
    w.review_reason = (reason or "")[:200]
    w.reviewed_by = "admin"
    w.reviewed_at = now_cn()
    await db.commit()
    return {"message": f"已驳回「{w.name}」", "world": _admin_world_out(w)}


@router.post("/custom-worlds/{world_id}/takedown", summary="下架自建世界（不可玩，保留数据）")
async def takedown_custom_world(
    world_id: int,
    reason: str = Query("管理员下架"),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(_verify_admin),
):
    w = await db.get(CustomWorld, world_id)
    if not w:
        raise HTTPException(status_code=404, detail="世界不存在")
    w.status = "takedown"
    w.review_category = "takedown"
    w.review_reason = (reason or "")[:200]
    w.reviewed_by = "admin"
    w.reviewed_at = now_cn()
    await db.commit()
    return {"message": f"已下架「{w.name}」", "world": _admin_world_out(w)}


@router.delete("/custom-worlds/{world_id}", summary="删除自建世界")
async def delete_custom_world(
    world_id: int,
    db: AsyncSession = Depends(get_db),
    _: None = Depends(_verify_admin),
):
    w = await db.get(CustomWorld, world_id)
    if not w:
        raise HTTPException(status_code=404, detail="世界不存在")
    name = w.name
    await db.delete(w)
    await db.commit()
    return {"message": f"已删除「{name}」"}


# ═══════════════════════════════════════════════════════════════
# 世界评价管理（官方世界 + 社区分享世界）
# ═══════════════════════════════════════════════════════════════
@router.get("/reviews", summary="世界评价列表（后台）")
async def admin_list_reviews(
    q: Optional[str] = Query(None),
    world_type: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=300),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(_verify_admin),
):
    conds = []
    if world_type:
        conds.append(WorldReview.world_type == world_type)
    if q:
        like = f"%{q.strip()}%"
        conds.append(WorldReview.content.ilike(like) | WorldReview.world_ref.ilike(like))
    rows = (
        await db.execute(
            select(WorldReview, User)
            .join(User, User.id == WorldReview.user_id, isouter=True)
            .where(*conds)
            .order_by(WorldReview.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    total = (await db.execute(select(func.count(WorldReview.id)).where(*conds))).scalar_one()
    return {
        "total": int(total),
        "reviews": [
            {
                "id": r.id,
                "world_type": r.world_type,
                "world_ref": r.world_ref,
                "rating": r.rating,
                "content": r.content,
                "user_id": r.user_id,
                "user_email": u.email if u else None,
                "user_nickname": u.nickname if u else None,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            }
            for r, u in rows
        ],
    }


@router.delete("/reviews/{review_id}", summary="删除一条世界评价")
async def admin_delete_review(
    review_id: int,
    db: AsyncSession = Depends(get_db),
    _: None = Depends(_verify_admin),
):
    r = await db.get(WorldReview, review_id)
    if not r:
        raise HTTPException(status_code=404, detail="评价不存在")
    await db.delete(r)
    await db.commit()
    return {"message": "评价已删除"}
