"""世界评价（短评 + 评分）：官方世界与社区分享世界共用（/api/worlds/reviews*）

规则：
- 读：任何人可看（登录后能看到自己的那条）；
- 写：必须登录；每个用户对同一个世界只有一条评价，再次提交=修改；可删除自己的；
- 评分 1–10 的整数（可只写评语不打分），世界均分保留 1 位小数；
- 评语 1–200 字，先过本地词表 + qwen-plus 审核；审核不可用时**不放行**（503，让用户稍后再试）。
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_active_user, get_current_user
from app.core.database import get_db
from app.core.timeutil import now_cn
from app.models.models import CustomWorld, NovelConfig, User, WorldReview
from app.services.moderation import check_review

logger = logging.getLogger("world_reviews")

router = APIRouter(prefix="/api/worlds", tags=["世界评价"])

WORLD_TYPES = {"official", "community"}


class ReviewIn(BaseModel):
    world_type: str = Field(description="official 官方世界 / community 社区分享世界")
    world_ref: str = Field(max_length=64, description="官方世界=世界名；社区世界=custom_worlds.id")
    rating: Optional[int] = Field(None, ge=1, le=10, description="1–10 分，可空（只写评语）")
    content: str = Field(min_length=1, max_length=200)

    @field_validator("world_type")
    @classmethod
    def _wt(cls, v: str) -> str:
        v = (v or "").strip()
        if v not in WORLD_TYPES:
            raise ValueError("world_type 只能是 official / community")
        return v

    @field_validator("world_ref", "content")
    @classmethod
    def _strip(cls, v: str) -> str:
        return (v or "").strip()


def display_name(user: Optional[User]) -> str:
    """对外署名：昵称优先，否则「旅人 + id 后三位」（不暴露邮箱/手机号）。"""
    if not user:
        return "旅人"
    nick = (getattr(user, "nickname", None) or "").strip()
    return nick or f"旅人{user.id % 1000:03d}"


async def ensure_world_visible(db: AsyncSession, world_type: str, world_ref: str):
    """校验世界存在且对外可见；不可见一律 404。"""
    if world_type == "official":
        row = (
            await db.execute(
                select(NovelConfig).where(NovelConfig.name == world_ref, NovelConfig.is_active == True)  # noqa: E712
            )
        ).scalar_one_or_none()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="世界不存在")
        return row
    try:
        wid = int(world_ref)
    except (TypeError, ValueError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="世界不存在")
    w = await db.get(CustomWorld, wid)
    if not w or not w.is_shared or w.status != "approved":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="世界不存在")
    return w


async def _payload(db: AsyncSession, world_type: str, world_ref: str, user: Optional[User]) -> dict:
    conds = [WorldReview.world_type == world_type, WorldReview.world_ref == world_ref]
    rows = (
        await db.execute(
            select(WorldReview, User)
            .join(User, User.id == WorldReview.user_id, isouter=True)
            .where(*conds)
            .order_by(WorldReview.updated_at.desc())
            .limit(100)
        )
    ).all()
    count = (await db.execute(select(func.count(WorldReview.id)).where(*conds))).scalar_one()
    avg = (
        await db.execute(
            select(func.avg(WorldReview.rating)).where(*conds, WorldReview.rating.is_not(None))
        )
    ).scalar()
    rated = (
        await db.execute(
            select(func.count(WorldReview.id)).where(*conds, WorldReview.rating.is_not(None))
        )
    ).scalar_one()

    reviews = [
        {
            "id": r.id,
            "display": display_name(u),
            "rating": r.rating,
            "content": r.content,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            "is_mine": bool(user and r.user_id == user.id),
        }
        for r, u in rows
    ]
    mine = next((x for x in reviews if x["is_mine"]), None)
    return {
        "world_type": world_type,
        "world_ref": world_ref,
        "avg": round(float(avg), 1) if avg is not None else None,
        "count": int(count),
        "rated_count": int(rated),
        "reviews": reviews,
        "mine": mine,
    }


@router.get("/reviews/summary", summary="批量评分摘要（世界卡片用）")
async def review_summary(
    world_type: str = Query("official"),
    refs: Optional[str] = Query(None, description="逗号分隔的 world_ref，不传=全部"),
    db: AsyncSession = Depends(get_db),
):
    if world_type not in WORLD_TYPES:
        raise HTTPException(status_code=400, detail="world_type 只能是 official / community")
    conds = [WorldReview.world_type == world_type]
    if refs:
        want = [r.strip() for r in refs.split(",") if r.strip()][:200]
        if want:
            conds.append(WorldReview.world_ref.in_(want))
    rows = (
        await db.execute(
            select(WorldReview.world_ref, func.count(WorldReview.id), func.avg(WorldReview.rating))
            .where(*conds)
            .group_by(WorldReview.world_ref)
        )
    ).all()
    return {
        "world_type": world_type,
        "summary": {
            ref: {"count": int(c), "avg": round(float(a), 1) if a is not None else None}
            for ref, c, a in rows
        },
    }


@router.get("/reviews", summary="查看某个世界的评价")
async def list_reviews(
    world_type: str = Query("official"),
    world_ref: str = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user),
):
    if world_type not in WORLD_TYPES:
        raise HTTPException(status_code=400, detail="world_type 只能是 official / community")
    await ensure_world_visible(db, world_type, world_ref)
    return await _payload(db, world_type, world_ref, current_user)


@router.post("/reviews", status_code=status.HTTP_201_CREATED, summary="发表 / 修改我的评价（含评分）")
async def submit_review(
    payload: ReviewIn,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    await ensure_world_visible(db, payload.world_type, payload.world_ref)

    verdict = await check_review(payload.content)
    if verdict["verdict"] == "violation":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"评价未通过审核：{verdict.get('reason') or '内容不符合规范'}，改一改再发吧",
        )
    if verdict["verdict"] != "clean":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="评价审核服务暂时不可用，稍后再试（内容没有丢，等会儿重发一次）",
        )

    existing = (
        await db.execute(
            select(WorldReview).where(
                WorldReview.world_type == payload.world_type,
                WorldReview.world_ref == payload.world_ref,
                WorldReview.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if existing:
        existing.rating = payload.rating
        existing.content = payload.content
        existing.updated_at = now_cn()
    else:
        db.add(
            WorldReview(
                world_type=payload.world_type,
                world_ref=payload.world_ref,
                user_id=user.id,
                rating=payload.rating,
                content=payload.content,
            )
        )
    await db.commit()
    data = await _payload(db, payload.world_type, payload.world_ref, user)
    data["message"] = "评价已更新" if existing else "评价已发布"
    return data


@router.delete("/reviews", summary="删除我的评价")
async def delete_review(
    world_type: str = Query("official"),
    world_ref: str = Query(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    if world_type not in WORLD_TYPES:
        raise HTTPException(status_code=400, detail="world_type 只能是 official / community")
    existing = (
        await db.execute(
            select(WorldReview).where(
                WorldReview.world_type == world_type,
                WorldReview.world_ref == world_ref,
                WorldReview.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if not existing:
        raise HTTPException(status_code=404, detail="你还没有评价过这个世界")
    await db.delete(existing)
    await db.commit()
    data = await _payload(db, world_type, world_ref, user)
    data["message"] = "评价已删除"
    return data
