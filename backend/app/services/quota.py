"""次数限制：key 规则与状态计算

限流中间件（app/middleware/rate_limit.py）和「查询剩余次数」接口共用这里的规则，
避免两边 key 格式各写一套导致对不上。
"""
from datetime import date
from typing import Optional

from app.core.config import settings


# ── Redis key ─────────────────────────────────────────────

def user_daily_key(user_id) -> str:
    return f"rate_limit:user:{user_id}:{date.today()}"


def user_extra_key(user_id) -> str:
    return f"rate_limit:user:{user_id}:extra"


def user_unlimited_key(user_id) -> str:
    return f"rate_limit:user:{user_id}:unlimited"


def user_unlimited_used_key(user_id) -> str:
    """不限次卡当天的实际用量（单日硬上限用）"""
    return f"rate_limit:user:{user_id}:unlimited_used:{date.today()}"


def user_tier_key(user_id, tier: str) -> str:
    """会员档位标记：standard（月/年卡）/ plus / pro / max，人工开通写 TTL。"""
    return f"rate_limit:user:{user_id}:{tier}"


def user_plus_key(user_id) -> str:
    """兼容旧 key：Plus 档。"""
    return user_tier_key(user_id, "plus")


# 档位从高到低，取用户拥有的最高一档
TIER_ORDER = ("max", "pro", "plus")


def tier_cap(tier: str) -> int:
    return {
        "max": settings.MAX_DAILY_CAP,
        "pro": settings.PRO_DAILY_CAP,
        "plus": settings.PLUS_DAILY_CAP,
        "standard": settings.DAILY_UNLIMITED_CAP,
    }.get(tier, 0)


async def resolve_tier(redis_client, user_id) -> str:
    """返回 standard / plus / pro / max；没开会员返回空串。"""
    if not await redis_client.exists(user_unlimited_key(user_id)):
        return ""
    for tier in TIER_ORDER:
        if await redis_client.exists(user_tier_key(user_id, tier)):
            return tier
    return "standard"


def client_ip(request) -> str:
    """取真实客户端 IP。

    nginx 在反代时设置了 X-Real-IP / X-Forwarded-For，直连时才有 request.client。
    只按 IP 计数是刻意的：一旦把 User-Agent 混进指纹，换浏览器、隐身窗口、
    甚至 UA 版本变化都会生成新 key，额度就白给了。
    """
    # 顺序很重要：CDN 在前时 nginx 看到的对端是 CDN 节点，真实用户在
    # X-Forwarded-For 的第一段；直连时 XFF 里也只有客户端 IP。
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if forwarded:
        return forwarded
    real_ip = (request.headers.get("x-real-ip") or "").strip()
    if real_ip:
        return real_ip
    return request.client.host if request.client else "unknown"


def guest_daily_key(request) -> str:
    """未登录用户：按真实 IP 每天一个额度，与设备/浏览器/新开的游戏都无关"""
    return f"rate_limit:guest:ip:{client_ip(request)}:{date.today()}"


# ── 状态查询 ──────────────────────────────────────────────

async def is_paid_user(redis_client, user) -> bool:
    """是否付费用户：有不限次卡（月/年卡）或买过次数包。

    专业模式按这个判定放行——只认已到账的权益，不看注册渠道或账号年龄。
    """
    if user is None:
        return False
    if await redis_client.exists(user_unlimited_key(user.id)):
        return True
    extra = int(await redis_client.get(user_extra_key(user.id)) or 0)
    return extra > 0


def pro_trial_key(user_id) -> str:
    return f"rate_limit:user:{user_id}:pro_trial:{date.today()}"


async def consume_pro_trial(redis_client, user) -> bool:
    """已登录账号每天 1 次免费专业局：拿到算 1 次，当天已用过返回 False。

    用 SET NX 保证并发下也只有一局能拿到体验名额；到期时间给到次日凌晨。
    """
    if user is None:
        return False
    key = pro_trial_key(user.id)
    seconds_left = 24 * 3600
    return bool(await redis_client.set(key, "1", nx=True, ex=seconds_left))


async def daily_cap_for_user(redis_client, user) -> int:
    tier = await resolve_tier(redis_client, user.id)
    return tier_cap(tier) or settings.DAILY_UNLIMITED_CAP


async def charge_units(redis_client, user, units: int) -> int:
    """专业模式按 agent 行动次数补扣。

    中间件每回合已经扣过 1 次（叙事），这里补扣多出来的导演/NPC/裁判次数。
    扣减顺序与中间件一致：不限次卡记到当日用量（受单日硬上限约束）、
    次数包先扣 extra、都没有才记到每日额度。
    """
    if user is None or units <= 0:
        return 0
    if await redis_client.exists(user_unlimited_key(user.id)):
        await redis_client.incrby(user_unlimited_used_key(user.id), units)
        return units
    left = units
    extra = int(await redis_client.get(user_extra_key(user.id)) or 0)
    if extra > 0:
        use = min(extra, left)
        await redis_client.decrby(user_extra_key(user.id), use)
        left -= use
    if left > 0:
        await redis_client.incrby(user_daily_key(user.id), left)
    return units


async def get_quota_status(redis_client, request, user=None) -> dict:
    """返回当前身份的次数状态。

    未登录：按 IP 每天 DAILY_FREE_MESSAGES 次（跨会话累计，换浏览器不重置）
    已登录：DAILY_FREE_MESSAGES + DAILY_LOGGED_IN_EXTRA，另有额外配额与包月不限次数
    """
    if user is not None:
        daily_limit = settings.DAILY_FREE_MESSAGES + settings.DAILY_LOGGED_IN_EXTRA
        used = int(await redis_client.get(user_daily_key(user.id)) or 0)
        extra = int(await redis_client.get(user_extra_key(user.id)) or 0)
        unlimited = bool(await redis_client.exists(user_unlimited_key(user.id)))
        tier = await resolve_tier(redis_client, user.id) if unlimited else ""
        plus = tier == "plus"
        unlimited_used = 0
        if unlimited:
            unlimited_used = int(await redis_client.get(user_unlimited_used_key(user.id)) or 0)
        is_guest = False
    else:
        daily_limit = settings.DAILY_FREE_MESSAGES
        used = int(await redis_client.get(guest_daily_key(request)) or 0)
        extra = 0
        unlimited = False
        plus = False
        tier = ""
        is_guest = True

    daily_remaining = max(0, daily_limit - used)
    cap = tier_cap(tier) or settings.DAILY_UNLIMITED_CAP
    unlimited_active = unlimited and unlimited_used < cap

    return {
        "is_guest": is_guest,
        "daily_limit": daily_limit,
        # 登录后的每日额度，前端提示文案用，避免在页面里写死数字
        "login_limit": settings.DAILY_FREE_MESSAGES + settings.DAILY_LOGGED_IN_EXTRA,
        "used_today": used,
        "daily_remaining": daily_remaining,
        "extra_quota": max(0, extra),
        "is_unlimited": unlimited_active,
        # 会员分层：none / standard / plus；前端据此显示 ♾️ 还是 ♾️ Plus
        "plan": (tier or "none") if unlimited else "none",
        "is_plus": plus,
        "unlimited_cap": cap if unlimited else None,
        "unlimited_used": unlimited_used if unlimited else None,
        # 还能用几次：不限次数为 None；否则每日剩余 + 额外配额
        "remaining": (
            None if unlimited_active
            else (0 if unlimited else daily_remaining + max(0, extra))
        ),
    }


async def grant_tier(redis_client, user_id, tier: str, days: int) -> int:
    """给用户开通/升级会员档位，返回实际天数。

    单点写 Redis：清掉 +pro/+max/+plus 其它档位标记（避免两档同时存在导致额度算乱），
    再写目标档位与「不限次」标记的 TTL，最后清掉当天计数，让额度立刻生效。
    后台手动开通与「扫码付款审核通过」都走这里，别再各写一套。
    """
    if tier not in ("standard",) + TIER_ORDER:
        raise ValueError(f"unknown tier: {tier}")
    days = max(1, min(int(days or 30), 400))
    ttl = days * 86400

    for key_tier in TIER_ORDER:
        await redis_client.delete(user_tier_key(user_id, key_tier))
    if tier != "standard":
        await redis_client.set(user_tier_key(user_id, tier), "1", ex=ttl)
    await redis_client.set(user_unlimited_key(user_id), "1", ex=ttl)
    await redis_client.delete(user_daily_key(user_id))
    return days
