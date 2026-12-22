"""
===============================================================================
EXAMPROCTOR — HARDENED PYSIDE6 / QTWEBENGINE KIOSK BROWSER SHELL
===============================================================================
Zero-Chrome embedded Chromium examination shell implementing:
  1. Pre-QApplication environment & argv scrubbing (blocks remote debugging,
     arbitrary Chromium flags, LD_PRELOAD, DYLD_INSERT_LIBRARIES, PYTHONPATH).
  2. Explicit verification of bundled QtWebEngine artifacts (`QtWebEngineProcess`,
     `icudtl.dat`, `qtwebengine_resources*.pak`, `locales/`).
  3. Ephemeral off-the-record `QWebEngineProfile` (memory-only cookies/cache;
     zero disk persistence of questions, drafts, or session tokens).
  4. `QWebEngineUrlRequestInterceptor` blocking all origins outside `server_origin`
     (allowing `blob:`/`data:` and WS/WSS for Monaco, Web Workers & XTerm).
  5. Blocked popups (`createWindow -> None`), disabled DevTools, disabled context
     menus, blocked `Paste`, while preserving `Ctrl+C` (`SIGINT`) in terminals.
  6. Mandatory Upgrade #1 — Decoupled low-level OS input hook thread bridge
     (`AgentHookBridge(QObject)` with thread-safe `Signal`s) so `WH_KEYBOARD_LL`
     / `CGEventTap` `GetMessageW`/`CFRunLoopRun` loops NEVER share the Qt UI
     thread (prevents Windows `LowLevelHooksTimeout` 300ms silent unhooking).
  7. Mandatory Upgrade #2 — Dynamic Multi-Monitor Black Curtains covering every
     non-primary display in `QGuiApplication.screens()`, listening dynamically to
     `screenAdded` and `screenRemoved` signals on monitor hot-plug.
===============================================================================
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

try:
    from .logging_setup import configure_headless_logging, scrub_runtime_env
except Exception:
    try:
        from logging_setup import configure_headless_logging, scrub_runtime_env  # type: ignore[no-redef]
    except Exception:  # pragma: no cover - fallback when imported standalone
        def scrub_runtime_env() -> None:
            for v in ("QTWEBENGINE_REMOTE_DEBUGGING", "QTWEBENGINE_CHROMIUM_FLAGS"):
                os.environ.pop(v, None)

        def configure_headless_logging(*args, **kwargs) -> Path:  # type: ignore[misc]
            return Path("agent.log")


_LOG = logging.getLogger("examproctor.web_shell")
_SHELL_MAC_CACHE: Optional[str] = None
_VIRTUAL_MAC_OUIDS = ("00155d", "005056", "080027", "0a0027", "525400", "000569", "000c29", "001c14", "00163e", "001c42")


def _get_device_mac_address() -> str:
    """Resolve primary physical hardware MAC address formatted XX:XX:XX:XX:XX:XX."""
    global _SHELL_MAC_CACHE
    if _SHELL_MAC_CACHE is not None:
        return _SHELL_MAC_CACHE
    candidates: List[str] = []
    try:
        import psutil  # type: ignore
        stats = psutil.net_if_stats()
        ranked: List[Tuple[int, str]] = []
        for iface, addrs in psutil.net_if_addrs().items():
            st = stats.get(iface)
            is_up = bool(st and getattr(st, "isup", False))
            low_name = str(iface or "").lower()
            is_loop = "loopback" in low_name or low_name == "lo"
            for addr in addrs:
                raw = getattr(addr, "address", None)
                if not raw:
                    continue
                clean = re.sub(r"[^0-9a-f]", "", str(raw).lower())
                if len(clean) != 12 or clean in ("000000000000", "ffffffffffff") or int(clean, 16) == 0:
                    continue
                prio = 0
                if not is_up:
                    prio += 2
                if is_loop:
                    prio += 8
                if clean[:6] in _VIRTUAL_MAC_OUIDS or any(v in low_name for v in ("vethernet", "docker", "wsl", "vmware", "virtualbox", "vbox", "utun", "awdl", "llw")):
                    prio += 4
                ranked.append((prio, clean))
        ranked.sort(key=lambda item: item[0])
        for _prio, clean in ranked:
            if clean not in candidates:
                candidates.append(clean)
    except Exception:
        pass
    try:
        node = uuid.getnode()
        if node:
            node_hex = f"{node:012x}".lower()
            if node_hex not in ("000000000000", "ffffffffffff") and (candidates or (node & 0x010000000000) == 0):
                if node_hex not in candidates:
                    candidates.append(node_hex)
            elif node_hex not in ("000000000000", "ffffffffffff") and not candidates:
                candidates.append(node_hex)
    except Exception:
        pass
    if candidates:
        c = candidates[0]
        _SHELL_MAC_CACHE = ":".join(c[i:i + 2].upper() for i in range(0, 12, 2))
    else:
        _SHELL_MAC_CACHE = ""
    return _SHELL_MAC_CACHE

_BLOCKED_VALUE_FLAGS = (
    "--remote-debugging-port",
    "--remote-debugging-address",
    "--remote-allow-origins",
    "--load-extension",
    "--user-data-dir",
    "--js-flags",
    "--proxy-server",
    "--proxy-pac-url",
    "--host-resolver-rules",
)
_BLOCKED_BOOL_FLAGS = (
    "--disable-web-security",
    "--allow-file-access-from-files",
    "--ignore-certificate-errors",
    "--allow-running-insecure-content",
    "--disable-blink-features",
    "--no-proxy-server",
)


def scrub_chromium_env() -> None:
    """Scrub Chromium, Qt plugin, and linker injection env vars BEFORE QApplication."""
    scrub_runtime_env()
    # Hard-lock internal Chromium debugging & sandbox disable off
    os.environ.pop("QTWEBENGINE_DISABLE_SANDBOX", None)


def filter_chromium_argv(argv: Sequence[str]) -> List[str]:
    """Strip any injected Chromium debug/extension flags from argv before QApplication."""
    if not argv:
        return []
    cleaned = [str(argv[0])]
    items = [str(a) for a in argv[1:]]
    i = 0
    while i < len(items):
        arg = items[i]
        low = arg.lower()
        if any(low.startswith(pref + "=") for pref in _BLOCKED_VALUE_FLAGS + _BLOCKED_BOOL_FLAGS):
            i += 1
            continue
        if low in _BLOCKED_BOOL_FLAGS:
            i += 1
            continue
        if low in _BLOCKED_VALUE_FLAGS:
            if i + 1 < len(items) and not items[i + 1].startswith("-"):
                i += 2
            else:
                i += 1
            continue
        cleaned.append(arg)
        i += 1
    return cleaned


def extract_origin(url: str) -> str:
    """Return canonical lowercase scheme://netloc origin (with explicit default port preserved)."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme.lower() not in ("http", "https", "ws", "wss") or not parsed.netloc:
        return ""
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def _equivalent_loopback_origins(origin: str) -> Tuple[str, ...]:
    if not origin:
        return ()
    parsed = urlparse(origin)
    host = (parsed.hostname or "").lower()
    port = f":{parsed.port}" if parsed.port else ""
    schemes = ("http", "ws") if parsed.scheme == "http" else ("https", "wss")
    hosts = [host]
    if host == "localhost":
        hosts.append("127.0.0.1")
    elif host == "127.0.0.1":
        hosts.append("localhost")
    out: List[str] = []
    for sch in schemes:
        for h in hosts:
            val = f"{sch}://{h}{port}"
            if val not in out:
                out.append(val)
    return tuple(out)


_CHROMIUM_PDF_EXTENSION_PREFIX = "chrome-extension://mhjfbmdgcfjbbpaeojofohoefgiehjai/"


def is_url_allowed(
    target_url: str,
    allowed_origin: str,
    extra_origins: Iterable[str] = (),
) -> bool:
    """Strict URL allowlist enforced inside `QWebEngineUrlRequestInterceptor`."""
    raw = (target_url or "").strip()
    if not raw:
        return False
    parsed = urlparse(raw)
    scheme = parsed.scheme.lower()
    if scheme == "chrome-extension":
        # Allow Chromium's built-in internal PDFium viewer extension resources so
        # embedded <iframe src="blob:..."> PDF question papers render cleanly.
        return raw.lower().startswith(_CHROMIUM_PDF_EXTENSION_PREFIX)
    if scheme in ("blob", "data"):
        # Allow embedded blob:/data: resources (Monaco workers, canvas snapshots);
        # reject nested external URL payloads inside blob: except our origin.
        if scheme == "blob" and parsed.path:
            inner_origin = extract_origin(parsed.path)
            if inner_origin:
                return is_url_allowed(parsed.path, allowed_origin, extra_origins)
        return True
    if scheme == "about":
        return raw.lower() in ("about:blank", "about:srcdoc")
    if scheme in ("file", "chrome", "devtools", "view-source", "ftp", "javascript"):
        return False
    if scheme not in ("http", "https", "ws", "wss"):
        return False

    cand_origin = extract_origin(raw)
    if not cand_origin:
        return False

    permitted = set(_equivalent_loopback_origins(extract_origin(allowed_origin)))
    for extra in extra_origins:
        permitted.update(_equivalent_loopback_origins(extract_origin(extra)))
    return cand_origin in permitted


def _is_frozen_bundle() -> bool:
    return bool(getattr(sys, "frozen", False) or "__compiled__" in globals())


def _candidate_qt_roots(search_roots: Iterable[Path] = ()) -> List[Path]:
    roots = [Path(r) for r in search_roots if r]
    if roots:
        return roots
    if _is_frozen_bundle():
        exe_dir = Path(sys.executable).resolve().parent
        return [
            exe_dir,
            exe_dir / "PySide6",
            exe_dir / "PySide6" / "Qt",
            exe_dir.parent / "Frameworks",
            exe_dir.parent / "Resources",
        ]
    try:
        import PySide6  # type: ignore

        pkg = Path(PySide6.__file__).resolve().parent
        return [pkg / "Qt", pkg]
    except Exception:
        return []


def verify_webengine_resources(search_roots: Iterable[Path] = ()) -> Tuple[bool, List[str]]:
    """Verify critical QtWebEngine subprocess & ICU/PAK files exist when frozen.

    Prevents silent white-screen failures in Nuitka `--standalone` or WiX v5 installs.
    Also configures `QTWEBENGINEPROCESS_PATH` / `QTWEBENGINE_RESOURCES_PATH` when found.
    Returns `(ok, missing_items)`.
    """
    roots = _candidate_qt_roots(search_roots)
    if not roots:
        return True, []

    proc_names = (
        ("QtWebEngineProcess.exe",)
        if os.name == "nt"
        else ("QtWebEngineProcess.app", "QtWebEngineProcess")
        if sys.platform == "darwin"
        else ("QtWebEngineProcess",)
    )
    required_files = ("icudtl.dat", "qtwebengine_resources.pak")
    missing: List[str] = []

    def _find_under_roots(names: Tuple[str, ...]) -> Optional[Path]:
        for root in roots:
            if not root.exists():
                continue
            for n in names:
                direct = root / n
                if direct.exists():
                    return direct
                hit = next(root.rglob(n), None)
                if hit is not None:
                    return hit
        return None

    proc_hit = _find_under_roots(proc_names)
    if proc_hit is None:
        missing.append("/".join(proc_names))
    elif not os.environ.get("QTWEBENGINEPROCESS_PATH"):
        if proc_hit.is_file():
            os.environ["QTWEBENGINEPROCESS_PATH"] = str(proc_hit)
        elif proc_hit.is_dir():
            mac_bin = proc_hit / "Contents" / "MacOS" / "QtWebEngineProcess"
            if mac_bin.is_file():
                os.environ["QTWEBENGINEPROCESS_PATH"] = str(mac_bin)

    for req in required_files:
        req_hit = _find_under_roots((req,))
        if req_hit is None:
            missing.append(req)
        elif (
            req == "icudtl.dat"
            and not os.environ.get("QTWEBENGINE_RESOURCES_PATH")
            and req_hit.is_file()
            and req_hit.stat().st_size > 0
        ):
            os.environ["QTWEBENGINE_RESOURCES_PATH"] = str(req_hit.parent)

    locales_hit = _find_under_roots(("qtwebengine_locales",))
    if locales_hit is not None and locales_hit.is_dir() and not os.environ.get("QTWEBENGINE_LOCALES_PATH"):
        os.environ["QTWEBENGINE_LOCALES_PATH"] = str(locales_hit)

    return (len(missing) == 0), missing


class _LocalhostTcpBridge:
    """In-process loopback TCP forwarder so non-localhost HTTP LAN/Hotspot origins run as a Secure Context."""

    def __init__(self, target_host: str, target_port: int, namespace: str = "") -> None:
        import socket
        import zlib

        self._target_host = target_host
        self._target_port = int(target_port)
        self._stop_ev = threading.Event()
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        elif os.name != "nt":
            self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

        # Deterministic port per (target, namespace) keeps Chromium localStorage origin intact across restarts
        seed = zlib.crc32(f"{namespace}|{target_host}:{target_port}".encode("utf-8"))
        base_port = 18473 + (seed % 10000)
        bound = False
        for cand in [base_port + offset for offset in range(16)] + [0]:
            try:
                self._srv.bind(("127.0.0.1", cand))
                bound = True
                break
            except OSError:
                continue
        if not bound:
            self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(64)
        self._srv.settimeout(0.5)
        self.port = int(self._srv.getsockname()[1])
        self._conns: List[socket.socket] = []
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._accept_loop, name="examproctor-lan-bridge", daemon=True)
        self._thread.start()

    def _track(self, sock: Any) -> None:
        with self._lock:
            self._conns.append(sock)

    def _pipe(self, src: Any, dst: Any) -> None:
        import socket

        try:
            while not self._stop_ev.is_set():
                data = src.recv(65536)
                if not data:
                    break
                dst.sendall(data)
        except OSError:
            pass
        finally:
            try:
                dst.shutdown(socket.SHUT_WR)
            except OSError:
                pass

    def _accept_loop(self) -> None:
        import socket

        while not self._stop_ev.is_set():
            try:
                cli, _ = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                cli.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                upstream = socket.create_connection((self._target_host, self._target_port), timeout=10)
                upstream.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                upstream.settimeout(None)
            except OSError:
                try:
                    cli.close()
                except OSError:
                    pass
                continue
            self._track(cli)
            self._track(upstream)

            def _relay_pair(a: Any, b: Any) -> None:
                t1 = threading.Thread(target=self._pipe, args=(a, b), daemon=True)
                t2 = threading.Thread(target=self._pipe, args=(b, a), daemon=True)
                t1.start()
                t2.start()
                t1.join()
                t2.join()
                with self._lock:
                    for s in (a, b):
                        try:
                            self._conns.remove(s)
                        except ValueError:
                            pass
                for s in (a, b):
                    try:
                        s.close()
                    except OSError:
                        pass

            threading.Thread(target=_relay_pair, args=(cli, upstream), daemon=True).start()

    def stop(self) -> None:
        import socket

        self._stop_ev.set()
        try:
            self._srv.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self._srv.close()
        except OSError:
            pass
        with self._lock:
            conns = list(self._conns)
            self._conns.clear()
        for s in conns:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                s.close()
            except OSError:
                pass
        if getattr(self, "_thread", None) and self._thread.is_alive():
            self._thread.join(timeout=1.5)


def _qt_available() -> bool:
    try:
        import PySide6.QtWebEngineWidgets  # noqa: F401
        import PySide6.QtWidgets  # noqa: F401
        return True
    except Exception:
        return False


def _should_bridge_lan_http(origin: str) -> Optional[Tuple[str, int]]:
    parsed = urlparse(origin or "")
    if parsed.scheme.lower() != "http" or not parsed.hostname:
        return None
    host = parsed.hostname.lower()
    if host in ("localhost", "127.0.0.1", "::1"):
        return None
    port = int(parsed.port or 80)
    return parsed.hostname, port


_SOFTWARE_GPU_TTL_SECONDS = 7 * 86400


def _software_gpu_flag_path(app_title: str = "ExamProctor") -> Path:
    """Return per-user fallback marker path used when hardware GPU/renderer crashes."""
    clean = "ExamProctorFaculty" if "faculty" in (app_title or "").lower() else "ExamProctor"
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        root = base / clean
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support" / clean
    else:
        root = Path.home() / ".cache" / clean.lower()
    root.mkdir(parents=True, exist_ok=True)
    return root / "software_gpu.flag"


def _clear_software_gpu_flag(app_title: str = "ExamProctor") -> None:
    try:
        flag = _software_gpu_flag_path(app_title)
        if flag.exists():
            flag.unlink()
    except Exception:
        pass


def _is_software_gpu_active(app_title: str = "ExamProctor") -> bool:
    """Return True if software GPU mode was forced or triggered within TTL."""
    if os.environ.get("EXAMPROCTOR_HARDWARE_GPU", "").strip() == "1" or "--hardware-gpu" in sys.argv[1:]:
        _clear_software_gpu_flag(app_title)
        return False
    if os.environ.get("EXAMPROCTOR_SOFTWARE_GPU", "").strip() == "1" or "--software-gpu" in sys.argv[1:]:
        return True
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    try:
        flag = _software_gpu_flag_path(app_title)
        if flag.is_file():
            raw = flag.read_text(encoding="utf-8", errors="ignore").strip()
            ts = None
            if raw.startswith("{"):
                import json as _json

                try:
                    ts = float(_json.loads(raw).get("ts") or 0.0)
                except Exception:
                    ts = None
            if ts is None or ts <= 0:
                ts = flag.stat().st_mtime
            if (time.time() - ts) > _SOFTWARE_GPU_TTL_SECONDS:
                _clear_software_gpu_flag(app_title)
            else:
                return True
    except Exception:
        pass
    if os.name == "nt":
        try:
            return _has_only_basic_display_adapter()
        except Exception:
            return False
    return False


def _write_software_gpu_flag(app_title: str, reason: str, overlays: Sequence[str] = ()) -> None:
    try:
        import json as _json

        payload = _json.dumps(
            {
                "ts": time.time(),
                "reason": str(reason or "render_crash"),
                "overlays": list(overlays or ()),
            }
        )
        _software_gpu_flag_path(app_title).write_text(payload, encoding="utf-8")
    except Exception:
        pass


def _detect_conflicting_overlay_dlls() -> List[str]:
    """Return known third-party overlay/audio/NVIDIA hook DLLs loaded into host or WebEngine child processes."""
    if os.name != "nt":
        return []
    targets = (
        "nvspcap",
        "nvcamera",
        "nvngx",
        "nvapi64",
        "nvofapi",
        "nvpresent",
        "nahimic",
        "a-volute",
        "rtsshooks",
        "discordhook",
        "overwolf",
        "gameoverlayrenderer",
        "sonicstudio",
    )
    found: List[str] = []
    pids: List[int] = [os.getpid()]
    try:
        import psutil  # type: ignore

        try:
            for ch in psutil.Process(os.getpid()).children(recursive=True):
                if "webengine" in (ch.name() or "").lower() or ch.pid not in pids:
                    pids.append(ch.pid)
        except Exception:
            pass
        for pid in pids:
            try:
                for mm in psutil.Process(pid).memory_maps():
                    p_low = (getattr(mm, "path", "") or "").lower()
                    if p_low.endswith(".dll") and any(t in p_low for t in targets):
                        name = Path(mm.path).name
                        if name not in found:
                            found.append(name)
            except Exception:
                continue
        return found
    except Exception:
        pass

    # Fallback without psutil (e.g. Faculty Nuitka build): enumerate modules via kernel32 Toolhelp32Snapshot
    try:
        from ctypes import wintypes

        class _MODULEENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("th32ModuleID", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("GlblcntUsage", wintypes.DWORD),
                ("ProccntUsage", wintypes.DWORD),
                ("modBaseAddr", ctypes.c_void_p),
                ("modBaseSize", wintypes.DWORD),
                ("hModule", wintypes.HMODULE),
                ("szModule", wintypes.WCHAR * 256),
                ("szExePath", wintypes.WCHAR * 260),
            ]

        snap = ctypes.windll.kernel32.CreateToolhelp32Snapshot(0x00000018, os.getpid())
        if snap and snap != ctypes.c_void_p(-1).value:
            try:
                me = _MODULEENTRY32W()
                me.dwSize = ctypes.sizeof(me)
                if ctypes.windll.kernel32.Module32FirstW(snap, ctypes.byref(me)):
                    while True:
                        mod_path = (me.szExePath or me.szModule or "").strip()
                        p_low = mod_path.lower()
                        if p_low.endswith(".dll") and any(t in p_low for t in targets):
                            name = Path(mod_path).name
                            if name not in found:
                                found.append(name)
                        if not ctypes.windll.kernel32.Module32NextW(snap, ctypes.byref(me)):
                            break
            finally:
                ctypes.windll.kernel32.CloseHandle(snap)
    except Exception:
        pass
    return found


def _harden_windows_process_mitigations() -> bool:
    """Block legacy Windows extension-point DLL injections (AppInit_DLLs / global hooks)."""
    if os.name != "nt" or os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    try:
        # ProcessExtensionPointDisablePolicy (6): disables AppInit_DLLs, legacy IME hooks,
        # and global SetWindowsHookEx DLL injections without blocking PySide6/system DLLs.
        val = ctypes.c_uint32(1)
        ok = bool(ctypes.windll.kernel32.SetProcessMitigationPolicy(6, ctypes.byref(val), ctypes.sizeof(val)))
        if ok:
            _LOG.info("Enabled Windows ProcessExtensionPointDisablePolicy mitigation")
        return ok
    except Exception:
        return False


def _has_only_basic_display_adapter() -> bool:
    """Return True if Windows has only Microsoft Basic Display Adapter (no hardware GPU driver)."""
    if os.name != "nt":
        return False
    try:
        from ctypes import wintypes

        class _DISPLAY_DEVICEW(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("DeviceName", wintypes.WCHAR * 32),
                ("DeviceString", wintypes.WCHAR * 128),
                ("StateFlags", wintypes.DWORD),
                ("DeviceID", wintypes.WCHAR * 128),
                ("DeviceKey", wintypes.WCHAR * 128),
            ]

        dd = _DISPLAY_DEVICEW()
        dd.cb = ctypes.sizeof(dd)
        i = 0
        attached: List[str] = []
        while ctypes.windll.user32.EnumDisplayDevicesW(None, i, ctypes.byref(dd), 0):
            if dd.StateFlags & 1:
                attached.append((dd.DeviceString or "").strip())
            i += 1
            dd.cb = ctypes.sizeof(dd)
        if not attached:
            return False
        return all("basic display" in d.lower() or "basic render" in d.lower() for d in attached)
    except Exception:
        return False


_MAC_SLEEP_LOCK = threading.Lock()
_MAC_SLEEP_ASSERTION_ID: Optional[int] = None


def _set_windows_awake_state(keep_awake: bool) -> None:
    """Prevent display sleep / Modern Standby during locked exams on Windows & macOS."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    if os.name == "nt":
        try:
            # ES_CONTINUOUS (0x80000000) | ES_SYSTEM_REQUIRED (0x1) | ES_DISPLAY_REQUIRED (0x2)
            flags = 0x80000003 if keep_awake else 0x80000000
            ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint32(flags))
        except Exception:
            pass
    elif sys.platform == "darwin":
        global _MAC_SLEEP_ASSERTION_ID
        with _MAC_SLEEP_LOCK:
            try:
                iokit = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/IOKit.framework/IOKit")
                cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
                cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
                cf.CFStringCreateWithCString.restype = ctypes.c_void_p
                cf.CFRelease.argtypes = [ctypes.c_void_p]
                cf.CFRelease.restype = None
                iokit.IOPMAssertionCreateWithName.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_uint32,
                    ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_uint32),
                ]
                iokit.IOPMAssertionCreateWithName.restype = ctypes.c_int32
                iokit.IOPMAssertionRelease.argtypes = [ctypes.c_uint32]
                iokit.IOPMAssertionRelease.restype = ctypes.c_int32

                if _MAC_SLEEP_ASSERTION_ID is not None:
                    iokit.IOPMAssertionRelease(ctypes.c_uint32(_MAC_SLEEP_ASSERTION_ID))
                    _MAC_SLEEP_ASSERTION_ID = None

                if keep_awake:
                    # kIOPMAssertionTypePreventUserIdleDisplaySleep, kCFStringEncodingUTF8 = 0x08000100
                    a_type = cf.CFStringCreateWithCString(None, b"PreventUserIdleDisplaySleep", 0x08000100)
                    a_name = cf.CFStringCreateWithCString(None, b"ExamProctor Active Examination", 0x08000100)
                    aid = ctypes.c_uint32(0)
                    try:
                        if a_type and a_name:
                            rc = iokit.IOPMAssertionCreateWithName(a_type, 255, a_name, ctypes.byref(aid))
                            if rc == 0:
                                _MAC_SLEEP_ASSERTION_ID = int(aid.value)
                    finally:
                        if a_type:
                            cf.CFRelease(a_type)
                        if a_name:
                            cf.CFRelease(a_name)
            except Exception:
                pass


def _ensure_qapp(app_title: str = "ExamProctor") -> Tuple[Any, Any]:
    """Return process QApplication with consistent Organization/Application metadata."""
    scrub_chromium_env()
    use_software_gpu = _is_software_gpu_active(app_title)
    if sys.platform == "darwin":
        # Avoid macOS "Chromium Safe Storage" keychain prompts, occlusion throttling on M1-M4, and swipe nav
        flags = [
            "--use-mock-keychain",
            "--disable-features=CalculateNativeWinOcclusion",
            "--disable-background-timer-throttling",
            "--overscroll-history-navigation=0",
        ]
        if use_software_gpu:
            flags.extend(["--disable-gpu-compositing", "--disable-gpu-rasterization"])
            _LOG.warning("Running macOS QtWebEngine in software compositing fallback mode (--disable-gpu-compositing --disable-gpu-rasterization)")
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = " ".join(flags)
    elif os.name == "nt":
        _harden_windows_process_mitigations()
        # On hybrid NVIDIA Optimus / RTX systems, force stable ANGLE D3D11 and disable DXGI
        # DirectComposition overlays & Vulkan probing so Chromium does not black-screen,
        # tear diagonally, or drop webcam video frames under NVIDIA Overlay / Intel MPO.
        flags = [
            "--disable-direct-composition",
            "--disable-direct-composition-video-overlays",
            "--disable-features=CalculateNativeWinOcclusion,Vulkan",
            "--disable-background-timer-throttling",
        ]
        if use_software_gpu:
            os.environ.setdefault("QT_OPENGL", "software")
            os.environ.setdefault("QSG_RHI_BACKEND", "software")
            flags.extend([
                "--disable-gpu",
                "--disable-gpu-compositing",
                "--disable-gpu-rasterization",
                "--use-gl=angle",
                "--use-angle=swiftshader",
                "--enable-unsafe-swiftshader",
            ])
            _LOG.warning("Running Windows QtWebEngine in software GPU fallback mode (--disable-gpu --use-angle=swiftshader)")
        else:
            flags.extend(["--use-gl=angle", "--use-angle=d3d11"])
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = " ".join(flags)
    elif sys.platform.startswith("linux"):
        flags = [
            "--disable-features=CalculateNativeWinOcclusion,Vulkan",
            "--disable-background-timer-throttling",
        ]
        if use_software_gpu:
            flags.extend([
                "--disable-gpu",
                "--disable-gpu-compositing",
                "--disable-gpu-rasterization",
                "--enable-unsafe-swiftshader",
            ])
            _LOG.warning("Running Linux QtWebEngine in software GPU fallback mode")
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = " ".join(flags)
    clean_argv = filter_chromium_argv(sys.argv)
    if os.name == "nt":
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                # Enable Per-Monitor DPI Awareness v2 before any HWND/DWM calls so dragging between
                # 150% laptop displays and 100% external monitors stays crisp and properly scaled.
                ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            except Exception:
                pass
        try:
            aumid = (
                "UniversalAiUniversity.ExamProctorFaculty"
                if "faculty" in app_title.lower()
                else "UniversalAiUniversity.ExamProctor"
            )
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(aumid)
        except Exception:
            pass
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication

    class _ExamQApplication(QApplication):
        """QApplication subclass handling macOS FileOpen and quit/close guards directly without global event filters."""

        def __init__(self, argv_list: List[str]) -> None:
            super().__init__(argv_list)
            self._file_open_handler: Optional[Callable[[Any], bool]] = None
            self._quit_guard: Optional[Callable[[], bool]] = None

        def set_file_open_handler(self, handler: Optional[Callable[[Any], bool]]) -> None:
            self._file_open_handler = handler

        def set_quit_guard(self, guard: Optional[Callable[[], bool]]) -> None:
            self._quit_guard = guard

        def event(self, event: Any) -> bool:
            try:
                etype = event.type()
                if etype == QEvent.Type.Quit and self._quit_guard is not None and self._quit_guard():
                    event.ignore()
                    return True
                if (
                    sys.platform == "darwin"
                    and etype == QEvent.Type.FileOpen
                    and self._file_open_handler is not None
                ):
                    if self._file_open_handler(event):
                        event.accept()
                        return True
            except Exception:
                pass
            return super().event(event)

    app = QApplication.instance() or _ExamQApplication(clean_argv)
    app.setOrganizationName("Universal Ai University")
    app.setApplicationName(app_title)
    if hasattr(app, "setApplicationDisplayName"):
        try:
            app.setApplicationDisplayName(app_title)
        except Exception:
            pass
    return app, clean_argv


def clamp_window_rect(
    rect: Tuple[int, int, int, int],
    screens_avails: Sequence[Tuple[int, int, int, int]],
    *,
    min_w: int = 480,
    min_h: int = 420,
) -> Tuple[int, int, int, int]:
    """Clamp saved (x, y, w, h) window geometry onto the best connected screen's available work area."""
    rx, ry, rw, rh = (int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3]))
    valid_screens = [
        (int(sx), int(sy), int(sw), int(sh))
        for (sx, sy, sw, sh) in (screens_avails or [])
        if int(sw) > 0 and int(sh) > 0
    ]
    if not valid_screens:
        return (max(0, rx), max(0, ry), max(int(min_w), rw), max(int(min_h), rh))

    rx2, ry2 = rx + max(1, rw), ry + max(1, rh)
    best_screen = valid_screens[0]
    best_area = -1
    for scr in valid_screens:
        sx, sy, sw, sh = scr
        ix1, iy1 = max(rx, sx), max(ry, sy)
        ix2, iy2 = min(rx2, sx + sw), min(ry2, sy + sh)
        area = max(0, ix2 - ix1) * max(0, iy2 - iy1)
        if area > best_area:
            best_area = area
            best_screen = scr

    if best_area <= 0:
        cx, cy = rx + rw // 2, ry + rh // 2
        best_screen = min(
            valid_screens,
            key=lambda s: ((s[0] + s[2] // 2 - cx) ** 2 + (s[1] + s[3] // 2 - cy) ** 2),
        )

    sx, sy, sw, sh = best_screen
    eff_min_w = min(sw, max(320, int(min_w)))
    eff_min_h = min(sh, max(240, int(min_h)))
    cw = min(sw, max(eff_min_w, rw))
    ch = min(sh, max(eff_min_h, rh))
    cx_out = max(sx, min(sx + sw - cw, rx))
    cy_out = max(sy, min(sy + sh - ch, ry))
    return (int(cx_out), int(cy_out), int(cw), int(ch))


def _role_webengine_storage_dirs(app_name: str) -> Tuple[Path, Path]:
    """Return isolated persistent storage & cache paths for a given app role."""
    clean = "ExamProctorFaculty" if "faculty" in app_name.lower() else "ExamProctor"
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        root = base / clean / "WebEngine"
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support" / clean / "WebEngine"
    else:
        root = Path.home() / ".cache" / clean.lower() / "WebEngine"
    storage = root / "Storage"
    cache = root / "Cache"
    storage.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    return storage, cache


def prompt_desktop_shortcut_dialog(app_label: str = "ExamProctor", icon_path: str = "") -> bool:
    """Ask user on first run whether to keep a Desktop shortcut (defaults to Yes)."""
    if not _qt_available() or os.environ.get("PYTEST_CURRENT_TEST"):
        return True
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QMessageBox

    _ensure_qapp(app_label)
    box = QMessageBox()
    box.setWindowTitle(f"{app_label} — Desktop Shortcut")
    box.setIcon(QMessageBox.Icon.Question)
    if icon_path and os.path.isfile(icon_path):
        box.setWindowIcon(QIcon(icon_path))
    box.setText(f"Keep a Desktop shortcut for {app_label}?")
    box.setInformativeText(
        "Recommended: Yes — gives one-click access with your institution logo."
    )
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.setDefaultButton(QMessageBox.StandardButton.Yes)
    return box.exec() == int(QMessageBox.StandardButton.Yes)


def build_ico_from_image_bytes(raw_bytes: bytes, dest_ico: Path, app_title: str = "ExamProctor") -> bool:
    """Convert PNG/JPG/WEBP image bytes into a multi-size Windows .ico using Qt."""
    if not raw_bytes or not _qt_available():
        return False
    try:
        scrub_chromium_env()
        clean_argv = filter_chromium_argv(sys.argv)
        import struct
        from PySide6.QtCore import QBuffer, QIODevice, Qt
        from PySide6.QtGui import QImage

        # Must reuse _ensure_qapp with accurate app_title so process mitigations/AUMID/GPU flags match role
        _app, _ = _ensure_qapp(app_title)
        img = QImage.fromData(raw_bytes)
        if img.isNull():
            return False
        sizes = [256, 128, 64, 48, 32, 16]
        png_blobs = []
        for sz in sizes:
            scaled = img.scaled(
                sz,
                sz,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            canvas = QImage(sz, sz, QImage.Format.Format_ARGB32)
            canvas.fill(Qt.GlobalColor.transparent)
            from PySide6.QtGui import QPainter
            p = QPainter(canvas)
            x = (sz - scaled.width()) // 2
            y = (sz - scaled.height()) // 2
            p.drawImage(x, y, scaled)
            p.end()
            buf = QBuffer()
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            canvas.save(buf, "PNG")
            png_blobs.append(bytes(buf.data()))

        count = len(png_blobs)
        header = struct.pack("<HHH", 0, 1, count)
        offset = 6 + 16 * count
        entries = []
        for sz, blob in zip(sizes, png_blobs):
            dim = 0 if sz >= 256 else sz
            entries.append(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset))
            offset += len(blob)
        dest_ico.parent.mkdir(parents=True, exist_ok=True)
        dest_ico.write_bytes(header + b"".join(entries) + b"".join(png_blobs))
        return True
    except Exception as exc:
        _LOG.warning("Unable to build dynamic ICO from branding logo: %s", exc)
        return False


def show_error_dialog(title: str, message: str, app_title: str = "ExamProctor") -> None:
    """Display a modal error message in GUI builds where console stdout is hidden."""
    if not _qt_available():
        return
    try:
        from PySide6.QtWidgets import QMessageBox

        _ensure_qapp(app_title)
        QMessageBox.critical(None, str(title or f"{app_title} Error"), str(message or "Unexpected error."))
    except Exception as exc:
        _LOG.error("Unable to display error dialog (%s): %s", title, exc)


def forward_launch_to_existing_portal(uri_or_ticket: str, app_role: str = "student") -> bool:
    """Forward an exam launch URI/ticket to an already-open unlocked Portal window over IPC."""
    if not uri_or_ticket or not _qt_available():
        return False
    role_norm = str(app_role or "student").strip().lower()
    if role_norm == "faculty":
        return False
    try:
        import json as _json
        from PySide6.QtNetwork import QLocalSocket

        _ensure_qapp("ExamProctor")
        probe = QLocalSocket()
        probe.connectToServer("ExamProctor_SingleUI_v2")
        if not probe.waitForConnected(250):
            return False
        payload = b"LAUNCH:" + _json.dumps({"uri": str(uri_or_ticket).strip()}).encode("utf-8") + b"\n"
        probe.write(payload)
        probe.flush()
        probe.waitForBytesWritten(250)
        probe.waitForReadyRead(400)
        resp = bytes(probe.readAll()).decode("utf-8", errors="ignore").strip()
        probe.disconnectFromServer()
        return resp.startswith("OK")
    except Exception as exc:
        _LOG.debug("Portal IPC launch handoff unavailable: %s", exc)
        return False


def launch_kiosk_shell(
    start_url: str,
    *,
    allowed_origin: Optional[str] = None,
    kiosk_locked: bool = True,
    app_role: str = "student",
    icon_path: str = "",
    on_screen_change: Optional[Callable[[int, str], None]] = None,
    on_internal_launch: Optional[Callable[[str], None]] = None,
    on_enter_exam: Optional[Callable[[str, Any], Any]] = None,
    on_exit_exam: Optional[Callable[[str], Any]] = None,
    on_can_exit_exam: Optional[Callable[[str], bool]] = None,
    on_restore: Optional[Callable[[], Any]] = None,
    on_os_shutdown: Optional[Callable[[str], Any]] = None,
    on_check_update: Optional[Callable[[str], Any]] = None,
    on_apply_update: Optional[Callable[[str, Dict[str, Any], Callable[[int, str], None]], Dict[str, Any]]] = None,
    watchdog: Any = None,
    daemon: bool = False,
) -> int:
    """Launch the hardened `PySide6-WebEngine` desktop & examination shell window.

    Raises `RuntimeError` cleanly if `PySide6-WebEngine` is not installed yet
    or if compiled QtWebEngine subprocess/resource files are missing.
    """
    is_faculty_role = str(app_role or "student").strip().lower() == "faculty" and not bool(kiosk_locked)
    app_display_name = "ExamProctor Faculty" if is_faculty_role else "ExamProctor"
    log_app_name = "ExamProctorFaculty" if is_faculty_role else "ExamProctor"
    scrub_chromium_env()
    clean_argv = filter_chromium_argv(sys.argv)
    configure_headless_logging(app_name=log_app_name, daemon=daemon)

    if not _qt_available():
        raise RuntimeError(
            "PySide6 and PySide6-WebEngine are required to launch the embedded exam shell."
        )

    raw_origin = allowed_origin or extract_origin(start_url)
    if not raw_origin:
        raise ValueError(f"Invalid start_url origin: {start_url!r}")

    bridge: Optional[_LocalhostTcpBridge] = None
    lan_target = _should_bridge_lan_http(raw_origin) if not os.environ.get("PYTEST_CURRENT_TEST") else None
    if lan_target is not None:
        bridge = _LocalhostTcpBridge(lan_target[0], lan_target[1], namespace=log_app_name)
        origin = f"http://127.0.0.1:{bridge.port}"
        parsed_start = urlparse(start_url)
        q_part = f"?{parsed_start.query}" if parsed_start.query else ""
        f_part = f"#{parsed_start.fragment}" if parsed_start.fragment else ""
        start_url = f"{origin}{parsed_start.path or '/'}{q_part}{f_part}"
    else:
        origin = raw_origin

    ok_res, missing_res = verify_webengine_resources()
    if not ok_res:
        msg = f"Missing required QtWebEngine bundled resources: {', '.join(missing_res)}"
        _LOG.error(msg)
        if _is_frozen_bundle():
            raise RuntimeError(msg)

    # Configure Chromium GPU/ANGLE flags & QApplication BEFORE importing QtWebEngineCore/Widgets
    app, clean_argv = _ensure_qapp(app_display_name)

    import json as _json
    import tempfile as _tempfile
    from PySide6.QtCore import QEvent, QFile, QIODevice, QObject, QPoint, QPointF, QRect, QSettings, QStandardPaths, QTimer, Qt, QUrl, Signal, Slot
    from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QIcon, QKeySequence, QPainter, QPen, QPixmap, QShortcut
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWebChannel import QWebChannel
    from PySide6.QtWebEngineCore import (
        QWebEnginePage,
        QWebEngineProfile,
        QWebEngineScript,
        QWebEngineSettings,
        QWebEngineUrlRequestInterceptor,
    )
    from PySide6.QtWebEngineWidgets import QWebEngineView
    try:
        import PySide6.QtQuickWidgets  # noqa: F401
    except Exception:
        pass
    from PySide6.QtWidgets import (
        QApplication,
        QFileDialog,
        QFrame,
        QHBoxLayout,
        QLabel,
        QMainWindow,
        QPushButton,
        QSizeGrip,
        QVBoxLayout,
        QWidget,
    )

    try:
        app.setQuitOnLastWindowClosed(True)
    except Exception:
        pass

    def _resolve_app_icon(primary_icon_path: str) -> QIcon:
        ico = QIcon()
        cands: List[Path] = []
        if primary_icon_path:
            p0 = Path(primary_icon_path)
            cands.extend([p0, p0.with_suffix(".png"), p0.with_suffix(".icns")])
        exe_dir = Path(sys.executable).resolve().parent
        res_dir = exe_dir.parent / "Resources"
        root_dir = Path(__file__).resolve().parent.parent
        cands.extend([
            exe_dir / "installer" / "assets" / "ExamProctor.png",
            exe_dir / "installer" / "assets" / "ExamProctor.ico",
            exe_dir / "ExamProctor.png",
            exe_dir / "ExamProctor.ico",
            res_dir / "ExamProctor.icns",
            res_dir / "ExamProctor.png",
            res_dir / "ExamProctor.ico",
            root_dir / "installer" / "assets" / "ExamProctor.png",
            root_dir / "installer" / "assets" / "ExamProctor.ico",
        ])
        seen: set[str] = set()
        for cand in cands:
            try:
                key = str(cand)
                if key in seen or not cand.is_file():
                    continue
                seen.add(key)
                if cand.suffix.lower() == ".png":
                    pm = QPixmap(key)
                    if not pm.isNull():
                        ico.addPixmap(pm)
                else:
                    ico.addFile(key)
            except Exception:
                pass
        return ico

    resolved_app_icon = _resolve_app_icon(icon_path)
    if not resolved_app_icon.isNull():
        try:
            app.setWindowIcon(resolved_app_icon)
        except Exception:
            pass

    ipc_server = None
    ipc_name = f"{log_app_name}_SingleUI_v2"
    if not kiosk_locked and not os.environ.get("PYTEST_CURRENT_TEST"):
        probe = QLocalSocket()
        probe.connectToServer(ipc_name)
        if probe.waitForConnected(250):
            try:
                probe.write(b"FOCUS\n")
                probe.flush()
                probe.waitForBytesWritten(200)
                probe.disconnectFromServer()
            except Exception:
                pass
            if bridge is not None:
                bridge.stop()
            _LOG.info("Activated existing %s window; exiting duplicate instance.", app_display_name)
            return 0
        try:
            QLocalServer.removeServer(ipc_name)
            ipc_server = QLocalServer(app)
            if not ipc_server.listen(ipc_name):
                ipc_server = None
        except Exception:
            ipc_server = None

    class AgentHookBridge(QObject):
        """Thread-safe signal bridge connecting detached OS hook workers to Qt UI."""

        violation_signal = Signal(str, str)
        notice_signal = Signal(str, str)
        lock_signal = Signal(str)
        unlock_signal = Signal()
        finish_signal = Signal(str)
        status_signal = Signal(dict)

    class MultiMonitorCurtainManager(QObject):
        """Covers every non-primary screen with a frameless always-on-top black widget."""

        def __init__(self, qt_app: QGuiApplication, notify_cb: Optional[Callable[[int, str], None]]) -> None:
            super().__init__()
            self._app = qt_app
            self._notify_cb = notify_cb
            self._curtains: List[QWidget] = []
            self._active = False
            self._app.screenAdded.connect(self._on_screen_added)
            self._app.screenRemoved.connect(self._on_screen_removed)

        def set_active(self, enabled: bool) -> None:
            self._active = bool(enabled)
            self.sync_screens("sync")

        def _clear_curtains(self) -> None:
            for w in self._curtains:
                try:
                    w.hide()
                    w.close()
                    w.deleteLater()
                except Exception:
                    pass
            self._curtains.clear()

        def sync_screens(self, reason: str = "sync") -> int:
            self._clear_curtains()
            screens = list(self._app.screens() or [])
            if not self._active:
                return len(screens)
            primary = self._app.primaryScreen()
            for scr in screens:
                if scr == primary:
                    continue
                curtain = QWidget(None)
                curtain.setWindowTitle("ExamProctor Secondary Display Lock")
                curtain_flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                if sys.platform != "darwin":
                    curtain_flags |= Qt.WindowType.Tool
                else:
                    curtain_flags |= Qt.WindowType.Window
                curtain.setWindowFlags(curtain_flags)
                curtain.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
                curtain.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                curtain.setStyleSheet("background-color: #000000;")
                geom = scr.geometry()
                curtain.move(geom.topLeft())
                curtain.setGeometry(geom)
                try:
                    curtain.winId()
                    wh = curtain.windowHandle()
                    if wh is not None:
                        wh.setScreen(scr)
                except Exception:
                    pass
                if sys.platform == "darwin":
                    curtain.show()
                    if (self._app.platformName() or "").lower() == "cocoa":
                        try:
                            class _CurtainNSPoint(ctypes.Structure):
                                _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

                            objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
                            objc.sel_registerName.argtypes = [ctypes.c_char_p]
                            objc.sel_registerName.restype = ctypes.c_void_p
                            msg_ptr = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
                            msg_set_ul = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)(("objc_msgSend", objc))
                            msg_set_bool = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool)(("objc_msgSend", objc))
                            msg_set_pt = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, _CurtainNSPoint)(("objc_msgSend", objc))
                            ns_view = ctypes.c_void_p(int(curtain.winId()))
                            ns_win = msg_ptr(ns_view, objc.sel_registerName(b"window")) if ns_view.value else None
                            if ns_win:
                                # Keep curtains above menu bar, Dock, Control Center & Spotlight without entering Spaces fullscreen
                                msg_set_long = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long)(("objc_msgSend", objc))
                                msg_set_long(ns_win, objc.sel_registerName(b"setLevel:"), 1000)
                                msg_set_bool(ns_win, objc.sel_registerName(b"setHasShadow:"), False)
                                msg_set_bool(ns_win, objc.sel_registerName(b"setHidesOnDeactivate:"), False)
                                msg_set_ul(ns_win, objc.sel_registerName(b"setStyleMask:"), 0)
                                # CanJoinAllSpaces (1<<0) | Stationary (1<<4) | IgnoresCycle (1<<6) | FullScreenNone (1<<9)
                                msg_set_ul(ns_win, objc.sel_registerName(b"setCollectionBehavior:"), (1 << 0) | (1 << 4) | (1 << 6) | (1 << 9))
                                msg_set_ul(ns_win, objc.sel_registerName(b"setSharingType:"), 0)
                                screen_h = int(primary.geometry().height()) if primary is not None else int(geom.height())
                                top_pt = _CurtainNSPoint(float(geom.x()), float(screen_h - int(geom.y())))
                                msg_set_pt(ns_win, objc.sel_registerName(b"setFrameTopLeftPoint:"), top_pt)
                        except Exception:
                            pass
                else:
                    curtain.showFullScreen()
                curtain.raise_()
                self._curtains.append(curtain)
            return len(screens)

        def _on_screen_added(self, _screen: Any) -> None:
            count = self.sync_screens("screen_added")
            if self._active:
                _LOG.warning("Secondary display added (screen count=%d)", count)
                if self._notify_cb:
                    try:
                        self._notify_cb(count, "EXTENDED_MONITOR_ADDED")
                    except Exception:
                        pass

        def _on_screen_removed(self, _screen: Any) -> None:
            count = self.sync_screens("screen_removed")
            if self._active:
                _LOG.info("Display removed (screen count=%d)", count)
                if self._notify_cb:
                    try:
                        self._notify_cb(count, "EXTENDED_MONITOR_REMOVED")
                    except Exception:
                        pass

    class ExamRequestInterceptor(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info: Any) -> None:
            target = info.requestUrl().toString()
            if not is_url_allowed(target, origin):
                _LOG.warning("Blocked disallowed request URL: %s", target)
                info.block(True)
                return
            mac = _get_device_mac_address()
            if mac and target.lower().startswith(origin.lower()):
                info.setHttpHeader(b"X-Device-MAC", mac.encode("ascii"))

    class HardenedExamPage(QWebEnginePage):
        def __init__(self, profile: QWebEngineProfile, owner_win: "ExamMainWindow") -> None:
            super().__init__(profile, owner_win)
            self._owner = owner_win

        def createWindow(self, _win_type: Any) -> Any:
            if is_faculty_role and not self._owner.is_kiosk_locked():
                return self._owner._create_faculty_popup_page()
            # Never permit target="_blank", window.open(), popups, or DevTools windows during locked exam.
            return None

        def acceptNavigationRequest(self, url: QUrl, nav_type: Any, is_main_frame: bool) -> bool:
            url_str = url.toString()
            if (
                url_str.lower().startswith("examproctor://")
                and not self._owner.is_kiosk_locked()
            ):
                parsed_custom = urlparse(url_str)
                if parsed_custom.netloc.lower() in ("launch", "start", ""):
                    if on_enter_exam is not None:
                        _LOG.info("In-window exam transition triggered from custom URI")
                        QTimer.singleShot(0, lambda u=url_str: self._owner._native_bridge.requestEnterExam("__nav__", u))
                        return False
                    if on_internal_launch is not None:
                        _LOG.info("Portal -> Kiosk handoff intercepted: %s", url_str.split("?", 1)[0])
                        on_internal_launch(url_str)
                        self._owner._allow_exit = True
                        QTimer.singleShot(0, self._owner.close)
                        return False
                _LOG.info("Ignored unsupported custom URI navigation: %s", url_str.split("?", 1)[0])
                return False
            if not is_url_allowed(url_str, origin):
                _LOG.warning("Blocked navigation outside exam origin: %s", url_str)
                return False
            if is_main_frame and url_str.strip().lower().startswith("chrome-extension://"):
                _LOG.warning("Blocked top-level chrome-extension navigation: %s", url_str[:80])
                return False
            if is_main_frame and url_str.strip().lower() == "about:srcdoc":
                _LOG.warning("Blocked top-level about:srcdoc navigation in exam frame")
                return False
            if is_main_frame and self._owner.is_kiosk_locked():
                nav_back_fwd = getattr(QWebEnginePage.NavigationType, "NavigationTypeBackForward", None)
                if nav_back_fwd is not None and nav_type == nav_back_fwd:
                    _LOG.warning("Blocked history back/forward navigation during locked exam: %s", url_str[:80])
                    return False
            parsed_nav = urlparse(url_str.strip())
            if is_main_frame and parsed_nav.scheme.lower() in ("data", "blob"):
                if (
                    parsed_nav.scheme.lower() == "data"
                    and not self._owner.is_kiosk_locked()
                    and getattr(self._owner, "_expecting_offline_html_load", False)
                ):
                    return super().acceptNavigationRequest(url, nav_type, is_main_frame)
                _LOG.warning("Blocked top-level %s navigation: %s", parsed_nav.scheme, url_str[:80])
                return False
            return super().acceptNavigationRequest(url, nav_type, is_main_frame)

        def _on_feature_permission(self, sec_origin: QUrl, feature: Any) -> None:
            allowed_feats: set = set()
            if not is_faculty_role:
                allowed_feats.update({
                    QWebEnginePage.Feature.MediaAudioCapture,
                    QWebEnginePage.Feature.MediaVideoCapture,
                    QWebEnginePage.Feature.MediaAudioVideoCapture,
                })
            elif hasattr(QWebEnginePage.Feature, "ClipboardReadWrite"):
                allowed_feats.add(QWebEnginePage.Feature.ClipboardReadWrite)
            if feature in allowed_feats and is_url_allowed(sec_origin.toString(), origin):
                self.setFeaturePermission(
                    sec_origin, feature, QWebEnginePage.PermissionPolicy.PermissionGrantedByUser
                )
            else:
                self.setFeaturePermission(
                    sec_origin, feature, QWebEnginePage.PermissionPolicy.PermissionDeniedByUser
                )

        def javaScriptConsoleMessage(self, level: Any, message: str, line_id: int, source_id: str) -> None:
            _LOG.info("[WebConsole:%s] %s (%s:%s)", level, message, source_id, line_id)

    class NativeProctorBridge(QObject):
        """QWebChannel bridge exposed as `window.ExamProctorShell` for seamless in-app chrome & exam sync."""

        enterExamCompleted = Signal(str, str)
        exitExamCompleted = Signal(str, str)
        permissionsChecked = Signal(str, str)
        permissionRequestCompleted = Signal(str, str)
        _internalEnterReady = Signal(str, object)
        _internalExitReady = Signal(str, object)

        def __init__(self, owner_win: "ExamMainWindow", hook_bridge: AgentHookBridge) -> None:
            super().__init__(owner_win)
            self._owner = owner_win
            self._hook_bridge = hook_bridge
            self._transition_busy = False
            self._internalEnterReady.connect(self._apply_enter_result)
            self._internalExitReady.connect(self._apply_exit_result)

        @staticmethod
        def _qt_perm_status_str(qt_status: Any) -> str:
            from PySide6.QtCore import Qt as _Qt
            if qt_status == _Qt.PermissionStatus.Granted:
                return "granted"
            if qt_status == _Qt.PermissionStatus.Denied:
                return "denied"
            return "undetermined"

        def _collect_permissions_snapshot(self) -> Dict[str, Any]:
            plat = "macos" if sys.platform == "darwin" else ("windows" if os.name == "nt" else "linux")
            snap: Dict[str, Any] = {
                "ok": True,
                "platform": plat,
                "camera": "granted",
                "microphone": "granted",
                "bluetooth": "granted",
                "accessibility": "granted",
                "input_monitoring": "granted",
                "screen_recording": "granted",
            }
            from PySide6 import QtCore as _QtCore
            cam_cls = getattr(_QtCore, "QCameraPermission", None)
            mic_cls = getattr(_QtCore, "QMicrophonePermission", None)

            if sys.platform == "darwin":
                try:
                    import proctor_agent_posix as _pap  # type: ignore
                except Exception:
                    _pap = None
                if _pap is not None:
                    snap["accessibility"] = "granted" if _pap.MacEventTap.trusted() else "denied"
                    snap["input_monitoring"] = "granted" if _pap.MacEventTap.input_monitoring_trusted() else "denied"
                    snap["screen_recording"] = "granted" if _pap.MacEventTap.screen_recording_trusted() else "denied"
                    snap["bluetooth"] = _pap.MacEventTap.bluetooth_authorization_status()
                if _pap is not None and hasattr(_pap.MacEventTap, "media_authorization_status"):
                    snap["camera"] = _pap.MacEventTap.media_authorization_status("camera")
                    snap["microphone"] = _pap.MacEventTap.media_authorization_status("microphone")
                if cam_cls is not None and hasattr(app, "checkPermission") and snap.get("camera") in (None, "", "undetermined"):
                    try:
                        qt_cam = self._qt_perm_status_str(app.checkPermission(cam_cls()))
                        if qt_cam == "granted" or not snap.get("camera"):
                            snap["camera"] = qt_cam
                    except Exception:
                        pass
                if mic_cls is not None and hasattr(app, "checkPermission") and snap.get("microphone") in (None, "", "undetermined"):
                    try:
                        qt_mic = self._qt_perm_status_str(app.checkPermission(mic_cls()))
                        if qt_mic == "granted" or not snap.get("microphone"):
                            snap["microphone"] = qt_mic
                    except Exception:
                        pass
                snap.setdefault("camera", "undetermined")
                snap.setdefault("microphone", "undetermined")
            elif os.name == "nt":
                try:
                    import proctor_agent as _pa  # type: ignore
                except Exception:
                    _pa = None
                if _pa is not None and hasattr(_pa.Watchdog, "get_windows_media_consent"):
                    c_st = _pa.Watchdog.get_windows_media_consent("webcam")
                    m_st = _pa.Watchdog.get_windows_media_consent("microphone")
                    snap["camera"] = "denied" if c_st == "denied" else "granted"
                    snap["microphone"] = "denied" if m_st == "denied" else "granted"
                    if hasattr(_pa.Watchdog, "get_windows_bluetooth_status"):
                        bt_st = _pa.Watchdog.get_windows_bluetooth_status()
                        if bt_st == "undetermined" and hasattr(_pa.Watchdog, "request_windows_bluetooth_consent"):
                            bt_st = _pa.Watchdog.request_windows_bluetooth_consent()
                        snap["bluetooth"] = bt_st
                else:
                    if cam_cls is not None and hasattr(app, "checkPermission"):
                        snap["camera"] = self._qt_perm_status_str(app.checkPermission(cam_cls()))
                    if mic_cls is not None and hasattr(app, "checkPermission"):
                        snap["microphone"] = self._qt_perm_status_str(app.checkPermission(mic_cls()))

            missing = [
                k for k in ("accessibility", "input_monitoring", "camera", "microphone", "bluetooth")
                if snap.get(k) not in ("granted", "not_applicable")
            ]
            snap["missing"] = missing
            snap["ready"] = len(missing) == 0
            return snap

        @Slot(str)
        def checkPermissions(self, req_id: str) -> None:
            try:
                snap = self._collect_permissions_snapshot()
            except Exception as exc:
                snap = {"ok": False, "error": str(exc), "ready": True, "missing": []}
            self.permissionsChecked.emit(req_id, _json.dumps(snap))

        @Slot(str, str)
        def requestPermission(self, req_id: str, kind: str) -> None:
            if self._owner.is_kiosk_locked():
                self.permissionRequestCompleted.emit(
                    req_id,
                    _json.dumps({"ok": False, "error": "Cannot open OS permission dialogs during locked exam."}),
                )
                return
            norm = (kind or "all").strip().lower()
            from PySide6 import QtCore as _QtCore
            from PySide6.QtCore import Qt as _Qt

            def _open_mac_settings(anchor: str) -> None:
                if sys.platform == "darwin" and not os.environ.get("PYTEST_CURRENT_TEST"):
                    import subprocess as _sp
                    _sp.Popen(
                        ["open", f"x-apple.systempreferences:com.apple.preference.security?{anchor}"],
                        stdout=_sp.DEVNULL,
                        stderr=_sp.DEVNULL,
                    )

            def _finish_emit() -> None:
                snap = self._collect_permissions_snapshot()
                self.permissionRequestCompleted.emit(req_id, _json.dumps(snap))

            def _req_qt_media(step_list: List[str]) -> None:
                if not step_list:
                    _finish_emit()
                    return
                cur = step_list[0]
                rest = step_list[1:]
                cls_name = "QCameraPermission" if cur == "camera" else "QMicrophonePermission"
                perm_cls = getattr(_QtCore, cls_name, None)
                if sys.platform == "darwin":
                    try:
                        import proctor_agent_posix as _pap  # type: ignore
                    except Exception:
                        _pap = None
                    av_st = "unknown"
                    if _pap is not None and hasattr(_pap.MacEventTap, "media_authorization_status"):
                        av_st = _pap.MacEventTap.media_authorization_status(cur)
                        if av_st == "granted":
                            _req_qt_media(rest)
                            return
                        if av_st == "denied":
                            _open_mac_settings("Privacy_Camera" if cur == "camera" else "Privacy_Microphone")
                            _req_qt_media(rest)
                            return

                if sys.platform == "darwin" and perm_cls is not None and hasattr(app, "requestPermission"):
                    done_state = {"done": False}

                    def _advance(status_val: Any = None) -> None:
                        if done_state["done"]:
                            return
                        done_state["done"] = True
                        try:
                            if status_val == _Qt.PermissionStatus.Denied and av_st != "undetermined":
                                _open_mac_settings("Privacy_Camera" if cur == "camera" else "Privacy_Microphone")
                            elif (status_val is None or status_val in (_Qt.PermissionStatus.Undetermined, _Qt.PermissionStatus.Denied)) and _pap is not None and hasattr(_pap.MacEventTap, "request_media_access"):
                                av_res = _pap.MacEventTap.request_media_access(cur)
                                if av_res == "denied":
                                    _open_mac_settings("Privacy_Camera" if cur == "camera" else "Privacy_Microphone")
                        except Exception:
                            pass
                        _req_qt_media(rest)

                    def _on_perm(perm_res: Any) -> None:
                        st_val = None
                        try:
                            st_val = perm_res.status() if hasattr(perm_res, "status") else perm_res
                        except Exception:
                            st_val = None
                        _advance(st_val)

                    try:
                        cur_st = app.checkPermission(perm_cls())
                        if cur_st == _Qt.PermissionStatus.Granted:
                            _req_qt_media(rest)
                            return
                        if cur_st == _Qt.PermissionStatus.Denied:
                            if av_st != "undetermined":
                                _open_mac_settings("Privacy_Camera" if cur == "camera" else "Privacy_Microphone")
                                _req_qt_media(rest)
                                return
                            # Qt permissions plugin absent or unlinked while AVFoundation is undetermined:
                            # fall through to direct AVFoundation capture request below.
                            raise RuntimeError("Qt permission plugin reported Denied while AVFoundation undetermined")
                        QTimer.singleShot(10000, lambda: _advance(None))
                        try:
                            app.requestPermission(perm_cls(), self, _on_perm)
                        except TypeError:
                            app.requestPermission(perm_cls(), _on_perm)
                        return
                    except Exception:
                        pass
                if sys.platform == "darwin":
                    try:
                        import proctor_agent_posix as _pap_fb  # type: ignore
                        if hasattr(_pap_fb.MacEventTap, "request_media_access"):
                            if _pap_fb.MacEventTap.request_media_access(cur) == "denied":
                                _open_mac_settings("Privacy_Camera" if cur == "camera" else "Privacy_Microphone")
                    except Exception:
                        pass
                    _req_qt_media(rest)
                    return
                elif os.name == "nt":
                    try:
                        import proctor_agent as _pa  # type: ignore
                        c_val = _pa.Watchdog.get_windows_media_consent("webcam" if cur == "camera" else "microphone")
                        if c_val == "denied":
                            _pa.Watchdog.open_windows_privacy_settings("webcam" if cur == "camera" else "microphone")
                    except Exception:
                        pass
                _req_qt_media(rest)

            if sys.platform == "darwin":
                try:
                    import proctor_agent_posix as _pap  # type: ignore
                except Exception:
                    _pap = None
                if _pap is not None:
                    if norm in ("accessibility", "all") and not _pap.MacEventTap.trusted():
                        if not _pap.MacEventTap.request_accessibility_prompt() and norm == "accessibility":
                            _open_mac_settings("Privacy_Accessibility")
                    if norm in ("input_monitoring", "all") and not _pap.MacEventTap.input_monitoring_trusted():
                        if not _pap.MacEventTap.request_input_monitoring_access() and norm in ("input_monitoring", "all"):
                            _open_mac_settings("Privacy_ListenEvent")
                    if norm == "screen_recording" and not _pap.MacEventTap.screen_recording_trusted():
                        if not _pap.MacEventTap.request_screen_recording_access():
                            _open_mac_settings("Privacy_ScreenCapture")
                    if norm in ("bluetooth", "all") and _pap.MacEventTap.bluetooth_authorization_status() != "granted":
                        bt_after = _pap.MacEventTap.request_bluetooth_access()
                        if bt_after != "granted":
                            _open_mac_settings("Privacy_Bluetooth")
            elif os.name == "nt":
                try:
                    import proctor_agent as _pa  # type: ignore
                except Exception:
                    _pa = None
                if _pa is not None and norm in ("bluetooth", "all"):
                    bt_win = _pa.Watchdog.request_windows_bluetooth_consent()
                    if bt_win == "denied" or (bt_win not in ("granted", "not_applicable") and norm == "bluetooth"):
                        _pa.Watchdog.open_windows_privacy_settings("bluetooth")

            media_steps: List[str] = []
            if norm in ("camera", "all"):
                media_steps.append("camera")
            if norm in ("microphone", "all"):
                media_steps.append("microphone")
            if media_steps:
                _req_qt_media(media_steps)
                return
            _finish_emit()

        @Slot(result=str)
        def getDeviceMac(self) -> str:
            return _get_device_mac_address()

        @Slot(float)
        def setZoomFactor(self, factor: float) -> None:
            try:
                val = max(0.65, min(1.75, float(factor)))
                if hasattr(self._owner, "_view") and self._owner._view is not None:
                    self._owner._view.setZoomFactor(val)
            except Exception:
                pass

        @Slot(str)
        def syncTitleBar(self, payload_json: str) -> None:
            try:
                cfg = _json.loads(payload_json or "{}")
            except Exception:
                return
            if isinstance(cfg, dict):
                self._owner.apply_chrome_theme(cfg)

        @Slot(str, str)
        def requestEnterExam(self, req_id: str, ticket_or_uri: str) -> None:
            if self._transition_busy or self._owner.is_kiosk_locked():
                self.enterExamCompleted.emit(
                    req_id,
                    _json.dumps({"ok": False, "error": "Examination transition or session is already active."}),
                )
                return
            if on_enter_exam is None:
                self.enterExamCompleted.emit(
                    req_id,
                    _json.dumps({"ok": False, "error": "In-app exam controller unavailable"}),
                )
                return
            self._owner._save_unlocked_geometry()
            self._transition_busy = True
            self._owner.set_window_controls_locked(True)

            def _worker() -> None:
                try:
                    res = on_enter_exam(ticket_or_uri, self._hook_bridge)
                    self._internalEnterReady.emit(req_id, {"ok": True, "result": res})
                except Exception as exc:
                    _LOG.error("In-app exam lock failed: %s", exc, exc_info=True)
                    self._internalEnterReady.emit(req_id, {"ok": False, "error": str(exc)})

            threading.Thread(target=_worker, name="exam-enter-worker", daemon=True).start()

        def _apply_enter_result(self, req_id: str, payload: Any) -> None:
            nonlocal origin, raw_origin, bridge, lan_target, start_url
            self._transition_busy = False
            if not isinstance(payload, dict) or not payload.get("ok"):
                err_msg = (payload or {}).get("error", "Unable to start examination.") if isinstance(payload, dict) else "Unable to start examination."
                self._owner.set_window_controls_locked(bool(self._owner._kiosk_locked))
                self.enterExamCompleted.emit(req_id, _json.dumps({"ok": False, "error": err_msg}))
                return
            res = payload.get("result") or {}
            resolved_srv = extract_origin(str(res.get("server_url") or ""))
            if resolved_srv and req_id in ("__fileopen__", "__nav__", "__ipc__") and resolved_srv != extract_origin(raw_origin):
                new_lan = _should_bridge_lan_http(resolved_srv) if not os.environ.get("PYTEST_CURRENT_TEST") else None
                if new_lan is not None:
                    if bridge is not None:
                        try:
                            bridge.stop()
                        except Exception:
                            pass
                    lan_target = new_lan
                    bridge = _LocalhostTcpBridge(new_lan[0], new_lan[1], namespace=log_app_name)
                    origin = f"http://127.0.0.1:{bridge.port}"
                else:
                    origin = resolved_srv
                raw_origin = resolved_srv
                start_url = f"{origin}/"
            query_path = str(res.get("query") or "/?kiosk=1")
            self._owner._kiosk_locked = True
            self._owner._enter_ephemeral_exam_profile()
            self._owner.set_kiosk_locked(True)
            self._owner._view.load(QUrl(f"{origin}{query_path}"))
            self.enterExamCompleted.emit(req_id, _json.dumps({"ok": True, **res}))

        def perform_exit(self, req_id: str, reason: str, *, bypass_policy: bool = False) -> None:
            if on_exit_exam is None:
                # Standalone locked kiosk (--launch-uri): close window safely so caller cleanup runs
                self._owner._allow_exit = True
                self._owner._curtains.set_active(False)
                self.exitExamCompleted.emit(req_id, _json.dumps({"ok": True, "closing": True}))
                QTimer.singleShot(0, self._owner.close)
                return
            if self._transition_busy:
                self.exitExamCompleted.emit(
                    req_id,
                    _json.dumps({"ok": True, "already_exiting": True, "reason": reason or "submitted"}),
                )
                return
            if not bypass_policy and on_can_exit_exam is not None:
                try:
                    if not on_can_exit_exam(reason or "submitted"):
                        self.exitExamCompleted.emit(
                            req_id,
                            _json.dumps({"ok": False, "error": "Cannot exit examination until verified completion."}),
                        )
                        return
                except Exception as exc:
                    _LOG.warning("Exit authorization check failed: %s", exc)
                    self.exitExamCompleted.emit(
                        req_id,
                        _json.dumps({"ok": False, "error": "Unable to authorize exam exit."}),
                    )
                    return

            self._owner._save_unlocked_geometry()
            self._transition_busy = True
            self._owner.set_window_controls_locked(True)

            def _worker() -> None:
                try:
                    on_exit_exam(reason or "submitted")
                    self._internalExitReady.emit(req_id, {"ok": True, "reason": reason})
                except Exception as exc:
                    _LOG.error("In-app exam unlock warning: %s", exc)
                    self._internalExitReady.emit(req_id, {"ok": True, "warning": str(exc)})

            threading.Thread(target=_worker, name="exam-exit-worker", daemon=True).start()

        @Slot(str, str)
        def requestExitExam(self, req_id: str, reason: str) -> None:
            self.perform_exit(req_id, reason, bypass_policy=False)

        def _apply_exit_result(self, req_id: str, payload: Any) -> None:
            self._transition_busy = False
            self._owner._controls_locked = False
            self._owner.set_kiosk_locked(False)
            self._owner.set_window_controls_locked(False)
            self._owner._restore_portal_profile()
            reason = str(payload.get("reason") or "") if isinstance(payload, dict) else ""
            if reason == "server_offline_timeout":
                offline_html = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>ExamProctor — Workstation Restored</title>
<style>
body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#0f172a;color:#f8fafc;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;padding:24px;box-sizing:border-box}}
.card{{max-width:560px;width:100%;background:#1e293b;border:1px solid #334155;border-radius:16px;padding:28px 30px;box-shadow:0 20px 50px rgba(0,0,0,.45)}}
.badge{{display:inline-block;padding:4px 10px;border-radius:999px;background:rgba(245,158,11,.18);border:1px solid rgba(245,158,11,.45);color:#fbbf24;font-size:12px;font-weight:700;margin-bottom:12px}}
h1{{margin:0 0 10px;font-size:21px;line-height:1.3}}
p{{margin:0 0 14px;color:#cbd5e1;font-size:14px;line-height:1.55}}
.actions{{display:flex;gap:10px;margin-top:20px;flex-wrap:wrap}}
a.btn,button.btn{{cursor:pointer;padding:10px 16px;border-radius:10px;font-size:14px;font-weight:600;text-decoration:none;border:1px solid #475569;background:#334155;color:#f8fafc}}
a.btn.primary{{background:#2563eb;border-color:#3b82f6;color:#fff}}
</style></head><body><div class="card">
<div class="badge">OFFLINE FAILSAFE ACTIVATED</div>
<h1>Exam Server Unreachable (&gt; 5 Minutes)</h1>
<p>The exam server remained unreachable for over 5 minutes, so ExamProctor has automatically unlocked your screen and restored your workstation controls (Dock, taskbar, trackpad gestures, Bluetooth, and audio).</p>
<p>All code and answers saved before the outage remain safely stored on the server. Please notify your invigilator or click Reconnect once the network is restored.</p>
<div class="actions">
<a class="btn primary" href="{origin}/">Reconnect to Portal</a>
<button class="btn" onclick="window.close()">Close Window</button>
</div></div></body></html>"""
                self._owner._expecting_offline_html_load = True
                self._owner._view.setHtml(offline_html, QUrl(f"{origin}/"))
            else:
                self._owner._view.load(QUrl(f"{origin}/"))
            self.exitExamCompleted.emit(req_id, _json.dumps(payload if isinstance(payload, dict) else {"ok": True}))

    def _draw_chrome_icon(kind: str, color_hex: str, size: int = 12) -> QIcon:
        """Render crisp 2x HiDPI vector caption & toolbar icons via QPainter (no jagged Unicode glyphs)."""
        dpr = 2
        px = QPixmap(size * dpr, size * dpr)
        px.fill(Qt.GlobalColor.transparent)
        px.setDevicePixelRatio(float(dpr))
        painter = QPainter(px)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(color_hex))
        pen.setWidthF(1.35)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)

        if kind == "min":
            y = size * 0.54
            painter.drawLine(QPointF(2.0, y), QPointF(size - 2.0, y))
        elif kind == "max":
            painter.drawRoundedRect(QRect(2, 2, size - 4, size - 4), 1.5, 1.5)
        elif kind == "restore":
            painter.drawLine(QPointF(4.0, 2.0), QPointF(size - 2.0, 2.0))
            painter.drawLine(QPointF(size - 2.0, 2.0), QPointF(size - 2.0, size - 4.0))
            painter.drawRoundedRect(QRect(2, 4, size - 6, size - 6), 1.2, 1.2)
        elif kind == "close":
            painter.drawLine(QPointF(2.5, 2.5), QPointF(size - 2.5, size - 2.5))
            painter.drawLine(QPointF(size - 2.5, 2.5), QPointF(2.5, size - 2.5))
        elif kind == "reload":
            painter.drawArc(2, 2, size - 4, size - 4, 40 * 16, 290 * 16)
            painter.drawLine(QPointF(size - 2.3, 2.2), QPointF(size - 2.2, 5.2))
            painter.drawLine(QPointF(size - 2.2, 5.2), QPointF(size - 5.2, 4.7))

        painter.end()
        return QIcon(px)

    class ExamTitleBar(QFrame):
        """Modern sleek frameless window header bar dynamically synchronized with frontend theme & state."""

        def __init__(self, owner_win: "ExamMainWindow", title_text: str, role_badge: str, ico_path: str) -> None:
            super().__init__(owner_win)
            self._owner = owner_win
            self._drag_offset = None
            self._maximized = False
            self._is_online = True
            self._controls_locked = False
            self._theme_cfg: dict = {
                "theme": "light" if is_faculty_role else "dark",
                "bg": "#ffffff" if is_faculty_role else "#0b1120",
                "border": "#e2e8f0" if is_faculty_role else "#1e293b",
                "text": "#0f172a" if is_faculty_role else "#f8fafc",
                "muted": "#64748b" if is_faculty_role else "#94a3b8",
                "badgeBg": "rgba(37, 99, 235, 0.08)" if is_faculty_role else "rgba(56, 189, 248, 0.12)",
                "badgeText": "#1d4ed8" if is_faculty_role else "#38bdf8",
                "badgeBorder": "rgba(37, 99, 235, 0.22)" if is_faculty_role else "rgba(56, 189, 248, 0.28)",
                "hoverBg": "rgba(15, 23, 42, 0.07)" if is_faculty_role else "rgba(248, 250, 252, 0.10)",
            }
            self.setFixedHeight(38)
            self.setObjectName("ExamTitleBar")

            lay = QHBoxLayout(self)
            lay.setContentsMargins(12, 0, 0, 0)
            lay.setSpacing(8)

            self._icon_lbl = QLabel(self)
            self._icon_lbl.setFixedSize(20, 20)
            self._icon_lbl.setStyleSheet("background: #ffffff; border-radius: 5px; padding: 1px;")
            pix_src = ""
            if ico_path and os.path.isfile(ico_path):
                png_cand = Path(ico_path).with_suffix(".png")
                pix_src = str(png_cand) if png_cand.is_file() else ico_path
            if pix_src:
                pm = QPixmap(pix_src)
                if not pm.isNull():
                    self._icon_lbl.setPixmap(pm.scaled(18, 18, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            lay.addWidget(self._icon_lbl)

            self._title_lbl = QLabel(title_text, self)
            lay.addWidget(self._title_lbl)

            self._badge_lbl = QLabel(role_badge, self)
            lay.addWidget(self._badge_lbl)

            status_wrap = QWidget(self)
            status_wrap.setStyleSheet("background: transparent;")
            status_lay = QHBoxLayout(status_wrap)
            status_lay.setContentsMargins(4, 0, 4, 0)
            status_lay.setSpacing(5)
            self._dot_indicator = QFrame(status_wrap)
            self._dot_indicator.setFixedSize(7, 7)
            self._status_lbl = QLabel("Connected", status_wrap)
            status_lay.addWidget(self._dot_indicator)
            status_lay.addWidget(self._status_lbl)
            lay.addWidget(status_wrap)

            lay.addStretch(1)

            self._btn_reload = QPushButton(self)
            self._btn_reload.setToolTip("Refresh view")
            self._btn_reload.setFixedSize(36, 38)
            self._btn_reload.clicked.connect(owner_win.reload_view)
            lay.addWidget(self._btn_reload)

            self._btn_min = QPushButton(self)
            self._btn_min.setToolTip("Minimize")
            self._btn_min.setFixedSize(44, 38)
            self._btn_min.clicked.connect(owner_win.request_minimize)
            lay.addWidget(self._btn_min)

            self._btn_max = QPushButton(self)
            self._btn_max.setToolTip("Maximize / Restore")
            self._btn_max.setFixedSize(44, 38)
            self._btn_max.clicked.connect(owner_win.toggle_maximize)
            lay.addWidget(self._btn_max)

            self._btn_close = QPushButton(self)
            self._btn_close.setToolTip("Close application")
            self._btn_close.setFixedSize(46, 38)
            self._btn_close.clicked.connect(owner_win.close)
            lay.addWidget(self._btn_close)

            self.apply_theme(self._theme_cfg)
            self.set_online_state(True)

        def set_online_state(self, online: bool, label: str = "") -> None:
            self._is_online = bool(online)
            dot_col = "#10b981" if self._is_online else "#f59e0b"
            txt_col = "#059669" if (self._is_online and self._theme_cfg.get("theme") == "light") else (
                "#34d399" if self._is_online else "#f59e0b"
            )
            self._dot_indicator.setStyleSheet(f"background-color: {dot_col}; border-radius: 3px;")
            self._status_lbl.setText(label or ("Connected" if self._is_online else "Reconnecting"))
            self._status_lbl.setStyleSheet(f"color: {txt_col}; background: transparent; font-size: 11px; font-weight: 600;")

        def set_maximized(self, maximized: bool) -> None:
            self._maximized = bool(maximized)
            icon_col = str(self._theme_cfg.get("iconColor") or self._theme_cfg.get("muted") or "#94a3b8")
            self._btn_max.setIcon(_draw_chrome_icon("restore" if self._maximized else "max", icon_col, 11))

        def set_controls_locked(self, locked: bool) -> None:
            self._controls_locked = bool(locked)
            self.apply_theme({})

        def apply_theme(self, cfg: dict) -> None:
            for k, v in cfg.items():
                if v is not None:
                    self._theme_cfg[k] = v
            bg = str(self._theme_cfg.get("bg") or "#0b1120")
            bg_css = str(self._theme_cfg.get("bgCss") or "").strip()
            border = str(self._theme_cfg.get("border") or "#1e293b")
            text = str(self._theme_cfg.get("text") or "#f8fafc")
            muted = str(self._theme_cfg.get("muted") or "#94a3b8")
            icon_col = str(self._theme_cfg.get("iconColor") or muted)
            badge_bg = str(self._theme_cfg.get("badgeBg") or "rgba(56, 189, 248, 0.12)")
            badge_text = str(self._theme_cfg.get("badgeText") or "#38bdf8")
            badge_border = str(self._theme_cfg.get("badgeBorder") or "rgba(56, 189, 248, 0.28)")
            hover_bg = str(self._theme_cfg.get("hoverBg") or "rgba(248, 250, 252, 0.10)")

            if cfg.get("title"):
                self._title_lbl.setText(str(cfg["title"]))
            if cfg.get("subtitle"):
                self._badge_lbl.setText(str(cfg["subtitle"]))
            if "online" in cfg:
                self.set_online_state(bool(cfg["online"]), str(cfg.get("statusText") or ""))
            else:
                self.set_online_state(self._is_online, self._status_lbl.text())

            if bg_css:
                self.setStyleSheet(f"#ExamTitleBar {{ background: {bg_css}; border-bottom: none; }}")
            else:
                self.setStyleSheet(f"#ExamTitleBar {{ background-color: {bg}; border-bottom: 1px solid {border}; }}")
            self._title_lbl.setStyleSheet(
                f"color: {text}; font-weight: 700; font-size: 12.5px; letter-spacing: 0.1px; background: transparent;"
            )
            self._badge_lbl.setStyleSheet(
                f"color: {badge_text}; background-color: {badge_bg}; border: 1px solid {badge_border}; "
                f"border-radius: 9px; padding: 1px 8px; font-size: 10.5px; font-weight: 600;"
            )
            btn_css = (
                f"QPushButton {{ background: transparent; border: none; border-radius: 0px; padding: 0px; }} "
                f"QPushButton:hover {{ background-color: {hover_bg}; }}"
            )
            disabled_btn_css = (
                "QPushButton { background: transparent; border: none; border-radius: 0px; padding: 0px; }"
            )
            close_css = (
                "QPushButton { background: transparent; border: none; border-radius: 0px; padding: 0px; } "
                "QPushButton:hover { background-color: #c42b1c; }"
            )
            locked = bool(getattr(self, "_controls_locked", False))
            ctrl_icon_col = "#475569" if (locked and self._theme_cfg.get("theme") == "dark") else ("#cbd5e1" if locked else icon_col)
            for b in (self._btn_reload, self._btn_min, self._btn_max):
                b.setEnabled(not locked)
                b.setStyleSheet(disabled_btn_css if locked else btn_css)
            self._btn_close.setEnabled(not locked)
            self._btn_close.setStyleSheet(disabled_btn_css if locked else close_css)
            self._btn_min.setToolTip("Disabled during exam start" if locked else "Minimize")
            self._btn_close.setToolTip("Disabled during exam start" if locked else "Close application")

            self._btn_reload.setIcon(_draw_chrome_icon("reload", ctrl_icon_col, 12))
            self._btn_min.setIcon(_draw_chrome_icon("min", ctrl_icon_col, 11))
            self._btn_max.setIcon(_draw_chrome_icon("restore" if self._maximized else "max", ctrl_icon_col, 11))
            self._btn_close.setIcon(_draw_chrome_icon("close", ctrl_icon_col, 11))

        def mousePressEvent(self, event: Any) -> None:
            if event.button() == Qt.MouseButton.LeftButton:
                wh = self._owner.windowHandle()
                if wh is not None and hasattr(wh, "startSystemMove"):
                    try:
                        if wh.startSystemMove():
                            event.accept()
                            return
                    except Exception:
                        pass
                self._drag_offset = event.globalPosition().toPoint() - self._owner.frameGeometry().topLeft()
                event.accept()

        def mouseMoveEvent(self, event: Any) -> None:
            if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
                if self._owner.isMaximized():
                    old_w = max(1, self._owner.width())
                    ratio = min(0.95, max(0.05, self._drag_offset.x() / old_w))
                    self._owner.showNormal()
                    from PySide6.QtCore import QPoint

                    self._drag_offset = QPoint(int(self._owner.width() * ratio), min(self._drag_offset.y(), self.height()))
                self._owner.move(event.globalPosition().toPoint() - self._drag_offset)
                event.accept()

        def mouseReleaseEvent(self, event: Any) -> None:
            self._drag_offset = None
            super().mouseReleaseEvent(event)

        def mouseDoubleClickEvent(self, event: Any) -> None:
            if event.button() == Qt.MouseButton.LeftButton:
                self._owner.toggle_maximize()
                event.accept()

    class _HardenedWebView(QWebEngineView):
        """QWebEngineView subclass that eats bare OS/system keys during lockdown without global event filters."""

        _BLOCKED_BARE_KEYS = frozenset(
            {
                Qt.Key.Key_Print,
                Qt.Key.Key_Menu,
                Qt.Key.Key_Super_L,
                Qt.Key.Key_Super_R,
                Qt.Key.Key_Meta,
            }
        )

        def __init__(self, owner_win: "ExamMainWindow", parent: Optional[QWidget] = None) -> None:
            super().__init__(parent)
            self._owner = owner_win

        def keyPressEvent(self, event: Any) -> None:
            try:
                if self._owner.is_kiosk_locked() and event.key() in self._BLOCKED_BARE_KEYS:
                    event.accept()
                    return
            except Exception:
                pass
            super().keyPressEvent(event)

    class ExamMainWindow(QMainWindow):
        _updateCheckReady = Signal(object)
        _updateProgress = Signal(int, str)
        _updateDone = Signal(object)

        def __init__(self, curtains: MultiMonitorCurtainManager, hook_bridge: AgentHookBridge) -> None:
            super().__init__()
            self._curtains = curtains
            self._bridge = hook_bridge
            self._kiosk_locked = bool(kiosk_locked)
            self._controls_locked = bool(kiosk_locked) and not is_faculty_role
            self._allow_exit = False
            self._pending_update_manifest: Optional[Dict[str, Any]] = None
            self._update_busy = False
            self._update_dismissed = False
            self._app_icon = resolved_app_icon
            self._restoring_geometry = False
            self._enable_geometry_persistence = False
            self._geom_save_timer: Any = None
            self._connected_window_handle: Any = None
            self.setWindowTitle(app_display_name)
            self._apply_resolved_icon()

            # BOTH Student and Faculty sessions strictly use ephemeral off-the-record
            # WebEngine profiles (memory-only, zero persistent cookies/tokens) so closing
            # and reopening the app ALWAYS requires fresh authentication.
            if is_faculty_role:
                try:
                    import shutil as _shutil
                    fac_storage, fac_cache = _role_webengine_storage_dirs("ExamProctorFaculty")
                    _shutil.rmtree(fac_storage, ignore_errors=True)
                    _shutil.rmtree(fac_cache, ignore_errors=True)
                except Exception:
                    pass
            self._profile = QWebEngineProfile(self)
            self._profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.NoCache)
            self._profile.setPersistentCookiesPolicy(
                QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies
            )

            base_ua = self._profile.httpUserAgent() or ""
            ua_tag = "ExamProctorFaculty/2.0" if is_faculty_role else "ExamProctor/2.0"
            if ua_tag not in base_ua:
                self._profile.setHttpUserAgent(f"{base_ua} {ua_tag}".strip())
            self._interceptor = ExamRequestInterceptor(self)
            self._profile.setUrlRequestInterceptor(self._interceptor)
            self._profile.downloadRequested.connect(self._on_download_requested)

            self._page = HardenedExamPage(self._profile, self)
            self._portal_profile = self._profile
            self._portal_page = self._page
            self._exam_ephemeral_profile: Any = None
            self._exam_channel: Any = None
            default_bg = "#ffffff" if is_faculty_role else "#0b1120"
            default_border = "#e2e8f0" if is_faculty_role else "#1e293b"
            self._chrome_bg = default_bg
            self._chrome_border = default_border
            self._chrome_dark = not is_faculty_role
            self._showing_offline_page = False
            self._page.setBackgroundColor(QColor(default_bg))

            self._native_bridge = NativeProctorBridge(self, hook_bridge)
            self._channel = QWebChannel(self._page)
            self._channel.registerObject("examProctorNative", self._native_bridge)
            self._page.setWebChannel(self._channel)
            self._configure_page(self._page, self._profile, app_role="faculty" if is_faculty_role else "student")

            self._faculty_popups: List[Any] = []
            if is_faculty_role and hasattr(self._page, "printRequested"):
                try:
                    self._page.printRequested.connect(lambda p=self._page: self._on_print_requested(p))
                except Exception:
                    pass

            self._container = QWidget(self)
            self._container.setObjectName("ExamWindowContainer")
            self._container.setStyleSheet(f"#ExamWindowContainer {{ background-color: {default_bg}; border: none; }}")
            self._vbox = QVBoxLayout(self._container)
            vbox = self._vbox
            vbox.setContentsMargins(0, 0, 0, 0)
            vbox.setSpacing(0)

            self._titlebar = ExamTitleBar(
                self,
                title_text=app_display_name,
                role_badge="Faculty Portal" if is_faculty_role else "Student Portal",
                ico_path=icon_path,
            )
            self._titlebar.setVisible(False)
            vbox.addWidget(self._titlebar)

            self._update_banner = QFrame(self._container)
            self._update_banner.setObjectName("ExamUpdateBanner")
            self._update_banner.setFixedHeight(38)
            self._update_banner.setStyleSheet(
                "#ExamUpdateBanner { background-color: #1e3a8a; border-bottom: 1px solid #3b82f6; }"
            )
            ub_lay = QHBoxLayout(self._update_banner)
            ub_lay.setContentsMargins(14, 0, 12, 0)
            ub_lay.setSpacing(10)
            self._update_lbl = QLabel("A newer ExamProctor update is available on the server.", self._update_banner)
            self._update_lbl.setStyleSheet("color: #eff6ff; font-size: 12.5px; font-weight: 600; background: transparent;")
            ub_lay.addWidget(self._update_lbl, 1)
            self._update_btn = QPushButton("Restart to Update", self._update_banner)
            self._update_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._update_btn.setStyleSheet(
                "QPushButton { background-color: #ffffff; color: #1e3a8a; border: none; border-radius: 6px; padding: 4px 12px; font-size: 12px; font-weight: 700; }"
                "QPushButton:hover { background-color: #dbeafe; }"
                "QPushButton:disabled { background-color: #93c5fd; color: #1e3a8a; }"
            )
            self._update_btn.clicked.connect(self._on_restart_to_update_clicked)
            ub_lay.addWidget(self._update_btn)
            self._update_close_btn = QPushButton("✕", self._update_banner)
            self._update_close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._update_close_btn.setFixedSize(24, 24)
            self._update_close_btn.setStyleSheet(
                "QPushButton { background: transparent; color: #bfdbfe; border: none; font-size: 13px; font-weight: 700; }"
                "QPushButton:hover { color: #ffffff; }"
            )
            self._update_close_btn.clicked.connect(self._dismiss_update_banner)
            ub_lay.addWidget(self._update_close_btn)
            self._update_banner.setVisible(False)
            vbox.addWidget(self._update_banner)

            self._view = _HardenedWebView(self, self._container)
            self._view.setPage(self._page)
            if not is_faculty_role:
                self._view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
            vbox.addWidget(self._view, 1)

            self._mac_edit_menu: Any = None
            self._size_grip = None
            self._pending_mac_space_kiosk = False

            self.setCentralWidget(self._container)

            self._view.loadFinished.connect(self._on_portal_load_finished)
            self._view.titleChanged.connect(self._on_page_title_changed)
            self._bridge.finish_signal.connect(self._handle_exam_finished)
            self._bridge.notice_signal.connect(self._handle_native_notice)
            self._updateCheckReady.connect(self._on_update_check_ready)
            self._updateProgress.connect(self._on_update_progress)
            self._updateDone.connect(self._on_update_done)
            self._configure_shortcut_guards()
            self._sync_shortcut_guards()
            self._sync_mac_menubar()
            self._apply_window_mode()
            self._view.load(QUrl(start_url))
            if on_check_update is not None and not self._kiosk_locked and not os.environ.get("PYTEST_CURRENT_TEST"):
                QTimer.singleShot(2500, self._trigger_background_update_check)

        def _sync_update_banner_visibility(self) -> None:
            show = bool(
                getattr(self, "_update_banner", None) is not None
                and not self._kiosk_locked
                and not self._update_dismissed
                and isinstance(self._pending_update_manifest, dict)
                and self._pending_update_manifest.get("update_available")
            )
            if getattr(self, "_update_banner", None) is not None:
                self._update_banner.setVisible(show)

        def _dismiss_update_banner(self) -> None:
            self._update_dismissed = True
            self._sync_update_banner_visibility()

        def _trigger_background_update_check(self) -> None:
            if on_check_update is None or self._kiosk_locked or self._update_busy:
                return
            def _worker() -> None:
                try:
                    res = on_check_update(raw_origin)
                except Exception as exc:
                    res = {"ok": False, "error": str(exc)}
                try:
                    self._updateCheckReady.emit(res)
                except Exception:
                    pass
            threading.Thread(target=_worker, name="examproctor-update-check", daemon=True).start()

        def _on_update_check_ready(self, payload: Any) -> None:
            if not isinstance(payload, dict) or not payload.get("ok") or not payload.get("update_available"):
                return
            self._pending_update_manifest = payload
            ver = str(payload.get("version") or "").strip()
            fname = str(payload.get("filename") or "").strip()
            detail = f" ({fname})" if fname else (f" (v{ver})" if ver else "")
            self._update_lbl.setText(f"Update available for {app_display_name}{detail} — Click Restart to Update.")
            self._update_btn.setText("Restart to Update")
            self._update_btn.setEnabled(True)
            self._update_close_btn.setEnabled(True)
            self._update_dismissed = False
            self._sync_update_banner_visibility()

        def _on_restart_to_update_clicked(self) -> None:
            if on_apply_update is None or self._kiosk_locked or self._update_busy:
                return
            manifest = self._pending_update_manifest
            if not isinstance(manifest, dict):
                return
            self._update_busy = True
            self._update_btn.setEnabled(False)
            self._update_close_btn.setEnabled(False)
            self._update_btn.setText("Downloading...")
            self._update_lbl.setText("Downloading verified update from ExamProctor server...")

            def _progress(pct: int, phase: str) -> None:
                try:
                    self._updateProgress.emit(int(pct), str(phase))
                except Exception:
                    pass

            def _worker() -> None:
                try:
                    res = on_apply_update(raw_origin, manifest, _progress)
                except Exception as exc:
                    res = {"ok": False, "error": str(exc)}
                try:
                    self._updateDone.emit(res)
                except Exception:
                    pass

            threading.Thread(target=_worker, name="examproctor-update-apply", daemon=True).start()

        def _on_update_progress(self, pct: int, phase: str) -> None:
            if phase == "installing":
                self._update_btn.setText("Installing...")
                self._update_lbl.setText("Verified SHA-256 checksum. Installing update & restarting...")
            else:
                self._update_btn.setText(f"Downloading {pct}%")
                self._update_lbl.setText(f"Downloading verified update from ExamProctor server... {pct}%")

        def _on_update_done(self, payload: Any) -> None:
            self._update_busy = False
            if isinstance(payload, dict) and payload.get("ok"):
                self._update_btn.setText("Restarting...")
                self._update_lbl.setText("Closing to finish update & relaunch automatically...")
                self._allow_exit = True
                QTimer.singleShot(180, app.quit)
            else:
                err = str((payload or {}).get("error") or "Update failed") if isinstance(payload, dict) else "Update failed"
                self._update_lbl.setText(f"Update failed: {err[:140]}")
                self._update_btn.setText("Retry Update")
                self._update_btn.setEnabled(True)
                self._update_close_btn.setEnabled(True)

        def _apply_resolved_icon(self) -> None:
            try:
                if getattr(self, "_app_icon", None) is not None and not self._app_icon.isNull():
                    self.setWindowIcon(self._app_icon)
                    app.setWindowIcon(self._app_icon)
            except Exception:
                pass

        def _handle_macos_file_open(self, event: QEvent) -> bool:
            """Dispatch macOS Finder/LaunchServices QEvent.Type.FileOpen directly from QApplication.event."""
            if sys.platform != "darwin":
                return False
            try:
                url_str = event.url().toString() if hasattr(event, "url") else ""
                file_str = event.file() if hasattr(event, "file") else ""
                if not file_str and hasattr(event, "url") and hasattr(event.url(), "isLocalFile") and event.url().isLocalFile():
                    file_str = event.url().toLocalFile()
                target = url_str if url_str.lower().startswith("examproctor://") else ""
                if not target and file_str and os.path.isfile(file_str):
                    from urllib.parse import quote as _url_quote

                    data = _json.loads(Path(file_str).read_text(encoding="utf-8"))
                    if data.get("launch_uri"):
                        target = str(data["launch_uri"])
                    elif data.get("ticket"):
                        t_q = _url_quote(str(data["ticket"]), safe="")
                        s_val = str(data.get("server_url") or "").strip()
                        target = f"examproctor://launch?ticket={t_q}" + (
                            f"&server={_url_quote(s_val, safe='')}" if s_val else ""
                        )
                if target.lower().startswith("examproctor://restore"):
                    if not self.is_kiosk_locked() and on_restore is not None:
                        threading.Thread(
                            target=lambda: on_restore(),
                            name="examproctor-macos-restore",
                            daemon=True,
                        ).start()
                    return True
                if target.lower().startswith("examproctor://") and not self.is_kiosk_locked():
                    if on_enter_exam is not None:
                        QTimer.singleShot(
                            0, lambda t=target: self._native_bridge.requestEnterExam("__fileopen__", t)
                        )
                    return True
            except Exception as exc:
                _LOG.warning("macOS FileOpen dispatch warning: %s", exc)
            return False

        def _configure_shortcut_guards(self) -> None:
            """Register native Qt QShortcuts (ApplicationShortcut) so we never attach global event filters."""
            self._transition_shortcuts: List[QShortcut] = []
            self._exam_shortcuts: List[QShortcut] = []
            registered: set[str] = set()

            def _add_guard(bucket: List[QShortcut], seq_spec: Any) -> None:
                try:
                    seq = QKeySequence(seq_spec)
                    seq_txt = seq.toString()
                    if not seq_txt or seq_txt in registered:
                        return
                    registered.add(seq_txt)
                    sc = QShortcut(seq, self)
                    sc.setContext(Qt.ShortcutContext.ApplicationShortcut)
                    sc.setEnabled(False)
                    sc.activated.connect(lambda: None)
                    bucket.append(sc)
                except Exception:
                    pass

            for seq_spec in (
                Qt.Key.Key_F5,
                QKeySequence.StandardKey.Refresh,
                "Ctrl+R",
                Qt.Modifier.ALT | Qt.Key.Key_F4,
            ):
                _add_guard(self._transition_shortcuts, seq_spec)

            exam_specs: List[Any] = [
                QKeySequence.StandardKey.Paste,
                "Ctrl+V",
                "Ctrl+Shift+V",
                "Ctrl+Alt+Shift+V",
                Qt.Modifier.SHIFT | Qt.Key.Key_Insert,
                "Ctrl+W",
                "Ctrl+Q",
                "Ctrl+T",
                "Ctrl+N",
                "Ctrl+P",
                "Ctrl+O",
                "Ctrl+L",
                "Ctrl+J",
                "Ctrl+U",
                "Ctrl+I",
                "Ctrl+Shift+I",
                "Ctrl+Shift+J",
                "Ctrl+Shift+C",
                "Ctrl+Alt+I",
                "Ctrl+Alt+J",
                "Ctrl+Alt+C",
                "Ctrl+Shift+W",
                "Ctrl+Shift+T",
                "Ctrl+Shift+N",
                "Ctrl+Shift+R",
                Qt.Modifier.ALT | Qt.Key.Key_Tab,
                Qt.Modifier.ALT | Qt.Key.Key_Escape,
                Qt.Modifier.ALT | Qt.Key.Key_Space,
                Qt.Modifier.ALT | Qt.Key.Key_Z,
                Qt.Modifier.ALT | Qt.Key.Key_R,
                Qt.Key.Key_Print,
                Qt.Key.Key_Menu,
            ]
            exam_specs.extend(getattr(Qt.Key, f"Key_F{i}") for i in range(1, 13))
            if sys.platform == "darwin":
                exam_specs.extend(["Ctrl+H", "Ctrl+M"])
            for seq_spec in exam_specs:
                _add_guard(self._exam_shortcuts, seq_spec)

        def _sync_page_actions(self, page: Optional[QWebEnginePage] = None) -> None:
            """Disable WebEngine Paste/ViewSource/Reload QActions during locked student exams."""
            if is_faculty_role:
                return
            target_page = page or getattr(self, "_page", None)
            if target_page is None:
                return
            locked = bool(self._kiosk_locked)
            blocked_actions = ("Paste", "PasteAndMatchStyle", "ViewSource", "InspectElement", "Reload", "ReloadAndBypassCache")
            if not hasattr(self, "_saved_action_shortcuts"):
                self._saved_action_shortcuts: Dict[str, QKeySequence] = {}
            for wa_name in blocked_actions:
                wa = getattr(QWebEnginePage.WebAction, wa_name, None)
                if wa is None:
                    continue
                act = target_page.action(wa)
                if act is None:
                    continue
                if wa_name not in self._saved_action_shortcuts and not act.shortcut().isEmpty():
                    self._saved_action_shortcuts[wa_name] = QKeySequence(act.shortcut())
                if locked:
                    act.setEnabled(False)
                    act.setShortcut(QKeySequence())
                else:
                    act.setEnabled(wa_name in ("Paste", "PasteAndMatchStyle", "Reload", "ReloadAndBypassCache"))
                    saved_sc = self._saved_action_shortcuts.get(wa_name)
                    if saved_sc is not None and wa_name in ("Paste", "PasteAndMatchStyle", "Reload", "ReloadAndBypassCache"):
                        act.setShortcut(saved_sc)

        def _sync_shortcut_guards(self) -> None:
            trans_on = bool(self._kiosk_locked or self._controls_locked)
            exam_on = bool(self._kiosk_locked)
            for sc in getattr(self, "_transition_shortcuts", ()):
                sc.setEnabled(trans_on)
            for sc in getattr(self, "_exam_shortcuts", ()):
                sc.setEnabled(exam_on)
            self._sync_page_actions()

        def keyPressEvent(self, event: Any) -> None:
            try:
                if self._kiosk_locked and event.key() in _HardenedWebView._BLOCKED_BARE_KEYS:
                    event.accept()
                    return
            except Exception:
                pass
            super().keyPressEvent(event)

        def _configure_page(self, page: QWebEnginePage, profile: QWebEngineProfile, app_role: str) -> None:
            page.featurePermissionRequested.connect(page._on_feature_permission)
            page.fullScreenRequested.connect(self._on_fullscreen_requested)
            if hasattr(page, "renderProcessTerminated"):
                page.renderProcessTerminated.connect(
                    lambda status, code, p=page: self._on_render_process_terminated(p, status, code)
                )
            self._install_bridge_script(app_role=app_role, target_profile=profile)
            settings = page.settings()
            settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
            settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, bool(is_faculty_role))
            settings.setAttribute(QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, True)
            settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, False)
            settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
            # Chromium's internal PDFium viewer plugin requires PluginsEnabled alongside PdfViewerEnabled.
            settings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, True)
            settings.setAttribute(QWebEngineSettings.WebAttribute.AllowRunningInsecureContent, False)
            settings.setAttribute(QWebEngineSettings.WebAttribute.ScreenCaptureEnabled, False)
            if is_faculty_role:
                if hasattr(QWebEngineSettings.WebAttribute, "PlaybackRequiresUserGesture"):
                    settings.setAttribute(QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False)
                for clip_attr in ("JavascriptCanAccessClipboard", "JavascriptCanPaste"):
                    if hasattr(QWebEngineSettings.WebAttribute, clip_attr):
                        settings.setAttribute(getattr(QWebEngineSettings.WebAttribute, clip_attr), True)
            if hasattr(QWebEngineSettings.WebAttribute, "PdfViewerEnabled"):
                settings.setAttribute(QWebEngineSettings.WebAttribute.PdfViewerEnabled, True)
            self._sync_page_actions(page)

        def _enter_ephemeral_exam_profile(self) -> None:
            if is_faculty_role or self._exam_ephemeral_profile is not None:
                return
            try:
                eph_prof = QWebEngineProfile(self)
                eph_prof.setHttpCacheType(QWebEngineProfile.HttpCacheType.NoCache)
                eph_prof.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies)
                eph_prof.setHttpUserAgent(self._portal_profile.httpUserAgent())
                eph_prof.setUrlRequestInterceptor(self._interceptor)
                eph_prof.downloadRequested.connect(self._on_download_requested)

                eph_page = HardenedExamPage(eph_prof, self)
                eph_page.setBackgroundColor(QColor("#0b1120"))
                eph_chan = QWebChannel(eph_page)
                eph_chan.registerObject("examProctorNative", self._native_bridge)
                eph_page.setWebChannel(eph_chan)
                self._configure_page(eph_page, eph_prof, app_role="student")

                self._exam_ephemeral_profile = eph_prof
                self._exam_channel = eph_chan
                self._page = eph_page
                self._view.setPage(eph_page)
            except Exception as exc:
                _LOG.warning("Failed initializing ephemeral exam profile; keeping portal profile: %s", exc)

        def _restore_portal_profile(self) -> None:
            if self._exam_ephemeral_profile is None:
                return
            old_page = self._page
            old_prof = self._exam_ephemeral_profile
            old_chan = self._exam_channel
            self._exam_ephemeral_profile = None
            self._exam_channel = None
            self._page = self._portal_page
            self._view.setPage(self._portal_page)
            self._sync_shortcut_guards()
            for obj in (old_page, old_chan, old_prof):
                if obj is not None:
                    try:
                        obj.setParent(None)
                        obj.deleteLater()
                    except Exception:
                        pass

        def _install_bridge_script(self, app_role: str, target_profile: Optional[QWebEngineProfile] = None) -> None:
            qwc_js = ""
            qf = QFile(":/qtwebchannel/qwebchannel.js")
            if qf.open(QIODevice.OpenModeFlag.ReadOnly):
                qwc_js = bytes(qf.readAll()).decode("utf-8", errors="replace")
                qf.close()
            if not qwc_js:
                return
            wrapper_js = f"""
{qwc_js}
;(function() {{
  if (window.ExamProctorShell && window.ExamProctorShell.isNative) return;
  let _nativeObj = null;
  let _pendingSeq = 0;
  const _enterWaiters = {{}};
  const _exitWaiters = {{}};
  const _permWaiters = {{}};
  const _permReqWaiters = {{}};
  const _ready = new Promise((resolve) => {{
    function initChannel() {{
      if (typeof QWebChannel === 'undefined' || !window.qt || !window.qt.webChannelTransport) {{
        setTimeout(initChannel, 15);
        return;
      }}
      new QWebChannel(window.qt.webChannelTransport, function(channel) {{
        _nativeObj = channel.objects.examProctorNative;
        if (_nativeObj) {{
          _nativeObj.enterExamCompleted.connect(function(reqId, rawJson) {{
            const w = _enterWaiters[reqId];
            if (!w) return;
            delete _enterWaiters[reqId];
            try {{
              const parsed = JSON.parse(rawJson || '{{}}');
              if (parsed.ok) w.resolve(parsed);
              else w.reject(new Error(parsed.error || 'Failed to enter exam mode'));
            }} catch (e) {{ w.reject(e); }}
          }});
          _nativeObj.exitExamCompleted.connect(function(reqId, rawJson) {{
            const w = _exitWaiters[reqId];
            if (!w) return;
            delete _exitWaiters[reqId];
            try {{ w.resolve(JSON.parse(rawJson || '{{}}')); }} catch {{ w.resolve({{ ok: true }}); }}
          }});
          if (_nativeObj.permissionsChecked) {{
            _nativeObj.permissionsChecked.connect(function(reqId, rawJson) {{
              const w = _permWaiters[reqId];
              if (!w) return;
              delete _permWaiters[reqId];
              try {{ w.resolve(JSON.parse(rawJson || '{{}}')); }} catch {{ w.resolve({{ ok: true, ready: true, missing: [] }}); }}
            }});
          }}
          if (_nativeObj.permissionRequestCompleted) {{
            _nativeObj.permissionRequestCompleted.connect(function(reqId, rawJson) {{
              const w = _permReqWaiters[reqId];
              if (!w) return;
              delete _permReqWaiters[reqId];
              try {{ w.resolve(JSON.parse(rawJson || '{{}}')); }} catch {{ w.resolve({{ ok: true, ready: true, missing: [] }}); }}
            }});
          }}
        }}
        resolve(_nativeObj);
      }});
    }}
    initChannel();
  }});
  window.ExamProctorShell = {{
    isNative: true,
    isKioskLocked: {'true' if self._kiosk_locked else 'false'},
    role: {_json.dumps(app_role)},
    syncTitleBar: function(cfg) {{
      const payload = JSON.stringify(cfg || {{}});
      _ready.then(function(obj) {{
        if (obj && typeof obj.syncTitleBar === 'function') {{
          try {{ obj.syncTitleBar(payload); }} catch (_) {{}}
        }}
      }});
    }},
    setZoomFactor: function(factor) {{
      const val = Number(factor);
      if (!Number.isFinite(val)) return;
      _ready.then(function(obj) {{
        if (obj && typeof obj.setZoomFactor === 'function') {{
          try {{ obj.setZoomFactor(val); }} catch (_) {{}}
        }}
      }});
    }},
    checkPermissions: async function() {{
      const obj = await _ready;
      if (!obj || typeof obj.checkPermissions !== 'function') return {{ ok: true, ready: true, missing: [] }};
      const reqId = 'perm_' + (++_pendingSeq) + '_' + Date.now();
      return new Promise((resolve) => {{
        const tm = setTimeout(() => {{
          if (_permWaiters[reqId]) {{
            delete _permWaiters[reqId];
            resolve({{ ok: true, ready: true, missing: [] }});
          }}
        }}, 12000);
        _permWaiters[reqId] = {{
          resolve: (val) => {{ clearTimeout(tm); resolve(val); }},
        }};
        obj.checkPermissions(reqId);
      }});
    }},
    requestPermission: async function(kind) {{
      const obj = await _ready;
      if (!obj || typeof obj.requestPermission !== 'function') return {{ ok: true, ready: true, missing: [] }};
      const reqId = 'preq_' + (++_pendingSeq) + '_' + Date.now();
      return new Promise((resolve) => {{
        const tm = setTimeout(() => {{
          if (_permReqWaiters[reqId]) {{
            delete _permReqWaiters[reqId];
            resolve({{ ok: {'false' if sys.platform == 'darwin' else 'true'}, ready: {'false' if sys.platform == 'darwin' else 'true'}, missing: []{', timeout: true' if sys.platform == 'darwin' else ''} }});
          }}
        }}, {30000 if sys.platform == 'darwin' else 12000});
        _permReqWaiters[reqId] = {{
          resolve: (val) => {{ clearTimeout(tm); resolve(val); }},
        }};
        obj.requestPermission(reqId, String(kind || 'all'));
      }});
    }},
    startExamSession: async function(ticket) {{
      const obj = await _ready;
      if (!obj) throw new Error('ExamProctor native bridge unavailable');
      const reqId = 'enter_' + (++_pendingSeq) + '_' + Date.now();
      return new Promise((resolve, reject) => {{
        _enterWaiters[reqId] = {{ resolve, reject }};
        obj.requestEnterExam(reqId, String(ticket || ''));
      }});
    }},
    finishExamSession: async function(reason) {{
      const obj = await _ready;
      if (!obj) return {{ ok: false }};
      const reqId = 'exit_' + (++_pendingSeq) + '_' + Date.now();
      return new Promise((resolve, reject) => {{
        _exitWaiters[reqId] = {{ resolve, reject }};
        obj.requestExitExam(reqId, String(reason || 'finished'));
      }});
    }}
  }};
}})();
"""
            prof = target_profile or self._profile
            scripts_coll = prof.scripts()
            try:
                for old_s in list(scripts_coll.find("examproctor_native_shell_bridge")):
                    scripts_coll.remove(old_s)
            except Exception:
                pass
            scr = QWebEngineScript()
            scr.setName("examproctor_native_shell_bridge")
            scr.setSourceCode(wrapper_js)
            scr.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            scr.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            scr.setRunsOnSubFrames(False)
            scripts_coll.insert(scr)

        def reload_view(self) -> None:
            cur = self._view.url().toString()
            if not cur or cur.startswith("data:") or cur == "about:blank" or self._showing_offline_page:
                self._showing_offline_page = False
                self._view.load(QUrl(start_url))
            else:
                self._view.reload()

        def _on_render_process_terminated(self, page: QWebEnginePage, status: Any, exit_code: int) -> None:
            normal_status = getattr(QWebEnginePage.RenderProcessTerminationStatus, "NormalTerminationStatus", 0)
            if status == normal_status:
                return
            inj = _detect_conflicting_overlay_dlls()
            _LOG.error(
                "QtWebEngine render/GPU process terminated abnormally (status=%s, code=%s, overlays=%s)",
                status,
                exit_code,
                inj or "none",
            )
            _write_software_gpu_flag(app_display_name, f"render_terminated:{status}:{exit_code}", inj)
            # In pre-exam Portal or Faculty window (unlocked), Chromium reads GPU flags only at startup:
            # respawn cleanly once with --software-gpu so software compositing activates immediately.
            already_sw = (
                "--software-gpu" in sys.argv[1:]
                or os.environ.get("EXAMPROCTOR_SOFTWARE_GPU", "").strip() == "1"
                or os.environ.get("EXAMPROCTOR_GPU_RESPAWNED", "").strip() == "1"
            )
            if (
                not self._kiosk_locked
                and not already_sw
                and not os.environ.get("PYTEST_CURRENT_TEST")
                and (os.name == "nt" or sys.platform.startswith("linux") or sys.platform == "darwin")
            ):
                try:
                    import subprocess as _sp

                    if ipc_server is not None:
                        ipc_server.close()
                    spawn_env = dict(os.environ)
                    spawn_env["EXAMPROCTOR_SOFTWARE_GPU"] = "1"
                    spawn_env["EXAMPROCTOR_GPU_RESPAWNED"] = "1"
                    spawn_args = [a for a in sys.argv if a not in ("--hardware-gpu", "--software-gpu")]
                    if "--software-gpu" not in spawn_args:
                        spawn_args.append("--software-gpu")
                    _LOG.warning("Respawning %s cleanly with --software-gpu after GPU/render crash...", app_display_name)
                    _sp.Popen(spawn_args, env=spawn_env)
                    QTimer.singleShot(50, app.quit)
                    return
                except Exception as exc:
                    _LOG.warning("Could not respawn with --software-gpu: %s", exc)
            retries = int(getattr(self, "_render_crash_retries", 0))
            if retries < 2 and page is self._view.page():
                self._render_crash_retries = retries + 1
                QTimer.singleShot(250, self.reload_view)

        def _on_fullscreen_requested(self, req: Any) -> None:
            toggle_on = bool(req.toggleOn()) if hasattr(req, "toggleOn") else True
            if self._kiosk_locked:
                if toggle_on:
                    try:
                        req.accept()
                    except Exception:
                        pass
                else:
                    try:
                        req.reject()
                    except Exception:
                        pass
                if sys.platform == "darwin":
                    if self.isFullScreen() or self.isMinimized():
                        self.showNormal()
                    self._apply_macos_kiosk_appkit()
                    self._apply_mac_kiosk_bounds(app.primaryScreen())
                else:
                    self.showFullScreen()
                self.activateWindow()
                self.raise_()
                return
            try:
                req.accept()
            except Exception:
                pass
            if toggle_on:
                self.showFullScreen()
            else:
                self.showNormal()

        def _on_page_title_changed(self, page_title: str) -> None:
            clean = (page_title or "").strip()
            if clean:
                self.setWindowTitle(clean)

        def set_window_controls_locked(self, locked: bool) -> None:
            if is_faculty_role:
                self._controls_locked = False
                self._sync_shortcut_guards()
                return
            effective = bool(locked) or self._kiosk_locked or bool(getattr(self._native_bridge, "_transition_busy", False))
            self._controls_locked = effective
            self._sync_shortcut_guards()
            self._sync_mac_menubar()
            if hasattr(self, "_titlebar"):
                self._titlebar.set_controls_locked(effective)

        def apply_chrome_theme(self, cfg: dict) -> None:
            if not isinstance(cfg, dict):
                return
            if "lockControls" in cfg and not is_faculty_role:
                self.set_window_controls_locked(bool(cfg.get("lockControls")))
            bg = str(cfg.get("bg") or self._chrome_bg)
            border = str(cfg.get("border") or self._chrome_border)
            theme_mode = str(cfg.get("theme") or ("dark" if self._chrome_dark else "light")).lower()
            self._chrome_bg = bg
            self._chrome_border = border
            self._chrome_dark = theme_mode == "dark"
            try:
                self._page.setBackgroundColor(QColor(bg))
            except Exception:
                pass
            self._titlebar.apply_theme(cfg)
            self._sync_container_border()
            self._apply_win11_dwm_frame()

        def _sync_container_border(self) -> None:
            has_frameless = bool(self.windowFlags() & Qt.WindowType.FramelessWindowHint)
            if self._kiosk_locked or self.isMaximized() or not has_frameless:
                self._container.setStyleSheet(f"#ExamWindowContainer {{ background-color: {self._chrome_bg}; border: none; }}")
            else:
                self._container.setStyleSheet(
                    f"#ExamWindowContainer {{ background-color: {self._chrome_bg}; border: 1px solid {self._chrome_border}; }}"
                )

        def request_minimize(self) -> None:
            if self._kiosk_locked or self._controls_locked or bool(getattr(self._native_bridge, "_transition_busy", False)):
                return
            self.showMinimized()

        def toggle_maximize(self) -> None:
            if self._kiosk_locked or self._controls_locked:
                return
            if self.isMaximized():
                self.showNormal()
            else:
                self.showMaximized()

        def changeEvent(self, event: Any) -> None:
            if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "_titlebar"):
                if (
                    getattr(self, "_pending_mac_space_kiosk", False)
                    and sys.platform == "darwin"
                    and self._kiosk_locked
                    and not self._is_macos_in_fullscreen_space()
                ):
                    QTimer.singleShot(0, lambda: self._finish_macos_kiosk_lock_after_space_exit(0))
                    super().changeEvent(event)
                    return
                if self._kiosk_locked or self._controls_locked:
                    if self.isMinimized() or (
                        sys.platform == "darwin"
                        and self._kiosk_locked
                        and not getattr(self, "_pending_mac_space_kiosk", False)
                        and self.isFullScreen()
                    ):
                        def _snap_back() -> None:
                            if sys.platform == "darwin" and self._kiosk_locked:
                                if self.isFullScreen():
                                    self.showNormal()
                                primary = app.primaryScreen()
                                if primary is not None:
                                    self.setGeometry(primary.geometry())
                                self.showNormal()
                                self.show()
                                self._apply_macos_kiosk_appkit()
                            elif self._kiosk_locked:
                                self.showFullScreen()
                            else:
                                self.showNormal()
                            self.activateWindow()
                            self.raise_()
                        QTimer.singleShot(0, _snap_back)
                        return
                self._titlebar.set_maximized(self.isMaximized())
                self._sync_container_border()
            elif event.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and hasattr(self, "_view"):
                try:
                    target = self._view.focusProxy() or self._view
                    target.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
                except Exception:
                    pass
            super().changeEvent(event)

        def nativeEvent(self, eventType: Any, message: Any) -> Tuple[bool, int]:
            if (
                os.name == "nt"
                and not self._kiosk_locked
                and bool(self.windowFlags() & Qt.WindowType.FramelessWindowHint)
            ):
                try:
                    import ctypes
                    from ctypes import wintypes

                    msg = wintypes.MSG.from_address(int(message))
                    if msg.message == 0x0024:  # WM_GETMINMAXINFO -> constrain maximize to monitor work area (preserve taskbar)
                        class _POINT(ctypes.Structure):
                            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

                        class _MINMAXINFO(ctypes.Structure):
                            _fields_ = [
                                ("ptReserved", _POINT),
                                ("ptMaxSize", _POINT),
                                ("ptMaxPosition", _POINT),
                                ("ptMinTrackSize", _POINT),
                                ("ptMaxTrackSize", _POINT),
                            ]

                        class _MONITORINFO(ctypes.Structure):
                            _fields_ = [
                                ("cbSize", wintypes.DWORD),
                                ("rcMonitor", wintypes.RECT),
                                ("rcWork", wintypes.RECT),
                                ("dwFlags", wintypes.DWORD),
                            ]

                        hmon = ctypes.windll.user32.MonitorFromWindow(msg.hWnd, 2)
                        mi = _MONITORINFO()
                        mi.cbSize = ctypes.sizeof(_MONITORINFO)
                        if hmon and ctypes.windll.user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                            mmi = _MINMAXINFO.from_address(int(msg.lParam))
                            mmi.ptMaxPosition.x = mi.rcWork.left - mi.rcMonitor.left
                            mmi.ptMaxPosition.y = mi.rcWork.top - mi.rcMonitor.top
                            mmi.ptMaxSize.x = mi.rcWork.right - mi.rcWork.left
                            mmi.ptMaxSize.y = mi.rcWork.bottom - mi.rcWork.top
                            return True, 0
                    elif msg.message == 0x0084 and hasattr(self, "_titlebar") and not self._controls_locked:  # WM_NCHITTEST -> native edges + titlebar Aero Snap
                        x_pos = ctypes.c_short(msg.lParam & 0xFFFF).value
                        y_pos = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                        rc = wintypes.RECT()
                        if ctypes.windll.user32.GetWindowRect(msg.hWnd, ctypes.byref(rc)):
                            dpr = float(self.devicePixelRatioF() or 1.0)
                            border = max(5, int(6 * dpr))
                            tb_h = int(self._titlebar.height() * dpr)
                            if rc.top <= y_pos < rc.top + tb_h:
                                local_x = int((x_pos - rc.left) / dpr)
                                local_y = int((y_pos - rc.top) / dpr)
                                child = self.childAt(QPoint(local_x, local_y))
                                if isinstance(child, QPushButton):
                                    return super().nativeEvent(eventType, message)
                            if not self.isMaximized():
                                left = x_pos < rc.left + border
                                right = x_pos >= rc.right - border
                                top = y_pos < rc.top + border
                                bottom = y_pos >= rc.bottom - border
                                if top and left:
                                    return True, 13  # HTTOPLEFT
                                if top and right:
                                    return True, 14  # HTTOPRIGHT
                                if bottom and left:
                                    return True, 16  # HTBOTTOMLEFT
                                if bottom and right:
                                    return True, 17  # HTBOTTOMRIGHT
                                if left:
                                    return True, 10  # HTLEFT
                                if right:
                                    return True, 11  # HTRIGHT
                                if top:
                                    return True, 12  # HTTOP
                                if bottom:
                                    return True, 15  # HTBOTTOM
                            if rc.top <= y_pos < rc.top + tb_h:
                                return True, 2  # HTCAPTION
                except Exception:
                    pass
            return super().nativeEvent(eventType, message)

        @staticmethod
        def _hex_to_colorref(hex_color: str, fallback: int = 0x003B291E) -> int:
            s = (hex_color or "").strip().lstrip("#")
            if len(s) == 6:
                try:
                    r = int(s[0:2], 16)
                    g = int(s[2:4], 16)
                    b = int(s[4:6], 16)
                    return (b << 16) | (g << 8) | r
                except ValueError:
                    pass
            return fallback

        def _apply_win11_dwm_frame(self) -> None:
            """Apply native Windows 11 DWM dark/light titlebar attribute on unlocked native windows."""
            if os.name != "nt" or self._kiosk_locked:
                return
            try:
                import ctypes
                from ctypes import wintypes

                hwnd = wintypes.HWND(int(self.winId()))
                dwm = ctypes.windll.dwmapi
                dark_val = ctypes.c_int(1 if self._chrome_dark else 0)
                dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_val), ctypes.sizeof(dark_val))
                if bool(self.windowFlags() & Qt.WindowType.FramelessWindowHint):
                    corner_round = ctypes.c_int(2)  # DWMWCP_ROUND
                    dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner_round), ctypes.sizeof(corner_round))
                    border_col = wintypes.DWORD(self._hex_to_colorref(self._chrome_border))
                    dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border_col), ctypes.sizeof(border_col))
            except Exception:
                pass

        def _create_faculty_popup_page(self) -> Any:
            popup_view = QWebEngineView(self)
            popup_view.setWindowFlag(Qt.WindowType.Window, True)
            popup_view.setWindowTitle(f"{app_display_name} — Print / Preview")
            popup_view.resize(920, 740)
            popup_page = HardenedExamPage(self._profile, popup_view)
            psettings = popup_page.settings()
            psettings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
            psettings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, True)
            if hasattr(QWebEngineSettings.WebAttribute, "PdfViewerEnabled"):
                psettings.setAttribute(QWebEngineSettings.WebAttribute.PdfViewerEnabled, True)
            popup_view.setPage(popup_page)
            if hasattr(popup_page, "printRequested"):
                try:
                    popup_page.printRequested.connect(lambda p=popup_page: self._on_print_requested(p))
                except Exception:
                    pass
            if hasattr(popup_page, "windowCloseRequested"):
                try:
                    popup_page.windowCloseRequested.connect(popup_view.close)
                except Exception:
                    pass
            popup_view.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            popup_view.destroyed.connect(
                lambda _obj=None, pv=popup_view: self._faculty_popups.remove(pv) if pv in self._faculty_popups else None
            )
            self._faculty_popups.append(popup_view)
            popup_view.show()
            return popup_page

        def _on_print_requested(self, target_page: Any) -> None:
            try:
                dl_base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation) or str(
                    Path(_tempfile.gettempdir())
                )
                out_pdf = str(Path(dl_base) / f"ExamProctor_Print_{int(time.time())}.pdf")
                if hasattr(target_page, "pdfPrintingFinished"):
                    def _after_pdf(path: str, ok_pdf: bool) -> None:
                        if ok_pdf and path:
                            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
                    target_page.pdfPrintingFinished.connect(
                        _after_pdf,
                        Qt.ConnectionType.SingleShotConnection,
                    )
                target_page.printToPdf(out_pdf)
            except Exception as exc:
                _LOG.warning("Print to PDF fallback error: %s", exc)

        def _on_download_requested(self, item: Any) -> None:
            if self._kiosk_locked:
                try:
                    item.cancel()
                except Exception:
                    pass
                return
            try:
                default_name = item.downloadFileName() or "download"
                dl_base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation) or str(
                    Path.home() / "Downloads"
                )
                downloads_dir = str(Path(dl_base) / default_name)
                dest, _ = QFileDialog.getSaveFileName(self, f"{app_display_name} — Save File", downloads_dir)
                if dest:
                    dest_p = Path(dest)
                    item.setDownloadDirectory(str(dest_p.parent))
                    item.setDownloadFileName(dest_p.name)
                    if hasattr(item, "isFinishedChanged"):
                        item.isFinishedChanged.connect(
                            lambda it=item, p=str(dest_p): _LOG.info(
                                "Download finished: %s (state=%s)", p, getattr(it, "state", lambda: None)()
                            )
                        )
                    item.accept()
                else:
                    item.cancel()
            except Exception as exc:
                _LOG.warning("Download handler error: %s", exc)
                try:
                    item.cancel()
                except Exception:
                    pass

        def _on_portal_load_finished(self, ok: bool) -> None:
            if getattr(self, "_expecting_offline_html_load", False):
                self._expecting_offline_html_load = False
                return
            self._showing_offline_page = False
            if hasattr(self, "_titlebar"):
                self._titlebar.set_online_state(bool(ok), "Connected" if ok else "Offline")
            if ok or self._kiosk_locked:
                return
            self._showing_offline_page = True
            self._expecting_offline_html_load = True
            mac_hint = (
                "<p style='font-size:12px;color:#fbbf24'>macOS 15+: Enable Local Network access for "
                f"{app_display_name} in System Settings &rarr; Privacy &amp; Security &rarr; Local Network.</p>"
                if sys.platform == "darwin"
                else ""
            )
            offline_html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
body{{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;background:#0b1120;color:#e2e8f0;font-family:system-ui,-apple-system,Segoe UI,sans-serif}}
.card{{max-width:460px;padding:32px;background:#0f172a;border:1px solid #1e293b;border-radius:16px;text-align:center;box-shadow:0 20px 50px rgba(0,0,0,.45)}}
h2{{margin:0 0 10px;font-size:20px;color:#f8fafc}}
p{{margin:0 0 18px;font-size:14px;line-height:1.55;color:#94a3b8}}
button{{background:#2563eb;color:#fff;border:none;border-radius:10px;padding:11px 22px;font-size:14px;font-weight:700;cursor:pointer;margin:4px}}
button:hover{{background:#1d4ed8}}
</style></head><body><div class="card">
<h2>Connecting to Exam Server…</h2>
<p>Unable to reach the examination server right now (<code>{_json.dumps(raw_origin)[1:-1]}</code>). Verify that the exam server is running and this device is connected to the exam network/hotspot, then retry.</p>
{mac_hint}
<div>
  <button type="button" onclick="retryConnect()">Retry Connection</button>
</div>
<script>
function retryConnect(){{window.location.href={_json.dumps(start_url)};}}
</script>
</div></body></html>"""
            self._view.setHtml(offline_html, QUrl(start_url))

        def is_kiosk_locked(self) -> bool:
            return self._kiosk_locked

        def _sync_mac_menubar(self) -> None:
            if sys.platform != "darwin":
                return
            try:
                mb = self.menuBar()
                if self._kiosk_locked or getattr(self, "_controls_locked", False):
                    mb.clear()
                    # Keep minimal Edit menu responder items disabled/invisible from top bar only in full kiosk
                    if self._kiosk_locked:
                        mb.setVisible(False)
                        edit_menu = mb.addMenu("Edit")
                        edit_menu.addAction("Undo", QKeySequence.StandardKey.Undo, lambda: self._page.triggerAction(QWebEnginePage.WebAction.Undo))
                        edit_menu.addAction("Redo", QKeySequence.StandardKey.Redo, lambda: self._page.triggerAction(QWebEnginePage.WebAction.Redo))
                        edit_menu.addAction("Cut", QKeySequence.StandardKey.Cut, lambda: self._page.triggerAction(QWebEnginePage.WebAction.Cut))
                        edit_menu.addAction("Copy", QKeySequence.StandardKey.Copy, lambda: self._page.triggerAction(QWebEnginePage.WebAction.Copy))
                        edit_menu.addAction("Select All", QKeySequence.StandardKey.SelectAll, lambda: self._page.triggerAction(QWebEnginePage.WebAction.SelectAll))
                        self._mac_edit_menu = None
                    else:
                        # Controls locked during portal->kiosk transition: disable Reload/Close actions to avoid QShortcut ambiguity
                        self._mac_edit_menu = None
                        edit_menu = mb.addMenu("Edit")
                        edit_menu.addAction("Undo", QKeySequence.StandardKey.Undo, lambda: self._page.triggerAction(QWebEnginePage.WebAction.Undo))
                        edit_menu.addAction("Redo", QKeySequence.StandardKey.Redo, lambda: self._page.triggerAction(QWebEnginePage.WebAction.Redo))
                        edit_menu.addAction("Cut", QKeySequence.StandardKey.Cut, lambda: self._page.triggerAction(QWebEnginePage.WebAction.Cut))
                        edit_menu.addAction("Copy", QKeySequence.StandardKey.Copy, lambda: self._page.triggerAction(QWebEnginePage.WebAction.Copy))
                        edit_menu.addAction("Paste", QKeySequence.StandardKey.Paste, lambda: self._page.triggerAction(QWebEnginePage.WebAction.Paste))
                        edit_menu.addAction("Select All", QKeySequence.StandardKey.SelectAll, lambda: self._page.triggerAction(QWebEnginePage.WebAction.SelectAll))
                        mb.setVisible(True)
                else:
                    if getattr(self, "_mac_edit_menu", None) is None:
                        mb.clear()
                        mb.setVisible(True)
                        file_menu = mb.addMenu("File")
                        file_menu.addAction("Close Window", QKeySequence.StandardKey.Close, self.close)
                        edit_menu = mb.addMenu("Edit")
                        edit_menu.addAction("Undo", QKeySequence.StandardKey.Undo, lambda: self._page.triggerAction(QWebEnginePage.WebAction.Undo))
                        edit_menu.addAction("Redo", QKeySequence.StandardKey.Redo, lambda: self._page.triggerAction(QWebEnginePage.WebAction.Redo))
                        edit_menu.addSeparator()
                        edit_menu.addAction("Cut", QKeySequence.StandardKey.Cut, lambda: self._page.triggerAction(QWebEnginePage.WebAction.Cut))
                        edit_menu.addAction("Copy", QKeySequence.StandardKey.Copy, lambda: self._page.triggerAction(QWebEnginePage.WebAction.Copy))
                        edit_menu.addAction("Paste", QKeySequence.StandardKey.Paste, lambda: self._page.triggerAction(QWebEnginePage.WebAction.Paste))
                        edit_menu.addAction("Select All", QKeySequence.StandardKey.SelectAll, lambda: self._page.triggerAction(QWebEnginePage.WebAction.SelectAll))
                        view_menu = mb.addMenu("View")
                        view_menu.addAction("Reload", QKeySequence.StandardKey.Refresh, self.reload_view)
                        win_menu = mb.addMenu("Window")
                        win_menu.addAction("Minimize", QKeySequence("Ctrl+M"), self.request_minimize)
                        win_menu.addAction("Zoom", self.toggle_maximize)
                        self._mac_edit_menu = edit_menu
                    else:
                        mb.setVisible(True)
                        for m_act in mb.actions():
                            sub = m_act.menu()
                            if sub is not None:
                                m_act.setVisible(True)
                                for act in sub.actions():
                                    act.setEnabled(True)
            except Exception:
                pass

        def set_kiosk_locked(self, locked: bool) -> None:
            want_lock = bool(locked)
            if want_lock and not self._kiosk_locked:
                self._save_unlocked_geometry()
            self._kiosk_locked = want_lock
            if not self._kiosk_locked:
                self._controls_locked = False
            self._sync_shortcut_guards()
            self._titlebar.setVisible(False)
            self._sync_update_banner_visibility()
            self._sync_mac_menubar()
            self._apply_window_mode()
            try:
                if getattr(self, "_page", None) is not None:
                    self._page.runJavaScript(
                        f"if (window.ExamProctorShell) window.ExamProctorShell.isKioskLocked = {'true' if self._kiosk_locked else 'false'};"
                    )
            except Exception:
                pass

        def _apply_macos_kiosk_appkit(self) -> None:
            """Apply true AppKit Kiosk Lockdown on macOS (HideMenuBar, HideDock, disable Quit/Hide/Switch, disable traffic lights, and capture protection)."""
            if sys.platform != "darwin" or (app.platformName() or "").lower() != "cocoa":
                return
            try:
                ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
                objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
                objc.objc_getClass.argtypes = [ctypes.c_char_p]
                objc.objc_getClass.restype = ctypes.c_void_p
                objc.sel_registerName.argtypes = [ctypes.c_char_p]
                objc.sel_registerName.restype = ctypes.c_void_p
                msg_ptr = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
                msg_get_ul = ctypes.CFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
                msg_get_long = ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
                msg_set_ul = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)(("objc_msgSend", objc))
                msg_set_long = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long)(("objc_msgSend", objc))
                msg_ptr_ul = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)(("objc_msgSend", objc))
                msg_set_bool = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool)(("objc_msgSend", objc))

                cls_app = objc.objc_getClass(b"NSApplication")
                ns_app = msg_ptr(cls_app, objc.sel_registerName(b"sharedApplication")) if cls_app else None
                if ns_app:
                    if self._kiosk_locked:
                        # HideDock (1<<1) | HideMenuBar (1<<3) | DisableAppleMenu (1<<4)
                        # | DisableProcessSwitching (1<<5) | DisableForceQuit (1<<6)
                        # | DisableSessionTermination (1<<7) | DisableHideApplication (1<<8)
                        kiosk_opts = (1 << 1) | (1 << 3) | (1 << 4) | (1 << 5) | (1 << 6) | (1 << 7) | (1 << 8)
                    else:
                        kiosk_opts = 0
                    cur_opts = int(msg_get_ul(ns_app, objc.sel_registerName(b"presentationOptions")))
                    if cur_opts != kiosk_opts:
                        msg_set_ul(ns_app, objc.sel_registerName(b"setPresentationOptions:"), kiosk_opts)

                ns_view = ctypes.c_void_p(int(self.winId()))
                if not ns_view.value:
                    return
                ns_win = msg_ptr(ns_view, objc.sel_registerName(b"window"))
                if not ns_win:
                    return

                sel_style = objc.sel_registerName(b"styleMask")
                sel_coll = objc.sel_registerName(b"collectionBehavior")
                sel_level = objc.sel_registerName(b"level")
                sel_sharing = objc.sel_registerName(b"sharingType")
                if not hasattr(self, "_mac_saved_style_mask"):
                    self._mac_saved_style_mask = int(msg_get_ul(ns_win, sel_style))
                if not hasattr(self, "_mac_saved_collection_behavior"):
                    self._mac_saved_collection_behavior = int(msg_get_ul(ns_win, sel_coll))

                # NSWindowSharingNone = 0, NSWindowSharingReadOnly = 1
                want_share = 0 if self._kiosk_locked else 1
                if int(msg_get_ul(ns_win, sel_sharing)) != want_share:
                    msg_set_ul(ns_win, objc.sel_registerName(b"setSharingType:"), want_share)

                if self._kiosk_locked:
                    # Sit strictly above macOS Menu Bar (24) & Dock (20), block Spaces/FullScreen/Cycle
                    if int(msg_get_long(ns_win, sel_level)) != 1000:
                        msg_set_long(ns_win, objc.sel_registerName(b"setLevel:"), 1000)
                    msg_set_bool(ns_win, objc.sel_registerName(b"setHasShadow:"), False)
                    msg_set_bool(ns_win, objc.sel_registerName(b"setHidesOnDeactivate:"), False)
                    want_coll = (1 << 0) | (1 << 4) | (1 << 6) | (1 << 9)
                    if int(msg_get_ul(ns_win, sel_coll)) != want_coll:
                        msg_set_ul(ns_win, objc.sel_registerName(b"setCollectionBehavior:"), want_coll)
                    # NSWindowStyleMaskBorderless = 0: strip Titled (1<<0), Closable (1<<1),
                    # Miniaturizable (1<<2), and Resizable (1<<3) so no traffic lights or title frame exist.
                    if int(msg_get_ul(ns_win, sel_style)) != 0:
                        msg_set_ul(ns_win, objc.sel_registerName(b"setStyleMask:"), 0)
                    sel_std_btn = objc.sel_registerName(b"standardWindowButton:")
                    sel_hidden = objc.sel_registerName(b"setHidden:")
                    sel_enabled = objc.sel_registerName(b"setEnabled:")
                    for btn_idx in (0, 1, 2):
                        btn = msg_ptr_ul(ns_win, sel_std_btn, btn_idx)
                        if btn:
                            msg_set_bool(btn, sel_hidden, True)
                            msg_set_bool(btn, sel_enabled, False)
                else:
                    if int(msg_get_long(ns_win, sel_level)) != 0:
                        msg_set_long(ns_win, objc.sel_registerName(b"setLevel:"), 0)
                    msg_set_bool(ns_win, objc.sel_registerName(b"setHasShadow:"), True)
                    msg_set_bool(ns_win, objc.sel_registerName(b"setHidesOnDeactivate:"), False)
                    saved_coll = int(getattr(self, "_mac_saved_collection_behavior", 0) or 0)
                    want_coll = (saved_coll | (1 << 7)) & ~(1 << 9)
                    if int(msg_get_ul(ns_win, sel_coll)) != want_coll:
                        msg_set_ul(ns_win, objc.sel_registerName(b"setCollectionBehavior:"), want_coll)
                    saved_mask = int(getattr(self, "_mac_saved_style_mask", 0) or 0) | 0xF
                    if int(msg_get_ul(ns_win, sel_style)) != saved_mask:
                        msg_set_ul(ns_win, objc.sel_registerName(b"setStyleMask:"), saved_mask)
                    sel_std_btn = objc.sel_registerName(b"standardWindowButton:")
                    sel_hidden = objc.sel_registerName(b"setHidden:")
                    sel_enabled = objc.sel_registerName(b"setEnabled:")
                    for btn_idx in (0, 1, 2):
                        btn = msg_ptr_ul(ns_win, sel_std_btn, btn_idx)
                        if btn:
                            msg_set_bool(btn, sel_hidden, False)
                            msg_set_bool(btn, sel_enabled, True)
            except Exception as exc:
                _LOG.warning("macOS AppKit kiosk setup warning: %s", exc)

        _apply_macos_capture_protection = _apply_macos_kiosk_appkit

        def _force_mac_widget_top_left(self, widget: Any, geom: Any, level: int = 1000) -> None:
            """Pin a borderless macOS Cocoa NSWindow directly to primary screen top-left above menu/notch."""
            if sys.platform != "darwin" or (app.platformName() or "").lower() != "cocoa" or widget is None or geom is None:
                return
            try:
                class _NSPoint(ctypes.Structure):
                    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

                ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
                objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
                objc.sel_registerName.argtypes = [ctypes.c_char_p]
                objc.sel_registerName.restype = ctypes.c_void_p
                msg_ptr = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
                msg_get_long = ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
                msg_get_ul = ctypes.CFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
                msg_set_long = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long)(("objc_msgSend", objc))
                msg_set_ul = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)(("objc_msgSend", objc))
                msg_set_bool = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool)(("objc_msgSend", objc))
                msg_set_pt = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, _NSPoint)(("objc_msgSend", objc))

                ns_view = ctypes.c_void_p(int(widget.winId()))
                if not ns_view.value:
                    return
                ns_win = msg_ptr(ns_view, objc.sel_registerName(b"window"))
                if not ns_win:
                    return
                if int(msg_get_long(ns_win, objc.sel_registerName(b"level"))) != int(level):
                    msg_set_long(ns_win, objc.sel_registerName(b"setLevel:"), int(level))
                if int(msg_get_ul(ns_win, objc.sel_registerName(b"sharingType"))) != 0:
                    msg_set_ul(ns_win, objc.sel_registerName(b"setSharingType:"), 0)
                msg_set_bool(ns_win, objc.sel_registerName(b"setHasShadow:"), False)
                msg_set_bool(ns_win, objc.sel_registerName(b"setHidesOnDeactivate:"), False)
                if int(msg_get_ul(ns_win, objc.sel_registerName(b"styleMask"))) != 0:
                    msg_set_ul(ns_win, objc.sel_registerName(b"setStyleMask:"), 0)
                want_coll = (1 << 0) | (1 << 4) | (1 << 6) | (1 << 9)
                if int(msg_get_ul(ns_win, objc.sel_registerName(b"collectionBehavior"))) != want_coll:
                    msg_set_ul(ns_win, objc.sel_registerName(b"setCollectionBehavior:"), want_coll)
                primary = app.primaryScreen()
                screen_h = int(primary.geometry().height()) if primary is not None else int(geom.height())
                # In Cocoa screen coordinates (bottom-left origin), primary top edge is y = screen_h - top.
                top_pt = _NSPoint(float(geom.x()), float(screen_h - int(geom.y())))
                msg_set_pt(ns_win, objc.sel_registerName(b"setFrameTopLeftPoint:"), top_pt)
            except Exception:
                pass

        def _sync_mac_notch_backdrop(self, primary: Any = None, active: Optional[bool] = None) -> None:
            """Keep a solid dark backdrop covering the primary display/notch band while macOS kiosk is locked."""
            if sys.platform != "darwin":
                return
            want_active = bool(self._kiosk_locked) if active is None else bool(active)
            backdrop = getattr(self, "_mac_notch_backdrop", None)
            if not want_active:
                if backdrop is not None:
                    try:
                        backdrop.hide()
                        backdrop.deleteLater()
                    except Exception:
                        pass
                    self._mac_notch_backdrop = None
                return
            if primary is None:
                primary = app.primaryScreen()
            if primary is None:
                return
            geom = primary.geometry()
            if backdrop is None:
                backdrop = QWidget(None)
                backdrop.setWindowTitle("ExamProctor Primary Backdrop")
                backdrop.setWindowFlags(
                    Qt.WindowType.FramelessWindowHint
                    | Qt.WindowType.WindowStaysOnTopHint
                    | Qt.WindowType.Window
                )
                backdrop.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
                backdrop.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                backdrop.setStyleSheet("background-color: #0b1120; border: none;")
                self._mac_notch_backdrop = backdrop
            backdrop.setMinimumSize(0, 0)
            backdrop.setMaximumSize(int(geom.width()), int(geom.height()))
            if backdrop.geometry() != geom:
                backdrop.setGeometry(geom)
                backdrop.move(geom.topLeft())
            if not backdrop.isVisible():
                backdrop.show()
            self._force_mac_widget_top_left(backdrop, geom, level=999)
            try:
                self.raise_()
            except Exception:
                pass

        def _sync_mac_notch_margin(self) -> None:
            if sys.platform != "darwin" or getattr(self, "_vbox", None) is None:
                return
            if not self._kiosk_locked:
                self._mac_below_notch = False
                self._sync_mac_notch_backdrop(active=False)
            notch_top = 0
            if self._kiosk_locked and not bool(getattr(self, "_mac_below_notch", False)):
                try:
                    import proctor_agent_posix as _pap  # type: ignore
                    insets = _pap.update_mac_notch_cache()
                    if insets:
                        cg_gfx = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
                        cg_gfx.CGMainDisplayID.restype = ctypes.c_uint32
                        main_did = int(cg_gfx.CGMainDisplayID())
                        if main_did in insets:
                            notch_top = int(round(insets[main_did]))
                except Exception:
                    notch_top = 0
            try:
                self._vbox.setContentsMargins(0, max(0, notch_top), 0, 0)
            except Exception:
                pass

        def _fit_mac_kiosk_to_visible_bounds(self, primary: Any = None) -> None:
            """Recompute macOS kiosk height whenever AppKit pushes the window down below the notch."""
            if sys.platform != "darwin" or not self._kiosk_locked or self.isFullScreen():
                return
            if primary is None:
                primary = app.primaryScreen()
            if primary is None:
                return
            geom = primary.geometry()
            cur = self.geometry()
            fcur = self.frameGeometry()
            actual_top = max(int(geom.y()), int(cur.y()), int(fcur.y()))
            top_clip = max(0, actual_top - int(geom.y()))
            fit_w = max(320, int(geom.width()))
            fit_h = max(320, int(geom.bottom()) - actual_top + 1)
            if 0 < top_clip <= 96:
                self._mac_below_notch = True
                fit_rect = QRect(int(geom.x()), actual_top, fit_w, fit_h)
                self.setMaximumSize(fit_w, fit_h)
                # Keep min height below fit_h so OS/Qt can always shrink cleanly to the screen bottom.
                self.setMinimumSize(fit_w, min(fit_h, 320))
                if cur != fit_rect:
                    self.setGeometry(fit_rect)
                    self.move(fit_rect.topLeft())
            else:
                # Either no clipping (top_clip == 0) or transient Space/display-hotplug offset (> 96px):
                # restore full screen height instead of permanently clamping the window down.
                full_h = max(320, int(geom.height()))
                self._mac_below_notch = False
                self.setMaximumSize(fit_w, full_h)
                self.setMinimumSize(fit_w, min(full_h, 320))
                if cur != geom:
                    self.setGeometry(geom)
                    self.move(geom.topLeft())
            self._sync_mac_notch_margin()

        def _apply_mac_kiosk_bounds(self, primary: Any) -> None:
            """Fit macOS kiosk borderless window cleanly onto primary screen without bottom-edge overflow when AppKit offsets below notch."""
            if sys.platform != "darwin" or primary is None:
                return
            geom = primary.geometry()
            cur = self.geometry()
            # If Cocoa already anchored the window just below the notch and it sits cleanly inside geom,
            # do not reset geometry back to y=0 every 1.2s (which causes layout fight & bottom clipping).
            if (
                bool(getattr(self, "_mac_below_notch", False))
                and self.isVisible()
                and not self.isFullScreen()
                and int(cur.x()) == int(geom.x())
                and int(cur.width()) == int(geom.width())
                and 0 < (int(cur.y()) - int(geom.y())) <= 96
                and int(cur.bottom()) <= int(geom.bottom())
                and abs(int(cur.bottom()) - int(geom.bottom())) <= 2
            ):
                self._fit_mac_kiosk_to_visible_bounds(primary)
                self._sync_mac_notch_backdrop(primary, active=True)
                return

            self._sync_mac_notch_backdrop(primary, active=True)
            self.setMinimumSize(0, 0)
            self.setMaximumSize(16777215, 16777215)
            self.setGeometry(geom)
            self.move(geom.topLeft())
            self._force_mac_widget_top_left(self, geom, level=1000)
            self._fit_mac_kiosk_to_visible_bounds(primary)
            if not os.environ.get("PYTEST_CURRENT_TEST"):
                for delay_ms in (60, 250):
                    QTimer.singleShot(
                        delay_ms,
                        lambda: self._fit_mac_kiosk_to_visible_bounds(app.primaryScreen())
                        if (self._kiosk_locked and sys.platform == "darwin")
                        else None,
                    )

        def _is_macos_in_fullscreen_space(self) -> bool:
            if sys.platform != "darwin":
                return False
            try:
                if self.isFullScreen() or bool(self.windowState() & Qt.WindowState.WindowFullScreen):
                    return True
            except Exception:
                pass
            if (app.platformName() or "").lower() != "cocoa":
                return False
            try:
                ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
                objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
                objc.sel_registerName.argtypes = [ctypes.c_char_p]
                objc.sel_registerName.restype = ctypes.c_void_p
                msg_ptr = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
                msg_get_ul = ctypes.CFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
                ns_view = ctypes.c_void_p(int(self.winId()))
                if not ns_view.value:
                    return False
                ns_win = msg_ptr(ns_view, objc.sel_registerName(b"window"))
                if not ns_win:
                    return False
                mask = int(msg_get_ul(ns_win, objc.sel_registerName(b"styleMask")))
                return bool(mask & (1 << 14))  # NSWindowStyleMaskFullScreen
            except Exception:
                return False

        def _exit_macos_native_fullscreen(self) -> None:
            if sys.platform != "darwin":
                return
            qt_initiated_exit = False
            try:
                if self.isFullScreen():
                    self.showNormal()
                    qt_initiated_exit = True
            except Exception:
                pass
            if qt_initiated_exit:
                return
            if (app.platformName() or "").lower() != "cocoa":
                return
            try:
                ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
                objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
                objc.sel_registerName.argtypes = [ctypes.c_char_p]
                objc.sel_registerName.restype = ctypes.c_void_p
                msg_ptr = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
                msg_get_ul = ctypes.CFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
                msg_call_ptr = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
                ns_view = ctypes.c_void_p(int(self.winId()))
                if not ns_view.value:
                    return
                ns_win = msg_ptr(ns_view, objc.sel_registerName(b"window"))
                if not ns_win:
                    return
                mask = int(msg_get_ul(ns_win, objc.sel_registerName(b"styleMask")))
                if mask & (1 << 14):
                    msg_call_ptr(ns_win, objc.sel_registerName(b"toggleFullScreen:"), None)
            except Exception:
                pass

        def _finish_macos_kiosk_lock_after_space_exit(self, attempt: int = 0) -> None:
            if sys.platform != "darwin" or not self._kiosk_locked:
                self._pending_mac_space_kiosk = False
                self._mac_space_exit_issued = False
                return
            if self._is_macos_in_fullscreen_space() and attempt < 60:
                QTimer.singleShot(80, lambda a=attempt + 1: self._finish_macos_kiosk_lock_after_space_exit(a))
                return
            self._pending_mac_space_kiosk = False
            self._apply_window_mode(skip_mac_space_toggle=True)

        def _refresh_webengine_surface_and_focus(self) -> None:
            try:
                if hasattr(self, "_container") and self._container is not None:
                    self._container.show()
                if hasattr(self, "_view") and self._view is not None:
                    self._view.show()
                    self._view.update()
                self.raise_()
                self.activateWindow()
                if hasattr(self, "_view") and self._view is not None:
                    target = self._view.focusProxy() or self._view
                    target.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
            except Exception:
                pass

            def _settle() -> None:
                try:
                    if not self.isVisible():
                        return
                    if hasattr(self, "_view") and self._view is not None:
                        self._view.show()
                        self._view.update()
                    if self._kiosk_locked or self.isActiveWindow():
                        self.raise_()
                        self.activateWindow()
                        if hasattr(self, "_view") and self._view is not None:
                            target = self._view.focusProxy() or self._view
                            target.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
                except Exception:
                    pass

            try:
                QTimer.singleShot(80, _settle)
            except Exception:
                pass

        def _reassert_mac_kiosk_now(self) -> None:
            if sys.platform != "darwin" or not self._kiosk_locked:
                return
            if getattr(self, "_pending_mac_space_kiosk", False):
                return
            if self._is_macos_in_fullscreen_space():
                self._exit_macos_native_fullscreen()
                return
            if self.isMinimized():
                self.showNormal()
            self._apply_macos_kiosk_appkit()
            self._apply_mac_kiosk_bounds(app.primaryScreen())

        def _ensure_mac_kiosk_timer(self) -> None:
            if sys.platform != "darwin":
                return
            t = getattr(self, "_mac_kiosk_timer", None)
            if t is None:
                t = QTimer(self)
                t.setInterval(1200)
                def _reassert() -> None:
                    if not self._kiosk_locked:
                        t.stop()
                        return
                    self._reassert_mac_kiosk_now()
                t.timeout.connect(_reassert)
                self._mac_kiosk_timer = t
            if self._kiosk_locked:
                if not t.isActive():
                    t.start()
            elif t.isActive():
                t.stop()

        def resizeEvent(self, event: Any) -> None:
            super().resizeEvent(event)
            if getattr(self, "_size_grip", None) is not None and not self._kiosk_locked:
                try:
                    self._size_grip.move(
                        max(0, self._container.width() - self._size_grip.width()),
                        max(0, self._container.height() - self._size_grip.height()),
                    )
                    self._size_grip.raise_()
                except Exception:
                    pass
            if not self._kiosk_locked:
                self._schedule_save_unlocked_geometry()

        def _apply_window_mode(self, skip_mac_space_toggle: bool = False) -> None:
            self._restoring_geometry = True
            try:
                if self._kiosk_locked:
                    if sys.platform == "darwin" and not skip_mac_space_toggle and self._is_macos_in_fullscreen_space():
                        self._pending_mac_space_kiosk = True
                        if not getattr(self, "_mac_space_exit_issued", False):
                            self._mac_space_exit_issued = True
                            self._exit_macos_native_fullscreen()
                        QTimer.singleShot(80, lambda: self._finish_macos_kiosk_lock_after_space_exit(1))
                        return
                    self._mac_space_exit_issued = False
                    self._pending_mac_space_kiosk = False
                    if getattr(self, "_size_grip", None) is not None:
                        self._size_grip.setVisible(False)
                    self._titlebar.setVisible(False)
                    self._sync_container_border()
                    target_locked_flags = (
                        Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                    )
                    if sys.platform != "darwin":
                        if self.windowFlags() != target_locked_flags:
                            if self.isMinimized() or self.isMaximized():
                                self.showNormal()
                            self.setMinimumSize(0, 0)
                            self.setMaximumSize(16777215, 16777215)
                            self.setWindowFlags(target_locked_flags)
                    elif getattr(self, "_mac_win_flags_mode", None) != "locked":
                        self.setWindowFlags(target_locked_flags)
                        self._mac_win_flags_set = True
                        self._mac_win_flags_mode = "locked"
                    primary = app.primaryScreen()
                    if sys.platform == "darwin":
                        # On macOS, use an AppKit Kiosk presentation borderless window spanning the full screen
                        # instead of showFullScreen() Spaces mode (which reveals menu bar + Minimize on top hover).
                        self.showNormal()
                        self.show()
                        self._apply_macos_kiosk_appkit()
                        self._apply_mac_kiosk_bounds(primary)
                        QTimer.singleShot(150, self._reassert_mac_kiosk_now)
                        self._ensure_mac_kiosk_timer()
                    else:
                        if primary is not None:
                            self.setGeometry(primary.geometry())
                        self.showFullScreen()
                        self.show()
                    self._apply_resolved_icon()
                    self._connect_screen_changed_signal()
                    self._refresh_webengine_surface_and_focus()
                    self._curtains.set_active(True)
                    _set_windows_awake_state(True)
                else:
                    _set_windows_awake_state(False)
                    self._pending_mac_space_kiosk = False
                    self._ensure_mac_kiosk_timer()
                    if getattr(self, "_size_grip", None) is not None:
                        self._size_grip.setVisible(False)
                    self._titlebar.setVisible(False)
                    self._sync_mac_notch_margin()
                    self._curtains.set_active(False)
                    target_unlocked_flags = (
                        Qt.WindowType.Window
                        | Qt.WindowType.WindowTitleHint
                        | Qt.WindowType.WindowSystemMenuHint
                        | Qt.WindowType.WindowMinMaxButtonsHint
                        | Qt.WindowType.WindowCloseButtonHint
                    )
                    if sys.platform != "darwin":
                        if self.windowFlags() != target_unlocked_flags:
                            if self.isFullScreen() or self.isMinimized() or self.isMaximized():
                                self.showNormal()
                            self.setMinimumSize(0, 0)
                            self.setMaximumSize(16777215, 16777215)
                            self.setWindowFlags(target_unlocked_flags)
                    else:
                        if getattr(self, "_mac_win_flags_mode", None) != "unlocked" or self.windowFlags() != target_unlocked_flags:
                            # Restore standard macOS window flags if first show or transitioning from locked mode
                            self.setWindowFlags(target_unlocked_flags)
                            self._mac_win_flags_set = True
                            self._mac_win_flags_mode = "unlocked"
                    self.setMaximumSize(16777215, 16777215)
                    primary = app.primaryScreen()
                    if primary is not None:
                        avail = primary.availableGeometry()
                        w = min(avail.width(), min(1320, max(760, int(avail.width() * 0.92))))
                        h = min(avail.height(), min(840, max(500, int(avail.height() * 0.90))))
                        min_w = min(avail.width(), max(400, min(480, avail.width() - 40)))
                        min_h = min(avail.height(), max(340, min(420, avail.height() - 40)))
                        self.setMinimumSize(min_w, min_h)
                        self.resize(w, h)
                        self.move(
                            avail.left() + max(0, (avail.width() - w) // 2),
                            avail.top() + max(0, (avail.height() - h) // 2),
                        )
                    else:
                        min_w, min_h = 480, 420
                        self.setMinimumSize(min_w, min_h)
                        self.resize(1320, 840)
                    restored_max = self._restore_unlocked_geometry(min_w, min_h)
                    is_startup = not getattr(self, "_initial_window_shown", False)
                    self._initial_window_shown = True
                    # Always open full-screen/maximized on launch instead of a stale snapped left/right rect
                    want_maximized = True if (is_startup or restored_max is None) else bool(restored_max)
                    if not want_maximized and (sys.platform != "darwin" or not self.isFullScreen()):
                        self.showNormal()
                    self.show()
                    self._apply_resolved_icon()
                    self._connect_screen_changed_signal()
                    self._apply_win11_dwm_frame()
                    self._apply_macos_kiosk_appkit()
                    if want_maximized:
                        self.showMaximized()
                        # Re-apply AppKit unlocked properties after showMaximized so QCocoaWindow keeps standard controls
                        self._apply_macos_kiosk_appkit()
                        if not os.environ.get("PYTEST_CURRENT_TEST"):
                            def _assert_startup_max() -> None:
                                try:
                                    if not self._kiosk_locked and self.isVisible() and not self.isMinimized():
                                        if not self.isMaximized():
                                            self.showMaximized()
                                        self._apply_macos_kiosk_appkit()
                                        if sys.platform == "darwin":
                                            cur_scr = self.screen() or app.primaryScreen()
                                            if cur_scr is not None:
                                                ag = cur_scr.availableGeometry()
                                                if self.width() < ag.width() - 40 or self.height() < ag.height() - 40:
                                                    self.setGeometry(ag)
                                except Exception:
                                    pass
                            QTimer.singleShot(0, _assert_startup_max)
                            QTimer.singleShot(150, _assert_startup_max)
                    if hasattr(self, "_titlebar"):
                        self._titlebar.set_maximized(self.isMaximized())
                    self._sync_container_border()
                    self._refresh_webengine_surface_and_focus()
            finally:
                self._restoring_geometry = False

        def _handle_native_notice(self, text: str, kind: str = "warn") -> None:
            msg = str(text or "").strip()[:220]
            if not msg or not getattr(self, "_page", None):
                return
            k = "err" if str(kind).lower() == "err" else ("ok" if str(kind).lower() == "ok" else "warn")
            try:
                self._page.runJavaScript(
                    f"window.dispatchEvent(new CustomEvent('uai:proctor-notice', {{ detail: {{ text: {_json.dumps(msg)}, kind: {_json.dumps(k)} }} }}));"
                )
            except Exception:
                pass

        def _handle_exam_finished(self, reason: str) -> None:
            if not self._kiosk_locked:
                _LOG.info("Ignoring late watchdog finish (%s) — shell already returned to portal", reason)
                return
            _LOG.info("Exam finished (%s); releasing kiosk lock", reason)
            if on_exit_exam is not None:
                self._native_bridge.perform_exit("__agent_finish__", reason, bypass_policy=True)
                return
            self._allow_exit = True
            self._curtains.set_active(False)
            self.close()

        def _save_unlocked_geometry(self) -> None:
            if self._kiosk_locked or getattr(self, "_restoring_geometry", False):
                return
            if os.environ.get("PYTEST_CURRENT_TEST") and not getattr(self, "_enable_geometry_persistence", False):
                return
            try:
                if not self.isVisible():
                    return
                settings = QSettings("Universal Ai University", log_app_name)
                is_max = bool(self.isMaximized())
                settings.setValue("unlocked/maximized", is_max)
                rect_src = self.normalGeometry() if is_max and self.normalGeometry().isValid() else self.geometry()
                if rect_src.isValid() and rect_src.width() >= 200 and rect_src.height() >= 200:
                    settings.setValue(
                        "unlocked/normal_rect",
                        [int(rect_src.x()), int(rect_src.y()), int(rect_src.width()), int(rect_src.height())],
                    )
                settings.sync()
            except Exception:
                pass

        def _schedule_save_unlocked_geometry(self) -> None:
            if self._kiosk_locked or getattr(self, "_restoring_geometry", False):
                return
            if os.environ.get("PYTEST_CURRENT_TEST") and not getattr(self, "_enable_geometry_persistence", False):
                return
            try:
                t = getattr(self, "_geom_save_timer", None)
                if t is None:
                    t = QTimer(self)
                    t.setSingleShot(True)
                    t.setInterval(250)
                    t.timeout.connect(self._save_unlocked_geometry)
                    self._geom_save_timer = t
                t.start()
            except Exception:
                pass

        def _restore_unlocked_geometry(self, min_w: int, min_h: int) -> Optional[bool]:
            if os.environ.get("PYTEST_CURRENT_TEST") and not getattr(self, "_enable_geometry_persistence", False):
                return None
            try:
                settings = QSettings("Universal Ai University", log_app_name)
                raw_rect = settings.value("unlocked/normal_rect", None)
                raw_max = settings.value("unlocked/maximized", True)
                want_max = str(raw_max).strip().lower() not in ("0", "false", "no") if raw_max is not None else True
                if isinstance(raw_rect, (list, tuple)) and len(raw_rect) == 4:
                    rx, ry, rw, rh = (int(raw_rect[0]), int(raw_rect[1]), int(raw_rect[2]), int(raw_rect[3]))
                    screens_avails: List[Tuple[int, int, int, int]] = []
                    for scr in list(app.screens() or []):
                        ag = scr.availableGeometry()
                        screens_avails.append((int(ag.left()), int(ag.top()), int(ag.width()), int(ag.height())))
                    cx, cy, cw, ch = clamp_window_rect((rx, ry, rw, rh), screens_avails, min_w=min_w, min_h=min_h)
                    self.resize(cw, ch)
                    self.move(cx, cy)
                    return want_max
            except Exception:
                pass
            return None

        def _connect_screen_changed_signal(self) -> None:
            try:
                wh = self.windowHandle()
                if wh is None or getattr(self, "_connected_window_handle", None) is wh:
                    return
                self._connected_window_handle = wh

                def _on_screen_changed(_scr: Any) -> None:
                    try:
                        if not self._kiosk_locked:
                            self._apply_win11_dwm_frame()
                            self._apply_resolved_icon()
                        if hasattr(self, "_view") and self._view is not None:
                            self._view.update()
                    except Exception:
                        pass

                wh.screenChanged.connect(_on_screen_changed)
            except Exception:
                pass

        def moveEvent(self, event: Any) -> None:
            super().moveEvent(event)
            if self._kiosk_locked:
                if sys.platform == "darwin" and not self.isFullScreen():
                    QTimer.singleShot(
                        0,
                        lambda: self._fit_mac_kiosk_to_visible_bounds(app.primaryScreen())
                        if (self._kiosk_locked and sys.platform == "darwin")
                        else None,
                    )
            else:
                self._schedule_save_unlocked_geometry()

        def closeEvent(self, event: Any) -> None:
            if (
                self._kiosk_locked
                or self._controls_locked
                or bool(getattr(self._native_bridge, "_transition_busy", False))
            ) and not self._allow_exit:
                event.ignore()
                return
            self._save_unlocked_geometry()
            _set_windows_awake_state(False)
            for timer_attr in ("_mac_kiosk_timer", "_geom_save_timer"):
                t = getattr(self, timer_attr, None)
                if t is not None:
                    try:
                        t.stop()
                    except Exception:
                        pass
            if sys.platform == "darwin":
                self._sync_mac_notch_backdrop(active=False)
            self._curtains.set_active(False)
            for pv in list(getattr(self, "_faculty_popups", []) or []):
                try:
                    pv.setPage(None)
                    pv.close()
                    pv.deleteLater()
                except Exception:
                    pass
            try:
                self._view.loadFinished.disconnect(self._on_portal_load_finished)
            except Exception:
                pass
            try:
                self._view.titleChanged.disconnect(self._on_page_title_changed)
            except Exception:
                pass
            old_pages: List[Any] = []
            for p_attr in ("_page", "_portal_page"):
                p_obj = getattr(self, p_attr, None)
                if p_obj is not None and p_obj not in old_pages:
                    old_pages.append(p_obj)
            try:
                self._view.setPage(None)
            except Exception:
                pass
            for chan_attr in ("_exam_channel", "_channel"):
                ch_obj = getattr(self, chan_attr, None)
                if ch_obj is not None:
                    try:
                        ch_obj.deregisterObject(self._native_bridge)
                    except Exception:
                        pass
                    try:
                        ch_obj.deleteLater()
                    except Exception:
                        pass
            for p_obj in old_pages:
                try:
                    p_obj.setParent(None)
                    p_obj.deleteLater()
                except Exception:
                    pass
            try:
                self._view.setParent(None)
                self._view.deleteLater()
            except Exception:
                pass
            try:
                app.processEvents()
            except Exception:
                pass
            for prof_attr in ("_exam_ephemeral_profile", "_portal_profile", "_profile"):
                pr_obj = getattr(self, prof_attr, None)
                if pr_obj is not None:
                    try:
                        pr_obj.setParent(None)
                        pr_obj.deleteLater()
                    except Exception:
                        pass
                    setattr(self, prof_attr, None)
            super().closeEvent(event)

    hook_bridge = AgentHookBridge()
    curtains = MultiMonitorCurtainManager(app, on_screen_change)
    window = ExamMainWindow(curtains, hook_bridge)

    if ipc_server is not None:
        def _on_ipc_activate() -> None:
            launch_uris: List[str] = []
            while ipc_server.hasPendingConnections():
                conn = ipc_server.nextPendingConnection()
                if conn is not None:
                    conn.waitForReadyRead(150)
                    raw_msg = bytes(conn.readAll()).decode("utf-8", errors="ignore").strip()
                    reply = b"FOCUSED\n"
                    for msg_line in raw_msg.splitlines():
                        if msg_line.startswith("LAUNCH:") and on_enter_exam is not None:
                            try:
                                payload_obj = _json.loads(msg_line[7:])
                                uri_val = str((payload_obj or {}).get("uri") or "").strip()
                                if uri_val and not window.is_kiosk_locked():
                                    launch_uris.append(uri_val)
                                    reply = b"OK\n"
                                elif window.is_kiosk_locked():
                                    reply = b"LOCKED\n"
                            except Exception:
                                pass
                    try:
                        conn.write(reply)
                        conn.flush()
                        conn.waitForBytesWritten(150)
                    except Exception:
                        pass
                    conn.close()
                    conn.deleteLater()
            if window.isMinimized():
                window.showNormal()
            window.show()
            window.raise_()
            window.activateWindow()
            if launch_uris and not window.is_kiosk_locked():
                QTimer.singleShot(
                    0,
                    lambda u=launch_uris[-1]: window._native_bridge.requestEnterExam("__ipc__", u),
                )

        ipc_server.newConnection.connect(_on_ipc_activate)

    if hasattr(app, "set_file_open_handler"):
        app.set_file_open_handler(window._handle_macos_file_open)
    if hasattr(app, "set_quit_guard"):
        app.set_quit_guard(
            lambda: (
                not window._allow_exit
                and (
                    window._kiosk_locked
                    or window._controls_locked
                    or bool(getattr(window._native_bridge, "_transition_busy", False))
                )
            )
        )

    # Decoupled Watchdog / Low-Level Input Hook Runner:
    # `watchdog.start()` MUST spawn dedicated OS threads (`GetMessageW` / `CFRunLoopRun`)
    # strictly outside the QtWebEngine UI thread so LowLevelHooksTimeout is never hit.
    if watchdog is not None:
        def _start_detached_watchdog() -> None:
            try:
                if hasattr(watchdog, "set_ui_bridge"):
                    watchdog.set_ui_bridge(hook_bridge)
                watchdog.start()
            except Exception as exc:
                _LOG.error("Detached watchdog thread failed: %s", exc)

        threading.Thread(
            target=_start_detached_watchdog,
            name="examproctor-hook-supervisor",
            daemon=True,
        ).start()

    _os_shutdown_fired = [False]
    _prev_sig_handlers: Dict[int, Any] = {}

    def _trigger_os_shutdown(reason: str) -> None:
        if _os_shutdown_fired[0]:
            return
        try:
            is_locked_now = bool(window.is_kiosk_locked())
            allow_exit_now = bool(getattr(window, "_allow_exit", False))
        except Exception:
            return
        if not is_locked_now or allow_exit_now:
            return
        _os_shutdown_fired[0] = True
        try:
            window._allow_exit = True
        except Exception:
            pass
        try:
            curtains.set_active(False)
        except Exception:
            pass
        try:
            if on_os_shutdown is not None:
                on_os_shutdown(reason)
            elif watchdog is not None and hasattr(watchdog, "notify_os_shutdown"):
                watchdog.notify_os_shutdown(reason)
        except Exception as exc:
            _LOG.warning("OS shutdown exam auto-submit callback warning (%s): %s", reason, exc)

    try:
        app.commitDataRequest.connect(lambda _mgr: _trigger_os_shutdown("session_commit_data"))
    except Exception:
        pass
    try:
        app.aboutToQuit.connect(lambda: _trigger_os_shutdown("qt_about_to_quit"))
    except Exception:
        pass

    _sig_notifier = None
    _sig_pair = None
    _prev_wakeup_fd = None
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        import signal as _sig
        import socket as _sock
        from PySide6.QtCore import QSocketNotifier as _QSocketNotifier

        _pending_sig = [0]

        def _handle_sig_on_main_loop() -> None:
            if _sig_pair is not None:
                try:
                    _sig_pair[0].recv(64)
                except Exception:
                    pass
            sig_n = _pending_sig[0]
            _trigger_os_shutdown(f"signal_{sig_n}")
            app.quit()

        try:
            _sig_pair = _sock.socketpair()
            _sig_pair[0].setblocking(False)
            _sig_pair[1].setblocking(False)
            _prev_wakeup_fd = _sig.set_wakeup_fd(_sig_pair[1].fileno(), warn_on_full_buffer=False)
            _sig_notifier = _QSocketNotifier(_sig_pair[0].fileno(), _QSocketNotifier.Type.Read, app)
            _sig_notifier.activated.connect(_handle_sig_on_main_loop)
        except Exception:
            _sig_notifier = None
            if _prev_wakeup_fd is not None:
                try:
                    _sig.set_wakeup_fd(_prev_wakeup_fd)
                except Exception:
                    pass
                _prev_wakeup_fd = None
            if _sig_pair is not None:
                for _sd in _sig_pair:
                    try:
                        _sd.close()
                    except Exception:
                        pass
                _sig_pair = None

        def _on_os_signal(signum: int, _frame: Any) -> None:
            _pending_sig[0] = signum
            if _sig_notifier is None and _sig_pair is None:
                try:
                    QTimer.singleShot(0, lambda s=signum: (_trigger_os_shutdown(f"signal_{s}"), app.quit()))
                except Exception:
                    pass

        for _sig_name in ("SIGTERM", "SIGHUP"):
            _sig_num = getattr(_sig, _sig_name, None)
            if _sig_num is not None:
                try:
                    _prev_sig_handlers[_sig_num] = _sig.getsignal(_sig_num)
                    _sig.signal(_sig_num, _on_os_signal)
                except Exception:
                    pass

    try:
        return int(app.exec())
    finally:
        if _prev_wakeup_fd is not None:
            try:
                import signal as _sig
                _sig.set_wakeup_fd(_prev_wakeup_fd)
            except Exception:
                pass
        if _sig_notifier is not None:
            try:
                _sig_notifier.setEnabled(False)
            except Exception:
                pass
        if _sig_pair is not None:
            for _sd in _sig_pair:
                try:
                    _sd.close()
                except Exception:
                    pass
        for _sig_num, _old_h in _prev_sig_handlers.items():
            try:
                import signal as _sig
                _sig.signal(_sig_num, _old_h)
            except Exception:
                pass
        if hasattr(app, "set_file_open_handler"):
            try:
                app.set_file_open_handler(None)
            except Exception:
                pass
        if hasattr(app, "set_quit_guard"):
            try:
                app.set_quit_guard(None)
            except Exception:
                pass
        if ipc_server is not None:
            try:
                ipc_server.close()
                QLocalServer.removeServer(ipc_name)
            except Exception:
                pass
        try:
            curtains.set_active(False)
            app.processEvents()
        except Exception:
            pass
        if bridge is not None:
            bridge.stop()
