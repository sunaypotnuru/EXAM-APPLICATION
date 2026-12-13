import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle, ArrowRight, Award, Calendar, Camera, CheckCircle, Clock,
  Download, Eye, EyeOff, FileText, Key, LayoutDashboard, Lock, LogOut,
  Moon, Play, RefreshCw, Search, Shield, ShieldCheck, Sun, User, Wifi, WifiOff, X,
} from 'lucide-react';
import ExamLogo from '../Common/ExamLogo';
import { useBranding } from '../../hooks/useBranding';
import { detectNativeRuntime, detectPlatform, studentApi, syncDesktopChrome, tokens } from '../../services/api';
import { backdropDismissHandlers } from '../../utils/backdropDismiss';
import { checkDesktopPermissions, PERMISSION_LABELS, requestDesktopPermissions, warmMediaStreams } from '../../utils/permissionPreflight';
import { compressImageToDataUrl } from '../../utils/imageUpload';

function fmtWhen(iso) {
  if (!iso) return 'TBA / Live Slot';
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return String(iso);
  }
}

async function probeHealthCheck() {
  const start = Date.now();
  const resp = await fetch('/api/health', { cache: 'no-store' });
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  return Math.max(1, Date.now() - start);
}

function AvatarBadge({ student, size = 38 }) {
  const initials = ((student?.full_name || student?.roll_number || 'S')
    .split(/\s+/)
    .slice(0, 2)
    .map((x) => x[0])
    .join('') || 'S').toUpperCase();
  if (student?.profile_pic_b64) {
    return (
      <img
        src={student.profile_pic_b64}
        alt={student?.full_name || 'Student'}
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
        background: 'linear-gradient(135deg, #2563eb, #0284c7)',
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

export default function StudentPortalDashboard() {
  const { branding } = useBranding();
  const rawPlatform = detectPlatform();
  const os = rawPlatform === 'macos' ? 'macos' : rawPlatform === 'linux' ? 'linux' : 'windows';
  const { isStudentNative } = detectNativeRuntime();

  const [identifier, setIdentifier] = useState('');
  const [password, setPassword] = useState('');
  const [showPw, setShowPw] = useState(false);
  const [student, setStudent] = useState(null);
  const [exams, setExams] = useState({ live: [], upcoming: [], completed: [] });
  const [loading, setLoading] = useState(false);
  const [booting, setBooting] = useState(!!tokens.portal());
  const [error, setError] = useState('');

  const [portalPage, setPortalPage] = useState(isStudentNative ? 'overview' : 'download');
  const [examTab, setExamTab] = useState('live');
  const [portalDark, setPortalDark] = useState(() => {
    try { return localStorage.getItem('uai_portal_theme') === 'dark'; } catch { return false; }
  });

  const [search, setSearch] = useState('');
  const [detailSlot, setDetailSlot] = useState(null);
  const [transcriptModal, setTranscriptModal] = useState(null);
  const [transcriptBusy, setTranscriptBusy] = useState(false);
  const [launchModal, setLaunchModal] = useState(null);
  const [entryPw, setEntryPw] = useState('');
  const [showEntryPw, setShowEntryPw] = useState(false);
  const [launchBusy, setLaunchBusy] = useState(false);
  const [launchError, setLaunchError] = useState('');
  const [launchNotice, setLaunchNotice] = useState('');

  const [sysCheck, setSysCheck] = useState({ status: 'idle', detail: '' });
  const [permState, setPermState] = useState(null);
  const [permBusy, setPermBusy] = useState(false);
  const [launchPerms, setLaunchPerms] = useState(null);
  const [pwForm, setPwForm] = useState({ current: '', next: '', confirm: '' });
  const [pwVis, setPwVis] = useState({ current: false, next: false, confirm: false });
  const [pwBusy, setPwBusy] = useState(false);
  const [pwFeedback, setPwFeedback] = useState({ type: '', text: '' });
  const [picBusy, setPicBusy] = useState(false);
  const [picFeedback, setPicFeedback] = useState({ type: '', text: '' });
  const [isOnline, setIsOnline] = useState(() => (typeof navigator === 'undefined' ? true : navigator.onLine !== false));
  const fileInputRef = useRef(null);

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

  const signedIn = !!(student || tokens.portal());

  useEffect(() => {
    const isDark = signedIn ? portalDark : false;
    if (!signedIn) {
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
        title: branding?.short_name ? `${branding.short_name} · ExamProctor` : 'ExamProctor',
        subtitle: 'Student Portal',
        online: typeof navigator !== 'undefined' ? navigator.onLine !== false : true,
        lockControls: false,
      });
      return;
    }
    syncDesktopChrome({
      theme: isDark ? 'dark' : 'light',
      bg: isDark ? '#0f172a' : '#f8fafc',
      bgCss: '',
      border: isDark ? '#334155' : '#e2e8f0',
      text: isDark ? '#f1f5f9' : '#0f172a',
      muted: isDark ? '#94a3b8' : '#64748b',
      iconColor: isDark ? '#94a3b8' : '#64748b',
      badgeBg: isDark ? 'rgba(56, 189, 248, 0.14)' : 'rgba(37, 99, 235, 0.08)',
      badgeText: isDark ? '#38bdf8' : '#1d4ed8',
      badgeBorder: isDark ? 'rgba(56, 189, 248, 0.28)' : 'rgba(37, 99, 235, 0.22)',
      hoverBg: isDark ? 'rgba(248, 250, 252, 0.10)' : 'rgba(15, 23, 42, 0.07)',
      title: branding?.short_name ? `${branding.short_name} · ExamProctor` : 'ExamProctor',
      subtitle: student?.roll_number ? `Student Portal · ${student.roll_number}` : 'Student Portal',
      online: typeof navigator !== 'undefined' ? navigator.onLine !== false : true,
      lockControls: Boolean(launchModal || launchBusy),
    });
  }, [portalDark, student, signedIn, branding?.short_name, launchModal, launchBusy]);

  useEffect(() => {
    const onPortalUnauth = (e) => {
      const lower = String(e?.detail || '').toLowerCase();
      if (lower.includes('entry password') || lower.includes('current password')) {
        return;
      }
      tokens.setPortal(null);
      setStudent(null);
      setError('');
      setDetailSlot(null);
      setLaunchModal(null);
      setEntryPw('');
      setShowEntryPw(false);
      setLaunchError('');
      setLaunchNotice('');
      setLaunchBusy(false);
    };
    window.addEventListener('uai:portal-unauthorized', onPortalUnauth);
    return () => window.removeEventListener('uai:portal-unauthorized', onPortalUnauth);
  }, []);

  useEffect(() => {
    if (!detailSlot && !launchModal && !transcriptModal) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') {
        setDetailSlot(null);
        setTranscriptModal(null);
        if (!launchBusy) setLaunchModal(null);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [detailSlot, launchModal, transcriptModal, launchBusy]);

  const loadExams = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const data = await studentApi.portalExams();
      if (data?.student) {
        setStudent((prev) => ({ ...(prev || {}), ...data.student }));
      }
      setExams({
        live: Array.isArray(data?.live) ? data.live : [],
        upcoming: Array.isArray(data?.upcoming) ? data.upcoming : [],
        completed: Array.isArray(data?.completed) ? data.completed : [],
      });
    } catch (err) {
      if (err?.status === 401) {
        tokens.setPortal(null);
        setStudent(null);
      } else {
        setError(err?.message || 'Unable to load enrolled examinations.');
      }
    } finally {
      setLoading(false);
      setBooting(false);
    }
  }, []);

  useEffect(() => {
    if (!tokens.portal()) return undefined;
    let alive = true;
    studentApi.portalExams()
      .then((data) => {
        if (!alive) return;
        if (data?.student) {
          setStudent((prev) => ({ ...(prev || {}), ...data.student }));
        }
        setExams({
          live: Array.isArray(data?.live) ? data.live : [],
          upcoming: Array.isArray(data?.upcoming) ? data.upcoming : [],
          completed: Array.isArray(data?.completed) ? data.completed : [],
        });
      })
      .catch((err) => {
        if (!alive) return;
        if (err?.status === 401) {
          tokens.setPortal(null);
          setStudent(null);
        } else {
          setError(err?.message || 'Unable to load enrolled examinations.');
        }
      })
      .finally(() => {
        if (alive) setBooting(false);
      });
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    if (!signedIn) return undefined;
    let alive = true;
    const silentSync = () => {
      if (!alive || !tokens.portal()) return;
      studentApi.portalExams()
        .then((data) => {
          if (!alive) return;
          if (data?.student) {
            setStudent((prev) => ({ ...(prev || {}), ...data.student }));
          }
          const completed = Array.isArray(data?.completed) ? data.completed : [];
          setExams({
            live: Array.isArray(data?.live) ? data.live : [],
            upcoming: Array.isArray(data?.upcoming) ? data.upcoming : [],
            completed,
          });
          setTranscriptModal((prev) => {
            if (!prev) return null;
            const sid = prev.examination?.slot_id;
            const match = completed.find((x) => x.slot_id === sid);
            if (!match || !(match.transcript_published || match.results_published)) return null;
            return prev;
          });
        })
        .catch(() => {});
    };
    const onFocusOrVis = () => {
      if (typeof document === 'undefined' || document.visibilityState === 'visible') {
        silentSync();
      }
    };
    const iv = setInterval(silentSync, 20000);
    window.addEventListener('focus', onFocusOrVis);
    document.addEventListener('visibilitychange', onFocusOrVis);
    return () => {
      alive = false;
      clearInterval(iv);
      window.removeEventListener('focus', onFocusOrVis);
      document.removeEventListener('visibilitychange', onFocusOrVis);
    };
  }, [signedIn]);

  useEffect(() => {
    if (!signedIn || portalPage !== 'profile') return undefined;
    let active = true;
    studentApi.portalProfile()
      .then((prof) => {
        if (active && prof) {
          setStudent((prev) => ({ ...(prev || {}), ...prof }));
        }
      })
      .catch(() => {});
    return () => { active = false; };
  }, [signedIn, portalPage]);

  const handlePortalSignIn = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      const res = await studentApi.portalLogin({
        identifier: identifier.trim(),
        password: password.trim(),
      });
      tokens.setPortal(res.token);
      setStudent(res.student || { roll_number: identifier.trim().toUpperCase() });
      setPortalPage(isStudentNative ? 'overview' : 'download');
      await loadExams();
    } catch (err) {
      setError(err?.message || 'Sign-in failed.');
      setLoading(false);
    }
  };

  const handlePortalLogout = () => {
    tokens.setPortal(null);
    setStudent(null);
    setIdentifier('');
    setPassword('');
    setShowPw(false);
    setEntryPw('');
    setShowEntryPw(false);
    setLaunchNotice('');
    setLaunchError('');
    setLaunchBusy(false);
    setPwForm({ current: '', next: '', confirm: '' });
    setPwFeedback({ type: '', text: '' });
    setPwBusy(false);
    setPicFeedback({ type: '', text: '' });
    setPicBusy(false);
    setSysCheck({ status: 'idle', detail: '' });
    setExamTab('live');
    setLoading(false);
    setBooting(false);
    setError('');
    setExams({ live: [], upcoming: [], completed: [] });
    setDetailSlot(null);
    setLaunchModal(null);
    setSearch('');
  };

  const handleInstallerDownload = async (e, targetOs, arch = '') => {
    if (e && typeof e.preventDefault === 'function') e.preventDefault();
    setError('');
    setLaunchNotice('');
    try {
      const filename = await studentApi.downloadInstaller(targetOs, arch);
      setLaunchNotice(`Downloading ${filename}… If Chrome pauses over HTTP LAN, choose "Keep" in your Downloads bar.`);
    } catch (err) {
      setError(err?.message || 'Unable to start installer download.');
    }
  };

  const handleRestoreScriptDownload = async (e, targetOs) => {
    if (e && typeof e.preventDefault === 'function') e.preventDefault();
    setError('');
    setLaunchNotice('');
    try {
      const filename = await studentApi.downloadRestoreScript(targetOs);
      setLaunchNotice(
        targetOs === 'macos'
          ? `Downloaded ${filename}. Run "bash ~/Downloads/${filename}" in Terminal if your Mac needs emergency restoration.`
          : `Downloaded ${filename}. Double-click it if your Windows device needs emergency restoration.`
      );
    } catch (err) {
      setError(err?.message || 'Unable to download emergency restore script.');
    }
  };

  useEffect(() => {
    if (!isStudentNative || !student?.roll_number) return undefined;
    let cancelled = false;
    checkDesktopPermissions({ requireAgent: true, needCamera: true, needMic: false })
      .then((res) => { if (!cancelled) setPermState(res); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [isStudentNative, student?.roll_number]);

  const refreshSlotPermissions = async (slotObj) => {
    const res = await checkDesktopPermissions({
      requireAgent: slotObj?.require_agent !== false,
      needCamera: slotObj?.enable_camera_proctoring !== false,
      needMic: !!slotObj?.audio_proctoring,
    });
    setLaunchPerms(res);
    return res;
  };

  const handleGrantPermissions = async (kind = 'all', slotObj = null) => {
    setPermBusy(true);
    try {
      const targetSlot = slotObj || launchModal;
      const res = await requestDesktopPermissions({
        kind,
        requireAgent: targetSlot ? targetSlot.require_agent !== false : true,
        needCamera: targetSlot ? targetSlot.enable_camera_proctoring !== false : true,
        needMic: targetSlot ? !!targetSlot.audio_proctoring : true,
      });
      setPermState(res);
      if (launchModal) setLaunchPerms(res);
      return res;
    } finally {
      setPermBusy(false);
    }
  };

  const runSystemCheck = async () => {
    setSysCheck({ status: 'checking', detail: 'Checking server connectivity and device permissions…' });
    try {
      const ms = await probeHealthCheck();
      const perms = await checkDesktopPermissions({ requireAgent: true, needCamera: true, needMic: true });
      setPermState(perms);
      const camSummary = perms.media?.hasVideoInput ? perms.camera : 'no camera hardware (0-pt exempt)';
      setSysCheck({
        status: perms.requiredReady ? 'ok' : 'warn',
        detail: `Server reachable (${ms}ms) · OS: ${os.toUpperCase()} · ${isStudentNative ? 'ExamProctor Desktop Active' : 'Web Verification Browser'} · Camera: ${camSummary} · Permissions: ${perms.requiredReady ? 'All Required Granted' : `Needs ${perms.requiredMissing.map((k) => PERMISSION_LABELS[k] || k).join(', ')}`}`,
      });
    } catch (err) {
      setSysCheck({ status: 'warn', detail: `Connectivity check warning: ${err?.message || 'Server unreachable'}` });
    }
  };

  const handleLaunchLive = async (e) => {
    e.preventDefault();
    if (!launchModal || !isStudentNative) return;
    setError('');
    setLaunchError('');
    setLaunchNotice('');
    setLaunchBusy(true);
    try {
      const needCam = launchModal.enable_camera_proctoring !== false;
      const needMic = !!launchModal.audio_proctoring;
      const reqAgent = launchModal.require_agent !== false;
      let perms = await checkDesktopPermissions({ requireAgent: reqAgent, needCamera: needCam, needMic });
      if (!perms.requiredReady) {
        perms = await requestDesktopPermissions({
          kind: 'all',
          requireAgent: reqAgent,
          needCamera: needCam,
          needMic,
        });
        setPermState(perms);
        setLaunchPerms(perms);
        if (!perms.requiredReady) {
          const names = perms.requiredMissing.map((k) => PERMISSION_LABELS[k] || k).join(', ');
          setLaunchError(`Please grant required OS permissions before starting (${names}), then click Launch Secure Exam again.`);
          return;
        }
      }
      if ((needCam && perms.media?.hasVideoInput) || (needMic && perms.media?.hasAudioInput)) {
        const warm = await warmMediaStreams({
          video: needCam && perms.media?.hasVideoInput,
          audio: needMic && perms.media?.hasAudioInput,
        });
        if (!warm.ok) {
          setLaunchError(`Camera/Microphone permission required before locking screen: ${warm.error}`);
          return;
        }
      }
      const res = await studentApi.portalLaunchExam(launchModal.slot_id, entryPw.trim());
      if (typeof window !== 'undefined' && window.ExamProctorShell?.startExamSession) {
        setLaunchNotice('Locking workstation & transitioning into fullscreen exam mode…');
        await window.ExamProctorShell.startExamSession(res.ticket);
        setLaunchModal(null);
        setEntryPw('');
        setShowEntryPw(false);
        return;
      }
      setLaunchModal(null);
      setEntryPw('');
      setShowEntryPw(false);
      if (res?.launch_uri) {
        setLaunchNotice('Switching into fullscreen ExamProctor lockdown mode…');
        window.location.assign(res.launch_uri);
      }
    } catch (err) {
      setLaunchNotice('');
      setLaunchError(err?.message || 'Unable to launch examination.');
    } finally {
      setLaunchBusy(false);
    }
  };

  const handleChangePassword = async (e) => {
    e.preventDefault();
    setPwFeedback({ type: '', text: '' });
    if (pwForm.next.length < 6) {
      setPwFeedback({ type: 'error', text: 'New password must be at least 6 characters.' });
      return;
    }
    if (pwForm.next !== pwForm.confirm) {
      setPwFeedback({ type: 'error', text: 'New password and confirmation do not match.' });
      return;
    }
    setPwBusy(true);
    try {
      const res = await studentApi.portalChangePassword(pwForm.current, pwForm.next);
      if (res?.token) tokens.setPortal(res.token);
      setPwForm({ current: '', next: '', confirm: '' });
      setPwFeedback({
        type: 'success',
        text: 'Password updated cleanly across your account and upcoming exam enrollments.',
      });
    } catch (err) {
      setPwFeedback({ type: 'error', text: err?.message || 'Failed to update password.' });
    } finally {
      setPwBusy(false);
    }
  };

  const handleAvatarSelected = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setPicFeedback({ type: '', text: '' });
    setPicBusy(true);
    try {
      const b64 = await compressImageToDataUrl(file, 256);
      const updated = await studentApi.portalUpdateProfile(b64);
      setStudent((prev) => ({ ...(prev || {}), ...updated }));
      setPicFeedback({ type: 'success', text: 'Profile photo saved successfully.' });
    } catch (err) {
      setPicFeedback({ type: 'error', text: err?.message || 'Could not upload profile photo.' });
    } finally {
      setPicBusy(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const handleRemoveAvatar = async () => {
    setPicFeedback({ type: '', text: '' });
    setPicBusy(true);
    try {
      const updated = await studentApi.portalUpdateProfile('');
      setStudent((prev) => ({ ...(prev || {}), ...updated, profile_pic_b64: '' }));
      setPicFeedback({ type: 'success', text: 'Profile photo removed.' });
    } catch (err) {
      setPicFeedback({ type: 'error', text: err?.message || 'Failed removing photo.' });
    } finally {
      setPicBusy(false);
    }
  };

  const filteredExams = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return exams;
    const match = (item) =>
      `${item.exam_title || ''} ${item.subject_code || ''} ${item.subject_name || ''} ${item.exam_lab_id || ''}`
        .toLowerCase()
        .includes(q);
    return {
      live: exams.live.filter(match),
      upcoming: exams.upcoming.filter(match),
      completed: exams.completed.filter(match),
    };
  }, [exams, search]);

  if (booting) {
    return (
      <div className="stu-portal-login-wrap">
        <div className="stu-pcard" style={{ textAlign: 'center', padding: 36, maxWidth: 420, margin: 'auto' }}>
          <div className="spinner" style={{ width: 34, height: 34, margin: '0 auto 14px' }} />
          <div style={{ fontWeight: 750, fontSize: '1rem', marginBottom: 4 }}>Connecting to Examination Portal</div>
          <div className="stu-portal-muted" style={{ fontSize: '.85rem' }}>Verifying session and loading enrolled slots…</div>
        </div>
      </div>
    );
  }

  if (tokens.portal() && !student && error) {
    return (
      <div className="stu-portal-login-wrap">
        <div className="stu-pcard" style={{ textAlign: 'center', padding: 32, maxWidth: 440, margin: 'auto' }}>
          <AlertCircle size={34} color="#ef4444" style={{ marginBottom: 10 }} />
          <div style={{ fontWeight: 750, fontSize: '1.05rem', marginBottom: 6 }}>Unable to Connect to Student Portal</div>
          <div className="stu-portal-muted" style={{ fontSize: '.86rem', marginBottom: 18 }}>{error}</div>
          <div style={{ display: 'flex', gap: 10, justifyContent: 'center' }}>
            <button type="button" className="stu-pbtn primary" onClick={loadExams}>Retry</button>
            <button type="button" className="stu-pbtn" onClick={() => { tokens.setPortal(null); setStudent(null); setError(''); }}>Sign Out</button>
          </div>
        </div>
      </div>
    );
  }

  /* ======================= SPLIT AUTH SCREEN (Correlated with Faculty Portal) ======================= */
  if (!tokens.portal()) {
    return (
      <div className="stu-portal-split">
        <div className="stu-portal-art">
          <ExamLogo size={48} showText isLight={false} />
          <h1>{(branding?.short_name || 'ExamProctor')} Student Portal</h1>
          <p>
            {isStudentNative
              ? 'Official ExamProctor Desktop Runtime active. Sign in to view live examinations, schedules, transcripts, and launch locked assessments.'
              : 'Authenticate with your university credentials to view your live and upcoming examinations, profile, and official ExamProctor Desktop tools.'}
          </p>
          <ul>
            <li>View live, upcoming enrolled, and completed examinations in one workspace</li>
            <li>Track scores, faculty evaluations &amp; manage your profile picture and password</li>
            <li>Hardware-enforced native ExamProctor runtime with offline-safe draft capture</li>
          </ul>
        </div>

        <div className="stu-portal-login-pane">
          <form className="stu-portal-login-card" onSubmit={handlePortalSignIn}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 6 }}>
              <h2>Student Sign in</h2>
              <span className={`stu-env-chip ${isStudentNative ? 'native' : 'web'}`}>
                {isStudentNative ? 'Desktop App' : 'Web Portal'}
              </span>
            </div>
            <p className="stu-portal-muted" style={{ fontSize: '.85rem', marginBottom: 18 }}>
              {branding?.institution_name ? `${branding.institution_name} — Student Examination Account` : 'Student Examination Account'}
            </p>

            {error && (
              <div className="stu-portal-alert err" style={{ marginBottom: 14 }}>
                <AlertCircle size={16} /><span>{error}</span>
              </div>
            )}

            <label className="stu-portal-field">
              <span>Roll Number or University Email</span>
              <div className="stu-portal-input-icon">
                <User size={15} />
                <input
                  value={identifier}
                  onChange={(e) => setIdentifier(e.target.value)}
                  placeholder="e.g. 2026CS101 or student@university.edu"
                  required
                  autoFocus
                  autoComplete="username"
                />
              </div>
            </label>

            <label className="stu-portal-field">
              <span>Account Password</span>
              <div className="stu-portal-input-icon">
                <Lock size={15} />
                <input
                  type={showPw ? 'text' : 'password'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter your password"
                  required
                  autoComplete="current-password"
                />
                <button
                  type="button"
                  onClick={() => setShowPw((v) => !v)}
                  className="stu-portal-pw-toggle"
                  aria-label={showPw ? 'Hide password' : 'Show password'}
                >
                  {showPw ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
            </label>

            <button type="submit" className="stu-pbtn primary block" disabled={loading}>
              {loading ? 'Signing in…' : <>Open Student Portal <ArrowRight size={16} /></>}
            </button>

            <div style={{ marginTop: 14, textAlign: 'center', fontSize: '.8rem' }}>
              <span className="stu-portal-muted">Device still restricted after an unexpected crash? </span>
              <a
                href="/unlock"
                style={{ color: '#2563eb', fontWeight: 700, textDecoration: 'none', whiteSpace: 'nowrap' }}
                onClick={(e) => {
                  if (window.history && window.history.pushState) {
                    e.preventDefault();
                    window.history.pushState({}, '', '/unlock');
                    window.dispatchEvent(new PopStateEvent('popstate'));
                  }
                }}
              >
                Unlock / Restore Workstation →
              </a>
            </div>
          </form>
        </div>
      </div>
    );
  }

  /* ======================= SIDEBAR + MAIN SHELL ======================= */
  const renderExamCard = (item, isLiveGroup = false) => (
    <div key={item.slot_id} className={`stu-pcard stu-pexam-card${isLiveGroup ? ' live' : ''}`}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 10, alignItems: 'flex-start' }}>
        <div style={{ minWidth: 0 }}>
          <div className="stu-pexam-title">{item.exam_title}</div>
          <div className="stu-portal-muted" style={{ fontSize: '.8rem', marginTop: 2 }}>
            {item.subject_code || item.exam_lab_id}{item.subject_name ? ` · ${item.subject_name}` : ''}
          </div>
        </div>
        {isLiveGroup ? (
          <span className="stu-status-badge live"><span className="stu-live-dot" />LIVE</span>
        ) : item.submission || item.status === 'COMPLETED' ? (
          <span className="stu-status-badge done">COMPLETED</span>
        ) : (
          <span className="stu-status-badge upcoming">UPCOMING</span>
        )}
      </div>

      <div className="stu-pexam-facts">
        <span><Calendar size={12} /> {fmtWhen(item.scheduled_start)}</span>
        <span><Clock size={12} /> {item.duration_mins} min{item.extra_mins ? ` (+${item.extra_mins}m)` : ''}</span>
        <span className="mono">{item.exam_lab_id}</span>
        <span>{item.room || 'Assigned Lab'}</span>
      </div>

      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
        <span className="stu-tag">{item.exam_type || 'LAB'}</span>
        <span className="stu-tag">{item.require_agent ? 'Desktop App Lockdown' : 'Standard Proctoring'}</span>
        {item.audio_proctoring && <span className="stu-tag">Audio ON</span>}
        {item.submission && (
          <span className="stu-tag" style={{ color: '#059669', borderColor: '#a7f3d0', background: '#ecfdf5' }}>
            <CheckCircle size={11} /> Submitted
            {(item.marks_published || item.results_published) && item.submission.faculty_marks != null
              ? ` · ${item.submission.faculty_marks}`
              : (item.marks_published || item.results_published) && item.submission.score != null
                ? ` · ${item.submission.score}`
                : ''}
          </span>
        )}
      </div>

      <div className="stu-pexam-foot">
        <button type="button" className="stu-pbtn sm ghost" onClick={() => setDetailSlot(item)}>
          <FileText size={13} /> View Rules
        </button>
        {item.status === 'LAUNCHED' && !item.submission && !item.is_locked && isStudentNative && (
          <button
            type="button"
            className="stu-pbtn sm primary"
            style={{ marginLeft: 'auto' }}
            onClick={() => {
              setLaunchError('');
              setLaunchPerms(null);
              setEntryPw('');
              setShowEntryPw(false);
              setLaunchModal(item);
              refreshSlotPermissions(item).catch(() => {});
            }}
          >
            <Play size={13} /> {item.candidate_status === 'ACTIVE' ? 'Resume Exam' : 'Start Exam'}
          </button>
        )}
        {item.status === 'LAUNCHED' && !item.submission && !item.is_locked && !isStudentNative && (
          <button type="button" onClick={() => setPortalPage('download')} className="stu-pbtn sm primary" style={{ marginLeft: 'auto' }}>
            <Download size={13} /> Open Desktop App
          </button>
        )}
        {item.is_locked && !item.submission && (
          <span className="stu-tag bad" style={{ marginLeft: 'auto' }}>
            <Lock size={11} /> Locked — Contact Invigilator
          </span>
        )}
      </div>
    </div>
  );

  const navItems = isStudentNative
    ? [
        { id: 'overview', label: 'Overview', icon: LayoutDashboard },
        { id: 'exams', label: 'My Examinations', icon: Calendar, badge: exams.live.length || 0 },
        { id: 'results', label: 'Results & Grades', icon: Award },
        { id: 'syscheck', label: 'System Check', icon: Shield },
        { id: 'profile', label: 'Profile & Settings', icon: User },
      ]
    : [
        { id: 'download', label: 'Download App', icon: Download },
        { id: 'overview', label: 'Overview', icon: LayoutDashboard },
        { id: 'exams', label: 'My Examinations', icon: Calendar, badge: exams.live.length || 0 },
        { id: 'results', label: 'Results & Grades', icon: Award },
        { id: 'profile', label: 'Profile & Password', icon: User },
      ];

  const activeExamList = filteredExams[examTab] || [];

  return (
    <div className={`stu-shell${portalDark ? ' dark' : ''}`}>
      <aside className="stu-sidebar">
        <div className="stu-sbrand" onClick={() => setPortalPage(isStudentNative ? 'overview' : 'download')}>
          <ExamLogo size={34} showText isLight={false} />
          <div className="stu-sbrand-role">Student Portal</div>
        </div>

        <nav className="stu-snav">
          {navItems.map((n) => {
            const Icon = n.icon;
            return (
              <button
                key={n.id}
                type="button"
                className={portalPage === n.id ? 'on' : ''}
                onClick={() => setPortalPage(n.id)}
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
            onClick={() => setPortalPage('profile')}
            onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setPortalPage('profile'); } }}
          >
            <AvatarBadge student={student} size={36} />
            <div style={{ minWidth: 0, flex: 1 }}>
              <b>{student?.full_name || student?.roll_number || 'Student'}</b>
              <span>{student?.roll_number || ''}</span>
            </div>
            <button
              type="button"
              className="stu-icon-btn dark"
              title="Sign out"
              onClick={(e) => { e.stopPropagation(); handlePortalLogout(); }}
            >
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
                {portalPage === 'download' && 'Download ExamProctor Desktop'}
                {portalPage === 'overview' && `Welcome back, ${student?.full_name || student?.roll_number || 'Student'}`}
                {portalPage === 'exams' && 'My Examinations'}
                {portalPage === 'results' && 'Results & Transcripts'}
                {portalPage === 'syscheck' && 'Workstation System Check & Rules'}
                {portalPage === 'profile' && 'Profile & Account Security'}
              </h1>
              <p className="stu-portal-muted">
                {student?.roll_number}{student?.department ? ` · ${student.department}` : ''}{student?.year ? ` (${student.year})` : ''}{student?.email ? ` · ${student.email}` : ''}
              </p>
            </div>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <button
                type="button"
                className={`stu-profile-pill${portalPage === 'profile' ? ' on' : ''}`}
                onClick={() => setPortalPage('profile')}
                title="Open Profile & Account Security"
              >
                <AvatarBadge student={student} size={24} />
                <span>{student?.full_name || student?.roll_number || 'Profile'}</span>
              </button>
              <span className={`stu-conn-pill ${isOnline ? 'on' : ''}`}>
                {isOnline ? <Wifi size={13} /> : <WifiOff size={13} />}
                {isOnline ? 'Connected' : 'Offline'}
              </span>
              <button type="button" className="stu-pbtn ghost" onClick={loadExams} disabled={loading}>
                <RefreshCw size={15} /> Refresh
              </button>
            </div>
          </div>

          {error && <div className="stu-portal-alert err" style={{ marginBottom: 16 }}><AlertCircle size={16} /><span>{error}</span></div>}
          {launchNotice && <div className="stu-portal-alert ok" style={{ marginBottom: 16 }}><ShieldCheck size={16} /><span>{launchNotice}</span></div>}

          {/* -------------------- DOWNLOAD GATE (External Browsers) -------------------- */}
          {portalPage === 'download' && (
            <div style={{ display: 'grid', gap: 18 }}>
              <div className="stu-pcard" style={{ borderLeft: '4px solid #2563eb' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 18, flexWrap: 'wrap' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
                    <AvatarBadge student={student} size={62} />
                    <div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: '#059669', fontWeight: 750, fontSize: '.85rem' }}>
                        <ShieldCheck size={17} /> Identity Verified via Web Portal
                      </div>
                      <h2 style={{ margin: '4px 0 2px', fontSize: '1.25rem' }}>{student?.full_name || student?.roll_number}</h2>
                      <div className="stu-portal-muted" style={{ fontSize: '.85rem' }}>
                        Enrolled Summary: <b>{exams.live.length}</b> Live · <b>{exams.upcoming.length}</b> Upcoming · <b>{exams.completed.length}</b> Completed
                      </div>
                    </div>
                  </div>
                  <a
                    href={studentApi.installerUrl(os)}
                    download
                    onClick={(e) => handleInstallerDownload(e, os)}
                    className="stu-pbtn primary"
                  >
                    <Download size={16} /> Download ExamProctor ({os === 'macos' ? 'macOS' : os === 'linux' ? 'Linux' : 'Windows x64'})
                  </a>
                </div>
              </div>

              <div className="stu-pcard">
                <h3 style={{ marginTop: 0 }}>Why cannot I start my exam inside Chrome or Edge?</h3>
                <p className="stu-portal-muted" style={{ lineHeight: 1.6 }}>
                  To protect academic fairness, standard browsers only verify your account and distribute <b>ExamProctor Desktop</b>. All live coding, SQL, and MCQ examinations must run inside the dedicated ExamProctor application.
                </p>
                <ol className="stu-steps-list">
                  <li>Click <b>Download ExamProctor</b> above and install <code>ExamProctorSetup-x64.exe</code> (Windows) or <code>ExamProctor-*.pkg</code> (macOS Apple Silicon / Intel).</li>
                  <li>Open <b>ExamProctor Desktop</b> from your Desktop icon or <code>/Applications</code> — it connects automatically to the university examination server.</li>
                  <li>Sign in once with your student account inside <b>ExamProctor Desktop</b> to start your live examinations in secure lockdown mode.</li>
                </ol>
                <div style={{ display: 'flex', gap: 10, marginTop: 14, flexWrap: 'wrap' }}>
                  <a href={studentApi.installerUrl('windows')} download onClick={(e) => handleInstallerDownload(e, 'windows')} className="stu-pbtn sm ghost"><Download size={13} /> Windows Installer (.exe / .msi)</a>
                  <a href={studentApi.installerUrl('macos', 'arm64')} download onClick={(e) => handleInstallerDownload(e, 'macos', 'arm64')} className="stu-pbtn sm ghost"><Download size={13} /> Mac Apple Silicon (.pkg)</a>
                  <a href={studentApi.installerUrl('macos', 'x86_64')} download onClick={(e) => handleInstallerDownload(e, 'macos', 'x86_64')} className="stu-pbtn sm ghost"><Download size={13} /> Mac Intel x86_64 (.pkg)</a>
                </div>
              </div>

              <div className="stu-pcard">
                <h3 style={{ marginTop: 0 }}>Emergency Workstation Restore Scripts (.bat / .sh)</h3>
                <p className="stu-portal-muted" style={{ fontSize: '.86rem', lineHeight: 1.55 }}>
                  ExamProctor automatically restores your system on exam submission or crash recovery. Keep these standalone recovery scripts handy in case a device ever fails or kicks out unexpectedly without restoring Task Manager, Explorer, Dock, Trackpad gestures, Audio, or Bluetooth:
                </p>
                <div style={{ display: 'flex', gap: 10, marginTop: 10, flexWrap: 'wrap' }}>
                  <a
                    href={studentApi.restoreScriptUrl('windows')}
                    download="ExamProctor_Restore_Windows.bat"
                    onClick={(e) => handleRestoreScriptDownload(e, 'windows')}
                    className="stu-pbtn sm ghost"
                  >
                    <Download size={13} /> Windows Restore (.bat)
                  </a>
                  <a
                    href={studentApi.restoreScriptUrl('macos')}
                    download="ExamProctor_Restore_macOS.sh"
                    onClick={(e) => handleRestoreScriptDownload(e, 'macos')}
                    className="stu-pbtn sm ghost"
                  >
                    <Download size={13} /> macOS Restore (.sh)
                  </a>
                </div>
              </div>
            </div>
          )}

          {/* -------------------- OVERVIEW (Native Desktop App) -------------------- */}
          {portalPage === 'overview' && (
            <div style={{ display: 'grid', gap: 18 }}>
              {isStudentNative && permState && !permState.requiredReady && (
                <div className="stu-pcard" style={{ border: '1.5px solid #f59e0b', background: 'rgba(245, 158, 11, 0.08)' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
                    <div>
                      <div style={{ fontWeight: 750, fontSize: '.96rem', display: 'flex', alignItems: 'center', gap: 6 }}>
                        <Shield size={16} color="#d97706" /> First-Time Device Permissions Setup
                      </div>
                      <div className="stu-portal-muted" style={{ fontSize: '.83rem', marginTop: 3 }}>
                        Grant OS permissions once before entering an exam so macOS/Windows prompts never appear mid-exam: {permState.requiredMissing.map((k) => PERMISSION_LABELS[k] || k).join(', ')}.
                      </div>
                    </div>
                    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                      <button type="button" className="stu-pbtn sm primary" disabled={permBusy} onClick={() => handleGrantPermissions('all')}>
                        {permBusy ? 'Checking…' : 'Grant All Permissions'}
                      </button>
                      <button type="button" className="stu-pbtn sm ghost" onClick={() => { setPortalPage('syscheck'); runSystemCheck(); }}>
                        System Check
                      </button>
                    </div>
                  </div>
                </div>
              )}
              <div className="stu-pkpi-grid">
                <div className="stu-pkpi" onClick={() => { setExamTab('live'); setPortalPage('exams'); }}>
                  <span>Live / Online Now</span>
                  <strong style={{ color: exams.live.length ? '#059669' : undefined }}>{exams.live.length}</strong>
                  <small>{exams.live.length ? 'Ready to launch' : 'No active slot right now'}</small>
                </div>
                <div className="stu-pkpi" onClick={() => { setExamTab('upcoming'); setPortalPage('exams'); }}>
                  <span>Upcoming / Enrolled</span>
                  <strong style={{ color: '#2563eb' }}>{exams.upcoming.length}</strong>
                  <small>Scheduled drafts awaiting launch</small>
                </div>
                <div className="stu-pkpi" onClick={() => { setExamTab('completed'); setPortalPage('exams'); }}>
                  <span>Completed</span>
                  <strong>{exams.completed.length}</strong>
                  <small>Submitted or concluded exams</small>
                </div>
              </div>

              <div>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 12 }}>
                  <h3 style={{ margin: 0 }}>Live Examinations Right Now</h3>
                  <button type="button" className="stu-pbtn sm ghost" onClick={() => setPortalPage('exams')}>
                    View All Categories <ArrowRight size={13} />
                  </button>
                </div>
                {exams.live.length === 0 ? (
                  <div className="stu-pcard stu-portal-muted">No examinations are live yet. Switch to <b>My Examinations → Upcoming / Enrolled</b> to preview scheduled courses.</div>
                ) : (
                  <div className="stu-pexam-grid">{exams.live.map((item) => renderExamCard(item, true))}</div>
                )}
              </div>
            </div>
          )}

          {/* -------------------- MY EXAMINATIONS (3 Tabs: Live / Upcoming / Completed) -------------------- */}
          {portalPage === 'exams' && (
            <div style={{ display: 'grid', gap: 16 }}>
              <div className="stu-tabs-bar">
                <div className="stu-tabs">
                  <button type="button" className={examTab === 'live' ? 'on' : ''} onClick={() => setExamTab('live')}>
                    <span className="stu-tab-dot" style={{ background: '#22c55e' }} />
                    Live / Online Now <span className="stu-tab-cnt">{filteredExams.live.length}</span>
                  </button>
                  <button type="button" className={examTab === 'upcoming' ? 'on' : ''} onClick={() => setExamTab('upcoming')}>
                    <span className="stu-tab-dot" style={{ background: '#3b82f6' }} />
                    Upcoming / Enrolled <span className="stu-tab-cnt">{filteredExams.upcoming.length}</span>
                  </button>
                  <button type="button" className={examTab === 'completed' ? 'on' : ''} onClick={() => setExamTab('completed')}>
                    <span className="stu-tab-dot" style={{ background: '#94a3b8' }} />
                    Completed <span className="stu-tab-cnt">{filteredExams.completed.length}</span>
                  </button>
                </div>
                <div className="stu-tabs-right">
                  <div className="stu-search-box">
                    <Search size={15} />
                    <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search exam title, code or Lab ID…" />
                  </div>
                </div>
              </div>

              {activeExamList.length === 0 ? (
                <div className="stu-pcard stu-portal-muted" style={{ textAlign: 'center', padding: 36 }}>
                  {examTab === 'live' && 'No live examinations right now. Upcoming exams appear once faculty launches the slot.'}
                  {examTab === 'upcoming' && 'No upcoming scheduled examinations found for your cohort.'}
                  {examTab === 'completed' && 'No completed or submitted examinations yet.'}
                </div>
              ) : (
                <div className="stu-pexam-grid">
                  {activeExamList.map((item) => renderExamCard(item, examTab === 'live'))}
                </div>
              )}
            </div>
          )}

          {/* -------------------- RESULTS & TRANSCRIPTS -------------------- */}
          {portalPage === 'results' && (
            <div className="stu-pcard">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 10 }}>
                <h3 style={{ margin: 0 }}>Published Results &amp; Official Transcripts</h3>
                <span className="stu-portal-muted" style={{ fontSize: '.82rem' }}>
                  Marks and downloadable transcripts appear automatically once published by faculty.
                </span>
              </div>
              {exams.completed.length === 0 ? (
                <div className="stu-portal-muted" style={{ padding: '18px 0' }}>No completed examinations recorded yet.</div>
              ) : (
                <div style={{ overflowX: 'auto' }}>
                  <table className="stu-ptable">
                    <thead>
                      <tr>
                        <th>Examination</th>
                        <th>Subject / Lab ID</th>
                        <th>Status</th>
                        <th>Submitted</th>
                        <th>Score / Faculty Marks</th>
                        <th>Remarks</th>
                        <th>Transcript</th>
                      </tr>
                    </thead>
                    <tbody>
                      {exams.completed.map((item) => {
                        const marksPub = !!(item.marks_published || item.results_published);
                        const transcriptPub = !!(item.transcript_published || item.results_published);
                        const sub = item.submission;
                        const finalScore = sub?.faculty_marks != null ? sub.faculty_marks : (sub?.score != null ? sub.score : 0);
                        return (
                          <tr key={item.slot_id}>
                            <td><b>{item.exam_title}</b></td>
                            <td className="mono">{item.subject_code || item.exam_lab_id}</td>
                            <td><span className="stu-tag">{item.candidate_status}</span></td>
                            <td>{sub?.submitted_at ? fmtWhen(sub.submitted_at) : '—'}</td>
                            <td>
                              {!marksPub ? (
                                <span className="stu-portal-muted">Awaiting publication</span>
                              ) : finalScore != null ? (
                                <b>{finalScore}{sub?.max_score ? ` / ${sub.max_score}` : ''}</b>
                              ) : (
                                'Evaluated'
                              )}
                            </td>
                            <td>{marksPub ? (sub?.faculty_remarks || '—') : '—'}</td>
                            <td>
                              {transcriptPub ? (
                                <button
                                  type="button"
                                  className="stu-pbtn sm primary"
                                  disabled={transcriptBusy}
                                  onClick={async () => {
                                    setError('');
                                    setTranscriptBusy(true);
                                    try {
                                      const res = await studentApi.portalTranscript(item.slot_id);
                                      setTranscriptModal(res);
                                    } catch (e) {
                                      setError(e.message || 'Unable to load transcript');
                                    } finally {
                                      setTranscriptBusy(false);
                                    }
                                  }}
                                >
                                  <FileText size={13} /> View Transcript
                                </button>
                              ) : marksPub ? (
                                <span className="stu-portal-muted" style={{ fontSize: '.78rem' }}>Marks Only (Transcript Pending)</span>
                              ) : (
                                <span className="stu-portal-muted" style={{ fontSize: '.8rem' }}>Not Published</span>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {/* -------------------- SYSTEM CHECK & GUIDELINES -------------------- */}
          {portalPage === 'syscheck' && (
            <div style={{ display: 'grid', gap: 16 }}>
              <div className="stu-pcard">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
                  <div>
                    <h3 style={{ margin: '0 0 4px' }}>Live Readiness &amp; Latency Probe</h3>
                    <div className="stu-portal-muted" style={{ fontSize: '.85rem' }}>Verify connection speed to the exam server and webcam/microphone availability before launch.</div>
                  </div>
                  <button type="button" className="stu-pbtn primary" onClick={runSystemCheck} disabled={sysCheck.status === 'checking'}>
                    <Shield size={15} /> {sysCheck.status === 'checking' ? 'Checking…' : 'Run System Check'}
                  </button>
                </div>
                {sysCheck.detail && (
                  <div className={`stu-portal-alert ${sysCheck.status === 'ok' ? 'ok' : 'err'}`} style={{ marginTop: 14 }}>
                    <CheckCircle size={16} /><span>{sysCheck.detail}</span>
                  </div>
                )}
              </div>

              {isStudentNative && (
                <div className="stu-pcard">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 12 }}>
                    <div>
                      <h3 style={{ margin: '0 0 4px' }}>OS &amp; Hardware Permissions Pre-Flight</h3>
                      <div className="stu-portal-muted" style={{ fontSize: '.84rem' }}>Grant all required permissions now so no OS dialog interrupts during the exam.</div>
                    </div>
                    <button type="button" className="stu-pbtn sm primary" disabled={permBusy} onClick={() => handleGrantPermissions('all')}>
                      <ShieldCheck size={14} /> {permBusy ? 'Requesting…' : 'Grant All Permissions'}
                    </button>
                  </div>
                  <div style={{ display: 'grid', gap: 8 }}>
                    {(permState?.platform === 'macos'
                      ? ['accessibility', 'input_monitoring', 'camera', 'microphone', 'bluetooth']
                      : ['camera', 'microphone', 'bluetooth']
                    ).map((pkey) => {
                      const status = permState?.[pkey] || 'undetermined';
                      const noHw = (pkey === 'camera' && permState?.media && !permState.media.hasVideoInput) || (pkey === 'microphone' && permState?.media && !permState.media.hasAudioInput) || (pkey === 'bluetooth' && status === 'not_applicable');
                      const ok = status === 'granted' || status === 'not_applicable' || noHw;
                      return (
                        <div key={pkey} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, padding: '8px 12px', borderRadius: 10, border: '1px solid rgba(148,163,184,0.28)' }}>
                          <div>
                            <div style={{ fontWeight: 650, fontSize: '.86rem' }}>{PERMISSION_LABELS[pkey] || pkey}</div>
                            <div className="stu-portal-muted" style={{ fontSize: '.76rem' }}>
                              {noHw ? 'No hardware detected (0-pt exempt if camera-less)' : status === 'granted' ? 'Granted and ready' : status === 'denied' ? 'Denied — click to open Settings' : 'Needs pre-exam authorization'}
                            </div>
                          </div>
                          {ok ? (
                            <span className="stu-tag" style={{ color: '#059669', borderColor: '#a7f3d0', background: '#ecfdf5' }}>Ready</span>
                          ) : (
                            <button type="button" className="stu-pbtn sm primary" disabled={permBusy} onClick={() => handleGrantPermissions(pkey)}>
                              Grant
                            </button>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              <div className="stu-pcard">
                <h3 style={{ marginTop: 0 }}>Examination Integrity Rules</h3>
                <ul className="stu-steps-list">
                  <li>Entering an exam locks your workstation to full-screen mode and terminates external browsers, AI assistants, IDEs, screen recorders, and chat tools.</li>
                  <li>Secondary displays are automatically blanked; disconnecting/reconnecting monitors or USB drives is logged in real time.</li>
                  <li>Only official code execution inside the embedded ExamProctor sandbox is permitted; code drafts auto-save continuously.</li>
                </ul>
              </div>

              <div className="stu-pcard">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
                  <div>
                    <h3 style={{ margin: '0 0 4px' }}>Emergency Workstation Restore (.bat / .sh)</h3>
                    <div className="stu-portal-muted" style={{ fontSize: '.84rem' }}>
                      Download standalone Windows (<code>.bat</code>) or macOS (<code>.sh</code>) recovery scripts to restore Taskbar/Dock, Trackpad gestures, shortcuts, Audio, and Bluetooth if a session ends abnormally.
                    </div>
                  </div>
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                    <a
                      href={studentApi.restoreScriptUrl('windows')}
                      download="ExamProctor_Restore_Windows.bat"
                      onClick={(e) => handleRestoreScriptDownload(e, 'windows')}
                      className="stu-pbtn sm ghost"
                    >
                      <Download size={13} /> Windows (.bat)
                    </a>
                    <a
                      href={studentApi.restoreScriptUrl('macos')}
                      download="ExamProctor_Restore_macOS.sh"
                      onClick={(e) => handleRestoreScriptDownload(e, 'macos')}
                      className="stu-pbtn sm ghost"
                    >
                      <Download size={13} /> macOS (.sh)
                    </a>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* -------------------- PROFILE & PASSWORD SETTINGS -------------------- */}
          {portalPage === 'profile' && (
            <div className="stu-profile-grid">
              <div className="stu-pcard">
                <h3 style={{ marginTop: 0 }}>Profile Picture &amp; Student Identity</h3>
                <div style={{ display: 'flex', alignItems: 'center', gap: 16, marginBottom: 16, flexWrap: 'wrap' }}>
                  <AvatarBadge student={student} size={74} />
                  <div style={{ minWidth: 0, flex: '1 1 200px', overflowWrap: 'anywhere' }}>
                    <div style={{ fontWeight: 800, fontSize: '1.05rem' }}>{student?.full_name || student?.roll_number}</div>
                    <div className="stu-portal-muted" style={{ fontSize: '.84rem' }}>
                      {student?.roll_number} · {student?.department || 'Department'} · {student?.year || ''}
                    </div>
                    <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
                      <input ref={fileInputRef} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={handleAvatarSelected} />
                      <button type="button" className="stu-pbtn sm primary" disabled={picBusy} onClick={() => fileInputRef.current?.click()}>
                        <Camera size={14} /> {picBusy ? 'Saving…' : 'Upload Photo'}
                      </button>
                      {student?.profile_pic_b64 && (
                        <button type="button" className="stu-pbtn sm ghost" disabled={picBusy} onClick={handleRemoveAvatar}>
                          Remove
                        </button>
                      )}
                    </div>
                  </div>
                </div>
                {picFeedback.text && (
                  <div className={`stu-portal-alert ${picFeedback.type === 'success' ? 'ok' : 'err'}`}>
                    <CheckCircle size={16} /><span>{picFeedback.text}</span>
                  </div>
                )}
                <div className="stu-detail-cards">
                  <div><span>Full Name</span><b>{student?.full_name || '—'}</b></div>
                  <div><span>Roll Number</span><b>{student?.roll_number || '—'}</b></div>
                  <div><span>Department</span><b>{student?.department || '—'}</b></div>
                  <div><span>Academic Year</span><b>{student?.year || '—'}</b></div>
                  <div><span>Section</span><b>{student?.section || '—'}</b></div>
                  <div className="wide"><span>Email</span><b>{student?.email || '—'}</b></div>
                </div>
              </div>

              <form className="stu-pcard" onSubmit={handleChangePassword}>
                <h3 style={{ marginTop: 0 }}>Change Account Password</h3>
                <p className="stu-portal-muted" style={{ fontSize: '.84rem', marginTop: 0 }}>
                  Changes take effect immediately across both your Student Portal login and upcoming enrolled exams, and are visible in the Faculty Directory.
                </p>
                {pwFeedback.text && (
                  <div className={`stu-portal-alert ${pwFeedback.type === 'success' ? 'ok' : 'err'}`} style={{ marginBottom: 14 }}>
                    <AlertCircle size={16} /><span>{pwFeedback.text}</span>
                  </div>
                )}
                {[
                  { key: 'current', label: 'Current Password', icon: Key, placeholder: 'Enter current password', autoComplete: 'current-password' },
                  { key: 'next', label: 'New Password (min 6 characters)', icon: Lock, placeholder: 'Enter new password', autoComplete: 'new-password', minLength: 6 },
                  { key: 'confirm', label: 'Confirm New Password', icon: Lock, placeholder: 'Re-enter new password', autoComplete: 'new-password', minLength: 6 },
                ].map(({ key, label, icon: IconComp, placeholder, autoComplete, minLength }) => {
                  const shown = !!pwVis[key];
                  return (
                    <label key={key} className="stu-portal-field">
                      <span>{label}</span>
                      <div className="stu-portal-input-icon">
                        <IconComp size={15} />
                        <input
                          type={shown ? 'text' : 'password'}
                          required
                          minLength={minLength}
                          autoComplete={autoComplete}
                          value={pwForm[key]}
                          onChange={(e) => setPwForm((prev) => ({ ...prev, [key]: e.target.value }))}
                          placeholder={placeholder}
                        />
                        <button
                          type="button"
                          onClick={() => setPwVis((v) => ({ ...v, [key]: !v[key] }))}
                          className="stu-portal-pw-toggle"
                          title={shown ? 'Hide password' : 'Show password'}
                          aria-label={shown ? `Hide ${label.toLowerCase()}` : `Show ${label.toLowerCase()}`}
                        >
                          {shown ? <EyeOff size={16} /> : <Eye size={16} />}
                        </button>
                      </div>
                    </label>
                  );
                })}
                <button type="submit" className="stu-pbtn primary" disabled={pwBusy}>
                  {pwBusy ? 'Updating…' : 'Update Password'}
                </button>
              </form>
            </div>
          )}

          {/* -------------------- MODALS -------------------- */}
          {detailSlot && (
            <div className="stu-pmodal-bg" role="dialog" aria-modal="true" {...backdropDismissHandlers(() => setDetailSlot(null))}>
              <div className="stu-pcard" style={{ width: '100%', maxWidth: 580, padding: 24 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
                  <div>
                    <h3 style={{ margin: 0 }}>{detailSlot.exam_title}</h3>
                    <div className="stu-portal-muted" style={{ fontSize: '.82rem' }}>{detailSlot.subject_code} {detailSlot.subject_name}</div>
                  </div>
                  <button type="button" className="stu-icon-btn" aria-label="Close details" onClick={() => setDetailSlot(null)}><X size={18} /></button>
                </div>
                <div className="stu-detail-cards">
                  <div><span>Lab ID</span><b className="mono">{detailSlot.exam_lab_id}</b></div>
                  <div><span>Schedule</span><b>{fmtWhen(detailSlot.scheduled_start)}</b></div>
                  <div><span>Duration &amp; Room</span><b>{detailSlot.duration_mins} min · {detailSlot.room || 'Assigned Lab'}</b></div>
                  <div><span>Faculty In-Charge</span><b>{detailSlot.faculty_in_charge || 'TBA'}</b></div>
                  <div><span>Lockdown Mode</span><b>{detailSlot.require_agent ? 'Full OS Lockdown' : 'Standard Proctored'}</b></div>
                  <div><span>Auto-Lock Policy</span><b>{detailSlot.auto_lock ? `${detailSlot.max_violations} points` : 'Manual'} · Camera {detailSlot.enable_camera_proctoring === false ? 'OFF' : 'ON'} · Audio {detailSlot.audio_proctoring ? 'ON' : 'OFF'}</b></div>
                </div>
                {detailSlot.allowed_languages?.length > 0 && (
                  <div style={{ marginTop: 12, fontSize: '.84rem' }}>
                    <b>Allowed Languages:</b> {detailSlot.allowed_languages.join(', ')}
                  </div>
                )}
                {detailSlot.instructions && (
                  <div className="stu-inst-box">{detailSlot.instructions}</div>
                )}
              </div>
            </div>
          )}

          {launchModal && (
            <div className="stu-pmodal-bg" role="dialog" aria-modal="true" {...backdropDismissHandlers(() => setLaunchModal(null), launchBusy)}>
              <div className="stu-pcard" style={{ width: '100%', maxWidth: 440, padding: 24 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
                  <h3 style={{ margin: 0 }}>Start {launchModal.exam_title}</h3>
                  <button type="button" className="stu-icon-btn" aria-label="Close launch modal" disabled={launchBusy} onClick={() => !launchBusy && setLaunchModal(null)}><X size={18} /></button>
                </div>
                <p className="stu-portal-muted" style={{ fontSize: '.84rem', marginTop: 0 }}>
                  Enter the Exam Entry Password announced by your invigilator to enter fullscreen ExamProctor lockdown mode.
                </p>
                {launchPerms && !launchPerms.requiredReady && (
                  <div className="stu-portal-alert err" style={{ marginBottom: 12, flexDirection: 'column', alignItems: 'stretch', gap: 8 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <AlertCircle size={16} />
                      <span>Required OS permissions needed before lockdown: <b>{launchPerms.requiredMissing.map((k) => PERMISSION_LABELS[k] || k).join(', ')}</b></span>
                    </div>
                    <button type="button" className="stu-pbtn sm primary" disabled={permBusy || launchBusy} onClick={() => handleGrantPermissions('all', launchModal)}>
                      {permBusy ? 'Checking Permissions…' : 'Grant Required Permissions'}
                    </button>
                  </div>
                )}
                {launchError && <div className="stu-portal-alert err" style={{ marginBottom: 12 }}><AlertCircle size={16} /><span>{launchError}</span></div>}
                <form onSubmit={handleLaunchLive}>
                  <label className="stu-portal-field">
                    <span>Exam Entry Password</span>
                    <div className="stu-portal-input-icon">
                      <Key size={15} />
                      <input
                        type={showEntryPw ? 'text' : 'password'}
                        value={entryPw}
                        onChange={(e) => setEntryPw(e.target.value)}
                        placeholder="Enter entry password"
                        required
                        autoFocus
                      />
                      <button
                        type="button"
                        onClick={() => setShowEntryPw((v) => !v)}
                        className="stu-portal-pw-toggle"
                        aria-label={showEntryPw ? 'Hide entry password' : 'Show entry password'}
                      >
                        {showEntryPw ? <EyeOff size={16} /> : <Eye size={16} />}
                      </button>
                    </div>
                  </label>
                  <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 12 }}>
                    <button type="button" className="stu-pbtn sm ghost" disabled={launchBusy} onClick={() => !launchBusy && setLaunchModal(null)}>Cancel</button>
                    <button type="submit" className="stu-pbtn sm primary" disabled={launchBusy}>
                      {launchBusy ? 'Launching…' : 'Launch Secure Exam'}
                    </button>
                  </div>
                </form>
              </div>
            </div>
          )}

          {transcriptModal && (
            <div className="stu-pmodal-bg" role="dialog" aria-modal="true" {...backdropDismissHandlers(() => setTranscriptModal(null), false)}>
              <div className="stu-pcard" style={{ width: '100%', maxWidth: 680, padding: 24, maxHeight: '90vh', overflowY: 'auto' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, borderBottom: '1px solid rgba(148,163,184,0.25)', paddingBottom: 12, marginBottom: 14 }}>
                  <div>
                    <div className="stu-portal-muted" style={{ fontSize: '.78rem', fontWeight: 700, textTransform: 'uppercase' }}>
                      {transcriptModal.institution?.institution_name || 'Examination Transcript'}
                    </div>
                    <h3 style={{ margin: '2px 0 0' }}>{transcriptModal.examination?.exam_title}</h3>
                    <div className="stu-portal-muted" style={{ fontSize: '.82rem' }}>
                      {transcriptModal.examination?.subject_code}{transcriptModal.examination?.subject_name ? ` — ${transcriptModal.examination.subject_name}` : ''} · {transcriptModal.examination?.exam_lab_id}
                    </div>
                  </div>
                  <button type="button" className="stu-icon-btn" aria-label="Close transcript" onClick={() => setTranscriptModal(null)}><X size={18} /></button>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: 10, marginBottom: 16 }}>
                  <div className="stu-pkpi" style={{ cursor: 'default' }}>
                    <span>Final Score</span>
                    <strong>
                      {transcriptModal.result?.final_marks != null
                        ? `${transcriptModal.result.final_marks}${transcriptModal.result?.max_score ? ` / ${transcriptModal.result.max_score}` : ''}`
                        : '—'}
                    </strong>
                    <small>{transcriptModal.result?.percentage != null ? `${transcriptModal.result.percentage}%` : (transcriptModal.result?.final_marks != null ? 'Manual Scale' : 'Evaluated')}</small>
                  </div>
                  <div className="stu-pkpi" style={{ cursor: 'default' }}>
                    <span>Grade / Status</span>
                    <strong>{transcriptModal.result?.grade || '—'}</strong>
                    <small>{transcriptModal.result?.result_status}</small>
                  </div>
                  <div className="stu-pkpi" style={{ cursor: 'default' }}>
                    <span>Auto / Faculty</span>
                    <strong>
                      {transcriptModal.result?.auto_score != null ? transcriptModal.result.auto_score : (transcriptModal.result?.faculty_marks != null ? 'Manual Only' : 'Not Run')}
                      {' / '}
                      {transcriptModal.result?.faculty_marks != null ? transcriptModal.result.faculty_marks : '—'}
                    </strong>
                    <small>{transcriptModal.result?.submit_mode || '—'}</small>
                  </div>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 8, fontSize: '.84rem', marginBottom: 14 }}>
                  <div><b>Student:</b> {transcriptModal.student?.full_name} ({transcriptModal.student?.roll_number})</div>
                  <div><b>Faculty:</b> {transcriptModal.examination?.faculty_in_charge || '—'}</div>
                  <div><b>Published:</b> {transcriptModal.examination?.results_published_at ? fmtWhen(transcriptModal.examination.results_published_at) : '—'}</div>
                  <div><b>Seal:</b> <span className="mono">{transcriptModal.result?.verification_seal || 'Verified'}</span></div>
                </div>

                {transcriptModal.result?.faculty_remarks && (
                  <div className="stu-portal-alert ok" style={{ marginBottom: 14 }}>
                    <Award size={16} />
                    <span><b>Faculty Remarks:</b> {transcriptModal.result.faculty_remarks}</span>
                  </div>
                )}

                {Array.isArray(transcriptModal.result?.breakdown) && transcriptModal.result.breakdown.length > 0 && (
                  <div style={{ overflowX: 'auto', marginBottom: 14 }}>
                    <table className="stu-ptable">
                      <thead>
                        <tr><th>Component</th><th>Outcome</th><th>Score</th></tr>
                      </thead>
                      <tbody>
                        {transcriptModal.result.breakdown.map((b, i) => (
                          <tr key={`${b.label}-${i}`}>
                            <td>{b.label}</td>
                            <td>{'correct' in b ? `${b.correct} / ${b.total} correct` : (b.passed ? 'PASS' : 'FAIL')}</td>
                            <td><b>{b.score} / {b.max_score}</b></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {Array.isArray(transcriptModal.result?.mcq_breakdown) && transcriptModal.result.mcq_breakdown.length > 0 && (
                  <div style={{ overflowX: 'auto', marginBottom: 14 }}>
                    <div style={{ fontWeight: 700, fontSize: '.85rem', marginBottom: 6 }}>Submitted MCQ Responses</div>
                    <table className="stu-ptable">
                      <thead>
                        <tr><th>#</th><th>Question</th><th>Selected</th><th>Key</th><th>Marks</th></tr>
                      </thead>
                      <tbody>
                        {transcriptModal.result.mcq_breakdown.map((q) => (
                          <tr key={q.question_id}>
                            <td>Q{q.index}</td>
                            <td>{q.prompt}</td>
                            <td className="mono">{q.selected_option}</td>
                            <td className="mono">{q.correct_option}</td>
                            <td><b style={{ color: q.is_correct ? '#059669' : '#dc2626' }}>{q.score} / {q.max_score}</b></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {Array.isArray(transcriptModal.result?.submitted_files) && transcriptModal.result.submitted_files.length > 0 && (
                  <div style={{ display: 'grid', gap: 10, marginBottom: 14 }}>
                    <div style={{ fontWeight: 700, fontSize: '.85rem' }}>Submitted Student Code ({transcriptModal.result.submitted_files.length} file{transcriptModal.result.submitted_files.length === 1 ? '' : 's'})</div>
                    {transcriptModal.result.submitted_files.map((sf) => (
                      <div key={sf.file_path} style={{ border: '1px solid rgba(148,163,184,0.35)', borderRadius: 8, overflow: 'hidden' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', padding: '6px 10px', fontSize: '.78rem', background: 'rgba(148,163,184,0.12)', fontWeight: 600 }}>
                          <span className="mono">{sf.file_path}</span>
                          <span className="stu-portal-muted">{sf.size_bytes} bytes</span>
                        </div>
                        <pre className="mono" style={{ margin: 0, padding: 10, fontSize: '.76rem', overflowX: 'auto', maxHeight: 220, background: '#0f172a', color: '#f8fafc', whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
                          {sf.content}
                        </pre>
                      </div>
                    ))}
                  </div>
                )}

                <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, flexWrap: 'wrap' }}>
                  <button
                    type="button"
                    className="stu-pbtn sm ghost"
                    disabled={transcriptBusy}
                    onClick={async () => {
                      setError('');
                      setLaunchNotice('');
                      setTranscriptBusy(true);
                      try {
                        const fn = await studentApi.downloadPortalTranscript(
                          transcriptModal.examination?.slot_id,
                          `Transcript_${transcriptModal.student?.roll_number || 'student'}_${transcriptModal.examination?.exam_lab_id || 'exam'}.html`
                        );
                        setLaunchNotice(`Official transcript downloaded (${fn}).`);
                      } catch (e) {
                        setError(e.message || 'Download failed');
                      } finally {
                        setTranscriptBusy(false);
                      }
                    }}
                  >
                    <Download size={14} /> {transcriptBusy ? 'Downloading…' : 'Download Transcript'}
                  </button>
                  <button type="button" className="stu-pbtn sm primary" onClick={() => setTranscriptModal(null)}>
                    Close
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
