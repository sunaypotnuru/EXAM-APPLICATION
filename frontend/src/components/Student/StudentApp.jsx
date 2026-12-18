import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ShieldCheck, LogOut, Bell, X, ShieldAlert } from 'lucide-react';
import StudentPortalDashboard from './StudentPortalDashboard';
import PreExamBriefing from './PreExamBriefing';
import StudentView from './StudentView';
import StudentMCQView from './StudentMCQView';
import WebcamCapture from './WebcamCapture';
import ExamLogo from '../Common/ExamLogo';
import ErrorBoundary from '../Common/ErrorBoundary';
import { studentApi, tokens, syncDesktopChrome, detectPlatform, detectBrowser, deviceFingerprint, detectVirtualMachine } from '../../services/api';
import useStudentSocket from '../../hooks/useStudentSocket';
import { voiceAnnouncer } from '../../services/voice';
import '../../styles/student.css';

/**
 * Student kiosk state machine: login → briefing → exam IDE → sealed.
 * Owns the realtime channel (/ws/student) so invigilator commands (lock,
 * pause, time change, messages, forced submit) arrive instantly everywhere.
 */
export default function StudentApp() {
  const [state, setState] = useState(null);
  const [booting, setBooting] = useState(() => {
    if (tokens.student()) return true;
    try {
      return !!(new URLSearchParams(window.location.search).get('bootstrap_token') || '').trim();
    } catch {
      return false;
    }
  });
  const [revoked, setRevoked] = useState('');
  const [messages, setMessages] = useState([]);
  const [activeWarning, setActiveWarning] = useState(null);
  const [broadcastToast, setBroadcastToast] = useState(null);
  const [anomalyAlerts, setAnomalyAlerts] = useState([]);
  const [anomalyHistory, setAnomalyHistory] = useState([]);
  const [proctorToasts, setProctorToasts] = useState([]);
  const [submission, setSubmission] = useState(null);
  const [agentOnline, setAgentOnline] = useState(false);
  const [agentSanitized, setAgentSanitized] = useState(true);
  const [closeAttempted, setCloseAttempted] = useState(false);
  const [browserCheck, setBrowserCheck] = useState(() => detectBrowser());
  const stateRef = useRef(null);
  const lastAnomalyTierRef = useRef(0);
  const lastAnomalyAlertRef = useRef({ sig: '', at: 0 });
  const examStartVoiceKeyRef = useRef('');
  const examCompleteVoiceKeyRef = useRef('');
  const agentKeyTimesRef = useRef({ fn: [], restricted: [] });
  const lastToastRef = useRef({ key: '', ts: 0 });
  const announceExamCompleteOnce = useCallback(() => {
    const cur = stateRef.current;
    const key = `${cur?.slot?.id || ''}|${cur?.roll_number || ''}`;
    if (!key || key === '|' || examCompleteVoiceKeyRef.current === key) return;
    examCompleteVoiceKeyRef.current = key;
    voiceAnnouncer.announceExamComplete();
  }, []);
  const pushProctorToast = useCallback((text, kind = 'warn') => {
    if (!text) return;
    const msg = String(text);
    const sig = `${kind}|${msg}`;
    const now = Date.now();
    if (lastToastRef.current.key === sig && now - lastToastRef.current.ts < 1500) {
      return;
    }
    lastToastRef.current = { key: sig, ts: now };
    const id = `${now}-${Math.random().toString(36).slice(2, 8)}`;
    setProctorToasts((prev) => [...prev.slice(-3), { id, text: msg, kind }]);
    setTimeout(() => setProctorToasts((prev) => prev.filter((x) => x.id !== id)), 4800);
  }, []);
  const recordAnomalyHistory = useCallback((items) => {
    const arr = Array.isArray(items) ? items : [items];
    if (!arr.length) return;
    setAnomalyHistory((prev) => {
      const seen = new Set();
      const merged = [];
      const addItem = (raw) => {
        if (!raw || typeof raw !== 'object') return;
        const ev = String(raw.event_type || raw.anomaly_type || '').toUpperCase();
        const reason = String(raw.reason || raw.label || '').trim();
        const ts = String(raw.timestamp || '');
        const key = raw.id ? `id:${raw.id}` : `sig:${ev}|${ts}|${reason.slice(0, 60)}`;
        if (seen.has(key)) return;
        seen.add(key);
        merged.push({
          id: raw.id || `hist-${merged.length}-${ev}`,
          event_type: ev,
          label: raw.label || ev.replace(/_/g, ' '),
          severity: String(raw.severity || 'MEDIUM').toUpperCase(),
          points: Number(raw.points ?? raw.points_added ?? 0),
          app_name: String(raw.app_name || '').trim(),
          window_title: String(raw.window_title || '').trim(),
          reason: reason || raw.label || ev,
          timestamp: ts || new Date().toISOString(),
        });
      };
      for (const it of arr) addItem(it);
      for (const it of prev) addItem(it);
      return merged.slice(0, 120);
    });
  }, []);

  const refreshAnomalies = useCallback(async () => {
    try {
      const res = await studentApi.anomalies(100);
      if (Array.isArray(res?.anomalies)) {
        setAnomalyHistory(res.anomalies);
      }
      return res;
    } catch {
      return null;
    }
  }, []);

  const pushAnomalyAlert = useCallback((payload = {}) => {
    const ev = String(payload.event_type || payload.eventType || '').toUpperCase();
    const ptsAdded = Number(payload.points_added ?? payload.pointsAdded ?? 0);
    const vp = payload.violation_points ?? payload.violationPoints;
    const vmax = payload.max_violations ?? payload.maxViolations ?? 10;
    const rawReason = String(payload.reason || payload.label || '').trim();
    const sig = `${ev}|${vp ?? ''}|${ptsAdded}|${rawReason.slice(0, 60)}`;
    const now = Date.now();
    if (lastAnomalyAlertRef.current.sig === sig && now - lastAnomalyAlertRef.current.at < 4000) return;
    lastAnomalyAlertRef.current = { sig, at: now };

    let title = 'ANOMALY COUNTED';
    let message = rawReason || 'A proctoring policy violation was recorded.';
    if (ev === 'CAMERA_BLOCKED') {
      title = 'CAMERA PROCTORING ANOMALY';
      const lower = rawReason.toLowerCase();
      if (lower.includes('covered') || lower.includes('blacked out') || lower.includes('muted') || lower.includes('obscured')) {
        message = 'Your camera appears to be turned off, covered, or blocked. Keep your face clearly visible to avoid further anomalies or exam lock.';
      } else if (lower.includes('denied') || lower.includes('unavailable') || lower.includes('disconnected') || lower.includes('ended')) {
        message = 'Your camera feed was turned off or disconnected. Turn your camera back on immediately to avoid auto-lock.';
      } else {
        message = rawReason || 'Camera feed was turned off or obstructed.';
      }
    } else if (ev === 'AUDIO_ANOMALY' || ev === 'VOICE_DETECTED') {
      title = 'AUDIO PROCTORING ANOMALY';
    } else if (ev === 'TAB_SWITCH' || ev === 'WINDOW_BLUR' || ev === 'FOREGROUND_APP_CHANGED' || ev === 'WINDOW_MINIMIZED') {
      title = 'FOCUS / WINDOW ANOMALY';
    } else if (ev === 'REPEATED_RESTRICTED_KEY_ATTEMPTS') {
      title = 'RESTRICTED SHORTCUT WARNING';
    } else if (payload.label && (!rawReason || rawReason.length > 160)) {
      message = payload.label;
    }

    const id = `anom-${now}-${Math.random().toString(36).slice(2, 7)}`;
    const scoreText = (vp !== undefined && vp !== null)
      ? `${ptsAdded > 0 ? `+${ptsAdded} pt${ptsAdded === 1 ? '' : 's'} · ` : ''}Total ${vp}/${vmax}`
      : (ptsAdded > 0 ? `+${ptsAdded} pt${ptsAdded === 1 ? '' : 's'}` : 'Recorded');
    setAnomalyAlerts((prev) => [
      ...prev.slice(-2),
      { id, title, message, scoreText, severity: String(payload.severity || 'HIGH').toUpperCase() },
    ]);
    recordAnomalyHistory({
      id: payload.id || id,
      event_type: ev || 'VIOLATION',
      label: payload.label || title,
      severity: String(payload.severity || 'HIGH').toUpperCase(),
      points: ptsAdded,
      app_name: payload.app_name || '',
      window_title: payload.window_title || '',
      reason: message,
      timestamp: payload.timestamp || new Date().toISOString(),
    });
    setTimeout(() => setAnomalyAlerts((prev) => prev.filter((x) => x.id !== id)), 9500);
  }, [recordAnomalyHistory]);

  useEffect(() => {
    let alive = true;
    if (typeof navigator !== 'undefined' && navigator.brave && typeof navigator.brave.isBrave === 'function') {
      Promise.resolve(navigator.brave.isBrave())
        .then((isB) => {
          if (alive && isB) {
            setBrowserCheck({
              allowed: false,
              name: 'Brave',
              reason: 'Brave browser is strictly prohibited for examinations. Open this portal in official Google Chrome.',
            });
          }
        })
        .catch(() => {});
    }
    const blockPreExamDevTools = (e) => {
      const k = (e.key || '').toLowerCase();
      const inKiosk = typeof window !== 'undefined' && (window.location.search.includes('kiosk=1') || sessionStorage.getItem('uai_kiosk') === '1');
      const inPreExam = stateRef.current?.status !== 'ACTIVE';
      if (
        e.key === 'F12' ||
        ((e.ctrlKey || e.metaKey) && e.shiftKey && ['i', 'j', 'c', 'k', 'e'].includes(k)) ||
        ((e.ctrlKey || e.metaKey) && e.altKey && ['i', 'j', 'c'].includes(k)) ||
        (inKiosk && inPreExam && (
          (e.ctrlKey && ['Tab', 'PageUp', 'PageDown'].includes(e.key)) ||
          ((e.ctrlKey || e.metaKey) && ['t', 'n', 'w', 'l', 'q', 'h', 'm', 'y', '[', ']', '`'].includes(k)) ||
          ((e.ctrlKey || e.metaKey) && /^[0-9]$/.test(k))
        ))
      ) {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    const blockPreExamLink = (e) => {
      const inKiosk = typeof window !== 'undefined' && (window.location.search.includes('kiosk=1') || sessionStorage.getItem('uai_kiosk') === '1');
      const a = e.target?.closest?.('a, area');
      if (inKiosk && a && (e.metaKey || e.ctrlKey || e.shiftKey || e.button === 1 || (a.getAttribute('target') || '').toLowerCase() === '_blank')) {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    window.addEventListener('keydown', blockPreExamDevTools, true);
    window.addEventListener('click', blockPreExamLink, true);
    window.addEventListener('auxclick', blockPreExamLink, true);
    return () => {
      alive = false;
      window.removeEventListener('keydown', blockPreExamDevTools, true);
      window.removeEventListener('click', blockPreExamLink, true);
      window.removeEventListener('auxclick', blockPreExamLink, true);
    };
  }, []);

  useEffect(() => {
    if (!broadcastToast) return;
    const timer = setTimeout(() => setBroadcastToast(null), 12000);
    return () => clearTimeout(timer);
  }, [broadcastToast]);
  useEffect(() => {
    if (state?.is_locked || state?.is_paused || activeWarning) {
      window.dispatchEvent(new CustomEvent('uai:close-fullscreen-preview'));
    }
  }, [state?.is_locked, state?.is_paused, activeWarning]);
  useEffect(() => {
    if (!activeWarning) return;
    const timer = setTimeout(() => setActiveWarning(null), 15000);
    return () => clearTimeout(timer);
  }, [activeWarning]);
  useEffect(() => {
    stateRef.current = state;
  }, [state]);

  const stateAnomalies = state?.anomalies;
  const mergedAnomalyHistory = React.useMemo(() => {
    const seen = new Set();
    const out = [];
    const addOne = (raw) => {
      if (!raw || typeof raw !== 'object') return;
      const ev = String(raw.event_type || raw.anomaly_type || '').toUpperCase();
      const reason = String(raw.reason || raw.label || '').trim();
      const ts = String(raw.timestamp || '');
      const key = raw.id ? `id:${raw.id}` : `sig:${ev}|${ts}|${reason.slice(0, 60)}`;
      if (seen.has(key)) return;
      seen.add(key);
      out.push(raw);
    };
    for (const item of anomalyHistory) addOne(item);
    for (const item of (Array.isArray(stateAnomalies) ? stateAnomalies : [])) addOne(item);
    return out.slice(0, 120);
  }, [anomalyHistory, stateAnomalies]);

  // Unified browser + agent proctoring notice listener (bottom-left regular) & anomaly alert listener (top-right important)
  useEffect(() => {
    const onNotice = (e) => {
      const detail = e?.detail || {};
      if (detail.text) pushProctorToast(detail.text, detail.kind || 'warn');
    };
    const onAnomalyAlert = (e) => {
      const detail = e?.detail;
      if (detail) pushAnomalyAlert(detail);
    };
    window.addEventListener('uai:proctor-notice', onNotice);
    window.addEventListener('uai:anomaly-alert', onAnomalyAlert);
    return () => {
      window.removeEventListener('uai:proctor-notice', onNotice);
      window.removeEventListener('uai:anomaly-alert', onAnomalyAlert);
    };
  }, [pushProctorToast, pushAnomalyAlert]);

  // Speak "Exam started" once on macOS when entering/starting an ACTIVE exam session
  useEffect(() => {
    if (state?.status === 'ACTIVE' && !state?.is_locked && state?.roll_number) {
      const key = `${state.slot?.id || ''}|${state.roll_number}`;
      if (examStartVoiceKeyRef.current !== key) {
        examStartVoiceKeyRef.current = key;
        voiceAnnouncer.announceExamStart(state.slot?.exam_title || 'examination');
      }
    } else if (!state) {
      examStartVoiceKeyRef.current = '';
      examCompleteVoiceKeyRef.current = '';
      lastAnomalyTierRef.current = 0;
    }
  }, [state]);

  // Surface a top-right escalation warning if anomaly score crosses 5-point tiers without an immediate alert card
  useEffect(() => {
    if (!state || state.status !== 'ACTIVE' || state.is_locked) {
      if (state && !state.is_locked && Number(state.violation_points || 0) < 5) {
        lastAnomalyTierRef.current = 0;
      }
      return;
    }
    const vp = Number(state.violation_points || 0);
    const vmax = Number(state.max_violations ?? state.slot?.max_violations ?? 10);
    const tier = Math.floor(vp / 5);
    if (vp >= 5 && tier > lastAnomalyTierRef.current) {
      lastAnomalyTierRef.current = tier;
      if (Date.now() - (lastAnomalyAlertRef.current?.at || 0) > 2500) {
        pushAnomalyAlert({
          event_type: 'PROCTOR_THRESHOLD_WARNING',
          violation_points: vp,
          max_violations: vmax,
          severity: 'HIGH',
          reason: `Your cumulative anomaly score reached ${vp}/${vmax}. Reaching ${vmax} points will automatically lock your examination.`,
        });
      }
    } else if (vp < 5) {
      lastAnomalyTierRef.current = 0;
    }
  }, [state, pushAnomalyAlert]);

  const attemptWindowClose = useCallback((exitReason = 'submitted') => {
    try { window.dispatchEvent(new CustomEvent('uai:clean-exit')); } catch {}
    try { sessionStorage.removeItem('uai_kiosk'); } catch {}
    if (typeof document !== 'undefined') {
      document.body.classList.remove('theme-dark', 'theme-light', 'theme-contrast');
      document.documentElement.removeAttribute('data-theme');
    }
    if (typeof window !== 'undefined' && window.ExamProctorShell?.finishExamSession) {
      const prevTok = tokens.student();
      tokens.setStudent(null);
      const safeReason = typeof exitReason === 'string' && exitReason ? exitReason : 'submitted';
      Promise.resolve(window.ExamProctorShell.finishExamSession(safeReason))
        .then((res) => {
          if (res && res.ok === false) {
            if (prevTok) tokens.setStudent(prevTok);
            setCloseAttempted(true);
          }
        })
        .catch(() => {
          if (prevTok) tokens.setStudent(prevTok);
          setCloseAttempted(true);
        });
      return;
    }
    try {
      window.open('', '_self', '');
      window.close();
    } catch {
      /* ignore */
    }
    setTimeout(() => {
      if (typeof window !== 'undefined' && !window.closed) {
        setCloseAttempted(true);
      }
    }, 300);
  }, []);

  // Auto-close kiosk browser after submission, conclusion, or evacuation (wait for voice command to finish first)
  useEffect(() => {
    const isSubmitted = state?.status === 'SUBMITTED' || state?.status === 'COMPLETED' || !!submission;
    const revLow = (revoked || '').toLowerCase();
    const isEvacRevoked = revLow.includes('evacuat');
    const isFinishedRevoked = revoked && (
      revLow.includes('complet') ||
      revLow.includes('submit') ||
      revLow.includes('conclud') ||
      revLow.includes('finish') ||
      isEvacRevoked
    );
    if (isSubmitted || isFinishedRevoked) {
      let cancelled = false;
      const minDelay = new Promise((resolve) => setTimeout(resolve, isEvacRevoked ? 500 : 6000));
      const speechDone = voiceAnnouncer.waitForSpeechCompletion(7500);
      Promise.all([minDelay, speechDone]).then(() => {
        if (!cancelled) {
          attemptWindowClose(isEvacRevoked ? 'evacuate' : 'submitted');
        }
      });
      return () => {
        cancelled = true;
        setCloseAttempted(false);
      };
    }
    return undefined;
  }, [state?.status, submission, revoked, attemptWindowClose]);

  const withAnchor = (st) => (st ? { ...st, timing: st.timing ? { ...st.timing, localAnchor: Date.now() } : st.timing } : st);

  const applyPatch = useCallback((patch) => setState((prev) => {
    if (!prev) return prev;
    const nextTiming = patch.timing ? { ...patch.timing, localAnchor: Date.now() } : prev.timing;
    return { ...prev, ...patch, ...(patch.timing ? { timing: nextTiming } : {}) };
  }), []);

  // Restore a session after an accidental reload (or bootstrap token handoff from ExamProctor native app).
  useEffect(() => {
    let alive = true;
    let retryTimer = null;

    let bootstrapToken = '';
    try {
      const url = new URL(window.location.href);
      bootstrapToken = (url.searchParams.get('bootstrap_token') || '').trim();
      if (bootstrapToken) {
        url.searchParams.delete('bootstrap_token');
        window.history.replaceState({}, '', `${url.pathname}${url.search}${url.hash}`);
      }
    } catch {
      /* ignore */
    }

    if (bootstrapToken) {
      studentApi.bootstrapLogin({
        bootstrap_token: bootstrapToken,
        fingerprint: deviceFingerprint(),
        vm_hint: detectVirtualMachine(),
      })
        .then((res) => {
          if (!alive) return;
          if (res?.token && res?.state) {
            tokens.setStudent(res.token);
            setRevoked('');
            setSubmission(null);
            setState(withAnchor(res.state));
            setAgentOnline(!!res.state.agent_online);
            setAgentSanitized(res.state.agent_sanitized !== false);
          } else {
            setRevoked('Invalid or missing launch session received from exam server. Please retry launching the exam.');
          }
          setBooting(false);
        })
        .catch((err) => {
          if (!alive) return;
          setRevoked(err?.message || 'Unable to verify ExamProctor launch session.');
          setBooting(false);
        });
      return () => {
        alive = false;
      };
    }

    if (!tokens.student()) {
      return undefined;
    }

    const loadState = (attempt = 0) => {
      studentApi.state()
        .then((st) => {
          if (!alive) return;
          setState(withAnchor(st));
          setAgentOnline(!!st.agent_online);
          setAgentSanitized(st.agent_sanitized !== false);
          setBooting(false);
        })
        .catch((err) => {
          if (!alive) return;
          if (err?.status === 401 || err?.status === 403 || err?.status === 404) {
            tokens.setStudent(null);
            setBooting(false);
            return;
          }
          if (attempt < 3) {
            retryTimer = setTimeout(() => loadState(attempt + 1), 1000 * (attempt + 1));
          } else {
            tokens.setStudent(null);
            setRevoked(err?.message || 'Unable to reconnect to the exam server. Check your network and sign in again.');
            setBooting(false);
          }
        });
    };
    loadState(0);
    return () => {
      alive = false;
      if (retryTimer) clearTimeout(retryTimer);
    };
  }, []);

  useEffect(() => {
    const onUnauthorized = (e) => {
      const detail = String(e.detail || '');
      const lower = detail.toLowerCase();
      if (detail.includes('SESSION_EVACUATED') || lower.includes('evacuat')) {
        try { if (document.fullscreenElement) document.exitFullscreen().catch(() => {}); } catch {}
        setRevoked('Emergency evacuation ordered by invigilator. Workstation restrictions have been released; your code is safely saved on the server.');
        tokens.setStudent(null);
      } else if (detail.includes('SESSION_REVOKED')) {
        setRevoked('This session was closed because you signed in elsewhere or the invigilator reset it.');
        tokens.setStudent(null);
      } else if (!lower.includes('password') && !lower.includes('unlock') && stateRef.current) {
        setRevoked(detail || 'Your examination session is no longer valid.');
        tokens.setStudent(null);
      }
    };
    window.addEventListener('uai:student-unauthorized', onUnauthorized);
    return () => window.removeEventListener('uai:student-unauthorized', onUnauthorized);
  }, []);

  const handleWsMessage = useCallback((msg) => {
    switch (msg.type) {
      case 'state': setState(withAnchor(msg.state)); setAgentOnline(!!msg.state.agent_online); if (msg.state.agent_sanitized !== undefined) setAgentSanitized(!!msg.state.agent_sanitized); break;
      case 'tick': {
        let unlockedTransition = false;
        setState((prev) => {
          if (!prev) return prev;
          if (prev.is_locked && !msg.is_locked) unlockedTransition = true;
          const nextTiming = msg.timing ? { ...msg.timing, localAnchor: Date.now() } : prev.timing;
          const nextSlot = prev.slot
            ? {
                ...prev.slot,
                ...(msg.slot && typeof msg.slot === 'object' ? msg.slot : {}),
                ...(msg.allow_code_completion !== undefined ? { allow_code_completion: !!msg.allow_code_completion } : {}),
              }
            : prev.slot;
          return {
            ...prev,
            timing: nextTiming,
            is_locked: !!msg.is_locked,
            lock_reason: msg.is_locked ? (prev.lock_reason || '') : '',
            is_paused: msg.is_paused,
            status: msg.status,
            violation_points: msg.violation_points,
            ...(nextSlot ? { slot: nextSlot } : {}),
          };
        });
        if (unlockedTransition) {
          voiceAnnouncer.resetLockAnnouncement();
          try { window.dispatchEvent(new CustomEvent('uai:unlock')); } catch {}
        }
        setAgentOnline(!!msg.agent_online);
        if (msg.agent_sanitized !== undefined) setAgentSanitized(!!msg.agent_sanitized);
        break;
      }
      case 'violation_update': {
        let unlockedTransition = false;
        setState((prev) => {
          if (!prev) return prev;
          if (prev.is_locked && msg.is_locked === false) unlockedTransition = true;
          return {
            ...prev,
            violation_points: msg.violation_points !== undefined ? msg.violation_points : prev.violation_points,
            total_violations: msg.total_violations !== undefined ? msg.total_violations : prev.total_violations,
            max_violations: msg.max_violations !== undefined ? msg.max_violations : prev.max_violations,
            is_locked: msg.is_locked !== undefined ? !!msg.is_locked : prev.is_locked,
            lock_reason: msg.is_locked ? (msg.lock_reason || prev.lock_reason || '') : '',
          };
        });
        const anomalyPayload = {
          id: msg.id,
          event_type: msg.anomaly_type || msg.event_type,
          points_added: msg.points_added,
          violation_points: msg.violation_points,
          max_violations: msg.max_violations,
          severity: msg.severity,
          label: msg.label,
          app_name: msg.app_name,
          window_title: msg.window_title,
          reason: msg.reason,
          timestamp: msg.timestamp,
        };
        if (Number(msg.points_added || 0) > 0 && !msg.is_locked) {
          pushAnomalyAlert(anomalyPayload);
        } else if ((msg.anomaly_type || msg.event_type) && String(msg.severity || '').toUpperCase() !== 'INFO') {
          recordAnomalyHistory(anomalyPayload);
        }
        if (unlockedTransition) {
          voiceAnnouncer.resetLockAnnouncement();
          try { window.dispatchEvent(new CustomEvent('uai:unlock')); } catch {}
        }
        if (msg.is_locked) {
          if (typeof window !== 'undefined' && window.__uaiAgentOnline) {
            voiceAnnouncer.noteExternalSpeech(7500);
          } else {
            voiceAnnouncer.announceQuarantineLock();
          }
        }
        break;
      }
      case 'slot_updated': {
        const patchObj = (msg.slot && typeof msg.slot === 'object') ? msg.slot : {};
        const hasInlineFields = Object.keys(patchObj).length > 0 || msg.allow_code_completion !== undefined;
        if (hasInlineFields) {
          setState((prev) => {
            if (!prev) return prev;
            return {
              ...prev,
              slot: {
                ...(prev.slot || {}),
                ...patchObj,
                ...(msg.allow_code_completion !== undefined ? { allow_code_completion: !!msg.allow_code_completion } : {}),
              },
            };
          });
        } else {
          studentApi.state().then((st) => {
            const fresh = st?.state || st;
            if (fresh?.roll_number) {
              setState(withAnchor(fresh));
              setAgentOnline(!!fresh.agent_online);
              if (fresh.agent_sanitized !== undefined) setAgentSanitized(fresh.agent_sanitized !== false);
            }
          }).catch(() => {});
        }
        break;
      }
      case 'lock':
      case 'locked':
        applyPatch({ is_locked: true, lock_reason: msg.reason || '' });
        if (typeof window !== 'undefined' && window.__uaiAgentOnline) {
          voiceAnnouncer.noteExternalSpeech(7500);
        } else {
          voiceAnnouncer.announceQuarantineLock();
        }
        break;
      case 'unlock':
      case 'unlocked':
        applyPatch({ is_locked: false, lock_reason: '' });
        voiceAnnouncer.resetLockAnnouncement();
        if (typeof window !== 'undefined') window.dispatchEvent(new CustomEvent('uai:unlock'));
        break;
      case 'viva_pause':
      case 'pause':
      case 'paused': {
        const currentTiming = stateRef.current?.timing;
        const elapsed = currentTiming?.localAnchor ? (Date.now() - currentTiming.localAnchor) / 1000 : 0;
        const frozenRemaining = Math.max(0, (currentTiming?.remaining_seconds ?? 0) - elapsed);
        applyPatch({
          is_paused: true,
          timing: currentTiming ? { ...currentTiming, remaining_seconds: frozenRemaining, localAnchor: Date.now() } : undefined,
        });
        break;
      }
      case 'resume':
      case 'resumed': {
        const nextTiming = msg.timing || stateRef.current?.timing;
        applyPatch({
          is_paused: false,
          timing: nextTiming ? { ...nextTiming, localAnchor: Date.now() } : undefined,
        });
        break;
      }
      case 'extend_time':
      case 'time_updated': {
        applyPatch({ timing: msg.timing });
        if (msg.message) {
          const msgId = msg.id || `t${msg.at || Date.now()}`;
          setMessages((prev) => {
            if (prev.some((x) => x.id === msgId)) return prev;
            return [...prev, { id: msgId, message: msg.message, sender: 'Invigilator', created_at: msg.at || new Date().toISOString(), fresh: true }];
          });
        }
        break;
      }
      case 'warning': {
        const warnPayload = {
          id: msg.id || `w-${Date.now()}`,
          message: msg.message,
          sender: msg.sender || 'Invigilator',
          created_at: msg.at || new Date().toISOString(),
          is_warning: true,
        };
        setActiveWarning(warnPayload);
        setMessages((prev) => {
          if (msg.id && prev.some((x) => x.id === msg.id)) return prev;
          return [...prev, { id: warnPayload.id, message: `⚠️ OFFICIAL WARNING: ${msg.message}`, sender: warnPayload.sender, is_warning: true, created_at: warnPayload.created_at, fresh: false }];
        });
        if (msg.announce_audio === true) {
          voiceAnnouncer.noteExternalSpeech(8000);
          voiceAnnouncer.speak(`Attention: Official warning from invigilator: ${msg.message}`, true, 660);
        }
        break;
      }
      case 'message': {
        const msgPayload = {
          id: msg.id || `m-${Date.now()}`,
          message: msg.message,
          sender: msg.sender || 'Invigilator',
          created_at: msg.at || new Date().toISOString(),
          is_broadcast: msg.is_broadcast !== false,
        };
        setBroadcastToast(msgPayload);
        setMessages((prev) => {
          if (msg.id && prev.some((x) => x.id === msg.id)) return prev;
          return [...prev, { id: msgPayload.id, message: msg.message, sender: msg.sender, created_at: msgPayload.created_at, fresh: true }];
        });
        if (msg.announce_audio === true) {
          voiceAnnouncer.noteExternalSpeech(8000);
          const prefix = msg.is_broadcast === false
            ? 'Attention: Message from invigilator'
            : 'Attention all candidates: Announcement from invigilator';
          voiceAnnouncer.speak(`${prefix}: ${msg.message}`, true, 660);
        }
        break;
      }
      case 'agent_status':
        setAgentOnline(!!msg.online);
        if (msg.sanitized !== undefined) setAgentSanitized(!!msg.sanitized);
        break;
      case 'blocked_action': {
        const noticeText = msg.detail || 'Restricted shortcut or action is disabled during the exam.';
        const warningCount = Number(msg.switch_warning_count || 0);
        const isSwitchEvent = warningCount > 0 || ['FOREGROUND_APP_CHANGED', 'WINDOW_MINIMIZED', 'MAC_SWITCH_LIMIT_LOCK'].includes(msg.blocked_event);
        const now = Date.now();
        const bucket = msg.is_function_key ? agentKeyTimesRef.current.fn : agentKeyTimesRef.current.restricted;
        bucket.push(now);
        while (bucket.length && now - bucket[0] > 12000) bucket.shift();
        if (msg.continuous || isSwitchEvent || bucket.length >= 3) {
          pushAnomalyAlert({
            event_type: isSwitchEvent ? (msg.blocked_event || 'FOREGROUND_APP_CHANGED') : 'REPEATED_RESTRICTED_KEY_ATTEMPTS',
            points_added: 0,
            severity: 'HIGH',
            reason: noticeText,
          });
        } else {
          pushProctorToast(noticeText, 'warn');
        }
        // Keep non-critical blocks visual-only; only notify mic guard if agent spoke on lock.
        if (msg.agent_spoken) {
          voiceAnnouncer.noteExternalSpeech(6500);
        }
        break;
      }
      case 'submitted':
        setSubmission({
          hmac_signature: msg.hmac_signature,
          total_files: msg.total_files,
          mode: msg.mode,
          score: msg.score,
          max_score: msg.max_score,
          evaluation: msg.evaluation,
          submitted_at: msg.submitted_at,
        });
        applyPatch({ status: 'SUBMITTED' });
        announceExamCompleteOnce();
        break;
      case 'unsubmitted': {
        examCompleteVoiceKeyRef.current = '';
        setSubmission(null);
        applyPatch({ status: 'ACTIVE' });
        studentApi.state().then((r) => {
          const fresh = r?.state || r;
          if (fresh?.roll_number) {
            setState(withAnchor(fresh));
            setAgentOnline(!!fresh.agent_online);
            if (fresh.agent_sanitized !== undefined) setAgentSanitized(fresh.agent_sanitized !== false);
          }
        }).catch(() => {});
        break;
      }
      case 'exam_completed': applyPatch({ status: 'SUBMITTED' }); setSubmission((s) => s || { mode: 'SLOT_COMPLETED' }); announceExamCompleteOnce(); break;
      case 'evacuate_workstation': {
        try { if (document.fullscreenElement) document.exitFullscreen().catch(() => {}); } catch {}
        setRevoked(msg.message || 'Emergency evacuation ordered by invigilator. Workstation restrictions have been released; your code is safely saved on the server.');
        tokens.setStudent(null);
        break;
      }
      case 'audio_grace':
        voiceAnnouncer.noteExternalSpeech(Math.min(20000, Math.max(4000, Number(msg.duration_ms) || 10000)));
        break;
      case 'session_revoked': setRevoked(msg.message || 'Session closed.'); tokens.setStudent(null); break;
      default: break;
    }
  }, [applyPatch, pushProctorToast, pushAnomalyAlert, recordAnomalyHistory, announceExamCompleteOnce]);

  // Realtime channel with automatic reconnect + 5s heartbeat keepalive
  const { connected } = useStudentSocket({
    enabled: !!state && !revoked,
    onMessage: handleWsMessage,
  });
  const [offlineTick, setOfflineTick] = useState({ key: '', secs: 0 });
  const activeOfflineKey = state?.status === 'ACTIVE' && !connected && !revoked
    ? `${state.slot?.id || ''}|${state.roll_number || ''}`
    : '';
  const offlineSeconds = activeOfflineKey && offlineTick.key === activeOfflineKey ? offlineTick.secs : 0;

  useEffect(() => {
    if (!activeOfflineKey) return undefined;
    const startedAt = Date.now();
    const timer = setInterval(() => {
      setOfflineTick({
        key: activeOfflineKey,
        secs: Math.max(1, Math.floor((Date.now() - startedAt) / 1000)),
      });
    }, 1000);
    return () => clearInterval(timer);
  }, [activeOfflineKey]);

  // Re-sync latest state from server on reconnect after offline jitter
  const prevConnectedRef = useRef(false);
  useEffect(() => {
    if (connected && !prevConnectedRef.current && state?.roll_number) {
      studentApi.state().then((st) => {
        const fresh = st?.state || st;
        if (fresh?.roll_number) {
          setState(withAnchor(fresh));
          setAgentOnline(!!fresh.agent_online);
          if (fresh.agent_sanitized !== undefined) setAgentSanitized(fresh.agent_sanitized !== false);
        }
      }).catch(() => {});
    }
    prevConnectedRef.current = connected;
  }, [connected, state?.roll_number]);

  useEffect(() => {
    if (state?.status === 'SUBMITTED' && document.fullscreenElement) {
      document.exitFullscreen().catch(() => {});
    }
  }, [state?.status]);

  useEffect(() => {
    let alive = true;
    if (state && state.status !== 'REGISTERED') {
      studentApi.messages()
        .then((r) => {
          if (!alive) return;
          setMessages((prev) => {
            const incoming = r.messages || [];
            const existingIds = new Set(prev.map((m) => m.id));
            const newMsgs = incoming.filter((m) => !existingIds.has(m.id));
            return newMsgs.length > 0 ? [...prev, ...newMsgs] : prev;
          });
        })
        .catch(() => {});
    }
    return () => { alive = false; };
  }, [state?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (typeof window !== 'undefined') {
      window.__uaiAgentOnline = !!agentOnline;
    }
  }, [agentOnline]);

  // Re-sync state & real agent status when WS is offline so status badges never freeze stale
  useEffect(() => {
    if (connected || !state?.roll_number || revoked) return undefined;
    const syncWhenOffline = () => {
      studentApi.state().then((res) => {
        const fresh = res?.state || res;
        if (fresh?.roll_number) {
          setState(withAnchor(fresh));
          setAgentOnline(!!fresh.agent_online);
          if (fresh.agent_sanitized !== undefined) setAgentSanitized(fresh.agent_sanitized !== false);
        }
      }).catch(() => {});
    };
    const interval = setInterval(syncWhenOffline, 6000);
    return () => clearInterval(interval);
  }, [connected, state?.roll_number, revoked]);

  // Resilient lock & evacuation reconciliation: poll state every 5s when locked or waiting on agent so dropped WS events never leave student trapped
  useEffect(() => {
    if ((!state?.is_locked && agentOnline) || !state?.roll_number || revoked) return undefined;
    const interval = setInterval(() => {
      studentApi.state().then((res) => {
        const fresh = res?.state || res;
        if (fresh && (!fresh.is_locked || fresh.status === 'SUBMITTED' || fresh.status === 'COMPLETED')) {
          setState(withAnchor(fresh));
          setAgentOnline(!!fresh.agent_online);
          if (fresh.agent_sanitized !== undefined) setAgentSanitized(fresh.agent_sanitized !== false);
          if (!fresh.is_locked && typeof window !== 'undefined') {
            window.dispatchEvent(new CustomEvent('uai:unlock'));
          }
        }
      }).catch(() => {});
    }, 5000);
    return () => clearInterval(interval);
  }, [state?.is_locked, agentOnline, state?.roll_number, revoked]);

  const logout = () => {
    try { window.dispatchEvent(new CustomEvent('uai:clean-exit')); } catch {}
    if (tokens.student()) {
      studentApi.logout().catch(() => {});
    }
    tokens.setStudent(null);
    try { sessionStorage.removeItem('uai_kiosk'); } catch {}
    if (typeof document !== 'undefined') {
      document.body.classList.remove('theme-dark', 'theme-light', 'theme-contrast');
      document.documentElement.removeAttribute('data-theme');
    }
    setState(null);
    setSubmission(null);
    setMessages([]);
    setActiveWarning(null);
    setBroadcastToast(null);
    setAnomalyAlerts([]);
    setAnomalyHistory([]);
    setProctorToasts([]);
    setCloseAttempted(false);
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    if (typeof window !== 'undefined' && window.ExamProctorShell?.finishExamSession) {
      Promise.resolve(window.ExamProctorShell.finishExamSession('logout'))
        .then((res) => {
          if (res && res.ok === false) {
            setRevoked('Session closed. Unable to unlock native window automatically.');
            setCloseAttempted(true);
            return;
          }
          setRevoked('');
        })
        .catch(() => {
          setRevoked('Session closed. Unable to unlock native window automatically.');
          setCloseAttempted(true);
        });
      return;
    }
    setRevoked('');
  };

  useEffect(() => {
    if (!(state?.status === 'SUBMITTED' || submission || revoked)) return;
    let storedTheme = 'light';
    try {
      const s = localStorage.getItem('uai_theme');
      if (s === 'dark' || s === 'light') storedTheme = s;
    } catch { /* ignore */ }
    if (typeof document !== 'undefined') {
      document.body.classList.remove('theme-dark', 'theme-light', 'theme-contrast');
      document.body.classList.add(`theme-${storedTheme}`);
      document.documentElement.setAttribute('data-theme', storedTheme);
    }
    syncDesktopChrome({
      theme: storedTheme,
      bg: storedTheme === 'dark' ? '#0f172a' : '#f8fafc',
      bgCss: '',
      border: storedTheme === 'dark' ? '#334155' : '#e2e8f0',
      text: storedTheme === 'dark' ? '#f1f5f9' : '#0f172a',
      muted: storedTheme === 'dark' ? '#94a3b8' : '#64748b',
      iconColor: storedTheme === 'dark' ? '#94a3b8' : '#64748b',
      subtitle: revoked ? 'Session Ended' : 'Examination Submitted',
      online: !!connected,
    });
  }, [state?.status, submission, revoked, connected]);

  if (booting) {
    return <div className="stu-center"><div className="spinner" /></div>;
  }

  // 1. If candidate has submitted or exam concluded, show the sealed completion screen
  if (state?.status === 'SUBMITTED' || submission) {
    const isDark = typeof document !== 'undefined' && document.body?.classList.contains('theme-dark');
    const inNativeShell = typeof window !== 'undefined' && !!window.ExamProctorShell?.finishExamSession;
    return (
      <div className="stu-center">
        <div className="stu-card" style={{ maxWidth: 560, textAlign: 'center' }}>
          <ExamLogo size={48} showText />
          <div className="stu-seal"><ShieldCheck size={46} /></div>
          <h2 style={{ fontSize: '1.55rem', marginBottom: 8, color: isDark ? '#f8fafc' : '#0f172a' }}>Examination Submitted &amp; Sealed</h2>
          <p className="stu-muted" style={{ color: isDark ? '#94a3b8' : '#475569', fontSize: '0.92rem' }}>Your workspace has been cryptographically sealed (HMAC-SHA256) and stored on the exam server.
            {submission?.mode === 'TIMEOUT' && ' It was submitted automatically when your time ended.'}
            {submission?.mode === 'FORCED' && ' It was submitted by the invigilator.'}
            {submission?.mode === 'SLOT_COMPLETED' && ' The examination was concluded by the faculty.'}
          </p>
          <div className="stu-kv">
            <div><span>Candidate</span><b>{state?.full_name} · {state?.roll_number}</b></div>
            <div><span>Exam</span><b>{state?.slot?.exam_lab_id}</b></div>
            <div><span>Paper set</span><b>{state?.assigned_set?.replace('_', ' ')}</b></div>
            {submission?.score != null && (
              <div><span>Score Achieved</span><b style={{ color: '#10b981', fontSize: '1.05rem' }}>{submission.score} / {submission.max_score} {submission.evaluation?.percentage != null ? `(${submission.evaluation.percentage}%)` : ''}</b></div>
            )}
            {submission?.hmac_signature && <div><span>Seal</span><b className="mono" style={{ color: '#059669' }}>{submission.hmac_signature.slice(0, 32)}…</b></div>}
            {submission?.total_files != null && <div><span>Items sealed</span><b>{submission.total_files}</b></div>}
          </div>
          <div style={{
            margin: '18px 0 12px',
            padding: '14px 18px',
            background: isDark ? 'rgba(5, 150, 105, 0.15)' : '#f0fdf4',
            border: isDark ? '1.5px solid rgba(52, 211, 153, 0.4)' : '1.5px solid #86efac',
            borderRadius: 12,
            color: isDark ? '#6ee7b7' : '#15803d',
            display: 'flex',
            alignItems: 'center',
            gap: 12,
            textAlign: 'left'
          }}>
            {closeAttempted ? (
              <ShieldCheck size={22} color="#10b981" style={{ flexShrink: 0 }} />
            ) : (
              <div className="spinner-sm" style={{ width: 20, height: 20, borderWidth: 2, borderColor: '#22c55e', borderTopColor: 'transparent', borderRadius: '50%', animation: 'spin 1s linear infinite', flexShrink: 0 }} />
            )}
            <div>
              <div style={{ fontWeight: 800, fontSize: '0.95rem', color: isDark ? '#a7f3d0' : '#166534' }}>
                {closeAttempted ? 'Exam Complete — Safe to Close Window' : 'Exam completed, please wait...'}
              </div>
              <div style={{ fontSize: '0.82rem', color: isDark ? '#6ee7b7' : '#15803d', marginTop: 2 }}>
                {closeAttempted
                  ? (inNativeShell
                      ? 'Your submission is sealed and workstation policies are being restored. Returning automatically to your Student Portal…'
                      : 'Your submission is sealed and workstation policies are restored. Your browser blocked automatic tab closing — you may now safely close this window.')
                  : inNativeShell
                    ? 'Workstation restrictions are being restored. Returning cleanly to your Student Portal…'
                    : 'Workstation restrictions are now being restored. This window will close automatically.'}
              </div>
            </div>
          </div>
          {!inNativeShell && (
            <div style={{ display: 'flex', gap: 10, justifyContent: 'center', marginTop: 14 }}>
              <button
                className="stu-btn stu-btn-ghost"
                onClick={() => attemptWindowClose('submitted')}
              >
                Close Window
              </button>
            </div>
          )}
        </div>
      </div>
    );
  }

  // 2. Session revoked or evacuated
  if (revoked) {
    const isDark = typeof document !== 'undefined' && document.body?.classList.contains('theme-dark');
    const inNativeShell = typeof window !== 'undefined' && !!window.ExamProctorShell?.finishExamSession;
    const isEvac = revoked.toLowerCase().includes('evacuat');
    const isFinished = revoked.toLowerCase().includes('complet') || revoked.toLowerCase().includes('submit') || revoked.toLowerCase().includes('conclud') || revoked.toLowerCase().includes('finish');
    return (
      <div className="stu-center">
        <div className="stu-card" style={{ maxWidth: 520, textAlign: 'center', borderTop: isEvac ? '4px solid #f59e0b' : isFinished ? '4px solid #10b981' : undefined }}>
          <ExamLogo size={44} showText />
          <h2 style={{ margin: '18px 0 8px', color: isDark ? '#f8fafc' : '#0f172a' }}>
            {isFinished ? (closeAttempted ? 'Exam Complete — Safe to Close Window' : 'Exam Completed') : isEvac ? 'Workstation Released' : 'Session Closed'}
          </h2>
          <p className="stu-muted" style={{ lineHeight: 1.6, color: isDark ? '#94a3b8' : '#475569' }}>
            {isFinished
              ? (closeAttempted
                  ? 'All exam progress is safely sealed. Your browser prevented automatic tab closing — you may now safely close this window.'
                  : 'Exam completed, please wait. Your workstation restrictions are being released and this window will close automatically.')
              : revoked}
          </p>
          <div style={{
            margin: '16px 0 10px',
            padding: '12px 16px',
            background: isFinished ? (isDark ? 'rgba(5, 150, 105, 0.15)' : '#f0fdf4') : (isDark ? '#131421' : '#f8fafc'),
            border: isFinished ? (isDark ? '1.5px solid rgba(52, 211, 153, 0.4)' : '1.5px solid #86efac') : (isDark ? '1px solid #232541' : '1px solid #e2e8f0'),
            borderRadius: 10,
            color: isFinished ? (isDark ? '#6ee7b7' : '#15803d') : (isDark ? '#cbd5e1' : '#334155'),
            fontSize: '0.86rem'
          }}>
            {isFinished
              ? '✓ All exam progress was safely sealed. Workstation is returning to normal.'
              : 'Workstation will now be restored to standard operating mode.'}
          </div>
          {(!inNativeShell || !isFinished) && (
            <div style={{ display: 'flex', gap: '10px', justifyContent: 'center', marginTop: 18 }}>
              {inNativeShell && isEvac && (
                <button
                  className="stu-btn stu-btn-primary"
                  onClick={() => attemptWindowClose('evacuate')}
                >
                  Return to Portal
                </button>
              )}
              {!inNativeShell && (
                <button
                  className="stu-btn stu-btn-ghost"
                  onClick={() => attemptWindowClose(isEvac ? 'evacuate' : 'submitted')}
                >
                  Close Window
                </button>
              )}
              {!isFinished && !isEvac && (
                <button className="stu-btn stu-btn-primary" onClick={logout}>
                  <LogOut size={16} /> Sign in again
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    );
  }

  if (detectPlatform() === 'unsupported') {
    return (
      <div className="stu-center stu-login-bg">
        <div className="stu-card" style={{ width: '100%', maxWidth: 480, textAlign: 'center', borderColor: '#ef4444', borderWidth: 2 }}>
          <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 14 }}>
            <ExamLogo size={46} showText isLight={false} />
          </div>
          <div style={{ display: 'flex', justifyContent: 'center', margin: '12px 0', color: '#ef4444' }}>
            <ShieldAlert size={40} />
          </div>
          <h2 style={{ color: '#f87171', fontSize: '1.35rem', marginBottom: 8, fontWeight: 800 }}>Mobile & Tablet Access Prohibited</h2>
          <p style={{ color: '#cbd5e1', fontSize: '0.9rem', lineHeight: 1.5, marginBottom: 14 }}>
            Smartphones, iPads, Android tablets, and Chromebooks are strictly blocked from examinations — even in Desktop Site mode.
          </p>
          <div style={{ padding: '12px 14px', background: '#fef2f2', border: '1.5px solid #fecaca', borderRadius: 10, color: '#991b1b', fontSize: '0.84rem', textAlign: 'left', lineHeight: 1.5 }}>
            <div>• Open this examination portal directly on an authorized <b>Windows, macOS, or Linux laptop/desktop</b>.</div>
          </div>
        </div>
      </div>
    );
  }

  if (!browserCheck.allowed && state) {
    const os = detectPlatform() === 'unsupported' ? 'windows' : detectPlatform();
    return (
      <div className="stu-center stu-login-bg">
        <div className="stu-card" style={{ width: '100%', maxWidth: 520, textAlign: 'center', borderColor: '#ef4444', borderWidth: 2 }}>
          <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 14 }}>
            <ExamLogo size={46} showText isLight={false} />
          </div>
          <div style={{ display: 'flex', justifyContent: 'center', margin: '12px 0', color: '#ef4444' }}>
            <ShieldAlert size={40} />
          </div>
          <h2 style={{ color: '#f87171', fontSize: '1.35rem', marginBottom: 8, fontWeight: 800 }}>ExamProctor Desktop Runtime Required</h2>
          <p style={{ color: '#cbd5e1', fontSize: '0.9rem', lineHeight: 1.55, marginBottom: 14 }}>
            Detected: <b>{browserCheck.name}</b>. Web browsers are restricted to Portal Sign-In &amp; Installer Download only — examinations must be launched inside the official <b>ExamProctor Desktop</b> application.
          </p>
          <div style={{ padding: '12px 14px', background: '#fef2f2', border: '1.5px solid #fecaca', borderRadius: 10, color: '#991b1b', fontSize: '0.84rem', textAlign: 'left', lineHeight: 1.55 }}>
            <div>• Google Chrome, Microsoft Edge, Opera, Brave, Firefox, and Safari cannot enter live exams directly.</div>
            <div style={{ marginTop: 6 }}>• Install <b>ExamProctor</b> below, launch the desktop app, and connect to this server.</div>
          </div>
          <div style={{ display: 'flex', gap: 10, justifyContent: 'center', marginTop: 16, flexWrap: 'wrap' }}>
            {os === 'macos' ? (
              <>
                <a
                  className="stu-btn stu-btn-primary"
                  href={studentApi.installerUrl('macos', 'arm64')}
                  download
                  onClick={(e) => {
                    e.preventDefault();
                    studentApi.downloadInstaller('macos', 'arm64').catch((err) => pushProctorToast(err?.message || 'Installer download failed.', 'err'));
                  }}
                >
                  Download Mac Apple Silicon (M1–M4)
                </a>
                <a
                  className="stu-btn stu-btn-ghost"
                  href={studentApi.installerUrl('macos', 'x86_64')}
                  download
                  onClick={(e) => {
                    e.preventDefault();
                    studentApi.downloadInstaller('macos', 'x86_64').catch((err) => pushProctorToast(err?.message || 'Installer download failed.', 'err'));
                  }}
                >
                  Download Mac Intel (x86_64)
                </a>
              </>
            ) : (
              <a
                className="stu-btn stu-btn-primary"
                href={studentApi.installerUrl(os)}
                download
                onClick={(e) => {
                  e.preventDefault();
                  studentApi.downloadInstaller(os).catch((err) => pushProctorToast(err?.message || 'Installer download failed.', 'err'));
                }}
              >
                Download ExamProctor ({os === 'linux' ? 'Linux' : 'Windows'})
              </a>
            )}
          </div>
        </div>
      </div>
    );
  }

  if (!state) {
    return (
      <ErrorBoundary>
        <StudentPortalDashboard />
      </ErrorBoundary>
    );
  }

  if (state.status === 'REGISTERED') {
    return (
      <ErrorBoundary>
        <PreExamBriefing state={state} agentOnline={agentOnline} agentSanitized={agentSanitized} connected={connected} onStarted={(st) => setState(withAnchor(st))} onLogout={logout} />
      </ErrorBoundary>
    );
  }

  const isMCQ = state.slot?.exam_type === 'MCQ';

  return (
    <>
      {!connected && offlineSeconds >= 4 && state?.status === 'ACTIVE' && !revoked && (
        <div
          role="status"
          style={{
            position: 'fixed',
            top: 10,
            left: '50%',
            transform: 'translateX(-50%)',
            zIndex: 9100,
            background: '#451a03',
            color: '#fef3c7',
            border: '1.5px solid #f59e0b',
            borderRadius: 10,
            padding: '8px 14px',
            fontSize: '.82rem',
            fontWeight: 600,
            boxShadow: '0 8px 24px rgba(0,0,0,0.45)',
            maxWidth: 640,
            textAlign: 'center',
          }}
        >
          Server connection lost ({offlineSeconds}s) — reconnecting automatically… If unreachable for 5 minutes, ExamProctor will safely restore your workstation.
        </div>
      )}
      {(broadcastToast || activeWarning || (!state?.is_locked && anomalyAlerts.length > 0)) && (
        <div
          style={{
            position: 'fixed',
            top: 66,
            right: 20,
            zIndex: 8900,
            display: 'flex',
            flexDirection: 'column',
            gap: 10,
            maxWidth: 440,
            pointerEvents: 'none',
          }}
        >
          {!state?.is_locked && anomalyAlerts.map((a) => (
            <div
              key={a.id}
              role="alert"
              style={{
                pointerEvents: 'auto',
                background: 'var(--surface-elevated, #1e1418)',
                color: 'var(--text-bright, #fff7ed)',
                border: `1.5px solid ${a.severity === 'CRITICAL' ? '#ef4444' : '#f59e0b'}`,
                boxShadow: '0 10px 25px -5px rgba(239, 68, 68, 0.32), 0 8px 10px -6px rgba(0, 0, 0, 0.5)',
                borderRadius: 12,
                padding: '12px 16px',
                display: 'flex',
                alignItems: 'flex-start',
                gap: 12,
                animation: 'slideIn .2s ease',
              }}
            >
              <div style={{ background: a.severity === 'CRITICAL' ? 'rgba(239, 68, 68, 0.22)' : 'rgba(245, 158, 11, 0.2)', border: `1px solid ${a.severity === 'CRITICAL' ? '#ef4444' : '#f59e0b'}`, borderRadius: 8, padding: 6, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                <ShieldAlert size={18} color={a.severity === 'CRITICAL' ? '#f87171' : '#fbbf24'} />
              </div>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginBottom: 3 }}>
                  <span style={{ fontSize: '.78rem', fontWeight: 800, color: a.severity === 'CRITICAL' ? '#f87171' : '#fbbf24', letterSpacing: '0.03em' }}>
                    {a.title}
                  </span>
                  <span style={{ fontSize: '.72rem', fontWeight: 700, background: 'rgba(239, 68, 68, 0.22)', color: '#fecaca', borderRadius: 999, padding: '2px 8px', whiteSpace: 'nowrap' }}>
                    {a.scoreText}
                  </span>
                </div>
                <div style={{ fontSize: '.85rem', lineHeight: 1.4, color: '#f8fafc', wordBreak: 'break-word' }}>
                  {a.message}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setAnomalyAlerts((prev) => prev.filter((x) => x.id !== a.id))}
                style={{
                  background: 'transparent',
                  border: 'none',
                  color: '#cbd5e1',
                  cursor: 'pointer',
                  padding: 4,
                  borderRadius: 4,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
                title="Dismiss anomaly notice"
              >
                <X size={16} />
              </button>
            </div>
          ))}

          {broadcastToast && (
            <div
              role="status"
              style={{
                pointerEvents: 'auto',
                background: 'var(--surface-elevated, #1e293b)',
                color: 'var(--text-bright, #f8fafc)',
                border: '1px solid #3b82f6',
                boxShadow: '0 10px 25px -5px rgba(0, 0, 0, 0.4), 0 8px 10px -6px rgba(0, 0, 0, 0.3)',
                borderRadius: 12,
                padding: '12px 16px',
                display: 'flex',
                alignItems: 'flex-start',
                gap: 12,
              }}
            >
              <div style={{ background: '#3b82f6', borderRadius: 8, padding: 6, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                <Bell size={18} color="#ffffff" />
              </div>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontSize: '.8rem', fontWeight: 700, color: '#60a5fa', marginBottom: 2 }}>
                  📢 ANNOUNCEMENT · {broadcastToast.sender || 'Invigilator'}
                </div>
                <div style={{ fontSize: '.86rem', lineHeight: 1.4, color: '#f1f5f9', wordBreak: 'break-word' }}>
                  {broadcastToast.message}
                </div>
              </div>
              <button
                onClick={() => setBroadcastToast(null)}
                style={{
                  background: 'transparent',
                  border: 'none',
                  color: '#94a3b8',
                  cursor: 'pointer',
                  padding: 4,
                  borderRadius: 4,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
                title="Dismiss announcement"
              >
                <X size={16} />
              </button>
            </div>
          )}

          {activeWarning && (
            <div
              role="alert"
              style={{
                pointerEvents: 'auto',
                background: 'var(--surface-elevated, #1c1917)',
                color: 'var(--text-bright, #fef2f2)',
                border: '1.5px solid #ef4444',
                boxShadow: '0 10px 25px -5px rgba(239, 68, 68, 0.35), 0 8px 10px -6px rgba(0, 0, 0, 0.5)',
                borderRadius: 12,
                padding: '12px 16px',
                display: 'flex',
                alignItems: 'flex-start',
                gap: 12,
                animation: 'slideIn .2s ease',
              }}
            >
          <div style={{ background: 'rgba(239, 68, 68, 0.2)', border: '1px solid #ef4444', borderRadius: 8, padding: 6, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
            <ShieldAlert size={18} color="#f87171" />
          </div>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontSize: '.8rem', fontWeight: 800, color: '#f87171', marginBottom: 2, letterSpacing: '0.03em' }}>
              ⚠️ OFFICIAL PROCTOR WARNING · {activeWarning.sender || 'Invigilator'}
            </div>
            <div style={{ fontSize: '.86rem', lineHeight: 1.4, color: '#fef2f2', wordBreak: 'break-word', fontWeight: 500 }}>
              {activeWarning.message}
            </div>
            <div style={{ marginTop: 8, display: 'flex', justifyContent: 'flex-end' }}>
              <button
                type="button"
                onClick={() => setActiveWarning(null)}
                style={{
                  background: '#dc2626',
                  color: '#ffffff',
                  border: 'none',
                  borderRadius: 6,
                  padding: '4px 12px',
                  fontSize: '0.78rem',
                  fontWeight: 700,
                  cursor: 'pointer',
                }}
              >
                Acknowledge
              </button>
            </div>
          </div>
          <button
            onClick={() => setActiveWarning(null)}
            style={{
              background: 'transparent',
              border: 'none',
              color: '#fca5a5',
              cursor: 'pointer',
              padding: 4,
              borderRadius: 4,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
            title="Dismiss warning"
          >
            <X size={16} />
          </button>
        </div>
          )}
        </div>
      )}

      {proctorToasts.length > 0 && (
        <div className="toasts" role="status" aria-live="polite" style={{ top: 'auto', bottom: 42, left: 56, right: 'auto' }}>
          {proctorToasts.map((t) => (
            <div key={t.id} className={`toast ${t.kind}`}>
              {t.text}
            </div>
          ))}
        </div>
      )}

      {((state?.slot?.enable_camera_proctoring !== false || !!state?.slot?.audio_proctoring) && (state.status === 'ACTIVE' || state.status === 'READY' || state.status === 'BRIEFING')) && (
        <WebcamCapture
          cameraProctoringEnabled={state?.slot?.enable_camera_proctoring !== false}
          audioProctoringEnabled={!!state?.slot?.audio_proctoring}
          paused={!!state?.is_paused || !!state?.is_locked}
        />
      )}
      {isMCQ ? (
        <StudentMCQView
          state={state}
          setState={setState}
          connected={connected}
          agentOnline={agentOnline}
          messages={messages}
          setMessages={setMessages}
          anomalyHistory={mergedAnomalyHistory}
          onRefreshAnomalies={refreshAnomalies}
          onSubmitted={(res) => { setSubmission(res); applyPatch({ status: 'SUBMITTED' }); announceExamCompleteOnce(); }}
        />
      ) : (
        <StudentView
          state={state}
          setState={setState}
          connected={connected}
          agentOnline={agentOnline}
          messages={messages}
          setMessages={setMessages}
          anomalyHistory={mergedAnomalyHistory}
          onRefreshAnomalies={refreshAnomalies}
          onSubmitted={(res) => { setSubmission(res); applyPatch({ status: 'SUBMITTED' }); announceExamCompleteOnce(); }}
        />
      )}
    </>
  );
}
