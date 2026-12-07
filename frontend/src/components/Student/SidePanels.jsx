import React, { useState, useEffect, useCallback } from 'react';
import { BookOpen, CheckCircle2, XCircle, FlaskConical, Database, RefreshCw, MessageSquare, EyeOff, Lock } from 'lucide-react';
import { studentApi } from '../../services/api';
import ConfirmModal from './ConfirmModal';

export function QuestionPanel({ paper }) {
  const [zoom, setZoom] = useState(100);
  if (!paper) return <div className="side-empty"><div className="spinner" /></div>;
  return (
    <div className="side-scroll">
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '8px' }}>
        <div className="side-title" style={{ margin: 0 }}><BookOpen size={15} /> {paper.title}</div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '3px' }}>
          <button
            className="side-zoom-btn"
            title="Decrease text size"
            onClick={() => setZoom((z) => Math.max(85, z - 10))}
          >
            A-
          </button>
          <span style={{ fontSize: '11px', color: '#64748b', minWidth: '34px', textAlign: 'center' }}>{zoom}%</span>
          <button
            className="side-zoom-btn"
            title="Increase text size"
            onClick={() => setZoom((z) => Math.min(150, z + 10))}
          >
            A+
          </button>
        </div>
      </div>
      <div className="side-sub">Paper {paper.set_code?.replace('_', ' ')}{paper.total_marks ? ` · Auto-graded marks: ${paper.total_marks}` : ''}</div>
      <div className="question-text" style={{ fontSize: `${zoom * 0.01 * 0.88}rem`, lineHeight: 1.6 }}>{paper.description || 'Complete the tasks in the provided files.'}</div>
      {paper.files?.length > 0 && (
        <>
          <div className="side-h">Provided files</div>
          {paper.files.map((f) => (
            <div key={f.file_path} className="side-file">{f.read_only && <Lock size={12} />} <span className="mono">{f.file_path}</span>{f.read_only && <em>read-only</em>}</div>
          ))}
        </>
      )}
    </div>
  );
}

export function TestsPanel({ paper, question, onRunTests, disabled }) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const qTests = Array.isArray(question?.test_cases) ? question.test_cases : [];
  const tests = qTests.length > 0 ? qTests : (paper?.test_cases || []);
  const visible = tests.filter((t) => !t.hidden);

  const run = async (id) => {
    setBusy(true);
    setError('');
    try { setResult(await onRunTests(id)); } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const byId = Object.fromEntries((result?.results || []).map((r) => [r.id, r]));

  return (
    <div className="side-scroll">
      <div className="side-title"><FlaskConical size={15} /> Test cases</div>
      <div className="side-sub">{visible.length} sample test(s) you can run · {tests.length - visible.length} hidden test(s) evaluated after submission</div>
      {tests.length === 0 && <div className="side-note">No automated tests for this paper. Your faculty will evaluate manually.</div>}
      {visible.length > 0 && (
        <button className="stu-btn stu-btn-success" style={{ width: '100%', margin: '8px 0 12px' }} disabled={busy || disabled} onClick={() => run(null)}>
          {busy ? 'Running…' : 'Run all sample tests'}
        </button>
      )}
      {error && <div className="stu-alert">{error}</div>}
      {result && <div className="side-score">Sample score: <b>{result.score}</b> / {result.max_score}</div>}
      {tests.map((t) => {
        const r = byId[t.id];
        return (
          <div key={t.id} className={`test-card ${r ? (r.passed ? 'pass' : 'fail') : ''}`}>
            <div className="test-head">
              {t.hidden ? <EyeOff size={14} /> : r ? (r.passed ? <CheckCircle2 size={14} color="#34d399" /> : <XCircle size={14} color="#f87171" />) : <FlaskConical size={14} />}
              <b>{t.name}</b><span>{t.marks} mk</span>
              {!t.hidden && <button className="stu-mini" disabled={busy || disabled} onClick={() => run(t.id)}>Run</button>}
            </div>
            {!t.hidden && (
              <div className="test-io">
                <div><span>file</span><code>{t.entry_file}</code></div>
                {t.stdin && <div><span>input</span><pre>{t.stdin}</pre></div>}
                <div><span>expected</span><pre>{t.expected_output}</pre></div>
                {r && <div><span>your output</span><pre className={r.passed ? '' : 'bad'}>{r.actual_output || '(no output)'}{r.stderr ? `\n${r.stderr}` : ''}</pre></div>}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

export function DatabasePanel({ dialect }) {
  const [info, setInfo] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);
  const load = useCallback(async () => {
    setError('');
    try { setInfo(await studentApi.sqlInfo()); } catch (e) { setError(e.message); }
  }, []);
  useEffect(() => {
    let active = true;
    studentApi.sqlInfo()
      .then((data) => { if (active) { setError(''); setInfo(data); } })
      .catch((e) => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [dialect]);
  const doReset = async () => {
    setBusy(true);
    try { await studentApi.sqlReset(); await load(); } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  return (
    <div className="side-scroll">
      <div className="side-title"><Database size={15} /> Your SQL database</div>
      <div className="side-sub">Engine selected by faculty: <b>{info?.label || dialect}</b></div>
      {error && <div className="stu-alert">{error}</div>}
      {info && info.available === false && <div className="stu-alert">SQL server unavailable: {info.error}</div>}
      {info && info.engine !== 'sqlite' && info.available && (
        <div className="db-kv">
          <div><span>Host</span><code>{info.host}:{info.port}</code></div>
          <div><span>Database</span><code>{info.database}</code></div>
          <div><span>User</span><code>{info.user}</code></div>
          <div><span>Password</span><code>{info.password}</code></div>
        </div>
      )}
      <div className="side-note">
        Write SQL in any <code>.sql</code> file and press <b>Run</b> — every statement executes on your private database and results appear as tables in the terminal.
        Programs (e.g. Python) can connect using the environment variables <code>EXAM_DB_HOST</code>, <code>EXAM_DB_PORT</code>, <code>EXAM_DB_USER</code>, <code>EXAM_DB_PASSWORD</code>, <code>EXAM_DB_NAME</code>.
      </div>
      <button className="stu-btn stu-btn-ghost" style={{ width: '100%', marginTop: 10 }} onClick={() => setConfirmReset(true)} disabled={busy}><RefreshCw size={14} /> Reset my database</button>
      {confirmReset && (
        <ConfirmModal
          isOpen={confirmReset}
          title="Reset Database"
          message="Drop ALL tables and records in your private database and start fresh? This cannot be undone."
          confirmText="Reset Database"
          confirmStyle="danger"
          icon="reset"
          onConfirm={doReset}
          onClose={() => setConfirmReset(false)}
        />
      )}
    </div>
  );
}

export function MessagesPanel({ messages }) {
  return (
    <div className="side-scroll">
      <div className="side-title"><MessageSquare size={15} /> Invigilator messages</div>
      {messages.length === 0 && <div className="side-note">No messages yet.</div>}
      {[...messages].reverse().map((m) => (
        <div key={m.id} className="msg-card">
          <div className="msg-meta">{m.sender || 'Invigilator'} · {m.created_at ? new Date(m.created_at).toLocaleTimeString() : ''}{m.roll_number ? ' · to you' : ''}</div>
          <div>{m.message}</div>
        </div>
      ))}
    </div>
  );
}

export function PreviewPanel({ files = [], activeFile, onOpenPreview, isDark = true }) {
  const isHtmlOrReact = (p) => {
    const ext = (p || '').split('.').pop().toLowerCase();
    return ['html', 'htm', 'jsx', 'tsx'].includes(ext);
  };
  const webFiles = files.filter((f) => isHtmlOrReact(f.file_path));

  return (
    <div className="side-scroll">
      <div className="side-title" style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
        <span style={{ fontSize: '15px' }}>🌐</span> Live Preview
      </div>
      <div className="side-sub">HTML5 & React Component Live Preview</div>

      <button
        className="stu-btn stu-btn-primary"
        style={{ width: '100%', margin: '10px 0 14px', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '6px' }}
        onClick={() => onOpenPreview(activeFile && isHtmlOrReact(activeFile) ? activeFile : (webFiles[0]?.file_path || 'index.html'))}
      >
        <span>🌐</span> Open Live Preview Tab
      </button>

      <div className="side-h" style={{ marginTop: '8px' }}>Previewable Files ({webFiles.length})</div>
      {webFiles.length === 0 ? (
        <div className="side-note">
          No HTML or React (<code>.jsx</code>) files found. Create an <code>index.html</code> or <code>App.jsx</code> to preview your web application.
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '4px', margin: '6px 0 14px' }}>
          {webFiles.map((f) => {
            const p = f.file_path;
            const isReact = p.endsWith('.jsx') || p.endsWith('.tsx');
            return (
              <div
                key={p}
                className={`file-row ${activeFile === p ? 'on' : ''}`}
                style={{ cursor: 'pointer', padding: '6px 8px', borderRadius: '4px' }}
                onClick={() => onOpenPreview(p)}
                title={`Open preview for ${p}`}
              >
                <span style={{ fontSize: '13px', flexShrink: 0 }}>{isReact ? '⚛️' : '🌐'}</span>
                <span className="mono">{p}</span>
                <span style={{ flexShrink: 0, marginLeft: 'auto', fontSize: '10px', color: isDark ? '#38bdf8' : '#0284c7', background: isDark ? '#0f172a' : '#e0f2fe', padding: '1px 5px', borderRadius: '3px' }}>
                  {isReact ? 'React' : 'HTML'}
                </span>
              </div>
            );
          })}
        </div>
      )}

      <div className="side-note" style={{ marginTop: '12px', lineHeight: 1.5 }}>
        <b>Features:</b>
        <ul style={{ margin: '6px 0 0', paddingLeft: '18px' }}>
          <li><b>Dedicated Tab</b>: Previews in full width & height without squeezing the code editor.</li>
          <li><b>Offline React 18/19</b>: In-browser Babel JSX transpilation with <code>useState</code>, <code>useEffect</code> & hooks.</li>
          <li><b>Multi-file Bundling</b>: Automatically links workspace <code>.css</code> stylesheets and assets.</li>
          <li><b>Responsive Views</b>: Test desktop, laptop, tablet, and mobile layouts.</li>
        </ul>
      </div>
    </div>
  );
}
