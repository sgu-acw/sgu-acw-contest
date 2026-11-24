"""独立 SQLite WAL 数据库引擎。"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from .config import get_settings

_engine: Engine | None = None


def _configure_sqlite(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
    finally:
        cursor.close()


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        settings = get_settings()
        url = settings.database_url
        connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
        _engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)
        if url.startswith("sqlite"):
            event.listen(_engine, "connect", _configure_sqlite)
    return _engine


def reset_engine() -> None:
    global _engine
    if _engine is not None:
        _engine.dispose()
        _engine = None


def init_db() -> None:
    from . import models  # noqa: F401

    engine = get_engine()
    SQLModel.metadata.create_all(engine)
    # 轻量列补齐：已有数据库平滑新增列
    with engine.begin() as conn:
        shot_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(screenshots)")).all()}
        if shot_cols and "trigger" not in shot_cols:
            conn.execute(
                text(
                    "ALTER TABLE screenshots "
                    "ADD COLUMN trigger VARCHAR(24) NOT NULL DEFAULT 'scheduled'"
                )
            )
        contest_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(contests)")).all()}
        if contest_cols and "browser_config_json" not in contest_cols:
            conn.execute(
                text(
                    "ALTER TABLE contests ADD COLUMN browser_config_json TEXT NOT NULL DEFAULT '{}'"
                )
            )
        if contest_cols and "allow_precheck_bypass" not in contest_cols:
            conn.execute(
                text(
                    "ALTER TABLE contests "
                    "ADD COLUMN allow_precheck_bypass BOOLEAN NOT NULL DEFAULT 0"
                )
            )
        sess_cols = {
            row[1] for row in conn.execute(text("PRAGMA table_info(contest_sessions)")).all()
        }
        if sess_cols and "precheck_exempted" not in sess_cols:
            conn.execute(
                text(
                    "ALTER TABLE contest_sessions "
                    "ADD COLUMN precheck_exempted BOOLEAN NOT NULL DEFAULT 0"
                )
            )
        if sess_cols and "visible_windows_json" not in sess_cols:
            conn.execute(
                text(
                    "ALTER TABLE contest_sessions "
                    "ADD COLUMN visible_windows_json TEXT NOT NULL DEFAULT '[]'"
                )
            )
        if sess_cols and "current_url" not in sess_cols:
            conn.execute(
                text(
                    "ALTER TABLE contest_sessions "
                    "ADD COLUMN current_url VARCHAR(512) NOT NULL DEFAULT ''"
                )
            )


def get_session() -> Iterator[Session]:
    with Session(get_engine()) as session:
        yield session
