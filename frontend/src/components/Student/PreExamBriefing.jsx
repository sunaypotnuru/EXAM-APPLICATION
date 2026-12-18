import React, { useEffect, useState } from 'react';
import {
  CheckCircle, Clock, Download, FileText, Lock, Play, Shield, ShieldAlert, Wifi, WifiOff, LogOut,
  ChevronDown, ChevronUp, HelpCircle, Loader2, Sun, Moon,
} from 'lucide-react';
import ExamLogo from '../Common/ExamLogo';
import { useBranding } from '../../hooks/useBranding';
import { studentApi, detectNativeRuntime, detectPlatform, detectVirtualMachine, PLATFORM_META, syncDesktopChrome } from '../../services/api';
import { voiceAnnouncer } from '../../services/voice';
import { checkDesktopPermissions, PERMISSION_LABELS, requestDesktopPermissions, warmMediaStreams } from '../../utils/permissionPreflight';

const AGENT_BLURB = {
  windows: 'ExamProctor runs silently with its embedded Chromium shell, locks system shortcuts (Alt+Tab, WinKey, TaskMgr), terminates prohibited apps, and covers secondary displays.',
  macos: 'ExamProctor runs its embedded Chromium shell, locks macOS shortcuts (Cmd+Tab, Mission Control, screenshots), closes prohibited apps, and covers extra displays. Requires Accessibility & Input Monitoring.',
  linux: 'ExamProctor runs its embedded Chromium shell, locks desktop shortcuts (Super, Alt+Tab, Ctrl+Alt+Fn), terminates prohibited apps, and restores workstation state via the privileged recovery daemon.',
};

/** Step-by-step instructions per operating system. */
const stepsFor = (os, _roll, isDark) => ({
  windows: [
    <><b>Install Once:</b> If ExamProctor is not installed on this Windows PC yet, click <b>Install ExamProctor</b> to download and run the signed desktop installer.</>,
    <><b>Launch ExamProctor App:</b> Click <b>Launch ExamProctor App</b> above. Your browser will ask to open <code>examproctor://</code> directly inside the locked ExamProctor desktop shell (use <b>Download .examproctor</b> as a fallback launch file).</>,
    <><b>Background App Check:</b> Unauthorized background tools are terminated cleanly and multi-monitor displays are blacked out automatically.</>,
    <><b>Workstation Lock:</b> The status badge turns <b style={{ color: isDark ? '#4ade80' : '#15803d' }}>AGENT CONNECTED</b> inside the ExamProctor shell, enabling the start button below.</>,
  ],
  macos: [
    <><b>Install Once:</b> If ExamProctor is not in <code>/Applications</code> yet, click <b>Install ExamProctor</b> to install the matching Apple Silicon or Intel macOS <code>.pkg</code> package.</>,
    <><b>Grant Permissions (First Run Only):</b> In <b>System Settings → Privacy &amp; Security</b>, enable <b>ExamProctor</b> under <b>Accessibility</b> and <b>Input Monitoring</b>; on macOS 15+, also allow <b>Local Network</b> plus Camera/Microphone/Automation when prompted.</>,
    <><b>Launch ExamProctor App:</b> Click <b>Launch ExamProctor App</b> above to transition seamlessly via <code>examproctor://</code> into the embedded fullscreen kiosk shell (or open the downloaded <code>.examproctor</code> file).</>,
    <><b>Workstation Lock:</b> When the status badge turns <b style={{ color: isDark ? '#4ade80' : '#15803d' }}>AGENT CONNECTED</b> inside the ExamProctor window, click the start button below.</>,
  ],
  linux: [
    <><b>Install Once:</b> Install the native <code>.deb</code> / <code>.rpm</code> ExamProctor package via <b>Install ExamProctor</b> (this also registers the <code>examproctor-recovery</code> systemd daemon).</>,
    <><b>Launch ExamProctor App:</b> Click <b>Launch ExamProctor App</b> above to open your session inside the embedded Chromium kiosk window via <code>examproctor://</code> (or open the downloaded <code>.examproctor</code> launch file).</>,
    <><b>Session Type:</b> Both Xorg and Wayland desktops are supported; Xorg provides strict active-window verification alongside fullscreen multi-monitor curtains.</>,
    <><b>Workstation Lock:</b> When the status badge turns <b style={{ color: isDark ? '#4ade80' : '#15803d' }}>AGENT CONNECTED</b>, click the start button below to begin.</>,
  ],
}[os]);

const RULES = [
  ['Fullscreen lockdown', 'The exam runs in fullscreen. Leaving fullscreen, switching tabs or windows is logged instantly.'],
  ['No external content', 'Pasting (Ctrl+V / Win+V), dropping files, and developer tools are disabled and reported.'],
  ['Server-controlled timer', 'Your time is kept by the server. Reloading the page does not reset it; work auto-submits when time ends.'],
  ['Autosave', 'Your files are saved to the server every few seconds and on every run.'],
  ['Single session', 'Logging in from another computer or window closes this session and alerts the invigilator.'],
  ['Viva & submission', 'Pausing uses the Viva Start password; resuming uses the Viva End password and final submission uses the finish password.'],
];

export default function PreExamBriefing({ state, agentOnline, agentSanitized = true, connected, onStarted, onLogout }) {
  useBranding();
  const [busy, setBusy] = useState(false);
  const [launching, setLaunching] = useState(null); // 'uri' | 'file' | null
  const [launchNotice, setLaunchNotice] = useState('');
  const [showInstructions, setShowInstructions] = useState(true);
  const [error, setError] = useState('');
  const [permStatus, setPermStatus] = useState(null);
  const [permBusy, setPermBusy] = useState(false);
  const slot = state.slot || {};
  const needAgent = !!slot.require_agent;
  const detected = detectPlatform();
  const { isStudentNative } = detectNativeRuntime();
  const unsupportedDevice = detected === 'unsupported';
  const [os, setOs] = useState(unsupportedDevice ? 'windows' : detected);
  const needCam = slot.enable_camera_proctoring !== false;
  const needMic = !!slot.audio_proctoring;

  useEffect(() => {
    if (!isStudentNative) return undefined;
    let cancelled = false;
    checkDesktopPermissions({ requireAgent: needAgent, needCamera: needCam, needMic })
      .then((res) => { if (!cancelled) setPermStatus(res); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [isStudentNative, needAgent, needCam, needMic]);
  const [theme, setTheme] = useState(() => {
    if (typeof window !== 'undefined') {
      const stored = localStorage.getItem('uai_theme');
      if (stored === 'dark' || stored === 'light') return stored;
    }
    return 'light';
  });

  const isDark = theme === 'dark';

  useEffect(() => {
    try { localStorage.setItem('uai_theme', theme); } catch { /* ignore */ }
    if (typeof document !== 'undefined') {
      document.body.classList.remove('theme-dark', 'theme-light', 'theme-contrast');
      document.body.classList.add(`theme-${theme}`);
      document.documentElement.setAttribute('data-theme', theme);
    }
    syncDesktopChrome({
      theme,
      bg: theme === 'dark' ? '#0f172a' : '#f8fafc',
      bgCss: '',
      border: theme === 'dark' ? '#334155' : '#e2e8f0',
      text: theme === 'dark' ? '#f1f5f9' : '#0f172a',
      muted: theme === 'dark' ? '#94a3b8' : '#64748b',
      iconColor: theme === 'dark' ? '#94a3b8' : '#64748b',
      subtitle: 'Pre-Exam Briefing',
      online: !!connected,
    });
  }, [theme, connected]);

  const cycleTheme = () => {
    setTheme((prev) => (prev === 'light' ? 'dark' : 'light'));
  };

  const handleLaunchApp = async () => {
    setError('');
    setLaunchNotice('');
    setLaunching('uri');
    try {
      const res = await studentApi.issueLaunchTicket();
      if (res?.launch_uri) {
        setLaunchNotice('Opening ExamProctor desktop runtime… Accept the browser prompt if asked, or use the .examproctor launch file.');
        window.location.assign(res.launch_uri);
      }
    } catch (e) {
      setError(`Could not issue launch ticket: ${e.message}`);
    } finally {
      setLaunching(null);
    }
  };

  const handleDownloadLaunchFile = async () => {
    setError('');
    setLaunchNotice('');
    setLaunching('file');
    try {
      await studentApi.downloadLaunchFile();
    } catch (e) {
      setError(`Download failed: ${e.message}`);
    } finally {
      setLaunching(null);
    }
  };

  const begin = async () => {
    setError('');
    setBusy(true);
    try {
      if (isStudentNative) {
        let perms = await checkDesktopPermissions({ requireAgent: needAgent, needCamera: needCam, needMic });
        if (!perms.requiredReady) {
          perms = await requestDesktopPermissions({ kind: 'all', requireAgent: needAgent, needCamera: needCam, needMic });
          setPermStatus(perms);
          if (!perms.requiredReady) {
            throw new Error(`Please grant required OS permissions first: ${perms.requiredMissing.map((k) => PERMISSION_LABELS[k] || k).join(', ')}`);
          }
        }
        if ((needCam && perms.media?.hasVideoInput) || (needMic && perms.media?.hasAudioInput)) {
          const warm = await warmMediaStreams({
            video: needCam && perms.media?.hasVideoInput,
            audio: needMic && perms.media?.hasAudioInput,
          });
          if (!warm.ok) {
            throw new Error(`Camera/Microphone permission is required before starting: ${warm.error}`);
          }
        }
      }
      const el = document.documentElement;
      const requestFs = el.requestFullscreen || el.webkitRequestFullscreen;
      const isMacNativeShell =
        typeof window !== 'undefined' &&
        window.ExamProctorShell?.isNative &&
        typeof navigator !== 'undefined' &&
        /Mac/i.test(navigator.userAgent || '');
      if (!isMacNativeShell && !document.fullscreenElement && requestFs) {
        // Never let a browser that stalls the fullscreen promise block the exam start; the lockdown overlay re-requests it.
        await Promise.race([
          Promise.resolve(requestFs.call(el)).catch(() => {}),
          new Promise((resolve) => setTimeout(resolve, 1500)),
        ]);
      }
      voiceAnnouncer.unlockAudio();
      const st = await studentApi.start(detectVirtualMachine());
      voiceAnnouncer.announceExamStart(slot.exam_title || 'examination');
      onStarted(st);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="stu-center stu-briefing-bg" style={{ overflowY: 'auto' }}>
      <div className="stu-card" style={{ width: '100%', maxWidth: 780 }}>
        <div className="stu-brief-head">
          <ExamLogo size={36} showText isLight={!isDark} />
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <button
              type="button"
              className="stu-btn stu-btn-ghost sm"
              onClick={cycleTheme}
              title={`Current theme: ${isDark ? 'Dark' : 'Light'}. Click to toggle.`}
              style={{ fontSize: '0.74rem', padding: '4px 8px' }}
            >
              {isDark ? <Moon size={13} color="#60a5fa" /> : <Sun size={13} color="#f59e0b" />}
              {' '}{isDark ? 'Dark' : 'Light'}
            </button>
            <span className="stu-chip"><Shield size={14} /> LOCKDOWN PORTAL</span>
          </div>
        </div>

        <h2 style={{ fontSize: '1.35rem', margin: '4px 0 2px' }}>{slot.exam_title}</h2>
        <div className="stu-muted" style={{ marginBottom: 16 }}>
          {slot.subject_code ? `${slot.subject_code} · ` : ''}{slot.subject_name} {slot.faculty_in_charge ? `· Faculty in charge: ${slot.faculty_in_charge}` : ''}
        </div>

        <div className="stu-grid4">
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            {state.profile_pic_b64 ? (
              <img src={state.profile_pic_b64} alt={state.full_name} style={{ width: 34, height: 34, borderRadius: '50%', objectFit: 'cover', border: '1.5px solid #38bdf8', flexShrink: 0 }} />
            ) : (
              <span style={{ width: 34, height: 34, borderRadius: '50%', background: 'linear-gradient(135deg, #2563eb, #0284c7)', color: '#fff', fontWeight: 800, fontSize: '.76rem', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                {(state.full_name || state.roll_number || 'S').slice(0, 2).toUpperCase()}
              </span>
            )}
            <div style={{ minWidth: 0 }}><span>Candidate</span><b style={{ display: 'block', overflowWrap: 'anywhere' }}>{state.full_name}</b></div>
          </div>
          <div><span>Roll number</span><b className="mono" style={{ color: isDark ? '#38bdf8' : '#0284c7' }}>{state.roll_number}</b></div>
          <div><span>Question set</span><b style={{ color: isDark ? '#34d399' : '#059669' }}>{state.assigned_set?.replace('_', ' ')}</b></div>
          <div><span>Duration</span><b style={{ color: isDark ? '#fbbf24' : '#b45309' }}><Clock size={13} /> {Math.round((state.timing?.total_seconds || (slot.duration_mins ? slot.duration_mins * 60 : 0)) / 60)} min</b></div>
        </div>

        {slot.instructions && <div className="stu-instructions">{slot.instructions}</div>}

        <h4 className="stu-h4">Examination rules</h4>
        <div className="stu-rules">
          {RULES.map(([t, d]) => (
            <div key={t}><CheckCircle size={15} color="#10b981" /><span><b>{t}:</b> {d}</span></div>
          ))}
        </div>

        <div className={`stu-agent ${agentOnline ? 'ok' : needAgent ? 'bad' : ''}`}>
          <div style={{ flex: 1 }}>
            <div className="stu-agent-title">
              <Lock size={15} /> {isStudentNative ? 'ExamProctor Security Runtime' : 'Security Agent & Kiosk Launcher'}
              {agentOnline ? (
                <span className="stu-pill ok"><Shield size={12} /> AGENT CONNECTED</span>
              ) : needAgent ? (
                <span className="stu-pill bad"><ShieldAlert size={12} /> {isStudentNative ? 'CONNECTING SECURITY DAEMON…' : 'REQUIRED — NOT RUNNING'}</span>
              ) : (
                <span className="stu-pill">OPTIONAL</span>
              )}
            </div>
            {!isStudentNative && (
              <>
                <div style={{ display: 'flex', gap: 6, marginTop: 8, flexWrap: 'wrap' }} role="tablist" aria-label="Operating system">
                  {Object.entries(PLATFORM_META).map(([id, meta]) => (
                    <button
                      key={id}
                      type="button"
                      role="tab"
                      aria-selected={os === id}
                      className={`stu-btn sm ${os === id ? 'stu-btn-primary' : 'stu-btn-ghost'}`}
                      onClick={() => setOs(id)}
                    >
                      {meta.label}{detected === id ? ' (this device)' : ''}
                    </button>
                  ))}
                </div>
                <div className="stu-muted" style={{ fontSize: '.78rem', marginTop: 6 }}>
                  {AGENT_BLURB[os]}
                </div>
              </>
            )}
            {isStudentNative && (
              <div className="stu-muted" style={{ fontSize: '.78rem', marginTop: 6 }}>
                Fullscreen lockdown, background application protection, and multi-monitor isolation are active inside this ExamProctor window.
                {permStatus && !permStatus.requiredReady && (
                  <div style={{ marginTop: 8, padding: '8px 10px', borderRadius: 8, background: 'rgba(245, 158, 11, 0.14)', border: '1px solid rgba(245, 158, 11, 0.45)', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }}>
                    <span style={{ color: isDark ? '#fbbf24' : '#b45309', fontWeight: 600 }}>
                      Permissions needed before start: {permStatus.requiredMissing.map((k) => PERMISSION_LABELS[k] || k).join(', ')}
                    </span>
                    <button
                      type="button"
                      className="stu-btn sm stu-btn-primary"
                      disabled={permBusy}
                      onClick={async () => {
                        setPermBusy(true);
                        try {
                          const updated = await requestDesktopPermissions({ kind: 'all', requireAgent: needAgent, needCamera: needCam, needMic });
                          setPermStatus(updated);
                        } finally {
                          setPermBusy(false);
                        }
                      }}
                    >
                      {permBusy ? 'Requesting…' : 'Grant Permissions'}
                    </button>
                  </div>
                )}
              </div>
            )}
            {unsupportedDevice && (
              <div className="stu-muted" style={{ fontSize: '.78rem', marginTop: 6, color: '#f87171' }}>
                Phones, tablets, and Chromebooks are strictly prohibited. Examinations must be taken on an authorized Windows, macOS, or Linux computer.
              </div>
            )}
          </div>
          {!isStudentNative && (
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
              <button
                type="button"
                className="stu-btn stu-btn-primary"
                disabled={launching !== null}
                onClick={handleLaunchApp}
                title="Open directly inside the installed ExamProctor application"
              >
                {launching === 'uri' ? <Loader2 size={14} className="spin" /> : <Play size={14} />}
                {launching === 'uri' ? 'Preparing…' : 'Launch ExamProctor App'}
              </button>
              <a
                className="stu-btn stu-btn-ghost"
                href={studentApi.installerUrl(os)}
                download
                onClick={async (e) => {
                  e.preventDefault();
                  setError('');
                  try {
                    const fn = await studentApi.downloadInstaller(os);
                    setLaunchNotice(`Downloading ${fn}… Run the installer, then click Launch ExamProctor App.`);
                  } catch (err) {
                    setError(err?.message || 'Installer download failed.');
                  }
                }}
                title="Download and install the native ExamProctor desktop application"
              >
                <Download size={14} /> Install ExamProctor
              </a>
              {os === 'macos' && (
                <>
                  <a
                    className="stu-btn stu-btn-ghost"
                    href={studentApi.installerUrl('macos', 'arm64')}
                    download
                    onClick={async (e) => {
                      e.preventDefault();
                      setError('');
                      try {
                        const fn = await studentApi.downloadInstaller('macos', 'arm64');
                        setLaunchNotice(`Downloading ${fn} (Apple Silicon M1–M4)…`);
                      } catch (err) {
                        setError(err?.message || 'Installer download failed.');
                      }
                    }}
                  >
                    <Download size={14} /> Mac Apple Silicon (.pkg)
                  </a>
                  <a
                    className="stu-btn stu-btn-ghost"
                    href={studentApi.installerUrl('macos', 'x86_64')}
                    download
                    onClick={async (e) => {
                      e.preventDefault();
                      setError('');
                      try {
                        const fn = await studentApi.downloadInstaller('macos', 'x86_64');
                        setLaunchNotice(`Downloading ${fn} (Intel Mac)…`);
                      } catch (err) {
                        setError(err?.message || 'Installer download failed.');
                      }
                    }}
                  >
                    <Download size={14} /> Mac Intel (.pkg)
                  </a>
                </>
              )}
              <button
                type="button"
                className="stu-btn stu-btn-ghost"
                disabled={launching !== null}
                onClick={handleDownloadLaunchFile}
                title="Signed fallback .examproctor launch file"
              >
                {launching === 'file' ? <Loader2 size={14} className="spin" /> : <FileText size={14} />}
                {launching === 'file' ? 'Downloading…' : 'Download .examproctor'}
              </button>
            </div>
          )}
        </div>
        {launchNotice && (
          <div style={{ marginTop: 10, padding: '10px 12px', borderRadius: 10, background: isDark ? 'rgba(59, 130, 246, 0.14)' : '#eff6ff', border: '1px solid rgba(59, 130, 246, 0.35)', fontSize: '.82rem', color: isDark ? '#93c5fd' : '#1d4ed8' }}>
            {launchNotice}
          </div>
        )}

        {/* Step-by-step launcher instructions (external browsers only) */}
        {!isStudentNative && (
          <div className="stu-steps-box">
            <button
              type="button"
              onClick={() => setShowInstructions((v) => !v)}
              aria-expanded={showInstructions}
              style={{ width: '100%', background: 'none', border: 'none', padding: 0, display: 'flex', justifyContent: 'space-between', alignItems: 'center', cursor: 'pointer', userSelect: 'none', textAlign: 'left' }}
            >
              <span style={{ fontSize: '.84rem', fontWeight: 600, color: isDark ? '#38bdf8' : '#0284c7', display: 'flex', alignItems: 'center', gap: 6 }}>
                <HelpCircle size={15} /> Step-by-Step Instructions: How to Run the Kiosk Launcher
              </span>
              {showInstructions ? <ChevronUp size={16} color={isDark ? '#94a3b8' : '#64748b'} /> : <ChevronDown size={16} color={isDark ? '#94a3b8' : '#64748b'} />}
            </button>

            {showInstructions && (
              <div style={{ marginTop: 10, fontSize: '.78rem', lineHeight: '1.5' }}>
                <div style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '8px 12px', alignItems: 'start' }}>
                  {stepsFor(os, state.roll_number, isDark).map((step, i) => (
                    <React.Fragment key={i}>
                      <span style={{ background: '#0284c7', color: '#fff', borderRadius: '50%', width: 18, height: 18, display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontSize: '.7rem', fontWeight: 'bold' }}>{i + 1}</span>
                      <div>{step}</div>
                    </React.Fragment>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {error && <div className="stu-alert"><ShieldAlert size={18} /><span>{error}</span></div>}

        <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginTop: 14, flexWrap: 'wrap' }}>
          <button className="stu-btn stu-btn-ghost" onClick={onLogout} title="Sign out"><LogOut size={15} /></button>
          <span className="stu-muted" style={{ fontSize: '.75rem', display: 'flex', alignItems: 'center', gap: 6 }}>
            {connected ? <><Wifi size={14} color="#10b981" /> Connected to exam server</> : <><WifiOff size={14} color="#f87171" /> Connecting…</>}
          </span>
          <button className="stu-btn stu-btn-primary stu-btn-lg" style={{ flex: 1 }} disabled={busy || (needAgent && !agentOnline) || (needAgent && !agentSanitized)} onClick={begin}>
            <Play size={16} fill="#fff" /> {needAgent && !agentOnline ? 'WAITING FOR SECURITY AGENT…' : needAgent && !agentSanitized ? 'TERMINATING BACKGROUND APPS…' : busy ? 'STARTING…' : 'ENTER LOCKDOWN & BEGIN EXAMINATION'}
          </button>
        </div>
      </div>
    </div>
  );
}
