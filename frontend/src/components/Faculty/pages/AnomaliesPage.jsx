import React, { useContext, useEffect, useMemo, useRef, useState } from 'react';
import AnomalyTable from '../AnomalyTable';
import { Modal } from '../common';
import { useAsync, useToast, useThrottled } from '../facultyUtils';
import { facultyApi } from '../../../services/api';
import { LiveContext, useLiveEvent } from '../../../hooks/useFacultySocket';

/** Global real-time anomaly radar across every exam slot. */
export default function AnomaliesPage({ go }) {
  const toast = useToast();
  const live = useContext(LiveContext);
  const { data, error, loading, reload } = useAsync(() => facultyApi.telemetry({ limit: 500 }), []);
  const { data: slotsData, reload: reloadSlots } = useAsync(() => facultyApi.slots(), []);
  const thReload = useThrottled(reload, 2500);
  const thReloadSlots = useThrottled(reloadSlots, 2500);
  const [liveEvents, setLiveEvents] = useState([]);
  const [lockTarget, setLockTarget] = useState(null);
  const [lockReason, setLockReason] = useState('');
  const [locking, setLocking] = useState(false);
  const wasConnectedRef = useRef(!!live?.connected);

  useEffect(() => {
    const isConn = !!live?.connected;
    if (isConn && !wasConnectedRef.current) {
      reload();
      reloadSlots();
    }
    wasConnectedRef.current = isConn;
  }, [live?.connected, reload, reloadSlots]);

  useEffect(() => {
    try {
      localStorage.setItem('uai_last_seen_anomalies', String(Date.now()));
    } catch {
      /* ignore */
    }
  }, []);

  const slotMap = useMemo(() => Object.fromEntries((slotsData?.slots || []).map((s) => [s.id, s])), [slotsData]);

  useLiveEvent((m) => {
    if (m.event === 'slot_changed') {
      if ((m.status === 'DELETED' || m.deleted) && m.slot_id) {
        setLiveEvents((r) => r.filter((t) => t.slot_id !== m.slot_id));
      }
      thReloadSlots();
      thReload();
      return;
    }
    if (['submission', 'submission_removed'].includes(m.event)) {
      thReload();
      return;
    }
    if (m.event === 'telemetry' && m.telemetry) {
      const sid = m.slot_id || m.telemetry.slot_id;
      const s = slotMap[sid] || {};
      setLiveEvents((r) => [{
        ...m.telemetry,
        slot_id: sid,
        exam_lab_id: s.exam_lab_id,
        subject_name: s.subject_name,
        slot_status: m.telemetry.slot_status || s.status || '',
      }, ...r].slice(0, 1500));
    }
  }, [slotMap, thReload, thReloadSlots]);

  const rows = useMemo(() => {
    const initial = data?.telemetry || [];
    const activeSlotIds = Array.isArray(slotsData?.slots)
      ? new Set(slotsData.slots.map((s) => s.id))
      : null;
    const seen = new Set();
    return [...liveEvents, ...initial].filter((t) => {
      if (activeSlotIds && t.slot_id && !activeSlotIds.has(t.slot_id)) return false;
      const id = t.id || `${t.timestamp}-${t.roll_number}-${t.event_type}`;
      return seen.has(id) ? false : seen.add(id);
    }).map((t) => {
      const s = slotMap[t.slot_id];
      return s ? { ...t, slot_status: s.status || t.slot_status || '', exam_lab_id: t.exam_lab_id || s.exam_lab_id, subject_name: t.subject_name || s.subject_name } : t;
    });
  }, [data, liveEvents, slotMap, slotsData]);

  const isLockDisabledForEvent = (t) => {
    const s = slotMap[t.slot_id];
    const effSlot = String((s && s.status) || t.slot_status || '').toUpperCase();
    if (effSlot !== 'LAUNCHED') return true;
    const effCand = String(t.candidate_status || '').toUpperCase();
    return !!(effCand && !['ACTIVE', 'IN_PROGRESS', 'PAUSED'].includes(effCand));
  };

  const lock = (t) => {
    if (isLockDisabledForEvent(t)) return;
    setLockReason(`Locked for ${t.details?.label || t.event_type}`);
    setLockTarget(t);
  };

  const confirmLock = async () => {
    if (!lockTarget) return;
    setLocking(true);
    try {
      await facultyApi.cand(lockTarget.slot_id, lockTarget.roll_number, 'lock', { reason: lockReason.trim() || 'Locked by invigilator' });
      toast(`${lockTarget.roll_number} locked.`, 'success');
      setLockTarget(null);
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setLocking(false);
    }
  };

  return (
    <div className="f-page">
      <div className="f-page-head"><div><h1>Live Anomaly Radar</h1><p>Every security event from all exam slots, streamed in real time from browsers, OS agents and the server.</p></div></div>
      {error && <div className="f-alert">{error}</div>}
      <section className="f-card">
        {loading && !data ? <div className="f-center-pad"><div className="spinner" /></div> : (
          <AnomalyTable rows={rows} showSlot onLock={lock} isLockDisabled={isLockDisabledForEvent} onView={(t) => go('slots', t.slot_id, 'monitor', t.roll_number)} />
        )}
      </section>
      {lockTarget && (
        <Modal
          title={`Lock ${lockTarget.roll_number}?`}
          onClose={() => !locking && setLockTarget(null)}
          width={460}
          footer={
            <>
              <button className="f-btn" onClick={() => setLockTarget(null)} disabled={locking}>Cancel</button>
              <button className="f-btn f-btn-danger" onClick={confirmLock} disabled={locking}>
                {locking ? 'Locking...' : 'Lock Candidate'}
              </button>
            </>
          }
        >
          <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            <label style={{ fontSize: '13px', fontWeight: 600 }}>Reason (shown to the student)</label>
            <input
              type="text"
              autoFocus
              value={lockReason}
              onChange={(e) => setLockReason(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && !locking) confirmLock(); }}
              style={{ width: '100%', padding: '9px 11px', borderRadius: '6px', border: '1px solid var(--l-border, #d5dce6)' }}
            />
          </div>
        </Modal>
      )}
    </div>
  );
}
