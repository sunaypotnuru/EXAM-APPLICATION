"""
Shared fixtures. The suite runs the real FastAPI app in-process (TestClient)
against an isolated SQLite database and a temporary data directory, so it
never touches the production Supabase project.

    cd backend && python -m pytest ../tests -q
    # inside docker:  docker exec -it exam-server python -m pytest /app/tests -q
"""

import os
import sys
import tempfile
from pathlib import Path

import pytest

_TMP = tempfile.mkdtemp(prefix="uai_exam_tests_")
os.chmod(_TMP, 0o711)
os.environ["DB_BACKEND"] = "sqlite"
os.environ["SQLITE_PATH"] = os.path.join(_TMP, "test.sqlite3")
os.environ["EXAM_DATA_DIR"] = os.path.join(_TMP, "data")
os.environ["SEED_DEMO_DATA"] = "true"
if os.environ.get("SUPER_ADMIN_EMAIL"):
    os.environ.setdefault("TEST_ADMIN_EMAIL", os.environ["SUPER_ADMIN_EMAIL"])
if os.environ.get("SUPER_ADMIN_PASSWORD"):
    os.environ.setdefault("TEST_ADMIN_PASSWORD", os.environ["SUPER_ADMIN_PASSWORD"])
os.environ["SUPER_ADMIN_PASSWORD"] = "TestAdmin#2026"  # isolated test DB only
os.environ["SUPER_ADMIN_EMAIL"] = "admin@example.test"
os.environ["REQUIRE_AGENT_DEFAULT"] = (
    "false"  # most tests have no Windows agent; agent tests opt in
)
os.environ["LOGIN_RATE_LIMIT"] = "1000"
os.environ.setdefault("SUBMIT_GRACE_SECONDS", "1")
os.environ.setdefault("EXAM_START_ANOMALY_GRACE_SECONDS", "0")
for key in ("TEST_MYSQL_HOST", "TEST_POSTGRES_HOST"):
    if os.environ.get(key):
        os.environ[key.replace("TEST_", "")] = os.environ[key]

BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND.parent) not in sys.path:
    sys.path.append(str(BACKEND.parent))
sys.path.insert(0, str(BACKEND))
os.chdir(BACKEND)

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402

ADMIN_EMAIL = os.environ["SUPER_ADMIN_EMAIL"]
ADMIN_PASSWORD = os.environ["SUPER_ADMIN_PASSWORD"]


@pytest.fixture(scope="session")
def client():
    with TestClient(main.app) as c:
        yield c


@pytest.fixture(scope="session")
def fac(client):
    r = client.post(
        "/api/faculty/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def student_login(
    client, lab, roll, password="exam2026", entry="exam2026", fp="fp-test"
):
    r = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": lab,
            "entry_password": entry,
            "roll_number": roll,
            "password": password,
            "fingerprint": fp,
        },
    )
    return r


def auth(r):
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="session")
def live_slot(client, fac):
    """A launched slot with 4 students and simple python test cases on every set."""
    for i in range(4):
        client.post(
            "/api/faculty/students",
            headers=fac,
            json={
                "roll_number": f"UAITEST{i:03d}",
                "full_name": f"Tester {i}",
                "year": "2nd Year",
                "password": "pw-test",
            },
        )
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-TEST-PY",
            "exam_title": "Automated test exam",
            "subject_id": "sub-002",
            "faculty_in_charge": "Dr. Test",
            "target_year": "2nd Year",
            "entry_password": "enter-1",
            "viva_password": "viva-1",
            "finish_password": "finish-1",
            "duration_mins": 30,
            "num_sets": 2,
            "sql_dialect": "sqlite",
            "max_violations": 6,
            "auto_enroll": True,
        },
    )
    assert r.status_code == 200, r.text
    slot = r.json()["slot"]
    assert r.json()["enrolled"] >= 4
    for code in ("SET_A", "SET_B"):
        r = client.put(
            f"/api/faculty/slots/{slot['id']}/papers/{code}",
            headers=fac,
            json={
                "title": f"{code} paper",
                "description": "Read two ints and print their sum.",
                "files": [
                    {
                        "file_path": "sum.py",
                        "file_content": "a, b = map(int, input().split())\n# Student code\n",
                    }
                ],
                "test_cases": [
                    {
                        "id": "v1",
                        "name": "visible",
                        "entry_file": "sum.py",
                        "stdin": "2 3\n",
                        "expected_output": "5\n",
                        "hidden": False,
                        "marks": 4,
                    },
                    {
                        "id": "h1",
                        "name": "hidden",
                        "entry_file": "sum.py",
                        "stdin": "10 -4\n",
                        "expected_output": "6\n",
                        "hidden": True,
                        "marks": 6,
                    },
                ],
            },
        )
        assert r.status_code == 200, r.text
    r = client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac)
    assert r.status_code == 200, r.text
    return r.json()
