import React, { useContext, useEffect, useRef, useState } from 'react';
import { Search, Download, Calendar, RotateCcw } from 'lucide-react';
import { Empty } from '../common';
import { useAsync, fmtDateTime, useThrottled, useToast } from '../facultyUtils';
import { facultyApi } from '../../../services/api';
import { LiveContext, useLiveEvent } from '../../../hooks/useFacultySocket';

export default function AuditPage() {
  const toast = useToast();
  const live = useContext(LiveContext);
  const { data, loading, reload, setData } = useAsync(() => facultyApi.audit(1500), [], { interval: 30000 });
  const [q, setQ] = useState('');
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const wasConnectedRef = useRef(!!live?.connected);

  const throttledReload = useThrottled(reload, 800);

  useEffect(() => {
    const isConn = !!live?.connected;
    if (isConn && !wasConnectedRef.current) reload();
    wasConnectedRef.current = isConn;
  }, [live?.connected, reload]);

  useLiveEvent((m) => {
    if (m.event === 'audit_log' && m.audit) {
      const entry = m.audit;
      setData((prev) => {
        const list = prev?.audit || [];
        if (entry.id && list.some((x) => x.id === entry.id)) return prev;
        return { ...(prev || {}), audit: [entry, ...list].slice(0, 1500) };
      });
      throttledReload();
    } else if (['audit_log', 'slot_changed', 'candidate_changed', 'submission', 'submission_removed', 'directory_changed', 'faculty_users_changed', 'branding_updated', 'evaluation', 'subjects_changed'].includes(m.event)) {
      throttledReload();
    }
  });

  const rows = (data?.audit || []).filter((a) => {
    if (q && !`${a.actor} ${a.action} ${a.target} ${a.slot_id} ${a.ip}`.toLowerCase().includes(q.toLowerCase())) return false;
    if (startDate) {
      const itemDate = new Date(a.created_at).getTime();
      const filterStart = new Date(`${startDate}T00:00:00`).getTime();
      if (itemDate < filterStart) return false;
    }
    if (endDate) {
      const itemDate = new Date(a.created_at).getTime();
      const filterEnd = new Date(`${endDate}T23:59:59.999`).getTime();
      if (itemDate > filterEnd) return false;
    }
    return true;
  });

  const exportAuditCsv = () => {
    if (!rows.length) {
      toast('No audit logs to export', 'info');
      return;
    }
    const esc = (v) => {
      let s = String(v ?? '');
      if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
      return `"${s.replace(/"/g, '""')}"`;
    };
    const headers = ['Time', 'Actor', 'Role', 'Action', 'Target', 'Details', 'IP'];
    const csvContent = [headers.join(',')];
    rows.forEach((a) => {
      csvContent.push([
        esc(a.created_at),
        esc(a.actor),
        esc(a.actor_role),
        esc(a.action),
        esc(a.target),
        esc(a.details ? JSON.stringify(a.details) : ''),
        esc(a.ip),
      ].join(','));
    });
    const blob = new Blob([csvContent.join('\r\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const downloadAnchor = document.createElement('a');
    downloadAnchor.href = url;
    downloadAnchor.download = `audit_logs_${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(downloadAnchor);
    downloadAnchor.click();
    document.body.removeChild(downloadAnchor);
    setTimeout(() => URL.revokeObjectURL(url), 1500);
    toast('Audit logs exported to CSV', 'success');
  };

  return (
    <div className="f-page">
      <div className="f-page-head">
        <div>
          <h1>Audit Log</h1>
          <p>Every faculty action, login and failed login across the platform (append-only).</p>
        </div>
      </div>
      <div className="f-toolbar" style={{ flexWrap: 'wrap', gap: 10 }}>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: '13px' }}>
            <Calendar size={14} className="f-muted" />
            <span>From:</span>
            <input
              type="date"
              className="f-input sm"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
            />
          </div>
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: '13px' }}>
            <span>To:</span>
            <input
              type="date"
              className="f-input sm"
              value={endDate}
              onChange={(e) => setEndDate(e.target.value)}
            />
          </div>
          {(startDate || endDate) && (
            <button
              className="f-btn sm f-btn-ghost"
              onClick={() => { setStartDate(''); setEndDate(''); }}
              title="Clear date range"
            >
              <RotateCcw size={12} /> Clear Dates
            </button>
          )}
        </div>
        <div className="f-toolbar-right">
          <span className="f-muted">{rows.length} log entry(s)</span>
          <button className="f-btn sm" onClick={exportAuditCsv} title="Download filtered audit logs as CSV">
            <Download size={14} /> Export CSV
          </button>
          <div className="f-search">
            <Search size={15} />
            <input placeholder="Search actor, action, target…" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
        </div>
      </div>
      <section className="f-card">
        {loading && !data ? <div className="f-center-pad"><div className="spinner" /></div> : rows.length === 0 ? <Empty text="No entries." /> : (
          <div className="f-table-wrap">
            <table className="f-table">
              <thead><tr><th>Time</th><th>Actor</th><th>Role</th><th>Action</th><th>Target</th><th>Details</th><th>IP</th></tr></thead>
              <tbody>{rows.map((a, idx) => (
                <tr key={a.id || `${a.created_at || ''}-${a.actor || ''}-${idx}`}>
                  <td className="nowrap">{fmtDateTime(a.created_at)}</td><td>{a.actor}</td><td><span className="f-tag">{a.actor_role}</span></td>
                  <td><b className={(a.action || '').includes('FAILED') ? 'warn' : ''}>{a.action}</b></td><td className="mono">{a.target}</td>
                  <td className="f-detail mono">{a.details && Object.keys(a.details).length ? JSON.stringify(a.details) : ''}</td><td className="mono">{a.ip}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
