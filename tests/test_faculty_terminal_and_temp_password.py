"""
===============================================================================
Tests for:
1. Faculty interactive PTY / pipe execution WebSocket (/ws/faculty/run)
2. Slot-only temporary candidate passwords after exam launch (leaving
   student_accounts Admin directory password completely untouched)
3. Multi-mode auto-grading test evaluation semantics (C++ BST / stdout modes)
4. UI wiring & kiosk duplicate-folder / targeted Recycle Bin cleanup guards
===============================================================================
"""

from pathlib import Path

from conftest import auth, student_login


def test_temp_password_after_launch_is_slot_only_preserving_admin_directory(client, fac):
    """
    Issuing a temporary password during a LAUNCHED exam must allow login in THAT slot,
    invalidate the old password for THAT slot only, and NEVER alter student_accounts
    (the Admin directory password) or other exam slots.
    """
    from database import repo
    from security import verify_password

    roll = "2026TMPDIR01"
    master_pw = "AdminMaster#2026"

    # 1. Create global student directory account via Admin/Faculty directory API
    r_stu = client.post(
        "/api/faculty/students",
        headers=fac,
        json={
            "roll_number": roll,
            "full_name": "Temp Pw Student",
            "password": master_pw,
            "year": "3rd Year",
            "department": "Computer Science & Engineering",
        },
    )
    assert r_stu.status_code == 200, r_stu.text

    # 2. Create two slots; enroll student from directory into both
    def _create_slot(lab_id):
        res = client.post(
            "/api/faculty/slots",
            headers=fac,
            json={
                "exam_lab_id": lab_id,
                "exam_title": f"Exam {lab_id}",
                "faculty_in_charge": "Prof. Test",
                "faculty_email": "admin@example.test",
                "target_year": "3rd Year",
                "subject_id": "sub-tmp-01",
                "duration_mins": 30,
                "entry_password": "entry-tmp-1",
                "viva_password": "viva-tmp-1",
                "finish_password": "fin-tmp-1",
            },
        )
        assert res.status_code == 200, res.text
        return res.json()["slot"]["id"]

    slot1 = _create_slot("TMP-LAB-01")
    slot2 = _create_slot("TMP-LAB-02")
    assert client.post(
        f"/api/faculty/slots/{slot1}/candidates/enroll",
        headers=fac,
        json={"roll_numbers": [roll]},
    ).status_code == 200
    assert client.post(
        f"/api/faculty/slots/{slot2}/candidates/enroll",
        headers=fac,
        json={"roll_numbers": [roll]},
    ).status_code == 200

    # Launch both slots
    assert client.post(f"/api/faculty/slots/{slot1}/launch", headers=fac).status_code == 200
    assert client.post(f"/api/faculty/slots/{slot2}/launch", headers=fac).status_code == 200

    # 3. Student forgets directory password at exam hall -> faculty issues slot1 temp password AFTER LAUNCH
    temp_pw = "TMP-HALL-9482"
    r_reset = client.post(
        f"/api/faculty/slots/{slot1}/candidates/{roll}/reset-password",
        headers=fac,
        json={"password": temp_pw},
    )
    assert r_reset.status_code == 200, r_reset.text
    assert r_reset.json().get("scope") == "SLOT_ONLY"

    # Old master password must fail for slot1, temp password must succeed for slot1
    r_fail = student_login(client, "TMP-LAB-01", roll, password=master_pw, entry="entry-tmp-1")
    assert r_fail.status_code == 401
    r_ok1 = student_login(client, "TMP-LAB-01", roll, password=temp_pw, entry="entry-tmp-1")
    assert r_ok1.status_code == 200, r_ok1.text

    # 4. Admin academic_students master password must remain 100% untouched
    acct_rows = repo.select("academic_students", {"roll_number": roll}, limit=1)
    assert len(acct_rows) == 1
    assert verify_password(master_pw, acct_rows[0]["password_hash"]) is True
    assert acct_rows[0].get("password_plain", master_pw) == master_pw

    # And slot2 (same student) must still log in with the untouched Admin master password
    r_ok2 = student_login(client, "TMP-LAB-02", roll, password=master_pw, entry="entry-tmp-1")
    assert r_ok2.status_code == 200, r_ok2.text

    # 5. Once candidate submits in slot1, temporary password reset returns 409 Conflict
    stu_hdr = auth(r_ok1)
    assert client.post("/api/student/start", headers=stu_hdr).status_code == 200
    assert client.post(
        "/api/student/submit",
        headers=stu_hdr,
        json={"password": "fin-tmp-1"},
    ).status_code == 200
    r_after_sub = client.post(
        f"/api/faculty/slots/{slot1}/candidates/{roll}/reset-password",
        headers=fac,
        json={"password": "TMP-TOO-LATE"},
    )
    assert r_after_sub.status_code == 409

    # 6. Once slot is COMPLETED, temporary password reset also returns 409 Conflict
    assert client.post(f"/api/faculty/slots/{slot2}/complete", headers=fac).status_code == 200
    r_after_comp = client.post(
        f"/api/faculty/slots/{slot2}/candidates/{roll}/reset-password",
        headers=fac,
        json={"password": "TMP-AFTER-CLOSE"},
    )
    assert r_after_comp.status_code == 409


def test_faculty_interactive_terminal_websocket_paper_and_candidate(client, fac):
    """Verify /ws/faculty/run supports live interactive stdin/stdout for paper starter code & candidate viva runs."""
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "FAC-TERM-01",
            "exam_title": "Interactive Terminal Lab",
            "faculty_in_charge": "Prof. Term",
            "faculty_email": "admin@example.test",
            "target_year": "3rd Year",
            "subject_id": "sub-term-01",
            "duration_mins": 30,
            "entry_password": "entry-term-1",
            "viva_password": "viva-term-1",
            "finish_password": "fin-term-1",
        },
    )
    assert r.status_code == 200, r.text
    slot_id = r.json()["slot"]["id"]
    fac_token = fac["Authorization"].split()[1]

    # 1. Paper authoring: pass unsaved code in initial WS init payload and type stdin live when prompted
    out_paper = ""
    exit_code_paper = None
    with client.websocket_connect(
        f"/ws/faculty/run?token={fac_token}&slot_id={slot_id}&set_code=SET_A&entry_file=bst_sum.py&expect_init=1"
    ) as ws:
        ws.send_json(
            {
                "type": "init",
                "entry_file": "bst_sum.py",
                "files": [
                    {
                        "file_path": "bst_sum.py",
                        "file_content": (
                            "n = int(input('Enter n: '))\n"
                            "vals = list(map(int, input('Enter elements: ').split()))\n"
                            "print('TREE_SUM=', sum(vals[:n]))\n"
                        ),
                    }
                ],
            }
        )
        sent_n = False
        sent_vals = False
        while True:
            m = ws.receive_json()
            if m["type"] == "stdout":
                out_paper += m["data"]
                if "Enter n:" in out_paper and not sent_n:
                    sent_n = True
                    ws.send_json({"type": "stdin", "data": "4\n"})
                if "Enter elements:" in out_paper and not sent_vals:
                    sent_vals = True
                    ws.send_json({"type": "stdin", "data": "10 20 5 15\n"})
            elif m["type"] == "exit":
                exit_code_paper = m.get("exit_code")
                break
            elif m["type"] == "error":
                raise AssertionError(f"Unexpected WS error: {m}")
    assert exit_code_paper == 0
    assert "TREE_SUM= 50" in out_paper, out_paper

    # 2. Candidate viva / review run by roll number
    roll = "2026TRM01"
    assert client.post(
        f"/api/faculty/slots/{slot_id}/candidates",
        headers=fac,
        json={"roll_number": roll, "full_name": "Term Student", "password": "pw123"},
    ).status_code == 200
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac).status_code == 200
    stu = auth(student_login(client, "FAC-TERM-01", roll, password="pw123", entry="entry-term-1"))
    assert client.post("/api/student/start", headers=stu).status_code == 200
    assert client.put(
        "/api/student/files",
        headers=stu,
        json={
            "files": [
                {
                    "file_path": "viva.py",
                    "file_content": "k = input('Key? ')\nprint('GOT:', k)\n",
                }
            ]
        },
    ).status_code == 200

    out_cand = ""
    sent_k = False
    with client.websocket_connect(
        f"/ws/faculty/run?token={fac_token}&slot_id={slot_id}&roll={roll}&entry_file=viva.py"
    ) as ws:
        while True:
            m = ws.receive_json()
            if m["type"] == "stdout":
                out_cand += m["data"]
                if "Key?" in out_cand and not sent_k:
                    sent_k = True
                    ws.send_json({"type": "stdin", "data": "BST42\n"})
            elif m["type"] in ("exit", "error"):
                break
    assert "GOT: BST42" in out_cand, out_cand

    # 3. Runtime/syntax error visibility
    err_seen = False
    with client.websocket_connect(
        f"/ws/faculty/run?token={fac_token}&slot_id={slot_id}&set_code=SET_A&entry_file=broken.py&expect_init=1"
    ) as ws:
        ws.send_json(
            {
                "type": "init",
                "entry_file": "broken.py",
                "files": [{"file_path": "broken.py", "file_content": "def oops(:\n  pass\n"}],
            }
        )
        while True:
            m = ws.receive_json()
            if m["type"] in ("stderr", "compile_error"):
                err_seen = True
            elif m["type"] == "stdout" and ("SyntaxError" in m.get("data", "") or "Error" in m.get("data", "")):
                err_seen = True
            if m["type"] == "exit":
                assert m.get("exit_code", 0) != 0
                break
            if m["type"] == "error":
                err_seen = True
                break
    assert err_seen is True

    # 4. RBAC: Invigilator must be rejected on /ws/faculty/run
    inv_email = "inv.term@example.test"
    client.post(
        "/api/faculty/users",
        headers=fac,
        json={
            "email": inv_email,
            "full_name": "Term Invigilator",
            "password": "InvigPassword#2026!",
            "role": "INVIGILATOR",
        },
    )
    inv_tok = client.post(
        "/api/faculty/login",
        json={"email": inv_email, "password": "InvigPassword#2026!"},
    ).json()["token"]
    with client.websocket_connect(
        f"/ws/faculty/run?token={inv_tok}&slot_id={slot_id}&set_code=SET_A"
    ) as ws:
        msg = ws.receive_json()
        assert msg["type"] == "error"


def test_grading_output_modes_and_ui_script_cleanup_wiring():
    """Verify grading output match modes (including BST prompt vs traversal cases), UI wiring, and kiosk cleanup scripts."""
    from grading import output_matches

    prompt_only_stdout = (
        "Enter the number of elements you want to store in the tree: "
        "Enter the integers you want to store in the tree:\n"
    )
    # Prompt-only program fails exact traversal checks, passes contains only if matching prompt
    assert output_matches(prompt_only_stdout, "10 20 30", "exact") is False
    assert output_matches(prompt_only_stdout, "10 20 30", "contains") is False
    assert output_matches(prompt_only_stdout, "Enter the integers you want to store in the tree:", "contains") is True

    # Program printing prompt + inorder traversal passes `contains` or `ignore_whitespace` / `exact` cleanly
    traversal_stdout = prompt_only_stdout + "10 20 30\n"
    assert output_matches(traversal_stdout, "10 20 30", "contains") is True
    assert output_matches("10  20\n30  \n", "10 20 30", "ignore_whitespace") is True

    root = Path(__file__).resolve().parents[1]
    papers_jsx = (root / "frontend" / "src" / "components" / "Faculty" / "pages" / "slot" / "PapersTab.jsx").read_text(encoding="utf-8")
    drawer_jsx = (root / "frontend" / "src" / "components" / "Faculty" / "CandidateDrawer.jsx").read_text(encoding="utf-8")
    cands_jsx = (root / "frontend" / "src" / "components" / "Faculty" / "pages" / "slot" / "CandidatesTab.jsx").read_text(encoding="utf-8")

    # Interactive terminal + slot-only temp password UI wiring
    assert "/ws/faculty/run" in papers_jsx and "FACULTY SANDBOX TERMINAL" in papers_jsx
    assert "/ws/faculty/run" in drawer_jsx and "VIVA / LIVE TERMINAL" in drawer_jsx
    assert "resetCandidatePassword" in drawer_jsx and "Temp Password" in drawer_jsx
    assert "Generate" in cands_jsx and "resetCandidatePassword" in cands_jsx

    # v2 native installer architecture uses installed binaries & ephemeral QtWebEngine profiles (no zip/script self-deletion needed)
    web_shell_py = (root / "client_agent" / "web_shell.py").read_text(encoding="utf-8")
    assert "NoPersistentCookies" in web_shell_py
    assert "NoCache" in web_shell_py


def test_cpp_bst_interactive_terminal_and_test_case_execution(client, fac):
    """Verify C++ BST insertKey code compiles cleanly, accepts interactive cin in /ws/faculty/run, and auto-grades when printing traversal."""
    import asyncio
    import shutil

    if not shutil.which("g++"):
        import pytest
        pytest.skip("g++ compiler not installed on host (verified inside Docker Linux container)")

    from exam_service import service

    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "CPP-BST-01",
            "exam_title": "C++ BST Interactive & Eval",
            "faculty_in_charge": "Prof. BST",
            "faculty_email": "admin@example.test",
            "target_year": "3rd Year",
            "subject_id": "sub-cpp-01",
            "duration_mins": 30,
            "entry_password": "entry-bst-1",
            "viva_password": "viva-bst-1",
            "finish_password": "fin-bst-1",
        },
    )
    assert r.status_code == 200, r.text
    slot_id = r.json()["slot"]["id"]
    slot = service.require_slot(slot_id)
    fac_token = fac["Authorization"].split()[1]

    cpp_code = r"""#include<iostream>
using namespace std;

class Node{
  public:
  int data;
  Node *left, *right;

  Node(int d){
    this->left = this->right = nullptr;
    this->data = d;
  }
};

Node* insertKey(Node* root, int key){
  if(root == nullptr)
    return new Node(key);

  if(key == root->data)
    return root;

  if(key > root->data){
    root->right = insertKey(root->right, key);
  }else{
    root->left = insertKey(root->left, key);
  }
  return root;
}

void inorder(Node* root){
  if(root == nullptr) return;
  inorder(root->left);
  cout << root->data << " ";
  inorder(root->right);
}

int main(){
  Node* treeA = nullptr;
  int x, n;

  cout << "Enter the number of elements you want to store in the tree: " << flush;
  cin >> n;

  cout << "Enter the integers you want to store in the tree:" << endl;
  for(int i = 0; i < n; i++){
    cin >> x;
    treeA = insertKey(treeA, x);
  }

  inorder(treeA);
  cout << endl;
  return 0;
}
"""
    # 1. Interactive terminal run with live cin prompts
    out = ""
    exit_code = None
    with client.websocket_connect(
        f"/ws/faculty/run?token={fac_token}&slot_id={slot_id}&set_code=SET_A&entry_file=bst.cpp&expect_init=1"
    ) as ws:
        ws.send_json(
            {
                "type": "init",
                "entry_file": "bst.cpp",
                "files": [{"file_path": "bst.cpp", "file_content": cpp_code}],
            }
        )
        sent_n = False
        sent_elems = False
        while True:
            m = ws.receive_json()
            if m["type"] == "stdout":
                out += m["data"]
                if "store in the tree:" in out and not sent_n:
                    sent_n = True
                    ws.send_json({"type": "stdin", "data": "5\n"})
                if "integers you want to store" in out and not sent_elems:
                    sent_elems = True
                    ws.send_json({"type": "stdin", "data": "40 20 60 20 10\n"})
            elif m["type"] == "exit":
                exit_code = m.get("exit_code")
                break
            elif m["type"] == "compile_error":
                raise AssertionError(f"g++ compile failed: {m}")
            elif m["type"] == "error":
                raise AssertionError(f"WS error: {m}")
    assert exit_code == 0
    assert "10 20 40 60" in out, out

    # 2. Save test cases (testing contains mode with prompts + duplicate rejection) and run evaluator
    r_save = client.put(
        f"/api/faculty/slots/{slot_id}/papers/SET_A",
        headers=fac,
        json={
            "title": "BST Insert & Inorder",
            "description": "Insert elements into BST ignoring duplicates and print inorder.",
            "files": [{"file_path": "bst.cpp", "file_content": cpp_code, "read_only": False}],
            "test_cases": [
                {
                    "id": "tc1",
                    "name": "Insert & deduplicate",
                    "entry_file": "bst.cpp",
                    "stdin": "5\n40 20 60 20 10\n",
                    "expected_output": "10 20 40 60",
                    "match": "contains",
                    "hidden": False,
                    "marks": 5,
                },
                {
                    "id": "tc2",
                    "name": "Negative & single root",
                    "entry_file": "bst.cpp",
                    "stdin": "3\n0 -5 10\n",
                    "expected_output": "-5 0 10",
                    "match": "contains",
                    "hidden": True,
                    "marks": 5,
                },
            ],
        },
    )
    assert r_save.status_code == 200, r_save.text
    eval_res = asyncio.run(
        service.run_tests(
            slot,
            {"roll_number": "TEST_BST_01", "assigned_set": "SET_A"},
            [{"file_path": "bst.cpp", "file_content": cpp_code}],
            include_hidden=True,
        )
    )
    assert eval_res["score"] == 10.0
    assert eval_res["max_score"] == 10.0
    assert all(res["passed"] for res in eval_res["results"])

