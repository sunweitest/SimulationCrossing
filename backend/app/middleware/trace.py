"""HTTP trace 中间件：给每个请求生成 trace_id，回写响应头，写访问日志与指标。"""
from __future__ import annotations

import logging
import time

import redis.asyncio as aioredis

from app.core import observability as obs
from app.core.config import settings

logger = logging.getLogger("http")

_SKIP_PATHS = ("/health", "/metrics")


class TraceMiddleware:
    """纯 ASGI 中间件：比 BaseHTTPMiddleware 少一层任务，流式接口不受影响。"""

    def __init__(self, app):
        self.app = app
        self._redis = None

    async def _metrics(self, status: int, ms: float) -> None:
        try:
            if self._redis is None:
                self._redis = aioredis.Redis(
                    host=settings.REDIS_HOST, port=settings.REDIS_PORT,
                    db=settings.REDIS_DB, decode_responses=True,
                )
            pipe = self._redis.pipeline()
            pipe.incr("obs:req:total")
            pipe.incr(f"obs:req:{status // 100}xx")
            if status >= 500:
                pipe.incr("obs:req:5xx")
            if ms >= 3000:
                pipe.incr("obs:slow")
            pipe.lpush("obs:latency", int(ms))
            pipe.ltrim("obs:latency", 0, 999)
            await pipe.execute()
        except Exception:  # noqa: BLE001 指标失败绝不能影响业务
            pass

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        headers = dict(scope.get("headers") or [])
        incoming = headers.get(b"x-request-id", b"").decode(errors="ignore").strip()
        trace = incoming[:32] if incoming else obs.new_trace_id()
        token = obs.set_trace(trace)
        start = time.perf_counter()
        status_code = {"code": 500}
        path = scope.get("path", "")

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status_code["code"] = message["status"]
                raw = list(message.get("headers") or [])
                raw.append((b"x-trace-id", trace.encode()))
                message = {**message, "headers": raw}
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            ms = (time.perf_counter() - start) * 1000
            if path not in _SKIP_PATHS:
                level = logging.WARNING if status_code["code"] >= 500 else logging.INFO
                logger.log(
                    level,
                    "ACCESS %s %s -> %d %.0fms trace=%s sid=%s",
                    scope.get("method"), path, status_code["code"], ms, trace, obs.session_id(),
                )
                await self._metrics(status_code["code"], ms)
            obs.reset_trace(token)
