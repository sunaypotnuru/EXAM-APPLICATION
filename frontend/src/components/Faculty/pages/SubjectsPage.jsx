import React, { useEffect, useState } from 'react';
import { Plus, Trash2, BookMarked, Edit2, Search, RotateCcw } from 'lucide-react';
import { Empty, Field, FacultyConfirmModal } from '../common';
import { executeWithConfirm } from '../confirmHelper';
import { useAsync, useToast, getStoredDepartments } from '../facultyUtils';
import { facultyApi } from '../../../services/api';
import { useLiveEvent } from '../../../hooks/useFacultySocket';

export default function SubjectsPage({ user, embedded = false }) {
  const toast = useToast();
  const { data, setData, reload } = useAsync(() => facultyApi.subjects(), []);
  useLiveEvent((m) => {
    if (m.event === 'subjects_changed') reload();
  });
  const [departments, setDepartments] = useState(getStoredDepartments);
  const defaultDept = departments[0] || 'Computer Science & AI';
  const [f, setF] = useState({ subject_code: '', subject_name: '', department: defaultDept });
  const [editingId, setEditingId] = useState(null);
  const [q, setQ] = useState('');
  const [confirmModal, setConfirmModal] = useState(null);
  const [busy, setBusy] = useState(false);
  const editor = user?.role === 'SUPER_ADMIN';

  useEffect(() => {
    facultyApi.departments?.()
      .then((r) => {
        if (r?.departments?.length) {
          setDepartments(r.departments);
          try { localStorage.setItem('uai_faculty_departments', JSON.stringify(r.departments)); } catch {}
        }
      })
      .catch(() => {});
  }, []);

  const rows = (data?.subjects || []).filter((s) => !q || `${s.subject_code} ${s.subject_name} ${s.department}`.toLowerCase().includes(q.toLowerCase()));

  const save = async (e) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    try {
      const payload = editingId ? { ...f, id: editingId } : f;
      setData(await facultyApi.addSubject(payload));
      toast(editingId ? 'Subject updated' : 'Subject saved', 'success');
      setF({ subject_code: '', subject_name: '', department: departments[0] || 'Computer Science & AI' });
      setEditingId(null);
    } catch (ex) {
      toast(ex.message, 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleEdit = (s) => {
    setEditingId(s.id);
    setF({
      subject_code: s.subject_code,
      subject_name: s.subject_name,
      department: s.department || departments[0] || 'Computer Science & AI',
    });
  };

  const handleCancelEdit = () => {
    setEditingId(null);
    setF({ subject_code: '', subject_name: '', department: departments[0] || 'Computer Science & AI' });
  };

  const del = (s) => {
    executeWithConfirm({
      title: 'Delete Subject',
      message: `Are you sure you want to delete ${s.subject_code} (${s.subject_name})? Existing exam slots will preserve their subject names.`,
      confirmText: 'Delete Subject',
      storageKey: 'uai_skip_delete_subject',
      setConfirmModal,
      onConfirm: async () => {
        try {
          setData(await facultyApi.deleteSubject(s.id));
          toast('Subject deleted', 'info');
        } catch (e) {
          toast(e.message, 'error');
        }
      },
    });
  };

  const body = (
    <>
      <div className="f-toolbar" style={{ marginBottom: 16 }}>
        <div className="f-search">
          <Search size={15} />
          <input placeholder="Search subjects by code, name, department…" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
      </div>
      <div className="f-two-col wide-left">
        <section className="f-card">
          {rows.length === 0 ? (
            <Empty icon={BookMarked} text={q ? 'No matching subjects.' : 'No subjects yet.'} />
          ) : (
            <div className="f-table-wrap">
              <table className="f-table">
                <thead>
                  <tr>
                    <th>Code</th>
                    <th>Subject</th>
                    <th>Department</th>
                    <th style={{ textAlign: 'right' }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((s) => (
                    <tr key={s.id}>
                      <td className="mono"><b>{s.subject_code}</b></td>
                      <td>{s.subject_name}</td>
                      <td>{s.department}</td>
                      <td style={{ textAlign: 'right' }}>
                        {editor && (
                          <div style={{ display: 'inline-flex', gap: 4 }}>
                            <button className="f-icon-btn" title="Edit subject" onClick={() => handleEdit(s)}>
                              <Edit2 size={14} />
                            </button>
                            <button className="f-icon-btn danger" title="Delete subject" onClick={() => del(s)}>
                              <Trash2 size={14} />
                            </button>
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
        {editor && (
          <form className="f-card" onSubmit={save}>
            <div className="f-card-head">
              <h3>{editingId ? <Edit2 size={16} /> : <Plus size={16} />} {editingId ? 'Edit Subject' : 'Add Subject'}</h3>
              {editingId && (
                <button type="button" className="f-btn sm f-btn-ghost" onClick={handleCancelEdit}>
                  <RotateCcw size={12} /> Cancel
                </button>
              )}
            </div>
            <Field label="Subject code">
              <input required className="mono" value={f.subject_code} onChange={(e) => setF({ ...f, subject_code: e.target.value.toUpperCase() })} placeholder="CS305" />
            </Field>
            <Field label="Subject name">
              <input required value={f.subject_name} onChange={(e) => setF({ ...f, subject_name: e.target.value })} placeholder="Computer Networks Laboratory" />
            </Field>
            <Field label="Department">
              <select value={f.department} onChange={(e) => setF({ ...f, department: e.target.value })}>
                {f.department && !departments.includes(f.department) && (
                  <option value={f.department}>{f.department}</option>
                )}
                {departments.map((d) => <option key={d} value={d}>{d}</option>)}
              </select>
            </Field>
            <button className="f-btn f-btn-primary f-btn-block" disabled={busy}>
              {busy ? 'Saving…' : editingId ? 'Update subject' : 'Save subject'}
            </button>
          </form>
        )}
      </div>
      {confirmModal && (
        <FacultyConfirmModal {...confirmModal} onClose={() => setConfirmModal(null)} />
      )}
    </>
  );

  if (embedded) return body;

  return (
    <div className="f-page">
      <div className="f-page-head">
        <div>
          <h1>Laboratory Subjects</h1>
          <p>Subjects offered for lab examinations. Picked when creating an exam slot.</p>
        </div>
      </div>
      {body}
    </div>
  );
}
