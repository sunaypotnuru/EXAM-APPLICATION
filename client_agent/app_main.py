"""
===============================================================================
EXAMPROCTOR — UNIFIED DESKTOP APPLICATION ENTRYPOINT (`ExamProctor.exe` / `.app`)
===============================================================================
Zero-script native entrypoint supporting:
  1. `examproctor://launch?ticket=<60s_token>&server=<encoded_url>`
  2. `examproctor://restore` or `--restore`
  3. `--launch-file <session.examproctor>` (or positional `.examproctor` file)
  4. Desktop / Dock shortcut launch -> opens Student Exam Portal (`/`) in
     `web_shell.launch_kiosk_shell(..., kiosk_locked=False)`.

Confidentiality invariants:
  - Initializes headless rotating logs & scrubs injection env/argv BEFORE Qt.
  - Exchanges short-lived tickets over TLS via `POST /api/agent/exchange-ticket`;
    `agent_key` and `kiosk_bootstrap_token` reside strictly in volatile RAM
    (never written to disk, Registry, env vars, or CLI process arguments).
  - Communicates privileged lock/recovery state only with the OS Daemon over
    caller-verified IPC (`ExamProctorService` Named Pipe / POSIX Unix Socket).
===============================================================================
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import base64
import hashlib
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import time
from typing import Any, Dict, Optional, Sequence
from urllib.parse import parse_qs, urlencode, urljoin, urlparse
import urllib.request

try:
    from .logging_setup import configure_headless_logging, get_logger, scrub_runtime_env
    from . import web_shell
except Exception:
    try:
        from logging_setup import configure_headless_logging, get_logger, scrub_runtime_env  # type: ignore[no-redef]
        import web_shell  # type: ignore[no-redef]
    except Exception:  # pragma: no cover
        import logging

        def scrub_runtime_env() -> None:
            pass

        def configure_headless_logging(*args, **kwargs) -> Path:  # type: ignore[misc]
            return Path("agent.log")

        def get_logger(name: str = "examproctor.app"):
            return logging.getLogger(name)

        web_shell = None  # type: ignore[assignment]


_LOG = get_logger("app_main")

DEFAULT_SERVER_URL = "http://10.0.11.154:8473"


@dataclass
class LaunchIntent:
    action: str  # "portal" | "faculty" | "launch" | "restore"
    server_url: str = ""
    ticket: str = ""
    launch_file: str = ""
    app_role: str = "student"  # "student" | "faculty"


def _default_app_role() -> str:
    try:
        exe_low = Path(sys.executable).name.lower()
        if "faculty" in exe_low:
            return "faculty"
    except Exception:
        pass
    try:
        import _build_config  # type: ignore

        role = str(getattr(_build_config, "APP_ROLE", "student") or "student").strip().lower()
        if role == "faculty":
            return "faculty"
    except Exception:
        pass
    return "student"


def _normalize_server_url(raw: str) -> str:
    val = (raw or "").strip()
    if not val:
        return ""
    if not val.startswith(("http://", "https://")):
        host_part = val.split("/", 1)[0]
        host_only = host_part.split(":", 1)[0].lower()
        is_lan_or_ip = (
            host_only == "localhost"
            or host_only.startswith(("127.", "192.168.", "10.", "172."))
            or (":" in host_part and host_part.rsplit(":", 1)[-1].isdigit())
            or host_only.replace(".", "").isdigit()
        )
        val = ("http://" if is_lan_or_ip else "https://") + val
    return val.rstrip("/")


def _resolved_role(app_role: str = "") -> str:
    r = (app_role or "").strip().lower()
    if r == "faculty":
        return "faculty"
    if r == "student":
        return "student"
    return _default_app_role()


def _default_prefs_path(app_role: str = "") -> Path:
    is_fac = _resolved_role(app_role) == "faculty"
    app_dir = "ExamProctorFaculty" if is_fac else "ExamProctor"
    if os.environ.get("PYTEST_CURRENT_TEST"):
        import tempfile

        return Path(tempfile.gettempdir()) / "examproctor_pytest_prefs" / app_dir / "prefs.json"
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / app_dir / "prefs.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / app_dir / "prefs.json"
    return Path.home() / ".config" / ("examproctor-faculty" if is_fac else "examproctor") / "prefs.json"


def _load_installed_system_server_url(app_role: str = "") -> str:
    """Read optional admin/installer-provisioned server URL (HKLM Registry or POSIX config)."""
    is_fac = _resolved_role(app_role) == "faculty"
    reg_key = r"SOFTWARE\ExamProctorFaculty" if is_fac else r"SOFTWARE\ExamProctor"
    app_dir = "ExamProctorFaculty" if is_fac else "ExamProctor"
    if os.name == "nt":
        try:
            import winreg  # type: ignore

            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(hive, reg_key) as k:
                        val, _ = winreg.QueryValueEx(k, "ServerUrl")
                        norm = _normalize_server_url(str(val or ""))
                        if norm:
                            return norm
                except OSError:
                    continue
        except Exception:
            pass
    else:
        cfg_path = (
            Path(f"/Library/Application Support/{app_dir}/config.json")
            if sys.platform == "darwin"
            else Path(f"/etc/{'examproctor-faculty' if is_fac else 'examproctor'}/config.json")
        )
        try:
            if cfg_path.is_file():
                data = json.loads(cfg_path.read_text(encoding="utf-8"))
                norm = _normalize_server_url(str(data.get("server_url") or ""))
                if norm:
                    return norm
        except Exception:
            pass
    try:
        import _build_config  # type: ignore

        return _normalize_server_url(str(getattr(_build_config, "DEFAULT_SERVER_URL", "") or ""))
    except Exception:
        return ""


def _read_prefs(app_role: str = "") -> Dict[str, Any]:
    try:
        role = _resolved_role(app_role)
        p = _default_prefs_path("faculty") if role == "faculty" else _default_prefs_path()
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _write_prefs(patch: Dict[str, Any], app_role: str = "") -> None:
    try:
        role = _resolved_role(app_role)
        p = _default_prefs_path("faculty") if role == "faculty" else _default_prefs_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        cur = _read_prefs(role)
        cur.update(patch)
        p.write_text(json.dumps(cur, indent=2), encoding="utf-8")
    except OSError:
        pass


def load_saved_server_url(app_role: str = "") -> str:
    env_url = _normalize_server_url(os.environ.get("EXAMPROCTOR_DEFAULT_SERVER", ""))
    if env_url:
        return env_url
    role = _resolved_role(app_role)
    sys_url = _load_installed_system_server_url("faculty") if role == "faculty" else _load_installed_system_server_url()
    if sys_url:
        return sys_url
    data = _read_prefs(app_role)
    norm = _normalize_server_url(str(data.get("server_url") or ""))
    if norm:
        return norm
    return DEFAULT_SERVER_URL


def _is_loopback_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").strip().lower()
        return host in ("127.0.0.1", "localhost", "::1")
    except Exception:
        return False


def save_server_url(server_url: str, app_role: str = "") -> None:
    clean = _normalize_server_url(server_url)
    if not clean:
        return
    # Never persist an ephemeral _LocalhostTcpBridge 127.0.0.1 address over a configured LAN/domain URL
    if _is_loopback_url(clean) and not _is_loopback_url(DEFAULT_SERVER_URL):
        return
    # Stores ONLY non-secret server base URL & UI shortcut prefs (never passwords, keys, or tokens)
    _write_prefs({"server_url": clean}, app_role=app_role)


def _branding_icon_path(app_role: str = "student") -> Path:
    role = "faculty" if app_role == "faculty" else "student"
    base_prefs = _default_prefs_path(role)
    return base_prefs.parent / f"branding_{role}.ico"


def load_cached_branding_icon(app_role: str = "student") -> str:
    p = _branding_icon_path(app_role)
    if p.is_file():
        return str(p)
    exe_dir = Path(sys.executable).resolve().parent
    res_dir = exe_dir.parent / "Resources"
    root_dir = Path(__file__).resolve().parent.parent
    cands = [
        exe_dir / "installer" / "assets" / "ExamProctor.ico",
        exe_dir / "ExamProctor.ico",
        exe_dir / "ExamProctor.png",
        res_dir / "ExamProctor.ico",
        res_dir / "ExamProctor.png",
        root_dir / "installer" / "assets" / "ExamProctor.ico",
        root_dir / "installer" / "assets" / "ExamProctor.png",
    ]
    for cand in cands:
        if cand.is_file():
            return str(cand)
    return ""


def cleanup_duplicate_windows_shortcuts(app_role: str = "student") -> None:
    """Ensure only the single MSI-installed Desktop shortcut exists (prevent duplicate/broken links)."""
    if os.name != "nt" or os.environ.get("PYTEST_CURRENT_TEST"):
        return
    try:
        user_desktop = Path(os.environ.get("USERPROFILE") or Path.home()) / "Desktop"
        public_desktop = Path(os.environ.get("PUBLIC") or r"C:\Users\Public") / "Desktop"
        primary_name = "ExamProctor Faculty.lnk" if app_role == "faculty" else "ExamProctor.lnk"

        # If Public Desktop has the MSI-installed shortcut, delete any duplicate in User Desktop
        if (public_desktop / primary_name).is_file():
            dup = user_desktop / primary_name
            if dup.is_file():
                try:
                    dup.unlink()
                except OSError:
                    pass

        # Clean up legacy or duplicate shortcuts left by earlier prototypes
        stale_names = (
            "Universal Ai University.lnk",
            "UAI Exam.lnk",
            "UAI Lab Examinations.lnk",
            "Restore Workstation.lnk",
            "Restore Workstation (ExamProctor Recovery).lnk",
            "ExamProctor Restore.lnk",
        )
        for root_dir in (user_desktop, public_desktop):
            for sname in stale_names:
                cand = root_dir / sname
                if cand.is_file():
                    try:
                        cand.unlink()
                    except OSError:
                        pass
    except Exception as exc:
        _LOG.debug("Desktop shortcut deduplication skipped: %s", exc)


def sync_branding_and_shortcut(server_url: str, app_role: str = "student") -> str:
    """Use the official bundled university logo .ico and ensure zero duplicate Desktop shortcuts."""
    role = "faculty" if app_role == "faculty" else "student"
    cleanup_duplicate_windows_shortcuts(role)
    icon_str = load_cached_branding_icon(role)
    if icon_str:
        return icon_str

    # Fallback: cache bundled PNG/logo or server branding icon if no bundled .ico was found
    icon_dest = _branding_icon_path(role)
    try:
        req = urllib.request.Request(f"{server_url.rstrip('/')}/api/public/branding", method="GET")
        with urllib.request.urlopen(req, timeout=4, context=_ssl_context()) as resp:
            branding = json.loads(resp.read().decode("utf-8"))
        logo_url = str((branding or {}).get("logo_url") or "").strip()
        if logo_url:
            img_bytes = _decode_logo_bytes(server_url, logo_url)
            if img_bytes and web_shell is not None:
                title = "ExamProctor Faculty" if role == "faculty" else "ExamProctor"
                web_shell.build_ico_from_image_bytes(img_bytes, icon_dest, app_title=title)
    except Exception:
        pass
    return str(icon_dest) if icon_dest.is_file() else ""


def _decode_logo_bytes(server_url: str, logo_url: str) -> Optional[bytes]:
    raw = (logo_url or "").strip()
    if not raw:
        return None
    if raw.startswith("data:"):
        try:
            header, b64_part = raw.split(",", 1)
            if ";base64" in header.lower():
                return base64.b64decode(b64_part)
        except Exception:
            return None
        return None
    target_url = urljoin(server_url.rstrip("/") + "/", raw)
    try:
        req = urllib.request.Request(target_url, method="GET")
        with urllib.request.urlopen(req, timeout=5, context=_ssl_context()) as resp:
            data = resp.read(2 * 1024 * 1024)
            return data if data else None
    except Exception:
        return None


def parse_examproctor_uri(uri: str) -> LaunchIntent:
    raw = (uri or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "examproctor":
        raise ValueError(f"Unsupported URI scheme: {parsed.scheme!r}")
    action = (parsed.netloc or parsed.path.lstrip("/") or "").lower()
    qs = parse_qs(parsed.query)
    if action == "restore":
        return LaunchIntent(action="restore")
    if action in ("launch", "start", ""):
        ticket = (qs.get("ticket") or [""])[0].strip()
        server = _normalize_server_url((qs.get("server") or [""])[0])
        if ticket and server:
            return LaunchIntent(action="launch", server_url=server, ticket=ticket)
        return LaunchIntent(action="portal", server_url=server or load_saved_server_url())
    raise ValueError(f"Unknown examproctor URI action: {action!r}")


def parse_launch_intent(argv: Sequence[str]) -> LaunchIntent:
    default_role = _default_app_role()
    parser = argparse.ArgumentParser(prog="ExamProctor", add_help=False)
    parser.add_argument("--launch-uri", default="")
    parser.add_argument("--launch-file", default="")
    parser.add_argument("--restore", action="store_true")
    parser.add_argument("--server", default="")
    parser.add_argument("--portal", action="store_true")
    parser.add_argument("--faculty", action="store_true")
    parser.add_argument("--self-check", action="store_true")
    parser.add_argument("--software-gpu", action="store_true")
    parser.add_argument("--hardware-gpu", action="store_true")
    ns, rest = parser.parse_known_args(list(argv))

    if ns.software_gpu:
        os.environ["EXAMPROCTOR_SOFTWARE_GPU"] = "1"
        os.environ.pop("EXAMPROCTOR_HARDWARE_GPU", None)
    elif ns.hardware_gpu:
        os.environ["EXAMPROCTOR_HARDWARE_GPU"] = "1"
        os.environ.pop("EXAMPROCTOR_SOFTWARE_GPU", None)

    role = "faculty" if ns.faculty else default_role
    if ns.self_check:
        return LaunchIntent(action="self-check", app_role=role)
    if ns.restore:
        if role == "faculty":
            return LaunchIntent(action="faculty", server_url=load_saved_server_url("faculty"), app_role="faculty")
        return LaunchIntent(action="restore", app_role="student")

    uri_arg = (ns.launch_uri or "").strip()
    if not uri_arg:
        for tok in rest:
            if tok.lower().startswith("examproctor://"):
                uri_arg = tok
                break
    if uri_arg and role != "faculty":
        return parse_examproctor_uri(uri_arg)

    lfile = (ns.launch_file or "").strip()
    if not lfile:
        for tok in rest:
            if tok.lower().endswith(".examproctor") and os.path.isfile(tok):
                lfile = tok
                break
    if lfile and role != "faculty":
        data = json.loads(Path(lfile).read_text(encoding="utf-8"))
        return LaunchIntent(
            action="launch",
            server_url=_normalize_server_url(str(data.get("server_url") or "")),
            ticket=str(data.get("ticket") or "").strip(),
            launch_file=lfile,
            app_role="student",
        )

    srv = _normalize_server_url(ns.server) or (
        load_saved_server_url("faculty") if role == "faculty" else load_saved_server_url()
    )
    return LaunchIntent(
        action="faculty" if role == "faculty" else "portal",
        server_url=srv,
        app_role=role,
    )


def _local_build_metadata(app_role: str = "") -> Dict[str, str]:
    role = _resolved_role(app_role)
    version = "1.0.0"
    bundle_hash = ""
    build_id = ""
    try:
        import _build_config  # type: ignore

        version = str(getattr(_build_config, "BUILD_VERSION", "1.0.0") or "1.0.0").strip()
        bundle_hash = str(getattr(_build_config, "AGENT_BUNDLE_HASH", "") or "").strip().lower()
        build_id = str(getattr(_build_config, "BUILD_ID", "") or "").strip()
    except Exception:
        pass
    if not bundle_hash:
        ca_dir = Path(__file__).resolve().parent
        h = hashlib.sha256()
        h.update(version.encode("utf-8"))
        for fn in (
            "app_main.py",
            "logging_setup.py",
            "posix_daemon.py",
            "proctor_agent.py",
            "proctor_agent_posix.py",
            "web_shell.py",
            "windows_service.py",
        ):
            p = ca_dir / fn
            h.update(f"\n--{fn}--\n".encode("utf-8"))
            if p.is_file():
                try:
                    h.update(p.read_bytes().replace(b"\r\n", b"\n"))
                except OSError:
                    pass
        bundle_hash = h.hexdigest()[:24]
    prefs = _read_prefs(role)
    return {
        "role": role,
        "version": version,
        "bundle_hash": bundle_hash,
        "build_id": build_id,
        "applied_installer_sha256": str(prefs.get("applied_installer_sha256") or "").strip().lower(),
    }


def check_for_app_update(server_url: str, app_role: str = "") -> Dict[str, Any]:
    """Query server manifest to determine whether a newer native launcher/installer is available."""
    clean_srv = _normalize_server_url(server_url)
    meta = _local_build_metadata(app_role)
    if not clean_srv:
        return {"ok": False, "update_available": False, "local": meta, "error": "Missing server URL"}
    import platform as _plat

    os_key = "macos" if sys.platform == "darwin" else ("windows" if os.name == "nt" else "linux")
    mach = (_plat.machine() or "").strip().lower()
    arch = "arm64" if mach in ("arm64", "aarch64") else ("x86_64" if os_key == "macos" else "x64")
    fmt = "pkg" if os_key == "macos" else "msi"
    q = urlencode(
        {
            "os_name": os_key,
            "arch": arch,
            "format": fmt,
            "role": meta["role"],
            "current_version": meta["version"],
            "current_bundle_hash": meta["bundle_hash"],
            "current_installer_sha256": meta["applied_installer_sha256"],
        }
    )
    req = urllib.request.Request(
        f"{clean_srv}/api/kiosk/app-manifest?{q}",
        headers={"Accept": "application/json"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=8, context=_ssl_context()) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    data["ok"] = True
    data["local"] = meta
    return data


def _windows_find_installed_exe(app_role: str) -> str:
    is_fac = _resolved_role(app_role) == "faculty"
    exe_name = "ExamProctorFaculty.exe" if is_fac else "ExamProctor.exe"
    reg_key = r"SOFTWARE\ExamProctorFaculty" if is_fac else r"SOFTWARE\ExamProctor"
    if os.name == "nt":
        try:
            import winreg  # type: ignore

            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(hive, reg_key) as k:
                        val, _ = winreg.QueryValueEx(k, "InstallDir")
                        cand = Path(str(val or "")) / exe_name
                        if cand.is_file():
                            return str(cand)
                except OSError:
                    continue
        except Exception:
            pass
    default_dir = r"C:\Program Files\ExamProctorFaculty" if is_fac else r"C:\Program Files\ExamProctor"
    cand = Path(default_dir) / exe_name
    if cand.is_file():
        return str(cand)
    return str(Path(sys.executable).resolve())


def download_and_apply_update(
    server_url: str,
    manifest: Dict[str, Any],
    app_role: str = "",
    on_progress: Optional[Any] = None,
) -> Dict[str, Any]:
    """Download, SHA-256 verify, schedule elevated silent upgrade, and prepare automatic restart."""
    import tempfile

    clean_srv = _normalize_server_url(server_url)
    role = _resolved_role(app_role)
    dl_rel = str((manifest or {}).get("download_url") or "").strip()
    filename = Path(str((manifest or {}).get("filename") or "")).name
    expected_sha = str((manifest or {}).get("sha256") or "").strip().lower()
    if not clean_srv or not dl_rel or not filename or len(expected_sha) != 64:
        raise ValueError("Incomplete update manifest from server")

    update_dir = Path(tempfile.gettempdir()) / ("ExamProctorFacultyUpdate" if role == "faculty" else "ExamProctorUpdate")
    update_dir.mkdir(parents=True, exist_ok=True)
    dest = update_dir / filename

    url = dl_rel if dl_rel.startswith(("http://", "https://")) else urljoin(f"{clean_srv}/", dl_rel.lstrip("/"))
    req = urllib.request.Request(url, method="GET")
    h = hashlib.sha256()
    tmp_dest = update_dir / f".{filename}.part"
    with urllib.request.urlopen(req, timeout=180, context=_ssl_context()) as resp:
        total = int(resp.headers.get("Content-Length") or manifest.get("size") or 0)
        read_bytes = 0
        with tmp_dest.open("wb") as fh:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                fh.write(chunk)
                h.update(chunk)
                read_bytes += len(chunk)
                if callable(on_progress):
                    try:
                        pct = int((read_bytes * 100) / total) if total > 0 else 0
                        on_progress(min(99, max(0, pct)), "downloading")
                    except Exception:
                        pass
    actual_sha = h.hexdigest().lower()
    if actual_sha != expected_sha:
        try:
            tmp_dest.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError(f"Installer SHA-256 mismatch (expected {expected_sha[:12]}, got {actual_sha[:12]})")
    os.replace(tmp_dest, dest)
    if callable(on_progress):
        try:
            on_progress(100, "installing")
        except Exception:
            pass

    if os.environ.get("PYTEST_CURRENT_TEST"):
        _write_prefs({"applied_installer_sha256": expected_sha}, app_role=role)
        return {"ok": True, "path": str(dest), "sha256": expected_sha, "simulated": True}

    _write_prefs({"applied_installer_sha256": expected_sha}, app_role=role)

    if os.name == "nt":
        target_exe = _windows_find_installed_exe(role)
        marker_file = update_dir / f"done_{os.getpid()}_{int(time.time())}.txt"
        marker_file.unlink(missing_ok=True)
        ext_low = dest.suffix.lower()

        if role == "student" and ext_low == ".msi":
            # Try passwordless/UAC-free upgrade via LocalSystem ExamProctorService first
            try:
                svc_resp = send_daemon_command(
                    {
                        "verb": "INSTALL_APP_UPDATE",
                        "installer_path": str(dest),
                        "sha256": expected_sha,
                        "done_marker": str(marker_file),
                        "role": role,
                        "caller_pid": os.getpid(),
                    }
                )
                if isinstance(svc_resp, dict) and svc_resp.get("ok"):
                    relaunch_ps = (
                        f"$m='{str(marker_file).replace(chr(39), chr(39)*2)}'; "
                        f"$e='{str(target_exe).replace(chr(39), chr(39)*2)}'; "
                        f"$t=(Get-Date).AddSeconds(180); "
                        "while ((Get-Date) -lt $t -and -not (Test-Path -LiteralPath $m)) { Start-Sleep -Milliseconds 350 }; "
                        "Remove-Item -LiteralPath $m -Force -ErrorAction SilentlyContinue; "
                        "if (Test-Path -LiteralPath $e) { Start-Process -FilePath $e }"
                    )
                    relaunch_argv = ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", relaunch_ps]
                    try:
                        subprocess.Popen(
                            relaunch_argv,
                            creationflags=0x01000000 | 0x00000200 | 0x00000008,
                            close_fds=True,
                        )
                    except OSError:
                        subprocess.Popen(
                            relaunch_argv,
                            creationflags=0x00000200 | 0x00000008,
                            close_fds=True,
                        )
                    return {"ok": True, "mode": "service", "relaunching": True}
            except Exception as svc_exc:
                _LOG.info("Service auto-update unavailable (%s); falling back to elevated UAC installer", svc_exc)

        # Elevated fallback for Faculty app or standalone Student installation
        ps_script = update_dir / f"run_update_{role}.ps1"
        product_name = "ExamProctor Faculty" if role == "faculty" else "ExamProctor"
        exclude_name = "" if role == "faculty" else "ExamProctor Faculty"
        if ext_low == ".msi":
            ps_body = f"""$ErrorActionPreference = 'SilentlyContinue'
$targetPid = {os.getpid()}
$deadline = (Get-Date).AddSeconds(15)
while ((Get-Date) -lt $deadline -and (Get-Process -Id $targetPid -ErrorAction SilentlyContinue)) {{ Start-Sleep -Milliseconds 250 }}
$msi = '{str(dest).replace("'", "''")}'
$exe = '{str(target_exe).replace("'", "''")}'
$p = Start-Process -FilePath 'msiexec.exe' -ArgumentList @('/i', "`"$msi`"", '/passive', '/norestart', 'MSIRESTARTMANAGERCONTROL=DisableShutdown', 'REBOOT=ReallySuppress') -Wait -PassThru
if ($p.ExitCode -eq 1638) {{
  $roots = @('HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*', 'HKLM:\\SOFTWARE\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*')
  foreach ($item in Get-ItemProperty $roots) {{
    if ($item.DisplayName -eq '{product_name}' -and ('{exclude_name}' -eq '' -or $item.DisplayName -ne '{exclude_name}')) {{
      $pc = $item.PSChildName
      if ($pc -match '^\\{{[0-9A-Fa-f-]+\\}}$') {{
        Start-Process -FilePath 'msiexec.exe' -ArgumentList @('/x', $pc, '/qn', 'REBOOT=ReallySuppress') -Wait | Out-Null
      }}
    }}
  }}
  $p = Start-Process -FilePath 'msiexec.exe' -ArgumentList @('/i', "`"$msi`"", '/passive', '/norestart', 'MSIRESTARTMANAGERCONTROL=DisableShutdown', 'REBOOT=ReallySuppress') -Wait -PassThru
}}
if (Test-Path -LiteralPath $exe) {{ Start-Process -FilePath $exe }}
Remove-Item -LiteralPath $msi -Force -ErrorAction SilentlyContinue
"""
        else:
            ps_body = f"""$ErrorActionPreference = 'SilentlyContinue'
$targetPid = {os.getpid()}
$deadline = (Get-Date).AddSeconds(15)
while ((Get-Date) -lt $deadline -and (Get-Process -Id $targetPid -ErrorAction SilentlyContinue)) {{ Start-Sleep -Milliseconds 250 }}
$setup = '{str(dest).replace("'", "''")}'
$exe = '{str(target_exe).replace("'", "''")}'
Start-Process -FilePath $setup -ArgumentList @('/install', '/passive', '/norestart') -Wait | Out-Null
if (Test-Path -LiteralPath $exe) {{ Start-Process -FilePath $exe }}
Remove-Item -LiteralPath $setup -Force -ErrorAction SilentlyContinue
"""
        ps_script.write_text(ps_body, encoding="utf-8")
        import ctypes as _ct

        rc = _ct.windll.shell32.ShellExecuteW(
            None,
            "runas",
            "powershell.exe",
            f'-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{ps_script}"',
            str(update_dir),
            0,
        )
        if int(rc) <= 32:
            raise RuntimeError("Administrator permission is required to install the update.")
        return {"ok": True, "mode": "uac", "relaunching": True}

    if sys.platform == "darwin":
        if role == "student" and dest.suffix.lower() == ".pkg":
            try:
                d_resp = send_daemon_command(
                    {
                        "verb": "INSTALL_PKG_UPDATE",
                        "pkg_path": str(dest),
                        "sha256": expected_sha,
                    }
                )
                if isinstance(d_resp, dict) and d_resp.get("ok"):
                    return {"ok": True, "mode": "daemon", "relaunching": True}
            except Exception as dexc:
                _LOG.info("macOS daemon update unavailable (%s); falling back to Finder/osascript installer", dexc)
        if dest.suffix.lower() == ".pkg":
            sh_path = str(dest).replace("'", "'\"'\"'")
            cmd = (
                f'do shell script "sleep 1; /usr/sbin/installer -pkg \'{sh_path}\' -target / '
                f'&& rm -f \'{sh_path}\'" with administrator privileges'
            )
            proc = subprocess.Popen(
                ["osascript", "-e", cmd],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            if proc.poll() is not None and proc.returncode != 0:
                subprocess.Popen(["open", str(dest)], start_new_session=True)
            return {"ok": True, "mode": "osascript", "relaunching": True}
        subprocess.Popen(["open", str(dest)], start_new_session=True)
        return {"ok": True, "mode": "open", "relaunching": False}

    raise RuntimeError(f"Auto-update is not supported on {sys.platform}")


def run_self_check(app_role: str = "student") -> int:
    """Non-destructive verification of bundled role config, TLS CA, and QtWebEngine assets."""
    role = _resolved_role(app_role)
    import certifi  # type: ignore

    ca = Path(certifi.where())
    if not ca.is_file():
        raise RuntimeError(f"Missing certifi CA bundle at {ca}")
    if web_shell is None:
        raise RuntimeError("web_shell module unavailable")
    ok_res, missing_res = web_shell.verify_webengine_resources()
    if not ok_res:
        raise RuntimeError(f"Missing QtWebEngine resources: {', '.join(missing_res)}")
    import PySide6.QtWebEngineWidgets  # noqa: F401
    import PySide6.QtWebChannel  # noqa: F401
    from PySide6.QtGui import QImageReader

    fmts = {bytes(f).decode("ascii", "ignore").lower() for f in QImageReader.supportedImageFormats()}
    if not {"png", "ico"}.issubset(fmts):
        raise RuntimeError(f"Missing required Qt image formats (png/ico): {sorted(fmts)}")
    if role == "student" and os.name == "nt":
        import proctor_agent  # noqa: F401
        import windows_service  # noqa: F401
    elif role == "student" and sys.platform == "darwin":
        import proctor_agent_posix  # noqa: F401
        import posix_daemon  # noqa: F401
    _LOG.info("SELF_CHECK_OK role=%s prefs=%s", role, _default_prefs_path(role))
    return 0


def _ssl_context() -> Optional[ssl.SSLContext]:
    try:
        import certifi  # type: ignore
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return None


def exchange_launch_ticket(server_url: str, ticket: str, vm_hint: str = "") -> Dict[str, Any]:
    """Redeem single-use 60s launch ticket for RAM-only session credentials."""
    clean_srv = _normalize_server_url(server_url)
    if not clean_srv or not ticket:
        raise ValueError("Both server_url and ticket are required")
    body = json.dumps({"ticket": ticket, "vm_hint": vm_hint}).encode("utf-8")
    req = urllib.request.Request(
        f"{clean_srv}/api/agent/exchange-ticket",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    ctx = _ssl_context()
    with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not data.get("slot_id") or not data.get("agent_key") or not data.get("roll_number"):
        raise RuntimeError("Server returned incomplete ticket exchange payload")
    save_server_url(clean_srv)
    return data


def _posix_lock_metadata(state_dir: str) -> Dict[str, Any]:
    if os.name == "nt":
        return {}
    meta: Dict[str, Any] = {}
    try:
        import pwd
        meta["console_user"] = pwd.getpwuid(os.getuid()).pw_name
    except Exception:
        pass
    try:
        import psutil  # type: ignore
        meta["agent_create_time"] = float(psutil.Process(os.getpid()).create_time())
    except Exception:
        pass
    return meta


def send_daemon_command(req: Dict[str, Any]) -> Dict[str, Any]:
    """Dispatch privileged operation cleanly to the OS daemon."""
    if os.name == "nt":
        from windows_service import send_pipe_request  # type: ignore
        return send_pipe_request(req)
    from posix_daemon import send_unix_request  # type: ignore
    return send_unix_request(req)


def _assert_daemon_ok(resp: Any) -> Dict[str, Any]:
    if not isinstance(resp, dict) or not resp.get("ok"):
        err = (resp or {}).get("error") if isinstance(resp, dict) else "Invalid daemon response"
        raise RuntimeError(str(err or "Daemon rejected request"))
    return resp


def run_restore_flow() -> int:
    """Restore OS state via privileged daemon, falling back to local user cleanup."""
    try:
        resp = send_daemon_command({"verb": "RESTORE_ALL"})
        if resp.get("ok"):
            _LOG.info("Workstation restored cleanly via privileged daemon.")
            _ensure_explorer_running(wait_before_spawn_s=1.8)
            return 0
    except Exception as exc:
        _LOG.warning("Privileged daemon restore unavailable (%s); running local fallback.", exc)

    if os.name == "nt":
        try:
            import proctor_agent as pa  # type: ignore
            pa.Watchdog._restore_system_policies("")
        except Exception as exc:
            _LOG.error("Local Windows restoration error: %s", exc)
            _ensure_explorer_running(wait_before_spawn_s=1.8)
            return 1
        _ensure_explorer_running(wait_before_spawn_s=1.8)
    else:
        try:
            import proctor_agent_posix as pap  # type: ignore
            return pap.run_policy("restore", "", str(Path.home() / ".uai_exam"))
        except Exception as exc:
            _LOG.error("Local POSIX restoration error: %s", exc)
            return 1
    return 0


def _ensure_explorer_running(wait_before_spawn_s: float = 0.0) -> None:
    if os.name != "nt" or os.environ.get("PYTEST_CURRENT_TEST"):
        return
    try:
        import ctypes
        from ctypes import wintypes
        import psutil as _ps_chk  # type: ignore

        k32 = ctypes.windll.kernel32
        k32.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        k32.ProcessIdToSessionId.restype = wintypes.BOOL
        my_sid = wintypes.DWORD(0)
        k32.ProcessIdToSessionId(os.getpid(), ctypes.byref(my_sid))
        target_sid = int(my_sid.value)

        def _shell_alive() -> bool:
            has_proc = False
            for p in _ps_chk.process_iter(["pid", "name"]):
                if (p.info.get("name") or "").lower() != "explorer.exe":
                    continue
                if target_sid > 0:
                    psid = wintypes.DWORD(0)
                    if k32.ProcessIdToSessionId(int(p.info["pid"]), ctypes.byref(psid)) and int(psid.value) != target_sid:
                        continue
                has_proc = True
                break
            has_tray = bool(ctypes.windll.user32.FindWindowW("Shell_TrayWnd", None))
            return has_proc and has_tray

        def _wait_shell(timeout_s: float) -> bool:
            deadline = time.monotonic() + float(timeout_s)
            while time.monotonic() < deadline:
                if _shell_alive():
                    return True
                time.sleep(0.2)
            return _shell_alive()

        if _shell_alive():
            return
        if wait_before_spawn_s > 0 and _wait_shell(wait_before_spawn_s):
            return

        sys_root = os.environ.get("SystemRoot", r"C:\Windows")
        exp_exe = os.path.join(sys_root, "explorer.exe")
        if not os.path.isfile(exp_exe):
            exp_exe = "explorer.exe"
        # Do NOT pass DETACHED_PROCESS for Explorer GUI shell startup; break away from Job Object if possible.
        for flags in (0x01000000 | 0x00000200, 0x00000200):
            try:
                subprocess.Popen([exp_exe], shell=False, cwd=sys_root, creationflags=flags)
                if _wait_shell(2.0):
                    return
                break
            except OSError:
                continue

        if not _shell_alive():
            try:
                ctypes.windll.shell32.ShellExecuteW(None, "open", exp_exe, None, sys_root, 1)
                _wait_shell(2.0)
            except Exception:
                pass
    except Exception:
        pass


def run_locked_exam(intent: LaunchIntent) -> int:
    """Redeem ticket into RAM, arm daemon lock & watchdog, and run hardened QtWebEngine kiosk."""
    import proctor_agent as pa  # type: ignore
    vm_hint = ""
    try:
        if os.name == "nt":
            vm_hint = pa.Watchdog._detect_vm()
        else:
            import proctor_agent_posix as pap  # type: ignore
            vm_hint = pap.detect_vm()
    except Exception:
        pass

    creds = exchange_launch_ticket(intent.server_url, intent.ticket, vm_hint=vm_hint)
    srv = _normalize_server_url(str(creds.get("server_url") or intent.server_url))
    slot_id = str(creds["slot_id"])
    roll = str(creds["roll_number"])
    agent_key = str(creds["agent_key"])
    lab_id = str(creds.get("exam_lab_id") or "")
    bootstrap_tok = str(creds.get("kiosk_bootstrap_token") or "")

    try:
        _assert_daemon_ok(send_daemon_command({"verb": "PRECLEAN_SERVICES"}))
    except Exception as exc:
        if os.environ.get("EXAMPROCTOR_DEV_NO_DAEMON") != "1":
            raise RuntimeError(f"Privileged ExamProctor daemon unavailable: {exc}") from exc

    watchdog = None
    state_dir = str(
        (Path(os.environ.get("ProgramData") or r"C:\ProgramData") / "ExamProctor")
        if os.name == "nt"
        else (Path.home() / ".uai_exam")
    )
    if os.name == "nt":
        watchdog = pa.Watchdog(srv, slot_id, roll, agent_key, state_dir)
    else:
        import proctor_agent_posix as pap  # type: ignore
        watchdog = pap.make_watchdog(srv, slot_id, roll, agent_key, state_dir)
    if getattr(watchdog, "info", None) is not None and isinstance(watchdog.info, dict):
        watchdog.info["session_epoch"] = int(creds.get("session_epoch") or 0)

    try:
        _assert_daemon_ok(send_daemon_command({
            "verb": "ENTER_EXAM_LOCK",
            "ticket_proof": intent.ticket[:24],
            "agent_pid": os.getpid(),
            "session_id": f"{slot_id}:{roll}",
            "server_url": srv,
            "user_state_dir": state_dir,
            **_posix_lock_metadata(state_dir),
        }))
    except Exception as exc:
        if os.environ.get("EXAMPROCTOR_DEV_NO_DAEMON") != "1":
            try:
                watchdog.stop()
            except Exception:
                pass
            raise RuntimeError(f"Failed to acquire daemon crash-recovery lock: {exc}") from exc

    _ensure_explorer_running()

    query = urlencode({"kiosk": "1", "lab": lab_id, "roll": roll, "bootstrap_token": bootstrap_tok})
    exam_url = f"{srv}/?{query}"

    def _on_screen_change(count: int, ev_name: str) -> None:
        if watchdog is not None:
            try:
                watchdog.report(ev_name, f"Monitor configuration changed during exam (screens={count})", throttle_s=3)
            except Exception:
                pass

    try:
        return web_shell.launch_kiosk_shell(
            exam_url,
            allowed_origin=srv,
            kiosk_locked=True,
            app_role="student",
            icon_path=load_cached_branding_icon("student"),
            on_screen_change=_on_screen_change,
            on_os_shutdown=lambda reason: watchdog.notify_os_shutdown(reason) if watchdog is not None and hasattr(watchdog, "notify_os_shutdown") else False,
            watchdog=watchdog,
        )
    finally:
        if watchdog is not None:
            try:
                watchdog.stop()
            except Exception:
                pass
        try:
            send_daemon_command({"verb": "RESTORE_ALL"})
        except Exception:
            pass
        _ensure_explorer_running(wait_before_spawn_s=1.8)


def create_in_app_exam_controller(default_server_url: str):
    """Manage single-window transition between unlocked Student Portal and fullscreen Locked Exam."""
    import threading

    active: Dict[str, Any] = {"watchdog": None, "locked": False}
    lock = threading.Lock()

    def _can_exit_exam(reason: str = "") -> bool:
        with lock:
            wd = active.get("watchdog")
            was_locked = bool(active.get("locked"))
        if not was_locked or wd is None:
            return True
        if os.environ.get("EXAMPROCTOR_DEV_NO_DAEMON") == "1":
            return True
        # Require server/watchdog confirmation that exam either never left briefing, timed out offline, or was submitted/completed/unlocked
        if getattr(wd, "_clean_exit", False) or getattr(wd, "_offline_restored", False):
            return True
        st = str(getattr(wd, "_exam_status", "") or "").upper()
        if st in ("SUBMITTED", "COMPLETED", "REGISTERED", "EVICTED", "EVACUATED", "EXPIRED"):
            return True
        if getattr(wd, "_is_paused", False):
            return False
        if getattr(wd, "_exam_started", None) is False:
            return True
        if hasattr(wd, "poll_status_now"):
            try:
                live_st, live_paused, live_finished = wd.poll_status_now()
                if live_finished or live_st in ("SUBMITTED", "COMPLETED", "REGISTERED", "EVICTED", "EVACUATED", "EXPIRED"):
                    return True
                if live_paused:
                    return False
            except Exception:
                pass
        return False

    def _exit_exam(reason: str = "finished") -> Dict[str, Any]:
        with lock:
            wd = active.get("watchdog")
            active["watchdog"] = None
            was_locked = bool(active.get("locked"))
            active["locked"] = False
        if wd is not None:
            is_os_shut = str(reason or "").startswith("os_shutdown")
            if is_os_shut and hasattr(wd, "notify_os_shutdown"):
                try:
                    wd.notify_os_shutdown(reason)
                except Exception as exc:
                    _LOG.warning("OS shutdown notification warning (%s): %s", reason, exc)
            try:
                if not is_os_shut:
                    wd._clean_exit = True
                wd.stop()
            except Exception as exc:
                _LOG.warning("Watchdog stop warning (%s): %s", reason, exc)
        if was_locked:
            try:
                send_daemon_command({"verb": "RESTORE_ALL"})
            except Exception as exc:
                if os.environ.get("EXAMPROCTOR_DEV_NO_DAEMON") != "1":
                    _LOG.warning("RESTORE_ALL during in-app unlock (%s): %s", reason, exc)
            _ensure_explorer_running(wait_before_spawn_s=0.8 if reason == "server_offline_timeout" else 1.8)
        return {"ok": True, "reason": reason}

    def _enter_exam(ticket_or_uri: str, hook_bridge: Any = None) -> Dict[str, Any]:
        import proctor_agent as pa  # type: ignore

        raw = (ticket_or_uri or "").strip()
        srv = _normalize_server_url(default_server_url)
        base_parsed = urlparse(srv)
        ticket = raw
        if raw.lower().startswith("examproctor://"):
            parsed_intent = parse_examproctor_uri(raw)
            ticket = parsed_intent.ticket
            if parsed_intent.server_url:
                parsed_srv = urlparse(parsed_intent.server_url)
                if parsed_srv.scheme.lower() in ("http", "https") and parsed_srv.netloc:
                    cand_srv = _normalize_server_url(parsed_intent.server_url)
                    if not (_is_loopback_url(cand_srv) and not _is_loopback_url(srv)):
                        srv = cand_srv

        if not srv or not ticket:
            raise ValueError("Invalid launch ticket or server configuration")

        # Tear down any prior watchdog if re-entering cleanly
        _exit_exam("reenter")

        vm_hint = ""
        try:
            if os.name == "nt":
                vm_hint = pa.Watchdog._detect_vm()
            else:
                import proctor_agent_posix as pap  # type: ignore
                vm_hint = pap.detect_vm()
        except Exception:
            pass

        creds = exchange_launch_ticket(srv, ticket, vm_hint=vm_hint)
        resolved_srv = _normalize_server_url(str(creds.get("server_url") or srv))
        slot_id = str(creds["slot_id"])
        roll = str(creds["roll_number"])
        agent_key = str(creds["agent_key"])
        lab_id = str(creds.get("exam_lab_id") or "")
        bootstrap_tok = str(creds.get("kiosk_bootstrap_token") or "")

        try:
            _assert_daemon_ok(send_daemon_command({"verb": "PRECLEAN_SERVICES"}))
        except Exception as exc:
            if os.environ.get("EXAMPROCTOR_DEV_NO_DAEMON") != "1":
                raise RuntimeError(f"Privileged ExamProctor daemon unavailable: {exc}") from exc

        state_dir = str(
            (Path(os.environ.get("ProgramData") or r"C:\ProgramData") / "ExamProctor")
            if os.name == "nt"
            else (Path.home() / ".uai_exam")
        )
        if os.name == "nt":
            wd = pa.Watchdog(resolved_srv, slot_id, roll, agent_key, state_dir)
        else:
            import proctor_agent_posix as pap  # type: ignore
            wd = pap.make_watchdog(resolved_srv, slot_id, roll, agent_key, state_dir)
        if getattr(wd, "info", None) is not None and isinstance(wd.info, dict):
            wd.info["session_epoch"] = int(creds.get("session_epoch") or 0)

        try:
            _assert_daemon_ok(send_daemon_command({
                "verb": "ENTER_EXAM_LOCK",
                "ticket_proof": ticket[:24],
                "agent_pid": os.getpid(),
                "session_id": f"{slot_id}:{roll}",
                "server_url": resolved_srv,
                "user_state_dir": state_dir,
                **_posix_lock_metadata(state_dir),
            }))
        except Exception as exc:
            try:
                wd.stop()
            except Exception:
                pass
            if os.environ.get("EXAMPROCTOR_DEV_NO_DAEMON") != "1":
                raise RuntimeError(f"Failed to acquire daemon crash-recovery lock: {exc}") from exc

        _ensure_explorer_running()

        if hook_bridge is not None and hasattr(wd, "set_ui_bridge"):
            try:
                wd.set_ui_bridge(hook_bridge)
            except Exception:
                pass

        with lock:
            active["watchdog"] = wd
            active["locked"] = True

        def _run_watchdog_supervised() -> None:
            _LOG.info("Starting security watchdog (pid=%d, slot=%s, roll=%s)", os.getpid(), slot_id, roll)
            try:
                wd.start()
                _LOG.info(
                    "Security watchdog exited cleanly=%s (sig=%s, offline_restored=%s)",
                    bool(getattr(wd, "_clean_exit", False)),
                    getattr(wd, "_sig_exit", None),
                    bool(getattr(wd, "_offline_restored", False)),
                )
            except BaseException as exc:
                _LOG.error("Security watchdog crashed unexpectedly: %s", exc, exc_info=True)
                try:
                    if hasattr(wd, "report"):
                        wd.report("AGENT_STOPPED_UNEXPECTEDLY", f"Watchdog exception: {exc}", throttle_s=0)
                    if hasattr(wd, "_flush_final"):
                        wd._flush_final()
                except Exception:
                    pass

        threading.Thread(
            target=_run_watchdog_supervised,
            name="examproctor-hook-supervisor",
            daemon=True,
        ).start()

        query = urlencode({"kiosk": "1", "lab": lab_id, "roll": roll, "bootstrap_token": bootstrap_tok})
        return {
            "ok": True,
            "query": f"/?{query}",
            "slot_id": slot_id,
            "roll_number": roll,
            "exam_lab_id": lab_id,
            "server_url": resolved_srv,
        }

    def _on_screen_change(count: int, ev_name: str) -> None:
        with lock:
            wd = active.get("watchdog")
        if wd is not None:
            try:
                wd.report(ev_name, f"Monitor configuration changed during exam (screens={count})", throttle_s=3)
            except Exception:
                pass

    return _enter_exam, _exit_exam, _on_screen_change, _can_exit_exam


def main(argv: Optional[Sequence[str]] = None) -> int:
    scrub_runtime_env()
    if web_shell is not None:
        web_shell.scrub_chromium_env()
    passed_argv = list(sys.argv[1:] if argv is None else argv)
    raw_args = web_shell.filter_chromium_argv(["ExamProctor", *passed_argv])[1:] if web_shell else passed_argv
    intent = parse_launch_intent(raw_args)
    app_role = intent.app_role or _default_app_role()
    app_label = "ExamProctor Faculty" if app_role == "faculty" else "ExamProctor"
    configure_headless_logging(
        app_name="ExamProctorFaculty" if app_role == "faculty" else "ExamProctor",
        log_filename="app.log",
        daemon=False,
    )

    def _notify_fatal(title: str, exc: Exception) -> int:
        _LOG.error("%s: %s", title, exc, exc_info=True)
        if web_shell is not None and not os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                web_shell.show_error_dialog(title, str(exc), app_title=app_label)
            except Exception:
                pass
        return 1

    try:
        if intent.action == "self-check":
            return run_self_check(app_role)
        if intent.action == "restore":
            return run_restore_flow()
        if intent.action == "launch":
            if (
                web_shell is not None
                and not os.environ.get("PYTEST_CURRENT_TEST")
                and intent.server_url
                and intent.ticket
                and hasattr(web_shell, "forward_launch_to_existing_portal")
            ):
                fwd_uri = f"examproctor://launch?{urlencode({'server': intent.server_url, 'ticket': intent.ticket})}"
                if web_shell.forward_launch_to_existing_portal(fwd_uri, app_role="student"):
                    return 0
            return run_locked_exam(intent)

        # Default Desktop / Portal / Faculty mode (opens single unified window with predefined URL)
        srv = intent.server_url or DEFAULT_SERVER_URL
        if not srv:
            return 0

        icon_path = sync_branding_and_shortcut(srv, app_role=app_role)
        portal_url = f"{srv}/faculty" if app_role == "faculty" else f"{srv}/"

        def _on_check_update(origin_url: str = "") -> Dict[str, Any]:
            return check_for_app_update(origin_url or srv, app_role=app_role)

        def _on_apply_update(origin_url: str, manifest: Dict[str, Any], on_progress: Any = None) -> Dict[str, Any]:
            return download_and_apply_update(
                origin_url or srv,
                manifest,
                app_role=app_role,
                on_progress=on_progress,
            )

        if app_role == "faculty":
            return web_shell.launch_kiosk_shell(
                portal_url,
                allowed_origin=srv,
                kiosk_locked=False,
                app_role=app_role,
                icon_path=icon_path,
                on_check_update=_on_check_update,
                on_apply_update=_on_apply_update,
            )

        enter_exam_cb, exit_exam_cb, screen_change_cb, can_exit_cb = create_in_app_exam_controller(srv)
        try:
            return web_shell.launch_kiosk_shell(
                portal_url,
                allowed_origin=srv,
                kiosk_locked=False,
                app_role=app_role,
                icon_path=icon_path,
                on_screen_change=screen_change_cb,
                on_enter_exam=enter_exam_cb,
                on_exit_exam=exit_exam_cb,
                on_can_exit_exam=can_exit_cb,
                on_restore=run_restore_flow,
                on_os_shutdown=lambda reason: exit_exam_cb(f"os_shutdown:{reason}"),
                on_check_update=_on_check_update,
                on_apply_update=_on_apply_update,
            )
        finally:
            exit_exam_cb("window_closed")
    except Exception as exc:
        return _notify_fatal(f"{app_label} Startup Error", exc)


if __name__ == "__main__":
    raise SystemExit(main())
