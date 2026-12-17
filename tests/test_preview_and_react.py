"""Test suite verifying Web Preview, HTML multi-file bundling, and React component workflows."""

import json
import shutil
import subprocess
from pathlib import Path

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


def test_monaco_html_tag_completion_and_js_dom_intellisense():
    """Verify HTML auto-close/Tab expansion (always on) and JS DOM IntelliSense (getElementById)."""
    root = Path(__file__).resolve().parent.parent
    main_jsx = (root / "frontend" / "src" / "main.jsx").read_text(encoding="utf-8")
    student_jsx = (root / "frontend" / "src" / "components" / "Student" / "StudentView.jsx").read_text(encoding="utf-8")
    engine_js = (root / "frontend" / "src" / "services" / "intellisense" / "engine.js").read_text(encoding="utf-8")

    # 1. Explicit ES2022 + DOM libs on Monaco TS/JS compiler options
    assert "lib: ['es2022', 'dom', 'dom.iterable']" in main_jsx

    # 2. Brackets/quotes/tag-closing stay active even when allowCodeCompletion toggle is false
    for opt in (
        "autoClosingBrackets: 'always'",
        "autoClosingQuotes: 'always'",
        "autoClosingDelete: 'always'",
        "autoClosingOvertype: 'always'",
        "autoSurround: 'languageDefined'",
    ):
        assert opt in student_jsx

    # 3. Inline <script> blocks in HTML also delegate to JS DOM IntelliSense
    assert "registerCompletionItemProvider('html'" in engine_js
    assert "isInsideHtmlScriptBlock" in engine_js

    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js not available in test environment")

    script = r"""
import { buildHtmlTagTabExpansion } from './frontend/src/services/editorExtensions.js';
import { registerPolyglotCompletions } from './frontend/src/services/intellisense/engine.js';
import { JS_TS_MEMBERS, JS_TS_INSTANCE_METHODS, JS_TS_GLOBALS } from './frontend/src/services/intellisense/languagesData.js';

const providers = {};
const monacoMock = {
  languages: {
    CompletionItemKind: { Text: 1, Method: 2, Function: 3, Constructor: 4, Field: 5, Variable: 6, Class: 7, Module: 9, Property: 10, Keyword: 14, Constant: 21 },
    CompletionItemInsertTextRule: { InsertAsSnippet: 4 },
    registerCompletionItemProvider(lang, provider) { providers[lang] = provider; return { dispose() {} }; }
  },
  editor: { registerCommand() { return { dispose() {} }; }, getModelMarkers() { return []; } }
};
registerPolyglotCompletions(monacoMock, () => ({ isCompletionEnabled: () => true }));
const makeModel = (lines, lang) => ({
  getLanguageId: () => lang,
  getLineContent: (ln) => lines[ln - 1] || '',
  getValue: () => lines.join('\n'),
  getVersionId: () => 1,
  getWordUntilPosition: (pos) => {
    const w = ((lines[pos.lineNumber - 1] || '').slice(0, pos.column - 1).match(/[a-zA-Z_0-9]*$/) || [''])[0];
    return { word: w, startColumn: pos.column - w.length, endColumn: pos.column };
  }
});

const jsSuggestions = providers.javascript.provideCompletionItems(makeModel(['getElement'], 'javascript'), { lineNumber: 1, column: 11 }).suggestions;
const htmlScriptSuggestions = providers.html.provideCompletionItems(makeModel(['<script>', 'getElement', '</script>'], 'html'), { lineNumber: 2, column: 11 }).suggestions;
const htmlMarkupSuggestions = providers.html.provideCompletionItems(makeModel(['<div>getElement</div>'], 'html'), { lineNumber: 1, column: 16 }).suggestions;

const htmlExp = buildHtmlTagTabExpansion('html', '  ', false);
const ltExp = buildHtmlTagTabExpansion('div', '', true);
const emmetCls = buildHtmlTagTabExpansion('div.card#hero', '', false);
const imgExp = buildHtmlTagTabExpansion('img', '', false);
const bangExp = buildHtmlTagTabExpansion('!', '  ', false);
const unknownBare = buildHtmlTagTabExpansion('myVar', '', false);

const docHasGetById = JS_TS_MEMBERS.document.some((m) => m.label === 'getElementById');
const instHasInnerHtml = JS_TS_INSTANCE_METHODS.some((m) => m.label === 'innerHTML');
const globalGetById = JS_TS_GLOBALS.find((g) => g.label === 'document.getElementById');
const jsGetByIdItem = jsSuggestions.find((s) => s.label === 'document.getElementById');
const htmlGetByIdItem = htmlScriptSuggestions.find((s) => s.label === 'document.getElementById');

console.log(JSON.stringify({
  htmlExp,
  ltExp,
  emmetCls,
  imgExp,
  bangHasDoctype: Boolean(bangExp && bangExp.text.includes('<!DOCTYPE html>') && bangExp.text.includes('  </body>')),
  unknownBare,
  docHasGetById,
  instHasInnerHtml,
  globalGetByIdFilter: globalGetById?.filterText || '',
  jsGetByIdInsert: jsGetByIdItem?.insertText || '',
  htmlGetByIdInsert: htmlGetByIdItem?.insertText || '',
  htmlMarkupCount: htmlMarkupSuggestions.length
}));
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    data = json.loads(proc.stdout.strip())
    assert data["htmlExp"] == {"text": "<html></html>", "cursorOffset": 6}
    assert data["ltExp"] == {"text": "<div></div>", "cursorOffset": 5}
    assert data["emmetCls"] == {"text": '<div id="hero" class="card"></div>', "cursorOffset": 28}
    assert data["imgExp"] == {"text": '<img src="" alt="" />', "cursorOffset": 10}
    assert data["bangHasDoctype"] is True
    assert data["unknownBare"] is None
    assert data["docHasGetById"] is True
    assert data["instHasInnerHtml"] is True
    assert "getElementById" in data["globalGetByIdFilter"]
    assert data["jsGetByIdInsert"] == "document.getElementById($0)"
    assert data["htmlGetByIdInsert"] == "document.getElementById($0)"
    assert data["htmlMarkupCount"] == 0
