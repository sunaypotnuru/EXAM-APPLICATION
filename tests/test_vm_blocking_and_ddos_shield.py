"""
Regression tests for Virtual Machine detection/blocking (Windows, Linux/WSL2,
macOS, WebGL, Agent + Server) and Extreme Request Flood / DDoS Shielding.
"""

import io
import os
import sys
import time
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "client_agent") not in sys.path:
    sys.path.append(str(ROOT / "client_agent"))


@pytest.fixture(autouse=True)
def _clean_shields():
    from main import (
        _override_lockout,
        _unlock_verify_lockout,
        account_lockout,
        ip_limiter,
        login_limiter,
        reset_flood_shield,
        sandbox_limiter,
        slot_limiter,
    )

    reset_flood_shield()
    ip_limiter._hits.clear()
    slot_limiter._hits.clear()
    login_limiter._hits.clear()
    sandbox_limiter._hits.clear()
    account_lockout._failures.clear()
    account_lockout._lockout_until.clear()
    _override_lockout._failures.clear()
    _override_lockout._lockout_until.clear()
    _unlock_verify_lockout._failures.clear()
    _unlock_verify_lockout._lockout_until.clear()
    yield
    reset_flood_shield()
    sandbox_limiter._hits.clear()
    _override_lockout._failures.clear()
    _override_lockout._lockout_until.clear()
    _unlock_verify_lockout._failures.clear()
    _unlock_verify_lockout._lockout_until.clear()


# =============================================================================
# 1. Windows Agent VM Detection (Guest Coverage + Zero Bare-Metal False Positive)
# =============================================================================
def _fake_winreg_factory(tree: dict):
    lower_tree = {k.strip("\\").lower(): v for k, v in tree.items()}

    class FakeKey:
        def __init__(self, path):
            self.path = path.lower()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def OpenKey(_root, subkey, *_args):
        norm = subkey.strip("\\").lower()
        if norm in lower_tree:
            return FakeKey(norm)
        raise OSError(f"Missing key: {subkey}")

    def QueryInfoKey(key):
        node = lower_tree.get(key.path)
        if isinstance(node, dict) and "__values__" in node:
            return (0, len(node["__values__"]), 0)
        return (0, len(node) if isinstance(node, dict) else 0, 0)

    def EnumValue(key, idx):
        node = lower_tree.get(key.path, {})
        vals = node["__values__"] if "__values__" in node else node
        items = list(vals.items())
        if idx >= len(items):
            raise OSError("no more values")
        k, v = items[idx]
        return (k, v, 1)

    def EnumKey(key, idx):
        node = lower_tree.get(key.path, {})
        subkeys = node.get("__subkeys__", []) if isinstance(node, dict) else []
        if idx >= len(subkeys):
            raise OSError("no more subkeys")
        return subkeys[idx]

    def QueryValueEx(key, name):
        node = lower_tree.get(key.path, {})
        vals = node["__values__"] if "__values__" in node else node
        if name in vals:
            return (vals[name], 1)
        raise OSError(f"Missing value: {name}")

    return types.SimpleNamespace(
        HKEY_LOCAL_MACHINE=object(),
        OpenKey=OpenKey,
        QueryInfoKey=QueryInfoKey,
        EnumValue=EnumValue,
        EnumKey=EnumKey,
        QueryValueEx=QueryValueEx,
    )


def test_windows_bare_metal_with_dormant_hyperv_keys_is_not_flagged(monkeypatch):
    import proctor_agent as pa

    # Physical Windows 11 laptops ship dormant vmicheartbeat & vmicrdv with Start=3
    # and may run WSL2/VMware host adapters (00:15:5d, 00:50:56:c0). None may false-positive.
    fake_reg = _fake_winreg_factory(
        {
            r"HARDWARE\Description\System\BIOS": {
                "SystemManufacturer": "HP",
                "SystemProductName": "HP Spectre x360 14",
                "BIOSVendor": "AMI",
            },
            r"SYSTEM\CurrentControlSet\Services\vmicheartbeat": {"Start": 3},
            r"SYSTEM\CurrentControlSet\Services\vmicrdv": {"Start": 3},
            r"SYSTEM\CurrentControlSet\Enum\PCI": {
                "__subkeys__": ["VEN_8086&DEV_A7A0", "VEN_10EC&DEV_525A"]
            },
        }
    )
    monkeypatch.setattr(pa, "IS_WINDOWS", True)
    monkeypatch.setattr(pa, "winreg", fake_reg, raising=False)
    monkeypatch.setitem(sys.modules, "winreg", fake_reg)
    monkeypatch.setattr(pa.os.path, "exists", lambda _p: False)
    monkeypatch.setattr(pa.kernel32, "CreateToolhelp32Snapshot", lambda *_a: 0, raising=False)
    monkeypatch.setattr(pa.uuid, "getnode", lambda: 0x005056C00008)
    assert pa.Watchdog._detect_vm() == ""


@pytest.mark.parametrize(
    "tree,expected",
    [
        (
            {
                r"HARDWARE\Description\System\BIOS": {
                    "SystemManufacturer": "innotek GmbH",
                    "SystemProductName": "VirtualBox",
                }
            },
            "VirtualBox",
        ),
        (
            {
                r"SOFTWARE\Microsoft\Virtual Machine\Guest\Parameters": {
                    "VirtualMachineName": "UbuntuStudentVM"
                }
            },
            "Hyper-V Guest VM",
        ),
        (
            {
                r"SYSTEM\CurrentControlSet\Enum\PCI": {
                    "__subkeys__": ["VEN_15AD&DEV_0405&SUBSYS_040515AD"]
                }
            },
            "VMware",
        ),
        (
            {r"HARDWARE\ACPI\DSDT\QEMU": {}},
            "QEMU/KVM",
        ),
    ],
)
def test_windows_vm_guest_signatures_detected(monkeypatch, tree, expected):
    import proctor_agent as pa

    fake_reg = _fake_winreg_factory(tree)
    monkeypatch.setattr(pa, "IS_WINDOWS", True)
    monkeypatch.setattr(pa, "winreg", fake_reg, raising=False)
    monkeypatch.setitem(sys.modules, "winreg", fake_reg)
    monkeypatch.setattr(pa.os.path, "exists", lambda _p: False)
    monkeypatch.setattr(pa.kernel32, "CreateToolhelp32Snapshot", lambda *_a: 0, raising=False)
    monkeypatch.setattr(pa.uuid, "getnode", lambda: 0xE02E0BE562C7)
    res = pa.Watchdog._detect_vm()
    assert expected.lower() in res.lower(), f"Expected {expected}, got {res!r}"


# =============================================================================
# 2. POSIX (Linux / WSL2 / Container / macOS) VM Detection
# =============================================================================
def test_posix_wsl2_and_macos_hv_detected(monkeypatch):
    import proctor_agent_posix as pap

    # WSL2 check via WSLInterop
    monkeypatch.setattr(pap, "IS_MAC", False)
    monkeypatch.setattr(pap, "_run", lambda cmd, **_kw: (1, ""))
    monkeypatch.setattr(
        pap.os.path,
        "exists",
        lambda p: p == "/proc/sys/fs/binfmt_misc/WSLInterop",
    )
    assert "WSL" in pap.detect_vm()

    # Container check via /.dockerenv
    monkeypatch.setattr(pap.os.path, "exists", lambda p: p == "/.dockerenv")
    assert "Container" in pap.detect_vm()

    # macOS hypervisor guest check (e.g., UTM / Parallels / Apple Virtualization)
    monkeypatch.setattr(pap, "IS_MAC", True)
    monkeypatch.setattr(
        pap,
        "_run",
        lambda cmd, **_kw: (0, "1") if "kern.hv_vmm_present" in cmd else (0, "VirtualMac2,1"),
    )
    assert pap.detect_vm() != ""


# =============================================================================
# 3. End-to-End Server & Policy VM Blocking
# =============================================================================
def test_vm_policy_defaults_and_full_enforcement(client, fac):
    r_stu = client.post(
        "/api/faculty/students",
        headers=fac,
        json={
            "roll_number": "UAIVMTEST01",
            "full_name": "VM Student",
            "year": "2nd Year",
            "password": "vm-pw",
        },
    )
    assert r_stu.status_code == 200

    # Create exam slot WITHOUT specifying block_vm -> MUST default to True
    r_slot = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-VMBLOCK-01",
            "exam_title": "VM Policy Exam",
            "subject_id": "sub-002",
            "faculty_in_charge": "Dr. VM",
            "target_year": "2nd Year",
            "entry_password": "vm-entry",
            "viva_password": "vm-viva",
            "finish_password": "vm-finish",
            "duration_mins": 30,
            "num_sets": 1,
            "require_agent": False,
            "rolls": ["UAIVMTEST01"],
        },
    )
    assert r_slot.status_code == 200, r_slot.text
    slot = r_slot.json()["slot"]
    assert slot["block_vm"] is True
    assert client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac).status_code == 200

    # Public policy endpoint used by kiosk launchers must report True
    pol = client.get(f"/api/public/vm-policy?slot_id={slot['id']}")
    assert pol.status_code == 200 and pol.json()["block_vm"] is True

    # 3a. Browser WebGL VM login must be blocked (HTTP 403)
    bad_login = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": "UAIEXAM-VMBLOCK-01",
            "entry_password": "vm-entry",
            "roll_number": "UAIVMTEST01",
            "password": "vm-pw",
            "fingerprint": "fp-vm-1",
            "vm_hint": "VMware SVGA 3D (WebGL)",
        },
    )
    assert bad_login.status_code == 403, bad_login.text
    assert "virtual machine" in bad_login.json()["detail"].lower()

    # 3b. Agent registration from a VM must be blocked (HTTP 403)
    bad_agent = client.post(
        "/api/agent/register",
        json={
            "exam_lab_id": "UAIEXAM-VMBLOCK-01",
            "entry_password": "vm-entry",
            "roll_number": "UAIVMTEST01",
            "vm_hint": "VirtualBox (Guest)",
        },
    )
    assert bad_agent.status_code == 403, bad_agent.text

    # 3c. Normal bare-metal login succeeds, but start with WebGL VM hint is blocked (403)
    ok_login = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": "UAIEXAM-VMBLOCK-01",
            "entry_password": "vm-entry",
            "roll_number": "UAIVMTEST01",
            "password": "vm-pw",
            "fingerprint": "fp-real",
            "vm_hint": "",
        },
    )
    assert ok_login.status_code == 200, ok_login.text
    tok = ok_login.json()["token"]
    hdr = {"Authorization": f"Bearer {tok}"}

    bad_start = client.post("/api/student/start", headers=hdr, json={"vm_hint": "QEMU/KVM VirGL (WebGL)"})
    assert bad_start.status_code == 403, bad_start.text

    # 3d. Agent registered without pre-check but reporting VM in heartbeat receives cmd == 'vm_blocked'
    ok_agent = client.post(
        "/api/agent/register",
        json={
            "exam_lab_id": "UAIEXAM-VMBLOCK-01",
            "entry_password": "vm-entry",
            "roll_number": "UAIVMTEST01",
        },
    )
    assert ok_agent.status_code == 200
    ak = ok_agent.json()["agent_key"]
    hb = client.post(
        "/api/agent/heartbeat",
        json={
            "slot_id": slot["id"],
            "roll_number": "UAIVMTEST01",
            "agent_key": ak,
            "info": {"vm": "Hyper-V Guest VM (Win11)"},
            "events": [],
        },
    )
    assert hb.status_code == 200
    assert hb.json()["command"] == "vm_blocked"
    assert hb.json()["vm_blocked"] is True

    # 3e. Faculty disabling block_vm allows VDI/VM access cleanly
    upd = client.put(
        f"/api/faculty/slots/{slot['id']}",
        headers=fac,
        json={"block_vm": False},
    )
    assert upd.status_code == 200
    assert client.get(f"/api/public/vm-policy?slot_id={slot['id']}").json()["block_vm"] is False
    allowed_vm_login = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": "UAIEXAM-VMBLOCK-01",
            "entry_password": "vm-entry",
            "roll_number": "UAIVMTEST01",
            "password": "vm-pw",
            "vm_hint": "VMware SVGA (WebGL)",
        },
    )
    assert allowed_vm_login.status_code == 200


# =============================================================================
# 4. 60,000 req/s DDoS Shield & Anti-Malpractice Request Hardening
# =============================================================================
def test_token_bucket_shield_handles_60000_request_flood_in_milliseconds():
    from security import TokenBucketShield

    shield = TokenBucketShield(
        capacity=1500.0,
        refill_per_sec=250.0,
        cooldown_strikes=50,
        cooldown_seconds=5.0,
    )
    t0 = time.perf_counter()
    allowed_count = 0
    rejected_count = 0
    for _ in range(60_000):
        ok, _retry = shield.allow("10.0.22.99")
        if ok:
            allowed_count += 1
        else:
            rejected_count += 1
    elapsed = time.perf_counter() - t0

    assert elapsed < 1.5, f"60k checks took too long: {elapsed:.2f}s"
    assert 1495 <= allowed_count <= 1700
    assert rejected_count >= 58_300

    # Neighbor student workstation IP remains 100% unaffected
    ok_peer, retry_peer = shield.allow("10.0.22.100")
    assert ok_peer is True and retry_peer == 0


def test_http_flood_shield_and_oversized_payload_protection(client):
    # Heavy native installer endpoint has tight per-IP limit (burst=16)
    attacker_hdr = {"X-Forwarded-For": "198.51.100.77"}
    peer_hdr = {"X-Forwarded-For": "198.51.100.88"}

    statuses = [client.head("/api/kiosk/installer/windows", headers=attacker_hdr).status_code for _ in range(25)]
    assert 429 in statuses, f"Expected HTTP 429 flood shed on repeated installer requests, got {statuses}"
    assert statuses[-1] == 429

    # Genuine student from a different IP stays unaffected
    assert client.get("/api/health", headers=peer_hdr).status_code == 200
    assert client.get("/api/public/languages", headers=peer_hdr).status_code == 200

    # Oversized JSON Content-Length (> 8MB) must be rejected at ASGI boundary with 413
    oversized = client.post(
        "/api/student/login",
        headers={**peer_hdr, "Content-Type": "application/json", "Content-Length": str(12 * 1024 * 1024)},
        content=b"{}",
    )
    assert oversized.status_code == 413


@pytest.fixture(scope="module")
def sec_slot(client, fac):
    """Dedicated exam slot for security/anti-malpractice tests so shared live_slot state is unaffected."""
    for i in range(2):
        client.post(
            "/api/faculty/students",
            headers=fac,
            json={
                "roll_number": f"UAISEC{i:03d}",
                "full_name": f"Security Tester {i}",
                "year": "2nd Year",
                "password": "sec-pw",
            },
        )
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-SEC-01",
            "exam_title": "Security Anti-Malpractice Exam",
            "subject_id": "sub-002",
            "faculty_in_charge": "Dr. Sec",
            "target_year": "2nd Year",
            "entry_password": "sec-entry",
            "viva_password": "sec-viva",
            "finish_password": "sec-finish",
            "duration_mins": 30,
            "num_sets": 1,
            "sql_dialect": "sqlite",
            "require_agent": False,
            "rolls": ["UAISEC000", "UAISEC001"],
        },
    )
    assert r.status_code == 200, r.text
    slot = r.json()["slot"]
    r_set = client.put(
        f"/api/faculty/slots/{slot['id']}/papers/SET_A",
        headers=fac,
        json={
            "title": "Security SET_A",
            "description": "Read ints",
            "files": [{"file_path": "sum.py", "file_content": "print(input())\n"}],
            "test_cases": [],
        },
    )
    assert r_set.status_code == 200, r_set.text
    r_launch = client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac)
    assert r_launch.status_code == 200, r_launch.text
    return r_launch.json()


def test_stdin_cap_snapshot_cap_and_telemetry_spoof_rejection(client, sec_slot):
    r_login = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": "UAIEXAM-SEC-01",
            "entry_password": "sec-entry",
            "roll_number": "UAISEC000",
            "password": "sec-pw",
            "fingerprint": "fp-sec",
        },
    )
    assert r_login.status_code == 200, r_login.text
    hdr = {"Authorization": f"Bearer {r_login.json()['token']}"}
    assert client.post("/api/student/start", headers=hdr).status_code == 200

    # Oversized stdin (>512KB) rejected cleanly with 413
    big_run = client.post(
        "/api/student/run",
        headers=hdr,
        json={"entry_file": "sum.py", "stdin": "A" * (600 * 1024)},
    )
    assert big_run.status_code == 413

    # Oversized snapshot upload (>2MB) bounded-read rejected cleanly with 413
    huge_snap = io.BytesIO(b"\xff\xd8\xff\xe0" + b"0" * (2 * 1024 * 1024 + 5000))
    snap_res = client.post(
        "/api/student/snapshot",
        headers=hdr,
        files={"file": ("snap.jpg", huge_snap, "image/jpeg")},
    )
    assert snap_res.status_code == 413

    # Telemetry event spoofing: BROWSER cannot inject SERVER-only events like FACULTY_UNLOCK
    spoof = client.post(
        "/api/student/telemetry",
        headers=hdr,
        json={"event_type": "FACULTY_UNLOCK", "details": {"detail": "self-unlock spoof"}},
    )
    assert spoof.status_code == 200
    from database import repo

    rows = repo.select(
        "security_telemetry",
        {"slot_id": sec_slot["id"], "roll_number": "UAISEC000"},
    )
    assert any(r["event_type"] == "CLIENT_SPOOFED_EVENT" for r in rows)
    assert not any(r["event_type"] == "FACULTY_UNLOCK" and r["source"] == "BROWSER" for r in rows)


def test_ws_run_per_student_concurrency_limit(client, sec_slot, monkeypatch):
    r_login = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": "UAIEXAM-SEC-01",
            "entry_password": "sec-entry",
            "roll_number": "UAISEC001",
            "password": "sec-pw",
            "fingerprint": "fp-ws-limit",
        },
    )
    assert r_login.status_code == 200, r_login.text
    tok = r_login.json()["token"]
    assert client.post(
        "/api/student/start",
        headers={"Authorization": f"Bearer {tok}"},
    ).status_code == 200

    import asyncio
    import threading
    import main as app_main

    hold_ev = threading.Event()

    # Hold ws1 & ws2 open deterministically so the 3rd simultaneous socket always hits the per-student cap (2)
    async def fake_interactive(websocket, *_args, **_kwargs):
        await websocket.send_json({"type": "started", "entry_file": "sum.py"})
        for _ in range(100):
            if hold_ev.is_set():
                break
            await asyncio.sleep(0.05)

    monkeypatch.setattr(app_main.sandbox, "interactive_session", fake_interactive)

    try:
        with client.websocket_connect(f"/ws/run?token={tok}&entry_file=sum.py") as ws1:
            msg1 = ws1.receive_json()
            assert msg1["type"] == "started"
            with client.websocket_connect(f"/ws/run?token={tok}&entry_file=sum.py") as ws2:
                msg2 = ws2.receive_json()
                assert msg2["type"] == "started"
                with client.websocket_connect(f"/ws/run?token={tok}&entry_file=sum.py") as ws3:
                    msg3 = ws3.receive_json()
                    assert msg3["type"] == "error"
                    assert "too many active terminal sessions" in msg3["data"].lower()
    finally:
        hold_ev.set()


def test_mobile_tablet_and_client_hint_desktop_site_blocked(client, sec_slot):
    # Standard mobile / tablet User-Agents and Chromebooks blocked on login
    for hdrs in (
        {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"},
        {"User-Agent": "Mozilla/5.0 (Linux; Android 14; Pixel 8)"},
        {"User-Agent": "Mozilla/5.0 (X11; CrOS x86_64 14541.0.0)"},
        # Android Chrome "Desktop site" spoofing X11 Linux UA but exposing Client Hint / custom header:
        {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)", "Sec-CH-UA-Mobile": "?1"},
        {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)", "Sec-CH-UA-Platform": '"Android"'},
        # iPadOS spoofing Macintosh UA flagged via frontend X-Client-Device header
        {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)", "X-Client-Device": "mobile"},
    ):
        res = client.post(
            "/api/student/login",
            headers=hdrs,
            json={
                "exam_lab_id": "UAIEXAM-SEC-01",
                "entry_password": "sec-entry",
                "roll_number": "UAISEC000",
                "password": "sec-pw",
            },
        )
        assert res.status_code == 403, f"Expected mobile block for {hdrs}, got {res.status_code}"

    # Valid desktop login succeeds, and authenticated calls/WebSockets STILL enforce mobile block
    ok = client.post(
        "/api/student/login",
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0 ExamProctor/2.0"},
        json={
            "exam_lab_id": "UAIEXAM-SEC-01",
            "entry_password": "sec-entry",
            "roll_number": "UAISEC000",
            "password": "sec-pw",
            "fingerprint": "fp-mob-check",
        },
    )
    assert ok.status_code == 200
    tok = ok.json()["token"]
    blocked_state = client.get(
        "/api/student/state",
        headers={"Authorization": f"Bearer {tok}", "Sec-CH-UA-Platform": '"iOS"'},
    )
    assert blocked_state.status_code == 403

    from starlette.websockets import WebSocketDisconnect as _WsDisc
    with pytest.raises(_WsDisc):
        with client.websocket_connect(
            f"/ws/student?token={tok}",
            headers={"Sec-CH-UA-Mobile": "?1"},
        ):
            pass


def test_remote_desktop_and_mirroring_immediate_lock(client, fac):
    client.post(
        "/api/faculty/students",
        headers=fac,
        json={
            "roll_number": "UAIREM001",
            "full_name": "Remote Tester",
            "year": "2nd Year",
            "password": "rem-pw",
        },
    )
    r_slot = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-REM-01",
            "exam_title": "Remote Access Guard",
            "subject_id": "sub-002",
            "faculty_in_charge": "Dr. Remote",
            "target_year": "2nd Year",
            "entry_password": "rem-entry",
            "viva_password": "rem-viva",
            "finish_password": "rem-finish",
            "duration_mins": 30,
            "num_sets": 1,
            "require_agent": False,
            "rolls": ["UAIREM001"],
        },
    )
    assert r_slot.status_code == 200
    slot = r_slot.json()["slot"]
    assert client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac).status_code == 200

    ak_res = client.post(
        "/api/agent/register",
        json={
            "exam_lab_id": "UAIEXAM-REM-01",
            "entry_password": "rem-entry",
            "roll_number": "UAIREM001",
        },
    )
    assert ak_res.status_code == 200
    ak = ak_res.json()["agent_key"]

    # Pre-start heartbeat reporting active remote desktop returns remote_blocked
    hb_pre = client.post(
        "/api/agent/heartbeat",
        json={
            "slot_id": slot["id"],
            "roll_number": "UAIREM001",
            "agent_key": ak,
            "info": {"remote_session": "Windows Remote Desktop (RDP)"},
            "events": [],
        },
    )
    assert hb_pre.status_code == 200
    assert hb_pre.json()["command"] == "remote_blocked"

    # Clean heartbeat allows login & start
    assert client.post(
        "/api/agent/heartbeat",
        json={
            "slot_id": slot["id"],
            "roll_number": "UAIREM001",
            "agent_key": ak,
            "info": {"remote_session": ""},
            "events": [],
        },
    ).json()["command"] == "continue"

    login = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": "UAIEXAM-REM-01",
            "entry_password": "rem-entry",
            "roll_number": "UAIREM001",
            "password": "rem-pw",
        },
    )
    assert login.status_code == 200
    hdr = {"Authorization": f"Bearer {login.json()['token']}"}
    assert client.post("/api/student/start", headers=hdr).status_code == 200

    # Mid-exam phone screen mirroring driver (spacedesk/Duet) triggers immediate 10-pt auto-lock and blocks work
    hb_mid = client.post(
        "/api/agent/heartbeat",
        json={
            "slot_id": slot["id"],
            "roll_number": "UAIREM001",
            "agent_key": ak,
            "info": {"mirroring_drivers": ["spacedesk Graphics Adapter"]},
            "events": [],
        },
    )
    assert hb_mid.status_code == 200
    assert hb_mid.json()["command"] == "locked"

    save_blocked = client.put(
        "/api/student/files",
        headers=hdr,
        json={"files": [{"file_path": "main.py", "file_content": "print(1)"}]},
    )
    assert save_blocked.status_code in (403, 423)


def test_restore_scripts_preserve_canonical_line_endings(client):
    # v2 retires legacy script downloads (410) in favor of examproctor://restore & native recovery daemons
    assert client.get("/api/kiosk/restore").status_code == 410
    assert client.get("/api/kiosk/restore_workstation.sh").status_code == 410
    import app_main

    assert app_main.parse_launch_intent(["--restore"]).action == "restore"


def test_large_upload_hints_match_actual_endpoints():
    from main import _LARGE_UPLOAD_HINTS

    assert "/verify-evidence" in _LARGE_UPLOAD_HINTS
    assert "/student/save" in _LARGE_UPLOAD_HINTS
    assert "/student/files" in _LARGE_UPLOAD_HINTS
    assert "/evidence/verify" not in _LARGE_UPLOAD_HINTS


def test_wrong_entry_password_does_not_lock_candidate_roll(client, fac):
    r_slot = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-ENTRY-LOCK",
            "exam_title": "Entry Password Isolation",
            "faculty_in_charge": "Dr. Proctor",
            "target_year": "2nd Year",
            "entry_password": "correct-entry-pw",
            "viva_password": "viva-pw",
            "finish_password": "finish-pw",
            "duration_mins": 30,
            "num_sets": 1,
            "require_agent": False,
        },
    )
    assert r_slot.status_code == 200
    slot = r_slot.json()["slot"]
    assert (
        client.post(
            f"/api/faculty/slots/{slot['id']}/candidates",
            headers=fac,
            json={"roll_number": "UAIENT001", "full_name": "Entry Test", "password": "pw-entry-1"},
        ).status_code
        == 200
    )
    assert client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac).status_code == 200

    # 7 bad shared entry_password guesses from different IPs must NOT lock UAIENT001 out
    for i in range(7):
        res = client.post(
            "/api/student/login",
            headers={"X-Forwarded-For": f"10.10.0.{i + 10}"},
            json={
                "exam_lab_id": "UAIEXAM-ENTRY-LOCK",
                "entry_password": "wrong-entry-password",
                "roll_number": "UAIENT001",
                "password": "pw-entry-1",
            },
        )
        assert res.status_code == 401

    ok = client.post(
        "/api/student/login",
        headers={"X-Forwarded-For": "10.10.0.99"},
        json={
            "exam_lab_id": "UAIEXAM-ENTRY-LOCK",
            "entry_password": "correct-entry-pw",
            "roll_number": "UAIENT001",
            "password": "pw-entry-1",
        },
    )
    assert ok.status_code == 200

    # Wrong candidate password STILL locks after repeated failures
    for i in range(6):
        client.post(
            "/api/student/login",
            headers={"X-Forwarded-For": f"10.10.1.{i + 10}"},
            json={
                "exam_lab_id": "UAIEXAM-ENTRY-LOCK",
                "entry_password": "correct-entry-pw",
                "roll_number": "UAIENT001",
                "password": f"wrong-pw-{i}",
            },
        )
    locked = client.post(
        "/api/student/login",
        headers={"X-Forwarded-For": "10.10.1.99"},
        json={
            "exam_lab_id": "UAIEXAM-ENTRY-LOCK",
            "entry_password": "correct-entry-pw",
            "roll_number": "UAIENT001",
            "password": "pw-entry-1",
        },
    )
    assert locked.status_code == 429


def test_override_lockout_throttles_brute_force(client, fac):
    r_slot = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-OV-LIMIT",
            "exam_title": "Override Rate Limit",
            "faculty_in_charge": "Dr. Proctor",
            "target_year": "2nd Year",
            "entry_password": "ov-entry",
            "viva_password": "ov-viva-secret",
            "finish_password": "ov-finish-secret",
            "duration_mins": 30,
            "num_sets": 1,
            "require_agent": False,
        },
    )
    assert r_slot.status_code == 200
    slot = r_slot.json()["slot"]
    assert (
        client.post(
            f"/api/faculty/slots/{slot['id']}/candidates",
            headers=fac,
            json={"roll_number": "UAIOV001", "full_name": "Override Test", "password": "pw-ov-1"},
        ).status_code
        == 200
    )
    assert client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac).status_code == 200
    login = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": "UAIEXAM-OV-LIMIT",
            "entry_password": "ov-entry",
            "roll_number": "UAIOV001",
            "password": "pw-ov-1",
        },
    )
    assert login.status_code == 200
    hdr = {"Authorization": f"Bearer {login.json()['token']}"}
    assert client.post("/api/student/start", headers=hdr).status_code == 200

    for i in range(6):
        bad = client.post(
            "/api/student/submit",
            headers=hdr,
            json={"password": f"guess-{i}"},
        )
        assert bad.status_code == 401

    throttled = client.post(
        "/api/student/submit",
        headers=hdr,
        json={"password": "ov-finish-secret"},
    )
    assert throttled.status_code == 429
