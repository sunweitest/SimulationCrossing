import re
import time
import json
import logging
from datetime import datetime
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional, Dict, List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models.models import PresetCharacter, CharacterTimeline, SceneHistory, ChoiceHistory, GameSession
from app.services.llm.base import LLMProvider

logger = logging.getLogger("game_service")

# LLM 原始响应日志文件
_LLM_LOG_DIR = Path(__file__).resolve().parent.parent.parent / "logs"
_LLM_LOG_DIR.mkdir(exist_ok=True)


def _log_llm_response(raw_text: str, session_id: int, success: bool) -> None:
    """将 LLM 原始响应写入日志文件，便于排查解析问题"""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    status = "ok" if success else "err"
    filename = _LLM_LOG_DIR / f"llm_{ts}_{status}_session{session_id}.txt"
    try:
        filename.write_text(raw_text, encoding="utf-8")
        logger.info("LLM_LOG: 原始响应已写入 %s (%d chars)", filename.name, len(raw_text))
    except Exception as e:
        logger.warning("LLM_LOG: 写入失败 %s", e)


def _get_provider() -> LLMProvider:
    """根据配置返回 LLM 提供者实例"""
    provider_name = settings.LLM_PROVIDER.lower()
    if provider_name == "deepseek":
        from app.services.llm.deepseek_provider import DeepSeekProvider
        return DeepSeekProvider()
    else:
        from app.services.llm.dashscope_provider import DashScopeProvider
        return DashScopeProvider()


_provider: Optional[LLMProvider] = None


def get_provider() -> LLMProvider:
    global _provider
    if _provider is None:
        _provider = _get_provider()
    return _provider


@dataclass
class ConversationContext:
    """对话上下文，包含预组装的 messages 和压缩状态"""
    messages: List[Dict] = field(default_factory=list)
    total_turns: int = 0
    needs_compression: bool = False
    turns_for_compression: List[Dict] = field(default_factory=list)


def _favorability_label(score: int) -> str:
    """将好感度数值转换为中文标签"""
    if score >= 80:
        return "深厚信任"
    elif score >= 50:
        return "友善"
    elif score >= 20:
        return "略有好感"
    elif score > -20:
        return "中立"
    elif score > -50:
        return "冷淡/不满"
    elif score > -80:
        return "敌视"
    else:
        return "深仇大恨"


def _recent_scene_text(history: Optional[List[Dict]], turns: int = 2) -> str:
    """取最近几段模型写过的剧情文本，用来判断谁刚刚出场过。"""
    if not history:
        return ""
    picked: List[str] = []
    for msg in reversed(history):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content") or ""
        if not content:
            continue
        picked.append(str(content)[-1200:])
        if len(picked) >= turns:
            break
    return "\n".join(picked)


def _inject_character_context(
    user_input: str,
    characters_state: Optional[Dict],
    history: Optional[List[Dict]] = None,
    limit: int = 5,
) -> str:
    """预取本回合最可能出场的 3-5 个角色，直接拼进 prompt。

    排序依据：玩家这句话点名（权重最高）→ 最近两段剧情里出现过 → 好感度绝对值
    （关系变化越大越值得交代）→ 有最近互动记录 / 状态异常。
    预取替代的是「模型自己想起来调 query_character」，工具仍留着兜底。
    """
    if not characters_state:
        return user_input

    chars = characters_state.get("characters", [])
    if not chars:
        return user_input

    recent = _recent_scene_text(history)

    scored = []
    for c in chars:
        name = (c.get("name") or "").strip()
        if not name:
            continue
        # 玩家自己不进关系块（模型会把自己写成 NPC）
        if c.get("relationship_to_player") in ("本人", "自己"):
            continue
        score = 0.0
        if name in user_input:
            score += 100
        if recent and name in recent:
            score += 50
        try:
            score += min(abs(int(c.get("favorability") or 0)), 60) / 10.0
        except (TypeError, ValueError):
            pass
        if c.get("last_interaction"):
            score += 5
        if c.get("status") and c.get("status") != "存活":
            score += 3
        if score < 3:
            continue
        scored.append((score, c))

    if not scored:
        return user_input

    scored.sort(key=lambda item: item[0], reverse=True)
    picked = [c for _, c in scored[:limit]]

    lines = ["\n【本回合相关人物】（系统预取，可直接引用；未列出的角色仍可调用 query_character 查询）"]
    for c in picked:
        try:
            fav = int(c.get("favorability") or 0)
        except (TypeError, ValueError):
            fav = 0
        lines.append(
            f"- {c['name']}：{c.get('identity', '未知身份')}，"
            f"与你的关系：{c.get('relationship_to_player', '未知')}，"
            f"好感度：{fav}（{_favorability_label(fav)}），"
            f"状态：{c.get('status', '存活')}"
        )
        if c.get("last_interaction"):
            lines.append(f"  最近互动：{str(c['last_interaction'])[:80]}")

    logger.info(
        "CHAR_PREFETCH: picked=%s%s",
        [c.get("name") for c in picked],
        "" if len(scored) <= limit else f" (候选 {len(scored)})",
    )
    return "\n".join(lines) + "\n\n" + user_input


async def _character_tool_handler(
    tool_name: str,
    arguments_json: str,
    *,
    characters_state: Optional[Dict],
) -> str:
    """Tool call 处理函数：根据 name 查询角色详情

    由 DeepSeek provider 的 tool loop 调用，返回 JSON 字符串。
    """
    try:
        args = json.loads(arguments_json)
    except json.JSONDecodeError:
        return json.dumps({"error": "参数解析失败"}, ensure_ascii=False)

    name = args.get("name", "")
    if not name:
        return json.dumps({"error": "缺少 name 参数"}, ensure_ascii=False)

    if not characters_state:
        return json.dumps({"found": False, "message": "暂无角色追踪数据"}, ensure_ascii=False)

    chars = characters_state.get("characters", [])
    for c in chars:
        if c.get("name") == name:
            fav = c.get("favorability", 0)
            c_copy = dict(c)
            c_copy["favorability_label"] = _favorability_label(fav)
            return json.dumps({"found": True, "character": c_copy}, ensure_ascii=False)

    return json.dumps({"found": False, "message": f"未找到角色「{name}」"}, ensure_ascii=False)


class GameService:
    """游戏服务"""

    # ── 角色查询 ──────────────────────────────────────────

    @staticmethod
    async def get_available_characters(
        db: AsyncSession,
        novel: Optional[str] = None,
        timeline: Optional[str] = None,
    ) -> Dict:
        """获取可用角色列表，按小说和时间节点筛选"""
        result: Dict[str, Dict[str, List[str]]] = {}

        stmt = select(PresetCharacter).options(selectinload(PresetCharacter.timelines))
        if novel:
            stmt = stmt.where(PresetCharacter.novel == novel)
        stmt = stmt.order_by(PresetCharacter.novel, PresetCharacter.id)

        rows = await db.execute(stmt)
        characters = rows.scalars().all()

        for char in characters:
            n_name = char.novel
            if n_name not in result:
                result[n_name] = {}
            for tl in char.timelines:
                if timeline and tl.timeline != timeline:
                    continue
                result[n_name].setdefault(tl.timeline, []).append(char.name)

        return result

    @staticmethod
    async def get_preset_character(
        db: AsyncSession, novel: str, character_name: str, timeline: str
    ) -> Optional[Dict]:
        """获取预设角色信息"""
        stmt = (
            select(PresetCharacter)
            .options(selectinload(PresetCharacter.timelines))
            .where(PresetCharacter.novel == novel, PresetCharacter.name == character_name)
        )
        row = await db.execute(stmt)
        char = row.scalar_one_or_none()

        if not char:
            return None

        tl_match = None
        for tl in char.timelines:
            if tl.timeline == timeline:
                tl_match = tl
                break

        if not tl_match:
            return None

        return {
            "name": char.name,
            "gender": char.gender,
            # 预设角色跨节点年龄不同，单一数字会误导（张辽 190 年 22 岁、200 年 32 岁），
            # 因此不下发年龄；提示词里也不提岁数。自定义角色不受影响。
            "age": None,
            "rank": char.rank,
            "background": char.background,
            "starting_points": char.starting_points,
            "novel": char.novel,
            "timeline": timeline,
            "dynamic_background": tl_match.background,
            "initial_scene_desc": tl_match.initial_scene,
            "mission": tl_match.mission,
            "initial_choices": tl_match.initial_choices,
        }

    # ── 使命推进 ──────────────────────────────────────────

    @staticmethod
    async def generate_custom_mission(character_info: Dict) -> Dict:
        """自定义角色：按背景让 LLM 现拟一条使命，失败则给一条保守的通用使命。"""
        provider = get_provider()
        mission = None
        if hasattr(provider, "generate_mission"):
            try:
                mission = await provider.generate_mission(character_info)
            except Exception as e:
                logger.warning("CUSTOM_MISSION_FAIL: %s", e)
        if mission:
            logger.info("CUSTOM_MISSION_OK: %s → %s", character_info.get("name"), mission.get("title"))
            return mission

        return {
            "title": "先活过这十二天",
            "goal": "在一个不属于你的时代里站稳脚跟，先活下去，再谈别的",
            "stages": [
                {"name": "找到一个落脚处", "detail": "有屋顶、有水，最好还有个人愿意搭话"},
                {"name": "换到第一份活命的东西", "detail": "靠手艺、力气或嘴皮子换"},
                {"name": "让一个人记住你的名字", "detail": "这人以后可能救你，也可能卖你"},
            ],
            "deadline_turns": 12,
            "stakes": "站不稳，这个时代的第一次冬天就会把你筛掉",
        }

    DEFAULT_INITIAL_CHOICES = ["开始按原剧情初始发展", "尝试改变剧情走向", "先观察环境"]

    @staticmethod
    async def generate_custom_choices(character_info: Dict) -> list:
        """自定义角色：开局现拟三条具体行动；超时/失败回退通用三条。"""
        import asyncio
        provider = get_provider()
        if not hasattr(provider, "generate_initial_choices"):
            return GameService.DEFAULT_INITIAL_CHOICES
        try:
            choices = await asyncio.wait_for(
                provider.generate_initial_choices(character_info), timeout=6
            )
        except Exception as e:  # noqa: BLE001
            logger.warning("CUSTOM_CHOICES_FALLBACK: %s", e)
            return GameService.DEFAULT_INITIAL_CHOICES
        if not isinstance(choices, list) or len(choices) < 3:
            return GameService.DEFAULT_INITIAL_CHOICES
        logger.info("CUSTOM_CHOICES_OK: %s → %s", character_info.get("name"), choices[:1])
        return choices[:3]

    @staticmethod
    def init_mission_state(mission: Optional[Dict]) -> Optional[Dict]:
        """开局：把角色使命定义变成一份可推进的进度状态。"""
        if not isinstance(mission, dict) or not mission.get("stages"):
            return None
        deadline = int(mission.get("deadline_turns") or 10)
        return {
            "mission": mission,
            "stage_index": 0,
            "deadline_turns": deadline,
            "days_left": deadline,
            "turns_used": 0,
            "penalty": 0,
            "stage_progress": 0,    # 当前阶段累计推进次数（两次明显推进视为完成）
            "status": "active",     # active / done / failed
            "last_label": "",       # 推进 / 停滞 / 恶化
            "last_note": "",
            "log": [],
        }

    @staticmethod
    def apply_mission_update(session, update: Optional[Dict]) -> Dict:
        """按本回合判定推进使命，返回 {"points": 额外积分, "achievements": [...], "mission": 摘要}。"""
        result = {"points": 0, "achievements": [], "mission": None}
        stored = session.mission_state
        if not isinstance(stored, dict) or not isinstance(stored.get("mission"), dict):
            return result

        # 注意：必须复制后整体赋值。原地改 JSON 列里的 dict，SQLAlchemy 记录的新旧值
        # 是同一个对象，flush 时判定“没变化”，更新会静默丢失。
        ms = dict(stored)
        ms["log"] = list(ms.get("log") or [])

        mission = ms["mission"]
        stages = mission.get("stages") or []
        upd = update if isinstance(update, dict) else {}

        advance = bool(upd.get("advance"))
        stage_done = bool(upd.get("stage_done"))
        setback = bool(upd.get("setback"))
        note = str(upd.get("note") or "")[:60]

        # 节奏兜底：同一阶段累计两次明显推进就算完成。
        # 模型判 stage_done 偏保守时，玩家也不会一直磨在同一件事上。
        if advance and not stage_done:
            ms["stage_progress"] = int(ms.get("stage_progress") or 0) + 1
            if ms["stage_progress"] >= 2:
                stage_done = True
                note = (note + "（推进到位）") if note else "推进到位"
        elif stage_done:
            ms["stage_progress"] = 0

        ms["turns_used"] = int(ms.get("turns_used") or 0) + 1
        if setback:
            # 代价上限 = 期限的 1/3，避免连续恶化把使命直接烧穿
            penalty_cap = 2  # 最多额外烧 2 回合，避免连续恶化把一局直接烧死
            ms["penalty"] = min(int(ms.get("penalty") or 0) + 1, penalty_cap)
        ms["days_left"] = max(
            0,
            int(ms.get("deadline_turns") or 10) - ms["turns_used"] - int(ms.get("penalty") or 0),
        )

        if stage_done and ms.get("status") == "active":
            idx = int(ms.get("stage_index") or 0)
            if idx < len(stages):
                ms["stage_index"] = idx + 1
                ms["stage_progress"] = 0
                result["points"] += 10
                result["achievements"].append(f"阶段达成：{stages[idx].get('name', '')}")
                ms["log"].append({"turn": ms["turns_used"], "stage": stages[idx].get("name", ""), "note": note})

        if ms.get("status") == "active" and int(ms.get("stage_index") or 0) >= len(stages):
            ms["status"] = "done"
            result["points"] += 20
            result["achievements"].append(f"使命达成：{mission.get('title', '')}")
        elif ms.get("status") == "active" and ms["days_left"] <= 0:
            ms["status"] = "failed"
            result["achievements"].append(f"使命未竟：{mission.get('title', '')}")

        # 死亡优先级最高：一旦判定死亡，这一局立即结束，不再推进阶段
        if bool(upd.get("character_dead")):
            ms["status"] = "dead"
            result["achievements"].append(f"终局：{mission.get('title', '')}")

        ms["last_label"] = "推进" if (advance or stage_done) else ("恶化" if setback else "停滞")
        if ms.get("status") == "dead":
            ms["last_label"] = "终局"
            ms["last_note"] = note or "主角死了，这一局结束"
        else:
            ms["last_note"] = note

        session.mission_state = ms  # 复制后整体赋值，确保被判定为脏数据
        result["mission"] = GameService.mission_public(session)
        return result

    @staticmethod
    async def enter_next_act(session, db=None) -> bool:
        """上一幕失败后，进入下一幕。

        第二幕、第三幕……都走这里：先让 LLM 结合"到底输在哪"生成新使命，
        失败时才退回通用模板。返回 True 表示本回合已经是新的一幕。
        """
        stored = session.mission_state
        if not isinstance(stored, dict) or not isinstance(stored.get("mission"), dict):
            return False
        if stored.get("status") != "failed":
            return False

        prev_act = int(stored.get("act") or 1)
        next_act = prev_act + 1
        mission = dict(stored["mission"])

        # 最近几段剧情：让新一幕接着失败的现场，而不是凭空重启
        recent_story = ""
        if db is not None:
            try:
                rows = (
                    await db.execute(
                        select(SceneHistory)
                        .where(SceneHistory.game_session_id == session.id)
                        .order_by(SceneHistory.turn_index.desc())
                        .limit(3)
                    )
                ).scalars().all()
                recent_story = "\n\n".join(
                    r.scene_description for r in reversed(rows) if r.scene_description
                )
            except Exception as exc:
                logger.warning("NEXT_ACT_CONTEXT_FAIL: %s", exc)

        context = {
            "next_act": next_act,
            "name": session.character_name,
            "rank": session.character_rank,
            "age": session.character_age,
            "gender": session.character_gender,
            "novel": session.novel,
            "timeline": session.timeline,
            "failed_mission": mission,
            "last_note": stored.get("last_note") or "",
            "turns_used": stored.get("turns_used") or 0,
            "recent_story": recent_story,
        }

        generated = None
        provider = get_provider()
        if hasattr(provider, "generate_next_act"):
            try:
                generated = await provider.generate_next_act(context)
            except Exception as exc:
                logger.warning("NEXT_ACT_FAIL: %s", exc)

        if generated:
            mission = generated
            logger.info("NEXT_ACT_OK: session=%d act=%d title=%s", session.id, next_act, mission.get("title"))
        else:
            base_title = str(mission.get("title", "")).rstrip("…")
            mission = {
                "title": base_title[:12] or "活下去",
                "goal": "上一幕的目标已经废了，先从这个局面里脱身，再谈别的",
                "stages": [
                    {"name": "离开失败的现场", "detail": "先走到没人的地方，把伤和气息稳住"},
                    {"name": "找一个还愿意搭话的人", "detail": "这个人可能救你，也可能卖你"},
                    {"name": "换到一条新的活路", "detail": "用身上还剩的东西去换"},
                ],
                "deadline_turns": 10,
                "stakes": "这一幕再输，就真的没有下一幕了",
            }
            logger.warning("NEXT_ACT_FALLBACK: session=%d act=%d", session.id, next_act)

        cn = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十"]
        act_label = f"第{cn[next_act] if next_act < len(cn) else next_act}幕"
        mission["title"] = f"{act_label}·{mission.get('title', '')}"[:24]
        mission["deadline_turns"] = mission.get("deadline_turns") or 10

        ms = dict(stored)
        ms["log"] = list(ms.get("log") or [])
        ms["mission"] = mission
        ms["act"] = next_act
        ms["stage_index"] = 0
        ms["stage_count"] = len(mission.get("stages") or []) or 3
        ms["stage_name"] = (mission.get("stages") or [{}])[0].get("name", "")
        ms["stage_progress"] = 0
        ms["deadline_turns"] = mission["deadline_turns"]
        ms["days_left"] = mission["deadline_turns"]
        ms["turns_used"] = 0
        ms["penalty"] = 0
        ms["status"] = "active"
        ms["last_label"] = ""
        ms["last_note"] = f"使命失败，进入{act_label}"
        ms["log"].append({"turn": 0, "stage": f"{act_label}开启", "note": mission.get("goal", "")})

        session.mission_state = ms
        return True

    @staticmethod
    def is_ended(session) -> bool:
        """这一局是否已经结束（主角死亡）。"""
        ms = session.mission_state
        return isinstance(ms, dict) and ms.get("status") == "dead"

    @staticmethod
    def mission_public(session) -> Optional[Dict]:
        """给前端的最小使命视图。"""
        ms = session.mission_state
        if not isinstance(ms, dict) or not isinstance(ms.get("mission"), dict):
            return None
        mission = ms["mission"]
        stages = mission.get("stages") or []
        idx = int(ms.get("stage_index") or 0)
        return {
            "title": mission.get("title", ""),
            "goal": mission.get("goal", ""),
            "stakes": mission.get("stakes", ""),
            "stage_index": idx,
            "stage_count": len(stages),
            "stage_name": stages[idx].get("name", "") if idx < len(stages) else "",
            "stages": [s.get("name", "") for s in stages],
            "days_left": int(ms.get("days_left") or 0),
            "deadline_turns": int(ms.get("deadline_turns") or 0),
            "status": ms.get("status", "active"),
            "act": int(ms.get("act") or 1),
            "ended": ms.get("status") == "dead",
            "last_label": ms.get("last_label", ""),
            "last_note": ms.get("last_note", ""),
        }

    # ── 对话历史与上下文压缩 ──────────────────────────────

    @staticmethod
    async def build_conversation_history(
        db: AsyncSession,
        game_session_id: int,
    ) -> ConversationContext:
        """构建 LLM 对话上下文，含自动压缩逻辑

        返回 ConversationContext，包含：
        - messages: 可直接传给 LLM 的消息列表
        - needs_compression: 是否需要后台执行摘要
        - turns_for_compression: 待压缩的轮次
        """
        # 加载游戏会话（获取 summary 字段）
        session = await db.get(GameSession, game_session_id)
        if not session:
            logger.warning("HISTORY: 会话不存在 id=%d", game_session_id)
            return ConversationContext()

        running_summary = session.running_summary
        summary_turn_count = session.summary_turn_count or 0

        # 查询场景历史（按时间排序）
        scene_stmt = (
            select(SceneHistory)
            .where(SceneHistory.game_session_id == game_session_id)
            .order_by(SceneHistory.turn_index.asc())
        )
        scene_result = await db.execute(scene_stmt)
        scenes = scene_result.scalars().all()

        # 查询选择历史
        choice_stmt = (
            select(ChoiceHistory)
            .where(ChoiceHistory.game_session_id == game_session_id)
            .order_by(ChoiceHistory.turn_index.asc())
        )
        choice_result = await db.execute(choice_stmt)
        choices = choice_result.scalars().all()

        total_turns = len(scenes)

        # 构建无冗余的对话历史（不含【可选行动】列表）
        def _build_plain_history(scenes_slice, choices_slice) -> List[Dict]:
            history = []
            for i, sc in enumerate(scenes_slice):
                history.append({
                    "role": "assistant",
                    "content": sc.scene_description or "",
                })
                if i < len(choices_slice):
                    history.append({
                        "role": "user",
                        "content": f"我选择：「{choices_slice[i].choice}」",
                    })
            return history

        threshold = settings.CONTEXT_COMPRESSION_THRESHOLD
        recent = settings.CONTEXT_RECENT_TURNS

        if total_turns <= threshold:
            # 未达阈值：返回完整历史（截断到 max_history_turns）
            max_msgs = settings.DEEPSEEK_MAX_HISTORY_TURNS * 2
            full_history = _build_plain_history(scenes, choices)
            return ConversationContext(
                messages=full_history[-max_msgs:],
                total_turns=total_turns,
            )

        # 已达阈值：组装"前情提要 + 最近 N 轮"
        old_turns_end = total_turns - recent
        recent_scenes = scenes[-recent:]
        recent_choices = choices[-recent:]
        recent_messages = _build_plain_history(recent_scenes, recent_choices)

        if running_summary:
            # 有摘要：前缀 + 最近轮
            # 注：人物关系通过 tool calling 按需查询
            prefix = [
                {
                    "role": "user",
                    "content": (
                        "【前情提要】以下是之前发生的主要事件的概要，"
                        "请记住这些信息以保持故事连贯性：\n\n"
                        f"{running_summary}"
                    ),
                },
                {
                    "role": "assistant",
                    "content": "我已了解之前的故事背景，会保持情节的连贯性。",
                },
            ]
            messages = prefix + recent_messages
        else:
            # 首次压缩但摘要还没生成：用 max_history_turns 兜底
            max_msgs = settings.DEEPSEEK_MAX_HISTORY_TURNS * 2
            full_history = _build_plain_history(scenes, choices)
            messages = full_history[-max_msgs:]

        # 判断是否需要触发后台压缩
        needs_compression = summary_turn_count < old_turns_end
        turns_for_compression = []
        if needs_compression:
            # 提取摘要未覆盖的旧轮
            new_start = summary_turn_count
            turns_for_compression = _build_plain_history(
                scenes[new_start:old_turns_end],
                choices[new_start:old_turns_end],
            )

        logger.info(
            "HISTORY: total_turns=%d summary_turns=%d messages=%d needs_compression=%s compress_turns=%d",
            total_turns,
            summary_turn_count,
            len(messages),
            needs_compression,
            len(turns_for_compression),
        )

        return ConversationContext(
            messages=messages,
            total_turns=total_turns,
            needs_compression=needs_compression,
            turns_for_compression=turns_for_compression,
        )

    @staticmethod
    async def compress_and_store_context(
        game_session_id: int,
        turns_to_compress: List[Dict],
        total_turns: int,
    ) -> None:
        """后台任务：压缩旧对话并存入数据库

        使用独立的 DB 会话，在 HTTP 响应之后执行。
        失败时静默返回，下次请求会自动重试。
        """
        from app.services.context_compressor import (
            build_summary_prompt,
            call_summarization,
            extract_characters,
        )

        try:
            async with AsyncSessionLocal() as db:
                session = await db.get(GameSession, game_session_id)
                if not session:
                    logger.error("COMPRESS: session not found id=%d", game_session_id)
                    return

                existing_summary = session.running_summary
                prompt = build_summary_prompt(existing_summary, turns_to_compress)
                new_summary = await call_summarization(prompt)

                if new_summary:
                    session.running_summary = new_summary
                    session.summary_turn_count = (
                        total_turns - settings.CONTEXT_RECENT_TURNS
                    )

                    # ── 角色提取（独立于摘要，失败不影响摘要存储）──
                    try:
                        existing_state = session.characters_state
                        # 摘要可能压缩掉最新转折（刘邦已离营之类），
                        # 人物状态额外喂一遍最近几轮的原文，避免状态停在几回合前。
                        recent_text = "\n".join(
                            f"【{'场景' if m.get('role') == 'assistant' else '玩家'}】"
                            f"{(m.get('content') or '')[:600]}"
                            for m in (turns_to_compress or [])[-4:]
                        )
                        extract_input = new_summary
                        if recent_text:
                            extract_input = (
                                f"{new_summary}\n\n【最近原始剧情（人物所在位置与在场状态以此为准）】\n"
                                f"{recent_text}"
                            )
                        char_state = await extract_characters(
                            extract_input, existing_state
                        )
                        if char_state:
                            char_state["last_updated_turn"] = (
                                session.summary_turn_count
                            )
                            session.characters_state = char_state
                            logger.info(
                                "CHARACTERS_UPDATED: session=%d count=%d turn=%d",
                                game_session_id,
                                len(char_state.get("characters", [])),
                                char_state["last_updated_turn"],
                            )
                    except Exception as e:
                        logger.exception(
                            "CHARACTERS_EXTRACT_FAILED: session=%d err=%s",
                            game_session_id, e,
                        )
                    # ──────────────────────────────────────────

                    await db.commit()
                    logger.info(
                        "COMPRESS_OK: session=%d turns_compressed=%d summary_chars=%d",
                        game_session_id,
                        len(turns_to_compress),
                        len(new_summary),
                    )
                else:
                    logger.warning(
                        "COMPRESS_FAIL: summarization returned empty, will retry next turn"
                    )

        except Exception as e:
            logger.exception("COMPRESS_ERROR: session=%d error=%s", game_session_id, e)

    # ── LLM 调用 ──────────────────────────────────────────

    @staticmethod
    async def call_llm_api(
        user_input: str,
        character_info: Dict,
        session_id: Optional[str] = None,
        history: Optional[List[Dict]] = None,
        characters_state: Optional[Dict] = None,
    ) -> tuple[Optional[str], Optional[str]]:
        """调用 LLM API 生成场景

        如果提供了 characters_state，启用 tool calling，
        LLM 可通过 query_character() 按需查询任何角色信息。
        """
        t_start = time.time()
        provider = get_provider()

        tools = None
        tool_handler = None

        if characters_state:
            # 创建 tool handler，让 LLM 主动查询角色信息
            cs = characters_state  # capture for closure
            tool_handler = lambda name, args: _character_tool_handler(
                name, args, characters_state=cs,
            )
            from app.services.llm.deepseek_provider import CHARACTER_TOOLS
            tools = CHARACTER_TOOLS

        prefetched_input = _inject_character_context(
            user_input, characters_state, history=history
        )

        from app.core import observability as obs
        with obs.stage("narrative"):
            result = await provider.generate(
                character_info,
                prefetched_input,
                session_id,
                history=history,
                tools=tools,
                tool_handler=tool_handler,
            )
        t_elapsed = time.time() - t_start
        logger.info(
            "LLM_CALL: time=%.1fs provider=%s success=%s",
            t_elapsed,
            settings.LLM_PROVIDER,
            result[0] is not None,
        )
        return result

    @staticmethod
    async def stream_story_text(
        user_input: str,
        character_info: Dict,
        session_id: Optional[str] = None,
        history: Optional[List[Dict]] = None,
        characters_state: Optional[Dict] = None,
    ):
        """流式生成纯剧情文本。

        characters_state 中的角色信息会预注入到 prompt 中，
        不经过 tool calling，保证真正的流式输出。
        """
        provider = get_provider()

        # 预注入角色上下文到 user_input，避免 tool calling 阻塞流式输出
        augmented_input = _inject_character_context(
            user_input, characters_state, history=history
        )

        if hasattr(provider, "stream_story"):
            return await provider.stream_story(
                character_info,
                augmented_input,
                session_id,
                history=history,
            )

        raw_text, new_session_id = await provider.generate(
            character_info,
            augmented_input,
            session_id,
            history=history,
        )

        async def iterator():
            if raw_text:
                yield raw_text

        return iterator(), new_session_id

    @staticmethod
    async def generate_scene_metadata(
        scene_description: str,
        character_info: Dict,
        user_input: str,
        history: Optional[List[Dict]] = None,
    ) -> Dict:
        """根据剧情生成选项、积分和成就。"""
        provider = get_provider()
        from app.core import observability as obs
        if hasattr(provider, "generate_scene_metadata"):
            with obs.stage("choices"):
                return await provider.generate_scene_metadata(
                    scene_description,
                    character_info,
                    user_input,
                    history=history,
                )

        with obs.stage("choices"):
            choices = await provider.generate_choices(scene_description, character_info, history=history)
        return {
            "choices": choices,
            "game_update": {"points_awarded": 0, "new_achievement": ""},
        }

    @staticmethod
    async def judge_mission(
        scene_description: str,
        character_info: Dict,
        user_input: str,
    ) -> Optional[Dict]:
        """调用独立的使命裁判；不支持时返回 None（由调用方按停滞处理）。"""
        provider = get_provider()
        if hasattr(provider, "judge_mission"):
            try:
                with obs.stage("mission"):
                    return await provider.judge_mission(scene_description, character_info, user_input)
            except Exception as e:
                logger.warning("JUDGE_MISSION_FAIL: %s", e)
        return None

    @staticmethod
    def parse_llm_response(raw_text: str, game_session_id: int = 0) -> Optional[Dict]:
        """解析 LLM 返回的 JSON"""
        t_start = time.time()

        if not raw_text:
            logger.warning("PARSE: raw_text为空（None或空字符串）")
            return None

        # 始终保存原始响应到日志文件
        _log_llm_response(raw_text, game_session_id, success=False)

        # 若原始响应全是空白，记录 hex
        if raw_text.isspace():
            hex_preview = raw_text[:100].encode("utf-8").hex(" ")
            logger.warning(
                "PARSE: 原始响应全是空白字符 len=%d hex前100字节=%s",
                len(raw_text), hex_preview,
            )
            return None

        # 先尝试直接 json.loads 整个文本（LLM 按要求输出纯 JSON 时直接命中）
        try:
            result = json.loads(raw_text)
            if isinstance(result, dict) and 'scene_description' in result:
                logger.info("PARSE_DIRECT: 直接 json.loads 成功")
                return GameService._validate_and_fill_result(result, raw_text, game_session_id)
        except (json.JSONDecodeError, ValueError):
            pass

        # 正则提取最外层 {...}（兜底 LLM 输出含多余文字的情况）
        json_match = re.search(r'\{.*\}', raw_text, re.DOTALL)
        if not json_match:
            logger.warning(
                "PARSE: 未找到JSON对象 len=%d 前100字符=%.100s 后100字符=%.100s",
                len(raw_text),
                raw_text[:100].replace("\n", "\\n"),
                raw_text[-100:].replace("\n", "\\n"),
            )
            return None

        json_str = json_match.group()

        # 预处理：只转义 JSON 字符串值内部的非法控制字符，不动 JSON 结构
        def _sanitize_json(s: str) -> str:
            def _escape_inner(m: re.Match) -> str:
                content = m.group(1)
                buf = []
                for ch in content:
                    cp = ord(ch)
                    if cp < 0x20:
                        if ch == '\n':
                            buf.append('\\n')
                        elif ch == '\r':
                            buf.append('\\r')
                        elif ch == '\t':
                            buf.append('\\t')
                        else:
                            buf.append(f'\\u{cp:04x}')
                    else:
                        buf.append(ch)
                return '"' + ''.join(buf) + '"'

            # 匹配 JSON 字符串值 "..."，处理内部转义
            return re.sub(r'"((?:[^"\\]|\\.)*)"', _escape_inner, s)

        json_str = _sanitize_json(json_str)

        try:
            result = json.loads(json_str)
        except json.JSONDecodeError as e:
            t_elapsed = time.time() - t_start
            logger.exception(
                "PARSE_JSON_ERROR: time=%.3fs error=%s json前200字符=%s",
                t_elapsed, e, json_str[:200],
            )
            return None

        return GameService._validate_and_fill_result(result, raw_text, game_session_id)

    @staticmethod
    def _validate_and_fill_result(
        result: Dict,
        raw_text: str,
        game_session_id: int,
    ) -> Optional[Dict]:
        """校验并补齐 LLM JSON 响应的字段"""
        required = ['scene_description', 'choices', 'game_update']
        missing = [k for k in required if k not in result]
        if missing:
            logger.warning("PARSE: JSON缺少字段 missing=%s", missing)
            return None

        if not isinstance(result['choices'], list) or len(result['choices']) == 0:
            result['choices'] = ["继续探索", "伺机而动", "随机应变", "与人交谈", "静观其变"]

        if len(result['choices']) < 5:
            defaults = ["继续探索", "伺机而动", "随机应变", "与人交谈", "静观其变"]
            for d in defaults:
                if len(result['choices']) >= 5:
                    break
                if d not in result['choices']:
                    result['choices'].append(d)

        game_update = result.setdefault('game_update', {})
        game_update.setdefault('points_awarded', 0)
        try:
            game_update['points_awarded'] = max(-100, min(int(game_update['points_awarded']), 100))
        except (TypeError, ValueError):
            game_update['points_awarded'] = 0
        game_update.setdefault('new_achievement', "")

        _log_llm_response(raw_text, game_session_id, success=True)

        logger.info(
            "PARSE_OK: scene=%.50s choices=%d points=%d chars=%d",
            result['scene_description'][:50],
            len(result['choices']),
            game_update.get('points_awarded', 0),
            len(raw_text),
        )
        return result

    @staticmethod
    def get_fallback_scene(user_action: str) -> Dict:
        """获取备用场景（LLM 调用失败时使用）"""
        logger.info("FALLBACK: 使用备用场景 action=%s", user_action)
        return {
            "scene_description": (
                f"风云突变！你刚刚选择了「{user_action}」，"
                f"四周的气氛骤然紧张起来。远处传来隐约的马蹄声，"
                f"像是有什么大事即将发生。你深吸一口气，绷紧了神经。"
            ),
            "choices": ["拔剑应对", "冷静观察", "高声质问", "悄然退后", "寻求盟友"],
            "game_update": {"points_awarded": 7, "new_achievement": "随机应变"},
        }
