"""
===============================================================================
EXAMPROCTOR — HEADLESS LOGGING & RUNTIME ENVIRONMENT HARDENING
===============================================================================
Standard-library-only bootstrap for GUI / `--noconsole` / Service / Daemon
execution across Windows, macOS, and Linux.

1. Strips dangerous injection environment variables before importing GUI/Qt or
   spawning Chromium subprocesses.
2. Resolves OS-standard writable rotating log directories:
   - Windows: %ProgramData%\\ExamProctor\\logs (daemon/admin) -> %LOCALAPPDATA%\\ExamProctor\\logs
   - macOS:   /Library/Logs/ExamProctor (root daemon) -> ~/Library/Logs/ExamProctor
   - Linux:   /var/log/examproctor (root daemon) -> ~/.local/state/examproctor/logs
3. Replaces `sys.stdout` and `sys.stderr` (including when `None` under
   Nuitka `--windows-console-mode=disable` / PyInstaller `--noconsole`) with
   a thread-safe `_TeeStream` so legacy `print()` calls never raise
   `AttributeError` and every diagnostic reaches disk safely.
===============================================================================
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

_SCRUB_ENV_VARS = (
    "QTWEBENGINE_REMOTE_DEBUGGING",
    "QTWEBENGINE_CHROMIUM_FLAGS",
    "QT_QPA_PLATFORM_PLUGIN_PATH",
    "QT_PLUGIN_PATH",
    "QT_DEBUG_PLUGINS",
    "QT_QPA_PLATFORMTHEME",
    "LD_PRELOAD",
    "LD_LIBRARY_PATH",
    "DYLD_INSERT_LIBRARIES",
    "DYLD_LIBRARY_PATH",
    "DYLD_FRAMEWORK_PATH",
    "PYTHONHOME",
    "PYTHONPATH",
    "PYTHONSTARTUP",
    "PYTHONUSERBASE",
    "NODE_OPTIONS",
    "ELECTRON_RUN_AS_NODE",
)

_LOG_LOCK = threading.Lock()
_CONFIGURED = False


def scrub_runtime_env() -> None:
    """Remove debugger, dynamic-linker preload, and Python path injection vars.

    Note: Does NOT alter process behavior during pytest runs (`PYTEST_CURRENT_TEST`)
    so test harnesses inspecting PYTHONPATH keep working.
    """
    if os.environ.get("PYTEST_CURRENT_TEST"):
        for var in ("QTWEBENGINE_REMOTE_DEBUGGING", "QTWEBENGINE_CHROMIUM_FLAGS"):
            os.environ.pop(var, None)
        return
    for var in _SCRUB_ENV_VARS:
        os.environ.pop(var, None)
    if sys.platform.startswith("linux") and not os.environ.get("QT_QPA_PLATFORM"):
        if os.environ.get("DISPLAY"):
            os.environ["QT_QPA_PLATFORM"] = "xcb"


def _is_root_or_admin() -> bool:
    if os.name == "nt":
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    try:
        return os.geteuid() == 0
    except Exception:
        return False


def _dir_writable(path: Path, log_filename: str = "") -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".write_test_{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        if log_filename:
            target = path / log_filename
            if target.exists():
                with open(target, "a", encoding="utf-8"):
                    pass
        return True
    except Exception:
        return False


def resolve_log_dir(app_name: str = "ExamProctor", daemon: bool = False, log_filename: str = "") -> Path:
    """Resolve an OS-appropriate writable directory for rotating runtime logs."""
    candidates: list[Path] = []
    if os.name == "nt":
        prog_data = os.environ.get("ProgramData") or os.environ.get("ALLUSERSPROFILE")
        local_app = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if daemon or _is_root_or_admin():
            if prog_data:
                candidates.append(Path(prog_data) / app_name / "logs")
        if local_app:
            candidates.append(Path(local_app) / app_name / "logs")
        if prog_data and (Path(prog_data) / app_name / "logs") not in candidates:
            candidates.append(Path(prog_data) / app_name / "logs")
    elif sys.platform == "darwin":
        if daemon or _is_root_or_admin():
            candidates.append(Path("/Library/Logs") / app_name)
        candidates.append(Path.home() / "Library" / "Logs" / app_name)
    else:
        slug = app_name.lower()
        if daemon or _is_root_or_admin():
            candidates.append(Path("/var/log") / slug)
        xdg_state = os.environ.get("XDG_STATE_HOME")
        base_state = Path(xdg_state) if xdg_state else (Path.home() / ".local" / "state")
        candidates.append(base_state / slug / "logs")

    tmp_fallback = Path(os.environ.get("TMPDIR") or os.environ.get("TEMP") or "/tmp") / app_name / "logs"
    candidates.append(tmp_fallback)

    for cand in candidates:
        if _dir_writable(cand, log_filename=log_filename):
            return cand
    tmp_fallback.mkdir(parents=True, exist_ok=True)
    return tmp_fallback


class _TeeStream:
    """Line-buffered stream proxy safe when wrapped around `None` stdio handles."""

    def __init__(self, wrapped, logger: logging.Logger, level: int) -> None:
        self._wrapped = wrapped
        self._logger = logger
        self._level = level
        self._buf = ""
        self._lock = threading.Lock()
        self._tls = threading.local()
        self.encoding = getattr(wrapped, "encoding", None) or "utf-8"

    def writable(self) -> bool:
        return True

    def isatty(self) -> bool:
        return False

    def write(self, data: str) -> int:
        if not data:
            return 0
        text = str(data)
        if self._wrapped is not None:
            try:
                self._wrapped.write(text)
            except Exception:
                pass
        if getattr(self._tls, "in_log", False):
            return len(text)
        lines = []
        with self._lock:
            self._buf += text
            while "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                stripped = line.rstrip("\r")
                if stripped:
                    lines.append(stripped)
        if lines:
            self._tls.in_log = True
            try:
                for stripped in lines:
                    try:
                        self._logger.log(self._level, "%s", stripped)
                    except Exception:
                        pass
            finally:
                self._tls.in_log = False
        return len(text)

    def writelines(self, lines) -> None:
        for line in lines:
            self.write(line)

    def flush(self) -> None:
        if self._wrapped is not None:
            try:
                self._wrapped.flush()
            except Exception:
                pass
        with self._lock:
            rem = self._buf.strip()
            self._buf = ""
        if rem:
            try:
                self._logger.log(self._level, "%s", rem)
            except Exception:
                pass


def configure_headless_logging(
    app_name: str = "ExamProctor",
    log_filename: str = "agent.log",
    daemon: bool = False,
    log_dir: Optional[Path] = None,
    redirect_stdio: bool = True,
) -> Path:
    """Configure rotating file logs and install `None`-safe stdio shims once.

    Returns the resolved log file path.
    """
    global _CONFIGURED
    target_dir = Path(log_dir) if log_dir else resolve_log_dir(app_name=app_name, daemon=daemon, log_filename=log_filename)
    target_dir.mkdir(parents=True, exist_ok=True)
    log_path = target_dir / log_filename

    with _LOG_LOCK:
        logger = logging.getLogger("examproctor")
        logger.setLevel(logging.INFO)
        logger.propagate = False

        if not _CONFIGURED:
            try:
                handler = RotatingFileHandler(
                    str(log_path),
                    maxBytes=5 * 1024 * 1024,
                    backupCount=3,
                    encoding="utf-8",
                )
            except OSError:
                fallback_dir = Path(os.environ.get("TMPDIR") or os.environ.get("TEMP") or "/tmp") / app_name / "logs"
                fallback_dir.mkdir(parents=True, exist_ok=True)
                log_path = fallback_dir / log_filename
                handler = RotatingFileHandler(
                    str(log_path),
                    maxBytes=5 * 1024 * 1024,
                    backupCount=3,
                    encoding="utf-8",
                )
            handler.setFormatter(
                logging.Formatter("%(asctime)s [%(levelname)s] [%(threadName)s] %(message)s")
            )
            logger.addHandler(handler)

            if redirect_stdio and not os.environ.get("PYTEST_CURRENT_TEST"):
                if not isinstance(sys.stdout, _TeeStream):
                    sys.stdout = _TeeStream(sys.stdout, logger, logging.INFO)  # type: ignore[assignment]
                if not isinstance(sys.stderr, _TeeStream):
                    sys.stderr = _TeeStream(sys.stderr, logger, logging.ERROR)  # type: ignore[assignment]
            _CONFIGURED = True

    return log_path


def get_logger(name: str = "examproctor") -> logging.Logger:
    return logging.getLogger(name if name.startswith("examproctor") else f"examproctor.{name}")
