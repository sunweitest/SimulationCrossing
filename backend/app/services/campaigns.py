"""战役模式：历史事件场景包（版本化 JSON）的加载、状态与提示词上下文。"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

CONTENT_DIR = Path(__file__).resolve().parents[3] / "content" / "campaigns"
_CACHE: Dict[str, dict] = {}


def _pack_paths() -> List[Path]:
    return sorted(CONTENT_DIR.glob("*.json"))


def load_pack(campaign_id: str, version: Optional[int] = None) -> Optional[dict]:
    """按 id 载入场景包；版本固定到开局那一版，内容更新不影响老存档。"""
    for path in _pack_paths():
        try:
            pack = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            logger.warning("CAMPAIGN_LOAD_FAIL: %s %s", path, exc)
            continue
        if pack.get("id") != campaign_id:
            continue
        if version is not None and int(pack.get("version") or 1) != int(version):
            continue
        key = f"{campaign_id}:{pack.get('version')}"
        if key not in _CACHE:
            _CACHE[key] = pack
        return _CACHE[key]
    return None


def all_packs() -> List[dict]:
    """全部场景包原文（含角色、节拍、史料），接口层再决定裁剪成摘要还是详情。"""
    out = []
    for path in _pack_paths():
        try:
            out.append(json.loads(path.read_text(encoding="utf-8")))
        except Exception as exc:  # noqa: BLE001
            logger.warning("CAMPAIGN_LOAD_FAIL: %s %s", path, exc)
    return out


def list_packs() -> List[dict]:
    return [summary(p) for p in all_packs()]


def cover_image(pack: dict) -> str | None:
    """战役封面作为该战役所有场景的背景底图。"""
    cover = (pack or {}).get("cover")
    return f"/images/campaigns/{cover}.webp" if cover else None


def cover_image(pack: dict) -> str | None:
    """战役封面作为该战役所有场景的背景底图。"""
    cover = (pack or {}).get("cover")
    return f"/images/campaigns/{cover}.webp" if cover else None


def cover_image(pack: dict) -> str | None:
    """战役封面作为该战役所有场景的背景底图。"""
    cover = (pack or {}).get("cover")
    return f"/images/campaigns/{cover}.webp" if cover else None


def summary(pack: dict) -> dict:
    return {
        "id": pack.get("id"),
        "version": pack.get("version", 1),
        "title": pack.get("title"),
        "world": pack.get("world"),
        "timeline": pack.get("timeline"),
        "summary": pack.get("summary"),
        "warning": pack.get("warning"),
        "cover": pack.get("cover"),
        "cover": pack.get("cover"),
        "cover": pack.get("cover"),
        "estimated_turns": pack.get("estimated_turns"),
        "beat_count": len(pack.get("beats") or []),
        "roles": [
            {
                "id": c.get("id"),
                "name": c.get("name"),
                "rank": c.get("rank"),
                "background": c.get("background"),
                "goals": c.get("goals") or [],
            }
            for c in (pack.get("characters") or [])
            if c.get("id") in (pack.get("player_roles") or [])
        ],
    }


def detail(pack: dict) -> dict:
    data = summary(pack)
    data["beats"] = [
        {"id": b.get("id"), "title": b.get("title"), "objective": b.get("objective")}
        for b in (pack.get("beats") or [])
    ]
    data["sources"] = pack.get("source_manifest") or []
    return data


def character(pack: dict, role_id: str) -> Optional[dict]:
    for c in pack.get("characters") or []:
        if c.get("id") == role_id:
            return c
    return None


def initial_state(pack: dict) -> dict:
    beats = pack.get("beats") or []
    first = beats[0]["id"] if beats else ""
    return {
        "beat": first,
        "beat_index": 0,
        "nodes": {},          # key_node -> result: success / partial / fail
        "relations": {},      # character_id -> 关系变化描述
        "history": [],        # 已发生的节拍与结果
        "rewritten": False,   # 是否已改写史载结果
        "facts": [],          # 本局新增事实（给玩家看的一段）
    }


def beat_of(pack: dict, state: dict) -> Optional[dict]:
    beat_id = (state or {}).get("beat")
    for b in pack.get("beats") or []:
        if b.get("id") == beat_id:
            return b
    return None


def facts_for(pack: dict, char: dict, beat: dict) -> List[dict]:
    """按人物已知 + 节拍时间范围过滤史料，避免 NPC 知道未来的事。"""
    allowed_time = {"before", "at"} if beat else {"before"}
    beat_facts = set((beat or {}).get("key_nodes") or [])
    out = []
    for f in pack.get("facts") or []:
        if f.get("time_scope") not in allowed_time:
            continue
        if char.get("id") not in (f.get("known_by") or []):
            continue
        # 推演类事实只有在节点已进入本幕时才给（简单白名单）
        if f.get("kind") == "推演" and f.get("source_ref", "").split(".")[-1] not in beat_facts:
            if f.get("time_scope") == "at":
                continue
        out.append(f)
    return out[:6]


def roster(pack: dict, state: dict, player_role: str) -> List[dict]:
    """本幕可行动的 NPC：优先节拍指定的关键行动者，其余按角色补。

    已离场的角色（state["absent"]，由裁判每回合的 scene_state 写回）不再进候选，
    否则「刘邦已回营」之后导演还会点他出手，剧情前后矛盾。
    """
    beat = beat_of(pack, state) or {}
    absent = set((state or {}).get("absent") or [])
    active_ids = [
        i for i in (beat.get("active_characters") or [])
        if i != player_role and i not in absent
    ]
    chars = {c["id"]: c for c in pack.get("characters") or []}
    picked = [chars[i] for i in active_ids if i in chars]
    if len(picked) < 2:
        for c in pack.get("characters") or []:
            if c["id"] == player_role or c in picked or c["id"] in absent:
                continue
            picked.append(c)
            if len(picked) >= 3:
                break
    return [
        {
            "key": c["id"],
            "name": c["name"],
            "rank": c.get("rank") or "",
            "background": (c.get("background") or "")[:160],
            "goals": c.get("goals") or [],
            "relationships": c.get("relationships") or {},
            "private": ((beat.get("private_info") or {}).get(c["id"]) or []),
            "voice_rules": c.get("voice_rules") or [],
        }
        for c in picked[:5]
    ]


def context(pack: dict, state: dict, player_role: str) -> dict:
    beat = beat_of(pack, state) or {}
    player = character(pack, player_role) or {}
    beats = pack.get("beats") or []
    nxt = beat.get("next_beats") or []
    next_title = "（这是最后一幕）"
    for b in beats:
        if nxt and b.get("id") == nxt[0]:
            next_title = b.get("title") or ""
            break
    return {
        "id": pack.get("id"),
        "version": pack.get("version", 1),
        "title": pack.get("title"),
        "world": pack.get("world"),
        "beat": {
            "id": beat.get("id"),
            "title": beat.get("title"),
            "objective": beat.get("objective"),
            "conflict": beat.get("conflict"),
            "public_info": beat.get("public_info"),
            "nodes": beat.get("key_nodes") or [],
            "next_title": next_title,
            "failure_cost": beat.get("failure_cost"),
            "index": state.get("beat_index", 0),
            "count": len(pack.get("beats") or []),
        },
        "player": {
            "id": player.get("id"),
            "name": player.get("name"),
            "rank": player.get("rank"),
            "goals": player.get("goals") or [],
            "resources": player.get("resources") or [],
        },
        "npcs": roster(pack, state, player_role),
        "anchors": [a.get("text") for a in (pack.get("historical_anchors") or []) if not a.get("can_change")],
        "player_facts": [f.get("text") for f in facts_for(pack, player, beat)],
        "absent": state.get("absent") or [],
        "absent_names": [
            next((c["name"] for c in pack.get("characters") or [] if c["id"] == i), i)
            for i in (state.get("absent") or [])
        ],
        "state": {
            "nodes": state.get("nodes") or {},
            "relations": state.get("relations") or {},
            "absent": state.get("absent") or [],
            "rewritten": bool(state.get("rewritten")),
        },
    }


def apply_resolution(pack: dict, state: dict, resolution: dict) -> dict:
    """把裁判结果写回战役状态；只接受场景包里出现过的 id，未知一律丢弃。"""
    state = json.loads(json.dumps(state or initial_state(pack)))
    beat = beat_of(pack, state) or {}
    nodes = beat.get("key_nodes") or []

    for item in (resolution.get("node_results") or [])[:3]:
        node = str(item.get("node") or "")
        result = str(item.get("result") or "")
        if node in nodes and result in ("success", "partial", "fail"):
            state.setdefault("nodes", {})[node] = result

    # 在场/离场账本：裁判每回合给 present/absent（角色名或 id 都接受）
    scene_state = resolution.get("scene_state") or {}
    if isinstance(scene_state, dict):
        by_name = {c["name"]: c["id"] for c in pack.get("characters") or []}
        by_id = {c["id"]: c["id"] for c in pack.get("characters") or []}
        resolve_id = lambda v: by_id.get(str(v)) or by_name.get(str(v))  # noqa: E731
        absent = set(state.get("absent") or [])
        for v in scene_state.get("absent") or []:
            cid = resolve_id(v)
            if cid:
                absent.add(cid)
        for v in scene_state.get("present") or []:
            cid = resolve_id(v)
            if cid:
                absent.discard(cid)
        state["absent"] = sorted(absent)

    for item in (resolution.get("relation_changes") or [])[:3]:
        cid = str(item.get("character_id") or "")
        note = str(item.get("note") or "")[:40]
        if character(pack, cid) and note:
            state.setdefault("relations", {})[cid] = note

    if resolution.get("rewrite_history"):
        state["rewritten"] = True

    state["beat_turns"] = int(state.get("beat_turns") or 0) + 1
    if not resolution.get("beat_done") and beat:
        # 兜底一：本幕任一路径成功 → 目标达成
        hit = any(v == "success" for v in (state.get("nodes") or {}).values())
        # 兜底二：同一幕拖过 3 回合，强制推进，避免玩家卡住
        if hit or state["beat_turns"] >= 3:
            resolution = {**resolution, "beat_done": True, "outcome": resolution.get("outcome") or "partial"}

    if resolution.get("beat_done") and beat:
        state.setdefault("history", []).append(
            {"beat": beat.get("id"), "title": beat.get("title"), "outcome": resolution.get("outcome")}
        )
        nxt = (beat.get("next_beats") or [None])[0]
        if nxt:
            beats = [b.get("id") for b in pack.get("beats") or []]
            if nxt in beats:
                state["beat"] = nxt
                state["beat_index"] = beats.index(nxt)
                state["beat_turns"] = 0
        else:
            state["finished"] = True
    return state
