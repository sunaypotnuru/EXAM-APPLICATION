import React from 'react';
import { AlertTriangle, ShieldAlert, Clock, X } from 'lucide-react';

function fmtAnomalyTime(iso) {
  if (!iso) return 'Just now';
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  } catch {
    return String(iso);
  }
}

export default function AnomalyListModal({
  open,
  onClose,
  anomalies = [],
  violationPoints = 0,
  maxViolations = 10,
  loading = false,
  variant = 'hover-overlay',
  theme = 'light',
  onMouseEnter,
  onMouseLeave,
}) {
  if (!open) return null;

  const isDark = theme === 'dark' || theme === 'contrast' || (
    typeof document !== 'undefined' && document.body.classList.contains('theme-dark')
  );
  const textPrimary = isDark ? '#ffffff' : '#000000';
  const textSecondary = isDark ? 'rgba(255, 255, 255, 0.78)' : 'rgba(0, 0, 0, 0.72)';
  const scoreRed = isDark ? '#ff5c5c' : '#dc2626';
  const borderCol = isDark ? 'rgba(255, 255, 255, 0.16)' : 'rgba(15, 23, 42, 0.14)';
  const itemBg = isDark ? 'rgba(15, 23, 42, 0.56)' : 'rgba(255, 255, 255, 0.68)';

  const sorted = [...anomalies].sort((a, b) => {
    const ta = new Date(a?.timestamp || 0).getTime() || 0;
    const tb = new Date(b?.timestamp || 0).getTime() || 0;
    return tb - ta;
  });

  const renderListBody = () => {
    if (loading && sorted.length === 0) {
      return (
        <div style={{ padding: '18px 12px', textAlign: 'center', fontSize: '.84rem', color: textSecondary }}>
          Loading recorded proctoring events…
        </div>
      );
    }
    if (sorted.length === 0) {
      return (
        <div style={{ padding: '20px 14px', textAlign: 'center' }}>
          <ShieldAlert size={24} style={{ color: '#10b981', marginBottom: 6 }} />
          <div style={{ fontWeight: 700, fontSize: '.88rem', color: textPrimary }}>
            No violations recorded
          </div>
          <div style={{ fontSize: '.78rem', color: textSecondary, marginTop: 3 }}>
            Your examination session is currently clean with 0 anomaly points.
          </div>
        </div>
      );
    }
    return (
      <div className="stu-anomaly-list">
        {sorted.map((item, idx) => {
          const pts = Number(item.points ?? item.points_added ?? 0);
          const sev = String(item.severity || 'INFO').toUpperCase();
          const sevColor = sev === 'CRITICAL' ? '#dc2626' : sev === 'HIGH' ? '#ea580c' : sev === 'MEDIUM' ? '#d97706' : '#0284c7';
          const title = item.label || item.event_type || 'SECURITY_EVENT';
          const reason = item.reason || item.details?.detail || item.details?.label || 'Proctoring notice recorded.';
          const appName = item.app_name || item.details?.app_name || item.details?.process || '';
          const winTitle = item.window_title || item.details?.window_title || '';
          return (
            <div
              key={item.id || `${item.timestamp || 't'}-${idx}`}
              style={{
                padding: '9px 12px',
                borderRadius: 9,
                border: `1px solid ${borderCol}`,
                background: itemBg,
                display: 'flex',
                flexDirection: 'column',
                gap: 4,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 7, minWidth: 0 }}>
                  <span style={{
                    fontSize: '.67rem',
                    fontWeight: 800,
                    padding: '2px 6px',
                    borderRadius: 999,
                    background: `${sevColor}22`,
                    color: sevColor,
                    border: `1px solid ${sevColor}44`,
                    flexShrink: 0,
                  }}>
                    {sev}
                  </span>
                  <span style={{ fontWeight: 700, fontSize: '.84rem', color: textPrimary, overflowWrap: 'anywhere' }}>
                    {title}
                  </span>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexShrink: 0 }}>
                  <span style={{
                    fontSize: '.72rem',
                    fontWeight: 800,
                    color: scoreRed,
                    background: isDark ? 'rgba(239, 68, 68, 0.16)' : 'rgba(220, 38, 38, 0.10)',
                    border: `1px solid ${isDark ? 'rgba(248, 113, 113, 0.35)' : 'rgba(220, 38, 38, 0.28)'}`,
                    borderRadius: 999,
                    padding: '1px 7px',
                  }}>
                    {pts > 0 ? `+${pts} pt${pts === 1 ? '' : 's'}` : '0 pts'}
                  </span>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: '.72rem', color: textSecondary }}>
                    <Clock size={11} /> {fmtAnomalyTime(item.timestamp)}
                  </span>
                </div>
              </div>
              <div style={{ fontSize: '.8rem', color: textPrimary, lineHeight: 1.4, opacity: 0.92 }}>
                {reason}
              </div>
              {(appName || winTitle) && (
                <div style={{ fontSize: '.74rem', color: textSecondary }}>
                  Foreground App: <b style={{ color: textPrimary }}>{appName || 'Unknown'}</b>
                  {winTitle ? ` — "${winTitle}"` : ''}
                </div>
              )}
            </div>
          );
        })}
      </div>
    );
  };

  if (variant === 'hover-overlay') {
    return (
      <div
        role="region"
        aria-label="Violation Log Hover Overlay"
        className={`stu-anomaly-blur-overlay ${isDark ? 'is-dark' : 'is-light'}`}
        onMouseEnter={onMouseEnter}
        onMouseLeave={onMouseLeave}
      >
        <div className="stu-anomaly-blur-head" style={{ borderBottom: `1px solid ${borderCol}` }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
            <AlertTriangle size={15} color={scoreRed} style={{ flexShrink: 0 }} />
            <span style={{ fontWeight: 800, fontSize: '.86rem', color: textPrimary }}>
              Violation Log
            </span>
            <span style={{
              fontWeight: 800,
              fontSize: '.76rem',
              color: scoreRed,
              background: isDark ? 'rgba(239, 68, 68, 0.18)' : 'rgba(220, 38, 38, 0.10)',
              border: `1px solid ${isDark ? 'rgba(248, 113, 113, 0.35)' : 'rgba(220, 38, 38, 0.3)'}`,
              borderRadius: 999,
              padding: '1px 8px',
            }}>
              Score: {violationPoints} / {maxViolations}
            </span>
          </div>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              aria-label="Close violation overlay"
              style={{
                border: 'none',
                background: 'transparent',
                color: textPrimary,
                cursor: 'pointer',
                padding: 3,
                display: 'inline-flex',
                alignItems: 'center',
                borderRadius: 6,
              }}
            >
              <X size={14} />
            </button>
          )}
        </div>
        <div className="stu-anomaly-blur-body">
          {renderListBody()}
        </div>
      </div>
    );
  }

  return (
    <div
      className="stu-modal-bg"
      style={{ zIndex: 9600 }}
      onMouseDown={(e) => { if (e.target === e.currentTarget) onClose?.(); }}
    >
      <div
        className="stu-modal"
        role="dialog"
        aria-label="Recorded Anomalies"
        style={{ width: 'min(640px, 94vw)', maxHeight: '78vh', display: 'flex', flexDirection: 'column', overflow: 'hidden' }}
      >
        <div className="stu-modal-head" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '14px 18px', borderBottom: `1px solid ${borderCol}` }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <AlertTriangle size={18} color={scoreRed} />
            <div>
              <div style={{ fontWeight: 800, fontSize: '1rem', color: textPrimary }}>Recorded Anomalies &amp; Violations</div>
              <div style={{ fontSize: '.76rem', color: textSecondary }}>
                Score: <b style={{ color: scoreRed }}>{violationPoints} / {maxViolations} pts</b> · {sorted.length} event{sorted.length === 1 ? '' : 's'}
              </div>
            </div>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close anomaly list">
            <X size={16} />
          </button>
        </div>
        <div style={{ padding: '12px 16px', overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 10 }}>
          {renderListBody()}
        </div>
      </div>
    </div>
  );
}
