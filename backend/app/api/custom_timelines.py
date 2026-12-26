"""玩家自定义时间节点（/api/custom-timelines）

- 只有登录用户能建；只有创建者本人可见（别人的节点一律 404）；
- 节点挂在某个官方世界下，只能搭配「自定义角色」开局；预设角色仍用官方节点；
- 每人每个世界最多 10 个节点；每天最多提交 5 次审核（新建/修改/重审都算）；
- 提交即 qwen-plus 审核（fail closed）：通过 = approved，违规 = rejected（可改后重提），
  审核服务不可用 = pending_review（可点「重新审核」）；
- 开场白选填：留空（或改了设定没改开场白）时在审核通过后由 AI 生成并存库。
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Optional

import redis.asyncio as redis

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_active_user
from app.core.config import settings
from app.core.database import get_db
from app.core.timeutil import now_cn
from app.models.models import CustomTimeline, NovelConfig, TimelineConfig, User
from app.services.custom_timeline import generate_opening
from app.services.moderation import check_world

logger = logging.getLogger("custom_timelines")

router = APIRouter(prefix="/api/custom-timelines", tags=["自定义时间节点"])

MAX_PER_WORLD = 10
MAX_REVIEWS_PER_DAY = 5

_redis: Optional[redis.Redis] = None


def _get_redis() -> redis.Redis:
    global _redis
    if _redis is None:
        _redis = redis.Redis(
            host=settings.REDIS_HOST,
            port=settings.REDIS_PORT,
            db=settings.REDIS_DB,
            decode_responses=True,
        )
    return _redis


class TimelineIn(BaseModel):
    novel: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=2, max_length=12)
    setting: str = Field(min_length=30, max_length=600)
    opening: str = Field(default="", max_length=400)

    @field_validator("novel", "name", "setting", "opening")
    @classmethod
    def _strip(cls, v: str) -> str:
        return (v or "").strip()


def _out(t: CustomTimeline) -> dict:
    return {
        "id": t.id,
        "novel": t.novel,
        "name": t.name,
        "setting": t.setting,
        "opening": t.opening or "",
        "status": t.status,
        "review_category": t.review_category,
        "review_reason": t.review_reason,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
    }


async def _check_daily_review_quota(user_id: int) -> None:
    key = f"timeline_review:{user_id}:{date.today().isoformat()}"
    try:
        client = _get_redis()
        n = await client.incr(key)
        if n == 1:
            await client.expire(key, 26 * 3600)
        if n > MAX_REVIEWS_PER_DAY:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"今天提交审核的次数已用完（每天 {MAX_REVIEWS_PER_DAY} 次），明天再来",
            )
    except HTTPException:
        raise
    except Exception as exc:  # Redis 挂了不拦人，只记日志
        logger.warning("TIMELINE_QUOTA_REDIS_FAIL: %s", exc)


async def _validate(db: AsyncSession, user_id: int, payload: TimelineIn,
                    exclude_id: Optional[int] = None) -> None:
    world = (
        await db.execute(
            select(NovelConfig.id).where(
                NovelConfig.name == payload.novel, NovelConfig.is_active.is_(True)
            )
        )
    ).first()
    if not world:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="世界不存在")

    # 不跟官方时间节点重名（对局按节点名记，重名会混）
    official = (
        await db.execute(
            select(TimelineConfig.id)
            .join(NovelConfig, NovelConfig.id == TimelineConfig.novel_id)
            .where(NovelConfig.name == payload.novel, TimelineConfig.name == payload.name)
        )
    ).first()
    if official:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"「{payload.name}」已经是这个世界的官方时间节点，换个名字吧",
        )

    stmt = select(CustomTimeline.id).where(
        CustomTimeline.user_id == user_id,
        CustomTimeline.novel == payload.novel,
        CustomTimeline.name == payload.name,
    )
    if exclude_id:
        stmt = stmt.where(CustomTimeline.id != exclude_id)
    if (await db.execute(stmt)).first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"你已经有一个叫「{payload.name}」的时间节点了，换个名字吧",
        )


def _moderation_text(novel: str, name: str, setting: str, opening: str) -> str:
    text = f"所属官方世界（仅作定位，不参与审核）：{novel}\n时间节点：{name}\n节点设定：{setting}"
    if opening:
        text += f"\n开场白：{opening}"
    return text


async def _apply_review(t: CustomTimeline, opening: str) -> str:
    """跑审核并写状态（不生成开场白，由调用方在通过后处理）。"""
    verdict = await check_world(_moderation_text(t.novel, t.name, t.setting, opening))
    t.reviewed_at = now_cn()
    if verdict["verdict"] == "clean":
        t.status = "approved"
        t.review_category = "none"
        t.review_reason = None
        return "审核通过，可以选这个时间节点开局了"
    if verdict["verdict"] == "violation":
        t.status = "rejected"
        t.review_category = verdict.get("category") or "other"
        t.review_reason = (verdict.get("reason") or "内容不符合规范")[:200]
        return f"审核未通过：{t.review_reason}（修改后可重新提交）"
    t.status = "pending_review"
    t.review_category = "unavailable"
    t.review_reason = verdict.get("reason") or "审核服务暂时不可用"
    return "审核服务暂时不可用，已保存为待审核，稍后可点「重新审核」"


async def _owned(db: AsyncSession, user: User, timeline_id: int) -> CustomTimeline:
    t = await db.get(CustomTimeline, timeline_id)
    if not t or t.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="时间节点不存在")
    return t


# ── 接口 ──────────────────────────────────────────────────────────────────
@router.get("", summary="我的时间节点")
async def list_my_timelines(
    novel: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    stmt = select(CustomTimeline).where(CustomTimeline.user_id == user.id)
    if novel:
        stmt = stmt.where(CustomTimeline.novel == novel)
    stmt = stmt.order_by(CustomTimeline.updated_at.desc())
    rows = (await db.execute(stmt)).scalars().all()
    return {
        "timelines": [_out(t) for t in rows],
        "limits": {
            "max_per_world": MAX_PER_WORLD,
            "max_reviews_per_day": MAX_REVIEWS_PER_DAY,
            "name": "2-12 字",
            "setting": "30-600 字",
            "opening": "选填，最多 400 字",
        },
    }


@router.post("", status_code=status.HTTP_201_CREATED, summary="创建时间节点（审核 + 生成开场白）")
async def create_timeline(
    payload: TimelineIn,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    count = (
        await db.execute(
            select(func.count(CustomTimeline.id)).where(
                CustomTimeline.user_id == user.id, CustomTimeline.novel == payload.novel
            )
        )
    ).scalar_one()
    if count >= MAX_PER_WORLD:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"每个世界最多 {MAX_PER_WORLD} 个自定义时间节点，先删掉不用的再建",
        )
    await _validate(db, user.id, payload)
    await _check_daily_review_quota(user.id)

    t = CustomTimeline(
        user_id=user.id,
        novel=payload.novel,
        name=payload.name,
        setting=payload.setting,
        opening=payload.opening or None,
        status="pending_review",
    )
    message = await _apply_review(t, payload.opening)
    if t.status == "approved" and not t.opening:
        opening = await generate_opening(t.novel, t.name, t.setting)
        if opening:
            t.opening = opening
    db.add(t)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="时间节点名称重复，换一个吧")
    await db.refresh(t)
    return {"message": message, "timeline": _out(t)}


@router.put("/{timeline_id}", summary="修改时间节点（会重新审核）")
async def update_timeline(
    timeline_id: int,
    payload: TimelineIn,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    t = await _owned(db, user, timeline_id)
    if payload.novel != t.novel:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="时间节点不能改到别的世界")
    await _validate(db, user.id, payload, exclude_id=timeline_id)
    await _check_daily_review_quota(user.id)

    setting_changed = payload.setting != t.setting
    old_opening = t.opening or ""
    t.name = payload.name
    t.setting = payload.setting
    # 开场白：用户改了就用新的；留空或改了设定但没动开场白（多半是上次 AI 写的）→ 重新生成
    t.opening = payload.opening or None
    message = await _apply_review(t, payload.opening)
    if t.status == "approved":
        need_open = (not t.opening) or (setting_changed and payload.opening == old_opening)
        if need_open:
            opening = await generate_opening(t.novel, t.name, t.setting)
            if opening:
                t.opening = opening
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="时间节点名称重复，换一个吧")
    await db.refresh(t)
    return {"message": message, "timeline": _out(t)}


@router.post("/{timeline_id}/recheck", summary="重新审核（待审 / 被驳回）")
async def recheck_timeline(
    timeline_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    t = await _owned(db, user, timeline_id)
    await _check_daily_review_quota(user.id)
    message = await _apply_review(t, t.opening or "")
    if t.status == "approved" and not t.opening:
        opening = await generate_opening(t.novel, t.name, t.setting)
        if opening:
            t.opening = opening
    await db.commit()
    await db.refresh(t)
    return {"message": message, "timeline": _out(t)}


@router.delete("/{timeline_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除时间节点")
async def delete_timeline(
    timeline_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    t = await _owned(db, user, timeline_id)
    await db.delete(t)
    await db.commit()
