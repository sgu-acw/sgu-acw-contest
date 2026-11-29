"""校赛竞赛环境管理系统服务端核心测试。"""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

from app.crypto import (
    GENESIS_HASH,
    compute_entry_hash,
    sha256_hex,
    verify_policy_envelope,
    verify_unlock_pin,
)


def _create_sample_contest(client, proctor_headers, *, slug="2026-spring", mode="assisted"):
    now = datetime.now(UTC)
    resp = client.post(
        "/api/contests",
        headers=proctor_headers,
        json={
            "slug": slug,
            "title": "2026 韶关学院春季校赛",
            "start_at": (now - timedelta(minutes=10)).isoformat(),
            "end_at": (now + timedelta(hours=5)).isoformat(),
            "mode": mode,
            "fallback": "pin",
            "api_base_url": "http://127.0.0.1:8095",
            "heartbeat_interval_sec": 15,
            "standalone_unlock_pin": "654321",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _import_sample_team(client, proctor_headers, slug="2026-spring"):
    resp = client.post(
        f"/api/contests/{slug}/teams/import",
        headers=proctor_headers,
        json={
            "teams": [
                {
                    "team_code": "T01",
                    "team_name": "韶关一队",
                    "captain_student_id": "24125023005",
                    "captain_name": "张三",
                    "members": [
                        {"student_id": "24125023005", "display_name": "张三"},
                        {"student_id": "24125023006", "display_name": "李四"},
                    ],
                }
            ]
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _build_chain(events: list[dict]) -> list[dict]:
    entries = []
    prev = GENESIS_HASH
    for idx, payload in enumerate(events, start=1):
        eh = compute_entry_hash(prev, idx, payload)
        entries.append({"seq": idx, "prev_hash": prev, "payload": payload, "entry_hash": eh})
        prev = eh
    return entries


def test_health_and_workshop_oauth_exchange(client):
    assert client.get("/api/healthz").json()["ok"] is True

    # 非管理员通过工作坊 OAuth 换监考看板会话 -> 403
    non_admin_resp = MagicMock(status_code=200)
    non_admin_resp.json.return_value = {
        "access_token": "tok",
        "user": {
            "student_id": "25125023001",
            "display_name": "队员",
            "role": "member",
            "is_admin": False,
        },
    }
    with patch("app.oauth_client.httpx.post", return_value=non_admin_resp):
        r = client.post(
            "/api/auth/oauth/exchange",
            json={"code": "abc", "redirect_uri": "http://127.0.0.1:5174/oauth/callback"},
        )
        assert r.status_code == 403

    # 工作坊管理员换监考看板会话 -> 200
    admin_resp = MagicMock(status_code=200)
    admin_resp.json.return_value = {
        "access_token": "tok",
        "user": {
            "student_id": "24125023005",
            "display_name": "管理员",
            "role": "root",
            "is_admin": True,
        },
    }
    with patch("app.oauth_client.httpx.post", return_value=admin_resp):
        r = client.post(
            "/api/auth/oauth/exchange",
            json={
                "code": "xyz",
                "redirect_uri": "http://127.0.0.1:5174/oauth/callback",
                "code_verifier": "v" * 48,
            },
        )
        assert r.status_code == 200, r.text
        token = r.json()["access_token"]
        me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        assert me.json()["student_id"] == "24125023005"


def test_signed_policy_and_emergency_pin(client, proctor_headers):
    contest = _create_sample_contest(client, proctor_headers)
    public_list = client.get("/api/contests/public").json()
    assert len(public_list) == 1
    assert public_list[0]["slug"] == contest["slug"]
    assert public_list[0]["phase"] == "running"
    assert "public_key_pem" not in public_list[0]

    envelope = client.get(f"/api/contests/{contest['slug']}/policy").json()

    ok, err = verify_policy_envelope(envelope, contest["public_key_pem"])
    assert ok is True and err is None

    unlock_hash = envelope["policy"]["server_policy"]["standalone_unlock_hash"]
    assert verify_unlock_pin("654321", unlock_hash) is True
    assert verify_unlock_pin("000000", unlock_hash) is False

    # 篡改策略任一字段即验签失败
    tampered = dict(envelope)
    tampered["policy"] = dict(envelope["policy"], mode="standalone")
    ok2, _ = verify_policy_envelope(tampered, contest["public_key_pem"])
    assert ok2 is False


def test_contest_password_requires_active_bound_client(client, proctor_headers):
    contest = _create_sample_contest(client, proctor_headers)
    slug = contest["slug"]
    password = "test-contest-pass"
    endpoint = f"/api/contests/{slug}"
    assert client.patch(
        endpoint, json={"contest_password": password}, headers=proctor_headers
    ).status_code == 200
    assert password not in client.get(f"{endpoint}/policy").text
    assert password not in client.get("/api/contests/public").text
    _import_sample_team(client, proctor_headers, slug)

    bind = client.post("/api/client/sessions/bind", json={
        "contest_slug": slug,
        "machine_id": "password-test-device",
        "platform": "win32",
        "consent_version": contest["consent_version"],
        "consent_accepted_at": datetime.now(UTC).isoformat(),
        "dev_student_id": "24125023005",
    })
    assert bind.status_code == 200, bind.text
    session = bind.json()
    assert password not in bind.text
    path = f"/api/client/sessions/{session['session_id']}/contest-password"
    assert client.get(path).status_code == 401
    assert client.get(path, headers=proctor_headers).status_code == 401
    headers = {"Authorization": f"Bearer {session['session_token']}"}
    response = client.get(path, headers=headers)
    assert response.json() == {"contest_password": password}
    assert response.headers["Cache-Control"] == "no-store"

    assert client.patch(
        endpoint, json={"contest_password": ""}, headers=proctor_headers
    ).status_code == 200
    assert client.get(path, headers=headers).status_code == 404


def test_nowcoder_completeness_callback_is_in_navigation_and_auth_policy(client, proctor_headers):
    contest = _create_sample_contest(client, proctor_headers)
    browser = client.get(f"/api/contests/{contest['slug']}/policy").json()["policy"]["browser"]

    for field in ("navigation_allowlist", "auth_allowlist"):
        rule = next(item for item in browser[field] if item["host"] == "www.nowcoder.com")
        assert "/completeness" in rule["path_prefixes"]


def test_finished_contests_leave_discovery_and_remain_manageable(client, proctor_headers):
    active = _create_sample_contest(client, proctor_headers, slug="active")
    future = _create_sample_contest(client, proctor_headers, slug="future")
    now = datetime.now(UTC)
    assert (
        client.patch(
            "/api/contests/future",
            headers=proctor_headers,
            json={
                "start_at": (now + timedelta(hours=1)).isoformat(),
                "end_at": (now + timedelta(hours=2)).isoformat(),
            },
        ).status_code
        == 200
    )

    ended = _create_sample_contest(client, proctor_headers, slug="ended")
    assert (
        client.patch(
            "/api/contests/ended",
            headers=proctor_headers,
            json={"end_at": now.isoformat()},
        ).status_code
        == 200
    )
    public = client.get("/api/contests/public").json()
    assert [(row["slug"], row["phase"]) for row in public] == [
        (active["slug"], "running"),
        (future["slug"], "upcoming"),
    ]
    assert {row["slug"] for row in client.get("/api/contests", headers=proctor_headers).json()} == {
        active["slug"],
        future["slug"],
        ended["slug"],
    }
    assert client.get("/api/contests/ended/policy").status_code == 200
    rejected = client.post(
        "/api/client/sessions/bind",
        json={
            "contest_slug": "ended",
            "machine_id": "machine-test",
            "consent_version": "2026.1",
            "consent_accepted_at": now.isoformat(),
            "dev_student_id": "test-captain",
        },
    )
    assert rejected.status_code == 409
    assert rejected.json()["detail"] == "比赛已结束"


def test_contest_partial_update_validates_effective_times_and_preserves_policy(
    client, proctor_headers
):
    contest = _create_sample_contest(client, proctor_headers)
    endpoint = f"/api/contests/{contest['slug']}"
    rules = [{"host": "auth.example.org", "path_prefixes": ["/login"]}]
    response = client.patch(
        endpoint,
        headers=proctor_headers,
        json={
            "browser": {
                "contest_url": "https://ac.nowcoder.com/acm/contest/100",
                "auth_allowlist": rules,
            }
        },
    )
    assert response.status_code == 200
    bad = client.patch(
        endpoint, headers=proctor_headers, json={"end_at": contest["start_at"], "title": "不会保存"}
    )
    assert bad.status_code == 400
    assert client.get(f"{endpoint}/policy").json()["policy"]["title"] == contest["title"]

    response = client.patch(
        endpoint,
        headers=proctor_headers,
        json={"title": "校赛决赛", "contest_url": "https://ac.nowcoder.com/acm/contest/200"},
    )
    assert response.status_code == 200
    updated = response.json()
    assert updated["title"] == "校赛决赛"
    for field in ("start_at", "end_at", "mode", "screenshot", "public_key_pem", "has_unlock_pin"):
        assert updated[field] == contest[field]
    assert {rule["host"] for rule in updated["browser"]["auth_allowlist"]} == {
        "auth.example.org",
        "www.nowcoder.com",
    }
    nav_paths = updated["browser"]["navigation_allowlist"][0]["path_prefixes"]
    assert "/acm/contest/200" in nav_paths and "/acm/contest/100" not in nav_paths


def test_scheduled_screenshot_settings_patch_and_sign(client, proctor_headers):
    contest = _create_sample_contest(client, proctor_headers)
    endpoint = f"/api/contests/{contest['slug']}"
    response = client.patch(
        endpoint,
        headers=proctor_headers,
        json={
            "screenshot": {
                "enabled": True,
                "interval_sec": 60,
                "jitter_sec": 10,
                "max_width": 1600,
                "quality": 80,
            }
        },
    )
    assert response.status_code == 200
    response = client.patch(
        endpoint,
        headers=proctor_headers,
        json={"screenshot": {"interval_sec": 90, "jitter_sec": 0}},
    )
    assert response.status_code == 200
    expected = {
        "enabled": True,
        "interval_sec": 90,
        "jitter_sec": 0,
        "max_width": 1600,
        "quality": 80,
    }
    assert response.json()["screenshot"] == expected

    invalid = client.patch(
        endpoint,
        headers=proctor_headers,
        json={"screenshot": {"interval_sec": 14}},
    )
    assert invalid.status_code == 422
    envelope = client.get(f"{endpoint}/policy").json()
    assert verify_policy_envelope(envelope, contest["public_key_pem"]) == (True, None)
    assert envelope["policy"]["screenshot"] == expected

    response = client.patch(
        endpoint, headers=proctor_headers, json={"screenshot": {"enabled": False}}
    )
    assert response.status_code == 200
    assert response.json()["screenshot"] == {**expected, "enabled": False}


def test_captain_import_preserves_existing_members_when_omitted(client, proctor_headers):
    contest = _create_sample_contest(client, proctor_headers)
    _import_sample_team(client, proctor_headers)
    endpoint = f"/api/contests/{contest['slug']}/teams"
    original = client.get(endpoint, headers=proctor_headers).json()[0]
    response = client.post(
        f"{endpoint}/import",
        headers=proctor_headers,
        json={
            "teams": [
                {
                    "team_code": original["team_code"],
                    "team_name": "新队名",
                    "captain_student_id": original["captain_student_id"],
                    "captain_name": original["captain_name"],
                }
            ]
        },
    )
    assert response.status_code == 200
    updated = client.get(endpoint, headers=proctor_headers).json()[0]
    assert updated["team_name"] == "新队名"
    assert updated["members"] == original["members"]


def test_captain_only_single_machine_bind_and_resume_same_session(client, proctor_headers):
    _create_sample_contest(client, proctor_headers)
    _import_sample_team(client, proctor_headers)
    consent_at = datetime.now(UTC).isoformat()

    # 非队长成员尝试绑定 -> 403
    non_captain = client.post(
        "/api/client/sessions/bind",
        json={
            "contest_slug": "2026-spring",
            "machine_id": "pc-member",
            "platform": "win32",
            "hostname": "LAB-02",
            "consent_version": "2026.1",
            "consent_accepted_at": consent_at,
            "dev_student_id": "24125023006",
            "dev_display_name": "李四",
        },
    )
    assert non_captain.status_code == 403

    # 队长在主机 A 绑定 -> 200
    bind1 = client.post(
        "/api/client/sessions/bind",
        json={
            "contest_slug": "2026-spring",
            "machine_id": "pc-captain-a",
            "platform": "win32",
            "hostname": "LAB-01",
            "consent_version": "2026.1",
            "consent_accepted_at": consent_at,
            "dev_student_id": "24125023005",
            "dev_display_name": "张三",
        },
    )
    assert bind1.status_code == 200, bind1.text
    b1 = bind1.json()
    assert b1["resumed"] is False
    session_id = b1["session_id"]

    # 同一队伍在另一台机器 B 尝试绑定 -> 409
    second_pc = client.post(
        "/api/client/sessions/bind",
        json={
            "contest_slug": "2026-spring",
            "machine_id": "pc-captain-b",
            "platform": "darwin",
            "hostname": "MAC-02",
            "consent_version": "2026.1",
            "consent_accepted_at": consent_at,
            "dev_student_id": "24125023005",
            "dev_display_name": "张三",
        },
    )
    assert second_pc.status_code == 409

    # 队长在同一主机 A 携带原 session_id 重登 -> 200 且复用同一 session_id
    resumed = client.post(
        "/api/client/sessions/bind",
        json={
            "contest_slug": "2026-spring",
            "machine_id": "pc-captain-a",
            "platform": "win32",
            "hostname": "LAB-01",
            "resume_session_id": session_id,
            "consent_version": "2026.1",
            "consent_accepted_at": consent_at,
            "dev_student_id": "24125023005",
            "dev_display_name": "张三",
        },
    )
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["resumed"] is True
    assert resumed.json()["session_id"] == session_id

    # 监考释放故障设备后，允许队长换到主机 B 且仍复用同一 session_id
    rel = client.post(
        f"/api/monitor/sessions/{session_id}/release-machine", headers=proctor_headers
    )
    assert rel.status_code == 200
    moved = client.post(
        "/api/client/sessions/bind",
        json={
            "contest_slug": "2026-spring",
            "machine_id": "pc-captain-b",
            "platform": "darwin",
            "hostname": "MAC-02",
            "resume_session_id": session_id,
            "consent_version": "2026.1",
            "consent_accepted_at": consent_at,
            "dev_student_id": "24125023005",
            "dev_display_name": "张三",
        },
    )
    assert moved.status_code == 200
    assert moved.json()["session_id"] == session_id


def test_dual_presence_sync_screenshots_and_monitor_overview(client, proctor_headers):
    _create_sample_contest(client, proctor_headers)
    _import_sample_team(client, proctor_headers)
    consent_at = datetime.now(UTC).isoformat()

    bind = client.post(
        "/api/client/sessions/bind",
        json={
            "contest_slug": "2026-spring",
            "machine_id": "pc-01",
            "platform": "linux",
            "hostname": "UBUNTU-01",
            "consent_version": "2026.1",
            "consent_accepted_at": consent_at,
            "dev_student_id": "24125023005",
            "dev_display_name": "张三",
        },
    ).json()
    sid = bind["session_id"]
    sess_headers = {"Authorization": f"Bearer {bind['session_token']}"}

    entries = _build_chain(
        [
            {
                "event_type": "CONSENT_ACCEPTED",
                "occurred_at": consent_at,
                "mono_ms": 1000,
                "detail": {"consent_version": "2026.1"},
            },
            {
                "event_type": "WINDOW_VIOLATION_ENTER",
                "occurred_at": consent_at,
                "mono_ms": 15000,
                "detail": {"rule_id": "ai-chat", "severity": "violation", "title": "DeepSeek"},
            },
            {
                "event_type": "DETECTOR_STATUS",
                "occurred_at": consent_at,
                "mono_ms": 20000,
                "detail": {"detector_status": "UNSUPPORTED", "detector_detail": "Wayland session"},
            },
        ]
    )

    sync_resp = client.post(
        f"/api/client/sessions/{sid}/sync",
        headers=sess_headers,
        json={
            "entries": entries,
            "presence_intervals": [
                {
                    "interval_id": "iv-1",
                    "started_at": consent_at,
                    "ended_at": consent_at,
                    "mono_duration_ms": 60_000,
                    "reason": "active",
                }
            ],
        },
    )
    assert sync_resp.status_code == 200, sync_resp.text
    assert sync_resp.json()["accepted_events"] == 3
    assert sync_resp.json()["chain_tampered"] is False

    hb = client.post(
        f"/api/client/sessions/{sid}/heartbeat",
        headers=sess_headers,
        json={
            "client_mono_ms": 65_000,
            "detector_status": "UNSUPPORTED",
            "detector_detail": "Wayland session",
            "visible_count": 2,
            "visible_windows": [
                {"pid": 1001, "process_name": "CLion", "title": "main.cpp"},
                {"pid": 1002, "process_name": "ChatGPT", "title": "DeepSeek"},
            ],
            "active_violations": [
                {"rule_id": "ai-chat", "process_name": "ChatGPT", "title": "DeepSeek"}
            ],
            "current_url": "https://ac.nowcoder.com/acm/contest/12345",
            "chain_head_hash": entries[-1]["entry_hash"],
            "chain_seq": 3,
        },
    )
    assert hb.status_code == 200, hb.text

    # 静默截图上传与 SHA-256 校验
    fake_jpg = b"\xff\xd8\xff\xe0FAKE-JPEG-BYTES"
    bad_shot = client.post(
        f"/api/client/sessions/{sid}/screenshots",
        headers=sess_headers,
        json={
            "screenshot_id": "shot-bad",
            "captured_at": consent_at,
            "sha256": "f" * 64,
            "content_type": "image/jpeg",
            "image_b64": base64.b64encode(fake_jpg).decode("ascii"),
        },
    )
    assert bad_shot.status_code == 400

    good_shot = client.post(
        f"/api/client/sessions/{sid}/screenshots",
        headers=sess_headers,
        json={
            "screenshot_id": "shot-001",
            "captured_at": consent_at,
            "sha256": sha256_hex(fake_jpg),
            "content_type": "image/jpeg",
            "image_b64": base64.b64encode(fake_jpg).decode("ascii"),
        },
    )
    assert good_shot.status_code == 201, good_shot.text

    # 看板总览与单机详情
    overview = client.get(
        "/api/monitor/contests/2026-spring/overview", headers=proctor_headers
    ).json()
    assert overview["summary"]["online"] == 1
    assert overview["summary"]["with_violations"] == 1
    row = overview["items"][0]["session"]
    assert row["client_mono_ms"] == 65_000
    assert row["violation_count"] == 1
    assert row["detector_status"] == "UNSUPPORTED"
    assert row["screenshot_count"] == 1
    assert row["visible_process_names"] == ["CLion", "ChatGPT"]
    assert row["current_url"] == "https://ac.nowcoder.com/acm/contest/12345"

    detail = client.get(f"/api/monitor/sessions/{sid}", headers=proctor_headers).json()
    assert len(detail["events"]) == 3
    assert len(detail["screenshots"]) == 1
    assert len(detail["session"]["visible_windows"]) == 2

    img_resp = client.get("/api/monitor/screenshots/shot-001", headers=proctor_headers)
    assert img_resp.status_code == 200
    assert img_resp.content == fake_jpg

    # 监考员手动触发立即截图 -> 客户端轮询取到指令 -> 抓拍并带 command_id 上传
    req_shot = client.post(
        f"/api/monitor/sessions/{sid}/request-screenshot", headers=proctor_headers
    )
    assert req_shot.status_code == 200, req_shot.text
    cmd_id = req_shot.json()["command_id"]

    polled = client.get(f"/api/client/sessions/{sid}/commands", headers=sess_headers).json()
    assert len(polled["commands"]) == 1
    assert polled["commands"][0]["command_id"] == cmd_id
    assert polled["commands"][0]["command_type"] == "CAPTURE_SCREENSHOT"

    # 二次轮询不重复下发同一条指令
    assert (
        client.get(f"/api/client/sessions/{sid}/commands", headers=sess_headers).json()["commands"]
        == []
    )

    manual_shot = client.post(
        f"/api/client/sessions/{sid}/screenshots",
        headers=sess_headers,
        json={
            "screenshot_id": "shot-manual-001",
            "captured_at": consent_at,
            "sha256": sha256_hex(fake_jpg),
            "content_type": "image/jpeg",
            "trigger": "manual",
            "command_id": cmd_id,
            "image_b64": base64.b64encode(fake_jpg).decode("ascii"),
        },
    )
    assert manual_shot.status_code == 201, manual_shot.text
    assert manual_shot.json()["trigger"] == "manual"
    detail2 = client.get(f"/api/monitor/sessions/{sid}", headers=proctor_headers).json()
    assert any(
        s["screenshot_id"] == "shot-manual-001" and s["trigger"] == "manual"
        for s in detail2["screenshots"]
    )

    # 单机赛前豁免 + 赛事级赛前豁免开关
    ex = client.post(
        f"/api/monitor/sessions/{sid}/precheck-exemption",
        headers=proctor_headers,
        json={"exempted": True},
    )
    assert ex.status_code == 200 and ex.json()["precheck_exempted"] is True
    polled_after = client.get(f"/api/client/sessions/{sid}/commands", headers=sess_headers).json()
    assert polled_after["precheck_exempted"] is True
    assert polled_after["contest_allow_precheck_bypass"] is False

    patched = client.patch(
        "/api/contests/2026-spring",
        headers=proctor_headers,
        json={"allow_precheck_bypass": True},
    )
    assert patched.status_code == 200 and patched.json()["allow_precheck_bypass"] is True
    polled_after2 = client.get(f"/api/client/sessions/{sid}/commands", headers=sess_headers).json()
    assert polled_after2["contest_allow_precheck_bypass"] is True


def test_offline_report_upload_and_tamper_detection(client, proctor_headers):
    _create_sample_contest(client, proctor_headers, slug="2026-standalone", mode="standalone")
    signed_policy = client.get("/api/contests/2026-standalone/policy").json()

    entries = _build_chain(
        [
            {
                "event_type": "POLICY_LOADED",
                "occurred_at": "2026-05-10T01:00:00Z",
                "mono_ms": 100,
                "detail": {"mode": "standalone"},
            },
            {
                "event_type": "WINDOW_VIOLATION_ENTER",
                "occurred_at": "2026-05-10T01:10:00Z",
                "mono_ms": 600_100,
                "detail": {"rule_id": "ai-chat", "title": "ChatGPT"},
            },
        ]
    )

    report = {
        "schema_version": "0.2.0",
        "exported_at": "2026-05-10T06:00:00Z",
        "signed_policy": signed_policy,
        "session": {
            "session_id": "standalone-sess-1",
            "contest_id": "2026-standalone",
            "mode": "standalone",
            "team_code": "T08",
            "team_name": "离线测试队",
            "student_id": "24125023009",
            "display_name": "王五",
            "machine_id": "offline-pc",
            "platform": "win32",
            "hostname": "PC-08",
            "started_at": "2026-05-10T01:00:00Z",
            "ended_at": "2026-05-10T06:00:00Z",
            "consent_version": "2026.1",
            "consent_accepted_at": "2026-05-10T00:59:55Z",
            "detector_status": "OK",
        },
        "presence_intervals": [],
        "total_client_mono_ms": 18_000_000,
        "screenshots": [],
        "entries": entries,
        "head_hash": entries[-1]["entry_hash"],
    }

    ok_res = client.post("/api/client/reports/upload", json={"report": report}).json()
    assert ok_res["valid"] is True
    assert ok_res["policy_valid"] is True
    assert ok_res["matched_registered_contest"] is True
    assert ok_res["violation_count"] == 1

    # 篡改审计日志中某条记录（试图删掉违规记录）
    tampered = dict(report)
    tampered["entries"] = [entries[0]]
    bad_res = client.post(
        "/api/monitor/reports/verify",
        headers=proctor_headers,
        json={"report": tampered, "persist": False},
    ).json()
    assert bad_res["valid"] is False
    assert bad_res["chain"]["valid"] is False

    reports = client.get(
        "/api/monitor/contests/2026-standalone/reports", headers=proctor_headers
    ).json()
    assert len(reports) == 1
    assert reports[0]["valid"] is True


def test_active_contests_receive_new_default_forbidden_patterns(client, proctor_headers):
    import json

    from sqlmodel import Session, select

    from app import db as db_module
    from app.models import Contest

    contest = _create_sample_contest(client, proctor_headers, slug="legacy-rules")
    with Session(db_module.get_engine()) as session:
        row = session.exec(select(Contest).where(Contest.slug == contest["slug"])).one()
        rules = json.loads(row.forbidden_apps_json)
        ai_rule = next(rule for rule in rules if rule["id"] == "ai-chat")
        ai_rule["process_patterns"] = ["chatgpt", "custom-tool"]
        ai_rule["title_patterns"] = ["chatgpt"]
        row.forbidden_apps_json = json.dumps(rules, ensure_ascii=False)
        session.add(row)
        session.commit()

    db_module.init_db()

    policy = client.get(f"/api/contests/{contest['slug']}/policy").json()["policy"]
    ai_rule = next(rule for rule in policy["forbidden_apps"] if rule["id"] == "ai-chat")
    assert "custom-tool" in ai_rule["process_patterns"]
    assert "workbuddy" in ai_rule["process_patterns"]
    assert "codebuddy" in ai_rule["process_patterns"]
    assert "workbuddy" in ai_rule["title_patterns"]


def test_bind_ignores_stale_resume_session_id_and_avoids_collision(client, proctor_headers):
    _create_sample_contest(client, proctor_headers)
    _import_sample_team(client, proctor_headers)
    client.post(
        "/api/contests/2026-spring/teams/import",
        headers=proctor_headers,
        json={
            "teams": [
                {
                    "team_code": "T02",
                    "team_name": "韶关二队",
                    "captain_student_id": "24125023007",
                    "captain_name": "赵六",
                }
            ]
        },
    )
    consent_at = datetime.now(UTC).isoformat()

    first = client.post(
        "/api/client/sessions/bind",
        json={
            "contest_slug": "2026-spring",
            "machine_id": "shared-lab-pc",
            "platform": "darwin",
            "hostname": "LAB-01",
            "consent_version": "2026.1",
            "consent_accepted_at": consent_at,
            "dev_student_id": "24125023005",
            "dev_display_name": "张三",
        },
    )
    assert first.status_code == 200, first.text
    authoritative_sid = first.json()["session_id"]

    # 本机残留旧的或离线模式生成的 session_id 重登，服务端应平稳恢复原会话而非 409 死锁
    stale_resume = client.post(
        "/api/client/sessions/bind",
        json={
            "contest_slug": "2026-spring",
            "machine_id": "shared-lab-pc",
            "platform": "darwin",
            "hostname": "LAB-01",
            "resume_session_id": "stale-standalone-uuid",
            "consent_version": "2026.1",
            "consent_accepted_at": consent_at,
            "dev_student_id": "24125023005",
            "dev_display_name": "张三",
        },
    )
    assert stale_resume.status_code == 200, stale_resume.text
    assert stale_resume.json()["resumed"] is True
    assert stale_resume.json()["session_id"] == authoritative_sid

    # 公用电脑上第二支队伍首次绑定时携带了上一队的 resume_session_id，不得触发唯一键冲突
    second_team = client.post(
        "/api/client/sessions/bind",
        json={
            "contest_slug": "2026-spring",
            "machine_id": "shared-lab-pc",
            "platform": "darwin",
            "hostname": "LAB-01",
            "resume_session_id": authoritative_sid,
            "consent_version": "2026.1",
            "consent_accepted_at": consent_at,
            "dev_student_id": "24125023007",
            "dev_display_name": "赵六",
        },
    )
    assert second_team.status_code == 200, second_team.text
    assert second_team.json()["session_id"] != authoritative_sid


def test_api_base_url_rejects_nowcoder_host(client, proctor_headers):
    contest = _create_sample_contest(client, proctor_headers)
    bad_patch = client.patch(
        f"/api/contests/{contest['slug']}",
        headers=proctor_headers,
        json={"api_base_url": "https://ac.nowcoder.com/acm/contest/144941"},
    )
    assert bad_patch.status_code == 400
    assert "牛客比赛地址" in bad_patch.json()["detail"]


def test_allow_unregistered_participants_auto_registers_and_keeps_registered_member_guard(
    client, proctor_headers
):
    contest = _create_sample_contest(client, proctor_headers, slug="open-contest")
    _import_sample_team(client, proctor_headers, slug="open-contest")
    consent_at = datetime.now(UTC).isoformat()

    # 默认关闭：未录入人员被拒绝
    denied = client.post(
        "/api/client/sessions/bind",
        json={
            "contest_slug": "open-contest",
            "machine_id": "walkin-pc-1",
            "platform": "win32",
            "hostname": "WALKIN-01",
            "consent_version": contest["consent_version"],
            "consent_accepted_at": consent_at,
            "dev_student_id": "25125099001",
            "dev_display_name": "陈七",
        },
    )
    assert denied.status_code == 403

    # 开启「允许所有未录入人员参加」
    patched = client.patch(
        "/api/contests/open-contest",
        headers=proctor_headers,
        json={"allow_unregistered_participants": True},
    )
    assert patched.status_code == 200
    assert patched.json()["allow_unregistered_participants"] is True

    policy = client.get("/api/contests/open-contest/policy").json()["policy"]
    assert policy["allow_unregistered_participants"] is True

    # 已录入队伍的非队长成员仍不能绕过单队单机自建临时队
    member_try = client.post(
        "/api/client/sessions/bind",
        json={
            "contest_slug": "open-contest",
            "machine_id": "member-pc",
            "platform": "win32",
            "hostname": "MEM-01",
            "consent_version": contest["consent_version"],
            "consent_accepted_at": consent_at,
            "dev_student_id": "24125023006",
            "dev_display_name": "李四",
        },
    )
    assert member_try.status_code == 403
    assert "T01" in member_try.json()["detail"]

    # 未录入人员可直接自动登记并绑定
    walkin = client.post(
        "/api/client/sessions/bind",
        json={
            "contest_slug": "open-contest",
            "machine_id": "walkin-pc-1",
            "platform": "win32",
            "hostname": "WALKIN-01",
            "consent_version": contest["consent_version"],
            "consent_accepted_at": consent_at,
            "dev_student_id": "25125099001",
            "dev_display_name": "陈七",
        },
    )
    assert walkin.status_code == 200, walkin.text
    walkin_data = walkin.json()
    assert walkin_data["resumed"] is False
    assert walkin_data["team"]["team_code"] == "U-25125099001"
    assert walkin_data["team"]["captain_name"] == "陈七"

    # 同一未录入人员在第二台设备登录仍受单机限制
    walkin_second_pc = client.post(
        "/api/client/sessions/bind",
        json={
            "contest_slug": "open-contest",
            "machine_id": "walkin-pc-2",
            "platform": "darwin",
            "hostname": "WALKIN-02",
            "consent_version": contest["consent_version"],
            "consent_accepted_at": consent_at,
            "dev_student_id": "25125099001",
            "dev_display_name": "陈七",
        },
    )
    assert walkin_second_pc.status_code == 409

    # 实时监考总览中正确标出自动登记参赛者与批量抓拍
    overview = client.get(
        "/api/monitor/contests/open-contest/overview", headers=proctor_headers
    ).json()
    assert overview["contest"]["allow_unregistered_participants"] is True
    auto_row = next(i for i in overview["items"] if i["team_code"] == "U-25125099001")
    assert auto_row["is_auto_registered"] is True
    assert auto_row["online_state"] == "online"

    batch_shot = client.post(
        "/api/monitor/contests/open-contest/request-screenshot-all", headers=proctor_headers
    )
    assert batch_shot.status_code == 200
    assert batch_shot.json()["queued_count"] == 1


def test_team_crud_and_contest_delete(client, proctor_headers):
    _create_sample_contest(client, proctor_headers, slug="crud-demo")
    created = client.post(
        "/api/contests/crud-demo/teams",
        headers=proctor_headers,
        json={
            "team_code": "T10",
            "team_name": "测试十队",
            "captain_student_id": "24125023010",
            "captain_name": "周八",
            "members": [
                {"student_id": "24125023010", "display_name": "周八"},
                {"student_id": "24125023011", "display_name": "吴九"},
            ],
        },
    )
    assert created.status_code == 201, created.text
    tid = created.json()["id"]

    updated = client.patch(
        f"/api/contests/crud-demo/teams/{tid}",
        headers=proctor_headers,
        json={
            "team_code": "T10",
            "team_name": "测试十队（改）",
            "captain_student_id": "24125023010",
            "captain_name": "周八",
            "members": [{"student_id": "24125023010", "display_name": "周八"}],
        },
    )
    assert updated.status_code == 200
    assert updated.json()["team_name"] == "测试十队（改）"

    deleted_team = client.delete(
        f"/api/contests/crud-demo/teams/{tid}", headers=proctor_headers
    )
    assert deleted_team.status_code == 200

    deleted_contest = client.delete("/api/contests/crud-demo", headers=proctor_headers)
    assert deleted_contest.status_code == 200
    assert client.get("/api/contests/crud-demo/policy").status_code == 404


def test_min_client_version_enforcement_and_reporting(client, proctor_headers):
    contest = _create_sample_contest(client, proctor_headers, slug="ver-check")
    _import_sample_team(client, proctor_headers, slug="ver-check")
    consent_at = datetime.now(UTC).isoformat()

    # 非法版本号格式与非法下载链接应被拒绝
    bad_ver = client.patch(
        "/api/contests/ver-check",
        headers=proctor_headers,
        json={"min_client_version": "abc"},
    )
    assert bad_ver.status_code == 400
    bad_url = client.patch(
        "/api/contests/ver-check",
        headers=proctor_headers,
        json={"client_download_url": "javascript:alert(1)"},
    )
    assert bad_url.status_code == 400

    # 设置最低版本 0.2.5（支持带 v 前缀自动规范化）
    patched = client.patch(
        "/api/contests/ver-check",
        headers=proctor_headers,
        json={
            "min_client_version": "v0.2.5",
            "client_download_url": "https://github.com/sgu-acw/sgu-acw-contest/releases/latest",
        },
    )
    assert patched.status_code == 200
    assert patched.json()["min_client_version"] == "0.2.5"

    pub = client.get("/api/contests/public").json()
    pub_row = next(c for c in pub if c["slug"] == "ver-check")
    assert pub_row["min_client_version"] == "0.2.5"
    assert pub_row["client_download_url"].startswith("https://")

    policy = client.get("/api/contests/ver-check/policy").json()["policy"]
    assert policy["min_client_version"] == "0.2.5"

    base_bind = {
        "contest_slug": "ver-check",
        "machine_id": "ver-pc-01",
        "platform": "darwin",
        "hostname": "MAC-VER",
        "consent_version": contest["consent_version"],
        "consent_accepted_at": consent_at,
        "dev_student_id": "24125023005",
        "dev_display_name": "张三",
    }

    # 老客户端不传 client_version -> 426 Upgrade Required
    legacy = client.post("/api/client/sessions/bind", json=base_bind)
    assert legacy.status_code == 426
    assert "0.2.5" in legacy.json()["detail"]

    # 版本过低（0.2.4 < 0.2.5）-> 426
    too_old = client.post(
        "/api/client/sessions/bind",
        json={**base_bind, "client_version": "0.2.4"},
    )
    assert too_old.status_code == 426
    assert "0.2.4" in too_old.json()["detail"]

    # 版本达标（0.2.10 >= 0.2.5，验证数值比较而非字典序）-> 200
    ok = client.post(
        "/api/client/sessions/bind",
        json={**base_bind, "client_version": "0.2.10"},
    )
    assert ok.status_code == 200, ok.text
    sid = ok.json()["session_id"]

    overview = client.get(
        "/api/monitor/contests/ver-check/overview", headers=proctor_headers
    ).json()
    assert overview["contest"]["min_client_version"] == "0.2.5"
    assert overview["items"][0]["session"]["client_version"] == "0.2.10"

    detail = client.get(f"/api/monitor/sessions/{sid}", headers=proctor_headers).json()
    assert detail["session"]["client_version"] == "0.2.10"

    # 离线报告验真同样应校验客户端版本
    signed_policy = client.get("/api/contests/ver-check/policy").json()
    entries = _build_chain(
        [
            {
                "event_type": "POLICY_LOADED",
                "occurred_at": "2026-05-10T01:00:00Z",
                "mono_ms": 100,
                "detail": {"mode": "standalone"},
            }
        ]
    )
    base_report = {
        "schema_version": "0.2.0",
        "exported_at": "2026-05-10T02:00:00Z",
        "signed_policy": signed_policy,
        "session": {
            "session_id": "ver-report-1",
            "contest_id": "ver-check",
            "mode": "standalone",
            "team_code": "T01",
            "team_name": "韶关一队",
            "student_id": "24125023005",
            "display_name": "张三",
            "machine_id": "ver-pc-01",
            "platform": "darwin",
            "hostname": "MAC-VER",
            "started_at": "2026-05-10T01:00:00Z",
            "ended_at": "2026-05-10T02:00:00Z",
            "consent_version": contest["consent_version"],
            "consent_accepted_at": consent_at,
            "detector_status": "OK",
            "client_version": "0.2.4",
        },
        "presence_intervals": [],
        "total_client_mono_ms": 60_000,
        "screenshots": [],
        "entries": entries,
        "head_hash": entries[-1]["entry_hash"],
    }
    old_rep = client.post(
        "/api/monitor/reports/verify",
        headers=proctor_headers,
        json={"report": base_report, "persist": False},
    ).json()
    assert old_rep["valid"] is False
    assert any("0.2.4" in e and "0.2.5" in e for e in old_rep["errors"])

    good_report = {
        **base_report,
        "session": {**base_report["session"], "client_version": "0.2.5"},
    }
    good_rep = client.post(
        "/api/monitor/reports/verify",
        headers=proctor_headers,
        json={"report": good_report, "persist": False},
    ).json()
    assert good_rep["valid"] is True


def test_has_contest_password_flag_and_prestart_violations_ignored(client, proctor_headers):
    now = datetime.now(UTC)
    future_start = now + timedelta(minutes=30)
    future_end = now + timedelta(hours=3)
    resp = client.post(
        "/api/contests",
        headers=proctor_headers,
        json={
            "slug": "prestart-flag-test",
            "title": "开赛前过滤与密码标记测试赛",
            "start_at": future_start.isoformat(),
            "end_at": future_end.isoformat(),
            "mode": "assisted",
            "fallback": "pin",
            "api_base_url": "http://127.0.0.1:8095",
            "heartbeat_interval_sec": 15,
            "standalone_unlock_pin": "654321",
            "allow_unregistered_participants": True,
        },
    )
    assert resp.status_code == 201, resp.text
    contest = resp.json()

    # 未配置牛客密码时，签名策略包应明确标记 has_contest_password=False
    policy_before = client.get("/api/contests/prestart-flag-test/policy").json()["policy"]
    assert policy_before["has_contest_password"] is False

    bind = client.post(
        "/api/client/sessions/bind",
        json={
            "contest_slug": "prestart-flag-test",
            "machine_id": "prestart-pc",
            "platform": "darwin",
            "hostname": "MAC-PRE",
            "client_version": "0.2.6",
            "consent_version": contest["consent_version"],
            "consent_accepted_at": now.isoformat(),
            "dev_student_id": "24125023077",
            "dev_display_name": "测试员",
        },
    )
    assert bind.status_code == 200, bind.text
    sid = bind.json()["session_id"]
    sess_headers = {"Authorization": f"Bearer {bind.json()['session_token']}"}
    assert bind.json()["signed_policy"]["policy"]["has_contest_password"] is False

    cmds_before = client.get(f"/api/client/sessions/{sid}/commands", headers=sess_headers).json()
    assert cmds_before["has_contest_password"] is False

    # 配置牛客密码后，轮询指令与心跳均动态返回 has_contest_password=True
    patched = client.patch(
        "/api/contests/prestart-flag-test",
        headers=proctor_headers,
        json={"contest_password": "secret123"},
    )
    assert patched.status_code == 200
    cmds_after = client.get(f"/api/client/sessions/{sid}/commands", headers=sess_headers).json()
    assert cmds_after["has_contest_password"] is True
    overview = client.get(
        "/api/monitor/contests/prestart-flag-test/overview",
        headers=proctor_headers,
    ).json()
    assert overview["contest"]["has_contest_password"] is True
    assert overview["contest"]["contest_password"] == "secret123"

    # 开赛前的心跳违规与开赛前的 WINDOW_VIOLATION_ENTER 事件不计入异常次数
    hb = client.post(
        f"/api/client/sessions/{sid}/heartbeat",
        headers=sess_headers,
        json={
            "client_mono_ms": 5_000,
            "detector_status": "OK",
            "visible_count": 3,
            "active_violations": [{"rule_id": "ai-chat", "process_name": "ChatGPT"}],
            "chain_seq": 0,
            "chain_head_hash": "0" * 64,
        },
    )
    assert hb.status_code == 200
    assert hb.json()["has_contest_password"] is True

    detail_payload = {"rule_id": "ai-chat", "severity": "violation", "process_name": "ChatGPT"}
    entries = _build_chain(
        [
            {
                "event_type": "WINDOW_VIOLATION_ENTER",
                "occurred_at": now.isoformat(),
                "mono_ms": 5_000,
                "detail": detail_payload,
            },
            {
                "event_type": "WINDOW_VIOLATION_ENTER",
                "occurred_at": (future_start + timedelta(minutes=1)).isoformat(),
                "mono_ms": 1_860_000,
                "detail": detail_payload,
            },
        ]
    )
    sync = client.post(
        f"/api/client/sessions/{sid}/sync",
        headers=sess_headers,
        json={"entries": entries, "presence_intervals": []},
    )
    assert sync.status_code == 200, sync.text

    detail = client.get(f"/api/monitor/sessions/{sid}", headers=proctor_headers).json()
    assert detail["session"]["active_violations"] == []
    assert detail["session"]["violation_count"] == 1
    assert detail["session"]["warn_count"] == 0


def test_call_proctor_flow_cooldown_and_acknowledge(client, proctor_headers):
    contest = _create_sample_contest(client, proctor_headers)
    _import_sample_team(client, proctor_headers)
    now = datetime.now(UTC)

    bind = client.post(
        "/api/client/sessions/bind",
        json={
            "contest_slug": contest["slug"],
            "machine_id": "call-proctor-pc",
            "platform": "darwin",
            "hostname": "MAC-CALL",
            "client_version": "0.2.8",
            "consent_version": contest["consent_version"],
            "consent_accepted_at": now.isoformat(),
            "dev_student_id": "24125023005",
            "dev_display_name": "张三",
        },
    )
    assert bind.status_code == 200, bind.text
    sid = bind.json()["session_id"]
    sess_headers = {"Authorization": f"Bearer {bind.json()['session_token']}"}

    # 初始无呼叫记录
    cmds0 = client.get(f"/api/client/sessions/{sid}/commands", headers=sess_headers).json()
    assert cmds0["proctor_call_status"] is None

    # 选手发起呼叫监考 -> 201
    call_resp = client.post(
        f"/api/client/sessions/{sid}/call-proctor",
        headers=sess_headers,
        json={"note": "需要协助检查录屏权限"},
    )
    assert call_resp.status_code == 201, call_resp.text
    call_id = call_resp.json()["call_id"]
    assert call_resp.json()["status"] == "pending"

    # 30 秒内重复呼叫被 429 拦截
    repeat = client.post(
        f"/api/client/sessions/{sid}/call-proctor",
        headers=sess_headers,
        json={},
    )
    assert repeat.status_code == 429

    # 监考总览收到 pending_calls，且会话条目带有 pending_call
    overview = client.get(
        f"/api/monitor/contests/{contest['slug']}/overview",
        headers=proctor_headers,
    ).json()
    assert overview["summary"]["pending_calls"] == 1
    assert len(overview["pending_calls"]) == 1
    assert overview["pending_calls"][0]["call_id"] == call_id
    assert overview["pending_calls"][0]["note"] == "需要协助检查录屏权限"
    assert overview["items"][0]["session"]["pending_call"]["call_id"] == call_id

    # 客户端轮询可见 pending 状态
    cmds1 = client.get(f"/api/client/sessions/{sid}/commands", headers=sess_headers).json()
    assert cmds1["proctor_call_status"] == "pending"

    # 监考人员确认已处理
    ack = client.post(
        f"/api/monitor/calls/{call_id}/acknowledge",
        headers=proctor_headers,
    )
    assert ack.status_code == 200, ack.text
    assert ack.json()["status"] == "acknowledged"

    overview_after = client.get(
        f"/api/monitor/contests/{contest['slug']}/overview",
        headers=proctor_headers,
    ).json()
    assert overview_after["summary"]["pending_calls"] == 0
    assert overview_after["pending_calls"] == []
    assert overview_after["items"][0]["session"]["pending_call"] is None

    # 客户端轮询同步感知监考已收到
    cmds2 = client.get(f"/api/client/sessions/{sid}/commands", headers=sess_headers).json()
    assert cmds2["proctor_call_status"] == "acknowledged"

    # 删除赛事级联清理呼叫记录不报错
    deleted = client.delete(f"/api/contests/{contest['slug']}", headers=proctor_headers)
    assert deleted.status_code == 200, deleted.text
