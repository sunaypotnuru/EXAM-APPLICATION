// Shared anomaly alert sound engine across Faculty, Admin, Dean, Exam Dept & Invigilator portals.

let _audioCtx = null;
let _unlocked = false;
let _lastBeepAt = 0;
let _wavDataUri = null;

function _buildGentleChimeWavDataUri() {
  if (_wavDataUri) return _wavDataUri;
  try {
    const sampleRate = 16000;
    const durationSec = 0.22;
    const numSamples = Math.floor(sampleRate * durationSec);
    const buf = new ArrayBuffer(44 + numSamples * 2);
    const view = new DataView(buf);
    const writeStr = (off, s) => {
      for (let i = 0; i < s.length; i += 1) view.setUint8(off + i, s.charCodeAt(i));
    };
    writeStr(0, 'RIFF');
    view.setUint32(4, 36 + numSamples * 2, true);
    writeStr(8, 'WAVE');
    writeStr(12, 'fmt ');
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, 'data');
    view.setUint32(40, numSamples * 2, true);

    for (let i = 0; i < numSamples; i += 1) {
      const t = i / sampleRate;
      const env = Math.min(1, t / 0.015) * Math.exp(-t * 14);
      const freq = t < 0.09 ? 660 : 880;
      const sample = Math.sin(2 * Math.PI * freq * t) * 0.26 * env;
      view.setInt16(44 + i * 2, Math.max(-32767, Math.min(32767, Math.round(sample * 32767))), true);
    }

    const bytes = new Uint8Array(buf);
    let bin = '';
    for (let i = 0; i < bytes.length; i += 1) bin += String.fromCharCode(bytes[i]);
    _wavDataUri = `data:audio/wav;base64,${btoa(bin)}`;
    return _wavDataUri;
  } catch {
    return '';
  }
}

export function isFacultyAudioEnabled() {
  try {
    return localStorage.getItem('uai_alert_sound') !== 'off';
  } catch {
    return true;
  }
}

export function unlockFacultyAudio() {
  if (typeof window === 'undefined') return null;
  _unlocked = true;
  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  if (AudioContextClass && !_audioCtx) {
    try {
      _audioCtx = new AudioContextClass();
    } catch {
      return null;
    }
  }
  if (_audioCtx && _audioCtx.state === 'suspended') {
    _audioCtx.resume().catch(() => {});
  }
  return _audioCtx;
}

if (typeof window !== 'undefined') {
  const _onGesture = () => {
    unlockFacultyAudio();
  };
  for (const evName of ['pointerdown', 'mousedown', 'keydown', 'touchstart', 'click']) {
    window.addEventListener(evName, _onGesture, { passive: true, capture: true });
  }
}

function _playOscillator(ctx, severity) {
  const sev = String(severity || 'MEDIUM').toUpperCase();
  const f1 = sev === 'CRITICAL' ? 880 : sev === 'HIGH' ? 760 : 640;
  const f2 = sev === 'CRITICAL' ? 1046 : sev === 'HIGH' ? 920 : 780;
  const t0 = ctx.currentTime;

  const o = ctx.createOscillator();
  const g = ctx.createGain();
  o.type = 'sine';
  o.frequency.setValueAtTime(f1, t0);
  o.frequency.setValueAtTime(f2, t0 + 0.08);
  g.gain.setValueAtTime(0.001, t0);
  g.gain.linearRampToValueAtTime(0.11, t0 + 0.015);
  g.gain.exponentialRampToValueAtTime(0.001, t0 + 0.22);
  o.connect(g);
  g.connect(ctx.destination);
  o.start(t0);
  o.stop(t0 + 0.23);
}

function _playWavFallback() {
  try {
    const uri = _buildGentleChimeWavDataUri();
    if (!uri || typeof Audio === 'undefined') return;
    const a = new Audio(uri);
    a.volume = 0.55;
    a.play().catch(() => {});
  } catch { /* ignore */ }
}

export function playFacultyAnomalyBeep(severity = 'MEDIUM', { force = false } = {}) {
  if (typeof window === 'undefined') return false;
  if (!force && !isFacultyAudioEnabled()) return false;
  const now = Date.now();
  if (!force && now - _lastBeepAt < 450) return false;
  _lastBeepAt = now;

  if (force) unlockFacultyAudio();

  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  if (!AudioContextClass) {
    _playWavFallback();
    return true;
  }

  // Always try creating/resuming AudioContext (works immediately in QtWebEngine and after any gesture in browsers)
  if (!_audioCtx && (_unlocked || force || window.ExamProctorShell?.isNative)) {
    try {
      _audioCtx = new AudioContextClass();
    } catch { /* ignore */ }
  }
  const ctx = _audioCtx;
  if (!ctx) {
    _playWavFallback();
    return true;
  }

  if (ctx.state === 'running') {
    try {
      _playOscillator(ctx, severity);
      return true;
    } catch {
      _playWavFallback();
      return true;
    }
  }

  ctx.resume()
    .then(() => {
      if (ctx.state === 'running') {
        _playOscillator(ctx, severity);
      } else {
        _playWavFallback();
      }
    })
    .catch(() => {
      _playWavFallback();
    });
  return true;
}
