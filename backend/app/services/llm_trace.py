"""LLM 调用留痕：每次模型调用落一条 llm_calls，按 trace_id 串起来。

写入走独立 DB 会话、fire-and-forget，失败只打日志不影响业务。
prompt 截 8000 字、response 截 4000 字，够复盘又不至于把库撑爆。
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, Optional

from app.core import observability as obs
from app.core.database import AsyncSessionLocal
from app.models.models import LLMCall

logger = logging.getLogger("llm_trace")

MAX_PROMPT = 8000
MAX_RESPONSE = 4000


def _flatten(messages: Any) -> str:
    if not isinstance(messages, list):
        return str(messages)[:MAX_PROMPT]
    parts = []
    for m in messages:
        if isinstance(m, dict):
            parts.append(f"[{m.get('role', '?')}] {m.get('content', '')}")
        else:
            parts.append(str(m))
    return "\n\n".join(parts)[:MAX_PROMPT]


def _response_text(resp: Any) -> str:
    try:
        return (resp.choices[0].message.content or "")[:MAX_RESPONSE]
    except Exception:  # noqa: BLE001
        return ""


def _usage(resp: Any) -> tuple[int, int]:
    try:
        u = resp.usage
        return int(u.prompt_tokens or 0), int(u.completion_tokens or 0)
    except Exception:  # noqa: BLE001
        return 0, 0


async def _write(
    trace: str, stage: str, model: str, prompt: str, response: str,
    prompt_tokens: int, completion_tokens: int, latency_ms: int,
    ok: bool, error: Optional[str], sid: Optional[int], turn: Optional[str],
) -> None:
    try:
        async with AsyncSessionLocal() as db:
            db.add(LLMCall(
                trace_id=trace[:32], stage=stage[:32], model=(model or "")[:64],
                prompt=prompt, response=response,
                prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
                latency_ms=latency_ms, ok=ok, error=(error or "")[:300] or None,
                session_id=sid, turn_request_id=(turn or "")[:64] or None,
            ))
            await db.commit()
    except Exception as e:  # noqa: BLE001
        logger.warning("LLM_TRACE_WRITE_FAIL: %s", e)


def record(
    *, model: str, messages: Any, resp: Any = None, latency_ms: int = 0,
    ok: bool = True, error: Optional[str] = None, stage: Optional[str] = None,
    session_id: Optional[str] = None, turn_request_id: Optional[str] = None,
) -> None:
    """同步调用点（_create）用：有事件循环就排后台任务，没有就丢弃。"""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    _schedule(loop, model=model, messages=messages, resp=resp, latency_ms=latency_ms,
              ok=ok, error=error, stage=stage, session_id=session_id,
              turn_request_id=turn_request_id)


async def record_async(**kwargs) -> None:
    """异步调用点（_acreate）用：直接排后台任务。"""
    loop = asyncio.get_running_loop()
    _schedule(loop, **kwargs)


def _schedule(loop, *, model, messages, resp=None, latency_ms=0, ok=True,
              error=None, stage=None, session_id=None, turn_request_id=None) -> None:
    stage_name = stage or obs.current_stage()
    trace = obs.trace_id()
    sid_raw = session_id if session_id is not None else obs.session_id()
    turn_raw = turn_request_id if turn_request_id is not None else obs.turn_request_id()
    try:
        sid: Optional[int] = int(sid_raw) if sid_raw not in (None, "", "-") else None
    except (TypeError, ValueError):
        sid = None
    prompt_tokens, completion_tokens = _usage(resp) if resp is not None else (0, 0)
    loop.create_task(_write(
        trace or "-", stage_name, model or "",
        _flatten(messages), _response_text(resp) if resp is not None else "",
        prompt_tokens, completion_tokens, int(latency_ms), ok, error, sid, turn_raw,
    ))
