import React, { useMemo, useState } from 'react';
import { Search, Lock, Eye, Download } from 'lucide-react';
import { Sev, SetBadge, Empty } from './common';
import { fmtTime, SEVERITIES } from './facultyUtils';

function toCsv(rows) {
  const head = ['Time', 'Exam', 'Roll', 'Name', 'Set', 'Event', 'Severity', 'Points', 'Source', 'Detail', 'IP'];
  const esc = (v) => {
    let s = String(v ?? '');
    if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
    return `"${s.replace(/"/g, '""')}"`;
  };
  return [head, ...rows.map((t) => [t.timestamp, t.exam_lab_id || t.slot_id, t.roll_number, t.student_name, t.assigned_set, t.event_type, t.severity, t.points, t.source, t.details?.detail, t.client_ip])].map((r) => r.map(esc).join(',')).join('\n');
}

export default function AnomalyTable({ rows, showSlot = false, onLock, onView, live = true, compact = false, slotStatus = '', candidateStatusMap = null, isLockDisabled = null }) {
  const [minSev, setMinSev] = useState('LOW');
  const [type, setType] = useState('ALL');
  const [source, setSource] = useState('ALL');
  const [q, setQ] = useState('');
  const types = useMemo(() => Array.from(new Set(rows.map((r) => r.event_type).filter(Boolean))).sort(), [rows]);
  const minIdx = SEVERITIES.indexOf(minSev);
  const shown = rows.filter((t) => SEVERITIES.indexOf(t.severity) >= minIdx && (type === 'ALL' || t.event_type === type) && (source === 'ALL' || t.source === source)
    && (!q || `${t.roll_number} ${t.student_name} ${t.details?.detail} ${t.event_type} ${t.exam_lab_id || ''}`.toLowerCase().includes(q.toLowerCase())));

  const exportCsv = () => {
    const blob = new Blob([toCsv(shown)], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `anomalies_${new Date().toISOString().slice(0, 19)}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  };

  return (
    <div>
      <div className="f-toolbar">
        <div className="f-toolbar-left">
          <select value={minSev} onChange={(e) => setMinSev(e.target.value)}>{SEVERITIES.map((s) => <option key={s} value={s}>{s === 'INFO' ? 'All severities' : `${s} and above`}</option>)}</select>
          <select value={type} onChange={(e) => setType(e.target.value)}><option value="ALL">All event types</option>{types.map((t) => <option key={t}>{t}</option>)}</select>
          <select value={source} onChange={(e) => setSource(e.target.value)}><option value="ALL">All sources</option><option value="BROWSER">Browser</option><option value="AGENT">OS agent</option><option value="SERVER">Server</option><option value="FACULTY">Faculty</option><option value="INVIGILATOR">Invigilator</option></select>
        </div>
        <div className="f-toolbar-right">
          {live && <span className="f-live-dot"><i className="dot dot-on pulse" /> real-time</span>}
          <div className="f-search"><Search size={15} /><input placeholder="Roll, name, detail…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
          <button className="f-btn sm" onClick={exportCsv}><Download size={14} /> CSV</button>
        </div>
      </div>
      {shown.length === 0 ? <Empty text="No anomalies match." /> : (
        <div className="f-table-wrap">
          <table className="f-table">
            <thead><tr><th>Time</th>{showSlot && <th>Exam</th>}<th>Candidate</th><th>Set</th><th>Event</th><th>Severity</th><th>Pts</th><th>Source</th>{!compact && <th>Detail</th>}<th /></tr></thead>
            <tbody>
              {shown.slice(0, 800).map((t, idx) => {
                const effSlotStatus = String(t.slot_status || slotStatus || '').toUpperCase();
                const mapKey = t.slot_id ? `${t.slot_id}|${t.roll_number}` : '';
                const effCandStatus = String(
                  (candidateStatusMap && ((mapKey && candidateStatusMap[mapKey]) || candidateStatusMap[t.roll_number]))
                  || t.candidate_status
                  || ''
                ).toUpperCase();
                const lockBlockedByRule = typeof isLockDisabled === 'function' ? !!isLockDisabled(t) : false;
                const lockDisabled = lockBlockedByRule
                  || (effSlotStatus && effSlotStatus !== 'LAUNCHED')
                  || (effCandStatus && !['ACTIVE', 'IN_PROGRESS', 'PAUSED'].includes(effCandStatus));
                const lockTitle = lockDisabled
                  ? (effSlotStatus && effSlotStatus !== 'LAUNCHED'
                    ? 'Workstation lock disabled: Examination is not currently LIVE'
                    : 'Workstation lock disabled: Student is not currently in an active examination')
                  : 'Lock workstation';
                return (
                  <tr key={t.id || `${t.timestamp || ''}-${t.roll_number || ''}-${t.event_type || ''}-${idx}`} className={`sev-row-${t.severity}`}>
                    <td className="mono nowrap">{fmtTime(t.timestamp)}</td>
                    {showSlot && <td><span className="mono">{t.exam_lab_id}</span><div className="f-sub">{t.subject_name}</div></td>}
                    <td><b className="mono">{t.roll_number}</b><div className="f-sub">{t.student_name}</div></td>
                    <td>{t.assigned_set && <SetBadge set={t.assigned_set} />}</td>
                    <td><b>{t.details?.label || t.event_type}</b><div className="f-sub mono">{t.event_type}</div></td>
                    <td><Sev s={t.severity} /></td>
                    <td>{t.points > 0 ? <b className="warn">+{t.points}</b> : <span className="f-muted">0</span>}</td>
                    <td><span className="f-tag">{t.source}</span></td>
                    {!compact && (
                      <td className="f-detail">
                        {(t.details?.app_name || t.details?.process) && (
                          <div style={{ fontWeight: 700, fontSize: '.78rem', color: '#b45309', marginBottom: 2 }}>
                            Foreground App: {t.details.app_name || t.details.process}
                            {t.details.window_title ? ` — ${t.details.window_title}` : ''}
                          </div>
                        )}
                        {t.details?.detail}{t.client_ip ? <span className="f-sub"> · {t.client_ip}</span> : null}
                      </td>
                    )}
                    <td className="nowrap">
                      {onView && <button className="f-icon-btn" title="Open candidate" onClick={() => onView(t)}><Eye size={15} /></button>}
                      {onLock && (
                        <button
                          type="button"
                          className={`f-icon-btn danger ${lockDisabled ? 'banned' : ''}`}
                          disabled={lockDisabled}
                          style={lockDisabled ? { opacity: 0.38, cursor: 'not-allowed' } : undefined}
                          title={lockTitle}
                          onClick={lockDisabled ? undefined : () => onLock(t)}
                        >
                          <Lock size={15} />
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
