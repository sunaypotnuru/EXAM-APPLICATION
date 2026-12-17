import React, { useEffect, useState } from 'react';
import { AlertTriangle, Clock } from 'lucide-react';

function fmtCountdown(secs) {
  const s = Math.max(0, Math.floor(Number(secs) || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
}

/**
 * Full-screen dismissible alert popup shown at critical 10-minute and 5-minute
 * examination countdown milestones. Stays below LockdownOverlay (z-index 9000).
 */
export default function TimeWarningModal({
  open,
  minutes,
  getRemainingSecs,
  isPaused,
  timeOver,
  isLocked,
  onDismiss,
}) {
  const [liveSecs, setLiveSecs] = useState(() => (
    typeof getRemainingSecs === 'function' ? getRemainingSecs() : (Number(minutes) || 0) * 60
  ));

  useEffect(() => {
    if (!open || isPaused || timeOver || isLocked) return undefined;
    const update = () => {
      if (typeof getRemainingSecs === 'function') {
        setLiveSecs(getRemainingSecs());
      }
    };
    update();
    const id = setInterval(update, 500);
    return () => clearInterval(id);
  }, [open, isPaused, timeOver, isLocked, getRemainingSecs]);

  useEffect(() => {
    if (!open || isPaused || timeOver || isLocked) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape' || e.key === 'Enter') {
        e.preventDefault();
        e.stopPropagation();
        onDismiss?.();
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [open, isPaused, timeOver, isLocked, onDismiss]);

  if (!open || isPaused || timeOver || isLocked) return null;

  const urgent = Number(minutes) <= 5;
  const accent = urgent ? '#ef4444' : '#f59e0b';
  const badgeBg = urgent ? 'rgba(239, 68, 68, 0.16)' : 'rgba(245, 158, 11, 0.16)';
  const cardBorder = urgent ? 'rgba(239, 68, 68, 0.55)' : 'rgba(245, 158, 11, 0.5)';
  const glow = urgent
    ? '0 24px 80px rgba(239, 68, 68, 0.35), 0 0 0 1px rgba(239, 68, 68, 0.2)'
    : '0 24px 80px rgba(245, 158, 11, 0.28), 0 0 0 1px rgba(245, 158, 11, 0.18)';

  return (
    <div
      role="alertdialog"
      aria-modal="true"
      aria-label={`${minutes} minutes remaining`}
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 8950,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: 24,
        background: urgent ? 'rgba(15, 23, 42, 0.84)' : 'rgba(15, 23, 42, 0.78)',
        backdropFilter: 'blur(8px)',
        WebkitBackdropFilter: 'blur(8px)',
      }}
    >
      <div
        style={{
          width: '100%',
          maxWidth: 500,
          background: '#0f172a',
          color: '#f8fafc',
          borderRadius: 16,
          border: `2px solid ${cardBorder}`,
          boxShadow: glow,
          padding: '28px 30px',
          textAlign: 'center',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          gap: 14,
        }}
      >
        <div
          style={{
            width: 58,
            height: 58,
            borderRadius: '50%',
            background: badgeBg,
            color: accent,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          {urgent ? <AlertTriangle size={30} /> : <Clock size={30} />}
        </div>

        <span
          style={{
            fontSize: '.74rem',
            fontWeight: 800,
            letterSpacing: '.09em',
            textTransform: 'uppercase',
            color: accent,
            background: badgeBg,
            padding: '4px 12px',
            borderRadius: 999,
          }}
        >
          {urgent ? 'Final 5-Minute Warning' : '10-Minute Time Reminder'}
        </span>

        <h2 style={{ margin: 0, fontSize: '1.55rem', fontWeight: 800, lineHeight: 1.25 }}>
          {minutes} Minutes Remaining
        </h2>

        <div
          style={{
            fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
            fontSize: '2.15rem',
            fontWeight: 800,
            color: accent,
            letterSpacing: '.05em',
            background: 'rgba(2, 6, 23, 0.55)',
            border: `1px solid ${cardBorder}`,
            borderRadius: 12,
            padding: '8px 24px',
          }}
        >
          {fmtCountdown(liveSecs)}
        </div>

        <p style={{ margin: 0, fontSize: '.94rem', lineHeight: 1.55, color: '#cbd5e1' }}>
          {urgent
            ? 'Only 5 minutes remain before automatic submission. Please finalize, save, and verify all your work immediately.'
            : '10 minutes remain in your examination. Please start wrapping up and saving your solutions.'}
        </p>

        <button
          type="button"
          autoFocus
          onClick={() => onDismiss?.()}
          style={{
            marginTop: 6,
            padding: '11px 28px',
            borderRadius: 10,
            border: 'none',
            background: accent,
            color: urgent ? '#ffffff' : '#0f172a',
            fontWeight: 800,
            fontSize: '.95rem',
            cursor: 'pointer',
          }}
        >
          Continue Exam
        </button>
      </div>
    </div>
  );
}
