import React, { useState, useEffect } from 'react';
import {
  UserPlus, Users, Shuffle, Trash2, Search, FileSpreadsheet,
  Upload, Key, Send, TimerReset, Printer, KeyRound, Eye, EyeOff, RefreshCw, Copy,
} from 'lucide-react';
import { CandidateStatus, SetBadge, Empty, Modal, Field, FacultyConfirmModal } from '../../common';
import { executeWithConfirm } from '../../confirmHelper';
import { useAsync, useToast, useThrottled, getStoredAcademicYears, getStoredDepartments } from '../../facultyUtils';
import { facultyApi } from '../../../../services/api';
import { useLiveEvent } from '../../../../hooks/useFacultySocket';

const genTempPassword = () => {
  const chars = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
  const buf = new Uint8Array(6);
  if (typeof crypto !== 'undefined' && crypto.getRandomValues) {
    crypto.getRandomValues(buf);
  } else {
    for (let i = 0; i < buf.length; i += 1) buf[i] = Math.floor(Math.random() * 256);
  }
  return `TMP-${Array.from(buf, (b) => chars[b % chars.length]).join('')}`;
};

export default function CandidatesTab({ slot, editor, owner, user }) {
  const toast = useToast();
  const isOwner = owner ?? (
    user?.role === 'SUPER_ADMIN' || [slot?.created_by, slot?.faculty_email].some(
      (e) => e && user?.email && e.trim().toLowerCase() === user.email.trim().toLowerCase()
    ) || (owner === undefined && editor === true && !user)
  );
  const { data, reload, loading, setData } = useAsync(() => facultyApi.candidates(slot.id), [slot.id]);
  const [view, setView] = useState('sets');
  const [q, setQ] = useState('');
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [dialog, setDialog] = useState(null);
  const [form, setForm] = useState({ roll_number: '', full_name: '', password: '', assigned_set: '' });
  const [enroll, setEnroll] = useState({ year: slot.target_year || 'ALL', department: 'ALL', rolls: '' });
  const [academicYears, setAcademicYears] = useState(getStoredAcademicYears);
  const [departmentsList, setDepartmentsList] = useState(getStoredDepartments);
  const [dirStudents, setDirStudents] = useState(null);
  const [bulkCsv, setBulkCsv] = useState('');
  const [activeCandidate, setActiveCandidate] = useState(null);
  const [newPw, setNewPw] = useState('');
  const [showNewPw, setShowNewPw] = useState(true);
  const [extendMins, setExtendMins] = useState('15');
  const [confirmModal, setConfirmModal] = useState(null);

  useEffect(() => {
    facultyApi.academicYears().then((r) => {
      if (r?.years?.length) {
        setAcademicYears(r.years);
        try { localStorage.setItem('uai_academic_years', JSON.stringify(r.years)); } catch {}
      }
    }).catch(() => {});
    facultyApi.departments?.().then((r) => {
      if (r?.departments?.length) {
        setDepartmentsList(r.departments);
        try { localStorage.setItem('uai_faculty_departments', JSON.stringify(r.departments)); } catch {}
      }
    }).catch(() => {});
  }, []);

  const cands = (data?.candidates || []).filter((c) => {
    if (q && !`${c.roll_number} ${c.full_name}`.toLowerCase().includes(q.toLowerCase())) return false;
    if (statusFilter === 'ALL') return true;
    const isPresent = c.status !== 'REGISTERED' || Number(c.login_count) > 0;
    if (statusFilter === 'PRESENT') return isPresent;
    if (statusFilter === 'ABSENT') return !isPresent;
    if (statusFilter === 'IN_PROGRESS') return c.status === 'ACTIVE';
    return c.status === statusFilter;
  }).sort((a, b) => {
    // 1. Blocked/Locked/Evacuated candidates float to the very top for immediate invigilator intervention
    const aLocked = !!(a.is_locked || a.status === 'LOCKED' || a.status === 'BLOCKED' || a.is_evacuated || a.agent_info?.evacuated);
    const bLocked = !!(b.is_locked || b.status === 'LOCKED' || b.status === 'BLOCKED' || b.is_evacuated || b.agent_info?.evacuated);
    if (aLocked !== bLocked) return aLocked ? -1 : 1;

    // 2. Candidates with anomalies or violation points appear next
    const aAnomaly = (a.violation_points || 0) > 0 || (a.risk_score || 0) >= 50 || (a.critical_violations || 0) > 0 || a.focus === false;
    const bAnomaly = (b.violation_points || 0) > 0 || (b.risk_score || 0) >= 50 || (b.critical_violations || 0) > 0 || b.focus === false;
    if (aAnomaly !== bAnomaly) return aAnomaly ? -1 : 1;
    if (aAnomaly && bAnomaly) {
      const vDiff = (b.violation_points || 0) - (a.violation_points || 0);
      if (vDiff !== 0) return vDiff;
    }

    // 3. Active writing candidates appear before completed or unstarted candidates
    const aWriting = (a.status === 'ACTIVE' || a.online || a.is_paused) && a.status !== 'SUBMITTED';
    const bWriting = (b.status === 'ACTIVE' || b.online || b.is_paused) && b.status !== 'SUBMITTED';
    if (aWriting !== bWriting) return aWriting ? -1 : 1;

    // 4. Completed or unstarted candidates appear last; unstarted before completed
    const aDone = a.status === 'SUBMITTED';
    const bDone = b.status === 'SUBMITTED';
    if (aDone !== bDone) return aDone ? 1 : -1;

    return a.roll_number.localeCompare(b.roll_number);
  });
  const codes = (slot.set_codes && slot.set_codes.length) ? slot.set_codes : Array.from({ length: slot.num_sets || 1 }, (_, i) => `SET_${String.fromCharCode(65 + i)}`);
  const locked = slot.status === 'COMPLETED';
  const refresh = useThrottled(reload, 600);

  useLiveEvent((m) => {
    if (m.event === 'directory_changed') {
      refresh();
      return;
    }
    if (m.event === 'slot_changed' && m.status === 'DELETED') return;
    if (m.slot_id !== slot.id) return;
    if (m.event === 'telemetry' && m.telemetry) {
      const t = m.telemetry;
      const isAnom = t.is_anomaly !== undefined ? !!t.is_anomaly : (t.severity !== 'INFO' || Number(t.points || 0) > 0);
      setData((prev) => {
        if (!prev?.candidates) return prev;
        return {
          ...prev,
          candidates: prev.candidates.map((c) => {
            if (c.roll_number !== t.roll_number) return c;
            const nextTot = t.total_violations !== undefined ? Number(t.total_violations) : (Number(c.total_violations || 0) + (isAnom ? 1 : 0));
            const nextPts = t.violation_points !== undefined ? Number(t.violation_points) : (Number(c.violation_points || 0) + Number(t.points || 0));
            return {
              ...c,
              violation_points: nextPts,
              total_violations: nextTot,
              total_anomalies: nextTot,
              critical_violations: t.critical_violations !== undefined ? Number(t.critical_violations) : c.critical_violations,
              is_locked: t.is_locked !== undefined ? !!t.is_locked : c.is_locked,
              risk_score: t.risk_score !== undefined ? t.risk_score : c.risk_score,
              risk_level: t.risk_level !== undefined ? t.risk_level : c.risk_level,
            };
          }),
        };
      });
    }
    if (['candidate_changed', 'submission', 'submission_removed', 'presence', 'telemetry', 'slot_changed', 'lock', 'unlock', 'pause', 'resume'].includes(m.event)) {
      refresh();
    }
  }, [slot.id]);

  const act = async (fn, msg) => {
    try {
      const r = await fn();
      const out = typeof msg === 'function' ? msg(r) : msg;
      if (out && typeof out === 'object') {
        toast(out.message, out.type || 'success', out.duration);
      } else {
        toast(out, 'success');
      }
      setDialog(null);
      setActiveCandidate(null);
      reload();
    } catch (e) {
      toast(e.message, 'error', 7000);
    }
  };

  const openEnrollDialog = () => {
    setEnroll({ year: slot.target_year || 'ALL', department: 'ALL', rolls: '' });
    setDialog('enroll');
    facultyApi.departments?.().then((r) => {
      if (r?.departments?.length) {
        setDepartmentsList(r.departments);
        try { localStorage.setItem('uai_faculty_departments', JSON.stringify(r.departments)); } catch {}
      }
    }).catch(() => {});
    facultyApi.students('ALL').then((r) => {
      if (Array.isArray(r?.students)) setDirStudents(r.students);
    }).catch(() => {});
  };

  const reassign = (c, s) => act(() => facultyApi.cand(slot.id, c.roll_number, 'set', { assigned_set: s }), `${c.roll_number} → ${s.replace('_', ' ')}`);
  const remove = (c) => {
    executeWithConfirm({
      title: 'Remove Candidate from Exam',
      message: (
        <div>
          <p style={{ margin: '0 0 8px' }}>
            Are you sure you want to remove candidate <strong>{c.roll_number}</strong> ({c.full_name || 'Student'}) from this exam?
          </p>
          <p style={{ margin: 0, fontSize: '.82rem', color: '#64748b' }}>
            Their assigned questions and current workspace files for this slot will be unassigned.
          </p>
        </div>
      ),
      confirmText: 'Remove Candidate',
      storageKey: 'uai_skip_delete_candidate',
      setConfirmModal,
      onConfirm: () => act(() => facultyApi.removeCandidate(slot.id, c.roll_number), 'Candidate removed'),
    });
  };

  const handleBulkUpload = async () => {
    const lines = bulkCsv.split('\n').map((l) => l.trim()).filter(Boolean);
    if (!lines.length) {
      toast('No CSV data provided', 'warn');
      return;
    }
    let startIdx = 0;
    if (lines[0].toLowerCase().includes('roll')) startIdx = 1;
    const candidates = [];
    for (let i = startIdx; i < lines.length; i++) {
      const parts = lines[i].split(',').map((s) => s.trim().replace(/^["']|["']$/g, ''));
      if (parts[0]) {
        candidates.push({
          roll_number: parts[0].toUpperCase(),
          full_name: parts[1] || '',
          password: parts[2] || '',
          assigned_set: parts[3] || '',
        });
      }
    }
    if (!candidates.length) {
      toast('Could not find any valid candidate rows in CSV', 'error');
      return;
    }
    await act(
      () => facultyApi.bulkCandidates(slot.id, candidates),
      (r) => {
        const count = r.imported_count ?? r.imported ?? candidates.length;
        const errSuffix = r.errors?.length ? ` (${r.errors.length} error(s): ${r.errors.slice(0, 2).join('; ')})` : '';
        return `${count} candidate(s) imported${errSuffix}`;
      }
    );
  };

  const exportPasswords = (format = 'csv') => {
    const list = data?.candidates || [];
    if (!list.length) {
      toast('No candidates enrolled to export.', 'info');
      return;
    }
    if (format === 'csv') {
      const esc = (v) => {
        let s = String(v ?? '');
        if (/^\s*[=+\-@\t\r]/.test(s)) s = "'" + s;
        return `"${s.replace(/"/g, '""')}"`;
      };
      const headers = ['Roll Number', 'Full Name', 'Password', 'Assigned Set', 'Subject', 'Date/Time'];
      const rows = [headers.join(',')];
      list.forEach((c) => {
        rows.push([
          esc(c.roll_number),
          esc(c.full_name),
          esc(c.password_plain || c.password || '******'),
          esc(c.assigned_set),
          esc(slot.subject_name || slot.exam_title),
          esc(slot.scheduled_start || slot.launched_at || slot.created_at || ''),
        ].join(','));
      });
      const blob = new Blob([rows.join('\r\n')], { type: 'text/csv;charset=utf-8;' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `passwords_${slot.exam_lab_id || slot.id}.csv`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(() => URL.revokeObjectURL(url), 15000);
      toast('Candidate passwords exported successfully.', 'success');
    } else if (format === 'print') {
      const escapeHtml = (v) => String(v ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
      const html = `
        <!DOCTYPE html>
        <html>
          <head>
            <meta charset="utf-8" />
            <title>Candidate Slips - ${escapeHtml(slot.exam_lab_id || slot.id)}</title>
            <style>
              body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 20px; color: #0f172a; }
              .header { text-align: center; margin-bottom: 24px; border-bottom: 2px solid #0284c7; padding-bottom: 12px; }
              .header h2 { margin: 0 0 6px 0; }
              .header p { margin: 0; color: #475569; font-size: 14px; }
              .grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 16px; }
              .slip { border: 1.5px dashed #94a3b8; padding: 14px 18px; border-radius: 6px; page-break-inside: avoid; background: #fafafa; }
              .slip-head { display: flex; justify-content: space-between; border-bottom: 1px solid #e2e8f0; padding-bottom: 6px; margin-bottom: 8px; font-weight: 700; font-size: 13px; }
              .field { font-size: 13px; margin: 5px 0; display: flex; }
              .field b { width: 110px; color: #334155; }
              .mono { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 14px; font-weight: 700; color: #0284c7; }
              @media print {
                button { display: none; }
                body { margin: 10px; }
                .slip { background: #fff; border-color: #64748b; }
              }
            </style>
          </head>
          <body>
            <button onclick="window.print()" style="margin-bottom:16px;padding:8px 18px;font-size:14px;font-weight:600;background:#0284c7;color:#fff;border:none;border-radius:4px;cursor:pointer;">
              🖨️ Print Slips
            </button>
            <div class="header">
              <h2>${escapeHtml(slot.exam_lab_id || 'EXAM')} — ${escapeHtml(slot.subject_name || slot.exam_title || 'Examination')}</h2>
              <p>Candidate Entry Slips · Keep Confidential</p>
            </div>
            <div class="grid">
              ${list.map((c) => `
                <div class="slip">
                  <div class="slip-head">
                    <span>${escapeHtml(slot.exam_lab_id || '')}</span>
                    <span>Set: ${escapeHtml((c.assigned_set || 'SET_A').replace('_', ' '))}</span>
                  </div>
                  <div class="field"><b>Roll Number:</b> <span class="mono">${escapeHtml(c.roll_number)}</span></div>
                  <div class="field"><b>Full Name:</b> <span>${escapeHtml(c.full_name || 'N/A')}</span></div>
                  <div class="field"><b>Password:</b> <span class="mono">${escapeHtml(c.password_plain || c.password || '******')}</span></div>
                </div>
              `).join('')}
            </div>
          </body>
        </html>
      `;
      const printWindow = window.open('', '_blank');
      if (printWindow) {
        printWindow.document.write(html);
        printWindow.document.close();
      } else {
        // Native WebEngine / popup-restricted fallback via hidden iframe
        const frame = document.createElement('iframe');
        frame.style.position = 'fixed';
        frame.style.right = '0';
        frame.style.bottom = '0';
        frame.style.width = '0';
        frame.style.height = '0';
        frame.style.border = '0';
        document.body.appendChild(frame);
        const fDoc = frame.contentDocument || frame.contentWindow?.document;
        if (!fDoc) {
          document.body.removeChild(frame);
          toast('Unable to open print preview — please allow popups or export CSV.', 'warn');
          return;
        }
        fDoc.open();
        fDoc.write(html);
        fDoc.close();
        setTimeout(() => {
          try {
            frame.contentWindow?.focus();
            frame.contentWindow?.print();
          } finally {
            setTimeout(() => {
              try { document.body.removeChild(frame); } catch {}
            }, 2000);
          }
        }, 120);
      }
    }
  };

  const exportAttendanceCsv = () => {
    const list = data?.candidates || [];
    if (!list.length) {
      toast('No candidates enrolled to export.', 'info');
      return;
    }
    const esc = (v) => {
      let s = String(v ?? '');
      if (/^\s*[=+\-@\t\r]/.test(s)) s = "'" + s;
      return `"${s.replace(/"/g, '""')}"`;
    };
    const headers = ['Roll Number', 'Full Name', 'Paper Set', 'Status', 'Attendance', 'Login Count', 'Violation Points', 'Draft Files'];
    const rows = [headers.join(',')];
    list.forEach((c) => {
      const isPresent = c.status !== 'REGISTERED' || Number(c.login_count) > 0;
      rows.push([
        esc(c.roll_number),
        esc(c.full_name),
        esc(c.assigned_set),
        esc(c.status),
        isPresent ? '"PRESENT"' : '"ABSENT"',
        c.login_count ?? 0,
        c.violation_points ?? 0,
        c.total_draft_files ?? 0,
      ].join(','));
    });
    const blob = new Blob([rows.join('\r\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `attendance_${slot.exam_lab_id || slot.id}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 15000);
    toast('Attendance CSV exported successfully.', 'success');
  };

  return (
    <div>
      <div className="f-toolbar">
        <div className="f-toolbar-left">
          <div className="f-segment">
            <button className={view === 'sets' ? 'on' : ''} onClick={() => setView('sets')}>By paper set</button>
            <button className={view === 'table' ? 'on' : ''} onClick={() => setView('table')}>Table</button>
          </div>
          <span className="f-muted">{data?.candidates?.length || 0} enrolled</span>
        </div>
        <div className="f-toolbar-right">
          {isOwner && !locked && (
            <>
              <button className="f-btn sm" onClick={openEnrollDialog} title="Enroll from existing student database">
                <Users size={14} /> Enroll from directory
              </button>
              <button className="f-btn sm" onClick={() => setDialog('bulk')} title="Bulk import candidates via CSV text or file">
                <Upload size={14} /> Import CSV
              </button>
              <button className="f-btn sm" onClick={() => { setForm({ roll_number: '', full_name: '', password: '', assigned_set: '' }); setDialog('add'); }} title="Add a single candidate">
                <UserPlus size={14} /> Add candidate
              </button>
              <button className="f-btn sm" onClick={() => act(() => facultyApi.shuffle(slot.id, 'random'), (r) => `Shuffled — ${r.changed} candidate(s) moved`)}>
                <Shuffle size={14} /> Shuffle sets
              </button>
            </>
          )}
          {user?.role !== 'INVIGILATOR' && (
            <>
              <button className="f-btn sm" onClick={() => exportPasswords('csv')} title="Download candidate login passwords as CSV">
                <Key size={14} /> Passwords CSV
              </button>
              <button className="f-btn sm" onClick={() => exportPasswords('print')} title="Open printable password slips in new window">
                <Printer size={14} /> Print Slips
              </button>
            </>
          )}
          <button className="f-btn sm" onClick={exportAttendanceCsv} title="Download Attendance CSV sheet">
            <FileSpreadsheet size={14} /> Attendance CSV
          </button>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            style={{ padding: '4px 8px', borderRadius: '4px', fontSize: '12px', background: '#ffffff', color: 'var(--l-text, #0f172a)', border: '1px solid var(--l-border, #d5dce6)' }}
          >
            <option value="ALL">All Statuses</option>
            <option value="PRESENT">Present only</option>
            <option value="ABSENT">Absent only</option>
            <option value="SUBMITTED">Submitted only</option>
            <option value="IN_PROGRESS">In Progress only</option>
            <option value="REGISTERED">Not logged in</option>
          </select>
          <div className="f-search"><Search size={15} /><input placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        </div>
      </div>

      {loading && !data ? (
        <div className="f-center-pad"><div className="spinner" /></div>
      ) : cands.length === 0 ? (
        <Empty text={(data?.candidates || []).length > 0 ? 'No candidates match your current search or filter.' : 'No candidates enrolled yet. Use “Enroll from directory” or “Add candidate”.'} />
      ) : view === 'sets' ? (
        <div className="f-set-columns" style={{ gridTemplateColumns: `repeat(${Math.max(1, Math.min(codes.length, 4))}, minmax(220px, 1fr))` }}>
          {codes.map((code) => {
            const inSet = cands.filter((c) => c.assigned_set === code);
            return (
              <div key={code} className="f-set-col">
                <div className="f-set-col-head"><SetBadge set={code} /> <b>{code.replace('_', ' ')}</b><span>{inSet.length}</span></div>
                {inSet.map((c) => (
                  <div key={c.roll_number} className="f-set-item">
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
                      {c.profile_pic_b64 ? (
                        <img
                          src={c.profile_pic_b64}
                          alt={c.full_name}
                          style={{ width: 24, height: 24, borderRadius: '50%', objectFit: 'cover', border: '1px solid #cbd5e1', flexShrink: 0 }}
                        />
                      ) : (
                        <span style={{
                          width: 24, height: 24, borderRadius: '50%', background: '#e0f2fe', color: '#0369a1',
                          fontWeight: 750, fontSize: '.68rem', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0,
                        }}>
                          {(c.full_name || c.roll_number || 'S').slice(0, 2).toUpperCase()}
                        </span>
                      )}
                      <div style={{ minWidth: 0 }}>
                        <b className="mono">{c.roll_number}</b>
                        <div className="f-sub" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{c.full_name}</div>
                      </div>
                    </div>
                    {isOwner && c.status === 'REGISTERED' && !locked ? (
                      <select value={c.assigned_set} onChange={(e) => reassign(c, e.target.value)}>
                        {codes.map((s) => <option key={s} value={s}>{s.split('_')[1]}</option>)}
                      </select>
                    ) : <CandidateStatus c={c} />}
                  </div>
                ))}
              </div>
            );
          })}
        </div>
      ) : (
        <div className="f-table-wrap">
          <table className="f-table">
            <thead>
              <tr>
                <th>Roll number</th>
                <th>Name</th>
                <th>Workstation IP</th>
                <th>Set</th>
                <th>Status</th>
                <th>Logins</th>
                <th>Anomalies / Pts</th>
                <th>Files</th>
                <th style={{ textAlign: 'right' }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {cands.map((c) => (
                <tr key={c.roll_number}>
                  <td className="mono"><b>{c.roll_number}</b></td>
                  <td>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      {c.profile_pic_b64 ? (
                        <img
                          src={c.profile_pic_b64}
                          alt={c.full_name}
                          style={{ width: 24, height: 24, borderRadius: '50%', objectFit: 'cover', border: '1px solid #cbd5e1', flexShrink: 0 }}
                        />
                      ) : (
                        <span style={{
                          width: 24, height: 24, borderRadius: '50%', background: '#e0f2fe', color: '#0369a1',
                          fontWeight: 750, fontSize: '.68rem', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0,
                        }}>
                          {(c.full_name || c.roll_number || 'S').slice(0, 2).toUpperCase()}
                        </span>
                      )}
                      <span>{c.full_name}</span>
                    </div>
                  </td>
                  <td className="mono" style={{ fontSize: '.82rem', color: c.last_ip ? 'inherit' : 'var(--l-muted)' }}>{c.last_ip || '—'}</td>
                  <td>
                    {isOwner && c.status === 'REGISTERED' && !locked ? (
                      <select value={c.assigned_set} onChange={(e) => reassign(c, e.target.value)}>
                        {codes.map((s) => <option key={s} value={s}>{s.replace('_', ' ')}</option>)}
                      </select>
                    ) : <SetBadge set={c.assigned_set} />}
                  </td>
                  <td><CandidateStatus c={c} /></td>
                  <td>{c.login_count}</td>
                  <td>
                    {(() => {
                      const totalAnom = Number(c.total_violations ?? c.total_anomalies ?? 0);
                      const activePts = Number(c.violation_points ?? 0);
                      return (
                        <div style={{ display: 'inline-flex', flexDirection: 'column' }}>
                          <span style={{ fontWeight: totalAnom > 0 ? 700 : 400, color: totalAnom > 0 ? '#ea580c' : 'inherit' }}>
                            {totalAnom} {totalAnom === 1 ? 'anomaly' : 'anomalies'}
                          </span>
                          {activePts > 0 ? (
                            <span style={{ fontSize: '.7rem', color: '#dc2626' }}>({activePts} active pts)</span>
                          ) : totalAnom > 0 ? (
                            <span style={{ fontSize: '.7rem', color: '#059669' }}>(0 active - unlocked)</span>
                          ) : null}
                        </div>
                      );
                    })()}
                  </td>
                  <td>{c.total_draft_files}</td>
                  <td style={{ textAlign: 'right' }}>
                    <div style={{ display: 'inline-flex', gap: '4px', justifyContent: 'flex-end' }}>
                      {isOwner && !locked && c.status !== 'SUBMITTED' && (
                        <button
                          className="f-icon-btn"
                          title="Issue Temporary Exam Password (this slot only; Admin directory password unchanged)"
                          onClick={() => { setActiveCandidate(c); setNewPw(genTempPassword()); setDialog('reset-pw'); }}
                        >
                          <KeyRound size={14} />
                        </button>
                      )}
                      {c.status === 'ACTIVE' && !locked && (
                        <>
                          <button
                            className="f-icon-btn"
                            title="Extend Exam Time"
                            onClick={() => { setActiveCandidate(c); setExtendMins('15'); setDialog('extend-time'); }}
                          >
                            <TimerReset size={14} />
                          </button>
                          <button
                            className="f-icon-btn danger"
                            title="Force Submit Workspace"
                            onClick={() => { setActiveCandidate(c); setDialog('force-submit'); }}
                          >
                            <Send size={14} />
                          </button>
                        </>
                      )}
                      {isOwner && slot.status !== 'COMPLETED' && c.status === 'REGISTERED' && (
                        <button className="f-icon-btn danger" title="Remove Candidate" onClick={() => remove(c)}>
                          <Trash2 size={14} />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {dialog === 'add' && (
        <Modal
          title="Add candidate"
          subtitle="Students in the directory only need their roll number; their directory password is reused."
          onClose={() => setDialog(null)}
          width={560}
          footer={
            <>
              <button className="f-btn" onClick={() => setDialog(null)}>Cancel</button>
              <button
                className="f-btn f-btn-primary"
                disabled={!form.roll_number.trim()}
                onClick={() => act(() => facultyApi.addCandidate(slot.id, { ...form, roll_number: form.roll_number.trim().toUpperCase(), full_name: form.full_name.trim() }), `${form.roll_number.trim().toUpperCase()} added`)}
              >
                Add
              </button>
            </>
          }
        >
          <div className="f-grid2">
            <Field label="Roll number *">
              <input className="mono" autoComplete="off" value={form.roll_number} onChange={(e) => setForm({ ...form, roll_number: e.target.value.toUpperCase() })} />
            </Field>
            <Field label="Full name">
              <input value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
            </Field>
            <Field label="Password" hint="Required if not in the directory">
              <input autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
            </Field>
            <Field label="Paper set">
              <select value={form.assigned_set} onChange={(e) => setForm({ ...form, assigned_set: e.target.value })}>
                <option value="">Auto (least loaded)</option>
                {codes.map((s) => <option key={s} value={s}>{s.replace('_', ' ')}</option>)}
              </select>
            </Field>
          </div>
        </Modal>
      )}

      {dialog === 'bulk' && (
        <Modal
          title="Bulk Import Candidates (CSV)"
          subtitle="Format per line: Roll Number, Full Name, Password, Set Code (optional)"
          onClose={() => setDialog(null)}
          width={600}
          footer={
            <>
              <button className="f-btn" onClick={() => setDialog(null)}>Cancel</button>
              <button className="f-btn f-btn-primary" onClick={handleBulkUpload}>
                Import Candidates
              </button>
            </>
          }
        >
          <Field label="CSV Data (Paste or edit)" hint="Header row is automatically skipped if it contains 'roll'">
            <textarea
              rows={8}
              className="mono"
              placeholder={`21CS01,John Doe,pass123,SET_A\n21CS02,Jane Smith,pass456,SET_B`}
              value={bulkCsv}
              onChange={(e) => setBulkCsv(e.target.value)}
            />
          </Field>
          <div style={{ marginTop: '8px' }}>
            <label className="f-btn sm" style={{ cursor: 'pointer' }}>
              <Upload size={14} /> Upload .CSV File
              <input
                type="file"
                accept=".csv,.txt"
                style={{ display: 'none' }}
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) {
                    const reader = new FileReader();
                    reader.onload = (evt) => setBulkCsv(evt.target?.result || '');
                    reader.readAsText(file);
                  }
                }}
              />
            </label>
          </div>
        </Modal>
      )}

      {dialog === 'enroll' && (() => {
        const enrollDeptOptions = Array.from(new Set([
          ...departmentsList,
          ...(dirStudents || []).map((s) => String(s.department || '').trim()),
          ...(slot.department ? [String(slot.department).trim()] : []),
        ].filter((d) => d && d.toUpperCase() !== 'ALL')));
        const enrolledRollSet = new Set((data?.candidates || []).map((c) => c.roll_number));
        const dirMatches = (dirStudents || []).filter((s) =>
          (enroll.year === 'ALL' || s.year === enroll.year)
          && (!enroll.department || enroll.department === 'ALL' || s.department === enroll.department)
        );
        const newMatchesCount = dirMatches.filter((s) => !enrolledRollSet.has(s.roll_number)).length;
        return (
          <Modal
            title="Enroll from student directory"
            subtitle="Already-enrolled students are skipped; new ones are distributed round-robin across sets."
            onClose={() => setDialog(null)}
            width={560}
            footer={
              <>
                <button className="f-btn" onClick={() => setDialog(null)}>Cancel</button>
                <button
                  className="f-btn f-btn-primary"
                  onClick={() => act(
                    () => facultyApi.enroll(
                      slot.id,
                      enroll.rolls.trim()
                        ? { roll_numbers: enroll.rolls.split(/[\s,;]+/).filter(Boolean) }
                        : {
                            year: enroll.year,
                            ...(enroll.department && enroll.department !== 'ALL' ? { department: enroll.department } : {}),
                          }
                    ),
                    (r) => {
                      if (r.enrolled > 0) {
                        return `${r.enrolled} new student(s) enrolled & distributed across sets${r.already_enrolled ? ` (${r.already_enrolled} were already enrolled)` : ''}. Total in exam: ${r.total_enrolled || (cands.length + r.enrolled)}.`;
                      }
                      if (r.already_enrolled > 0) {
                        return {
                          type: 'info',
                          message: `All ${r.already_enrolled} matching students from the directory are already enrolled in this exam slot (Total: ${r.total_enrolled || cands.length}).`,
                        };
                      }
                      return {
                        type: 'warning',
                        message: 'No matching students found in the directory for the selected criteria.',
                      };
                    }
                  )}
                >
                  Enroll
                </button>
              </>
            }
          >
            <div className="f-grid2">
              <Field label="Academic year">
                <select value={enroll.year} onChange={(e) => setEnroll({ ...enroll, year: e.target.value })}>
                  <option value="ALL">All years</option>
                  {enroll.year && enroll.year !== 'ALL' && !academicYears.includes(enroll.year) && (
                    <option value={enroll.year}>{enroll.year}</option>
                  )}
                  {academicYears.map((y) => <option key={y} value={y}>{y}</option>)}
                </select>
              </Field>
              <Field label="Department / School" hint="Defaults to All departments so CSV program names match cleanly">
                <select value={enroll.department || 'ALL'} onChange={(e) => setEnroll({ ...enroll, department: e.target.value })}>
                  <option value="ALL">All departments</option>
                  {enrollDeptOptions.map((d) => <option key={d} value={d}>{d}</option>)}
                </select>
              </Field>
            </div>
            {dirStudents !== null && !enroll.rolls.trim() && (
              <div
                style={{
                  marginTop: 8,
                  marginBottom: 10,
                  padding: '8px 12px',
                  borderRadius: 6,
                  fontSize: '.82rem',
                  background: dirMatches.length > 0 ? '#eff6ff' : '#fffbeb',
                  border: `1px solid ${dirMatches.length > 0 ? '#bfdbfe' : '#fde68a'}`,
                  color: dirMatches.length > 0 ? '#1e40af' : '#92400e',
                }}
              >
                {dirMatches.length > 0 ? (
                  <>
                    <b>{dirMatches.length}</b> matching student(s) in directory (<b>{newMatchesCount}</b> new to enroll).
                  </>
                ) : (
                  <>
                    No directory students match <b>{enroll.year === 'ALL' ? 'All years' : enroll.year}</b>
                    {enroll.department && enroll.department !== 'ALL' ? <> in <b>{enroll.department}</b></> : ''}.
                  </>
                )}
              </div>
            )}
            <Field label="…or specific roll numbers" hint="Comma / space / newline separated. Overrides the year and department.">
              <textarea rows={4} className="mono" value={enroll.rolls} onChange={(e) => setEnroll({ ...enroll, rolls: e.target.value })} />
            </Field>
          </Modal>
        );
      })()}

      {dialog === 'reset-pw' && activeCandidate && (
        <Modal
          title={`Temporary Exam Password for ${activeCandidate.roll_number}`}
          subtitle={`Sets a temporary login password for ${activeCandidate.full_name || activeCandidate.roll_number} in this exam slot only (even after exam launch). The student's permanent password in the Admin directory is NOT changed.`}
          onClose={() => { setDialog(null); setActiveCandidate(null); }}
          width={480}
          footer={
            <>
              <button type="button" className="f-btn" onClick={() => { setDialog(null); setActiveCandidate(null); }}>Cancel</button>
              <button
                type="button"
                className="f-btn f-btn-primary"
                disabled={!newPw.trim()}
                onClick={() => act(() => facultyApi.resetCandidatePassword(slot.id, activeCandidate.roll_number, newPw.trim()), 'Temporary slot password issued')}
              >
                <KeyRound size={14} /> Apply Temp Password
              </button>
            </>
          }
        >
          <Field label="Temporary Password (this slot only) *">
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <div className="f-input-icon" style={{ flex: 1 }}>
                <KeyRound size={15} />
                <input
                  type={showNewPw ? 'text' : 'password'}
                  name="uai_cand_pw_reset"
                  className="mono"
                  style={{ paddingRight: 42 }}
                  autoFocus
                  autoComplete="new-password"
                  data-lpignore="true"
                  data-1p-ignore="true"
                  aria-autocomplete="none"
                  spellCheck={false}
                  value={newPw}
                  onChange={(e) => setNewPw(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && newPw.trim()) {
                      act(() => facultyApi.resetCandidatePassword(slot.id, activeCandidate.roll_number, newPw.trim()), 'Temporary slot password issued');
                    }
                  }}
                  placeholder="e.g. TMP-8K2P9Q"
                />
                <button
                  type="button"
                  className="f-pw-toggle"
                  onClick={() => setShowNewPw((v) => !v)}
                  title={showNewPw ? 'Hide password' : 'Show password'}
                  aria-label={showNewPw ? 'Hide password' : 'Show password'}
                >
                  {showNewPw ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
              <button
                type="button"
                className="f-btn sm"
                onClick={() => setNewPw(genTempPassword())}
                title="Generate a fresh temporary password"
              >
                <RefreshCw size={13} /> Generate
              </button>
              <button
                type="button"
                className="f-btn sm"
                onClick={() => {
                  if (newPw.trim() && navigator.clipboard?.writeText) {
                    navigator.clipboard.writeText(newPw.trim()).then(() => toast('Password copied', 'info')).catch(() => {});
                  }
                }}
                title="Copy password"
              >
                <Copy size={13} />
              </button>
            </div>
          </Field>
        </Modal>
      )}

      {dialog === 'extend-time' && activeCandidate && (
        <Modal
          title={`Extend Time for ${activeCandidate.roll_number}`}
          subtitle="Grants extra minutes to candidate's countdown timer"
          onClose={() => { setDialog(null); setActiveCandidate(null); }}
          width={440}
          footer={
            <>
              <button className="f-btn" onClick={() => { setDialog(null); setActiveCandidate(null); }}>Cancel</button>
              <button
                className="f-btn f-btn-primary"
                onClick={() => {
                  const mins = Number(extendMins);
                  if (!Number.isFinite(mins) || mins === 0) {
                    toast('Enter a non-zero number of minutes.', 'error');
                    return;
                  }
                  act(() => facultyApi.cand(slot.id, activeCandidate.roll_number, 'extend', { minutes: mins }), `Granted ${mins > 0 ? `+${mins}` : mins} minutes`);
                }}
              >
                Apply Extension
              </button>
            </>
          }
        >
          <div style={{ display: 'flex', gap: '8px', marginBottom: '14px' }}>
            {[5, 10, 15, 30].map((m) => (
              <button
                key={m}
                type="button"
                className={`f-btn sm ${extendMins === String(m) ? 'f-btn-primary' : ''}`}
                onClick={() => setExtendMins(String(m))}
              >
                +{m}m
              </button>
            ))}
          </div>
          <Field label="Custom Minutes">
            <input
              type="number"
              className="f-input"
              value={extendMins}
              onChange={(e) => setExtendMins(e.target.value)}
            />
          </Field>
        </Modal>
      )}

      {dialog === 'force-submit' && activeCandidate && (
        <Modal
          title={`Force Submit ${activeCandidate.roll_number}?`}
          subtitle="Seals the candidate's latest saved code and moves them to SUBMITTED status immediately."
          onClose={() => { setDialog(null); setActiveCandidate(null); }}
          width={480}
          footer={
            <>
              <button className="f-btn" onClick={() => { setDialog(null); setActiveCandidate(null); }}>Cancel</button>
              <button
                className="f-btn f-btn-danger"
                onClick={() => act(() => facultyApi.cand(slot.id, activeCandidate.roll_number, 'force-submit', {}), 'Candidate force-submitted')}
              >
                Seal & Submit
              </button>
            </>
          }
        />
      )}

      {confirmModal && (
        <FacultyConfirmModal {...confirmModal} onClose={() => setConfirmModal(null)} />
      )}
    </div>
  );
}
