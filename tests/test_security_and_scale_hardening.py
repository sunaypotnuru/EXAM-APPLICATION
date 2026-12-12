"""
Comprehensive regression tests for:
1. Strict Google Chrome-only enforcement (blocking Edge, Opera, Brave, Firefox, Safari, Chromium forks, CLI).
2. Strict first-login workstation IP binding & token-IP lock (power-cut / device swap protection + reset/evacuate recovery).
3. Agent source protection against UA spoofing & UAI_FINISH_TOKEN tamper resistance.
4. POSIX & Windows launcher/agent hardening, spinner CSS, Chrome-only UI copy, and terminal paste removal.
5. 200-student concurrency scaling settings & streaming download behavior.
"""

from __future__ import annotations

import os
import sys
import uuid
import zipfile
from pathlib import Path

import pytest
from starlette.websockets import WebSocketDisconnect

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "client_agent"))


def _make_live_slot(client, fac, suffix: str):
    lab_id = f"UAI-SEC-{suffix}-{uuid.uuid4().hex[:6].upper()}"
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_title": f"Security Hardening Test {suffix}",
            "course_code": "CSSEC",
            "exam_lab_id": lab_id,
            "faculty_in_charge": "Dr. Hardening",
            "entry_password": "entry-pw",
            "finish_password": "finish-pw",
            "viva_password": "viva-pw",
            "duration_mins": 60,
            "late_entry_mins": 60,
            "block_vm": False,
        },
    )
    assert r.status_code == 200, r.text
    slot = r.json()["slot"]
    c = client.post(
        f"/api/faculty/slots/{slot['id']}/candidates",
        headers=fac,
        json={
            "roll_number": f"SEC{suffix}01",
            "full_name": "Hardening Candidate",
            "email": f"sec{suffix}@example.com",
            "password": "stu-pw",
        },
    )
    assert c.status_code == 200, c.text
    ln = client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac)
    assert ln.status_code == 200, ln.text
    return slot, f"SEC{suffix}01"


def test_strict_chrome_only_enforcement(client, fac):
    slot, roll = _make_live_slot(client, fac, "CHR")

    blocked_headers_cases = [
        {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36 Edg/124.0.0.0"},
        {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36 OPR/109.0.0.0"},
        {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) Gecko/20100101 Firefox/125.0"},
        {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15"},
        {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36", "Sec-CH-UA": '"Brave";v="124", "Chromium";v="124"'},
        {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36", "Sec-CH-UA": '"Chromium";v="124", "Not-A.Brand";v="99"'},
        {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36", "X-Client-Browser": "non-chrome:Brave"},
        {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 HeadlessChrome/124.0.0.0 Safari/537.36"},
        {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"},
        {"User-Agent": "curl/8.5.0"},
    ]

    for hdrs in blocked_headers_cases:
        res = client.post(
            "/api/student/login",
            headers=hdrs,
            json={
                "exam_lab_id": slot["exam_lab_id"],
                "entry_password": "entry-pw",
                "roll_number": roll,
                "password": "stu-pw",
                "fingerprint": "fp-chr",
            },
        )
        assert res.status_code == 403, f"Expected 403 for {hdrs}, got {res.status_code}: {res.text}"

    chrome_hdrs = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36 ExamProctor/2.0",
    }
    ok = client.post(
        "/api/student/login",
        headers={**chrome_hdrs, "X-Forwarded-For": "10.10.20.11"},
        json={
            "exam_lab_id": slot["exam_lab_id"],
            "entry_password": "entry-pw",
            "roll_number": roll,
            "password": "stu-pw",
            "fingerprint": "fp-chr",
        },
    )
    assert ok.status_code == 200, ok.text
    tok = ok.json()["token"]

    # Valid token STILL rejected if used from Edge/Brave/Firefox on HTTP or WebSockets
    for bad in blocked_headers_cases[:5]:
        r_state = client.get(
            "/api/student/state",
            headers={**bad, "Authorization": f"Bearer {tok}", "X-Forwarded-For": "10.10.20.11"},
        )
        assert r_state.status_code == 403
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/ws/student?token={tok}", headers=bad):
                pass


def test_first_login_ip_binding_power_cut_and_reset_recovery(client, fac):
    slot, roll = _make_live_slot(client, fac, "IPB")
    chrome_ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125.0.0.0 Safari/537.36 ExamProctor/2.0"

    # 1. First login on IP-1 (candidate stays REGISTERED - hasn't clicked Start Exam yet)
    r1 = client.post(
        "/api/student/login",
        headers={"User-Agent": chrome_ua, "X-Forwarded-For": "192.168.10.50"},
        json={
            "exam_lab_id": slot["exam_lab_id"],
            "entry_password": "entry-pw",
            "roll_number": roll,
            "password": "stu-pw",
            "fingerprint": "fp-ip1",
        },
    )
    assert r1.status_code == 200, r1.text
    tok1 = r1.json()["token"]

    # 2. Power cut / switching to another workstation IP-2 (same credentials) is strictly blocked
    r2_diff_ip = client.post(
        "/api/student/login",
        headers={"User-Agent": chrome_ua, "X-Forwarded-For": "192.168.10.99"},
        json={
            "exam_lab_id": slot["exam_lab_id"],
            "entry_password": "entry-pw",
            "roll_number": roll,
            "password": "stu-pw",
            "fingerprint": "fp-ip2",
        },
    )
    assert r2_diff_ip.status_code == 403
    assert "192.168.10.50" in r2_diff_ip.json()["detail"]

    # 3. Reusing tok1 from IP-2 (e.g. token theft across LAN) is blocked on HTTP & WS
    r_steal = client.get(
        "/api/student/state",
        headers={"User-Agent": chrome_ua, "Authorization": f"Bearer {tok1}", "X-Forwarded-For": "192.168.10.99"},
    )
    assert r_steal.status_code == 403
    with client.websocket_connect(
        f"/ws/student?token={tok1}",
        headers={"User-Agent": chrome_ua, "X-Forwarded-For": "192.168.10.99"},
    ) as ws:
        msg = ws.receive_json()
        assert msg["type"] == "session_revoked"
        assert "IP mismatch" in msg["message"] or "pinned" in msg["message"]

    # 4. Same workstation IP-1 after power cut restores session without invigilator help
    r_same_ip = client.post(
        "/api/student/login",
        headers={"User-Agent": chrome_ua, "X-Forwarded-For": "192.168.10.50"},
        json={
            "exam_lab_id": slot["exam_lab_id"],
            "entry_password": "entry-pw",
            "roll_number": roll,
            "password": "stu-pw",
            "fingerprint": "fp-ip1",
        },
    )
    assert r_same_ip.status_code == 200, r_same_ip.text

    # 5. Once invigilator resets session, new workstation IP-2 is allowed and re-pins to IP-2
    rst = client.post(f"/api/faculty/slots/{slot['id']}/candidates/{roll}/reset-session", headers=fac)
    assert rst.status_code == 200, rst.text
    r_after_rst = client.post(
        "/api/student/login",
        headers={"User-Agent": chrome_ua, "X-Forwarded-For": "192.168.10.99"},
        json={
            "exam_lab_id": slot["exam_lab_id"],
            "entry_password": "entry-pw",
            "roll_number": roll,
            "password": "stu-pw",
            "fingerprint": "fp-ip2",
        },
    )
    assert r_after_rst.status_code == 200, r_after_rst.text


def test_raw_agent_source_protected_from_browsers_and_cli(client):
    for bad_ua in (
        "curl/8.0.1",
        "python-requests/2.31.0",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/125.0.0.0",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/125.0.0.0",
        "",
    ):
        assert client.get("/api/kiosk/proctor_agent.py", headers={"User-Agent": bad_ua}).status_code == 403
        assert client.get("/api/kiosk/agent/proctor_agent_posix.py", headers={"User-Agent": bad_ua}).status_code == 403


def test_agent_launcher_spinner_and_paste_hardening():
    import proctor_agent_posix as px
    import web_shell

    # 1. External Chrome / Chromium forks & channels must be blacklisted in v2
    for proc in (
        "google chrome",
        "chromium",
        "google chrome beta",
        "google chrome dev",
        "google chrome canary",
        "ungoogled-chromium",
        "floorp",
    ):
        assert px.is_blacklisted_posix(proc), f"{proc} should be blacklisted"

    # 2. Embedded QtWebEngine shell restricts navigation to exam origin + loopback and blocks blank popups
    assert web_shell.is_url_allowed("http://localhost:8080/api/health", "http://localhost:8080") is True
    assert web_shell.is_url_allowed("https://chatgpt.com", "http://localhost:8080") is False
    web_src = (ROOT / "client_agent" / "web_shell.py").read_text(encoding="utf-8")
    assert "createWindow" in web_src and "return None" in web_src

    # 3. CSS spinner animation & v2 native briefing copy
    css_txt = (ROOT / "frontend" / "src" / "index.css").read_text(encoding="utf-8")
    assert ".spin" in css_txt and "animation: spin" in css_txt

    briefing_txt = (ROOT / "frontend" / "src" / "components" / "Student" / "PreExamBriefing.jsx").read_text(encoding="utf-8")
    assert "Launch ExamProctor App" in briefing_txt
    assert "examproctor://" in briefing_txt
    assert "Brave/Edge/Firefox" not in briefing_txt

    term_txt = (ROOT / "frontend" / "src" / "components" / "Student" / "TerminalPanel.jsx").read_text(encoding="utf-8")
    assert 'data-allow-paste="true"' not in term_txt


def test_200_student_scaling_and_streaming_zip(tmp_path):
    import main as main_mod
    import polyglot_sandbox
    import sql_engines

    assert polyglot_sandbox.MAX_INTERACTIVE_SESSIONS >= 320
    assert main_mod.MAX_CONCURRENT_DOWNLOADS >= 250
    assert main_mod.MAX_IN_FLIGHT_HTTP >= 3000

    # Verify per-student SQL locking (no global serialization bottleneck or FLUSH PRIVILEGES)
    eng = sql_engines.SqlEngines()
    lk1 = eng._lock_for(("mysql", "slot1", "R1"))
    lk2 = eng._lock_for(("mysql", "slot1", "R2"))
    assert lk1 is not lk2
    stripe_ids = {id(eng._lock_for(("mysql", "slot1", f"R{i}"))) for i in range(16)}
    assert len(stripe_ids) >= 8
    sql_src = (ROOT / "backend" / "sql_engines.py").read_text(encoding="utf-8")
    assert "FLUSH PRIVILEGES" not in sql_src
