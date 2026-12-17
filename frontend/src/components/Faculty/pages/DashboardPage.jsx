import React, { useEffect, useRef } from 'react';
import { Radio, Users, Wifi, CheckCircle2, Lock, AlertTriangle, ShieldAlert, CalendarClock, ArrowRight } from 'lucide-react';
import { Stat, StatusBadge, Sev, Empty } from '../common';
import { useAsync, fmtTime, useThrottled } from '../facultyUtils';
import { facultyApi } from '../../../services/api';
import { useLiveEvent, useLive } from '../../../hooks/useFacultySocket';

export default function DashboardPage({ go, user }) {
  const dash = useAsync(() => facultyApi.dashboard(), [], { interval: 30000 });
  const recent = useAsync(() => facultyApi.telemetry({ min_severity: 'MEDIUM', limit: 60 }), [], { interval: 30000 });
  const slotsReq = useAsync(() => facultyApi.slots(), [], { interval: 30000 });
  const reloadDash = dash.reload;
  const reloadRecent = recent.reload;
  const reloadSlots = slotsReq.reload;
  const { feed, connected } = useLive();
  const refreshAll = useThrottled(() => {
    reloadDash();
    reloadRecent();
    reloadSlots();
  }, 700);
  const presenceRefresh = useThrottled(reloadDash, 1000);
  const bgRefresh = useThrottled(reloadDash, 8000);
  const wasConnectedRef = useRef(!!connected);
  useEffect(() => {
    const isConn = !!connected;
    if (isConn && !wasConnectedRef.current) {
      reloadDash();
      reloadRecent();
      reloadSlots();
    }
    wasConnectedRef.current = isConn;
  }, [connected, reloadDash, reloadRecent, reloadSlots]);
  useLiveEvent((m) => {
    if (m.event === 'telemetry' && m.telemetry) {
      const t = m.telemetry;
      const isAnom = t.is_anomaly !== undefined ? !!t.is_anomaly : (t.severity !== 'INFO' || Number(t.points || 0) > 0);
      const isScored = Number(t.points || 0) > 0;
      if (isAnom || isScored) {
        dash.setData((prev) => {
          if (!prev) return prev;
          return {
            ...prev,
            ...(isScored ? {
              anomalies_last_hour: Number(prev.anomalies_last_hour || 0) + 1,
              ...(t.severity === 'CRITICAL' ? { critical_last_hour: Number(prev.critical_last_hour || 0) + 1 } : {}),
            } : {}),
            live_slots: Array.isArray(prev.live_slots)
              ? prev.live_slots.map((s) => (
                  s.id === m.slot_id
                    ? { ...s, total_violations: Number(s.total_violations || 0) + (isAnom ? 1 : 0) }
                    : s
                ))
              : prev.live_slots,
          };
        });
      }
      bgRefresh();
      return;
    }
    if (m.event === 'presence') {
      presenceRefresh();
      return;
    }
    if (m.event === 'slot_changed' && (m.status === 'DELETED' || m.deleted) && m.slot_id) {
      recent.setData((prev) => (prev && Array.isArray(prev.telemetry)
        ? { ...prev, telemetry: prev.telemetry.filter((t) => t.slot_id !== m.slot_id) }
        : prev));
      slotsReq.setData((prev) => (prev && Array.isArray(prev.slots)
        ? { ...prev, slots: prev.slots.filter((s) => s.id !== m.slot_id) }
        : prev));
      refreshAll();
      return;
    }
    if (['slot_changed', 'candidate_changed', 'submission', 'submission_removed', 'evaluation', 'directory_changed'].includes(m.event)) {
      refreshAll();
    }
  });
  const d = dash.data || {};
  const activeSlotIds = Array.isArray(slotsReq.data?.slots)
    ? new Set(slotsReq.data.slots.map((s) => s.id))
    : null;
  const merged = [...feed.filter((t) => t.severity !== 'INFO' && t.severity !== 'LOW'), ...((recent.data?.telemetry) || [])];
  const seen = new Set();
  const events = merged.filter((t) => {
    if (activeSlotIds && t.slot_id && !activeSlotIds.has(t.slot_id)) return false;
    return t.id ? (seen.has(t.id) ? false : seen.add(t.id)) : true;
  }).slice(0, 40);

  const isSuperAdmin = user?.role === 'SUPER_ADMIN';

  return (
    <div className="f-page">
      <div className="f-page-head">
        <div>
          <h1>{isSuperAdmin ? 'System-Wide Dashboard' : 'Faculty Dashboard'}</h1>
          <p>{isSuperAdmin ? 'Institutional analytics and live overview of all examination slots across all departments.' : 'Live overview of your examinations running right now.'}</p>
        </div>
      </div>
      <div className="f-stats">
        <Stat icon={Radio} label="Live exams" value={d.slots_live ?? '—'} tone="green" hint={`${d.slots_draft ?? 0} draft · ${d.slots_completed ?? 0} completed`} />
        <Stat icon={Users} label="Candidates writing" value={d.candidates_live ?? '—'} tone="blue" />
        <Stat icon={Wifi} label="Browsers online" value={d.candidates_online ?? '—'} tone="cyan" />
        <Stat icon={CheckCircle2} label="Submitted (live exams)" value={d.submissions_live ?? '—'} tone="violet" />
        <Stat icon={Lock} label="Locked workstations" value={d.locked_live ?? '—'} tone="red" />
        <Stat icon={AlertTriangle} label="Anomalies (last hour)" value={d.anomalies_last_hour ?? '—'} tone="amber" hint={`${d.critical_last_hour ?? 0} critical`} />
      </div>

      <div className="f-two-col">
        <section className="f-card">
          <div className="f-card-head"><h3><CalendarClock size={17} /> Live exam slots</h3><button className="f-link" onClick={() => go('slots')}>All slots <ArrowRight size={14} /></button></div>
          {(d.live_slots || []).length === 0 ? <Empty text="No exam is live right now." /> : (
            <div className="f-table-wrap">
              <table className="f-table">
                <thead><tr><th>Subject / Exam</th><th>Faculty in charge</th><th>Writing</th><th>Submitted</th><th>Anomalies</th><th /></tr></thead>
                <tbody>
                  {d.live_slots.map((s) => (
                    <tr key={s.id} className="clickable" onClick={() => go('slots', s.id, 'monitor')}>
                      <td><b>{s.subject_name}</b><div className="f-sub mono">{s.exam_lab_id}</div></td>
                      <td>{s.faculty_in_charge}</td>
                      <td>{s.active_candidates}/{s.total_candidates}</td>
                      <td>{s.submitted_candidates}</td>
                      <td className={Number(s.total_violations) ? 'warn' : ''}>{s.total_violations}</td>
                      <td><StatusBadge status={s.status} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
        <section className="f-card">
          <div className="f-card-head"><h3><ShieldAlert size={17} /> Live anomaly feed</h3><button className="f-link" onClick={() => go('anomalies')}>Open radar <ArrowRight size={14} /></button></div>
          {events.length === 0 ? <Empty text="No anomalies reported." /> : (
            <div className="f-feed">
              {events.map((t, idx) => (
                <div key={t.id || `${t.timestamp || ''}-${t.roll_number || ''}-${idx}`} className="f-feed-item" onClick={() => go('slots', t.slot_id, 'monitor')}>
                  <Sev s={t.severity} />
                  <div><b>{t.roll_number}</b> {t.student_name && <span className="f-muted">{t.student_name}</span>}<div className="f-sub">{t.details?.label || t.event_type} — {t.details?.detail}</div></div>
                  <span className="f-sub">{fmtTime(t.timestamp)}</span>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
