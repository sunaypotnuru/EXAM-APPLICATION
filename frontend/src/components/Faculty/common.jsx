import React, { useEffect, useRef, useState } from 'react';
import { X, Inbox } from 'lucide-react';
import { facultyApi } from '../../services/api';
import { backdropDismissHandlers } from '../../utils/backdropDismiss';

export function AuthImage({ path, alt = '', onLoad, onError, loading, ...rest }) {
  const [src, setSrc] = useState('');
  const [visible, setVisible] = useState(() => loading !== 'lazy');
  const holderRef = useRef(null);

  useEffect(() => {
    if (visible || loading !== 'lazy') return undefined;
    const el = holderRef.current;
    if (!el || typeof IntersectionObserver === 'undefined') {
      setVisible(true);
      return undefined;
    }
    const obs = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) {
        setVisible(true);
        obs.disconnect();
      }
    }, { rootMargin: '180px' });
    obs.observe(el);
    return () => obs.disconnect();
  }, [loading, visible]);

  useEffect(() => {
    if (!path || !visible) return undefined;
    let revoked = false;
    let url = '';
    const ac = new AbortController();
    facultyApi.fetchBlobUrl(path, ac.signal)
      .then((u) => {
        if (revoked) { window.URL.revokeObjectURL(u); return; }
        url = u;
        setSrc(u);
      })
      .catch((err) => {
        if (!revoked && err?.name !== 'AbortError' && onError) onError(err);
      });
    return () => {
      revoked = true;
      ac.abort();
      if (url) window.URL.revokeObjectURL(url);
    };
  }, [path, visible]); // eslint-disable-line react-hooks/exhaustive-deps
  const activeSrc = path ? src : '';
  if (!activeSrc) return <div ref={holderRef} className="f-muted" style={{ fontSize: '.78rem' }}>Loading image…</div>;
  return <img src={activeSrc} alt={alt} decoding="async" onLoad={onLoad} onError={onError} {...rest} />;
}

// ---------------------------------------------------------------- badges
export function StatusBadge({ status }) {
  const s = (status || '').toUpperCase();
  return <span className={`badge badge-${s.toLowerCase()}`}>{s === 'LAUNCHED' ? 'LIVE' : s}</span>;
}

export function CandidateStatus({ c }) {
  if (c.status === 'SUBMITTED') return <StatusBadge status="SUBMITTED" />;
  if (c.is_evacuated) return <span className="badge badge-warning" style={{ background: '#b45309', color: '#fff' }}>EVACUATED</span>;
  if (c.is_locked) return <span className="badge badge-locked">LOCKED</span>;
  if (c.is_paused) return <span className="badge badge-paused">VIVA</span>;
  if (c.status === 'REGISTERED') return <span className="badge badge-registered">NOT STARTED</span>;
  return <StatusBadge status={c.status} />;
}

export function SetBadge({ set }) {
  const l = (set || 'SET_A').split('_')[1] || 'A';
  return <span className={`set-badge set-badge-${l.toLowerCase()}`}>{l}</span>;
}

export function Sev({ s }) {
  return <span className={`sev sev-${s}`}>{s}</span>;
}

// ---------------------------------------------------------------- layout bits
export function Modal({ title, subtitle, onClose, children, width = 640, footer, closeDisabled = false }) {
  const bgRef = useRef(null);
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== 'Escape' || !onClose || closeDisabled) return;
      const all = document.querySelectorAll('.f-modal-bg');
      if (all.length && all[all.length - 1] !== bgRef.current) return;
      onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose, closeDisabled]);

  return (
    <div ref={bgRef} className="f-modal-bg" role="dialog" aria-modal="true" {...backdropDismissHandlers(onClose, closeDisabled)}>
      <div className="f-modal" style={{ maxWidth: `min(${width}px, 94vw)`, width: '100%' }}>
        <div className="f-modal-head">
          <div><h3>{title}</h3>{subtitle && <p>{subtitle}</p>}</div>
          {onClose && <button type="button" aria-label="Close modal" className="f-icon-btn" disabled={closeDisabled} onClick={() => !closeDisabled && onClose()}><X size={18} /></button>}
        </div>
        <div className="f-modal-body">{children}</div>
        {footer && <div className="f-modal-foot">{footer}</div>}
      </div>
    </div>
  );
}

export function Drawer({ title, subtitle, onClose, children, width = 880, actions }) {
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape' && onClose && !document.querySelector('.f-modal-bg')) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <div className="f-drawer-bg" role="dialog" aria-modal="true" {...backdropDismissHandlers(onClose)}>
      <div className="f-drawer" style={{ width }}>
        <div className="f-drawer-head">
          <div style={{ minWidth: 0, flex: '1 1 260px' }}><h3>{title}</h3>{subtitle && <p>{subtitle}</p>}</div>
          <div style={{ display: 'flex', gap: 8, alignItems: 'flex-start' }}>
            {actions}
            {onClose && <button type="button" aria-label="Close drawer" className="f-icon-btn" style={{ flexShrink: 0 }} onClick={onClose}><X size={18} /></button>}
          </div>
        </div>
        <div className="f-drawer-body">{children}</div>
      </div>
    </div>
  );
}

export function Stat({ icon: Icon, label, value, tone = 'blue', hint }) {
  return (
    <div className={`f-stat tone-${tone}`}>
      <div className="f-stat-icon">{Icon && <Icon size={20} />}</div>
      <div>
        <div className="f-stat-val">{value}</div>
        <div className="f-stat-label">{label}</div>
        {hint && <div className="f-stat-hint">{hint}</div>}
      </div>
    </div>
  );
}

export function Empty({ text = 'Nothing here yet.', icon: Icon = Inbox, children }) {
  return (
    <div className="f-empty">
      <Icon size={34} />
      <p>{text}</p>
      {children}
    </div>
  );
}

export function Field({ label, hint, children, span }) {
  return (
    <label className="f-field" style={span ? { gridColumn: `span ${span}` } : undefined}>
      <span>{label}</span>
      {children}
      {hint && <small>{hint}</small>}
    </label>
  );
}

export function Toggle({ checked, onChange, label, hint, disabled = false }) {
  return (
    <label className={`f-toggle ${disabled ? 'disabled' : ''}`}>
      <input type="checkbox" checked={!!checked} disabled={disabled} onChange={(e) => !disabled && onChange(e.target.checked)} />
      <i />
      <div><b>{label}</b>{hint && <small>{hint}</small>}</div>
    </label>
  );
}

export { default as FacultyConfirmModal } from './FacultyConfirmModal';
