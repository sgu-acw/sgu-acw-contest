"""校赛竞赛环境管理系统数据模型。"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


DEFAULT_CONSENT_TEXT = (
    "本人确认作为本队队长参与本次校赛，已知情并同意竞赛客户端在比赛期间："
    "（1）仅扫描当前屏幕可见的顶层窗口标题与对应进程名以排查违规工具；"
    "（2）在比赛期间按策略静默定时截取屏幕并上传或本地留存哈希清单；"
    "（3）在本地记录带 SHA-256 哈希链的运行日志与在场时长用于赛风复核。"
    "客户端不强制关闭程序、不锁定系统，退出或断线后可使用同一会话重新登录。"
)

DEFAULT_FORBIDDEN_APPS: list[dict[str, object]] = [
    {
        "id": "ai-chat",
        "label": "AI 对话与代码助手",
        "process_patterns": ["chatgpt", "claude", "cursor", "windsurf", "trae", "doubao", "kimi"],
        "title_patterns": [
            "chatgpt",
            "claude",
            "deepseek",
            "kimi",
            "通义千问",
            "豆包",
            "文心一言",
            "gemini",
            "copilot",
        ],
        "severity": "violation",
    },
    {
        "id": "im-chat",
        "label": "即时通讯工具",
        "process_patterns": ["qq", "wechat", "weixin", "tim", "telegram", "discord", "dingtalk"],
        "title_patterns": ["微信", "qq", "telegram", "discord", "钉钉"],
        "severity": "warn",
    },
]

DEFAULT_ALLOWED_APPS: list[str] = [
    "code",
    "clion",
    "devcpp",
    "codeblocks",
    "pycharm",
    "idea",
    "chrome",
    "msedge",
    "firefox",
    "safari",
    "terminal",
    "windowsterminal",
]


class Contest(SQLModel, table=True):
    __tablename__ = "contests"

    id: int | None = Field(default=None, primary_key=True)
    slug: str = Field(unique=True, index=True, max_length=64)
    title: str = Field(max_length=128)
    start_at: datetime
    end_at: datetime

    mode: str = Field(default="assisted", max_length=16)  # assisted | standalone
    fallback: str = Field(default="pin", max_length=16)  # pin | open
    api_base_url: str = Field(default="http://127.0.0.1:8095", max_length=256)

    heartbeat_interval_sec: int = Field(default=15)
    window_scan_interval_sec: int = Field(default=5)
    consent_version: str = Field(default="2026.1", max_length=32)
    consent_text: str = Field(default=DEFAULT_CONSENT_TEXT)

    screenshot_config_json: str = Field(
        default='{"enabled":true,"interval_sec":180,"jitter_sec":30,"max_width":1280,"quality":60}'
    )
    forbidden_apps_json: str = Field(default="[]")
    allowed_apps_json: str = Field(default="[]")

    ed25519_public_pem: str
    ed25519_private_pem: str
    standalone_unlock_hash: str | None = Field(default=None)

    created_at: datetime = Field(default_factory=utcnow)


class Team(SQLModel, table=True):
    __tablename__ = "teams"
    __table_args__ = (
        UniqueConstraint("contest_id", "team_code", name="uq_contest_team_code"),
        UniqueConstraint("contest_id", "captain_student_id", name="uq_contest_captain"),
    )

    id: int | None = Field(default=None, primary_key=True)
    contest_id: int = Field(foreign_key="contests.id", index=True)
    team_code: str = Field(max_length=32)
    team_name: str = Field(max_length=128)
    captain_student_id: str = Field(index=True, max_length=32)
    captain_name: str = Field(max_length=64)
    members_json: str = Field(default="[]")
    created_at: datetime = Field(default_factory=utcnow)


class ProctorSession(SQLModel, table=True):
    __tablename__ = "proctor_sessions"

    id: int | None = Field(default=None, primary_key=True)
    token_hash: str = Field(unique=True, index=True, max_length=64)
    student_id: str = Field(max_length=32)
    display_name: str = Field(max_length=64)
    role: str = Field(default="admin", max_length=32)
    is_admin: bool = Field(default=True)
    created_at: datetime = Field(default_factory=utcnow)
    expires_at: datetime


class ContestSession(SQLModel, table=True):
    __tablename__ = "contest_sessions"
    __table_args__ = (UniqueConstraint("contest_id", "team_id", name="uq_contest_team_session"),)

    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(unique=True, index=True, max_length=64)
    token_hash: str = Field(index=True, max_length=64)
    contest_id: int = Field(foreign_key="contests.id", index=True)
    team_id: int = Field(foreign_key="teams.id", index=True)

    student_id: str = Field(index=True, max_length=32)
    display_name: str = Field(max_length=64)
    machine_id: str = Field(max_length=128)
    machine_released: bool = Field(default=False)
    platform: str = Field(default="unknown", max_length=32)
    hostname: str = Field(default="", max_length=128)
    mode: str = Field(default="assisted", max_length=16)
    status: str = Field(default="active", max_length=24)  # active | exited

    consent_version: str = Field(default="", max_length=32)
    consent_accepted_at: datetime | None = Field(default=None)

    detector_status: str = Field(default="OK", max_length=24)  # OK | UNSUPPORTED | ERROR
    detector_detail: str = Field(default="")

    started_at: datetime = Field(default_factory=utcnow)
    last_heartbeat_at: datetime | None = Field(default=None)
    ended_at: datetime | None = Field(default=None)

    client_mono_ms: int = Field(default=0)
    server_presence_ms: int = Field(default=0)
    violation_count: int = Field(default=0)
    warn_count: int = Field(default=0)
    chain_head_hash: str = Field(default="0" * 64, max_length=64)
    chain_seq: int = Field(default=0)
    chain_tampered: bool = Field(default=False)
    active_violations_json: str = Field(default="[]")


class PresenceIntervalRecord(SQLModel, table=True):
    __tablename__ = "presence_intervals"
    __table_args__ = (UniqueConstraint("session_id", "interval_id", name="uq_session_interval"),)

    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(index=True, max_length=64)
    interval_id: str = Field(max_length=64)
    started_at: str = Field(max_length=64)
    ended_at: str | None = Field(default=None, max_length=64)
    mono_duration_ms: int = Field(default=0)
    reason: str = Field(default="active", max_length=32)


class HeartbeatRecord(SQLModel, table=True):
    __tablename__ = "heartbeats"

    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(index=True, max_length=64)
    received_at: datetime = Field(default_factory=utcnow, index=True)
    client_mono_ms: int = Field(default=0)
    detector_status: str = Field(default="OK", max_length=24)
    visible_count: int = Field(default=0)
    violation_count: int = Field(default=0)
    chain_head_hash: str = Field(default="0" * 64, max_length=64)
    chain_seq: int = Field(default=0)


class AuditEventRecord(SQLModel, table=True):
    __tablename__ = "audit_events"
    __table_args__ = (UniqueConstraint("session_id", "seq", name="uq_session_audit_seq"),)

    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(index=True, max_length=64)
    seq: int
    prev_hash: str = Field(max_length=64)
    entry_hash: str = Field(max_length=64)
    event_type: str = Field(max_length=64)
    occurred_at: str = Field(max_length=64)
    mono_ms: int = Field(default=0)
    detail_json: str = Field(default="{}")


class ScreenshotRecord(SQLModel, table=True):
    __tablename__ = "screenshots"

    id: int | None = Field(default=None, primary_key=True)
    screenshot_id: str = Field(unique=True, index=True, max_length=64)
    session_id: str = Field(index=True, max_length=64)
    captured_at: str = Field(max_length=64)
    sha256: str = Field(max_length=64)
    bytes_length: int
    content_type: str = Field(default="image/jpeg", max_length=64)
    storage_path: str = Field(max_length=512)
    uploaded_at: datetime = Field(default_factory=utcnow)


class OfflineReportRecord(SQLModel, table=True):
    __tablename__ = "offline_reports"

    id: int | None = Field(default=None, primary_key=True)
    contest_slug: str = Field(index=True, max_length=64)
    session_id: str = Field(index=True, max_length=64)
    student_id: str = Field(index=True, max_length=32)
    display_name: str = Field(default="", max_length=64)
    team_code: str = Field(default="", max_length=32)
    mode: str = Field(default="standalone", max_length=16)
    valid: bool = Field(default=False)
    policy_valid: bool = Field(default=False)
    chain_valid: bool = Field(default=False)
    errors_json: str = Field(default="[]")
    entry_count: int = Field(default=0)
    violation_count: int = Field(default=0)
    total_client_mono_ms: int = Field(default=0)
    head_hash: str = Field(default="", max_length=64)
    uploaded_at: datetime = Field(default_factory=utcnow)
    report_json: str
