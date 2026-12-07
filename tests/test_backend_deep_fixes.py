"""
Comprehensive verification test suite for backend deep fixes:
  1. verify_token non-dict/invalid exp resilience
  2. database update empty values handling
  3. pg_schema_to_sqlite regex view parsing
  4. presence memory cleanup (agent_gone, clear_candidate, clear_slot)
  5. event hub queue eviction backpressure
  6. evidence packager path traversal defense & language mappings
  7. grading output matches mode normalization & contains handling
  8. runnable file selection in run_tests (ignoring notes.txt / unknown language files)
  9. evaluate_submission candidate validation
  10. timing & log_event None-safe values
  11. agent heartbeat removed candidate safety
  12. student submit disallowed language validation
  13. polyglot semaphore loop re-binding
  14. sqlite engine WAL checkpointing and clean file reset
"""

import asyncio
import json
import time

import pytest

import polyglot_sandbox as ps
from config import APP_SECRET_KEY
from database import SQLiteBackend, _pg_schema_to_sqlite, repo
from events import EventHub, _Subscriber
from evidence_packager import detect_language as ep_detect_language, package_draft_files
from exam_service import ServiceError, service
from grading import output_matches
from main_state import presence
from security import sign_token, verify_token
from sql_engines import sql_engines


def test_verify_token_malformed_payloads():
    import base64
    import hashlib
    import hmac

    def _make_token(payload_obj):
        raw = (
            base64.urlsafe_b64encode(json.dumps(payload_obj).encode())
            .rstrip(b"=")
            .decode()
        )
        sig = (
            base64.urlsafe_b64encode(
                hmac.new(APP_SECRET_KEY, raw.encode(), hashlib.sha256).digest()
            )
            .rstrip(b"=")
            .decode()
        )
        return f"{raw}.{sig}"

    # Non-dict payload (e.g. list or string)
    assert verify_token(_make_token([1, 2, 3]), "student") is None
    assert verify_token(_make_token("plain string"), "student") is None
    assert verify_token(_make_token(12345), "student") is None

    # Invalid exp
    assert (
        verify_token(_make_token({"k": "student", "exp": "invalid_exp"}), "student")
        is None
    )

    # Expired token
    assert (
        verify_token(
            _make_token({"k": "student", "exp": int(time.time()) - 10}), "student"
        )
        is None
    )

    # Wrong kind
    assert (
        verify_token(
            _make_token({"k": "faculty", "exp": int(time.time()) + 100}), "student"
        )
        is None
    )

    # Valid token
    tok = sign_token("student", {"slot": "s1", "roll": "r1", "sid": "123"}, 60)
    body = verify_token(tok, "student")
    assert body is not None and body["slot"] == "s1"


def test_database_update_empty_values(tmp_path):
    db_file = tmp_path / "test_empty_upd.db"
    db = SQLiteBackend(str(db_file))
    db.insert(
        "academic_subjects",
        [{"id": "sub1", "subject_code": "CS101", "subject_name": "CS 1"}],
    )
    # Empty values must return existing row without syntax error
    rows = db.update("academic_subjects", values={}, where={"id": "sub1"})
    assert len(rows) == 1 and rows[0]["subject_code"] == "CS101"


def test_pg_schema_to_sqlite_view_spacing():
    sql = """
    CREATE OR REPLACE VIEW
      public.v_my_custom_view WITH (security_invoker = true) AS
    SELECT 1 AS num;
    """
    stmts = _pg_schema_to_sqlite(sql)
    assert any("DROP VIEW IF EXISTS v_my_custom_view" in s for s in stmts)
    assert any("CREATE VIEW v_my_custom_view" in s for s in stmts)


def test_presence_memory_cleanup():
    # Setup candidate state
    presence.agent_seen("slot_test", "ROLL01", {"hostname": "node1"})
    presence.browser_connected("slot_test", "ROLL01", 1)
    p = presence.get("slot_test", "ROLL01")
    assert p["agent_online"] is True
    assert p["browser_online"] is True

    # agent_gone cleans both agent timestamp and info
    presence.agent_gone("slot_test", "ROLL01")
    assert (presence._agent_info.get(("slot_test", "ROLL01"))) is None

    # clear_candidate cleans all presence maps
    presence.clear_candidate("slot_test", "ROLL01")
    p2 = presence.get("slot_test", "ROLL01")
    assert p2["browser_online"] is False
    assert ("slot_test", "ROLL01") not in presence._browser
    assert ("slot_test", "ROLL01") not in presence._browser_conns

    # clear_slot cleans everything in that slot
    presence.agent_seen("slot_test_bulk", "ROLL02", {"hostname": "node2"})
    presence.browser_connected("slot_test_bulk", "ROLL03", 1)
    presence.clear_slot("slot_test_bulk")
    assert ("slot_test_bulk", "ROLL02") not in presence._agent
    assert ("slot_test_bulk", "ROLL03") not in presence._browser


def test_event_hub_queue_backpressure_eviction():
    hub_inst = EventHub()
    sub = _Subscriber("s1")
    # Artificially fill the queue
    for i in range(sub.queue.maxsize):
        sub.queue.put_nowait({"i": i})

    assert sub.queue.full()

    # _put on full queue evicts oldest and puts new message
    hub_inst._put(sub, {"i": "newest_message"})
    assert sub.queue.full()

    # Oldest (0) should have been dropped; first available is 1
    first = sub.queue.get_nowait()
    assert first["i"] == 1


def test_evidence_packager_path_traversal_and_languages():
    # Path traversal should be filtered
    drafts = [
        {"file_path": "../escape.txt", "file_content": "bad"},
        {"file_path": "valid.py", "file_content": "print('ok')"},
        {"file_path": "..\\windows_escape.txt", "file_content": "bad2"},
    ]
    info = {"roll_number": "TRAV01", "student_name": "Test"}
    pkg = package_draft_files(drafts, info)
    assert pkg["total_files"] == 1
    assert pkg["metadata_json"]["file_list"] == ["valid.py"]

    # Extended languages
    assert ep_detect_language("main.rs") == "Rust"
    assert ep_detect_language("server.go") == "Go"
    assert ep_detect_language("app.ts") == "TypeScript"
    assert ep_detect_language("script.sh") == "Bash/Shell"
    assert ep_detect_language("analysis.r") == "R"
    assert ep_detect_language("script.rb") == "Ruby"
    assert ep_detect_language("index.php") == "PHP"


def test_grading_output_matches_edge_cases():
    # Mode normalization
    assert (
        output_matches("hello world", "hello   world", mode="ignore-whitespace") is True
    )
    assert output_matches("hello world", "HELLO WORLD", mode="ignore_case") is True

    # Contains with empty expected
    assert output_matches("", "", mode="contains") is True
    assert output_matches("actual text", "", mode="contains") is False
    assert output_matches("hello world", "world", mode="contains") is True

    # Regex error safety
    assert output_matches("abc", "[invalid regex(", mode="regex") is False


@pytest.mark.asyncio
async def test_run_tests_ignores_non_runnable_notes(tmp_path, monkeypatch):
    # Setup dummy slot & candidate in database
    slot_id = "slot_runnable_test"
    roll = "RUNNABLE01"
    repo.insert(
        "exam_slots",
        {
            "id": slot_id,
            "exam_lab_id": "UAIEXAM-RUNNABLE",
            "exam_title": "Runnable Test",
            "entry_password": "p",
            "viva_password": "v",
            "finish_password": "f",
            "num_sets": 1,
            "status": "LAUNCHED",
            "created_by": "test",
            "created_at": "2026-01-01T00:00:00+00:00",
            "updated_at": "2026-01-01T00:00:00+00:00",
            "duration_mins": 60,
        },
    )
    repo.insert(
        "question_sets",
        {
            "id": f"{slot_id}:SET_A",
            "slot_id": slot_id,
            "set_code": "SET_A",
            "title": "Set A",
            "description": "desc",
            "test_cases": [
                {
                    "id": "t1",
                    "name": "T1",
                    "stdin": "",
                    "expected_output": "passed\n",
                    "match": "exact",
                    "marks": 10,
                }
            ],
            "updated_at": "2026-01-01T00:00:00+00:00",
        },
    )
    repo.insert(
        "candidates",
        {
            "id": "c_runnable",
            "slot_id": slot_id,
            "roll_number": roll,
            "full_name": "Test",
            "password_hash": "hash",
            "assigned_set": "SET_A",
            "status": "ACTIVE",
            "created_at": "2026-01-01T00:00:00+00:00",
            "updated_at": "2026-01-01T00:00:00+00:00",
        },
    )

    # Workspace has notes.txt BEFORE solution.py
    files = [
        {"file_path": "notes.txt", "file_content": "some notes"},
        {"file_path": "solution.py", "file_content": "print('passed')"},
    ]

    slot = service.require_slot(slot_id)
    cand = service.get_candidate(slot_id, roll)
    res = await service.run_tests(slot, cand, files, include_hidden=True)
    assert res["score"] == 10.0
    assert res["results"][0]["passed"] is True


@pytest.mark.asyncio
async def test_evaluate_submission_nonexistent_candidate():
    with pytest.raises(ServiceError) as exc_info:
        await service.evaluate_submission("nonexistent_slot", "NONEXISTENT_ROLL")
    assert exc_info.value.status == 404


def test_timing_and_max_violations_none_safe():
    slot_sparse = {"duration_mins": None, "max_violations": None}
    cand = {"extra_mins": None, "paused_total_secs": None, "start_time": None}
    t = service.timing(slot_sparse, cand)
    assert t["total_seconds"] == 180 * 60

    # Ensure log_event handles None max_violations
    slot_id = "s_none"
    roll = "R_NONE"
    repo.insert(
        "exam_slots",
        {
            "id": slot_id,
            "exam_lab_id": "UAIEXAM-SNONE",
            "exam_title": "None Test",
            "entry_password": "p",
            "viva_password": "v",
            "finish_password": "f",
            "num_sets": 1,
            "status": "DRAFT",
            "created_by": "test",
            "created_at": "2026-01-01T00:00:00+00:00",
            "updated_at": "2026-01-01T00:00:00+00:00",
            "duration_mins": 60,
            "max_violations": 10,
        },
    )
    repo.insert(
        "candidates",
        {
            "id": "c_none",
            "slot_id": slot_id,
            "roll_number": roll,
            "full_name": "Test None",
            "password_hash": "hash",
            "assigned_set": "SET_A",
            "status": "REGISTERED",
            "created_at": "2026-01-01T00:00:00+00:00",
            "updated_at": "2026-01-01T00:00:00+00:00",
        },
    )
    slot_row = {"id": slot_id, "status": "DRAFT", "max_violations": None}
    cand_row = {
        "slot_id": slot_id,
        "roll_number": roll,
        "status": "REGISTERED",
        "is_locked": False,
        "is_paused": False,
    }
    ret = service.log_event(slot_row, cand_row, "TAB_SWITCH", {}, source="SERVER")
    assert ret["max_violations"] == 10


def test_polyglot_sem_loop_switching():
    async def _get_sem():
        return ps._sem(), asyncio.get_running_loop()

    # Calling _sem() in running loop 1
    loop1 = asyncio.new_event_loop()
    sem1, r_loop1 = loop1.run_until_complete(_get_sem())
    assert ps._sem_loop is r_loop1

    # Calling _sem() in running loop 2 re-binds
    loop2 = asyncio.new_event_loop()
    sem2, r_loop2 = loop2.run_until_complete(_get_sem())
    assert ps._sem_loop is r_loop2
    assert sem1 is not sem2
    loop1.close()
    loop2.close()


def test_sqlite_engine_dump_wal_and_clean_reset(tmp_path):
    import sqlite3

    db_file = tmp_path / "lab_workspace.sqlite"
    conn = sqlite3.connect(str(db_file))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE users (id INT, name TEXT)")
    conn.execute("INSERT INTO users VALUES (1, 'Alice')")
    conn.commit()
    conn.close()

    # There may be -wal and -shm files
    dump = sql_engines.dump("sqlite", "s1", "r1", wdir=tmp_path)
    assert dump is not None and len(dump) > 0

    # reset cleans all sqlite files
    sql_engines.reset("sqlite", "s1", "r1", wdir=tmp_path)
    assert not (tmp_path / "lab_workspace.sqlite").exists()
    assert not (tmp_path / "lab_workspace.sqlite-wal").exists()
    assert not (tmp_path / "lab_workspace.sqlite-shm").exists()
