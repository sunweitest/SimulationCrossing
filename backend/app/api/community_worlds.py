"""社区分享世界（/api/community/worlds*）：公开浏览 + 详情（不要求登录）

只有「已审核通过 + 作者点了分享」的自建世界才会出现在这里；
作者取消分享、世界被下架/驳回/删除后立刻 404。
（与 community.py 的世界点击/投票/天梯互补，路由不冲突。）
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.world_reviews import display_name
from app.core.database import get_db
from app.models.models import CustomWorld, User, WorldReview

router = APIRouter(prefix="/api/community", tags=["社区分享"])


def _excerpt(text: str, limit: int = 110) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit] + "…"


async def _shared_world_or_404(db: AsyncSession, world_id: int) -> CustomWorld:
    w = await db.get(CustomWorld, world_id)
    if not w or not w.is_shared or w.status != "approved":
        raise HTTPException(status_code=404, detail="这个世界还没有公开分享，或者已经下架了")
    return w


@router.get("/worlds", summary="社区分享世界列表")
async def list_shared_worlds(
    sort: str = Query("new", description="new 最新 / hot 最热（按游玩次数）"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    conds = [CustomWorld.is_shared == True, CustomWorld.status == "approved"]  # noqa: E712
    order = (
        (CustomWorld.play_count.desc(), CustomWorld.shared_at.desc())
        if sort == "hot"
        else (CustomWorld.shared_at.desc(), CustomWorld.id.desc())
    )
    rows = (
        await db.execute(
            select(CustomWorld, User)
            .join(User, User.id == CustomWorld.user_id, isouter=True)
            .where(*conds)
            .order_by(*order)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    total = (await db.execute(select(func.count(CustomWorld.id)).where(*conds))).scalar_one()

    ids = [str(w.id) for w, _ in rows]
    rating_map: dict[str, dict] = {}
    if ids:
        rs = (
            await db.execute(
                select(WorldReview.world_ref, func.count(WorldReview.id), func.avg(WorldReview.rating))
                .where(WorldReview.world_type == "community", WorldReview.world_ref.in_(ids))
                .group_by(WorldReview.world_ref)
            )
        ).all()
        rating_map = {
            ref: {"count": int(c), "avg": round(float(a), 1) if a is not None else None}
            for ref, c, a in rs
        }

    worlds = []
    for w, u in rows:
        r = rating_map.get(str(w.id)) or {}
        worlds.append(
            {
                "id": w.id,
                "name": w.name,
                "tagline": w.tagline or "",
                "excerpt": _excerpt(w.worldview),
                "author": display_name(u),
                "timeline_count": len(w.timelines or []),
                "character_count": len(w.characters or []),
                "character_names": [c.get("name") for c in (w.characters or [])][:4],
                "play_count": int(w.play_count or 0),
                "shared_at": w.shared_at.isoformat() if w.shared_at else None,
                "avg": r.get("avg"),
                "review_count": r.get("count", 0),
            }
        )
    return {"total": int(total), "worlds": worlds}


@router.get("/worlds/{world_id}", summary="社区世界详情")
async def get_shared_world(world_id: int, db: AsyncSession = Depends(get_db)):
    w = await _shared_world_or_404(db, world_id)
    u = await db.get(User, w.user_id)

    rows = (
        await db.execute(
            select(func.count(WorldReview.id), func.avg(WorldReview.rating)).where(
                WorldReview.world_type == "community", WorldReview.world_ref == str(w.id)
            )
        )
    ).one()
    return {
        "id": w.id,
        "name": w.name,
        "tagline": w.tagline or "",
        "worldview": w.worldview,
        "author": display_name(u),
        "timelines": [
            {"name": t.get("name"), "desc": t.get("desc") or ""} for t in (w.timelines or [])
        ],
        "characters": [
            {
                "name": c.get("name"),
                "gender": c.get("gender"),
                "age": c.get("age"),
                "rank": c.get("rank") or "",
                "background": c.get("background") or "",
                "mission_title": ((c.get("mission") or {}) or {}).get("title"),
            }
            for c in (w.characters or [])
        ],
        "play_count": int(w.play_count or 0),
        "shared_at": w.shared_at.isoformat() if w.shared_at else None,
        "avg": round(float(rows[1]), 1) if rows[1] is not None else None,
        "review_count": int(rows[0] or 0),
    }
