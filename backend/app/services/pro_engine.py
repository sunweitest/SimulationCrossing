"""专业模式（灰度）：导演 → NPC 各自决策 → 裁判结算 → 交给叙事模型。

只做一件事：把「这一回合场上谁在动、他们各自想干什么、结果怎么判」算清楚，
然后把这套结论作为硬约束交给现有的叙事链路。叙事、选项、使命、配额、存档全部复用原有实现。

设计取舍（对应 docs/专业模式技术方案-v0.2.md）：
- 不做第二套行动接口、不引入 LangGraph；阶段产物落 pro_turn_runs。
- NPC 只拿到自己知道的事实（pro_facts.known_by 过滤），导演的全局视角不下发。
- 只展示公开行动卡，不返回思维链；失败就降级回娱乐模式，不阻断玩家。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import release_db
from app.models.models import CharacterTimeline, GameSession, PresetCharacter, ProFact, ProTurnRun
from app.services.game_service import get_provider

logger = logging.getLogger(__name__)

MAX_NPCS = 3


def pro_worlds() -> set:
    raw = (settings.PRO_MODE_WORLDS or "三国演义").replace("，", ",")
    return {w.strip() for w in raw.split(",") if w.strip()}


def enabled_for(novel: str) -> bool:
    worlds = pro_worlds()
    return bool(worlds) and ("*" in worlds or novel in worlds)


@dataclass
class ProPlan:
    brief: Dict
    npc_actions: List[Dict] = field(default_factory=list)
    resolution: Dict = field(default_factory=dict)
    fallback_used: bool = False
    # 本回合实际消耗的行动次数：叙事 1 + 导演 1 + 出手的 NPC 各 1 + 裁判 1
    charge: int = 1
    # 战役模式：裁判给出的节拍推进/节点结果，交给 campaigns.apply_resolution 校验后写回
    campaign_update: Dict = field(default_factory=dict)
    # 本回合结束后已离场的角色名：叙事不得让他们再出现
    absent_names: List[str] = field(default_factory=list)

    def cards(self) -> List[Dict]:
        """给前端的公开行动卡：只有公开描述，不含意图与私密信息。"""
        return [
            {"character": a.get("character"), "public": a.get("public"), "target": a.get("target")}
            for a in self.npc_actions
            if a.get("public")
        ]

    def to_context(self) -> str:
        lines = []
        if self.brief.get("public_brief"):
            lines.append(f"局势：{self.brief['public_brief']}")
        if self.brief.get("pressure"):
            lines.append(f"压力：{self.brief['pressure']}")
        if self.npc_actions:
            lines.append("本回合其他人的行动：")
            for a in self.npc_actions:
                if a.get("public"):
                    lines.append(f"- {a.get('character')}：{a.get('public')}")
        r = self.resolution or {}
        if r:
            verdict = {"success": "得手", "partial": "部分得手", "fail": "失手"}.get(
                r.get("outcome"), r.get("outcome", "")
            )
            lines.append(f"裁判结论：{verdict}")
            for reason in (r.get("reasons") or [])[:3]:
                lines.append(f"依据：{reason}")
            for cost in (r.get("costs") or [])[:3]:
                lines.append(f"代价：{cost}")
            lines.append(
                "写作要求：以上结论已定，不得改写胜负；把其他人的行动写进场面，"
                "让读者能从细节里看出这些行动发生过。"
            )
        if self.absent_names:
            lines.append(
                "已离场（本回合及之后都不得再出现、不得再说话、不得被写成在场）："
                + "、".join(self.absent_names)
            )
        return "\n".join(lines)


class ProEngine:
    # ── 基础调用 ────────────────────────────────────────────
    @staticmethod
    async def _json_call(prompt: str, *, max_tokens: int = 700, temperature: float = 0.8,
                         timeout: float = 45, thinking: bool = False,
                         stage: str = "pro") -> Optional[dict]:
        from app.core import observability as obs
        provider = get_provider()
        if not hasattr(provider, "_acreate"):
            return None
        try:
            with obs.stage(stage):
                resp = await provider._acreate(
                    model=settings.DEEPSEEK_MODEL,
                    messages=[
                        {"role": "system", "content": "你是互动小说的裁判与导演，只输出 JSON，不解释。"},
                        {"role": "user", "content": prompt},
                    ],
                    stream=False,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    timeout=timeout,
                    extra_body=(
                        {"thinking": {"type": "enabled"}, "reasoning_effort": settings.PRO_REASONING_EFFORT}
                        if thinking else {"thinking": {"type": "disabled"}}
                    ),
                )
            text = (resp.choices[0].message.content or "").strip()
            u = getattr(resp, "usage", None)
            if u is not None:
                logger.info(
                    "PRO_USAGE in=%s out=%s reasoning=%s think=%s",
                    getattr(u, "prompt_tokens", None),
                    getattr(u, "completion_tokens", None),
                    getattr(getattr(u, "completion_tokens_details", None), "reasoning_tokens", None),
                    thinking,
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("PRO_LLM_FAIL: %s", exc)
            return None
        match = re.search(r"\{.*\}", text, re.S)
        parsed = None
        if match:
            try:
                parsed = json.loads(match.group(0))
            except Exception as exc:  # noqa: BLE001
                logger.warning("PRO_LLM_BADJSON: %s | %s", exc, text[:120])
        if parsed is None:
            logger.warning("PRO_LLM_NOJSON: %s", text[:120])
            # 开了思考的那一次，思维链会吃掉 max_tokens 导致 JSON 被截断；关思考重试一次
            if thinking:
                return await ProEngine._json_call(
                    prompt, max_tokens=max_tokens, temperature=temperature,
                    timeout=timeout, thinking=False,
                )
            return None
        return parsed

    # ── 在场角色 ────────────────────────────────────────────
    @staticmethod
    async def pick_present(db: AsyncSession, session: GameSession) -> List[Dict]:
        rows = (
            await db.execute(
                select(PresetCharacter)
                .join(CharacterTimeline, CharacterTimeline.character_id == PresetCharacter.id)
                .where(
                    PresetCharacter.novel == session.novel,
                    CharacterTimeline.timeline == session.timeline,
                )
            )
        ).scalars().unique().all()
        scene_text = ""
        if isinstance(session.current_scene, dict):
            scene_text = session.current_scene.get("scene_description") or ""
        candidates = [c for c in rows if c.name != session.character_name]
        if not candidates:
            return []

        def score(c: PresetCharacter) -> tuple:
            mentioned = 1 if c.name in scene_text else 0
            return (mentioned, c.starting_points or 0)

        candidates.sort(key=score, reverse=True)
        return [
            {"key": c.name, "name": c.name, "rank": c.rank or "", "background": (c.background or "")[:160]}
            # 候选给 5 个，真正出手最多 3 个：让导演有得选，也别让场面变成一锅粥
            for c in candidates[:5]
        ]

    @staticmethod
    async def known_facts(db: AsyncSession, session_id: int, character_key: str) -> List[str]:
        rows = (
            await db.execute(select(ProFact).where(ProFact.session_id == session_id))
        ).scalars().all()
        out = []
        for f in rows:
            known = f.known_by or []
            if character_key in known:
                out.append(f.text)
        return out[-8:]

    # ── 编排 ────────────────────────────────────────────────
    @staticmethod
    async def plan(db: AsyncSession, session: GameSession, action: str,
                   campaign: Optional[Dict] = None) -> ProPlan:
        t0 = time.time()
        if campaign:
            present = campaign.get("npcs") or []
        else:
            present = await ProEngine.pick_present(db, session)
        # 后面是导演/NPC/裁判的多次 LLM 调用，先把读事务结束、归还连接
        await release_db(db)
        scene = (session.current_scene or {}).get("scene_description", "")
        names = "、".join(f"{p['name']}（{p['rank']}）" for p in present) or "无"

        # 战役模式：把本幕目标、公开局势与不可改动的史实交给导演
        campaign_block = ""
        if campaign:
            b = campaign.get("beat") or {}
            campaign_block = (
                f"\n【战役】{campaign.get('title')} · 第 {int(b.get('index') or 0) + 1}/"
                f"{b.get('count')} 幕「{b.get('title')}」"
                f"\n本幕目标：{b.get('objective')}"
                f"\n冲突：{b.get('conflict')}"
                f"\n公开局势：{b.get('public_info')}"
                f"\n不可违背的史实：{'；'.join(campaign.get('anchors') or []) or '（无）'}"
                f"\n已离场角色（不得再安排行动，也不得写成在场）：{'、'.join(campaign.get('absent_names') or []) or '（无）'}"
            )

        brief_prompt = f"""世界：{session.novel}｜时间节点：{session.timeline}
玩家角色：{session.character_name}（{session.character_rank}）
当前场面：{scene[:500]}{campaign_block}
玩家这一回合做了：{action}
场上其他角色：{names}

请以导演视角整理这一回合：
- public_brief：一句话说清此刻场上的局势（谁占上风、什么还没解决），不超过 40 字。
- pressure：这一回合的时间/恶化压力，不超过 25 字。
- stakes：玩家失败会失去什么，不超过 20 字。
- present：这一回合真正会出手的角色名，从「场上其他角色」里选 **2–3 个**——同一场面里坐着/站着的其他人都能对玩家这一动作做出反应，别只给一个人。
- solo：只有当场面里确实只剩一个人能行动（单人对峙、其他人都已离场/无关）时才填 true，并在 present 里只留 1 个。

只输出 JSON：{{"public_brief": "...", "pressure": "...", "stakes": "...", "present": ["名字"], "solo": false}}"""
        think_director = settings.PRO_THINKING in ("director_resolver", "all")
        # 导演要协调全局，值得开思考；思考链不落库、不下发
        brief = await ProEngine._json_call(
            brief_prompt, max_tokens=900 if think_director else 400,
            timeout=90, thinking=think_director, stage="director",
        ) or {}
        if not brief.get("public_brief"):
            # 导演失败 → 交由调用方降级
            return ProPlan(brief={}, fallback_used=True)

        wanted = [n for n in (brief.get("present") or []) if n]
        acting = [p for p in present if p["name"] in wanted][:MAX_NPCS]
        if not acting:
            acting = present[:2]
        # 导演偷懒只点一个人时补到 2 个：一个人唱独角戏不像"多角色在场"，玩家会觉得亏
        if len(acting) < 2 and not brief.get("solo") and len(present) >= 2:
            for p in present:
                if p not in acting:
                    acting.append(p)
                if len(acting) >= 2:
                    break

        # 每个 NPC 知道的事实先查好，再释放连接，LLM 调用期间不占数据库
        facts_map = {}
        for _p in acting:
            facts_map[_p["key"]] = await ProEngine.known_facts(db, session.id, _p["key"])
        await release_db(db)

        async def npc_turn(p: Dict) -> Optional[Dict]:
            facts = facts_map.get(p["key"], [])
            fact_text = "\n".join(f"- {f}" for f in facts) or "（你只知道眼前看到的事）"
            role_block = ""
            if campaign:
                role_block = (
                    f"\n你的目标：{'、'.join(p.get('goals') or []) or '（自己判断）'}"
                    f"\n你与他人的关系：{json.dumps(p.get('relationships') or {}, ensure_ascii=False)}"
                    f"\n只有你知道的事：{'；'.join(p.get('private') or []) or '（无）'}"
                    f"\n本幕大家要解决的事：{(campaign.get('beat') or {}).get('objective')}"
                )
            prompt = f"""你是{session.novel}里的{p['name']}，{p['rank']}。
你的底色：{p['background']}{role_block}
你此刻知道的事（只有这些，别的一概不知）：
{fact_text}

场上局势：{brief.get('public_brief')}
压力：{brief.get('pressure')}
{session.character_name}刚刚：{action}

按你自己的目标行动一次。你看不到别人的计划，也不许知道你没被告知的事。
- intent：你这一步想达成什么，不超过 20 字。
- action：你具体做什么，不超过 30 字。
- target：动作指向的人或物。
- public：旁人一眼能看见的动作描述，不超过 24 字（这句会给玩家看）。

只输出 JSON：{{"intent": "...", "action": "...", "target": "...", "public": "..."}}"""
            data = await ProEngine._json_call(
                prompt, max_tokens=300, temperature=0.9, timeout=40, stage="npc",
            )
            if not data:
                return None
            data["character"] = p["name"]
            data["key"] = p["key"]
            return data

        npc_results = await asyncio.gather(*(npc_turn(p) for p in acting), return_exceptions=True)
        npc_actions = [r for r in npc_results if isinstance(r, dict)]

        campaign_rules = ""
        campaign_fields = ""
        if campaign:
            b = campaign.get("beat") or {}
            campaign_rules = (
                f"\n本幕目标：{b.get('objective')}\n本幕冲突：{b.get('conflict')}"
                f"\n本幕之后：{b.get('next_title') or '（这是最后一幕）'}"
                f"\n不可违背的史实：{'；'.join(campaign.get('anchors') or []) or '（无）'}"
                f"\n可用关键节点（只能从中选）：{'、'.join(b.get('nodes') or []) or '（无）'}"
                "\n如果玩家这一回合明显改变了史载结果（例如本该被杀/被扣留却脱身），"
                "把 rewrite_history 置 true。"
                "\n当本幕目标已基本达成、或局势已经推进到下一阶段（例如已经入席、已经动手、已经脱身），"
                "必须把 beat_done 置 true，并在 node_results 里写清完成的是哪个关键节点。"
                "\n必须在 scene_state 里写清本回合结束后谁还在场（present）、谁已经离场（absent），"
                "用角色姓名；离开过的人不得再回到 present，除非本回合剧情明确写了他们回来。"
            )
            campaign_fields = (
                ', "beat_done": false, "node_results": [{"node": "节点id", "result": "success/partial/fail"}],'
                ' "relation_changes": [{"character_id": "角色id", "note": "<=20字"}], "rewrite_history": false,'
                ' "scene_state": {"present": ["角色名"], "absent": ["角色名"]}'
            )

        resolver_prompt = f"""你是裁判。判定这一回合的结果。

玩家：{session.character_name}（{session.character_rank}）
玩家行动：{action}
局势：{brief.get('public_brief')}｜压力：{brief.get('pressure')}｜赌注：{brief.get('stakes')}
其他角色的行动：
{chr(10).join(f"- {a['character']}：{a.get('action')}（意图：{a.get('intent')}）" for a in npc_actions) or '- 无'}

判定规则：行动与局势、身份相符才算得手；力量或信息明显不足只能是部分得手或失手；
不能让玩家一句话解决整场冲突。给出 outcome（success / partial / fail）、reasons（1-3 条依据）、
costs（0-2 条代价）、facts（0-2 条本回合产生的新事实，每条要写 known_by 名单，只能包含亲历者）。{campaign_rules}

只输出 JSON：{{"outcome": "partial", "reasons": ["..."], "costs": ["..."],
"facts": [{{"text": "<=30字", "known_by": ["角色名"]}}]{campaign_fields}}}"""
        think_resolver = settings.PRO_THINKING in ("director_resolver", "all")
        resolution = await ProEngine._json_call(
            resolver_prompt, max_tokens=1100 if think_resolver else 500,
            temperature=0.6, timeout=90, thinking=think_resolver, stage="resolver",
        ) or {}
        if resolution.get("outcome") not in ("success", "partial", "fail"):
            resolution = {**resolution, "outcome": "partial", "reasons": resolution.get("reasons") or ["裁判输出无效，按部分得手处理"]}

        # 实际扣次：叙事 1 + 导演 1 + 每个真正出手的 NPC 1 + 裁判 1（导演降级时只扣 1）
        charge = 3 + len(npc_actions)
        campaign_update = {}
        if campaign:
            campaign_update = {
                "beat_done": bool(resolution.get("beat_done")),
                "node_results": resolution.get("node_results") or [],
                "relation_changes": resolution.get("relation_changes") or [],
                "scene_state": resolution.get("scene_state") or {},
                "rewrite_history": bool(resolution.get("rewrite_history")),
                "outcome": resolution.get("outcome"),
            }
        plan = ProPlan(brief=brief, npc_actions=npc_actions, resolution=resolution,
                       charge=charge, campaign_update=campaign_update,
                       absent_names=list((campaign or {}).get("absent_names") or []))
        logger.info(
            "PRO_PLAN_OK: session=%d npcs=%d outcome=%s charge=%d think=%s %.1fs",
            session.id, len(npc_actions), resolution.get("outcome"), charge,
            settings.PRO_THINKING, time.time() - t0,
        )
        return plan

    # ── 事实写回 ────────────────────────────────────────────
    @staticmethod
    async def persist_facts(db: AsyncSession, session: GameSession, plan: ProPlan,
                            turn_index: int) -> None:
        participants = {session.character_name} | {a["character"] for a in plan.npc_actions}
        for item in (plan.resolution.get("facts") or [])[:2]:
            text = (item.get("text") or "").strip()
            if not text:
                continue
            known = [n for n in (item.get("known_by") or []) if n in participants] or [session.character_name]
            db.add(ProFact(
                session_id=session.id, turn=turn_index, character_key=known[0],
                text=text, kind="event", visibility="private",
                source_event=f"turn:{turn_index}", known_by=known,
            ))

    # ── 运行记录（幂等 / 恢复点）────────────────────────────
    @staticmethod
    async def begin_run(db: AsyncSession, session: GameSession, action: str,
                        turn_request_id: Optional[str]) -> Optional[ProTurnRun]:
        if not turn_request_id:
            return None
        existing = (
            await db.execute(
                select(ProTurnRun).where(
                    ProTurnRun.session_id == session.id,
                    ProTurnRun.turn_request_id == turn_request_id,
                )
            )
        ).scalar_one_or_none()
        if existing:
            return existing
        run = ProTurnRun(
            session_id=session.id, turn_request_id=turn_request_id,
            stage="director", status="running", request={"action": action},
        )
        db.add(run)
        await db.commit()
        await db.refresh(run)
        return run

    @staticmethod
    async def save_plan(db: AsyncSession, run: Optional[ProTurnRun], plan: ProPlan) -> None:
        if not run:
            return
        run.stage = "resolved"
        run.products = {
            "brief": plan.brief, "npc_actions": plan.npc_actions,
            "resolution": plan.resolution, "fallback_used": plan.fallback_used,
        }
        run.status = "running"
        await db.commit()

    @staticmethod
    async def finish_run(db: AsyncSession, run: Optional[ProTurnRun], scene: dict) -> None:
        if not run:
            return
        run.stage = "done"
        run.status = "done"
        run.scene = scene
        await db.commit()
