"""
Concurrency / load test: a full lab (default 60 students) logging in, starting,
autosaving, running code, streaming telemetry and submitting at the same time.

    cd backend && STRESS_STUDENTS=100 python -m pytest ../tests/test_stress_concurrency.py -q
"""

import os
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import auth, student_login

N = int(os.environ.get("STRESS_STUDENTS", "60"))
LAB = "UAIEXAM-STRESS-01"


@pytest.fixture(scope="module", autouse=True)
def reset_rate_limiters_module():
    """Reset all rate limiters at module level for stress tests."""
    from main import ip_limiter, slot_limiter, login_limiter, account_lockout

    # Temporarily increase limits for stress tests
    original_ip_limit = ip_limiter.limit
    ip_limiter.limit = 500  # Allow more concurrent logins for stress test

    ip_limiter._hits.clear()
    slot_limiter._hits.clear()
    login_limiter._hits.clear()
    account_lockout._failures.clear()
    account_lockout._lockout_until.clear()

    yield

    # Restore original limit
    ip_limiter.limit = original_ip_limit
    ip_limiter._hits.clear()
    slot_limiter._hits.clear()
    login_limiter._hits.clear()
    account_lockout._failures.clear()
    account_lockout._lockout_until.clear()


@pytest.fixture(autouse=True)
def reset_rate_limiters():
    """Reset all rate limiters before each test to prevent test interference."""
    from main import ip_limiter, slot_limiter, login_limiter, account_lockout

    ip_limiter._hits.clear()
    slot_limiter._hits.clear()
    login_limiter._hits.clear()
    account_lockout._failures.clear()
    account_lockout._lockout_until.clear()
    yield
    ip_limiter._hits.clear()
    slot_limiter._hits.clear()
    login_limiter._hits.clear()
    account_lockout._failures.clear()
    account_lockout._lockout_until.clear()


@pytest.fixture(scope="module")
def stress_slot(client, fac):
    students = [
        {
            "roll_number": f"UAISTRESS{i:03d}",
            "full_name": f"Load {i}",
            "year": "5th Year",
            "password": "load-pw",
        }
        for i in range(N)
    ]
    assert (
        client.post(
            "/api/faculty/students/bulk", headers=fac, json={"students": students}
        ).json()["enrolled_count"]
        == N
    )
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": LAB,
            "exam_title": "Stress",
            "subject_id": "sub-007",
            "faculty_in_charge": "Load Tester",
            "target_year": "5th Year",
            "entry_password": "s-entry",
            "viva_password": "s-viva",
            "finish_password": "s-finish",
            "duration_mins": 60,
            "num_sets": 4,
            "max_violations": 1000,
            "auto_enroll": True,
            "require_agent": False,
        },
    )
    slot = r.json()["slot"]
    assert r.json()["enrolled"] == N
    for code in ("SET_A", "SET_B", "SET_C", "SET_D"):
        client.put(
            f"/api/faculty/slots/{slot['id']}/papers/{code}",
            headers=fac,
            json={
                "title": f"Stress {code}",
                "description": "Stress set",
                "files": [
                    {
                        "file_path": "solution.py",
                        "file_content": "n=int(input())\nprint(n)\n",
                    }
                ],
                "test_cases": [],
            },
        )
    assert (
        client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac).status_code
        == 200
    )
    try:
        yield slot
    finally:
        client.post(f"/api/faculty/slots/{slot['id']}/complete", headers=fac)
        client.delete(f"/api/faculty/slots/{slot['id']}", headers=fac)
        for i in range(N):
            client.delete(f"/api/faculty/students/UAISTRESS{i:03d}", headers=fac)


def _journey(client, i):
    roll = f"UAISTRESS{i:03d}"
    t0 = time.time()
    r = student_login(client, LAB, roll, "load-pw", entry="s-entry", fp=f"fp{i}")
    assert r.status_code == 200, r.text
    h = auth(r)
    assert client.post("/api/student/start", headers=h).status_code == 200
    files = client.get("/api/student/files", headers=h).json()["files"]
    assert files
    code = f"n = int(input())\nprint('student {i}', n * {i})\n"
    for k in range(3):
        assert (
            client.put(
                "/api/student/files",
                headers=h,
                json={
                    "files": [
                        {
                            "file_path": "solution.py",
                            "file_content": code + f"# rev {k}\n",
                        }
                    ],
                    "keystrokes": 10,
                },
            ).status_code
            == 200
        )
    out = client.post(
        "/api/student/run",
        headers=h,
        json={"entry_file": "solution.py", "stdin": "2\n"},
    ).json()
    assert out["exit_code"] == 0 and f"student {i} {2 * i}" in out["stdout"], out
    for ev in ("WINDOW_BLUR", "TAB_SWITCH"):
        assert (
            client.post(
                "/api/student/telemetry",
                headers=h,
                json={"event_type": ev, "details": {"detail": "load"}},
            ).status_code
            == 200
        )
    s = client.post("/api/student/submit", headers=h, json={"password": "s-finish"})
    assert s.status_code == 200, s.text
    return time.time() - t0


def test_full_lab_concurrently(client, fac, stress_slot):
    from main import ip_limiter

    # Temporarily increase IP limit for this stress test
    original_limit = ip_limiter.limit
    ip_limiter.limit = 500  # Allow 500 requests for 60 concurrent students
    ip_limiter._hits.clear()  # Clear any accumulated hits

    try:
        t0 = time.time()
        workers = int(os.environ.get("STRESS_WORKERS", str(min(N, 60))))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            durations = list(pool.map(lambda i: _journey(client, i), range(N)))
        total = time.time() - t0
        cands = client.get(
            f"/api/faculty/slots/{stress_slot['id']}/candidates", headers=fac
        ).json()["candidates"]
        assert sum(1 for c in cands if c["status"] == "SUBMITTED") == N
        from database import repo

        odd = []
        for c in cands:
            browser_events = repo.select(
                "security_telemetry",
                {
                    "slot_id": stress_slot["id"],
                    "roll_number": c["roll_number"],
                    "source": "BROWSER",
                },
            )
            if len(browser_events) != 2:
                odd.append((c["roll_number"], len(browser_events)))
        assert (
            not odd
        ), f"Expected 2 browser violations per candidate, got anomalies: {odd}"
        subs = client.get(
            f"/api/faculty/slots/{stress_slot['id']}/submissions", headers=fac
        ).json()["submissions"]
        assert len({s["hmac_signature"] for s in subs}) == N
        print(
            f"\n{N} full student journeys in {total:.1f}s (slowest {max(durations):.1f}s, mean {sum(durations) / N:.1f}s)"
        )
    finally:
        # Restore original limit
        ip_limiter.limit = original_limit
