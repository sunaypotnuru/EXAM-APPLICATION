import React, { useState, useEffect, useRef } from 'react';
import { UserPlus, Upload, Download, Trash2, KeyRound, Search, ClipboardList, Edit2, FileSpreadsheet, Eye, EyeOff, Copy, Check, Camera } from 'lucide-react';
import { Empty, Modal, Field, FacultyConfirmModal } from '../common';
import { executeWithConfirm } from '../confirmHelper';
import { useAsync, useToast, useThrottled, getStoredAcademicYears, getStoredDepartments, copyToClipboard } from '../facultyUtils';
import { facultyApi } from '../../../services/api';
import { useLiveEvent } from '../../../hooks/useFacultySocket';
import { compressImageToDataUrl } from '../../../utils/imageUpload';

export default function StudentsPage({ user }) {
  const toast = useToast();
  const [academicYears, setAcademicYears] = useState(getStoredAcademicYears);
  const [departmentsList, setDepartmentsList] = useState(getStoredDepartments);
  const [year, setYear] = useState('ALL');
  const { data, reload, loading } = useAsync(() => facultyApi.students(year), [year]);
  const refresh = useThrottled(reload, 400);
  const editPicRef = useRef(null);
  const [editPicBusy, setEditPicBusy] = useState(false);

  useLiveEvent((m) => {
    if (m.event === 'directory_changed') refresh();
  }, [refresh]);
  const [q, setQ] = useState('');
  const [dialog, setDialog] = useState(null);
  const [form, setForm] = useState({ roll_number: '', full_name: '', section: '', email: '', password: '', department: '', year: '' });
  const [editingStudent, setEditingStudent] = useState(null);
  const [bulk, setBulk] = useState('');
  const [bulkCohort, setBulkCohort] = useState('');
  const [bulkDept, setBulkDept] = useState('');
  const [file, setFile] = useState(null);
  const [uploadCohort, setUploadCohort] = useState('');
  const [uploadOverride, setUploadOverride] = useState(true);
  const [busy, setBusy] = useState(false);
  const [confirmModal, setConfirmModal] = useState(null);
  const [showAllPasswords, setShowAllPasswords] = useState(false);
  const [revealedPasswords, setRevealedPasswords] = useState({});
  const [copiedRoll, setCopiedRoll] = useState(null);
  const [resetPwStudent, setResetPwStudent] = useState(null);
  const [newPw, setNewPw] = useState('');
  const [showNewPw, setShowNewPw] = useState(true);
  const editor = user?.role !== 'INVIGILATOR';
  const rows = (data?.students || []).filter((s) => !q || `${s.roll_number} ${s.full_name} ${s.section} ${s.email} ${s.password_plain || ''}`.toLowerCase().includes(q.toLowerCase()));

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

  const currentDefaultYear = year === 'ALL' ? (academicYears[0] || '1st Year') : year;
  const currentDefaultDept = departmentsList[0] || 'Computer Science & AI';

  const act = async (fn, msg) => {
    setBusy(true);
    try {
      const r = await fn();
      setDialog(null);
      setEditingStudent(null);
      reload();
      try {
        toast(typeof msg === 'function' ? msg(r) : msg, 'success', 6000);
      } catch { /* ignore toast error */ }
    } catch (e) {
      try {
        toast(e.message, 'error', 7000);
      } catch {
        console.error(e);
      }
    } finally {
      setBusy(false);
    }
  };

  const openAddModal = () => {
    setForm({
      roll_number: '',
      full_name: '',
      section: '',
      email: '',
      password: '',
      department: currentDefaultDept,
      year: currentDefaultYear,
    });
    setDialog('add');
  };

  const openBulkModal = () => {
    setBulk('');
    setBulkCohort(currentDefaultYear);
    setBulkDept(currentDefaultDept);
    setDialog('bulk');
  };

  const openUploadModal = () => {
    setFile(null);
    setUploadCohort(currentDefaultYear);
    setUploadOverride(true);
    setDialog('upload');
  };

  const addOne = () => {
    const targetCohort = form.year || currentDefaultYear;
    return act(
      () => facultyApi.addStudent({
        ...form,
        year: targetCohort,
        department: form.department || currentDefaultDept,
      }),
      () => {
        if (targetCohort && targetCohort !== 'ALL') {
          setYear(targetCohort);
        }
        return `${form.roll_number} saved into ${targetCohort}`;
      }
    );
  };

  const editOne = () => {
    const payload = {
      roll_number: editingStudent.roll_number,
      full_name: editingStudent.full_name,
      section: editingStudent.section || '',
      year: editingStudent.year,
      department: editingStudent.department,
      email: editingStudent.email || '',
    };
    if (editingStudent.profile_pic_b64 !== undefined) {
      payload.profile_pic_b64 = editingStudent.profile_pic_b64 || '';
    }
    const existingPw = editingStudent.password || editingStudent.password_plain;
    if (existingPw) {
      payload.password = existingPw;
    }
    return act(() => facultyApi.addStudent(payload), `${editingStudent.roll_number} updated`);
  };

  const handleEditStudentPhoto = async (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setEditPicBusy(true);
    try {
      const b64 = await compressImageToDataUrl(f, 256);
      setEditingStudent((prev) => (prev ? { ...prev, profile_pic_b64: b64 } : prev));
    } catch (err) {
      toast(err?.message || 'Failed to read image.', 'error');
    } finally {
      setEditPicBusy(false);
      if (editPicRef.current) editPicRef.current.value = '';
    }
  };

  const addBulk = () => {
    const targetCohort = bulkCohort || currentDefaultYear;
    const targetDept = bulkDept || currentDefaultDept;
    const rawLines = bulk.split('\n').map((l) => l.trim()).filter(Boolean);
    const dataLines = rawLines.length && /^(?:roll(?:[_\s]?no|number)?|student[_\s]?id)\b/i.test(rawLines[0].split(/[,\t]/)[0].trim())
      ? rawLines.slice(1)
      : rawLines;
    const students = dataLines.map((l) => {
      const [roll_number, full_name, password, section, dept, yr] = l.split(/[,\t]/).map((x) => (x || '').trim());
      const cleanRoll = (roll_number || '').toUpperCase();
      return {
        roll_number: cleanRoll,
        full_name: full_name || cleanRoll,
        password: password || '',
        section,
        department: dept || targetDept,
        year: yr || targetCohort,
      };
    });
    return act(
      () => facultyApi.bulkStudents(students),
      (r) => {
        if (targetCohort && targetCohort !== 'ALL') {
          setYear(targetCohort);
        }
        return `${r.enrolled_count} saved into ${targetCohort}${r.errors?.length ? `, ${r.errors.length} error(s)` : ''}`;
      }
    );
  };

  const upload = () => {
    const targetCohort = uploadCohort || currentDefaultYear;
    return act(
      () => facultyApi.uploadStudents(file, targetCohort, uploadOverride),
      (r) => {
        if (targetCohort && targetCohort !== 'ALL') {
          setYear(targetCohort);
        }
        return `Imported ${r.enrolled_count} student(s) into ${targetCohort}${r.errors?.length ? ` · ${r.errors.length} row error(s)` : ''}`;
      }
    );
  };
  const resetPw = (s) => {
    setResetPwStudent(s);
    setNewPw(s.password_plain || '');
    setShowNewPw(true);
    setDialog('reset-pw');
  };

  const submitResetPw = () => {
    if (!resetPwStudent || !newPw.trim()) return;
    const roll = resetPwStudent.roll_number;
    const pw = newPw.trim();
    setDialog(null);
    setResetPwStudent(null);
    setNewPw('');
    act(() => facultyApi.studentPassword(roll, pw), 'Password updated (also for un-submitted exam enrolments)');
  };
  const del = (s) => {
    executeWithConfirm({
      title: 'Delete Student',
      message: (
        <div>
          <p style={{ margin: '0 0 8px' }}>
            Are you sure you want to permanently remove student <strong>{s.roll_number}</strong> ({s.full_name || 'Student'}) from the directory?
          </p>
          <p style={{ margin: 0, fontSize: '.82rem', color: '#64748b' }}>
            Note: Existing historical exam records and submitted papers will remain intact.
          </p>
        </div>
      ),
      confirmText: 'Delete Student',
      storageKey: 'uai_skip_delete_student',
      setConfirmModal,
      onConfirm: () => act(() => facultyApi.deleteStudent(s.roll_number), 'Student removed from directory'),
    });
  };

  const exportDirectoryCsv = () => {
    if (!rows.length) {
      toast('No students found to export', 'info');
      return;
    }
    const esc = (v) => {
      let str = String(v ?? '');
      if (/^\s*[=+\-@\t\r]/.test(str)) str = "'" + str;
      return `"${str.replace(/"/g, '""')}"`;
    };
    const headers = ['Roll Number', 'Full Name', 'Password', 'Year', 'Section', 'Department', 'Email'];
    const csvContent = [headers.join(',')];
    rows.forEach((s) => {
      const pw = s.password_plain || '';
      csvContent.push([
        esc(s.roll_number),
        esc(s.full_name),
        esc(pw),
        esc(s.year),
        esc(s.section),
        esc(s.department),
        esc(s.email),
      ].join(','));
    });
    const blob = new Blob([csvContent.join('\r\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `students_${year.toLowerCase().replace(/\s+/g, '_')}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1500);
    toast('Student directory exported to CSV with passwords', 'success');
  };

  return (
    <div className="f-page">
      <div className="f-page-head">
        <div><h1>Student Directory</h1><p>Master list of students by academic year. Slots auto-enroll students of their target year.</p></div>
        {editor && <div className="f-btn-row">
          <button className="f-btn" onClick={() => facultyApi.downloadFile('/faculty/students/template', 'Student_Directory_Template.xlsx').catch((e) => toast(e.message, 'error'))}><Download size={15} /> Excel template</button>
          <button className="f-btn" onClick={exportDirectoryCsv} title="Export current student list as CSV"><FileSpreadsheet size={15} /> Export CSV</button>
          <button className="f-btn" onClick={openUploadModal}><Upload size={15} /> Import Excel / CSV</button>
          <button className="f-btn" onClick={openBulkModal}><ClipboardList size={15} /> Paste list</button>
          <button className="f-btn f-btn-primary" onClick={openAddModal}><UserPlus size={15} /> Add student</button>
        </div>}
      </div>
      <div className="f-toolbar">
        <div className="f-segment">{[...academicYears, 'ALL'].map((y) => <button key={y} className={year === y ? 'on' : ''} onClick={() => setYear(y)}>{y === 'ALL' ? 'All years' : y}</button>)}</div>
        <div className="f-toolbar-right"><span className="f-muted">{rows.length} student(s)</span><div className="f-search"><Search size={15} /><input placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} /></div></div>
      </div>
      <section className="f-card">
        {loading && !data ? <div className="f-center-pad"><div className="spinner" /></div> : rows.length === 0 ? <Empty text={(data?.students || []).length > 0 ? `No students match "${q.trim()}".` : year === 'ALL' ? 'No students in directory yet.' : `No students in ${year} yet.`} /> : (
          <div className="f-table-wrap">
            <table className="f-table">
              <thead>
                <tr>
                  <th>Roll number</th>
                  <th>Name</th>
                  <th>
                    <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                      <span>Password</span>
                      <button
                        type="button"
                        className="f-icon-btn"
                        style={{ padding: 2, height: 20, width: 20, background: showAllPasswords ? 'rgba(3,105,161,0.1)' : 'transparent' }}
                        title={showAllPasswords ? 'Hide all passwords' : 'Show all passwords'}
                        onClick={() => setShowAllPasswords((v) => !v)}
                      >
                        {showAllPasswords ? <EyeOff size={13} /> : <Eye size={13} />}
                      </button>
                    </div>
                  </th>
                  <th>Year</th>
                  <th>Section</th>
                  <th>Department</th>
                  <th>Email</th>
                  <th />
                </tr>
              </thead>
              <tbody>{rows.map((s) => {
                const isRevealed = showAllPasswords || revealedPasswords[s.roll_number];
                const pw = s.password_plain || '';
                return (
                  <tr key={s.roll_number}>
                    <td className="mono"><b>{s.roll_number}</b></td>
                    <td>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
                        {s.profile_pic_b64 ? (
                          <img
                            src={s.profile_pic_b64}
                            alt={s.full_name}
                            style={{ width: 28, height: 28, borderRadius: '50%', objectFit: 'cover', border: '1px solid #cbd5e1', flexShrink: 0 }}
                          />
                        ) : (
                          <span style={{
                            width: 28, height: 28, borderRadius: '50%', background: '#e0f2fe', color: '#0369a1',
                            fontWeight: 750, fontSize: '.72rem', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0,
                          }}>
                            {(s.full_name || s.roll_number || 'S').slice(0, 2).toUpperCase()}
                          </span>
                        )}
                        <span>{s.full_name}</span>
                      </div>
                    </td>
                    <td className="mono" style={{ whiteSpace: 'nowrap' }}>
                      <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                        <span style={{ letterSpacing: isRevealed || !pw ? 'normal' : '2px', fontWeight: 600, color: isRevealed && pw ? '#0369a1' : '#64748b' }}>
                          {pw ? (isRevealed ? pw : '••••••••') : '—'}
                        </span>
                        {pw && (
                          <>
                            <button
                              type="button"
                              className="f-icon-btn"
                              style={{ padding: 2, height: 22, width: 22 }}
                              title={isRevealed ? 'Hide password' : 'Show password'}
                              onClick={() => setRevealedPasswords((prev) => ({ ...prev, [s.roll_number]: !prev[s.roll_number] }))}
                            >
                              {isRevealed ? <EyeOff size={13} /> : <Eye size={13} />}
                            </button>
                            <button
                              type="button"
                              className="f-icon-btn"
                              style={{ padding: 2, height: 22, width: 22 }}
                              title="Copy password"
                              onClick={async () => {
                                const ok = await copyToClipboard(pw);
                                if (ok) {
                                  setCopiedRoll(s.roll_number);
                                  setTimeout(() => setCopiedRoll(null), 1800);
                                  toast(`Password copied for ${s.roll_number}`, 'info', 2500);
                                } else {
                                  toast('Could not copy automatically — reveal and copy manually.', 'warning');
                                }
                              }}
                            >
                              {copiedRoll === s.roll_number ? <Check size={13} color="#16a34a" /> : <Copy size={13} />}
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                    <td>{s.year}</td>
                    <td>{s.section || '—'}</td>
                    <td>{s.department}</td>
                    <td>{s.email || '—'}</td>
                    <td className="nowrap">{editor && (
                      <>
                        <button className="f-icon-btn" title="Edit student" onClick={() => { setEditingStudent({ ...s }); setDialog('edit'); }}><Edit2 size={14} /></button>
                        <button className="f-icon-btn" title="Reset password" onClick={() => resetPw(s)}><KeyRound size={14} /></button>
                        {user?.role === 'SUPER_ADMIN' && (
                          <button className="f-icon-btn danger" title="Remove" onClick={() => del(s)}><Trash2 size={14} /></button>
                        )}
                      </>
                    )}</td>
                  </tr>
                );
              })}</tbody>
            </table>
          </div>
        )}
      </section>

      {dialog === 'add' && (
        <Modal title={`Add student ${year === 'ALL' ? '' : `— ${year}`}`} onClose={() => setDialog(null)} closeDisabled={busy} width={600}
          footer={<><button className="f-btn" disabled={busy} onClick={() => setDialog(null)}>Cancel</button><button className="f-btn f-btn-primary" disabled={busy || !form.roll_number?.trim() || !form.full_name?.trim()} onClick={addOne}>Save</button></>}>
          <div className="f-grid2">
            <Field label="Roll number *"><input className="mono" value={form.roll_number} onChange={(e) => {
              const roll = e.target.value.toUpperCase();
              const autoPw = roll.length >= 5 ? `exam${roll.slice(-5)}` : '';
              setForm({ ...form, roll_number: roll, password: form.password && form.password !== `exam${form.roll_number.slice(-5)}` ? form.password : autoPw });
            }} /></Field>
            <Field label="Full name *"><input value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></Field>
            <Field label="Section"><input value={form.section} onChange={(e) => setForm({ ...form, section: e.target.value })} /></Field>
            <Field label="Academic Year">
              <select value={form.year || currentDefaultYear} onChange={(e) => setForm({ ...form, year: e.target.value })}>
                {academicYears.map((y) => <option key={y} value={y}>{y}</option>)}
              </select>
            </Field>
            <Field label="Department">
              <select value={form.department || currentDefaultDept} onChange={(e) => setForm({ ...form, department: e.target.value })}>
                {departmentsList.map((d) => <option key={d} value={d}>{d}</option>)}
              </select>
            </Field>
            <Field label="Email"><input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
            <Field label="Password" hint="Leave blank to auto-generate exam + roll suffix (e.g. exam12501)"><input type="text" name="uai_dir_student_pw_add" autoComplete="off" data-lpignore="true" data-1p-ignore="true" spellCheck={false} value={form.password} placeholder={form.roll_number && form.roll_number.length >= 5 ? `exam${form.roll_number.slice(-5)}` : 'e.g. exam12501'} onChange={(e) => setForm({ ...form, password: e.target.value })} /></Field>
          </div>
        </Modal>
      )}

      {dialog === 'edit' && editingStudent && (
        <Modal title={`Edit student — ${editingStudent.roll_number}`} onClose={() => { setDialog(null); setEditingStudent(null); }} closeDisabled={busy || editPicBusy} width={600}
          footer={<><button className="f-btn" disabled={busy || editPicBusy} onClick={() => { setDialog(null); setEditingStudent(null); }}>Cancel</button><button className="f-btn f-btn-primary" disabled={busy || editPicBusy || !editingStudent.full_name?.trim()} onClick={editOne}>Save Changes</button></>}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 14, padding: '10px 12px', marginBottom: 14, borderRadius: 10, background: '#f8fafc', border: '1px solid #e2e8f0' }}>
            {editingStudent.profile_pic_b64 ? (
              <img
                src={editingStudent.profile_pic_b64}
                alt={editingStudent.full_name}
                style={{ width: 54, height: 54, borderRadius: '50%', objectFit: 'cover', border: '2px solid #cbd5e1', flexShrink: 0 }}
              />
            ) : (
              <span style={{
                width: 54, height: 54, borderRadius: '50%', background: '#e0f2fe', color: '#0369a1',
                fontWeight: 800, fontSize: '1.05rem', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0,
              }}>
                {(editingStudent.full_name || editingStudent.roll_number || 'S').slice(0, 2).toUpperCase()}
              </span>
            )}
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ fontWeight: 700, fontSize: '.9rem', color: '#0f172a' }}>Profile Photo</div>
              <div style={{ fontSize: '.78rem', color: '#64748b' }}>Syncs immediately with Student Portal &amp; Live Monitor.</div>
            </div>
            <input ref={editPicRef} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={handleEditStudentPhoto} />
            <div style={{ display: 'flex', gap: 6, flexShrink: 0 }}>
              <button type="button" className="f-btn sm" disabled={busy || editPicBusy} onClick={() => editPicRef.current?.click()}>
                <Camera size={13} /> {editPicBusy ? 'Loading…' : editingStudent.profile_pic_b64 ? 'Change' : 'Upload'}
              </button>
              {editingStudent.profile_pic_b64 && (
                <button type="button" className="f-btn sm" disabled={busy || editPicBusy} onClick={() => setEditingStudent((prev) => (prev ? { ...prev, profile_pic_b64: '' } : prev))}>
                  Remove
                </button>
              )}
            </div>
          </div>
          <div className="f-grid2">
            <Field label="Roll number"><input className="mono" disabled value={editingStudent.roll_number} /></Field>
            <Field label="Full name *"><input value={editingStudent.full_name} onChange={(e) => setEditingStudent({ ...editingStudent, full_name: e.target.value })} /></Field>
            <Field label="Section"><input value={editingStudent.section || ''} onChange={(e) => setEditingStudent({ ...editingStudent, section: e.target.value })} /></Field>
            <Field label="Academic Year">
              <select value={editingStudent.year || currentDefaultYear} onChange={(e) => setEditingStudent({ ...editingStudent, year: e.target.value })}>
                {editingStudent.year && !academicYears.includes(editingStudent.year) && (
                  <option value={editingStudent.year}>{editingStudent.year}</option>
                )}
                {academicYears.map((y) => <option key={y} value={y}>{y}</option>)}
              </select>
            </Field>
            <Field label="Department">
              <select value={editingStudent.department || currentDefaultDept} onChange={(e) => setEditingStudent({ ...editingStudent, department: e.target.value })}>
                {editingStudent.department && !departmentsList.includes(editingStudent.department) && (
                  <option value={editingStudent.department}>{editingStudent.department}</option>
                )}
                {departmentsList.map((d) => <option key={d} value={d}>{d}</option>)}
              </select>
            </Field>
            <Field label="Email"><input type="email" value={editingStudent.email || ''} onChange={(e) => setEditingStudent({ ...editingStudent, email: e.target.value })} /></Field>
          </div>
        </Modal>
      )}

      {dialog === 'bulk' && (
        <Modal title="Paste students list" subtitle="One per line: roll number, name, password, section (password & section optional)." onClose={() => setDialog(null)} closeDisabled={busy} width={640}
          footer={<><button className="f-btn" disabled={busy} onClick={() => setDialog(null)}>Cancel</button><button className="f-btn f-btn-primary" disabled={busy || !bulk.trim()} onClick={addBulk}>Save all</button></>}>
          <div className="f-grid2" style={{ marginBottom: 12 }}>
            <Field label="Target Academic Cohort / Section *">
              <select value={bulkCohort || currentDefaultYear} onChange={(e) => setBulkCohort(e.target.value)} style={{ width: '100%' }}>
                {academicYears.map((y) => <option key={y} value={y}>{y}</option>)}
              </select>
            </Field>
            <Field label="Department">
              <select value={bulkDept || currentDefaultDept} onChange={(e) => setBulkDept(e.target.value)} style={{ width: '100%' }}>
                {departmentsList.map((d) => <option key={d} value={d}>{d}</option>)}
              </select>
            </Field>
          </div>
          <textarea className="f-textarea mono" rows={12} value={bulk} onChange={(e) => setBulk(e.target.value)} placeholder={'EX2026001, Aarav Sharma, exam2026, A\nEX2026002, Diya Patel, exam2026, A'} />
        </Modal>
      )}
      {dialog === 'upload' && (
        <Modal title="Import from Excel / CSV" subtitle="Columns detected automatically: Roll Number, Full Name, Year, Department, Section, Email, Password." onClose={() => setDialog(null)} closeDisabled={busy} width={580}
          footer={<><button className="f-btn" disabled={busy} onClick={() => setDialog(null)}>Cancel</button><button className="f-btn f-btn-primary" disabled={busy || !file} onClick={upload}>{busy ? 'Importing…' : 'Import'}</button></>}>
          <div style={{ marginBottom: 14 }}>
            <Field label="Target Academic Cohort / Section *">
              <select
                value={uploadCohort || currentDefaultYear}
                onChange={(e) => setUploadCohort(e.target.value)}
                style={{ width: '100%', padding: '8px 10px', borderRadius: 6, fontSize: '.9rem' }}
              >
                {academicYears.map((y) => (
                  <option key={y} value={y}>{y}</option>
                ))}
              </select>
            </Field>
          </div>
          <div style={{ marginBottom: 14 }}>
            <Field label="Select Excel (.xlsx) or CSV file *">
              <input type="file" accept=".xlsx,.csv" onChange={(e) => setFile(e.target.files?.[0] || null)} />
            </Field>
          </div>
          <div style={{ padding: '12px 14px', background: '#f8fafc', borderRadius: 8, border: '1px solid #e2e8f0' }}>
            <label style={{ display: 'flex', alignItems: 'flex-start', gap: 10, cursor: 'pointer' }}>
              <input
                type="checkbox"
                style={{ marginTop: 3 }}
                checked={uploadOverride}
                onChange={(e) => setUploadOverride(e.target.checked)}
              />
              <div>
                <strong style={{ fontSize: '.88rem', color: '#0f172a' }}>
                  Assign all uploaded students to {uploadCohort || currentDefaultYear}
                </strong>
                <p style={{ margin: '3px 0 0', fontSize: '.78rem', color: '#64748b', lineHeight: 1.35 }}>
                  Enables importing a separate file for each section or division even if the file's "Year" column says "2nd Year" or is empty.
                </p>
              </div>
            </label>
          </div>
        </Modal>
      )}

      {dialog === 'reset-pw' && resetPwStudent && (
        <Modal
          title={`Reset Password — ${resetPwStudent.roll_number}`}
          subtitle={resetPwStudent.full_name || 'Student Directory Account'}
          width={440}
          closeDisabled={busy}
          onClose={() => { setDialog(null); setResetPwStudent(null); setNewPw(''); }}
          footer={
            <>
              <button
                type="button"
                className="f-btn"
                disabled={busy}
                onClick={() => { setDialog(null); setResetPwStudent(null); setNewPw(''); }}
              >
                Cancel
              </button>
              <button
                type="button"
                className="f-btn f-btn-primary"
                disabled={!newPw.trim() || busy}
                onClick={submitResetPw}
              >
                Update Password
              </button>
            </>
          }
        >
          <p style={{ margin: '0 0 12px', color: 'var(--l-muted)', fontSize: '.82rem' }}>
            Also updates any un-submitted exam enrolments for this student.
          </p>
          <Field label="New Password *">
            <div className="f-input-icon">
              <KeyRound size={15} />
              <input
                type={showNewPw ? 'text' : 'password'}
                name="uai_dir_student_pw_reset"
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
                onKeyDown={(e) => { if (e.key === 'Enter' && newPw.trim() && !busy) submitResetPw(); }}
                placeholder="e.g. TempPass@123"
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
          </Field>
        </Modal>
      )}

      {confirmModal && (
        <FacultyConfirmModal {...confirmModal} onClose={() => setConfirmModal(null)} />
      )}
    </div>
  );
}
