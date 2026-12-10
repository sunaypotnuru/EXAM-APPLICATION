import base64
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

    with client.websocket_connect(f"/ws/student?token={tok}", headers=chrome_ua) as ws1:
        assert ws1.receive_json()["type"] == "state"
        with client.websocket_connect(f"/ws/student?token={tok}", headers=chrome_ua) as ws2:
            assert ws2.receive_json()["type"] == "state"
            # 3rd reconnect must succeed by evicting oldest socket instead of returning session_revoked
            with client.websocket_connect(f"/ws/student?token={tok}", headers=chrome_ua) as ws3:
                msg3 = ws3.receive_json()
                assert msg3["type"] == "state"

    client.delete(f"/api/faculty/slots/{slot_id}", headers=admin_hdr)
