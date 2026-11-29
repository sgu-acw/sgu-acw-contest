"""参赛客户端接入接口。

包含队长单队单机绑定、同 session_id 重登、心跳、哈希链同步、截图上传与离线报告补交。
"""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timedelta
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from ..config import get_settings
from ..crypto import (
    GENESIS_HASH,
    compute_entry_hash,
    hash_token,
    new_token,
    sha256_hex,
    verify_audit_chain,
    verify_policy_envelope,
)
from ..db import get_session
from ..deps import require_client_session
from ..models import (
    AuditEventRecord,
    ClientCommand,
    Contest,
    ContestSession,
    HeartbeatRecord,
    OfflineReportRecord,
    PresenceIntervalRecord,
    ProctorCallRecord,
    ScreenshotRecord,
    Team,
    as_utc,
    utcnow,
)
from ..oauth_client import exchange_workshop_oauth_code
from ..schemas import (
    CallProctorRequest,
    ClientBindRequest,
    ClientSyncRequest,
    HeartbeatRequest,
    ReportUploadRequest,
    ScreenshotUploadJsonRequest,
)
from ..version import is_client_version_satisfied, normalize_semver
from .contests import build_signed_policy

router = APIRouter(prefix="/api/client", tags=["client"])

_SAFE_SEGMENT_RE = re.compile(r"[^A-Za-z0-9_-]+")


def _safe_segment(raw: str) -> str:
    return _SAFE_SEGMENT_RE.sub("_", raw).strip("_") or "item"


@router.post("/sessions/bind")
def bind_client_session(
    payload: ClientBindRequest,
    x_contest_client_version: str | None = Header(default=None),
    db: Session = Depends(get_session),
) -> dict:
    """绑定或恢复参赛机监控会话。

    核心规则：
    1. 仅限队伍队长本人登录（校内身份经工作坊 OAuth 2.0 + PKCE 核验）。
    2. 单队单机：同一队伍同一时间只允许一台设备（machine_id）绑定；第二台设备返回 409。
    3. 允许退出或断线重登：同一队长在同一设备（或监考释放设备后）重登自动复用原 ``session_id``。
    4. 客户端版本校验：若赛事配置了 ``min_client_version``，版本过低或未上报版本将返回 426。
    """
    contest = db.exec(select(Contest).where(Contest.slug == payload.contest_slug)).first()
    if contest is None:
        raise HTTPException(status_code=404, detail="赛事不存在")
    assert contest.id is not None
    if utcnow() >= as_utc(contest.end_at):
        raise HTTPException(status_code=409, detail="比赛已结束")

    raw_version = (payload.client_version or x_contest_client_version or "").strip()
    reported_version = normalize_semver(raw_version) or ""
    if contest.min_client_version and not is_client_version_satisfied(
        raw_version, contest.min_client_version
    ):
        if reported_version:
            detail = (
                f"当前客户端版本过低（当前 v{reported_version}，"
                f"本场赛事要求不低于 v{contest.min_client_version}），请更新客户端后重新登录。"
            )
        else:
            detail = (
                f"当前客户端版本过低，本场赛事要求客户端版本不低于 v{contest.min_client_version}，"
                "请下载最新版客户端后重新登录。"
            )
        raise HTTPException(status_code=426, detail=detail)

    settings = get_settings()
    if payload.oauth_code:
        if not payload.oauth_redirect_uri:
            raise HTTPException(status_code=400, detail="缺少 oauth_redirect_uri")
        user = exchange_workshop_oauth_code(
            code=payload.oauth_code,
            redirect_uri=payload.oauth_redirect_uri,
            code_verifier=payload.oauth_code_verifier,
            client_id=payload.oauth_client_id or settings.client_oauth_client_id or None,
        )
        student_id = str(user["student_id"]).strip()
        display_name = str(user.get("display_name") or student_id).strip()
    elif settings.allow_dev_client_bind and payload.dev_student_id:
        student_id = payload.dev_student_id.strip()
        display_name = (payload.dev_display_name or student_id).strip()
    else:
        raise HTTPException(status_code=401, detail="请先通过工作坊 OAuth 完成身份验证")

    # 优先匹配已登记队伍的队长；若赛事开启「允许所有未录入人员参加」，则自动登记开放参赛记录
    team = db.exec(
        select(Team).where(
            Team.contest_id == contest.id,
            Team.captain_student_id == student_id,
        )
    ).first()
    if team is None:
        if not contest.allow_unregistered_participants:
            raise HTTPException(
                status_code=403,
                detail="仅限已报名队伍的队长账号登录绑定，请确认当前账号是否为本队队长",
            )
        # 若该学号已登记为本场某支队伍的普通成员，仍遵循单队单机规则，由本队队长登录
        existing_teams = db.exec(select(Team).where(Team.contest_id == contest.id)).all()
        for existing_team in existing_teams:
            try:
                members = json.loads(existing_team.members_json or "[]")
            except ValueError:
                members = []
            if any(
                isinstance(m, dict) and str(m.get("student_id") or "").strip() == student_id
                for m in members
            ):
                raise HTTPException(
                    status_code=403,
                    detail=(
                        f"您已登记为队伍 {existing_team.team_code}"
                        f"（{existing_team.team_name}）成员，请由本队队长账号登录绑定。"
                    ),
                )

        candidate_code = f"U-{student_id}"[:32]
        code_taken = db.exec(
            select(Team).where(Team.contest_id == contest.id, Team.team_code == candidate_code)
        ).first()
        if code_taken is not None:
            candidate_code = f"U-{student_id[:24]}-{uuid4().hex[:4]}"[:32]

        auto_team = Team(
            contest_id=contest.id,
            team_code=candidate_code,
            team_name=display_name[:128],
            captain_student_id=student_id,
            captain_name=display_name[:64],
            members_json=json.dumps(
                [{"student_id": student_id, "display_name": display_name}],
                ensure_ascii=False,
            ),
            is_auto_registered=True,
        )
        db.add(auto_team)
        try:
            db.commit()
            db.refresh(auto_team)
            team = auto_team
        except IntegrityError:
            db.rollback()
            team = db.exec(
                select(Team).where(
                    Team.contest_id == contest.id,
                    Team.captain_student_id == student_id,
                )
            ).first()
            if team is None:
                raise HTTPException(
                    status_code=409, detail="自动登记参赛身份失败，请重试"
                ) from None
    assert team.id is not None

    existing = db.exec(
        select(ContestSession).where(
            ContestSession.contest_id == contest.id,
            ContestSession.team_id == team.id,
        )
    ).first()

    raw_token = new_token()
    now = utcnow()

    if existing is not None:
        if existing.machine_id != payload.machine_id and not existing.machine_released:
            host_label = existing.hostname or existing.machine_id
            raise HTTPException(
                status_code=409,
                detail=(
                    f"队伍 {team.team_code} 已绑定至其他设备（{host_label}），"
                    "每支队伍仅限一台参赛设备。如需更换设备，请联系现场监考人员解除原设备绑定。"
                ),
            )

        existing.token_hash = hash_token(raw_token)
        existing.machine_id = payload.machine_id
        existing.machine_released = False
        existing.platform = payload.platform
        existing.hostname = payload.hostname
        if reported_version:
            existing.client_version = reported_version
        existing.status = "active"
        existing.ended_at = None
        existing.consent_version = payload.consent_version
        existing.consent_accepted_at = payload.consent_accepted_at
        existing.last_heartbeat_at = now
        db.add(existing)
        db.commit()
        db.refresh(existing)
        return {
            "session_id": existing.session_id,
            "session_token": raw_token,
            "resumed": True,
            "precheck_exempted": bool(existing.precheck_exempted),
            "team": {
                "team_code": team.team_code,
                "team_name": team.team_name,
                "captain_student_id": team.captain_student_id,
                "captain_name": team.captain_name,
            },
            "last_chain_seq": existing.chain_seq,
            "last_chain_head_hash": existing.chain_head_hash,
            "signed_policy": build_signed_policy(contest),
        }

    session_id = str(uuid4())
    if payload.resume_session_id:
        taken = db.exec(
            select(ContestSession).where(ContestSession.session_id == payload.resume_session_id)
        ).first()
        if taken is None:
            session_id = payload.resume_session_id
    session = ContestSession(
        session_id=session_id,
        token_hash=hash_token(raw_token),
        contest_id=contest.id,
        team_id=team.id,
        student_id=student_id,
        display_name=display_name,
        machine_id=payload.machine_id,
        platform=payload.platform,
        hostname=payload.hostname,
        client_version=reported_version,
        mode=contest.mode,
        status="active",
        consent_version=payload.consent_version,
        consent_accepted_at=payload.consent_accepted_at,
        started_at=now,
        last_heartbeat_at=now,
        chain_head_hash=GENESIS_HASH,
        chain_seq=0,
    )
    db.add(session)
    db.commit()
    db.refresh(session)

    return {
        "session_id": session.session_id,
        "session_token": raw_token,
        "resumed": False,
        "precheck_exempted": False,
        "team": {
            "team_code": team.team_code,
            "team_name": team.team_name,
            "captain_student_id": team.captain_student_id,
            "captain_name": team.captain_name,
        },
        "last_chain_seq": 0,
        "last_chain_head_hash": GENESIS_HASH,
        "signed_policy": build_signed_policy(contest),
    }


@router.get("/sessions/{session_id}/contest-password")
def read_contest_password(
    response: Response,
    session: ContestSession = Depends(require_client_session),
    db: Session = Depends(get_session),
) -> dict[str, str]:
    contest = db.get(Contest, session.contest_id)
    if session.status != "active" or session.machine_released or session.ended_at is not None:
        raise HTTPException(status_code=403, detail="参赛会话已失效，请重新登录")
    if contest is None or utcnow() >= as_utc(contest.end_at):
        raise HTTPException(status_code=409, detail="比赛已结束")
    if not contest.contest_password:
        raise HTTPException(status_code=404, detail="赛事尚未配置参赛密码，请联系现场监考人员")
    response.headers["Cache-Control"] = "no-store"
    return {"contest_password": contest.contest_password}


def _take_pending_commands(db: Session, session_id: str) -> list[dict]:
    """取出尚未过期、尚未投递且未完成的监考远程指令并标记已投递。"""
    now = utcnow()
    rows = list(
        db.exec(
            select(ClientCommand)
            .where(
                ClientCommand.session_id == session_id,
                ClientCommand.completed_at.is_(None),  # type: ignore[union-attr]
                ClientCommand.delivered_at.is_(None),  # type: ignore[union-attr]
            )
            .order_by(ClientCommand.id)  # type: ignore[arg-type]
        ).all()
    )
    if not rows:
        return []
    out = []
    for row in rows:
        if as_utc(row.expires_at) <= now:
            row.delivered_at = now
            db.add(row)
            continue
        row.delivered_at = now
        db.add(row)
        out.append(
            {
                "command_id": row.command_id,
                "command_type": row.command_type,
                "created_at": as_utc(row.created_at).isoformat().replace("+00:00", "Z"),
                "expires_at": as_utc(row.expires_at).isoformat().replace("+00:00", "Z"),
            }
        )
    return out


def _is_before_contest_start(occurred_at: str, contest: Contest | None) -> bool:
    if contest is None or not occurred_at:
        return False
    try:
        parsed = datetime.fromisoformat(occurred_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    return as_utc(parsed) < as_utc(contest.start_at)


CALL_PROCTOR_COOLDOWN_SEC = 30


def _latest_proctor_call_status(db: Session, session_id: str) -> str | None:
    """返回该会话最近的呼叫状态：pending / acknowledged（5 分钟内）/ None。"""
    latest = db.exec(
        select(ProctorCallRecord)
        .where(ProctorCallRecord.session_id == session_id)
        .order_by(ProctorCallRecord.id.desc())  # type: ignore[union-attr]
    ).first()
    if latest is None:
        return None
    if latest.status == "pending":
        return "pending"
    if latest.status == "acknowledged" and latest.acknowledged_at is not None:
        if utcnow() - as_utc(latest.acknowledged_at) <= timedelta(minutes=5):
            return "acknowledged"
    return None


@router.post("/sessions/{session_id}/call-proctor", status_code=status.HTTP_201_CREATED)
def call_proctor(
    payload: CallProctorRequest | None = None,
    session: ContestSession = Depends(require_client_session),
    db: Session = Depends(get_session),
) -> dict:
    """参赛端发起呼叫监考，通知监考管理台并发出音频提醒（单会话 30 秒冷却）。"""
    contest = db.get(Contest, session.contest_id)
    if session.status != "active" or session.machine_released or session.ended_at is not None:
        raise HTTPException(status_code=403, detail="参赛会话已失效，请重新登录")
    if contest is None or utcnow() >= as_utc(contest.end_at):
        raise HTTPException(status_code=409, detail="比赛已结束")

    now = utcnow()
    latest = db.exec(
        select(ProctorCallRecord)
        .where(ProctorCallRecord.session_id == session.session_id)
        .order_by(ProctorCallRecord.id.desc())  # type: ignore[union-attr]
    ).first()
    if latest is not None:
        elapsed = (now - as_utc(latest.created_at)).total_seconds()
        if elapsed < CALL_PROCTOR_COOLDOWN_SEC:
            remain = max(1, int(CALL_PROCTOR_COOLDOWN_SEC - elapsed + 0.999))
            raise HTTPException(
                status_code=429,
                detail=f"已呼叫监考，请等待监考人员响应（{remain} 秒后可再次呼叫）",
            )

    team = db.get(Team, session.team_id)
    note = (payload.note.strip() if payload and payload.note else "")[:200]
    record = ProctorCallRecord(
        call_id=f"call-{uuid4().hex[:12]}",
        contest_id=session.contest_id,
        session_id=session.session_id,
        team_code=team.team_code if team else "",
        team_name=team.team_name if team else "",
        display_name=session.display_name,
        note=note,
        status="pending",
        created_at=now,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return {
        "call_id": record.call_id,
        "status": record.status,
        "note": record.note,
        "created_at": as_utc(record.created_at).isoformat().replace("+00:00", "Z"),
        "cooldown_sec": CALL_PROCTOR_COOLDOWN_SEC,
    }


@router.get("/sessions/{session_id}/commands")
def poll_client_commands(
    session: ContestSession = Depends(require_client_session),
    db: Session = Depends(get_session),
) -> dict:
    """客户端快速轮询监考后台下发的指令与最新豁免状态。"""
    contest = db.get(Contest, session.contest_id)
    commands = _take_pending_commands(db, session.session_id)
    if commands:
        db.commit()
    return {
        "commands": commands,
        "precheck_exempted": bool(session.precheck_exempted),
        "contest_allow_precheck_bypass": bool(contest.allow_precheck_bypass) if contest else False,
        "has_contest_password": bool(contest.contest_password) if contest else False,
        "proctor_call_status": _latest_proctor_call_status(db, session.session_id),
    }


@router.post("/sessions/{session_id}/heartbeat")
def client_heartbeat(
    payload: HeartbeatRequest,
    session: ContestSession = Depends(require_client_session),
    db: Session = Depends(get_session),
) -> dict:
    """客户端周期心跳：服务端独立累加服务端观测在场时长（双轨在场的服务端轨）。"""
    contest = db.get(Contest, session.contest_id)
    interval_sec = contest.heartbeat_interval_sec if contest else 15
    grace_ms = max(interval_sec * 2500, 10_000)

    now = utcnow()
    delta_ms = 0
    if session.last_heartbeat_at is not None and session.status == "active":
        raw_delta = int((now - as_utc(session.last_heartbeat_at)).total_seconds() * 1000)
        if 0 < raw_delta <= grace_ms:
            delta_ms = raw_delta
            session.server_presence_ms += delta_ms

    contest_started = contest is None or now >= as_utc(contest.start_at)
    effective_violations = payload.active_violations if contest_started else []

    session.last_heartbeat_at = now
    session.client_mono_ms = max(session.client_mono_ms, payload.client_mono_ms)
    session.detector_status = payload.detector_status
    session.detector_detail = payload.detector_detail
    session.active_violations_json = json.dumps(effective_violations, ensure_ascii=False)
    clean_windows = [
        {
            "pid": int(w.get("pid") or 0),
            "process_name": str(w.get("process_name") or "")[:120],
            "title": str(w.get("title") or "")[:200],
        }
        for w in payload.visible_windows[:80]
        if isinstance(w, dict)
    ]
    session.visible_windows_json = json.dumps(clean_windows, ensure_ascii=False)
    if payload.current_url is not None:
        session.current_url = payload.current_url[:512]
    if payload.client_version:
        hb_ver = normalize_semver(payload.client_version)
        if hb_ver:
            session.client_version = hb_ver
    if payload.chain_seq >= session.chain_seq:
        session.chain_seq = payload.chain_seq
        session.chain_head_hash = payload.chain_head_hash
    session.status = "active"
    db.add(session)

    db.add(
        HeartbeatRecord(
            session_id=session.session_id,
            received_at=now,
            client_mono_ms=payload.client_mono_ms,
            detector_status=payload.detector_status,
            visible_count=payload.visible_count,
            violation_count=len(effective_violations),
            chain_head_hash=payload.chain_head_hash,
            chain_seq=payload.chain_seq,
        )
    )
    pending_commands = _take_pending_commands(db, session.session_id)
    db.commit()
    return {
        "ok": True,
        "server_time": now.isoformat().replace("+00:00", "Z"),
        "server_presence_ms": session.server_presence_ms,
        "delta_added_ms": delta_ms,
        "pending_commands": pending_commands,
        "precheck_exempted": bool(session.precheck_exempted),
        "contest_allow_precheck_bypass": bool(contest.allow_precheck_bypass) if contest else False,
        "has_contest_password": bool(contest.contest_password) if contest else False,
        "proctor_call_status": _latest_proctor_call_status(db, session.session_id),
    }


@router.post("/sessions/{session_id}/sync")
def sync_client_data(
    payload: ClientSyncRequest,
    session: ContestSession = Depends(require_client_session),
    db: Session = Depends(get_session),
) -> dict:
    """增量同步客户端哈希链事件与客户端单调在场区间（支持断网重连补传）。"""
    contest = db.get(Contest, session.contest_id)
    existing_seqs = {
        row.seq: row
        for row in db.exec(
            select(AuditEventRecord)
            .where(AuditEventRecord.session_id == session.session_id)
            .order_by(AuditEventRecord.seq)  # type: ignore[arg-type]
        ).all()
    }
    last_seq = max(existing_seqs.keys(), default=0)
    last_hash = existing_seqs[last_seq].entry_hash if last_seq else GENESIS_HASH

    accepted_events = 0
    for item in sorted(payload.entries, key=lambda e: e.seq):
        if item.seq in existing_seqs:
            continue
        expected_hash = compute_entry_hash(item.prev_hash, item.seq, item.payload)
        if item.entry_hash != expected_hash or (
            item.seq == last_seq + 1 and item.prev_hash != last_hash
        ):
            session.chain_tampered = True

        event_type = str(item.payload.get("event_type") or "")
        occurred_at = str(item.payload.get("occurred_at") or "")
        mono_ms = int(item.payload.get("mono_ms") or 0)
        detail = item.payload.get("detail") if isinstance(item.payload.get("detail"), dict) else {}

        rec = AuditEventRecord(
            session_id=session.session_id,
            seq=item.seq,
            prev_hash=item.prev_hash,
            entry_hash=item.entry_hash,
            event_type=event_type,
            occurred_at=occurred_at,
            mono_ms=mono_ms,
            detail_json=json.dumps(detail, ensure_ascii=False),
        )
        db.add(rec)
        existing_seqs[item.seq] = rec
        if item.seq > last_seq:
            last_seq = item.seq
            last_hash = item.entry_hash
        accepted_events += 1

        if event_type == "WINDOW_VIOLATION_ENTER":
            if not _is_before_contest_start(occurred_at, contest):
                if detail.get("severity") == "warn":
                    session.warn_count += 1
                else:
                    session.violation_count += 1
        elif event_type == "CLIENT_EXITED":
            session.status = "exited"
            session.ended_at = utcnow()
        elif event_type == "DETECTOR_STATUS" and isinstance(detail.get("detector_status"), str):
            session.detector_status = str(detail["detector_status"])
            session.detector_detail = str(detail.get("detector_detail") or "")

    # 同步单调在场区间（upsert）
    upserted_intervals = 0
    for iv in payload.presence_intervals:
        existing_iv = db.exec(
            select(PresenceIntervalRecord).where(
                PresenceIntervalRecord.session_id == session.session_id,
                PresenceIntervalRecord.interval_id == iv.interval_id,
            )
        ).first()
        if existing_iv is not None:
            existing_iv.ended_at = iv.ended_at
            existing_iv.mono_duration_ms = max(existing_iv.mono_duration_ms, iv.mono_duration_ms)
            existing_iv.reason = iv.reason
            db.add(existing_iv)
        else:
            db.add(
                PresenceIntervalRecord(
                    session_id=session.session_id,
                    interval_id=iv.interval_id,
                    started_at=iv.started_at,
                    ended_at=iv.ended_at,
                    mono_duration_ms=iv.mono_duration_ms,
                    reason=iv.reason,
                )
            )
        upserted_intervals += 1

    db.flush()
    # 按全部客户端区间累计单调在场总时长
    all_intervals = list(
        db.exec(
            select(PresenceIntervalRecord).where(
                PresenceIntervalRecord.session_id == session.session_id
            )
        ).all()
    )
    if all_intervals:
        session.client_mono_ms = max(
            session.client_mono_ms,
            sum(iv.mono_duration_ms for iv in all_intervals),
        )
    if last_seq >= session.chain_seq:
        session.chain_seq = last_seq
        session.chain_head_hash = last_hash

    db.add(session)
    db.commit()
    return {
        "accepted_events": accepted_events,
        "upserted_intervals": upserted_intervals,
        "chain_seq": session.chain_seq,
        "chain_head_hash": session.chain_head_hash,
        "chain_tampered": session.chain_tampered,
    }


@router.post("/sessions/{session_id}/screenshots", status_code=status.HTTP_201_CREATED)
def upload_screenshot(
    payload: ScreenshotUploadJsonRequest,
    session: ContestSession = Depends(require_client_session),
    db: Session = Depends(get_session),
) -> dict:
    """上传赛前知情同意后的静默定时截图并校验 SHA-256。"""
    if session.consent_accepted_at is None:
        raise HTTPException(status_code=403, detail="未记录赛前知情同意，拒绝接收截图")

    existing = db.exec(
        select(ScreenshotRecord).where(ScreenshotRecord.screenshot_id == payload.screenshot_id)
    ).first()
    if existing is not None:
        return {"screenshot_id": existing.screenshot_id, "duplicate": True}

    try:
        raw_bytes = base64.b64decode(payload.image_b64, validate=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="截图 base64 编码无效") from exc

    if len(raw_bytes) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="单张截图不能超过 5MB")

    digest = sha256_hex(raw_bytes)
    if digest != payload.sha256.lower():
        raise HTTPException(status_code=400, detail="截图 SHA-256 校验不一致")

    settings = get_settings()
    ext = "png" if "png" in payload.content_type.lower() else "jpg"
    folder = settings.storage_path / "screenshots" / _safe_segment(session.session_id)
    folder.mkdir(parents=True, exist_ok=True)
    target_path = folder / f"{_safe_segment(payload.screenshot_id)}.{ext}"
    target_path.write_bytes(raw_bytes)

    row = ScreenshotRecord(
        screenshot_id=payload.screenshot_id,
        session_id=session.session_id,
        captured_at=payload.captured_at,
        sha256=digest,
        bytes_length=len(raw_bytes),
        content_type=payload.content_type,
        trigger=payload.trigger,
        storage_path=str(target_path),
    )
    db.add(row)
    if payload.command_id:
        cmd = db.exec(
            select(ClientCommand).where(
                ClientCommand.command_id == payload.command_id,
                ClientCommand.session_id == session.session_id,
            )
        ).first()
        if cmd is not None and cmd.completed_at is None:
            cmd.completed_at = utcnow()
            cmd.result_screenshot_id = row.screenshot_id
            db.add(cmd)
    db.commit()
    return {
        "screenshot_id": row.screenshot_id,
        "sha256": row.sha256,
        "bytes_length": row.bytes_length,
        "trigger": row.trigger,
        "duplicate": False,
    }


def evaluate_and_optionally_store_report(
    report: dict,
    db: Session,
    *,
    persist: bool = True,
) -> dict:
    """对离线/赛后导出的 ``contest-report-<student_id>.json`` 执行完整验真。"""
    signed_policy = report.get("signed_policy") or {}
    policy = signed_policy.get("policy") if isinstance(signed_policy, dict) else {}
    contest_slug = str(policy.get("contest_id") or "")
    contest = (
        db.exec(select(Contest).where(Contest.slug == contest_slug)).first()
        if contest_slug
        else None
    )
    expected_pub = contest.ed25519_public_pem if contest is not None else None
    policy_valid, policy_error = verify_policy_envelope(signed_policy, expected_pub)

    entries = report.get("entries")
    entries_list = entries if isinstance(entries, list) else []
    chain_result = verify_audit_chain(entries_list, report.get("head_hash"))

    errors: list[str] = []
    if not policy_valid and policy_error:
        errors.append(policy_error)
    errors.extend(chain_result["errors"])

    violations = [
        e
        for e in entries_list
        if isinstance(e, dict)
        and isinstance(e.get("payload"), dict)
        and e["payload"].get("event_type") == "WINDOW_VIOLATION_ENTER"
    ]
    sess_meta = report.get("session") if isinstance(report.get("session"), dict) else {}
    required_min = (
        (contest.min_client_version or "").strip() if contest is not None else ""
    ) or str(policy.get("min_client_version") or "").strip()
    report_client_ver = str(sess_meta.get("client_version") or "").strip()
    version_valid = True
    if required_min and not is_client_version_satisfied(report_client_ver, required_min):
        version_valid = False
        req_norm = normalize_semver(required_min) or required_min
        cur_norm = normalize_semver(report_client_ver) or report_client_ver
        if cur_norm:
            errors.append(f"客户端版本过低（报告版本 v{cur_norm}，本场要求 ≥ v{req_norm}）")
        else:
            errors.append(f"离线报告缺少客户端版本号（本场要求 ≥ v{req_norm}）")
    valid = policy_valid and chain_result["valid"] and version_valid

    record_id: int | None = None
    if persist:
        rec = OfflineReportRecord(
            contest_slug=contest_slug or str(sess_meta.get("contest_id") or "unknown"),
            session_id=str(sess_meta.get("session_id") or ""),
            student_id=str(sess_meta.get("student_id") or ""),
            display_name=str(sess_meta.get("display_name") or ""),
            team_code=str(sess_meta.get("team_code") or ""),
            mode=str(sess_meta.get("mode") or "standalone"),
            valid=valid,
            policy_valid=policy_valid,
            chain_valid=chain_result["valid"],
            errors_json=json.dumps(errors, ensure_ascii=False),
            entry_count=chain_result["entry_count"],
            violation_count=len(violations),
            total_client_mono_ms=int(report.get("total_client_mono_ms") or 0),
            head_hash=str(chain_result["head_hash"]),
            report_json=json.dumps(report, ensure_ascii=False),
        )
        db.add(rec)
        db.commit()
        db.refresh(rec)
        record_id = rec.id

    return {
        "record_id": record_id,
        "valid": valid,
        "policy_valid": policy_valid,
        "policy_error": policy_error,
        "matched_registered_contest": contest is not None,
        "chain": chain_result,
        "errors": errors,
        "violation_count": len(violations),
        "session": sess_meta,
        "total_client_mono_ms": int(report.get("total_client_mono_ms") or 0),
    }


@router.post("/reports/upload", status_code=status.HTTP_201_CREATED)
def upload_offline_report(
    payload: ReportUploadRequest,
    db: Session = Depends(get_session),
) -> dict:
    """赛后或 Standalone 独立模式提交离线报告并立即验真。"""
    return evaluate_and_optionally_store_report(payload.report, db, persist=payload.persist)
