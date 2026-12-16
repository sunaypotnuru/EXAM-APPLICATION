import React, { useState } from 'react';
import { Key, Eye, EyeOff } from 'lucide-react';

const COPY = {
  PAUSE: ['Pause for viva voce', 'Enter the Viva Start password to pause this workstation. The exam timer stops while paused.', 'Pause exam'],
  RESUME: ['Resume after viva', 'The invigilator or lab assistant enters the Viva End password to unlock the workstation and resume the timer.', 'Resume exam'],
  SUBMIT: ['Final Examination Submission', 'The invigilator inspects this workstation and enters the FINISH password. Your workspace files will be cryptographically sealed (HMAC-SHA256) and cannot be changed afterwards.', 'Seal & submit exam'],
};

export default function AssistantModal({ action, onConfirm, onClose }) {
  const [pw, setPw] = useState('');
  const [showPw, setShowPw] = useState(false);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirmed, setConfirmed] = useState(action !== 'SUBMIT');
  const [title, text, cta] = COPY[action] || COPY.PAUSE;

  const submit = async (e) => {
    e.preventDefault();
    if (action === 'SUBMIT' && !confirmed) {
      setErr('Please check the confirmation box before submitting.');
      return;
    }
    setErr('');
    setBusy(true);
    try {
      await onConfirm(pw);
    } catch (ex) {
      setErr(ex.message || 'Invalid password');
      setBusy(false);
    }
  };

  return (
    <div
      className="ovl"
      role="dialog"
      aria-modal="true"
      style={{ zIndex: 10050, background: 'rgba(2,6,23,.82)' }}
      onKeyDown={(e) => {
        if (e.key === 'Escape' && !busy) {
          e.preventDefault();
          e.stopPropagation();
          onClose();
        }
      }}
    >
      <form className="ovl-card" style={{ maxWidth: action === 'SUBMIT' ? 520 : 440, textAlign: 'left' }} onSubmit={submit}>
        <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginBottom: 10 }}>
          <div className={`assist-icon ${action === 'SUBMIT' ? 'blue' : 'amber'}`}><Key size={20} /></div>
          <h3 style={{ margin: 0, fontSize: '1.15rem' }}>{title}</h3>
        </div>
        <p style={{ fontSize: '.85rem', color: '#94a3b8', lineHeight: 1.5 }}>{text}</p>

        {err && <div className="stu-alert" style={{ marginTop: 10 }}>{err}</div>}

        {action === 'SUBMIT' && (
          <label style={{ display: 'flex', gap: '10px', alignItems: 'flex-start', margin: '12px 0', fontSize: '.8rem', color: '#cbd5e1', cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
              style={{ marginTop: '2px' }}
            />
            <span>I confirm that I am ready to conclude and cryptographically seal my examination. I understand this action cannot be undone.</span>
          </label>
        )}

        <label className="stu-field" style={{ marginTop: 14 }}>
          <span>{action === 'SUBMIT' ? 'Invigilator finish password *' : action === 'RESUME' ? 'Viva End password *' : 'Viva Start password *'}</span>
          <div className="stu-input-wrap">
            <Key size={16} />
            <input
              type={showPw ? 'text' : 'password'}
              autoFocus
              required
              value={pw}
              onChange={(e) => setPw(e.target.value)}
              placeholder="Enter password…"
            />
            <button
              type="button"
              onClick={() => setShowPw((v) => !v)}
              className="stu-pw-toggle"
              aria-label={showPw ? 'Hide password' : 'Show password'}
              title={showPw ? 'Hide password' : 'Show password'}
            >
              {showPw ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
          </div>
        </label>

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 18 }}>
          <button type="button" className="stu-btn stu-btn-ghost" onClick={onClose} disabled={busy}>Cancel</button>
          <button type="submit" className={`stu-btn ${action === 'SUBMIT' ? 'stu-btn-primary' : 'stu-btn-warning'}`} disabled={busy || (action === 'SUBMIT' && !confirmed)}>{busy ? 'Verifying…' : cta}</button>
        </div>
      </form>
    </div>
  );
}
