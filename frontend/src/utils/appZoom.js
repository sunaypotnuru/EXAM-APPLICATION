import { isMac } from '../services/api';

let _currentZoom = 1.0;
const MIN_ZOOM = 0.7;
const MAX_ZOOM = 1.6;

export function getAppZoom() {
  return _currentZoom;
}

export function applyAppZoom(nextZoom) {
  const clamped = Math.round(Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, Number(nextZoom) || 1.0)) * 100) / 100;
  _currentZoom = clamped;
  if (typeof window !== 'undefined') {
    if (window.ExamProctorShell && typeof window.ExamProctorShell.setZoomFactor === 'function') {
      try {
        window.ExamProctorShell.setZoomFactor(clamped);
      } catch { /* ignore */ }
    } else if (typeof document !== 'undefined' && document.documentElement) {
      document.documentElement.style.zoom = clamped === 1 ? '' : String(clamped);
    }
    try {
      window.dispatchEvent(new Event('resize'));
      window.dispatchEvent(new CustomEvent('uai:app-zoom', { detail: { zoom: clamped } }));
    } catch { /* ignore */ }
  }
  return clamped;
}

export function stepAppZoom(delta) {
  return applyAppZoom(_currentZoom + delta);
}

export function resetAppZoom() {
  return applyAppZoom(1.0);
}

export function matchAppZoomShortcut(e) {
  if (!e || e.altKey) return null;
  const mac = isMac();
  const hasMod = mac ? (e.metaKey && !e.ctrlKey) : (e.ctrlKey && !e.metaKey);
  if (!hasMod) return null;
  const k = typeof e.key === 'string' ? e.key : '';
  const code = typeof e.code === 'string' ? e.code : '';
  if (k === '=' || k === '+' || code === 'Equal' || code === 'NumpadAdd') return 'in';
  if (k === '-' || k === '_' || code === 'Minus' || code === 'NumpadSubtract') return 'out';
  if (k === '0' || code === 'Digit0' || code === 'Numpad0') return 'reset';
  return null;
}

export function installAppZoomHandler() {
  if (typeof window === 'undefined') return () => {};
  const onKeyDown = (e) => {
    const action = matchAppZoomShortcut(e);
    if (!action) return;
    e.preventDefault();
    e.stopPropagation();
    if (action === 'in') stepAppZoom(0.1);
    else if (action === 'out') stepAppZoom(-0.1);
    else resetAppZoom();
  };
  window.addEventListener('keydown', onKeyDown, true);
  return () => {
    window.removeEventListener('keydown', onKeyDown, true);
  };
}
