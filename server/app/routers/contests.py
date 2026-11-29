"""赛事管理、队伍名单导入与 Ed25519 策略包签发。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlmodel import Session, select

from ..config import get_settings
from ..crypto import generate_ed25519_keypair, hash_unlock_pin, sign_policy_bundle
from ..db import get_session
from ..deps import require_proctor
from ..models import (
    DEFAULT_ALLOWED_APPS,
    DEFAULT_CONSENT_TEXT,
    DEFAULT_FORBIDDEN_APPS,
    AuditEventRecord,
    ClientCommand,
    Contest,
    ContestSession,
    HeartbeatRecord,
    OfflineReportRecord,
    PresenceIntervalRecord,
    ProctorCallRecord,
    ProctorSession,
    ScreenshotRecord,
    Team,
    as_utc,
    build_default_browser_policy,
)
from ..schemas import ContestCreate, ContestUpdate, TeamImportRequest, TeamIn
from ..version import normalize_semver

router = APIRouter(prefix="/api/contests", tags=["contests"])


def _iso_utc(dt: datetime) -> str:
    return as_utc(dt).isoformat().replace("+00:00", "Z")


def _validated_title(title: str) -> str:
    if not title.strip():
        raise HTTPException(status_code=400, detail="请输入比赛名称")
    return title.strip()


def _validated_contest_url(url: str) -> str:
    try:
        parsed = urlsplit(url.strip())
        if parsed.scheme in {"http", "https"} and parsed.hostname:
            return url.strip()
    except ValueError:
        pass
    raise HTTPException(status_code=400, detail="请输入有效的 HTTP 或 HTTPS 比赛地址")


def _validated_api_base_url(url: str) -> str:
    cleaned = url.strip().rstrip("/")
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        parsed = None
    if parsed is None or parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise HTTPException(status_code=400, detail="请输入有效的 HTTP 或 HTTPS 监考服务地址")
    host = parsed.hostname.lower()
    if host == "nowcoder.com" or host.endswith(".nowcoder.com"):
        raise HTTPException(
            status_code=400,
            detail="监考服务地址不能填写牛客网址，请将牛客链接填写至「牛客比赛地址」",
        )
    return cleaned


def _validated_min_client_version(raw: str) -> str:
    cleaned = raw.strip()
    if not cleaned:
        return ""
    normalized = normalize_semver(cleaned)
    if normalized is None:
        raise HTTPException(
            status_code=400,
            detail="最低客户端版本格式无效，请填写如 0.2.5 的语义化版本号",
        )
    return normalized


def _validated_download_url(raw: str) -> str:
    cleaned = raw.strip()
    if not cleaned:
        return ""
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        parsed = None
    if parsed is None or parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise HTTPException(
            status_code=400, detail="请输入有效的 HTTP 或 HTTPS 客户端下载链接"
        )
    return cleaned


def _resolved_browser_policy(contest: Contest) -> dict[str, Any]:
    raw = json.loads(contest.browser_config_json or "{}")
    policy = (
        raw
        if isinstance(raw, dict) and raw.get("contest_url")
        else build_default_browser_policy()
    )
    for field in ("navigation_allowlist", "auth_allowlist"):
        rules = policy.get(field, [])
        nowcoder_rule = next(
            (rule for rule in rules if rule.get("host") == "www.nowcoder.com"),
            None,
        )
        if nowcoder_rule is None:
            rules.append({"host": "www.nowcoder.com", "path_prefixes": ["/completeness"]})
        else:
            prefixes = nowcoder_rule.setdefault("path_prefixes", [])
            if "/completeness" not in prefixes:
                prefixes.append("/completeness")
        policy[field] = rules
    return policy


def build_signed_policy(contest: Contest) -> dict[str, Any]:
    policy: dict[str, Any] = {
        "contest_id": contest.slug,
        "title": contest.title,
        "start_at": _iso_utc(contest.start_at),
        "end_at": _iso_utc(contest.end_at),
        "heartbeat_interval_sec": contest.heartbeat_interval_sec,
        "window_scan_interval_sec": contest.window_scan_interval_sec,
        "consent_version": contest.consent_version,
        "consent_text": contest.consent_text,
        "allow_precheck_bypass": bool(contest.allow_precheck_bypass),
        "allow_unregistered_participants": bool(contest.allow_unregistered_participants),
        "min_client_version": contest.min_client_version,
        "client_download_url": contest.client_download_url,
        "has_contest_password": bool(contest.contest_password),
        "browser": _resolved_browser_policy(contest),
        "screenshot": json.loads(contest.screenshot_config_json),
        "server_policy": {
            "mode": contest.mode,
            "fallback": contest.fallback,
            "api_base_url": contest.api_base_url,
            "standalone_unlock_hash": contest.standalone_unlock_hash,
        },
        "forbidden_apps": json.loads(contest.forbidden_apps_json),
        "allowed_apps": json.loads(contest.allowed_apps_json),
    }
    return sign_policy_bundle(policy, contest.ed25519_private_pem, contest.ed25519_public_pem)


def _serialize_contest(contest: Contest, db: Session) -> dict[str, Any]:
    team_count = int(
        db.exec(select(func.count()).select_from(Team).where(Team.contest_id == contest.id)).one()
    )
    session_count = int(
        db.exec(
            select(func.count())
            .select_from(ContestSession)
            .where(ContestSession.contest_id == contest.id)
        ).one()
    )
    browser = _resolved_browser_policy(contest)
    return {
        "id": contest.id,
        "slug": contest.slug,
        "title": contest.title,
        "contest_password": contest.contest_password,
        "start_at": _iso_utc(contest.start_at),
        "end_at": _iso_utc(contest.end_at),
        "mode": contest.mode,
        "fallback": contest.fallback,
        "api_base_url": contest.api_base_url,
        "contest_url": browser.get("contest_url", ""),
        "browser": browser,
        "heartbeat_interval_sec": contest.heartbeat_interval_sec,
        "window_scan_interval_sec": contest.window_scan_interval_sec,
        "consent_version": contest.consent_version,
        "consent_text": contest.consent_text,
        "allow_precheck_bypass": bool(contest.allow_precheck_bypass),
        "allow_unregistered_participants": bool(contest.allow_unregistered_participants),
        "min_client_version": contest.min_client_version,
        "client_download_url": contest.client_download_url,
        "has_unlock_pin": bool(contest.standalone_unlock_hash),
        "public_key_pem": contest.ed25519_public_pem,
        "screenshot": json.loads(contest.screenshot_config_json),
        "forbidden_apps": json.loads(contest.forbidden_apps_json),
        "allowed_apps": json.loads(contest.allowed_apps_json),
        "team_count": team_count,
        "session_count": session_count,
        "created_at": _iso_utc(contest.created_at),
    }


@router.get("/public")
def list_public_contests(db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    """公开赛事列表：供参赛客户端启动时自动发现可选比赛，只返回标题、起止时间与状态。"""
    now = datetime.now(UTC)
    rows = db.exec(select(Contest).where(Contest.end_at > now)).all()
    items = [
        {
            "slug": contest.slug,
            "title": contest.title,
            "start_at": _iso_utc(contest.start_at),
            "end_at": _iso_utc(contest.end_at),
            "mode": contest.mode,
            "phase": "upcoming" if now < as_utc(contest.start_at) else "running",
            "min_client_version": contest.min_client_version,
            "client_download_url": contest.client_download_url,
        }
        for contest in rows
    ]
    items.sort(key=lambda item: (item["phase"] != "running", item["start_at"]))
    return items


@router.get("")
def list_contests(
    _proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    rows = list(db.exec(select(Contest).order_by(Contest.created_at.desc())).all())  # type: ignore[attr-defined]
    return [_serialize_contest(c, db) for c in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_contest(
    payload: ContestCreate,
    _proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> dict[str, Any]:
    start_at, end_at = as_utc(payload.start_at), as_utc(payload.end_at)
    if end_at <= start_at:
        raise HTTPException(status_code=400, detail="结束时间必须晚于开始时间")
    if db.exec(select(Contest).where(Contest.slug == payload.slug)).first() is not None:
        raise HTTPException(status_code=409, detail="赛事标识 slug 已存在")

    pub_pem, priv_pem = generate_ed25519_keypair()
    unlock_hash = (
        hash_unlock_pin(payload.standalone_unlock_pin) if payload.standalone_unlock_pin else None
    )
    forbidden = (
        [r.model_dump() for r in payload.forbidden_apps]
        if payload.forbidden_apps is not None
        else DEFAULT_FORBIDDEN_APPS
    )
    allowed = payload.allowed_apps if payload.allowed_apps is not None else DEFAULT_ALLOWED_APPS

    contest_url = payload.browser.contest_url if payload.browser else payload.contest_url
    browser_policy = build_default_browser_policy(_validated_contest_url(contest_url))
    if payload.browser:
        if payload.browser.navigation_allowlist is not None:
            browser_policy["navigation_allowlist"] = [
                r.model_dump() for r in payload.browser.navigation_allowlist
            ]
        if payload.browser.auth_allowlist is not None:
            browser_policy["auth_allowlist"] = [
                r.model_dump() for r in payload.browser.auth_allowlist
            ]
        if payload.browser.resource_allowlist_hosts is not None:
            browser_policy["resource_allowlist_hosts"] = payload.browser.resource_allowlist_hosts

    contest = Contest(
        slug=payload.slug,
        title=_validated_title(payload.title),
        contest_password=payload.contest_password,
        start_at=start_at,
        end_at=end_at,
        mode=payload.mode,
        fallback=payload.fallback,
        api_base_url=_validated_api_base_url(payload.api_base_url),
        heartbeat_interval_sec=payload.heartbeat_interval_sec,
        window_scan_interval_sec=payload.window_scan_interval_sec,
        consent_version=payload.consent_version,
        consent_text=(payload.consent_text or DEFAULT_CONSENT_TEXT).strip(),
        allow_precheck_bypass=payload.allow_precheck_bypass,
        allow_unregistered_participants=payload.allow_unregistered_participants,
        min_client_version=_validated_min_client_version(payload.min_client_version),
        client_download_url=_validated_download_url(payload.client_download_url),
        screenshot_config_json=json.dumps(payload.screenshot.model_dump(), ensure_ascii=False),
        browser_config_json=json.dumps(browser_policy, ensure_ascii=False),
        forbidden_apps_json=json.dumps(forbidden, ensure_ascii=False),
        allowed_apps_json=json.dumps(allowed, ensure_ascii=False),
        ed25519_public_pem=pub_pem,
        ed25519_private_pem=priv_pem,
        standalone_unlock_hash=unlock_hash,
    )
    db.add(contest)
    db.commit()
    db.refresh(contest)
    return _serialize_contest(contest, db)


@router.patch("/{slug}")
def update_contest(
    slug: str,
    payload: ContestUpdate,
    _proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> dict[str, Any]:
    contest = db.exec(select(Contest).where(Contest.slug == slug)).first()
    if contest is None:
        raise HTTPException(status_code=404, detail="赛事不存在")
    if payload.start_at is not None or payload.end_at is not None:
        start_at = as_utc(payload.start_at or contest.start_at)
        end_at = as_utc(payload.end_at or contest.end_at)
        if end_at <= start_at:
            raise HTTPException(status_code=400, detail="结束时间必须晚于开始时间")
        if payload.start_at is not None:
            contest.start_at = start_at
        if payload.end_at is not None:
            contest.end_at = end_at
    if payload.title is not None:
        contest.title = _validated_title(payload.title)
    if payload.contest_password is not None:
        contest.contest_password = payload.contest_password
    if payload.mode is not None:
        contest.mode = payload.mode
    if payload.fallback is not None:
        contest.fallback = payload.fallback
    if payload.api_base_url is not None:
        contest.api_base_url = _validated_api_base_url(payload.api_base_url)
    if payload.contest_url is not None or payload.browser is not None:
        current = _resolved_browser_policy(contest)
        current_defaults = build_default_browser_policy(current["contest_url"])
        next_url = (
            payload.browser.contest_url
            if payload.browser
            else payload.contest_url
            if payload.contest_url is not None
            else current["contest_url"]
        )
        bp = build_default_browser_policy(_validated_contest_url(next_url))
        for field in ("navigation_allowlist", "auth_allowlist", "resource_allowlist_hosts"):
            if field in current and current[field] != current_defaults[field]:
                bp[field] = current[field]
            rules = getattr(payload.browser, field, None)
            if rules is not None:
                bp[field] = (
                    rules
                    if field == "resource_allowlist_hosts"
                    else [rule.model_dump() for rule in rules]
                )
        contest.browser_config_json = json.dumps(bp, ensure_ascii=False)
    if payload.heartbeat_interval_sec is not None:
        contest.heartbeat_interval_sec = payload.heartbeat_interval_sec
    if payload.window_scan_interval_sec is not None:
        contest.window_scan_interval_sec = payload.window_scan_interval_sec
    if payload.consent_version is not None:
        contest.consent_version = payload.consent_version.strip()
    if payload.consent_text is not None and payload.consent_text.strip():
        contest.consent_text = payload.consent_text.strip()
    if payload.allow_precheck_bypass is not None:
        contest.allow_precheck_bypass = payload.allow_precheck_bypass
    if payload.allow_unregistered_participants is not None:
        contest.allow_unregistered_participants = payload.allow_unregistered_participants
    if payload.min_client_version is not None:
        contest.min_client_version = _validated_min_client_version(payload.min_client_version)
    if payload.client_download_url is not None:
        contest.client_download_url = _validated_download_url(payload.client_download_url)
    if payload.screenshot is not None:
        screenshot = json.loads(contest.screenshot_config_json)
        screenshot.update(payload.screenshot.model_dump(exclude_unset=True))
        contest.screenshot_config_json = json.dumps(screenshot, ensure_ascii=False)
    if payload.forbidden_apps is not None:
        contest.forbidden_apps_json = json.dumps(
            [r.model_dump() for r in payload.forbidden_apps], ensure_ascii=False
        )
    if payload.allowed_apps is not None:
        contest.allowed_apps_json = json.dumps(payload.allowed_apps, ensure_ascii=False)
    if payload.standalone_unlock_pin is not None:
        contest.standalone_unlock_hash = hash_unlock_pin(payload.standalone_unlock_pin)

    db.add(contest)
    db.commit()
    db.refresh(contest)
    return _serialize_contest(contest, db)


def _delete_session_children(db: Session, session_ids: list[str]) -> list[Path]:
    """清理指定会话关联的子记录，返回待删除的截图文件路径。"""
    if not session_ids:
        return []
    shot_paths: list[Path] = []
    for shot in db.exec(
        select(ScreenshotRecord).where(
            ScreenshotRecord.session_id.in_(session_ids)  # type: ignore[attr-defined]
        )
    ).all():
        shot_paths.append(Path(shot.storage_path))
        db.delete(shot)
    for model in (
        AuditEventRecord,
        HeartbeatRecord,
        PresenceIntervalRecord,
        ClientCommand,
        ProctorCallRecord,
    ):
        rows = db.exec(
            select(model).where(model.session_id.in_(session_ids))  # type: ignore[attr-defined]
        ).all()
        for row in rows:
            db.delete(row)
    return shot_paths


def _cleanup_screenshot_files(paths: list[Path]) -> None:
    storage_root = get_settings().storage_path
    for path in paths:
        try:
            resolved = path.resolve()
            if resolved.is_relative_to(storage_root) and resolved.is_file():
                resolved.unlink()
        except OSError:
            pass


@router.delete("/{slug}")
def delete_contest(
    slug: str,
    _proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> dict[str, Any]:
    """删除赛事及其所有关联队伍、会话、截图与离线凭证记录。"""
    contest = db.exec(select(Contest).where(Contest.slug == slug)).first()
    if contest is None:
        raise HTTPException(status_code=404, detail="赛事不存在")
    assert contest.id is not None

    sessions = list(
        db.exec(select(ContestSession).where(ContestSession.contest_id == contest.id)).all()
    )
    shot_paths = _delete_session_children(db, [s.session_id for s in sessions])
    for call in db.exec(
        select(ProctorCallRecord).where(ProctorCallRecord.contest_id == contest.id)
    ).all():
        db.delete(call)
    for sess in sessions:
        db.delete(sess)
    for team in db.exec(select(Team).where(Team.contest_id == contest.id)).all():
        db.delete(team)
    for report in db.exec(
        select(OfflineReportRecord).where(OfflineReportRecord.contest_slug == contest.slug)
    ).all():
        db.delete(report)
    db.delete(contest)
    db.commit()
    _cleanup_screenshot_files(shot_paths)
    return {"ok": True, "slug": slug}


@router.get("/{slug}/policy")
def get_signed_policy(slug: str, db: Session = Depends(get_session)) -> dict[str, Any]:
    """公开拉取 Ed25519 签名的赛事策略包（客户端启动在线拉取，或监考赛前导出供离线分发）。"""
    contest = db.exec(select(Contest).where(Contest.slug == slug)).first()
    if contest is None:
        raise HTTPException(status_code=404, detail="赛事不存在")
    return build_signed_policy(contest)


def _serialize_team(team: Team, bound_team_ids: set[int]) -> dict[str, Any]:
    return {
        "id": team.id,
        "team_code": team.team_code,
        "team_name": team.team_name,
        "captain_student_id": team.captain_student_id,
        "captain_name": team.captain_name,
        "members": json.loads(team.members_json),
        "is_auto_registered": bool(team.is_auto_registered),
        "has_session": bool(team.id in bound_team_ids),
    }


@router.get("/{slug}/teams")
def list_teams(
    slug: str,
    _proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    contest = db.exec(select(Contest).where(Contest.slug == slug)).first()
    if contest is None:
        raise HTTPException(status_code=404, detail="赛事不存在")
    rows = list(
        db.exec(
            select(Team).where(Team.contest_id == contest.id).order_by(Team.team_code)  # type: ignore[arg-type]
        ).all()
    )
    bound_team_ids = {
        s.team_id
        for s in db.exec(
            select(ContestSession).where(ContestSession.contest_id == contest.id)
        ).all()
    }
    return [_serialize_team(t, bound_team_ids) for t in rows]


@router.post("/{slug}/teams", status_code=status.HTTP_201_CREATED)
def create_team(
    slug: str,
    payload: TeamIn,
    _proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> dict[str, Any]:
    """新增单支参赛队伍。"""
    contest = db.exec(select(Contest).where(Contest.slug == slug)).first()
    if contest is None:
        raise HTTPException(status_code=404, detail="赛事不存在")
    assert contest.id is not None

    team_code = payload.team_code.strip()
    team_name = payload.team_name.strip()
    captain_sid = payload.captain_student_id.strip()
    captain_name = payload.captain_name.strip()
    if not team_code or not team_name or not captain_sid or not captain_name:
        raise HTTPException(status_code=400, detail="请完整填写队号、队名、队长学号与队长姓名")

    if db.exec(
        select(Team).where(Team.contest_id == contest.id, Team.team_code == team_code)
    ).first() is not None:
        raise HTTPException(status_code=409, detail=f"队号「{team_code}」已存在")
    if db.exec(
        select(Team).where(Team.contest_id == contest.id, Team.captain_student_id == captain_sid)
    ).first() is not None:
        raise HTTPException(status_code=409, detail=f"队长学号「{captain_sid}」已存在于本场名单")

    members_json = json.dumps([m.model_dump() for m in payload.members or []], ensure_ascii=False)
    team = Team(
        contest_id=contest.id,
        team_code=team_code,
        team_name=payload.team_name.strip(),
        captain_student_id=captain_sid,
        captain_name=payload.captain_name.strip(),
        members_json=members_json,
        is_auto_registered=False,
    )
    db.add(team)
    db.commit()
    db.refresh(team)
    return _serialize_team(team, set())


@router.patch("/{slug}/teams/{team_id}")
def update_team(
    slug: str,
    team_id: int,
    payload: TeamIn,
    _proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> dict[str, Any]:
    """更新单支参赛队伍与成员信息。"""
    contest = db.exec(select(Contest).where(Contest.slug == slug)).first()
    if contest is None:
        raise HTTPException(status_code=404, detail="赛事不存在")
    team = db.exec(
        select(Team).where(Team.contest_id == contest.id, Team.id == team_id)
    ).first()
    if team is None:
        raise HTTPException(status_code=404, detail="队伍不存在")

    team_code = payload.team_code.strip()
    team_name = payload.team_name.strip()
    captain_sid = payload.captain_student_id.strip()
    captain_name = payload.captain_name.strip()
    if not team_code or not team_name or not captain_sid or not captain_name:
        raise HTTPException(status_code=400, detail="请完整填写队号、队名、队长学号与队长姓名")

    dup_code = db.exec(
        select(Team).where(
            Team.contest_id == contest.id,
            Team.team_code == team_code,
            Team.id != team_id,
        )
    ).first()
    if dup_code is not None:
        raise HTTPException(status_code=409, detail=f"队号「{team_code}」已被其他队伍占用")

    dup_captain = db.exec(
        select(Team).where(
            Team.contest_id == contest.id,
            Team.captain_student_id == captain_sid,
            Team.id != team_id,
        )
    ).first()
    if dup_captain is not None:
        raise HTTPException(status_code=409, detail=f"队长学号「{captain_sid}」已被其他队伍占用")

    team.team_code = team_code
    team.team_name = payload.team_name.strip()
    team.captain_student_id = captain_sid
    team.captain_name = payload.captain_name.strip()
    if payload.members is not None:
        team.members_json = json.dumps(
            [m.model_dump() for m in payload.members], ensure_ascii=False
        )
    team.is_auto_registered = False
    db.add(team)
    db.commit()
    db.refresh(team)
    has_sess = (
        db.exec(
            select(ContestSession).where(
                ContestSession.contest_id == contest.id,
                ContestSession.team_id == team.id,
            )
        ).first()
        is not None
    )
    return _serialize_team(team, {team.id} if has_sess and team.id is not None else set())


@router.delete("/{slug}/teams/{team_id}")
def delete_team(
    slug: str,
    team_id: int,
    force: bool = Query(default=False),
    _proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> dict[str, Any]:
    """删除单支参赛队伍；若已存在参赛会话需传入 force=true 一并清理。"""
    contest = db.exec(select(Contest).where(Contest.slug == slug)).first()
    if contest is None:
        raise HTTPException(status_code=404, detail="赛事不存在")
    team = db.exec(
        select(Team).where(Team.contest_id == contest.id, Team.id == team_id)
    ).first()
    if team is None:
        raise HTTPException(status_code=404, detail="队伍不存在")

    sessions = list(
        db.exec(
            select(ContestSession).where(
                ContestSession.contest_id == contest.id,
                ContestSession.team_id == team.id,
            )
        ).all()
    )
    if sessions and not force:
        raise HTTPException(
            status_code=409,
            detail="该队伍已有绑定会话记录，请确认强制删除以一并清理会话数据",
        )
    shot_paths = _delete_session_children(db, [s.session_id for s in sessions])
    for sess in sessions:
        db.delete(sess)
    db.delete(team)
    db.commit()
    _cleanup_screenshot_files(shot_paths)
    return {"ok": True, "team_id": team_id}


@router.post("/{slug}/teams/import")
def import_teams(
    slug: str,
    payload: TeamImportRequest,
    _proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> dict[str, Any]:
    """批量导入/更新参赛队伍与队长学号名单。"""
    contest = db.exec(select(Contest).where(Contest.slug == slug)).first()
    if contest is None:
        raise HTTPException(status_code=404, detail="赛事不存在")
    assert contest.id is not None

    created = 0
    updated = 0
    for item in payload.teams:
        team_code = item.team_code.strip()
        captain_sid = item.captain_student_id.strip()
        existing = db.exec(
            select(Team).where(Team.contest_id == contest.id, Team.team_code == team_code)
        ).first()
        members_json = json.dumps([m.model_dump() for m in item.members or []], ensure_ascii=False)
        if existing is not None:
            existing.team_name = item.team_name.strip()
            existing.captain_student_id = captain_sid
            existing.captain_name = item.captain_name.strip()
            if item.members is not None:
                existing.members_json = members_json
            db.add(existing)
            updated += 1
        else:
            db.add(
                Team(
                    contest_id=contest.id,
                    team_code=team_code,
                    team_name=item.team_name.strip(),
                    captain_student_id=captain_sid,
                    captain_name=item.captain_name.strip(),
                    members_json=members_json,
                )
            )
            created += 1

    db.commit()
    return {"created": created, "updated": updated, "total": created + updated}
