"""数据库连接与会话管理。

默认使用项目 data/platform.db（SQLite）。换用 PostgreSQL 时只需设置 DATABASE_URL，
业务代码通过 SQLAlchemy 统一访问，便于后续从单机原型平滑迁移到服务器部署。
"""
from __future__ import annotations

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import DATABASE_URL, IS_SQLITE

# SQLite 需要允许跨线程访问（后台任务线程会使用独立 Session）；PostgreSQL 不需要该参数。
connect_args = {"check_same_thread": False, "timeout": 30} if IS_SQLITE else {}
engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=True,
    future=True,
)

if IS_SQLITE:
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):  # noqa: ANN001
        """启用外键并设置 WAL，提高并发读与写入可靠性。"""
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
Base = declarative_base()


def get_db():
    """FastAPI 依赖：每个请求独立数据库会话，请求结束后关闭。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def migrate_schema() -> None:
    """轻量增量结构迁移（仅在 create_all 之后处理新增列）。

    当前只有 model_configs.supports_vision 是后加列：旧库的 create_all 不会自动
    ALTER 已有表，所以这里按需补列。所有新表（chat_attachments / plugins /
    plugin_versions）由 Base.metadata.create_all 自动创建，无需手写 DDL。
    """
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "model_configs" not in tables:
        return
    columns = {item["name"] for item in inspector.get_columns("model_configs")}
    if "supports_vision" not in columns:
        default_sql = "0" if IS_SQLITE else "FALSE"
        with engine.begin() as connection:
            connection.execute(
                text(
                    "ALTER TABLE model_configs "
                    f"ADD COLUMN supports_vision BOOLEAN NOT NULL DEFAULT {default_sql}"
                )
            )
