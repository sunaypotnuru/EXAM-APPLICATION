import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Download, FlaskConical, FileSpreadsheet, ShieldCheck, ShieldX, Upload, Eye, Search, RotateCcw, Loader2, AlertTriangle, Award } from 'lucide-react';
import { CandidateStatus, SetBadge, Empty, Modal } from '../../common';
import { useAsync, useToast, fmtDateTime } from '../../facultyUtils';
import CandidateDrawer from '../../CandidateDrawer';
import { facultyApi } from '../../../../services/api';
import { useLiveEvent } from '../../../../hooks/useFacultySocket';

export default function ResultsTab({ slot, editor, user, onSlotUpdated }) {
  const isRestricted = user?.role === 'INVIGILATOR' || !editor;
  const toast = useToast();
  const { data, loading, error, reload } = useAsync(() => (isRestricted ? Promise.resolve({ candidates: [] }) : facultyApi.candidates(slot.id)), [slot.id, isRestricted]);
  const subs = useAsync(() => (isRestricted ? Promise.resolve({ submissions: [] }) : facultyApi.submissions(slot.id)), [slot.id, isRestricted]);
  const defaultTab = slot?.exam_type === 'MCQ' ? 'mcq' : 'code';
  const [busy, setBusy] = useState(false);
  const [savingRoll, setSavingRoll] = useState(null);
  const [exporting, setExporting] = useState(false);
  const [open, setOpen] = useState(null);
  const [openTab, setOpenTab] = useState(defaultTab);
  const [marks, setMarks] = useState({});
  const [verify, setVerify] = useState(null);
  const [q, setQ] = useState('');
  const [evaluatingRoll, setEvaluatingRoll] = useState(null);
  const [publishing, setPublishing] = useState(false);
  const fileRef = useRef(null);
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  const subMap = useMemo(() => Object.fromEntries((subs.data?.submissions || []).map((s) => [s.roll_number, s])), [subs.data]);
  const rows = (data?.candidates || []).filter((c) => !q || `${c.roll_number} ${c.full_name}`.toLowerCase().includes(q.toLowerCase()));
  const submitted = rows.filter((c) => c.status === 'SUBMITTED').length;

  useLiveEvent((m) => {
    if (isRestricted) return;
    if (m.event === 'directory_changed') {
      reload();
      subs.reload();
      return;
    }
    if (m.slot_id !== slot.id) return;
    if (['submission', 'submission_removed', 'evaluation', 'candidate_changed', 'slot_changed'].includes(m.event)) {
      reload();
      subs.reload();
    } else if (m.event === 'evaluate_progress') {
      toast(`Evaluation in progress: ${m.done}/${m.total}`, 'info', 2000);
    } else if (m.event === 'evaluate_completed') {
      toast('Evaluation complete for all submissions.', 'success');
      reload();
      subs.reload();
    }
  }, [slot.id, isRestricted]);

  if (isRestricted) {
    return (
      <div className="f-alert" style={{ margin: '20px 0' }}>
        Access Restricted: Evaluation and grading are reserved for Faculty.
      </div>
    );
  }

  const regradeSingle = async (roll) => {
    setEvaluatingRoll(roll);
    try {
      const r = await facultyApi.evaluate(slot.id, roll, true);
      toast(`Re-graded ${roll}: score ${r.score}/${r.max_score}`, 'success');
      reload();
      subs.reload();
    } catch (err) {
      toast(`Evaluation failed: ${err.message}`, 'error');
    } finally {
      setEvaluatingRoll(null);
    }
  };

  const evaluateAll = async () => {
    setBusy(true);
    try {
      const r = await facultyApi.evaluateAll(slot.id, true, true);
      if (!mountedRef.current) return;
      if (r?.job_id || r?.status === 'PROCESSING') {
        const jobId = r.job_id;
        toast(`Evaluating ${r.total || submitted || ''} submission(s) in background…`, 'info', 4000);
        let finalJob = r;
        for (let i = 0; i < 120; i += 1) {
          await new Promise((res) => setTimeout(res, 1500));
          if (!mountedRef.current) return;
          finalJob = await facultyApi.evaluateJob(slot.id, jobId);
          if (!mountedRef.current) return;
          if (finalJob?.status && !['PENDING', 'PROCESSING', 'RUNNING'].includes(finalJob.status)) break;
        }
        if (!mountedRef.current) return;
        const count = finalJob?.results ? Object.keys(finalJob.results).length : (finalJob?.done ?? r.total ?? 0);
        if (finalJob?.status === 'ERROR' || finalJob?.status === 'FAILED') {
          toast(finalJob?.error || 'Batch evaluation failed.', 'error');
        } else if (finalJob?.status && ['PENDING', 'PROCESSING', 'RUNNING'].includes(finalJob.status)) {
          toast(`Evaluation still running (${finalJob.done ?? 0}/${finalJob.total ?? '?'}) — refresh in a few seconds.`, 'info', 5000);
        } else {
          toast(`Evaluated ${count} submission(s).`, 'success');
        }
      } else {
        const count = r?.results ? Object.keys(r.results).length : 0;
        toast(`Evaluated ${count} submission(s).`, 'success');
      }
      if (mountedRef.current) {
        reload();
        subs.reload();
      }
    } catch (e) {
      if (mountedRef.current) toast(e.message, 'error');
    } finally {
      if (mountedRef.current) setBusy(false);
    }
  };
  const saveMarks = async (c) => {
    if (savingRoll === c.roll_number) return;
    setSavingRoll(c.roll_number);
    const m = marks[c.roll_number];
    const rawMarks = m?.marks !== undefined ? m.marks : c.faculty_marks;
    const parsedMarks = (rawMarks === '' || rawMarks == null || isNaN(Number(rawMarks))) ? null : Number(rawMarks);
    try {
      await facultyApi.marks(slot.id, c.roll_number, parsedMarks, m?.remarks ?? subMap[c.roll_number]?.faculty_remarks ?? '');
      toast(`Marks saved for ${c.roll_number}`, 'success');
      setMarks((prev) => {
        const next = { ...prev };
        delete next[c.roll_number];
        return next;
      });
      reload();
      subs.reload();
    } catch (e) { toast(e.message, 'error'); }
    finally { if (mountedRef.current) setSavingRoll(null); }
  };
  const onVerify = async (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try { setVerify(await facultyApi.verifyEvidence(f)); } catch (ex) { toast(ex.message, 'error'); }
    e.target.value = '';
  };

  const togglePublishResults = async () => {
    if (publishing) return;
    const nextPub = !slot.results_published;
    setPublishing(true);
    try {
      const updated = await facultyApi.publishResults(slot.id, nextPub);
      toast(
        nextPub
          ? 'Marks and official transcripts published to students.'
          : 'Marks and transcripts unpublished from student portals.',
        nextPub ? 'success' : 'info'
      );
      onSlotUpdated?.(updated);
      reload();
    } catch (ex) {
      toast(ex.message, 'error');
    } finally {
      if (mountedRef.current) setPublishing(false);
    }
  };

  return (
    <div>
      <div className="f-toolbar">
        <div className="f-toolbar-left" style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <span className="f-muted">{submitted} of {rows.length} sealed</span>
          <span
            className="f-tag"
            style={{
              background: slot.results_published ? '#dcfce7' : '#f1f5f9',
              color: slot.results_published ? '#166534' : '#475569',
              fontWeight: 600,
            }}
          >
            {slot.results_published
              ? `Published${slot.results_published_at ? ` · ${fmtDateTime(slot.results_published_at)}` : ''}`
              : 'Not Published to Students'}
          </span>
        </div>
        <div className="f-toolbar-right">
          {editor && (
            <button
              className={`f-btn sm ${slot.results_published ? '' : 'f-btn-primary'}`}
              disabled={publishing || (!slot.results_published && slot.status !== 'COMPLETED')}
              onClick={togglePublishResults}
              title={
                slot.results_published
                  ? 'Hide marks and transcripts from students'
                  : slot.status !== 'COMPLETED'
                    ? 'Exam is still open or in draft — conclude the exam slot before publishing marks & transcripts'
                    : 'Release finalized marks and official transcripts to Student Portal'
              }
            >
              <Award size={14} /> {publishing ? 'Updating…' : (slot.results_published ? 'Unpublish Results' : 'Publish Marks & Transcripts')}
            </button>
          )}
          {editor && <button className="f-btn sm" onClick={evaluateAll} disabled={busy || !submitted}><FlaskConical size={14} /> {busy ? 'Evaluating…' : 'Evaluate all (incl. hidden tests)'}</button>}
          <button className="f-btn sm" onClick={() => facultyApi.downloadFile(`/faculty/slots/${slot.id}/results.csv`, `${slot.exam_lab_id}_results.csv`).catch((e) => toast(e.message, 'error'))}><Download size={14} /> CSV</button>
          <button className="f-btn sm" onClick={() => facultyApi.downloadFile(`/faculty/slots/${slot.id}/results.xlsx`, `${slot.exam_lab_id}_results.xlsx`).catch((e) => toast(e.message, 'error'))}><FileSpreadsheet size={14} /> Excel</button>
          <button className="f-btn sm" disabled={exporting} onClick={() => { if (exporting) return; setExporting(true); facultyApi.downloadArchive(slot.id, `${slot.exam_lab_id}_archive.zip`).catch((e) => toast(e.message, 'error')).finally(() => { if (mountedRef.current) setExporting(false); }); }}><Download size={14} /> {exporting ? 'Preparing ZIP…' : 'Full archive'}</button>
          <button className="f-btn sm" onClick={() => fileRef.current?.click()}><Upload size={14} /> Verify evidence file</button>
          <input ref={fileRef} type="file" accept=".py,.txt" hidden onChange={onVerify} />
          <div className="f-search"><Search size={15} /><input placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        </div>
      </div>
      {error && <div className="f-alert"><AlertTriangle size={16} />{error}</div>}
      {loading && !data ? <div className="f-center-pad"><div className="spinner" /></div> : rows.length === 0 ? <Empty text="No candidates." /> : (
        <div className="f-table-wrap">
          <table className="f-table">
            <thead><tr><th>Candidate</th><th>Set</th><th>Status</th><th>Submitted</th><th>Mode</th><th>Anomalies / Violations</th><th>Auto score</th><th>Faculty marks</th><th>Remarks</th><th>Seal</th><th /></tr></thead>
            <tbody>
              {rows.map((c) => {
                const s = subMap[c.roll_number];
                const m = marks[c.roll_number] || {};
                const totalAnom = Number(c.total_violations ?? c.total_anomalies ?? 0);
                const activePts = Number(c.violation_points ?? 0);
                return (
                  <tr key={c.roll_number}>
                    <td><b className="mono">{c.roll_number}</b><div className="f-sub">{c.full_name}</div></td>
                    <td><SetBadge set={c.assigned_set} /></td>
                    <td>{c.status === 'REGISTERED' ? <span className="badge badge-registered">ABSENT</span> : <CandidateStatus c={c} />}</td>
                    <td className="nowrap">{fmtDateTime(c.submission_time)}</td>
                    <td>{c.submit_mode ? <span className="f-tag">{c.submit_mode}</span> : '—'}</td>
                    <td>
                      <div style={{ display: 'inline-flex', flexDirection: 'column', gap: 2 }}>
                        <button
                          className="f-link"
                          style={{
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: 4,
                            fontWeight: 700,
                            color: totalAnom > 0 ? '#ea580c' : '#64748b',
                            cursor: 'pointer',
                            background: 'transparent',
                            border: 'none',
                            padding: 0,
                            textAlign: 'left'
                          }}
                          onClick={() => { setOpen(c.roll_number); setOpenTab('anomalies'); }}
                          title={`Click to inspect all ${totalAnom} recorded anomalies for ${c.roll_number}`}
                        >
                          {totalAnom > 0 && <AlertTriangle size={13} color="#ea580c" />}
                          <span><b>{totalAnom}</b> {totalAnom === 1 ? 'anomaly' : 'anomalies'}</span>
                        </button>
                        {activePts > 0 ? (
                          <span style={{ fontSize: '.7rem', color: '#dc2626', fontWeight: 600 }}>
                            {activePts} active strike pts
                          </span>
                        ) : totalAnom > 0 ? (
                          <span style={{ fontSize: '.7rem', color: '#059669', fontWeight: 500 }} title="Workstation was unlocked by invigilator; strike points reset to 0">
                            0 active (unlocked)
                          </span>
                        ) : null}
                      </div>
                    </td>
                    <td>{c.score != null ? <b>{Number(c.score)}/{Number(c.max_score)}</b> : '—'}</td>
                    <td>
                      {s ? (
                        <div>
                          <input className="f-input sm" type="number" step="0.5" value={m.marks ?? (c.faculty_marks ?? '')} onChange={(e) => setMarks({ ...marks, [c.roll_number]: { ...m, marks: e.target.value } })} style={{ width: 80 }} />
                          {(s.graded_at || c.graded_at) && (
                            <div style={{ fontSize: '.7rem', color: '#64748b', marginTop: 2 }} title={(s.graded_by || c.graded_by) ? `Graded by ${s.graded_by || c.graded_by}` : 'Graded'}>
                              {fmtDateTime(s.graded_at || c.graded_at)}
                            </div>
                          )}
                        </div>
                      ) : (c.faculty_marks != null ? (
                        <div>
                          <span>{c.faculty_marks}</span>
                          {c.graded_at && (
                            <div style={{ fontSize: '.7rem', color: '#64748b', marginTop: 2 }}>
                              {fmtDateTime(c.graded_at)}
                            </div>
                          )}
                        </div>
                      ) : '—')}
                    </td>
                    <td>{s ? <input className="f-input sm" style={{ minWidth: 150 }} value={m.remarks ?? (s.faculty_remarks || '')} onChange={(e) => setMarks({ ...marks, [c.roll_number]: { ...m, remarks: e.target.value } })} /> : (s?.faculty_remarks || '—')}</td>
                    <td className="mono f-sub" title={s?.hmac_signature}>{s?.hmac_signature ? `${s.hmac_signature.slice(0, 10)}…` : '—'}</td>
                    <td className="nowrap">
                      {s && (m.marks !== undefined || m.remarks !== undefined) && <button className="f-btn sm f-btn-primary" disabled={savingRoll === c.roll_number} onClick={() => saveMarks(c)}>{savingRoll === c.roll_number ? 'Saving…' : 'Save'}</button>}
                      {c.status !== 'REGISTERED' && (
                        <button
                          className="f-icon-btn"
                          title="Re-grade candidate submission"
                          disabled={evaluatingRoll === c.roll_number}
                          onClick={() => regradeSingle(c.roll_number)}
                        >
                          {evaluatingRoll === c.roll_number ? <Loader2 size={14} className="f-spin" /> : <RotateCcw size={14} />}
                        </button>
                      )}
                      {c.status !== 'REGISTERED' && <button className="f-icon-btn" title="Open" onClick={() => { setOpenTab(defaultTab); setOpen(c.roll_number); }}><Eye size={15} /></button>}
                      {s && slot.exam_type !== 'MCQ' && <button className="f-icon-btn" title="Download sealed evidence" onClick={() => facultyApi.downloadFile(`/faculty/slots/${slot.id}/candidates/${c.roll_number}/evidence`, `${c.roll_number}_evidence.py`).catch((e) => toast(e.message, 'error'))}><Download size={15} /></button>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {open && <CandidateDrawer slot={slot} roll={open} initialTab={openTab} onClose={() => { setOpen(null); setOpenTab(defaultTab); }} onChanged={() => { reload(); subs.reload(); }} editor={editor} user={user} />}
      {verify && (
        <Modal title={verify.valid ? 'Evidence container is authentic' : 'Evidence verification FAILED'} onClose={() => setVerify(null)} width={560}>
          {verify.valid ? (
            <div>
              <div className="f-info ok"><ShieldCheck size={16} /> HMAC-SHA256 signature matches. {verify.files} file(s) intact.</div>
              <div className="f-kv-grid">{Object.entries(verify.metadata || {}).filter(([k]) => k !== 'file_list').map(([k, v]) => <div key={k}><span>{k}</span><b>{String(v ?? '—')}</b></div>)}</div>
              <div className="f-sub" style={{ marginTop: 8 }}>Files: {(verify.metadata?.file_list || []).join(', ')}</div>
            </div>
          ) : <div className="f-alert"><ShieldX size={16} /> {verify.error}</div>}
        </Modal>
      )}
    </div>
  );
}
