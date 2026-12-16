import React, { useContext, useEffect, useMemo, useRef, useState } from 'react';
import {
  Plus, Search, CalendarClock, Users, AlertTriangle, CheckCircle2,
  Radio, UserCheck, Clock, MapPin, Copy, Trash2, ArrowRight,
} from 'lucide-react';
import { StatusBadge, Empty, Modal } from '../common';
import { useAsync, fmtDateTime, useThrottled, useToast } from '../facultyUtils';
import SlotFormModal from '../SlotFormModal';
import DeleteSlotModal from '../DeleteSlotModal';
import { facultyApi } from '../../../services/api';
import { LiveContext, useLiveEvent } from '../../../hooks/useFacultySocket';

const FILTERS = [['ALL', 'All slots'], ['LAUNCHED', 'Live'], ['DRAFT', 'Draft'], ['COMPLETED', 'Completed']];

export default function SlotsPage({ go, user }) {
  const toast = useToast();
  const live = useContext(LiveContext);
  const { data, loading, error, reload, setData } = useAsync(() => facultyApi.slots(), [], { interval: 30000 });
  const wasConnectedRef = useRef(!!live?.connected);
  useEffect(() => {
    const isConn = !!live?.connected;
    if (isConn && !wasConnectedRef.current) reload();
    wasConnectedRef.current = isConn;
  }, [live?.connected, reload]);
  const [filter, setFilter] = useState('ALL');
  const [q, setQ] = useState('');
  const [year, setYear] = useState('ALL');
  const [creating, setCreating] = useState(false);
  const [deletingSlot, setDeletingSlot] = useState(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [cloneTarget, setCloneTarget] = useState(null);
  const [cloneLabId, setCloneLabId] = useState('');
  const [cloning, setCloning] = useState(false);

  const refresh = useThrottled(reload, 600);
  const bgRefresh = useThrottled(reload, 8000);
  useLiveEvent((m) => {
    if (m.event === 'telemetry' && m.telemetry && m.slot_id) {
      const t = m.telemetry;
      const isAnom = t.is_anomaly !== undefined ? !!t.is_anomaly : (t.severity !== 'INFO' || Number(t.points || 0) > 0);
      if (isAnom) {
        setData((prev) => {
          if (!prev?.slots) return prev;
          return {
            ...prev,
            slots: prev.slots.map((s) => (
              s.id === m.slot_id
                ? { ...s, total_violations: Number(s.total_violations || 0) + 1 }
                : s
            )),
          };
        });
      }
      bgRefresh();
      return;
    }
    if (['slot_changed', 'candidate_changed', 'submission', 'submission_removed', 'evaluation', 'directory_changed'].includes(m.event)) refresh();
  });

  const isInvigilator = user?.role === 'INVIGILATOR';
  const isSuperAdmin = user?.role === 'SUPER_ADMIN';
  const userEmail = (user?.email || '').toLowerCase();

  const slotList = useMemo(() => {
    const rawList = data?.slots || [];
    return isInvigilator
      ? rawList.filter((s) => (s.assigned_invigilators || []).map((x) => String(x).trim().toLowerCase()).includes(userEmail))
      : rawList;
  }, [data?.slots, isInvigilator, userEmail]);

  const years = useMemo(() => Array.from(new Set(slotList.map((s) => s.target_year).filter(Boolean))).sort(), [slotList]);
  const shown = slotList.filter((s) => (filter === 'ALL' || s.status === filter) && (year === 'ALL' || s.target_year === year) && (!q || `${s.exam_lab_id} ${s.exam_title} ${s.subject_name} ${s.subject_code} ${s.faculty_in_charge} ${s.room}`.toLowerCase().includes(q.toLowerCase())));
  const counts = Object.fromEntries(FILTERS.map(([k]) => [k, k === 'ALL' ? slotList.length : slotList.filter((s) => s.status === k).length]));

  const handleCloneSlot = (e, s) => {
    e.stopPropagation();
    setCloneLabId(`${s.exam_lab_id || 'LAB'}-B`);
    setCloneTarget(s);
  };

  const confirmCloneSlot = async () => {
    if (!cloneTarget) return;
    const cleanId = cloneLabId.trim();
    if (!cleanId) {
      toast('Please enter an Exam Lab ID for the cloned slot.', 'warn');
      return;
    }
    setCloning(true);
    try {
      const res = await facultyApi.clone(cloneTarget.id, cleanId);
      toast(`Slot cloned as "${res?.slot?.exam_lab_id || cleanId}" (papers copied, no candidates).`, 'success');
      setCloneTarget(null);
      reload();
      if (res?.slot?.id) {
        go('slots', res.slot.id, 'papers');
      }
    } catch (err) {
      toast(`Clone failed: ${err.message}`, 'error');
    } finally {
      setCloning(false);
    }
  };

  const handleDeleteSlot = async (slotToDelete) => {
    const target = (slotToDelete && slotToDelete.id) ? slotToDelete : deletingSlot;
    if (!target?.id) return;
    setDeleteBusy(true);
    try {
      await facultyApi.deleteSlot(target.id);
      toast('Exam slot deleted successfully', 'success');
      setDeletingSlot(null);
      reload();
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      setDeleteBusy(false);
    }
  };

  return (
    <div className="f-page">
      <div className="f-page-head">
        <div>
          <h1>{isInvigilator ? 'My Exam Duties' : isSuperAdmin ? 'All Exam Slots (System Overview)' : 'My Exam Slots'}</h1>
          <p>
            {isInvigilator
              ? 'All laboratory examinations assigned to you for proctoring. Open a slot to monitor candidates live.'
              : isSuperAdmin
              ? 'Full institutional overview of all laboratory examination slots across all departments.'
              : 'All laboratory examinations under your supervision. Manage question sets, enroll candidates, and monitor live.'}
          </p>
        </div>
        {!isInvigilator && <button className="f-btn f-btn-primary" onClick={() => setCreating(true)}><Plus size={16} /> Create exam slot</button>}
      </div>

      <div className="f-toolbar">
        <div className="f-segment">
          {FILTERS.map(([k, l]) => <button key={k} className={filter === k ? 'on' : ''} onClick={() => setFilter(k)}>{l} <i>{counts[k]}</i></button>)}
        </div>
        <div className="f-toolbar-right">
          <select value={year} onChange={(e) => setYear(e.target.value)}><option value="ALL">All years</option>{years.map((y) => <option key={y}>{y}</option>)}</select>
          <div className="f-search"><Search size={15} /><input placeholder="Search subject, faculty, lab ID…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        </div>
      </div>

      {error && <div className="f-alert">{error}</div>}
      {loading && !data ? <div className="f-center-pad"><div className="spinner" /></div> : shown.length === 0 ? (
        <Empty icon={CalendarClock} text={slotList.length ? 'No slots match the filters.' : isInvigilator ? 'No exam duties assigned to you yet.' : 'No exam slots yet. Create the first one.'}>
          {!slotList.length && !isInvigilator && <button className="f-btn f-btn-primary" onClick={() => setCreating(true)}><Plus size={16} /> Create exam slot</button>}
        </Empty>
      ) : (
        <div className="f-slot-grid">
          {shown.map((s) => {
            const total = Number(s.total_candidates || 0);
            const submitted = Number(s.submitted_candidates || 0);
            const pct = total ? Math.round((submitted / total) * 100) : 0;
            return (
              <div
                key={s.id}
                className={`f-slot-card status-${s.status.toLowerCase()}`}
                onClick={() => go('slots', s.id, (!isInvigilator && s.status === 'DRAFT') ? 'papers' : 'monitor')}
                style={{ cursor: 'pointer' }}
              >
                <div className="f-slot-top">
                  <span className="f-slot-code">{s.subject_code || 'SUBJECT'}</span>
                  <StatusBadge status={s.status} />
                  {s.status === 'DRAFT' && s.scheduled_start && (
                    <span
                      className="f-tag"
                      style={{ background: '#eff6ff', color: '#1d4ed8', borderColor: '#bfdbfe', fontWeight: 700, display: 'inline-flex', alignItems: 'center', gap: 4 }}
                      title={`Scheduled automatic launch: ${fmtDateTime(s.scheduled_start)}`}
                    >
                      <Clock size={11} /> Auto-launch
                    </span>
                  )}
                  {s.status === 'LAUNCHED' && <span className="f-live-dot"><Radio size={12} /> LIVE</span>}
                </div>
                <div className="f-slot-subject">{s.subject_name || 'Subject not set'}</div>
                <div className="f-slot-title">{s.exam_title}</div>
                <div className="f-slot-meta">
                  <span className="mono">{s.exam_lab_id}</span>
                </div>
                <div className="f-slot-faculty"><UserCheck size={14} /> <span>In charge:</span> <b>{s.faculty_in_charge || '—'}</b></div>
                <div className="f-slot-facts">
                  <span><Users size={13} /> {total} enrolled</span>
                  <span><Clock size={13} /> {s.duration_mins} min</span>
                  {s.target_year && <span>{s.target_year}</span>}
                  {s.room && <span><MapPin size={13} /> {s.room}</span>}
                </div>
                <div className="f-slot-progress"><i style={{ width: `${pct}%` }} /></div>
                <div className="f-slot-foot">
                  <span><CheckCircle2 size={13} color="#059669" /> {submitted}/{total} submitted</span>
                  {s.status === 'LAUNCHED' && <span><Radio size={13} color="#2563eb" /> {s.active_candidates} writing</span>}
                  <span className={Number(s.total_violations) ? 'warn' : ''}><AlertTriangle size={13} /> {s.total_violations} anomalies</span>
                </div>
                <div className="f-slot-date">
                  {s.status === 'LAUNCHED'
                    ? `Launched ${fmtDateTime(s.launched_at)}`
                    : s.status === 'COMPLETED'
                      ? `Completed ${fmtDateTime(s.completed_at)}`
                      : s.scheduled_start
                        ? `Auto-launch: ${fmtDateTime(s.scheduled_start)}`
                        : `Created ${fmtDateTime(s.created_at)}`}
                </div>

                {/* Card Action Row */}
                <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginTop: '12px', borderTop: '1px solid var(--f-border)', paddingTop: '10px' }} onClick={(e) => e.stopPropagation()}>
                  <button
                    className="f-btn sm f-btn-primary"
                    style={{ flex: 1 }}
                    onClick={() => go('slots', s.id, (!isInvigilator && s.status === 'DRAFT') ? 'papers' : 'monitor')}
                  >
                    Enter Slot <ArrowRight size={13} />
                  </button>
                  {([s.created_by, s.faculty_email].some((em) => em && userEmail && em.trim().toLowerCase() === userEmail) || (isSuperAdmin && (!s.created_by || s.created_by.trim().toLowerCase() === 'system'))) && (
                    <button
                      className="f-btn sm"
                      title="Clone this slot configuration"
                      onClick={(e) => handleCloneSlot(e, s)}
                    >
                      <Copy size={13} /> Clone
                    </button>
                  )}
                  {([s.created_by, s.faculty_email].some((em) => em && userEmail && em.trim().toLowerCase() === userEmail) || (isSuperAdmin && (!s.created_by || s.created_by.trim().toLowerCase() === 'system'))) && s.status !== 'LAUNCHED' && (
                    <button
                      className="f-btn sm f-btn-ghost-danger"
                      title="Delete Slot"
                      onClick={(e) => { e.stopPropagation(); setDeletingSlot(s); }}
                    >
                      <Trash2 size={13} />
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
      {creating && <SlotFormModal user={user} onClose={() => setCreating(false)} onSaved={(slot, enrolled) => { setCreating(false); reload(); go('slots', slot.id, enrolled ? 'candidates' : 'papers'); }} />}
      {deletingSlot && (
        <DeleteSlotModal
          slot={deletingSlot}
          busy={deleteBusy}
          onClose={() => setDeletingSlot(null)}
          onConfirmDelete={handleDeleteSlot}
        />
      )}
      {cloneTarget && (
        <Modal
          title={`Clone "${cloneTarget.exam_lab_id}"`}
          onClose={() => !cloning && setCloneTarget(null)}
          width={440}
          footer={
            <>
              <button className="f-btn" onClick={() => setCloneTarget(null)} disabled={cloning}>Cancel</button>
              <button className="f-btn f-btn-primary" onClick={confirmCloneSlot} disabled={cloning || !cloneLabId.trim()}>
                <Copy size={14} /> {cloning ? 'Cloning...' : 'Clone Slot'}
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
              onKeyDown={(e) => { if (e.key === 'Enter' && !cloning) confirmCloneSlot(); }}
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
