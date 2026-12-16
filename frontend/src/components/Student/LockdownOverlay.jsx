import React, { useEffect, useState } from 'react';
import ExamLogo from '../Common/ExamLogo';
import { AlertOctagon, Clock, Key, Maximize2, PhoneCall, ShieldAlert, WifiOff, Hourglass, Unlock, Eye, EyeOff } from 'lucide-react';
import { studentApi } from '../../services/api';
import { backdropDismissHandlers } from '../../utils/backdropDismiss';

const InstitutionHeader = ({ state }) => (
  <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 4, marginBottom: 12 }}>
    <ExamLogo size={44} showText={true} isLight={false} />
    <div style={{ fontSize: 13, fontWeight: 600, color: '#93c5fd', marginTop: 4 }}>
      {state.slot?.exam_title || state.slot?.exam_lab_id || 'Online Examination System'}
    </div>
  </div>
);

/** Full-screen blocking overlays. Order = priority. */
export default function LockdownOverlay({ state, isFullscreen, connected, disconnectedSecs, agentOnline, timeOver, onReenterFullscreen, onResumeViva, onUnlocked }) {
  const [showUnlockModal, setShowUnlockModal] = useState(false);
  const [unlockPw, setUnlockPw] = useState('');
  const [showUnlockPw, setShowUnlockPw] = useState(false);
  const [unlockErr, setUnlockErr] = useState('');
  const [unlocking, setUnlocking] = useState(false);

  const handleInPersonUnlock = async (e) => {
    e?.preventDefault();
    if (!unlockPw.trim()) return;
    setUnlocking(true);
    setUnlockErr('');
    try {
      const res = await studentApi.unlock(unlockPw.trim());
      setShowUnlockModal(false);
      setUnlockPw('');
      if (typeof window !== 'undefined') window.dispatchEvent(new CustomEvent('uai:unlock'));
      if (onUnlocked) {
        onUnlocked(res.candidate);
      }
    } catch (err) {
      setUnlockErr(err.message || 'Invalid unlock password.');
    } finally {
      setUnlocking(false);
    }
  };

  useEffect(() => {
    if (!state?.is_locked) return undefined;
    const block = (e) => {
      // Do not block typing inside form fields (e.g. submit password, lock password dialogs)
      if (e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA' || e.target.isContentEditable)) return;
      e.preventDefault();
      e.stopPropagation();
    };
    window.addEventListener('keydown', block, true);
    window.addEventListener('contextmenu', block, true);
    window.addEventListener('copy', block, true);
    window.addEventListener('cut', block, true);
    window.addEventListener('paste', block, true);
    window.addEventListener('selectstart', block, true);
    return () => {
      window.removeEventListener('keydown', block, true);
      window.removeEventListener('contextmenu', block, true);
      window.removeEventListener('copy', block, true);
      window.removeEventListener('cut', block, true);
      window.removeEventListener('paste', block, true);
      window.removeEventListener('selectstart', block, true);
    };
  }, [state?.is_locked]);

  // When not in fullscreen (and not currently blocked by lock/pause modal), request on user interaction
  useEffect(() => {
    if (isFullscreen || state?.is_locked || state?.is_paused) return undefined;
    let lastAttemptAt = 0;
    const tryFs = (e) => {
      if (e?.type === 'keydown' && e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA' || e.target.isContentEditable)) {
        return;
      }
      const now = Date.now();
      if (now - lastAttemptAt < 250) return;
      lastAttemptAt = now;
      onReenterFullscreen?.();
    };
    window.addEventListener('click', tryFs, { capture: true });
    window.addEventListener('pointerdown', tryFs, { capture: true });
    window.addEventListener('keydown', tryFs, { capture: true });
    return () => {
      window.removeEventListener('click', tryFs, { capture: true });
      window.removeEventListener('pointerdown', tryFs, { capture: true });
      window.removeEventListener('keydown', tryFs, { capture: true });
    };
  }, [isFullscreen, onReenterFullscreen, state?.is_locked, state?.is_paused]);

  if (state.is_locked) {
    return (
      <div className="ovl ovl-red">
        <div className="ovl-card">
          <InstitutionHeader state={state} />
          <AlertOctagon size={60} color="#fca5a5" style={{ margin: '10px 0' }} />
          <h1>WORKSTATION LOCKED</h1>
          <p>{state.lock_reason || 'Your exam has been locked by the invigilator.'}</p>
          <div className="ovl-note">
            <PhoneCall size={17} /> Raise your hand and wait for the invigilator. Your work is saved; the lock can be lifted remotely or in person.
          </div>
          <button
            type="button"
            className="stu-btn"
            style={{
              marginTop: 16,
              background: '#dc2626',
              color: '#ffffff',
              border: '1px solid #b91c1c',
              padding: '10px 20px',
              borderRadius: 6,
              fontWeight: 600,
              display: 'inline-flex',
              alignItems: 'center',
              gap: 8,
              cursor: 'pointer'
            }}
            onClick={() => setShowUnlockModal(true)}
          >
            <Key size={16} /> Invigilator Workstation Unlock
          </button>
        </div>

        {showUnlockModal && (
          <div
            className="modal-backdrop"
            role="dialog"
            aria-modal="true"
            style={{
              zIndex: 9999,
              position: 'fixed',
              inset: 0,
              background: 'rgba(0,0,0,0.85)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
            {...backdropDismissHandlers(() => setShowUnlockModal(false))}
          >
            <div
              className="modal-card"
              style={{
                background: '#1e293b',
                padding: 24,
                borderRadius: 10,
                maxWidth: 440,
                width: '90%',
                border: '1px solid #475569',
                color: '#f8fafc',
                boxShadow: '0 25px 50px -12px rgba(0,0,0,0.7)',
              }}
              data-allow-paste="true"
            >
              <h3 style={{ margin: '0 0 8px', fontSize: 18, color: '#f8fafc', display: 'flex', alignItems: 'center', gap: 8 }}>
                <Unlock size={20} color="#38bdf8" /> Invigilator In-Person Unlock
              </h3>
              <p style={{ margin: '0 0 16px', fontSize: 13, color: '#94a3b8', lineHeight: 1.5 }}>
                Enter the authorized invigilator unlock password or verified faculty credentials to unlock this workstation immediately.
              </p>
              {unlockErr && (
                <div style={{ color: '#fca5a5', background: 'rgba(239, 68, 68, 0.2)', padding: '8px 12px', borderRadius: 6, fontSize: 13, marginBottom: 14, border: '1px solid rgba(239,68,68,0.4)' }}>
                  {unlockErr}
                </div>
              )}
              <form onSubmit={handleInPersonUnlock} data-allow-paste="true">
                <div style={{ position: 'relative', display: 'flex', alignItems: 'center', marginBottom: 16 }}>
                  <input
                    type={showUnlockPw ? 'text' : 'password'}
                    autoFocus
                    placeholder="Enter Password"
                    value={unlockPw}
                    onChange={(e) => setUnlockPw(e.target.value)}
                    style={{
                      width: '100%',
                      padding: '10px 40px 10px 14px',
                      borderRadius: 6,
                      border: '1px solid #475569',
                      background: '#0f172a',
                      color: '#f8fafc',
                      fontSize: 14,
                      boxSizing: 'border-box',
                    }}
                  />
                  <button
                    type="button"
                    onClick={() => setShowUnlockPw((v) => !v)}
                    aria-label={showUnlockPw ? 'Hide password' : 'Show password'}
                    title={showUnlockPw ? 'Hide password' : 'Show password'}
                    style={{
                      position: 'absolute',
                      right: '12px',
                      top: '50%',
                      transform: 'translateY(-50%)',
                      background: 'none',
                      border: 'none',
                      cursor: 'pointer',
                      color: '#94a3b8',
                      display: 'inline-flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      padding: '4px',
                    }}
                  >
                    {showUnlockPw ? <EyeOff size={16} /> : <Eye size={16} />}
                  </button>
                </div>
                <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
                  <button
                    type="button"
                    className="stu-btn"
                    onClick={() => { setShowUnlockModal(false); setUnlockErr(''); setUnlockPw(''); }}
                    style={{ background: '#334155', color: '#f8fafc', border: 'none', padding: '8px 16px', borderRadius: 6, cursor: 'pointer' }}
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={unlocking || !unlockPw.trim()}
                    className="stu-btn stu-btn-primary"
                    style={{ padding: '8px 18px', borderRadius: 6, cursor: 'pointer', background: '#2563eb', color: '#fff', border: 'none', fontWeight: 600 }}
                  >
                    {unlocking ? 'Verifying…' : 'Unlock Now'}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}
      </div>
    );
  }
  if (timeOver) {
    return (
      <div className="ovl">
        <div className="ovl-card">
          <InstitutionHeader state={state} />
          <Hourglass size={54} color="#fbbf24" style={{ margin: '10px 0' }} />
          <h2>Time is over</h2>
          <p>Your work has been saved and is being sealed automatically. Please stay seated.</p>
          <div className="spinner" style={{ margin: '12px auto 0' }} />
        </div>
      </div>
    );
  }
  if (state.is_paused) {
    return (
      <div className="ovl ovl-amber">
        <div className="ovl-card" style={{ borderColor: '#d97706' }}>
          <InstitutionHeader state={state} />
          <Clock size={46} color="#f59e0b" style={{ margin: '10px 0' }} />
          <h2 style={{ color: '#fef3c7' }}>VIVA VOCE IN PROGRESS</h2>
          <span className="ovl-pill">Examination timer paused</span>
          <p>Your workspace is locked while you attend the viva. The lab assistant enters the Viva End password to resume.</p>
          <button className="stu-btn stu-btn-primary" onClick={onResumeViva}><Key size={16} /> Resume examination</button>
        </div>
      </div>
    );
  }
  if (state.slot?.require_agent && !agentOnline) {
    return (
      <div className="ovl ovl-red">
        <div className="ovl-card">
          <InstitutionHeader state={state} />
          <ShieldAlert size={54} color="#fca5a5" style={{ margin: '10px 0' }} />
          <h2>Security agent not running</h2>
          <p>The security agent on this workstation stopped responding. This has been reported. Re-run the kiosk launcher or call the invigilator.</p>
        </div>
      </div>
    );
  }
  if (!connected && disconnectedSecs > 12) {
    return (
      <div className="ovl">
        <div className="ovl-card">
          <InstitutionHeader state={state} />
          <WifiOff size={50} color="#f87171" style={{ margin: '10px 0' }} />
          <h2>Connection to the exam server lost</h2>
          <p>Reconnecting automatically… Do not close this window. Unsaved changes are kept in this browser and will be uploaded when the connection returns.</p>
          <div className="spinner" style={{ margin: '12px auto 0' }} />
        </div>
      </div>
    );
  }
  if (!isFullscreen) {
    return (
      <div className="ovl" onClick={onReenterFullscreen} style={{ cursor: 'pointer' }}>
        <div className="ovl-card" style={{ borderColor: '#f59e0b' }} onClick={(e) => e.stopPropagation()}>
          <InstitutionHeader state={state} />
          <ShieldAlert size={52} color="#f59e0b" style={{ margin: '10px 0' }} />
          <h2>FULLSCREEN REQUIRED</h2>
          <p>The exam must run in fullscreen. Returning to fullscreen automatically or click anywhere to continue.</p>
          <button className="stu-btn stu-btn-warning" onClick={(e) => { e.stopPropagation(); onReenterFullscreen?.(); }}><Maximize2 size={18} /> Re-enter fullscreen</button>
        </div>
      </div>
    );
  }
  return null;
}
