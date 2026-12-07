import React, { useMemo, useState } from 'react';
import { MessageSquare, ScrollText, RefreshCw, Filter } from 'lucide-react';
import { Empty } from '../../common';
import { useAsync, fmtDateTime, useToast } from '../../facultyUtils';
import { facultyApi } from '../../../../services/api';

export default function ActivityTab({ slot }) {
  const toast = useToast();
  const msgs = useAsync(() => facultyApi.messages(slot.id), [slot.id], { interval: 20000 });
  const audit = useAsync(() => facultyApi.slotAudit(slot.id), [slot.id], { interval: 20000 });
  const [actorFilter, setActorFilter] = useState('ALL');
  const [actionFilter, setActionFilter] = useState('ALL');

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
              <table className="f-table">
                <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Target</th><th>IP Address</th></tr></thead>
                <tbody>{filteredAudit.map((a) => (
                  <tr key={a.id}><td className="nowrap">{fmtDateTime(a.created_at)}</td><td>{a.actor}<div className="f-sub">{a.actor_role}</div></td><td><span className="f-tag">{a.action}</span></td><td className="mono">{a.target}</td><td className="mono" style={{ fontSize: '.82rem' }}>{a.ip || '—'}</td></tr>
                ))}</tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
