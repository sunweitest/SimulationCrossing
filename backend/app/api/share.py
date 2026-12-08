"""公开分享战报：快照白名单、随机 token、可撤销。

设计约束（见 docs/产品自传播战报技术实现方案.md）：
- 公开接口只认 token，不回传 session id / user id / 行动历史 / 私密状态；
- 快照显式组装，不复制 GameSession；
- 撤销后 API 与 /s/ OG 页同步 404；
- 任意回合可分享（ending_type: in_progress / dead / ended_by_user）；
- 每用户每分钟最多 1 次创建请求。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import logging
import re
from datetime import datetime
from typing import Optional

import redis.asyncio as redis
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.game import _load_owned_session
from app.core.config import settings
from app.core.database import get_db
from app.api.deps import get_current_user
from app.core.timeutil import now_cn
from app.models.models import GameSession, SceneHistory, ShareCard, User

logger = logging.getLogger("share")

router = APIRouter(prefix="/api/share", tags=["share"])
owner_router = APIRouter(prefix="/api/game", tags=["share"])
site_router = APIRouter(tags=["share"])

SITE_URL = (getattr(settings, "SITE_URL", "") or "https://www.wanchuanyue.com").rstrip("/")
SHARE_COOLDOWN_SECONDS = 60
DISCLAIMER = "AI 生成剧情；每次挑战都会不同"

# 世界封面：OG 预览用静态图，避免为一张预览图引入 Pillow 和字体授权问题
WORLD_SLUGS = {
    "三国演义": "sanguo", "水浒传": "shuihu", "明代": "mingdai", "清代": "qingdai",
    "西游记": "xiyou", "金瓶梅": "jinpingmei", "废土末世": "wasteland",
    "红楼梦": "hongloumeng", "封神演义": "fengshen", "武侠江湖": "wuxia",
    "仙侠修真": "xianxia", "大唐长安·天宝末年": "datang",
}


def _token_for(share_id: int) -> str:
    """确定性 token：只有服务端密钥能算出，无法枚举，重复点击也能还原同一链接。"""
    mac = hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        f"share-card:{share_id}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(mac[:24]).rstrip(b"=").decode()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _clean(text: Optional[str], limit: int) -> str:
    collapsed = re.sub(r"\s+", " ", (text or "")).strip()
    return collapsed[:limit]


def _clip(text: Optional[str], limit: int) -> str:
    """到句子边界再收尾，宁可短一点也不半句话说一半。"""
    collapsed = re.sub(r"\s+", " ", (text or "")).strip()
    if len(collapsed) <= limit:
        return collapsed
    head = collapsed[:limit]
    cut = max(head.rfind("。"), head.rfind("！"), head.rfind("？"), head.rfind("」"))
    return (collapsed[: cut + 1] if cut >= limit * 0.5 else head.rstrip() + "…")


SUMMARY_PROMPT = """你在给一局 AI 互动小说写「战报摘要」，发布页会显示这段文字。

要求：
- 100–160 字，第三人称，写成一段连贯的叙述，不要分点、不要小标题；
- 交代：玩家扮演谁、做了什么关键选择、付出了什么代价、这一局停在哪里；
- 只写已发生的事，不评价好坏，不加"玩家"二字，不用 Markdown，不剧透未发生的剧情。

【世界】{novel} · {timeline}
【角色】{name}（{rank}）
【使命】{mission}
【回合数】{turns}
【最近剧情】
{scenes}
"""


async def _auto_summary(db: AsyncSession, game_session: GameSession, turns: int) -> str:
    """让模型把整局压成一段摘要；失败则退回按句子边界截断。"""
    rows = (
        await db.execute(
            select(SceneHistory.scene_description)
            .where(SceneHistory.game_session_id == game_session.id)
            .order_by(SceneHistory.turn_index.desc())
            .limit(8)
        )
    ).scalars().all()
    scenes = "\n\n".join(_clip(s, 500) for s in reversed(rows)) or ""
    mission = game_session.mission_state or {}
    prompt = SUMMARY_PROMPT.format(
        novel=game_session.novel,
        timeline=game_session.timeline,
        name=game_session.character_name,
        rank=game_session.character_rank or "无名之辈",
        mission=" → ".join(mission.get("stages") or []) or "（无）",
        turns=turns,
        scenes=_clip(scenes, 3000),
    )
    try:
        from app.services.game_service import get_provider

        provider = get_provider()
        if not hasattr(provider, "_acreate"):
            raise RuntimeError("provider 不支持 _acreate")
        resp = await provider._acreate(
            model=settings.DEEPSEEK_MODEL,
            messages=[
                {"role": "system", "content": "你是克制、准确的战报编辑，只输出摘要正文。"},
                {"role": "user", "content": prompt},
            ],
            stream=False,
            temperature=0.7,
            max_tokens=400,
            timeout=15,
            extra_body={"thinking": {"type": "disabled"}},
        )
        text = (resp.choices[0].message.content or "").strip()
        text = re.sub(r"\s+", " ", text)
        if len(text) >= 40:
            return _clip(text, 300)
        logger.warning("SHARE_SUMMARY_SHORT: %s", text[:80])
    except Exception as exc:  # noqa: BLE001
        logger.warning("SHARE_SUMMARY_FAIL: %s", exc)
    last = ((game_session.current_scene or {}).get("scene_description") or "")
    return _clip(last, 400)


async def _enforce_cooldown(request: Request, key: str) -> None:
    client = redis.Redis(
        host=settings.REDIS_HOST,
        port=settings.REDIS_PORT,
        db=settings.REDIS_DB,
        decode_responses=True,
    )
    try:
        redis_key = f"share_rl:{key}"
        count = await client.incr(redis_key)
        if count == 1:
            await client.expire(redis_key, SHARE_COOLDOWN_SECONDS)
        if count > 1:
            ttl = await client.ttl(redis_key)
            raise HTTPException(
                status_code=429,
                detail="生成战报太频繁了，请稍后再试",
                headers={"Retry-After": str(max(ttl, 1))},
            )
    finally:
        await client.aclose()


def _ending_type(game_session: GameSession) -> str:
    mission = game_session.mission_state or {}
    status = str(mission.get("status") or "")
    if status == "dead":
        return "dead"
    if status == "ended":
        return "ended_by_user"
    return "in_progress"


def _titles(novel: str, name: Optional[str], turns: int, ending: str, show_name: bool) -> str:
    who = name if (name and show_name) else ""
    if ending == "dead":
        return f"{who or '无名氏'}死在第 {turns} 回合"
    if ending == "ended_by_user":
        return f"{who or '无名氏'}的故事停在第 {turns} 回合"
    if who:
        return f"第 {turns} 回合 · {who}在{novel}改变了什么"
    return f"第 {turns} 回合 · {novel}里的这一步"


def _snapshot(
    game_session: GameSession,
    turns: int,
    ending: str,
    title: Optional[str],
    summary: Optional[str],
    show_character_name: bool,
    auto_summary: Optional[str] = None,
) -> dict:
    name = game_session.character_name
    scene = ((game_session.current_scene or {}).get("scene_description") or "")
    ending_text = _clean(summary, 300) or auto_summary or _clip(scene, 400)
    achievements = [a if isinstance(a, str) else str(a) for a in (game_session.achievements or [])][:3]
    return {
        "title": _clean(title, 40) or _titles(
            game_session.novel, name, turns, ending, show_character_name
        ),
        "world": game_session.novel,
        "timeline": game_session.timeline,
        "character_name": name if show_character_name else None,
        "character_rank": game_session.character_rank,
        "mode": game_session.mode or "fun",
        "turns": turns,
        "points": int(game_session.points or 0),
        "achievements": achievements,
        "ending_type": ending,
        "ending_text": ending_text,
        "summary_edited": bool(_clean(summary, 300)),
        "summary_by": "user" if _clean(summary, 300) else "ai",
        "created_at": now_cn().isoformat(timespec="seconds"),
        "disclaimer": DISCLAIMER,
    }


def _challenge_config(game_session: GameSession, show_character_name: bool) -> dict:
    preset = (game_session.character_type or "") == "preset"
    return {
        "novel": game_session.novel,
        "timeline": game_session.timeline,
        "mode": game_session.mode or "fun",
        "character_type": game_session.character_type or "custom",
        "character_name": game_session.character_name if (preset and show_character_name) else None,
    }


@owner_router.post("/session/{session_id}/share")
async def create_share(
    request: Request,
    session_id: int,
    payload: dict | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user),
):
    payload = payload or {}
    game_session = await _load_owned_session(db, session_id, current_user)

    turns = (
        await db.execute(
            select(func.max(SceneHistory.turn_index)).where(
                SceneHistory.game_session_id == session_id
            )
        )
    ).scalar() or 0
    if turns < 1:
        raise HTTPException(status_code=400, detail="至少完成一个回合才能生成战报")

    owner_key = f"user:{current_user.id}" if current_user else f"session:{session_id}"
    await _enforce_cooldown(request, owner_key)

    show_name = bool(payload.get("show_character_name", True))
    ended_by_user = bool(payload.get("ended_by_user", False))
    if ended_by_user:
        mission = dict(game_session.mission_state or {})
        if str(mission.get("status") or "") not in ("dead", "ended"):
            mission["status"] = "ended"
            game_session.mission_state = mission
            game_session.updated_at = now_cn()

    ending = _ending_type(game_session)
    card = (
        await db.execute(
            select(ShareCard).where(
                ShareCard.game_session_id == session_id, ShareCard.status == "active"
            )
        )
    ).scalar_one_or_none()

    user_summary = payload.get("summary")
    auto_summary = None
    if not _clean(user_summary, 300):
        auto_summary = await _auto_summary(db, game_session, turns)
        logger.info("SHARE_SUMMARY: session=%s turns=%s ai=%s", session_id, turns, bool(auto_summary))

    snapshot = _snapshot(
        game_session,
        turns,
        ending,
        payload.get("title"),
        user_summary,
        show_name,
        auto_summary=auto_summary,
    )
    challenge = _challenge_config(game_session, show_name)

    if card is None:
        card = ShareCard(
            game_session_id=session_id,
            owner_user_id=current_user.id if current_user else None,
            public_token_hash="pending",
            snapshot=snapshot,
            challenge_config=challenge,
            status="active",
        )
        db.add(card)
        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            card = (
                await db.execute(
                    select(ShareCard).where(
                        ShareCard.game_session_id == session_id, ShareCard.status == "active"
                    )
                )
            ).scalar_one()
    else:
        # 快照可刷新（玩家改了标题/摘要，或又玩了几回合），token 不变
        card.snapshot = snapshot
        card.challenge_config = challenge

    token = _token_for(card.id)
    card.public_token_hash = _token_hash(token)
    await db.commit()
    await db.refresh(card)

    logger.info("SHARE_CREATED: share_id=%s session=%s ending=%s turns=%s", card.id, session_id, ending, turns)
    return {
        "share_id": card.id,
        "token": token,
        "share_url": f"{SITE_URL}/share/{token}",
        "og_url": f"{SITE_URL}/s/{token}",
        "snapshot": snapshot,
        "challenge_config": challenge,
    }


@owner_router.delete("/session/{session_id}/share/{share_id}", status_code=204)
async def revoke_share(
    session_id: int,
    share_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user),
):
    game_session = await _load_owned_session(db, session_id, current_user)
    card = (
        await db.execute(
            select(ShareCard).where(
                ShareCard.id == share_id, ShareCard.game_session_id == game_session.id
            )
        )
    ).scalar_one_or_none()
    if card is None or card.status != "active":
        raise HTTPException(status_code=404, detail="分享不存在或已撤销")
    card.status = "revoked"
    card.revoked_at = now_cn()
    await db.commit()
    logger.info("SHARE_REVOKED: share_id=%s session=%s", share_id, session_id)
    return None


async def _active_card(db: AsyncSession, token: str) -> ShareCard:
    card = (
        await db.execute(
            select(ShareCard).where(
                ShareCard.public_token_hash == _token_hash(token), ShareCard.status == "active"
            )
        )
    ).scalar_one_or_none()
    if card is None:
        raise HTTPException(status_code=404, detail="分享不存在或已撤销")
    return card


@router.get("/{token}")
async def get_public_share(token: str, db: AsyncSession = Depends(get_db)):
    card = await _active_card(db, token)
    return {
        "snapshot": card.snapshot,
        "challenge_config": card.challenge_config,
        "created_at": card.created_at.isoformat(timespec="seconds") if card.created_at else None,
    }


@site_router.get("/s/{token}", response_class=HTMLResponse)
async def share_og_page(token: str, db: AsyncSession = Depends(get_db)):
    try:
        card = await _active_card(db, token)
    except HTTPException:
        return HTMLResponse(
            "<!doctype html><meta charset=\"utf-8\"><title>战报不存在</title>"
            "<p>这份战报已被撤销或不存在。</p>",
            status_code=404,
            headers={"X-Robots-Tag": "noindex"},
        )

    snap = card.snapshot or {}
    title = html.escape(str(snap.get("title") or "战报"))
    desc = html.escape(
        str(snap.get("ending_text") or "")[:160]
        or f"{snap.get('world', '')} · 第 {snap.get('turns', 0)} 回合"
    )
    slug = WORLD_SLUGS.get(str(snap.get("world") or ""), "sanguo")
    image = f"{SITE_URL}/images/hero/{slug}.webp"
    page_url = f"{SITE_URL}/share/{token}"

    body = f"""<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · 穿越模拟</title>
<meta name="description" content="{desc}">
<meta property="og:type" content="article">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
<meta property="og:image" content="{image}">
<meta property="og:url" content="{page_url}">
<meta name="twitter:card" content="summary_large_image">
<link rel="canonical" href="{page_url}">
<meta http-equiv="refresh" content="0; url={page_url}">
</head><body>
<p><a href="{page_url}">查看战报：{title}</a></p>
</body></html>"""
    return HTMLResponse(
        body,
        headers={"Cache-Control": "public, max-age=60", "X-Robots-Tag": "noindex"},
    )
