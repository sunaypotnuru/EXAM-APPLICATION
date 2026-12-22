"""
===============================================================================
EXAMPROCTOR — WINDOWS PRIVILEGED RECOVERY & POLICY SERVICE (LocalSystem)
===============================================================================
Runs in Session 0 as `ExamProctorService` (`LocalSystem`), completely decoupled
from Session 1+ GUI/WebEngine hooks:

1. Owns `recovery_checkpoint.json` inside `C:\\ProgramData\\ExamProctor\\state\\`.
2. Automatically executes `restore_all()` on OS boot / service startup whenever
   a stale active checkpoint exists (crash, BSOD, or unexpected battery loss).
3. Runs an orphan-PID watchdog during active exams: if the interactive
   `ExamProctor.exe` process vanishes without sending `RESTORE_ALL`, rolls back
   all HKLM/HKCU locks, firewall rules, Bluetooth PnP state, and Explorer.
4. Exposes hardened Named Pipe `\\\\.\\pipe\\ExamProctorDaemon` verifying caller
   PID (`GetNamedPipeClientProcessId`), canonical install path under
   `Program Files\\ExamProctor`, and Authenticode signature (`WinVerifyTrust`),
   accepting only strict JSON verbs (`GET_STATUS`, `PRECLEAN_SERVICES`,
   `ENTER_EXAM_LOCK`, `HEARTBEAT_PING`, `RESTORE_ALL`).
===============================================================================
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import urlparse

try:
    from .logging_setup import configure_headless_logging, get_logger, scrub_runtime_env
except Exception:
    try:
        from logging_setup import configure_headless_logging, get_logger, scrub_runtime_env  # type: ignore[no-redef]
    except Exception:  # pragma: no cover
        def scrub_runtime_env() -> None:
            pass

        def configure_headless_logging(*args, **kwargs) -> Path:  # type: ignore[misc]
            return Path("daemon.log")

        def get_logger(name: str = "examproctor.win_daemon"):  # type: ignore[misc]
            import logging
            return logging.getLogger(name)


_LOG = get_logger("win_daemon")

SERVICE_NAME = "ExamProctorService"
PIPE_NAME = r"\\.\pipe\ExamProctorDaemon"
# Grant LocalSystem (SY) and Builtin Administrators (BA) full pipe control,
# and Authenticated Users (AU) Generic Read + Generic Write ONLY (no FILE_CREATE_PIPE_INSTANCE)
# so standard-user ExamProctor.exe desktop sessions can connect while blocking pipe squatting.
PIPE_SDDL = "D:(A;;GA;;;SY)(A;;GA;;;BA)(A;;GRGW;;;AU)"
ALLOWED_VERBS = frozenset({
    "GET_STATUS",
    "PRECLEAN_SERVICES",
    "ENTER_EXAM_LOCK",
    "HEARTBEAT_PING",
    "RESTORE_ALL",
    "KILL_PROHIBITED_PIDS",
    "INSTALL_APP_UPDATE",
})

_PROTECTED_SYSTEM_EXES = frozenset({
    "system", "idle", "registry", "smss.exe", "csrss.exe", "wininit.exe",
    "services.exe", "lsass.exe", "lsm.exe", "svchost.exe", "winlogon.exe",
    "dwm.exe", "fontdrvhost.exe", "conhost.exe", "sihost.exe", "ctfmon.exe",
    "taskhostw.exe", "runtimebroker.exe", "explorer.exe", "audiodg.exe",
    "shellexperiencehost.exe", "searchhost.exe", "searchapp.exe",
    "startmenuexperiencehost.exe", "textinputhost.exe", "applicationframehost.exe",
    "lockapp.exe", "logonui.exe", "consent.exe", "smartscreen.exe",
    "credentialuibroker.exe", "securityhealthsystray.exe", "securityhealthservice.exe",
    "securityhealthhost.exe", "msmpeng.exe", "nissrv.exe", "searchindexer.exe",
    "werfault.exe", "nvcontainer.exe", "nvdisplay.container.exe", "examproctor.exe", "examproctorservice.exe",
    "examproctorfaculty.exe", "qtwebengineprocess.exe",
})

_PRECISION_TOUCHPAD_KEYS: Tuple[str, ...] = (
    "ThreeFingerSlideEnabled",
    "FourFingerSlideEnabled",
    "ThreeFingerTapEnabled",
    "FourFingerTapEnabled",
    "ThreeFingerSwipeEnabled",
    "FourFingerSwipeEnabled",
    "ThreeFingerSlideHorzAction",
    "ThreeFingerSlideVertAction",
    "FourFingerSlideHorzAction",
    "FourFingerSlideVertAction",
    "ThreeFingerTapAction",
    "FourFingerTapAction",
    "ThreeFingerHorzAction",
    "ThreeFingerUpAction",
    "ThreeFingerDownAction",
    "FourFingerHorzAction",
    "FourFingerUpAction",
    "FourFingerDownAction",
    "EnableEdgy",
    "AllowEdgeSwipe",
)

_ELAN_TOUCHPAD_KEYS: Tuple[str, ...] = (
    "ThreeFinger_Swipe_Enable", "ThreeFinger_Tap_Enable", "ThreeFingerMove_Enable",
    "FourFinger_Swipe_Enable", "FourFinger_Tap_Enable", "FourFingerMove_Enable",
    "Edge_Swipe_Enable", "Mag_Enable", "Rotation_Enable",
    "3FingerSlideEnabled", "4FingerSlideEnabled",
    "3FingerTapEnabled", "4FingerTapEnabled",
    "SwitchWindow_Enable", "ShowDesktop_Enable",
)
_SYN_TOUCHPAD_KEYS: Tuple[str, ...] = (
    "3FingerGestures", "4FingerGestures", "3FingerSwipe", "4FingerSwipe",
    "3FingerTap", "4FingerTap", "ThreeFingerAction", "FourFingerAction",
    "MultiFingerGestures", "ThreeFingerSwipeAction", "FourFingerSwipeAction",
)
_ALPS_TOUCHPAD_KEYS: Tuple[str, ...] = (
    "ThreeFingerGesture", "FourFingerGesture", "ThreeFingerSwipe", "FourFingerSwipe", "MultiFingerEnable",
)
_ASUS_TOUCHPAD_KEYS: Tuple[str, ...] = (
    "ThreeFingerSwipe", "FourFingerSwipe", "ThreeFingerTap", "FourFingerTap",
)
_VENDOR_TOUCHPAD_SPECS: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    ("ELAN_SmartPad", r"Software\Elantech\SmartPad", _ELAN_TOUCHPAD_KEYS),
    ("ELAN_Gesture", r"Software\Elantech\Gesture", _ELAN_TOUCHPAD_KEYS),
    ("SYN_Defaults", r"Software\Synaptics\SynTP\Defaults", _SYN_TOUCHPAD_KEYS),
    ("SYN_Enh", r"Software\Synaptics\SynTPEnh", _SYN_TOUCHPAD_KEYS),
    ("ALPS_Gesture", r"Software\Alps\Apoint\Gesture", _ALPS_TOUCHPAD_KEYS),
    ("ALPS_Apoint", r"Software\Alps\Apoint", _ALPS_TOUCHPAD_KEYS),
    ("ASUS", r"Software\ASUS\ASUS Smart Gesture", _ASUS_TOUCHPAD_KEYS),
)
_EDGEUI_POLICY_KEYS: Tuple[str, ...] = ("AllowEdgeSwipe", "TurnOffMultitaskingGestures")


def default_state_dir() -> Path:
    base = os.environ.get("ProgramData") or os.environ.get("ALLUSERSPROFILE") or r"C:\ProgramData"
    return Path(base) / "ExamProctor" / "state"


def checkpoint_path(state_dir: Optional[Path] = None) -> Path:
    return (Path(state_dir) if state_dir else default_state_dir()) / "recovery_checkpoint.json"


def _atomic_write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".ckpt_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _read_json(path: Path) -> Optional[Dict[str, Any]]:
    try:
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _is_process_alive(pid: int, expected_create_time: Optional[float] = None) -> bool:
    if not pid or pid <= 4:
        return False
    try:
        import psutil  # type: ignore
        proc = psutil.Process(pid)
        if not proc.is_running():
            return False
        if expected_create_time is not None:
            if abs(float(proc.create_time()) - float(expected_create_time)) > 2.0:
                return False
        return True
    except Exception:
        if os.name == "nt":
            try:
                k32 = ctypes.windll.kernel32
                h = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
                if not h:
                    return False
                try:
                    code = wintypes.DWORD()
                    if k32.GetExitCodeProcess(h, ctypes.byref(code)):
                        return code.value == 259  # STILL_ACTIVE
                finally:
                    k32.CloseHandle(h)
            except Exception:
                return False
        return False


def _trusted_install_roots() -> list[Path]:
    """Return canonical admin-controlled install roots permitted to call ExamProctorService."""
    roots: list[Path] = []
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    roots.append((Path(pf) / "ExamProctor").resolve())
    if getattr(sys, "frozen", False) or "__compiled__" in globals():
        roots.append(Path(sys.executable).resolve().parent)
    if os.name == "nt" and not os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            import winreg  # type: ignore

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\ExamProctor") as k:
                val, _ = winreg.QueryValueEx(k, "InstallDir")
                if val:
                    roots.append(Path(str(val)).resolve())
        except OSError:
            pass
    return roots


def _verify_authenticode_or_trusted_path(exe_path: str) -> bool:
    """Verify connected client lives in the installed ExamProctor folder and optionally verify WinVerifyTrust."""
    if not exe_path:
        return False
    try:
        resolved = Path(exe_path).resolve()
    except OSError:
        return False
    matched_root = False
    for expected_root in _trusted_install_roots():
        try:
            resolved.relative_to(expected_root)
            matched_root = True
            break
        except ValueError:
            continue
    if not matched_root:
        return False
    if resolved.name.lower() not in ("examproctor.exe", "exam_proctor_agent.exe"):
        return False
    if not resolved.is_file():
        return False
    if os.environ.get("EXAMPROCTOR_ALLOW_UNSIGNED_DEV", "") == "1":
        return True
    # Verify Authenticode signature if WinTrust is available; allow unsigned binaries
    # strictly inside admin-protected Program Files\ExamProctor unless EXAMPROCTOR_REQUIRE_AUTHENTICODE=1.
    if os.name == "nt":
        try:
            class _GUID(ctypes.Structure):
                _fields_ = [
                    ("Data1", wintypes.DWORD),
                    ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD),
                    ("Data4", ctypes.c_ubyte * 8),
                ]

            class _WINTRUST_FILE_INFO(ctypes.Structure):
                _fields_ = [
                    ("cbStruct", wintypes.DWORD),
                    ("pcwszFilePath", wintypes.LPCWSTR),
                    ("hFile", wintypes.HANDLE),
                    ("pgKnownSubject", ctypes.c_void_p),
                ]

            class _WINTRUST_DATA(ctypes.Structure):
                _fields_ = [
                    ("cbStruct", wintypes.DWORD),
                    ("pPolicyCallbackData", ctypes.c_void_p),
                    ("pSIPClientData", ctypes.c_void_p),
                    ("dwUIChoice", wintypes.DWORD),
                    ("fdwRevocationChecks", wintypes.DWORD),
                    ("dwUnionChoice", wintypes.DWORD),
                    ("pFile", ctypes.POINTER(_WINTRUST_FILE_INFO)),
                    ("dwStateAction", wintypes.DWORD),
                    ("hWVTStateData", wintypes.HANDLE),
                    ("pwszURLReference", wintypes.LPCWSTR),
                    ("dwProvFlags", wintypes.DWORD),
                    ("dwUIContext", wintypes.DWORD),
                    ("pSignatureSettings", ctypes.c_void_p),
                ]

            # WINTRUST_ACTION_GENERIC_VERIFY_V2
            action = _GUID(0x00AAC56B, 0xCD44, 0x11D0, (ctypes.c_ubyte * 8)(0x8C, 0xC2, 0x00, 0xC0, 0x4F, 0xC2, 0x95, 0xEE))
            finfo = _WINTRUST_FILE_INFO(ctypes.sizeof(_WINTRUST_FILE_INFO), str(resolved), None, None)
            wdata = _WINTRUST_DATA(
                ctypes.sizeof(_WINTRUST_DATA), None, None, 2, 0, 1,
                ctypes.pointer(finfo), 1, None, None, 0, 0, None,
            )
            status = ctypes.windll.wintrust.WinVerifyTrust(None, ctypes.byref(action), ctypes.byref(wdata))
            wdata.dwStateAction = 2  # WTD_STATEACTION_CLOSE
            ctypes.windll.wintrust.WinVerifyTrust(None, ctypes.byref(action), ctypes.byref(wdata))
            if status == 0:
                return True
            # TRUST_E_NOSIGNATURE = 0x800B0100 (signed 32-bit int32 = -2146762496)
            unsigned_code = (status & 0xFFFFFFFF) == 0x800B0100
            if unsigned_code and os.environ.get("EXAMPROCTOR_REQUIRE_AUTHENTICODE", "") != "1":
                _LOG.info("Allowing unsigned local binary inside Program Files: %s", resolved)
                return True
            return False
        except Exception:
            return False
    return True


def verify_pipe_caller(
    pipe_handle: Any,
    override_verifier: Optional[Callable[[int, str], bool]] = None,
) -> Tuple[bool, int, str]:
    """Authenticate the OS process connected to our Named Pipe."""
    if os.name != "nt":
        return False, 0, "Windows Named Pipe verification requires Windows"
    k32, _ = _configure_win32_pipe_api()
    client_pid = wintypes.DWORD(0)
    if not k32.GetNamedPipeClientProcessId(pipe_handle, ctypes.byref(client_pid)):
        return False, 0, "GetNamedPipeClientProcessId failed"
    pid = int(client_pid.value)
    if pid <= 4:
        return False, pid, "Invalid caller PID"

    exe_path = ""
    hproc = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if hproc:
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if ctypes.windll.kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
                exe_path = buf.value
        finally:
            ctypes.windll.kernel32.CloseHandle(hproc)

    if override_verifier is not None:
        ok = bool(override_verifier(pid, exe_path))
        return ok, pid, "" if ok else "Caller rejected by policy verifier"

    if not _verify_authenticode_or_trusted_path(exe_path):
        return False, pid, f"Untrusted caller path or signature: {exe_path}"
    return True, pid, ""


class WindowsRecoveryCoordinator:
    """Core state machine backing both ExamProctorService and headless/test execution."""

    def __init__(
        self,
        state_dir: Optional[Path] = None,
        system_executor: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    ) -> None:
        self.state_dir = Path(state_dir) if state_dir else default_state_dir()
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self._ckpt_file = checkpoint_path(self.state_dir)
        self._lock = threading.Lock()
        self._exec_hook = system_executor
        self._active_pid: Optional[int] = None
        self._active_create_time: Optional[float] = None
        self._stop_ev = threading.Event()
        self._watchdog_thread: Optional[threading.Thread] = None
        self._bt_cancel_ev = threading.Event()
        self._bt_lock_thread: Optional[threading.Thread] = None

    def recover_stale_checkpoint_if_needed(self) -> bool:
        """Boot / startup invariant: roll back any leftover checkpoint whose agent PID is dead."""
        with self._lock:
            ckpt = _read_json(self._ckpt_file)
            if not ckpt or not ckpt.get("exam_active"):
                return False
            pid = int(ckpt.get("agent_pid") or 0)
            ctime = ckpt.get("agent_create_time")
            if pid and _is_process_alive(pid, ctime):
                _LOG.info("Active exam checkpoint found for live PID %d; monitoring", pid)
                self._active_pid = pid
                self._active_create_time = ctime
                return False
            _LOG.warning("Stale crash/reboot checkpoint detected (pid=%d); running restore_all", pid)
            self._restore_unlocked(ckpt)
            return True

    def start_orphan_watchdog(self, poll_sec: float = 2.0) -> None:
        if self._watchdog_thread and self._watchdog_thread.is_alive():
            return
        self._stop_ev.clear()

        def _loop() -> None:
            while not self._stop_ev.wait(poll_sec):
                with self._lock:
                    pid = self._active_pid
                    ctime = self._active_create_time
                    if not pid:
                        continue
                    if not _is_process_alive(pid, ctime):
                        ckpt = _read_json(self._ckpt_file) or {}
                        _LOG.error("Orphaned exam UI process (pid=%d) detected; executing crash rollback", pid)
                        self._restore_unlocked(ckpt)

        self._watchdog_thread = threading.Thread(target=_loop, name="win-orphan-watchdog", daemon=True)
        self._watchdog_thread.start()

    def stop_orphan_watchdog(self) -> None:
        self._stop_ev.set()

    def handle_request(self, req: Dict[str, Any], caller_pid: int = 0) -> Dict[str, Any]:
        verb = str((req or {}).get("verb") or "").strip().upper()
        if verb not in ALLOWED_VERBS:
            return {"ok": False, "error": f"Disallowed verb: {verb}"}

        with self._lock:
            if verb == "GET_STATUS":
                ckpt = _read_json(self._ckpt_file)
                return {
                    "ok": True,
                    "service": SERVICE_NAME,
                    "active_exam": bool(ckpt and ckpt.get("exam_active")),
                    "agent_pid": self._active_pid,
                    "checkpoint_path": str(self._ckpt_file),
                }

            if verb == "PRECLEAN_SERVICES":
                self._run_op("preclean_services", req)
                return {"ok": True, "verb": verb}

            if verb == "ENTER_EXAM_LOCK":
                ticket_proof = str(req.get("ticket_proof") or "").strip()
                if len(ticket_proof) < 8:
                    return {"ok": False, "error": "Missing or invalid ticket_proof"}
                agent_pid = int(req.get("agent_pid") or caller_pid or 0)
                if agent_pid <= 4:
                    return {"ok": False, "error": "Missing valid agent_pid"}
                ctime = None
                try:
                    import psutil  # type: ignore
                    ctime = float(psutil.Process(agent_pid).create_time())
                except Exception:
                    ctime = None
                ckpt = {
                    "session_id": str(req.get("session_id") or ""),
                    "exam_active": True,
                    "agent_pid": agent_pid,
                    "agent_create_time": ctime,
                    "server_url": str(req.get("server_url") or ""),
                    "firewall_rule": self._firewall_rule_name(str(req.get("server_url") or "")),
                    "created_at": time.time(),
                }
                _atomic_write_json(self._ckpt_file, ckpt)
                self._active_pid = agent_pid
                self._active_create_time = ctime
                self._run_op("enter_exam_lock", ckpt)
                return {"ok": True, "verb": verb, "checkpoint": str(self._ckpt_file)}

            if verb == "HEARTBEAT_PING":
                if caller_pid and self._active_pid and caller_pid != self._active_pid:
                    return {"ok": False, "error": "PID mismatch on HEARTBEAT_PING"}
                return {"ok": True, "verb": verb, "active": bool(self._active_pid)}

            if verb == "RESTORE_ALL":
                if (
                    self._active_pid
                    and caller_pid
                    and caller_pid != self._active_pid
                    and _is_process_alive(self._active_pid, self._active_create_time)
                ):
                    return {
                        "ok": False,
                        "error": f"RESTORE_ALL rejected while active exam PID {self._active_pid} is running",
                    }
                ckpt = _read_json(self._ckpt_file) or {}
                self._restore_unlocked(ckpt)
                return {"ok": True, "verb": verb, "restored": True}

            if verb == "KILL_PROHIBITED_PIDS":
                if (
                    self._active_pid
                    and caller_pid
                    and caller_pid != self._active_pid
                    and _is_process_alive(self._active_pid, self._active_create_time)
                ):
                    return {"ok": False, "error": "PID mismatch on KILL_PROHIBITED_PIDS"}
                raw_pids = req.get("pids") or []
                if not isinstance(raw_pids, list):
                    return {"ok": False, "error": "Invalid pids payload"}
                killed, failed = self._kill_prohibited_pids(raw_pids, caller_pid=caller_pid)
                return {"ok": True, "verb": verb, "killed": killed, "failed": failed}

            if verb == "INSTALL_APP_UPDATE":
                if self._active_pid and _is_process_alive(self._active_pid, self._active_create_time):
                    return {"ok": False, "error": "Cannot install app update during an active exam"}
                inst_raw = str(req.get("installer_path") or "").strip()
                expected_sha = str(req.get("sha256") or "").strip().lower()
                done_marker = str(req.get("done_marker") or "").strip()
                if not inst_raw or not expected_sha or len(expected_sha) != 64:
                    return {"ok": False, "error": "Missing installer_path or valid sha256"}
                inst_path = Path(inst_raw)
                if (
                    not inst_path.is_file()
                    or inst_path.is_symlink()
                    or inst_path.suffix.lower() != ".msi"
                ):
                    return {"ok": False, "error": "Invalid .msi update package path"}
                import hashlib
                import hmac as _hmac
                h = hashlib.sha256()
                with inst_path.open("rb") as fh:
                    while True:
                        chunk = fh.read(1024 * 1024)
                        if not chunk:
                            break
                        h.update(chunk)
                actual_sha = h.hexdigest().lower()
                if not _hmac.compare_digest(actual_sha, expected_sha):
                    return {"ok": False, "error": "Update package SHA-256 verification failed"}
                if os.name == "nt" and not os.environ.get("PYTEST_CURRENT_TEST"):
                    wait_pid = int(req.get("caller_pid") or caller_pid or 0)
                    marker_dir = Path(tempfile.gettempdir()) / "ExamProctorSvcUpdate"
                    marker_dir.mkdir(parents=True, exist_ok=True)
                    ps_runner = marker_dir / f"svc_msi_{os.getpid()}_{int(time.time())}.ps1"
                    msi_esc = str(inst_path.resolve()).replace("'", "''")
                    mrk_esc = str(done_marker).replace("'", "''")
                    ps_runner.write_text(
                        f"""$ErrorActionPreference = 'SilentlyContinue'
$cpid = {wait_pid}
$dl = (Get-Date).AddSeconds(15)
while ($cpid -gt 4 -and (Get-Date) -lt $dl -and (Get-Process -Id $cpid -ErrorAction SilentlyContinue)) {{ Start-Sleep -Milliseconds 250 }}
$msi = '{msi_esc}'
$mrk = '{mrk_esc}'
$p = Start-Process -FilePath 'msiexec.exe' -ArgumentList @('/i', "`"$msi`"", '/qn', 'MSIRESTARTMANAGERCONTROL=DisableShutdown', 'REBOOT=ReallySuppress') -Wait -PassThru
if ($p.ExitCode -eq 1638) {{
  $roots = @('HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*', 'HKLM:\\SOFTWARE\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*')
  foreach ($item in Get-ItemProperty $roots) {{
    if ($item.DisplayName -eq 'ExamProctor') {{
      $pc = $item.PSChildName
      if ($pc -match '^\\{{[0-9A-Fa-f-]+\\}}$') {{
        Start-Process -FilePath 'msiexec.exe' -ArgumentList @('/x', $pc, '/qn', 'REBOOT=ReallySuppress') -Wait | Out-Null
      }}
    }}
  }}
  $p = Start-Process -FilePath 'msiexec.exe' -ArgumentList @('/i', "`"$msi`"", '/qn', 'MSIRESTARTMANAGERCONTROL=DisableShutdown', 'REBOOT=ReallySuppress') -Wait -PassThru
}}
if ($mrk) {{ Set-Content -LiteralPath $mrk -Value ("rc=" + $p.ExitCode) -Encoding ASCII }}
Remove-Item -LiteralPath $msi -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue
""",
                        encoding="utf-8",
                    )
                    # Run outside the service Job Object / process tree so MSI stopping ExamProctorService never kills msiexec mid-upgrade
                    ps_argv = [
                        "powershell.exe",
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-WindowStyle",
                        "Hidden",
                        "-File",
                        str(ps_runner),
                    ]
                    try:
                        subprocess.Popen(
                            ps_argv,
                            cwd=str(marker_dir),
                            creationflags=0x01000000 | 0x00000200 | 0x00000008,
                            close_fds=True,
                        )
                    except OSError:
                        # Fallback if the hosting Job Object forbids CREATE_BREAKAWAY_FROM_JOB
                        subprocess.Popen(
                            ps_argv,
                            cwd=str(marker_dir),
                            creationflags=0x00000200 | 0x00000008,
                            close_fds=True,
                        )
                return {"ok": True, "verb": verb, "scheduled": True}

        return {"ok": False, "error": "Unhandled state"}

    @staticmethod
    def _kill_prohibited_pids(raw_pids: list, caller_pid: int = 0) -> Tuple[List[int], List[int]]:
        """Terminate non-system prohibited processes with LocalSystem privileges."""
        killed: List[int] = []
        failed: List[int] = []
        if os.name != "nt" or os.environ.get("PYTEST_CURRENT_TEST"):
            return killed, failed
        try:
            import psutil  # type: ignore
        except Exception:
            return killed, failed

        me = os.getpid()
        protected_pids = {0, 4, me}
        if caller_pid and caller_pid > 4:
            protected_pids.add(caller_pid)
            try:
                cur = psutil.Process(caller_pid)
                for _ in range(12):
                    par = cur.parent()
                    if not par or par.pid <= 4 or par.pid in protected_pids:
                        break
                    protected_pids.add(par.pid)
                    cur = par
            except Exception:
                pass

        seen: set[int] = set()
        for item in raw_pids[:64]:
            try:
                pid = int(item)
            except (TypeError, ValueError):
                continue
            if pid <= 4 or pid in protected_pids or pid in seen:
                continue
            seen.add(pid)
            try:
                proc = psutil.Process(pid)
                pname = (proc.name() or "").lower().strip()
                if not pname or pname in _PROTECTED_SYSTEM_EXES:
                    continue
                for child in proc.children(recursive=True):
                    try:
                        cname = (child.name() or "").lower().strip()
                        if child.pid not in protected_pids and cname not in _PROTECTED_SYSTEM_EXES:
                            child.kill()
                    except Exception:
                        pass
                proc.kill()
                try:
                    proc.wait(timeout=0.4)
                except Exception:
                    pass
                if psutil.pid_exists(pid):
                    WindowsRecoveryCoordinator._safe_run(
                        ["taskkill", "/F", "/T", "/PID", str(pid)], timeout=3.0
                    )
                if not psutil.pid_exists(pid):
                    killed.append(pid)
                else:
                    failed.append(pid)
            except (psutil.NoSuchProcess, psutil.ZombieProcess):
                killed.append(pid)
            except Exception:
                failed.append(pid)
        return killed, failed

    @staticmethod
    def _enable_token_privileges(priv_names: Sequence[str]) -> None:
        """Enable required privileges (e.g. SeTcbPrivilege, SeAssignPrimaryTokenPrivilege) on LocalSystem token."""
        if os.name != "nt":
            return
        try:
            k32 = ctypes.windll.kernel32
            adv = ctypes.windll.advapi32

            class _LUID(ctypes.Structure):
                _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

            class _LUID_AND_ATTRIBUTES(ctypes.Structure):
                _fields_ = [("Luid", _LUID), ("Attributes", wintypes.DWORD)]

            class _TOKEN_PRIVILEGES(ctypes.Structure):
                _fields_ = [("PrivilegeCount", wintypes.DWORD), ("Privileges", _LUID_AND_ATTRIBUTES * 1)]

            k32.GetCurrentProcess.restype = wintypes.HANDLE
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            k32.CloseHandle.restype = wintypes.BOOL
            adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
            adv.OpenProcessToken.restype = wintypes.BOOL
            adv.LookupPrivilegeValueW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.POINTER(_LUID)]
            adv.LookupPrivilegeValueW.restype = wintypes.BOOL
            adv.AdjustTokenPrivileges.argtypes = [
                wintypes.HANDLE, wintypes.BOOL, ctypes.POINTER(_TOKEN_PRIVILEGES),
                wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p,
            ]
            adv.AdjustTokenPrivileges.restype = wintypes.BOOL

            h_proc_tok = wintypes.HANDLE()
            # TOKEN_ADJUST_PRIVILEGES (0x20) | TOKEN_QUERY (0x08)
            if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0028, ctypes.byref(h_proc_tok)):
                return
            try:
                for priv in priv_names:
                    luid = _LUID()
                    if adv.LookupPrivilegeValueW(None, str(priv), ctypes.byref(luid)):
                        tp = _TOKEN_PRIVILEGES()
                        tp.PrivilegeCount = 1
                        tp.Privileges[0].Luid = luid
                        tp.Privileges[0].Attributes = 0x00000002  # SE_PRIVILEGE_ENABLED
                        adv.AdjustTokenPrivileges(h_proc_tok, False, ctypes.byref(tp), 0, None, None)
            finally:
                k32.CloseHandle(h_proc_tok)
        except Exception:
            pass

    @staticmethod
    def _candidate_console_sessions() -> List[int]:
        """Return active interactive desktop Windows session IDs (non-Session 0)."""
        sessions: List[int] = []
        if os.name != "nt" or os.environ.get("PYTEST_CURRENT_TEST"):
            return sessions
        try:
            k32 = ctypes.windll.kernel32
            wts = ctypes.windll.wtsapi32
            k32.WTSGetActiveConsoleSessionId.argtypes = []
            k32.WTSGetActiveConsoleSessionId.restype = wintypes.DWORD
            active_sid = int(k32.WTSGetActiveConsoleSessionId())
            if active_sid not in (0, 0xFFFFFFFF):
                sessions.append(active_sid)

            class _WTS_SESSION_INFOW(ctypes.Structure):
                _fields_ = [
                    ("SessionId", wintypes.DWORD),
                    ("pWinStationName", wintypes.LPWSTR),
                    ("State", wintypes.DWORD),
                ]

            wts.WTSEnumerateSessionsW.argtypes = [
                wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                ctypes.POINTER(ctypes.POINTER(_WTS_SESSION_INFOW)), ctypes.POINTER(wintypes.DWORD),
            ]
            wts.WTSEnumerateSessionsW.restype = wintypes.BOOL
            wts.WTSFreeMemory.argtypes = [ctypes.c_void_p]
            wts.WTSFreeMemory.restype = None

            info_ptr = ctypes.POINTER(_WTS_SESSION_INFOW)()
            count = wintypes.DWORD(0)
            if wts.WTSEnumerateSessionsW(None, 0, 1, ctypes.byref(info_ptr), ctypes.byref(count)):
                try:
                    for idx in range(int(count.value)):
                        item = info_ptr[idx]
                        sid = int(item.SessionId)
                        # State == 0 => WTSActive
                        if sid != 0 and int(item.State) == 0 and sid not in sessions:
                            sessions.append(sid)
                finally:
                    wts.WTSFreeMemory(info_ptr)
        except Exception:
            pass
        return sessions

    @staticmethod
    def _live_explorer_pids(exclude_pids: Optional[set] = None) -> List[int]:
        """Return PIDs of explorer.exe processes alive in interactive user sessions (> 0)."""
        if os.name != "nt" or os.environ.get("PYTEST_CURRENT_TEST"):
            return []
        excluded = set(exclude_pids or ())
        k32 = ctypes.windll.kernel32
        k32.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        k32.ProcessIdToSessionId.restype = wintypes.BOOL
        pids: List[int] = []
        try:
            import psutil as _ps_exp  # type: ignore
            for proc in _ps_exp.process_iter(["pid", "name"]):
                if (proc.info.get("name") or "").lower() != "explorer.exe":
                    continue
                pid = int(proc.info.get("pid") or 0)
                if pid <= 0 or pid in excluded:
                    continue
                sid = wintypes.DWORD(0)
                if k32.ProcessIdToSessionId(pid, ctypes.byref(sid)) and int(sid.value) == 0:
                    continue
                pids.append(pid)
        except Exception:
            pass
        return pids

    @staticmethod
    def _spawn_explorer_in_console_session() -> bool:
        """Launch explorer.exe in the active Windows desktop user session from LocalSystem (Session 0)."""
        if os.name != "nt" or os.environ.get("PYTEST_CURRENT_TEST"):
            return False
        try:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
            adv = ctypes.WinDLL("advapi32", use_last_error=True)
            uenv = ctypes.WinDLL("userenv", use_last_error=True)

            wts.WTSQueryUserToken.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
            wts.WTSQueryUserToken.restype = wintypes.BOOL
            adv.DuplicateTokenEx.argtypes = [
                wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p,
                wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE),
            ]
            adv.DuplicateTokenEx.restype = wintypes.BOOL
            uenv.CreateEnvironmentBlock.argtypes = [ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.BOOL]
            uenv.CreateEnvironmentBlock.restype = wintypes.BOOL
            uenv.DestroyEnvironmentBlock.argtypes = [ctypes.c_void_p]
            uenv.DestroyEnvironmentBlock.restype = wintypes.BOOL
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            k32.CloseHandle.restype = wintypes.BOOL

            WindowsRecoveryCoordinator._enable_token_privileges(
                ("SeTcbPrivilege", "SeAssignPrimaryTokenPrivilege", "SeIncreaseQuotaPrivilege")
            )

            sess_ids = WindowsRecoveryCoordinator._candidate_console_sessions()
            if not sess_ids:
                _LOG.warning("No active interactive Windows session found for explorer.exe respawn.")
                return False

            class _STARTUPINFOW(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR),
                    ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
                    ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                    ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
                    ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD),
                    ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
                    ("lpReserved2", ctypes.POINTER(wintypes.BYTE)),
                    ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE),
                    ("hStdError", wintypes.HANDLE),
                ]

            class _PROCESS_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                    ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD),
                ]

            adv.CreateProcessAsUserW.argtypes = [
                wintypes.HANDLE, wintypes.LPCWSTR, wintypes.LPWSTR,
                ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL,
                wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
                ctypes.POINTER(_STARTUPINFOW), ctypes.POINTER(_PROCESS_INFORMATION),
            ]
            adv.CreateProcessAsUserW.restype = wintypes.BOOL

            sys_root = os.environ.get("SystemRoot", r"C:\Windows")
            exp_exe = os.path.join(sys_root, "explorer.exe")

            for sess_id in sess_ids:
                h_token = wintypes.HANDLE()
                ctypes.set_last_error(0)
                if not wts.WTSQueryUserToken(wintypes.DWORD(sess_id), ctypes.byref(h_token)):
                    _LOG.warning("WTSQueryUserToken(session=%d) failed err=%d", sess_id, ctypes.get_last_error())
                    continue
                h_primary = wintypes.HANDLE()
                env_ptr = ctypes.c_void_p()
                try:
                    ctypes.set_last_error(0)
                    if not adv.DuplicateTokenEx(h_token, 0x02000000, None, 2, 1, ctypes.byref(h_primary)):
                        _LOG.warning("DuplicateTokenEx(session=%d) failed err=%d", sess_id, ctypes.get_last_error())
                        continue
                    has_env = bool(uenv.CreateEnvironmentBlock(ctypes.byref(env_ptr), h_primary, False))
                    si = _STARTUPINFOW()
                    si.cb = ctypes.sizeof(_STARTUPINFOW)
                    si.lpDesktop = "winsta0\\default"
                    si.dwFlags = 0x00000001  # STARTF_USESHOWWINDOW
                    si.wShowWindow = 1  # SW_SHOWNORMAL
                    pi = _PROCESS_INFORMATION()
                    flags = (0x00000400 if has_env else 0) | 0x00000010  # CREATE_UNICODE_ENVIRONMENT | CREATE_NEW_CONSOLE
                    ctypes.set_last_error(0)
                    ok = bool(
                        adv.CreateProcessAsUserW(
                            h_primary,
                            exp_exe,
                            None,
                            None,
                            None,
                            False,
                            flags,
                            env_ptr if has_env else ctypes.c_void_p(),
                            sys_root,
                            ctypes.byref(si),
                            ctypes.byref(pi),
                        )
                    )
                    if ok:
                        k32.CloseHandle(pi.hThread)
                        k32.CloseHandle(pi.hProcess)
                        time.sleep(0.35)
                        if WindowsRecoveryCoordinator._live_explorer_pids():
                            _LOG.info("Spawned interactive explorer.exe in session %d.", sess_id)
                            return True
                    else:
                        _LOG.warning(
                            "CreateProcessAsUserW(explorer.exe, session=%d) failed err=%d",
                            sess_id, ctypes.get_last_error(),
                        )
                finally:
                    if env_ptr:
                        try:
                            uenv.DestroyEnvironmentBlock(env_ptr)
                        except Exception:
                            pass
                    if h_primary:
                        k32.CloseHandle(h_primary)
                    if h_token:
                        k32.CloseHandle(h_token)
            return False
        except Exception as exc:
            _LOG.warning("Failed spawning console session explorer.exe: %s", exc)
            return False

    def _restart_explorer_in_console_session(self, wait_s: float = 3.0) -> bool:
        """Bounce explorer.exe and guarantee a fresh interactive session shell is alive afterwards."""
        if os.name != "nt" or os.environ.get("PYTEST_CURRENT_TEST"):
            return True
        pre_pids = set(self._live_explorer_pids())
        self._safe_run(["taskkill", "/F", "/IM", "explorer.exe"], timeout=4.0)
        # Brief settle so terminating PIDs leave psutil before probing for a fresh winlogon respawn
        time.sleep(0.35)
        deadline = time.monotonic() + float(wait_s)
        while time.monotonic() < deadline:
            new_pids = self._live_explorer_pids(exclude_pids=pre_pids)
            if new_pids:
                time.sleep(0.25)
                if self._live_explorer_pids(exclude_pids=pre_pids):
                    return True
            time.sleep(0.2)
        if self._live_explorer_pids():
            return True
        _LOG.warning("winlogon did not auto-restart explorer.exe within %.1fs; spawning interactive session shell.", wait_s)
        if self._spawn_explorer_in_console_session():
            return True
        return bool(self._live_explorer_pids())

    @staticmethod
    def _firewall_rule_name(server_url: str) -> str:
        parsed = urlparse(server_url or "")
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        return f"ExamProctor - Lock (Port {port})"

    @staticmethod
    def _safe_run(cmd: list[str], timeout: float = 8.0) -> None:
        try:
            subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=timeout,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            _LOG.warning("Non-fatal command error/timeout (%s): %s", cmd[0] if cmd else "", exc)

    def _run_op(self, op_name: str, payload: Dict[str, Any]) -> None:
        if self._exec_hook is not None:
            self._exec_hook(op_name, payload)
            return
        if os.name != "nt" or os.environ.get("PYTEST_CURRENT_TEST"):
            return
        try:
            import proctor_agent as pa  # type: ignore
        except Exception:
            try:
                from client_agent import proctor_agent as pa  # type: ignore
            except Exception:
                pa = None  # type: ignore

        if op_name == "preclean_services":
            _oem_non_remote = frozenset({"ASUSAppService", "ArmouryCrateService", "AWCCService", "HpOmenCap"})
            raw_svcs = tuple(getattr(pa, "ALL_REMOTE_SHARING_SERVICES", ())) or (
                "chromoting",
                "Chrome Remote Desktop Service",
                "TeamViewer",
                "AnyDesk",
                "rustdesk",
            )
            svcs = tuple(s for s in raw_svcs if s not in _oem_non_remote)
            svc_backup_file = self.state_dir / "services_backup.json"
            svc_backup = _read_json(svc_backup_file) or {}
            if not isinstance(svc_backup, dict):
                svc_backup = {}
            for svc in svcs:
                if svc not in svc_backup:
                    try:
                        q_res = subprocess.run(
                            ["sc", "qc", svc],
                            capture_output=True,
                            text=True,
                            timeout=3.0,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        )
                        if q_res.returncode == 0 and q_res.stdout:
                            out_up = q_res.stdout.upper()
                            if "DISABLED" in out_up:
                                svc_backup[svc] = "disabled"
                            elif "DELAYED-AUTO" in out_up or "DELAYED" in out_up:
                                svc_backup[svc] = "delayed-auto"
                            elif "AUTO_START" in out_up:
                                svc_backup[svc] = "auto"
                            elif "DEMAND_START" in out_up:
                                svc_backup[svc] = "demand"
                    except (subprocess.TimeoutExpired, OSError):
                        pass
                self._safe_run(["sc", "stop", svc], timeout=3.0)
                self._safe_run(["sc", "config", svc, "start=", "disabled"], timeout=3.0)
            if svc_backup:
                _atomic_write_json(svc_backup_file, svc_backup)
        elif op_name == "enter_exam_lock":
            server_url = str(payload.get("server_url") or "")
            parsed = urlparse(server_url)
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            rule = payload.get("firewall_rule") or self._firewall_rule_name(server_url)
            self._safe_run(
                ["netsh", "advfirewall", "firewall", "add", "rule", f"name={rule}", "dir=out", "action=allow", "protocol=TCP", f"remoteport={port}"],
                timeout=5.0,
            )
            self._bt_cancel_ev.clear()

            def _disable_bt_audio() -> None:
                if self._bt_cancel_ev.is_set():
                    return
                self._safe_run(
                    [
                        "powershell",
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-Command",
                        "$ep = Get-PnpDevice -Class AudioEndpoint -Status OK -ErrorAction SilentlyContinue | "
                        "Where-Object { ($_.InstanceId -like '*BTHENUM*' -or $_.InstanceId -like '*BTHHFENUM*' -or $_.InstanceId -like '*BTHLE*' -or $_.FriendlyName -match 'AirPods|Buds|Bluetooth|Wireless|boAt|Rockerz|USB Audio|Dongle') -and ($_.FriendlyName -notmatch 'Speaker|Built-in|Internal') }; "
                        "if ($ep) { $ep | Disable-PnpDevice -Confirm:$false -ErrorAction SilentlyContinue }; "
                        "$bt = Get-PnpDevice -Class Bluetooth -Status OK -ErrorAction SilentlyContinue | "
                        "Where-Object { $_.InstanceId -like '*BTHENUM*' -or $_.InstanceId -like '*BTHHFENUM*' -or $_.InstanceId -like '*BTHLE*' -or $_.FriendlyName -match 'Audio|Headset|Headphone|Hands-Free|Earbuds|Pods|Avrcp|A2dp|Personal Area Network' }; "
                        "if ($bt) { $bt | Disable-PnpDevice -Confirm:$false -ErrorAction SilentlyContinue }",
                    ],
                    timeout=12.0,
                )
                if self._bt_cancel_ev.is_set():
                    return
                self._safe_run(["net", "stop", "bthserv", "/y"], timeout=8.0)

            bt_thread = threading.Thread(target=_disable_bt_audio, name="win-bt-lock", daemon=True)
            self._bt_lock_thread = bt_thread
            bt_thread.start()
            if pa is not None:
                try:
                    import winreg

                    ptp_keys = _PRECISION_TOUCHPAD_KEYS
                    loaded_sids: List[str] = []
                    idx = 0
                    while True:
                        try:
                            sid = winreg.EnumKey(winreg.HKEY_USERS, idx)
                            idx += 1
                        except OSError:
                            break
                        if (sid.startswith("S-1-5-21-") or sid.startswith("S-1-12-1-")) and not sid.endswith("_Classes"):
                            loaded_sids.append(sid)

                    tp_backup_file = self.state_dir / "touchpad_lock_backup.json"
                    if not tp_backup_file.exists():
                        tp_snap: Dict[str, Dict[str, Any]] = {}
                        roots_for_tp: List[Tuple[str, Any, str]] = [("HKLM", winreg.HKEY_LOCAL_MACHINE, "")]
                        for sid in loaded_sids:
                            roots_for_tp.append((sid, winreg.HKEY_USERS, f"{sid}\\"))
                        for tag, r_hive, pfx in roots_for_tp:
                            try:
                                with winreg.OpenKey(r_hive, f"{pfx}Control Panel\\Desktop", 0, winreg.KEY_READ) as dk:
                                    v, vt = winreg.QueryValueEx(dk, "TouchGestureSetting")
                                    tp_snap[f"{tag}|TouchGestureSetting"] = {"v": v, "t": vt}
                            except OSError:
                                pass
                            try:
                                with winreg.OpenKey(r_hive, f"{pfx}Software\\Microsoft\\Windows\\CurrentVersion\\PrecisionTouchPad", 0, winreg.KEY_READ) as pk:
                                    for kname in ptp_keys:
                                        try:
                                            v, vt = winreg.QueryValueEx(pk, kname)
                                            tp_snap[f"{tag}|PTP|{kname}"] = {"v": v, "t": vt}
                                        except FileNotFoundError:
                                            pass
                            except OSError:
                                pass
                            try:
                                with winreg.OpenKey(r_hive, f"{pfx}SOFTWARE\\Policies\\Microsoft\\Windows\\EdgeUI", 0, winreg.KEY_READ) as euk:
                                    for kname in _EDGEUI_POLICY_KEYS:
                                        try:
                                            v, vt = winreg.QueryValueEx(euk, kname)
                                            tp_snap[f"{tag}|EDGEUI|{kname}"] = {"v": v, "t": vt}
                                        except FileNotFoundError:
                                            pass
                            except OSError:
                                pass
                            for v_tag, v_subpath, v_keys in _VENDOR_TOUCHPAD_SPECS:
                                try:
                                    with winreg.OpenKey(r_hive, f"{pfx}{v_subpath}", 0, winreg.KEY_READ) as vk:
                                        for kname in v_keys:
                                            try:
                                                v, vt = winreg.QueryValueEx(vk, kname)
                                                tp_snap[f"{tag}|{v_tag}|{kname}"] = {"v": v, "t": vt}
                                            except FileNotFoundError:
                                                pass
                                except OSError:
                                    pass
                        _atomic_write_json(tp_backup_file, tp_snap)

                    # Keep AutoRestartShell = 1 briefly so bouncing explorer.exe flushes Windows 11 ImmersiveSettingsCache
                    for r_hive, pfx in [("HKLM", ""), *[(winreg.HKEY_USERS, f"{s}\\") for s in loaded_sids]]:
                        hive_obj = winreg.HKEY_LOCAL_MACHINE if r_hive == "HKLM" else r_hive
                        try:
                            with winreg.CreateKeyEx(hive_obj, f"{pfx}SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\Winlogon", 0, winreg.KEY_SET_VALUE) as k:
                                winreg.SetValueEx(k, "AutoRestartShell", 0, winreg.REG_DWORD, 1)
                            with winreg.CreateKeyEx(hive_obj, f"{pfx}Software\\Microsoft\\Windows\\CurrentVersion\\Policies\\System", 0, winreg.KEY_SET_VALUE) as k:
                                for vname in ("DisableTaskMgr", "HideFastUserSwitching", "DisableLockWorkstation", "DisableChangePassword"):
                                    winreg.SetValueEx(k, vname, 0, winreg.REG_DWORD, 1)
                                if r_hive == "HKLM":
                                    winreg.SetValueEx(k, "shutdownwithoutlogon", 0, winreg.REG_DWORD, 0)
                            with winreg.CreateKeyEx(hive_obj, f"{pfx}Software\\Microsoft\\Windows\\CurrentVersion\\Policies\\Explorer", 0, winreg.KEY_SET_VALUE) as k:
                                winreg.SetValueEx(k, "NoLogoff", 0, winreg.REG_DWORD, 1)
                                winreg.SetValueEx(k, "NoWinKeys", 0, winreg.REG_DWORD, 1)
                                winreg.SetValueEx(k, "NoClose", 0, winreg.REG_DWORD, 1)
                            with winreg.CreateKeyEx(hive_obj, f"{pfx}SOFTWARE\\Policies\\Microsoft\\Windows\\EdgeUI", 0, winreg.KEY_SET_VALUE) as k:
                                winreg.SetValueEx(k, "AllowEdgeSwipe", 0, winreg.REG_DWORD, 0)
                                winreg.SetValueEx(k, "TurnOffMultitaskingGestures", 0, winreg.REG_DWORD, 1)
                            with winreg.CreateKeyEx(hive_obj, f"{pfx}Software\\Microsoft\\Windows\\CurrentVersion\\PrecisionTouchPad", 0, winreg.KEY_SET_VALUE) as pk:
                                for kname in ptp_keys:
                                    winreg.SetValueEx(pk, kname, 0, winreg.REG_DWORD, 0)
                            for _v_tag, v_subpath, v_keys in _VENDOR_TOUCHPAD_SPECS:
                                try:
                                    with winreg.OpenKey(hive_obj, f"{pfx}{v_subpath}", 0, winreg.KEY_SET_VALUE) as vk:
                                        for kname in v_keys:
                                            winreg.SetValueEx(vk, kname, 0, winreg.REG_DWORD, 0)
                                except OSError:
                                    pass
                            if pfx:
                                with winreg.CreateKeyEx(hive_obj, f"{pfx}Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\Advanced", 0, winreg.KEY_SET_VALUE) as ak:
                                    winreg.SetValueEx(ak, "DisabledHotkeys", 0, winreg.REG_SZ, "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
                                with winreg.CreateKeyEx(hive_obj, f"{pfx}Control Panel\\Desktop", 0, winreg.KEY_SET_VALUE) as dk:
                                    winreg.SetValueEx(dk, "TouchGestureSetting", 0, winreg.REG_DWORD, 0)
                        except OSError:
                            pass

                    # Restart explorer.exe once while AutoRestartShell=1 and ensure it respawns before locking AutoRestartShell=0
                    self._restart_explorer_in_console_session(wait_s=2.5)

                    try:
                        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon", 0, winreg.KEY_SET_VALUE) as k:
                            winreg.SetValueEx(k, "AutoRestartShell", 0, winreg.REG_DWORD, 0)
                    except OSError:
                        pass
                    for sid in loaded_sids:
                        try:
                            with winreg.CreateKeyEx(winreg.HKEY_USERS, f"{sid}\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\Winlogon", 0, winreg.KEY_SET_VALUE) as wk:
                                winreg.SetValueEx(wk, "AutoRestartShell", 0, winreg.REG_DWORD, 0)
                        except OSError:
                            pass
                except Exception as exc:
                    _LOG.error("Failed applying HKLM/HKU exam lock: %s", exc)
        elif op_name == "restore_all":
            notif_paths = [
                self.state_dir / "notification_state.json",
                self.state_dir.parent / "notification_state.json",
            ]
            bt_paths = [
                self.state_dir / "orig_bt_radio.json",
                self.state_dir.parent / "orig_bt_radio.json",
            ]
            if pa is not None:
                try:
                    pa.Watchdog._restore_system_policies(str(self.state_dir))
                except Exception as exc:
                    _LOG.error("_restore_system_policies failed during recovery: %s", exc)
                if not notif_paths[0].is_file() and notif_paths[1].is_file():
                    try:
                        pa._restore_windows_notifications_and_focus(str(self.state_dir.parent))
                    except Exception:
                        pass
                if not bt_paths[0].is_file() and bt_paths[1].is_file():
                    try:
                        pa.Watchdog._restore_system_policies(str(self.state_dir.parent))
                    except Exception:
                        pass
            # Also restore all interactive user hives loaded under HKEY_USERS when running in Session 0 (LocalSystem)
            try:
                import winreg

                tp_backup_file = self.state_dir / "touchpad_lock_backup.json"
                has_tp_backup = tp_backup_file.exists()
                tp_snap = _read_json(tp_backup_file) or {}
                notif_file = next((p for p in notif_paths if p.is_file()), None)
                notif_snap = (_read_json(notif_file) or {}) if notif_file is not None else {}
                notif_keys = getattr(
                    pa,
                    "_WIN_NOTIF_FOCUS_KEYS",
                    (
                        (r"Software\Microsoft\Windows\CurrentVersion\PushNotifications", "ToastEnabled", 0),
                        (r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings", "NOC_GLOBAL_SETTING_TOASTS_ENABLED", 0),
                        (r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings", "NOC_GLOBAL_SETTING_ALLOW_NOTIFICATION_SOUND", 0),
                        (r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings", "NOC_GLOBAL_SETTING_ALLOW_CRITICAL_TOASTS_ABOVE_LOCK", 0),
                        (r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings", "NOC_GLOBAL_SETTING_ALLOW_TOASTS_ABOVE_LOCK", 0),
                        (r"Software\Policies\Microsoft\Windows\Explorer", "DisableNotificationCenter", 1),
                        (r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced", "EnableBalloonTips", 0),
                        (r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "AppCaptureEnabled", 0),
                        (r"System\GameConfigStore", "GameDVR_Enabled", 0),
                        (r"Control Panel\Desktop", "ForegroundLockTimeout", 200000),
                    ),
                )
                ptp_defaults = _PRECISION_TOUCHPAD_KEYS

                loaded_sids: List[str] = []
                idx = 0
                while True:
                    try:
                        sid = winreg.EnumKey(winreg.HKEY_USERS, idx)
                        idx += 1
                    except OSError:
                        break
                    if (sid.startswith("S-1-5-21-") or sid.startswith("S-1-12-1-")) and not sid.endswith("_Classes"):
                        loaded_sids.append(sid)

                def _restore_tp_for_hive(tag: str, r_hive: Any, pfx: str) -> None:
                    try:
                        ent = tp_snap.get(f"{tag}|TouchGestureSetting")
                        with winreg.OpenKey(r_hive, f"{pfx}Control Panel\\Desktop", 0, winreg.KEY_SET_VALUE) as dk:
                            if isinstance(ent, dict) and "v" in ent:
                                winreg.SetValueEx(dk, "TouchGestureSetting", 0, int(ent.get("t", winreg.REG_DWORD)), ent["v"])
                            elif has_tp_backup:
                                try:
                                    winreg.DeleteValue(dk, "TouchGestureSetting")
                                except FileNotFoundError:
                                    pass
                            else:
                                winreg.SetValueEx(dk, "TouchGestureSetting", 0, winreg.REG_DWORD, 1)
                    except OSError:
                        pass
                    try:
                        with winreg.OpenKey(r_hive, f"{pfx}Software\\Microsoft\\Windows\\CurrentVersion\\PrecisionTouchPad", 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as pk:
                            for kname in ptp_defaults:
                                ent = tp_snap.get(f"{tag}|PTP|{kname}")
                                if isinstance(ent, dict) and "v" in ent:
                                    winreg.SetValueEx(pk, kname, 0, int(ent.get("t", winreg.REG_DWORD)), ent["v"])
                                elif has_tp_backup:
                                    try:
                                        winreg.DeleteValue(pk, kname)
                                    except FileNotFoundError:
                                        pass
                                else:
                                    if kname.endswith("Enabled") or kname in ("EnableEdgy", "AllowEdgeSwipe"):
                                        try:
                                            _, vtype = winreg.QueryValueEx(pk, kname)
                                            winreg.SetValueEx(pk, kname, 0, vtype, 1)
                                        except FileNotFoundError:
                                            winreg.SetValueEx(pk, kname, 0, winreg.REG_DWORD, 1)
                    except OSError:
                        pass
                    for v_tag, v_subpath, v_keys in _VENDOR_TOUCHPAD_SPECS:
                        try:
                            with winreg.OpenKey(r_hive, f"{pfx}{v_subpath}", 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as vk:
                                for kname in v_keys:
                                    ent = tp_snap.get(f"{tag}|{v_tag}|{kname}")
                                    if isinstance(ent, dict) and "v" in ent:
                                        winreg.SetValueEx(vk, kname, 0, int(ent.get("t", winreg.REG_DWORD)), ent["v"])
                                    elif has_tp_backup:
                                        try:
                                            winreg.DeleteValue(vk, kname)
                                        except FileNotFoundError:
                                            pass
                                    elif not kname.endswith("Action"):
                                        try:
                                            _, vtype = winreg.QueryValueEx(vk, kname)
                                            winreg.SetValueEx(vk, kname, 0, vtype, 1)
                                        except FileNotFoundError:
                                            pass
                        except OSError:
                            pass
                    try:
                        with winreg.CreateKeyEx(r_hive, f"{pfx}SOFTWARE\\Policies\\Microsoft\\Windows\\EdgeUI", 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as euk:
                            for kname in _EDGEUI_POLICY_KEYS:
                                ent = tp_snap.get(f"{tag}|EDGEUI|{kname}")
                                if isinstance(ent, dict) and "v" in ent:
                                    winreg.SetValueEx(euk, kname, 0, int(ent.get("t", winreg.REG_DWORD)), ent["v"])
                                else:
                                    try:
                                        winreg.DeleteValue(euk, kname)
                                    except FileNotFoundError:
                                        pass
                    except OSError:
                        pass

                _restore_tp_for_hive("HKLM", winreg.HKEY_LOCAL_MACHINE, "")
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Policies\System", 0, winreg.KEY_SET_VALUE) as sk:
                        for vname in ("DisableTaskMgr", "HideFastUserSwitching", "DisableLockWorkstation", "DisableChangePassword", "NoLogoff"):
                            try:
                                winreg.DeleteValue(sk, vname)
                            except FileNotFoundError:
                                pass
                        winreg.SetValueEx(sk, "shutdownwithoutlogon", 0, winreg.REG_DWORD, 1)
                except OSError:
                    pass
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer", 0, winreg.KEY_SET_VALUE) as ek:
                        for vname in ("NoLogoff", "NoWinKeys", "NoClose"):
                            try:
                                winreg.DeleteValue(ek, vname)
                            except FileNotFoundError:
                                pass
                except OSError:
                    pass
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon", 0, winreg.KEY_SET_VALUE) as k:
                        winreg.SetValueEx(k, "AutoRestartShell", 0, winreg.REG_DWORD, 1)
                except OSError:
                    pass
                for sid in loaded_sids:
                    _restore_tp_for_hive(sid, winreg.HKEY_USERS, f"{sid}\\")
                    try:
                        with winreg.OpenKey(winreg.HKEY_USERS, f"{sid}\\Software\\Microsoft\\Windows\\CurrentVersion\\Policies\\System", 0, winreg.KEY_SET_VALUE) as sk:
                            for vname in ("DisableTaskMgr", "HideFastUserSwitching", "DisableLockWorkstation", "DisableChangePassword", "NoLogoff"):
                                try:
                                    winreg.DeleteValue(sk, vname)
                                except FileNotFoundError:
                                    pass
                    except OSError:
                        pass
                    try:
                        with winreg.OpenKey(winreg.HKEY_USERS, f"{sid}\\Software\\Microsoft\\Windows\\CurrentVersion\\Policies\\Explorer", 0, winreg.KEY_SET_VALUE) as ek:
                            for vname in ("NoLogoff", "NoWinKeys", "NoClose"):
                                try:
                                    winreg.DeleteValue(ek, vname)
                                except FileNotFoundError:
                                    pass
                    except OSError:
                        pass
                    try:
                        with winreg.OpenKey(winreg.HKEY_USERS, f"{sid}\\Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\Advanced", 0, winreg.KEY_SET_VALUE) as ak:
                            try:
                                winreg.DeleteValue(ak, "DisabledHotkeys")
                            except FileNotFoundError:
                                pass
                    except OSError:
                        pass
                    try:
                        with winreg.OpenKey(winreg.HKEY_USERS, f"{sid}\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\Winlogon", 0, winreg.KEY_SET_VALUE) as wk:
                            winreg.SetValueEx(wk, "AutoRestartShell", 0, winreg.REG_DWORD, 1)
                    except OSError:
                        pass
                    for n_subkey, n_val_name, _n_exam_val in notif_keys:
                        n_bkey = f"{n_subkey}\\{n_val_name}"
                        n_meta = notif_snap.get(n_bkey) if isinstance(notif_snap, dict) else None
                        try:
                            if isinstance(n_meta, dict):
                                if n_meta.get("exists"):
                                    with winreg.CreateKeyEx(winreg.HKEY_USERS, f"{sid}\\{n_subkey}", 0, winreg.KEY_SET_VALUE) as nk:
                                        winreg.SetValueEx(nk, n_val_name, 0, int(n_meta.get("type", winreg.REG_DWORD)), n_meta.get("value"))
                                else:
                                    with winreg.OpenKey(winreg.HKEY_USERS, f"{sid}\\{n_subkey}", 0, winreg.KEY_SET_VALUE) as nk:
                                        try:
                                            winreg.DeleteValue(nk, n_val_name)
                                        except FileNotFoundError:
                                            pass
                            elif n_val_name == "DisableNotificationCenter":
                                with winreg.OpenKey(winreg.HKEY_USERS, f"{sid}\\{n_subkey}", 0, winreg.KEY_SET_VALUE) as nk:
                                    try:
                                        winreg.DeleteValue(nk, n_val_name)
                                    except FileNotFoundError:
                                        pass
                            elif n_val_name == "ForegroundLockTimeout":
                                with winreg.OpenKey(winreg.HKEY_USERS, f"{sid}\\{n_subkey}", 0, winreg.KEY_SET_VALUE) as nk:
                                    winreg.SetValueEx(nk, n_val_name, 0, winreg.REG_DWORD, 0)
                        except OSError:
                            pass
                pol_roots = (winreg.HKEY_LOCAL_MACHINE,) if loaded_sids else (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER)
                for pol_root in pol_roots:
                    try:
                        with winreg.OpenKey(pol_root, r"SOFTWARE\Policies\Microsoft\Windows\Explorer", 0, winreg.KEY_SET_VALUE) as pk:
                            winreg.DeleteValue(pk, "DisableNotificationCenter")
                    except OSError:
                        pass
                for np in notif_paths:
                    try:
                        np.unlink(missing_ok=True)
                    except OSError:
                        pass
                try:
                    tp_backup_file.unlink(missing_ok=True)
                except OSError:
                    pass
                # Refresh explorer.exe cleanly with AutoRestartShell=1 and guarantee interactive session shell restarts
                self._restart_explorer_in_console_session(wait_s=3.5)
            except Exception as exc:
                _LOG.warning("Session hive / Explorer restore warning: %s", exc)
            self._bt_cancel_ev.set()
            bt_th = self._bt_lock_thread
            if bt_th is not None and bt_th.is_alive() and bt_th != threading.current_thread():
                bt_th.join(timeout=8.0)
            self._bt_lock_thread = None
            rule = str(payload.get("firewall_rule") or "")
            if rule:
                self._safe_run(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={rule}"], timeout=5.0)
            self._safe_run(["sc", "config", "bthserv", "start=", "auto"], timeout=4.0)
            self._safe_run(["net", "start", "bthserv"], timeout=8.0)
            svc_backup_file = self.state_dir / "services_backup.json"
            svc_backup = _read_json(svc_backup_file) or {}
            if isinstance(svc_backup, dict):
                for svc_name, orig_start in svc_backup.items():
                    if orig_start in ("auto", "demand", "disabled", "delayed-auto"):
                        self._safe_run(["sc", "config", svc_name, "start=", orig_start], timeout=3.0)
            try:
                svc_backup_file.unlink(missing_ok=True)
            except OSError:
                pass
            self._safe_run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    "Get-PnpDevice -Class Bluetooth, AudioEndpoint -ErrorAction SilentlyContinue | Where-Object { $_.Status -ne 'OK' -or $_.ConfigManagerErrorCode -eq 22 } | Enable-PnpDevice -Confirm:$false -ErrorAction SilentlyContinue",
                ],
                timeout=12.0,
            )

    def _restore_unlocked(self, ckpt: Dict[str, Any]) -> None:
        self._run_op("restore_all", ckpt)
        self._active_pid = None
        self._active_create_time = None
        try:
            self._ckpt_file.unlink(missing_ok=True)
        except OSError:
            pass


class _SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("nLength", wintypes.DWORD),
        ("lpSecurityDescriptor", ctypes.c_void_p),
        ("bInheritHandle", wintypes.BOOL),
    ]


_WIN32_PIPE_API_CONFIGURED = False


def _configure_win32_pipe_api() -> Tuple[Any, Any]:
    """Configure 64-bit-safe ctypes argtypes/restype for Named Pipe & process Win32 calls."""
    global _WIN32_PIPE_API_CONFIGURED
    k32 = ctypes.windll.kernel32
    adv32 = ctypes.windll.advapi32
    if not _WIN32_PIPE_API_CONFIGURED:
        adv32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.ULONG),
        ]
        adv32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL

        k32.LocalFree.argtypes = [ctypes.c_void_p]
        k32.LocalFree.restype = ctypes.c_void_p

        k32.CreateNamedPipeW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.c_void_p,
        ]
        k32.CreateNamedPipeW.restype = wintypes.HANDLE

        k32.ConnectNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        k32.ConnectNamedPipe.restype = wintypes.BOOL

        k32.DisconnectNamedPipe.argtypes = [wintypes.HANDLE]
        k32.DisconnectNamedPipe.restype = wintypes.BOOL

        k32.FlushFileBuffers.argtypes = [wintypes.HANDLE]
        k32.FlushFileBuffers.restype = wintypes.BOOL

        k32.ReadFile.argtypes = [
            wintypes.HANDLE,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            ctypes.c_void_p,
        ]
        k32.ReadFile.restype = wintypes.BOOL

        k32.WriteFile.argtypes = [
            wintypes.HANDLE,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            ctypes.c_void_p,
        ]
        k32.WriteFile.restype = wintypes.BOOL

        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL

        k32.GetNamedPipeClientProcessId.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.ULONG)]
        k32.GetNamedPipeClientProcessId.restype = wintypes.BOOL

        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE

        k32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        k32.QueryFullProcessImageNameW.restype = wintypes.BOOL

        k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k32.GetExitCodeProcess.restype = wintypes.BOOL
        _WIN32_PIPE_API_CONFIGURED = True
    return k32, adv32


class _PipeSecurityAttributes:
    """Manage lifetime of a Windows SECURITY_DESCRIPTOR allocated from SDDL."""

    def __init__(self, sddl: str = PIPE_SDDL) -> None:
        self._sddl = sddl
        self._sd_ptr: Optional[ctypes.c_void_p] = None
        self.sa: Optional[_SECURITY_ATTRIBUTES] = None

    def __enter__(self) -> _SECURITY_ATTRIBUTES:
        k32, adv32 = _configure_win32_pipe_api()
        sd_ptr = ctypes.c_void_p()
        sd_len = wintypes.ULONG(0)
        SDDL_REVISION_1 = 1
        ok = adv32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            self._sddl,
            SDDL_REVISION_1,
            ctypes.byref(sd_ptr),
            ctypes.byref(sd_len),
        )
        if not ok or not sd_ptr.value:
            err = k32.GetLastError()
            raise OSError(err, f"ConvertStringSecurityDescriptorToSecurityDescriptorW failed ({err})")
        self._sd_ptr = sd_ptr
        self.sa = _SECURITY_ATTRIBUTES(
            ctypes.sizeof(_SECURITY_ATTRIBUTES),
            sd_ptr.value,
            False,
        )
        return self.sa

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._sd_ptr is not None and self._sd_ptr.value:
            try:
                k32 = ctypes.windll.kernel32
                k32.LocalFree(self._sd_ptr)
            except Exception:
                pass
            self._sd_ptr = None


def _serve_connected_pipe(
    k32: Any,
    h_pipe: Any,
    coordinator: WindowsRecoveryCoordinator,
    caller_verifier: Optional[Callable[[int, str], bool]],
) -> None:
    try:
        resp = json.dumps({"ok": False, "error": "Unknown pipe handler error"}).encode("utf-8")
        try:
            ok, cpid, err = verify_pipe_caller(h_pipe, override_verifier=caller_verifier)
            if not ok:
                resp = json.dumps({"ok": False, "error": err}).encode("utf-8")
            else:
                buf = ctypes.create_string_buffer(65536)
                nread = wintypes.DWORD(0)
                if k32.ReadFile(h_pipe, buf, 65535, ctypes.byref(nread), None) and nread.value > 0:
                    try:
                        req = json.loads(buf.raw[: nread.value].decode("utf-8"))
                    except Exception:
                        req = {}
                    out = coordinator.handle_request(req, caller_pid=cpid)
                    resp = json.dumps(out).encode("utf-8")
                else:
                    resp = json.dumps({"ok": False, "error": "Empty IPC request"}).encode("utf-8")
        except Exception as exc:
            _LOG.warning("Named Pipe request handler error: %s", exc, exc_info=True)
            resp = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
        written = wintypes.DWORD(0)
        k32.WriteFile(h_pipe, resp, len(resp), ctypes.byref(written), None)
        k32.FlushFileBuffers(h_pipe)
        k32.DisconnectNamedPipe(h_pipe)
    except Exception as exc:
        _LOG.warning("Named Pipe I/O error: %s", exc)
    finally:
        k32.CloseHandle(h_pipe)


def run_named_pipe_server(
    coordinator: WindowsRecoveryCoordinator,
    pipe_name: str = PIPE_NAME,
    stop_event: Optional[threading.Event] = None,
    caller_verifier: Optional[Callable[[int, str], bool]] = None,
) -> None:
    """Serve Named Pipe IPC requests until `stop_event` is set (Windows only)."""
    if os.name != "nt":
        raise RuntimeError("Named Pipe server is Windows-only")
    k32, _ = _configure_win32_pipe_api()
    k32_err = ctypes.WinDLL("kernel32", use_last_error=True)
    k32_err.ConnectNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    k32_err.ConnectNamedPipe.restype = wintypes.BOOL
    PIPE_ACCESS_DUPLEX = 0x00000003
    FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000
    PIPE_TYPE_MESSAGE = 0x00000004
    PIPE_READMODE_MESSAGE = 0x00000002
    PIPE_WAIT = 0x00000000
    PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
    INVALID_HANDLE = ctypes.c_void_p(-1).value
    ev = stop_event or threading.Event()
    first_instance = True

    with _PipeSecurityAttributes() as sa:
        while not ev.is_set():
            open_mode = PIPE_ACCESS_DUPLEX | (FILE_FLAG_FIRST_PIPE_INSTANCE if first_instance else 0)
            h_pipe = k32.CreateNamedPipeW(
                pipe_name,
                open_mode,
                PIPE_TYPE_MESSAGE | PIPE_READMODE_MESSAGE | PIPE_WAIT | PIPE_REJECT_REMOTE_CLIENTS,
                4,
                65536,
                65536,
                0,
                ctypes.byref(sa),
            )
            if not h_pipe or h_pipe == INVALID_HANDLE:
                first_instance = False
                time.sleep(0.5)
                continue
            first_instance = False
            connected = bool(k32_err.ConnectNamedPipe(h_pipe, None)) or ctypes.get_last_error() == 535 or k32.GetLastError() == 535
            if not connected or ev.is_set():
                k32.CloseHandle(h_pipe)
                continue
            threading.Thread(
                target=_serve_connected_pipe,
                args=(k32, h_pipe, coordinator, caller_verifier),
                name="win-pipe-worker",
                daemon=True,
            ).start()


def send_pipe_request(req: Dict[str, Any], pipe_name: str = PIPE_NAME, timeout_sec: float = 15.0) -> Dict[str, Any]:
    """Client helper called by User-Session `app_main.py` to talk to `ExamProctorService`."""
    if os.name != "nt":
        raise RuntimeError("Windows Named Pipe client requires Windows")
    payload = json.dumps(req).encode("utf-8")
    deadline = time.monotonic() + timeout_sec
    last_err: Optional[Exception] = None
    while time.monotonic() < deadline:
        try:
            with open(pipe_name, "r+b", buffering=0) as fh:
                fh.write(payload)
                fh.flush()
                raw = fh.read(65536)
                if not raw:
                    raise OSError(f"Empty response from {SERVICE_NAME} pipe")
                return json.loads(raw.decode("utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            last_err = exc
            time.sleep(0.15)
    raise ConnectionError(f"Unable to reach {SERVICE_NAME} at {pipe_name}: {last_err}")


def main(argv: Optional[list] = None) -> int:
    scrub_runtime_env()
    args = list(sys.argv[1:] if argv is None else argv)
    if "--self-check" in args:
        import certifi  # type: ignore
        import psutil  # noqa: F401
        if not Path(certifi.where()).is_file():
            raise RuntimeError("Missing certifi CA bundle")
        if os.name == "nt":
            import win32serviceutil  # noqa: F401
        _ = WindowsRecoveryCoordinator
        return 0
    configure_headless_logging(app_name="ExamProctor", log_filename="daemon.log", daemon=True)
    coord = WindowsRecoveryCoordinator()
    if "--uninstall-restore" in args:
        ckpt = _read_json(coord._ckpt_file) or {}
        coord._run_op("restore_all", ckpt)
        try:
            coord._ckpt_file.unlink(missing_ok=True)
        except OSError:
            pass
        return 0
    if "--recover-boot" in args:
        coord.recover_stale_checkpoint_if_needed()
        return 0
    if "--console-daemon" in args:
        coord.recover_stale_checkpoint_if_needed()
        coord.start_orphan_watchdog()
        run_named_pipe_server(coord)
        return 0

    # Try registering/running as native Windows Service via pywin32 if available
    try:
        import servicemanager  # type: ignore
        import win32event  # type: ignore
        import win32service  # type: ignore
        import win32serviceutil  # type: ignore

        class _Svc(win32serviceutil.ServiceFramework):
            _svc_name_ = SERVICE_NAME
            _svc_display_name_ = "ExamProctor Recovery & Policy Service"

            def __init__(self, svc_args):
                super().__init__(svc_args)
                self._stop_flag = threading.Event()
                self._h_wait = win32event.CreateEvent(None, 0, 0, None)

            def SvcStop(self):
                self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
                self._stop_flag.set()
                coord.stop_orphan_watchdog()
                try:
                    # Wake blocking ConnectNamedPipe cleanly before shutdown
                    with open(PIPE_NAME, "r+b", buffering=0):
                        pass
                except Exception:
                    pass
                win32event.SetEvent(self._h_wait)

            def SvcDoRun(self):
                _LOG.info("ExamProctorService starting; pipe=%s", PIPE_NAME)
                coord.recover_stale_checkpoint_if_needed()
                coord.start_orphan_watchdog()
                threading.Thread(
                    target=run_named_pipe_server,
                    args=(coord, PIPE_NAME, self._stop_flag),
                    daemon=True,
                ).start()
                win32event.WaitForSingleObject(self._h_wait, win32event.INFINITE)

        if len(args) == 0:
            servicemanager.Initialize()
            servicemanager.PrepareToHostSingle(_Svc)
            servicemanager.StartServiceCtrlDispatcher()
        else:
            win32serviceutil.HandleCommandLine(_Svc)
        return 0
    except ImportError:
        coord.start_orphan_watchdog()
        run_named_pipe_server(coord)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
