import React, { useEffect, useRef, useState } from 'react';
import Editor from '@monaco-editor/react';
import { Save, Plus, Trash2, Lock, FlaskConical, FilePlus, CheckCircle2, XCircle, Upload, FileText, Shuffle, RefreshCw, Layers, Crown, Terminal, Image as ImageIcon } from 'lucide-react';
import { SetBadge, Field, Empty, FacultyConfirmModal, Modal } from '../../common';
import { executeWithConfirm } from '../../confirmHelper';
import { useAsync, useToast } from '../../facultyUtils';
import { facultyApi, tokens } from '../../../../services/api';
import { compressImageToDataUrl } from '../../../../utils/imageUpload';
import TerminalPanel from '../../../Student/TerminalPanel';
import CanvasPdfViewer from '../../../Common/CanvasPdfViewer';

const lang = (p) => ({
  py: 'python', c: 'c', h: 'c', cpp: 'cpp', cc: 'cpp', cxx: 'cpp', hpp: 'cpp',
  java: 'java', js: 'javascript', jsx: 'javascript', mjs: 'javascript', cjs: 'javascript',
  ts: 'typescript', tsx: 'typescript', go: 'go', rs: 'rust', php: 'php', rb: 'ruby',
  sql: 'sql', html: 'html', htm: 'html', css: 'css', sh: 'shell', bash: 'shell',
  r: 'r', json: 'json', md: 'markdown', xml: 'xml', yaml: 'yaml', yml: 'yaml',
}[(p || '').split('.').pop().toLowerCase()] || 'plaintext');
const genId = (prefix) => {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
      return `${prefix}-${crypto.randomUUID().slice(0, 8)}`;
    }
  } catch { /* ignore */ }
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
};

const MATCH = [['exact', 'Exact (trailing spaces ignored)'], ['ignore_whitespace', 'Ignore all whitespace'], ['ignore_case', 'Ignore case'], ['contains', 'Output contains'], ['regex', 'Regular expression']];

function PaperPdfFrame({ dataUri, title }) {
  const [blobUrl, setBlobUrl] = useState('');
  const [err, setErr] = useState('');
  const prevUrlRef = useRef('');

  useEffect(() => {
    let alive = true;
    Promise.resolve().then(() => {
      if (!alive) return;
      let nextUrl = '';
      let nextErr = '';
      try {
        const m = /^data:application\/pdf(?:;[^;,]+)*;base64,([A-Za-z0-9+/=\s]+)$/i.exec((dataUri || '').trim());
        if (!m) {
          nextErr = 'Preview unavailable: invalid base64 PDF payload.';
        } else {
          const raw = atob(m[1].replace(/\s+/g, ''));
          const bytes = new Uint8Array(raw.length);
          for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
          nextUrl = URL.createObjectURL(new Blob([bytes], { type: 'application/pdf' }));
        }
      } catch {
        nextErr = 'Unable to decode PDF document.';
      }
      if (!alive) {
        if (nextUrl) URL.revokeObjectURL(nextUrl);
        return;
      }
      if (prevUrlRef.current && prevUrlRef.current !== nextUrl) {
        URL.revokeObjectURL(prevUrlRef.current);
      }
      prevUrlRef.current = nextUrl;
      setErr(nextErr);
      setBlobUrl(nextUrl);
    });
    return () => { alive = false; };
  }, [dataUri]);

  useEffect(() => () => {
    if (prevUrlRef.current) {
      URL.revokeObjectURL(prevUrlRef.current);
      prevUrlRef.current = '';
    }
  }, []);

  if (err) return <p className="f-muted" style={{ fontSize: '0.82rem' }}>{err}</p>;
  if (!blobUrl) return <p className="f-muted" style={{ fontSize: '0.82rem' }}>Loading PDF preview...</p>;
  return <CanvasPdfViewer src={blobUrl} title={title} theme="light" minHeight={220} />;
}

function PaperSetEditor({ slot, active, initialSet, frozen, testsOnly, canEdit = true, onSaved, onReload, onDirtyChange }) {
  const toast = useToast();
  const [draft, setDraft] = useState(() => ({
    title: initialSet?.title || '',
    description: initialSet?.description || '',
    paper_mode: initialSet?.paper_mode || (initialSet?.has_pdf ? 'pdf' : 'manual'),
    question_paper_pdf_b64: initialSet?.question_paper_pdf_b64 || '',
    question_paper_pdf_name: initialSet?.question_paper_pdf_name || '',
    files: (initialSet?.files || []).map((f) => ({ ...f })),
    test_cases: (initialSet?.test_cases || []).map((t) => ({ ...t })),
  }));
  const [file, setFile] = useState(() => initialSet?.files?.[0]?.file_path || null);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [dry, setDry] = useState(null);
  const [confirmModal, setConfirmModal] = useState(null);
  const [newFileOpen, setNewFileOpen] = useState(false);
  const [newFileName, setNewFileName] = useState('');
  const [termOpen, setTermOpen] = useState(false);
  const termRef = useRef(null);

  const upd = (patch) => {
    setDraft((d) => ({ ...d, ...patch }));
    setDirty(true);
    if (onDirtyChange) onDirtyChange(true);
  };
  const updFile = (path, patch) => upd({ files: draft.files.map((f) => (f.file_path === path ? { ...f, ...patch } : f)) });
  const updTest = (i, patch) => upd({ test_cases: draft.test_cases.map((t, j) => (j === i ? { ...t, ...patch } : t)) });
  const addFile = () => {
    setNewFileName('');
    setNewFileOpen(true);
  };
  const confirmAddFile = () => {
    const clean = (newFileName || '').trim();
    if (!clean) {
      toast('Enter a file name', 'warn');
      return;
    }
    if (draft.files.some((f) => f.file_path === clean)) {
      toast('File exists', 'error');
      return;
    }
    upd({ files: [...draft.files, { file_path: clean, file_content: '', read_only: false }] });
    setFile(clean);
    setNewFileOpen(false);
  };
  const removeFile = (p) => {
    executeWithConfirm({
      title: 'Remove Starter File',
      message: `Are you sure you want to remove starter file "${p}" from this question set?`,
      confirmText: 'Remove File',
      storageKey: 'uai_skip_delete_paper_file',
      setConfirmModal,
      onConfirm: () => {
        upd({ files: draft.files.filter((f) => f.file_path !== p) });
        setFile(null);
      },
    });
  };
  const handleUploadResource = (e) => {
    const uploadedFiles = Array.from(e.target.files || []);
    if (!uploadedFiles.length) return;

    let processed = 0;
    const newFiles = [...draft.files];

    uploadedFiles.forEach((f) => {
      const reader = new FileReader();
      const name = f.name;
      const ext = name.split('.').pop()?.toLowerCase() || '';
      const isBinary = ['pdf', 'doc', 'docx', 'png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'zip', 'gz', 'tar', 'xlsx', 'xls', 'parquet'].includes(ext);
      const isData = ['csv', 'tsv', 'json', 'txt', 'sql', 'dat', 'parquet', 'pdf', 'doc', 'docx', 'md'].includes(ext);

      const finishOne = () => {
        processed++;
        if (processed === uploadedFiles.length) {
          upd({ files: newFiles });
          setFile(name);
          toast(`Uploaded ${uploadedFiles.length} file(s) into paper set`, 'success');
        }
      };

      reader.onload = (event) => {
        const content = event.target?.result || '';
        const existingIdx = newFiles.findIndex((x) => x.file_path === name);
        if (existingIdx >= 0) {
          newFiles[existingIdx] = { file_path: name, file_content: content, read_only: isData };
        } else {
          newFiles.push({ file_path: name, file_content: content, read_only: isData });
        }
        finishOne();
      };
      reader.onerror = () => {
        toast(`Failed to read file "${name}"`, 'error');
        finishOne();
      };

      if (isBinary) {
        reader.readAsDataURL(f);
      } else {
        reader.readAsText(f);
      }
    });
    e.target.value = '';
  };
  const handleUploadQuestionPaperPdf = (e) => {
    const picked = e.target.files?.[0];
    e.target.value = '';
    if (!picked) return;
    if (!/\.pdf$/i.test(picked.name) && picked.type !== 'application/pdf') {
      toast('Please select a valid .pdf document for the question paper.', 'error');
      return;
    }
    if (picked.size > 10 * 1024 * 1024) {
      toast('Question paper PDF exceeds the 10 MB size limit.', 'error');
      return;
    }
    const reader = new FileReader();
    reader.onload = (ev) => {
      const rawResult = String(ev.target?.result || '');
      const commaIdx = rawResult.indexOf(',');
      const b64Part = commaIdx >= 0 ? rawResult.slice(commaIdx + 1).replace(/\s+/g, '') : '';
      let isPdfMagic = false;
      try {
        isPdfMagic = atob(b64Part.slice(0, 24)).trimStart().startsWith('%PDF-');
      } catch {
        isPdfMagic = false;
      }
      if (!b64Part || !isPdfMagic) {
        toast('Unable to read PDF payload. Please upload a valid PDF document.', 'error');
        return;
      }
      const normalizedUri = `data:application/pdf;base64,${b64Part}`;
      upd({
        paper_mode: 'pdf',
        question_paper_pdf_b64: normalizedUri,
        question_paper_pdf_name: picked.name || `Question_Paper_${active}.pdf`,
      });
      toast(`Loaded question paper PDF: ${picked.name}`, 'success');
    };
    reader.onerror = () => toast(`Failed to read "${picked.name}"`, 'error');
    reader.readAsDataURL(picked);
  };
  const addTest = () => upd({ test_cases: [...draft.test_cases, { id: genId('t'), name: `Test ${draft.test_cases.length + 1}`, entry_file: draft.files[0]?.file_path || '', stdin: '', expected_output: '', match: 'exact', hidden: false, marks: 5 }] });

  const save = async () => {
    setBusy(true);
    try {
      await facultyApi.savePaper(slot.id, active, testsOnly ? { test_cases: draft.test_cases } : draft);
      toast(`${active.replace('_', ' ')} saved`, 'success');
      setDirty(false);
      if (onDirtyChange) onDirtyChange(false);
      onReload();
      if (onSaved) onSaved();
    } catch (e) { toast(e.message, 'error', 7000); } finally { setBusy(false); }
  };
  const dryRun = async () => {
    setBusy(true);
    try {
      const wasDirty = dirty && !frozen;
      if (wasDirty) await facultyApi.savePaper(slot.id, active, testsOnly ? { test_cases: draft.test_cases } : draft);
      setDirty(false);
      if (onDirtyChange) onDirtyChange(false);
      setDry(await facultyApi.testPaper(slot.id, active, draft.files));
      if (wasDirty) {
        onReload();
        if (onSaved) onSaved();
      }
    } catch (e) { toast(e.message, 'error'); } finally { setBusy(false); }
  };

  const cur = draft?.files?.find((f) => f.file_path === file);
  const totalMarks = (draft?.test_cases || []).reduce((s, t) => s + Number(t.marks || 0), 0);

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginBottom: 12, flexWrap: 'wrap' }}>
        <button
          className={`f-btn sm ${termOpen ? 'f-btn-primary' : ''}`}
          type="button"
          onClick={() => {
            const next = !termOpen;
            setTermOpen(next);
            if (next && file) {
              setTimeout(() => termRef.current?.run(file), 140);
            }
          }}
          disabled={!canEdit || !draft?.files?.length}
          title={canEdit ? "Open an interactive terminal (like VS Code) to compile, run, and type stdin live" : "Read-only oversight"}
        >
          <Terminal size={14} /> {termOpen ? 'Hide Interactive Terminal' : 'Run in Interactive Terminal'}
        </button>
        <button className="f-btn sm" onClick={dryRun} disabled={busy || !canEdit || !draft?.test_cases?.length}><FlaskConical size={14} /> Dry-run tests on starter code</button>
        {!frozen && <button className="f-btn sm f-btn-primary" onClick={save} disabled={busy || !dirty}><Save size={14} /> {dirty ? 'Save set' : 'Saved'}</button>}
      </div>

      <div className="f-paper">
        <section className="f-card">
          <div className="f-card-head" style={{ marginBottom: 10 }}>
            <h3>Question Paper Format</h3>
            {!frozen && !testsOnly && (
              <div className="f-segment">
                <button
                  type="button"
                  className={draft.paper_mode !== 'pdf' ? 'on' : ''}
                  onClick={() => upd({ paper_mode: 'manual' })}
                >
                  Type Manually
                </button>
                <button
                  type="button"
                  className={draft.paper_mode === 'pdf' ? 'on' : ''}
                  onClick={() => upd({ paper_mode: 'pdf' })}
                >
                  Upload PDF
                </button>
              </div>
            )}
          </div>
          <Field label="Title"><input value={draft.title} disabled={frozen || testsOnly} onChange={(e) => upd({ title: e.target.value })} /></Field>
          {draft.paper_mode === 'pdf' ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10, marginBottom: 12 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8, padding: '10px 12px', border: '1px dashed #93c5fd', borderRadius: 8, background: '#f8fafc' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
                  <FileText size={18} color="#dc2626" style={{ flexShrink: 0 }} />
                  <span style={{ fontSize: '.85rem', fontWeight: 600, color: '#0f172a', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {draft.question_paper_pdf_b64 ? (draft.question_paper_pdf_name || `Question_Paper_${active}.pdf`) : 'No question paper PDF uploaded yet'}
                  </span>
                </div>
                {!frozen && !testsOnly && (
                  <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                    <label className="f-btn sm f-btn-primary" style={{ cursor: 'pointer', margin: 0, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                      <Upload size={14} /> {draft.question_paper_pdf_b64 ? 'Replace PDF' : 'Choose PDF'}
                      <input type="file" accept=".pdf,application/pdf" style={{ display: 'none' }} onChange={handleUploadQuestionPaperPdf} />
                    </label>
                    {draft.question_paper_pdf_b64 && (
                      <button
                        type="button"
                        className="f-btn sm"
                        onClick={() => upd({ paper_mode: 'manual', question_paper_pdf_b64: '', question_paper_pdf_name: '' })}
                      >
                        Remove PDF
                      </button>
                    )}
                  </div>
                )}
              </div>
              {draft.question_paper_pdf_b64 && (
                <PaperPdfFrame dataUri={draft.question_paper_pdf_b64} title={`Question Paper PDF: ${active}`} />
              )}
              <Field label="Optional brief notes / instructions (shown alongside PDF if provided)">
                <textarea rows={3} value={draft.description} disabled={frozen || testsOnly} onChange={(e) => upd({ description: e.target.value })} placeholder="Optional instructions for students..." />
              </Field>
            </div>
          ) : (
            <Field label="Questions / instructions (shown to students of this set)">
              <textarea rows={9} value={draft.description} disabled={frozen || testsOnly} onChange={(e) => upd({ description: e.target.value })} />
            </Field>
          )}
        </section>

        <section className="f-card">
          <div className="f-card-head">
            <h3>Starter files & Datasets</h3>
            {!frozen && !testsOnly && (
              <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                <button className="f-btn sm" onClick={addFile}><FilePlus size={14} /> Add file</button>
                <label className="f-btn sm" style={{ cursor: 'pointer', margin: 0, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <Upload size={14} /> Upload Dataset / PDF Document
                  <input type="file" multiple accept=".pdf,.doc,.docx,.csv,.tsv,.json,.txt,.sql,.dat,.png,.jpg,.jpeg,.zip" style={{ display: 'none' }} onChange={handleUploadResource} />
                </label>
              </div>
            )}
          </div>
          <div className="f-code-view" style={{ height: 380 }}>
            <div className="f-code-files">
              {draft.files.map((f) => (
                <button key={f.file_path} className={file === f.file_path ? 'on' : ''} onClick={() => setFile(f.file_path)}>
                  <span className="mono">{f.file_path}</span>
                  <small>{f.read_only ? 'read-only' : 'editable by student'}</small>
                </button>
              ))}
            </div>
            <div className="f-code-editor">
              {cur ? (
                <>
                  <div className="f-timeline">
                    <label className="f-check"><input type="checkbox" disabled={frozen || testsOnly} checked={!!cur.read_only} onChange={(e) => updFile(cur.file_path, { read_only: e.target.checked })} /> Read-only for students (data / header files)</label>
                    {!frozen && !testsOnly && <button className="f-icon-btn danger" onClick={() => removeFile(cur.file_path)}><Trash2 size={14} /></button>}
                  </div>
                  {cur.file_path.toLowerCase().endsWith('.pdf') ? (
                    <div style={{ padding: 24, textAlign: 'center', height: '100%', display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center' }}>
                      <FileText size={44} color="#ef4444" style={{ marginBottom: 12 }} />
                      <h4 style={{ margin: '0 0 6px' }}>PDF Document: {cur.file_path}</h4>
                      <p className="f-muted" style={{ margin: '0 0 16px', fontSize: '0.85rem' }}>
                        Binary document stored securely. Students can view and reference this PDF in their interactive viewer during the exam.
                      </p>
                      {cur.file_content?.startsWith('data:application/pdf') && (
                        <PaperPdfFrame dataUri={cur.file_content} title={`PDF Preview: ${cur.file_path}`} />
                      )}
                    </div>
                  ) : /\.(png|jpe?g|gif|webp|bmp|svg)$/i.test(cur.file_path) && String(cur.file_content || '').startsWith('data:') ? (
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', height: '100%', background: '#0f172a', padding: 16 }}>
                      <img src={cur.file_content} alt={cur.file_path} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain', borderRadius: 4 }} />
                    </div>
                  ) : /\.(xlsx?|parquet|zip|gz|tar|bin|docx?|dat)$/i.test(cur.file_path) && String(cur.file_content || '').startsWith('data:') ? (
                    <div style={{ padding: 24, textAlign: 'center', height: '100%', display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center' }}>
                      <FileText size={44} color="#0284c7" style={{ marginBottom: 12 }} />
                      <h4 style={{ margin: '0 0 6px' }}>Binary Dataset / Attachment: {cur.file_path}</h4>
                      <p className="f-muted" style={{ margin: 0, fontSize: '0.85rem', maxWidth: 420 }}>
                        Binary dataset stored securely in this question set and provisioned read-only in the student exam workspace.
                      </p>
                    </div>
                  ) : (
                    <Editor height="100%"
                      theme="vs"
                      path={`paper/${slot.id}/${active}/${cur.file_path}`} language={lang(cur.file_path)} value={cur.file_content}
                      onChange={(v) => !(frozen || testsOnly) && updFile(cur.file_path, { file_content: v || '' })}
                      options={{ readOnly: frozen || testsOnly, minimap: { enabled: false }, fontSize: 13, automaticLayout: true, scrollBeyondLastLine: false }} />
                  )}
                </>
              ) : <Empty text="No starter file selected." />}
            </div>
          </div>
          {termOpen && (
            <div className="f-term-wrap">
              <TerminalPanel
                ref={termRef}
                theme="dark"
                title="FACULTY SANDBOX TERMINAL"
                entryFile={file}
                wsPath="/ws/faculty/run"
                getToken={() => tokens.faculty() || ''}
                wsParams={() => ({ slot_id: slot.id, set_code: active, expect_init: '1' })}
                getInitPayload={(entry) => ({ entry_file: entry, files: draft.files })}
                onRestFallback={async (term) => {
                  term.writeln('\r\n\x1b[33m[Note] WebSocket interactive terminal disconnected. Ensure Docker/backend supports WebSockets.\x1b[0m');
                }}
              />
            </div>
          )}
        </section>

        <section className="f-card">
          <div className="f-card-head"><h3>Auto-graded test cases <span className="f-muted">· {totalMarks} marks</span></h3>{!frozen && <button className="f-btn sm" onClick={addTest}><Plus size={14} /> Add test</button>}</div>
          <p className="f-muted" style={{ fontSize: '.8rem', marginBottom: 10 }}>Visible tests can be run by students; hidden tests are only evaluated by the server (after submission or with “Evaluate”).</p>
          {draft.test_cases.length === 0 ? <Empty text="No test cases — submissions will be graded manually." /> : draft.test_cases.map((t, i) => {
            const r = dry?.results?.find((x) => x.id === t.id);
            return (
              <div key={t.id} className={`f-test-edit ${r ? (r.passed ? 'pass' : 'fail') : ''}`}>
                <div className="f-grid4">
                  <Field label="Name"><input value={t.name} disabled={frozen} onChange={(e) => updTest(i, { name: e.target.value })} /></Field>
                  <Field label="Entry file"><select value={t.entry_file} disabled={frozen} onChange={(e) => updTest(i, { entry_file: e.target.value })}><option value="">Select entry file…</option>{draft.files.map((f) => <option key={f.file_path} value={f.file_path}>{f.file_path}</option>)}</select></Field>
                  <Field label="Comparison"><select value={t.match} disabled={frozen} onChange={(e) => updTest(i, { match: e.target.value })}>{MATCH.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
                  <div className="f-inline" style={{ alignItems: 'flex-end', gap: 10 }}>
                    <Field label="Marks"><input type="number" min={0} value={t.marks} disabled={frozen} onChange={(e) => updTest(i, { marks: Number(e.target.value) })} style={{ width: 80 }} /></Field>
                    <label className="f-check"><input type="checkbox" checked={!!t.hidden} disabled={frozen} onChange={(e) => updTest(i, { hidden: e.target.checked })} /> Hidden</label>
                    {!frozen && <button className="f-icon-btn danger" onClick={() => upd({ test_cases: draft.test_cases.filter((_, j) => j !== i) })}><Trash2 size={14} /></button>}
                  </div>
                </div>
                <div className="f-grid2">
                  <Field label="Standard input"><textarea rows={3} className="mono" value={t.stdin} disabled={frozen} onChange={(e) => updTest(i, { stdin: e.target.value })} /></Field>
                  <Field label="Expected output"><textarea rows={3} className="mono" value={t.expected_output} disabled={frozen} onChange={(e) => updTest(i, { expected_output: e.target.value })} /></Field>
                </div>
                {r && <div className="f-dry">{r.passed ? <CheckCircle2 size={14} color="#059669" /> : <XCircle size={14} color="#dc2626" />} Starter code: {r.passed ? 'passes (consider whether the starter gives the answer away)' : 'fails (expected for a skeleton)'} · output: <code>{(r.actual_output || r.stderr || '').slice(0, 160)}</code></div>}
              </div>
            );
          })}
          {testsOnly && <button className="f-btn f-btn-primary" onClick={save} disabled={busy || !dirty} style={{ marginTop: 10 }}><Save size={14} /> Save test cases</button>}
        </section>
      </div>
      {confirmModal && (
        <FacultyConfirmModal {...confirmModal} onClose={() => setConfirmModal(null)} />
      )}
      {newFileOpen && (
        <Modal
          title="Add Starter File"
          onClose={() => setNewFileOpen(false)}
          width={420}
          footer={
            <>
              <button className="f-btn" onClick={() => setNewFileOpen(false)}>Cancel</button>
              <button className="f-btn f-btn-primary" onClick={confirmAddFile} disabled={!newFileName.trim()}>
                <FilePlus size={14} /> Add File
              </button>
            </>
          }
        >
          <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            <label style={{ fontSize: '13px', fontWeight: 600 }}>Starter file name</label>
            <input
              type="text"
              autoFocus
              value={newFileName}
              onChange={(e) => setNewFileName(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') confirmAddFile(); }}
              placeholder="e.g. solution.py, Main.java, queries.sql"
              style={{ width: '100%', padding: '9px 11px', borderRadius: '6px', border: '1px solid var(--l-border, #d5dce6)' }}
            />
          </div>
        </Modal>
      )}
    </div>
  );
}

function buildMcqDraft(initialSet, active) {
  return {
    title: initialSet?.title || `MCQ Paper — ${active.replace('_', ' ')}`,
    description: initialSet?.description || 'Objective multiple-choice question paper with anti-cheat jumbling.',
    questions: (initialSet?.questions || []).map((q, idx) => {
      const parsedCorrList = Array.isArray(q.correct_options) && q.correct_options.length
        ? q.correct_options
        : (q.correct_option ? q.correct_option.split(',').map((s) => s.trim().toUpperCase()).filter(Boolean) : ['A']);
      return {
        id: q.id || `q${idx + 1}`,
        question: q.question || q.title || '',
        code_snippet: q.code_snippet || '',
        image_b64: q.image_b64 || '',
        options: (q.options && q.options.length)
          ? q.options.map((o) => ({ id: o.id || 'A', text: o.text || '' }))
          : [
              { id: 'A', text: '' },
              { id: 'B', text: '' },
              { id: 'C', text: '' },
              { id: 'D', text: '' },
            ],
        correct_options: parsedCorrList.length ? parsedCorrList : ['A'],
        correct_option: parsedCorrList.join(','),
        multiple_choice: parsedCorrList.length > 1,
        points: Number(q.points || q.marks || 1),
        negative_points: Number(q.negative_points || 0),
        section: q.section || q.section_name || 'Section A',
        max_attempt: q.max_attempt != null && q.max_attempt !== '' ? Number(q.max_attempt) : '',
        choice_group: q.choice_group || '',
      };
    }),
  };
}

function MCQPaperSetEditor({ slot, active, initialSet, frozen, onSaved, onReload, onDirtyChange }) {
  const toast = useToast();
  const isMaster = active === 'SET_A';
  const [syncAll, setSyncAll] = useState(true);
  const [propagating, setPropagating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [confirmModal, setConfirmModal] = useState(null);

  const [draft, setDraft] = useState(() => buildMcqDraft(initialSet, active));

  const upd = (patch) => {
    setDraft((d) => ({ ...d, ...patch }));
    setDirty(true);
    if (onDirtyChange) onDirtyChange(true);
  };

  const updQ = (idx, patch) => {
    const nextQ = draft.questions.map((q, i) => (i === idx ? { ...q, ...patch } : q));
    upd({ questions: nextQ });
  };

  const updOpt = (qIdx, optIdx, text) => {
    const q = draft.questions[qIdx];
    const nextOpts = q.options.map((o, i) => (i === optIdx ? { ...o, text } : o));
    updQ(qIdx, { options: nextOpts });
  };

  const toggleCorrectOption = (qIdx, optId) => {
    const q = draft.questions[qIdx];
    const cur = q.correct_options?.length
      ? q.correct_options
      : (q.correct_option ? q.correct_option.split(',').map((s) => s.trim().toUpperCase()).filter(Boolean) : ['A']);
    let next;
    if (cur.includes(optId)) {
      if (cur.length > 1) {
        next = cur.filter((x) => x !== optId);
      } else {
        next = cur;
      }
    } else {
      next = [...cur, optId].sort();
    }
    updQ(qIdx, {
      correct_options: next,
      correct_option: next.join(','),
      multiple_choice: next.length > 1,
    });
  };

  const addQuestion = (defaultSec = 'Section A') => {
    const newQ = {
      id: genId('q'),
      question: '',
      code_snippet: '',
      image_b64: '',
      options: [
        { id: 'A', text: '' },
        { id: 'B', text: '' },
        { id: 'C', text: '' },
        { id: 'D', text: '' },
      ],
      correct_options: ['A'],
      correct_option: 'A',
      multiple_choice: false,
      points: 2,
      negative_points: 0.5,
      section: defaultSec,
      max_attempt: '',
      choice_group: '',
    };
    upd({ questions: [...draft.questions, newQ] });
  };

  const removeQuestion = (idx) => {
    executeWithConfirm({
      title: 'Remove MCQ Question',
      message: `Are you sure you want to remove question #${idx + 1} from this MCQ paper?`,
      confirmText: 'Remove Question',
      storageKey: 'uai_skip_delete_mcq_question',
      setConfirmModal,
      onConfirm: () => {
        upd({ questions: draft.questions.filter((_, i) => i !== idx) });
      },
    });
  };

  const handlePropagate = async () => {
    if (isMaster && !(draft?.questions?.length > 0)) {
      toast('Add at least one MCQ question to Set A before deriving other sets.', 'warn');
      return;
    }
    setPropagating(true);
    try {
      if (isMaster && dirty && !frozen) {
        const ok = await save();
        if (!ok) {
          setPropagating(false);
          return;
        }
      }
      await facultyApi.propagateMCQSets(slot.id, 'SET_A');
      toast('All derivative sets (B, C, D...) successfully derived from Set A with anti-cheat question and option swapping!', 'success', 6000);
      setDirty(false);
      if (onDirtyChange) onDirtyChange(false);
      onReload();
      if (onSaved) onSaved();
    } catch (e) {
      toast(e.message || 'Failed to propagate question sets', 'error', 7000);
    } finally {
      setPropagating(false);
    }
  };

  const save = async () => {
    for (let i = 0; i < draft.questions.length; i += 1) {
      const q = draft.questions[i];
      if (!String(q.question || '').trim()) {
        toast(`Question #${i + 1} is missing prompt text.`, 'error');
        return false;
      }
      const emptyOpt = (q.options || []).find((o) => !String(o.text || '').trim());
      if (!q.options?.length || emptyOpt) {
        toast(`Question #${i + 1} has empty choice text.`, 'error');
        return false;
      }
    }
    setBusy(true);
    try {
      await facultyApi.savePaper(slot.id, active, {
        title: draft.title,
        description: draft.description,
        files: [],
        test_cases: [],
        questions: draft.questions.map((q) => {
          const qCorr = q.correct_options?.length
            ? q.correct_options
            : (q.correct_option ? q.correct_option.split(',').map((s) => s.trim().toUpperCase()).filter(Boolean) : ['A']);
          return {
            ...q,
            correct_options: qCorr,
            correct_option: qCorr.join(','),
            multiple_choice: qCorr.length > 1,
            max_attempt: q.max_attempt !== '' ? Number(q.max_attempt) : null,
          };
        }),
        sync_all_sets: isMaster ? syncAll : false,
      });
      toast(`${active.replace('_', ' ')} MCQ paper saved successfully.`, 'success');
      if (isMaster && syncAll && (slot.num_sets || 1) > 1) {
        toast(`Derivative sets (Sets B, C, D) automatically synchronized with anti-cheat shuffling.`, 'info', 5000);
      }
      setDirty(false);
      if (onDirtyChange) onDirtyChange(false);
      onReload();
      if (onSaved) onSaved();
      return true;
    } catch (e) {
      toast(e.message, 'error', 7000);
      return false;
    } finally {
      setBusy(false);
    }
  };

  // Extract distinct sections and calculate section-aware total marks
  const sectionsMap = {};
  draft.questions.forEach((q) => {
    const s = q.section || 'Section A';
    if (!sectionsMap[s]) {
      sectionsMap[s] = { name: s, count: 0, points: 0, max_attempt: q.max_attempt || null, questions: [] };
    }
    sectionsMap[s].count += 1;
    sectionsMap[s].points += Number(q.points || 0);
    if (q.max_attempt && !sectionsMap[s].max_attempt) {
      sectionsMap[s].max_attempt = q.max_attempt;
    }
    sectionsMap[s].questions.push(q);
  });

  const sectionKeys = Object.keys(sectionsMap);
  let totalAchievableMarks = 0;
  sectionKeys.forEach((k) => {
    const sec = sectionsMap[k];
    const cgMax = {};
    const effectivePts = [];
    sec.questions.forEach((q) => {
      const pts = Number(q.points || 0);
      const cg = String(q.choice_group || '').trim();
      if (cg) {
        if (!(cg in cgMax) || pts > cgMax[cg]) cgMax[cg] = pts;
      } else {
        effectivePts.push(pts);
      }
    });
    Object.values(cgMax).forEach((p) => effectivePts.push(p));
    if (sec.max_attempt && Number(sec.max_attempt) > 0 && effectivePts.length > Number(sec.max_attempt)) {
      effectivePts.sort((a, b) => b - a);
      totalAchievableMarks += effectivePts.slice(0, Number(sec.max_attempt)).reduce((a, b) => a + b, 0);
    } else {
      totalAchievableMarks += effectivePts.reduce((a, b) => a + b, 0);
    }
  });

  return (
    <div>
      {/* Top Controls & Status Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12, flexWrap: 'wrap', gap: 10 }}>
        <div style={{ fontSize: '.9rem', color: 'var(--muted, #9ca3af)', display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <span style={{ fontWeight: 700, color: 'var(--text, #0f172a)' }}>
            {draft.questions.length} Questions
          </span>
          <span>·</span>
          <span><b>{totalAchievableMarks}</b> Max Marks</span>
          <span>·</span>
          <span><b>{sectionKeys.length}</b> {sectionKeys.length === 1 ? 'Section' : 'Sections'}</span>
          {slot.negative_marking && (
            <span style={{ color: '#f59e0b', fontSize: '.8rem', background: 'rgba(245, 158, 11, 0.1)', padding: '2px 8px', borderRadius: 4, fontWeight: 600 }}>
              Negative Marking Active (-{(Number(slot.negative_factor || 0.25) * 100).toFixed(0)}%)
            </span>
          )}
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          {isMaster && (slot.num_sets || 1) > 1 && !frozen && (
            <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: '.82rem', color: '#475569', cursor: 'pointer', marginRight: 4 }}>
              <input
                type="checkbox"
                checked={syncAll}
                onChange={(e) => setSyncAll(e.target.checked)}
              />
              Auto-sync Sets B, C... on save
            </label>
          )}

          {isMaster && (slot.num_sets || 1) > 1 && !frozen && (
            <button
              className="f-btn sm"
              onClick={handlePropagate}
              disabled={propagating || busy || draft.questions.length === 0}
              title="Generate Sets B, C, D with question swapping and choice shuffling"
              style={{ background: '#f8fafc', borderColor: '#cbd5e1', color: '#1e293b' }}
            >
              <Shuffle size={14} color="#2563eb" /> {propagating ? 'Shuffling Sets…' : 'Shuffle & Sync Sets'}
            </button>
          )}

          {!isMaster && !frozen && (
            <button
              className="f-btn sm"
              onClick={handlePropagate}
              disabled={propagating || busy}
              title="Re-populate this set by jumbling questions from Master Set A"
            >
              <RefreshCw size={14} /> {propagating ? 'Syncing…' : 'Re-sync from Set A'}
            </button>
          )}

          {!frozen && (
            <button className="f-btn sm" onClick={() => addQuestion(sectionKeys[0] || 'Section A')} disabled={busy}>
              <Plus size={14} /> Add Question
            </button>
          )}

          {!frozen && (
            <button className="f-btn sm f-btn-primary" onClick={save} disabled={busy || !dirty}>
              <Save size={14} /> {dirty ? 'Save Questions' : 'Saved'}
            </button>
          )}
        </div>
      </div>

      {/* Role Banner: Master Set vs Derived Set */}
      {isMaster ? (
        <div style={{
          background: 'linear-gradient(135deg, rgba(37, 99, 235, 0.08) 0%, rgba(79, 70, 229, 0.08) 100%)',
          border: '1px solid rgba(59, 130, 246, 0.3)',
          borderRadius: 8,
          padding: '12px 16px',
          marginBottom: 16,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 12
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <Crown size={22} color="#2563eb" />
            <div>
              <div style={{ fontWeight: 700, fontSize: '.9rem', color: '#1e3a8a' }}>
                Master Question Paper (Set A)
              </div>
              <div style={{ fontSize: '.8rem', color: '#3b82f6' }}>
                Single-Input Architecture: Faculty inputs questions only once in Set A. The platform automatically generates derivative Sets (B, C, D) with distinct question sequence swapping, option shuffling, and internal choices.
              </div>
            </div>
          </div>
          {(slot.num_sets || 1) > 1 && (
            <span className="badge badge-launched" style={{ background: '#2563eb', color: '#fff', fontSize: '.75rem', whiteSpace: 'nowrap' }}>
              Master of {slot.num_sets} Sets
            </span>
          )}
        </div>
      ) : (
        <div style={{
          background: 'linear-gradient(135deg, rgba(16, 185, 129, 0.08) 0%, rgba(5, 150, 105, 0.08) 100%)',
          border: '1px solid rgba(16, 185, 129, 0.3)',
          borderRadius: 8,
          padding: '12px 16px',
          marginBottom: 16,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 12
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <Shuffle size={20} color="#059669" />
            <div>
              <div style={{ fontWeight: 700, fontSize: '.9rem', color: '#065f46' }}>
                Shuffled Variant Paper ({active.replace('_', ' ')})
              </div>
              <div style={{ fontSize: '.8rem', color: '#047857' }}>
                This set was automatically permuted from Master Set A with randomized question order and jumbled option choices. You can customize it individually or re-sync from Set A anytime.
              </div>
            </div>
          </div>
          <span className="badge" style={{ background: '#059669', color: '#fff', fontSize: '.75rem', whiteSpace: 'nowrap' }}>
            Auto-Jumbled Set
          </span>
        </div>
      )}

      {/* Sections Summary & Internal Choice Rules */}
      {sectionKeys.length > 0 && (
        <div style={{ display: 'flex', gap: 10, marginBottom: 16, flexWrap: 'wrap' }}>
          {sectionKeys.map((k) => {
            const sec = sectionsMap[k];
            return (
              <div
                key={k}
                style={{
                  background: 'var(--surface, #ffffff)',
                  border: '1px solid var(--border, #e2e8f0)',
                  borderRadius: 6,
                  padding: '8px 12px',
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                  fontSize: '.82rem'
                }}
              >
                <Layers size={14} color="#6366f1" />
                <b>{k}</b>: <span>{sec.count} Questions</span>
                <span style={{ color: '#94a3b8' }}>·</span>
                {sec.max_attempt && Number(sec.max_attempt) > 0 ? (
                  <span style={{ color: '#059669', fontWeight: 600 }}>
                    Attempt any {sec.max_attempt} of {sec.count} (Internal Choice)
                  </span>
                ) : (
                  <span style={{ color: '#64748b' }}>All {sec.count} Compulsory</span>
                )}
              </div>
            );
          })}
        </div>
      )}

      <div className="f-paper" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
        <section className="f-card">
          <Field label="Paper Title">
            <input value={draft.title} disabled={frozen} onChange={(e) => upd({ title: e.target.value })} />
          </Field>
          <Field label="Instructions shown to candidates">
            <textarea rows={3} value={draft.description} disabled={frozen} onChange={(e) => upd({ description: e.target.value })} />
          </Field>
        </section>

        {draft.questions.map((q, qIdx) => (
          <section key={q.id || qIdx} className="f-card" style={{ borderLeft: '4px solid var(--primary, #3b82f6)' }}>
            <div className="f-card-head" style={{ marginBottom: 10, display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                <span className="badge badge-launched" style={{ fontSize: '.8rem' }}>Question {qIdx + 1}</span>
                <span className="mono" style={{ color: 'var(--muted, #9ca3af)', fontSize: '.75rem' }}>ID: {q.id}</span>
                <span style={{ display: 'flex', alignItems: 'center', gap: 4, background: '#f1f5f9', padding: '2px 8px', borderRadius: 4, fontSize: '.78rem', color: '#334155' }}>
                  <Layers size={12} /> {q.section || 'Section A'}
                </span>
                {q.choice_group && (
                  <span style={{ background: '#fdf2f8', border: '1px solid #fbcfe8', padding: '2px 8px', borderRadius: 4, fontSize: '.75rem', color: '#db2777', fontWeight: 600 }}>
                    OR Group: {q.choice_group}
                  </span>
                )}
                {(() => {
                  const qCorr = q.correct_options?.length
                    ? q.correct_options
                    : (q.correct_option ? q.correct_option.split(',').map((s) => s.trim().toUpperCase()).filter(Boolean) : ['A']);
                  return qCorr.length > 1 ? (
                    <span style={{ background: '#ecfdf5', border: '1px solid #a7f3d0', padding: '2px 8px', borderRadius: 4, fontSize: '.75rem', color: '#065f46', fontWeight: 600 }}>
                      Multiple Correct: {qCorr.join(', ')}
                    </span>
                  ) : (
                    <span style={{ background: '#f0fdf4', border: '1px solid #bbf7d0', padding: '2px 8px', borderRadius: 4, fontSize: '.75rem', color: '#166534', fontWeight: 600 }}>
                      Key: {qCorr[0] || 'A'}
                    </span>
                  );
                })()}
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <label style={{ fontSize: '.8rem', color: 'var(--muted, #9ca3af)' }}>Marks:</label>
                  <input
                    type="number"
                    min={0.5}
                    step={0.5}
                    value={q.points}
                    disabled={frozen}
                    style={{ width: 56, padding: '4px 6px', fontSize: '.85rem' }}
                    onChange={(e) => updQ(qIdx, { points: Number(e.target.value) })}
                  />
                </div>
                {slot.negative_marking && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                    <label style={{ fontSize: '.8rem', color: '#f59e0b' }}>-Deduct:</label>
                    <input
                      type="number"
                      min={0}
                      step={0.25}
                      value={q.negative_points}
                      disabled={frozen}
                      style={{ width: 56, padding: '4px 6px', fontSize: '.85rem' }}
                      onChange={(e) => updQ(qIdx, { negative_points: Number(e.target.value) })}
                    />
                  </div>
                )}
                {!frozen && (
                  <button className="f-icon-btn danger" onClick={() => removeQuestion(qIdx)} title="Delete question">
                    <Trash2 size={15} />
                  </button>
                )}
              </div>
            </div>

            {/* Section & Choice Configuration Row */}
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: 10, marginBottom: 12, background: '#f8fafc', padding: 10, borderRadius: 6, border: '1px solid #e2e8f0' }}>
              <div>
                <label style={{ fontSize: '.75rem', fontWeight: 600, color: '#475569', display: 'block', marginBottom: 4 }}>
                  Section / Part
                </label>
                <input
                  value={q.section || 'Section A'}
                  disabled={frozen}
                  placeholder="e.g. Section A, Section B"
                  style={{ width: '100%', padding: '5px 8px', fontSize: '.82rem' }}
                  onChange={(e) => updQ(qIdx, { section: e.target.value })}
                />
              </div>
              <div>
                <label style={{ fontSize: '.75rem', fontWeight: 600, color: '#475569', display: 'block', marginBottom: 4 }}>
                  Section Max Attempts (Optional)
                </label>
                <input
                  type="number"
                  min={1}
                  value={q.max_attempt ?? ''}
                  disabled={frozen}
                  placeholder="Leave empty for all compulsory"
                  style={{ width: '100%', padding: '5px 8px', fontSize: '.82rem' }}
                  onChange={(e) => updQ(qIdx, { max_attempt: e.target.value })}
                />
              </div>
              <div>
                <label style={{ fontSize: '.75rem', fontWeight: 600, color: '#475569', display: 'block', marginBottom: 4 }}>
                  Choice Group (e.g. Q1_OR)
                </label>
                <input
                  value={q.choice_group || ''}
                  disabled={frozen}
                  placeholder="Optional internal OR pairing"
                  style={{ width: '100%', padding: '5px 8px', fontSize: '.82rem' }}
                  onChange={(e) => updQ(qIdx, { choice_group: e.target.value })}
                />
              </div>
            </div>

            <Field label="Question Statement *">
              <textarea
                rows={3}
                required
                value={q.question}
                disabled={frozen}
                placeholder="Enter the question text here…"
                onChange={(e) => updQ(qIdx, { question: e.target.value })}
              />
            </Field>

            <Field label="Code snippet / context (optional)">
              <textarea
                rows={3}
                className="mono"
                value={q.code_snippet}
                disabled={frozen}
                placeholder="Optional code block to accompany question…"
                onChange={(e) => updQ(qIdx, { code_snippet: e.target.value })}
              />
            </Field>

            <div style={{ marginTop: 8, marginBottom: 4 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8, marginBottom: 6 }}>
                <span style={{ fontSize: '.72rem', fontWeight: 700, color: '#475569', textTransform: 'uppercase', letterSpacing: '.04em' }}>
                  Question Diagram / Image (optional)
                </span>
                {!frozen && (
                  <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                    <label className="f-btn sm" style={{ cursor: 'pointer', margin: 0, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                      <ImageIcon size={13} /> {q.image_b64 ? 'Replace Image' : 'Upload Diagram Image'}
                      <input
                        type="file"
                        accept="image/png,image/jpeg,image/webp,image/gif"
                        style={{ display: 'none' }}
                        onChange={async (e) => {
                          const picked = e.target.files?.[0];
                          e.target.value = '';
                          if (!picked) return;
                          if (!/^image\/(png|jpeg|jpg|webp|gif)$/i.test(picked.type || '') && !/\.(png|jpe?g|webp|gif)$/i.test(picked.name || '')) {
                            toast('Please select a PNG, JPEG, WebP, or GIF image for the MCQ diagram.', 'error');
                            return;
                          }
                          if (picked.size > 5 * 1024 * 1024) {
                            toast('Diagram image exceeds the 5 MB upload limit.', 'error');
                            return;
                          }
                          try {
                            const compressed = await compressImageToDataUrl(picked, 1280);
                            updQ(qIdx, { image_b64: compressed });
                            toast(`Attached diagram image to Q#${qIdx + 1}`, 'success');
                          } catch (err) {
                            toast(err?.message || 'Could not process diagram image.', 'error');
                          }
                        }}
                      />
                    </label>
                    {q.image_b64 && (
                      <button
                        type="button"
                        className="f-btn sm"
                        onClick={() => updQ(qIdx, { image_b64: '' })}
                      >
                        <Trash2 size={13} /> Remove Image
                      </button>
                    )}
                  </div>
                )}
              </div>
              {q.image_b64 && (
                <div style={{ padding: 8, borderRadius: 8, border: '1px solid #cbd5e1', background: '#f8fafc', display: 'inline-block', maxWidth: '100%' }}>
                  <img
                    src={q.image_b64}
                    alt={`Question ${qIdx + 1} diagram`}
                    style={{ maxWidth: '100%', maxHeight: 240, objectFit: 'contain', display: 'block', borderRadius: 4 }}
                  />
                </div>
              )}
            </div>

            <div style={{ marginTop: 12 }}>
              {(() => {
                const qCorr = q.correct_options?.length
                  ? q.correct_options
                  : (q.correct_option ? q.correct_option.split(',').map((s) => s.trim().toUpperCase()).filter(Boolean) : ['A']);
                return (
                  <>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6, flexWrap: 'wrap', gap: 6 }}>
                      <label style={{ fontSize: '.82rem', fontWeight: 600 }}>
                        Answer Options & Correct Key (Select one or multiple correct answers):
                      </label>
                      {qCorr.length > 1 ? (
                        <span style={{ fontSize: '.75rem', background: '#ecfdf5', border: '1px solid #a7f3d0', color: '#047857', padding: '2px 8px', borderRadius: 4, fontWeight: 600 }}>
                          Multi-Answer Question ({qCorr.join(', ')})
                        </span>
                      ) : (
                        <span style={{ fontSize: '.75rem', color: '#64748b' }}>
                          Single Answer ({qCorr[0] || 'None'})
                        </span>
                      )}
                    </div>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                      {q.options.map((opt, optIdx) => {
                        const isOptionCorrect = qCorr.includes(opt.id);
                        return (
                          <div key={opt.id || optIdx} style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                            <label style={{ display: 'flex', alignItems: 'center', gap: 6, cursor: frozen ? 'default' : 'pointer' }} title="Toggle as correct answer key">
                              <input
                                type="checkbox"
                                checked={isOptionCorrect}
                                disabled={frozen}
                                onChange={() => toggleCorrectOption(qIdx, opt.id)}
                                style={{ cursor: frozen ? 'default' : 'pointer', width: 16, height: 16, accentColor: '#10b981' }}
                              />
                              <span className="mono" style={{ fontWeight: 700, minWidth: 20 }}>{opt.id}.</span>
                            </label>
                            <input
                              value={opt.text}
                              disabled={frozen}
                              placeholder={`Option ${opt.id} text…`}
                              style={{ flex: 1 }}
                              onChange={(e) => updOpt(qIdx, optIdx, e.target.value)}
                            />
                            {isOptionCorrect && (
                              <span style={{ fontSize: '.75rem', color: '#10b981', background: '#ecfdf5', border: '1px solid #a7f3d0', padding: '3px 8px', borderRadius: 4, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 4 }}>
                                <CheckCircle2 size={13} /> Correct Key
                              </span>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </>
                );
              })()}
            </div>
          </section>
        ))}

        {draft.questions.length === 0 && (
          <Empty text="No questions added yet. Click 'Add Question' above to create one." />
        )}
      </div>
      {confirmModal && (
        <FacultyConfirmModal {...confirmModal} onClose={() => setConfirmModal(null)} />
      )}
    </div>
  );
}

export default function PapersTab({ slot, editor, onSaved, user }) {
  const { data, error, reload } = useAsync(() => facultyApi.papers(slot.id), [slot.id]);
  const [selectedSet, setSelectedSet] = useState(slot.set_codes?.[0] || 'SET_A');
  const [isDirty, setIsDirty] = useState(false);
  const [confirmModal, setConfirmModal] = useState(null);
  const createdBy = (slot?.created_by || '').trim().toLowerCase();
  const isOwner = user ? (
    [slot?.created_by, slot?.faculty_email].some((e) => e && user.email && e.trim().toLowerCase() === user.email.trim().toLowerCase())
    || (user.role === 'SUPER_ADMIN' && (!createdBy || createdBy === 'system'))
  ) : !!editor;
  const canEdit = !!editor && isOwner;
  const frozen = slot.status === 'LAUNCHED' || !canEdit;
  const mcqFrozen = frozen || slot.status === 'COMPLETED';
  const testsOnly = slot.exam_type !== 'MCQ' && slot.status === 'COMPLETED' && canEdit;

  const validSets = slot.set_codes?.length ? slot.set_codes : ['SET_A'];
  const active = validSets.includes(selectedSet) ? selectedSet : validSets[0];

  if (error) return <div className="f-alert">{error}</div>;
  if (!data) return <div className="f-center-pad"><div className="spinner" /></div>;

  const currentSet = (data?.question_sets || []).find((q) => q.set_code === active) || (data?.question_sets || [])[0];

  const handleSelectSet = (s) => {
    if (s === active) return;
    if (isDirty) {
      setConfirmModal({
        title: 'Discard Unsaved Changes?',
        message: 'You have unsaved changes in this question set. Discard changes and switch sets?',
        confirmText: 'Discard Changes',
        confirmStyle: 'warning',
        storageKey: null,
        onConfirm: () => {
          setIsDirty(false);
          setSelectedSet(s);
        },
      });
      return;
    }
    setSelectedSet(s);
  };

  return (
    <div>
      {!canEdit && <div className="f-info"><Lock size={15} /> {['SUPER_ADMIN', 'EXAM_DEPT'].includes(user?.role) ? 'View-Only Oversight — question papers and test cases can only be edited by the slot creator.' : 'Question papers and test cases are read-only for invigilators.'}</div>}
      {frozen && editor && slot.status === 'LAUNCHED' && <div className="f-info"><Lock size={15} /> The exam is LIVE — question papers are frozen to protect integrity.</div>}
      {slot.exam_type === 'MCQ' && slot.status === 'COMPLETED' && editor && <div className="f-info"><Lock size={15} /> Exam completed — MCQ question papers and answer keys are locked.</div>}
      {testsOnly && <div className="f-info">Exam completed — only test cases can be edited (then use “Evaluate all” in Results).</div>}

      {/* Mode Info Bar */}
      {slot.exam_type === 'MCQ' && (
        <div style={{
          background: '#f8fafc',
          border: '1px solid #e2e8f0',
          borderRadius: 8,
          padding: '10px 14px',
          marginBottom: 12,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 10
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: '.85rem', color: '#1e293b' }}>
            <span style={{ fontSize: '1.1rem' }}>📝</span>
            <b>Objective MCQ Examination</b>
            <span style={{ color: '#94a3b8' }}>·</span>
            <span style={{ color: '#475569' }}>Anti-cheat question swapping & option jumbling active</span>
            {slot.shuffle_questions && <span className="badge" style={{ fontSize: '.7rem', background: '#e0f2fe', color: '#0369a1' }}>Jumble Qs per Student</span>}
            {slot.shuffle_options && <span className="badge" style={{ fontSize: '.7rem', background: '#f0fdf4', color: '#15803d' }}>Jumble Options per Student</span>}
          </div>
          <div style={{ fontSize: '.8rem', color: '#64748b' }}>
            Single Master Set Input: Edit <b>SET A</b>, system handles sets B, C, D automatically
          </div>
        </div>
      )}

      {/* Set Tabs with Master & Shuffled indicator badges */}
      <div className="f-set-tabs">
        {(slot.set_codes || []).map((s) => {
          const isMaster = s === 'SET_A';
          return (
            <button key={s} className={active === s ? 'on' : ''} onClick={() => handleSelectSet(s)}>
              <SetBadge set={s} /> {s.replace('_', ' ')}
              {slot.exam_type === 'MCQ' && (
                <span style={{ marginLeft: 6, fontSize: '.7rem', opacity: 0.85 }}>
                  {isMaster ? '👑 Master' : '🔀 Shuffled'}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {!currentSet ? <Empty text="Set not found." /> : (
        slot.exam_type === 'MCQ' ? (
          <MCQPaperSetEditor
            key={`${slot.id}-${active}-${currentSet?.id || 'empty'}-${currentSet?.updated_at || 'v1'}`}
            slot={slot}
            active={active}
            initialSet={currentSet}
            frozen={mcqFrozen}
            onSaved={onSaved}
            onReload={reload}
            onDirtyChange={setIsDirty}
          />
        ) : (
          <PaperSetEditor
            key={`${slot.id}-${active}-${currentSet?.id || 'empty'}-${currentSet?.updated_at || 'v1'}`}
            slot={slot}
            active={active}
            initialSet={currentSet}
            frozen={frozen}
            testsOnly={testsOnly}
            canEdit={canEdit}
            onSaved={onSaved}
            onReload={reload}
            onDirtyChange={setIsDirty}
          />
        )
      )}
      {confirmModal && (
        <FacultyConfirmModal {...confirmModal} onClose={() => setConfirmModal(null)} />
      )}
    </div>
  );
}
