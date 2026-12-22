"""
===============================================================================
ExamProctor — CONFIGURATION
===============================================================================
All settings come from environment variables. For local (non-docker) runs the
project-level `.env` (and optionally `backend/.env`) is loaded automatically.
No secrets are hard-coded here.
===============================================================================
"""

import os
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
_cand_dist = PROJECT_ROOT / "frontend" / "dist"
REACT_DIST_DIR = (
    _cand_dist if _cand_dist.exists() else (PROJECT_ROOT / "frontend-react" / "dist")
)
CLIENT_AGENT_DIR = PROJECT_ROOT / "client_agent"


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (does not override variables already set)."""
    if not path.exists():
        return
    try:
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                val = val[1:-1]
            if key and key not in os.environ:
                os.environ[key] = val
    except Exception as exc:  # pragma: no cover
        logger.warning(f"Could not read {path}: {exc}")


# Note on priority: PROJECT_ROOT/.env is loaded first. BASE_DIR/.env is loaded
# second and will NOT override variables already set by PROJECT_ROOT or environment.
_load_dotenv(PROJECT_ROOT / ".env")
_load_dotenv(BASE_DIR / ".env")

DATA_DIR = Path(os.environ.get("EXAM_DATA_DIR", str(BASE_DIR / "temp")))


def env_str(name: str, default: str = "") -> str:
    """Read configuration string from environment variable or Docker secret file ({VAR}_FILE)."""
    val = os.environ.get(name)
    if val is not None and val.strip():
        return val.strip()

    # Support Docker secrets and file convention ({VAR}_FILE)
    file_path = os.environ.get(f"{name}_FILE")
    if file_path and file_path.strip():
        p = Path(file_path.strip())
        if p.is_file():
            try:
                return p.read_text(encoding="utf-8").strip()
            except Exception as exc:
                logger.warning(f"Could not read secret file {p} for {name}: {exc}")

    if val is not None and not val.strip():
        return default
    return default


def env_int(name: str, default: int) -> int:
    try:
        import math

        val = float(os.environ.get(name, default))
        if not math.isfinite(val):
            return default
        return int(val)
    except (TypeError, ValueError, OverflowError):
        return default


def env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def env_bool(name: str, default: bool) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


# ---- Database -----------------------------------------------------------------
SUPABASE_URL = env_str("SUPABASE_URL").rstrip("/")
SUPABASE_KEY = (
    env_str("SUPABASE_SERVICE_ROLE_KEY")
    or env_str("SUPABASE_SECRET_KEY")
    or env_str("SUPABASE_KEY")
)
SUPABASE_REST_URL = env_str(
    "SUPABASE_REST_URL", f"{SUPABASE_URL}/rest/v1" if SUPABASE_URL else ""
).rstrip("/")
DB_BACKEND = env_str("DB_BACKEND", "auto").lower()  # auto | supabase | sqlite
SQLITE_PATH = Path(
    env_str("SQLITE_PATH", str(BASE_DIR / "local_exam_store_v7.sqlite3"))
)

def _atomic_write_secret(path: Path, secret_value: str) -> None:
    """Write a secret file atomically with owner-only permissions (0600 on POSIX)."""
    import tempfile as _tmp

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = _tmp.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(secret_value)
        if hasattr(os, "chmod") and os.name != "nt":
            os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
        if hasattr(os, "chmod") and os.name != "nt":
            os.chmod(path, 0o600)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _init_persisted_secret(path: Path, token_bytes: int) -> str:
    """Read or atomically create a persisted secret file safely across concurrent workers."""
    import secrets as _secrets
    import time as _time

    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.parent / f".{path.name}.lock"
    deadline = _time.monotonic() + 5.0
    acquired_lock = False
    while _time.monotonic() < deadline:
        if path.exists():
            existing = path.read_text(encoding="utf-8", errors="replace").strip()
            if existing:
                return existing
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
            acquired_lock = True
            break
        except FileExistsError:
            try:
                if _time.time() - lock_path.stat().st_mtime > 15.0:
                    lock_path.unlink(missing_ok=True)
            except OSError:
                pass
            _time.sleep(0.05)
        except OSError:
            break
    try:
        if path.exists():
            existing = path.read_text(encoding="utf-8", errors="replace").strip()
            if existing:
                return existing
        val = _secrets.token_urlsafe(token_bytes)
        try:
            _atomic_write_secret(path, val)
        except Exception as _exc:
            logger.warning(f"Failed to persist secret to {path}: {_exc}")
        return val
    finally:
        if acquired_lock:
            try:
                lock_path.unlink(missing_ok=True)
            except OSError:
                pass


# ---- Security -------------------------------------------------------------------
_hmac_secret = env_str("EXAM_HMAC_SECRET")
if not _hmac_secret:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _hmac_file = DATA_DIR / ".hmac_secret"
    _hmac_existed = _hmac_file.exists()
    _hmac_secret = _init_persisted_secret(_hmac_file, 48)
    if not _hmac_existed:
        logger.info(
            f"Generated new persistent HMAC secret in {_hmac_file} (stored securely; do not share)"
        )
HMAC_SECRET_KEY = _hmac_secret.encode("utf-8")
_app_secret = env_str("APP_SECRET_KEY")
if not _app_secret:
    # Stable per-installation fallback secret stored on disk (never in git).
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _secret_file = DATA_DIR / ".app_secret"
    _secret_existed = _secret_file.exists()
    _app_secret = _init_persisted_secret(_secret_file, 48)
    if not _secret_existed:
        logger.info(
            f"Generated new persistent APP secret in {_secret_file} (stored securely; do not share)"
        )
APP_SECRET_KEY = _app_secret.encode("utf-8")
FACULTY_TOKEN_HOURS = env_int("FACULTY_TOKEN_HOURS", 12)
STUDENT_TOKEN_HOURS = env_int("STUDENT_TOKEN_HOURS", 30)

SUPER_ADMIN_EMAIL = env_str("SUPER_ADMIN_EMAIL", "admin@institution.edu").lower()
SUPER_ADMIN_PASSWORD = env_str("SUPER_ADMIN_PASSWORD")
if not SUPER_ADMIN_PASSWORD:
    # No hard-coded default: generate a one-off password and keep it beside the data directory.
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _admin_pw_file = DATA_DIR / ".initial_admin_password"
    _pw_existed = _admin_pw_file.exists() and bool(
        _admin_pw_file.read_text(encoding="utf-8", errors="replace").strip()
    )
    SUPER_ADMIN_PASSWORD = _init_persisted_secret(_admin_pw_file, 16)
    if hasattr(os, "chmod") and os.name != "nt" and _admin_pw_file.exists():
        try:
            os.chmod(_admin_pw_file, 0o600)
        except Exception:
            pass
    if not _pw_existed:
        logger.info(f"Initial admin password generated and stored in {_admin_pw_file}")
        logger.info(
            "Set SUPER_ADMIN_PASSWORD environment variable (NOT in .env file) for production."
        )
SUPER_ADMIN_NAME = env_str("SUPER_ADMIN_NAME", "Exam Administrator")
SEED_DEMO_DATA = env_bool("SEED_DEMO_DATA", False)

# ---- Server -----------------------------------------------------------------------
SERVER_HOST = env_str("HOST", "0.0.0.0")
SERVER_PORT = env_int("PORT", 8000)
CORS_ORIGINS = [o.strip() for o in env_str("CORS_ORIGINS", "").split(",") if o.strip()]

# HTTPS enforcement (MEDIUM-001 security fix)
FORCE_HTTPS = env_bool("FORCE_HTTPS", False)
ALLOW_HTTP_HOSTS = [
    h.strip()
    for h in env_str("ALLOW_HTTP_HOSTS", "localhost,127.0.0.1").split(",")
    if h.strip()
]

# New exam slots require the Windows security agent (students cannot start without the kiosk launcher).
REQUIRE_AGENT_DEFAULT = env_bool("REQUIRE_AGENT_DEFAULT", True)
# Reverse proxy header handling (enabled only when TRUST_PROXY_HEADERS=true AND peer matches TRUSTED_PROXY_IPS).
TRUST_PROXY_HEADERS = env_bool("TRUST_PROXY_HEADERS", False)
TRUSTED_PROXY_IPS = [
    ip.strip()
    for ip in env_str("TRUSTED_PROXY_IPS", "127.0.0.1,::1").split(",")
    if ip.strip()
]

# ---- Sandbox ------------------------------------------------------------------------
def _detect_total_ram_mb() -> int:
    """Detect container cgroup or host RAM in MB for adaptive concurrency sizing."""
    if os.name == "posix":
        for cg_path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
            try:
                raw = Path(cg_path).read_text(encoding="utf-8").strip()
                if raw.isdigit():
                    val_mb = int(raw) // (1024 * 1024)
                    if 256 <= val_mb < 1024 * 1024:
                        return val_mb
            except OSError:
                pass
        try:
            for ln in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                if ln.startswith("MemTotal:"):
                    kb = int(ln.split()[1])
                    return max(1024, kb // 1024)
        except Exception:
            pass
    elif os.name == "nt":
        try:
            import ctypes

            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            ms = _MEMORYSTATUSEX()
            ms.dwLength = ctypes.sizeof(ms)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                return max(1024, int(ms.ullTotalPhys // (1024 * 1024)))
        except Exception:
            pass
    return 8192


def _detect_total_cpus() -> int:
    """Detect container cgroup CPU quota or host logical CPUs for adaptive concurrency sizing."""
    if os.name == "posix":
        try:
            raw = Path("/sys/fs/cgroup/cpu.max").read_text(encoding="utf-8").strip().split()
            if len(raw) == 2 and raw[0].isdigit() and raw[1].isdigit() and int(raw[1]) > 0:
                return max(2, int((int(raw[0]) + int(raw[1]) - 1) // int(raw[1])))
        except OSError:
            pass
        try:
            quota = int(Path("/sys/fs/cgroup/cpu/cpu.cfs_quota_us").read_text(encoding="utf-8").strip())
            period = int(Path("/sys/fs/cgroup/cpu/cpu.cfs_period_us").read_text(encoding="utf-8").strip())
            if quota > 0 and period > 0:
                return max(2, int((quota + period - 1) // period))
        except (OSError, ValueError):
            pass
    return max(2, os.cpu_count() or 4)


_HOST_CPUS = _detect_total_cpus()
_HOST_RAM_MB = _detect_total_ram_mb()

# Auto-scale compiler, execution, and terminal concurrency to hardware (CPU + RAM)
# so 100s-1000s of concurrent Run clicks queue smoothly and utilize all allocated cores without OOM.
MAX_CONCURRENT_COMPILATIONS = env_int(
    "MAX_CONCURRENT_COMPILATIONS",
    max(12, min(256, min(_HOST_CPUS * 4, max(12, _HOST_RAM_MB // 256)))),
)
MAX_CONCURRENT_EXECUTIONS = env_int(
    "MAX_CONCURRENT_EXECUTIONS",
    max(128, min(4096, min(max(256, _HOST_CPUS * 64), max(128, _HOST_RAM_MB // 16)))),
)
MAX_INTERACTIVE_SESSIONS = env_int(
    "MAX_INTERACTIVE_SESSIONS",
    max(1024, min(16384, max(_HOST_CPUS * 128, _HOST_RAM_MB // 4))),
)
EXECUTION_TIMEOUT_SECONDS = max(30.0, env_float("EXECUTION_TIMEOUT_SECONDS", 30.0))
COMPILE_TIMEOUT_SECONDS = max(
    30.0, env_float("COMPILE_TIMEOUT_SECONDS", 45.0 if os.name == "nt" else 30.0)
)
INTERACTIVE_TIMEOUT_SECONDS = env_float("INTERACTIVE_TIMEOUT_SECONDS", 300.0)
INTERACTIVE_IDLE_SECONDS = env_float("INTERACTIVE_IDLE_SECONDS", 180.0)
INTERACTIVE_CPU_SECONDS = max(60, env_int("INTERACTIVE_CPU_SECONDS", 60))
MEMORY_LIMIT_MB = max(2048, env_int("MEMORY_LIMIT_MB", 2048))
MAX_OUTPUT_BYTES = env_int("MAX_OUTPUT_BYTES", 256 * 1024)
MAX_FILES_PER_WORKSPACE = env_int("MAX_FILES_PER_WORKSPACE", 60)
MAX_FILE_SIZE_KB = env_int(
    "MAX_FILE_SIZE_KB", 512
)  # 512 KB default (aligns with .env.example)
MAX_FILENAME_LENGTH = env_int("MAX_FILENAME_LENGTH", 255)

# File upload validation (HIGH-001 security fix)
# Whitelist of allowed file extensions for student code uploads
ALLOWED_EXTENSIONS = {
    ".py",
    ".java",
    ".c",
    ".cpp",
    ".cc",
    ".cxx",
    ".h",
    ".hpp",
    ".js",
    ".mjs",
    ".cjs",
    ".jsx",
    ".ts",
    ".tsx",
    ".go",
    ".rs",
    ".php",
    ".rb",
    ".r",
    ".R",
    ".sh",
    ".bash",
    ".sql",
    ".txt",
    ".md",
    ".json",
    ".csv",
    ".xml",
    ".yaml",
    ".yml",
    ".html",
    ".htm",
    ".css",
    ".pdf",
    ".doc",
    ".docx",
    ".png",
    ".jpg",
    ".jpeg",
    ".svg",
    ".gif",
    ".webp",
    ".bmp",
    ".tsv",
    ".dat",
    ".xlsx",
    ".xls",
    ".parquet",
    ".zip",
    ".gz",
    ".tar",
    ".bin",
}

# Blacklist of dangerous executable file extensions
# Note: .js/.mjs/.cjs removed - Node.js JavaScript is sandboxed safely (not WSH)
BLOCKED_EXTENSIONS = {
    ".exe",
    ".bat",
    ".cmd",
    ".com",
    ".scr",
    ".pif",
    ".vbs",
    ".vbe",
    ".jse",
    ".wsf",
    ".wsh",
    ".msi",
    ".dll",
    ".so",
    ".dylib",
    ".app",
    ".deb",
    ".rpm",
    ".dmg",
    ".pkg",
}
# Privilege dropping and POSIX rlimits (RLIMIT_AS, RLIMIT_NPROC) are active on Linux/Docker (CAN_DROP_PRIVS=True).
# On Windows bare-metal host development, child processes inherit current host user privileges without OS-level memory caps;
# deploy in Docker for production high-stakes examination security.
SANDBOX_DROP_PRIVILEGES = env_bool("SANDBOX_DROP_PRIVILEGES", True)
SANDBOX_UID_BASE = env_int("SANDBOX_UID_BASE", 200000)
SANDBOX_UID_RANGE = env_int("SANDBOX_UID_RANGE", 50000)
WORKSPACES_DIR = DATA_DIR / "workspaces"

# ---- SQL engines ----------------------------------------------------------------------
_in_docker = Path("/.dockerenv").exists() or Path("/app").exists()
MYSQL_HOST = env_str("MYSQL_HOST", "exam-mysql" if _in_docker else "127.0.0.1")
MYSQL_PORT = env_int("MYSQL_PORT", 3306)
MYSQL_ROOT_USER = env_str("MYSQL_ROOT_USER", "root")
MYSQL_ROOT_PASSWORD = env_str("MYSQL_ROOT_PASSWORD", "")
POSTGRES_HOST = env_str("POSTGRES_HOST", "exam-postgres" if _in_docker else "127.0.0.1")
POSTGRES_PORT = env_int("POSTGRES_PORT", 5432)
POSTGRES_USER = env_str("POSTGRES_USER", "examadmin")
POSTGRES_PASSWORD = env_str("POSTGRES_PASSWORD", "")
POSTGRES_DB = env_str("POSTGRES_DB", "examlab")

# ---- Proctoring policy -------------------------------------------------------------------
HEARTBEAT_TIMEOUT_SECONDS = env_int("HEARTBEAT_TIMEOUT_SECONDS", 20)
AGENT_TIMEOUT_SECONDS = env_int("AGENT_TIMEOUT_SECONDS", 25)
SUBMIT_GRACE_SECONDS = env_int("SUBMIT_GRACE_SECONDS", 20)
# First 4 minutes after exam start: pause anomaly point counting so startup background popups do not penalize students
EXAM_START_ANOMALY_GRACE_SECONDS = max(0, env_int("EXAM_START_ANOMALY_GRACE_SECONDS", 240))
SNAPSHOT_INTERVAL_SECONDS = env_int(
    "SNAPSHOT_INTERVAL_SECONDS", 60
)  # 60 seconds interval for real-time verification
SNAPSHOT_KEEP_LATEST = env_int(
    "SNAPSHOT_KEEP_LATEST", 1
)  # Keep only the latest N snapshots (1 = delete old ones immediately)
LOGIN_RATE_LIMIT = env_int("LOGIN_RATE_LIMIT", 12)  # attempts per 5 minutes per key

DATA_DIR.mkdir(parents=True, exist_ok=True)
WORKSPACES_DIR.mkdir(parents=True, exist_ok=True)
if hasattr(os, "chmod") and os.name != "nt":
    try:
        os.chmod(DATA_DIR, 0o711)
        os.chmod(WORKSPACES_DIR, 0o711)
    except OSError:
        pass
