"""
Server side of multi-OS support: the kiosk launcher / agent downloads for Windows, macOS and Linux.
"""

import io
import os
import shutil
import subprocess
import zipfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from conftest import auth, student_login
from main import (
    _kiosk_script,
    _kiosk_target,
    _kiosk_zip,
    KIOSK_TARGETS,
    POSIX_AGENT_FILES,
)

ROOT = Path(__file__).resolve().parent.parent


def _req(ua=""):
    req = MagicMock()
    req.base_url = "http://10.1.2.3:8000/"
    req.headers = {"user-agent": ua}
    req.client.host = "10.1.2.3"
    return req


def _login(client, live_slot, roll="UAITEST000"):
    r = student_login(
        client, live_slot["exam_lab_id"], roll, password="pw-test", entry="enter-1"
    )
    assert r.status_code == 200, r.text
    return auth(r)


# ---- target detection ------------------------------------------------------------------
@pytest.mark.parametrize(
    "ua,expected",
    [
        (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15",
            "macos",
        ),
        (
            "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/118.0",
            "linux",
        ),
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120",
            "windows",
        ),
        (
            "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36",
            "windows",
        ),  # unsupported device -> legacy default
        ("", "windows"),
    ],
)
def test_target_is_detected_from_user_agent(ua, expected):
    assert _kiosk_target(_req(ua)) == expected


def test_explicit_target_wins_and_aliases_work():
    assert _kiosk_target(_req("Macintosh"), "linux") == "linux"
    assert _kiosk_target(None, "darwin") == "macos"
    assert _kiosk_target(None, "Win32") == "windows"
    with pytest.raises(HTTPException) as exc:
        _kiosk_target(None, "beos")
    assert exc.value.status_code == 400


# ---- v2 retirement of script templates & introduction of ticket / launchfile / installer ----
def test_legacy_script_templates_are_retired_with_410():
    for target in ("macos", "linux", "windows"):
        with pytest.raises(HTTPException) as exc:
            _kiosk_script(_req(), target=target)
        assert exc.value.status_code == 410

    for target in ("macos", "linux", "windows"):
        with pytest.raises(HTTPException) as exc:
            _kiosk_zip(_req(), target=target)
        assert exc.value.status_code == 410


@pytest.mark.parametrize(
    "path",
    [
        "/api/kiosk/launcher.sh",
        "/api/kiosk/launcher.command",
        "/api/kiosk/launcher.bat",
        "/api/kiosk/download?os=linux",
        "/api/kiosk/download",
        "/api/kiosk/launcher.zip",
        "/api/kiosk/launcher.zip?os=macos",
        "/api/kiosk/launcher.zip?os=linux",
    ],
)
def test_generic_launcher_endpoints_return_410_in_v2(client, path):
    r = client.get(path)
    assert r.status_code == 410, r.text


def test_student_launchfile_is_personalised_in_v2(client, live_slot):
    h = _login(client, live_slot)
    assert client.get("/api/student/kiosk-launcher?os=macos", headers=h).status_code == 410
    assert client.get("/api/student/kiosk-zip?os=linux", headers=h).status_code == 410

    lf = client.get("/api/student/kiosk-launchfile", headers=h)
    assert lf.status_code == 200, lf.text
    assert ".examproctor" in lf.headers["content-disposition"]
    assert lf.json()["roll_number"] == "UAITEST000"
    assert lf.json()["ticket"]

    bad_os = client.get("/api/kiosk/installer/beos")
    assert bad_os.status_code == 400


def test_student_launcher_requires_login(client):
    assert client.get("/api/student/kiosk-launcher?os=linux").status_code == 401
    assert client.get("/api/student/kiosk-launchfile").status_code == 401


def test_agent_file_endpoint_is_an_allowlist(client):
    for name in POSIX_AGENT_FILES:
        r = client.get(f"/api/kiosk/agent/{name}")
        assert r.status_code == 200 and b"def " in r.content
    assert client.get("/api/kiosk/agent/server_ca.crt").status_code == 404
    assert client.get("/api/kiosk/agent/..%2Fbackend%2Fconfig.py").status_code in (
        404,
        400,
    )
    assert client.get("/api/kiosk/agent/uai_proctor_agent.exe").status_code == 404


def test_public_platforms_matrix(client):
    d = client.get("/api/public/platforms").json()
    assert [p["id"] for p in d["platforms"]] == list(KIOSK_TARGETS)
    assert (
        all(p["enforcement"] for p in d["platforms"])
        and "browser" in d["browser_only"].lower()
    )


def test_new_agent_events_have_catalogue_entries():
    from exam_service import EVENT_RULES

    assert EVENT_RULES["AGENT_CAPABILITIES"][1] == 0  # informational, never a strike
    assert EVENT_RULES["KEYBOARD_HOOK_UNAVAILABLE"][0] == "HIGH"


def test_posix_binary_endpoints_and_source_blocking(client):
    from main import _find_posix_agent_binary

    for target, ep, ua in (
        (
            "linux",
            "/api/kiosk/exam_proctor_agent_linux",
            "Mozilla/5.0 (X11; Ubuntu; Linux x86_64)",
        ),
        (
            "macos",
            "/api/kiosk/exam_proctor_agent_macos",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
        ),
    ):
        has_bin = _find_posix_agent_binary(target) is not None
        r = client.get(ep)
        if has_bin:
            assert r.status_code == 200
            assert r.headers["content-type"] == "application/octet-stream"
            assert len(r.content) > 100_000
            assert client.get(
                "/api/kiosk/proctor_agent.py", headers={"User-Agent": ua}
            ).status_code == 403
            assert client.get(
                "/api/kiosk/agent/proctor_agent.py", headers={"User-Agent": ua}
            ).status_code == 403
        else:
            assert r.status_code == 404


def test_packager_script_outputs_binary_only_zips(tmp_path):
    """Verify legacy zip packager is removed and v2 native installer build scripts are in place."""
    assert not (ROOT / "scripts" / "package_kiosk_releases.py").exists()
    assert (ROOT / "scripts" / "build_windows_nuitka.ps1").is_file()
    assert (ROOT / "scripts" / "build_macos_installer.sh").is_file()


def test_frontend_detect_platform_touchscreen_windows_and_mobile_blocking():
    node = shutil.which("node")
    api_js = ROOT / "frontend" / "src" / "services" / "api.js"
    if not node or not api_js.is_file():
        pytest.skip("Node or frontend api.js not present")
    js = r"""
import fs from 'node:fs';
const src = fs.readFileSync(process.argv[1], 'utf8');
const match = src.match(/export function detectPlatform\(\) \{[\s\S]*?\n\}/);
const fnCode = match[0].replace('export ', '');
const run = (nav, coarse, anyFine) => {
  const win = { matchMedia: (q) => ({ matches: q.includes('coarse') ? coarse : anyFine }) };
  return new Function('navigator', 'window', fnCode + '; return detectPlatform();')(nav, win);
};
const checks = [
  [run({ userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0', platform: 'Win32', maxTouchPoints: 10, userAgentData: { platform: 'Windows', mobile: false } }, true, false), 'windows'],
  [run({ userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)', platform: 'Win32', maxTouchPoints: 0 }, false, true), 'windows'],
  [run({ userAgent: 'Mozilla/5.0 (X11; Linux x86_64) Chrome/131.0', platform: 'Linux armv8l', maxTouchPoints: 5, userAgentData: { platform: 'Android', mobile: false } }, true, false), 'unsupported'],
  [run({ userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', platform: 'MacIntel', maxTouchPoints: 5 }, true, false), 'unsupported'],
  [run({ userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131.0', platform: 'MacIntel', maxTouchPoints: 5, userAgentData: { platform: 'macOS', mobile: false } }, false, true), 'macos'],
  [run({ userAgent: 'Mozilla/5.0 (X11; CrOS x86_64 14541.0)', platform: 'Linux x86_64', maxTouchPoints: 0 }, false, true), 'unsupported'],
  [run({ userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', platform: 'MacIntel', maxTouchPoints: 0 }, false, true), 'macos'],
  [run({ userAgent: 'Mozilla/5.0 (X11; Linux x86_64)', platform: 'Linux x86_64', maxTouchPoints: 0 }, false, true), 'linux'],
];
for (const [got, exp] of checks) {
  if (got !== exp) { console.error({ got, exp }); process.exit(1); }
}
"""
    r = subprocess.run(
        [node, "--input-type=module", "-e", js, str(api_js)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert r.returncode == 0, r.stderr or r.stdout


def test_installer_endpoint_respects_explicit_format_and_arch(client, tmp_path, monkeypatch):
    """Verify /api/kiosk/installer/{os} serves .msi/.exe/.dmg/.pkg accurately when format= is specified."""
    import main as main_mod

    fake_rel = tmp_path / "proj" / "release-assets"
    fake_rel.mkdir(parents=True, exist_ok=True)
    files = {
        "ExamProctorSetup-x64.exe": b"WIN-STU-EXE",
        "ExamProctor-x64.msi": b"WIN-STU-MSI",
        "ExamProctorFacultySetup-x64.exe": b"WIN-FAC-EXE",
        "ExamProctorFaculty-x64.msi": b"WIN-FAC-MSI",
        "ExamProctor-1.0.0-arm64.pkg": b"MAC-STU-ARM-PKG",
        "ExamProctor-1.0.0-arm64.dmg": b"MAC-STU-ARM-DMG",
        "ExamProctorFaculty-1.0.0-x86_64.dmg": b"MAC-FAC-X64-DMG",
        "ExamProctorFaculty-1.0.0-x86_64.pkg": b"MAC-FAC-X64-PKG",
    }
    for name, body in files.items():
        (fake_rel / name).write_bytes(body)

    fake_root_sub = tmp_path / "proj" / "backend"
    fake_root_sub.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(main_mod, "PROJECT_ROOT", fake_root_sub)

    assert "ExamProctor-x64.msi" in client.get("/api/kiosk/installer/windows?format=msi").headers.get("content-disposition", "")
    assert "ExamProctorSetup-x64.exe" in client.get("/api/kiosk/installer/windows?format=exe").headers.get("content-disposition", "")
    assert "ExamProctorFaculty-x64.msi" in client.get("/api/kiosk/installer/faculty-windows?format=msi").headers.get("content-disposition", "")
    assert "ExamProctor-1.0.0-arm64.dmg" in client.get("/api/kiosk/installer/macos?arch=arm64&format=dmg").headers.get("content-disposition", "")
    assert "ExamProctor-1.0.0-arm64.pkg" in client.get("/api/kiosk/installer/macos?arch=arm64&format=pkg").headers.get("content-disposition", "")
    assert "ExamProctorFaculty-1.0.0-x86_64.pkg" in client.get("/api/kiosk/installer/faculty-macos?arch=x86_64&format=pkg").headers.get("content-disposition", "")
    assert "ExamProctorFaculty-1.0.0-x86_64.dmg" in client.get("/api/kiosk/installer/faculty-macos?arch=x86_64&format=dmg").headers.get("content-disposition", "")
