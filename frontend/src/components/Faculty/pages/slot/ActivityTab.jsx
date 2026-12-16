import React, { useContext, useEffect, useMemo, useRef, useState } from 'react';
import { MessageSquare, ScrollText, RefreshCw, Filter, Eye } from 'lucide-react';
import { Empty, Modal } from '../../common';
import { useAsync, fmtDateTime, useThrottled, useToast } from '../../facultyUtils';
import { facultyApi } from '../../../../services/api';
import { LiveContext, useLiveEvent } from '../../../../hooks/useFacultySocket';

export default function ActivityTab({ slot }) {
  const toast = useToast();
  const live = useContext(LiveContext);
  const msgs = useAsync(() => facultyApi.messages(slot.id), [slot.id], { interval: 20000 });
  const audit = useAsync(() => facultyApi.slotAudit(slot.id), [slot.id], { interval: 20000 });
  const reloadMsgs = msgs.reload;
  const reloadAudit = audit.reload;
  const [actorFilter, setActorFilter] = useState('ALL');
  const [actionFilter, setActionFilter] = useState('ALL');
  const [selectedAudit, setSelectedAudit] = useState(null);
  const wasConnectedRef = useRef(!!live?.connected);

  const throttledMsgsReload = useThrottled(reloadMsgs, 600);
  const throttledAuditReload = useThrottled(reloadAudit, 600);

  useEffect(() => {
    const isConn = !!live?.connected;
    if (isConn && !wasConnectedRef.current) {
      reloadMsgs();
      reloadAudit();
    }
    wasConnectedRef.current = isConn;
  }, [live?.connected, reloadMsgs, reloadAudit]);

  useLiveEvent((m) => {
    if (m.slot_id !== slot.id) return;
    if (m.event === 'slot_message' && m.message_row) {
      const row = m.message_row;
      msgs.setData((prev) => {
        const list = prev?.messages || [];
        if (row.id && list.some((x) => x.id === row.id)) return prev;
        return { ...(prev || {}), messages: [row, ...list] };
      });
      throttledMsgsReload();
      return;
    }
    if (m.event === 'audit_log' && m.audit) {
      const entry = m.audit;
      audit.setData((prev) => {
        const list = prev?.audit || [];
        if (entry.id && list.some((x) => x.id === entry.id)) return prev;
        return { ...(prev || {}), audit: [entry, ...list] };
      });
      throttledAuditReload();
      return;
    }
    if (['audit_log', 'slot_changed', 'candidate_changed', 'submission', 'submission_removed', 'evaluation', 'candidate_warned', 'incident_reported'].includes(m.event)) {
      throttledAuditReload();
    }
    if (['slot_message', 'candidate_warned'].includes(m.event)) {
      throttledMsgsReload();
    }
  }, [slot.id]);

  const rawAudit = useMemo(() => audit.data?.audit || [], [audit.data?.audit]);
  const actors = useMemo(() => Array.from(new Set(rawAudit.map((a) => a.actor).filter(Boolean))).sort(), [rawAudit]);
  const actions = useMemo(() => Array.from(new Set(rawAudit.map((a) => a.action).filter(Boolean))).sort(), [rawAudit]);

  const filteredAudit = rawAudit.filter((a) => {
    if (actorFilter !== 'ALL' && a.actor !== actorFilter) return false;
    if (actionFilter !== 'ALL' && a.action !== actionFilter) return false;
    return true;
  });

  const handleRefresh = async () => {
    try {
      await Promise.all([msgs.reload(), audit.reload()]);
      toast('Activity & audit trail updated', 'info');
    } catch (e) {
      toast(e.message || 'Failed to refresh activity', 'error');
    }
  };

  return (
    <div>
      <div className="f-toolbar" style={{ marginBottom: 16 }}>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <Filter size={14} className="f-muted" />
          <select value={actorFilter} onChange={(e) => setActorFilter(e.target.value)}>
            <option value="ALL">All Actors</option>
            {actors.map((ac) => <option key={ac} value={ac}>{ac}</option>)}
          </select>
          <select value={actionFilter} onChange={(e) => setActionFilter(e.target.value)}>
            <option value="ALL">All Actions</option>
            {actions.map((act) => <option key={act} value={act}>{act}</option>)}
          </select>
        </div>
        <div className="f-toolbar-right">
          <button className="f-btn sm" onClick={handleRefresh} title="Refresh activity stream and audit logs">
            <RefreshCw size={13} /> Refresh
          </button>
        </div>
      </div>

      <div className="f-two-col">
        <section className="f-card">
          <div className="f-card-head">
            <h3><MessageSquare size={16} /> Messages sent to candidates ({msgs.data?.messages?.length || 0})</h3>
          </div>
          {(msgs.data?.messages || []).length === 0 ? <Empty text="No messages sent." /> : (
            <div className="f-feed">{(msgs.data?.messages || []).map((m) => (
              <div key={m.id} className="f-feed-item static"><div><b>{m.roll_number || 'All candidates'}</b> <span className="f-sub">by {m.sender} · {fmtDateTime(m.created_at)}</span><div>{m.message}</div></div></div>
            ))}</div>
          )}
        </section>
        <section className="f-card">
          <div className="f-card-head">
            <h3><ScrollText size={16} /> Audit trail for this exam ({filteredAudit.length})</h3>
          </div>
          {filteredAudit.length === 0 ? <Empty text="No actions recorded." /> : (
            <div className="f-table-wrap" style={{ maxHeight: 560 }}>
              <table className="f-table f-audit-table">
                <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Target</th><th>MAC Address</th><th>IP Address</th><th style={{ textAlign: 'center' }}>Details</th></tr></thead>
                <tbody>{filteredAudit.map((a, idx) => {
                  const macVal = a.mac_address || a.details?.mac_address || '';
                  return (
                    <tr key={a.id || `${a.created_at || ''}-${a.actor || ''}-${idx}`}>
                      <td className="nowrap">{fmtDateTime(a.created_at)}</td>
                      <td>{a.actor}<div className="f-sub">{a.actor_role}</div></td>
                      <td><span className="f-tag">{a.action}</span></td>
                      <td className="mono">{a.target || '—'}</td>
                      <td className="mono nowrap" style={{ fontSize: '.82rem' }}>{macVal || '—'}</td>
                      <td className="mono nowrap" style={{ fontSize: '.82rem' }}>{a.ip || '—'}</td>
                      <td className="nowrap" style={{ textAlign: 'center' }}>
                        <button
                          type="button"
                          className="f-icon-btn"
                          title="View complete activity details"
                          aria-label="View activity details"
                          onClick={() => setSelectedAudit(a)}
                        >
                          <Eye size={15} />
                        </button>
                      </td>
                    </tr>
                  );
                })}</tbody>
              </table>
            </div>
          )}
        </section>
      </div>
      {selectedAudit && (
        <Modal
          title={`Audit Activity Details — ${selectedAudit.action}`}
          subtitle={fmtDateTime(selectedAudit.created_at)}
          onClose={() => setSelectedAudit(null)}
          width={580}
          footer={<button type="button" className="f-btn f-btn-primary" onClick={() => setSelectedAudit(null)}>Close</button>}
        >
          <div className="f-kv-grid" style={{ marginBottom: 14 }}>
            <div><span>Actor</span><b>{selectedAudit.actor || '—'}</b></div>
            <div><span>Role</span><b>{selectedAudit.actor_role || '—'}</b></div>
            <div><span>Action</span><b>{selectedAudit.action || '—'}</b></div>
            <div><span>Target</span><b className="mono">{selectedAudit.target || '—'}</b></div>
            <div><span>Slot ID</span><b className="mono">{selectedAudit.slot_id || '—'}</b></div>
            <div><span>Timestamp</span><b>{fmtDateTime(selectedAudit.created_at)}</b></div>
            <div><span>IP Address</span><b className="mono">{selectedAudit.ip || '—'}</b></div>
            <div><span>MAC Address</span><b className="mono">{selectedAudit.mac_address || selectedAudit.details?.mac_address || '—'}</b></div>
          </div>
          <div style={{ fontSize: '.78rem', fontWeight: 700, color: '#475569', marginBottom: 6, textTransform: 'uppercase', letterSpacing: '.04em' }}>
            Complete Activity Payload
          </div>
          <pre
            className="mono"
            style={{
              background: '#f8fafc',
              border: '1px solid #e2e8f0',
              borderRadius: 8,
              padding: 12,
              fontSize: '.78rem',
              whiteSpace: 'pre-wrap',
              overflowWrap: 'anywhere',
              maxHeight: 280,
              overflowY: 'auto',
              margin: 0,
              color: '#0f172a',
            }}
          >
            {selectedAudit.details && Object.keys(selectedAudit.details).length
              ? JSON.stringify(selectedAudit.details, null, 2)
              : 'No additional payload recorded for this action.'}
          </pre>
        </Modal>
      )}
    </div>
  );
}
