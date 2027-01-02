from sqlalchemy import Column, Integer, String, DateTime, Boolean, Text, ForeignKey, JSON, Index, UniqueConstraint, text
from sqlalchemy.orm import relationship
from app.core.timeutil import now_cn
from app.core.database import Base


class User(Base):
    """用户表"""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=True)
    phone = Column(String, unique=True, index=True, nullable=True)
    hashed_password = Column(String, nullable=False)
    # 天梯展示用昵称；为空时按「闯关者 + 用户 id」兜底，绝不展示邮箱/手机号
    nickname = Column(String(32), nullable=True)
    is_active = Column(Boolean, default=True)
    # 封禁（内容违规）：时间 + 原因 + 分类，后台可解封
    banned_at = Column(DateTime, nullable=True)
    ban_reason = Column(String(200), nullable=True)
    # 注册时勾选同意《服务条款》《隐私政策》的时间（合规留痕）
    terms_accepted_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=now_cn)

    # 关系
    game_sessions = relationship("GameSession", back_populates="user", cascade="all, delete-orphan")


class GameSession(Base):
    """游戏会话表"""
    __tablename__ = "game_sessions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)  # 未登录用户为None
    session_id = Column(String, unique=True, index=True, nullable=True)  # LLM会话ID

    # 角色信息
    character_name = Column(String, nullable=False)
    character_gender = Column(String)
    character_age = Column(Integer)
    character_rank = Column(String)
    character_background = Column(Text)
    novel = Column(String, nullable=False)  # 三国演义/水浒传/明代/清代
    timeline = Column(String, nullable=False)
    character_type = Column(String)  # preset/custom
    # 对局模式：fun 娱乐（默认）/ pro 专业（导演+多NPC+裁判）
    mode = Column(String, nullable=False, default="fun", server_default="fun")
    # 体验局（未付费账号每天 1 局）：首回合只扣 1 次，第二回合起正常扣
    is_trial = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    # 战役模式：场景包固定版本 + 运行期状态（当前节拍、节点结果、关系变化）
    campaign_id = Column(String, nullable=True, index=True)
    campaign_version = Column(Integer, nullable=True)
    campaign_state = Column(JSON, nullable=True)
    # 自建世界（custom_worlds.id）：非空时开局注入该世界的设定
    custom_world_id = Column(Integer, ForeignKey("custom_worlds.id", ondelete="SET NULL"), nullable=True, index=True)
    # 玩家自建时间节点（custom_timelines.id）：非空时开局注入节点设定（仅本人可见可用）
    custom_timeline_id = Column(Integer, ForeignKey("custom_timelines.id", ondelete="SET NULL"), nullable=True, index=True)

    # 游戏状态
    points = Column(Integer, default=0)
    achievements = Column(JSON, default=list)  # 成就列表
    current_scene = Column(JSON)  # 当前场景

    # 上下文压缩
    running_summary = Column(Text, nullable=True)  # 压缩后的故事概要
    summary_turn_count = Column(Integer, default=0)  # 已压缩的对话轮数

    # 结构化角色追踪
    characters_state = Column(JSON, nullable=True)  # {"characters": [...], "last_updated_turn": N}

    # 使命进度：{title, goal, stages, stage_index, deadline_turns, days_left, status, last_note}
    mission_state = Column(JSON, nullable=True)

    # 存档分享：本人主动开启后，天梯上可查看该存档的只读对话记录
    is_shared = Column(Boolean, nullable=False, default=False, server_default=text("false"), index=True)
    shared_at = Column(DateTime, nullable=True)

    # 积分兑换的本局额外行动次数：仅当前存档可用、不随每日 0 点重置；删档不退
    bonus_actions = Column(Integer, nullable=False, default=0, server_default=text("0"))

    created_at = Column(DateTime, default=now_cn)
    updated_at = Column(DateTime, default=now_cn, onupdate=now_cn)

    # 关系
    user = relationship("User", back_populates="game_sessions")
    scenes = relationship("SceneHistory", back_populates="game_session", cascade="all, delete-orphan")
    choices = relationship("ChoiceHistory", back_populates="game_session", cascade="all, delete-orphan")


class SceneHistory(Base):
    """场景历史表"""
    __tablename__ = "scene_history"
    __table_args__ = (
        Index("ix_scene_history_session_turn", "game_session_id", "turn_index"),
    )

    id = Column(Integer, primary_key=True, index=True)
    game_session_id = Column(Integer, ForeignKey("game_sessions.id"), nullable=False, index=True)
    turn_index = Column(Integer, nullable=False, default=0)  # 第几回合，0=开局
    scene_description = Column(Text, nullable=False)
    choices = Column(JSON)  # 可选择项列表
    points_awarded = Column(Integer, default=0)
    achievement = Column(String)
    scene_image = Column(String)  # 该回合配图，回滚时用来还原 current_scene
    created_at = Column(DateTime, default=now_cn)

    # 关系
    game_session = relationship("GameSession", back_populates="scenes")


class ChoiceHistory(Base):
    """选择历史表"""
    __tablename__ = "choice_history"

    id = Column(Integer, primary_key=True, index=True)
    game_session_id = Column(Integer, ForeignKey("game_sessions.id"), nullable=False, index=True)
    turn_index = Column(Integer, nullable=False, default=0)  # 与 scene_history 同回合对齐
    choice = Column(Text, nullable=False)
    points = Column(Integer, default=0)
    created_at = Column(DateTime, default=now_cn)

    # 关系
    game_session = relationship("GameSession", back_populates="choices")


class ActionExchange(Base):
    """积分兑换行动次数流水（每日兑换上限按 user_id + 当天统计）"""

    __tablename__ = "action_exchanges"
    __table_args__ = (
        Index("ix_action_exchanges_user_created", "user_id", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    game_session_id = Column(Integer, ForeignKey("game_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    points_spent = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=now_cn)


class PresetCharacter(Base):
    """预设角色表"""
    __tablename__ = "preset_characters"

    id = Column(Integer, primary_key=True, index=True)
    novel = Column(String, nullable=False, index=True)
    name = Column(String, nullable=False)
    gender = Column(String)
    age = Column(Integer)
    rank = Column(String)
    background = Column(Text)
    starting_points = Column(Integer, default=0)
    # 小人物标记：跑龙套、差役、丫鬟、小妖这类角色，给用户更多代入感
    is_minor = Column(Boolean, nullable=False, default=False, server_default=text("false"), index=True)
    # 角色头像（相对 public 的路径，如 /images/characters/红楼梦/贾宝玉.webp）
    image = Column(String, nullable=True)

    timelines = relationship("CharacterTimeline", back_populates="character", cascade="all, delete-orphan")


class CharacterTimeline(Base):
    """角色时间节点配置表"""
    __tablename__ = "character_timelines"

    id = Column(Integer, primary_key=True, index=True)
    character_id = Column(Integer, ForeignKey("preset_characters.id"), nullable=False, index=True)
    timeline = Column(String, nullable=False)
    background = Column(Text)
    initial_scene = Column(Text, nullable=False)
    # 使命：{title, goal, stages:[{name, detail}], deadline_turns, stakes}
    mission = Column(JSON, nullable=True)
    # 开局三条行动：离线批量生成，缺失时回退通用三条
    initial_choices = Column(JSON, nullable=True)

    character = relationship("PresetCharacter", back_populates="timelines")


class ProTurnRun(Base):
    """专业模式的回合运行记录：阶段产物即恢复点，同一 turn_request_id 幂等。"""
    __tablename__ = "pro_turn_runs"
    __table_args__ = (UniqueConstraint("session_id", "turn_request_id", name="uq_pro_turn_request"),)

    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, ForeignKey("game_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    turn_request_id = Column(String, nullable=False)
    stage = Column(String, default="director")     # director / resolved / done
    status = Column(String, default="running")     # running / done / failed
    request = Column(JSON, nullable=True)
    products = Column(JSON, nullable=True)         # brief / npc_actions / resolution
    scene = Column(JSON, nullable=True)            # 已完成回合的最终场景（重试直接回放）
    created_at = Column(DateTime, default=now_cn)
    updated_at = Column(DateTime, default=now_cn, onupdate=now_cn)


class ProFact(Base):
    """专业模式的事实与知情范围：NPC 只能看到 known_by 里有自己的记录。"""
    __tablename__ = "pro_facts"

    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, ForeignKey("game_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    turn = Column(Integer, default=0)
    character_key = Column(String, nullable=True)   # 稳定角色键（当前用姓名）
    text = Column(Text, nullable=False)
    kind = Column(String, default="event")          # event / rumor / secret
    visibility = Column(String, default="private")  # public / private
    source_event = Column(String, nullable=True)
    known_by = Column(JSON, default=list)
    created_at = Column(DateTime, default=now_cn)


class NovelConfig(Base):
    """小说/历史背景配置表"""
    __tablename__ = "novel_configs"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, unique=True, nullable=False, index=True)
    description = Column(Text, nullable=True)
    # 世界简介（1-3 句大白话：这是什么作品/时代、主旨、别误解什么；用于界面展示与 prompt 背景）
    intro = Column(Text, nullable=True)
    sort_order = Column(Integer, default=0)
    # 下架：不删内容、不进世界列表、不进 sitemap，老存档仍可继续玩
    is_active = Column(Boolean, default=True, nullable=False, server_default="true")
    created_at = Column(DateTime, default=now_cn)

    timelines = relationship("TimelineConfig", back_populates="novel", cascade="all, delete-orphan")


class TimelineConfig(Base):
    """时间节点配置表"""
    __tablename__ = "timeline_configs"

    id = Column(Integer, primary_key=True, index=True)
    novel_id = Column(Integer, ForeignKey("novel_configs.id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    sort_order = Column(Integer, default=0)
    created_at = Column(DateTime, default=now_cn)

    novel = relationship("NovelConfig", back_populates="timelines")


class WorldClickEvent(Base):
    """世界卡点击埋点：哪个世界被点开最多"""
    __tablename__ = "world_click_events"

    id = Column(Integer, primary_key=True, index=True)
    novel = Column(String, nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    is_guest = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    client_ip = Column(String, nullable=True)
    created_at = Column(DateTime, nullable=False, default=now_cn, index=True)


class WorldSuggestion(Base):
    """用户提的「想穿越的世界」：提交需登录，点赞不要求"""
    __tablename__ = "world_suggestions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    title = Column(String(40), nullable=False)          # 世界名
    summary = Column(String(300), nullable=False)       # 背景 + 人物，一两句话
    status = Column(String(16), nullable=False, default="open")  # open / adopted / rejected
    created_at = Column(DateTime, nullable=False, default=now_cn, index=True)

    __table_args__ = (
        Index("ix_world_suggestions_status_created", "status", "created_at"),
    )


class WorldSuggestionVote(Base):
    """对用户提的世界的点赞：同一 voter_key 对同一条只算一票"""
    __tablename__ = "world_suggestion_votes"

    id = Column(Integer, primary_key=True, index=True)
    suggestion_id = Column(
        Integer, ForeignKey("world_suggestions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    voter_key = Column(String, nullable=False)
    created_at = Column(DateTime, nullable=False, default=now_cn)

    __table_args__ = (
        UniqueConstraint("voter_key", "suggestion_id", name="uq_world_suggestion_votes_key"),
    )


class WorldVote(Base):
    """「想看哪个世界」投票：同一 voter_key 对同一世界只算一票"""
    __tablename__ = "world_votes"

    id = Column(Integer, primary_key=True, index=True)
    world_name = Column(String, nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    voter_key = Column(String, nullable=False)
    created_at = Column(DateTime, nullable=False, default=now_cn)

    __table_args__ = (
        UniqueConstraint("voter_key", "world_name", name="uq_world_votes_voter_world"),
    )


class CustomCharacter(Base):
    """玩家自定义角色：只有创建者本人可见，可改可删。"""
    __tablename__ = "custom_characters"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    novel = Column(String, nullable=False, index=True)
    name = Column(String, nullable=False)
    gender = Column(String)
    age = Column(Integer)
    rank = Column(String)
    background = Column(Text)
    created_at = Column(DateTime, default=now_cn)
    updated_at = Column(DateTime, default=now_cn, onupdate=now_cn)

    user = relationship("User")


class ShareCard(Base):
    """公开分享战报：只存白名单快照，token 只存哈希。"""

    __tablename__ = "share_cards"

    id = Column(Integer, primary_key=True, index=True)
    game_session_id = Column(
        Integer, ForeignKey("game_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    owner_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    public_token_hash = Column(String(64), nullable=False, unique=True, index=True)
    snapshot = Column(JSON, nullable=False)
    challenge_config = Column(JSON, nullable=False)
    status = Column(String(12), nullable=False, default="active", server_default="active")
    created_at = Column(DateTime, default=now_cn)
    revoked_at = Column(DateTime, nullable=True)


class LLMCall(Base):
    """一次模型调用的留痕：按 trace_id 串起一次用户行动里的所有调用。"""

    __tablename__ = "llm_calls"

    id = Column(Integer, primary_key=True, index=True)
    trace_id = Column(String(32), index=True, nullable=False)
    session_id = Column(Integer, nullable=True, index=True)
    turn_request_id = Column(String(64), nullable=True)
    stage = Column(String(32), index=True)          # director / npc / resolver / narrative / summarize ...
    model = Column(String(64))
    prompt = Column(Text)                            # 截断 8000 字
    response = Column(Text)                          # 截断 4000 字
    prompt_tokens = Column(Integer, default=0)
    completion_tokens = Column(Integer, default=0)
    latency_ms = Column(Integer, default=0)
    ok = Column(Boolean, default=True)
    error = Column(String(300))
    created_at = Column(DateTime, default=now_cn, index=True)

class PaymentOrder(Base):
    """扫码转账 + 人工审核开通的订单

    用户用支付宝/微信收款码付款后上传付款截图，作者在后台核对金额与截图，
    点「通过」才真正开通（Redis 里写 tier + 不限次 TTL）。
    金额以「分」存整数，避免浮点误差；金额由后端套餐表决定，前端传不了。
    """

    __tablename__ = "payment_orders"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    plan = Column(String(16), nullable=False)          # month / plus / pro / max
    tier = Column(String(12), nullable=False)          # standard / plus / pro / max
    amount_cents = Column(Integer, nullable=False)
    method = Column(String(12), nullable=False)        # alipay / wechat
    screenshot = Column(String(255), nullable=False)   # 相对 backend/uploads 的路径
    payer_note = Column(String(200), nullable=True)    # 用户备注：付款账号尾号/时间等
    status = Column(String(12), nullable=False, default="pending", server_default="pending", index=True)
    admin_note = Column(String(200), nullable=True)    # 驳回理由或审核备注
    reviewer = Column(String(40), nullable=True)
    granted_days = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=now_cn, index=True)
    reviewed_at = Column(DateTime, nullable=True)

    __table_args__ = (
        Index("ix_payment_orders_status_created", "status", "created_at"),
    )


class CustomWorld(Base):
    """玩家自建世界：只有创建者本人可见（和自定义角色同一套可见性），审核通过后可玩。

    timelines / characters 用 JSON 存：结构由 API 层校验，不设子表
    （世界是整块提交整块审核的，拆子表只会多两张没有独立生命周期的表）。
    characters 里带 mission / initial_choices：创建时预生成，开局零等待。
    """

    __tablename__ = "custom_worlds"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_custom_worlds_user_name"),
        Index("ix_custom_worlds_status", "status"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(40), nullable=False)
    tagline = Column(String(60), nullable=True)
    worldview = Column(Text, nullable=False)
    timelines = Column(JSON, nullable=False, default=list)
    characters = Column(JSON, nullable=False, default=list)
    # pending_review / approved / rejected / takedown
    status = Column(String(20), nullable=False, default="pending_review", server_default="pending_review")
    review_category = Column(String(40), nullable=True)
    review_reason = Column(String(200), nullable=True)
    reviewed_by = Column(String(40), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)

    # 分享到社区：上架后其他登录用户也能玩；取消分享/下架/删除即从社区消失
    is_shared = Column(Boolean, default=False, nullable=False, server_default="false")
    shared_at = Column(DateTime, nullable=True)
    play_count = Column(Integer, default=0, nullable=False, server_default="0")

    created_at = Column(DateTime, default=now_cn)
    updated_at = Column(DateTime, default=now_cn, onupdate=now_cn)

    user = relationship("User")


class WorldReview(Base):
    """世界短评 + 评分（官方世界与社区分享世界共用一张表）

    world_type = "official"（world_ref 是 novel_configs.name）
               / "community"（world_ref 是 custom_worlds.id 的字符串）
    每个用户对同一个世界只能有一条评价（可改可删），评分 1-10 分、可不打分只写评语。
    """

    __tablename__ = "world_reviews"
    __table_args__ = (
        UniqueConstraint("world_type", "world_ref", "user_id", name="uq_world_review_per_user"),
        Index("ix_world_reviews_world", "world_type", "world_ref"),
    )

    id = Column(Integer, primary_key=True, index=True)
    world_type = Column(String(16), nullable=False)
    world_ref = Column(String(64), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    rating = Column(Integer, nullable=True)  # 1-10；NULL = 只写评语不打分
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=now_cn)
    updated_at = Column(DateTime, default=now_cn, onupdate=now_cn)


class CustomTimeline(Base):
    """玩家自定义时间节点：只有创建者本人可见，可改可删。"""

    __tablename__ = "custom_timelines"
    __table_args__ = (
        UniqueConstraint("user_id", "novel", "name", name="uq_custom_timeline_user_novel_name"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    novel = Column(String, nullable=False, index=True)
    name = Column(String, nullable=False)
    setting = Column(Text, nullable=False)          # 节点设定：时间点/地点/局势/在场人物
    opening = Column(Text, nullable=True)          # 开场白（用户填或提交时 AI 生成）
    status = Column(String, nullable=False, default="pending_review", server_default="pending_review")
    review_category = Column(String, nullable=True)
    review_reason = Column(String, nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=now_cn)
    updated_at = Column(DateTime, default=now_cn, onupdate=now_cn)

    user = relationship("User")
