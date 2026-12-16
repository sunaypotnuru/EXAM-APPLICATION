"""
===============================================================================
EXAMPROCTOR — SQL LABORATORY ENGINES
===============================================================================
Every candidate gets a PRIVATE database + user on the lab SQL servers that run
next to the exam server in docker-compose:

  * MySQL-compatible server (MariaDB 11 LTS image `exam-mysql`)
  * PostgreSQL 16 (`exam-postgres`)
  * SQLite (file inside the candidate workspace, no server needed)

Users can only touch their own database (no access to other students' data),
have connection and statement-time limits, and the faculty export ZIP contains
a dump of every candidate database as evidence.
===============================================================================
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import zlib
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from config import (
    MYSQL_HOST,
    MYSQL_PORT,
    MYSQL_ROOT_PASSWORD,
    MYSQL_ROOT_USER,
    POSTGRES_DB,
    POSTGRES_HOST,
    POSTGRES_PASSWORD,
    POSTGRES_PORT,
    POSTGRES_USER,
)
from security import derive_secret

logger = logging.getLogger(__name__)

MYSQL_CLI = shutil.which("mariadb") or shutil.which("mysql")
MYSQL_DUMP = shutil.which("mariadb-dump") or shutil.which("mysqldump")
PSQL_CLI = shutil.which("psql")
PG_DUMP = shutil.which("pg_dump")
SQLITE_CLI = shutil.which("sqlite3")

DIALECT_LABELS = {
    "mysql": "MySQL (MariaDB 11 LTS server)",
    "postgresql": "PostgreSQL 16",
    "sqlite": "SQLite 3",
}

_SQLITE_FALLBACK_RUNNER = r"""
import sqlite3, sys

def split_sql(script):
    statements = []
    buf = []
    in_single = False
    in_double = False
    in_backtick = False
    in_bracket = False
    in_line_comment = False
    in_block_comment = False
    begin_depth = 0
    case_depth = 0
    i = 0
    n = len(script)
    while i < n:
        c = script[i]
        nxt = script[i+1] if i + 1 < n else ''
        if in_line_comment:
            buf.append(c)
            if c == '\n':
                in_line_comment = False
            i += 1
            continue
        if in_block_comment:
            buf.append(c)
            if c == '*' and nxt == '/':
                buf.append('/')
                i += 2
                in_block_comment = False
                continue
            i += 1
            continue
        if in_single:
            buf.append(c)
            if c == "'":
                if nxt == "'":
                    buf.append(nxt)
                    i += 2
                    continue
                in_single = False
            i += 1
            continue
        if in_double:
            buf.append(c)
            if c == '"':
                if nxt == '"':
                    buf.append(nxt)
                    i += 2
                    continue
                in_double = False
            i += 1
            continue
        if in_backtick:
            buf.append(c)
            if c == '`':
                if nxt == '`':
                    buf.append(nxt)
                    i += 2
                    continue
                in_backtick = False
            i += 1
            continue
        if in_bracket:
            buf.append(c)
            if c == ']':
                in_bracket = False
            i += 1
            continue
        if c == '-' and nxt == '-':
            in_line_comment = True
            buf.append(c)
            buf.append(nxt)
            i += 2
            continue
        if c == '/' and nxt == '*':
            in_block_comment = True
            buf.append(c)
            buf.append(nxt)
            i += 2
            continue
        if c == "'":
            in_single = True
            buf.append(c)
            i += 1
            continue
        if c == '"':
            in_double = True
            buf.append(c)
            i += 1
            continue
        if c == '`':
            in_backtick = True
            buf.append(c)
            i += 1
            continue
        if c == '[':
            in_bracket = True
            buf.append(c)
            i += 1
            continue
        if (c.isalpha() or c == '_') and (i == 0 or not (script[i-1].isalnum() or script[i-1] == '_')):
            j = i
            while j < n and (script[j].isalnum() or script[j] == '_'):
                j += 1
            word = script[i:j].upper()
            if word == 'CASE':
                if begin_depth > 0:
                    case_depth += 1
            elif word == 'BEGIN':
                # Distinguish compound block BEGIN ... END (triggers) from transaction BEGIN [DEFERRED|IMMEDIATE|EXCLUSIVE|TRANSACTION];
                k = j
                while k < n and script[k] in ' \t\r\n':
                    k += 1
                next_ch = script[k:k+1]
                k2 = k
                while k2 < n and (script[k2].isalnum() or script[k2] == '_'):
                    k2 += 1
                next_word = script[k:k2].upper()
                is_tx = next_ch == ';' or next_word in ('TRANSACTION', 'DEFERRED', 'IMMEDIATE', 'EXCLUSIVE')
                if not is_tx:
                    begin_depth += 1
            elif word == 'END':
                if case_depth > 0:
                    case_depth -= 1
                elif begin_depth > 0:
                    begin_depth -= 1
            buf.append(script[i:j])
            i = j
            continue
        if c == ';' and begin_depth == 0:
            buf.append(c)
            stmt = ''.join(buf).strip()
            if stmt and stmt != ';':
                statements.append(stmt)
            buf = []
            i += 1
            continue
        buf.append(c)
        i += 1
    rem = ''.join(buf).strip()
    if rem and rem != ';':
        statements.append(rem)
    return statements

db = sqlite3.connect('lab_workspace.sqlite')
cur = db.cursor()
script = sys.stdin.read()
had_error = False

def run_stmt(stmt):
    global had_error
    print(stmt)
    try:
        cur.execute(stmt)
        if cur.description:
            cols = [d[0] for d in cur.description]
            rows = cur.fetchall()
            w = [max(len(str(c)), *(len(str(r[i])) for r in rows)) if rows else len(str(c)) for i, c in enumerate(cols)]
            sep = '+' + '+'.join('-' * (x + 2) for x in w) + '+'
            print(sep); print('| ' + ' | '.join(str(c).ljust(w[i]) for i, c in enumerate(cols)) + ' |'); print(sep)
            for r in rows:
                print('| ' + ' | '.join(str(v).ljust(w[i]) for i, v in enumerate(r)) + ' |')
            print(sep); print(f'{len(rows)} row(s)')
            if db.in_transaction:
                db.commit()
        else:
            db.commit()
            print(f'OK ({cur.rowcount if cur.rowcount >= 0 else 0} row(s) affected)')
    except Exception as e:
        had_error = True
        print(f'Error: {e}', file=sys.stderr)
    print()

for stmt in split_sql(script):
    run_stmt(stmt)

db.commit()
db.close()
if had_error:
    sys.exit(1)
"""


_ip_cache: Dict[str, Tuple[float, str]] = {}


def _ip(host: str) -> str:
    """Resolve with short TTL so sandboxed CLIs connect by IP without stale container IPs."""
    now = time.monotonic()
    cached = _ip_cache.get(host)
    if cached and (now - cached[0]) < 45.0:
        return cached[1]
    try:
        import socket

        ip = socket.gethostbyname(host)
        _ip_cache[host] = (now, ip)
        return ip
    except OSError:
        return host


def _tool_env(extra: Dict[str, str]) -> Dict[str, str]:
    """Minimal environment for dump tools: real PATH (and Windows system vars), no server secrets."""
    env = {
        k: os.environ[k]
        for k in ("PATH", "SYSTEMROOT", "SystemRoot", "WINDIR", "TEMP", "TMP")
        if k in os.environ
    }
    env.setdefault("PATH", os.defpath)
    env.update(extra)
    return env


def _validate_identifier(value: str, max_length: int = 64) -> bool:
    """
    Validate SQL identifier safety (CRITICAL-001 fix).

    SQL identifiers (database names, usernames) must only contain:
    - Alphanumeric characters (a-z, A-Z, 0-9)
    - Underscores (_)

    This prevents SQL injection through identifier manipulation.
    """
    if not value or len(value) > max_length:
        return False
    # Strict alphanumeric + underscore only, must start with letter or underscore
    return bool(re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", value))


def _names(slot_id: str, roll: str) -> Tuple[str, str, str]:
    """
    Generate database name, username, and password for a candidate.

    CRITICAL-001 FIX: Uses strict validation to prevent SQL injection.
    All identifiers are guaranteed to be SQL-safe before use.
    """
    digest = hashlib.sha1(
        f"{slot_id}|{roll.upper()}".encode(), usedforsecurity=False
    ).hexdigest()
    roll_part = re.sub(r"[^a-z0-9]", "", roll.lower())[:24]
    db_name = f"lab_{roll_part}_{digest[:10]}"
    user = f"u_{digest[:14]}"
    password = derive_secret("sql", slot_id, roll.upper(), length=20)

    # Validate identifiers before returning (defense in depth)
    if not _validate_identifier(db_name) or not _validate_identifier(user):
        raise ValueError(
            f"Generated SQL identifiers failed validation (slot={slot_id}, roll={roll})"
        )

    return db_name, user, password


class SqlEngines:
    def __init__(self):
        self._provisioned: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
        self._status_cache: Dict[str, Tuple[float, bool, str]] = {}
        self._lock = threading.Lock()
        self._pg_harden_lock = threading.Lock()
        self._key_locks = [threading.RLock() for _ in range(4096)]
        self._pg_hardened = False

    def _lock_for(self, key: Tuple[str, str, str]) -> threading.RLock:
        raw = f"{key[0]}|{key[1]}|{key[2]}".encode("utf-8", errors="replace")
        return self._key_locks[zlib.crc32(raw) % 4096]

    # ------------------------------------------------------------------ status
    def status(self, dialect: str, force: bool = False) -> Tuple[bool, str]:
        now = time.time()
        with self._lock:
            cached = self._status_cache.get(dialect)
        if cached and not force and now - cached[0] < 20:
            return cached[1], cached[2]
        ok, msg = False, ""
        try:
            if dialect == "sqlite":
                ok, msg = True, "SQLite " + ("CLI" if SQLITE_CLI else "embedded runner")
            elif dialect == "mysql":
                if not MYSQL_CLI:
                    raise RuntimeError("mysql/mariadb client not installed")
                conn = self._mysql_admin()
                try:
                    with conn.cursor() as cur:
                        cur.execute("SELECT VERSION()")
                        msg = str(cur.fetchone()[0])
                finally:
                    conn.close()
                ok = True
            elif dialect == "postgresql":
                if not PSQL_CLI:
                    raise RuntimeError("psql client not installed")
                conn = self._pg_admin()
                try:
                    cur = conn.cursor()
                    cur.execute("SHOW server_version")
                    msg = "PostgreSQL " + str(cur.fetchone()[0])
                finally:
                    conn.close()
                ok = True
        except Exception as exc:
            ok, msg = False, str(exc)[:200]
        with self._lock:
            self._status_cache[dialect] = (now, ok, msg)
        return ok, msg

    # ------------------------------------------------------------------ admin connections
    @staticmethod
    def _mysql_admin():
        import pymysql

        return pymysql.connect(
            host=MYSQL_HOST,
            port=MYSQL_PORT,
            user=MYSQL_ROOT_USER,
            password=MYSQL_ROOT_PASSWORD,
            connect_timeout=5,
            read_timeout=30,
            write_timeout=30,
            autocommit=True,
            charset="utf8mb4",
        )

    @staticmethod
    def _pg_admin(dbname: Optional[str] = None):
        import psycopg2

        target_db = dbname or POSTGRES_DB or "postgres"
        try:
            conn = psycopg2.connect(
                host=POSTGRES_HOST,
                port=POSTGRES_PORT,
                user=POSTGRES_USER,
                password=POSTGRES_PASSWORD,
                dbname=target_db,
                connect_timeout=5,
            )
        except Exception as exc:
            if not dbname and target_db != "postgres" and "does not exist" in str(exc).lower():
                conn = psycopg2.connect(
                    host=POSTGRES_HOST,
                    port=POSTGRES_PORT,
                    user=POSTGRES_USER,
                    password=POSTGRES_PASSWORD,
                    dbname="postgres",
                    connect_timeout=5,
                )
            else:
                raise
        conn.autocommit = True
        return conn

    # ------------------------------------------------------------------ provisioning
    def provision(self, dialect: str, slot_id: str, roll: str) -> Dict[str, Any]:
        key = (dialect, slot_id, roll.upper())
        with self._lock:
            cached_prov = self._provisioned.get(key)
        if cached_prov is not None:
            return cached_prov
        with self._lock_for(key):
            with self._lock:
                if key in self._provisioned:
                    return self._provisioned[key]
            db_name, user, password = _names(slot_id, roll)

            # CRITICAL-001 FIX: Validate identifiers before use
            if not _validate_identifier(db_name) or not _validate_identifier(user):
                raise RuntimeError(
                    f"SQL identifier validation failed for slot={slot_id}, roll={roll}"
                )

            if dialect == "mysql":
                conn = self._mysql_admin()
                try:
                    with conn.cursor() as cur:
                        # CRITICAL-001 FIX: Use backtick-quoted identifiers (validated above)
                        # Database names cannot be parameterized in MySQL, but we've validated they're safe
                        cur.execute(
                            f"CREATE DATABASE IF NOT EXISTS `{db_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci"
                        )
                        cur.execute(
                            "CREATE USER IF NOT EXISTS %s@'%%' IDENTIFIED BY %s",
                            (user, password),
                        )
                        cur.execute(
                            "ALTER USER %s@'%%' IDENTIFIED BY %s", (user, password)
                        )
                        try:
                            cur.execute(
                                "ALTER USER %s@'%%' WITH MAX_USER_CONNECTIONS 2",
                                (user,),
                            )
                        except Exception:
                            pass
                        # Database name in GRANT must be backtick-quoted with '_' escaped against LIKE wildcards; omit EVENT
                        db_grant = db_name.replace("_", "\\_")
                        cur.execute(
                            f"GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX, "
                            f"REFERENCES, CREATE VIEW, SHOW VIEW, CREATE ROUTINE, ALTER ROUTINE, "
                            f"EXECUTE, TRIGGER ON `{db_grant}`.* TO %s@'%%'",
                            (user,),
                        )
                finally:
                    conn.close()
                creds = {
                    "host": MYSQL_HOST,
                    "port": MYSQL_PORT,
                    "user": user,
                    "password": password,
                    "database": db_name,
                }
            elif dialect == "postgresql":
                conn = self._pg_admin()
                try:
                    cur = conn.cursor()
                    if not self._pg_hardened:
                        with self._pg_harden_lock:
                            if not self._pg_hardened:
                                rev_ok = True
                                for maint in (POSTGRES_DB, "postgres", "template1"):
                                    try:
                                        if _validate_identifier(maint):
                                            cur.execute(
                                                f'REVOKE CONNECT ON DATABASE "{maint}" FROM PUBLIC'
                                            )
                                    except Exception:
                                        rev_ok = False
                                if rev_ok:
                                    self._pg_hardened = True
                    cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (user,))
                    if cur.fetchone():
                        # CRITICAL-001 FIX: Use psycopg2's sql.Identifier for role names
                        # For ALTER ROLE, we use double-quoted identifier (validated above)
                        from psycopg2 import sql

                        cur.execute(
                            sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD %s CONNECTION LIMIT 2").format(
                                sql.Identifier(user)
                            ),
                            (password,),
                        )
                    else:
                        from psycopg2 import sql

                        cur.execute(
                            sql.SQL(
                                "CREATE ROLE {} WITH LOGIN PASSWORD %s NOSUPERUSER NOCREATEDB NOCREATEROLE CONNECTION LIMIT 2"
                            ).format(sql.Identifier(user)),
                            (password,),
                        )
                    cur.execute(
                        sql.SQL("ALTER ROLE {} SET statement_timeout = '15s'").format(
                            sql.Identifier(user)
                        )
                    )
                    cur.execute(
                        "SELECT 1 FROM pg_database WHERE datname = %s", (db_name,)
                    )
                    if not cur.fetchone():
                        cur.execute(
                            sql.SQL("CREATE DATABASE {} OWNER {}").format(
                                sql.Identifier(db_name), sql.Identifier(user)
                            )
                        )
                    cur.execute(
                        sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(
                            sql.Identifier(db_name)
                        )
                    )
                    cur.execute(
                        sql.SQL("GRANT ALL ON DATABASE {} TO {}").format(
                            sql.Identifier(db_name), sql.Identifier(user)
                        )
                    )
                finally:
                    conn.close()
                creds = {
                    "host": POSTGRES_HOST,
                    "port": POSTGRES_PORT,
                    "user": user,
                    "password": password,
                    "database": db_name,
                }
            else:
                creds = {
                    "host": "",
                    "port": 0,
                    "user": "",
                    "password": "",
                    "database": "lab_workspace.sqlite",
                }
            with self._lock:
                if len(self._provisioned) >= 4096:
                    for old_k in list(self._provisioned.keys())[:1024]:
                        self._provisioned.pop(old_k, None)
                self._provisioned[key] = creds
            return creds

    def reset(
        self, dialect: str, slot_id: str, roll: str, wdir: Optional[Path] = None
    ) -> None:
        db_name, user, _ = _names(slot_id, roll)

        # CRITICAL-001 FIX: Validate identifiers
        if not _validate_identifier(db_name) or not _validate_identifier(user):
            raise RuntimeError(
                f"SQL identifier validation failed for slot={slot_id}, roll={roll}"
            )

        with self._lock_for((dialect, slot_id, roll.upper())):
            if dialect == "mysql":
                conn = self._mysql_admin()
                try:
                    with conn.cursor() as cur:
                        # CRITICAL-001 FIX: Validated identifier, backtick-quoted
                        cur.execute(f"DROP DATABASE IF EXISTS `{db_name}`")
                finally:
                    conn.close()
            elif dialect == "postgresql":
                conn = self._pg_admin()
                try:
                    from psycopg2 import sql

                    cur = conn.cursor()
                    try:
                        # PostgreSQL 13+ atomic DROP DATABASE ... WITH (FORCE)
                        cur.execute(
                            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                                sql.Identifier(db_name)
                            )
                        )
                    except Exception:
                        cur.execute(
                            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s",
                            (db_name,),
                        )
                        cur.execute(
                            sql.SQL("DROP DATABASE IF EXISTS {}").format(
                                sql.Identifier(db_name)
                            )
                        )
                finally:
                    conn.close()
            elif wdir is not None:
                for ext in ("", "-wal", "-shm"):
                    (wdir / f"lab_workspace.sqlite{ext}").unlink(missing_ok=True)
            self._provisioned.pop((dialect, slot_id, roll.upper()), None)

    def _drop_single_candidate(self, slot_id: str, roll: str) -> None:
        db_name, user, _ = _names(slot_id, roll)

        # CRITICAL-001 FIX: Validate identifiers
        if not _validate_identifier(db_name) or not _validate_identifier(user):
            logger.warning(f"Invalid identifiers for {roll}, skipping cleanup")
            return

        for dialect in ("mysql", "postgresql"):
            try:
                if not self.status(dialect)[0]:
                    continue
                self.reset(dialect, slot_id, roll)
                if dialect == "mysql":
                    conn = self._mysql_admin()
                    try:
                        with conn.cursor() as cur:
                            # CRITICAL-001 FIX: Use parameterized query for DROP USER
                            cur.execute("DROP USER IF EXISTS %s@'%%'", (user,))
                    finally:
                        conn.close()
                else:
                    conn = self._pg_admin()
                    try:
                        from psycopg2 import sql

                        # CRITICAL-001 FIX: Use psycopg2's sql.Identifier
                        conn.cursor().execute(
                            sql.SQL("DROP ROLE IF EXISTS {}").format(
                                sql.Identifier(user)
                            )
                        )
                    finally:
                        conn.close()
            except Exception as exc:
                logger.warning(f"Cleanup warning for {roll}: {exc}")

    def drop_candidate_everywhere(self, slot_id: str, roll: str) -> None:
        self._drop_single_candidate(slot_id, roll)
        upper_roll = str(roll or "").upper()
        if upper_roll and not upper_roll.startswith(("EVAL_", "TEST_", "FACULTY_")):
            for prefix in ("EVAL_", "TEST_", "FACULTY_"):
                self._drop_single_candidate(slot_id, f"{prefix}{roll}")

    # ------------------------------------------------------------------ execution context
    def context(
        self, dialect: str, slot_id: str, roll: str, wdir: Path
    ) -> Dict[str, Any]:
        banner = f"[SQL LAB] Engine: {DIALECT_LABELS.get(dialect, dialect)}"
        if dialect == "mysql":
            ok, msg = self.status("mysql")
            if not ok:
                raise RuntimeError(
                    f"MySQL lab server is not reachable ({msg}). Inform the invigilator."
                )
            c = self.provision("mysql", slot_id, roll)
            cmd = [
                MYSQL_CLI,
                f"--host={_ip(c['host'])}",
                f"--port={c['port']}",
                f"--user={c['user']}",
                f"--database={c['database']}",
                "--table",
                "-vvv",
                "--force",
                "--show-warnings",
                "--default-character-set=utf8mb4",
                "--connect-timeout=5",
                "--local-infile=0",
                "--skip-ssl",
            ]
            if "mariadb" not in (MYSQL_CLI or "").lower():
                cmd.remove("--skip-ssl")
                cmd.append("--ssl-mode=DISABLED")
            return {
                "cmd": cmd,
                "env": {"MYSQL_PWD": c["password"]},
                "banner": f"{banner} | Database: {c['database']}",
            }
        if dialect == "postgresql":
            ok, msg = self.status("postgresql")
            if not ok:
                raise RuntimeError(
                    f"PostgreSQL lab server is not reachable ({msg}). Inform the invigilator."
                )
            c = self.provision("postgresql", slot_id, roll)
            cmd = [
                PSQL_CLI,
                "-h",
                _ip(c["host"]),
                "-p",
                str(c["port"]),
                "-U",
                c["user"],
                "-d",
                c["database"],
                "-X",
                "-e",
                "-v",
                "ON_ERROR_STOP=1",
                "-P",
                "pager=off",
                "-f",
                "-",
            ]
            return {
                "cmd": cmd,
                "env": {"PGPASSWORD": c["password"], "PGCONNECT_TIMEOUT": "5"},
                "banner": f"{banner} | Database: {c['database']}",
            }
        # sqlite
        if SQLITE_CLI:
            cmd = [
                SQLITE_CLI,
                "-cmd",
                ".headers on",
                "-cmd",
                ".mode table",
                "-echo",
                str(wdir / "lab_workspace.sqlite"),
            ]
        else:
            from polyglot_sandbox import PYTHON_BIN

            cmd = [PYTHON_BIN, "-c", _SQLITE_FALLBACK_RUNNER]
        return {
            "cmd": cmd,
            "env": {},
            "banner": f"{banner} | Database file: lab_workspace.sqlite",
        }

    def program_env(self, dialect: str, slot_id: str, roll: str) -> Dict[str, str]:
        """Connection details exposed to student programs (e.g. Python + MySQL labs)."""
        try:
            if dialect in ("mysql", "postgresql") and self.status(dialect)[0]:
                c = self.provision(dialect, slot_id, roll)
                return {
                    "EXAM_DB_ENGINE": dialect,
                    "EXAM_DB_HOST": _ip(str(c["host"])),
                    "EXAM_DB_PORT": str(c["port"]),
                    "EXAM_DB_USER": c["user"],
                    "EXAM_DB_PASSWORD": c["password"],
                    "EXAM_DB_NAME": c["database"],
                }
        except Exception:
            pass
        return {"EXAM_DB_ENGINE": "sqlite", "EXAM_DB_NAME": "lab_workspace.sqlite"}

    def credentials_for_display(
        self, dialect: str, slot_id: str, roll: str
    ) -> Dict[str, Any]:
        if dialect == "sqlite":
            return {
                "engine": dialect,
                "label": DIALECT_LABELS[dialect],
                "database": "lab_workspace.sqlite",
            }
        ok, msg = self.status(dialect)
        if not ok:
            return {
                "engine": dialect,
                "label": DIALECT_LABELS.get(dialect, dialect),
                "available": False,
                "error": msg,
            }
        c = self.provision(dialect, slot_id, roll)
        return {
            "engine": dialect,
            "label": DIALECT_LABELS[dialect],
            "available": True,
            "host": c["host"],
            "port": c["port"],
            "user": c["user"],
            "password": c["password"],
            "database": c["database"],
        }

    # ------------------------------------------------------------------ evidence
    def dump(
        self, dialect: str, slot_id: str, roll: str, wdir: Optional[Path] = None
    ) -> Optional[bytes]:
        db_name, user, password = _names(slot_id, roll)
        try:
            if dialect == "mysql" and MYSQL_DUMP and self.status("mysql")[0]:
                res = subprocess.run(
                    [
                        MYSQL_DUMP,
                        f"--host={MYSQL_HOST}",
                        f"--port={MYSQL_PORT}",
                        f"--user={MYSQL_ROOT_USER}",
                        "--routines",
                        "--triggers",
                        "--events",
                        "--skip-comments",
                        "--databases",
                        db_name,
                    ],
                    env=_tool_env({"MYSQL_PWD": MYSQL_ROOT_PASSWORD}),
                    capture_output=True,
                    timeout=60,
                )
                return res.stdout if res.returncode == 0 and res.stdout else None
            if dialect == "postgresql" and PG_DUMP and self.status("postgresql")[0]:
                res = subprocess.run(
                    [
                        PG_DUMP,
                        "-h",
                        POSTGRES_HOST,
                        "-p",
                        str(POSTGRES_PORT),
                        "-U",
                        POSTGRES_USER,
                        "--no-owner",
                        db_name,
                    ],
                    env=_tool_env({"PGPASSWORD": POSTGRES_PASSWORD}),
                    capture_output=True,
                    timeout=60,
                )
                return res.stdout if res.returncode == 0 and res.stdout else None
            if dialect == "sqlite" and wdir is not None:
                if wdir.is_symlink():
                    return None
                f = wdir / "lab_workspace.sqlite"
                if f.is_file() and not f.is_symlink():
                    import shutil
                    import sqlite3
                    import tempfile

                    def _read_nofollow(p: Path) -> Optional[bytes]:
                        if not p.is_file() or p.is_symlink():
                            return None
                        if os.name != "nt" and hasattr(os, "O_NOFOLLOW"):
                            try:
                                fd = os.open(str(p), os.O_RDONLY | os.O_NOFOLLOW)
                            except OSError:
                                return None
                            try:
                                with os.fdopen(fd, "rb") as fh:
                                    return fh.read()
                            except Exception:
                                try:
                                    os.close(fd)
                                except OSError:
                                    pass
                                return None
                        return p.read_bytes()

                    main_bytes = _read_nofollow(f)
                    if main_bytes is None:
                        return None
                    wal_bytes = _read_nofollow(wdir / "lab_workspace.sqlite-wal")
                    shm_bytes = _read_nofollow(wdir / "lab_workspace.sqlite-shm")
                    if not wal_bytes and not shm_bytes:
                        return main_bytes
                    # Checkpoint WAL inside a private root-owned temp directory (never open student-writable path as root)
                    with tempfile.TemporaryDirectory(prefix="uai_sqlite_dump_") as tmp_dir:
                        tmp_db = Path(tmp_dir) / "lab_workspace.sqlite"
                        tmp_db.write_bytes(main_bytes)
                        if wal_bytes is not None:
                            (Path(tmp_dir) / "lab_workspace.sqlite-wal").write_bytes(wal_bytes)
                        if shm_bytes is not None:
                            (Path(tmp_dir) / "lab_workspace.sqlite-shm").write_bytes(shm_bytes)
                        try:
                            c = sqlite3.connect(str(tmp_db), timeout=5)
                            c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                            c.close()
                        except Exception:
                            pass
                        return tmp_db.read_bytes()
                return None
        except Exception as exc:
            logger.warning(f"Dump failed for {roll}: {exc}")
        return None


sql_engines = SqlEngines()


_SQL_LINE_DIRECTIVE_RE = re.compile(
    r"^[ \t]*(?:"
    r"\\!"
    r"|\\\."
    r"|\\(?:i|ir|include|include_relative|o|out|w|write|cd|setenv|copy|gexec|c|connect|p|edit|e|ef|ev|!)\b"
    r"|\\(?:set|echo)\b[^\n]*`"
    r"|\\g(?:x)?[ \t]*\|"
    r"|\\P\b"
    r"|\\T\b"
    r"|(?:system|source|pager|tee)\b"
    r"|\.(?:shell|system|read|open|save|cd|once|output|import|excel|load|backup|restore|clone|log|trace)\b"
    r")",
    re.IGNORECASE | re.MULTILINE,
)
_SQL_INLINE_DIRECTIVE_RE = re.compile(
    r"(?:^|[;\s])(?:\\!|\\\.|\\(?:i|ir|include|include_relative|o|out|w|write|cd|setenv|copy|gexec|c|connect)\b|\\g(?:x)?[ \t]*\||\\P\b|\\T\b)"
    r"|(?:^|;)[ \t]*(?:system\b|source\b|pager\b|tee\b|\.(?:shell|system|read|open|save|cd|once|output|import|excel|load|backup|restore|clone|log|trace)\b)"
    r"|\bset\s+(?:session\s+|local\s+|global\s+|persist\s+|@@)?(?:max_statement_time|max_execution_time|statement_timeout|lock_wait_timeout)\b"
    r"|\balter\s+(?:role|user|database)\b[^\n;]*\b(?:statement_timeout|max_statement_time)\b"
    r"|\b(?:attach\s+(?:database\s+)?|detach\s+database\b)"
    r"|\b(?:pg_sleep|benchmark|sleep)\s*\(",
    re.IGNORECASE | re.MULTILINE,
)
_SQL_SET_CONFIG_RE = re.compile(
    r"\bset_config\s*\(\s*['\"](?:statement_timeout|lock_wait_timeout)['\"]",
    re.IGNORECASE | re.MULTILINE,
)


def _strip_sql_strings_and_comments(
    sql_text: str, *, strip_strings: bool = True, allow_backslash_escape: bool = True
) -> str:
    """Blank out SQL comments (and optionally single-quoted string literals) while preserving newlines."""
    out = []
    i = 0
    n = len(sql_text)
    in_single = False
    in_block = False
    in_line = False
    while i < n:
        c = sql_text[i]
        nxt = sql_text[i + 1] if i + 1 < n else ""
        if in_line:
            if c == "\n":
                in_line = False
                out.append("\n")
            else:
                out.append(" ")
            i += 1
            continue
        if in_block:
            if c == "*" and nxt == "/":
                in_block = False
                out.append("  ")
                i += 2
                continue
            out.append("\n" if c == "\n" else " ")
            i += 1
            continue
        if in_single:
            if allow_backslash_escape and c == "\\" and nxt:
                out.append("  " if strip_strings else sql_text[i : i + 2])
                i += 2
                continue
            if c == "'" and nxt == "'":
                out.append("  " if strip_strings else "''")
                i += 2
                continue
            if c == "'":
                in_single = False
                out.append("'")
                i += 1
                continue
            out.append("\n" if c == "\n" else (" " if strip_strings else c))
            i += 1
            continue
        if c == "-" and nxt == "-":
            in_line = True
            out.append("  ")
            i += 2
            continue
        if c == "/" and nxt == "*":
            in_block = True
            out.append("  ")
            i += 2
            continue
        if c == "'":
            in_single = True
            out.append("'")
            i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def sanitize_sql_script(sql_text: str) -> str:
    """Reject client-side shell escapes / local file commands in student SQL scripts."""
    raw_lines = sql_text.splitlines()
    # Check both backslash-escape (MySQL) and standard_conforming_strings (PostgreSQL/SQLite) modes
    for allow_bs in (True, False):
        cleaned = _strip_sql_strings_and_comments(
            sql_text, strip_strings=True, allow_backslash_escape=allow_bs
        )
        for lineno, line in enumerate(cleaned.splitlines(), 1):
            if _SQL_LINE_DIRECTIVE_RE.match(line) or _SQL_INLINE_DIRECTIVE_RE.search(line):
                raw_line = raw_lines[lineno - 1] if lineno - 1 < len(raw_lines) else line
                raise ValueError(
                    f"Disallowed SQL client directive on line {lineno}: {raw_line.strip()[:80]}"
                )
        collapsed = re.sub(r"\s+", " ", cleaned)
        if _SQL_INLINE_DIRECTIVE_RE.search(collapsed):
            raise ValueError("Disallowed SQL directive or timeout override in script")
    # Match set_config('statement_timeout' / 'lock_wait_timeout', ...) on comment-stripped SQL with string args intact
    for allow_bs in (True, False):
        comments_stripped = _strip_sql_strings_and_comments(
            sql_text, strip_strings=False, allow_backslash_escape=allow_bs
        )
        collapsed_comments = re.sub(r"\s+", " ", comments_stripped)
        if _SQL_SET_CONFIG_RE.search(collapsed_comments):
            raise ValueError("Disallowed SQL timeout override (set_config) in script")
    return sql_text
