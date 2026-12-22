import React, { useContext, useEffect, useRef, useState } from 'react';
import {
  ArrowLeft, Rocket, Flag, Pencil, Copy, Trash2, Download, FileSpreadsheet, Eye, EyeOff, RotateCcw, UserCheck, MapPin, Clock, Layers, Activity,
  Users, FileText, ShieldAlert, Award, GitCompare, ScrollText, Radio, Volume2, VolumeX,
} from 'lucide-react';
import { StatusBadge, Modal } from '../common';
import { useAsync, useToast, fmtDateTime, useThrottled, copyToClipboard } from '../facultyUtils';
import SlotFormModal from '../SlotFormModal';
import DeleteSlotModal from '../DeleteSlotModal';
import MonitorTab from './slot/MonitorTab';
import CandidatesTab from './slot/CandidatesTab';
import PapersTab from './slot/PapersTab';
import SlotAnomaliesTab from './slot/SlotAnomaliesTab';
import ResultsTab from './slot/ResultsTab';
import SimilarityTab from './slot/SimilarityTab';
import ActivityTab from './slot/ActivityTab';
import { facultyApi } from '../../../services/api';
import { LiveContext, useLiveEvent } from '../../../hooks/useFacultySocket';

const TABS = [
  ['monitor', Activity, 'Live Monitor'], ['candidates', Users, 'Candidates & Sets'], ['papers', FileText, 'Question Papers'],
  ['anomalies', ShieldAlert, 'Anomalies'], ['results', Award, 'Submissions & Results'], ['similarity', GitCompare, 'Similarity'], ['activity', ScrollText, 'Activity'],
];

function Secret({ label, value, onReveal, revealing, field }) {
  const [show, setShow] = useState(false);
  const [copied, setCopied] = useState(false);
  const toggle = async () => {
    if (!show && !value && onReveal) {
      const ok = await onReveal();
      if (!ok) return;
    }
    setShow((v) => !v);
  };
  const copyVal = async () => {
    let val = value;
    if (!val && onReveal) {
      const revealed = await onReveal();
      if (!revealed) return;
      val = (typeof revealed === 'object' && field) ? revealed[field] : value;
    }
    const ok = await copyToClipboard(String(val || ''));
    if (ok) {
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    }
  };
  return (
    <div className="f-secret"><span>{label}</span><code>{show && value ? value : (revealing ? '...' : '••••••••')}</code>
      <button className="f-icon-btn" onClick={toggle} title={show ? "Hide" : "Reveal"}>{show ? <EyeOff size={13} /> : <Eye size={13} />}</button>
      {show && value && (
        <button className="f-icon-btn" onClick={copyVal} title={copied ? 'Copied!' : `Copy ${label} password`}>
          <Copy size={12} color={copied ? '#10b981' : undefined} />
        </button>
      )}
    </div>
  );
}

export default function SlotDetailPage(props) {
  return <SlotDetailPageInner key={props.slotId} {...props} />;
}

function SlotDetailPageInner({ slotId, tab, focusRoll, go, user }) {
  const toast = useToast();
  const deletingRef = useRef(false);
  const { data: slotRes, error, reload, setData } = useAsync(
    () => (deletingRef.current ? Promise.resolve(null) : facultyApi.slot(slotId)),
    [slotId],
    { interval: 45000 }
  );
  const slot = slotRes?.slot || slotRes;
  const [editing, setEditing] = useState(false);
  const [confirm, setConfirm] = useState(null);
  const [busy, setBusy] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [passwords, setPasswords] = useState(null);
  const [revealing, setRevealing] = useState(false);
  const [broadcastOpen, setBroadcastOpen] = useState(false);
  const [broadcastMsg, setBroadcastMsg] = useState('');
  const [broadcastAudio, setBroadcastAudio] = useState(false);
  const [cloneOpen, setCloneOpen] = useState(false);
  const [cloneLabId, setCloneLabId] = useState('');
  const [archiving, setArchiving] = useState(false);

  useEffect(() => {
    deletingRef.current = false;
  }, [slotId]);
  const live = useContext(LiveContext);
  const wasConnectedRef = useRef(!!live?.connected);
  useEffect(() => {
    const isConn = !!live?.connected;
    if (isConn && !wasConnectedRef.current && !deletingRef.current) reload();
    wasConnectedRef.current = isConn;
  }, [live?.connected, reload]);
  const refresh = useThrottled(() => {
    if (!deletingRef.current) reload();
  }, 600);
  const bgRefresh = useThrottled(() => {
    if (!deletingRef.current) reload();
  }, 8000);
  useLiveEvent((m) => {
    if (deletingRef.current) return;
    if (m.event === 'directory_changed') {
      refresh();
      return;
    }
    if (m.slot_id !== slotId) return;
    if (m.event === 'slot_changed' && m.status === 'DELETED') {
      deletingRef.current = true;
      go('slots');
      return;
    }
    if (m.event === 'telemetry' && m.telemetry) {
      const t = m.telemetry;
      const isAnom = t.is_anomaly !== undefined ? !!t.is_anomaly : (t.severity !== 'INFO' || Number(t.points || 0) > 0);
      if (isAnom) {
        setData((prev) => {
          if (!prev) return prev;
          if (prev.slot) {
            return { ...prev, slot: { ...prev.slot, total_violations: Number(prev.slot.total_violations || 0) + 1 } };
          }
          return { ...prev, total_violations: Number(prev.total_violations || 0) + 1 };
        });
        bgRefresh();
      }
      return;
    }
    if (['slot_changed', 'submission', 'submission_removed', 'candidate_changed', 'evaluation', 'candidate_warned', 'incident_reported'].includes(m.event)) refresh();
  }, [slotId]);
  const isInvigilator = user?.role === 'INVIGILATOR';
  const isInstitutional = ['SUPER_ADMIN', 'EXAM_DEPT'].includes(user?.role);
  const createdBy = (slot?.created_by || '').trim().toLowerCase();
  const isOwner = [slot?.created_by, slot?.faculty_email].some(
    (e) => e && user?.email && e.trim().toLowerCase() === user.email.trim().toLowerCase()
  ) || (user?.role === 'SUPER_ADMIN' && (!createdBy || createdBy === 'system'));
  const isViewOnlyOversight = isInstitutional && !isOwner;

  const accessibleTabs = (isInvigilator || (!isOwner && !isInstitutional))
    ? [
        ['monitor', Activity, 'Live Monitor'],
        ['candidates', Users, 'Candidates'],
        ['anomalies', ShieldAlert, 'Anomalies'],
      ]
    : TABS;

  const allowedTabKeys = new Set(accessibleTabs.map(([k]) => k));
  const activeTab = allowedTabKeys.has(tab) ? tab : 'monitor';

  const doReveal = async () => {
    if (passwords) return passwords;
    setRevealing(true);
    try {
      const res = await facultyApi.revealPasswords(slotId);
      setPasswords(res);
      toast('Passwords revealed & logged in audit trail.', 'success', 4000);
      return res;
    } catch (e) {
      toast(e.message, 'error');
      return null;
    } finally {
      setRevealing(false);
    }
  };

  if (error) return <div className="f-page"><button className="f-link" onClick={() => go('slots')}><ArrowLeft size={14} /> Back to slots</button><div className="f-alert" style={{ marginTop: 12 }}>{error}</div></div>;
  if (!slot) return <div className="f-center-pad"><div className="spinner" /></div>;

  const act = async (fn, msg, { skipReload = false } = {}) => {
    setBusy(true);
    try { const r = await fn(); toast(msg(r), 'success', 6000); setConfirm(null); if (!skipReload) reload(); return r; } catch (e) { toast(e.message, 'error', 7000); return null; } finally { setBusy(false); }
  };
  const doLaunch = () => act(() => facultyApi.launch(slot.id), () => `${slot.exam_lab_id} is LIVE. Students can log in now.`);
  const doStopAutoLaunch = () => act(
    () => facultyApi.updateSlot(slot.id, { scheduled_start: null }),
    () => 'Scheduled automatic launch stopped. Slot remains in manual DRAFT mode.',
  );
  const doComplete = () => act(
    () => facultyApi.complete(slot.id),
    (r) => {
      const fails = Array.isArray(r?.failures) ? r.failures.length : 0;
      return fails > 0
        ? `Exam concluded (${r?.sealed ?? 0} sealed, ${fails} could not be auto-sealed).`
        : `Exam concluded. ${r?.sealed ?? 0} unsubmitted workspace(s) sealed automatically.`;
    },
  );
  const doReopen = () => act(() => facultyApi.reopen(slot.id), () => 'Exam re-opened.');
  const doDelete = async () => {
    deletingRef.current = true;
    setDeleting(true);
    const r = await act(() => facultyApi.deleteSlot(slot.id), () => 'Slot deleted.', { skipReload: true });
    if (r) {
      go('slots');
    } else {
      deletingRef.current = false;
      setDeleting(false);
    }
  };
  const doBroadcast = async () => {
    if (!broadcastMsg.trim()) return;
    setBusy(true);
    try {
      await facultyApi.broadcast(slot.id, broadcastMsg.trim(), broadcastAudio);
      toast('Announcement broadcasted to all active candidates.', 'success');
      setBroadcastOpen(false);
      setBroadcastMsg('');
      setBroadcastAudio(false);
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setBusy(false);
    }
  };
  const openCloneModal = () => {
    setCloneLabId(`${slot.exam_lab_id}-B`);
    setCloneOpen(true);
  };
  const doClone = async () => {
    const id = cloneLabId.trim();
    if (!id) {
      toast('Please enter an Exam Lab ID for the cloned slot.', 'warn');
      return;
    }
    const r = await act(() => facultyApi.clone(slot.id, id), (x) => `Cloned as ${x.slot.exam_lab_id} (papers copied, no candidates).`);
    if (r) {
      setCloneOpen(false);
      go('slots', r.slot.id, 'candidates');
    }
  };
  const doArchive = async () => {
    setArchiving(true);
    try {
      toast('Preparing exam archive ZIP...', 'info');
      await facultyApi.downloadArchive(slot.id, `${slot.exam_lab_id}_archive.zip`);
      toast('Archive ZIP download started.', 'success');
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setArchiving(false);
    }
  };

  return (
    <div className="f-page">
      <button className="f-link" onClick={() => go('slots')}><ArrowLeft size={14} /> All exam slots</button>
      <div className="f-slot-header">
        <div className="f-slot-header-main">
          <div className="f-slot-header-top">
            <span className="f-slot-code">{slot.subject_code || 'SUBJECT'}</span>
            <StatusBadge status={slot.status} />
            {slot.status === 'DRAFT' && slot.scheduled_start && (
              <span
                className="f-tag"
                style={{ background: '#eff6ff', color: '#1d4ed8', borderColor: '#bfdbfe', fontWeight: 700, display: 'inline-flex', alignItems: 'center', gap: 4 }}
                title={`Scheduled automatic launch: ${fmtDateTime(slot.scheduled_start)}`}
              >
                <Clock size={12} /> Auto-launch: {fmtDateTime(slot.scheduled_start)}
              </span>
            )}
            {isViewOnlyOversight && (
              <span
                className="f-tag"
                style={{ background: '#fef3c7', color: '#92400e', borderColor: '#fde68a', fontWeight: 700 }}
                title={`Created by ${slot.created_by || slot.faculty_in_charge || 'another administrator'} — read-only oversight mode`}
              >
                View-Only Oversight ({slot.created_by || 'Another Admin'})
              </span>
            )}
            <span className="mono f-muted">{slot.exam_lab_id}</span>
          </div>
          <h1>{slot.subject_name || slot.exam_title}</h1>
          <div className="f-slot-header-title">{slot.exam_title}</div>
          <div className="f-slot-header-facts">
            <span><UserCheck size={14} /> Faculty in charge: <b>{slot.faculty_in_charge || '—'}</b></span>
            {slot.target_year && <span>{slot.target_year}</span>}
            <span><Users size={14} /> {slot.total_candidates || 0} enrolled</span>
            <span><Clock size={14} /> {slot.duration_mins} min</span>
            <span><Layers size={14} /> {slot.num_sets} set(s)</span>
            {slot.room && <span><MapPin size={14} /> {slot.room}</span>}
            {slot.exam_type !== 'MCQ' && <span>SQL: {slot.sql_dialect}</span>}
            <span>{slot.require_agent ? 'Agent required' : 'Agent optional'}</span>
            <span>Camera: {slot.enable_camera_proctoring === false ? 'OFF' : 'ON'}</span>
            <span>Audio scan: {slot.audio_proctoring ? 'ON' : 'OFF'}</span>
            <span>{slot.launched_at ? `Launched ${fmtDateTime(slot.launched_at)}` : `Created ${fmtDateTime(slot.created_at)}`}</span>
          </div>
          {isOwner && (
            <div className="f-secrets">
              <Secret key={`${slotId}-entry`} label="Entry" field="entry_password" value={passwords?.entry_password} onReveal={doReveal} revealing={revealing} />
              {slot.exam_type !== 'MCQ' && slot.allow_viva_pause !== false && (
                <>
                  <Secret key={`${slotId}-viva`} label="Viva Start" field="viva_password" value={passwords?.viva_password} onReveal={doReveal} revealing={revealing} />
                  <Secret key={`${slotId}-viva-end`} label="Viva End" field="viva_end_password" value={passwords ? (passwords.viva_end_password || passwords.viva_password || '') : undefined} onReveal={doReveal} revealing={revealing} />
                </>
              )}
              <Secret key={`${slotId}-finish`} label="Finish" field="finish_password" value={passwords?.finish_password} onReveal={doReveal} revealing={revealing} />
            </div>
          )}
        </div>
        <div className="f-slot-actions">
          {isOwner && slot.status === 'DRAFT' && <button className="f-btn f-btn-success" disabled={busy} onClick={() => setConfirm('launch')}><Rocket size={15} /> Launch exam</button>}
          {slot.status === 'LAUNCHED' && (
            <button className="f-btn f-btn-primary" onClick={() => { setBroadcastAudio(false); setBroadcastOpen(true); }} title="Send broadcast announcement to all candidates"><Radio size={14} /> Broadcast</button>
          )}
          {isOwner && slot.status === 'LAUNCHED' && (
            <button className="f-btn f-btn-danger" disabled={busy} onClick={() => setConfirm('complete')}><Flag size={15} /> Conclude exam</button>
          )}
          {isOwner && slot.status === 'COMPLETED' && <button className="f-btn" disabled={busy} onClick={doReopen}><RotateCcw size={15} /> Re-open</button>}
          <div className="f-btn-row">
            {isOwner && slot.status !== 'COMPLETED' && <button className="f-btn" onClick={() => setEditing(true)}><Pencil size={14} /> Edit</button>}
            {isOwner && <button className="f-btn" onClick={openCloneModal}><Copy size={14} /> Clone</button>}
            {isOwner && <button className="f-btn" disabled={archiving} onClick={doArchive}><Download size={14} /> {archiving ? 'Preparing ZIP...' : 'Archive ZIP'}</button>}
            {(isOwner || isInstitutional) && <button className="f-btn" onClick={() => facultyApi.downloadFile(`/faculty/slots/${slot.id}/results.xlsx`, `${slot.exam_lab_id}_results.xlsx`).catch((e) => toast(e.message, 'error'))}><FileSpreadsheet size={14} /> Results</button>}
            {isOwner && slot.status === 'COMPLETED' && (
              <button className="f-btn f-btn-ghost-danger" onClick={() => setConfirm('delete')} title="Delete slot and free storage">
                <Trash2 size={14} /> Delete slot
              </button>
            )}
            {isOwner && slot.status === 'DRAFT' && (
              <button className="f-btn f-btn-ghost-danger" onClick={() => setConfirm('delete')} title="Delete draft slot">
                <Trash2 size={14} />
              </button>
            )}
          </div>
        </div>
      </div>

      {slot.status === 'DRAFT' && slot.scheduled_start && (
        <div
          style={{
            marginTop: 12,
            marginBottom: 14,
            padding: '12px 16px',
            borderRadius: 10,
            background: '#eff6ff',
            border: '1px solid #bfdbfe',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 12,
            flexWrap: 'wrap',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, color: '#1e3a8a', fontSize: '.9rem' }}>
            <Clock size={17} />
            <div>
              <b>Scheduled for automatic launch:</b> {fmtDateTime(slot.scheduled_start)}
              <div style={{ fontSize: '.78rem', color: '#1d4ed8', marginTop: 2 }}>
                This exam will start automatically at the scheduled time, or you can launch early, reschedule, or stop auto-launch.
              </div>
            </div>
          </div>
          {isOwner && (
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <button className="f-btn sm f-btn-success" disabled={busy} onClick={() => setConfirm('launch')}>
                <Rocket size={13} /> Launch now
              </button>
              <button className="f-btn sm" disabled={busy} onClick={() => setEditing(true)}>
                <Pencil size={13} /> Change launch time
              </button>
              <button className="f-btn sm f-btn-ghost-danger" disabled={busy} onClick={doStopAutoLaunch}>
                Stop auto-launch
              </button>
            </div>
          )}
        </div>
      )}

      <div className="f-tabs">
        {accessibleTabs.map(([k, Icon, l]) => (
          <button key={k} className={activeTab === k ? 'on' : ''} onClick={() => go('slots', slot.id, k)}>
            <Icon size={15} /> {l}
            {k === 'candidates' && Number(slot.total_candidates) > 0 && <em>{slot.total_candidates}</em>}
            {k === 'monitor' && slot.status === 'LAUNCHED' && <i className="dot dot-on pulse" />}
            {k === 'anomalies' && Number(slot.total_violations) > 0 && <em>{slot.total_violations}</em>}
          </button>
        ))}
      </div>

      <div className="f-tab-body">
        {deleting ? (
          <div className="f-center-pad"><div className="spinner" /></div>
        ) : (
          <>
            {activeTab === 'monitor' && <MonitorTab slot={slot} focusRoll={focusRoll} go={go} editor={isOwner} user={user} />}
            {activeTab === 'candidates' && <CandidatesTab slot={slot} editor={isOwner} owner={isOwner} user={user} />}
            {!isInvigilator && activeTab === 'papers' && <PapersTab slot={slot} editor={isOwner} onSaved={reload} user={user} />}
            {activeTab === 'anomalies' && <SlotAnomaliesTab slot={slot} go={go} />}
            {!isInvigilator && activeTab === 'results' && (
              <ResultsTab
                slot={slot}
                editor={isOwner || isInstitutional}
                isOwner={isOwner}
                user={user}
                onSlotUpdated={(updated) => {
                  if (updated && updated.id) {
                    setData((prev) => (prev?.slot ? { ...prev, slot: updated } : updated));
                  }
                  reload();
                }}
              />
            )}
            {!isInvigilator && activeTab === 'similarity' && <SimilarityTab slot={slot} />}
            {!isInvigilator && activeTab === 'activity' && <ActivityTab slot={slot} />}
          </>
        )}
      </div>

      {broadcastOpen && (
        <Modal
          title={`Broadcast announcement to ${slot.exam_lab_id}`}
          subtitle="All active candidate screens will immediately display this announcement alert. Delivery mode: Text Only (default) or Text + Voice."
          onClose={() => { setBroadcastOpen(false); setBroadcastMsg(''); setBroadcastAudio(false); }}
          closeDisabled={busy}
          width={560}
          footer={
            <>
              <button
                type="button"
                className={`f-btn ${broadcastAudio ? 'f-btn-primary' : ''}`}
                onClick={() => setBroadcastAudio((v) => !v)}
                aria-pressed={broadcastAudio}
                title={broadcastAudio ? 'Text + Voice: Visual announcement + voice on Windows & Mac student screens' : 'Text Only (default): Visual announcement only, no voice'}
              >
                {broadcastAudio ? <Volume2 size={15} /> : <VolumeX size={15} />}
                <span>{broadcastAudio ? 'Text + Voice' : 'Text Only'}</span>
              </button>
              <button className="f-btn" disabled={busy} onClick={() => { setBroadcastOpen(false); setBroadcastMsg(''); setBroadcastAudio(false); }}>Cancel</button>
              <button className="f-btn f-btn-primary" disabled={busy || !broadcastMsg.trim()} onClick={doBroadcast}>
                <Radio size={14} /> Send broadcast
              </button>
            </>
          }
        >
          <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
            <label style={{ fontSize: '13px', fontWeight: 600 }}>Announcement message</label>
            <textarea
              rows={4}
              value={broadcastMsg}
              onChange={(e) => setBroadcastMsg(e.target.value)}
              placeholder="e.g. Please note: for Question 2, assume inputs are positive integers only. 15 minutes remaining."
              style={{ width: '100%', padding: '10px', borderRadius: '6px', border: '1px solid var(--l-border, #d5dce6)', background: '#ffffff', color: 'var(--l-text, #0f172a)' }}
            />
          </div>
        </Modal>
      )}
      {editing && <SlotFormModal slot={slot} user={user} onClose={() => setEditing(false)} onSaved={(s) => { setEditing(false); setData(s.slot || s); reload(); }} />}
      {confirm === 'launch' && (
        <Modal title={`Launch ${slot.exam_lab_id}?`} onClose={() => setConfirm(null)} closeDisabled={busy} width={520}
          footer={<><button className="f-btn" disabled={busy} onClick={() => setConfirm(null)}>Cancel</button><button className="f-btn f-btn-success" disabled={busy} onClick={doLaunch}><Rocket size={15} /> Launch now</button></>}>
          <p>Once live, question papers, passwords, duration and set count are <b>frozen</b>. Students can log in with the entry password <code>{passwords?.entry_password || '(configured entry password)'}</code>.</p>
          <p className="f-muted" style={{ marginTop: 8 }}>{slot.total_candidates} candidate(s) enrolled across {slot.num_sets} set(s).</p>
        </Modal>
      )}
      {confirm === 'complete' && (
        <Modal title="Conclude the examination?" onClose={() => setConfirm(null)} closeDisabled={busy} width={540}
          footer={<><button className="f-btn" disabled={busy} onClick={() => setConfirm(null)}>Cancel</button><button className="f-btn f-btn-danger" disabled={busy} onClick={doComplete}><Flag size={15} /> Conclude & seal</button></>}>
          <p>Logins close immediately. Every candidate who has not submitted is <b>sealed automatically</b> with their latest saved work (nothing is deleted). Active screens show the completion notice.</p>
          <p className="f-muted" style={{ marginTop: 8 }}>{Number(slot.active_candidates)} candidate(s) are still writing.</p>
        </Modal>
      )}
      {confirm === 'delete' && (
        <DeleteSlotModal
          slot={slot}
          onClose={() => setConfirm(null)}
          onConfirmDelete={doDelete}
          busy={busy}
        />
      )}
      {cloneOpen && (
        <Modal
          title={`Clone "${slot.exam_lab_id}"`}
          onClose={() => !busy && setCloneOpen(false)}
          closeDisabled={busy}
          width={440}
          footer={
            <>
              <button className="f-btn" onClick={() => setCloneOpen(false)} disabled={busy}>Cancel</button>
              <button className="f-btn f-btn-primary" onClick={doClone} disabled={busy || !cloneLabId.trim()}>
                <Copy size={14} /> {busy ? 'Cloning...' : 'Clone Slot'}
              </button>
            </>
          }
        >
          <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            <label style={{ fontSize: '13px', fontWeight: 600 }}>Exam Lab ID for the copy</label>
            <input
              type="text"
              autoFocus
              value={cloneLabId}
              onChange={(e) => setCloneLabId(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && !busy) doClone(); }}
              placeholder="e.g. CS201-LAB-B"
              style={{ width: '100%', padding: '9px 11px', borderRadius: '6px', border: '1px solid var(--l-border, #d5dce6)' }}
            />
            <p className="f-muted" style={{ fontSize: '12px', margin: 0 }}>
              Question papers and configuration will be copied; candidates are not copied.
            </p>
          </div>
        </Modal>
      )}
    </div>
  );
}
