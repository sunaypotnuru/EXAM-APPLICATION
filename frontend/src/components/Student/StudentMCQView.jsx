import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Clock, Bookmark, ArrowLeft, ArrowRight,
  RotateCcw, Send, CheckCircle2, AlertTriangle,
  Sun, Moon, Eye, EyeOff, Layers, Check, MessageSquare, X
} from 'lucide-react';
import ExamLogo from '../Common/ExamLogo';
import { MessagesPanel } from './SidePanels';
import { useBranding } from '../../hooks/useBranding';
import { useViewportHeightClip } from '../../hooks/useViewportHeightClip';
import LockdownOverlay from './LockdownOverlay';
import AssistantModal from './AssistantModal';
import AnomalyListModal from './AnomalyListModal';
import TimeWarningModal from './TimeWarningModal';
import useProctoring from '../../hooks/useProctoring';
import { isExamFullscreen, isNativeKioskFs } from '../../utils/kioskFullscreen';
import { installAppZoomHandler } from '../../utils/appZoom';
import { studentApi, syncDesktopChrome, draftStore } from '../../services/api';
import { voiceAnnouncer } from '../../services/voice';
import { backdropDismissHandlers } from '../../utils/backdropDismiss';
import '../../styles/student.css';

const fmtTimer = (secs) => {
  const s = Math.max(0, Math.floor(secs));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  if (h > 0) {
    return `${h}:${String(m).padStart(2, '0')}:${String(rem).padStart(2, '0')}`;
  }
  return `${String(m).padStart(2, '0')}:${String(rem).padStart(2, '0')}`;
};

export default function StudentMCQView({
  state,
  setState,
  connected,
  agentOnline,
  messages = [],
  setMessages,
  anomalyHistory = [],
  onRefreshAnomalies,
  onSubmitted,
}) {
  const { branding } = useBranding();
  const clippedHeight = useViewportHeightClip();
  const [showMessages, setShowMessages] = useState(false);
  const [enlargedDiagram, setEnlargedDiagram] = useState('');
  const [showAnomaliesModal, setShowAnomaliesModal] = useState(false);
  const [anomaliesLoading, setAnomaliesLoading] = useState(false);
  const anomalyHoverTimerRef = useRef(null);
  const openAnomalyOverlay = useCallback(() => {
    if (anomalyHoverTimerRef.current) clearTimeout(anomalyHoverTimerRef.current);
    setShowAnomaliesModal(true);
    if (onRefreshAnomalies) {
      setAnomaliesLoading(true);
      Promise.resolve(onRefreshAnomalies()).finally(() => setAnomaliesLoading(false));
    }
  }, [onRefreshAnomalies]);
  const scheduleCloseAnomalyOverlay = useCallback(() => {
    if (anomalyHoverTimerRef.current) clearTimeout(anomalyHoverTimerRef.current);
    anomalyHoverTimerRef.current = setTimeout(() => setShowAnomaliesModal(false), 160);
  }, []);
  useEffect(() => () => {
    if (anomalyHoverTimerRef.current) clearTimeout(anomalyHoverTimerRef.current);
  }, []);
  useEffect(() => installAppZoomHandler(), []);
  const [vivaResumeOpen, setVivaResumeOpen] = useState(false);
  const unreadMsgs = messages.filter((m) => m.fresh).length;
  useEffect(() => {
    if (showMessages && unreadMsgs && setMessages) {
      setMessages((ms) => ms.map((m) => ({ ...m, fresh: false })));
    }
  }, [showMessages, unreadMsgs, setMessages]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [paper, setPaper] = useState(null);
  const [questions, setQuestions] = useState([]);
  const [currentIdx, setCurrentIdx] = useState(0);
  const [responses, setResponses] = useState({});
  const responsesRef = useRef({});
  const [visited, setVisited] = useState(() => new Set([0]));
  const [isFullscreen, setIsFullscreen] = useState(() => isExamFullscreen());
  const [disconnectedSecs, setDisconnectedSecs] = useState(0);
  const [showSubmitModal, setShowSubmitModal] = useState(false);
  const [finishPw, setFinishPw] = useState('');
  const [showFinishPw, setShowFinishPw] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState('');
  const [paletteFilter, setPaletteFilter] = useState('all');
  const [savedToast, setSavedToast] = useState(false);
  const [mcqAlert, setMcqAlert] = useState(null);
  const [submitAck, setSubmitAck] = useState(false);
  const warnedMilestonesRef = useRef(new Set());
  const prevRemToastRef = useRef(null);
  const [timeWarnModal, setTimeWarnModal] = useState(null);
  const showMcqAlert = useCallback((text, kind = 'warn', ttl = 3600) => {
    const alertId = Date.now() + Math.random();
    setMcqAlert({ text, kind, id: alertId });
    setTimeout(() => setMcqAlert((cur) => (cur?.id === alertId ? null : cur)), ttl);
  }, []);
  const mcqBackupKey = `uai_mcq_pending_${state?.slot?.id || 'slot'}_${state?.roll_number || 'stu'}`;
  const pendingMcqRef = useRef({});

  const persistPendingMcq = useCallback((nextPending) => {
    pendingMcqRef.current = nextPending;
    try {
      if (Object.keys(nextPending).length > 0) {
        draftStore.set(mcqBackupKey, JSON.stringify(nextPending));
      } else {
        draftStore.remove(mcqBackupKey);
      }
    } catch { /* ignore */ }
  }, [mcqBackupKey]);

  const flushPendingMcq = useCallback(async () => {
    const entries = Object.entries(pendingMcqRef.current || {});
    if (!entries.length) return;
    const remaining = { ...pendingMcqRef.current };
    for (const [qid, payload] of entries) {
      try {
        await studentApi.mcqResponse(qid, payload.selected, !!payload.marked_review);
        delete remaining[qid];
      } catch {
        /* keep remaining queued */
      }
    }
    persistPendingMcq(remaining);
  }, [persistPendingMcq]);

  useEffect(() => {
    if (connected) {
      flushPendingMcq();
    }
  }, [connected, flushPendingMcq]);
  const [theme, setTheme] = useState(() => {
    if (typeof window !== 'undefined') {
      const stored = localStorage.getItem('uai_theme');
      if (stored === 'dark' || stored === 'light') return stored;
    }
    return 'light';
  });

  useEffect(() => {
    try {
      localStorage.setItem('uai_theme', theme);
    } catch { /* ignore */ }
    if (typeof document !== 'undefined') {
      document.body.classList.remove('theme-dark', 'theme-light', 'theme-contrast');
      document.body.classList.add(`theme-${theme}`);
      document.documentElement.setAttribute('data-theme', theme);
    }
    const isDark = theme === 'dark';
    syncDesktopChrome({
      theme: isDark ? 'dark' : 'light',
      bg: isDark ? '#131421' : '#f8fafc',
      bgCss: '',
      border: isDark ? '#232541' : '#e2e8f0',
      text: isDark ? '#f8fafc' : '#0f172a',
      muted: isDark ? '#94a3b8' : '#64748b',
      iconColor: isDark ? '#94a3b8' : '#64748b',
      subtitle: state?.slot?.exam_lab_id ? `MCQ Exam · ${state.slot.exam_lab_id}` : 'MCQ Exam',
      online: !!connected,
    });
  }, [theme, state?.slot?.exam_lab_id, connected]);

  const cycleTheme = () => {
    setTheme((t) => (t === 'light' ? 'dark' : 'light'));
  };

  // Timer calculations isolated from parent re-renders so question grid stays responsive
  const computeMcqRemaining = useCallback((t, isPaused, nowMs = Date.now()) => {
    if (!t) return 0;
    if (isPaused) return Math.max(0, t.remaining_seconds ?? 0);
    const serverNowStr = t.serverNow || t.server_now;
    const anchorMs = t.localAnchor || nowMs;
    if (t.started && t.deadline && serverNowStr) {
      const srvMs = Date.parse(serverNowStr);
      const ddlMs = Date.parse(t.deadline);
      if (!Number.isNaN(srvMs) && !Number.isNaN(ddlMs)) {
        const estimatedServerNow = srvMs + Math.max(0, nowMs - anchorMs);
        return Math.max(0, (ddlMs - estimatedServerNow) / 1000);
      }
    }
    return Math.max(0, (t.remaining_seconds ?? 0) - (nowMs - anchorMs) / 1000);
  }, []);
  const getMcqRemainingSecs = useCallback(
    () => computeMcqRemaining(state.timing, state.is_paused, Date.now()),
    [computeMcqRemaining, state.timing, state.is_paused],
  );

  const [timerUrgent, setTimerUrgent] = useState(() => computeMcqRemaining(state.timing, state.is_paused) < 300);
  const [timeOver, setTimeOver] = useState(() => Boolean(state.timing?.started && !state.is_paused && computeMcqRemaining(state.timing, state.is_paused) <= 0));
  const timerSpanRef = useRef(null);

  useEffect(() => {
    if (!connected) {
      const t = setInterval(() => setDisconnectedSecs((s) => s + 1), 1000);
      return () => {
        clearInterval(t);
        setDisconnectedSecs(0);
      };
    }
    return undefined;
  }, [connected]);

  useEffect(() => {
    responsesRef.current = responses;
  }, [responses]);

  // Update DOM clock text + milestone warnings at 1Hz without re-rendering the whole MCQ component
  useEffect(() => {
    const tick = () => {
      const rem = computeMcqRemaining(state.timing, state.is_paused, Date.now());
      if (timerSpanRef.current) timerSpanRef.current.textContent = fmtTimer(rem);
      const nextUrgent = rem < 300;
      setTimerUrgent((p) => (p === nextUrgent ? p : nextUrgent));
      const nextOver = Boolean(state.timing?.started && rem <= 0 && !state.is_paused);
      setTimeOver((p) => (p === nextOver ? p : nextOver));
      if (!state.timing?.started || state.is_paused || nextOver) {
        prevRemToastRef.current = rem;
        return;
      }
      const prevRem = prevRemToastRef.current;
      if (prevRem !== null && rem > prevRem + 15) {
        for (const m of [30, 10, 5, 1]) {
          if (rem > m * 60 + 5) warnedMilestonesRef.current.delete(m);
        }
        setTimeWarnModal((cur) => (cur && rem > cur * 60 + 5 ? null : cur));
      }
      prevRemToastRef.current = rem;
      const minsUp = Math.ceil(rem / 60);
      for (const mins of [1, 5, 10, 30]) {
        const thresh = mins * 60;
        const crossed = rem <= thresh && (
          minsUp === mins
          || (prevRem !== null && prevRem > thresh)
          || rem > thresh - 5
        );
        if (crossed && rem > 0 && !warnedMilestonesRef.current.has(mins)) {
          warnedMilestonesRef.current.add(mins);
          if (mins === 10 || mins === 5) {
            setTimeWarnModal(mins);
            break;
          } else {
            showMcqAlert(`${mins} minute${mins === 1 ? '' : 's'} remaining in examination.`, mins <= 5 ? 'error' : 'warn', 5000);
            break;
          }
        }
      }
    };
    tick();
    if (!state.timing?.started || state.is_paused) return undefined;
    const t = setInterval(tick, 1000);
    return () => clearInterval(t);
  }, [state.timing, state.is_paused, computeMcqRemaining, showMcqAlert]);

  const [reloadSeq, setReloadSeq] = useState(0);

  // Load candidate paper with deterministic jumbling
  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const res = await studentApi.mcqQuestions();
        if (!alive) return;
        setPaper(res);
        setQuestions(res.questions || []);
        const serverResponses = res.responses || {};
        let pendingLocal = {};
        try {
          pendingLocal = JSON.parse(draftStore.get(mcqBackupKey) || '{}') || {};
        } catch { pendingLocal = {}; }
        const merged = { ...serverResponses };
        for (const [qid, entry] of Object.entries(pendingLocal)) {
          if (entry && typeof entry === 'object') {
            merged[qid] = { ...(merged[qid] || {}), ...entry };
          }
        }
        pendingMcqRef.current = pendingLocal;
        responsesRef.current = merged;
        setResponses(merged);
        if (Object.keys(pendingLocal).length > 0) {
          flushPendingMcq();
        }
      } catch (err) {
        console.error('Failed to load MCQ paper:', err);
        if (alive) setLoadError(err?.message || 'Unable to load the examination paper. Please retry.');
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, [reloadSeq, mcqBackupKey, flushPendingMcq]);

  // Fullscreen & Lockdown proctoring
  useProctoring({
    enabled: state.status === 'ACTIVE' && !state.is_locked && !state.is_paused,
    onFullscreenChange: setIsFullscreen,
    onServerResult: (res) => {
      if (!res || res.throttled) return;
      if (res.is_locked) {
        if (typeof window !== 'undefined' && window.__uaiAgentOnline) {
          voiceAnnouncer.noteExternalSpeech(7500);
        } else {
          voiceAnnouncer.announceQuarantineLock();
        }
      }
      setState((prev) => ({
        ...prev,
        violation_points: res.violation_points !== undefined ? res.violation_points : prev.violation_points,
        total_violations: res.total_violations !== undefined ? res.total_violations : prev.total_violations,
        max_violations: res.max_violations !== undefined ? res.max_violations : prev.max_violations,
        ...(res.is_locked ? {
          is_locked: true,
          lock_reason: res.lock_reason || prev.lock_reason || 'Automated lockdown: maximum proctoring violation threshold reached.',
        } : {}),
      }));
    },
  });

  const reenterFs = async () => {
    try {
      if (isNativeKioskFs()) {
        setIsFullscreen(true);
        return;
      }
      if (!document.fullscreenElement) {
        await document.documentElement.requestFullscreen();
      }
      if (navigator.keyboard && typeof navigator.keyboard.lock === 'function') {
        try {
          await navigator.keyboard.lock(['Escape']);
        } catch { /* ignore */ }
      }
      if (document.fullscreenElement || document.webkitFullscreenElement) {
        setIsFullscreen(true);
      }
    } catch {
      // browser may block if not user gesture
    }
  };

  // Auto-submit when time expires (with 1.5s backoff retry on client/server clock skew)
  const autoSubmitRef = useRef(false);
  const autoSubmitTimerRef = useRef(null);
  const onSubmittedRef = useRef(onSubmitted);
  useEffect(() => {
    onSubmittedRef.current = onSubmitted;
  }, [onSubmitted]);

  useEffect(() => {
    if (!timeOver || state.status !== 'ACTIVE') return undefined;
    if (autoSubmitRef.current) return undefined;
    let cancelled = false;
    const attemptAutoSubmit = () => {
      if (cancelled || autoSubmitRef.current) return;
      autoSubmitRef.current = true;
      flushPendingMcq()
        .catch(() => {})
        .finally(() => studentApi.mcqSubmit(''))
        .then((res) => {
          if (!cancelled) {
            draftStore.remove(mcqBackupKey);
            if (typeof window !== 'undefined') window.dispatchEvent(new Event('uai:clean-exit'));
            onSubmittedRef.current(res);
          }
        })
        .catch((err) => {
          if (cancelled) return;
          if (err?.status === 409) {
            studentApi.state().then((st) => {
              const fresh = st?.state || st;
              if (!cancelled && fresh?.status === 'SUBMITTED') onSubmittedRef.current(fresh);
            }).catch(() => {});
            return;
          }
          // Reset flag and retry after 1.5s backoff so clock skew never stalls auto-submit
          autoSubmitRef.current = false;
          autoSubmitTimerRef.current = setTimeout(attemptAutoSubmit, 1500);
        });
    };
    attemptAutoSubmit();
    return () => {
      cancelled = true;
      autoSubmitRef.current = false;
      if (autoSubmitTimerRef.current) {
        clearTimeout(autoSubmitTimerRef.current);
        autoSubmitTimerRef.current = null;
      }
    };
  }, [timeOver, state.status, mcqBackupKey, flushPendingMcq]);

  // Track visited questions
  const goToQuestion = (idx) => {
    if (idx < 0 || idx >= questions.length) return;
    setVisited((prev) => new Set([...prev, idx]));
    setCurrentIdx(idx);
  };

  const currentQ = questions[currentIdx] || null;
  const currentResp = currentQ ? (responses[currentQ.id] || {}) : {};

  // Helper to extract selected options as normalized uppercase IDs
  const getSelectedList = (r) => {
    if (!r) return [];
    const sel = r.selected ?? r.selected_options;
    if (!sel) return [];
    if (Array.isArray(sel)) return sel.map((s) => String(s).trim().toUpperCase()).filter(Boolean);
    if (typeof sel === 'string') {
      return sel.includes(',')
        ? sel.split(',').map((s) => s.trim().toUpperCase()).filter(Boolean)
        : (sel.trim() ? [sel.trim().toUpperCase()] : []);
    }
    return [];
  };

  // Answer selection handler (supports both single-choice radio and multi-choice toggle)
  const handleSelectOption = useCallback(async (optionId) => {
    if (!currentQ || state.is_locked || timeOver) return;
    const normOptId = String(optionId).trim().toUpperCase();
    const nowIso = new Date().toISOString();
    const prevResponses = responsesRef.current || {};
    const cur = prevResponses[currentQ.id] || {};
    const isMarked = !!cur.marked_review;
    let nextSelected;

    if (currentQ.multiple_choice) {
      // Multi-select toggle (send [] rather than null so server records cleared MSQ choice)
      const curList = getSelectedList(cur);
      nextSelected = curList.includes(normOptId)
        ? curList.filter((x) => x !== normOptId)
        : [...curList, normOptId].sort();
    } else {
      // Single-choice select
      nextSelected = normOptId;
    }

    const savePayload = { selected: nextSelected, marked_review: isMarked, updated_at: nowIso };
    const nextResponses = {
      ...prevResponses,
      [currentQ.id]: {
        ...cur,
        ...savePayload,
      },
    };
    responsesRef.current = nextResponses;
    setResponses(nextResponses);
    persistPendingMcq({ ...pendingMcqRef.current, [currentQ.id]: savePayload });

    try {
      await studentApi.mcqResponse(currentQ.id, nextSelected, isMarked);
      const nextP = { ...pendingMcqRef.current };
      delete nextP[currentQ.id];
      persistPendingMcq(nextP);
      setSavedToast(true);
      setTimeout(() => setSavedToast(false), 1800);
    } catch (err) {
      console.error('Failed to auto-save MCQ response:', err);
      showMcqAlert(err?.message || 'Offline/save error — answer cached locally & will retry automatically.', 'warn', 4500);
    }
  }, [currentQ, state.is_locked, timeOver, showMcqAlert, persistPendingMcq]);

  // Toggle Mark for Review
  const handleToggleReview = useCallback(async () => {
    if (!currentQ || state.is_locked || timeOver) return;
    const nowIso = new Date().toISOString();
    const prevResponses = responsesRef.current || {};
    const cur = prevResponses[currentQ.id] || {};
    const nextReview = !cur.marked_review;
    const selectedVal = cur.selected ?? cur.selected_options ?? (currentQ.multiple_choice ? [] : '');

    const savePayload = { selected: selectedVal, marked_review: nextReview, updated_at: nowIso };
    const nextResponses = {
      ...prevResponses,
      [currentQ.id]: {
        ...cur,
        ...savePayload,
      },
    };
    responsesRef.current = nextResponses;
    setResponses(nextResponses);
    persistPendingMcq({ ...pendingMcqRef.current, [currentQ.id]: savePayload });

    try {
      await studentApi.mcqResponse(currentQ.id, selectedVal, nextReview);
      const nextP = { ...pendingMcqRef.current };
      delete nextP[currentQ.id];
      persistPendingMcq(nextP);
    } catch (err) {
      console.error('Failed to save review status:', err);
      showMcqAlert(err?.message || 'Saved locally — review flag will sync when connection resumes.', 'warn', 4000);
    }
  }, [currentQ, state.is_locked, timeOver, showMcqAlert, persistPendingMcq]);

  // Clear current response
  const handleClearResponse = useCallback(async () => {
    if (!currentQ || state.is_locked || timeOver) return;
    const nowIso = new Date().toISOString();
    const prevResponses = responsesRef.current || {};
    const cur = prevResponses[currentQ.id] || {};
    const isMarked = !!cur.marked_review;
    const clearVal = currentQ.multiple_choice ? [] : '';

    const savePayload = { selected: clearVal, marked_review: isMarked, updated_at: nowIso };
    const nextResponses = {
      ...prevResponses,
      [currentQ.id]: {
        ...cur,
        ...savePayload,
      },
    };
    responsesRef.current = nextResponses;
    setResponses(nextResponses);
    persistPendingMcq({ ...pendingMcqRef.current, [currentQ.id]: savePayload });

    try {
      await studentApi.mcqResponse(currentQ.id, clearVal, isMarked);
      const nextP = { ...pendingMcqRef.current };
      delete nextP[currentQ.id];
      persistPendingMcq(nextP);
    } catch (err) {
      console.error('Failed to clear response:', err);
      showMcqAlert(err?.message || 'Cleared locally — will sync when connection resumes.', 'warn', 4000);
    }
  }, [currentQ, state.is_locked, timeOver, showMcqAlert, persistPendingMcq]);

  // Escape key closes MCQ submit modal cleanly
  useEffect(() => {
    if (!showSubmitModal || submitting) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') setShowSubmitModal(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [showSubmitModal, submitting]);

  // Submission handler
  const handleSubmitConfirm = async (e) => {
    e.preventDefault();
    if (submitting || state.is_locked) return;
    if (!submitAck) {
      setSubmitError('Please check the confirmation box before submitting.');
      return;
    }
    setSubmitError('');
    setSubmitting(true);
    try {
      await flushPendingMcq();
      const res = await studentApi.mcqSubmit(finishPw);
      draftStore.remove(mcqBackupKey);
      setShowSubmitModal(false);
      if (typeof window !== 'undefined') window.dispatchEvent(new Event('uai:clean-exit'));
      onSubmitted(res);
    } catch (err) {
      setSubmitError(err.message || 'Submission failed. Please verify the finish password.');
    } finally {
      setSubmitting(false);
    }
  };

  // Summary counts for palette & submission
  const totalCount = questions.length;
  let answeredOnlyCount = 0;
  let answeredAndReviewCount = 0;
  let reviewOnlyCount = 0;
  let notAnsweredCount = 0;
  let notVisitedCount = 0;

  questions.forEach((q, idx) => {
    const r = responses[q.id];
    const isSel = getSelectedList(r).length > 0;
    const isRev = !!r?.marked_review;
    if (isSel && isRev) {
      answeredAndReviewCount++;
    } else if (isSel) {
      answeredOnlyCount++;
    } else if (isRev) {
      reviewOnlyCount++;
    } else if (visited.has(idx)) {
      notAnsweredCount++;
    } else {
      notVisitedCount++;
    }
  });

  const answeredCount = answeredOnlyCount + answeredAndReviewCount;
  const markedCount = reviewOnlyCount + answeredAndReviewCount;

  // Extract sections list
  const paperSections = paper?.sections;
  const sectionsList = useMemo(() => {
    if (paperSections && paperSections.length > 0) {
      return paperSections.map((sec) => {
        const firstIdx = questions.findIndex((q) => (q.section || q.section_name || 'Section A') === sec.name);
        const secCount = sec.count ?? sec.total_questions ?? questions.filter((q) => (q.section || q.section_name || 'Section A') === sec.name).length;
        return {
          ...sec,
          startIndex: sec.startIndex ?? (firstIdx >= 0 ? firstIdx : 0),
          count: secCount,
        };
      });
    }
    const m = {};
    questions.forEach((q, idx) => {
      const s = q.section || q.section_name || 'Section A';
      if (!m[s]) {
        m[s] = { name: s, startIndex: idx, count: 0, max_attempt: q.max_attempt ?? null };
      }
      m[s].count += 1;
      if (q.max_attempt && !m[s].max_attempt) m[s].max_attempt = q.max_attempt;
    });
    return Object.values(m);
  }, [paperSections, questions]);

  const isDark = theme === 'dark';

  const mcqColors = {
    bg: isDark ? '#060608' : '#f8fafc',
    headerBg: isDark ? '#111015' : '#ffffff',
    headerBorder: isDark ? '#26252e' : '#e2e8f0',
    text: isDark ? '#f3f4f6' : '#0f172a',
    muted: isDark ? '#9496a1' : '#64748b',
    border: isDark ? '#26252e' : '#e2e8f0',
    cardBg: isDark ? '#111015' : '#ffffff',
    panel: isDark ? '#111015' : '#ffffff',
    optBg: isDark ? '#16151b' : '#ffffff',
    optBorder: isDark ? '#26252e' : '#cbd5e1',
    optSelectedBg: isDark ? 'rgba(59, 130, 246, 0.15)' : '#eff6ff',
    optSelectedBorder: isDark ? '#3b82f6' : '#2563eb',
    optSelectedText: isDark ? '#60a5fa' : '#1d4ed8',
    optLetterBg: isDark ? '#16151b' : '#f1f5f9',
    optLetterColor: isDark ? '#9496a1' : '#475569',
    codeBg: isDark ? '#060608' : '#f1f5f9',
    codeText: isDark ? '#f3f4f6' : '#0f172a',
    codeBorder: isDark ? '#26252e' : '#e2e8f0',
    paletteBg: isDark ? '#111015' : '#ffffff',
    paletteLegendBg: isDark ? '#060608' : '#f8fafc',
    modalBg: isDark ? '#111015' : '#ffffff',
    modalCardBg: isDark ? '#060608' : '#f1f5f9',
    modalBorder: isDark ? '#26252e' : '#e2e8f0',
    inputBg: isDark ? '#16151b' : '#ffffff',
    inputBorder: isDark ? '#26252e' : '#cbd5e1',
    inputText: isDark ? '#f3f4f6' : '#0f172a',
    timerBg: timerUrgent ? 'rgba(239, 68, 68, 0.2)' : (isDark ? '#16151b' : '#f1f5f9'),
    timerBorder: timerUrgent ? '#ef4444' : (isDark ? '#26252e' : '#cbd5e1'),
    timerColor: timerUrgent ? '#ef4444' : (isDark ? '#60a5fa' : '#0284c7'),
    accent: isDark ? '#3b82f6' : '#0284c7',
  };

  if (loading && !paper) {
    return (
      <div className="stu-center">
        <div className="spinner" />
        <p style={{ marginTop: 12, color: 'var(--muted, #94a3b8)' }}>Loading Examination Paper…</p>
      </div>
    );
  }

  if (loadError && !paper) {
    return (
      <div className="stu-center" style={{ gap: 12, textAlign: 'center', padding: 24 }}>
        <AlertTriangle size={34} color="#ef4444" />
        <h3 style={{ margin: 0 }}>Could not load examination paper</h3>
        <p style={{ margin: 0, color: 'var(--muted, #94a3b8)', maxWidth: 420 }}>{loadError}</p>
        <button
          className="stu-btn"
          onClick={() => {
            setLoadError('');
            setLoading(true);
            setReloadSeq((n) => n + 1);
          }}
          style={{ marginTop: 6, background: '#2563eb', color: '#fff', border: 'none', padding: '8px 18px', borderRadius: 6, cursor: 'pointer', fontWeight: 600 }}
        >
          Retry
        </button>
      </div>
    );
  }

  return (
    <div className="mcq-view-container" style={{ display: 'flex', flexDirection: 'column', height: clippedHeight ? `${clippedHeight}px` : '100vh', width: '100vw', background: mcqColors.bg, color: mcqColors.text, overflow: 'hidden' }}>
      {/* Top Navigation Bar */}
      <header className="mcq-header" style={{
        height: 60,
        background: mcqColors.headerBg,
        borderBottom: `1px solid ${mcqColors.headerBorder}`,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        padding: '0 20px',
        flexShrink: 0
      }}>
        <div className="mcq-header-left" style={{ display: 'flex', alignItems: 'center', gap: 14, minWidth: 0 }}>
          <ExamLogo size={32} showText={false} />
          <div style={{ minWidth: 0 }}>
            <div style={{ fontWeight: 700, fontSize: '.95rem', color: mcqColors.text, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {state.slot?.exam_title || 'Objective MCQ Examination'}
            </div>
            <div style={{ fontSize: '.75rem', color: mcqColors.muted, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {branding?.institution_name ? `${branding.institution_name} · ` : ''}Set {state.assigned_set?.replace('SET_', '')} · {state.slot?.exam_lab_id}
            </div>
          </div>
        </div>

        {/* Real-time Countdown Timer */}
        <div style={{
          display: 'flex',
          alignItems: 'center',
          gap: 8,
          padding: '6px 14px',
          borderRadius: 20,
          background: state.is_paused ? 'rgba(217, 119, 6, 0.14)' : mcqColors.timerBg,
          border: `1px solid ${state.is_paused ? '#d97706' : mcqColors.timerBorder}`,
          color: state.is_paused ? '#d97706' : mcqColors.timerColor,
          fontWeight: 700,
          fontSize: '1rem',
          letterSpacing: '0.04em',
          flexShrink: 0
        }}>
          <Clock size={16} />
          <span ref={timerSpanRef}>{state.is_paused ? 'PAUSED ' : ''}{fmtTimer(computeMcqRemaining(state.timing, state.is_paused))}</span>
        </div>

        <div className="mcq-header-right" style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <button
            type="button"
            className="stu-btn stu-btn-ghost sm"
            onMouseEnter={openAnomalyOverlay}
            onMouseLeave={scheduleCloseAnomalyOverlay}
            onClick={openAnomalyOverlay}
            title="Hover to inspect recorded violations"
            style={{
              fontSize: '.74rem',
              padding: '4px 9px',
              display: 'inline-flex',
              alignItems: 'center',
              gap: 5,
              fontWeight: 600,
              color: (state.violation_points ?? 0) === 0 ? '#10b981' : (state.violation_points ?? 0) >= (state.max_violations ?? state.slot?.max_violations ?? 10) * 0.6 ? '#ef4444' : '#f59e0b',
              borderColor: (state.violation_points ?? 0) === 0 ? 'rgba(16, 185, 129, 0.35)' : 'rgba(245, 158, 11, 0.45)',
            }}
          >
            <AlertTriangle size={13} />
            <span>Violations {state.violation_points ?? 0}/{state.max_violations ?? state.slot?.max_violations ?? 10}</span>
          </button>
          <span
            title={connected ? 'Live exam connection active' : 'Connection lost — attempting reconnect'}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 5,
              fontSize: '.74rem',
              fontWeight: 600,
              color: connected ? '#10b981' : '#f59e0b',
            }}
          >
            <span style={{ width: 7, height: 7, borderRadius: '50%', background: connected ? '#10b981' : '#f59e0b' }} />
            {connected ? 'Live' : 'Reconnecting…'}
          </span>
          <button
            type="button"
            className="stu-btn stu-btn-ghost sm"
            onClick={() => setShowMessages((v) => !v)}
            title="View invigilator messages & broadcasts"
            style={{
              fontSize: '0.74rem',
              padding: '4px 10px',
              display: 'inline-flex',
              alignItems: 'center',
              gap: 6,
              background: showMessages ? (isDark ? 'rgba(59,130,246,0.22)' : '#dbeafe') : undefined,
            }}
          >
            <MessageSquare size={13} />
            <span>Messages</span>
            {(unreadMsgs > 0 || messages.length > 0) && (
              <span style={{
                padding: '0 6px',
                borderRadius: 999,
                fontSize: '.68rem',
                fontWeight: 700,
                background: unreadMsgs > 0 ? '#ef4444' : (isDark ? '#334155' : '#e2e8f0'),
                color: unreadMsgs > 0 ? '#ffffff' : mcqColors.text,
              }}>
                {unreadMsgs > 0 ? unreadMsgs : messages.length}
              </span>
            )}
          </button>
          <button
            type="button"
            className="stu-btn stu-btn-ghost sm"
            onClick={cycleTheme}
            title={`Current: ${theme === 'dark' ? 'Dark' : 'Light'}. Click to toggle.`}
            style={{ fontSize: '0.74rem', padding: '4px 8px' }}
          >
            {theme === 'dark' ? <Moon size={13} color="#60a5fa" /> : <Sun size={13} color="#f59e0b" />}
            {' '}{theme === 'dark' ? 'Dark' : 'Light'}
          </button>
          <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
            {state.profile_pic_b64 ? (
              <img src={state.profile_pic_b64} alt={state.full_name || state.roll_number} className="ide-user-avatar" />
            ) : (
              <span className="ide-user-avatar fallback">{(state.full_name || state.roll_number || 'S').slice(0, 2).toUpperCase()}</span>
            )}
            <div style={{ textAlign: 'right' }}>
              <div style={{ fontWeight: 600, fontSize: '.88rem', color: mcqColors.text }}>{state.full_name}</div>
              <div className="mono" style={{ fontSize: '.75rem', color: mcqColors.muted }}>{state.roll_number}</div>
            </div>
          </div>
          <button
            disabled={submitting || state.status !== 'ACTIVE' || state.is_locked}
            onClick={() => {
              setSubmitError('');
              setFinishPw('');
              setSubmitAck(false);
              setShowSubmitModal(true);
            }}
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              background: '#059669',
              color: '#ffffff',
              border: 'none',
              padding: '8px 16px',
              borderRadius: 6,
              fontWeight: 600,
              fontSize: '.85rem',
              cursor: (submitting || state.status !== 'ACTIVE' || state.is_locked) ? 'not-allowed' : 'pointer',
              opacity: (submitting || state.status !== 'ACTIVE' || state.is_locked) ? 0.65 : 1,
              boxShadow: '0 2px 4px rgba(5, 150, 105, 0.25)'
            }}
          >
            <Send size={14} /> Submit Exam
          </button>
        </div>
      </header>

      {/* Main Body: Optional Messages Drawer + Question Box + Right Question Palette */}
      <div className="mcq-body" style={{ display: 'flex', flex: 1, overflow: 'hidden', minWidth: 0 }}>
        {showMessages && (
          <aside className="mcq-messages" style={{
            width: 320,
            flexShrink: 0,
            borderRight: `1px solid ${mcqColors.border}`,
            background: mcqColors.panel,
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden',
          }}>
            <div style={{
              padding: '10px 14px',
              borderBottom: `1px solid ${mcqColors.border}`,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              fontWeight: 700,
              fontSize: '.85rem',
              color: mcqColors.text,
            }}>
              <span>Invigilator Messages ({messages.length})</span>
              <button
                type="button"
                className="stu-btn stu-btn-ghost sm"
                onClick={() => setShowMessages(false)}
                title="Close messages panel"
                style={{ padding: '2px 6px' }}
              >
                <X size={14} />
              </button>
            </div>
            <div style={{ flex: 1, overflowY: 'auto' }}>
              <MessagesPanel messages={messages} />
            </div>
          </aside>
        )}
        {/* Left Side: Question Area */}
        <main className="mcq-main" style={{ flex: 1, display: 'flex', flexDirection: 'column', padding: '24px 32px', overflowY: 'auto', minWidth: 0 }}>
          {currentQ ? (
            <div style={{ maxWidth: 840, width: '100%', margin: '0 auto', display: 'flex', flexDirection: 'column', flex: 1 }}>
              {/* Section Navigation Tabs */}
              {sectionsList.length > 0 && (
                <div style={{ display: 'flex', gap: 8, marginBottom: 14, overflowX: 'auto', paddingBottom: 4 }}>
                  {sectionsList.map((sec) => {
                    const isSecActive = (currentQ?.section || currentQ?.section_name || 'Section A') === sec.name;
                    const secQs = questions.filter(q => (q.section || q.section_name || 'Section A') === sec.name);
                    const ansCount = secQs.filter((q) => getSelectedList(responses[q.id]).length > 0).length;
                    return (
                      <button
                        key={sec.name}
                        onClick={() => goToQuestion(sec.startIndex)}
                        style={{
                          padding: '7px 12px',
                          borderRadius: 6,
                          border: isSecActive ? `2px solid ${mcqColors.accent}` : `1px solid ${mcqColors.border}`,
                          background: isSecActive ? (isDark ? 'rgba(59, 130, 246, 0.18)' : '#eff6ff') : (isDark ? '#16151b' : '#ffffff'),
                          color: isSecActive ? (isDark ? '#60a5fa' : '#2563eb') : mcqColors.text,
                          fontWeight: isSecActive ? 700 : 500,
                          fontSize: '.82rem',
                          cursor: 'pointer',
                          display: 'flex',
                          alignItems: 'center',
                          gap: 8,
                          whiteSpace: 'nowrap'
                        }}
                      >
                        <Layers size={13} />
                        <span>{sec.name}</span>
                        <span style={{ fontSize: '.74rem', opacity: 0.85, background: isDark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.06)', padding: '1px 6px', borderRadius: 4 }}>
                          {ansCount}/{sec.count} {sec.max_attempt ? `(Any ${sec.max_attempt})` : ''}
                        </span>
                      </button>
                    );
                  })}
                </div>
              )}

              {/* Question Header Meta */}
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14, borderBottom: `1px solid ${mcqColors.border}`, paddingBottom: 10, flexWrap: 'wrap', gap: 8 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <span style={{ fontSize: '1.1rem', fontWeight: 700, color: mcqColors.accent }}>
                    Question {currentIdx + 1}
                  </span>
                  <span style={{ fontSize: '.8rem', color: mcqColors.muted }}>of {totalCount}</span>
                  <span style={{ fontSize: '.75rem', fontWeight: 600, background: isDark ? '#232541' : '#e2e8f0', color: mcqColors.text, padding: '2px 8px', borderRadius: 4 }}>
                    {currentQ.section || 'Section A'}
                  </span>
                  {currentQ.max_attempt && (
                    <span style={{ fontSize: '.75rem', color: '#059669', background: 'rgba(16, 185, 129, 0.1)', padding: '2px 8px', borderRadius: 4, fontWeight: 600 }}>
                      Attempt any {currentQ.max_attempt} in this section
                    </span>
                  )}
                  {currentQ.choice_group && (
                    <span style={{ fontSize: '.75rem', color: '#db2777', background: 'rgba(219, 39, 119, 0.1)', padding: '2px 8px', borderRadius: 4, fontWeight: 600 }}>
                      OR Group: {currentQ.choice_group}
                    </span>
                  )}
                  {currentQ.multiple_choice ? (
                    <span style={{ fontSize: '.75rem', color: '#0284c7', background: 'rgba(2, 132, 199, 0.1)', border: '1px solid rgba(2, 132, 199, 0.3)', padding: '2px 8px', borderRadius: 4, fontWeight: 700 }}>
                      ☑ Multiple Choice (Select all that apply)
                    </span>
                  ) : (
                    <span style={{ fontSize: '.75rem', color: '#64748b', background: isDark ? 'rgba(255, 255, 255, 0.05)' : '#f1f5f9', padding: '2px 8px', borderRadius: 4, fontWeight: 500 }}>
                      ◉ Single Choice
                    </span>
                  )}
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                  {savedToast && (
                    <span style={{ fontSize: '.75rem', color: '#10b981', display: 'flex', alignItems: 'center', gap: 4, fontWeight: 600, background: 'rgba(16, 185, 129, 0.1)', padding: '2px 8px', borderRadius: 4 }}>
                      <Check size={12} /> Auto-Saved
                    </span>
                  )}
                  <span style={{ fontSize: '.8rem', color: '#10b981', fontWeight: 600 }}>
                    +{currentQ.points || 1} Mark{(currentQ.points || 1) > 1 ? 's' : ''}
                  </span>
                  {paper?.negative_marking && (
                    <span style={{ fontSize: '.8rem', color: '#f87171', fontWeight: 600 }}>
                      -{currentQ.negative_points || (Number(currentQ.points || 1) * Number(paper.negative_factor || 0.25))} Mark
                    </span>
                  )}
                  {currentResp.marked_review && (
                    <span style={{ background: '#8b5cf6', color: '#fff', fontSize: '.72rem', padding: '2px 8px', borderRadius: 10, fontWeight: 600 }}>
                      Marked for Review
                    </span>
                  )}
                </div>
              </div>

              {/* Question Text */}
              <div style={{ fontSize: '1.05rem', lineHeight: 1.6, fontWeight: 500, marginBottom: 16, color: mcqColors.text }}>
                {currentQ.question}
              </div>

              {/* Optional Code Snippet */}
              {currentQ.code_snippet && (
                <div style={{
                  background: mcqColors.codeBg,
                  border: `1px solid ${mcqColors.codeBorder}`,
                  borderRadius: 6,
                  padding: 14,
                  marginBottom: 20,
                  fontFamily: 'var(--font-mono, monospace)',
                  fontSize: '.88rem',
                  color: mcqColors.codeText,
                  whiteSpace: 'pre-wrap',
                  overflowX: 'auto'
                }}>
                  {currentQ.code_snippet}
                </div>
              )}

              {/* Optional Question Diagram / Image */}
              {currentQ.image_b64 && (
                <div style={{
                  marginBottom: 20,
                  padding: 12,
                  borderRadius: 8,
                  border: `1px solid ${mcqColors.codeBorder}`,
                  background: isDark ? '#0b1120' : '#f8fafc',
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  gap: 6,
                }}>
                  <img
                    src={currentQ.image_b64}
                    alt={`Question ${currentIdx + 1} diagram`}
                    onClick={() => setEnlargedDiagram(currentQ.image_b64)}
                    title="Click to zoom diagram"
                    style={{ maxWidth: '100%', maxHeight: 320, objectFit: 'contain', borderRadius: 6, cursor: 'zoom-in', background: '#ffffff' }}
                  />
                  <span style={{ fontSize: '.72rem', opacity: 0.72, color: mcqColors.text }}>Click diagram to zoom</span>
                </div>
              )}

              {/* Options List */}
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10, marginBottom: 28 }}>
                {(currentQ.options || []).map((opt, optIdx) => {
                  const displayLetter = String.fromCharCode(65 + optIdx);
                  const optId = String(opt.id ?? displayLetter).trim().toUpperCase();
                  const curSelectedList = getSelectedList(currentResp);
                  const isSelected = curSelectedList.includes(optId);
                  const isMulti = !!currentQ.multiple_choice;
                  return (
                    <div
                      key={opt.id || optIdx}
                      role={isMulti ? 'checkbox' : 'radio'}
                      aria-checked={isSelected}
                      tabIndex={0}
                      onClick={() => handleSelectOption(optId)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          handleSelectOption(optId);
                        }
                      }}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: 14,
                        padding: '12px 18px',
                        borderRadius: 8,
                        background: isSelected ? mcqColors.optSelectedBg : mcqColors.optBg,
                        border: isSelected ? `2px solid ${mcqColors.optSelectedBorder}` : `1px solid ${mcqColors.optBorder}`,
                        cursor: 'pointer',
                        transition: 'all 0.15s ease'
                      }}
                    >
                      <div style={{
                        width: 28,
                        height: 28,
                        borderRadius: isMulti ? 6 : '50%',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                        fontWeight: 700,
                        fontSize: '.85rem',
                        background: isSelected ? mcqColors.optSelectedBorder : mcqColors.optLetterBg,
                        color: isSelected ? (isDark ? '#131421' : '#ffffff') : mcqColors.optLetterColor
                      }}>
                        {displayLetter}
                      </div>
                      <div style={{ flex: 1, fontSize: '.95rem', color: isSelected ? mcqColors.optSelectedText : mcqColors.text, fontWeight: isSelected ? 600 : 400 }}>
                        {opt.text}
                      </div>
                      {isSelected && <CheckCircle2 size={18} color={mcqColors.optSelectedBorder} />}
                    </div>
                  );
                })}
              </div>

              {/* Question Bottom Action Bar */}
              <div className="mcq-actions" style={{
                marginTop: 'auto',
                paddingTop: 16,
                borderTop: `1px solid ${mcqColors.border}`,
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center'
              }}>
                <div style={{ display: 'flex', gap: 10 }}>
                  <button
                    onClick={handleToggleReview}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 6,
                      background: currentResp.marked_review ? '#8b5cf6' : (isDark ? '#232541' : '#f1f5f9'),
                      color: currentResp.marked_review ? '#ffffff' : (isDark ? '#e2e8f0' : '#334155'),
                      border: isDark ? 'none' : '1px solid #cbd5e1',
                      padding: '8px 14px',
                      borderRadius: 6,
                      fontSize: '.82rem',
                      fontWeight: 600,
                      cursor: 'pointer'
                    }}
                  >
                    <Bookmark size={14} />
                    {currentResp.marked_review ? 'Unmark Review' : 'Mark for Review'}
                  </button>
                  {getSelectedList(currentResp).length > 0 && (
                    <button
                      onClick={handleClearResponse}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: 6,
                        background: 'transparent',
                        color: mcqColors.muted,
                        border: `1px solid ${mcqColors.border}`,
                        padding: '8px 14px',
                        borderRadius: 6,
                        fontSize: '.82rem',
                        cursor: 'pointer'
                      }}
                    >
                      <RotateCcw size={13} /> Clear Choice
                    </button>
                  )}
                </div>

                <div style={{ display: 'flex', gap: 10 }}>
                  <button
                    onClick={() => goToQuestion(currentIdx - 1)}
                    disabled={currentIdx === 0}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 6,
                      background: isDark ? '#1b1c31' : '#ffffff',
                      color: currentIdx === 0 ? mcqColors.muted : mcqColors.text,
                      border: `1px solid ${mcqColors.border}`,
                      padding: '8px 16px',
                      borderRadius: 6,
                      fontSize: '.85rem',
                      fontWeight: 600,
                      cursor: currentIdx === 0 ? 'not-allowed' : 'pointer'
                    }}
                  >
                    <ArrowLeft size={14} /> Previous
                  </button>
                  <button
                    onClick={() => goToQuestion(currentIdx + 1)}
                    disabled={currentIdx === totalCount - 1}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 6,
                      background: '#2563eb',
                      color: '#ffffff',
                      border: 'none',
                      padding: '8px 18px',
                      borderRadius: 6,
                      fontSize: '.85rem',
                      fontWeight: 600,
                      cursor: currentIdx === totalCount - 1 ? 'not-allowed' : 'pointer'
                    }}
                  >
                    Next <ArrowRight size={14} />
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <div style={{ textAlign: 'center', margin: 'auto' }}>No question available.</div>
          )}
        </main>

        {/* Right Side: TCS iON Style Question Palette */}
        <aside className="mcq-palette" style={{
          width: 320,
          background: mcqColors.paletteBg,
          borderLeft: `1px solid ${mcqColors.border}`,
          display: 'flex',
          flexDirection: 'column',
          padding: 18,
          flexShrink: 0,
          overflowY: 'auto'
        }}>
          <div style={{ fontWeight: 700, fontSize: '.9rem', marginBottom: 10, color: mcqColors.text }}>
            Question Palette
          </div>

          {/* Quick Filter Pills */}
          <div style={{ display: 'flex', gap: 4, marginBottom: 12, overflowX: 'auto', paddingBottom: 2 }}>
            {[
              ['all', `All (${totalCount})`],
              ['answered', `Answered (${answeredCount})`],
              ['not_answered', `Unanswered (${notAnsweredCount})`],
              ['review', `Review (${markedCount})`],
            ].map(([k, label]) => (
              <button
                key={k}
                onClick={() => setPaletteFilter(k)}
                style={{
                  padding: '3px 8px',
                  borderRadius: 4,
                  fontSize: '.72rem',
                  fontWeight: 600,
                  cursor: 'pointer',
                  border: paletteFilter === k ? `1px solid ${mcqColors.accent}` : `1px solid ${mcqColors.border}`,
                  background: paletteFilter === k ? (isDark ? 'rgba(59, 130, 246, 0.25)' : '#eff6ff') : 'transparent',
                  color: paletteFilter === k ? (isDark ? '#60a5fa' : '#2563eb') : mcqColors.muted,
                  whiteSpace: 'nowrap'
                }}
              >
                {label}
              </button>
            ))}
          </div>

          {/* Palette Color Legend */}
          <div style={{
            display: 'grid',
            gridTemplateColumns: '1fr 1fr',
            gap: 6,
            marginBottom: 14,
            background: mcqColors.paletteLegendBg,
            border: `1px solid ${mcqColors.border}`,
            padding: 8,
            borderRadius: 6,
            fontSize: '.72rem',
            color: mcqColors.muted
          }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <span style={{ width: 10, height: 10, borderRadius: 2, background: '#10b981' }} />
              <span>Answered ({answeredOnlyCount})</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <span style={{ width: 10, height: 10, borderRadius: 2, background: '#ef4444' }} />
              <span>Not Answered ({notAnsweredCount})</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <span style={{ width: 10, height: 10, borderRadius: 2, background: '#8b5cf6' }} />
              <span>Review Only ({reviewOnlyCount})</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <span style={{ position: 'relative', width: 10, height: 10, borderRadius: 2, background: '#8b5cf6' }}>
                <span style={{ position: 'absolute', top: -1, right: -1, width: 4, height: 4, borderRadius: '50%', background: '#10b981' }} />
              </span>
              <span>Answered & Rev ({answeredAndReviewCount})</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, gridColumn: 'span 2' }}>
              <span style={{ width: 10, height: 10, borderRadius: 2, background: isDark ? '#334155' : '#cbd5e1' }} />
              <span>Not Visited ({notVisitedCount})</span>
            </div>
          </div>

          {/* Palette Grid */}
          <div style={{
            flex: 1,
            overflowY: 'auto',
            display: 'grid',
            gridTemplateColumns: 'repeat(5, 1fr)',
            gap: 8,
            alignContent: 'start',
            paddingRight: 4
          }}>
            {questions.map((q, idx) => {
              const r = responses[q.id];
              const isSelected = getSelectedList(r).length > 0;
              const isMarked = !!r?.marked_review;
              const isCurr = idx === currentIdx;
              const hasVisited = visited.has(idx);

              // Filter logic
              if (paletteFilter === 'answered' && !isSelected) return null;
              if (paletteFilter === 'not_answered' && (isSelected || isMarked || !hasVisited)) return null;
              if (paletteFilter === 'review' && !isMarked) return null;

              let bg = isDark ? '#232541' : '#e2e8f0'; // default not visited
              let color = isDark ? '#cbd5e1' : '#475569';
              if (isMarked) {
                bg = '#8b5cf6';
                color = '#ffffff';
              } else if (isSelected) {
                bg = '#10b981';
                color = '#ffffff';
              } else if (hasVisited) {
                bg = '#ef4444';
                color = '#ffffff';
              }

              return (
                <button
                  key={q.id || idx}
                  onClick={() => goToQuestion(idx)}
                  style={{
                    position: 'relative',
                    height: 38,
                    borderRadius: 6,
                    border: isCurr ? `2px solid ${mcqColors.accent}` : 'none',
                    background: bg,
                    color: color,
                    fontWeight: 700,
                    fontSize: '.85rem',
                    cursor: 'pointer',
                    boxShadow: isCurr ? `0 0 8px ${isDark ? 'rgba(0, 232, 198, 0.4)' : 'rgba(37, 99, 235, 0.4)'}` : 'none',
                    transition: 'all 0.15s ease'
                  }}
                  title={`Question ${idx + 1}`}
                >
                  {idx + 1}
                  {isSelected && isMarked && (
                    <span
                      title="Answered & Marked for Review"
                      style={{
                        position: 'absolute',
                        top: 2,
                        right: 2,
                        width: 7,
                        height: 7,
                        borderRadius: '50%',
                        background: '#10b981',
                        border: '1px solid #ffffff'
                      }}
                    />
                  )}
                </button>
              );
            })}
            {paletteFilter !== 'all' && questions.every((q, idx) => {
              const r = responses[q.id];
              const isSelected = getSelectedList(r).length > 0;
              const isMarked = !!r?.marked_review;
              const hasVisited = visited.has(idx);
              if (paletteFilter === 'answered') return !isSelected;
              if (paletteFilter === 'not_answered') return isSelected || isMarked || !hasVisited;
              if (paletteFilter === 'review') return !isMarked;
              return false;
            }) && (
              <div style={{ gridColumn: '1 / -1', textAlign: 'center', padding: '18px 8px', fontSize: '.8rem', color: mcqColors.muted }}>
                No questions match the selected filter.
              </div>
            )}
          </div>

          {/* Bottom Summary Action */}
          <div style={{ marginTop: 16, borderTop: `1px solid ${mcqColors.border}`, paddingTop: 14 }}>
            <button
              disabled={submitting || state.status !== 'ACTIVE' || state.is_locked}
              onClick={() => {
                setSubmitError('');
                setFinishPw('');
                setSubmitAck(false);
                setShowSubmitModal(true);
              }}
              style={{
                width: '100%',
                padding: '10px 0',
                background: '#059669',
                color: '#fff',
                border: 'none',
                borderRadius: 6,
                fontWeight: 700,
                fontSize: '.9rem',
                cursor: (submitting || state.status !== 'ACTIVE' || state.is_locked) ? 'not-allowed' : 'pointer',
                opacity: (submitting || state.status !== 'ACTIVE' || state.is_locked) ? 0.65 : 1,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                gap: 8,
                boxShadow: '0 2px 4px rgba(5, 150, 105, 0.25)'
              }}
            >
              <Send size={15} /> Final Submission
            </button>
          </div>
        </aside>
      </div>

      {/* Confirmation & Finish Password Modal */}
      {showSubmitModal && !state.is_locked && (
        <div
          role="dialog"
          aria-modal="true"
          {...backdropDismissHandlers(() => setShowSubmitModal(false), submitting)}
          style={{
            position: 'fixed',
            top: 0, left: 0, right: 0, bottom: 0,
            background: 'rgba(15, 23, 42, 0.72)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 8500
          }}
        >
          <div style={{
            background: mcqColors.modalBg,
            border: `1px solid ${mcqColors.modalBorder}`,
            borderRadius: 12,
            width: '90%',
            maxWidth: 480,
            padding: 24,
            boxShadow: '0 20px 25px -5px rgba(0, 0, 0, 0.25)',
            color: mcqColors.text
          }}>
            <h3 style={{ margin: '0 0 10px', fontSize: '1.25rem', color: mcqColors.text, display: 'flex', alignItems: 'center', gap: 8 }}>
              <Send size={20} color="#059669" /> Confirm Final Submission
            </h3>
            <p style={{ fontSize: '.88rem', color: mcqColors.muted, margin: '0 0 16px', lineHeight: 1.5 }}>
              Are you sure you want to end your examination? Once submitted, your answers cannot be altered.
            </p>

            {/* Candidate attempt breakdown */}
            <div style={{
              background: mcqColors.modalCardBg,
              border: `1px solid ${mcqColors.border}`,
              borderRadius: 8,
              padding: 14,
              marginBottom: 16,
              display: 'grid',
              gridTemplateColumns: '1fr 1fr',
              gap: 10,
              fontSize: '.85rem',
              color: mcqColors.text
            }}>
              <div>Total Questions: <b>{totalCount}</b></div>
              <div>Answered: <b style={{ color: '#059669' }}>{answeredCount}</b></div>
              <div>Unattempted: <b style={{ color: '#dc2626' }}>{totalCount - answeredCount}</b></div>
              <div>Marked Review: <b style={{ color: '#8b5cf6' }}>{markedCount}</b></div>
            </div>

            {/* Section Breakdown in Submit Modal */}
            {sectionsList.length > 0 && (
              <div style={{ marginBottom: 16, background: mcqColors.modalCardBg, border: `1px solid ${mcqColors.border}`, borderRadius: 8, padding: 12 }}>
                <div style={{ fontSize: '.75rem', fontWeight: 700, color: mcqColors.muted, marginBottom: 8, textTransform: 'uppercase', letterSpacing: 0.5 }}>
                  Section-wise Breakdown
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  {sectionsList.map((sec) => {
                    const secQs = questions.filter(q => (q.section || q.section_name || 'Section A') === sec.name);
                    const ansCount = secQs.filter((q) => getSelectedList(responses[q.id]).length > 0).length;
                    return (
                      <div key={sec.name} style={{ display: 'flex', justifyContent: 'space-between', fontSize: '.82rem' }}>
                        <span><b>{sec.name}</b> {sec.max_attempt ? `(Attempt max ${sec.max_attempt})` : '(All compulsory)'}</span>
                        <span style={{ fontWeight: 600, color: ansCount >= (sec.max_attempt || sec.count) ? '#10b981' : '#f59e0b' }}>
                          {ansCount} of {sec.count} answered
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {submitError && (
              <div style={{ background: 'rgba(239, 68, 68, 0.12)', border: '1px solid #ef4444', color: '#dc2626', padding: '8px 12px', borderRadius: 6, fontSize: '.85rem', marginBottom: 14 }}>
                {submitError}
              </div>
            )}

            <form onSubmit={handleSubmitConfirm}>
              <div style={{ marginBottom: 18 }}>
                <label style={{ display: 'block', fontSize: '.82rem', fontWeight: 600, color: mcqColors.muted, marginBottom: 6 }}>
                  Invigilator Finish Password (if required):
                </label>
                <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
                  <input
                    type={showFinishPw ? 'text' : 'password'}
                    placeholder="Enter finish password if given by proctor"
                    value={finishPw}
                    onChange={(e) => setFinishPw(e.target.value)}
                    style={{
                      width: '100%',
                      padding: '8px 36px 8px 12px',
                      borderRadius: 6,
                      background: mcqColors.inputBg,
                      border: `1px solid ${mcqColors.inputBorder}`,
                      color: mcqColors.inputText,
                      fontFamily: 'monospace',
                      boxSizing: 'border-box'
                    }}
                  />
                  <button
                    type="button"
                    onClick={() => setShowFinishPw((v) => !v)}
                    aria-label={showFinishPw ? 'Hide password' : 'Show password'}
                    title={showFinishPw ? 'Hide password' : 'Show password'}
                    style={{
                      position: 'absolute',
                      right: '12px',
                      top: '50%',
                      transform: 'translateY(-50%)',
                      background: 'none',
                      border: 'none',
                      cursor: 'pointer',
                      color: mcqColors.muted,
                      display: 'inline-flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      padding: '4px'
                    }}
                  >
                    {showFinishPw ? <EyeOff size={16} /> : <Eye size={16} />}
                  </button>
                </div>
              </div>

              <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: '.82rem', color: mcqColors.text, marginBottom: 16, cursor: 'pointer' }}>
                <input type="checkbox" checked={submitAck} onChange={(e) => setSubmitAck(e.target.checked)} />
                <span>I confirm I have reviewed my responses and wish to finalize submission.</span>
              </label>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => setShowSubmitModal(false)}
                  style={{
                    padding: '8px 16px',
                    borderRadius: 6,
                    background: 'transparent',
                    border: `1px solid ${mcqColors.border}`,
                    color: mcqColors.muted,
                    cursor: 'pointer'
                  }}
                >
                  Return to Exam
                </button>
                <button
                  type="submit"
                  disabled={submitting}
                  style={{
                    padding: '8px 18px',
                    borderRadius: 6,
                    background: '#059669',
                    border: 'none',
                    color: '#ffffff',
                    fontWeight: 600,
                    cursor: 'pointer'
                  }}
                >
                  {submitting ? 'Sealing…' : 'Yes, Submit Now'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}


      {mcqAlert && (
        <div
          role="alert"
          style={{
            position: 'fixed',
            bottom: 20,
            right: 24,
            maxWidth: 'calc(100vw - 48px)',
            zIndex: 8800,
            padding: '10px 14px',
            borderRadius: 8,
            background: mcqAlert.kind === 'error' ? '#991b1b' : '#92400e',
            color: '#fff',
            fontSize: '.84rem',
            fontWeight: 600,
            boxShadow: '0 8px 24px rgba(0,0,0,0.35)',
          }}
        >
          {mcqAlert.text}
        </div>
      )}

      {/* Lockdown overlay for security events & tab switches */}
      <LockdownOverlay
        state={state}
        isFullscreen={isFullscreen}
        connected={connected}
        disconnectedSecs={disconnectedSecs}
        agentOnline={agentOnline}
        timeOver={timeOver}
        onReenterFullscreen={reenterFs}
        onResumeViva={() => setVivaResumeOpen(true)}
        onUnlocked={(_cand) => setState((s) => ({ ...s, is_locked: false, lock_reason: '', violation_points: 0 }))}
      />
      {!state.is_locked && state.is_paused && vivaResumeOpen && (
        <AssistantModal
          action="RESUME"
          onConfirm={async (pw) => {
            const st = await studentApi.viva('RESUME', pw);
            setState((prev) => (st ? { ...st, timing: st.timing ? { ...st.timing, localAnchor: Date.now() } : prev?.timing } : st));
            setVivaResumeOpen(false);
          }}
          onClose={() => setVivaResumeOpen(false)}
        />
      )}
      {!state.is_locked && enlargedDiagram && (
        <div
          role="dialog"
          aria-modal="true"
          onClick={() => setEnlargedDiagram('')}
          style={{
            position: 'fixed',
            inset: 0,
            zIndex: 9700,
            background: 'rgba(2, 6, 23, 0.86)',
            backdropFilter: 'blur(8px)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: 24,
            cursor: 'zoom-out',
          }}
        >
          <img
            src={enlargedDiagram}
            alt="Enlarged question diagram"
            style={{ maxWidth: '92vw', maxHeight: '88vh', objectFit: 'contain', borderRadius: 10, background: '#fff', boxShadow: '0 24px 64px rgba(0,0,0,0.6)' }}
          />
        </div>
      )}
      <TimeWarningModal
        open={Boolean(timeWarnModal)}
        minutes={timeWarnModal || 0}
        getRemainingSecs={getMcqRemainingSecs}
        isPaused={Boolean(state.is_paused)}
        timeOver={timeOver}
        isLocked={Boolean(state.is_locked)}
        onDismiss={() => setTimeWarnModal(null)}
      />
      {!state.is_locked && showAnomaliesModal && (
        <AnomalyListModal
          variant="hover-overlay"
          theme={theme}
          open={showAnomaliesModal}
          onMouseEnter={openAnomalyOverlay}
          onMouseLeave={scheduleCloseAnomalyOverlay}
          onClose={() => setShowAnomaliesModal(false)}
          anomalies={anomalyHistory}
          violationPoints={state.violation_points ?? 0}
          maxViolations={state.max_violations ?? state.slot?.max_violations ?? 10}
          loading={anomaliesLoading}
        />
      )}
    </div>
  );
}
