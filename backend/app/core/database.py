from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import declarative_base
from app.core.config import settings

# 创建异步数据库引擎。生产项目里表结构由 Alembic 管理，不在启动时隐式建表。
engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    future=True,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_timeout=settings.DB_POOL_TIMEOUT,
    pool_recycle=settings.DB_POOL_RECYCLE,
    pool_pre_ping=True,
    connect_args={
        "server_settings": {
            "application_name": "novel-backend",
            "idle_in_transaction_session_timeout": str(settings.DB_IDLE_IN_TX_TIMEOUT_MS),
            "statement_timeout": str(settings.DB_STATEMENT_TIMEOUT_MS),
        }
    },
)

# 创建异步会话工厂
AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False
)

# 声明基类
Base = declarative_base()


async def get_db():
    """获取数据库会话依赖"""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            # 出异常/被取消时确保不把事务挂在 idle in transaction 上占着连接
            if session.in_transaction():
                try:
                    await session.rollback()
                except Exception:
                    pass
            await session.close()


async def release_db(session) -> None:
    """在等待 LLM 等长耗时操作前调用：结束当前事务，把连接还给连接池。

    expire_on_commit=False，已加载的 ORM 对象属性仍可继续读；后续要写库时
    session 会自动重新取一条连接。
    """
    try:
        if session.in_transaction():
            await session.commit()
    except Exception:
        try:
            await session.rollback()
        except Exception:
            pass


async def init_db():
    """开发兜底建表；正式流程请使用 Alembic migration。"""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def close_db():
    """关闭数据库连接池"""
    await engine.dispose()
