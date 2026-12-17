"""玩家自建世界（/api/custom-worlds）

规则（与产品确认过的口径一致）：
- 只有登录用户能建；只有创建者本人能看见（别人的世界一律 404，不暴露存在）；
- 每个用户最多 3 个世界；每天最多提交 5 次审核（新建/修改/重审都算一次）；
- 提交后先按角色预生成使命（每角色 1 次），再交给 qwen-plus 审核；
  审核通过 = approved（可玩），不通过 = rejected（给类别 + 20 字原因，可改后重提）；
  审核服务不可用时不是放行，而是 pending_review（可点「重新审核」）；
- 世界名不能和公共世界/其他人的自建世界重名（对局用 novel 字段记世界名，重名会串）。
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
from app.models.models import CustomWorld, NovelConfig, User
from app.services.custom_world import find_timeline
from app.services.game_service import GameService
from app.services.moderation import check_world

logger = logging.getLogger("custom_worlds")

router = APIRouter(prefix="/api/custom-worlds", tags=["自建世界"])

MAX_WORLDS = 3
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


# ── 入参校验 ──────────────────────────────────────────────────────────────
GENDERS = {"男", "女", "其他"}


class WorldTimelineIn(BaseModel):
    name: str = Field(min_length=2, max_length=12)
    desc: str = Field(default="", max_length=60)
    opening_scene: str = Field(min_length=30, max_length=300)


class WorldCharacterIn(BaseModel):
    name: str = Field(min_length=1, max_length=12)
    gender: str = Field(default="男")
    age: int = Field(default=25, ge=1, le=120)
    rank: str = Field(default="", max_length=16)
    background: str = Field(min_length=20, max_length=300)

    @field_validator("gender")
    @classmethod
    def _gender(cls, v: str) -> str:
        v = (v or "男").strip()
        if v not in GENDERS:
            raise ValueError("性别只能是 男 / 女 / 其他")
        return v


class WorldIn(BaseModel):
    name: str = Field(min_length=2, max_length=12)
    tagline: str = Field(default="", max_length=24)
    worldview: str = Field(min_length=50, max_length=1500)
    timelines: list[WorldTimelineIn] = Field(min_length=1, max_length=3)
    characters: list[WorldCharacterIn] = Field(min_length=1, max_length=4)

    @field_validator("name", "tagline", "worldview")
    @classmethod
    def _strip(cls, v: str) -> str:
        return (v or "").strip()


# ── 序列化 ────────────────────────────────────────────────────────────────
def _world_out(w: CustomWorld, include_content: bool = True) -> dict:
    base = {
        "id": w.id,
        "name": w.name,
        "tagline": w.tagline or "",
        "status": w.status,
        "review_category": w.review_category,
        "review_reason": w.review_reason,
        "reviewed_by": w.reviewed_by,
        "reviewed_at": w.reviewed_at.isoformat() if w.reviewed_at else None,
        "created_at": w.created_at.isoformat() if w.created_at else None,
        "updated_at": w.updated_at.isoformat() if w.updated_at else None,
        "timeline_count": len(w.timelines or []),
        "character_count": len(w.characters or []),
        "is_shared": bool(w.is_shared),
        "shared_at": w.shared_at.isoformat() if w.shared_at else None,
        "play_count": int(w.play_count or 0),
    }
    if include_content:
        base.update(
            {
                "worldview": w.worldview,
                "timelines": w.timelines or [],
                "characters": [
                    {
                        "name": c.get("name"),
                        "gender": c.get("gender"),
                        "age": c.get("age"),
                        "rank": c.get("rank"),
                        "background": c.get("background"),
                        "mission_title": ((c.get("mission") or {}) or {}).get("title"),
                    }
                    for c in (w.characters or [])
                ],
            }
        )
    return base


# ── 审核 / 配额 / 使命 ────────────────────────────────────────────────────
def _moderation_text(payload: WorldIn) -> str:
    lines = [f"世界名：{payload.name}"]
    if payload.tagline:
        lines.append(f"副标题：{payload.tagline}")
    lines.append(f"世界观：{payload.worldview}")
    for tl in payload.timelines:
        lines.append(
            f"时间节点：{tl.name}｜{tl.desc}｜开局场景：{tl.opening_scene}"
        )
    for c in payload.characters:
        lines.append(
            f"角色：{c.name}｜{c.gender}｜{c.age}岁｜{c.rank}｜{c.background}"
        )
    return "\n".join(lines)


async def _check_daily_review_quota(user_id: int) -> None:
    key = f"world_review:{user_id}:{date.today().isoformat()}"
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
        logger.warning("WORLD_QUOTA_REDIS_FAIL: %s", exc)


async def _validate_names(
    db: AsyncSession, user_id: int, name: str, exclude_id: Optional[int] = None
) -> None:
    public = (
        await db.execute(select(NovelConfig.id).where(NovelConfig.name == name))
    ).first()
    if public:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"「{name}」已经是站内公共世界，换个名字吧",
        )
    stmt = select(CustomWorld.id).where(CustomWorld.name == name)
    if exclude_id:
        stmt = stmt.where(CustomWorld.id != exclude_id)
    dup = (await db.execute(stmt)).first()
    if dup:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"已经有叫「{name}」的自建世界了，换个名字吧",
        )


async def _build_characters(payload: WorldIn, prev: Optional[list] = None) -> list[dict]:
    """给每个角色预生成使命；编辑时同一角色（姓名/身份/背景没变）复用旧使命，不重复花钱。"""
    old = {
        (c.get("name"), c.get("rank"), c.get("background")): c.get("mission")
        for c in (prev or [])
        if (c or {}).get("mission")
    }
    tl_names = "、".join(t.name for t in payload.timelines)
    first_tl = payload.timelines[0]
    world_setting = (
        f"世界：{payload.name}" + (f"｜{payload.tagline}" if payload.tagline else "")
        + f"\n世界观：{payload.worldview}"
        + f"\n时间节点：{tl_names}（如「{first_tl.name}」：{first_tl.desc}）"
    )
    result: list[dict] = []
    for c in payload.characters:
        key = (c.name, c.rank, c.background)
        mission = old.get(key)
        if not mission:
            mission = await GameService.generate_custom_mission(
                {
                    "name": c.name,
                    "rank": c.rank or "未知",
                    "age": c.age,
                    "gender": c.gender,
                    "background": c.background,
                    "novel": payload.name,
                    "timeline": tl_names,
                    "world_setting": world_setting,
                }
            )
        result.append(
            {
                "name": c.name,
                "gender": c.gender,
                "age": c.age,
                "rank": c.rank or "未知",
                "background": c.background,
                "mission": mission,
            }
        )
    return result


async def _apply_review(w: CustomWorld, payload: WorldIn) -> str:
    """跑审核并写状态，返回给前端的提示语。"""
    verdict = await check_world(_moderation_text(payload))
    w.reviewed_at = now_cn()
    if verdict["verdict"] == "clean":
        w.status = "approved"
        w.review_category = "none"
        w.review_reason = None
        w.reviewed_by = f"auto:{settings.MODERATION_MODEL}"
        return "审核通过，可以开始游玩了"
    if verdict["verdict"] == "violation":
        w.status = "rejected"
        w.review_category = verdict.get("category") or "other"
        w.review_reason = (verdict.get("reason") or "内容不符合规范")[:200]
        w.reviewed_by = f"auto:{settings.MODERATION_MODEL}"
        return f"审核未通过：{w.review_reason}（修改后可重新提交）"
    # unavailable：不放行，进待审队列
    w.status = "pending_review"
    w.review_category = "unavailable"
    w.review_reason = verdict.get("reason") or "审核服务暂时不可用"
    w.reviewed_by = None
    return "审核服务暂时不可用，世界已保存为待审核，稍后可点「重新审核」"


async def _owned_world(db: AsyncSession, user: User, world_id: int) -> CustomWorld:
    w = await db.get(CustomWorld, world_id)
    if not w or w.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="世界不存在")
    return w


# ── 接口 ──────────────────────────────────────────────────────────────────
@router.get("", summary="我的自建世界")
async def list_my_worlds(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    rows = (
        await db.execute(
            select(CustomWorld)
            .where(CustomWorld.user_id == user.id)
            .order_by(CustomWorld.updated_at.desc())
        )
    ).scalars().all()
    return {
        "worlds": [_world_out(w) for w in rows],
        "limits": {
            "max_worlds": MAX_WORLDS,
            "max_reviews_per_day": MAX_REVIEWS_PER_DAY,
            "name": "2-12 字",
            "worldview": "50-1500 字",
            "timelines": "1-3 个，开场 30-300 字",
            "characters": "1-4 个，背景 20-300 字",
        },
    }


@router.post("", status_code=status.HTTP_201_CREATED, summary="创建自建世界（含使命生成 + 审核）")
async def create_world(
    payload: WorldIn,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    count = (
        await db.execute(
            select(func.count(CustomWorld.id)).where(CustomWorld.user_id == user.id)
        )
    ).scalar_one()
    if count >= MAX_WORLDS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"最多只能建 {MAX_WORLDS} 个世界，先删掉不用的再建",
        )
    await _validate_names(db, user.id, payload.name)
    await _check_daily_review_quota(user.id)

    characters = await _build_characters(payload)
    w = CustomWorld(
        user_id=user.id,
        name=payload.name,
        tagline=payload.tagline,
        worldview=payload.worldview,
        timelines=[t.model_dump() for t in payload.timelines],
        characters=characters,
        status="pending_review",
    )
    message = await _apply_review(w, payload)
    db.add(w)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="世界名重复，换一个吧")
    await db.refresh(w)
    return {"message": message, "world": _world_out(w)}


@router.put("/{world_id}", summary="修改自建世界（会重新审核）")
async def update_world(
    world_id: int,
    payload: WorldIn,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    w = await _owned_world(db, user, world_id)
    await _validate_names(db, user.id, payload.name, exclude_id=world_id)
    await _check_daily_review_quota(user.id)

    characters = await _build_characters(payload, prev=w.characters or [])
    w.name = payload.name
    w.tagline = payload.tagline
    w.worldview = payload.worldview
    w.timelines = [t.model_dump() for t in payload.timelines]
    w.characters = characters
    message = await _apply_review(w, payload)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="世界名重复，换一个吧")
    await db.refresh(w)
    return {"message": message, "world": _world_out(w)}


@router.post("/{world_id}/recheck", summary="重新审核（待审 / 被驳回的世界）")
async def recheck_world(
    world_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    w = await _owned_world(db, user, world_id)
    await _check_daily_review_quota(user.id)
    payload = WorldIn(
        name=w.name,
        tagline=w.tagline or "",
        worldview=w.worldview,
        timelines=w.timelines or [],
        characters=[
            {
                "name": c.get("name"),
                "gender": c.get("gender") or "男",
                "age": c.get("age") or 25,
                "rank": c.get("rank") or "",
                "background": c.get("background") or "",
            }
            for c in (w.characters or [])
        ],
    )
    characters = await _build_characters(payload, prev=w.characters or [])
    w.characters = characters
    message = await _apply_review(w, payload)
    await db.commit()
    await db.refresh(w)
    return {"message": message, "world": _world_out(w)}


@router.delete("/{world_id}", summary="删除自建世界")
async def delete_world(
    world_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    w = await _owned_world(db, user, world_id)
    await db.delete(w)
    await db.commit()
    return {"message": "已删除。已有存档还留着，但世界里设定的背景不会再注入剧情"}


@router.post("/{world_id}/share", summary="分享到社区（其他登录用户可以体验）")
async def share_world(
    world_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    w = await _owned_world(db, user, world_id)
    if w.status != "approved":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="只有审核通过的世界才能分享到社区")
    dup_pub = (
        await db.execute(select(NovelConfig).where(NovelConfig.name == w.name))
    ).scalar_one_or_none()
    if dup_pub:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="这个名字已经是站内公共世界了，改个名字再分享")
    dup_shared = (
        await db.execute(
            select(CustomWorld).where(
                CustomWorld.is_shared == True,  # noqa: E712
                CustomWorld.name == w.name,
                CustomWorld.id != w.id,
            )
        )
    ).scalar_one_or_none()
    if dup_shared:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="社区里已经有同名世界了，改个名字再分享")
    if not w.is_shared:
        w.is_shared = True
        w.shared_at = now_cn()
        await db.commit()
        await db.refresh(w)
    return {"message": f"已把「{w.name}」上架到社区分享，其他人现在可以体验了", "world": _world_out(w)}


@router.post("/{world_id}/unshare", summary="取消分享（从社区下架，自己的世界仍可玩）")
async def unshare_world(
    world_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    w = await _owned_world(db, user, world_id)
    if w.is_shared:
        w.is_shared = False
        w.shared_at = None
        await db.commit()
        await db.refresh(w)
    return {"message": f"已取消分享「{w.name}」，其他人将无法再体验", "world": _world_out(w)}
