import base64
import pytest
from events import hub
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


def test_faculty_profile_pic_persists_and_publishes_events(client, monkeypatch):
    admin_hdr = _admin_headers(client)
    fac_email = "avatar.faculty@example.test"
    fac_pw = "AvatarFac#2026"

    client.delete(f"/api/faculty/users/{fac_email}", headers=admin_hdr)
    res_add = client.post(
        "/api/faculty/users",
        headers=admin_hdr,
        json={
            "email": fac_email,
            "password": fac_pw,
            "full_name": "Dr. Avatar Tester",
            "role": "FACULTY",
            "designation": "Associate Professor",
            "department": "Computer Science & AI",
        },
    )
    assert res_add.status_code == 200, res_add.text

    login_r = client.post(
        "/api/faculty/login", json={"email": fac_email, "password": fac_pw}
    )
    assert login_r.status_code == 200, login_r.text
    assert login_r.json()["faculty"]["profile_pic_b64"] == ""
    fac_hdr = {"Authorization": f"Bearer {login_r.json()['token']}"}

    published = []
    orig_pub = hub.publish_faculty

    def capture_pub(event, slot_id="", **data):
        published.append((event, slot_id, data))
        return orig_pub(event, slot_id, **data)

    monkeypatch.setattr(hub, "publish_faculty", capture_pub)

    # Reject invalid image format
    bad = client.patch(
        "/api/faculty/profile",
        headers=fac_hdr,
        json={"profile_pic_b64": "https://evil.example/a.png"},
    )
    assert bad.status_code == 400

    # Reject oversized payload (> 500_000 chars)
    too_big = "data:image/png;base64," + ("A" * 500_010)
    big_res = client.patch(
        "/api/faculty/profile",
        headers=fac_hdr,
        json={"profile_pic_b64": too_big},
    )
    assert big_res.status_code == 413

    # Upload valid PNG avatar
    up = client.patch(
        "/api/faculty/profile",
        headers=fac_hdr,
        json={"profile_pic_b64": TINY_PNG_B64},
    )
    assert up.status_code == 200, up.text
    assert up.json()["user"]["profile_pic_b64"] == TINY_PNG_B64
    assert any(
        ev == "faculty_profile_changed" and data.get("email") == fac_email
        for ev, _, data in published
    )
    assert any(
        ev == "faculty_users_changed" and data.get("email") == fac_email
        for ev, _, data in published
    )

    # DB persistence check via /api/faculty/me, /api/faculty/login, and /api/faculty/users
    me = client.get("/api/faculty/me", headers=fac_hdr)
    assert me.status_code == 200
    assert me.json()["profile_pic_b64"] == TINY_PNG_B64

    relogin = client.post(
        "/api/faculty/login", json={"email": fac_email, "password": fac_pw}
    )
    assert relogin.status_code == 200
    assert relogin.json()["faculty"]["profile_pic_b64"] == TINY_PNG_B64

    users_list = client.get("/api/faculty/users", headers=admin_hdr)
    assert users_list.status_code == 200
    row = next(u for u in users_list.json()["users"] if u["email"] == fac_email)
    assert row["profile_pic_b64"] == TINY_PNG_B64

    # Remove avatar and verify removal across endpoints
    rem = client.patch(
        "/api/faculty/profile",
        headers=fac_hdr,
        json={"profile_pic_b64": ""},
    )
    assert rem.status_code == 200
    assert rem.json()["user"]["profile_pic_b64"] == ""
    me_after = client.get("/api/faculty/me", headers=fac_hdr)
    assert me_after.json()["profile_pic_b64"] == ""

    # Delete user also deletes avatar from system_settings
    client.patch(
        "/api/faculty/profile",
        headers=fac_hdr,
        json={"profile_pic_b64": TINY_PNG_B64},
    )
    del_r = client.delete(f"/api/faculty/users/{fac_email}", headers=admin_hdr)
    assert del_r.status_code == 200
    assert repo.select("system_settings", {"key": f"faculty_avatar:{fac_email}"}) == []


def test_student_profile_pic_and_directory_realtime_sync(client, monkeypatch):
    admin_hdr = _admin_headers(client)
    roll = "AV2026001"
    stu_pw = "StudentPic#2026"

    repo.delete("academic_students", {"roll_number": roll})

    # Faculty creates student in directory
    r_create = client.post(
        "/api/faculty/students",
        headers=admin_hdr,
        json={
            "roll_number": roll,
            "full_name": "Initial Student",
            "year": "2nd Year",
            "department": "Computer Science & AI",
            "section": "A",
            "email": "av2026001@example.test",
            "password": stu_pw,
        },
    )
    assert r_create.status_code == 200, r_create.text

    # Create an exam slot & enroll candidate so slot views reflect directory changes
    slot_res = client.post(
        "/api/faculty/slots",
        headers=admin_hdr,
        json={
            "exam_lab_id": "AVATAR-SYNC-01",
            "exam_title": "Avatar Sync Verification Lab",
            "subject_code": "CS201",
            "subject_name": "Data Structures",
            "faculty_in_charge": "Dr. Test Faculty",
            "target_year": "2nd Year",
            "duration_minutes": 60,
            "entry_password": "SlotEntry#99",
            "viva_password": "Viva#99",
            "finish_password": "Finish#99",
            "num_sets": 1,
        },
    )
    assert slot_res.status_code == 200, slot_res.text
    slot_id = slot_res.json()["slot"]["id"]

    enr = client.post(
        f"/api/faculty/slots/{slot_id}/candidates",
        headers=admin_hdr,
        json={"roll_number": roll, "full_name": "Initial Student", "assigned_set": "SET_A"},
    )
    assert enr.status_code == 200, enr.text

    # Student logs into Student Portal
    s_login = client.post(
        "/api/student/portal-login",
        json={"identifier": roll, "password": stu_pw},
    )
    assert s_login.status_code == 200, s_login.text
    stu_hdr = {"Authorization": f"Bearer {s_login.json()['token']}"}

    published = []
    orig_pub = hub.publish_faculty

    def capture_pub(event, sid="", **data):
        published.append((event, sid, data))
        return orig_pub(event, sid, **data)

    monkeypatch.setattr(hub, "publish_faculty", capture_pub)

    # Student uploads profile photo
    up = client.post(
        "/api/student/portal/profile",
        headers=stu_hdr,
        json={"profile_pic_b64": TINY_PNG_B64},
    )
    assert up.status_code == 200, up.text
    assert up.json()["profile_pic_b64"] == TINY_PNG_B64
    assert any(
        ev == "directory_changed" and data.get("roll_number") == roll
        for ev, _, data in published
    )

    # Student Portal endpoints reflect photo immediately
    assert client.get("/api/student/portal/profile", headers=stu_hdr).json()["profile_pic_b64"] == TINY_PNG_B64
    assert client.get("/api/student/portal/exams", headers=stu_hdr).json()["student"]["profile_pic_b64"] == TINY_PNG_B64

    # Faculty Directory, Slot Candidates, and Candidate Drawer all reflect photo in real time
    dir_students = client.get("/api/faculty/students", headers=admin_hdr).json()["students"]
    dir_row = next(s for s in dir_students if s["roll_number"] == roll)
    assert dir_row["profile_pic_b64"] == TINY_PNG_B64

    slot_cands = client.get(f"/api/faculty/slots/{slot_id}/candidates", headers=admin_hdr).json()["candidates"]
    cand_row = next(c for c in slot_cands if c["roll_number"] == roll)
    assert cand_row["profile_pic_b64"] == TINY_PNG_B64

    cand_detail = client.get(f"/api/faculty/slots/{slot_id}/candidates/{roll}/files", headers=admin_hdr).json()
    assert cand_detail["candidate"]["profile_pic_b64"] == TINY_PNG_B64

    # Faculty edits student name WITHOUT sending profile_pic_b64 -> photo MUST be preserved, name syncs to candidate!
    published.clear()
    ed_name = client.post(
        "/api/faculty/students",
        headers=admin_hdr,
        json={
            "roll_number": roll,
            "full_name": "Updated Student Name",
            "year": "2nd Year",
            "department": "Computer Science & AI",
            "section": "A",
            "email": "av2026001@example.test",
            "password": stu_pw,
        },
    )
    assert ed_name.status_code == 200, ed_name.text
    assert ed_name.json()["student"]["profile_pic_b64"] == TINY_PNG_B64
    assert any(ev == "directory_changed" and data.get("roll_number") == roll for ev, _, data in published)
    assert any(ev == "candidate_changed" and sid == slot_id for ev, sid, _ in published)

    slot_cands2 = client.get(f"/api/faculty/slots/{slot_id}/candidates", headers=admin_hdr).json()["candidates"]
    cand_row2 = next(c for c in slot_cands2 if c["roll_number"] == roll)
    assert cand_row2["full_name"] == "Updated Student Name"
    assert cand_row2["profile_pic_b64"] == TINY_PNG_B64

    # Faculty updates photo directly in Edit modal -> Student Portal sees new JPEG immediately
    ed_pic = client.post(
        "/api/faculty/students",
        headers=admin_hdr,
        json={
            "roll_number": roll,
            "full_name": "Updated Student Name",
            "year": "2nd Year",
            "department": "Computer Science & AI",
            "section": "A",
            "email": "av2026001@example.test",
            "password": stu_pw,
            "profile_pic_b64": TINY_JPEG_B64,
        },
    )
    assert ed_pic.status_code == 200, ed_pic.text
    assert ed_pic.json()["student"]["profile_pic_b64"] == TINY_JPEG_B64
    assert client.get("/api/student/portal/exams", headers=stu_hdr).json()["student"]["profile_pic_b64"] == TINY_JPEG_B64

    # Cleanup
    client.delete(f"/api/faculty/slots/{slot_id}", headers=admin_hdr)
    client.delete(f"/api/faculty/students/{roll}", headers=admin_hdr)


def test_branding_update_publishes_realtime_event(client, monkeypatch):
    admin_hdr = _admin_headers(client)
    published = []
    orig_pub = hub.publish_faculty

    def capture_pub(event, sid="", **data):
        published.append((event, sid, data))
        return orig_pub(event, sid, **data)

    monkeypatch.setattr(hub, "publish_faculty", capture_pub)
    res = client.put(
        "/api/faculty/settings/branding",
        headers=admin_hdr,
        json={"short_name": "SYNC-TEST"},
    )
    assert res.status_code == 200, res.text
    assert any(ev == "branding_updated" and (data.get("branding") or {}).get("short_name") == "SYNC-TEST" for ev, _, data in published)


def test_system_health_lists_all_languages_and_dynamic_uptime(client):
    admin_hdr = _admin_headers(client)
    pub_langs = client.get("/api/public/languages")
    assert pub_langs.status_code == 200
    pub_map = {item["id"]: item for item in pub_langs.json()["languages"]}

    sys_res = client.get("/api/faculty/system", headers=admin_hdr)
    assert sys_res.status_code == 200, sys_res.text
    sys_body = sys_res.json()
    assert isinstance(sys_body.get("uptime_seconds"), int)
    assert sys_body["uptime_seconds"] >= 0

    sys_map = {item["id"]: item for item in sys_body.get("languages", [])}
    expected_ids = {
        "python",
        "c",
        "cpp",
        "java",
        "javascript",
        "typescript",
        "html",
        "css",
        "react",
        "go",
        "rust",
        "php",
        "ruby",
        "r",
        "bash",
        "sql",
    }
    assert expected_ids.issubset(set(pub_map.keys()))
    assert expected_ids.issubset(set(sys_map.keys()))
    for web_id in ("html", "css", "react"):
        assert sys_map[web_id]["available"] is True
        assert sys_map[web_id].get("mode") == "preview"

