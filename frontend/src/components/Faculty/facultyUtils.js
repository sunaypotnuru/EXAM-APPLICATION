import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';

// ---------------------------------------------------------------- toast context & hook
export const ToastCtx = createContext(() => {});
export const useToast = () => useContext(ToastCtx);

// ---------------------------------------------------------------- formatting
export const timeAgo = (iso) => {
  if (!iso) return '—';
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return `${Math.floor(s)}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return new Date(iso).toLocaleDateString();
};

export const fmtTime = (iso) => (iso ? new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '—');
export const fmtDateTime = (iso) => (iso ? new Date(iso).toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—');
export const fmtClock = (secs) => {
  if (secs == null) return '—';
  const s = Math.max(0, Math.floor(secs));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return `${h ? `${h}:` : ''}${String(m).padStart(h ? 2 : 1, '0')}:${String(s % 60).padStart(2, '0')}`;
};

export async function copyToClipboard(text) {
  const val = String(text ?? '');
  if (!val) return false;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(val);
      return true;
    }
  } catch { /* fallback below */ }
  try {
    const ta = document.createElement('textarea');
    ta.value = val;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.top = '-9999px';
    ta.style.left = '-9999px';
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return !!ok;
  } catch {
    return false;
  }
}

// ---------------------------------------------------------------- data hooks
export function useAsync(fn, deps = [], { interval } = {}) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [fetchedAt, setFetchedAt] = useState(() => Date.now());
  const fnRef = useRef(fn);
  const activeRef = useRef(true);
  const seqRef = useRef(0);

  useEffect(() => {
    fnRef.current = fn;
  });

  const reload = useCallback(async () => {
    const seq = ++seqRef.current;
    try {
      const d = await fnRef.current();
      if (!activeRef.current || seq !== seqRef.current) return;
      setData(d);
      setFetchedAt(Date.now());
      setError('');
    } catch (e) {
      if (!activeRef.current || seq !== seqRef.current) return;
      setError(e.message);
    } finally {
      if (activeRef.current && seq === seqRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    activeRef.current = true;
    reload();
    if (!interval) {
      return () => { activeRef.current = false; };
    }
    const t = setInterval(reload, interval);
    return () => {
      activeRef.current = false;
      clearInterval(t);
    };
  }, deps); // eslint-disable-line react-hooks/exhaustive-deps

  return { data, error, loading, reload, setData, fetchedAt };
}

export function useDebounced(fn, ms = 600) {
  const t = useRef(null);
  const f = useRef(fn);
  useEffect(() => {
    f.current = fn;
  });
  useEffect(() => () => clearTimeout(t.current), []);
  return useCallback((...args) => {
    clearTimeout(t.current);
    t.current = setTimeout(() => {
      if (f.current) f.current(...args);
    }, ms);
  }, [ms]);
}

/**
 * Leading + trailing throttle: runs promptly on burst start and at most once
 * per `ms` window, preventing starvation when WebSocket events stream steadily.
 */
export function useThrottled(fn, ms = 600) {
  const t = useRef(null);
  const lastRun = useRef(0);
  const f = useRef(fn);
  useEffect(() => {
    f.current = fn;
  });
  useEffect(() => () => clearTimeout(t.current), []);
  return useCallback((...args) => {
    const now = Date.now();
    const wait = ms - (now - lastRun.current);
    if (wait <= 0) {
      clearTimeout(t.current);
      t.current = null;
      lastRun.current = now;
      if (f.current) f.current(...args);
    } else if (!t.current) {
      t.current = setTimeout(() => {
        t.current = null;
        lastRun.current = Date.now();
        if (f.current) f.current(...args);
      }, wait);
    }
  }, [ms]);
}

export const SEVERITIES = ['INFO', 'LOW', 'MEDIUM', 'HIGH', 'CRITICAL'];
export const DEFAULT_YEARS = ['1st Year', '2nd Year', '3rd Year', '4th Year'];
export const YEARS = ['1st Year', '2nd Year', '3rd Year', '4th Year'];

export function getStoredAcademicYears() {
  try {
    const raw = typeof window !== 'undefined' ? localStorage.getItem('uai_academic_years') : null;
    if (raw) {
      const arr = JSON.parse(raw);
      if (Array.isArray(arr) && arr.length) return arr;
    }
  } catch { /* ignore fallback */ }
  return DEFAULT_YEARS;
}
export const LANGUAGE_OPTIONS = [
  ['python', 'Python'], ['c', 'C'], ['cpp', 'C++'], ['java', 'Java'], ['javascript', 'JavaScript'], ['typescript', 'TypeScript'],
  ['html', 'HTML5'], ['css', 'CSS3'], ['react', 'React (JSX/TSX)'],
  ['go', 'Go'], ['rust', 'Rust'], ['php', 'PHP'], ['ruby', 'Ruby'], ['r', 'R'], ['bash', 'Bash'], ['sql', 'SQL'],
];

export const DEFAULT_DEPARTMENTS = [
  'Computer Science & Engineering',
  'Information Technology',
  'School of Design',
  'Computer Science & AI',
  'Data Science & Analytics',
  'Cybersecurity & Networks',
  'Software Engineering',
  'Electronics & Communication Engineering',
  'School of Business & Management',
  'School of Liberal Arts & Sciences',
];

export function getStoredDepartments() {
  try {
    const raw = typeof window !== 'undefined' ? localStorage.getItem('uai_faculty_departments') : null;
    if (raw) {
      const arr = JSON.parse(raw);
      if (Array.isArray(arr) && arr.length) return arr;
    }
  } catch { /* ignore fallback */ }
  return DEFAULT_DEPARTMENTS;
}
