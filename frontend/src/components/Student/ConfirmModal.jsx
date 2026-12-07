import React, { useEffect } from 'react';
import { AlertTriangle, Trash2, RotateCcw, X } from 'lucide-react';
import { backdropDismissHandlers } from '../../utils/backdropDismiss';

export default function ConfirmModal({
  isOpen,
  title = 'Confirmation Required',
  message,
  confirmText = 'Confirm',
  cancelText = 'Cancel',
  confirmStyle = 'danger', // 'danger' | 'warning' | 'primary'
  icon = 'alert', // 'alert' | 'trash' | 'reset'
  onConfirm,
  onClose,
}) {
  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen, onConfirm, onClose]);

  if (!isOpen) return null;

  const btnBg =
    confirmStyle === 'danger'
      ? '#dc2626'
      : confirmStyle === 'warning'
      ? '#d97706'
      : '#2563eb';

  const btnHoverBg =
    confirmStyle === 'danger'
      ? '#b91c1c'
      : confirmStyle === 'warning'
      ? '#b45309'
      : '#1d4ed8';

  const iconColor =
    confirmStyle === 'danger'
      ? '#f87171'
      : confirmStyle === 'warning'
      ? '#fbbf24'
      : '#60a5fa';

  return (
    <div
      role="dialog"
      aria-modal="true"
      style={{
        position: 'fixed',
        inset: 0,
        backgroundColor: 'rgba(5, 10, 22, 0.88)',
        zIndex: 11500,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '16px',
      }}
      {...backdropDismissHandlers(onClose)}
    >
      <div
        style={{
          width: '100%',
          maxWidth: '440px',
          backgroundColor: '#0f172a',
          border: '1px solid #334155',
          borderRadius: '12px',
          boxShadow: '0 25px 50px -12px rgba(0, 0, 0, 0.75)',
          overflow: 'hidden',
          color: '#e2e8f0',
          animation: 'fadeIn 0.15s ease-out',
        }}
      >
        {/* Header */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '14px 18px',
            backgroundColor: '#0a0f1d',
            borderBottom: '1px solid #1e293b',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            {icon === 'trash' ? (
              <Trash2 size={18} color={iconColor} />
            ) : icon === 'reset' ? (
              <RotateCcw size={18} color={iconColor} />
            ) : (
              <AlertTriangle size={18} color={iconColor} />
            )}
            <span style={{ fontWeight: 700, fontSize: '15px', color: '#f8fafc' }}>
              {title}
            </span>
          </div>
          <button
            onClick={onClose}
            style={{
              background: 'transparent',
              border: 'none',
              color: '#94a3b8',
              cursor: 'pointer',
              display: 'flex',
              padding: '4px',
              borderRadius: '4px',
            }}
          >
            <X size={16} />
          </button>
        </div>

        {/* Body Message */}
        <div style={{ padding: '18px 20px', fontSize: '13px', lineHeight: 1.6, color: '#cbd5e1' }}>
          {message}
        </div>

        {/* Footer Actions */}
        <div
          style={{
            padding: '12px 18px',
            backgroundColor: '#0a0f1d',
            borderTop: '1px solid #1e293b',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'flex-end',
            gap: '10px',
          }}
        >
          <button
            type="button"
            onClick={onClose}
            style={{
              background: '#1e293b',
              border: '1px solid #334155',
              color: '#cbd5e1',
              padding: '6px 14px',
              borderRadius: '6px',
              cursor: 'pointer',
              fontWeight: 500,
              fontSize: '13px',
            }}
          >
            {cancelText}
          </button>
          <button
            type="button"
            onClick={() => {
              onConfirm();
              onClose();
            }}
            style={{
              background: btnBg,
              border: 'none',
              color: '#ffffff',
              padding: '6px 16px',
              borderRadius: '6px',
              cursor: 'pointer',
              fontWeight: 600,
              fontSize: '13px',
              boxShadow: '0 2px 4px rgba(0, 0, 0, 0.3)',
            }}
            onMouseOver={(e) => (e.currentTarget.style.backgroundColor = btnHoverBg)}
            onMouseOut={(e) => (e.currentTarget.style.backgroundColor = btnBg)}
          >
            {confirmText}
          </button>
        </div>
      </div>
    </div>
  );
}
