import React, { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { Modal, Field, Toggle } from './common';
import { getStoredAcademicYears, getStoredDepartments, LANGUAGE_OPTIONS, useToast } from './facultyUtils';
import { facultyApi } from '../../services/api';
import { useBranding } from '../../hooks/useBranding';

const toLocalDatetimeValue = (iso) => {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

const buildAutoTitle = (subjectName, examType) => (
  subjectName
    ? `${subjectName} — ${examType === 'MCQ' ? 'Multiple Choice Examination' : 'Laboratory Examination'}`
    : ''
);

// Secure password generation with fallback for insecure/non-crypto environments
const randomPw = (prefix) => {
  try {
    if (typeof window !== 'undefined' && window.crypto && window.crypto.getRandomValues) {
      const array = new Uint8Array(8);
      window.crypto.getRandomValues(array);
      return prefix + Array.from(array, b => b.toString(36).padStart(2, '0')).join('').slice(0, 8);
    }
  } catch { /* ignore fallback */ }
  return prefix + Math.random().toString(36).slice(2, 10);
};

export default function SlotFormModal({ slot, user, onClose, onSaved }) {
  const { branding } = useBranding();
  const brandPrefix = ((branding?.short_name || 'EXAM').trim() || 'EXAM');
  const defaultExamId = `${brandPrefix}-`;

  const editing = !!slot;
  const live = slot?.status === 'LAUNCHED';
  const toast = useToast();
  const [subjects, setSubjects] = useState([]);
  const [academicYears, setAcademicYears] = useState(getStoredAcademicYears);
  const [departmentsList, setDepartmentsList] = useState(getStoredDepartments);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [availableUsers, setAvailableUsers] = useState([]);
  const [f, setF] = useState(() => ({
    exam_type: slot?.exam_type || 'LAB',
    allow_viva_pause: slot?.allow_viva_pause ?? true,
    shuffle_questions: slot?.shuffle_questions ?? true,
    shuffle_options: slot?.shuffle_options ?? true,
    negative_marking: slot?.negative_marking ?? false,
    negative_factor: slot?.negative_factor ?? 0.25,
    exam_lab_id: slot?.exam_lab_id ?? null,
    exam_title: slot?.exam_title || '',
    subject_id: slot?.subject_id || '',
    subject_code: slot?.subject_code || '',
    subject_name: slot?.subject_name || '',
    faculty_in_charge: slot?.faculty_in_charge || user?.full_name || '',
    faculty_email: slot?.faculty_email || user?.email || '',
    target_year: slot?.target_year || (getStoredAcademicYears()[0] || '1st Year'),
    department: slot?.department || user?.department || (getStoredDepartments()[0] || 'Computer Science & Engineering'),
    room: slot?.room || '',
    instructions: slot?.instructions || '',
    entry_password: editing ? '' : randomPw('entry-'),
    viva_password: editing ? '' : randomPw('viva-s-'),
    viva_end_password: editing ? '' : randomPw('viva-e-'),
    finish_password: editing ? '' : randomPw('finish-'),
    duration_mins: slot?.duration_mins || (slot?.exam_type === 'MCQ' ? 60 : 180),
    num_sets: slot?.num_sets || 4,
    allowed_languages: slot?.allowed_languages || [],
    sql_dialect: slot?.sql_dialect || 'mysql',
    require_agent: slot?.require_agent ?? true,
    block_vm: slot?.block_vm ?? true,
    auto_lock: slot?.auto_lock ?? true,
    max_violations: slot?.max_violations || 10,
    enable_camera_proctoring: slot?.enable_camera_proctoring ?? true,
    audio_proctoring: slot?.audio_proctoring ?? false,
    allow_file_create: slot?.allow_file_create ?? true,
    allow_code_completion: slot?.allow_code_completion ?? true,
    assigned_invigilators: slot?.assigned_invigilators || [],
    late_entry_mins: slot ? (slot.late_entry_mins ?? 0) : 30,
    scheduled_start: toLocalDatetimeValue(slot?.scheduled_start),
    auto_enroll: false,
  }));
  const set = (k) => (v) => {
    if (v && v.target) {
      let val = v.target.value;
      if (v.target.type === 'number') {
        if (val === '') {
          setF((x) => ({ ...x, [k]: '' }));
          return;
        }
        val = val.replace(/^0+(?=\d)/, '');
        const num = Number(val);
        setF((x) => ({ ...x, [k]: isNaN(num) ? val : num }));
        return;
      }
      setF((x) => ({ ...x, [k]: val }));
    } else {
      setF((x) => ({ ...x, [k]: v }));
    }
  };

  const handleNumBlur = (k, fallback, min, max) => () => {
    setF((x) => {
      let val = x[k];
      if (val === '' || val === null || isNaN(Number(val))) {
        val = fallback;
      } else {
        val = Number(val);
        if (min !== undefined && val < min) val = min;
        if (max !== undefined && val > max) val = max;
      }
      return { ...x, [k]: val };
    });
  };

  useEffect(() => {
    let alive = true;
    facultyApi.subjects().then((r) => { if (alive) setSubjects(r.subjects || []); }).catch(() => {});
    facultyApi.users().then((r) => { if (alive) setAvailableUsers(r.users || []); }).catch(() => {});
    facultyApi.academicYears().then((r) => {
      if (!alive) return;
      if (r?.years?.length) {
        setAcademicYears(r.years);
        try { localStorage.setItem('uai_academic_years', JSON.stringify(r.years)); } catch {}
        if (!slot) {
          setF((prev) => ({
            ...prev,
            target_year: (prev.target_year && (r.years.includes(prev.target_year) || prev.target_year === 'ALL'))
              ? prev.target_year
              : (r.years[0] || '1st Year'),
          }));
        }
      }
    }).catch(() => {});
    facultyApi.departments?.().then((r) => {
      if (!alive) return;
      if (r?.departments?.length) {
        setDepartmentsList(r.departments);
        try { localStorage.setItem('uai_faculty_departments', JSON.stringify(r.departments)); } catch {}
        if (!slot) {
          setF((prev) => ({
            ...prev,
            department: (prev.department && r.departments.includes(prev.department))
              ? prev.department
              : (r.departments[0] || prev.department),
          }));
        }
      }
    }).catch(() => {});
    return () => { alive = false; };
  }, [slot]);

  const effectiveExamLabId = f.exam_lab_id !== null ? f.exam_lab_id : defaultExamId;

  const setExamType = (type) => {
    if (live) return;
    setF((x) => {
      const prevAuto = buildAutoTitle(x.subject_name, x.exam_type);
      const nextAuto = buildAutoTitle(x.subject_name, type);
      const shouldUpdateTitle = !x.exam_title.trim() || x.exam_title === prevAuto;
      return {
        ...x,
        exam_type: type,
        duration_mins: type === 'MCQ' ? 60 : 180,
        exam_title: shouldUpdateTitle ? (nextAuto || x.exam_title) : x.exam_title,
      };
    });
  };

  const pickSubject = (id) => {
    const s = subjects.find((x) => x.id === id);
    setF((x) => {
      const curId = x.exam_lab_id !== null ? x.exam_lab_id : defaultExamId;
      const prevAuto = buildAutoTitle(x.subject_name, x.exam_type);
      const nextAuto = buildAutoTitle(s?.subject_name || '', x.exam_type);
      const shouldUpdateTitle = !x.exam_title.trim() || x.exam_title === prevAuto;
      return {
        ...x,
        subject_id: id,
        subject_code: s?.subject_code || '',
        subject_name: s?.subject_name || '',
        exam_title: shouldUpdateTitle ? nextAuto : x.exam_title,
        exam_lab_id: curId.endsWith('-') && s ? `${curId}${s.subject_code}` : x.exam_lab_id,
        allowed_languages: s && /dbms|database/i.test(s.subject_name) && !x.allowed_languages.length ? ['sql', 'python'] : x.allowed_languages,
      };
    });
  };
  const toggleLang = (id) => setF((x) => ({ ...x, allowed_languages: x.allowed_languages.includes(id) ? x.allowed_languages.filter((l) => l !== id) : [...x.allowed_languages, id] }));

  const submit = async (e) => {
    e.preventDefault();
    setError('');
    if (!f.faculty_in_charge.trim()) { setError('Faculty in charge is required.'); return; }
    setBusy(true);
    try {
      let schedStart = null;
      if (f.scheduled_start) {
        const d = new Date(f.scheduled_start);
        if (!isNaN(d.getTime())) schedStart = d.toISOString();
      }
      const body = {
        ...f,
        exam_lab_id: effectiveExamLabId,
        duration_mins: Number(f.duration_mins) || (f.exam_type === 'MCQ' ? 60 : 180),
        num_sets: Number(f.num_sets) || 4,
        late_entry_mins: Number(f.late_entry_mins) || 0,
        max_violations: Number(f.max_violations) || 10,
        negative_factor: isNaN(Number(f.negative_factor)) ? 0.25 : Number(f.negative_factor),
        scheduled_start: schedStart,
      };
      let res;
      if (editing) {
        delete body.exam_lab_id; delete body.auto_enroll;
        const wasVivaDisabled = slot?.allow_viva_pause === false || slot?.exam_type === 'MCQ';
        const nowVivaEnabled = body.exam_type !== 'MCQ' && body.allow_viva_pause !== false;
        if (wasVivaDisabled && nowVivaEnabled && (!String(body.viva_password || '').trim() || !String(body.viva_end_password || '').trim())) {
          setError('Please set or generate both Viva Start and Viva End passwords when enabling Viva Voce pause.');
          setBusy(false);
          return;
        }
        for (const pwKey of ['entry_password', 'viva_password', 'viva_end_password', 'finish_password']) {
          if (!String(body[pwKey] || '').trim()) {
            delete body[pwKey];
          } else if (String(body[pwKey]).trim().length < 4) {
            setError(`${pwKey.replace(/_/g, ' ')} must be at least 4 characters.`);
            setBusy(false);
            return;
          }
        }
        const payload = live
          ? Object.fromEntries(['faculty_in_charge', 'room', 'instructions', 'max_violations', 'auto_lock', 'enable_camera_proctoring', 'audio_proctoring', 'require_agent', 'block_vm', 'late_entry_mins', 'allow_code_completion', 'assigned_invigilators'].map((k) => [k, body[k]]))
          : body;
        res = await facultyApi.updateSlot(slot.id, payload);
        toast('Exam slot updated.', 'success');
        onSaved(res.slot || res);
      } else {
        if (body.exam_type === 'MCQ' || !body.allow_viva_pause) {
          delete body.viva_password;
          delete body.viva_end_password;
        }
        res = await facultyApi.createSlot(body);
        toast(`Created ${res.slot.exam_lab_id}${res.enrolled ? ` — ${res.enrolled} students enrolled & distributed across sets` : ''}.`, 'success', 7000);
        onSaved(res.slot, res.enrolled);
      }
    } catch (ex) {
      setError(ex.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title={editing ? `Edit ${slot.exam_lab_id}` : 'Create examination slot'} subtitle={live ? 'Exam is LIVE — only operational settings can be changed.' : 'Every slot appears in the slot list with its subject and faculty in charge.'} onClose={onClose} closeDisabled={busy} width={800}
      footer={<><button className="f-btn" onClick={onClose} disabled={busy} type="button">Cancel</button><button className="f-btn f-btn-primary" form="slot-form" disabled={busy}>{busy ? 'Saving…' : editing ? 'Save changes' : 'Create slot'}</button></>}>
      <form id="slot-form" onSubmit={submit}>
        {error && <div className="f-alert">{error}</div>}

        <div style={{ marginBottom: 16 }}>
          <div className="f-section-title" style={{ marginTop: 0 }}>Examination Mode</div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 10, width: '100%', boxSizing: 'border-box' }}>
            <button
              type="button"
              disabled={live}
              className="f-btn"
              style={{
                padding: '10px 14px',
                textAlign: 'left',
                display: 'flex',
                flexDirection: 'column',
                gap: 4,
                whiteSpace: 'normal',
                width: '100%',
                minWidth: 0,
                boxSizing: 'border-box',
                border: f.exam_type === 'LAB' ? '2px solid #2563eb' : '1px solid var(--border, #d5dce6)',
                background: f.exam_type === 'LAB' ? '#eff6ff' : 'var(--surface, #ffffff)',
                color: '#0f172a',
                borderRadius: 8,
                cursor: live ? 'not-allowed' : 'pointer',
              }}
              onClick={() => setExamType('LAB')}
            >
              <div style={{ fontWeight: 700, fontSize: '.9rem', display: 'flex', alignItems: 'center', gap: 6, color: '#0f172a', whiteSpace: 'normal' }}>
                💻 Laboratory Exam (Hands-on Coding)
              </div>
              <div style={{ fontSize: '.75rem', color: '#475569', whiteSpace: 'normal', lineHeight: 1.35 }}>
                Polyglot editor, compiler terminal, private SQL databases, optional Viva Voce pause.
              </div>
            </button>
            <button
              type="button"
              disabled={live}
              className="f-btn"
              style={{
                padding: '10px 14px',
                textAlign: 'left',
                display: 'flex',
                flexDirection: 'column',
                gap: 4,
                whiteSpace: 'normal',
                width: '100%',
                minWidth: 0,
                boxSizing: 'border-box',
                border: f.exam_type === 'MCQ' ? '2px solid #2563eb' : '1px solid var(--border, #d5dce6)',
                background: f.exam_type === 'MCQ' ? '#eff6ff' : 'var(--surface, #ffffff)',
                color: '#0f172a',
                borderRadius: 8,
                cursor: live ? 'not-allowed' : 'pointer',
              }}
              onClick={() => setExamType('MCQ')}
            >
              <div style={{ fontWeight: 700, fontSize: '.9rem', display: 'flex', alignItems: 'center', gap: 6, color: '#0f172a', whiteSpace: 'normal' }}>
                📝 Multiple Choice / Quiz Exam (MCQ)
              </div>
              <div style={{ fontSize: '.75rem', color: '#475569', whiteSpace: 'normal', lineHeight: 1.35 }}>
                Anti-cheat question & option jumbling, negative marking, instant auto-grading.
              </div>
            </button>
          </div>
        </div>

        <div className="f-section-title">Exam identity</div>
        <div className="f-grid3">
          <Field label="Exam Lab ID *" hint={`Students type this to log in (e.g. ${brandPrefix}-CS101).`}><input required disabled={editing} value={effectiveExamLabId} onChange={(e) => set('exam_lab_id')(e.target.value.toUpperCase())} className="mono" /></Field>
          <Field label="Subject *">
            <select required value={f.subject_id} onChange={(e) => pickSubject(e.target.value)} disabled={live}>
              <option value="">Select subject…</option>
              {f.subject_id && !subjects.some((s) => s.id === f.subject_id) && (
                <option value={f.subject_id}>
                  {[f.subject_code, f.subject_name].filter(Boolean).join(' — ') || f.subject_id}
                </option>
              )}
              {subjects.map((s) => <option key={s.id} value={s.id}>{s.subject_code} — {s.subject_name}</option>)}
            </select>
          </Field>
          <Field label="Target year">
            <select value={f.target_year} onChange={set('target_year')} disabled={live}>
              {f.target_year && f.target_year !== 'ALL' && !academicYears.includes(f.target_year) && (
                <option value={f.target_year}>{f.target_year}</option>
              )}
              {academicYears.map((y) => <option key={y} value={y}>{y}</option>)}
              <option value="ALL">All years</option>
            </select>
          </Field>
          <Field label="Exam title *" span={2}><input required value={f.exam_title} onChange={set('exam_title')} disabled={live} /></Field>
          <Field label="Room / Lab"><input value={f.room} onChange={set('room')} placeholder="e.g. Lab 3, Block B" /></Field>
          <Field label="Faculty in charge *" hint="Shown on the slot list and student screens."><input required value={f.faculty_in_charge} onChange={set('faculty_in_charge')} /></Field>
          <Field label="Faculty email"><input type="email" value={f.faculty_email} onChange={set('faculty_email')} disabled={live} /></Field>
          <Field label="School / Department *" hint="Academic school or department">
            <select
              value={f.department}
              onChange={set('department')}
              disabled={live}
              style={{ width: '100%' }}
            >
              {departmentsList.map((d) => (
                <option key={d} value={d}>{d}</option>
              ))}
              {f.department && !departmentsList.includes(f.department) && (
                <option value={f.department}>{f.department}</option>
              )}
            </select>
          </Field>
        </div>

        <div className="f-section-title">Timing & papers</div>
        <div className="f-grid4" style={{ alignItems: 'start' }}>
          <Field label={<span style={{ whiteSpace: 'nowrap' }}>Duration (minutes)</span>}><input type="number" min={5} max={1440} value={f.duration_mins} onChange={set('duration_mins')} onFocus={(e) => e.target.select()} onBlur={handleNumBlur('duration_mins', f.exam_type === 'MCQ' ? 60 : 180, 5, 1440)} disabled={live} /></Field>
          <Field label={<span style={{ whiteSpace: 'nowrap' }}>Question sets</span>}><input type="number" min={1} max={8} value={f.num_sets} onChange={set('num_sets')} onFocus={(e) => e.target.select()} onBlur={handleNumBlur('num_sets', 4, 1, 8)} disabled={live} /></Field>
          <Field
            label={<span style={{ whiteSpace: 'nowrap', letterSpacing: '0.02em' }}>Late entry window (min)</span>}
            hint={
              <span>
                {Number(f.late_entry_mins) > 0
                  ? `${+(Number(f.late_entry_mins) / 60).toFixed(2)} hrs from start · 0 = no limit`
                  : '0 = no limit (anytime)'}
                <span style={{ display: 'inline-flex', gap: 4, marginLeft: 6, flexWrap: 'wrap' }}>
                  {[[30, '30m'], [60, '1h'], [120, '2h'], [0, 'None']].map(([mins, lbl]) => (
                    <button
                      key={lbl}
                      type="button"
                      className="f-link"
                      style={{
                        fontSize: '.68rem',
                        fontWeight: Number(f.late_entry_mins) === mins ? 800 : 600,
                        textDecoration: 'underline',
                        padding: '0 2px',
                      }}
                      onClick={() => setF((prev) => ({ ...prev, late_entry_mins: mins }))}
                    >
                      {lbl}
                    </button>
                  ))}
                </span>
              </span>
            }
          >
            <input type="number" min={0} max={1440} value={f.late_entry_mins} onChange={set('late_entry_mins')} onFocus={(e) => e.target.select()} onBlur={handleNumBlur('late_entry_mins', 30, 0, 1440)} />
          </Field>
          <Field
            label={<span style={{ whiteSpace: 'nowrap' }}>Auto-launch date &amp; time</span>}
            hint={f.scheduled_start ? (
              <span>
                Auto-launches at selected local time ·{' '}
                <button
                  type="button"
                  className="f-link"
                  style={{ fontSize: '.7rem', padding: 0, textDecoration: 'underline' }}
                  disabled={live}
                  onClick={() => setF((prev) => ({ ...prev, scheduled_start: '' }))}
                >
                  Clear schedule
                </button>
              </span>
            ) : 'Optional: automatically launch exam at this time (local timezone)'}
          >
            <input type="datetime-local" value={f.scheduled_start} onChange={set('scheduled_start')} disabled={live} />
          </Field>
        </div>

        {f.exam_type === 'MCQ' ? (
          <>
            <div className="f-section-title">MCQ Anti-Cheating & Scoring Rules</div>
            <div className="f-grid2" style={{ marginBottom: 12 }}>
              <Toggle checked={f.shuffle_questions} onChange={set('shuffle_questions')} disabled={live} label="Jumble Question Order per Candidate" hint="Questions are randomly re-ordered per candidate so students sitting side-by-side get different sequences." />
              <Toggle checked={f.shuffle_options} onChange={set('shuffle_options')} disabled={live} label="Jumble Option Choices per Candidate" hint="Options A/B/C/D are randomized per student to defeat adjacent visual cheating." />
              <Toggle checked={f.negative_marking} onChange={set('negative_marking')} disabled={live} label="Enable Negative Marking" hint="Penalize incorrect attempts according to the deduction factor." />
              {f.negative_marking && (
                <Field label="Negative Deduction Factor" hint="e.g. 0.25 = deduct 1/4 of question points for wrong answers">
                  <input type="number" step="0.05" min={0} max={1} value={f.negative_factor} onChange={set('negative_factor')} onFocus={(e) => e.target.select()} onBlur={handleNumBlur('negative_factor', 0.25, 0, 1)} disabled={live} />
                </Field>
              )}
            </div>
            <div className="f-section-title">Passwords</div>
            <div className="f-grid2">
              <Field label="Entry password" hint={editing ? 'Leave blank to keep current password' : 'Announced in the room to unlock login'}>
                <div className="f-input-btn"><input required={!editing} minLength={editing ? undefined : 4} placeholder={editing ? 'Leave blank to keep current' : ''} value={f.entry_password} onChange={set('entry_password')} className="mono" disabled={live} />{!live && <button type="button" onClick={() => set('entry_password')(randomPw('entry-'))} title="Generate"><RefreshCw size={13} /></button>}</div>
              </Field>
              <Field label="Finish password" hint={editing ? 'Leave blank to keep current password' : 'Invigilator: authorise final submission'}>
                <div className="f-input-btn"><input required={!editing} minLength={editing ? undefined : 4} placeholder={editing ? 'Leave blank to keep current' : ''} value={f.finish_password} onChange={set('finish_password')} className="mono" disabled={live} />{!live && <button type="button" onClick={() => set('finish_password')(randomPw('finish-'))} title="Generate"><RefreshCw size={13} /></button>}</div>
              </Field>
            </div>
          </>
        ) : (
          <>
            <div className="f-section-title">Viva Voce Configuration</div>
            <div style={{ marginBottom: 14 }}>
              <Toggle
                checked={f.allow_viva_pause}
                onChange={set('allow_viva_pause')}
                disabled={live}
                label="Allow Pause for Viva Voce"
                hint="When disabled, Viva Voce pause is completely removed: students cannot pause the examination and can only submit."
              />
            </div>
            <div className="f-section-title">Passwords</div>
            <div className="f-grid2">
              <Field label="Entry password" hint={editing ? 'Leave blank to keep current password' : 'Announced in the room to unlock login'}>
                <div className="f-input-btn"><input required={!editing} minLength={editing ? undefined : 4} placeholder={editing ? 'Leave blank to keep current' : ''} value={f.entry_password} onChange={set('entry_password')} className="mono" disabled={live} />{!live && <button type="button" onClick={() => set('entry_password')(randomPw('entry-'))} title="Generate"><RefreshCw size={13} /></button>}</div>
              </Field>
              <Field label="Finish password" hint={editing ? 'Leave blank to keep current password' : 'Invigilator: authorise final submission'}>
                <div className="f-input-btn"><input required={!editing} minLength={editing ? undefined : 4} placeholder={editing ? 'Leave blank to keep current' : ''} value={f.finish_password} onChange={set('finish_password')} className="mono" disabled={live} />{!live && <button type="button" onClick={() => set('finish_password')(randomPw('finish-'))} title="Generate"><RefreshCw size={13} /></button>}</div>
              </Field>
              {f.allow_viva_pause && (
                <>
                  <Field label="Viva Start password" hint={editing ? 'Leave blank to keep current' : 'Shareable: pauses student exam for viva'}>
                    <div className="f-input-btn"><input required={!editing} minLength={editing ? undefined : 4} placeholder={editing ? 'Leave blank to keep current' : ''} value={f.viva_password} onChange={set('viva_password')} className="mono" disabled={live} />{!live && <button type="button" onClick={() => set('viva_password')(randomPw('viva-s-'))} title="Generate"><RefreshCw size={13} /></button>}</div>
                  </Field>
                  <Field label="Viva End password" hint={editing ? 'Leave blank to keep current' : 'Restricted: resumes exam after viva'}>
                    <div className="f-input-btn"><input required={!editing} minLength={editing ? undefined : 4} placeholder={editing ? 'Leave blank to keep current' : ''} value={f.viva_end_password} onChange={set('viva_end_password')} className="mono" disabled={live} />{!live && <button type="button" onClick={() => set('viva_end_password')(randomPw('viva-e-'))} title="Generate"><RefreshCw size={13} /></button>}</div>
                  </Field>
                </>
              )}
            </div>

            <div className="f-section-title">Languages & SQL lab</div>
            <div className="f-chips">
              {LANGUAGE_OPTIONS.map(([id, label]) => (
                <button type="button" key={id} disabled={live} className={`f-chip ${f.allowed_languages.includes(id) ? 'on' : ''}`} onClick={() => toggleLang(id)}>{label}</button>
              ))}
              <span className="f-muted" style={{ fontSize: '.75rem' }}>{f.allowed_languages.length ? `${f.allowed_languages.length} selected` : 'None selected = all languages allowed'}</span>
            </div>
            <div className="f-grid2" style={{ marginTop: 10 }}>
              <Field label="SQL engine for .sql files" hint="Each student gets a private database">
                <select value={f.sql_dialect} onChange={set('sql_dialect')} disabled={live}>
                  <option value="mysql">MySQL (MariaDB 11 LTS)</option><option value="postgresql">PostgreSQL 16</option><option value="sqlite">SQLite 3</option>
                </select>
              </Field>
            </div>
          </>
        )}

        <div className="f-section-title">Security & Policy</div>
        <div className="f-grid2">
          <Toggle checked={f.require_agent} onChange={set('require_agent')} label="Require security agent (Windows / macOS / Linux)" hint="Students cannot start (and are blocked mid-exam) unless the kiosk agent is running." />
          <Toggle checked={f.block_vm} onChange={set('block_vm')} label="Block Virtual Machines & Containers" hint="Rejects students running inside VMware, VirtualBox, QEMU/KVM, Hyper-V guests, Parallels, UTM, WSL, or virtualized browsers." />
          <Toggle checked={f.auto_lock} onChange={set('auto_lock')} label="Auto-lock on threshold" hint="Lock a workstation automatically when its violation points reach the threshold." />
          <Field label="Auto-lock threshold (violation points)" hint={!f.auto_lock ? 'Enable Auto-lock on threshold above for this limit to lock automatically.' : undefined}>
            <input type="number" min={1} max={1000} disabled={!f.auto_lock} style={!f.auto_lock ? { opacity: 0.6 } : undefined} value={f.max_violations} onChange={set('max_violations')} onFocus={(e) => e.target.select()} onBlur={handleNumBlur('max_violations', 10, 1, 1000)} />
          </Field>
          <Toggle checked={f.enable_camera_proctoring} onChange={set('enable_camera_proctoring')} label="Camera Proctoring (Webcam & Face Monitor)" hint="Default ON. Captures webcam snapshots and flags blocked lenses on systems with a camera. Desktops with no camera attached are never penalized." />
          <Toggle checked={f.audio_proctoring} onChange={set('audio_proctoring')} label="Audio Recognition (Speech Detection)" hint="Detect sustained candidate speech via microphone (temporarily pauses automatically during system & faculty voice warnings). Off by default." />
          {f.exam_type === 'LAB' && (
            <>
              <Toggle checked={f.allow_code_completion} onChange={set('allow_code_completion')} label="Enable IDE Autocomplete & IntelliSense" hint="Enables VS Code-style suggestions, standard library autocomplete, and parameter hints. Turn OFF for a plain unassisted exam." />
              <Toggle checked={f.allow_file_create} onChange={set('allow_file_create')} disabled={live} label="Students may create files" hint="Disable to restrict students to the provided starter files." />
            </>
          )}
          {!editing && <Toggle checked={f.auto_enroll} onChange={set('auto_enroll')} label="Auto-enroll target year" hint="Enroll every directory student of the target year and distribute them round-robin across sets." />}
        </div>
        <div className="f-section-title">Assigned Invigilators (Proctors)</div>
        <div style={{ marginBottom: 12 }}>
          <div className="f-chips">
            {availableUsers
              .filter((u) => u.role === 'INVIGILATOR' || u.role === 'FACULTY')
              .map((u) => {
                const selected = (f.assigned_invigilators || []).includes(u.email);
                return (
                  <button
                    type="button"
                    key={u.email}
                    className={`f-chip ${selected ? 'on' : ''}`}
                    onClick={() => {
                      const current = f.assigned_invigilators || [];
                      const next = selected ? current.filter((x) => x !== u.email) : [...current, u.email];
                      setF((x) => ({ ...x, assigned_invigilators: next }));
                    }}
                    title={u.email}
                  >
                    {u.full_name} ({u.role})
                  </button>
                );
              })}
            {availableUsers.filter((u) => u.role === 'INVIGILATOR' || u.role === 'FACULTY').length === 0 && (
              <span className="f-muted" style={{ fontSize: '.8rem' }}>No other faculty or invigilators registered yet.</span>
            )}
          </div>
          <span className="f-muted" style={{ fontSize: '.75rem', marginTop: 4, display: 'block' }}>
            {f.assigned_invigilators?.length
              ? `${f.assigned_invigilators.length} invigilator(s) assigned — they will see this exam in their portal.`
              : 'Select invigilators who have duty in this examination room.'}
          </span>
        </div>

        <Field label="Instructions shown to students"><textarea rows={3} value={f.instructions} onChange={set('instructions')} placeholder="e.g. Answer all questions. Save often. Raise your hand for viva." /></Field>
      </form>
    </Modal>
  );
}
