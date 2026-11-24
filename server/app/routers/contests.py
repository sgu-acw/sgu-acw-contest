"""赛事管理、队伍名单导入与 Ed25519 策略包签发。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlmodel import Session, select

from ..crypto import generate_ed25519_keypair, hash_unlock_pin, sign_policy_bundle
from ..db import get_session
from ..deps import require_proctor
from ..models import (
    DEFAULT_ALLOWED_APPS,
    DEFAULT_CONSENT_TEXT,
    DEFAULT_FORBIDDEN_APPS,
    Contest,
    ContestSession,
    ProctorSession,
    Team,
    build_default_browser_policy,
)
from ..schemas import ContestCreate, ContestUpdate, TeamImportRequest

router = APIRouter(prefix="/api/contests", tags=["contests"])


def _iso_utc(dt: datetime) -> str:
    aware = dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return aware.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _resolved_browser_policy(contest: Contest) -> dict[str, Any]:
    raw = json.loads(contest.browser_config_json or "{}")
    if isinstance(raw, dict) and raw.get("contest_url"):
        return raw
    return build_default_browser_policy()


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
        "allow_precheck_bypass": bool(contest.allow_precheck_bypass),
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
    rows = list(db.exec(select(Contest).order_by(Contest.start_at.desc())).all())  # type: ignore[attr-defined]
    items: list[dict[str, Any]] = []
    for c in rows:
        start = c.start_at if c.start_at.tzinfo is not None else c.start_at.replace(tzinfo=UTC)
        end = c.end_at if c.end_at.tzinfo is not None else c.end_at.replace(tzinfo=UTC)
        if now < start:
            phase = "upcoming"
        elif now <= end:
            phase = "running"
        else:
            phase = "ended"
        items.append(
            {
                "slug": c.slug,
                "title": c.title,
                "start_at": _iso_utc(start),
                "end_at": _iso_utc(end),
                "mode": c.mode,
                "phase": phase,
            }
        )
    # 正在进行的排最前，其次即将开始，已结束放后面
    rank = {"running": 0, "upcoming": 1, "ended": 2}
    items.sort(key=lambda item: (rank.get(item["phase"], 9), item["start_at"]))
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
    if payload.end_at <= payload.start_at:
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

    browser_policy = build_default_browser_policy(
        payload.browser.contest_url if payload.browser else payload.contest_url
    )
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
        title=payload.title.strip(),
        start_at=payload.start_at,
        end_at=payload.end_at,
        mode=payload.mode,
        fallback=payload.fallback,
        api_base_url=payload.api_base_url.strip().rstrip("/"),
        heartbeat_interval_sec=payload.heartbeat_interval_sec,
        window_scan_interval_sec=payload.window_scan_interval_sec,
        consent_version=payload.consent_version,
        consent_text=(payload.consent_text or DEFAULT_CONSENT_TEXT).strip(),
        allow_precheck_bypass=payload.allow_precheck_bypass,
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
    if payload.title is not None:
        contest.title = payload.title.strip()
    if payload.start_at is not None:
        contest.start_at = payload.start_at
    if payload.end_at is not None:
        contest.end_at = payload.end_at
    if payload.mode is not None:
        contest.mode = payload.mode
    if payload.fallback is not None:
        contest.fallback = payload.fallback
    if payload.api_base_url is not None:
        contest.api_base_url = payload.api_base_url.strip().rstrip("/")
    if payload.contest_url is not None or payload.browser is not None:
        next_url = (
            payload.browser.contest_url
            if payload.browser is not None
            else (payload.contest_url or _resolved_browser_policy(contest).get("contest_url", ""))
        )
        bp = build_default_browser_policy(str(next_url))
        if payload.browser is not None:
            if payload.browser.navigation_allowlist is not None:
                bp["navigation_allowlist"] = [
                    r.model_dump() for r in payload.browser.navigation_allowlist
                ]
            if payload.browser.auth_allowlist is not None:
                bp["auth_allowlist"] = [r.model_dump() for r in payload.browser.auth_allowlist]
            if payload.browser.resource_allowlist_hosts is not None:
                bp["resource_allowlist_hosts"] = payload.browser.resource_allowlist_hosts
        contest.browser_config_json = json.dumps(bp, ensure_ascii=False)
    if payload.heartbeat_interval_sec is not None:
        contest.heartbeat_interval_sec = payload.heartbeat_interval_sec
    if payload.window_scan_interval_sec is not None:
        contest.window_scan_interval_sec = payload.window_scan_interval_sec
    if payload.allow_precheck_bypass is not None:
        contest.allow_precheck_bypass = payload.allow_precheck_bypass
    if payload.screenshot is not None:
        contest.screenshot_config_json = json.dumps(
            payload.screenshot.model_dump(), ensure_ascii=False
        )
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


@router.get("/{slug}/policy")
def get_signed_policy(slug: str, db: Session = Depends(get_session)) -> dict[str, Any]:
    """公开拉取 Ed25519 签名的赛事策略包（客户端启动在线拉取，或监考赛前导出供离线分发）。"""
    contest = db.exec(select(Contest).where(Contest.slug == slug)).first()
    if contest is None:
        raise HTTPException(status_code=404, detail="赛事不存在")
    return build_signed_policy(contest)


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
    return [
        {
            "id": t.id,
            "team_code": t.team_code,
            "team_name": t.team_name,
            "captain_student_id": t.captain_student_id,
            "captain_name": t.captain_name,
            "members": json.loads(t.members_json),
        }
        for t in rows
    ]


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
        members_json = json.dumps([m.model_dump() for m in item.members], ensure_ascii=False)
        if existing is not None:
            existing.team_name = item.team_name.strip()
            existing.captain_student_id = captain_sid
            existing.captain_name = item.captain_name.strip()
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
