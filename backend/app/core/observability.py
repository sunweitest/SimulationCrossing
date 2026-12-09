"""请求级可观测性：trace_id（contextvar）+ 日志注入 + 阶段标记。

一次用户行动 = 一个 trace：HTTP 请求进来时创建，贯穿本次请求里的所有 LLM 调用、
数据库写入与后台任务（后台任务需要手动 bind_trace）。
"""
from __future__ import annotations

import contextlib
import contextvars
import logging
import uuid

_trace_id: contextvars.ContextVar[str] = contextvars.ContextVar("trace_id", default="-")
_session_id: contextvars.ContextVar[str] = contextvars.ContextVar("session_id", default="-")
_turn_id: contextvars.ContextVar[str] = contextvars.ContextVar("turn_request_id", default="-")
_stage: contextvars.ContextVar[str] = contextvars.ContextVar("stage", default="")


def new_trace_id() -> str:
    return uuid.uuid4().hex[:12]


def set_trace(trace_id: str) -> contextvars.Token:
    return _trace_id.set(trace_id)


def reset_trace(token: contextvars.Token) -> None:
    _trace_id.reset(token)


def trace_id() -> str:
    return _trace_id.get()


def bind(session_id=None, turn_request_id=None) -> None:
    """把当前请求关联到某个存档/回合；None 不覆盖。"""
    if session_id is not None:
        _session_id.set(str(session_id))
    if turn_request_id is not None:
        _turn_id.set(str(turn_request_id))


def session_id() -> str:
    return _session_id.get()


def turn_request_id() -> str:
    return _turn_id.get()


@contextlib.contextmanager
def stage(name: str):
    """标记当前 LLM 调用属于哪个阶段：director / npc / resolver / narrative / summarize ..."""
    token = _stage.set(name)
    try:
        yield
    finally:
        _stage.reset(token)


def current_stage() -> str:
    return _stage.get() or "llm"


class TraceLogFilter(logging.Filter):
    """给每条日志补 trace=<id>，日志格式里用 %(trace)s 引用。"""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        record.trace = _trace_id.get()
        record.sid = _session_id.get()
        return True


def install_logging_filter() -> None:
    filt = TraceLogFilter()
    for handler in logging.getLogger().handlers:
        handler.addFilter(filt)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        for handler in logging.getLogger(name).handlers:
            handler.addFilter(filt)
