from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from datetime import date
from typing import Optional
import redis.asyncio as redis
from redis.exceptions import RedisError
from sqlalchemy import text

from app.core.database import AsyncSessionLocal
from app.core.config import settings
from app.core.security import verify_token
from app.services.quota import (
    user_daily_key,
    user_extra_key,
    user_unlimited_key,
    user_unlimited_used_key,
    guest_daily_key,
    resolve_tier,
    tier_cap,
)




async def _claim_bonus_action(session_id, user_id) -> bool:
    """原子占用本局 1 次积分兑换次数；只有本局、娱乐模式、非战役的存档可占用。"""
    if not session_id:
        return False
    try:
        sid = int(session_id)
        uid = int(user_id)
    except (TypeError, ValueError):
        return False
    try:
        async with AsyncSessionLocal() as db:
            row = (await db.execute(text(
                "UPDATE game_sessions SET bonus_actions = bonus_actions - 1 "
                "WHERE id = :sid AND user_id = :uid AND bonus_actions > 0 "
                "AND mode = 'fun' AND campaign_id IS NULL "
                "RETURNING id"
            ), {"sid": sid, "uid": uid})).first()
            await db.commit()
            return bool(row)
    except Exception as exc:  # 数据库异常按普通限流走，不放行
        print(f"积分兑换次数占用失败，按普通限流处理: {exc}")
        return False


async def _refund_bonus_action(session_id) -> None:
    """行动失败（HTTP >= 400）时把预占的兑换次数退回去。"""
    if not session_id:
        return
    try:
        sid = int(session_id)
    except (TypeError, ValueError):
        return
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(text(
                "UPDATE game_sessions SET bonus_actions = bonus_actions + 1 WHERE id = :sid"
            ), {"sid": sid})
            await db.commit()
    except Exception as exc:
        print(f"积分兑换次数退回失败: {exc}")


class RateLimitMiddleware(BaseHTTPMiddleware):
    """消息次数限制中间件"""

    def __init__(self, app):
        super().__init__(app)
        self.redis_client: Optional[redis.Redis] = None

    async def dispatch(self, request: Request, call_next):
        # 初始化Redis连接
        if self.redis_client is None:
            self.redis_client = redis.Redis(
                host=settings.REDIS_HOST,
                port=settings.REDIS_PORT,
                db=settings.REDIS_DB,
                decode_responses=True
            )

        # 前端界面走的是流式接口，两条路径都要计数，否则限额形同虚设
        is_action = request.url.path in ("/api/game/action", "/api/game/action/stream")
        limit_key = None
        use_daily_count = True
        is_unlimited = False
        use_bonus = False
        bonus_sid = None
        # 前端在行动请求头里带当前存档 id，只有它能决定本局是否有积分兑换次数可用
        bonus_session_arg = request.headers.get("x-game-session-id") if is_action else None

        if is_action:
            # 获取用户标识
            user_id = request.state.user_id if hasattr(request.state, 'user_id') else None
            if not user_id:
                auth_header = request.headers.get("authorization", "")
                scheme, _, token = auth_header.partition(" ")
                if scheme.lower() == "bearer" and token:
                    payload = verify_token(token)
                    user_id = payload.get("sub") if payload else None

            if user_id:
                limit_key = user_daily_key(user_id)
                daily_limit = settings.DAILY_FREE_MESSAGES + settings.DAILY_LOGGED_IN_EXTRA

                try:
                    # 1. 检查包月不限次数（30 天）
                    unlimited_key = user_unlimited_key(user_id)
                    if await self.redis_client.exists(unlimited_key):
                        is_unlimited = True
                        use_daily_count = False
                        # 不限次卡也有单日硬上限：成本按回合走，脚本刷起来是真金白银
                        tier = await resolve_tier(self.redis_client, user_id) or "standard"
                        cap = tier_cap(tier) or settings.DAILY_UNLIMITED_CAP
                        cap_key = user_unlimited_used_key(user_id)
                        used_today = int(await self.redis_client.get(cap_key) or 0)
                        if used_today >= cap:
                            if await _claim_bonus_action(bonus_session_arg, user_id):
                                use_bonus = True
                                bonus_sid = bonus_session_arg
                                is_unlimited = False
                                use_daily_count = False
                                limit_key = None
                            else:
                                names = {"standard": "会员", "plus": "Plus 会员", "pro": "Pro 会员", "max": "Max 会员"}
                                label = names.get(tier, "会员")
                                nxt = {"standard": "Plus 每天 120 次", "plus": "Pro 每天 200 次",
                                       "pro": "Max 每天 420 次", "max": ""}.get(tier, "")
                                upgrade = (
                                    "明天 0 点恢复；想再玩可以加 QQ 单独加额度"
                                    if not nxt else f"{nxt}，升级后可继续；也可以等明天 0 点恢复"
                                )
                                return JSONResponse(
                                    status_code=429,
                                    content={
                                        "detail": {
                                            "message": f"{label}今天已用 {cap} 次（防脚本上限），{upgrade}",
                                            "needs_login": False,
                                            "remaining": 0,
                                            "cap_reached": True,
                                            "tier": tier,
                                            "is_plus": tier == "plus",
                                            "cap": cap,
                                        }
                                    }
                                )

                    # 2. 检查额外配额
                    if not is_unlimited:
                        extra_key = user_extra_key(user_id)
                        extra = await self.redis_client.get(extra_key)
                        if extra and int(extra) > 0:
                            # 有额外配额，消耗额外配额，不计入每日次数
                            use_daily_count = False

                    # 3. 正常每日限制检查
                    if use_daily_count:
                        current_count = await self.redis_client.get(limit_key)
                        if current_count and int(current_count) >= daily_limit:
                            if await _claim_bonus_action(bonus_session_arg, user_id):
                                use_bonus = True
                                bonus_sid = bonus_session_arg
                                use_daily_count = False
                                limit_key = None
                            else:
                                return JSONResponse(
                                    status_code=429,
                                    content={
                                        "detail": {
                                            "message": "今日消息次数已用完",
                                            "needs_login": False,
                                            "daily_limit": daily_limit,
                                            "remaining": 0,
                                        }
                                    }
                                )
                except RedisError as exc:
                    print(f"Redis限流不可用，已放行本次请求: {exc}")
            else:
                # 未登录用户：按 IP + UA 指纹计数（key 规则见 app/services/quota.py）
                limit_key = guest_daily_key(request)
                daily_limit = settings.DAILY_FREE_MESSAGES

                try:
                    current_count = await self.redis_client.get(limit_key)
                    if current_count and int(current_count) >= daily_limit:
                        return JSONResponse(
                            status_code=429,
                            content={
                                "detail": {
                                    "message": "今日免费次数已用完，请登录继续",
                                    "needs_login": True,
                                    "daily_limit": daily_limit,
                                    "remaining": 0,
                                }
                            }
                        )
                except RedisError as exc:
                    print(f"Redis限流不可用，已放行本次请求: {exc}")

        try:
            response = await call_next(request)
        except Exception:
            if use_bonus:
                await _refund_bonus_action(bonus_sid)
            raise

        # 积分兑换次数在放行前已预占：成功即消耗；失败/被拒则退回，不额外扣每日额度
        if is_action and use_bonus:
            if response.status_code >= 400:
                await _refund_bonus_action(bonus_sid)
            return response

        # 请求成功后扣减次数
        if is_action and response.status_code < 400 and limit_key:
            try:
                if is_unlimited:
                    cap_key = user_unlimited_used_key(user_id)
                    await self.redis_client.incr(cap_key)
                    await self.redis_client.expire(cap_key, 86400)
                elif not use_daily_count:
                    # 使用额外配额的用户：扣减额外配额
                    extra_key = user_extra_key(user_id)
                    await self.redis_client.decr(extra_key)
                else:
                    # 正常每日计数
                    await self.redis_client.incr(limit_key)
                    await self.redis_client.expire(limit_key, 86400)
            except RedisError:
                pass

        return response
