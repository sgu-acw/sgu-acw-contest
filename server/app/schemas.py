"""API 请求与响应 Schema。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class ScreenshotPolicyIn(BaseModel):
    enabled: bool = False
    interval_sec: int = Field(default=180, ge=15, le=3600)
    jitter_sec: int = Field(default=30, ge=0, le=300)
    max_width: int = Field(default=1280, ge=320, le=3840)
    quality: int = Field(default=60, ge=10, le=100)


class UrlAllowRuleIn(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    path_prefixes: list[str] = Field(default_factory=lambda: ["/"])


class BrowserPolicyIn(BaseModel):
    contest_url: str = Field(
        default="https://ac.nowcoder.com/acm/contest/vip-index", max_length=512
    )
    navigation_allowlist: list[UrlAllowRuleIn] | None = None
    auth_allowlist: list[UrlAllowRuleIn] | None = None
    resource_allowlist_hosts: list[str] | None = None


class ForbiddenAppRuleIn(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=128)
    process_patterns: list[str] = Field(default_factory=list)
    title_patterns: list[str] = Field(default_factory=list)
    severity: Literal["warn", "violation"] = "violation"


class ContestCreate(BaseModel):
    slug: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]{1,63}$")
    title: str = Field(min_length=1, max_length=128)
    contest_password: str = Field(default="", max_length=128)
    start_at: datetime
    end_at: datetime
    mode: Literal["assisted", "standalone"] = "assisted"
    fallback: Literal["pin", "open"] = "pin"
    api_base_url: str = Field(default="http://127.0.0.1:8095", max_length=256)
    contest_url: str = Field(
        default="https://ac.nowcoder.com/acm/contest/vip-index", max_length=512
    )
    browser: BrowserPolicyIn | None = None
    heartbeat_interval_sec: int = Field(default=15, ge=5, le=300)
    window_scan_interval_sec: int = Field(default=5, ge=2, le=120)
    consent_version: str = Field(default="2026.1", max_length=32)
    consent_text: str | None = None
    allow_precheck_bypass: bool = False
    allow_unregistered_participants: bool = False
    min_client_version: str = Field(default="", max_length=32)
    client_download_url: str = Field(default="", max_length=512)
    screenshot: ScreenshotPolicyIn = Field(default_factory=ScreenshotPolicyIn)
    forbidden_apps: list[ForbiddenAppRuleIn] | None = None
    allowed_apps: list[str] | None = None
    standalone_unlock_pin: str | None = Field(default=None, min_length=4, max_length=32)


class ContestUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=128)
    contest_password: str | None = Field(default=None, max_length=128)
    start_at: datetime | None = None
    end_at: datetime | None = None
    mode: Literal["assisted", "standalone"] | None = None
    fallback: Literal["pin", "open"] | None = None
    api_base_url: str | None = Field(default=None, max_length=256)
    contest_url: str | None = Field(default=None, max_length=512)
    browser: BrowserPolicyIn | None = None
    heartbeat_interval_sec: int | None = Field(default=None, ge=5, le=300)
    window_scan_interval_sec: int | None = Field(default=None, ge=2, le=120)
    consent_version: str | None = Field(default=None, min_length=1, max_length=32)
    consent_text: str | None = None
    allow_precheck_bypass: bool | None = None
    allow_unregistered_participants: bool | None = None
    min_client_version: str | None = Field(default=None, max_length=32)
    client_download_url: str | None = Field(default=None, max_length=512)
    screenshot: ScreenshotPolicyIn | None = None
    forbidden_apps: list[ForbiddenAppRuleIn] | None = None
    allowed_apps: list[str] | None = None
    standalone_unlock_pin: str | None = Field(default=None, min_length=4, max_length=32)


class TeamMemberIn(BaseModel):
    student_id: str = Field(min_length=1, max_length=32)
    display_name: str = Field(min_length=1, max_length=64)


class TeamIn(BaseModel):
    team_code: str = Field(min_length=1, max_length=32)
    team_name: str = Field(min_length=1, max_length=128)
    captain_student_id: str = Field(min_length=1, max_length=32)
    captain_name: str = Field(min_length=1, max_length=64)
    members: list[TeamMemberIn] | None = None


class TeamImportRequest(BaseModel):
    teams: list[TeamIn]


class DevLoginRequest(BaseModel):
    password: str = Field(min_length=1)
    display_name: str = Field(default="现场监考员", max_length=64)


class OAuthExchangeRequest(BaseModel):
    code: str = Field(min_length=1)
    redirect_uri: str = Field(min_length=1)
    code_verifier: str | None = None


class ClientBindRequest(BaseModel):
    contest_slug: str = Field(min_length=2, max_length=64)
    machine_id: str = Field(min_length=4, max_length=128)
    platform: str = Field(default="unknown", max_length=32)
    hostname: str = Field(default="", max_length=128)
    client_version: str = Field(default="", max_length=32)
    resume_session_id: str | None = Field(default=None, max_length=64)
    consent_version: str = Field(min_length=1, max_length=32)
    consent_accepted_at: datetime

    # 生产推荐：经工作坊 OAuth 2.0 + PKCE 换取已核验的队长学号
    oauth_code: str | None = None
    oauth_redirect_uri: str | None = None
    oauth_code_verifier: str | None = None
    oauth_client_id: str | None = None

    # 仅在 allow_dev_client_bind=True 时可用的本地测试直连字段
    dev_student_id: str | None = None
    dev_display_name: str | None = None


class HeartbeatRequest(BaseModel):
    client_mono_ms: int = Field(ge=0)
    detector_status: Literal["OK", "UNSUPPORTED", "ERROR"] = "OK"
    detector_detail: str = ""
    visible_count: int = Field(default=0, ge=0)
    visible_windows: list[dict[str, Any]] = Field(default_factory=list)
    active_violations: list[dict[str, Any]] = Field(default_factory=list)
    current_url: str = Field(default="", max_length=512)
    client_version: str | None = Field(default=None, max_length=32)
    chain_head_hash: str = Field(min_length=64, max_length=64)
    chain_seq: int = Field(ge=0)


class PresenceIntervalIn(BaseModel):
    interval_id: str = Field(min_length=1, max_length=64)
    started_at: str = Field(min_length=1, max_length=64)
    ended_at: str | None = Field(default=None, max_length=64)
    mono_duration_ms: int = Field(ge=0)
    reason: str = Field(default="active", max_length=32)


class AuditEntryIn(BaseModel):
    seq: int = Field(ge=1)
    prev_hash: str = Field(min_length=64, max_length=64)
    payload: dict[str, Any]
    entry_hash: str = Field(min_length=64, max_length=64)


class ClientSyncRequest(BaseModel):
    entries: list[AuditEntryIn] = Field(default_factory=list)
    presence_intervals: list[PresenceIntervalIn] = Field(default_factory=list)


class ScreenshotUploadJsonRequest(BaseModel):
    screenshot_id: str = Field(min_length=1, max_length=64)
    captured_at: str = Field(min_length=1, max_length=64)
    sha256: str = Field(min_length=64, max_length=64)
    content_type: str = Field(default="image/jpeg", max_length=64)
    trigger: Literal["scheduled", "manual"] = "scheduled"
    command_id: str | None = Field(default=None, max_length=64)
    image_b64: str = Field(min_length=1)


class PrecheckExemptionRequest(BaseModel):
    exempted: bool = True


class CallProctorRequest(BaseModel):
    note: str = Field(default="", max_length=200)


class ReportUploadRequest(BaseModel):
    report: dict[str, Any]
    persist: bool = True
