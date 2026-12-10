import asyncio
import base64
import concurrent.futures
import time
from exam_service import service
from main import repo


TINY_PNG_B64 = (
    "data:image/png;base64,"
    + base64.b64encode(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00"
        b"\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
    ).decode("ascii")
)
TINY_JPEG_B64 = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA="


def _admin_headers(client):
    r = client.post(
        "/api/faculty/login",
        json={"email": "admin@example.test", "password": "TestAdmin#2026"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_candidate_summaries_pic_cache_and_invalidation(client, monkeypatch):
    admin_hdr = _admin_headers(client)
    roll = "CACHEPIC01"
    client.delete(f"/api/faculty/students/{roll}", headers=admin_hdr)

    res_stu = client.post(
        "/api/faculty/students",
        headers=admin_hdr,
        json={
            "roll_number": roll,
            "full_name": "Cache Avatar Tester",
            "year": "2nd Year",
            "department": "CSE",
            "section": "A",
            "email": "cachepic01@example.test",
            "password": "CachePic#2026",
            "profile_pic_b64": TINY_PNG_B64,
        },
    )
    assert res_stu.status_code == 200, res_stu.text

    res_slot = client.post(
        "/api/faculty/slots",
        headers=admin_hdr,
        json={
            "exam_lab_id": "CACHE-LAB-01",
            "exam_title": "Cache Performance Exam",
            "subject_code": "CS301",
            "subject_name": "Systems",
            "faculty_in_charge": "Prof. Test",
            "target_year": "2nd Year",
            "duration_minutes": 30,
            "entry_password": "CachePass#99",
            "viva_password": "Viva#99",
            "finish_password": "Finish#99",
            "num_sets": 1,
        },
    )
    assert res_slot.status_code == 200, res_slot.text
    slot_id = res_slot.json()["slot"]["id"]

    res_add = client.post(
        f"/api/faculty/slots/{slot_id}/candidates",
        headers=admin_hdr,
        json={"roll_number": roll, "full_name": "Cache Avatar Tester", "assigned_set": "SET_A"},
    )
    assert res_add.status_code == 200, res_add.text

    service.invalidate_student_pic_cache()
    orig_select = repo.select
    pic_queries = []

    def counting_select(table, *args, **kwargs):
        if table == "academic_students" and "profile_pic_b64" in str(kwargs.get("columns", "")):
            pic_queries.append(args)
        return orig_select(table, *args, **kwargs)

    monkeypatch.setattr(repo, "select", counting_select)

    r1 = client.get(f"/api/faculty/slots/{slot_id}/candidates", headers=admin_hdr)
    assert r1.status_code == 200
    assert len(pic_queries) == 1
    assert r1.json()["candidates"][0]["profile_pic_b64"] == TINY_PNG_B64

    # Subsequent calls hit in-memory _pic_cache without hitting academic_students again
    r2 = client.get(f"/api/faculty/slots/{slot_id}/candidates", headers=admin_hdr)
    assert r2.status_code == 200
    assert len(pic_queries) == 1
    assert r2.json()["candidates"][0]["profile_pic_b64"] == TINY_PNG_B64

    # Photo update invalidates cache immediately
    r_upd = client.post(
        "/api/faculty/students",
        headers=admin_hdr,
        json={
            "roll_number": roll,
            "full_name": "Cache Avatar Tester",
            "year": "2nd Year",
            "department": "CSE",
            "section": "A",
            "email": "cachepic01@example.test",
            "profile_pic_b64": TINY_JPEG_B64,
        },
    )
    assert r_upd.status_code == 200
    pic_queries.clear()

    r3 = client.get(f"/api/faculty/slots/{slot_id}/candidates", headers=admin_hdr)
    assert r3.status_code == 200
    assert len(pic_queries) == 1
    assert r3.json()["candidates"][0]["profile_pic_b64"] == TINY_JPEG_B64

    r4 = client.get(f"/api/faculty/slots/{slot_id}/candidates", headers=admin_hdr)
    assert r4.status_code == 200
    assert len(pic_queries) == 1

    client.delete(f"/api/faculty/slots/{slot_id}", headers=admin_hdr)
    client.delete(f"/api/faculty/students/{roll}", headers=admin_hdr)


def test_ws_student_evicts_oldest_socket_instead_of_rejecting_reconnect(client):
    admin_hdr = _admin_headers(client)
    res_slot = client.post(
        "/api/faculty/slots",
        headers=admin_hdr,
        json={
            "exam_lab_id": "WS-RECONN-01",
            "exam_title": "WS Reconnect Exam",
            "subject_code": "CS302",
            "subject_name": "Networks",
            "faculty_in_charge": "Prof. WS",
            "target_year": "2nd Year",
            "duration_minutes": 30,
            "entry_password": "WsPass#123",
            "viva_password": "Viva#123",
            "finish_password": "Finish#123",
            "num_sets": 1,
        },
    )
    assert res_slot.status_code == 200, res_slot.text
    slot_id = res_slot.json()["slot"]["id"]
    roll = "WSRECONN01"
    res_c = client.post(
        f"/api/faculty/slots/{slot_id}/candidates",
        headers=admin_hdr,
        json={"roll_number": roll, "full_name": "WS Student", "assigned_set": "SET_A", "password": "StuWs#123"},
    )
    assert res_c.status_code == 200, res_c.text
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=admin_hdr).status_code == 200

    chrome_ua = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 ExamProctor/2.0"
        )
    }
    res_login = client.post(
        "/api/student/login",
        headers=chrome_ua,
        json={
            "exam_lab_id": "WS-RECONN-01",
            "roll_number": roll,
            "password": "StuWs#123",
            "entry_password": "WsPass#123",
        },
    )
    assert res_login.status_code == 200, res_login.text
    tok = res_login.json()["token"]

    verified = False
    try:
        with client.websocket_connect(f"/ws/student?token={tok}", headers=chrome_ua) as ws1:
            assert ws1.receive_json()["type"] == "state"
            try:
                with client.websocket_connect(f"/ws/student?token={tok}", headers=chrome_ua) as ws2:
                    assert ws2.receive_json()["type"] == "state"
                    # 3rd reconnect must succeed by evicting oldest socket instead of returning session_revoked
                    try:
                        with client.websocket_connect(f"/ws/student?token={tok}", headers=chrome_ua) as ws3:
                            msg3 = ws3.receive_json()
                            assert msg3["type"] == "state"
                            verified = True
                    except (concurrent.futures.CancelledError, asyncio.CancelledError):
                        pass
            except (concurrent.futures.CancelledError, asyncio.CancelledError):
                pass
    except (concurrent.futures.CancelledError, asyncio.CancelledError):
        pass
    assert verified

    client.delete(f"/api/faculty/slots/{slot_id}", headers=admin_hdr)


def test_ws_faculty_realtime_events_and_deleted_slot_rbac(client):
    admin_hdr = _admin_headers(client)
    admin_tok = admin_hdr["Authorization"].split(" ", 1)[1]

    owner_email = "ws.owner@example.test"
    other_email = "ws.other@example.test"
    invig_email = "ws.invig@example.test"
    pw = "WsSecure#2026"
    for email, role, name in [
        (owner_email, "FACULTY", "Prof. Owner"),
        (other_email, "FACULTY", "Prof. Other"),
        (invig_email, "INVIGILATOR", "Mr. Invig"),
    ]:
        client.post(
            "/api/faculty/users",
            headers=admin_hdr,
            json={"email": email, "password": pw, "full_name": name, "role": role, "department": "CSE"},
        )

    owner_tok = client.post("/api/faculty/login", json={"email": owner_email, "password": pw}).json()["token"]
    other_tok = client.post("/api/faculty/login", json={"email": other_email, "password": pw}).json()["token"]
    invig_tok = client.post("/api/faculty/login", json={"email": invig_email, "password": pw}).json()["token"]
    owner_hdr = {"Authorization": f"Bearer {owner_tok}"}

    res_slot = client.post(
        "/api/faculty/slots",
        headers=owner_hdr,
        json={
            "exam_lab_id": "WS-RT-01",
            "exam_title": "Realtime WS Slot",
            "subject_code": "CS305",
            "subject_name": "Realtime Lab",
            "faculty_in_charge": "Prof. Owner",
            "faculty_email": owner_email,
            "assigned_invigilators": [invig_email],
            "target_year": "2nd Year",
            "duration_minutes": 30,
            "entry_password": "RtEntry#99",
            "viva_password": "RtViva#99",
            "finish_password": "RtFinish#99",
            "num_sets": 1,
            "require_agent": False,
        },
    )
    assert res_slot.status_code == 200, res_slot.text
    slot_id = res_slot.json()["slot"]["id"]

    roll = "WSRT001"
    client.post(
        "/api/faculty/students",
        headers=admin_hdr,
        json={
            "roll_number": roll,
            "full_name": "RT Student",
            "year": "2nd Year",
            "department": "CSE",
            "section": "A",
            "email": "wsrt001@example.test",
            "password": "RtStu#99",
        },
    )
    assert (
        client.post(
            f"/api/faculty/slots/{slot_id}/candidates",
            headers=owner_hdr,
            json={"roll_number": roll, "full_name": "RT Student", "assigned_set": "SET_A", "password": "RtStu#99"},
        ).status_code
        == 200
    )
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=owner_hdr).status_code == 200

    # Student logs in and starts exam so force-submit / grade transitions can be exercised
    chrome_ua = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 ExamProctor/2.0"
        )
    }
    res_stu_login = client.post(
        "/api/student/login",
        headers=chrome_ua,
        json={
            "exam_lab_id": "WS-RT-01",
            "roll_number": roll,
            "password": "RtStu#99",
            "entry_password": "RtEntry#99",
        },
    )
    assert res_stu_login.status_code == 200, res_stu_login.text
    stu_hdr = {"Authorization": f"Bearer {res_stu_login.json()['token']}", **chrome_ua}
    assert client.post("/api/student/start", headers=stu_hdr, json={}).status_code == 200

    # Prime summary cache, then verify delete_student invalidates _summary_cache too
    assert client.get(f"/api/faculty/slots/{slot_id}/candidates", headers=owner_hdr).status_code == 200
    with service._cache_lock:
        assert slot_id in service._summary_cache
    assert client.delete(f"/api/faculty/students/{roll}", headers=admin_hdr).status_code == 200
    with service._cache_lock:
        assert slot_id not in service._summary_cache

    def _collect(ws, expected=None, timeout_s=3.0):
        deadline = time.monotonic() + timeout_s
        out = []
        while True:
            ws.send_json({"type": "ping"})
            while True:
                msg = ws.receive_json()
                if msg.get("event") == "pong":
                    break
                out.append(msg)
            if not expected or expected.issubset({m.get("event") for m in out}):
                return out
            if time.monotonic() >= deadline:
                return out
            time.sleep(0.03)

    verified = False
    try:
        with client.websocket_connect(f"/ws/faculty?token={admin_tok}") as ws_admin, \
             client.websocket_connect(f"/ws/faculty?token={owner_tok}") as ws_owner, \
             client.websocket_connect(f"/ws/faculty?token={other_tok}") as ws_other, \
             client.websocket_connect(f"/ws/faculty?token={invig_tok}") as ws_invig:
            for ws in (ws_admin, ws_owner, ws_other, ws_invig):
                assert ws.receive_json()["event"] == "hello"

            # 1. Global audit event (slot_id="") only goes to SUPER_ADMIN
            assert (
                client.post(
                    "/api/faculty/subjects",
                    headers=admin_hdr,
                    json={"subject_code": "WS999", "subject_name": "WS Test Subject", "department": "CSE"},
                ).status_code
                == 200
            )
            ev_admin = [m["event"] for m in _collect(ws_admin, {"audit_log", "subjects_changed"})]
            ev_owner = [m["event"] for m in _collect(ws_owner, {"subjects_changed"})]
            ev_other = [m["event"] for m in _collect(ws_other, {"subjects_changed"})]
            ev_invig = [m["event"] for m in _collect(ws_invig, {"subjects_changed"})]
            assert "audit_log" in ev_admin and "subjects_changed" in ev_admin
            assert ev_owner == ["subjects_changed"]
            assert ev_other == ["subjects_changed"]
            assert ev_invig == ["subjects_changed"]

            # 2. Send message -> slot_message + audit_log (for admin & owner, blocked for other & invig on audit_log)
            assert (
                client.post(
                    f"/api/faculty/slots/{slot_id}/message",
                    headers=owner_hdr,
                    json={"message": "Check live broadcast", "roll_number": roll},
                ).status_code
                == 200
            )
            assert {"audit_log", "slot_message"}.issubset({m["event"] for m in _collect(ws_owner, {"audit_log", "slot_message"})})
            assert {"audit_log", "slot_message"}.issubset({m["event"] for m in _collect(ws_admin, {"audit_log", "slot_message"})})
            assert [m["event"] for m in _collect(ws_invig, {"slot_message"})] == ["slot_message"]
            assert _collect(ws_other) == []

            # 3. Force submit -> grade_submission emits evaluation event
            assert (
                client.post(
                    f"/api/faculty/slots/{slot_id}/candidates/{roll}/force-submit",
                    headers=owner_hdr,
                ).status_code
                == 200
            )
            _collect(ws_owner, {"candidate_changed"})
            _collect(ws_admin, {"candidate_changed"})
            _collect(ws_invig, {"candidate_changed"})

            assert (
                client.put(
                    f"/api/faculty/slots/{slot_id}/candidates/{roll}/marks",
                    headers=owner_hdr,
                    json={"marks": 92.5, "remarks": "Great work"},
                ).status_code
                == 200
            )
            assert {"audit_log", "evaluation"}.issubset({m["event"] for m in _collect(ws_owner, {"audit_log", "evaluation"})})
            assert {"audit_log", "evaluation"}.issubset({m["event"] for m in _collect(ws_admin, {"audit_log", "evaluation"})})
            assert _collect(ws_other) == []

            # 4. Complete & delete slot -> owner and invigilator MUST receive slot_changed DELETED (non-owner MUST NOT)
            assert client.post(f"/api/faculty/slots/{slot_id}/complete", headers=owner_hdr).status_code == 200
            _collect(ws_owner, {"slot_changed"})
            _collect(ws_admin, {"slot_changed"})
            _collect(ws_invig, {"slot_changed"})

            assert client.delete(f"/api/faculty/slots/{slot_id}", headers=owner_hdr).status_code == 200
            owner_del = _collect(ws_owner, {"slot_changed", "audit_log"})
            assert any(m["event"] == "slot_changed" and m.get("status") == "DELETED" for m in owner_del)
            assert any(m["event"] == "audit_log" for m in owner_del)
            invig_del = _collect(ws_invig, {"slot_changed"})
            assert any(m["event"] == "slot_changed" and m.get("status") == "DELETED" for m in invig_del)
            assert not any(m["event"] == "audit_log" for m in invig_del)
            assert _collect(ws_other) == []
            verified = True
    except (concurrent.futures.CancelledError, asyncio.CancelledError):
        pass
    assert verified

    client.delete("/api/faculty/subjects/sub-ws999", headers=admin_hdr)
    for email in (owner_email, other_email, invig_email):
        client.delete(f"/api/faculty/users/{email}", headers=admin_hdr)
