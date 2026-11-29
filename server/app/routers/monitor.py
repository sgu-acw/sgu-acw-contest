"""监考管理看板查询与处置接口。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlmodel import Session, select

from ..db import get_session
from ..deps import require_proctor
from ..models import (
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
    utcnow,
)
from ..schemas import PrecheckExemptionRequest, ReportUploadRequest
from .client import evaluate_and_optionally_store_report

router = APIRouter(prefix="/api/monitor", tags=["monitor"])


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _iso_utc(dt: datetime | None) -> str | None:
    aware = _as_utc(dt)
    return aware.astimezone(UTC).isoformat().replace("+00:00", "Z") if aware else None


@router.get("/contests/{slug}/overview")
def contest_overview(
    slug: str,
    _proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> dict:
    """返回实时监考总览：队伍、双轨在场时长、在线状态、可见窗口告警与截图数量。"""
    contest = db.exec(select(Contest).where(Contest.slug == slug)).first()
    if contest is None:
        raise HTTPException(status_code=404, detail="赛事不存在")
    assert contest.id is not None

    teams = list(
        db.exec(
            select(Team).where(Team.contest_id == contest.id).order_by(Team.team_code)  # type: ignore[arg-type]
        ).all()
    )
    sessions = list(
        db.exec(select(ContestSession).where(ContestSession.contest_id == contest.id)).all()
    )
    sess_by_team = {s.team_id: s for s in sessions}

    shot_counts: dict[str, int] = {}
    if sessions:
        sids = [s.session_id for s in sessions]
        rows = db.exec(
            select(ScreenshotRecord.session_id, func.count())
            .where(ScreenshotRecord.session_id.in_(sids))  # type: ignore[attr-defined]
            .group_by(ScreenshotRecord.session_id)
        ).all()
        shot_counts = {str(sid): int(cnt) for sid, cnt in rows}

    pending_call_rows = list(
        db.exec(
            select(ProctorCallRecord)
            .where(
                ProctorCallRecord.contest_id == contest.id,
                ProctorCallRecord.status == "pending",
            )
            .order_by(ProctorCallRecord.id.desc())  # type: ignore[union-attr]
        ).all()
    )
    pending_calls_payload = [
        {
            "call_id": call.call_id,
            "session_id": call.session_id,
            "team_code": call.team_code,
            "team_name": call.team_name,
            "display_name": call.display_name,
            "note": call.note,
            "created_at": _iso_utc(call.created_at),
        }
        for call in pending_call_rows
    ]
    pending_call_by_session: dict[str, dict] = {}
    for call_item in pending_calls_payload:
        pending_call_by_session.setdefault(call_item["session_id"], call_item)

    now = utcnow()
    stale_after_sec = max(contest.heartbeat_interval_sec * 3, 30)

    entries = []
    counts = {
        "total_teams": len(teams),
        "online": 0,
        "stale": 0,
        "exited": 0,
        "unbound": 0,
        "with_violations": 0,
        "pending_calls": len(pending_calls_payload),
    }

    for team in teams:
        sess = sess_by_team.get(team.id or -1)
        if sess is None:
            counts["unbound"] += 1
            entries.append(
                {
                    "team_code": team.team_code,
                    "team_name": team.team_name,
                    "captain_student_id": team.captain_student_id,
                    "captain_name": team.captain_name,
                    "is_auto_registered": bool(team.is_auto_registered),
                    "online_state": "unbound",
                    "session": None,
                }
            )
            continue

        last_hb = _as_utc(sess.last_heartbeat_at)
        if sess.status == "exited":
            state = "exited"
            counts["exited"] += 1
        elif last_hb is None or (now - last_hb).total_seconds() > stale_after_sec:
            state = "stale"
            counts["stale"] += 1
        else:
            state = "online"
            counts["online"] += 1

        active_violations = json.loads(sess.active_violations_json or "[]")
        visible_windows = json.loads(sess.visible_windows_json or "[]")
        seen_procs: list[str] = []
        for w in visible_windows:
            if isinstance(w, dict):
                pname = str(w.get("process_name") or "").strip()
                if pname and pname not in seen_procs:
                    seen_procs.append(pname)
        if sess.violation_count > 0 or active_violations or sess.chain_tampered:
            counts["with_violations"] += 1

        entries.append(
            {
                "team_code": team.team_code,
                "team_name": team.team_name,
                "captain_student_id": team.captain_student_id,
                "captain_name": team.captain_name,
                "is_auto_registered": bool(team.is_auto_registered),
                "online_state": state,
                "session": {
                    "session_id": sess.session_id,
                    "student_id": sess.student_id,
                    "display_name": sess.display_name,
                    "machine_id": sess.machine_id,
                    "machine_released": sess.machine_released,
                    "precheck_exempted": bool(sess.precheck_exempted),
                    "platform": sess.platform,
                    "hostname": sess.hostname,
                    "client_version": sess.client_version,
                    "mode": sess.mode,
                    "status": sess.status,
                    "detector_status": sess.detector_status,
                    "detector_detail": sess.detector_detail,
                    "started_at": _iso_utc(sess.started_at),
                    "last_heartbeat_at": _iso_utc(sess.last_heartbeat_at),
                    "ended_at": _iso_utc(sess.ended_at),
                    "client_mono_ms": sess.client_mono_ms,
                    "server_presence_ms": sess.server_presence_ms,
                    "presence_drift_ms": sess.client_mono_ms - sess.server_presence_ms,
                    "violation_count": sess.violation_count,
                    "warn_count": sess.warn_count,
                    "active_violations": active_violations,
                    "visible_window_count": len(visible_windows),
                    "visible_process_names": seen_procs,
                    "current_url": sess.current_url,
                    "screenshot_count": shot_counts.get(sess.session_id, 0),
                    "chain_seq": sess.chain_seq,
                    "chain_head_hash": sess.chain_head_hash,
                    "chain_tampered": sess.chain_tampered,
                    "pending_call": pending_call_by_session.get(sess.session_id),
                },
            }
        )

    return {
        "contest": {
            "slug": contest.slug,
            "title": contest.title,
            "start_at": _iso_utc(contest.start_at),
            "end_at": _iso_utc(contest.end_at),
            "mode": contest.mode,
            "fallback": contest.fallback,
            "heartbeat_interval_sec": contest.heartbeat_interval_sec,
            "allow_precheck_bypass": bool(contest.allow_precheck_bypass),
            "allow_unregistered_participants": bool(contest.allow_unregistered_participants),
            "min_client_version": contest.min_client_version,
            "client_download_url": contest.client_download_url,
            "screenshot": json.loads(contest.screenshot_config_json),
            "has_contest_password": bool(contest.contest_password),
            "contest_password": contest.contest_password or "",
        },
        "summary": counts,
        "pending_calls": pending_calls_payload,
        "items": entries,
    }


@router.post("/calls/{call_id}/acknowledge")
def acknowledge_proctor_call(
    call_id: str,
    proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> dict:
    """监考人员确认已响应单条选手呼叫。"""
    record = db.exec(
        select(ProctorCallRecord).where(ProctorCallRecord.call_id == call_id)
    ).first()
    if record is None:
        raise HTTPException(status_code=404, detail="呼叫记录不存在")
    if record.status != "acknowledged":
        record.status = "acknowledged"
        record.acknowledged_at = utcnow()
        record.acknowledged_by = proctor.display_name
        db.add(record)
        db.commit()
        db.refresh(record)
    return {
        "ok": True,
        "call_id": record.call_id,
        "status": record.status,
        "acknowledged_at": _iso_utc(record.acknowledged_at),
        "acknowledged_by": record.acknowledged_by,
    }


@router.post("/contests/{slug}/calls/acknowledge-all")
def acknowledge_all_proctor_calls(
    slug: str,
    proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> dict:
    """批量确认本场赛事当前所有待处理呼叫。"""
    contest = db.exec(select(Contest).where(Contest.slug == slug)).first()
    if contest is None:
        raise HTTPException(status_code=404, detail="赛事不存在")
    assert contest.id is not None
    rows = list(
        db.exec(
            select(ProctorCallRecord).where(
                ProctorCallRecord.contest_id == contest.id,
                ProctorCallRecord.status == "pending",
            )
        ).all()
    )
    now = utcnow()
    for row in rows:
        row.status = "acknowledged"
        row.acknowledged_at = now
        row.acknowledged_by = proctor.display_name
        db.add(row)
    db.commit()
    return {"ok": True, "acknowledged_count": len(rows)}


@router.get("/sessions/{session_id}")
def session_detail(
    session_id: str,
    _proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> dict:
    sess = db.exec(select(ContestSession).where(ContestSession.session_id == session_id)).first()
    if sess is None:
        raise HTTPException(status_code=404, detail="参赛会话不存在")

    team = db.get(Team, sess.team_id)
    intervals = list(
        db.exec(
            select(PresenceIntervalRecord)
            .where(PresenceIntervalRecord.session_id == session_id)
            .order_by(PresenceIntervalRecord.id)  # type: ignore[arg-type]
        ).all()
    )
    events = list(
        db.exec(
            select(AuditEventRecord)
            .where(AuditEventRecord.session_id == session_id)
            .order_by(AuditEventRecord.seq.desc())  # type: ignore[attr-defined]
            .limit(200)
        ).all()
    )
    heartbeats = list(
        db.exec(
            select(HeartbeatRecord)
            .where(HeartbeatRecord.session_id == session_id)
            .order_by(HeartbeatRecord.id.desc())  # type: ignore[attr-defined]
            .limit(60)
        ).all()
    )
    shots = list(
        db.exec(
            select(ScreenshotRecord)
            .where(ScreenshotRecord.session_id == session_id)
            .order_by(ScreenshotRecord.id.desc())  # type: ignore[attr-defined]
            .limit(100)
        ).all()
    )

    return {
        "session": {
            "session_id": sess.session_id,
            "team_code": team.team_code if team else "",
            "team_name": team.team_name if team else "",
            "student_id": sess.student_id,
            "display_name": sess.display_name,
            "machine_id": sess.machine_id,
            "machine_released": sess.machine_released,
            "precheck_exempted": bool(sess.precheck_exempted),
            "platform": sess.platform,
            "hostname": sess.hostname,
            "client_version": sess.client_version,
            "mode": sess.mode,
            "status": sess.status,
            "consent_version": sess.consent_version,
            "consent_accepted_at": _iso_utc(sess.consent_accepted_at),
            "detector_status": sess.detector_status,
            "detector_detail": sess.detector_detail,
            "started_at": _iso_utc(sess.started_at),
            "last_heartbeat_at": _iso_utc(sess.last_heartbeat_at),
            "ended_at": _iso_utc(sess.ended_at),
            "client_mono_ms": sess.client_mono_ms,
            "server_presence_ms": sess.server_presence_ms,
            "violation_count": sess.violation_count,
            "warn_count": sess.warn_count,
            "chain_seq": sess.chain_seq,
            "chain_head_hash": sess.chain_head_hash,
            "chain_tampered": sess.chain_tampered,
            "active_violations": json.loads(sess.active_violations_json or "[]"),
            "visible_windows": json.loads(sess.visible_windows_json or "[]"),
            "current_url": sess.current_url,
        },
        "presence_intervals": [
            {
                "interval_id": iv.interval_id,
                "started_at": iv.started_at,
                "ended_at": iv.ended_at,
                "mono_duration_ms": iv.mono_duration_ms,
                "reason": iv.reason,
            }
            for iv in intervals
        ],
        "heartbeats": [
            {
                "received_at": _iso_utc(h.received_at),
                "client_mono_ms": h.client_mono_ms,
                "detector_status": h.detector_status,
                "visible_count": h.visible_count,
                "violation_count": h.violation_count,
            }
            for h in heartbeats
        ],
        "events": [
            {
                "seq": e.seq,
                "event_type": e.event_type,
                "occurred_at": e.occurred_at,
                "mono_ms": e.mono_ms,
                "entry_hash": e.entry_hash,
                "detail": json.loads(e.detail_json or "{}"),
            }
            for e in events
        ],
        "screenshots": [
            {
                "screenshot_id": s.screenshot_id,
                "captured_at": s.captured_at,
                "sha256": s.sha256,
                "bytes_length": s.bytes_length,
                "content_type": s.content_type,
                "trigger": s.trigger,
                "url": f"/api/monitor/screenshots/{s.screenshot_id}",
            }
            for s in shots
        ],
    }


@router.post("/sessions/{session_id}/request-screenshot")
def request_manual_screenshot(
    session_id: str,
    proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> dict:
    """监考员手动向指定在线参赛机下发立即抓拍指令，客户端约 2-3 秒内响应回传。"""
    sess = db.exec(select(ContestSession).where(ContestSession.session_id == session_id)).first()
    if sess is None:
        raise HTTPException(status_code=404, detail="参赛会话不存在")
    if sess.consent_accepted_at is None:
        raise HTTPException(status_code=400, detail="该会话尚未签署赛前知情同意")

    cmd = ClientCommand(
        command_id=str(uuid4()),
        session_id=sess.session_id,
        command_type="CAPTURE_SCREENSHOT",
        requested_by=f"{proctor.display_name}({proctor.student_id})",
        created_at=utcnow(),
    )
    db.add(cmd)
    db.commit()
    return {
        "ok": True,
        "command_id": cmd.command_id,
        "session_id": sess.session_id,
        "status": "queued",
    }


@router.get("/screenshots/{screenshot_id}")
def get_screenshot(
    screenshot_id: str,
    _proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
):
    row = db.exec(
        select(ScreenshotRecord).where(ScreenshotRecord.screenshot_id == screenshot_id)
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="截图不存在")
    path = Path(row.storage_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="截图文件缺失")
    return FileResponse(path, media_type=row.content_type)


@router.post("/sessions/{session_id}/release-machine")
def release_machine(
    session_id: str,
    _proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> dict:
    """现场故障换机时，允许监考员解除该队伍对旧设备的 machine_id 锁定。"""
    sess = db.exec(select(ContestSession).where(ContestSession.session_id == session_id)).first()
    if sess is None:
        raise HTTPException(status_code=404, detail="参赛会话不存在")
    sess.machine_released = True
    db.add(sess)
    db.commit()
    return {"ok": True, "session_id": sess.session_id, "machine_released": True}


@router.post("/sessions/{session_id}/precheck-exemption")
def set_precheck_exemption(
    session_id: str,
    payload: PrecheckExemptionRequest,
    _proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> dict:
    """监考员单机豁免放行：允许该参赛机在赛前检查存在受限窗口时暂时进入（赛中仍持续记录告警）。"""
    sess = db.exec(select(ContestSession).where(ContestSession.session_id == session_id)).first()
    if sess is None:
        raise HTTPException(status_code=404, detail="参赛会话不存在")
    sess.precheck_exempted = payload.exempted
    db.add(sess)
    db.commit()
    return {
        "ok": True,
        "session_id": sess.session_id,
        "precheck_exempted": bool(sess.precheck_exempted),
    }


@router.post("/reports/verify")
def verify_report(
    payload: ReportUploadRequest,
    _proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> dict:
    """监考看板在线验真离线报告 JSON（Ed25519 策略签名 + SHA-256 哈希链）。"""
    return evaluate_and_optionally_store_report(payload.report, db, persist=payload.persist)


@router.post("/contests/{slug}/request-screenshot-all")
def request_manual_screenshot_all(
    slug: str,
    proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> dict:
    """向当前赛事全部在线参赛设备批量下发实时抓拍指令。"""
    contest = db.exec(select(Contest).where(Contest.slug == slug)).first()
    if contest is None:
        raise HTTPException(status_code=404, detail="赛事不存在")
    assert contest.id is not None

    now = utcnow()
    stale_after_sec = max(contest.heartbeat_interval_sec * 3, 30)
    sessions = list(
        db.exec(select(ContestSession).where(ContestSession.contest_id == contest.id)).all()
    )
    queued_sids: list[str] = []
    for sess in sessions:
        last_hb = _as_utc(sess.last_heartbeat_at)
        if (
            sess.status != "active"
            or sess.consent_accepted_at is None
            or last_hb is None
            or (now - last_hb).total_seconds() > stale_after_sec
        ):
            continue
        db.add(
            ClientCommand(
                command_id=str(uuid4()),
                session_id=sess.session_id,
                command_type="CAPTURE_SCREENSHOT",
                requested_by=f"{proctor.display_name}({proctor.student_id})",
                created_at=now,
            )
        )
        queued_sids.append(sess.session_id)
    if queued_sids:
        db.commit()
    return {
        "ok": True,
        "queued_count": len(queued_sids),
        "session_ids": queued_sids,
    }


@router.get("/reports/{report_id}")
def get_stored_report(
    report_id: int,
    _proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> dict:
    """查看单份已归档参赛凭证的详细记录。"""
    row = db.get(OfflineReportRecord, report_id)
    if row is None:
        raise HTTPException(status_code=404, detail="凭证记录不存在")
    parsed = json.loads(row.report_json or "{}")
    return {
        "id": row.id,
        "contest_slug": row.contest_slug,
        "session_id": row.session_id,
        "student_id": row.student_id,
        "display_name": row.display_name,
        "team_code": row.team_code,
        "mode": row.mode,
        "valid": row.valid,
        "policy_valid": row.policy_valid,
        "chain_valid": row.chain_valid,
        "errors": json.loads(row.errors_json or "[]"),
        "entry_count": row.entry_count,
        "violation_count": row.violation_count,
        "total_client_mono_ms": row.total_client_mono_ms,
        "head_hash": row.head_hash,
        "uploaded_at": _iso_utc(row.uploaded_at),
        "report": parsed,
    }


@router.get("/contests/{slug}/reports")
def list_contest_reports(
    slug: str,
    _proctor: ProctorSession = Depends(require_proctor),
    db: Session = Depends(get_session),
) -> list[dict]:
    rows = list(
        db.exec(
            select(OfflineReportRecord)
            .where(OfflineReportRecord.contest_slug == slug)
            .order_by(OfflineReportRecord.uploaded_at.desc())  # type: ignore[attr-defined]
        ).all()
    )
    return [
        {
            "id": r.id,
            "contest_slug": r.contest_slug,
            "session_id": r.session_id,
            "student_id": r.student_id,
            "display_name": r.display_name,
            "team_code": r.team_code,
            "mode": r.mode,
            "valid": r.valid,
            "policy_valid": r.policy_valid,
            "chain_valid": r.chain_valid,
            "errors": json.loads(r.errors_json or "[]"),
            "entry_count": r.entry_count,
            "violation_count": r.violation_count,
            "total_client_mono_ms": r.total_client_mono_ms,
            "head_hash": r.head_hash,
            "uploaded_at": _iso_utc(r.uploaded_at),
        }
        for r in rows
    ]
