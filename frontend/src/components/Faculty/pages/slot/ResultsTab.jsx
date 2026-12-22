import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Download, FlaskConical, FileSpreadsheet, ShieldCheck, ShieldX, Upload, Eye, Search, RotateCcw, Loader2, AlertTriangle, Award, FileText, Lock } from 'lucide-react';
import { CandidateStatus, SetBadge, Empty, Modal } from '../../common';
import { useAsync, useToast, fmtDateTime } from '../../facultyUtils';
import CandidateDrawer from '../../CandidateDrawer';
import { facultyApi } from '../../../../services/api';
import { useLiveEvent } from '../../../../hooks/useFacultySocket';

export default function ResultsTab({ slot, editor, isOwner: isOwnerProp, user, onSlotUpdated }) {
  const roleUp = String(user?.role || '').toUpperCase();
  const createdBy = (slot?.created_by || '').trim().toLowerCase();
  const isOwner = isOwnerProp ?? ([slot?.created_by, slot?.faculty_email].some(
    (e) => e && user?.email && e.trim().toLowerCase() === user.email.trim().toLowerCase()
  ) || (roleUp === 'SUPER_ADMIN' && (!createdBy || createdBy === 'system')));
  const isRestricted = roleUp === 'INVIGILATOR' || !editor;
  const canPublishTranscripts = ['SUPER_ADMIN', 'EXAM_DEPT'].includes(roleUp) || (roleUp === 'FACULTY' && !!user?.can_publish_transcripts);
  const canPublishMarks = ['SUPER_ADMIN', 'EXAM_DEPT'].includes(roleUp) || !!isOwner;
  const toast = useToast();
  const { data, loading, error, reload } = useAsync(() => (isRestricted ? Promise.resolve({ candidates: [] }) : facultyApi.candidates(slot.id)), [slot.id, isRestricted]);
  const subs = useAsync(() => (isRestricted ? Promise.resolve({ submissions: [] }) : facultyApi.submissions(slot.id)), [slot.id, isRestricted]);
  const defaultTab = slot?.exam_type === 'MCQ' ? 'mcq' : 'code';
  const [busy, setBusy] = useState(false);
  const [savingRoll, setSavingRoll] = useState(null);
  const [trRoll, setTrRoll] = useState(null);
  const [exporting, setExporting] = useState(false);
  const [open, setOpen] = useState(null);
  const [openTab, setOpenTab] = useState(defaultTab);
  const [marks, setMarks] = useState({});
  const [verify, setVerify] = useState(null);
  const [q, setQ] = useState('');
  const [evaluatingRoll, setEvaluatingRoll] = useState(null);
  const [publishing, setPublishing] = useState(false);
  const [publishModalOpen, setPublishModalOpen] = useState(false);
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
  const submitted = rows.filter((c) => ['SUBMITTED', 'COMPLETED', 'EVALUATED', 'GRADED', 'FORCE_SUBMITTED'].includes(c.status)).length;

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
        const resultEntries = Object.values(finalJob?.results || {});
        const count = resultEntries.length || (finalJob?.done ?? r.total ?? 0);
        const failCount = resultEntries.filter((x) => x && typeof x === 'object' && x.error).length;
        if (finalJob?.status === 'ERROR' || finalJob?.status === 'FAILED') {
          toast(finalJob?.error || 'Batch evaluation failed.', 'error');
        } else if (finalJob?.status && ['PENDING', 'PROCESSING', 'RUNNING'].includes(finalJob.status)) {
          toast(`Evaluation still running (${finalJob.done ?? 0}/${finalJob.total ?? '?'}) — refresh in a few seconds.`, 'info', 5000);
        } else if (failCount > 0) {
          toast(`Evaluated ${count - failCount}/${count} submission(s); ${failCount} failed.`, 'warning', 7000);
        } else {
          toast(`Evaluated ${count} submission(s).`, 'success');
        }
      } else {
        const resultEntries = Object.values(r?.results || {});
        const count = resultEntries.length;
        const failCount = resultEntries.filter((x) => x && typeof x === 'object' && x.error).length;
        if (failCount > 0) {
          toast(`Evaluated ${count - failCount}/${count} submission(s); ${failCount} failed.`, 'warning', 7000);
        } else {
          toast(`Evaluated ${count} submission(s).`, 'success');
        }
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

  const executePublishMode = async (mode) => {
    if (publishing) return;
    setPublishing(true);
    try {
      const nextPub = mode !== 'NONE';
      const updated = await facultyApi.publishResults(slot.id, nextPub, mode);
      const msg =
        mode === 'MARKS_AND_TRANSCRIPTS'
          ? 'Marks and official transcripts published to all students.'
          : mode === 'MARKS_ONLY'
            ? 'Summary marks published to students (transcripts withheld pending Exam Dept / Admin approval).'
            : 'Marks and transcripts unpublished from student portals.';
      toast(msg, nextPub ? 'success' : 'info');
      setPublishModalOpen(false);
      onSlotUpdated?.(updated);
      reload();
      subs.reload();
    } catch (ex) {
      toast(ex.message, 'error');
    } finally {
      if (mountedRef.current) setPublishing(false);
    }
  };

  const toggleCandidateTranscript = async (cand) => {
    if (trRoll) return;
    const isPublished = !!(cand.transcript_published || slot.results_published);
    setTrRoll(cand.roll_number);
    try {
      await facultyApi.publishCandidateTranscript(slot.id, cand.roll_number, !isPublished);
      toast(
        !isPublished
          ? `Transcript published for ${cand.roll_number}.`
          : `Transcript unpublished for ${cand.roll_number}.`,
        !isPublished ? 'success' : 'info'
      );
      reload();
      subs.reload();
    } catch (ex) {
      toast(ex.message, 'error');
    } finally {
      if (mountedRef.current) setTrRoll(null);
    }
  };

  const marksPublished = !!(slot.marks_published || slot.results_published);
  const fullTranscriptsPublished = !!slot.results_published;
  const anyCandTranscriptPublished = (data?.candidates || []).some((c) => !!c.transcript_published);
  const anyTranscriptsLive = fullTranscriptsPublished || anyCandTranscriptPublished;

  return (
    <div>
      <div className="f-toolbar">
        <div className="f-toolbar-left" style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <span className="f-muted">{submitted} of {rows.length} sealed</span>
          <span
            className="f-tag"
            style={{
              background: fullTranscriptsPublished ? '#dcfce7' : marksPublished ? '#dbeafe' : '#f1f5f9',
              color: fullTranscriptsPublished ? '#166534' : marksPublished ? '#1e40af' : '#475569',
              fontWeight: 600,
            }}
          >
            {fullTranscriptsPublished
              ? `Marks & Transcripts Published${slot.results_published_at ? ` · ${fmtDateTime(slot.results_published_at)}` : ''}`
              : marksPublished
                ? `Marks Only Published${slot.marks_published_at ? ` · ${fmtDateTime(slot.marks_published_at)}` : ''}`
                : 'Not Published to Students'}
          </span>
        </div>
        <div className="f-toolbar-right">
          {canPublishMarks && (
            <>
              {(!anyTranscriptsLive || canPublishTranscripts) && !fullTranscriptsPublished && (
                <button
                  className="f-btn sm f-btn-primary"
                  disabled={publishing || slot.status !== 'COMPLETED'}
                  onClick={() => setPublishModalOpen(true)}
                  title={
                    slot.status !== 'COMPLETED'
                      ? 'Exam is still open or in draft — conclude the exam slot before publishing marks & transcripts'
                      : 'Choose whether to publish Marks Only or Both Marks & Transcripts'
                  }
                >
                  <Award size={14} /> {publishing ? 'Updating…' : (marksPublished ? 'Update Publish Scope' : 'Publish Results')}
                </button>
              )}
              {marksPublished && (!anyTranscriptsLive || canPublishTranscripts) && (
                <button
                  className="f-btn sm"
                  disabled={publishing}
                  onClick={() => executePublishMode('NONE')}
                  title="Hide published marks and transcripts from students"
                >
                  Unpublish Results
                </button>
              )}
            </>
          )}
          {isOwner && <button className="f-btn sm" onClick={evaluateAll} disabled={busy || !submitted}><FlaskConical size={14} /> {busy ? 'Evaluating…' : 'Evaluate all (incl. hidden tests)'}</button>}
          <button className="f-btn sm" onClick={() => facultyApi.downloadFile(`/faculty/slots/${slot.id}/results.csv`, `${slot.exam_lab_id}_results.csv`).catch((e) => toast(e.message, 'error'))}><Download size={14} /> CSV</button>
          <button className="f-btn sm" onClick={() => facultyApi.downloadFile(`/faculty/slots/${slot.id}/results.xlsx`, `${slot.exam_lab_id}_results.xlsx`).catch((e) => toast(e.message, 'error'))}><FileSpreadsheet size={14} /> Excel</button>
          {isOwner && <button className="f-btn sm" disabled={exporting} onClick={() => { if (exporting) return; setExporting(true); facultyApi.downloadArchive(slot.id, `${slot.exam_lab_id}_archive.zip`).catch((e) => toast(e.message, 'error')).finally(() => { if (mountedRef.current) setExporting(false); }); }}><Download size={14} /> {exporting ? 'Preparing ZIP…' : 'Full archive'}</button>}
          <button className="f-btn sm" onClick={() => fileRef.current?.click()}><Upload size={14} /> Verify evidence file</button>
          <input ref={fileRef} type="file" accept=".py,.txt" hidden onChange={onVerify} />
          <div className="f-search"><Search size={15} /><input placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        </div>
      </div>
      {error && <div className="f-alert"><AlertTriangle size={16} />{error}</div>}
      {loading && !data ? <div className="f-center-pad"><div className="spinner" /></div> : rows.length === 0 ? <Empty text="No candidates." /> : (
        <div className="f-table-wrap">
          <table className="f-table">
            <thead><tr><th>Candidate</th><th>Set</th><th>Status</th><th>Submitted</th><th>Mode</th><th>Anomalies / Violations</th><th>Auto score</th><th>Faculty marks</th><th>Remarks</th><th>Transcript</th><th>Seal</th><th /></tr></thead>
            <tbody>
              {rows.map((c) => {
                const s = subMap[c.roll_number];
                const m = marks[c.roll_number] || {};
                const canGradeRow = isOwner && (!!s || slot.status === 'COMPLETED' || ['SUBMITTED', 'COMPLETED', 'EVALUATED', 'GRADED', 'FORCE_SUBMITTED'].includes(c.status));
                const isCandTrPub = !!(c.transcript_published || slot.results_published);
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
                      {canGradeRow ? (
                        <div>
                          <input
                            className="f-input sm"
                            type="number"
                            step="0.5"
                            value={m.marks ?? (s?.faculty_marks ?? c.faculty_marks ?? 0)}
                            onFocus={(e) => { if (String(e.target.value) === '0') e.target.select(); }}
                            onChange={(e) => {
                              const prevVal = String(m.marks ?? (s?.faculty_marks ?? c.faculty_marks ?? 0));
                              let nextVal = e.target.value;
                              if (prevVal === '0' && /^0\d/.test(nextVal)) {
                                nextVal = nextVal.replace(/^0+/, '') || '0';
                              }
                              setMarks({ ...marks, [c.roll_number]: { ...m, marks: nextVal } });
                            }}
                            style={{ width: 80 }}
                          />
                          {(s?.graded_at || c.graded_at) && (
                            <div style={{ fontSize: '.7rem', color: '#64748b', marginTop: 2 }} title={(s?.graded_by || c.graded_by) ? `Graded by ${s?.graded_by || c.graded_by}` : 'Graded'}>
                              {fmtDateTime(s?.graded_at || c.graded_at)}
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
                      ) : 0)}
                    </td>
                    <td>{canGradeRow ? <input className="f-input sm" style={{ minWidth: 150 }} value={m.remarks ?? (s?.faculty_remarks || '')} onChange={(e) => setMarks({ ...marks, [c.roll_number]: { ...m, remarks: e.target.value } })} /> : (s?.faculty_remarks || '—')}</td>
                    <td>
                      <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                        <span
                          className="f-tag"
                          style={{
                            background: isCandTrPub ? '#dcfce7' : marksPublished ? '#dbeafe' : '#f1f5f9',
                            color: isCandTrPub ? '#166534' : marksPublished ? '#1e40af' : '#64748b',
                            fontSize: '.72rem',
                          }}
                        >
                          {isCandTrPub ? 'Transcript Live' : marksPublished ? 'Marks Only' : 'Hidden'}
                        </span>
                        {canPublishTranscripts && slot.status === 'COMPLETED' && (
                          <button
                            type="button"
                            className={`f-btn sm ${isCandTrPub ? '' : 'f-btn-primary'}`}
                            disabled={trRoll === c.roll_number}
                            onClick={() => toggleCandidateTranscript(c)}
                            title={isCandTrPub ? `Unpublish transcript for ${c.roll_number}` : `Publish individual transcript for ${c.roll_number}`}
                          >
                            {trRoll === c.roll_number ? 'Saving…' : isCandTrPub ? 'Unpublish' : 'Publish'}
                          </button>
                        )}
                      </div>
                    </td>
                    <td className="mono f-sub" title={s?.hmac_signature}>{s?.hmac_signature ? `${s.hmac_signature.slice(0, 10)}…` : '—'}</td>
                    <td className="nowrap">
                      {canGradeRow && (m.marks !== undefined || m.remarks !== undefined) && <button className="f-btn sm f-btn-primary" disabled={savingRoll === c.roll_number} onClick={() => saveMarks(c)}>{savingRoll === c.roll_number ? 'Saving…' : 'Save'}</button>}
                      {isOwner && c.status !== 'REGISTERED' && (
                        <button
                          className="f-icon-btn"
                          title="Re-grade candidate submission"
                          disabled={evaluatingRoll === c.roll_number}
                          onClick={() => regradeSingle(c.roll_number)}
                        >
                          {evaluatingRoll === c.roll_number ? <Loader2 size={14} className="f-spin" /> : <RotateCcw size={14} />}
                        </button>
                      )}
                      <button className="f-icon-btn" title="Open" onClick={() => { setOpenTab(c.status === 'REGISTERED' ? 'grading' : defaultTab); setOpen(c.roll_number); }}><Eye size={15} /></button>
                      {isOwner && s && slot.exam_type !== 'MCQ' && <button className="f-icon-btn" title="Download sealed evidence" onClick={() => facultyApi.downloadFile(`/faculty/slots/${slot.id}/candidates/${c.roll_number}/evidence`, `${c.roll_number}_evidence.py`).catch((e) => toast(e.message, 'error'))}><Download size={15} /></button>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {open && <CandidateDrawer slot={slot} roll={open} initialTab={openTab} onClose={() => { setOpen(null); setOpenTab(defaultTab); }} onChanged={() => { reload(); subs.reload(); }} editor={isOwner} user={user} />}
      {publishModalOpen && (
        <Modal
          title="Publish Examination Results"
          onClose={() => !publishing && setPublishModalOpen(false)}
          closeDisabled={publishing}
          width={460}
        >
          <div style={{ display: 'grid', gap: 12 }}>
            <button
              type="button"
              className="f-card"
              disabled={publishing || (anyTranscriptsLive && !canPublishTranscripts)}
              onClick={() => executePublishMode('MARKS_ONLY')}
              style={{ textAlign: 'left', cursor: publishing ? 'not-allowed' : 'pointer', border: '1.5px solid #93c5fd', background: '#eff6ff', padding: 14, borderRadius: 10 }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <strong style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: '#1e3a8a' }}>
                  <Award size={16} /> Publish Marks Only
                </strong>
                <span className="f-tag" style={{ background: '#dbeafe', color: '#1e40af' }}>Option 1</span>
              </div>
            </button>

            <button
              type="button"
              className="f-card"
              disabled={publishing || !canPublishTranscripts}
              onClick={() => executePublishMode('MARKS_AND_TRANSCRIPTS')}
              style={{
                textAlign: 'left',
                cursor: (publishing || !canPublishTranscripts) ? 'not-allowed' : 'pointer',
                border: `1.5px solid ${canPublishTranscripts ? '#86efac' : '#cbd5e1'}`,
                background: canPublishTranscripts ? '#f0fdf4' : '#f8fafc',
                opacity: canPublishTranscripts ? 1 : 0.6,
                padding: 14,
                borderRadius: 10,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <strong style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: canPublishTranscripts ? '#14532d' : '#64748b' }}>
                  {canPublishTranscripts ? <FileText size={16} /> : <Lock size={15} />} Publish Marks & Transcripts
                </strong>
                <span className="f-tag" style={{ background: canPublishTranscripts ? '#dcfce7' : '#e2e8f0', color: canPublishTranscripts ? '#166534' : '#475569' }}>Option 2</span>
              </div>
            </button>
          </div>
        </Modal>
      )}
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
