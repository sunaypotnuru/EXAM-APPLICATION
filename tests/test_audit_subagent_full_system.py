"""
===============================================================================
COMPREHENSIVE FULL-STACK SYSTEM & INTEGRATION AUDIT TEST SUITE
===============================================================================
Audits and verifies:
1. Student Portal layout, top question strip, center editor, live preview tab,
   terminal execution, visualizer & polyglot artifact detection.
2. WebSockets & bidirectional connectivity between student and faculty portals:
   - CandidateDrawer actions (Lock/Unlock, Viva Pause/Resume, Time Extension, Message)
   - Emergency Evacuation (releasing workstation lockdown while preserving code)
   - Candidate Resumption & Unsubmit flow
   - Sealed submission verification and auto-grading evaluation
3. Polyglot Artifact Detection:
   - Image and report generation (PNG, SVG, HTML)
   - Scanning, metadata validation, Bearer & Query-token retrieval via /api/student/artifacts
   - Traversal and security boundaries
===============================================================================
"""

import os
import uuid
import pytest
from conftest import auth, student_login
from exam_service import service
from main_state import presence
import polyglot_sandbox as ps


@pytest.fixture
def audit_system_env(client, fac):
    """Provisions a dedicated full-stack audit slot and enrolled students."""
    uid = uuid.uuid4().hex[:6].upper()
    lab_id = f"UAI-AUDIT-{uid}"
    roll_stu = f"STU_{uid}"
    roll_peer = f"PEER_{uid}"

    # Enroll students
    for roll, name in [
        (roll_stu, f"Audit Student {uid}"),
        (roll_peer, f"Peer Student {uid}"),
    ]:
        client.post(
            "/api/faculty/students",
            headers=fac,
            json={
                "roll_number": roll,
                "full_name": name,
                "year": "3rd Year",
                "password": "pw-audit-student",
            },
        )

    # Create slot with question paper & auto-grading test cases
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": lab_id,
            "exam_title": f"Full-Stack Audit Exam {uid}",
            "subject_id": "sub-audit-01",
            "faculty_in_charge": "Dr. System Auditor",
            "target_year": "3rd Year",
            "entry_password": "enter-audit-pw",
            "viva_password": "viva-audit-pw",
            "finish_password": "finish-audit-pw",
            "duration_mins": 60,
            "num_sets": 1,
            "sql_dialect": "sqlite",
            "max_violations": 20,
            "auto_enroll": True,
        },
    )
    assert r.status_code == 200, r.text
    slot = r.json()["slot"]

    # Configure questions with test cases
    paper_res = client.put(
        f"/api/faculty/slots/{slot['id']}/papers/SET_A",
        headers=fac,
        json={
            "title": "Data Structures & Visual Computing Audit",
            "description": "Implement a data pipeline and generate analysis plots and a web dashboard.",
            "starter_code": "# Welcome to the exam\nprint('Starter ready')\n",
            "starter_filename": "main.py",
            "files": [
                {
                    "file_path": "main.py",
                    "file_content": "# Starter\nprint('Hello Audit')\n",
                    "read_only": False,
                },
                {
                    "file_path": "instructions.txt",
                    "file_content": "Read all guidelines carefully.",
                    "read_only": True,
                },
            ],
            "test_cases": [
                {
                    "id": f"tc-pub-{uid}",
                    "name": "Sample Public Case",
                    "stdin": "5\n",
                    "expected_output": "25",
                    "marks": 5,
                    "hidden": False,
                    "entry_file": "solution.py",
                },
                {
                    "id": f"tc-hid-{uid}",
                    "name": "Hidden Evaluation Case",
                    "stdin": "10\n",
                    "expected_output": "100",
                    "marks": 10,
                    "hidden": True,
                    "entry_file": "solution.py",
                },
            ],
        },
    )
    assert paper_res.status_code == 200

    # Launch slot
    launch_res = client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac)
    assert launch_res.status_code == 200

    return {
        "slot_id": slot["id"],
        "lab_id": slot["exam_lab_id"],
        "roll": roll_stu,
        "peer_roll": roll_peer,
        "entry_pw": "enter-audit-pw",
        "viva_pw": "viva-audit-pw",
        "finish_pw": "finish-audit-pw",
    }


def test_student_portal_full_lifecycle_and_editor_features(
    client, fac, audit_system_env
):
    """
    Verifies:
    1. Student authentication, state initialization, question paper retrieval.
    2. File creation, updating, renaming, deleting, and draft auto-recovery.
    3. Read-only starter file protection.
    """
    env = audit_system_env
    lab_id = env["lab_id"]
    roll = env["roll"]

    # 1. Login to slot
    login_res = student_login(
        client, lab_id, roll, "pw-audit-student", entry=env["entry_pw"]
    )
    assert login_res.status_code == 200
    token = login_res.json()["token"]
    h = auth(login_res)

    # 2. Before starting, paper is blocked
    assert client.get("/api/student/paper", headers=h).status_code == 403

    # 3. Start exam
    start_res = client.post("/api/student/start", headers=h)
    assert start_res.status_code == 200
    state = start_res.json()
    assert state["status"] == "ACTIVE"
    assert state["assigned_set"] == "SET_A"

    # 4. Fetch question paper: visible tests included, hidden tests scrubbed
    paper = client.get("/api/student/paper", headers=h).json()
    assert paper["title"] == "Data Structures & Visual Computing Audit"
    assert len(paper["test_cases"]) == 2
    pub_tc = next(t for t in paper["test_cases"] if not t["hidden"])
    hid_tc = next(t for t in paper["test_cases"] if t["hidden"])
    assert pub_tc["stdin"] == "5\n"
    assert "expected_output" not in hid_tc
    assert "stdin" not in hid_tc

    # 5. Provided starter files verification
    files_res = client.get("/api/student/files", headers=h).json()
    file_map = {f["file_path"]: f for f in files_res["files"]}
    assert "main.py" in file_map
    assert "instructions.txt" in file_map
    assert "instructions.txt" in files_res["read_only"]

    # 6. Read-only deletion rejected
    del_ro = client.post(
        "/api/student/files/delete", headers=h, json={"file_path": "instructions.txt"}
    )
    assert del_ro.status_code == 403

    # 7. Create, save, and rename working solution files
    client.put(
        "/api/student/files",
        headers=h,
        json={
            "files": [
                {
                    "file_path": "solution.py",
                    "file_content": "n = int(input())\nprint(n * n)\n",
                },
                {"file_path": "temp_notes.txt", "file_content": "notes to be renamed"},
            ],
            "keystrokes": 42,
        },
    )

    rename_res = client.post(
        "/api/student/files/rename",
        headers=h,
        json={
            "old_path": "temp_notes.txt",
            "new_path": "final_notes.txt",
        },
    )
    assert rename_res.status_code == 200

    # Verify updated drafts list
    fresh_files = client.get("/api/student/files", headers=h).json()["files"]
    fresh_map = {f["file_path"]: f["file_content"] for f in fresh_files}
    assert "final_notes.txt" in fresh_map
    assert "temp_notes.txt" not in fresh_map
    assert "solution.py" in fresh_map

    # 8. Run student code and sample test cases
    run_res = client.post(
        "/api/student/run",
        headers=h,
        json={"entry_file": "solution.py", "stdin": "5\n"},
    ).json()
    assert run_res["exit_code"] == 0
    assert run_res["stdout"].strip() == "25"

    sample_tests = client.post("/api/student/tests/run", headers=h, json={}).json()
    assert sample_tests["score"] == 5
    assert sample_tests["max_score"] == 5


def test_polyglot_artifacts_detection_and_viewer(client, fac, audit_system_env):
    """
    Verifies:
    1. Multi-language/polyglot artifact generation (Python, HTML, SVG, PNG).
    2. Endpoint /api/student/artifacts detects new files in candidate workspace.
    3. Bearer & Query-token artifact download for <img> and <iframe> previews.
    4. Path traversal and unviewable artifact extension blocking.
    """
    env = audit_system_env
    h = auth(
        student_login(
            client,
            env["lab_id"],
            env["roll"],
            "pw-audit-student",
            entry=env["entry_pw"],
        )
    )
    # Artifacts are blocked before the exam is started
    assert client.get("/api/student/artifacts", headers=h).status_code == 403
    assert client.post("/api/student/start", headers=h).status_code == 200

    slot_id = env["slot_id"]
    roll = env["roll"]
    wdir = ps.workspace_dir(slot_id, roll)
    wdir.mkdir(parents=True, exist_ok=True)

    # 1. Simulate Python Matplotlib generating plot_1.png
    plot_file = wdir / "plot_1.png"
    plot_file.write_bytes(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02\x08\x06\x00\x00\x00\x72\xb6\x0d$"
    )

    # 2. Simulate vector chart SVG artifact
    svg_file = wdir / "chart_distribution.svg"
    svg_file.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100"><circle cx="50" cy="50" r="40" fill="green"/></svg>',
        encoding="utf-8",
    )

    # 3. Simulate HTML dashboard artifact
    html_file = wdir / "report.html"
    html_file.write_text(
        "<!DOCTYPE html><html><head><title>Dashboard</title></head><body><h2>Audit Visualizer</h2></body></html>",
        encoding="utf-8",
    )

    # 4. Also write binary and source files that should NOT be returned as visual artifacts
    (wdir / "raw_data.bin").write_bytes(b"\x00\x01\x02\x03")
    (wdir / "script.py").write_text("print('test')", encoding="utf-8")

    # Fetch artifacts
    art_res = client.get("/api/student/artifacts", headers=h)
    assert art_res.status_code == 200
    artifacts = art_res.json()["artifacts"]

    art_names = {a["name"]: a for a in artifacts}
    assert "plot_1.png" in art_names
    assert "chart_distribution.svg" in art_names
    assert "report.html" in art_names
    assert "raw_data.bin" not in art_names
    assert "script.py" not in art_names

    # Check mime types and metadata
    assert art_names["plot_1.png"]["type"] == "image"
    assert art_names["plot_1.png"]["mime"] == "image/png"
    assert art_names["chart_distribution.svg"]["type"] == "image"
    assert art_names["chart_distribution.svg"]["mime"] == "image/svg+xml"
    assert art_names["report.html"]["type"] == "html"
    assert art_names["report.html"]["mime"] == "text/html"

    # Query token authentication for <img> tag preview
    login_info = student_login(
        client, env["lab_id"], roll, "pw-audit-student", entry=env["entry_pw"]
    ).json()
    stu_token = login_info["token"]

    img_get = client.get(f"/api/student/artifacts/plot_1.png?token={stu_token}")
    assert img_get.status_code == 200
    assert img_get.headers["content-type"] == "image/png"
    assert img_get.content.startswith(b"\x89PNG")

    svg_get = client.get(
        f"/api/student/artifacts/chart_distribution.svg?token={stu_token}"
    )
    assert svg_get.status_code == 200
    assert "image/svg+xml" in svg_get.headers["content-type"]

    html_get = client.get(f"/api/student/artifacts/report.html?token={stu_token}")
    assert html_get.status_code == 200
    assert "text/html" in html_get.headers["content-type"]
    assert "Content-Security-Policy" in html_get.headers

    # Path traversal protection
    traversal = client.get(
        f"/api/student/artifacts/..%2F..%2Fetc/passwd?token={stu_token}"
    )
    assert traversal.status_code in (400, 403, 404)


def test_faculty_candidate_drawer_bidirectional_controls(client, fac, audit_system_env):
    """
    Verifies:
    1. Faculty CandidateDrawer actions: Lock/Unlock, Viva Pause/Resume, Time Extension, Message.
    2. Emergency Workstation Evacuation:
       - Frees client lockdown hooks and clears session
       - Preserves all code drafts safely on server
       - Allows candidate to re-login and resume without loss of work
    3. Auto-grading evaluation and unsubmission.
    """
    env = audit_system_env
    slot_id = env["slot_id"]
    roll = env["roll"]
    h = auth(
        student_login(
            client, env["lab_id"], roll, "pw-audit-student", entry=env["entry_pw"]
        )
    )
    assert client.post("/api/student/start", headers=h).status_code == 200

    # Save a working solution
    client.put(
        "/api/student/files",
        headers=h,
        json={
            "files": [
                {
                    "file_path": "solution.py",
                    "file_content": "n = int(input())\nprint(n * n)\n",
                }
            ],
            "keystrokes": 50,
        },
    )

    # 1. Faculty Locks Candidate
    lock_res = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/{roll}/lock",
        headers=fac,
        json={"reason": "Suspicious application window"},
    )
    assert lock_res.status_code == 200
    assert lock_res.json()["candidate"]["is_locked"] is True

    # Student cannot save while locked (returns 423 Locked)
    save_blocked = client.put(
        "/api/student/files",
        headers=h,
        json={"files": [{"file_path": "solution.py", "file_content": "hacked"}]},
    )
    assert save_blocked.status_code == 423

    # Faculty Unlocks Candidate
    unlock_res = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/{roll}/unlock", headers=fac
    )
    assert unlock_res.status_code == 200
    assert unlock_res.json()["candidate"]["is_locked"] is False

    # 2. Viva Pause & Resume
    pause_res = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/{roll}/pause", headers=fac
    )
    assert pause_res.status_code == 200
    assert pause_res.json()["candidate"]["is_paused"] is True

    resume_res = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/{roll}/resume", headers=fac
    )
    assert resume_res.status_code == 200
    assert resume_res.json()["candidate"]["is_paused"] is False

    # 3. Time Extension
    ext_res = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/{roll}/extend",
        headers=fac,
        json={"minutes": 15},
    )
    assert ext_res.status_code == 200

    # 4. Message delivery
    msg_res = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/{roll}/message",
        headers=fac,
        json={"message": "Please explain your algorithm."},
    )
    assert msg_res.status_code == 200
    stu_msgs = client.get("/api/student/messages", headers=h).json()["messages"]
    assert any("Please explain your algorithm" in m["message"] for m in stu_msgs)

    # 5. Emergency Workstation Evacuation
    evac_res = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/{roll}/evacuate",
        headers=fac,
        json={"reason": "Student laptop motherboard overheated and froze"},
    )
    assert evac_res.status_code == 200
    evac_cand = evac_res.json()["candidate"]
    assert evac_cand["agent_info"]["evacuated"] is True
    assert presence.is_evacuated(slot_id, roll) is True

    # Verify student drafts remain completely intact
    faculty_files = client.get(
        f"/api/faculty/slots/{slot_id}/candidates/{roll}/files", headers=fac
    ).json()
    sol = next(f for f in faculty_files["files"] if f["file_path"] == "solution.py")
    assert "print(n * n)" in sol["file_content"]

    # 6. Candidate seamless re-login from backup workstation
    relogin = student_login(
        client, env["lab_id"], roll, "pw-audit-student", entry=env["entry_pw"]
    )
    assert relogin.status_code == 200
    h_new = auth(relogin)
    assert relogin.json()["state"]["status"] == "ACTIVE"
    # Evacuation flag cleared on fresh login
    assert presence.is_evacuated(slot_id, roll) is False

    # 7. Student Submits Exam
    sub_res = client.post(
        "/api/student/submit",
        headers=h_new,
        json={
            "password": env["finish_pw"],
            "files": [
                {
                    "file_path": "solution.py",
                    "file_content": "n = int(input())\nprint(n * n)\n",
                }
            ],
        },
    )
    assert sub_res.status_code == 200
    sub_data = sub_res.json()
    assert sub_data["success"] is True
    assert "hmac_signature" in sub_data

    # 8. Faculty evaluates candidate submission (Auto-grading)
    eval_res = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/{roll}/evaluate", headers=fac
    )
    assert eval_res.status_code == 200
    report = eval_res.json()
    # 5 marks (public) + 10 marks (hidden) = 15 total marks
    assert report["score"] == 15
    assert report["max_score"] == 15
    assert len(report["results"]) == 2
    assert all(r["passed"] for r in report["results"])

    # 9. Faculty Unsubmits Candidate (e.g. granted permission to fix minor detail)
    unsub_res = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/{roll}/unsubmit", headers=fac
    )
    assert unsub_res.status_code == 200
    assert unsub_res.json()["candidate"]["status"] == "ACTIVE"

    # Candidate re-logs in and resumes ACTIVE exam
    resume_login = student_login(
        client, env["lab_id"], roll, "pw-audit-student", entry=env["entry_pw"]
    )
    assert resume_login.status_code == 200
    fresh_state = resume_login.json()["state"]
    assert fresh_state["status"] == "ACTIVE"


def test_code_completion_slot_toggle_and_student_state(client, fac):
    """Verify code completion on/off toggle during slot creation, updates, and student state."""
    uid = uuid.uuid4().hex[:6].upper()
    roll = f"CC_STU_{uid}"
    client.post(
        "/api/faculty/students",
        headers=fac,
        json={
            "roll_number": roll,
            "full_name": f"Code Completion Tester {uid}",
            "year": "3rd Year",
            "password": "pw-test",
        },
    )

    # 1. Create slot with code completion DISABLED
    res = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": f"UAI-CC-OFF-{uid}",
            "exam_title": "Strict Exam Without Autocomplete",
            "faculty_in_charge": "Prof. Strict",
            "target_year": "3rd Year",
            "entry_password": "pw-entry-1",
            "viva_password": "pw-viva-1",
            "finish_password": "pw-finish-1",
            "num_sets": 1,
            "allow_code_completion": False,
            "rolls": [roll],
        },
    )
    assert res.status_code == 200
    slot_id = res.json()["slot"]["id"]
    lab_id = res.json()["slot"]["exam_lab_id"]

    # Configure question paper so slot can launch
    paper = client.put(
        f"/api/faculty/slots/{slot_id}/papers/SET_A",
        headers=fac,
        json={
            "title": "Strict Paper",
            "description": "Solve without code completion assistance.",
        },
    )
    assert paper.status_code == 200

    # Launch slot
    launch = client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac)
    assert launch.status_code == 200

    # Student logs in and checks slot policy
    login_res = student_login(client, lab_id, roll, "pw-test", entry="pw-entry-1")
    assert login_res.status_code == 200
    state = login_res.json()["state"]
    assert state["slot"]["allow_code_completion"] is False

    # 2. Faculty enables code completion via slot update
    up = client.put(
        f"/api/faculty/slots/{slot_id}",
        headers=fac,
        json={
            "faculty_in_charge": "Prof. Helpful",
            "allow_code_completion": True,
        },
    )
    assert up.status_code == 200
    slot_detail = up.json().get("slot", up.json())
    assert slot_detail["allow_code_completion"] is True

    # Check student state reflects the update
    token = login_res.json()["token"]
    st_res = client.get(
        "/api/student/state", headers={"Authorization": f"Bearer {token}"}
    )
    assert st_res.status_code == 200
    assert st_res.json()["slot"]["allow_code_completion"] is True


def test_invigilator_rbac_and_exam_duties_portal(client, fac):
    """Verify Invigilator vs Faculty vs Super Admin RBAC and 'My Exam Duties' filtering."""
    uid = uuid.uuid4().hex[:6].lower()
    invig_email = f"invig_{uid}@exam.test"
    invig_pw = "ProctorSecret#2026"

    # 1. Create INVIGILATOR user via Super Admin
    cu = client.post(
        "/api/faculty/users",
        headers=fac,
        json={
            "email": invig_email,
            "password": invig_pw,
            "full_name": f"Chief Proctor {uid}",
            "role": "INVIGILATOR",
            "department": "Computer Science & AI",
        },
    )
    assert cu.status_code == 200

    # 2. Log in as the new INVIGILATOR
    linvig = client.post(
        "/api/faculty/login", json={"email": invig_email, "password": invig_pw}
    )
    assert linvig.status_code == 200
    invig_headers = {"Authorization": f"Bearer {linvig.json()['token']}"}
    assert linvig.json()["faculty"]["role"] == "INVIGILATOR"

    # 3. Create two slots as Super Admin:
    # Slot A: assigned to invigilator
    slot_a_res = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": f"UAI-DUTY-A-{uid.upper()}",
            "exam_title": "Assigned Examination Slot",
            "faculty_in_charge": "Prof. Chief Auditor",
            "target_year": "3rd Year",
            "entry_password": "pw-entry-a",
            "viva_password": "pw-viva-a",
            "finish_password": "pw-finish-a",
            "num_sets": 1,
            "assigned_invigilators": [invig_email],
        },
    )
    assert slot_a_res.status_code == 200
    slot_a_id = slot_a_res.json()["slot"]["id"]

    # Slot B: NOT assigned to invigilator
    slot_b_res = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": f"UAI-DUTY-B-{uid.upper()}",
            "exam_title": "Unassigned Other Exam Slot",
            "faculty_in_charge": "Prof. Other Auditor",
            "target_year": "3rd Year",
            "entry_password": "pw-entry-b",
            "viva_password": "pw-viva-b",
            "finish_password": "pw-finish-b",
            "num_sets": 1,
            "assigned_invigilators": ["other_proctor@exam.test"],
        },
    )
    assert slot_b_res.status_code == 200
    slot_b_id = slot_b_res.json()["slot"]["id"]

    # 4. Super Admin sees both slots
    admin_slots = client.get("/api/faculty/slots", headers=fac).json()["slots"]
    admin_slot_ids = {s["id"] for s in admin_slots}
    assert slot_a_id in admin_slot_ids
    assert slot_b_id in admin_slot_ids

    # 5. Invigilator sees ONLY Slot A ("My Exam Duties")
    invig_slots = client.get("/api/faculty/slots", headers=invig_headers).json()[
        "slots"
    ]
    invig_slot_ids = {s["id"] for s in invig_slots}
    assert slot_a_id in invig_slot_ids
    assert slot_b_id not in invig_slot_ids

    # 6. Verify RBAC protections:
    # Invigilator cannot delete slots
    del_res = client.delete(f"/api/faculty/slots/{slot_a_id}", headers=invig_headers)
    assert del_res.status_code in (401, 403)


def test_candidate_drawer_direct_grading_and_viva_marks(client, fac, audit_system_env):
    """Verify CandidateDrawer direct grading workflow: test execution, manual marks, and remarks."""
    env = audit_system_env
    slot_id = env["slot_id"]
    roll = env["roll"]

    # Student logs in and starts exam
    login_res = student_login(
        client, env["lab_id"], roll, "pw-audit-student", entry=env["entry_pw"]
    )
    assert login_res.status_code == 200
    st_token = login_res.json()["token"]
    st_head = {"Authorization": f"Bearer {st_token}"}

    # Start exam (REGISTERED -> ACTIVE)
    start_res = client.post("/api/student/start", headers=st_head)
    assert start_res.status_code == 200

    # Save student code file
    save_res = client.put(
        "/api/student/files",
        headers=st_head,
        json={
            "files": [
                {
                    "file_path": "solution.py",
                    "file_content": "import sys\nline = sys.stdin.read().strip()\nif line:\n    print(int(line) ** 2)\n",
                    "is_directory": False,
                }
            ],
            "keystrokes": 20,
        },
    )
    assert save_res.status_code == 200

    # Student submits final exam
    sub_res = client.post(
        "/api/student/submit", headers=st_head, json={"password": env["finish_pw"]}
    )
    assert sub_res.status_code == 200

    # 1. Faculty checks candidate files and submission via cand_files endpoint
    cand_info = client.get(
        f"/api/faculty/slots/{slot_id}/candidates/{roll}/files", headers=fac
    )
    assert cand_info.status_code == 200
    data = cand_info.json()
    assert data["candidate"]["status"] == "SUBMITTED"
    assert data["submission"] is not None
    assert data["submission"]["roll_number"] == roll

    # 2. Faculty saves marks and viva feedback (simulating CandidateDrawer 'Save Marks')
    marks_res = client.put(
        f"/api/faculty/slots/{slot_id}/candidates/{roll}/marks",
        headers=fac,
        json={
            "faculty_marks": 19.5,
            "faculty_remarks": "Excellent Python code structure; answered viva questions on time complexity correctly.",
        },
    )
    assert marks_res.status_code == 200
    updated_sub = marks_res.json()["submission"]
    assert updated_sub["faculty_marks"] == 19.5
    assert "time complexity" in updated_sub["faculty_remarks"]

    # 3. Verify cand_files returns the updated marks
    refreshed = client.get(
        f"/api/faculty/slots/{slot_id}/candidates/{roll}/files", headers=fac
    )
    assert refreshed.status_code == 200
    ref_sub = refreshed.json()["submission"]
    assert ref_sub["faculty_marks"] == 19.5
    assert ref_sub["faculty_remarks"] == updated_sub["faculty_remarks"]
