import pytest
from datetime import datetime, timezone
from main import repo, service, _results_rows


def test_faculty_grading_records_exact_timestamp_and_actor(client):
    """Verify that when faculty awards marks, exact date/time (graded_at) and actor (graded_by) are persisted."""
    # 1. Login as super admin
    admin_login = client.post(
        "/api/faculty/login",
        json={"email": "admin@example.test", "password": "TestAdmin#2026"},
    )
    assert admin_login.status_code == 200
    admin_hdr = {"Authorization": f"Bearer {admin_login.json()['token']}"}

    # 2. Create slot
    slot_res = client.post(
        "/api/faculty/slots",
        json={
            "exam_title": "Timestamp Audit Lab Exam",
            "exam_lab_id": "TS_AUDIT_LAB_01",
            "subject_name": "Database Systems",
            "faculty_in_charge": "Dr. Audit Professor",
            "entry_password": "entry123",
            "viva_password": "viva123",
            "finish_password": "finish123",
            "duration_mins": 60,
            "target_year": "3rd Year",
        },
        headers=admin_hdr,
    )
    assert slot_res.status_code == 200, slot_res.text
    slot_id = slot_res.json()["slot"]["id"]

    # 3. Add student & candidate
    client.post(
        "/api/faculty/students",
        json={
            "roll_number": "21CS999",
            "full_name": "Audit Test Student",
            "year": "3rd Year",
            "department": "Computer Science & AI",
            "password": "student_pass_123",
        },
        headers=admin_hdr,
    )

    add_cand = client.post(
        f"/api/faculty/slots/{slot_id}/candidates",
        json={
            "roll_number": "21CS999",
            "full_name": "Audit Test Student",
            "password": "student_pass_123",
            "assigned_set": "SET_A",
        },
        headers=admin_hdr,
    )
    assert add_cand.status_code == 200

    # 4. Launch slot
    client.post(f"/api/faculty/slots/{slot_id}/launch", headers=admin_hdr)

    # 5. Start candidate and force-submit
    cand = service.get_candidate(slot_id, "21CS999")
    service.start_exam(slot_res.json()["slot"], cand)

    force_sub = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/21CS999/force-submit",
        json={"reason": "Force submit for grading audit test"},
        headers=admin_hdr,
    )
    assert force_sub.status_code == 200, force_sub.text

    # Verify initial submission has empty graded_at
    subs = service.submissions(slot_id)
    assert len(subs) >= 1
    sub = [s for s in subs if s["roll_number"] == "21CS999"][0]
    assert sub.get("graded_at") is None
    assert sub.get("graded_by") == ""

    # 6. Faculty grades the submission
    grade_res = client.put(
        f"/api/faculty/slots/{slot_id}/candidates/21CS999/marks",
        json={
            "faculty_marks": 24.5,
            "faculty_remarks": "Excellent code structure and logic.",
        },
        headers=admin_hdr,
    )
    assert grade_res.status_code == 200, grade_res.text
    data = grade_res.json()
    assert data["submission"]["faculty_marks"] == 24.5
    assert (
        data["submission"]["faculty_remarks"] == "Excellent code structure and logic."
    )
    assert data["submission"]["graded_at"] is not None
    assert data["submission"]["graded_by"] == "admin@example.test"
    assert data["submission"]["updated_at"] is not None

    # Check that graded_at is a valid recent ISO timestamp
    graded_dt = datetime.fromisoformat(
        data["submission"]["graded_at"].replace("Z", "+00:00")
    )
    now = datetime.now(timezone.utc)
    assert abs((now - graded_dt).total_seconds()) < 60

    # 7. Verify service.submissions returns the timestamp & actor
    subs_after = service.submissions(slot_id)
    sub_after = [s for s in subs_after if s["roll_number"] == "21CS999"][0]
    assert sub_after["faculty_marks"] == 24.5
    assert sub_after["graded_at"] == data["submission"]["graded_at"]
    assert sub_after["graded_by"] == "admin@example.test"

    # 8. Verify candidate summaries view projects graded_at and graded_by
    summaries = service.candidate_summaries(slot_id)
    cand_summary = [c for c in summaries if c["roll_number"] == "21CS999"][0]
    assert cand_summary["faculty_marks"] == 24.5
    assert cand_summary["faculty_remarks"] == "Excellent code structure and logic."
    assert cand_summary["graded_at"] == data["submission"]["graded_at"]
    assert cand_summary["graded_by"] == "admin@example.test"

    # 9. Verify CSV / Excel results rows contain Graded At and Graded By headers and data
    rows = _results_rows(slot_id)
    header = rows[0]
    assert "Graded At" in header
    assert "Graded By" in header
    assert "Faculty Remarks" in header
    graded_at_idx = header.index("Graded At")
    graded_by_idx = header.index("Graded By")
    remarks_idx = header.index("Faculty Remarks")

    cand_row = [r for r in rows[1:] if r[0] == "21CS999"][0]
    assert cand_row[graded_at_idx] == data["submission"]["graded_at"]
    assert cand_row[graded_by_idx] == "admin@example.test"
    assert cand_row[remarks_idx] == "Excellent code structure and logic."


def test_faculty_password_change_timestamp(client):
    """Verify faculty password changes record password_changed_at and updated_at."""
    # 1. Login as admin to create a test faculty member
    admin_login = client.post(
        "/api/faculty/login",
        json={"email": "admin@example.test", "password": "TestAdmin#2026"},
    )
    admin_hdr = {"Authorization": f"Bearer {admin_login.json()['token']}"}

    fac_email = "prof.audit@example.test"
    fac_pw = "InitialPass#123"
    client.post(
        "/api/faculty/users",
        json={
            "email": fac_email,
            "password": fac_pw,
            "full_name": "Prof Audit",
            "role": "FACULTY",
            "department": "Computer Science & AI",
        },
        headers=admin_hdr,
    )

    # 2. Login as the new faculty member
    fac_login = client.post(
        "/api/faculty/login", json={"email": fac_email, "password": fac_pw}
    )
    assert fac_login.status_code == 200
    fac_hdr = {"Authorization": f"Bearer {fac_login.json()['token']}"}

    # 3. Faculty changes password
    new_pw = "NewSecurePass#456"
    chg = client.post(
        "/api/faculty/me/password",
        json={"current_password": fac_pw, "new_password": new_pw},
        headers=fac_hdr,
    )
    assert chg.status_code == 200

    # 4. Check DB row
    fac_rows = repo.select("faculty_users", {"email": fac_email})
    assert len(fac_rows) == 1
    assert fac_rows[0].get("password_changed_at") is not None
    assert fac_rows[0].get("updated_at") is not None

    chg_dt = datetime.fromisoformat(
        fac_rows[0]["password_changed_at"].replace("Z", "+00:00")
    )
    now = datetime.now(timezone.utc)
    assert abs((now - chg_dt).total_seconds()) < 60

    # 5. Super admin resets faculty password
    reset_pw = "AdminResetPass#789"
    reset_res = client.post(
        f"/api/faculty/users/{fac_email}/reset-password",
        json={"password": reset_pw},
        headers=admin_hdr,
    )
    assert reset_res.status_code == 200

    fac_rows_after = repo.select("faculty_users", {"email": fac_email})
    assert fac_rows_after[0].get("password_changed_at") is not None
    assert (
        fac_rows_after[0]["password_changed_at"] >= fac_rows[0]["password_changed_at"]
    )


def test_student_lifecycle_timestamps(client):
    """Verify academic_students records last_login_at, password_changed_at, and updated_at."""
    admin_login = client.post(
        "/api/faculty/login",
        json={"email": "admin@example.test", "password": "TestAdmin#2026"},
    )
    admin_hdr = {"Authorization": f"Bearer {admin_login.json()['token']}"}

    # 1. Add student to academic registry
    client.post(
        "/api/faculty/students",
        json={
            "roll_number": "21CS888",
            "full_name": "Audit Student 888",
            "year": "3rd Year",
            "department": "Computer Science & AI",
            "password": "initial_student_pass",
        },
        headers=admin_hdr,
    )

    # 2. Reset student password via directory
    pw_res = client.post(
        "/api/faculty/students/21CS888/password",
        json={"password": "new_student_pass_123"},
        headers=admin_hdr,
    )
    assert pw_res.status_code == 200

    stu_row = repo.select("academic_students", {"roll_number": "21CS888"})[0]
    assert stu_row.get("password_changed_at") is not None
    assert stu_row.get("updated_at") is not None

    # 3. Create exam slot and enroll student
    slot_res = client.post(
        "/api/faculty/slots",
        json={
            "exam_title": "Student Timestamp Exam",
            "exam_lab_id": "STU_TS_EXAM_01",
            "subject_name": "Testing",
            "faculty_in_charge": "Dr. Audit Professor",
            "entry_password": "entry123",
            "viva_password": "viva",
            "finish_password": "finish",
            "duration_mins": 30,
            "target_year": "3rd Year",
        },
        headers=admin_hdr,
    )
    slot_id = slot_res.json()["slot"]["id"]

    client.post(
        f"/api/faculty/slots/{slot_id}/candidates",
        json={
            "roll_number": "21CS888",
            "full_name": "Audit Student 888",
            "password": "new_student_pass_123",
            "assigned_set": "SET_A",
        },
        headers=admin_hdr,
    )
    client.post(f"/api/faculty/slots/{slot_id}/launch", headers=admin_hdr)

    # 4. Student logs in
    login_res = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": "STU_TS_EXAM_01",
            "entry_password": "entry123",
            "roll_number": "21CS888",
            "password": "new_student_pass_123",
        },
    )
    assert login_res.status_code == 200

    # Verify last_login_at was updated on academic_students
    stu_after_login = repo.select("academic_students", {"roll_number": "21CS888"})[0]
    assert stu_after_login.get("last_login_at") is not None
    login_dt = datetime.fromisoformat(
        stu_after_login["last_login_at"].replace("Z", "+00:00")
    )
    now = datetime.now(timezone.utc)
    assert abs((now - login_dt).total_seconds()) < 60
