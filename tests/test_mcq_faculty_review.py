import pytest
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

def test_mcq_faculty_cand_files_returns_paper(client, fac):
    """Verify /api/faculty/slots/{id}/candidates/{roll}/files returns canonical mcq_paper and dist includes review UI."""
    dist_dir = PROJECT_ROOT / "frontend" / "dist" / "assets"
    if dist_dir.exists():
        faculty_bundle = [
            f
            for f in os.listdir(dist_dir)
            if f.startswith("FacultyView-") and f.endswith(".js")
        ]
        assert len(faculty_bundle) > 0, "FacultyView bundle should exist in frontend/dist/assets"
        content = (dist_dir / faculty_bundle[0]).read_text(encoding="utf-8")
        assert (
            "MCQ Response Sheet" in content
            or "candidate-mcq-review" in content
            or "mcq_paper" in content
            or "Correct Key" in content
        )

    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-MCQ-REV",
            "exam_title": "MCQ Review Parity Test",
            "subject_id": "sub-002",
            "faculty_in_charge": "Dr. Review",
            "target_year": "2nd Year",
            "entry_password": "enter-1",
            "viva_password": "viva-1",
            "finish_password": "finish-1",
            "duration_mins": 20,
            "num_sets": 1,
            "exam_type": "MCQ",
        },
    )
    assert r.status_code == 200, r.text
    slot_id = r.json()["slot"]["id"]

    assert (
        client.put(
            f"/api/faculty/slots/{slot_id}/papers/SET_A",
            headers=fac,
            json={
                "title": "MCQ Review Paper",
                "description": "",
                "questions": [
                    {
                        "id": "q1",
                        "question": "Sample review MCQ?",
                        "options": [
                            {"id": "A", "text": "Opt A"},
                            {"id": "B", "text": "Opt B"},
                            {"id": "C", "text": "Opt C"},
                            {"id": "D", "text": "Opt D"},
                        ],
                        "correct_option": "B",
                        "points": 2.0,
                    }
                ],
            },
        ).status_code
        == 200
    )

    add_r = client.post(
        f"/api/faculty/slots/{slot_id}/candidates",
        headers=fac,
        json={"roll_number": "MCQREV001", "full_name": "Review Student", "password": "pw1"},
    )
    assert add_r.status_code == 200, add_r.text

    files_r = client.get(
        f"/api/faculty/slots/{slot_id}/candidates/MCQREV001/files",
        headers=fac,
    )
    assert files_r.status_code == 200, files_r.text
    body = files_r.json()
    assert "mcq_paper" in body and body["mcq_paper"]
    questions = body["mcq_paper"].get("questions", [])
    assert len(questions) >= 1
    assert any("correct_option" in q or "correct_options" in q for q in questions)

def test_frontend_no_fetched_at_ref_error():
    """Verify that fetchedAtRef is completely eliminated from all frontend source and dist files."""
    src_dir = PROJECT_ROOT / "frontend" / "src"
    for root, dirs, files in os.walk(src_dir):
        for file in files:
            if file.endswith((".jsx", ".js")):
                path = os.path.join(root, file)
                with open(path, "r", encoding="utf-8") as f:
                    content = f.read()
                    assert "fetchedAtRef" not in content, f"Found fetchedAtRef in {path}"

    dist_dir = PROJECT_ROOT / "frontend" / "dist"
    if not dist_dir.exists():
        return
    for root, dirs, files in os.walk(dist_dir):
        for file in files:
            if file.endswith(".js"):
                path = os.path.join(root, file)
                with open(path, "r", encoding="utf-8") as f:
                    content = f.read()
                    assert "fetchedAtRef" not in content, f"Found fetchedAtRef in dist file {path}"
