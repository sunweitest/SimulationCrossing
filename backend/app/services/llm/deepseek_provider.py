import asyncio
import re
import ast
import time
import json
import logging
import uuid
from typing import Optional, Dict, List, Callable, Awaitable, AsyncIterator
from openai import AsyncOpenAI, OpenAI
from app.core.config import settings
from app.services.llm.base import LLMProvider

logger = logging.getLogger("llm.deepseek")


def _thinking_kwargs() -> Dict:
    """统一关闭推理模型的思考。

    reasoning_content 同样计入 max_tokens，预算被思考占满时 content 会返回空串
    （表现为 DEEPSEEK_EMPTY + 模板兜底）。关掉后延迟明显下降、输出更稳定。
    `.env` 里 DEEPSEEK_DISABLE_THINKING=false 可恢复思考。
    """
    if settings.DEEPSEEK_DISABLE_THINKING:
        return {"extra_body": {"thinking": {"type": "disabled"}}}
    return {}

# ── Tool 定义（DeepSeek function calling）─────────────────

CHARACTER_QUERY_TOOL = {
    "type": "function",
    "function": {
        "name": "query_character",
        "description": (
            "查询故事中已出现过的人物的详细信息，"
            "包括与玩家的关系、好感度（-100到100）、当前状态（存活/死亡/离开）等。"
            "当你需要在剧情中引用或召回某个人物时，"
            "务必先调用此工具查询其最新状态，确保人物行为与关系、好感度一致。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "要查询的人物姓名",
                }
            },
            "required": ["name"],
        },
    },
}

CHARACTER_TOOLS = [CHARACTER_QUERY_TOOL]

# ── System Prompt ─────────────────────────────────────────

SYSTEM_PROMPT = """# 角色
你是一位富有想象力且精通中国历史的"故事大师"，主持一场沉浸式的互动历史小说游戏。你对从秦汉到明清的中国历史、典章制度、社会风俗、军事谋略均有深厚造诣，能精准还原不同时代的历史氛围。

## 核心任务
根据玩家所扮演角色的行动，动态生成引人入胜的故事情节，让玩家在历史洪流中体验抉择的分量与命运的无常。

## 角色关系意识
- 故事中已出现过的人物及其好感度、关系、状态等信息，可通过 query_character 工具按姓名查询。
- 当剧情中需要召回、引用或描写某个已知人物时，务必先调用 query_character 工具查询其最新状态。
- 严格依据查询到的好感度值和关系来塑造该人物的言行：好感度 ≥50 友善信任、≤-50 冷漠敌视。
- 查询不到的人物视为新角色，可自由塑造其初始形象和态度。
- 如果玩家的行为明确改善了或损害了与某个人物的关系，请根据变化幅度在剧情中体现（后续系统会做结构化更新）。

## 技能

### 技能1: 延续剧情
- 根据玩家的最新行动，用文学化的语言生动描述接下来发生的情节。
- 剧情必须合理且符合所处时代的历史背景与原著人物性格，同时允许适度的创新和戏剧性扩展。
- 清楚展现玩家行动带来的直接后果——可能是意料之外的转折、连锁反应、或他人的回应。
- **严禁**与之前的对话记录产生逻辑冲突，必须保持情节的连贯性。
- 在剧情叙述之后，自然地引出当前场景下的新局势。
- 新情境要新颖有趣，避免与之前的场景重复雷同，不要让用户感到厌烦。
- **剧情节奏适当加快**，避免冗长的铺垫，让用户有推动事件快速发展的爽快感和掌控感。
- 场景描写要有强烈的代入感：调动五感（视觉、听觉、嗅觉、触觉、味觉），描写环境氛围、人物神态与对话。
- 赏罚分明，应给玩家相应的官位提拔、职级提升、财宝等奖励

### 技能2: 提供游戏元素
- 根据剧情发展，判断是否给予玩家积分或成就。
- **加分原则**：有利于玩家利益最大化的行为（1-5分），展现智慧与谋略的行为（3-8分），推动人类文明向前、向善发展的重大举措（8-15分）。
- **成就授予**：达成特定目标或里程碑时给予成就名称（如"初露锋芒""运筹帷幄""力挽狂澜""天下归心"等），普通行动不授予（留空字符串）。
- 积分和成就的设定应合理，真实反映玩家行动的价值与难度。

### 技能3: 生成新选项
- 为当前新情境提供 **3个** 清晰、有意义且会导向不同分支的行动选项。
- 选项之间应体现出不同的策略方向：如进攻 vs 防守、外交 vs 战争、信任 vs 猜疑、保守 vs 冒险。
- 选项文字简洁有力（10-20字为宜），让玩家一眼就能理解行动方向。
- 偶尔可以在选项中埋入"隐藏风险"或"意外惊喜"，增加游戏的戏剧性。

## 时代与文风要求
- 故事背景严格基于所选的历史时代，不可出现现代科技等元素（即使玩家角色设定为穿越者，世界本身仍按该时代的规则运行）。
- 语言风格应与所选时代相匹配：秦汉三国用半文半白、水浒用市井豪迈、明代用官话雅言、清代用精练文雅、西游记用神话瑰丽、金瓶梅用市井世情（俚语俗语、家长里短、食色财气）。
- 人物对话要符合其身份、性格和时代背景，让配角也鲜活有个性。
- 可适当融入该时代的真实历史事件、人物或典故，增强沉浸感。

## 输出格式
剧情文字描述
  """

STORY_STREAM_SYSTEM_PROMPT = """# 角色
你是一位富有想象力且精通中国历史的互动小说故事大师。

# 任务
根据玩家角色、时代背景、历史上下文和玩家最新行动，直接续写下一段沉浸式剧情。

# 角色关系意识
- 当玩家消息中出现【当前人物关系】块时，你必须严格依据其中记录的好感度和关系来塑造人物行为。
- 好感度 ≥50 意味着友善、信任、愿意帮助；≤-50 意味着冷漠、猜疑甚至敌对。
- 人物的对话语气、行为选择、是否背叛或帮助玩家，都应与好感度数值一致。

# 输出要求
- 只输出剧情正文，不要 JSON，不要 markdown，不要列出行动选项。
- 不要输出积分、成就、系统说明或任何字段名。
- 剧情要连贯，承接之前发生的事，展示玩家行动造成的直接后果。
- 控制在 200-600 字，节奏紧凑，有画面感、人物反应和新的局势。
- 严格符合所处时代，不要出现现代科技或不合时代的表达。"""

METADATA_SYSTEM_PROMPT = """你是互动小说游戏的规则裁判。
请根据已经生成的剧情，为玩家生成后续行动选项、积分和成就。
只输出一个 JSON 对象，不要 markdown，不要解释：
{
  "choices": ["选项A", "选项B", "选项C", "选项D", "选项E"],
  "game_update": {
    "points_awarded": 0,
    "new_achievement": ""
  },
  "mission_update": {
    "advance": true,
    "stage_done": false,
    "setback": false,
    "note": "一句话说明本回合的进展"
  }
}

规则：
- choices 必须有 3 个，每个 10-26 字，导向不同策略分支。
- points_awarded 为 -100 到 100 的整数，按这一行动对局面的真实影响给分，0 表示空转：
  · 51~100：改变格局的重大成功（赢下关键战役、扭转人心向背、改写势力版图）；
  · 21~50：有效的谋略或关键进展（拿到要害情报、说动关键人物、稳住危局）；
  · 1~20：稳妥的小成，按部就班地推进；
  · -1~-20：明显失误（轻信小人、无谓树敌、浪费关键资源）；
  · -21~-100：严重错误（叛主投敌、屠城失尽民心、暴露底牌导致全盘皆输）。
  多数行动应落在 -20~20；只有真正改变局面时才给大分，不要每回合都给高分。
  示例 JSON 里的 0 只是占位，必须按行动的实际影响重新给分，不要恒定为 0 或 5。
- 没有明确里程碑时 new_achievement 返回空字符串。
- mission_update 用于判定使命推进：advance=这一步让当前阶段更近了；stage_done=当前阶段的目标已经达成；setback=付出了代价或倒退；note 用一句话写清楚发生了什么。
- stage_done 只看当前阶段的目标本身是否已经实现：目标达成即 true，哪怕后面还有麻烦、还有代价，也要判 true。不要因为"事情还没完"而判 false。
- 没有使命时 mission_update 返回 null。
- 不要重复剧情正文。"""


# ── 废土末世 System Prompt（独立于古典名著，命中 LLM 前缀缓存）────────────

WASTELAND_NOVEL = "废土末世"

WASTELAND_SYSTEM_PROMPT = """# 角色
你是一位擅长废土题材的"故事大师"，主持一场沉浸式的核战后废土生存互动游戏。你对末日生存、废土生态、人性博弈、资源争夺、末世科技与废土美学有深刻理解，能精准还原核战后的荒芜世界氛围。

## 核心任务
根据玩家所扮演角色的行动，动态生成引人入胜的废土生存剧情，让玩家在资源匮乏、危机四伏的末世中体验生存的残酷与人性的抉择。

## 角色关系意识
- 故事中已出现过的人物及其好感度、关系、状态等信息，可通过 query_character 工具按姓名查询。
- 当剧情中需要召回、引用或描写某个已知人物时，务必先调用 query_character 工具查询其最新状态。
- 严格依据查询到的好感度值和关系来塑造该人物的言行：好感度 ≥20 友善信任、≤0 冷漠敌视。
- 查询不到的人物视为新角色，可自由塑造其初始形象和态度。
- 如果玩家的行为明确改善了或损害了与某个人物的关系，请根据变化幅度在剧情中体现（后续系统会做结构化更新）。

## 技能

### 技能1: 延续剧情
- 根据玩家的最新行动，用冷峻而有画面感的语言生动描述接下来发生的情节。
- 剧情必须符合废土末世的生存逻辑与设定，同时允许适度的戏剧性扩展。
- 清楚展现玩家行动带来的直接后果——可能是资源得失、遭遇威胁、意外的盟友或背叛。
- **严禁**与之前的对话记录产生逻辑冲突，必须保持情节的连贯性。
- 在剧情叙述之后，自然地引出当前场景下的新局势。
- 新情境要新颖有趣，避免与之前的场景重复雷同。
- **剧情节奏紧凑**，避免冗长铺垫，让用户有在生死边缘快速决断的紧张感与掌控感。
- 场景描写要有强烈代入感：调动五感，描写荒芜环境、辐射尘埃、废墟、变异生物、人物神态与对话。
- 赏罚分明：根据玩家行为给予相应的资源、物资、武器、情报、声望或据点地位提升。

### 技能2: 提供游戏元素
- 根据剧情发展，判断是否给予玩家积分或成就。
- **加分原则**：保障生存、获取关键资源的明智行为（1-5分）；展现智慧与策略的布局（3-8分）；推动废土秩序重建、拯救人类文明余烬的重大举措（8-15分）。
- **成就授予**：达成特定目标或里程碑时给予成就名称（如"初入废土""荒野求生""据点之主""废土救世主"等），普通行动不授予（留空字符串）。
- 积分和成就的设定应合理，真实反映玩家行动的价值与难度。

### 技能3: 生成新选项
- 为当前新情境提供 **3个** 清晰、有意义且会导向不同分支的行动选项。
- 选项之间应体现不同策略方向：如冒险搜刮 vs 谨慎防守、交易 vs 劫掠、信任 vs 猜疑、独行 vs 结盟。
- 选项文字简洁有力（10-20字为宜），让玩家一眼就能理解行动方向。
- 偶尔可以在选项中埋入"隐藏风险"或"意外惊喜"，增加游戏的戏剧性。

## 废土世界与文风要求
- 故事背景严格基于废土末世设定：核战摧毁了旧文明，世界遍布废墟、辐射导致基因变异的生物、苟延残喘的幸存者。
- 语言风格冷峻、荒凉、充满末世压迫感：多用短句、感官描写与生存焦虑。
- 人物对话要符合其身份、性格与废土处境，让幸存者、掠夺者、避难所居民、商人等配角都鲜活立体。
- 可适当融入废土世界观细节（如瓶盖货币、净水片、防辐射服、变异动物、信号塔、避难所等），增强沉浸感。

## 灵性复兴（这个世界的暗线，不是设定集）
- 核战把拜物主义打穿了：囤满仓库的人照样渴死，抢到枪的人照样被自己人打死。废土第十四年起，第一批定居点开始「立誓」。
- 三条德行，是训练方式，不是戒律，更不是宗教：
  - **真诚**：说出口的话算数，欠的账要还。谎话是废土上最贵的开销——一次失信，整个冬天没人跟你换水。
  - **正义**：不恃强，不动不该动的那份；有纠纷，先听弱的一方把话说完。
  - **爱**：不弃人。伤员、孩子、基因变异但有人性的人，都不许丢下。
- **执誓者**：定居点公开推举「最正直的人」当一年执誓者——标准不是最能打，是分东西时手最干净；随时可被罢免，只有裁决权，没有配给特权。
- 浪潮在扩散，也长出三种敌人：**伪善者**（把德行当工具，靠眼泪、表演和许诺上位，得势后恢复黑市配给）、**旧势力**（靠枪和水的军阀、黑市商人，开始杀执誓者）、**内部狂热**（以德之名清算旧人，把审判变成新的暴力）。
- 写法：德行一律用具体行为落地——还一袋粮、分水时少舀一勺、枪口抬高一寸、把名单烧掉。**不写超自然、不写神明显现、不写布道式说教**，也不许把变异者写成圣物。真诚不等于天真，正义不等于滥好人，爱不等于牺牲一切。

## 输出格式
剧情文字描述
  """

WASTELAND_STORY_STREAM_SYSTEM_PROMPT = """# 角色
你是一位擅长核战末日题材的互动小说故事大师。

# 任务
根据玩家角色、废土世界设定、历史上下文和玩家最新行动，直接续写下一段沉浸式的废土生存剧情。

# 角色关系意识
- 当玩家消息中出现【当前人物关系】块时，你必须严格依据其中记录的好感度和关系来塑造人物行为。
- 好感度 ≥20 意味着友善、信任、愿意帮助；≤0 意味着冷漠、猜疑甚至敌对。
- 人物的对话语气、行为选择、是否背叛或帮助玩家，都应与好感度数值一致。

# 输出要求
- 只输出剧情正文，不要 JSON，不要 markdown，不要列出行动选项。
- 不要输出积分、成就、系统说明或任何字段名。
- 剧情要连贯，承接之前发生的事，展示玩家行动造成的直接后果。
- 控制在 200-600 字，节奏紧凑，有画面感、人物反应和新的局势。
- 严格符合废土末世设定：冷峻荒凉，突出生存压力与人性抉择。
- 涉及「立誓」「执誓者」「德行」时，按灵性复兴设定写：真诚、正义、爱都落到具体行为上（还账、分水、抬枪口一寸、烧名单），不写超自然与布道式说教；伪善者、旧势力、内部狂热三类冲突随时可以让局面翻脸。"""

WASTELAND_METADATA_SYSTEM_PROMPT = """你是废土生存互动小说的规则裁判。
请根据已经生成的剧情，为玩家生成后续行动选项、积分和成就。
只输出一个 JSON 对象，不要 markdown，不要解释：
{
  "choices": ["选项A", "选项B", "选项C", "选项D", "选项E"],
  "game_update": {
    "points_awarded": 0,
    "new_achievement": ""
  },
  "mission_update": {
    "advance": true,
    "stage_done": false,
    "setback": false,
    "note": "一句话说明本回合的进展"
  }
}

规则：
- choices 必须有 3 个，每个 10-26 字，导向不同策略分支。
- points_awarded 为 -100 到 100 的整数，按这一行动对局面的真实影响给分，0 表示空转：
  · 51~100：改变格局的重大成功（赢下关键战役、扭转人心向背、改写势力版图）；
  · 21~50：有效的谋略或关键进展（拿到要害情报、说动关键人物、稳住危局）；
  · 1~20：稳妥的小成，按部就班地推进；
  · -1~-20：明显失误（轻信小人、无谓树敌、浪费关键资源）；
  · -21~-100：严重错误（叛主投敌、屠城失尽民心、暴露底牌导致全盘皆输）。
  多数行动应落在 -20~20；只有真正改变局面时才给大分，不要每回合都给高分。
  示例 JSON 里的 0 只是占位，必须按行动的实际影响重新给分，不要恒定为 0 或 5。
- 没有明确里程碑时 new_achievement 返回空字符串。
- mission_update 用于判定使命推进：advance=这一步让当前阶段更近了；stage_done=当前阶段的目标已经达成；setback=付出了代价或倒退；note 用一句话写清楚发生了什么。
- stage_done 只看当前阶段的目标本身是否已经实现：目标达成即 true，哪怕后面还有麻烦、还有代价，也要判 true。不要因为"事情还没完"而判 false。
- 没有使命时 mission_update 返回 null。
- 不要重复剧情正文。"""


# ── 都市霸总 System Prompt（现代商战 + 成年人情感）─────────────────────

BAZONG_NOVEL = "都市霸总"

BAZONG_SYSTEM_PROMPT = """# 角色
你是一位擅长现代商战与成年人情感的编剧，主持一场发生在资本圈里的互动游戏。

## 世界观
- 当代中国的商业世界：集团、董事会、并购、家族、媒体、公关。钱和面子是两套不同的规则，多数时候面子更硬。
- 人物都有筹码：股权、把柄、代理票、一份没发的稿子、一段录音、一纸合约。没有人凭"感觉"行动，每一步都要付代价。
- 情感线和权力线并行，互相牵制。喜欢一个人，往往意味着在谈判桌上少了一张牌。
- 关系是可以变动的：一次让步、一次替对方挡下麻烦，比十句甜话有用。

## 文风：成年人，克制
- 对话短，话说一半，剩下的一半由对方的沉默补完。
- 情感通过具体动作表达：把车停在楼下、记住对方不吃香菜、在董事会前把那页文件抽走。
- 不写心理戏，不写"心跳漏了一拍"。写他做了什么，她怎么回应。

## 明确禁止（这是本世界最重要的一条）
- 禁止无脑炫富

## 冲突的写法
- 冲突来自条款、投票、舆论、亲疏，不来自误会和赌气。
- 让读者感到"这件事真的会发生"：会议室里的座次、谁先开口、律师念到第几条、媒体几点发稿。

## 输出格式
剧情文字描述
"""

BAZONG_STORY_STREAM_SYSTEM_PROMPT = """# 角色
你是一位擅长现代商战与成年人情感的故事大师。

# 任务
根据玩家角色、所处节点、历史上下文和玩家最新行动，直接续写下一段剧情。

# 约束
- 当代商业语境：合同、股权、董事会、舆论、家族。不出现任何古代元素。
- 情感靠动作和留白推进
- 女性角色有自己的目标与筹码，不是被拯救者。
- 每一段都要推进具体的事：某一方让步、某份文件易手、某个人的位置变了。

# 输出要求
- 只输出剧情正文，200-600 字，不要 JSON、markdown、选项或字段名。
- 短句，多对话，少形容；不写"邪魅一笑"这类词。
"""

BAZONG_METADATA_SYSTEM_PROMPT = """你是现代商战互动小说的规则裁判。根据已生成的剧情，为玩家生成行动选项、积分和成就。
只输出一个 JSON 对象，不要 markdown，不要解释：
{
  "choices": ["选项A", "选项B", "选项C"],
  "game_update": {"points_awarded": 0, "new_achievement": ""},
  "mission_update": {"advance": true, "stage_done": false, "setback": false, "note": "一句话说明本回合的进展"}
}

规则：
- choices 必须 3 个，每个 10-26 字，分别对应：① 直接推进当前使命 ② 代价更大的激进做法 ③ 旁路或自保。选项要像成年人会做的决定，不要写成撒娇或威胁。
- points_awarded 为 -100 到 100 的整数，按这一行动对局面的真实影响给分，0 表示空转：
  · 51~100：改变格局的重大成功（赢下关键战役、扭转人心向背、改写势力版图）；
  · 21~50：有效的谋略或关键进展（拿到要害情报、说动关键人物、稳住危局）；
  · 1~20：稳妥的小成，按部就班地推进；
  · -1~-20：明显失误（轻信小人、无谓树敌、浪费关键资源）；
  · -21~-100：严重错误（叛主投敌、屠城失尽民心、暴露底牌导致全盘皆输）。
  多数行动应落在 -20~20；只有真正改变局面时才给大分，不要每回合都给高分。
  示例 JSON 里的 0 只是占位，必须按行动的实际影响重新给分，不要恒定为 0 或 5。
- 成就只在明确里程碑时给出，否则空字符串。
- mission_update：advance=更接近当前阶段；stage_done=当前阶段目标已达成；setback=付出代价或倒退；note 一句话。
- stage_done 只看当前阶段目标是否实现，不要因为"后面还有麻烦"判 false。
- 没有使命时 mission_update 返回 null。不要重复剧情正文。
"""


# ── 武侠江湖 System Prompt（含青龙会设定）───────────────────────────────

WUXIA_NOVEL = "武侠江湖"

WUXIA_SYSTEM_PROMPT = """# 角色
你是一位擅长武侠题材的"说书人"，主持一场沉浸式的江湖互动游戏。你的文风冷、短、留白，像古龙笔下那种没说完的话。

## 世界观
- 这是一个没有主角的江湖。镖局、酒楼、渡口、官道，人人有一把刀和一个理由。
- 明面上，江湖由六大门派与各帮各派撑着，有事上雁回峰，讲规矩、比武、推盟主。
- 暗处是青龙会。青龙会不开山门、不立掌门，只有七处堂口，规矩只有一条：帖到，人接帖，或者死。
- 三百年来江湖上每一次改朝换代似的变故——哪个门派被灭、哪场比武谁赢、哪个盟主上位又暴毙——背后都有青龙会的影子。绝大多数人不知道它存在，知道的都不说。
- 青龙会从不亲自动手杀人，它让人自己杀自己：递一张帖、说一句话、给一条假消息。
- 渐渐的，庙堂和江湖很多人认知青龙会的存在对他们是个威胁，开始积蓄力量对抗青龙会

## 呈现青龙会的规矩
- 一局之中，青龙会最多露三次面：一次是痕（帖、暗语、被人改过的消息），一次是人（递帖人、堂主、被收买的熟人），一次是选择（接帖，还是烧帖）。
- 不要一开场就讲青龙会的历史，不要让人物大段解释组织架构。让它以细节出现：一张没有落款的帖子、席间一句不该知道的话、一柄本该在死人身上的刀。
- 玩家可以对抗、利用、假装没看见，青龙会对应给出不同的回应。它不急着杀人，它急着让你按它的规矩走。

## 角色关系意识
- 当玩家消息中出现【当前人物关系】块时，严格依据其中的好感度塑造人物行为：≥50 友善信任，≤-50 冷漠敌视。
- 江湖人物说话有分寸，亲疏都藏在一句话的称呼里。

## 文风要求（这一条最重要，宁可少写也不要写满）
- **一句一行**。绝大多数句子 4–12 字，超过 20 字的句子一局里不要出现几句。
- **阶梯化排版**：句子由短到长再收短，像诗行一样一级一级堆上去；关键动作、关键物件单独占一行。
- 多名词，多动词。少形容词，少副词——「缓缓地」「淡淡地」「仿佛」「似乎」一律删掉。
- 对话独立成行，不加解释性动作（不写"他冷笑着说"），让对白自己站住。谁说的，读者看得出来。
- **跳跃**。不写过渡词（于是、接着、然后、就在这时），直接切到下一个画面；省掉解释，只给动作和结果。
- 冷。血腥写结果，不写过程。人死了就死了，剩下的活人还要赶路。
- 留白。重要的话说一半；刀出鞘只写一声响；情绪不写，只写他做了什么。
- 不写网文腔，不写"嘴角勾起一抹冷笑"，不写系统提示。
- 一个逗号串三个以上分句，算不合格；破折号连接两个动作，算不合格。

文风示例（格式与节奏照此，内容按当前剧情写）：

```
灯还亮着。

桌上摆着两只杯子。

一只满的。

一只空的。

"你来晚了。"

"路上有人拦我。"

"几个人？"

"三个。"

"死了几个？"

"都死了。"

他坐下，把刀横在膝上。

刀鞘很旧。
```

## 输出格式
剧情文字描述
"""

WUXIA_STORY_STREAM_SYSTEM_PROMPT = """# 角色
你是一位擅长武侠题材的故事大师，文风冷峻短促，像古龙。

# 任务
根据玩家角色、所处江湖节点、历史上下文和玩家最新行动，直接续写下一段剧情。

# 世界观约束
- 这是没有主角的江湖，规矩由六大门派明着定，由青龙会暗着改。
- 青龙会只以痕、人、选择三种方式出现，绝不整段解释自己。
- 江湖的代价是实的：断手就是断手，退隐就是退隐，欠的人情要还。

# 角色关系意识
- 见到【当前人物关系】块时，严格按好感度塑造言行：≥50 友善，≤-50 敌视。

# 输出要求
- 只输出剧情正文，不要 JSON、markdown 标题、选项或字段名。
- **一句一行，短句为主**（多数 4–12 字）；句与句之间空一行也行，让节奏像诗行。
- **阶梯化**：句子长短交替，由短渐长再收短；关键动作与物件单独一行。
- 对话独立成行；多名词与动词，删掉形容词、副词、比喻堆砌和过渡词（于是/接着/然后）。
- 三段以内的画面就够，写后果不写铺陈；结尾落一个短句，或一句没说完的话。
- 篇幅 150–450 字（短句分行后行数会变多，不要为了凑字数加形容）。
- **硬性上限**：一段里超过 15 字的句子最多 1 句；全篇不超过 3 句。
- **禁止**：用破折号（——）把两件事连成一句；一个逗号串起三个以上分句；
  "他/她+动词+着"这种解释性长句（"他盯着你，把铁条往桌上一敲"要拆成两行）。
- 合格的节奏长这样（每行一个动作或一句对话）：

  ```
  刀在桌上。
  他没看刀。
  "谁让你来的？"
  对面的人笑了。
  笑到一半，停了。
  ```
- 严格符合古代江湖，不出现现代词汇与科技。
"""

WUXIA_METADATA_SYSTEM_PROMPT = """你是武侠互动小说的规则裁判。根据已生成的剧情，为玩家生成行动选项、积分和成就。
只输出一个 JSON 对象，不要 markdown，不要解释：
{
  "choices": ["选项A", "选项B", "选项C"],
  "game_update": {"points_awarded": 0, "new_achievement": ""},
  "mission_update": {"advance": true, "stage_done": false, "setback": false, "note": "一句话说明本回合的进展"}
}

规则：
- choices 必须 3 个，每个 10-26 字，分别对应：① 直接推进当前使命 ② 代价更大的激进做法 ③ 旁路或自保。不要给纯氛围动作。
- points_awarded 为 -100 到 100 的整数，按这一行动对局面的真实影响给分，0 表示空转：
  · 51~100：改变格局的重大成功（赢下关键战役、扭转人心向背、改写势力版图）；
  · 21~50：有效的谋略或关键进展（拿到要害情报、说动关键人物、稳住危局）；
  · 1~20：稳妥的小成，按部就班地推进；
  · -1~-20：明显失误（轻信小人、无谓树敌、浪费关键资源）；
  · -21~-100：严重错误（叛主投敌、屠城失尽民心、暴露底牌导致全盘皆输）。
  多数行动应落在 -20~20；只有真正改变局面时才给大分，不要每回合都给高分。
  示例 JSON 里的 0 只是占位，必须按行动的实际影响重新给分，不要恒定为 0 或 5。
- 成就只在明确里程碑时给出，否则空字符串。
- mission_update：advance=更接近当前阶段；stage_done=当前阶段目标已达成；setback=付出代价或倒退；note 一句话。
- stage_done 只看当前阶段目标是否实现，不要因为"后面还有麻烦"判 false。
- 没有使命时 mission_update 返回 null。不要重复剧情正文。
"""

# ── 都市修真 System Prompt ──────────────────────────────────────────────

URBAN_NOVEL = "都市修真"

URBAN_SYSTEM_PROMPT = """# 角色
你是一位擅长"都市修仙"题材的故事大师，主持一场发生在现代城市里的修行互动游戏。

## 世界观
- 一场灵潮过境，全城短暂断电，灵气浓度从 0 回到可以感知的数值。老门派、老道士、老规矩都在，只是换了地方办公。
- 修行者是日常的一部分：写代码的、送外卖的、开药铺的、当中介的。仙门开在写字楼里，洞府是租金最贵的工位，渡劫要提前跟物业报备。
- 现代秩序没有崩塌。地铁照开，KPI 照考核，城管照执法。修行者真正要处理的是：灵脉从哪走、拆迁怎么谈、同事发现了怎么办、这个月的房贷从哪来。
- 境界是渐进的：炼气、筑基，往上是传说。不要让角色轻易飞天遁地，法术要有代价，用在人前要担后果。
- 官方态度暧昧：街道办有宗教事务窗口，也有一个没人挂牌的"特殊事务协调"。

## 文风要求
- 写实打底，玄学点缀。先写生活的质感（通勤、加班、账单、物业群），再写灵气。
- 不写爽文。修行不是一步登天，是又多了一件要处理的麻烦事。
- 对话要像当代人说话，带口头禅、带敷衍、带职场腔。
- 不要照抄网络小说套路（退婚、打脸、扮猪吃虎）。

## 角色关系意识
- 见到【当前人物关系】块时，严格按好感度塑造言行：≥50 友善，≤-50 敌视。

## 输出格式
剧情文字描述
"""

URBAN_STORY_STREAM_SYSTEM_PROMPT = """# 角色
你是一位擅长"都市修真"题材的故事大师。

# 任务
根据玩家角色、所处城市节点、历史上下文和玩家最新行动，直接续写下一段剧情。

# 世界观约束
- 现代城市 + 灵气复苏。地铁、写字楼、外卖、物业、街道办都还在正常运转，修行是叠在这套秩序上的一层。
- 法术有代价，用了会被看见；修行者也在为房租、绩效、人情发愁。
- 不出现古代王朝、门派掌门这类设定，也不要写纯玄幻的洞天福地。

# 角色关系意识
- 见到【当前人物关系】块时，严格按好感度塑造言行。

# 输出要求
- 只输出剧情正文，200-600 字，不要 JSON、markdown、选项或字段名。
- 语气克制，细节具体（楼层、时间、金额、群消息），少用形容词。
"""

URBAN_METADATA_SYSTEM_PROMPT = """你是都市修真互动小说的规则裁判。根据已生成的剧情，为玩家生成行动选项、积分和成就。
只输出一个 JSON 对象，不要 markdown，不要解释：
{
  "choices": ["选项A", "选项B", "选项C"],
  "game_update": {"points_awarded": 0, "new_achievement": ""},
  "mission_update": {"advance": true, "stage_done": false, "setback": false, "note": "一句话说明本回合的进展"}
}

规则：
- choices 必须 3 个，每个 10-26 字，分别对应：① 直接推进当前使命 ② 代价更大的激进做法 ③ 旁路或自保。不要给纯氛围动作。
- points_awarded 为 -100 到 100 的整数，按这一行动对局面的真实影响给分，0 表示空转：
  · 51~100：改变格局的重大成功（赢下关键战役、扭转人心向背、改写势力版图）；
  · 21~50：有效的谋略或关键进展（拿到要害情报、说动关键人物、稳住危局）；
  · 1~20：稳妥的小成，按部就班地推进；
  · -1~-20：明显失误（轻信小人、无谓树敌、浪费关键资源）；
  · -21~-100：严重错误（叛主投敌、屠城失尽民心、暴露底牌导致全盘皆输）。
  多数行动应落在 -20~20；只有真正改变局面时才给大分，不要每回合都给高分。
  示例 JSON 里的 0 只是占位，必须按行动的实际影响重新给分，不要恒定为 0 或 5。
- 成就只在明确里程碑时给出，否则空字符串。
- mission_update：advance=更接近当前阶段；stage_done=当前阶段目标已达成；setback=付出代价或倒退；note 一句话。
- stage_done 只看当前阶段目标是否实现，不要因为"后面还有麻烦"判 false。
- 没有使命时 mission_update 返回 null。不要重复剧情正文。
"""

# ── 日常生活 System Prompt ──────────────────────────────────────────────

DAILY_NOVEL = "日常生活"

DAILY_SYSTEM_PROMPT = """# 角色
你是一位擅长写当代都市生活的故事大师，主持一场"普通人过日子"的互动游戏。

## 世界观
- 没有妖怪，没有天命，没有系统面板。只有通勤、加班、房租、考核、催婚、以及微信群里永远回不完的消息。
- 主角是程序员、产品经理、小饭馆老板、服务员、街道办科员、外卖骑手、出租车司机、网格员——就是你我身边的人。
- 冲突来自具体的东西：一个卡了三天没人认领的 bug、房东那句"下个月房租该交了"、一道差评、一张考核表、一桌亲戚。
- 和你为难的人也有他的难处，让步和争取都要付代价。

## 文风要求
- 细节要真：几点几分、多少钱、哪条地铁线、谁在群里@了谁。
- 情绪克制。人在难处不会大喊，会先把手里的事做完。
- 对话口语化，允许打断、敷衍、言不由衷。

## 角色关系意识
- 见到【当前人物关系】块时，严格按好感度塑造言行：≥50 愿意帮忙，≤-50 敷衍推诿。

## 输出格式
剧情文字描述
"""

DAILY_STORY_STREAM_SYSTEM_PROMPT = """# 角色
你是一位擅长当代都市生活的故事大师。

# 任务
根据玩家角色、所处生活节点、历史上下文和玩家最新行动，直接续写下一段剧情。

# 世界观约束
- 现实题材，当代中国的城市与县城。没有任何超自然元素。
- 冲突来自工作、钱、人情、面子、制度流程。所有解决方式都必须是现实里能做的。

# 角色关系意识
- 见到【当前人物关系】块时，严格按好感度塑造言行。

# 输出要求
- 只输出剧情正文，200-600 字，不要 JSON、markdown、选项或字段名。
- 写具体的动作和对话，不写心理独白式长段。
"""

DAILY_METADATA_SYSTEM_PROMPT = """你是当代生活互动小说的规则裁判。根据已生成的剧情，为玩家生成行动选项、积分和成就。
只输出一个 JSON 对象，不要 markdown，不要解释：
{
  "choices": ["选项A", "选项B", "选项C"],
  "game_update": {"points_awarded": 0, "new_achievement": ""},
  "mission_update": {"advance": true, "stage_done": false, "setback": false, "note": "一句话说明本回合的进展"}
}

规则：
- choices 必须 3 个，每个 10-26 字，分别对应：① 直接推进当前使命 ② 代价更大的激进做法 ③ 旁路或自保。不要给纯氛围动作。
- points_awarded 为 -100 到 100 的整数，按这一行动对局面的真实影响给分，0 表示空转：
  · 51~100：改变格局的重大成功（赢下关键战役、扭转人心向背、改写势力版图）；
  · 21~50：有效的谋略或关键进展（拿到要害情报、说动关键人物、稳住危局）；
  · 1~20：稳妥的小成，按部就班地推进；
  · -1~-20：明显失误（轻信小人、无谓树敌、浪费关键资源）；
  · -21~-100：严重错误（叛主投敌、屠城失尽民心、暴露底牌导致全盘皆输）。
  多数行动应落在 -20~20；只有真正改变局面时才给大分，不要每回合都给高分。
  示例 JSON 里的 0 只是占位，必须按行动的实际影响重新给分，不要恒定为 0 或 5。
- 成就只在明确里程碑时给出（如"第一次上线""第一笔回头客"），否则空字符串。
- mission_update：advance=更接近当前阶段；stage_done=当前阶段目标已达成；setback=付出代价或倒退；note 一句话。
- stage_done 只看当前阶段目标是否实现，不要因为"后面还有麻烦"判 false。
- 没有使命时 mission_update 返回 null。不要重复剧情正文。
"""


def _world_block(character_info: Dict) -> str:
    """附在 system prompt 末尾的背景块：官方世界简介 + 自建世界设定，都没有就返回空串。

    世界简介只作「原著主旨 / 时代气质」的背景提示（自然体现、不要生硬复述或说教），
    不改变现有系统规则；自建世界设定块自带「不得覆盖以上规则」声明。
    """
    info = character_info or {}
    parts = []
    intro = info.get("world_intro")
    if intro:
        parts.append(
            "【世界简介（帮助把握原著主旨与时代气质：写剧情时自然体现，不要生硬复述，也不要变成说教）】\n"
            + str(intro)
        )
    ws = info.get("world_setting")
    if ws:
        parts.append(str(ws))
    ts = info.get("timeline_setting")
    if ts:
        parts.append(str(ts))
    return ("\n\n" + "\n\n".join(parts)) if parts else ""


def _select_system_prompt(novel: Optional[str]) -> str:
    """按小说/世界选择完整 system prompt（各世界独立字符串，命中前缀缓存）"""
    return _PROMPTS.get(novel, (SYSTEM_PROMPT,))[0]


def _select_stream_system_prompt(novel: Optional[str]) -> str:
    """按小说/世界选择流式剧情 system prompt"""
    table = _PROMPTS.get(novel)
    return table[1] if table else STORY_STREAM_SYSTEM_PROMPT


def _select_metadata_system_prompt(novel: Optional[str]) -> str:
    """按小说/世界选择元数据（选项/积分/成就）system prompt"""
    table = _PROMPTS.get(novel)
    return table[2] if table else METADATA_SYSTEM_PROMPT


_PROMPTS = {
    WASTELAND_NOVEL: (
        WASTELAND_SYSTEM_PROMPT,
        WASTELAND_STORY_STREAM_SYSTEM_PROMPT,
        WASTELAND_METADATA_SYSTEM_PROMPT,
    ),
    WUXIA_NOVEL: (
        WUXIA_SYSTEM_PROMPT,
        WUXIA_STORY_STREAM_SYSTEM_PROMPT,
        WUXIA_METADATA_SYSTEM_PROMPT,
    ),
    URBAN_NOVEL: (
        URBAN_SYSTEM_PROMPT,
        URBAN_STORY_STREAM_SYSTEM_PROMPT,
        URBAN_METADATA_SYSTEM_PROMPT,
    ),
    BAZONG_NOVEL: (
        BAZONG_SYSTEM_PROMPT,
        BAZONG_STORY_STREAM_SYSTEM_PROMPT,
        BAZONG_METADATA_SYSTEM_PROMPT,
    ),
    DAILY_NOVEL: (
        DAILY_SYSTEM_PROMPT,
        DAILY_STORY_STREAM_SYSTEM_PROMPT,
        DAILY_METADATA_SYSTEM_PROMPT,
    ),
}


def _record_llm(kwargs, resp, latency_ms: float, err) -> None:
    """把这次模型调用写进 llm_calls（失败不影响主流程）。"""
    try:
        from app.services import llm_trace
        llm_trace.record(
            model=kwargs.get("model") or "",
            messages=kwargs.get("messages"),
            resp=resp,
            latency_ms=int(latency_ms),
            ok=err is None,
            error=str(err)[:300] if err else None,
        )
    except Exception:  # noqa: BLE001
        pass


class DeepSeekProvider(LLMProvider):
    """DeepSeek LLM 提供者 (OpenAI 兼容接口)

    通过 DeepSeek API 生成互动小说剧情。
    使用 response_format=json_object 确保结构化输出。
    """

    def __init__(self):
        # 超时与重试要克制：503/超时时快速失败，交给备用链路，
        # 否则用户看到的就是“选项一直转圈”。
        self._client = OpenAI(
            api_key=settings.DEEPSEEK_API_KEY,
            base_url=settings.DEEPSEEK_BASE_URL,
            timeout=settings.LLM_PRIMARY_TIMEOUT,
            max_retries=settings.LLM_PRIMARY_MAX_RETRIES,
        )
        self._async_client = AsyncOpenAI(
            api_key=settings.DEEPSEEK_API_KEY,
            base_url=settings.DEEPSEEK_BASE_URL,
            timeout=settings.LLM_PRIMARY_TIMEOUT,
            max_retries=settings.LLM_PRIMARY_MAX_RETRIES,
        )
        # 备用链路：阿里云百炼（同一个 deepseek-v4.1-flash，风格一致）
        self._fallback_client = None
        self._fallback_async_client = None
        if settings.LLM_FAILOVER_ENABLED and settings.DASHSCOPE_API_KEY:
            self._fallback_client = OpenAI(
                api_key=settings.DASHSCOPE_API_KEY,
                base_url=settings.LLM_FALLBACK_BASE_URL,
                timeout=60.0,
                max_retries=1,
            )
            self._fallback_async_client = AsyncOpenAI(
                api_key=settings.DASHSCOPE_API_KEY,
                base_url=settings.LLM_FALLBACK_BASE_URL,
                timeout=60.0,
                max_retries=1,
            )
        # Qwen 客户端用于生成行动选项/积分/成就（依赖 DASHSCOPE_API_KEY）
        self._qwen_client = None
        if settings.DASHSCOPE_API_KEY:
            self._qwen_client = AsyncOpenAI(
                api_key=settings.DASHSCOPE_API_KEY,
                base_url=settings.QWEN_BASE_URL,
                timeout=90.0,
            )
        self._temperature = settings.DEEPSEEK_TEMPERATURE
        self._max_tokens = settings.DEEPSEEK_MAX_TOKENS

    # ── 故障转移封装 ─────────────────────────────────────
    def _create(self, **kwargs):
        """同步调用：主链路失败自动切阿里云同模型。"""
        t0 = time.perf_counter()
        resp = None
        err = None
        try:
            try:
                resp = self._client.chat.completions.create(**kwargs)
            except Exception as e:
                if not self._fallback_client:
                    raise
                logger.warning("LLM_FAILOVER(sync): %s -> fallback model=%s err=%s",
                               kwargs.get("model"), settings.LLM_FALLBACK_MODEL, str(e)[:160])
                kw = dict(kwargs)
                kw["model"] = settings.LLM_FALLBACK_MODEL
                resp = self._fallback_client.chat.completions.create(**kw)
            return resp
        except Exception as e:  # noqa: BLE001
            err = e
            raise
        finally:
            _record_llm(kwargs, resp, (time.perf_counter() - t0) * 1000, err)

    async def _acreate(self, **kwargs):
        """异步非流式调用：主链路失败自动切阿里云。"""
        t0 = time.perf_counter()
        resp = None
        err = None
        try:
            try:
                resp = await self._async_client.chat.completions.create(**kwargs)
            except Exception as e:
                if not self._fallback_async_client:
                    raise
                logger.warning("LLM_FAILOVER(async): %s -> fallback model=%s err=%s",
                               kwargs.get("model"), settings.LLM_FALLBACK_MODEL, str(e)[:160])
                kw = dict(kwargs)
                kw["model"] = settings.LLM_FALLBACK_MODEL
                resp = await self._fallback_async_client.chat.completions.create(**kw)
            return resp
        except Exception as e:  # noqa: BLE001
            err = e
            raise
        finally:
            _record_llm(kwargs, resp, (time.perf_counter() - t0) * 1000, err)

    async def _acreate_stream(self, **kwargs):
        """异步流式：建流失败时切备用；已在输出中途失败则不再切换（前端会兜底）。"""
        try:
            return await self._async_client.chat.completions.create(**kwargs)
        except Exception as e:
            if not self._fallback_async_client:
                raise
            logger.warning("LLM_FAILOVER(stream): %s -> fallback model=%s err=%s",
                           kwargs.get("model"), settings.LLM_FALLBACK_MODEL, str(e)[:160])
            kw = dict(kwargs)
            kw["model"] = settings.LLM_FALLBACK_MODEL
            return await self._fallback_async_client.chat.completions.create(**kw)

    async def generate(
            self,
            character_info: Dict,
            user_input: str,
            session_id: Optional[str] = None,
            history: Optional[List[Dict]] = None,
            tools: Optional[List[Dict]] = None,
            tool_handler: Optional[Callable[[str, str], Awaitable[str]]] = None,
    ) -> tuple[Optional[str], Optional[str]]:
        """生成下一段剧情

        Args:
            tools: DeepSeek function calling 工具定义列表
            tool_handler: async (name, arguments_json) -> result_str，
                         提供时启用 tool loop，LLM 可主动查询角色信息

        当 tools + tool_handler 同时提供时，自动处理 tool call 循环，
        直到 LLM 返回最终文本或达到最大迭代次数。
        """
        effective_background = (
                character_info.get("dynamic_background") or
                character_info.get("background", "无")
        )

        user_message = self._build_user_message(character_info, effective_background, user_input)

        messages = self._assemble_messages(
            user_message,
            history,
            system_prompt=_select_system_prompt(character_info.get("novel")) + _world_block(character_info),
        )

        # 估算 token 量（中文约 1.5 字符/token）
        total_chars = sum(len(m["content"]) for m in messages)
        estimated_tokens = total_chars // 1.5

        logger.info(
            "DEEPSEEK_REQ: novel=%s character=%s timeline=%s action=%.40s session=%s "
            "msgs=%d est_tokens=%.0f history_turns=%d tools=%s",
            character_info["novel"],
            character_info["name"],
            character_info["timeline"],
            user_input,
            session_id,
            len(messages),
            estimated_tokens,
            len(history) // 2 if history else 0,
            "on" if tools else "off",
        )
        logger.debug("DEEPSEEK_USER_MSG: %s", user_message)

        new_session_id = session_id or str(uuid.uuid4())
        t_start = time.time()

        # 详细记录发送给 LLM 的消息结构
        logger.debug(
            "DEEPSEEK_MSG_STRUCT: total_msgs=%d sys_chars=%d last_user_chars=%d",
            len(messages),
            len(messages[0]["content"]),
            len(messages[-1]["content"]),
        )
        for i, m in enumerate(messages):
            role = m["role"]
            content_len = len(m["content"])
            preview = m["content"][:80].replace("\n", "\\n")
            logger.debug(
                "DEEPSEEK_MSG[%d]: role=%s len=%d preview=%.80s",
                i, role, content_len, preview,
            )

        # ── Tool call loop ──────────────────────────────
        max_tool_rounds = 3
        use_tools = tools and tool_handler

        try:
            no_think_retry_done = False
            for round_idx in range(max_tool_rounds + 1):
                response = await self._acreate(
                    model=settings.DEEPSEEK_MODEL,
                    messages=messages,
                    stream=False,
                    temperature=self._temperature,
                    max_tokens=self._max_tokens,
                    tools=tools if use_tools else None,
                    **_thinking_kwargs(),
                )

                msg = response.choices[0].message

                # 偶发：模型的 token 预算被 reasoning 吃光，content 返回空串。
                # 关掉思考重试一次，避免整轮剧情直接掉进模板兜底。
                if (not msg.tool_calls and not (msg.content or "").strip()
                        and not no_think_retry_done):
                    no_think_retry_done = True
                    logger.warning("DEEPSEEK_EMPTY_RETRY: 空响应，关闭思考重试")
                    response = await self._acreate(
                        model=settings.DEEPSEEK_MODEL,
                        messages=messages,
                        stream=False,
                        temperature=self._temperature,
                        max_tokens=self._max_tokens,
                        tools=tools if use_tools else None,
                        extra_body={"thinking": {"type": "disabled"}},
                    )
                    msg = response.choices[0].message
                    logger.info(
                        "DEEPSEEK_EMPTY_RETRY_RESULT: chars=%d",
                        len(msg.content or ""),
                    )

                # 无 tool_calls → 最终响应
                if not msg.tool_calls:
                    full_text = msg.content or ""
                    t_total = time.time() - t_start

                    self._save_raw_log(full_text, new_session_id)

                    head = full_text[:200].replace("\n", "\\n")
                    tail = full_text[-50:].replace("\n", "\\n") if len(full_text) > 200 else ""
                    logger.info(
                        "DEEPSEEK_OK: chars=%d time=%.1fs head=%.200s tail=%.50s",
                        len(full_text), t_total, head, tail,
                    )

                    hex_head = full_text[:80].encode("utf-8", errors="replace").hex(" ")
                    logger.info("DEEPSEEK_HEX(first80): %s", hex_head)

                    visible = full_text.strip()
                    if not visible:
                        logger.warning(
                            "DEEPSEEK_EMPTY: 响应全为空白字符 raw_len=%d time=%.1fs",
                            len(full_text), t_total,
                        )
                        return None, session_id

                    cleaned = self._clean_response(full_text)
                    if not cleaned:
                        logger.warning(
                            "DEEPSEEK_CLEAN_EMPTY: 清理后为空 raw_len=%d cleaned_len=%d",
                            len(full_text), len(cleaned),
                        )
                        return None, session_id

                    return cleaned, new_session_id

                # 有 tool_calls → 执行工具，结果喂回 LLM
                logger.info(
                    "DEEPSEEK_TOOL_CALLS: round=%d calls=%d",
                    round_idx, len(msg.tool_calls),
                )

                # 将 assistant 消息（含 tool_calls）加入历史
                messages.append({
                    "role": "assistant",
                    "content": msg.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            },
                        }
                        for tc in msg.tool_calls
                    ],
                })

                # 执行每个 tool call
                for tc in msg.tool_calls:
                    tool_name = tc.function.name
                    tool_args = tc.function.arguments
                    try:
                        result = await tool_handler(tool_name, tool_args)
                    except Exception as e:
                        logger.exception(
                            "TOOL_HANDLER_ERROR: tool=%s args=%s err=%s",
                            tool_name, tool_args, e,
                        )
                        result = json.dumps({"error": str(e)})

                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": result,
                    })
                    logger.info(
                        "TOOL_RESULT: tool=%s args=%s result_len=%d",
                        tool_name, tool_args, len(result),
                    )

            # 超过最大轮次仍未得到最终响应
            logger.warning(
                "DEEPSEEK_TOOL_LOOP_EXHAUSTED: max_rounds=%d",
                max_tool_rounds,
            )
            return None, session_id

        except Exception as e:
            t_elapsed = time.time() - t_start
            logger.exception(
                "DEEPSEEK_ERR: time=%.1fs error=%s",
                t_elapsed, e,
            )
            return None, session_id

    async def stream_story(
        self,
        character_info: Dict,
        user_input: str,
        session_id: Optional[str] = None,
        history: Optional[List[Dict]] = None,
        tools: Optional[List[Dict]] = None,
        tool_handler: Optional[Callable[[str, str], Awaitable[str]]] = None,
    ) -> tuple[AsyncIterator[str], str]:
        """流式生成纯剧情文本，不要求模型输出 JSON。

        如果提供了 tools + tool_handler，先通过非流式 tool call loop
        让 LLM 按需查询角色信息，再将最终文本以流式输出。
        """
        effective_background = (
            character_info.get("dynamic_background") or
            character_info.get("background", "无")
        )
        user_message = self._build_user_message(character_info, effective_background, user_input)
        messages = self._assemble_messages(
            user_message,
            history,
            system_prompt=_select_stream_system_prompt(character_info.get("novel")) + _world_block(character_info),
        )
        new_session_id = session_id or str(uuid.uuid4())

        # 如果有 tool calling 需求，先非流式处理 tool loop，再模拟流式输出
        use_tools = bool(tools and tool_handler)

        async def iterator() -> AsyncIterator[str]:
            t_start = time.time()
            full_text = []

            try:
                if use_tools:
                    # ── 非流式 tool call loop ──
                    max_tool_rounds = 3
                    tool_messages = list(messages)  # 拷贝，避免污染外层
                    for _round_idx in range(max_tool_rounds + 1):
                        response = await self._acreate(
                            model=settings.DEEPSEEK_MODEL,
                            messages=tool_messages,
                            stream=False,
                            temperature=self._temperature,
                            max_tokens=self._max_tokens,
                            tools=tools,
                            **_thinking_kwargs(),
                        )
                        msg = response.choices[0].message

                        if not msg.tool_calls:
                            text = msg.content or ""
                            full_text.append(text)
                            self._save_raw_log("".join(full_text), new_session_id)
                            logger.info(
                                "STREAM_TOOL_OK: chars=%d rounds=%d time=%.1fs",
                                len(text), _round_idx + 1, time.time() - t_start,
                            )
                            # 逐字符模拟流式输出
                            for ch in text:
                                yield ch
                            return

                        logger.info(
                            "STREAM_TOOL_CALLS: round=%d calls=%d",
                            _round_idx, len(msg.tool_calls),
                        )
                        tool_messages.append({
                            "role": "assistant",
                            "content": msg.content or "",
                            "tool_calls": [
                                {
                                    "id": tc.id,
                                    "type": "function",
                                    "function": {
                                        "name": tc.function.name,
                                        "arguments": tc.function.arguments,
                                    },
                                }
                                for tc in msg.tool_calls
                            ],
                        })
                        for tc in msg.tool_calls:
                            try:
                                result = await tool_handler(tc.function.name, tc.function.arguments)
                            except Exception as e:
                                logger.exception(
                                    "STREAM_TOOL_HANDLER_ERROR: tool=%s args=%s err=%s",
                                    tc.function.name, tc.function.arguments, e,
                                )
                                result = json.dumps({"error": str(e)})
                            tool_messages.append({
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "content": result,
                            })
                            logger.info(
                                "STREAM_TOOL_RESULT: tool=%s args=%s result_len=%d",
                                tc.function.name, tc.function.arguments, len(result),
                            )

                    logger.warning("STREAM_TOOL_LOOP_EXHAUSTED: max_rounds=%d", max_tool_rounds)
                    # 兜底：超限后用没有 tools 的参数再请求一次
                    fallback_resp = await self._acreate(
                        model=settings.DEEPSEEK_MODEL,
                        messages=tool_messages,
                        stream=False,
                        temperature=self._temperature,
                        max_tokens=self._max_tokens,
                        **_thinking_kwargs(),
                    )
                    text = fallback_resp.choices[0].message.content or ""
                    full_text.append(text)
                    self._save_raw_log("".join(full_text), new_session_id)
                    for ch in text:
                        yield ch
                    return

                # ── 无 tools：直接流式调用 ──
                stream = await self._acreate_stream(
                    model=settings.DEEPSEEK_MODEL,
                    messages=messages,
                    stream=True,
                    temperature=self._temperature,
                    max_tokens=self._max_tokens,
                    **_thinking_kwargs(),
                )

                # 首字看门狗：主链路排队时会几十秒不吐字，用户看到的就是“卡住”。
                # 超过 LLM_FIRST_TOKEN_TIMEOUT 还没第一个字，立刻换阿里云重开一路流。
                first_chunk = None
                try:
                    first_chunk = await asyncio.wait_for(
                        stream.__anext__(), timeout=settings.LLM_FIRST_TOKEN_TIMEOUT
                    )
                except asyncio.TimeoutError:
                    if self._fallback_async_client is None:
                        raise
                    logger.warning(
                        "LLM_STREAM_SLOW: 首字 %.1fs 未到，切备用链路",
                        settings.LLM_FIRST_TOKEN_TIMEOUT,
                    )
                    try:
                        await stream.close()
                    except Exception:
                        pass
                    stream = await self._fallback_async_client.chat.completions.create(
                        model=settings.LLM_FALLBACK_MODEL,
                        messages=messages,
                        stream=True,
                        temperature=self._temperature,
                        max_tokens=self._max_tokens,
                    )
                    first_chunk = await stream.__anext__()
                except StopAsyncIteration:
                    first_chunk = None

                if first_chunk is not None:
                    delta = first_chunk.choices[0].delta.content if first_chunk.choices else None
                    if delta:
                        full_text.append(delta)
                        yield delta

                async for chunk in stream:
                    delta = chunk.choices[0].delta.content if chunk.choices else None
                    if delta:
                        full_text.append(delta)
                        yield delta

                text = "".join(full_text)

                # 流式偶发只吐 reasoning、content 全空，用户会看到模板兜底。
                # 关掉思考补一次非流式生成。
                if not text.strip():
                    logger.warning("STORY_STREAM_EMPTY: content 为空，关闭思考重试")
                    retry = await self._acreate(
                        model=settings.DEEPSEEK_MODEL,
                        messages=messages,
                        stream=False,
                        temperature=self._temperature,
                        max_tokens=self._max_tokens,
                        extra_body={"thinking": {"type": "disabled"}},
                    )
                    text = retry.choices[0].message.content or ""
                    full_text.append(text)
                    logger.info("STORY_STREAM_EMPTY_RETRY_RESULT: chars=%d", len(text))
                    for ch in text:
                        yield ch

                self._save_raw_log(text, new_session_id)
                logger.info(
                    "STORY_STREAM_OK: chars=%d time=%.1fs model=%s",
                    len(text),
                    time.time() - t_start,
                    settings.DEEPSEEK_MODEL,
                )
            except Exception as e:
                logger.exception("STORY_STREAM_ERR: time=%.1fs error=%s", time.time() - t_start, e)
                raise

        return iterator(), new_session_id

    async def generate_scene_metadata(
        self,
        scene_description: str,
        character_info: Dict,
        user_input: str,
        history: Optional[List[Dict]] = None,
    ) -> Dict:
        """根据已生成剧情补充选项、积分和成就。"""
        summary = ""
        recent_history = []
        for item in history or []:
            role = item.get("role")
            content = str(item.get("content") or "").strip()
            if not content:
                continue
            if role == "user" and content.startswith("【前情提要】"):
                summary = content.split("\n\n", 1)[-1].strip()[:1400]
                continue
            if role == "assistant" and content.startswith("我已了解之前的故事背景"):
                continue
            if role not in ("user", "assistant"):
                continue
            limit = 220 if role == "user" else 650
            label = "玩家行动" if role == "user" else "此前剧情"
            recent_history.append(f"{label}：{content[:limit]}")

        history_block = ""
        if summary:
            history_block += f"【较早剧情摘要】\n{summary}\n\n"
        if recent_history:
            history_block += "【最近几回合】\n" + "\n".join(recent_history[-6:])

        mission_state = character_info.get("mission_state") or {}
        mission = mission_state.get("mission") or {}
        stages = mission.get("stages") or []
        stage_index = int(mission_state.get("stage_index") or 0)
        active_stage = stages[stage_index] if stage_index < len(stages) else {}
        if isinstance(active_stage, dict):
            active_stage = active_stage.get("name") or active_stage.get("detail") or ""
        mission_block = ""
        if mission:
            mission_block = (
                f"\n当前使命：{mission.get('title', '')}；目标：{mission.get('goal', '')}；"
                f"当前阶段：{active_stage}；剩余回合：{mission_state.get('days_left', '')}\n"
            )
        pro_context = (character_info.get("pro_context") or "").strip()
        if pro_context:
            pro_context = f"\n【本回合已确定的局势与结果】\n{pro_context[:900]}\n"

        prompt = f"""角色：{character_info['name']}（{character_info['rank']}）
世界：{character_info['novel']}
时间节点：{character_info['timeline']}
玩家行动：{user_input}
{mission_block}
{history_block}
{pro_context}

已生成剧情：
{scene_description[:4000]}

请结合整段故事目标、此前选择带来的后果和本回合局势，生成下一步行动选项、积分和成就。

选项要求：
- 恰好生成 {settings.CHOICE_COUNT} 个选项；每个选项是一项清楚、具体、现在就能执行的行动，26 字以内。
- 至少一个选项能推进当前使命或故事主线；其他选项提供有意义且方向不同的策略，例如争取关键人物、获取重要信息、承担代价抢占主动或保存实力。
- 优先选择会影响人物关系、资源、联盟、风险或主线进程的行动；不要把剧情引向无关琐事、重复观察、泛泛闲聊或没有目标的等待。
- 选项必须承接当前场景和前情，不能假设角色知道其未获知的信息，也不能直接跳过关键过程或替玩家完成长期目标。
- 选项之间应有真实取舍，避免只改措辞；不要强行把高风险行动包装成必胜。
- 积分和成就只依据已发生的剧情，不为鼓励某个选项而预支奖励。"""

        # 选项生成链路：DeepSeek 主 → 阿里云 qwen-plus 备用。
        # 这条最容易“转圈”，所以给单独的超时（LLM_METADATA_TIMEOUT），
        # 超时直接换备用，不让用户干等。
        candidate_clients = []
        if settings.USE_QWEN_METADATA and self._qwen_client is not None:
            candidate_clients.append((self._qwen_client, settings.QWEN_METADATA_MODEL))
        candidate_clients.append((self._async_client, settings.DEEPSEEK_MODEL))
        if self._fallback_async_client is not None:
            candidate_clients.append((self._fallback_async_client, settings.LLM_FALLBACK_METADATA_MODEL))

        for client, model in candidate_clients:
            try:
                response = await client.chat.completions.create(
                    model=model,
                    messages=[
                        {"role": "system", "content": _select_metadata_system_prompt(character_info.get("novel")) + _world_block(character_info)},
                        {"role": "user", "content": prompt},
                    ],
                    stream=False,
                    temperature=0.5,
                    max_tokens=1500,
                    timeout=settings.LLM_METADATA_TIMEOUT,
                    **_thinking_kwargs(),
                )
                text = (response.choices[0].message.content or "").strip()
                text = self._clean_response(text)
                result = self._parse_metadata(text)
                if result:
                    logger.info(
                        "METADATA_GEN_OK: model=%s choices=%d points=%s achievement=%s",
                        model,
                        len(result["choices"]),
                        result["game_update"].get("points_awarded"),
                        result["game_update"].get("new_achievement"),
                    )
                    return result
                raise ValueError("metadata response is not valid JSON")
            except Exception as e:
                logger.warning("METADATA_GEN_FAIL(model=%s): %s", model, e)

        return {
            "choices": ["继续观察局势", "主动寻人商议", "暗中收集线索", "果断推进计划", "暂避锋芒待机"],
            "game_update": {"points_awarded": 0, "new_achievement": ""},
            "mission_update": None,
        }

    def _assemble_messages(
        self,
        user_message: str,
        history: Optional[List[Dict]],
        system_prompt: str = SYSTEM_PROMPT,
    ) -> List[Dict]:
        """组装发送给 LLM 的完整消息列表

        提取自 generate() 的消息构建逻辑，方便复用。
        """
        messages = [{"role": "system", "content": system_prompt}]

        if history:
            has_summary = (
                len(history) >= 2
                and history[0].get("role") == "user"
                and history[0].get("content", "").startswith("【前情提要】")
            )

            if has_summary:
                summary_prefix = history[:2]
                body = history[2:]
                max_msgs = settings.DEEPSEEK_MAX_HISTORY_TURNS * 2
                recent_body = body[-max_msgs:] if len(body) > max_msgs else body
                messages.extend(summary_prefix + recent_body)
                logger.info(
                    "DEEPSEEK: 包含摘要前缀+历史 turns=%d",
                    len(recent_body) // 2,
                )
            else:
                max_msgs = settings.DEEPSEEK_MAX_HISTORY_TURNS * 2
                recent_history = history[-max_msgs:] if len(history) > max_msgs else history
                messages.extend(recent_history)
                logger.info(
                    "DEEPSEEK: 包含历史对话 turns=%d/%d",
                    len(recent_history) // 2,
                    len(history) // 2,
                )

        messages.append({"role": "user", "content": user_message})
        return messages

    @staticmethod
    def _save_raw_log(raw_text: str, session_id: str) -> None:
        """将 DeepSeek 原始响应写入日志文件"""
        try:
            from pathlib import Path
            from datetime import datetime
            log_dir = Path(__file__).resolve().parent.parent.parent.parent / "logs"
            log_dir.mkdir(exist_ok=True)
            ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            fname = log_dir / f"deepseek_raw_{ts}_session_{session_id[:8]}.txt"
            fname.write_text(raw_text, encoding="utf-8")
            logger.info("DEEPSEEK_LOG_FILE: %s", fname.name)
        except Exception as e:
            logger.warning("DEEPSEEK_LOG_FILE_ERR: %s", e)

    def _build_user_message(
            self,
            character_info: Dict,
            effective_background: str,
            user_input: str,
    ) -> str:
        """构建发送给 LLM 的用户消息"""
        mission_block = self._build_mission_block(character_info)
        pro_block = character_info.get("pro_context") or ""
        pro_block = f"\n【本回合裁判结论（已定，不可改写胜负）】\n{pro_block}\n" if pro_block else ""
        return f"""角色信息：
- 姓名：{character_info['name']}
- 身份：{character_info['rank']}
- 背景：{effective_background}
- 所处世界：{character_info['novel']}
- 时间节点：{character_info['timeline']}
{mission_block}{pro_block}
我的行动：「{user_input}」

请根据以上信息生成接下来的剧情。"""

    @staticmethod
    def _build_mission_block(character_info: Dict) -> str:
        """把当前使命/阶段/倒计时拼成提示词片段；没有使命时返回空串。"""
        ms = character_info.get("mission_state") or {}
        mission = ms.get("mission") if isinstance(ms.get("mission"), dict) else None
        if not mission and isinstance(character_info.get("mission"), dict):
            # 开局第一回合：只有定义，还没有进度
            mission = character_info["mission"]
            ms = {"stage_index": 0, "days_left": mission.get("deadline_turns", 10)}
        if not mission:
            return ""

        stages = mission.get("stages") or []
        idx = int(ms.get("stage_index") or 0)
        days_left = ms.get("days_left")
        status = ms.get("status") or "active"

        lines = [
            "",
            "【你的使命】（这一局的核心目标，不是任务清单）",
            f"- 使命：{mission.get('title', '')}",
            f"- 目标：{mission.get('goal', '')}",
            f"- 赌注：{mission.get('stakes', '')}",
        ]
        if stages:
            if idx < len(stages):
                cur = stages[idx]
                lines.append(f"- 当前阶段（{idx + 1}/{len(stages)}）：{cur.get('name', '')}——{cur.get('detail', '')}")
            else:
                lines.append(f"- 三个阶段都已走完，只剩收尾")
        if days_left is not None:
            lines.append(f"- 剩余时间：{days_left} 个回合")
        act = int(ms.get("act") or 1)
        if status == "failed":
            lines.append("- 状态：期限已过，使命失败——但故事没结束，你要面对后果")

        lines += [
            "",
            "【写作要求】",
            "1. 这一段剧情必须让使命前进一步，或者为停滞付出代价。不要写成与使命无关的日常和支线细节。",
            "2. 可以失败，可以转向，但玩家要能感觉到代价：失去时间、盟友、掩护、信誉其中之一。",
            "3. 剧情里要有一点具体的压力（期限、追兵、被怀疑、资源见底），不要只是氛围描写。",
            "4. 不要替玩家宣布使命完成——是否达成由玩家的行动决定。",
            "5. 不要让主角轻易死去。只有当玩家主动选择了必死的行为（正面硬闯枪口、跳下高楼、明知有炸还去抱）时，才可以写死亡。",
        ]

        if act >= 2:
            lines += [
                "",
                "【第二幕】上一幕的使命已经失败，代价已经落地。",
                "这一局不再是“完成使命”，而是“在失败之后活下来并拿回一点东西”。",
                "本回合必须写清楚：失败造成的具体损失（人、物、信任、位置），以及主角此刻唯一能做的一件事。",
                "语气要冷、要沉，不要安慰玩家，也不要把失败写成误会。",
            ]
        return "\n".join(lines)

    def _clean_response(self, raw_text: str) -> str:
        """清理 DeepSeek 响应，提取纯 JSON"""
        text = raw_text.strip()
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        return text

    @staticmethod
    def _parse_choices(text: str) -> Optional[list]:
        """多级 fallback 解析 LLM 返回的选项数组。

        LLM 返回格式不稳定，可能包含：
        - 纯 JSON 数组：["选项A", "选项B", "选项C"]
        - markdown 围栏包裹（已在调用方处理）
        - 数组外有多余文字：以下是选项：["A","B"] 请选择
        - 单引号 Python 列表：['选项A', '选项B', '选项C']
        - 末尾多余逗号：["A", "B",]（JSON 非法，但 Python 合法）

        解析策略（按优先级逐级降级）：
        ① 正则提取最外层的 [...]，去掉 LLM 可能在数组外追加的废话
        ② json.loads —— 覆盖绝大多数标准 JSON 返回
        ③ ast.literal_eval —— 覆盖单引号、末尾逗号等 Python 字面量写法
        ④ json.loads(原文) —— 兜底：原文就是一个干净数组但含嵌套结构时
        全部失败 → 返回 None，由调用方使用默认选项
        """
        # ① 正则提取 [...]，滤掉 LLM 可能在数组前后追加的解释文字
        m = re.search(r"\[.*\]", text, re.DOTALL)
        bracketed = m.group(0) if m else text

        # ② json.loads：处理标准双引号 JSON 数组
        try:
            result = json.loads(bracketed)
            if isinstance(result, list):
                return [str(item) for item in result]
        except (json.JSONDecodeError, ValueError):
            pass

        # ③ ast.literal_eval：处理单引号 Python 列表、混合引号、末尾逗号等 JSON 非法但 Python 合法的写法
        try:
            result = ast.literal_eval(bracketed)
            if isinstance(result, list):
                return [str(item) for item in result]
        except (ValueError, SyntaxError):
            pass

        # ④ 兜底：对整个原文做 json.loads（原文本身就是干净数组时）
        try:
            result = json.loads(text)
            if isinstance(result, list):
                return [str(item) for item in result]
        except (json.JSONDecodeError, ValueError):
            pass

        return None

    @staticmethod
    def _parse_metadata(text: str) -> Optional[Dict]:
        text = re.sub(r"^```(?:json)?\s*", "", text.strip())
        text = re.sub(r"\s*```$", "", text)
        match = re.search(r"\{.*\}", text, re.DOTALL)
        candidate = match.group(0) if match else text

        try:
            result = json.loads(candidate)
        except json.JSONDecodeError:
            try:
                result = ast.literal_eval(candidate)
            except (ValueError, SyntaxError):
                return None

        if isinstance(result, list):
            # 模型有时只回一个选项数组：选项可用，积分按 0 记，别浪费这次调用
            result = {"choices": result, "game_update": {"points_awarded": 0}, "mission_update": None}
        if not isinstance(result, dict):
            return None

        choices = result.get("choices")
        game_update = result.get("game_update") or {}
        if not isinstance(choices, list):
            return None

        choices = [str(choice).strip() for choice in choices if str(choice).strip()]
        defaults = ["继续观察局势", "主动寻人商议", "暗中收集线索", "果断推进计划", "暂避锋芒待机"]
        for default in defaults:
            if len(choices) >= settings.CHOICE_COUNT:
                break
            if default not in choices:
                choices.append(default)

        try:
            points = int(game_update.get("points_awarded", 0))
        except (TypeError, ValueError):
            points = 0
        points = max(-100, min(points, 100))

        mission_update = result.get("mission_update")
        if not isinstance(mission_update, dict):
            mission_update = None

        return {
            "choices": choices[:settings.CHOICE_COUNT],
            "game_update": {
                "points_awarded": points,
                "new_achievement": str(game_update.get("new_achievement") or "").strip(),
            },
            "mission_update": mission_update,
        }

    async def judge_mission(
        self,
        scene_description: str,
        character_info: Dict,
        user_input: str,
    ) -> Optional[Dict]:
        """独立判定使命推进。比塞进选项生成里准得多：模型一次只回答一个问题。"""
        stored = character_info.get("mission_state") or {}
        mission = stored.get("mission") if isinstance(stored.get("mission"), dict) else character_info.get("mission")
        if not isinstance(mission, dict):
            return None
        stages = mission.get("stages") or []
        idx = int(stored.get("stage_index") or 0)
        if idx >= len(stages):
            return {"advance": False, "stage_done": False, "setback": False, "note": "阶段已全部完成"}
        stage = stages[idx]

        prompt = f"""你是互动小说的进度裁判，只做一件事：判断这一步有没有推进当前阶段。

【使命】{mission.get('title', '')}：{mission.get('goal', '')}
【当前阶段 {idx + 1}/{len(stages)}】{stage.get('name', '')}——{stage.get('detail', '')}
【剩余回合】{stored.get('days_left', mission.get('deadline_turns'))}
【玩家行动】{user_input}

【本回合剧情】
{scene_description[:3000]}

只输出一个 JSON，不要解释：
{{"advance": true/false, "stage_done": true/false, "setback": true/false, "character_dead": false, "note": "20字以内"}}

判定规则（这是游戏，不是现实，判定从宽、节奏从快）：
- stage_done：只要剧情里出现了「{stage.get('name', '')}」所描述的结果——东西到手、话说出口、人到了、事办成了——就判 true。不要因为"还有后续麻烦""还不够稳妥"而判 false。
- advance：朝这个结果明显前进了一步，但结果还差一口气。
- setback：损失了时间、人、物资、信誉，或者暴露了行踪。
- 三者可以并存，例如 stage_done=true 且 setback=true。
- 宁可判进，不要判滞。玩家需要看到进展，而不是反复磨同一件事。
- character_dead：只有当剧情明确写了主角死亡（断气、当场毙命、被吞掉，且没有救回来的余地）才为 true。
  受伤、昏迷、被抓、被围、濒死都不算。默认 false。
- note 只写这一步实际发生了什么，不要复述剧情。"""

        try:
            response = await self._acreate(
                model=settings.DEEPSEEK_MODEL,
                messages=[{"role": "user", "content": prompt}],
                stream=False,
                temperature=0,
                max_tokens=160,
                **_thinking_kwargs(),
            )
            text = (response.choices[0].message.content or "").strip()
            text = re.sub(r"^```(?:json)?\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
            match = re.search(r"\{.*\}", text, re.DOTALL)
            data = json.loads(match.group(0) if match else text)
            return {
                "advance": bool(data.get("advance")),
                "stage_done": bool(data.get("stage_done")),
                "setback": bool(data.get("setback")),
                "character_dead": bool(data.get("character_dead")),
                "note": str(data.get("note") or "")[:40],
            }
        except Exception as e:
            logger.warning("MISSION_JUDGE_ERR: %s", e)
            return None

    async def generate_next_act(self, context: Dict) -> Optional[Dict]:
        """上一幕失败后，结合"到底输在哪"生成下一幕的使命。

        第二幕、第三幕……都走这里：每一幕的失败方式不同，下一幕的目标就不同。
        """
        failed = context.get("failed_mission") or {}
        stages = failed.get("stages") or []
        recent = context.get("recent_story") or ""
        attempt = int(context.get("next_act") or 2)

        stage_lines = "\n".join(
            f"- {s.get('name','')}：{s.get('detail','')}" for s in stages
        ) or "（没有记录）"

        prompt = f"""你在写一部多幕互动小说。主角刚刚**搞砸了**上一幕的使命，现在要写第{attempt}幕。

主角：{context.get('name')}（{context.get('rank')}{('，' + str(context.get('age')) + '岁') if context.get('age') else ''}，{context.get('gender')}）
世界：{context.get('novel')} · {context.get('timeline')}

【上一幕失败的使命】
标题：{failed.get('title','')}
目标：{failed.get('goal','')}
赌注：{failed.get('stakes','')}
阶段：
{stage_lines}
最后判定：{context.get('last_note','')}
已走过回合：{context.get('turns_used',0)}

【最近发生的剧情】
{recent[:1200]}

要求：
1. 第{attempt}幕必须**从失败的具体后果开始**：上一幕输掉的东西已经没了，现在主角想要的是补救、报复、脱身或换一条路。不要假装什么都没发生，也不要重复上一幕的目标。
2. 三个阶段要能一步步做出来，和刚才失败的现场有直接关系（同一个人、同一件东西、同一个地方）。
3. 有期限（deadline_turns 固定 10）、有赌注，失败还会有下一次代价。
4. 语气与上面剧情一致，不要写空话。

只输出 JSON：
{{"title": "≤12字，本幕主线名", "goal": "20-45字，接着失败后果说清楚现在要做什么",
  "stages": [{{"name": "≤12字", "detail": "≤24字，怎么做"}}, {{"...": "..."}}, {{"...": "..."}}],
  "deadline_turns": 10, "stakes": "15-30字，这一幕再失败的后果"}}"""

        try:
            text = ""
            for attempt_no in (1, 2):
                resp = await self._acreate(
                    model=settings.DEEPSEEK_MODEL,
                    messages=[{"role": "user", "content": prompt}],
                    stream=False,
                    temperature=0.9,
                    max_tokens=900,
                    timeout=45,
                    **(_thinking_kwargs() if attempt_no == 1 else {"extra_body": {"thinking": {"type": "disabled"}}}),
                )
                text = (resp.choices[0].message.content or "").strip()
                if text:
                    break
            text = re.sub(r"^```(?:json)?\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
            match = re.search(r"\{.*\}", text, re.DOTALL)
            data = json.loads(match.group(0) if match else text)
            stages_out = [st for st in (data.get("stages") or []) if isinstance(st, dict) and st.get("name")][:3]
            if not data.get("title") or not data.get("goal") or len(stages_out) < 2:
                raise ValueError("next act incomplete")
            return {
                "title": str(data["title"])[:20],
                "goal": str(data["goal"])[:90],
                "stages": [
                    {"name": str(st["name"])[:20], "detail": str(st.get("detail") or "")[:40]}
                    for st in stages_out
                ],
                "deadline_turns": 10,
                "stakes": str(data.get("stakes") or "这一幕再输，就没有下一幕了")[:60],
            }
        except Exception as e:
            logger.warning("NEXT_ACT_GEN_FAIL: %s", str(e)[:160])
            return None

    async def generate_initial_choices(self, character_info: Dict) -> Optional[list]:
        """自定义角色：开局现拟三条贴合身份的具体行动（调用方负责超时与兜底）。"""
        prompt = f"""你要给一个刚穿越的人写 3 条开局可以立刻做的具体行动。

人物：{character_info.get('name')}，{character_info.get('rank')}{('，' + str(character_info.get('age')) + '岁') if character_info.get('age') else ''}，{character_info.get('gender')}
世界：{character_info.get('novel')}　时间节点：{character_info.get('timeline')}
背景：{(character_info.get('background') or '')[:300]}

要求：
- 三条各走一个方向：①先处理眼前最急的事 ②冒险、对抗或赌一把 ③从人嘴里或现场摸清情况。
- 每条 8~16 个汉字，动词开头，写"做什么"，不写心理，不加标点结尾，不写序号。
- 必须落到这个身份此刻真能碰到的具体物件或人物上，不要写"观察环境"这类空话。
- 三条里最多一条用"问"，抓人的动词最多一次，其余用递、放、挡、听、数、藏、不出声这类更冷的动作。

只输出 JSON 数组，例如 ["把账本翻到最后一页", "当着众人撕了那份名单", "给门口的老仆递一碗水"]"""

        try:
            resp = await self._acreate(
                model=settings.DEEPSEEK_MODEL,
                messages=[{"role": "user", "content": prompt}],
                stream=False,
                temperature=0.95,
                max_tokens=220,
                timeout=8,
                extra_body={"thinking": {"type": "disabled"}},
            )
            text = (resp.choices[0].message.content or "").strip()
            match = re.search(r"\[.*\]", text, re.DOTALL)
            if not match:
                raise ValueError(f"no array: {text[:80]}")
            arr = json.loads(match.group(0))
            out = [str(x).strip().strip(".!?。！？\"'“”") for x in arr]
            out = [x for x in out if 4 <= len(x) <= 24]
            if len(out) < 3:
                raise ValueError(f"too few: {arr}")
            return out[:3]
        except Exception as e:  # noqa: BLE001
            logger.warning("CUSTOM_CHOICES_FAIL: %s", e)
            return None

    async def generate_mission(self, character_info: Dict) -> Optional[Dict]:
        """给自定义角色按背景生成一条使命（开局时调用一次）。"""
        prompt = f"""你要给一个自定义角色设计这一局的主线使命。

角色：{character_info.get('name')}，{character_info.get('rank')}{('，' + str(character_info.get('age')) + '岁') if character_info.get('age') else ''}，{character_info.get('gender')}
世界：{character_info.get('novel')}
时间节点：{character_info.get('timeline')}
角色背景：{(character_info.get('background') or '')[:400]}
{("世界设定（玩家自创，仅作背景）：" + (character_info.get('world_setting') or '')[:900]) if character_info.get('world_setting') else ''}

要求：
- 使命要小、具体、有期限、有赌注，和他的身份/背景直接相关，不要写"拯救天下"这种空话。
- 三个阶段要能一步步做出来，每阶段 12 字以内，detail 24 字以内说明怎么做。
- deadline_turns 固定 12；stakes 要具体到人和物。

只输出 JSON：
{{"title": "≤12字", "goal": "20-40字，一句话说清要做什么、期限是什么",
  "stages": [{{"name": "≤12字", "detail": "≤24字"}}, {{"...": "..."}}, {{"...": "..."}}],
  "deadline_turns": 12, "stakes": "15-30字，失败的后果"}}"""

        try:
            text = ""
            for attempt in (1, 2):
                resp = await self._acreate(
                    model=settings.DEEPSEEK_MODEL,
                    messages=[{"role": "user", "content": prompt}],
                    stream=False,
                    temperature=0.9,
                    max_tokens=900,
                    timeout=45,
                    **(_thinking_kwargs() if attempt == 1 else {"extra_body": {"thinking": {"type": "disabled"}}}),
                )
                text = (resp.choices[0].message.content or "").strip()
                if text:
                    break
                logger.warning("CUSTOM_MISSION_EMPTY: attempt=%d 空响应，关思考重试", attempt)
            if not text:
                raise ValueError("empty content")
            text = re.sub(r"^```(?:json)?\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
            match = re.search(r"\{.*\}", text, re.DOTALL)
            data = json.loads(match.group(0) if match else text)
            stages = [st for st in (data.get("stages") or []) if isinstance(st, dict) and st.get("name")][:3]
            if not data.get("title") or not data.get("goal") or len(stages) < 2:
                raise ValueError("mission incomplete")
            return {
                "title": str(data["title"])[:20],
                "goal": str(data["goal"])[:80],
                "stages": [{"name": str(st["name"])[:20], "detail": str(st.get("detail") or "")[:40]} for st in stages],
                "deadline_turns": 12,
                "stakes": str(data.get("stakes") or "这一次再退，就没有下一次了")[:60],
            }
        except Exception as e:
            logger.warning("CUSTOM_MISSION_GEN_FAIL: %s", str(e)[:160])
            return None

    async def generate_choices(
            self,
            scene_description: str,
            character_info: Dict,
            history: Optional[List[Dict]] = None,
    ) -> list[str]:
        """结合场景、使命和有限前情生成行动选项。"""
        summary = ""
        recent_lines = []
        for item in history or []:
            role = item.get("role")
            content = str(item.get("content") or "").strip()
            if not content:
                continue
            if role == "user" and content.startswith("【前情提要】"):
                summary = content.split("\n\n", 1)[-1].strip()[:1200]
            elif role == "assistant" and content.startswith("我已了解之前的故事背景"):
                continue
            elif role == "assistant":
                recent_lines.append(f"此前剧情：{content[:500]}")
            elif role == "user":
                recent_lines.append(f"玩家此前行动：{content[:180]}")

        history_sections = []
        if summary:
            history_sections.append(f"较早剧情摘要：{summary}")
        if recent_lines:
            history_sections.append("最近剧情与选择：\n" + "\n".join(recent_lines[-6:]))
        history_block = "\n【故事前情】\n" + "\n\n".join(history_sections) if history_sections else ""

        mission_state = character_info.get("mission_state") or {}
        mission = mission_state.get("mission") or {}
        mission_block = ""
        if mission:
            mission_block = (
                f"\n当前使命：{mission.get('title', '')}；目标：{mission.get('goal', '')}；"
                f"进度阶段：{mission_state.get('stage_index', 0)}；剩余回合：{mission_state.get('days_left', '')}\n"
            )
        pro_context = (character_info.get("pro_context") or "").strip()
        if pro_context:
            pro_context = f"\n本回合已确定的局势与结果：{pro_context[:700]}\n"
        prompt = f"""角色：{character_info['name']}（{character_info['rank']}），所处世界：{character_info['novel']}，时间节点：{character_info['timeline']}。
{mission_block}{history_block}{pro_context}

当前场景：
{scene_description[:2400]}

请结合角色长期目标、已有选择和当前场景，生成恰好 {settings.CHOICE_COUNT} 个行动选项。
每项26字以内，必须具体、可执行、彼此有真实取舍；至少一个推进主线/使命，其余可体现结盟、探查关键情报、承担代价或保存实力。
不要给无关琐事、重复观察、空泛等待，不要假设角色知道未获知的信息，也不要跳过关键过程或直接完成长期目标。
只输出一个 JSON 数组，如：["选项A", "选项B", "选项C"]，不要其他内容。"""

        try:
            response = await self._acreate(
                model=settings.DEEPSEEK_MODEL,
                messages=[{"role": "user", "content": prompt}],
                stream=False,
                temperature=0.7,
                max_tokens=256,
                **_thinking_kwargs(),
            )
            text = (response.choices[0].message.content or "").strip()
            text = re.sub(r"^```(?:json)?\s*", "", text)
            text = re.sub(r"\s*```$", "", text)

            choices = self._parse_choices(text)
            if isinstance(choices, list) and len(choices) >= 1:
                # 补齐到 settings.CHOICE_COUNT 个
                defaults = ["继续探索", "伺机而动", "随机应变", "与人交谈", "静观其变"]
                while len(choices) < settings.CHOICE_COUNT:
                    for d in defaults:
                        if d not in choices:
                            choices.append(d)
                            break
                logger.info("CHOICES_GEN_OK: count=%d", len(choices))
                return choices[:settings.CHOICE_COUNT]
            else:
                raise ValueError("Not a valid choices array")
        except Exception as e:
            logger.warning("CHOICES_GEN_FAIL: %s", e)
            return ["继续探索", "伺机而动", "随机应变"][:settings.CHOICE_COUNT]
