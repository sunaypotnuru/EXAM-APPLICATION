"""
===============================================================================
EXAMPROCTOR — EXAM DOMAIN SERVICE
===============================================================================
All business rules live here (the HTTP layer in main.py stays thin):

  * slot lifecycle  DRAFT → LAUNCHED → COMPLETED (auto-seals every unsubmitted
    candidate on completion — nothing is ever lost)
  * candidate sessions with single-active-session enforcement
  * server-authoritative timers (pause for viva, time extensions, auto-submit)
  * workspace drafts with validation, periodic snapshots (code timeline)
  * telemetry with a server-side severity catalogue and weighted auto-lock
  * sealing (HMAC evidence), evaluation against test cases, similarity
  * audit log of every faculty action
===============================================================================
"""

from __future__ import annotations

import base64
import contextvars
import hashlib
import io
import json
import logging
import math
import os
import random
import re
import secrets
import threading
import time
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from config import (
    EXAM_START_ANOMALY_GRACE_SECONDS,
    MAX_FILE_SIZE_KB,
    REQUIRE_AGENT_DEFAULT,
    MAX_FILES_PER_WORKSPACE,
    SEED_DEMO_DATA,
    SNAPSHOT_INTERVAL_SECONDS,
    SUBMIT_GRACE_SECONDS,
    SUPER_ADMIN_EMAIL,
    SUPER_ADMIN_NAME,
    SUPER_ADMIN_PASSWORD,
)
from database import ConflictError, DatabaseError, parse_ts, repo, utcnow
from events import hub
from evidence_packager import package_draft_files
from grading import output_matches, public_view, sanitize_test_cases, similarity_report
from polyglot_sandbox import LANGUAGES, detect_language, safe_rel_path
from security import agent_key, hash_password, hmac_hex, verify_password
from seed_content import DEMO_SETS, GENERIC_SET_TEMPLATE

logger = logging.getLogger("exam_service")

SET_LETTERS = "ABCDEFGH"
DEFAULT_YEARS = ["1st Year", "2nd Year", "3rd Year", "4th Year"]
YEARS = list(DEFAULT_YEARS)


def get_academic_years() -> List[str]:
    """Retrieve configured academic cohorts/years from system_settings or default."""
    try:
        rows = repo.select("system_settings", {"key": "academic_years"}, limit=1)
        if rows and rows[0].get("value"):
            loaded = json.loads(rows[0]["value"])
            if isinstance(loaded, list) and loaded:
                return [str(y).strip() for y in loaded if str(y).strip()]
    except Exception:
        pass
    return list(DEFAULT_YEARS)


def set_academic_years(years: List[str]) -> List[str]:
    """Updates configured academic cohorts/years in system_settings."""
    clean = [str(y).strip() for y in years if str(y).strip()]
    if not clean:
        raise ServiceError(400, "At least one academic year cohort is required.")
    payload = json.dumps(clean)
    repo.upsert(
        "system_settings",
        {"key": "academic_years", "value": payload, "updated_at": utcnow()},
        "key",
    )
    global YEARS
    YEARS = clean
    return clean


def validate_profile_pic_b64(raw_pic: Any) -> str:
    """Validate and normalize a base64-encoded image data URL (or empty string to clear)."""
    pic = str(raw_pic or "").strip()
    if not pic:
        return ""
    if not re.match(
        r"^data:image/(?:png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=]+$",
        pic,
        re.IGNORECASE,
    ):
        raise ServiceError(
            400,
            "Profile picture must be a base64-encoded PNG, JPG, WEBP, or GIF image.",
        )
    if len(pic) > 500_000:
        raise ServiceError(
            413,
            "Profile picture is too large. Upload an image smaller than 350 KB.",
        )
    return pic


DEFAULT_DEPARTMENTS = [
    "Computer Science & Engineering",
    "Information Technology",
    "School of Design",
    "Computer Science & AI",
    "Data Science & Analytics",
    "Cybersecurity & Networks",
    "Software Engineering",
    "Electronics & Communication Engineering",
    "School of Business & Management",
    "School of Liberal Arts & Sciences",
]


def get_departments() -> List[str]:
    """Retrieve configured academic departments/schools from system_settings or default."""
    try:
        rows = repo.select("system_settings", {"key": "departments"}, limit=1)
        if rows and rows[0].get("value"):
            loaded = json.loads(rows[0]["value"])
            if isinstance(loaded, list) and loaded:
                return [str(d).strip() for d in loaded if str(d).strip()]
    except Exception:
        pass
    return list(DEFAULT_DEPARTMENTS)


def set_departments(departments: List[str]) -> List[str]:
    """Updates configured academic departments/schools in system_settings."""
    clean = [str(d).strip() for d in departments if str(d).strip()]
    if not clean:
        raise ServiceError(400, "At least one academic department is required.")
    payload = json.dumps(clean)
    repo.upsert(
        "system_settings",
        {"key": "departments", "value": payload, "updated_at": utcnow()},
        "key",
    )
    return clean


def directory_where(
    year: Optional[str] = None, department: Optional[str] = None
) -> Dict[str, Any]:
    """Build normalized directory filter dict, ignoring empty or 'ALL' selectors."""
    where: Dict[str, Any] = {}
    clean_year = str(year or "").strip()
    if clean_year and clean_year.upper() != "ALL":
        where["year"] = clean_year
    clean_dept = str(department or "").strip()
    if clean_dept and clean_dept.upper() != "ALL":
        where["department"] = clean_dept
    return where


DEFAULT_DESIGNATIONS = [
    "Professor",
    "Associate Professor",
    "Assistant Professor",
    "Head of Department (HOD)",
    "Dean & Professor",
    "Visiting Faculty",
    "Lab Instructor",
    "Invigilator",
]


def get_designations() -> List[str]:
    """Retrieve configured faculty designations from system_settings or default."""
    try:
        rows = repo.select("system_settings", {"key": "designations"}, limit=1)
        if rows and rows[0].get("value"):
            loaded = json.loads(rows[0]["value"])
            if isinstance(loaded, list) and loaded:
                return [str(d).strip() for d in loaded if str(d).strip()]
    except Exception:
        pass
    return list(DEFAULT_DESIGNATIONS)


def set_designations(designations: List[str]) -> List[str]:
    """Updates configured faculty designations in system_settings."""
    clean = [str(d).strip() for d in designations if str(d).strip()]
    if not clean:
        raise ServiceError(400, "At least one designation is required.")
    payload = json.dumps(clean)
    repo.upsert(
        "system_settings",
        {"key": "designations", "value": payload, "updated_at": utcnow()},
        "key",
    )
    return clean


class ServiceError(Exception):
    def __init__(self, status: int, detail: str, lockout_count: bool = True):
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.lockout_count = lockout_count

    @property
    def message(self) -> str:
        return self.detail


def _id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:16]}"


PAPER_PDF_SENTINEL = "__uai_question_paper__.pdf"
MAX_PAPER_PDF_BYTES = 10 * 1024 * 1024


def _extract_question_paper_meta(
    qrow: Optional[Dict[str, Any]],
) -> tuple[List[Dict[str, Any]], str, str, str]:
    """Separate starter files from embedded question paper PDF metadata."""
    starter: List[Dict[str, Any]] = []
    paper_mode = "manual"
    pdf_b64 = ""
    pdf_name = ""
    if not qrow:
        return starter, paper_mode, pdf_b64, pdf_name
    for f in qrow.get("files") or []:
        if not isinstance(f, dict):
            continue
        if f.get("is_question_paper") or f.get("file_path") == PAPER_PDF_SENTINEL:
            content = str(f.get("file_content") or "").strip()
            if content:
                paper_mode = "pdf"
                pdf_b64 = content
                pdf_name = str(f.get("original_name") or "").strip()
            continue
        starter.append(f)
    return starter, paper_mode, pdf_b64, pdf_name


def _normalize_question_paper_pdf(raw_b64: str) -> tuple[str, bytes]:
    """Validate and normalize uploaded PDF data URI for safe DB storage & streaming."""
    txt = str(raw_b64 or "").strip()
    if txt.lower().startswith("data:"):
        m = re.match(
            r"^data:application/pdf(?:;[^;,]+)*;base64,([A-Za-z0-9+/=\s]+)$",
            txt,
            re.IGNORECASE,
        )
        if not m:
            raise ServiceError(400, "Question paper PDF must be a valid base64 PDF file.")
        b64_part = re.sub(r"\s+", "", m.group(1))
    else:
        b64_part = re.sub(r"\s+", "", txt)
    try:
        pdf_bytes = base64.b64decode(b64_part, validate=True)
    except Exception:
        raise ServiceError(400, "Corrupted or invalid base64 PDF payload.")
    if len(pdf_bytes) < 16 or not pdf_bytes.lstrip()[:5].startswith(b"%PDF-"):
        raise ServiceError(400, "Uploaded file is not a valid PDF document.")
    if len(pdf_bytes) > MAX_PAPER_PDF_BYTES:
        raise ServiceError(413, "Question paper PDF exceeds the 10 MB maximum size limit.")
    norm_b64 = base64.b64encode(pdf_bytes).decode("ascii")
    return f"data:application/pdf;base64,{norm_b64}", pdf_bytes


def _hydrate_question_set_row(
    qrow: Optional[Dict[str, Any]], include_pdf_b64: bool = True
) -> Dict[str, Any]:
    if not qrow:
        return {}
    out = dict(qrow)
    starter, paper_mode, pdf_b64, pdf_name = _extract_question_paper_meta(qrow)
    letter = (str(out.get("set_code") or "SET_A").split("_")[-1] or "A").upper()
    out["files"] = starter
    out["paper_mode"] = paper_mode
    out["has_pdf"] = bool(paper_mode == "pdf" and pdf_b64)
    out["question_paper_pdf_name"] = pdf_name or (
        f"Question_Paper_Set_{letter}.pdf" if out["has_pdf"] else ""
    )
    if include_pdf_b64:
        out["question_paper_pdf_b64"] = pdf_b64
    return out


def _now() -> datetime:
    return datetime.now(timezone.utc)


def set_codes(n: int) -> List[str]:
    return [
        f"SET_{SET_LETTERS[i]}" for i in range(max(1, min(int(n), len(SET_LETTERS))))
    ]


_NOTIFY_BLOCKED_EVENTS = frozenset(
    {
        "FUNCTION_KEY_ATTEMPT",
        "KEYBOARD_TRAP_BLOCKED",
        "KEYBOARD_TRAP",
        "TAB_SWITCH_ATTEMPT",
        "FOREGROUND_APP_CHANGED",
        "WINDOW_MINIMIZED",
        "MAC_SWITCH_LIMIT_LOCK",
        "WINDOWS_KEY_ATTEMPT",
        "BROWSER_SHORTCUT_BLOCKED",
        "PASTE_BLOCKED",
        "CLIPBOARD_PASTE_BLOCKED",
        "COPY_BLOCKED",
        "DROP_BLOCKED",
        "SELECT_ALL_BLOCKED",
        "CONTEXT_MENU",
        "DEVTOOLS_ATTEMPT",
        "SCREENSHOT_ATTEMPT",
        "SCREENSHOT_ATTEMPT_BLOCKED",
        "TASK_MANAGER_ATTEMPT",
        "PRINT_ATTEMPT",
    }
)


_NOTIFY_BLOCKED_DEFAULTS = {
    "FUNCTION_KEY_ATTEMPT": "Function keys are restricted during the exam.",
    "KEYBOARD_TRAP_BLOCKED": "Restricted system shortcut blocked during the exam.",
    "KEYBOARD_TRAP": "Restricted shortcut blocked during the exam.",
    "CLIPBOARD_PASTE_BLOCKED": "Pasting external content is disabled during the exam.",
}


# =============================================================================
# Telemetry catalogue: (severity, strike points, human label)
# =============================================================================
EVENT_RULES: Dict[str, Tuple[str, int, str]] = {
    # --- browser ---
    "FULLSCREEN_EXIT": ("INFO", 0, "Exited fullscreen (mandatory prompt active)"),
    "TAB_SWITCH": ("HIGH", 2, "Switched tab / minimised window"),
    "WINDOW_BLUR": ("MEDIUM", 1, "Exam window lost focus"),
    "TAB_SWITCH_ATTEMPT": ("INFO", 0, "Blocked browser shortcut"),
    "WINDOWS_KEY_ATTEMPT": ("INFO", 0, "Windows/Meta key pressed"),
    "CONTEXT_MENU": ("LOW", 0, "Right-click context menu blocked"),
    "DEVTOOLS_ATTEMPT": ("HIGH", 2, "Tried to open developer tools"),
    "DEVTOOLS_OPEN": ("CRITICAL", 4, "Developer tools detected open"),
    "DEVTOOLS_OPENED": ("CRITICAL", 4, "Developer tools detected open"),
    "KEYBOARD_INJECTION_BLOCKED": ("INFO", 0, "Keyboard injection suppressed"),
    "KEYBOARD_TRAP": ("INFO", 0, "Blocked key trap"),
    "KEYBOARD_TRAP_BLOCKED": ("INFO", 0, "Blocked system shortcut"),
    "FUNCTION_KEY_ATTEMPT": ("LOW", 0, "Function key attempt blocked"),
    "SHORTCUT_BLOCKED": ("INFO", 0, "Keyboard shortcut blocked"),
    "BROWSER_SHORTCUT_BLOCKED": ("INFO", 0, "Browser shortcut blocked"),
    "REPEATED_RESTRICTED_KEY_ATTEMPTS": (
        "HIGH",
        0,
        "Repeated restricted key / shortcut attempts (invigilator action recommended)",
    ),
    "SELECT_ALL_BLOCKED": ("INFO", 0, "Select all blocked"),
    "PASTE_BLOCKED": ("INFO", 0, "Paste attempt blocked"),
    "CLIPBOARD_PASTE_BLOCKED": ("INFO", 0, "Clipboard paste blocked"),
    "COPY_BLOCKED": ("INFO", 0, "Copy attempt blocked"),
    "DROP_BLOCKED": ("LOW", 0, "Drag-and-drop of external content blocked"),
    "COPY_ATTEMPT": ("LOW", 0, "Copied text from editor"),
    "BULK_INSERT": ("INFO", 0, "Large block of code inserted at once (disabled)"),
    "CLIPBOARD_BURST": ("HIGH", 3, "Large external text burst pasted"),
    "MULTIPLE_MONITORS": ("CRITICAL", 4, "Multiple displays detected (browser)"),
    "MULTI_MONITOR": ("CRITICAL", 4, "Multiple displays detected"),
    "PRINT_ATTEMPT": ("MEDIUM", 1, "Print attempt"),
    "NETWORK_OFFLINE": ("MEDIUM", 1, "Workstation went offline"),
    "NETWORK_ONLINE": ("INFO", 0, "Workstation back online"),
    "SCREEN_RESIZED": ("LOW", 0, "Window resized"),
    "MOUSE_LEFT_WINDOW": ("INFO", 0, "Mouse left exam window"),
    "PAGE_UNLOAD": ("MEDIUM", 1, "Tried to close / reload the exam page"),
    "SUSPICIOUS_TYPING": ("MEDIUM", 1, "Unusual typing pattern"),
    "TAB_SWITCH_RETURN": ("MEDIUM", 1, "Returned after tab switch"),
    "LOCKDOWN_THRESHOLD_EXCEEDED": (
        "CRITICAL",
        5,
        "Maximum proctoring infractions exceeded",
    ),
    # --- real-time webcam & audio proctoring ---
    "NO_FACE": ("HIGH", 2, "No face detected in camera view"),
    "MULTIPLE_FACES": ("CRITICAL", 4, "Multiple faces detected in camera view"),
    "LOOKING_AWAY": ("MEDIUM", 1, "Candidate looking away / head pose deviation"),
    "AUDIO_ANOMALY": ("MEDIUM", 1, "Suspicious voice/audio activity detected"),
    "VOICE_DETECTED": ("MEDIUM", 1, "Human speech detected"),
    "CAMERA_BLOCKED": ("HIGH", 2, "Camera feed blocked or blacked out"),
    "CAMERA_HARDWARE_ABSENT": ("INFO", 0, "No camera hardware attached to workstation"),
    "AUDIO_BLOCKED": ("INFO", 0, "Microphone unavailable or permission denied"),
    "VIRTUAL_CAMERA_DETECTED": ("CRITICAL", 5, "Virtual camera software detected"),
    "VIRTUAL_CAMERA_DRIVER_REGISTERED": ("INFO", 0, "Idle virtual camera driver registered"),
    "VIRTUAL_AUDIO_DETECTED": ("HIGH", 3, "Virtual audio cable / routing detected"),
    "BLUETOOTH_AUDIO_BLOCKED": ("INFO", 0, "Bluetooth / wireless audio disabled during exam"),
    "HOSTS_FILE_TAMPERED": (
        "CRITICAL",
        5,
        "Hosts file / DNS redirection tampering detected",
    ),
    "FACULTY_WARNING": ("HIGH", 0, "Official warning issued by invigilator"),
    "INVIGILATOR_WARNING": ("HIGH", 0, "Official warning from invigilator"),
    # --- OS watchdog agent ---
    "WATCHDOG_AGENT_ONLINE": ("INFO", 0, "Security agent started"),
    "AGENT_HEARTBEAT": ("INFO", 0, "Agent heartbeat"),
    "PRE_EXAM_CLEANUP": ("INFO", 0, "Pre-exam application closed"),
    "BLACKLISTED_PROCESS_KILLED": (
        "INFO",
        0,
        "Prohibited background application terminated",
    ),
    "BLACKLISTED_PROCESS_DETECTED": (
        "CRITICAL",
        3,
        "Prohibited application detected running",
    ),
    "UNAUTHORIZED_WINDOW_CLOSED": ("INFO", 0, "Unauthorized secondary window closed"),
    "UNAUTHORIZED_APP_KILLED": ("INFO", 0, "Unauthorized foreground application closed"),
    "INPUT_MONITORING_REVOKED": ("CRITICAL", 0, "macOS Input Monitoring permission revoked during exam"),
    "EXTENDED_MONITOR_ADDED": ("HIGH", 0, "External display connected during locked session"),
    "EXTENDED_MONITOR_REMOVED": ("INFO", 0, "External display disconnected"),
    "TOUCHPAD_GESTURE_ATTEMPT": (
        "INFO",
        0,
        "Touchpad multi-finger gesture / window switch redirected",
    ),
    "EXPLORER_ACCESS_BLOCKED": ("INFO", 0, "File Explorer window or dialog blocked"),
    "BROWSER_TAMPER_ATTEMPT": ("INFO", 0, "Secondary browser instance closed"),
    "TASKBAR_ACCESS_BLOCKED": ("INFO", 0, "Taskbar or Start menu access redirected"),
    "VIRTUAL_DISPLAY_DETECTED": ("CRITICAL", 10, "Virtual mirroring driver detected"),
    "MULTIPLE_MONITORS_DETECTED": ("CRITICAL", 4, "Multiple displays detected (agent)"),
    "SCREENSHOT_ATTEMPT_BLOCKED": ("HIGH", 2, "Screenshot attempt blocked"),
    "FOREGROUND_APP_CHANGED": ("CRITICAL", 2, "Another application came to the foreground"),
    "MAC_SWITCH_LIMIT_LOCK": (
        "CRITICAL",
        0,
        "Workstation auto-locked on macOS after repeated tab/window switches",
    ),
    "WINDOW_MINIMIZED": (
        "HIGH",
        2,
        "Exam window was minimised (restored by the agent)",
    ),
    "VOLUME_RESTORED": ("LOW", 0, "Volume was lowered or muted (restored to 100%)"),
    "REMOTE_SESSION_DETECTED": ("CRITICAL", 10, "Remote desktop / screen sharing session detected"),
    "VIRTUAL_MACHINE_DETECTED": ("CRITICAL", 5, "Virtual machine detected"),
    "VIRTUAL_MACHINE_BLOCKED": ("CRITICAL", 5, "Virtual machine access blocked"),
    "CLIENT_SPOOFED_EVENT": ("CRITICAL", 4, "Tampered telemetry event name rejected"),
    "USB_STORAGE_CONNECTED": ("HIGH", 2, "USB storage device connected"),
    "AGENT_TERMINATED": ("CRITICAL", 5, "Security agent was terminated"),
    "AGENT_STOPPED_CLEANLY": ("INFO", 0, "Security agent stopped after exam"),
    "AGENT_CAPABILITIES": (
        "INFO",
        0,
        "Security agent enforcement capabilities (macOS/Linux)",
    ),
    "KEYBOARD_HOOK_UNAVAILABLE": (
        "HIGH",
        0,
        "Keyboard lock is not active on this workstation",
    ),
    "KEYBOARD_HOOK_FAILED": ("HIGH", 0, "Keyboard hook failed to install on workstation"),
    "SCREENSHOT_ATTEMPT": ("MEDIUM", 1, "Screenshot shortcut attempted in browser"),
    "BLACKLISTED_WINDOW_DETECTED": ("CRITICAL", 2, "Prohibited application window title detected"),
    "VIRTUAL_DESKTOP_SWITCH_DETECTED": ("HIGH", 2, "Virtual desktop switch detected"),
    "TOUCHPAD_GESTURES_DISABLED": ("INFO", 0, "Multi-finger trackpad gestures disabled"),
    "ACCESSIBILITY_REVOKED": ("CRITICAL", 5, "Workstation Accessibility permission revoked during exam"),
    "WINDOW_BLUR_RETURN": ("INFO", 0, "Returned focus to exam window"),
    "EXTENSION_DETECTED": ("HIGH", 2, "Unauthorized browser extension or injected DOM detected"),
    "AGENT_EVACUATED_CLEANLY": ("INFO", 0, "Security agent evacuated cleanly"),
    "HOSTS_TAMPERING_DETECTED": ("CRITICAL", 5, "Hosts file tampering detected"),
    # --- server-side detections ---
    "AGENT_OFFLINE": ("CRITICAL", 4, "Security agent heartbeat lost"),
    "AGENT_ONLINE": ("INFO", 0, "Security agent connected"),
    "HEARTBEAT_LOST": ("HIGH", 2, "Exam browser disconnected"),
    "HEARTBEAT_RESTORED": ("INFO", 0, "Exam browser reconnected"),
    "CONCURRENT_LOGIN": (
        "CRITICAL",
        5,
        "Login from a second device while session active",
    ),
    "IP_CHANGED": ("HIGH", 2, "Client IP address changed"),
    "DEVICE_MAC_CHANGED": ("HIGH", 2, "Hardware MAC address changed during exam"),
    "FINGERPRINT_CHANGED": ("HIGH", 2, "Browser/device fingerprint changed"),
    "SESSION_RESUMED": ("MEDIUM", 1, "Re-logged in during the exam"),
    "INVALID_ASSISTANT_PASSWORD": ("MEDIUM", 1, "Wrong invigilator password entered"),
    "ACTION_WHILE_LOCKED": ("MEDIUM", 1, "Attempted action while locked"),
    "AUTO_LOCKED": ("CRITICAL", 0, "Auto-locked: violation threshold reached"),
    "FACULTY_LOCK": ("HIGH", 0, "Locked by faculty"),
    "FACULTY_UNLOCK": ("INFO", 0, "Unlocked by faculty"),
    "VIVA_PAUSED": ("INFO", 0, "Paused for viva voce"),
    "VIVA_RESUMED": ("INFO", 0, "Resumed after viva voce"),
    "TIME_EXTENDED": ("INFO", 0, "Time extended"),
    "EXAM_STARTED": ("INFO", 0, "Exam started"),
    "EXAM_SUBMITTED": ("INFO", 0, "Exam submitted"),
    "FORCE_SUBMITTED": ("HIGH", 0, "Force-submitted by faculty"),
    "AUTO_SUBMITTED": ("INFO", 0, "Auto-submitted at deadline"),
    "SESSION_RESET": ("INFO", 0, "Session reset by faculty"),
    "CANDIDATE_UNSUBMITTED": ("INFO", 0, "Unsubmitted by faculty for resume"),
    "MESSAGE_SENT": ("INFO", 0, "Message from invigilator"),
    "IP_MISMATCH_BLOCKED": ("INFO", 0, "Rejected login attempt from different IP"),
    "AGENT_IP_MISMATCH": ("INFO", 0, "Rejected agent request from mismatched IP"),
    "INCIDENT_REPORT": ("INFO", 0, "Faculty incident report recorded"),
    "INCIDENT_NOTE": ("INFO", 0, "Faculty incident note recorded"),
    "IN_PERSON_WORKSTATION_UNLOCKED": ("INFO", 0, "Workstation unlocked in person"),
    "FACULTY_OVERRIDE_VIVA": ("INFO", 0, "Viva authorized via faculty override"),
    "FACULTY_OVERRIDE_SUBMIT": ("INFO", 0, "Submission authorized via faculty override"),
    "FACULTY_OVERRIDE_UNLOCK": ("INFO", 0, "Workstation unlock authorized via faculty override"),
    "SQL_DATABASE_RESET": ("INFO", 0, "Candidate reset SQL workspace database"),
    "EMERGENCY_EVACUATE": ("INFO", 0, "Emergency workstation evacuation ordered"),
    "INVALID_UNLOCK_PASSWORD": ("MEDIUM", 1, "Wrong workstation unlock password entered"),
    "OS_SHUTDOWN_AUTOSUBMIT": ("CRITICAL", 0, "Workstation restart/shutdown detected — examination auto-submitted"),
}
SEVERITY_ORDER = ["INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"]
_EVENT_NAME = re.compile(r"^[A-Z][A-Z0-9_]{2,47}$")
_SERVER_ONLY_EVENTS = frozenset({
    "FACULTY_UNLOCK",
    "FACULTY_LOCK",
    "AUTO_LOCKED",
    "VIVA_PAUSED",
    "VIVA_RESUMED",
    "TIME_EXTENDED",
    "STRIKES_RESET",
    "EXAM_STARTED",
    "EXAM_SUBMITTED",
    "FORCE_SUBMITTED",
    "AUTO_SUBMITTED",
    "SESSION_RESET",
    "CANDIDATE_UNSUBMITTED",
    "AGENT_ONLINE",
    "AGENT_OFFLINE",
    "HEARTBEAT_RESTORED",
    "CONCURRENT_LOGIN",
    "IP_CHANGED",
    "DEVICE_MAC_CHANGED",
    "FINGERPRINT_CHANGED",
    "SESSION_RESUMED",
    "INVALID_ASSISTANT_PASSWORD",
    "INVALID_UNLOCK_PASSWORD",
    "ACTION_WHILE_LOCKED",
    "MESSAGE_SENT",
    "FACULTY_OVERRIDE_VIVA",
    "FACULTY_OVERRIDE_SUBMIT",
    "FACULTY_OVERRIDE_UNLOCK",
    "IN_PERSON_WORKSTATION_UNLOCKED",
    "SQL_DATABASE_RESET",
    "EMERGENCY_EVACUATE",
    "FACULTY_WARNING",
    "INVIGILATOR_WARNING",
    "INCIDENT_REPORT",
    "INCIDENT_NOTE",
    "REPEATED_RESTRICTED_KEY_ATTEMPTS",
    "VIRTUAL_MACHINE_BLOCKED",
    "IP_MISMATCH_BLOCKED",
    "AGENT_IP_MISMATCH",
    "OS_SHUTDOWN_AUTOSUBMIT",
})

# Roll numbers are embedded in batch files (kiosk launcher), SQL identifiers,
# workspace directory names, etc. Keep them to a strict safe charset so they
# can never break out of a quoted batch string or an SQL identifier.
_ROLL_VALID = re.compile(r"^[A-Z0-9._\-@]+$")


def validate_roll(raw: Any) -> str:
    """Normalise and validate a roll number. Raises ValueError on unsafe input."""
    clean = re.sub(r"\s+", "", str(raw or "")).upper()
    if not clean:
        raise ValueError("Roll number is required.")
    if len(clean) > 40:
        raise ValueError("Roll number is too long (max 40 characters).")
    if not _ROLL_VALID.match(clean):
        raise ValueError(
            "Roll number contains unsupported characters. "
            "Allowed: A-Z, 0-9, '.', '_', '-', '@'."
        )
    return clean


# =============================================================================
# Service
# =============================================================================
_REQ_IP_CTX: contextvars.ContextVar[str] = contextvars.ContextVar("_req_ip_ctx", default="")
_REQ_MAC_CTX: contextvars.ContextVar[str] = contextvars.ContextVar("_req_mac_ctx", default="")
_MAC_HEX_RE = re.compile(r"^[0-9a-fA-F]{12}$")


def clean_mac_address(raw: Any) -> str:
    """Normalise a hardware MAC address into AA:BB:CC:DD:EE:FF or return '' if invalid/empty."""
    txt = re.sub(r"[^0-9a-fA-F]", "", str(raw or "").strip())
    if not txt or not _MAC_HEX_RE.match(txt):
        return ""
    if txt.lower() in ("000000000000", "ffffffffffff"):
        return ""
    return ":".join(txt[i:i + 2].upper() for i in range(0, 12, 2))


def record_mac_on_agent_info(agent_info: Dict[str, Any], mac_addr: str, via: str = "heartbeat") -> Tuple[Dict[str, Any], bool, str]:
    """Attach verified MAC address & unique hardware MAC history to candidate agent_info JSON."""
    clean = clean_mac_address(mac_addr)
    if not clean:
        return agent_info, False, ""
    out = dict(agent_info or {})
    prev_mac = clean_mac_address(out.get("mac_address") or "")
    changed = False
    if out.get("mac_address") != clean:
        out["mac_address"] = clean
        changed = True
    hist = list(out.get("mac_history") or []) if isinstance(out.get("mac_history"), list) else []
    now = utcnow()
    if hist and isinstance(hist[-1], dict) and hist[-1].get("mac") == clean:
        hist[-1] = {**hist[-1], "last_seen_at": now, "via": via}
        changed = True
    else:
        hist.append({"mac": clean, "first_seen_at": now, "last_seen_at": now, "via": via})
        if len(hist) > 20:
            hist = hist[-20:]
        changed = True
    out["mac_history"] = hist
    return out, changed, (prev_mac if prev_mac and prev_mac != clean else "")


_WARMUP_PRESERVE_SEVERITY_EVENTS = frozenset({
    "BLACKLISTED_PROCESS_DETECTED",
    "BLACKLISTED_WINDOW_DETECTED",
    "BLACKLISTED_PROCESS_KILLED",
    "VIRTUAL_MACHINE_DETECTED",
    "VIRTUAL_MACHINE_BLOCKED",
    "REMOTE_SESSION_DETECTED",
    "HOSTS_FILE_TAMPERED",
    "HOSTS_TAMPERING_DETECTED",
    "AGENT_TERMINATED",
    "ACCESSIBILITY_REVOKED",
    "INPUT_MONITORING_REVOKED",
    "CONCURRENT_LOGIN",
    "IP_MISMATCH_BLOCKED",
    "AGENT_IP_MISMATCH",
    "OS_SHUTDOWN_AUTOSUBMIT",
})


def _exam_start_grace_seconds() -> int:
    raw = os.environ.get("EXAM_START_ANOMALY_GRACE_SECONDS")
    if raw is not None and str(raw).strip() != "":
        try:
            return max(0, int(str(raw).strip()))
        except ValueError:
            pass
    return max(0, int(EXAM_START_ANOMALY_GRACE_SECONDS))


class ExamService:
    @staticmethod
    def exam_start_grace_seconds() -> int:
        return _exam_start_grace_seconds()

    @classmethod
    def exam_start_grace_remaining(cls, cand: Optional[Dict[str, Any]]) -> Tuple[bool, int]:
        if not cand or str(cand.get("status") or "").upper() != "ACTIVE":
            return False, 0
        grace_s = cls.exam_start_grace_seconds()
        if grace_s <= 0:
            return False, 0
        started_ts = parse_ts(cand.get("start_time"))
        if started_ts is None:
            return True, grace_s
        elapsed = (datetime.now(timezone.utc) - started_ts).total_seconds()
        if elapsed < 0:
            return True, grace_s
        if elapsed < grace_s:
            return True, max(0, int(round(grace_s - elapsed)))
        return False, 0

    def __init__(self):
        self._cache_lock = threading.RLock()
        self._cand_cache: Dict[Tuple[str, str], Tuple[float, Dict[str, Any]]] = {}
        self._slot_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
        self._summary_cache: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
        self._telem_cache: Dict[str, Tuple[float, Dict[str, List[Dict[str, Any]]]]] = {}
        self._ro_paths_cache: Dict[Tuple[str, str], set] = {}
        self._slots_overview_cache: Optional[Tuple[float, List[Dict[str, Any]]]] = None
        self._qsets_cache: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
        self._cand_names_cache: Dict[str, Tuple[float, Dict[str, Tuple[str, str]]]] = {}
        self._pic_cache: Dict[str, Tuple[float, str]] = {}
        self._branding_cache: Optional[Tuple[float, Dict[str, str]]] = None
        self._branding_lock = threading.Lock()
        self._lock_stripes: List[threading.RLock] = [threading.RLock() for _ in range(1024)]
        self._slot_lock_stripes: List[threading.RLock] = [threading.RLock() for _ in range(256)]
        self._eval_lock_stripes: Dict[int, List[Any]] = {}
        self._eval_locks_guard = threading.Lock()
        self._eval_sem: Optional[Any] = None
        self._event_throttle: Dict[Tuple[str, str, str], float] = {}
        self._blocked_notify_throttle: Dict[Tuple[str, str, bool], float] = {}
        self._key_burst_history: Dict[Tuple[str, str], List[Tuple[float, str]]] = {}
        self._key_burst_last_escalated: Dict[Tuple[str, str], float] = {}
        self._throttle_lock = threading.Lock()
        self._slot_audio_grace_until: Dict[str, float] = {}
        self._last_snapshot: Dict[Tuple[str, str, str], Tuple[float, int]] = {}
        self._snapshot_lock = threading.Lock()
        self._ticket_lock = threading.Lock()
        self._launch_tickets: Dict[str, Dict[str, Any]] = {}
        self._bootstrap_tokens: Dict[str, Dict[str, Any]] = {}
        self._deleted_slot_acl: Dict[str, Tuple[float, Dict[str, Any]]] = {}
        self._auto_launch_blocked_warned: Dict[str, str] = {}
        self._view_audit_cache: Dict[Tuple[str, str, str, str], float] = {}

    def _remember_deleted_slot_acl(self, slot: Dict[str, Any]) -> None:
        """Retain minimal slot ownership metadata briefly so deleted-slot WS events pass RBAC."""
        if not slot or not slot.get("id"):
            return
        now = time.time()
        acl = {
            "id": str(slot["id"]),
            "created_by": slot.get("created_by"),
            "faculty_email": slot.get("faculty_email"),
            "assigned_invigilators": list(slot.get("assigned_invigilators") or []),
        }
        with self._cache_lock:
            stale = [k for k, (ts, _) in self._deleted_slot_acl.items() if now - ts > 300.0]
            for k in stale:
                self._deleted_slot_acl.pop(k, None)
            if len(self._deleted_slot_acl) >= 200:
                oldest = next(iter(self._deleted_slot_acl), None)
                if oldest:
                    self._deleted_slot_acl.pop(oldest, None)
            self._deleted_slot_acl[str(slot["id"]).strip()] = (now, acl)

    def get_deleted_slot_acl(self, slot_id: str) -> Optional[Dict[str, Any]]:
        """Return retained ownership metadata for a recently deleted slot if still valid."""
        sid = str(slot_id or "").strip()
        if not sid:
            return None
        now = time.time()
        with self._cache_lock:
            entry = self._deleted_slot_acl.get(sid)
            if not entry:
                return None
            ts, acl = entry
            if now - ts > 300.0:
                self._deleted_slot_acl.pop(sid, None)
                return None
            return dict(acl)

    def invalidate_student_pic_cache(self, rolls: Optional[Any] = None) -> None:
        """Clear cached student avatars so profile photo edits propagate immediately."""
        with self._cache_lock:
            if rolls is None:
                self._pic_cache.clear()
                return
            for r in rolls:
                clean = str(r or "").strip().upper()
                if clean:
                    self._pic_cache.pop(clean, None)

    # ------------------------------------------------------------------ utils
    def trigger_slot_audio_grace(
        self, slot_id: str, duration_s: float = 10.0, broadcast: bool = True
    ) -> None:
        sid = str(slot_id or "").strip()
        if not sid:
            return
        dur = max(4.0, min(20.0, float(duration_s or 10.0)))
        until = time.time() + dur
        should_bcast = False
        with self._throttle_lock:
            prev = float(self._slot_audio_grace_until.get(sid, 0.0) or 0.0)
            if until > prev:
                self._slot_audio_grace_until[sid] = until
                if broadcast and until > prev + 2.0:
                    should_bcast = True
        if should_bcast:
            try:
                hub.broadcast_slot(sid, "audio_grace", duration_ms=int(dur * 1000))
            except Exception:
                pass

    def is_slot_in_audio_grace(self, slot_id: str) -> bool:
        sid = str(slot_id or "").strip()
        if not sid:
            return False
        with self._throttle_lock:
            until = float(self._slot_audio_grace_until.get(sid, 0.0) or 0.0)
        return time.time() < until
    @staticmethod
    def _stripe_idx(key_str: str, size: int) -> int:
        import zlib

        return zlib.crc32(key_str.encode("utf-8")) % size

    def slot_lock_for(self, slot_id: str) -> threading.RLock:
        idx = self._stripe_idx(str(slot_id).strip(), len(self._slot_lock_stripes))
        return self._slot_lock_stripes[idx]

    def lock_for(self, slot_id: str, roll: str) -> threading.RLock:
        key_str = f"{str(slot_id).strip()}|{(roll or '').strip().upper()}"
        return self._lock_stripes[self._stripe_idx(key_str, len(self._lock_stripes))]

    def eval_lock_for(self, slot_id: str, roll: str):
        import asyncio

        loop = asyncio.get_running_loop()
        loop_id = id(loop)
        with self._eval_locks_guard:
            stripes = self._eval_lock_stripes.get(loop_id)
            if stripes is None:
                if len(self._eval_lock_stripes) > 16:
                    self._eval_lock_stripes.clear()
                stripes = [asyncio.Lock() for _ in range(1024)]
                self._eval_lock_stripes[loop_id] = stripes
        key_str = f"{str(slot_id).strip()}|{(roll or '').strip().upper()}"
        return stripes[self._stripe_idx(key_str, len(stripes))]

    def audit(
        self,
        actor: str,
        role: str,
        action: str,
        slot_id: str = "",
        target: str = "",
        details: Optional[Dict] = None,
        ip: str = "",
        mac_address: str = "",
    ) -> None:
        import logging

        logger = logging.getLogger("exam_service")

        try:
            if not ip and details and isinstance(details, dict):
                ip = str(details.get("ip") or details.get("client_ip") or "")
            if not ip:
                ip = _REQ_IP_CTX.get("")
            clean_mac = clean_mac_address(mac_address)
            if not clean_mac and details and isinstance(details, dict):
                clean_mac = clean_mac_address(details.get("mac_address") or details.get("mac") or "")
            if not clean_mac:
                clean_mac = clean_mac_address(_REQ_MAC_CTX.get(""))
            if (not ip or not clean_mac) and slot_id and target and str(role or "").strip().upper() == "STUDENT":
                try:
                    c = self.get_candidate(slot_id, target)
                    if c:
                        if not ip and c.get("last_ip"):
                            ip = c["last_ip"]
                        if not clean_mac:
                            clean_mac = clean_mac_address(
                                c.get("mac_address") or ((c.get("agent_info") or {}).get("mac_address") if isinstance(c.get("agent_info"), dict) else "")
                            )
                except Exception:
                    pass

            audit_entry = {
                "id": _id("a"),
                "actor": actor,
                "actor_role": role,
                "action": action,
                "slot_id": slot_id or "",
                "target": target or "",
                "details": details or {},
                "ip": ip or "",
                "mac_address": clean_mac or "",
                "created_at": utcnow(),
            }

            logger.info(
                f"[AUDIT] Actor: {actor} ({role}), Action: {action}, Slot: {slot_id or 'N/A'}, Target: {target or 'N/A'}, IP: {ip or 'N/A'}, MAC: {clean_mac or 'N/A'}"
            )

            repo.insert("audit_log", audit_entry)
            try:
                hub.publish_faculty(
                    "audit_log",
                    str(slot_id or "").strip(),
                    audit=audit_entry,
                )
            except Exception:
                pass
        except Exception as exc:
            logger.error(
                f"[AUDIT ERROR] Failed to log audit event: {exc}", exc_info=True
            )
            print(f"[AUDIT WARNING] {exc}")

    def audit_view_once(
        self,
        actor: Optional[Dict[str, Any]],
        action: str,
        slot_id: str,
        target: str = "",
        details: Optional[Dict[str, Any]] = None,
        window_s: float = 60.0,
    ) -> None:
        """Record a deduplicated read/view inspection event on a slot's audit trail."""
        if not actor or not slot_id:
            return
        actor_email = str(actor.get("email") or "").strip().lower()
        role = str(actor.get("role") or "").strip().upper()
        if not actor_email:
            return
        key = (actor_email, str(slot_id), str(action), str(target or ""))
        now = time.time()
        with self._cache_lock:
            if len(self._view_audit_cache) > 5000:
                cutoff = now - max(window_s, 120.0)
                self._view_audit_cache = {
                    k: v for k, v in self._view_audit_cache.items() if v >= cutoff
                }
            prev = self._view_audit_cache.get(key)
            if prev is not None and (now - prev) < window_s:
                return
            self._view_audit_cache[key] = now
        self.audit(
            actor_email,
            role,
            action,
            slot_id=str(slot_id),
            target=target or "",
            details=details or {},
        )

    def audit_blocked_slot_change(
        self,
        slot: Dict[str, Any],
        actor: Optional[Dict[str, Any]],
        action_hint: str = "",
        reason: str = "",
    ) -> None:
        """Record any denied/unauthorized slot modification attempt for tamper forensics."""
        if not actor or not slot or not slot.get("id"):
            return
        actor_email = str(actor.get("email") or "").strip().lower()
        role = str(actor.get("role") or "").strip().upper()
        if not actor_email:
            return
        self.audit(
            actor_email,
            role or "UNKNOWN",
            "SLOT_CHANGE_BLOCKED",
            slot_id=str(slot["id"]),
            target=str(slot.get("exam_lab_id") or slot["id"]),
            details={
                "attempted_action": action_hint or "modify_slot",
                "reason": reason or "Access denied: non-owner modification attempt",
                "slot_created_by": slot.get("created_by") or "",
            },
        )

    # ------------------------------------------------------------------ seeding
    def seed(self) -> None:
        # Create super admin without password validation (allow configured password as-is)
        if not repo.select("faculty_users", {"email": SUPER_ADMIN_EMAIL}, limit=1):
            repo.insert(
                "faculty_users",
                {
                    "email": SUPER_ADMIN_EMAIL,
                    "password_hash": hash_password(
                        SUPER_ADMIN_PASSWORD, validate_strength=False
                    ),
                    "full_name": SUPER_ADMIN_NAME,
                    "role": "SUPER_ADMIN",
                    "department": "Computer Science & AI",
                    "is_active": True,
                    "token_version": 1,
                    "created_by": "SYSTEM",
                    "created_at": utcnow(),
                },
            )
            print(f"[SEED] Super-admin {SUPER_ADMIN_EMAIL} created")
        if not SEED_DEMO_DATA:
            return
        if repo.count("academic_subjects") == 0:
            subjects = [
                ("sub-001", "CS301", "Database Management Systems (DBMS) Laboratory"),
                ("sub-002", "CS201", "Data Structures & Algorithms Laboratory"),
                (
                    "sub-003",
                    "CS202",
                    "Object Oriented Programming with Java Laboratory",
                ),
                (
                    "sub-004",
                    "CS302",
                    "Web Technologies & Full-Stack Systems Laboratory",
                ),
                ("sub-005", "CS303", "Operating Systems & Linux Shell Laboratory"),
                (
                    "sub-006",
                    "CS401",
                    "Machine Learning & Artificial Intelligence Laboratory",
                ),
                ("sub-007", "CS204", "Advanced Python Programming Laboratory"),
            ]
            repo.upsert(
                "academic_subjects",
                [
                    {
                        "id": i,
                        "subject_code": c,
                        "subject_name": n,
                        "department": "Computer Science & AI",
                        "created_at": utcnow(),
                    }
                    for i, c, n in subjects
                ],
                "subject_code",
            )
        if not repo.select(
            "academic_students", {"roll_number": "UAI05BT12500"}, limit=1
        ):
            # Demo data: use non-validating password hash
            repo.insert(
                "academic_students",
                {
                    "id": "stu-test-001",
                    "roll_number": "UAI05BT12500",
                    "full_name": "Test Candidate",
                    "year": "3rd Year",
                    "department": "Computer Science & AI",
                    "section": "A",
                    "email": "",
                    "password_hash": hash_password("exam2026", validate_strength=False),
                    "created_at": utcnow(),
                },
            )
        if not repo.select("exam_slots", {"id": "slot-default"}, limit=1):
            now = utcnow()
            repo.insert(
                "exam_slots",
                {
                    "id": "slot-default",
                    "exam_lab_id": "UAIEXAM-2026-CS101",
                    "exam_title": "Demo Lab Examination (Polyglot)",
                    "subject_id": "sub-001",
                    "subject_code": "CS301",
                    "subject_name": "Database Management Systems (DBMS) Laboratory",
                    "faculty_in_charge": SUPER_ADMIN_NAME,
                    "faculty_email": SUPER_ADMIN_EMAIL,
                    "created_by": SUPER_ADMIN_EMAIL,
                    "target_year": "3rd Year",
                    "department": "Computer Science & AI",
                    "room": "Lab 1",
                    "instructions": "Demo slot. Students: UAI05BT12500 / exam2026. Entry password exam2026.",
                    "entry_password": "exam2026",
                    "viva_password": "viva2026",
                    "viva_end_password": "vivaend2026",
                    "finish_password": "finish2026",
                    "duration_mins": 180,
                    "num_sets": 4,
                    "allowed_languages": [],
                    "sql_dialect": "mysql",
                    "require_agent": REQUIRE_AGENT_DEFAULT,
                    "auto_lock": True,
                    "max_violations": 15,
                    "allow_file_create": True,
                    "late_entry_mins": 0,
                    "status": "LAUNCHED",
                    "created_at": now,
                    "launched_at": now,
                    "updated_at": now,
                },
            )
            for code in set_codes(4):
                tpl = DEMO_SETS[code]
                self._write_question_set(
                    "slot-default",
                    code,
                    tpl["title"],
                    tpl["description"],
                    tpl["files"],
                    tpl["test_cases"],
                )
            # Demo data: use non-validating password hash
            repo.insert(
                "candidates",
                self._new_candidate_row(
                    "slot-default",
                    "UAI05BT12500",
                    "Test Candidate",
                    hash_password("exam2026", validate_strength=False),
                    "SET_A",
                ),
            )
            print(
                "[SEED] Demo slot UAIEXAM-2026-CS101 created (student UAI05BT12500 / exam2026)"
            )

    # ------------------------------------------------------------------ slots
    def list_slots(self, user: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        now_ts = time.time()
        with self._cache_lock:
            cached_all = self._slots_overview_cache
        if cached_all and (now_ts - cached_all[0]) < 4.0:
            rows = [dict(r) for r in cached_all[1]]
        else:
            rows = repo.select("v_slot_overview", order=[("created_at", True)])
            with self._cache_lock:
                self._slots_overview_cache = (time.time(), [dict(r) for r in rows])
        user_email = str(user.get("email") or "").strip().lower() if user else ""
        user_role = str(user.get("role") or "").strip() if user else ""

        out = []
        for r in rows:
            self._strip_slot_secrets_none(r)
            r.pop("entry_password", None)
            r.pop("viva_password", None)
            r.pop("viva_end_password", None)
            r.pop("finish_password", None)

            if not user or user_role in ("SUPER_ADMIN", "EXAM_DEPT"):
                out.append(r)
                continue

            created_by = str(r.get("created_by") or "").strip().lower()
            fac_email = str(r.get("faculty_email") or "").strip().lower()
            invigs = [
                str(x).strip().lower() for x in (r.get("assigned_invigilators") or [])
            ]

            if user_role == "FACULTY":
                # Faculty sees exams they created, manage, or are assigned to
                if user_email in (created_by, fac_email) or user_email in invigs:
                    out.append(r)
            elif user_role == "INVIGILATOR":
                # Invigilators see exams where they are designated proctors/invigilators
                if user_email in invigs:
                    out.append(r)
            else:
                out.append(r)
        return out

    @staticmethod
    def _strip_slot_secrets_none(r):
        if r.get("allowed_languages") is None:
            r["allowed_languages"] = []
        if r.get("assigned_invigilators") is None:
            r["assigned_invigilators"] = []

    def get_slot(self, ident: str, use_cache: bool = False) -> Optional[Dict[str, Any]]:
        ident = (ident or "").strip()
        if not ident:
            return None
        if use_cache:
            with self._cache_lock:
                c = self._slot_cache.get(ident)
                if c and time.time() - c[0] < 3:
                    return dict(c[1])
        if ident.startswith("slot-"):
            rows = repo.select("exam_slots", {"id": ident}, limit=1)
            if not rows:
                rows = repo.select("exam_slots", {"exam_lab_id": ident.upper()}, limit=1)
        else:
            rows = repo.select("exam_slots", {"exam_lab_id": ident.upper()}, limit=1)
            if not rows:
                rows = repo.select("exam_slots", {"id": ident}, limit=1)
        slot = rows[0] if rows else None
        if slot:
            with self._cache_lock:
                if len(self._slot_cache) > 2000:
                    self._slot_cache.clear()
                self._slot_cache[slot["id"]] = (time.time(), dict(slot))
                self._slot_cache[ident] = (time.time(), dict(slot))
        return slot

    def require_slot(self, ident: str) -> Dict[str, Any]:
        slot = self.get_slot(ident)
        if not slot:
            raise ServiceError(404, "Exam slot not found.")
        return slot

    def _invalidate_slot(self, slot: Dict[str, Any]) -> None:
        sid = str(slot.get("id") or "").strip()
        with self._cache_lock:
            self._slots_overview_cache = None
            for k in (slot.get("id"), slot.get("exam_lab_id")):
                self._slot_cache.pop(k, None)
            if sid:
                self._summary_cache.pop(sid, None)
                self._telem_cache.pop(sid, None)
                self._qsets_cache.pop(sid, None)
                self._cand_names_cache.pop(sid, None)
                for ck in [k for k in self._cand_cache if k[0] == sid]:
                    self._cand_cache.pop(ck, None)
                for rk in [k for k in self._ro_paths_cache if k[0] == sid]:
                    self._ro_paths_cache.pop(rk, None)

    @staticmethod
    def _clean_slot_input(data: Dict[str, Any]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        str_fields = [
            "exam_title",
            "subject_id",
            "subject_code",
            "subject_name",
            "faculty_in_charge",
            "faculty_email",
            "target_year",
            "department",
            "room",
            "instructions",
            "entry_password",
            "viva_password",
            "viva_end_password",
            "finish_password",
            "sql_dialect",
        ]
        for f in str_fields:
            if f in data and data[f] is not None:
                out[f] = str(data[f]).strip()
        for f, lo, hi in (
            ("duration_mins", 5, 1440),
            ("num_sets", 1, 8),
            ("max_violations", 1, 1000),
            ("late_entry_mins", 0, 1440),
        ):
            if f in data and data[f] is not None:
                try:
                    out[f] = max(lo, min(hi, int(data[f])))
                except (TypeError, ValueError):
                    raise ServiceError(400, f"Invalid value for {f}")
        for f in (
            "require_agent",
            "block_vm",
            "auto_lock",
            "enable_camera_proctoring",
            "audio_proctoring",
            "allow_file_create",
            "allow_code_completion",
            "allow_viva_pause",
            "shuffle_questions",
            "shuffle_options",
            "negative_marking",
        ):
            if f in data and data[f] is not None:
                out[f] = bool(data[f])
        if "exam_type" in data and data["exam_type"] is not None:
            et = str(data["exam_type"]).strip().upper()
            out["exam_type"] = "MCQ" if et == "MCQ" else "LAB"
        if out.get("exam_type") == "MCQ":
            out["allow_viva_pause"] = False
        if "negative_factor" in data and data["negative_factor"] is not None:
            try:
                out["negative_factor"] = max(
                    0.0, min(1.0, float(data["negative_factor"]))
                )
            except (TypeError, ValueError):
                out["negative_factor"] = 0.25
        if "allowed_languages" in data and data["allowed_languages"] is not None:
            langs = [
                str(lang_item).strip().lower()
                for lang_item in data["allowed_languages"]
                if str(lang_item).strip().lower() in LANGUAGES
            ]
            out["allowed_languages"] = langs
        if (
            "assigned_invigilators" in data
            and data["assigned_invigilators"] is not None
        ):
            out["assigned_invigilators"] = [
                str(x).strip().lower()
                for x in data["assigned_invigilators"]
                if str(x).strip()
            ]
        if "scheduled_start" in data:
            ts = (
                parse_ts(data.get("scheduled_start"))
                if data.get("scheduled_start")
                else None
            )
            out["scheduled_start"] = ts.isoformat() if ts else None
        if "sql_dialect" in out:
            dialect_val = str(out.get("sql_dialect") or "").strip().lower()
            if not dialect_val:
                del out["sql_dialect"]
            elif dialect_val not in ("mysql", "postgresql", "sqlite"):
                raise ServiceError(400, "sql_dialect must be mysql, postgresql or sqlite")
            else:
                out["sql_dialect"] = dialect_val
        return out

    def _assert_actor_slot_access(
        self,
        slot: Dict[str, Any],
        actor: Optional[Dict[str, Any]],
        require_owner: bool = False,
        action_hint: str = "",
    ) -> None:
        """
        Enforce strict 4-role access control and cross-admin read-only oversight.

        Access Rules:
        - Strictly 4 roles: SUPER_ADMIN, EXAM_DEPT, FACULTY, INVIGILATOR.
        - Slot creator (created_by / faculty_email) has full owner control.
        - Another SUPER_ADMIN or EXAM_DEPT has full read-only oversight across slots,
          while blocked from owner-only mutations (403 + SLOT_CHANGE_BLOCKED logged).
        - FACULTY listed in assigned_invigilators may monitor (non-owner); otherwise denied.
        - INVIGILATOR may monitor only slots where listed in assigned_invigilators.
        """
        if not actor:
            return
        role = str(actor.get("role") or "").strip().upper()
        if role == "SERVER":
            return

        actor_email = str(actor.get("email") or "").strip().lower()
        created_by = str(slot.get("created_by") or "").strip().lower()
        invigs = [
            str(x).strip().lower()
            for x in (slot.get("assigned_invigilators") or [])
        ]

        if role in ("SUPER_ADMIN", "EXAM_DEPT"):
            if not require_owner or self.is_slot_owner(slot, actor):
                return
            msg = (
                f"Only the slot creator ({slot.get('created_by') or 'owner'}) can alter this exam slot. "
                "Other administrators and Exam Dept have view-only oversight."
            )
            self.audit_blocked_slot_change(slot, actor, action_hint=action_hint, reason=msg)
            raise ServiceError(403, msg)

        if role == "FACULTY":
            if self.is_slot_owner(slot, actor):
                return
            if not require_owner and actor_email in invigs:
                return
            msg = (
                f"Faculty can only modify slots they created or are assigned to. "
                f"This slot belongs to {created_by or 'another faculty'}."
            )
            if actor_email in invigs:
                self.audit_blocked_slot_change(slot, actor, action_hint=action_hint, reason=msg)
            raise ServiceError(403, msg)

        if role == "INVIGILATOR":
            if require_owner:
                msg = "Invigilators cannot alter exam configuration or administrative settings."
                if actor_email in invigs:
                    self.audit_blocked_slot_change(slot, actor, action_hint=action_hint, reason=msg)
                raise ServiceError(403, msg)
            if actor_email not in invigs:
                raise ServiceError(
                    403,
                    "Invigilators can only access slots where they are listed in assigned_invigilators.",
                )
            return

        raise ServiceError(403, "Insufficient permissions for this exam slot.")

    def create_slot(
        self, data: Dict[str, Any], actor: Dict[str, Any]
    ) -> Dict[str, Any]:
        if actor and actor.get("role") not in ("FACULTY", "EXAM_DEPT", "SUPER_ADMIN"):
            raise ServiceError(403, "Invigilators cannot create exam slots.")
        lab_id = re.sub(
            r"[^A-Z0-9\-_]", "", str(data.get("exam_lab_id", "")).strip().upper()
        )
        if not lab_id:
            raise ServiceError(400, "Exam Lab ID is required.")
        if len(lab_id) < 2:
            raise ServiceError(400, "Exam Lab ID must be at least 2 characters.")
        if repo.select("exam_slots", {"exam_lab_id": lab_id}, limit=1):
            raise ServiceError(
                409, f"Exam Lab ID {lab_id} already exists. Choose a different ID."
            )
        clean = self._clean_slot_input(data)
        if not clean.get("exam_title"):
            raise ServiceError(400, "Exam title is required.")
        if not clean.get("faculty_in_charge"):
            raise ServiceError(400, "Faculty in charge is required.")
        is_mcq = clean.get("exam_type") == "MCQ"
        allow_viva = bool(clean.get("allow_viva_pause", True)) and not is_mcq
        clean["allow_viva_pause"] = allow_viva
        if not allow_viva:
            import secrets as _sec

            clean["viva_password"] = (
                clean.get("viva_password") or f"NO_VIVA_{_sec.token_hex(4).upper()}"
            )
            clean["viva_end_password"] = clean.get("viva_end_password") or ""

        if allow_viva:
            for f in ("entry_password", "viva_password", "finish_password"):
                if len(clean.get(f, "")) < 4:
                    raise ServiceError(
                        400,
                        f"{f.replace('_', ' ').title()} must be at least 4 characters.",
                    )
            v_end = str(clean.get("viva_end_password") or "").strip()
            if v_end:
                if len(v_end) < 4:
                    raise ServiceError(
                        400,
                        "Viva End Password must be at least 4 characters.",
                    )
                clean["viva_end_password"] = v_end
                if (
                    len(
                        {
                            clean["entry_password"],
                            clean["viva_password"],
                            clean["viva_end_password"],
                            clean["finish_password"],
                        }
                    )
                    < 4
                ):
                    raise ServiceError(
                        400,
                        "Entry, Viva Start, Viva End and Finish passwords must all be different.",
                    )
            else:
                clean["viva_end_password"] = ""
            if (
                len(
                    {
                        clean["entry_password"],
                        clean["viva_password"],
                        clean["finish_password"],
                    }
                )
                < 3
            ):
                raise ServiceError(
                    400, "Entry, viva and finish passwords must all be different."
                )
        else:
            for f in ("entry_password", "finish_password"):
                if len(clean.get(f, "")) < 4:
                    raise ServiceError(
                        400,
                        f"{f.replace('_', ' ').title()} must be at least 4 characters.",
                    )
            if clean["entry_password"] == clean["finish_password"]:
                raise ServiceError(400, "Entry and finish passwords must be different.")

        if clean.get("subject_id") and not clean.get("subject_name"):
            subj = repo.select(
                "academic_subjects", {"id": clean["subject_id"]}, limit=1
            )
            if subj:
                clean["subject_name"] = subj[0]["subject_name"]
                clean["subject_code"] = subj[0]["subject_code"]
        now = utcnow()
        slot_id = _id("slot")
        row = {
            "id": slot_id,
            "exam_lab_id": lab_id,
            "status": "DRAFT",
            "created_by": actor["email"],
            "created_at": now,
            "updated_at": now,
            "duration_mins": 180,
            "num_sets": 4,
            "allowed_languages": [],
            "sql_dialect": "mysql",
            "require_agent": REQUIRE_AGENT_DEFAULT,
            "block_vm": True,
            "auto_lock": True,
            "max_violations": 10,
            "enable_camera_proctoring": True,
            "audio_proctoring": False,
            "allow_file_create": True,
            "allow_code_completion": True,
            "assigned_invigilators": [],
            "late_entry_mins": 0,
            "exam_type": "MCQ" if is_mcq else "LAB",
            "allow_viva_pause": allow_viva,
            "shuffle_questions": True,
            "shuffle_options": True,
            "negative_marking": False,
            "negative_factor": 0.25,
        }
        row.update(clean)
        repo.insert("exam_slots", row)
        for code in set_codes(row["num_sets"]):
            if row.get("exam_type") == "MCQ":
                self._write_template_mcq_set(slot_id, code)
            else:
                self._write_template_set(slot_id, code)
        enrolled = 0
        if (data.get("auto_enroll", False) or data.get("rolls")) and row.get(
            "target_year"
        ):
            explicit_dept = str(
                data.get("enroll_department")
                or data.get("auto_enroll_department")
                or ""
            ).strip()
            enroll_dept = (
                explicit_dept
                if (explicit_dept and explicit_dept.upper() != "ALL")
                else None
            )
            enrolled = self.enroll_from_directory(
                slot_id,
                row["target_year"],
                actor,
                department=enroll_dept,
                quiet=True,
                rolls=data.get("rolls"),
            )
        self.audit(
            actor["email"],
            actor["role"],
            "SLOT_CREATED",
            slot_id,
            lab_id,
            {"enrolled": enrolled},
        )
        with self._cache_lock:
            self._slots_overview_cache = None
        hub.publish_faculty("slot_changed", slot_id)
        slot = self.require_slot(slot_id)
        slot["enrolled"] = enrolled
        return slot

    def clone_slot(
        self,
        slot_id: str,
        new_lab_id: str,
        actor: Dict[str, Any],
        entry_password: Optional[str] = None,
    ) -> Dict[str, Any]:
        if actor and actor.get("role") not in ("FACULTY", "EXAM_DEPT", "SUPER_ADMIN"):
            raise ServiceError(403, "Invigilators cannot clone exam slots.")
        src = self.require_slot(slot_id)
        self._assert_actor_slot_access(src, actor, require_owner=True, action_hint="clone_slot")
        data = {
            k: src.get(k)
            for k in (
                "exam_title",
                "subject_id",
                "subject_code",
                "subject_name",
                "faculty_in_charge",
                "faculty_email",
                "target_year",
                "department",
                "room",
                "instructions",
                "entry_password",
                "viva_password",
                "finish_password",
                "duration_mins",
                "num_sets",
                "allowed_languages",
                "sql_dialect",
                "require_agent",
                "block_vm",
                "auto_lock",
                "max_violations",
                "enable_camera_proctoring",
                "audio_proctoring",
                "allow_file_create",
                "allow_code_completion",
                "assigned_invigilators",
                "late_entry_mins",
                "exam_type",
                "allow_viva_pause",
                "shuffle_questions",
                "shuffle_options",
                "negative_marking",
                "negative_factor",
            )
        }
        data["exam_lab_id"] = new_lab_id
        data["auto_enroll"] = False
        import secrets as _sec

        if entry_password:
            data["entry_password"] = entry_password
        else:
            # Generate fresh distinct passwords to prevent unintended cross-slot access or past credential reuse
            data["entry_password"] = f"E{_sec.token_hex(3).upper()}"
        data["viva_password"] = f"V{_sec.token_hex(3).upper()}"
        data["viva_end_password"] = f"VE{_sec.token_hex(3).upper()}"
        data["finish_password"] = f"F{_sec.token_hex(3).upper()}"
        new_slot = self.create_slot(data, actor)
        for qs in repo.select("question_sets", {"slot_id": src["id"]}):
            self._write_question_set(
                new_slot["id"],
                qs["set_code"],
                qs["title"],
                qs["description"],
                qs["files"],
                qs["test_cases"],
                qs.get("questions"),
                existing_files=qs.get("files") or [],
            )
        with self._cache_lock:
            self._slots_overview_cache = None
            self._qsets_cache.pop(new_slot["id"], None)
        return new_slot

    def update_slot(
        self, slot_id: str, data: Dict[str, Any], actor: Dict[str, Any]
    ) -> Dict[str, Any]:
        if actor and actor.get("role") not in ("FACULTY", "EXAM_DEPT", "SUPER_ADMIN"):
            raise ServiceError(403, "Invigilators cannot modify exam configuration.")
        slot = self.require_slot(slot_id)

        # CRITICAL-002 FIX: Enforce access control before allowing modifications
        self._assert_actor_slot_access(slot, actor, require_owner=True)

        clean = self._clean_slot_input(data)
        with self.slot_lock_for(slot["id"]):
            slot = self.require_slot(slot["id"])
            self._assert_actor_slot_access(slot, actor, require_owner=True)
            is_mcq = clean.get("exam_type", slot.get("exam_type")) == "MCQ"
            allow_viva = (
                bool(clean.get("allow_viva_pause", slot.get("allow_viva_pause", True)))
                and not is_mcq
            )
            clean["allow_viva_pause"] = allow_viva
            if slot["status"] == "LAUNCHED":
                # Only operational fields may change during a live exam.
                allowed = {
                    "faculty_in_charge",
                    "room",
                    "instructions",
                    "max_violations",
                    "auto_lock",
                    "enable_camera_proctoring",
                    "audio_proctoring",
                    "require_agent",
                    "block_vm",
                    "late_entry_mins",
                    "allow_code_completion",
                    "assigned_invigilators",
                }
                def _field_differs(k: str) -> bool:
                    if k == "scheduled_start":
                        return parse_ts(clean[k]) != parse_ts(slot.get(k))
                    return clean[k] != slot.get(k)
                blocked = [k for k in clean if k not in allowed and _field_differs(k)]
                if blocked:
                    raise ServiceError(
                        409,
                        f"Exam is LIVE — these fields are locked: {', '.join(blocked)}. Use 'Extend time' for duration changes.",
                    )
            if slot["status"] == "COMPLETED":
                raise ServiceError(409, "Completed exams cannot be edited.")
            if allow_viva:
                for f in ("entry_password", "viva_password", "finish_password"):
                    if f in clean and len(clean[f]) < 4:
                        raise ServiceError(400, f"{f} must be at least 4 characters.")
                merged_end = str(
                    clean.get("viva_end_password")
                    if "viva_end_password" in clean
                    else (slot.get("viva_end_password") or "")
                ).strip()
                if "viva_end_password" in clean and clean["viva_end_password"]:
                    if len(clean["viva_end_password"]) < 4:
                        raise ServiceError(400, "viva_end_password must be at least 4 characters.")
                merged_pw = {
                    "entry_password": clean.get(
                        "entry_password", slot.get("entry_password")
                    ),
                    "viva_password": clean.get("viva_password", slot.get("viva_password")),
                    "finish_password": clean.get(
                        "finish_password", slot.get("finish_password")
                    ),
                }
                if len(set(merged_pw.values())) < 3:
                    raise ServiceError(
                        400, "Entry, viva and finish passwords must all be different."
                    )
                if str(merged_pw["viva_password"] or "").startswith("NO_VIVA_"):
                    raise ServiceError(
                        400, "Please provide a valid Viva Start password when enabling Viva Voce pause."
                    )
                if merged_end and len(set(merged_pw.values()) | {merged_end}) < 4:
                    raise ServiceError(
                        400, "Entry, Viva Start, Viva End and Finish passwords must all be different."
                    )
            else:
                for f in ("entry_password", "finish_password"):
                    if f in clean and len(clean[f]) < 4:
                        raise ServiceError(400, f"{f} must be at least 4 characters.")
                e_pw = clean.get("entry_password", slot.get("entry_password"))
                f_pw = clean.get("finish_password", slot.get("finish_password"))
                if e_pw and f_pw and e_pw == f_pw:
                    raise ServiceError(400, "Entry and finish passwords must be different.")
            clean["updated_at"] = utcnow()
            old_sets = slot["num_sets"]
            old_exam_type = slot.get("exam_type", "LAB")
            new_exam_type = clean.get("exam_type", old_exam_type)
            repo.update("exam_slots", clean, {"id": slot["id"]})
            self._invalidate_slot(slot)
            new_sets = clean.get("num_sets", old_sets)
            if new_sets != old_sets:
                existing = {
                    q["set_code"]
                    for q in repo.select(
                        "question_sets", {"slot_id": slot["id"]}, columns="set_code"
                    )
                }
                exam_type = new_exam_type
                for code in set_codes(new_sets):
                    if code not in existing:
                        if exam_type == "MCQ":
                            self._write_template_mcq_set(slot["id"], code)
                        else:
                            self._write_template_set(slot["id"], code)
                for code in existing - set(set_codes(new_sets)):
                    repo.delete("question_sets", {"slot_id": slot["id"], "set_code": code})
                self.shuffle_sets(slot["id"], actor, mode="round_robin", quiet=True)
            elif new_exam_type != old_exam_type:
                # Exam type transitioned between LAB and MCQ in DRAFT
                for code in set_codes(new_sets):
                    existing_qs = repo.select(
                        "question_sets", {"id": f"{slot['id']}:{code}"}, limit=1
                    )
                    qs = existing_qs[0] if existing_qs else {}
                    if new_exam_type == "MCQ" and not qs.get("questions"):
                        self._write_template_mcq_set(slot["id"], code)
                    elif new_exam_type == "LAB" and not qs.get("files"):
                        self._write_template_set(slot["id"], code)
            self.audit(
            actor["email"],
            actor["role"],
            "SLOT_UPDATED",
            slot["id"],
            slot["exam_lab_id"],
            {"fields": list(clean.keys())},
        )
        hub.publish_faculty("slot_changed", slot["id"])
        updated_slot = self.require_slot(slot["id"])
        if updated_slot.get("status") == "LAUNCHED":
            hub.broadcast_slot(
                slot["id"],
                "slot_updated",
                slot={
                    "allow_code_completion": bool(
                        updated_slot.get("allow_code_completion", True)
                    ),
                    "instructions": updated_slot.get("instructions", ""),
                    "room": updated_slot.get("room", ""),
                    "max_violations": updated_slot.get("max_violations", 10),
                    "auto_lock": bool(updated_slot.get("auto_lock", True)),
                    "enable_camera_proctoring": bool(updated_slot.get("enable_camera_proctoring", True)),
                    "audio_proctoring": bool(updated_slot.get("audio_proctoring", False)),
                    "require_agent": bool(updated_slot.get("require_agent", False)),
                    "block_vm": bool(updated_slot.get("block_vm", True)),
                    "faculty_in_charge": updated_slot.get("faculty_in_charge", ""),
                },
            )
        return updated_slot

    def launch_slot(self, slot_id: str, actor: Dict[str, Any]) -> Dict[str, Any]:
        if actor and actor.get("role") not in ("FACULTY", "EXAM_DEPT", "SUPER_ADMIN"):
            raise ServiceError(403, "Invigilators cannot launch exam slots.")
        slot = self.require_slot(slot_id)
        with self.slot_lock_for(slot["id"]):
            slot = self.require_slot(slot["id"])
            self._assert_actor_slot_access(slot, actor, require_owner=True)
            if slot["status"] == "LAUNCHED":
                return slot
            if slot["status"] == "COMPLETED":
                raise ServiceError(409, "This exam is completed. Clone it to run again.")
            if repo.count("candidates", {"slot_id": slot["id"]}) == 0:
                raise ServiceError(
                    409, "No candidates enrolled. Enroll students before launching."
                )
            sets = repo.select("question_sets", {"slot_id": slot["id"]})
            if slot.get("exam_type") == "MCQ":
                empty = [
                    q["set_code"]
                    for q in sets
                    if not (q.get("questions") or [])
                ]
                if empty:
                    raise ServiceError(409, f"MCQ questions missing for: {', '.join(empty)}")
            else:
                empty = [
                    q["set_code"]
                    for q in sets
                    if not (q.get("description") or "").strip() and not q.get("files")
                ]
                if empty:
                    raise ServiceError(409, f"Question paper missing for: {', '.join(empty)}")
            now = utcnow()
            is_auto = bool(actor and actor.get("_auto_scheduled"))
            upd_fields: Dict[str, Any] = {"status": "LAUNCHED", "launched_at": now, "updated_at": now}
            early_override = False
            if not is_auto and slot.get("scheduled_start"):
                sched_dt = parse_ts(slot.get("scheduled_start"))
                if sched_dt is not None and _now() < sched_dt:
                    upd_fields["scheduled_start"] = None
                    early_override = True
            repo.update(
                "exam_slots",
                upd_fields,
                {"id": slot["id"]},
            )
            self._invalidate_slot(slot)
        self.audit(
            actor["email"],
            actor["role"],
            "SLOT_LAUNCHED",
            slot["id"],
            slot["exam_lab_id"],
            details=(
                {"auto_scheduled": True, "scheduled_start": slot.get("scheduled_start") or now}
                if is_auto
                else ({"manual_early_launch": True, "cleared_scheduled_start": slot.get("scheduled_start")} if early_override else None)
            ),
        )
        hub.publish_faculty(
            "slot_changed",
            slot["id"],
            status="LAUNCHED",
            auto_launched=is_auto,
        )
        return self.require_slot(slot["id"])

    def process_scheduled_auto_launches(self) -> List[str]:
        """Automatically launch DRAFT slots whose scheduled_start timestamp has arrived."""
        import logging

        logger = logging.getLogger("exam_service")
        drafts = repo.select("exam_slots", {"status": "DRAFT"})
        if not drafts:
            return []
        now_dt = _now()
        launched_ids: List[str] = []
        for slot in drafts:
            raw_sched = slot.get("scheduled_start")
            if not raw_sched:
                continue
            sched_dt = parse_ts(raw_sched)
            if sched_dt is None or now_dt < sched_dt:
                continue
            sid = slot["id"]
            stamp = f"{slot.get('updated_at') or ''}:{raw_sched}"
            owner_email = str(slot.get("created_by") or slot.get("faculty_email") or "system-scheduler").strip().lower()
            try:
                self.launch_slot(
                    sid,
                    actor={"email": owner_email, "role": "SUPER_ADMIN", "_auto_scheduled": True},
                )
                self._auto_launch_blocked_warned.pop(sid, None)
                launched_ids.append(sid)
                logger.info(
                    f"[AUTO-LAUNCH] Slot {slot.get('exam_lab_id')} ({sid}) launched automatically at scheduled_start={raw_sched}"
                )
            except ServiceError as exc:
                if self._auto_launch_blocked_warned.get(sid) != stamp:
                    self._auto_launch_blocked_warned[sid] = stamp
                    self.audit(
                        owner_email,
                        "SYSTEM",
                        "SLOT_AUTO_LAUNCH_BLOCKED",
                        sid,
                        slot.get("exam_lab_id") or sid,
                        details={"reason": exc.detail, "scheduled_start": raw_sched},
                    )
                    hub.publish_faculty("slot_changed", sid, auto_launch_blocked=exc.detail)
        return launched_ids

    def complete_slot(self, slot_id: str, actor: Dict[str, Any]) -> Dict[str, Any]:
        if actor and actor.get("role") not in ("FACULTY", "EXAM_DEPT", "SUPER_ADMIN"):
            raise ServiceError(403, "Invigilators cannot conclude exam slots.")
        slot = self.require_slot(slot_id)
        with self.slot_lock_for(slot["id"]):
            slot = self.require_slot(slot["id"])
            self._assert_actor_slot_access(slot, actor, require_owner=True)
            if slot["status"] == "COMPLETED":
                return {"slot": slot, "sealed": 0}
            now = utcnow()
            # Transition slot to COMPLETED immediately BEFORE sealing candidates so new logins/starts/saves are blocked mid-seal
            repo.update(
                "exam_slots",
                {"status": "COMPLETED", "completed_at": now, "updated_at": now},
                {"id": slot["id"]},
            )
            slot["status"] = "COMPLETED"
            slot["completed_at"] = now
            self._invalidate_slot(slot)
            sealed = 0
            failures = []
            to_seal = []
            # Fetch all candidate rolls who have saved drafts (chunked beyond 10k rows)
            drafts_rolls: Set[str] = set()
            draft_offset = 0
            while True:
                batch = repo.select(
                    "code_drafts",
                    {"slot_id": slot["id"]},
                    columns="roll_number",
                    limit=5000,
                    offset=draft_offset,
                )
                if not batch:
                    break
                for d in batch:
                    drafts_rolls.add(d["roll_number"])
                if len(batch) < 5000:
                    break
                draft_offset += 5000
            cand_offset = 0
            while True:
                cand_batch = repo.select(
                    "candidates",
                    {"slot_id": slot["id"]},
                    limit=5000,
                    offset=cand_offset,
                )
                if not cand_batch:
                    break
                for cand in cand_batch:
                    if cand["status"] == "SUBMITTED":
                        continue
                    if (
                        cand["status"] == "REGISTERED"
                        and cand["roll_number"] not in drafts_rolls
                    ):
                        continue  # never started → nothing to seal (shown as ABSENT)
                    to_seal.append(cand)
                if len(cand_batch) < 5000:
                    break
                cand_offset += 5000
            if to_seal:
                import concurrent.futures

                with concurrent.futures.ThreadPoolExecutor(
                    max_workers=min(16, len(to_seal))
                ) as pool:
                    futs = {
                        pool.submit(
                            self.seal_submission,
                            slot,
                            c,
                            mode="SLOT_COMPLETED",
                            submitted_by=actor["email"],
                        ): c["roll_number"]
                        for c in to_seal
                    }
                    for fut in concurrent.futures.as_completed(futs):
                        rn = futs[fut]
                        try:
                            fut.result()
                            sealed += 1
                        except Exception as exc:
                            failures.append(f"{rn}: {exc}")
            self._invalidate_slot(slot)
        self.trigger_slot_audio_grace(slot["id"], 12.0)
        hub.broadcast_slot(
            slot["id"],
            "exam_completed",
            message="The examination has been concluded by the faculty.",
        )
        self.audit(
            actor["email"],
            actor["role"],
            "SLOT_COMPLETED",
            slot["id"],
            slot["exam_lab_id"],
            {"sealed": sealed, "failures": failures},
        )
        hub.publish_faculty("slot_changed", slot["id"], status="COMPLETED")
        return {
            "slot": self.require_slot(slot["id"]),
            "sealed": sealed,
            "failures": failures,
        }

    def reopen_slot(self, slot_id: str, actor: Dict[str, Any]) -> Dict[str, Any]:
        if actor and actor.get("role") not in ("FACULTY", "EXAM_DEPT", "SUPER_ADMIN"):
            raise ServiceError(403, "Invigilators cannot reopen exam slots.")
        slot = self.require_slot(slot_id)
        with self.slot_lock_for(slot["id"]):
            slot = self.require_slot(slot["id"])
            self._assert_actor_slot_access(slot, actor, require_owner=True)
            if slot["status"] != "COMPLETED":
                raise ServiceError(409, "Only completed exams can be re-opened.")
            repo.update(
                "exam_slots",
                {
                    "status": "LAUNCHED",
                    "completed_at": None,
                    "marks_published": False,
                    "marks_published_at": None,
                    "marks_published_by": "",
                    "results_published": False,
                    "results_published_at": None,
                    "results_published_by": "",
                    "results_publish_mode": "NONE",
                    "updated_at": utcnow(),
                },
                {"id": slot["id"]},
            )
            try:
                repo.update(
                    "candidates",
                    {
                        "transcript_published": False,
                        "transcript_published_at": None,
                        "transcript_published_by": "",
                    },
                    {"slot_id": slot["id"]},
                )
            except Exception:
                pass
            self._invalidate_slot(slot)
        self.audit(
            actor["email"],
            actor["role"],
            "SLOT_REOPENED",
            slot["id"],
            slot["exam_lab_id"],
        )
        hub.publish_faculty(
            "slot_changed",
            slot["id"],
            status="LAUNCHED",
            marks_published=False,
            results_published=False,
            results_publish_mode="NONE",
        )
        return self.require_slot(slot["id"])

    def delete_slot(self, slot_id: str, actor: Dict[str, Any]) -> None:
        if actor and actor.get("role") not in ("FACULTY", "EXAM_DEPT", "SUPER_ADMIN"):
            raise ServiceError(403, "Invigilators cannot delete slots.")
        slot = self.require_slot(slot_id)
        with self.slot_lock_for(slot["id"]):
            slot = self.require_slot(slot["id"])
            self._assert_actor_slot_access(slot, actor, require_owner=True)
            if slot["status"] == "LAUNCHED":
                raise ServiceError(409, "Conclude the live exam before deleting it.")
            rolls = [
                c["roll_number"]
                for c in repo.select(
                    "candidates", {"slot_id": slot["id"]}, columns="roll_number"
                )
            ]
            self._remember_deleted_slot_acl(slot)
            for _child_tbl in ("security_telemetry", "final_submissions", "candidates"):
                try:
                    repo.delete(_child_tbl, {"slot_id": slot["id"]})
                except Exception:
                    pass
            repo.delete("exam_slots", {"id": slot["id"]})  # cascades
            self._invalidate_slot(slot)
        from polyglot_sandbox import purge_workspace
        from sql_engines import sql_engines
        from main_state import presence

        purge_workspace(slot["id"])
        presence.clear_slot(slot["id"])
        try:
            from snapshot_manager import snapshot_manager

            snapshot_manager.cleanup_slot_snapshots(slot["id"])
        except Exception:
            pass

        def _cleanup_sql():
            for r in rolls:
                try:
                    sql_engines.drop_candidate_everywhere(slot["id"], r)
                except Exception as exc:
                    print(f"[SQL CLEANUP WARNING] {slot['id']}/{r}: {exc}")

        import threading

        threading.Thread(target=_cleanup_sql, daemon=True, name="sql-cleanup").start()
        self.audit(
            actor["email"],
            actor["role"],
            "SLOT_DELETED",
            slot["id"],
            slot["exam_lab_id"],
            {"candidates": len(rolls)},
        )
        hub.publish_faculty("slot_changed", slot["id"], status="DELETED")

    # ------------------------------------------------------------------ question sets
    def _write_template_set(self, slot_id: str, code: str) -> None:
        letter = code.split("_")[1] if "_" in code else code[-1]
        tpl = GENERIC_SET_TEMPLATE
        files = [
            {
                "file_path": f["file_path"],
                "file_content": f["file_content"].replace("{L}", letter),
            }
            for f in tpl["files"]
        ]
        self._write_question_set(
            slot_id,
            code,
            tpl["title"].replace("{L}", letter),
            tpl["description"],
            files,
            tpl["test_cases"],
        )

    def _write_template_mcq_set(self, slot_id: str, code: str) -> None:
        letter = code.split("_")[1] if "_" in code else code[-1]
        self._write_question_set(
            slot_id=slot_id,
            code=code,
            title=f"MCQ Question Paper — Set {letter}",
            description="",
            files=[],
            test_cases=[],
            questions=[],
        )

    def _write_question_set(
        self,
        slot_id,
        code,
        title,
        description,
        files,
        test_cases,
        questions=None,
        paper_mode: Optional[str] = None,
        question_paper_pdf_b64: Optional[str] = None,
        question_paper_pdf_name: Optional[str] = None,
        existing_files: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        clean_files = []
        for f in files or []:
            if not isinstance(f, dict):
                continue
            if f.get("is_question_paper") or f.get("file_path") == PAPER_PDF_SENTINEL:
                continue
            try:
                path = safe_rel_path(f.get("file_path", ""))
            except ValueError:
                continue
            clean_files.append(
                {
                    "file_path": path,
                    "file_content": str(f.get("file_content", "")),
                    "read_only": bool(f.get("read_only", False)),
                }
            )
        mode_clean = str(paper_mode or "").strip().lower() if paper_mode is not None else None
        if mode_clean == "pdf":
            if not str(question_paper_pdf_b64 or "").strip():
                raise ServiceError(400, "Please upload a PDF file when PDF question paper mode is selected.")
            norm_uri, _ = _normalize_question_paper_pdf(str(question_paper_pdf_b64))
            letter = (str(code or "SET_A").split("_")[-1] or "A").upper()
            raw_pdf_name = str(question_paper_pdf_name or "").replace("\\", "/").strip().rsplit("/", 1)[-1]
            if raw_pdf_name and raw_pdf_name.lower().endswith(".pdf"):
                safe_pdf_name = re.sub(r"[^A-Za-z0-9._\- ]+", "_", raw_pdf_name)[:120]
            else:
                safe_pdf_name = f"Question_Paper_Set_{letter}.pdf"
            clean_files.append(
                {
                    "file_path": PAPER_PDF_SENTINEL,
                    "file_content": norm_uri,
                    "read_only": True,
                    "is_question_paper": True,
                    "original_name": safe_pdf_name,
                }
            )
        elif mode_clean is None and existing_files:
            for ef in existing_files:
                if isinstance(ef, dict) and (ef.get("is_question_paper") or ef.get("file_path") == PAPER_PDF_SENTINEL):
                    if str(ef.get("file_content") or "").strip():
                        clean_files.append(dict(ef))
                        break
        tests = sanitize_test_cases(test_cases)
        clean_questions = []
        for q in questions or []:
            if isinstance(q, dict):
                clean_opts = []
                for opt in q.get("options") or []:
                    if isinstance(opt, dict):
                        clean_opts.append(
                            {
                                "id": str(opt.get("id", "")).strip(),
                                "text": str(opt.get("text", "")).strip(),
                            }
                        )
                    elif isinstance(opt, str):
                        clean_opts.append(
                            {"id": chr(65 + len(clean_opts)), "text": opt.strip()}
                        )
                pts_raw = q.get("points") if q.get("points") is not None else q.get("marks")
                if pts_raw is not None and str(pts_raw).strip() != "":
                    try:
                        pts = float(pts_raw)
                        if not math.isfinite(pts) or pts < 0:
                            raise ValueError("non-finite or negative")
                    except (ValueError, TypeError):
                        raise ServiceError(400, f"Question {len(clean_questions) + 1} has invalid points value.")
                else:
                    pts = 1.0
                sec = str(q.get("section") or q.get("section_name") or "Section A").strip()
                max_att = None
                if q.get("max_attempt") is not None and str(q.get("max_attempt")).strip() != "":
                    try:
                        max_att = max(1, int(q.get("max_attempt")))
                    except (ValueError, TypeError):
                        max_att = None
                option_ids = {str(o.get("id", "")).strip().upper() for o in clean_opts if str(o.get("id", "")).strip()}
                raw_corr = q.get("correct_options")
                if raw_corr is None:
                    raw_corr = q.get("correct_option", "")
                if isinstance(raw_corr, list):
                    corr_opts = sorted(list(set(str(x).strip().upper() for x in raw_corr if str(x).strip())))
                elif isinstance(raw_corr, str):
                    if "," in raw_corr:
                        corr_opts = sorted(list(set(str(x).strip().upper() for x in raw_corr.split(",") if str(x).strip())))
                    else:
                        raw_s = raw_corr.strip().upper()
                        if (
                            len(raw_s) > 1
                            and raw_s not in option_ids
                            and all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" for c in raw_s)
                            and (not option_ids or all(c in option_ids for c in raw_s))
                        ):
                            corr_opts = sorted(list(set(raw_s)))
                        elif raw_s:
                            corr_opts = [raw_s]
                        else:
                            corr_opts = []
                else:
                    corr_opts = []

                if not corr_opts:
                    raise ServiceError(
                        400,
                        f"Question {len(clean_questions) + 1} is missing a correct answer key.",
                    )
                corr_opt_str = ",".join(corr_opts)
                is_multi = len(corr_opts) > 1

                neg_pts_val = None
                if q.get("negative_points") not in (None, ""):
                    try:
                        neg_pts_val = float(q["negative_points"])
                        if not math.isfinite(neg_pts_val) or neg_pts_val < 0:
                            raise ValueError("non-finite or negative")
                    except (ValueError, TypeError):
                        raise ServiceError(400, f"Question {len(clean_questions) + 1} has invalid negative_points value.")
                raw_img = str(q.get("image_b64") or "").strip()
                clean_img = ""
                if raw_img:
                    m_img = re.match(
                        r"^data:image/(png|jpeg|jpg|webp|gif);base64,([A-Za-z0-9+/=\s]+)$",
                        raw_img,
                        re.IGNORECASE,
                    )
                    if not m_img:
                        raise ServiceError(
                            400,
                            f"Question {len(clean_questions) + 1} diagram image must be PNG, JPEG, WebP, or GIF.",
                        )
                    b64_clean = re.sub(r"\s+", "", m_img.group(2))
                    if len(b64_clean) > 5 * 1024 * 1024:
                        raise ServiceError(
                            413,
                            f"Question {len(clean_questions) + 1} diagram image exceeds size limit.",
                        )
                    clean_img = f"data:image/{m_img.group(1).lower()};base64,{b64_clean}"
                clean_questions.append(
                    {
                        "id": str(q.get("id") or f"q{len(clean_questions)+1}").strip(),
                        "title": str(q.get("title") or q.get("question") or "").strip(),
                        "question": str(
                            q.get("question") or q.get("title") or ""
                        ).strip(),
                        "description": str(q.get("description", "")),
                        "code_snippet": str(q.get("code_snippet", "")),
                        "image_b64": clean_img,
                        "options": clean_opts,
                        "correct_option": corr_opt_str,
                        "correct_options": corr_opts,
                        "multiple_choice": is_multi,
                        "points": pts,
                        "marks": pts,
                        "negative_points": neg_pts_val,
                        "section": sec,
                        "section_name": sec,
                        "max_attempt": max_att,
                        "choice_group": str(q.get("choice_group") or "").strip(),
                        "entry_file": str(q.get("entry_file", "")),
                    }
                )

        # Section-aware total marks calculation for MCQ (collapsing choice_group OR pairs first)
        if clean_questions:
            sec_groups = {}
            for q in clean_questions:
                s_name = q.get("section") or "Section A"
                sec_groups.setdefault(s_name, []).append(q)
            calc_mcq_total = 0.0
            for s_name, s_qs in sec_groups.items():
                s_max_vals = [q["max_attempt"] for q in s_qs if q.get("max_attempt") is not None]
                s_max = min(s_max_vals) if s_max_vals else None
                calc_mcq_total += self._calc_mcq_section_max(s_qs, s_max)
        else:
            calc_mcq_total = 0.0

        total_marks = (
            sum(t["marks"] for t in tests)
            if tests
            else calc_mcq_total
        )
        row_data = {
            "id": f"{slot_id}:{code}",
            "slot_id": slot_id,
            "set_code": code,
            "title": str(title or code)[:200],
            "description": str(description or ""),
            "files": clean_files,
            "test_cases": tests,
            "questions": clean_questions,
            "total_marks": total_marks,
            "updated_at": utcnow(),
        }
        repo.upsert("question_sets", row_data, "id")

    @staticmethod
    def _q_points(q: Dict[str, Any]) -> float:
        raw = q.get("points") if q.get("points") is not None else q.get("marks")
        if raw is None or str(raw).strip() == "":
            return 1.0
        try:
            val = float(raw)
            return val if math.isfinite(val) and val >= 0 else 1.0
        except (ValueError, TypeError):
            return 1.0

    @staticmethod
    def _shuffle_with_choice_groups(
        sec_questions: List[Dict[str, Any]], rng: random.Random
    ) -> List[Dict[str, Any]]:
        """Shuffle questions in a section while keeping choice_group ('OR') pairs adjacent."""
        clusters: List[List[Dict[str, Any]]] = []
        cg_map: Dict[str, List[Dict[str, Any]]] = {}
        for q in sec_questions:
            cg = str(q.get("choice_group") or "").strip()
            if cg:
                if cg not in cg_map:
                    cg_map[cg] = []
                    clusters.append(cg_map[cg])
                cg_map[cg].append(q)
            else:
                clusters.append([q])
        shuffled_clusters = rng.sample(clusters, len(clusters))
        out: List[Dict[str, Any]] = []
        for cl in shuffled_clusters:
            out.extend(cl)
        return out

    @classmethod
    def _calc_mcq_section_max(
        cls, s_qs: List[Dict[str, Any]], s_max_attempt: Optional[int]
    ) -> float:
        cg_max: Dict[str, float] = {}
        effective_pts: List[float] = []
        for q in s_qs:
            pts = cls._q_points(q)
            cg = str(q.get("choice_group") or "").strip()
            if cg:
                if cg not in cg_max or pts > cg_max[cg]:
                    cg_max[cg] = pts
            else:
                effective_pts.append(pts)
        effective_pts.extend(cg_max.values())
        if s_max_attempt is not None and len(effective_pts) > s_max_attempt:
            effective_pts.sort(reverse=True)
            return sum(effective_pts[:s_max_attempt])
        return sum(effective_pts)

    def get_question_sets(self, slot_id: str) -> List[Dict[str, Any]]:
        clean_sid = str(slot_id or "").strip()
        now_ts = time.time()
        with self._cache_lock:
            cached = self._qsets_cache.get(clean_sid)
        if cached and (now_ts - cached[0]) < 30.0:
            return [_hydrate_question_set_row(r) for r in cached[1]]
        rows = repo.select(
            "question_sets", {"slot_id": clean_sid}, order=[("set_code", False)]
        )
        with self._cache_lock:
            if len(self._qsets_cache) >= 512:
                self._qsets_cache.clear()
            self._qsets_cache[clean_sid] = (time.time(), [dict(r) for r in rows])
        return [_hydrate_question_set_row(r) for r in rows]

    def get_question_set(
        self, slot_id: str, set_code: str = "SET_A"
    ) -> Dict[str, Any]:
        code = (set_code or "SET_A").strip().upper()
        rows = repo.select("question_sets", {"id": f"{slot_id}:{code}"}, limit=1)
        if not rows and code != "SET_A":
            rows = repo.select("question_sets", {"id": f"{slot_id}:SET_A"}, limit=1)
        if not rows:
            all_sets = self.get_question_sets(slot_id)
            return all_sets[0] if all_sets else {}
        return _hydrate_question_set_row(rows[0])

    def update_question_set(
        self, slot_id: str, code: str, data: Dict[str, Any], actor: Dict[str, Any]
    ) -> Dict[str, Any]:
        if actor and actor.get("role") not in ("FACULTY", "EXAM_DEPT", "SUPER_ADMIN"):
            raise ServiceError(403, "Invigilators cannot alter question papers.")
        slot = self.require_slot(slot_id)
        with self.slot_lock_for(slot["id"]):
            slot = self.require_slot(slot["id"])
            self._assert_actor_slot_access(slot, actor, require_owner=True)
            code = code.strip().upper()
            if code not in set_codes(slot["num_sets"]):
                raise ServiceError(
                    400,
                    f"{code} is not part of this exam (sets: {', '.join(set_codes(slot['num_sets']))}).",
                )
            if slot["status"] == "LAUNCHED":
                raise ServiceError(
                    409, "Question papers are frozen while the exam is LIVE."
                )
            existing = repo.select("question_sets", {"id": f"{slot['id']}:{code}"}, limit=1)
            cur = existing[0] if existing else {}
            if slot["status"] == "COMPLETED":
                # After completion only test cases may change (for re-evaluation of LAB slots).
                new_tests = data.get("test_cases", cur.get("test_cases"))
                self._write_question_set(
                    slot["id"],
                    code,
                    cur.get("title"),
                    cur.get("description"),
                    cur.get("files"),
                    new_tests,
                    cur.get("questions"),
                    paper_mode=None,
                    existing_files=cur.get("files"),
                )
                if str(slot.get("exam_type") or "LAB").upper() != "MCQ":
                    # Reset score, max_score, and evaluation on existing LAB submissions for this set to signal re-evaluation needed
                    repo.update(
                        "final_submissions",
                        {"score": None, "max_score": None, "evaluation": {}, "updated_at": utcnow()},
                        {"slot_id": slot["id"], "assigned_set": code},
                    )
                with self._cache_lock:
                    self._ro_paths_cache.pop((slot["id"], code), None)
                    self._qsets_cache.pop(slot["id"], None)
                    self._summary_cache.pop(slot["id"], None)
                    self._slots_overview_cache = None
            else:
                raw_files = data.get("files")
                files = raw_files if raw_files is not None else (cur.get("files") or [])
                visible_files = [
                    f for f in files
                    if not (isinstance(f, dict) and (f.get("is_question_paper") or f.get("file_path") == PAPER_PDF_SENTINEL))
                ]
                if len(visible_files) > 30:
                    raise ServiceError(400, "At most 30 starter files per set.")
                self._write_question_set(
                    slot["id"],
                    code,
                    data.get("title", cur.get("title")),
                    data.get("description", cur.get("description")),
                    files,
                    data.get("test_cases", cur.get("test_cases") or []),
                    data.get("questions", cur.get("questions") or []),
                    paper_mode=data.get("paper_mode"),
                    question_paper_pdf_b64=data.get("question_paper_pdf_b64"),
                    question_paper_pdf_name=data.get("question_paper_pdf_name"),
                    existing_files=cur.get("files"),
                )
                with self._cache_lock:
                    self._ro_paths_cache.pop((slot["id"], code), None)
                    self._qsets_cache.pop(slot["id"], None)
                    self._slots_overview_cache = None
                # Single master set input: Auto-propagate to SET_B, SET_C... with randomized question & option jumbling
                if (
                    slot.get("exam_type") == "MCQ"
                    and code == "SET_A"
                    and data.get("sync_all_sets", True)
                ):
                    self._propagate_mcq_sets_locked(slot, "SET_A", actor)
            self.audit(actor["email"], actor["role"], "PAPER_UPDATED", slot["id"], code)
            hub.publish_faculty(
                "slot_changed", slot["id"], status=slot.get("status"), paper_set=code
            )
            rows = repo.select("question_sets", {"id": f"{slot['id']}:{code}"}, limit=1)
            return _hydrate_question_set_row(rows[0]) if rows else {}

    def propagate_mcq_sets(
        self,
        slot_id: str,
        master_code: str = "SET_A",
        actor: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        slot = self.require_slot(slot_id)
        with self.slot_lock_for(slot["id"]):
            slot = self.require_slot(slot["id"])
            self._assert_actor_slot_access(slot, actor, require_owner=True, action_hint="propagate_mcq_sets")
            return self._propagate_mcq_sets_locked(slot, master_code, actor)

    def _propagate_mcq_sets_locked(
        self,
        slot: Dict[str, Any],
        master_code: str = "SET_A",
        actor: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        if slot["status"] == "LAUNCHED":
            raise ServiceError(409, "Question papers are frozen while the exam is LIVE.")
        if slot["status"] == "COMPLETED":
            raise ServiceError(409, "Question papers are frozen after the exam has completed.")

        master_rows = repo.select(
            "question_sets", {"id": f"{slot['id']}:{master_code}"}, limit=1
        )
        if not master_rows or not master_rows[0].get("questions"):
            return repo.select("question_sets", {"slot_id": slot["id"]})

        master_qs = master_rows[0]
        master_questions = master_qs.get("questions") or []
        all_codes = set_codes(slot["num_sets"])
        derivative_codes = [c for c in all_codes if c != master_code]

        for code in derivative_codes:
            letter = code.split("_")[1] if "_" in code else code[-1]
            seed_str = f"set_jumble:{slot['id']}:{code}"
            set_seed = int(hashlib.sha256(seed_str.encode()).hexdigest()[:14], 16)
            rng = random.Random(set_seed)

            # Group questions by section so sections maintain their relative structure
            sections_map: Dict[str, List[Dict[str, Any]]] = {}
            for q in master_questions:
                sec = str(q.get("section") or q.get("section_name") or "Section A").strip()
                sections_map.setdefault(sec, []).append(q)

            derived_questions: List[Dict[str, Any]] = []
            for sec, sec_questions in sections_map.items():
                # Jumble questions within section while keeping choice_group OR pairs adjacent
                shuffled_sec_q = self._shuffle_with_choice_groups(sec_questions, rng)
                for q in shuffled_sec_q:
                    opts = [dict(o) for o in (q.get("options") or [])]
                    option_ids = {str(o.get("id", "")).strip().upper() for o in opts if str(o.get("id", "")).strip()}
                    orig_correct_ids = set()
                    if q.get("correct_options"):
                        orig_correct_ids = {str(x).strip().upper() for x in q.get("correct_options") if str(x).strip()}
                    elif q.get("correct_option"):
                        c_raw = str(q.get("correct_option")).strip().upper()
                        if "," in c_raw:
                            orig_correct_ids = {str(x).strip() for x in c_raw.split(",") if str(x).strip()}
                        elif (
                            len(c_raw) > 1
                            and c_raw not in option_ids
                            and all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" for c in c_raw)
                            and (not option_ids or all(c in option_ids for c in c_raw))
                        ):
                            orig_correct_ids = set(c_raw)
                        elif c_raw:
                            orig_correct_ids = {c_raw}

                    # Jumble options (match by original option id, not text, so duplicate/blank text never corrupts keys)
                    shuffled_opts = rng.sample(opts, len(opts))
                    reindexed_opts = []
                    new_correct_ids = []
                    for o_idx, opt in enumerate(shuffled_opts):
                        new_letter = chr(65 + o_idx)
                        orig_id = str(opt.get("id", "")).strip().upper()
                        o_text = str(opt.get("text", "")).strip()
                        reindexed_opts.append(
                            {
                                "id": new_letter,
                                "text": o_text,
                            }
                        )
                        if orig_id in orig_correct_ids:
                            new_correct_ids.append(new_letter)

                    new_correct_ids.sort()
                    if not new_correct_ids:
                        raise ServiceError(
                            400,
                            f"Question {q.get('id') or 'unknown'} has no matching correct option in options list.",
                        )
                    new_q = dict(q)
                    new_q["options"] = reindexed_opts
                    new_q["correct_option"] = ",".join(new_correct_ids)
                    new_q["correct_options"] = new_correct_ids
                    new_q["multiple_choice"] = len(new_correct_ids) > 1
                    derived_questions.append(new_q)

            # Write derivative set
            self._write_question_set(
                slot_id=slot["id"],
                code=code,
                title=f"MCQ Question Paper — Set {letter}",
                description=master_qs.get(
                    "description", f"Objective examination paper for Set {letter}."
                ),
                files=[],
                test_cases=[],
                questions=derived_questions,
            )

        if actor:
            self.audit(
                actor["email"],
                actor["role"],
                "MCQ_SETS_AUTO_PROPAGATED",
                slot["id"],
                master_code,
                {"target_sets": derivative_codes},
            )

        return repo.select("question_sets", {"slot_id": slot["id"]})

    def student_question_paper(
        self, slot: Dict[str, Any], cand: Dict[str, Any]
    ) -> Dict[str, Any]:
        if str(slot.get("exam_type") or "LAB").strip().upper() == "MCQ":
            return self.get_student_mcq_paper(slot, cand)
        rows = repo.select(
            "question_sets", {"id": f"{slot['id']}:{cand['assigned_set']}"}, limit=1
        )
        if not rows:
            return {
                "set_code": cand["assigned_set"],
                "title": cand["assigned_set"],
                "description": "",
                "files": [],
                "test_cases": [],
                "questions": [],
            }
        q = rows[0]
        if slot.get("exam_type") == "MCQ":
            mcq_paper = self.get_student_mcq_paper(slot, cand)
            return {
                "set_code": q["set_code"],
                "title": q["title"],
                "description": q["description"],
                "files": [
                    {
                        "file_path": f["file_path"],
                        "read_only": f.get("read_only", False),
                    }
                    for f in q.get("files") or []
                ],
                "test_cases": public_view(q.get("test_cases") or []),
                "total_marks": q.get("total_marks", 0),
                "questions": mcq_paper.get("questions") or [],
                "responses": mcq_paper.get("responses") or {},
            }

        sanitized_questions = []
        for quest in q.get("questions") or []:
            quest_copy = dict(quest)
            quest_copy.pop("correct_option", None)
            quest_copy.pop("correct_options", None)
            quest_copy.pop("answer", None)
            sanitized_questions.append(quest_copy)

        starter_files, paper_mode, pdf_b64, pdf_name = _extract_question_paper_meta(q)
        set_code = str(q.get("set_code") or cand.get("assigned_set") or "SET_A").upper()
        letter = (set_code.split("_")[-1] or "A").upper()
        has_pdf = bool(paper_mode == "pdf" and pdf_b64)
        workspace_paper_file = (
            f"Question_Paper_Set_{letter}.pdf"
            if has_pdf
            else f"Question_Paper_Set_{letter}.txt"
        )

        return {
            "set_code": q["set_code"],
            "title": q["title"],
            "description": q["description"],
            "paper_mode": "pdf" if has_pdf else "manual",
            "has_pdf": has_pdf,
            "pdf_name": pdf_name or f"Question_Paper_Set_{letter}.pdf",
            "workspace_paper_file": workspace_paper_file,
            "files": [
                {"file_path": f["file_path"], "read_only": f.get("read_only", False)}
                for f in starter_files
            ],
            "test_cases": public_view(q.get("test_cases") or []),
            "total_marks": q.get("total_marks", 0),
            "questions": sanitized_questions,
        }

    def student_question_paper_pdf_bytes(
        self, slot: Dict[str, Any], cand: Dict[str, Any]
    ) -> tuple[bytes, str]:
        rows = repo.select(
            "question_sets", {"id": f"{slot['id']}:{cand['assigned_set']}"}, limit=1
        )
        if not rows:
            raise ServiceError(404, "Question paper set not found.")
        q = rows[0]
        _, paper_mode, pdf_b64, pdf_name = _extract_question_paper_meta(q)
        if paper_mode != "pdf" or not pdf_b64:
            raise ServiceError(404, "No PDF question paper has been uploaded for this set.")
        _, pdf_bytes = _normalize_question_paper_pdf(pdf_b64)
        letter = (str(q.get("set_code") or cand.get("assigned_set") or "SET_A").split("_")[-1] or "A").upper()
        return pdf_bytes, pdf_name or f"Question_Paper_Set_{letter}.pdf"

    def get_student_mcq_paper(
        self, slot: Dict[str, Any], cand: Dict[str, Any]
    ) -> Dict[str, Any]:
        rows = repo.select(
            "question_sets", {"id": f"{slot['id']}:{cand['assigned_set']}"}, limit=1
        )
        if not rows or not rows[0].get("questions"):
            master_rows = repo.select(
                "question_sets", {"id": f"{slot['id']}:SET_A"}, limit=1
            )
            if master_rows and master_rows[0].get("questions"):
                rows = master_rows
        if not rows:
            return {
                "set_code": cand["assigned_set"],
                "title": cand["assigned_set"],
                "questions": [],
                "responses": {},
                "sections": [],
            }
        q_set = rows[0]
        raw_questions = [dict(q) for q in (q_set.get("questions") or [])]

        # 1. Deterministic Question Jumbling per candidate (preserving section integrity)
        if slot.get("shuffle_questions", True):
            seed_str = (
                f"mcq:q:{slot['id']}:{cand['roll_number']}:{cand['assigned_set']}"
            )
            q_seed = int(hashlib.sha256(seed_str.encode()).hexdigest()[:14], 16)
            q_rng = random.Random(q_seed)
            sec_dict: Dict[str, List[Dict[str, Any]]] = {}
            for q in raw_questions:
                s = str(q.get("section") or q.get("section_name") or "Section A").strip()
                sec_dict.setdefault(s, []).append(q)
            jumbled_q = []
            for s_name, s_qs in sec_dict.items():
                jumbled_q.extend(self._shuffle_with_choice_groups(s_qs, q_rng))
            raw_questions = jumbled_q

        # 2. Deterministic Option Jumbling per question per candidate + strip correct_option
        sanitized = []
        for idx, q in enumerate(raw_questions):
            opts = [dict(o) for o in (q.get("options") or [])]
            if slot.get("shuffle_options", True):
                opt_seed_str = (
                    f"mcq:opt:{slot['id']}:{cand['roll_number']}:{q.get('id', idx)}"
                )
                opt_seed = int(
                    hashlib.sha256(opt_seed_str.encode()).hexdigest()[:14], 16
                )
                opt_rng = random.Random(opt_seed)
                opt_rng.shuffle(opts)

            max_att = None
            if q.get("max_attempt") is not None and str(q.get("max_attempt")).strip() != "":
                try:
                    max_att = max(1, int(q["max_attempt"]))
                except (ValueError, TypeError):
                    max_att = None

            is_multi = bool(q.get("multiple_choice")) or len(q.get("correct_options") or []) > 1 or ("," in str(q.get("correct_option") or ""))
            try:
                neg_pts = float(q["negative_points"]) if q.get("negative_points") not in (None, "") else 0.0
                if not math.isfinite(neg_pts) or neg_pts < 0:
                    neg_pts = 0.0
            except (ValueError, TypeError):
                neg_pts = 0.0
            sanitized.append(
                {
                    "id": str(q.get("id") or f"q{idx+1}"),
                    "question": str(q.get("question") or q.get("title") or ""),
                    "description": str(q.get("description") or ""),
                    "code_snippet": str(q.get("code_snippet") or ""),
                    "image_b64": str(q.get("image_b64") or ""),
                    "options": opts,
                    "points": self._q_points(q),
                    "negative_points": neg_pts,
                    "section": str(q.get("section") or q.get("section_name") or "Section A").strip(),
                    "section_name": str(q.get("section_name") or q.get("section") or "Section A").strip(),
                    "max_attempt": max_att,
                    "choice_group": str(q.get("choice_group") or "").strip(),
                    "multiple_choice": is_multi,
                }
            )

        cand_fresh = (
            self.get_candidate(slot["id"], cand["roll_number"], fresh=True) or cand
        )
        responses = dict(cand_fresh.get("mcq_responses") or {})

        # Collect distinct sections with their rules
        sections_summary = []
        seen_sections = set()
        for q in sanitized:
            s_name = q.get("section") or "Section A"
            if s_name not in seen_sections:
                seen_sections.add(s_name)
                s_qs = [item for item in sanitized if (item.get("section") or "Section A") == s_name]
                s_max_vals = [item["max_attempt"] for item in s_qs if item.get("max_attempt") is not None]
                s_max = min(s_max_vals) if s_max_vals else None
                sections_summary.append({
                    "name": s_name,
                    "total_questions": len(s_qs),
                    "max_attempt": s_max,
                    "instructions": f"Attempt any {s_max} of {len(s_qs)} questions" if s_max else f"Answer all {len(s_qs)} questions",
                })

        return {
            "slot_id": slot["id"],
            "set_code": cand["assigned_set"],
            "title": q_set.get("title", f"Set {cand['assigned_set']}"),
            "description": q_set.get("description", ""),
            "total_questions": len(sanitized),
            "questions": sanitized,
            "sections": sections_summary,
            "responses": responses,
            "negative_marking": bool(slot.get("negative_marking")),
            "negative_factor": (
                float(slot["negative_factor"])
                if slot.get("negative_factor") is not None
                and str(slot.get("negative_factor")).strip() != ""
                else 0.25
            ),
        }

    def save_student_mcq_response(
        self,
        slot: Dict[str, Any],
        cand: Dict[str, Any],
        question_id: str,
        selected_option: Optional[Any] = None,
        marked_review: Optional[bool] = None,
    ) -> Dict[str, Any]:
        qid = str(question_id or "").strip()[:120]
        if not qid:
            raise ServiceError(400, "question_id is required.")
        with self.lock_for(slot["id"], cand["roll_number"]):
            slot = self.get_slot(slot["id"], use_cache=False) or slot
            cand_fresh = (
                self.get_candidate(slot["id"], cand["roll_number"], fresh=True) or cand
            )
            self.assert_can_work(slot, cand_fresh, "save mcq response")
            qs = self.get_question_set(slot["id"], cand_fresh.get("assigned_set") or "SET_A")
            valid_qids = {
                str(q.get("id") or f"q{idx+1}").strip()
                for idx, q in enumerate(qs.get("questions") or [])
            }
            if valid_qids and qid not in valid_qids:
                raise ServiceError(400, f"Unknown question_id: {qid}")
            responses = dict(cand_fresh.get("mcq_responses") or {})
            raw_entry = responses.get(qid)
            entry = dict(raw_entry) if isinstance(raw_entry, dict) else {}
            if selected_option is not None:
                if isinstance(selected_option, list):
                    clean_list = sorted(list(set(str(x).strip().upper()[:32] for x in selected_option if str(x).strip())))
                    entry["selected"] = clean_list if clean_list else None
                    entry["selected_options"] = clean_list
                elif isinstance(selected_option, str):
                    s_str = selected_option.strip()[:128]
                    if "," in s_str:
                        clean_list = sorted(list(set(str(x).strip().upper()[:32] for x in s_str.split(",") if str(x).strip())))
                        entry["selected"] = clean_list if clean_list else None
                        entry["selected_options"] = clean_list
                    else:
                        clean_val = s_str.upper()[:32] if s_str else None
                        entry["selected"] = clean_val
                        entry["selected_options"] = [clean_val] if clean_val else []
                else:
                    entry["selected"] = None
                    entry["selected_options"] = []
            if marked_review is not None:
                entry["marked_review"] = bool(marked_review)
            entry["updated_at"] = utcnow()
            responses[qid] = entry
            self._update_candidate(
                slot["id"], cand["roll_number"], {"mcq_responses": responses}
            )
        return {"success": True, "question_id": qid, "response": entry}

    @classmethod
    def _evaluate_mcq_responses(
        cls,
        slot: Dict[str, Any],
        questions: List[Dict[str, Any]],
        responses: Dict[str, Any],
        include_items: bool = False,
    ) -> Dict[str, Any]:
        """Single source of truth for MCQ/MSQ scoring across submit and re-evaluation."""
        sec_groups: Dict[str, List[Dict[str, Any]]] = {}
        for q in questions:
            s_name = str(q.get("section") or q.get("section_name") or "Section A").strip()
            sec_groups.setdefault(s_name, []).append(q)

        total_questions = len(questions)
        attempted = 0
        correct = 0
        incorrect = 0
        unanswered = 0
        earned_score = 0.0
        max_score = 0.0
        total_deductions = 0.0
        sections_result = []
        item_records_by_key: List[Dict[str, Any]] = []

        neg_enabled = bool(slot.get("negative_marking", False))
        neg_raw = slot.get("negative_factor")
        try:
            default_factor = (
                float(neg_raw)
                if neg_raw is not None and str(neg_raw).strip() != ""
                else 0.25
            )
            if not math.isfinite(default_factor) or default_factor < 0:
                default_factor = 0.25
        except (ValueError, TypeError):
            default_factor = 0.25

        resp_map = responses if isinstance(responses, dict) else {}
        sec_q_offset = 0
        for s_name, s_qs in sec_groups.items():
            s_max_vals = []
            for q in s_qs:
                ma_raw = q.get("max_attempt")
                if ma_raw is not None and str(ma_raw).strip() != "":
                    try:
                        s_max_vals.append(max(1, int(ma_raw)))
                    except (ValueError, TypeError):
                        pass
            s_max_attempt = min(s_max_vals) if s_max_vals else None

            sec_unanswered = 0
            evaluated_items = []
            sec_all_items: List[Tuple[Optional[Dict[str, Any]], Dict[str, Any]]] = []
            for idx, q in enumerate(s_qs):
                global_idx = sec_q_offset + idx + 1
                qid = str(q.get("id") or f"q{idx+1}").strip()
                q_points = cls._q_points(q)
                option_ids = {
                    str(o.get("id", "")).strip().upper()
                    for o in (q.get("options") or [])
                    if isinstance(o, dict) and str(o.get("id", "")).strip()
                }

                correct_set = set()
                if q.get("correct_options"):
                    correct_set = {str(x).strip().upper() for x in q.get("correct_options") if str(x).strip()}
                elif q.get("correct_option"):
                    c_raw = str(q.get("correct_option")).strip().upper()
                    if "," in c_raw:
                        correct_set = {str(x).strip() for x in c_raw.split(",") if str(x).strip()}
                    elif (
                        len(c_raw) > 1
                        and c_raw not in option_ids
                        and all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" for c in c_raw)
                        and (not option_ids or all(c in option_ids for c in c_raw))
                    ):
                        correct_set = set(c_raw)
                    elif c_raw:
                        correct_set = {c_raw}

                raw_resp = resp_map.get(qid)
                resp = raw_resp if isinstance(raw_resp, dict) else {}
                sel = resp.get("selected")
                if sel is None:
                    sel = resp.get("selected_options")
                if sel is None and "selected_option" in resp:
                    sel = resp.get("selected_option")
                if not isinstance(raw_resp, dict) and raw_resp is not None:
                    sel = raw_resp

                selected_set = set()
                if isinstance(sel, list):
                    selected_set = {str(x).strip().upper() for x in sel if str(x).strip()}
                elif isinstance(sel, str) and sel.strip():
                    s_raw = sel.strip().upper()
                    if "," in s_raw:
                        selected_set = {str(x).strip() for x in s_raw.split(",") if str(x).strip()}
                    elif (
                        len(s_raw) > 1
                        and len(correct_set) > 1
                        and s_raw not in option_ids
                        and all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" for c in s_raw)
                        and (not option_ids or all(c in option_ids for c in s_raw))
                    ):
                        selected_set = set(s_raw)
                    else:
                        selected_set = {s_raw}

                eval_entry: Optional[Dict[str, Any]] = None
                if selected_set:
                    if selected_set == correct_set:
                        item_net = q_points
                        penalty = 0.0
                        is_corr = True
                    elif selected_set.issubset(correct_set) and len(correct_set) > 1:
                        frac = len(selected_set) / max(1, len(correct_set))
                        item_net = round(q_points * frac, 2)
                        penalty = 0.0
                        is_corr = True
                    else:
                        is_corr = False
                        if neg_enabled:
                            q_neg = q.get("negative_points")
                            try:
                                q_neg_val = float(q_neg) if q_neg is not None and str(q_neg).strip() != "" else None
                            except (ValueError, TypeError):
                                q_neg_val = None
                            if q_neg_val is not None and math.isfinite(q_neg_val) and q_neg_val > 0:
                                penalty = abs(q_neg_val)
                            else:
                                penalty = abs(q_points * default_factor)
                        else:
                            penalty = 0.0
                        item_net = -penalty

                    eval_entry = {
                        "question_id": qid,
                        "points": q_points,
                        "is_correct": is_corr,
                        "penalty": penalty,
                        "net_points": item_net,
                        "choice_group": str(q.get("choice_group") or "").strip(),
                        "selected": sorted(list(selected_set)),
                        "correct": sorted(list(correct_set)),
                    }
                    evaluated_items.append(eval_entry)
                else:
                    sec_unanswered += 1

                if include_items:
                    sec_all_items.append(
                        (
                            eval_entry,
                            {
                                "index": global_idx,
                                "question_id": qid,
                                "prompt": str(q.get("question") or q.get("title") or f"Question {global_idx}")[:240],
                                "selected_option": ",".join(sorted(selected_set)) if selected_set else "—",
                                "correct_option": ",".join(sorted(correct_set)) if correct_set else "—",
                                "is_correct": bool(eval_entry["is_correct"]) if eval_entry else False,
                                "score": round(float(eval_entry["net_points"]), 2) if eval_entry else 0.0,
                                "max_score": q_points,
                                "counted": True if eval_entry is None else False,
                            },
                        )
                    )

            sec_q_offset += len(s_qs)

            cg_filtered = []
            grouped_by_cg: Dict[str, List[Dict[str, Any]]] = {}
            for it in evaluated_items:
                cg = it["choice_group"]
                if cg:
                    grouped_by_cg.setdefault(cg, []).append(it)
                else:
                    cg_filtered.append(it)
            for group in grouped_by_cg.values():
                group.sort(key=lambda x: x["net_points"], reverse=True)
                cg_filtered.append(group[0])

            if s_max_attempt is not None and len(cg_filtered) > s_max_attempt:
                cg_filtered.sort(key=lambda x: x["net_points"], reverse=True)
                counted_items = cg_filtered[:s_max_attempt]
            else:
                counted_items = cg_filtered

            if include_items:
                counted_ids = {id(it) for it in counted_items}
                for eval_entry, rec in sec_all_items:
                    if eval_entry is not None:
                        is_counted = id(eval_entry) in counted_ids
                        rec["counted"] = is_counted
                        if not is_counted:
                            rec["score"] = 0.0
                    item_records_by_key.append(rec)

            sec_score = max(0.0, sum(it["net_points"] for it in counted_items))
            sec_deductions = sum(it["penalty"] for it in counted_items)
            sec_correct = sum(1 for it in counted_items if it["is_correct"])
            sec_incorrect = sum(1 for it in counted_items if not it["is_correct"])
            sec_attempted = len(evaluated_items)
            sec_max_score = cls._calc_mcq_section_max(s_qs, s_max_attempt)

            attempted += sec_attempted
            correct += sec_correct
            incorrect += sec_incorrect
            unanswered += sec_unanswered
            earned_score += sec_score
            max_score += sec_max_score
            total_deductions += sec_deductions

            sections_result.append({
                "section_name": s_name,
                "total_questions": len(s_qs),
                "max_attempt": s_max_attempt,
                "attempted": sec_attempted,
                "counted_attempts": len(counted_items),
                "correct": sec_correct,
                "incorrect": sec_incorrect,
                "score": round(sec_score, 2),
                "max_score": round(sec_max_score, 2),
            })

        final_score = max(0.0, round(earned_score, 2))
        max_score = round(max_score, 2)
        percentage = round((final_score / max_score) * 100, 2) if max_score > 0 else 0.0
        out: Dict[str, Any] = {
            "total_questions": total_questions,
            "attempted": attempted,
            "correct": correct,
            "incorrect": incorrect,
            "unanswered": unanswered,
            "score": final_score,
            "max_score": max_score,
            "percentage": percentage,
            "negative_deductions": round(total_deductions, 2),
            "sections": sections_result,
        }
        if include_items:
            out["item_results"] = item_records_by_key
        return out

    def submit_student_mcq_exam(
        self,
        slot_id: str,
        roll_number: str,
        mode: str = "MANUAL",
        submitted_by: str = "",
        ip: str = "",
    ) -> Dict[str, Any]:
        slot = self.require_slot(slot_id)
        roll = (roll_number or "").strip().upper()
        with self.lock_for(slot["id"], roll):
            slot = self.require_slot(slot["id"])
            cand = self.get_candidate(slot["id"], roll, fresh=True)
            if not cand:
                raise ServiceError(404, "Candidate not found.")
            if cand["status"] == "SUBMITTED":
                existing = repo.select(
                    "final_submissions",
                    {"slot_id": slot["id"], "roll_number": roll},
                    limit=1,
                )
                if existing:
                    return existing[0]
            if slot.get("status") == "DRAFT":
                raise ServiceError(403, "Examination slot has not been launched.")
            if mode == "MANUAL" and slot.get("status") != "LAUNCHED":
                raise ServiceError(403, "Examination slot is no longer accepting manual submissions.")

            qs_rows = repo.select(
                "question_sets", {"id": f"{slot['id']}:{cand['assigned_set']}"}, limit=1
            )
            raw_questions = (qs_rows[0].get("questions") or []) if qs_rows else []
            if not raw_questions:
                master_qs = repo.select(
                    "question_sets", {"id": f"{slot['id']}:SET_A"}, limit=1
                )
                raw_questions = (master_qs[0].get("questions") or []) if master_qs else []

            responses = dict(cand.get("mcq_responses") or {})
            evaluation = self._evaluate_mcq_responses(slot, raw_questions, responses)
            total_questions = evaluation["total_questions"]
            attempted = evaluation["attempted"]
            final_score = evaluation["score"]
            max_score = evaluation["max_score"]
            percentage = evaluation["percentage"]

            now = utcnow()
            row = {
                "id": _id("f"),
                "slot_id": slot["id"],
                "roll_number": cand["roll_number"],
                "exam_lab_id": slot["exam_lab_id"],
                "student_name": cand["full_name"],
                "assigned_set": cand["assigned_set"],
                "total_files": total_questions,
                "layer1_preview": json.dumps(
                    {"mcq_responses": responses, "evaluation": evaluation}
                ),
                "layer2_zip_b64": "",
                "metadata_json": {"exam_type": "MCQ", "evaluation": evaluation},
                "hmac_signature": hmac_hex(
                    f"{slot['id']}:{cand['roll_number']}:{final_score}:{now}".encode("utf-8")
                ),
                "raw_container": "",
                "submit_mode": mode,
                "submitted_by": submitted_by or cand["roll_number"],
                "score": final_score,
                "max_score": max_score,
                "status": "VERIFIED",
                "evaluation": evaluation,
                "submitted_at": now,
                "updated_at": now,
            }
            saved = repo.upsert("final_submissions", row, "slot_id,roll_number")[0]

            paused_total = int(cand.get("paused_total_secs") or 0)
            if cand.get("is_paused") and cand.get("pause_started_at"):
                ps = parse_ts(cand.get("pause_started_at"))
                if ps is not None:
                    paused_total += max(0, int((_now() - ps).total_seconds()))
            cand = self._update_candidate(
                slot["id"],
                cand["roll_number"],
                {
                    "status": "SUBMITTED",
                    "end_time": now,
                    "is_paused": False,
                    "pause_started_at": None,
                    "paused_total_secs": paused_total,
                    "active_session_id": "",
                },
            )
            try:
                from main_state import presence

                presence.clear_candidate(slot["id"], cand["roll_number"])
            except Exception:
                pass
            try:
                import polyglot_sandbox

                polyglot_sandbox.terminate_candidate_sessions(slot["id"], cand["roll_number"])
            except Exception:
                pass

        client_ip = ip or cand.get("last_ip") or ""
        self.log_event(
            slot,
            cand,
            "EXAM_SUBMITTED",
            {
                "detail": f"MCQ Exam sealed. Attempted: {attempted}/{total_questions}, Score: {final_score}/{max_score} ({percentage}%)",
                "evaluation": evaluation,
            },
            source="SERVER",
            ip=client_ip,
        )
        self.audit(
            actor=submitted_by
            or ("SYSTEM" if mode != "MANUAL" else cand["roll_number"]),
            role="STUDENT" if mode == "MANUAL" else "SYSTEM",
            action="EXAM_SUBMITTED",
            slot_id=slot["id"],
            target=cand["roll_number"],
            details={"mode": mode, "score": final_score, "max_score": max_score},
            ip=client_ip,
        )
        hub.send_student(
            slot["id"],
            cand["roll_number"],
            "submitted",
            mode=mode,
            score=final_score,
            max_score=max_score,
            evaluation=evaluation,
        )
        hub.publish_faculty(
            "submission",
            slot["id"],
            roll_number=cand["roll_number"],
            mode=mode,
            score=final_score,
        )
        return saved

    # ------------------------------------------------------------------ candidates
    @staticmethod
    def _new_candidate_row(
        slot_id, roll, name, pw_hash, set_code
    ) -> Dict[str, Any]:
        roll = validate_roll(roll)
        now = utcnow()
        return {
            "id": _id("c"),
            "slot_id": slot_id,
            "roll_number": roll,
            "full_name": name,
            "password_hash": pw_hash,
            "assigned_set": set_code,
            "status": "REGISTERED",
            "is_locked": False,
            "lock_reason": "",
            "is_paused": False,
            "paused_total_secs": 0,
            "extra_mins": 0,
            "active_session_id": "",
            "login_count": 0,
            "last_ip": "",
            "last_user_agent": "",
            "client_fingerprint": "",
            "agent_info": {},
            "violation_points": 0,
            "keystrokes": 0,
            "created_at": now,
            "updated_at": now,
        }

    def get_candidate(
        self,
        slot_id: str,
        roll: str,
        fresh: bool = False,
        max_age: float = 10.0,
    ) -> Optional[Dict[str, Any]]:
        clean_roll = (roll or "").strip().upper()
        key = (slot_id, clean_roll)
        if not fresh:
            with self._cache_lock:
                c = self._cand_cache.get(key)
                if c and time.time() - c[0] < max_age:
                    return dict(c[1])
        rows = repo.select(
            "candidates", {"slot_id": slot_id, "roll_number": clean_roll}, limit=1
        )
        cand = rows[0] if rows else None
        with self._cache_lock:
            if cand:
                if len(self._cand_cache) > 5000:
                    self._cand_cache.clear()
                self._cand_cache[key] = (time.time(), dict(cand))
            else:
                self._cand_cache.pop(key, None)
        return cand

    def _update_candidate(
        self, slot_id: str, roll: str, values: Dict[str, Any]
    ) -> Dict[str, Any]:
        clean_roll = (roll or "").strip().upper()
        values = dict(values)
        values["updated_at"] = utcnow()
        rows = repo.update(
            "candidates", values, {"slot_id": slot_id, "roll_number": clean_roll}
        )
        if not rows:
            raise ServiceError(404, "Candidate not found.")
        with self._cache_lock:
            self._cand_cache[(slot_id, clean_roll)] = (time.time(), dict(rows[0]))
            self._summary_cache.pop(str(slot_id).strip(), None)
            self._slots_overview_cache = None
            if "assigned_set" in values or "full_name" in values:
                self._cand_names_cache.pop(str(slot_id).strip(), None)
        return rows[0]

    @staticmethod
    def _compute_risk_from_telemetry(
        telemetry: List[Dict[str, Any]], now: datetime
    ) -> Dict[str, Any]:
        if not telemetry:
            return {
                "score": 0,
                "level": "LOW",
                "breakdown": {
                    "critical": 0,
                    "high": 0,
                    "medium": 0,
                    "low": 0,
                    "recent_severe": 0,
                },
            }

        critical_count = 0
        high_count = 0
        medium_count = 0
        low_count = 0
        recent_severe_count = 0

        for t in telemetry:
            sev = (t.get("severity") or "").upper()
            if sev == "INFO":
                continue
            ts = parse_ts(t.get("timestamp"))
            is_recent = ts and (now - ts).total_seconds() <= 300

            if sev == "CRITICAL":
                critical_count += 1
                if is_recent:
                    recent_severe_count += 1
            elif sev == "HIGH":
                high_count += 1
                if is_recent:
                    recent_severe_count += 1
            elif sev == "MEDIUM":
                medium_count += 1
            elif sev == "LOW":
                low_count += 1

        raw_score = (
            min(critical_count * 25, 60)
            + min(high_count * 15, 45)
            + min(medium_count * 6, 30)
            + min(low_count * 2, 10)
            + min(recent_severe_count * 10, 30)
        )
        score = min(max(raw_score, 0), 100)

        if score >= 80:
            level = "CRITICAL"
        elif score >= 55:
            level = "HIGH"
        elif score >= 25:
            level = "MEDIUM"
        else:
            level = "LOW"

        return {
            "score": score,
            "level": level,
            "breakdown": {
                "critical": critical_count,
                "high": high_count,
                "medium": medium_count,
                "low": low_count,
                "recent_severe": recent_severe_count,
            },
        }

    def candidate_summaries(
        self, slot_id: str, sort_by: str = "roll"
    ) -> List[Dict[str, Any]]:
        clean_sid = str(slot_id).strip()
        now_ts = time.time()
        with self._cache_lock:
            cached = self._summary_cache.get(clean_sid)
            cached_telem = self._telem_cache.get(clean_sid)
        need_summary = not (cached and (now_ts - cached[0]) < 3.0)
        need_telem = not (cached_telem and (now_ts - cached_telem[0]) < 3.0)

        def _fetch_summary() -> List[Dict[str, Any]]:
            res = repo.select(
                "v_candidate_summary",
                {"slot_id": clean_sid},
                order=[("roll_number", False)],
                limit=5000,
            )
            with self._cache_lock:
                if len(self._summary_cache) >= 512:
                    self._summary_cache.clear()
                self._summary_cache[clean_sid] = (time.time(), [dict(r) for r in res])
            return res

        def _fetch_telem() -> Dict[str, List[Dict[str, Any]]]:
            from collections import defaultdict
            t_map: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
            try:
                telemetry_batch = repo.select(
                    "security_telemetry",
                    [("slot_id", "eq", clean_sid), ("severity", "neq", "INFO")],
                    order=[("timestamp", True)],
                    limit=50000,
                    columns="roll_number,severity,event_type,timestamp,points",
                )
                for t in telemetry_batch:
                    r_roll = (t.get("roll_number") or "").strip().upper()
                    if r_roll:
                        t_map[r_roll].append(t)
                with self._cache_lock:
                    if len(self._telem_cache) >= 256:
                        self._telem_cache.clear()
                    self._telem_cache[clean_sid] = (time.time(), dict(t_map))
            except Exception as telem_err:
                logger.warning(f"Failed to fetch batch telemetry for slot {clean_sid}: {telem_err}")
            return dict(t_map)

        if need_summary and need_telem:
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                f_sum = pool.submit(_fetch_summary)
                f_tel = pool.submit(_fetch_telem)
                rows = f_sum.result()
                telem_by_roll = f_tel.result()
        else:
            rows = [dict(r) for r in cached[1]] if not need_summary else _fetch_summary()
            telem_by_roll = cached_telem[1] if not need_telem else _fetch_telem()

        pic_by_roll: Dict[str, str] = {}
        unique_rolls = list({str(r.get("roll_number") or "").strip().upper() for r in rows if r.get("roll_number")})
        if unique_rolls:
            now_pic = time.time()
            missing_rolls: List[str] = []
            with self._cache_lock:
                for ur in unique_rolls:
                    hit = self._pic_cache.get(ur)
                    if hit and (now_pic - hit[0]) < 60.0:
                        if hit[1]:
                            pic_by_roll[ur] = hit[1]
                    else:
                        missing_rolls.append(ur)
            if missing_rolls:
                try:
                    fetched_pics: Dict[str, str] = {}
                    for i in range(0, len(missing_rolls), 200):
                        chunk = missing_rolls[i : i + 200]
                        for s in repo.select("academic_students", {"roll_number": chunk}, columns="roll_number,profile_pic_b64"):
                            sr = str(s.get("roll_number") or "").strip().upper()
                            if sr:
                                fetched_pics[sr] = s.get("profile_pic_b64") or ""
                    stamp = time.time()
                    with self._cache_lock:
                        if len(self._pic_cache) >= 8192:
                            self._pic_cache.clear()
                        for ur in missing_rolls:
                            val = fetched_pics.get(ur, "")
                            self._pic_cache[ur] = (stamp, val)
                            if val:
                                pic_by_roll[ur] = val
                except Exception as pic_err:
                    logger.warning(f"Failed to enrich candidate avatars for slot {clean_sid}: {pic_err}")

        slot = self.get_slot(clean_sid, use_cache=True)
        now = _now()
        from main_state import presence  # late import (runtime state)

        for r in rows:
            r["profile_pic_b64"] = pic_by_roll.get(str(r.get("roll_number") or "").strip().upper(), "")
            ai = r.get("agent_info")
            r["is_evacuated"] = bool(isinstance(ai, dict) and ai.get("evacuated"))
            r["timing"] = self.timing(slot, r) if slot else {}
            p = presence.get(clean_sid, r["roll_number"])
            r["online"] = p["browser_online"]
            r["agent_online"] = p["agent_online"]
            r["focus"] = p.get("focus", True)
            r["visible"] = p.get("visible", True)
            r["fullscreen"] = p.get("fullscreen", True)
            r["agent_last_seen"] = p.get("agent_last_seen")
            ts = parse_ts(r.get("last_seen_at"))
            r["last_activity_secs"] = int((now - ts).total_seconds()) if ts else None

            # Real-time risk score and complete historical anomaly count
            cand_telem = telem_by_roll.get(r["roll_number"], [])
            anomaly_events = [
                t for t in cand_telem
                if t.get("severity") != "INFO" or int(t.get("points") or 0) > 0
            ]
            lifetime_anomalies = max(int(r.get("total_violations") or 0), len(anomaly_events))
            r["total_violations"] = lifetime_anomalies
            r["total_anomalies"] = lifetime_anomalies
            r["lifetime_anomalies"] = lifetime_anomalies
            r["active_violation_points"] = int(r.get("violation_points") or 0)

            risk = self._compute_risk_from_telemetry(cand_telem, now)
            r["risk_score"] = risk["score"]
            r["risk_level"] = risk["level"]
            r["risk_breakdown"] = risk["breakdown"]

        if sort_by == "priority":
            # Sort dynamically by operational faculty priority:
            # Tier 0: LOCKED / BLOCKED candidates (highest priority for invigilators to unblock/investigate)
            # Tier 1: Active candidates with violations/anomalies (points > 0 or high risk)
            # Tier 2: Active online candidates writing the exam
            # Tier 3: Registered candidates who haven't started yet
            # Tier 4: Submitted / completed candidates (at the bottom)
            def _candidate_priority_key(c: Dict[str, Any]):
                is_locked = bool(
                    c.get("is_locked") or c.get("status") in ("LOCKED", "BLOCKED")
                )
                status = (c.get("status") or "").upper()
                v_points = int(c.get("violation_points") or 0)
                risk_score = int(c.get("risk_score") or 0)
                is_online = bool(c.get("online") or c.get("agent_online"))

                if is_locked:
                    tier = 0
                elif status == "ACTIVE" and (v_points > 0 or risk_score >= 50):
                    tier = 1
                elif status == "ACTIVE" or (status != "SUBMITTED" and is_online):
                    tier = 2
                elif status == "REGISTERED":
                    tier = 3
                else:
                    tier = 4

                return (tier, -v_points, -risk_score, str(c.get("roll_number") or ""))

            rows.sort(key=_candidate_priority_key)
        else:
            rows.sort(key=lambda c: str(c.get("roll_number") or ""))

        return rows

    def calculate_risk_score(
        self,
        slot_id: str,
        roll: str,
        telemetry_rows: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Calculates a real-time risk score (0 to 100) per candidate based on anomaly count, severity, and frequency."""
        clean_roll = (roll or "").strip().upper()
        telemetry = (
            telemetry_rows
            if telemetry_rows is not None
            else repo.select(
                "security_telemetry",
                {"slot_id": slot_id, "roll_number": clean_roll},
                order=[("timestamp", True)],
                limit=200,
            )
        )
        return self._compute_risk_from_telemetry(telemetry, _now())

    def add_candidate(
        self, slot_id: str, data: Dict[str, Any], actor: Dict[str, Any]
    ) -> Dict[str, Any]:
        slot = self.require_slot(slot_id)
        self._assert_actor_slot_access(slot, actor, require_owner=True, action_hint="add_candidate")
        if slot["status"] == "COMPLETED":
            raise ServiceError(409, "Exam is completed.")
        try:
            roll = validate_roll(data.get("roll_number", ""))
        except ValueError as exc:
            raise ServiceError(400, str(exc))
        name = str(data.get("full_name") or "").strip()
        password = str(data.get("password") or "").strip()
        directory = repo.select("academic_students", {"roll_number": roll}, limit=1)
        if directory:
            name = name or directory[0]["full_name"]
            # Use password from directory if no new password provided
            pw_hash = (
                hash_password(password, validate_strength=False)
                if password
                else directory[0]["password_hash"]
            )
        else:
            if not password:
                raise ServiceError(
                    400, "Password required for students not in the directory."
                )
            # Allow weak passwords for exam convenience (faculty should use strong ones)
            pw_hash = hash_password(password, validate_strength=False)
        set_code = str(
            data.get("assigned_set") or ""
        ).upper() or self._least_loaded_set(slot)
        if set_code not in set_codes(slot["num_sets"]):
            raise ServiceError(400, f"Invalid set {set_code}.")
        with self.lock_for(slot["id"], roll):
            existing = self.get_candidate(slot["id"], roll, fresh=True)
            if existing:
                upd = {"full_name": name or existing["full_name"], "assigned_set": set_code}
                if password:
                    upd["password_hash"] = pw_hash
                cand = self._update_candidate(slot["id"], roll, upd)
            else:
                cand = repo.insert(
                    "candidates",
                    self._new_candidate_row(
                        slot["id"], roll, name or roll, pw_hash, set_code
                    ),
                )[0]
            with self._cache_lock:
                sid_clean = str(slot["id"]).strip()
                self._summary_cache.pop(sid_clean, None)
                self._slots_overview_cache = None
                self._cand_names_cache.pop(sid_clean, None)
        self.audit(
            actor["email"],
            actor["role"],
            "CANDIDATE_ADDED",
            slot["id"],
            roll,
            {"set": set_code},
        )
        hub.publish_faculty("candidate_changed", slot["id"], roll_number=roll)
        return cand

    def _least_loaded_set(self, slot) -> str:
        counts = {c: 0 for c in set_codes(slot["num_sets"])}
        for row in repo.select(
            "candidates", {"slot_id": slot["id"]}, columns="assigned_set"
        ):
            if row["assigned_set"] in counts:
                counts[row["assigned_set"]] += 1
        return min(counts, key=lambda k: (counts[k], k))

    def enroll_from_directory(
        self,
        slot_id: str,
        year: str,
        actor: Dict[str, Any],
        department: Optional[str] = None,
        quiet: bool = False,
        rolls: Optional[List[str]] = None,
    ) -> int:
        slot = self.require_slot(slot_id)
        self._assert_actor_slot_access(slot, actor, require_owner=True, action_hint="enroll_candidates")
        if slot["status"] == "COMPLETED":
            raise ServiceError(409, "Exam is completed.")
        if rolls is not None:
            clean_rolls = [r.strip().upper() for r in rolls if r and r.strip()]
            if not clean_rolls:
                return 0
            students = []
            for i in range(0, len(clean_rolls), 200):
                chunk = clean_rolls[i : i + 200]
                students.extend(
                    repo.select(
                        "academic_students",
                        {"roll_number": chunk},
                        order=[("roll_number", False)],
                    )
                )
        else:
            where = directory_where(year, department)
            students = repo.select(
                "academic_students",
                where or None,
                order=[("roll_number", False)],
                limit=10000,
            )
        existing = {
            c["roll_number"]
            for c in repo.select(
                "candidates",
                {"slot_id": slot["id"]},
                columns="roll_number",
                limit=10000,
            )
        }
        codes = set_codes(slot["num_sets"])
        new_rows = []
        offset = len(existing)
        for stu in students:
            try:
                validated_roll = validate_roll(stu["roll_number"])
            except ValueError:
                continue
            if validated_roll in existing:
                continue
            code = codes[(offset + len(new_rows)) % len(codes)]
            new_rows.append(
                self._new_candidate_row(
                    slot["id"],
                    validated_roll,
                    stu["full_name"],
                    stu["password_hash"],
                    code,
                )
            )
        for i in range(0, len(new_rows), 200):
            repo.insert("candidates", new_rows[i : i + 200])
        if new_rows:
            with self._cache_lock:
                sid_clean = str(slot["id"]).strip()
                self._summary_cache.pop(sid_clean, None)
                self._slots_overview_cache = None
                self._cand_names_cache.pop(sid_clean, None)
        if not quiet:
            self.audit(
                actor["email"],
                actor["role"],
                "CANDIDATES_ENROLLED",
                slot["id"],
                year or "",
                {"count": len(new_rows)},
            )
            hub.publish_faculty("candidate_changed", slot["id"])
        return len(new_rows)

    def remove_candidate(self, slot_id: str, roll: str, actor: Dict[str, Any]) -> None:
        slot = self.require_slot(slot_id)
        self._assert_actor_slot_access(slot, actor, require_owner=True, action_hint="remove_candidate")
        if slot["status"] == "COMPLETED":
            raise ServiceError(409, "Cannot remove candidates from a completed exam.")
        clean_roll = (roll or "").strip().upper()
        with self.lock_for(slot["id"], clean_roll):
            slot = self.require_slot(slot["id"])
            if slot["status"] == "COMPLETED":
                raise ServiceError(409, "Cannot remove candidates from a completed exam.")
            cand = self.get_candidate(slot["id"], clean_roll, fresh=True)
            if not cand:
                raise ServiceError(404, "Candidate not found.")
            if slot["status"] == "LAUNCHED" and cand["status"] != "REGISTERED":
                raise ServiceError(
                    409,
                    "Cannot remove a candidate who has already entered or finished a launched exam.",
                )
            repo.delete("candidates", {"slot_id": slot["id"], "roll_number": clean_roll})
            with self._cache_lock:
                sid_clean = str(slot["id"]).strip()
                self._cand_cache.pop((slot["id"], clean_roll), None)
                self._summary_cache.pop(sid_clean, None)
                self._slots_overview_cache = None
                self._cand_names_cache.pop(sid_clean, None)
        from main_state import presence
        from polyglot_sandbox import purge_workspace
        from snapshot_manager import snapshot_manager
        from sql_engines import sql_engines

        presence.clear_candidate(slot["id"], clean_roll)
        purge_workspace(slot["id"], clean_roll)
        try:
            import shutil as _sh
            snap_dir = snapshot_manager.get_snapshot_dir(slot["id"], clean_roll, create=False)
            if snap_dir.exists():
                _sh.rmtree(snap_dir, ignore_errors=True)
        except Exception:
            pass
        try:
            sql_engines.drop_candidate_everywhere(slot["id"], clean_roll)
        except Exception:
            pass
        self.audit(
            actor["email"], actor["role"], "CANDIDATE_REMOVED", slot["id"], clean_roll
        )
        hub.publish_faculty("candidate_changed", slot["id"], roll_number=clean_roll)

    def assign_set(
        self, slot_id: str, roll: str, set_code: str, actor: Dict[str, Any]
    ) -> Dict[str, Any]:
        slot = self.require_slot(slot_id)
        self._assert_actor_slot_access(slot, actor, require_owner=True, action_hint="assign_set")
        set_code = set_code.upper()
        if set_code not in set_codes(slot["num_sets"]):
            raise ServiceError(400, "Invalid set.")
        clean_roll = (roll or "").strip().upper()
        with self.lock_for(slot["id"], clean_roll):
            cand = self.get_candidate(slot["id"], clean_roll, fresh=True)
            if not cand:
                raise ServiceError(404, "Candidate not found.")
            if cand["status"] != "REGISTERED":
                raise ServiceError(
                    409, "Set cannot be changed after the candidate has started."
                )
            cand = self._update_candidate(slot["id"], clean_roll, {"assigned_set": set_code})
        self.audit(
            actor["email"],
            actor["role"],
            "SET_REASSIGNED",
            slot["id"],
            clean_roll,
            {"set": set_code},
        )
        hub.publish_faculty("candidate_changed", slot["id"], roll_number=clean_roll)
        return cand

    def shuffle_sets(
        self,
        slot_id: str,
        actor: Dict[str, Any],
        mode: str = "random",
        quiet: bool = False,
    ) -> int:
        slot = self.require_slot(slot_id)
        self._assert_actor_slot_access(slot, actor, require_owner=True, action_hint="shuffle_sets")
        if slot.get("status") == "COMPLETED":
            raise ServiceError(409, "Cannot shuffle sets on a completed exam.")
        cands = [
            c
            for c in repo.select(
                "candidates",
                {"slot_id": slot["id"]},
                order=[("roll_number", False)],
                limit=5000,
            )
            if c["status"] == "REGISTERED"
        ]
        codes = set_codes(slot["num_sets"])
        if mode == "random":
            random.SystemRandom().shuffle(cands)

        from collections import defaultdict

        new_assignments = defaultdict(list)
        changed = 0
        for i, c in enumerate(cands):
            code = codes[i % len(codes)]
            if c["assigned_set"] != code:
                new_assignments[code].append(c["roll_number"])
                changed += 1

        now = utcnow()
        for code, rolls in new_assignments.items():
            for k in range(0, len(rolls), 200):
                chunk = rolls[k : k + 200]
                repo.update(
                    "candidates",
                    {"assigned_set": code, "updated_at": now},
                    [
                        ("slot_id", "eq", slot["id"]),
                        ("status", "eq", "REGISTERED"),
                        ("roll_number", "in", chunk),
                    ],
                )
                with self._cache_lock:
                    for r in chunk:
                        self._cand_cache.pop((slot["id"], r), None)

        with self._cache_lock:
            sid_clean = str(slot["id"]).strip()
            self._summary_cache.pop(sid_clean, None)
            self._cand_names_cache.pop(sid_clean, None)
        if not quiet:
            self.audit(
                actor["email"],
                actor["role"],
                "SETS_SHUFFLED",
                slot["id"],
                mode,
                {"changed": changed},
            )
            hub.publish_faculty("candidate_changed", slot["id"])
        return changed

    # ------------------------------------------------------------------ timing
    def timing(self, slot: Dict[str, Any], cand: Dict[str, Any]) -> Dict[str, Any]:
        duration = int((slot.get("duration_mins") if slot else 180) or 180)
        total = duration * 60 + int(cand.get("extra_mins") or 0) * 60
        start = parse_ts(cand.get("start_time"))
        paused = int(cand.get("paused_total_secs") or 0)
        cand_status = str(cand.get("status") or "").upper()
        slot_status = str((slot.get("status") if slot else "") or "").upper()
        is_stopped = (
            cand_status in ("SUBMITTED", "COMPLETED", "FORCE_SUBMITTED", "FINISHED", "EVALUATED", "GRADED", "DISQUALIFIED")
            or slot_status in ("COMPLETED", "ARCHIVED", "DELETED")
        )
        wall_now = _now()
        freeze_at = None
        if is_stopped:
            freeze_at = (
                parse_ts(cand.get("submitted_at"))
                or parse_ts(cand.get("submission_time"))
                or parse_ts(cand.get("end_time"))
                or parse_ts(slot.get("completed_at") if slot else None)
            )
        now = min(wall_now, freeze_at) if freeze_at else wall_now
        if not is_stopped and cand.get("is_paused") and cand.get("pause_started_at"):
            ps = parse_ts(cand["pause_started_at"])
            if ps:
                paused += max(0, int((now - ps).total_seconds()))
        if not start:
            return {
                "started": False,
                "stopped": is_stopped,
                "total_seconds": total,
                "remaining_seconds": 0 if is_stopped else total,
                "elapsed_seconds": 0,
                "deadline": None,
                "paused_seconds": paused,
                "server_now": now.isoformat(),
            }
        elapsed = max(0, int((now - start).total_seconds()) - paused)
        remaining = 0 if is_stopped and freeze_at is None else max(0, total - elapsed)
        deadline = start + timedelta(seconds=total + paused)
        return {
            "started": True,
            "stopped": is_stopped,
            "total_seconds": total,
            "remaining_seconds": remaining,
            "elapsed_seconds": elapsed,
            "deadline": deadline.isoformat(),
            "paused_seconds": paused,
            "server_now": now.isoformat(),
        }

    def is_time_over(self, slot, cand, grace: int = 0) -> bool:
        t = self.timing(slot, cand)
        if not t["started"] or cand.get("is_paused"):
            return False
        if t["remaining_seconds"] > 0:
            return False
        deadline = parse_ts(t["deadline"])
        return deadline is not None and (_now() - deadline).total_seconds() > grace

    def record_server_alive(self) -> None:
        """Persist a lightweight server liveness timestamp so restart downtime can be detected."""
        repo.upsert(
            "system_settings",
            {"key": "server_last_alive_at", "value": utcnow(), "updated_at": utcnow()},
            "key",
        )

    def compensate_server_downtime(
        self, min_gap_secs: int = 30, max_gap_secs: int = 7200
    ) -> Dict[str, Any]:
        """Credit server-side outage duration to ACTIVE non-paused candidates across LAUNCHED slots."""
        enabled = str(os.environ.get("AUTO_PAUSE_SERVER_DOWNTIME", "true")).strip().lower() not in (
            "0",
            "false",
            "no",
            "off",
        )
        now_dt = _now()
        if not enabled:
            self.record_server_alive()
            return {"compensated": False, "reason": "disabled", "downtime_secs": 0, "affected": 0}
        try:
            rows = repo.select("system_settings", {"key": "server_last_alive_at"}, limit=1)
        except Exception:
            rows = []
        if not rows or not rows[0].get("value"):
            self.record_server_alive()
            return {"compensated": False, "reason": "initial_boot", "downtime_secs": 0, "affected": 0}
        prev_dt = parse_ts(str(rows[0]["value"]))
        if not prev_dt:
            self.record_server_alive()
            return {"compensated": False, "reason": "invalid_timestamp", "downtime_secs": 0, "affected": 0}
        gap_secs = int((now_dt - prev_dt).total_seconds())
        if gap_secs < min_gap_secs or gap_secs > max_gap_secs:
            self.record_server_alive()
            return {
                "compensated": False,
                "reason": "out_of_bounds",
                "downtime_secs": gap_secs,
                "affected": 0,
            }
        total_affected = 0
        slots_affected = 0
        for slot in repo.select("exam_slots", {"status": "LAUNCHED"}):
            sid = slot["id"]
            active_cands = repo.select("candidates", {"slot_id": sid, "status": "ACTIVE"}, limit=5000)
            slot_count = 0
            for c in active_cands:
                if c.get("is_paused"):
                    continue
                st_dt = parse_ts(c.get("start_time"))
                if not st_dt or st_dt > prev_dt:
                    continue
                new_paused = int(c.get("paused_total_secs") or 0) + gap_secs
                self._update_candidate(sid, c["roll_number"], {"paused_total_secs": new_paused})
                slot_count += 1
                total_affected += 1
            if slot_count:
                slots_affected += 1
                self.audit(
                    "system-recovery",
                    "SERVER",
                    "SERVER_DOWNTIME_COMPENSATED",
                    sid,
                    slot.get("exam_lab_id", ""),
                    details={
                        "downtime_secs": gap_secs,
                        "last_alive_at": prev_dt.isoformat(),
                        "restored_at": now_dt.isoformat(),
                        "affected_candidates": slot_count,
                    },
                )
                with self._cache_lock:
                    self._summary_cache.pop(str(sid).strip(), None)
                hub.publish_faculty("candidate_changed", sid)
        self.record_server_alive()
        return {
            "compensated": total_affected > 0,
            "downtime_secs": gap_secs,
            "slots_affected": slots_affected,
            "affected": total_affected,
        }

    # ------------------------------------------------------------------ student auth
    def student_login(
        self,
        lab_id: str,
        entry_password: str,
        roll: str,
        password: str,
        ip: str,
        user_agent: str,
        fingerprint: str,
        vm_hint: str = "",
        headers: Any = None,
    ) -> Tuple[Dict[str, Any], Dict[str, Any], str]:
        clean_roll = (roll or "").strip().upper()
        from security import is_mobile_user_agent, is_allowed_chrome_browser

        if is_mobile_user_agent(user_agent, headers):
            self.audit(
                clean_roll,
                "STUDENT",
                "MOBILE_LOGIN_BLOCKED",
                lab_id or "",
                clean_roll,
                {
                    "reason": "Mobile device prohibited",
                    "user_agent": (user_agent or "")[:200],
                },
                ip,
            )
            raise ServiceError(
                403,
                "Mobile devices, smartphones, and tablets are strictly prohibited. "
                "Examinations must be conducted from an authorized desktop or laptop workstation.",
            )

        chrome_ok, chrome_reason = is_allowed_chrome_browser(user_agent, headers)
        if not chrome_ok:
            self.audit(
                clean_roll,
                "STUDENT",
                "NON_CHROME_BROWSER_BLOCKED",
                lab_id or "",
                clean_roll,
                {
                    "reason": chrome_reason,
                    "user_agent": (user_agent or "")[:200],
                },
                ip,
            )
            raise ServiceError(403, chrome_reason)

        slot = self.get_slot((lab_id or "").strip().upper())
        if not slot:
            raise ServiceError(
                401, "Invalid Exam Lab ID, entry password, roll number or password."
            )
        import hmac as _hmac
        expected_entry = (slot.get("entry_password") or "").strip()
        provided_entry = (entry_password or "").strip()
        if not provided_entry or not _hmac.compare_digest(provided_entry, expected_entry):
            self.audit(
                clean_roll,
                "STUDENT",
                "LOGIN_FAILED",
                slot["id"],
                clean_roll,
                {"reason": "entry_password"},
                ip,
            )
            raise ServiceError(
                401,
                "Invalid Exam Lab ID, entry password, roll number or password.",
                lockout_count=False,
            )
        if slot["status"] == "DRAFT":
            raise ServiceError(
                403,
                f"'{slot['exam_title']}' has not been launched yet. Please wait for the invigilator.",
            )
        if slot["status"] == "COMPLETED":
            raise ServiceError(403, f"'{slot['exam_title']}' has concluded.")

        with self.lock_for(slot["id"], clean_roll):
            slot = self.require_slot(slot["id"])
            if slot["status"] == "DRAFT":
                raise ServiceError(
                    403,
                    f"'{slot['exam_title']}' has not been launched yet. Please wait for the invigilator.",
                )
            if slot["status"] == "COMPLETED":
                raise ServiceError(403, f"'{slot['exam_title']}' has concluded.")
            cand = self.get_candidate(slot["id"], clean_roll, fresh=True)
            if not cand or not verify_password(password or "", cand["password_hash"]):
                self.audit(
                    clean_roll,
                    "STUDENT",
                    "LOGIN_FAILED",
                    slot["id"],
                    clean_roll,
                    {"reason": "credentials"},
                    ip,
                )
                raise ServiceError(
                    401, "Invalid Exam Lab ID, entry password, roll number or password."
                )
            return self._complete_student_login(
                slot, cand, clean_roll, ip, user_agent, fingerprint, vm_hint
            )

    def _complete_student_login(
        self,
        slot: Dict[str, Any],
        cand: Dict[str, Any],
        clean_roll: str,
        ip: str,
        user_agent: str,
        fingerprint: str,
        vm_hint: str = "",
    ) -> Tuple[Dict[str, Any], Dict[str, Any], str]:
        with self.lock_for(slot["id"], clean_roll):
            if cand["status"] in ("SUBMITTED", "COMPLETED", "TERMINATED"):
                self.audit(
                    clean_roll,
                    "STUDENT",
                    "LOGIN_BLOCKED_POST_SUBMISSION",
                    slot["id"],
                    clean_roll,
                    {
                        "detail": f"Attempted login after exam was submitted ({cand['status']})"
                    },
                    ip,
                )
                raise ServiceError(403, "You have already submitted this examination.")
            if (
                cand["status"] == "REGISTERED"
                and slot.get("late_entry_mins") is not None
                and int(slot.get("late_entry_mins") or 0) > 0
                and slot.get("launched_at")
            ):
                launched = parse_ts(slot["launched_at"])
                sched = parse_ts(slot.get("scheduled_start")) if slot.get("scheduled_start") else None
                anchor = max(launched, sched) if (launched and sched) else launched
                if (
                    anchor
                    and (_now() - anchor).total_seconds()
                    > int(slot["late_entry_mins"]) * 60
                ):
                    raise ServiceError(
                        403, "Late entry window has closed. Contact the invigilator."
                    )
            if cand["status"] == "ACTIVE" and self.is_time_over(
                slot, cand, grace=SUBMIT_GRACE_SECONDS
            ):
                raise ServiceError(
                    403,
                    "Your examination time is over. Your work has been submitted automatically.",
                )

            from main_state import presence

            if slot.get("block_vm", True):
                pres_vm = str(
                    ((presence.get(slot["id"], clean_roll).get("agent_info") or {}).get("vm"))
                    or ((cand.get("agent_info") or {}).get("vm"))
                    or ""
                ).strip()
                clean_vm = str(vm_hint or pres_vm or "").strip()[:200]
                if clean_vm:
                    self.audit(
                        clean_roll,
                        "STUDENT",
                        "VM_LOGIN_BLOCKED",
                        slot["id"],
                        clean_roll,
                        {"reason": "Virtual machine prohibited", "vm": clean_vm},
                        ip,
                    )
                    self.log_event(
                        slot,
                        cand,
                        "VIRTUAL_MACHINE_BLOCKED",
                        {"detail": f"Blocked login inside virtual machine: {clean_vm}", "vm": clean_vm},
                        source="SERVER",
                        ip=ip,
                    )
                    raise ServiceError(
                        403,
                        f"Virtual machines, emulators, and containers are strictly prohibited for this examination ({clean_vm}). "
                        "Close the virtual machine and log in directly from your physical computer.",
                    )

            session_id = uuid.uuid4().hex
            prev_session = (
                cand.get("active_session_id") or None
            )  # Normalize empty string to None

            agent_info = dict(cand.get("agent_info") or {})
            is_evac = presence.is_evacuated(slot["id"], clean_roll) or agent_info.get("evacuated")

            # Strict first-login workstation IP binding:
            # Once a candidate binds to an IP, ANY subsequent login from a different IP
            # (whether still ACTIVE, disconnected after a power cut, or re-logging in while REGISTERED)
            # is blocked until an invigilator explicitly resets their session or evacuates them.
            pinned_ip = str(agent_info.get("pinned_ip") or "").strip()
            prev_ip = str(cand.get("last_ip") or "").strip()
            expected_ip = pinned_ip or (prev_ip if int(cand.get("login_count") or 0) > 0 else "")
            if (
                not is_evac
                and expected_ip
                and ip
                and ip != "testclient"
                and expected_ip != "testclient"
                and expected_ip != ip
            ):
                self.audit(
                    clean_roll,
                    "STUDENT",
                    "IP_MISMATCH_BLOCKED",
                    slot["id"],
                    clean_roll,
                    {
                        "detail": f"Blocked login from IP {ip}; candidate workstation is pinned to IP {expected_ip}",
                        "attempted_ip": ip,
                        "pinned_ip": expected_ip,
                        "status": cand.get("status"),
                        "user_agent": (user_agent or "")[:200],
                    },
                    ip,
                )
                self.log_event(
                    slot,
                    cand,
                    "IP_MISMATCH_BLOCKED",
                    {
                        "detail": f"Workstation IP change blocked ({expected_ip} -> {ip}). Power cut / hardware change requires invigilator session reset.",
                        "expected_ip": expected_ip,
                        "attempted_ip": ip,
                    },
                    source="SERVER",
                    ip=ip,
                )
                prefix = (
                    f"An active examination session is already in progress on workstation (IP: {expected_ip}; current IP: {ip}). "
                    if cand.get("status") == "ACTIVE"
                    else f"This roll number is locked to workstation IP {expected_ip} (current IP: {ip}). "
                )
                raise ServiceError(
                    403,
                    prefix
                    + "Concurrent logins from secondary devices are strictly prohibited. "
                    + "Logging in from a different workstation or IP address (even after a power cut or reboot) is restricted. "
                    "Ask the invigilator to Reset Session or Evacuate your workstation to continue.",
                )

            # Atomically set the new session ID to prevent race conditions
            session_set = repo.check_and_set_session(
                slot["id"], clean_roll, prev_session, session_id
            )
            if not session_set:
                # Another concurrent login has already set a new session
                raise ConflictError("Another login is in progress. Please try again.")

            # Update other candidate fields after successful session update
            presence.set_evacuated(slot["id"], clean_roll, False)
            upd: Dict[str, Any] = {
                "login_count": int(cand.get("login_count") or 0) + 1,
                "last_ip": ip,
                "last_user_agent": (user_agent or "")[:300],
                "last_seen_at": utcnow(),
            }
            changed_agent_info = False
            if agent_info.get("evacuated"):
                agent_info["evacuated"] = False
                changed_agent_info = True
            if agent_info.pop("session_reset", None) is not None:
                changed_agent_info = True
            if ip and ip != "testclient" and agent_info.get("pinned_ip") != ip:
                agent_info["pinned_ip"] = ip
                changed_agent_info = True
            login_mac = clean_mac_address(_REQ_MAC_CTX.get(""))
            prev_cand_mac = clean_mac_address(cand.get("mac_address") or agent_info.get("mac_address") or "")
            if login_mac:
                upd["mac_address"] = login_mac
                agent_info, mac_changed, _ = record_mac_on_agent_info(agent_info, login_mac, via="login")
                if mac_changed:
                    changed_agent_info = True
            if changed_agent_info:
                upd["agent_info"] = agent_info
            if fingerprint:
                upd["client_fingerprint"] = fingerprint[:120]

            events = []
            if cand["status"] == "ACTIVE":
                if prev_cand_mac and login_mac and prev_cand_mac != login_mac:
                    events.append(
                        (
                            "DEVICE_MAC_CHANGED",
                            {
                                "detail": f"Different device hardware MAC detected on re-login ({prev_cand_mac} → {login_mac})",
                                "old_mac": prev_cand_mac,
                                "new_mac": login_mac,
                            },
                        )
                    )
                if (
                    prev_session
                    and presence.get(slot["id"], cand["roll_number"])["browser_online"]
                ):
                    events.append(
                        (
                            "CONCURRENT_LOGIN",
                            {
                                "detail": "New login while the previous session was still connected — previous session terminated.",
                                "new_ip": ip,
                                "old_ip": cand.get("last_ip"),
                            },
                        )
                    )
                else:
                    events.append(
                        (
                            "SESSION_RESUMED",
                            {"detail": f"Re-login #{upd['login_count']}", "ip": ip},
                        )
                    )
                if cand.get("last_ip") and cand["last_ip"] != ip:
                    events.append(
                        ("IP_CHANGED", {"detail": f"{cand['last_ip']} → {ip}"})
                    )
                if (
                    fingerprint
                    and cand.get("client_fingerprint")
                    and cand["client_fingerprint"] != fingerprint[:120]
                ):
                    events.append(
                        (
                            "FINGERPRINT_CHANGED",
                            {
                                "detail": "Different browser/device fingerprint than earlier in this exam."
                            },
                        )
                    )

            cand = self._update_candidate(slot["id"], cand["roll_number"], upd)
            # Update cand with the new session_id for return value
            cand["active_session_id"] = session_id

            if prev_session and prev_session != session_id:
                try:
                    import polyglot_sandbox

                    polyglot_sandbox.terminate_candidate_sessions(
                        slot["id"], cand["roll_number"]
                    )
                except Exception:
                    pass
                hub.send_student(
                    slot["id"],
                    cand["roll_number"],
                    "session_revoked",
                    message="You logged in on another device/window. This session has been closed.",
                    session_id=prev_session,
                )
            for ev, det in events:
                self.log_event(slot, cand, ev, det, source="SERVER", ip=ip)
            self.audit(
                cand["roll_number"],
                "STUDENT",
                "LOGIN",
                slot["id"],
                cand["roll_number"],
                {"ip": ip},
                ip,
            )
            try:
                repo.update(
                    "academic_students",
                    {"last_login_at": utcnow(), "updated_at": utcnow()},
                    {"roll_number": cand["roll_number"]},
                )
            except Exception:
                pass
            hub.publish_faculty(
                "candidate_changed", slot["id"], roll_number=cand["roll_number"]
            )
            return slot, cand, session_id

    # ------------------------------------------------------------------ student portal & launch tickets
    def student_portal_login(
        self, identifier: str, password: str, ip: str = ""
    ) -> Dict[str, Any]:
        """Authenticate a student to the My Examinations dashboard (works without Chrome Kiosk)."""
        ident = (identifier or "").strip()
        pwd = password or ""
        if not ident or not pwd:
            raise ServiceError(400, "Roll number / email and password are required.")

        matched = None
        if "@" in ident:
            rows = repo.select("academic_students", {"email": ident.lower()}, limit=1)
            matched = rows[0] if rows else None
        if not matched:
            rows = repo.select("academic_students", {"roll_number": ident.upper()}, limit=1)
            matched = rows[0] if rows else None

        if matched:
            if not verify_password(pwd, matched.get("password_hash") or ""):
                raise ServiceError(401, "Invalid roll number / email or password.")
            roll = matched["roll_number"]
            login_meta = self._record_student_portal_login(roll, ip=ip)
            return {
                "roll_number": roll,
                "full_name": matched.get("full_name") or roll,
                "department": matched.get("department") or "",
                "year": matched.get("year") or "",
                "section": matched.get("section") or "",
                "email": matched.get("email") or "",
                "profile_pic_b64": matched.get("profile_pic_b64") or "",
                **login_meta,
            }

        # Fallback: ad-hoc candidate enrolled directly in slots without directory record
        cands = repo.select("candidates", {"roll_number": ident.upper()}, limit=20)
        verified_cand = next(
            (c for c in cands if c.get("password_hash") and verify_password(pwd, c["password_hash"])),
            None,
        )
        if not verified_cand:
            raise ServiceError(401, "Invalid roll number / email or password.")
        roll = verified_cand["roll_number"]
        login_meta = self._record_student_portal_login(roll, ip=ip)
        return {
            "roll_number": roll,
            "full_name": verified_cand.get("full_name") or roll,
            "department": "",
            "year": "",
            "section": "",
            "email": "",
            "profile_pic_b64": "",
            **login_meta,
        }

    def _record_student_portal_login(self, roll: str, ip: str = "") -> Dict[str, Any]:
        """Persist first-time and latest student portal login timestamp atomically."""
        clean_roll = (roll or "").strip().upper()
        now = utcnow()
        is_first = True
        first_at = now
        login_count = 1
        if clean_roll:
            skey = f"student_login_meta:{clean_roll}"
            with self.lock_for("portal", clean_roll):
                try:
                    existing_rows = repo.select("system_settings", {"key": skey}, limit=1)
                    prev: Dict[str, Any] = {}
                    if existing_rows:
                        parsed = json.loads(existing_rows[0].get("value") or "{}")
                        if isinstance(parsed, dict) and parsed.get("first_login_at"):
                            prev = parsed
                            is_first = False
                            first_at = str(prev["first_login_at"])
                            login_count = int(prev.get("login_count") or 0) + 1
                    meta_val = {
                        "roll_number": clean_roll,
                        "first_login_at": first_at,
                        "first_ip": prev.get("first_ip", ip) if not is_first else ip,
                        "last_login_at": now,
                        "last_ip": ip,
                        "login_count": login_count,
                    }
                    repo.upsert(
                        "system_settings",
                        {"key": skey, "value": json.dumps(meta_val), "updated_at": now},
                        "key",
                    )
                    try:
                        if repo.select("academic_students", {"roll_number": clean_roll}, limit=1):
                            repo.update(
                                "academic_students",
                                {"last_login_at": now, "updated_at": now},
                                {"roll_number": clean_roll},
                            )
                    except Exception:
                        pass
                except Exception as exc:
                    logger.warning("Failed to record student portal login metadata for %s: %s", clean_roll, exc)
        return {
            "first_login_recorded": is_first,
            "first_login_at": first_at,
            "last_login_at": now,
            "login_count": login_count,
        }

    @staticmethod
    def _sanitize_portal_slot_entry(
        slot: Dict[str, Any],
        cand: Dict[str, Any],
        submission: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        cand_status = str(cand.get("status") or "REGISTERED")
        started_or_done = cand_status in (
            "ACTIVE",
            "IN_PROGRESS",
            "SUBMITTED",
            "COMPLETED",
            "FINISHED",
            "EVALUATED",
            "GRADED",
        )
        slot_results_published = bool(slot.get("results_published", False))
        cand_transcript_published = bool(cand.get("transcript_published", False))
        transcript_available = bool(slot_results_published or cand_transcript_published)
        marks_available = bool(
            slot.get("marks_published", False)
            or slot_results_published
            or cand_transcript_published
        )
        publish_mode = str(
            slot.get("results_publish_mode")
            or ("MARKS_AND_TRANSCRIPTS" if slot_results_published else ("MARKS_ONLY" if marks_available else "NONE"))
        )
        sub_info = None
        if submission:
            if marks_available:
                sub_info = {
                    "submitted_at": submission.get("submitted_at"),
                    "submit_mode": submission.get("submit_mode"),
                    "score": submission.get("score"),
                    "max_score": submission.get("max_score"),
                    "faculty_marks": submission.get("faculty_marks"),
                    "faculty_remarks": submission.get("faculty_remarks") or "",
                    "graded_at": submission.get("graded_at"),
                    "graded_by": submission.get("graded_by") or "",
                    "marks_available": True,
                    "transcript_available": transcript_available,
                }
            else:
                sub_info = {
                    "submitted_at": submission.get("submitted_at"),
                    "submit_mode": submission.get("submit_mode"),
                    "score": None,
                    "max_score": None,
                    "faculty_marks": None,
                    "faculty_remarks": "",
                    "graded_at": None,
                    "graded_by": "",
                    "marks_available": False,
                    "transcript_available": False,
                }
        # Never expose entry_password, viva_password, finish_password, or question_sets
        return {
            "slot_id": slot["id"],
            "exam_lab_id": slot.get("exam_lab_id") or "",
            "exam_title": slot.get("exam_title") or "",
            "subject_code": slot.get("subject_code") or "",
            "subject_name": slot.get("subject_name") or "",
            "faculty_in_charge": slot.get("faculty_in_charge") or "",
            "department": slot.get("department") or "",
            "target_year": slot.get("target_year") or "",
            "room": slot.get("room") or "",
            "scheduled_start": slot.get("scheduled_start"),
            "duration_mins": int(slot.get("duration_mins") or 0),
            "extra_mins": int(cand.get("extra_mins") or 0),
            "status": slot.get("status") or "DRAFT",
            "marks_published": marks_available,
            "marks_published_at": slot.get("marks_published_at") if marks_available else None,
            "results_published": transcript_available,
            "slot_results_published": slot_results_published,
            "transcript_published": transcript_available,
            "results_publish_mode": publish_mode,
            "results_published_at": (cand.get("transcript_published_at") or slot.get("results_published_at")) if transcript_available else None,
            "exam_type": slot.get("exam_type") or "LAB",
            "allowed_languages": list(slot.get("allowed_languages") or []),
            "require_agent": bool(slot.get("require_agent", True)),
            "block_vm": bool(slot.get("block_vm", True)),
            "auto_lock": bool(slot.get("auto_lock", True)),
            "max_violations": int(slot.get("max_violations") or 10),
            "enable_camera_proctoring": bool(slot.get("enable_camera_proctoring", True)),
            "audio_proctoring": bool(slot.get("audio_proctoring", False)),
            "late_entry_mins": int(slot.get("late_entry_mins") or 0),
            "negative_marking": bool(slot.get("negative_marking", False)),
            "negative_factor": float(slot.get("negative_factor") or 0.25),
            "instructions": slot.get("instructions") or "",
            "candidate_status": cand_status,
            "is_locked": bool(cand.get("is_locked")),
            "lock_reason": cand.get("lock_reason") or "" if cand.get("is_locked") else "",
            "assigned_set": cand.get("assigned_set") if started_or_done else None,
            "start_time": cand.get("start_time"),
            "end_time": cand.get("end_time"),
            "violation_points": int(cand.get("violation_points") or 0),
            "submission": sub_info,
        }

    def list_student_portal_exams(self, roll_number: str) -> Dict[str, Any]:
        clean_roll = (roll_number or "").strip().upper()
        stu_rows = repo.select("academic_students", {"roll_number": clean_roll}, limit=1)
        stu_rec = stu_rows[0] if stu_rows else {}
        student_profile = {
            "roll_number": clean_roll,
            "full_name": stu_rec.get("full_name") or "",
            "email": stu_rec.get("email") or "",
            "department": stu_rec.get("department") or "",
            "year": stu_rec.get("year") or "",
            "section": stu_rec.get("section") or "",
            "profile_pic_b64": stu_rec.get("profile_pic_b64") or "",
        }
        cands = repo.select("candidates", {"roll_number": clean_roll})
        if not cands:
            return {"student": student_profile, "live": [], "upcoming": [], "completed": []}
        slot_ids = list({str(c.get("slot_id") or "").strip() for c in cands if c.get("slot_id")})
        slots_by_id: Dict[str, Dict[str, Any]] = {}
        if slot_ids:
            slot_where: Any = {"id": slot_ids[0]} if len(slot_ids) == 1 else [("id", "in", slot_ids)]
            slots_by_id = {
                s["id"]: s for s in repo.select("exam_slots", slot_where) if s.get("id")
            }
        subs_by_slot = {
            sub["slot_id"]: sub
            for sub in repo.select("final_submissions", {"roll_number": clean_roll})
            if sub.get("slot_id")
        }
        live: List[Dict[str, Any]] = []
        upcoming: List[Dict[str, Any]] = []
        completed: List[Dict[str, Any]] = []
        for cand in cands:
            if not student_profile["full_name"] and cand.get("full_name"):
                student_profile["full_name"] = cand.get("full_name") or ""
            slot = slots_by_id.get(cand.get("slot_id") or "")
            if not slot:
                continue
            entry = self._sanitize_portal_slot_entry(
                slot, cand, subs_by_slot.get(slot["id"])
            )
            slot_st = entry["status"]
            cand_st = entry["candidate_status"]
            if slot_st == "COMPLETED" or cand_st in ("SUBMITTED", "COMPLETED", "EVALUATED", "GRADED", "TERMINATED", "EVICTED", "ABSENT"):
                completed.append(entry)
            elif slot_st == "LAUNCHED":
                live.append(entry)
            else:
                upcoming.append(entry)
        return {"student": student_profile, "live": live, "upcoming": upcoming, "completed": completed}

    def get_student_portal_exam_detail(
        self, roll_number: str, slot_id: str
    ) -> Dict[str, Any]:
        clean_roll = (roll_number or "").strip().upper()
        slot = self.get_slot((slot_id or "").strip())
        cand = self.get_candidate(slot["id"], clean_roll, fresh=True) if slot else None
        if not slot or not cand:
            raise ServiceError(404, "Examination slot enrollment not found.")
        subs = repo.select(
            "final_submissions",
            {"slot_id": slot["id"], "roll_number": clean_roll},
            limit=1,
        )
        return self._sanitize_portal_slot_entry(
            slot, cand, subs[0] if subs else None
        )

    @staticmethod
    def _grade_band(percentage: Optional[float]) -> str:
        if percentage is None:
            return "—"
        if percentage >= 90:
            return "O"
        if percentage >= 80:
            return "A+"
        if percentage >= 70:
            return "A"
        if percentage >= 60:
            return "B+"
        if percentage >= 50:
            return "B"
        if percentage >= 40:
            return "C"
        return "F"

    @staticmethod
    def is_slot_owner(slot: Dict[str, Any], actor: Optional[Dict[str, Any]]) -> bool:
        if not actor:
            return True
        role = str(actor.get("role") or "").strip().upper()
        if role == "SERVER":
            return True
        email = str(actor.get("email") or "").strip().lower()
        created_by = str(slot.get("created_by") or "").strip().lower()
        faculty_email = str(slot.get("faculty_email") or "").strip().lower()
        if email and email in (created_by, faculty_email):
            return True
        if role == "SUPER_ADMIN" and (not created_by or created_by == "system"):
            return True
        return False

    @staticmethod
    def can_user_publish_transcripts(actor: Optional[Dict[str, Any]]) -> bool:
        if not actor:
            return True
        role = str(actor.get("role") or "").strip().upper()
        if role in ("SUPER_ADMIN", "EXAM_DEPT", "SERVER"):
            return True
        if role == "FACULTY":
            return bool(actor.get("can_publish_transcripts", False))
        return False

    @classmethod
    def can_user_publish_marks(cls, slot: Dict[str, Any], actor: Optional[Dict[str, Any]]) -> bool:
        if not actor:
            return True
        role = str(actor.get("role") or "").strip().upper()
        if role in ("SUPER_ADMIN", "EXAM_DEPT", "SERVER"):
            return True
        if role == "FACULTY":
            return cls.is_slot_owner(slot, actor)
        return False

    def publish_slot_results(
        self,
        slot_id: str,
        published: Optional[bool] = True,
        actor: Optional[Dict[str, Any]] = None,
        mode: Optional[str] = None,
    ) -> Dict[str, Any]:
        slot = self.require_slot(slot_id)
        with self.slot_lock_for(slot["id"]):
            slot = self.require_slot(slot["id"])
            if not self.can_user_publish_marks(slot, actor):
                role = str((actor or {}).get("role") or "").upper()
                if role == "INVIGILATOR":
                    raise ServiceError(403, "Invigilators cannot publish or unpublish examination results.")
                raise ServiceError(403, "Only the slot owner, Exam Dept, or Super Admin can publish marks.")

            raw_mode = str(mode or "").strip().upper()
            if raw_mode:
                if raw_mode not in ("NONE", "MARKS_ONLY", "MARKS_AND_TRANSCRIPTS"):
                    raise ServiceError(400, f"Invalid publish mode: {raw_mode}")
                resolved_mode = raw_mode
            else:
                if published:
                    resolved_mode = (
                        "MARKS_AND_TRANSCRIPTS"
                        if self.can_user_publish_transcripts(actor)
                        else "MARKS_ONLY"
                    )
                else:
                    resolved_mode = "NONE"

            if resolved_mode == "MARKS_AND_TRANSCRIPTS" and not self.can_user_publish_transcripts(actor):
                raise ServiceError(
                    403,
                    "Transcript publishing is restricted to Exam Dept, Super Admin, or Admin-authorized faculty. You may publish 'Marks Only'.",
                )
            if resolved_mode in ("NONE", "MARKS_ONLY") and not self.can_user_publish_transcripts(actor):
                slot_has_tr = bool(slot.get("results_published"))
                cand_has_tr = False
                if not slot_has_tr:
                    try:
                        tr_rows = repo.select(
                            "candidates",
                            {"slot_id": slot["id"], "transcript_published": True},
                            columns="roll_number",
                            limit=1,
                        )
                        cand_has_tr = bool(tr_rows)
                    except Exception:
                        cand_has_tr = False
                if slot_has_tr or cand_has_tr:
                    raise ServiceError(
                        403,
                        "Published student transcripts can only be withdrawn or downgraded by Exam Dept, Super Admin, or Admin-authorized faculty.",
                    )

            if resolved_mode != "NONE" and str(slot.get("status") or "").upper() != "COMPLETED":
                raise ServiceError(
                    400,
                    "Cannot publish marks or transcripts while the examination slot is still open or in draft. Conclude the exam first.",
                )

            now_ts = utcnow()
            actor_email = (actor.get("email") or "") if actor else ""
            if resolved_mode == "MARKS_AND_TRANSCRIPTS":
                patch = {
                    "marks_published": True,
                    "marks_published_at": slot.get("marks_published_at") or now_ts,
                    "marks_published_by": slot.get("marks_published_by") or actor_email,
                    "results_published": True,
                    "results_published_at": now_ts,
                    "results_published_by": actor_email,
                    "results_publish_mode": "MARKS_AND_TRANSCRIPTS",
                    "updated_at": now_ts,
                }
                cand_patch = {
                    "transcript_published": True,
                    "transcript_published_at": now_ts,
                    "transcript_published_by": actor_email,
                    "updated_at": now_ts,
                }
            elif resolved_mode == "MARKS_ONLY":
                patch = {
                    "marks_published": True,
                    "marks_published_at": now_ts,
                    "marks_published_by": actor_email,
                    "results_published": False,
                    "results_published_at": None,
                    "results_published_by": "",
                    "results_publish_mode": "MARKS_ONLY",
                    "updated_at": now_ts,
                }
                cand_patch = {
                    "transcript_published": False,
                    "transcript_published_at": None,
                    "transcript_published_by": "",
                    "updated_at": now_ts,
                }
            else:
                patch = {
                    "marks_published": False,
                    "marks_published_at": None,
                    "marks_published_by": "",
                    "results_published": False,
                    "results_published_at": None,
                    "results_published_by": "",
                    "results_publish_mode": "NONE",
                    "updated_at": now_ts,
                }
                cand_patch = {
                    "transcript_published": False,
                    "transcript_published_at": None,
                    "transcript_published_by": "",
                    "updated_at": now_ts,
                }

            updated_rows = repo.update("exam_slots", patch, {"id": slot["id"]})
            if cand_patch:
                try:
                    repo.update("candidates", cand_patch, {"slot_id": slot["id"]})
                except Exception as exc:
                    logger.warning(f"Failed syncing candidate transcript_published for {slot['id']}: {exc}")
            with self._cache_lock:
                self._summary_cache.pop(str(slot["id"]).strip(), None)
            self._invalidate_slot(slot)
        self.audit(
            actor_email,
            (actor or {}).get("role") or "FACULTY",
            "RESULTS_PUBLISHED" if resolved_mode != "NONE" else "RESULTS_UNPUBLISHED",
            slot["id"],
            slot.get("exam_lab_id") or slot["id"],
            {
                "mode": resolved_mode,
                "marks_published": patch["marks_published"],
                "results_published": patch["results_published"],
                "published_at": now_ts if resolved_mode != "NONE" else None,
            },
        )
        hub.publish_faculty(
            "slot_changed",
            slot["id"],
            marks_published=patch["marks_published"],
            results_published=patch["results_published"],
            results_publish_mode=resolved_mode,
        )
        return updated_rows[0] if updated_rows else {**slot, **patch}

    def publish_candidate_transcript(
        self,
        slot_id: str,
        roll: str,
        published: bool,
        actor: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        if not self.can_user_publish_transcripts(actor):
            raise ServiceError(
                403,
                "Only Exam Dept, Super Admin, or Admin-authorized faculty can publish individual student transcripts.",
            )
        slot = self.require_slot(slot_id)
        if str((actor or {}).get("role") or "").upper() == "FACULTY" and not self.is_slot_owner(slot, actor):
            raise ServiceError(
                403,
                "Only the owning faculty or Exam Dept / Super Admin can publish individual student transcripts.",
            )
        clean_roll = (roll or "").strip().upper()
        with self.slot_lock_for(slot["id"]):
            slot = self.require_slot(slot["id"])
            if published and str(slot.get("status") or "").upper() != "COMPLETED":
                raise ServiceError(
                    400,
                    "Cannot publish a student transcript while the examination slot is not completed.",
                )
            with self.lock_for(slot["id"], clean_roll):
                cand = self.get_candidate(slot["id"], clean_roll, fresh=True)
                if not cand:
                    raise ServiceError(404, f"Candidate {clean_roll} not found in slot.")
                now_ts = utcnow()
                actor_email = (actor.get("email") or "") if actor else ""
                updated = self._update_candidate(
                    slot["id"],
                    clean_roll,
                    {
                        "transcript_published": bool(published),
                        "transcript_published_at": now_ts if published else None,
                        "transcript_published_by": actor_email if published else "",
                    },
                )
                # If slot previously had slot-wide transcripts ON and we revoke 1 student,
                # preserve transcripts for all OTHER students while switching slot flag to selective/MARKS_ONLY.
                if not published and bool(slot.get("results_published")):
                    try:
                        all_cands = repo.select(
                            "candidates",
                            {"slot_id": slot["id"]},
                            columns="roll_number,transcript_published",
                        )
                        for other in all_cands:
                            oroll = str(other.get("roll_number") or "").upper()
                            if oroll and oroll != clean_roll and not other.get("transcript_published"):
                                repo.update(
                                    "candidates",
                                    {
                                        "transcript_published": True,
                                        "transcript_published_at": slot.get("results_published_at") or now_ts,
                                        "transcript_published_by": slot.get("results_published_by") or actor_email,
                                        "updated_at": now_ts,
                                    },
                                    {"slot_id": slot["id"], "roll_number": oroll},
                                )
                        repo.update(
                            "exam_slots",
                            {
                                "marks_published": True,
                                "marks_published_at": slot.get("marks_published_at") or slot.get("results_published_at") or now_ts,
                                "marks_published_by": slot.get("marks_published_by") or slot.get("results_published_by") or actor_email,
                                "results_published": False,
                                "results_published_at": None,
                                "results_published_by": "",
                                "results_publish_mode": "MARKS_ONLY",
                                "updated_at": now_ts,
                            },
                            {"id": slot["id"]},
                        )
                        self._invalidate_slot(slot)
                    except Exception as exc:
                        logger.warning(f"Selective transcript revoke adjustment warning: {exc}")
                with self._cache_lock:
                    self._summary_cache.pop(str(slot["id"]).strip(), None)
                    self._slots_overview_cache = None
        self.audit(
            actor_email,
            (actor or {}).get("role") or "EXAM_DEPT",
            "CANDIDATE_TRANSCRIPT_PUBLISHED" if published else "CANDIDATE_TRANSCRIPT_UNPUBLISHED",
            slot["id"],
            clean_roll,
            {"transcript_published": bool(published)},
        )
        hub.publish_faculty(
            "candidate_changed",
            slot["id"],
            roll_number=clean_roll,
            transcript_published=bool(published),
        )
        return updated

    def get_student_portal_transcript(
        self, roll_number: str, slot_id: str
    ) -> Dict[str, Any]:
        clean_roll = (roll_number or "").strip().upper()
        slot = self.get_slot((slot_id or "").strip())
        cand = self.get_candidate(slot["id"], clean_roll, fresh=True) if slot else None
        if not slot or not cand:
            raise ServiceError(404, "Examination slot enrollment not found.")
        if not (bool(slot.get("results_published", False)) or bool(cand.get("transcript_published", False))):
            if bool(slot.get("marks_published", False)):
                raise ServiceError(
                    403,
                    "Only summary marks have been published so far. Official detailed transcript release is pending approval from Exam Dept / Admin.",
                )
            raise ServiceError(
                403, "Marks and transcript have not been published by faculty yet."
            )

        stu_rows = repo.select("academic_students", {"roll_number": clean_roll}, limit=1)
        stu_rec = stu_rows[0] if stu_rows else {}
        subs = repo.select(
            "final_submissions",
            {"slot_id": slot["id"], "roll_number": clean_roll},
            limit=1,
        )
        sub = subs[0] if subs else None
        branding = self.get_branding()

        qs_rows = repo.select(
            "question_sets", {"id": f"{slot['id']}:{cand.get('assigned_set') or 'SET_A'}"}, limit=1
        )
        qs = qs_rows[0] if qs_rows else {}
        exam_type = str(slot.get("exam_type") or "LAB").upper()
        if exam_type == "MCQ" and not (qs.get("questions") or []) and (cand.get("assigned_set") or "SET_A") != "SET_A":
            master_qs = repo.select("question_sets", {"id": f"{slot['id']}:SET_A"}, limit=1)
            if master_qs:
                qs = master_qs[0]
        eval_obj = (sub.get("evaluation") or {}) if sub else {}
        if isinstance(eval_obj, str):
            try:
                eval_obj = json.loads(eval_obj)
            except Exception:
                eval_obj = {}

        qs_max = float(qs.get("total_marks") or 0) if qs else 0.0
        if qs_max <= 0 and qs:
            if exam_type == "MCQ":
                qs_max = sum(
                    float(q.get("points") if q.get("points") is not None else (q.get("marks") or 1))
                    for q in (qs.get("questions") or [])
                )
            else:
                qs_max = sum(
                    float(tc.get("marks") or tc.get("points") or tc.get("weight") or 0)
                    for tc in (qs.get("test_cases") or [])
                )
        if qs_max <= 0 and eval_obj.get("max_score"):
            try:
                qs_max = float(eval_obj.get("max_score") or 0)
            except (TypeError, ValueError):
                qs_max = 0.0

        auto_score = sub.get("score") if sub else None
        if auto_score is None and eval_obj.get("score") is not None:
            auto_score = eval_obj.get("score")
        raw_sub_max = sub.get("max_score") if sub else None
        max_score = (
            raw_sub_max
            if (raw_sub_max is not None and float(raw_sub_max or 0) > 0)
            else (qs_max if qs_max > 0 else None)
        )
        if (
            exam_type != "MCQ"
            and max_score is None
            and not (eval_obj.get("results") or [])
            and (auto_score is None or float(auto_score or 0) == 0.0)
        ):
            auto_score = None
        faculty_marks = sub.get("faculty_marks") if sub else None
        final_marks = faculty_marks if faculty_marks is not None else (auto_score if auto_score is not None else 0)

        pct = None
        if final_marks is not None and max_score and float(max_score) > 0:
            pct = round((float(final_marks) / float(max_score)) * 100.0, 2)

        cand_status = str(cand.get("status") or "REGISTERED")

        meta_obj = (sub.get("metadata_json") or {}) if sub else {}
        if isinstance(meta_obj, str):
            try:
                meta_obj = json.loads(meta_obj)
            except Exception:
                meta_obj = {}
        sha_map = meta_obj.get("file_sha256") if isinstance(meta_obj.get("file_sha256"), dict) else {}
        timing_meta = meta_obj.get("timing") if isinstance(meta_obj.get("timing"), dict) else {}

        breakdown: List[Dict[str, Any]] = []
        mcq_breakdown: List[Dict[str, Any]] = []
        submitted_files: List[Dict[str, Any]] = []

        if exam_type == "MCQ":
            for sec in eval_obj.get("sections") or []:
                breakdown.append({
                    "label": str(sec.get("section_name") or "Section"),
                    "attempted": int(sec.get("attempted") or 0),
                    "total": int(sec.get("total_questions") or 0),
                    "correct": int(sec.get("correct") or 0),
                    "score": float(sec.get("score") or 0),
                    "max_score": float(sec.get("max_score") or 0),
                })
            l1_mcq: Dict[str, Any] = {}
            if sub and isinstance(sub.get("layer1_preview"), str) and sub["layer1_preview"].strip().startswith("{"):
                try:
                    l1_mcq = json.loads(sub["layer1_preview"])
                except Exception:
                    l1_mcq = {}
            stu_resp = l1_mcq.get("mcq_responses") or cand.get("mcq_responses") or {}
            if isinstance(stu_resp, str):
                try:
                    stu_resp = json.loads(stu_resp)
                except Exception:
                    stu_resp = {}
            mcq_eval = self._evaluate_mcq_responses(
                slot, qs.get("questions") or [], stu_resp if isinstance(stu_resp, dict) else {}, include_items=True
            )
            if not breakdown and mcq_eval.get("sections"):
                for sec in mcq_eval["sections"]:
                    breakdown.append({
                        "label": str(sec.get("section_name") or "Section"),
                        "attempted": int(sec.get("attempted") or 0),
                        "total": int(sec.get("total_questions") or 0),
                        "correct": int(sec.get("correct") or 0),
                        "score": float(sec.get("score") or 0),
                        "max_score": float(sec.get("max_score") or 0),
                    })
            mcq_breakdown = list(mcq_eval.get("item_results") or [])
        else:
            hidden_idx = 0
            for idx, item in enumerate(eval_obj.get("results") or [], start=1):
                is_hid = bool(item.get("hidden"))
                if is_hid:
                    hidden_idx += 1
                    lbl = f"Hidden Test Case {hidden_idx}"
                else:
                    lbl = str(item.get("name") or item.get("id") or f"Test Case {idx}")
                pts = float(
                    item.get("marks")
                    if item.get("marks") is not None
                    else (item.get("points") or item.get("weight") or 0)
                )
                passed = bool(item.get("passed"))
                breakdown.append({
                    "label": lbl,
                    "hidden": is_hid,
                    "passed": passed,
                    "score": pts if passed else 0.0,
                    "max_score": pts,
                })

            raw_files: List[Dict[str, Any]] = []
            if sub and sub.get("layer2_zip_b64"):
                try:
                    raw_files = self._extract_archive_files(sub["layer2_zip_b64"])
                except Exception:
                    raw_files = []
            if not raw_files:
                try:
                    raw_files = self.get_drafts(slot["id"], clean_roll)
                except Exception:
                    raw_files = []
            max_total_chars = 250_000
            used_chars = 0
            for rf in raw_files[:25]:
                fpath = str(rf.get("file_path") or "code.txt")
                fcontent = str(rf.get("file_content") or rf.get("content") or "")
                if fcontent.startswith("__BASE64__:"):
                    display_txt = f"[Binary artifact omitted ({len(fcontent) - 11} base64 chars)]"
                    size_b = max(0, (len(fcontent) - 11) * 3 // 4)
                else:
                    size_b = len(fcontent.encode("utf-8", "replace"))
                    if used_chars + len(fcontent) > max_total_chars:
                        rem = max(0, max_total_chars - used_chars)
                        display_txt = fcontent[:rem] + "\n... [truncated for transcript view]"
                    else:
                        display_txt = fcontent
                    used_chars += len(display_txt)
                submitted_files.append({
                    "file_path": fpath,
                    "content": display_txt,
                    "size_bytes": size_b,
                    "sha256": str(sha_map.get(fpath) or ""),
                })
            if not submitted_files and sub and isinstance(sub.get("layer1_preview"), str) and sub["layer1_preview"].strip():
                submitted_files.append({
                    "file_path": "submitted_code_preview.txt",
                    "content": sub["layer1_preview"][:max_total_chars],
                    "size_bytes": len(sub["layer1_preview"].encode("utf-8", "replace")),
                    "sha256": "",
                })

        hmac_sig = str((sub or {}).get("hmac_signature") or "")
        if cand_status == "REGISTERED" and not sub:
            result_status = "ABSENT"
            grade_val = "—"
        elif pct is not None:
            result_status = "PASS" if pct >= 40.0 else "FAIL"
            grade_val = self._grade_band(pct)
        elif final_marks is not None:
            result_status = "GRADED"
            grade_val = "Manual"
        else:
            result_status = "EVALUATED"
            grade_val = "—"

        return {
            "institution": {
                "institution_name": branding.get("institution_name") or "Universal Ai University",
                "short_name": branding.get("short_name") or "ExamProctor",
                "subtitle": branding.get("subtitle") or "Official Examination Transcript",
            },
            "student": {
                "roll_number": clean_roll,
                "full_name": stu_rec.get("full_name") or cand.get("full_name") or clean_roll,
                "department": stu_rec.get("department") or slot.get("department") or "",
                "year": stu_rec.get("year") or slot.get("target_year") or "",
                "section": stu_rec.get("section") or "",
                "email": stu_rec.get("email") or "",
            },
            "examination": {
                "slot_id": slot["id"],
                "exam_lab_id": slot.get("exam_lab_id") or "",
                "exam_title": slot.get("exam_title") or "",
                "subject_code": slot.get("subject_code") or "",
                "subject_name": slot.get("subject_name") or "",
                "exam_type": exam_type,
                "faculty_in_charge": slot.get("faculty_in_charge") or "",
                "department": slot.get("department") or "",
                "duration_mins": int(slot.get("duration_mins") or 0),
                "scheduled_start": slot.get("scheduled_start"),
                "completed_at": slot.get("completed_at"),
                "results_published_at": cand.get("transcript_published_at") or slot.get("results_published_at"),
                "results_published_by": cand.get("transcript_published_by") or slot.get("results_published_by") or "",
                "question_title": str(qs.get("title") or "") if qs else "",
                "question_description": str(qs.get("description") or "")[:1200] if qs else "",
            },
            "result": {
                "candidate_status": cand_status,
                "assigned_set": cand.get("assigned_set") or "SET_A",
                "submitted_at": (sub or {}).get("submitted_at"),
                "submit_mode": (sub or {}).get("submit_mode") or ("ABSENT" if not sub else "SUBMITTED"),
                "verification_seal": f"{hmac_sig[:16]}…" if hmac_sig else "",
                "auto_score": auto_score,
                "max_score": max_score,
                "faculty_marks": faculty_marks,
                "final_marks": final_marks,
                "percentage": pct,
                "grade": grade_val,
                "result_status": result_status,
                "faculty_remarks": (sub or {}).get("faculty_remarks") or "",
                "graded_at": (sub or {}).get("graded_at"),
                "graded_by": (sub or {}).get("graded_by") or "",
                "elapsed_seconds": timing_meta.get("elapsed_seconds"),
                "keystrokes": meta_obj.get("keystrokes", cand.get("keystrokes")),
                "total_files": len(submitted_files) if submitted_files else int((sub or {}).get("total_files") or 0),
                "breakdown": breakdown,
                "mcq_breakdown": mcq_breakdown,
                "submitted_files": submitted_files,
            },
        }

    @staticmethod
    def _extract_archive_files(b64_zip: str) -> List[Dict[str, Any]]:
        out_files: List[Dict[str, Any]] = []
        total_uncompressed = 0
        max_uncompressed = 64 * 1024 * 1024  # 64 MB zip-bomb cap
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(b64_zip))) as zf:
            for info in zf.infolist():
                if not info.is_dir() and not info.filename.endswith("/"):
                    if info.file_size > max_uncompressed or total_uncompressed + info.file_size > max_uncompressed:
                        raise ValueError("Submission archive exceeds maximum uncompressed size limit.")
                    raw_b = zf.read(info.filename)
                    total_uncompressed += len(raw_b)
                    if total_uncompressed > max_uncompressed:
                        raise ValueError("Submission archive exceeds maximum uncompressed size limit.")
                    try:
                        f_txt = raw_b.decode("utf-8")
                    except UnicodeDecodeError:
                        f_txt = "__BASE64__:" + base64.b64encode(raw_b).decode("ascii")
                    out_files.append({"file_path": info.filename, "file_content": f_txt})
        return out_files

    @staticmethod
    def render_student_portal_transcript_html(transcript: Dict[str, Any]) -> str:
        import html as _html

        inst = transcript.get("institution") or {}
        stu = transcript.get("student") or {}
        exam = transcript.get("examination") or {}
        res = transcript.get("result") or {}
        esc = lambda v: _html.escape(str(v if v is not None else "—"))
        max_s = res.get("max_score")
        final_m = res.get("final_marks")
        auto_s = res.get("auto_score")
        fac_m = res.get("faculty_marks")
        score_str = f"{final_m} / {max_s}" if (final_m is not None and max_s) else (str(final_m) if final_m is not None else "—")
        pct_str = f"{res.get('percentage')}%" if res.get("percentage") is not None else ("Manual Scale" if final_m is not None else "—")
        auto_lbl = str(auto_s) if auto_s is not None else ("Manual Only" if fac_m is not None else "Not Run")
        fac_lbl = str(fac_m) if fac_m is not None else "—"
        grade_lbl = res.get("grade") or "—"
        status_lbl = res.get("result_status") or "EVALUATED"
        grade_status_str = f"{grade_lbl} ({status_lbl})" if grade_lbl != "—" else status_lbl

        rows_html = ""
        for b in res.get("breakdown") or []:
            if "correct" in b:
                rows_html += (
                    f"<tr><td>{esc(b.get('label'))}</td>"
                    f"<td>{esc(b.get('correct'))} / {esc(b.get('total'))} correct</td>"
                    f"<td>{esc(b.get('score'))} / {esc(b.get('max_score'))}</td></tr>"
                )
            else:
                st = "PASS" if b.get("passed") else "FAIL"
                rows_html += (
                    f"<tr><td>{esc(b.get('label'))}</td>"
                    f"<td>{st}</td>"
                    f"<td>{esc(b.get('score'))} / {esc(b.get('max_score'))}</td></tr>"
                )
        breakdown_sec = (
            f"<h3>Evaluation Breakdown</h3><table><thead><tr><th>Component</th><th>Outcome</th><th>Score</th></tr></thead><tbody>{rows_html}</tbody></table>"
            if rows_html
            else ""
        )

        mcq_rows_html = ""
        for q in res.get("mcq_breakdown") or []:
            st_cls = "color:#059669;font-weight:700" if q.get("is_correct") else "color:#dc2626;font-weight:700"
            st_txt = "CORRECT" if q.get("is_correct") else "INCORRECT"
            mcq_rows_html += (
                f"<tr><td>Q{esc(q.get('index'))}</td>"
                f"<td>{esc(q.get('prompt'))}</td>"
                f"<td><code>{esc(q.get('selected_option'))}</code></td>"
                f"<td><code>{esc(q.get('correct_option'))}</code></td>"
                f"<td style='{st_cls}'>{st_txt}</td>"
                f"<td>{esc(q.get('score'))} / {esc(q.get('max_score'))}</td></tr>"
            )
        mcq_sec = (
            f"<h3>Submitted MCQ Responses</h3><table><thead><tr><th>#</th><th>Question</th><th>Selected</th><th>Answer Key</th><th>Result</th><th>Marks</th></tr></thead><tbody>{mcq_rows_html}</tbody></table>"
            if mcq_rows_html
            else ""
        )

        code_blocks = ""
        for sf in res.get("submitted_files") or []:
            sha_short = str(sf.get("sha256") or "")[:12]
            meta_line = f"{int(sf.get('size_bytes') or 0)} bytes" + (f" · SHA256: {sha_short}…" if sha_short else "")
            code_blocks += (
                f"<div class='code-card'>"
                f"<div class='code-hdr'><span><b>{esc(sf.get('file_path'))}</b></span><span>{esc(meta_line)}</span></div>"
                f"<pre class='code-body'><code>{_html.escape(str(sf.get('content') or ''))}</code></pre>"
                f"</div>"
            )
        code_sec = f"<h3>Submitted Student Code</h3>{code_blocks}" if code_blocks else ""

        q_desc = str(exam.get("question_description") or "").strip()
        q_sec = (
            f"<div class='qbox'><b>{esc(exam.get('question_title') or 'Problem Statement')}</b><div style='white-space:pre-wrap;margin-top:4px;font-size:13px;color:#334155'>{_html.escape(q_desc)}</div></div>"
            if q_desc
            else ""
        )

        elapsed_s = res.get("elapsed_seconds")
        dur_str = f"{int(elapsed_s) // 60}m {int(elapsed_s) % 60}s" if elapsed_s is not None else "—"
        key_str = str(res.get("keystrokes")) if res.get("keystrokes") is not None else "—"

        return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Transcript - {esc(stu.get('roll_number'))} - {esc(exam.get('exam_lab_id'))}</title>
<style>
body{{font-family:system-ui,-apple-system,Segoe UI,sans-serif;color:#0f172a;margin:32px auto;max-width:860px;line-height:1.5;}}
.hdr{{border-bottom:2px solid #0f172a;padding-bottom:14px;margin-bottom:20px;display:flex;justify-content:space-between;align-items:flex-end;}}
h1{{margin:0;font-size:22px;}} h2{{margin:4px 0 0;font-size:15px;color:#475569;font-weight:600;}}
h3{{margin:22px 0 8px;font-size:15px;border-bottom:1px solid #e2e8f0;padding-bottom:4px;}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:12px;background:#f8fafc;border:1px solid #cbd5e1;border-radius:8px;padding:16px;margin-bottom:18px;}}
.kv b{{display:block;font-size:11px;text-transform:uppercase;color:#64748b;letter-spacing:.04em;}}
.score-box{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:18px 0;}}
.stat{{border:1px solid #cbd5e1;border-radius:8px;padding:12px;text-align:center;}}
.stat span{{display:block;font-size:11px;color:#64748b;text-transform:uppercase;}}
.stat strong{{font-size:17px;color:#0f172a;}}
.qbox{{background:#f8fafc;border:1px solid #cbd5e1;border-radius:8px;padding:12px 14px;margin:14px 0;}}
table{{width:100%;border-collapse:collapse;margin-top:10px;}}
th,td{{border:1px solid #cbd5e1;padding:8px 10px;text-align:left;font-size:13px;}}
th{{background:#f1f5f9;}}
.code-card{{border:1px solid #cbd5e1;border-radius:8px;overflow:hidden;margin-bottom:12px;page-break-inside:avoid;}}
.code-hdr{{background:#f1f5f9;padding:7px 12px;font-size:12px;display:flex;justify-content:space-between;border-bottom:1px solid #cbd5e1;color:#334155;}}
.code-body{{margin:0;padding:12px;background:#0f172a;color:#f8fafc;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12.5px;line-height:1.45;white-space:pre-wrap;word-break:break-word;}}
.ftr{{margin-top:24px;padding-top:12px;border-top:1px dashed #cbd5e1;font-size:12px;color:#475569;display:flex;justify-content:space-between;}}
@media print{{body{{margin:14mm;}}.code-body{{background:#f8fafc;color:#0f172a;border-top:none;}}}}
</style></head><body>
<div class="hdr"><div><h1>{esc(inst.get('institution_name'))}</h1><h2>Official Examination Transcript — {esc(exam.get('exam_title'))}</h2></div>
<div style="text-align:right;font-size:12px;color:#475569"><div>Lab ID: <b>{esc(exam.get('exam_lab_id'))}</b></div><div>Published: {esc(exam.get('results_published_at'))}</div></div></div>
<div class="grid">
<div class="kv"><b>Roll Number</b>{esc(stu.get('roll_number'))}</div>
<div class="kv"><b>Student Name</b>{esc(stu.get('full_name'))}</div>
<div class="kv"><b>Department / Year</b>{esc(stu.get('department'))}{f" · {esc(stu.get('year'))}" if stu.get('year') else ""}</div>
<div class="kv"><b>Subject</b>{esc(exam.get('subject_code'))}{f" — {esc(exam.get('subject_name'))}" if exam.get('subject_name') else ""}</div>
<div class="kv"><b>Faculty In-Charge</b>{esc(exam.get('faculty_in_charge'))}</div>
<div class="kv"><b>Submission &amp; Activity</b>{esc(res.get('submit_mode'))} ({esc(res.get('candidate_status'))}) · Time: {esc(dur_str)} · Keystrokes: {esc(key_str)}</div>
</div>
<div class="score-box">
<div class="stat"><span>Final Score</span><strong>{esc(score_str)}</strong></div>
<div class="stat"><span>Percentage</span><strong>{esc(pct_str)}</strong></div>
<div class="stat"><span>Grade / Outcome</span><strong>{esc(grade_status_str)}</strong></div>
<div class="stat"><span>Auto / Faculty</span><strong>{esc(auto_lbl)} / {esc(fac_lbl)}</strong></div>
</div>
<p><b>Faculty Remarks:</b> {esc(res.get('faculty_remarks') or 'None')}</p>
{q_sec}
{breakdown_sec}
{mcq_sec}
{code_sec}
<div class="ftr"><span>Issued by: {esc(exam.get('results_published_by') or exam.get('faculty_in_charge'))}</span><span>Verification Seal: {esc(res.get('verification_seal') or 'Verified Record')}</span></div>
</body></html>"""

    def get_student_portal_profile(self, roll_number: str) -> Dict[str, Any]:
        clean_roll = (roll_number or "").strip().upper()
        stu_rows = repo.select("academic_students", {"roll_number": clean_roll}, limit=1)
        stu = stu_rows[0] if stu_rows else {}
        if not stu:
            cands = repo.select("candidates", {"roll_number": clean_roll}, limit=1)
            cand = cands[0] if cands else {}
            return {
                "roll_number": clean_roll,
                "full_name": cand.get("full_name") or clean_roll,
                "email": "",
                "department": "",
                "year": "",
                "section": "",
                "profile_pic_b64": "",
            }
        return {
            "roll_number": clean_roll,
            "full_name": stu.get("full_name") or clean_roll,
            "email": stu.get("email") or "",
            "department": stu.get("department") or "",
            "year": stu.get("year") or "",
            "section": stu.get("section") or "",
            "profile_pic_b64": stu.get("profile_pic_b64") or "",
        }

    def update_student_portal_profile(
        self,
        roll_number: str,
        *,
        profile_pic_b64: Optional[str] = None,
        ip: str = "",
    ) -> Dict[str, Any]:
        clean_roll = (roll_number or "").strip().upper()
        stu_rows = repo.select("academic_students", {"roll_number": clean_roll}, limit=1)
        if not stu_rows:
            raise ServiceError(404, "Student directory profile not found.")
        upd: Dict[str, Any] = {"updated_at": utcnow()}
        if profile_pic_b64 is not None:
            upd["profile_pic_b64"] = validate_profile_pic_b64(profile_pic_b64)
        repo.update("academic_students", upd, {"roll_number": clean_roll})
        self.invalidate_student_pic_cache([clean_roll])
        try:
            cand_slots = repo.select("candidates", {"roll_number": clean_roll}, columns="slot_id")
            with self._cache_lock:
                for cs in cand_slots:
                    sid = str(cs.get("slot_id") or "").strip()
                    if sid:
                        self._summary_cache.pop(sid, None)
        except Exception:
            pass
        self.audit(
            clean_roll,
            "STUDENT",
            "STUDENT_PROFILE_UPDATED",
            target=clean_roll,
            details={"has_photo": bool(upd.get("profile_pic_b64"))},
            ip=ip,
        )
        hub.publish_faculty("directory_changed", roll_number=clean_roll)
        return self.get_student_portal_profile(clean_roll)

    def change_student_portal_password(
        self,
        roll_number: str,
        current_password: str,
        new_password: str,
        ip: str = "",
    ) -> Dict[str, Any]:
        clean_roll = (roll_number or "").strip().upper()
        cur_pw = current_password or ""
        new_pw = (new_password or "").strip()
        if not cur_pw or not new_pw:
            raise ServiceError(400, "Both current password and new password are required.")
        if len(new_pw) < 6 or len(new_pw) > 128:
            raise ServiceError(400, "New password must be between 6 and 128 characters.")
        if cur_pw == new_pw:
            raise ServiceError(400, "New password must differ from your current password.")

        stu_rows = repo.select("academic_students", {"roll_number": clean_roll}, limit=1)
        stu = stu_rows[0] if stu_rows else None
        cands = repo.select("candidates", {"roll_number": clean_roll}, limit=200)

        verified = False
        if stu and stu.get("password_hash") and verify_password(cur_pw, stu["password_hash"]):
            verified = True
        elif not stu:
            verified = any(
                c.get("password_hash") and verify_password(cur_pw, c["password_hash"])
                for c in cands
            )
        if not verified:
            raise ServiceError(400, "Current password is incorrect.")

        now_ts = utcnow()
        new_hash = hash_password(new_pw, validate_strength=False)
        if stu:
            repo.update(
                "academic_students",
                {
                    "password_hash": new_hash,
                    "password_plain": new_pw,
                    "password_changed_at": now_ts,
                    "updated_at": now_ts,
                },
                {"roll_number": clean_roll},
            )

        terminal_states = {
            "SUBMITTED",
            "COMPLETED",
            "FINISHED",
            "EVALUATED",
            "GRADED",
            "TERMINATED",
            "EVICTED",
            "ABSENT",
        }
        updated_enrollments = 0
        for c in cands:
            if str(c.get("status") or "").upper() in terminal_states:
                continue
            with self.lock_for(c["slot_id"], c["roll_number"]):
                self._update_candidate(
                    c["slot_id"],
                    c["roll_number"],
                    {"password_hash": new_hash},
                )
            updated_enrollments += 1

        self.audit(
            clean_roll,
            "STUDENT",
            "STUDENT_SELF_PASSWORD_CHANGED",
            target=clean_roll,
            details={"updated_enrollments": updated_enrollments},
            ip=ip,
        )
        hub.publish_faculty("directory_changed", roll_number=clean_roll)
        return {"success": True, "updated_enrollments": updated_enrollments}

    def create_launch_ticket(
        self,
        roll_number: str,
        slot_id: str,
        ip: str = "",
        entry_password: Optional[str] = None,
        require_entry_pw: bool = True,
    ) -> Dict[str, Any]:
        """Mint a single-use 60s launch ticket for `ExamProctor` app handoff."""
        import hmac as _hmac

        clean_roll = (roll_number or "").strip().upper()
        slot = self.get_slot((slot_id or "").strip())
        cand = self.get_candidate(slot["id"], clean_roll, fresh=True) if slot else None
        if not slot or not cand:
            raise ServiceError(404, "Candidate is not enrolled in this exam slot.")
        if slot.get("status") != "LAUNCHED":
            raise ServiceError(403, f"'{slot.get('exam_title')}' is not currently live.")
        if require_entry_pw:
            expected_entry = (slot.get("entry_password") or "").strip()
            provided_entry = (entry_password or "").strip()
            if not provided_entry or not _hmac.compare_digest(provided_entry, expected_entry):
                raise ServiceError(403, "Invalid Exam Entry Password.")
        if cand.get("status") in ("SUBMITTED", "COMPLETED", "TERMINATED", "EVICTED", "REMOVED", "ABSENT"):
            raise ServiceError(403, "Examination session has already ended.")
        if (
            cand.get("status") == "REGISTERED"
            and slot.get("late_entry_mins") is not None
            and int(slot.get("late_entry_mins") or 0) > 0
            and slot.get("launched_at")
        ):
            launched = parse_ts(slot["launched_at"])
            sched = parse_ts(slot.get("scheduled_start")) if slot.get("scheduled_start") else None
            anchor = max(launched, sched) if (launched and sched) else launched
            if anchor and (_now() - anchor).total_seconds() > int(slot["late_entry_mins"]) * 60:
                raise ServiceError(403, "Late entry window has closed. Contact the invigilator.")

        now = time.time()
        ticket = secrets.token_urlsafe(32)
        with self._ticket_lock:
            # Sweep expired tickets
            expired = [k for k, v in self._launch_tickets.items() if float(v.get("exp", 0)) < now]
            for k in expired:
                self._launch_tickets.pop(k, None)
            self._launch_tickets[ticket] = {
                "slot_id": slot["id"],
                "exam_lab_id": slot.get("exam_lab_id") or "",
                "exam_title": slot.get("exam_title") or "",
                "roll_number": clean_roll,
                "ip": ip,
                "exp": now + 60.0,
            }
        return {
            "ticket": ticket,
            "expires_in": 60,
            "slot_id": slot["id"],
            "exam_lab_id": slot.get("exam_lab_id") or "",
            "roll_number": clean_roll,
        }

    def exchange_launch_ticket(
        self, ticket: str, vm_hint: str = "", ip: str = ""
    ) -> Dict[str, Any]:
        """Atomically consume a single-use launch ticket and mint a 60s bootstrap token."""
        tok = (ticket or "").strip()
        if not tok:
            raise ServiceError(400, "Launch ticket is required.")
        now = time.time()
        with self._ticket_lock:
            record = self._launch_tickets.pop(tok, None)
            expired_b = [k for k, v in self._bootstrap_tokens.items() if float(v.get("exp", 0)) < now]
            for k in expired_b:
                self._bootstrap_tokens.pop(k, None)

        if not record or float(record.get("exp", 0)) < now:
            raise ServiceError(401, "Launch ticket is invalid or expired. Click Launch Exam again.")

        rec_ip = str(record.get("ip") or "").strip()
        cur_ip = str(ip or "").strip()
        loopback_ips = {"", "testclient", "127.0.0.1", "::1"}
        if rec_ip and cur_ip and rec_ip not in loopback_ips and cur_ip not in loopback_ips and rec_ip != cur_ip:
            raise ServiceError(403, "Launch ticket IP mismatch. Launch from the same device.")

        slot = self.get_slot(record["slot_id"])
        cand = self.get_candidate(record["slot_id"], record["roll_number"], fresh=True) if slot else None
        if not slot or not cand or slot.get("status") != "LAUNCHED":
            raise ServiceError(403, "Examination slot is no longer active.")
        cand_status = str(cand.get("status") or "").upper()
        if cand_status in ("SUBMITTED", "COMPLETED", "TERMINATED", "EVICTED", "REMOVED", "ABSENT"):
            raise ServiceError(403, f"Examination session already {cand_status.lower()}.")
        clean_vm = (vm_hint or "").strip()[:200]
        if slot.get("block_vm", True) and clean_vm:
            self.log_event(
                slot,
                cand,
                "VIRTUAL_MACHINE_BLOCKED",
                {"detail": f"Blocked ticket exchange inside virtual machine: {clean_vm}", "vm": clean_vm},
                source="SERVER",
                ip=ip,
            )
            raise ServiceError(403, f"Virtual machines are strictly prohibited ({clean_vm}).")

        bootstrap_token = secrets.token_urlsafe(32)
        with self.lock_for(slot["id"], cand["roll_number"]):
            fresh_c = self.get_candidate(slot["id"], cand["roll_number"], fresh=True) or cand
            ai = dict(fresh_c.get("agent_info") or {})
            ai.pop("session_reset", None)
            new_epoch = int(ai.get("session_epoch") or 0) + 1
            ai["session_epoch"] = new_epoch
            self._update_candidate(slot["id"], cand["roll_number"], {"agent_info": ai})
        with self._ticket_lock:
            self._bootstrap_tokens[bootstrap_token] = {
                "slot_id": slot["id"],
                "roll_number": cand["roll_number"],
                "vm_hint": clean_vm,
                "ip": cur_ip or rec_ip,
                "exp": now + 60.0,
            }
        return {
            "slot_id": slot["id"],
            "exam_lab_id": slot.get("exam_lab_id") or "",
            "exam_title": slot.get("exam_title") or "",
            "roll_number": cand["roll_number"],
            "agent_key": agent_key(slot["id"], cand["roll_number"]),
            "kiosk_bootstrap_token": bootstrap_token,
            "session_epoch": new_epoch,
        }

    def redeem_bootstrap_login(
        self,
        bootstrap_token: str,
        ip: str,
        user_agent: str,
        fingerprint: str = "",
        vm_hint: str = "",
    ) -> Tuple[Dict[str, Any], Dict[str, Any], str]:
        """Consume single-use kiosk bootstrap token and establish the active exam session."""
        tok = (bootstrap_token or "").strip()
        if not tok:
            raise ServiceError(400, "Bootstrap token is required.")
        now = time.time()
        with self._ticket_lock:
            expired_b = [k for k, v in self._bootstrap_tokens.items() if float(v.get("exp", 0)) < now]
            for k in expired_b:
                self._bootstrap_tokens.pop(k, None)
            rec = self._bootstrap_tokens.pop(tok, None)
        if not rec or float(rec.get("exp", 0)) < now:
            raise ServiceError(401, "Kiosk bootstrap token expired or invalid.")
        rec_ip = str(rec.get("ip") or "").strip()
        cur_ip = str(ip or "").strip()
        loopback_ips = {"", "testclient", "127.0.0.1", "::1"}
        if rec_ip and cur_ip and rec_ip not in loopback_ips and cur_ip not in loopback_ips and rec_ip != cur_ip:
            raise ServiceError(403, "Bootstrap session IP mismatch. Launch again from your device.")
        slot = self.require_slot(rec["slot_id"])
        if slot.get("status") != "LAUNCHED":
            raise ServiceError(403, "Examination slot is no longer active.")
        with self.lock_for(slot["id"], rec["roll_number"]):
            slot = self.require_slot(slot["id"])
            cand = self.get_candidate(slot["id"], rec["roll_number"], fresh=True)
            if not cand:
                raise ServiceError(404, "Candidate record not found.")
            return self._complete_student_login(
                slot,
                cand,
                rec["roll_number"],
                ip,
                user_agent,
                fingerprint,
                vm_hint or str(rec.get("vm_hint") or ""),
            )

    def verify_student_credentials(
        self, uuid_val: str, email: str, password: str, ip: str = ""
    ) -> Dict[str, Any]:
        """Verify student identity against academic_students directory (and candidates fallback).

        Used by /unlock to verify student identity and provide workstation recovery scripts
        even after exam slots have concluded or credentials have expired.
        """
        clean_uuid = (uuid_val or "").strip()
        clean_email = (email or "").strip().lower()
        pwd = password or ""

        if not clean_uuid:
            raise ServiceError(400, "Student UUID / Roll Number is required.")
        if not clean_email:
            raise ServiceError(400, "Gmail / Email address is required.")
        if not pwd:
            raise ServiceError(400, "Password is required.")

        # 1. Search academic_students directory
        matched_student = None
        candidates_dir = repo.select(
            "academic_students", {"roll_number": clean_uuid.upper()}, limit=1
        )
        if candidates_dir:
            matched_student = candidates_dir[0]
        else:
            byId = repo.select("academic_students", {"id": clean_uuid}, limit=1)
            if byId:
                matched_student = byId[0]
            elif clean_email:
                byEmail = repo.select(
                    "academic_students", {"email": clean_email}, limit=1
                )
                if byEmail:
                    matched_student = byEmail[0]

        # 2. Check candidate tables as fallback if not in directory
        fallback_cands: List[Dict[str, Any]] = []
        if not matched_student:
            fallback_cands = repo.select(
                "candidates", {"roll_number": clean_uuid.upper()}, limit=5
            )
        fallback_cand = fallback_cands[0] if fallback_cands else None

        if not matched_student and not fallback_cand:
            self.audit(
                clean_uuid,
                "STUDENT",
                "WORKSTATION_UNLOCK_FAILED",
                "system",
                clean_uuid,
                {"reason": "student_not_found", "email": clean_email},
                ip,
            )
            raise ServiceError(
                401,
                "Student record not found in the database. Please verify your UUID / Roll Number and Email.",
            )

        # 3. Verify Email if recorded in database
        target = matched_student or fallback_cand
        db_email = (target.get("email") or "").strip().lower()
        if db_email and clean_email and db_email != clean_email:
            self.audit(
                clean_uuid,
                "STUDENT",
                "WORKSTATION_UNLOCK_FAILED",
                "system",
                clean_uuid,
                {
                    "reason": "email_mismatch",
                    "provided_email": clean_email,
                    "db_email": db_email,
                },
                ip,
            )
            raise ServiceError(
                401,
                "The provided Gmail / Email does not match our records for this student.",
            )

        # 4. Verify password
        password_verified = False
        target_hash = target.get("password_hash")
        if target_hash:
            if verify_password(pwd, target_hash):
                password_verified = True
        elif not matched_student:
            for c in fallback_cands:
                if c.get("password_hash") and verify_password(pwd, c["password_hash"]):
                    password_verified = True
                    break

        if not password_verified:
            self.audit(
                clean_uuid,
                "STUDENT",
                "WORKSTATION_UNLOCK_FAILED",
                "system",
                clean_uuid,
                {"reason": "invalid_password", "email": clean_email},
                ip,
            )
            raise ServiceError(
                401,
                "Invalid password. The provided password could not be verified.",
            )

        # Verified!
        roll = target.get("roll_number") or clean_uuid.upper()
        self.audit(
            roll,
            "STUDENT",
            "WORKSTATION_UNLOCK_VERIFIED",
            "system",
            roll,
            {
                "detail": "Student authenticated successfully to download workstation unlock scripts",
                "email": clean_email,
            },
            ip,
        )

        return {
            "status": "success",
            "verified": True,
            "student": {
                "roll_number": roll,
                "full_name": target.get("full_name") or "Verified Student",
                "department": target.get("department") or "",
                "year": target.get("year") or "",
                "email": clean_email,
            },
            "recovery_actions": {
                "uri": "examproctor://restore",
                "cli": "ExamProctor --restore",
                "installer_windows": "/api/kiosk/installer/windows",
                "installer_macos": "/api/kiosk/installer/macos",
                "installer_linux": "/api/kiosk/installer/linux",
                "restore_script_windows": "/api/kiosk/restore-script/windows",
                "restore_script_macos": "/api/kiosk/restore-script/macos",
            },
            "download_urls": {
                "windows_installer": "/api/kiosk/installer/windows",
                "macos_installer": "/api/kiosk/installer/macos",
                "linux_installer": "/api/kiosk/installer/linux",
                "windows_restore_script": "/api/kiosk/restore-script/windows",
                "macos_restore_script": "/api/kiosk/restore-script/macos",
            },
            "message": "Student credentials verified successfully.",
        }

    def start_exam(self, slot, cand, vm_hint: str = "") -> Dict[str, Any]:
        with self.lock_for(slot["id"], cand["roll_number"]):
            slot = self.require_slot(slot["id"])
            if slot.get("status") != "LAUNCHED":
                raise ServiceError(403, "This exam slot is not currently live.")
            fresh_cand = (
                self.get_candidate(slot["id"], cand["roll_number"], fresh=True) or cand
            )
            if fresh_cand["status"] in ("SUBMITTED", "COMPLETED", "FINISHED", "EVALUATED", "GRADED"):
                raise ServiceError(409, "Already submitted.")
            if fresh_cand["status"] not in ("REGISTERED", "ACTIVE"):
                raise ServiceError(403, f"Candidate status '{fresh_cand['status']}' cannot start the examination.")
            if fresh_cand.get("is_locked"):
                raise ServiceError(403, "Workstation is locked.")
            from main_state import presence

            pres = presence.get(slot["id"], fresh_cand["roll_number"])
            agent_info = pres.get("agent_info") or {}
            if slot.get("block_vm", True):
                vm_detected = str(
                    vm_hint
                    or agent_info.get("vm")
                    or ((fresh_cand.get("agent_info") or {}).get("vm"))
                    or ""
                ).strip()[:200]
                if vm_detected:
                    self.log_event(
                        slot,
                        fresh_cand,
                        "VIRTUAL_MACHINE_BLOCKED",
                        {"detail": f"Exam start blocked inside virtual machine: {vm_detected}", "vm": vm_detected},
                        source="SERVER",
                    )
                    raise ServiceError(
                        403,
                        f"Virtual machines, emulators, and containers are strictly prohibited ({vm_detected}). "
                        "Close the virtual machine and restart the examination directly on your physical host OS.",
                    )
            if pres.get("agent_online") and (
                agent_info.get("remote_session") or agent_info.get("mirroring_drivers")
            ):
                remote_desc = str(
                    agent_info.get("remote_session")
                    or ", ".join(agent_info.get("mirroring_drivers") or [])
                    or "Active remote desktop / screen mirroring session"
                )[:200]
                self.log_event(
                    slot,
                    fresh_cand,
                    "REMOTE_SESSION_DETECTED",
                    {"detail": f"Blocked start during active remote desktop / screen mirroring: {remote_desc}"},
                    source="SERVER",
                )
                raise ServiceError(
                    403,
                    f"Remote desktop, screen sharing, or virtual display mirroring is active ({remote_desc}). "
                    "Disconnect all remote access and phone mirroring tools before starting.",
                )
            if fresh_cand["status"] == "ACTIVE" and fresh_cand.get("start_time"):
                return fresh_cand
            if slot.get("scheduled_start"):
                st = parse_ts(slot["scheduled_start"])
                if st and _now() < st:
                    raise ServiceError(403, f"The exam starts at {st.isoformat()}.")
            if (
                fresh_cand["status"] == "REGISTERED"
                and slot.get("late_entry_mins") is not None
                and int(slot.get("late_entry_mins") or 0) > 0
                and slot.get("launched_at")
            ):
                launched = parse_ts(slot["launched_at"])
                sched = parse_ts(slot.get("scheduled_start")) if slot.get("scheduled_start") else None
                anchor = max(launched, sched) if (launched and sched) else launched
                if (
                    anchor
                    and (_now() - anchor).total_seconds()
                    > int(slot["late_entry_mins"]) * 60
                ):
                    raise ServiceError(
                        403, "Late entry window has closed. Contact the invigilator."
                    )
            if slot.get("require_agent"):
                if not pres["agent_online"]:
                    raise ServiceError(
                        412,
                        "The security agent is not running on this workstation. Run the kiosk launcher first.",
                    )
                if agent_info.get("sanitized") is False:
                    raise ServiceError(
                        412,
                        "Prohibited applications are still closing on your workstation. Please wait a moment until cleanup completes.",
                    )
            cand = self._update_candidate(
                slot["id"],
                fresh_cand["roll_number"],
                {"status": "ACTIVE", "start_time": utcnow()},
            )
            self.ensure_starter_files(slot, cand)
            self.log_event(
                slot,
                cand,
                "EXAM_STARTED",
                {"detail": "Candidate started the exam."},
                source="SERVER",
            )
            hub.publish_faculty(
                "candidate_changed",
                slot["id"],
                roll_number=cand["roll_number"],
                status="ACTIVE",
                online=bool(pres.get("browser_online")),
                agent_online=bool(pres.get("agent_online")),
            )
            return cand

    def student_state(self, slot, cand) -> Dict[str, Any]:
        langs = slot.get("allowed_languages") or []
        stu_email = ""
        stu_pic = ""
        try:
            stu_rows = repo.select(
                "academic_students",
                {"roll_number": cand["roll_number"]},
                columns="email,profile_pic_b64",
                limit=1,
            )
            if stu_rows:
                stu_email = stu_rows[0].get("email") or ""
                stu_pic = stu_rows[0].get("profile_pic_b64") or ""
        except Exception:
            pass
        return {
            "roll_number": cand["roll_number"],
            "full_name": cand["full_name"],
            "email": stu_email,
            "profile_pic_b64": stu_pic,
            "assigned_set": cand["assigned_set"],
            "status": cand["status"],
            "is_locked": cand["is_locked"],
            "lock_reason": cand.get("lock_reason", ""),
            "is_paused": cand["is_paused"],
            "violation_points": cand.get("violation_points", 0),
            "max_violations": slot.get("max_violations", 10),
            "timing": self.timing(slot, cand),
            "slot": {
                "id": slot["id"],
                "exam_lab_id": slot["exam_lab_id"],
                "exam_title": slot["exam_title"],
                "subject_name": slot.get("subject_name", ""),
                "subject_code": slot.get("subject_code", ""),
                "faculty_in_charge": slot.get("faculty_in_charge", ""),
                "duration_mins": slot["duration_mins"],
                "instructions": slot.get("instructions", ""),
                "status": slot["status"],
                "room": slot.get("room", ""),
                "allowed_languages": langs,
                "sql_dialect": slot.get("sql_dialect", "mysql"),
                "require_agent": slot.get("require_agent", False),
                "auto_lock": bool(slot.get("auto_lock", True)),
                "block_vm": bool(slot.get("block_vm", True)),
                "enable_camera_proctoring": bool(slot.get("enable_camera_proctoring", True)),
                "audio_proctoring": bool(slot.get("audio_proctoring", False)),
                "allow_file_create": slot.get("allow_file_create", True),
                "allow_code_completion": bool(slot.get("allow_code_completion", True)),
                "exam_type": slot.get("exam_type", "LAB"),
                "allow_viva_pause": (
                    bool(slot.get("allow_viva_pause", True))
                    if slot.get("exam_type", "LAB") == "LAB"
                    else False
                ),
                "has_viva_password": (
                    bool(slot.get("viva_password"))
                    if slot.get("exam_type", "LAB") == "LAB"
                    else False
                ),
                "shuffle_questions": bool(slot.get("shuffle_questions", True)),
                "shuffle_options": bool(slot.get("shuffle_options", True)),
                "negative_marking": bool(slot.get("negative_marking", False)),
                "negative_factor": float(slot.get("negative_factor", 0.25) or 0.25),
            },
            "mcq_responses": cand.get("mcq_responses") or {},
            "anomalies": self.get_student_anomalies(slot["id"], cand["roll_number"], limit=100),
        }

    def get_student_anomalies(
        self, slot_id: str, roll_number: str, limit: int = 100
    ) -> List[Dict[str, Any]]:
        clean_roll = (roll_number or "").strip().upper()
        rows = repo.select(
            "security_telemetry",
            [("slot_id", "eq", slot_id), ("roll_number", "eq", clean_roll)],
            order=[("timestamp", True)],
            limit=min(max(int(limit or 100), 1), 500),
        )
        out: List[Dict[str, Any]] = []
        for r in rows:
            sev = str(r.get("severity") or "INFO").upper()
            pts = int(r.get("points") or 0)
            if sev == "INFO" and pts <= 0:
                continue
            det = r.get("details") if isinstance(r.get("details"), dict) else {}
            ev = str(r.get("event_type") or "")
            lbl = str(det.get("label") or EVENT_RULES.get(ev, (sev, pts, ev.replace("_", " ").title()))[2] or ev)
            app_name = str(det.get("app_name") or det.get("process") or "").strip()[:120]
            win_title = str(det.get("window_title") or "").strip()[:180]
            reason = str(det.get("detail") or det.get("reason") or lbl).strip()[:240]
            out.append(
                {
                    "id": r.get("id") or "",
                    "event_type": ev,
                    "label": lbl,
                    "severity": sev,
                    "points": pts,
                    "app_name": app_name,
                    "window_title": win_title,
                    "reason": reason,
                    "timestamp": r.get("timestamp") or "",
                }
            )
            if len(out) >= limit:
                break
        return out

    # ------------------------------------------------------------------ guards
    def _assert_can_work_row(self, slot, fresh: Dict[str, Any], action: str = "edit") -> None:
        if slot["status"] != "LAUNCHED":
            raise ServiceError(403, "The examination is not live.")
        if fresh["status"] in ("SUBMITTED", "COMPLETED", "TERMINATED"):
            raise ServiceError(
                403, "You have already submitted. Examination is sealed."
            )
        if fresh["status"] != "ACTIVE":
            raise ServiceError(403, "Start the exam first.")
        if fresh["is_locked"]:
            self.log_event(
                slot,
                fresh,
                "ACTION_WHILE_LOCKED",
                {"detail": f"Tried to {action} while locked."},
                source="SERVER",
            )
            raise ServiceError(423, "Your workstation is locked by the invigilator.")
        if fresh["is_paused"]:
            raise ServiceError(423, "Your exam is paused for viva voce.")
        if self.is_time_over(slot, fresh, grace=SUBMIT_GRACE_SECONDS):
            raise ServiceError(410, "Examination time is over.")
        if slot.get("require_agent") or slot.get("block_vm", True):
            from main_state import presence

            pres = presence.get(slot["id"], fresh["roll_number"])
            agent_info = pres.get("agent_info") or {}
            if slot.get("block_vm", True):
                vm_detected = str(
                    agent_info.get("vm")
                    or ((fresh.get("agent_info") or {}).get("vm"))
                    or ""
                ).strip()
                if vm_detected:
                    raise ServiceError(
                        403,
                        f"Virtual machine environment detected ({vm_detected}). Examinations cannot proceed inside a VM or container.",
                    )
            if pres.get("agent_online") and (
                agent_info.get("remote_session") or agent_info.get("mirroring_drivers")
            ):
                raise ServiceError(
                    403,
                    "Active remote desktop, screen sharing, or phone mirroring session detected. Disconnect remote access to continue.",
                )
            if slot.get("require_agent") and not pres["agent_online"]:
                raise ServiceError(
                    412,
                    "Security agent is offline. You cannot work without the proctoring agent active.",
                )

    def assert_can_work(self, slot, cand, action: str = "edit") -> None:
        fresh = (
            self.get_candidate(
                slot["id"], cand["roll_number"], fresh=False, max_age=1.0
            )
            or cand
        )
        self._assert_can_work_row(slot, fresh, action)

    # ------------------------------------------------------------------ drafts
    def ensure_starter_files(self, slot, cand) -> None:
        existing_rows = repo.select(
            "code_drafts",
            {"slot_id": slot["id"], "roll_number": cand["roll_number"]},
            columns="file_path",
        )
        existing_paths = {d["file_path"] for d in existing_rows if d.get("file_path")}
        qs = repo.select(
            "question_sets", {"id": f"{slot['id']}:{cand['assigned_set']}"}, limit=1
        )
        files = (qs[0].get("files") if qs else None) or []
        now = utcnow()
        rows = []
        cand_active = str(cand.get("status") or "").upper() == "ACTIVE"
        for f in files:
            if not isinstance(f, dict):
                continue
            if f.get("is_question_paper") or f.get("file_path") == PAPER_PDF_SENTINEL:
                continue
            try:
                path = safe_rel_path(f["file_path"])
            except (ValueError, KeyError):
                continue
            # Never resurrect editable files deleted by an already-active student,
            # but always ensure missing read-only datasets or pre-start starter files exist.
            if path in existing_paths:
                continue
            if cand_active and existing_paths and not f.get("read_only"):
                continue
            rows.append(
                {
                    "id": _id("d"),
                    "slot_id": slot["id"],
                    "roll_number": cand["roll_number"],
                    "file_path": path,
                    "file_content": f.get("file_content", ""),
                    "is_directory": False,
                    "updated_at": now,
                }
            )
        if rows:
            repo.upsert("code_drafts", rows, "slot_id,roll_number,file_path")

    def get_drafts(self, slot_id: str, roll: str) -> List[Dict[str, Any]]:
        return repo.select(
            "code_drafts",
            {"slot_id": slot_id, "roll_number": roll.upper()},
            order=[("file_path", False)],
        )

    def save_drafts(
        self,
        slot,
        cand,
        files: List[Dict[str, Any]],
        keystrokes: int = 0,
        bypass_lock: bool = False,
    ) -> Dict[str, Any]:
        with self.lock_for(slot["id"], cand["roll_number"]):
            fresh_slot = self.get_slot(slot["id"], use_cache=True) or slot
            fresh_cand = (
                self.get_candidate(
                    fresh_slot["id"], cand["roll_number"], fresh=True
                )
                or cand
            )
            if bypass_lock and fresh_cand.get("is_locked"):
                cand_for_check = dict(fresh_cand, is_locked=False)
                self._assert_can_work_row(fresh_slot, cand_for_check, "save files")
            else:
                self._assert_can_work_row(fresh_slot, fresh_cand, "save files")
            slot = fresh_slot
            cand = fresh_cand
            if not files:
                return {"saved": 0}
            if len(files) > MAX_FILES_PER_WORKSPACE:
                raise ServiceError(
                    400, f"Workspace file limit ({MAX_FILES_PER_WORKSPACE}) exceeded."
                )
            if not slot.get("allow_file_create", True):
                existing_paths = {
                    d["file_path"]
                    for d in self.get_drafts(slot["id"], cand["roll_number"])
                }
            else:
                existing_paths = None
            from security import validate_upload_file

            read_only = self._read_only_paths(slot, cand)
            rows, now = [], utcnow()
            for f in files:
                raw_fp = str(f.get("file_path") or "").strip().lstrip("/")
                if raw_fp in ("__preview__", "__idle_scratch__"):
                    continue
                try:
                    path = safe_rel_path(f.get("file_path", ""))
                except ValueError as exc:
                    raise ServiceError(400, f"{f.get('file_path')}: {exc}")
                if path in read_only:
                    continue
                content = f.get("file_content")
                if content is None:
                    content = ""
                elif not isinstance(content, str):
                    raise ServiceError(400, f"{path}: file_content must be a string.")
                if not f.get("is_directory"):
                    try:
                        validate_upload_file(path, content, max_size_kb=MAX_FILE_SIZE_KB)
                    except ValueError as exc:
                        raise ServiceError(400, f"{path}: {exc}")
                if (
                    not f.get("is_directory")
                    and detect_language(path) != "unknown"
                    and not self.language_allowed(slot, path)
                ):
                    raise ServiceError(
                        403, f"{path}: this language is not permitted in this exam."
                    )
                if existing_paths is not None and path not in existing_paths:
                    raise ServiceError(
                        403, "Creating new files is disabled for this exam."
                    )
                if len(content.encode("utf-8")) > MAX_FILE_SIZE_KB * 1024:
                    raise ServiceError(413, f"{path} exceeds {MAX_FILE_SIZE_KB} KB.")
                rows.append(
                    {
                        "slot_id": slot["id"],
                        "roll_number": cand["roll_number"],
                        "file_path": path,
                        "file_content": content,
                        "is_directory": bool(f.get("is_directory", False)),
                        "updated_at": now,
                    }
                )
            # De-duplicate rows by file_path (keeping the latest occurrence)
            deduped = {}
            for r in rows:
                deduped[r["file_path"]] = r
            rows = list(deduped.values())
            if not rows:
                return {"saved": 0}
            # keep stable ids and enforce case-insensitive / file-vs-folder collision safety
            existing_rows = repo.select(
                "code_drafts",
                {"slot_id": slot["id"], "roll_number": cand["roll_number"]},
                columns="id,file_path,is_directory",
            )
            existing = {d["file_path"]: d["id"] for d in existing_rows}
            existing_is_dir = {d["file_path"]: bool(d.get("is_directory")) for d in existing_rows}
            lower_to_path = {d["file_path"].lower(): d["file_path"] for d in existing_rows}
            existing_files_low = {
                d["file_path"].lower()
                for d in existing_rows
                if not bool(d.get("is_directory"))
            }
            existing_dirs_low = {
                d["file_path"].lower()
                for d in existing_rows
                if bool(d.get("is_directory"))
            }
            for r in rows:
                p_cur = r["file_path"]
                p_low = p_cur.lower()
                if not bool(r["is_directory"]):
                    existing_files_low.add(p_low)
                else:
                    existing_dirs_low.add(p_low)
                if "/" in p_cur:
                    anc = ""
                    for seg in p_cur.split("/")[:-1]:
                        anc = f"{anc}/{seg}" if anc else seg
                        existing_dirs_low.add(anc.lower())
            for r in rows:
                p_cur = r["file_path"]
                p_low = p_cur.lower()
                if p_low in lower_to_path and lower_to_path[p_low] != p_cur:
                    raise ServiceError(
                        409,
                        f"{p_cur}: conflicts with existing path '{lower_to_path[p_low]}' (case-insensitive collision).",
                    )
                if p_cur in existing_is_dir and existing_is_dir[p_cur] != bool(r["is_directory"]):
                    raise ServiceError(
                        409,
                        f"{p_cur}: cannot create a {'folder' if r['is_directory'] else 'file'} with the same path as an existing {'file' if not r['is_directory'] else 'folder'}.",
                    )
                if "/" in p_low:
                    anc_low = ""
                    for seg_low in p_low.split("/")[:-1]:
                        anc_low = f"{anc_low}/{seg_low}" if anc_low else seg_low
                        if anc_low in existing_files_low:
                            raise ServiceError(
                                409,
                                f"{p_cur}: parent path '{anc_low}' collides with an existing file.",
                            )
                if bool(r["is_directory"]):
                    child_prefix = f"{p_low}/"
                    if any(fp.startswith(child_prefix) for fp in existing_files_low) or any(
                        dp.startswith(child_prefix) for dp in existing_dirs_low
                    ):
                        # Only valid if parent directory isn't replacing an existing file (checked above)
                        pass
                else:
                    child_prefix = f"{p_low}/"
                    if any(
                        dp == p_low or dp.startswith(child_prefix)
                        for dp in existing_dirs_low
                    ) or any(fp.startswith(child_prefix) for fp in existing_files_low):
                        raise ServiceError(
                            409,
                            f"{p_cur}: file path collides with an existing directory or nested path.",
                        )
                lower_to_path[p_low] = p_cur
            if (
                len(set(existing) | {r["file_path"] for r in rows})
                > MAX_FILES_PER_WORKSPACE
            ):
                raise ServiceError(
                    400, f"Workspace file limit ({MAX_FILES_PER_WORKSPACE}) reached."
                )
            for r in rows:
                r["id"] = existing.get(r["file_path"]) or _id("d")
            repo.upsert("code_drafts", rows, "slot_id,roll_number,file_path")
            self._maybe_snapshot(slot["id"], cand["roll_number"], rows)
            upd = {"last_seen_at": now}
            if keystrokes:
                upd["keystrokes"] = int(cand.get("keystrokes") or 0) + max(
                    0, min(int(keystrokes), 20000)
                )
            self._update_candidate(slot["id"], cand["roll_number"], upd)
            with self._cache_lock:
                sid_clean = str(slot["id"]).strip()
                self._summary_cache.pop(sid_clean, None)
                self._slots_overview_cache = None
                self._cand_names_cache.pop(sid_clean, None)
            all_non_dir = {
                d["file_path"]
                for d in existing_rows
                if not bool(d.get("is_directory"))
            } | {
                r["file_path"]
                for r in rows
                if not bool(r.get("is_directory"))
            }
            hub.publish_faculty(
                "draft_saved",
                slot["id"],
                roll_number=cand["roll_number"],
                files=[r["file_path"] for r in rows],
                total_draft_files=len(all_non_dir),
            )
            return {"saved": len(rows), "saved_at": now}

    def _read_only_paths(self, slot, cand) -> set:
        rk = (slot["id"], cand["assigned_set"])
        with self._cache_lock:
            cached = self._ro_paths_cache.get(rk)
            if cached is not None:
                return set(cached)
        qs = repo.select(
            "question_sets", {"id": f"{slot['id']}:{cand['assigned_set']}"}, limit=1
        )
        paths = {
            f["file_path"]
            for f in ((qs[0].get("files") if qs else None) or [])
            if isinstance(f, dict) and f.get("read_only") and not f.get("is_question_paper") and f.get("file_path") != PAPER_PDF_SENTINEL
        }
        letter = (str(cand.get("assigned_set") or "SET_A").split("_")[-1] or "A").upper()
        paths.add(f"Question_Paper_Set_{letter}.pdf")
        paths.add(f"Question_Paper_Set_{letter}.txt")
        paths.add(PAPER_PDF_SENTINEL)
        with self._cache_lock:
            if len(self._ro_paths_cache) > 4000:
                self._ro_paths_cache.clear()
            self._ro_paths_cache[rk] = set(paths)
        return paths

    def _maybe_snapshot(
        self, slot_id: str, roll: str, rows: List[Dict[str, Any]]
    ) -> None:
        now = time.time()
        snaps = []
        with self._snapshot_lock:
            if len(self._last_snapshot) >= 8192:
                self._last_snapshot.clear()
            for r in rows:
                if r.get("is_directory"):
                    continue
                key = (slot_id, roll, r["file_path"])
                last = self._last_snapshot.get(key)
                size = len(r["file_content"])
                if (
                    last
                    and now - last[0] < SNAPSHOT_INTERVAL_SECONDS
                    and abs(size - last[1]) < 400
                ):
                    continue
                if (
                    last
                    and last[1] == size
                    and now - last[0] < SNAPSHOT_INTERVAL_SECONDS * 4
                ):
                    continue
                self._last_snapshot[key] = (now, size)
                snaps.append(
                    {
                        "id": _id("s"),
                        "slot_id": slot_id,
                        "roll_number": roll,
                        "file_path": r["file_path"],
                        "file_content": r["file_content"],
                        "size_chars": size,
                        "created_at": utcnow(),
                    }
                )
        if snaps:
            try:
                repo.insert("code_snapshots", snaps)
            except Exception as exc:
                print(f"[SNAPSHOT WARNING] {exc}")

    def delete_draft(self, slot, cand, path: str) -> None:
        with self.lock_for(slot["id"], cand["roll_number"]):
            slot = self.get_slot(slot["id"], use_cache=False) or slot
            fresh_cand = (
                self.get_candidate(slot["id"], cand["roll_number"], fresh=True) or cand
            )
            self.assert_can_work(slot, fresh_cand, "delete a file")
            if not slot.get("allow_file_create", True):
                raise ServiceError(
                    403,
                    "Deleting workspace files is disabled for this exam.",
                )
            cand = fresh_cand
            path = safe_rel_path(path)
            ro_paths = self._read_only_paths(slot, cand)
            if any(ro == path or ro.startswith(path + "/") for ro in ro_paths):
                raise ServiceError(
                    403,
                    "This file is provided by the question paper and cannot be deleted.",
                )
            drafts = self.get_drafts(slot["id"], cand["roll_number"])
            to_delete = [
                d["file_path"]
                for d in drafts
                if d["file_path"] == path or d["file_path"].startswith(path + "/")
            ]
            if to_delete:
                repo.delete(
                    "code_drafts",
                    [
                        ("slot_id", "eq", slot["id"]),
                        ("roll_number", "eq", cand["roll_number"]),
                        ("file_path", "in", to_delete),
                    ],
                )
            with self._cache_lock:
                self._summary_cache.pop(slot["id"], None)

    def rename_draft(self, slot, cand, old: str, new: str) -> None:
        with self.lock_for(slot["id"], cand["roll_number"]):
            slot = self.get_slot(slot["id"], use_cache=False) or slot
            fresh_cand = (
                self.get_candidate(slot["id"], cand["roll_number"], fresh=True) or cand
            )
            self.assert_can_work(slot, fresh_cand, "rename a file")
            if not slot.get("allow_file_create", True):
                raise ServiceError(
                    403,
                    "Renaming workspace files is disabled for this exam.",
                )
            cand = fresh_cand
            old, new = safe_rel_path(old), safe_rel_path(new)
            if old == new:
                return
            if new.startswith(old + "/"):
                raise ServiceError(400, "Cannot move a directory inside itself.")
            ro_paths = self._read_only_paths(slot, cand)
            if any(ro == old or ro.startswith(old + "/") for ro in ro_paths):
                raise ServiceError(403, "Question-paper files cannot be renamed.")
            drafts = self.get_drafts(slot["id"], cand["roll_number"])
            old_matches = [
                d for d in drafts
                if d["file_path"] == old or d["file_path"].startswith(old + "/")
            ]
            if not old_matches:
                raise ServiceError(404, f"{old} not found.")
            is_dir_move = any(
                d.get("is_directory") or d["file_path"].startswith(old + "/")
                for d in old_matches
            )
            if not is_dir_move and detect_language(new) != "unknown" and not self.language_allowed(slot, new):
                raise ServiceError(
                    403, f"{new}: this language is not permitted in this exam."
                )
            paths = {d["file_path"] for d in drafts}
            old_subtree = {d["file_path"] for d in old_matches}
            other_paths = [p for p in paths if p not in old_subtree]
            new_low = new.lower()
            if any(p == new or p.startswith(new + "/") for p in paths) or any(
                p.lower() == new_low or p.lower().startswith(new_low + "/")
                for p in other_paths
            ):
                raise ServiceError(409, f"{new} already exists.")
            moved = []
            old_paths = []
            for d in old_matches:
                p = d["file_path"]
                old_paths.append(p)
                np = new + p[len(old) :]
                if not d.get("is_directory") and detect_language(np) != "unknown" and not self.language_allowed(slot, np):
                    raise ServiceError(
                        403, f"{np}: this language is not permitted in this exam."
                    )
                moved.append(
                    {
                        "id": _id("d"),
                        "slot_id": slot["id"],
                        "roll_number": cand["roll_number"],
                        "file_path": np,
                        "file_content": d["file_content"],
                        "is_directory": d["is_directory"],
                        "updated_at": utcnow(),
                    }
                )
            repo.upsert("code_drafts", moved, "slot_id,roll_number,file_path")
            repo.delete(
                "code_drafts",
                [
                    ("slot_id", "eq", slot["id"]),
                    ("roll_number", "eq", cand["roll_number"]),
                    ("file_path", "in", old_paths),
                ],
            )
            with self._cache_lock:
                self._summary_cache.pop(slot["id"], None)

    def snapshots(
        self, slot_id: str, roll: str, file_path: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        clean_roll = (roll or "").strip().upper()
        where: List = [("slot_id", "eq", slot_id), ("roll_number", "eq", clean_roll)]
        if file_path:
            where.append(("file_path", "eq", file_path))
        return repo.select(
            "code_snapshots", where, order=[("created_at", False)], limit=600
        )

    # ------------------------------------------------------------------ telemetry
    _RESTRICTED_KEY_BURST_EVENTS = frozenset({
        "KEYBOARD_TRAP_BLOCKED",
        "KEYBOARD_TRAP",
        "TAB_SWITCH_ATTEMPT",
        "WINDOWS_KEY_ATTEMPT",
        "SHORTCUT_BLOCKED",
        "BROWSER_SHORTCUT_BLOCKED",
        "FUNCTION_KEY_ATTEMPT",
    })

    def _maybe_escalate_restricted_key_burst(
        self,
        slot: Dict[str, Any],
        cand: Dict[str, Any],
        event_type: str,
        details: Dict[str, Any],
        *,
        is_active_exam: bool,
        is_locked_state: bool,
        now: float,
        ip: str = "",
    ) -> None:
        if not is_active_exam or is_locked_state or event_type not in self._RESTRICTED_KEY_BURST_EVENTS:
            return
        bkey = (str(slot["id"]), str(cand["roll_number"]))
        raw_desc = str(details.get("detail") or event_type).strip()[:60]
        escalate_payload: Optional[Dict[str, Any]] = None
        with self._throttle_lock:
            if len(self._key_burst_history) >= 4096:
                self._key_burst_history.clear()
                self._key_burst_last_escalated.clear()
            hist = [item for item in self._key_burst_history.get(bkey, []) if (now - item[0]) <= 45.0]
            hist.append((now, raw_desc))
            self._key_burst_history[bkey] = hist
            last_esc = self._key_burst_last_escalated.get(bkey, 0.0)
            if len(hist) >= 5 and (now - last_esc) >= 45.0:
                self._key_burst_last_escalated[bkey] = now
                count = len(hist)
                seen: List[str] = []
                for _, d in hist:
                    if d not in seen:
                        seen.append(d)
                sample = ", ".join(seen[:4])
                self._key_burst_history[bkey] = []
                escalate_payload = {
                    "count": count,
                    "window_seconds": 45,
                    "recent_attempts": sample,
                    "detail": f"Candidate repeatedly pressed restricted keys/shortcuts ({count} times in 45s): {sample} — invigilator review/action recommended.",
                }
        if escalate_payload:
            self.log_event(
                slot,
                cand,
                "REPEATED_RESTRICTED_KEY_ATTEMPTS",
                escalate_payload,
                source="SERVER",
                ip=ip,
            )

    def _maybe_notify_blocked_action(
        self,
        slot_id: str,
        roll: str,
        event_type: str,
        details: Dict[str, Any],
        label: str,
        *,
        source: str,
        is_active: bool,
        is_locked: bool,
        now: float,
    ) -> None:
        if source != "AGENT" or not is_active or is_locked or event_type not in _NOTIFY_BLOCKED_EVENTS:
            return
        is_continuous = bool(details.get("continuous"))
        has_switch_count = details.get("switch_warning_count") is not None
        key = (slot_id, roll, is_continuous)
        cooldown = 0.8 if has_switch_count else (2.5 if is_continuous else 0.9)
        with self._throttle_lock:
            if len(self._blocked_notify_throttle) >= 8192:
                self._blocked_notify_throttle.clear()
            if now - self._blocked_notify_throttle.get(key, 0.0) < cooldown:
                return
            self._blocked_notify_throttle[key] = now
        warn_msg = (
            str(details.get("warn_text") or "").strip()
            or str(details.get("detail") or "").strip()
            or _NOTIFY_BLOCKED_DEFAULTS.get(event_type, f"{label}.")
        )[:220]
        hub.send_student(
            slot_id,
            roll,
            "blocked_action",
            blocked_event=event_type,
            detail=warn_msg,
            is_function_key=(event_type == "FUNCTION_KEY_ATTEMPT"),
            continuous=is_continuous,
            platform=str(details.get("platform") or ""),
            switch_warning_count=details.get("switch_warning_count"),
            agent_spoken=bool(details.get("agent_spoken")),
        )

    def log_event(
        self,
        slot,
        cand,
        event_type: str,
        details: Any = None,
        source: str = "BROWSER",
        ip: str = "",
    ) -> Dict[str, Any]:
        event_type = (event_type or "").strip().upper()
        if not _EVENT_NAME.match(event_type):
            event_type = "UNKNOWN_EVENT"
        if source not in ("SERVER", "FACULTY", "INVIGILATOR") and event_type in _SERVER_ONLY_EVENTS:
            if not isinstance(details, dict):
                details = {"raw": str(details)[:200] if details is not None else ""}
            details = {**details, "attempted_event": event_type, "spoofed_source": source}
            event_type = "CLIENT_SPOOFED_EVENT"
        severity, points, label = EVENT_RULES.get(
            event_type, ("MEDIUM", 1, event_type.replace("_", " ").title())
        )
        if not isinstance(details, dict):
            details = {"detail": str(details)[:500] if details is not None else ""}
        details = {
            k: (v if isinstance(v, (int, float, bool)) or v is None else str(v)[:500])
            for k, v in list(details.items())[:20]
        }
        details["label"] = label
        _fg_app_raw = str(
            details.get("app_name")
            or details.get("process")
            or ""
        ).strip()
        _fg_title_raw = str(details.get("window_title") or "").strip()
        if _fg_app_raw:
            details["app_name"] = _fg_app_raw[:120]
        if _fg_title_raw:
            details["window_title"] = _fg_title_raw[:200]
        roll = cand["roll_number"]
        if event_type in (
            "FOREGROUND_APP_CHANGED",
            "BLACKLISTED_WINDOW_DETECTED",
            "BLACKLISTED_PROCESS_DETECTED",
        ):
            _fg_key_sig = f"{_fg_app_raw}|{_fg_title_raw}".strip().lower()[:60]
            tkey = (slot["id"], roll, event_type, _fg_key_sig)
        else:
            tkey = (slot["id"], roll, event_type)
        now = time.time()
        _POINT_EVENT_COOLDOWN_SEC = {
            "WINDOW_BLUR": 10.0,
            "TAB_SWITCH": 10.0,
            "TAB_SWITCH_RETURN": 10.0,
            "FOREGROUND_APP_CHANGED": 10.0,
            "WINDOW_MINIMIZED": 10.0,
            "CAMERA_BLOCKED": 25.0,
            "NO_FACE": 25.0,
            "MULTIPLE_FACES": 20.0,
            "LOOKING_AWAY": 20.0,
            "AUDIO_ANOMALY": 20.0,
            "VOICE_DETECTED": 20.0,
            "BLACKLISTED_PROCESS_DETECTED": 90.0,
            "BLACKLISTED_WINDOW_DETECTED": 60.0,
            "MULTIPLE_MONITORS_DETECTED": 60.0,
            "MULTI_MONITOR": 60.0,
            "MULTIPLE_MONITORS": 60.0,
            "DEVTOOLS_OPEN": 60.0,
            "DEVTOOLS_OPENED": 60.0,
            "DEVTOOLS_ATTEMPT": 15.0,
            "EXTENSION_DETECTED": 120.0,
            "BLUETOOTH_AUDIO_BLOCKED": 45.0,
            "VIRTUAL_DISPLAY_DETECTED": 120.0,
            "REMOTE_SESSION_DETECTED": 120.0,
            "LOCKDOWN_THRESHOLD_EXCEEDED": 60.0,
            "CLIPBOARD_BURST": 15.0,
            "VIRTUAL_DESKTOP_SWITCH_DETECTED": 10.0,
            "USB_STORAGE_CONNECTED": 30.0,
            "HOSTS_FILE_TAMPERED": 60.0,
            "HOSTS_TAMPERING_DETECTED": 60.0,
            "VIRTUAL_AUDIO_DETECTED": 60.0,
            "PAGE_UNLOAD": 15.0,
            "NETWORK_OFFLINE": 20.0,
            "PRINT_ATTEMPT": 15.0,
            "SCREENSHOT_ATTEMPT": 15.0,
            "SCREENSHOT_ATTEMPT_BLOCKED": 15.0,
        }
        _FOCUS_FAMILY = ("WINDOW_BLUR", "TAB_SWITCH", "TAB_SWITCH_RETURN", "FOREGROUND_APP_CHANGED", "WINDOW_MINIMIZED")
        _MONITOR_FAMILY = ("MULTI_MONITOR", "MULTIPLE_MONITORS", "MULTIPLE_MONITORS_DETECTED")
        _is_mac_switch_warn = (
            isinstance(details, dict)
            and details.get("platform") == "macos"
            and int(details.get("switch_warning_count") or 0) > 0
        )
        dedup_zero_points = False

        client_ip = (
            ip
            or (cand.get("last_ip") if isinstance(cand, dict) else "")
            or (details.get("ip") if isinstance(details, dict) else "")
            or (details.get("client_ip") if isinstance(details, dict) else "")
            or ""
        )
        locked_now = False
        now_ts = utcnow()
        row: Dict[str, Any] = {}
        with self.lock_for(slot["id"], roll):
            fresh_slot = self.get_slot(slot["id"], use_cache=True) or slot
            fresh = self.get_candidate(slot["id"], roll, fresh=True) or cand
            is_locked_state = bool(fresh.get("is_locked"))
            if event_type == "BULK_INSERT":
                return {
                    "throttled": True,
                    "is_locked": is_locked_state,
                    "violation_points": fresh.get("violation_points", 0),
                }
            if is_locked_state and event_type in (
                "WINDOW_BLUR",
                "WINDOW_BLUR_RETURN",
                "FOREGROUND_APP_CHANGED",
                "WINDOW_MINIMIZED",
                "VIRTUAL_DESKTOP_SWITCH_DETECTED",
                "LOCKDOWN_THRESHOLD_EXCEEDED",
                "TAB_SWITCH",
                "TAB_SWITCH_RETURN",
            ):
                return {
                    "throttled": True,
                    "is_locked": True,
                    "violation_points": fresh.get("violation_points", 0),
                }

            if event_type == "CAMERA_HARDWARE_ABSENT":
                ai = dict(fresh.get("agent_info") or {})
                if ai.get("has_camera") is not False:
                    ai["has_camera"] = False
                    self._update_candidate(slot["id"], roll, {"agent_info": ai})
                    fresh["agent_info"] = ai

            if event_type in ("CAMERA_BLOCKED", "NO_FACE", "MULTIPLE_FACES", "LOOKING_AWAY"):
                if not bool(fresh_slot.get("enable_camera_proctoring", True)):
                    return {
                        "throttled": True,
                        "suppressed": True,
                        "reason": "camera_proctoring_disabled",
                        "is_locked": is_locked_state,
                        "violation_points": fresh.get("violation_points", 0),
                    }
                cand_ai = fresh.get("agent_info") or {}
                if (isinstance(details, dict) and details.get("has_camera") is False) or (
                    isinstance(cand_ai, dict) and cand_ai.get("has_camera") is False
                ):
                    return {
                        "throttled": True,
                        "suppressed": True,
                        "reason": "no_camera_hardware",
                        "is_locked": is_locked_state,
                        "violation_points": fresh.get("violation_points", 0),
                    }

            if event_type in ("AUDIO_ANOMALY", "VOICE_DETECTED"):
                if not bool(fresh_slot.get("audio_proctoring", False)):
                    return {
                        "throttled": True,
                        "suppressed": True,
                        "reason": "audio_proctoring_disabled",
                        "is_locked": is_locked_state,
                        "violation_points": fresh.get("violation_points", 0),
                    }
                if self.is_slot_in_audio_grace(fresh_slot["id"]):
                    return {
                        "throttled": True,
                        "suppressed": True,
                        "reason": "slot_tts_grace",
                        "is_locked": is_locked_state,
                        "violation_points": fresh.get("violation_points", 0),
                    }

            try:
                import sys as _sys_ev
                try:
                    from main_state import presence as _pres_ev
                except ImportError:
                    from backend.main_state import presence as _pres_ev
                is_evac_early = _pres_ev.is_evacuated(slot["id"], roll)
                if not is_evac_early and "backend.main_state" in _sys_ev.modules:
                    is_evac_early = _sys_ev.modules["backend.main_state"].presence.is_evacuated(slot["id"], roll)
            except Exception:
                is_evac_early = False
            if not is_evac_early and isinstance(fresh.get("agent_info"), dict):
                is_evac_early = bool(fresh["agent_info"].get("evacuated", False))

            cand_status = fresh.get("status")
            _terminal_cand_statuses = (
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
                cand_status in _terminal_cand_statuses
                or (fresh_slot and fresh_slot.get("status") in ("COMPLETED", "ARCHIVED", "DELETED"))
                or is_evac_early
            ):
                if event_type in (
                    "AGENT_OFFLINE",
                    "HEARTBEAT_LOST",
                    "PAGE_UNLOAD",
                    "WINDOW_MINIMIZED",
                    "WINDOW_BLUR",
                    "WINDOW_BLUR_RETURN",
                    "FOREGROUND_APP_CHANGED",
                    "NETWORK_OFFLINE",
                    "LOCKDOWN_THRESHOLD_EXCEEDED",
                    "TAB_SWITCH",
                    "TAB_SWITCH_RETURN",
                    "AUDIO_ANOMALY",
                    "CAMERA_BLOCKED",
                    "AUDIO_BLOCKED",
                    "MULTIPLE_MONITORS_DETECTED",
                    "MULTI_MONITOR",
                    "EXTENDED_MONITOR_ADDED",
                    "EXTENDED_MONITOR_REMOVED",
                    "FULLSCREEN_EXIT",
                    "DEVTOOLS_OPENED",
                    "EXTENSION_DETECTED",
                    "AGENT_TERMINATED",
                    "MOUSE_LEFT_WINDOW",
                    "SCREENSHOT_ATTEMPT",
                    "PRINT_ATTEMPT",
                ):
                    return {
                        "throttled": True,
                        "is_locked": is_locked_state,
                        "violation_points": fresh.get("violation_points", 0),
                    }

            is_active_exam = (
                fresh.get("status") == "ACTIVE"
                and fresh_slot.get("status") == "LAUNCHED"
                and not fresh.get("is_paused")
                and not is_locked_state
            )

            _fg_proc = str(details.get("process") or "").strip().lower()
            _fg_detail = str(details.get("detail", "")).lower()
            is_benign_transition = (
                event_type == "FOREGROUND_APP_CHANGED"
                and source == "AGENT"
                and (
                    _fg_proc in ("applicationframehost.exe", "systemsettings.exe")
                    or (
                        _fg_proc == "explorer.exe"
                        and any(k in _fg_detail for k in ("program manager", "progman"))
                    )
                    or (
                        _fg_proc in ("cmd.exe", "conhost.exe", "windowsterminal.exe")
                        and any(
                            k in _fg_detail
                            for k in ("examproctor", "kiosk launcher", "uai lab exam", "uai exam kiosk")
                        )
                    )
                )
            )

            in_warmup_grace, warmup_remaining = self.exam_start_grace_remaining(fresh) if is_active_exam else (False, 0)
            if is_active_exam:
                self._maybe_notify_blocked_action(
                    slot["id"],
                    roll,
                    event_type,
                    details,
                    label,
                    source=source,
                    is_active=True,
                    is_locked=False,
                    now=now,
                )
                if not in_warmup_grace:
                    self._maybe_escalate_restricted_key_burst(
                        fresh_slot,
                        fresh,
                        event_type,
                        details,
                        is_active_exam=True,
                        is_locked_state=False,
                        now=now,
                        ip=ip,
                    )

            # Enforce cooldowns and cross-source focus/monitor dedup strictly after verifying active state
            # and benign transition exemptions so benign/paused/locked/suppressed events never trip or starve cooldowns.
            if not is_benign_transition:
                with self._throttle_lock:
                    _cooldown = float(_POINT_EVENT_COOLDOWN_SEC.get(event_type, 0.0) or 0.0)
                    if (
                        (source != "SERVER" or event_type in ("VIRTUAL_DISPLAY_DETECTED", "REMOTE_SESSION_DETECTED"))
                        and not _is_mac_switch_warn
                        and _cooldown > 0.0
                        and now - self._event_throttle.get(tkey, 0) < _cooldown
                    ):
                        return {
                            "throttled": True,
                            "is_locked": is_locked_state,
                            "violation_points": fresh.get("violation_points", 0),
                        }
                    if event_type == "VIRTUAL_CAMERA_DETECTED":
                        vcam_tkey = (
                            slot["id"],
                            roll,
                            "VIRTUAL_CAMERA_DETECTED",
                            str((details or {}).get("detail", "")).strip().lower()[:80],
                        )
                        if now - self._event_throttle.get(vcam_tkey, 0) < 300.0:
                            return {
                                "throttled": True,
                                "is_locked": is_locked_state,
                                "violation_points": fresh.get("violation_points", 0),
                            }
                        self._event_throttle[vcam_tkey] = now
                    if (
                        source != "SERVER"
                        and severity not in ("CRITICAL", "HIGH")
                        and points == 0
                        and now - self._event_throttle.get(tkey, 0) < 2.0
                    ):
                        return {
                            "throttled": True,
                            "is_locked": is_locked_state,
                            "violation_points": fresh.get("violation_points", 0),
                        }
                    if is_active_exam and not in_warmup_grace and points > 0 and event_type in _FOCUS_FAMILY and not _is_mac_switch_warn:
                        _fkey = (slot["id"], roll, "__FOCUS_POINT_DEDUP__")
                        if now - self._event_throttle.get(_fkey, 0) < 8.0:
                            dedup_zero_points = True
                        else:
                            self._event_throttle[_fkey] = now
                    elif is_active_exam and not in_warmup_grace and points > 0 and event_type in _MONITOR_FAMILY:
                        _mkey = (slot["id"], roll, "__MONITOR_POINT_DEDUP__")
                        if now - self._event_throttle.get(_mkey, 0) < 60.0:
                            dedup_zero_points = True
                        else:
                            self._event_throttle[_mkey] = now
                    if is_active_exam or points == 0:
                        if len(self._event_throttle) >= 8192:
                            self._event_throttle.clear()
                        self._event_throttle[tkey] = now

            effective_points = 0 if dedup_zero_points else (points if is_active_exam else 0)
            if dedup_zero_points and isinstance(details, dict):
                details["deduplicated_point_charge"] = True
            effective_severity = "INFO" if is_benign_transition else severity
            if (
                event_type == "INCIDENT_REPORT"
                and source == "INVIGILATOR"
                and isinstance(details, dict)
            ):
                _inc_sev = str(details.get("severity") or "").upper()
                if _inc_sev in ("LOW", "MEDIUM", "HIGH", "CRITICAL"):
                    effective_severity = _inc_sev
            if is_benign_transition:
                effective_points = 0
            elif (
                is_active_exam
                and source == "AGENT"
                and isinstance(details, dict)
                and details.get("platform") == "macos"
                and int(details.get("switch_warning_count") or 0) > 0
                and event_type in ("FOREGROUND_APP_CHANGED", "WINDOW_MINIMIZED")
            ):
                effective_severity = "CRITICAL"
                effective_points = max(int(effective_points or 0), 2)
            elif (
                is_active_exam
                and source == "SERVER"
                and event_type == "AGENT_OFFLINE"
                and isinstance(details, dict)
                and details.get("simultaneous_disconnect") is True
                and details.get("browser_online") is False
            ):
                # Browser also lost heartbeat (lid close / sleep / Wi-Fi cut) alongside the agent;
                # HEARTBEAT_LOST (+2) was already recorded, so avoid stacking +4 tampering points.
                effective_severity = "INFO"
                effective_points = 0

            if in_warmup_grace:
                # First 3-5 min exam-start grace window: pause anomaly point counting so startup
                # background apps flashing to foreground never penalize students, while still logging
                # and allowing client watchdogs to kill blacklisted processes immediately.
                effective_points = 0
                if event_type not in _WARMUP_PRESERVE_SEVERITY_EVENTS:
                    effective_severity = "INFO"
                if isinstance(details, dict):
                    details["warmup_grace_active"] = True
                    details["warmup_grace_remaining_s"] = int(warmup_remaining)

            try:
                import sys as _sys
                try:
                    from main_state import presence
                except ImportError:
                    from backend.main_state import presence
                is_evac = presence.is_evacuated(slot["id"], roll)
                if not is_evac and "backend.main_state" in _sys.modules:
                    is_evac = _sys.modules["backend.main_state"].presence.is_evacuated(slot["id"], roll)
            except Exception:
                is_evac = False
            if not is_evac and isinstance(fresh.get("agent_info"), dict):
                is_evac = bool(fresh["agent_info"].get("evacuated", False))

            cand_status = fresh.get("status")
            _terminal_cand_statuses = (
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
                cand_status in _terminal_cand_statuses
                or (fresh_slot and fresh_slot.get("status") in ("COMPLETED", "ARCHIVED", "DELETED"))
                or is_evac
            ):
                if event_type in (
                    "AGENT_OFFLINE",
                    "HEARTBEAT_LOST",
                    "PAGE_UNLOAD",
                    "WINDOW_MINIMIZED",
                    "WINDOW_BLUR",
                    "WINDOW_BLUR_RETURN",
                    "FOREGROUND_APP_CHANGED",
                    "NETWORK_OFFLINE",
                    "LOCKDOWN_THRESHOLD_EXCEEDED",
                    "TAB_SWITCH",
                    "TAB_SWITCH_RETURN",
                    "AUDIO_ANOMALY",
                    "CAMERA_BLOCKED",
                    "AUDIO_BLOCKED",
                    "MULTIPLE_MONITORS_DETECTED",
                    "MULTI_MONITOR",
                    "EXTENDED_MONITOR_ADDED",
                    "EXTENDED_MONITOR_REMOVED",
                    "FULLSCREEN_EXIT",
                    "DEVTOOLS_OPENED",
                    "EXTENSION_DETECTED",
                    "AGENT_TERMINATED",
                    "MOUSE_LEFT_WINDOW",
                    "SCREENSHOT_ATTEMPT",
                    "PRINT_ATTEMPT",
                ):
                    return {
                        "throttled": True,
                        "is_locked": is_locked_state,
                        "violation_points": fresh.get("violation_points", 0),
                    }
                if event_type not in (
                    "CONCURRENT_LOGIN",
                    "INVALID_ASSISTANT_PASSWORD",
                    "FORCE_SUBMITTED",
                    "AUTO_LOCKED",
                    "INCIDENT_REPORT",
                ):
                    effective_severity = "INFO"
                effective_points = 0

            _preserve_when_inactive = (
                "CONCURRENT_LOGIN",
                "INVALID_ASSISTANT_PASSWORD",
                "FORCE_SUBMITTED",
                "AUTO_LOCKED",
                "INCIDENT_REPORT",
            )
            _preserve_when_locked_or_paused = (
                "DEVTOOLS_OPEN",
                "DEVTOOLS_OPENED",
                "REMOTE_SESSION_DETECTED",
                "BLACKLISTED_PROCESS_DETECTED",
                "BLACKLISTED_WINDOW_DETECTED",
                "VIRTUAL_MACHINE_DETECTED",
                "VIRTUAL_MACHINE_BLOCKED",
                "USB_STORAGE_CONNECTED",
                "MULTIPLE_FACES",
                "AGENT_TERMINATED",
                "ACCESSIBILITY_REVOKED",
                "VIRTUAL_CAMERA_DETECTED",
                "VIRTUAL_DISPLAY_DETECTED",
                "HOSTS_FILE_TAMPERED",
                "HOSTS_TAMPERING_DETECTED",
                "IP_MISMATCH_BLOCKED",
                "AGENT_IP_MISMATCH",
            )
            _preserve_hard_tamper_when_paused = (
                "DEVTOOLS_OPEN",
                "DEVTOOLS_OPENED",
                "REMOTE_SESSION_DETECTED",
                "VIRTUAL_MACHINE_DETECTED",
                "VIRTUAL_MACHINE_BLOCKED",
                "HOSTS_FILE_TAMPERED",
                "HOSTS_TAMPERING_DETECTED",
                "IP_MISMATCH_BLOCKED",
                "AGENT_IP_MISMATCH",
            )
            _is_pre_exam = fresh.get("status") == "REGISTERED"
            _is_paused = bool(fresh.get("is_paused"))
            if _is_paused:
                effective_points = 0
            if (
                not is_active_exam
                and event_type not in _preserve_when_inactive
                and not (
                    event_type in _preserve_when_locked_or_paused
                    and (
                        (
                            not _is_pre_exam
                            and (not _is_paused or event_type in _preserve_hard_tamper_when_paused)
                        )
                        or event_type in ("VIRTUAL_MACHINE_BLOCKED", "REMOTE_SESSION_DETECTED", "IP_MISMATCH_BLOCKED", "AGENT_IP_MISMATCH")
                    )
                )
            ):
                effective_severity = "INFO"
                effective_points = 0
                if _is_pre_exam:
                    details["pre_exam"] = True
                if (
                    "TERMINATED" in label.upper()
                    or "KILLED" in event_type
                    or "CLEANUP" in event_type
                ):
                    details["label"] = f"Pre-exam cleanup: {details.get('label') or label}"

            if not client_ip:
                client_ip = fresh.get("last_ip") or ""

            row = {
                "id": _id("t"),
                "slot_id": slot["id"],
                "roll_number": roll,
                "event_type": event_type,
                "severity": effective_severity,
                "points": effective_points,
                "source": source[:20],
                "details": details,
                "client_ip": client_ip,
                "timestamp": now_ts,
            }
            repo.insert("security_telemetry", row)
            new_points = int(fresh.get("violation_points") or 0) + effective_points
            upd: Dict[str, Any] = {}
            if effective_points:
                upd["violation_points"] = new_points
            max_v = int(fresh_slot.get("max_violations") or 10) if fresh_slot else 10
            if (
                effective_points
                and fresh_slot.get("auto_lock", True)
                and not fresh.get("is_locked")
                and new_points >= max_v
            ):
                upd.update(
                    {
                        "is_locked": True,
                        "lock_reason": f"Auto-locked after reaching {new_points} violation points.",
                    }
                )
                locked_now = True
            if upd:
                fresh = self._update_candidate(slot["id"], roll, upd)
            with self._cache_lock:
                sid_clean = str(slot["id"]).strip()
                self._summary_cache.pop(sid_clean, None)
                self._slots_overview_cache = None
                self._cand_names_cache.pop(sid_clean, None)
        with self._cache_lock:
            self._telem_cache.pop(str(slot["id"]).strip(), None)
            if effective_severity != "INFO" or effective_points > 0:
                self._slots_overview_cache = None
        row["student_name"] = fresh.get("full_name", "")
        row["assigned_set"] = fresh.get("assigned_set", "")
        current_points = int(fresh.get("violation_points") or 0)
        is_anomaly = bool(effective_severity != "INFO" or effective_points > 0)
        should_publish = bool(
            is_anomaly
            or event_type in ("EXAM_STARTED", "EXAM_SUBMITTED", "AGENT_ONLINE")
        )
        if should_publish:
            telem_history = repo.select(
                "security_telemetry",
                {"slot_id": slot["id"], "roll_number": roll},
                order=[("timestamp", True)],
                limit=300,
            )
            risk = self.calculate_risk_score(slot["id"], roll, telemetry_rows=telem_history)
            anomaly_count = sum(
                1
                for t in telem_history
                if t.get("severity") != "INFO" or int(t.get("points") or 0) > 0
            )
            critical_count = sum(
                1 for t in telem_history if t.get("severity") == "CRITICAL"
            )
            total_anomalies = max(int(fresh.get("total_violations") or 0), anomaly_count)
            row["risk_score"] = risk["score"]
            row["risk_level"] = risk["level"]
            row["total_violations"] = total_anomalies
            row["total_anomalies"] = total_anomalies
            row["critical_violations"] = critical_count
        else:
            row["risk_score"] = 0
            row["risk_level"] = "LOW"
            total_anomalies = int(fresh.get("total_violations") or 0)
            row["total_violations"] = total_anomalies
            row["total_anomalies"] = total_anomalies
            row["critical_violations"] = 0
        row["violation_points"] = current_points
        row["max_violations"] = max_v
        row["is_locked"] = bool(fresh.get("is_locked"))
        row["is_anomaly"] = is_anomaly
        row["candidate_status"] = fresh.get("status") or ""
        row["slot_status"] = (fresh_slot.get("status") if fresh_slot else slot.get("status")) or ""
        if event_type in (
            "EXAM_STARTED",
            "AUTO_LOCKED",
            "FACULTY_LOCK",
            "FACULTY_UNLOCK",
            "VIVA_RESUMED",
            "MAC_SWITCH_LIMIT_LOCK",
            "LOCKDOWN_THRESHOLD_EXCEEDED",
            "EXAM_SUBMITTED",
            "AUTO_SUBMITTED",
            "FORCE_SUBMITTED",
        ):
            self.trigger_slot_audio_grace(slot["id"], 10.0)
        if should_publish:
            hub.publish_faculty("telemetry", slot["id"], telemetry=row)
        if row["is_anomaly"]:
            _reason_text = str((details.get("detail") if isinstance(details, dict) else "") or label or event_type).strip()[:240]
            _app_name = str((details.get("app_name") or details.get("process") or "") if isinstance(details, dict) else "").strip()[:120]
            _win_title = str((details.get("window_title") or "") if isinstance(details, dict) else "").strip()[:180]
            hub.send_student(
                slot["id"],
                roll,
                "violation_update",
                id=row.get("id") or "",
                timestamp=row.get("timestamp") or now_ts,
                violation_points=current_points,
                max_violations=max_v,
                total_violations=total_anomalies,
                is_locked=bool(fresh.get("is_locked")),
                lock_reason=fresh.get("lock_reason", ""),
                anomaly_type=event_type,
                points_added=int(effective_points or 0),
                severity=effective_severity,
                label=label,
                app_name=_app_name,
                window_title=_win_title,
                reason=_reason_text,
            )
        if locked_now:
            try:
                import polyglot_sandbox

                polyglot_sandbox.terminate_candidate_sessions(slot["id"], roll)
            except Exception:
                pass
            self.log_event(
                slot,
                fresh,
                "AUTO_LOCKED",
                {"detail": fresh["lock_reason"]},
                source="SERVER",
            )
            hub.send_student(slot["id"], roll, "locked", reason=fresh["lock_reason"])
            hub.publish_faculty(
                "candidate_changed",
                slot["id"],
                roll_number=roll,
                is_locked=fresh["is_locked"],
                status=fresh["status"],
                is_paused=fresh.get("is_paused", False),
            )
        return {
            "is_locked": fresh["is_locked"],
            "violation_points": current_points,
            "total_violations": total_anomalies,
            "max_violations": max_v,
            "severity": effective_severity,
            "risk_score": row["risk_score"],
            "risk_level": row["risk_level"],
            "event_type": event_type,
            "points_added": int(effective_points or 0),
            "warmup_grace": bool(in_warmup_grace),
            "warmup_remaining_s": int(warmup_remaining),
            "label": label,
            "reason": str((details.get("detail") if isinstance(details, dict) else "") or label or event_type).strip()[:240],
        }

    def telemetry(
        self,
        slot_id: Optional[str] = None,
        roll: Optional[str] = None,
        limit: int = 500,
        since: Optional[str] = None,
        min_severity: Optional[str] = None,
        filter_slot_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        where: List = []
        if slot_id:
            where.append(("slot_id", "eq", slot_id))
        elif filter_slot_ids is not None:
            clean_ids = [str(sid).strip() for sid in filter_slot_ids if str(sid).strip()]
            if not clean_ids:
                return []
            where.append(("slot_id", "in", clean_ids))
        if roll:
            where.append(("roll_number", "eq", (roll or "").strip().upper()))
        if since:
            where.append(("timestamp", "gt", since))
        if min_severity and min_severity in SEVERITY_ORDER:
            where.append(
                ("severity", "in", SEVERITY_ORDER[SEVERITY_ORDER.index(min_severity) :])
            )
        rows = repo.select(
            "security_telemetry",
            where or None,
            order=[("timestamp", True)],
            limit=min(limit, 50000),
        )
        names: Dict[Tuple[str, str], Tuple[str, str, str]] = {}
        slot_ids = {r["slot_id"] for r in rows if r.get("slot_id")}
        missing_sids: List[str] = []
        now_ts = time.time()
        with self._cache_lock:
            for sid in slot_ids:
                cn = self._cand_names_cache.get(sid)
                if cn and (now_ts - cn[0]) < 20.0:
                    for rn, info_tuple in cn[1].items():
                        names[(sid, rn)] = info_tuple
                else:
                    missing_sids.append(sid)
        if missing_sids:
            by_slot: Dict[str, Dict[str, Tuple[str, str, str]]] = {sid: {} for sid in missing_sids}
            cand_where: Any = (
                {"slot_id": missing_sids[0]}
                if len(missing_sids) == 1
                else [("slot_id", "in", missing_sids)]
            )
            for c in repo.select(
                "candidates",
                cand_where,
                columns="slot_id,roll_number,full_name,assigned_set,status",
                limit=10000,
            ):
                csid = c.get("slot_id")
                if csid:
                    triple = (c.get("full_name") or "", c.get("assigned_set") or "", c.get("status") or "")
                    by_slot.setdefault(csid, {})[c["roll_number"]] = triple
                    names[(csid, c["roll_number"])] = triple
            with self._cache_lock:
                if len(self._cand_names_cache) >= 512:
                    self._cand_names_cache.clear()
                for csid, mp in by_slot.items():
                    self._cand_names_cache[csid] = (time.time(), mp)
        slot_status_map: Dict[str, str] = {}
        if slot_ids:
            for s in repo.select(
                "exam_slots",
                {"id": next(iter(slot_ids))} if len(slot_ids) == 1 else [("id", "in", list(slot_ids))],
                columns="id,status",
                limit=2000,
            ):
                if s.get("id"):
                    slot_status_map[s["id"]] = s.get("status") or ""
        for r in rows:
            n = names.get((r["slot_id"], r["roll_number"]), ("", "", ""))
            r["student_name"], r["assigned_set"], r["candidate_status"] = n[0], n[1], n[2]
            if r.get("slot_id") in slot_status_map:
                r["slot_status"] = slot_status_map[r["slot_id"]]
        return rows

    # ------------------------------------------------------------------ faculty controls
    def set_lock(
        self,
        slot_id: str,
        roll: str,
        locked: bool,
        actor: Dict[str, Any],
        reason: str = "",
    ) -> Dict[str, Any]:
        slot = self.require_slot(slot_id)
        self._assert_actor_slot_access(slot, actor)
        clean_roll = (roll or "").strip().upper()
        with self.lock_for(slot["id"], clean_roll):
            cand = self.get_candidate(slot["id"], clean_roll, fresh=True)
            if not cand:
                raise ServiceError(404, "Candidate not found.")
            if locked:
                cand = self._update_candidate(
                    slot["id"],
                    clean_roll,
                    {
                        "is_locked": True,
                        "lock_reason": reason or f"Locked by {actor['full_name']}",
                    },
                )
                self.log_event(
                    slot,
                    cand,
                    "FACULTY_LOCK",
                    {"detail": cand["lock_reason"], "by": actor["email"]},
                    source="SERVER",
                )
                hub.send_student(
                    slot["id"],
                    cand["roll_number"],
                    "locked",
                    reason=cand["lock_reason"],
                )
                try:
                    import polyglot_sandbox

                    polyglot_sandbox.terminate_candidate_sessions(slot["id"], cand["roll_number"])
                except Exception:
                    pass
            else:
                update_vals = {
                    "is_locked": False,
                    "lock_reason": "",
                    "violation_points": 0,
                    "strike_reset_at": utcnow(),
                }
                try:
                    cand = self._update_candidate(slot["id"], clean_roll, update_vals)
                except DatabaseError as db_exc:
                    if "strike_reset_at" in str(db_exc) or "PGRST204" in str(db_exc) or "42703" in str(db_exc):
                        update_vals.pop("strike_reset_at", None)
                        cand = self._update_candidate(slot["id"], clean_roll, update_vals)
                    else:
                        raise
                self.log_event(
                    slot,
                    cand,
                    "FACULTY_UNLOCK",
                    {
                        "detail": f"Unlocked by {actor['full_name']}; strike counter reset (history kept).",
                        "by": actor["email"],
                    },
                    source="SERVER",
                )
                hub.send_student(slot["id"], cand["roll_number"], "unlocked")
            self.audit(
                actor["email"],
                actor["role"],
                "CANDIDATE_LOCKED" if locked else "CANDIDATE_UNLOCKED",
                slot["id"],
                cand["roll_number"],
                {"reason": reason},
            )
            with self._cache_lock:
                sid_clean = str(slot["id"]).strip()
                self._summary_cache.pop(sid_clean, None)
                self._slots_overview_cache = None
                self._cand_names_cache.pop(sid_clean, None)
                self._cand_cache.pop((slot["id"], clean_roll), None)
            hub.publish_faculty(
                "candidate_changed",
                slot["id"],
                roll_number=cand["roll_number"],
                is_locked=cand["is_locked"],
                status=cand["status"],
                is_paused=cand.get("is_paused", False),
            )
            return cand

    def set_pause(self, slot, cand, paused: bool, by: str) -> Dict[str, Any]:
        with self.lock_for(slot["id"], cand["roll_number"]):
            cand = self.get_candidate(slot["id"], cand["roll_number"], fresh=True)
            if not cand:
                raise ServiceError(404, "Candidate not found in slot.")
            if cand["status"] != "ACTIVE":
                raise ServiceError(409, "Exam is not active.")
            if paused:
                if slot.get("exam_type") == "MCQ":
                    raise ServiceError(
                        400, "Viva voce pause is not permitted for MCQ examinations."
                    )
                if not slot.get("allow_viva_pause", True):
                    raise ServiceError(
                        400, "Viva voce pause is disabled for this examination."
                    )
            if paused and not cand["is_paused"]:
                cand = self._update_candidate(
                    slot["id"],
                    cand["roll_number"],
                    {"is_paused": True, "pause_started_at": utcnow()},
                )
                self.log_event(
                    slot,
                    cand,
                    "VIVA_PAUSED",
                    {"detail": f"Paused by {by}"},
                    source="SERVER",
                )
                hub.send_student(slot["id"], cand["roll_number"], "paused")
                try:
                    import polyglot_sandbox

                    polyglot_sandbox.terminate_candidate_sessions(slot["id"], cand["roll_number"])
                except Exception:
                    pass
            elif not paused and cand["is_paused"]:
                ps = parse_ts(cand.get("pause_started_at"))
                extra = int((_now() - ps).total_seconds()) if ps else 0
                cand = self._update_candidate(
                    slot["id"],
                    cand["roll_number"],
                    {
                        "is_paused": False,
                        "pause_started_at": None,
                        "paused_total_secs": int(cand.get("paused_total_secs") or 0)
                        + max(0, extra),
                    },
                )
                self.log_event(
                    slot,
                    cand,
                    "VIVA_RESUMED",
                    {"detail": f"Resumed by {by} after {extra // 60}m {extra % 60}s"},
                    source="SERVER",
                )
                hub.send_student(
                    slot["id"],
                    cand["roll_number"],
                    "resumed",
                    timing=self.timing(slot, cand),
                )
        with self._cache_lock:
            self._summary_cache.pop(str(slot["id"]).strip(), None)
            self._slots_overview_cache = None
        hub.publish_faculty(
            "candidate_changed",
            slot["id"],
            roll_number=cand["roll_number"],
            is_locked=cand.get("is_locked", False),
            status=cand["status"],
            is_paused=cand.get("is_paused", False),
        )
        return cand

    def extend_time(
        self,
        slot_id: str,
        minutes: int,
        actor: Dict[str, Any],
        roll: Optional[str] = None,
    ) -> int:
        slot = self.require_slot(slot_id)
        self._assert_actor_slot_access(slot, actor)
        minutes = max(-120, min(240, int(minutes)))
        now = utcnow()
        eligible = []
        if roll:
            clean_r = (roll or "").strip().upper()
            with self.lock_for(slot["id"], clean_r):
                cand = self.get_candidate(slot["id"], clean_r, fresh=True)
                if not cand:
                    raise ServiceError(404, f"Candidate '{roll}' not found in slot.")
                if cand["status"] != "SUBMITTED":
                    new_extra = max(
                        -int(slot["duration_mins"]) + 5,
                        int(cand.get("extra_mins") or 0) + minutes,
                    )
                    cand = self._update_candidate(slot["id"], clean_r, {"extra_mins": new_extra})
                    eligible.append((dict(cand), new_extra))
        else:
            all_cands = repo.select("candidates", {"slot_id": slot["id"]}, limit=5000)
            grouped_rolls: Dict[int, List[str]] = {}
            min_extra = -int(slot["duration_mins"]) + 5
            for c_row in all_cands:
                if c_row.get("status") == "SUBMITTED":
                    continue
                rn = c_row["roll_number"]
                new_extra = max(
                    min_extra,
                    int(c_row.get("extra_mins") or 0) + minutes,
                )
                updated_row = dict(c_row)
                updated_row["extra_mins"] = new_extra
                eligible.append((updated_row, new_extra))
                grouped_rolls.setdefault(new_extra, []).append(rn)

            for extra_val, roll_list in grouped_rolls.items():
                for idx in range(0, len(roll_list), 100):
                    chunk = roll_list[idx : idx + 100]
                    repo.update(
                        "candidates",
                        {"extra_mins": extra_val},
                        {"slot_id": slot["id"], "roll_number": chunk},
                    )

            with self._cache_lock:
                sid_clean_cache = str(slot["id"]).strip()
                now_ts = time.time()
                for cand_item, _ in eligible:
                    ck = (sid_clean_cache, str(cand_item["roll_number"]).strip().upper())
                    self._cand_cache[ck] = (now_ts, dict(cand_item))

        with self._cache_lock:
            sid_clean = str(slot["id"]).strip()
            self._summary_cache.pop(sid_clean, None)
            self._cand_names_cache.pop(sid_clean, None)

        # Broadcast live updates to active students (or targeted candidate) and batch record audit telemetry
        telem_rows = []
        for cand, new_extra in eligible:
            if roll is None and cand.get("status") != "ACTIVE":
                continue
            telem_rows.append(
                {
                    "id": _id("t"),
                    "slot_id": slot["id"],
                    "roll_number": cand["roll_number"],
                    "event_type": "TIME_EXTENDED",
                    "severity": "INFO",
                    "points": 0,
                    "details": {
                        "detail": f"{minutes:+d} min by {actor['full_name']} (total extra {new_extra} min)",
                        "label": "Time Extended",
                    },
                    "source": "SERVER",
                    "timestamp": now,
                }
            )
            hub.send_student(
                slot["id"],
                cand["roll_number"],
                "time_updated",
                timing=self.timing(slot, cand),
                message=f"Your exam time was changed by {minutes:+d} minutes.",
            )

        if telem_rows:
            for k in range(0, len(telem_rows), 200):
                repo.insert("security_telemetry", telem_rows[k : k + 200])

        n = len(eligible)
        self.audit(
            actor["email"],
            actor["role"],
            "TIME_EXTENDED",
            slot["id"],
            roll or "ALL",
            {"minutes": minutes, "count": n},
        )
        hub.publish_faculty("candidate_changed", slot["id"])
        return n

    def reset_session(
        self, slot_id: str, roll: str, actor: Dict[str, Any]
    ) -> Dict[str, Any]:
        slot = self.require_slot(slot_id)
        self._assert_actor_slot_access(slot, actor)
        clean_roll = (roll or "").strip().upper()
        with self.lock_for(slot["id"], clean_roll):
            cand = self.get_candidate(slot["id"], clean_roll, fresh=True)
            if not cand:
                raise ServiceError(404, "Candidate not found.")
            old = cand.get("active_session_id")
            agent_info = dict(cand.get("agent_info") or {})
            agent_info["evacuated"] = False
            agent_info["session_reset"] = True
            agent_info["session_epoch"] = int(agent_info.get("session_epoch") or 0) + 1
            agent_info.pop("pinned_ip", None)
            agent_info.pop("vm", None)
            paused_total = int(cand.get("paused_total_secs") or 0)
            if cand.get("is_paused") and cand.get("pause_started_at"):
                ps = parse_ts(cand.get("pause_started_at"))
                if ps is not None:
                    paused_total += max(0, int((_now() - ps).total_seconds()))
            cand = self._update_candidate(
                slot["id"],
                clean_roll,
                {
                    "active_session_id": "",
                    "client_fingerprint": "",
                    "last_ip": "",
                    "is_paused": False,
                    "pause_started_at": None,
                    "paused_total_secs": paused_total,
                    "is_locked": False,
                    "lock_reason": "",
                    "agent_info": agent_info,
                },
            )
            from main_state import presence

            presence.set_evacuated(slot["id"], cand["roll_number"], False)
            presence.clear_candidate(slot["id"], cand["roll_number"])
            try:
                import polyglot_sandbox

                polyglot_sandbox.terminate_candidate_sessions(slot["id"], cand["roll_number"])
            except Exception:
                pass
            if old:
                hub.send_student(
                    slot["id"],
                    cand["roll_number"],
                    "session_revoked",
                    message="Your session was reset by the invigilator. Please log in again.",
                    session_id=old,
                )
            self.log_event(
                slot,
                cand,
                "SESSION_RESET",
                {"detail": f"by {actor['full_name']}"},
                source="SERVER",
            )
            self.audit(
                actor["email"],
                actor["role"],
                "SESSION_RESET",
                slot["id"],
                cand["roll_number"],
            )
            with self._cache_lock:
                self._summary_cache.pop(str(slot["id"]).strip(), None)
                self._cand_names_cache.pop(str(slot["id"]).strip(), None)
                self._slots_overview_cache = None
            hub.publish_faculty(
                "candidate_changed", slot["id"], roll_number=cand["roll_number"]
            )
            return cand

    def evacuate_candidate(
        self, slot_id: str, roll: str, actor: Dict[str, Any], reason: str = ""
    ) -> Dict[str, Any]:
        slot = self.require_slot(slot_id)
        self._assert_actor_slot_access(slot, actor)
        clean_roll = (roll or "").strip().upper()
        with self.lock_for(slot["id"], clean_roll):
            cand = self.get_candidate(slot["id"], clean_roll, fresh=True)
            if not cand:
                raise ServiceError(404, "Candidate not found.")
            if cand["status"] == "REGISTERED":
                raise ServiceError(409, "Candidate has not started their exam.")
            if cand["status"] == "SUBMITTED":
                raise ServiceError(409, "Candidate has already submitted their exam.")
            if cand["status"] != "ACTIVE":
                raise ServiceError(
                    409,
                    f"Candidate is in {cand['status']} state and cannot be evacuated.",
                )

            reason_clean = (
                reason or "Hardware/laptop trouble - emergency relief"
            ).strip()[:300]
            agent_info = dict(cand.get("agent_info") or {})
            agent_info["evacuated"] = True
            agent_info["evacuated_at"] = utcnow()
            agent_info["evacuate_reason"] = reason_clean
            agent_info.pop("pinned_ip", None)
            agent_info.pop("vm", None)

            old = cand.get("active_session_id")
            paused_total = int(cand.get("paused_total_secs") or 0)
            if cand.get("is_paused") and cand.get("pause_started_at"):
                ps = parse_ts(cand.get("pause_started_at"))
                if ps is not None:
                    paused_total += max(0, int((_now() - ps).total_seconds()))
            cand = self._update_candidate(
                slot["id"],
                clean_roll,
                {
                    "active_session_id": "",
                    "client_fingerprint": "",
                    "last_ip": "",
                    "is_paused": False,
                    "pause_started_at": None,
                    "paused_total_secs": paused_total,
                    "is_locked": False,
                    "lock_reason": "",
                    "agent_info": agent_info,
                },
            )
            from main_state import presence

            presence.set_evacuated(slot["id"], cand["roll_number"], True)
            presence.agent_gone(slot["id"], cand["roll_number"])
            try:
                import polyglot_sandbox

                polyglot_sandbox.terminate_candidate_sessions(slot["id"], cand["roll_number"])
            except Exception:
                pass

            # Notify student via live WebSocket channel
            hub.send_student(
                slot["id"],
                cand["roll_number"],
                "evacuate_workstation",
                message=f"Emergency workstation evacuation ordered by invigilator: {reason_clean}. All restrictions released; your code is safely saved on the server.",
                reason=reason_clean,
                session_id=old,
            )
            # Notify faculty
            hub.publish_faculty(
                "candidate_changed", slot["id"], roll_number=cand["roll_number"]
            )

            self.log_event(
                slot,
                cand,
                "EMERGENCY_EVACUATE",
                {
                    "detail": f"Workstation released by {actor['full_name']}: {reason_clean}"
                },
                source="SERVER",
            )
            self.audit(
                actor["email"],
                actor["role"],
                "EMERGENCY_EVACUATE",
                slot["id"],
                cand["roll_number"],
                {"reason": reason_clean},
            )
            with self._cache_lock:
                self._summary_cache.pop(str(slot["id"]).strip(), None)
                self._cand_names_cache.pop(str(slot["id"]).strip(), None)
                self._slots_overview_cache = None
            return cand

    def send_message(
        self,
        slot_id: str,
        message: str,
        actor: Dict[str, Any],
        roll: Optional[str] = None,
        announce_audio: bool = False,
    ) -> Dict[str, Any]:
        slot = self.require_slot(slot_id)
        self._assert_actor_slot_access(slot, actor)
        message = (message or "").strip()[:1000]
        if not message:
            raise ServiceError(400, "Message is empty.")
        row = {
            "id": _id("m"),
            "slot_id": slot["id"],
            "roll_number": (roll or "").upper(),
            "message": message,
            "sender": actor["full_name"],
            "created_at": utcnow(),
        }
        repo.insert("broadcast_messages", row)
        self.trigger_slot_audio_grace(slot["id"], 12.0 if announce_audio else 6.0)
        if roll:
            hub.send_student(
                slot["id"],
                roll.upper(),
                "message",
                message=message,
                sender=actor["full_name"],
                id=row["id"],
                is_broadcast=False,
                announce_audio=bool(announce_audio),
            )
        else:
            hub.broadcast_slot(
                slot["id"],
                "message",
                message=message,
                sender=actor["full_name"],
                id=row["id"],
                is_broadcast=True,
                announce_audio=bool(announce_audio),
            )
        self.audit(
            actor["email"],
            actor["role"],
            "MESSAGE_SENT",
            slot["id"],
            roll or "ALL",
            {"message": message[:200]},
        )
        hub.publish_faculty(
            "slot_message",
            slot["id"],
            message_row=row,
            roll_number=row["roll_number"],
        )
        return row

    def send_warning(
        self, slot_id: str, roll: str, message: Optional[str], actor: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Broadcasts a live warning directly to the student workstation with audio/visual alarm and telemetry logging."""
        slot = self.require_slot(slot_id)
        self._assert_actor_slot_access(slot, actor)
        clean_roll = (roll or "").strip().upper()
        cand = self.get_candidate(slot["id"], clean_roll, fresh=True)
        if not cand:
            raise ServiceError(404, f"Candidate '{clean_roll}' not found in this slot.")
        warning_msg = (message or "").strip()
        if not warning_msg:
            warning_msg = "Official Invigilator Warning: Malpractice suspicion detected. Please face the screen and cease all unauthorized activity immediately."
        warning_msg = warning_msg[:1000]

        row = {
            "id": _id("w"),
            "slot_id": slot["id"],
            "roll_number": clean_roll,
            "message": warning_msg,
            "sender": actor.get("full_name", "Invigilator"),
            "created_at": utcnow(),
        }
        repo.insert("broadcast_messages", row)

        # Log official security telemetry event for record
        self.log_event(
            slot,
            cand,
            "FACULTY_WARNING",
            {"detail": warning_msg, "sender": actor.get("full_name", "Invigilator")},
            source="FACULTY",
        )

        # Push realtime warning directly to student WebSocket
        hub.send_student(
            slot["id"],
            clean_roll,
            "warning",
            message=warning_msg,
            sender=actor.get("full_name", "Invigilator"),
            id=row["id"],
            at=row["created_at"],
        )

        self.audit(
            actor["email"],
            actor["role"],
            "WARNING_ISSUED",
            slot["id"],
            clean_roll,
            {"message": warning_msg[:200]},
        )
        hub.publish_faculty(
            "slot_message",
            slot["id"],
            message_row=row,
            roll_number=clean_roll,
        )
        hub.publish_faculty(
            "candidate_warned",
            slot["id"],
            roll_number=clean_roll,
            message=warning_msg,
            by=actor.get("full_name", "Invigilator"),
        )
        return {
            "success": True,
            "roll_number": clean_roll,
            "message": warning_msg,
            "id": row["id"],
        }

    def messages_for(self, slot_id: str, roll: str) -> List[Dict[str, Any]]:
        rows = repo.select(
            "broadcast_messages",
            {"slot_id": slot_id},
            order=[("created_at", False)],
            limit=200,
        )
        return [
            r for r in rows if not r["roll_number"] or r["roll_number"] == roll.upper()
        ]

    # ------------------------------------------------------------------ submission
    def seal_submission(
        self, slot, cand, mode: str = "MANUAL", submitted_by: str = "", ip: str = ""
    ) -> Dict[str, Any]:
        if slot.get("status") == "DRAFT":
            raise ServiceError(
                409, "Cannot seal submission for an exam in DRAFT status."
            )
        key = (slot["id"], cand["roll_number"])
        valid_modes = {"MANUAL", "TIMEOUT", "FORCED", "SLOT_COMPLETED"}
        mode_clean = str(mode).upper() if str(mode).upper() in valid_modes else "MANUAL"
        if slot.get("exam_type") == "MCQ":
            return self.submit_student_mcq_exam(
                slot["id"],
                cand["roll_number"],
                mode=mode_clean,
                submitted_by=submitted_by,
                ip=ip,
            )
        with self.lock_for(*key):
            cand = self.get_candidate(slot["id"], cand["roll_number"], fresh=True)
            if not cand:
                raise ServiceError(404, "Candidate not found in slot.")
            if cand["status"] == "SUBMITTED":
                existing = repo.select(
                    "final_submissions",
                    {"slot_id": slot["id"], "roll_number": cand["roll_number"]},
                    limit=1,
                )
                if existing:
                    return existing[0]
            drafts = self.get_drafts(slot["id"], cand["roll_number"])
            telemetry = repo.select(
                "security_telemetry",
                {"slot_id": slot["id"], "roll_number": cand["roll_number"]},
                order=[("timestamp", False)],
                limit=2000,
            )
            info = {
                "roll_number": cand["roll_number"],
                "student_name": cand["full_name"],
                "assigned_set": cand["assigned_set"],
                "exam_lab_id": slot["exam_lab_id"],
                "exam_title": slot["exam_title"],
                "subject": slot.get("subject_name", ""),
                "faculty_in_charge": slot.get("faculty_in_charge", ""),
                "timestamp": utcnow(),
                "submit_mode": mode_clean,
                "violations": [
                    {
                        "t": t["timestamp"],
                        "type": t["event_type"],
                        "severity": t["severity"],
                        "points": t["points"],
                        "detail": (t.get("details") or {}).get("detail", ""),
                    }
                    for t in telemetry
                ],
                "timing": self.timing(slot, cand),
                "violation_points": cand.get("violation_points", 0),
                "login_count": cand.get("login_count", 0),
                "keystrokes": cand.get("keystrokes", 0),
            }
            evidence = package_draft_files(drafts, info)
            row = {
                "id": _id("f"),
                "slot_id": slot["id"],
                "roll_number": cand["roll_number"],
                "exam_lab_id": slot["exam_lab_id"],
                "student_name": str(cand["full_name"]).replace("\x00", ""),
                "assigned_set": str(cand["assigned_set"]).replace("\x00", ""),
                "total_files": evidence["total_files"],
                "layer1_preview": str(evidence["layer1_preview"]).replace("\x00", ""),
                "layer2_zip_b64": str(evidence["layer2_zip_b64"]).replace("\x00", ""),
                "metadata_json": evidence["metadata_json"],
                "hmac_signature": str(evidence["hmac_signature"]).replace("\x00", ""),
                "raw_container": str(evidence["raw_container"]).replace("\x00", ""),
                "submit_mode": mode_clean,
                "submitted_by": str(submitted_by).replace("\x00", ""),
                "status": "VERIFIED",
                "evaluation": {},
                "submitted_at": utcnow(),
                "updated_at": utcnow(),
            }
            saved = repo.upsert("final_submissions", row, "slot_id,roll_number")[0]
            if cand.get("is_paused") and cand.get("pause_started_at"):
                ps = parse_ts(cand.get("pause_started_at"))
                extra = int((_now() - ps).total_seconds()) if ps else 0
                paused_total = int(cand.get("paused_total_secs") or 0) + max(0, extra)
            else:
                paused_total = int(cand.get("paused_total_secs") or 0)
            cand = self._update_candidate(
                slot["id"],
                cand["roll_number"],
                {
                    "status": "SUBMITTED",
                    "end_time": utcnow(),
                    "is_paused": False,
                    "pause_started_at": None,
                    "paused_total_secs": paused_total,
                    "active_session_id": "",
                },
            )
        try:
            import polyglot_sandbox

            polyglot_sandbox.terminate_candidate_sessions(
                slot["id"], cand["roll_number"]
            )
        except Exception:
            pass
        try:
            from main_state import presence

            presence.clear_candidate(slot["id"], cand["roll_number"])
        except Exception:
            pass
        ev_map = {
            "MANUAL": "EXAM_SUBMITTED",
            "TIMEOUT": "AUTO_SUBMITTED",
            "FORCED": "FORCE_SUBMITTED",
            "SLOT_COMPLETED": "AUTO_SUBMITTED",
        }
        ev = ev_map.get(mode_clean, "EXAM_SUBMITTED")
        client_ip = ip or cand.get("last_ip") or ""
        self.log_event(
            slot,
            cand,
            ev,
            {
                "detail": f"Sealed {evidence['total_files']} file(s); mode={mode_clean}",
                "hmac": evidence["hmac_signature"][:16],
            },
            source="SERVER",
            ip=client_ip,
        )
        self.audit(
            actor=submitted_by
            or ("SYSTEM" if mode_clean != "MANUAL" else cand["roll_number"]),
            role="STUDENT" if mode_clean == "MANUAL" else "SYSTEM",
            action=ev,
            slot_id=slot["id"],
            target=cand["roll_number"],
            details={
                "mode": mode_clean,
                "files": evidence.get("total_files", 0),
                "hmac": evidence.get("hmac_signature", "")[:16],
            },
            ip=client_ip,
        )
        hub.send_student(
            slot["id"],
            cand["roll_number"],
            "submitted",
            mode=mode_clean,
            hmac_signature=evidence["hmac_signature"],
            total_files=evidence["total_files"],
        )
        hub.publish_faculty(
            "submission", slot["id"], roll_number=cand["roll_number"], mode=mode_clean
        )
        self._schedule_evaluation(slot, cand["roll_number"])
        return saved

    def _schedule_evaluation(self, slot, roll: str) -> None:
        """Auto-grade (incl. hidden tests) in the background right after sealing."""
        import asyncio as _aio

        try:
            qs = repo.select(
                "question_sets", {"slot_id": slot["id"]}, columns="test_cases"
            )
            if not any(q.get("test_cases") for q in qs) or hub.loop is None:
                return
            fut = _aio.run_coroutine_threadsafe(
                self.evaluate_submission(slot["id"], roll), hub.loop
            )

            def _eval_callback(f):
                try:
                    if not f.cancelled() and f.exception():
                        print(f"[AUTO-EVALUATE WARNING] {roll}: {f.exception()}")
                except (_aio.CancelledError, Exception):
                    pass

            fut.add_done_callback(_eval_callback)
        except RuntimeError:
            pass  # called from inside the event loop thread without a running loop handle
        except Exception as exc:
            print(f"[AUTO-EVALUATE WARNING] {roll}: {exc}")

    def unsubmit_candidate(
        self, slot_id: str, roll: str, actor: Dict[str, Any]
    ) -> Dict[str, Any]:
        clean_roll = (roll or "").strip().upper()
        slot_meta = self.require_slot(slot_id)
        with self.slot_lock_for(slot_meta["id"]):
            slot = self.require_slot(slot_meta["id"])
            self._assert_actor_slot_access(slot, actor)
            if slot["status"] != "LAUNCHED":
                raise ServiceError(
                    409, "Candidate can only be unsubmitted while the exam is LIVE."
                )
            with self.lock_for(slot["id"], clean_roll):
                cand = self.get_candidate(slot["id"], clean_roll, fresh=True)
                if not cand:
                    raise ServiceError(404, f"Candidate {clean_roll} not found.")
                if cand["status"] != "SUBMITTED":
                    raise ServiceError(
                        409, f"Candidate {clean_roll} is not in SUBMITTED state."
                    )
                repo.delete(
                    "final_submissions", {"slot_id": slot["id"], "roll_number": clean_roll}
                )
                restored_status = "ACTIVE" if cand.get("start_time") else "REGISTERED"
                upd: Dict[str, Any] = {"status": restored_status, "end_time": None}
                # If candidate had reached or nearly reached the slot deadline (< 5 min remaining),
                # grant at least 5 minutes extra so the monitor tick doesn't instantly auto-resubmit them.
                if cand.get("start_time") and (
                    self.is_time_over(slot, cand, grace=0)
                    or int((self.timing(slot, cand) or {}).get("remaining_seconds", 0)) < 300
                ):
                    start = parse_ts(cand.get("start_time"))
                    if start:
                        paused_secs = int(cand.get("paused_total_secs") or 0)
                        elapsed_mins = int(max(0.0, (_now() - start).total_seconds() - paused_secs) / 60)
                        needed = max(
                            5, elapsed_mins - int(slot.get("duration_mins", 180)) + 5
                        )
                        upd["extra_mins"] = max(
                            int(cand.get("extra_mins") or 0) + 5, needed
                        )
                updated = self._update_candidate(slot["id"], clean_roll, upd)
                self.audit(
                    actor["email"],
                    actor["role"],
                    "CANDIDATE_UNSUBMITTED",
                    slot["id"],
                    clean_roll,
                    {"reason": "Faculty unsubmitted candidate to resume writing"},
                )
                self.log_event(
                    slot,
                    updated,
                    "CANDIDATE_UNSUBMITTED",
                    {
                        "detail": f"Unsubmitted by {actor.get('email', 'faculty')}; status restored to {restored_status}"
                    },
                    source="SERVER",
                )
                with self._cache_lock:
                    self._summary_cache.pop(str(slot["id"]).strip(), None)
                    self._slots_overview_cache = None
                hub.publish_faculty(
                    "submission_removed", slot["id"], roll_number=clean_roll
                )
                hub.send_student(slot["id"], clean_roll, "unsubmitted")
                return updated

    def submissions(self, slot_id: str) -> List[Dict[str, Any]]:
        return repo.select(
            "final_submissions",
            {"slot_id": slot_id},
            order=[("submitted_at", True)],
            columns="id,slot_id,roll_number,exam_lab_id,student_name,assigned_set,total_files,hmac_signature,submit_mode,submitted_by,status,evaluation,score,max_score,faculty_marks,faculty_remarks,graded_at,graded_by,submitted_at,updated_at",
        )

    def grade_submission(
        self,
        slot_id: str,
        roll: str,
        marks: Optional[float],
        remarks: str,
        actor: Dict[str, Any],
    ) -> Dict[str, Any]:
        slot = self.require_slot(slot_id)
        self._assert_actor_slot_access(slot, actor, require_owner=True)
        if actor and actor.get("role") not in ("FACULTY", "EXAM_DEPT", "SUPER_ADMIN"):
            raise ServiceError(
                403, "Invigilators cannot enter or alter candidate marks."
            )
        import math

        clean_roll = (roll or "").strip().upper()
        cand = self.get_candidate(slot["id"], clean_roll, fresh=True)
        if not cand:
            raise ServiceError(404, "Candidate not found in slot.")
        slot_max = 1000.0
        qs_total_marks: Optional[float] = None
        try:
            qs_rows = repo.select(
                "question_sets",
                {"id": f"{slot['id']}:{cand.get('assigned_set') or 'SET_A'}"},
                columns="total_marks",
                limit=1,
            )
            if qs_rows and float(qs_rows[0].get("total_marks") or 0) > 0:
                qs_total_marks = float(qs_rows[0]["total_marks"])
                if qs_total_marks > slot_max:
                    slot_max = qs_total_marks
        except Exception:
            pass

        if marks is not None:
            if math.isnan(marks) or math.isinf(marks) or marks < 0 or marks > slot_max:
                raise ServiceError(
                    400, f"Faculty marks must be a valid number between 0 and {int(slot_max)}."
                )
        now_ts = utcnow()
        graded_by = (actor.get("email") or "") if actor else ""
        payload = {
            "faculty_marks": marks,
            "faculty_remarks": (remarks or "")[:2000],
            "graded_at": now_ts if marks is not None else None,
            "graded_by": graded_by if marks is not None else "",
            "updated_at": now_ts,
        }
        with self.lock_for(slot["id"], clean_roll):
            rows = repo.update(
                "final_submissions",
                payload,
                {"slot_id": slot["id"], "roll_number": clean_roll},
            )
            if not rows:
                concluded = bool(
                    str(slot.get("status") or "").upper() == "COMPLETED"
                    or str(cand.get("status") or "").upper()
                    in ("SUBMITTED", "COMPLETED", "FORCE_SUBMITTED", "EVALUATED", "GRADED", "ABSENT", "TERMINATED")
                )
                if not concluded:
                    raise ServiceError(404, "Submission not found.")
                info = {
                    "slot_id": slot["id"],
                    "exam_lab_id": slot.get("exam_lab_id") or "",
                    "exam_title": slot.get("exam_title") or "",
                    "roll_number": clean_roll,
                    "student_name": cand.get("full_name") or clean_roll,
                    "assigned_set": cand.get("assigned_set") or "SET_A",
                    "submit_mode": "FORCED",
                    "submitted_by": graded_by or "faculty",
                    "note": "Manual faculty marks record (no digital code/MCQ submission recorded)",
                }
                evidence = package_draft_files([], info)
                new_row = {
                    "id": _id("f"),
                    "slot_id": slot["id"],
                    "roll_number": clean_roll,
                    "exam_lab_id": slot.get("exam_lab_id") or "",
                    "student_name": str(cand.get("full_name") or clean_roll).replace("\x00", ""),
                    "assigned_set": str(cand.get("assigned_set") or "SET_A").replace("\x00", ""),
                    "total_files": 0,
                    "layer1_preview": str(evidence["layer1_preview"]).replace("\x00", ""),
                    "layer2_zip_b64": str(evidence["layer2_zip_b64"]).replace("\x00", ""),
                    "metadata_json": evidence["metadata_json"],
                    "hmac_signature": str(evidence["hmac_signature"]).replace("\x00", ""),
                    "raw_container": str(evidence["raw_container"]).replace("\x00", ""),
                    "submit_mode": "FORCED",
                    "submitted_by": str(graded_by).replace("\x00", ""),
                    "status": "EVALUATED",
                    "evaluation": {},
                    "score": None,
                    "max_score": qs_total_marks,
                    "faculty_marks": marks,
                    "faculty_remarks": (remarks or "")[:2000],
                    "graded_at": now_ts if marks is not None else None,
                    "graded_by": graded_by if marks is not None else "",
                    "submitted_at": now_ts,
                    "updated_at": now_ts,
                }
                rows = repo.upsert("final_submissions", new_row, "slot_id,roll_number")
            try:
                repo.update(
                    "candidates",
                    {"updated_at": now_ts},
                    {"slot_id": slot["id"], "roll_number": clean_roll},
                )
            except Exception:
                pass
            with self._cache_lock:
                self._summary_cache.pop(slot["id"], None)
                self._slots_overview_cache = None
        self.audit(
            actor["email"],
            actor["role"],
            "MARKS_ENTERED",
            slot_id,
            roll.upper(),
            {
                "marks": marks,
                "graded_at": now_ts if marks is not None else None,
                "graded_by": graded_by if marks is not None else "",
            },
        )
        hub.publish_faculty(
            "evaluation",
            slot["id"],
            roll_number=clean_roll,
            marks=marks,
            graded_at=now_ts if marks is not None else None,
            graded_by=graded_by if marks is not None else "",
        )
        return rows[0]

    # ------------------------------------------------------------------ evaluation
    async def run_tests(
        self,
        slot,
        cand,
        files: List[Dict[str, Any]],
        include_hidden: bool,
        only_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        import asyncio as _aio

        import polyglot_sandbox as sandbox
        from sql_engines import sql_engines

        qs = await _aio.to_thread(
            repo.select,
            "question_sets",
            {"id": f"{slot['id']}:{cand['assigned_set']}"},
            None,
            1,
        )
        tests = (qs[0].get("test_cases") if qs else None) or []
        results = []
        score = 0.0
        max_score = 0.0
        dialect = slot.get("sql_dialect", "mysql")
        prog_env = (
            await _aio.to_thread(
                sql_engines.program_env, dialect, slot["id"], cand["roll_number"]
            )
            if self._sql_enabled(slot)
            else {}
        )

        def factory(wdir):
            return sql_engines.context(dialect, slot["id"], cand["roll_number"], wdir)

        selected_cases = []
        for tc in tests:
            if only_id and tc["id"] != only_id:
                continue
            if tc.get("hidden") and not include_hidden:
                continue
            selected_cases.append(tc)

        def _entry_for(tc_item: Dict[str, Any]) -> str:
            entry = tc_item.get("entry_file")
            if not entry and files:
                file_paths = [
                    f.get("file_path", "")
                    for f in files
                    if isinstance(f, dict) and f.get("file_path")
                ]
                runnable = [
                    fp
                    for fp in file_paths
                    if (
                        (lang_id := sandbox.detect_language(fp)) != "unknown"
                        and sandbox.LANGUAGES.get(lang_id, {}).get("mode") != "preview"
                    )
                ]
                entry = runnable[0] if runnable else (file_paths[0] if file_paths else "")
            return entry or ""

        def _format_tc_result(tc_item: Dict[str, Any], tc_marks: float, res: Dict[str, Any]) -> Dict[str, Any]:
            passed = bool(
                res.get("exit_code") == 0
                and not res.get("truncated")
                and output_matches(
                    res.get("stdout", ""),
                    tc_item.get("expected_output", ""),
                    tc_item.get("match", "exact"),
                )
            )
            item = {
                "id": tc_item["id"],
                "name": tc_item["name"],
                "passed": passed,
                "marks": tc_marks,
                "hidden": tc_item.get("hidden", False),
                "exit_code": res.get("exit_code"),
                "duration": res.get("duration"),
                "phase": res.get("phase"),
            }
            if not tc_item.get("hidden") or include_hidden:
                item.update(
                    {
                        "stdin": tc_item.get("stdin", ""),
                        "expected_output": tc_item.get("expected_output", ""),
                        "actual_output": (res.get("stdout") or "")[:5000],
                        "stderr": (res.get("stderr") or "")[:3000],
                    }
                )
            if tc_item.get("hidden") and not include_hidden:
                item.pop("stdin", None)
            return item

        def _is_runnable_entry(entry_path: str) -> bool:
            if not entry_path:
                return False
            lid = sandbox.detect_language(entry_path)
            return lid != "unknown" and sandbox.LANGUAGES.get(lid, {}).get("mode") != "preview"

        def _non_runnable_res(entry_path: str) -> Dict[str, Any]:
            msg = (
                f"'{entry_path}' is a preview-only web file rather than a console program."
                if entry_path
                else "No runnable source file found in workspace."
            )
            return {
                "success": False,
                "stdout": "",
                "stderr": msg,
                "exit_code": -1,
                "duration": 0.0,
                "phase": "plan",
                "truncated": False,
                "diagnostics": [],
            }

        has_sql_case = self._sql_enabled(slot) and any(
            sandbox.detect_language(_entry_for(tc)) == "sql" for tc in selected_cases
        )

        if has_sql_case or len(selected_cases) <= 1:
            for tc in selected_cases:
                tc_marks = float(tc.get("marks", 1.0) or 0.0)
                max_score += tc_marks
                entry = _entry_for(tc)
                if not _is_runnable_entry(entry):
                    res = _non_runnable_res(entry)
                else:
                    if self._sql_enabled(slot) and sandbox.detect_language(entry) == "sql":
                        try:
                            await _aio.to_thread(
                                sql_engines.reset,
                                dialect,
                                slot["id"],
                                cand["roll_number"],
                                sandbox.workspace_dir(slot["id"], cand["roll_number"]),
                            )
                        except Exception as sql_exc:
                            raise ServiceError(503, f"SQL evaluation sandbox unavailable: {sql_exc}") from sql_exc
                    res = await sandbox.execute(
                        slot["id"],
                        cand["roll_number"],
                        files,
                        entry,
                        tc.get("stdin", ""),
                        factory,
                        extra_env=prog_env,
                        include_banner=False,
                    )
                item = _format_tc_result(tc, tc_marks, res)
                if item["passed"]:
                    score += tc_marks
                results.append(item)
        else:
            # Compile/warm workspace cleanly on the first test case so remaining non-SQL test
            # cases reuse the compiled binary cache and execute concurrently (bounded to 4).
            try:
                first_tc = selected_cases[0]
                first_marks = float(first_tc.get("marks", 1.0) or 0.0)
                first_entry = _entry_for(first_tc)
                first_res = (
                    await sandbox.execute(
                        slot["id"],
                        cand["roll_number"],
                        files,
                        first_entry,
                        first_tc.get("stdin", ""),
                        factory,
                        extra_env=prog_env,
                        cleanup_uid=False,
                        include_banner=False,
                    )
                    if _is_runnable_entry(first_entry)
                    else _non_runnable_res(first_entry)
                )
                results.append(_format_tc_result(first_tc, first_marks, first_res))

                # If compilation failed, short-circuit remaining test cases using the first entry instead of recompiling N-1 times
                if (
                    first_res.get("compiled") is False
                    or first_res.get("phase") == "compile"
                    or bool(first_res.get("is_compile_error"))
                ) and all(_entry_for(tc) == first_entry for tc in selected_cases[1:]):
                    for tc_item in selected_cases[1:]:
                        tc_m = float(tc_item.get("marks", 1.0) or 0.0)
                        results.append(_format_tc_result(tc_item, tc_m, first_res))
                else:
                    tc_sem = _aio.Semaphore(4)

                    async def _eval_one(tc_item: Dict[str, Any]) -> Dict[str, Any]:
                        tc_m = float(tc_item.get("marks", 1.0) or 0.0)
                        tc_entry = _entry_for(tc_item)
                        if not _is_runnable_entry(tc_entry):
                            return _format_tc_result(tc_item, tc_m, _non_runnable_res(tc_entry))
                        async with tc_sem:
                            r = await sandbox.execute(
                                slot["id"],
                                cand["roll_number"],
                                files,
                                tc_entry,
                                tc_item.get("stdin", ""),
                                factory,
                                extra_env=prog_env,
                                cleanup_uid=False,
                                include_banner=False,
                            )
                        return _format_tc_result(tc_item, tc_m, r)

                    rest_items = await _aio.gather(*(_eval_one(tc) for tc in selected_cases[1:]))
                    results.extend(rest_items)
            finally:
                await _aio.to_thread(sandbox.cleanup_candidate_uid, slot["id"], cand["roll_number"])
            for item in results:
                max_score += float(item.get("marks", 0.0) or 0.0)
                if item.get("passed"):
                    score += float(item.get("marks", 0.0) or 0.0)
        return {
            "results": results,
            "score": score,
            "max_score": max_score,
            "evaluated_at": utcnow(),
        }

    async def evaluate_submission(
        self, slot_id: str, roll: str, force: bool = False
    ) -> Dict[str, Any]:
        import asyncio as _aio
        import base64
        import io
        import os
        import zipfile

        clean_roll = (roll or "").strip().upper()
        cur_loop = _aio.get_running_loop()
        with self._eval_locks_guard:
            if not isinstance(self._eval_sem, tuple) or self._eval_sem[0] is not cur_loop:
                self._eval_sem = (cur_loop, _aio.Semaphore(min(256, max(16, (os.cpu_count() or 4) * 8))))
            eval_sem = self._eval_sem[1]
        async with eval_sem, self.eval_lock_for(slot_id, clean_roll):
            slot = await _aio.to_thread(self.require_slot, slot_id)
            cand = await _aio.to_thread(self.get_candidate, slot["id"], clean_roll, True)
            if not cand:
                raise ServiceError(404, f"Candidate '{roll}' not found in slot.")
            subs = await _aio.to_thread(
                repo.select,
                "final_submissions",
                {"slot_id": slot["id"], "roll_number": cand["roll_number"]},
                None,
                1,
            )
            exam_type = str(slot.get("exam_type") or "LAB").strip().upper()
            sub_row = subs[0] if subs else None
            sub_id = sub_row.get("id") if sub_row else None
            if exam_type == "MCQ":
                if sub_row and sub_row.get("evaluation") and not force:
                    return sub_row["evaluation"]
                # Re-score MCQ safely from saved candidate responses (never run coding tests on MCQ slots)
                qs = await _aio.to_thread(
                    self.get_question_set, slot["id"], cand.get("assigned_set") or "SET_A"
                )
                questions = qs.get("questions") or []
                if not questions and (cand.get("assigned_set") or "SET_A") != "SET_A":
                    qs_fallback = await _aio.to_thread(
                        self.get_question_set, slot["id"], "SET_A"
                    )
                    questions = qs_fallback.get("questions") or []
                responses = cand.get("mcq_responses") or {}
                if not responses and sub_row:
                    raw_l1 = sub_row.get("layer1_preview")
                    if isinstance(raw_l1, str) and raw_l1.strip():
                        try:
                            raw_l1 = json.loads(raw_l1)
                        except Exception:
                            raw_l1 = {}
                    if isinstance(raw_l1, dict):
                        responses = raw_l1.get("mcq_responses") or {}
                result = self._evaluate_mcq_responses(slot, questions, responses)
                result["evaluated_at"] = utcnow()
                if sub_row and sub_id:
                    where_sub = {"id": sub_id}
                    await _aio.to_thread(
                        repo.update,
                        "final_submissions",
                        {"evaluation": result, "score": result["score"], "max_score": result["max_score"], "updated_at": utcnow()},
                        where_sub,
                    )
                hub.publish_faculty("evaluation", slot["id"], roll_number=cand["roll_number"], score=result["score"], max_score=result["max_score"])
                return result

            if (
                not force
                and sub_row
                and sub_row.get("evaluation")
                and sub_row["evaluation"].get("results")
            ):
                return sub_row["evaluation"]

            files = []
            if sub_row and sub_row.get("layer2_zip_b64"):
                try:
                    files = await _aio.to_thread(self._extract_archive_files, sub_row["layer2_zip_b64"])
                except Exception as exc:
                    print(f"[EVALUATE] Archive decode warning for {clean_roll}: {exc}")
                    files = []
            eval_cand = dict(cand, roll_number=f"EVAL_{cand['roll_number']}")
            if not sub_row or (int(sub_row.get("total_files") or 0) == 0 and not files):
                draft_files = await _aio.to_thread(self.get_drafts, slot["id"], cand["roll_number"])
                if draft_files:
                    files = draft_files
            if sub_row and int(sub_row.get("total_files") or 0) == 0 and not files:
                raise ServiceError(400, "No submitted or draft code files exist to evaluate for this absent/manual candidate.")
            result = await self.run_tests(slot, eval_cand, files, include_hidden=True)
            emit_eval = not bool(sub_row)
            if sub_row and sub_id and (result["max_score"] > 0 or result.get("results")):
                # Verify submission was not unsubmitted & replaced while evaluation ran
                cur_sub = await _aio.to_thread(
                    repo.select, "final_submissions", {"id": sub_id}, None, 1, None, "id"
                )
                if cur_sub:
                    emit_eval = True
                    await _aio.to_thread(
                        repo.update,
                        "final_submissions",
                        {
                            "evaluation": result,
                            "score": result["score"],
                            "max_score": result["max_score"],
                            "updated_at": utcnow(),
                        },
                        {"id": sub_id},
                    )
            if emit_eval:
                hub.publish_faculty(
                    "evaluation",
                    slot["id"],
                    roll_number=cand["roll_number"],
                    score=result["score"],
                    max_score=result["max_score"],
                )
            return result

    @staticmethod
    def _sql_enabled(slot) -> bool:
        langs = slot.get("allowed_languages") or []
        return not langs or "sql" in langs

    def language_allowed(self, slot, file_path: str) -> bool:
        langs = slot.get("allowed_languages") or []
        if not langs:
            return True
        return detect_language(file_path) in langs

    # ------------------------------------------------------------------ similarity
    def similarity(self, slot_id: str, threshold: float = 0.45) -> List[Dict[str, Any]]:
        cands = {
            c["roll_number"]: c for c in repo.select("candidates", {"slot_id": slot_id})
        }
        ws: Dict[str, Dict[str, Any]] = {}
        for d in repo.select(
            "code_drafts",
            {"slot_id": slot_id},
            columns="roll_number,file_path,file_content,is_directory",
        ):
            if d.get("is_directory"):
                continue
            c = cands.get(d["roll_number"])
            if not c:
                continue
            ws.setdefault(
                d["roll_number"],
                {"name": c["full_name"], "set": c["assigned_set"], "files": {}},
            )["files"][d["file_path"]] = d["file_content"]
        # Remove the untouched starter code so identical templates do not count as copying.
        starters = {}
        for q in repo.select("question_sets", {"slot_id": slot_id}):
            for f in q.get("files") or []:
                starters[(q["set_code"], f["file_path"])] = f.get("file_content", "")
        for roll, w in ws.items():
            for path in list(w["files"]):
                if starters.get((w["set"], path), None) == w["files"][path]:
                    del w["files"][path]
        return similarity_report(ws, threshold)

    # ------------------------------------------------------------------ dashboard
    def dashboard(self, user: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        since = (_now() - timedelta(hours=1)).isoformat()
        is_scoped = bool(user and user.get("role") != "SUPER_ADMIN")
        if not is_scoped:
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                f_slots = pool.submit(self.list_slots, user)
                f_recent = pool.submit(
                    repo.select,
                    "security_telemetry",
                    [("timestamp", "gt", since), ("points", "gt", 0)],
                    [("timestamp", True)],
                    1000,
                    None,
                    "id,slot_id,severity",
                )
                slots = f_slots.result()
                slot_ids = {s["id"] for s in slots}
                recent = [r for r in f_recent.result() if r.get("slot_id") in slot_ids]
        else:
            slots = self.list_slots(user=user)
            slot_ids = {s["id"] for s in slots}
            if not slot_ids:
                recent = []
            else:
                where: List = [("timestamp", "gt", since), ("points", "gt", 0), ("slot_id", "in", list(slot_ids))]
                recent = repo.select(
                    "security_telemetry",
                    where,
                    order=[("timestamp", True)],
                    limit=1000,
                    columns="id,slot_id,severity",
                )
                recent = [r for r in recent if r.get("slot_id") in slot_ids]
        live = [s for s in slots if s["status"] == "LAUNCHED"]
        slot_ids = {s["id"] for s in slots}
        from main_state import presence

        return {
            "slots_total": len(slots),
            "slots_live": len(live),
            "slots_draft": sum(1 for s in slots if s["status"] == "DRAFT"),
            "slots_completed": sum(1 for s in slots if s["status"] == "COMPLETED"),
            "candidates_live": sum(int(s.get("active_candidates") or 0) for s in live),
            "candidates_online": (
                presence.online_count(slot_ids) if is_scoped else presence.online_count()
            ),
            "submissions_live": sum(
                int(s.get("submitted_candidates") or 0) for s in live
            ),
            "locked_live": sum(int(s.get("locked_candidates") or 0) for s in live),
            "anomalies_last_hour": len(recent),
            "critical_last_hour": sum(1 for r in recent if r["severity"] == "CRITICAL"),
            "live_slots": live,
        }

    # ------------------------------------------------------------------ branding
    def get_branding(self) -> Dict[str, str]:
        with self._branding_lock:
            cached = self._branding_cache
            if cached and (time.time() - cached[0]) < 300.0:
                return dict(cached[1])
        defaults = {
            "institution_name": "",
            "portal_title": "Online Examination System",
            "short_name": "EXAM",
            "logo_url": "",
        }
        try:
            rows = repo.select(
                "system_settings",
                [("key", "in", ["institution_name", "portal_title", "short_name", "logo_url"])],
            )
            for r in rows:
                k = r.get("key")
                if k in defaults:
                    defaults[k] = r.get("value", defaults[k])
            with self._branding_lock:
                self._branding_cache = (time.time(), dict(defaults))
        except Exception:
            pass
        return defaults

    def update_branding(
        self, data: Dict[str, Any], actor: Dict[str, Any], ip: str = ""
    ) -> Dict[str, str]:
        if not actor or actor.get("role") != "SUPER_ADMIN":
            raise ServiceError(
                403, "Only Super Administrators can update institution branding."
            )

        current = self.get_branding()
        now = utcnow()

        inst_name = str(
            data.get("institution_name")
            if "institution_name" in data
            else current["institution_name"]
        ).strip()[:100]
        portal_title = str(
            data.get("portal_title")
            if "portal_title" in data
            else current["portal_title"]
        ).strip()[:120]
        short_name = str(
            data.get("short_name") if "short_name" in data else current["short_name"]
        ).strip()[:20]
        logo_url = str(
            data.get("logo_url") if "logo_url" in data else current["logo_url"]
        ).strip()

        if len(logo_url) > 2_500_000:
            raise ServiceError(400, "Logo image is too large (maximum 2MB allowed).")

        updates = {
            "institution_name": inst_name,
            "portal_title": portal_title or "Online Examination System",
            "short_name": short_name or "EXAM",
            "logo_url": logo_url,
        }

        repo.upsert(
            "system_settings",
            [{"key": k, "value": v, "updated_at": now} for k, v in updates.items()],
            on_conflict="key",
        )

        with self._branding_lock:
            self._branding_cache = (time.time(), dict(updates))

        hub.publish_faculty("branding_updated", branding=dict(updates))

        self.audit(
            actor.get("email", "admin"),
            actor.get("role", "SUPER_ADMIN"),
            "BRANDING_UPDATED",
            "",
            "",
            {
                "institution_name": updates["institution_name"],
                "portal_title": updates["portal_title"],
                "short_name": updates["short_name"],
                "has_custom_logo": bool(updates["logo_url"]),
            },
            ip,
        )

        return updates


service = ExamService()
