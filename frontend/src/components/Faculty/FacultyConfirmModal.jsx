import React, { useState, useEffect, useRef } from 'react';
import { AlertTriangle, Trash2, X } from 'lucide-react';
import { backdropDismissHandlers } from '../../utils/backdropDismiss';

export default function FacultyConfirmModal({
  title = 'Confirm Action',
  message,
  confirmText = 'Delete Permanently',
  cancelText = 'Cancel',
  confirmStyle = 'danger',
  storageKey = 'uai_skip_delete_confirm',
  onConfirm,
  onClose,
}) {
  const [dontAskAgain, setDontAskAgain] = useState(false);
  const bgRef = useRef(null);

  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.key !== 'Escape' || !onClose) return;
      const all = document.querySelectorAll('.f-modal-bg');
      if (all.length && all[all.length - 1] !== bgRef.current) return;
      onClose();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [onClose]);

  const handleConfirm = () => {
    if (dontAskAgain && storageKey) {
      try {
        localStorage.setItem(storageKey, 'true');
      } catch {
        /* ignore */
      }
    }
    if (onClose) onClose();
    if (onConfirm) onConfirm();
  };

  const isDanger = confirmStyle === 'danger';
  const iconColor = isDanger ? '#ef4444' : '#f59e0b';
  const iconBg = isDanger ? '#fee2e2' : '#fef3c7';
  const btnBg = isDanger ? '#dc2626' : '#2563eb';

  return (
    <div
      ref={bgRef}
      className="f-modal-bg"
      style={{
        position: 'fixed',
        inset: 0,
        backgroundColor: 'rgba(15, 23, 42, 0.72)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 99999,
        padding: '16px',
      }}
      {...backdropDismissHandlers(onClose)}
    >
      <div
        className="f-modal"
        style={{
          width: '100%',
          maxWidth: '460px',
          background: '#ffffff',
          borderRadius: '12px',
          boxShadow: '0 20px 25px -5px rgba(0, 0, 0, 0.1), 0 10px 10px -5px rgba(0, 0, 0, 0.04)',
          overflow: 'hidden',
          border: '1px solid #e2e8f0',
        }}
      >
        {/* Header */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '16px 20px',
            borderBottom: '1px solid #f1f5f9',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
            <div
              style={{
                width: 36,
                height: 36,
                borderRadius: '50%',
                background: iconBg,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                color: iconColor,
                flexShrink: 0,
              }}
            >
              {isDanger ? <Trash2 size={18} /> : <AlertTriangle size={18} />}
            </div>
            <h3 style={{ margin: 0, fontSize: '1.05rem', fontWeight: 700, color: '#0f172a' }}>
              {title}
            </h3>
          </div>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              style={{
                background: 'none',
                border: 'none',
                color: '#94a3b8',
                cursor: 'pointer',
                padding: 4,
                borderRadius: 4,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
              title="Close"
            >
              <X size={18} />
            </button>
          )}
        </div>

        {/* Body */}
        <div style={{ padding: '20px', color: '#334155', fontSize: '.9rem', lineHeight: 1.5 }}>
          {typeof message === 'string' ? <p style={{ margin: 0 }}>{message}</p> : message}

          {/* Don't show again checkbox */}
          {storageKey && (
            <label
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 8,
                marginTop: 18,
                padding: '10px 12px',
                background: '#f8fafc',
                border: '1px solid #e2e8f0',
                borderRadius: 6,
                cursor: 'pointer',
                userSelect: 'none',
              }}
            >
              <input
                type="checkbox"
                checked={dontAskAgain}
                onChange={(e) => setDontAskAgain(e.target.checked)}
                style={{ width: 16, height: 16, accentColor: '#2563eb', cursor: 'pointer' }}
              />
              <span style={{ fontSize: '.84rem', color: '#475569', fontWeight: 500 }}>
                Don't show this confirmation again on this device
              </span>
            </label>
          )}
        </div>

        {/* Footer */}
        <div
          style={{
            display: 'flex',
            justifyContent: 'flex-end',
            gap: '10px',
            padding: '14px 20px',
            background: '#f8fafc',
            borderTop: '1px solid #f1f5f9',
          }}
        >
          <button
            type="button"
            className="f-btn"
            onClick={onClose}
            style={{
              padding: '8px 16px',
              borderRadius: '6px',
              border: '1px solid #cbd5e1',
              background: '#ffffff',
              color: '#475569',
              fontWeight: 600,
              cursor: 'pointer',
              fontSize: '.85rem',
            }}
          >
            {cancelText}
          </button>
          <button
            type="button"
            className="f-btn"
            onClick={handleConfirm}
            style={{
              padding: '8px 18px',
              borderRadius: '6px',
              border: 'none',
              background: btnBg,
              color: '#ffffff',
              fontWeight: 600,
              cursor: 'pointer',
              fontSize: '.85rem',
              display: 'flex',
              alignItems: 'center',
              gap: 6,
            }}
          >
            {isDanger && <Trash2 size={15} />}
            {confirmText}
          </button>
        </div>
      </div>
    </div>
  );
}
