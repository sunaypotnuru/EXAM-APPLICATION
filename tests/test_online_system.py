"""
End-to-end tests for UAI Lab Examinations v7 (API, security rules, sandbox,
SQL labs, realtime channels, sealing, evaluation and exports).
"""

import io
import time
import zipfile

import pytest

from conftest import auth, student_login


# ---------------------------------------------------------------- auth & access control
def test_health_and_languages(client):
    assert client.get("/api/health").json()["status"] == "ok"
    langs = {
        item["id"]: item
        for item in client.get("/api/public/languages").json()["languages"]
    }
    for lang in ("python", "c", "cpp", "java", "javascript", "sql"):
        assert lang in langs


def test_faculty_endpoints_require_auth(client):
    for path in (
        "/api/faculty/slots",
        "/api/faculty/dashboard",
        "/api/faculty/students",
        "/api/faculty/users",
        "/api/faculty/telemetry",
    ):
        assert client.get(path).status_code == 401, path
    assert (
        client.post(
            "/api/faculty/login",
            json={"email": "admin@example.test", "password": "wrong"},
        ).status_code
        == 401
    )


def test_student_endpoints_require_token(client):
    for method, path in (
        ("get", "/api/student/files"),
        ("get", "/api/student/paper"),
        ("post", "/api/student/submit"),
        ("put", "/api/student/files"),
    ):
        r = (
            getattr(client, method)(path, json={})
            if method != "get"
            else client.get(path)
        )
        assert r.status_code in (401, 422), (path, r.status_code)


def test_student_login_rules(client, live_slot):
    lab = live_slot["exam_lab_id"]
    assert (
        student_login(client, lab, "UAITEST000", "pw-test", entry="WRONG").status_code
        == 401
    )
    assert (
        student_login(client, lab, "UAITEST000", "bad-pw", entry="enter-1").status_code
        == 401
    )
    assert (
        student_login(
            client, lab, "NOTENROLLED", "pw-test", entry="enter-1"
        ).status_code
        == 401
    )
    assert (
        student_login(
            client, "UAIEXAM-NOPE", "UAITEST000", "pw-test", entry="enter-1"
        ).status_code
        == 401
    )
    r = student_login(client, lab, "uaitest000", "pw-test", entry="enter-1")
    assert r.status_code == 200, r.text
    st = r.json()["state"]
    assert (
        st["status"] == "REGISTERED" and st["slot"]["faculty_in_charge"] == "Dr. Test"
    )
    assert "entry_password" not in st["slot"] and "finish_password" not in st["slot"]


def test_draft_slot_blocks_login(client, fac):
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-TEST-DRAFT",
            "exam_title": "Draft",
            "subject_id": "sub-001",
            "faculty_in_charge": "X",
            "target_year": "2nd Year",
            "entry_password": "e-123",
            "viva_password": "v-123",
            "finish_password": "f-123",
        },
    )
    assert r.status_code == 200
    assert (
        student_login(
            client, "UAIEXAM-TEST-DRAFT", "UAITEST001", "pw-test", entry="e-123"
        ).status_code
        == 403
    )
    # duplicate lab id rejected; identical passwords rejected; faculty in charge required
    assert (
        client.post(
            "/api/faculty/slots",
            headers=fac,
            json={
                "exam_lab_id": "UAIEXAM-TEST-DRAFT",
                "exam_title": "x",
                "faculty_in_charge": "X",
                "entry_password": "a-123",
                "viva_password": "b-123",
                "finish_password": "c-123",
            },
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/faculty/slots",
            headers=fac,
            json={
                "exam_lab_id": "UAIEXAM-TEST-SAME",
                "exam_title": "x",
                "faculty_in_charge": "X",
                "entry_password": "same1",
                "viva_password": "same1",
                "finish_password": "same1",
            },
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/faculty/slots",
            headers=fac,
            json={
                "exam_lab_id": "UAIEXAM-TEST-NOFAC",
                "exam_title": "x",
                "faculty_in_charge": "",
                "entry_password": "a-123",
                "viva_password": "b-123",
                "finish_password": "c-123",
            },
        ).status_code
        == 400
    )


def test_slot_list_shows_subject_and_faculty(client, fac, live_slot):
    slots = client.get("/api/faculty/slots", headers=fac).json()["slots"]
    s = next(x for x in slots if x["exam_lab_id"] == "UAIEXAM-TEST-PY")
    assert (
        s["subject_name"].startswith("Data Structures")
        and s["faculty_in_charge"] == "Dr. Test"
    )
    assert s["total_candidates"] == 4


# ---------------------------------------------------------------- exam lifecycle
@pytest.fixture(scope="module")
def stu(client, live_slot):
    r = student_login(
        client, live_slot["exam_lab_id"], "UAITEST001", "pw-test", entry="enter-1"
    )
    h = auth(r)
    assert (
        client.get("/api/student/paper", headers=h).status_code == 403
    )  # not before start
    assert client.post("/api/student/start", headers=h).json()["status"] == "ACTIVE"
    return h


def test_paper_hides_other_sets_and_hidden_tests(client, stu):
    p = client.get("/api/student/paper", headers=stu).json()
    hidden = [t for t in p["test_cases"] if t.get("hidden")]
    assert hidden and "expected_output" not in hidden[0] and "stdin" not in hidden[0]
    files = client.get("/api/student/files", headers=stu).json()["files"]
    assert [f["file_path"] for f in files] == ["sum.py"]


def test_path_traversal_and_limits(client, stu):
    for bad in ("../x.py", "/etc/passwd", "a/../../b.py", ".hidden.py", "C:/win.py"):
        r = client.put(
            "/api/student/files",
            headers=stu,
            json={"files": [{"file_path": bad, "file_content": "x"}]},
        )
        assert r.status_code == 400, bad
    big = "x" * (600 * 1024)
    # File validation now returns 400 for oversized files (security fix)
    assert (
        client.put(
            "/api/student/files",
            headers=stu,
            json={"files": [{"file_path": "big.txt", "file_content": big}]},
        ).status_code
        == 400
    )


def test_save_run_and_visible_tests(client, stu):
    code = "a, b = map(int, input().split())\nprint(a + b)\n"
    assert (
        client.put(
            "/api/student/files",
            headers=stu,
            json={
                "files": [{"file_path": "sum.py", "file_content": code}],
                "keystrokes": 40,
            },
        ).status_code
        == 200
    )
    r = client.post(
        "/api/student/run", headers=stu, json={"entry_file": "sum.py", "stdin": "4 5\n"}
    ).json()
    assert r["exit_code"] == 0 and r["stdout"].strip() == "9"
    t = client.post("/api/student/tests/run", headers=stu, json={}).json()
    assert t["score"] == 4 and t["max_score"] == 4  # hidden test not run for students
    assert all(not x["hidden"] for x in t["results"])


def test_rename_delete(client, stu):
    client.put(
        "/api/student/files",
        headers=stu,
        json={"files": [{"file_path": "helper.py", "file_content": "X = 1\n"}]},
    )
    assert (
        client.post(
            "/api/student/files/rename",
            headers=stu,
            json={"old_path": "helper.py", "new_path": "util/helper2.py"},
        ).status_code
        == 200
    )
    paths = [
        f["file_path"]
        for f in client.get("/api/student/files", headers=stu).json()["files"]
    ]
    assert "util/helper2.py" in paths and "helper.py" not in paths
    assert (
        client.post(
            "/api/student/files/delete",
            headers=stu,
            json={"file_path": "util/helper2.py"},
        ).status_code
        == 200
    )


def test_sandbox_isolation(client, stu):
    code = (
        "import os, socket\n"
        "print('ENV_LEAK', any(k.startswith(('SUPABASE','APP_SECRET','EXAM_HMAC','MYSQL_ROOT','POSTGRES_PASSWORD')) for k in os.environ))\n"
        "try:\n    open('/proc/1/environ').read(); print('PROC1 readable')\nexcept Exception: print('PROC1 blocked')\n"
    )
    client.put(
        "/api/student/files",
        headers=stu,
        json={"files": [{"file_path": "probe.py", "file_content": code}]},
    )
    r = client.post(
        "/api/student/run", headers=stu, json={"entry_file": "probe.py"}
    ).json()
    assert "ENV_LEAK False" in r["stdout"], r
    client.put(
        "/api/student/files",
        headers=stu,
        json={
            "files": [{"file_path": "loop.py", "file_content": "while True: pass\n"}]
        },
    )
    t0 = time.monotonic()
    r = client.post(
        "/api/student/run", headers=stu, json={"entry_file": "loop.py"}
    ).json()
    assert r["exit_code"] != 0 and time.monotonic() - t0 < 45
    client.put(
        "/api/student/files",
        headers=stu,
        json={
            "files": [
                {
                    "file_path": "spam.py",
                    "file_content": "while True: print('x'*1000)\n",
                }
            ]
        },
    )
    r = client.post(
        "/api/student/run", headers=stu, json={"entry_file": "spam.py"}
    ).json()
    assert "OUTPUT LIMIT" in r["stderr"] or r["truncated"]


@pytest.mark.parametrize(
    "name,code,stdin,expect",
    [
        (
            "hello.c",
            '#include <stdio.h>\nint main(){int a;scanf("%d",&a);printf("%d\\n",a*3);return 0;}\n',
            "7\n",
            "21",
        ),
        (
            "hello.cpp",
            "#include <iostream>\nint main(){int a;std::cin>>a;std::cout<<a+1<<std::endl;}\n",
            "41\n",
            "42",
        ),
        (
            "Main.java",
            "import java.util.*;\npublic class Main{public static void main(String[] x){Scanner s=new Scanner(System.in);System.out.println(s.nextInt()*2);}}\n",
            "21\n",
            "42",
        ),
        (
            "app.js",
            "const l=require('fs').readFileSync(0,'utf8').trim();console.log(Number(l)+2);\n",
            "40\n",
            "42",
        ),
        ("run.sh", "read x\necho $((x+1))\n", "41\n", "42"),
    ],
)
def test_polyglot(client, stu, name, code, stdin, expect):
    import polyglot_sandbox as sb

    lang = sb.detect_language(name)
    if not sb.LANGUAGES[lang]["bin"]:
        pytest.skip(f"{lang} toolchain not installed here")
    client.put(
        "/api/student/files",
        headers=stu,
        json={"files": [{"file_path": name, "file_content": code}]},
    )
    r = client.post(
        "/api/student/run", headers=stu, json={"entry_file": name, "stdin": stdin}
    ).json()
    assert r["exit_code"] == 0 and expect in r["stdout"], r


def test_compile_error_diagnostics(client, stu):
    import polyglot_sandbox as sb

    if not sb.LANGUAGES["cpp"]["bin"]:
        pytest.skip("g++ missing")
    client.put(
        "/api/student/files",
        headers=stu,
        json={
            "files": [
                {"file_path": "bad.cpp", "file_content": "int main(){ return x; }\n"}
            ]
        },
    )
    r = client.post(
        "/api/student/run", headers=stu, json={"entry_file": "bad.cpp"}
    ).json()
    assert (
        r.get("is_compile_error")
        and r["diagnostics"]
        and r["diagnostics"][0]["line"] == 1
    )


def test_sqlite_lab(client, stu):
    sql = "CREATE TABLE t(id INTEGER, n TEXT);\nINSERT INTO t VALUES (1,'a'),(2,'b');\nSELECT COUNT(*) AS c FROM t;\n"
    client.put(
        "/api/student/files",
        headers=stu,
        json={"files": [{"file_path": "q.sql", "file_content": sql}]},
    )
    r = client.post(
        "/api/student/run", headers=stu, json={"entry_file": "q.sql"}
    ).json()
    assert "2" in r["stdout"] and r["exit_code"] == 0, r


def test_interactive_terminal_ws(client, stu):
    client.put(
        "/api/student/files",
        headers=stu,
        json={
            "files": [
                {
                    "file_path": "ask.py",
                    "file_content": "n = input('Name? ')\nprint('Hello', n)\n",
                }
            ]
        },
    )
    token = stu["Authorization"].split()[1]
    out = ""
    with client.websocket_connect(f"/ws/run?token={token}&entry_file=ask.py") as ws:
        while True:
            m = ws.receive_json()
            if m["type"] == "stdout":
                out += m["data"]
                if "Name?" in out and "Hello" not in out:
                    ws.send_json({"type": "stdin", "data": "Nandan\r"})
            if m["type"] in ("exit", "error"):
                break
    assert "Hello Nandan" in out, out


# ---------------------------------------------------------------- proctoring
def test_telemetry_severity_and_autolock(client, fac, live_slot):
    h = auth(
        student_login(
            client, live_slot["exam_lab_id"], "UAITEST002", "pw-test", entry="enter-1"
        )
    )
    client.post("/api/student/start", headers=h)
    r = client.post(
        "/api/student/telemetry",
        headers=h,
        json={"event_type": "WATCHDOG_AGENT_ONLINE", "details": {}},
    ).json()
    assert r["violation_points"] == 0  # informational events never count
    for ev in ("DEVTOOLS_OPEN", "MULTIPLE_MONITORS"):
        r = client.post(
            "/api/student/telemetry",
            headers=h,
            json={"event_type": ev, "details": {"detail": "x", "severity": "INFO"}},
        ).json()
    assert (
        r["is_locked"] is True and r["violation_points"] >= 6
    )  # client cannot downgrade severity
    assert (
        client.put(
            "/api/student/files",
            headers=h,
            json={"files": [{"file_path": "sum.py", "file_content": "x"}]},
        ).status_code
        == 423
    )
    tel = client.get(
        f"/api/faculty/slots/{live_slot['id']}/candidates/UAITEST002/telemetry",
        headers=fac,
    ).json()["telemetry"]
    assert any(t["event_type"] == "AUTO_LOCKED" for t in tel)
    # unlock keeps the evidence and resets the strike counter
    client.post(
        f"/api/faculty/slots/{live_slot['id']}/candidates/UAITEST002/unlock",
        headers=fac,
    )
    tel2 = client.get(
        f"/api/faculty/slots/{live_slot['id']}/candidates/UAITEST002/telemetry",
        headers=fac,
    ).json()["telemetry"]
    assert len(tel2) > len(tel)
    assert client.get("/api/student/state", headers=h).json()["is_locked"] is False


def test_single_session_enforced(client, live_slot):
    h1 = auth(
        student_login(
            client, live_slot["exam_lab_id"], "UAITEST003", "pw-test", entry="enter-1"
        )
    )
    assert client.get("/api/student/state", headers=h1).status_code == 200
    h2 = auth(
        student_login(
            client,
            live_slot["exam_lab_id"],
            "UAITEST003",
            "pw-test",
            entry="enter-1",
            fp="other-device",
        )
    )
    r = client.get("/api/student/state", headers=h1)
    assert r.status_code == 401 and "SESSION_REVOKED" in r.json()["detail"]
    assert client.get("/api/student/state", headers=h2).status_code == 200


def test_student_realtime_lock_push(client, fac, live_slot):
    from concurrent.futures import CancelledError

    h = auth(
        student_login(
            client, live_slot["exam_lab_id"], "UAITEST003", "pw-test", entry="enter-1"
        )
    )
    client.post("/api/student/start", headers=h)
    token = h["Authorization"].split()[1]
    verified = False
    try:
        with client.websocket_connect(f"/ws/student?token={token}") as ws:
            assert ws.receive_json()["type"] == "state"
            client.post(
                f"/api/faculty/slots/{live_slot['id']}/candidates/UAITEST003/lock",
                headers=fac,
                json={"reason": "test"},
            )
            for _ in range(10):
                m = ws.receive_json()
                if m["type"] == "locked":
                    break
            assert m["type"] == "locked" and m["reason"] == "test"
            client.post(
                f"/api/faculty/slots/{live_slot['id']}/candidates/UAITEST003/unlock",
                headers=fac,
            )
            for _ in range(10):
                m = ws.receive_json()
                if m["type"] == "unlocked":
                    break
            assert m["type"] == "unlocked"
            verified = True
            try:
                ws.close()
            except Exception:
                pass
    except CancelledError:
        pass
    assert verified


def test_faculty_ws_receives_anomalies(client, fac, live_slot):
    from concurrent.futures import CancelledError

    h = auth(
        student_login(
            client, live_slot["exam_lab_id"], "UAITEST003", "pw-test", entry="enter-1"
        )
    )
    client.post("/api/student/start", headers=h)
    token = fac["Authorization"].split()[1]
    verified = False
    try:
        with client.websocket_connect(
            f"/ws/faculty?token={token}&slot_id={live_slot['id']}"
        ) as ws:
            assert ws.receive_json()["event"] == "hello"
            client.post(
                "/api/student/telemetry",
                headers=h,
                json={"event_type": "TAB_SWITCH", "details": {"detail": "test"}},
            )
            m = None
            for _ in range(10):
                m = ws.receive_json()
                if m.get("event") == "telemetry":
                    break
            assert m is not None
            assert (
                m["telemetry"]["event_type"] == "TAB_SWITCH"
                and m["telemetry"]["severity"] == "HIGH"
            )
            verified = True
            try:
                ws.close()
            except Exception:
                pass
    except CancelledError:
        pass  # Starlette TestClient portal exit timing on Windows
    assert verified


def test_viva_pause_freezes_timer(client, live_slot):
    h = auth(
        student_login(
            client, live_slot["exam_lab_id"], "UAITEST001", "pw-test", entry="enter-1"
        )
    )
    client.post("/api/student/start", headers=h)
    assert (
        client.post(
            "/api/student/viva",
            headers=h,
            json={"action": "PAUSE", "password": "wrong"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/student/viva",
            headers=h,
            json={"action": "PAUSE", "password": "wrong_password_2"},
        ).status_code
        == 401
    )
    st = client.post(
        "/api/student/viva", headers=h, json={"action": "PAUSE", "password": "viva-1"}
    ).json()
    assert st["is_paused"]
    rem1 = st["timing"]["remaining_seconds"]
    assert (
        client.put(
            "/api/student/files",
            headers=h,
            json={"files": [{"file_path": "sum.py", "file_content": "x"}]},
        ).status_code
        == 423
    )
    time.sleep(2.2)
    rem2 = client.get("/api/student/state", headers=h).json()["timing"][
        "remaining_seconds"
    ]
    assert abs(rem1 - rem2) <= 1
    assert (
        client.post(
            "/api/student/viva",
            headers=h,
            json={"action": "RESUME", "password": "viva-1"},
        ).json()["is_paused"]
        is False
    )


def test_extend_time(client, fac, live_slot):
    h = auth(
        student_login(
            client, live_slot["exam_lab_id"], "UAITEST001", "pw-test", entry="enter-1"
        )
    )
    before = client.get("/api/student/state", headers=h).json()["timing"][
        "remaining_seconds"
    ]
    client.post(
        f"/api/faculty/slots/{live_slot['id']}/candidates/UAITEST001/extend",
        headers=fac,
        json={"minutes": 10},
    )
    after = client.get("/api/student/state", headers=h).json()["timing"][
        "remaining_seconds"
    ]
    assert after - before >= 590


def test_live_slot_is_frozen(client, fac, live_slot):
    r = client.put(
        f"/api/faculty/slots/{live_slot['id']}/papers/SET_A",
        headers=fac,
        json={"title": "changed"},
    )
    assert r.status_code == 409
    r = client.put(
        f"/api/faculty/slots/{live_slot['id']}",
        headers=fac,
        json={"duration_mins": 999},
    )
    assert r.status_code == 409
    r = client.put(
        f"/api/faculty/slots/{live_slot['id']}", headers=fac, json={"room": "Lab 9"}
    )
    assert r.status_code == 200 and r.json()["room"] == "Lab 9"


# ---------------------------------------------------------------- agent
def test_agent_register_and_heartbeat(client, fac, live_slot):
    r = client.post(
        "/api/agent/register",
        json={
            "exam_lab_id": live_slot["exam_lab_id"],
            "entry_password": "nope",
            "roll_number": "UAITEST001",
        },
    )
    assert r.status_code == 401
    r = client.post(
        "/api/agent/register",
        json={
            "exam_lab_id": live_slot["exam_lab_id"],
            "entry_password": "enter-1",
            "roll_number": "UAITEST001",
        },
    ).json()
    hb = {
        "slot_id": r["slot_id"],
        "roll_number": "UAITEST001",
        "agent_key": r["agent_key"],
        "info": {"hostname": "LAB-PC-07", "monitors": 2},
        "events": [
            {
                "event_type": "BLACKLISTED_PROCESS_KILLED",
                "details": {"detail": "Terminated chatgpt.exe"},
            }
        ],
    }
    assert (
        client.post(
            "/api/agent/heartbeat", json={**hb, "agent_key": "forged"}
        ).status_code
        == 401
    )
    resp = client.post("/api/agent/heartbeat", json=hb).json()
    assert resp["command"] in (
        "continue",
        "locked",
    )  # re-logins during the exam add strike points
    tel = client.get(
        f"/api/faculty/slots/{live_slot['id']}/candidates/UAITEST001/telemetry",
        headers=fac,
    ).json()["telemetry"]
    assert any(
        t["event_type"] == "BLACKLISTED_PROCESS_KILLED" and t["source"] == "AGENT"
        for t in tel
    )
    files = client.get(
        f"/api/faculty/slots/{live_slot['id']}/candidates/UAITEST001/files", headers=fac
    ).json()
    assert files["presence"]["agent_online"] is True


def test_kiosk_launcher_personalised(client, live_slot):
    h = auth(
        student_login(
            client, live_slot["exam_lab_id"], "UAITEST001", "pw-test", entry="enter-1"
        )
    )
    # v2 native architecture replaces personalized .bat downloads with single-use .examproctor / ticket URIs
    assert client.get("/api/student/kiosk-launcher", headers=h).status_code == 410
    assert client.get("/api/kiosk/launcher.bat").status_code == 410
    lf = client.get("/api/student/kiosk-launchfile", headers=h)
    assert lf.status_code == 200, lf.text
    assert lf.json()["roll_number"] == "UAITEST001"
    assert lf.json()["ticket"]


# ---------------------------------------------------------------- submission & grading
def test_submit_requires_finish_password_and_seals(client, fac, live_slot):
    h = auth(
        student_login(
            client, live_slot["exam_lab_id"], "UAITEST001", "pw-test", entry="enter-1"
        )
    )
    client.post("/api/student/start", headers=h)
    assert (
        client.post(
            "/api/student/submit", headers=h, json={"password": "viva-1"}
        ).status_code
        == 401
    )
    r = client.post(
        "/api/student/submit",
        headers=h,
        json={
            "password": "finish-1",
            "files": [
                {
                    "file_path": "sum.py",
                    "file_content": "a, b = map(int, input().split())\nprint(a + b)\n",
                }
            ],
        },
    )
    assert r.status_code == 200, r.text
    assert len(r.json()["hmac_signature"]) == 64
    assert (
        student_login(
            client, live_slot["exam_lab_id"], "UAITEST001", "pw-test", entry="enter-1"
        ).status_code
        == 403
    )
    ev = client.get(
        f"/api/faculty/slots/{live_slot['id']}/candidates/UAITEST001/evidence",
        headers=fac,
    )
    assert ev.status_code == 200
    v = client.post(
        "/api/faculty/verify-evidence",
        headers=fac,
        files={"file": ("e.py", ev.content)},
    ).json()
    assert v["valid"] and v["metadata"]["roll_number"] == "UAITEST001"
    tampered = ev.content.replace(b"print(a + b)", b"print(a - b)")
    assert (
        client.post(
            "/api/faculty/verify-evidence",
            headers=fac,
            files={"file": ("e.py", tampered)},
        ).json()["valid"]
        is False
    )
    res = client.post(
        f"/api/faculty/slots/{live_slot['id']}/candidates/UAITEST001/evaluate",
        headers=fac,
    ).json()
    assert res["score"] == 10 and res["max_score"] == 10  # hidden test included


def test_force_submit_and_complete_seals_everyone(client, fac, live_slot):
    sid = live_slot["id"]
    h = auth(
        student_login(
            client, live_slot["exam_lab_id"], "UAITEST000", "pw-test", entry="enter-1"
        )
    )
    client.post("/api/student/start", headers=h)
    client.put(
        "/api/student/files",
        headers=h,
        json={"files": [{"file_path": "sum.py", "file_content": "print('wip')\n"}]},
    )
    r = client.post(f"/api/faculty/slots/{sid}/complete", headers=fac).json()
    assert r["sealed"] >= 1 and r["slot"]["status"] == "COMPLETED"
    cands = {
        c["roll_number"]: c
        for c in client.get(f"/api/faculty/slots/{sid}/candidates", headers=fac).json()[
            "candidates"
        ]
    }
    assert (
        cands["UAITEST000"]["status"] == "SUBMITTED"
        and cands["UAITEST000"]["submit_mode"] == "SLOT_COMPLETED"
    )
    drafts = client.get(
        f"/api/faculty/slots/{sid}/candidates/UAITEST000/files", headers=fac
    ).json()["files"]
    assert drafts, "drafts must never be purged on completion"


def test_exports(client, fac, live_slot):
    sid = live_slot["id"]
    z = client.get(f"/api/faculty/slots/{sid}/export.zip", headers=fac)
    assert z.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    for must in (
        "EXAM_SLOT_DETAILS.json",
        "RESULTS.csv",
        "SECURITY_TELEMETRY_AUDIT.csv",
        "EXAM_SUBMISSION_ROSTER.csv",
        "FACULTY_AUDIT_LOG.csv",
    ):
        assert must in names
    assert any(
        n.startswith("ANSWER_SCRIPTS_BY_SET/") and n.endswith(".py") for n in names
    )
    assert (
        client.get(f"/api/faculty/slots/{sid}/results.xlsx", headers=fac).status_code
        == 200
    )
    token = fac["Authorization"].split()[1]
    assert (
        client.get(f"/api/faculty/slots/{sid}/results.csv?token={token}").status_code
        == 200
    )  # download links
    assert (
        client.get(f"/api/faculty/slots/{sid}/similarity", headers=fac).status_code
        == 200
    )


def test_directory_upload_and_roles(client, fac):
    csv_data = "Roll Number,Full Name,Year,Password\nUAICSV001,Csv One,1st Year,p1234\nUAICSV002,Csv Two,,p1234\n"
    r = client.post(
        "/api/faculty/students/upload",
        headers=fac,
        files={"file": ("s.csv", csv_data.encode())},
        data={"target_year": "4th Year"},
    ).json()
    assert r["enrolled_count"] == 2
    years = {
        s["roll_number"]: s["year"]
        for s in client.get("/api/faculty/students", headers=fac).json()["students"]
    }
    assert years["UAICSV001"] == "1st Year" and years["UAICSV002"] == "4th Year"
    assert all(
        "password_hash" not in s
        for s in client.get("/api/faculty/students", headers=fac).json()["students"]
    )
    client.post(
        "/api/faculty/users",
        headers=fac,
        json={
            "email": "inv@universalai.in",
            "password": "Invigil123!",
            "full_name": "Invigilator",
            "role": "INVIGILATOR",
        },
    )  # Fixed: strong password
    t = client.post(
        "/api/faculty/login",
        json={"email": "inv@universalai.in", "password": "Invigil123!"},
    ).json()[
        "token"
    ]  # Fixed: strong password
    ih = {"Authorization": f"Bearer {t}"}
    assert client.get("/api/faculty/slots", headers=ih).status_code == 200
    assert (
        client.post(
            "/api/faculty/slots",
            headers=ih,
            json={
                "exam_lab_id": "X1",
                "exam_title": "x",
                "faculty_in_charge": "x",
                "entry_password": "a-123",
                "viva_password": "b-123",
                "finish_password": "c-123",
            },
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/faculty/users",
            headers=ih,
            json={"email": "z@z.in", "password": "Strong123!", "full_name": "z"},
        ).status_code
        == 403
    )  # Fixed: strong password


def test_deadline_auto_submit(client, fac):
    import exam_service
    from database import repo

    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-TEST-TIME",
            "exam_title": "Timer",
            "subject_id": "sub-002",
            "faculty_in_charge": "T",
            "target_year": "2nd Year",
            "entry_password": "e-999",
            "viva_password": "v-999",
            "finish_password": "f-999",
            "duration_mins": 5,
            "num_sets": 1,
            "auto_enroll": True,
        },
    )
    slot = r.json()["slot"]
    client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac)
    h = auth(
        student_login(
            client, "UAIEXAM-TEST-TIME", "UAITEST000", "pw-test", entry="e-999"
        )
    )
    client.post("/api/student/start", headers=h)
    # move the start time 6 minutes into the past
    past = exam_service._now().replace(microsecond=0)
    from datetime import timedelta

    repo.update(
        "candidates",
        {"start_time": (past - timedelta(minutes=6)).isoformat()},
        {"slot_id": slot["id"], "roll_number": "UAITEST000"},
    )
    exam_service.service._cand_cache.clear()
    assert (
        client.put(
            "/api/student/files",
            headers=h,
            json={"files": [{"file_path": "late.py", "file_content": "x"}]},
        ).status_code
        == 410
    )
    import main

    main._monitor_tick(True)
    cands = client.get(f"/api/faculty/slots/{slot['id']}/candidates", headers=fac).json()["candidates"]
    st = next(c for c in cands if c["roll_number"] == "UAITEST000")
    assert st["status"] == "SUBMITTED" and st["submit_mode"] == "TIMEOUT"


def test_batched_extend_time_and_os_shutdown_autosubmit(client, fac):
    """Verify batched slot-wide extend_time and /api/agent/os-shutdown auto-submission."""
    import exam_service

    r_slot = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-SHUT-ISOLATED",
            "exam_title": "Shutdown Auto-Submit Slot",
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
            "auto_enroll": False,
        },
    )
    assert r_slot.status_code == 200, r_slot.text
    slot = r_slot.json()["slot"]
    s1 = client.post(
        f"/api/faculty/slots/{slot['id']}/candidates",
        headers=fac,
        json={"roll_number": "2026SHUT01", "full_name": "Active Shut Student", "password": "pw-test"},
    )
    assert s1.status_code == 200, s1.text
    s2 = client.post(
        f"/api/faculty/slots/{slot['id']}/candidates",
        headers=fac,
        json={"roll_number": "2026SHUT02", "full_name": "Absent Shut Student", "password": "pw-test"},
    )
    assert s2.status_code == 200, s2.text
    assert client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac).status_code == 200

    # Student 1 logs in and starts exam; Student 2 stays REGISTERED (not started)
    h1 = auth(
        student_login(
            client, slot["exam_lab_id"], "2026SHUT01", "pw-test", entry="enter-1"
        )
    )
    assert client.post("/api/student/start", headers=h1).status_code == 200
    assert (
        client.put(
            "/api/student/files",
            headers=h1,
            json={"files": [{"file_path": "main.py", "file_content": "print('os restart')\n"}]},
        ).status_code
        == 200
    )

    # Batched slot-wide extend_time(+10 and -5) must update all non-submitted candidates
    r_ext = client.post(
        f"/api/faculty/slots/{slot['id']}/extend",
        headers=fac,
        json={"minutes": 10},
    )
    assert r_ext.status_code == 200, r_ext.text
    assert r_ext.json()["updated"] >= 2

    c1_after = exam_service.service.get_candidate(slot["id"], "2026SHUT01", fresh=True)
    c2_after = exam_service.service.get_candidate(slot["id"], "2026SHUT02", fresh=True)
    assert int(c1_after.get("extra_mins") or 0) == 10
    assert int(c2_after.get("extra_mins") or 0) == 10

    r_red = client.post(
        f"/api/faculty/slots/{slot['id']}/extend",
        headers=fac,
        json={"minutes": -5},
    )
    assert r_red.status_code == 200, r_red.text
    c1_red = exam_service.service.get_candidate(slot["id"], "2026SHUT01", fresh=True)
    assert int(c1_red.get("extra_mins") or 0) == 5

    # Agent reports OS restart/shutdown -> active exam auto-submits as OS_RESTART
    import main as _m

    akey = _m.agent_key(slot["id"], "2026SHUT01")
    r_bad = client.post(
        "/api/agent/os-shutdown",
        json={
            "slot_id": slot["id"],
            "roll_number": "2026SHUT01",
            "agent_key": "wrong-key",
            "reason": "wm_endsession",
        },
    )
    assert r_bad.status_code == 401

    r_shut = client.post(
        "/api/agent/os-shutdown",
        json={
            "slot_id": slot["id"],
            "roll_number": "2026SHUT01",
            "agent_key": akey,
            "reason": "wm_endsession",
        },
    )
    assert r_shut.status_code == 200, r_shut.text
    data = r_shut.json()
    assert data["auto_submitted"] is True
    assert data["status"] == "SUBMITTED"
    assert data["submit_mode"] == "FORCED"

    # Verify OS_SHUTDOWN_AUTOSUBMIT event was logged in security_telemetry
    import database as _db

    telem_rows = _db.repo.select(
        "security_telemetry",
        {"slot_id": slot["id"], "roll_number": "2026SHUT01"},
        limit=50,
    )
    assert any(r.get("event_type") == "OS_SHUTDOWN_AUTOSUBMIT" for r in telem_rows)

    # Idempotent repeat call returns already-submitted without error
    r_shut2 = client.post(
        "/api/agent/os-shutdown",
        json={
            "slot_id": slot["id"],
            "roll_number": "2026SHUT01",
            "agent_key": akey,
            "reason": "sigterm",
        },
    )
    assert r_shut2.status_code == 200
    assert r_shut2.json()["auto_submitted"] is False
    assert r_shut2.json()["status"] == "SUBMITTED"

