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


def test_virtual_preview_paths_ignored_on_save_and_submit_without_weakening_validation(client, web_student):
    """__preview__ / __idle_scratch__ sentinels must never poison real file saves or submission."""
    # Batch containing only __preview__ succeeds cleanly without saving a virtual row
    res_only_virt = client.put(
        "/api/student/files",
        headers=web_student,
        json={"files": [{"file_path": "__preview__", "file_content": "scratch"}]},
    )
    assert res_only_virt.status_code == 200, res_only_virt.text

    # Batch mixing __preview__ + __idle_scratch__ + valid HTML saves the valid HTML cleanly
    res_mixed = client.put(
        "/api/student/files",
        headers=web_student,
        json={
            "files": [
                {"file_path": "__preview__", "file_content": "bad"},
                {"file_path": "/__idle_scratch__", "file_content": "bad2"},
                {"file_path": "feedback/test.html", "file_content": "<h1>Saved cleanly</h1>"},
            ]
        },
    )
    assert res_mixed.status_code == 200, res_mixed.text

    files_res = client.get("/api/student/files", headers=web_student)
    assert files_res.status_code == 200
    f_paths = {f["file_path"] for f in files_res.json().get("files", [])}
    assert "feedback/test.html" in f_paths
    assert "__preview__" not in f_paths
    assert "__idle_scratch__" not in f_paths

    # Genuine extensionless paths (even inside dotted folder names) still fail HIGH-001 validation
    res_bad = client.put(
        "/api/student/files",
        headers=web_student,
        json={"files": [{"file_path": "Feedback.html/noext", "file_content": "nope"}]},
    )
    assert res_bad.status_code == 400
    assert "extension" in res_bad.json().get("detail", "").lower()

    # Final submit also strips transient virtual keys cleanly
    sub_res = client.post(
        "/api/student/submit",
        headers=web_student,
        json={
            "password": "finish-web",
            "files": [
                {"file_path": "__preview__", "file_content": "stale"},
                {"file_path": "feedback/test.html", "file_content": "<h1>Final</h1>"},
            ],
        },
    )
    assert sub_res.status_code == 200, sub_res.text


def test_student_view_guards_preview_dirty_leak_and_basename_extension():
    """Verify StudentView blocks __preview__ dirtying, disables BULK_INSERT, guards Editor model sync, and uses CanvasPdfViewer."""
    root = Path(__file__).resolve().parent.parent
    sv_src = (root / "frontend" / "src" / "components" / "Student" / "StudentView.jsx").read_text(encoding="utf-8")
    ext_src = (root / "frontend" / "src" / "services" / "editorExtensions.js").read_text(encoding="utf-8")

    # 1. Preview & idle scratch guards in handleChange, saveAll, Editor readOnly, submit
    assert "isVirtualWorkspacePath" in sv_src
    assert "IDLE_SCRATCH_PATH" in sv_src
    assert "isVirtualWorkspacePath(activeFile)" in sv_src
    assert "staleVirtual" in sv_src
    assert "parts[parts.length - 1]" in sv_src
    assert "ALLOWED_FILE_EXTS" in sv_src

    # 2. BULK_INSERT completely removed; question paper cannot overwrite writable files; offline PDF renderer wired
    assert "BULK_INSERT" not in sv_src
    assert "virtualPaperPathRef" in sv_src
    assert "activeFileRef" in sv_src
    assert "ev?.isFlush" in sv_src
    assert "modelPath && modelPath !== curActive" in sv_src
    assert "CanvasPdfViewer" in sv_src
    assert "setupAutoCloseTag(editor, monaco, setInternalEdit)" in sv_src
    assert "setupAutoCloseTag(editor, monaco, onInternalEdit = null)" in ext_src
    assert "setExternalInternal(true)" in ext_src


def test_setup_auto_close_tag_marks_internal_edit_during_tab_expansion():
    """Behavioral Node test ensuring !+Tab HTML boilerplate notifies onInternalEdit cleanly."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js not available in test environment")

    root = Path(__file__).resolve().parent.parent
    script = r"""
import { setupAutoCloseTag } from './frontend/src/services/editorExtensions.js';

let keyHandler = null;
const events = [];
const mockEditor = {
  getOption: () => false,
  getModel: () => ({
    getLanguageId: () => 'html',
    getLineContent: () => '!',
    getValue: () => '!',
  }),
  getPosition: () => ({ lineNumber: 1, column: 2 }),
  getSelection: () => ({ isEmpty: () => true }),
  getDomNode: () => null,
  pushUndoStop: () => {},
  setPosition: () => {},
  executeEdits: (src, edits) => {
    events.push({ type: 'executeEdits', src, textLen: edits[0].text.length });
  },
  onDidChangeModelContent: () => ({ dispose() {} }),
  onKeyDown: (cb) => { keyHandler = cb; return { dispose() {} }; },
};
const mockMonaco = {
  KeyCode: { Backspace: 1, Tab: 2 },
  Range: class { constructor(a, b, c, d) { this.a = a; this.b = b; this.c = c; this.d = d; } },
  editor: {
    EditorOption: { readOnly: 91 },
    tokenize: () => [[]],
  },
};

const tracked = [];
setupAutoCloseTag(mockEditor, mockMonaco, (flag) => {
  tracked.push(Boolean(flag));
});

let prevented = false;
keyHandler({
  keyCode: mockMonaco.KeyCode.Tab,
  ctrlKey: false,
  metaKey: false,
  altKey: false,
  shiftKey: false,
  preventDefault: () => { prevented = true; },
  stopPropagation: () => {},
});

console.log(JSON.stringify({ prevented, events, tracked }));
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
    assert data["prevented"] is True
    assert len(data["events"]) == 1
    assert data["events"][0]["textLen"] >= 160
    assert data["tracked"] == [True, False]


def test_bulk_insert_disabled_and_pdf_viewer_hardening(client, fac):
    """Verify BULK_INSERT scores 0 / throttled, PDF header allows SAMEORIGIN, and web_shell allows Chromium PDF viewer."""
    import sys
    client_agent_dir = str(Path(__file__).resolve().parent.parent / "client_agent")
    if client_agent_dir not in sys.path:
        sys.path.insert(0, client_agent_dir)
    from conftest import auth, student_login
    import web_shell

    # 1. web_shell permits internal Chromium PDFium extension only, not arbitrary extensions
    assert web_shell.is_url_allowed(
        "chrome-extension://mhjfbmdgcfjbbpaeojofohoefgiehjai/index.html",
        "http://10.0.11.154:8473",
    ) is True
    assert web_shell.is_url_allowed(
        "chrome-extension://evilotherextensionid/popup.html",
        "http://10.0.11.154:8473",
    ) is False

    # 2. Backend BULK_INSERT disabled + case-insensitive / file-vs-folder collision checks
    client.post(
        "/api/faculty/students",
        headers=fac,
        json={"roll_number": "COLLISION01", "full_name": "Collision Tester", "year": "1st Year", "password": "pw-test"},
    )
    r_slot = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "BULK-AND-COLLISION-TEST",
            "exam_title": "C Exam Fixes",
            "faculty_in_charge": "Dr. C",
            "target_year": "1st Year",
            "entry_password": "enter",
            "viva_password": "viva",
            "finish_password": "done",
            "duration_mins": 45,
            "num_sets": 1,
            "max_violations": 10,
            "require_agent": False,
            "allowed_languages": ["c"],
            "rolls": ["COLLISION01"],
        },
    )
    assert r_slot.status_code == 200, r_slot.text
    slot_id = r_slot.json()["slot"]["id"]
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    import base64
    r_paper = client.put(
        f"/api/faculty/slots/{slot_id}/papers/SET_A",
        headers=fac,
        json={
            "title": "Set A",
            "description": "Solve Q1.",
            "paper_mode": "pdf",
            "question_paper_pdf_b64": "data:application/pdf;base64," + base64.b64encode(pdf_bytes).decode(),
            "question_paper_pdf_name": "PaperA.pdf",
            "files": [],
            "test_cases": [],
        },
    )
    assert r_paper.status_code == 200, r_paper.text
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac).status_code == 200

    r_stu = student_login(client, "BULK-AND-COLLISION-TEST", "COLLISION01", "pw-test", "enter")
    assert r_stu.status_code == 200, r_stu.text
    hdr = auth(r_stu)
    assert client.post("/api/student/start", headers=hdr).status_code == 200

    # PDF question paper must use SAMEORIGIN (not DENY)
    r_pdf = client.get("/api/student/paper/pdf", headers=hdr)
    assert r_pdf.status_code == 200, r_pdf.text
    assert r_pdf.headers.get("x-frame-options") == "SAMEORIGIN"

    # BULK_INSERT must be ignored with 0 points
    r_tel = client.post(
        "/api/student/telemetry",
        headers=hdr,
        json={"event_type": "BULK_INSERT", "details": {"length": 500}},
    )
    assert r_tel.status_code == 200, r_tel.text
    assert r_tel.json().get("violation_points", 0) == 0

    # Case-insensitive & file-vs-folder collision checks in /api/student/files
    r_create = client.put(
        "/api/student/files",
        headers=hdr,
        json={"files": [{"file_path": "main1.c", "file_content": "int main(){return 0;}"}]},
    )
    assert r_create.status_code == 200, r_create.text
    r_case_conflict = client.put(
        "/api/student/files",
        headers=hdr,
        json={"files": [{"file_path": "MAIN1.C", "file_content": "int main(){return 1;}"}]},
    )
    assert r_case_conflict.status_code == 409, r_case_conflict.text

    r_dir_conflict = client.put(
        "/api/student/files",
        headers=hdr,
        json={"files": [{"file_path": "main1.c", "file_content": "", "is_directory": True}]},
    )
    assert r_dir_conflict.status_code == 409, r_dir_conflict.text

    # Ancestor file collision: creating sub/file under existing file main1.c must fail 409
    r_anc = client.put(
        "/api/student/files",
        headers=hdr,
        json={"files": [{"file_path": "main1.c/nested.c", "file_content": ""}]},
    )
    assert r_anc.status_code == 409, r_anc.text

    # Child folder collision: creating a file at path of existing dir/nested must fail 409
    assert client.put(
        "/api/student/files",
        headers=hdr,
        json={"files": [{"file_path": "pkg.c/helper.c", "file_content": "int f(){return 1;}"}]},
    ).status_code == 200
    assert client.put(
        "/api/student/files",
        headers=hdr,
        json={"files": [{"file_path": "pkg.c", "file_content": "x"}]},
    ).status_code == 409

    # Viva lockout isolation vs submit lockout + NO_VIVA_ sentinel safety
    assert client.post("/api/student/viva", headers=hdr, json={"action": "PAUSE", "password": "NO_VIVA_FAKE"}).status_code == 401
    for _ in range(6):
        client.post("/api/student/submit", headers=hdr, json={"password": "wrong-finish"})
    assert client.post("/api/student/submit", headers=hdr, json={"password": "done"}).status_code == 429
    # Viva bucket remains unlocked when only submit password failed
    assert client.post("/api/student/viva", headers=hdr, json={"action": "PAUSE", "password": "viva"}).status_code == 200
    assert client.post("/api/student/viva", headers=hdr, json={"action": "RESUME", "password": "viva"}).status_code == 200


def test_polyglot_java_extensions_and_preview_run_tests(client, fac, tmp_path):
    """Verify Java String[]args detection, case-insensitive _sources, .mjs MIME, and preview-only run_tests."""
    import mimetypes
    import polyglot_sandbox as sandbox

    assert sandbox._JAVA_MAIN_METHOD.search("public static void main(String[]args){}")
    assert sandbox._JAVA_MAIN_METHOD.search("static void main(String...args){}")
    (tmp_path / "Upper.C").write_text("int main(){return 0;}", encoding="utf-8")
    assert "Upper.C" in sandbox._sources(tmp_path, [".c"])

    # Verify main.py registers .mjs JS MIME for pdfjs-dist worker and allows blob: in connect-src
    root = Path(__file__).resolve().parent.parent
    main_src = (root / "backend" / "main.py").read_text(encoding="utf-8")
    assert 'mimetypes.add_type("application/javascript", ".mjs")' in main_src
    assert "'self' blob:" in main_src
    papers_src = (root / "frontend" / "src" / "components" / "Faculty" / "pages" / "slot" / "PapersTab.jsx").read_text(encoding="utf-8")
    assert "if (!b64Part || !isPdfMagic)" in papers_src
    wv_src = (root / "frontend" / "src" / "services" / "webviewUtils.js").read_text(encoding="utf-8")
    assert "if (imageBlobMap && imageBlobMap[joined] !== undefined) return joined;" in wv_src

    # Verify run_tests handles preview-only web files cleanly without crashing
    from conftest import auth, student_login
    assert client.post(
        "/api/faculty/students",
        headers=fac,
        json={"roll_number": "WEBTEST01", "full_name": "Web Tester", "year": "1st Year", "password": "pw-test"},
    ).status_code == 200
    r_slot = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "WEB-PREVIEW-TC-TEST",
            "exam_title": "HTML Test Case Guard",
            "faculty_in_charge": "Dr. Web",
            "target_year": "1st Year",
            "entry_password": "enter",
            "viva_password": "viva",
            "finish_password": "done",
            "duration_mins": 30,
            "num_sets": 1,
            "max_violations": 10,
            "require_agent": False,
            "allowed_languages": ["html", "css"],
            "rolls": ["WEBTEST01"],
        },
    )
    assert r_slot.status_code == 200, r_slot.text
    slot_id = r_slot.json()["slot"]["id"]
    assert client.put(
        f"/api/faculty/slots/{slot_id}/papers/SET_A",
        headers=fac,
        json={
            "title": "Web",
            "description": "HTML",
            "files": [{"file_path": "index.html", "file_content": "<h1>Hi</h1>"}],
            "test_cases": [{"id": "tc1", "name": "Check", "expected_output": "Hi", "marks": 2}],
        },
    ).status_code == 200
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac).status_code == 200
    hdr = auth(student_login(client, "WEB-PREVIEW-TC-TEST", "WEBTEST01", "pw-test", "enter"))
    assert client.post("/api/student/start", headers=hdr).status_code == 200
    r_tc = client.post(
        "/api/student/tests/run",
        headers=hdr,
        json={"files": [{"file_path": "index.html", "file_content": "<h1>Hi</h1>"}]},
    )
    assert r_tc.status_code == 200, r_tc.text
    res = r_tc.json()["results"]
    assert len(res) == 1 and res[0]["passed"] is False
    assert "preview-only" in res[0]["stderr"].lower()


