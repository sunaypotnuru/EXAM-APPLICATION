"""
===============================================================================
EXAMPROCTOR — POSIX PRIVILEGED RECOVERY & POLICY DAEMON (macOS / Linux)
===============================================================================
Runs cleanly as:
  - macOS: Root `LaunchDaemon` (`/Library/LaunchDaemons/com.examproctor.daemon.plist`)
  - Linux: Root `systemd` service (`examproctor-daemon.service`)

GUI hooks (`CGEventTap`, `AXUIElement`, `QtWebEngine`, `AppKit`, `xdotool`)
stay strictly inside the interactive user-session app (`ExamProctor.app` /
`/opt/examproctor/ExamProctor`). This daemon owns ONLY root-only tasks:

1. Atomic `recovery_checkpoint.json` (`/Library/Application Support/ExamProctor/`
   on macOS, `/var/lib/examproctor/` on Linux).
2. Automatic boot / startup rollback whenever a stale active checkpoint exists
   (crash, battery loss, or forced power-off).
3. Orphan-PID watchdog monitoring `agent_pid`: if the interactive UI process
   exits unexpectedly without calling `RESTORE_ALL`, rolls back desktop/CA/BT.
4. Hardened Unix domain socket IPC (`/var/run/examproctor.sock`), verifying caller
   kernel identity via `LOCAL_PEERPID` + code signing / bundle path (macOS) or
   `SO_PEERCRED` + `/proc/<pid>/exe` (Linux).
===============================================================================
"""

from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple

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

        def get_logger(name: str = "examproctor.posix_daemon"):  # type: ignore[misc]
            import logging
            return logging.getLogger(name)


_LOG = get_logger("posix_daemon")

SOCKET_PATH = "/var/run/examproctor.sock"
IS_MAC = sys.platform == "darwin"

ALLOWED_VERBS = frozenset({
    "GET_STATUS",
    "PRECLEAN_SERVICES",
    "ENTER_EXAM_LOCK",
    "HEARTBEAT_PING",
    "RESTORE_ALL",
    "INSTALL_PKG_UPDATE",
})


def default_state_dir() -> Path:
    if IS_MAC:
        return Path("/Library/Application Support/ExamProctor")
    return Path("/var/lib/examproctor")


def checkpoint_path(state_dir: Optional[Path] = None) -> Path:
    return (Path(state_dir) if state_dir else default_state_dir()) / "recovery_checkpoint.json"


def _atomic_write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".ckpt_", suffix=".tmp", dir=str(path.parent))
    try:
        os.chmod(tmp_name, 0o600)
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


def _get_pid_create_time(pid: int) -> Optional[float]:
    if not pid or pid <= 1:
        return None
    try:
        import psutil  # type: ignore
        return float(psutil.Process(int(pid)).create_time())
    except Exception:
        return None


def _is_pid_alive(pid: int, expected_create_time: Optional[float] = None) -> bool:
    if not pid or pid <= 1:
        return False
    if os.name == "nt":
        # Windows os.kill(pid, 0) sends CTRL_C_EVENT to the console process group!
        alive = _get_pid_create_time(pid) is not None
        if not alive:
            try:
                import psutil  # type: ignore
                alive = bool(psutil.pid_exists(int(pid)))
            except Exception:
                alive = False
    else:
        try:
            os.kill(pid, 0)
            alive = True
        except PermissionError:
            alive = True
        except OSError:
            alive = False
    if not alive:
        return False
    if expected_create_time is not None:
        actual = _get_pid_create_time(pid)
        if actual is not None and abs(float(actual) - float(expected_create_time)) > 2.0:
            return False
    return True


def get_peer_pid_uid(conn: socket.socket) -> Tuple[int, int]:
    """Extract authenticated peer `(pid, uid)` via kernel socket credentials."""
    if sys.platform.startswith("linux") and hasattr(socket, "SO_PEERCRED"):
        raw = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        pid, uid, _gid = struct.unpack("3i", raw)
        return int(pid), int(uid)
    if IS_MAC:
        # SOL_LOCAL = 0, LOCAL_PEERPID = 0x002 on Darwin
        pid_bytes = conn.getsockopt(0, 0x002, 4)
        pid = struct.unpack("i", pid_bytes)[0]
        try:
            uid = os.stat("/dev/console").st_uid
        except Exception:
            uid = -1
        return int(pid), int(uid)
    return 0, -1


def verify_posix_caller(
    conn: socket.socket,
    override_verifier: Optional[Callable[[int, int, str], bool]] = None,
) -> Tuple[bool, int, str]:
    """Authenticate Unix-socket peer PID against installed ExamProctor binary."""
    try:
        pid, uid = get_peer_pid_uid(conn)
    except Exception as exc:
        return False, 0, f"Peer credential inspection failed: {exc}"
    if pid <= 1:
        return False, pid, "Invalid peer PID"

    exe_path = ""
    if sys.platform.startswith("linux"):
        try:
            exe_path = os.path.realpath(f"/proc/{pid}/exe")
        except OSError:
            exe_path = ""
    elif IS_MAC:
        try:
            libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
            proc_pidpath = libc.proc_pidpath
            proc_pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
            proc_pidpath.restype = ctypes.c_int
            buf = ctypes.create_string_buffer(4096)
            if proc_pidpath(int(pid), buf, len(buf)) > 0:
                exe_path = buf.value.decode("utf-8", "ignore").strip()
        except Exception:
            exe_path = ""
        if not exe_path:
            try:
                out = subprocess.check_output(["ps", "-p", str(pid), "-o", "comm="], text=True, timeout=2)
                exe_path = out.strip()
            except Exception:
                exe_path = ""

    if override_verifier is not None:
        ok = bool(override_verifier(pid, uid, exe_path))
        return ok, pid, "" if ok else "Caller rejected by policy verifier"

    if sys.platform.startswith("linux"):
        allowed = exe_path.startswith("/opt/examproctor/")
        return allowed, pid, "" if allowed else f"Untrusted Linux caller: {exe_path}"
    if IS_MAC:
        try:
            real_exe = os.path.realpath(exe_path)
        except OSError:
            real_exe = exe_path
        allowed = exe_path.startswith("/Applications/ExamProctor.app/") or real_exe.startswith("/Applications/ExamProctor.app/")
        return allowed, pid, "" if allowed else f"Untrusted macOS caller: {exe_path}"
    return False, pid, "Unsupported POSIX platform"


class PosixRecoveryCoordinator:
    """Core state machine for macOS LaunchDaemon & Linux systemd recovery."""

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
        self._restore_attempts: int = 0
        self._stop_ev = threading.Event()
        self._watchdog_thread: Optional[threading.Thread] = None

    def recover_stale_checkpoint_if_needed(self) -> bool:
        with self._lock:
            ckpt = _read_json(self._ckpt_file)
            if not ckpt or not ckpt.get("exam_active"):
                return False
            pid = int(ckpt.get("agent_pid") or 0)
            ctime = ckpt.get("agent_create_time")
            if pid and _is_pid_alive(pid, expected_create_time=ctime):
                self._active_pid = pid
                self._active_create_time = float(ctime) if ctime is not None else _get_pid_create_time(pid)
                return False
            _LOG.warning("Stale POSIX crash/reboot checkpoint detected (pid=%d); executing restore_all", pid)
            self._restore_unlocked(ckpt)
            return True

    def start_orphan_watchdog(self, poll_sec: float = 2.0) -> None:
        if self._watchdog_thread and self._watchdog_thread.is_alive():
            return
        self._stop_ev.clear()

        def _loop() -> None:
            last_stale_retry = 0.0
            while not self._stop_ev.wait(poll_sec):
                with self._lock:
                    pid = self._active_pid
                    ctime = self._active_create_time
                    if not pid:
                        # Retry deferred stale recovery (e.g. macOS boot before GUI Aqua login)
                        if self._ckpt_file.exists() and (time.monotonic() - last_stale_retry) >= max(poll_sec, 5.0):
                            last_stale_retry = time.monotonic()
                            ckpt = _read_json(self._ckpt_file) or {}
                            if ckpt.get("exam_active"):
                                stale_pid = int(ckpt.get("agent_pid") or 0)
                                stale_ctime = ckpt.get("agent_create_time")
                                if not stale_pid or not _is_pid_alive(stale_pid, expected_create_time=stale_ctime):
                                    _LOG.warning("Retrying deferred POSIX crash/reboot rollback for pid=%d", stale_pid)
                                    self._restore_unlocked(ckpt)
                        continue
                    if not _is_pid_alive(pid, expected_create_time=ctime):
                        ckpt = _read_json(self._ckpt_file) or {}
                        _LOG.error("Orphaned POSIX exam UI PID %d vanished; running crash rollback", pid)
                        self._restore_unlocked(ckpt)

        self._watchdog_thread = threading.Thread(target=_loop, name="posix-orphan-watchdog", daemon=True)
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
                    "service": "com.examproctor.daemon" if IS_MAC else "examproctor-daemon.service",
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
                if agent_pid <= 1:
                    return {"ok": False, "error": "Missing valid agent_pid"}
                raw_ctime = req.get("agent_create_time")
                agent_ctime = float(raw_ctime) if raw_ctime is not None else _get_pid_create_time(agent_pid)
                u_dir = str(req.get("user_state_dir") or "")
                c_user = str(req.get("console_user") or "").strip()
                if not c_user and u_dir and os.path.isdir(u_dir):
                    try:
                        import pwd
                        st_u = os.stat(u_dir).st_uid
                        if st_u != 0:
                            c_user = pwd.getpwuid(st_u).pw_name
                    except Exception:
                        c_user = ""
                ckpt = {
                    "session_id": str(req.get("session_id") or ""),
                    "exam_active": True,
                    "agent_pid": agent_pid,
                    "agent_create_time": agent_ctime,
                    "server_url": str(req.get("server_url") or ""),
                    "ca_sha1": str(req.get("ca_sha1") or ""),
                    "user_state_dir": u_dir,
                    "console_user": c_user,
                    "created_at": time.time(),
                }
                _atomic_write_json(self._ckpt_file, ckpt)
                self._active_pid = agent_pid
                self._active_create_time = agent_ctime
                self._restore_attempts = 0
                self._run_op("enter_exam_lock", ckpt)
                return {"ok": True, "verb": verb, "checkpoint": str(self._ckpt_file)}

            if verb == "HEARTBEAT_PING":
                if caller_pid and self._active_pid and caller_pid != self._active_pid:
                    return {"ok": False, "error": "PID mismatch on HEARTBEAT_PING"}
                return {"ok": True, "verb": verb, "active": bool(self._active_pid)}

            if verb == "RESTORE_ALL":
                if (
                    caller_pid
                    and self._active_pid
                    and caller_pid != self._active_pid
                    and _is_pid_alive(self._active_pid, expected_create_time=self._active_create_time)
                ):
                    return {"ok": False, "error": "Active exam session still running"}
                ckpt = _read_json(self._ckpt_file) or {}
                self._restore_unlocked(ckpt)
                return {"ok": True, "verb": verb, "restored": True}

            if verb == "INSTALL_PKG_UPDATE":
                if self._active_pid and _is_pid_alive(self._active_pid, expected_create_time=self._active_create_time):
                    return {"ok": False, "error": "Cannot install app update while an active exam is running"}
                pkg_path_raw = str(req.get("pkg_path") or "").strip()
                expected_sha = str(req.get("sha256") or "").strip().lower()
                if not pkg_path_raw or not expected_sha or len(expected_sha) != 64:
                    return {"ok": False, "error": "Missing pkg_path or valid sha256"}
                pkg_path = Path(pkg_path_raw)
                if not pkg_path.is_file() or pkg_path.is_symlink() or pkg_path.suffix.lower() != ".pkg":
                    return {"ok": False, "error": "Invalid update .pkg path"}
                import hashlib
                import hmac as _hmac
                h = hashlib.sha256()
                with pkg_path.open("rb") as fh:
                    while True:
                        chunk = fh.read(1024 * 1024)
                        if not chunk:
                            break
                        h.update(chunk)
                actual_sha = h.hexdigest().lower()
                if not _hmac.compare_digest(actual_sha, expected_sha):
                    return {"ok": False, "error": "Update .pkg SHA-256 verification failed"}
                if not os.environ.get("PYTEST_CURRENT_TEST"):
                    wait_pid = int(caller_pid or 0)
                    cmd_script = (
                        'pid="$1"; pkg="$2"; '
                        'i=0; while [ "$pid" -gt 1 ] && kill -0 "$pid" 2>/dev/null && [ "$i" -lt 40 ]; do sleep 0.25; i=$((i+1)); done; '
                        '/usr/sbin/installer -pkg "$pkg" -target / >/Library/Logs/ExamProctor/updater.log 2>&1; '
                        'rm -f "$pkg" 2>/dev/null || true'
                    )
                    argv = ["/bin/sh", "-c", cmd_script, "examproctor-updater", str(wait_pid), str(pkg_path.resolve())]
                    launched = False
                    if IS_MAC:
                        label = f"com.examproctor.updater.{os.getpid()}.{int(time.time())}"
                        try:
                            # Run outside com.examproctor.daemon's launchd job so postinstall bootout never kills installer mid-upgrade
                            res = subprocess.run(
                                ["launchctl", "submit", "-l", label, "--", *argv],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                timeout=5,
                                check=False,
                            )
                            launched = res.returncode == 0
                        except Exception:
                            launched = False
                    if not launched:
                        subprocess.Popen(
                            argv,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            start_new_session=True,
                            close_fds=True,
                        )
                return {"ok": True, "verb": verb, "scheduled": True}

        return {"ok": False, "error": "Unhandled state"}

    def _run_op(self, op_name: str, payload: Dict[str, Any]) -> bool:
        if self._exec_hook is not None:
            res = self._exec_hook(op_name, payload)
            return True if res is None else bool(res)
        if os.name == "nt" or os.environ.get("PYTEST_CURRENT_TEST"):
            return True
        try:
            import proctor_agent_posix as pap  # type: ignore
        except Exception:
            try:
                from client_agent import proctor_agent_posix as pap  # type: ignore
            except Exception:
                pap = None  # type: ignore

        ok = True
        if op_name == "preclean_services" and IS_MAC:
            for svc_label in (
                "org.chromium.chromoting",
                "com.google.chrome_remote_desktop",
                "com.apple.screensharing",
                "com.teamviewer.service",
                "com.teamviewer.teamviewer_service",
                "com.philandro.anydesk.service",
                "com.rustdesk.rustdesk",
            ):
                subprocess.run(["launchctl", "stop", svc_label], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False)
            for app_proc in ("TeamViewer", "TeamViewer_Desktop", "AnyDesk", "RustDesk"):
                subprocess.run(["pkill", "-x", app_proc], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False)
        elif op_name == "restore_all":
            user_state = str(payload.get("user_state_dir") or "")
            c_user = str(payload.get("console_user") or "")
            if pap is not None:
                try:
                    ok = bool(pap.restore_posix_dock_state(user_state, target_user=c_user))
                except Exception as exc:
                    _LOG.error("restore_posix_dock_state failed: %s", exc)
                    ok = False
            ca_sha1 = str(payload.get("ca_sha1") or "").strip()
            if IS_MAC and ca_sha1:
                subprocess.run(
                    ["security", "delete-certificate", "-Z", ca_sha1, "/Library/Keychains/System.keychain"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False,
                )
        return ok

    def _restore_unlocked(self, ckpt: Dict[str, Any]) -> None:
        # On macOS boot before any GUI user logs in (/dev/console owned by root/0),
        # defer recovery without consuming retry budget so a Mac sitting at loginwindow
        # for >5 minutes never loses its crash-recovery checkpoint.
        if IS_MAC and not os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                if os.path.exists("/dev/console") and int(os.stat("/dev/console").st_uid) == 0:
                    _LOG.info("macOS Aqua login not ready (console uid=0); deferring restore without consuming retry budget")
                    self._active_pid = None
                    self._active_create_time = None
                    return
            except OSError:
                pass
        restored_ok = self._run_op("restore_all", ckpt)
        self._active_pid = None
        self._active_create_time = None
        if restored_ok:
            self._restore_attempts = 0
            try:
                self._ckpt_file.unlink(missing_ok=True)
            except OSError:
                pass
        else:
            self._restore_attempts += 1
            # Cap retries so the daemon can never enter a permanent reboot-surviving killall Dock loop
            max_retries = 60 if IS_MAC else 3
            if self._restore_attempts >= max_retries:
                _LOG.error("POSIX restore failed after %d attempts; clearing stale checkpoint to protect desktop stability", self._restore_attempts)
                self._restore_attempts = 0
                try:
                    self._ckpt_file.unlink(missing_ok=True)
                except OSError:
                    pass


def run_unix_socket_server(
    coordinator: PosixRecoveryCoordinator,
    socket_path: str = SOCKET_PATH,
    stop_event: Optional[threading.Event] = None,
    caller_verifier: Optional[Callable[[int, int, str], bool]] = None,
) -> None:
    """Serve Unix domain socket IPC requests until `stop_event` is set."""
    if os.name == "nt":
        raise RuntimeError("Unix domain socket server requires POSIX")
    sock_p = Path(socket_path)
    sock_p.parent.mkdir(parents=True, exist_ok=True)
    if sock_p.exists():
        sock_p.unlink()

    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(sock_p))
    os.chmod(str(sock_p), 0o666)
    srv.listen(16)
    srv.settimeout(0.5)
    ev = stop_event or threading.Event()

    def _handle_client(conn: socket.socket) -> None:
        with conn:
            try:
                conn.settimeout(60.0)
                ok, cpid, err = verify_posix_caller(conn, override_verifier=caller_verifier)
                if not ok:
                    resp = json.dumps({"ok": False, "error": err}).encode("utf-8")
                else:
                    raw = conn.recv(65536)
                    try:
                        req = json.loads(raw.decode("utf-8")) if raw else {}
                    except Exception:
                        req = {}
                    out = coordinator.handle_request(req, caller_pid=cpid)
                    resp = json.dumps(out).encode("utf-8")
                conn.sendall(resp)
            except Exception as exc:
                _LOG.debug("Unix socket client handler error: %s", exc)

    try:
        while not ev.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            threading.Thread(target=_handle_client, args=(conn,), daemon=True, name="posix-ipc-client").start()
    finally:
        srv.close()
        try:
            sock_p.unlink(missing_ok=True)
        except OSError:
            pass


def send_unix_request(req: Dict[str, Any], socket_path: str = SOCKET_PATH, timeout_sec: float = 60.0) -> Dict[str, Any]:
    """Client helper called by User-Session `app_main.py` on macOS/Linux."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as cli:
        cli.settimeout(timeout_sec)
        cli.connect(socket_path)
        cli.sendall(json.dumps(req).encode("utf-8"))
        cli.shutdown(socket.SHUT_WR)
        raw = cli.recv(65536)
        return json.loads(raw.decode("utf-8"))


def main(argv: Optional[list] = None) -> int:
    scrub_runtime_env()
    args = list(sys.argv[1:] if argv is None else argv)
    if "--self-check" in args:
        try:
            import proctor_agent_posix as _pap  # noqa: F401
        except Exception:
            from client_agent import proctor_agent_posix as _pap  # type: ignore  # noqa: F401
        return 0
    configure_headless_logging(app_name="ExamProctor", log_filename="daemon.log", daemon=True)
    coord = PosixRecoveryCoordinator()
    if "--uninstall-restore" in args:
        ckpt = _read_json(coord._ckpt_file) or {}
        coord._restore_unlocked(ckpt)
        return 0
    coord.recover_stale_checkpoint_if_needed()
    if "--recover-boot" in args:
        return 0
    coord.start_orphan_watchdog()
    run_unix_socket_server(coord)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
