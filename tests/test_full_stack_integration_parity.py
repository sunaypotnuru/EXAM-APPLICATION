import uuid
import pytest


@pytest.fixture
def parity_slot(client, fac):
    uid = uuid.uuid4().hex[:6].upper()
    lab_id = f"UAIEXAM-P-{uid}"
    roll0 = f"PAR0_{uid}"
    roll1 = f"PAR1_{uid}"

    for roll, name in [(roll0, f"Tester 0 {uid}"), (roll1, f"Tester 1 {uid}")]:
        client.post(
            "/api/faculty/students",
            headers=fac,
            json={
                "roll_number": roll,
                "full_name": name,
                "year": "1st Year",
                "password": "pw-parity",
            },
        )
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": lab_id,
            "exam_title": f"Parity Verification Exam {uid}",
            "subject_id": "sub-001",
            "faculty_in_charge": "Dr. Parity",
            "target_year": "1st Year",
            "entry_password": "enter-parity",
            "viva_password": "viva-parity",
            "finish_password": "finish-parity",
            "duration_mins": 30,
            "num_sets": 1,
            "sql_dialect": "sqlite",
            "max_violations": 6,
            "auto_enroll": True,
        },
    )
    assert r.status_code == 200, r.text
    slot = r.json()["slot"]
    client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac)
    slot["test_roll0"] = roll0
    slot["test_roll1"] = roll1
    return slot


def test_full_stack_api_alignment(client, fac, parity_slot):
    """
    Verify complete route alignment for every frontend API service method.
    """
    slot_id = parity_slot["id"]
    roll0 = parity_slot["test_roll0"]

    # 1. Faculty - slot details returns slot overview dict
    r = client.get(f"/api/faculty/slots/{slot_id}", headers=fac)
    assert r.status_code == 200
    data = r.json()
    assert (data.get("id") == slot_id) or (data.get("slot", {}).get("id") == slot_id)

    # 2. Faculty - reveal passwords returns entry_password, viva_password, finish_password
    r = client.post(f"/api/faculty/slots/{slot_id}/passwords/reveal", headers=fac)
    assert r.status_code == 200
    pw_data = r.json()
    assert "entry_password" in pw_data
    assert "viva_password" in pw_data
    assert "finish_password" in pw_data
    assert pw_data["entry_password"] == "enter-parity"

    # 3. Faculty - candidates list returns { "candidates": ... }
    r = client.get(f"/api/faculty/slots/{slot_id}/candidates", headers=fac)
    assert r.status_code == 200
    assert "candidates" in r.json()

    # 4. Faculty - papers list returns { "question_sets": ... }
    r = client.get(f"/api/faculty/slots/{slot_id}/papers", headers=fac)
    assert r.status_code == 200
    assert "question_sets" in r.json()

    # 5. Faculty - submissions list returns { "submissions": ... }
    r = client.get(f"/api/faculty/slots/{slot_id}/submissions", headers=fac)
    assert r.status_code == 200
    assert "submissions" in r.json()

    # 6. Faculty - similarity returns { "pairs": ... }
    r = client.get(
        f"/api/faculty/slots/{slot_id}/similarity?threshold=0.5", headers=fac
    )
    assert r.status_code == 200
    assert "pairs" in r.json()

    # 7. Faculty - audit returns { "audit": ... }
    r = client.get(f"/api/faculty/slots/{slot_id}/audit", headers=fac)
    assert r.status_code == 200
    assert "audit" in r.json()

    # 8. Faculty - candidate files returns { "files": ..., "candidate": ..., "timing": ... }
    r = client.get(
        f"/api/faculty/slots/{slot_id}/candidates/{roll0}/files", headers=fac
    )
    assert r.status_code == 200
    assert "files" in r.json()
    assert "candidate" in r.json()

    # 9. Faculty - candidate snapshots returns { "snapshots": ... }
    r = client.get(
        f"/api/faculty/slots/{slot_id}/candidates/{roll0}/snapshots", headers=fac
    )
    assert r.status_code == 200
    assert "snapshots" in r.json()

    # 10. Faculty - candidate telemetry returns { "telemetry": ... }
    r = client.get(
        f"/api/faculty/slots/{slot_id}/candidates/{roll0}/telemetry", headers=fac
    )
    assert r.status_code == 200
    assert "telemetry" in r.json()


def test_student_lifecycle_autosave_unsubmit_flow(client, fac, parity_slot):
    """
    Test student login -> paper -> autosave drafts -> submit -> unsubmit -> re-login -> verify drafts & timer.
    """
    slot_id = parity_slot["id"]
    roll0 = parity_slot["test_roll0"]

    # 1. Student Login
    login_res = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": parity_slot["exam_lab_id"],
            "entry_password": "enter-parity",
            "roll_number": roll0,
            "password": "pw-parity",
            "fingerprint": f"fp_{roll0}",
        },
    )
    assert login_res.status_code == 200
    body = login_res.json()
    assert body["success"] is True
    token = body["token"]
    stu_headers = {"Authorization": f"Bearer {token}"}

    # 2. Student Start
    start_res = client.post("/api/student/start", headers=stu_headers)
    assert start_res.status_code == 200
    state = start_res.json()
    assert state["status"] == "ACTIVE"

    # 3. Student files & paper
    fres = client.get("/api/student/files", headers=stu_headers).json()
    assert "files" in fres
    pres = client.get("/api/student/paper", headers=stu_headers).json()
    assert "set_code" in pres

    # 4. Student save draft
    save_res = client.put(
        "/api/student/files",
        headers=stu_headers,
        json={
            "files": [
                {"file_path": "solution.py", "file_content": "print('hello world')"}
            ],
            "keystrokes": 20,
        },
    )
    assert save_res.status_code == 200

    # Verify drafts persisted
    files_res = client.get("/api/student/files", headers=stu_headers).json()
    sol_file = next(f for f in files_res["files"] if f["file_path"] == "solution.py")
    assert sol_file["file_content"] == "print('hello world')"

    # 5. Student submit using slot's finish_password
    sub_res = client.post(
        "/api/student/submit",
        headers=stu_headers,
        json={
            "password": "finish-parity",
            "files": [
                {
                    "file_path": "solution.py",
                    "file_content": "print('hello world submitted')",
                }
            ],
        },
    )
    assert sub_res.status_code == 200
    assert sub_res.json()["success"] is True
    assert "hmac_signature" in sub_res.json()

    # 6. Faculty Unsubmit Flow
    unsub_res = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/{roll0}/unsubmit", headers=fac
    )
    assert unsub_res.status_code == 200
    unsub_body = unsub_res.json()
    assert unsub_body["success"] is True
    assert unsub_body["candidate"]["status"] == "ACTIVE"

    # 7. Student signs in again to resume session
    relogin_res = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": parity_slot["exam_lab_id"],
            "entry_password": "enter-parity",
            "roll_number": roll0,
            "password": "pw-parity",
            "fingerprint": f"fp_{roll0}",
        },
    )
    assert relogin_res.status_code == 200
    new_token = relogin_res.json()["token"]
    new_headers = {"Authorization": f"Bearer {new_token}"}

    # State restored to ACTIVE and drafts intact
    state_restored = client.get("/api/student/state", headers=new_headers).json()
    assert state_restored["status"] == "ACTIVE"
    restored_files = client.get("/api/student/files", headers=new_headers).json()
    restored_sol = next(
        f for f in restored_files["files"] if f["file_path"] == "solution.py"
    )
    assert "hello world" in restored_sol["file_content"]


def test_student_and_faculty_ws_contracts(client, fac, parity_slot):
    """
    Verify student and faculty WebSocket protocol event delivery and format parity.
    """
    slot_id = parity_slot["id"]
    roll1 = parity_slot["test_roll1"]

    # Student login to get token
    login_res = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": parity_slot["exam_lab_id"],
            "entry_password": "enter-parity",
            "roll_number": roll1,
            "password": "pw-parity",
            "fingerprint": f"fp_ws_{roll1}",
        },
    )
    assert login_res.status_code == 200
    stu_token = login_res.json()["token"]

    # Start exam so candidate is ACTIVE and faculty receives telemetry
    client.post("/api/student/start", headers={"Authorization": f"Bearer {stu_token}"})

    # Faculty token from fixture
    fac_token = fac["Authorization"].replace("Bearer ", "")

    import concurrent.futures
    import asyncio

    class _WsReader:
        def __init__(self, ws):
            self.ws = ws
            self._ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            self._pending = None

        def recv(self, timeout=3.0):
            if self._pending is None:
                self._pending = self._ex.submit(self.ws.receive_json)
            try:
                msg = self._pending.result(timeout=timeout)
                self._pending = None
                return msg
            except concurrent.futures.TimeoutError:
                return None

        def close(self):
            self._ex.shutdown(wait=False, cancel_futures=True)

    # Open Faculty WS filtering by slot_id
    fac_verified = False
    try:
        with client.websocket_connect(
            f"/ws/faculty?token={fac_token}&slot_id={slot_id}"
        ) as fac_ws:
            f_reader = _WsReader(fac_ws)
            try:
                # First message is hello
                hello_msg = f_reader.recv()
                assert hello_msg and hello_msg["event"] == "hello"

                # Trigger an action: lock candidate
                client.post(
                    f"/api/faculty/slots/{slot_id}/candidates/{roll1}/lock",
                    headers=fac,
                    json={"reason": "Audit Test Lock"},
                )

                # Read faculty WS events (telemetry and candidate_changed)
                events = []
                for _ in range(3):
                    ev = f_reader.recv()
                    if ev:
                        events.append(ev.get("event"))
                    if "candidate_changed" in events:
                        break
                assert "candidate_changed" in events

                # Unlock
                client.post(
                    f"/api/faculty/slots/{slot_id}/candidates/{roll1}/unlock", headers=fac
                )
                unlock_events = set()
                for _ in range(3):
                    ev = f_reader.recv()
                    if ev:
                        unlock_events.add(ev.get("event"))
                    if "candidate_changed" in unlock_events:
                        break
                assert "candidate_changed" in unlock_events
                fac_verified = True
                try:
                    fac_ws.close()
                except Exception:
                    pass
            finally:
                f_reader.close()
    except (concurrent.futures.CancelledError, asyncio.CancelledError):
        pass
    assert fac_verified

    # Open Student WS
    stu_verified = False
    try:
        with client.websocket_connect(f"/ws/student?token={stu_token}") as stu_ws:
            s_reader = _WsReader(stu_ws)
            try:
                # Initial message is state
                first_msg = s_reader.recv()
                assert first_msg and first_msg["type"] == "state"
                assert first_msg["state"]["roll_number"] == roll1

                # Student sends ping
                stu_ws.send_json({"type": "ping"})
                pong_msg = s_reader.recv()
                assert pong_msg and pong_msg["type"] == "pong"
                stu_verified = True
                try:
                    stu_ws.close()
                except Exception:
                    pass
            finally:
                s_reader.close()
    except (concurrent.futures.CancelledError, asyncio.CancelledError):
        pass
    assert stu_verified


def test_dual_websocket_realtime_anomaly_and_unlock_sync(client, fac, parity_slot):
    """
    End-to-end integration test verifying that both browser telemetry and OS-agent
    heartbeat telemetry immediately propagate over /ws/faculty and /ws/student,
    clear summary cache, and synchronize lock/unlock state.
    """
    import concurrent.futures
    from fastapi import HTTPException

    slot_id = parity_slot["id"]
    roll = parity_slot["test_roll0"]

    login_res = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": parity_slot["exam_lab_id"],
            "entry_password": "enter-parity",
            "roll_number": roll,
            "password": "pw-parity",
            "fingerprint": f"fp_rt_{roll}",
        },
    )
    assert login_res.status_code == 200
    stu_token = login_res.json()["token"]
    stu_headers = {"Authorization": f"Bearer {stu_token}"}
    assert client.post("/api/student/start", headers=stu_headers).status_code == 200

    reg_res = client.post(
        "/api/agent/register",
        json={
            "exam_lab_id": parity_slot["exam_lab_id"],
            "entry_password": "enter-parity",
            "roll_number": roll,
        },
    )
    assert reg_res.status_code == 200
    agent_key = reg_res.json()["agent_key"]
    fac_token = fac["Authorization"].replace("Bearer ", "")

    def _recv_until(ws, pred, limit=6):
        ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        pending = None
        try:
            for _ in range(limit):
                if pending is None:
                    pending = ex.submit(ws.receive_json)
                try:
                    msg = pending.result(timeout=3.0)
                    pending = None
                except concurrent.futures.TimeoutError:
                    return None
                if pred(msg):
                    return msg
            return None
        finally:
            ex.shutdown(wait=False, cancel_futures=True)

    with client.websocket_connect(f"/ws/faculty?token={fac_token}&slot_id={slot_id}") as fac_ws:
        hello = _recv_until(fac_ws, lambda m: m.get("event") == "hello", limit=2)
        assert hello is not None

        with client.websocket_connect(f"/ws/student?token={stu_token}") as stu_ws:
            init_state = _recv_until(stu_ws, lambda m: m.get("type") == "state", limit=2)
            assert init_state and init_state["state"]["roll_number"] == roll

            # 1. Agent heartbeat anomaly -> must reach BOTH faculty WS and student WS immediately
            hb = client.post(
                "/api/agent/heartbeat",
                json={
                    "slot_id": slot_id,
                    "roll_number": roll,
                    "agent_key": agent_key,
                    "info": {"hostname": "test-ws", "sanitized": True},
                    "events": [
                        {
                            "event_type": "SCREENSHOT_ATTEMPT_BLOCKED",
                            "details": {"detail": "PrintScreen blocked in live WS test"},
                        }
                    ],
                },
            )
            assert hb.status_code == 200

            fac_tel = _recv_until(
                fac_ws,
                lambda m: m.get("event") == "telemetry"
                and (m.get("telemetry") or {}).get("event_type") == "SCREENSHOT_ATTEMPT_BLOCKED",
            )
            assert fac_tel is not None
            t_payload = fac_tel["telemetry"]
            assert t_payload["roll_number"] == roll
            assert t_payload["violation_points"] >= 2
            assert t_payload["total_violations"] >= 1
            assert t_payload["is_anomaly"] is True

            stu_upd = _recv_until(stu_ws, lambda m: m.get("type") == "violation_update")
            assert stu_upd is not None
            assert stu_upd["violation_points"] == t_payload["violation_points"]
            assert stu_upd["total_violations"] == t_payload["total_violations"]

            # 2. Browser telemetry -> must also propagate immediately & appear in candidates API
            tel = client.post(
                "/api/student/telemetry",
                headers=stu_headers,
                json={"event_type": "TAB_SWITCH", "details": {"detail": "Switched tab"}},
            )
            assert tel.status_code == 200
            assert tel.json()["violation_points"] > t_payload["violation_points"]

            fac_tel2 = _recv_until(
                fac_ws,
                lambda m: m.get("event") == "telemetry"
                and (m.get("telemetry") or {}).get("event_type") == "TAB_SWITCH",
            )
            assert fac_tel2 is not None
            assert fac_tel2["telemetry"]["total_violations"] >= 2

            cands = client.get(f"/api/faculty/slots/{slot_id}/candidates", headers=fac).json()["candidates"]
            cand_row = next(c for c in cands if c["roll_number"] == roll)
            assert cand_row["total_violations"] == fac_tel2["telemetry"]["total_violations"]
            assert cand_row["violation_points"] == tel.json()["violation_points"]

            # 3. Faculty unlock -> pushes unlocked to student WS
            assert client.post(f"/api/faculty/slots/{slot_id}/candidates/{roll}/unlock", headers=fac).status_code == 200
            unlocked_msg = _recv_until(stu_ws, lambda m: m.get("type") in ("unlock", "unlocked"))
            assert unlocked_msg is not None

            try:
                stu_ws.close()
            except Exception:
                pass
        try:
            fac_ws.close()
        except Exception:
            pass
