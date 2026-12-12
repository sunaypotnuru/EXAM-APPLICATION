import React, { useEffect, useState } from 'react';
import { AlertCircle, Lock, Mail, ArrowRight, Eye, EyeOff, Menu, RefreshCw, Wifi, WifiOff } from 'lucide-react';
import ExamLogo from '../Common/ExamLogo';
import ErrorBoundary from '../Common/ErrorBoundary';
import { useBranding } from '../../hooks/useBranding';
import Sidebar from './Sidebar';
import DashboardPage from './pages/DashboardPage';
import SlotsPage from './pages/SlotsPage';
import SlotDetailPage from './pages/SlotDetailPage';
import AnomaliesPage from './pages/AnomaliesPage';
import StudentsPage from './pages/StudentsPage';
import AuditPage from './pages/AuditPage';
import SettingsPage from './pages/SettingsPage';
import { ToastProvider } from './ToastContext';
import { useToast } from './facultyUtils';
import FacultyBrowserPortal from './FacultyBrowserPortal';
import useFacultySocket, { LiveContext, useLiveEvent } from '../../hooks/useFacultySocket';
import { facultyApi, detectNativeRuntime, syncDesktopChrome, tokens } from '../../services/api';
import '../../styles/faculty.css';

/** Hash router: #/dashboard, #/slots, #/slots/<id>/<tab>, #/anomalies, #/students, #/subjects, #/audit, #/settings/<section> */
function useHashRoute() {
  const parse = () => {
    try {
      return (window.location.hash.replace(/^#\/?/, '') || 'slots').split('/').map((p) => {
        try {
          return decodeURIComponent(p);
        } catch {
          return p;
        }
      });
    } catch {
      return ['slots'];
    }
  };
  const [route, setRoute] = useState(parse);
  useEffect(() => {
    const on = () => setRoute(parse());
    window.addEventListener('hashchange', on);
    return () => window.removeEventListener('hashchange', on);
  }, []);
  const go = (...parts) => { window.location.hash = `#/${parts.filter((p) => p !== undefined && p !== null && p !== '').map(encodeURIComponent).join('/')}`; };
  return [route, go];
}

function FacultyLogin({ onLogin }) {
  const { branding } = useBranding() || {};
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    syncDesktopChrome({
      theme: 'light',
      bg: '#172554',
      bgCss: 'qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #172554, stop:0.20 #1e3a8a, stop:0.38 #2563eb, stop:0.49 #60a5fa, stop:0.56 #dbeafe, stop:0.70 #f8fafc, stop:1 #ffffff)',
      border: '#1e3a8a',
      text: '#f8fafc',
      muted: '#cbd5e1',
      iconColor: '#334155',
      badgeBg: 'rgba(255, 255, 255, 0.16)',
      badgeText: '#e0f2fe',
      badgeBorder: 'rgba(255, 255, 255, 0.30)',
      hoverBg: 'rgba(15, 23, 42, 0.08)',
      title: branding?.short_name ? `${branding.short_name} · ExamProctor Faculty` : 'ExamProctor Faculty',
      subtitle: 'Faculty Sign In',
      online: true,
    });
  }, [branding?.short_name]);
  const submit = async (e) => {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      const res = await facultyApi.login(email, password);
      tokens.setFaculty(res.token, true);
      onLogin(res.faculty);
    } catch (ex) {
      setError(ex.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="f-login">
      <div className="f-login-art">
        <ExamLogo size={56} showText isLight={false} />
        <h1>{branding?.institution_name ? `${branding.institution_name}` : 'Faculty Command Center'}</h1>
        <p>{branding?.institution_name ? 'Faculty Command Center — Create and run laboratory examinations, monitor every workstation live, and review sealed answer scripts.' : 'Create and run laboratory examinations, monitor every workstation live, and review sealed answer scripts.'}</p>
        <ul>
          <li>Real-time anomaly radar for every exam slot</li>
          <li>Server-controlled timers, viva pause and remote lock</li>
          <li>13 languages incl. MySQL & PostgreSQL SQL labs</li>
          <li>HMAC-sealed evidence, auto-grading & similarity checks</li>
        </ul>
      </div>
      <form className="f-login-card" onSubmit={submit}>
        <h2>Sign in</h2>
        <p className="f-muted">{branding?.institution_name ? `${branding.institution_name} — Official Examination Portal` : 'Official Examination Portal'}</p>
        {error && <div className="f-alert"><AlertCircle size={16} /> {error}</div>}
        <label className="f-field"><span>Faculty email</span>
          <div className="f-input-icon"><Mail size={15} /><input type="email" autoComplete="email" required autoFocus value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@institution.edu" /></div>
        </label>
        <label className="f-field"><span>Password</span>
          <div className="f-input-icon">
            <Lock size={15} />
            <input
              type={showPassword ? 'text' : 'password'}
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••"
            />
            <button
              type="button"
              onClick={() => setShowPassword((v) => !v)}
              className="f-pw-toggle"
              title={showPassword ? 'Hide password' : 'Show password'}
              aria-label={showPassword ? 'Hide password' : 'Show password'}
            >
              {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
          </div>
        </label>
        <button className="f-btn f-btn-primary f-btn-block" disabled={busy}>{busy ? 'Signing in…' : <>Sign in <ArrowRight size={16} /></>}</button>
        <p className="f-muted" style={{ fontSize: '.75rem', marginTop: 14 }}>Access is restricted to authorised faculty. Every action is recorded in the audit log.</p>
      </form>
    </div>
  );
}

let _facultyAudioCtx = null;
let _facultyAudioUnlocked = false;

function getFacultyAudioCtx() {
  if (typeof window === 'undefined') return null;
  // Strictly prevent instantiating AudioContext before a user gesture to eliminate Chrome autoplay warnings
  if (!_facultyAudioUnlocked) return null;
  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  if (!AudioContextClass) return null;
  if (!_facultyAudioCtx) {
    try {
      _facultyAudioCtx = new AudioContextClass();
    } catch {
      return null;
    }
  }
  return _facultyAudioCtx;
}

if (typeof window !== 'undefined') {
  const unlockFacultyAudio = () => {
    _facultyAudioUnlocked = true;
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (AudioContextClass && !_facultyAudioCtx) {
      try {
        _facultyAudioCtx = new AudioContextClass();
      } catch {
        /* ignore */
      }
    }
    if (_facultyAudioCtx && _facultyAudioCtx.state === 'suspended') {
      _facultyAudioCtx.resume().catch(() => {});
    }
    window.removeEventListener('keydown', unlockFacultyAudio);
    window.removeEventListener('click', unlockFacultyAudio);
  };
  window.addEventListener('keydown', unlockFacultyAudio, { passive: true });
  window.addEventListener('click', unlockFacultyAudio, { passive: true });
}

function playFacultyAnomalyBeep(severity) {
  let sound = true;
  try { sound = localStorage.getItem('uai_alert_sound') !== 'off'; } catch { /* ignore */ }
  if (!sound) return;
  const ctx = getFacultyAudioCtx();
  if (!ctx || ctx.state !== 'running') return;
  try {
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.type = 'sine';
    o.frequency.setValueAtTime(severity === 'CRITICAL' ? 880 : severity === 'HIGH' ? 760 : 640, ctx.currentTime);
    g.gain.setValueAtTime(0.07, ctx.currentTime);
    g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.15);
    o.connect(g);
    g.connect(ctx.destination);
    o.start();
    o.stop(ctx.currentTime + 0.15);
  } catch {
    /* ignore audio device error */
  }
}

function ShellSync({ user, setUser }) {
  const { setBrandingState, reloadBranding } = useBranding() || {};
  useLiveEvent((m) => {
    if (
      m.event === 'faculty_profile_changed'
      && user?.email
      && (!m.email || String(m.email).toLowerCase() === String(user.email).toLowerCase())
    ) {
      facultyApi.me().then((me) => {
        if (me && setUser) setUser((prev) => ({ ...(prev || {}), ...me }));
      }).catch(() => {});
    } else if (m.event === 'branding_updated') {
      if (m.branding && setBrandingState) setBrandingState(m.branding);
      else if (reloadBranding) reloadBranding();
    }
  }, [user?.email, setUser, setBrandingState, reloadBranding]);
  return null;
}

function LiveAlerts() {
  const toast = useToast();
  useLiveEvent((m) => {
    if (m.event === 'export_ready') {
      toast('Full archive export is ready for download.', 'success', 8000);
      return;
    }
    if (m.event === 'export_error') {
      toast(`Export failed: ${m.error}`, 'error', 8000);
      return;
    }
    if (m.event !== 'telemetry' || !m.telemetry) return;
    const t = m.telemetry;
    if (['MEDIUM', 'HIGH', 'CRITICAL'].includes(t.severity)) {
      toast(`${t.severity}: ${t.roll_number} ${t.student_name ? `(${t.student_name}) ` : ''}— ${t.details?.label || t.event_type}`, t.severity === 'CRITICAL' ? 'error' : t.severity === 'HIGH' ? 'warn' : 'info', 6000);
      playFacultyAnomalyBeep(t.severity);
    }
  });
  return null;
}

function Shell({ user, setUser, onLogout }) {
  const [route, go] = useHashRoute();
  const live = useFacultySocket(true);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [page, ...rest] = route;

  useEffect(() => {
    if (!sidebarOpen) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape' && !document.querySelector('.f-modal-bg, .f-drawer-bg')) {
        setSidebarOpen(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [sidebarOpen]);

  // Faculty command center is permanently in Daylight White mode
  useEffect(() => {
    if (typeof document !== 'undefined') {
      document.body.classList.remove('theme-dark', 'theme-contrast');
      document.body.classList.add('theme-light');
      document.documentElement.setAttribute('data-theme', 'light');
    }
  }, []);

  useEffect(() => {
    syncDesktopChrome({
      theme: 'light',
      bg: '#ffffff',
      bgCss: '',
      border: '#e2e8f0',
      text: '#0f172a',
      muted: '#64748b',
      iconColor: '#64748b',
      badgeBg: 'rgba(37, 99, 235, 0.08)',
      badgeText: '#1d4ed8',
      badgeBorder: 'rgba(37, 99, 235, 0.22)',
      hoverBg: 'rgba(15, 23, 42, 0.07)',
      subtitle: user?.role === 'INVIGILATOR' ? 'Invigilator Portal' : user?.role === 'DEAN' ? 'Dean Oversight Portal' : user?.role === 'EXAM_DEPT' ? 'Exam Department Portal' : 'Command Center',
      online: !!live.connected,
      statusText: live.connected ? 'Live Feed' : 'Reconnecting',
    });
  }, [live.connected, user?.role]);

  const isInvigilator = user?.role === 'INVIGILATOR';
  const isSuperAdmin = user?.role === 'SUPER_ADMIN';

  let content;
  if (page === 'dashboard') {
    content = isInvigilator ? <SlotsPage go={go} user={user} /> : <DashboardPage go={go} user={user} />;
  } else if (page === 'slots' && rest[0]) {
    content = <SlotDetailPage key={rest[0]} slotId={rest[0]} tab={rest[1] || 'monitor'} focusRoll={rest[2]} go={go} user={user} />;
  } else if (page === 'slots') {
    content = <SlotsPage go={go} user={user} />;
  } else if (page === 'anomalies') {
    content = isInvigilator ? <SlotsPage go={go} user={user} /> : <AnomaliesPage go={go} />;
  } else if (page === 'students') {
    content = isInvigilator ? <SlotsPage go={go} user={user} /> : <StudentsPage user={user} />;
  } else if (page === 'subjects') {
    content = isSuperAdmin
      ? <SettingsPage section="subjects" go={go} user={user} setUser={setUser} onLogout={onLogout} />
      : (isInvigilator ? <SlotsPage go={go} user={user} /> : <DashboardPage go={go} user={user} />);
  } else if (page === 'audit') {
    content = isSuperAdmin ? <AuditPage /> : (isInvigilator ? <SlotsPage go={go} user={user} /> : <DashboardPage go={go} user={user} />);
  } else if (page === 'settings') {
    const rawSec = rest[0] || 'profile';
    const mappedSec = ['academic_years', 'departments'].includes(rawSec) ? 'academic_structure' : rawSec;
    content = <SettingsPage section={mappedSec} go={go} user={user} setUser={setUser} onLogout={onLogout} />;
  } else {
    content = <SlotsPage go={go} user={user} />;
  }

  return (
    <LiveContext.Provider value={live}>
      <LiveAlerts />
      <ShellSync user={user} setUser={setUser} />
      <div className="f-shell">
        <div
          className={`f-sidebar-backdrop${sidebarOpen ? ' open' : ''}`}
          onClick={() => setSidebarOpen(false)}
          aria-hidden="true"
        />
        <Sidebar
          page={page}
          go={go}
          user={user}
          connected={live.connected}
          onLogout={onLogout}
          mobileOpen={sidebarOpen}
          onCloseMobile={() => setSidebarOpen(false)}
        />
        <main className="f-main">
          <div className="f-topbar">
            <div className="f-topbar-left">
              <button
                type="button"
                className="f-menu-btn"
                onClick={() => setSidebarOpen((v) => !v)}
                aria-label="Toggle navigation menu"
              >
                <Menu size={16} /> Menu
              </button>
              <span className="f-sub" style={{ fontWeight: 700, color: '#475569' }}>
                {user?.role === 'INVIGILATOR' ? 'Invigilator Portal' : user?.role === 'DEAN' ? 'Dean Office' : user?.role === 'EXAM_DEPT' ? 'Exam Department' : 'Faculty Command Center'}
              </span>
            </div>
            <div className="f-topbar-right">
              <span className={`f-conn-pill ${live.connected ? 'on' : ''}`}>
                {live.connected ? <Wifi size={13} /> : <WifiOff size={13} />}
                {live.connected ? 'Connected' : 'Reconnecting'}
              </span>
              <button
                type="button"
                className="f-btn sm f-btn-ghost"
                onClick={() => {
                  try {
                    if (window.ExamProctorShell?.reload) window.ExamProctorShell.reload();
                    else window.location.reload();
                  } catch {
                    window.location.reload();
                  }
                }}
                title="Refresh view"
              >
                <RefreshCw size={13} /> Refresh
              </button>
            </div>
          </div>
          <div className="f-main-scroll">
            <ErrorBoundary>{content}</ErrorBoundary>
          </div>
        </main>
      </div>
    </LiveContext.Provider>
  );
}

// Keep symbol alias for automated runtime-gate verification
const FacultyDownloadGate = FacultyBrowserPortal;

export default function FacultyView() {
  const [user, setUser] = useState(null);
  const [checking, setChecking] = useState(!!tokens.faculty());
  const [bootError, setBootError] = useState('');
  const { isFacultyNative } = detectNativeRuntime();

  const runSessionCheck = () => {
    let alive = true;
    facultyApi.me()
      .then((u) => {
        if (!alive) return;
        setUser(u);
        setBootError('');
      })
      .catch((err) => {
        if (!alive) return;
        if (err?.status === 401) {
          tokens.setFaculty(null);
          setUser(null);
          window.location.hash = '';
        } else {
          setBootError(err?.message || 'Unable to verify session with the exam server.');
        }
      })
      .finally(() => {
        if (alive) setChecking(false);
      });
    return () => { alive = false; };
  };

  const verifySession = () => {
    if (!tokens.faculty()) {
      setChecking(false);
      setBootError('');
      return;
    }
    setChecking(true);
    setBootError('');
    runSessionCheck();
  };

  useEffect(() => {
    if (checking) {
      syncDesktopChrome({
        theme: 'light',
        bg: '#ffffff',
        bgCss: '',
        border: '#e2e8f0',
        text: '#0f172a',
        muted: '#64748b',
        iconColor: '#64748b',
        subtitle: 'Connecting',
        online: typeof navigator !== 'undefined' ? navigator.onLine !== false : true,
      });
    }
  }, [checking]);

  useEffect(() => {
    if (!tokens.faculty()) return undefined;
    return runSessionCheck();
  }, []);

  useEffect(() => {
    const on = () => {
      tokens.setFaculty(null);
      setUser(null);
      setBootError('');
      window.location.hash = '';
    };
    window.addEventListener('uai:faculty-unauthorized', on);
    return () => window.removeEventListener('uai:faculty-unauthorized', on);
  }, []);

  const logout = () => {
    const tok = tokens.faculty();
    if (tok) {
      facultyApi.logout().catch(() => {
        /* local session cleared immediately */
      });
    }
    tokens.setFaculty(null);
    setUser(null);
    setBootError('');
    window.location.hash = '';
  };

  return (
    <ToastProvider>
      <div className="faculty-root">
        {checking ? <div className="f-center"><div className="spinner" /></div>
          : bootError && !user ? (
            <div className="f-center" style={{ padding: 24 }}>
              <div className="f-card" style={{ maxWidth: 420, padding: 28, textAlign: 'center' }}>
                <AlertCircle size={32} color="#ef4444" style={{ marginBottom: 10 }} />
                <h3 style={{ margin: '0 0 8px' }}>Server Connection Issue</h3>
                <p className="f-muted" style={{ margin: '0 0 18px', fontSize: '.88rem' }}>{bootError}</p>
                <div style={{ display: 'flex', gap: 10, justifyContent: 'center' }}>
                  <button type="button" className="f-btn f-btn-primary" onClick={verifySession}>Retry</button>
                  <button type="button" className="f-btn" onClick={logout}>Sign Out</button>
                </div>
              </div>
            </div>
          )
          : !user ? <FacultyLogin onLogin={(u) => { setBootError(''); setUser(u); if (!window.location.hash || u?.role === 'INVIGILATOR') window.location.hash = '#/slots'; }} />
            : !isFacultyNative ? <FacultyDownloadGate user={user} setUser={setUser} onLogout={logout} />
              : <Shell user={user} setUser={setUser} onLogout={logout} />}
      </div>
    </ToastProvider>
  );
}
