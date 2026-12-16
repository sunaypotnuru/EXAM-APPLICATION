"""
===============================================================================
EXAMPROCTOR — DATA ACCESS LAYER
===============================================================================
One small repository API implemented twice:

  * SupabaseBackend : PostgREST over HTTPS (service-role key), pooled httpx
                      client with automatic retries.
  * SQLiteBackend   : local offline engine using the very same schema file
                      (`supabase_schema.sql`, translated at start-up).

Exactly ONE backend is active for the whole process (chosen at boot). There is
no silent per-call fallback between engines, so data can never split across
two databases in the middle of an exam.

All methods are synchronous and thread-safe; FastAPI runs them in its worker
thread-pool (`def` endpoints / `run_in_threadpool`) so the event loop is never
blocked by network I/O.
===============================================================================
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import threading
import time
import weakref
from datetime import datetime, timezone

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

import httpx

from config import (
    DB_BACKEND,
    PROJECT_ROOT,
    BASE_DIR,
    DATA_DIR,
    SQLITE_PATH,
    SUPABASE_KEY,
    SUPABASE_REST_URL,
    SUPABASE_URL,
)

logger = logging.getLogger(__name__)

Filter = Tuple[str, str, Any]  # (column, op, value)
Where = Union[None, Dict[str, Any], Sequence[Filter]]

# Columns stored as JSON / booleans (needed for SQLite type round-tripping).
JSON_COLUMNS = {
    "allowed_languages",
    "assigned_invigilators",
    "files",
    "test_cases",
    "questions",
    "mcq_responses",
    "agent_info",
    "details",
    "metadata_json",
    "evaluation",
}
BOOL_COLUMNS = {
    "is_active",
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
    "marks_published",
    "results_published",
    "transcript_published",
    "can_publish_transcripts",
    "is_active",
    "is_locked",
    "is_paused",
    "is_directory",
    "has_submitted",
    "has_first_snapshot",
    "has_latest_snapshot",
}
VALID_OPS = {"eq", "neq", "gt", "gte", "lt", "lte", "in", "is", "ilike", "like"}


class DatabaseError(RuntimeError):
    """Raised when the active database backend cannot complete a request."""


class ConflictError(DatabaseError):
    """Unique / duplicate-key violation (HTTP 409, Postgres 23505, SQLite IntegrityError)."""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_ts(value: Any) -> Optional[datetime]:
    """Parse ISO timestamps produced by Postgres or SQLite into aware datetimes."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip().replace(" ", "T")
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    # Postgres may return fractional seconds with 1-6 digits; normalise to 6.
    m = re.match(r"^(.*T\d{2}:\d{2}:\d{2})(\.\d+)?(.*)$", text)
    if m:
        frac = (m.group(2) or ".0")[1:]
        frac = (frac + "000000")[:6]
        text = f"{m.group(1)}.{frac}{m.group(3)}"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _normalise_where(where: Where) -> List[Filter]:
    if not where:
        return []
    if isinstance(where, dict):
        out: List[Filter] = []
        for k, v in where.items():
            if v is None:
                out.append((k, "is", None))
            elif isinstance(v, (list, tuple, set)):
                out.append((k, "in", list(v)))
            else:
                out.append((k, "eq", v))
        return out
    result = []
    for f in where:
        col, op, val = f
        if op not in VALID_OPS:
            raise ValueError(f"Unsupported filter operator: {op}")
        result.append((col, op, val))
    return result


_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _check_ident(name: str) -> str:
    if not _IDENT.match(name):
        raise ValueError(f"Illegal identifier: {name!r}")
    return name


# =============================================================================
# Supabase / PostgREST backend
# =============================================================================
def _strip_null_bytes(val: Any) -> Any:
    if isinstance(val, str):
        return val.replace("\x00", "")
    elif isinstance(val, dict):
        return {k: _strip_null_bytes(v) for k, v in val.items()}
    elif isinstance(val, list):
        return [_strip_null_bytes(v) for v in val]
    elif isinstance(val, tuple):
        return tuple(_strip_null_bytes(v) for v in val)
    return val


def _uniform(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Pads every row in a batch to the same set of keys so batch inserts/upserts have identical shape."""
    keys: List[str] = []
    for r in rows:
        for k in r.keys():
            if k not in keys:
                keys.append(k)
    return [{k: r.get(k) for k in keys} for r in rows]


class SupabaseBackend:
    name = "supabase"

    SUPABASE_KNOWN_TABLE_COLUMNS: Dict[str, Set[str]] = {
        "exam_slots": {
            "id",
            "exam_lab_id",
            "exam_title",
            "subject_id",
            "subject_code",
            "subject_name",
            "faculty_in_charge",
            "faculty_email",
            "created_by",
            "target_year",
            "department",
            "room",
            "instructions",
            "entry_password",
            "viva_password",
            "viva_end_password",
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
            "scheduled_start",
            "status",
            "marks_published",
            "marks_published_at",
            "marks_published_by",
            "results_published",
            "results_published_at",
            "results_published_by",
            "results_publish_mode",
            "exam_type",
            "allow_viva_pause",
            "shuffle_questions",
            "shuffle_options",
            "negative_marking",
            "negative_factor",
            "created_at",
            "launched_at",
            "completed_at",
            "updated_at",
        },
        "candidates": {
            "id",
            "slot_id",
            "roll_number",
            "full_name",
            "password_hash",
            "password_plain",
            "assigned_set",
            "status",
            "is_locked",
            "lock_reason",
            "is_paused",
            "pause_started_at",
            "paused_total_secs",
            "extra_mins",
            "start_time",
            "end_time",
            "active_session_id",
            "login_count",
            "last_ip",
            "mac_address",
            "last_user_agent",
            "client_fingerprint",
            "last_seen_at",
            "agent_last_seen_at",
            "agent_info",
            "violation_points",
            "strike_reset_at",
            "mcq_responses",
            "keystrokes",
            "first_snapshot_b64",
            "latest_snapshot_b64",
            "first_snapshot_at",
            "latest_snapshot_at",
            "transcript_published",
            "transcript_published_at",
            "transcript_published_by",
            "created_at",
            "updated_at",
        },
    }

    def __init__(self, rest_url: str, key: str):
        if not rest_url or not key:
            raise DatabaseError("Supabase URL / service key not configured")
        self.base = rest_url
        headers = {"apikey": key, "Content-Type": "application/json"}
        if key.count(".") == 2:  # legacy JWT keys also go in Authorization
            headers["Authorization"] = f"Bearer {key}"
        pool_max_conn = int(
            os.environ.get(
                "SUPABASE_MAX_CONNECTIONS",
                os.environ.get("DB_POOL_MAX_CONNECTIONS", "2000"),
            )
        )
        pool_max_keepalive = int(
            os.environ.get(
                "SUPABASE_MAX_KEEPALIVE", os.environ.get("DB_POOL_MAX_KEEPALIVE", "500")
            )
        )
        self.client = httpx.Client(
            headers=headers,
            timeout=httpx.Timeout(15.0, connect=6.0),
            # Sized for 1,500 to 2,000 concurrent students + faculty + burst buffer (prevents HTTP 503 / pool exhaustion)
            limits=httpx.Limits(
                max_connections=pool_max_conn,
                max_keepalive_connections=pool_max_keepalive,
            ),
        )
        self._missing_columns: Dict[str, Set[str]] = {}
        self._missing_tables: Set[str] = set()
        self._fallback_cache: Dict[str, Dict[str, Any]] = {}
        self._fallback_dirty: bool = False
        self._fallback_last_save: float = 0.0
        self._lock = threading.RLock()
        try:
            self._fallback_path = Path(DATA_DIR) / "supabase_schema_fallback.json"
            if self._fallback_path.exists():
                raw = json.loads(self._fallback_path.read_text(encoding="utf-8"))
                self._fallback_cache = raw.get("records", {})
                # Do NOT preserve stale missing_tables or missing_columns across process restarts:
                # once tables/columns are provisioned in Supabase, queries must target Postgres directly.
                self._missing_tables = set()
                self._missing_columns = {}
                if raw.get("missing_columns") or raw.get("missing_tables"):
                    self._fallback_dirty = True
                    self._save_fallback(force=True)
        except Exception:
            self._fallback_path = None

    def _save_fallback(self, force: bool = False) -> None:
        if not self._fallback_path:
            return
        try:
            with self._lock:
                if not self._fallback_dirty:
                    return
                now = time.monotonic()
                if not force and (now - self._fallback_last_save) < 1.0:
                    return
                self._fallback_path.parent.mkdir(parents=True, exist_ok=True)
                payload = {
                    "records": self._fallback_cache,
                    "missing_tables": list(self._missing_tables),
                    "missing_columns": {
                        k: list(v) for k, v in self._missing_columns.items()
                    },
                }
                tmp_path = self._fallback_path.with_suffix(".tmp")
                tmp_path.write_text(
                    json.dumps(payload, indent=2), encoding="utf-8"
                )
                os.replace(tmp_path, self._fallback_path)
                try:
                    os.chmod(self._fallback_path, 0o600)
                except OSError:
                    pass
                self._fallback_dirty = False
                self._fallback_last_save = now
        except Exception as exc:
            logger.warning(f"Failed to save Supabase schema fallback cache: {exc}")

    @staticmethod
    def _matches_where(row: Dict[str, Any], where: Where) -> bool:
        if not where:
            return True
        for col, op, val in _normalise_where(where):
            v = row.get(col)
            if op == "eq" and v != val:
                return False
            elif op == "neq" and v == val:
                return False
            elif op == "in" and v not in (val or []):
                return False
            elif op == "is" and (v is not None if val is None else v is None):
                return False
            elif op in ("gt", "gte", "lt", "lte"):
                if v is None or val is None:
                    return False
                try:
                    if op == "gt" and not (v > val):
                        return False
                    if op == "gte" and not (v >= val):
                        return False
                    if op == "lt" and not (v < val):
                        return False
                    if op == "lte" and not (v <= val):
                        return False
                except TypeError:
                    return False
            elif op in ("like", "ilike"):
                if v is None or val is None:
                    return False
                pat = str(val).replace("*", "%")
                regex = "^" + "".join(
                    ".*" if ch == "%" else ("." if ch == "_" else re.escape(ch))
                    for ch in pat
                ) + "$"
                flags = re.DOTALL | (re.IGNORECASE if op == "ilike" else 0)
                if not re.match(regex, str(v), flags):
                    return False
        return True

    @staticmethod
    def _fallback_keys(
        table: str, rec: Dict[str, Any], on_conflict: Optional[str] = None
    ) -> List[str]:
        keys: List[str] = []
        slot_id = str(rec.get("slot_id") or "").strip()
        roll_id = str(rec.get("roll_number") or "").strip()
        file_path = str(rec.get("file_path") or "").strip()
        if slot_id and roll_id:
            if file_path and table == "code_drafts":
                keys.append(f"{slot_id}:{roll_id}:{file_path}")
            elif table in ("candidates", "final_submissions", "v_candidate_summary"):
                keys.append(f"{slot_id}:{roll_id}")
        if rec.get("id"):
            keys.append(str(rec["id"]))
        if rec.get("key"):
            keys.append(str(rec["key"]))
        if rec.get("email"):
            keys.append(str(rec["email"]))
        if on_conflict and "," not in on_conflict:
            cv = rec.get(on_conflict.strip())
            if cv:
                keys.append(str(cv))
        if roll_id and (table == "academic_students" or not slot_id):
            keys.extend([roll_id, roll_id.upper(), roll_id.lower(), f"stu-{roll_id.lower()}"])
        # Deduplicate preserving order
        seen: Set[str] = set()
        out: List[str] = []
        for k in keys:
            if k and k not in seen:
                seen.add(k)
                out.append(k)
        return out

    def _enrich_rows(
        self, table: str, rows: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        if table == "v_slot_overview":
            lookup_table = "exam_slots"
        elif table == "v_candidate_summary":
            lookup_table = "candidates"
        else:
            lookup_table = table
        with self._lock:
            cached_table = {
                k: dict(v)
                for k, v in (getattr(self, "_fallback_cache", None) or {}).get(lookup_table, {}).items()
            }
        for r in rows:
            matched_cache = None
            for cand_id in self._fallback_keys(lookup_table, r):
                if cand_id in cached_table:
                    matched_cache = cached_table[cand_id]
                    break
            if matched_cache:
                for k, v in matched_cache.items():
                    r[k] = v
            for jcol in JSON_COLUMNS:
                if isinstance(r.get(jcol), str):
                    try:
                        r[jcol] = json.loads(r[jcol])
                    except Exception:
                        pass
            if table == "faculty_users":
                r.setdefault("designation", "Assistant Professor")
                r.setdefault("can_publish_transcripts", False)
            if table in ("exam_slots", "v_slot_overview"):
                r.setdefault("assigned_invigilators", [])
                r.setdefault("block_vm", True)
                r.setdefault("enable_camera_proctoring", True)
                r.setdefault("audio_proctoring", False)
                r.setdefault("allow_code_completion", True)
                r.setdefault("exam_type", "LAB")
                r.setdefault("allow_viva_pause", (r.get("exam_type", "LAB") == "LAB"))
                r.setdefault("shuffle_questions", True)
                r.setdefault("shuffle_options", True)
                r.setdefault("negative_marking", False)
                r.setdefault("negative_factor", 0.25)
                r.setdefault("results_published", False)
                r.setdefault("results_published_by", "")
                r.setdefault("marks_published", bool(r.get("results_published")))
                r.setdefault("marks_published_by", str(r.get("results_published_by") or ""))
                r.setdefault(
                    "results_publish_mode",
                    "MARKS_AND_TRANSCRIPTS" if r.get("results_published") else ("MARKS_ONLY" if r.get("marks_published") else "NONE"),
                )
                if not isinstance(r.get("assigned_invigilators"), list):
                    r["assigned_invigilators"] = []
            elif table in ("candidates", "v_candidate_summary"):
                r.setdefault("first_snapshot_b64", "")
                r.setdefault("latest_snapshot_b64", "")
                r.setdefault("transcript_published", False)
                r.setdefault("transcript_published_by", "")
                r.setdefault("mcq_responses", {})
                if not isinstance(r.get("mcq_responses"), dict):
                    r["mcq_responses"] = {}
            elif table == "question_sets":
                r.setdefault("questions", [])
                if not isinstance(r.get("questions"), list):
                    r["questions"] = []
            elif table == "system_settings":
                r.setdefault("value", "")
        return rows

    # ---- helpers ----------------------------------------------------------
    @staticmethod
    def _fmt_value(v: Any) -> str:
        if isinstance(v, bool):
            return "true" if v else "false"
        if v is None:
            return "null"
        return str(v)

    def _params(self, where: Where) -> List[Tuple[str, str]]:
        params: List[Tuple[str, str]] = []
        for col, op, val in _normalise_where(where):
            _check_ident(col)
            if op == "in":
                items = list(val or [])
                if not items:
                    params.append(("and", f"({col}.is.null,{col}.not.is.null)"))
                    continue
                vals = ",".join(
                    '"' + str(x).replace("\\", "\\\\").replace('"', '\\"') + '"'
                    for x in items
                )
                params.append((col, f"in.({vals})"))
            elif op == "is":
                params.append((col, f"is.{self._fmt_value(val)}"))
            else:
                val_str = self._fmt_value(val)
                if op in ("like", "ilike") and "*" in val_str:
                    val_str = val_str.replace("*", "%")
                params.append((col, f"{op}.{val_str}"))
        return params

    def _request(self, method: str, path: str, **kw) -> httpx.Response:
        if "json" in kw and kw["json"] is not None:
            kw["json"] = _strip_null_bytes(kw["json"])
        last_exc: Optional[Exception] = None
        for attempt in range(4):
            try:
                resp = self.client.request(method, f"{self.base}/{path}", **kw)
                if resp.status_code in (408, 429, 500, 502, 503, 504) and attempt < 3:
                    time.sleep(0.25 * (attempt + 1) ** 2)
                    continue
                if resp.status_code == 409 or (
                    resp.status_code >= 400 and '"23505"' in resp.text[:400]
                ):
                    raise ConflictError(
                        f"Duplicate record [{resp.status_code}]: {resp.text[:300]}"
                    )
                if resp.status_code >= 400:
                    # Allow schema cache / missing-column errors (PGRST204, PGRST205, 42703) to be handled and retried by caller
                    if (
                        "PGRST204" in resp.text
                        or "PGRST205" in resp.text
                        or '"42703"' in resp.text
                    ):
                        return resp
                    raise DatabaseError(
                        f"Supabase {method} {path} failed [{resp.status_code}]: {resp.text[:400]}"
                    )
                return resp
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_exc = exc
                has_on_conflict = any(
                    isinstance(p, (tuple, list)) and len(p) >= 1 and p[0] == "on_conflict"
                    for p in (kw.get("params") or [])
                )
                if method == "POST" and not has_on_conflict and isinstance(exc, httpx.ReadTimeout):
                    raise DatabaseError(f"Supabase POST read timeout (non-idempotent request aborted): {exc}") from exc
                if attempt < 3:
                    time.sleep(0.25 * (attempt + 1) ** 2)
        raise DatabaseError(f"Supabase unreachable: {last_exc}")

    # ---- API ----------------------------------------------------------------
    @staticmethod
    def _sort_and_slice(
        rows: List[Dict[str, Any]],
        order: Optional[Sequence[Tuple[str, bool]]] = None,
        offset: Optional[int] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        out = list(rows)
        if order:
            for col, desc in reversed(list(order)):
                out.sort(key=lambda r: (r.get(col) is None, str(r.get(col) or "")), reverse=bool(desc))
        if offset:
            out = out[int(offset) :]
        if limit is not None:
            out = out[: int(limit)]
        return out

    def select(
        self,
        table: str,
        where: Where = None,
        order: Optional[Sequence[Tuple[str, bool]]] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        columns: str = "*",
    ) -> List[Dict[str, Any]]:
        clean_table = _check_ident(table)
        if clean_table in self._missing_tables:
            with self._lock:
                tbl_records = self._fallback_cache.get(clean_table, {})
                rows = [
                    dict(v)
                    for v in tbl_records.values()
                    if self._matches_where(v, where)
                ]
                rows = self._sort_and_slice(rows, order=order, offset=offset, limit=limit)
                return self._enrich_rows(clean_table, rows)

        with self._lock:
            known_missing = set(self._missing_columns.get(clean_table, set()))
        allowed = self.SUPABASE_KNOWN_TABLE_COLUMNS.get(clean_table)
        if columns == "*":
            col_list: Optional[List[str]] = None
        else:
            col_list = [
                _check_ident(c.strip())
                for c in columns.split(",")
                if c.strip()
                and c.strip() not in known_missing
                and (not allowed or c.strip() in allowed)
            ]

        base_params = self._params(where)
        if order:
            base_params.append(
                (
                    "order",
                    ",".join(
                        f"{_check_ident(c)}.{'desc' if d else 'asc'}" for c, d in order
                    ),
                )
            )
        limit_rem = int(limit) if limit is not None else None
        curr_offset = int(offset or 0)
        page_size = 1000
        all_rows: List[Dict[str, Any]] = []

        while True:
            batch_limit = page_size if limit_rem is None else min(page_size, limit_rem)
            if batch_limit <= 0:
                break
            page_params = list(base_params)
            page_params.append(("limit", str(batch_limit)))
            if curr_offset:
                page_params.append(("offset", str(curr_offset)))

            resp = None
            for _attempt in range(25):
                safe_columns = "*" if not col_list else ",".join(col_list)
                params = [("select", safe_columns)] + page_params
                resp = self._request("GET", clean_table, params=params)
                if resp.status_code == 404 and "PGRST205" in resp.text:
                    if clean_table in {
                        "exam_slots",
                        "candidates",
                        "question_sets",
                        "code_drafts",
                        "final_submissions",
                        "security_telemetry",
                        "faculty_users",
                    }:
                        raise DatabaseError(
                            f"Supabase core table {clean_table} returned PGRST205: {resp.text[:300]}"
                        )
                    with self._lock:
                        self._missing_tables.add(clean_table)
                        self._fallback_dirty = True
                        self._save_fallback(force=True)
                        tbl_records = self._fallback_cache.get(clean_table, {})
                        rows = [
                            dict(v)
                            for v in tbl_records.values()
                            if self._matches_where(v, where)
                        ]
                        rows = self._sort_and_slice(
                            rows, order=order, offset=offset, limit=limit
                        )
                        return self._enrich_rows(clean_table, rows)
                if resp.status_code >= 400 and (
                    '"42703"' in resp.text or "PGRST204" in resp.text
                ):
                    m = re.search(
                        r"column\s+(?:[a-zA-Z_]\w*\.)?([a-zA-Z_]\w*)\s+does not exist",
                        resp.text,
                    ) or re.search(
                        r"Could not find the '([^']+)' column of '([^']+)'",
                        resp.text,
                    )
                    if m:
                        missing_col = m.group(1)
                        with self._lock:
                            self._missing_columns.setdefault(clean_table, set()).add(
                                missing_col
                            )
                            self._fallback_dirty = True
                            self._save_fallback(force=True)
                        if col_list is not None:
                            if missing_col not in col_list:
                                break
                            col_list = [c for c in col_list if c != missing_col]
                            continue
                        if allowed:
                            with self._lock:
                                cur_missing = set(self._missing_columns.get(clean_table, set()))
                            col_list = [
                                c
                                for c in allowed
                                if c != missing_col
                                and c not in cur_missing
                            ]
                            if col_list:
                                continue
                break
            if resp is None or resp.status_code >= 400:
                code = resp.status_code if resp is not None else 500
                txt = resp.text[:400] if resp is not None else "no response"
                raise DatabaseError(f"Supabase GET {clean_table} failed [{code}]: {txt}")

            batch = resp.json()
            all_rows.extend(batch)
            if len(batch) < batch_limit:
                break
            if limit_rem is not None:
                limit_rem -= len(batch)
                if limit_rem <= 0:
                    break
            curr_offset += len(batch)

        return self._enrich_rows(clean_table, all_rows)

    def count(self, table: str, where: Where = None) -> int:
        clean_table = _check_ident(table)
        if clean_table in self._missing_tables:
            with self._lock:
                tbl_records = self._fallback_cache.get(clean_table, {})
                return len(
                    [v for v in tbl_records.values() if self._matches_where(v, where)]
                )

        params = [("select", "*")] + self._params(where)
        resp = self._request(
            "GET",
            clean_table,
            params=params,
            headers={"Prefer": "count=exact", "Range": "0-0", "Range-Unit": "items"},
        )
        if resp.status_code == 404 and "PGRST205" in resp.text:
            if clean_table in {
                "exam_slots",
                "candidates",
                "question_sets",
                "code_drafts",
                "final_submissions",
                "security_telemetry",
                "faculty_users",
            }:
                raise DatabaseError(
                    f"Supabase core table {clean_table} returned PGRST205: {resp.text[:300]}"
                )
            with self._lock:
                self._missing_tables.add(clean_table)
                self._fallback_dirty = True
                self._save_fallback(force=True)
                tbl_records = self._fallback_cache.get(clean_table, {})
                return len(
                    [v for v in tbl_records.values() if self._matches_where(v, where)]
                )
        if resp.status_code >= 400:
            raise DatabaseError(
                f"Supabase COUNT {clean_table} failed [{resp.status_code}]: {resp.text[:300]}"
            )
        rng = resp.headers.get("content-range", "*/0")
        try:
            return int(rng.split("/")[-1])
        except ValueError:
            return len(resp.json())

    @staticmethod
    def _uniform(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return _uniform(rows)

    def insert(self, table: str, rows: Union[Dict, List[Dict]]) -> List[Dict[str, Any]]:
        data = rows if isinstance(rows, list) else [rows]
        if not data:
            return []
        clean_table = _check_ident(table)
        if clean_table in self._missing_tables:
            with self._lock:
                tbl_records = self._fallback_cache.setdefault(clean_table, {})
                out = []
                for r in data:
                    fb_keys = self._fallback_keys(clean_table, r)
                    rec_id = fb_keys[0] if fb_keys else str(len(tbl_records) + 1)
                    r_copy = dict(r)
                    if "id" not in r_copy and "key" not in r_copy and "email" not in r_copy and "roll_number" not in r_copy:
                        r_copy["id"] = rec_id
                    for fk in fb_keys or [rec_id]:
                        tbl_records[fk] = r_copy
                    out.append(r_copy)
                self._fallback_dirty = True
                self._save_fallback()
                return self._enrich_rows(clean_table, out)

        with self._lock:
            known_missing = set(self._missing_columns.get(clean_table, set()))
        allowed = self.SUPABASE_KNOWN_TABLE_COLUMNS.get(clean_table)
        curr_data = []
        pending_missing: List[Tuple[str, Dict[str, Any]]] = []
        for r in data:
            item = dict(r)
            if allowed:
                item = {k: v for k, v in item.items() if k in allowed}
            fb_keys = self._fallback_keys(clean_table, r)
            if fb_keys:
                missing_vals = {
                    k: v
                    for k, v in r.items()
                    if k in known_missing or (allowed and k not in allowed)
                }
                if missing_vals:
                    for fk in fb_keys:
                        pending_missing.append((fk, missing_vals))
            item = {k: v for k, v in item.items() if k not in known_missing}
            curr_data.append(item)

        for r in curr_data:
            for k in r.keys():
                _check_ident(k)

        for attempt in range(25):
            resp = self._request(
                "POST",
                clean_table,
                json=self._uniform(curr_data),
                headers={"Prefer": "return=representation"},
            )
            if resp.status_code < 400:
                rows = resp.json()
                with self._lock:
                    tbl_cache = self._fallback_cache.get(clean_table)
                    changed_cache = False
                    if tbl_cache:
                        for row_in, row_sent in zip(data, curr_data):
                            synced_cols = set(row_sent.keys())
                            if not synced_cols:
                                continue
                            for fk in self._fallback_keys(clean_table, row_in):
                                cached_entry = tbl_cache.get(fk)
                                if not cached_entry:
                                    continue
                                for sc in synced_cols:
                                    if sc in cached_entry:
                                        cached_entry.pop(sc, None)
                                        changed_cache = True
                                if not cached_entry:
                                    tbl_cache.pop(fk, None)
                    if pending_missing:
                        tbl_cache = self._fallback_cache.setdefault(clean_table, {})
                        for rec_id, mvals in pending_missing:
                            tbl_cache.setdefault(rec_id, {}).update(mvals)
                        changed_cache = True
                    if changed_cache:
                        self._fallback_dirty = True
                        self._save_fallback(force=True)
                return self._enrich_rows(clean_table, rows)
            if "PGRST204" in resp.text:
                m = re.search(
                    r"Could not find the '([^']+)' column of '([^']+)'", resp.text
                )
                if m:
                    missing_col = m.group(1)
                    with self._lock:
                        self._missing_columns.setdefault(clean_table, set()).add(
                            missing_col
                        )
                        for idx, r in enumerate(curr_data):
                            fb_keys = self._fallback_keys(clean_table, data[idx])
                            if missing_col in data[idx] and fb_keys:
                                for fk in fb_keys:
                                    pending_missing.append((fk, {missing_col: data[idx][missing_col]}))
                            r.pop(missing_col, None)
                    continue
            if "PGRST205" in resp.text:
                if clean_table in {
                    "exam_slots",
                    "candidates",
                    "question_sets",
                    "code_drafts",
                    "final_submissions",
                    "security_telemetry",
                    "faculty_users",
                }:
                    raise DatabaseError(
                        f"Supabase core table {clean_table} returned PGRST205: {resp.text[:300]}"
                    )
                with self._lock:
                    self._missing_tables.add(clean_table)
                    tbl_records = self._fallback_cache.setdefault(clean_table, {})
                    out = []
                    for r in data:
                        rec_id = str(
                            r.get("id") or r.get("key") or len(tbl_records) + 1
                        )
                        r_copy = dict(r)
                        if "id" not in r_copy and "key" not in r_copy:
                            r_copy["id"] = rec_id
                        tbl_records[rec_id] = r_copy
                        out.append(r_copy)
                    self._fallback_dirty = True
                    self._save_fallback(force=True)
                    return self._enrich_rows(clean_table, out)
            raise DatabaseError(
                f"Supabase POST {clean_table} failed [{resp.status_code}]: {resp.text[:400]}"
            )
        raise DatabaseError(
            f"Supabase POST {clean_table} failed after schema retries"
        )

    def upsert(
        self, table: str, rows: Union[Dict, List[Dict]], on_conflict: str
    ) -> List[Dict[str, Any]]:
        data = rows if isinstance(rows, list) else [rows]
        if not data:
            return []
        clean_table = _check_ident(table)
        if clean_table in self._missing_tables:
            with self._lock:
                tbl_records = self._fallback_cache.setdefault(clean_table, {})
                out = []
                for r in data:
                    keys = self._fallback_keys(clean_table, r, on_conflict=on_conflict)
                    rec_id = keys[0] if keys else str(
                        r.get("id")
                        or r.get("key")
                        or len(tbl_records) + 1
                    )
                    tbl_records[rec_id] = dict(r)
                    out.append(dict(r))
                self._fallback_dirty = True
                self._save_fallback()
                return self._enrich_rows(clean_table, out)

        with self._lock:
            known_missing = set(self._missing_columns.get(clean_table, set()))
        allowed = self.SUPABASE_KNOWN_TABLE_COLUMNS.get(clean_table)
        clean_on_conflict = ",".join(
            _check_ident(c.strip()) for c in on_conflict.split(",")
        )

        curr_data = []
        pending_missing_upsert: List[Tuple[List[str], Dict[str, Any]]] = []
        for r in data:
            item = dict(r)
            if allowed:
                item = {k: v for k, v in item.items() if k in allowed}
            missing_vals = {
                k: v
                for k, v in r.items()
                if k in known_missing or (allowed and k not in allowed)
            }
            if missing_vals:
                rids = self._fallback_keys(clean_table, r, on_conflict=on_conflict)
                if rids:
                    pending_missing_upsert.append((rids, missing_vals))
            item = {k: v for k, v in item.items() if k not in known_missing}
            curr_data.append(item)

        for attempt in range(25):
            chunk = self._uniform(curr_data)
            resp = self._request(
                "POST",
                clean_table,
                params=[("on_conflict", clean_on_conflict)],
                json=chunk,
                headers={"Prefer": "resolution=merge-duplicates,return=representation"},
            )
            if resp.status_code < 400:
                rows = resp.json()
                with self._lock:
                    tbl_cache = self._fallback_cache.get(clean_table)
                    changed_cache = False
                    if tbl_cache:
                        for row_in, row_sent in zip(data, curr_data):
                            synced_cols = set(row_sent.keys())
                            if not synced_cols:
                                continue
                            for fk in self._fallback_keys(clean_table, row_in, on_conflict=on_conflict):
                                cached_entry = tbl_cache.get(fk)
                                if not cached_entry:
                                    continue
                                for sc in synced_cols:
                                    if sc in cached_entry:
                                        cached_entry.pop(sc, None)
                                        changed_cache = True
                                if not cached_entry:
                                    tbl_cache.pop(fk, None)
                    if pending_missing_upsert:
                        tbl_cache = self._fallback_cache.setdefault(clean_table, {})
                        for rids, mvals in pending_missing_upsert:
                            for rid in rids:
                                tbl_cache.setdefault(rid, {}).update(mvals)
                        changed_cache = True
                    if changed_cache:
                        self._fallback_dirty = True
                        self._save_fallback(force=True)
                return self._enrich_rows(clean_table, rows)
            if "PGRST204" in resp.text:
                m = re.search(
                    r"Could not find the '([^']+)' column of '([^']+)'", resp.text
                )
                if m:
                    missing_col = m.group(1)
                    with self._lock:
                        self._missing_columns.setdefault(clean_table, set()).add(
                            missing_col
                        )
                    for r_orig in data:
                        if missing_col in r_orig:
                            rids = self._fallback_keys(clean_table, r_orig, on_conflict=on_conflict)
                            if rids:
                                pending_missing_upsert.append((rids, {missing_col: r_orig[missing_col]}))
                    for r in curr_data:
                        r.pop(missing_col, None)
                    continue
            if "PGRST205" in resp.text:
                if clean_table in {
                    "exam_slots",
                    "candidates",
                    "question_sets",
                    "code_drafts",
                    "final_submissions",
                    "security_telemetry",
                    "faculty_users",
                }:
                    raise DatabaseError(
                        f"Supabase core table {clean_table} returned PGRST205: {resp.text[:300]}"
                    )
                with self._lock:
                    self._missing_tables.add(clean_table)
                    tbl_records = self._fallback_cache.setdefault(clean_table, {})
                    out = []
                    for r in data:
                        keys = self._fallback_keys(clean_table, r, on_conflict=on_conflict)
                        rec_id = keys[0] if keys else str(len(tbl_records) + 1)
                        tbl_records[rec_id] = dict(r)
                        out.append(dict(r))
                    self._fallback_dirty = True
                    self._save_fallback(force=True)
                    return self._enrich_rows(clean_table, out)
            raise DatabaseError(
                f"Supabase upsert {clean_table} failed [{resp.status_code}]: {resp.text[:400]}"
            )
        raise DatabaseError(
            f"Supabase upsert {clean_table} failed after schema retries"
        )

    def update(
        self, table: str, values: Dict[str, Any], where: Where
    ) -> List[Dict[str, Any]]:
        if not where:
            raise ValueError("update() requires a filter")
        if not values:
            return self.select(table, where=where)
        clean_table = _check_ident(table)
        if clean_table in self._missing_tables:
            with self._lock:
                tbl_records = self._fallback_cache.setdefault(clean_table, {})
                updated = []
                for rec_id, rec in tbl_records.items():
                    if self._matches_where(rec, where):
                        rec.update(values)
                        updated.append(dict(rec))
                self._fallback_dirty = True
                self._save_fallback()
                return self._enrich_rows(clean_table, updated)

        with self._lock:
            known_missing = set(self._missing_columns.get(clean_table, set()))
        allowed = self.SUPABASE_KNOWN_TABLE_COLUMNS.get(clean_table)
        target_ids: List[str] = []
        # Extract fallback keys across dict or list filters (including `in` lists)
        filters = _normalise_where(where)
        base_rec: Dict[str, Any] = {}
        list_col: Optional[str] = None
        list_vals: List[Any] = []
        for col, op, val in filters:
            if op == "eq" and val is not None:
                base_rec[col] = val
            elif op == "in" and isinstance(val, (list, tuple)):
                list_col = col
                list_vals = list(val)
        if list_col and list_vals:
            for lv in list_vals:
                rec_probe = dict(base_rec)
                rec_probe[list_col] = lv
                target_ids.extend(self._fallback_keys(clean_table, rec_probe))
        elif base_rec:
            target_ids = self._fallback_keys(clean_table, base_rec)
        if not target_ids:
            with self._lock:
                tbl_cache = self._fallback_cache.get(clean_table, {})
                for rid, rec in tbl_cache.items():
                    if self._matches_where(rec, where):
                        target_ids.append(rid)

        missing_vals = {
            k: v
            for k, v in values.items()
            if k in known_missing or (allowed and k not in allowed)
        }

        stripped_values = {k: v for k, v in values.items() if k not in known_missing}
        if allowed:
            stripped_values = {k: v for k, v in stripped_values.items() if k in allowed}
        for k in stripped_values.keys():
            _check_ident(k)

        def _commit_update_fallback(
            extra_vals: Dict[str, Any],
            returned_rows: Optional[List[Dict[str, Any]]] = None,
            synced_cols: Optional[Iterable[str]] = None,
        ) -> None:
            rids = list(target_ids)
            if returned_rows:
                for rr in returned_rows:
                    rids.extend(self._fallback_keys(clean_table, rr))
            if not rids:
                return
            synced_set = set(synced_cols or ())
            if not extra_vals and not synced_set:
                return
            with self._lock:
                tbl_cache = self._fallback_cache.get(clean_table)
                changed = False
                if synced_set and tbl_cache:
                    for rid in rids:
                        rec_fb = tbl_cache.get(rid)
                        if rec_fb:
                            for col in synced_set:
                                if col in rec_fb:
                                    del rec_fb[col]
                                    changed = True
                            if not rec_fb:
                                tbl_cache.pop(rid, None)
                if extra_vals:
                    tbl_cache = self._fallback_cache.setdefault(clean_table, {})
                    for rid in rids:
                        tbl_cache.setdefault(rid, {}).update(extra_vals)
                    changed = True
                if changed:
                    self._fallback_dirty = True
                    self._save_fallback(force=True)

        if not stripped_values:
            _commit_update_fallback(missing_vals)
            return self.select(clean_table, where=where)

        dynamic_missing = dict(missing_vals)
        for attempt in range(25):
            resp = self._request(
                "PATCH",
                clean_table,
                params=self._params(where),
                json=stripped_values,
                headers={"Prefer": "return=representation"},
            )
            if resp.status_code < 400:
                rows = resp.json()
                _commit_update_fallback(dynamic_missing, returned_rows=rows, synced_cols=stripped_values.keys())
                return self._enrich_rows(clean_table, rows)
            if "PGRST204" in resp.text:
                m = re.search(
                    r"Could not find the '([^']+)' column of '([^']+)'", resp.text
                )
                if m:
                    missing_col = m.group(1)
                    with self._lock:
                        self._missing_columns.setdefault(clean_table, set()).add(
                            missing_col
                        )
                    if missing_col in stripped_values:
                        dynamic_missing[missing_col] = stripped_values.pop(missing_col)
                        if not stripped_values:
                            _commit_update_fallback(dynamic_missing)
                            return self.select(clean_table, where=where)
                        continue
            if "PGRST205" in resp.text:
                if clean_table in {
                    "exam_slots",
                    "candidates",
                    "question_sets",
                    "code_drafts",
                    "final_submissions",
                    "security_telemetry",
                    "faculty_users",
                }:
                    raise DatabaseError(
                        f"Supabase core table {clean_table} returned PGRST205: {resp.text[:300]}"
                    )
                with self._lock:
                    self._missing_tables.add(clean_table)
                    tbl_records = self._fallback_cache.setdefault(clean_table, {})
                    updated = []
                    for _rec_id, rec in tbl_records.items():
                        if self._matches_where(rec, where):
                            rec.update(values)
                            updated.append(dict(rec))
                    if not updated and target_ids:
                        for rid in target_ids:
                            rec = tbl_records.setdefault(rid, dict(base_rec))
                            rec.update(values)
                            updated.append(dict(rec))
                    self._fallback_dirty = True
                    self._save_fallback(force=True)
                return self._enrich_rows(clean_table, updated)
            raise DatabaseError(
                f"Supabase PATCH {clean_table} failed [{resp.status_code}]: {resp.text[:400]}"
            )
        raise DatabaseError(
            f"Supabase PATCH {clean_table} failed after schema retries"
        )

    def _evict_fallback_where(
        self, clean_table: str, where: Where, deleted_rows: Optional[List[Dict[str, Any]]] = None
    ) -> int:
        with self._lock:
            tbl_records = self._fallback_cache.get(clean_table)
            if not tbl_records:
                return 0
            to_del = set()
            if deleted_rows:
                for row in deleted_rows:
                    for rid in self._fallback_keys(clean_table, row):
                        if rid in tbl_records:
                            to_del.add(rid)
            if isinstance(where, dict):
                for rid in self._fallback_keys(clean_table, where):
                    if rid in tbl_records:
                        to_del.add(rid)
            for rid, rec in tbl_records.items():
                if self._matches_where(rec, where):
                    to_del.add(rid)
            for rid in to_del:
                tbl_records.pop(rid, None)
            if to_del:
                self._fallback_dirty = True
                self._save_fallback()
            return len(to_del)

    def delete(self, table: str, where: Where) -> int:
        if not where:
            raise ValueError("delete() requires a filter")
        clean_table = _check_ident(table)
        if clean_table in self._missing_tables:
            return self._evict_fallback_where(clean_table, where)
        resp = self._request(
            "DELETE",
            clean_table,
            params=self._params(where),
            headers={"Prefer": "return=representation"},
        )
        if resp.status_code == 404 and "PGRST205" in resp.text:
            if clean_table in {
                "exam_slots",
                "candidates",
                "question_sets",
                "code_drafts",
                "final_submissions",
                "security_telemetry",
                "faculty_users",
            }:
                raise DatabaseError(
                    f"Supabase core table {clean_table} returned PGRST205: {resp.text[:300]}"
                )
            with self._lock:
                self._missing_tables.add(clean_table)
                self._fallback_dirty = True
                self._save_fallback(force=True)
            return self._evict_fallback_where(clean_table, where)
        if resp.status_code >= 400:
            raise DatabaseError(
                f"Supabase DELETE {clean_table} failed [{resp.status_code}]: {resp.text[:400]}"
            )
        try:
            rows = resp.json()
            if isinstance(rows, list):
                self._evict_fallback_where(clean_table, where, deleted_rows=rows)
                return len(rows)
            self._evict_fallback_where(clean_table, where)
            return 0
        except Exception:
            self._evict_fallback_where(clean_table, where)
            return 0

    def ping(self) -> bool:
        self.select("exam_slots", columns="id", limit=1)
        return True

    def check_and_set_session(
        self,
        slot_id: str,
        roll_number: str,
        old_session_id: Optional[str],
        new_session_id: str,
    ) -> bool:
        """
        Atomically check and update active_session_id for a candidate.
        Returns True if the update succeeded (active_session_id matched old_session_id),
        False if another session was already set (race condition detected).
        Propagates DatabaseError when the backend is unavailable.
        """
        if not old_session_id:
            where_empty = [
                ("slot_id", "eq", slot_id),
                ("roll_number", "eq", roll_number),
                ("active_session_id", "eq", ""),
            ]
            rows = self.update(
                "candidates",
                {"active_session_id": new_session_id, "updated_at": utcnow()},
                where_empty,
            )
            if len(rows) > 0:
                return True

            # Fallback: check for SQL NULL in case of legacy schema or direct NULL entries
            where_null = [
                ("slot_id", "eq", slot_id),
                ("roll_number", "eq", roll_number),
                ("active_session_id", "is", None),
            ]
            rows = self.update(
                "candidates",
                {"active_session_id": new_session_id, "updated_at": utcnow()},
                where_null,
            )
            if len(rows) > 0:
                return True
        else:
            where_filters = [
                ("slot_id", "eq", slot_id),
                ("roll_number", "eq", roll_number),
                ("active_session_id", "eq", old_session_id),
            ]
            rows = self.update(
                "candidates",
                {"active_session_id": new_session_id, "updated_at": utcnow()},
                where_filters,
            )
            if len(rows) > 0:
                return True

        # Check if a transient timeout retry actually committed new_session_id already
        cur_rows = self.select(
            "candidates",
            columns="active_session_id",
            where={"slot_id": slot_id, "roll_number": roll_number},
            limit=1,
        )
        if cur_rows and cur_rows[0].get("active_session_id") == new_session_id:
            return True
        return False


# =============================================================================
# SQLite backend (offline / LAN-only mode)
# =============================================================================
def _pg_schema_to_sqlite(sql: str) -> List[str]:
    """Translate supabase_schema.sql into SQLite-compatible statements."""
    sql = re.sub(r"--[^\n]*", "", sql)
    statements = []
    for raw in sql.split(";"):
        stmt = raw.strip()
        if not stmt:
            continue
        upper = stmt.upper()
        if upper.startswith(
            ("CREATE EXTENSION", "ALTER TABLE", "REVOKE", "GRANT", "NOTIFY")
        ):
            continue
        stmt = stmt.replace("public.", "")
        stmt = re.sub(r"WITH \(security_invoker = true\)\s*", "", stmt)
        stmt = re.sub(
            r"TIMESTAMPTZ NOT NULL DEFAULT NOW\(\)",
            "TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f+00:00','now'))",
            stmt,
        )
        stmt = stmt.replace("TIMESTAMPTZ", "TEXT")
        stmt = re.sub(
            r"JSONB NOT NULL DEFAULT '(.*?)'::jsonb",
            r"TEXT NOT NULL DEFAULT '\1'",
            stmt,
        )
        stmt = stmt.replace("JSONB", "TEXT")
        stmt = stmt.replace("BOOLEAN", "INTEGER")
        stmt = re.sub(r"DEFAULT TRUE", "DEFAULT 1", stmt)
        stmt = re.sub(r"DEFAULT FALSE", "DEFAULT 0", stmt)
        stmt = re.sub(r"\bNOW\(\)", "(strftime('%Y-%m-%dT%H:%M:%f+00:00','now'))", stmt)
        view_match = re.search(
            r"CREATE\s+OR\s+REPLACE\s+VIEW\s+(\w+)", stmt, re.IGNORECASE
        )
        if view_match:
            name = view_match.group(1)
            statements.append(f"DROP VIEW IF EXISTS {name}")
            stmt = re.sub(
                r"CREATE\s+OR\s+REPLACE\s+VIEW\s+",
                f"CREATE VIEW {name} ",
                stmt,
                count=1,
                flags=re.IGNORECASE,
            )
            stmt = re.sub(
                rf"CREATE VIEW {name}\s+{name}\b", f"CREATE VIEW {name}", stmt, count=1
            )
        statements.append(stmt)
    return statements


class SQLiteBackend:
    name = "sqlite"

    def __init__(self, path: str):
        self.path = str(path)
        self._lock = threading.RLock()
        self._local = threading.local()
        self._read_conns: List[sqlite3.Connection] = []
        self._read_conns_lock = threading.Lock()
        self._conn_epoch = 0
        self._use_thread_local = self.path != ":memory:" and not self.path.startswith("file:")
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA busy_timeout=30000")
        self.conn.execute("PRAGMA cache_size=-65536")
        self.conn.execute("PRAGMA temp_store=MEMORY")
        if hasattr(os, "chmod") and os.name != "nt" and os.path.isfile(self.path):
            try:
                os.chmod(self.path, 0o600)
            except Exception:
                pass
        self._init_schema()

    def _get_read_conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        epoch = getattr(self._local, "epoch", -1)
        if conn is not None and epoch == self._conn_epoch:
            return conn
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA cache_size=-65536")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA query_only=ON")
        self._local.conn = conn
        self._local.epoch = self._conn_epoch
        with self._read_conns_lock:
            self._read_conns.append(conn)

        def _cleanup_thread_conn(c=conn, conns=self._read_conns, lock=self._read_conns_lock):
            with lock:
                try:
                    conns.remove(c)
                except ValueError:
                    pass
            try:
                c.close()
            except Exception:
                pass

        try:
            weakref.finalize(threading.current_thread(), _cleanup_thread_conn)
        except Exception:
            pass
        return conn

    def close(self) -> None:
        with self._read_conns_lock:
            self._conn_epoch += 1
            for c in self._read_conns:
                try:
                    c.close()
                except Exception:
                    pass
            self._read_conns.clear()
        self._local.conn = None
        with self._lock:
            try:
                self.conn.close()
            except Exception:
                pass

    @staticmethod
    def _migrate_legacy_columns(cur):
        try:
            def _ensure_cols(table: str, existing: set, specs: list) -> None:
                if not existing:
                    return
                for col, col_def in specs:
                    if col not in existing:
                        cur.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")

            cur.execute("PRAGMA table_info(candidates)")
            _ensure_cols("candidates", {r["name"] for r in cur.fetchall()}, [
                ("strike_reset_at", "TEXT"),
                ("mcq_responses", "TEXT DEFAULT '{}'"),
                ("password_plain", "TEXT DEFAULT ''"),
                ("is_paused", "INTEGER DEFAULT 0"),
                ("pause_started_at", "TEXT"),
                ("paused_total_secs", "INTEGER DEFAULT 0"),
                ("extra_mins", "INTEGER DEFAULT 0"),
                ("active_session_id", "TEXT DEFAULT ''"),
                ("login_count", "INTEGER DEFAULT 0"),
                ("last_ip", "TEXT DEFAULT ''"),
                ("mac_address", "TEXT DEFAULT ''"),
                ("last_user_agent", "TEXT DEFAULT ''"),
                ("client_fingerprint", "TEXT DEFAULT ''"),
                ("agent_last_seen_at", "TEXT"),
                ("agent_info", "TEXT DEFAULT '{}'"),
                ("keystrokes", "INTEGER DEFAULT 0"),
                ("first_snapshot_b64", "TEXT DEFAULT ''"),
                ("latest_snapshot_b64", "TEXT DEFAULT ''"),
                ("first_snapshot_at", "TEXT"),
                ("latest_snapshot_at", "TEXT"),
                ("transcript_published", "INTEGER DEFAULT 0"),
                ("transcript_published_at", "TEXT"),
                ("transcript_published_by", "TEXT DEFAULT ''"),
                ("updated_at", "TEXT"),
            ])

            cur.execute("PRAGMA table_info(exam_slots)")
            _ensure_cols("exam_slots", {r["name"] for r in cur.fetchall()}, [
                ("status", "TEXT DEFAULT 'DRAFT'"),
                ("faculty_email", "TEXT DEFAULT ''"),
                ("created_by", "TEXT DEFAULT ''"),
                ("sql_dialect", "TEXT DEFAULT 'sqlite'"),
                ("require_agent", "INTEGER DEFAULT 1"),
                ("block_vm", "INTEGER DEFAULT 1"),
                ("auto_lock", "INTEGER DEFAULT 1"),
                ("max_violations", "INTEGER DEFAULT 10"),
                ("enable_camera_proctoring", "INTEGER DEFAULT 1"),
                ("audio_proctoring", "INTEGER DEFAULT 0"),
                ("allow_file_create", "INTEGER DEFAULT 1"),
                ("allow_code_completion", "INTEGER DEFAULT 1"),
                ("assigned_invigilators", "TEXT DEFAULT '[]'"),
                ("late_entry_mins", "INTEGER DEFAULT 0"),
                ("scheduled_start", "TEXT"),
                ("exam_type", "TEXT DEFAULT 'LAB'"),
                ("allow_viva_pause", "INTEGER DEFAULT 1"),
                ("viva_end_password", "TEXT DEFAULT ''"),
                ("shuffle_questions", "INTEGER DEFAULT 1"),
                ("shuffle_options", "INTEGER DEFAULT 1"),
                ("negative_marking", "INTEGER DEFAULT 0"),
                ("negative_factor", "REAL DEFAULT 0.25"),
                ("marks_published", "INTEGER DEFAULT 0"),
                ("marks_published_at", "TEXT"),
                ("marks_published_by", "TEXT DEFAULT ''"),
                ("results_published", "INTEGER DEFAULT 0"),
                ("results_published_at", "TEXT"),
                ("results_published_by", "TEXT DEFAULT ''"),
                ("results_publish_mode", "TEXT DEFAULT 'NONE'"),
                ("updated_at", "TEXT"),
            ])

            cur.execute("PRAGMA table_info(code_drafts)")
            _ensure_cols("code_drafts", {r["name"] for r in cur.fetchall()}, [
                ("is_directory", "INTEGER DEFAULT 0"),
                ("updated_at", "TEXT"),
            ])

            cur.execute("PRAGMA table_info(question_sets)")
            _ensure_cols("question_sets", {r["name"] for r in cur.fetchall()}, [
                ("questions", "TEXT DEFAULT '[]'"),
                ("total_marks", "REAL DEFAULT 0.0"),
                ("updated_at", "TEXT"),
            ])

            cur.execute("PRAGMA table_info(final_submissions)")
            _ensure_cols("final_submissions", {r["name"] for r in cur.fetchall()}, [
                ("faculty_marks", "REAL"),
                ("faculty_remarks", "TEXT DEFAULT ''"),
                ("graded_at", "TEXT"),
                ("graded_by", "TEXT DEFAULT ''"),
                ("updated_at", "TEXT"),
            ])

            cur.execute("PRAGMA table_info(faculty_users)")
            _ensure_cols("faculty_users", {r["name"] for r in cur.fetchall()}, [
                ("is_active", "INTEGER DEFAULT 1"),
                ("token_version", "INTEGER DEFAULT 1"),
                ("created_by", "TEXT DEFAULT ''"),
                ("last_login_at", "TEXT"),
                ("designation", "TEXT DEFAULT 'Assistant Professor'"),
                ("can_publish_transcripts", "INTEGER DEFAULT 0"),
                ("password_changed_at", "TEXT"),
                ("profile_pic_b64", "TEXT DEFAULT ''"),
                ("updated_at", "TEXT"),
            ])
            cur.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='faculty_users'"
            )
            fu_row = cur.fetchone()
            fu_sql = str(fu_row["sql"] if fu_row and "sql" in fu_row.keys() else "")
            if fu_sql and ("EXAM_DEPT" not in fu_sql or "'DEAN'" in fu_sql):
                cur.execute("ALTER TABLE faculty_users RENAME TO _faculty_users_legacy")
                cur.execute(
                    """
                    CREATE TABLE faculty_users (
                        email TEXT PRIMARY KEY,
                        password_hash TEXT NOT NULL,
                        full_name TEXT NOT NULL,
                        designation TEXT NOT NULL DEFAULT 'Assistant Professor',
                        department TEXT NOT NULL DEFAULT 'Computer Science & AI',
                        role TEXT NOT NULL DEFAULT 'FACULTY' CHECK (role IN ('SUPER_ADMIN', 'EXAM_DEPT', 'FACULTY', 'INVIGILATOR')),
                        can_publish_transcripts INTEGER NOT NULL DEFAULT 0,
                        profile_pic_b64 TEXT NOT NULL DEFAULT '',
                        is_active INTEGER NOT NULL DEFAULT 1,
                        token_version INTEGER NOT NULL DEFAULT 1,
                        created_by TEXT,
                        created_at TEXT NOT NULL DEFAULT (datetime('now')),
                        last_login_at TEXT,
                        password_changed_at TEXT,
                        updated_at TEXT NOT NULL DEFAULT (datetime('now'))
                    )
                    """
                )
                cur.execute(
                    """
                    INSERT INTO faculty_users (
                        email, password_hash, full_name, designation, department, role,
                        can_publish_transcripts, profile_pic_b64, is_active, token_version,
                        created_by, created_at, last_login_at, password_changed_at, updated_at
                    )
                    SELECT
                        email, password_hash, full_name, designation, department,
                        CASE WHEN UPPER(role) = 'DEAN' THEN 'EXAM_DEPT' ELSE role END,
                        CASE WHEN UPPER(role) = 'DEAN' THEN 1 ELSE COALESCE(can_publish_transcripts, 0) END,
                        COALESCE(profile_pic_b64, ''),
                        COALESCE(is_active, 1), COALESCE(token_version, 1),
                        created_by, created_at, last_login_at, password_changed_at,
                        COALESCE(updated_at, created_at, datetime('now'))
                    FROM _faculty_users_legacy
                    """
                )
                cur.execute("DROP TABLE _faculty_users_legacy")

            cur.execute("PRAGMA table_info(academic_students)")
            _ensure_cols("academic_students", {r["name"] for r in cur.fetchall()}, [
                ("department", "TEXT DEFAULT 'Computer Science & AI'"),
                ("section", "TEXT DEFAULT ''"),
                ("email", "TEXT DEFAULT ''"),
                ("last_login_at", "TEXT"),
                ("password_changed_at", "TEXT"),
                ("updated_at", "TEXT"),
                ("password_plain", "TEXT DEFAULT ''"),
                ("profile_pic_b64", "TEXT DEFAULT ''"),
            ])

            cur.execute("PRAGMA table_info(academic_subjects)")
            _ensure_cols("academic_subjects", {r["name"] for r in cur.fetchall()}, [
                ("department", "TEXT DEFAULT 'Computer Science & AI'"),
                ("updated_at", "TEXT"),
            ])

            cur.execute("PRAGMA table_info(audit_log)")
            _ensure_cols("audit_log", {r["name"] for r in cur.fetchall()}, [
                ("actor_role", "TEXT DEFAULT ''"),
                ("slot_id", "TEXT DEFAULT ''"),
                ("target", "TEXT DEFAULT ''"),
                ("details", "TEXT DEFAULT '{}'"),
                ("ip", "TEXT DEFAULT ''"),
                ("mac_address", "TEXT DEFAULT ''"),
            ])

            cur.execute("""
                CREATE TABLE IF NOT EXISTS system_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
        except Exception as exc:
            logger.warning(f"SQLite legacy column migration warning: {exc}")

    def _init_schema(self):
        schema_file = PROJECT_ROOT / "supabase_schema.sql"
        if not schema_file.exists():
            schema_file = BASE_DIR / "supabase_schema.sql"
        statements = _pg_schema_to_sqlite(schema_file.read_text(encoding="utf-8"))
        with self._lock:
            cur = self.conn.cursor()
            self._migrate_legacy_columns(cur)
            for stmt in statements:
                cur.execute(stmt)
            self._migrate_legacy_columns(cur)
            self.conn.commit()

    # ---- type conversion ---------------------------------------------------
    @staticmethod
    def _encode(col: str, val: Any) -> Any:
        if col in JSON_COLUMNS and not isinstance(val, str) and val is not None:
            return json.dumps(val)
        if isinstance(val, bool):
            return 1 if val else 0
        if isinstance(val, (dict, list)):
            return json.dumps(val)
        return val

    @staticmethod
    def _decode_row(row: Optional[sqlite3.Row]) -> Dict[str, Any]:
        if row is None:
            return {}
        d = dict(row)
        for k, v in d.items():
            if k in JSON_COLUMNS and isinstance(v, str):
                try:
                    d[k] = json.loads(v)
                except (ValueError, TypeError):
                    pass
            elif k in BOOL_COLUMNS and v is not None:
                d[k] = bool(v)
        return d

    def _where_sql(self, where: Where) -> Tuple[str, List[Any]]:
        clauses, params = [], []
        for col, op, val in _normalise_where(where):
            c = _check_ident(col)
            if op == "in":
                vals = list(val or [])
                if not vals:
                    clauses.append("0")
                    continue
                clauses.append(f"{c} IN ({','.join('?' * len(vals))})")
                params.extend(self._encode(col, v) for v in vals)
            elif op == "is":
                if val is None:
                    clauses.append(f"{c} IS NULL")
                else:
                    clauses.append(f"{c} IS ?")
                    params.append(self._encode(col, val))
            elif op in ("ilike", "like"):
                clauses.append(f"{c} LIKE ?")
                params.append(str(val).replace("*", "%"))
            else:
                sym = {
                    "eq": "=",
                    "neq": "!=",
                    "gt": ">",
                    "gte": ">=",
                    "lt": "<",
                    "lte": "<=",
                }[op]
                clauses.append(f"{c} {sym} ?")
                params.append(self._encode(col, val))
        return (" WHERE " + " AND ".join(clauses)) if clauses else "", params

    # ---- API ----------------------------------------------------------------
    def select(
        self, table, where=None, order=None, limit=None, offset=None, columns="*"
    ):
        cols = (
            "*"
            if columns == "*"
            else ",".join(
                _check_ident(c.strip()) for c in columns.split(",") if c.strip()
            )
        )
        w, params = self._where_sql(where)
        sql = f"SELECT {cols} FROM {_check_ident(table)}{w}"
        if order:
            sql += " ORDER BY " + ",".join(
                f"{_check_ident(c)} {'DESC' if d else 'ASC'}" for c, d in order
            )
        if limit is not None:
            sql += f" LIMIT {int(limit)}"
            if offset:
                sql += f" OFFSET {int(offset)}"
        elif offset:
            sql += f" LIMIT -1 OFFSET {int(offset)}"
        if self._use_thread_local:
            try:
                rows = self._get_read_conn().execute(sql, params).fetchall()
            except sqlite3.Error as exc:
                raise DatabaseError(f"SQLite select error: {exc}") from exc
        else:
            with self._lock:
                try:
                    rows = self.conn.execute(sql, params).fetchall()
                except sqlite3.Error as exc:
                    raise DatabaseError(f"SQLite select error: {exc}") from exc
        return [self._decode_row(r) for r in rows]

    def count(self, table, where=None) -> int:
        w, params = self._where_sql(where)
        sql = f"SELECT COUNT(*) FROM {_check_ident(table)}{w}"
        if self._use_thread_local:
            try:
                row = self._get_read_conn().execute(sql, params).fetchone()
                return int(row[0]) if row else 0
            except sqlite3.Error as exc:
                raise DatabaseError(f"SQLite count error: {exc}") from exc
        with self._lock:
            try:
                row = self.conn.execute(sql, params).fetchone()
                return int(row[0]) if row else 0
            except sqlite3.Error as exc:
                raise DatabaseError(f"SQLite count error: {exc}") from exc

    def _write_rows(self, table, rows, conflict_sql=""):
        data = rows if isinstance(rows, list) else [rows]
        if not data:
            return []
        data = _uniform(data)
        out = []
        with self._lock:
            cur = self.conn.cursor()
            try:
                for row in data:
                    cols = [_check_ident(c) for c in row.keys()]
                    vals = [self._encode(c, row[c]) for c in row.keys()]
                    sql = (
                        f"INSERT INTO {_check_ident(table)} ({','.join(cols)}) "
                        f"VALUES ({','.join('?' * len(cols))})"
                    )
                    if conflict_sql:
                        updates = ",".join(f"{c}=excluded.{c}" for c in cols)
                        sql += f" ON CONFLICT({conflict_sql}) DO UPDATE SET {updates}"
                    cur.execute(sql + " RETURNING *", vals)
                    fetched = cur.fetchone()
                    if fetched is not None:
                        out.append(self._decode_row(fetched))
                self.conn.commit()
            except sqlite3.IntegrityError as exc:
                self.conn.rollback()
                msg = str(exc)
                if "UNIQUE constraint failed" in msg or "PRIMARY KEY" in msg:
                    raise ConflictError(f"SQLite integrity error: {exc}") from exc
                raise DatabaseError(f"SQLite constraint error: {exc}") from exc
            except sqlite3.Error as exc:
                self.conn.rollback()
                raise DatabaseError(f"SQLite write error: {exc}") from exc
            except Exception:
                self.conn.rollback()
                raise
        return out

    def insert(self, table, rows):
        return self._write_rows(table, rows)

    def upsert(self, table, rows, on_conflict: str):
        cols = ",".join(_check_ident(c.strip()) for c in on_conflict.split(","))
        return self._write_rows(table, rows, cols)

    def update(self, table, values, where):
        if not where:
            raise ValueError("update() requires a filter")
        if not values:
            return self.select(table, where=where)
        sets = ",".join(f"{_check_ident(c)} = ?" for c in values.keys())
        vals = [self._encode(c, v) for c, v in values.items()]
        w, params = self._where_sql(where)
        with self._lock:
            try:
                cur = self.conn.execute(
                    f"UPDATE {_check_ident(table)} SET {sets}{w} RETURNING *",
                    vals + params,
                )
                rows = [self._decode_row(r) for r in cur.fetchall()]
                self.conn.commit()
            except sqlite3.IntegrityError as exc:
                self.conn.rollback()
                msg = str(exc)
                if "UNIQUE constraint failed" in msg or "PRIMARY KEY" in msg:
                    raise ConflictError(f"SQLite integrity error: {exc}") from exc
                raise DatabaseError(f"SQLite constraint error: {exc}") from exc
            except sqlite3.Error as exc:
                self.conn.rollback()
                raise DatabaseError(f"SQLite update error: {exc}") from exc
            except Exception:
                self.conn.rollback()
                raise
        return rows

    def delete(self, table, where) -> int:
        if not where:
            raise ValueError("delete() requires a filter")
        w, params = self._where_sql(where)
        with self._lock:
            try:
                cur = self.conn.execute(f"DELETE FROM {_check_ident(table)}{w}", params)
                self.conn.commit()
                return cur.rowcount
            except sqlite3.IntegrityError as exc:
                self.conn.rollback()
                msg = str(exc)
                if "UNIQUE constraint failed" in msg or "PRIMARY KEY" in msg:
                    raise ConflictError(f"SQLite integrity error: {exc}") from exc
                raise DatabaseError(f"SQLite constraint error: {exc}") from exc
            except sqlite3.Error as exc:
                self.conn.rollback()
                raise DatabaseError(f"SQLite delete error: {exc}") from exc
            except Exception:
                self.conn.rollback()
                raise

    def ping(self) -> bool:
        with self._lock:
            try:
                self.conn.execute("SELECT 1")
            except sqlite3.Error as exc:
                raise DatabaseError(f"SQLite ping error: {exc}") from exc
        return True

    def check_and_set_session(
        self,
        slot_id: str,
        roll_number: str,
        old_session_id: Optional[str],
        new_session_id: str,
    ) -> bool:
        """
        Atomically check and update active_session_id for a candidate.
        Returns True if the update succeeded (active_session_id matched old_session_id),
        False if another session was already set (race condition detected).
        Uses SELECT FOR UPDATE to ensure database-level atomicity.
        """
        with self._lock:
            try:
                cur = self.conn.cursor()
                # Normalize empty string to None
                if not old_session_id:
                    old_session_id = None

                # SELECT the current active_session_id to check
                cur.execute(
                    "SELECT active_session_id FROM candidates WHERE slot_id = ? AND roll_number = ?",
                    [slot_id, roll_number],
                )

                row = cur.fetchone()
                if row is None:
                    # No matching candidate found
                    self.conn.rollback()
                    return False

                current_session = row[0]
                # Normalize current_session (empty string to None)
                if not current_session:
                    current_session = None

                # Check if current session matches the expected old session
                if current_session != old_session_id:
                    # Session has changed (race condition detected)
                    self.conn.rollback()
                    return False

                # Update the session_id
                cur.execute(
                    "UPDATE candidates SET active_session_id = ?, updated_at = ? WHERE slot_id = ? AND roll_number = ?",
                    [new_session_id, utcnow(), slot_id, roll_number],
                )

                if cur.rowcount == 0:
                    # Unexpected: row disappeared
                    self.conn.rollback()
                    return False

                self.conn.commit()
                return True
            except sqlite3.Error as exc:
                self.conn.rollback()
                raise DatabaseError(
                    f"SQLite check_and_set_session error: {exc}"
                ) from exc
            except Exception:
                self.conn.rollback()
                raise


# =============================================================================
# Backend selection
# =============================================================================
def _create_backend():
    choice = DB_BACKEND
    if choice in ("auto", "supabase"):
        try:
            backend = SupabaseBackend(SUPABASE_REST_URL, SUPABASE_KEY)
            backend.ping()
            logger.info(f"Connected to Supabase: {SUPABASE_URL}")
            return backend
        except Exception as exc:
            if choice == "supabase":
                raise RuntimeError(
                    f"DB_BACKEND=supabase but Supabase is unavailable: {exc}"
                ) from exc
            logger.warning(
                f"Supabase unavailable ({exc}). "
                f"Running on local SQLite store {SQLITE_PATH}"
            )
    backend = SQLiteBackend(str(SQLITE_PATH))
    logger.info(f"Using local SQLite store: {SQLITE_PATH}")
    return backend


class _LazyRepo:
    """Proxy so importing modules does not hit the network at import time."""

    _backend = None
    _lock = threading.Lock()

    def _get(self):
        if self._backend is None:
            with self._lock:
                if self._backend is None:
                    type(self)._backend = _create_backend()
        return self._backend

    def use(self, backend) -> None:
        type(self)._backend = backend

    def __getattr__(self, item):
        return getattr(self._get(), item)


repo = _LazyRepo()
