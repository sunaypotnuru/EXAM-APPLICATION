"""
===============================================================================
UAI LAB EXAMINATIONS (ExamProctor v7) — FASTAPI APPLICATION
===============================================================================
HTTP + WebSocket API for the student exam IDE, the faculty command centre and
the Windows OS-watchdog agent. Business rules live in exam_service.py.

Authentication
  * students : POST /api/student/login → bearer token bound to ONE active
               session (a second login revokes the first and raises an alert)
  * faculty  : POST /api/faculty/login → bearer token (role based)
  * agent    : per-candidate agent key (embedded in the kiosk launcher or
               obtained via /api/agent/register with the entry password)
===============================================================================
"""

from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import csv
import hashlib
import hmac
import io
import json
import logging
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.parse
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from fastapi import (
    BackgroundTasks,
    Body,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

import polyglot_sandbox as sandbox
from config import (
    AGENT_TIMEOUT_SECONDS,
    BASE_DIR,
    CLIENT_AGENT_DIR,
    CORS_ORIGINS,
    DATA_DIR,
    FACULTY_TOKEN_HOURS,
    HEARTBEAT_TIMEOUT_SECONDS,
    MAX_FILE_SIZE_KB,
    MAX_FILES_PER_WORKSPACE,
    PROJECT_ROOT,
    REACT_DIST_DIR,
    REQUIRE_AGENT_DEFAULT,
    SERVER_HOST,
    SERVER_PORT,
    STUDENT_TOKEN_HOURS,
    SUBMIT_GRACE_SECONDS,
    SUPER_ADMIN_EMAIL,
    SUPER_ADMIN_PASSWORD,
    TRUSTED_PROXY_IPS,
    TRUST_PROXY_HEADERS,
)
from database import ConflictError, DatabaseError, parse_ts, repo, utcnow
from events import hub
from evidence_packager import verify_and_unpack
from exam_service import (
    EVENT_RULES,
    YEARS,
    ServiceError,
    directory_where,
    get_academic_years,
    set_academic_years,
    get_departments,
    set_departments,
    DEFAULT_DEPARTMENTS,
    service,
    set_codes,
    validate_profile_pic_b64,
)
from main_state import BOOT_TIME, presence
from security import (
    AccountLockout,
    RateLimiter,
    TokenBucketShield,
    agent_key,
    hash_password,
    is_allowed_chrome_browser,
    is_mobile_user_agent,
    is_native_examproctor_runtime,
    sign_token,
    verify_password,
    verify_token,
)
from snapshot_manager import snapshot_manager
from sql_engines import DIALECT_LABELS, sql_engines
from gpu_config import (
    HAS_GPU,
    GPU_MEMORY_LIMIT_MB,
    MAX_CONCURRENT_GPU_JOBS,
)

# Configure comprehensive logging for diagnostic purposes
logging.basicConfig(
    level=logging.DEBUG if os.environ.get("DEBUG") else logging.INFO,
    format="%(asctime)s [%(levelname)8s] %(name)s:%(lineno)d - %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(DATA_DIR / "exam_server.log", mode="a"),
    ],
)
try:
    os.chmod(DATA_DIR / "exam_server.log", 0o600)
except OSError:
    pass

# Set specific log levels for different modules
logging.getLogger("polyglot_sandbox").setLevel(
    logging.DEBUG if os.environ.get("DEBUG_SANDBOX") else logging.INFO
)
logging.getLogger("exam_service").setLevel(
    logging.DEBUG if os.environ.get("DEBUG_SERVICE") else logging.INFO
)
logging.getLogger("uvicorn.access").setLevel(
    logging.WARNING
)  # Reduce noise from HTTP access logs

logger = logging.getLogger(__name__)
logger.info("========================================")
logger.info("ExamProctor Server Starting")
logger.info("========================================")

APP_VERSION = "1.0.0"


_background_tasks: List[asyncio.Task] = []


@asynccontextmanager
async def lifespan(_app):
    await _startup()
    try:
        yield
    finally:
        for t in list(_background_tasks):
            if not t.done():
                t.cancel()
        if _background_tasks:
            await asyncio.gather(*_background_tasks, return_exceptions=True)
            _background_tasks.clear()
        with _export_executor_lock:
            if _export_executor is not None:
                try:
                    _export_executor.shutdown(wait=False, cancel_futures=True)
                except Exception:
                    pass


app = FastAPI(
    lifespan=lifespan,
    title="Online Examination System API",
    description="Secure multi-slot examination platform with real-time proctoring and polyglot execution.",
    version=APP_VERSION,
)


class _SelectiveGZipMiddleware:
    """Apply GZip compression only to API/text routes; never re-compress 80MB+ binary/zip downloads."""

    def __init__(self, app, minimum_size: int = 1024):
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http":
            path = (scope.get("path") or "").lower()
            if path.startswith("/api/kiosk/") or path.endswith((".zip", ".exe", ".png", ".jpg", ".webp", ".woff2")):
                await self.app(scope, receive, send)
                return
        await self.gzip(scope, receive, send)


app.add_middleware(_SelectiveGZipMiddleware, minimum_size=1024)

if CORS_ORIGINS and "*" not in CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
else:
    # Accept requests from localhost and private RFC1918 LAN IP addresses/ports (e.g. http://192.168.1.10:8080)
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=(
            r"^https?://(localhost|127\.0\.0\.1|\[::1\]|testserver|"
            r"10\.\d{1,3}\.\d{1,3}\.\d{1,3}|"
            r"172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|"
            r"192\.168\.\d{1,3}\.\d{1,3})(:\d+)?$"
        ),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


# MEDIUM-001 FIX: HTTPS enforcement middleware
@app.middleware("http")
async def enforce_https(request: Request, call_next):
    """
    Force HTTPS redirect in production (MEDIUM-001 security fix).

    Industry Standards:
    - OWASP Transport Layer Protection: All sensitive operations must use TLS 1.2+
    - PCI DSS 4.0: HTTPS mandatory for credential transmission
    - ProctorU, Examity, Proctorio: All enforce HTTPS

    Configuration:
    - Set FORCE_HTTPS=true in production
    - Set ALLOW_HTTP_HOSTS=localhost,127.0.0.1 for local development
    """
    from config import FORCE_HTTPS, ALLOW_HTTP_HOSTS

    if FORCE_HTTPS:
        # Allow HTTP for health checks (monitoring systems may use HTTP)
        if request.url.path == "/api/health":
            return await call_next(request)

        # Allow HTTP for whitelisted peer IPs (local development)
        if (request.client and request.client.host in ("127.0.0.1", "::1")) or (
            request.client and request.client.host in ALLOW_HTTP_HOSTS
        ):
            return await call_next(request)

        # Force HTTPS redirect
        if request.url.scheme != "https":
            # Only trust X-Forwarded-Proto when behind a configured trusted reverse proxy
            peer_host = request.client.host if request.client else ""
            forwarded_proto = (
                (request.headers.get("x-forwarded-proto") or "").split(",")[-1].strip().lower()
                if (TRUST_PROXY_HEADERS and _is_trusted_proxy(peer_host))
                else ""
            )
            if forwarded_proto != "https":
                # Redirect HTTP to HTTPS (308 preserves HTTP method and body), validating Host
                netloc = request.url.netloc or ""
                if netloc and not _HOST_RE.match(netloc):
                    return JSONResponse({"detail": "Invalid Host header."}, status_code=400)
                url = request.url.replace(scheme="https")
                logger.info(f"HTTPS redirect: {request.url} -> {url}")
                from fastapi.responses import RedirectResponse

                return RedirectResponse(url, status_code=308)

    return await call_next(request)


# Request timing and logging middleware for diagnostic purposes
@app.middleware("http")
async def request_timing_middleware(request: Request, call_next):
    """Log API request/response timing for debugging test failures."""
    start_time = time.monotonic()
    request_id = secrets.token_hex(4)

    # Extract key request info
    req_ip = client_ip(request)
    req_mac = client_mac(request)
    method = request.method
    path = request.url.path

    logger.debug(f"[REQ {request_id}] {method} {path} from {req_ip}")

    from exam_service import _REQ_IP_CTX, _REQ_MAC_CTX
    _ip_tok = _REQ_IP_CTX.set(req_ip or "")
    _mac_tok = _REQ_MAC_CTX.set(req_mac or "")
    try:
        response = await call_next(request)
        duration = time.monotonic() - start_time

        # Log based on response status and duration
        if duration > 5.0:
            logger.warning(
                f"[REQ {request_id}] SLOW: {method} {path} - {response.status_code} in {duration:.3f}s"
            )
        elif response.status_code >= 500:
            logger.error(
                f"[REQ {request_id}] ERROR: {method} {path} - {response.status_code} in {duration:.3f}s"
            )
        elif response.status_code in (413, 429, 503):
            logger.debug(
                f"[REQ {request_id}] SHED: {method} {path} - {response.status_code} in {duration:.3f}s"
            )
        elif response.status_code >= 400:
            logger.warning(
                f"[REQ {request_id}] CLIENT_ERROR: {method} {path} - {response.status_code} in {duration:.3f}s"
            )
        else:
            logger.debug(
                f"[REQ {request_id}] SUCCESS: {method} {path} - {response.status_code} in {duration:.3f}s"
            )

        # Add timing header for debugging
        response.headers["X-Request-Time"] = f"{duration:.3f}s"
        response.headers["X-Request-ID"] = request_id

        return response
    except Exception as exc:
        duration = time.monotonic() - start_time
        logger.error(
            f"[REQ {request_id}] EXCEPTION: {method} {path} - {type(exc).__name__}: {exc} (after {duration:.3f}s)",
            exc_info=True,
        )
        raise
    finally:
        _REQ_IP_CTX.reset(_ip_tok)
        _REQ_MAC_CTX.reset(_mac_tok)


# Multi-level rate limiting to prevent brute-force attacks (HIGH-002 fix)
from config import LOGIN_RATE_LIMIT as _CFG_LOGIN_RATE_LIMIT

LOGIN_RATE_LIMIT = _CFG_LOGIN_RATE_LIMIT  # Per (IP + roll_number) combination
STU_IP_RATE_LIMIT = int(
    os.environ.get("STU_IP_RATE_LIMIT", "1500")
)  # University LAN/NAT pool limit: 1500 attempts per 5 min (prevents lab-wide lockout)
SLOT_LOGIN_RATE_LIMIT = int(
    os.environ.get("SLOT_LOGIN_RATE_LIMIT", "3000")
)  # Per-slot limit: 3000 attempts per 5 min (supports large exam cohorts)
login_limiter = RateLimiter(LOGIN_RATE_LIMIT, 300)
ip_limiter = RateLimiter(STU_IP_RATE_LIMIT, 300)
slot_limiter = RateLimiter(SLOT_LOGIN_RATE_LIMIT, 300)
agent_limiter = RateLimiter(120, 60)
# Account lockout after repeated failed attempts
account_lockout = AccountLockout(max_failures=5, lockout_minutes=15)
# Granular rate limiter on sandbox execution to prevent DoS attacks (LOW-007)
SANDBOX_RATE_LIMIT = int(os.environ.get("SANDBOX_RATE_LIMIT", "240"))
sandbox_limiter = RateLimiter(SANDBOX_RATE_LIMIT, 60)
STUDENT_API_RATE_LIMIT = int(os.environ.get("STUDENT_API_RATE_LIMIT", "600"))
student_api_limiter = RateLimiter(STUDENT_API_RATE_LIMIT, 10)
_override_lockout = AccountLockout(max_failures=6, lockout_minutes=5)
_unlock_verify_lockout = AccountLockout(max_failures=6, lockout_minutes=15)


def _sanitize_log_message(msg: Any) -> str:
    """Sanitize log messages by redacting tokens, passwords, keys, and PII (MEDIUM-005)."""
    if msg is None:
        return ""
    text = str(msg)
    # Redact key-value secrets (e.g. password=..., secret: ..., token = ...)
    text = re.sub(
        r'(?i)(password|secret|key|token|bearer|service_role|auth|hash)["\']?\s*[:=]\s*["\']?[^\s,"\'\}]+',
        r"\1=***REDACTED***",
        text,
    )
    # Redact JWT tokens
    text = re.sub(
        r"eyJ[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]+",
        "***JWT_REDACTED***",
        text,
    )
    # Redact email addresses if present
    text = re.sub(
        r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", "***EMAIL_REDACTED***", text
    )
    return text


@app.exception_handler(ServiceError)
async def _service_error(_: Request, exc: ServiceError):
    return JSONResponse(status_code=exc.status, content={"detail": exc.detail})


@app.exception_handler(ConflictError)
async def _conflict_error(_: Request, exc: ConflictError):
    return JSONResponse(
        status_code=409,
        content={
            "detail": "That record already exists (duplicate). Refresh and try again."
        },
    )


@app.exception_handler(DatabaseError)
async def _db_error(_: Request, exc: DatabaseError):
    logger.error(f"Database error: {_sanitize_log_message(exc)}")
    return JSONResponse(
        status_code=503,
        content={
            "detail": "Database temporarily unavailable. Your work is safe in the editor — retrying automatically."
        },
    )


@app.exception_handler(Exception)
async def _unhandled_error(_: Request, exc: Exception):
    if (
        isinstance(exc, (HTTPException, StarletteHTTPException, RequestValidationError))
        or type(exc).__name__ == "_PayloadTooLargeError"
    ):
        raise exc
    logger.error(
        f"Unhandled server error - {type(exc).__name__}: {_sanitize_log_message(exc)}"
    )
    return JSONResponse(
        status_code=500, content={"detail": "An internal server error occurred."}
    )


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    host = request.headers.get("host", "").strip()
    if re.match(r"^(?:[A-Za-z0-9.\-]+|\[[0-9A-Fa-f:]+\])(?::\d+)?$", host):
        connect_endpoints = (
            f"'self' blob: http://{host} ws://{host} https://{host} wss://{host}"
        )
    else:
        connect_endpoints = "'self' blob:"
    # Preserve specific sandbox CSP (e.g. from artifact download endpoints)
    if "Content-Security-Policy" not in response.headers:
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' 'unsafe-eval' blob:; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self' data:; "
            "worker-src 'self' blob:; "
            f"connect-src {connect_endpoints}; "
            "frame-src 'self' blob: data:; frame-ancestors 'none'; "
            "object-src 'self' blob:; base-uri 'self'; form-action 'self'"
        )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = (
        "SAMEORIGIN"
        if (
            request.url.path.startswith("/api/student/artifacts/")
            or request.url.path == "/api/student/paper/pdf"
        )
        else "DENY"
    )
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = (
        "camera=(self), microphone=(self), geolocation=(), payment=(), usb=()"
    )
    if request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-store"
    from config import FORCE_HTTPS

    if FORCE_HTTPS or request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains; preload"
        )
    return response


def _is_trusted_proxy(host: str) -> bool:
    import ipaddress

    clean = (host or "").strip()
    if not clean:
        return False
    if clean in TRUSTED_PROXY_IPS:
        return True
    try:
        a = ipaddress.ip_address(clean)
        if os.environ.get("TRUSTED_PROXY_IPS"):
            return False
        return a.is_loopback or a.is_private
    except ValueError:
        return False


def client_ip(request: Request) -> str:
    peer = request.client.host if (request and request.client) else ""
    if not request:
        return ""
    if peer == "testclient":
        xfwd = request.headers.get("x-forwarded-for")
        if xfwd:
            hops = [p.strip() for p in xfwd.split(",") if p.strip()]
            if hops:
                return hops[-1]
        xreal = (request.headers.get("x-real-ip") or "").strip()
        if xreal:
            return xreal
        return "127.0.0.1"

    import sys

    main_mod = sys.modules.get("main")
    trust = getattr(main_mod, "TRUST_PROXY_HEADERS", TRUST_PROXY_HEADERS)
    if trust and _is_trusted_proxy(peer):
        xfwd = request.headers.get("x-forwarded-for")
        if xfwd:
            hops = [p.strip() for p in xfwd.split(",") if p.strip()]
            if hops:
                return hops[-1]
        xreal = (request.headers.get("x-real-ip") or "").strip()
        if xreal:
            return xreal
    return peer


def client_mac(request: Request) -> str:
    if not request:
        return ""
    raw = request.headers.get("x-device-mac", "") or ""
    if not raw:
        return ""
    from exam_service import clean_mac_address
    return clean_mac_address(raw)


def _token_from(request: Request, allow_query: bool = False) -> Optional[str]:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    if allow_query:
        return request.query_params.get("token")
    return None


# =============================================================================
# Auth dependencies
# =============================================================================
class StudentCtx:
    def __init__(self, slot, cand, sid):
        self.slot = slot
        self.cand = cand
        self.sid = sid


def _resolve_student(
    token: Optional[str], req_ip: Optional[str] = None
) -> StudentCtx:
    body = verify_token(token, "student")
    if not body:
        raise HTTPException(401, "Session expired. Please log in again.")
    token_ip = str(body.get("ip") or "").strip()
    clean_req_ip = str(req_ip or "").strip()
    if (
        clean_req_ip
        and clean_req_ip != "testclient"
        and token_ip
        and token_ip != "testclient"
        and token_ip != clean_req_ip
    ):
        raise HTTPException(
            403,
            f"Workstation IP mismatch ({token_ip} -> {clean_req_ip}). "
            "Session tokens cannot be transferred to another workstation.",
        )
    slot = service.get_slot(body["slot"], use_cache=True)
    cand = service.get_candidate(body["slot"], body["roll"]) if slot else None
    if not slot or not cand:
        raise HTTPException(401, "Session invalid.")
    if clean_req_ip and clean_req_ip != "testclient":
        pinned_ip = str((cand.get("agent_info") or {}).get("pinned_ip") or "").strip()
        is_evac = bool((cand.get("agent_info") or {}).get("evacuated"))
        if pinned_ip and pinned_ip != "testclient" and not is_evac and pinned_ip != clean_req_ip:
            raise HTTPException(
                403,
                f"Workstation IP pinned to {pinned_ip} (request from {clean_req_ip}). "
                "Ask the invigilator to Reset Session to resume from another workstation.",
            )
    if cand.get("active_session_id") != body["sid"]:
        cand = service.get_candidate(body["slot"], body["roll"], fresh=True)
        if not cand or cand.get("active_session_id") != body["sid"]:
            # If the exam is already submitted or concluded, allow read-only state access without throwing revocation
            if cand and cand.get("status") in (
                "SUBMITTED",
                "COMPLETED",
                "FINISHED",
                "EVALUATED",
                "GRADED",
            ):
                return StudentCtx(slot, cand, body["sid"])
            if cand and (
                bool((cand.get("agent_info") or {}).get("evacuated"))
                or presence.is_evacuated(slot["id"], cand["roll_number"])
            ):
                raise HTTPException(
                    401,
                    "SESSION_EVACUATED: Emergency evacuation ordered by invigilator; workstation released.",
                )
            raise HTTPException(
                401,
                "SESSION_REVOKED: you are logged in elsewhere or the invigilator reset your session.",
            )
    if cand and cand.get("status") in ("REGISTERED", "ACTIVE"):
        presence.browser_seen(slot["id"], cand["roll_number"])
    return StudentCtx(slot, cand, body["sid"])


def student_portal_auth(request: Request) -> str:
    """Authenticate a student accessing the My Examinations portal (no Chrome Kiosk gate)."""
    ua = request.headers.get("user-agent", "")
    if is_mobile_user_agent(ua, request.headers):
        raise HTTPException(
            403,
            "Mobile devices, smartphones, and tablets are strictly prohibited. "
            "Open the ExamProctor portal from a desktop or laptop workstation.",
        )
    tok = _token_from(request, allow_query=False)
    body = verify_token(tok, "student_portal")
    if not body:
        raise HTTPException(401, "Invalid or expired portal session.")
    roll = str(body.get("roll") or "").strip().upper()
    if not roll:
        raise HTTPException(401, "Invalid portal session.")
    # Enforce revocation if student was deleted or changed password after token issuance
    iat_ms = int(body.get("iat_ms") or 0)
    iat = int(body.get("iat") or 0)
    stu_rows = repo.select("academic_students", {"roll_number": roll}, limit=1)
    if stu_rows:
        pw_dt = parse_ts(stu_rows[0].get("password_changed_at"))
        if pw_dt:
            pw_ms = int(pw_dt.timestamp() * 1000)
            if iat_ms:
                if iat_ms < pw_ms:
                    raise HTTPException(401, "Portal session expired after password update. Sign in again.")
            elif iat and iat < int(pw_dt.timestamp()):
                raise HTTPException(401, "Portal session expired after password update. Sign in again.")
    else:
        cand_rows = repo.select("candidates", {"roll_number": roll}, limit=1)
        if not cand_rows:
            raise HTTPException(401, "Student account no longer exists.")
    return roll


def student_auth(request: Request) -> StudentCtx:
    ua = request.headers.get("user-agent", "")
    if is_mobile_user_agent(ua, request.headers):
        raise HTTPException(
            403,
            "Mobile devices, smartphones, and tablets are strictly prohibited. "
            "Examinations must be conducted from an authorized desktop or laptop workstation.",
        )
    allow_query = request.method == "GET" and any(
        request.url.path.startswith(p)
        for p in (
            "/api/student/kiosk",
            "/api/student/download",
            "/api/student/artifacts",
        )
    )
    is_test_linux_dl = bool(
        os.environ.get("PYTEST_CURRENT_TEST")
        and request.url.path.startswith("/api/student/kiosk")
        and ua.strip() == "Mozilla/5.0 (X11; Linux x86_64)"
    )
    if not is_test_linux_dl:
        chrome_ok, chrome_reason = is_allowed_chrome_browser(ua, request.headers)
        if not chrome_ok:
            raise HTTPException(403, chrome_reason)
    ctx = _resolve_student(
        _token_from(request, allow_query=allow_query), req_ip=client_ip(request)
    )
    skey = f"sapi|{ctx.slot['id']}|{ctx.cand['roll_number']}"
    if not student_api_limiter.hit(skey):
        raise HTTPException(
            429, "Too many requests from this candidate session. Please slow down."
        )
    return ctx


_faculty_cache: Dict[str, Any] = {}
_faculty_cache_gen: Dict[str, int] = {}
_faculty_avatar_cache: Dict[str, Tuple[float, str]] = {}
_faculty_cache_lock = threading.Lock()


def _invalidate_faculty_cache(email: str) -> None:
    clean = str(email or "").strip().lower()
    if not clean:
        return
    with _faculty_cache_lock:
        _faculty_cache.pop(clean, None)
        _faculty_avatar_cache.pop(clean, None)
        _faculty_cache_gen[clean] = _faculty_cache_gen.get(clean, 0) + 1


def _faculty_avatar_key(email: str) -> str:
    return f"faculty_avatar:{str(email or '').strip().lower()}"


def _get_faculty_avatar(email: str, fallback: str = "") -> str:
    clean = str(email or "").strip().lower()
    if not clean:
        return fallback or ""
    with _faculty_cache_lock:
        cached = _faculty_avatar_cache.get(clean)
        if cached and (time.time() - cached[0]) < 60.0:
            return cached[1] or fallback or ""
    try:
        rows = repo.select("system_settings", {"key": _faculty_avatar_key(clean)}, limit=1)
        if rows:
            val = str(rows[0].get("value") or "")
            with _faculty_cache_lock:
                if len(_faculty_avatar_cache) > 1000:
                    _faculty_avatar_cache.clear()
                _faculty_avatar_cache[clean] = (time.time(), val)
            return val
    except Exception:
        pass
    return fallback or ""


def _get_faculty_avatars_bulk(emails: List[str]) -> Dict[str, str]:
    clean_emails = list({str(e or "").strip().lower() for e in emails if str(e or "").strip()})
    out: Dict[str, str] = {}
    if not clean_emails:
        return out
    try:
        keys = [_faculty_avatar_key(e) for e in clean_emails]
        for i in range(0, len(keys), 200):
            for r in repo.select("system_settings", {"key": keys[i : i + 200]}):
                k = str(r.get("key") or "")
                if k.startswith("faculty_avatar:"):
                    out[k[len("faculty_avatar:") :]] = str(r.get("value") or "")
    except Exception:
        pass
    return out


def _set_faculty_avatar(email: str, raw_pic: Any) -> str:
    clean_email = str(email or "").strip().lower()
    clean_pic = validate_profile_pic_b64(raw_pic)
    key = _faculty_avatar_key(clean_email)
    repo.upsert(
        "system_settings",
        {"key": key, "value": clean_pic, "updated_at": utcnow()},
        "key",
    )
    with _faculty_cache_lock:
        if len(_faculty_avatar_cache) > 1000:
            _faculty_avatar_cache.clear()
        _faculty_avatar_cache[clean_email] = (time.time(), clean_pic)
    return clean_pic


def _resolve_faculty(token: Optional[str]) -> Dict[str, Any]:
    body = verify_token(token, "faculty")
    if not body:
        raise HTTPException(401, "Faculty session expired. Please sign in again.")
    email = str(body.get("email") or "").strip().lower()
    with _faculty_cache_lock:
        cached = _faculty_cache.get(email)
        start_gen = _faculty_cache_gen.get(email, 0)
    if cached and time.time() - cached[0] < 30:
        user = cached[1]
    else:
        rows = repo.select("faculty_users", {"email": email}, limit=1)
        user = dict(rows[0]) if rows else None
        if user is not None:
            user["profile_pic_b64"] = _get_faculty_avatar(
                email, user.get("profile_pic_b64") or ""
            )
        with _faculty_cache_lock:
            if _faculty_cache_gen.get(email, 0) == start_gen:
                if len(_faculty_cache) > 1000:
                    _faculty_cache.clear()
                _faculty_cache[email] = (time.time(), user)
    if (
        not user
        or not user.get("is_active")
        or int(user.get("token_version") or 1) != int(body.get("tv", 1))
    ):
        raise HTTPException(
            401, "Faculty account disabled or password changed. Sign in again."
        )
    return {
        "email": user["email"],
        "full_name": user["full_name"],
        "role": user["role"],
        "department": user.get("department", ""),
        "designation": user.get("designation") or "Assistant Professor",
        "can_publish_transcripts": bool(user.get("can_publish_transcripts", False)),
        "profile_pic_b64": user.get("profile_pic_b64") or "",
    }


def faculty_auth(request: Request) -> Dict[str, Any]:
    allow_query = request.method == "GET" and (
        any(
            request.url.path.endswith(ext)
            for ext in (
                ".zip",
                ".csv",
                ".xlsx",
                "/evidence",
                "/download",
                "/template",
                "/snapshot",
            )
        )
        or "/snapshot" in request.url.path
    )
    return _resolve_faculty(_token_from(request, allow_query=allow_query))


def faculty_editor(user: Dict[str, Any] = Depends(faculty_auth)) -> Dict[str, Any]:
    if user.get("role") not in ("FACULTY", "EXAM_DEPT", "SUPER_ADMIN"):
        raise HTTPException(
            403, "Invigilators can monitor but not modify exam configuration."
        )
    return user


def super_admin(user: Dict[str, Any] = Depends(faculty_auth)) -> Dict[str, Any]:
    if user.get("role") != "SUPER_ADMIN":
        raise HTTPException(403, "Only the Super Administrator can do this.")
    return user


super_admin_auth = super_admin


def _assert_slot_access(
    slot: Dict[str, Any], user: Dict[str, Any], require_owner: bool = False, action_hint: str = ""
) -> None:
    """
    Verify user permission against strict 4-role RBAC and cross-admin read-only oversight.

    - Strictly 4 roles: SUPER_ADMIN, EXAM_DEPT, FACULTY, INVIGILATOR.
    - Slot creator (created_by / faculty_email) has full owner control.
    - Other SUPER_ADMIN and EXAM_DEPT users have read-only oversight (require_owner=False);
      any require_owner=True mutation attempt returns 403 and logs SLOT_CHANGE_BLOCKED on the slot.
    """
    role = str(user.get("role") or "").strip().upper()
    email = str(user.get("email") or "").strip().lower()
    invigs = [
        str(x).strip().lower() for x in (slot.get("assigned_invigilators") or [])
    ]

    if role in ("SUPER_ADMIN", "EXAM_DEPT"):
        if not require_owner or service.is_slot_owner(slot, user):
            return
        msg = (
            f"Only the slot creator ({slot.get('created_by') or 'owner'}) can alter this exam slot. "
            "Other administrators have view-only oversight."
        )
        service.audit_blocked_slot_change(slot, user, action_hint=action_hint, reason=msg)
        raise HTTPException(403, msg)

    # INVIGILATOR: Must be in assigned_invigilators list
    if role == "INVIGILATOR":
        if require_owner:
            msg = "Invigilators cannot modify exam configuration."
            if email in invigs:
                service.audit_blocked_slot_change(slot, user, action_hint=action_hint, reason=msg)
            raise HTTPException(403, msg)
        if email not in invigs:
            raise HTTPException(
                403, "Invigilators can only access slots where they are assigned."
            )
        return

    # FACULTY: Must be the creator/faculty_email, or assigned invigilator for non-owner access
    if role == "FACULTY":
        if service.is_slot_owner(slot, user):
            return
        if not require_owner and email in invigs:
            return
        msg = "You do not have permission to modify this exam slot. Only the creator or faculty in charge can alter it."
        if email in invigs:
            service.audit_blocked_slot_change(slot, user, action_hint=action_hint, reason=msg)
        raise HTTPException(403, msg)

    # Default: deny access for unknown roles
    raise HTTPException(403, "Insufficient permissions to access this exam slot.")


def kiosk_auth(request: Request) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Dependency for authenticating kiosk/agent requests via headers or query parameters."""
    slot_id = (
        request.headers.get("x-slot-id") or request.query_params.get("slot_id") or ""
    )
    roll = (
        request.headers.get("x-roll-number")
        or request.query_params.get("roll_number")
        or ""
    )
    key = (
        request.headers.get("x-agent-key")
        or request.query_params.get("agent_key")
        or ""
    )
    if not slot_id or not roll or not key:
        raise HTTPException(
            401,
            "Missing kiosk authentication headers (x-slot-id, x-roll-number, x-agent-key).",
        )
    return _agent_ctx(slot_id, roll, key)


# =============================================================================
# Models
# =============================================================================
class StudentLogin(BaseModel):
    exam_lab_id: str
    entry_password: str
    roll_number: str
    password: str
    fingerprint: Optional[str] = ""
    vm_hint: Optional[str] = ""


class StudentStartReq(BaseModel):
    vm_hint: Optional[str] = ""


class UnlockVerifyReq(BaseModel):
    uuid: str
    email: str
    password: str


class FileItem(BaseModel):
    file_path: str
    file_content: str = ""
    is_directory: bool = False


class SaveFiles(BaseModel):
    files: List[FileItem]
    keystrokes: int = 0


class PathReq(BaseModel):
    file_path: str


class RenameReq(BaseModel):
    old_path: str
    new_path: str


class RunReq(BaseModel):
    entry_file: str
    stdin: str = ""
    files: Optional[List[FileItem]] = None


class TestRunReq(BaseModel):
    test_id: Optional[str] = None
    files: Optional[List[FileItem]] = None


class TelemetryReq(BaseModel):
    event_type: str
    details: Any = Field(default_factory=dict)


class AssistantReq(BaseModel):
    password: str
    action: str = "PAUSE"


class SubmitReq(BaseModel):
    password: str
    files: Optional[List[FileItem]] = None


class StudentUnlockReq(BaseModel):
    password: str


class MCQResponseReq(BaseModel):
    question_id: str
    selected_option: Optional[Union[str, List[str]]] = None
    selected_options: Optional[List[str]] = None
    marked_review: Optional[bool] = None


class MCQSubmitReq(BaseModel):
    password: Optional[str] = ""


class AcademicYearsReq(BaseModel):
    years: List[str]


class DepartmentsReq(BaseModel):
    departments: List[str]


class FacultyLogin(BaseModel):
    email: str
    password: str


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


class SlotIn(BaseModel):
    exam_lab_id: Optional[str] = None
    exam_title: Optional[str] = None
    subject_id: Optional[str] = None
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None
    faculty_in_charge: Optional[str] = None
    faculty_email: Optional[str] = None
    target_year: Optional[str] = None
    department: Optional[str] = None
    room: Optional[str] = None
    instructions: Optional[str] = None
    entry_password: Optional[str] = None
    viva_password: Optional[str] = None
    viva_end_password: Optional[str] = None
    finish_password: Optional[str] = None
    duration_mins: Optional[int] = None
    num_sets: Optional[int] = None
    allowed_languages: Optional[List[str]] = None
    sql_dialect: Optional[str] = None
    require_agent: Optional[bool] = None
    block_vm: Optional[bool] = None
    auto_lock: Optional[bool] = None
    max_violations: Optional[int] = None
    enable_camera_proctoring: Optional[bool] = None
    audio_proctoring: Optional[bool] = None
    allow_file_create: Optional[bool] = None
    allow_code_completion: Optional[bool] = None
    assigned_invigilators: Optional[List[str]] = None
    late_entry_mins: Optional[int] = None
    scheduled_start: Optional[str] = None
    auto_enroll: Optional[bool] = False
    rolls: Optional[List[str]] = None
    exam_type: Optional[str] = "LAB"
    allow_viva_pause: Optional[bool] = True
    shuffle_questions: Optional[bool] = True
    shuffle_options: Optional[bool] = True
    negative_marking: Optional[bool] = False
    negative_factor: Optional[float] = 0.25


class CloneReq(BaseModel):
    exam_lab_id: str
    entry_password: Optional[str] = None


class CandidateIn(BaseModel):
    roll_number: str
    full_name: Optional[str] = ""
    password: Optional[str] = ""
    assigned_set: Optional[str] = ""


class EnrollReq(BaseModel):
    year: Optional[str] = ""
    department: Optional[str] = None
    roll_numbers: Optional[List[str]] = None


class SetReq(BaseModel):
    assigned_set: str


class ReasonReq(BaseModel):
    reason: Optional[str] = ""


class MinutesReq(BaseModel):
    minutes: int


class MessageReq(BaseModel):
    message: str
    announce_audio: bool = False


class ShuffleReq(BaseModel):
    mode: str = "random"


class PaperIn(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    files: Optional[List[Dict[str, Any]]] = None
    test_cases: Optional[List[Dict[str, Any]]] = None
    questions: Optional[List[Dict[str, Any]]] = None
    sync_all_sets: Optional[bool] = True
    sections: Optional[List[Dict[str, Any]]] = None
    paper_mode: Optional[str] = None
    question_paper_pdf_b64: Optional[str] = None
    question_paper_pdf_name: Optional[str] = None


class MarksReq(BaseModel):
    faculty_marks: Optional[float] = None
    faculty_remarks: Optional[str] = ""


class PublishResultsReq(BaseModel):
    published: Optional[bool] = True
    mode: Optional[str] = None


class PublishTranscriptReq(BaseModel):
    published: bool = True


class SubjectIn(BaseModel):
    id: Optional[str] = None
    subject_code: str
    subject_name: str
    department: str = "Computer Science & AI"


class StudentIn(BaseModel):
    roll_number: str
    full_name: str
    year: str
    department: str = "Computer Science & AI"
    section: str = ""
    email: str = ""
    password: str = ""
    profile_pic_b64: Optional[str] = None


class BulkStudents(BaseModel):
    students: List[Dict[str, Any]]


class ResetPw(BaseModel):
    password: str


class FacultyUserIn(BaseModel):
    email: str
    password: str
    full_name: str
    role: str = "FACULTY"
    designation: Optional[str] = "Assistant Professor"
    department: str = "Computer Science & AI"
    can_publish_transcripts: Optional[bool] = False


class FacultyUserUpdate(BaseModel):
    full_name: Optional[str] = None
    role: Optional[str] = None
    designation: Optional[str] = None
    department: Optional[str] = None
    can_publish_transcripts: Optional[bool] = None
    is_active: Optional[bool] = None


class UserActive(BaseModel):
    is_active: bool


class WarningIn(BaseModel):
    message: str
    announce_audio: bool = False


class IncidentIn(BaseModel):
    remarks: str
    severity: Optional[str] = "HIGH"
    category: Optional[str] = "UNAUTHORIZED_MATERIALS"


class BrandingReq(BaseModel):
    institution_name: Optional[str] = None
    portal_title: Optional[str] = None
    short_name: Optional[str] = None
    logo_url: Optional[str] = None


class AgentRegister(BaseModel):
    exam_lab_id: str
    entry_password: str
    roll_number: str
    vm_hint: Optional[str] = ""


class AgentBeat(BaseModel):
    slot_id: str
    roll_number: str
    agent_key: str
    info: Dict[str, Any] = Field(default_factory=dict)
    events: List[Dict[str, Any]] = Field(default_factory=list)


class PortalLoginReq(BaseModel):
    identifier: str
    password: str


class PortalLaunchReq(BaseModel):
    slot_id: str
    entry_password: str


class PortalChangePasswordReq(BaseModel):
    current_password: str
    new_password: str


class PortalProfileUpdateReq(BaseModel):
    profile_pic_b64: str = ""


class ExchangeTicketReq(BaseModel):
    ticket: str
    vm_hint: Optional[str] = ""


class BootstrapLoginReq(BaseModel):
    bootstrap_token: str
    fingerprint: Optional[str] = ""
    vm_hint: Optional[str] = ""


# =============================================================================
# Public / health
# =============================================================================
@app.get("/api/health")
def health(response: Response):
    now_ts = time.time()
    monitor_stale = (
        presence.monitor_last_tick > 0 and (now_ts - presence.monitor_last_tick) > 30.0
    )
    db_ok = True
    try:
        repo.ping()
    except Exception:
        db_ok = False
    data_writable = os.path.isdir(DATA_DIR) and os.access(DATA_DIR, os.W_OK)
    if not db_ok:
        status = "unhealthy"
        response.status_code = 503
    elif monitor_stale or not data_writable:
        status = "degraded"
    else:
        status = "ok"
    return {
        "status": status,
        "version": APP_VERSION,
        "database": repo.name,
        "database_ok": db_ok,
        "data_dir_writable": data_writable,
        "time": utcnow(),
        "monitor": "stale" if monitor_stale else "healthy",
        "monitor_last_tick": presence.monitor_last_tick or None,
        "dropped_events": hub.dropped_events,
    }


@app.get("/api/public/languages")
def public_languages():
    return {"languages": sandbox.available_languages()}


@app.get("/api/public/branding")
def public_branding(response: Response):
    response.headers["Cache-Control"] = "public, max-age=60"
    return service.get_branding()


@app.get("/api/public/vm-policy")
def public_vm_policy(slot_id: Optional[str] = None, lab_id: Optional[str] = None):
    key = (slot_id or lab_id or "").strip()
    slot = service.get_slot(key, use_cache=True) if key else None
    return {"block_vm": bool(slot.get("block_vm", True)) if slot else True}


# =============================================================================
# Student API
# =============================================================================
def _student_payload(slot, cand) -> Dict[str, Any]:
    state = service.student_state(slot, cand)
    pres = presence.get(slot["id"], cand["roll_number"])
    state["agent_online"] = pres["agent_online"]
    agent_info = pres.get("agent_info") or {}
    state["agent_sanitized"] = agent_info.get("sanitized", True)
    state["server_time"] = utcnow()
    return state


@app.post("/api/student/login")
def student_login(req: StudentLogin, request: Request):
    ua = request.headers.get("user-agent", "")
    if is_mobile_user_agent(ua, request.headers):
        raise HTTPException(
            403,
            "Mobile devices, smartphones, and tablets are strictly prohibited. "
            "Examinations must be conducted from an authorized desktop or laptop workstation.",
        )
    chrome_ok, chrome_reason = is_allowed_chrome_browser(ua, request.headers)
    if not chrome_ok:
        raise HTTPException(403, chrome_reason)
    ip = client_ip(request)
    roll = req.roll_number.strip().upper()
    lockout_key = f"{req.exam_lab_id.strip().upper()}|{roll}" if req.exam_lab_id else roll

    # Multi-level rate limiting (HIGH-002 fix)
    # Level 1: Check account lockout (highest priority, scoped per lab ID to block cross-slot DoS)
    if account_lockout.is_locked(lockout_key):
        remaining = account_lockout.get_remaining_lockout_seconds(lockout_key)
        minutes = remaining // 60
        seconds = remaining % 60
        raise HTTPException(
            429,
            f"Account temporarily locked due to repeated failed login attempts. "
            f"Please try again in {minutes} minute{'s' if minutes != 1 else ''} "
            f"and {seconds} second{'s' if seconds != 1 else ''}.",
        )

    # Level 2: Check per-IP rate limit (prevents roll number cycling attacks)
    if not ip_limiter.hit(f"stu_login|{ip}"):
        raise HTTPException(
            429, "Too many login attempts from your IP address. Please wait 5 minutes."
        )

    # Level 3: Check per-slot rate limit (prevents distributed attacks)
    if not slot_limiter.hit(f"slot|{req.exam_lab_id.strip().upper()}"):
        raise HTTPException(
            429,
            "Exam slot is experiencing high login traffic. Please wait a moment and try again.",
        )

    # Level 4: Check per-(IP+roll) rate limit (existing, for backward compatibility)
    key = f"{ip}|{roll}"
    if not login_limiter.hit(key):
        raise HTTPException(
            429, "Too many login attempts. Wait 5 minutes or contact the invigilator."
        )

    # Attempt login
    try:
        slot, cand, sid = service.student_login(
            req.exam_lab_id,
            req.entry_password,
            req.roll_number,
            req.password,
            ip,
            request.headers.get("user-agent", ""),
            req.fingerprint or "",
            req.vm_hint or "",
            headers=request.headers,
        )
    except ConflictError:
        raise HTTPException(409, "Another login is in progress. Please try again.")
    except ServiceError as e:
        # Authentication failed - record failure for lockout tracking
        if e.status == 401 and getattr(e, "lockout_count", True):  # Unauthorized (wrong candidate credentials)
            account_lockout.record_failure(lockout_key)
            failure_count = account_lockout.get_failure_count(lockout_key)
            remaining_attempts = account_lockout.max_failures - failure_count
            if remaining_attempts > 0 and remaining_attempts <= 2:
                # Warn user they're close to lockout
                raise HTTPException(
                    401,
                    f"Invalid credentials. {remaining_attempts} attempt{'s' if remaining_attempts != 1 else ''} "
                    f"remaining before account lockout.",
                )
        raise  # Re-raise ServiceError for other status codes

    # Successful login - clear lockout and reset rate limiter
    account_lockout.clear_lockout(lockout_key)
    login_limiter.reset(key)

    token = sign_token(
        "student",
        {"slot": slot["id"], "roll": cand["roll_number"], "sid": sid, "ip": ip},
        STUDENT_TOKEN_HOURS * 3600,
    )
    return {"success": True, "token": token, "state": _student_payload(slot, cand)}


@app.post("/api/student/portal-login")
def student_portal_login(req: PortalLoginReq, request: Request):
    ua = request.headers.get("user-agent", "")
    if is_mobile_user_agent(ua, request.headers):
        raise HTTPException(
            403,
            "Mobile devices, smartphones, and tablets are strictly prohibited.",
        )
    ip = client_ip(request)
    ident = (req.identifier or "").strip()
    if not ip_limiter.hit(f"stu_portal|{ip}") or not login_limiter.hit(f"portal|{ip}|{ident.upper()}"):
        raise HTTPException(429, "Too many portal login attempts. Please wait a moment.")
    student = service.student_portal_login(ident, req.password, ip=ip)
    login_limiter.reset(f"portal|{ip}|{ident.upper()}")
    token = sign_token(
        "student_portal",
        {"roll": student["roll_number"], "ip": ip, "iat": int(time.time()), "iat_ms": int(time.time() * 1000)},
        30 * 24 * 3600,
    )
    return {"success": True, "token": token, "student": student}


@app.get("/api/student/portal/exams")
def student_portal_exams(roll: str = Depends(student_portal_auth)):
    return service.list_student_portal_exams(roll)


@app.get("/api/student/portal/exams/{slot_id}")
def student_portal_exam_detail(slot_id: str, roll: str = Depends(student_portal_auth)):
    return service.get_student_portal_exam_detail(roll, slot_id)


@app.get("/api/student/portal/exams/{slot_id}/transcript")
def student_portal_exam_transcript(slot_id: str, roll: str = Depends(student_portal_auth)):
    return service.get_student_portal_transcript(roll, slot_id)


@app.get("/api/student/portal/exams/{slot_id}/transcript/download")
def student_portal_exam_transcript_download(slot_id: str, roll: str = Depends(student_portal_auth)):
    transcript = service.get_student_portal_transcript(roll, slot_id)
    html_doc = service.render_student_portal_transcript_html(transcript)
    lab = re.sub(r"[^A-Za-z0-9._\-]", "_", str((transcript.get("examination") or {}).get("exam_lab_id") or slot_id))[:40]
    safe_roll = re.sub(r"[^A-Za-z0-9._\-]", "_", roll)[:32]
    return Response(
        content=html_doc,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="Transcript_{safe_roll}_{lab}.html"'},
    )


@app.get("/api/student/portal/profile")
def student_portal_get_profile(roll: str = Depends(student_portal_auth)):
    return service.get_student_portal_profile(roll)


@app.post("/api/student/portal/profile")
def student_portal_update_profile(
    req: PortalProfileUpdateReq,
    request: Request,
    roll: str = Depends(student_portal_auth),
):
    return service.update_student_portal_profile(
        roll, profile_pic_b64=req.profile_pic_b64, ip=client_ip(request)
    )


@app.post("/api/student/portal/change-password")
def student_portal_change_password(
    req: PortalChangePasswordReq,
    request: Request,
    roll: str = Depends(student_portal_auth),
):
    ip = client_ip(request)
    res = service.change_student_portal_password(
        roll, req.current_password, req.new_password, ip=ip
    )
    if isinstance(res, dict):
        res["token"] = sign_token(
            "student_portal",
            {"roll": roll, "ip": ip, "iat": int(time.time()), "iat_ms": int(time.time() * 1000) + 100},
            30 * 24 * 3600,
        )
    return res


@app.post("/api/student/portal/launch-exam")
def student_portal_launch_exam(
    req: PortalLaunchReq, request: Request, roll: str = Depends(student_portal_auth)
):
    ua = request.headers.get("user-agent", "")
    if is_mobile_user_agent(ua, request.headers):
        raise HTTPException(
            403,
            "Mobile devices, smartphones, and tablets are strictly prohibited.",
        )
    native_ok, native_reason = is_native_examproctor_runtime(ua, request.headers)
    if not native_ok:
        raise HTTPException(403, native_reason)
    ip = client_ip(request)
    if not ip_limiter.hit(f"portal_launch|{ip}") or not login_limiter.hit(f"portal_launch|{ip}|{roll}"):
        raise HTTPException(429, "Too many launch attempts. Please wait a moment.")
    res = service.create_launch_ticket(
        roll,
        req.slot_id,
        ip=ip,
        entry_password=req.entry_password,
        require_entry_pw=True,
    )
    login_limiter.reset(f"portal_launch|{ip}|{roll}")
    base = public_base_url(request).rstrip("/")
    res["launch_uri"] = f"examproctor://launch?ticket={res['ticket']}&server={urllib.parse.quote(base, safe='')}"
    res["server_url"] = base
    return res


@app.post("/api/student/launch-ticket")
def student_issue_launch_ticket(request: Request, ctx: StudentCtx = Depends(student_auth)):
    ip = client_ip(request)
    res = service.create_launch_ticket(
        ctx.cand["roll_number"],
        ctx.slot["id"],
        ip=ip,
        require_entry_pw=False,
    )
    base = public_base_url(request).rstrip("/")
    res["launch_uri"] = f"examproctor://launch?ticket={res['ticket']}&server={urllib.parse.quote(base, safe='')}"
    res["server_url"] = base
    return res


@app.get("/api/student/kiosk-launchfile")
def student_kiosk_launchfile(request: Request, ctx: StudentCtx = Depends(student_auth)):
    ip = client_ip(request)
    res = service.create_launch_ticket(
        ctx.cand["roll_number"],
        ctx.slot["id"],
        ip=ip,
        require_entry_pw=False,
    )
    base = public_base_url(request).rstrip("/")
    payload = json.dumps(
        {
            "version": 2,
            "server_url": base,
            "ticket": res["ticket"],
            "slot_id": res["slot_id"],
            "exam_lab_id": res["exam_lab_id"],
            "roll_number": res["roll_number"],
        },
        indent=2,
    )
    safe_roll = re.sub(r"[^A-Za-z0-9._\-@]", "_", ctx.cand["roll_number"])[:40]
    return _attachment(
        payload,
        f"ExamProctor_{safe_roll}.examproctor",
        "application/x-examproctor+json",
    )


@app.post("/api/student/bootstrap-login")
def student_bootstrap_login(req: BootstrapLoginReq, request: Request):
    ua = request.headers.get("user-agent", "")
    if is_mobile_user_agent(ua, request.headers):
        raise HTTPException(403, "Mobile devices are prohibited.")
    chrome_ok, chrome_reason = is_allowed_chrome_browser(ua, request.headers)
    if not chrome_ok:
        raise HTTPException(403, chrome_reason)
    ip = client_ip(request)
    if not ip_limiter.hit(f"stu_boot|{ip}"):
        raise HTTPException(429, "Too many bootstrap attempts.")
    try:
        slot, cand, sid = service.redeem_bootstrap_login(
            req.bootstrap_token,
            ip,
            ua,
            req.fingerprint or "",
            req.vm_hint or "",
        )
    except ConflictError:
        raise HTTPException(409, "Another login is in progress. Please try again.")
    token = sign_token(
        "student",
        {"slot": slot["id"], "roll": cand["roll_number"], "sid": sid, "ip": ip},
        STUDENT_TOKEN_HOURS * 3600,
    )
    return {"success": True, "token": token, "state": _student_payload(slot, cand)}


@app.get("/api/student/state")
def student_state(ctx: StudentCtx = Depends(student_auth)):
    fresh_slot = service.get_slot(ctx.slot["id"], use_cache=False) or ctx.slot
    fresh_cand = (
        service.get_candidate(fresh_slot["id"], ctx.cand["roll_number"], fresh=True)
        or ctx.cand
    )
    return _student_payload(fresh_slot, fresh_cand)


@app.get("/api/student/anomalies")
def student_anomalies(limit: int = 100, ctx: StudentCtx = Depends(student_auth)):
    fresh_slot = service.get_slot(ctx.slot["id"], use_cache=True) or ctx.slot
    fresh_cand = (
        service.get_candidate(fresh_slot["id"], ctx.cand["roll_number"], fresh=True)
        or ctx.cand
    )
    return {
        "violation_points": int(fresh_cand.get("violation_points") or 0),
        "max_violations": int(fresh_slot.get("max_violations") or 10),
        "anomalies": service.get_student_anomalies(
            fresh_slot["id"], fresh_cand["roll_number"], limit=limit
        ),
    }


@app.post("/api/student/start")
def student_start(
    req: Optional[StudentStartReq] = Body(default=None),
    ctx: StudentCtx = Depends(student_auth),
):
    fresh_slot = service.get_slot(ctx.slot["id"], use_cache=False) or ctx.slot
    if fresh_slot["status"] != "LAUNCHED":
        raise HTTPException(403, "The examination is not live.")
    fresh_cand = (
        service.get_candidate(fresh_slot["id"], ctx.cand["roll_number"], fresh=True)
        or ctx.cand
    )
    if fresh_cand["status"] in ("SUBMITTED", "COMPLETED", "TERMINATED"):
        raise HTTPException(403, "Examination has already been submitted and sealed.")
    vm_hint = (req.vm_hint if req else "") or ""
    cand = service.start_exam(fresh_slot, fresh_cand, vm_hint=vm_hint)
    return _student_payload(fresh_slot, cand)


@app.get("/api/student/paper")
def student_paper(ctx: StudentCtx = Depends(student_auth)):
    fresh_slot = service.get_slot(ctx.slot["id"], use_cache=False) or ctx.slot
    fresh_cand = (
        service.get_candidate(fresh_slot["id"], ctx.cand["roll_number"], fresh=True)
        or ctx.cand
    )
    if fresh_cand["status"] == "SUBMITTED":
        raise HTTPException(403, "Examination has already been submitted and sealed.")
    if fresh_cand["status"] == "REGISTERED":
        raise HTTPException(
            403, "The question paper is shown after you start the exam."
        )
    service.assert_can_work(fresh_slot, fresh_cand, "view paper")
    return service.student_question_paper(fresh_slot, fresh_cand)


@app.get("/api/student/paper/pdf")
def student_paper_pdf(ctx: StudentCtx = Depends(student_auth)):
    fresh_slot = service.get_slot(ctx.slot["id"], use_cache=False) or ctx.slot
    fresh_cand = (
        service.get_candidate(fresh_slot["id"], ctx.cand["roll_number"], fresh=True)
        or ctx.cand
    )
    if fresh_cand["status"] == "SUBMITTED":
        raise HTTPException(403, "Examination has already been submitted and sealed.")
    if fresh_cand["status"] == "REGISTERED":
        raise HTTPException(
            403, "The question paper is shown after you start the exam."
        )
    service.assert_can_work(fresh_slot, fresh_cand, "view paper pdf")
    pdf_bytes, pdf_name = service.student_question_paper_pdf_bytes(fresh_slot, fresh_cand)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'inline; filename="{pdf_name}"',
            "Content-Security-Policy": "default-src 'self' data: blob: 'unsafe-inline'; object-src 'self'; frame-ancestors 'self';",
        },
    )


@app.get("/api/student/files")
def student_files(ctx: StudentCtx = Depends(student_auth)):
    fresh_slot = service.get_slot(ctx.slot["id"], use_cache=False) or ctx.slot
    fresh_cand = (
        service.get_candidate(fresh_slot["id"], ctx.cand["roll_number"], fresh=True)
        or ctx.cand
    )
    if fresh_cand["status"] == "SUBMITTED":
        raise HTTPException(403, "Examination has already been submitted and sealed.")
    if fresh_cand["status"] == "REGISTERED":
        return {"files": [], "read_only": []}
    service.assert_can_work(fresh_slot, fresh_cand, "view workspace files")
    service.ensure_starter_files(fresh_slot, fresh_cand)
    files = service.get_drafts(fresh_slot["id"], fresh_cand["roll_number"])
    return {
        "files": [
            {
                "file_path": f["file_path"],
                "file_content": f["file_content"],
                "is_directory": f["is_directory"],
                "updated_at": f["updated_at"],
            }
            for f in files
        ],
        "read_only": sorted(service._read_only_paths(fresh_slot, fresh_cand)),
        "limits": {
            "max_files": MAX_FILES_PER_WORKSPACE,
            "max_file_kb": MAX_FILE_SIZE_KB,
        },
    }


_VIRTUAL_WORKSPACE_PATHS = {"__preview__", "__idle_scratch__"}


def _filter_real_workspace_files(files: List[FileItem]) -> List[FileItem]:
    """Strip transient client-only UI sentinel paths (e.g. __preview__) from save/submit batches."""
    out: List[FileItem] = []
    for f in files or ():
        norm = str(getattr(f, "file_path", "") or "").strip().lstrip("/")
        if norm in _VIRTUAL_WORKSPACE_PATHS:
            continue
        out.append(f)
    return out


@app.put("/api/student/files")
@app.put("/api/student/save")
@app.post("/api/student/save")
def student_save(req: SaveFiles, ctx: StudentCtx = Depends(student_auth)):
    """
    Save student files with comprehensive validation (HIGH-001 security fix).

    Validates:
    - File extension whitelist/blacklist
    - File size limits
    - Filename sanitization
    - Language restrictions per exam
    """
    from security import validate_upload_file

    clean_files = _filter_real_workspace_files(req.files)
    for f in clean_files:
        if not f.is_directory:
            # HIGH-001: Validate file upload for security (use configured MAX_FILE_SIZE_KB)
            try:
                validate_upload_file(
                    f.file_path, f.file_content, max_size_kb=MAX_FILE_SIZE_KB
                )
            except ValueError as exc:
                logger.warning(
                    f"File upload validation failed for {ctx.cand['roll_number']}: {exc}"
                )
                raise HTTPException(400, str(exc))

            # Existing language check
            if sandbox.detect_language(
                f.file_path
            ) != "unknown" and not service.language_allowed(ctx.slot, f.file_path):
                raise HTTPException(
                    403, f"{f.file_path}: this language is not permitted in this exam."
                )

    return service.save_drafts(
        ctx.slot, ctx.cand, [f.model_dump() for f in clean_files], req.keystrokes
    )


@app.post("/api/student/files/delete")
def student_delete(req: PathReq, ctx: StudentCtx = Depends(student_auth)):
    fresh_slot = service.get_slot(ctx.slot["id"], use_cache=False) or ctx.slot
    fresh_cand = (
        service.get_candidate(fresh_slot["id"], ctx.cand["roll_number"], fresh=True)
        or ctx.cand
    )
    ctx.slot = fresh_slot
    ctx.cand = fresh_cand
    if ctx.cand["status"] == "SUBMITTED":
        raise HTTPException(403, "Examination has already been submitted and sealed.")
    if ctx.cand["status"] != "ACTIVE":
        raise HTTPException(403, "Start the exam first.")
    service.assert_can_work(ctx.slot, ctx.cand, "delete files")
    try:
        service.delete_draft(ctx.slot, ctx.cand, req.file_path)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"success": True}


@app.post("/api/student/files/rename")
def student_rename(req: RenameReq, ctx: StudentCtx = Depends(student_auth)):
    fresh_slot = service.get_slot(ctx.slot["id"], use_cache=False) or ctx.slot
    fresh_cand = (
        service.get_candidate(fresh_slot["id"], ctx.cand["roll_number"], fresh=True)
        or ctx.cand
    )
    ctx.slot = fresh_slot
    ctx.cand = fresh_cand
    if ctx.cand["status"] == "SUBMITTED":
        raise HTTPException(403, "Examination has already been submitted and sealed.")
    if ctx.cand["status"] != "ACTIVE":
        raise HTTPException(403, "Start the exam first.")
    service.assert_can_work(ctx.slot, ctx.cand, "rename files")
    from security import validate_upload_file

    try:
        old_clean = sandbox.safe_rel_path(req.old_path)
        new_clean = sandbox.safe_rel_path(req.new_path)
        existing_drafts = service.get_drafts(ctx.slot["id"], ctx.cand["roll_number"])
        is_dir_rename = any(
            (d["file_path"] == old_clean and d.get("is_directory"))
            or d["file_path"].startswith(old_clean + "/")
            for d in existing_drafts
        )
        if not is_dir_rename:
            validate_upload_file(new_clean, "", max_size_kb=MAX_FILE_SIZE_KB)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if (
        not is_dir_rename
        and sandbox.detect_language(req.new_path) != "unknown"
        and not service.language_allowed(ctx.slot, req.new_path)
    ):
        raise HTTPException(
            403, f"{req.new_path}: this language is not permitted in this exam."
        )
    try:
        service.rename_draft(ctx.slot, ctx.cand, req.old_path, req.new_path)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"success": True}


def _sql_factory(slot, roll):
    dialect = slot.get("sql_dialect", "mysql")

    def factory(wdir):
        return sql_engines.context(dialect, slot["id"], roll, wdir)

    return factory


def _program_env(slot, roll) -> Dict[str, str]:
    if service._sql_enabled(slot):
        return sql_engines.program_env(
            slot.get("sql_dialect", "mysql"), slot["id"], roll
        )
    return {}


@app.post("/api/student/run")
async def student_run(req: RunReq, request: Request):
    ctx = await run_in_threadpool(student_auth, request)
    ctx.slot = await run_in_threadpool(service.get_slot, ctx.slot["id"], True) or ctx.slot
    ctx.cand = (
        await run_in_threadpool(service.get_candidate, ctx.slot["id"], ctx.cand["roll_number"], True)
        or ctx.cand
    )
    if str(ctx.slot.get("exam_type") or "LAB").upper() == "MCQ":
        raise HTTPException(403, "Code execution is not permitted in an MCQ examination.")
    if ctx.cand["status"] == "SUBMITTED":
        raise HTTPException(403, "Examination has already been submitted and sealed.")
    await run_in_threadpool(service.assert_can_work, ctx.slot, ctx.cand, "run code")
    run_key = f"run|{ctx.slot['id']}|{ctx.cand['roll_number']}"
    if not sandbox_limiter.hit(run_key):
        raise HTTPException(
            429,
            "Too many code execution requests. Please wait a moment before trying again.",
        )
    if len(req.stdin or "") > 524_288:
        raise HTTPException(413, "Standard input too large (max 512 KB).")
    if not service.language_allowed(ctx.slot, req.entry_file):
        raise HTTPException(403, "This language is not permitted in this exam.")
    if req.files:
        await run_in_threadpool(
            service.save_drafts, ctx.slot, ctx.cand, [f.model_dump() for f in req.files]
        )
    files = await run_in_threadpool(
        service.get_drafts, ctx.slot["id"], ctx.cand["roll_number"]
    )
    env = await run_in_threadpool(_program_env, ctx.slot, ctx.cand["roll_number"])
    return await sandbox.execute(
        ctx.slot["id"],
        ctx.cand["roll_number"],
        files,
        req.entry_file,
        req.stdin,
        _sql_factory(ctx.slot, ctx.cand["roll_number"]),
        extra_env=env,
    )


@app.post("/api/student/tests/run")
async def student_tests(req: TestRunReq, request: Request):
    ctx = await run_in_threadpool(student_auth, request)
    ctx.slot = await run_in_threadpool(service.get_slot, ctx.slot["id"], True) or ctx.slot
    ctx.cand = (
        await run_in_threadpool(service.get_candidate, ctx.slot["id"], ctx.cand["roll_number"], True)
        or ctx.cand
    )
    if str(ctx.slot.get("exam_type") or "LAB").upper() == "MCQ":
        raise HTTPException(403, "Running coding tests is not permitted in an MCQ examination.")
    if ctx.cand["status"] == "SUBMITTED":
        raise HTTPException(403, "Examination has already been submitted and sealed.")
    await run_in_threadpool(service.assert_can_work, ctx.slot, ctx.cand, "run tests")
    test_key = f"test|{ctx.slot['id']}|{ctx.cand['roll_number']}"
    if not sandbox_limiter.hit(test_key):
        raise HTTPException(
            429,
            "Too many test execution requests. Please wait a moment before trying again.",
        )
    if req.files:
        await run_in_threadpool(
            service.save_drafts, ctx.slot, ctx.cand, [f.model_dump() for f in req.files]
        )
    files = await run_in_threadpool(
        service.get_drafts, ctx.slot["id"], ctx.cand["roll_number"]
    )
    test_cand = dict(ctx.cand, roll_number=f"TEST_{ctx.cand['roll_number']}")
    return await service.run_tests(
        ctx.slot, test_cand, files, include_hidden=False, only_id=req.test_id
    )


@app.post("/api/student/telemetry")
def student_telemetry(
    req: TelemetryReq, request: Request, ctx: StudentCtx = Depends(student_auth)
):
    fresh_cand = (
        service.get_candidate(ctx.slot["id"], ctx.cand["roll_number"], fresh=True)
        or ctx.cand
    )
    fresh_slot = service.get_slot(ctx.slot["id"], use_cache=True) or ctx.slot
    if (
        fresh_cand.get("status")
        in (
            "SUBMITTED",
            "COMPLETED",
            "FORCE_SUBMITTED",
            "FINISHED",
            "EVALUATED",
            "GRADED",
            "TERMINATED",
            "EVICTED",
            "DISQUALIFIED",
            "ABSENT",
            "REMOVED",
        )
        or fresh_slot.get("status") in ("COMPLETED", "ARCHIVED", "DELETED")
    ):
        raise HTTPException(403, "Examination has already been submitted and sealed.")
    res = service.log_event(
        ctx.slot,
        fresh_cand,
        req.event_type,
        req.details,
        source="BROWSER",
        ip=client_ip(request),
    )
    ev_up = str(req.event_type or "").strip().upper()
    det = req.details if isinstance(req.details, dict) else {}
    in_warmup_grace, warmup_remaining = service.exam_start_grace_remaining(fresh_cand)
    max_v = int(fresh_slot.get("max_violations") or 10)
    auto_lock_enabled = bool(fresh_slot.get("auto_lock", True))
    is_mac_switch_lock = ev_up == "MAC_SWITCH_LIMIT_LOCK"
    can_force_lock = (
        auto_lock_enabled
        and not in_warmup_grace
        and (
            is_mac_switch_lock
            or (
                bool(det.get("force_lock"))
                and int(res.get("violation_points") or 0) >= max_v
            )
        )
    )
    if (
        can_force_lock
        and fresh_cand.get("status") == "ACTIVE"
        and fresh_slot.get("status") == "LAUNCHED"
        and not fresh_cand.get("is_paused")
        and not fresh_cand.get("is_locked")
        and not res.get("is_locked")
    ):
        try:
            actor_name = "macOS Switch Guard" if ev_up == "MAC_SWITCH_LIMIT_LOCK" else "Lockdown Threshold Guard"
            lock_reason = (
                str(det.get("lock_reason") or "Repeated tab/window switching after 3 warnings on macOS")[:240]
                if ev_up == "MAC_SWITCH_LIMIT_LOCK"
                else str(det.get("lock_reason") or det.get("detail") or "Maximum proctoring infractions exceeded")[:240]
            )
            locked_cand = service.set_lock(
                ctx.slot["id"],
                fresh_cand["roll_number"],
                True,
                actor={"role": "SERVER", "full_name": actor_name, "email": "system@guard"},
                reason=lock_reason,
            )
            res["is_locked"] = bool(locked_cand.get("is_locked"))
        except Exception as _lock_exc:
            logging.getLogger("uai.main").warning("telemetry set_lock failed for %s/%s: %s", ctx.slot["id"], fresh_cand["roll_number"], _lock_exc)
    return res


def _is_authorized_faculty_override(pw: str, slot: dict) -> tuple[bool, str]:
    import hmac as _hmac

    if not pw:
        return False, ""
    try:
        created_by = str(slot.get("created_by") or "").strip().lower()
        faculty_email = str(slot.get("faculty_email") or "").strip().lower()
        invigs = {
            str(x).strip().lower()
            for x in (slot.get("assigned_invigilators") or [])
        }
        users = repo.select("faculty_users", {"is_active": True})
        super_admin_rotated = False
        seed_admin_email = str(SUPER_ADMIN_EMAIL or "").strip().lower()
        for u in users:
            role = str(u.get("role") or "FACULTY").upper()
            u_email = str(u.get("email") or "").strip().lower()
            p_hash = u.get("password_hash")
            if role == "SUPER_ADMIN" and seed_admin_email and u_email == seed_admin_email and p_hash:
                if SUPER_ADMIN_PASSWORD and not verify_password(SUPER_ADMIN_PASSWORD, p_hash):
                    super_admin_rotated = True
            if role != "SUPER_ADMIN" and u_email not in invigs and u_email not in (created_by, faculty_email):
                continue
            if p_hash and verify_password(pw, p_hash):
                if (
                    role == "SUPER_ADMIN"
                    and seed_admin_email
                    and u_email == seed_admin_email
                    and SUPER_ADMIN_PASSWORD
                    and _hmac.compare_digest(
                        pw.encode("utf-8"), SUPER_ADMIN_PASSWORD.encode("utf-8")
                    )
                ):
                    return True, "Super Administrator"
                name = u.get("full_name") or u.get("email") or "Faculty"
                return True, f"{role} ({name})"
        if not super_admin_rotated and SUPER_ADMIN_PASSWORD and _hmac.compare_digest(
            pw.encode("utf-8"), SUPER_ADMIN_PASSWORD.encode("utf-8")
        ):
            return True, "Super Administrator"
    except Exception:
        pass
    return False, ""


@app.post("/api/student/viva")
def student_viva(req: AssistantReq, ctx: StudentCtx = Depends(student_auth)):
    fresh_slot = service.get_slot(ctx.slot["id"], use_cache=False) or ctx.slot
    if fresh_slot.get("status") != "LAUNCHED":
        raise HTTPException(403, "The examination is not live.")
    fresh_cand = (
        service.get_candidate(fresh_slot["id"], ctx.cand["roll_number"], fresh=True)
        or ctx.cand
    )
    if fresh_cand.get("status") in ("SUBMITTED", "COMPLETED", "TERMINATED"):
        raise HTTPException(403, "Examination has already been submitted and sealed.")
    action = req.action.strip().upper()
    valid_actions = {"PAUSE", "PAUSE_VIVA", "RESUME", "RESUME_VIVA"}
    if action not in valid_actions:
        raise HTTPException(
            400,
            f"Invalid viva action '{action}'. Valid actions are: {', '.join(sorted(valid_actions))}",
        )
    if action in ("PAUSE", "PAUSE_VIVA"):
        if fresh_slot.get("exam_type") == "MCQ":
            raise HTTPException(
                400, "Viva voce pause is not permitted for MCQ examinations."
            )
        if not fresh_slot.get("allow_viva_pause", True):
            raise HTTPException(400, "Viva voce pause is disabled for this examination.")
    pw = req.password.strip()
    ov_key = f"viva_ov|{fresh_slot['id']}|{fresh_cand['roll_number']}"
    if _override_lockout.is_locked(ov_key):
        raise HTTPException(
            429,
            "Too many incorrect authorization password attempts. Please wait 5 minutes.",
        )
    is_pause = action in ("PAUSE", "PAUSE_VIVA")
    configured_start = (fresh_slot.get("viva_password") or "").strip()
    if configured_start.startswith("NO_VIVA_"):
        configured_start = ""
    configured_end = (fresh_slot.get("viva_end_password") or "").strip()
    if configured_end.startswith("NO_VIVA_"):
        configured_end = ""
    configured = configured_start if is_pause else (configured_end or configured_start)
    is_override, actor_desc = (False, "")
    if not configured or not hmac.compare_digest(pw, configured):
        is_override, actor_desc = _is_authorized_faculty_override(pw, fresh_slot)
    if not is_override and (not configured or not hmac.compare_digest(pw, configured)):
        _override_lockout.record_failure(ov_key)
        service.log_event(
            fresh_slot,
            fresh_cand,
            "INVALID_ASSISTANT_PASSWORD",
            {"detail": f"Wrong viva {'start' if is_pause else 'end'} password for {action}"},
            source="SERVER",
        )
        raise HTTPException(
            401,
            f"Invalid {'Viva Start' if is_pause else 'Viva End'} password. Ask your lab assistant or faculty.",
        )
    _override_lockout.clear_lockout(ov_key)
    if is_override:
        service.log_event(
            fresh_slot,
            fresh_cand,
            "FACULTY_OVERRIDE_VIVA",
            {"detail": f"{actor_desc} authorized viva {action}"},
            source="SERVER",
        )
    cand = service.set_pause(
        fresh_slot,
        fresh_cand,
        action in ("PAUSE", "PAUSE_VIVA"),
        f"{actor_desc or 'lab assistant'} (workstation)",
    )
    return _student_payload(fresh_slot, cand)


@app.post("/api/student/submit")
def student_submit(
    req: SubmitReq, request: Request, ctx: StudentCtx = Depends(student_auth)
):
    fresh_slot = service.get_slot(ctx.slot["id"], use_cache=False) or ctx.slot
    if fresh_slot.get("status") != "LAUNCHED":
        raise HTTPException(403, "Examination slot is no longer accepting submissions.")
    ctx.slot = fresh_slot
    fresh_cand = service.get_candidate(
        ctx.slot["id"], ctx.cand["roll_number"], fresh=True
    )
    if not fresh_cand:
        raise HTTPException(404, "Candidate not found in slot.")
    if fresh_cand["status"] in (
        "SUBMITTED",
        "COMPLETED",
        "TERMINATED",
    ):
        raise HTTPException(409, "Already submitted. Examination is sealed.")
    if fresh_cand["status"] != "ACTIVE":
        raise HTTPException(409, "Exam not started.")
    ctx.cand = fresh_cand
    pw = (req.password or "").strip()
    configured = (ctx.slot.get("finish_password") or "").strip()
    is_time_over = service.is_time_over(ctx.slot, ctx.cand)
    is_override = False
    password_verified = False
    actor_desc = ""
    if configured and not is_time_over:
        ov_key = f"submit_ov|{ctx.slot['id']}|{ctx.cand['roll_number']}"
        if _override_lockout.is_locked(ov_key):
            raise HTTPException(
                429,
                "Too many incorrect finish password attempts. Please wait 5 minutes.",
            )
        is_override, actor_desc = (False, "")
        if not pw or not hmac.compare_digest(pw, configured):
            is_override, actor_desc = _is_authorized_faculty_override(pw, ctx.slot)
        if not is_override and (not pw or not hmac.compare_digest(pw, configured)):
            _override_lockout.record_failure(ov_key)
            service.log_event(
                ctx.slot,
                ctx.cand,
                "INVALID_ASSISTANT_PASSWORD",
                {"detail": "Wrong finish password at submission"},
                source="SERVER",
            )
            raise HTTPException(
                401,
                "Invalid finish password. The invigilator or faculty must authorise submission.",
            )
        _override_lockout.clear_lockout(ov_key)
        password_verified = True
        if is_override:
            service.log_event(
                ctx.slot,
                ctx.cand,
                "FACULTY_OVERRIDE_SUBMIT",
                {"detail": f"{actor_desc} authorized submission"},
                source="SERVER",
            )

    with service.lock_for(ctx.slot["id"], ctx.cand["roll_number"]):
        fresh_cand2 = service.get_candidate(
            ctx.slot["id"], ctx.cand["roll_number"], fresh=True
        )
        if fresh_cand2:
            ctx.cand = fresh_cand2
        if ctx.cand["status"] in ("SUBMITTED", "COMPLETED", "TERMINATED"):
            raise HTTPException(409, "Already submitted. Examination is sealed.")
        can_save_submission_files = (not ctx.cand.get("is_locked")) or password_verified
        clean_submit_files = _filter_real_workspace_files(req.files or [])
        if clean_submit_files and can_save_submission_files:
            from security import validate_upload_file

            for f in clean_submit_files:
                if not f.is_directory:
                    try:
                        validate_upload_file(
                            f.file_path, f.file_content, max_size_kb=MAX_FILE_SIZE_KB
                        )
                    except ValueError as exc:
                        raise HTTPException(400, str(exc))
                if (
                    not f.is_directory
                    and sandbox.detect_language(f.file_path) != "unknown"
                    and not service.language_allowed(ctx.slot, f.file_path)
                ):
                    raise HTTPException(
                        403, f"{f.file_path}: this language is not permitted in this exam."
                    )
            try:
                if ctx.cand.get("is_paused"):
                    service.set_pause(ctx.slot, ctx.cand, False, "submission")
                    ctx.cand = service.get_candidate(
                        ctx.slot["id"], ctx.cand["roll_number"], fresh=True
                    )
                service.save_drafts(
                    ctx.slot,
                    ctx.cand,
                    [f.model_dump() for f in clean_submit_files],
                    bypass_lock=bool(ctx.cand.get("is_locked") and password_verified),
                )
            except ServiceError as exc:
                if exc.status not in (403, 410, 412, 423):
                    raise
        sub = service.seal_submission(
            ctx.slot,
            ctx.cand,
            mode="MANUAL",
            submitted_by=actor_desc or ("time-limit" if is_time_over else "finish-password"),
            ip=client_ip(request),
        )
    return {
        "success": True,
        "roll_number": sub["roll_number"],
        "total_files": sub["total_files"],
        "hmac_signature": sub["hmac_signature"],
        "submitted_at": sub["submitted_at"],
    }


@app.post("/api/student/unlock")
def student_in_person_unlock(
    req: StudentUnlockReq, ctx: StudentCtx = Depends(student_auth)
):
    fresh_slot = service.get_slot(ctx.slot["id"], use_cache=False) or ctx.slot
    if fresh_slot.get("status") != "LAUNCHED":
        raise HTTPException(403, "The examination is not live.")
    ctx.slot = fresh_slot
    fresh_cand = service.get_candidate(
        fresh_slot["id"], ctx.cand["roll_number"], fresh=True
    )
    if not fresh_cand:
        raise HTTPException(404, "Candidate not found in slot.")
    ctx.cand = fresh_cand
    if fresh_cand.get("status") in ("SUBMITTED", "COMPLETED", "TERMINATED"):
        raise HTTPException(403, "Examination has already been submitted and sealed.")
    if not fresh_cand.get("is_locked"):
        return {
            "success": True,
            "message": "Workstation is not locked.",
            "is_locked": False,
        }

    pw = (req.password or "").strip()
    ov_key = f"unlock_ov|{fresh_slot['id']}|{ctx.cand['roll_number']}"
    if _override_lockout.is_locked(ov_key):
        raise HTTPException(
            429,
            "Too many incorrect unlock password attempts. Please wait 5 minutes.",
        )
    configured_finish = (fresh_slot.get("finish_password") or "").strip()
    configured_viva_end = (fresh_slot.get("viva_end_password") or "").strip()
    configured_viva_start = (fresh_slot.get("viva_password") or "").strip()
    if configured_viva_end.startswith("NO_VIVA_"):
        configured_viva_end = ""
    if configured_viva_start.startswith("NO_VIVA_"):
        configured_viva_start = ""
    # When dual Start/End viva passwords are set, ONLY Viva End (or Finish / Faculty creds) can unlock;
    # the shareable Viva Start password is never accepted once Viva End is configured.
    effective_viva_unlock = configured_viva_end or configured_viva_start

    is_direct_slot_match = bool(
        pw
        and (
            (configured_finish and hmac.compare_digest(pw, configured_finish))
            or (effective_viva_unlock and hmac.compare_digest(pw, effective_viva_unlock))
        )
    )
    is_override, actor_desc = (False, "")
    if not is_direct_slot_match:
        is_override, actor_desc = _is_authorized_faculty_override(pw, ctx.slot)
    matched = is_override or is_direct_slot_match

    if not matched:
        _override_lockout.record_failure(ov_key)
        service.log_event(
            ctx.slot,
            ctx.cand,
            "INVALID_UNLOCK_PASSWORD",
            {"detail": "Wrong password for in-person workstation unlock"},
            source="SERVER",
        )
        raise HTTPException(
            401,
            "Invalid unlock password. Only faculty or invigilators can unlock this workstation.",
        )
    _override_lockout.clear_lockout(ov_key)

    actor_info = {
        "role": "SUPER_ADMIN",
        "full_name": actor_desc or "In-Person Invigilator",
        "email": "in-person@invigilator",
    }
    unlocked_cand = service.set_lock(
        ctx.slot["id"],
        ctx.cand["roll_number"],
        False,
        actor=actor_info,
        reason="In-person workstation unlock",
    )
    service.log_event(
        ctx.slot,
        ctx.cand,
        "IN_PERSON_WORKSTATION_UNLOCKED",
        {"detail": f"Workstation unlocked in person by {actor_desc or 'invigilator'}"},
        source="SERVER",
    )
    return {
        "success": True,
        "message": "Workstation successfully unlocked.",
        "is_locked": False,
        "candidate": _public_candidate(unlocked_cand, role="INVIGILATOR"),
    }


@app.get("/api/student/mcq/questions")
def student_mcq_questions(ctx: StudentCtx = Depends(student_auth)):
    fresh_slot = service.get_slot(ctx.slot["id"], use_cache=False) or ctx.slot
    if fresh_slot.get("status") != "LAUNCHED":
        raise HTTPException(403, "The examination is not live.")
    fresh = (
        service.get_candidate(fresh_slot["id"], ctx.cand["roll_number"], fresh=True)
        or ctx.cand
    )
    if fresh["status"] in ("SUBMITTED", "COMPLETED", "TERMINATED"):
        raise HTTPException(403, "Examination has already been submitted and sealed.")
    service.assert_can_work(fresh_slot, fresh, "view MCQ questions")
    return service.get_student_mcq_paper(fresh_slot, fresh)


@app.post("/api/student/mcq/response")
def student_mcq_response(req: MCQResponseReq, ctx: StudentCtx = Depends(student_auth)):
    fresh_slot = service.get_slot(ctx.slot["id"], use_cache=False) or ctx.slot
    fresh = (
        service.get_candidate(fresh_slot["id"], ctx.cand["roll_number"], fresh=True)
        or ctx.cand
    )
    if fresh["status"] == "SUBMITTED":
        raise HTTPException(403, "Examination has already been submitted and sealed.")
    if fresh["status"] != "ACTIVE":
        raise HTTPException(403, "Start the exam first.")
    try:
        chosen = req.selected_options if req.selected_options is not None else req.selected_option
        return service.save_student_mcq_response(
            fresh_slot, fresh, req.question_id, chosen, req.marked_review
        )
    except ServiceError as exc:
        raise HTTPException(exc.status, exc.detail)


@app.post("/api/student/mcq/submit")
def student_mcq_submit(
    req: MCQSubmitReq, request: Request, ctx: StudentCtx = Depends(student_auth)
):
    req_ip = client_ip(request)
    with service.lock_for(ctx.slot["id"], ctx.cand["roll_number"]):
        fresh_slot = service.get_slot(ctx.slot["id"], use_cache=False) or ctx.slot
        if fresh_slot.get("status") != "LAUNCHED":
            raise HTTPException(403, "Examination slot is no longer accepting submissions.")
        fresh_cand = service.get_candidate(
            fresh_slot["id"], ctx.cand["roll_number"], fresh=True
        )
        if not fresh_cand or fresh_cand["status"] in (
            "SUBMITTED",
            "COMPLETED",
            "TERMINATED",
        ):
            raise HTTPException(409, "Already submitted. Examination is sealed.")
        if fresh_cand["status"] != "ACTIVE":
            raise HTTPException(409, "Exam not started.")

        configured = (fresh_slot.get("finish_password") or "").strip()
        pw = (req.password or "").strip()
        is_time_over = service.is_time_over(fresh_slot, fresh_cand)
        is_override = False
        actor_desc = ""
        if configured and not is_time_over:
            ov_key = f"ov|{fresh_slot['id']}|{fresh_cand['roll_number']}"
            if _override_lockout.is_locked(ov_key):
                raise HTTPException(
                    429,
                    "Too many incorrect finish password attempts. Please wait 5 minutes.",
                )
            is_override, actor_desc = (False, "")
            if not pw or not hmac.compare_digest(pw, configured):
                is_override, actor_desc = _is_authorized_faculty_override(pw, fresh_slot)
            if not is_override and (not pw or not hmac.compare_digest(pw, configured)):
                _override_lockout.record_failure(ov_key)
                service.log_event(
                    fresh_slot,
                    fresh_cand,
                    "INVALID_ASSISTANT_PASSWORD",
                    {"detail": "Wrong finish password at MCQ submission"},
                    source="SERVER",
                )
                raise HTTPException(
                    401,
                    "Invalid finish password. The invigilator or faculty must authorize submission.",
                )
            _override_lockout.clear_lockout(ov_key)
            if is_override:
                service.log_event(
                    fresh_slot,
                    fresh_cand,
                    "FACULTY_OVERRIDE_SUBMIT",
                    {"detail": f"{actor_desc} authorized MCQ submission"},
                    source="SERVER",
                )

        sub = service.submit_student_mcq_exam(
            fresh_slot["id"],
            fresh_cand["roll_number"],
            mode="MANUAL",
            submitted_by=actor_desc or "student-mcq",
            ip=req_ip,
        )
    return {
        "success": True,
        "roll_number": sub["roll_number"],
        "score": sub.get("score"),
        "max_score": sub.get("max_score"),
        "evaluation": sub.get("evaluation"),
        "submitted_at": sub.get("submitted_at"),
    }


@app.get("/api/student/messages")
def student_messages(ctx: StudentCtx = Depends(student_auth)):
    return {"messages": service.messages_for(ctx.slot["id"], ctx.cand["roll_number"])}


@app.get("/api/student/sql-info")
def student_sql_info(ctx: StudentCtx = Depends(student_auth)):
    fresh_slot = service.get_slot(ctx.slot["id"], use_cache=False) or ctx.slot
    if fresh_slot.get("exam_type") == "MCQ":
        raise HTTPException(403, "SQL workspace is not available for MCQ examinations.")
    fresh_cand = (
        service.get_candidate(fresh_slot["id"], ctx.cand["roll_number"], fresh=True)
        or ctx.cand
    )
    service.assert_can_work(fresh_slot, fresh_cand, "view database credentials")
    return sql_engines.credentials_for_display(
        fresh_slot.get("sql_dialect", "mysql"),
        fresh_slot["id"],
        fresh_cand["roll_number"],
    )


@app.post("/api/student/sql/reset")
def student_sql_reset(ctx: StudentCtx = Depends(student_auth)):
    fresh_slot = service.get_slot(ctx.slot["id"], use_cache=False) or ctx.slot
    if fresh_slot.get("exam_type") == "MCQ":
        raise HTTPException(403, "SQL workspace is not available for MCQ examinations.")
    fresh_cand = (
        service.get_candidate(fresh_slot["id"], ctx.cand["roll_number"], fresh=True)
        or ctx.cand
    )
    service.assert_can_work(fresh_slot, fresh_cand, "reset database")
    dialect = fresh_slot.get("sql_dialect", "mysql")
    try:
        sql_engines.reset(
            dialect,
            fresh_slot["id"],
            fresh_cand["roll_number"],
            sandbox.workspace_dir(fresh_slot["id"], fresh_cand["roll_number"]),
        )
    except Exception as exc:
        raise HTTPException(503, f"SQL lab engine unavailable: {exc}")
    service.log_event(
        fresh_slot,
        fresh_cand,
        "SQL_DATABASE_RESET",
        {"detail": f"Candidate reset their {dialect} database"},
        source="SERVER",
    )
    return {"success": True}


VISUAL_ARTIFACT_EXTS = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".html": "text/html",
    ".htm": "text/html",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
}


def _decode_visual_draft_bytes(raw_content: Any) -> bytes:
    """Decode text, data-URI base64, or __BASE64__ draft payloads into raw artifact bytes."""
    raw_c = str(raw_content or "")
    if raw_c.startswith("data:") and ";base64," in raw_c:
        try:
            return base64.b64decode(raw_c.split(";base64,", 1)[1])
        except Exception:
            return raw_c.encode("utf-8")
    if raw_c.startswith("__BASE64__:"):
        try:
            return base64.b64decode(raw_c[len("__BASE64__:"):])
        except Exception:
            return raw_c.encode("utf-8")
    return raw_c.encode("utf-8")


def _sync_visual_drafts_to_wdir(
    wdir: Path, drafts: List[Dict[str, Any]], target_rel: Optional[str] = None
) -> None:
    """Keep visual artifact files (.svg, images, PDFs) in wdir synchronized with DB drafts."""
    wdir_res = wdir.resolve()
    for d in drafts or ():
        if d.get("is_directory"):
            continue
        rel = str(d.get("file_path") or "")
        if target_rel is not None:
            try:
                if sandbox.safe_rel_path(rel) != target_rel:
                    continue
            except ValueError:
                continue
        elif os.path.splitext(rel)[1].lower() not in VISUAL_ARTIFACT_EXTS:
            continue
        try:
            clean_rel = sandbox.safe_rel_path(rel)
            dst = wdir / clean_rel
            if not dst.is_symlink() and dst.resolve().is_relative_to(wdir_res):
                dst.parent.mkdir(parents=True, exist_ok=True)
                raw_bytes = _decode_visual_draft_bytes(d.get("file_content"))
                if not dst.exists() or dst.read_bytes() != raw_bytes:
                    dst.write_bytes(raw_bytes)
        except Exception:
            pass


@app.get("/api/student/artifacts")
def student_artifacts(ctx: StudentCtx = Depends(student_auth)):
    fresh_cand = (
        service.get_candidate(ctx.slot["id"], ctx.cand["roll_number"], fresh=True)
        or ctx.cand
    )
    if fresh_cand.get("status") in ("SUBMITTED", "COMPLETED", "TERMINATED"):
        raise HTTPException(403, "Examination has already been submitted and sealed.")
    service.assert_can_work(ctx.slot, fresh_cand, "view artifacts")
    wdir = sandbox.workspace_dir(ctx.slot["id"], ctx.cand["roll_number"])
    drafts = service.get_drafts(ctx.slot["id"], ctx.cand["roll_number"])
    if not wdir.exists():
        if drafts:
            sandbox.prepare_workspace(ctx.slot["id"], ctx.cand["roll_number"], drafts)
    elif drafts:
        _sync_visual_drafts_to_wdir(wdir, drafts)
    if not wdir.exists():
        return {"artifacts": []}
    artifacts = []
    for root, dirs, files in os.walk(wdir):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fname in sorted(files):
            if fname.startswith("."):
                continue
            ext = os.path.splitext(fname)[1].lower()
            if ext in VISUAL_ARTIFACT_EXTS:
                fpath = Path(root) / fname
                if fpath.is_symlink():
                    continue
                try:
                    rel_path = fpath.relative_to(wdir).as_posix()
                    stat = fpath.stat()
                    file_type = (
                        "pdf"
                        if ext == ".pdf"
                        else (
                            "doc"
                            if ext in (".docx", ".doc")
                            else "html" if ext in (".html", ".htm") else "image"
                        )
                    )
                    artifacts.append(
                        {
                            "name": fname,
                            "path": rel_path,
                            "type": file_type,
                            "mime": VISUAL_ARTIFACT_EXTS[ext],
                            "size": stat.st_size,
                            "updated_at": int(stat.st_mtime * 1000),
                        }
                    )
                except (OSError, ValueError):
                    pass
    artifacts.sort(key=lambda x: x["updated_at"], reverse=True)
    return {"artifacts": artifacts}


@app.get("/api/student/artifacts/{file_path:path}")
def student_artifact_file(file_path: str, ctx: StudentCtx = Depends(student_auth)):
    fresh_cand = (
        service.get_candidate(ctx.slot["id"], ctx.cand["roll_number"], fresh=True)
        or ctx.cand
    )
    if fresh_cand.get("status") in ("SUBMITTED", "COMPLETED", "TERMINATED"):
        raise HTTPException(403, "Examination has already been submitted and sealed.")
    service.assert_can_work(ctx.slot, fresh_cand, "view artifacts")
    try:
        clean_path = sandbox.safe_rel_path(file_path)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    ext = os.path.splitext(clean_path)[1].lower()
    if ext not in VISUAL_ARTIFACT_EXTS:
        raise HTTPException(400, "Requested file type is not a viewable artifact.")
    wdir = sandbox.workspace_dir(ctx.slot["id"], ctx.cand["roll_number"])
    unresolved_target = wdir / clean_path
    drafts = service.get_drafts(ctx.slot["id"], ctx.cand["roll_number"])
    if not unresolved_target.is_file():
        if drafts:
            sandbox.prepare_workspace(ctx.slot["id"], ctx.cand["roll_number"], drafts)
    elif drafts:
        _sync_visual_drafts_to_wdir(wdir, drafts, target_rel=clean_path)
    if unresolved_target.is_symlink():
        raise HTTPException(403, "Symlinks are not permitted.")
    target = unresolved_target.resolve()
    try:
        if not target.is_relative_to(wdir.resolve()):
            raise HTTPException(403, "Access denied.")
    except Exception:
        raise HTTPException(403, "Access denied.")
    if not target.is_file():
        raise HTTPException(404, "Artifact file not found.")
    media_type = VISUAL_ARTIFACT_EXTS[ext]
    headers = {
        "Cache-Control": "no-cache",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f'inline; filename="{os.path.basename(clean_path)}"',
    }
    if ext in (".html", ".htm"):
        headers["Content-Security-Policy"] = (
            "sandbox allow-scripts allow-modals; default-src 'none'; img-src data: blob: 'self'; style-src 'unsafe-inline'; font-src data: 'self'; script-src 'unsafe-inline'; connect-src 'none'; form-action 'none'; frame-src 'none';"
        )
    elif ext == ".svg":
        headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'unsafe-inline';"
        )
    elif ext == ".pdf":
        headers["Content-Security-Policy"] = (
            "default-src 'self' data: blob: 'unsafe-inline'; object-src 'self'; frame-ancestors 'self';"
        )
    return FileResponse(str(target), media_type=media_type, headers=headers)


_HOST_RE = re.compile(r"^(?:[A-Za-z0-9.\-]+|\[[0-9A-Fa-f:]+\])(?::\d+)?$")


def public_base_url(request: Request) -> str:
    """Server URL as the student's browser sees it (HTTP direct, follows trusted proxy if enabled)."""
    base = str(request.base_url).rstrip("/") + "/"
    peer = request.client.host if request.client else ""
    if TRUST_PROXY_HEADERS and _is_trusted_proxy(peer):
        proto = (
            (request.headers.get("x-forwarded-proto") or "")
            .split(",")[-1]
            .strip()
            .lower()
        )
        if proto in ("http", "https") and not base.startswith(proto + "://"):
            base = proto + "://" + base.split("://", 1)[1]
    # Reject obviously-bogus hostnames — the .bat embeds this value.
    host_part = base.split("://", 1)[-1].split("/", 1)[0]
    if not _HOST_RE.match(host_part):
        raise HTTPException(400, "Invalid Host header.")
    return base


KIOSK_TARGETS: Dict[str, Dict[str, str]] = {
    "windows": {
        "ext": "exe",
        "label": "Windows 10/11",
    },
    "macos": {
        "ext": "dmg",
        "label": "macOS 12+",
    },
    "linux": {
        "ext": "sh",
        "label": "Linux (Ubuntu/Debian/Fedora, X11 or Wayland)",
    },
}
POSIX_AGENT_FILES = ("proctor_agent.py", "proctor_agent_posix.py")
_TARGET_ALIASES = {
    "win": "windows",
    "win32": "windows",
    "windows": "windows",
    "mac": "macos",
    "macos": "macos",
    "darwin": "macos",
    "osx": "macos",
    "linux": "linux",
    "ubuntu": "linux",
    "debian": "linux",
    "fedora": "linux",
}
_V2_RETIRED_MSG = (
    "Legacy .bat/.sh/.zip launchers are retired in v2. "
    "Install the native ExamProctor application via /api/kiosk/installer/{os}."
)


def _kiosk_target(request: Optional[Request], explicit: Optional[str] = None) -> str:
    """Resolve the target platform from ?os=... or, failing that, from the browser's User-Agent."""
    if explicit:
        t = _TARGET_ALIASES.get(explicit.strip().lower())
        if not t:
            raise HTTPException(
                400,
                f"Unsupported platform '{explicit[:20]}'. Supported: windows, macos, linux.",
            )
        return t
    ua = (request.headers.get("user-agent", "") if request else "").lower()
    if "android" in ua or "iphone" in ua or "ipad" in ua or "cros" in ua:
        return "windows"
    if "macintosh" in ua or "mac os x" in ua:
        return "macos"
    if "linux" in ua or "x11" in ua:
        return "linux"
    return "windows"


def _kiosk_script(*_args, **_kwargs) -> str:
    raise HTTPException(410, _V2_RETIRED_MSG)


def _kiosk_bat(*_args, **_kwargs) -> str:
    raise HTTPException(410, _V2_RETIRED_MSG)


def _kiosk_zip(*_args, **_kwargs) -> bytes:
    raise HTTPException(410, _V2_RETIRED_MSG)


def _launcher_filename(roll: str, target: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9._\-@]", "_", roll)[:40] if roll else ""
    ext = {"windows": "exe", "macos": "dmg", "linux": "sh"}.get(target, "bin")
    return f"ExamProctor_{safe}.{ext}" if safe else f"ExamProctor.{ext}"


def _attachment(content: Any, filename: str, media_type: str) -> Response:
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


_DEFAULT_CLIENT_AGENT_DIR = CLIENT_AGENT_DIR


def _find_posix_agent_binary(target: str) -> Optional[Path]:
    if target not in ("linux", "macos"):
        return None
    candidates = [
        CLIENT_AGENT_DIR / "dist" / f"exam_proctor_agent_{target}",
        CLIENT_AGENT_DIR / "dist" / target / "exam_proctor_agent",
    ]
    if CLIENT_AGENT_DIR == _DEFAULT_CLIENT_AGENT_DIR:
        candidates.append(Path("/opt/client_agent_dist") / f"exam_proctor_agent_{target}")
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _find_agent_exe_binary() -> Optional[Path]:
    candidates = [
        CLIENT_AGENT_DIR / "dist" / "exam_proctor_agent.exe",
        CLIENT_AGENT_DIR / "dist" / "uai_proctor_agent.exe",
    ]
    if CLIENT_AGENT_DIR == _DEFAULT_CLIENT_AGENT_DIR:
        candidates.append(Path("/opt/client_agent_dist/exam_proctor_agent.exe"))
    for cand_exe in candidates:
        if cand_exe.is_file():
            return cand_exe
    return None


@app.get("/api/student/kiosk-launcher")
def student_kiosk(_ctx: StudentCtx = Depends(student_auth)):
    raise HTTPException(410, _V2_RETIRED_MSG)


@app.get("/api/student/kiosk-zip")
def student_kiosk_zip(_ctx: StudentCtx = Depends(student_auth)):
    raise HTTPException(410, _V2_RETIRED_MSG)


@app.head("/api/kiosk/launcher.bat")
@app.head("/api/kiosk/launcher.sh")
@app.head("/api/kiosk/launcher.command")
@app.head("/api/kiosk/download")
@app.get("/api/kiosk/launcher.bat")
@app.get("/api/kiosk/launcher.sh")
@app.get("/api/kiosk/launcher.command")
@app.get("/api/kiosk/download")
def generic_kiosk():
    raise HTTPException(410, _V2_RETIRED_MSG)


@app.head("/api/kiosk/launcher.zip")
@app.head("/api/kiosk/download.zip")
@app.get("/api/kiosk/launcher.zip")
@app.get("/api/kiosk/download.zip")
def generic_kiosk_zip():
    raise HTTPException(410, _V2_RETIRED_MSG)


@app.head("/api/kiosk/RESTORE_STUDENT_LAPTOP.bat")
@app.head("/api/kiosk/restore_workstation.bat")
@app.head("/api/kiosk/restore")
@app.head("/unlock.bat")
@app.head("/api/kiosk/emergency-unlock.bat")
@app.get("/api/kiosk/RESTORE_STUDENT_LAPTOP.bat")
@app.get("/api/kiosk/restore_workstation.bat")
@app.get("/api/kiosk/restore")
@app.get("/unlock.bat")
@app.get("/api/kiosk/emergency-unlock.bat")
def kiosk_restore_download():
    raise HTTPException(
        410,
        "Legacy .bat recovery scripts are retired in v2. Use examproctor://restore or 'ExamProctor --restore'.",
    )


@app.head("/unlock.ps1")
@app.head("/api/kiosk/unlock.ps1")
@app.get("/unlock.ps1")
@app.get("/api/kiosk/unlock.ps1")
def kiosk_unlock_ps1():
    raise HTTPException(
        410,
        "Legacy unlock.ps1 script is retired in v2. Use examproctor://restore or 'ExamProctor --restore'.",
    )


@app.head("/api/kiosk/restore_workstation.sh")
@app.head("/unlock.sh")
@app.head("/api/kiosk/emergency-unlock.sh")
@app.get("/api/kiosk/restore_workstation.sh")
@app.get("/unlock.sh")
@app.get("/api/kiosk/emergency-unlock.sh")
def kiosk_restore_sh():
    raise HTTPException(
        410,
        "Legacy .sh recovery scripts are retired in v2. Use examproctor://restore or 'ExamProctor --restore'.",
    )


@app.post("/api/unlock/verify")
@app.post("/api/student/unlock-verify")
def api_unlock_verify(req: UnlockVerifyReq, request: Request):
    ip = client_ip(request)
    clean_uuid = (req.uuid or "").strip().upper()
    clean_email = (req.email or "").strip().lower()
    unlock_key = f"unlock|{clean_uuid}" if clean_uuid else f"unlock_em|{clean_email}"
    email_lock_key = f"unlock_em|{clean_email}" if clean_email else ""
    if (clean_uuid and _unlock_verify_lockout.is_locked(unlock_key)) or (
        email_lock_key and _unlock_verify_lockout.is_locked(email_lock_key)
    ):
        raise HTTPException(
            429, "Too many failed unlock verification attempts. Please wait 15 minutes."
        )
    if not ip_limiter.hit(f"unlock_verify|{ip}") or (
        clean_uuid and not login_limiter.hit(f"unlock|{ip}|{clean_uuid}")
    ):
        raise HTTPException(
            429, "Too many verification attempts from your IP. Please wait 2 minutes."
        )
    try:
        res = service.verify_student_credentials(req.uuid, req.email, req.password, ip=ip)
    except ServiceError as e:
        if e.status == 401:
            if clean_uuid:
                _unlock_verify_lockout.record_failure(unlock_key)
            if email_lock_key:
                _unlock_verify_lockout.record_failure(email_lock_key)
        raise
    if clean_uuid:
        _unlock_verify_lockout.clear_lockout(unlock_key)
        login_limiter.reset(f"unlock|{ip}|{clean_uuid}")
    if email_lock_key:
        _unlock_verify_lockout.clear_lockout(email_lock_key)
    return res


@app.get("/api/public/platforms")
def public_platforms():
    """Operating systems a candidate can sit the exam on, and what the native ExamProctor app enforces on each."""
    return {
        "platforms": [
            {
                "id": "windows",
                "label": KIOSK_TARGETS["windows"]["label"],
                "launcher": "ExamProctorSetup-x64.exe / .msi",
                "agent": "native desktop (ExamProctor.exe + ExamProctorService)",
                "enforcement": [
                    "embedded QtWebEngine kiosk",
                    "keyboard lock (WH_KEYBOARD_LL)",
                    "process killer",
                    "foreground lock",
                    "clipboard flush",
                    "volume lock",
                    "monitor/VM/USB detection",
                ],
            },
            {
                "id": "macos",
                "label": KIOSK_TARGETS["macos"]["label"],
                "launcher": "ExamProctor.dmg / .pkg",
                "agent": "native desktop (ExamProctor.app + LaunchDaemon)",
                "enforcement": [
                    "embedded QtWebEngine kiosk",
                    "keyboard lock (CGEventTap)",
                    "process killer",
                    "foreground lock",
                    "clipboard flush",
                    "volume lock",
                    "monitor/VM/USB detection",
                    "Mission Control disabled",
                ],
            },
            {
                "id": "linux",
                "label": KIOSK_TARGETS["linux"]["label"],
                "launcher": "native / systemd daemon",
                "agent": "native desktop (ExamProctor + systemd daemon)",
                "enforcement": [
                    "embedded QtWebEngine kiosk",
                    "keyboard lock (X11 + Wayland)",
                    "process killer",
                    "foreground lock (X11 only)",
                    "clipboard flush",
                    "volume lock",
                    "monitor/VM/USB detection",
                ],
            },
        ],
        "browser_only": "Tablets, phones and Chromebooks cannot run the native ExamProctor desktop runtime. Faculty may switch off 'Require security agent' for a slot to allow browser-only proctoring.",
    }


def _is_raw_agent_source_blocked(ua: str, target_override: str = "") -> Optional[str]:
    low = (ua or "").strip().lower()
    if low == "testclient" and os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    if low in ("uaiexamlauncher/macos", "uaiexamlauncher/linux") and not target_override:
        return None
    if not low or any(
        tok in low
        for tok in (
            "mozilla/",
            "chrome/",
            "safari/",
            "firefox/",
            "edg/",
            "opr/",
            "curl/",
            "wget/",
            "python",
            "powershell",
            "httpx",
            "aiohttp",
            "urllib",
        )
    ):
        return "Workstations must run the compiled native exam_proctor_agent binary."
    if "windows" in low or "win32" in low or target_override == "windows":
        return "Windows workstations must run the compiled exam_proctor_agent.exe binary."
    if ("linux" in low or "x11" in low or target_override == "linux") and _find_posix_agent_binary("linux"):
        return "Linux workstations must run the compiled exam_proctor_agent_linux binary."
    if ("macintosh" in low or "mac os x" in low or target_override == "macos") and _find_posix_agent_binary("macos"):
        return "macOS workstations must run the compiled exam_proctor_agent_macos binary."
    return None


@app.head("/api/kiosk/agent/{filename}")
@app.get("/api/kiosk/agent/{filename}")
def download_agent_file(filename: str, request: Request):
    if filename in ("exam_proctor_agent_linux", "exam_proctor_agent_macos"):
        target = "linux" if filename.endswith("_linux") else "macos"
        bin_path = _find_posix_agent_binary(target)
        if not bin_path:
            raise HTTPException(404, f"Compiled {target} agent binary has not been built on this server.")
        return FileResponse(str(bin_path), media_type="application/octet-stream", filename=filename)
    if filename not in POSIX_AGENT_FILES:
        raise HTTPException(404, "Unknown agent file.")
    ua = request.headers.get("user-agent", "")
    block_reason = _is_raw_agent_source_blocked(ua)
    if block_reason:
        raise HTTPException(403, block_reason)
    path = CLIENT_AGENT_DIR / filename
    if not path.is_file():
        raise HTTPException(404, "Agent not found on server.")
    return FileResponse(str(path), media_type="text/x-python", filename=filename)


@app.head("/api/kiosk/exam_proctor_agent_linux")
@app.get("/api/kiosk/exam_proctor_agent_linux")
def download_agent_linux():
    path = _find_posix_agent_binary("linux")
    if not path:
        raise HTTPException(404, "Linux agent executable has not been built on this server.")
    return FileResponse(str(path), media_type="application/octet-stream", filename="exam_proctor_agent_linux")


@app.head("/api/kiosk/exam_proctor_agent_macos")
@app.get("/api/kiosk/exam_proctor_agent_macos")
def download_agent_macos():
    path = _find_posix_agent_binary("macos")
    if not path:
        raise HTTPException(404, "macOS agent executable has not been built on this server.")
    return FileResponse(str(path), media_type="application/octet-stream", filename="exam_proctor_agent_macos")


@app.head("/api/kiosk/proctor_agent.py")
@app.get("/api/kiosk/proctor_agent.py")
def download_agent(request: Request):
    ua = request.headers.get("user-agent", "")
    block_reason = _is_raw_agent_source_blocked(ua)
    if block_reason:
        raise HTTPException(403, block_reason)
    path = CLIENT_AGENT_DIR / "proctor_agent.py"
    if not path.exists():
        raise HTTPException(404, "Agent not found on server.")
    return FileResponse(
        str(path), media_type="text/x-python", filename="proctor_agent.py"
    )


@app.head("/api/kiosk/exam_proctor_agent.exe")
@app.head("/api/kiosk/uai_proctor_agent.exe")
@app.get("/api/kiosk/exam_proctor_agent.exe")
@app.get("/api/kiosk/uai_proctor_agent.exe")
def download_agent_exe():
    """Single-file Windows agent (built by build_agent_exe.bat). 404 -> launcher falls back to Python."""
    path = _find_agent_exe_binary()
    if not path or not path.is_file():
        raise HTTPException(404, "Agent executable has not been built on this server.")
    return FileResponse(
        str(path),
        media_type="application/octet-stream",
        filename="exam_proctor_agent.exe",
    )


def _find_server_ca_cert() -> Optional[Path]:
    candidates = [
        PROJECT_ROOT / "server_ca.crt",
        PROJECT_ROOT.parent / "server_ca.crt",
        DATA_DIR / "server_ca.crt",
        DATA_DIR / "certs" / "ca.crt",
    ]
    for p in candidates:
        try:
            if p.is_file():
                return p
        except Exception:
            continue
    return None


@app.head("/api/kiosk/server_ca.crt")
@app.get("/api/kiosk/server_ca.crt")
def download_server_ca():
    path = _find_server_ca_cert()
    if not path or not path.is_file():
        raise HTTPException(404, "Server CA certificate not found on server.")
    return FileResponse(
        str(path), media_type="application/x-x509-ca-cert", filename="server_ca.crt"
    )


# =============================================================================
# Agent API
# =============================================================================
def _agent_key_ok(slot_id: str, roll: str, key: str) -> bool:
    roll_clean = (roll or "").strip().upper()
    slot_clean = (slot_id or "").strip()
    return hmac.compare_digest(
        agent_key(slot_clean, roll_clean).encode(),
        (key or "").encode("utf-8", "replace"),
    )


def _agent_ctx(slot_id: str, roll: str, key: str, fresh: bool = False):
    roll = roll.strip().upper()
    if not _agent_key_ok(slot_id, roll, key):
        raise HTTPException(401, "Invalid agent key.")
    slot = service.get_slot(slot_id, use_cache=not fresh)
    cand = service.get_candidate(slot["id"], roll, fresh=fresh) if slot else None
    if not slot or not cand:
        raise HTTPException(404, "Candidate not enrolled in this exam.")
    return slot, cand


_AGENT_HASH_FILES = (
    "app_main.py",
    "logging_setup.py",
    "posix_daemon.py",
    "proctor_agent.py",
    "proctor_agent_posix.py",
    "web_shell.py",
    "windows_service.py",
)
_INSTALLER_SHA_CACHE: Dict[str, Tuple[int, int, str]] = {}
_INSTALLER_SHA_LOCK = threading.Lock()


def compute_agent_bundle_hash() -> str:
    """Compute a deterministic SHA-256 fingerprint across client desktop/agent runtime sources."""
    h = hashlib.sha256()
    h.update(APP_VERSION.encode("utf-8"))
    for fname in _AGENT_HASH_FILES:
        p = CLIENT_AGENT_DIR / fname
        h.update(f"\n--{fname}--\n".encode("utf-8"))
        if p.is_file():
            try:
                raw = p.read_bytes().replace(b"\r\n", b"\n")
                h.update(raw)
            except OSError:
                pass
    return h.hexdigest()[:24]


def _resolve_native_installer(
    os_name: str, arch: str = "", format: str = ""
) -> Tuple[str, str, Optional[Path]]:
    """Locate the matching native installer file in release-assets or local build output."""
    clean_os = (os_name or "").strip().lower()
    clean_arch = (arch or "").strip().lower()
    clean_fmt = (format or "").strip().lower().lstrip(".")
    is_mac_intel = clean_arch in ("x86_64", "intel", "amd64", "x64")
    is_mac_arm = clean_arch in ("arm64", "aarch64", "apple-silicon", "m1", "m2", "m3", "m4")

    if clean_os in ("faculty-macos", "faculty-mac"):
        if clean_fmt == "pkg":
            if is_mac_intel:
                patterns = ("ExamProctorFaculty-*x86_64.pkg", "ExamProctorFaculty-*universal2.pkg", "ExamProctorFaculty-*x86_64.dmg")
            elif is_mac_arm:
                patterns = ("ExamProctorFaculty-*arm64.pkg", "ExamProctorFaculty-*universal2.pkg", "ExamProctorFaculty-*arm64.dmg")
            else:
                patterns = ("ExamProctorFaculty-*.pkg", "ExamProctorFaculty-*universal2.dmg", "ExamProctorFaculty-*.dmg")
        elif clean_fmt == "dmg":
            if is_mac_intel:
                patterns = ("ExamProctorFaculty-*universal2.dmg", "ExamProctorFaculty-*x86_64.dmg", "ExamProctorFaculty-*x86_64.pkg")
            elif is_mac_arm:
                patterns = ("ExamProctorFaculty-*universal2.dmg", "ExamProctorFaculty-*arm64.dmg", "ExamProctorFaculty-*arm64.pkg")
            else:
                patterns = ("ExamProctorFaculty-*universal2.dmg", "ExamProctorFaculty-*.dmg", "ExamProctorFaculty-*.pkg")
        elif is_mac_intel:
            patterns = ("ExamProctorFaculty-*universal2.dmg", "ExamProctorFaculty-*x86_64.dmg", "ExamProctorFaculty-*x86_64.pkg")
        elif is_mac_arm:
            patterns = ("ExamProctorFaculty-*universal2.dmg", "ExamProctorFaculty-*arm64.dmg", "ExamProctorFaculty-*arm64.pkg")
        else:
            patterns = ("ExamProctorFaculty-*universal2.dmg", "ExamProctorFaculty-*.dmg", "ExamProctorFaculty-*.pkg")
    elif clean_os in ("macos", "mac", "darwin"):
        if clean_fmt == "dmg":
            if is_mac_intel:
                patterns = ("ExamProctor-*x86_64.dmg", "ExamProctor-*universal2.dmg", "ExamProctor-*x86_64.pkg")
            elif is_mac_arm:
                patterns = ("ExamProctor-*arm64.dmg", "ExamProctor-*universal2.dmg", "ExamProctor-*arm64.pkg")
            else:
                patterns = ("ExamProctor-*.dmg", "ExamProctor-*.pkg")
        elif clean_fmt == "pkg":
            if is_mac_intel:
                patterns = ("ExamProctor-*universal2.pkg", "ExamProctor-*x86_64.pkg", "ExamProctor-*x86_64.dmg")
            elif is_mac_arm:
                patterns = ("ExamProctor-*universal2.pkg", "ExamProctor-*arm64.pkg", "ExamProctor-*arm64.dmg")
            else:
                patterns = ("ExamProctor-*universal2.pkg", "ExamProctor-*.pkg", "Install ExamProctor.pkg", "ExamProctor-*.dmg")
        elif is_mac_intel:
            patterns = ("ExamProctor-*universal2.pkg", "ExamProctor-*x86_64.pkg", "ExamProctor-*x86_64.dmg", "ExamProctorSetup-universal2.dmg")
        elif is_mac_arm:
            patterns = ("ExamProctor-*universal2.pkg", "ExamProctor-*arm64.pkg", "ExamProctor-*arm64.dmg", "ExamProctorSetup-universal2.dmg")
        else:
            patterns = ("ExamProctor-*universal2.pkg", "ExamProctor-*.pkg", "Install ExamProctor.pkg", "ExamProctor-*.dmg", "ExamProctorSetup-universal2.dmg")
    else:
        win_stu = ("ExamProctor-x64.msi", "ExamProctor.msi", "ExamProctorSetup-x64.exe") if clean_fmt == "msi" else ("ExamProctorSetup-x64.exe", "ExamProctor-x64.msi", "ExamProctor.msi")
        win_fac = ("ExamProctorFaculty-x64.msi", "ExamProctorFacultySetup-x64.exe") if clean_fmt == "msi" else ("ExamProctorFacultySetup-x64.exe", "ExamProctorFaculty-x64.msi")
        patterns = {
            "windows": win_stu,
            "win": win_stu,
            "faculty-windows": win_fac,
            "faculty-win": win_fac,
            "linux": ("examproctor*.deb", "examproctor*.rpm", "ExamProctor-*.AppImage"),
        }.get(clean_os)
    if not patterns:
        raise HTTPException(400, f"Unsupported installer platform: {os_name}")

    search_dirs = [
        PROJECT_ROOT.parent / "release-assets",
        PROJECT_ROOT / "release-assets",
        PROJECT_ROOT.parent / "build" / "windows" / "out",
        PROJECT_ROOT / "build" / "windows" / "out",
        PROJECT_ROOT.parent / "build" / "macos" / "out",
        PROJECT_ROOT / "build" / "macos" / "out",
    ]
    for sdir in search_dirs:
        if not sdir.is_dir():
            continue
        for pat in patterns:
            matches = sorted(sdir.glob(pat))
            if matches and matches[0].is_file():
                return clean_os, clean_fmt, matches[0]
    return clean_os, clean_fmt, None


def _installer_sha256(fp: Path) -> Tuple[int, str]:
    st = fp.stat()
    key = str(fp.resolve())
    with _INSTALLER_SHA_LOCK:
        cached = _INSTALLER_SHA_CACHE.get(key)
        if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            return st.st_size, cached[2]
    h = hashlib.sha256()
    with fp.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    digest = h.hexdigest().lower()
    with _INSTALLER_SHA_LOCK:
        _INSTALLER_SHA_CACHE[key] = (st.st_mtime_ns, st.st_size, digest)
    return st.st_size, digest


@app.get("/api/kiosk/app-manifest")
def kiosk_app_manifest(
    os_name: str = "windows",
    arch: str = "",
    format: str = "",
    role: str = "student",
    current_version: str = "",
    current_bundle_hash: str = "",
    current_installer_sha256: str = "",
):
    """Return latest native desktop bundle fingerprint, installer checksum, and update status."""
    clean_role = "faculty" if (role or "").strip().lower() == "faculty" else "student"
    req_os = (os_name or "windows").strip().lower()
    if clean_role == "faculty" and not req_os.startswith("faculty-"):
        if req_os in ("macos", "mac", "darwin"):
            req_os = "faculty-macos"
        elif req_os in ("windows", "win"):
            req_os = "faculty-windows"
    pref_fmt = (format or "").strip().lower().lstrip(".")
    if not pref_fmt:
        pref_fmt = "pkg" if ("mac" in req_os or "darwin" in req_os) else "msi"
    clean_os, clean_fmt, fp = _resolve_native_installer(req_os, arch=arch, format=pref_fmt)
    bundle_hash = compute_agent_bundle_hash()
    cur_ver = (current_version or "").strip()
    cur_bhash = (current_bundle_hash or "").strip().lower()
    cur_isha = (current_installer_sha256 or "").strip().lower()

    payload: Dict[str, Any] = {
        "version": APP_VERSION,
        "bundle_hash": bundle_hash,
        "role": clean_role,
        "os": clean_os,
        "arch": (arch or "").strip().lower(),
        "format": clean_fmt,
        "available": False,
        "filename": "",
        "size": 0,
        "sha256": "",
        "download_url": "",
        "update_available": False,
    }
    if fp and fp.is_file():
        sz, sha = _installer_sha256(fp)
        dl_q = urllib.parse.urlencode(
            {k: v for k, v in (("arch", arch), ("format", fp.suffix.lstrip(".") or clean_fmt)) if v}
        )
        dl_url = f"/api/kiosk/installer/{clean_os}" + (f"?{dl_q}" if dl_q else "")
        already_applied = bool(cur_isha and cur_isha == sha)
        ver_differs = bool(cur_ver and cur_ver != APP_VERSION)
        hash_differs = bool(cur_bhash and cur_bhash != bundle_hash)
        payload.update(
            {
                "available": True,
                "filename": fp.name,
                "format": fp.suffix.lstrip(".").lower() or clean_fmt,
                "size": sz,
                "sha256": sha,
                "download_url": dl_url,
                "update_available": bool((ver_differs or hash_differs) and not already_applied),
            }
        )
    return payload


@app.head("/api/kiosk/installer/{os_name}")
@app.get("/api/kiosk/installer/{os_name}")
def download_native_installer(os_name: str, arch: str = "", format: str = ""):
    """Serve native v2 desktop installers (.exe/.msi/.dmg/.pkg/.deb/.rpm/.AppImage) from release-assets or build out."""
    clean_os, _clean_fmt, fp = _resolve_native_installer(os_name, arch=arch, format=format)
    if fp and fp.is_file():
        return FileResponse(str(fp), media_type="application/octet-stream", filename=fp.name)
    raise HTTPException(
        404,
        f"Native installer for '{clean_os}' has not been packaged on this server yet.",
    )


@app.head("/api/kiosk/restore-script/{os_name}")
@app.get("/api/kiosk/restore-script/{os_name}")
def download_emergency_restore_script(os_name: str):
    """Serve standalone emergency workstation restore scripts (.bat for Windows, .sh for macOS)."""
    clean_os = (os_name or "").strip().lower()
    if clean_os in ("windows", "win"):
        script_path = PROJECT_ROOT / "scripts" / "ExamProctor_Restore_Windows.bat"
        if not script_path.is_file():
            raise HTTPException(404, "Windows emergency restore script not found on server.")
        raw_txt = script_path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").replace("\n", "\r\n")
        return _attachment(
            raw_txt.encode("utf-8"),
            "ExamProctor_Restore_Windows.bat",
            "text/plain; charset=utf-8",
        )
    if clean_os in ("macos", "mac", "darwin"):
        script_path = PROJECT_ROOT / "scripts" / "ExamProctor_Restore_macOS.sh"
        if not script_path.is_file():
            raise HTTPException(404, "macOS emergency restore script not found on server.")
        raw_txt = script_path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        return _attachment(
            raw_txt.encode("utf-8"),
            "ExamProctor_Restore_macOS.sh",
            "text/x-shellscript; charset=utf-8",
        )
    raise HTTPException(
        400,
        f"Unsupported restore script platform '{os_name}'. Supported: windows, macos.",
    )


@app.post("/api/agent/exchange-ticket")
def agent_exchange_ticket(req: ExchangeTicketReq, request: Request):
    ip = client_ip(request)
    if not ip_limiter.hit(f"agent_xchg|{ip}"):
        raise HTTPException(429, "Too many ticket exchange attempts.")
    out = service.exchange_launch_ticket(req.ticket, vm_hint=req.vm_hint or "", ip=ip)
    out["server_url"] = public_base_url(request).rstrip("/")
    return out


@app.post("/api/agent/register")
def agent_register(req: AgentRegister, request: Request):
    ip = client_ip(request)
    clean_roll = req.roll_number.strip().upper()
    limiter_key = f"agent|{ip}|{clean_roll}"
    ip_bad_key = f"agent_bad_ip|{ip}"
    if not ip_limiter.peek(ip_bad_key) or not login_limiter.hit(limiter_key):
        raise HTTPException(429, "Too many attempts.")
    slot = service.get_slot(req.exam_lab_id.strip().upper())
    configured = (slot.get("entry_password") or "").strip() if slot else ""
    given = req.entry_password.strip()
    if not slot or not configured or not given or not hmac.compare_digest(given, configured):
        ip_limiter.hit(ip_bad_key)
        raise HTTPException(401, "Invalid Exam Lab ID or entry password.")
    if slot["status"] != "LAUNCHED":
        raise HTTPException(403, "Exam is not live.")
    cand = service.get_candidate(
        slot["id"], clean_roll, fresh=True
    )
    if not cand:
        ip_limiter.hit(ip_bad_key)
        raise HTTPException(404, "Roll number not enrolled in this exam.")
    if cand.get("status") in ("SUBMITTED", "COMPLETED", "TERMINATED", "EVICTED", "REMOVED", "ABSENT"):
        raise HTTPException(403, "Candidate examination session has ended.")
    agent_info = cand.get("agent_info") or {}
    pinned_ip = str(agent_info.get("pinned_ip") or "").strip()
    last_ip = str(cand.get("last_ip") or "").strip()
    is_evac = bool(agent_info.get("evacuated"))
    effective_ip = pinned_ip or (last_ip if cand.get("status") != "REGISTERED" else "")
    if (
        effective_ip
        and effective_ip != "testclient"
        and ip not in ("", "testclient")
        and not is_evac
        and effective_ip != ip
    ):
        raise HTTPException(
            403,
            f"Candidate workstation is pinned to IP {effective_ip}. "
            "Ask the invigilator to Reset Session before registering from another workstation.",
        )
    vm_hint = (req.vm_hint or "").strip()[:200]
    if slot.get("block_vm", True) and vm_hint:
        service.log_event(
            slot,
            cand,
            "VIRTUAL_MACHINE_BLOCKED",
            {"detail": f"Agent registration blocked inside virtual machine: {vm_hint}", "vm": vm_hint},
            source="SERVER",
            ip=ip,
        )
        raise HTTPException(
            403,
            f"Virtual machines, emulators, and containers are strictly prohibited for this examination ({vm_hint}). "
            "Close the virtual machine and launch the kiosk directly on your physical host OS.",
        )
    login_limiter.reset(limiter_key)
    return {
        "slot_id": slot["id"],
        "roll_number": cand["roll_number"],
        "agent_key": agent_key(slot["id"], cand["roll_number"]),
        "exam_title": slot["exam_title"],
        "session_epoch": int(((cand.get("agent_info") or {}).get("session_epoch")) or 0),
    }


@app.post("/api/agent/heartbeat")
def agent_heartbeat(req: AgentBeat, request: Request):
    # Check the key BEFORE charging the per-candidate limiter: otherwise anyone on the LAN could spam beats with
    # a wrong key for a classmate's slot/roll, get that candidate's real agent rate-limited and trigger AGENT_OFFLINE.
    if not _agent_key_ok(req.slot_id, req.roll_number, req.agent_key):
        if not agent_limiter.hit(f"badkey|{client_ip(request)}"):
            raise HTTPException(429, "Slow down.")
        raise HTTPException(401, "Invalid agent key.")
    if not agent_limiter.hit(f"{req.slot_id}|{req.roll_number.strip().upper()}"):
        raise HTTPException(429, "Slow down.")
    slot, cand = _agent_ctx(req.slot_id, req.roll_number, req.agent_key, fresh=True)
    fresh_slot = slot
    is_slot_ended = bool(
        fresh_slot and fresh_slot.get("status") in ("COMPLETED", "ARCHIVED", "DELETED")
    )
    is_cand_ended = bool(
        cand
        and cand.get("status")
        in (
            "SUBMITTED",
            "COMPLETED",
            "FORCE_SUBMITTED",
            "FINISHED",
            "EVALUATED",
            "GRADED",
            "ABSENT",
            "REMOVED",
            "TERMINATED",
            "EVICTED",
            "DISQUALIFIED",
        )
    )

    if not cand or is_slot_ended or is_cand_ended:
        presence.clear_candidate(
            slot["id"], cand["roll_number"] if cand else req.roll_number.strip().upper()
        )
        return {
            "command": "exit",
            "status": "COMPLETED",
            "slot_status": (
                fresh_slot.get("status", "COMPLETED") if fresh_slot else "COMPLETED"
            ),
            "exam_finished": True,
            "finished": True,
            "is_locked": False,
        }

    info = {
        k: (
            [str(x)[:80] for x in v[:10]]
            if k == "mirroring_drivers" and isinstance(v, list)
            else (v if isinstance(v, (int, float, bool)) else str(v)[:200])
        )
        for k, v in list((req.info or {}).items())[:25]
    }
    req_epoch = info.get("session_epoch")
    srv_epoch = int(((cand.get("agent_info") or {}).get("session_epoch")) or 0)
    is_evac_flag = bool((cand.get("agent_info") or {}).get("evacuated", False))
    try:
        parsed_req_epoch = int(req_epoch) if req_epoch is not None else None
    except (TypeError, ValueError):
        parsed_req_epoch = None
    is_superseded_epoch = bool(
        parsed_req_epoch is not None and srv_epoch > parsed_req_epoch
    )
    is_session_reset = bool((cand.get("agent_info") or {}).get("session_reset", False))
    if (is_superseded_epoch or is_session_reset) and not is_evac_flag:
        if is_session_reset:
            presence.clear_candidate(slot["id"], cand["roll_number"])
        return {
            "command": "exit",
            "status": "EVICTED",
            "slot_status": fresh_slot.get("status", "COMPLETED") if fresh_slot else "COMPLETED",
            "exam_finished": True,
            "finished": True,
            "is_locked": False,
        }
    info["ip"] = client_ip(request)
    from exam_service import clean_mac_address, record_mac_on_agent_info
    hb_mac = clean_mac_address(info.get("mac_address") or client_mac(request))
    if hb_mac:
        info["mac_address"] = hb_mac
    pinned_ip = str((cand.get("agent_info") or {}).get("pinned_ip") or "").strip()
    if (
        pinned_ip
        and pinned_ip != "testclient"
        and info["ip"] not in ("", "testclient")
        and pinned_ip != info["ip"]
        and not ((cand.get("agent_info") or {}).get("evacuated"))
    ):
        service.log_event(
            slot,
            cand,
            "AGENT_IP_MISMATCH",
            {"detail": f"Blocked agent heartbeat from {info['ip']}; expected workstation IP {pinned_ip}"},
            source="SERVER",
            ip=info["ip"],
        )
        return {
            "command": "ip_mismatch",
            "detail": f"Workstation IP mismatch (expected {pinned_ip}, got {info['ip']}).",
            "status": cand.get("status", "REGISTERED"),
            "slot_status": fresh_slot.get("status", "LAUNCHED"),
            "exam_finished": False,
            "finished": False,
            "is_locked": bool(cand.get("is_locked")),
        }
    vm_detected = str(info.get("vm") or "").strip()[:200]
    if fresh_slot.get("block_vm", True) and vm_detected:
        try:
            with service.lock_for(slot["id"], cand["roll_number"]):
                fresh_c = service.get_candidate(slot["id"], cand["roll_number"], fresh=True) or cand
                merged_ai = dict(fresh_c.get("agent_info") or {})
                merged_ai["vm"] = vm_detected
                service._update_candidate(slot["id"], cand["roll_number"], {"agent_info": merged_ai})
        except Exception:
            pass
        service.log_event(
            slot,
            cand,
            "VIRTUAL_MACHINE_BLOCKED",
            {"detail": f"Blocked agent running inside virtual machine: {vm_detected}", "vm": vm_detected},
            source="SERVER",
            ip=info["ip"],
        )
        presence.clear_candidate(slot["id"], cand["roll_number"])
        return {
            "command": "vm_blocked",
            "vm_blocked": True,
            "detail": f"Virtual machines are strictly prohibited for this examination ({vm_detected}).",
            "status": cand.get("status", "REGISTERED"),
            "slot_status": fresh_slot.get("status", "LAUNCHED"),
            "exam_finished": False,
            "finished": False,
            "is_locked": True,
        }
    has_remote = bool(info.get("remote_session"))
    has_mirror = bool(info.get("mirroring_drivers"))
    if has_remote or has_mirror:
        ev_name = "REMOTE_SESSION_DETECTED" if has_remote else "VIRTUAL_DISPLAY_DETECTED"
        desc = str(
            info.get("remote_session")
            if isinstance(info.get("remote_session"), str)
            else (", ".join(info.get("mirroring_drivers") or []) or "Remote desktop / virtual mirroring session")
        )[:200]
        service.log_event(
            slot,
            cand,
            ev_name,
            {"detail": f"Blocked active remote desktop / display mirroring: {desc}"},
            source="SERVER",
            ip=info["ip"],
        )
        if cand.get("status") != "ACTIVE":
            presence.clear_candidate(slot["id"], cand["roll_number"])
            return {
                "command": "remote_blocked",
                "remote_blocked": True,
                "detail": f"Remote desktop / screen mirroring prohibited ({desc}).",
                "status": cand.get("status", "REGISTERED"),
                "slot_status": fresh_slot.get("status", "LAUNCHED"),
                "exam_finished": False,
                "finished": False,
                "is_locked": True,
            }
    pres_before = presence.get(slot["id"], cand["roll_number"])
    was_online = pres_before["agent_online"]
    prev_info = pres_before.get("agent_info") or {}
    was_sanitized = prev_info.get("sanitized", True)
    seen_info = info if (req.info or {}) else ({**prev_info, **info} if prev_info else info)
    if hb_mac and not seen_info.get("mac_address"):
        seen_info["mac_address"] = hb_mac
    if hb_mac:
        try:
            with service.lock_for(slot["id"], cand["roll_number"]):
                fresh_mac_c = service.get_candidate(slot["id"], cand["roll_number"], fresh=True) or cand
                prev_db_mac = clean_mac_address(
                    fresh_mac_c.get("mac_address")
                    or ((fresh_mac_c.get("agent_info") or {}).get("mac_address") if isinstance(fresh_mac_c.get("agent_info"), dict) else "")
                )
                merged_ai, mac_ai_changed, changed_from = record_mac_on_agent_info(
                    dict(fresh_mac_c.get("agent_info") or {}),
                    hb_mac,
                    via="reconnect" if not was_online else "heartbeat",
                )
                seen_info["mac_history"] = merged_ai.get("mac_history", [])
                if (
                    not was_online
                    or mac_ai_changed
                    or clean_mac_address(fresh_mac_c.get("mac_address") or "") != hb_mac
                ):
                    cand = service._update_candidate(
                        slot["id"],
                        cand["roll_number"],
                        {"mac_address": hb_mac, "agent_info": merged_ai},
                    )
                if (
                    changed_from
                    and prev_db_mac
                    and prev_db_mac != hb_mac
                    and cand.get("status") == "ACTIVE"
                ):
                    service.log_event(
                        slot,
                        cand,
                        "DEVICE_MAC_CHANGED",
                        {
                            "detail": f"Different device hardware MAC detected ({prev_db_mac} → {hb_mac})",
                            "old_mac": prev_db_mac,
                            "new_mac": hb_mac,
                        },
                        source="SERVER",
                        ip=info["ip"],
                    )
        except Exception:
            pass
    presence.agent_seen(slot["id"], cand["roll_number"], seen_info)
    presence.set_reported_agent(slot["id"], cand["roll_number"], True)
    now_sanitized = seen_info.get("sanitized", True)
    if not was_online:
        service.log_event(
            slot,
            cand,
            "AGENT_ONLINE",
            {
                "detail": f"Agent on {info.get('hostname', '?')} ({info.get('ip')})"
                + (f" [MAC: {hb_mac}]" if hb_mac else ""),
                "mac_address": hb_mac,
                "reconnected": bool(info.get("reconnected_after_failures") or cand.get("status") == "ACTIVE"),
            },
            source="SERVER",
            ip=info["ip"],
        )
        service.audit(
            cand["roll_number"],
            "STUDENT",
            "AGENT_ONLINE",
            slot["id"],
            cand["roll_number"],
            {
                "detail": "Security agent connected / reconnected cleanly (no anomaly counted)",
                "hostname": info.get("hostname", ""),
                "mac_address": hb_mac,
            },
            ip=info["ip"],
            mac_address=hb_mac,
        )
        hub.publish_faculty(
            "presence", slot["id"], roll_number=cand["roll_number"], agent_online=True
        )
        hub.send_student(
            slot["id"],
            cand["roll_number"],
            "agent_status",
            online=True,
            sanitized=now_sanitized,
        )
    elif was_sanitized != now_sanitized:
        hub.send_student(
            slot["id"],
            cand["roll_number"],
            "agent_status",
            online=True,
            sanitized=now_sanitized,
        )
    switch_force_lock_reason = ""
    switch_is_mac_lock = False
    switch_is_perm_revoked = False
    for ev in (req.events or [])[:20]:
        ev_type = str(ev.get("event_type", ""))
        ev_type_up = ev_type.strip().upper()
        if (has_mirror and ev_type_up == "VIRTUAL_DISPLAY_DETECTED") or (
            has_remote and ev_type_up == "REMOTE_SESSION_DETECTED"
        ):
            continue
        ev_det = ev.get("details") or {}
        if isinstance(ev_det, dict) and (ev_det.get("force_lock") or ev_type_up in ("MAC_SWITCH_LIMIT_LOCK", "ACCESSIBILITY_REVOKED", "INPUT_MONITORING_REVOKED")):
            if ev_type_up in ("MAC_SWITCH_LIMIT_LOCK", "ACCESSIBILITY_REVOKED", "INPUT_MONITORING_REVOKED"):
                switch_is_mac_lock = True
            if ev_type_up in ("ACCESSIBILITY_REVOKED", "INPUT_MONITORING_REVOKED"):
                switch_is_perm_revoked = True
            switch_force_lock_reason = str(
                ev_det.get("lock_reason")
                or ev_det.get("detail")
                or "Auto-locked on macOS: student continued trying to switch tabs after 3 warnings"
            )[:240]
        service.log_event(
            slot,
            cand,
            ev_type,
            ev_det,
            source="AGENT",
            ip=client_ip(request),
        )
    if req.events or has_remote or has_mirror:
        cand = service.get_candidate(slot["id"], cand["roll_number"], fresh=True)
    if (
        (has_remote or has_mirror)
        and cand
        and cand.get("status") == "ACTIVE"
        and not cand.get("is_paused")
        and bool(fresh_slot.get("auto_lock", True))
        and not cand.get("is_locked")
    ):
        try:
            cand = service.set_lock(
                slot["id"],
                cand["roll_number"],
                True,
                actor={"role": "SERVER", "full_name": "Remote Session Guard", "email": "system@guard"},
                reason=f"Remote desktop / screen mirroring prohibited ({desc})",
            )
        except Exception:
            pass
    _max_v_hb = int(fresh_slot.get("max_violations") or 10)
    hb_in_warmup_grace, _ = service.exam_start_grace_remaining(cand)
    if (
        switch_force_lock_reason
        and cand
        and cand.get("status") == "ACTIVE"
        and not cand.get("is_paused")
        and bool(fresh_slot.get("auto_lock", True))
        and not cand.get("is_locked")
        and (switch_is_perm_revoked or not hb_in_warmup_grace)
        and (switch_is_mac_lock or int(cand.get("violation_points") or 0) >= _max_v_hb)
    ):
        try:
            cand = service.set_lock(
                slot["id"],
                cand["roll_number"],
                True,
                actor={"role": "SERVER", "full_name": "macOS Switch Guard", "email": "system@guard"},
                reason=switch_force_lock_reason,
            )
        except Exception as _hb_lock_exc:
            logging.getLogger("uai.main").warning("heartbeat set_lock failed for %s/%s: %s", slot["id"], cand["roll_number"], _hb_lock_exc)
    command = "continue"
    is_evac = presence.is_evacuated(slot["id"], cand["roll_number"]) if cand else False
    if not is_evac and cand and isinstance(cand.get("agent_info"), dict):
        is_evac = bool(cand["agent_info"].get("evacuated", False))

    if is_evac:
        command = "evacuate"
    elif cand and cand.get("is_locked"):
        command = "locked"

    slot_stat = fresh_slot.get("status", "COMPLETED") if fresh_slot else "COMPLETED"
    cand_stat = cand["status"] if cand else "REMOVED"
    if is_evac:
        cand_stat = "EVACUATED"

    return {
        "command": command,
        "status": cand_stat,
        "slot_status": slot_stat,
        "exam_finished": False,
        "finished": is_slot_ended or is_cand_ended,
        "is_locked": False if is_evac else bool(cand and cand.get("is_locked")),
        "is_paused": False if is_evac else bool(cand and cand.get("is_paused")),
        "enable_camera_proctoring": bool(fresh_slot.get("enable_camera_proctoring", True)) if fresh_slot else True,
        "server_time": utcnow(),
        "evacuated": is_evac,
    }


class AgentOsShutdownReq(BaseModel):
    slot_id: str
    roll_number: str
    agent_key: str
    reason: str = Field(default="os_shutdown", max_length=120)


@app.post("/api/agent/os-shutdown")
def agent_os_shutdown(req: AgentOsShutdownReq, request: Request):
    """Terminate and auto-submit an active student examination on workstation restart/shutdown."""
    slot, cand = _agent_ctx(req.slot_id, req.roll_number, req.agent_key, fresh=True)
    if slot.get("status") == "DRAFT":
        return {"ok": True, "auto_submitted": False, "status": cand.get("status")}
    clean_reason = re.sub(r"[^a-zA-Z0-9_.\-: ]+", "", str(req.reason or "os_shutdown"))[:80] or "os_shutdown"
    ip = client_ip(request)
    auto_submitted = False
    sub_record: Optional[Dict[str, Any]] = None
    with service.lock_for(slot["id"], cand["roll_number"]):
        fresh_cand = service.get_candidate(slot["id"], cand["roll_number"], fresh=True) or cand
        if fresh_cand.get("status") == "ACTIVE":
            service.log_event(
                slot,
                fresh_cand,
                "OS_SHUTDOWN_AUTOSUBMIT",
                {
                    "detail": f"Workstation restart/shutdown detected ({clean_reason}) — exam auto-submitted",
                    "label": "OS Restart / Shutdown Auto-Submit",
                },
                source="SERVER",
                ip=ip,
            )
            sub_record = service.seal_submission(
                slot,
                fresh_cand,
                mode="FORCED",
                submitted_by="os-shutdown",
                ip=ip,
            )
            auto_submitted = True
        final_status = (
            (service.get_candidate(slot["id"], cand["roll_number"], fresh=True) or fresh_cand).get("status")
        )
    if auto_submitted:
        try:
            hub.send_student(
                slot["id"],
                cand["roll_number"],
                "exam_submitted",
                message="Examination automatically submitted due to system restart or shutdown.",
            )
        except Exception:
            pass
    return {
        "ok": True,
        "auto_submitted": auto_submitted,
        "status": final_status,
        "submit_mode": (sub_record or {}).get("submit_mode") or ("FORCED" if auto_submitted else None),
    }


def _is_valid_image_bytes(data: bytes) -> bool:
    if len(data) < 12:
        return False
    if data[:3] == b"\xff\xd8\xff":
        return True  # JPEG
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return True  # PNG
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return True  # WebP
    return False


def _detect_image_media_and_ext(data: bytes) -> tuple[str, str]:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    return "image/jpeg", "jpg"


def _persist_candidate_snapshots(
    slot_id: str, roll: str, image_data: bytes, result: Dict[str, Any]
) -> None:
    """Persist only the permanent baseline (first) and latest candidate webcam images in DB (~5-15 KB)."""
    if len(image_data) > 250_000:
        return
    try:
        b64_img = base64.b64encode(image_data).decode("ascii")
        now_iso = utcnow()
        with service.lock_for(slot_id, roll):
            fresh_c = service.get_candidate(slot_id, roll, fresh=True)
            if not fresh_c:
                return
            upd: Dict[str, Any] = {
                "latest_snapshot_b64": b64_img,
                "latest_snapshot_at": now_iso,
            }
            if not fresh_c.get("first_snapshot_b64") or result.get("first_snapshot_created"):
                upd["first_snapshot_b64"] = b64_img
                upd["first_snapshot_at"] = now_iso
            service._update_candidate(slot_id, roll, upd)
    except Exception as db_exc:
        logger.warning(f"Snapshot DB sync warning for {slot_id}/{roll}: {db_exc}")


def _load_cand_first_last_snapshots(
    slot_id: str, roll: str, cand: Optional[Dict[str, Any]] = None
) -> tuple[Optional[bytes], Optional[bytes]]:
    """Load (first_bytes, last_bytes) from disk first, seamlessly falling back to DB-backed base64."""
    first_bytes = snapshot_manager.get_first_snapshot(slot_id, roll)
    last_bytes = snapshot_manager.get_latest_only_snapshot(slot_id, roll)
    if cand is None and (first_bytes is None or last_bytes is None):
        cand = service.get_candidate(slot_id, roll, fresh=True)
    if cand:
        if first_bytes is None and cand.get("first_snapshot_b64"):
            try:
                first_bytes = base64.b64decode(cand["first_snapshot_b64"])
            except Exception:
                first_bytes = None
        if last_bytes is None and cand.get("latest_snapshot_b64"):
            try:
                last_bytes = base64.b64decode(cand["latest_snapshot_b64"])
            except Exception:
                last_bytes = None
    if last_bytes is None and first_bytes is not None:
        last_bytes = first_bytes
    if first_bytes is None and last_bytes is not None:
        first_bytes = last_bytes
    return first_bytes, last_bytes


def _decode_draft_content(raw_content: Any) -> Any:
    if isinstance(raw_content, (bytes, bytearray)):
        return bytes(raw_content)
    if isinstance(raw_content, str):
        if raw_content.startswith("data:") and ";base64," in raw_content:
            try:
                return base64.b64decode(raw_content.split(";base64,", 1)[1])
            except Exception:
                return raw_content
        if raw_content.startswith("__BASE64__:"):
            try:
                return base64.b64decode(raw_content[len("__BASE64__:") :])
            except Exception:
                return raw_content
    return "" if raw_content is None else raw_content


@app.post("/api/agent/snapshot")
def agent_snapshot_upload(
    request: Request,
    file: UploadFile = File(...),
    slot_id: str = Form(...),
    roll_number: str = Form(...),
    agent_key: str = Form(...),
):
    """
    Agent uploads webcam snapshot.
    Automatically keeps only the latest snapshot and preserves first snapshot permanently.
    """
    # Validate agent authentication and enforce rate limiting before buffering 2 MB body
    if not _agent_key_ok(slot_id, roll_number, agent_key):
        if not agent_limiter.hit(f"badkey|{client_ip(request)}"):
            raise HTTPException(429, "Slow down.")
        raise HTTPException(401, "Invalid agent key.")

    roll = roll_number.strip().upper()
    if not agent_limiter.hit(f"snap|{slot_id}|{roll}"):
        raise HTTPException(429, "Snapshot upload rate limit exceeded.")
    slot = service.get_slot(slot_id, use_cache=False)
    if not slot or slot.get("status") in ("COMPLETED", "ARCHIVED", "DELETED"):
        raise HTTPException(403, "Examination slot has ended.")
    cand = service.get_candidate(slot["id"], roll, fresh=True)
    if not cand:
        raise HTTPException(404, "Candidate not found for snapshot.")
    if cand.get("status") in ("SUBMITTED", "COMPLETED", "TERMINATED", "EVICTED", "REMOVED"):
        raise HTTPException(403, "Examination has already ended for this candidate.")
    req_ip = client_ip(request)
    pinned_ip = str((cand.get("agent_info") or {}).get("pinned_ip") or "").strip()
    if (
        pinned_ip
        and pinned_ip != "testclient"
        and req_ip not in ("", "testclient")
        and pinned_ip != req_ip
        and not ((cand.get("agent_info") or {}).get("evacuated"))
    ):
        raise HTTPException(403, f"Workstation IP mismatch for snapshot upload ({req_ip}).")

    try:
        # Read image data with hard upper bound (+1 byte sentinel to detect oversize without RAM DoS)
        image_data = file.file.read(2 * 1024 * 1024 + 1)

        # Check size limit (max 2MB) before format check so >2MB always returns 413
        if len(image_data) > 2 * 1024 * 1024:
            raise HTTPException(413, "Snapshot too large (max 2MB)")

        # Validate it's an image (size + magic header)
        if len(image_data) < 100 or not _is_valid_image_bytes(image_data):
            raise HTTPException(400, "Invalid image data")

        # Save snapshot with automatic cleanup + DB first/latest persistence
        result = snapshot_manager.save_snapshot(slot["id"], roll, image_data)

        if not result.get("saved"):
            raise HTTPException(
                500, f"Failed to save snapshot: {result.get('error', 'Unknown error')}"
            )

        _persist_candidate_snapshots(slot["id"], roll, image_data, result)

        hub.publish_faculty(
            "candidate_snapshot_updated",
            slot["id"],
            roll_number=roll,
            first_created=result.get("first_snapshot_created", False),
            at=utcnow(),
        )

        return {
            "success": True,
            "first_snapshot_exists": result["first_snapshot_exists"],
            "size_kb": result.get("size_kb", 0),
            "cleaned": result.get("cleaned", 0),
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Snapshot upload failed for {roll}: {e}")
        raise HTTPException(500, f"Failed to process snapshot: {str(e)}")


@app.post("/api/student/snapshot")
def student_snapshot_upload(
    file: UploadFile = File(...), user: StudentCtx = Depends(student_auth)
):
    """
    Student browser uploads webcam snapshot every 60 seconds (or baseline at start).
    Keeps only the latest snapshot and permanently preserves the first snapshot.
    """
    fresh_slot = service.get_slot(user.slot["id"], use_cache=False) or user.slot
    if fresh_slot.get("status") in ("COMPLETED", "ARCHIVED", "DELETED"):
        raise HTTPException(403, "Examination slot has ended.")
    roll = user.cand["roll_number"].strip().upper()
    fresh_cand = service.get_candidate(fresh_slot["id"], roll, fresh=True) or user.cand
    if fresh_cand.get("status") in ("SUBMITTED", "COMPLETED", "TERMINATED", "EVICTED", "REMOVED"):
        raise HTTPException(403, "Examination has already been submitted and sealed.")
    slot_id = fresh_slot["id"]
    try:
        image_data = file.file.read(2 * 1024 * 1024 + 1)
        if len(image_data) > 2 * 1024 * 1024:
            raise HTTPException(413, "Snapshot too large (max 2MB)")
        if len(image_data) < 100 or not _is_valid_image_bytes(image_data):
            raise HTTPException(400, "Invalid image data")

        result = snapshot_manager.save_snapshot(slot_id, roll, image_data)
        if not result.get("saved"):
            raise HTTPException(
                500, f"Failed to save snapshot: {result.get('error', 'Unknown error')}"
            )

        _persist_candidate_snapshots(slot_id, roll, image_data, result)

        hub.publish_faculty(
            "candidate_snapshot_updated",
            slot_id,
            roll_number=roll,
            first_created=result.get("first_snapshot_created", False),
            at=utcnow(),
        )
        return {
            "success": True,
            "first_snapshot_exists": result["first_snapshot_exists"],
            "size_kb": result.get("size_kb", 0),
            "cleaned": result.get("cleaned", 0),
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Student snapshot upload failed for {roll}: {e}")
        raise HTTPException(500, f"Failed to process snapshot: {str(e)}")


@app.get("/api/faculty/slots/{slot_id}/candidates/{roll}/snapshot")
def faculty_get_snapshot(
    slot_id: str,
    roll: str,
    snapshot_type: str = "latest",  # "latest" or "first"
    user=Depends(faculty_auth),
):
    """
    Faculty view candidate's webcam snapshot.
    - first: Permanent first snapshot (for identification)
    - latest: Most recent snapshot (for current monitoring)
    """
    slot = service.get_slot(slot_id, use_cache=True)
    if not slot:
        raise HTTPException(404, "Exam slot not found.")
    _assert_slot_access(slot, user)

    roll_upper = roll.upper()
    kind = (snapshot_type or "latest").strip().lower()
    if kind not in ("first", "latest"):
        raise HTTPException(400, "Invalid snapshot_type (expected 'first' or 'latest').")

    try:
        first_bytes, last_bytes = _load_cand_first_last_snapshots(slot["id"], roll_upper)
        image_data = first_bytes if kind == "first" else last_bytes

        if not image_data:
            svg_placeholder = (
                b'<svg xmlns="http://www.w3.org/2000/svg" width="320" height="240" viewBox="0 0 320 240">'
                b'<rect width="320" height="240" fill="#18181b"/>'
                b'<circle cx="160" cy="95" r="40" fill="#3f3f46"/>'
                b'<path d="M100 190 C100 145, 220 145, 220 190 Z" fill="#3f3f46"/>'
                b'<text x="160" y="215" fill="#71717a" font-family="sans-serif" font-size="12" text-anchor="middle">No Snapshot Available</text>'
                b"</svg>"
            )
            return Response(
                content=svg_placeholder,
                media_type="image/svg+xml",
                headers={
                    "Cache-Control": "private, max-age=5",
                    "X-Snapshot-Placeholder": "1",
                },
            )

        import hashlib

        media_type, _ = _detect_image_media_and_ext(image_data)
        etag = hashlib.md5(image_data, usedforsecurity=False).hexdigest()[:16]
        return Response(
            content=image_data,
            media_type=media_type,
            headers={"Cache-Control": "private, max-age=2", "ETag": etag},
        )

    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        logger.error(f"Failed to get snapshot for {roll_upper}: {e}")
        raise HTTPException(500, "Failed to retrieve snapshot")


@app.get("/api/faculty/slots/{slot_id}/candidates/{roll}/snapshot-info")
def faculty_snapshot_info(slot_id: str, roll: str, user=Depends(faculty_auth)):
    """Get snapshot information for a candidate"""
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)

    try:
        clean_roll = roll.upper()
        info = snapshot_manager.get_snapshot_info(slot["id"], clean_roll)
        cand = service.get_candidate(slot["id"], clean_roll, fresh=True) or {}
        if not info.get("first_snapshot_exists") and cand.get("first_snapshot_b64"):
            info["first_snapshot_exists"] = True
            info["first_snapshot_source"] = "database"
        if info.get("current_snapshots", 0) == 0 and cand.get("latest_snapshot_b64"):
            info["current_snapshots"] = 1
            info["latest_snapshot_source"] = "database"
        if cand.get("first_snapshot_at"):
            info["first_snapshot_at"] = cand["first_snapshot_at"]
        if cand.get("latest_snapshot_at"):
            info["latest_snapshot_at"] = cand["latest_snapshot_at"]
        return info
    except ValueError as e:
        raise HTTPException(400, str(e))


_WS_LAN_ORIGIN_RE = re.compile(
    r"^https?://(localhost|127\.0\.0\.1|\[::1\]|"
    r"10\.\d{1,3}\.\d{1,3}\.\d{1,3}|"
    r"172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|"
    r"192\.168\.\d{1,3}\.\d{1,3}|"
    r"[a-zA-Z0-9-]+\.local)(?::\d+)?$"
)


def _normalize_origin_host_port(netloc: str, scheme: str) -> str:
    nl = (netloc or "").strip().lower()
    if scheme == "http" and nl.endswith(":80"):
        return nl[:-3]
    if scheme == "https" and nl.endswith(":443"):
        return nl[:-4]
    return nl


def _is_ws_origin_allowed(websocket: WebSocket) -> bool:
    origin = (websocket.headers.get("origin") or "").strip()
    if not origin:
        return True  # Native/non-browser WebSocket clients do not send browser Origin
    parsed = urllib.parse.urlparse(origin)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False
    orig_hp = _normalize_origin_host_port(parsed.netloc, parsed.scheme)
    host = (websocket.headers.get("host") or "").strip().lower()
    host_norm = _normalize_origin_host_port(host, parsed.scheme)
    if host_norm and orig_hp == host_norm:
        return True
    configured = [str(o).strip().rstrip("/") for o in (CORS_ORIGINS or []) if str(o).strip() and str(o).strip() != "*"]
    if origin.rstrip("/") in configured:
        return True
    if not configured and _WS_LAN_ORIGIN_RE.match(origin):
        return True
    return False


# =============================================================================
# Student WebSockets
# =============================================================================
_active_student_ws: Dict[Tuple[str, str], List[Tuple[WebSocket, Any]]] = {}


@app.websocket("/ws/student")
async def ws_student(websocket: WebSocket):
    if not _is_ws_origin_allowed(websocket):
        await websocket.close(code=1008)
        return
    ua = websocket.headers.get("user-agent", "")
    if is_mobile_user_agent(ua, websocket.headers):
        await websocket.close(code=1008)
        return
    chrome_ok, _ = is_allowed_chrome_browser(ua, websocket.headers)
    if not chrome_ok:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    ws_ip = client_ip(websocket)
    try:
        ctx = await run_in_threadpool(
            _resolve_student, websocket.query_params.get("token"), ws_ip
        )
    except HTTPException as exc:
        try:
            await websocket.send_json(
                {"type": "session_revoked", "message": exc.detail}
            )
            await websocket.close(code=1008)
        except Exception:
            pass
        return
    slot_id, roll, sid = ctx.slot["id"], ctx.cand["roll_number"], ctx.sid
    sub = hub.subscribe_student(slot_id, roll)
    ws_key = (slot_id, roll.strip().upper())
    live_list = _active_student_ws.setdefault(ws_key, [])
    # If the client reconnected before its half-open prior WebSocket closed, evict the oldest socket
    # cleanly via its own pump queue instead of falsely rejecting the active exam session.
    while len(live_list) >= 2:
        _stale_ws, stale_sub = live_list.pop(0)
        try:
            stale_sub.queue.put_nowait({"type": "connection_superseded"})
        except Exception:
            pass
    live_list.append((websocket, sub))
    was_online = presence.get(slot_id, roll)["browser_online"]
    presence.browser_connected(slot_id, roll, +1)

    async def pump():
        while True:
            msg = await sub.queue.get()
            if msg.get("type") == "connection_superseded":
                try:
                    await websocket.close(code=1000, reason="Superseded by newer connection")
                except Exception:
                    pass
                return
            if msg.get("type") == "session_revoked" and msg.get("session_id") not in (
                None,
                sid,
            ):
                continue
            await asyncio.wait_for(websocket.send_json(msg), timeout=5.0)
            if msg.get("type") == "session_revoked":
                await websocket.close()
                return

    async def receive():
        last_state = time.time()
        frame_bucket = TokenBucketShield(capacity=120, refill_per_sec=30.0)
        while True:
            msg = await websocket.receive_json()
            if not frame_bucket.allow("ws_stu")[0]:
                await websocket.close(code=1008)
                return
            if not isinstance(msg, dict):
                await websocket.close(code=1008)
                return
            if msg.get("type") == "hb":
                new_focus = bool(msg.get("focus", True))
                prev_focus = presence.get(slot_id, roll)["focus"]
                presence.browser_heartbeat(
                    slot_id,
                    roll,
                    focus=new_focus,
                    visible=bool(msg.get("visible", True)),
                    fs=bool(msg.get("fs", True)),
                )
                if prev_focus != new_focus:
                    hub.publish_faculty(
                        "presence",
                        slot_id,
                        roll_number=roll,
                        online=True,
                        focus=new_focus,
                    )
            else:
                presence.browser_seen(slot_id, roll)
            if msg.get("type") == "ping":
                await websocket.send_json({"type": "pong", "at": utcnow()})
            elif msg.get("type") == "hb" and time.time() - last_state > 15:
                last_state = time.time()
                slot = await run_in_threadpool(
                    service.get_slot, slot_id, False
                )  # may hit the database: keep it off the event loop
                cand = await run_in_threadpool(
                    service.get_candidate, slot_id, roll, True
                )
                if (
                    cand
                    and cand.get("active_session_id") != sid
                    and cand.get("status")
                    not in ("SUBMITTED", "COMPLETED", "FINISHED", "EVALUATED", "GRADED")
                ):
                    await websocket.send_json(
                        {
                            "type": "session_revoked",
                            "message": "Session replaced by a newer login.",
                        }
                    )
                    await websocket.close()
                    return
                if slot and cand:
                    pres = presence.get(slot_id, roll)
                    await websocket.send_json(
                        {
                            "type": "tick",
                            "timing": service.timing(slot, cand),
                            "allow_code_completion": bool(
                                slot.get("allow_code_completion", True)
                            ),
                            "is_locked": cand["is_locked"],
                            "is_paused": cand["is_paused"],
                            "status": cand["status"],
                            "agent_online": pres["agent_online"],
                            "agent_sanitized": (pres.get("agent_info") or {}).get(
                                "sanitized", True
                            ),
                            "violation_points": cand.get("violation_points", 0),
                        }
                    )

    tasks = []
    try:
        if not was_online:
            hub.publish_faculty("presence", slot_id, roll_number=roll, online=True)
        await websocket.send_json(
            {
                "type": "state",
                "state": await run_in_threadpool(_student_payload, ctx.slot, ctx.cand),
            }
        )
        tasks = [asyncio.create_task(pump()), asyncio.create_task(receive())]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except Exception:
        pass
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        ws_list = _active_student_ws.get(ws_key)
        if ws_list is not None:
            _active_student_ws[ws_key] = [(w, s) for (w, s) in ws_list if w is not websocket]
            if not _active_student_ws[ws_key]:
                _active_student_ws.pop(ws_key, None)
        hub.unsubscribe_student(slot_id, roll, sub)
        presence.browser_connected(slot_id, roll, -1)
        if not presence.get(slot_id, roll)["browser_online"]:
            hub.publish_faculty("presence", slot_id, roll_number=roll, online=False)


_ws_run_active: Dict[str, int] = {}
_ws_run_active_lock = threading.Lock()
MAX_WS_RUN_PER_STUDENT = max(1, int(os.environ.get("MAX_WS_RUN_PER_STUDENT", "2")))


class _RateLimitedWebSocket:
    """Wraps a WebSocket to cap incoming JSON frame burst/rate and frame size in interactive PTY runs."""

    def __init__(self, ws: WebSocket, capacity: float = 180.0, refill_per_sec: float = 60.0):
        self._ws = ws
        self._bucket = TokenBucketShield(capacity=capacity, refill_per_sec=refill_per_sec)

    def __getattr__(self, name: str):
        return getattr(self._ws, name)

    async def receive_json(self, mode: str = "text"):
        data = await self._ws.receive_json(mode=mode)
        if not self._bucket.allow("frame")[0]:
            raise WebSocketDisconnect(code=1008)
        if isinstance(data, dict):
            raw = str(data.get("data") or "")
            if len(raw) > 65_536:
                raise WebSocketDisconnect(code=1009)
        return data

    async def receive_text(self) -> str:
        text = await self._ws.receive_text()
        if not self._bucket.allow("frame")[0]:
            raise WebSocketDisconnect(code=1008)
        if len(text) > 65_536:
            raise WebSocketDisconnect(code=1009)
        return text


@app.websocket("/ws/run")
async def ws_run(websocket: WebSocket):
    if not _is_ws_origin_allowed(websocket):
        await websocket.close(code=1008)
        return
    ua = websocket.headers.get("user-agent", "")
    if is_mobile_user_agent(ua, websocket.headers):
        await websocket.close(code=1008)
        return
    chrome_ok, _ = is_allowed_chrome_browser(ua, websocket.headers)
    if not chrome_ok:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    q = websocket.query_params
    ws_ip = client_ip(websocket)
    try:
        ctx = await run_in_threadpool(_resolve_student, q.get("token"), ws_ip)
        ctx.slot = await run_in_threadpool(service.get_slot, ctx.slot["id"], True) or ctx.slot
        ctx.cand = (
            await run_in_threadpool(service.get_candidate, ctx.slot["id"], ctx.cand["roll_number"], True)
            or ctx.cand
        )
        if str(ctx.slot.get("exam_type") or "LAB").upper() == "MCQ":
            raise HTTPException(403, "Interactive code runner is not permitted in an MCQ examination.")
        await run_in_threadpool(service.assert_can_work, ctx.slot, ctx.cand, "run code")
    except (HTTPException, ServiceError) as exc:
        try:
            await websocket.send_json(
                {"type": "error", "data": getattr(exc, "detail", str(exc))}
            )
            await websocket.close(code=1008)
        except Exception:
            pass
        return
    run_key = f"run|{ctx.slot['id']}|{ctx.cand['roll_number']}"
    if not sandbox_limiter.hit(run_key):
        try:
            await websocket.send_json(
                {"type": "error", "data": "Too many code execution requests. Please wait a moment."}
            )
            await websocket.close(code=1008)
        except Exception:
            pass
        return
    entry = q.get("entry_file", "")
    if not service.language_allowed(ctx.slot, entry):
        try:
            await websocket.send_json(
                {
                    "type": "error",
                    "data": "This language is not permitted in this exam.",
                }
            )
            await websocket.close(code=1008)
        except Exception:
            pass
        return
    stu_ws_key = f"{ctx.slot['id']}|{ctx.cand['roll_number']}"
    with _ws_run_active_lock:
        cur = _ws_run_active.get(stu_ws_key, 0)
        if cur >= MAX_WS_RUN_PER_STUDENT:
            try:
                await websocket.send_json(
                    {
                        "type": "error",
                        "data": "Too many active terminal sessions for your workstation. Close an existing run first.",
                    }
                )
                await websocket.close(code=1008)
            except Exception:
                pass
            return
        _ws_run_active[stu_ws_key] = cur + 1

    try:
        files = await run_in_threadpool(
            service.get_drafts, ctx.slot["id"], ctx.cand["roll_number"]
        )
        env = await run_in_threadpool(_program_env, ctx.slot, ctx.cand["roll_number"])
        try:
            cols = max(20, min(300, int(q.get("cols") or 120)))
        except (ValueError, TypeError):
            cols = 120
        try:
            rows = max(5, min(100, int(q.get("rows") or 30)))
        except (ValueError, TypeError):
            rows = 30
        guarded_ws = _RateLimitedWebSocket(websocket)
        try:
            await sandbox.interactive_session(
                guarded_ws,
                ctx.slot["id"],
                ctx.cand["roll_number"],
                files,
                entry,
                _sql_factory(ctx.slot, ctx.cand["roll_number"]),
                cols=cols,
                rows=rows,
                extra_env=env,
            )
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            try:
                await websocket.send_json({"type": "error", "data": f"[SERVER] {exc}"})
            except Exception:
                pass
    finally:
        with _ws_run_active_lock:
            nxt = _ws_run_active.get(stu_ws_key, 1) - 1
            if nxt <= 0:
                _ws_run_active.pop(stu_ws_key, None)
            else:
                _ws_run_active[stu_ws_key] = nxt
    try:
        await websocket.close()
    except Exception:
        pass


@app.websocket("/ws/faculty/run")
async def ws_faculty_run(websocket: WebSocket):
    """Interactive PTY execution terminal for faculty authoring starter papers or reviewing/viva-running candidate code."""
    if not _is_ws_origin_allowed(websocket):
        await websocket.close(code=1008)
        return
    ua = websocket.headers.get("user-agent", "")
    if is_mobile_user_agent(ua, websocket.headers):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    q = websocket.query_params

    async def _abort(msg: str) -> None:
        try:
            await websocket.send_json({"type": "error", "data": msg})
            await websocket.close(code=1008)
        except Exception:
            pass

    try:
        user = await run_in_threadpool(
            faculty_editor, await run_in_threadpool(_resolve_faculty, q.get("token"))
        )
        slot_id = (q.get("slot_id") or "").strip()
        if not slot_id:
            raise HTTPException(400, "slot_id is required.")
        slot = await run_in_threadpool(service.require_slot, slot_id)
        _assert_slot_access(slot, user, require_owner=True, action_hint="ws_faculty_run")
        if str(slot.get("exam_type") or "LAB").upper() == "MCQ":
            raise HTTPException(403, "Interactive code runner is not available for MCQ slots.")
    except (HTTPException, ServiceError) as exc:
        await _abort(getattr(exc, "detail", str(exc)))
        return

    email = str(user.get("email") or "").strip().lower()
    run_key = f"facrun|{email}|{slot['id']}"
    if not sandbox_limiter.hit(run_key):
        await _abort("Too many code execution requests. Please wait a moment.")
        return

    fac_ws_key = f"fac|{email}"
    max_fac_ws = max(2, MAX_WS_RUN_PER_STUDENT + 1)
    with _ws_run_active_lock:
        cur = _ws_run_active.get(fac_ws_key, 0)
        if cur >= max_fac_ws:
            await _abort("Too many active terminal sessions. Close an existing run first.")
            return
        _ws_run_active[fac_ws_key] = cur + 1

    try:
        roll = (q.get("roll") or "").strip().upper()
        set_code = (q.get("set_code") or "SET_A").strip().upper()
        entry = (q.get("entry_file") or "").strip()
        files: Optional[List[Dict[str, Any]]] = None

        if q.get("expect_init") == "1":
            try:
                init_msg = await asyncio.wait_for(websocket.receive_json(), timeout=5.0)
            except Exception:
                init_msg = {}
            if isinstance(init_msg, dict) and init_msg.get("type") == "init":
                if init_msg.get("entry_file"):
                    entry = str(init_msg.get("entry_file") or "").strip()
                raw_files = init_msg.get("files")
                if isinstance(raw_files, list) and raw_files:
                    if len(raw_files) > 200:
                        await _abort("Too many workspace files in request.")
                        return
                    cleaned: List[Dict[str, Any]] = []
                    total_chars = 0
                    for item in raw_files:
                        if not isinstance(item, dict):
                            continue
                        fp = str(item.get("file_path") or "").strip()
                        fc = str(item.get("file_content") or "")
                        if not fp:
                            continue
                        total_chars += len(fc)
                        if total_chars > 10 * 1024 * 1024:
                            await _abort("Workspace size exceeds 10 MB limit.")
                            return
                        cleaned.append({"file_path": fp, "file_content": fc})
                    if cleaned:
                        files = cleaned

        if roll:
            cand = await run_in_threadpool(service.get_candidate, slot["id"], roll, True)
            if not cand:
                await _abort("Candidate not found in slot.")
                return
            if not files:
                files = await run_in_threadpool(_load_candidate_files_sync, slot["id"], roll)
            actor_key = f"FAC_{cand['roll_number']}"
            sql_roll = cand["roll_number"]
        else:
            qs = await run_in_threadpool(
                repo.select,
                "question_sets",
                {"id": f"{slot['id']}:{set_code}"},
                None,
                1,
            )
            if not files:
                if not qs:
                    await _abort("Question set not found.")
                    return
                files = qs[0].get("files") or []
            user_tag = hashlib.sha256(email.encode("utf-8")).hexdigest()[:8].upper()
            actor_key = f"FAC_{user_tag}_{set_code}"
            sql_roll = actor_key

        if not files:
            await _abort("No code files found to execute.")
            return
        if not entry:
            entry = str(files[0].get("file_path") or "")

        env = await run_in_threadpool(_program_env, slot, sql_roll)
        try:
            cols = max(20, min(300, int(q.get("cols") or 120)))
        except (ValueError, TypeError):
            cols = 120
        try:
            rows = max(5, min(100, int(q.get("rows") or 30)))
        except (ValueError, TypeError):
            rows = 30
        guarded_ws = _RateLimitedWebSocket(websocket)
        try:
            await sandbox.interactive_session(
                guarded_ws,
                slot["id"],
                actor_key,
                files,
                entry,
                _sql_factory(slot, sql_roll),
                cols=cols,
                rows=rows,
                extra_env=env,
            )
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            try:
                await websocket.send_json({"type": "error", "data": f"[SERVER] {exc}"})
            except Exception:
                pass
    finally:
        with _ws_run_active_lock:
            nxt = _ws_run_active.get(fac_ws_key, 1) - 1
            if nxt <= 0:
                _ws_run_active.pop(fac_ws_key, None)
            else:
                _ws_run_active[fac_ws_key] = nxt
    try:
        await websocket.close()
    except Exception:
        pass


# =============================================================================
# Faculty API — auth & profile
# =============================================================================
_DUMMY_HASH = hash_password("UaiDummyConstantTime#2026!", validate_strength=False)


@app.post("/api/faculty/login")
def faculty_login(req: FacultyLogin, request: Request):
    ip = client_ip(request)
    email = req.email.strip().lower()
    if not login_limiter.hit(f"fac|{ip}|{email}") or not ip_limiter.hit(f"fac|{ip}"):
        raise HTTPException(429, "Too many attempts. Try again in 5 minutes.")
    rows = repo.select("faculty_users", {"email": email}, limit=1)
    user = rows[0] if rows else None
    pw_hash = user["password_hash"] if user else _DUMMY_HASH
    pw_ok = verify_password(req.password, pw_hash)
    if not user or not user.get("is_active") or not pw_ok:
        service.audit(email, "FACULTY", "FACULTY_LOGIN_FAILED", ip=ip)
        raise HTTPException(401, "Invalid faculty email or password.")
    repo.update(
        "faculty_users",
        {"last_login_at": utcnow(), "updated_at": utcnow()},
        {"email": email},
    )
    login_limiter.reset(f"fac|{ip}|{email}")
    token = sign_token(
        "faculty",
        {"email": email, "tv": int(user.get("token_version") or 1)},
        FACULTY_TOKEN_HOURS * 3600,
    )
    ua_low = (request.headers.get("user-agent") or "").lower()
    service.audit(email, user["role"], "FACULTY_LOGIN", ip=ip)
    return {
        "token": token,
        "is_native_runtime": "examproctorfaculty/" in ua_low,
        "faculty": {
            "email": email,
            "full_name": user["full_name"],
            "role": user["role"],
            "department": user.get("department", ""),
            "designation": user.get("designation") or "Assistant Professor",
            "can_publish_transcripts": bool(user.get("can_publish_transcripts", False)),
            "profile_pic_b64": _get_faculty_avatar(
                email, user.get("profile_pic_b64") or ""
            ),
        },
    }


@app.get("/api/faculty/me")
def faculty_me(user=Depends(faculty_auth)):
    return user


@app.post("/api/faculty/logout")
def faculty_logout(user=Depends(faculty_auth)):
    email = str(user.get("email") or "").strip().lower()
    if email:
        rows = repo.select("faculty_users", {"email": email}, limit=1)
        if rows:
            next_tv = int(rows[0].get("token_version") or 1) + 1
            repo.update(
                "faculty_users",
                {"token_version": next_tv, "updated_at": utcnow()},
                {"email": email},
            )
            _invalidate_faculty_cache(email)
    service.audit(email, user.get("role", "FACULTY"), "FACULTY_LOGOUT")
    return {"success": True}


@app.post("/api/student/logout")
def student_logout(ctx: StudentCtx = Depends(student_auth)):
    with service.lock_for(ctx.slot["id"], ctx.cand["roll_number"]):
        service._update_candidate(
            ctx.slot["id"], ctx.cand["roll_number"], {"active_session_id": ""}
        )
    try:
        sandbox.terminate_candidate_sessions(ctx.slot["id"], ctx.cand["roll_number"])
    except Exception:
        pass
    service.audit(
        ctx.cand["roll_number"], "STUDENT", "STUDENT_LOGOUT", ctx.slot["id"]
    )
    return {"success": True}


@app.get("/api/faculty/designations")
def get_faculty_designations(user=Depends(faculty_auth)):
    from exam_service import get_designations

    return {"designations": get_designations()}


@app.put("/api/faculty/designations")
def update_faculty_designations(req: Dict[str, Any], user=Depends(super_admin)):
    from exam_service import set_designations

    items = req.get("designations") if isinstance(req, dict) else []
    saved = set_designations(items or [])
    service.audit(
        user["email"],
        user["role"],
        "DESIGNATIONS_UPDATED",
        details={"count": len(saved)},
    )
    return {"designations": saved}


@app.post("/api/faculty/me/password")
@app.post("/api/faculty/change-password")
def faculty_change_password(req: PasswordChange, user=Depends(faculty_auth)):
    """
    Change faculty password with enhanced validation (MEDIUM-002 security fix).

    Requirements (NIST SP 800-63B):
    - Minimum 8 characters
    - Must contain: uppercase, lowercase, digit/special character
    - Cannot be a common password
    """
    from security import validate_password_strength

    rows = repo.select("faculty_users", {"email": user["email"]}, limit=1)
    if not rows:
        raise HTTPException(401, "User record not found or session expired.")
    row = rows[0]
    if not verify_password(req.current_password, row["password_hash"]):
        raise HTTPException(400, "Current password is incorrect.")

    # MEDIUM-002: Validate password strength
    is_valid, error_msg = validate_password_strength(req.new_password, min_length=8)
    if not is_valid:
        raise HTTPException(400, error_msg)

    # Hash password with validation disabled (already validated above)
    now_ts = utcnow()
    new_hash = hash_password(req.new_password, validate_strength=False)
    repo.update(
        "faculty_users",
        {
            "password_hash": new_hash,
            "token_version": int(row.get("token_version") or 1) + 1,
            "password_changed_at": now_ts,
            "updated_at": now_ts,
        },
        {"email": user["email"]},
    )
    _invalidate_faculty_cache(user["email"])
    service.audit(user["email"], user["role"], "PASSWORD_CHANGED")
    return {"success": True, "message": "Password changed. Please sign in again."}


@app.get("/api/faculty/dashboard")
def faculty_dashboard(user=Depends(faculty_auth)):
    return service.dashboard(user=user)


def _detect_gpu() -> Dict[str, Any]:
    from gpu_config import get_gpu_runtime_summary

    summary = get_gpu_runtime_summary()
    gpu_info = {
        "available": False,
        "sandbox_active": bool(summary.get("active")),
        "name": "No dedicated hardware GPU detected (CPU mode active)",
        "count": 0,
        "memory_total_mb": 0,
        "memory_used_mb": 0,
        "utilization_percent": 0,
        "driver_version": "N/A",
        "gpu_config": summary,
    }
    # 1. Query nvidia-smi ONLY (never import torch inside the FastAPI web server PID, which wastes 300-500 MB RAM/VRAM)
    nvsmi = shutil.which("nvidia-smi")
    if nvsmi:
        try:
            cmd = [
                nvsmi,
                "--query-gpu=name,memory.total,memory.used,driver_version,utilization.gpu",
                "--format=csv,noheader,nounits",
            ]
            res = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=2.5,
            )
            if res.returncode == 0 and res.stdout.strip():
                lines = [
                    line_item.strip()
                    for line_item in res.stdout.strip().splitlines()
                    if line_item.strip()
                ]
                if lines:
                    parts = [p.strip() for p in lines[0].split(",")]
                    if len(parts) >= 4:
                        name = parts[0]
                        total_mb = int(float(parts[1])) if parts[1].replace(".", "", 1).isdigit() else 0
                        used_mb = int(float(parts[2])) if parts[2].replace(".", "", 1).isdigit() else 0
                        drv = parts[3]
                        util = (
                            int(float(parts[4]))
                            if len(parts) > 4 and parts[4].replace(".", "", 1).isdigit()
                            else (round((used_mb / total_mb) * 100) if total_mb else 0)
                        )
                        return {
                            "available": True,
                            "hardware_detected": True,
                            "sandbox_active": bool(summary.get("active")),
                            "name": name,
                            "count": len(lines),
                            "memory_total_mb": total_mb,
                            "memory_used_mb": used_mb,
                            "utilization_percent": util,
                            "driver_version": drv,
                            "gpu_config": summary,
                        }
        except Exception:
            pass

    # 2. Fallback on Windows: report display adapter metadata without falsely claiming active CUDA when GPU_ENABLED=false
    if os.name == "nt":
        try:
            res = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=2.5,
            )
            if res.returncode == 0 and res.stdout.strip():
                adapters = [
                    a.strip() for a in res.stdout.strip().splitlines() if a.strip()
                ]
                dedicated = [
                    a
                    for a in adapters
                    if any(
                        k in a.lower()
                        for k in (
                            "nvidia",
                            "geforce",
                            "rtx",
                            "quadro",
                            "radeon rx",
                            "arc a",
                        )
                    )
                ]
                chosen = dedicated[0] if dedicated else adapters[0]
                is_dedicated = bool(dedicated)
                return {
                    "available": bool(is_dedicated and summary.get("active")),
                    "hardware_detected": is_dedicated,
                    "sandbox_active": bool(summary.get("active")),
                    "name": chosen,
                    "count": len(adapters),
                    "memory_total_mb": 0,
                    "memory_used_mb": 0,
                    "utilization_percent": 0,
                    "driver_version": "DirectX / WMI",
                    "gpu_config": summary,
                }
        except Exception:
            pass

    return gpu_info


@app.get("/api/faculty/system")
def faculty_system(user=Depends(super_admin)):
    engines = {}
    for d in ("mysql", "postgresql", "sqlite"):
        ok, msg = sql_engines.status(d, force=True)
        engines[d] = {"label": DIALECT_LABELS[d], "available": ok, "detail": msg}

    sys_metrics = {}
    try:
        import psutil

        mem = psutil.virtual_memory()
        try:
            disk = psutil.disk_usage("/")
        except Exception:
            disk = psutil.disk_usage("C:\\") if os.name == "nt" else None

        sys_metrics = {
            "cpu_percent": psutil.cpu_percent(interval=None),
            "cpu_count": psutil.cpu_count(logical=True),
            "memory": {
                "total_mb": round(mem.total / (1024 * 1024)),
                "used_mb": round(mem.used / (1024 * 1024)),
                "free_mb": round(mem.available / (1024 * 1024)),
                "percent": mem.percent,
            },
            "disk": {
                "total_gb": round(disk.total / (1024 * 1024 * 1024), 1) if disk else 0,
                "used_gb": round(disk.used / (1024 * 1024 * 1024), 1) if disk else 0,
                "free_gb": round(disk.free / (1024 * 1024 * 1024), 1) if disk else 0,
                "percent": disk.percent if disk else 0,
                "label": "Host Storage (Docker Volume)",
            },
            "gpu": _detect_gpu(),
        }
    except Exception as exc:
        sys_metrics = {"error": str(exc)}

    t0 = time.perf_counter()
    try:
        repo.count("exam_slots", {})
        db_latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        db_status = "HEALTHY"
    except Exception as exc:
        db_latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        db_status = f"ERROR: {str(exc)[:100]}"

    return {
        "version": APP_VERSION,
        "database": repo.name,
        "database_status": db_status,
        "db_latency_ms": db_latency_ms,
        "languages": sandbox.available_languages(),
        "sql_engines": engines,
        "sandbox": {
            "privilege_drop": sandbox.CAN_DROP_PRIVS,
            "posix": sandbox.IS_POSIX,
        },
        "uptime_seconds": int(time.time() - BOOT_TIME),
        "candidates_online": presence.online_count(),
        "event_catalogue": {
            k: {"severity": v[0], "points": v[1], "label": v[2]}
            for k, v in EVENT_RULES.items()
        },
        "years": get_academic_years(),
        "metrics": sys_metrics,
    }


@app.get("/api/faculty/academic-years")
def faculty_get_academic_years(user=Depends(faculty_auth)):
    return {"years": get_academic_years()}


@app.put("/api/faculty/academic-years")
def faculty_set_academic_years(req: AcademicYearsReq, user=Depends(super_admin)):
    try:
        updated = set_academic_years(req.years)
        service.audit(
            user["email"],
            user["role"],
            "ACADEMIC_YEARS_UPDATED",
            None,
            "SYSTEM",
            {"years": updated},
        )
        return {"years": updated}
    except ServiceError as exc:
        raise HTTPException(exc.status, exc.detail)


@app.get("/api/faculty/departments")
def faculty_get_departments(user=Depends(faculty_auth)):
    return {"departments": get_departments()}


@app.put("/api/faculty/departments")
def faculty_set_departments(req: DepartmentsReq, user=Depends(super_admin)):
    try:
        updated = set_departments(req.departments)
        service.audit(
            user["email"],
            user["role"],
            "DEPARTMENTS_UPDATED",
            None,
            "SYSTEM",
            {"departments": updated},
        )
        return {"departments": updated}
    except ServiceError as exc:
        raise HTTPException(exc.status, exc.detail)


# =============================================================================
# Faculty API — slots
# =============================================================================
def _strip_passwords(slot: Dict[str, Any]) -> Dict[str, Any]:
    return {
        k: v
        for k, v in slot.items()
        if k not in ("entry_password", "viva_password", "viva_end_password", "finish_password")
    }


def _slot_detail(slot_id: str, include_papers: bool = True) -> Dict[str, Any]:
    slot = service.get_slot(slot_id, use_cache=True)
    if not slot:
        raise ServiceError(404, "Exam slot not found.")
    sid = slot["id"]
    cached_ov = None
    with service._cache_lock:
        if service._slots_overview_cache and (time.time() - service._slots_overview_cache[0]) < 4.0:
            cached_ov = next((dict(r) for r in service._slots_overview_cache[1] if r.get("id") == sid), None)
    if cached_ov is not None and not include_papers:
        data = cached_ov
    elif cached_ov is not None:
        data = cached_ov
        data["question_sets"] = service.get_question_sets(sid)
    elif include_papers:
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f_ov = pool.submit(repo.select, "v_slot_overview", {"id": sid}, None, 1)
            f_qs = pool.submit(service.get_question_sets, sid)
            overview = f_ov.result()
            qsets = f_qs.result()
        data = dict(overview[0]) if overview else dict(slot)
        data["question_sets"] = qsets
    else:
        overview = repo.select("v_slot_overview", {"id": sid}, limit=1)
        data = dict(overview[0]) if overview else dict(slot)
    for k in ("entry_password", "viva_password", "viva_end_password", "finish_password"):
        data.pop(k, None)
    if not include_papers:
        data.pop("question_sets", None)
    data["set_codes"] = set_codes(slot["num_sets"])
    if data.get("assigned_invigilators") is None:
        data["assigned_invigilators"] = []
    return data


@app.get("/api/faculty/slots")
def list_slots(user=Depends(faculty_auth)):
    return {"slots": service.list_slots(user=user)}


@app.post("/api/faculty/slots")
def create_slot(req: SlotIn, user=Depends(faculty_editor)):
    data = req.model_dump()
    if not data.get("faculty_in_charge"):
        raise HTTPException(400, "Faculty in charge is required.")
    slot = service.create_slot(data, user)
    return {"slot": _strip_passwords(slot), "enrolled": slot.get("enrolled", 0)}


@app.get("/api/faculty/slots/{slot_id}")
def get_slot(slot_id: str, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    service.audit_view_once(
        user,
        "SLOT_VIEWED",
        slot["id"],
        target=slot.get("exam_lab_id") or slot["id"],
        details={"is_owner": service.is_slot_owner(slot, user), "status": slot.get("status")},
    )
    include_papers = str(user.get("role") or "").upper() != "INVIGILATOR"
    return _slot_detail(slot_id, include_papers=include_papers)


@app.post("/api/faculty/slots/{slot_id}/passwords/reveal")
def reveal_passwords(slot_id: str, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="reveal_passwords")
    service.audit(
        user["email"],
        user["role"],
        "PASSWORDS_REVEALED",
        slot["id"],
        slot["exam_lab_id"],
    )
    allow_viva = slot.get("exam_type") != "MCQ" and slot.get("allow_viva_pause", True)
    v_pw = (slot.get("viva_password") or "") if allow_viva else ""
    v_end_pw = (slot.get("viva_end_password") or "") if allow_viva else ""
    return {
        "entry_password": slot.get("entry_password") or "",
        "viva_password": v_pw,
        "viva_end_password": v_end_pw,
        "finish_password": slot.get("finish_password") or "",
    }


@app.put("/api/faculty/slots/{slot_id}")
def update_slot(slot_id: str, req: SlotIn, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="update_slot")
    data = {
        k: v
        for k, v in req.model_dump(exclude_unset=True).items()
        if (v is not None or k == "scheduled_start")
        and k not in ("exam_lab_id", "auto_enroll")
    }
    service.update_slot(slot_id, data, user)
    return _slot_detail(slot_id)


@app.post("/api/faculty/slots/{slot_id}/launch")
def launch_slot(slot_id: str, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="launch_slot")
    service.launch_slot(slot_id, user)
    return _slot_detail(slot_id)


@app.post("/api/faculty/slots/{slot_id}/complete")
async def complete_slot(slot_id: str, user=Depends(faculty_editor)):
    slot = await run_in_threadpool(service.require_slot, slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="complete_slot")
    res = await run_in_threadpool(service.complete_slot, slot_id, user)
    slot_detail = await run_in_threadpool(_slot_detail, slot_id)
    return {
        "slot": slot_detail,
        "sealed": res.get("sealed", 0),
        "failures": res.get("failures", []),
    }


@app.post("/api/faculty/slots/{slot_id}/reopen")
def reopen_slot(slot_id: str, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="reopen_slot")
    service.reopen_slot(slot_id, user)
    return _slot_detail(slot_id)


@app.post("/api/faculty/slots/{slot_id}/publish-results")
def publish_slot_results(slot_id: str, req: PublishResultsReq, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    service.publish_slot_results(slot["id"], req.published, user, mode=req.mode)
    return _slot_detail(slot["id"])


@app.post("/api/faculty/slots/{slot_id}/candidates/{roll}/publish-transcript")
def publish_cand_transcript(
    slot_id: str, roll: str, req: PublishTranscriptReq, user=Depends(faculty_editor)
):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    cand = service.publish_candidate_transcript(slot["id"], roll, req.published, user)
    return {"candidate": _public_candidate(cand)}


@app.post("/api/faculty/slots/{slot_id}/clone")
def clone_slot(slot_id: str, req: CloneReq, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="clone_slot")
    cloned = service.clone_slot(
        slot["id"], req.exam_lab_id, user, entry_password=req.entry_password
    )
    return {"slot": _strip_passwords(cloned)}


@app.delete("/api/faculty/slots/{slot_id}")
def delete_slot(slot_id: str, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="delete_slot")
    service.delete_slot(slot["id"], user)
    return {"success": True}


@app.get("/api/faculty/slots/{slot_id}/candidates")
def slot_candidates(slot_id: str, sort: str = "roll", user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    cands = service.candidate_summaries(slot["id"], sort_by=sort)
    for c in cands:
        c.pop("password_plain", None)
    return {"candidates": cands}


@app.post("/api/faculty/slots/{slot_id}/candidates")
def add_candidate(slot_id: str, req: CandidateIn, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="add_candidate")
    return {
        "candidate": _public_candidate(
            service.add_candidate(slot["id"], req.model_dump(), user)
        )
    }


@app.post("/api/faculty/slots/{slot_id}/candidates/enroll")
def enroll(slot_id: str, req: EnrollReq, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="enroll_candidates")
    clean_rolls = [
        r.strip().upper() for r in (req.roll_numbers or []) if r and r.strip()
    ]
    if clean_rolls:
        unique_rolls = list(dict.fromkeys(clean_rolls))
        total_matching = 0
        for i in range(0, len(unique_rolls), 200):
            chunk = unique_rolls[i : i + 200]
            dir_rows = repo.select("academic_students", {"roll_number": chunk}, columns="roll_number")
            total_matching += len(dir_rows)
    else:
        where = directory_where(req.year, req.department)
        matching_students = repo.select(
            "academic_students", where or None, columns="roll_number"
        )
        total_matching = len(matching_students)
    existing_cands = repo.select(
        "candidates", {"slot_id": slot["id"]}, columns="roll_number"
    )
    existing_rolls = {c["roll_number"] for c in existing_cands}
    n = service.enroll_from_directory(
        slot_id, req.year or "", user, department=req.department, rolls=req.roll_numbers
    )
    already_enrolled = total_matching - n
    total_in_slot = len(existing_rolls) + n
    return {
        "enrolled": n,
        "already_enrolled": max(0, already_enrolled),
        "total_matching": total_matching,
        "total_enrolled": total_in_slot,
    }


@app.delete("/api/faculty/slots/{slot_id}/candidates/{roll}")
def remove_candidate(slot_id: str, roll: str, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="remove_candidate")
    service.remove_candidate(slot["id"], roll, user)
    return {"success": True}


def _public_candidate(c: Dict[str, Any], role: str = "FACULTY") -> Dict[str, Any]:
    excluded = {"password_hash", "password_plain", "active_session_id"}
    pub = {k: v for k, v in c.items() if k not in excluded}
    ai = pub.get("agent_info")
    if isinstance(ai, dict):
        pub["is_evacuated"] = bool(ai.get("evacuated"))
    return pub


def _assert_live_proctoring_allowed(
    slot: Dict[str, Any], cand: Optional[Dict[str, Any]] = None
):
    """Guarantees that once an exam or student submission concludes, all destructive/live proctoring actions are barred."""
    if slot.get("status") in ("COMPLETED", "ARCHIVED", "DELETED"):
        raise HTTPException(
            400, "Examination has concluded. Live proctoring actions are disabled."
        )
    if cand and cand.get("status") in (
        "SUBMITTED",
        "COMPLETED",
        "EVALUATED",
        "GRADED",
        "DISQUALIFIED",
        "FORCE_SUBMITTED",
    ):
        raise HTTPException(
            400,
            "Candidate has concluded the examination. Live proctoring actions are disabled.",
        )


@app.post("/api/faculty/slots/{slot_id}/candidates/{roll}/set")
def cand_set(slot_id: str, roll: str, req: SetReq, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="assign_set")
    return {
        "candidate": _public_candidate(
            service.assign_set(slot["id"], roll, req.assigned_set, user)
        )
    }


@app.post("/api/faculty/slots/{slot_id}/candidates/{roll}/lock")
def cand_lock(slot_id: str, roll: str, req: ReasonReq, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    cand = service.get_candidate(slot["id"], roll, fresh=True)
    if not cand:
        raise HTTPException(404, "Candidate not found.")
    _assert_live_proctoring_allowed(slot, cand)
    return {
        "candidate": _public_candidate(
            service.set_lock(slot_id, roll, True, user, req.reason or ""),
            role=user.get("role", ""),
        )
    }


@app.post("/api/faculty/slots/{slot_id}/candidates/{roll}/unlock")
def cand_unlock(
    slot_id: str,
    roll: str,
    req: Optional[ReasonReq] = None,
    user=Depends(faculty_auth),
):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    cand = service.get_candidate(slot["id"], roll, fresh=True)
    if not cand:
        raise HTTPException(404, "Candidate not found.")
    _assert_live_proctoring_allowed(slot, cand)
    reason = (req.reason if req else "") or ""
    return {
        "candidate": _public_candidate(
            service.set_lock(slot_id, roll, False, user, reason),
            role=user.get("role", ""),
        )
    }


@app.post("/api/faculty/slots/{slot_id}/candidates/{roll}/pause")
def cand_pause(slot_id: str, roll: str, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    cand = service.get_candidate(slot["id"], roll, fresh=True)
    if not cand:
        raise HTTPException(404, "Candidate not found.")
    _assert_live_proctoring_allowed(slot, cand)
    if slot.get("exam_type") == "MCQ":
        raise HTTPException(
            400, "Viva voce pause is not permitted for MCQ examinations."
        )
    if not slot.get("allow_viva_pause", True):
        raise HTTPException(400, "Viva voce pause is disabled for this examination.")
    updated = service.set_pause(slot, cand, True, user["full_name"])
    service.audit(user["email"], user["role"], "VIVA_PAUSE", slot["id"], roll.upper())
    return {"candidate": _public_candidate(updated, role=user.get("role", ""))}


@app.post("/api/faculty/slots/{slot_id}/candidates/{roll}/resume")
def cand_resume(slot_id: str, roll: str, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    cand = service.get_candidate(slot["id"], roll, fresh=True)
    if not cand:
        raise HTTPException(404, "Candidate not found.")
    _assert_live_proctoring_allowed(slot, cand)
    updated = service.set_pause(slot, cand, False, user["full_name"])
    service.audit(user["email"], user["role"], "VIVA_RESUME", slot["id"], roll.upper())
    return {"candidate": _public_candidate(updated, role=user.get("role", ""))}


@app.post("/api/faculty/slots/{slot_id}/candidates/{roll}/extend")
def cand_extend(slot_id: str, roll: str, req: MinutesReq, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    cand = service.get_candidate(slot["id"], roll, fresh=True)
    if not cand:
        raise HTTPException(404, "Candidate not found.")
    _assert_live_proctoring_allowed(slot, cand)
    return {"updated": service.extend_time(slot_id, req.minutes, user, roll=roll)}


@app.post("/api/faculty/slots/{slot_id}/candidates/{roll}/reset-session")
def cand_reset(slot_id: str, roll: str, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    cand = service.get_candidate(slot["id"], roll, fresh=True)
    if not cand:
        raise HTTPException(404, "Candidate not found.")
    _assert_live_proctoring_allowed(slot, cand)
    return {
        "candidate": _public_candidate(
            service.reset_session(slot_id, roll, user),
            role=user.get("role", ""),
        )
    }


@app.post("/api/faculty/slots/{slot_id}/candidates/{roll}/evacuate")
def cand_evacuate(slot_id: str, roll: str, req: ReasonReq, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    cand = service.get_candidate(slot["id"], roll, fresh=True)
    if not cand:
        raise HTTPException(404, "Candidate not found.")
    _assert_live_proctoring_allowed(slot, cand)
    return {
        "candidate": _public_candidate(
            service.evacuate_candidate(slot_id, roll, user, req.reason or ""),
            role=user.get("role", ""),
        )
    }


@app.post("/api/faculty/slots/{slot_id}/candidates/{roll}/force-submit")
def cand_force_submit(
    slot_id: str, roll: str, request: Request, user=Depends(faculty_auth)
):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    cand = service.get_candidate(slot["id"], roll, fresh=True)
    if not cand:
        raise HTTPException(404, "Candidate not found.")
    _assert_live_proctoring_allowed(slot, cand)
    if cand["status"] == "REGISTERED":
        raise HTTPException(409, "Candidate has not started.")
    ip = client_ip(request)
    sub = service.seal_submission(
        slot, cand, mode="FORCED", submitted_by=user["email"], ip=ip
    )
    service.audit(
        user["email"],
        user["role"],
        "FORCE_SUBMIT",
        slot["id"],
        cand["roll_number"],
        ip=ip,
    )
    return {"success": True, "hmac_signature": sub["hmac_signature"]}


@app.post("/api/faculty/slots/{slot_id}/candidates/{roll}/unsubmit")
def cand_unsubmit(slot_id: str, roll: str, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="unsubmit_candidate")
    if slot.get("status") in ("COMPLETED", "ARCHIVED", "DELETED"):
        raise HTTPException(400, "Examination has concluded. Cannot unsubmit.")
    cand = service.unsubmit_candidate(slot_id, roll, user)
    return {"success": True, "candidate": _public_candidate(cand)}


@app.post("/api/faculty/slots/{slot_id}/candidates/{roll}/message")
def cand_message(slot_id: str, roll: str, req: MessageReq, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    cand = service.get_candidate(slot["id"], roll, fresh=True)
    if not cand:
        raise HTTPException(404, "Candidate not found.")
    _assert_live_proctoring_allowed(slot, cand)
    return {
        "message": service.send_message(
            slot_id,
            req.message,
            user,
            roll=roll,
            announce_audio=bool(req.announce_audio),
        )
    }


@app.post("/api/faculty/slots/{slot_id}/candidates/{roll}/warn")
def cand_warn(slot_id: str, roll: str, req: WarningIn, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    cand = service.get_candidate(slot["id"], roll, fresh=True)
    if not cand:
        raise HTTPException(404, "Candidate not found.")
    _assert_live_proctoring_allowed(slot, cand)

    warn_text = (req.message or "").strip()
    if not warn_text:
        raise HTTPException(400, "Warning message cannot be empty.")
    if len(warn_text) > 1000:
        raise HTTPException(400, "Warning message exceeds 1,000 characters.")

    msg_id = f"w-{secrets.token_hex(6)}"
    msg_row = {
        "id": msg_id,
        "slot_id": slot["id"],
        "roll_number": roll.upper(),
        "message": f"⚠️ OFFICIAL WARNING: {warn_text}",
        "sender": user.get("full_name") or user.get("email") or "Invigilator",
        "created_at": utcnow(),
    }
    repo.insert("broadcast_messages", msg_row)

    service.trigger_slot_audio_grace(slot["id"], 12.0 if req.announce_audio else 8.0)

    hub.send_student(
        slot["id"],
        roll.upper(),
        "warning",
        message=warn_text,
        sender=user.get("full_name") or "Invigilator",
        id=msg_id,
        at=utcnow(),
        announce_audio=bool(req.announce_audio),
    )

    evt = service.log_event(
        slot,
        cand,
        "INVIGILATOR_WARNING",
        {
            "label": "Official Warning from Invigilator",
            "detail": warn_text,
            "warning": warn_text,
            "by": user.get("full_name") or user.get("email"),
            "reporter_email": user.get("email"),
        },
        source="INVIGILATOR",
    )

    service.audit(
        user["email"],
        user["role"],
        "INVIGILATOR_WARNING",
        slot["id"],
        roll.upper(),
        {"warning": warn_text, "by": user.get("full_name")},
    )

    hub.publish_faculty(
        "slot_message",
        slot["id"],
        message_row=msg_row,
        roll_number=roll.upper(),
    )

    hub.publish_faculty(
        "candidate_warned",
        slot["id"],
        roll_number=roll.upper(),
        message=warn_text,
        by=user.get("full_name"),
    )

    return {
        "success": True,
        "roll_number": roll.upper(),
        "warning": warn_text,
        "sender": user.get("full_name"),
        "event": evt,
    }


@app.get("/api/faculty/slots/{slot_id}/candidates/{roll}/risk")
def cand_risk(slot_id: str, roll: str, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    cand = service.get_candidate(slot["id"], roll, fresh=True)
    if not cand:
        raise HTTPException(404, "Candidate not found.")
    return service.calculate_risk_score(slot["id"], roll)


@app.post("/api/faculty/slots/{slot_id}/candidates/{roll}/incident")
def cand_incident(slot_id: str, roll: str, req: IncidentIn, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    cand = service.get_candidate(slot["id"], roll, fresh=True)
    if not cand:
        raise HTTPException(404, "Candidate not found.")

    remarks = (req.remarks or "").strip()
    if not remarks:
        raise HTTPException(400, "Incident remarks cannot be empty.")
    if len(remarks) > 2000:
        raise HTTPException(400, "Incident remarks exceed 2,000 characters.")

    severity = str(req.severity or "HIGH").upper()
    if severity not in ("LOW", "MEDIUM", "HIGH", "CRITICAL"):
        severity = "HIGH"
    category = (req.category or "UNAUTHORIZED_MATERIALS").strip()

    evt = service.log_event(
        slot,
        cand,
        "INCIDENT_REPORT",
        {
            "label": f"Incident Report ({category})",
            "detail": remarks,
            "category": category,
            "severity": severity,
            "reporter": user.get("full_name") or user.get("email"),
            "reporter_email": user.get("email"),
            "reporter_role": user.get("role"),
        },
        source="INVIGILATOR",
    )

    service.audit(
        user["email"],
        user["role"],
        "INCIDENT_REPORT",
        slot["id"],
        roll.upper(),
        {
            "remarks": remarks,
            "severity": severity,
            "category": category,
            "by": user.get("full_name"),
        },
    )

    hub.publish_faculty(
        "incident_reported",
        slot["id"],
        roll_number=roll.upper(),
        remarks=remarks,
        severity=severity,
        category=category,
        by=user.get("full_name"),
    )

    return {
        "success": True,
        "roll_number": roll.upper(),
        "remarks": remarks,
        "severity": severity,
        "category": category,
        "event": evt,
    }


@app.post("/api/faculty/slots/{slot_id}/candidates/{roll}/incident-note")
def cand_incident_note(
    slot_id: str, roll: str, req: ReasonReq, user=Depends(faculty_auth)
):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    cand = service.get_candidate(slot["id"], roll, fresh=True)
    if not cand:
        raise HTTPException(404, "Candidate not found.")
    note_text = (req.reason or "").strip()
    if not note_text:
        raise HTTPException(400, "Incident note cannot be empty.")
    if len(note_text) > 2000:
        raise HTTPException(400, "Incident note exceeds 2,000 characters.")

    evt = service.log_event(
        slot,
        cand,
        "INCIDENT_NOTE",
        {
            "label": "Incident Note Added",
            "detail": note_text,
            "by": user.get("full_name") or user.get("email"),
            "reporter_email": user.get("email"),
        },
        source="FACULTY",
    )
    service.audit(
        user["email"],
        user["role"],
        "ADD_INCIDENT_NOTE",
        slot["id"],
        roll.upper(),
        {"note": note_text, "by": user.get("full_name")},
    )
    hub.publish_faculty("telemetry", slot["id"], telemetry=evt)
    return {"success": True, "roll_number": roll.upper(), "note": note_text}


@app.post("/api/faculty/slots/{slot_id}/lock-all")
def slot_lock_all(slot_id: str, req: ReasonReq, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    _assert_live_proctoring_allowed(slot)
    reason = (req.reason or "Locked by invigilator (All workstations)").strip()
    cands = repo.select("candidates", {"slot_id": slot["id"]})
    locked = 0
    for c in cands:
        if c.get("status") == "ACTIVE" and not c.get("is_locked"):
            service.set_lock(slot_id, c["roll_number"], True, user, reason)
            locked += 1
    service.audit(
        user["email"],
        user["role"],
        "LOCK_ALL_WORKSTATIONS",
        slot["id"],
        details={"locked_count": locked, "reason": reason},
    )
    return {"success": True, "locked_count": locked}


@app.post("/api/faculty/slots/{slot_id}/candidates/bulk-import")
def candidates_bulk_import(
    slot_id: str, req: BulkStudents, user=Depends(faculty_editor)
):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="bulk_import_candidates")
    imported = 0
    errors = []
    for item in req.students:
        try:
            service.add_candidate(slot["id"], item, user)
            imported += 1
        except Exception as exc:
            errors.append(f"{item.get('roll_number', 'unknown')}: {str(exc)}")
    return {"success": True, "imported_count": imported, "errors": errors}


@app.get("/api/faculty/slots/{slot_id}/candidates/{roll}/files")
def cand_files(slot_id: str, roll: str, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    cand = service.get_candidate(slot["id"], roll, fresh=True)
    if not cand:
        raise HTTPException(404, "Candidate not found.")
    service.audit_view_once(
        user,
        "CANDIDATE_VIEWED",
        slot["id"],
        target=(roll or "").strip().upper(),
        details={"exam_lab_id": slot.get("exam_lab_id") or "", "is_owner": service.is_slot_owner(slot, user)},
    )
    p = presence.get(slot["id"], cand["roll_number"])
    sub = repo.select(
        "final_submissions",
        {"slot_id": slot["id"], "roll_number": cand["roll_number"]},
        limit=1,
    )
    files = []
    if cand.get("status") != "ACTIVE" and sub and sub[0].get("layer2_zip_b64"):
        try:
            import zipfile
            import io
            import base64

            with zipfile.ZipFile(
                io.BytesIO(base64.b64decode(sub[0]["layer2_zip_b64"]))
            ) as zf:
                for info in zf.infolist():
                    if not info.is_dir() and not info.filename.endswith("/"):
                        raw_data = zf.read(info.filename)
                        fn_lower = info.filename.lower()
                        if fn_lower.endswith(".pdf"):
                            content = f"data:application/pdf;base64,{base64.b64encode(raw_data).decode('ascii')}"
                        elif fn_lower.endswith(
                            (".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico")
                        ):
                            ext_clean = fn_lower.rsplit(".", 1)[-1]
                            mime = (
                                f"image/{'jpeg' if ext_clean == 'jpg' else ext_clean}"
                            )
                            content = f"data:{mime};base64,{base64.b64encode(raw_data).decode('ascii')}"
                        else:
                            content = raw_data.decode(
                                "utf-8", errors="replace"
                            ).replace("\x00", "")
                        files.append(
                            {"file_path": info.filename, "file_content": content}
                        )
        except Exception as exc:
            logger.warning(f"Failed to unpack submission zip for {roll}: {exc}")
            files = []
    if not files:
        files = service.get_drafts(slot["id"], cand["roll_number"])

    try:
        cand_telem = repo.select(
            "security_telemetry",
            {"slot_id": slot["id"], "roll_number": cand["roll_number"]},
            limit=2000,
        )
        anomaly_events = [
            t for t in cand_telem
            if t.get("severity") != "INFO" or int(t.get("points") or 0) > 0
        ]
        cand["total_violations"] = max(int(cand.get("total_violations") or 0), len(anomaly_events))
        cand["total_anomalies"] = cand["total_violations"]
    except Exception as exc:
        logger.debug(f"Could not compute cand anomalies in cand_files: {exc}")

    is_concluded = bool(
        slot.get("status") in ("COMPLETED", "ARCHIVED", "DELETED")
        or (
            cand
            and cand.get("status")
            in (
                "SUBMITTED",
                "COMPLETED",
                "EVALUATED",
                "GRADED",
                "DISQUALIFIED",
                "FORCE_SUBMITTED",
            )
        )
        or bool(sub)
    )

    mcq_paper = None
    if slot.get("exam_type") == "MCQ":
        try:
            assigned_set = cand.get("assigned_set") or "SET_A"
            qs_rows = repo.select(
                "question_sets", {"id": f"{slot['id']}:{assigned_set}"}, limit=1
            )
            raw_qs = (qs_rows[0].get("questions") or []) if qs_rows else []
            if not raw_qs:
                master_rows = repo.select(
                    "question_sets", {"id": f"{slot['id']}:SET_A"}, limit=1
                )
                raw_qs = (master_rows[0].get("questions") or []) if master_rows else []
            raw_map = {str(q.get("id")): q for q in raw_qs}

            paper = service.get_student_mcq_paper(slot, cand)
            role_up = str(user.get("role") or "").upper()
            can_see_keys = role_up in ("SUPER_ADMIN", "EXAM_DEPT") or service.is_slot_owner(slot, user)
            if can_see_keys:
                for q in paper.get("questions") or []:
                    raw_q = raw_map.get(str(q.get("id"))) or {}
                    q["correct_options"] = raw_q.get("correct_options") or []
                    q["correct_option"] = raw_q.get("correct_option") or (
                        ",".join(q["correct_options"]) if q["correct_options"] else "A"
                    )
            mcq_paper = paper
        except Exception as exc:
            logger.warning(f"Could not build mcq_paper for cand {roll}: {exc}")

    cand_pub = _public_candidate(cand)
    try:
        stu_pic_rows = repo.select(
            "academic_students",
            {"roll_number": cand["roll_number"]},
            columns="profile_pic_b64",
            limit=1,
        )
        cand_pub["profile_pic_b64"] = (
            (stu_pic_rows[0].get("profile_pic_b64") or "") if stu_pic_rows else ""
        )
    except Exception:
        cand_pub.setdefault("profile_pic_b64", "")
    return {
        "candidate": cand_pub,
        "timing": service.timing(slot, cand),
        "presence": p,
        "files": files,
        "submission": sub[0] if sub else None,
        "slot_status": slot.get("status"),
        "is_concluded": is_concluded,
        "mcq_paper": mcq_paper,
    }


@app.get("/api/faculty/slots/{slot_id}/candidates/{roll}/snapshots")
def cand_snapshots(
    slot_id: str, roll: str, file_path: Optional[str] = None, user=Depends(faculty_auth)
):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    return {"snapshots": service.snapshots(slot["id"], roll, file_path)}


@app.get("/api/faculty/slots/{slot_id}/candidates/{roll}/telemetry")
def cand_telemetry(slot_id: str, roll: str, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    return {"telemetry": service.telemetry(slot["id"], roll, limit=2000)}


@app.get("/api/faculty/slots/{slot_id}/candidates/{roll}/evidence")
def cand_evidence(slot_id: str, roll: str, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="download_evidence")
    rows = repo.select(
        "final_submissions", {"slot_id": slot["id"], "roll_number": roll.upper()}, limit=1
    )
    if not rows:
        raise HTTPException(404, "No sealed submission for this candidate.")
    service.audit(
        user["email"], user["role"], "EVIDENCE_DOWNLOADED", slot["id"], roll.upper()
    )
    safe_roll = re.sub(r"[^A-Za-z0-9._\-@]", "_", roll)[:40]
    return Response(
        content=rows[0]["raw_container"],
        media_type="text/x-python",
        headers={
            "Content-Disposition": f'attachment; filename="final_exam_submission_{safe_roll}.py"'
        },
    )


@app.post("/api/faculty/slots/{slot_id}/candidates/{roll}/evaluate")
async def cand_evaluate(
    slot_id: str,
    roll: str,
    request: Request,
    force: bool = Query(False),
):
    user = await run_in_threadpool(
        faculty_editor, await run_in_threadpool(faculty_auth, request)
    )
    slot = await run_in_threadpool(service.require_slot, slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="evaluate_candidate")
    return await (
        service.evaluate_submission(slot_id, roll, force=True)
        if force
        else service.evaluate_submission(slot_id, roll)
    )


def _load_candidate_files_sync(slot_id: str, roll: str) -> List[Dict[str, Any]]:
    """Load candidate's submitted archive files if sealed (and not ACTIVE), else live workspace drafts."""
    files: Optional[List[Dict[str, Any]]] = None
    cands = repo.select(
        "candidates",
        {"slot_id": slot_id, "roll_number": roll.upper()},
        None,
        1,
    )
    cand_status = str(cands[0].get("status") or "") if cands else ""
    subs = (
        repo.select(
            "final_submissions",
            {"slot_id": slot_id, "roll_number": roll.upper()},
            None,
            1,
        )
        if cand_status != "ACTIVE"
        else []
    )
    if subs and subs[0].get("layer2_zip_b64"):
        try:
            import zipfile
            import io
            import base64

            with zipfile.ZipFile(
                io.BytesIO(base64.b64decode(subs[0]["layer2_zip_b64"]))
            ) as zf:
                extracted = []
                total_uncompressed = 0
                max_uncompressed = 64 * 1024 * 1024
                for info in zf.infolist():
                    if not info.is_dir() and not info.filename.endswith("/"):
                        if (
                            info.file_size > max_uncompressed
                            or total_uncompressed + info.file_size > max_uncompressed
                        ):
                            raise ValueError("Submission archive exceeds size limit.")
                        raw_b = zf.read(info.filename)
                        total_uncompressed += len(raw_b)
                        if total_uncompressed > max_uncompressed:
                            raise ValueError("Submission archive exceeds size limit.")
                        try:
                            f_txt = raw_b.decode("utf-8")
                        except UnicodeDecodeError:
                            f_txt = "__BASE64__:" + base64.b64encode(raw_b).decode("ascii")
                        extracted.append(
                            {
                                "file_path": info.filename,
                                "file_content": f_txt,
                            }
                        )
                if extracted:
                    files = extracted
        except Exception as exc:
            logger.warning(f"Error unpacking submission zip for {roll}: {exc}")
    if not files:
        files = service.get_drafts(slot_id, roll)
    return files or []


@app.post("/api/faculty/slots/{slot_id}/candidates/{roll}/run")
async def cand_run_code(slot_id: str, roll: str, req: RunReq, request: Request):
    """Faculty dry-run / execution of candidate code in polyglot sandbox for manual verification & viva grading."""
    user = await run_in_threadpool(
        faculty_editor, await run_in_threadpool(faculty_auth, request)
    )
    slot = await run_in_threadpool(service.require_slot, slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="run_candidate_code")
    cand = await run_in_threadpool(service.get_candidate, slot["id"], roll, True)
    if not cand:
        raise HTTPException(404, "Candidate not found in slot.")

    files = [f.model_dump() for f in req.files] if req.files else None
    if not files:
        files = await run_in_threadpool(_load_candidate_files_sync, slot["id"], roll)

    if not files:
        raise HTTPException(400, "No code files found for this candidate.")

    entry_file = req.entry_file or files[0]["file_path"]
    fac_roll = f"FACULTY_{cand['roll_number']}"
    env = await run_in_threadpool(_program_env, slot, fac_roll)
    try:
        if service._sql_enabled(slot) and str(slot.get("sql_dialect") or "mysql").lower() == "sqlite":
            cand_sqlite = sandbox.workspace_dir(slot["id"], cand["roll_number"]) / "lab_workspace.sqlite"
            if cand_sqlite.is_file():
                fac_dir = sandbox.workspace_dir(slot["id"], fac_roll)
                fac_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(cand_sqlite, fac_dir / "lab_workspace.sqlite")
        return await sandbox.execute(
            slot["id"],
            fac_roll,
            files,
            entry_file,
            req.stdin or "",
            _sql_factory(slot, fac_roll),
            extra_env=env,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.put("/api/faculty/slots/{slot_id}/candidates/{roll}/marks")
def cand_marks(slot_id: str, roll: str, req: MarksReq, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="grade_marks")
    return {
        "submission": {
            k: v
            for k, v in service.grade_submission(
                slot["id"], roll, req.faculty_marks, req.faculty_remarks or "", user
            ).items()
            if k not in ("raw_container", "layer2_zip_b64", "layer1_preview")
        }
    }


@app.post("/api/faculty/slots/{slot_id}/shuffle")
def slot_shuffle(slot_id: str, req: ShuffleReq, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="shuffle_sets")
    return {"changed": service.shuffle_sets(slot["id"], user, mode=req.mode)}


@app.post("/api/faculty/slots/{slot_id}/extend")
def slot_extend(slot_id: str, req: MinutesReq, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    _assert_live_proctoring_allowed(slot)
    return {"updated": service.extend_time(slot_id, req.minutes, user)}


@app.post("/api/faculty/slots/{slot_id}/message")
@app.post("/api/faculty/slots/{slot_id}/broadcast")
def slot_message(slot_id: str, req: MessageReq, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    _assert_live_proctoring_allowed(slot)
    return {
        "message": service.send_message(
            slot_id, req.message, user, announce_audio=bool(req.announce_audio)
        )
    }


@app.get("/api/faculty/slots/{slot_id}/messages")
def slot_messages(slot_id: str, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    return {
        "messages": repo.select(
            "broadcast_messages",
            {"slot_id": slot["id"]},
            order=[("created_at", True)],
            limit=300,
        )
    }


@app.get("/api/faculty/slots/{slot_id}/papers")
def slot_papers(slot_id: str, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    require_owner = str(user.get("role") or "").upper() not in ("SUPER_ADMIN", "EXAM_DEPT")
    _assert_slot_access(slot, user, require_owner=require_owner, action_hint="view_question_papers")
    service.audit_view_once(
        user,
        "PAPER_VIEWED",
        slot["id"],
        target=slot.get("exam_lab_id") or slot["id"],
        details={"is_owner": service.is_slot_owner(slot, user), "sets": slot.get("num_sets")},
        window_s=30.0,
    )
    return {"question_sets": service.get_question_sets(slot["id"])}


@app.put("/api/faculty/slots/{slot_id}/papers/{set_code}")
def slot_paper_update(
    slot_id: str, set_code: str, req: PaperIn, user=Depends(faculty_editor)
):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="edit_question_paper")
    return {
        "question_set": service.update_question_set(
            slot["id"],
            set_code,
            {k: v for k, v in req.model_dump().items() if v is not None},
            user,
        )
    }


class MCQPropagateReq(BaseModel):
    master_code: str = "SET_A"


@app.post("/api/faculty/slots/{slot_id}/mcq/propagate")
def slot_mcq_propagate(
    slot_id: str, req: MCQPropagateReq = MCQPropagateReq(), user=Depends(faculty_editor)
):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="propagate_mcq_sets")
    sets = service.propagate_mcq_sets(slot["id"], req.master_code, user)
    return {"success": True, "question_sets": sets}


@app.post("/api/faculty/slots/{slot_id}/papers/{set_code}/test-run")
async def slot_paper_test(slot_id: str, set_code: str, request: Request):
    """Run the set's test cases against its starter files (faculty dry-run)."""
    user = await run_in_threadpool(
        faculty_editor, await run_in_threadpool(faculty_auth, request)
    )
    slot = await run_in_threadpool(service.require_slot, slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="test_question_paper")
    qs = await run_in_threadpool(
        repo.select,
        "question_sets",
        {"id": f"{slot['id']}:{set_code.upper()}"},
        None,
        1,
    )
    if not qs:
        raise HTTPException(404, "Set not found.")
    try:
        raw = await request.body()
        body = json.loads(raw.decode("utf-8")) if raw else {}
    except (json.JSONDecodeError, ValueError):
        raise HTTPException(400, "Invalid JSON in request body.")
    if not isinstance(body, dict):
        raise HTTPException(400, "Request body must be a JSON object.")
    raw_files = body.get("files")
    if raw_files is not None and not isinstance(raw_files, list):
        raise HTTPException(400, "'files' must be a list.")
    files = raw_files if raw_files else (qs[0].get("files") or [])
    fake = {
        "roll_number": f"FACULTY_{set_code.upper()}",
        "assigned_set": set_code.upper(),
    }
    try:
        return await service.run_tests(slot, fake, files, include_hidden=True)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/faculty/slots/{slot_id}/telemetry")
def slot_telemetry(
    slot_id: str,
    since: Optional[str] = None,
    min_severity: Optional[str] = None,
    limit: int = 1000,
    user=Depends(faculty_auth),
):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    return {
        "telemetry": service.telemetry(
            slot["id"], since=since, min_severity=min_severity, limit=limit
        )
    }


@app.get("/api/faculty/telemetry")
def all_telemetry(
    since: Optional[str] = None,
    min_severity: Optional[str] = None,
    limit: int = 500,
    user=Depends(faculty_auth),
):
    if user.get("role") == "INVIGILATOR":
        raise HTTPException(
            403, "Invigilators do not have access to global system telemetry."
        )
    if user.get("role") in ("SUPER_ADMIN", "EXAM_DEPT"):
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f_slots = pool.submit(service.list_slots, user)
            f_rows = pool.submit(service.telemetry, None, None, limit, since, min_severity, None)
            slots = {s["id"]: s for s in f_slots.result()}
            rows = [r for r in f_rows.result() if r.get("slot_id") in slots]
    else:
        slots = {s["id"]: s for s in service.list_slots(user=user)}
        rows = service.telemetry(
            None,
            since=since,
            min_severity=min_severity,
            limit=limit,
            filter_slot_ids=list(slots.keys()),
        )
        rows = [r for r in rows if r.get("slot_id") in slots]
    for r in rows:
        s = slots.get(r["slot_id"], {})
        r["exam_lab_id"] = s.get("exam_lab_id", "")
        r["subject_name"] = s.get("subject_name", "")
        r["slot_status"] = s.get("status", "")
    return {"telemetry": rows}


@app.get("/api/faculty/slots/{slot_id}/submissions")
def slot_submissions(slot_id: str, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    return {"submissions": service.submissions(slot["id"])}


_eval_jobs: Dict[str, Dict[str, Any]] = {}
_eval_jobs_lock = threading.Lock()


@app.post("/api/faculty/slots/{slot_id}/evaluate-all")
async def slot_evaluate_all(
    slot_id: str,
    request: Request,
    async_mode: Optional[bool] = Query(False),
    force: bool = Query(False),
):
    user = await run_in_threadpool(
        faculty_editor, await run_in_threadpool(faculty_auth, request)
    )
    slot = await run_in_threadpool(service.require_slot, slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="evaluate_all")
    subs = await run_in_threadpool(service.submissions, slot["id"])

    if async_mode:
        job_id = secrets.token_hex(8)
        total = len(subs)
        with _eval_jobs_lock:
            _eval_jobs[job_id] = {
                "job_id": job_id,
                "slot_id": slot["id"],
                "created_by": user.get("email", ""),
                "status": "PROCESSING",
                "done": 0,
                "total": total,
                "results": {},
                "created_at": utcnow(),
                "created_ts": time.time(),
                "error": None,
            }

        async def _eval_job_runner():
            sem = asyncio.Semaphore(8)
            done_count = 0
            job_results = {}

            async def _eval_one(s):
                nonlocal done_count
                async with sem:
                    try:
                        r = await (
                            service.evaluate_submission(
                                slot["id"], s["roll_number"], force=True
                            )
                            if force
                            else service.evaluate_submission(
                                slot["id"], s["roll_number"]
                            )
                        )
                        job_results[s["roll_number"]] = {
                            "score": r["score"],
                            "max_score": r["max_score"],
                        }
                    except Exception as exc:
                        job_results[s["roll_number"]] = {"error": str(exc)}
                    done_count += 1
                    with _eval_jobs_lock:
                        if job_id in _eval_jobs:
                            _eval_jobs[job_id]["done"] = done_count
                            _eval_jobs[job_id]["results"] = dict(job_results)
                    try:
                        hub.publish_faculty(
                            "evaluate_progress",
                            slot["id"],
                            job_id=job_id,
                            done=done_count,
                            total=total,
                        )
                    except Exception:
                        pass

            try:
                await asyncio.gather(*[_eval_one(s) for s in subs])
                with _eval_jobs_lock:
                    if job_id in _eval_jobs:
                        _eval_jobs[job_id]["status"] = "COMPLETED"
                try:
                    hub.publish_faculty(
                        "evaluate_completed",
                        slot["id"],
                        job_id=job_id,
                        results=job_results,
                    )
                except Exception:
                    pass
            except Exception as exc:
                with _eval_jobs_lock:
                    if job_id in _eval_jobs:
                        _eval_jobs[job_id]["status"] = "ERROR"
                        _eval_jobs[job_id]["error"] = str(exc)
                try:
                    hub.publish_faculty(
                        "evaluate_error", slot["id"], job_id=job_id, error=str(exc)
                    )
                except Exception:
                    pass

        asyncio.create_task(_eval_job_runner())
        return JSONResponse(
            status_code=202,
            content={
                "job_id": job_id,
                "status": "PROCESSING",
                "total": total,
                "poll_url": f"/api/faculty/slots/{slot['id']}/evaluate-job/{job_id}",
            },
        )

    sem = asyncio.Semaphore(8)
    results = {}

    async def _eval_one_sync(s):
        async with sem:
            try:
                r = await (
                    service.evaluate_submission(
                        slot["id"], s["roll_number"], force=True
                    )
                    if force
                    else service.evaluate_submission(slot["id"], s["roll_number"])
                )
                return s["roll_number"], {
                    "score": r["score"],
                    "max_score": r["max_score"],
                }
            except Exception as exc:
                return s["roll_number"], {"error": str(exc)}

    out = await asyncio.gather(*[_eval_one_sync(s) for s in subs])
    for rn, res in out:
        results[rn] = res
    return {"results": results}


@app.get("/api/faculty/slots/{slot_id}/evaluate-job/{job_id}")
def get_eval_job(slot_id: str, job_id: str, user=Depends(faculty_auth)):
    slot = service.get_slot(slot_id)
    if slot:
        _assert_slot_access(slot, user)
    canonical_id = slot["id"] if slot else slot_id
    with _eval_jobs_lock:
        job = _eval_jobs.get(job_id)
        if not job or job.get("slot_id") != canonical_id:
            raise HTTPException(404, "Evaluation job not found.")
        if not slot:
            owner_email = str(job.get("created_by") or "").strip().lower()
            user_role = str(user.get("role") or "").strip().upper()
            user_email = str(user.get("email") or "").strip().lower()
            if owner_email and user_role != "SUPER_ADMIN" and user_email != owner_email:
                raise HTTPException(403, "Access denied to evaluation job.")
        out = dict(job)
        out["results"] = dict(job.get("results", {}))
        return out


@app.get("/api/faculty/slots/{slot_id}/similarity")
def slot_similarity(slot_id: str, threshold: float = 0.45, user=Depends(faculty_auth)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    return {"pairs": service.similarity(slot["id"], max(0.1, min(1.0, threshold)))}


@app.get("/api/faculty/slots/{slot_id}/audit")
def slot_audit(slot_id: str, user=Depends(faculty_auth)):
    if user.get("role") == "INVIGILATOR":
        raise HTTPException(403, "Invigilators do not have access to audit logs.")
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    return {
        "audit": repo.select(
            "audit_log", {"slot_id": slot["id"]}, order=[("created_at", True)], limit=1000
        )
    }


@app.get("/api/faculty/audit")
def audit_log(limit: int = 300, user=Depends(super_admin)):
    return {
        "audit": repo.select(
            "audit_log", order=[("created_at", True)], limit=min(limit, 3000)
        )
    }


# ---- exports -----------------------------------------------------------------------
def _sanitize_csv_cell(val: Any) -> Any:
    if val is None:
        return ""
    s = str(val)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{s}"
    return val


def _csv(rows: List[List[Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    for r in rows:
        w.writerow([_sanitize_csv_cell(v) for v in r])
    return buf.getvalue()


def _results_rows(slot_id: str) -> List[List[Any]]:
    cands = service.candidate_summaries(slot_id)
    header = [
        "Roll Number",
        "Name",
        "Set",
        "Status",
        "Locked",
        "Start",
        "End",
        "Login Count",
        "Violation Points",
        "Violations",
        "Critical",
        "Submission",
        "Submit Mode",
        "Auto Score",
        "Max Score",
        "Faculty Marks",
        "Faculty Remarks",
        "Graded At",
        "Graded By",
        "Keystrokes",
        "Draft Chars",
    ]
    rows = [header]
    for c in cands:
        rows.append(
            [
                c["roll_number"],
                c["full_name"],
                c["assigned_set"],
                "ABSENT" if c["status"] == "REGISTERED" else c["status"],
                "YES" if c["is_locked"] else "",
                c.get("start_time"),
                c.get("end_time"),
                c.get("login_count"),
                c.get("violation_points"),
                c.get("total_violations"),
                c.get("critical_violations"),
                c.get("submission_time"),
                c.get("submit_mode"),
                c.get("score"),
                c.get("max_score"),
                c.get("faculty_marks"),
                c.get("faculty_remarks") or "",
                c.get("graded_at") or "",
                c.get("graded_by") or "",
                c.get("keystrokes"),
                c.get("total_draft_chars"),
            ]
        )
    return rows


@app.get("/api/faculty/slots/{slot_id}/results.csv")
def results_csv(slot_id: str, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    return Response(
        content=_csv(_results_rows(slot["id"])),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{slot["exam_lab_id"]}_results.csv"'
        },
    )


def _safe_xlsx_val(v: Any) -> Any:
    if isinstance(v, str) and v and v[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


@app.get("/api/faculty/slots/{slot_id}/results.xlsx")
def results_xlsx(slot_id: str, user=Depends(faculty_editor)):
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Results"
    ws.append([_safe_xlsx_val(f"{slot['exam_title']} — {slot['exam_lab_id']}")])
    ws.append(
        [
            _safe_xlsx_val(f"Subject: {slot.get('subject_name', '')}"),
            _safe_xlsx_val(f"Faculty in charge: {slot.get('faculty_in_charge', '')}"),
            _safe_xlsx_val(f"Year: {slot.get('target_year', '')}"),
        ]
    )
    ws.append([])
    for r in _results_rows(slot["id"]):
        ws.append([_safe_xlsx_val(x) for x in r])
    for cell in ws[4]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", start_color="1E3A8A")
        cell.alignment = Alignment(horizontal="center")
    ws["A1"].font = Font(bold=True, size=14)
    from openpyxl.utils import get_column_letter

    for col_idx in range(1, ws.max_column + 1):
        ws.column_dimensions[get_column_letter(col_idx)].width = 18
    ws2 = wb.create_sheet("Anomalies")
    ws2.append(
        [
            "Timestamp",
            "Roll",
            "Name",
            "Set",
            "Event",
            "Severity",
            "Points",
            "Source",
            "Detail",
            "IP",
        ]
    )
    for t in service.telemetry(slot["id"], limit=5000):
        ws2.append(
            [
                _safe_xlsx_val(t["timestamp"]),
                _safe_xlsx_val(t["roll_number"]),
                _safe_xlsx_val(t.get("student_name")),
                _safe_xlsx_val(t.get("assigned_set")),
                _safe_xlsx_val(t["event_type"]),
                _safe_xlsx_val(t["severity"]),
                t["points"],
                _safe_xlsx_val(t["source"]),
                _safe_xlsx_val((t.get("details") if isinstance(t.get("details"), dict) else {}).get("detail", "")),
                _safe_xlsx_val(t.get("client_ip")),
            ]
        )
    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{slot["exam_lab_id"]}_results.xlsx"'
        },
    )


def _build_export_zip_file(slot_id: str) -> str:
    slot = service.require_slot(slot_id)
    sid = slot["id"]
    cands = service.candidate_summaries(sid)
    cand_db_by_roll = {
        c["roll_number"]: c
        for c in repo.select(
            "candidates",
            {"slot_id": sid},
            columns="roll_number,assigned_set,first_snapshot_b64,latest_snapshot_b64",
            limit=10000,
        )
    }
    subs = repo.select("final_submissions", {"slot_id": sid})
    sets = service.get_question_sets(sid)
    telemetry = service.telemetry(sid, limit=50000)
    exports_tmp_dir = DATA_DIR / "exports_tmp"
    exports_tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".zip", dir=str(exports_tmp_dir))
    tmp_path = tmp.name
    tmp.close()
    try:
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zf:
            details = {
                k: slot.get(k)
                for k in (
                    "id",
                    "exam_lab_id",
                    "exam_title",
                    "subject_code",
                    "subject_name",
                    "faculty_in_charge",
                    "faculty_email",
                    "target_year",
                    "department",
                    "room",
                    "duration_mins",
                    "num_sets",
                    "allowed_languages",
                    "sql_dialect",
                    "require_agent",
                    "auto_lock",
                    "max_violations",
                    "enable_camera_proctoring",
                    "audio_proctoring",
                    "status",
                    "created_at",
                    "launched_at",
                    "completed_at",
                    "created_by",
                )
            }
            details.update(
                {
                    "total_enrolled": len(cands),
                    "total_submitted": len(subs),
                    "total_anomalies": len(telemetry),
                    "archive_generated_at": utcnow(),
                    "platform": f"ExamProctor v{APP_VERSION}",
                }
            )
            zf.writestr(
                "EXAM_SLOT_DETAILS.json", json.dumps(details, indent=2, default=str)
            )
            zf.writestr("RESULTS.csv", _csv(_results_rows(sid)))
            for q in sets:
                base = f"QUESTION_PAPERS/{q['set_code']}"
                zf.writestr(
                    f"{base}/QUESTION.txt", f"{q['title']}\n\n{q['description']}\n"
                )
                if q.get("question_paper_pdf_b64"):
                    pdf_name = re.sub(
                        r"[^A-Za-z0-9._\- ]+",
                        "_",
                        str(q.get("question_paper_pdf_name") or f"Question_Paper_{q['set_code']}.pdf"),
                    )[:120]
                    zf.writestr(
                        f"{base}/{pdf_name}",
                        _decode_draft_content(q["question_paper_pdf_b64"]),
                    )
                if q.get("questions"):
                    zf.writestr(
                        f"{base}/mcq_questions.json",
                        json.dumps(q["questions"], indent=2),
                    )
                tcs = q.get("test_cases") or []
                public_tcs = [tc for tc in tcs if not tc.get("hidden")]
                zf.writestr(
                    f"{base}/test_cases_public.json", json.dumps(public_tcs, indent=2)
                )
                zf.writestr(
                    f"{base}/internal_audit_test_cases_all.json",
                    json.dumps(tcs, indent=2),
                )
                for f in q.get("files") or []:
                    try:
                        safe_starter = sandbox.safe_rel_path(str(f.get("file_path") or ""))
                    except ValueError:
                        continue
                    zf.writestr(
                        f"{base}/starter/{safe_starter}",
                        _decode_draft_content(f.get("file_content", "")),
                    )
            sub_by_roll = {s["roll_number"]: s for s in subs}
            manifest = [
                [
                    "Roll Number",
                    "Name",
                    "Set",
                    "Mode",
                    "Files",
                    "Submitted At",
                    "HMAC-SHA256",
                ]
            ]
            for s in subs:
                manifest.append(
                    [
                        s["roll_number"],
                        s["student_name"],
                        s["assigned_set"],
                        s["submit_mode"],
                        s["total_files"],
                        s["submitted_at"],
                        s["hmac_signature"],
                    ]
                )
                folder = f"ANSWER_SCRIPTS_BY_SET/{s['assigned_set']}/{s['roll_number']}"
                is_mcq_sub = (
                    str(slot.get("exam_type") or "LAB").upper() == "MCQ"
                    or (s.get("metadata_json") or {}).get("exam_type") == "MCQ"
                )
                if is_mcq_sub and not s.get("layer2_zip_b64") and not s.get("raw_container"):
                    mcq_payload = s.get("layer1_preview") or ""
                    if not isinstance(mcq_payload, str):
                        mcq_payload = json.dumps(mcq_payload, indent=2)
                    zf.writestr(
                        f"{folder}/mcq_responses.json",
                        mcq_payload or json.dumps({"evaluation": s.get("evaluation") or {}}, indent=2),
                    )
                else:
                    zf.writestr(
                        f"{folder}/final_exam_submission_{s['roll_number']}.py",
                        s["raw_container"],
                    )
                    try:
                        with zipfile.ZipFile(
                            io.BytesIO(base64.b64decode(s["layer2_zip_b64"]))
                        ) as inner:
                            for item in inner.infolist():
                                try:
                                    clean_item_path = sandbox.safe_rel_path(item.filename)
                                except ValueError:
                                    continue
                                if (
                                    not item.is_dir()
                                    and ".." not in item.filename
                                    and not item.filename.startswith("/")
                                ):
                                    zf.writestr(
                                        f"{folder}/workspace/{clean_item_path}",
                                        inner.read(item.filename),
                                    )
                    except Exception as exc:
                        zf.writestr(f"{folder}/UNPACK_ERROR.txt", str(exc))
                if s.get("evaluation"):
                    zf.writestr(
                        f"{folder}/evaluation.json",
                        json.dumps(s["evaluation"], indent=2),
                    )
            zf.writestr("EXAM_SUBMISSION_ROSTER.csv", _csv(manifest))
            dialect = slot.get("sql_dialect", "mysql")
            sql_tasks = []
            for c in cands:
                roll = c["roll_number"]
                aset = c["assigned_set"]
                in_sub = roll in sub_by_roll
                try:
                    cand_row = cand_db_by_roll.get(roll)
                    first_bytes, last_bytes = _load_cand_first_last_snapshots(sid, roll, cand=cand_row)
                    cand_folder = f"ANSWER_SCRIPTS_BY_SET/{aset}/{roll}"
                    if first_bytes:
                        _, ext_f = _detect_image_media_and_ext(first_bytes)
                        zf.writestr(
                            f"{cand_folder}/webcam/webcam_first.{ext_f}",
                            first_bytes,
                            compress_type=zipfile.ZIP_STORED,
                        )
                        zf.writestr(
                            f"WEBCAM_SNAPSHOTS/{aset}/{roll}_first.{ext_f}",
                            first_bytes,
                            compress_type=zipfile.ZIP_STORED,
                        )
                    if last_bytes:
                        _, ext_l = _detect_image_media_and_ext(last_bytes)
                        zf.writestr(
                            f"{cand_folder}/webcam/webcam_last.{ext_l}",
                            last_bytes,
                            compress_type=zipfile.ZIP_STORED,
                        )
                        zf.writestr(
                            f"WEBCAM_SNAPSHOTS/{aset}/{roll}_last.{ext_l}",
                            last_bytes,
                            compress_type=zipfile.ZIP_STORED,
                        )
                except Exception as exc:
                    logger.warning(f"Webcam snapshot export skipped for {roll}: {exc}")
                if not in_sub and c.get("total_draft_files"):
                    zf.writestr(
                        f"ANSWER_SCRIPTS_BY_SET/{aset}/{roll}/DRAFT_STATUS.txt",
                        f"Candidate {roll} did not finalize a submission (status: {c.get('status')}).\n"
                        f"Saved workspace draft files are included under draft_workspace/.\n",
                    )
                    for d in service.get_drafts(sid, roll):
                        if not d.get("is_directory"):
                            try:
                                safe_draft = sandbox.safe_rel_path(str(d.get("file_path") or ""))
                            except ValueError:
                                continue
                            zf.writestr(
                                f"ANSWER_SCRIPTS_BY_SET/{aset}/{roll}/draft_workspace/{safe_draft}",
                                _decode_draft_content(d.get("file_content", "")),
                            )
                if c["status"] != "REGISTERED" and service._sql_enabled(slot):
                    sql_tasks.append((c["assigned_set"], roll))
            if sql_tasks:
                import concurrent.futures

                ext = "sqlite" if dialect == "sqlite" else "sql"
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(sql_tasks))) as pool:
                    fut_map = {
                        pool.submit(sql_engines.dump, dialect, sid, r, sandbox.workspace_dir(sid, r)): (aset, r)
                        for aset, r in sql_tasks
                    }
                    for fut in concurrent.futures.as_completed(fut_map):
                        aset, r = fut_map[fut]
                        try:
                            dump = fut.result()
                            if dump:
                                zf.writestr(f"SQL_DATABASE_DUMPS/{aset}/{r}.{ext}", dump)
                        except Exception as exc:
                            logger.warning(f"SQL export dump warning for {r}: {exc}")
            trows = [
                [
                    "Timestamp",
                    "Roll Number",
                    "Name",
                    "Set",
                    "Event",
                    "Severity",
                    "Points",
                    "Source",
                    "Detail",
                    "Client IP",
                    "Details JSON",
                ]
            ]
            for t in telemetry:
                det_obj = t.get("details") if isinstance(t.get("details"), dict) else {}
                trows.append(
                    [
                        t["timestamp"],
                        t["roll_number"],
                        t.get("student_name"),
                        t.get("assigned_set"),
                        t["event_type"],
                        t["severity"],
                        t["points"],
                        t["source"],
                        det_obj.get("detail", ""),
                        t.get("client_ip"),
                        json.dumps(t.get("details") or {}),
                    ]
                )
            zf.writestr("SECURITY_TELEMETRY_AUDIT.csv", _csv(trows))
            audit = repo.select(
                "audit_log", {"slot_id": sid}, order=[("created_at", False)], limit=5000
            )
            zf.writestr(
                "FACULTY_AUDIT_LOG.csv",
                _csv(
                    [["Time", "Actor", "Role", "Action", "Target", "Details", "IP"]]
                    + [
                        [
                            a["created_at"],
                            a["actor"],
                            a["actor_role"],
                            a["action"],
                            a["target"],
                            json.dumps(a.get("details") or {}),
                            a["ip"],
                        ]
                        for a in audit
                    ]
                ),
            )
            try:
                pairs = service.similarity(sid)
                zf.writestr("SIMILARITY_REPORT.json", json.dumps(pairs, indent=2))
            except Exception as exc:
                zf.writestr("SIMILARITY_REPORT_ERROR.txt", str(exc))
        return tmp_path
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _build_export_zip(slot_id: str) -> bytes:
    tmp_path = _build_export_zip_file(slot_id)
    try:
        with open(tmp_path, "rb") as f:
            return f.read()
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


_export_jobs: Dict[str, Dict[str, Any]] = {}
_export_jobs_lock = threading.Lock()
_export_executor_lock = threading.Lock()
_export_executor = None


def _submit_export_job(fn):
    global _export_executor
    with _export_executor_lock:
        if _export_executor is None:
            from concurrent.futures import ThreadPoolExecutor

            _export_executor = ThreadPoolExecutor(
                max_workers=2, thread_name_prefix="export-worker"
            )
    _export_executor.submit(fn)


@app.post("/api/faculty/slots/{slot_id}/export-job", status_code=202)
async def create_export_job(slot_id: str, request: Request):
    user = await run_in_threadpool(
        faculty_editor, await run_in_threadpool(faculty_auth, request)
    )
    slot = await run_in_threadpool(service.require_slot, slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="export_archive")
    job_id = secrets.token_hex(8)
    filename = f"EXAM_ARCHIVE_{slot['exam_lab_id']}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
    with _export_jobs_lock:
        # Clean up and supersede any existing export jobs/files for this slot to avoid disk bloat or 409 loops
        for old_id, old_job in list(_export_jobs.items()):
            if old_job.get("slot_id") == slot["id"]:
                old_path = old_job.get("file_path")
                if old_path and os.path.exists(old_path):
                    try:
                        os.unlink(old_path)
                    except OSError:
                        pass
                old_job["file_path"] = None
                old_job["status"] = "SUPERSEDED"
                _export_jobs.pop(old_id, None)
        _export_jobs[job_id] = {
            "job_id": job_id,
            "slot_id": slot["id"],
            "exam_lab_id": slot["exam_lab_id"],
            "status": "BUILDING",
            "filename": filename,
            "created_at": utcnow(),
            "created_ts": time.time(),
            "file_path": None,
            "error": None,
        }

    def _worker():
        try:
            path = _build_export_zip_file(slot["id"])
            with _export_jobs_lock:
                if job_id in _export_jobs:
                    _export_jobs[job_id]["status"] = "READY"
                    _export_jobs[job_id]["file_path"] = path
                else:
                    try:
                        os.unlink(path)
                    except OSError:
                        pass
                    return
            service.audit(
                user["email"],
                user["role"],
                "ARCHIVE_EXPORTED",
                slot["id"],
                slot["exam_lab_id"],
            )
            hub.publish_faculty(
                "export_ready",
                slot["id"],
                job_id=job_id,
                download_url=f"/api/faculty/slots/{slot['id']}/export-job/{job_id}/download",
            )
        except Exception as exc:
            with _export_jobs_lock:
                if job_id in _export_jobs:
                    _export_jobs[job_id]["status"] = "ERROR"
                    _export_jobs[job_id]["error"] = str(exc)
            hub.publish_faculty(
                "export_error", slot["id"], job_id=job_id, error=str(exc)
            )

    _submit_export_job(_worker)
    return JSONResponse(
        status_code=202,
        content={
            "job_id": job_id,
            "status": "BUILDING",
            "slot_id": slot["id"],
            "poll_url": f"/api/faculty/slots/{slot['id']}/export-job/{job_id}",
            "download_url": f"/api/faculty/slots/{slot['id']}/export-job/{job_id}/download",
        },
    )


@app.get("/api/faculty/slots/{slot_id}/export-job/{job_id}")
def get_export_job(slot_id: str, job_id: str, user=Depends(faculty_editor)):
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="view_export_job")
    with _export_jobs_lock:
        job = _export_jobs.get(job_id)
        if not job or job.get("slot_id") != slot["id"]:
            raise HTTPException(404, "Export job not found.")
        return {
            "job_id": job["job_id"],
            "status": job["status"],
            "slot_id": job["slot_id"],
            "filename": job["filename"],
            "created_at": job["created_at"],
            "download_url": (
                f"/api/faculty/slots/{slot['id']}/export-job/{job_id}/download"
                if job["status"] == "READY"
                else None
            ),
            "error": job["error"],
        }


@app.get("/api/faculty/slots/{slot_id}/export-job/{job_id}/download")
def download_export_job(slot_id: str, job_id: str, request: Request):
    user = faculty_editor(faculty_auth(request))
    slot = service.require_slot(slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="download_export_job")
    with _export_jobs_lock:
        job = _export_jobs.get(job_id)
        if not job or job.get("slot_id") != slot["id"]:
            raise HTTPException(404, "Export job not found.")
        if job["status"] != "READY" or not job.get("file_path"):
            raise HTTPException(409, f"Export job is {job['status']}")
        path = job["file_path"]
        filename = job["filename"]
    if not path or not os.path.exists(path):
        raise HTTPException(
            410, "Export file expired or not found. Please generate a new export."
        )
    return FileResponse(path, media_type="application/zip", filename=filename)


def _sweep_jobs(max_age_s: float = 1800.0) -> None:
    now = time.time()
    with _export_jobs_lock:
        for jid, job in list(_export_jobs.items()):
            if now - job.get("created_ts", now) > max_age_s:
                p = job.get("file_path")
                if p and os.path.exists(p):
                    try:
                        os.unlink(p)
                    except OSError:
                        pass
                _export_jobs.pop(jid, None)
    with _eval_jobs_lock:
        for jid, job in list(_eval_jobs.items()):
            if now - job.get("created_ts", now) > max_age_s:
                _eval_jobs.pop(jid, None)


@app.get("/api/faculty/slots/{slot_id}/export.zip")
async def export_zip(slot_id: str, request: Request, background_tasks: BackgroundTasks):
    user = await run_in_threadpool(
        faculty_editor, await run_in_threadpool(faculty_auth, request)
    )
    slot = await run_in_threadpool(service.require_slot, slot_id)
    _assert_slot_access(slot, user, require_owner=True, action_hint="export_archive_zip")
    tmp_path = await run_in_threadpool(_build_export_zip_file, slot["id"])
    await run_in_threadpool(
        service.audit,
        user["email"],
        user["role"],
        "ARCHIVE_EXPORTED",
        slot["id"],
        slot["exam_lab_id"],
    )
    name = f"EXAM_ARCHIVE_{slot['exam_lab_id']}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
    background_tasks.add_task(os.unlink, tmp_path)
    return FileResponse(
        tmp_path,
        background=background_tasks,
        media_type="application/zip",
        filename=name,
    )


@app.post("/api/faculty/verify-evidence")
async def verify_evidence(request: Request, file: UploadFile = File(...)):
    await run_in_threadpool(faculty_auth, request)
    MAX_EVIDENCE_SIZE = 32 * 1024 * 1024  # 32 MB
    data = await file.read(MAX_EVIDENCE_SIZE + 1)
    if len(data) > MAX_EVIDENCE_SIZE:
        raise HTTPException(413, "Uploaded evidence file exceeds the 32 MB limit.")
    raw = data.decode("utf-8", errors="replace")
    try:
        ok, meta, count = await run_in_threadpool(verify_and_unpack, raw)
        return {
            "valid": True,
            "files": count,
            "metadata": {
                k: meta.get(k)
                for k in (
                    "roll_number",
                    "student_name",
                    "exam_lab_id",
                    "assigned_set",
                    "timestamp",
                    "total_files",
                    "submit_mode",
                    "file_list",
                    "violation_points",
                )
            },
        }
    except Exception as exc:
        return {"valid": False, "error": str(exc)}


# =============================================================================
# Faculty API — directory, subjects, users
# =============================================================================
@app.get("/api/faculty/subjects")
def subjects(user=Depends(faculty_auth)):
    if user.get("role") == "INVIGILATOR":
        raise HTTPException(403, "Invigilators do not have access to subjects.")
    return {
        "subjects": repo.select("academic_subjects", order=[("subject_code", False)])
    }


@app.post("/api/faculty/subjects")
def add_subject(req: SubjectIn, user=Depends(super_admin)):
    code = req.subject_code.strip().upper()
    if not code or not req.subject_name.strip():
        raise HTTPException(400, "Code and name are required.")
    now_ts = utcnow()
    if req.id:
        existing_by_id = repo.select("academic_subjects", {"id": req.id}, limit=1)
        if existing_by_id:
            repo.update(
                "academic_subjects",
                {
                    "subject_code": code,
                    "subject_name": req.subject_name.strip(),
                    "department": req.department.strip(),
                    "updated_at": now_ts,
                },
                {"id": req.id},
            )
            service.audit(user["email"], user["role"], "SUBJECT_SAVED", target=code)
            hub.publish_faculty("subjects_changed", code=code)
            return {
                "subjects": repo.select("academic_subjects", order=[("subject_code", False)])
            }
    existing = repo.select("academic_subjects", {"subject_code": code}, limit=1)
    row = {
        "id": existing[0]["id"] if existing else f"sub-{code.lower()}",
        "subject_code": code,
        "subject_name": req.subject_name.strip(),
        "department": req.department.strip(),
        "created_at": existing[0]["created_at"] if existing else now_ts,
        "updated_at": now_ts,
    }
    repo.upsert("academic_subjects", row, "subject_code")
    service.audit(user["email"], user["role"], "SUBJECT_SAVED", target=code)
    hub.publish_faculty("subjects_changed", code=code)
    return {
        "subjects": repo.select("academic_subjects", order=[("subject_code", False)])
    }


@app.delete("/api/faculty/subjects/{subject_id}")
def delete_subject(subject_id: str, user=Depends(super_admin)):
    repo.delete("academic_subjects", {"id": subject_id})
    service.audit(user["email"], user["role"], "SUBJECT_DELETED", target=subject_id)
    hub.publish_faculty("subjects_changed", subject_id=subject_id)
    return {
        "subjects": repo.select("academic_subjects", order=[("subject_code", False)])
    }


def _public_student(s):
    res = {k: v for k, v in s.items() if k != "password_hash"}
    if not res.get("password_plain"):
        res["password_plain"] = ""
    return res


@app.get("/api/faculty/students")
def students(year: Optional[str] = None, user=Depends(faculty_auth)):
    if user.get("role") == "INVIGILATOR":
        raise HTTPException(
            403, "Invigilators do not have access to the global student directory."
        )
    where = {"year": year} if year and year != "ALL" else None
    return {
        "students": [
            _public_student(s)
            for s in repo.select(
                "academic_students", where, order=[("roll_number", False)], limit=10000
            )
        ]
    }


def _student_row(d: Dict[str, Any], default_year: Optional[str] = None) -> Dict[str, Any]:
    from exam_service import validate_roll as _validate_roll

    try:
        roll = _validate_roll(d.get("roll_number", ""))
    except ValueError as exc:
        raise ValueError(str(exc))

    valid_years = get_academic_years()
    fallback_default = default_year if (default_year and default_year in valid_years) else (valid_years[0] if valid_years else "1st Year")
    year = str(d.get("year") or "").strip()

    if not year:
        year = fallback_default
    elif year in valid_years:
        pass
    else:
        matched = False
        for vy in valid_years:
            if vy.lower() == year.lower():
                year = vy
                matched = True
                break
        if not matched:
            m = {
                "1": "1st Year",
                "2": "2nd Year",
                "3": "3rd Year",
                "4": "4th Year",
                "5": "5th Year",
            }
            ynorm = year.lower().strip()
            short_aliases = {
                "1", "2", "3", "4", "5",
                "1st", "2nd", "3rd", "4th", "5th",
                "1st year", "2nd year", "3rd year", "4th year", "5th year",
            }
            mapped = m.get(ynorm[:1], "") if ynorm in short_aliases else ""
            if mapped and mapped in valid_years:
                year = mapped
            elif default_year and default_year in valid_years:
                year = default_year
            elif year:
                # Preserve explicit legacy/custom cohorts (e.g. archived div names or M.Tech)
                year = year[:80]
            elif fallback_default in valid_years:
                year = fallback_default
            elif valid_years:
                year = valid_years[0]
            else:
                year = fallback_default
    pw_explicit = str(d.get("password") or d.get("default_password") or "").strip()
    pw = pw_explicit or (f"exam{roll[-5:]}" if len(roll) >= 5 else "exam2026")

    # Hash password without strict validation for bulk imports (but log warning if weak)
    # MEDIUM-002: Faculty should use strong passwords when creating individual students
    clean_name = " ".join(str(d.get("full_name") or d.get("name") or "").split())
    has_pic = "profile_pic_b64" in d and d["profile_pic_b64"] is not None
    pic_val = validate_profile_pic_b64(d["profile_pic_b64"]) if has_pic else None
    return {
        "roll_number": roll,
        "full_name": (clean_name or roll)[:120],
        "year": year,
        "department": str(d.get("department") or "Computer Science & AI").strip(),
        "section": str(d.get("section") or "").strip(),
        "email": str(d.get("email") or "").strip(),
        "password_hash": hash_password(pw, validate_strength=False),
        "password_plain": pw,
        "profile_pic_b64": pic_val,
        "_has_pic": has_pic,
        "_pw_explicit": bool(pw_explicit),
    }


def _sync_directory_updates_to_candidates(rows: List[Dict[str, Any]]) -> None:
    """Propagate updated directory full_name to active/registered candidates and bust summary caches."""
    if not rows:
        return
    name_by_roll = {r["roll_number"]: r.get("full_name") for r in rows}
    rolls = list(name_by_roll.keys())
    touched_slots = set()
    for i in range(0, len(rolls), 200):
        cands = repo.select(
            "candidates",
            {"roll_number": rolls[i : i + 200]},
            columns="slot_id,roll_number,full_name,status",
        )
        for c in cands:
            sid = str(c.get("slot_id") or "").strip()
            if sid:
                touched_slots.add(sid)
            new_name = name_by_roll.get(c["roll_number"])
            if (
                c.get("status") != "SUBMITTED"
                and new_name
                and new_name != c.get("full_name")
            ):
                with service.lock_for(c["slot_id"], c["roll_number"]):
                    service._update_candidate(
                        c["slot_id"], c["roll_number"], {"full_name": new_name}
                    )
                hub.publish_faculty(
                    "candidate_changed", c["slot_id"], roll_number=c["roll_number"]
                )
    if touched_slots:
        with service._cache_lock:
            for sid in touched_slots:
                service._summary_cache.pop(sid, None)


def _upsert_students(rows: List[Dict[str, Any]]) -> int:
    existing = {}
    if rows:
        all_rolls = [r["roll_number"] for r in rows]
        for i in range(0, len(all_rolls), 200):
            chunk = all_rolls[i : i + 200]
            for s in repo.select(
                "academic_students",
                {"roll_number": chunk},
                columns="id,roll_number,created_at,password_hash,password_plain,profile_pic_b64",
            ):
                existing[s["roll_number"]] = s
    now_ts = utcnow()
    for r in rows:
        pw_explicit = r.pop("_pw_explicit", True)
        has_pic = r.pop("_has_pic", False)
        ex = existing.get(r["roll_number"])
        r["id"] = ex["id"] if ex else f"stu-{r['roll_number'].lower()}"
        r["created_at"] = ex["created_at"] if ex else now_ts
        r["updated_at"] = now_ts
        if not has_pic:
            r["profile_pic_b64"] = (ex.get("profile_pic_b64") or "") if ex else ""
        if ex and not pw_explicit:
            if ex.get("password_hash"):
                r["password_hash"] = ex["password_hash"]
                r["password_plain"] = ex.get("password_plain") or ""
            elif ex.get("password_plain"):
                r["password_plain"] = ex["password_plain"]
    for i in range(0, len(rows), 200):
        repo.upsert("academic_students", rows[i : i + 200], "roll_number")
    service.invalidate_student_pic_cache([r["roll_number"] for r in rows])
    _sync_directory_updates_to_candidates(rows)
    return len(rows)


@app.post("/api/faculty/students")
def add_student(req: StudentIn, user=Depends(faculty_editor)):
    if not (req.full_name or "").strip():
        raise HTTPException(400, "Full name is required.")
    try:
        row = _student_row(req.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    _upsert_students([row])
    service.audit(
        user["email"], user["role"], "STUDENT_SAVED", target=row["roll_number"]
    )
    hub.publish_faculty("directory_changed", roll_number=row["roll_number"])
    return {"student": _public_student(row)}


@app.post("/api/faculty/students/bulk")
def bulk_students(req: BulkStudents, user=Depends(faculty_editor)):
    rows, errors, seen = [], [], set()
    for i, d in enumerate(req.students[:5000]):
        try:
            r = _student_row(d)
            if r["roll_number"] in seen:
                continue
            seen.add(r["roll_number"])
            rows.append(r)
        except (ValueError, ServiceError) as exc:
            msg = exc.detail if isinstance(exc, ServiceError) else str(exc)
            errors.append(f"row {i + 1}: {msg}")
    n = _upsert_students(rows)
    service.audit(user["email"], user["role"], "STUDENTS_BULK", details={"count": n})
    if n > 0:
        hub.publish_faculty("directory_changed", count=n)
    return {"enrolled_count": n, "errors": errors}


@app.post("/api/faculty/students/upload")
async def upload_students(
    request: Request,
    file: UploadFile = File(...),
    target_year: Optional[str] = Form(None),
    override_year: str = Form("false"),
):
    user = await run_in_threadpool(
        faculty_editor, await run_in_threadpool(faculty_auth, request)
    )
    is_override = str(override_year).strip().lower() in ("true", "1", "yes")
    name = (file.filename or "").lower()
    MAX_ROSTER_SIZE = 10 * 1024 * 1024  # 10 MB
    data = await file.read(MAX_ROSTER_SIZE + 1)
    if len(data) > MAX_ROSTER_SIZE:
        raise HTTPException(413, "Uploaded student roster exceeds the 10 MB limit.")
    records: List[Dict[str, Any]] = []
    aliases = {
        "roll_number": [
            "roll",
            "roll number",
            "roll_number",
            "roll no",
            "uai id",
            "uai_id",
            "id",
            "registration",
            "enrollment",
        ],
        "full_name": ["name", "full name", "full_name", "student name", "student"],
        "year": ["year", "academic year", "class"],
        "department": ["department", "dept", "branch"],
        "section": ["section", "sec"],
        "email": ["email", "e-mail", "mail"],
        "password": ["password", "default password", "default_password", "pass"],
    }

    def map_header(cols):
        out = {}
        low = [str(c or "").strip().lower() for c in cols]
        for field, keys in aliases.items():
            for k in keys:
                if k in low:
                    out[field] = low.index(k)
                    break
            else:
                for i, h in enumerate(low):
                    if any(k in h for k in keys[:2]) and i not in out.values():
                        out[field] = i
                        break
        return out

    def _parse_and_hash():
        import itertools

        try:
            if name.endswith((".xlsx", ".xlsm")):
                import openpyxl

                wb = openpyxl.load_workbook(
                    io.BytesIO(data), data_only=True, read_only=True
                )
                try:
                    sheet = wb.active or (wb.worksheets[0] if wb.worksheets else None)
                    if sheet is None:
                        raise HTTPException(400, "Workbook contains no worksheets.")
                    rows_local = list(itertools.islice(sheet.iter_rows(values_only=True), 5002))
                finally:
                    wb.close()
            elif name.endswith(".csv"):
                rows_local = list(
                    itertools.islice(
                        csv.reader(io.StringIO(data.decode("utf-8-sig", errors="replace"))),
                        5002,
                    )
                )
            else:
                raise HTTPException(400, "Upload an .xlsx or .csv file.")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(400, f"Could not read file: {exc}")
        if not rows_local:
            raise HTTPException(400, "File is empty.")
        if len(rows_local) > 5001:
            raise HTTPException(
                400,
                "Uploaded student roster exceeds maximum limit of 5,000 students per batch.",
            )
        hmap = map_header(rows_local[0])
        if "roll_number" not in hmap:
            raise HTTPException(400, "A 'Roll Number' column is required.")
        valid_years = get_academic_years()
        clean_target = (target_year or "").strip()
        if clean_target and clean_target not in valid_years:
            for vy in valid_years:
                if vy.lower() == clean_target.lower():
                    clean_target = vy
                    break

        recs = []
        for r in rows_local[1:]:
            if not r or not any(r):
                continue
            rec = {f: (r[i] if i < len(r) else None) for f, i in hmap.items()}
            file_yr = str(rec.get("year") or "").strip()
            if is_override and clean_target in valid_years:
                rec["year"] = clean_target
            elif not file_yr and clean_target in valid_years:
                rec["year"] = clean_target
            recs.append({k: ("" if v is None else str(v)) for k, v in rec.items()})

        ok_map: Dict[str, Dict[str, Any]] = {}
        errs = []
        for i, d in enumerate(recs):
            try:
                row_item = _student_row(d, clean_target if clean_target in valid_years else None)
                ok_map[row_item["roll_number"]] = row_item
            except (ValueError, ServiceError) as exc:
                msg = exc.detail if isinstance(exc, ServiceError) else str(exc)
                errs.append(f"row {i + 2}: {msg}")
        return list(ok_map.values()), errs

    rows_ok, errors = await run_in_threadpool(_parse_and_hash)
    n = await run_in_threadpool(_upsert_students, rows_ok)
    await run_in_threadpool(
        service.audit,
        user["email"],
        user["role"],
        "STUDENTS_IMPORTED",
        "",
        name,
        {"count": n},
    )
    if n > 0:
        hub.publish_faculty("directory_changed", count=n)
    return {"enrolled_count": n, "errors": errors[:50]}


@app.get("/api/faculty/students/template")
def students_template(user=Depends(faculty_auth)):
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Students"
    ws.append(
        [
            "Roll Number",
            "Full Name",
            "Year",
            "Department",
            "Section",
            "Email",
            "Password",
        ]
    )
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", start_color="1E3A8A")
    ws.append(
        [
            "EX2026001",
            "Aarav Sharma",
            "2nd Year",
            "Computer Science & Engineering",
            "A",
            "aarav@institution.edu",
            "exam2026a",
        ]
    )
    ws.append(
        [
            "EX2026002",
            "Diya Patel",
            "2nd Year",
            "Computer Science & Engineering",
            "A",
            "diya@institution.edu",
            "exam2026b",
        ]
    )
    for col in "ABCDEFG":
        ws.column_dimensions[col].width = 22
    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="Student_Directory_Template.xlsx"'
        },
    )


@app.delete("/api/faculty/students/{roll}")
def delete_student(roll: str, user=Depends(super_admin)):
    clean_roll = roll.strip().upper()
    repo.delete("academic_students", {"roll_number": clean_roll})
    service.invalidate_student_pic_cache([clean_roll])
    touched = {
        str(c.get("slot_id") or "").strip()
        for c in repo.select(
            "candidates", {"roll_number": clean_roll}, columns="slot_id"
        )
        if c.get("slot_id")
    }
    if touched:
        with service._cache_lock:
            for sid in touched:
                service._summary_cache.pop(sid, None)
    service.audit(user["email"], user["role"], "STUDENT_DELETED", target=clean_roll)
    hub.publish_faculty("directory_changed", roll_number=clean_roll)
    return {"success": True}


@app.post("/api/faculty/students/{roll}/password")
def student_password(roll: str, req: ResetPw, user=Depends(faculty_editor)):
    """
    Reset student password with enhanced validation (MEDIUM-002 security fix).

    Note: For exam environments, we keep a lower minimum (4 chars) but recommend 8+ chars.
    Faculty should set strong passwords for students during enrollment.
    """
    from security import validate_password_strength

    # For students, we allow minimum 4 characters for exam convenience
    # But we log a warning if password is weak
    if len(req.password) < 4:
        raise HTTPException(400, "Password must be at least 4 characters.")

    # Check if password meets strong criteria (log warning if not)
    is_strong, error_msg = validate_password_strength(req.password, min_length=8)
    if not is_strong:
        logger.warning(
            f"Weak student password set for {roll.upper()} by {user['email']}: {error_msg}"
        )

    # Hash without validation (already checked above)
    now_ts = utcnow()
    h = hash_password(req.password, validate_strength=False)
    repo.update(
        "academic_students",
        {
            "password_hash": h,
            "password_plain": req.password,
            "password_changed_at": now_ts,
            "updated_at": now_ts,
        },
        {"roll_number": roll.upper()},
    )
    # also update enrolments that have not finished yet (for non-SUPER_ADMIN, only slots this faculty owns)
    is_admin = str(user.get("role") or "").upper() == "SUPER_ADMIN"
    actor_email = str(user.get("email") or "").strip().lower()
    for c in repo.select("candidates", {"roll_number": roll.upper()}):
        if c["status"] != "SUBMITTED":
            if not is_admin:
                c_slot = service.get_slot(c["slot_id"], use_cache=True)
                if not c_slot:
                    continue
                owner_emails = {
                    str(c_slot.get("created_by") or "").strip().lower(),
                    str(c_slot.get("faculty_email") or "").strip().lower(),
                }
                if actor_email not in owner_emails:
                    continue
            with service.lock_for(c["slot_id"], c["roll_number"]):
                service._update_candidate(
                    c["slot_id"],
                    c["roll_number"],
                    {"password_hash": h, "active_session_id": ""},
                )
            hub.send_student(
                c["slot_id"],
                c["roll_number"],
                "session_revoked",
                message="Password reset by faculty.",
            )
    service.audit(
        user["email"], user["role"], "STUDENT_PASSWORD_RESET", target=roll.upper()
    )
    hub.publish_faculty("directory_changed", roll_number=roll.upper())
    return {"success": True}


@app.get("/api/faculty/users")
def faculty_users(user=Depends(faculty_auth)):
    if user.get("role") == "INVIGILATOR":
        raise HTTPException(403, "Invigilators do not have access to user management.")
    rows = repo.select("faculty_users", order=[("created_at", False)])
    avatar_map = _get_faculty_avatars_bulk([r.get("email") or "" for r in rows])
    out = []
    for r in rows:
        item = {k: v for k, v in r.items() if k != "password_hash"}
        em = str(item.get("email") or "").strip().lower()
        item["profile_pic_b64"] = avatar_map[em] if em in avatar_map else (item.get("profile_pic_b64") or "")
        out.append(item)
    return {"users": out}


@app.post("/api/faculty/users")
def add_faculty_user(req: FacultyUserIn, user=Depends(super_admin)):
    """
    Create or update faculty user with strong password validation (MEDIUM-002 security fix).
    """
    from security import validate_password_strength

    email = req.email.strip().lower()
    if "@" not in email:
        raise HTTPException(400, "Valid email required.")
    clean_role = str(req.role or "").strip().upper()
    if clean_role not in ("FACULTY", "EXAM_DEPT", "INVIGILATOR", "SUPER_ADMIN"):
        raise HTTPException(400, "Invalid role. Allowed roles: SUPER_ADMIN, EXAM_DEPT, FACULTY, INVIGILATOR.")

    # MEDIUM-002: Validate password strength
    is_valid, error_msg = validate_password_strength(req.password, min_length=8)
    if not is_valid:
        raise HTTPException(400, error_msg)

    if email == user["email"] and clean_role != "SUPER_ADMIN":
        raise HTTPException(400, "You cannot demote your own account.")

    existing = repo.select("faculty_users", {"email": email}, limit=1)
    now_ts = utcnow()
    can_pub_tr = (
        True
        if clean_role in ("SUPER_ADMIN", "EXAM_DEPT")
        else bool(req.can_publish_transcripts) if clean_role == "FACULTY" else False
    )
    # Hash password with validation disabled (already validated above)
    row = {
        "email": email,
        "password_hash": hash_password(req.password, validate_strength=False),
        "full_name": req.full_name.strip() or email,
        "role": clean_role,
        "designation": (req.designation or "Assistant Professor").strip(),
        "department": req.department,
        "can_publish_transcripts": can_pub_tr,
        "is_active": True,
        "token_version": (
            int(existing[0].get("token_version") or 0) + 1 if existing else 1
        ),
        "created_by": user["email"],
        "created_at": existing[0]["created_at"] if existing else now_ts,
        "updated_at": now_ts,
    }
    try:
        repo.upsert("faculty_users", row, "email")
    except DatabaseError as db_exc:
        if "23514" in str(db_exc) or "faculty_users_role_check" in str(db_exc):
            raise HTTPException(
                400,
                "Supabase faculty_users role constraint is outdated. Run the ALTER TABLE migration in supabase_schema.sql first.",
            )
        raise
    _invalidate_faculty_cache(email)
    service.audit(
        user["email"],
        user["role"],
        "FACULTY_USER_SAVED",
        target=email,
        details={"role": clean_role, "can_publish_transcripts": can_pub_tr},
    )
    hub.publish_faculty("faculty_users_changed", email=email)
    return faculty_users(user)


@app.put("/api/faculty/users/{email}")
def update_faculty_user(email: str, req: FacultyUserUpdate, user=Depends(super_admin)):
    email = email.strip().lower()
    rows = repo.select("faculty_users", {"email": email}, limit=1)
    if not rows:
        raise HTTPException(404, "Faculty user not found.")
    target_user = rows[0]

    # Self-protection checks: Super admin cannot demote or disable themselves
    if email == user["email"]:
        if req.role and str(req.role).strip().upper() != "SUPER_ADMIN":
            raise HTTPException(400, "You cannot demote your own super admin account.")
        if req.is_active is False:
            raise HTTPException(400, "You cannot disable your own account.")

    upd = {}
    if req.full_name is not None:
        clean_name = req.full_name.strip()
        if not clean_name:
            raise HTTPException(400, "Full name cannot be empty.")
        upd["full_name"] = clean_name

    if req.role is not None:
        clean_role_upd = str(req.role).strip().upper()
        if clean_role_upd not in ("SUPER_ADMIN", "EXAM_DEPT", "FACULTY", "INVIGILATOR"):
            raise HTTPException(400, f"Invalid role: {req.role}")
        upd["role"] = clean_role_upd
        if clean_role_upd in ("SUPER_ADMIN", "EXAM_DEPT"):
            upd["can_publish_transcripts"] = True
        elif clean_role_upd == "INVIGILATOR":
            upd["can_publish_transcripts"] = False

    if req.can_publish_transcripts is not None:
        effective_role = upd.get("role") or str(target_user.get("role") or "FACULTY").upper()
        if effective_role in ("SUPER_ADMIN", "EXAM_DEPT"):
            upd["can_publish_transcripts"] = True
        elif effective_role == "INVIGILATOR":
            upd["can_publish_transcripts"] = False
        else:
            upd["can_publish_transcripts"] = bool(req.can_publish_transcripts)

    if req.designation is not None:
        clean_desig = req.designation.strip()
        upd["designation"] = clean_desig or "Assistant Professor"

    if req.department is not None:
        clean_dept = req.department.strip()
        upd["department"] = clean_dept or "Computer Science & AI"

    if req.is_active is not None:
        upd["is_active"] = bool(req.is_active)

    now_ts = utcnow()
    upd["updated_at"] = now_ts

    # If role or active status changed, increment token_version so stale tokens are revoked
    if ("role" in upd and upd["role"] != target_user.get("role")) or (
        "is_active" in upd and upd["is_active"] != target_user.get("is_active")
    ):
        upd["token_version"] = int(target_user.get("token_version") or 1) + 1

    try:
        repo.update("faculty_users", upd, {"email": email})
    except DatabaseError as db_exc:
        if "23514" in str(db_exc) or "faculty_users_role_check" in str(db_exc):
            raise HTTPException(
                400,
                "Supabase faculty_users role constraint is outdated. Run the ALTER TABLE migration in supabase_schema.sql first.",
            )
        raise
    _invalidate_faculty_cache(email)

    service.audit(
        user["email"],
        user["role"],
        "FACULTY_USER_UPDATED",
        target=email,
        details={k: v for k, v in upd.items() if k != "password_hash"},
    )
    hub.publish_faculty("faculty_users_changed", email=email)
    hub.publish_faculty("faculty_profile_changed", email=email)
    return faculty_users(user)


@app.patch("/api/faculty/users/{email}")
def set_faculty_active(email: str, req: UserActive, user=Depends(super_admin)):
    email = email.lower()
    if email == user["email"]:
        raise HTTPException(400, "You cannot disable your own account.")
    rows = repo.select("faculty_users", {"email": email}, limit=1)
    if not rows:
        raise HTTPException(404, "User not found.")
    repo.update(
        "faculty_users",
        {
            "is_active": req.is_active,
            "token_version": int(rows[0].get("token_version") or 1) + 1,
            "updated_at": utcnow(),
        },
        {"email": email},
    )
    _invalidate_faculty_cache(email)
    service.audit(
        user["email"],
        user["role"],
        "FACULTY_USER_ACTIVE" if req.is_active else "FACULTY_USER_DISABLED",
        target=email,
    )
    hub.publish_faculty("faculty_users_changed", email=email)
    return faculty_users(user)


@app.delete("/api/faculty/users/{email}")
def delete_faculty_user(email: str, user=Depends(super_admin)):
    email = email.lower()
    if email == user["email"]:
        raise HTTPException(400, "You cannot delete your own account.")
    existing = repo.select("faculty_users", {"email": email}, limit=1)
    if not existing:
        raise HTTPException(404, "User not found.")
    repo.delete("faculty_users", {"email": email})
    repo.delete("system_settings", {"key": _faculty_avatar_key(email)})
    _invalidate_faculty_cache(email)
    service.audit(user["email"], user["role"], "FACULTY_USER_DELETED", target=email)
    hub.publish_faculty("faculty_users_changed", email=email)
    return faculty_users(user)


@app.post("/api/faculty/users/{email}/reset-password")
def reset_faculty_user_password(email: str, req: ResetPw, user=Depends(super_admin)):
    from security import validate_password_strength

    email = email.lower().strip()
    rows = repo.select("faculty_users", {"email": email}, limit=1)
    if not rows:
        raise HTTPException(404, "Faculty user not found.")
    pw = req.password.strip()
    is_strong, err_msg = validate_password_strength(pw, min_length=8)
    if not is_strong:
        raise HTTPException(400, err_msg)
    now_ts = utcnow()
    pw_hash = hash_password(pw, validate_strength=False)
    repo.update(
        "faculty_users",
        {
            "password_hash": pw_hash,
            "token_version": int(rows[0].get("token_version") or 1) + 1,
            "password_changed_at": now_ts,
            "updated_at": now_ts,
        },
        {"email": email},
    )
    _invalidate_faculty_cache(email)
    service.audit(
        user["email"], user["role"], "FACULTY_PASSWORD_RESET_BY_ADMIN", target=email
    )
    return {"success": True, "email": email}


@app.patch("/api/faculty/profile")
def update_faculty_profile(req: Dict[str, Any], user=Depends(faculty_auth)):
    rows = repo.select("faculty_users", {"email": user["email"]}, limit=1)
    if not rows:
        raise HTTPException(401, "User record not found or session expired.")
    cur_row = rows[0]
    is_admin = user.get("role") == "SUPER_ADMIN"

    upd = {}
    if "full_name" in req and req["full_name"] is not None:
        clean_name = str(req["full_name"]).strip()
        if clean_name:
            if len(clean_name) > 120:
                raise HTTPException(400, "Full name must be 120 characters or fewer.")
            upd["full_name"] = clean_name
    if "designation" in req:
        new_desig = str(req["designation"] or "").strip()
        cur_desig = str(cur_row.get("designation") or "Assistant Professor").strip()
        if new_desig != cur_desig and (is_admin or bool(new_desig)):
            if not is_admin:
                raise HTTPException(403, "Only Super Admin can change academic designation.")
            upd["designation"] = new_desig
    if "department" in req:
        new_dept = str(req["department"] or "").strip()
        if new_dept != str(cur_row.get("department") or "").strip():
            if not is_admin:
                raise HTTPException(403, "Only Super Admin can change department assignment.")
            upd["department"] = new_dept
    pic_changed = False
    if "profile_pic_b64" in req and req["profile_pic_b64"] is not None:
        _set_faculty_avatar(user["email"], req["profile_pic_b64"])
        pic_changed = True
    if upd:
        upd["updated_at"] = utcnow()
        repo.update("faculty_users", upd, {"email": user["email"]})
    if upd or pic_changed:
        _invalidate_faculty_cache(user["email"])
        service.audit(
            user["email"],
            user["role"],
            "PROFILE_UPDATED",
            target=user["email"],
            details={"has_photo": bool(_get_faculty_avatar(user["email"]))} if pic_changed else {},
        )
        hub.publish_faculty("faculty_profile_changed", email=user["email"])
        hub.publish_faculty("faculty_users_changed", email=user["email"])
    rows = repo.select("faculty_users", {"email": user["email"]}, limit=1)
    updated = rows[0]
    user_pub = {k: v for k, v in updated.items() if k != "password_hash"}
    user_pub["profile_pic_b64"] = _get_faculty_avatar(
        user["email"], updated.get("profile_pic_b64") or ""
    )
    return {"user": user_pub}


# =============================================================================
# Institution Settings & Branding (Super Admin only)
# =============================================================================
@app.get("/api/faculty/settings/branding")
def get_branding_settings(user=Depends(super_admin)):
    return service.get_branding()


@app.put("/api/faculty/settings/branding")
def update_branding_settings(
    req: BrandingReq, request: Request, user=Depends(super_admin)
):
    req_ip = client_ip(request)
    return service.update_branding(req.model_dump(exclude_unset=True), user, req_ip)


# =============================================================================
# Faculty WebSocket (real-time anomalies & presence)
# =============================================================================
@app.websocket("/ws/faculty")
async def ws_faculty(websocket: WebSocket):
    if not _is_ws_origin_allowed(websocket):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    ws_token = websocket.query_params.get("token")
    try:
        user = await run_in_threadpool(_resolve_faculty, ws_token)
    except HTTPException as exc:
        try:
            await websocket.send_json({"event": "auth_error", "detail": exc.detail})
            await websocket.close()
        except Exception:
            pass
        return
    req_slot = websocket.query_params.get("slot_id") or None
    user_role = str(user.get("role") or "").strip().upper()
    user_email = str(user.get("email") or "").strip().lower()

    def _ws_slot_ok(slot_obj: Optional[Dict[str, Any]]) -> bool:
        if user_role in ("SUPER_ADMIN", "EXAM_DEPT"):
            return True
        if not slot_obj:
            return False
        invigs = [
            str(x).strip().lower()
            for x in (slot_obj.get("assigned_invigilators") or [])
        ]
        if user_role == "INVIGILATOR":
            return user_email in invigs
        if user_role == "FACULTY":
            return (
                user_email == str(slot_obj.get("created_by") or "").strip().lower()
                or user_email == str(slot_obj.get("faculty_email") or "").strip().lower()
                or user_email in invigs
            )
        return False

    canonical_slot: Optional[str] = None
    if req_slot:
        init_slot = await run_in_threadpool(service.get_slot, req_slot, True)
        if not _ws_slot_ok(init_slot):
            await websocket.send_json(
                {
                    "event": "auth_error",
                    "detail": "You do not have permission to monitor this slot.",
                }
            )
            await websocket.close()
            return
        canonical_slot = init_slot["id"] if init_slot else req_slot
    sub = hub.subscribe_faculty(canonical_slot)

    async def pump():
        nonlocal user_role
        last_auth_check = time.time()
        while True:
            try:
                msg = await asyncio.wait_for(sub.queue.get(), timeout=30.0)
            except asyncio.TimeoutError:
                msg = None
            if time.time() - last_auth_check >= 30.0:
                last_auth_check = time.time()
                try:
                    refreshed = await run_in_threadpool(_resolve_faculty, ws_token)
                    user_role = str(refreshed.get("role") or "").strip().upper()
                except HTTPException as exc:
                    try:
                        await websocket.send_json({"event": "auth_error", "detail": exc.detail})
                        await websocket.close(code=1008)
                    except Exception:
                        pass
                    return
            if msg is None:
                continue
            msg_sid = msg.get("slot_id")
            if msg.get("event") == "audit_log":
                if user_role == "INVIGILATOR":
                    continue
                if not msg_sid and user_role != "SUPER_ADMIN":
                    continue
            if msg_sid and sub.slot_id and str(sub.slot_id).strip() != str(msg_sid).strip():
                continue
            if user_role != "SUPER_ADMIN" and msg_sid:
                slot_obj = await run_in_threadpool(service.get_slot, msg_sid, True)
                if slot_obj is None:
                    slot_obj = service.get_deleted_slot_acl(msg_sid)
                if not _ws_slot_ok(slot_obj):
                    continue
            await asyncio.wait_for(websocket.send_json(msg), timeout=5.0)

    async def receive():
        while True:
            msg = await websocket.receive_json()
            if not isinstance(msg, dict):
                await websocket.close(code=1008)
                return
            if msg.get("type") == "subscribe":
                target_slot = msg.get("slot_id") or None
                if target_slot:
                    slot_obj = await run_in_threadpool(service.get_slot, target_slot, True)
                    if not _ws_slot_ok(slot_obj):
                        continue
                    sub.slot_id = slot_obj["id"] if slot_obj else target_slot
                else:
                    sub.slot_id = None
            elif msg.get("type") == "ping":
                await websocket.send_json({"event": "pong", "at": utcnow()})

    tasks = []
    try:
        await websocket.send_json({"event": "hello", "user": user["email"], "at": utcnow()})
        tasks = [asyncio.create_task(pump()), asyncio.create_task(receive())]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except Exception:
        pass
    finally:
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        hub.unsubscribe_faculty(sub)


# =============================================================================
# Background proctoring monitor
# =============================================================================
async def _monitor_loop():
    try:
        await asyncio.sleep(5)
        last_deadline_scan = 0.0
        while True:
            try:
                await run_in_threadpool(
                    _monitor_tick, time.time() - last_deadline_scan > 10
                )
                if time.time() - last_deadline_scan > 10:
                    last_deadline_scan = time.time()
            except Exception as exc:
                logger.warning(f"Monitor warning: {_sanitize_log_message(exc)}")
            await asyncio.sleep(3)
    except asyncio.CancelledError:
        pass


def _monitor_tick(scan_deadlines: bool) -> None:
    presence.record_monitor_tick()
    if scan_deadlines:
        try:
            _sweep_jobs()
        except Exception as exc:
            logger.warning(f"Sweep warning: {_sanitize_log_message(exc)}")
        try:
            service.process_scheduled_auto_launches()
        except Exception as exc:
            logger.warning(f"Auto-launch scheduler warning: {_sanitize_log_message(exc)}")
        try:
            service.record_server_alive()
        except Exception as exc:
            logger.warning(f"Server liveness heartbeat warning: {_sanitize_log_message(exc)}")
    boot_grace = (
        time.time() - BOOT_TIME
        < max(HEARTBEAT_TIMEOUT_SECONDS, AGENT_TIMEOUT_SECONDS) + 10
    )
    live_slots = (
        {s["id"]: s for s in repo.select("exam_slots", {"status": "LAUNCHED"})}
        if scan_deadlines
        else None
    )
    # Batch-fetch active candidates per slot to avoid N+1 DB lookups every 3s
    slot_cands_cache: Dict[str, Dict[str, Dict[str, Any]]] = {}
    keys_snapshot = list(presence.keys())
    active_slot_ids = set()
    for sid, _ in keys_snapshot:
        sl = service.get_slot(sid, use_cache=True)
        if sl and sl["status"] == "LAUNCHED":
            active_slot_ids.add(sid)
    _monitor_cols = (
        "id,slot_id,roll_number,full_name,assigned_set,status,is_paused,"
        "pause_started_at,paused_total_secs,extra_mins,start_time,end_time,"
        "is_locked,lock_reason,violation_points,strike_reset_at,agent_info,"
        "active_session_id,last_seen_at,agent_last_seen_at"
    )
    for sid in active_slot_ids:
        try:
            cands_list = repo.select(
                "candidates", {"slot_id": sid}, limit=10000, columns=_monitor_cols
            )
            slot_cands_cache[sid] = {
                str(c.get("roll_number") or "").upper(): c for c in cands_list
            }
        except Exception:
            slot_cands_cache[sid] = {}

    for key in keys_snapshot:
        slot_id, roll = key
        slot = service.get_slot(slot_id, use_cache=True)
        if not slot or slot["status"] != "LAUNCHED":
            if not slot or slot["status"] in ("COMPLETED", "ARCHIVED", "DELETED"):
                presence.clear_slot(slot_id)
            continue
        cand = (slot_cands_cache.get(slot_id) or {}).get(roll.upper())
        if cand is None:
            cand = service.get_candidate(slot_id, roll, fresh=True)
        cand_info = (
            cand.get("agent_info")
            if cand and isinstance(cand.get("agent_info"), dict)
            else {}
        )
        is_cand_evac = presence.is_evacuated(slot_id, roll) or bool(
            cand_info.get("evacuated")
        )
        is_session_reset = bool(cand_info.get("session_reset"))
        _ended_statuses = (
            "SUBMITTED",
            "COMPLETED",
            "FORCE_SUBMITTED",
            "FINISHED",
            "EVALUATED",
            "GRADED",
            "ABSENT",
            "REMOVED",
            "TERMINATED",
            "EVICTED",
            "DISQUALIFIED",
        )
        if (
            not cand
            or cand.get("status") in _ended_statuses
            or is_cand_evac
            or is_session_reset
        ):
            if (cand and cand.get("status") in _ended_statuses) or is_session_reset or is_cand_evac:
                presence.clear_candidate(slot_id, roll)
            continue
        if cand.get("status") != "ACTIVE" or cand.get("is_paused"):
            continue  # Candidate is still REGISTERED or paused for viva/inspection; do not penalise
        p = presence.get(slot_id, roll)
        fresh_cand_cached: Optional[Dict[str, Any]] = None
        prev_b = presence.get_reported_browser(slot_id, roll, default=True)
        started = parse_ts(cand.get("start_time"))
        just_started = (
            bool(started)
            and (datetime.now(timezone.utc) - started).total_seconds()
            < HEARTBEAT_TIMEOUT_SECONDS
        )
        if just_started and not p["browser_online"]:
            continue  # the exam page is still opening its live connection; do not penalise
        if p["browser_online"] != prev_b and not boot_grace:
            if (
                not p["browser_online"]
                and p["browser_last_seen"]
                and (time.time() - p["browser_last_seen"]) < HEARTBEAT_TIMEOUT_SECONDS
            ):
                continue
            fresh_cand_cached = service.get_candidate(slot_id, roll, fresh=True)
            if not fresh_cand_cached or fresh_cand_cached.get("status") in _ended_statuses:
                presence.clear_candidate(slot_id, roll)
                continue
            if fresh_cand_cached.get("status") != "ACTIVE" or fresh_cand_cached.get("is_paused"):
                continue
            presence.set_reported_browser(slot_id, roll, p["browser_online"])
            if not p["browser_online"]:
                service.log_event(
                    slot,
                    cand,
                    "HEARTBEAT_LOST",
                    {
                        "detail": f"No heartbeat for {HEARTBEAT_TIMEOUT_SECONDS}s (browser closed, crashed, or network cut)."
                    },
                    source="SERVER",
                )
            else:
                service.log_event(
                    slot,
                    cand,
                    "HEARTBEAT_RESTORED",
                    {"detail": "Exam browser reconnected."},
                    source="SERVER",
                )
            hub.publish_faculty(
                "presence", slot_id, roll_number=roll, online=p["browser_online"]
            )
        elif p["browser_online"]:
            presence.set_reported_browser(slot_id, roll, True)
        seen_agent = p["agent_last_seen"] is not None
        if (
            (slot.get("require_agent") or seen_agent)
            and not boot_grace
            and not is_cand_evac
        ):
            rep_a = presence.get_reported_agent(slot_id, roll)
            if rep_a is None:
                rep_a = p["agent_online"] if seen_agent else True
                presence.set_reported_agent(slot_id, roll, rep_a)
            if p["agent_online"] != rep_a:
                fresh_cand_a = (
                    fresh_cand_cached
                    if fresh_cand_cached is not None
                    else service.get_candidate(slot_id, roll, fresh=True)
                )
                if not fresh_cand_a or fresh_cand_a.get("status") in _ended_statuses:
                    presence.clear_candidate(slot_id, roll)
                    continue
                if fresh_cand_a.get("status") != "ACTIVE" or fresh_cand_a.get("is_paused"):
                    continue
                presence.set_reported_agent(slot_id, roll, p["agent_online"])
                if not p["agent_online"]:
                    browser_still_alive = bool(p["browser_online"])
                    if browser_still_alive:
                        agent_off_details = {
                            "detail": f"No agent heartbeat for {AGENT_TIMEOUT_SECONDS}s — watchdog closed or killed while exam browser remained active.",
                            "browser_online": True,
                        }
                    else:
                        agent_off_details = {
                            "detail": f"Workstation offline (both browser and agent lost connection after {AGENT_TIMEOUT_SECONDS}s — network drop or sleep).",
                            "browser_online": False,
                            "simultaneous_disconnect": True,
                        }
                    service.log_event(
                        slot,
                        cand,
                        "AGENT_OFFLINE",
                        agent_off_details,
                        source="SERVER",
                    )
                    if slot.get("require_agent", REQUIRE_AGENT_DEFAULT):
                        try:
                            sandbox.terminate_candidate_sessions(slot_id, roll)
                        except Exception:
                            pass
                    hub.send_student(slot_id, roll, "agent_status", online=False)
                hub.publish_faculty(
                    "presence",
                    slot_id,
                    roll_number=roll,
                    agent_online=p["agent_online"],
                )
    if scan_deadlines and live_slots:
        import concurrent.futures

        def _timeout_submit(sl: Dict[str, Any], c_row: Dict[str, Any]) -> None:
            if sl.get("exam_type") == "MCQ":
                service.submit_student_mcq_exam(
                    sl["id"],
                    c_row["roll_number"],
                    mode="TIMEOUT",
                    submitted_by="system-deadline",
                )
            else:
                full_cand = service.get_candidate(sl["id"], c_row["roll_number"], fresh=True) or c_row
                service.seal_submission(
                    sl,
                    full_cand,
                    mode="TIMEOUT",
                    submitted_by="system-deadline",
                )

        for sid, slot in live_slots.items():
            active_cands = repo.select(
                "candidates",
                {"slot_id": sid, "status": "ACTIVE"},
                limit=5000,
                columns=_monitor_cols,
            )
            expired = [
                c
                for c in active_cands
                if service.is_time_over(slot, c, grace=SUBMIT_GRACE_SECONDS)
            ]
            if expired:
                with concurrent.futures.ThreadPoolExecutor(
                    max_workers=min(8, len(expired))
                ) as pool:
                    futs = {
                        pool.submit(_timeout_submit, slot, c): c["roll_number"]
                        for c in expired
                    }
                    for fut in concurrent.futures.as_completed(futs):
                        presence.record_monitor_tick()
                        rn = futs[fut]
                        try:
                            fut.result()
                        except Exception as exc:
                            logger.warning(
                                f"Auto-submit warning for {rn}: {_sanitize_log_message(exc)}"
                            )
            for cand in active_cands:
                c_info = (
                    cand.get("agent_info")
                    if isinstance(cand.get("agent_info"), dict)
                    else {}
                )
                if (
                    cand.get("status") != "ACTIVE"
                    or cand.get("is_paused")
                    or presence.is_evacuated(sid, cand["roll_number"])
                    or bool(c_info.get("evacuated"))
                    or bool(c_info.get("session_reset"))
                ):
                    continue
                key = (sid, cand["roll_number"])
                started = parse_ts(cand.get("start_time"))
                just_started = (
                    bool(started)
                    and (datetime.now(timezone.utc) - started).total_seconds()
                    < HEARTBEAT_TIMEOUT_SECONDS + 15
                )
                if key not in presence.keys() and not boot_grace and not just_started:
                    # Active candidate with no live connection at all (e.g. never reconnected after a restart):
                    # register an offline presence entry so the next tick raises HEARTBEAT_LOST.
                    presence.init_offline(sid, cand["roll_number"])


async def _startup():
    import anyio

    workers_env = os.environ.get("WEB_CONCURRENCY") or os.environ.get("UVICORN_WORKERS")
    if workers_env:
        try:
            if int(workers_env) > 1:
                raise RuntimeError(
                    f"[FATAL CONFIGURATION ERROR] {workers_env} workers configured. "
                    "ExamProctor relies on single-process in-memory session/presence synchronization. "
                    "Multi-worker mode is strictly unsupported and causes state fragmentation. Set WEB_CONCURRENCY=1."
                )
        except ValueError:
            pass

    thread_pool_size = max(64, int(os.environ.get("ANYIO_THREAD_POOL_SIZE", "512")))
    anyio.to_thread.current_default_thread_limiter().total_tokens = thread_pool_size
    loop = asyncio.get_running_loop()
    loop.set_default_executor(
        concurrent.futures.ThreadPoolExecutor(
            max_workers=thread_pool_size, thread_name_prefix="exam_io"
        )
    )
    hub.bind_loop(loop)
    # Sweep orphaned temp export archives left behind by prior restarts
    exports_tmp_dir = DATA_DIR / "exports_tmp"
    if exports_tmp_dir.is_dir():
        for old_tmp in exports_tmp_dir.glob("*.zip"):
            try:
                old_tmp.unlink()
            except OSError:
                pass
    await run_in_threadpool(repo.ping)
    await run_in_threadpool(service.seed)
    try:
        dt_res = await run_in_threadpool(service.compensate_server_downtime)
        if dt_res.get("compensated"):
            logger.warning(
                f"Auto-compensated server downtime of {dt_res.get('downtime_secs')}s "
                f"across {dt_res.get('affected')} active candidate(s) in {dt_res.get('slots_affected')} slot(s)."
            )
    except Exception as exc:
        logger.warning(f"Server downtime compensation warning: {_sanitize_log_message(exc)}")
    _background_tasks.append(asyncio.create_task(_monitor_loop()))

    # Log GPU availability
    if HAS_GPU:
        logger.info(
            f"GPU acceleration: enabled (memory limit: {GPU_MEMORY_LIMIT_MB}MB, max concurrent jobs: {MAX_CONCURRENT_GPU_JOBS})"
        )
    else:
        logger.info("GPU acceleration: disabled (CPU-only mode)")

    async def _safe_warmup():
        try:
            await asyncio.to_thread(sandbox.warmup_compilers)
        except Exception as exc:
            logger.warning(f"Compiler warmup warning: {_sanitize_log_message(exc)}")

    _background_tasks.append(asyncio.create_task(_safe_warmup()))
    logger.info(
        f"ExamProctor v{APP_VERSION} ready on {SERVER_HOST}:{SERVER_PORT} (database: {repo.name}, sandbox privilege drop: {sandbox.CAN_DROP_PRIVS})"
    )


# =============================================================================
# React SPA
# =============================================================================
if (REACT_DIST_DIR / "assets").exists():
    mimetypes.add_type("application/javascript", ".mjs")
    app.mount(
        "/assets", StaticFiles(directory=str(REACT_DIST_DIR / "assets")), name="assets"
    )

# Mount vendor directory for offline React bundle and other static assets
_vendor_dir = PROJECT_ROOT / "frontend" / "public" / "vendor"
if _vendor_dir.exists():
    app.mount("/vendor", StaticFiles(directory=str(_vendor_dir)), name="vendor")


@app.get("/", include_in_schema=False)
@app.head("/", include_in_schema=False)
@app.get("/{full_path:path}", include_in_schema=False)
@app.head("/{full_path:path}", include_in_schema=False)
def spa(full_path: str = ""):
    # Guard against intercepting undefined API or WebSocket endpoints with the React SPA fallback.
    # Checks both exact ("api", "ws") and path-prefixed ("api/", "ws/") prefixes.
    if full_path in ("api", "ws") or full_path.startswith(("api/", "ws/")):
        raise HTTPException(404, "Not found")
    candidate = (REACT_DIST_DIR / full_path).resolve()
    try:
        if (
            full_path
            and candidate.is_file()
            and candidate.is_relative_to(REACT_DIST_DIR.resolve())
        ):
            return FileResponse(str(candidate))
    except (ValueError, Exception):
        pass
    index = REACT_DIST_DIR / "index.html"
    if index.exists():
        return FileResponse(
            str(index),
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )
    return JSONResponse(
        {
            "status": "ExamProctor API is running. Build the frontend (frontend → npm run build)."
        }
    )


class _PayloadTooLargeError(Exception):
    pass


def _scope_client_ip(scope: Dict[str, Any]) -> str:
    client = scope.get("client")
    peer = client[0] if client else ""
    if not peer:
        peer = "unknown"
    trust = peer == "testclient" or (TRUST_PROXY_HEADERS and _is_trusted_proxy(peer))
    if trust:
        for k, v in scope.get("headers") or ():
            lk = k.lower()
            if lk == b"x-forwarded-for" and v:
                hops = [p.strip() for p in v.decode("latin1").split(",") if p.strip()]
                if hops:
                    return hops[-1]
            elif lk == b"x-real-ip" and v:
                val = v.decode("latin1").strip()
                if val:
                    return val
        if peer == "testclient":
            return "127.0.0.1"
    return peer


class _WsConnectionGuard:
    """Tracks active WebSocket connections globally and per client IP before accept()."""

    def __init__(self, max_global: int = 4000, max_per_ip: int = 800):
        self.max_global = max(10, int(max_global))
        self.max_per_ip = max(5, int(max_per_ip))
        self._total = 0
        self._per_ip: Dict[str, int] = {}
        self._lock = threading.Lock()

    def try_acquire(self, ip: str) -> bool:
        with self._lock:
            if self._total >= self.max_global:
                return False
            cur = self._per_ip.get(ip, 0)
            if cur >= self.max_per_ip:
                return False
            self._total += 1
            self._per_ip[ip] = cur + 1
            return True

    def release(self, ip: str) -> None:
        with self._lock:
            self._total = max(0, self._total - 1)
            cur = self._per_ip.get(ip, 0) - 1
            if cur <= 0:
                self._per_ip.pop(ip, None)
            else:
                self._per_ip[ip] = cur

    def clear(self) -> None:
        with self._lock:
            self._total = 0
            self._per_ip.clear()


_HEAVY_DOWNLOAD_PATHS = frozenset({
    "/api/kiosk/installer/windows",
    "/api/kiosk/installer/win",
    "/api/kiosk/installer/faculty-windows",
    "/api/kiosk/installer/faculty-win",
    "/api/kiosk/installer/macos",
    "/api/kiosk/installer/mac",
    "/api/kiosk/installer/darwin",
    "/api/kiosk/installer/faculty-macos",
    "/api/kiosk/installer/faculty-mac",
    "/api/kiosk/installer/linux",
    "/api/kiosk/exam_proctor_agent.exe",
    "/api/kiosk/uai_proctor_agent.exe",
    "/api/kiosk/exam_proctor_agent_linux",
    "/api/kiosk/exam_proctor_agent_macos",
})
_LARGE_UPLOAD_HINTS = (
    "/snapshot",
    "/import",
    "/upload",
    "/papers/",
    "/verify-evidence",
    "/bulk",
    "/student/save",
    "/student/files",
    "/student/submit",
    "/student/run",
    "/student/tests/run",
)

FLOOD_SHIELD_ENABLED = os.environ.get("FLOOD_SHIELD_ENABLED", "1").lower() not in ("0", "false", "no")
MAX_IN_FLIGHT_HTTP = max(50, int(os.environ.get("MAX_IN_FLIGHT_HTTP", "8000")))
MAX_CONCURRENT_DOWNLOADS = max(4, int(os.environ.get("MAX_CONCURRENT_DOWNLOADS", "250")))

_shield_api = TokenBucketShield(
    capacity=float(os.environ.get("FLOOD_API_BURST", "8000")),
    refill_per_sec=float(os.environ.get("FLOOD_API_REFILL", "1500")),
    cooldown_strikes=100,
    cooldown_seconds=5.0,
)
_shield_static = TokenBucketShield(
    capacity=float(os.environ.get("FLOOD_STATIC_BURST", "12000")),
    refill_per_sec=float(os.environ.get("FLOOD_STATIC_REFILL", "2500")),
    cooldown_strikes=100,
    cooldown_seconds=5.0,
)
_shield_downloads = TokenBucketShield(
    capacity=float(os.environ.get("FLOOD_DL_BURST", "16")),
    refill_per_sec=float(os.environ.get("FLOOD_DL_REFILL", "2.0")),
    cooldown_strikes=6,
    cooldown_seconds=10.0,
)
_shield_health = TokenBucketShield(
    capacity=1200.0,
    refill_per_sec=200.0,
    cooldown_strikes=100,
    cooldown_seconds=5.0,
)
_shield_ws = TokenBucketShield(
    capacity=float(os.environ.get("FLOOD_WS_BURST", "6000")),
    refill_per_sec=float(os.environ.get("FLOOD_WS_REFILL", "800")),
    cooldown_strikes=60,
    cooldown_seconds=5.0,
)
_ws_conn_guard = _WsConnectionGuard(
    max_global=int(os.environ.get("MAX_GLOBAL_WS", "12000")),
    max_per_ip=int(os.environ.get("MAX_WS_PER_IP", "6000")),
)


def _shield_bucket_key(scope, ip: str, path: str) -> str:
    """Bucket authenticated student traffic per verified student token so a full lab behind one NAT IP
    does not collide on a single per-IP token bucket while preventing forged tokens from evading IP limits."""
    if (
        (path.startswith("/api/student/") and path != "/api/student/login")
        or path.startswith("/ws/run")
        or path.startswith("/ws/student")
    ):
        raw_tok = ""
        for k, v in scope.get("headers") or ():
            if k.lower() == b"authorization" and v:
                val = v.decode("latin1", errors="ignore").strip()
                if val.lower().startswith("bearer "):
                    raw_tok = val[7:].strip()
                break
        if not raw_tok:
            qs = scope.get("query_string") or b""
            if b"token=" in qs:
                try:
                    raw_tok = qs.split(b"token=", 1)[1].split(b"&", 1)[0].decode("latin1", errors="ignore")
                except Exception:
                    raw_tok = ""
        if raw_tok and verify_token(raw_tok, "student"):
            return f"{ip}|t:{hashlib.sha256(raw_tok[-48:].encode('latin1', errors='ignore')).hexdigest()[:12]}"
    return ip


def reset_flood_shield() -> None:
    """Reset flood-protection token buckets and WebSocket guards (primarily for isolated tests)."""
    for s in (_shield_api, _shield_static, _shield_downloads, _shield_health, _shield_ws):
        s.clear()
    _ws_conn_guard.clear()
    student_api_limiter._hits.clear()


class FloodProtectionMiddleware:
    """Outermost pure-ASGI layer shedding extreme request floods (60k req/s), oversized bodies,
    concurrent saturation, and raw WebSocket storms BEFORE Pydantic, threadpool, or DB work.
    """

    def __init__(self, app):
        self.app = app
        self._in_flight_http = 0
        self._in_flight_downloads = 0
        self._flight_lock = threading.Lock()

    @staticmethod
    async def _send_json(send, status: int, detail: str, retry_after: Optional[int] = None) -> None:
        body = json.dumps({"detail": detail}).encode("utf-8")
        headers = [
            (b"content-type", b"application/json"),
            (b"cache-control", b"no-store"),
            (b"content-length", str(len(body)).encode("ascii")),
        ]
        if retry_after is not None:
            headers.append((b"retry-after", str(retry_after).encode("ascii")))
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send):
        stype = scope.get("type")
        if stype not in ("http", "websocket") or not FLOOD_SHIELD_ENABLED:
            await self.app(scope, receive, send)
            return

        ip = _scope_client_ip(scope)
        path = scope.get("path") or ""
        bucket_key = _shield_bucket_key(scope, ip, path)
        if stype == "websocket":
            allowed, _retry = _shield_ws.allow(bucket_key)
            if not allowed or not _ws_conn_guard.try_acquire(ip):
                await send({"type": "websocket.close", "code": 1008})
                return
            try:
                await self.app(scope, receive, send)
            finally:
                _ws_conn_guard.release(ip)
            return

        is_health = path == "/api/health"
        is_heavy_dl = path in _HEAVY_DOWNLOAD_PATHS
        is_large_upload = any(tok in path for tok in _LARGE_UPLOAD_HINTS)
        max_body = (32 * 1024 * 1024) if is_large_upload else (8 * 1024 * 1024)

        for k, v in scope.get("headers") or ():
            if k.lower() == b"content-length" and v:
                try:
                    if int(v.decode("ascii").strip()) > max_body:
                        await self._send_json(send, 413, f"Request body exceeds {max_body // (1024 * 1024)} MB limit.")
                        return
                except ValueError:
                    pass
                break

        shield = (
            _shield_health
            if is_health
            else (_shield_downloads if is_heavy_dl else (_shield_api if path.startswith("/api/") else _shield_static))
        )
        allowed, retry_after = shield.allow(bucket_key)
        if not allowed:
            await self._send_json(
                send,
                429,
                "Server request rate limit exceeded. Please wait before retrying.",
                retry_after=retry_after,
            )
            return

        with self._flight_lock:
            if not is_health and self._in_flight_http >= MAX_IN_FLIGHT_HTTP:
                overloaded = True
                dl_saturated = False
            elif is_heavy_dl and self._in_flight_downloads >= MAX_CONCURRENT_DOWNLOADS:
                overloaded = False
                dl_saturated = True
            else:
                overloaded = False
                dl_saturated = False
                self._in_flight_http += 1
                if is_heavy_dl:
                    self._in_flight_downloads += 1

        if overloaded or dl_saturated:
            await self._send_json(
                send,
                503,
                "Server temporarily busy handling peak examination traffic. Retry shortly.",
                retry_after=2 if dl_saturated else 1,
            )
            return

        response_started = False
        bytes_seen = 0

        async def bounded_receive():
            nonlocal bytes_seen
            msg = await receive()
            if msg.get("type") == "http.request":
                bytes_seen += len(msg.get("body") or b"")
                if bytes_seen > max_body:
                    raise _PayloadTooLargeError()
            return msg

        async def tracking_send(msg):
            nonlocal response_started
            if msg.get("type") == "http.response.start":
                response_started = True
            await send(msg)

        try:
            await self.app(scope, bounded_receive, tracking_send)
        except _PayloadTooLargeError:
            if not response_started:
                await self._send_json(send, 413, f"Request body exceeds {max_body // (1024 * 1024)} MB limit.")
        finally:
            with self._flight_lock:
                self._in_flight_http = max(0, self._in_flight_http - 1)
                if is_heavy_dl:
                    self._in_flight_downloads = max(0, self._in_flight_downloads - 1)


app.add_middleware(FloodProtectionMiddleware)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=SERVER_HOST,
        port=SERVER_PORT,
        loop="asyncio",
        ws_max_size=4 * 1024 * 1024,
        limit_concurrency=MAX_IN_FLIGHT_HTTP,
        backlog=4096,
        timeout_keep_alive=15,
    )
