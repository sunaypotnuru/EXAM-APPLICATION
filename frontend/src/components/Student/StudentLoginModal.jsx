import React, { useState } from 'react';
import { Key, User, Hash, Lock, AlertCircle, ArrowRight, AlertTriangle, Eye, EyeOff } from 'lucide-react';
import ExamLogo from '../Common/ExamLogo';
import { useBranding } from '../../hooks/useBranding';
import { voiceAnnouncer } from '../../services/voice';
import { studentApi, deviceFingerprint, detectPlatform, detectVirtualMachine } from '../../services/api';

export default function StudentLoginModal({ onLoginSuccess, onBackToPortal }) {
  const { branding } = useBranding();
  const isMobile = detectPlatform() === 'unsupported';
  const params = new URLSearchParams(window.location.search);
  const [examLabId, setExamLabId] = useState(params.get('lab') || params.get('exam_lab_id') || '');
  const [entryPassword, setEntryPassword] = useState('');
  const [rollNumber, setRollNumber] = useState(params.get('roll') || params.get('roll_number') || '');
  const [candidatePassword, setCandidatePassword] = useState('');
  const [showEntryPw, setShowEntryPw] = useState(false);
  const [showCandidatePw, setShowCandidatePw] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  if (isMobile) {
    return (
      <div className="stu-center stu-login-bg">
        <div className="stu-card" style={{ width: '100%', maxWidth: 480, textAlign: 'center', borderColor: '#ef4444', borderWidth: 2 }}>
          <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 14 }}>
            <ExamLogo size={46} showText isLight={false} />
          </div>
          <div style={{ display: 'flex', justifyContent: 'center', margin: '14px 0' }}>
            <div style={{ width: 64, height: 64, borderRadius: '50%', background: '#fee2e2', display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#b91c1c' }}>
              <AlertTriangle size={34} />
            </div>
          </div>
          <h2 style={{ color: '#f87171', fontSize: '1.35rem', marginBottom: 8, fontWeight: 800 }}>Mobile Access Prohibited</h2>
          <p style={{ color: '#cbd5e1', fontSize: '0.9rem', lineHeight: 1.5, marginBottom: 16 }}>
            Smartphones, tablets, and unauthorized mobile devices are strictly barred from the examination portal.
          </p>
          <div style={{ padding: '14px 16px', background: '#fef2f2', border: '1.5px solid #fecaca', borderRadius: 10, color: '#991b1b', fontSize: '0.84rem', textAlign: 'left', lineHeight: 1.5 }}>
            <div style={{ fontWeight: 700, marginBottom: 4 }}>Examination Security Policy:</div>
            <div>• All exams must be conducted from an authorized desktop or laptop workstation in the examination hall.</div>
            <div style={{ marginTop: 4 }}>• Secondary device connections and mobile Wi-Fi logins outside the hall are logged as academic misconduct.</div>
          </div>
          <p className="stu-muted" style={{ marginTop: 18, fontSize: '.75rem' }}>
            Please return to your designated lab computer or open this portal on an authorized PC.
          </p>
        </div>
      </div>
    );
  }

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    voiceAnnouncer.unlockAudio();
    try {
      const data = await studentApi.login({
        exam_lab_id: examLabId.trim().toUpperCase(),
        entry_password: entryPassword.trim(),
        roll_number: rollNumber.trim().toUpperCase(),
        password: candidatePassword.trim(),
        fingerprint: deviceFingerprint(),
        vm_hint: detectVirtualMachine(),
      });
      onLoginSuccess(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const field = (label, icon, value, setter, opts = {}) => (
    <label className="stu-field">
      <span>{label}</span>
      <div className="stu-input-wrap">
        {icon}
        <input value={value} onChange={(e) => setter(e.target.value)} required autoComplete="off" spellCheck={false} {...opts} />
      </div>
    </label>
  );

  const pwField = (label, icon, value, setter, show, toggleShow, placeholder) => (
    <label className="stu-field">
      <span>{label}</span>
      <div className="stu-input-wrap">
        {icon}
        <input
          type={show ? 'text' : 'password'}
          value={value}
          onChange={(e) => setter(e.target.value)}
          required
          autoComplete="off"
          spellCheck={false}
          placeholder={placeholder}
        />
        <button
          type="button"
          onClick={toggleShow}
          className="stu-pw-toggle"
          title={show ? 'Hide password' : 'Show password'}
          aria-label={show ? 'Hide password' : 'Show password'}
        >
          {show ? <EyeOff size={16} /> : <Eye size={16} />}
        </button>
      </div>
    </label>
  );

  return (
    <div className="stu-center stu-login-bg">
      <div className="stu-card" style={{ width: '100%', maxWidth: 460 }}>
        <div style={{ textAlign: 'center', marginBottom: 22 }}>
          <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 14 }}><ExamLogo size={46} showText isLight={false} /></div>
          <p className="stu-muted" style={{ fontSize: '.85rem' }}>Enter the credentials provided by your in-room invigilator to unlock your laboratory examination workstation.</p>
        </div>
        {error && <div className="stu-alert"><AlertCircle size={18} /><span>{error}</span></div>}
        <form onSubmit={handleSubmit} className="stu-form">
          {field('1. Exam Lab ID', <Hash size={16} />, examLabId, setExamLabId, { placeholder: `e.g. ${(branding?.short_name || 'EXAM').trim()}-CS101`, className: 'mono' })}
          {pwField('2. Exam Entry Password', <Key size={16} />, entryPassword, setEntryPassword, showEntryPw, () => setShowEntryPw((v) => !v), 'Announced by the invigilator')}
          {field('3. Roll Number / Student ID', <User size={16} />, rollNumber, setRollNumber, { placeholder: 'e.g. 2026CS101 / Roll Number', className: 'mono' })}
          {pwField('4. Your Password', <Lock size={16} />, candidatePassword, setCandidatePassword, showCandidatePw, () => setShowCandidatePw((v) => !v), 'Candidate password')}
          <button type="submit" disabled={loading} className="stu-btn stu-btn-primary stu-btn-lg">
            {loading ? 'Verifying…' : (<><span>Enter Secure Exam Kiosk</span><ArrowRight size={18} /></>)}
          </button>
        </form>
        {typeof onBackToPortal === 'function' && (
          <div style={{ marginTop: 12, textAlign: 'center' }}>
            <button
              type="button"
              onClick={onBackToPortal}
              style={{ background: 'none', border: 'none', color: '#38bdf8', cursor: 'pointer', fontSize: '.8rem', fontWeight: 600 }}
            >
              ← Back to My Examinations Portal
            </button>
          </div>
        )}
        <div style={{ marginTop: 14, textAlign: 'center', fontSize: '.8rem' }}>
          <span className="stu-muted">Exam concluded and need to restore your laptop? </span>
          <a
            href="/unlock"
            style={{ color: '#38bdf8', fontWeight: 600, textDecoration: 'none', display: 'inline-block', whiteSpace: 'nowrap' }}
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
        <p className="stu-muted" style={{ marginTop: 14, fontSize: '.72rem', textAlign: 'center' }}>
          Fullscreen, focus, clipboard and device activity are monitored and reported to the invigilator in real time.
        </p>
      </div>
    </div>
  );
}
