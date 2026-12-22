"""
===============================================================================
EXAMPROCTOR — POLYGLOT EXECUTION SANDBOX
===============================================================================
Runs candidate code for 14 language targets:

    Python 3, C (gcc), C++ (g++), Java, JavaScript (Node.js), TypeScript,
    Go, Rust, PHP, Ruby, R, Bash, and SQL (MySQL / PostgreSQL / SQLite).

Isolation (Linux / Docker):
  * every candidate gets a private workspace directory and a private UNIX uid
    (allocated once and persisted) — students cannot read each other's files
    and RLIMIT_NPROC (fork bombs) is per-student;
  * each program runs in its own session / process group with CPU, memory,
    file-size, open-file and process limits;
  * a minimal environment (no server secrets), loop-back proxies, and — when
    the container has NET_ADMIN — an iptables owner-match firewall that only
    allows the sandbox uids to reach the SQL lab servers;
  * output is capped and both wall-clock and CPU timeouts are enforced.

Interactive runs use a real pseudo-terminal (pty) so prompts without
newlines, `scanf`, `input()`, colours and backspace work like a real terminal.
On Windows (run_server.bat dev mode) the same API works with pipes.
===============================================================================
"""

from __future__ import annotations

import asyncio
import codecs
import hashlib
import json
import os
import posixpath
import re
import shutil
import signal
import stat
import sys
import tempfile
import threading
import time
import uuid
import weakref
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from config import (
    COMPILE_TIMEOUT_SECONDS,
    DATA_DIR,
    EXECUTION_TIMEOUT_SECONDS,
    INTERACTIVE_CPU_SECONDS,
    INTERACTIVE_IDLE_SECONDS,
    INTERACTIVE_TIMEOUT_SECONDS,
    MAX_CONCURRENT_COMPILATIONS,
    MAX_CONCURRENT_EXECUTIONS,
    MAX_INTERACTIVE_SESSIONS,
    MAX_OUTPUT_BYTES,
    MEMORY_LIMIT_MB,
    PROJECT_ROOT,
    SANDBOX_DROP_PRIVILEGES,
    SANDBOX_UID_BASE,
    SANDBOX_UID_RANGE,
    WORKSPACES_DIR,
)
from gpu_config import (
    HAS_GPU,
    MAX_CONCURRENT_GPU_JOBS,
    effective_gpu_memory_fraction,
    effective_gpu_memory_limit_mb,
)

IS_POSIX = os.name == "posix"
if IS_POSIX:
    import fcntl
    import pty
    import resource
    import struct
    import termios

_semaphore: Optional[asyncio.Semaphore] = None
_sem_loop: Optional[asyncio.AbstractEventLoop] = None

_compile_semaphore: Optional[asyncio.Semaphore] = None
_compile_sem_loop: Optional[asyncio.AbstractEventLoop] = None

_interactive_semaphore: Optional[asyncio.Semaphore] = None
_interactive_sem_loop: Optional[asyncio.AbstractEventLoop] = None

_gpu_semaphore: Optional[asyncio.Semaphore] = None
_gpu_sem_loop: Optional[asyncio.AbstractEventLoop] = None


def _sem() -> asyncio.Semaphore:
    """Semaphore for batch code evaluations (run phase)."""
    global _semaphore, _sem_loop
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if _semaphore is None or _sem_loop is not loop:
        _semaphore = asyncio.Semaphore(MAX_CONCURRENT_EXECUTIONS)
        _sem_loop = loop
    return _semaphore


def _compile_sem() -> asyncio.Semaphore:
    """Dedicated CPU/memory semaphore bounding heavy compilation (g++, rustc, javac, tsc, go build)."""
    global _compile_semaphore, _compile_sem_loop
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if _compile_semaphore is None or _compile_sem_loop is not loop:
        _compile_semaphore = asyncio.Semaphore(MAX_CONCURRENT_COMPILATIONS)
        _compile_sem_loop = loop
    return _compile_semaphore


def _interactive_sem() -> asyncio.Semaphore:
    """Separate semaphore for long-running interactive terminal sessions (PTY/pipes)
    so interactive sessions never block batch runs or compiler executions."""
    global _interactive_semaphore, _interactive_sem_loop
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if _interactive_semaphore is None or _interactive_sem_loop is not loop:
        _interactive_semaphore = asyncio.Semaphore(MAX_INTERACTIVE_SESSIONS)
        _interactive_sem_loop = loop
    return _interactive_semaphore


def _gpu_sem() -> asyncio.Semaphore:
    """Dedicated semaphore bounding concurrent GPU ML jobs to prevent VRAM OOM."""
    global _gpu_semaphore, _gpu_sem_loop
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if _gpu_semaphore is None or _gpu_sem_loop is not loop:
        _gpu_semaphore = asyncio.Semaphore(MAX_CONCURRENT_GPU_JOBS)
        _gpu_sem_loop = loop
    return _gpu_semaphore


_GPU_ML_IMPORT_RE = re.compile(
    r"(?m)^\s*(?:import|from)\s+(?:torch|torchvision|torchaudio|tensorflow|keras|jax|cupy|pycuda|numba\.cuda|transformers|diffusers|accelerate|ultralytics|onnxruntime|timm|lightning|pytorch_lightning|xgboost|catboost|cv2|sentence_transformers|peft|bitsandbytes)\b"
    r"|(?:\btorch\.cuda\b|\btf\.config\.list_physical_devices\b|\bcupy\.cuda\b|\bnumba\.cuda\b|\bpycuda\b)",
)


def _uses_gpu_ml_frameworks(
    lang: str,
    wdir: Optional[Path] = None,
    files: Optional[List[Dict[str, Any]]] = None,
) -> bool:
    """Detect whether a Python project imports GPU-accelerated ML/DL frameworks."""
    if lang != "python":
        return False
    if files:
        for item in files[:40]:
            try:
                fp = str(item.get("file_path") or "")
                if fp.lower().endswith(".py"):
                    content = item.get("file_content")
                    if isinstance(content, str) and len(content) <= 262144:
                        if _GPU_ML_IMPORT_RE.search(content):
                            return True
            except Exception:
                continue
    if wdir is not None and wdir.is_dir():
        try:
            for idx, py_file in enumerate(wdir.rglob("*.py")):
                if idx >= 40:
                    break
                try:
                    if py_file.is_symlink() or py_file.stat().st_size > 262144:
                        continue
                    if _GPU_ML_IMPORT_RE.search(py_file.read_text(encoding="utf-8", errors="ignore")):
                        return True
                except OSError:
                    continue
        except Exception:
            pass
    return False


def _discover_cuda_library_paths() -> List[str]:
    """Return existing trusted system directories holding NVIDIA CUDA / WSL libraries."""
    candidates: List[str] = []
    for base in (
        "/usr/lib/wsl/lib",
        "/usr/local/cuda/lib64",
        "/usr/local/nvidia/lib64",
        "/usr/local/nvidia/lib",
    ):
        if os.path.isdir(base):
            candidates.append(base)
    try:
        import sysconfig

        platlib = sysconfig.get_path("platlib")
        if platlib:
            nvidia_root = os.path.join(platlib, "nvidia")
            if os.path.isdir(nvidia_root):
                for entry in sorted(os.listdir(nvidia_root)):
                    lib_dir = os.path.join(nvidia_root, entry, "lib")
                    if os.path.isdir(lib_dir) and lib_dir not in candidates:
                        candidates.append(lib_dir)
    except Exception:
        pass
    return candidates


# =============================================================================
# Path safety
# =============================================================================
_BAD_CHARS = re.compile(r'[<>:"|?*%\x00-\x1f]')
_WIN_RESERVED = re.compile(
    r"^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[0-9]|LPT[0-9])(\..*)?$", re.IGNORECASE
)


def _contained(root: Path, path: Path) -> bool:
    """True if `path` really resolves (symlinks followed) to somewhere inside `root`."""
    r = os.path.realpath(root)
    p = os.path.realpath(path)
    return p == r or p.startswith(r + os.sep)


def _unlink_symlink_parents(wdir: Path, rel: str) -> None:
    """The server writes workspaces as root, so a student-made directory symlink
    (e.g. `ln -s /app/backend link`) must never be followed. Remove such links."""
    cur = wdir
    for part in rel.split("/")[:-1]:
        cur = cur / part
        if cur.is_symlink():
            try:
                cur.unlink()
            except OSError:
                pass


def safe_rel_path(path: str) -> str:
    """
    Normalise a workspace-relative path; raise ValueError if unsafe.

    CRITICAL-004 FIX: Enhanced path traversal protection:
    - Rejects null bytes FIRST (before any processing)
    - Rejects URL-encoded traversal attempts (%2E%2E = ..)
    - Windows UNC path protection
    - Strict validation against double encoding
    - Maintains original validation for percent characters (filenames should not contain %)
    """
    if path is None:
        raise ValueError("Missing file path")

    original_path = str(path).strip()

    # CRITICAL-004 FIX: Reject null bytes FIRST (before any other processing)
    if "\x00" in original_path or "\0" in original_path:
        raise ValueError("Null bytes are not allowed in file paths")

    # CRITICAL-004 FIX: Check for URL-encoding patterns that could hide attacks
    # Reject percent-encoded sequences that decode to traversal or dangerous chars
    if "%" in original_path:
        import urllib.parse

        try:
            decoded = urllib.parse.unquote(original_path)
            # Check if decoding reveals traversal sequences or null bytes
            if ".." in decoded or "\x00" in decoded or decoded != original_path:
                # If decoded is different, it means URL encoding was used
                # Check if it was used to hide something dangerous
                if ".." in decoded:
                    raise ValueError("Path traversal detected in URL-encoded input")
                if "\x00" in decoded:
                    raise ValueError("Null bytes detected in URL-encoded input")
                # Otherwise, just reject % characters (backward compatibility)
        except Exception:
            pass
        # Percent signs not allowed in filenames (original behavior)
        raise ValueError("Invalid characters or path too long")

    # Use original path for further validation
    p = original_path.replace("\\", "/").strip()

    # CRITICAL-004 FIX: Reject Windows UNC paths (\\server\share)
    if p.startswith("//"):
        raise ValueError("UNC paths are not allowed")

    # CRITICAL-004 FIX: Reject absolute paths (Unix and Windows)
    if not p or p.startswith("/") or re.match(r"^[A-Za-z]:", p):
        raise ValueError("Absolute paths are not allowed")

    # Normalize and validate
    norm = posixpath.normpath(p)
    parts = norm.split("/")

    # CRITICAL-004 FIX: Reject ANY occurrence of ".." in parts after normalization
    if norm in (".", "") or any(part in ("..", "") for part in parts):
        raise ValueError("Path traversal is not allowed")

    if any(part.startswith(".") for part in parts):
        raise ValueError("Hidden files/folders are not allowed")

    if any(_WIN_RESERVED.match(part) for part in parts):
        raise ValueError("Reserved device names are not allowed")

    # CRITICAL-004 FIX: Enhanced character validation including null bytes
    if _BAD_CHARS.search(norm) or len(norm) > 200 or len(parts) > 6:
        raise ValueError("Invalid characters or path too long")

    # CRITICAL-004 FIX: Verify the path doesn't contain any traversal after all transformations
    if ".." in norm or norm.startswith("."):
        raise ValueError("Path traversal detected after normalization")

    return norm


def _safe_component(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_\-]", "_", text)[:80] or "x"


# =============================================================================
# Language registry
# =============================================================================
def _which(*names: str) -> Optional[str]:
    for n in names:
        if os.name == "nt" and n == "bash":
            for git_bash in (
                r"C:\Program Files\Git\bin\bash.exe",
                r"C:\Program Files\Git\usr\bin\bash.exe",
            ):
                if os.path.isfile(git_bash):
                    return git_bash
        p = shutil.which(n)
        if p:
            if os.name == "nt" and n == "bash" and "system32" in p.lower():
                continue
            if sys.platform == "darwin" and n in ("java", "javac") and p in ("/usr/bin/java", "/usr/bin/javac"):
                try:
                    import subprocess

                    if subprocess.run(["/usr/libexec/java_home"], capture_output=True, timeout=3).returncode != 0:
                        continue
                except Exception:
                    continue
            return p
    return None


_C_STD_CACHE: Dict[str, List[str]] = {}
_CPP_STD_CACHE: Dict[str, List[str]] = {}


def _c_std_flags(cc: str) -> List[str]:
    """Return the newest -std flag the C compiler accepts (c17 -> c11 -> gnu11 -> none).
    Old MinGW/GCC builds on Windows reject -std=c17, so probe once and cache."""
    if cc in _C_STD_CACHE:
        return _C_STD_CACHE[cc]
    import subprocess

    flags: List[str] = []
    for std in ("c17", "c11", "gnu11", "c99"):
        try:
            r = subprocess.run(
                [cc, f"-std={std}", "-x", "c", "-fsyntax-only", "-"],
                input=b"int uai_probe;\n",
                capture_output=True,
                timeout=20,
            )
            if r.returncode == 0:
                flags = [f"-std={std}"]
                break
        except Exception:
            continue
    _C_STD_CACHE[cc] = flags
    return flags


def _cpp_std_flags(cxx: str) -> List[str]:
    """Return the newest -std flag the C++ compiler accepts (c++20 -> c++17 -> c++14 -> c++11).
    Probe once and cache."""
    if cxx in _CPP_STD_CACHE:
        return _CPP_STD_CACHE[cxx]
    import subprocess

    flags: List[str] = []
    for std in ("c++20", "c++17", "c++14", "c++11"):
        try:
            r = subprocess.run(
                [cxx, f"-std={std}", "-x", "c++", "-fsyntax-only", "-"],
                input=b"int uai_probe;\n",
                capture_output=True,
                timeout=20,
            )
            if r.returncode == 0:
                flags = [f"-std={std}"]
                break
        except Exception:
            continue
    _CPP_STD_CACHE[cxx] = flags
    return flags


def warmup_compilers() -> None:
    """Pre-warms compiler flags for C and C++ to eliminate first-use probing latency."""
    try:
        c_bin = LANGUAGES.get("c", {}).get("bin")
        if c_bin and shutil.which(c_bin):
            _c_std_flags(c_bin)
        cpp_bin = LANGUAGES.get("cpp", {}).get("bin")
        if cpp_bin and shutil.which(cpp_bin):
            _cpp_std_flags(cpp_bin)
    except Exception:
        pass


def _sibling_binary(bin_path: str, name: str) -> Optional[str]:
    """Find `name` (java) next to `bin_path` (javac), adding .exe on Windows."""
    base = os.path.dirname(os.path.realpath(bin_path))
    cands = [name + ".exe", name] if os.name == "nt" else [name]
    for c in cands:
        p = os.path.join(base, c)
        if os.path.isfile(p):
            return p
    return _which(name)


def _posix_rel(rel: str) -> str:
    """Workspace-relative path with forward slashes (safe for bash on Windows)."""
    return str(rel).replace("\\", "/")


def normalize_stdin(text: str) -> str:
    """Terminal input: CRLF / CR (Enter) -> a single LF."""
    return str(text).replace("\r\n", "\n").replace("\r", "\n")


PYTHON_BIN = _which("python3", "python") or sys.executable
if os.name == "nt":
    PYTHON_BIN = sys.executable

LANGUAGES: Dict[str, Dict[str, Any]] = {
    "python": {
        "label": "Python 3",
        "exts": [".py"],
        "bin": PYTHON_BIN,
        "monaco": "python",
    },
    "c": {"label": "C (GCC, C17)", "exts": [".c"], "bin": _which("gcc"), "monaco": "c"},
    "cpp": {
        "label": "C++ (G++, C++17)",
        "exts": [".cpp", ".cc", ".cxx"],
        "bin": _which("g++"),
        "monaco": "cpp",
    },
    "java": {
        "label": "Java (OpenJDK)",
        "exts": [".java"],
        "bin": _which("javac"),
        "monaco": "java",
    },
    "javascript": {
        "label": "JavaScript (Node.js)",
        "exts": [".js", ".mjs", ".cjs"],
        "bin": _which("node", "nodejs"),
        "monaco": "javascript",
    },
    "typescript": {
        "label": "TypeScript (tsc + Node.js)",
        "exts": [".ts"],
        "bin": _which("tsc"),
        "monaco": "typescript",
    },
    "go": {"label": "Go", "exts": [".go"], "bin": _which("go"), "monaco": "go"},
    "rust": {
        "label": "Rust (rustc)",
        "exts": [".rs"],
        "bin": _which("rustc"),
        "monaco": "rust",
    },
    "php": {"label": "PHP", "exts": [".php"], "bin": _which("php"), "monaco": "php"},
    "ruby": {"label": "Ruby", "exts": [".rb"], "bin": _which("ruby"), "monaco": "ruby"},
    "r": {
        "label": "R (Rscript)",
        "exts": [".r", ".R"],
        "bin": _which("Rscript"),
        "monaco": "r",
    },
    "bash": {
        "label": "Bash / Shell",
        "exts": [".sh", ".bash"],
        "bin": _which("bash"),
        "monaco": "shell",
    },
    "sql": {
        "label": "SQL (MySQL / PostgreSQL / SQLite)",
        "exts": [".sql"],
        "bin": "builtin",
        "monaco": "sql",
    },
    "html": {
        "label": "HTML5 (Web Live Preview)",
        "exts": [".html", ".htm"],
        "bin": "builtin",
        "monaco": "html",
        "mode": "preview",
    },
    "css": {
        "label": "CSS3 (Stylesheets)",
        "exts": [".css"],
        "bin": "builtin",
        "monaco": "css",
        "mode": "preview",
    },
    "react": {
        "label": "React (JSX / TSX Live Preview)",
        "exts": [".jsx", ".tsx"],
        "bin": "builtin",
        "monaco": "javascript",
        "mode": "preview",
    },
}


def _ts_type_roots() -> str:
    tsc = LANGUAGES["typescript"]["bin"]
    if not tsc:
        return ""
    try:
        resolved = Path(os.path.realpath(tsc))
        for p in [resolved] + list(resolved.parents):
            cand1 = p / "node_modules" / "@types"
            if (cand1 / "node").exists():
                return str(cand1)
            cand2 = p / "@types"
            if (cand2 / "node").exists():
                return str(cand2)
        proj_types = PROJECT_ROOT / "node_modules" / "@types"
        if (proj_types / "node").exists():
            return str(proj_types)
        for fallback in (
            Path("/usr/local/lib/node_modules/@types"),
            Path("/usr/lib/node_modules/@types"),
        ):
            if (fallback / "node").exists():
                return str(fallback)
    except Exception:
        pass
    return ""


TS_TYPE_ROOTS = _ts_type_roots()
NON_EXECUTABLE_EXTS = {
    ".html",
    ".htm",
    ".css",
    ".jsx",
    ".tsx",
    ".json",
    ".txt",
    ".md",
    ".csv",
    ".xml",
    ".yaml",
    ".yml",
    ".h",
    ".hpp",
}


def detect_language(filename: str) -> str:
    ext = os.path.splitext(filename)[1]
    for key, spec in LANGUAGES.items():
        if ext in spec["exts"] or ext.lower() in [e.lower() for e in spec["exts"]]:
            return key
    return "unknown"


def available_languages() -> List[Dict[str, Any]]:
    out = []
    for key, spec in LANGUAGES.items():
        out.append(
            {
                "id": key,
                "label": spec["label"],
                "extensions": spec["exts"],
                "monaco": spec["monaco"],
                "mode": spec.get("mode", "exec"),
                "available": bool(spec["bin"]),
            }
        )
    return out


# =============================================================================
# Per-student uid allocation
# =============================================================================
class _UidAllocator:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._map: Dict[str, int] = {}
        bak = path.with_suffix(".json.bak")
        if IS_POSIX and hasattr(os, "chmod"):
            if path.exists():
                try:
                    os.chmod(path, 0o600)
                except OSError:
                    pass
            if bak.exists():
                try:
                    os.chmod(bak, 0o600)
                except OSError:
                    pass
        if path.exists():
            try:
                self._map = json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:
                print(f"[UID ALLOCATOR CRITICAL] Failed to parse {path}: {exc}")
                if bak.exists():
                    try:
                        self._map = json.loads(bak.read_text(encoding="utf-8"))
                        print(f"[UID ALLOCATOR] Restored UID map from backup {bak}")
                    except Exception:
                        pass
                if not self._map:
                    corrupt_dest = path.with_suffix(".corrupt")
                    print(
                        f"[UID ALLOCATOR ALERT] Moving damaged file to {corrupt_dest} to preserve evidence."
                    )
                    try:
                        os.replace(path, corrupt_dest)
                    except Exception:
                        pass
                    self._map = {}

    def uid_for(self, key: str) -> int:
        with self._lock:
            if key in self._map:
                return self._map[key]
            used = set(self._map.values())
            if len(used) >= SANDBOX_UID_RANGE:
                raise RuntimeError("Sandbox UID allocation pool exhausted.")
            uid = SANDBOX_UID_BASE + (abs(hash(key)) % SANDBOX_UID_RANGE)
            while uid in used:
                uid = SANDBOX_UID_BASE + (
                    (uid - SANDBOX_UID_BASE + 1) % SANDBOX_UID_RANGE
                )
            self._map[key] = uid
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._map), encoding="utf-8")
            if IS_POSIX and hasattr(os, "chmod"):
                try:
                    os.chmod(tmp, 0o600)
                except OSError:
                    pass
            bak = self.path.with_suffix(".json.bak")
            if self.path.exists():
                try:
                    import shutil

                    shutil.copyfile(self.path, bak)
                    if IS_POSIX and hasattr(os, "chmod"):
                        os.chmod(bak, 0o600)
                except Exception:
                    pass
            os.replace(tmp, self.path)
            if IS_POSIX and hasattr(os, "chmod"):
                try:
                    os.chmod(self.path, 0o600)
                except OSError:
                    pass
            return uid


_uids = _UidAllocator(DATA_DIR / "sandbox_uids.json")
CAN_DROP_PRIVS = (
    IS_POSIX
    and SANDBOX_DROP_PRIVILEGES
    and hasattr(os, "geteuid")
    and os.geteuid() == 0
)

if CAN_DROP_PRIVS:
    # Sandbox uids must be able to traverse (not list) the path down to their workspace.
    for _d in (DATA_DIR, WORKSPACES_DIR):
        try:
            os.chmod(_d, 0o711)
        except OSError:
            pass
    for _anc in Path(WORKSPACES_DIR).resolve().parents:
        try:
            if not (os.stat(_anc).st_mode & 0o001):
                print(
                    f"[SANDBOX WARNING] {_anc} is not traversable by sandbox users (needs o+x)"
                )
        except OSError:
            pass


# =============================================================================
# Workspace materialisation
# =============================================================================
def workspace_dir(slot_id: str, roll: str) -> Path:
    return WORKSPACES_DIR / _safe_component(slot_id) / _safe_component(roll.upper())


def _manifest_path(slot_id: str, roll: str) -> Path:
    """Store workspace manifests outside student-writable workspace directories."""
    mdir = WORKSPACES_DIR / ".manifests"
    mdir.mkdir(parents=True, exist_ok=True)
    if IS_POSIX and hasattr(os, "chmod"):
        try:
            os.chmod(mdir, 0o700)
        except OSError:
            pass
    return mdir / f"{_safe_component(slot_id)}__{_safe_component(roll.upper())}.json"


def _open_rel_dir_fd(root: Path, parts: Sequence[str], create: bool = False) -> Optional[int]:
    """Safely traverse (and optionally create) relative directory components under `root`
    using O_NOFOLLOW at every segment so intermediate symlinks cannot be followed."""
    if not (IS_POSIX and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY")):
        return None
    cur_fd = os.open(str(root), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in parts:
            if not part or part in (".", ".."):
                raise OSError("Invalid directory component")
            try:
                nxt_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=cur_fd)
            except FileNotFoundError:
                if not create:
                    raise
                os.mkdir(part, 0o700, dir_fd=cur_fd)
                nxt_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=cur_fd)
            os.close(cur_fd)
            cur_fd = nxt_fd
        return cur_fd
    except Exception:
        try:
            os.close(cur_fd)
        except OSError:
            pass
        raise


def _read_regular_bytes_nofollow(
    path: Path, root: Optional[Path] = None, max_bytes: Optional[int] = 16 * 1024 * 1024
) -> bytes:
    if path.is_symlink():
        raise OSError("Refusing to follow symlink")
    if IS_POSIX and hasattr(os, "O_NOFOLLOW"):
        open_flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)
        if root is not None:
            try:
                rel_parts = path.relative_to(root).parts
            except ValueError as exc:
                raise OSError("Path outside workspace root") from exc
            if not rel_parts:
                raise OSError("Refusing to read workspace root directory")
            if hasattr(os, "O_DIRECTORY"):
                dfd = _open_rel_dir_fd(root, rel_parts[:-1], create=False)
                if dfd is None:
                    raise OSError("Directory descriptor traversal unavailable")
                try:
                    fd = os.open(rel_parts[-1], open_flags, dir_fd=dfd)
                finally:
                    os.close(dfd)
            else:
                fd = os.open(str(path), open_flags)
        else:
            fd = os.open(str(path), open_flags)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise OSError("Refusing non-regular file")
            if max_bytes is not None and st.st_size > max_bytes:
                raise OSError(f"File size {st.st_size} exceeds limit {max_bytes}")
            with os.fdopen(fd, "rb") as f:
                data = f.read(max_bytes + 1 if max_bytes is not None else -1)
                if max_bytes is not None and len(data) > max_bytes:
                    raise OSError(f"File exceeds limit {max_bytes} bytes")
                return data
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise OSError("Refusing non-regular or symlink file")
    if max_bytes is not None and st.st_size > max_bytes:
        raise OSError(f"File size {st.st_size} exceeds limit {max_bytes}")
    return path.read_bytes()


def _write_regular_bytes_nofollow(path: Path, data: bytes, root: Optional[Path] = None) -> None:
    if IS_POSIX and hasattr(os, "O_NOFOLLOW"):
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW
        if root is not None:
            rel_parts = path.relative_to(root).parts
            dfd = _open_rel_dir_fd(root, rel_parts[:-1], create=True)
            try:
                try:
                    st = os.lstat(rel_parts[-1], dir_fd=dfd)
                    import stat as _stat
                    if _stat.S_ISLNK(st.st_mode):
                        os.unlink(rel_parts[-1], dir_fd=dfd)
                except FileNotFoundError:
                    pass
                fd = os.open(rel_parts[-1], flags, 0o600, dir_fd=dfd)
            finally:
                if dfd is not None:
                    os.close(dfd)
        else:
            if path.is_symlink():
                path.unlink()
            fd = os.open(str(path), flags, 0o600)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        return
    if path.is_symlink():
        path.unlink()
    path.write_bytes(data)


def _read_regular_text_nofollow(
    path: Path, root: Optional[Path] = None, max_bytes: Optional[int] = 16 * 1024 * 1024
) -> str:
    return _read_regular_bytes_nofollow(path, root=root, max_bytes=max_bytes).decode(
        "utf-8", errors="replace"
    )


_workspace_locks = [threading.Lock() for _ in range(1024)]


def _workspace_lock_for(slot_id: str, roll: str) -> threading.Lock:
    return _workspace_locks[hash((slot_id, roll.upper())) % 1024]


def _unlink_file_parents(wdir: Path, rel: str) -> None:
    """Remove any regular non-symlink file that blocks creation of parent directories."""
    parts = Path(rel).parts[:-1]
    cur = wdir
    for part in parts:
        cur = cur / part
        if cur.exists() and not cur.is_dir() and not cur.is_symlink():
            try:
                cur.unlink()
            except OSError:
                pass


def prepare_workspace(
    slot_id: str, roll: str, files: List[Dict[str, Any]]
) -> Tuple[Path, Optional[int]]:
    """Write drafts to the candidate directory; remove files deleted since last run."""
    with _workspace_lock_for(slot_id, roll):
        return _prepare_workspace_locked(slot_id, roll, files)


def _prepare_workspace_locked(
    slot_id: str, roll: str, files: List[Dict[str, Any]]
) -> Tuple[Path, Optional[int]]:
    wdir = workspace_dir(slot_id, roll)
    wdir.mkdir(mode=0o700, parents=True, exist_ok=True)
    if IS_POSIX and hasattr(os, "chmod"):
        try:
            os.chmod(wdir, 0o700)
        except OSError:
            pass
    uid = _uids.uid_for(f"{slot_id}|{roll.upper()}") if CAN_DROP_PRIVS else None
    if IS_POSIX:
        try:
            os.chmod(WORKSPACES_DIR, 0o711)
            os.chmod(wdir.parent, 0o711)
        except OSError:
            pass

    # Never trust or write .manifest.json inside student-writable wdir (symlink privilege escalation defense).
    legacy_manifest = wdir / ".manifest.json"
    if legacy_manifest.is_symlink():
        try:
            legacy_manifest.unlink()
        except OSError:
            pass

    manifest_file = _manifest_path(slot_id, roll)
    if manifest_file.is_symlink():
        try:
            manifest_file.unlink()
        except OSError:
            pass

    previous: List[str] = []
    if manifest_file.exists() and not manifest_file.is_symlink():
        try:
            previous = json.loads(_read_regular_text_nofollow(manifest_file))
        except Exception:
            previous = []
    elif legacy_manifest.exists() and not legacy_manifest.is_symlink():
        try:
            previous = json.loads(_read_regular_text_nofollow(legacy_manifest))
        except Exception:
            previous = []
        try:
            legacy_manifest.unlink()
        except OSError:
            pass

    current: List[str] = []
    for item in files:
        try:
            rel = safe_rel_path(item.get("file_path", ""))
        except ValueError:
            continue
        target = wdir / rel
        _unlink_symlink_parents(wdir, rel)
        _unlink_file_parents(wdir, rel)
        if item.get("is_directory"):
            if target.is_file() or target.is_symlink():
                try:
                    target.unlink()
                except OSError:
                    pass
            target.mkdir(parents=True, exist_ok=True)
            if _contained(wdir, target):
                current.append(rel)
            continue
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target, ignore_errors=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not _contained(wdir, target.parent):
            continue  # never write outside the candidate workspace (symlink escape)
        content = item.get("file_content") or ""
        if isinstance(content, str) and (
            content.startswith("data:") and ";base64," in content
        ):
            import base64

            try:
                data = base64.b64decode(content.split(";base64,", 1)[1])
            except Exception:
                data = content.encode("utf-8")
        elif isinstance(content, str) and content.startswith("__BASE64__:"):
            import base64

            try:
                data = base64.b64decode(content[len("__BASE64__:") :])
            except Exception:
                data = content.encode("utf-8")
        else:
            data = (
                content.encode("utf-8") if isinstance(content, str) else bytes(content)
            )
        if target.is_symlink():
            try:
                target.unlink()
            except OSError:
                pass
        if not _contained(wdir, target):
            continue
        existing_bytes = None
        if target.exists() and not target.is_symlink():
            try:
                existing_bytes = _read_regular_bytes_nofollow(target, root=wdir)
            except OSError:
                existing_bytes = None
        if existing_bytes != data:
            _write_regular_bytes_nofollow(target, data, root=wdir)
        current.append(rel)

    for rel in previous:
        try:
            rel = safe_rel_path(rel)
        except ValueError:
            continue
        if rel not in current:
            if any(c == rel or c.startswith(rel.rstrip("/") + "/") for c in current):
                continue
            try:
                _unlink_symlink_parents(wdir, rel)
                t_del = wdir / rel
                if _contained(wdir, t_del.parent) and _contained(wdir, t_del):
                    if t_del.is_dir() and not t_del.is_symlink():
                        shutil.rmtree(t_del, ignore_errors=True)
                    elif t_del.exists() or t_del.is_symlink():
                        t_del.unlink()
            except (OSError, ValueError):
                pass

    tmp_manifest = manifest_file.with_name(
        f"{manifest_file.stem}.{os.getpid()}.{threading.get_ident()}.tmp"
    )
    tmp_manifest.write_text(json.dumps(current), encoding="utf-8")
    if IS_POSIX and hasattr(os, "chmod"):
        try:
            os.chmod(tmp_manifest, 0o600)
        except OSError:
            pass
    os.replace(tmp_manifest, manifest_file)
    if IS_POSIX and hasattr(os, "chmod"):
        try:
            os.chmod(manifest_file, 0o600)
        except OSError:
            pass

    for sub in (".tmp", ".build", ".cache", ".build/java", ".build/ts"):
        _unlink_symlink_parents(wdir, sub + "/_")
        sub_path = wdir / sub
        if sub_path.is_symlink():
            try:
                sub_path.unlink()
            except OSError:
                pass
        if _contained(wdir, sub_path.parent):
            sub_path.mkdir(mode=0o700, parents=True, exist_ok=True)

    _mpl_cache = wdir / ".cache"
    if _contained(wdir, _mpl_cache) and _mpl_cache.is_dir() and not any(_mpl_cache.glob("fontlist-*.json")):
        for _cand_dir in (
            Path("/opt/uai_mpl_cache"),
            Path.home() / ".matplotlib",
            Path.home() / ".cache" / "matplotlib",
        ):
            try:
                if _cand_dir.is_dir():
                    _fonts = list(_cand_dir.glob("fontlist-*.json"))
                    if _fonts:
                        for _f in _fonts:
                            _dst = _mpl_cache / _f.name
                            if not _dst.exists():
                                shutil.copy2(_f, _dst)
                                if uid is not None:
                                    try:
                                        os.lchown(_dst, uid, uid)
                                    except OSError:
                                        pass
                        break
            except OSError:
                pass

    if uid is not None:
        _skip_owned_cache = {".build", ".cache", ".tmp"}
        for root, dirs, fnames in os.walk(wdir):
            kept_dirs = []
            for dname in dirs:
                dp = os.path.join(root, dname)
                try:
                    d_uid = os.lstat(dp).st_uid
                    if d_uid != uid:
                        os.lchown(dp, uid, uid)
                        kept_dirs.append(dname)
                    elif dname not in _skip_owned_cache:
                        kept_dirs.append(dname)
                except OSError:
                    kept_dirs.append(dname)
            dirs[:] = kept_dirs
            for name in fnames:
                p = os.path.join(root, name)
                try:
                    if os.lstat(p).st_uid != uid:
                        os.lchown(p, uid, uid)
                except OSError:
                    pass
        try:
            if os.lstat(wdir).st_uid != uid:
                (getattr(os, "lchown", None) or os.chown)(wdir, uid, uid)
        except OSError:
            pass
        os.chmod(wdir, 0o700)
    return wdir, uid


def cleanup_candidate_uid(slot_id: str, roll: str) -> None:
    """Terminate all sandbox processes owned by a candidate's allocated UID (POSIX)."""
    if CAN_DROP_PRIVS and not has_active_processes(slot_id, roll):
        kill_uid(_uids.uid_for(f"{slot_id}|{roll.upper()}"))


def purge_workspace(slot_id: str, roll: Optional[str] = None) -> None:
    target = (
        workspace_dir(slot_id, roll)
        if roll
        else WORKSPACES_DIR / _safe_component(slot_id)
    )
    try:
        resolved = target.resolve()
        if resolved != WORKSPACES_DIR.resolve() and resolved.is_relative_to(
            WORKSPACES_DIR.resolve()
        ):
            shutil.rmtree(resolved, ignore_errors=True)
    except Exception:
        pass
    try:
        mdir = WORKSPACES_DIR / ".manifests"
        if mdir.is_dir():
            if roll:
                mf = mdir / f"{_safe_component(slot_id)}__{_safe_component(roll.upper())}.json"
                if mf.exists() or mf.is_symlink():
                    mf.unlink()
            else:
                prefix = f"{_safe_component(slot_id)}__"
                for mf in mdir.glob(f"{prefix}*.json"):
                    try:
                        mf.unlink()
                    except OSError:
                        pass
    except Exception:
        pass


# =============================================================================
# Process helpers & Environment Scrubbing
# =============================================================================
_BLOCKED_ENV_KEYS = {
    "PYTHONPATH",
    "MPLBACKEND",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "http_proxy",
    "https_proxy",
    "ALL_PROXY",
    "NO_PROXY",
    "LD_PRELOAD",
    "LD_LIBRARY_PATH",
    "DYLD_LIBRARY_PATH",
    "DYLD_INSERT_LIBRARIES",
    "UAI_GPU_MEMORY_LIMIT_MB",
    "UAI_GPU_MEMORY_FRACTION",
}


def _clean_extra_env(extra: Optional[Dict[str, str]]) -> Dict[str, str]:
    """Strip server secrets and protected sandbox variables from extra_env."""
    if not extra:
        return {}
    clean: Dict[str, str] = {}
    for k, v in extra.items():
        if not k or not isinstance(k, str):
            continue
        k_upper = k.strip().upper()
        if k in _BLOCKED_ENV_KEYS or k_upper in _BLOCKED_ENV_KEYS:
            continue
        if any(
            sec in k_upper
            for sec in (
                "SUPABASE",
                "APP_SECRET",
                "HMAC",
                "SUPER_ADMIN",
                "ROOT_PASSWORD",
                "JWT_SECRET",
            )
        ):
            continue
        clean[k] = str(v)
    return clean


def _sandbox_env(
    wdir: Path,
    extra: Optional[Dict[str, str]] = None,
    gpu_mode: Optional[bool] = None,
) -> Dict[str, str]:
    hooks_dir = str(Path(__file__).resolve().parent / "sandbox_hooks")
    pythonpath = hooks_dir if hooks_dir else ""
    use_gpu = bool(HAS_GPU) if gpu_mode is None else (bool(HAS_GPU) and bool(gpu_mode))

    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(wdir),
        "TMPDIR": str(wdir / ".tmp"),
        "TEMP": str(wdir / ".tmp"),
        "TMP": str(wdir / ".tmp"),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TERM": "xterm-256color",
        "PYTHONUNBUFFERED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONPATH": pythonpath,
        "MPLBACKEND": "Agg",
        "MPLCONFIGDIR": str(wdir / ".cache"),
        "QT_QPA_PLATFORM": "offscreen",
        "TF_CPP_MIN_LOG_LEVEL": "2",
        "TF_ENABLE_ONEDNN_OPTS": "0",
        "TF_NUM_INTRAOP_THREADS": "1",
        "TF_NUM_INTEROP_THREADS": "1",
        "GOCACHE": os.path.join(tempfile.gettempdir(), "uai_go_cache") if os.name == "nt" else str(wdir / ".cache" / "go"),
        "GOPATH": str(wdir / ".cache" / "gopath"),
        "GO111MODULE": "off",
        "GOMEMLIMIT": "512MiB" if os.name == "nt" else f"{min(256, max(64, MEMORY_LIMIT_MB // 2))}MiB",
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "VECLIB_MAXIMUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
        "HTTP_PROXY": "http://127.0.0.1:9",
        "HTTPS_PROXY": "http://127.0.0.1:9",
        "EXAM_SERVER_PORT": str(os.environ.get("PORT", "8000") or "8000"),
        "http_proxy": "http://127.0.0.1:9",
        "https_proxy": "http://127.0.0.1:9",
        "ALL_PROXY": "http://127.0.0.1:9",
        "NO_PROXY": "",
        "NODE_OPTIONS": f"--max-old-space-size={min(256, max(64, MEMORY_LIMIT_MB // 2))}",
    }
    if IS_POSIX:
        env.setdefault("MALLOC_ARENA_MAX", "2")
    if use_gpu:
        env["NVIDIA_VISIBLE_DEVICES"] = os.environ.get("NVIDIA_VISIBLE_DEVICES", "all") or "all"
        env["NVIDIA_DRIVER_CAPABILITIES"] = os.environ.get("NVIDIA_DRIVER_CAPABILITIES", "compute,utility") or "compute,utility"
        env["CUDA_MODULE_LOADING"] = "LAZY"
        env["TF_FORCE_GPU_ALLOW_GROWTH"] = "true"
        env["PYTORCH_CUDA_ALLOC_CONF"] = os.environ.get(
            "PYTORCH_CUDA_ALLOC_CONF",
            "expandable_segments:True" if IS_POSIX else "max_split_size_mb:128",
        )
        env["UAI_GPU_MEMORY_LIMIT_MB"] = str(effective_gpu_memory_limit_mb())
        env["UAI_GPU_MEMORY_FRACTION"] = str(effective_gpu_memory_fraction())
        cuda_vis = os.environ.get("CUDA_VISIBLE_DEVICES", "").strip()
        if cuda_vis:
            env["CUDA_VISIBLE_DEVICES"] = cuda_vis
        cuda_libs = _discover_cuda_library_paths()
        if cuda_libs:
            existing_ld = os.environ.get("LD_LIBRARY_PATH", "").strip()
            env["LD_LIBRARY_PATH"] = os.pathsep.join(
                cuda_libs + ([existing_ld] if existing_ld else [])
            )
    else:
        env["CUDA_VISIBLE_DEVICES"] = ""
    for rust_var, default_sub in (("RUSTUP_HOME", ".rustup"), ("CARGO_HOME", ".cargo")):
        rust_val = os.environ.get(rust_var)
        if not rust_val:
            cand_dir = os.path.join(os.path.expanduser("~"), default_sub)
            if os.path.isdir(cand_dir):
                rust_val = cand_dir
        if rust_val:
            env[rust_var] = rust_val
    if os.name == "nt":
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "C:\\Windows")
        env["WINDIR"] = os.environ.get("WINDIR", "C:\\Windows")
        for vs_var in (
            "LIB", "INCLUDE", "VSINSTALLDIR", "VCINSTALLDIR", "WindowsSdkDir", "VCToolsInstallDir",
            "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "ComSpec",
        ):
            if os.environ.get(vs_var):
                env[vs_var] = os.environ[vs_var]
    if extra:
        env.update(_clean_extra_env(extra))
    return env


def _probe_rustc_bin() -> Optional[str]:
    """Return rustc path only if a working toolchain & linker succeed inside _sandbox_env."""
    rustc = _which("rustc")
    if not rustc:
        return None
    try:
        import subprocess

        with tempfile.TemporaryDirectory(prefix="uai_rust_probe_") as td:
            td_path = Path(td)
            (td_path / ".tmp").mkdir(exist_ok=True)
            src = td_path / "p.rs"
            out = td_path / ("p.exe" if os.name == "nt" else "p")
            src.write_text("fn main(){}\n", encoding="utf-8")
            res = subprocess.run(
                [rustc, "-C", "opt-level=0", "-C", "debuginfo=0", "--edition", "2021", "-o", str(out), str(src)],
                cwd=str(td_path),
                env=_sandbox_env(td_path),
                capture_output=True,
                timeout=30,
            )
            return rustc if res.returncode == 0 and out.is_file() else None
    except Exception:
        return None


LANGUAGES["rust"]["bin"] = _probe_rustc_bin()


def _compute_rlimit_as_bytes(gpu_mode: bool = False) -> int:
    """Compute a safe RLIMIT_AS virtual address space cap respecting MEMORY_LIMIT_MB.
    Note: RLIMIT_AS limits virtual address space (mmap reservations for TensorFlow/Eigen/OpenBLAS);
    CUDA/cuDNN UVM + expandable_segments reserve tens of GiB of virtual address space, so gpu_mode uses >= 64 GiB."""
    limit_mb = max(int(MEMORY_LIMIT_MB or 512), 512)
    if gpu_mode:
        return max(limit_mb * 16, 65536) * 1024 * 1024
    return max(limit_mb * 4, 8192) * 1024 * 1024


def _make_preexec(
    uid: Optional[int],
    cpu_seconds: int,
    limit_memory: bool,
    controlling_tty: bool = False,
    gpu_mode: bool = False,
) -> Optional[Callable[[], None]]:
    if not IS_POSIX:
        return None

    gpu_gids: List[int] = []
    if gpu_mode and uid is not None:
        for dev_path in ("/dev/nvidiactl", "/dev/nvidia0", "/dev/nvidia-uvm"):
            try:
                st = os.stat(dev_path)
                if st.st_gid and st.st_gid not in gpu_gids:
                    gpu_gids.append(int(st.st_gid))
            except OSError:
                continue

    def _pre():
        os.setsid()
        if controlling_tty:
            try:
                fcntl.ioctl(0, termios.TIOCSCTTY, 0)
            except OSError:
                pass
        nofile = 2048 if gpu_mode else 256
        eff_cpu = (cpu_seconds * 4) if gpu_mode else cpu_seconds
        fsize_cap = (256 if gpu_mode else 32) * 1024 * 1024
        limits = [
            (resource.RLIMIT_CPU, (eff_cpu, eff_cpu + 2)),
            (resource.RLIMIT_FSIZE, (fsize_cap, fsize_cap)),
            (resource.RLIMIT_NOFILE, (nofile, nofile)),
            (resource.RLIMIT_CORE, (0, 0)),
        ]
        if uid is not None:
            nproc_cap = 512 if gpu_mode else 128
            limits.append((resource.RLIMIT_NPROC, (nproc_cap, nproc_cap)))
        if limit_memory:
            as_limit = _compute_rlimit_as_bytes(gpu_mode=gpu_mode)
            limits.append((resource.RLIMIT_AS, (as_limit, as_limit)))
        else:
            # Languages with large virtual reservations (JVM/V8/Go/Rust/R) still get a physical heap (DATA) cap
            data_limit = min(max(int(MEMORY_LIMIT_MB or 512), 512), 2048) * 1024 * 1024
            if hasattr(resource, "RLIMIT_DATA"):
                limits.append((resource.RLIMIT_DATA, (data_limit, data_limit)))
        for res, val in limits:
            try:
                resource.setrlimit(res, val)
            except (ValueError, OSError):
                pass
        os.umask(0o077)
        if uid is not None:
            os.setgroups(gpu_gids)
            os.setgid(uid)
            os.setuid(uid)

    return _pre


def kill_tree(proc) -> None:
    if proc is None:
        return
    pid = getattr(proc, "pid", None)
    if not pid:
        return
    if os.name == "nt":
        try:
            import subprocess

            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                capture_output=True,
                timeout=5,
            )
        except Exception:
            pass
        try:
            if hasattr(proc, "kill"):
                proc.kill()
        except Exception:
            pass
        return
    try:
        # The child called setsid(), so its pgid == its pid — never our own group.
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        wait_fn = getattr(proc, "wait", None)
        if wait_fn is not None and not asyncio.iscoroutinefunction(wait_fn):
            try:
                wait_fn(timeout=0.5)
            except Exception:
                pass
        if hasattr(proc, "poll"):
            proc.poll()
    except Exception:
        pass


def kill_uid(uid: Optional[int], exclude_pid: Optional[int] = None) -> None:
    """Terminate all lingering, child, or detached processes belonging to this student UID.
    Enforces complete eradication of background forks, setsid daemons, or fork bombs."""
    if not IS_POSIX or uid is None or uid < SANDBOX_UID_BASE:
        return
    try:
        # Fast path: check /proc in Python (~0.05ms) without extra process invocation
        if os.path.isdir("/proc"):
            for entry in os.scandir("/proc"):
                if entry.name.isdigit():
                    try:
                        pid = int(entry.name)
                        if exclude_pid and pid == exclude_pid:
                            continue
                        st = entry.stat()
                        if st.st_uid == uid:
                            os.kill(pid, signal.SIGKILL)
                    except (OSError, ValueError):
                        pass
        elif shutil.which("pkill"):
            import subprocess

            cmd = ["pkill", "-9", "-u", str(uid)]
            subprocess.run(cmd, capture_output=True, timeout=2)
    except Exception:
        pass


def _kill_proc_by_env_token(token: str, exclude_pid: Optional[int] = None) -> None:
    """Terminate lingering/detached POSIX child processes (including setsid daemons)
    tagged with UAI_SANDBOX_JOB=<token> when running unprivileged (uid=None)."""
    if not IS_POSIX or not token:
        return
    needle = f"UAI_SANDBOX_JOB={token}".encode("utf-8")
    me = os.getpid()
    try:
        if os.path.isdir("/proc"):
            for entry in os.scandir("/proc"):
                if not entry.name.isdigit():
                    continue
                try:
                    pid = int(entry.name)
                    if pid == me or (exclude_pid and pid == exclude_pid):
                        continue
                    with open(f"/proc/{pid}/environ", "rb") as fh:
                        data = fh.read()
                    if needle in data:
                        os.kill(pid, signal.SIGKILL)
                except (OSError, ValueError):
                    pass
        else:
            try:
                import psutil

                for proc_item in psutil.process_iter(["pid"]):
                    pid = proc_item.info.get("pid")
                    if not pid or pid == me or (exclude_pid and pid == exclude_pid):
                        continue
                    try:
                        if proc_item.environ().get("UAI_SANDBOX_JOB") == token:
                            os.kill(pid, signal.SIGKILL)
                    except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                        pass
            except ImportError:
                pass
    except Exception:
        pass


# =============================================================================
# Active Process Registry & Session Teardown
# =============================================================================
_active_processes: Dict[Tuple[str, str], set] = {}
_active_processes_lock = threading.Lock()


def register_active_process(slot_id: str, roll: str, proc: Any) -> None:
    if not slot_id or not roll or proc is None:
        return
    key = (slot_id, roll.upper())
    with _active_processes_lock:
        if key not in _active_processes:
            _active_processes[key] = set()
        _active_processes[key].add(proc)


def unregister_active_process(slot_id: str, roll: str, proc: Any) -> None:
    if not slot_id or not roll or proc is None:
        return
    key = (slot_id, roll.upper())
    with _active_processes_lock:
        procs = _active_processes.get(key)
        if procs:
            procs.discard(proc)
            if not procs:
                _active_processes.pop(key, None)


def has_active_processes(slot_id: str, roll: str) -> bool:
    if not slot_id or not roll:
        return False
    key = (slot_id, roll.upper())
    with _active_processes_lock:
        return bool(_active_processes.get(key))


def terminate_candidate_sessions(slot_id: str, roll: str) -> None:
    """Terminate all active batch and interactive terminal processes for a candidate
    immediately upon submission, lock, or tab close."""
    if not slot_id or not roll:
        return
    key = (slot_id, roll.upper())
    with _active_processes_lock:
        procs = list(_active_processes.pop(key, set()))
    for proc in procs:
        try:
            kill_tree(proc)
        except Exception:
            pass
    if CAN_DROP_PRIVS:
        try:
            uid = _uids.uid_for(f"{slot_id}|{roll.upper()}")
            kill_uid(uid)
        except Exception:
            pass


async def _run_capture(
    cmd: List[str],
    cwd: Path,
    env: Dict[str, str],
    stdin_data: str,
    timeout: float,
    uid: Optional[int],
    cpu_seconds: int,
    limit_memory: bool,
    candidate_key: Optional[Tuple[str, str]] = None,
    cleanup_uid: bool = True,
    gpu_mode: bool = False,
) -> Dict[str, Any]:
    """Run a command to completion with output caps and timeouts."""
    import logging

    logger = logging.getLogger("polyglot_sandbox")

    start = time.monotonic()
    cmd_str = " ".join(cmd[:3]) + "..." if len(cmd) > 3 else " ".join(cmd)
    logger.debug(
        f"[RUN_CAPTURE START] {cmd_str}, timeout={timeout}s, uid={uid}, cpu_limit={cpu_seconds}s, mem_limit={limit_memory}"
    )

    job_token = uuid.uuid4().hex
    proc_env = dict(env)
    proc_env["UAI_SANDBOX_JOB"] = job_token

    kwargs: Dict[str, Any] = {}
    if os.name == "nt":
        import subprocess

        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(cwd),
            env=proc_env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            preexec_fn=_make_preexec(uid, cpu_seconds, limit_memory, gpu_mode=gpu_mode),
            **kwargs,
        )
        logger.debug(f"[RUN_CAPTURE] Process started with PID {proc.pid}")
        if candidate_key:
            register_active_process(candidate_key[0], candidate_key[1], proc)
    except FileNotFoundError:
        logger.error(f"[RUN_CAPTURE ERROR] Toolchain not found: {cmd[0]}")
        return {
            "stdout": "",
            "stderr": f"[SYSTEM] Toolchain not installed on server: {cmd[0]}",
            "exit_code": -1,
            "duration": 0.0,
            "timed_out": False,
            "truncated": False,
        }
    except Exception as exc:
        logger.error(f"[RUN_CAPTURE ERROR] Cannot start process: {exc}", exc_info=True)
        return {
            "stdout": "",
            "stderr": f"[SYSTEM] Cannot start process: {exc}",
            "exit_code": -1,
            "duration": 0.0,
            "timed_out": False,
            "truncated": False,
        }

    out_buf = bytearray()
    err_buf = bytearray()
    truncated = False

    async def pump(stream, buf):
        nonlocal truncated
        while True:
            chunk = await stream.read(8192)
            if not chunk:
                break
            room = MAX_OUTPUT_BYTES - len(buf)
            if room > 0:
                buf.extend(chunk[:room])
            if len(chunk) > room:
                truncated = True
                await asyncio.to_thread(kill_tree, proc)
                break

    async def feed():
        try:
            if stdin_data:
                proc.stdin.write(stdin_data.encode("utf-8"))
                await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass

    timed_out = False
    try:
        await asyncio.wait_for(
            asyncio.gather(
                feed(),
                pump(proc.stdout, out_buf),
                pump(proc.stderr, err_buf),
                proc.wait(),
            ),
            timeout=timeout,
        )
    except asyncio.TimeoutError:
        timed_out = True
        await asyncio.to_thread(kill_tree, proc)
        try:
            await asyncio.wait_for(proc.wait(), timeout=3)
        except asyncio.TimeoutError:
            pass
    except Exception as exc:
        print(f"[RUN_CAPTURE EXCEPTION] {type(exc).__name__}: {exc}")
    finally:
        if candidate_key and "proc" in locals():
            unregister_active_process(candidate_key[0], candidate_key[1], proc)
        if proc.returncode is None:
            await asyncio.to_thread(kill_tree, proc)
        try:
            await asyncio.wait_for(proc.wait(), timeout=1.0)
        except Exception:
            pass
        if IS_POSIX and cleanup_uid:
            await asyncio.to_thread(_kill_proc_by_env_token, job_token, exclude_pid=getattr(proc, "pid", None))
        if (
            uid is not None
            and cleanup_uid
            and not (candidate_key and has_active_processes(candidate_key[0], candidate_key[1]))
        ):
            await asyncio.to_thread(kill_uid, uid, exclude_pid=getattr(proc, "pid", None))

    if proc.returncode is None:
        try:
            await asyncio.to_thread(proc.wait, 3)
        except Exception:
            pass
    code = proc.returncode
    stderr = err_buf.decode("utf-8", errors="replace")
    if timed_out:
        stderr += (
            f"\n[TIMEOUT] Program exceeded the {timeout:g}s limit and was terminated."
        )
        code = 124
        logger.warning(f"[RUN_CAPTURE] Process timed out after {timeout}s")
    elif IS_POSIX and code == -signal.SIGXCPU:
        stderr += "\n[CPU LIMIT] Program exceeded its CPU time limit."
        logger.warning("[RUN_CAPTURE] Process hit CPU limit")
    elif IS_POSIX and code == -signal.SIGKILL and not truncated:
        stderr += "\n[KILLED] Program was killed (memory / resource limit)."
        logger.warning("[RUN_CAPTURE] Process was killed (likely memory limit)")
    if truncated:
        stderr += f"\n[OUTPUT LIMIT] Output exceeded {MAX_OUTPUT_BYTES // 1024} KB and was truncated."
        logger.warning(f"[RUN_CAPTURE] Output truncated at {MAX_OUTPUT_BYTES} bytes")

    duration = round(time.monotonic() - start, 3)
    logger.debug(
        f"[RUN_CAPTURE END] Duration: {duration}s, Exit code: {code}, stdout: {len(out_buf)} bytes, stderr: {len(err_buf)} bytes"
    )

    return {
        "stdout": out_buf.decode("utf-8", errors="replace"),
        "stderr": stderr,
        "exit_code": code if code is not None else -1,
        "duration": duration,
        "timed_out": timed_out,
        "truncated": truncated,
    }


# =============================================================================
# Diagnostics (Monaco markers)
# =============================================================================
_GCC = re.compile(
    r"^([^:\n]+):(\d+):(\d+):\s*(fatal error|error|warning):\s*(.*)$", re.M
)
_JAVAC = re.compile(r"^([^:\n]+\.java):(\d+):\s*(error|warning):\s*(.*)$", re.M)
_PY = re.compile(r'File "([^"]+)", line (\d+)')
_PY_ERR = re.compile(r"^(\w+(?:Error|Exception)):\s*(.*)$", re.M)
_TSC = re.compile(r"^([^(\n]+)\((\d+),(\d+)\):\s*error\s*(TS\d+):\s*(.*)$", re.M)
_GO = re.compile(r"^\.?/?([^:\n]+\.go):(\d+):(\d+):\s*(.*)$", re.M)
_RUST = re.compile(
    r"^(error|warning)(?:\[\w+\])?:\s*(.*)\n\s*-->\s*([^:\n]+):(\d+):(\d+)", re.M
)
_NODE = re.compile(r"^(/[^:\n]+\.(?:js|mjs|cjs)):(\d+)$", re.M)


def parse_diagnostics(text: str, target_file: str) -> List[Dict[str, Any]]:
    base = os.path.basename(target_file)
    diags: List[Dict[str, Any]] = []

    def add(fn, line, col, sev, msg):
        if base and base not in os.path.basename(fn or base):
            return
        diags.append(
            {
                "file": target_file,
                "line": int(line),
                "column": int(col or 1),
                "severity": "warning" if "warn" in sev else "error",
                "message": msg.strip()[:300],
            }
        )

    for m in _GCC.finditer(text):
        add(m.group(1), m.group(2), m.group(3), m.group(4), m.group(5))
    for m in _JAVAC.finditer(text):
        add(m.group(1), m.group(2), 1, m.group(3), m.group(4))
    for m in _TSC.finditer(text):
        add(m.group(1), m.group(2), m.group(3), "error", f"{m.group(4)}: {m.group(5)}")
    for m in _RUST.finditer(text):
        add(m.group(3), m.group(4), m.group(5), m.group(1), m.group(2))
    if not diags:
        for m in _GO.finditer(text):
            add(m.group(1), m.group(2), m.group(3), "error", m.group(4))
    py_lines = [(m.group(1), m.group(2)) for m in _PY.finditer(text)]
    if py_lines:
        err = _PY_ERR.findall(text)
        msg = f"{err[-1][0]}: {err[-1][1]}" if err else "Python error"
        mine = [pl for pl in py_lines if os.path.basename(pl[0]) == base]
        if mine:
            add(mine[-1][0], mine[-1][1], 1, "error", msg)
    for m in _NODE.finditer(text):
        add(m.group(1), m.group(2), 1, "error", "JavaScript runtime error")
    # de-duplicate
    seen, uniq = set(), []
    for d in diags:
        key = (d["line"], d["column"], d["message"])
        if key not in seen:
            seen.add(key)
            uniq.append(d)
    return uniq[:50]


# =============================================================================
# Build / run plans
# =============================================================================
_JAVA_PKG = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.M)
_JAVA_PUBLIC_CLASS = re.compile(
    r"\bpublic\s+(?:(?:final|abstract|sealed|non-sealed)\s+)*class\s+([A-Za-z_]\w*)"
)
_JAVA_MAIN_METHOD = re.compile(
    r"\b(?:(?:public|protected|private|static|final|synchronized|strictfp)\s+)*void\s+main\s*\(\s*"
    r"(?:String(?:\s*\[\s*\]\s*[A-Za-z_]\w*|\s*\.\.\.\s*[A-Za-z_]\w*|\s+[A-Za-z_]\w*\s*\[\s*\]))?\s*\)"
)
_C_LIKE_COMMENT_OR_STR = re.compile(
    r'("(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|//[^\n]*|/\*[\s\S]*?\*/)'
)


def _strip_comments_and_strings(src: str) -> str:
    """Replace // and /*...*/ comments with spaces (preserving strings as empty quotes)
    so regex detection is not fooled by commented-out classes or main() methods."""
    def _repl(m: re.Match) -> str:
        tok = m.group(0)
        if tok.startswith('"'):
            return '""'
        if tok.startswith("'"):
            return "''"
        return "\n" * tok.count("\n") or " "

    return _C_LIKE_COMMENT_OR_STR.sub(_repl, src)


def _detect_java_main_class(src: str, stem: str = "Main") -> str:
    """Detect the fully qualified Java main class name from source code."""
    clean = _strip_comments_and_strings(src)
    pkg_m = _JAVA_PKG.search(clean)
    pkg_prefix = f"{pkg_m.group(1)}." if pkg_m else ""

    main_m = _JAVA_MAIN_METHOD.search(clean)
    if main_m:
        # Find the top-level (or enclosing) class declaration containing main_m.start()
        main_pos = main_m.start()
        depth = 0
        class_stack: List[Tuple[int, str]] = []
        active_top_class: Optional[str] = None
        i = 0
        n = len(clean)
        class_kw = re.compile(
            r"\b(?:(?:public|protected|private|final|abstract|static|sealed|non-sealed)\s+)*class\s+([A-Za-z_]\w*)"
        )
        # Scan tokens up to main_pos tracking brace depth and class declarations
        while i < main_pos:
            ch = clean[i]
            if ch == "{":
                depth += 1
                i += 1
                continue
            if ch == "}":
                depth = max(0, depth - 1)
                while class_stack and class_stack[-1][0] > depth:
                    class_stack.pop()
                if depth == 0:
                    active_top_class = None
                i += 1
                continue
            if ch in ("c", "p", "f", "a", "s", "n") and (
                i == 0 or not (clean[i - 1].isalnum() or clean[i - 1] == "_")
            ):
                cm = class_kw.match(clean, i)
                if cm:
                    cls_name = cm.group(1)
                    if depth == 0:
                        active_top_class = cls_name
                    class_stack.append((depth + 1, cls_name))
                    i = cm.end()
                    continue
            i += 1
        if active_top_class:
            return f"{pkg_prefix}{active_top_class}"
        if class_stack:
            return f"{pkg_prefix}{class_stack[0][1]}"
        # Java 21 compact / unnamed main method without explicit class wrapper
        return f"{pkg_prefix}{stem}"

    pub = _JAVA_PUBLIC_CLASS.search(clean)
    if pub:
        return f"{pkg_prefix}{pub.group(1)}"
    return f"{pkg_prefix}{stem}"


_C_GNU_CACHE: Dict[str, List[str]] = {}
_CPP_GNU_CACHE: Dict[str, List[str]] = {}


def _preferred_c_std_flags(cc: str) -> List[str]:
    """Prefer -std=gnu17 (enables M_PI, strcasecmp, etc.) with probe & safe fallback."""
    if cc in _C_GNU_CACHE:
        return _C_GNU_CACHE[cc]
    import subprocess

    flags: List[str] = []
    for std in ("gnu17", "gnu11", "gnu99"):
        try:
            r = subprocess.run(
                [cc, f"-std={std}", "-x", "c", "-fsyntax-only", "-"],
                input=b"int uai_probe;\n",
                capture_output=True,
                timeout=20,
            )
            if r.returncode == 0:
                flags = [f"-std={std}"]
                break
        except Exception:
            continue
    if not flags:
        flags = _c_std_flags(cc)
    _C_GNU_CACHE[cc] = flags
    return flags


def _preferred_cpp_std_flags(cxx: str) -> List[str]:
    """Prefer -std=gnu++20 (enables POSIX/GNU extensions) with probe & safe fallback."""
    if cxx in _CPP_GNU_CACHE:
        return _CPP_GNU_CACHE[cxx]
    import subprocess

    flags: List[str] = []
    for std in ("gnu++20", "gnu++17", "gnu++14", "gnu++11"):
        try:
            r = subprocess.run(
                [cxx, f"-std={std}", "-x", "c++", "-fsyntax-only", "-"],
                input=b"int uai_probe;\n",
                capture_output=True,
                timeout=20,
            )
            if r.returncode == 0:
                flags = [f"-std={std}"]
                break
        except Exception:
            continue
    if not flags:
        flags = _cpp_std_flags(cxx)
    _CPP_GNU_CACHE[cxx] = flags
    return flags


def _c_family_linked_siblings(
    entry_rel: str, wdir: Path, exts: List[str]
) -> List[str]:
    """Return sibling source files without main() only when entry_rel includes local headers."""
    try:
        raw_src = _read_regular_text_nofollow(wdir / entry_rel, root=wdir, max_bytes=4 * 1024 * 1024)
    except OSError:
        return []
    # Strip comments only (keep quote contents)
    no_comments = re.sub(r"//[^\n]*|/\*[\s\S]*?\*/", " ", raw_src)
    local_includes = re.findall(
        r'^\s*#\s*include\s*"([^"]+)"', no_comments, re.M
    )
    if not local_includes:
        return []
    # Exclude source files directly included via #include "foo.c" to avoid duplicate symbols
    entry_parent = posixpath.dirname(entry_rel)
    direct_src_includes = set()
    header_includes = []
    for inc in local_includes:
        inc_norm = posixpath.normpath(
            posixpath.join(entry_parent, inc) if entry_parent else inc
        )
        if os.path.splitext(inc)[1].lower() in exts:
            direct_src_includes.add(inc_norm)
            direct_src_includes.add(inc.replace("\\", "/"))
        else:
            header_includes.append(inc)
    if not header_includes:
        return []
    return [
        s
        for s in _sources(wdir, exts)
        if s != entry_rel
        and s not in direct_src_includes
        and not _has_main(wdir / s, root=wdir)
    ]


class RunPlan:
    def __init__(self):
        self.compile_cmds: List[List[str]] = []
        self.run_cmd: List[str] = []
        self.limit_memory = True
        self.interactive = True
        self.env: Dict[str, str] = {}
        self.stdin_file: Optional[Path] = None  # feed file content as stdin (SQL)
        self.pre_message = ""
        self.clean_dirs: List[str] = []
        self.build_output_paths: List[str] = []
        self.build_key_file: Optional[str] = None


def _sources(wdir: Path, exts: List[str]) -> List[str]:
    out = []
    for root, dirs, files in os.walk(wdir):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            if os.path.splitext(f)[1].lower() in exts:
                p = Path(root) / f
                if p.is_symlink() or not _contained(wdir, p):
                    continue
                out.append(
                    os.path.relpath(p, wdir).replace("\\", "/")
                )
    return sorted(out)


def build_plan(
    lang: str, entry_rel: str, wdir: Path, sql_ctx: Optional[Dict[str, Any]] = None
) -> RunPlan:
    plan = RunPlan()
    entry = str(wdir / entry_rel)
    stem = os.path.splitext(os.path.basename(entry_rel))[0]
    exe_name = (
        ".build/" + _safe_component(entry_rel) + (".exe" if os.name == "nt" else ".bin")
    )
    exe = str(wdir / exe_name)
    spec = LANGUAGES.get(lang, {})
    if lang not in LANGUAGES or not spec.get("bin"):
        raise RuntimeError(f"Language '{lang}' is not installed on this exam server.")
    if spec.get("mode") == "preview":
        raise RuntimeError(
            f"{spec['label']} is rendered in the IDE Live Preview pane rather than executed via CLI."
        )

    node_heap_mb = min(192, max(64, MEMORY_LIMIT_MB // 3))
    java_heap_mb = min(192, max(64, MEMORY_LIMIT_MB // 3))

    if lang == "python":
        plan.run_cmd = [spec["bin"], "-u", entry]
    elif lang == "c":
        others = _c_family_linked_siblings(entry_rel, wdir, [".c"])
        inc_flags = [f"-I{wdir}"]
        entry_dir = str(Path(entry).parent)
        if entry_dir != str(wdir):
            inc_flags.append(f"-I{entry_dir}")
        plan.compile_cmds = [
            [
                spec["bin"],
                *_preferred_c_std_flags(spec["bin"]),
                "-D_GNU_SOURCE",
                "-D_USE_MATH_DEFINES",
                "-O1",
                "-Wall",
                "-pipe",
                *inc_flags,
                "-o",
                exe,
                entry,
                *[str(wdir / o) for o in others],
                "-lm",
            ]
        ]
        plan.build_output_paths = [exe]
        plan.build_key_file = f"{exe}.buildkey"
        plan.run_cmd = [exe]
    elif lang == "cpp":
        others = _c_family_linked_siblings(entry_rel, wdir, [".cpp", ".cc", ".cxx"])
        inc_flags = []
        cpp_std_flags = _preferred_cpp_std_flags(spec["bin"])
        if os.path.isfile("/opt/uai_pch/bits/stdc++.h.gch") and "-std=gnu++20" in cpp_std_flags:
            inc_flags.append("-I/opt/uai_pch")
        inc_flags.append(f"-I{wdir}")
        entry_dir = str(Path(entry).parent)
        if entry_dir != str(wdir):
            inc_flags.append(f"-I{entry_dir}")
        plan.compile_cmds = [
            [
                spec["bin"],
                *cpp_std_flags,
                "-D_GNU_SOURCE",
                "-D_USE_MATH_DEFINES",
                "-O1",
                "-Wall",
                "-pipe",
                *inc_flags,
                "-o",
                exe,
                entry,
                *[str(wdir / o) for o in others],
                "-lm",
            ]
        ]
        plan.build_output_paths = [exe]
        plan.build_key_file = f"{exe}.buildkey"
        plan.run_cmd = [exe]
    elif lang == "java":
        out_dir_path = wdir / ".build" / "java" / _safe_component(entry_rel)
        _unlink_symlink_parents(wdir, f".build/java/{_safe_component(entry_rel)}")
        if out_dir_path.is_symlink():
            out_dir_path.unlink(missing_ok=True)
        out_dir_path.mkdir(mode=0o700, parents=True, exist_ok=True)
        out_dir = str(out_dir_path)
        entry_parent = str(Path(entry).parent)
        sourcepath = (
            f"{wdir}{os.pathsep}{entry_parent}"
            if entry_parent != str(wdir)
            else str(wdir)
        )
        # Compile only entry with -sourcepath so javac compiles referenced helpers
        # without failing on unrelated/broken sibling scratch .java files.
        plan.compile_cmds = [
            [
                spec["bin"],
                f"-J-Xmx{java_heap_mb}m",
                "-J-Xss8m",
                "-J-XX:TieredStopAtLevel=1",
                "-encoding",
                "UTF-8",
                "-sourcepath",
                sourcepath,
                "-d",
                out_dir,
                entry,
            ]
        ]
        src = _read_regular_text_nofollow(Path(entry), root=wdir, max_bytes=4 * 1024 * 1024)
        main_cls = _detect_java_main_class(src, stem)
        java_bin = _sibling_binary(spec["bin"], "java") or "java"
        plan.clean_dirs = [out_dir]
        plan.build_output_paths = [os.path.join(out_dir, *main_cls.split(".")) + ".class"]
        plan.build_key_file = os.path.join(out_dir, ".buildkey")
        plan.run_cmd = [
            java_bin,
            "-Djava.awt.headless=true",
            f"-Xmx{java_heap_mb}m",
            "-Xss8m",
            "-XX:+UseSerialGC",
            "-XX:TieredStopAtLevel=1",
            "-cp",
            out_dir,
            main_cls,
        ]
        plan.limit_memory = False
    elif lang == "javascript":
        plan.run_cmd = [spec["bin"], f"--max-old-space-size={node_heap_mb}", entry]
        plan.limit_memory = False
    elif lang == "typescript":
        ts_safe_comp = _safe_component(os.path.splitext(entry_rel)[0] or "entry")
        ts_out_path = wdir / ".build" / "ts" / ts_safe_comp
        _unlink_symlink_parents(wdir, f".build/ts/{ts_safe_comp}")
        if ts_out_path.is_symlink():
            ts_out_path.unlink(missing_ok=True)
        ts_out_path.mkdir(mode=0o700, parents=True, exist_ok=True)
        out_dir = str(ts_out_path)
        cmd = [
            spec["bin"],
            "--outDir",
            out_dir,
            "--rootDir",
            str(wdir),
            "--target",
            "es2020",
            "--module",
            "commonjs",
            "--skipLibCheck",
            "--pretty",
            "false",
        ]
        if TS_TYPE_ROOTS:
            cmd += ["--typeRoots", TS_TYPE_ROOTS, "--types", "node"]
        plan.compile_cmds = [cmd + [entry]]
        node_bin = LANGUAGES["javascript"]["bin"] or shutil.which("node") or shutil.which("nodejs")
        if not node_bin:
            raise RuntimeError("Node.js runtime not installed.")
        cand_js = os.path.join(out_dir, os.path.splitext(entry_rel)[0] + ".js")
        plan.clean_dirs = [out_dir]
        plan.build_output_paths = [cand_js]
        plan.build_key_file = os.path.join(out_dir, ".buildkey")
        plan.run_cmd = [
            node_bin,
            f"--max-old-space-size={node_heap_mb}",
            cand_js,
        ]
        plan.limit_memory = False
    elif lang == "go":
        if IS_POSIX:
            plan.env.setdefault("GOMAXPROCS", "2")
            plan.env.setdefault("GOMEMLIMIT", "256MiB")
        plan.compile_cmds = [[spec["bin"], "build", "-o", exe, entry]]
        plan.build_output_paths = [exe]
        plan.build_key_file = f"{exe}.buildkey"
        plan.run_cmd = [exe]
        plan.limit_memory = False
    elif lang == "rust":
        plan.compile_cmds = [[spec["bin"], "-C", "opt-level=0", "-C", "debuginfo=0", "--edition", "2021", "-o", exe, entry]]
        plan.build_output_paths = [exe]
        plan.build_key_file = f"{exe}.buildkey"
        plan.run_cmd = [exe]
        plan.limit_memory = False
    elif lang == "php":
        plan.run_cmd = [spec["bin"], "-d", f"memory_limit={MEMORY_LIMIT_MB}M", entry]
    elif lang == "ruby":
        plan.run_cmd = [spec["bin"], entry]
    elif lang == "r":
        plan.run_cmd = [spec["bin"], "--vanilla", entry]
        plan.limit_memory = False
    elif lang == "bash":
        plan.run_cmd = [
            spec["bin"],
            "--",
            _posix_rel(entry_rel),
        ]  # cwd is the workspace; avoids C:\\ paths in bash and option injection
    elif lang == "sql":
        if not sql_ctx:
            raise RuntimeError("SQL engine context missing")
        plan.run_cmd = sql_ctx["cmd"]
        plan.env.update(sql_ctx.get("env", {}))
        plan.stdin_file = Path(entry)
        plan.interactive = False
        plan.limit_memory = False
        plan.pre_message = sql_ctx.get("banner", "")
    return plan


def _has_main(path: Path, root: Optional[Path] = None) -> bool:
    try:
        src = _strip_comments_and_strings(
            _read_regular_text_nofollow(path, root=root, max_bytes=4 * 1024 * 1024)
        )
        return bool(
            re.search(
                r"\b(?:int|void|auto|signed\s+int)\s+main\s*\(",
                src,
            )
        )
    except OSError:
        return False


def _compute_build_signature(wdir: Path, compile_cmds: List[List[str]]) -> str:
    """Compute a SHA-256 fingerprint of compile commands and workspace source files."""
    h = hashlib.sha256()
    h.update(json.dumps(compile_cmds, separators=(",", ":")).encode("utf-8"))
    source_paths: List[Tuple[str, Path]] = []
    for root, dirs, fnames in os.walk(wdir):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for fname in sorted(fnames):
            p = Path(root) / fname
            if p.is_symlink() or not _contained(wdir, p):
                continue
            rel = os.path.relpath(p, wdir).replace("\\", "/")
            source_paths.append((rel, p))
    source_paths.sort(key=lambda item: item[0])
    for rel, p in source_paths:
        h.update(rel.encode("utf-8"))
        h.update(b"\x00")
        try:
            h.update(_read_regular_bytes_nofollow(p, root=wdir, max_bytes=8 * 1024 * 1024))
        except OSError:
            try:
                st = os.lstat(p)
                h.update(f"size:{st.st_size}:mtime:{int(st.st_mtime_ns)}".encode("utf-8"))
            except OSError:
                pass
        h.update(b"\x00")
    return h.hexdigest()


def _build_cache_hit(wdir: Path, plan: RunPlan, sig: str) -> bool:
    if not plan.build_key_file or not plan.build_output_paths:
        return False
    kf = Path(plan.build_key_file)
    if kf.is_symlink() or not _contained(wdir, kf) or not kf.is_file():
        return False
    try:
        if kf.read_text(encoding="utf-8").strip() != sig:
            return False
    except OSError:
        return False
    for out_p_str in plan.build_output_paths:
        op = Path(out_p_str)
        if op.is_symlink() or not _contained(wdir, op) or not op.is_file():
            return False
    return True


def _prepare_build_dirs(
    wdir: Path, plan: RunPlan, uid: Optional[int], clean_outputs: bool
) -> None:
    if clean_outputs:
        if plan.build_key_file:
            try:
                Path(plan.build_key_file).unlink(missing_ok=True)
            except OSError:
                pass
        for d_str in plan.clean_dirs:
            dp = Path(d_str)
            if _contained(wdir, dp) and not dp.is_symlink():
                shutil.rmtree(dp, ignore_errors=True)
                dp.mkdir(parents=True, exist_ok=True)
    if uid is not None and hasattr(os, "chown"):
        bdir = wdir / ".build"
        if bdir.exists():
            for root, dirs, fnames in os.walk(bdir):
                for name in dirs + fnames:
                    p = os.path.join(root, name)
                    try:
                        if os.lstat(p).st_uid != uid:
                            os.lchown(p, uid, uid)
                    except OSError:
                        pass


_compile_locks_by_loop: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Dict[int, asyncio.Lock]]" = weakref.WeakKeyDictionary()


def _compile_lock_for(wdir: Path, entry_rel: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    bucket = _compile_locks_by_loop.get(loop)
    if bucket is None:
        bucket = {}
        _compile_locks_by_loop[loop] = bucket
    stripe = hash((str(wdir), entry_rel)) % 512
    lk = bucket.get(stripe)
    if lk is None:
        lk = asyncio.Lock()
        bucket[stripe] = lk
    return lk


async def compile_plan(
    plan: RunPlan,
    wdir: Path,
    uid: Optional[int],
    entry_rel: str,
    candidate_key: Optional[Tuple[str, str]] = None,
    cleanup_uid: bool = True,
) -> Optional[Dict[str, Any]]:
    """Returns an error result dict if compilation failed, else None."""
    import logging

    logger = logging.getLogger("polyglot_sandbox")
    async with _compile_lock_for(wdir, entry_rel):
        sig = await asyncio.to_thread(_compute_build_signature, wdir, plan.compile_cmds)
        if await asyncio.to_thread(_build_cache_hit, wdir, plan, sig):
            logger.debug(f"[COMPILE CACHE HIT] Skipping unchanged build for {entry_rel}")
            return None

        async with _compile_sem():
            # Re-check cache after acquiring compile semaphore in case a concurrent run built it
            if await asyncio.to_thread(_build_cache_hit, wdir, plan, sig):
                logger.debug(f"[COMPILE CACHE HIT] Reused recent build for {entry_rel}")
                return None

            await asyncio.to_thread(_prepare_build_dirs, wdir, plan, uid, True)
            env = _sandbox_env(wdir, plan.env)

            for idx, cmd in enumerate(plan.compile_cmds, 1):
                cmd_str = " ".join(cmd[:3]) + "..." if len(cmd) > 3 else " ".join(cmd)
                logger.info(f"[COMPILE CMD {idx}/{len(plan.compile_cmds)}] {cmd_str}")
                logger.debug(f"[COMPILE CMD {idx}] Full command: {cmd}")

                compile_start = time.monotonic()
                res = await _run_capture(
                    cmd,
                    wdir,
                    env,
                    "",
                    COMPILE_TIMEOUT_SECONDS,
                    uid,
                    int(COMPILE_TIMEOUT_SECONDS) + 5,
                    plan.limit_memory,
                    candidate_key=candidate_key,
                    cleanup_uid=cleanup_uid,
                )
                compile_duration = time.monotonic() - compile_start

                logger.info(
                    f"[COMPILE CMD {idx}] Completed in {compile_duration:.3f}s, Exit code: {res['exit_code']}"
                )

                if res["exit_code"] != 0:
                    if plan.build_key_file:
                        try:
                            Path(plan.build_key_file).unlink(missing_ok=True)
                        except OSError:
                            pass
                    text = (
                        (res["stdout"] + "\n" + res["stderr"])
                        .replace(str(wdir) + os.sep, "")
                        .replace(str(wdir) + "/", "")
                    )
                    logger.error(
                        f"[COMPILE FAIL {idx}] Exit code: {res['exit_code']}, Output length: {len(text)}"
                    )
                    logger.error(f"[COMPILE OUTPUT {idx}] {text[:1000]}")
                    return {
                        "success": False,
                        "compiled": False,
                        "phase": "compile",
                        "stdout": "",
                        "stderr": text.strip(),
                        "exit_code": res["exit_code"],
                        "duration": res["duration"],
                        "timed_out": res.get("timed_out", False),
                        "truncated": res.get("truncated", False),
                        "diagnostics": parse_diagnostics(text, entry_rel),
                        "is_compile_error": True,
                    }

            logger.info(
                f"[COMPILE] All {len(plan.compile_cmds)} compilation commands succeeded"
            )

            def _finalize_build() -> None:
                # Make compiled binaries executable (only regular files inside wdir; never follow symlinks)
                if plan.run_cmd:
                    bin_path = Path(plan.run_cmd[0])
                    if (
                        not bin_path.is_symlink()
                        and _contained(wdir, bin_path)
                        and bin_path.is_file()
                    ):
                        try:
                            import stat

                            rel_parts = os.path.relpath(
                                os.path.realpath(bin_path), os.path.realpath(wdir)
                            ).split(os.sep)
                            cur = wdir
                            has_sym = False
                            for part in rel_parts:
                                cur = cur / part
                                if cur.is_symlink():
                                    has_sym = True
                                    break
                            if not has_sym:
                                if IS_POSIX and hasattr(os, "O_NOFOLLOW"):
                                    rel_bin = Path(os.path.relpath(bin_path, wdir)).parts
                                    dfd = _open_rel_dir_fd(wdir, rel_bin[:-1], create=False)
                                    try:
                                        fd = os.open(rel_bin[-1], os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dfd)
                                    finally:
                                        if dfd is not None:
                                            os.close(dfd)
                                    try:
                                        st = os.fstat(fd)
                                        if stat.S_ISREG(st.st_mode):
                                            os.fchmod(
                                                fd,
                                                st.st_mode
                                                | stat.S_IXUSR
                                                | stat.S_IXGRP
                                                | stat.S_IXOTH,
                                            )
                                    finally:
                                        os.close(fd)
                                else:
                                    os.chmod(
                                        str(bin_path),
                                        os.stat(str(bin_path)).st_mode
                                        | stat.S_IXUSR
                                        | stat.S_IXGRP
                                        | stat.S_IXOTH,
                                    )
                        except OSError as e:
                            logger.warning(f"[COMPILE] Could not chmod {plan.run_cmd[0]}: {e}")

                if plan.build_key_file:
                    try:
                        kf = Path(plan.build_key_file)
                        rel_kf = str(kf.relative_to(wdir)).replace("\\", "/")
                        _unlink_symlink_parents(wdir, rel_kf)
                        if _contained(wdir, kf) and not kf.is_symlink():
                            kf.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                            _write_regular_bytes_nofollow(kf, sig.encode("utf-8"), root=wdir)
                            lchown_fn = getattr(os, "lchown", None) or getattr(os, "chown", None)
                            if uid is not None and lchown_fn is not None:
                                lchown_fn(kf, uid, uid)
                    except (OSError, ValueError):
                        pass

            await asyncio.to_thread(_finalize_build)
    return None


def _scrub(text: str, wdir: Path) -> str:
    return (
        text.replace(str(wdir) + os.sep, "")
        .replace(str(wdir) + "/", "")
        .replace(str(wdir), ".")
    )


# =============================================================================
# Public API — batch execution
# =============================================================================
async def execute(
    slot_id: str,
    roll: str,
    files: List[Dict[str, Any]],
    entry_file: str,
    stdin_data: str = "",
    sql_ctx_factory: Optional[Callable[[Path], Dict[str, Any]]] = None,
    timeout: Optional[float] = None,
    extra_env: Optional[Dict[str, str]] = None,
    cleanup_uid: bool = True,
    include_banner: bool = True,
) -> Dict[str, Any]:
    import logging

    logger = logging.getLogger("polyglot_sandbox")

    exec_id = f"{slot_id[:8]}/{roll}/{entry_file}"
    logger.info(f"[EXECUTE START] {exec_id}")
    start_time = time.monotonic()

    try:
        entry_rel = safe_rel_path(entry_file)
    except ValueError as exc:
        logger.error(f"[EXECUTE ERROR] {exec_id} - Invalid path: {exc}")
        return {
            "success": False,
            "stdout": "",
            "stderr": str(exc),
            "exit_code": -1,
            "diagnostics": [],
        }

    lang = detect_language(entry_rel)
    logger.info(f"[EXECUTE] {exec_id} - Detected language: {lang}")

    if lang == "unknown":
        logger.error(
            f"[EXECUTE ERROR] {exec_id} - Unknown language for file: {entry_rel}"
        )
        return {
            "success": False,
            "stdout": "",
            "stderr": f"'{entry_rel}' is not a runnable source file.",
            "exit_code": -1,
            "diagnostics": [],
        }

    pre_detected_gpu = bool(HAS_GPU) and _uses_gpu_ml_frameworks(lang, files=files)

    # Prepare workspace, build plan, and compile BEFORE acquiring _sem()
    # so queued C/C++/Java/Rust compilations do not starve fast Python/JS/SQL runs.
    logger.info(f"[EXECUTE] {exec_id} - Preparing workspace...")
    workspace_start = time.monotonic()
    wdir, uid = await asyncio.to_thread(prepare_workspace, slot_id, roll, files)
    workspace_duration = time.monotonic() - workspace_start
    logger.info(
        f"[EXECUTE] {exec_id} - Workspace prepared in {workspace_duration:.3f}s, uid={uid}"
    )

    if not (wdir / entry_rel).exists():
        logger.error(
            f"[EXECUTE ERROR] {exec_id} - Entry file not found: {entry_rel}"
        )
        return {
            "success": False,
            "stdout": "",
            "stderr": f"Entry file '{entry_rel}' not found.",
            "exit_code": -1,
            "diagnostics": [],
        }

    try:
        logger.info(f"[EXECUTE] {exec_id} - Building execution plan...")
        sql_ctx = (
            await asyncio.to_thread(sql_ctx_factory, wdir)
            if (lang == "sql" and sql_ctx_factory)
            else None
        )
        plan = await asyncio.to_thread(build_plan, lang, entry_rel, wdir, sql_ctx)
        logger.info(
            f"[EXECUTE] {exec_id} - Execution plan: compile_cmds={len(plan.compile_cmds)}, run_cmd={plan.run_cmd[0] if plan.run_cmd else 'none'}"
        )
    except Exception as exc:
        logger.error(
            f"[EXECUTE ERROR] {exec_id} - Failed to build plan: {exc}",
            exc_info=True,
        )
        return {
            "success": False,
            "stdout": "",
            "stderr": f"[SYSTEM] {exc}",
            "exit_code": -1,
            "diagnostics": [],
        }

    if extra_env:
        plan.env = {**extra_env, **plan.env}
        logger.debug(
            f"[EXECUTE] {exec_id} - Extra env vars: {list(extra_env.keys())}"
        )

    # Compilation phase (bounded by _compile_sem inside compile_plan)
    if plan.compile_cmds:
        logger.info(
            f"[COMPILE START] {exec_id} - {len(plan.compile_cmds)} command(s)"
        )
        compile_start = time.monotonic()
        err = await compile_plan(
            plan,
            wdir,
            uid,
            entry_rel,
            candidate_key=(slot_id, roll),
            cleanup_uid=cleanup_uid,
        )
        compile_duration = time.monotonic() - compile_start

        if err:
            logger.error(
                f"[COMPILE FAILED] {exec_id} - Duration: {compile_duration:.3f}s, Exit code: {err['exit_code']}"
            )
            logger.error(f"[COMPILE STDERR] {exec_id} - {err['stderr'][:500]}")
            err["language"] = lang
            return err
        else:
            logger.info(
                f"[COMPILE SUCCESS] {exec_id} - Duration: {compile_duration:.3f}s"
            )
    else:
        logger.info(f"[EXECUTE] {exec_id} - No compilation required for {lang}")

    # Execution phase
    stdin_text = normalize_stdin(stdin_data or "")
    if plan.stdin_file is not None:
        stdin_text = normalize_stdin(
            await asyncio.to_thread(_read_regular_text_nofollow, plan.stdin_file)
        )
        if lang == "sql":
            try:
                from sql_engines import sanitize_sql_script

                stdin_text = sanitize_sql_script(stdin_text)
            except ValueError as sql_err:
                return {
                    "success": False,
                    "phase": "compile",
                    "language": lang,
                    "compiled": False,
                    "exit_code": 1,
                    "stdout": "",
                    "stderr": str(sql_err),
                    "duration": 0.0,
                    "duration_ms": 0,
                    "timed_out": False,
                    "truncated": False,
                    "diagnostics": [],
                    "artifacts": [],
                    "error_kind": "SECURITY_POLICY",
                }
        logger.info(
            f"[EXECUTE] {exec_id} - Using stdin from file: {plan.stdin_file.name}, size={len(stdin_text)} bytes"
        )

    use_gpu = bool(HAS_GPU) and (
        pre_detected_gpu or await asyncio.to_thread(_uses_gpu_ml_frameworks, lang, wdir)
    )
    limit = timeout or EXECUTION_TIMEOUT_SECONDS
    logger.info(
        f"[RUN START] {exec_id} - Timeout: {limit}s, Memory limit: {plan.limit_memory}, GPU: {use_gpu}"
    )
    run_start = time.monotonic()

    try:
        async def _run_proc():
            async with _sem():
                return await _run_capture(
                    plan.run_cmd,
                    wdir,
                    _sandbox_env(wdir, plan.env, gpu_mode=use_gpu),
                    stdin_text,
                    limit,
                    uid,
                    int(limit) + 1,
                    plan.limit_memory,
                    candidate_key=(slot_id, roll),
                    cleanup_uid=cleanup_uid,
                    gpu_mode=use_gpu,
                )

        # Consistent lock ordering: always _gpu_sem (if needed) -> _sem (inside _run_proc)
        if use_gpu:
            async with _gpu_sem():
                res = await _run_proc()
        else:
            res = await _run_proc()
        run_duration = time.monotonic() - run_start

        logger.info(
            f"[RUN END] {exec_id} - Duration: {run_duration:.3f}s, Exit code: {res['exit_code']}, Timed out: {res['timed_out']}, Truncated: {res['truncated']}"
        )

        if res["exit_code"] != 0:
            logger.warning(
                f"[RUN FAILED] {exec_id} - Exit code: {res['exit_code']}"
            )
            if res["stderr"]:
                logger.warning(f"[RUN STDERR] {exec_id} - {res['stderr'][:500]}")

        if res["timed_out"]:
            logger.error(f"[RUN TIMEOUT] {exec_id} - Exceeded {limit}s limit")

    except Exception as exc:
        run_duration = time.monotonic() - run_start
        logger.error(
            f"[RUN EXCEPTION] {exec_id} - After {run_duration:.3f}s: {exc}",
            exc_info=True,
        )
        raise

    stdout = _scrub(res["stdout"], wdir)
    stderr = _scrub(res["stderr"], wdir)
    if include_banner and plan.pre_message:
        stdout = plan.pre_message + "\n" + stdout

    total_duration = time.monotonic() - start_time
    logger.info(
        f"[EXECUTE END] {exec_id} - Total duration: {total_duration:.3f}s, Success: {res['exit_code'] == 0 and not res['timed_out']}"
    )

    return {
        "success": res["exit_code"] == 0 and not res['timed_out'],
        "phase": "run",
        "language": lang,
        "stdout": stdout,
        "stderr": stderr,
        "pre_message": plan.pre_message,
        "exit_code": res["exit_code"],
        "duration": res["duration"],
        "timed_out": res["timed_out"],
        "truncated": res["truncated"],
        "diagnostics": parse_diagnostics(stderr, entry_rel),
    }


# =============================================================================
# Public API — interactive terminal session over WebSocket
# =============================================================================
async def interactive_session(
    websocket,
    slot_id: str,
    roll: str,
    files: List[Dict[str, Any]],
    entry_file: str,
    sql_ctx_factory: Optional[Callable[[Path], Dict[str, Any]]] = None,
    cols: int = 120,
    rows: int = 30,
    on_finish: Optional[Callable[[Dict[str, Any]], None]] = None,
    extra_env: Optional[Dict[str, str]] = None,
) -> None:
    send = websocket.send_json
    try:
        entry_rel = safe_rel_path(entry_file)
    except ValueError as exc:
        await send({"type": "error", "data": str(exc)})
        return
    lang = detect_language(entry_rel)
    if lang == "unknown":
        await send(
            {"type": "error", "data": f"'{entry_rel}' is not a runnable source file."}
        )
        return

    async with _interactive_sem():
        wdir, uid = await asyncio.to_thread(prepare_workspace, slot_id, roll, files)
        if not (wdir / entry_rel).exists():
            await send(
                {"type": "error", "data": f"Entry file '{entry_rel}' not found."}
            )
            return
        try:
            sql_ctx = (
                await asyncio.to_thread(sql_ctx_factory, wdir)
                if (lang == "sql" and sql_ctx_factory)
                else None
            )
            plan = await asyncio.to_thread(build_plan, lang, entry_rel, wdir, sql_ctx)
        except Exception as exc:
            await send({"type": "error", "data": f"[SYSTEM] {exc}"})
            return
        if extra_env:
            plan.env = {**extra_env, **plan.env}

        if plan.compile_cmds:
            await send(
                {
                    "type": "status",
                    "data": f"Compiling {entry_rel} ({LANGUAGES[lang]['label']})...",
                }
            )
            compile_task = asyncio.create_task(
                compile_plan(
                    plan,
                    wdir,
                    uid,
                    entry_rel,
                    candidate_key=(slot_id, roll),
                    cleanup_uid=True,
                )
            )
            aborted = False

            async def _watch_compile_kill() -> bool:
                try:
                    while not compile_task.done():
                        try:
                            msg = await websocket.receive_json()
                        except Exception:
                            return True
                        if isinstance(msg, dict) and msg.get("type") == "kill":
                            return True
                except asyncio.CancelledError:
                    return False
                return False

            watch_task = asyncio.create_task(_watch_compile_kill())
            try:
                done, _ = await asyncio.wait(
                    {compile_task, watch_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if watch_task in done and watch_task.result():
                    aborted = True
                    await asyncio.to_thread(terminate_candidate_sessions, slot_id, roll)
                    compile_task.cancel()
                    try:
                        await compile_task
                    except BaseException:
                        pass
                else:
                    err = compile_task.result()
            finally:
                if not watch_task.done():
                    watch_task.cancel()
                    try:
                        await watch_task
                    except BaseException:
                        pass
            if aborted:
                try:
                    await send({"type": "error", "data": "Compilation interrupted (^C)."})
                except Exception:
                    pass
                if on_finish:
                    on_finish({"phase": "compile", "exit_code": 130, "language": lang})
                return
        else:
            err = None
        if err:
            await send(
                {
                    "type": "compile_error",
                    "stderr": err["stderr"],
                    "diagnostics": err["diagnostics"],
                }
            )
            if on_finish:
                on_finish(
                    {
                        "phase": "compile",
                        "exit_code": err["exit_code"],
                        "language": lang,
                    }
                )
            return

        if lang == "sql" and plan.stdin_file is not None:
            try:
                from sql_engines import sanitize_sql_script

                raw_sql = normalize_stdin(
                    await asyncio.to_thread(_read_regular_text_nofollow, plan.stdin_file)
                )
                sanitize_sql_script(raw_sql)
            except ValueError as sql_err:
                await send({"type": "error", "data": str(sql_err)})
                if on_finish:
                    on_finish({"phase": "run", "exit_code": 1, "language": lang})
                return

        use_gpu = bool(HAS_GPU) and _uses_gpu_ml_frameworks(lang, wdir)
        env = _sandbox_env(wdir, plan.env, gpu_mode=use_gpu)
        await send(
            {
                "type": "started",
                "language": lang,
                "entry_file": entry_rel,
                "pty": bool(plan.interactive and IS_POSIX),
                "interactive": plan.interactive,
            }
        )
        if plan.pre_message:
            await send(
                {
                    "type": "stdout",
                    "data": plan.pre_message.replace("\n", "\r\n") + "\r\n",
                }
            )

        async def _launch_interactive():
            if not plan.interactive or not IS_POSIX:
                await _pipe_session(
                    websocket,
                    plan,
                    wdir,
                    env,
                    uid,
                    entry_rel,
                    lang,
                    on_finish,
                    slot_id=slot_id,
                    roll=roll,
                    gpu_mode=use_gpu,
                )
                return
            await _pty_session(
                websocket,
                plan,
                wdir,
                env,
                uid,
                entry_rel,
                lang,
                cols,
                rows,
                on_finish,
                slot_id=slot_id,
                roll=roll,
                gpu_mode=use_gpu,
            )

        if use_gpu:
            async with _gpu_sem():
                await _launch_interactive()
        else:
            await _launch_interactive()


async def _pipe_session(
    websocket,
    plan,
    wdir,
    env,
    uid,
    entry_rel,
    lang,
    on_finish,
    slot_id: str = "",
    roll: str = "",
    gpu_mode: bool = False,
):
    send = websocket.send_json
    start = time.monotonic()
    last_activity = time.monotonic()
    idle_timed_out = False
    job_token = uuid.uuid4().hex
    proc_env = dict(env)
    proc_env["UAI_SANDBOX_JOB"] = job_token
    kwargs: Dict[str, Any] = {}
    if os.name == "nt":
        import subprocess

        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    timeout = (
        INTERACTIVE_TIMEOUT_SECONDS
        if plan.interactive
        else EXECUTION_TIMEOUT_SECONDS * 3
    )
    try:
        proc = await asyncio.create_subprocess_exec(
            *plan.run_cmd,
            cwd=str(wdir),
            env=proc_env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            preexec_fn=_make_preexec(uid, INTERACTIVE_CPU_SECONDS, plan.limit_memory, gpu_mode=gpu_mode),
            **kwargs,
        )
        if slot_id and roll:
            register_active_process(slot_id, roll, proc)
    except Exception as exc:
        await send(
            {
                "type": "error",
                "data": f"Cannot start program ({plan.run_cmd[0]}): {exc}",
            }
        )
        return
    sent = 0
    stderr_acc = []

    async def pump(stream, kind):
        nonlocal sent, last_activity
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        while True:
            chunk = await stream.read(4096)
            if not chunk:
                break
            last_activity = time.monotonic()
            sent += len(chunk)
            text = _scrub(decoder.decode(chunk), wdir)
            if kind == "stderr":
                stderr_acc.append(text)
            try:
                await send(
                    {
                        "type": kind,
                        "data": text.replace("\r\n", "\n").replace("\n", "\r\n"),
                    }
                )
                if sent > MAX_OUTPUT_BYTES:
                    await send(
                        {
                            "type": "stderr",
                            "data": "\r\n[OUTPUT LIMIT] Output truncated.\r\n",
                        }
                    )
                    await asyncio.to_thread(kill_tree, proc)
                    break
            except Exception:
                await asyncio.to_thread(kill_tree, proc)
                break

    async def stdin_loop():
        nonlocal last_activity
        if plan.stdin_file is not None:
            try:
                if lang == "sql":
                    from sql_engines import sanitize_sql_script

                    sql_txt = normalize_stdin(
                        await asyncio.to_thread(_read_regular_text_nofollow, plan.stdin_file)
                    )
                    proc.stdin.write(sanitize_sql_script(sql_txt).encode("utf-8"))
                else:
                    proc.stdin.write(await asyncio.to_thread(_read_regular_bytes_nofollow, plan.stdin_file))
                await proc.stdin.drain()
            except ValueError as sql_err:
                try:
                    await send({"type": "stderr", "data": f"{sql_err}\r\n"})
                except Exception:
                    pass
                await asyncio.to_thread(kill_tree, proc)
            except Exception:
                pass
            finally:
                try:
                    proc.stdin.close()
                except Exception:
                    pass
        while proc.returncode is None:
            try:
                msg = await websocket.receive_json()
            except Exception:
                await asyncio.to_thread(kill_tree, proc)
                return
            last_activity = time.monotonic()
            mtype = msg.get("type")
            if mtype == "stdin" and plan.stdin_file is None:
                data = normalize_stdin(str(msg.get("data", ""))[:65536])
                if lang == "sql":
                    try:
                        from sql_engines import sanitize_sql_script

                        sanitize_sql_script(data)
                    except ValueError as sql_err:
                        try:
                            await send({"type": "stderr", "data": f"{sql_err}\r\n"})
                        except Exception:
                            pass
                        await asyncio.to_thread(kill_tree, proc)
                        return
                try:
                    proc.stdin.write(data.encode("utf-8"))
                    await proc.stdin.drain()
                except Exception:
                    pass
            elif mtype == "eof" and plan.stdin_file is None:
                try:
                    proc.stdin.write_eof()
                except Exception:
                    try:
                        proc.stdin.close()
                    except Exception:
                        pass
            elif mtype == "kill":
                await asyncio.to_thread(kill_tree, proc)
                return

    async def idle_checker():
        nonlocal idle_timed_out
        while proc.returncode is None:
            await asyncio.sleep(1.0)
            if time.monotonic() - last_activity > INTERACTIVE_IDLE_SECONDS:
                idle_timed_out = True
                try:
                    await send(
                        {
                            "type": "stderr",
                            "data": f"\r\n[IDLE TIMEOUT] Session closed after {int(INTERACTIVE_IDLE_SECONDS)}s of inactivity.\r\n",
                        }
                    )
                except Exception:
                    pass
                await asyncio.to_thread(kill_tree, proc)
                break

    stdin_task = asyncio.create_task(stdin_loop())
    idle_task = asyncio.create_task(idle_checker())
    timed_out = False
    try:
        await asyncio.wait_for(
            asyncio.gather(
                pump(proc.stdout, "stdout"), pump(proc.stderr, "stderr"), proc.wait()
            ),
            timeout=timeout,
        )
    except asyncio.TimeoutError:
        timed_out = True
        await asyncio.to_thread(kill_tree, proc)
        await send(
            {
                "type": "stderr",
                "data": f"\r\n[TIMEOUT] Session exceeded {timeout:g}s and was terminated.\r\n",
            }
        )
    finally:
        stdin_task.cancel()
        idle_task.cancel()
        for t in (stdin_task, idle_task):
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        if slot_id and roll:
            unregister_active_process(slot_id, roll, proc)
        if proc.returncode is None:
            await asyncio.to_thread(kill_tree, proc)
        if IS_POSIX:
            await asyncio.to_thread(_kill_proc_by_env_token, job_token, exclude_pid=getattr(proc, "pid", None))
        if uid is not None and not (slot_id and roll and has_active_processes(slot_id, roll)):
            await asyncio.to_thread(kill_uid, uid, exclude_pid=getattr(proc, "pid", None))
    try:
        await asyncio.wait_for(proc.wait(), timeout=3)
    except asyncio.TimeoutError:
        pass
    code = (
        124
        if (timed_out or idle_timed_out)
        else (proc.returncode if proc.returncode is not None else -1)
    )
    diags = parse_diagnostics("".join(stderr_acc), entry_rel)
    try:
        await send(
            {
                "type": "exit",
                "exit_code": code,
                "duration": round(time.monotonic() - start, 3),
                "diagnostics": diags,
            }
        )
    except Exception:
        pass
    if on_finish:
        on_finish(
            {
                "phase": "run",
                "exit_code": code,
                "language": lang,
                "timed_out": (timed_out or idle_timed_out),
            }
        )


async def _pty_session(
    websocket,
    plan,
    wdir,
    env,
    uid,
    entry_rel,
    lang,
    cols,
    rows,
    on_finish,
    slot_id: str = "",
    roll: str = "",
    gpu_mode: bool = False,
):
    import subprocess

    send = websocket.send_json
    loop = asyncio.get_running_loop()
    master, slave = pty.openpty()
    try:
        fcntl.ioctl(
            slave,
            termios.TIOCSWINSZ,
            struct.pack("HHHH", max(5, rows), max(20, cols), 0, 0),
        )
    except OSError:
        pass
    job_token = uuid.uuid4().hex
    proc_env = dict(env)
    proc_env["UAI_SANDBOX_JOB"] = job_token
    start = time.monotonic()
    last_activity = time.monotonic()
    idle_timed_out = False
    try:
        def _spawn_pty_child():
            return subprocess.Popen(
                plan.run_cmd,
                cwd=str(wdir),
                env=proc_env,
                stdin=slave,
                stdout=slave,
                stderr=slave,
                close_fds=True,
                preexec_fn=_make_preexec(
                    uid, INTERACTIVE_CPU_SECONDS, plan.limit_memory, controlling_tty=True, gpu_mode=gpu_mode
                ),
            )

        proc = await asyncio.to_thread(_spawn_pty_child)
        if slot_id and roll:
            register_active_process(slot_id, roll, proc)
    except Exception as exc:
        os.close(master)
        os.close(slave)
        await send({"type": "error", "data": f"Cannot start program: {exc}"})
        return
    os.close(slave)
    os.set_blocking(master, False)

    out_q: asyncio.Queue = asyncio.Queue(maxsize=32)
    eof_event = asyncio.Event()
    _OUTPUT_LIMIT_SENTINEL = object()
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    total = 0
    total_read = 0
    reading_paused = False
    captured: List[str] = []

    def _force_put(item: Any) -> None:
        while True:
            try:
                out_q.put_nowait(item)
                return
            except asyncio.QueueFull:
                try:
                    out_q.get_nowait()
                except asyncio.QueueEmpty:
                    return

    def on_readable():
        nonlocal reading_paused, total_read, last_activity
        if out_q.full():
            try:
                loop.remove_reader(master)
                reading_paused = True
            except Exception:
                pass
            return
        try:
            data = os.read(master, 16384)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:
            try:
                loop.remove_reader(master)
            except Exception:
                pass
            _force_put(None)
            return
        last_activity = time.monotonic()
        total_read += len(data)
        if total_read > MAX_OUTPUT_BYTES:
            try:
                loop.remove_reader(master)
            except Exception:
                pass
            loop.run_in_executor(None, kill_tree, proc)
            _force_put(_OUTPUT_LIMIT_SENTINEL)
            _force_put(None)
            return
        try:
            out_q.put_nowait(data)
        except asyncio.QueueFull:
            try:
                loop.remove_reader(master)
                reading_paused = True
            except Exception:
                pass

    loop.add_reader(master, on_readable)

    async def writer():
        nonlocal total, reading_paused
        limit_notified = False
        while True:
            data = await out_q.get()
            if data is None:
                eof_event.set()
                return
            if data is _OUTPUT_LIMIT_SENTINEL:
                if not limit_notified:
                    limit_notified = True
                    try:
                        await send(
                            {
                                "type": "stderr",
                                "data": "\r\n[OUTPUT LIMIT] Output truncated.\r\n",
                            }
                        )
                    except Exception:
                        pass
                continue
            if reading_paused and out_q.qsize() < 16:
                try:
                    loop.add_reader(master, on_readable)
                    reading_paused = False
                except Exception:
                    pass
            total += len(data)
            text = _scrub(decoder.decode(data), wdir)
            if len(captured) < 400:
                captured.append(text)
            try:
                await send({"type": "stdout", "data": text})
            except Exception:
                await asyncio.to_thread(kill_tree, proc)
                return
            if total > MAX_OUTPUT_BYTES:
                if not limit_notified:
                    limit_notified = True
                    try:
                        await send(
                            {
                                "type": "stderr",
                                "data": "\r\n[OUTPUT LIMIT] Output truncated.\r\n",
                            }
                        )
                    except Exception:
                        pass
                await asyncio.to_thread(kill_tree, proc)
                return

    async def reader():
        nonlocal last_activity
        while True:
            try:
                msg = await websocket.receive_json()
            except Exception:
                await asyncio.to_thread(kill_tree, proc)
                return
            mtype = msg.get("type")
            if mtype == "stdin":
                last_activity = time.monotonic()
                data_bytes = str(msg.get("data", ""))[:65536].encode("utf-8")
                total_written = 0
                while total_written < len(data_bytes):
                    try:
                        n = os.write(master, data_bytes[total_written:])
                        if n > 0:
                            total_written += n
                        else:
                            break
                    except (BlockingIOError, InterruptedError):
                        await asyncio.sleep(0.01)
                    except OSError as exc:
                        import errno

                        if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                            await asyncio.sleep(0.01)
                            continue
                        # Slave closed or terminal disconnected
                        return
            elif mtype == "resize":
                try:
                    r_val = max(5, min(300, int(msg.get("rows", 30))))
                    c_val = max(20, min(500, int(msg.get("cols", 120))))
                    fcntl.ioctl(
                        master,
                        termios.TIOCSWINSZ,
                        struct.pack("HHHH", r_val, c_val, 0, 0),
                    )
                except Exception:
                    pass
            elif mtype == "eof":
                last_activity = time.monotonic()
                try:
                    os.write(master, b"\x04")
                except OSError:
                    return
            elif mtype == "kill":
                await asyncio.to_thread(kill_tree, proc)
                return

    async def waiter():
        nonlocal idle_timed_out
        poll_delay = 0.004
        while proc.poll() is None:
            try:
                await asyncio.wait_for(eof_event.wait(), timeout=poll_delay)
                eof_event.clear()
            except asyncio.TimeoutError:
                pass
            if proc.poll() is not None:
                break
            poll_delay = min(0.25, poll_delay * 2)
            if time.monotonic() - last_activity > INTERACTIVE_IDLE_SECONDS:
                idle_timed_out = True
                try:
                    await send(
                        {
                            "type": "stderr",
                            "data": f"\r\n[IDLE TIMEOUT] Terminal session closed after {int(INTERACTIVE_IDLE_SECONDS)}s of inactivity.\r\n",
                        }
                    )
                except Exception:
                    pass
                await asyncio.to_thread(kill_tree, proc)
                break

    writer_task = asyncio.create_task(writer())
    reader_task = asyncio.create_task(reader())
    timed_out = False
    try:
        await asyncio.wait_for(waiter(), timeout=INTERACTIVE_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        timed_out = True
        await asyncio.to_thread(kill_tree, proc)
        await send(
            {
                "type": "stderr",
                "data": f"\r\n[TIMEOUT] Interactive session exceeded {INTERACTIVE_TIMEOUT_SECONDS:g}s.\r\n",
            }
        )
    except asyncio.CancelledError:
        await asyncio.to_thread(kill_tree, proc)
        raise
    finally:
        reader_task.cancel()
        try:
            await reader_task
        except (asyncio.CancelledError, Exception):
            pass
        if slot_id and roll:
            unregister_active_process(slot_id, roll, proc)
        if proc.poll() is None:
            await asyncio.to_thread(kill_tree, proc)
        if IS_POSIX:
            await asyncio.to_thread(_kill_proc_by_env_token, job_token, exclude_pid=getattr(proc, "pid", None))
        if uid is not None and not (slot_id and roll and has_active_processes(slot_id, roll)):
            await asyncio.to_thread(kill_uid, uid, exclude_pid=getattr(proc, "pid", None))
        # Drain remaining output (EIO after child exit ends the reader).
        try:
            await asyncio.wait_for(writer_task, timeout=2)
        except (asyncio.TimeoutError, Exception):
            writer_task.cancel()
            try:
                await writer_task
            except (asyncio.CancelledError, Exception):
                pass
        try:
            loop.remove_reader(master)
        except Exception:
            pass
        try:
            os.close(master)
        except OSError:
            pass
    if proc.returncode is None:
        try:
            await asyncio.to_thread(proc.wait, 3)
        except Exception:
            pass
    code = proc.returncode
    if code is None:
        code = -1
    if timed_out or idle_timed_out:
        code = 124
    if IS_POSIX and code == -signal.SIGXCPU:
        try:
            await send(
                {
                    "type": "stderr",
                    "data": "\r\n[CPU LIMIT] CPU time limit exceeded.\r\n",
                }
            )
        except Exception:
            pass
    diags = parse_diagnostics("".join(captured), entry_rel)
    try:
        await send(
            {
                "type": "exit",
                "exit_code": code,
                "duration": round(time.monotonic() - start, 3),
                "diagnostics": diags,
            }
        )
    except Exception:
        pass
    if on_finish:
        on_finish(
            {
                "phase": "run",
                "exit_code": code,
                "language": lang,
                "timed_out": (timed_out or idle_timed_out),
            }
        )
