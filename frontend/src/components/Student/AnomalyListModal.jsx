import React from 'react';
import { AlertTriangle, X, ShieldAlert, AppWindow, Clock } from 'lucide-react';

function fmtAnomalyTime(ts) {
  if (!ts) return '';
  try {
    const d = new Date(ts);
    if (Number.isNaN(d.getTime())) return '';
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  } catch {
    return '';
  }
}

export default function AnomalyListModal({
  open,
  onClose,
  anomalies = [],
  violationPoints = 0,
  maxViolations = 10,
  loading = false,
}) {
  if (!open) return null;

  return (
    <div
      className="stu-modal-bg"
      role="dialog"
      aria-modal="true"
      aria-label="Recorded Security Anomalies"
      onClick={onClose}
      style={{ zIndex: 9100 }}
    >
      <div
        className="stu-modal"
        onClick={(e) => e.stopPropagation()}
        style={{
          maxWidth: 560,
          width: '94vw',
          maxHeight: '80vh',
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
        }}
      >
        <div
          className="stu-modal-head"
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 10,
          }}
        >
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
            <AlertTriangle size={18} color="#f59e0b" />
            <span>
              Recorded Anomalies ({violationPoints}/{maxViolations} pts)
            </span>
          </span>
          <button
            type="button"
            className="stu-btn stu-btn-ghost sm"
            onClick={onClose}
            aria-label="Close anomalies list"
          >
            <X size={16} />
          </button>
        </div>

        <div
          className="stu-modal-body"
          style={{
            overflowY: 'auto',
            display: 'flex',
            flexDirection: 'column',
            gap: 10,
            paddingTop: 10,
          }}
        >
          {loading && anomalies.length === 0 ? (
            <div className="stu-muted" style={{ padding: '20px 8px', textAlign: 'center', fontSize: '.85rem' }}>
              Loading recorded anomaly details…
            </div>
          ) : anomalies.length === 0 ? (
            <div
              style={{
                padding: '22px 14px',
                borderRadius: 10,
                border: '1px dashed rgba(16, 185, 129, 0.4)',
                background: 'rgba(16, 185, 129, 0.08)',
                textAlign: 'center',
                fontSize: '.86rem',
              }}
            >
              No security anomalies or violation points recorded in this session.
            </div>
          ) : (
            anomalies.map((item, idx) => {
              const sev = String(item.severity || 'MEDIUM').toUpperCase();
              const pts = Number(item.points ?? item.points_added ?? 0);
              const sevColor =
                sev === 'CRITICAL'
                  ? '#ef4444'
                  : sev === 'HIGH'
                    ? '#f97316'
                    : sev === 'MEDIUM'
                      ? '#f59e0b'
                      : '#64748b';
              const appName = String(item.app_name || '').trim();
              const winTitle = String(item.window_title || '').trim();
              const tsText = fmtAnomalyTime(item.timestamp);

              return (
                <div
                  key={item.id || `${item.event_type}-${idx}`}
                  style={{
                    padding: '10px 12px',
                    borderRadius: 10,
                    border: `1px solid ${sev === 'CRITICAL' ? 'rgba(239,68,68,0.45)' : 'rgba(148,163,184,0.28)'}`,
                    background: sev === 'CRITICAL' ? 'rgba(239,68,68,0.06)' : 'rgba(148,163,184,0.06)',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 5,
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontWeight: 700, fontSize: '.86rem' }}>
                      <ShieldAlert size={14} color={sevColor} />
                      <span>{item.label || item.event_type || 'Policy Violation'}</span>
                    </span>
                    <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                      <span
                        style={{
                          fontSize: '.7rem',
                          fontWeight: 700,
                          padding: '2px 7px',
                          borderRadius: 999,
                          background: `${sevColor}22`,
                          color: sevColor,
                          border: `1px solid ${sevColor}55`,
                        }}
                      >
                        {pts > 0 ? `+${pts} pt${pts === 1 ? '' : 's'}` : sev}
                      </span>
                      {tsText && (
                        <span className="stu-muted" style={{ fontSize: '.72rem', display: 'inline-flex', alignItems: 'center', gap: 3 }}>
                          <Clock size={11} /> {tsText}
                        </span>
                      )}
                    </div>
                  </div>

                  {appName && (
                    <div
                      style={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: 6,
                        fontSize: '.78rem',
                        fontWeight: 600,
                        color: '#f59e0b',
                      }}
                    >
                      <AppWindow size={13} />
                      <span>
                        Foreground App: {appName}
                        {winTitle ? ` — ${winTitle}` : ''}
                      </span>
                    </div>
                  )}

                  <div className="stu-muted" style={{ fontSize: '.81rem', lineHeight: 1.4, wordBreak: 'break-word' }}>
                    {item.reason || item.label || 'Proctoring integrity event recorded by workstation guard.'}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
