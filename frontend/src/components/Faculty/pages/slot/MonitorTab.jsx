import React, { useEffect, useMemo, useState } from 'react';
import {
  Search, Megaphone, TimerReset, Lock, Unlock, ShieldCheck, ShieldOff, Wifi, WifiOff,
  AlertTriangle, Users, Radio, CheckCircle2, UserX, Camera, LayoutGrid, List, RefreshCw, Send,
  Volume2, VolumeX,
} from 'lucide-react';
import { CandidateStatus, SetBadge, Stat, Empty, Modal, AuthImage } from '../../common';
import { useAsync, useToast, fmtClock, timeAgo, useThrottled } from '../../facultyUtils';
import CandidateDrawer from '../../CandidateDrawer';
import { facultyApi } from '../../../../services/api';
import { useLiveEvent } from '../../../../hooks/useFacultySocket';

const riskScore = (c) => (c.is_locked ? 1000 : 0) + (c.critical_violations || 0) * 50 + (c.violation_points || 0) * 5 + (c.status === 'ACTIVE' && !c.online ? 100 : 0);

const getRiskInfo = (c) => {
  if (c.status === 'SUBMITTED') return { label: 'Submitted', className: 'risk-done' };
  if (c.is_locked) return { label: 'Locked', className: 'risk-critical' };
  if ((c.critical_violations || 0) > 0 || (c.violation_points || 0) >= 20) return { label: 'Critical Risk', className: 'risk-critical' };
  if ((c.violation_points || 0) > 0 || c.focus === false) return { label: 'Flagged', className: 'risk-high' };
  if (c.status === 'ACTIVE' && !c.online) return { label: 'Offline', className: 'risk-medium' };
  if (c.status === 'ACTIVE') return { label: 'Normal', className: 'risk-normal' };
  return { label: 'Not Started', className: 'risk-done' };
};

const FILTERS = [
  ['ALL', 'All'],
  ['FLAGGED', 'Flagged / Anomalies'],
  ['ONLINE', 'Online'],
  ['LOCKED', 'Locked'],
  ['SUBMITTED', 'Submitted'],
];

const SharedMonitorClockContext = React.createContext(() => Date.now());

function MonitorCardClock({ started, stopped, remainingSeconds, isPaused, fetchedAt }) {
  const sharedNow = React.useContext(SharedMonitorClockContext);
  if (!started) return null;
  const elapsed = Math.max(0, (sharedNow - fetchedAt) / 1000);
  const remaining = stopped ? (remainingSeconds || 0) : Math.max(0, (remainingSeconds || 0) - (isPaused ? 0 : elapsed));
  return <span className={`f-cand-time ${remaining < 600 ? 'low' : ''}`}>{fmtClock(remaining)}</span>;
}

export default function MonitorTab({ slot, focusRoll, go, editor, user }) {
  const toast = useToast();
  const { data, reload, loading, fetchedAt } = useAsync(() => facultyApi.candidates(slot.id), [slot.id], { interval: 45000 });
  const [sharedNow, setSharedNow] = useState(() => Date.now());
  useEffect(() => {
    if (['COMPLETED', 'ARCHIVED', 'DELETED'].includes(slot?.status)) return undefined;
    const t = setInterval(() => setSharedNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [slot?.status]);
  const [baseSnapTime, setBaseSnapTime] = useState(() => Date.now());
  const [snapTimes, setSnapTimes] = useState({});
  const [snapErrors, setSnapErrors] = useState({});
  const [viewMode, setViewMode] = useState('webcam'); // 'webcam' | 'compact'
  const [q, setQ] = useState('');
  const [status, setStatus] = useState('ALL');
  const [set, setSet] = useState('ALL');
  const [sort, setSort] = useState('risk');
  const [open, setOpen] = useState(null);
  const activeRoll = open ?? focusRoll ?? null;
  const [broadcast, setBroadcast] = useState(false);
  const [msg, setMsg] = useState('');
  const [broadcastAudio, setBroadcastAudio] = useState(false);
  const [extendAll, setExtendAll] = useState(false);
  const [mins, setMins] = useState(10);
  const [flash, setFlash] = useState({});
  const [deltas, setDeltas] = useState({});
  const [lockAllModal, setLockAllModal] = useState(false);
  const [lockAllReason, setLockAllReason] = useState('Protocol freeze ordered by invigilator');
  const serverMapRef = React.useRef({});

  useEffect(() => {
    const map = {};
    (data?.candidates || []).forEach((c) => { map[c.roll_number] = c; });
    serverMapRef.current = map;
  }, [data]);

  // Quick action modals
  const [warnCand, setWarnCand] = useState(null);
  const [warnText, setWarnText] = useState('');
  const [warnAudio, setWarnAudio] = useState(false);
  const [lockCand, setLockCand] = useState(null);
  const [lockReason, setLockReason] = useState('');
  const [actionBusy, setActionBusy] = useState(false);

  const refresh = useThrottled(async () => {
    const startedAt = Date.now();
    await reload();
    setDeltas((prev) => {
      const next = {};
      for (const [k, v] of Object.entries(prev)) {
        if ((v._deltaAt || 0) >= startedAt) next[k] = v;
      }
      return next;
    });
  }, 600);
  const bgRefresh = useThrottled(async () => {
    const startedAt = Date.now();
    await reload();
    setDeltas((prev) => {
      const next = {};
      for (const [k, v] of Object.entries(prev)) {
        if ((v._deltaAt || 0) >= startedAt) next[k] = v;
      }
      return next;
    });
  }, 12000);
  const flashTimersRef = React.useRef({});

  useEffect(() => () => {
    Object.values(flashTimersRef.current).forEach((id) => clearTimeout(id));
    flashTimersRef.current = {};
  }, []);

  // Periodic photo refresh for webcam grid every 30 seconds
  useEffect(() => {
    if (['COMPLETED', 'ARCHIVED', 'DELETED'].includes(slot?.status)) return undefined;
    const t = setInterval(() => {
      setBaseSnapTime(Date.now());
      setSnapTimes({});
      setSnapErrors({});
    }, 30000);
    return () => clearInterval(t);
  }, [slot?.status]);

  useLiveEvent((m) => {
    if (m.event === 'directory_changed') {
      refresh();
      return;
    }
    if (m.slot_id !== slot.id) return;
    if (m.event === 'slot_changed' && m.status === 'DELETED') return;

    if (m.event === 'presence' && m.roll_number) {
      setDeltas((prev) => ({
        ...prev,
        [m.roll_number]: {
          ...(prev[m.roll_number] || {}),
          _deltaAt: Date.now(),
          online: m.online !== undefined ? m.online : prev[m.roll_number]?.online,
          agent_online: m.agent_online !== undefined ? m.agent_online : prev[m.roll_number]?.agent_online,
          ...(m.focus !== undefined ? { focus: !!m.focus } : {}),
          last_activity_secs: m.online ? 0 : prev[m.roll_number]?.last_activity_secs,
        },
      }));
    } else if (m.event === 'telemetry' && m.telemetry) {
      const t = m.telemetry;
      const r = t.roll_number;
      const isAnom = t.is_anomaly !== undefined ? !!t.is_anomaly : (t.severity !== 'INFO' || Number(t.points || 0) > 0);
      if (Number(t.points || 0) > 0 || isAnom) {
        setFlash((f) => ({ ...f, [r]: Date.now() }));
        if (flashTimersRef.current[r]) clearTimeout(flashTimersRef.current[r]);
        flashTimersRef.current[r] = setTimeout(() => {
          setFlash((f) => {
            if (!f[r]) return f;
            const next = { ...f };
            delete next[r];
            return next;
          });
        }, 4000);
      }
      const pts = Number(t.points || 0);
      const isCrit = t.severity === 'CRITICAL';
      const isLockEvt = t.event_type === 'AUTO_LOCKED' || t.event_type === 'FACULTY_LOCK';
      const isUnlockEvt = t.event_type === 'FACULTY_UNLOCK' || t.event_type === 'IN_PERSON_WORKSTATION_UNLOCKED';
      setDeltas((prev) => {
        const cur = prev[r] || {};
        const base = serverMapRef.current[r] || {};
        const basePts = cur.violation_points !== undefined ? cur.violation_points : Number(base.violation_points || 0);
        const baseCrit = cur.critical_violations !== undefined ? cur.critical_violations : Number(base.critical_violations || 0);
        const baseTot = cur.total_violations !== undefined ? cur.total_violations : Number(base.total_violations || 0);
        const nextLocked = t.is_locked !== undefined ? !!t.is_locked : (isLockEvt ? true : isUnlockEvt ? false : (t.locked !== undefined ? t.locked : (cur.is_locked !== undefined ? cur.is_locked : base.is_locked)));
        const nextPts = t.violation_points !== undefined ? Number(t.violation_points) : (isUnlockEvt ? 0 : basePts + pts);
        const nextTot = t.total_violations !== undefined ? Number(t.total_violations) : (baseTot + (isAnom ? 1 : 0));
        const nextCrit = t.critical_violations !== undefined ? Number(t.critical_violations) : (baseCrit + (isCrit ? 1 : 0));
        return {
          ...prev,
          [r]: {
            ...cur,
            _deltaAt: Date.now(),
            violation_points: nextPts,
            critical_violations: nextCrit,
            total_violations: nextTot,
            total_anomalies: nextTot,
            risk_score: t.risk_score !== undefined ? t.risk_score : cur.risk_score,
            risk_level: t.risk_level !== undefined ? t.risk_level : cur.risk_level,
            is_locked: nextLocked,
            last_event_at: t.timestamp || new Date().toISOString(),
          },
        };
      });
    } else if (m.event === 'draft_saved' && m.roll_number) {
      setDeltas((prev) => ({
        ...prev,
        [m.roll_number]: {
          ...(prev[m.roll_number] || {}),
          _deltaAt: Date.now(),
          last_activity_secs: 0,
          total_draft_files: m.total_draft_files ?? prev[m.roll_number]?.total_draft_files ?? m.files?.length,
        },
      }));
    } else if (m.event === 'submission' && m.roll_number) {
      setDeltas((prev) => ({
        ...prev,
        [m.roll_number]: {
          ...(prev[m.roll_number] || {}),
          _deltaAt: Date.now(),
          status: 'SUBMITTED',
          has_submitted: true,
          online: false,
          agent_online: false,
          is_locked: false,
          is_paused: false,
          submit_mode: m.mode || 'MANUAL',
          submission_time: new Date().toISOString(),
        },
      }));
    } else if (m.event === 'submission_removed' && m.roll_number) {
      setDeltas((prev) => ({
        ...prev,
        [m.roll_number]: {
          ...(prev[m.roll_number] || {}),
          _deltaAt: Date.now(),
          status: 'ACTIVE',
          has_submitted: false,
          submission_time: null,
        },
      }));
    } else if (m.event === 'candidate_changed' && m.roll_number) {
      setDeltas((prev) => ({
        ...prev,
        [m.roll_number]: {
          ...(prev[m.roll_number] || {}),
          _deltaAt: Date.now(),
          ...(m.status ? { status: m.status } : {}),
          ...(m.online !== undefined ? { online: m.online } : {}),
          ...(m.agent_online !== undefined ? { agent_online: m.agent_online } : {}),
          ...(m.is_locked !== undefined ? { is_locked: m.is_locked } : {}),
          ...(m.is_paused !== undefined ? { is_paused: m.is_paused } : {}),
        },
      }));
    } else if (m.event === 'candidate_snapshot_updated') {
      if (m.roll_number) {
        const ts = Date.now();
        setSnapTimes((prev) => ({ ...prev, [m.roll_number]: ts }));
        setSnapErrors((prev) => (prev[m.roll_number] ? { ...prev, [m.roll_number]: false } : prev));
      } else {
        setBaseSnapTime(Date.now());
        setSnapErrors({});
      }
    }

    if (['slot_changed', 'candidate_changed', 'submission', 'submission_removed', 'evaluation', 'candidate_warned', 'incident_reported'].includes(m.event)) {
      refresh();
    } else if (m.event === 'telemetry') {
      bgRefresh();
    }
  }, [slot.id]);

  const cands = useMemo(() => {
    const serverList = data?.candidates || [];
    if (!Object.keys(deltas).length) return serverList;
    return serverList.map((c) => {
      const d = deltas[c.roll_number];
      return d ? { ...c, ...d } : c;
    });
  }, [data?.candidates, deltas]);

  const list = useMemo(() => {
    const f = cands.filter((c) => {
      if (set !== 'ALL' && c.assigned_set !== set) return false;
      if (status === 'ONLINE' && !c.online) return false;
      if (status === 'OFFLINE' && !(c.status === 'ACTIVE' && !c.online)) return false;
      if (status === 'LOCKED' && !c.is_locked) return false;
      if (status === 'FLAGGED' && (c.status === 'SUBMITTED' || !(c.violation_points > 0 || c.focus === false))) return false;
      if (['REGISTERED', 'ACTIVE', 'SUBMITTED'].includes(status) && c.status !== status) return false;
      return !q || `${c.roll_number} ${c.full_name}`.toLowerCase().includes(q.toLowerCase());
    });
    return f.sort((a, b) => {
      // 1. Blocked/Locked candidates ALWAYS float to the very top for immediate invigilator action
      const aLocked = !!(a.is_locked || a.status === 'LOCKED' || a.status === 'BLOCKED');
      const bLocked = !!(b.is_locked || b.status === 'LOCKED' || b.status === 'BLOCKED');
      if (aLocked !== bLocked) return aLocked ? -1 : 1;

      // 2. Sort mode handling
      if (sort === 'risk') {
        const rDiff = riskScore(b) - riskScore(a);
        if (rDiff !== 0) return rDiff;
        const vDiff = (b.violation_points || 0) - (a.violation_points || 0);
        if (vDiff !== 0) return vDiff;
      } else if (sort === 'time') {
        const tDiff = (a.timing?.remaining_seconds ?? 1e9) - (b.timing?.remaining_seconds ?? 1e9);
        if (tDiff !== 0) return tDiff;
      }

      // 3. Active writing candidates appear before unstarted/submitted
      const aActive = a.status === 'ACTIVE' || a.online;
      const bActive = b.status === 'ACTIVE' || b.online;
      if (aActive !== bActive) return aActive ? -1 : 1;

      // 4. Completed/submitted candidates appear at the very bottom
      const aDone = a.status === 'SUBMITTED';
      const bDone = b.status === 'SUBMITTED';
      if (aDone !== bDone) return aDone ? 1 : -1;

      return a.roll_number.localeCompare(b.roll_number);
    });
  }, [cands, q, status, set, sort]);

  const counts = {
    total: cands.length,
    writing: cands.filter((c) => c.status === 'ACTIVE').length,
    online: cands.filter((c) => c.online).length,
    offline: cands.filter((c) => c.status === 'ACTIVE' && !c.online).length,
    flagged: cands.filter((c) => c.status !== 'SUBMITTED' && ((c.violation_points || 0) > 0 || c.focus === false)).length,
    submitted: cands.filter((c) => c.status === 'SUBMITTED').length,
    locked: cands.filter((c) => c.is_locked).length,
    absent: cands.filter((c) => c.status === 'REGISTERED').length,
  };

  const quick = async (c, action, body) => {
    try {
      await facultyApi.cand(slot.id, c.roll_number, action, body);
      toast(`${c.roll_number}: ${action} done`, 'success');
      reload();
    } catch (e) {
      toast(e.message, 'error');
    }
  };

  const submitQuickWarn = async () => {
    if (!warnCand || !warnText.trim()) return;
    setActionBusy(true);
    try {
      await facultyApi.candWarn(slot.id, warnCand.roll_number, warnText.trim(), warnAudio);
      toast(`Warning dispatched to ${warnCand.roll_number}`, 'success');
      setWarnCand(null);
      setWarnText('');
      setWarnAudio(false);
      reload();
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setActionBusy(false);
    }
  };

  const submitQuickLock = async () => {
    if (!lockCand) return;
    setActionBusy(true);
    try {
      await facultyApi.cand(slot.id, lockCand.roll_number, 'lock', { reason: lockReason.trim() || 'Locked by invigilator' });
      toast(`${lockCand.roll_number} workstation locked`, 'success');
      setLockCand(null);
      setLockReason('');
      reload();
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setActionBusy(false);
    }
  };

  const sendBroadcast = async () => {
    setActionBusy(true);
    try {
      await facultyApi.broadcast(slot.id, msg, broadcastAudio);
      toast('Message sent to all candidates.', 'success');
      setBroadcast(false);
      setMsg('');
      setBroadcastAudio(false);
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setActionBusy(false);
    }
  };

  const doExtendAll = async () => {
    const parsed = Number(mins);
    if (!Number.isFinite(parsed) || parsed === 0) {
      toast('Enter a non-zero number of minutes.', 'error');
      return;
    }
    setActionBusy(true);
    try {
      const r = await facultyApi.extendAll(slot.id, parsed);
      toast(`Time changed by ${parsed} min for ${r.updated} candidate(s).`, 'success');
      setExtendAll(false);
      reload();
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setActionBusy(false);
    }
  };

  const doLockAll = async () => {
    setActionBusy(true);
    try {
      const res = await facultyApi.lockAll(slot.id, lockAllReason.trim());
      toast(`Locked ${res.locked_count ?? 'all'} active workstation(s)`, 'success');
      setLockAllModal(false);
      reload();
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      setActionBusy(false);
    }
  };

  return (
    <div>
      <div className="f-stats compact">
        <Stat icon={Users} label="Enrolled" value={counts.total} tone="slate" />
        <Stat icon={Radio} label="Writing" value={counts.writing} tone="blue" />
        <Stat icon={Wifi} label="Online now" value={counts.online} tone="green" />
        <Stat icon={AlertTriangle} label="Flagged / At Risk" value={counts.flagged} tone="amber" />
        <Stat icon={Lock} label="Locked" value={counts.locked} tone="red" />
        <Stat icon={CheckCircle2} label="Submitted" value={counts.submitted} tone="violet" />
        <Stat icon={WifiOff} label="Disconnected" value={counts.offline} tone="red" />
        <Stat icon={UserX} label="Not started" value={counts.absent} tone="slate" />
      </div>

      <div className="f-toolbar">
        <div className="f-toolbar-left" style={{ flexWrap: 'wrap', gap: 8 }}>
          <div className="f-segment">
            {FILTERS.map(([k, label]) => (
              <button
                key={k}
                className={status === k ? 'on' : ''}
                onClick={() => setStatus(k)}
              >
                {label}
                {k === 'FLAGGED' && counts.flagged > 0 && <i style={{ marginLeft: 4, background: '#ef4444', color: '#fff', borderRadius: 999, padding: '1px 6px', fontSize: '.7rem' }}>{counts.flagged}</i>}
                {k === 'LOCKED' && counts.locked > 0 && <i style={{ marginLeft: 4, background: '#dc2626', color: '#fff', borderRadius: 999, padding: '1px 6px', fontSize: '.7rem' }}>{counts.locked}</i>}
              </button>
            ))}
          </div>

          <select value={set} onChange={(e) => setSet(e.target.value)}>
            <option value="ALL">All sets</option>
            {(slot.set_codes || []).map((s) => <option key={s} value={s}>{s.replace('_', ' ')}</option>)}
          </select>

          <select value={sort} onChange={(e) => setSort(e.target.value)}>
            <option value="risk">Sort: highest risk</option>
            <option value="roll">Sort: roll number</option>
            <option value="time">Sort: least time left</option>
          </select>

          <div className="f-segment">
            <button
              className={viewMode === 'webcam' ? 'on' : ''}
              onClick={() => setViewMode('webcam')}
              title="Webcam proctoring grid with real-time video snapshots"
            >
              <LayoutGrid size={13} /> Webcams
            </button>
            <button
              className={viewMode === 'compact' ? 'on' : ''}
              onClick={() => setViewMode('compact')}
              title="Compact candidate cards"
            >
              <List size={13} /> Compact
            </button>
          </div>
        </div>

        <div className="f-toolbar-right">
          <button className="f-btn sm" onClick={() => { reload(); toast('Monitor refreshed', 'info'); }} title="Refresh live student cards">
            <RefreshCw size={13} /> Refresh
          </button>
          {viewMode === 'webcam' && (
            <button className="f-btn sm" onClick={() => { setBaseSnapTime(Date.now()); setSnapTimes({}); setSnapErrors({}); }} title="Refresh all webcam frames">
              <Camera size={13} /> Webcams
            </button>
          )}
          {slot.status === 'LAUNCHED' && (
            <>
              <button className="f-btn sm" onClick={() => { setBroadcastAudio(false); setBroadcast(true); }}><Megaphone size={14} /> Message all</button>
              <button className="f-btn sm" onClick={() => setExtendAll(true)}><TimerReset size={14} /> Time for all</button>
              <button
                className="f-btn sm f-btn-danger"
                onClick={() => { setLockAllReason('Protocol freeze ordered by invigilator'); setLockAllModal(true); }}
                title="Lock all active student workstations immediately"
              >
                <Lock size={14} /> Lock All
              </button>
            </>
          )}
          <div className="f-search"><Search size={15} /><input placeholder="Roll or name…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        </div>
      </div>

      {loading && !data ? (
        <div className="f-center-pad"><div className="spinner" /></div>
      ) : list.length === 0 ? (
        <Empty text="No candidates match the selected filters." />
      ) : (
        <SharedMonitorClockContext.Provider value={sharedNow}>
          <div className="f-cand-grid" style={viewMode === 'webcam' ? { gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))' } : {}}>
          {list.map((c) => {
            const stopped = slot?.status === 'COMPLETED' || c.status === 'SUBMITTED' || !!c.timing?.stopped;
            const hot = !!flash[c.roll_number];
            const offline = c.status === 'ACTIVE' && !c.online;
            const riskInfo = getRiskInfo(c);

            return (
              <div
                key={c.roll_number}
                className={`f-cand ${c.is_locked ? 'locked' : ''} ${offline ? 'offline' : ''} ${hot ? 'flash' : ''} ${c.status === 'SUBMITTED' ? 'done' : ''}`}
                onClick={() => setOpen(c.roll_number)}
              >
                <div className="f-cand-top">
                  <span className={`dot ${c.online ? 'dot-on' : c.status === 'ACTIVE' ? 'dot-off' : 'dot-idle'}`} title={c.online ? 'Browser connected' : 'Browser not connected'} />
                  <b className="mono">{c.roll_number}</b>
                  <SetBadge set={c.assigned_set} />
                  <span title={c.agent_online ? 'Security agent heartbeat OK' : 'Agent offline'} className={`f-agent ${c.agent_online ? 'on' : slot.require_agent && c.status === 'ACTIVE' ? 'bad' : ''}`}>
                    {c.agent_online ? <ShieldCheck size={14} /> : <ShieldOff size={14} />}
                  </span>
                </div>

                <div className="f-cand-name" style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                  {c.profile_pic_b64 && (
                    <img
                      src={c.profile_pic_b64}
                      alt={c.full_name}
                      style={{ width: 20, height: 20, borderRadius: '50%', objectFit: 'cover', border: '1px solid #cbd5e1', flexShrink: 0 }}
                    />
                  )}
                  <span style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>{c.full_name}</span>
                </div>

                {viewMode === 'webcam' && (
                  <div className="f-cand-thumb">
                    {c.status === 'REGISTERED' && !c.login_count ? (
                      <div className="thumb-fallback" style={{ display: 'flex' }}>
                        <Camera size={26} style={{ opacity: 0.5 }} />
                        <span>Not logged in yet</span>
                      </div>
                    ) : (
                      <>
                        {snapErrors[c.roll_number] ? (
                          <div className="thumb-fallback" style={{ display: 'flex' }}>
                            <Camera size={26} style={{ opacity: 0.5 }} />
                            <span>Webcam feed waiting</span>
                          </div>
                        ) : (
                          <AuthImage
                            loading="lazy"
                            key={`${c.roll_number}-${snapTimes[c.roll_number] || baseSnapTime}`}
                            path={facultyApi.candSnapshotUrl(slot.id, c.roll_number, 'latest', snapTimes[c.roll_number] || baseSnapTime)}
                            alt={c.roll_number}
                            onLoad={() => setSnapErrors((prev) => (prev[c.roll_number] ? { ...prev, [c.roll_number]: false } : prev))}
                            onError={() => setSnapErrors((prev) => ({ ...prev, [c.roll_number]: true }))}
                          />
                        )}
                      </>
                    )}
                    <span className={`f-risk-badge ${riskInfo.className}`}>
                      {riskInfo.label}
                    </span>
                  </div>
                )}

                <div className="f-cand-mid" style={{ justifyContent: 'space-between' }}>
                  <CandidateStatus c={c} />
                  {c.status === 'ACTIVE' && c.online && c.focus === false ? (
                    <span className="focus-pill lost" title="Candidate browser window lost focus">
                      <AlertTriangle size={11} /> Lost Focus
                    </span>
                  ) : c.status === 'ACTIVE' && c.online ? (
                    <span className="focus-pill ok" title="Candidate actively focused on exam window">
                      In Focus
                    </span>
                  ) : null}
                  {c.timing?.started && c.status === 'ACTIVE' && (
                    <MonitorCardClock
                      started={c.timing.started}
                      stopped={stopped}
                      remainingSeconds={c.timing.remaining_seconds}
                      isPaused={c.is_paused}
                      fetchedAt={fetchedAt}
                    />
                  )}
                  {c.status === 'SUBMITTED' && c.score != null && (
                    <span className="f-cand-time">{c.score}/{c.max_score}</span>
                  )}
                </div>

                <div className="f-cand-foot">
                  <span className={c.violation_points > 0 ? (c.critical_violations > 0 ? 'crit' : 'warn') : ''}>
                    <AlertTriangle size={12} /> {c.violation_points || 0} pts · {c.total_violations || 0} ev
                  </span>
                  <span>{c.last_seen_at ? timeAgo(c.last_seen_at) : '—'}</span>
                </div>

                {slot.status === 'LAUNCHED' && (() => {
                  const candInExam = ['ACTIVE', 'IN_PROGRESS', 'PAUSED'].includes(c.status);
                  const candConcluded = c.status === 'SUBMITTED' || c.status === 'EVALUATED' || c.status === 'GRADED' || c.status === 'FORCE_SUBMITTED';
                  const actionsDisabled = candConcluded || !candInExam;
                  const disabledTitle = candConcluded
                    ? 'Workstation actions disabled: Examination concluded'
                    : 'Workstation actions disabled: Student has not started the examination yet';
                  return (
                    <div className="f-proctor-card-actions" onClick={(e) => e.stopPropagation()}>
                      <button
                        className={`f-btn sm f-btn-warning ${actionsDisabled ? 'banned' : ''}`}
                        disabled={actionsDisabled}
                        style={actionsDisabled ? { cursor: 'not-allowed', opacity: 0.55 } : {}}
                        title={actionsDisabled ? disabledTitle : 'Send instant warning alert to student screen'}
                        onClick={actionsDisabled ? undefined : () => {
                          setWarnCand(c);
                          setWarnText('Please keep your eyes focused on your screen and avoid suspicious gestures.');
                          setWarnAudio(false);
                        }}
                      >
                        <AlertTriangle size={12} /> Warn
                      </button>

                      {c.is_locked ? (
                        <button
                          className={`f-btn sm f-btn-success ${actionsDisabled ? 'banned' : ''}`}
                          disabled={actionsDisabled}
                          style={actionsDisabled ? { cursor: 'not-allowed', opacity: 0.55 } : {}}
                          title={actionsDisabled ? disabledTitle : 'Unlock workstation'}
                          onClick={actionsDisabled ? undefined : () => quick(c, 'unlock')}
                        >
                          <Unlock size={12} /> Unlock
                        </button>
                      ) : (
                        <button
                          className={`f-btn sm f-btn-danger ${actionsDisabled ? 'banned' : ''}`}
                          disabled={actionsDisabled}
                          style={actionsDisabled ? { cursor: 'not-allowed', opacity: 0.55 } : {}}
                          title={actionsDisabled ? disabledTitle : 'Lock workstation with custom reason'}
                          onClick={actionsDisabled ? undefined : () => {
                            setLockCand(c);
                            setLockReason('Suspicious activity observed by proctor');
                          }}
                        >
                          <Lock size={12} /> Lock
                        </button>
                      )}
                    </div>
                  );
                })()}
              </div>
            );
          })}
          </div>
        </SharedMonitorClockContext.Provider>
      )}

      {activeRoll && (
        <CandidateDrawer
          slot={slot}
          roll={activeRoll}
          onClose={() => { setOpen(null); if (focusRoll) go('slots', slot.id, 'monitor'); }}
          onChanged={reload}
          editor={editor}
          user={user}
        />
      )}

      {warnCand && (
        <Modal
          title={`Send Official Warning to ${warnCand.roll_number}`}
          subtitle="Appears on the candidate's screen. Delivery mode: Text Only (default) or Text + Voice."
          onClose={() => { setWarnCand(null); setWarnText(''); setWarnAudio(false); }}
          width={520}
          footer={
            <>
              <button
                type="button"
                className={`f-btn ${warnAudio ? 'f-btn-primary' : ''}`}
                onClick={() => setWarnAudio((v) => !v)}
                aria-pressed={warnAudio}
                title={warnAudio ? 'Text + Voice: Visual warning + voice announcement on Windows & Mac student screens' : 'Text Only (default): Visual warning only, no voice'}
              >
                {warnAudio ? <Volume2 size={15} /> : <VolumeX size={15} />}
                <span>{warnAudio ? 'Text + Voice' : 'Text Only'}</span>
              </button>
              <button className="f-btn" onClick={() => { setWarnCand(null); setWarnText(''); setWarnAudio(false); }}>Cancel</button>
              <button className="f-btn f-btn-primary" disabled={actionBusy || !warnText.trim()} onClick={submitQuickWarn}>
                <Send size={14} /> Send Official Warning
              </button>
            </>
          }
        >
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <label style={{ fontSize: '.85rem', fontWeight: 600 }}>Candidate: {warnCand.full_name} ({warnCand.roll_number})</label>
            <textarea
              className="f-textarea"
              rows={4}
              autoFocus
              value={warnText}
              onChange={(e) => setWarnText(e.target.value)}
              placeholder="e.g. Warning: Multiple screen focus losses detected. Remain on your exam window."
            />
          </div>
        </Modal>
      )}

      {lockCand && (
        <Modal
          title={`Lock Workstation for ${lockCand.roll_number}?`}
          subtitle="The candidate's workstation will freeze immediately and display this custom reason."
          onClose={() => { setLockCand(null); setLockReason(''); }}
          width={480}
          footer={
            <>
              <button className="f-btn" onClick={() => { setLockCand(null); setLockReason(''); }}>Cancel</button>
              <button className="f-btn f-btn-danger" disabled={actionBusy} onClick={submitQuickLock}>
                <Lock size={14} /> Lock Workstation Now
              </button>
            </>
          }
        >
          <label className="f-field">
            <span>Reason (displayed to candidate)</span>
            <input
              className="f-input"
              autoFocus
              value={lockReason}
              onChange={(e) => setLockReason(e.target.value)}
              placeholder="e.g. Suspicious movements / unauthorized materials detected"
            />
          </label>
        </Modal>
      )}

      {broadcast && (
        <Modal
          title="Message every candidate"
          subtitle="Appears instantly on all screens in this exam. Delivery mode: Text Only (default) or Text + Voice."
          onClose={() => { setBroadcast(false); setBroadcastAudio(false); }}
          closeDisabled={actionBusy}
          width={520}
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
              <button className="f-btn" disabled={actionBusy} onClick={() => { setBroadcast(false); setBroadcastAudio(false); }}>Cancel</button>
              <button className="f-btn f-btn-primary" disabled={actionBusy || !msg.trim()} onClick={sendBroadcast}>
                <Megaphone size={14} /> Send
              </button>
            </>
          }
        >
          <textarea
            className="f-textarea"
            rows={4}
            autoFocus
            value={msg}
            onChange={(e) => setMsg(e.target.value)}
            placeholder="e.g. Q2: assume the input array is non-empty."
          />
        </Modal>
      )}

      {extendAll && (
        <Modal
          title="Change time for all candidates"
          subtitle="Applies to every candidate who has not submitted. Use a negative number to reduce."
          onClose={() => setExtendAll(false)}
          closeDisabled={actionBusy}
          width={460}
          footer={
            <>
              <button className="f-btn" disabled={actionBusy} onClick={() => setExtendAll(false)}>Cancel</button>
              <button className="f-btn f-btn-primary" disabled={actionBusy} onClick={doExtendAll}>Apply</button>
            </>
          }
        >
          <div className="f-inline">
            <input type="number" className="f-input" value={mins} onChange={(e) => setMins(e.target.value)} style={{ width: 120 }} /> minutes
          </div>
        </Modal>
      )}

      {lockAllModal && (
        <Modal
          title="EMERGENCY: Lock All Active Workstations?"
          subtitle="This immediately blocks the screen for every student currently active in this exam hall. Their work is safely preserved."
          onClose={() => setLockAllModal(false)}
          closeDisabled={actionBusy}
          width={520}
          footer={
            <>
              <button className="f-btn" disabled={actionBusy} onClick={() => setLockAllModal(false)}>Cancel</button>
              <button className="f-btn f-btn-danger" disabled={actionBusy} onClick={doLockAll}>
                Lock All Workstations Now
              </button>
            </>
          }
        >
          <label className="f-field">
            <span>Lockout reason shown to students</span>
            <input
              className="f-input"
              value={lockAllReason}
              onChange={(e) => setLockAllReason(e.target.value)}
              placeholder="e.g. Invigilator inspection / protocol freeze"
            />
          </label>
        </Modal>
      )}
    </div>
  );
}
