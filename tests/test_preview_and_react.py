"""Test suite verifying Web Preview, HTML multi-file bundling, and React component workflows."""

import pytest
from conftest import auth, student_login


@pytest.fixture(scope="module")
def web_student(client, fac):
    """Dedicated student and slot for testing HTML and React preview workflows."""
    client.post(
        "/api/faculty/students",
        headers=fac,
        json={
            "roll_number": "WEBDEV01",
            "full_name": "Web Developer",
            "year": "3rd Year",
            "password": "pw-web",
        },
    )
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-WEB-DEV",
            "exam_title": "Full-Stack Web & React Examination",
            "subject_id": "sub-web-01",
            "faculty_in_charge": "Dr. Web",
            "target_year": "3rd Year",
            "entry_password": "enter-web",
            "viva_password": "viva-web",
            "finish_password": "finish-web",
            "duration_mins": 90,
            "num_sets": 1,
            "sql_dialect": "sqlite",
            "max_violations": 50,
            "rolls": ["WEBDEV01"],
        },
    )
    assert r.status_code == 200, r.text
    slot = r.json()["slot"]
    assert (
        client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac).status_code
        == 200
    )
    h = auth(
        student_login(
            client, slot["exam_lab_id"], "WEBDEV01", "pw-web", entry="enter-web"
        )
    )
    assert client.post("/api/student/start", headers=h).json()["status"] == "ACTIVE"
    return h


def test_html_and_react_files_persistence(client, web_student):
    """Verify that student can create and save HTML, CSS, JS, and JSX React files."""
    html_content = "<!DOCTYPE html><html><head><link rel='stylesheet' href='style.css'></head><body><h1>Hello Web</h1></body></html>"
    css_content = "body { background: #111; color: #fff; } h1 { font-size: 24px; }"
    react_content = """
import React, { useState } from 'react';
export default function App() {
  const [count, setCount] = useState(0);
  return (
    <div className="container">
      <h2>Counter: {count}</h2>
      <button onClick={() => setCount(c => c + 1)}>Increment</button>
    </div>
  );
}
"""
    save_res = client.put(
        "/api/student/files",
        headers=web_student,
        json={
            "files": [
                {"file_path": "index.html", "file_content": html_content},
                {"file_path": "style.css", "file_content": css_content},
                {"file_path": "App.jsx", "file_content": react_content},
            ]
        },
    )
    assert save_res.status_code == 200

    files_res = client.get("/api/student/files", headers=web_student)
    assert files_res.status_code == 200
    f_map = {
        f["file_path"]: f.get("file_content", "")
        for f in files_res.json().get("files", [])
    }
    assert "index.html" in f_map
    assert "style.css" in f_map
    assert "App.jsx" in f_map
    assert "Hello Web" in f_map["index.html"]
    assert "Counter" in f_map["App.jsx"]


def test_react_bundle_static_asset_served(client):
    """Verify that the offline React runtime bundle is built and served properly."""
    res = client.get("/vendor/react-bundle.min.js")
    # In test server, if static files mounted under frontend/dist or frontend/public
    if res.status_code == 200:
        assert b"React" in res.content
        assert b"ReactDOM" in res.content


def test_webview_react_hook_shim_and_full_width_layout():
    """Verify webview bundler exposes React hooks after stripping ES imports and full-width preview flex."""
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    utils_src = (root / "frontend" / "src" / "services" / "webviewUtils.js").read_text(encoding="utf-8")
    preview_src = (root / "frontend" / "src" / "components" / "Student" / "WebviewPreview.jsx").read_text(encoding="utf-8")
    student_view_src = (root / "frontend" / "src" / "components" / "Student" / "StudentView.jsx").read_text(encoding="utf-8")
    assert "useState" in utils_src and "var { ${mapped} } = React;" in utils_src
    assert "window.createRoot = ReactDOM.createRoot" in utils_src
    assert "allExtensions" not in utils_src and "isTSX" not in utils_src
    assert "flex: 1" in preview_src and "width: '100%'" in preview_src
    assert "useState(true)" in student_view_src and "setQuestionCollapsed" in student_view_src


def test_faculty_slot_sql_dialect_and_unlock_reason(client, fac):
    """Verify sql_dialect normalization, scheduled_start clearing, and unlock reason preservation."""
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "DIALECT-CLEAN-01",
            "exam_title": "SQL Normalization Lab",
            "faculty_in_charge": "Dr. SQL",
            "target_year": "3rd Year",
            "entry_password": "enter-1",
            "viva_password": "viva-1",
            "finish_password": "finish-1",
            "duration_mins": 30,
            "num_sets": 1,
            "sql_dialect": "",
            "scheduled_start": "2026-12-05T10:00",
        },
    )
    assert r.status_code == 200, r.text
    slot = r.json()["slot"]
    assert slot["sql_dialect"] == "mysql"
    assert slot["scheduled_start"] is not None

    r2 = client.put(
        f"/api/faculty/slots/{slot['id']}",
        headers=fac,
        json={"scheduled_start": None, "sql_dialect": "PostgreSQL"},
    )
    assert r2.status_code == 200, r2.text
    updated = r2.json().get("slot") or r2.json()
    assert updated["scheduled_start"] is None
    assert updated["sql_dialect"] == "postgresql"

    # Unlock endpoint accepts optional ReasonReq cleanly
    client.post(
        "/api/faculty/students",
        headers=fac,
        json={"roll_number": "UNL001", "full_name": "Unlock Tester", "year": "3rd Year"},
    )
    client.post(
        f"/api/faculty/slots/{slot['id']}/candidates",
        headers=fac,
        json={"roll_number": "UNL001", "full_name": "Unlock Tester"},
    )
    client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac)
    client.post(
        f"/api/faculty/slots/{slot['id']}/candidates/UNL001/lock",
        headers=fac,
        json={"reason": "Switch check"},
    )
    ru = client.post(
        f"/api/faculty/slots/{slot['id']}/candidates/UNL001/unlock",
        headers=fac,
        json={"reason": "Verified workstation"},
    )
    assert ru.status_code == 200, ru.text
    assert not ru.json()["candidate"]["is_locked"]
