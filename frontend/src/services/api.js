/**
 * UAI LAB EXAMINATIONS — API & WEBSOCKET CLIENT
 * Every request carries a bearer token (student or faculty). Tokens live in
 * sessionStorage so they die with the kiosk browser window.
 */

const API = '/api';

// Inside the kiosk launcher the browser profile is private to the exam, so store the kiosk
// session flag in sessionStorage (window/tab scoped) rather than mutating localStorage forever.
const _IS_KIOSK = (() => {
  try {
    if (new URLSearchParams(window.location.search).get('kiosk') === '1') {
      sessionStorage.setItem('uai_kiosk', '1');
    }
    try { localStorage.removeItem('uai_kiosk'); } catch { /* ignore */ }
    return sessionStorage.getItem('uai_kiosk') === '1';
  } catch { return false; }
})();
const area = () => sessionStorage;

const store = {
  get(key) { try { return area().getItem(key); } catch { return null; } },
  set(key, val) {
    try {
      if (val == null) {
        area().removeItem(key);
      } else {
        area().setItem(key, val);
      }
    } catch { /* ignore */ }
  },
};

export const draftStore = {
  get: (key) => store.get(key),
  set: (key, val) => store.set(key, val),
  remove: (key) => store.set(key, null),
};

const _isNativeAppRuntime = () => {
  const { isStudentNative, isFacultyNative } = detectNativeRuntime();
  return isStudentNative || isFacultyNative;
};

export const tokens = {
  student: () => store.get('uai_student_token'),
  setStudent: (t) => store.set('uai_student_token', t),
  portal: () => {
    if (_isNativeAppRuntime()) {
      try { return localStorage.getItem('uai_portal_token') || store.get('uai_portal_token'); } catch { return store.get('uai_portal_token'); }
    }
    try { localStorage.removeItem('uai_portal_token'); } catch { /* ignore */ }
    return store.get('uai_portal_token');
  },
  setPortal: (t) => {
    store.set('uai_portal_token', t);
    try {
      if (t && _isNativeAppRuntime()) localStorage.setItem('uai_portal_token', t);
      else localStorage.removeItem('uai_portal_token');
    } catch { /* ignore */ }
  },
  faculty: () => {
    if (_isNativeAppRuntime()) {
      return store.get('uai_faculty_token') || (() => { try { return localStorage.getItem('uai_faculty_token'); } catch { return null; } })();
    }
    try { localStorage.removeItem('uai_faculty_token'); } catch { /* ignore */ }
    return store.get('uai_faculty_token');
  },
  setFaculty: (t, remember = true) => {
    store.set('uai_faculty_token', t);
    try {
      if (remember && t && _isNativeAppRuntime()) localStorage.setItem('uai_faculty_token', t);
      else localStorage.removeItem('uai_faculty_token');
    } catch { /* ignore */ }
  },
};

/** Stable, privacy-light device fingerprint (detects a change of machine/browser mid-exam). */
export function deviceFingerprint() {
  const parts = [
    typeof navigator !== 'undefined' ? navigator.userAgent : '',
    typeof navigator !== 'undefined' ? navigator.language : '',
    typeof navigator !== 'undefined' ? navigator.platform : '',
    typeof navigator !== 'undefined' ? navigator.hardwareConcurrency : '',
    typeof screen !== 'undefined' ? screen.width : '',
    typeof screen !== 'undefined' ? screen.height : '',
    typeof screen !== 'undefined' ? screen.colorDepth : '',
    typeof Intl !== 'undefined' ? Intl.DateTimeFormat().resolvedOptions().timeZone : '',
  ].join('|');
  let h = 0x811c9dc5;
  for (let i = 0; i < parts.length; i += 1) { h ^= parts.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
  return `fp${h.toString(16)}${parts.length.toString(16)}`;
}

/**
 * Which kind of workstation this browser runs on: 'windows' | 'macos' | 'linux' | 'unsupported'.
 * 'unsupported' = phones, tablets and Chromebooks, where no security agent can run.
 */
export function detectPlatform() {
  if (typeof navigator === 'undefined') return 'windows';
  const ua = (navigator.userAgent || '').toLowerCase();
  const chPlat = (navigator.userAgentData?.platform || '').toLowerCase();
  const navPlat = (navigator.platform || '').toLowerCase();
  const plat = chPlat || navPlat;
  const isExplicitMobileUa = /android|iphone|ipad|ipod|blackberry|bb10|iemobile|windows phone|opera mini|opera mobi|kindle|silk\/|cros|\bmobile\b|\btablet\b/.test(ua);
  const uaMobile = navigator.userAgentData?.mobile === true
    || /^(android|ios|chrome os|chromeos)$/i.test(navigator.userAgentData?.platform || '');
  const isWindowsDesktop = (plat.includes('win') || navPlat.includes('win') || ua.includes('windows nt'))
    && !isExplicitMobileUa
    && !uaMobile;
  if (isWindowsDesktop) return 'windows';
  const isTouchOnlyNoMouse = typeof window !== 'undefined'
    && typeof window.matchMedia === 'function'
    && (navigator.maxTouchPoints || 0) > 0
    && window.matchMedia('(pointer: coarse)').matches
    && !window.matchMedia('(any-pointer: fine)').matches;
  const isLinuxArmTouch = (plat.includes('linux') || navPlat.includes('linux'))
    && /arm|aarch64/i.test(`${plat} ${navPlat} ${ua}`)
    && (navigator.maxTouchPoints || 0) > 1;
  const isMacTabletSpoof = plat.includes('mac')
    && (navigator.maxTouchPoints || 0) > 1
    && isTouchOnlyNoMouse
    && chPlat !== 'macos';
  if (
    isExplicitMobileUa
    || isMacTabletSpoof
    || uaMobile
    || (isTouchOnlyNoMouse && chPlat !== 'macos')
    || isLinuxArmTouch
  ) return 'unsupported';
  if (plat.includes('mac') || ua.includes('macintosh')) return 'macos';
  if (plat.includes('win') || ua.includes('windows')) return 'windows';
  if (plat.includes('linux') || ua.includes('linux') || ua.includes('x11')) return 'linux';
  return 'windows';
}

export const isMac = () => detectPlatform() === 'macos';

let _cachedMacArch = null;
try {
  if (typeof navigator !== 'undefined' && typeof navigator.userAgentData?.getHighEntropyValues === 'function') {
    navigator.userAgentData.getHighEntropyValues(['architecture']).then((vals) => {
      const a = String(vals?.architecture || '').toLowerCase();
      if (a.includes('arm')) _cachedMacArch = 'arm64';
      else if (a.includes('x86')) _cachedMacArch = 'x86_64';
    }).catch(() => {});
  }
} catch { /* ignore */ }

/** Best-effort macOS CPU architecture ('arm64' | 'x86_64') for Download Gate links. */
export function detectMacArch() {
  if (_cachedMacArch) return _cachedMacArch;
  let gl = null;
  try {
    if (typeof document !== 'undefined') {
      const c = document.createElement('canvas');
      gl = c.getContext('webgl') || c.getContext('experimental-webgl');
      if (gl) {
        const dbg = gl.getExtension('WEBGL_debug_renderer_info');
        const renderer = dbg ? String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) || '') : String(gl.getParameter(gl.RENDERER) || '');
        const low = renderer.toLowerCase();
        if (/\bapple\s+m\d|\bapple\s+gpu\b/.test(low)) {
          _cachedMacArch = 'arm64';
          return 'arm64';
        }
        if (/\bintel\b|\bamd\b|\bradeon\b/.test(low)) {
          _cachedMacArch = 'x86_64';
          return 'x86_64';
        }
      }
    }
  } catch { /* ignore */ } finally {
    try { gl?.getExtension('WEBGL_lose_context')?.loseContext(); } catch { /* ignore */ }
  }
  return 'arm64';
}

const _resolveInstallerArch = (os, arch) => {
  if (arch) return arch;
  return os === 'macos' ? detectMacArch() : '';
};

export function syncDesktopChrome(cfg = {}) {
  try {
    if (typeof window !== 'undefined' && typeof window.ExamProctorShell?.syncTitleBar === 'function') {
      window.ExamProctorShell.syncTitleBar(cfg);
    }
  } catch { /* ignore outside QtWebEngine */ }
}

export function detectNativeRuntime() {
  if (typeof navigator === 'undefined') {
    return { isStudentNative: false, isFacultyNative: false };
  }
  const ua = navigator.userAgent || '';
  return {
    isStudentNative: ua.includes('ExamProctor/') && !ua.includes('ExamProctorFaculty/') && /Chrome\/\d+/.test(ua),
    isFacultyNative: ua.includes('ExamProctorFaculty/') && /Chrome\/\d+/.test(ua),
  };
}

/**
 * Enforce native ExamProctor Desktop Runtime for Student Examination views.
 * External browsers (including Chrome, Edge, Opera, Brave, Firefox, Safari) are
 * restricted to Portal Sign-In & Installer Download Gate only.
 */
export function detectBrowser() {
  if (typeof navigator === 'undefined') return { allowed: true, name: 'ExamProctor', reason: '' };
  const ua = navigator.userAgent || '';
  const chBrands = Array.isArray(navigator.userAgentData?.brands)
    ? navigator.userAgentData.brands.map((b) => String(b?.brand || '').toLowerCase())
    : [];

  if (typeof navigator.brave === 'object' && navigator.brave !== null) {
    return { allowed: false, name: 'Brave', reason: 'External browsers cannot launch live exams. Download ExamProctor Desktop.' };
  }
  const forbiddenUaTokens = [
    ['Edg/', 'Microsoft Edge'],
    ['EdgA/', 'Microsoft Edge'],
    ['EdgiOS/', 'Microsoft Edge'],
    ['OPR/', 'Opera'],
    ['Opera', 'Opera'],
    ['OPGX/', 'Opera GX'],
    ['Firefox/', 'Mozilla Firefox'],
    ['FxiOS/', 'Mozilla Firefox'],
    ['Vivaldi/', 'Vivaldi'],
    ['YaBrowser/', 'Yandex Browser'],
    ['DuckDuckGo/', 'DuckDuckGo'],
    ['SamsungBrowser/', 'Samsung Internet'],
    ['UCBrowser/', 'UC Browser'],
    ['Whale/', 'Naver Whale'],
    ['CocCoc/', 'CocCoc'],
    ['Comet/', 'Comet'],
    ['Electron/', 'Electron'],
    ['HeadlessChrome/', 'Headless Browser'],
    ['PhantomJS/', 'Headless Browser'],
  ];
  for (const [tok, label] of forbiddenUaTokens) {
    if (ua.includes(tok)) {
      return { allowed: false, name: label, reason: `${label} is limited to sign-in & download. Open ExamProctor Desktop to take exams.` };
    }
  }
  if (ua.includes('ExamProctor/') && !ua.includes('ExamProctorFaculty/') && /Chrome\/\d+/.test(ua)) {
    return { allowed: true, name: 'ExamProctor', reason: '' };
  }
  if (chBrands.length > 0) {
    for (const [needle, label] of [
      ['edge', 'Microsoft Edge'],
      ['opera', 'Opera'],
      ['brave', 'Brave'],
      ['vivaldi', 'Vivaldi'],
      ['yandex', 'Yandex Browser'],
      ['whale', 'Naver Whale'],
      ['duckduckgo', 'DuckDuckGo'],
      ['electron', 'Electron'],
    ]) {
      if (chBrands.some((b) => b.includes(needle))) {
        return { allowed: false, name: label, reason: `${label} cannot enter examinations directly. Install ExamProctor Desktop.` };
      }
    }
    if (chBrands.some((b) => b.includes('google chrome'))) {
      return { allowed: false, name: 'Google Chrome', reason: 'External Google Chrome is for sign-in and downloading ExamProctor only.' };
    }
  }
  if (/Chrome\/\d+/.test(ua) && ua.includes('AppleWebKit/')) {
    return { allowed: false, name: 'Google Chrome', reason: 'External browser detected. Open ExamProctor Desktop to enter your exam.' };
  }
  const guess = ua.includes('Safari/') ? 'Safari' : 'External Browser';
  return { allowed: false, name: guess, reason: `${guess} cannot enter live exams. Install and open ExamProctor Desktop.` };
}

/**
 * Inspects WebGL renderer/vendor strings and userAgent tokens for hypervisor
 * virtual graphics adapters (VMware SVGA, VirtualBox, virgl/QXL, Parallels, llvmpipe).
 * Does NOT flag bare-metal GPUs or headless SwiftShader.
 */
export function detectVirtualMachine() {
  let gl = null;
  try {
    const ua = (typeof navigator !== 'undefined' ? navigator.userAgent : '').toLowerCase();
    for (const tok of ['virtualbox', 'vmware', 'parallels', 'qemu']) {
      if (ua.includes(tok)) return `VM Browser UA (${tok})`;
    }
    const isNativeLinuxDesktop = ua.includes('examproctor') && ua.includes('linux');
    if (typeof document !== 'undefined') {
      const canvas = document.createElement('canvas');
      gl = canvas.getContext('webgl') || canvas.getContext('experimental-webgl') || canvas.getContext('webgl2');
      if (gl) {
        const dbg = gl.getExtension('WEBGL_debug_renderer_info');
        const parts = [];
        if (dbg) {
          parts.push(String(gl.getParameter(dbg.UNMASKED_VENDOR_WEBGL) || ''));
          parts.push(String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) || ''));
        }
        parts.push(String(gl.getParameter(gl.VENDOR) || ''));
        parts.push(String(gl.getParameter(gl.RENDERER) || ''));
        const gpu = parts.join(' ').toLowerCase();
        const vmGpuSignatures = [
          ['vmware', 'VMware SVGA'],
          ['svga3d', 'VMware SVGA3D'],
          ['virtualbox', 'VirtualBox Graphics'],
          ['vbox', 'VirtualBox Graphics'],
          ['innotek', 'VirtualBox Graphics'],
          ['virgl', 'QEMU/KVM VirGL'],
          ['red hat, inc.', 'QEMU/KVM RedHat Virtual GPU'],
          ['qxl', 'QEMU QXL Display'],
          ['bochs', 'QEMU/Bochs Display'],
          ['parallels', 'Parallels Display'],
          ['llvmpipe', 'Software/VM CPU Renderer (llvmpipe)'],
          ['softpipe', 'Software/VM CPU Renderer (softpipe)'],
        ];
        for (const [needle, label] of vmGpuSignatures) {
          if (isNativeLinuxDesktop && (needle === 'llvmpipe' || needle === 'softpipe')) {
            continue;
          }
          if (gpu.includes(needle)) {
            return `${label} (WebGL)`;
          }
        }
      }
    }
  } catch { /* ignore WebGL errors */ } finally {
    try { gl?.getExtension('WEBGL_lose_context')?.loseContext(); } catch { /* ignore */ }
  }
  return '';
}

export const PLATFORM_META = {
  windows: { label: 'Windows 10/11', ext: 'exe' },
  macos: { label: 'macOS', ext: 'dmg' },
  linux: { label: 'Linux', ext: 'AppImage' },
};

export class ApiError extends Error {
  constructor(status, detail) { super(detail); this.status = status; }
}

async function request(kind, method, path, body, opts = {}) {
  const token = kind === 'student'
    ? tokens.student()
    : kind === 'portal'
      ? tokens.portal()
      : kind === 'faculty'
        ? tokens.faculty()
        : null;
  const headers = {};
  if (detectPlatform() === 'unsupported') {
    headers['X-Client-Device'] = 'mobile';
  }
  if (kind === 'student' || path === '/student/login' || path === '/student/bootstrap-login') {
    const br = detectBrowser();
    headers['X-Client-Browser'] = br.allowed ? 'chrome' : `non-chrome:${br.name}`;
  }
  if (token) headers.Authorization = `Bearer ${token}`;
  let payload;
  if (body instanceof FormData) payload = body;
  else if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body); }
  let res;
  try {
    res = await fetch(`${API}${path}`, { method, headers, body: payload, signal: opts.signal, keepalive: opts.keepalive });
  } catch (e) {
    if (e && e.name === 'AbortError') throw e;
    const macLanHint = isMac()
      ? ' On macOS 15+, check System Settings → Privacy & Security → Local Network and enable ExamProctor.'
      : '';
    throw new ApiError(0, `Network error — cannot reach the exam server.${macLanHint}`);
  }
  let text = '';
  try {
    text = await res.text();
  } catch {
    text = '';
  }
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = { detail: text }; }
  if (!res.ok) {
    const detail = (data && (typeof data.detail === 'string' ? data.detail : data.detail ? JSON.stringify(data.detail) : data.message)) || res.statusText;
    if (res.status === 401) window.dispatchEvent(new CustomEvent(`uai:${kind}-unauthorized`, { detail }));
    throw new ApiError(res.status, detail);
  }
  return data;
}

const s = (m, p, b, o) => request('student', m, p, b, o);
const pApi = (m, p, b, o) => request('portal', m, p, b, o);
const f = (m, p, b, o) => request('faculty', m, p, b, o);
const enc = encodeURIComponent;

export function wsUrl(path, params = {}) {
  const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
  const qs = new URLSearchParams(params).toString();
  return `${proto}://${window.location.host}${path}${qs ? `?${qs}` : ''}`;
}

async function _fetchBlob(kind, path, { signal, fallbackError = 'Download failed' } = {}) {
  const token = kind === 'student'
    ? tokens.student()
    : kind === 'portal'
      ? tokens.portal()
      : kind === 'faculty'
        ? tokens.faculty()
        : null;
  const res = await fetch(`${API}${path}`, {
    headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    signal,
  });
  if (!res.ok) {
    let detail = `${fallbackError} (${res.status})`;
    try {
      const json = await res.json();
      if (json?.detail) detail = typeof json.detail === 'string' ? json.detail : JSON.stringify(json.detail);
    } catch { /* ignore */ }
    if (res.status === 401) window.dispatchEvent(new CustomEvent(`uai:${kind}-unauthorized`, { detail }));
    throw new ApiError(res.status, detail);
  }
  return { blob: await res.blob(), disposition: res.headers.get('Content-Disposition') || '' };
}

export async function downloadNativeInstallerUrl(url, fallbackName = 'ExamProctorInstaller') {
  let res;
  try {
    res = await fetch(url, { method: 'HEAD', credentials: 'same-origin' });
  } catch {
    throw new ApiError(0, 'Network error — cannot reach the exam server to download the installer.');
  }
  if (!res.ok) {
    let detail = `Installer download failed (${res.status})`;
    if (res.status === 404) {
      detail = 'Installer package for this platform is not packaged on the server yet.';
    } else if (res.status === 429) {
      detail = 'Download rate limit reached — please wait a few seconds and retry.';
    } else if (res.status === 503) {
      detail = 'Server is temporarily busy — please retry in a moment.';
    }
    throw new ApiError(res.status, detail);
  }
  const disp = res.headers.get('Content-Disposition') || '';
  let filename = fallbackName;
  const match = disp.match(/filename="?([^";]+)"?/i);
  if (match && match[1]) filename = match[1].trim();
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.rel = 'noopener';
  a.style.display = 'none';
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  return filename;
}

function _triggerBlobDownload(blob, disposition, fallbackName = 'download') {
  let filename = fallbackName;
  const match = disposition.match(/filename="?([^";]+)"?/i);
  if (match && match[1]) filename = match[1].trim();
  const blobUrl = window.URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = blobUrl;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => window.URL.revokeObjectURL(blobUrl), 15000);
  return filename;
}

export function downloadUrl(path) {
  const t = tokens.faculty();
  return `${API}${path}${path.includes('?') ? '&' : '?'}token=${enc(t || '')}`;
}

export const studentApi = {
  login: (body) => request(null, 'POST', '/student/login', body),
  bootstrapLogin: (body) => request(null, 'POST', '/student/bootstrap-login', body),
  portalLogin: (body) => request(null, 'POST', '/student/portal-login', body),
  portalExams: () => pApi('GET', '/student/portal/exams'),
  portalExamDetail: (slotId) => pApi('GET', `/student/portal/exams/${enc(slotId)}`),
  portalTranscript: (slotId) => pApi('GET', `/student/portal/exams/${enc(slotId)}/transcript`),
  downloadPortalTranscript: async (slotId, fallbackName = 'Transcript.html') => {
    const { blob, disposition } = await _fetchBlob('portal', `/student/portal/exams/${enc(slotId)}/transcript/download`, { fallbackError: 'Transcript download failed' });
    return _triggerBlobDownload(blob, disposition, fallbackName);
  },
  portalLaunchExam: (slot_id, entry_password) => pApi('POST', '/student/portal/launch-exam', { slot_id, entry_password }),
  portalProfile: () => pApi('GET', '/student/portal/profile'),
  portalUpdateProfile: (profile_pic_b64) => pApi('POST', '/student/portal/profile', { profile_pic_b64 }),
  portalChangePassword: (current_password, new_password) => pApi('POST', '/student/portal/change-password', { current_password, new_password }),
  issueLaunchTicket: () => s('POST', '/student/launch-ticket', {}),
  installerUrl: (os = 'windows', arch = '') => {
    const effArch = _resolveInstallerArch(os, arch);
    return `${API}/kiosk/installer/${enc(os)}${effArch ? `?arch=${enc(effArch)}` : ''}`;
  },
  downloadInstaller: (os = 'windows', arch = '') => {
    const effArch = _resolveInstallerArch(os, arch);
    const fallback = os === 'macos'
      ? `ExamProctor-${effArch || 'arm64'}.pkg`
      : os === 'linux'
        ? 'examproctor.deb'
        : 'ExamProctorSetup-x64.exe';
    return downloadNativeInstallerUrl(studentApi.installerUrl(os, arch), fallback);
  },
  restoreScriptUrl: (os = 'windows') => {
    const target = os === 'macos' ? 'macos' : 'windows';
    return `${API}/kiosk/restore-script/${enc(target)}`;
  },
  downloadRestoreScript: (os = 'windows') => {
    const target = os === 'macos' ? 'macos' : 'windows';
    const fallback = target === 'macos'
      ? 'ExamProctor_Restore_macOS.sh'
      : 'ExamProctor_Restore_Windows.bat';
    return downloadNativeInstallerUrl(studentApi.restoreScriptUrl(target), fallback);
  },
  facultyInstallerUrl: (os = 'windows', arch = '') => {
    const effArch = _resolveInstallerArch(os, arch);
    return `${API}/kiosk/installer/${os === 'macos' ? 'faculty-macos' : 'faculty-windows'}${effArch ? `?arch=${enc(effArch)}` : ''}`;
  },
  downloadLaunchFile: async () => {
    const { blob, disposition } = await _fetchBlob('student', '/student/kiosk-launchfile', { fallbackError: 'Launch file download failed' });
    return _triggerBlobDownload(blob, disposition, 'ExamProctor.examproctor');
  },
  logout: () => s('POST', '/student/logout'),
  state: () => s('GET', '/student/state'),
  start: (vm_hint = '') => s('POST', '/student/start', { vm_hint }),
  paper: () => s('GET', '/student/paper'),
  files: () => s('GET', '/student/files'),
  save: (files, keystrokes = 0) => s('PUT', '/student/files', { files, keystrokes }),
  remove: (file_path) => s('POST', '/student/files/delete', { file_path }),
  rename: (old_path, new_path) => s('POST', '/student/files/rename', { old_path, new_path }),
  run: (entry_file, stdin, files) => s('POST', '/student/run', { entry_file, stdin, files }),
  tests: (test_id, files) => s('POST', '/student/tests/run', { test_id, ...(files ? { files } : {}) }),
  telemetry: (event_type, details) => s('POST', '/student/telemetry', { event_type, details }, { keepalive: true }),
  sendTelemetry: (event_type, details) => s('POST', '/student/telemetry', { event_type, details }, { keepalive: true }),
  viva: (action, password) => s('POST', '/student/viva', { action, password }),
  unlock: (password) => s('POST', '/student/unlock', { password }),
  submit: (password, files) => s('POST', '/student/submit', { password, files }),
  mcqQuestions: () => s('GET', '/student/mcq/questions'),
  mcqResponse: (question_id, selected_option, marked_review) => s('POST', '/student/mcq/response', { question_id, selected_option, marked_review }),
  mcqSubmit: (password) => s('POST', '/student/mcq/submit', { password }),
  messages: () => s('GET', '/student/messages'),
  sqlInfo: () => s('GET', '/student/sql-info'),
  sqlReset: () => s('POST', '/student/sql/reset'),
  artifacts: () => s('GET', '/student/artifacts'),
  artifactUrl: (filePath) => `${API}/student/artifacts/${encodeURIComponent(filePath).replace(/%2F/g, '/')}?token=${enc(tokens.student() || '')}`,
  fetchArtifactBlobUrl: async (filePath, v = '', signal) => {
    const cleanPath = `/student/artifacts/${encodeURIComponent(filePath).replace(/%2F/g, '/')}${v ? `?v=${enc(v)}` : ''}`;
    const { blob } = await _fetchBlob('student', cleanPath, { signal, fallbackError: 'Artifact fetch failed' });
    return window.URL.createObjectURL(blob);
  },
  downloadArtifact: async (filePath, fallbackName) => {
    const cleanPath = `/student/artifacts/${encodeURIComponent(filePath).replace(/%2F/g, '/')}`;
    const { blob, disposition } = await _fetchBlob('student', cleanPath, { fallbackError: 'Artifact download failed' });
    return _triggerBlobDownload(blob, disposition, fallbackName || filePath.split('/').pop() || 'artifact');
  },
  kioskUrl: (os = 'windows') => `${API}/student/kiosk-launcher?os=${enc(os)}&token=${enc(tokens.student() || '')}`,
  kioskZipUrl: (os = 'windows') => `${API}/student/kiosk-zip?os=${enc(os)}&token=${enc(tokens.student() || '')}`,
  platforms: () => request(null, 'GET', '/public/platforms'),
  downloadKioskFile: async (type = 'zip', os = 'windows') => {
    const token = tokens.student();
    const endpoint = type === 'zip' ? '/student/kiosk-zip' : '/student/kiosk-launcher';
    const url = `${API}${endpoint}?os=${enc(os)}&token=${enc(token || '')}`;
    const headers = {};
    if (token) headers.Authorization = `Bearer ${token}`;

    let res;
    try {
      res = await fetch(url, { headers });
    } catch {
      throw new ApiError(0, 'Network error — cannot download installer.');
    }
    if (!res.ok) {
      let detail = `Download failed (${res.status})`;
      try {
        const text = await res.text();
        const json = JSON.parse(text);
        if (json.detail) detail = typeof json.detail === 'string' ? json.detail : JSON.stringify(json.detail);
      } catch { /* ignore */ }
      if (res.status === 401) window.dispatchEvent(new CustomEvent('uai:student-unauthorized', { detail }));
      throw new ApiError(res.status, detail);
    }

    const blob = await res.blob();
    const disposition = res.headers.get('Content-Disposition') || '';
    let filename = type === 'zip' ? 'UAI_Exam_Kiosk.zip' : `UAI_Exam_Kiosk.${(PLATFORM_META[os] || PLATFORM_META.windows).ext}`;
    const match = disposition.match(/filename="?([^";]+)"?/i);
    if (match && match[1]) filename = match[1].trim();

    const blobUrl = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = blobUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => window.URL.revokeObjectURL(blobUrl), 15000);
    return filename;
  },
  uploadSnapshot: async (blob) => {
    const fd = new FormData();
    fd.append('file', blob, 'snapshot.jpg');
    const token = tokens.student();
    let res;
    try {
      res = await fetch(`${API}/student/snapshot`, {
        method: 'POST',
        headers: {
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: fd,
      });
    } catch {
      throw new ApiError(0, 'Network error — cannot upload snapshot.');
    }
    if (!res.ok) {
      let detail = 'Snapshot upload failed';
      try {
        const json = await res.json();
        if (json?.detail) detail = typeof json.detail === 'string' ? json.detail : JSON.stringify(json.detail);
      } catch { /* ignore */ }
      if (res.status === 401) window.dispatchEvent(new CustomEvent('uai:student-unauthorized', { detail }));
      throw new ApiError(res.status, detail);
    }
    return res.json();
  },
};

export const publicApi = {
  branding: () => request(null, 'GET', '/public/branding'),
  platforms: () => request(null, 'GET', '/public/platforms'),
  languages: () => request(null, 'GET', '/public/languages'),
};

export const unlockApi = {
  verify: (uuid, email, password) => request(null, 'POST', '/unlock/verify', { uuid, email, password }),
};

export const facultyApi = {
  login: (email, password) => request(null, 'POST', '/faculty/login', { email, password }),
  logout: () => f('POST', '/faculty/logout'),
  me: () => f('GET', '/faculty/me'),
  changePassword: (current_password, new_password) => f('POST', '/faculty/me/password', { current_password, new_password }),
  dashboard: () => f('GET', '/faculty/dashboard'),
  system: () => f('GET', '/faculty/system'),
  academicYears: () => f('GET', '/faculty/academic-years'),
  setAcademicYears: (years) => f('PUT', '/faculty/academic-years', { years }),
  departments: () => f('GET', '/faculty/departments'),
  setDepartments: (departments) => f('PUT', '/faculty/departments', { departments }),
  designations: () => f('GET', '/faculty/designations'),
  saveDesignations: (designations) => f('PUT', '/faculty/designations', { designations }),
  slots: () => f('GET', '/faculty/slots'),
  createSlot: (body) => f('POST', '/faculty/slots', body),
  slot: (id) => f('GET', `/faculty/slots/${enc(id)}`),
  revealPasswords: (id) => f('POST', `/faculty/slots/${enc(id)}/passwords/reveal`),
  updateSlot: (id, body) => f('PUT', `/faculty/slots/${enc(id)}`, body),
  launch: (id) => f('POST', `/faculty/slots/${enc(id)}/launch`),
  complete: (id) => f('POST', `/faculty/slots/${enc(id)}/complete`),
  reopen: (id) => f('POST', `/faculty/slots/${enc(id)}/reopen`),
  publishResults: (id, published = true) => f('POST', `/faculty/slots/${enc(id)}/publish-results`, { published: !!published }),
  clone: (id, exam_lab_id) => f('POST', `/faculty/slots/${enc(id)}/clone`, { exam_lab_id }),
  deleteSlot: (id) => f('DELETE', `/faculty/slots/${enc(id)}`),
  removeSlot: (id) => f('DELETE', `/faculty/slots/${enc(id)}`),
  candidates: (id) => f('GET', `/faculty/slots/${enc(id)}/candidates`),
  addCandidate: (id, body) => f('POST', `/faculty/slots/${enc(id)}/candidates`, body),
  enroll: (id, body) => f('POST', `/faculty/slots/${enc(id)}/candidates/enroll`, body),
  removeCandidate: (id, roll) => f('DELETE', `/faculty/slots/${enc(id)}/candidates/${enc(roll)}`),
  cand: (id, roll, action, body = {}) => f('POST', `/faculty/slots/${enc(id)}/candidates/${enc(roll)}/${action}`, body),
  candWarn: (id, roll, message, announceAudio = false) =>
    f('POST', `/faculty/slots/${enc(id)}/candidates/${enc(roll)}/warn`, { message, announce_audio: !!announceAudio }),
  candRisk: (id, roll) => f('GET', `/faculty/slots/${enc(id)}/candidates/${enc(roll)}/risk`),
  candIncident: (id, roll, remarks, severity = 'HIGH', category = 'UNAUTHORIZED_MATERIALS') =>
    f('POST', `/faculty/slots/${enc(id)}/candidates/${enc(roll)}/incident`, { remarks, severity, category }),
  addIncidentNote: (id, roll, reason) =>
    f('POST', `/faculty/slots/${enc(id)}/candidates/${enc(roll)}/incident-note`, { reason }),
  resetCandidatePassword: (id, roll, password) =>
    f('POST', `/faculty/slots/${enc(id)}/candidates/${enc(roll)}/reset-password`, { password }),
  lockAll: (id, reason) =>
    f('POST', `/faculty/slots/${enc(id)}/lock-all`, { reason }),
  bulkCandidates: (id, students) =>
    f('POST', `/faculty/slots/${enc(id)}/candidates/bulk-import`, { students }),
  candFiles: (id, roll) => f('GET', `/faculty/slots/${enc(id)}/candidates/${enc(roll)}/files`),
  candSnapshots: (id, roll, file) => f('GET', `/faculty/slots/${enc(id)}/candidates/${enc(roll)}/snapshots${file ? `?file_path=${enc(file)}` : ''}`),
  candSnapshotUrl: (id, roll, type = 'latest', timestamp) =>
    `/faculty/slots/${enc(id)}/candidates/${enc(roll)}/snapshot?snapshot_type=${enc(type)}&t=${timestamp || Date.now()}`,
  downloadFile: async (path, fallbackName = 'download') => {
    const { blob, disposition } = await _fetchBlob('faculty', path, { fallbackError: 'Download failed' });
    return _triggerBlobDownload(blob, disposition, fallbackName);
  },
  downloadArchive: async (slotId, fallbackName = 'archive.zip') => {
    try {
      const start = await f('POST', `/faculty/slots/${enc(slotId)}/export-job`);
      const jobId = start?.job_id;
      if (jobId) {
        let state = start;
        for (let i = 0; i < 150; i += 1) {
          if (state?.status === 'READY') break;
          if (state?.status === 'ERROR' || state?.status === 'FAILED') {
            throw new ApiError(500, state?.error || 'Export archive generation failed');
          }
          await new Promise((res) => setTimeout(res, 800));
          state = await f('GET', `/faculty/slots/${enc(slotId)}/export-job/${enc(jobId)}`);
        }
        if (state?.status === 'READY') {
          const dlPath = (state.download_url || `/api/faculty/slots/${enc(slotId)}/export-job/${enc(jobId)}/download`).replace(/^\/api/, '');
          const { blob, disposition } = await _fetchBlob('faculty', dlPath, { fallbackError: 'Archive download failed' });
          return _triggerBlobDownload(blob, disposition, fallbackName);
        }
        throw new ApiError(504, 'Archive generation timed out; please retry.');
      }
    } catch (e) {
      if (e instanceof ApiError && e.status !== 404 && e.status !== 405) {
        throw e;
      }
    }
    const { blob, disposition } = await _fetchBlob('faculty', `/faculty/slots/${enc(slotId)}/export.zip`, { fallbackError: 'Archive download failed' });
    return _triggerBlobDownload(blob, disposition, fallbackName);
  },
  fetchBlobUrl: async (path, signal) => {
    const { blob } = await _fetchBlob('faculty', path, { signal, fallbackError: 'Fetch failed' });
    return window.URL.createObjectURL(blob);
  },
  candSnapshotInfo: (id, roll) => f('GET', `/faculty/slots/${enc(id)}/candidates/${enc(roll)}/snapshot-info`),
  candTelemetry: (id, roll) => f('GET', `/faculty/slots/${enc(id)}/candidates/${enc(roll)}/telemetry`),
  evaluate: (id, roll, force = false) => f('POST', `/faculty/slots/${enc(id)}/candidates/${enc(roll)}/evaluate${force ? '?force=true' : ''}`),
  candRun: (id, roll, entry_file, stdin = '', files = null) => f('POST', `/faculty/slots/${enc(id)}/candidates/${enc(roll)}/run`, { entry_file, stdin, files }),
  marks: (id, roll, faculty_marks, faculty_remarks) => f('PUT', `/faculty/slots/${enc(id)}/candidates/${enc(roll)}/marks`, { faculty_marks, faculty_remarks }),
  shuffle: (id, mode) => f('POST', `/faculty/slots/${enc(id)}/shuffle`, { mode }),
  extendAll: (id, minutes) => f('POST', `/faculty/slots/${enc(id)}/extend`, { minutes }),
  broadcast: (id, message, announceAudio = false) =>
    f('POST', `/faculty/slots/${enc(id)}/message`, { message, announce_audio: !!announceAudio }),
  messages: (id) => f('GET', `/faculty/slots/${enc(id)}/messages`),
  papers: (id) => f('GET', `/faculty/slots/${enc(id)}/papers`),
  savePaper: (id, set, body) => f('PUT', `/faculty/slots/${enc(id)}/papers/${enc(set)}`, body),
  propagateMCQSets: (id, masterCode = 'SET_A') => f('POST', `/faculty/slots/${enc(id)}/mcq/propagate`, { master_code: masterCode }),
  testPaper: (id, set, files) => f('POST', `/faculty/slots/${enc(id)}/papers/${enc(set)}/test-run`, { files }),
  slotTelemetry: (id, params = {}) => f('GET', `/faculty/slots/${enc(id)}/telemetry?${new URLSearchParams(params)}`),
  telemetry: (params = {}) => f('GET', `/faculty/telemetry?${new URLSearchParams(params)}`),
  submissions: (id) => f('GET', `/faculty/slots/${enc(id)}/submissions`),
  evaluateAll: (id, asyncMode = false, force = false) => {
    const qs = new URLSearchParams();
    if (asyncMode) qs.set('async_mode', 'true');
    if (force) qs.set('force', 'true');
    const q = qs.toString();
    return f('POST', `/faculty/slots/${enc(id)}/evaluate-all${q ? `?${q}` : ''}`);
  },
  evaluateJob: (id, jobId) => f('GET', `/faculty/slots/${enc(id)}/evaluate-job/${enc(jobId)}`),
  createExportJob: (id) => f('POST', `/faculty/slots/${enc(id)}/export-job`),
  getExportJob: (id, jobId) => f('GET', `/faculty/slots/${enc(id)}/export-job/${enc(jobId)}`),
  similarity: (id, threshold) => f('GET', `/faculty/slots/${enc(id)}/similarity?threshold=${threshold}`),
  slotAudit: (id) => f('GET', `/faculty/slots/${enc(id)}/audit`),
  audit: (limit = 300) => f('GET', `/faculty/audit?limit=${limit}`),
  verifyEvidence: (file) => { const fd = new FormData(); fd.append('file', file); return f('POST', '/faculty/verify-evidence', fd); },
  subjects: () => f('GET', '/faculty/subjects'),
  addSubject: (body) => f('POST', '/faculty/subjects', body),
  deleteSubject: (id) => f('DELETE', `/faculty/subjects/${enc(id)}`),
  students: (year) => f('GET', `/faculty/students${year && year !== 'ALL' ? `?year=${enc(year)}` : ''}`),
  addStudent: (body) => f('POST', '/faculty/students', body),
  bulkStudents: (students) => f('POST', '/faculty/students/bulk', { students }),
  uploadStudents: (file, target_year, override_year = true) => {
    const fd = new FormData();
    fd.append('file', file);
    if (target_year) fd.append('target_year', target_year);
    fd.append('override_year', override_year ? 'true' : 'false');
    return f('POST', '/faculty/students/upload', fd);
  },
  deleteStudent: (roll) => f('DELETE', `/faculty/students/${enc(roll)}`),
  studentPassword: (roll, password) => f('POST', `/faculty/students/${enc(roll)}/password`, { password }),
  users: () => f('GET', '/faculty/users'),
  addUser: (body) => f('POST', '/faculty/users', body),
  updateUser: (email, body) => f('PUT', `/faculty/users/${enc(email)}`, body),
  setUserActive: (email, is_active) => f('PATCH', `/faculty/users/${enc(email)}`, { is_active }),
  deleteUser: (email) => f('DELETE', `/faculty/users/${enc(email)}`),
  resetUserPassword: (email, password) => f('POST', `/faculty/users/${enc(email)}/reset-password`, { password }),
  updateProfile: (data) => f('PATCH', '/faculty/profile', data),
  installerUrl: (os = 'windows', arch = '') => {
    const effArch = _resolveInstallerArch(os, arch);
    return `${API}/kiosk/installer/${os === 'macos' ? 'faculty-macos' : 'faculty-windows'}${effArch ? `?arch=${enc(effArch)}` : ''}`;
  },
  downloadInstaller: (os = 'windows', arch = '') => {
    const effArch = _resolveInstallerArch(os, arch);
    const fallback = os === 'macos'
      ? `ExamProctorFaculty-${effArch || 'arm64'}.dmg`
      : 'ExamProctorFacultySetup-x64.exe';
    return downloadNativeInstallerUrl(facultyApi.installerUrl(os, arch), fallback);
  },
  getBranding: () => f('GET', '/faculty/settings/branding'),
  updateBranding: (body) => f('PUT', '/faculty/settings/branding', body),
};
