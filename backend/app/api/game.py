import asyncio
import time
import logging
import json
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
import redis.asyncio as redis
from redis.exceptions import RedisError
from app.core.config import settings
from app.core.timeutil import now_cn
from app.services.pro_engine import ProEngine, enabled_for
from app.services.quota import charge_units, consume_pro_trial, get_quota_status, is_paid_user
from app.services.campaigns import (
    apply_resolution as apply_campaign_resolution,
    beat_of as campaign_beat_of,
    character as campaign_character,
    context as campaign_context,
    detail as campaign_detail,
    cover_image as campaign_cover_image,
    initial_state as campaign_initial_state,
    all_packs as campaign_all_packs,
    summary as campaign_summary,
    load_pack as campaign_load_pack,
)
from app.services import moderation


def _campaign_list_fields(session) -> dict:
    """我的游戏列表用：战役名 + 当前幕，非战役局全部返回 None。"""
    if not getattr(session, "campaign_id", None):
        return {}
    pack = campaign_load_pack(session.campaign_id, session.campaign_version)
    if not pack:
        return {}
    state = session.campaign_state or {}
    beat = campaign_beat_of(pack, state) or {}
    return {
        "campaign_id": session.campaign_id,
        "campaign_title": pack.get("title"),
        "campaign_beat": beat.get("title"),
        "campaign_beat_index": int(state.get("beat_index") or 0) + 1,
        "campaign_beat_count": len(pack.get("beats") or []),
        "campaign_finished": bool(state.get("finished")),
    }


async def _attach_custom_world(db, game_session, character_info: dict) -> dict:
    """给 system prompt 挂背景：自建世界挂 world_setting，官方世界挂 world_intro。

    世界被删 / 被下架 / 未过审就不注入（老存档还能玩，但退回通用设定）。
    """
    if not getattr(game_session, "custom_world_id", None):
        # 官方世界：把「世界简介」交给模型当作主旨/时代基调的背景（不作硬性指令）
        novel = (character_info or {}).get("novel") or getattr(game_session, "novel", None)
        if novel:
            row = (
                await db.execute(select(NovelConfig.intro).where(NovelConfig.name == novel))
            ).first()
            if row and row[0]:
                character_info["world_intro"] = row[0]
        return character_info
    world = await db.get(CustomWorld, game_session.custom_world_id)
    if not world or world.status != "approved":
        return character_info
    # 作者取消分享后，别人的存档不再注入世界设定（自己的不受影响）
    if not world.is_shared and world.user_id != game_session.user_id:
        return character_info
    tl = find_timeline(world.timelines or [], game_session.timeline)
    character_info["world_setting"] = world_setting_text(
        world.name, world.tagline or "", world.worldview, tl
    )
    return character_info


async def _attach_custom_timeline(db, game_session, character_info: dict) -> dict:
    """给 system prompt 挂「时间节点设定」（玩家自建，仅本人可用）。

    节点被删 / 未过审就不注入（老存档还能玩，但退回通用设定）。
    """
    tid = getattr(game_session, "custom_timeline_id", None)
    if not tid:
        return character_info
    row = await db.get(CustomTimeline, tid)
    if not row or row.status != "approved":
        return character_info
    if game_session.user_id is not None and row.user_id != game_session.user_id:
        return character_info
    character_info["timeline_setting"] = timeline_setting_text(
        row.novel, row.name, row.setting, row.opening
    )
    return character_info


def _campaign_view(pack: dict, state: dict) -> dict:
    """下发给前端的战役视图：只有公开进度，不含 NPC 私密目标。"""
    beat = campaign_beat_of(pack, state) or {}
    return {
        "id": pack.get("id"),
        "version": pack.get("version", 1),
        "title": pack.get("title"),
        "beat": beat.get("id"),
        "beat_title": beat.get("title"),
        "beat_objective": beat.get("objective"),
        "beat_index": int((state or {}).get("beat_index") or 0) + 1,
        "beat_count": len(pack.get("beats") or []),
        "nodes": (state or {}).get("nodes") or {},
        "rewritten": bool((state or {}).get("rewritten")),
        "finished": bool((state or {}).get("finished")),
        "sources": [s.get("title") for s in (pack.get("source_manifest") or [])],
        "cover": pack.get("cover"),
    }


def _campaign_context_for(session) -> dict | None:
    if not getattr(session, "campaign_id", None):
        return None
    pack = campaign_load_pack(session.campaign_id, session.campaign_version)
    if not pack:
        return None
    state = session.campaign_state or campaign_initial_state(pack)
    return campaign_context(pack, state, state.get("player_role") or "")


async def _save_campaign_state(db, session, plan) -> dict:
    pack = campaign_load_pack(session.campaign_id, session.campaign_version)
    if not pack:
        return {}
    state = apply_campaign_resolution(pack, session.campaign_state or {}, plan.campaign_update or {})
    session.campaign_state = state
    await db.commit()
    return _campaign_view(pack, state)
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, delete, update, text
from app.core.database import get_db, release_db
from app.api.deps import get_current_user, get_current_active_user
from app.models.models import User, GameSession, SceneHistory, ChoiceHistory, NovelConfig, TimelineConfig, CustomWorld, CustomTimeline, ActionExchange
from app.services.custom_timeline import timeline_setting_text
from app.services.custom_world import find_timeline, world_setting_text
from app.schemas.schemas import (
    GameSessionCreate, GameSessionResponse, UserAction,
    Scene, GameStateResponse, GameSessionListItem,
    CharacterInfoResponse, CharacterEntry, NovelTimelineResponse, RewindRequest,
    ShareSessionRequest,
    ExchangeActionResponse, ExchangeInfoResponse,
)
from sqlalchemy.orm import selectinload
from app.services.game_service import GameService, get_provider
from app.services.scene_image_matcher import get_matcher
from app.services.sfx_matcher import get_sfx_matcher
from typing import Optional

logger = logging.getLogger("game_api")

router = APIRouter(prefix="/api/game", tags=["游戏"])


async def _claim_anonymous_session(db: AsyncSession, game_session: GameSession, current_user) -> None:
    """游客存档在登录后归到该用户名下。

    没有这一步，登录前创建的会话 user_id 仍是 NULL，登录后再操作会判成
    「无权访问」（403），用户看到的就是「登录后进度没保存」。
    """
    if current_user is None or game_session.user_id is not None:
        return
    game_session.user_id = current_user.id
    await db.commit()
    logger.info("SESSION_CLAIMED: session_id=%d new_owner=%d", game_session.id, current_user.id)


async def _load_owned_session(
    db: AsyncSession, session_id: int, current_user
) -> GameSession:
    """按 id 取存档并校验归属：别人的存档一律 403，游客不读登录用户的存档。

    所有「按 id 取存档」的只读接口都必须走这里。之前各接口各写一遍，
    漏掉校验就会变成 IDOR（BUG-001）。
    """
    result = await db.execute(select(GameSession).where(GameSession.id == session_id))
    game_session = result.scalar_one_or_none()
    if not game_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="游戏会话不存在",
        )

    # 登录用户接手自己登录前的游客存档
    await _claim_anonymous_session(db, game_session, current_user)

    if game_session.user_id is not None:
        if current_user is None or game_session.user_id != current_user.id:
            logger.warning(
                "SESSION_AUTHZ_DENY: session_id=%d owner=%s requester=%s",
                session_id,
                game_session.user_id,
                current_user.id if current_user else "guest",
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="无权访问此游戏会话",
            )
    return game_session


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def _next_turn_index(db: AsyncSession, session_id: int) -> int:
    """下一回合序号（0 = 开局，之后每次行动 +1）。
    """
    result = await db.execute(
        select(func.max(SceneHistory.turn_index)).where(SceneHistory.game_session_id == session_id)
    )
    current_max = result.scalar()
    return 0 if current_max is None else current_max + 1


@router.get("/characters", summary="预设角色列表（管理）")
async def get_available_characters(
    novel: Optional[str] = None,
    timeline: Optional[str] = None,
    db: AsyncSession = Depends(get_db)
):
    """
    管理后台用的角色列表，含完整时间线条目。

    - **权限**：`X-Admin-Key`
    - **参数**：`novel`、`timeline` 可选过滤
    """
    return await GameService.get_available_characters(db, novel=novel, timeline=timeline)


@router.get("/novels", response_model=list[NovelTimelineResponse], summary="小说列表")
async def get_novels(db: AsyncSession = Depends(get_db)):
    """
    管理后台的世界列表。

    - **权限**：`X-Admin-Key`
    - **返回**：`NovelResponse[]`（含时间节点）
    """
    result = await db.execute(
        select(NovelConfig)
        .options(selectinload(NovelConfig.timelines))
        .where(NovelConfig.is_active.is_(True))
        .order_by(NovelConfig.sort_order, NovelConfig.id)
    )
    novels = result.scalars().all()
    return [
        NovelTimelineResponse(
            novel_id=n.id,
            novel_name=n.name,
            description=n.description,
            intro=getattr(n, "intro", None),
            timelines=[t.name for t in sorted(n.timelines, key=lambda x: x.sort_order)],
            pro_available=enabled_for(n.name),
        )
        for n in novels
    ]


@router.get("/quota", summary="查询今日剩余次数")
async def get_my_quota(
    request: Request,
    session_id: Optional[int] = None,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user),
):
    """
    游戏界面右上角「剩 N 次」的数据源。

    - **权限**：公开（未登录按 IP 计，登录后按账号计）
    - **返回**：`used_today` / `daily_limit` / `remaining` / `unlimited` / `extra` / `logged_in`
    - **计费规则**：每日 0 点（Asia/Shanghai）重置；游客 5 次/天，登录 8 次/天；
      追加次数（`extra`）与包月不限（`unlimited`）优先消耗
    """
    client = redis.Redis(
        host=settings.REDIS_HOST,
        port=settings.REDIS_PORT,
        db=settings.REDIS_DB,
        decode_responses=True,
    )
    try:
        status = await get_quota_status(client, request, current_user)
        status["bonus_actions"] = 0
        if current_user is not None and session_id:
            s = (await db.execute(
                select(GameSession).where(GameSession.id == session_id, GameSession.user_id == current_user.id)
            )).scalar_one_or_none()
            if s:
                status["bonus_actions"] = int(s.bonus_actions or 0)
        return status
    except RedisError as exc:
        logger.warning("QUOTA_UNAVAILABLE: %s", exc)
        # Redis 挂了不影响游戏，前端按“未知”处理
        return {
            "is_guest": current_user is None,
            "daily_limit": None,
            "used_today": 0,
            "daily_remaining": None,
            "extra_quota": 0,
            "is_unlimited": False,
            "remaining": None,
            "bonus_actions": 0,
            "unavailable": True,
        }
    finally:
        await client.aclose()




EXCHANGE_PRICE = 50          # 积分 / 1 次行动
EXCHANGE_DAILY_LIMIT = 10    # 每人每天最多兑换次数

BAN_MESSAGE = "账号因发布违规内容已被封禁。如有异议请联系作者 QQ 1306344250 申诉。"
ACTION_REJECT_MESSAGE = "这段行动没通过内容审核，换个说法再试试。"
ACTION_FLAG_LIMIT = 3
ACTION_FLAG_WINDOW = 24 * 3600


async def _record_action_flag(user_id: int) -> int:
    """24 小时内累计的审核命中次数（Redis，从第一次命中起算 24h）。

    Redis 不可用时返回 1：只拦这一条行动、不封号，避免误伤。
    """
    client = redis.Redis(
        host=settings.REDIS_HOST,
        port=settings.REDIS_PORT,
        db=settings.REDIS_DB,
        decode_responses=True,
    )
    try:
        key = f"action_flag:{user_id}"
        n = int(await client.incr(key))
        if n == 1 or (await client.ttl(key)) < 0:
            await client.expire(key, ACTION_FLAG_WINDOW)
        return n
    except RedisError as exc:
        logger.warning("ACTION_FLAG_UNAVAILABLE: user_id=%s %s", user_id, exc)
        return 1
    finally:
        await client.aclose()


def _is_free_action(game_session, action_text: str) -> bool:
    """点选项不花钱；手打的一句话算自由行动。"""
    import re as _re
    scene = game_session.current_scene or {}
    choices = scene.get("choices") or []
    norm = lambda s: _re.sub(r"\s+", "", s or "")  # noqa: E731
    texts = set()
    for c in choices:
        if isinstance(c, str):
            texts.add(norm(c))
        elif isinstance(c, dict):
            texts.add(norm(c.get("text") or c.get("action") or ""))
    return norm(action_text) not in texts


async def _guard_free_action(db, game_session, action_text: str, current_user):
    """封禁检查 + 自由行动的内容审核。返回本回合应扣的积分（选项行动返回 0）。"""
    if current_user is not None and not current_user.is_active:
        raise HTTPException(status_code=403, detail={
            "code": "account_banned", "message": BAN_MESSAGE, "contact_qq": "1306344250"})

    if not _is_free_action(game_session, action_text):
        return 0

    cost = int(settings.FREE_ACTION_POINTS)
    if (game_session.points or 0) < cost:
        raise HTTPException(status_code=400, detail={
            "code": "not_enough_points",
            "message": f"自由行动需要 {cost} 积分，当前只有 {game_session.points or 0}。"
                       "可以先点选项行动攒积分。",
            "cost": cost, "points": game_session.points or 0})

    await release_db(db)
    flagged, category, reason = await moderation.check_action(action_text)
    if not flagged:
        return cost

    # 第一次只拦这一条行动，24 小时内累计 3 次才封号
    strikes = 1 if current_user is None else await _record_action_flag(current_user.id)
    if current_user is not None and strikes >= ACTION_FLAG_LIMIT:
        from datetime import datetime
        current_user.is_active = False
        current_user.banned_at = datetime.now()
        current_user.ban_reason = f"{category}:{reason}"[:200]
        await db.commit()
        # 封禁后清掉计数，解封后重新计数
        try:
            cl = redis.Redis(host=settings.REDIS_HOST, port=settings.REDIS_PORT,
                             db=settings.REDIS_DB, decode_responses=True)
            await cl.delete(f"action_flag:{current_user.id}")
            await cl.aclose()
        except RedisError as exc:
            logger.warning("ACTION_FLAG_CLEAR_FAILED: %s", exc)
        logger.warning("ACCOUNT_BANNED: user_id=%s category=%s strikes=%s reason=%.60s",
                       current_user.id, category, strikes, reason)
        raise HTTPException(status_code=403, detail={
            "code": "account_banned", "message": BAN_MESSAGE, "contact_qq": "1306344250"})

    logger.info("ACTION_REJECTED: user_id=%s category=%s strikes=%s/%s reason=%.60s",
                current_user.id if current_user else None, category, strikes,
                ACTION_FLAG_LIMIT, reason)
    raise HTTPException(status_code=400, detail={
        "code": "action_rejected",
        "message": f"{ACTION_REJECT_MESSAGE}（24 小时内第 {strikes}/{ACTION_FLAG_LIMIT} 次，满 {ACTION_FLAG_LIMIT} 次会封禁账号）",
        "strikes": strikes, "limit": ACTION_FLAG_LIMIT})


def _apply_free_cost(new_scene, cost: int):
    """自由行动的积分从本回合得分里净扣，前端只加一次 points_awarded。"""
    if cost:
        new_scene["game_update"]["points_awarded"] -= cost
        new_scene["game_update"]["free_action_cost"] = cost


@router.post("/session", response_model=GameSessionResponse, summary="创建对局", responses={404: {"description": "世界或时间节点不存在"}})
async def create_game_session(
    data: GameSessionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user)
):
    """
    开一局新游戏，生成第一幕并写入存档。

    - **权限**：公开；登录后创建的对局绑定到账号（游客对局 `user_id` 为空）
    - **请求体**：`character.character_type` 为 `preset` 时按 世界+角色+时间节点 取设定；
      为 `custom` 时用请求里的 姓名/性别/年龄/身份/背景，并**按背景现拟一条使命**（LLM，失败有兜底）
    - **返回**：会话 id、角色信息、首幕场景（含选项与使命状态）
    - **错误**：`404` 世界或时间节点不存在；`422` 参数缺失（预设角色也要求传 gender/age）
    """
    character = data.character
    mode = (data.mode or "fun").strip().lower()
    if mode not in ("fun", "pro"):
        raise HTTPException(status_code=400, detail="mode 只能是 fun 或 pro")

    # 自建世界：校验归属 + 审核状态；角色/时间节点从世界里取（不信任前端传的内容）
    custom_world_row = None
    custom_world_char = None
    custom_world_tl = None
    if data.custom_world_id:
        if current_user is None:
            raise HTTPException(status_code=401, detail="请先登录再玩自建世界")
        custom_world_row = await db.get(CustomWorld, data.custom_world_id)
        if not custom_world_row:
            raise HTTPException(status_code=404, detail="世界不存在")
        is_world_owner = custom_world_row.user_id == current_user.id
        # 非作者：只有「已分享 + 已通过」的社区世界可以玩
        if not is_world_owner and not (custom_world_row.is_shared and custom_world_row.status == "approved"):
            raise HTTPException(status_code=404, detail="世界不存在")
        if custom_world_row.status != "approved":
            raise HTTPException(status_code=400, detail="这个世界还没通过审核，先回去看看审核结果")
        if mode != "fun":
            raise HTTPException(status_code=400, detail="自建世界暂只开放娱乐模式")
        for c in (custom_world_row.characters or []):
            if (c or {}).get("name") == character.name:
                custom_world_char = c
                break
        if not custom_world_char:
            raise HTTPException(status_code=400, detail="这个世界里没有这个角色")
        custom_world_tl = find_timeline(custom_world_row.timelines or [], character.timeline)
        if not custom_world_tl:
            raise HTTPException(status_code=400, detail="这个世界里没有这个时间节点")
        character.novel = custom_world_row.name
        character.character_type = "custom"
        g = custom_world_char.get("gender") or "男"
        character.gender = {"男": "男性", "女": "女性"}.get(g, g)
        character.age = custom_world_char.get("age") or character.age
        character.rank = custom_world_char.get("rank") or character.rank
        character.background = custom_world_char.get("background") or character.background

    # 自定义时间节点：仅本人 + 已过审 + 只能配自定义角色 + 不能和自建世界/战役叠加
    custom_timeline_row = None
    if data.custom_timeline_id:
        if current_user is None:
            raise HTTPException(status_code=401, detail="请先登录再玩自定义时间节点")
        custom_timeline_row = await db.get(CustomTimeline, data.custom_timeline_id)
        if not custom_timeline_row or custom_timeline_row.user_id != current_user.id:
            raise HTTPException(status_code=404, detail="时间节点不存在")
        if custom_timeline_row.status != "approved":
            raise HTTPException(status_code=400, detail="这个时间节点还没通过审核，先回去看看审核结果")
        if data.custom_world_id:
            raise HTTPException(status_code=400, detail="自建世界已自带时间节点，不能再叠加自定义节点")
        if data.campaign_id:
            raise HTTPException(status_code=400, detail="战役不支持自定义时间节点")
        if character.character_type != "custom":
            raise HTTPException(status_code=400, detail="自定义时间节点只能搭配自定义角色，预设角色请用官方节点")
        if character.novel != custom_timeline_row.novel:
            raise HTTPException(status_code=400, detail="这个时间节点不属于当前世界")
        character.timeline = custom_timeline_row.name

    # 战役模式：内容来自 content/campaigns/<id>.json，开局即专业模式
    pack = None
    campaign_state = None
    if data.campaign_id:
        pack = campaign_load_pack(data.campaign_id)
        if not pack:
            raise HTTPException(status_code=404, detail="战役不存在或尚未发布")
        role_id = (data.player_role_id or "").strip()
        if role_id not in (pack.get("player_roles") or []):
            raise HTTPException(status_code=400, detail="请选择这个战役里可扮演的角色")
        role = campaign_character(pack, role_id) or {}
        mode = "pro"
        character.novel = pack.get("world") or character.novel
        character.timeline = pack.get("timeline") or character.timeline
        character.character_type = "custom"
        character.name = role.get("name") or character.name
        character.rank = role.get("rank") or "未知"
        character.background = role.get("background") or character.background
        character.age = int(role.get("age") or character.age or 30)
        character.gender = role.get("gender") or character.gender or "男"
        # 战役角色与预设角色一样要有初始积分，否则开局 0 分连自由行动都点不了
        character.starting_points = int(role.get("starting_points") or 30)
        campaign_state = campaign_initial_state(pack)
        campaign_state["player_role"] = role_id

    if mode == "pro" and not (pack or enabled_for(character.novel)):
        raise HTTPException(status_code=400, detail="这个世界暂未开放专业模式")
    trial_granted = False
    if mode == "pro":
        # 专业模式一回合要 4-5 次模型调用，只对付费用户开放
        if current_user is None:
            raise HTTPException(
                status_code=403,
                detail={"code": "pro_login_required", "message": "专业模式需要登录并开通付费", "pricing": "/pricing"},
            )
        paid_client = redis.Redis(
            host=settings.REDIS_HOST, port=settings.REDIS_PORT,
            db=settings.REDIS_DB, decode_responses=True,
        )
        try:
            paid = await is_paid_user(paid_client, current_user)
        except RedisError as exc:
            logger.warning("PRO_PAID_CHECK_FAIL: %s", exc)
            paid = False
        finally:
            await paid_client.aclose()
        if not paid:
            # 未付费也能体验：已登录账号每天 1 局
            trial_client = redis.Redis(
                host=settings.REDIS_HOST, port=settings.REDIS_PORT,
                db=settings.REDIS_DB,
                decode_responses=True,
            )
            try:
                granted = await consume_pro_trial(trial_client, current_user)
            except RedisError as exc:
                logger.warning("PRO_TRIAL_CHECK_FAIL: %s", exc)
                granted = False
            finally:
                await trial_client.aclose()
            trial_granted = bool(granted)
            if not granted:
                raise HTTPException(
                    status_code=403,
                    detail={
                        "code": "pro_trial_used",
                        "message": "今天的 1 次专业模式体验已用完，开通后不限次数",
                        "pricing": "/pricing",
                    },
                )

    # 如果是预设角色，获取完整信息
    character_info = None
    if character.character_type == "preset":
        character_info = await GameService.get_preset_character(db,
            character.novel,
            character.name,
            character.timeline
        )
        if not character_info:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="预设角色不存在"
            )

    # 身份改成选填后，空字符串不能直接落库（提示词里会出现「身份：」后面空白）
    normalized_rank = " ".join((character.rank or "").split()) or "未知"

    session_character = {
        "name": character.name,
        "gender": character.gender,
        "age": character.age,
        "rank": normalized_rank,
        "background": character.background,
        "starting_points": character.starting_points
    }
    if character_info:
        session_character.update({
            "name": character_info["name"],
            "gender": character_info["gender"],
            "age": character_info["age"],
            "rank": character_info["rank"],
            "background": character_info["background"],
            "starting_points": character_info.get("starting_points", character.starting_points)
        })

    # 创建游戏会话
    game_session = GameSession(
        user_id=current_user.id if current_user else None,
        session_id=None,  # 首次调用LLM时生成
        character_name=session_character["name"],
        character_gender=session_character["gender"],
        character_age=session_character["age"],
        character_rank=session_character["rank"],
        character_background=session_character["background"],
        novel=character.novel,
        timeline=character.timeline,
        character_type=character.character_type,
        mode=mode,
        is_trial=trial_granted,
        custom_world_id=custom_world_row.id if custom_world_row else None,
        custom_timeline_id=custom_timeline_row.id if custom_timeline_row else None,
        campaign_id=(pack or {}).get("id") if pack else None,
        campaign_version=int(pack.get("version") or 1) if pack else None,
        campaign_state=campaign_state,
        points=session_character["starting_points"],
        achievements=[]
    )
    mission_def = (character_info or {}).get("mission")
    if not mission_def and custom_world_char:
        mission_def = custom_world_char.get("mission")
    if not mission_def and character.character_type != "preset":
        # 自定义角色：按姓名/身份/背景现拟一条使命
        mission_ctx = {
            "name": session_character["name"],
            "rank": session_character["rank"],
            "age": session_character["age"],
            "gender": session_character["gender"],
            "background": session_character.get("background") or "",
            "novel": character.novel,
            "timeline": character.timeline,
        }
        if custom_timeline_row:
            mission_ctx["world_setting"] = timeline_setting_text(
                custom_timeline_row.novel, custom_timeline_row.name,
                custom_timeline_row.setting, custom_timeline_row.opening,
            )
        await release_db(db)
        mission_def = await GameService.generate_custom_mission(mission_ctx)
    if pack:
        beat0 = campaign_beat_of(pack, campaign_state) or {}
        mission_def = {
            "title": f"{pack.get('title')}·{beat0.get('title') or ''}",
            "goal": beat0.get("objective") or pack.get("summary"),
            "stages": [{"name": b.get("title")} for b in (pack.get("beats") or [])],
            "deadline_turns": 12,
            "stakes": beat0.get("conflict") or "",
        }
    game_session.mission_state = GameService.init_mission_state(mission_def)

    # 自定义角色：开局现拟三条行动（失败回退通用三条，不阻塞开局）
    initial_choices = GameService.DEFAULT_INITIAL_CHOICES
    if not (character.character_type == "preset" and character_info):
        choices_ctx = {
            "name": session_character["name"],
            "rank": session_character["rank"],
            "age": session_character["age"],
            "gender": session_character["gender"],
            "background": session_character.get("background") or "",
            "novel": character.novel,
            "timeline": character.timeline,
        }
        if custom_world_row:
            choices_ctx["world_setting"] = world_setting_text(
                custom_world_row.name, custom_world_row.tagline or "", custom_world_row.worldview, custom_world_tl
            )
            choices_ctx["scene"] = (custom_world_tl or {}).get("opening_scene") or ""
        if custom_timeline_row:
            choices_ctx["world_setting"] = timeline_setting_text(
                custom_timeline_row.novel, custom_timeline_row.name,
                custom_timeline_row.setting, custom_timeline_row.opening,
            )
            choices_ctx["scene"] = custom_timeline_row.opening or ""
            choices_ctx["background"] = (
                (choices_ctx.get("background") or "")
                + "\n时间节点：" + custom_timeline_row.name
                + "；节点设定：" + (custom_timeline_row.setting or "")[:300]
            )
        await release_db(db)
        initial_choices = await GameService.generate_custom_choices(choices_ctx)

    # 创建初始场景
    if character.character_type == "preset" and character_info:
        initial_scene = {
            "scene_description": character_info['initial_scene_desc'],
            "choices": character_info.get("initial_choices") or GameService.DEFAULT_INITIAL_CHOICES,
            "game_update": {"points_awarded": 0, "new_achievement": f"成为{session_character['name']}"}
        }
        game_session.achievements.append(f"成为{session_character['name']}")
    else:
        opening = (custom_world_tl or {}).get("opening_scene") if custom_world_tl else ""
        if not opening and custom_timeline_row:
            opening = custom_timeline_row.opening or ""
        scene_text = opening or f"你穿越到了{character.novel}的{character.timeline}时期，成为了{character.rank}。你需要决定下一步的行动"
        initial_scene = {
            "scene_description": scene_text,
            "choices": initial_choices,
            "game_update": {"points_awarded": 0, "new_achievement": "穿越开始"}
        }
        game_session.achievements.append("穿越开始")

    initial_scene["mission"] = GameService.mission_public(game_session)
    if pack:
        beat0 = campaign_beat_of(pack, campaign_state) or {}
        role0 = campaign_character(pack, campaign_state.get("player_role")) or {}
        initial_scene["scene_description"] = (
            f"{pack.get('summary') or ''}\n\n"
            f"【第 {campaign_state.get('beat_index', 0) + 1} 幕 · {beat0.get('title') or ''}】"
            f"{beat0.get('public_info') or ''}\n"
            f"你以{role0.get('name')}的身份（{role0.get('rank')}）在场，接下来的每一步都会改写这一席酒。"
        )
        initial_scene["campaign"] = _campaign_view(pack, campaign_state)
        initial_scene["scene_image"] = campaign_cover_image(pack)
    game_session.current_scene = initial_scene

    # 保存到数据库
    if custom_world_row and custom_world_row.user_id != current_user.id:
        # 社区世界游玩次数：只统计别人来玩，作者自己调试不涨
        custom_world_row.play_count = int(custom_world_row.play_count or 0) + 1
    db.add(game_session)
    await db.commit()
    await db.refresh(game_session)

    # 保存场景历史
    scene_history = SceneHistory(
        game_session_id=game_session.id,
        turn_index=0,
        scene_description=initial_scene['scene_description'],
        choices=initial_scene['choices'],
        points_awarded=initial_scene['game_update']['points_awarded'],
        achievement=initial_scene['game_update']['new_achievement'],
        scene_image=initial_scene.get('scene_image'),
    )
    db.add(scene_history)
    await db.commit()

    return game_session


@router.get("/campaigns", summary="战役列表", tags=["game"])
async def list_campaigns():
    """返回 content/campaigns/*.json 里的战役摘要与可扮演角色。"""
    return [campaign_summary(p) for p in campaign_all_packs()]


@router.get("/campaigns/{campaign_id}", summary="战役详情", tags=["game"])
async def get_campaign(campaign_id: str):
    for p in campaign_all_packs():
        if p.get("id") == campaign_id:
            return campaign_detail(p)
    raise HTTPException(status_code=404, detail="战役不存在")


@router.post("/action", response_model=Scene, summary="执行一回合（同步）", responses={403: {"description": "无权访问该存档"}, 409: {"description": "主角已死亡，对局结束"}, 429: {"description": "今日次数用尽"}})
async def perform_action(
    action_data: UserAction,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user)
):
    """
    提交玩家的行动，同步返回整段剧情。

    适合脚本 / 服务端调用；网页端走 `/action/stream` 拿流式输出。

    - **权限**：本人存档，或未认领的游客存档；别人的存档 `403`
    - **请求体**：`game_session_id`、`action`（去除首尾空白后 1–200 字）
    - **副作用**：消耗 1 次配额、写 `scene_history` / `choice_history`、推进使命
    - **错误**
      - `422` 行动为空或超长（不消耗次数、不调用模型）
      - `403` 无权访问；`404` 存档不存在
      - `409` 主角已死亡，这一局已结束（`detail.ended = true`）
      - `429` 今日次数用尽
    """
    # 空/纯空白行动不消耗次数、不调 LLM（schema 的 min_length 拦不住 "   "）
    action_text = (action_data.action or "").strip()
    if not action_text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="行动内容不能为空",
        )
    action_data.action = action_text
    from app.core import observability as obs
    obs.bind(action_data.game_session_id, getattr(action_data, "turn_request_id", None))
    t_total_start = time.time()
    logger.info("ACTION_START: session_id=%d action=%.40s user=%s",
                action_data.game_session_id, action_data.action,
                current_user.id if current_user else "guest")

    # 获取游戏会话
    result = await db.execute(
        select(GameSession).where(GameSession.id == action_data.game_session_id)
    )
    game_session = result.scalar_one_or_none()

    if not game_session:
        logger.warning("ACTION: 会话不存在 session_id=%d", action_data.game_session_id)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="游戏会话不存在"
        )

    # 验证会话所有权（如果用户已登录）
    await _claim_anonymous_session(db, game_session, current_user)
    if game_session.user_id is not None and (current_user is None or game_session.user_id != current_user.id):
        logger.warning("ACTION: 权限拒绝 session_id=%d owner=%s requester=%s",
                       action_data.game_session_id, game_session.user_id, current_user.id)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="无权访问此游戏会话"
        )

    # 主角已死：这一局结束，不再接受行动
    if GameService.is_ended(game_session):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "这一局已经结束了。主角已经死了，去「我的游戏」开始新的一局吧。", "ended": True},
        )

    free_cost = await _guard_free_action(db, game_session, action_text, current_user)

    # 上一回合使命失败 → 本回合切到第二幕
    if await GameService.enter_next_act(game_session, db):
        await db.commit()
        logger.info("MISSION_NEXT_ACT: session_id=%d", game_session.id)

    # 准备角色信息
    character_info = {
        'name': game_session.character_name,
        'rank': game_session.character_rank,
        'background': game_session.character_background,
        'novel': game_session.novel,
        'timeline': game_session.timeline,
        'mission_state': game_session.mission_state,
    }

    # 如果是预设角色，获取动态背景
    if game_session.character_type == "preset":
        preset_info = await GameService.get_preset_character(db,
            game_session.novel,
            game_session.character_name,
            game_session.timeline
        )
        if preset_info:
            character_info['dynamic_background'] = preset_info.get('dynamic_background')
        else:
            logger.warning("ACTION: 预设角色信息未找到 novel=%s name=%s timeline=%s",
                           game_session.novel, game_session.character_name, game_session.timeline)

    character_info = await _attach_custom_world(db, game_session, character_info)
    character_info = await _attach_custom_timeline(db, game_session, character_info)

    # 构建对话上下文（含自动压缩逻辑）
    context = await GameService.build_conversation_history(
        db,
        action_data.game_session_id,
    )

    # 调度后台上下文压缩
    if context.needs_compression and context.turns_for_compression:
        background_tasks.add_task(
            GameService.compress_and_store_context,
            action_data.game_session_id,
            context.turns_for_compression,
            context.total_turns,
        )

    # 专业模式：同步接口走同一套导演/NPC/裁判，避免绕过
    if (game_session.mode or "fun") == "pro":
        campaign_ctx = _campaign_context_for(game_session)
        campaign_view = None
        try:
            await release_db(db)
            pro_plan = await ProEngine.plan(db, game_session, action_data.action, campaign=campaign_ctx)
        except Exception as exc:  # noqa: BLE001
            logger.warning("PRO_PLAN_FALLBACK_SYNC: %s", exc)
            pro_plan = None
        if pro_plan and not pro_plan.fallback_used:
            character_info = {**character_info, "pro_context": pro_plan.to_context()}
            if campaign_ctx:
                campaign_view = await _save_campaign_state(db, game_session, pro_plan)

    # 调用LLM（使用预组装的 messages，启用按需角色查询）
    await release_db(db)
    raw_response, new_session_id = await GameService.call_llm_api(
        action_data.action,
        character_info,
        game_session.session_id,
        history=context.messages,
        characters_state=game_session.characters_state,
    )

    # 更新session_id
    if new_session_id:
        logger.info("ACTION: session_id更新 old=%s new=%s", game_session.session_id, new_session_id)
        game_session.session_id = new_session_id

    # 解析响应
    new_scene = None
    if raw_response:
        new_scene = GameService.parse_llm_response(raw_response, game_session_id=action_data.game_session_id)

    # 智能降级：JSON 解析失败但有有效文本 → 用 AI 文本作场景描述 + LLM 生成选项
    if not new_scene and raw_response:
        text = raw_response.strip()
        if text and not text.isspace():
            logger.info(
                "ACTION_SMART_FALLBACK: JSON解析失败 session=%d action=%.40s text_len=%d",
                action_data.game_session_id,
                action_data.action,
                len(text),
            )
            desc = text[:6000]  # 匹配 LLM 典型输出长度
            # 轻量调用 LLM 生成贴合场景的选项
            await release_db(db)
            meta = await GameService.generate_scene_metadata(
                desc, character_info, action_data.action, history=context.messages
            )
            new_scene = {
                "scene_description": desc,
                "choices": meta.get("choices") or [],
                "game_update": dict(meta.get("game_update") or {"points_awarded": 0}),
                "mission_update": meta.get("mission_update"),
            }

    # 最终兜底：完全没有有效响应
    if not new_scene:
        logger.warning(
            "ACTION_HARD_FALLBACK: session=%d action=%.40s raw_is_none=%s raw_len=%d",
            action_data.game_session_id,
            action_data.action,
            raw_response is None,
            len(raw_response) if raw_response else 0,
        )
        new_scene = GameService.get_fallback_scene(action_data.action)

    # 场景图片匹配（非流式端点，与 DB 更新串行即可）
    if new_scene and new_scene.get("scene_description"):
        matcher = get_matcher()
        if getattr(game_session, "campaign_id", None):
            # 战役没有自己的图库：跨世界全局匹配最像的一张，挑不到才退回战役封面
            pack = campaign_load_pack(game_session.campaign_id, game_session.campaign_version)
            matched = None
            if matcher and matcher.is_ready:
                matched = await matcher.find_best_match(
                    new_scene["scene_description"],
                    novel=None,
                    allow_tags=(pack or {}).get("image_tags"),
                )
            new_scene["scene_image"] = matched or (campaign_cover_image(pack) if pack else None)
        elif matcher and matcher.is_ready:
            try:
                new_scene["scene_image"] = await matcher.find_best_match(
                    new_scene["scene_description"], novel=game_session.novel
                )
            except Exception as e:
                logger.warning("ACTION: 图片匹配失败（非致命）: %s", e)
                new_scene["scene_image"] = None
        else:
            new_scene["scene_image"] = None
        sfx = get_sfx_matcher()
        if sfx and sfx.is_ready:
            try:
                new_scene["scene_sfx"] = await sfx.find_best_match(
                    new_scene["scene_description"], novel=game_session.novel, action=action_data.action
                )
            except Exception as e:
                logger.warning("ACTION: 音效匹配失败（非致命）: %s", e)
                new_scene["scene_sfx"] = None
    else:
        new_scene["scene_image"] = None

    # 使命判定（有使命才会多一次轻量调用）
    mission_res = {"points": 0, "achievements": [], "mission": None}
    if isinstance(game_session.mission_state, dict):
        try:
            await release_db(db)
            judged = await GameService.judge_mission(
                new_scene["scene_description"], character_info, action_data.action
            )
            mission_res = GameService.apply_mission_update(game_session, judged)
        except Exception as e:
            logger.warning("MISSION_JUDGE_FAIL: session=%d %s", game_session.id, e)
            mission_res["mission"] = GameService.mission_public(game_session)
    new_scene["mission"] = mission_res["mission"]

    # 更新游戏状态（使命积分并入本回合得分，前端只加一次）
    if mission_res["points"]:
        new_scene["game_update"]["points_awarded"] += mission_res["points"]
    new_scene["mission_achievements"] = mission_res["achievements"]
    _apply_free_cost(new_scene, free_cost)
    game_session.points = max(0, game_session.points + new_scene['game_update']['points_awarded'])
    for _ach in mission_res["achievements"]:
        _list = list(game_session.achievements) if game_session.achievements else []
        if _ach not in _list:
            _list.append(_ach)
        game_session.achievements = _list
    new_achievement = new_scene['game_update']['new_achievement']
    if new_achievement and new_achievement not in game_session.achievements:
        achievements_list = list(game_session.achievements) if game_session.achievements else []
        achievements_list.append(new_achievement)
        game_session.achievements = achievements_list

    game_session.current_scene = new_scene

    # 保存场景历史
    turn_index = await _next_turn_index(db, game_session.id)
    scene_history = SceneHistory(
        game_session_id=game_session.id,
        turn_index=turn_index,
        scene_description=new_scene['scene_description'],
        choices=new_scene['choices'],
        points_awarded=new_scene['game_update']['points_awarded'],
        achievement=new_achievement,
        scene_image=new_scene.get('scene_image')
    )
    db.add(scene_history)

    # 保存选择历史
    choice_history = ChoiceHistory(
        game_session_id=game_session.id,
        turn_index=turn_index,
        choice=action_data.action,
        points=new_scene['game_update']['points_awarded']
    )
    db.add(choice_history)

    await db.commit()
    await db.refresh(game_session)

    t_total = time.time() - t_total_start
    logger.info(
        "ACTION_DONE: session_id=%d action=%.30s time=%.1fs points=%d achievements=%d",
        action_data.game_session_id,
        action_data.action,
        t_total,
        game_session.points,
        len(game_session.achievements) if game_session.achievements else 0,
    )

    return Scene(**new_scene)


@router.post("/action/stream", summary="执行一回合（SSE 流式）", responses={403: {"description": "无权访问该存档"}, 409: {"description": "主角已死亡，对局结束"}, 429: {"description": "今日次数用尽"}})
async def perform_action_stream(
    action_data: UserAction,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user),
):
    """
    网页端使用的流式行动接口，返回 `text/event-stream`。

    - **权限 / 请求体 / 错误**：同 `/action`
    - **事件序列**
      1. `status` `{"phase":"story"}` 剧情生成中
      2. `story_chunk` `{"delta":"..."}` 增量文本（可多次）
      3. `status` `{"phase":"metadata"}` 生成选项与判定中
      4. `scene` 完整场景对象（选项、积分、成就、配图、使命状态）
      5. `done` `{"ok":true}`
      6. `error` 出错时的 `{"message":"..."}`（已推送的剧情不会被清空）
    - **注意**：`scene` 事件以整包为准，前端不要用 `story_chunk` 拼出的文本覆盖它
    """
    # 空/纯空白行动不消耗次数、不调 LLM（schema 的 min_length 拦不住 "   "）
    action_text = (action_data.action or "").strip()
    if not action_text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="行动内容不能为空",
        )
    action_data.action = action_text
    from app.core import observability as obs
    obs.bind(action_data.game_session_id, getattr(action_data, "turn_request_id", None))
    t_total_start = time.time()
    logger.info(
        "ACTION_STREAM_START: session_id=%d action=%.40s user=%s",
        action_data.game_session_id,
        action_data.action,
        current_user.id if current_user else "guest",
    )

    result = await db.execute(
        select(GameSession).where(GameSession.id == action_data.game_session_id)
    )
    game_session = result.scalar_one_or_none()

    if not game_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="游戏会话不存在",
        )

    await _claim_anonymous_session(db, game_session, current_user)
    if game_session.user_id is not None and (current_user is None or game_session.user_id != current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="无权访问此游戏会话",
        )

    # 主角已死：终局，不再生成剧情
    if GameService.is_ended(game_session):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "这一局已经结束了。主角已经死了，去「我的游戏」开始新的一局吧。", "ended": True},
        )

    free_cost = await _guard_free_action(db, game_session, action_text, current_user)

    # 上一回合使命失败 → 本回合进入第二幕
    if await GameService.enter_next_act(game_session, db):
        # 必须立刻落库：流式端点稍后会重新 SELECT 一次会话，不提交的话会读到旧的 failed
        await db.commit()
        logger.info("MISSION_NEXT_ACT_STREAM: session_id=%d", game_session.id)

    character_info = {
        "name": game_session.character_name,
        "rank": game_session.character_rank,
        "background": game_session.character_background,
        "novel": game_session.novel,
        "timeline": game_session.timeline,
        "mission_state": game_session.mission_state,
    }

    if game_session.character_type == "preset":
        preset_info = await GameService.get_preset_character(
            db,
            game_session.novel,
            game_session.character_name,
            game_session.timeline,
        )
        if preset_info:
            character_info["dynamic_background"] = preset_info.get("dynamic_background")

    character_info = await _attach_custom_world(db, game_session, character_info)
    character_info = await _attach_custom_timeline(db, game_session, character_info)

    context = await GameService.build_conversation_history(
        db,
        action_data.game_session_id,
    )

    if context.needs_compression and context.turns_for_compression:
        background_tasks.add_task(
            GameService.compress_and_store_context,
            action_data.game_session_id,
            context.turns_for_compression,
            context.total_turns,
        )

    async def event_stream():
        story_parts = []

        # 重新查询 game_session，确保在异步生成器内附着在当前 session 上
        result = await db.execute(
            select(GameSession).where(GameSession.id == action_data.game_session_id)
        )
        game_session_local = result.scalar_one_or_none()
        if not game_session_local:
            yield _sse("error", {"message": "游戏会话已丢失"})
            return

        new_session_id = game_session_local.session_id

        # 专业模式：导演 → NPC → 裁判，结算结论作为硬约束注入叙事
        pro_run = None
        pro_plan = None
        scene_info = character_info
        # 体验局：只有第一回合算试玩（只扣 1 次），之后按实际 agent 次数扣
        pro_trial_free = False
        if (game_session_local.mode or "fun") == "pro" and getattr(game_session_local, "is_trial", False):
            pro_trial_free = (await _next_turn_index(db, game_session_local.id)) == 1
        campaign_ctx = _campaign_context_for(game_session_local)
        campaign_view = None
        if (game_session_local.mode or "fun") == "pro":
            pro_run = await ProEngine.begin_run(
                db, game_session_local, action_data.action, action_data.turn_request_id
            )
            if pro_run and pro_run.status == "done" and pro_run.scene:
                logger.info("PRO_REPLAY: session=%d req=%s", game_session_local.id, action_data.turn_request_id)
                yield _sse("scene", pro_run.scene)
                yield _sse("done", {"ok": True, "replayed": True})
                return
            yield _sse("status", {"phase": "pro_director", "message": "整理局势"})
            try:
                await release_db(db)
                pro_plan = await ProEngine.plan(db, game_session_local, action_data.action, campaign=campaign_ctx)
            except Exception as exc:  # noqa: BLE001
                logger.warning("PRO_PLAN_FALLBACK: %s", exc)
                pro_plan = None
            if pro_plan and pro_plan.fallback_used:
                pro_plan = None
            if pro_plan and campaign_ctx:
                campaign_view = await _save_campaign_state(db, game_session_local, pro_plan)
            if pro_plan:
                await ProEngine.save_plan(db, pro_run, pro_plan)
                yield _sse("agent_activity", {
                    "brief": pro_plan.brief.get("public_brief", ""),
                    "pressure": pro_plan.brief.get("pressure", ""),
                    "cards": pro_plan.cards(),
                    "charge": 1 if pro_trial_free else pro_plan.charge,
                    "trial_free": pro_trial_free,
                })
                yield _sse("status", {"phase": "pro_settled", "message": "结果结算完成"})
                scene_info = {**character_info, "pro_context": pro_plan.to_context()}

        yield _sse("status", {"phase": "story", "message": "剧情生成中"})

        try:
            await release_db(db)
            story_iter, generated_session_id = await GameService.stream_story_text(
                action_data.action,
                scene_info,
                game_session_local.session_id,
                history=context.messages,
                characters_state=game_session_local.characters_state,
            )
            new_session_id = generated_session_id or new_session_id

            async for chunk in story_iter:
                story_parts.append(chunk)
                yield _sse("story_chunk", {"delta": chunk})
        except Exception as exc:
            logger.exception("ACTION_STREAM_STORY_FAIL: %s", exc)
            fallback = GameService.get_fallback_scene(action_data.action)
            story_parts = [fallback["scene_description"]]
            yield _sse("story_chunk", {"delta": fallback["scene_description"]})

        scene_description = "".join(story_parts).strip()
        if not scene_description:
            fallback = GameService.get_fallback_scene(action_data.action)
            scene_description = fallback["scene_description"]
            yield _sse("story_chunk", {"delta": scene_description})

        yield _sse("status", {"phase": "metadata", "message": "行动选项生成中"})

        # 并行：场景元数据生成 + 图片匹配
        await release_db(db)
        matcher = get_matcher()
        metadata_coro = GameService.generate_scene_metadata(
            scene_description,
            scene_info,
            action_data.action,
            history=context.messages,
        )
        mission_coro = (
            GameService.judge_mission(scene_description, character_info, action_data.action)
            if isinstance(game_session_local.mission_state, dict)
            else None
        )
        image_coro = (
            matcher.find_best_match(
                scene_description,
                novel=None if getattr(game_session_local, "campaign_id", None) else game_session_local.novel,
                allow_tags=(
                    (campaign_load_pack(game_session_local.campaign_id, game_session_local.campaign_version) or {}).get("image_tags")
                    if getattr(game_session_local, "campaign_id", None)
                    else None
                ),
            )
            if matcher and matcher.is_ready
            else None
        )
        sfx = get_sfx_matcher()
        sfx_coro = (
            sfx.find_best_match(
                scene_description, novel=game_session_local.novel, action=action_data.action
            )
            if sfx and sfx.is_ready
            else None
        )

        # 四件事并行：元数据（选项/积分）、配图、音效、使命判定
        meta_task = asyncio.create_task(metadata_coro)
        image_task = asyncio.create_task(image_coro) if image_coro else None
        sfx_task = asyncio.create_task(sfx_coro) if sfx_coro else None
        mission_task = asyncio.create_task(mission_coro) if mission_coro else None

        metadata = await meta_task
        scene_image = await image_task if image_task else None
        scene_sfx = await sfx_task if sfx_task else None
        mission_update = await mission_task if mission_task else None

        new_scene = {
            "scene_description": scene_description,
            "choices": metadata["choices"],
            "game_update": metadata["game_update"],
            "scene_image": scene_image,
            "scene_sfx": scene_sfx,
        }
        if getattr(game_session_local, "campaign_id", None) and not new_scene.get("scene_image"):
            _cp = campaign_load_pack(game_session_local.campaign_id, game_session_local.campaign_version)
            new_scene["scene_image"] = campaign_cover_image(_cp) if _cp else None
        mission_res = GameService.apply_mission_update(
            game_session_local, mission_update or metadata.get("mission_update")
        )
        new_scene["mission"] = mission_res["mission"]
        if mission_res["points"]:
            new_scene["game_update"]["points_awarded"] += mission_res["points"]
        new_scene["mission_achievements"] = mission_res["achievements"]

        if new_session_id:
            game_session_local.session_id = new_session_id

        _apply_free_cost(new_scene, free_cost)
        game_session_local.points = max(0, game_session_local.points + new_scene["game_update"]["points_awarded"])
        new_achievement = new_scene["game_update"]["new_achievement"]
        if new_achievement and new_achievement not in game_session_local.achievements:
            achievements_list = list(game_session_local.achievements) if game_session_local.achievements else []
            achievements_list.append(new_achievement)
            game_session_local.achievements = achievements_list

        for _ach in mission_res["achievements"]:
            _list = list(game_session_local.achievements) if game_session_local.achievements else []
            if _ach not in _list:
                _list.append(_ach)
            game_session_local.achievements = _list

        game_session_local.current_scene = new_scene

        turn_index = await _next_turn_index(db, game_session_local.id)
        scene_history = SceneHistory(
            game_session_id=game_session_local.id,
            turn_index=turn_index,
            scene_description=new_scene["scene_description"],
            choices=new_scene["choices"],
            points_awarded=new_scene["game_update"]["points_awarded"],
            achievement=new_achievement,
            scene_image=new_scene.get("scene_image"),
        )
        db.add(scene_history)

        choice_history = ChoiceHistory(
            game_session_id=game_session_local.id,
            turn_index=turn_index,
            choice=action_data.action,
            points=new_scene["game_update"]["points_awarded"],
        )
        db.add(choice_history)

        await db.commit()
        await db.refresh(game_session_local)

        if pro_plan:
            try:
                await ProEngine.persist_facts(db, game_session_local, pro_plan, turn_index)
                await db.commit()
            except Exception as exc:  # noqa: BLE001
                logger.warning("PRO_FACTS_FAIL: %s", exc)
            charged_extra = 0
            try:
                # 中间件每回合已经扣过 1 次（叙事），这里补扣导演/NPC/裁判
                charge_client = redis.Redis(
                    host=settings.REDIS_HOST, port=settings.REDIS_PORT,
                    db=settings.REDIS_DB, decode_responses=True,
                )
                try:
                    charge_target = 1 if pro_trial_free else pro_plan.charge
                    charged_extra = await charge_units(
                        charge_client, current_user, max(0, charge_target - 1)
                    )
                finally:
                    await charge_client.aclose()
            except Exception as exc:  # noqa: BLE001
                logger.warning("PRO_CHARGE_FAIL: %s", exc)
            if campaign_view:
                new_scene["campaign"] = campaign_view
            new_scene["pro"] = {
                "mode": "pro",
                "resolution": pro_plan.resolution.get("outcome"),
                "charge": 1 if pro_trial_free else pro_plan.charge,
                "charged_extra": charged_extra,
                "trial_free": pro_trial_free,
            }
            await ProEngine.finish_run(db, pro_run, new_scene)

        logger.info(
            "ACTION_STREAM_DONE: session_id=%d action=%.30s time=%.1fs points=%d achievements=%d",
            action_data.game_session_id,
            action_data.action,
            time.time() - t_total_start,
            game_session_local.points,
            len(game_session_local.achievements) if game_session_local.achievements else 0,
        )

        if (game_session_local.mode or "fun") == "pro" and "pro" not in new_scene:
            new_scene["pro"] = {"mode": "pro", "fallback_used": True, "charge": 1}

        yield _sse("scene", new_scene)
        yield _sse("done", {"ok": True})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/character/{novel}/{name}", summary="角色详情")
async def get_character_detail(
    novel: str,
    name: str,
    timeline: str,
    db: AsyncSession = Depends(get_db)
):
    """
    查询某个预设角色在某个时间节点的完整设定。

    - **权限**：公开
    - **参数**：`novel` 世界名、`name` 角色名；`timeline` 通过查询参数传入，缺省取该角色第一个节点
    - **返回**：背景、动态背景、可玩节点
    - **错误**：`404` 角色或节点不存在
    """
    char_info = await GameService.get_preset_character(db, novel, name, timeline)
    if not char_info:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="角色不存在或该时间节点不适用"
        )
    return char_info


@router.get("/session/{session_id}", response_model=GameSessionResponse, summary="读取存档", responses={403: {"description": "无权访问该存档"}})
async def get_game_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user)
):
    """
    读取一局游戏的完整状态（含当前场景与使命）。

    - **权限**：本人；未认领的游客存档任何人可读（分享/试玩依赖），已归属的存档对他人与游客一律 `403`
    - **返回**：角色信息、积分、成就、当前场景、使命状态
    - **错误**：`403` 无权访问；`404` 存档不存在
    - **说明**：登录用户首次读取自己登录前创建的游客存档时，会**自动认领**到该账号
    """
    result = await db.execute(
        select(GameSession).where(GameSession.id == session_id)
    )
    game_session = result.scalar_one_or_none()

    if not game_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="游戏会话不存在"
        )

    # 验证会话所有权
    await _claim_anonymous_session(db, game_session, current_user)
    if game_session.user_id is not None and (current_user is None or game_session.user_id != current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="无权访问此游戏会话"
        )

    return game_session


@router.delete("/session/{session_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除存档", responses={403: {"description": "无权删除该存档"}})
async def delete_game_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user)
):
    """
    删除一局存档（连带剧情与选项记录）。

    - **权限**：本人；不能删除别人的存档
    - **返回**：`204` 无响应体
    - **错误**：`403` 无权删除；`404` 存档不存在
    """
    result = await db.execute(
        select(GameSession).where(GameSession.id == session_id)
    )
    game_session = result.scalar_one_or_none()

    if not game_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="游戏会话不存在"
        )

    await _claim_anonymous_session(db, game_session, current_user)
    if game_session.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="无权删除此游戏会话"
        )

    await db.delete(game_session)
    await db.commit()


@router.get("/sessions", response_model=list[GameSessionListItem], summary="我的存档列表")
async def list_game_sessions(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user)
):
    """
    「我的游戏」页面用，按最后更新时间倒序。

    - **权限**：登录用户，只返回自己的存档
    - **返回**：每局的 id、角色、世界、时间节点、积分、成就数、最近一段剧情摘要（80 字）
    """
    result = await db.execute(
        select(GameSession)
        .where(GameSession.user_id == current_user.id)
        .order_by(GameSession.updated_at.desc())
    )
    sessions = result.scalars().all()

    return [
        GameSessionListItem(
            id=s.id,
            character_name=s.character_name,
            character_gender=s.character_gender,
            character_age=s.character_age,
            character_rank=s.character_rank,
            novel=s.novel,
            timeline=s.timeline,
            character_type=s.character_type,
            points=s.points,
            achievements=s.achievements or [],
            current_scene_desc=(
                s.current_scene["scene_description"][:80] + "..."
                if s.current_scene
                and isinstance(s.current_scene, dict)
                and s.current_scene.get("scene_description")
                else None
            ),
            **_campaign_list_fields(s),
            is_shared=bool(s.is_shared),
            created_at=s.created_at,
            updated_at=s.updated_at,
        )
        for s in sessions
    ]


@router.post("/session/{session_id}/share", summary="分享/取消分享存档")
async def set_session_shared(
    session_id: int,
    payload: ShareSessionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    本人主动分享存档后，天梯上会出现「查看对话」入口（只读）。

    - **权限**：仅存档所有者；未登录/非本人 `403`
    - **副作用**：只改 `is_shared` / `shared_at`，不动存档内容
    """
    result = await db.execute(select(GameSession).where(GameSession.id == session_id))
    game_session = result.scalar_one_or_none()
    if not game_session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="游戏会话不存在")
    if game_session.user_id is None or game_session.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权分享此游戏会话")

    if payload.shared:
        game_session.is_shared = True
        game_session.shared_at = now_cn()
    else:
        game_session.is_shared = False
        game_session.shared_at = None
    await db.commit()
    return {
        "session_id": game_session.id,
        "is_shared": bool(game_session.is_shared),
        "shared_at": game_session.shared_at.isoformat() if game_session.shared_at else None,
    }


async def _exchanges_today(db: AsyncSession, user_id: int) -> int:
    """该用户北京时间今天已兑换次数。"""
    start = now_cn().replace(hour=0, minute=0, second=0, microsecond=0)
    n = (await db.execute(
        select(func.count(ActionExchange.id)).where(
            ActionExchange.user_id == user_id,
            ActionExchange.created_at >= start,
        )
    )).scalar()
    return int(n or 0)


@router.get("/session/{session_id}/exchange-info", response_model=ExchangeInfoResponse, summary="查询当前存档能否积分兑换行动次数")
async def get_exchange_info(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user),
):
    """
    兑换入口展示用：返回是否可兑换、不可兑换原因、当前积分/本局剩余兑换次数、今日已兑换次数。

    - **规则**：仅娱乐模式、非战役、本人存档；50 积分 = 本局 1 次行动；每人每天最多 10 次
    """
    if current_user is None:
        return ExchangeInfoResponse(
            eligible=False, reason="login_required", price=EXCHANGE_PRICE,
            daily_limit=EXCHANGE_DAILY_LIMIT, exchanged_today=0, points=0, bonus_actions=0,
        )
    s = (await db.execute(select(GameSession).where(GameSession.id == session_id))).scalar_one_or_none()
    if not s:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="游戏会话不存在")
    if s.user_id is None or s.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问此游戏会话")

    used = await _exchanges_today(db, current_user.id)
    reason = None
    if (s.mode or "fun") == "pro":
        reason = "pro_not_allowed"
    elif s.campaign_id:
        reason = "campaign_not_allowed"
    elif used >= EXCHANGE_DAILY_LIMIT:
        reason = "daily_limit"
    elif int(s.points or 0) < EXCHANGE_PRICE:
        reason = "not_enough_points"
    return ExchangeInfoResponse(
        eligible=reason is None,
        reason=reason,
        price=EXCHANGE_PRICE,
        daily_limit=EXCHANGE_DAILY_LIMIT,
        exchanged_today=used,
        points=int(s.points or 0),
        bonus_actions=int(s.bonus_actions or 0),
    )


@router.post("/session/{session_id}/exchange", response_model=ExchangeActionResponse, summary="用积分兑换当前存档的行动次数")
async def exchange_action(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    50 积分兑换本局 1 次行动次数（只存在当前存档，删档不退）。

    - **限制**：仅本人娱乐模式非战役存档；每人每天最多 10 次
    - **并发**：同用户兑换用事务级 advisory lock 串行化，扣分用 `points >= 50` 条件更新，防双花/扣成负数
    - **错误**：`400 exchange_not_allowed` / `exchange_daily_limit` / `not_enough_points_exchange`
    """
    s = (await db.execute(select(GameSession).where(GameSession.id == session_id))).scalar_one_or_none()
    if not s:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="游戏会话不存在")
    if s.user_id is None or s.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问此游戏会话")
    if (s.mode or "fun") == "pro":
        raise HTTPException(status_code=400, detail={"code": "exchange_not_allowed", "message": "专业模式不支持积分兑换行动次数"})
    if s.campaign_id:
        raise HTTPException(status_code=400, detail={"code": "exchange_not_allowed", "message": "战役模式不支持积分兑换行动次数"})

    # 同一用户并发兑换串行：保证每日 10 次上限不被突破
    await db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": 520000000 + int(current_user.id)})
    used = await _exchanges_today(db, current_user.id)
    if used >= EXCHANGE_DAILY_LIMIT:
        raise HTTPException(status_code=400, detail={
            "code": "exchange_daily_limit",
            "message": f"今天已兑换 {EXCHANGE_DAILY_LIMIT} 次行动次数，明天 0 点再来",
        })

    res = await db.execute(
        update(GameSession)
        .where(
            GameSession.id == session_id,
            GameSession.user_id == current_user.id,
            GameSession.points >= EXCHANGE_PRICE,
            GameSession.mode == "fun",
            GameSession.campaign_id.is_(None),
        )
        .values(
            points=GameSession.points - EXCHANGE_PRICE,
            bonus_actions=GameSession.bonus_actions + 1,
        )
        .returning(GameSession.points, GameSession.bonus_actions)
    )
    row = res.first()
    if not row:
        await db.rollback()
        raise HTTPException(status_code=400, detail={
            "code": "not_enough_points_exchange",
            "message": f"积分不足 {EXCHANGE_PRICE}，无法兑换行动次数",
        })

    db.add(ActionExchange(user_id=current_user.id, game_session_id=session_id, points_spent=EXCHANGE_PRICE))
    await db.commit()
    return ExchangeActionResponse(
        session_id=session_id,
        points=int(row[0]),
        bonus_actions=int(row[1]),
        price=EXCHANGE_PRICE,
        exchanged_today=used + 1,
        daily_limit=EXCHANGE_DAILY_LIMIT,
    )


@router.get("/session/{session_id}/state", response_model=GameStateResponse, summary="存档统计", responses={403: {"description": "无权访问该存档"}})
async def get_game_state(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user)
):
    """
    积分 / 成就 / 场景数 / 选择数。

    - **权限**：同 `/session/{session_id}`
    - **返回**：`points` / `achievements` / `scene_count` / `choice_count` / `current_scene`
    - **错误**：`403` 无权访问；`404` 存档不存在
    """
    game_session = await _load_owned_session(db, session_id, current_user)

    # 统计场景和选择数量
    scene_count_result = await db.execute(
        select(func.count(SceneHistory.id)).where(SceneHistory.game_session_id == session_id)
    )
    scene_count = scene_count_result.scalar()

    choice_count_result = await db.execute(
        select(func.count(ChoiceHistory.id)).where(ChoiceHistory.game_session_id == session_id)
    )
    choice_count = choice_count_result.scalar()

    return GameStateResponse(
        points=game_session.points,
        achievements=game_session.achievements or [],
        scene_count=scene_count,
        choice_count=choice_count,
        current_scene=game_session.current_scene
    )


# ── 角色追踪查询 ──────────────────────────────────────────

@router.get("/session/{session_id}/characters", response_model=CharacterInfoResponse, summary="角色好感度列表", responses={403: {"description": "无权访问该存档"}})
async def get_session_characters(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user),
):
    """
    这一局里已追踪的全部 NPC 及好感度。

    - **权限**：同 `/session/{session_id}`
    - **返回**：`characters[]`（姓名、身份、好感度、最近互动）与 `last_updated_turn`
    - **错误**：`403` / `404`
    """
    game_session = await _load_owned_session(db, session_id, current_user)

    state = game_session.characters_state or {}
    characters = state.get("characters", [])
    return CharacterInfoResponse(
        session_id=session_id,
        total_characters=len(characters),
        characters=[CharacterEntry(**c) for c in characters],
        last_updated_turn=state.get("last_updated_turn", 0),
    )


@router.get("/session/{session_id}/character/{character_name}", summary="单个角色好感度", responses={403: {"description": "无权访问该存档"}})
async def get_session_character(
    session_id: int,
    character_name: str,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user),
):
    """
    按名字查这一局里的某个 NPC。

    - **权限**：同 `/session/{session_id}`
    - **返回**：该角色的 `CharacterEntry`
    - **错误**：`403` 无权访问；`404` 存档或角色不存在
    """
    game_session = await _load_owned_session(db, session_id, current_user)

    state = game_session.characters_state or {}
    for char in state.get("characters", []):
        if char.get("name") == character_name:
            return CharacterEntry(**char)

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"角色 '{character_name}' 未找到",
    )


# ── 回合回溯 ────────────────────────────────────────────────────────────────

@router.get("/session/{session_id}/turns", summary="回合列表（回溯用）", responses={403: {"description": "无权访问该存档"}})
async def list_turns(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user),
):
    """
    列出所有回合，供「回溯」面板选择。

    - **权限**：同 `/session/{session_id}`
    - **返回**：`turn_index` / `preview`（70 字）/ `choice` / `points_awarded` / `created_at` / `is_current`
    - **错误**：`403` / `404`
    """
    result = await db.execute(select(GameSession).where(GameSession.id == session_id))
    game_session = result.scalar_one_or_none()
    if not game_session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="游戏会话不存在")

    await _claim_anonymous_session(db, game_session, current_user)
    if game_session.user_id is not None and (current_user is None or game_session.user_id != current_user.id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问此游戏会话")

    scenes = (await db.execute(
        select(SceneHistory)
        .where(SceneHistory.game_session_id == session_id)
        .order_by(SceneHistory.turn_index.asc())
    )).scalars().all()
    choices = (await db.execute(
        select(ChoiceHistory).where(ChoiceHistory.game_session_id == session_id)
    )).scalars().all()
    choice_by_turn = {c.turn_index: c.choice for c in choices}
    latest_turn = scenes[-1].turn_index if scenes else 0

    items = []
    for sc in scenes:
        text = (sc.scene_description or "").replace("\n", " ").strip()
        items.append({
            "turn_index": sc.turn_index,
            "preview": text[:70] + ("…" if len(text) > 70 else ""),
            "choice": choice_by_turn.get(sc.turn_index),
            "points_awarded": sc.points_awarded or 0,
            "created_at": sc.created_at.isoformat() if sc.created_at else None,
            "is_current": sc.turn_index == latest_turn,
        })
    return items


@router.post("/session/{session_id}/rewind", summary="回溯到某一回合", responses={403: {"description": "无权访问该存档"}})
async def rewind_session(
    session_id: int,
    payload: RewindRequest,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user),
):
    """
    回到指定回合，**删除其后的所有回合记录**，并恢复当时的场景与使命状态。

    - **权限**：本人存档（游客存档需未被认领）
    - **请求体**：`turn_index`（目标回合，0 为开局）
    - **返回**：恢复后的场景
    - **错误**：`400` 回合不存在或是当前回合；`403` 无权访问；`404` 存档不存在
    - **说明**：回溯不消耗每日次数
    """
    result = await db.execute(select(GameSession).where(GameSession.id == session_id))
    game_session = result.scalar_one_or_none()
    if not game_session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="游戏会话不存在")

    await _claim_anonymous_session(db, game_session, current_user)
    if game_session.user_id is not None and (current_user is None or game_session.user_id != current_user.id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问此游戏会话")

    scenes = (await db.execute(
        select(SceneHistory)
        .where(SceneHistory.game_session_id == session_id)
        .order_by(SceneHistory.turn_index.asc())
    )).scalars().all()
    if not scenes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="该存档没有回合记录")

    target = payload.turn_index
    latest = scenes[-1].turn_index
    if target < 0 or target > latest:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="回合不存在")

    kept = [s for s in scenes if s.turn_index <= target]
    removed = [s for s in scenes if s.turn_index > target]
    if not removed:
        # 已经在目标回合，直接返回当前状态
        return {
            "turn_index": target,
            "removed_turns": 0,
            "current_scene": game_session.current_scene,
            "points": game_session.points,
            "achievements": game_session.achievements or [],
        }

    last_kept = kept[-1]
    removed_points = sum((s.points_awarded or 0) for s in removed)

    await db.execute(
        delete(ChoiceHistory).where(
            ChoiceHistory.game_session_id == session_id,
            ChoiceHistory.turn_index > target,
        )
    )
    await db.execute(
        delete(SceneHistory).where(
            SceneHistory.game_session_id == session_id,
            SceneHistory.turn_index > target,
        )
    )

    game_session.points = max(0, (game_session.points or 0) - removed_points)

    # 成就按保留下来的回合重新汇总（保持首次出现顺序、去重）
    rebuilt = []
    for sc in kept:
        name = (sc.achievement or "").strip()
        if name and name not in rebuilt:
            rebuilt.append(name)
    game_session.achievements = rebuilt

    # 使命：天数按保留回合重算；已走过的阶段不回退（视为既成事实）
    ms = game_session.mission_state
    if isinstance(ms, dict) and isinstance(ms.get("mission"), dict):
        ms = dict(ms)
        ms["turns_used"] = len(kept)
        ms["days_left"] = max(
            0,
            int(ms.get("deadline_turns") or 10) - len(kept) - int(ms.get("penalty") or 0),
        )
        if ms.get("status") == "failed" and ms["days_left"] > 0:
            ms["status"] = "active"
        ms["last_label"] = ""
        ms["last_note"] = ""
        game_session.mission_state = ms

    game_session.current_scene = {
        "scene_description": last_kept.scene_description,
        "choices": last_kept.choices or [],
        "game_update": {"points_awarded": 0, "new_achievement": ""},
        "scene_image": last_kept.scene_image,
        "mission": GameService.mission_public(game_session),
    }

    # 摘要与人物状态覆盖了被删除的回合，清空让下次压缩重建
    game_session.running_summary = None
    game_session.summary_turn_count = 0
    game_session.characters_state = None

    await db.commit()
    await db.refresh(game_session)

    logger.info(
        "REWIND: session_id=%d target_turn=%d removed=%d points=%d",
        session_id, target, len(removed), game_session.points,
    )

    return {
        "turn_index": target,
        "removed_turns": len(removed),
        "current_scene": game_session.current_scene,
        "points": game_session.points,
        "achievements": game_session.achievements or [],
    }
