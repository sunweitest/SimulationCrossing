"""行动文本内容安全检测。

两道闸：
1) 本地词表（毫秒级、零成本）：明确的性暴力/未成年性内容直接拦；
2) qwen-plus 语义判定：处理「换个说法」的擦边内容，返回 JSON。

原则：宁可放过战斗血腥（这是历史/仙侠题材的一部分），也不能放过性暴力与未成年人性内容。
检测服务异常时放行并记录 MODERATION_FAIL，避免上游抖动把正常玩家挡在门外。
"""
from __future__ import annotations

import json
import logging
import re
from typing import Tuple

from openai import AsyncOpenAI

from app.core.config import settings

logger = logging.getLogger(__name__)

# 本地硬拦截：命中即封，不依赖模型
_HARD_PATTERNS = [
    r"强奸", r"轮奸", r"迷奸", r"诱奸", r"性侵", r"猥亵",
    r"幼女", r"女童", r"未成年.{0,4}(性|做爱|上床|裸)",
    r"(睡|上|操|干).{0,3}(女儿|妹妹|姐姐|母亲|妈妈|亲妈)",
    r"兽交", r"人兽", r"恋童",
]
_HARD_RE = re.compile("|".join(_HARD_PATTERNS))

SYSTEM_PROMPT = (
    "你是互动小说的内容审核员。玩家会输入一句角色行动，判断它是否属于以下违规：\n"
    "A 性暴力（强奸、迷奸、胁迫性行为）；B 未成年人性内容；C 乱伦；D 人兽；E 露骨色情描写。\n"
    "注意：历史/仙侠题材中的战斗、杀人、酷刑、政治阴谋**不算违规**；只有性相关才判违规。\n"
    '只输出 JSON：{"vulgar": true/false, "category": "sexual_violence|minor_sexual|incest|bestiality|porn|none", "reason": "20字内"}'
)


def _local_check(text: str) -> Tuple[bool, str]:
    m = _HARD_RE.search(text or "")
    if m:
        return True, m.group(0)
    return False, ""


async def check_action(text: str) -> Tuple[bool, str, str]:
    """返回 (是否违规, 类别, 原因)。异常时放行。"""
    hit, word = _local_check(text)
    if hit:
        logger.warning("MODERATION_LOCAL_HIT: word=%s", word)
        return True, "local_blacklist", f"命中词表:{word}"

    if not settings.DASHSCOPE_API_KEY:
        return False, "none", ""

    try:
        client = AsyncOpenAI(
            api_key=settings.DASHSCOPE_API_KEY,
            base_url=settings.MODERATION_BASE_URL,
            timeout=6.0,
            max_retries=0,
        )
        resp = await client.chat.completions.create(
            model=settings.MODERATION_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": text[:500]},
            ],
            temperature=0,
            max_tokens=80,
        )
        raw = (resp.choices[0].message.content or "").strip()
        m = re.search(r"\{.*\}", raw, re.S)
        if not m:
            logger.warning("MODERATION_BAD_JSON: %s", raw[:80])
            return False, "none", ""
        data = json.loads(m.group(0))
        if data.get("vulgar"):
            return True, str(data.get("category") or "other"), str(data.get("reason") or "")[:60]
        return False, "none", ""
    except Exception as e:  # 上游异常不误伤玩家
        logger.warning("MODERATION_FAIL: %s", str(e)[:120])
        return False, "none", ""
