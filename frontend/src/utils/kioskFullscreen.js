/**
 * Fullscreen & native shell viewport helpers.
 * Uses generous tolerance (32px) so fractional Windows DPI scaling (125%/150%/175%),
 * browser zoom, or macOS menu-bar/notch offsets never trigger phantom fullscreen drops.
 */
export function isNativeKioskFs() {
  if (typeof window === 'undefined' || !window.ExamProctorShell?.isNative) return false;
  if (window.ExamProctorShell?.isKioskLocked === true) return true;
  if (typeof screen === 'undefined') return true;
  const sw = Number(screen.width || 0);
  const sh = Number(screen.height || 0);
  const aw = Number(screen.availWidth || sw);
  const ah = Number(screen.availHeight || sh);
  const iw = Number(window.innerWidth || 0);
  const ih = Number(window.innerHeight || 0);
  const tol = 32;
  const matchesScreen = sw > 0 && sh > 0 && Math.abs(iw - sw) <= tol && Math.abs(ih - sh) <= tol;
  const matchesAvail = aw > 0 && ah > 0 && Math.abs(iw - aw) <= tol && Math.abs(ih - ah) <= tol;
  const ow = Number(window.outerWidth || 0);
  const oh = Number(window.outerHeight || 0);
  const matchesOuter = sw > 0 && sh > 0 && ow >= sw - tol && oh >= sh - tol && iw >= ow - tol && ih >= oh - tol;
  return matchesScreen || matchesAvail || matchesOuter;
}

export function isExamFullscreen() {
  if (typeof document === 'undefined') return true;
  return !!(document.fullscreenElement || document.webkitFullscreenElement || isNativeKioskFs());
}
