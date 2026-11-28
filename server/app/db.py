"""独立 SQLite WAL 数据库引擎。"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime

from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine, select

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
        if contest_cols and "contest_password" not in contest_cols:
            conn.execute(
                text(
                    "ALTER TABLE contests ADD COLUMN contest_password TEXT NOT NULL DEFAULT ''"
                )
            )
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
        if contest_cols and "allow_unregistered_participants" not in contest_cols:
            conn.execute(
                text(
                    "ALTER TABLE contests "
                    "ADD COLUMN allow_unregistered_participants BOOLEAN NOT NULL DEFAULT 0"
                )
            )
        if contest_cols and "min_client_version" not in contest_cols:
            conn.execute(
                text(
                    "ALTER TABLE contests "
                    "ADD COLUMN min_client_version VARCHAR(32) NOT NULL DEFAULT ''"
                )
            )
        if contest_cols and "client_download_url" not in contest_cols:
            conn.execute(
                text(
                    "ALTER TABLE contests "
                    "ADD COLUMN client_download_url VARCHAR(512) NOT NULL DEFAULT ''"
                )
            )
        team_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(teams)")).all()}
        if team_cols and "is_auto_registered" not in team_cols:
            conn.execute(
                text(
                    "ALTER TABLE teams "
                    "ADD COLUMN is_auto_registered BOOLEAN NOT NULL DEFAULT 0"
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
        if sess_cols and "client_version" not in sess_cols:
            conn.execute(
                text(
                    "ALTER TABLE contest_sessions "
                    "ADD COLUMN client_version VARCHAR(32) NOT NULL DEFAULT ''"
                )
            )
    _merge_default_forbidden_patterns(engine)


def _merge_default_forbidden_patterns(engine: Engine) -> None:
    """把内置受限规则里新增的关键词补进尚未结束的比赛，保留管理员已有的配置。"""
    from .models import DEFAULT_FORBIDDEN_APPS, Contest

    defaults_by_id = {str(rule["id"]): rule for rule in DEFAULT_FORBIDDEN_APPS}
    with Session(engine) as session:
        active_contests = session.exec(
            select(Contest).where(Contest.end_at > datetime.now(UTC))
        ).all()
        for contest in active_contests:
            rules = json.loads(contest.forbidden_apps_json or "[]")
            changed = False
            for rule in rules:
                default_rule = defaults_by_id.get(str(rule.get("id")))
                if default_rule is None:
                    continue
                for field in ("process_patterns", "title_patterns"):
                    current = list(rule.get(field) or [])
                    missing = [p for p in default_rule[field] if p not in current]  # type: ignore[union-attr]
                    if missing:
                        rule[field] = current + missing
                        changed = True
            if changed:
                contest.forbidden_apps_json = json.dumps(rules, ensure_ascii=False)
                session.add(contest)
        session.commit()


def get_session() -> Iterator[Session]:
    with Session(get_engine()) as session:
        yield session
