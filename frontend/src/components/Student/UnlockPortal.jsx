import React, { useState } from 'react';
import {
  User,
  Mail,
  Lock,
  Eye,
  EyeOff,
  AlertCircle,
  CheckCircle2,
  Download,
  ArrowLeft,
  ArrowRight,
  ShieldCheck,
  Terminal,
  HardDrive,
  Copy,
  Check,
  RotateCcw,
  KeyRound
} from 'lucide-react';
import ExamLogo from '../Common/ExamLogo';
import { useBranding } from '../../hooks/useBranding';
import { unlockApi, studentApi } from '../../services/api';

export default function UnlockPortal() {
  const { branding } = useBranding();
  const [uuid, setUuid] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [verifiedData, setVerifiedData] = useState(null);
  const [copiedCmd, setCopiedCmd] = useState(false);

  const navigateTo = (path) => {
    if (window.history && window.history.pushState) {
      window.history.pushState({}, '', path);
      window.dispatchEvent(new PopStateEvent('popstate'));
    } else {
      window.location.href = path;
    }
  };

  const handleVerify = async (e) => {
    e.preventDefault();
    setError(null);
    if (!uuid.trim()) {
      setError('Please provide your Student UUID / Roll Number.');
      return;
    }
    if (!email.trim()) {
      setError('Please provide your registered Gmail / Email address.');
      return;
    }
    if (!password) {
      setError('Please provide your student password.');
      return;
    }

    setLoading(true);
    try {
      const res = await unlockApi.verify(uuid.trim(), email.trim(), password);
      setVerifiedData(res);
    } catch (err) {
      setError(err.message || 'Verification failed. Please check your credentials.');
    } finally {
      setLoading(false);
    }
  };

  const handleCopyCommand = async () => {
    const cmd = 'ExamProctor --restore';
    let ok = false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(cmd);
        ok = true;
      }
    } catch {
      /* fallback below */
    }
    if (!ok) {
      try {
        const ta = document.createElement('textarea');
        ta.value = cmd;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        ok = document.execCommand('copy');
        document.body.removeChild(ta);
      } catch {
        /* ignore */
      }
    }
    if (ok) {
      setCopiedCmd(true);
      setTimeout(() => setCopiedCmd(false), 2000);
    }
  };

  const portalTitle = (branding?.portal_title || 'Online Examination System').trim();
  const brandName = (branding?.institution_name || '').trim();
  const shortBrand = (branding?.short_name || 'EXAM').trim();

  return (
    <div className="rec-root">
      <style>{`
        .rec-root {
          height: 100vh;
          min-height: 100vh;
          overflow: hidden;
          display: grid;
          grid-template-columns: 1.1fr 1fr;
          grid-template-rows: minmax(0, 1fr);
          background: #f8fafc;
          font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
          color: #0f172a;
        }
        @media (max-width: 960px) {
          .rec-root {
            grid-template-columns: 1fr;
          }
          .rec-hero {
            display: none !important;
          }
        }
        .rec-hero {
          background: linear-gradient(150deg, #0b132b 0%, #172554 40%, #1e3a8a 70%, #0284c7 100%);
          color: #ffffff;
          padding: 60px;
          display: flex;
          flex-direction: column;
          justify-content: space-between;
          position: relative;
          overflow: hidden;
        }
        .rec-hero::before {
          content: '';
          position: absolute;
          top: -100px;
          right: -100px;
          width: 400px;
          height: 400px;
          background: radial-gradient(circle, rgba(56, 189, 248, 0.15) 0%, transparent 70%);
          border-radius: 50%;
          pointer-events: none;
        }
        .rec-panel {
          display: flex;
          flex-direction: column;
          min-height: 0;
          height: 100%;
          padding: 40px 24px;
          background: radial-gradient(800px 500px at 70% 30%, #eff6ff 0%, #f8fafc 100%);
          overflow-y: auto;
        }
        .rec-card {
          margin: auto;
          width: 100%;
          max-width: 520px;
          background: #ffffff;
          border-radius: 18px;
          border: 1px solid #e2e8f0;
          box-shadow: 0 25px 40px -15px rgba(15, 23, 42, 0.08), 0 8px 16px -6px rgba(15, 23, 42, 0.04);
          padding: 36px;
          transition: all 0.2s ease;
        }
        .rec-field-label {
          display: flex;
          align-items: center;
          justify-content: space-between;
          font-size: 0.8rem;
          font-weight: 700;
          color: #334155;
          margin-bottom: 7px;
          text-transform: uppercase;
          letter-spacing: 0.04em;
        }
        .rec-input-box {
          display: flex;
          align-items: center;
          border: 1.5px solid #cbd5e1;
          border-radius: 10px;
          background: #ffffff;
          transition: all 0.18s ease;
          overflow: hidden;
        }
        .rec-input-box:focus-within {
          border-color: #2563eb;
          box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.14);
        }
        .rec-input-icon {
          padding: 0 12px 0 14px;
          color: #64748b;
          display: flex;
          align-items: center;
        }
        .rec-input {
          flex: 1;
          min-width: 0;
          border: none;
          outline: none;
          background: transparent;
          padding: 12px 14px 12px 0;
          font-size: 0.92rem;
          color: #0f172a;
          font-family: inherit;
        }
        .rec-input::placeholder {
          color: #94a3b8;
        }
        .rec-btn-primary {
          width: 100%;
          height: 48px;
          background: linear-gradient(135deg, #2563eb 0%, #1d4ed8 100%);
          border: none;
          border-radius: 10px;
          color: #ffffff;
          font-size: 0.95rem;
          font-weight: 700;
          cursor: pointer;
          display: flex;
          align-items: center;
          justify-content: center;
          gap: 8px;
          transition: all 0.2s ease;
          box-shadow: 0 4px 12px rgba(37, 99, 235, 0.25);
        }
        .rec-btn-primary:hover:not(:disabled) {
          background: linear-gradient(135deg, #1d4ed8 0%, #1e40af 100%);
          box-shadow: 0 6px 16px rgba(37, 99, 235, 0.35);
          transform: translateY(-1px);
        }
        .rec-btn-primary:active:not(:disabled) {
          transform: translateY(0);
        }
        .rec-btn-primary:disabled {
          opacity: 0.65;
          cursor: not-allowed;
          box-shadow: none;
        }
        .rec-os-card {
          border: 1.5px solid #e2e8f0;
          border-radius: 12px;
          padding: 16px;
          background: #ffffff;
          transition: all 0.2s ease;
          display: flex;
          flex-direction: column;
          gap: 10px;
        }
        .rec-os-card:hover {
          border-color: #93c5fd;
          box-shadow: 0 10px 18px -4px rgba(37, 99, 235, 0.08);
          transform: translateY(-2px);
        }
        .rec-badge-pill {
          font-size: 0.68rem;
          font-weight: 800;
          letter-spacing: 0.06em;
          text-transform: uppercase;
          padding: 3px 8px;
          border-radius: 20px;
        }
      `}</style>

      {/* Left Column: Hero Art Panel */}
      <div className="rec-hero">
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 24 }}>
            <ExamLogo size={52} showText isLight={false} />
          </div>

          <div
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 8,
              background: 'rgba(255, 255, 255, 0.14)',
              padding: '6px 14px',
              borderRadius: 30,
              fontSize: '.78rem',
              fontWeight: 700,
              letterSpacing: '0.06em',
              textTransform: 'uppercase',
              color: '#7dd3fc',
              marginBottom: 16,
              border: '1px solid rgba(125, 211, 252, 0.25)',
            }}
          >
            <ShieldCheck size={15} /> System Restoration & Recovery
          </div>

          <h1
            style={{
              fontSize: '2.4rem',
              fontWeight: 900,
              lineHeight: 1.2,
              letterSpacing: '-0.02em',
              margin: '0 0 16px',
            }}
          >
            Workstation Recovery Portal
          </h1>

          <p style={{ fontSize: '1rem', color: '#bae6fd', lineHeight: 1.6, maxWidth: 520, margin: '0 0 32px' }}>
            Restores system shortcuts, Dock/taskbar, Explorer/WindowManager settings, trackpad gestures, and audio/Bluetooth settings across Windows, macOS, and Linux once your exam is completed.
          </p>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 16, maxWidth: 520 }}>
            <div style={{ display: 'flex', gap: 14, alignItems: 'flex-start' }}>
              <div
                style={{
                  width: 32,
                  height: 32,
                  borderRadius: '50%',
                  background: 'rgba(56, 189, 248, 0.18)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  color: '#38bdf8',
                  flexShrink: 0,
                  marginTop: 2,
                }}
              >
                <KeyRound size={17} />
              </div>
              <div>
                <div style={{ fontWeight: 700, fontSize: '.92rem', color: '#ffffff' }}>
                  Persistent Academic Authentication
                </div>
                <div style={{ fontSize: '.82rem', color: '#93c5fd', lineHeight: 1.45 }}>
                  Authenticates with your university UUID / Roll Number and password, valid even after exam slots conclude.
                </div>
              </div>
            </div>

            <div style={{ display: 'flex', gap: 14, alignItems: 'flex-start' }}>
              <div
                style={{
                  width: 32,
                  height: 32,
                  borderRadius: '50%',
                  background: 'rgba(52, 211, 153, 0.18)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  color: '#34d399',
                  flexShrink: 0,
                  marginTop: 2,
                }}
              >
                <HardDrive size={17} />
              </div>
              <div>
                <div style={{ fontWeight: 700, fontSize: '.92rem', color: '#ffffff' }}>
                  Complete System Normalization
                </div>
                <div style={{ fontSize: '.82rem', color: '#93c5fd', lineHeight: 1.45 }}>
                  Restores Explorer/Dock, Task Manager, Alt+Tab/Cmd+Tab, system shortcuts, trackpad gestures, and audio/Bluetooth state via the privileged recovery daemon.
                </div>
              </div>
            </div>

            <div style={{ display: 'flex', gap: 14, alignItems: 'flex-start' }}>
              <div
                style={{
                  width: 32,
                  height: 32,
                  borderRadius: '50%',
                  background: 'rgba(168, 85, 247, 0.18)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  color: '#c084fc',
                  flexShrink: 0,
                  marginTop: 2,
                }}
              >
                <Terminal size={17} />
              </div>
              <div>
                <div style={{ fontWeight: 700, fontSize: '.92rem', color: '#ffffff' }}>
                  Native Service &amp; Daemon Recovery
                </div>
                <div style={{ fontSize: '.82rem', color: '#93c5fd', lineHeight: 1.45 }}>
                  Works with the Windows LocalSystem Service and macOS/Linux recovery daemon via <code>ExamProctor --restore</code> or deep link.
                </div>
              </div>
            </div>
          </div>
        </div>

        <div
          style={{
            paddingTop: 24,
            borderTop: '1px solid rgba(255, 255, 255, 0.12)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            fontSize: '.78rem',
            color: '#93c5fd',
          }}
        >
          <span>{brandName ? `${brandName} • ${portalTitle}` : portalTitle}</span>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <ShieldCheck size={14} color="#34d399" /> Official Recovery Portal
          </span>
        </div>
      </div>

      {/* Right Column: Interactive Card */}
      <div className="rec-panel">
        <div className="rec-card">
          {error && (
            <div
              style={{
                display: 'flex',
                alignItems: 'flex-start',
                gap: 10,
                padding: '12px 14px',
                background: '#fef2f2',
                border: '1px solid #fecaca',
                borderRadius: 10,
                color: '#991b1b',
                fontSize: '.85rem',
                marginBottom: 20,
                lineHeight: 1.45,
              }}
            >
              <AlertCircle size={18} style={{ flexShrink: 0, marginTop: 1 }} />
              <span>{error}</span>
            </div>
          )}

          {!verifiedData ? (
            /* --- STATE 1: Identity Verification Form --- */
            <div>
              <div style={{ marginBottom: 24, textAlign: 'left' }}>
                <div
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 6,
                    padding: '4px 10px',
                    borderRadius: 20,
                    background: '#eff6ff',
                    color: '#2563eb',
                    fontSize: '.75rem',
                    fontWeight: 700,
                    marginBottom: 10,
                  }}
                >
                  <KeyRound size={13} /> CANDIDATE IDENTITY VERIFICATION
                </div>
                <h2 style={{ fontSize: '1.5rem', fontWeight: 800, color: '#0f172a', margin: '0 0 6px' }}>
                  Verify Your Identity
                </h2>
                <p style={{ fontSize: '.85rem', color: '#64748b', margin: 0, lineHeight: 1.5 }}>
                  Provide your persistent student credentials to unlock native ExamProctor workstation restoration.
                </p>
              </div>

              <form onSubmit={handleVerify} style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
                {/* Field 1: Roll Number / UUID */}
                <div>
                  <div className="rec-field-label">
                    <span>1. Roll Number / Student UUID</span>
                    <span style={{ color: '#2563eb', fontSize: '.7rem' }}>REQUIRED</span>
                  </div>
                  <div className="rec-input-box">
                    <span className="rec-input-icon"><User size={16} /></span>
                    <input
                      type="text"
                      required
                      autoFocus
                      value={uuid}
                      onChange={(e) => setUuid(e.target.value)}
                      placeholder={`e.g. ${shortBrand}2026001`}
                      className="rec-input mono"
                    />
                  </div>
                </div>

                {/* Field 2: Gmail / University Email */}
                <div>
                  <div className="rec-field-label">
                    <span>2. Registered Email</span>
                    <span style={{ color: '#64748b', fontSize: '.7rem' }}>GMAIL / INSTITUTION</span>
                  </div>
                  <div className="rec-input-box">
                    <span className="rec-input-icon"><Mail size={16} /></span>
                    <input
                      type="email"
                      required
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="e.g. student@institution.edu"
                      className="rec-input"
                    />
                  </div>
                </div>

                {/* Field 3: Password */}
                <div>
                  <div className="rec-field-label">
                    <span>3. Password</span>
                    <span style={{ color: '#64748b', fontSize: '.7rem' }}>CANDIDATE PASSWORD</span>
                  </div>
                  <div className="rec-input-box">
                    <span className="rec-input-icon"><Lock size={16} /></span>
                    <input
                      type={showPassword ? 'text' : 'password'}
                      required
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Enter your student password"
                      className="rec-input"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword((v) => !v)}
                      style={{
                        background: 'none',
                        border: 'none',
                        color: '#64748b',
                        cursor: 'pointer',
                        padding: '0 14px',
                        display: 'flex',
                        alignItems: 'center',
                      }}
                      title={showPassword ? 'Hide password' : 'Show password'}
                    >
                      {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                    </button>
                  </div>
                </div>

                <button type="submit" disabled={loading} className="rec-btn-primary" style={{ marginTop: 6 }}>
                  {loading ? (
                    'Verifying Credentials…'
                  ) : (
                    <>
                      <span>Verify Credentials & Unlock Scripts</span>
                      <ArrowRight size={17} />
                    </>
                  )}
                </button>

                <div style={{ textAlign: 'center', marginTop: 4 }}>
                  <button
                    type="button"
                    onClick={() => navigateTo('/')}
                    style={{
                      background: 'none',
                      border: 'none',
                      color: '#475569',
                      cursor: 'pointer',
                      fontSize: '.85rem',
                      fontWeight: 600,
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 6,
                    }}
                  >
                    <ArrowLeft size={15} /> Return to Student Examination Login
                  </button>
                </div>
              </form>

              <div
                style={{
                  marginTop: 20,
                  padding: '12px 14px',
                  borderRadius: 12,
                  background: '#f8fafc',
                  border: '1px solid #e2e8f0',
                }}
              >
                <div style={{ fontSize: '.78rem', fontWeight: 700, color: '#0f172a', marginBottom: 4 }}>
                  Emergency Standalone Restore Scripts (.bat / .sh)
                </div>
                <p style={{ margin: '0 0 10px', fontSize: '.74rem', color: '#64748b', lineHeight: 1.4 }}>
                  If ExamProctor exited unexpectedly or was uninstalled and left Explorer, Dock, shortcuts, Trackpad, Audio, or Bluetooth restricted, download and run the offline recovery script:
                </p>
                <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                  <a
                    href={studentApi.restoreScriptUrl('windows')}
                    download="ExamProctor_Restore_Windows.bat"
                    onClick={(e) => {
                      e.preventDefault();
                      setError('');
                      studentApi.downloadRestoreScript('windows').catch((err) => setError(err?.message || 'Download failed'));
                    }}
                    style={{
                      padding: '7px 12px',
                      background: '#ffffff',
                      border: '1px solid #cbd5e1',
                      borderRadius: 8,
                      color: '#0f172a',
                      fontSize: '.76rem',
                      fontWeight: 700,
                      textDecoration: 'none',
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 5,
                    }}
                  >
                    <Download size={13} /> Windows Restore (.bat)
                  </a>
                  <a
                    href={studentApi.restoreScriptUrl('macos')}
                    download="ExamProctor_Restore_macOS.sh"
                    onClick={(e) => {
                      e.preventDefault();
                      setError('');
                      studentApi.downloadRestoreScript('macos').catch((err) => setError(err?.message || 'Download failed'));
                    }}
                    style={{
                      padding: '7px 12px',
                      background: '#ffffff',
                      border: '1px solid #cbd5e1',
                      borderRadius: 8,
                      color: '#0f172a',
                      fontSize: '.76rem',
                      fontWeight: 700,
                      textDecoration: 'none',
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 5,
                    }}
                  >
                    <Download size={13} /> macOS Restore (.sh)
                  </a>
                </div>
              </div>
            </div>
          ) : (
            /* --- STATE 2: Verified State & Download Hub --- */
            <div>
              {/* Verified Header Badge */}
              <div
                style={{
                  background: 'linear-gradient(135deg, #f0fdf4 0%, #ecfdf5 100%)',
                  border: '1.5px solid #86efac',
                  borderRadius: 14,
                  padding: '16px',
                  marginBottom: 20,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 14,
                }}
              >
                <div
                  style={{
                    width: 42,
                    height: 42,
                    borderRadius: '50%',
                    background: '#22c55e',
                    color: '#ffffff',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    flexShrink: 0,
                    boxShadow: '0 4px 10px rgba(34, 197, 94, 0.3)',
                  }}
                >
                  <CheckCircle2 size={24} />
                </div>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 4 }}>
                    <span
                      style={{
                        background: '#dcfce7',
                        color: '#15803d',
                        fontSize: '.68rem',
                        fontWeight: 800,
                        padding: '2px 8px',
                        borderRadius: 12,
                        textTransform: 'uppercase',
                        letterSpacing: '0.04em',
                      }}
                    >
                      Student Identity Verified
                    </span>
                    <span
                      style={{
                        background: '#e0f2fe',
                        color: '#0369a1',
                        fontSize: '.68rem',
                        fontWeight: 800,
                        padding: '2px 8px',
                        borderRadius: 12,
                      }}
                    >
                      {verifiedData.student?.roll_number}
                    </span>
                  </div>
                  <div style={{ fontWeight: 800, color: '#14532d', fontSize: '1.05rem', marginBottom: 2 }}>
                    {verifiedData.student?.full_name || 'Verified Student'}
                  </div>
                  <div style={{ fontSize: '.8rem', color: '#166534', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    {verifiedData.student?.department || brandName} • {verifiedData.student?.year || 'Academic'}
                  </div>
                </div>
              </div>

              <div style={{ marginBottom: 16 }}>
                <h3 style={{ fontSize: '1.05rem', fontWeight: 800, color: '#0f172a', margin: '0 0 4px' }}>
                  Native App Workstation Recovery
                </h3>
                <p style={{ fontSize: '.82rem', color: '#64748b', margin: 0 }}>
                  Trigger your installed ExamProctor recovery daemon to restore normal workstation behavior:
                </p>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: 12, marginBottom: 20 }}>
                {/* 1. One-Click Native App Recovery */}
                <div className="rec-os-card">
                  <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }}>
                    <div style={{ display: 'flex', gap: 12, minWidth: 0, flex: '1 1 200px' }}>
                      <div
                        style={{
                          width: 38,
                          height: 38,
                          borderRadius: 10,
                          background: '#eff6ff',
                          color: '#2563eb',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          flexShrink: 0,
                        }}
                      >
                        <HardDrive size={20} />
                      </div>
                      <div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                          <span style={{ fontWeight: 700, fontSize: '.9rem', color: '#0f172a' }}>
                            One-Click App Recovery
                          </span>
                          <span className="rec-badge-pill" style={{ background: '#dbeafe', color: '#1e40af' }}>
                            RECOMMENDED
                          </span>
                        </div>
                        <p style={{ margin: '3px 0 0', fontSize: '.78rem', color: '#64748b', lineHeight: 1.4 }}>
                          Invokes the installed privileged ExamProctor daemon on Windows, macOS, or Linux with zero terminal commands.
                        </p>
                      </div>
                    </div>
                    <a
                      href="examproctor://restore"
                      style={{
                        padding: '8px 14px',
                        background: '#2563eb',
                        color: '#ffffff',
                        borderRadius: 8,
                        fontSize: '.8rem',
                        fontWeight: 700,
                        textDecoration: 'none',
                        display: 'flex',
                        alignItems: 'center',
                        gap: 6,
                        flexShrink: 0,
                      }}
                    >
                      <ShieldCheck size={15} /> Launch Recovery
                    </a>
                  </div>
                  <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', fontSize: '.74rem', color: '#475569', background: '#f8fafc', padding: '8px 10px', borderRadius: 6, border: '1px solid #f1f5f9' }}>
                    <span>App missing? Re-install natively:</span>
                    <a href={studentApi.installerUrl('windows')} download onClick={(e) => { e.preventDefault(); setError(''); studentApi.downloadInstaller('windows').catch((err) => setError(err?.message || 'Download failed')); }} style={{ color: '#2563eb', fontWeight: 700, display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                      <Download size={12} /> Windows
                    </a>
                    <a href={studentApi.installerUrl('macos')} download onClick={(e) => { e.preventDefault(); setError(''); studentApi.downloadInstaller('macos').catch((err) => setError(err?.message || 'Download failed')); }} style={{ color: '#2563eb', fontWeight: 700, display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                      <Download size={12} /> macOS
                    </a>
                    <a href={studentApi.installerUrl('linux')} download onClick={(e) => { e.preventDefault(); setError(''); studentApi.downloadInstaller('linux').catch((err) => setError(err?.message || 'Download failed')); }} style={{ color: '#2563eb', fontWeight: 700, display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                      <Download size={12} /> Linux
                    </a>
                  </div>
                </div>

                {/* 2. Command Line Recovery */}
                <div className="rec-os-card">
                  <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }}>
                    <div style={{ display: 'flex', gap: 12, minWidth: 0, flex: '1 1 200px' }}>
                      <div
                        style={{
                          width: 38,
                          height: 38,
                          borderRadius: 10,
                          background: '#ecfdf5',
                          color: '#059669',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          flexShrink: 0,
                        }}
                      >
                        <Terminal size={20} />
                      </div>
                      <div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                          <span style={{ fontWeight: 700, fontSize: '.9rem', color: '#0f172a' }}>
                            Offline CLI / Terminal Recovery
                          </span>
                          <span className="rec-badge-pill" style={{ background: '#d1fae5', color: '#065f46' }}>
                            WIN / MAC / LINUX
                          </span>
                        </div>
                        <p style={{ margin: '3px 0 0', fontSize: '.78rem', color: '#64748b', lineHeight: 1.4 }}>
                          Restores Task Manager, Dock/Explorer, Trackpad, Hotkeys, Bluetooth, and Audio state via the native binary.
                        </p>
                      </div>
                    </div>
                  </div>

                  <div
                    style={{
                      background: '#0f172a',
                      color: '#38bdf8',
                      padding: '8px 12px',
                      borderRadius: 8,
                      fontFamily: 'monospace',
                      fontSize: '.75rem',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 8,
                    }}
                  >
                    <span>ExamProctor --restore</span>
                    <button
                      type="button"
                      onClick={handleCopyCommand}
                      style={{
                        background: 'rgba(255, 255, 255, 0.1)',
                        border: 'none',
                        borderRadius: 4,
                        color: '#ffffff',
                        cursor: 'pointer',
                        padding: '4px 8px',
                        fontSize: '.7rem',
                        display: 'flex',
                        alignItems: 'center',
                        gap: 4,
                      }}
                      title="Copy command"
                    >
                      {copiedCmd ? <><Check size={12} color="#34d399" /> Copied</> : <><Copy size={12} /> Copy</>}
                    </button>
                  </div>
                </div>

                {/* 3. Standalone Emergency Recovery Scripts (.bat / .sh) */}
                <div className="rec-os-card">
                  <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }}>
                    <div style={{ display: 'flex', gap: 12, minWidth: 0, flex: '1 1 200px' }}>
                      <div
                        style={{
                          width: 38,
                          height: 38,
                          borderRadius: 10,
                          background: '#fff7ed',
                          color: '#c2410c',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          flexShrink: 0,
                        }}
                      >
                        <RotateCcw size={20} />
                      </div>
                      <div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                          <span style={{ fontWeight: 700, fontSize: '.9rem', color: '#0f172a' }}>
                            Standalone Emergency Restore Scripts
                          </span>
                          <span className="rec-badge-pill" style={{ background: '#ffedd5', color: '#9a3412' }}>
                            .BAT / .SH
                          </span>
                        </div>
                        <p style={{ margin: '3px 0 0', fontSize: '.78rem', color: '#64748b', lineHeight: 1.4 }}>
                          Works even if ExamProctor crashed or was removed. Windows: double-click the <code>.bat</code> file. macOS: run <code>bash ~/Downloads/ExamProctor_Restore_macOS.sh</code> in Terminal.
                        </p>
                      </div>
                    </div>
                  </div>
                  <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                    <a
                      href={studentApi.restoreScriptUrl('windows')}
                      download="ExamProctor_Restore_Windows.bat"
                      onClick={(e) => {
                        e.preventDefault();
                        setError('');
                        studentApi.downloadRestoreScript('windows').catch((err) => setError(err?.message || 'Download failed'));
                      }}
                      style={{
                        padding: '8px 14px',
                        background: '#0f172a',
                        color: '#ffffff',
                        borderRadius: 8,
                        fontSize: '.78rem',
                        fontWeight: 700,
                        textDecoration: 'none',
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: 6,
                      }}
                    >
                      <Download size={14} /> Download Windows (.bat)
                    </a>
                    <a
                      href={studentApi.restoreScriptUrl('macos')}
                      download="ExamProctor_Restore_macOS.sh"
                      onClick={(e) => {
                        e.preventDefault();
                        setError('');
                        studentApi.downloadRestoreScript('macos').catch((err) => setError(err?.message || 'Download failed'));
                      }}
                      style={{
                        padding: '8px 14px',
                        background: '#ffffff',
                        border: '1px solid #cbd5e1',
                        color: '#0f172a',
                        borderRadius: 8,
                        fontSize: '.78rem',
                        fontWeight: 700,
                        textDecoration: 'none',
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: 6,
                      }}
                    >
                      <Download size={14} /> Download macOS (.sh)
                    </a>
                  </div>
                </div>
              </div>

              {/* Bottom Buttons */}
              <div style={{ display: 'flex', gap: 12 }}>
                <button
                  type="button"
                  onClick={() => { setVerifiedData(null); setUuid(''); setEmail(''); setPassword(''); setError(''); }}
                  style={{
                    flex: 1,
                    height: 42,
                    background: '#f1f5f9',
                    border: '1px solid #cbd5e1',
                    borderRadius: 10,
                    color: '#334155',
                    fontSize: '.84rem',
                    fontWeight: 600,
                    cursor: 'pointer',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: 6,
                  }}
                >
                  <RotateCcw size={14} /> Verify Another Student
                </button>

                <button
                  type="button"
                  onClick={() => navigateTo('/')}
                  className="rec-btn-primary"
                  style={{ flex: 1, height: 42, fontSize: '.84rem' }}
                >
                  Done / Return Home
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
