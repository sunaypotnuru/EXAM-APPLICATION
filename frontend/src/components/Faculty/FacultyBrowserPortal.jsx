import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle, ArrowRight, Calendar, Camera, CheckCircle, CheckCircle2, Clock,
  Download, Eye, EyeOff, FileText, KeyRound, LayoutDashboard, LogOut, MapPin,
  Monitor, Moon, Radio, RefreshCw, Search, ShieldCheck, Sun, User, Users, Wifi, WifiOff, X,
} from 'lucide-react';
import ExamLogo from '../Common/ExamLogo';
import { detectPlatform, facultyApi, syncDesktopChrome } from '../../services/api';
import useFacultySocket from '../../hooks/useFacultySocket';
import { backdropDismissHandlers } from '../../utils/backdropDismiss';
import { compressImageToDataUrl } from '../../utils/imageUpload';
import '../../styles/student.css';

const PREFIX_OPTIONS = ['', 'Dr.', 'Prof.', 'Assoc. Prof.', 'Asst. Prof.', 'Mr.', 'Ms.', 'Mrs.'];

const DEFAULT_DESIGNATIONS = [
  'Professor', 'Associate Professor', 'Assistant Professor', 'Dean & Professor', 'Dean',
  'Head of Department (HOD)', 'Lecturer', 'Visiting Faculty', 'Lab Instructor', 'Lab Assistant', 'Invigilator',
];

const DEFAULT_DEPARTMENTS = [
  'Computer Science & Engineering', 'Information Technology', 'School of Design',
  'Computer Science & AI', 'Data Science & Analytics', 'Cybersecurity & Networks',
  'Software Engineering', 'Electronics & Communication Engineering',
  'School of Business & Management', 'School of Liberal Arts & Sciences',
];

function fmtWhen(iso) {
  if (!iso) return 'TBA';
  try {
    return new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  } catch {
    return String(iso);
  }
}

function parseNamePrefix(name = '') {
  const clean = String(name || '').trim();
  for (const p of PREFIX_OPTIONS) {
    if (p && clean.toLowerCase().startsWith(p.toLowerCase() + ' ')) {
      return { prefix: p, clean: clean.slice(p.length + 1).trimStart() };
    }
  }
  return { prefix: '', clean };
}

function FacultyAvatar({ user, size = 38 }) {
  const fullName = user?.full_name || user?.email || 'Faculty';
  const initials = (fullName.replace(/^(prof|dr|assoc\.?\s*prof|asst\.?\s*prof|mr|ms|mrs)\.?\s+/i, '')
    .split(/\s+/)
    .slice(0, 2)
    .map((x) => x[0])
    .join('') || 'F').toUpperCase();
  if (user?.profile_pic_b64) {
    return (
      <img
        src={user.profile_pic_b64}
        alt={fullName}
        style={{
          width: size,
          height: size,
          borderRadius: '50%',
          objectFit: 'cover',
          border: '2px solid rgba(56, 189, 248, 0.55)',
          flexShrink: 0,
        }}
      />
    );
  }
  return (
    <div
      style={{
        width: size,
        height: size,
        borderRadius: '50%',
        background: 'linear-gradient(135deg, #1d4ed8, #059669)',
        color: '#fff',
        fontWeight: 800,
        fontSize: Math.max(12, Math.round(size * 0.36)),
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        flexShrink: 0,
      }}
    >
      {initials}
    </div>
  );
}

export default function FacultyBrowserPortal({ user, setUser, onLogout }) {
  const rawPlatform = detectPlatform();
  const os = rawPlatform === 'macos' ? 'macos' : (rawPlatform === 'linux' ? 'linux' : 'windows');
  const isSuperAdmin = user?.role === 'SUPER_ADMIN';

  const [page, setPage] = useState('download');
  const [slotTab, setSlotTab] = useState('live');
  const [portalDark, setPortalDark] = useState(() => {
    try { return localStorage.getItem('uai_portal_theme') === 'dark'; } catch { return false; }
  });

  const [dashboard, setDashboard] = useState(null);
  const [slots, setSlots] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [search, setSearch] = useState('');
  const [yearFilter, setYearFilter] = useState('ALL');
  const [detailSlot, setDetailSlot] = useState(null);

  // Profile & Password state
  const [designations, setDesignations] = useState(DEFAULT_DESIGNATIONS);
  const [departments, setDepartments] = useState(DEFAULT_DEPARTMENTS);
  const parsedName = useMemo(() => parseNamePrefix(user?.full_name || ''), [user?.full_name]);
  const [prefix, setPrefix] = useState(user?.title_prefix ?? parsedName.prefix);
  const [profileForm, setProfileForm] = useState({
    full_name: parsedName.clean,
    designation: user?.designation || 'Assistant Professor',
    department: user?.department || 'Computer Science & AI',
  });

  const openPage = useCallback((nextPage) => {
    if (nextPage === 'profile') {
      const p = parseNamePrefix(user?.full_name || '');
      setPrefix(user?.title_prefix ?? p.prefix);
      setProfileForm({
        full_name: p.clean,
        designation: user?.designation || 'Assistant Professor',
        department: user?.department || 'Computer Science & AI',
      });
    }
    setPage(nextPage);
  }, [user?.full_name, user?.title_prefix, user?.designation, user?.department]);
  const [profileBusy, setProfileBusy] = useState(false);
  const [picBusy, setPicBusy] = useState(false);
  const [profileFeedback, setProfileFeedback] = useState({ type: '', text: '' });
  const picInputRef = useRef(null);

  const [pwForm, setPwForm] = useState({ current: '', next: '', confirm: '' });
  const [pwVis, setPwVis] = useState({ current: false, next: false, confirm: false });
  const [pwBusy, setPwBusy] = useState(false);
  const [pwFeedback, setPwFeedback] = useState({ type: '', text: '' });
  const [isOnline, setIsOnline] = useState(() => (typeof navigator === 'undefined' ? true : navigator.onLine !== false));
  const { subscribe: subscribeLive } = useFacultySocket(true);
  const portalSyncTimerRef = useRef(null);

  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const syncOnline = () => setIsOnline(navigator.onLine !== false);
    window.addEventListener('online', syncOnline);
    window.addEventListener('offline', syncOnline);
    return () => {
      window.removeEventListener('online', syncOnline);
      window.removeEventListener('offline', syncOnline);
    };
  }, []);

  const togglePortalTheme = () => {
    setPortalDark((prev) => {
      const next = !prev;
      try { localStorage.setItem('uai_portal_theme', next ? 'dark' : 'light'); } catch { /* ignore */ }
      return next;
    });
  };

  useEffect(() => {
    syncDesktopChrome({
      theme: portalDark ? 'dark' : 'light',
      bg: portalDark ? '#0f172a' : '#f8fafc',
      bgCss: '',
      border: portalDark ? '#334155' : '#e2e8f0',
      text: portalDark ? '#f1f5f9' : '#0f172a',
      muted: portalDark ? '#94a3b8' : '#64748b',
      iconColor: portalDark ? '#94a3b8' : '#64748b',
      badgeBg: portalDark ? 'rgba(56, 189, 248, 0.14)' : 'rgba(37, 99, 235, 0.08)',
      badgeText: portalDark ? '#38bdf8' : '#1d4ed8',
      badgeBorder: portalDark ? 'rgba(56, 189, 248, 0.28)' : 'rgba(37, 99, 235, 0.22)',
      hoverBg: portalDark ? 'rgba(248, 250, 252, 0.10)' : 'rgba(15, 23, 42, 0.07)',
      title: 'ExamProctor Faculty',
      subtitle: 'Faculty Portal',
      online: typeof navigator !== 'undefined' ? navigator.onLine !== false : true,
    });
  }, [portalDark]);

  useEffect(() => {
    if (!detailSlot) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') setDetailSlot(null);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [detailSlot]);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [dashRes, slotsRes] = await Promise.all([
        facultyApi.dashboard(),
        facultyApi.slots(),
      ]);
      setDashboard(dashRes || null);
      setSlots(Array.isArray(slotsRes?.slots) ? slotsRes.slots : []);
    } catch (ex) {
      setError(ex?.message || 'Unable to load faculty portal data.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    Promise.all([facultyApi.dashboard(), facultyApi.slots()])
      .then(([dashRes, slotsRes]) => {
        if (!active) return;
        setDashboard(dashRes || null);
        setSlots(Array.isArray(slotsRes?.slots) ? slotsRes.slots : []);
      })
      .catch((ex) => {
        if (active) setError(ex?.message || 'Unable to load faculty portal data.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    if (isSuperAdmin) {
      facultyApi.designations?.().then((r) => {
        if (active && r?.designations?.length) setDesignations(r.designations);
      }).catch(() => {});
      facultyApi.departments?.().then((r) => {
        if (active && r?.departments?.length) setDepartments(r.departments);
      }).catch(() => {});
    }
    const silentSync = () => {
      if (!active) return;
      Promise.all([facultyApi.me(), facultyApi.dashboard(), facultyApi.slots()])
        .then(([meRes, dashRes, slotsRes]) => {
          if (!active) return;
          if (meRes && setUser) setUser((prev) => ({ ...(prev || {}), ...meRes }));
          if (dashRes) setDashboard(dashRes);
          if (Array.isArray(slotsRes?.slots)) setSlots(slotsRes.slots);
        })
        .catch(() => {});
    };
    const onFocusOrVis = () => {
      if (typeof document === 'undefined' || document.visibilityState === 'visible') {
        silentSync();
      }
    };
    const iv = setInterval(silentSync, 20000);
    const unsubLive = subscribeLive((m) => {
      if (['slot_changed', 'candidate_changed', 'submission', 'submission_removed', 'evaluation', 'directory_changed', 'faculty_profile_changed', 'faculty_users_changed', 'presence', 'telemetry'].includes(m?.event)) {
        if (portalSyncTimerRef.current) clearTimeout(portalSyncTimerRef.current);
        portalSyncTimerRef.current = setTimeout(silentSync, 500);
      }
    });
    window.addEventListener('focus', onFocusOrVis);
    document.addEventListener('visibilitychange', onFocusOrVis);
    return () => {
      active = false;
      clearInterval(iv);
      if (portalSyncTimerRef.current) clearTimeout(portalSyncTimerRef.current);
      unsubLive();
      window.removeEventListener('focus', onFocusOrVis);
      document.removeEventListener('visibilitychange', onFocusOrVis);
    };
  }, [isSuperAdmin, setUser, subscribeLive]);

  const groupedSlots = useMemo(() => {
    const live = [];
    const draft = [];
    const completed = [];
    for (const s of slots) {
      const st = String(s.status || '').toUpperCase();
      if (st === 'LAUNCHED') live.push(s);
      else if (st === 'COMPLETED' || st === 'ARCHIVED') completed.push(s);
      else draft.push(s);
    }
    return { live, draft, completed };
  }, [slots]);

  const yearsList = useMemo(() => {
    const ys = new Set();
    for (const s of slots) {
      if (s.target_year) ys.add(s.target_year);
    }
    return ['ALL', ...Array.from(ys)];
  }, [slots]);

  const filteredSlots = useMemo(() => {
    const q = search.trim().toLowerCase();
    const filterList = (arr) => arr.filter((s) => {
      if (yearFilter !== 'ALL' && (s.target_year || '') !== yearFilter) return false;
      if (!q) return true;
      return `${s.exam_title || ''} ${s.exam_lab_id || ''} ${s.subject_code || ''} ${s.subject_name || ''} ${s.room || ''} ${s.faculty_in_charge || ''}`
        .toLowerCase()
        .includes(q);
    });
    return {
      live: filterList(groupedSlots.live),
      draft: filterList(groupedSlots.draft),
      completed: filterList(groupedSlots.completed),
      all: filterList(slots),
    };
  }, [groupedSlots, slots, search, yearFilter]);

  const handleSaveProfile = async (e) => {
    e.preventDefault();
    setProfileFeedback({ type: '', text: '' });
    const trimmed = profileForm.full_name.trim();
    if (!trimmed) {
      setProfileFeedback({ type: 'error', text: 'Full name cannot be empty.' });
      return;
    }
    const combinedName = prefix
      ? (trimmed.toLowerCase().startsWith(prefix.toLowerCase() + ' ') ? trimmed : `${prefix} ${trimmed}`)
      : trimmed;
    const payload = { full_name: combinedName, title_prefix: prefix };
    if (isSuperAdmin) {
      payload.designation = profileForm.designation;
      payload.department = profileForm.department;
    }
    setProfileBusy(true);
    try {
      const res = await facultyApi.updateProfile(payload);
      if (setUser) {
        setUser((prev) => (prev ? {
          ...prev,
          ...(res?.user || {}),
          full_name: combinedName,
          title_prefix: prefix,
          ...(isSuperAdmin ? { designation: profileForm.designation, department: profileForm.department } : {}),
        } : prev));
      }
      setProfileFeedback({ type: 'success', text: 'Faculty profile updated and synced.' });
    } catch (ex) {
      setProfileFeedback({ type: 'error', text: ex?.message || 'Failed to update profile.' });
    } finally {
      setProfileBusy(false);
    }
  };

  const handlePhotoSelected = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setProfileFeedback({ type: '', text: '' });
    setPicBusy(true);
    try {
      const b64 = await compressImageToDataUrl(file, 256);
      const res = await facultyApi.updateProfile({ profile_pic_b64: b64 });
      if (setUser) {
        setUser((prev) => (prev ? { ...prev, ...(res?.user || {}), profile_pic_b64: res?.user?.profile_pic_b64 || b64 } : prev));
      }
      setProfileFeedback({ type: 'success', text: 'Profile photo saved and synced.' });
    } catch (err) {
      setProfileFeedback({ type: 'error', text: err?.message || 'Could not upload profile photo.' });
    } finally {
      setPicBusy(false);
      if (picInputRef.current) picInputRef.current.value = '';
    }
  };

  const handleRemovePhoto = async () => {
    setProfileFeedback({ type: '', text: '' });
    setPicBusy(true);
    try {
      const res = await facultyApi.updateProfile({ profile_pic_b64: '' });
      if (setUser) {
        setUser((prev) => (prev ? { ...prev, ...(res?.user || {}), profile_pic_b64: '' } : prev));
      }
      setProfileFeedback({ type: 'success', text: 'Profile photo removed.' });
    } catch (err) {
      setProfileFeedback({ type: 'error', text: err?.message || 'Failed removing profile photo.' });
    } finally {
      setPicBusy(false);
    }
  };

  const handlePasswordChange = async (e) => {
    e.preventDefault();
    setPwFeedback({ type: '', text: '' });
    if (pwForm.next.length < 8) {
      setPwFeedback({ type: 'error', text: 'New password must be at least 8 characters (include uppercase, lowercase & digit/symbol).' });
      return;
    }
    if (pwForm.next !== pwForm.confirm) {
      setPwFeedback({ type: 'error', text: 'New password and confirmation do not match.' });
      return;
    }
    setPwBusy(true);
    try {
      const res = await facultyApi.changePassword(pwForm.current, pwForm.next);
      setPwForm({ current: '', next: '', confirm: '' });
      setPwFeedback({ type: 'success', text: res?.message || 'Password updated! Signing out so you can re-authenticate cleanly…' });
      setTimeout(() => { onLogout?.(); }, 1800);
    } catch (ex) {
      setPwFeedback({ type: 'error', text: ex?.message || 'Unable to update password.' });
    } finally {
      setPwBusy(false);
    }
  };

  const renderSlotCard = (s) => {
    const st = String(s.status || 'DRAFT').toUpperCase();
    const isLive = st === 'LAUNCHED';
    const isDone = st === 'COMPLETED' || st === 'ARCHIVED';
    const total = Number(s.total_candidates || 0);
    const submitted = Number(s.submitted_candidates || 0);
    const active = Number(s.active_candidates || 0);
    const pct = total > 0 ? Math.min(100, Math.round((submitted / total) * 100)) : 0;

    return (
      <div key={s.id} className={`stu-pcard stu-pexam-card${isLive ? ' live' : ''}`}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
          <span className="stu-tag mono">{s.subject_code || s.exam_type || 'LAB'}</span>
          <span className={`stu-status-badge ${isLive ? 'live' : isDone ? 'done' : 'upcoming'}`}>
            {isLive ? <><Radio size={11} /> LIVE</> : isDone ? st : 'SCHEDULED'}
          </span>
        </div>

        <div>
          <div className="stu-pexam-sub">{s.subject_name || 'Examination Slot'}</div>
          <div className="stu-pexam-title">{s.exam_title}</div>
        </div>

        <div className="stu-pexam-facts">
          <span title={s.exam_lab_id}><KeyRound size={12} /> <b className="mono">{s.exam_lab_id}</b></span>
          <span><Clock size={12} /> {s.duration_mins || 60} min{s.target_year ? ` · ${s.target_year}` : ''}</span>
          <span><Calendar size={12} /> {fmtWhen(s.scheduled_start || s.launched_at || s.created_at)}</span>
          <span><MapPin size={12} /> {s.room || s.faculty_in_charge || 'Lab'}</span>
        </div>

        <div className="stu-pexam-progress"><i style={{ width: `${pct}%` }} /></div>
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '.75rem', color: portalDark ? '#94a3b8' : '#64748b' }}>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
            <CheckCircle2 size={12} color="#059669" /> {submitted}/{total} submitted
          </span>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
            <Users size={12} /> {isLive ? `${active} writing` : `${total} enrolled`}
          </span>
        </div>

        <div className="stu-pexam-foot">
          <button type="button" className="stu-pbtn sm ghost" onClick={() => setDetailSlot(s)}>
            <FileText size={13} /> Summary
          </button>
          <button type="button" className="stu-pbtn sm primary" style={{ marginLeft: 'auto' }} onClick={() => setPage('download')}>
            <Monitor size={13} /> Open Desktop App
          </button>
        </div>
      </div>
    );
  };

  const navItems = [
    { id: 'download', label: 'Download App', icon: Download },
    { id: 'overview', label: 'Overview', icon: LayoutDashboard },
    { id: 'slots', label: 'My Exam Slots', icon: Calendar, badge: groupedSlots.live.length || 0 },
    { id: 'profile', label: 'Profile & Password', icon: User },
  ];

  const activeSlotList = filteredSlots[slotTab] || [];

  return (
    <div className={`stu-shell${portalDark ? ' dark' : ''}`}>
      <aside className="stu-sidebar">
        <div className="stu-sbrand" onClick={() => setPage('download')}>
          <ExamLogo size={34} showText isLight={false} />
          <div className="stu-sbrand-role">Faculty Portal</div>
        </div>

        <nav className="stu-snav">
          {navItems.map((n) => {
            const Icon = n.icon;
            return (
              <button
                key={n.id}
                type="button"
                className={page === n.id ? 'on' : ''}
                onClick={() => openPage(n.id)}
              >
                <Icon size={17} />
                <span>{n.label}</span>
                {n.badge > 0 && <em className="stu-sbadge">{n.badge}</em>}
              </button>
            );
          })}
        </nav>

        <div className="stu-sbottom">
          <button type="button" className="stu-theme-btn" onClick={togglePortalTheme}>
            {portalDark ? <Sun size={15} /> : <Moon size={15} />}
            <span>{portalDark ? 'Daylight Theme' : 'Midnight Theme'}</span>
          </button>

          <div
            className="stu-suser"
            role="button"
            tabIndex={0}
            title="View Profile & Settings"
            style={{ cursor: 'pointer' }}
            onClick={() => openPage('profile')}
            onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openPage('profile'); } }}
          >
            <FacultyAvatar user={user} size={36} />
            <div style={{ minWidth: 0, flex: 1 }}>
              <b>{user?.full_name || 'Faculty'}</b>
              <span>{user?.role || 'FACULTY'}</span>
            </div>
            <button type="button" className="stu-icon-btn dark" title="Sign out" onClick={(e) => { e.stopPropagation(); onLogout(); }}>
              <LogOut size={16} />
            </button>
          </div>
        </div>
      </aside>

      <main className="stu-main">
        <div className="stu-page">
          <div className="stu-page-head">
            <div style={{ minWidth: 0, flex: '1 1 320px', overflowWrap: 'anywhere' }}>
              <h1>
                {page === 'download' && 'Download ExamProctor Faculty Desktop'}
                {page === 'overview' && `Welcome back, ${user?.full_name || 'Faculty'}`}
                {page === 'slots' && 'My Examination Slots'}
                {page === 'profile' && 'Profile & Account Security'}
              </h1>
              <p className="stu-portal-muted">
                {user?.designation || 'Faculty'} · {user?.department || 'Academic Department'} · {user?.email}
              </p>
            </div>
            <div style={{ marginLeft: 'auto', display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <button
                type="button"
                className={`stu-profile-pill${page === 'profile' ? ' on' : ''}`}
                onClick={() => openPage('profile')}
                title="Open Profile & Account Security"
              >
                <FacultyAvatar user={user} size={24} />
                <span>{user?.full_name || 'Profile'}</span>
              </button>
              <span className={`stu-conn-pill ${isOnline ? 'on' : ''}`}>
                {isOnline ? <Wifi size={13} /> : <WifiOff size={13} />}
                {isOnline ? 'Connected' : 'Offline'}
              </span>
              <button type="button" className="stu-pbtn ghost" onClick={loadData} disabled={loading}>
                <RefreshCw size={15} /> Refresh
              </button>
            </div>
          </div>

          {error && (
            <div className="stu-portal-alert err" style={{ marginBottom: 16 }}>
              <AlertCircle size={16} /><span>{error}</span>
            </div>
          )}

          {/* -------------------- DOWNLOAD GATE (Default in Chrome) -------------------- */}
          {page === 'download' && (
            <div style={{ display: 'grid', gap: 18 }}>
              <div className="stu-pcard" style={{ borderLeft: '4px solid #2563eb' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 18, flexWrap: 'wrap' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
                    <FacultyAvatar user={user} size={62} />
                    <div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: '#059669', fontWeight: 750, fontSize: '.85rem' }}>
                        <ShieldCheck size={17} /> Faculty Account Verified via Web Portal
                      </div>
                      <h2 style={{ margin: '4px 0 2px', fontSize: '1.25rem' }}>{user?.full_name}</h2>
                      <div className="stu-portal-muted" style={{ fontSize: '.85rem' }}>
                        Slot Summary: <b>{groupedSlots.live.length}</b> Live · <b>{groupedSlots.draft.length}</b> Draft / Scheduled · <b>{groupedSlots.completed.length}</b> Completed
                      </div>
                    </div>
                  </div>
                  {os === 'linux' ? (
                    <span className="stu-pbtn" style={{ background: '#f1f5f9', color: '#475569', border: '1px solid #cbd5e1', cursor: 'default' }}>
                      Linux Faculty Desktop Not Bundled — Use Windows / macOS Below
                    </span>
                  ) : (
                    <a
                      href={facultyApi.installerUrl(os)}
                      download
                      onClick={(e) => {
                        e.preventDefault();
                        setError('');
                        facultyApi.downloadInstaller(os).catch((err) => setError(err?.message || 'Unable to start installer download.'));
                      }}
                      className="stu-pbtn primary"
                    >
                      <Download size={16} /> Download ExamProctor Faculty ({os === 'macos' ? 'macOS' : 'Windows x64'})
                    </a>
                  )}
                </div>
              </div>

              <div className="stu-pcard">
                <h3 style={{ marginTop: 0 }}>Full Command Center Runs in ExamProctor Faculty Desktop</h3>
                <p className="stu-portal-muted" style={{ lineHeight: 1.6 }}>
                  In standard browsers (Chrome, Edge, Safari, Firefox), you can inspect live/upcoming/completed exam slots, manage your name &amp; password, and download the desktop runtime. Authoring papers, revealing exam passwords, live invigilation radar, remote locks, and archive exports require <b>ExamProctor Faculty</b> (zero exam lockdown — normal faculty multitasking).
                </p>
                <ol className="stu-steps-list">
                  <li>
                    {os === 'linux' ? (
                      <>
                        Pre-built <b>ExamProctor Faculty</b> installers are currently packaged for{' '}
                        <code>Windows (.exe / .msi)</code> and <code>macOS (.dmg / .pkg)</code>. Select an installer below for your workstation:
                      </>
                    ) : (
                      <>
                        Click <b>Download ExamProctor Faculty</b> above and install{' '}
                        <code>{os === 'macos' ? 'ExamProctorFaculty-*.dmg / .pkg' : 'ExamProctorFacultySetup-x64.exe'}</code>.
                      </>
                    )}
                  </li>
                  <li>
                    Open <b>ExamProctor Faculty</b> from your Desktop icon or <code>/Applications</code> — it connects automatically to the examination server.
                  </li>
                  <li>
                    {os === 'macos' ? (
                      <>
                        <b>macOS First Launch:</b> If macOS Gatekeeper warns on unsigned build, open{' '}
                        <b>System Settings → Privacy &amp; Security → Open Anyway</b> (or run{' '}
                        <code>xattr -cr &quot;/Applications/ExamProctor Faculty.app&quot;</code>). On macOS 15+, allow{' '}
                        <b>Local Network</b> access when prompted so it can reach the LAN exam server.
                      </>
                    ) : (
                      <>Sign in inside <b>ExamProctor Faculty</b> to manage live labs, unlock requests, evaluations, and evidence downloads.</>
                    )}
                  </li>
                </ol>
                <div style={{ display: 'flex', gap: 10, marginTop: 14, flexWrap: 'wrap' }}>
                  <a href={facultyApi.installerUrl('windows')} download onClick={(e) => { e.preventDefault(); setError(''); facultyApi.downloadInstaller('windows').catch((err) => setError(err?.message || 'Download failed')); }} className="stu-pbtn sm ghost"><Download size={13} /> Windows Installer (.exe / .msi)</a>
                  <a href={facultyApi.installerUrl('macos', 'arm64')} download onClick={(e) => { e.preventDefault(); setError(''); facultyApi.downloadInstaller('macos', 'arm64').catch((err) => setError(err?.message || 'Download failed')); }} className="stu-pbtn sm ghost"><Download size={13} /> Mac Apple Silicon (.dmg)</a>
                  <a href={facultyApi.installerUrl('macos', 'x86_64')} download onClick={(e) => { e.preventDefault(); setError(''); facultyApi.downloadInstaller('macos', 'x86_64').catch((err) => setError(err?.message || 'Download failed')); }} className="stu-pbtn sm ghost"><Download size={13} /> Mac Intel x86_64 (.dmg)</a>
                  <button type="button" className="stu-pbtn sm ghost" onClick={() => setPage('slots')}><Calendar size={13} /> View My Exam Slots</button>
                  <button type="button" className="stu-pbtn sm ghost" onClick={() => setPage('profile')}><User size={13} /> Profile &amp; Password</button>
                </div>
              </div>
            </div>
          )}

          {/* -------------------- OVERVIEW -------------------- */}
          {page === 'overview' && (
            <div style={{ display: 'grid', gap: 18 }}>
              <div className="stu-pkpi-grid">
                <div className="stu-pkpi" onClick={() => { setSlotTab('live'); setPage('slots'); }}>
                  <span>Live Slots Now</span>
                  <strong style={{ color: groupedSlots.live.length ? '#059669' : undefined }}>
                    {dashboard?.slots_live ?? groupedSlots.live.length}
                  </strong>
                  <small>{groupedSlots.live.length ? 'Currently open for candidates' : 'No active slot right now'}</small>
                </div>
                <div className="stu-pkpi" onClick={() => { setSlotTab('draft'); setPage('slots'); }}>
                  <span>Draft / Scheduled</span>
                  <strong style={{ color: '#2563eb' }}>{dashboard?.slots_draft ?? groupedSlots.draft.length}</strong>
                  <small>Upcoming or pending launch</small>
                </div>
                <div className="stu-pkpi" onClick={() => { setSlotTab('completed'); setPage('slots'); }}>
                  <span>Completed Slots</span>
                  <strong>{dashboard?.slots_completed ?? groupedSlots.completed.length}</strong>
                  <small>Concluded examinations</small>
                </div>
                <div className="stu-pkpi" onClick={() => setPage('download')}>
                  <span>Online Candidates</span>
                  <strong style={{ color: '#0284c7' }}>
                    {dashboard?.candidates_online ?? 0} / {dashboard?.candidates_live ?? 0}
                  </strong>
                  <small>{dashboard?.submissions_live ?? 0} submitted · {dashboard?.locked_live ?? 0} locked</small>
                </div>
              </div>

              <div>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 12 }}>
                  <h3 style={{ margin: 0 }}>Live Examination Slots</h3>
                  <button type="button" className="stu-pbtn sm ghost" onClick={() => setPage('slots')}>
                    View All Categories <ArrowRight size={13} />
                  </button>
                </div>
                {groupedSlots.live.length === 0 ? (
                  <div className="stu-pcard stu-portal-muted">
                    No live examination slots right now. Switch to <b>My Exam Slots → Draft / Scheduled</b> to preview upcoming labs, or open <b>ExamProctor Faculty Desktop</b> to create and launch one.
                  </div>
                ) : (
                  <div className="stu-pexam-grid">{groupedSlots.live.map(renderSlotCard)}</div>
                )}
              </div>
            </div>
          )}

          {/* -------------------- MY EXAM SLOTS (Live / Draft / Completed / All) -------------------- */}
          {page === 'slots' && (
            <div style={{ display: 'grid', gap: 16 }}>
              <div className="stu-tabs-bar">
                <div className="stu-tabs">
                  <button type="button" className={slotTab === 'live' ? 'on' : ''} onClick={() => setSlotTab('live')}>
                    <span className="stu-tab-dot" style={{ background: '#22c55e' }} />
                    Live Now <span className="stu-tab-cnt">{filteredSlots.live.length}</span>
                  </button>
                  <button type="button" className={slotTab === 'draft' ? 'on' : ''} onClick={() => setSlotTab('draft')}>
                    <span className="stu-tab-dot" style={{ background: '#3b82f6' }} />
                    Draft / Scheduled <span className="stu-tab-cnt">{filteredSlots.draft.length}</span>
                  </button>
                  <button type="button" className={slotTab === 'completed' ? 'on' : ''} onClick={() => setSlotTab('completed')}>
                    <span className="stu-tab-dot" style={{ background: '#94a3b8' }} />
                    Completed <span className="stu-tab-cnt">{filteredSlots.completed.length}</span>
                  </button>
                  <button type="button" className={slotTab === 'all' ? 'on' : ''} onClick={() => setSlotTab('all')}>
                    All <span className="stu-tab-cnt">{filteredSlots.all.length}</span>
                  </button>
                </div>

                <div className="stu-tabs-right">
                  <select
                    value={yearFilter}
                    onChange={(e) => setYearFilter(e.target.value)}
                    style={{ padding: '7px 11px', borderRadius: 9, border: '1px solid #cbd5e1', fontSize: '.83rem', background: portalDark ? '#0f172a' : '#fff', color: portalDark ? '#f8fafc' : '#0f172a' }}
                    aria-label="Filter by academic year"
                  >
                    {yearsList.map((y) => <option key={y} value={y}>{y === 'ALL' ? 'All Years' : y}</option>)}
                  </select>
                  <div className="stu-search-box">
                    <Search size={15} />
                    <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search title, Lab ID, subject or room…" />
                  </div>
                </div>
              </div>

              {activeSlotList.length === 0 ? (
                <div className="stu-pcard stu-portal-muted" style={{ textAlign: 'center', padding: 36 }}>
                  No examination slots match the selected filter.
                </div>
              ) : (
                <div className="stu-pexam-grid">{activeSlotList.map(renderSlotCard)}</div>
              )}
            </div>
          )}

          {/* -------------------- PROFILE & PASSWORD -------------------- */}
          {page === 'profile' && (
            <div className="stu-profile-grid">
              <div className="stu-pcard">
                <h3 style={{ marginTop: 0 }}>Faculty Profile</h3>
                <div style={{ display: 'flex', alignItems: 'center', gap: 16, marginBottom: 16, flexWrap: 'wrap' }}>
                  <FacultyAvatar user={user} size={64} />
                  <div style={{ minWidth: 0, flex: '1 1 200px', overflowWrap: 'anywhere' }}>
                    <div style={{ fontWeight: 800, fontSize: '1.05rem' }}>{user?.full_name}</div>
                    <div className="stu-portal-muted" style={{ fontSize: '.84rem', marginTop: 2 }}>
                      {(user?.role || 'FACULTY').replace('_', ' ')} · {user?.email}
                    </div>
                    <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
                      <input ref={picInputRef} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={handlePhotoSelected} />
                      <button type="button" className="stu-pbtn sm primary" disabled={picBusy} onClick={() => picInputRef.current?.click()}>
                        <Camera size={14} /> {picBusy ? 'Saving…' : user?.profile_pic_b64 ? 'Change Photo' : 'Upload Photo'}
                      </button>
                      {user?.profile_pic_b64 && (
                        <button type="button" className="stu-pbtn sm ghost" disabled={picBusy} onClick={handleRemovePhoto}>
                          Remove
                        </button>
                      )}
                    </div>
                  </div>
                </div>
                {profileFeedback.text && (
                  <div className={`stu-portal-alert ${profileFeedback.type === 'success' ? 'ok' : 'err'}`} style={{ marginBottom: 12 }}>
                    <CheckCircle size={16} /><span>{profileFeedback.text}</span>
                  </div>
                )}
                <form onSubmit={handleSaveProfile}>
                  <div className="f-prefix-name-grid">
                    <label className="stu-portal-field">
                      <span>Prefix</span>
                      <select
                        value={prefix}
                        onChange={(e) => setPrefix(e.target.value)}
                        style={{ width: '100%', border: `1px solid ${portalDark ? '#334155' : '#d5dce6'}`, borderRadius: 9, padding: '10px 10px', fontSize: '.88rem', background: portalDark ? '#0f172a' : '#fff', color: portalDark ? '#f8fafc' : '#0f172a' }}
                      >
                        {PREFIX_OPTIONS.map((p) => <option key={p || 'none'} value={p}>{p || 'None'}</option>)}
                      </select>
                    </label>
                    <label className="stu-portal-field">
                      <span>Full Name</span>
                      <div className="stu-portal-input-icon">
                        <User size={15} />
                        <input
                          value={profileForm.full_name}
                          onChange={(e) => setProfileForm((f) => ({ ...f, full_name: e.target.value }))}
                          required
                        />
                      </div>
                    </label>
                  </div>

                  {isSuperAdmin ? (
                    <>
                      <label className="stu-portal-field">
                        <span>Designation (Super Admin)</span>
                        <select
                          value={profileForm.designation}
                          onChange={(e) => setProfileForm((f) => ({ ...f, designation: e.target.value }))}
                          style={{ width: '100%', border: `1px solid ${portalDark ? '#334155' : '#d5dce6'}`, borderRadius: 9, padding: '10px 12px', fontSize: '.88rem', background: portalDark ? '#0f172a' : '#fff', color: portalDark ? '#f8fafc' : '#0f172a' }}
                        >
                          {!designations.includes(profileForm.designation) && profileForm.designation && (
                            <option value={profileForm.designation}>{profileForm.designation}</option>
                          )}
                          {designations.map((d) => <option key={d} value={d}>{d}</option>)}
                        </select>
                      </label>
                      <label className="stu-portal-field">
                        <span>Department (Super Admin)</span>
                        <select
                          value={profileForm.department}
                          onChange={(e) => setProfileForm((f) => ({ ...f, department: e.target.value }))}
                          style={{ width: '100%', border: `1px solid ${portalDark ? '#334155' : '#d5dce6'}`, borderRadius: 9, padding: '10px 12px', fontSize: '.88rem', background: portalDark ? '#0f172a' : '#fff', color: portalDark ? '#f8fafc' : '#0f172a' }}
                        >
                          {!departments.includes(profileForm.department) && profileForm.department && (
                            <option value={profileForm.department}>{profileForm.department}</option>
                          )}
                          {departments.map((d) => <option key={d} value={d}>{d}</option>)}
                        </select>
                      </label>
                    </>
                  ) : (
                    <div className="stu-detail-cards" style={{ marginBottom: 14 }}>
                      <div><span>Designation (Admin Managed)</span><b>{user?.designation || 'Faculty'}</b></div>
                      <div><span>Department (Admin Managed)</span><b>{user?.department || '—'}</b></div>
                    </div>
                  )}

                  <button type="submit" className="stu-pbtn primary" disabled={profileBusy}>
                    {profileBusy ? 'Saving…' : 'Save Faculty Profile'}
                  </button>
                </form>
              </div>

              <div className="stu-pcard">
                <h3 style={{ marginTop: 0 }}>Change Account Password</h3>
                <p className="stu-portal-muted" style={{ fontSize: '.84rem', marginTop: 0, marginBottom: 14 }}>
                  Minimum 8 characters with uppercase, lowercase, and a digit or symbol. Changing your password invalidates active sessions and signs you out cleanly.
                </p>
                {pwFeedback.text && (
                  <div className={`stu-portal-alert ${pwFeedback.type === 'success' ? 'ok' : 'err'}`} style={{ marginBottom: 12 }}>
                    <CheckCircle size={16} /><span>{pwFeedback.text}</span>
                  </div>
                )}
                <form onSubmit={handlePasswordChange}>
                  {[
                    { key: 'current', label: 'Current Password', autoComplete: 'current-password' },
                    { key: 'next', label: 'New Password', autoComplete: 'new-password', minLength: 8 },
                    { key: 'confirm', label: 'Confirm New Password', autoComplete: 'new-password', minLength: 8 },
                  ].map(({ key, label, autoComplete, minLength }) => {
                    const shown = !!pwVis[key];
                    return (
                      <label key={key} className="stu-portal-field">
                        <span>{label}</span>
                        <div className="stu-portal-input-icon">
                          <KeyRound size={15} />
                          <input
                            type={shown ? 'text' : 'password'}
                            value={pwForm[key]}
                            onChange={(e) => setPwForm((f) => ({ ...f, [key]: e.target.value }))}
                            required
                            minLength={minLength}
                            autoComplete={autoComplete}
                          />
                          <button
                            type="button"
                            onClick={() => setPwVis((v) => ({ ...v, [key]: !v[key] }))}
                            className="stu-portal-pw-toggle"
                            title={shown ? 'Hide password' : 'Show password'}
                            aria-label={shown ? `Hide ${label.toLowerCase()}` : `Show ${label.toLowerCase()}`}
                          >
                            {shown ? <EyeOff size={15} /> : <Eye size={15} />}
                          </button>
                        </div>
                      </label>
                    );
                  })}
                  <button type="submit" className="stu-pbtn primary" disabled={pwBusy}>
                    {pwBusy ? 'Updating Password…' : 'Update Faculty Password'}
                  </button>
                </form>
              </div>
            </div>
          )}
        </div>
      </main>

      {/* -------------------- READ-ONLY SLOT SUMMARY MODAL -------------------- */}
      {detailSlot && (
        <div className="stu-pmodal-bg" role="dialog" aria-modal="true" {...backdropDismissHandlers(() => setDetailSlot(null))}>
          <div className="stu-pcard" style={{ width: '100%', maxWidth: 580, padding: 24 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
              <h3 style={{ margin: 0 }}>{detailSlot.exam_title}</h3>
              <button type="button" className="stu-icon-btn" onClick={() => setDetailSlot(null)}><X size={18} /></button>
            </div>
            <p className="stu-portal-muted" style={{ marginTop: 0 }}>
              {detailSlot.subject_code ? `${detailSlot.subject_code} · ` : ''}{detailSlot.subject_name || detailSlot.exam_lab_id}
            </p>
            <div className="stu-detail-cards">
              <div><span>Lab ID</span><b className="mono">{detailSlot.exam_lab_id}</b></div>
              <div><span>Status</span><b>{detailSlot.status}</b></div>
              <div><span>Duration</span><b>{detailSlot.duration_mins || 60} mins</b></div>
              <div><span>Faculty in Charge</span><b>{detailSlot.faculty_in_charge || user?.full_name}</b></div>
              <div><span>Target Cohort</span><b>{detailSlot.target_year || 'All'}{detailSlot.department ? ` · ${detailSlot.department}` : ''}</b></div>
              <div><span>Candidates</span><b>{detailSlot.total_candidates ?? 0} enrolled · {detailSlot.submitted_candidates ?? 0} submitted</b></div>
            </div>
            {detailSlot.instructions && (
              <div className="stu-inst-box" style={{ marginTop: 12 }}>
                <b>Candidate Instructions</b>
                <p style={{ margin: '6px 0 0', whiteSpace: 'pre-wrap' }}>{detailSlot.instructions}</p>
              </div>
            )}
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 18 }}>
              <button type="button" className="stu-pbtn ghost" onClick={() => setDetailSlot(null)}>Close</button>
              <button
                type="button"
                className="stu-pbtn primary"
                onClick={() => { setDetailSlot(null); setPage('download'); }}
              >
                <Monitor size={14} /> Open Desktop App to Manage
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
