"""
Tests for MCQ Single Master Set Input, Multi-Set Jumbling,
Internal Choice / Sectional Best-N Rules, and Scoring Accuracy.
"""

import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))

from database import repo
from exam_service import ExamService


@pytest.fixture
def service():
    return ExamService()


@pytest.fixture
def mcq_slot(service):
    actor = {"email": "prof.test@uai.edu", "full_name": "Prof Test", "role": "FACULTY"}
    slot_data = {
        "exam_lab_id": "TEST-MCQ-2026-AUTOSHFL",
        "exam_title": "Advanced MCQ Automated Shuffling Test",
        "subject_id": "sub-test-mcq",
        "subject_code": "CS-MCQ",
        "subject_name": "MCQ Test Suite",
        "faculty_in_charge": "Prof Test",
        "faculty_email": "prof.test@uai.edu",
        "duration_mins": 60,
        "num_sets": 4,
        "exam_type": "MCQ",
        "shuffle_questions": True,
        "shuffle_options": True,
        "negative_marking": True,
        "negative_factor": 0.25,
        "entry_password": "test-entry-pw",
        "viva_password": "test-viva-pw",
        "finish_password": "test-finish-pw",
    }
    slot = service.create_slot(slot_data, actor)
    yield slot
    # Cleanup
    try:
        repo.delete("candidates", {"slot_id": slot["id"]})
        repo.delete("question_sets", {"slot_id": slot["id"]})
        repo.delete("final_submissions", {"slot_id": slot["id"]})
        repo.delete("exam_slots", {"id": slot["id"]})
    except Exception:
        pass


def test_mcq_single_master_set_propagation(service, mcq_slot):
    actor = {"email": "prof.test@uai.edu", "full_name": "Prof Test", "role": "FACULTY"}
    master_questions = [
        {
            "id": "q1",
            "question": "What is Python?",
            "code_snippet": "print(type(int))",
            "options": [
                {"id": "A", "text": "A reptile species"},
                {"id": "B", "text": "A compiled assembly language"},
                {"id": "C", "text": "An interpreted high-level language"},
                {"id": "D", "text": "A hardware chip"},
            ],
            "correct_option": "C",
            "points": 2.0,
            "negative_points": 0.5,
            "section": "Section A",
            "max_attempt": None,
        },
        {
            "id": "q2",
            "question": "What is 2 ** 3 in Python?",
            "code_snippet": "",
            "options": [
                {"id": "A", "text": "6"},
                {"id": "B", "text": "8"},
                {"id": "C", "text": "9"},
                {"id": "D", "text": "5"},
            ],
            "correct_option": "B",
            "points": 2.0,
            "negative_points": 0.5,
            "section": "Section A",
            "max_attempt": None,
        },
        {
            "id": "q3",
            "question": "Which structure operates on FIFO?",
            "code_snippet": "",
            "options": [
                {"id": "A", "text": "Stack"},
                {"id": "B", "text": "Queue"},
                {"id": "C", "text": "Tree"},
                {"id": "D", "text": "Graph"},
            ],
            "correct_option": "B",
            "points": 2.0,
            "negative_points": 0.5,
            "section": "Section A",
            "max_attempt": None,
        },
    ]

    # Save SET_A
    service.update_question_set(
        mcq_slot["id"],
        "SET_A",
        {
            "title": "Master Set A",
            "description": "Master questions",
            "questions": master_questions,
            "sync_all_sets": True,
        },
        actor,
    )

    # Verify all sets B, C, D received the questions
    sets = service.get_question_sets(mcq_slot["id"])
    assert len(sets) == 4

    set_map = {s["set_code"]: s for s in sets}
    for code in ("SET_A", "SET_B", "SET_C", "SET_D"):
        assert code in set_map
        qs = set_map[code].get("questions") or []
        assert len(qs) == 3, f"Set {code} must have 3 questions"

    # Verify SET_B has correct answers mapped accurately to the new option positions
    set_b_qs = set_map["SET_B"]["questions"]
    for q_b in set_b_qs:
        orig_q = next(q for q in master_questions if q["id"] == q_b["id"])
        # Find original correct text
        orig_correct_text = next(
            o["text"] for o in orig_q["options"] if o["id"] == orig_q["correct_option"]
        )
        # Find B's option with correct_option id
        b_correct_text = next(
            o["text"] for o in q_b["options"] if o["id"] == q_b["correct_option"]
        )
        assert b_correct_text == orig_correct_text, (
            f"Set B correct option text '{b_correct_text}' must match original '{orig_correct_text}'"
        )


def test_internal_choice_and_best_n_scoring(service, mcq_slot):
    actor = {"email": "prof.test@uai.edu", "full_name": "Prof Test", "role": "FACULTY"}
    questions = [
        # Section A: Compulsory 2 questions of 2 marks = 4 marks
        {
            "id": "sa_1",
            "question": "Question A1",
            "options": [{"id": "A", "text": "Correct"}, {"id": "B", "text": "Wrong"}],
            "correct_option": "A",
            "points": 2.0,
            "negative_points": 0.5,
            "section": "Section A",
            "max_attempt": None,
        },
        {
            "id": "sa_2",
            "question": "Question A2",
            "options": [{"id": "A", "text": "Wrong"}, {"id": "B", "text": "Correct"}],
            "correct_option": "B",
            "points": 2.0,
            "negative_points": 0.5,
            "section": "Section A",
            "max_attempt": None,
        },
        # Section B: Choice - 3 questions of 3 marks, but max_attempt = 2 (Best 2) = 6 marks
        {
            "id": "sb_1",
            "question": "Question B1",
            "options": [{"id": "A", "text": "Correct"}, {"id": "B", "text": "Wrong"}],
            "correct_option": "A",
            "points": 3.0,
            "negative_points": 1.0,
            "section": "Section B",
            "max_attempt": 2,
        },
        {
            "id": "sb_2",
            "question": "Question B2",
            "options": [{"id": "A", "text": "Correct"}, {"id": "B", "text": "Wrong"}],
            "correct_option": "A",
            "points": 3.0,
            "negative_points": 1.0,
            "section": "Section B",
            "max_attempt": 2,
        },
        {
            "id": "sb_3",
            "question": "Question B3",
            "options": [{"id": "A", "text": "Wrong"}, {"id": "B", "text": "Correct"}],
            "correct_option": "B",
            "points": 3.0,
            "negative_points": 1.0,
            "section": "Section B",
            "max_attempt": 2,
        },
    ]

    service.update_question_set(
        mcq_slot["id"],
        "SET_A",
        {
            "title": "Internal Choice Paper",
            "description": "Choice tests",
            "questions": questions,
            "sync_all_sets": True,
        },
        actor,
    )

    # Check total marks calculation: Section A (4) + Section B max 2 of 3 (6) = 10 marks
    set_a = repo.select("question_sets", {"id": f"{mcq_slot['id']}:SET_A"})[0]
    assert set_a["total_marks"] == 10.0

    # Enroll a test candidate
    cand_row = {
        "id": f"{mcq_slot['id']}:ROLL-MCQ-001",
        "slot_id": mcq_slot["id"],
        "roll_number": "ROLL-MCQ-001",
        "full_name": "Student Best N",
        "assigned_set": "SET_A",
        "password_hash": "dummyhash",
        "status": "ACTIVE",
        "mcq_responses": {},
    }
    repo.insert("candidates", cand_row)

    # Launch slot so candidate can work
    repo.update("exam_slots", {"status": "LAUNCHED"}, {"id": mcq_slot["id"]})
    live_slot = service.require_slot(mcq_slot["id"])

    # Candidate answers:
    # Section A: sa_1 Correct (+2), sa_2 Correct (+2) -> 4 marks
    # Section B: sb_1 Correct (+3), sb_2 Correct (+3), sb_3 Wrong (-1)
    # Since max_attempt is 2, Best-N rule takes the top 2: sb_1 (+3) and sb_2 (+3) -> 6 marks
    # Total score must be exactly 4 + 6 = 10.0, sb_3 wrong answer must NOT deduct from the top 2!
    service.save_student_mcq_response(live_slot, cand_row, "sa_1", "A")
    service.save_student_mcq_response(live_slot, cand_row, "sa_2", "B")
    service.save_student_mcq_response(live_slot, cand_row, "sb_1", "A")
    service.save_student_mcq_response(live_slot, cand_row, "sb_2", "A")
    service.save_student_mcq_response(live_slot, cand_row, "sb_3", "A")  # Wrong option

    # Submit
    res = service.submit_student_mcq_exam(mcq_slot["id"], "ROLL-MCQ-001")
    eval_data = res.get("evaluation") or {}
    assert eval_data.get("score") == 10.0, f"Expected 10.0 score, got {eval_data.get('score')}"
    assert eval_data.get("max_score") == 10.0
    assert eval_data.get("percentage") == 100.0

    # Verify sections breakdown
    secs = eval_data.get("sections") or []
    assert len(secs) == 2
    sec_b = next(s for s in secs if s["section_name"] == "Section B")
    assert sec_b["attempted"] == 3
    assert sec_b["counted_attempts"] == 2
    assert sec_b["score"] == 6.0


def test_mcq_choice_group_or_pairing(service, mcq_slot):
    actor = {"email": "prof.test@uai.edu", "full_name": "Prof Test", "role": "FACULTY"}
    questions = [
        # Internal choice OR group: Q1A or Q1B
        {
            "id": "q1_optA",
            "question": "Question 1 Alternative A",
            "options": [{"id": "A", "text": "Correct"}, {"id": "B", "text": "Wrong"}],
            "correct_option": "A",
            "points": 5.0,
            "negative_points": 1.0,
            "section": "Section A",
            "choice_group": "Q1_OR",
        },
        {
            "id": "q1_optB",
            "question": "Question 1 Alternative B",
            "options": [{"id": "A", "text": "Wrong"}, {"id": "B", "text": "Correct"}],
            "correct_option": "B",
            "points": 5.0,
            "negative_points": 1.0,
            "section": "Section A",
            "choice_group": "Q1_OR",
        },
    ]

    service.update_question_set(
        mcq_slot["id"],
        "SET_A",
        {
            "title": "OR Group Paper",
            "description": "Choice test",
            "questions": questions,
            "sync_all_sets": True,
        },
        actor,
    )

    cand_row = {
        "id": f"{mcq_slot['id']}:ROLL-OR-001",
        "slot_id": mcq_slot["id"],
        "roll_number": "ROLL-OR-001",
        "full_name": "Student OR",
        "assigned_set": "SET_A",
        "password_hash": "dummyhash",
        "status": "ACTIVE",
        "mcq_responses": {},
    }
    repo.insert("candidates", cand_row)

    repo.update("exam_slots", {"status": "LAUNCHED"}, {"id": mcq_slot["id"]})
    live_slot = service.require_slot(mcq_slot["id"])

    # Student answers q1_optA correctly (+5) and q1_optB incorrectly (-1).
    # Since they share choice_group "Q1_OR", only the best (q1_optA = +5) is selected.
    service.save_student_mcq_response(live_slot, cand_row, "q1_optA", "A")
    service.save_student_mcq_response(live_slot, cand_row, "q1_optB", "A")  # Wrong

    res = service.submit_student_mcq_exam(mcq_slot["id"], "ROLL-OR-001")
    eval_data = res.get("evaluation") or {}
    assert eval_data.get("score") == 5.0, f"Expected 5.0, got {eval_data.get('score')}"


def test_mcq_student_paper_fallback_to_master(service, mcq_slot):
    cand_row = {
        "id": f"{mcq_slot['id']}:ROLL-FALLBACK-001",
        "slot_id": mcq_slot["id"],
        "roll_number": "ROLL-FALLBACK-001",
        "full_name": "Student Fallback",
        "assigned_set": "SET_C",
        "password_hash": "dummyhash",
        "status": "ACTIVE",
        "mcq_responses": {},
    }
    repo.insert("candidates", cand_row)

    # Empty out SET_C questions intentionally and populate SET_A master question
    repo.update("question_sets", {"questions": []}, {"id": f"{mcq_slot['id']}:SET_C"})
    service.update_question_set(
        mcq_slot["id"],
        "SET_A",
        {
            "title": "Master Fallback Set A",
            "questions": [
                {
                    "id": "q_fb",
                    "question": "Fallback test question?",
                    "options": [
                        {"id": "A", "text": "Yes"},
                        {"id": "B", "text": "No"},
                        {"id": "C", "text": "Maybe"},
                        {"id": "D", "text": "None"},
                    ],
                    "correct_option": "A",
                    "points": 2.0,
                }
            ],
        },
        {"email": "prof.test@uai.edu", "full_name": "Prof Test", "role": "FACULTY"},
    )

    # Ensure SET_A has questions
    set_a = repo.select("question_sets", {"id": f"{mcq_slot['id']}:SET_A"})[0]
    assert len(set_a.get("questions") or []) > 0

    paper = service.get_student_mcq_paper(mcq_slot, cand_row)
    assert len(paper.get("questions") or []) > 0, "Student must receive fallback questions from master set A"
    assert "sections" in paper


def test_slot_mode_toggle_in_draft(service):
    actor = {"email": "prof.test@uai.edu", "full_name": "Prof Test", "role": "FACULTY"}
    slot = service.create_slot(
        {
            "exam_lab_id": "TEST-LAB-TO-MCQ",
            "exam_title": "Lab to MCQ Switch",
            "subject_id": "sub-test-lab",
            "subject_code": "CS-LAB",
            "subject_name": "Lab Subject",
            "faculty_in_charge": "Prof Test",
            "duration_mins": 180,
            "num_sets": 2,
            "exam_type": "LAB",
            "entry_password": "pw-entry-1",
            "viva_password": "pw-viva-1",
            "finish_password": "pw-finish-1",
        },
        actor,
    )

    try:
        assert slot["exam_type"] == "LAB"

        # Switch to MCQ in DRAFT
        updated = service.update_slot(slot["id"], {"exam_type": "MCQ"}, actor)
        assert updated["exam_type"] == "MCQ"
        assert updated["allow_viva_pause"] is False

        # Switch back to LAB in DRAFT
        updated_back = service.update_slot(slot["id"], {"exam_type": "LAB", "allow_viva_pause": True}, actor)
        assert updated_back["exam_type"] == "LAB"
    finally:
        try:
            repo.delete("question_sets", {"slot_id": slot["id"]})
            repo.delete("exam_slots", {"id": slot["id"]})
        except Exception:
            pass


def test_mcq_multi_choice_propagation_and_scoring(service):
    actor = {"email": "prof.test@uai.edu", "full_name": "Prof Test", "role": "FACULTY"}
    slot = service.create_slot(
        {
            "exam_lab_id": "TEST-MCQ-MULTI-CHOICE",
            "exam_title": "Multi Choice MCQ Validation",
            "subject_id": "sub-test-msq",
            "subject_code": "CS-MSQ",
            "subject_name": "MSQ Test",
            "faculty_in_charge": "Prof Test",
            "duration_mins": 60,
            "num_sets": 2,
            "exam_type": "MCQ",
            "negative_marking": True,
            "negative_factor": 0.25,
            "entry_password": "pw-entry-msq",
            "viva_password": "pw-viva-msq",
            "finish_password": "pw-finish-msq",
        },
        actor,
    )

    try:
        # 1. Author Master Set with a multi-choice question
        msq_questions = [
            {
                "id": "msq1",
                "question": "Which of the following are valid immutable data structures in Python?",
                "code_snippet": "",
                "options": [
                    {"id": "A", "text": "Tuple"},
                    {"id": "B", "text": "List"},
                    {"id": "C", "text": "Frozenset"},
                    {"id": "D", "text": "Dictionary"},
                ],
                "correct_options": ["A", "C"],
                "points": 4.0,
                "negative_points": 1.0,
                "section": "Section A",
                "max_attempt": None,
            }
        ]

        set_a = service.update_question_set(
            slot["id"],
            "SET_A",
            {
                "title": "Master Set A",
                "description": "Multi-choice exam",
                "questions": msq_questions,
                "sync_all_sets": True,
            },
            actor,
        )

        assert len(set_a["questions"]) == 1
        q_a = set_a["questions"][0]
        assert q_a["multiple_choice"] is True
        assert set(q_a["correct_options"]) == {"A", "C"}
        assert "A" in q_a["correct_option"] and "C" in q_a["correct_option"]

        # 2. Verify Set B received the multi-choice question with proper permutation
        sets = service.get_question_sets(slot["id"])
        set_b = next((s for s in sets if s["set_code"] == "SET_B"), None)
        assert set_b is not None
        assert len(set_b["questions"]) == 1
        q_b = set_b["questions"][0]
        assert q_b["multiple_choice"] is True
        assert len(q_b["correct_options"]) == 2

        # Check that the option texts corresponding to Tuple and Frozenset are in q_b correct_options
        b_opts_map = {o["id"]: o["text"] for o in q_b["options"]}
        for corr_id in q_b["correct_options"]:
            assert b_opts_map[corr_id] in ("Tuple", "Frozenset")

        # 3. Register candidates and test student paper sanitization
        for roll, name in [("STU-FULL", "Full Student"), ("STU-PARTIAL", "Partial Student"), ("STU-WRONG", "Wrong Student")]:
            repo.insert(
                "candidates",
                {
                    "id": f"{slot['id']}:{roll}",
                    "slot_id": slot["id"],
                    "roll_number": roll,
                    "full_name": name,
                    "assigned_set": "SET_A",
                    "password_hash": "dummyhash",
                    "status": "ACTIVE",
                    "mcq_responses": {},
                },
            )

        # Launch exam
        repo.update("exam_slots", {"status": "LAUNCHED"}, {"id": slot["id"]})
        live_slot = service.require_slot(slot["id"])

        # Check paper endpoint: should not leak answers
        cand_full = service.get_candidate(slot["id"], "STU-FULL")
        paper = service.get_student_mcq_paper(live_slot, cand_full)
        assert len(paper["questions"]) == 1
        student_q = paper["questions"][0]
        assert student_q["multiple_choice"] is True
        assert "correct_option" not in student_q
        assert "correct_options" not in student_q

        # 4. Student 1: Selects all correct options (["A", "C"])
        service.save_student_mcq_response(live_slot, cand_full, "msq1", ["A", "C"])
        sub_full = service.submit_student_mcq_exam(slot["id"], "STU-FULL")
        assert sub_full["score"] == 4.0
        assert sub_full["evaluation"]["correct"] == 1

        # 5. Student 2: Selects partial correct option (["A"] only, no incorrect guesses)
        cand_partial = service.get_candidate(slot["id"], "STU-PARTIAL")
        service.save_student_mcq_response(live_slot, cand_partial, "msq1", ["A"])
        sub_partial = service.submit_student_mcq_exam(slot["id"], "STU-PARTIAL")
        # Proportional credit: 1 of 2 correct = 2.0 points
        assert sub_partial["score"] == 2.0
        assert sub_partial["evaluation"]["correct"] == 1

        # 6. Student 3: Selects an incorrect option (["A", "B"] where B is List, which is mutable)
        cand_wrong = service.get_candidate(slot["id"], "STU-WRONG")
        service.save_student_mcq_response(live_slot, cand_wrong, "msq1", ["A", "B"])
        sub_wrong = service.submit_student_mcq_exam(slot["id"], "STU-WRONG")
        # Incorrect option selected -> penalty deduction applied (-1.0 point, clipped at 0.0)
        assert sub_wrong["score"] == 0.0
        assert sub_wrong["evaluation"]["incorrect"] == 1
        assert sub_wrong["evaluation"]["negative_deductions"] == 1.0

    finally:
        try:
            repo.delete("candidates", {"slot_id": slot["id"]})
            repo.delete("final_submissions", {"slot_id": slot["id"]})
            repo.delete("question_sets", {"slot_id": slot["id"]})
            repo.delete("exam_slots", {"id": slot["id"]})
        except Exception:
            pass


