"""校赛竞赛环境管理系统数据模型。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


def as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


DEFAULT_CONTEST_URL = "https://ac.nowcoder.com/acm/contest/vip-index"


def build_default_browser_policy(contest_url: str = DEFAULT_CONTEST_URL) -> dict[str, object]:
    """根据牛客比赛链接生成严格白名单策略（区分导航、登录认证与静态资源）。"""
    clean_url = (contest_url or DEFAULT_CONTEST_URL).strip()
    parsed = urlsplit(clean_url)
    host = (parsed.hostname or "ac.nowcoder.com").lower()
    path = parsed.path or "/acm/contest/"

    # 若配置了具体场次 /acm/contest/<id>，仅放行该场次前缀与提交接口，拦截全站题解/讨论
    ac_prefixes = ["/acm-heavy/", "/login", "/register"]
    if host == "ac.nowcoder.com" and path.startswith("/acm/contest/"):
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 3 and parts[2].isdigit():
            ac_prefixes.insert(0, f"/acm/contest/{parts[2]}")
            ac_prefixes.append("/acm/contest/profile/")
        else:
            ac_prefixes.insert(0, "/acm/contest/")
    else:
        ac_prefixes.insert(0, "/acm/contest/")

    nav_rules: list[dict[str, object]] = [
        {"host": "ac.nowcoder.com", "path_prefixes": ac_prefixes},
        {
            "host": "www.nowcoder.com",
            "path_prefixes": ["/login", "/oauth", "/passport", "/nccommon", "/completeness"],
        },
    ]
    if host not in {"ac.nowcoder.com", "www.nowcoder.com"}:
        nav_rules.insert(
            0, {"host": host, "path_prefixes": [path if path.startswith("/") else "/"]}
        )

    return {
        "contest_url": clean_url,
        "navigation_allowlist": nav_rules,
        "auth_allowlist": [
            {"host": "ac.nowcoder.com", "path_prefixes": ["/login", "/register", "/oauth"]},
            {
                "host": "www.nowcoder.com",
                "path_prefixes": ["/login", "/oauth", "/passport", "/completeness"],
            },
            {"host": "passport.nowcoder.com", "path_prefixes": ["/"]},
            {
                "host": "open.weixin.qq.com",
                "path_prefixes": ["/connect/qrconnect", "/connect/oauth2"],
            },
            {"host": "graph.qq.com", "path_prefixes": ["/oauth2.0/"]},
            {"host": "xui.ptlogin2.qq.com", "path_prefixes": ["/"]},
            {"host": "ssl.ptlogin2.qq.com", "path_prefixes": ["/"]},
        ],
        "resource_allowlist_hosts": [
            "ac.nowcoder.com",
            "www.nowcoder.com",
            "static.nowcoder.com",
            "uploadfiles.nowcoder.com",
            "images.nowcoder.com",
            "cdn.nowcoder.com",
            "passport.nowcoder.com",
            "res.wx.qq.com",
            "open.weixin.qq.com",
            "graph.qq.com",
            "xui.ptlogin2.qq.com",
            "ssl.ptlogin2.qq.com",
            "qzonestyle.gtimg.cn",
            "captcha.gtimg.com",
            "t.captcha.qq.com",
            "cstaticdun.126.net",
            "c.dun.163.com",
            "acstatic-dun.126.net",
            *([] if host in {"ac.nowcoder.com", "www.nowcoder.com"} else [host]),
        ],
    }


DEFAULT_CONSENT_TEXT = (
    "本人确认以本队队长身份参加本次竞赛，已知悉并同意竞赛客户端在比赛期间："
    "（1）持续检测桌面可见窗口状态以维护赛事纪律；"
    "（2）按赛事策略进行桌面画面抓拍与留存；"
    "（3）记录在场时长与运行日志用于赛后核验。"
    "客户端不修改系统设置、不强制关闭本地程序；如遇意外退出或断线，可重新登录恢复原参赛会话。"
)

DEFAULT_FORBIDDEN_APPS: list[dict[str, object]] = [
    {
        "id": "ai-chat",
        "label": "AI 对话与编程助手",
        "process_patterns": [
            "chatgpt",
            "claude",
            "cursor",
            "windsurf",
            "trae",
            "t3 code",
            "t3-code",
            "codex",
            "antigravity",
            "opencode",
            "aider",
            "cline",
            "doubao",
            "kimi",
            "deepseek",
            "yuanbao",
            "qwen",
            "cherry studio",
            "chatbox",
            "lm studio",
            "workbuddy",
            "codebuddy",
            "lingma",
            "comate",
            "marscode",
            "qoder",
            "kiro",
            "copilot",
            "gemini",
            "ollama",
            "monica",
            "perplexity",
        ],
        "title_patterns": [
            "chatgpt",
            "claude",
            "deepseek",
            "kimi",
            "通义千问",
            "qwen",
            "豆包",
            "文心一言",
            "元宝",
            "gemini",
            "copilot",
            "t3 code",
            "cursor",
            "codex",
            "poe",
            "perplexity",
            "grok",
            "workbuddy",
            "codebuddy",
            "通义灵码",
            "lingma",
            "comate",
            "文心快码",
            "marscode",
            "qoder",
            "kiro",
            "monica",
        ],
        "severity": "violation",
    },
    {
        "id": "im-chat",
        "label": "即时通讯与协同软件",
        "process_patterns": [
            "qq",
            "wechat",
            "weixin",
            "tim",
            "telegram",
            "discord",
            "dingtalk",
            "feishu",
            "lark",
            "slack",
        ],
        "title_patterns": [
            "微信",
            "weixin",
            "qq",
            "telegram",
            "discord",
            "钉钉",
            "飞书",
            "feishu",
            "slack",
        ],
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
    contest_password: str = Field(default="", max_length=128)
    start_at: datetime
    end_at: datetime

    mode: str = Field(default="assisted", max_length=16)  # assisted | standalone
    fallback: str = Field(default="pin", max_length=16)  # pin | open
    api_base_url: str = Field(default="http://127.0.0.1:8095", max_length=256)

    heartbeat_interval_sec: int = Field(default=15)
    window_scan_interval_sec: int = Field(default=5)
    consent_version: str = Field(default="2026.1", max_length=32)
    consent_text: str = Field(default=DEFAULT_CONSENT_TEXT)
    allow_precheck_bypass: bool = Field(default=False)
    allow_unregistered_participants: bool = Field(default=False)
    min_client_version: str = Field(default="", max_length=32)
    client_download_url: str = Field(default="", max_length=512)

    screenshot_config_json: str = Field(
        default='{"enabled":false,"interval_sec":180,"jitter_sec":30,"max_width":1280,"quality":60}'
    )
    browser_config_json: str = Field(default="{}")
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
    is_auto_registered: bool = Field(default=False)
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
    precheck_exempted: bool = Field(default=False)
    platform: str = Field(default="unknown", max_length=32)
    hostname: str = Field(default="", max_length=128)
    client_version: str = Field(default="", max_length=32)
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
    visible_windows_json: str = Field(default="[]")
    current_url: str = Field(default="", max_length=512)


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
    trigger: str = Field(default="scheduled", max_length=24)  # scheduled | manual
    storage_path: str = Field(max_length=512)
    uploaded_at: datetime = Field(default_factory=utcnow)


class ClientCommand(SQLModel, table=True):
    """监考后台下发给指定在线参赛机的远程指令（如手动立即截图，带 30 秒时效）。"""

    __tablename__ = "client_commands"

    id: int | None = Field(default=None, primary_key=True)
    command_id: str = Field(unique=True, index=True, max_length=64)
    session_id: str = Field(index=True, max_length=64)
    command_type: str = Field(default="CAPTURE_SCREENSHOT", max_length=48)
    requested_by: str = Field(default="", max_length=64)
    created_at: datetime = Field(default_factory=utcnow)
    expires_at: datetime = Field(default_factory=lambda: utcnow() + timedelta(seconds=30))
    delivered_at: datetime | None = Field(default=None)
    completed_at: datetime | None = Field(default=None)
    result_screenshot_id: str | None = Field(default=None, max_length=64)


class ProctorCallRecord(SQLModel, table=True):
    """参赛客户端向监考台发起的呼叫求助记录。"""

    __tablename__ = "proctor_calls"

    id: int | None = Field(default=None, primary_key=True)
    call_id: str = Field(unique=True, index=True, max_length=64)
    contest_id: int = Field(foreign_key="contests.id", index=True)
    session_id: str = Field(index=True, max_length=64)
    team_code: str = Field(default="", max_length=64)
    team_name: str = Field(default="", max_length=128)
    display_name: str = Field(default="", max_length=64)
    note: str = Field(default="", max_length=200)
    status: str = Field(default="pending", max_length=24, index=True)  # pending | acknowledged
    created_at: datetime = Field(default_factory=utcnow, index=True)
    acknowledged_at: datetime | None = Field(default=None)
    acknowledged_by: str = Field(default="", max_length=64)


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
