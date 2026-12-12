/**
 * Shared pre-exam permission preflight helpers for macOS TCC, Windows ConsentStore,
 * and Chromium/QtWebEngine media device warm-up BEFORE fullscreen kiosk lockdown engages.
 */

export const PERMISSION_LABELS = {
  accessibility: 'Accessibility (Shortcut & Switch Lock)',
  input_monitoring: 'Input Monitoring (Global Key/Gesture Guard)',
  screen_recording: 'Screen Recording (Overlay Title Guard)',
  camera: 'Camera Access',
  microphone: 'Microphone Access',
  bluetooth: 'Bluetooth Access (Audio & Peripheral Guard)',
};

export async function probeMediaDevicesSummary() {
  const result = { hasVideoInput: false, hasAudioInput: false, videoCount: 0, audioCount: 0 };
  try {
    if (typeof navigator === 'undefined' || !navigator.mediaDevices?.enumerateDevices) {
      return result;
    }
    const devs = await navigator.mediaDevices.enumerateDevices();
    for (const d of devs || []) {
      if (d.kind === 'videoinput') result.videoCount += 1;
      else if (d.kind === 'audioinput') result.audioCount += 1;
    }
    result.hasVideoInput = result.videoCount > 0;
    result.hasAudioInput = result.audioCount > 0;
  } catch {
    /* ignore */
  }
  return result;
}

export async function warmMediaStreams({ video = false, audio = false } = {}) {
  if ((!video && !audio) || typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia) {
    return { ok: true, skipped: true };
  }
  let stream = null;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ video: !!video, audio: !!audio });
    return { ok: true, skipped: false };
  } catch (err) {
    return { ok: false, skipped: false, error: err?.message || String(err || 'Media permission denied') };
  } finally {
    try {
      stream?.getTracks?.().forEach((t) => t.stop());
    } catch {
      /* ignore */
    }
    if (stream) {
      await new Promise((r) => setTimeout(r, 220));
    }
  }
}

export async function checkDesktopPermissions({
  requireAgent = true,
  needCamera = true,
  needMic = false,
} = {}) {
  const media = await probeMediaDevicesSummary();
  const isNative = typeof window !== 'undefined' && !!window.ExamProctorShell?.isNative;
  let snap = {
    ok: true,
    platform: typeof navigator !== 'undefined' && /Mac/i.test(navigator.userAgent || '') ? 'macos' : 'windows',
    camera: 'undetermined',
    microphone: 'undetermined',
    bluetooth: 'undetermined',
    accessibility: 'granted',
    input_monitoring: 'granted',
    screen_recording: 'granted',
    missing: [],
    ready: true,
  };
  if (isNative && typeof window.ExamProctorShell?.checkPermissions === 'function') {
    try {
      const res = await window.ExamProctorShell.checkPermissions();
      if (res && typeof res === 'object') {
        snap = { ...snap, ...res };
      }
    } catch {
      /* ignore */
    }
  }

  const requiredKeys = [];
  if (snap.platform === 'macos' && requireAgent) {
    requiredKeys.push('accessibility', 'input_monitoring', 'bluetooth');
  } else if (snap.platform === 'windows' && requireAgent) {
    requiredKeys.push('bluetooth');
  }
  if (needCamera && media.hasVideoInput) {
    requiredKeys.push('camera');
  }
  if (needMic && media.hasAudioInput) {
    requiredKeys.push('microphone');
  }

  const requiredMissing = requiredKeys.filter((k) => !['granted', 'not_applicable'].includes(snap[k]));
  return {
    ...snap,
    media,
    requiredKeys,
    requiredMissing,
    requiredReady: requiredMissing.length === 0,
  };
}

export async function requestDesktopPermissions({
  kind = 'all',
  requireAgent = true,
  needCamera = true,
  needMic = false,
} = {}) {
  const isNative = typeof window !== 'undefined' && !!window.ExamProctorShell?.isNative;
  if (isNative && typeof window.ExamProctorShell?.requestPermission === 'function') {
    try {
      await window.ExamProctorShell.requestPermission(kind);
    } catch {
      /* ignore */
    }
  }
  const media = await probeMediaDevicesSummary();
  const wantCam = (kind === 'all' || kind === 'camera') && needCamera && media.hasVideoInput;
  const wantMic = (kind === 'all' || kind === 'microphone') && needMic && media.hasAudioInput;
  if (wantCam || wantMic) {
    await warmMediaStreams({ video: wantCam, audio: wantMic });
  }
  return checkDesktopPermissions({ requireAgent, needCamera, needMic });
}
