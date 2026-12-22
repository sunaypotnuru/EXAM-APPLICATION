import React, { useEffect, useMemo, useRef, useState } from 'react';
import Editor from '@monaco-editor/react';
import {
  Lock, Unlock, PauseCircle, PlayCircle, TimerReset, MessageSquare, RotateCcw,
  Send, Download, FlaskConical, Code2, History, ShieldAlert, ShieldCheck, ShieldOff,
  AlertTriangle, Info, RefreshCw, Undo2, LifeBuoy, Award, CheckCircle, Save, Camera,
  Play, Terminal, Copy, Check, Loader2, X, Volume2, VolumeX, Globe,
} from 'lucide-react';
import { Drawer, CandidateStatus, SetBadge, Modal, AuthImage } from './common';
import { useToast, fmtClock, fmtTime, fmtDateTime } from './facultyUtils';
import AnomalyTable from './AnomalyTable';
import CandidateMCQReview from './CandidateMCQReview';
import { facultyApi, tokens } from '../../services/api';
import { isPreviewable } from '../../services/webviewUtils';
import { useLiveEvent } from '../../hooks/useFacultySocket';
import TerminalPanel from '../Student/TerminalPanel';
import WebviewPreview from '../Student/WebviewPreview';
import CanvasPdfViewer from '../Common/CanvasPdfViewer';

function Base64PdfFrame({ dataUri, title }) {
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
          nextErr = 'Preview blocked: PDF content is not a valid base64 PDF payload.';
        } else {
          const raw = atob(m[1].replace(/\s+/g, ''));
          const bytes = new Uint8Array(raw.length);
          for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
          nextUrl = URL.createObjectURL(new Blob([bytes], { type: 'application/pdf' }));
        }
      } catch {
        nextErr = 'Unable to decode submitted PDF document.';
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

  if (err) {
    return (
      <div style={{ padding: 20, color: '#94a3b8', background: '#0f172a', height: '100%', overflow: 'auto', fontSize: '.85rem' }}>
        {err}
      </div>
    );
  }
  if (!blobUrl) {
    return (
      <div style={{ padding: 20, color: '#94a3b8', background: '#0f172a', height: '100%', overflow: 'auto', fontSize: '.85rem' }}>
        Loading PDF preview...
      </div>
    );
  }
  return <CanvasPdfViewer src={blobUrl} title={title} theme="light" minHeight={260} />;
}

const lang = (p) => ({
  py: 'python', c: 'c', h: 'c', cpp: 'cpp', cc: 'cpp', cxx: 'cpp', hpp: 'cpp',
  java: 'java', js: 'javascript', jsx: 'javascript', mjs: 'javascript', cjs: 'javascript',
  ts: 'typescript', tsx: 'typescript', go: 'go', rs: 'rust', php: 'php', rb: 'ruby',
  sql: 'sql', html: 'html', htm: 'html', css: 'css', sh: 'shell', bash: 'shell',
  r: 'r', json: 'json', md: 'markdown', xml: 'xml', yaml: 'yaml', yml: 'yaml',
}[(p || '').split('.').pop().toLowerCase()] || 'plaintext');

function DrawerClock({ timing, isExamConcluded, isCandidateConcluded, isPaused, fetchedAt }) {
  const [now, setNow] = useState(() => Date.now());
  const clockStopped = isExamConcluded || !!timing?.stopped;
  useEffect(() => {
    if (!timing?.started || clockStopped || isPaused) return undefined;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [timing?.started, clockStopped, isPaused]);
  if (!timing?.started) {
    return <span className="f-muted">{isExamConcluded ? 'Exam ended' : 'not started'}</span>;
  }
  const stopped = isExamConcluded || !!timing.stopped;
  if (stopped) {
    return (
      <span style={{ fontWeight: 700, color: '#64748b' }}>
        {isCandidateConcluded ? 'Submitted' : 'Concluded'} · {fmtClock(timing.elapsed_seconds || 0)} used
      </span>
    );
  }
  const drawerElapsed = Math.max(0, (now - fetchedAt) / 1000);
  const drawerRemaining = Math.max(0, (timing.remaining_seconds || 0) - (isPaused ? 0 : drawerElapsed));
  return <span style={{ fontWeight: 700, color: '#1d4ed8' }}>{fmtClock(drawerRemaining)} left</span>;
}

export default function CandidateDrawer(props) {
  const { slot, roll, initialTab } = props;
  const resetKey = `${roll || ''}|${slot?.id || ''}|${slot?.exam_type || ''}|${initialTab || ''}`;
  return <CandidateDrawerInner key={resetKey} {...props} />;
}

function CandidateDrawerInner({ slot, roll, onClose, onChanged, editor, user, initialTab }) {
  const isEditor = editor ?? (user?.role !== 'INVIGILATOR');
  const roleUp = String(user?.role || '').toUpperCase();
  const canPublishTranscripts = ['SUPER_ADMIN', 'EXAM_DEPT'].includes(roleUp) || (roleUp === 'FACULTY' && !!user?.can_publish_transcripts);
  const createdBy = (slot?.created_by || '').trim().toLowerCase();
  const isOwner = user ? (
    [slot?.created_by, slot?.faculty_email].some(
      (e) => e && user.email && e.trim().toLowerCase() === user.email.trim().toLowerCase()
    ) || (roleUp === 'SUPER_ADMIN' && (!createdBy || createdBy === 'system'))
  ) : isEditor;
  const toast = useToast();
  const [tab, setTab] = useState(initialTab || (slot?.exam_type === 'MCQ' ? 'mcq' : 'code'));
  const [info, setInfo] = useState(null);
  const [file, setFile] = useState(null);
  const [telemetry, setTelemetry] = useState([]);
  const [snaps, setSnaps] = useState([]);
  const [snapIdx, setSnapIdx] = useState(0);
  const [snapTime, setSnapTime] = useState(() => Date.now());
  const [snapErrors, setSnapErrors] = useState({});
  const [dialog, setDialog] = useState(null);
  const [text, setText] = useState('');
  const [announceAudio, setAnnounceAudio] = useState(false);
  const [incidentRemarks, setIncidentRemarks] = useState('');
  const [incidentSeverity, setIncidentSeverity] = useState('HIGH');
  const [incidentCategory, setIncidentCategory] = useState('UNAUTHORIZED_MATERIALS');
  const [evalRes, setEvalRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [marks, setMarks] = useState('');
  const [remarks, setRemarks] = useState('');
  const marksLoadedRef = React.useRef(false);
  const [runningCode, setRunningCode] = useState(false);
  const [execResult, setExecResult] = useState(null);
  const [fetchedAt, setFetchedAt] = useState(() => Date.now());
  const [customStdin, setCustomStdin] = useState('');
  const [showStdinBox, setShowStdinBox] = useState(false);
  const [showConsole, setShowConsole] = useState(false);
  const [showWebPreview, setShowWebPreview] = useState(false);
  const [showTerm, setShowTerm] = useState(false);
  const [copiedStdout, setCopiedStdout] = useState(false);
  const [trBusy, setTrBusy] = useState(false);
  const [zoomSnap, setZoomSnap] = useState(null);
  const drawerTermRef = useRef(null);
  const fetchSeqRef = useRef(0);

  const handleCompileRun = async (overrideFile = null) => {
    const targetFile = overrideFile || file || files[0]?.file_path;
    if (!targetFile) {
      toast('No file selected to run', 'warning');
      return;
    }
    if (/\.(pdf|png|jpe?g|gif|webp|bmp|ico|zip|tar|gz|bin|exe|class)$/i.test(targetFile)) {
      toast('Binary/image files cannot be executed directly', 'warning');
      return;
    }
    setRunningCode(true);
    setShowConsole(true);
    try {
      const res = await facultyApi.candRun(slot.id, roll, targetFile, customStdin || '', null);
      setExecResult(res);
      if (res.success) {
        toast(`Execution succeeded (${Number(res.duration || 0).toFixed(2)}s)`, 'success');
      } else if (res.phase === 'compile' || res.is_compile_error) {
        toast('Compilation error detected', 'error');
      } else if (res.timed_out) {
        toast('Execution timed out (exceeded limit)', 'warning');
      } else {
        toast(`Execution finished (Exit code: ${res.exit_code})`, res.exit_code === 0 ? 'success' : 'warning');
      }
    } catch (e) {
      toast(e.message || 'Failed to execute code in sandbox', 'error');
      setExecResult({
        success: false,
        phase: 'run',
        stderr: e.message || 'Execution request failed',
        exit_code: -1,
        stdout: '',
        duration: 0,
      });
    } finally {
      setRunningCode(false);
    }
  };

  const copyConsoleOutput = async () => {
    const textToCopy = [
      execResult?.stdout ? `--- STDOUT ---\n${execResult.stdout}` : '',
      execResult?.stderr ? `--- STDERR ---\n${execResult.stderr}` : '',
    ].filter(Boolean).join('\n\n') || '(no output)';
    let copied = false;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(textToCopy);
        copied = true;
      }
    } catch { /* fallback */ }
    if (!copied) {
      try {
        const ta = document.createElement('textarea');
        ta.value = textToCopy;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        copied = document.execCommand('copy');
        document.body.removeChild(ta);
      } catch { /* ignore */ }
    }
    if (copied) {
      setCopiedStdout(true);
      setTimeout(() => setCopiedStdout(false), 2000);
    }
  };

  const activeEval = evalRes || (info?.submission?.evaluation?.results ? info.submission.evaluation : null);

  const syncMarks = React.useCallback((sub, cand) => {
    if (!marksLoadedRef.current) {
      if (sub && sub.faculty_marks !== null && sub.faculty_marks !== undefined) {
        setMarks(String(sub.faculty_marks));
        setRemarks(sub.faculty_remarks || '');
        marksLoadedRef.current = true;
      } else {
        const autoEval = sub?.evaluation || cand?.evaluation;
        if (autoEval?.score !== null && autoEval?.score !== undefined) {
          setMarks(String(autoEval.score));
          setRemarks(autoEval.percentage !== undefined ? `Auto-evaluated: ${autoEval.percentage}%` : '');
        } else {
          setMarks('0');
        }
        marksLoadedRef.current = true;
      }
    }
  }, []);

  const pickPreferredFile = React.useCallback((prevFile, fileList) => {
    const valid = (fileList || []).filter((x) => x && !x.is_directory && x.file_path);
    if (prevFile && valid.some((x) => x.file_path === prevFile)) return prevFile;
    return valid.find((x) => (x.file_content || '').trim().length > 0)?.file_path || valid[0]?.file_path || null;
  }, []);

  const load = async () => {
    const seq = ++fetchSeqRef.current;
    try {
      const r = await facultyApi.candFiles(slot.id, roll);
      if (fetchSeqRef.current !== seq) return;
      setFetchedAt(Date.now());
      setInfo(r);
      syncMarks(r.submission, r.candidate);
      setFile((f) => pickPreferredFile(f, r.files));
    } catch (e) { toast(e.message, 'error'); }
  };
  const loadTelemetry = async () => {
    const seq = fetchSeqRef.current;
    try {
      const res = await facultyApi.candTelemetry(slot.id, roll);
      if (fetchSeqRef.current === seq) setTelemetry(res.telemetry || []);
    } catch { /* ignore */ }
  };

  const saveMarks = async () => {
    setBusy(true);
    try {
      const numMarks = marks.trim() === '' ? null : Number(marks);
      await facultyApi.marks(slot.id, roll, numMarks, remarks.trim());
      toast('Marks and evaluation remarks saved', 'success');
      await load();
      if (onChanged) onChanged();
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    let active = true;
    const seq = ++fetchSeqRef.current;
    const fetchInfo = async () => {
      try {
        const r = await facultyApi.candFiles(slot.id, roll);
        if (!active || fetchSeqRef.current !== seq) return;
        setFetchedAt(Date.now());
        setInfo(r);
        syncMarks(r.submission, r.candidate);
        setFile((f) => pickPreferredFile(f, r.files));
      } catch (e) {
        if (active && fetchSeqRef.current === seq) toast(e.message, 'error');
      }
    };
    const fetchTelem = async () => {
      try {
        const r = await facultyApi.candTelemetry(slot.id, roll);
        if (active && fetchSeqRef.current === seq) setTelemetry(r.telemetry || []);
      } catch { /* ignore */ }
    };
    fetchInfo();
    fetchTelem();
    if (slot.status !== 'LAUNCHED') {
      return () => { active = false; };
    }
    const t = setInterval(fetchInfo, 5000);
    return () => {
      active = false;
      clearInterval(t);
    };
  }, [slot.id, slot.status, roll, toast, syncMarks, pickPreferredFile]);

  useEffect(() => {
    if (tab !== 'timeline' || !file) return undefined;
    let alive = true;
    facultyApi.candSnapshots(slot.id, roll, file).then((r) => {
      if (!alive) return;
      setSnaps(r.snapshots || []);
      setSnapIdx(Math.max(0, (r.snapshots || []).length - 1));
    }).catch(() => {});
    return () => { alive = false; };
  }, [tab, file, slot.id, roll]);

  useLiveEvent((m) => {
    const evRoll = String(m.roll_number || m.telemetry?.roll_number || '').trim().toUpperCase();
    const myRoll = String(roll || '').trim().toUpperCase();
    if (m.event === 'directory_changed' && (!evRoll || evRoll === myRoll)) {
      load();
      return;
    }
    if (m.slot_id === slot.id && m.event === 'slot_changed' && m.status !== 'DELETED') {
      load();
      return;
    }
    if (m.slot_id === slot.id && evRoll && evRoll === myRoll) {
      if (['draft_saved', 'candidate_changed', 'submission', 'submission_removed', 'evaluation', 'candidate_warned', 'incident_reported'].includes(m.event)) load();
      if (m.event === 'presence') {
        setInfo((prev) => {
          if (!prev) return prev;
          const prevPres = prev.presence || {};
          return {
            ...prev,
            presence: {
              ...prevPres,
              ...(m.online !== undefined ? { browser_online: !!m.online } : {}),
              ...(m.agent_online !== undefined ? { agent_online: !!m.agent_online } : {}),
              ...(m.focus !== undefined ? { focus: !!m.focus } : {}),
            },
          };
        });
      }
      if (m.event === 'telemetry' && m.telemetry) {
        const t = m.telemetry;
        setTelemetry((prev) => {
          if (t.id && prev.some((x) => x.id === t.id)) return prev;
          return [t, ...prev];
        });
        setInfo((prev) => {
          if (!prev?.candidate) return prev;
          const cur = prev.candidate;
          const isAnom = t.is_anomaly !== undefined ? !!t.is_anomaly : (t.severity !== 'INFO' || Number(t.points || 0) > 0);
          const nextTot = t.total_violations !== undefined ? Number(t.total_violations) : (Number(cur.total_violations || 0) + (isAnom ? 1 : 0));
          const nextPts = t.violation_points !== undefined ? Number(t.violation_points) : (Number(cur.violation_points || 0) + Number(t.points || 0));
          return {
            ...prev,
            candidate: {
              ...cur,
              violation_points: nextPts,
              total_violations: nextTot,
              total_anomalies: nextTot,
              is_locked: t.is_locked !== undefined ? !!t.is_locked : cur.is_locked,
              risk_score: t.risk_score !== undefined ? t.risk_score : cur.risk_score,
              risk_level: t.risk_level !== undefined ? t.risk_level : cur.risk_level,
            },
          };
        });
      } else if (m.event === 'telemetry') {
        loadTelemetry();
      }
      if (m.event === 'candidate_snapshot_updated') {
        setSnapErrors({});
        setSnapTime(Date.now());
      }
    }
  }, [slot.id, roll]);

  useEffect(() => {
    if (tab !== 'proctor') return undefined;
    const t = setInterval(() => {
      setSnapErrors((prev) => ({ ...prev, [`latest-${roll}-${snapTime}`]: false }));
      setSnapTime(Date.now());
    }, 60000);
    return () => clearInterval(t);
  }, [tab, roll, snapTime]);

  const c = info?.candidate;
  const files = (info?.files || []).filter((f) => !f.is_directory);
  const candFilesMap = useMemo(() => {
    const m = {};
    for (const f of (info?.files || [])) {
      if (f && !f.is_directory && f.file_path) m[f.file_path] = f.file_content ?? '';
    }
    return m;
  }, [info]);
  const webPreviewTarget = useMemo(() => {
    const list = (info?.files || []).filter((f) => !f.is_directory);
    if (file && isPreviewable(file)) return file;
    return (
      list.find((f) => /^index\.html?$/i.test((f.file_path || '').split('/').pop() || ''))?.file_path
      || list.find((f) => isPreviewable(f.file_path))?.file_path
      || ''
    );
  }, [file, info]);
  const hasWebPreviewFiles = Boolean(webPreviewTarget);
  const current = files.find((f) => f.file_path === file);
  const snap = snaps[snapIdx];
  const currentContent = (tab === 'timeline' ? snap?.file_content : current?.file_content) || '';
  const hasInteractiveInput = /cin\s*>>|scanf\s*\(|input\s*\(|Scanner\s|readline\s*\(|System\.in/i.test(currentContent);
  const timing = info?.timing;
  const presence = info?.presence || {};
  const slotStatus = info?.slot_status || slot?.status;
  const isSlotConcluded = slotStatus === 'COMPLETED' || slotStatus === 'ARCHIVED' || slotStatus === 'DELETED';
  const isCandidateConcluded = Boolean(info?.is_concluded) || Boolean(info?.submission) || ['SUBMITTED', 'COMPLETED', 'EVALUATED', 'GRADED', 'DISQUALIFIED', 'FORCE_SUBMITTED'].includes(c?.status);
  const isExamConcluded = isSlotConcluded || isCandidateConcluded;
  const live = slotStatus === 'LAUNCHED' && c?.status === 'ACTIVE' && !isExamConcluded;

  const run = async (action, body, msg) => {
    if (isExamConcluded) {
      toast('Examination has concluded. Live proctoring actions are disabled.', 'warn');
      return;
    }
    setBusy(true);
    try {
      await facultyApi.cand(slot.id, roll, action, body);
      toast(msg || `${action} done`, 'success');
      setDialog(null);
      setText('');
      await load();
      if (onChanged) onChanged();
    } catch (e) {
      toast(e.message, 'error', 7000);
    } finally {
      setBusy(false);
    }
  };
  const evaluate = async () => {
    setBusy(true);
    try {
      const r = await facultyApi.evaluate(slot.id, roll);
      setEvalRes(r);
      setTab(slot?.exam_type === 'MCQ' ? 'mcq' : 'eval');
      toast(`Score ${r.score}/${r.max_score}`, 'success');
      await load();
      if (onChanged) onChanged();
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setBusy(false);
    }
  };
  const agent = presence.agent_info || {};
  const isAnomalyEvent = (t) => t.severity !== 'INFO' || (t.points && t.points > 0);
  const summary = useMemo(() => {
    const by = {};
    telemetry.filter(isAnomalyEvent).forEach((t) => { by[t.event_type] = (by[t.event_type] || 0) + 1; });
    return Object.entries(by).sort((a, b) => b[1] - a[1]);
  }, [telemetry]);

  const submitWarn = async () => {
    if (!text.trim()) return;
    setBusy(true);
    try {
      await facultyApi.candWarn(slot.id, roll, text.trim(), announceAudio);
      toast(`Warning dispatched to ${roll}`, 'success');
      setDialog(null);
      setText('');
      setAnnounceAudio(false);
      await load();
      await loadTelemetry();
      if (onChanged) onChanged();
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setBusy(false);
    }
  };

  const submitIncident = async () => {
    if (!incidentRemarks.trim()) return;
    setBusy(true);
    try {
      await facultyApi.candIncident(slot.id, roll, incidentRemarks.trim(), incidentSeverity, incidentCategory);
      toast(`Official incident logged for ${roll}`, 'success');
      setDialog(null);
      setIncidentRemarks('');
      await load();
      await loadTelemetry();
      if (onChanged) onChanged();
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Drawer
      title={
        <span className="f-drawer-title">
          <span className={`dot ${presence.browser_online ? 'dot-on' : 'dot-off'}`} />
          {c?.profile_pic_b64 && (
            <img
              src={c.profile_pic_b64}
              alt={c?.full_name || roll}
              style={{ width: 26, height: 26, borderRadius: '50%', objectFit: 'cover', border: '1px solid #cbd5e1', flexShrink: 0 }}
            />
          )}
          {c?.full_name || roll} <span className="mono f-muted">{roll}</span>
        </span>
      }
      subtitle={
        c ? (
          <span style={{ display: 'inline-flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
            <CandidateStatus c={c} />
            <SetBadge set={c.assigned_set} />
            {c.status === 'ACTIVE' && presence?.browser_online && presence?.focus === false ? (
              <span className="focus-pill lost" style={{ background: '#fee2e2', color: '#b91c1c', border: '1px solid #f87171', padding: '2px 8px', borderRadius: '4px', fontSize: '.75rem', fontWeight: 700 }}>
                <AlertTriangle size={12} /> Focus Lost
              </span>
            ) : c.status === 'ACTIVE' && presence?.browser_online ? (
              <span className="focus-pill ok" style={{ background: '#ecfdf5', color: '#047857', border: '1px solid #a7f3d0', padding: '2px 8px', borderRadius: '4px', fontSize: '.75rem', fontWeight: 700 }}>
                In Focus
              </span>
            ) : null}
            {current?.file_path && (
              <span style={{ background: '#1e293b', color: '#38bdf8', border: '1px solid #334155', padding: '2px 8px', borderRadius: '4px', fontSize: '.75rem', fontFamily: 'monospace', maxWidth: '100%', overflowWrap: 'anywhere' }}>
                Question/File: {current.file_path}
              </span>
            )}
            <DrawerClock
              timing={timing}
              isExamConcluded={isExamConcluded}
              isCandidateConcluded={isCandidateConcluded}
              isPaused={c?.is_paused}
              fetchedAt={fetchedAt}
            />
            {(() => {
              const totalAnom = Number(c.total_violations ?? telemetry.filter(isAnomalyEvent).length ?? 0);
              const activePts = Number(c.violation_points ?? 0);
              return (
                <span style={{ color: totalAnom > 0 ? '#ea580c' : '#64748b', fontWeight: 600 }}>
                  <AlertTriangle size={12} /> {totalAnom} {totalAnom === 1 ? 'anomaly' : 'anomalies'}
                  {activePts > 0 ? ` (${activePts} active strike pts)` : totalAnom > 0 ? ' (0 active pts - unlocked)' : ' (0 pts)'}
                </span>
              );
            })()}
            <span style={{ color: presence.agent_online ? '#059669' : '#dc2626', display: 'inline-flex', alignItems: 'center', gap: 3 }}>
              {presence.agent_online ? <ShieldCheck size={13} /> : <ShieldOff size={13} />}
              {presence.agent_online ? 'Agent Heartbeat OK' : 'Agent Offline'}
            </span>
          </span>
        ) : 'Loading…'
      }
      onClose={onClose}
      width={1060}
      actions={
        c && (
          <div className="f-btn-row">
            {/* Direct proctoring actions */}
            <button
              className={`f-btn sm f-btn-warning ${isExamConcluded ? 'banned' : ''}`}
              disabled={busy || isExamConcluded}
              onClick={isExamConcluded ? undefined : () => { setText('Warning: Please keep your eyes focused on your screen and avoid suspicious gestures.'); setAnnounceAudio(false); setDialog('warn'); }}
              style={isExamConcluded ? { cursor: 'not-allowed', opacity: 0.55 } : {}}
              title={isExamConcluded ? "Warning alert disabled: Examination has concluded" : "Send high-priority warning modal directly to student screen"}
            >
              <AlertTriangle size={14} /> Send Warning
            </button>

            {(() => {
              const candInExam = ['ACTIVE', 'IN_PROGRESS', 'PAUSED'].includes(c.status);
              const lockBlocked = isExamConcluded || !candInExam;
              const lockTip = isExamConcluded
                ? 'Workstation actions disabled: Examination has concluded'
                : !candInExam
                  ? 'Workstation actions disabled: Student is not currently in an active examination'
                  : (c.is_locked ? 'Unlock workstation' : 'Lock workstation');
              return c.is_locked ? (
                <button
                  className={`f-btn sm f-btn-success ${lockBlocked ? 'banned' : ''}`}
                  disabled={busy || lockBlocked}
                  onClick={lockBlocked ? undefined : () => { setText('Cleared by invigilator'); setDialog('unlock'); }}
                  style={lockBlocked ? { cursor: 'not-allowed', opacity: 0.55 } : {}}
                  title={lockTip}
                >
                  <Unlock size={14} /> Unlock Workstation
                </button>
              ) : (
                <button
                  className={`f-btn sm f-btn-danger ${lockBlocked ? 'banned' : ''}`}
                  disabled={busy || lockBlocked}
                  onClick={lockBlocked ? undefined : () => { setText('Suspicious activity / multiple anomalies detected by invigilator'); setDialog('lock'); }}
                  style={lockBlocked ? { cursor: 'not-allowed', opacity: 0.55 } : {}}
                  title={lockTip}
                >
                  <Lock size={14} /> Lock Workstation
                </button>
              );
            })()}

            {slot?.exam_type !== 'MCQ' && slot?.allow_viva_pause !== false && (c.is_paused ? (
              <button
                className={`f-btn sm f-btn-success ${isExamConcluded ? 'banned' : ''}`}
                disabled={busy || isExamConcluded}
                onClick={isExamConcluded ? undefined : () => run('resume', {}, 'Viva resumed')}
                style={isExamConcluded ? { cursor: 'not-allowed', opacity: 0.55 } : {}}
                title={isExamConcluded ? "Viva actions disabled: Examination has concluded" : "Resume viva"}
              >
                <PlayCircle size={14} /> Resume Viva
              </button>
            ) : (
              <button
                className={`f-btn sm ${isExamConcluded ? 'banned' : ''}`}
                disabled={busy || isExamConcluded}
                onClick={isExamConcluded ? undefined : () => run('pause', {}, 'Paused for viva')}
                style={isExamConcluded ? { cursor: 'not-allowed', opacity: 0.55 } : {}}
                title={isExamConcluded ? "Viva pause disabled: Examination has concluded" : "Pause viva"}
              >
                <PauseCircle size={14} /> Pause Viva
              </button>
            ))}

            <button
              className={`f-btn sm f-btn-ghost-danger ${isExamConcluded ? 'banned' : ''}`}
              disabled={busy || isExamConcluded}
              onClick={isExamConcluded ? undefined : () => setDialog('force')}
              style={isExamConcluded ? { cursor: 'not-allowed', opacity: 0.55 } : {}}
              title={isExamConcluded ? "Force submit disabled: Examination has concluded and workspace is sealed" : "Force submit candidate and seal workspace"}
            >
              <Send size={14} /> Force Submit
            </button>

            <button
              className="f-btn sm"
              style={{ background: '#7c2d12', color: '#ffedd5', borderColor: '#ea580c' }}
              disabled={busy}
              onClick={() => { setIncidentRemarks(''); setIncidentSeverity('HIGH'); setIncidentCategory('UNAUTHORIZED_MATERIALS'); setDialog('incident'); }}
              title="Record official invigilator incident remarks on candidate file"
            >
              <ShieldAlert size={14} /> Log Incident
            </button>

            <button
              className={`f-btn sm ${isExamConcluded ? 'banned' : ''}`}
              disabled={busy || isExamConcluded}
              onClick={isExamConcluded ? undefined : () => { setText('10'); setDialog('extend'); }}
              style={isExamConcluded ? { cursor: 'not-allowed', opacity: 0.55 } : {}}
              title={isExamConcluded ? "Time extension disabled: Examination has concluded" : "Extend candidate exam time"}
            >
              <TimerReset size={14} /> Time
            </button>

            {slot.status === 'LAUNCHED' && (
              <button
                className={`f-btn sm ${isExamConcluded ? 'banned' : ''}`}
                disabled={busy || isExamConcluded}
                onClick={isExamConcluded ? undefined : () => { setText(''); setAnnounceAudio(false); setDialog('message'); }}
                style={isExamConcluded ? { cursor: 'not-allowed', opacity: 0.55 } : {}}
                title={isExamConcluded ? "Messaging disabled: Examination has concluded" : "Send broadcast message to candidate"}
              >
                <MessageSquare size={14} /> Message
              </button>
            )}

            {live && (
              <button
                className={`f-btn sm f-btn-warning ${isExamConcluded ? 'banned' : ''}`}
                style={{ background: '#b45309', color: '#fff', borderColor: '#d97706', ...(isExamConcluded ? { cursor: 'not-allowed', opacity: 0.55 } : {}) }}
                disabled={busy || isExamConcluded}
                onClick={isExamConcluded ? undefined : () => { setText('Hardware/laptop trouble - emergency relief'); setDialog('evacuate'); }}
                title={isExamConcluded ? "Evacuation disabled: Examination has concluded" : "Emergency relief: Release kiosk lockdown and proctor hooks so student can restart or use laptop"}
              >
                <LifeBuoy size={14} /> Evacuate Laptop
              </button>
            )}

            {slotStatus === 'LAUNCHED' && !isExamConcluded && (c?.status === 'ACTIVE' || c?.status === 'REGISTERED') && (
              <button
                className={`f-btn sm ${isExamConcluded ? 'banned' : ''}`}
                disabled={busy || isExamConcluded}
                onClick={isExamConcluded ? undefined : () => setDialog('reset')}
                style={isExamConcluded ? { cursor: 'not-allowed', opacity: 0.55 } : {}}
                title={isExamConcluded ? "Session reset disabled: Examination has concluded" : "Reset session"}
              >
                <RotateCcw size={14} /> Reset session
              </button>
            )}

            {isOwner && slot.status === 'LAUNCHED' && c.status === 'SUBMITTED' && (
              <button className="f-btn sm f-btn-ghost" disabled={busy} onClick={() => setDialog('unsubmit')} title="Allow candidate to resume writing">
                <Undo2 size={14} /> Unsubmit
              </button>
            )}

            {isOwner && c.status === 'SUBMITTED' && slot?.exam_type !== 'MCQ' && (
              <button className="f-btn sm" onClick={() => facultyApi.downloadFile(`/faculty/slots/${slot.id}/candidates/${roll}/evidence`, `${roll}_evidence.py`).catch((e) => toast(e.message, 'error'))}>
                <Download size={14} /> Evidence
              </button>
            )}

            {isOwner && c.status !== 'REGISTERED' && (
              <button className="f-btn sm" disabled={busy} onClick={evaluate}>
                <FlaskConical size={14} /> Evaluate
              </button>
            )}

            {isOwner && slot?.exam_type !== 'MCQ' && (
              <button
                className="f-btn sm f-btn-primary"
                style={{ background: '#0284c7', color: '#fff', borderColor: '#0369a1' }}
                disabled={runningCode || busy}
                onClick={() => {
                  setTab('code');
                  handleCompileRun();
                }}
                title="Compile and run student code in isolated sandbox"
              >
                {runningCode ? <Loader2 size={14} className="f-spin" /> : <Play size={14} />} Run / Compile
              </button>
            )}
          </div>
        )
      }
    >
      <div className="f-tabs small">
        {(slot?.exam_type === 'MCQ' ? [
          ['mcq', CheckCircle, 'MCQ Responses'],
          ['identity', Camera, 'Webcam / Identity'],
          ...((isOwner || canPublishTranscripts) ? [['grading', Award, 'Grading & Transcript']] : []),
          ['anomalies', ShieldAlert, `Anomalies (${telemetry.filter(isAnomalyEvent).length})`],
          ['session', Info, 'Session & device'],
        ] : [
          ['code', Code2, 'Live code'],
          ['timeline', History, 'Code timeline'],
          ['identity', Camera, 'Webcam / Identity'],
          ...((isOwner || canPublishTranscripts) ? [['grading', Award, 'Grading & Viva']] : []),
          ['anomalies', ShieldAlert, `Anomalies (${telemetry.filter(isAnomalyEvent).length})`],
          ['session', Info, 'Session & device'],
          ...(isOwner && activeEval ? [['eval', FlaskConical, 'Evaluation']] : []),
        ]).map(([k, Icon, l]) => (
          <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}><Icon size={14} /> {l}</button>
        ))}
      </div>

      {(tab === 'code' || tab === 'timeline') && (
        <div className="f-code-view">
          <div className="f-code-files">
            {files.length === 0 && <div className="f-muted" style={{ padding: 10 }}>No files yet.</div>}
            {files.map((f) => (
              <button key={f.file_path} className={file === f.file_path ? 'on' : ''} onClick={() => setFile(f.file_path)}>
                <span className="mono">{f.file_path}</span><small>{(f.file_content || '').length} ch · {fmtTime(f.updated_at)}</small>
              </button>
            ))}
            <button className="f-link" style={{ padding: 10 }} onClick={load}><RefreshCw size={13} /> refresh (live WebSocket active)</button>
          </div>
          <div className="f-code-editor">
            {tab === 'timeline' && (
              <div className="f-timeline">
                {snaps.length === 0 ? <span className="f-muted">No snapshots yet for this file (taken roughly every 90 s while typing).</span> : (
                  <>
                    <input type="range" min={0} max={snaps.length - 1} value={snapIdx} onChange={(e) => setSnapIdx(Number(e.target.value))} />
                    <span className="mono">{snapIdx + 1}/{snaps.length} · {fmtDateTime(snap?.created_at)} · {snap?.size_chars} chars</span>
                  </>
                )}
              </div>
            )}

            <div className="f-editor-run-bar">
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <span style={{ fontFamily: 'monospace', fontWeight: 600, color: '#0284c7' }}>{file || 'No file selected'}</span>
                <span style={{ fontSize: '.72rem', background: 'var(--d-panel, #e2e8f0)', color: 'var(--d-text, #334155)', padding: '1px 6px', borderRadius: 4 }}>
                  {lang(file)}
                </span>
                {info?.submission ? (
                  <span style={{ fontSize: '.72rem', background: '#ecfdf5', color: '#047857', border: '1px solid #a7f3d0', padding: '1px 6px', borderRadius: 4, fontWeight: 600 }}>
                    Sealed Submission
                  </span>
                ) : (
                  <span style={{ fontSize: '.72rem', background: '#fffbeb', color: '#b45309', border: '1px solid #fde68a', padding: '1px 6px', borderRadius: 4, fontWeight: 600 }}>
                    Live Draft
                  </span>
                )}
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                <button
                  type="button"
                  className="f-btn sm"
                  style={{
                    padding: '3px 9px',
                    fontSize: '.75rem',
                    background: (showStdinBox || (hasInteractiveInput && !customStdin.trim())) ? 'rgba(2, 132, 199, 0.15)' : 'transparent',
                    borderColor: (hasInteractiveInput && !customStdin.trim()) ? '#0284c7' : undefined,
                    color: (hasInteractiveInput && !customStdin.trim()) ? '#0284c7' : undefined,
                    fontWeight: hasInteractiveInput ? 600 : 'normal',
                  }}
                  onClick={() => setShowStdinBox(!showStdinBox)}
                  title={hasInteractiveInput ? "Program reads input (cin/scanf/input) — click to provide stdin values" : "Toggle custom stdin input"}
                >
                  <Terminal size={13} /> {showStdinBox ? 'Hide Stdin' : 'Custom Stdin'}
                  {customStdin.trim() ? (
                    <span style={{ width: 6, height: 6, borderRadius: '50%', background: '#16a34a', display: 'inline-block', marginLeft: 4 }} title="Stdin provided" />
                  ) : hasInteractiveInput ? (
                    <span style={{ fontSize: '.68rem', background: '#0284c7', color: '#fff', borderRadius: 10, padding: '0 5px', marginLeft: 4 }}>Input</span>
                  ) : null}
                </button>
                {execResult && (
                  <button
                    type="button"
                    className="f-btn sm"
                    style={{ padding: '3px 9px', fontSize: '.75rem', background: showConsole ? 'var(--d-panel, #e2e8f0)' : 'transparent' }}
                    onClick={() => setShowConsole(!showConsole)}
                    title="Toggle execution console output"
                  >
                    <Code2 size={13} /> Console
                    {execResult.success ? (
                      <span style={{ color: '#16a34a', marginLeft: 4, fontWeight: 700 }}>✓</span>
                    ) : (
                      <span style={{ color: '#dc2626', marginLeft: 4, fontWeight: 700 }}>✗</span>
                    )}
                  </button>
                )}
                {hasWebPreviewFiles && tab === 'code' && (
                  <button
                    type="button"
                    className={`f-btn sm ${showWebPreview ? 'f-btn-primary' : ''}`}
                    style={{ padding: '3px 10px', fontSize: '.75rem' }}
                    onClick={() => setShowWebPreview((v) => !v)}
                    title="Render combined HTML / CSS / JS live preview of student submission"
                  >
                    <Globe size={13} /> {showWebPreview ? 'Code View' : 'Web Preview'}
                  </button>
                )}
                {isOwner && (
                  <>
                    <button
                      type="button"
                      className={`f-btn sm ${showTerm ? 'f-btn-primary' : ''}`}
                      style={{ padding: '3px 10px', fontSize: '.75rem' }}
                      disabled={busy}
                      onClick={() => {
                        const next = !showTerm;
                        setShowTerm(next);
                        if (next) {
                          setTimeout(() => drawerTermRef.current?.run(file || files[0]?.file_path), 140);
                        }
                      }}
                      title="Open live interactive terminal to enter cin/input values step by step"
                    >
                      <Terminal size={13} /> {showTerm ? 'Hide Terminal' : 'Interactive Terminal'}
                    </button>
                    <button
                      type="button"
                      className="f-btn sm f-btn-primary"
                      style={{ padding: '3px 12px', fontSize: '.78rem', background: '#0284c7', borderColor: '#0369a1', color: '#fff', display: 'inline-flex', alignItems: 'center', gap: 5 }}
                      disabled={runningCode}
                      onClick={() => handleCompileRun()}
                      title="Run / Compile candidate code"
                    >
                      {runningCode ? <Loader2 size={13} className="f-spin" /> : <Play size={13} />}
                      {runningCode ? 'Running...' : 'Run / Compile'}
                    </button>
                  </>
                )}
              </div>
            </div>

            {showStdinBox && (
              <div style={{ padding: '8px 12px', background: 'var(--d-panel-2, #f8fafc)', borderBottom: '1px solid var(--d-border, #e2e8f0)', display: 'flex', flexDirection: 'column', gap: 6, flexShrink: 0 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '.74rem', color: '#64748b' }}>
                  <span><b>Standard Input (stdin):</b> Values passed to <code>cin</code>, <code>scanf</code>, or <code>input()</code>:</span>
                  {customStdin && (
                    <button
                      type="button"
                      style={{ background: 'none', border: 'none', color: '#0284c7', cursor: 'pointer', fontSize: '.74rem', padding: 0 }}
                      onClick={() => setCustomStdin('')}
                    >
                      Clear input
                    </button>
                  )}
                </div>
                <textarea
                  rows={2}
                  className="f-textarea"
                  style={{ fontFamily: 'monospace', fontSize: '.8rem', padding: '6px 8px', resize: 'vertical' }}
                  placeholder="Enter stdin input values (e.g. 21, or multiple lines of numbers/strings)..."
                  value={customStdin}
                  onChange={(e) => setCustomStdin(e.target.value)}
                />
                <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 6 }}>
                  {hasWebPreviewFiles && tab === 'code' && (
                  <button
                    type="button"
                    className={`f-btn sm ${showWebPreview ? 'f-btn-primary' : ''}`}
                    style={{ padding: '3px 10px', fontSize: '.75rem' }}
                    onClick={() => setShowWebPreview((v) => !v)}
                    title="Render combined HTML / CSS / JS live preview of student submission"
                  >
                    <Globe size={13} /> {showWebPreview ? 'Code View' : 'Web Preview'}
                  </button>
                )}
                {isOwner && (
                    <button
                      type="button"
                      className="f-btn sm f-btn-primary"
                      style={{ padding: '3px 10px', fontSize: '.74rem', background: '#0284c7', borderColor: '#0369a1', color: '#fff', display: 'inline-flex', alignItems: 'center', gap: 4 }}
                      disabled={runningCode}
                      onClick={() => handleCompileRun()}
                    >
                      {runningCode ? <Loader2 size={12} className="f-spin" /> : <Play size={12} />} Run with Stdin
                    </button>
                  )}
                </div>
              </div>
            )}

            <div style={{ flex: 1, minHeight: showWebPreview && hasWebPreviewFiles && tab === 'code' ? 440 : 180, display: 'flex', flexDirection: 'column', position: 'relative' }}>
              {showWebPreview && hasWebPreviewFiles && tab === 'code' ? (
                <WebviewPreview
                  htmlContent={candFilesMap[webPreviewTarget] ?? ''}
                  files={candFilesMap}
                  activeFile={webPreviewTarget}
                  onClose={() => setShowWebPreview(false)}
                  theme="light"
                  enableArtifacts={false}
                />
              ) : file && file.toLowerCase().endsWith('.pdf') ? (() => {
                const rawPdf = tab === 'timeline' ? (snap?.file_content ?? '') : (current?.file_content ?? '');
                return <Base64PdfFrame dataUri={rawPdf} title={file} />;
              })() : file && /\.(png|jpe?g|gif|webp|ico|svg)$/i.test(file) ? (() => {
                const rawImg = tab === 'timeline' ? (snap?.file_content ?? '') : (current?.file_content ?? '');
                const safeDataImg = /^data:image\/(?:png|jpe?g|gif|webp|x-icon|vnd\.microsoft\.icon|svg\+xml)(?:;charset=[^;,]+)?(?:;base64,[A-Za-z0-9+/=\s]+|,[\w%.-]+)$/i.test(rawImg.trim());
                const imgSrc = safeDataImg
                  ? rawImg.trim()
                  : file.toLowerCase().endsWith('.svg')
                    ? `data:image/svg+xml;utf8,${encodeURIComponent(rawImg)}`
                    : '';
                return imgSrc ? (
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', height: '100%', background: '#0f172a', padding: 16 }}>
                    <img
                      src={imgSrc}
                      alt={file}
                      style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain', borderRadius: 4 }}
                    />
                  </div>
                ) : (
                  <div style={{ padding: 20, color: '#94a3b8', background: '#0f172a', height: '100%', overflow: 'auto', fontSize: '.85rem' }}>
                    Image preview unavailable (unsupported or unsafe source format).
                  </div>
                );
              })() : (
                <Editor height="100%"
                  theme="vs"
                  path={`review/${roll}/${tab}/${file || 'none'}`} language={lang(file)}
                  value={tab === 'timeline' ? (snap?.file_content ?? '') : (current?.file_content ?? '')}
                  options={{ readOnly: true, minimap: { enabled: false }, fontSize: 13, scrollBeyondLastLine: false, automaticLayout: true, wordWrap: 'on' }} />
              )}
            </div>

            {showConsole && execResult && (
              <div className="f-exec-console">
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '5px 12px', background: '#1e293b', borderBottom: '1px solid #334155', fontSize: '.75rem' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <Terminal size={13} color="#38bdf8" />
                    <span style={{ fontWeight: 600, color: '#f8fafc' }}>Execution Console</span>
                    <span style={{
                      padding: '1px 6px',
                      borderRadius: 4,
                      fontSize: '.7rem',
                      fontWeight: 700,
                      background: execResult.success ? '#064e3b' : '#7f1d1d',
                      color: execResult.success ? '#a7f3d0' : '#fecaca',
                      border: `1px solid ${execResult.success ? '#059669' : '#dc2626'}`
                    }}>
                      {execResult.success ? 'SUCCESS (Exit 0)' : (execResult.phase === 'compile' || execResult.is_compile_error) ? 'COMPILATION FAILED' : `EXIT CODE ${execResult.exit_code}`}
                    </span>
                    <span style={{ color: '#94a3b8', fontSize: '.72rem' }}>
                      Time: {execResult.duration !== undefined ? `${Number(execResult.duration).toFixed(2)}s` : '—'}
                    </span>
                    {execResult.timed_out && (
                      <span style={{ background: '#78350f', color: '#fde68a', padding: '1px 6px', borderRadius: 4, fontSize: '.7rem', fontWeight: 600 }}>
                        TIMED OUT
                      </span>
                    )}
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                    <button
                      type="button"
                      className="f-btn sm"
                      style={{ padding: '2px 8px', fontSize: '.7rem', background: '#334155', color: '#e2e8f0', borderColor: '#475569' }}
                      onClick={copyConsoleOutput}
                      title="Copy console output to clipboard"
                    >
                      {copiedStdout ? <Check size={11} color="#4ade80" /> : <Copy size={11} />} {copiedStdout ? 'Copied' : 'Copy'}
                    </button>
                    <button
                      type="button"
                      style={{ background: 'none', border: 'none', color: '#94a3b8', cursor: 'pointer', padding: 2 }}
                      onClick={() => setShowConsole(false)}
                      title="Hide console panel"
                    >
                      <X size={14} />
                    </button>
                  </div>
                </div>
                <div style={{ padding: '8px 12px', overflowY: 'auto', flex: 1, fontFamily: 'Consolas, Monaco, "Courier New", monospace', fontSize: '.8rem', lineHeight: '1.4' }}>
                  {hasInteractiveInput && !customStdin.trim() && (
                    <div style={{ marginBottom: 10, padding: '7px 10px', background: 'rgba(2, 132, 199, 0.15)', border: '1px solid rgba(2, 132, 199, 0.4)', borderRadius: 6, fontSize: '.75rem', color: '#bae6fd', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                      <span>💡 <b>Interactive Input:</b> This program reads input (<code>cin</code>/<code>scanf</code>/<code>input</code>). Because stdin was empty, uninitialized variables may print garbage. Click to provide test inputs.</span>
                      <button
                        type="button"
                        className="f-btn sm"
                        style={{ padding: '2px 8px', fontSize: '.72rem', background: '#0284c7', color: '#fff', border: 'none', whiteSpace: 'nowrap', cursor: 'pointer' }}
                        onClick={() => setShowStdinBox(true)}
                      >
                        Enter Input
                      </button>
                    </div>
                  )}
                  {execResult.stdout && (
                    <div style={{ marginBottom: execResult.stderr ? 8 : 0 }}>
                      <div style={{ color: '#38bdf8', fontSize: '.68rem', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 2 }}>Output (stdout):</div>
                      <pre style={{ margin: 0, whiteSpace: 'pre-wrap', wordBreak: 'break-all', color: '#f1f5f9' }}>{execResult.stdout}</pre>
                    </div>
                  )}
                  {execResult.stderr && (
                    <div style={{ color: '#f87171' }}>
                      <div style={{ fontSize: '.68rem', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 2, color: '#fca5a5' }}>
                        {(execResult.phase === 'compile' || execResult.is_compile_error) ? 'Compiler Diagnostics (stderr):' : 'Error Diagnostics (stderr):'}
                      </div>
                      <pre style={{ margin: 0, whiteSpace: 'pre-wrap', wordBreak: 'break-all', color: '#fca5a5' }}>{execResult.stderr}</pre>
                    </div>
                  )}
                  {!execResult.stdout && !execResult.stderr && (
                    <span style={{ color: '#64748b', fontStyle: 'italic' }}>Program finished with no stdout or stderr output.</span>
                  )}
                </div>
              </div>
            )}
            {showTerm && isOwner && (
              <div className="f-drawer-term">
                <TerminalPanel
                  ref={drawerTermRef}
                  theme="dark"
                  title="VIVA / LIVE TERMINAL"
                  entryFile={file || files[0]?.file_path}
                  wsPath="/ws/faculty/run"
                  getToken={() => tokens.faculty() || ''}
                  wsParams={() => ({ slot_id: slot.id, roll, expect_init: '1' })}
                  getInitPayload={(entry) => ({
                    entry_file: entry,
                    files: tab === 'timeline' && snap ? files.map((item) => (item.file_path === file ? { ...item, file_content: snap.file_content } : item)) : files,
                  })}
                  onRestFallback={async (term, entry) => {
                    const res = await facultyApi.candRun(slot.id, roll, entry, customStdin || '', null);
                    if (res.stdout) term.write(res.stdout);
                    if (res.stderr) term.write(`\x1b[31m${res.stderr}\x1b[0m`);
                    term.writeln(`\r\n[Exited with code ${res.exit_code}]`);
                  }}
                />
              </div>
            )}
            {isOwner && (
              <div className="f-grading-bar" style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 8, padding: '7px 12px', background: 'var(--d-panel-2, #f1f5f9)', borderTop: '1px solid var(--d-border, #e2e8f0)', color: 'var(--d-text, #0f172a)', fontSize: '.8rem', flexShrink: 0 }}>
                <Award size={15} color="#0284c7" />
                <span>Auto: <b style={{ color: '#0284c7' }}>{info?.submission?.score ?? (evalRes?.score ?? '—')}</b> / {info?.submission?.max_score ?? (evalRes?.max_score ?? '—')}</span>
                <span style={{ color: '#64748b' }}>|</span>
                <span style={{ fontWeight: 600 }}>Marks:</span>
                <input
                  type="number"
                  className="f-input sm"
                  style={{ width: 75 }}
                  placeholder="Marks"
                  value={marks}
                  onChange={(e) => setMarks(e.target.value)}
                  disabled={!info?.submission}
                  title={info?.submission ? 'Faculty marks' : 'Candidate must submit before marks can be saved'}
                />
                <input
                  type="text"
                  className="f-input sm"
                  style={{ flex: 1, minWidth: 160, background: '#ffffff', color: '#0f172a', borderColor: '#cbd5e1' }}
                  placeholder={info?.submission ? 'Viva / evaluation remarks...' : 'Candidate not submitted yet (use Force Submit or wait for completion)'}
                  value={remarks}
                  onChange={(e) => setRemarks(e.target.value)}
                  disabled={!info?.submission}
                />
                <button
                  className="f-btn sm f-btn-primary"
                  disabled={busy || !info?.submission}
                  onClick={saveMarks}
                  title="Save marks & remarks to student submission"
                >
                  <Save size={13} /> Save
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {tab === 'mcq' && (
        <CandidateMCQReview
          candidate={c}
          mcqPaper={info?.mcq_paper}
          submission={info?.submission}
          evaluation={info?.submission?.evaluation}
          slot={slot}
          timing={timing}
        />
      )}

      {tab === 'grading' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="f-card" style={{ marginBottom: 0 }}>
            <div className="f-card-head">
              <h3><Award size={18} color="#2563eb" /> Answer Script Grading & Viva Evaluation</h3>
              {info?.submission ? (
                <span className="badge badge-submitted">
                  Submitted {fmtDateTime(info.submission.submission_time || info.submission.submitted_at)}
                </span>
              ) : (
                <span className="badge badge-draft">Exam in progress / Unsealed</span>
              )}
            </div>

            <div className="f-stats compact" style={{ marginBottom: 16 }}>
              <div className="f-stat tone-blue">
                <div className="f-stat-icon"><Award size={20} /></div>
                <div>
                  <div className="f-stat-val">
                    {info?.submission?.score ?? (evalRes?.score ?? '—')}{' '}
                    <small style={{ fontSize: '.75rem', color: '#64748b' }}>
                      / {info?.submission?.max_score ?? (evalRes?.max_score ?? '—')}
                    </small>
                  </div>
                  <div className="f-stat-label">Automated Test Score</div>
                </div>
              </div>
              <div className="f-stat tone-green">
                <div className="f-stat-icon"><CheckCircle size={20} /></div>
                <div>
                  <div className="f-stat-val">{info?.submission?.faculty_marks ?? 0}</div>
                  <div className="f-stat-label">Assigned Faculty Marks</div>
                  {marks !== '' && String(info?.submission?.faculty_marks ?? 0) !== String(marks) && (
                    <div style={{ fontSize: '.72rem', color: '#b45309', marginTop: 3 }}>
                      Unsaved draft: {marks}
                    </div>
                  )}
                  {info?.submission?.graded_at && (
                    <div style={{ fontSize: '.72rem', color: '#166534', marginTop: 3 }}>
                      Graded: {fmtDateTime(info.submission.graded_at)}
                      {info.submission.graded_by ? ` by ${info.submission.graded_by}` : ''}
                    </div>
                  )}
                </div>
              </div>
              <div className="f-stat tone-slate">
                <div className="f-stat-icon"><FlaskConical size={20} /></div>
                <div>
                  <div className="f-stat-val">
                    {(() => {
                      const rawResults = info?.submission?.evaluation?.results ?? info?.submission?.test_results;
                      if (rawResults) {
                        const parsed = typeof rawResults === 'string' ? (() => { try { return JSON.parse(rawResults || '[]'); } catch { return []; } })() : rawResults;
                        if (Array.isArray(parsed)) return parsed.filter((x) => x.passed).length;
                      }
                      return evalRes?.results?.filter((x) => x.passed).length ?? '—';
                    })()}
                  </div>
                  <div className="f-stat-label">Passed Test Cases</div>
                </div>
              </div>
            </div>

            {isOwner && slot?.exam_type !== 'MCQ' && (
              <div style={{ border: '1px solid var(--d-border, #e2e8f0)', borderRadius: 8, padding: '14px 16px', background: 'var(--d-panel-2, #f8fafc)', display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16, flexWrap: 'wrap', gap: 12 }}>
                <div style={{ minWidth: 0, flex: '1 1 260px' }}>
                  <div style={{ fontWeight: 600, fontSize: '.9rem', display: 'flex', alignItems: 'center', gap: 6, color: 'var(--d-text, #0f172a)' }}>
                    <Play size={16} color="#0284c7" /> Run & Verify Code Execution
                  </div>
                  <div style={{ fontSize: '.8rem', color: '#64748b', marginTop: 3, overflowWrap: 'anywhere' }}>
                    Execute candidate's {info?.submission ? 'submitted sealed code' : 'current draft code'} ({file || files[0]?.file_path || 'main'}) in the isolated sandbox before finalizing viva marks.
                  </div>
                </div>
                <button
                  type="button"
                  className="f-btn f-btn-primary"
                  style={{ background: '#0284c7', borderColor: '#0369a1' }}
                  disabled={runningCode}
                  onClick={() => {
                    setTab('code');
                    handleCompileRun();
                  }}
                  title="Switch to code view and compile/run this submission"
                >
                  {runningCode ? <Loader2 size={14} className="f-spin" /> : <Play size={14} />} Switch to Code & Run
                </button>
              </div>
            )}

            {!info?.submission && slot?.status !== 'COMPLETED' && (
              <div className="f-alert" style={{ marginBottom: 16 }}>
                Candidate has not submitted their final workspace yet. Live draft code is viewable in the "Live code" tab. To seal and evaluate now, click "Force submit" above or evaluate test cases.
              </div>
            )}

            <div className="f-grading-two-col" style={{ display: 'grid', gridTemplateColumns: '160px 1fr', gap: 14, alignItems: 'flex-start', marginTop: 10 }}>
              <label className="f-field">
                <span>Faculty Marks</span>
                <input
                  type="number"
                  className="f-input"
                  value={marks}
                  onFocus={(e) => { if (String(e.target.value) === '0') e.target.select(); }}
                  onChange={(e) => {
                    let nextVal = e.target.value;
                    if (String(marks) === '0' && /^0\d/.test(nextVal)) {
                      nextVal = nextVal.replace(/^0+/, '') || '0';
                    }
                    setMarks(nextVal);
                  }}
                  placeholder="0"
                  style={{ fontSize: '1rem', fontWeight: 700 }}
                  disabled={!isOwner || (!info?.submission && slot?.status !== 'COMPLETED')}
                />
                <small>Numeric marks (out of total)</small>
              </label>
              <label className="f-field">
                <span>Viva Feedback & Remarks</span>
                <textarea
                  className="f-textarea"
                  rows={3}
                  value={remarks}
                  onChange={(e) => setRemarks(e.target.value)}
                  placeholder="Enter comprehensive viva feedback, code structure evaluation, algorithmic reasoning comments..."
                  disabled={!isOwner || (!info?.submission && slot?.status !== 'COMPLETED')}
                />
                <small>Visible in final faculty reports and student transcripts</small>
              </label>
            </div>

            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 12, flexWrap: 'wrap', gap: 10 }}>
              <div style={{ fontSize: '.8rem', color: '#64748b' }}>
                {info?.submission?.graded_at ? (
                  <span>
                    Recorded in database: <strong style={{ color: 'var(--d-text, #0f172a)' }}>{fmtDateTime(info.submission.graded_at)}</strong>
                    {info?.submission?.graded_by && <> by <strong style={{ color: 'var(--d-text, #0f172a)' }}>{info.submission.graded_by}</strong></>}
                  </span>
                ) : (
                  <span>Marks not yet recorded in database.</span>
                )}
              </div>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                {canPublishTranscripts && slot?.status === 'COMPLETED' && (
                  <button
                    type="button"
                    className={`f-btn ${(c?.transcript_published || slot?.results_published) ? '' : 'f-btn-primary'}`}
                    disabled={trBusy}
                    onClick={async () => {
                      const nextTr = !(c?.transcript_published || slot?.results_published);
                      setTrBusy(true);
                      try {
                        await facultyApi.publishCandidateTranscript(slot.id, roll, nextTr);
                        toast(nextTr ? `Transcript published for ${roll}.` : `Transcript unpublished for ${roll}.`, nextTr ? 'success' : 'info');
                        await load();
                        if (onChanged) onChanged();
                      } catch (e) {
                        toast(e.message, 'error');
                      } finally {
                        setTrBusy(false);
                      }
                    }}
                  >
                    {(c?.transcript_published || slot?.results_published) ? 'Unpublish Student Transcript' : 'Publish Student Transcript'}
                  </button>
                )}
                {hasWebPreviewFiles && tab === 'code' && (
                  <button
                    type="button"
                    className={`f-btn sm ${showWebPreview ? 'f-btn-primary' : ''}`}
                    style={{ padding: '3px 10px', fontSize: '.75rem' }}
                    onClick={() => setShowWebPreview((v) => !v)}
                    title="Render combined HTML / CSS / JS live preview of student submission"
                  >
                    <Globe size={13} /> {showWebPreview ? 'Code View' : 'Web Preview'}
                  </button>
                )}
                {isOwner && (
                  <button className="f-btn f-btn-primary" disabled={busy || (!info?.submission && slot?.status !== 'COMPLETED')} onClick={saveMarks}>
                    <Save size={15} /> Save Final Marks & Remarks
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {tab === 'identity' && (
        <div style={{ padding: '16px 8px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
            <div>
              <h3 style={{ margin: '0 0 4px', fontSize: '1.05rem', fontWeight: 600 }}>Webcam Identity Verification</h3>
              <p className="f-muted" style={{ margin: 0, fontSize: '.85rem' }}>
                Real-time photo monitoring. Permanent baseline registration photo is kept on the left; right photo refreshes automatically every 60 seconds.
              </p>
            </div>
            <button className="f-btn sm" onClick={() => setSnapTime(Date.now())} title="Fetch latest live webcam frame">
              <RefreshCw size={13} /> Refresh live photo
            </button>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: 20 }}>
            {/* Permanent Baseline Snapshot */}
            <div style={{ border: '1px solid #334155', borderRadius: 8, padding: 14, background: '#1e293b' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
                <span style={{ fontWeight: 600, fontSize: '.9rem', color: '#93c5fd' }}>Baseline Snapshot (Exam Start)</span>
                <span className="f-tag" style={{ background: '#1e3a8a', color: '#bfdbfe' }}>Permanent Reference</span>
              </div>
              <div
                onClick={() => !snapErrors[`first-${roll}`] && setZoomSnap({ kind: 'first', label: 'Baseline Snapshot (Exam Start)', path: facultyApi.candSnapshotUrl(slot.id, roll, 'first', roll) })}
                title="Click to inspect full-size photo"
                style={{ width: '100%', height: 260, background: '#0f172a', borderRadius: 6, overflow: 'hidden', display: 'flex', alignItems: 'center', justifyContent: 'center', cursor: 'zoom-in' }}
              >
                {snapErrors[`first-${roll}`] ? (
                  <div className="snap-fallback-first f-muted" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 8, padding: 16, textAlign: 'center' }}>
                    <Camera size={34} style={{ opacity: 0.6 }} />
                    <span style={{ fontSize: '.85rem' }}>Baseline snapshot not recorded yet.<br />Appears once candidate opens exam IDE.</span>
                  </div>
                ) : (
                  <AuthImage
                    key={`first-${roll}`}
                    path={facultyApi.candSnapshotUrl(slot.id, roll, 'first', roll)}
                    alt={`Baseline snapshot for ${roll}`}
                    style={{ width: '100%', height: '100%', objectFit: 'contain' }}
                    onError={() => setSnapErrors((prev) => ({ ...prev, [`first-${roll}`]: true }))}
                  />
                )}
              </div>
              <div style={{ marginTop: 10, fontSize: '.8rem', color: '#94a3b8' }}>
                Candidate: <b style={{ color: '#f8fafc' }}>{c?.full_name || roll}</b> ({roll})
              </div>
            </div>

            {/* Live Real-time Snapshot */}
            <div style={{ border: '1px solid #334155', borderRadius: 8, padding: 14, background: '#1e293b' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontWeight: 600, fontSize: '.9rem', color: '#86efac' }}>
                  <span className="dot dot-on" style={{ background: '#22c55e' }} />
                  Live Snapshot (Real-Time)
                </span>
                <span className="f-tag" style={{ background: '#064e3b', color: '#a7f3d0' }}>Updated Every 60s</span>
              </div>
              <div
                onClick={() => !snapErrors[`latest-${roll}-${snapTime}`] && setZoomSnap({ kind: 'latest', label: 'Live Snapshot (Real-Time)', path: facultyApi.candSnapshotUrl(slot.id, roll, 'latest', snapTime) })}
                title="Click to inspect full-size photo"
                style={{ width: '100%', height: 260, background: '#0f172a', borderRadius: 6, overflow: 'hidden', display: 'flex', alignItems: 'center', justifyContent: 'center', cursor: 'zoom-in' }}
              >
                {snapErrors[`latest-${roll}-${snapTime}`] ? (
                  <div className="snap-fallback-latest f-muted" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 8, padding: 16, textAlign: 'center' }}>
                    <Camera size={34} style={{ opacity: 0.6 }} />
                    <span style={{ fontSize: '.85rem' }}>Waiting for student webcam stream...<br />Frame uploads automatically.</span>
                  </div>
                ) : (
                  <AuthImage
                    key={`latest-${roll}`}
                    path={facultyApi.candSnapshotUrl(slot.id, roll, 'latest', snapTime)}
                    alt={`Live snapshot for ${roll}`}
                    style={{ width: '100%', height: '100%', objectFit: 'contain' }}
                    onError={() => setSnapErrors((prev) => ({ ...prev, [`latest-${roll}-${snapTime}`]: true }))}
                  />
                )}
              </div>
              <div style={{ marginTop: 10, display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '.8rem', color: '#94a3b8' }}>
                <span>Stream: <b style={{ color: presence.browser_online ? '#4ade80' : '#f87171' }}>{presence.browser_online ? 'Active' : 'Browser Offline'}</b></span>
                <span>Refreshed: {fmtTime(new Date(snapTime).toISOString())}</span>
              </div>
            </div>
          </div>
          {zoomSnap && (
            <Modal title={`${zoomSnap.label} — ${c?.full_name || roll} (${roll})`} onClose={() => setZoomSnap(null)} width={720}>
              <div style={{ background: '#0f172a', borderRadius: 8, padding: 12, display: 'flex', justifyContent: 'center' }}>
                <AuthImage path={zoomSnap.path} alt={zoomSnap.label} style={{ maxWidth: '100%', maxHeight: '70vh', objectFit: 'contain', borderRadius: 6 }} />
              </div>
            </Modal>
          )}
        </div>
      )}

      {tab === 'anomalies' && (
        <div>
          {summary.length > 0 && <div className="f-chips" style={{ marginBottom: 10 }}>{summary.map(([k, n]) => <span key={k} className="f-chip on">{k} × {n}</span>)}</div>}
          <AnomalyTable rows={telemetry} live={false} compact={false} />
        </div>
      )}

      {tab === 'session' && c && (
        <div className="f-kv-grid">
          <div><span>Status</span><b><CandidateStatus c={c} /></b></div>
          <div><span>Started</span><b>{fmtDateTime(c.start_time)}</b></div>
          <div><span>Finished</span><b>{fmtDateTime(c.end_time)}</b></div>
          <div><span>Time used / total</span><b>{timing ? `${fmtClock(timing.elapsed_seconds)} / ${fmtClock(timing.total_seconds)}` : '—'}</b></div>
          <div><span>Extra time</span><b>{c.extra_mins} min</b></div>
          <div><span>Viva pauses</span><b>{fmtClock(timing?.paused_seconds || 0)}</b></div>
          <div><span>Browser</span><b>{presence.browser_online ? 'connected' : 'disconnected'}</b></div>
          <div><span>Last activity</span><b>{fmtDateTime(c.last_seen_at)}</b></div>
          <div><span>Client IP</span><b className="mono">{c.last_ip || '—'}</b></div>
          <div><span>Hardware MAC</span><b className="mono">{c.mac_address || agent.mac_address || '—'}</b></div>
          {Array.isArray(agent.mac_history) && agent.mac_history.length > 1 && (
            <div className="wide">
              <span>Device MAC History ({agent.mac_history.length} devices)</span>
              <b className="mono warn">{agent.mac_history.map((m) => m.mac).join(' → ')}</b>
            </div>
          )}
          <div><span>Logins</span><b>{c.login_count}</b></div>
          <div><span>Keystrokes</span><b>{c.keystrokes}</b></div>
          <div><span>Lifetime Anomalies</span><b>{c.total_violations ?? telemetry.filter(isAnomalyEvent).length} recorded</b></div>
          <div><span>Active Strike Points</span><b>{c.violation_points} / {slot.max_violations}{c.violation_points === 0 && ((c.total_violations || 0) > 0 || telemetry.filter(isAnomalyEvent).length > 0) ? ' (unlocked by invigilator)' : ''}</b></div>
          <div>
            <span>Malpractice Risk</span>
            <b style={{ color: (c.risk_score >= 80 ? '#ef4444' : c.risk_score >= 55 ? '#f97316' : c.risk_score >= 25 ? '#eab308' : '#22c55e') }}>
              {c.risk_score ?? 0} / 100 ({c.risk_level ?? 'LOW'})
            </b>
          </div>
          <div className="wide"><span>User agent</span><b className="mono small">{c.last_user_agent || '—'}</b></div>
          <div><span>Security agent</span><b>{presence.agent_online ? 'online' : 'offline'}</b></div>
          <div><span>Agent host</span><b>{agent.hostname || '—'}</b></div>
          <div><span>Monitors</span><b>{agent.monitors ?? '—'}</b></div>
          <div><span>Remote session</span><b>{agent.remote_session === undefined ? '—' : String(agent.remote_session)}</b></div>
          <div><span>Foreground app</span><b className="mono">{agent.foreground || '—'}</b></div>
          <div><span>VM check</span><b>{agent.vm || 'none detected'}</b></div>
          <div className="wide"><span>Lock reason</span><b>{c.lock_reason || '—'}</b></div>
        </div>
      )}

      {tab === 'eval' && activeEval && (
        <div>
          <div className="f-score">Auto score: <b>{activeEval.score}</b> / {activeEval.max_score}</div>
          {(activeEval.results || []).map((r) => (
            <div key={r.id} className={`f-test ${r.passed ? 'pass' : 'fail'}`}>
              <div className="f-test-head"><b>{r.name}</b>{r.hidden && <span className="f-tag">hidden</span>}<span>{r.passed ? 'PASS' : 'FAIL'} · {r.marks} mk · exit {r.exit_code}</span></div>
              <div className="f-test-io"><div><small>Input</small><pre>{r.stdin}</pre></div><div><small>Expected</small><pre>{r.expected_output}</pre></div><div><small>Actual</small><pre>{r.actual_output}{r.stderr ? `\n${r.stderr}` : ''}</pre></div></div>
            </div>
          ))}
        </div>
      )}

      {dialog === 'warn' && (
        <Modal
          title={`Send Official Warning to ${roll}`}
          subtitle="Appears on the candidate's screen. Delivery mode: Text Only (default) or Text + Voice."
          onClose={() => { setDialog(null); setAnnounceAudio(false); }}
          width={520}
          footer={
            <>
              <button
                type="button"
                className={`f-btn ${announceAudio ? 'f-btn-primary' : ''}`}
                onClick={() => setAnnounceAudio((v) => !v)}
                aria-pressed={announceAudio}
                title={announceAudio ? 'Text + Voice: Visual warning + voice announcement on Windows & Mac student screens' : 'Text Only (default): Visual warning only, no voice'}
              >
                {announceAudio ? <Volume2 size={15} /> : <VolumeX size={15} />}
                <span>{announceAudio ? 'Text + Voice' : 'Text Only'}</span>
              </button>
              <button className="f-btn" onClick={() => { setDialog(null); setAnnounceAudio(false); }}>Cancel</button>
              <button className="f-btn f-btn-primary" disabled={busy || !text.trim()} onClick={submitWarn}>
                <Send size={14} /> Send Official Warning
              </button>
            </>
          }
        >
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <label style={{ fontSize: '.85rem', fontWeight: 600 }}>Candidate: {c?.full_name} ({roll})</label>
            <textarea
              className="f-textarea"
              rows={4}
              autoFocus
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="e.g. Warning: Keep your face visible to the webcam and remain focused on your code."
            />
          </div>
        </Modal>
      )}
      {dialog === 'unlock' && (
        <Modal
          title={`Unlock Workstation for ${roll}?`}
          subtitle="Restores the student's screen and allows them to resume their examination immediately."
          onClose={() => setDialog(null)}
          width={480}
          footer={
            <>
              <button className="f-btn" onClick={() => setDialog(null)}>Cancel</button>
              <button className="f-btn f-btn-success" disabled={busy} onClick={() => run('unlock', { reason: text }, 'Workstation unlocked')}>
                <Unlock size={14} /> Unlock Workstation
              </button>
            </>
          }
        >
          <label className="f-field">
            <span>Unlock Note / Reason</span>
            <input className="f-input" autoFocus value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. Cleared by invigilator" />
          </label>
        </Modal>
      )}
      {dialog === 'incident' && (
        <Modal
          title={`Log Official Incident Report on ${roll}`}
          subtitle="Records official proctor incident observations into the candidate's permanent examination file."
          onClose={() => setDialog(null)}
          width={540}
          footer={
            <>
              <button className="f-btn" onClick={() => setDialog(null)}>Cancel</button>
              <button className="f-btn f-btn-danger" disabled={busy || !incidentRemarks.trim()} onClick={submitIncident}>
                <ShieldAlert size={14} /> Record Incident Report
              </button>
            </>
          }
        >
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <label className="f-field">
              <span>Incident Category</span>
              <select value={incidentCategory} onChange={(e) => setIncidentCategory(e.target.value)}>
                <option value="UNAUTHORIZED_MATERIALS">Unauthorized Materials / Notes</option>
                <option value="COMMUNICATION_TALKING">Communication / Talking to Peer</option>
                <option value="IMPERSONATION_SUBSTITUTE">Impersonation / Substitute Candidate</option>
                <option value="UNAUTHORIZED_DEVICE">Unauthorized Device / Phone / Smartwatch</option>
                <option value="LEAVING_SEAT">Leaving Seat / Camera Obstruction</option>
                <option value="SCREEN_TAMPERING">Screen Tampering / VM / Second Display</option>
                <option value="GENERAL_MISCONDUCT">General Misconduct / Rule Violation</option>
              </select>
            </label>

            <label className="f-field">
              <span>Severity Level</span>
              <select value={incidentSeverity} onChange={(e) => setIncidentSeverity(e.target.value)}>
                <option value="CRITICAL">CRITICAL (Immediate Disqualification / Exam Nullification)</option>
                <option value="HIGH">HIGH (Serious Breach / Disciplinary Referral)</option>
                <option value="MEDIUM">MEDIUM (Moderate Anomaly / Suspicious Conduct)</option>
                <option value="LOW">LOW (Minor Advisory Observation)</option>
              </select>
            </label>

            <label className="f-field">
              <span>Official Invigilator Remarks *</span>
              <textarea
                className="f-textarea"
                rows={4}
                required
                value={incidentRemarks}
                onChange={(e) => setIncidentRemarks(e.target.value)}
                placeholder="Provide objective facts: time observed, actions taken, confiscated items, physical desk location, etc."
              />
            </label>
          </div>
        </Modal>
      )}
      {dialog === 'lock' && (
        <Modal title={`Lock ${roll}`} subtitle="The student's screen is blocked instantly; their work is preserved." onClose={() => setDialog(null)} closeDisabled={busy} width={480}
          footer={<><button className="f-btn" disabled={busy} onClick={() => setDialog(null)}>Cancel</button><button className="f-btn f-btn-danger" disabled={busy} onClick={() => run('lock', { reason: text }, 'Workstation locked')}>Lock now</button></>}>
          <label className="f-field"><span>Reason (shown to the student)</span><input className="f-input" value={text} onChange={(e) => setText(e.target.value)} /></label>
        </Modal>
      )}
      {dialog === 'extend' && (
        <Modal title={`Change time for ${roll}`} subtitle="Positive adds minutes, negative removes." onClose={() => setDialog(null)} closeDisabled={busy} width={420}
          footer={<><button className="f-btn" disabled={busy} onClick={() => setDialog(null)}>Cancel</button><button className="f-btn f-btn-primary" disabled={busy} onClick={() => { const mins = Number(text); if (!Number.isFinite(mins) || mins === 0) { toast('Enter a non-zero number of minutes.', 'error'); return; } run('extend', { minutes: mins }, `Time changed by ${mins} min`); }}>Apply</button></>}>
          <div className="f-inline"><input className="f-input" type="number" value={text} onChange={(e) => setText(e.target.value)} style={{ width: 120 }} /> minutes</div>
        </Modal>
      )}
      {dialog === 'message' && (
        <Modal
          title={`Message ${roll}`}
          subtitle="Appears on the candidate's screen. Delivery mode: Text Only (default) or Text + Voice."
          onClose={() => { setDialog(null); setAnnounceAudio(false); }}
          closeDisabled={busy}
          width={480}
          footer={
            <>
              <button
                type="button"
                className={`f-btn ${announceAudio ? 'f-btn-primary' : ''}`}
                onClick={() => setAnnounceAudio((v) => !v)}
                aria-pressed={announceAudio}
                title={announceAudio ? 'Text + Voice: Visual message + voice announcement on Windows & Mac student screens' : 'Text Only (default): Visual message only, no voice'}
              >
                {announceAudio ? <Volume2 size={15} /> : <VolumeX size={15} />}
                <span>{announceAudio ? 'Text + Voice' : 'Text Only'}</span>
              </button>
              <button className="f-btn" disabled={busy} onClick={() => { setDialog(null); setAnnounceAudio(false); }}>Cancel</button>
              <button className="f-btn f-btn-primary" disabled={busy || !text.trim()} onClick={() => { const play = announceAudio; setAnnounceAudio(false); run('message', { message: text, announce_audio: play }, 'Message delivered'); }}>Send</button>
            </>
          }
        >
          <textarea className="f-textarea" rows={4} autoFocus value={text} onChange={(e) => setText(e.target.value)} />
        </Modal>
      )}
      {dialog === 'reset' && (
        <Modal title={`Reset session for ${roll}?`} subtitle="Use when a student must move to another workstation. Their current browser is signed out; work and timer are kept." onClose={() => setDialog(null)} closeDisabled={busy} width={500}
          footer={<><button className="f-btn" disabled={busy} onClick={() => setDialog(null)}>Cancel</button><button className="f-btn f-btn-primary" disabled={busy} onClick={() => run('reset-session', {}, 'Session reset')}>Reset session</button></>} />
      )}
      {dialog === 'evacuate' && (
        <Modal
          title={`Emergency Evacuate / Release Laptop for ${roll}?`}
          subtitle="Instantly releases all client proctor hooks, unblanks monitors, restores system policies, and closes the kiosk on the student's laptop. All candidate code is safely preserved on the server so the student can restart their laptop or switch to a backup computer."
          onClose={() => setDialog(null)}
          closeDisabled={busy}
          width={520}
          footer={
            <>
              <button className="f-btn" disabled={busy} onClick={() => setDialog(null)}>Cancel</button>
              <button className="f-btn f-btn-danger" disabled={busy} onClick={() => run('evacuate', { reason: text }, 'Workstation evacuated and released')}>
                Release Laptop Now
              </button>
            </>
          }
        >
          <label className="f-field">
            <span>Reason for emergency relief</span>
            <input className="f-input" value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. Laptop froze, battery dying, network failure" />
          </label>
        </Modal>
      )}
      {dialog === 'force' && (
        <Modal title={`Force-submit ${roll}?`} subtitle="Seals the latest saved workspace immediately and ends the candidate's exam." onClose={() => setDialog(null)} closeDisabled={busy} width={500}
          footer={<><button className="f-btn" disabled={busy} onClick={() => setDialog(null)}>Cancel</button><button className="f-btn f-btn-danger" disabled={busy} onClick={() => run('force-submit', {}, 'Submission sealed')}>Seal & submit</button></>} />
      )}
      {dialog === 'unsubmit' && (
        <Modal title={`Unsubmit ${roll}?`} subtitle="Restores candidate status to ACTIVE and grants additional time if the timer has expired, allowing them to resume writing." onClose={() => setDialog(null)} closeDisabled={busy} width={500}
          footer={<><button className="f-btn" disabled={busy} onClick={() => setDialog(null)}>Cancel</button><button className="f-btn f-btn-primary" disabled={busy} onClick={() => run('unsubmit', {}, 'Candidate unsubmitted')}>Unsubmit</button></>} />
      )}
    </Drawer>
  );
}
