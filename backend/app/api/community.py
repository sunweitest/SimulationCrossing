"""社区功能：世界卡点击埋点、想看世界的投票、天梯排行榜"""
from __future__ import annotations

import hashlib
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, func, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.models import (
    CharacterTimeline,
    ChoiceHistory,
    SceneHistory,
    User,
    GameSession,
    NovelConfig,
    PresetCharacter,
    TimelineConfig,
    WorldClickEvent,
    WorldSuggestion,
    WorldSuggestionVote,
    WorldVote,
)
from app.core.timeutil import now_cn
from datetime import timedelta
from app.services.quota import client_ip
from app.services.moderation import check_suggestion

router = APIRouter(prefix="/api/community", tags=["社区"])

# 候选题材：还没有做、但用户可能想要的
VOTE_CANDIDATES = [
    {"name": "商鞅变法", "hint": "前 356 秦国朝堂：变法还是守旧"},
    {"name": "张骞出使西域", "hint": "前 138 被扣匈奴：使命与去留"},
    {"name": "昭君出塞", "hint": "前 33 长安：谁去，换数十年边关"},
    {"name": "玄武门之变", "hint": "626 长安：兄弟一战的清晨"},
    {"name": "澶渊之盟", "hint": "1004 澶州：岁币换百年和平"},
    {"name": "土木堡之变", "hint": "1449 京师：南迁还是死守"},
    {"name": "虎门销烟", "hint": "1839 广州：钦差与洋商对峙"},
    {"name": "马关谈判", "hint": "1895 马关：赔款、割地，签不签"},
]


def _voter_key(request: Request, user: Optional[object]) -> str:
    if user is not None:
        return f"u:{getattr(user, 'id', 0)}"
    ip = client_ip(request) or "unknown"
    return "ip:" + hashlib.sha256(ip.encode()).hexdigest()[:24]


# --------------------------------------------------------------- 世界角色
@router.get("/world/{novel}/characters", summary="世界的全部角色")
async def list_world_characters(novel: str, db: AsyncSession = Depends(get_db)):
    """
    角色选择页数据：预设角色 + 小人物 + 头像 + 可玩节点。

    - **权限**：公开
    - **返回**：`{"novel": ..., "characters": [{name, rank, age, gender, is_minor, image, timelines[]}]}`
    """
    chars = (
        await db.execute(
            select(PresetCharacter)
            .where(PresetCharacter.novel == novel)
            .order_by(PresetCharacter.is_minor, PresetCharacter.id)
        )
    ).scalars().all()
    if not chars:
        raise HTTPException(status_code=404, detail="该世界暂无角色")

    tl_order = dict(
        (
            await db.execute(
                select(TimelineConfig.name, TimelineConfig.sort_order)
                .join(NovelConfig, NovelConfig.id == TimelineConfig.novel_id)
                .where(NovelConfig.name == novel)
            )
        ).all()
    )

    ids = [c.id for c in chars]
    links = (
        await db.execute(
            select(CharacterTimeline).where(CharacterTimeline.character_id.in_(ids))
        )
    ).scalars().all()
    by_char: dict[int, list[CharacterTimeline]] = {}
    for l in links:
        by_char.setdefault(l.character_id, []).append(l)

    out = []
    for c in chars:
        tls = sorted(by_char.get(c.id, []), key=lambda x: tl_order.get(x.timeline, 99))
        out.append(
            {
                "name": c.name,
                "gender": c.gender or "",
                "age": c.age or 0,
                "rank": c.rank or "",
                "background": c.background or "",
                "starting_points": c.starting_points or 0,
                "is_minor": bool(c.is_minor),
                "image": c.image or "",
                "timelines": [
                    {"name": t.timeline, "background": t.background or ""} for t in tls
                ],
            }
        )
    return {"novel": novel, "characters": out}


# --------------------------------------------------------------- 点击埋点
class WorldClickIn(BaseModel):
    """世界点击埋点入参。

    novel 允许缺省（保持旧的 400「缺少 novel」语义），但类型必须是字符串、
    长度 ≤64：对象/布尔/数组一律 422，避免脏值进统计维度。
    """
    novel: Optional[str] = Field(default=None, max_length=64)


@router.post("/world-click", summary="记录世界点击")
async def track_world_click(
    payload: WorldClickIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """
    埋点：用户点开某个世界。

    - **权限**：公开（登录则记录 `user_id`，否则记 IP 并标为游客）
    - **请求体**：`novel`（字符串，≤64 字）；缺字段返回 `400`，类型不对返回 `422`
    - **说明**：只做统计，不校验世界是否真实存在（历史数据兼容）
    """
    novel = (payload.novel or "").strip()
    if not novel:
        raise HTTPException(status_code=400, detail="缺少 novel")
    db.add(
        WorldClickEvent(
            novel=novel[:64],
            user_id=getattr(user, "id", None),
            is_guest=user is None,
            client_ip=client_ip(request),
        )
    )
    await db.commit()
    return {"ok": True}


@router.get("/world-clicks", summary="世界点击排行")
async def world_clicks(db: AsyncSession = Depends(get_db)):
    """
    各世界被点开的次数。

    - **权限**：公开
    - **返回**：近 30 天与累计计数，按累计倒序
    """
    total = dict(
        (await db.execute(
            select(WorldClickEvent.novel, func.count()).group_by(WorldClickEvent.novel)
        )).all()
    )
    cutoff = now_cn() - timedelta(days=30)
    recent = dict(
        (
            await db.execute(
                select(WorldClickEvent.novel, func.count())
                .where(WorldClickEvent.created_at >= cutoff)
                .group_by(WorldClickEvent.novel)
            )
        ).all()
    )
    return {
        "total": sorted(
            [
                {"novel": k, "clicks": v, "clicks_30d": recent.get(k, 0)}
                for k, v in total.items()
            ],
            key=lambda x: -x["clicks"],
        ),
    }


# --------------------------------------------------------------- 投票
@router.get("/world-votes", summary="世界投票结果")
async def list_world_votes(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """
    角色/世界投票的当前得票与候选。

    - **权限**：公开
    - **返回**：`candidates[]` 与 `total_votes`
    """
    rows = (
        await db.execute(select(WorldVote.world_name, func.count()).group_by(WorldVote.world_name))
    ).all()
    counts = {name: n for name, n in rows}
    key = _voter_key(request, user)
    mine = {
        v.world_name
        for v in (
            await db.execute(select(WorldVote).where(WorldVote.voter_key == key))
        ).scalars().all()
    }
    items = [
        {**c, "votes": counts.get(c["name"], 0), "voted": c["name"] in mine}
        for c in VOTE_CANDIDATES
    ]
    items.sort(key=lambda x: -x["votes"])
    # 只统计当前候选的票（旧候选改名/下架后的历史票不计入总数）
    return {
        "candidates": items,
        "my_votes": sorted(mine),
        "total_votes": sum(i["votes"] for i in items),
    }


@router.post("/world-vote", summary="给世界投票")
async def vote_world(
    payload: dict,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """
    投票（同一身份重复投同一项只记一次）。

    - **权限**：公开
    - **请求体**：`novel`
    - **错误**：`400` 参数缺失；`429` 投票过于频繁
    """
    name = (payload or {}).get("world_name")
    if not name or name not in {c["name"] for c in VOTE_CANDIDATES}:
        raise HTTPException(status_code=400, detail="不在候选列表里")
    key = _voter_key(request, user)
    exists = (
        await db.execute(
            select(WorldVote).where(WorldVote.voter_key == key, WorldVote.world_name == name)
        )
    ).scalar_one_or_none()
    if exists:
        await db.delete(exists)
        await db.commit()
        return {"ok": True, "voted": False}
    db.add(WorldVote(world_name=name, user_id=getattr(user, "id", None), voter_key=key))
    await db.commit()
    return {"ok": True, "voted": True}


# --------------------------------------------------------------- 想穿越的世界（用户提交）
SUGGESTION_MAX_PER_DAY = 3
SUGGESTION_MAX_OPEN = 5


class SuggestionIn(BaseModel):
    """世界名 + 背景与人物的一两句话"""

    title: str = Field(..., min_length=2, max_length=24, description="世界名，例如「明朝锦衣卫」")
    summary: str = Field(
        ..., min_length=10, max_length=300, description="时代/地点、有哪些人、想演什么"
    )


def _author_name(nickname: Optional[str], user_id: Optional[int]) -> str:
    if nickname:
        return nickname
    if user_id:
        return f"闯关者{user_id:04d}"
    return "匿名"


@router.get("/suggestions", summary="用户提的世界与票数")
async def list_suggestions(
    request: Request,
    sort: str = "hot",
    limit: int = 20,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """
    用户提交的「想穿越的世界」，按票数或时间排序。

    - **权限**：公开
    - **参数**：`sort=hot|new`，`limit`（1-50）
    """
    limit = max(1, min(limit, 50))
    vote_count = func.count(WorldSuggestionVote.id).label("votes")
    stmt = (
        select(WorldSuggestion, vote_count, User.nickname)
        .outerjoin(WorldSuggestionVote, WorldSuggestionVote.suggestion_id == WorldSuggestion.id)
        .outerjoin(User, User.id == WorldSuggestion.user_id)
        .where(WorldSuggestion.status != "rejected")
        .group_by(WorldSuggestion.id, User.nickname)
    )
    if sort == "new":
        stmt = stmt.order_by(desc(WorldSuggestion.created_at))
    else:
        stmt = stmt.order_by(desc("votes"), desc(WorldSuggestion.created_at))
    rows = (await db.execute(stmt.limit(limit))).all()

    key = _voter_key(request, user)
    mine = {
        v.suggestion_id
        for v in (
            await db.execute(
                select(WorldSuggestionVote).where(WorldSuggestionVote.voter_key == key)
            )
        ).scalars().all()
    }

    items = [
        {
            "id": s.id,
            "title": s.title,
            "summary": s.summary,
            "votes": int(votes or 0),
            "voted": s.id in mine,
            "status": s.status,
            "author": _author_name(nickname, s.user_id),
            "is_mine": bool(user and s.user_id == getattr(user, "id", None)),
            "created_at": s.created_at.isoformat() if s.created_at else None,
        }
        for s, votes, nickname in rows
    ]
    return {"items": items, "total": len(items), "can_submit": user is not None}


@router.post("/suggestions", status_code=201, summary="提交一个想穿越的世界")
async def create_suggestion(
    payload: SuggestionIn,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """
    提交一个世界（必须登录）。

    - **权限**：登录用户
    - **错误**：`401` 未登录；`409` 重名（引导去点赞）；`429` 今天提交超过 3 个；
      `400` 已排队 5 个未处理
    """
    if user is None:
        raise HTTPException(status_code=401, detail="登录后才能提交想穿越的世界")

    title = " ".join(payload.title.split())
    summary = " ".join(payload.summary.split())
    if len(title) < 2 or len(summary) < 10:
        raise HTTPException(status_code=400, detail="世界名至少 2 个字，背景与人物至少 10 个字")

    dup = (
        await db.execute(
            select(WorldSuggestion).where(
                func.lower(WorldSuggestion.title) == title.lower(),
                WorldSuggestion.status != "rejected",
            )
        )
    ).scalars().first()
    if dup:
        raise HTTPException(
            status_code=409,
            detail={"message": "已经有人提过这个了，去给它点个赞吧", "id": dup.id},
        )

    day_ago = now_cn() - timedelta(days=1)
    recent = (
        await db.execute(
            select(func.count())
            .select_from(WorldSuggestion)
            .where(WorldSuggestion.user_id == user.id, WorldSuggestion.created_at >= day_ago)
        )
    ).scalar_one()
    if recent >= SUGGESTION_MAX_PER_DAY:
        raise HTTPException(status_code=429, detail=f"今天已经提交 {SUGGESTION_MAX_PER_DAY} 个了，明天再来")

    open_count = (
        await db.execute(
            select(func.count())
            .select_from(WorldSuggestion)
            .where(WorldSuggestion.user_id == user.id, WorldSuggestion.status == "open")
        )
    ).scalar_one()
    if open_count >= SUGGESTION_MAX_OPEN:
        raise HTTPException(status_code=400, detail=f"你已经排队了 {SUGGESTION_MAX_OPEN} 个，等作者先处理")

    # 内容审核（qwen-plus + 本地词表）：低俗、恐怖惊悚、暴力血腥、广告等一律不收
    verdict = await check_suggestion(f"{title}\n{summary}")
    if verdict["verdict"] == "violation":
        raise HTTPException(
            status_code=400,
            detail=f"提交未通过审核：{verdict.get('reason') or '内容不符合规范'}。低俗、恐怖惊悚等题材不会收录，换个方向再提吧",
        )
    if verdict["verdict"] != "clean":
        raise HTTPException(
            status_code=503,
            detail="审核服务暂时不可用，稍后再提交（内容没有丢，等会儿再点一次）",
        )

    item = WorldSuggestion(user_id=user.id, title=title, summary=summary)
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return {"id": item.id, "title": item.title, "summary": item.summary, "votes": 0, "voted": False}


@router.post("/suggestions/{suggestion_id}/vote", summary="给用户提的世界点赞/取消")
async def vote_suggestion(
    suggestion_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """
    点赞是开关（同一身份对同一条只算一票）；提交必须登录，点赞不要求。

    - **权限**：公开
    - **错误**：`404` 不存在或已下线
    """
    item = (
        await db.execute(select(WorldSuggestion).where(WorldSuggestion.id == suggestion_id))
    ).scalar_one_or_none()
    if item is None or item.status == "rejected":
        raise HTTPException(status_code=404, detail="这个世界不存在")

    key = _voter_key(request, user)
    existing = (
        await db.execute(
            select(WorldSuggestionVote).where(
                WorldSuggestionVote.suggestion_id == suggestion_id,
                WorldSuggestionVote.voter_key == key,
            )
        )
    ).scalar_one_or_none()

    if existing:
        await db.delete(existing)
        await db.commit()
        voted = False
    else:
        db.add(
            WorldSuggestionVote(
                suggestion_id=suggestion_id,
                user_id=getattr(user, "id", None),
                voter_key=key,
            )
        )
        await db.commit()
        voted = True

    votes = (
        await db.execute(
            select(func.count())
            .select_from(WorldSuggestionVote)
            .where(WorldSuggestionVote.suggestion_id == suggestion_id)
        )
    ).scalar_one()
    return {"ok": True, "voted": voted, "votes": int(votes)}


# --------------------------------------------------------------- 天梯
@router.get("/ladder", summary="天梯榜")
async def ladder(
    world: Optional[str] = None,
    limit: int = 20,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user),
):
    """
    按世界统计最高分 / 平均分 / 参与人数，并给出各世界的高分存档。

    - **权限**：公开（带登录态时会给自己的记录打 `is_me`）
    - **玩家名**：只返回昵称（未设置时兜底为「闯关者 + 用户 id」），**不返回邮箱和手机号**
    - **注意**：返回的高分存档 id 只能看到「积分/成就」摘要；直接读存档详情仍受归属校验（`403`）
    """
    limit = max(1, min(limit, 100))
    q = select(
        GameSession.novel,
        func.count(GameSession.id).label("sessions"),
        func.count(func.distinct(GameSession.user_id)).label("players"),
        func.max(GameSession.points).label("top_points"),
        func.avg(GameSession.points).label("avg_points"),
    ).group_by(GameSession.novel)
    worlds = [
        {
            "novel": r.novel,
            "sessions": int(r.sessions),
            "players": int(r.players),
            "top_points": int(r.top_points or 0),
            "avg_points": round(float(r.avg_points or 0), 1),
        }
        for r in (await db.execute(q)).all()
    ]
    worlds.sort(key=lambda x: (-x["top_points"], -x["sessions"]))

    # 已下架的世界不参与榜单（存档仍保留，只是不再露出入口）
    from app.models.models import NovelConfig
    active = set((await db.execute(
        select(NovelConfig.name).where(NovelConfig.is_active.is_(True))
    )).scalars().all())
    worlds = [w for w in worlds if w["novel"] in active]

    tq = (
        select(GameSession, User.id, User.nickname)
        .outerjoin(User, User.id == GameSession.user_id)
        .order_by(desc(GameSession.points), desc(GameSession.updated_at))
    )
    tq = tq.where(GameSession.novel.in_(active))
    if world and world not in ("", "all"):
        tq = tq.where(GameSession.novel == world)
    tq = tq.limit(limit)

    def display_name(user_id, nickname) -> str:
        # 老用户注册时没有昵称：用「闯关者 + 四位 id」兜底，稳定且不含个人信息
        if user_id is None:
            return "游客"
        return nickname or f"闯关者{user_id:04d}"

    top = [
        {
            "rank": i + 1,
            "session_id": s.id,
            "player": display_name(uid, nick),
            "is_guest": uid is None,
            "is_me": bool(current_user and uid == current_user.id),
            "character_name": s.character_name,
            "character_rank": s.character_rank,
            "novel": s.novel,
            "timeline": s.timeline,
            "points": s.points,
            "is_shared": bool(s.is_shared),
            "updated_at": s.updated_at.isoformat() if s.updated_at else None,
        }
        for i, (s, uid, nick) in enumerate((await db.execute(tq)).all())
    ]
    return {"worlds": worlds, "top": top, "world": world or "all"}


@router.get("/shared/{session_id}/dialog", summary="查看分享存档的对话记录")
async def shared_dialog(
    session_id: int,
    db: AsyncSession = Depends(get_db),
):
    """
    公开只读对话记录。

    - **权限**：无需登录；仅当存档所有者已开启分享、且世界仍上架时返回
    - **隐私**：只返回玩家昵称/角色/世界/积分与回合记录，不含邮箱、手机号、user_id
    - **错误**：未分享、世界已下架或不存在一律 `404`（不泄露存档是否存在）
    """
    row = (await db.execute(
        select(GameSession, User.nickname)
        .outerjoin(User, User.id == GameSession.user_id)
        .where(GameSession.id == session_id)
    )).first()
    not_found = HTTPException(status_code=404, detail="分享的存档不存在或已取消分享")
    if not row:
        raise not_found
    s, nick = row
    if not s.is_shared:
        raise not_found
    novel = (await db.execute(select(NovelConfig).where(NovelConfig.name == s.novel))).scalar_one_or_none()
    if not novel or not novel.is_active:
        raise not_found

    if s.user_id is None:
        player = "游客"
    else:
        player = nick or f"闯关者{s.user_id:04d}"

    scenes = (await db.execute(
        select(SceneHistory)
        .where(SceneHistory.game_session_id == session_id)
        .order_by(SceneHistory.turn_index.asc(), SceneHistory.id.asc())
    )).scalars().all()
    choices = (await db.execute(
        select(ChoiceHistory).where(ChoiceHistory.game_session_id == session_id)
    )).scalars().all()
    choice_by_turn = {c.turn_index: c.choice for c in choices}

    return {
        "session": {
            "session_id": s.id,
            "player": player,
            "is_guest": s.user_id is None,
            "novel": s.novel,
            "timeline": s.timeline,
            "character_name": s.character_name,
            "character_rank": s.character_rank,
            "points": s.points,
            "shared_at": s.shared_at.isoformat() if s.shared_at else None,
            "updated_at": s.updated_at.isoformat() if s.updated_at else None,
        },
        "turns": [
            {
                "turn_index": sc.turn_index,
                "action": choice_by_turn.get(sc.turn_index),
                "scene": sc.scene_description or "",
                "scene_image": sc.scene_image,
                "points_awarded": sc.points_awarded or 0,
                "created_at": sc.created_at.isoformat() if sc.created_at else None,
            }
            for sc in scenes
        ],
    }
