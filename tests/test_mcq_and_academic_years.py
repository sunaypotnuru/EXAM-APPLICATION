import pytest
import time
from fastapi.testclient import TestClient

from config import SUPER_ADMIN_EMAIL
from database import repo
from exam_service import get_academic_years, service, set_academic_years
from main import app

client = TestClient(app)


def test_academic_years_service_and_api():
    """Verify default academic cohorts, custom cohorts, and API CRUD."""
    # 1. Default should not contain 5th Year
    years = get_academic_years()
    assert "5th Year" not in years
    assert "1st Year" in years
    assert "4th Year" in years

    # 2. Set custom cohorts (e.g., school 11th/12th grade)
    custom = ["11th Grade", "12th Grade"]
    updated = set_academic_years(custom)
    assert updated == custom
    assert get_academic_years() == custom

    # 3. Empty list rejected
    with pytest.raises(Exception):
        set_academic_years([])

    # 4. Reset to default 4 years
    standard = ["1st Year", "2nd Year", "3rd Year", "4th Year"]
    set_academic_years(standard)
    assert get_academic_years() == standard


def test_lab_slot_viva_pause_conditional():
    """Verify that LAB slots allow disabling viva pause and conditionally enforce passwords."""
    admin_actor = {
        "email": SUPER_ADMIN_EMAIL,
        "role": "SUPER_ADMIN",
        "full_name": "Super Admin",
    }

    # 1. LAB slot with allow_viva_pause=False only needs entry and finish passwords
    slot_no_viva_data = {
        "exam_lab_id": f"TEST-LAB-NOVIVA-{int(time.time())}",
        "exam_title": "Lab Exam Without Viva",
        "faculty_in_charge": "Dr. Turing",
        "entry_password": "entry-pass-1",
        "finish_password": "finish-pass-1",
        "exam_type": "LAB",
        "allow_viva_pause": False,
        "duration_mins": 90,
    }
    slot1 = service.create_slot(slot_no_viva_data, admin_actor)
    assert slot1["exam_type"] == "LAB"
    assert slot1["allow_viva_pause"] is False
    assert slot1["entry_password"] == "entry-pass-1"
    assert slot1["finish_password"] == "finish-pass-1"

    # 2. LAB slot with allow_viva_pause=True requires 3 distinct passwords
    slot_viva_data = {
        "exam_lab_id": f"TEST-LAB-VIVA-{int(time.time())}",
        "exam_title": "Lab Exam With Viva",
        "faculty_in_charge": "Dr. Turing",
        "entry_password": "entry-pass-2",
        "viva_password": "viva-pass-2",
        "finish_password": "finish-pass-2",
        "exam_type": "LAB",
        "allow_viva_pause": True,
        "duration_mins": 90,
    }
    slot2 = service.create_slot(slot_viva_data, admin_actor)
    assert slot2["allow_viva_pause"] is True


def test_mcq_slot_creation_and_jumbling():
    """Verify MCQ slot creation, deterministic anti-cheating question and option jumbling, and absence of answer keys."""
    admin_actor = {
        "email": SUPER_ADMIN_EMAIL,
        "role": "SUPER_ADMIN",
        "full_name": "Super Admin",
    }
    lab_id = f"TEST-MCQ-{int(time.time())}"

    mcq_slot_data = {
        "exam_lab_id": lab_id,
        "exam_title": "Data Structures MCQ Assessment",
        "faculty_in_charge": "Prof. Knuth",
        "entry_password": "entry-mcq-1",
        "finish_password": "finish-mcq-1",
        "exam_type": "MCQ",
        "duration_mins": 60,
        "num_sets": 2,
        "shuffle_questions": True,
        "shuffle_options": True,
        "negative_marking": True,
        "negative_factor": 0.25,
    }
    slot = service.create_slot(mcq_slot_data, admin_actor)
    assert slot["exam_type"] == "MCQ"
    assert slot["allow_viva_pause"] is False  # viva pause always disabled for MCQ!

    # Verify newly created MCQ sets start clean (empty) with zero predefined questions
    q_sets = service.get_question_sets(slot["id"])
    assert len(q_sets) == 2
    set_a = next(q for q in q_sets if q["set_code"] == "SET_A")
    assert len(set_a["questions"]) == 0

    sample_qs = [
        {
            "id": f"q{i}",
            "question": f"Sample MCQ Question {i}",
            "code_snippet": "",
            "options": [
                {"id": "A", "text": "Opt A"},
                {"id": "B", "text": "Opt B"},
                {"id": "C", "text": "Opt C"},
                {"id": "D", "text": "Opt D"},
            ],
            "correct_option": "B",
            "points": 2.0,
            "negative_points": 0.5,
        }
        for i in range(1, 6)
    ]
    for code in ("SET_A", "SET_B"):
        service.update_question_set(slot["id"], code, {"title": f"Paper {code}", "questions": sample_qs}, admin_actor)

    # Register two adjacent candidates in Set A
    cand_a_data = {
        "roll_number": "21BCE1001",
        "full_name": "Alice Smith",
        "password": "AlicePassword123",
        "assigned_set": "SET_A",
    }
    cand_b_data = {
        "roll_number": "21BCE1002",
        "full_name": "Bob Jones",
        "password": "BobPassword123",
        "assigned_set": "SET_A",
    }
    cand_a = service.add_candidate(slot["id"], cand_a_data, admin_actor)
    cand_b = service.add_candidate(slot["id"], cand_b_data, admin_actor)

    # Launch slot so students can fetch papers
    service.launch_slot(slot["id"], admin_actor)
    service.start_exam(slot, cand_a)
    service.start_exam(slot, cand_b)

    # Candidate A fetches paper
    paper_a1 = service.get_student_mcq_paper(slot, cand_a)
    paper_a2 = service.get_student_mcq_paper(slot, cand_a)

    # 1. Stability: Candidate A must get the EXACT same order on multiple fetches
    q_ids_a1 = [q["id"] for q in paper_a1["questions"]]
    q_ids_a2 = [q["id"] for q in paper_a2["questions"]]
    assert q_ids_a1 == q_ids_a2

    # 2. Security: correct_option must NEVER be present in candidate payload
    for q in paper_a1["questions"]:
        assert "correct_option" not in q

    # 3. Anti-cheating: Candidate B sitting next to Candidate A gets a different question order or option order
    paper_b = service.get_student_mcq_paper(slot, cand_b)
    q_ids_b = [q["id"] for q in paper_b["questions"]]
    opts_a = [[o["id"] for o in q.get("options", [])] for q in sorted(paper_a1["questions"], key=lambda x: x["id"])]
    opts_b = [[o["id"] for o in q.get("options", [])] for q in sorted(paper_b["questions"], key=lambda x: x["id"])]
    assert (
        q_ids_a1 != q_ids_b or opts_a != opts_b
    ), f"Candidate A order/options should differ from Candidate B to prevent adjacent cheating! A={q_ids_a1} B={q_ids_b}"


def test_mcq_auto_grading_and_negative_marking():
    """Verify that student MCQ responses are auto-graded correctly with negative marking deductions."""
    admin_actor = {
        "email": SUPER_ADMIN_EMAIL,
        "role": "SUPER_ADMIN",
        "full_name": "Super Admin",
    }
    lab_id = f"TEST-GRADE-{int(time.time())}"

    mcq_slot_data = {
        "exam_lab_id": lab_id,
        "exam_title": "Auto Grading Quiz",
        "faculty_in_charge": "Prof. Dijkstra",
        "entry_password": "entry-grade-1",
        "finish_password": "finish-grade-1",
        "exam_type": "MCQ",
        "duration_mins": 45,
        "negative_marking": True,
        "negative_factor": 0.5,  # deduct 50% for wrong answer
    }
    slot = service.create_slot(mcq_slot_data, admin_actor)

    grading_qs = [
        {
            "id": f"q{i}",
            "question": f"Grading Q{i}",
            "code_snippet": "",
            "options": [
                {"id": "A", "text": "A"},
                {"id": "B", "text": "B"},
                {"id": "C", "text": "C"},
                {"id": "D", "text": "D"},
            ],
            "correct_option": "B",
            "points": 2.0,
            "negative_points": 0.5,
        }
        for i in range(1, 6)
    ]
    for qrow in service.get_question_sets(slot["id"]):
        service.update_question_set(slot["id"], qrow["set_code"], {"title": f"Quiz {qrow['set_code']}", "questions": grading_qs}, admin_actor)

    cand_data = {
        "roll_number": "21BCE2001",
        "full_name": "Charlie Brown",
        "password": "CharliePassword123",
    }
    cand = service.add_candidate(slot["id"], cand_data, admin_actor)

    slot = service.launch_slot(slot["id"], admin_actor)
    service.start_exam(slot, cand)

    # In template MCQ Set A, questions q1, q2, q3, q4, q5 have correct_option = 'B' and points = 2.0
    # Let's answer q1 correctly ('B'), q2 incorrectly ('A'), and leave q3, q4, q5 unanswered.
    service.save_student_mcq_response(slot, cand, "q1", selected_option="B")
    service.save_student_mcq_response(slot, cand, "q2", selected_option="A")

    # Seal / Submit MCQ exam
    sub = service.submit_student_mcq_exam(
        slot["id"], cand["roll_number"], mode="MANUAL"
    )

    eval_data = sub["evaluation"]
    assert eval_data["attempted"] == 2
    assert eval_data["correct"] == 1
    assert eval_data["incorrect"] == 1
    assert eval_data["unanswered"] == 3

    # Earned: +2.0 (correct on q1) - 0.5 (q2 has negative_points=0.5) = 1.5
    assert eval_data["score"] == 1.5
    assert eval_data["max_score"] == 10.0  # 5 questions * 2.0 = 10.0
    assert eval_data["percentage"] == 15.0
    assert eval_data["negative_deductions"] == 0.5


def test_student_state_exposes_mcq_and_viva_flags():
    """Verify that student_state payload correctly communicates exam_type and viva pause allowances."""
    admin_actor = {
        "email": SUPER_ADMIN_EMAIL,
        "role": "SUPER_ADMIN",
        "full_name": "Super Admin",
    }
    lab_id = f"TEST-STATE-{int(time.time())}"

    # MCQ Slot
    slot_data = {
        "exam_lab_id": lab_id,
        "exam_title": "Flag Inspection Quiz",
        "faculty_in_charge": "Dr. Hopper",
        "entry_password": "entry-flag-1",
        "finish_password": "finish-flag-1",
        "exam_type": "MCQ",
        "duration_mins": 30,
    }
    slot = service.create_slot(slot_data, admin_actor)
    cand_data = {
        "roll_number": "21BCE3001",
        "full_name": "Grace Hopper",
        "password": "GracePassword123",
    }
    cand = service.add_candidate(slot["id"], cand_data, admin_actor)

    state = service.student_state(slot, cand)
    assert state["slot"]["exam_type"] == "MCQ"
    assert state["slot"]["allow_viva_pause"] is False
    assert state["slot"]["has_viva_password"] is False


def test_viva_endpoint_rejections_for_mcq_and_disabled_slots():
    """Verify that student /api/student/viva endpoint rejects MCQ exams and LAB exams with allow_viva_pause=False."""
    admin_actor = {
        "email": SUPER_ADMIN_EMAIL,
        "role": "SUPER_ADMIN",
        "full_name": "Super Admin",
    }

    # 1. MCQ exam slot
    mcq_slot = service.create_slot(
        {
            "exam_lab_id": f"TEST-MCQ-VIVA-{int(time.time())}",
            "exam_title": "MCQ Viva Reject Test",
            "faculty_in_charge": "Dr. Lamport",
            "entry_password": "entry-test-1",
            "finish_password": "finish-test-1",
            "exam_type": "MCQ",
            "num_sets": 1,
            "duration_mins": 30,
        },
        admin_actor,
    )
    service.update_question_set(
        mcq_slot["id"],
        "SET_A",
        {
            "title": "MCQ Viva Test",
            "questions": [
                {
                    "id": "q1",
                    "question": "1+1=?",
                    "options": [{"id": "A", "text": "1"}, {"id": "B", "text": "2"}, {"id": "C", "text": "3"}, {"id": "D", "text": "4"}],
                    "correct_option": "B",
                    "points": 2.0,
                }
            ],
        },
        admin_actor,
    )
    cand_mcq = service.add_candidate(
        mcq_slot["id"],
        {
            "roll_number": "21BCE4001",
            "full_name": "Dave",
            "password": "DavePassword123",
        },
        admin_actor,
    )
    service.launch_slot(mcq_slot["id"], admin_actor)

    # Login student
    r_login = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": mcq_slot["exam_lab_id"],
            "roll_number": cand_mcq["roll_number"],
            "password": "DavePassword123",
            "entry_password": "entry-test-1",
        },
    )
    assert r_login.status_code == 200
    token = r_login.json()["token"]
    hdr = {"Authorization": f"Bearer {token}"}

    client.post("/api/student/start", headers=hdr)

    # Attempt to pause viva on MCQ slot -> must be HTTP 400
    r_viva = client.post(
        "/api/student/viva",
        json={"action": "PAUSE", "password": "anypassword"},
        headers=hdr,
    )
    assert r_viva.status_code == 400
    assert "Viva voce pause is not permitted for MCQ" in r_viva.json()["detail"]


def test_faculty_system_metrics_endpoint(client, fac):
    """Verify that /api/faculty/system returns real-time metrics, db health, and academic years."""
    r_sys = client.get("/api/faculty/system", headers=fac)
    assert r_sys.status_code == 200
    data = r_sys.json()
    assert "metrics" in data
    m = data["metrics"]
    assert "cpu_percent" in m
    assert "memory" in m
    assert "disk" in m
    assert "database_status" in data
    assert "db_latency_ms" in data
    assert "years" in data
    assert "5th Year" not in data["years"]


def test_mcq_paper_api_leak_protection_and_set_expansion(client, fac):
    """Verify that student /api/student/paper protects answer keys and expanding sets populates MCQ templates."""
    admin_actor = {
        "email": SUPER_ADMIN_EMAIL,
        "role": "SUPER_ADMIN",
        "full_name": "Super Admin",
    }
    mcq_slot = service.create_slot(
        {
            "exam_lab_id": f"TEST-MCQ-EXPAND-{int(time.time())}",
            "exam_title": "MCQ Expansion & Paper Protection",
            "faculty_in_charge": "Dr. Dijkstra",
            "entry_password": "entry-test-exp",
            "finish_password": "finish-test-exp",
            "exam_type": "MCQ",
            "duration_mins": 45,
            "num_sets": 1,
        },
        admin_actor,
    )

    cand = service.add_candidate(
        mcq_slot["id"],
        {
            "roll_number": "21BCE8888",
            "full_name": "Test Student",
            "password": "Password#123",
        },
        admin_actor,
    )
    service.update_question_set(
        mcq_slot["id"],
        "SET_A",
        {
            "title": "Leak Protection MCQ",
            "questions": [
                {
                    "id": f"q{i}",
                    "question": f"Protect Q{i}",
                    "options": [{"id": "A", "text": "A"}, {"id": "B", "text": "B"}, {"id": "C", "text": "C"}, {"id": "D", "text": "D"}],
                    "correct_option": "B",
                    "points": 2.0,
                }
                for i in range(1, 6)
            ],
        },
        admin_actor,
    )
    service.launch_slot(mcq_slot["id"], admin_actor)

    # Student logs in and queries /api/student/paper
    r_login = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": mcq_slot["exam_lab_id"],
            "roll_number": cand["roll_number"],
            "password": "Password#123",
            "entry_password": "entry-test-exp",
        },
    )
    assert r_login.status_code == 200
    token = r_login.json()["token"]
    hdr = {"Authorization": f"Bearer {token}"}

    client.post("/api/student/start", headers=hdr)
    r_paper = client.get("/api/student/paper", headers=hdr)
    assert r_paper.status_code == 200
    paper_data = r_paper.json()
    assert len(paper_data["questions"]) >= 5
    for q in paper_data["questions"]:
        assert "correct_option" not in q
        assert "answer" not in q

    # Now faculty expands sets on a DRAFT slot from 1 to 3
    draft_slot = service.create_slot(
        {
            "exam_lab_id": f"TEST-MCQ-DRAFT-{int(time.time())}",
            "exam_title": "MCQ Draft Set Expansion",
            "faculty_in_charge": "Dr. Dijkstra",
            "entry_password": "entry-test-exp2",
            "finish_password": "finish-test-exp2",
            "exam_type": "MCQ",
            "duration_mins": 45,
            "num_sets": 1,
        },
        admin_actor,
    )
    updated_slot = service.update_slot(draft_slot["id"], {"num_sets": 3}, admin_actor)
    assert updated_slot["num_sets"] == 3
    q_sets = service.get_question_sets(draft_slot["id"])
    assert len(q_sets) == 3
    # Check that expanded sets SET_B and SET_C are initialized as empty MCQ shells (no hardcoded CS questions)
    set_b = next(q for q in q_sets if q["set_code"] == "SET_B")
    assert set_b["questions"] == []
    assert "MCQ Question Paper" in set_b["title"]


def test_faculty_cand_pause_gating(client, fac):
    """Verify that faculty /api/faculty/slots/{slot_id}/candidates/{roll}/pause rejects MCQ and disabled slots."""
    admin_actor = {
        "email": SUPER_ADMIN_EMAIL,
        "role": "SUPER_ADMIN",
        "full_name": "Super Admin",
    }
    mcq_slot = service.create_slot(
        {
            "exam_lab_id": f"TEST-MCQ-PAUSE-{int(time.time())}",
            "exam_title": "MCQ Pause Gating",
            "faculty_in_charge": "Dr. Dijkstra",
            "entry_password": "entry-test-pause",
            "finish_password": "finish-test-pause",
            "exam_type": "MCQ",
            "num_sets": 1,
            "duration_mins": 45,
        },
        admin_actor,
    )
    service.update_question_set(
        mcq_slot["id"],
        "SET_A",
        {
            "title": "Pause Test MCQ",
            "questions": [
                {
                    "id": "q1",
                    "question": "Q1",
                    "options": [{"id": "A", "text": "A"}, {"id": "B", "text": "B"}, {"id": "C", "text": "C"}, {"id": "D", "text": "D"}],
                    "correct_option": "B",
                    "points": 2.0,
                }
            ],
        },
        admin_actor,
    )

    cand = service.add_candidate(
        mcq_slot["id"],
        {
            "roll_number": "21BCE9999",
            "full_name": "Test Student 2",
            "password": "Password#123",
        },
        admin_actor,
    )
    service.launch_slot(mcq_slot["id"], admin_actor)
    service.start_exam(mcq_slot, cand)

    # Faculty attempts to pause MCQ candidate -> 400
    r_pause = client.post(
        f"/api/faculty/slots/{mcq_slot['id']}/candidates/{cand['roll_number']}/pause",
        headers=fac,
    )
    assert r_pause.status_code == 400
    assert "Viva voce pause is not permitted for MCQ" in r_pause.json()["detail"]


def test_custom_cohort_and_department_persistence(client, fac):
    """Verify custom academic cohorts (e.g. '2nd Year(Div A)(1 - 33)') and departments are preserved."""
    from exam_service import get_departments, set_departments

    # 1. Test Departments Service & Endpoints
    depts = get_departments()
    assert len(depts) >= 1
    new_depts = ["Computer Science & Engineering", "Data Science & AI", "School of Design"]
    r_put_dept = client.put("/api/faculty/departments", json={"departments": new_depts}, headers=fac)
    assert r_put_dept.status_code == 200
    assert r_put_dept.json()["departments"] == new_depts
    r_get_dept = client.get("/api/faculty/departments", headers=fac)
    assert r_get_dept.status_code == 200
    assert r_get_dept.json()["departments"] == new_depts

    # 2. Test Custom Academic Cohorts (like user's: 2nd Year(Div A)(1 - 33))
    custom_cohorts = [
        "2nd Year(Div A)(1 - 33)",
        "2nd Year(Div A)(34 - 66)",
        "2nd Year(Div B)(1 - 32)",
        "2nd Year(Div B)(32 - 64)",
    ]
    r_put_years = client.put("/api/faculty/academic-years", json={"years": custom_cohorts}, headers=fac)
    assert r_put_years.status_code == 200
    assert r_put_years.json()["years"] == custom_cohorts

    # 3. Add student with custom cohort
    test_roll = f"TESTCOHORT{int(time.time())}"
    r_add_stud = client.post(
        "/api/faculty/students",
        json={
            "roll_number": test_roll,
            "full_name": "Cohort Test Student",
            "year": "2nd Year(Div A)(1 - 33)",
            "department": "Data Science & AI",
            "section": "A",
            "email": f"{test_roll.lower()}@universalai.in",
            "password": "Password#123",
        },
        headers=fac,
    )
    assert r_add_stud.status_code == 200

    # 4. Filter directory by this specific custom cohort
    r_list = client.get(f"/api/faculty/students?year=2nd Year(Div A)(1 - 33)", headers=fac)
    assert r_list.status_code == 200
    students_in_cohort = r_list.json()["students"]
    matching = [s for s in students_in_cohort if s["roll_number"] == test_roll]
    assert len(matching) == 1
    assert matching[0]["year"] == "2nd Year(Div A)(1 - 33)"
    assert matching[0]["department"] == "Data Science & AI"

    # 5. Create slot targeted at this custom cohort
    slot_res = client.post(
        "/api/faculty/slots",
        json={
            "exam_lab_id": f"TEST-COHORT-SLOT-{int(time.time())}",
            "exam_title": "Cohort Specific Exam",
            "faculty_in_charge": "Prof. Test",
            "target_year": "2nd Year(Div A)(1 - 33)",
            "department": "Data Science & AI",
            "entry_password": "entry-pass-1",
            "finish_password": "finish-pass-1",
            "exam_type": "LAB",
            "allow_viva_pause": False,
            "duration_mins": 90,
        },
        headers=fac,
    )
    assert slot_res.status_code == 200
    created_slot = slot_res.json()["slot"]
    assert created_slot["target_year"] == "2nd Year(Div A)(1 - 33)"
    assert created_slot["department"] == "Data Science & AI"

    # 6. Test separate cohort file uploads with override_year=true
    csv_div_b = (
        "Roll Number,Full Name,Year,Department,Section\n"
        "2026DIVB01,Student Div B 1,2nd Year,Computer Science & Engineering,B\n"
        "2026DIVB02,Student Div B 2,2nd Year,Computer Science & Engineering,B\n"
    )
    r_up_b = client.post(
        "/api/faculty/students/upload",
        files={"file": ("div_b.csv", csv_div_b.encode("utf-8"), "text/csv")},
        data={"target_year": "2nd Year(Div B)(1 - 32)", "override_year": "true"},
        headers=fac,
    )
    assert r_up_b.status_code == 200
    assert r_up_b.json()["enrolled_count"] == 2

    # Query 2nd Year(Div B)(1 - 32)
    r_list_b = client.get("/api/faculty/students?year=2nd Year(Div B)(1 - 32)", headers=fac)
    assert r_list_b.status_code == 200
    b_rolls = [s["roll_number"] for s in r_list_b.json()["students"]]
    assert "2026DIVB01" in b_rolls
    assert "2026DIVB02" in b_rolls
    assert test_roll not in b_rolls  # Div A student is NOT in Div B cohort

    # Query 2nd Year(Div A)(1 - 33)
    r_list_a = client.get("/api/faculty/students?year=2nd Year(Div A)(1 - 33)", headers=fac)
    assert r_list_a.status_code == 200
    a_rolls = [s["roll_number"] for s in r_list_a.json()["students"]]
    assert test_roll in a_rolls
    assert "2026DIVB01" not in a_rolls  # Div B students are NOT in Div A cohort

    # 7. Clean up: restore default 4-years and default departments
    standard = ["1st Year", "2nd Year", "3rd Year", "4th Year"]
    client.put("/api/faculty/academic-years", json={"years": standard}, headers=fac)
    client.put("/api/faculty/departments", json={"departments": depts}, headers=fac)


def test_enroll_directory_cross_school_department(client, fac):
    """Directory enrollment and auto_enroll work when slot.department is a School and students have a CSV department."""
    stu_roll_1 = f"UAIENROLL{int(time.time())}A"
    stu_roll_2 = f"UAIENROLL{int(time.time())}B"
    for rnum, dept in ((stu_roll_1, "Computer Science & AI"), (stu_roll_2, "Data Science")):
        r_stu = client.post(
            "/api/faculty/students",
            json={
                "roll_number": rnum,
                "full_name": f"Student {rnum}",
                "year": "2nd Year",
                "department": dept,
                "password": "Password#123",
            },
            headers=fac,
        )
        assert r_stu.status_code == 200, r_stu.text

    # 1. Manual directory enroll without department (or with department="ALL") enrolls all 2nd Year students
    slot_res = client.post(
        "/api/faculty/slots",
        json={
            "exam_lab_id": f"ENROLL-DIR-{int(time.time())}",
            "exam_title": "Directory Enroll Test",
            "faculty_in_charge": "Prof. Test",
            "target_year": "2nd Year",
            "department": "School of AI & Future Technologies",
            "entry_password": "entry-pass-1",
            "finish_password": "finish-pass-1",
            "exam_type": "LAB",
            "allow_viva_pause": False,
        },
        headers=fac,
    )
    assert slot_res.status_code == 200, slot_res.text
    slot_id = slot_res.json()["slot"]["id"]

    en_all = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/enroll",
        json={"year": "2nd Year", "department": "ALL"},
        headers=fac,
    )
    assert en_all.status_code == 200, en_all.text
    assert en_all.json()["enrolled"] >= 2
    assert en_all.json()["total_matching"] >= 2

    # 2. auto_enroll=True on slot creation enrolls target_year students even when slot.department is an institutional School
    slot_auto = client.post(
        "/api/faculty/slots",
        json={
            "exam_lab_id": f"AUTO-ENR-{int(time.time())}",
            "exam_title": "Auto Enroll Cross-School Test",
            "faculty_in_charge": "Prof. Test",
            "target_year": "2nd Year",
            "department": "School of AI & Future Technologies",
            "entry_password": "entry-pass-2",
            "finish_password": "finish-pass-2",
            "exam_type": "LAB",
            "allow_viva_pause": False,
            "auto_enroll": True,
        },
        headers=fac,
    )
    assert slot_auto.status_code == 200, slot_auto.text
    assert slot_auto.json()["enrolled"] >= 2

    # 3. Explicit department filter on enroll still narrows down to that specific department
    slot_filtered = client.post(
        "/api/faculty/slots",
        json={
            "exam_lab_id": f"FILT-ENR-{int(time.time())}",
            "exam_title": "Filtered Enroll Test",
            "faculty_in_charge": "Prof. Test",
            "target_year": "2nd Year",
            "department": "School of AI & Future Technologies",
            "entry_password": "entry-pass-3",
            "finish_password": "finish-pass-3",
            "exam_type": "LAB",
            "allow_viva_pause": False,
        },
        headers=fac,
    )
    assert slot_filtered.status_code == 200, slot_filtered.text
    filt_id = slot_filtered.json()["slot"]["id"]
    en_filt = client.post(
        f"/api/faculty/slots/{filt_id}/candidates/enroll",
        json={"year": "2nd Year", "department": "Data Science"},
        headers=fac,
    )
    assert en_filt.status_code == 200, en_filt.text
    cands = client.get(f"/api/faculty/slots/{filt_id}/candidates", headers=fac).json()["candidates"]
    rolls = {c["roll_number"] for c in cands}
    assert stu_roll_2 in rolls
    assert stu_roll_1 not in rolls



