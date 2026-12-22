import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  User, KeyRound, ShieldCheck, ShieldX, Users, Server, Bell, FileCheck2, LogOut, Plus, Trash2, CheckCircle2,
  XCircle, Palette, Upload, RotateCcw, GraduationCap, Activity, Cpu, HardDrive, BookMarked, Zap, Briefcase, Building2,
  Pencil, Eye, EyeOff, Camera
} from 'lucide-react';
import { Empty, Field, Toggle, FacultyConfirmModal } from '../common';
import { executeWithConfirm } from '../confirmHelper';
import { useAsync, useToast, useThrottled } from '../facultyUtils';
import { facultyApi } from '../../../services/api';
import { useLiveEvent } from '../../../hooks/useFacultySocket';
import { compressImageToDataUrl } from '../../../utils/imageUpload';
import { backdropDismissHandlers } from '../../../utils/backdropDismiss';
import { playFacultyAnomalyBeep } from '../../../utils/facultyAudio';
import ExamLogo from '../../Common/ExamLogo';
import { useBranding } from '../../../hooks/useBranding';
import SubjectsPage from './SubjectsPage';

const PREFIX_OPTIONS = ['', 'Dr.', 'Prof.', 'Assoc. Prof.', 'Asst. Prof.', 'Mr.', 'Ms.', 'Mrs.'];

const DEFAULT_DESIGNATIONS = [
  'Professor',
  'Associate Professor',
  'Assistant Professor',
  'Dean & Professor',
  'Dean',
  'Head of Department (HOD)',
  'Lecturer',
  'Visiting Faculty',
  'Lab Instructor',
  'Lab Assistant',
  'Invigilator',
];

const DEFAULT_DEPARTMENTS = [
  'Computer Science & Engineering',
  'Information Technology',
  'School of Design',
  'Computer Science & AI',
  'Data Science & Analytics',
  'Cybersecurity & Networks',
  'Software Engineering',
  'Electronics & Communication Engineering',
  'School of Business & Management',
  'School of Liberal Arts & Sciences',
];

function getStoredDesignations() {
  try {
    const raw = localStorage.getItem('uai_faculty_designations');
    if (raw) {
      const arr = JSON.parse(raw);
      if (Array.isArray(arr) && arr.length) return arr;
    }
  } catch { /* ignore */ }
  return DEFAULT_DESIGNATIONS;
}

function getStoredDepartments() {
  try {
    const raw = localStorage.getItem('uai_faculty_departments');
    if (raw) {
      const arr = JSON.parse(raw);
      if (Array.isArray(arr) && arr.length) return arr;
    }
  } catch { /* ignore */ }
  return DEFAULT_DEPARTMENTS;
}

const SECTIONS = [
  ['profile', User, 'Profile'],
  ['security', KeyRound, 'Password'],
  ['branding', Palette, 'Branding & Logo'],
  ['notifications', Bell, 'Alerts'],
  ['academic_structure', GraduationCap, 'Academic & Faculty Structure'],
  ['access', Users, 'Faculty & Invigilators'],
  ['verify', FileCheck2, 'Verify evidence'],
  ['system', Server, 'System health'],
];

function Profile({ user, setUser, onLogout }) {
  const toast = useToast();
  const isSuperAdmin = user?.role === 'SUPER_ADMIN';
  const [editing, setEditing] = useState(false);
  const [designations, setDesignations] = useState(getStoredDesignations);
  const [departments, setDepartments] = useState(getStoredDepartments);

  useEffect(() => {
    if (!isSuperAdmin) return;
    facultyApi.designations?.().then((r) => {
      if (r?.designations?.length) {
        setDesignations(r.designations);
        try { localStorage.setItem('uai_faculty_designations', JSON.stringify(r.designations)); } catch {}
      }
    }).catch(() => {});
    facultyApi.departments?.().then((r) => {
      if (r?.departments?.length) {
        setDepartments(r.departments);
        try { localStorage.setItem('uai_faculty_departments', JSON.stringify(r.departments)); } catch {}
      }
    }).catch(() => {});
  }, [isSuperAdmin]);

  const parseNamePrefix = (name = '') => {
    const clean = String(name || '').trim();
    for (const p of PREFIX_OPTIONS) {
      if (p && clean.toLowerCase().startsWith(p.toLowerCase() + ' ')) {
        return { prefix: p, clean: clean.slice(p.length + 1).trimStart() };
      }
    }
    return { prefix: '', clean };
  };

  const parsed = parseNamePrefix(user?.full_name || '');
  const [prefix, setPrefix] = useState(parsed.prefix);
  const [form, setForm] = useState({
    full_name: parsed.clean,
    designation: user?.designation || 'Assistant Professor',
    department: user?.department || 'Computer Science & AI',
  });
  const [busy, setBusy] = useState(false);
  const [picBusy, setPicBusy] = useState(false);
  const avatarInputRef = useRef(null);

  const initials = ((user?.full_name || user?.email || 'F')
    .replace(/^(prof|dr|assoc\.?\s*prof|asst\.?\s*prof|mr|ms|mrs)\.?\s+/i, '')
    .split(/\s+/)
    .slice(0, 2)
    .map((x) => x[0])
    .join('') || 'F').toUpperCase();

  const handleToggleEdit = () => {
    if (!editing) {
      const latestParsed = parseNamePrefix(user?.full_name || '');
      setPrefix(latestParsed.prefix);
      setForm({
        full_name: latestParsed.clean,
        designation: user?.designation || 'Assistant Professor',
        department: user?.department || 'Computer Science & AI',
      });
    }
    setEditing((v) => !v);
  };

  const handlePhotoSelected = async (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setPicBusy(true);
    try {
      const b64 = await compressImageToDataUrl(f, 256);
      const res = await facultyApi.updateProfile({ profile_pic_b64: b64 });
      if (setUser && res?.user) {
        setUser((prev) => ({ ...(prev || {}), ...res.user }));
      } else if (setUser) {
        setUser((prev) => (prev ? { ...prev, profile_pic_b64: b64 } : prev));
      }
      toast('Profile photo updated', 'success');
    } catch (err) {
      toast(err?.message || 'Could not upload profile photo', 'error');
    } finally {
      setPicBusy(false);
      if (avatarInputRef.current) avatarInputRef.current.value = '';
    }
  };

  const handlePhotoRemoved = async () => {
    setPicBusy(true);
    try {
      const res = await facultyApi.updateProfile({ profile_pic_b64: '' });
      if (setUser && res?.user) {
        setUser((prev) => ({ ...(prev || {}), ...res.user, profile_pic_b64: '' }));
      } else if (setUser) {
        setUser((prev) => (prev ? { ...prev, profile_pic_b64: '' } : prev));
      }
      toast('Profile photo removed', 'info');
    } catch (err) {
      toast(err?.message || 'Failed removing photo', 'error');
    } finally {
      setPicBusy(false);
    }
  };

  const handleUpdate = async (e) => {
    e.preventDefault();
    const trimmed = form.full_name.trim();
    const bodyWithoutPrefix = prefix && trimmed.toLowerCase().startsWith(prefix.toLowerCase())
      ? trimmed.slice(prefix.length).trim()
      : trimmed;
    if (!bodyWithoutPrefix) {
      toast('Please enter your full name.', 'error');
      return;
    }
    setBusy(true);
    const combinedName = prefix ? `${prefix} ${bodyWithoutPrefix}` : trimmed;
    const payload = { full_name: combinedName };
    if (isSuperAdmin) {
      payload.designation = form.designation;
      payload.department = form.department;
    }
    try {
      const res = await facultyApi.updateProfile(payload);
      toast('Profile updated successfully', 'success');
      setEditing(false);
      if (setUser) {
        setUser((prev) => (prev ? {
          ...prev,
          ...(res?.user || {}),
          full_name: combinedName,
          ...(isSuperAdmin ? { designation: form.designation, department: form.department } : {}),
        } : prev));
      }
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="f-card" style={{ maxWidth: 640, marginInline: 'auto' }}>
      <div className="f-card-head">
        <h3>Your profile</h3>
        <button className="f-btn sm f-btn-ghost" onClick={handleToggleEdit}>
          {editing ? 'Cancel' : 'Edit Profile'}
        </button>
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 16, marginBottom: 16, flexWrap: 'wrap', padding: '12px 14px', borderRadius: 12, background: '#f8fafc', border: '1px solid #e2e8f0' }}>
        {user?.profile_pic_b64 ? (
          <img
            src={user.profile_pic_b64}
            alt={user?.full_name || 'Faculty'}
            style={{ width: 64, height: 64, borderRadius: '50%', objectFit: 'cover', border: '2px solid #cbd5e1', flexShrink: 0 }}
          />
        ) : (
          <div style={{
            width: 64, height: 64, borderRadius: '50%',
            background: 'linear-gradient(135deg, #2563eb, #059669)', color: '#fff',
            fontWeight: 800, fontSize: '1.2rem', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0,
          }}>
            {initials}
          </div>
        )}
        <div style={{ flex: '1 1 200px', minWidth: 0 }}>
          <div style={{ fontWeight: 750, fontSize: '1rem', color: '#0f172a' }}>{user?.full_name || 'Faculty'}</div>
          <div style={{ fontSize: '.82rem', color: '#64748b', overflowWrap: 'anywhere' }}>{user?.email}</div>
          <div style={{ display: 'flex', gap: 8, marginTop: 8, flexWrap: 'wrap' }}>
            <input ref={avatarInputRef} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={handlePhotoSelected} />
            <button type="button" className="f-btn sm" disabled={picBusy} onClick={() => avatarInputRef.current?.click()}>
              <Camera size={13} /> {picBusy ? 'Saving…' : user?.profile_pic_b64 ? 'Change Photo' : 'Upload Photo'}
            </button>
            {user?.profile_pic_b64 && (
              <button type="button" className="f-btn sm" disabled={picBusy} onClick={handlePhotoRemoved}>
                Remove
              </button>
            )}
          </div>
        </div>
      </div>
      {editing ? (
        <form onSubmit={handleUpdate}>
          <div className="f-prefix-name-grid">
            <Field label="Title / Prefix">
              <select value={prefix} onChange={(e) => setPrefix(e.target.value)}>
                {PREFIX_OPTIONS.map((p) => <option key={p || 'none'} value={p}>{p || 'None'}</option>)}
              </select>
            </Field>
            <Field label="Full Name">
              <input required value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} placeholder="e.g. A. K. Sharma" />
            </Field>
          </div>
          {isSuperAdmin ? (
            <>
              <Field label="Academic Designation">
                <select value={form.designation} onChange={(e) => setForm({ ...form, designation: e.target.value })}>
                  {form.designation && !designations.includes(form.designation) && (
                    <option value={form.designation}>{form.designation}</option>
                  )}
                  {designations.map((d) => <option key={d} value={d}>{d}</option>)}
                </select>
              </Field>
              <Field label="Department">
                <select value={form.department} onChange={(e) => setForm({ ...form, department: e.target.value })}>
                  {form.department && !departments.includes(form.department) && (
                    <option value={form.department}>{form.department}</option>
                  )}
                  {departments.map((d) => <option key={d} value={d}>{d}</option>)}
                </select>
              </Field>
            </>
          ) : (
            <div className="f-kv-grid" style={{ marginTop: 10, marginBottom: 4 }}>
              <div><span>Designation (Admin Managed)</span><b>{user?.designation || 'Faculty'}</b></div>
              <div><span>Department (Admin Managed)</span><b>{user?.department || '—'}</b></div>
            </div>
          )}
          <div style={{ marginTop: 12 }}>
            <button className="f-btn f-btn-primary" disabled={busy}>
              {busy ? 'Saving…' : 'Save Changes'}
            </button>
          </div>
        </form>
      ) : (
        <div className="f-kv-grid">
          <div><span>Name</span><b>{user?.full_name || '—'}</b></div>
          <div><span>Designation</span><b>{user?.designation || 'Faculty'}</b></div>
          <div><span>Department</span><b>{user?.department || '—'}</b></div>
          <div><span>Role</span><b>{(user?.role || 'FACULTY').replace('_', ' ')}</b></div>
          <div className="wide"><span>Email</span><b>{user?.email || '—'}</b></div>
        </div>
      )}
      <button className="f-btn f-btn-ghost-danger" style={{ marginTop: 16 }} onClick={onLogout}><LogOut size={15} /> Sign out of this device</button>
    </section>
  );
}

function Security({ onLogout }) {
  const toast = useToast();
  const [f, setF] = useState({ current: '', next: '', confirm: '' });
  const [pwVis, setPwVis] = useState({ current: false, next: false, confirm: false });
  const timerRef = useRef(null);
  useEffect(() => () => {
    if (timerRef.current) clearTimeout(timerRef.current);
  }, []);
  const submit = async (e) => {
    e.preventDefault();
    if (f.next !== f.confirm) { toast('Passwords do not match', 'error'); return; }
    try {
      await facultyApi.changePassword(f.current, f.next);
      toast('Password changed. Please sign in again.', 'success');
      if (timerRef.current) clearTimeout(timerRef.current);
      timerRef.current = setTimeout(onLogout, 1200);
    } catch (ex) { toast(ex.message, 'error'); }
  };
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16, maxWidth: 520, marginInline: 'auto' }}>
      <form className="f-card" onSubmit={submit}>
        <div className="f-card-head"><h3>Change password</h3></div>
        {[
          { key: 'current', label: 'Current password', autoComplete: 'current-password' },
          { key: 'next', label: 'New password', autoComplete: 'new-password', minLength: 8, hint: 'At least 8 characters. All your other sessions are signed out.' },
          { key: 'confirm', label: 'Confirm new password', autoComplete: 'new-password' },
        ].map(({ key, label, autoComplete, minLength, hint }) => {
          const shown = !!pwVis[key];
          return (
            <Field key={key} label={label} hint={hint}>
              <div className="f-input-icon">
                <KeyRound size={15} />
                <input
                  type={shown ? 'text' : 'password'}
                  autoComplete={autoComplete}
                  required
                  minLength={minLength}
                  value={f[key]}
                  onChange={(e) => setF((prev) => ({ ...prev, [key]: e.target.value }))}
                />
                <button
                  type="button"
                  onClick={() => setPwVis((v) => ({ ...v, [key]: !v[key] }))}
                  className="f-pw-toggle"
                  title={shown ? 'Hide password' : 'Show password'}
                  aria-label={shown ? `Hide ${label.toLowerCase()}` : `Show ${label.toLowerCase()}`}
                >
                  {shown ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
            </Field>
          );
        })}
        <button className="f-btn f-btn-primary">Update password</button>
      </form>

      <div className="f-card">
        <div className="f-card-head"><h3>Confirmation & Prompt Preferences</h3></div>
        <p className="f-muted" style={{ fontSize: '.84rem', margin: '0 0 14px' }}>
          If you previously selected "Don't show this confirmation again" on deletion dialogs (students, candidates, subjects), you can reset all prompts to appear again.
        </p>
        <button
          type="button"
          className="f-btn sm"
          onClick={() => {
            const keys = [
              'uai_skip_delete_confirm',
              'uai_skip_delete_student',
              'uai_skip_delete_candidate',
              'uai_skip_delete_subject',
              'uai_skip_delete_user',
              'uai_skip_delete_cohort',
              'uai_skip_delete_designation',
              'uai_skip_delete_department',
              'uai_skip_delete_paper_file',
              'uai_skip_delete_mcq_question',
            ];
            keys.forEach((k) => {
              try { localStorage.removeItem(k); } catch { /* ignore */ }
            });
            toast('All confirmation dialog preferences reset. Confirmation prompts will appear again.', 'success');
          }}
        >
          <RotateCcw size={14} /> Reset Deletion Confirmation Dialogs
        </button>
      </div>
    </div>
  );
}

function BrandingSection({ user }) {
  const toast = useToast();
  const fileInputRef = useRef(null);
  const { branding, setBrandingState } = useBranding() || {};
  const [f, setF] = useState(null);
  const [saving, setSaving] = useState(false);

  const current = f || {
    institution_name: branding?.institution_name || '',
    portal_title: branding?.portal_title || 'Online Examination System',
    short_name: branding?.short_name || 'EXAM',
    logo_url: branding?.logo_url || '',
  };

  const handleLogoUpload = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 1.85 * 1024 * 1024) {
      toast('Logo image file must be under 1.8MB so encoded payload stays within 2MB', 'error');
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const encoded = String(reader.result || '');
      if (encoded.length > 2_500_000) {
        toast('Encoded logo image exceeds the 2.5MB server limit', 'error');
        return;
      }
      setF({ ...current, logo_url: encoded });
      toast('Logo loaded. Click "Save Branding Changes" to apply.', 'info');
    };
    reader.onerror = () => toast('Failed to read image file', 'error');
    reader.readAsDataURL(file);
    e.target.value = '';
  };

  const handleReset = () => {
    setF({
      institution_name: '',
      portal_title: 'Online Examination System',
      short_name: 'EXAM',
      logo_url: '',
    });
  };

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    try {
      const res = await facultyApi.updateBranding(current);
      if (setBrandingState) setBrandingState(res);
      setF(null);
      toast('Institution branding updated successfully!', 'success');
    } catch (err) {
      toast(err.message || 'Failed to update branding', 'error');
    } finally {
      setSaving(false);
    }
  };

  const admin = user?.role === 'SUPER_ADMIN';

  return (
    <div className="f-two-col wide-left">
      <form className="f-card" onSubmit={handleSave}>
        <div className="f-card-head">
          <h3><Palette size={18} /> Institution Identity & Branding</h3>
        </div>
        <p className="f-muted" style={{ marginBottom: 16 }}>
          Customize the logo, university/college name, portal title, and badge shown on the student login screen, kiosk header, and faculty portals.
        </p>

        <Field label="Institution Name" hint="Full legal college or university name (e.g. Stanford University, MIT, IIT Bombay)">
          <input
            disabled={!admin || saving}
            value={current.institution_name}
            onChange={(e) => setF({ ...current, institution_name: e.target.value })}
            placeholder="e.g. College / University Name"
          />
        </Field>

        <Field label="Portal Title" hint="Primary heading displayed in browser tabs and headers">
          <input
            required
            disabled={!admin || saving}
            value={current.portal_title}
            onChange={(e) => setF({ ...current, portal_title: e.target.value })}
            placeholder="e.g. Lab Examinations"
          />
        </Field>

        <Field label="Short Name / Badge" hint="Short badge text displayed in the portal pill and used as a prefix hint for Exam Lab IDs (e.g. EXAM, MIT, MyLab)">
          <input
            required
            disabled={!admin || saving}
            maxLength={10}
            value={current.short_name}
            onChange={(e) => setF({ ...current, short_name: e.target.value })}
            placeholder="e.g. EXAM, MIT, MyLab"
            style={{ maxWidth: 160 }}
          />
        </Field>

        <Field label="Institution Logo" hint="Upload a PNG, JPG, SVG, or WebP emblem (under 2MB).">
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginTop: 6, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="f-btn sm"
              disabled={!admin || saving}
              onClick={() => fileInputRef.current?.click()}
            >
              <Upload size={14} /> Upload Custom Logo
            </button>
            <input
              ref={fileInputRef}
              type="file"
              hidden
              accept="image/png,image/jpeg,image/webp,image/svg+xml"
              onChange={handleLogoUpload}
            />
            {current.logo_url && (
              <button
                type="button"
                className="f-btn sm f-btn-ghost-danger"
                disabled={!admin || saving}
                onClick={() => setF({ ...current, logo_url: '' })}
              >
                Remove Custom Logo
              </button>
            )}
            <button
              type="button"
              className="f-btn sm"
              disabled={!admin || saving}
              onClick={handleReset}
              title="Reset fields to original defaults"
            >
              <RotateCcw size={14} /> Reset Defaults
            </button>
          </div>
        </Field>

        {admin ? (
          <div style={{ marginTop: 20 }}>
            <button type="submit" disabled={saving} className="f-btn f-btn-primary">
              {saving ? 'Saving Branding…' : 'Save Branding Changes'}
            </button>
          </div>
        ) : (
          <p className="f-muted" style={{ marginTop: 14 }}>Only Super Administrators can modify institution branding.</p>
        )}
      </form>

      <section className="f-card">
        <div className="f-card-head">
          <h3>Live Branding Preview</h3>
        </div>
        <p className="f-muted" style={{ marginBottom: 16 }}>
          This is exactly how your institution's identity appears to students and faculty:
        </p>

        <div style={{ padding: '20px', borderRadius: '10px', background: '#0b1120', marginBottom: 16 }}>
          <div style={{ fontSize: '.75rem', color: '#94a3b8', marginBottom: 10 }}>Dark / Kiosk Mode Preview:</div>
          <ExamLogo size={46} showText customBranding={current} isLight={false} />
        </div>

        <div style={{ padding: '20px', borderRadius: '10px', background: '#f8fafc', border: '1px solid #e2e8f0' }}>
          <div style={{ fontSize: '.75rem', color: '#64748b', marginBottom: 10 }}>Light / Faculty Portal Preview:</div>
          <ExamLogo size={46} showText customBranding={current} isLight={true} />
        </div>
      </section>
    </div>
  );
}

function Notifications() {
  const toast = useToast();
  const get = () => { try { return localStorage.getItem('uai_alert_sound') !== 'off'; } catch { return true; } };
  const [sound, setSound] = useState(get);
  return (
    <section className="f-card" style={{ maxWidth: 620, marginInline: 'auto' }}>
      <div className="f-card-head">
        <h3>Real-time alerts</h3>
        <button
          type="button"
          className="f-btn sm"
          onClick={() => {
            if (!sound) {
              setSound(true);
              try { localStorage.setItem('uai_alert_sound', 'on'); } catch { /* ignore */ }
            }
            playFacultyAnomalyBeep('HIGH', { force: true });
            toast('Playing test anomaly alert chime.', 'info', 2500);
          }}
        >
          Test Alert Chime
        </button>
      </div>
      <p className="f-muted" style={{ marginBottom: 12 }}>Proctoring anomalies pop up in real time on every page of the portal (Faculty, Invigilator, Exam Dept &amp; Admin).</p>
      <Toggle
        checked={sound}
        onChange={(v) => {
          setSound(v);
          try { localStorage.setItem('uai_alert_sound', v ? 'on' : 'off'); } catch { /* ignore */ }
          if (v) playFacultyAnomalyBeep('MEDIUM', { force: true });
        }}
        label="Play a gentle beep for anomalies"
        hint="Emits a brief audio chime on the invigilator and faculty workstation so you are notified immediately."
      />
    </section>
  );
}

function EditFacultyModal({ targetUser, currentUser, designations, departments, onClose, onSaved }) {
  const toast = useToast();
  const [saving, setSaving] = useState(false);
  const isSelf = targetUser.email === currentUser?.email;

  // Extract prefix if present (preserve plain names when None/'')
  const initialFullName = targetUser.full_name || '';
  const matchingPrefix = PREFIX_OPTIONS.find((p) => p && initialFullName.toLowerCase().startsWith(p.toLowerCase() + ' ')) || '';
  const nameWithoutPrefix = matchingPrefix && initialFullName.toLowerCase().startsWith(matchingPrefix.toLowerCase() + ' ')
    ? initialFullName.slice(matchingPrefix.length + 1).trim()
    : initialFullName;

  const [prefix, setPrefix] = useState(matchingPrefix);
  const [name, setName] = useState(nameWithoutPrefix);
  const [designation, setDesignation] = useState(targetUser.designation || 'Assistant Professor');
  const [department, setDepartment] = useState(targetUser.department || 'Computer Science & AI');
  const [role, setRole] = useState(targetUser.role || 'FACULTY');
  const [canPublishTranscripts, setCanPublishTranscripts] = useState(!!targetUser.can_publish_transcripts);
  const [isActive, setIsActive] = useState(targetUser.is_active !== false);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape' && !saving) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [saving, onClose]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    const cleanName = name.trim();
    if (!cleanName) {
      toast('Full name is required', 'error');
      return;
    }
    const formattedName = prefix
      ? (cleanName.toLowerCase().startsWith(prefix.toLowerCase() + ' ') ? cleanName : `${prefix} ${cleanName}`)
      : cleanName;
    setSaving(true);
    try {
      const payload = {
        full_name: formattedName,
        designation: designation.trim() || 'Assistant Professor',
        department: department.trim() || 'Computer Science & AI',
        role,
        can_publish_transcripts: ['SUPER_ADMIN', 'EXAM_DEPT'].includes(role)
          ? true
          : role === 'FACULTY'
            ? !!canPublishTranscripts
            : false,
        is_active: isActive,
      };
      await facultyApi.updateUser(targetUser.email, payload);
      toast(`Updated account details for ${formattedName}`, 'success');
      onSaved?.(payload);
      onClose();
    } catch (err) {
      toast(err.message || 'Failed to update user', 'error');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="f-modal-bg"
      style={{
        position: 'fixed',
        inset: 0,
        background: 'rgba(15, 23, 42, 0.72)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 9999,
        padding: 16,
      }}
      {...backdropDismissHandlers(onClose, saving)}
    >
      <div
        className="f-card"
        style={{
          width: '100%',
          maxWidth: 540,
          background: '#ffffff',
          borderRadius: 14,
          boxShadow: '0 25px 50px -12px rgba(0, 0, 0, 0.25)',
          padding: 24,
          maxHeight: '90vh',
          overflowY: 'auto',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 18, borderBottom: '1px solid #e2e8f0', paddingBottom: 12 }}>
          <div>
            <h3 style={{ margin: 0, fontSize: '1.2rem', fontWeight: 800, color: '#0f172a' }}>
              Edit Faculty / Staff Account
            </h3>
            <p style={{ margin: '4px 0 0', fontSize: '.82rem', color: '#64748b' }}>
              Update academic designation, institutional role, and profile details.
            </p>
          </div>
          <button
            type="button"
            className="f-icon-btn"
            disabled={saving}
            onClick={() => !saving && onClose()}
            style={{ border: 'none', background: 'none', cursor: saving ? 'not-allowed' : 'pointer', color: '#64748b' }}
          >
            ✕
          </button>
        </div>

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {/* Email (Read-Only Primary Identifier) */}
          <Field label="Email Address (Account Identifier)">
            <input
              type="email"
              disabled
              value={targetUser.email}
              style={{ background: '#f8fafc', color: '#64748b', cursor: 'not-allowed' }}
            />
          </Field>

          {/* Prefix + Name */}
          <div className="f-prefix-name-grid">
            <Field label="Prefix">
              <select value={prefix} onChange={(e) => setPrefix(e.target.value)}>
                {PREFIX_OPTIONS.map((p) => <option key={p || 'none'} value={p}>{p || 'None'}</option>)}
              </select>
            </Field>
            <Field label="Full Name">
              <input
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Ramesh Sharma"
              />
            </Field>
          </div>

          {/* Academic Designation */}
          <Field label="Academic Designation" hint="Faculty promotions, title changes, or administrative ranks.">
            <select value={designation} onChange={(e) => setDesignation(e.target.value)}>
              {designation && !designations.includes(designation) && (
                <option value={designation}>{designation}</option>
              )}
              {designations.map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
          </Field>

          {/* Department */}
          <Field label="Department">
            <select value={department} onChange={(e) => setDepartment(e.target.value)}>
              {department && !departments.includes(department) && (
                <option value={department}>{department}</option>
              )}
              {departments.map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
          </Field>

          {/* Role / Access Level */}
          <Field
            label="System Role & Access Level"
            hint={isSelf ? 'You cannot alter the role of your own logged-in super admin account.' : undefined}
          >
            <select
              value={role}
              disabled={isSelf}
              onChange={(e) => setRole(e.target.value)}
              style={isSelf ? { background: '#f8fafc', cursor: 'not-allowed' } : {}}
            >
              <option value="FACULTY">Faculty</option>
              <option value="EXAM_DEPT">Exam Dept</option>
              <option value="INVIGILATOR">Invigilator</option>
              <option value="SUPER_ADMIN">Super Admin</option>
            </select>
          </Field>

          {role === 'FACULTY' && (
            <Field label="Transcript Release Permission">
              <label style={{ display: 'flex', alignItems: 'center', justifyContent: 'flex-start', gap: 10, cursor: 'pointer', fontSize: '.86rem', textAlign: 'left', width: '100%' }}>
                <input
                  type="checkbox"
                  checked={canPublishTranscripts}
                  onChange={(e) => setCanPublishTranscripts(e.target.checked)}
                  style={{ width: 'auto', flexShrink: 0, margin: 0 }}
                />
                <span style={{ textAlign: 'left' }}>Allow publishing student transcripts</span>
              </label>
            </Field>
          )}

          {/* Status */}
          <Field label="Account Status">
            <select
              value={isActive ? 'active' : 'disabled'}
              disabled={isSelf}
              onChange={(e) => setIsActive(e.target.value === 'active')}
              style={isSelf ? { background: '#f8fafc', cursor: 'not-allowed' } : {}}
            >
              <option value="active">Active (Access Allowed)</option>
              <option value="disabled">Disabled (Suspended Access)</option>
            </select>
          </Field>

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 12, paddingTop: 12, borderTop: '1px solid #f1f5f9' }}>
            <button type="button" className="f-btn" onClick={onClose} disabled={saving}>
              Cancel
            </button>
            <button type="submit" className="f-btn f-btn-primary" disabled={saving}>
              {saving ? 'Saving Changes…' : 'Save Changes'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

function ResetPasswordModal({ targetUser, onClose, onSaved }) {
  const toast = useToast();
  const [newPassword, setNewPassword] = useState('');
  const [showPw, setShowPw] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape' && !busy) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [busy, onClose]);

  const handleReset = async (e) => {
    e.preventDefault();
    if (newPassword.length < 8) {
      toast('Password must be at least 8 characters', 'warn');
      return;
    }
    setBusy(true);
    try {
      await facultyApi.resetUserPassword(targetUser.email, newPassword);
      toast(`Password successfully reset for ${targetUser.email}`, 'success');
      onSaved();
      onClose();
    } catch (err) {
      toast(err.message || 'Failed to reset password', 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="f-modal-bg"
      style={{
        position: 'fixed',
        inset: 0,
        background: 'rgba(15, 23, 42, 0.72)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 9999,
        padding: 16,
      }}
      {...backdropDismissHandlers(onClose, busy)}
    >
      <div
        className="f-card"
        style={{
          width: '100%',
          maxWidth: 460,
          background: '#ffffff',
          borderRadius: 14,
          boxShadow: '0 25px 50px -12px rgba(0, 0, 0, 0.25)',
          padding: 24,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 14, borderBottom: '1px solid #e2e8f0', paddingBottom: 10 }}>
          <div>
            <h3 style={{ margin: 0, fontSize: '1.15rem', fontWeight: 800, color: '#0f172a' }}>
              Reset Faculty Password
            </h3>
            <p style={{ margin: '4px 0 0', fontSize: '.82rem', color: '#64748b' }}>
              Issue a temporary password for <b>{targetUser.full_name || targetUser.email}</b>.
            </p>
          </div>
          <button
            type="button"
            className="f-icon-btn"
            disabled={busy}
            onClick={() => !busy && onClose()}
            style={{ border: 'none', background: 'none', cursor: busy ? 'not-allowed' : 'pointer', color: '#64748b' }}
          >
            ✕
          </button>
        </div>

        <form onSubmit={handleReset} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <Field label="New Temporary Password" hint="Minimum 8 characters. The user will use this password to sign in.">
            <div className="f-input-icon">
              <KeyRound size={15} />
              <input
                type={showPw ? 'text' : 'password'}
                required
                minLength={8}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="Enter new temporary password"
              />
              <button
                type="button"
                onClick={() => setShowPw((v) => !v)}
                className="f-pw-toggle"
                title={showPw ? 'Hide password' : 'Show password'}
              >
                {showPw ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
          </Field>

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 12 }}>
            <button type="button" className="f-btn" onClick={onClose} disabled={busy}>
              Cancel
            </button>
            <button type="submit" className="f-btn f-btn-primary" disabled={busy}>
              {busy ? 'Updating…' : 'Update Password'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

function Access({ user, setUser }) {
  const toast = useToast();
  const { data, setData, reload } = useAsync(() => facultyApi.users(), []);
  const refreshUsers = useThrottled(reload, 400);
  const [designations, setDesignations] = useState(getStoredDesignations);
  const [departments, setDepartments] = useState(getStoredDepartments);

  useLiveEvent((m) => {
    if (m.event === 'faculty_users_changed' || m.event === 'faculty_profile_changed') {
      refreshUsers();
    }
  }, [refreshUsers]);

  const [prefix, setPrefix] = useState('');
  const [confirmModal, setConfirmModal] = useState(null);
  const [editUser, setEditUser] = useState(null);
  const [resetPwUser, setResetPwUser] = useState(null);
  const [f, setF] = useState({
    email: '',
    full_name: '',
    password: '',
    role: 'FACULTY',
    designation: designations[0] || 'Assistant Professor',
    department: departments[0] || 'Computer Science & AI',
    can_publish_transcripts: false,
  });

  useEffect(() => {
    facultyApi.designations?.().then((r) => {
      if (r?.designations?.length) {
        setDesignations(r.designations);
        try { localStorage.setItem('uai_faculty_designations', JSON.stringify(r.designations)); } catch {}
        setF((prev) => ({
          ...prev,
          designation: prev.designation && r.designations.includes(prev.designation)
            ? prev.designation
            : (r.designations[0] || prev.designation),
        }));
      }
    }).catch(() => {});
    facultyApi.departments?.().then((r) => {
      if (r?.departments?.length) {
        setDepartments(r.departments);
        try { localStorage.setItem('uai_faculty_departments', JSON.stringify(r.departments)); } catch {}
        setF((prev) => ({
          ...prev,
          department: prev.department && r.departments.includes(prev.department)
            ? prev.department
            : (r.departments[0] || prev.department),
        }));
      }
    }).catch(() => {});
  }, []);
  const admin = user?.role === 'SUPER_ADMIN';

  const roleBadge = (role, canTr = false) => {
    switch (role) {
      case 'SUPER_ADMIN':
        return <span className="f-tag" style={{ background: '#ede9fe', color: '#6d28d9', borderColor: '#ddd6fe', fontWeight: 700 }}>SUPER ADMIN</span>;
      case 'EXAM_DEPT':
        return <span className="f-tag" style={{ background: '#f0fdf4', color: '#15803d', borderColor: '#bbf7d0', fontWeight: 700 }}>EXAM DEPT</span>;
      case 'INVIGILATOR':
        return <span className="f-tag" style={{ background: '#fef3c7', color: '#92400e', borderColor: '#fde68a', fontWeight: 700 }}>INVIGILATOR</span>;
      case 'FACULTY':
      default:
        return (
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, flexWrap: 'wrap' }}>
            <span className="f-tag" style={{ background: '#eff6ff', color: '#1d4ed8', borderColor: '#bfdbfe', fontWeight: 700 }}>FACULTY</span>
            {canTr && <span className="f-tag" style={{ background: '#f0fdf4', color: '#15803d', borderColor: '#bbf7d0', fontWeight: 600 }}>+ Transcripts</span>}
          </span>
        );
    }
  };

  const add = async (e) => {
    e.preventDefault();
    const cleanName = f.full_name.trim();
    const formattedName = prefix
      ? (cleanName.toLowerCase().startsWith(prefix.toLowerCase() + ' ') ? cleanName : `${prefix} ${cleanName}`)
      : cleanName;
    try {
      setData(await facultyApi.addUser({
        ...f,
        full_name: formattedName,
        can_publish_transcripts: ['SUPER_ADMIN', 'EXAM_DEPT'].includes(f.role) ? true : (f.role === 'FACULTY' ? !!f.can_publish_transcripts : false),
      }));
      toast(`Access granted to ${formattedName}`, 'success');
      setF({ ...f, email: '', full_name: '', password: '' });
    } catch (ex) {
      toast(ex.message, 'error');
    }
  };
  const toggle = async (u) => { try { setData(await facultyApi.setUserActive(u.email, !u.is_active)); } catch (e) { toast(e.message, 'error'); } };
  const del = (u) => {
    executeWithConfirm({
      title: 'Revoke User Access',
      message: `Are you sure you want to permanently revoke access and remove the account for ${u.full_name || u.email} (${u.email})?`,
      confirmText: 'Revoke Access',
      storageKey: 'uai_skip_delete_user',
      setConfirmModal,
      onConfirm: async () => {
        try {
          setData(await facultyApi.deleteUser(u.email));
          toast(`Access revoked for ${u.email}`, 'info');
        } catch (e) {
          toast(e.message, 'error');
        }
      },
    });
  };

  return (
    <div className="f-two-col wide-left">
      <section className="f-card">
        <div className="f-card-head">
          <div>
            <h3>Faculty & invigilator accounts</h3>
            <p style={{ margin: '4px 0 0', fontSize: '.82rem', color: '#64748b' }}>
              Manage university instructors, department assignments, academic designations, and administrative permissions.
            </p>
          </div>
        </div>
        {(data?.users || []).length === 0 ? <Empty /> : (
          <div className="f-table-wrap">
            <table className="f-table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Email</th>
                <th>Role</th>
                <th>Designation / Dept</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>{(data?.users || []).map((u) => {
              const isCurrentUser = u.email === user?.email;
              return (
                <tr key={u.email}>
                  <td>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      {u.profile_pic_b64 ? (
                        <img
                          src={u.profile_pic_b64}
                          alt={u.full_name}
                          style={{ width: 26, height: 26, borderRadius: '50%', objectFit: 'cover', border: '1px solid #cbd5e1', flexShrink: 0 }}
                        />
                      ) : (
                        <span style={{
                          width: 26, height: 26, borderRadius: '50%', background: '#eff6ff', color: '#1d4ed8',
                          fontWeight: 750, fontSize: '.7rem', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0,
                        }}>
                          {(u.full_name || u.email || 'F').slice(0, 2).toUpperCase()}
                        </span>
                      )}
                      <b>{u.full_name}</b>
                      {isCurrentUser && (
                        <span style={{ fontSize: '.7rem', background: '#dbeafe', color: '#1e40af', padding: '1px 6px', borderRadius: 10, fontWeight: 700 }}>
                          You
                        </span>
                      )}
                    </div>
                  </td>
                  <td>{u.email}</td>
                  <td>{roleBadge(u.role, !!u.can_publish_transcripts)}</td>
                  <td><span style={{ fontSize: '.82rem' }}>{u.designation || 'Faculty'} · {u.department || 'General'}</span></td>
                  <td>{u.is_active ? <span className="badge badge-launched">active</span> : <span className="badge badge-locked">disabled</span>}</td>
                  <td className="nowrap">
                    {admin && (
                      <div style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
                        <button
                          className="f-btn sm"
                          style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}
                          onClick={() => setEditUser(u)}
                          title="Edit faculty designation, role, department or name"
                        >
                          <Pencil size={13} /> Edit
                        </button>
                        {!isCurrentUser && (
                          <>
                            <button className="f-btn sm" onClick={() => setResetPwUser(u)} title="Reset temporary password">
                              Reset PW
                            </button>
                            <button className="f-btn sm" onClick={() => toggle(u)}>
                              {u.is_active ? 'Disable' : 'Enable'}
                            </button>
                            <button className="f-icon-btn danger" onClick={() => del(u)} title="Revoke access">
                              <Trash2 size={14} />
                            </button>
                          </>
                        )}
                      </div>
                    )}
                  </td>
                </tr>
              );
            })}</tbody>
            </table>
          </div>
        )}
      </section>
      {admin ? (
        <form className="f-card" onSubmit={add}>
          <div className="f-card-head"><h3><Plus size={16} /> Grant access</h3></div>
          <Field label="Email address"><input type="email" required value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} placeholder="faculty@institution.edu" /></Field>
          <div className="f-prefix-name-grid">
            <Field label="Prefix">
              <select value={prefix} onChange={(e) => setPrefix(e.target.value)}>
                {PREFIX_OPTIONS.map((p) => <option key={p || 'none'} value={p}>{p || 'None'}</option>)}
              </select>
            </Field>
            <Field label="Full name">
              <input required value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} placeholder="e.g. Ramesh Sharma" />
            </Field>
          </div>
          <Field label="Academic Designation">
            <select value={f.designation} onChange={(e) => setF({ ...f, designation: e.target.value })}>
              {designations.map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
          </Field>
          <Field label="Department">
            <select value={f.department} onChange={(e) => setF({ ...f, department: e.target.value })}>
              {f.department && !departments.includes(f.department) && (
                <option value={f.department}>{f.department}</option>
              )}
              {departments.map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
          </Field>
          <Field label="Role">
            <select value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>
              <option value="FACULTY">Faculty</option>
              <option value="EXAM_DEPT">Exam Dept</option>
              <option value="INVIGILATOR">Invigilator</option>
              <option value="SUPER_ADMIN">Super Admin</option>
            </select>
          </Field>
          {f.role === 'FACULTY' && (
            <Field label="Transcript Permission">
              <label style={{ display: 'flex', alignItems: 'center', justifyContent: 'flex-start', gap: 10, cursor: 'pointer', fontSize: '.84rem', textAlign: 'left', width: '100%' }}>
                <input
                  type="checkbox"
                  checked={!!f.can_publish_transcripts}
                  onChange={(e) => setF({ ...f, can_publish_transcripts: e.target.checked })}
                  style={{ width: 'auto', flexShrink: 0, margin: 0 }}
                />
                <span style={{ textAlign: 'left' }}>Allow publishing student transcripts</span>
              </label>
            </Field>
          )}
          <Field label="Temporary password" hint="Min 8 characters; ask them to change it on first login.">
            <input required minLength={8} value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} />
          </Field>
          <button className="f-btn f-btn-primary f-btn-block">Grant access</button>
        </form>
      ) : <section className="f-card"><p className="f-muted">Only the Super Administrator can manage accounts.</p></section>}

      {editUser && (
        <EditFacultyModal
          targetUser={editUser}
          currentUser={user}
          designations={designations}
          departments={departments}
          onClose={() => setEditUser(null)}
          onSaved={async (updatedPayload) => {
            try {
              const res = await facultyApi.users();
              setData(res);
              if (user && editUser && editUser.email === user.email && setUser && updatedPayload) {
                setUser((prev) => ({ ...prev, ...updatedPayload }));
              }
            } catch (e) {
              toast(e.message || 'Failed to refresh users', 'error');
            }
          }}
        />
      )}

      {resetPwUser && (
        <ResetPasswordModal
          targetUser={resetPwUser}
          onClose={() => setResetPwUser(null)}
          onSaved={async () => {
            try {
              setData(await facultyApi.users());
            } catch (e) {
              toast(e.message || 'Failed to refresh users', 'error');
            }
          }}
        />
      )}

      {confirmModal && (
        <FacultyConfirmModal {...confirmModal} onClose={() => setConfirmModal(null)} />
      )}
    </div>
  );
}

function Verify() {
  const toast = useToast();
  const ref = useRef(null);
  const [res, setRes] = useState(null);
  const pick = async (e) => { const f = e.target.files?.[0]; if (!f) return; try { setRes(await facultyApi.verifyEvidence(f)); } catch (ex) { toast(ex.message, 'error'); } e.target.value = ''; };
  return (
    <section className="f-card" style={{ maxWidth: 720, marginInline: 'auto' }}>
      <div className="f-card-head"><h3>Verify a sealed answer script</h3></div>
      <p className="f-muted">Upload a <code>final_exam_submission_*.py</code> evidence container to check its HMAC-SHA256 seal. Any edit to the file — even one character — fails verification.</p>
      <button className="f-btn f-btn-primary" style={{ marginTop: 12 }} onClick={() => ref.current?.click()}><FileCheck2 size={15} /> Choose evidence file</button>
      <input ref={ref} type="file" hidden accept=".py,.txt" onChange={pick} />
      {res && (res.valid
        ? <div style={{ marginTop: 14 }}><div className="f-info ok"><ShieldCheck size={16} /> Authentic — {res.files} file(s) intact.</div><div className="f-kv-grid">{Object.entries(res.metadata || {}).filter(([k]) => k !== 'file_list').map(([k, v]) => <div key={k}><span>{k}</span><b>{String(v ?? '—')}</b></div>)}</div></div>
        : <div className="f-alert" style={{ marginTop: 14 }}><ShieldX size={16} /> {res.error}</div>)}
    </section>
  );
}

function AcademicStructureSection({ user, initialTab = 'cohorts' }) {
  const toast = useToast();
  const isSuperAdmin = user?.role === 'SUPER_ADMIN';
  const [subTab, setSubTab] = useState(initialTab); // 'cohorts' | 'subjects' | 'designations' | 'departments'
  const [confirmModal, setConfirmModal] = useState(null);

  // Cohorts state
  const [years, setYears] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [newYearName, setNewYearName] = useState('');
  const [editingIdx, setEditingIdx] = useState(null);
  const [editVal, setEditVal] = useState('');

  // Designations state
  const [designations, setDesignations] = useState(getStoredDesignations);
  const [newDesignation, setNewDesignation] = useState('');

  // Departments state
  const [departments, setDepartments] = useState(getStoredDepartments);
  const [newDepartment, setNewDepartment] = useState('');

  const load = useCallback(() => {
    facultyApi.academicYears()
      .then((r) => {
        const list = r.years || ['1st Year', '2nd Year', '3rd Year', '4th Year'];
        setYears(list);
        try { localStorage.setItem('uai_academic_years', JSON.stringify(list)); } catch {}
      })
      .catch((e) => toast(e.message, 'error'))
      .finally(() => setLoading(false));

    facultyApi.departments?.()
      .then((r) => {
        if (r?.departments?.length) {
          setDepartments(r.departments);
          try { localStorage.setItem('uai_faculty_departments', JSON.stringify(r.departments)); } catch {}
        }
      })
      .catch(() => {});

    facultyApi.designations?.()
      .then((r) => {
        if (r?.designations?.length) {
          setDesignations(r.designations);
          try { localStorage.setItem('uai_faculty_designations', JSON.stringify(r.designations)); } catch {}
        }
      })
      .catch(() => {});
  }, [toast]);

  useEffect(() => {
    load();
  }, [load]);

  const saveYears = async (updated) => {
    if (!updated.length) {
      toast('At least one academic year cohort is required.', 'error');
      return;
    }
    setBusy(true);
    try {
      const res = await facultyApi.setAcademicYears(updated);
      setYears(res.years);
      try { localStorage.setItem('uai_academic_years', JSON.stringify(res.years)); } catch {}
      toast('Academic cohorts updated successfully.', 'success');
      setEditingIdx(null);
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleAddYear = (e) => {
    e.preventDefault();
    const clean = newYearName.trim();
    if (!clean) return;
    if (years.some((y) => y.toLowerCase() === clean.toLowerCase())) {
      toast(`Cohort "${clean}" already exists.`, 'warn');
      return;
    }
    const updated = [...years, clean];
    saveYears(updated);
    setNewYearName('');
  };

  const handleDeleteYear = (idx) => {
    if (years.length <= 1) {
      toast('You must keep at least one cohort.', 'error');
      return;
    }
    const target = years[idx];
    executeWithConfirm({
      title: 'Remove Academic Cohort',
      message: `Are you sure you want to remove cohort "${target}"?`,
      confirmText: 'Remove Cohort',
      storageKey: 'uai_skip_delete_cohort',
      setConfirmModal,
      onConfirm: () => {
        const updated = years.filter((_, i) => i !== idx);
        saveYears(updated);
      },
    });
  };

  const startEdit = (idx) => {
    setEditingIdx(idx);
    setEditVal(years[idx]);
  };

  const submitEdit = (idx) => {
    const clean = editVal.trim();
    if (!clean) return;
    const updated = [...years];
    updated[idx] = clean;
    saveYears(updated);
  };

  const handleResetDefaults = () => {
    setConfirmModal({
      title: 'Reset Cohorts to Defaults?',
      message: 'Reset cohorts to university default (1st Year, 2nd Year, 3rd Year, 4th Year)?',
      confirmText: 'Reset Cohorts',
      confirmStyle: 'warning',
      storageKey: null,
      onConfirm: () => saveYears(['1st Year', '2nd Year', '3rd Year', '4th Year']),
    });
  };

  // Designation handlers
  const saveDesignations = async (updated) => {
    setBusy(true);
    try {
      const res = await facultyApi.saveDesignations?.(updated);
      const finalList = res?.designations?.length ? res.designations : updated;
      setDesignations(finalList);
      try { localStorage.setItem('uai_faculty_designations', JSON.stringify(finalList)); } catch {}
      return true;
    } catch (e) {
      if (e?.status === 404) {
        setDesignations(updated);
        try { localStorage.setItem('uai_faculty_designations', JSON.stringify(updated)); } catch {}
        return true;
      }
      toast(e.message || 'Failed to save designations', 'error');
      throw e;
    } finally {
      setBusy(false);
    }
  };

  const handleAddDesignation = async (e) => {
    e.preventDefault();
    const clean = newDesignation.trim();
    if (!clean) return;
    if (designations.some((d) => d.toLowerCase() === clean.toLowerCase())) {
      toast(`Designation "${clean}" already exists.`, 'warn');
      return;
    }
    const updated = [...designations, clean];
    try {
      await saveDesignations(updated);
      setNewDesignation('');
      toast('Designation added', 'success');
    } catch { /* error toasted */ }
  };

  const handleDeleteDesignation = (idx) => {
    if (designations.length <= 1) {
      toast('You must keep at least one designation.', 'error');
      return;
    }
    const target = designations[idx];
    executeWithConfirm({
      title: 'Remove Faculty Designation',
      message: `Are you sure you want to remove designation "${target}"?`,
      confirmText: 'Remove Designation',
      storageKey: 'uai_skip_delete_designation',
      setConfirmModal,
      onConfirm: async () => {
        const updated = designations.filter((_, i) => i !== idx);
        try {
          await saveDesignations(updated);
          toast('Designation removed', 'info');
        } catch { /* error toasted */ }
      },
    });
  };

  const handleResetDesignations = () => {
    setConfirmModal({
      title: 'Reset Faculty Designations?',
      message: 'Reset faculty designations to the standard university default list?',
      confirmText: 'Reset Designations',
      confirmStyle: 'warning',
      storageKey: null,
      onConfirm: async () => {
        try {
          await saveDesignations(DEFAULT_DESIGNATIONS);
          toast('Designations reset to defaults', 'success');
        } catch { /* error toasted */ }
      },
    });
  };

  // Department handlers
  const saveDepartments = async (updated) => {
    setBusy(true);
    try {
      const res = await facultyApi.setDepartments(updated);
      const finalList = res?.departments?.length ? res.departments : updated;
      setDepartments(finalList);
      try { localStorage.setItem('uai_faculty_departments', JSON.stringify(finalList)); } catch {}
      return true;
    } catch (e) {
      toast(e.message || 'Failed to save departments', 'error');
      throw e;
    } finally {
      setBusy(false);
    }
  };

  const handleAddDepartment = async (e) => {
    e.preventDefault();
    const clean = newDepartment.trim();
    if (!clean) return;
    if (departments.some((d) => d.toLowerCase() === clean.toLowerCase())) {
      toast(`Department "${clean}" already exists.`, 'warn');
      return;
    }
    const updated = [...departments, clean];
    try {
      await saveDepartments(updated);
      setNewDepartment('');
      toast('Department added', 'success');
    } catch { /* error toasted */ }
  };

  const handleDeleteDepartment = (idx) => {
    if (departments.length <= 1) {
      toast('You must keep at least one department.', 'error');
      return;
    }
    const target = departments[idx];
    executeWithConfirm({
      title: 'Remove Department',
      message: `Are you sure you want to remove department "${target}"?`,
      confirmText: 'Remove Department',
      storageKey: 'uai_skip_delete_department',
      setConfirmModal,
      onConfirm: async () => {
        const updated = departments.filter((_, i) => i !== idx);
        try {
          await saveDepartments(updated);
          toast('Department removed', 'info');
        } catch { /* error toasted */ }
      },
    });
  };

  const handleResetDepartments = () => {
    setConfirmModal({
      title: 'Reset Departments?',
      message: 'Reset departments to the standard university default list?',
      confirmText: 'Reset Departments',
      confirmStyle: 'warning',
      storageKey: null,
      onConfirm: async () => {
        try {
          await saveDepartments(DEFAULT_DEPARTMENTS);
          toast('Departments reset to defaults', 'success');
        } catch { /* error toasted */ }
      },
    });
  };

  if (loading) return <div className="f-center-pad"><div className="spinner" /></div>;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* Sub-tabs */}
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', borderBottom: '1px solid var(--border, #374151)', paddingBottom: 10 }}>
        <button
          className={`f-btn sm ${subTab === 'cohorts' ? 'f-btn-primary' : 'f-btn-ghost'}`}
          onClick={() => setSubTab('cohorts')}
        >
          <GraduationCap size={15} /> Academic Cohorts / Years
        </button>
        <button
          className={`f-btn sm ${subTab === 'subjects' ? 'f-btn-primary' : 'f-btn-ghost'}`}
          onClick={() => setSubTab('subjects')}
        >
          <BookMarked size={15} /> Courses & Subjects
        </button>
        <button
          className={`f-btn sm ${subTab === 'designations' ? 'f-btn-primary' : 'f-btn-ghost'}`}
          onClick={() => setSubTab('designations')}
        >
          <Briefcase size={15} /> Faculty Designations
        </button>
        <button
          className={`f-btn sm ${subTab === 'departments' ? 'f-btn-primary' : 'f-btn-ghost'}`}
          onClick={() => setSubTab('departments')}
        >
          <Building2 size={15} /> Academic Departments
        </button>
      </div>

      {subTab === 'subjects' && (
        <SubjectsPage user={user} embedded={true} />
      )}

      {subTab === 'cohorts' && (
        <div className="f-two-col wide-left">
          <section className="f-card">
            <div className="f-card-head">
              <div>
                <h3>Academic Cohorts / Years</h3>
                <p className="f-muted" style={{ margin: 0, fontSize: '.8rem' }}>
                  Configure degree duration or school classes (e.g. 4-year B.Tech, 3-year BBA, 11th/12th Grade).
                </p>
              </div>
              <button className="f-btn sm f-btn-ghost" onClick={handleResetDefaults} disabled={busy}>
                <RotateCcw size={13} /> Reset 4-Years
              </button>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 12 }}>
              {years.map((y, idx) => (
                <div
                  key={idx}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    padding: '10px 14px',
                    background: '#f8fafc',
                    border: '1px solid #e2e8f0',
                    borderRadius: 8,
                  }}
                >
                  {editingIdx === idx ? (
                    <div style={{ display: 'flex', gap: 8, flex: 1, marginRight: 10 }}>
                      <input
                        value={editVal}
                        onChange={(e) => setEditVal(e.target.value)}
                        style={{ flex: 1 }}
                        autoFocus
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') submitEdit(idx);
                          if (e.key === 'Escape') setEditingIdx(null);
                        }}
                      />
                      <button className="f-btn sm f-btn-primary" onClick={() => submitEdit(idx)} disabled={busy}>Save</button>
                      <button className="f-btn sm" onClick={() => setEditingIdx(null)}>Cancel</button>
                    </div>
                  ) : (
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                      <span className="mono" style={{ color: 'var(--muted, #9ca3af)', fontSize: '.8rem' }}>#{idx + 1}</span>
                      <span style={{ fontWeight: 600, fontSize: '.92rem' }}>{y}</span>
                    </div>
                  )}

                  {editingIdx !== idx && (
                    <div style={{ display: 'flex', gap: 6 }}>
                      <button className="f-btn sm" onClick={() => startEdit(idx)} disabled={busy}>Rename</button>
                      <button className="f-icon-btn danger" onClick={() => handleDeleteYear(idx)} disabled={busy || years.length <= 1} title="Remove cohort">
                        <Trash2 size={14} />
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          </section>

          <form className="f-card" onSubmit={handleAddYear}>
            <div className="f-card-head">
              <h3><Plus size={16} /> Add Cohort Year</h3>
            </div>
            <p className="f-muted" style={{ fontSize: '.8rem' }}>
              Add custom cohort names for specific degrees or schools (e.g. "MCA 1st Year", "11th Grade", "12th Grade").
            </p>
            <Field label="Cohort Name">
              <input
                required
                placeholder="e.g. 11th Grade or 3-Year BBA"
                value={newYearName}
                onChange={(e) => setNewYearName(e.target.value)}
              />
            </Field>
            <button className="f-btn f-btn-primary f-btn-block" disabled={busy || !newYearName.trim()}>
              {busy ? 'Saving…' : 'Add Cohort'}
            </button>
          </form>
        </div>
      )}

      {subTab === 'designations' && (
        <div className="f-two-col wide-left">
          <section className="f-card">
            <div className="f-card-head">
              <div>
                <h3>Faculty Designations</h3>
                <p className="f-muted" style={{ margin: 0, fontSize: '.8rem' }}>
                  Designations selectable when granting access or updating faculty/invigilator profiles.
                </p>
              </div>
              {isSuperAdmin && (
                <button className="f-btn sm f-btn-ghost" onClick={handleResetDesignations}>
                  <RotateCcw size={13} /> Reset Defaults
                </button>
              )}
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 12 }}>
              {designations.map((d, idx) => (
                <div
                  key={idx}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    padding: '10px 14px',
                    background: '#f8fafc',
                    border: '1px solid #e2e8f0',
                    borderRadius: 8,
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                    <Briefcase size={14} color="#60a5fa" />
                    <span style={{ fontWeight: 600, fontSize: '.92rem' }}>{d}</span>
                  </div>
                  {isSuperAdmin && (
                    <button
                      className="f-icon-btn danger"
                      onClick={() => handleDeleteDesignation(idx)}
                      disabled={designations.length <= 1}
                      title="Remove designation"
                    >
                      <Trash2 size={14} />
                    </button>
                  )}
                </div>
              ))}
            </div>
          </section>

          {isSuperAdmin ? (
            <form className="f-card" onSubmit={handleAddDesignation}>
              <div className="f-card-head">
                <h3><Plus size={16} /> Add Designation</h3>
              </div>
              <p className="f-muted" style={{ fontSize: '.8rem' }}>
                Add academic titles such as "Associate Dean", "Senior Lecturer", or "Adjunct Professor".
              </p>
              <Field label="Designation Title">
                <input
                  required
                  placeholder="e.g. Associate Dean"
                  value={newDesignation}
                  onChange={(e) => setNewDesignation(e.target.value)}
                />
              </Field>
              <button className="f-btn f-btn-primary f-btn-block" disabled={!newDesignation.trim()}>
                Add Designation
              </button>
            </form>
          ) : (
            <section className="f-card"><p className="f-muted">Only the Super Administrator can add or remove faculty designations.</p></section>
          )}
        </div>
      )}

      {subTab === 'departments' && (
        <div className="f-two-col wide-left">
          <section className="f-card">
            <div className="f-card-head">
              <div>
                <h3>Academic Departments</h3>
                <p className="f-muted" style={{ margin: 0, fontSize: '.8rem' }}>
                  Departments offering examinations and lab courses across the institution.
                </p>
              </div>
              <button className="f-btn sm f-btn-ghost" onClick={handleResetDepartments}>
                <RotateCcw size={13} /> Reset Defaults
              </button>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 12 }}>
              {departments.map((dept, idx) => (
                <div
                  key={idx}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    padding: '10px 14px',
                    background: '#f8fafc',
                    border: '1px solid #e2e8f0',
                    borderRadius: 8,
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                    <Building2 size={14} color="#34d399" />
                    <span style={{ fontWeight: 600, fontSize: '.92rem' }}>{dept}</span>
                  </div>
                  <button
                    className="f-icon-btn danger"
                    onClick={() => handleDeleteDepartment(idx)}
                    disabled={departments.length <= 1}
                    title="Remove department"
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              ))}
            </div>
          </section>

          <form className="f-card" onSubmit={handleAddDepartment}>
            <div className="f-card-head">
              <h3><Plus size={16} /> Add Department</h3>
            </div>
            <p className="f-muted" style={{ fontSize: '.8rem' }}>
              Add branches or schools (e.g. "Mechanical Engineering", "Biotechnology & Bioinformatics").
            </p>
            <Field label="Department Name">
              <input
                required
                placeholder="e.g. Mechanical Engineering"
                value={newDepartment}
                onChange={(e) => setNewDepartment(e.target.value)}
              />
            </Field>
            <button className="f-btn f-btn-primary f-btn-block" disabled={!newDepartment.trim()}>
              Add Department
            </button>
          </form>
        </div>
      )}

      {confirmModal && (
        <FacultyConfirmModal {...confirmModal} onClose={() => setConfirmModal(null)} />
      )}
    </div>
  );
}

function System() {
  const [sysState, setSysState] = useState({ data: null, fetchedAt: 0, loading: true });
  const [nowMs, setNowMs] = useState(() => Date.now());

  const reload = useCallback(() => {
    let active = true;
    facultyApi.system()
      .then((res) => {
        if (!active || !res) return;
        const ts = Date.now();
        setSysState({ data: res, fetchedAt: ts, loading: false });
        setNowMs(ts);
      })
      .catch(() => {
        if (active) setSysState((prev) => ({ ...prev, loading: false }));
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    const cancelInit = reload();
    const pollIv = setInterval(() => {
      facultyApi.system()
        .then((res) => {
          if (!res) return;
          const ts = Date.now();
          setSysState({ data: res, fetchedAt: ts, loading: false });
          setNowMs(ts);
        })
        .catch(() => {});
    }, 10000);
    const tickIv = setInterval(() => {
      setNowMs(Date.now());
    }, 1000);
    return () => {
      if (cancelInit) cancelInit();
      clearInterval(pollIv);
      clearInterval(tickIv);
    };
  }, [reload]);

  const { data, fetchedAt, loading } = sysState;
  if (loading && !data) return <div className="f-center-pad"><div className="spinner" /></div>;
  if (!data) return null;

  const liveUptimeSecs = Math.max(
    0,
    Math.floor(Number(data.uptime_seconds || 0) + (fetchedAt ? Math.max(0, (nowMs - fetchedAt) / 1000) : 0))
  );
  const upH = Math.floor(liveUptimeSecs / 3600);
  const upM = Math.floor((liveUptimeSecs % 3600) / 60);
  const upS = liveUptimeSecs % 60;
  const activeLangCount = (data.languages || []).filter((l) => l.available).length;

  const m = data.metrics || {};
  const mem = m.memory || {};
  const disk = m.disk || {};

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* Real-time Hardware & Performance Gauges */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 14 }}>
        <div className="f-card" style={{ padding: 16 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
            <span style={{ fontSize: '.8rem', color: 'var(--muted, #9ca3af)', display: 'flex', alignItems: 'center', gap: 6 }}>
              <Cpu size={15} /> CPU Utilization
            </span>
            <span style={{ fontWeight: 700, fontSize: '1.1rem' }}>{m.cpu_percent != null ? `${m.cpu_percent}%` : 'N/A'}</span>
          </div>
          <div style={{ background: '#e2e8f0', borderRadius: 4, height: 8, overflow: 'hidden' }}>
            <div
              style={{
                width: `${Math.min(100, Math.max(0, m.cpu_percent || 0))}%`,
                height: '100%',
                background: (m.cpu_percent || 0) > 85 ? '#ef4444' : (m.cpu_percent || 0) > 60 ? '#f59e0b' : '#10b981',
                transition: 'width 0.3s ease',
              }}
            />
          </div>
          <div style={{ fontSize: '.75rem', color: 'var(--muted, #9ca3af)', marginTop: 6 }}>
            {m.cpu_count ? `${m.cpu_count} logical processor cores` : 'Multi-core host'}
          </div>
        </div>

        <div className="f-card" style={{ padding: 16 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
            <span style={{ fontSize: '.8rem', color: 'var(--muted, #9ca3af)', display: 'flex', alignItems: 'center', gap: 6 }}>
              <Activity size={15} /> Host Memory (RAM)
            </span>
            <span style={{ fontWeight: 700, fontSize: '1.1rem' }}>{mem.percent != null ? `${mem.percent}%` : 'N/A'}</span>
          </div>
          <div style={{ background: '#e2e8f0', borderRadius: 4, height: 8, overflow: 'hidden' }}>
            <div
              style={{
                width: `${Math.min(100, Math.max(0, mem.percent || 0))}%`,
                height: '100%',
                background: (mem.percent || 0) > 85 ? '#ef4444' : (mem.percent || 0) > 70 ? '#f59e0b' : '#3b82f6',
                transition: 'width 0.3s ease',
              }}
            />
          </div>
          <div style={{ fontSize: '.75rem', color: 'var(--muted, #9ca3af)', marginTop: 6 }}>
            {mem.used_mb != null && mem.total_mb != null ? `${mem.used_mb} MB used of ${mem.total_mb} MB (${mem.free_mb} MB free)` : 'Active memory'}
          </div>
        </div>

        <div className="f-card" style={{ padding: 16 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
            <span style={{ fontSize: '.8rem', color: 'var(--muted, #9ca3af)', display: 'flex', alignItems: 'center', gap: 6 }}>
              <HardDrive size={15} /> Disk Storage
            </span>
            <span style={{ fontWeight: 700, fontSize: '1.1rem' }}>{disk.percent != null ? `${disk.percent}%` : 'N/A'}</span>
          </div>
          <div style={{ background: '#e2e8f0', borderRadius: 4, height: 8, overflow: 'hidden' }}>
            <div
              style={{
                width: `${Math.min(100, Math.max(0, disk.percent || 0))}%`,
                height: '100%',
                background: (disk.percent || 0) > 90 ? '#ef4444' : (disk.percent || 0) > 75 ? '#f59e0b' : '#8b5cf6',
                transition: 'width 0.3s ease',
              }}
            />
          </div>
          <div style={{ fontSize: '.75rem', color: 'var(--muted, #9ca3af)', marginTop: 6 }}>
            {disk.used_gb != null && disk.total_gb != null ? `${disk.used_gb} GB used of ${disk.total_gb} GB` : 'Workspace storage'}
            <span style={{ display: 'block', fontSize: '.7rem', color: 'var(--muted, #9ca3af)', marginTop: 2 }}>
              {disk.label || 'Host Storage (Docker Volume)'}
            </span>
          </div>
        </div>

        <div className="f-card" style={{ padding: 16 }}>
          {(() => {
            const gpuHw = Boolean(m.gpu?.available || m.gpu?.hardware_detected);
            const gpuSandboxActive = m.gpu?.sandbox_active !== undefined ? Boolean(m.gpu.sandbox_active) : Boolean(m.gpu?.gpu_config?.active !== false);
            const gpuActive = Boolean(m.gpu?.available && gpuSandboxActive);
            return (
              <>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                  <span style={{ fontSize: '.8rem', color: 'var(--muted, #9ca3af)', display: 'flex', alignItems: 'center', gap: 6 }}>
                    <Zap size={15} color={gpuActive ? '#10b981' : (gpuHw ? '#f59e0b' : '#6b7280')} /> Hardware GPU
                  </span>
                  <span style={{ fontWeight: 700, fontSize: '.9rem', color: gpuActive ? '#10b981' : (gpuHw ? '#d97706' : 'var(--muted, #9ca3af)') }}>
                    {gpuActive ? 'ACTIVE' : gpuHw ? 'CPU SANDBOX' : 'CPU ONLY'}
                  </span>
                </div>
                <div style={{ background: '#e2e8f0', borderRadius: 4, height: 8, overflow: 'hidden' }}>
                  <div
                    style={{
                      width: gpuActive ? '100%' : gpuHw ? '45%' : '15%',
                      height: '100%',
                      background: gpuActive ? '#10b981' : (gpuHw ? '#f59e0b' : '#6b7280'),
                      transition: 'width 0.3s ease',
                    }}
                  />
                </div>
                <div style={{ fontSize: '.75rem', color: 'var(--muted, #9ca3af)', marginTop: 6, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={m.gpu?.name || m.gpu?.detail || 'Integrated / CPU host'}>
                  {gpuActive
                    ? `${m.gpu.name || 'CUDA Acceleration Active'}${m.gpu.memory_total_mb ? ` · ${m.gpu.memory_used_mb || 0}/${m.gpu.memory_total_mb} MB VRAM` : ''}${m.gpu.gpu_config?.max_concurrent_jobs ? ` · ${m.gpu.gpu_config.effective_per_job_mb || 2048} MB×${m.gpu.gpu_config.max_concurrent_jobs}` : ''}`
                    : gpuHw
                      ? `${m.gpu.name || 'GPU Detected'} · Sandbox CPU Mode (GPU_ENABLED=false)`
                      : (m.gpu?.detail || 'No dedicated GPU / CPU execution')}
                </div>
              </>
            );
          })()}
        </div>
      </div>

      <div className="f-two-col">
        <section className="f-card">
          <div className="f-card-head">
            <h3>Platform & Database Health</h3>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span style={{ fontSize: '.72rem', fontWeight: 700, color: '#059669', background: '#ecfdf5', border: '1px solid #a7f3d0', padding: '2px 8px', borderRadius: 999 }}>
                Live (10s)
              </span>
              <button className="f-btn sm" onClick={reload}>Refresh Metrics</button>
            </div>
          </div>
          <div className="f-kv-grid">
            <div><span>Server Version</span><b>{data.version || '1.0.0'}</b></div>
            <div><span>Active Backend</span><b>{data.database === 'supabase' ? 'Supabase (cloud PostgreSQL)' : 'Local SQLite (offline mode)'}</b></div>
            <div><span>DB Health</span><b><span style={{ color: data.database_status === 'HEALTHY' ? '#10b981' : '#f59e0b' }}>{data.database_status || 'HEALTHY'}</span> ({data.db_latency_ms != null ? `${data.db_latency_ms} ms` : '< 1 ms'})</b></div>
            <div><span>Sandbox Isolation</span><b>{data.sandbox?.privilege_drop ? 'per-student UID + rlimits (POSIX)' : 'Isolated workspace directories + rlimits'}</b></div>
            <div><span>System Uptime</span><b className="mono">{upH}h {String(upM).padStart(2, '0')}m {String(upS).padStart(2, '0')}s</b></div>
            <div><span>Candidate Workstations Online</span><b>{data.candidates_online ?? 0} active</b></div>
          </div>
          <div className="f-section-title">SQL Laboratory Engines</div>
          {Object.entries(data.sql_engines || {}).map(([k, e]) => (
            <div key={k} className="f-health">
              {e.available ? <CheckCircle2 size={16} color="#059669" /> : <XCircle size={16} color="#dc2626" />}
              <b>{e.label}</b>
              <span className="f-sub">{e.detail}</span>
            </div>
          ))}
        </section>

        <section className="f-card">
          <div className="f-card-head">
            <h3>Language Toolchains</h3>
            <span className="f-sub">{activeLangCount} / {(data.languages || []).length} ready</span>
          </div>
          {(data.languages || []).map((l) => (
            <div key={l.id} className="f-health">
              {l.available ? <CheckCircle2 size={16} color="#059669" /> : <XCircle size={16} color="#dc2626" />}
              <b>{l.label}</b>
              {l.mode === 'preview' && (
                <span style={{ fontSize: '.68rem', fontWeight: 700, padding: '1px 6px', borderRadius: 999, background: '#eff6ff', color: '#1d4ed8', border: '1px solid #bfdbfe' }}>
                  Preview
                </span>
              )}
              <span className="f-sub mono">{(l.extensions || []).join(' ')}</span>
            </div>
          ))}
        </section>
      </div>
    </div>
  );
}

const ADMIN_ONLY_SECTIONS = new Set(['branding', 'academic_structure', 'access', 'system']);

export default function SettingsPage({ section, go, user, setUser, onLogout }) {
  const isInvigilator = user?.role === 'INVIGILATOR';
  const isSuperAdmin = user?.role === 'SUPER_ADMIN';

  const sections = isSuperAdmin
    ? SECTIONS
    : isInvigilator
    ? SECTIONS.filter(([k]) => k === 'profile' || k === 'security')
    : SECTIONS.filter(([k]) => !ADMIN_ONLY_SECTIONS.has(k));

  const validKeys = new Set(sections.map(([k]) => k));
  if (isSuperAdmin && validKeys.has('academic_structure')) {
    validKeys.add('subjects');
    validKeys.add('academic_years');
    validKeys.add('departments');
  }
  const activeSection = validKeys.has(section) ? section : 'profile';
  const activeTabKey = (activeSection === 'subjects' || activeSection === 'academic_years' || activeSection === 'departments') ? 'academic_structure' : activeSection;

  useEffect(() => {
    if (section && !validKeys.has(section)) {
      go('settings', 'profile');
    }
  }, [section, user?.role]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="f-page">
      <div className="f-page-head">
        <div>
          <h1>{isInvigilator ? 'Profile & Password' : 'Settings'}</h1>
          <p>
            {isInvigilator
              ? 'Manage your invigilator account details and password.'
              : isSuperAdmin
              ? 'Your account, academic cohorts, alerts, faculty access and platform health.'
              : 'Manage your profile, password, alert preferences and sealed evidence checks.'}
          </p>
        </div>
      </div>
      <div className="f-tabs">{sections.map(([k, Icon, l]) => <button key={k} className={activeTabKey === k ? 'on' : ''} onClick={() => go('settings', k)}><Icon size={15} /> {l}</button>)}</div>
      <div className="f-tab-body">
        {activeSection === 'profile' && (
          <Profile
            key={`${user?.id || user?.email || 'anon'}:${user?.full_name || ''}:${user?.designation || ''}:${user?.department || ''}:${user?.title_prefix || ''}`}
            user={user}
            setUser={setUser}
            onLogout={onLogout}
          />
        )}
        {activeSection === 'security' && <Security onLogout={onLogout} />}
        {isSuperAdmin && activeSection === 'branding' && <BrandingSection user={user} />}
        {!isInvigilator && activeSection === 'notifications' && <Notifications />}
        {isSuperAdmin && (activeSection === 'academic_structure' || activeSection === 'academic_years' || activeSection === 'subjects') && (
          <AcademicStructureSection
            key={activeSection === 'subjects' ? 'subjects' : 'cohorts'}
            user={user}
            initialTab={activeSection === 'subjects' ? 'subjects' : 'cohorts'}
          />
        )}
        {isSuperAdmin && activeSection === 'access' && <Access user={user} setUser={setUser} />}
        {!isInvigilator && activeSection === 'verify' && <Verify />}
        {isSuperAdmin && activeSection === 'system' && <System />}
      </div>
    </div>
  );
}
