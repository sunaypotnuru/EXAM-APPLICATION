import React, { useContext, useEffect, useMemo, useRef, useState } from 'react';
import AnomalyTable from '../AnomalyTable';
import { Modal } from '../common';
import { useAsync, useToast } from '../facultyUtils';
import { facultyApi } from '../../../services/api';
import { LiveContext, useLiveEvent } from '../../../hooks/useFacultySocket';

/** Global real-time anomaly radar across every exam slot. */
export default function AnomaliesPage({ go }) {
  const toast = useToast();
  const live = useContext(LiveContext);
  const { data, error, loading, reload } = useAsync(() => facultyApi.telemetry({ limit: 500 }), []);
  const { data: slotsData, reload: reloadSlots } = useAsync(() => facultyApi.slots(), []);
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
      reloadSlots();
      return;
    }
    if (m.event === 'telemetry' && m.telemetry) {
      const sid = m.slot_id || m.telemetry.slot_id;
      const s = slotMap[sid] || {};
      setLiveEvents((r) => [{ ...m.telemetry, slot_id: sid, exam_lab_id: s.exam_lab_id, subject_name: s.subject_name }, ...r].slice(0, 1500));
    }
  }, [slotMap]);

  const rows = useMemo(() => {
    const initial = data?.telemetry || [];
    if (!liveEvents.length) return initial;
    const seen = new Set();
    return [...liveEvents, ...initial].filter((t) => {
      const id = t.id || `${t.timestamp}-${t.roll_number}-${t.event_type}`;
      return seen.has(id) ? false : seen.add(id);
    });
  }, [data, liveEvents]);

  const lock = (t) => {
    const s = slotMap[t.slot_id];
    if (s && s.status !== 'LAUNCHED') {
      toast('Cannot lock candidate: slot is not currently LIVE.', 'warn');
      return;
    }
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
          <AnomalyTable rows={rows} showSlot onLock={lock} onView={(t) => go('slots', t.slot_id, 'monitor', t.roll_number)} />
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
