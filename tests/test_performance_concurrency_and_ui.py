import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "backend"))


def test_pty_waiter_has_no_half_second_sleep_and_offloads_kill_uid():
    src = (PROJECT_ROOT / "backend" / "polyglot_sandbox.py").read_text(encoding="utf-8")
    assert "await asyncio.sleep(0.5)" not in src
    assert "eof_event.wait()" in src
    assert "await asyncio.to_thread(kill_uid" in src
    assert "os.lstat(p).st_uid != uid" in src
    assert "compile_plan" in src and "_compile_sem()" in src


def test_config_and_sql_fast_path_and_flood_bucket():
    cfg = (PROJECT_ROOT / "backend" / "config.py").read_text(encoding="utf-8")
    assert "MAX_CONCURRENT_COMPILATIONS" in cfg
    sql_src = (PROJECT_ROOT / "backend" / "sql_engines.py").read_text(encoding="utf-8")
    assert "cached_prov = self._provisioned.get(key)" in sql_src
    main_src = (PROJECT_ROOT / "backend" / "main.py").read_text(encoding="utf-8")
    assert "def _shield_bucket_key(" in main_src
    assert "_shield_bucket_key(scope, ip, path)" in main_src


def test_sandbox_fast_python_execution_and_compile_cache(tmp_path, monkeypatch):
    import polyglot_sandbox as ps

    monkeypatch.setattr(ps, "WORKSPACES_DIR", tmp_path / "ws")
    monkeypatch.setattr(ps, "CAN_DROP_PRIVS", False)
    ps.WORKSPACES_DIR.mkdir(parents=True, exist_ok=True)

    async def _run():
        # 1. Python print("Hello World") execution
        files = [{"file_path": "main.py", "file_content": 'print("Hello World")\n'}]
        res = await ps.execute("slot1", "ROLL1", files, "main.py")
        assert res["success"] is True
        assert res["stdout"].strip() == "Hello World"

        # 2. If gcc is available, verify compile cache writes .buildkey and reuses binary cleanly
        if shutil.which("gcc"):
            c_files = [{"file_path": "prog.c", "file_content": '#include <stdio.h>\nint main(){printf("C_OK\\n");return 0;}\n'}]
            wdir, uid = await asyncio.to_thread(ps.prepare_workspace, "slot1", "ROLL2", c_files)
            plan = ps.build_plan("c", "prog.c", wdir)
            assert plan.build_key_file and Path(plan.build_key_file).parent.exists()
            err1 = await ps.compile_plan(plan, wdir, uid, "prog.c")
            assert err1 is None
            assert Path(plan.build_key_file).exists()
            bin_mtime_1 = Path(plan.build_output_paths[0]).stat().st_mtime_ns

            # Second compile with identical source MUST hit cache (binary mtime unchanged)
            err2 = await ps.compile_plan(plan, wdir, uid, "prog.c")
            assert err2 is None
            assert Path(plan.build_output_paths[0]).stat().st_mtime_ns == bin_mtime_1

            # Mutate source -> cache misses and rebuilds
            c_files[0]["file_content"] = '#include <stdio.h>\nint main(){printf("C_V2\\n");return 0;}\n'
            await asyncio.to_thread(ps.prepare_workspace, "slot1", "ROLL2", c_files)
            res2 = await ps.execute("slot1", "ROLL2", c_files, "prog.c")
            assert res2["success"] is True
            assert res2["stdout"].strip() == "C_V2"

    asyncio.run(_run())


def test_concurrent_execution_scale(tmp_path, monkeypatch):
    """Simulate 30 concurrent student runs (or 70 in Linux/Docker) completing cleanly without error."""
    import polyglot_sandbox as ps

    monkeypatch.setattr(ps, "WORKSPACES_DIR", tmp_path / "ws_conc")
    monkeypatch.setattr(ps, "CAN_DROP_PRIVS", False)
    ps.WORKSPACES_DIR.mkdir(parents=True, exist_ok=True)
    count = 64 if os.name == "posix" else 20

    async def _run_batch():
        async def _one(i: int):
            files = [{"file_path": "main.py", "file_content": f'print("S{i}")\n'}]
            return await ps.execute("slot_conc", f"STU{i:03d}", files, "main.py")

        t0 = time.monotonic()
        results = await asyncio.gather(*(_one(i) for i in range(count)))
        elapsed = time.monotonic() - t0
        for i, res in enumerate(results):
            assert res["success"] is True, f"Student {i} failed: {res}"
            assert res["stdout"].strip() == f"S{i}"
        assert elapsed < 30.0

    asyncio.run(_run_batch())


def test_student_portal_layout_and_visualizer_fixes():
    css = (PROJECT_ROOT / "frontend" / "src" / "styles" / "student.css").read_text(encoding="utf-8")
    assert ".file-row > span.mono" in css
    assert ".file-actions" in css and "margin-left: auto" in css
    assert ".db-kv div" in css and "flex-wrap: wrap" in css

    vis = (PROJECT_ROOT / "frontend" / "src" / "components" / "Student" / "VisualizerPanel.jsx").read_text(encoding="utf-8")
    assert "Web & HTML" not in vis
    assert "Mini HTML Preview" not in vis
    assert "wordBreak: 'break-word'" in vis
    assert "overflowX: 'auto'" in vis

    view = (PROJECT_ROOT / "frontend" / "src" / "components" / "Student" / "StudentView.jsx").read_text(encoding="utf-8")
    assert "sidebarCollapsed" in view
    assert "setWordWrap" in view
    assert "snippetSuggestions: 'none'" in view
    assert "showSnippets: false" in view


def test_intellisense_exam_safe_completions():
    for fn in ("pythonData.js", "cCppData.js", "languagesData.js"):
        txt = (PROJECT_ROOT / "frontend" / "src" / "services" / "intellisense" / fn).read_text(encoding="utf-8")
        assert not re.search(r"\binsert\s*:", txt), f"{fn} still contains custom insert strings"
        assert not re.search(r"\bisSnippet\s*:\s*true", txt), f"{fn} still contains isSnippet: true"

    if not shutil.which("node") or not (PROJECT_ROOT / "frontend" / "package.json").exists():
        pytest.skip("Node.js ESM execution requires frontend/package.json")

    script = r"""
import { registerPolyglotCompletions } from './frontend/src/services/intellisense/engine.js';

const providers = {};
const monacoMock = {
  languages: {
    CompletionItemKind: {
      Text: 1, Method: 2, Function: 3, Constructor: 4, Field: 5,
      Variable: 6, Class: 7, Interface: 8, Module: 9, Property: 10,
      Unit: 11, Value: 12, Enum: 13, Keyword: 14, Snippet: 15,
      Color: 16, File: 17, Reference: 18, Folder: 19, EnumMember: 20,
      Constant: 21, Struct: 22, Event: 23, Operator: 24, TypeParameter: 25
    },
    CompletionItemInsertTextRule: { InsertAsSnippet: 4 },
    registerCompletionItemProvider(lang, provider) {
      providers[lang] = provider;
      return { dispose() {} };
    }
  },
  editor: {
    registerCommand() { return { dispose() {} }; },
    getModelMarkers() { return []; }
  }
};

registerPolyglotCompletions(monacoMock, () => ({ isCompletionEnabled: () => true }));

function makeModel(lines, lang = 'python') {
  return {
    getLanguageId: () => lang,
    getLineContent: (ln) => lines[ln - 1] || '',
    getValue: () => lines.join('\n'),
    getVersionId: () => 1,
    getWordUntilPosition: (pos) => {
      const text = (lines[pos.lineNumber - 1] || '').slice(0, pos.column - 1);
      const m = text.match(/[a-zA-Z_0-9]*$/);
      const w = m ? m[0] : '';
      return { word: w, startColumn: pos.column - w.length, endColumn: pos.column };
    },
    uri: { toString: () => `file:///test_${lang}` }
  };
}

const pyLines = [
  'import matplotlib.pyplot as plt',
  'import seaborn as sns',
  'def my_helper(alpha, beta):',
  '    return alpha + beta',
  'plt.fig',
  'plt.scat',
  'sns.scat',
  'my_h',
  'plt.sh',
  'plt.scat()',
  'from math import sq'
];
const pyModel = makeModel(pyLines, 'python');

const figRes = providers.python.provideCompletionItems(pyModel, { lineNumber: 5, column: 8 }).suggestions;
const fig = figRes.find((s) => s.label === 'figure');
if (!fig || fig.insertText !== 'figure($0)' || fig.insertTextRules !== 4) {
  throw new Error('Bad plt.figure completion: ' + JSON.stringify(fig));
}

const scatRes = providers.python.provideCompletionItems(pyModel, { lineNumber: 6, column: 9 }).suggestions;
const scat = scatRes.find((s) => s.label === 'scatter');
if (!scat || scat.insertText !== 'scatter($0)' || scat.insertTextRules !== 4) {
  throw new Error('Bad plt.scatter completion: ' + JSON.stringify(scat));
}

const showRes = providers.python.provideCompletionItems(pyModel, { lineNumber: 9, column: 7 }).suggestions;
const showFn = showRes.find((s) => s.label === 'show');
if (!showFn || showFn.insertText !== 'show($0)' || showFn.insertTextRules !== 4) {
  throw new Error('Bad plt.show completion: ' + JSON.stringify(showFn));
}

const snsRes = providers.python.provideCompletionItems(pyModel, { lineNumber: 7, column: 9 }).suggestions;
const snsScat = snsRes.find((s) => s.label === 'scatterplot');
if (!snsScat || snsScat.insertText !== 'scatterplot($0)' || snsScat.insertTextRules !== 4) {
  throw new Error('Bad sns.scatterplot completion: ' + JSON.stringify(snsScat));
}

const helperRes = providers.python.provideCompletionItems(pyModel, { lineNumber: 8, column: 5 }).suggestions;
const helper = helperRes.find((s) => s.label === 'my_helper');
if (!helper || helper.insertText !== 'my_helper($0)' || helper.insertTextRules !== 4) {
  throw new Error('Bad user func completion: ' + JSON.stringify(helper));
}

const existingParenRes = providers.python.provideCompletionItems(pyModel, { lineNumber: 10, column: 9 }).suggestions;
const existingParenScat = existingParenRes.find((s) => s.label === 'scatter');
if (!existingParenScat || existingParenScat.insertText !== 'scatter' || existingParenScat.insertTextRules !== undefined) {
  throw new Error('Existing-paren guard failed: ' + JSON.stringify(existingParenScat));
}

const fromImpRes = providers.python.provideCompletionItems(pyModel, { lineNumber: 11, column: 20 }).suggestions;
const fromImpSqrt = fromImpRes.find((s) => s.label === 'sqrt');
if (!fromImpSqrt || fromImpSqrt.insertText !== 'sqrt' || fromImpSqrt.insertTextRules !== undefined) {
  throw new Error('from-import should not append parens: ' + JSON.stringify(fromImpSqrt));
}

if (figRes.some((s) => s.insertText.includes('${') || s.insertText.includes('10, 6'))) {
  throw new Error('Found leaked snippet syntax in python completions');
}

const jsModel = makeModel(['const [n, setN] = useSt', 'console.l'], 'javascript');
const jsHook = providers.javascript.provideCompletionItems(jsModel, { lineNumber: 1, column: 24 }).suggestions.find((s) => s.label === 'useState');
const jsLog = providers.javascript.provideCompletionItems(jsModel, { lineNumber: 2, column: 10 }).suggestions.find((s) => s.label === 'log');
if (!jsHook || jsHook.insertText !== 'useState($0)' || !jsLog || jsLog.insertText !== 'log($0)') {
  throw new Error('Bad JS/React completion: ' + JSON.stringify({ jsHook, jsLog }));
}

const cModel = makeModel(['prin'], 'c');
const cFn = providers.c.provideCompletionItems(cModel, { lineNumber: 1, column: 5 }).suggestions.find((s) => s.label === 'printf');
if (!cFn || cFn.insertText !== 'printf($0)') throw new Error('Bad C completion: ' + JSON.stringify(cFn));

const cppModel = makeModel(['vector<int> v;', 'v.push_'], 'cpp');
const cppFn = providers.cpp.provideCompletionItems(cppModel, { lineNumber: 2, column: 8 }).suggestions.find((s) => s.label === 'push_back');
if (!cppFn || cppFn.insertText !== 'push_back($0)') throw new Error('Bad C++ completion: ' + JSON.stringify(cppFn));

const javaModel = makeModel(['System.out.printl'], 'java');
const javaFn = providers.java.provideCompletionItems(javaModel, { lineNumber: 1, column: 18 }).suggestions.find((s) => s.label === 'println');
if (!javaFn || javaFn.insertText !== 'println($0)') throw new Error('Bad Java completion: ' + JSON.stringify(javaFn));

const goModel = makeModel(['fmt.Printl'], 'go');
const goFn = providers.go.provideCompletionItems(goModel, { lineNumber: 1, column: 11 }).suggestions.find((s) => s.label === 'Println');
if (!goFn || goFn.insertText !== 'Println($0)') throw new Error('Bad Go completion: ' + JSON.stringify(goFn));

const rustModel = makeModel(['v.pu'], 'rust');
const rustFn = providers.rust.provideCompletionItems(rustModel, { lineNumber: 1, column: 5 }).suggestions.find((s) => s.label === 'push');
if (!rustFn || rustFn.insertText !== 'push($0)') throw new Error('Bad Rust completion: ' + JSON.stringify(rustFn));

const phpModel = makeModel(['strl'], 'php');
const phpFn = providers.php.provideCompletionItems(phpModel, { lineNumber: 1, column: 5 }).suggestions.find((s) => s.label === 'strlen');
if (!phpFn || phpFn.insertText !== 'strlen($0)') throw new Error('Bad PHP completion: ' + JSON.stringify(phpFn));

const rModel = makeModel(['mea'], 'r');
const rFn = providers.r.provideCompletionItems(rModel, { lineNumber: 1, column: 4 }).suggestions.find((s) => s.label === 'mean');
if (!rFn || rFn.insertText !== 'mean($0)') throw new Error('Bad R completion: ' + JSON.stringify(rFn));

const shellModel = makeModel(['gre'], 'shell');
const shellCmd = providers.shell.provideCompletionItems(shellModel, { lineNumber: 1, column: 4 }).suggestions.find((s) => s.label === 'grep');
if (!shellCmd || shellCmd.insertText !== 'grep' || shellCmd.insertTextRules !== undefined) {
  throw new Error('Shell command should NOT add parens: ' + JSON.stringify(shellCmd));
}

const sqlModel = makeModel(['SELECT ROW_N'], 'sql');
const sqlRes = providers.sql.provideCompletionItems(sqlModel, { lineNumber: 1, column: 13 }).suggestions;
const rowNum = sqlRes.find((s) => s.label === 'ROW_NUMBER');
if (!rowNum || rowNum.insertText !== 'ROW_NUMBER' || rowNum.insertTextRules !== undefined) {
  throw new Error('Bad SQL ROW_NUMBER completion: ' + JSON.stringify(rowNum));
}

console.log(JSON.stringify({ ok: true, fig: fig.insertText, scat: scat.insertText, show: showFn.insertText, snsScat: snsScat.insertText, helper: helper.insertText, jsHook: jsHook.insertText, cppFn: cppFn.insertText, javaFn: javaFn.insertText, rowNum: rowNum.insertText, shellCmd: shellCmd.insertText }));
"""
    res = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert res.returncode == 0, f"Node check failed: {res.stderr}\n{res.stdout}"
    data = json.loads(res.stdout.strip())
    assert data["ok"] is True


def test_hardware_adaptive_scaling_limits():
    """Verify hardcoded small execution/session caps were replaced with hardware-scaled limits."""
    import config as cfg
    import polyglot_sandbox as ps

    assert cfg._detect_total_ram_mb() >= 1024
    assert cfg.MAX_CONCURRENT_COMPILATIONS >= 12
    assert cfg.MAX_CONCURRENT_EXECUTIONS >= (256 if cfg._detect_total_ram_mb() >= 4096 else 128)
    assert cfg.MAX_INTERACTIVE_SESSIONS >= 1024
    assert ps.MAX_INTERACTIVE_SESSIONS == cfg.MAX_INTERACTIVE_SESSIONS

    compose_path = PROJECT_ROOT / "docker-compose.yml"
    if compose_path.exists():
        compose_txt = compose_path.read_text(encoding="utf-8")
        assert "${SERVER_CPUS:-12.0}" in compose_txt
        assert "${SERVER_MEMORY_LIMIT:-10G}" in compose_txt


def test_save_drafts_total_count_and_active_cand_files_priority(client, fac):
    """Verify save_drafts broadcasts total_draft_files and ACTIVE candidates see live drafts, not stale final zip."""
    import base64
    import io
    import zipfile
    import database as db
    from conftest import auth, student_login

    assert (
        client.post(
            "/api/faculty/students",
            headers=fac,
            json={"roll_number": "SAVE01", "full_name": "Save Test", "year": "1st Year", "password": "pw1"},
        ).status_code
        == 200
    )
    r_slot = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "SCALE-SAVE-01",
            "exam_title": "Save Resilience Slot",
            "faculty_in_charge": "Dr. Save",
            "target_year": "1st Year",
            "entry_password": "enter",
            "viva_password": "viva",
            "finish_password": "done",
            "duration_mins": 60,
            "num_sets": 1,
            "max_violations": 10,
            "require_agent": False,
            "allowed_languages": ["c"],
            "rolls": ["SAVE01"],
        },
    )
    assert r_slot.status_code == 200, r_slot.text
    slot_id = r_slot.json()["slot"]["id"]
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac).status_code == 200

    hdr = auth(student_login(client, "SCALE-SAVE-01", "SAVE01", "pw1", "enter"))
    assert client.post("/api/student/start", headers=hdr).status_code == 200

    # Save two files initially
    r1 = client.post(
        "/api/student/save",
        headers=hdr,
        json={
            "files": [
                {"file_path": "main.c", "file_content": "int main(){return 0;}"},
                {"file_path": "helper.c", "file_content": "int h(){return 1;}"},
            ]
        },
    )
    assert r1.status_code == 200, r1.text

    # Inject a stale final_submissions row while candidate stays ACTIVE (simulating reopened candidate)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("stale_old.c", "// old submission")

    db.repo.upsert(
        "final_submissions",
        {
            "id": "f_stale_save01",
            "slot_id": slot_id,
            "roll_number": "SAVE01",
            "exam_lab_id": "SCALE-SAVE-01",
            "student_name": "Save Test",
            "assigned_set": "SET_A",
            "total_files": 1,
            "layer1_preview": "{}",
            "layer2_zip_b64": base64.b64encode(buf.getvalue()).decode("ascii"),
            "metadata_json": {},
            "hmac_signature": "old_sha",
            "raw_container": "",
            "submit_mode": "MANUAL",
            "submitted_by": "SAVE01",
            "status": "VERIFIED",
            "evaluation": {},
            "submitted_at": "2026-01-01T00:00:00+00:00",
            "updated_at": "2026-01-01T00:00:00+00:00",
        },
        "slot_id,roll_number",
    )

    # Save 1 additional file -> verify server still reports total live drafts accurately in cand_files
    r2 = client.post(
        "/api/student/save",
        headers=hdr,
        json={"files": [{"file_path": "extra.c", "file_content": "int e(){return 2;}"}]},
    )
    assert r2.status_code == 200, r2.text

    # Faculty cand_files must serve live code_drafts (main.c, helper.c, extra.c) while candidate is ACTIVE
    rf = client.get(f"/api/faculty/slots/{slot_id}/candidates/SAVE01/files", headers=fac)
    assert rf.status_code == 200, rf.text
    names = {f["file_path"] for f in rf.json()["files"]}
    assert {"main.c", "helper.c", "extra.c"}.issubset(names)
    assert "stale_old.c" not in names

    # Verify StudentView.jsx + CandidateDrawer.jsx + MonitorTab.jsx resilience markers
    sv = (PROJECT_ROOT / "frontend" / "src" / "components" / "Student" / "StudentView.jsx").read_text(encoding="utf-8")
    assert "contentsRef" in sv
    assert "savePromiseRef" in sv
    assert "lastPerFileErr" in sv
    cd = (PROJECT_ROOT / "frontend" / "src" / "components" / "Faculty" / "CandidateDrawer.jsx").read_text(encoding="utf-8")
    assert "pickPreferredFile" in cd
    mt = (PROJECT_ROOT / "frontend" / "src" / "components" / "Faculty" / "pages" / "slot" / "MonitorTab.jsx").read_text(encoding="utf-8")
    assert "total_draft_files" in mt

