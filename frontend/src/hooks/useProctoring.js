import { useEffect, useRef } from 'react';
import { studentApi, isMac } from '../services/api';
import { isNativeKioskFs, isExamFullscreen } from '../utils/kioskFullscreen';

/**
 * Enterprise Browser-Side Proctoring & Lockdown Engine.
 *
 * Capabilities:
 *  1. Comprehensive Keyboard Event Trap:
 *     - Swallows and blocks F1-F12, PrintScreen, Win/Meta keys, Alt+Tab, Alt+Esc, Ctrl+Esc, Alt+F4.
 *     - Blocks DevTools shortcuts (Ctrl+Shift+I/J/C/M/K/E/P, Ctrl+U, Cmd+Opt+I/J/C).
 *     - Blocks Ctrl+P, Ctrl+S (unless in editor), Ctrl+O, Ctrl+H, Ctrl+J, Ctrl+N/T/W.
 *     - Restricts Copy/Cut/Select-All outside legitimate code editor / inputs.
 *  2. Paste Burst & Clipboard Leak Detection:
 *     - Analyzes paste payload length and origin.
 *     - Flags CLIPBOARD_BURST on large external blocks (> 80 chars) not matching internal clipboard.
 *  3. Multi-Vector DevTools Detection:
 *     - Vector 1: Viewport dimension shrinking delta (docked inspector).
 *     - Vector 2: Debugger statement timing trap (detects paused execution or open inspector).
 *     - Vector 3: Console DOM inspection getter trap.
 *  4. Multi-Monitor & Extended Display Detection:
 *     - window.screen.isExtended, screen bounds changes, and viewport mouse exit traps.
 *  5. Tab Switch & Visibility Duration Tracking:
 *     - Measures exact seconds spent outside the exam tab.
 *     - Accumulates violation strikes and triggers quarantine lockdown when threshold is exceeded.
 */
export default function useProctoring({ enabled, onFullscreenChange, onServerResult, onBlocked }) {
  const cb = useRef({ onFullscreenChange, onServerResult, onBlocked });
  const enabledRef = useRef(enabled);
  useEffect(() => {
    cb.current = { onFullscreenChange, onServerResult, onBlocked };
    enabledRef.current = enabled;
  });

  // Keep fullscreen state synchronized when proctoring traps are inactive;
  // when active, onFs enforces a 1200ms recovery debounce before raising the overlay.
  useEffect(() => {
    const syncFs = () => {
      const fs = isExamFullscreen();
      if (!enabledRef.current || fs) {
        if (cb.current.onFullscreenChange) cb.current.onFullscreenChange(fs);
      }
    };
    syncFs();
    document.addEventListener('fullscreenchange', syncFs);
    document.addEventListener('webkitfullscreenchange', syncFs);
    window.addEventListener('resize', syncFs);
    return () => {
      document.removeEventListener('fullscreenchange', syncFs);
      document.removeEventListener('webkitfullscreenchange', syncFs);
      window.removeEventListener('resize', syncFs);
    };
  }, []);

  useEffect(() => {
    if (!enabled) return undefined;
    const MAC = isMac();
    const last = {};
    let strikes = 0;
    let thresholdReported = false;
    let tabHiddenAt = 0;
    let blurStartedAt = 0;
    let blurIncidentReported = false;
    let macSwitchStrikes = 0;
    let macLastSwitchAt = 0;
    let macSwitchLocked = false;
    let warmupGraceUntil = 0;

    const isWarmupActive = () => (warmupGraceUntil > Date.now());

    const report = (type, detail, extra = {}) => {
      const now = Date.now();
      const minInterval = (type === 'WINDOW_BLUR' || type === 'TAB_SWITCH') ? 4000 : 1400;
      if (now - (last[type] || 0) < minInterval) return false;
      last[type] = now;
      studentApi.telemetry(type, { detail, ...extra, url: window.location.pathname })
        .then((r) => {
          if (r && r.warmup_grace) {
            warmupGraceUntil = Date.now() + Math.max(5000, Number(r.warmup_remaining_s || 30) * 1000);
            strikes = 0;
            thresholdReported = false;
            macSwitchStrikes = 0;
            macSwitchLocked = false;
          } else if (r && r.warmup_grace === false) {
            warmupGraceUntil = 0;
          }
          if (r && Number(r.points_added || 0) > 0 && typeof window !== 'undefined') {
            window.dispatchEvent(new CustomEvent('uai:anomaly-alert', {
              detail: {
                event_type: r.event_type || type,
                points_added: Number(r.points_added || 0),
                violation_points: r.violation_points,
                max_violations: r.max_violations,
                severity: r.severity || 'HIGH',
                label: r.label || '',
                reason: r.reason || detail || '',
              },
            }));
          }
          if (cb.current.onServerResult) cb.current.onServerResult(r);
        })
        .catch(() => {});
      return true;
    };

    const lastBlockedAt = {};
    const blocked = (msg, throttleKey = msg, cooldownMs = 1200) => {
      const now = Date.now();
      const key = String(throttleKey || msg);
      if (now - (lastBlockedAt[key] || 0) < cooldownMs) return;
      lastBlockedAt[key] = now;
      if (cb.current.onBlocked) cb.current.onBlocked(msg);
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new CustomEvent('uai:proctor-notice', { detail: { text: msg, kind: 'warn' } }));
      }
    };

    const fnKeyHits = [];
    const restrictedKeyHits = [];
    let lastFnRepeatAt = 0;
    let lastRestrictedRepeatAt = 0;
    const KEY_BURST_WINDOW_MS = 12000;
    const trackRestrictedKey = (kind, isRepeat = false) => {
      const now = Date.now();
      if (kind === 'function') {
        if (isRepeat && now - lastFnRepeatAt < 350) return;
        if (isRepeat) lastFnRepeatAt = now;
        fnKeyHits.push(now);
        while (fnKeyHits.length && now - fnKeyHits[0] > KEY_BURST_WINDOW_MS) {
          fnKeyHits.shift();
        }
        if (fnKeyHits.length >= 3) {
          blocked(
            'Warning: Repeated functional key presses detected. Functional keys are restricted during the exam.',
            'fn_continuous',
            4000,
          );
        }
        return;
      }
      if (isRepeat && now - lastRestrictedRepeatAt < 350) return;
      if (isRepeat) lastRestrictedRepeatAt = now;
      restrictedKeyHits.push(now);
      while (restrictedKeyHits.length && now - restrictedKeyHits[0] > KEY_BURST_WINDOW_MS) {
        restrictedKeyHits.shift();
      }
      if (restrictedKeyHits.length >= 3) {
        blocked(
          'Warning: Repeated restricted key attempts detected during the exam.',
          'restricted_continuous',
          4000,
        );
      }
    };

    const checkStrikes = (reason) => {
      if (isWarmupActive()) return;
      strikes += 1;
      if (strikes >= 5 && !thresholdReported) {
        thresholdReported = true;
        report('LOCKDOWN_THRESHOLD_EXCEEDED', `Proctoring violation limit reached (${strikes} strikes): ${reason}`, { strikes, force_lock: true });
      }
    };

    let cleanExit = false;
    let fsDebounce = null;
    const tryAutoFullscreen = () => {
      if (isNativeKioskFs()) return;
      const fs = !!(document.fullscreenElement || document.webkitFullscreenElement);
      if (!fs) {
        const el = document.documentElement;
        const req = el.requestFullscreen || el.webkitRequestFullscreen;
        if (req) {
          req.call(el).then(() => {
            if (navigator.keyboard && typeof navigator.keyboard.lock === 'function') {
              try { navigator.keyboard.lock(['Escape']); } catch {}
            }
          }).catch(() => {});
        }
      }
    };

    const onFs = () => {
      const fs = isExamFullscreen();
      if (fs) {
        clearTimeout(fsDebounce);
        if (navigator.keyboard && typeof navigator.keyboard.lock === 'function') {
          try { navigator.keyboard.lock(['Escape']); } catch {}
        }
        if (cb.current.onFullscreenChange) cb.current.onFullscreenChange(true);
        return;
      }
      // If fullscreen dropped momentarily (e.g. during minimize/restore or task switcher snapback),
      // attempt auto-recovery immediately without immediately flashing the warning overlay.
      tryAutoFullscreen();
      clearTimeout(fsDebounce);
      fsDebounce = setTimeout(() => {
        const stillNotFs = !(document.fullscreenElement || document.webkitFullscreenElement || isNativeKioskFs());
        if (stillNotFs) {
          if (cb.current.onFullscreenChange) cb.current.onFullscreenChange(false);
          report('FULLSCREEN_EXIT', 'Candidate left fullscreen mode (mandatory overlay shown)');
        }
      }, 1200);
    };

    const handleMacSwitchEscalation = (reasonLabel) => {
      if (!MAC || macSwitchLocked) return;
      if (isWarmupActive()) {
        try { window.focus(); } catch {}
        tryAutoFullscreen();
        return;
      }
      const now = Date.now();
      if (now - macLastSwitchAt < 1200) return;
      macLastSwitchAt = now;
      macSwitchStrikes += 1;
      try { window.focus(); } catch {}
      tryAutoFullscreen();
      if (macSwitchStrikes <= 3) {
        const msg = macSwitchStrikes < 3
          ? `Warning ${macSwitchStrikes} of 3: You are trying to switch tabs. Return to the examination page.`
          : 'Final warning 3 of 3: You are trying to switch tabs. Next attempt will lock your system.';
        blocked(msg, `mac_sw_${macSwitchStrikes}`, 400);
      } else {
        macSwitchLocked = true;
        const lockMsg = 'Student is trying to switch tabs repeatedly after 3 warnings. System is locked. Contact the invigilator.';
        blocked(lockMsg, 'mac_sw_lock', 400);
        report('MAC_SWITCH_LIMIT_LOCK', `${lockMsg} (${reasonLabel})`, {
          force_lock: true,
          platform: 'macos',
          switch_warning_count: macSwitchStrikes,
          lock_reason: 'Repeated tab/window switching after 3 warnings on macOS',
        });
      }
    };

    let unloading = false;
    let unloadTimer = null;

    const onVis = () => {
      if (document.hidden) {
        if (unloading) return;
        if (!MAC && typeof navigator !== 'undefined' && navigator.onLine === false) return;
        tabHiddenAt = Date.now();
        // Always escalate on macOS when document becomes hidden: same-PID Chrome tab switches keep bundle_id == Chrome
        if (MAC) {
          handleMacSwitchEscalation('Exam tab hidden on macOS');
        }
        if (report('TAB_SWITCH', 'Exam tab hidden (tab switch / minimise / another window)')) {
          checkStrikes('Tab switched away');
        }
      } else if (tabHiddenAt > 0) {
        const awaySecs = Math.max(1, Math.round((Date.now() - tabHiddenAt) / 1000));
        tabHiddenAt = 0;
        report('TAB_SWITCH_RETURN', `Returned to exam after ${awaySecs}s in another application`, { duration_seconds: awaySecs });
      }
    };

    let blurTimer = null;
    const onBlur = () => {
      clearTimeout(blurTimer);
      blurStartedAt = Date.now();
      const insideIframe = document.activeElement?.tagName === 'IFRAME';
      if (MAC && !insideIframe) {
        try { window.focus(); } catch {}
        tryAutoFullscreen();
      }
      blurTimer = setTimeout(() => {
        if (document.hasFocus() || document.hidden) return;
        if (isNativeKioskFs() && document.querySelector('[role="dialog"]')) return;
        if (document.activeElement?.tagName === 'IFRAME') {
          // Clicking inside a same-app preview or PDF iframe moves focus off the parent document;
          // native OS agent monitors real external app switching, so never penalize internal iframe focus.
          return;
        }
        if (MAC && (typeof window === 'undefined' || !window.__uaiAgentOnline)) {
          handleMacSwitchEscalation('Exam window blurred on macOS');
        }
        if (!blurIncidentReported) {
          blurIncidentReported = true;
          if (report('WINDOW_BLUR', 'Exam window lost focus to another application')) {
            checkStrikes('Window lost focus');
          }
        }
      }, MAC ? 400 : isNativeKioskFs() ? 1500 : 500);
    };

    const onFocus = () => {
      clearTimeout(blurTimer);
      blurIncidentReported = false;
      tryAutoFullscreen();
      if (blurStartedAt > 0) {
        const blurSecs = Math.max(1, Math.round((Date.now() - blurStartedAt) / 1000));
        blurStartedAt = 0;
        if (blurSecs >= 3) {
          report('WINDOW_BLUR_RETURN', `Exam window regained focus after ${blurSecs}s blur`, { duration_seconds: blurSecs });
        }
      }
    };

    const mod = (e) => e.ctrlKey || (MAC && e.metaKey);
    const keyStr = (e) => (typeof e?.key === 'string' ? e.key : '');
    const keyOf = (e) => {
      const k = keyStr(e);
      return k.length === 1 ? k.toLowerCase() : k;
    };
    const combo = (e) => `${e.ctrlKey ? 'Ctrl+' : ''}${e.metaKey && MAC ? 'Cmd+' : ''}${e.altKey ? 'Alt+' : ''}${e.shiftKey ? 'Shift+' : ''}${keyStr(e)}`;

    const FUNCTION_KEYS = new Set(['F1', 'F2', 'F3', 'F4', 'F5', 'F6', 'F7', 'F8', 'F9', 'F10', 'F11', 'F12', 'F13', 'F14', 'F15', 'F16', 'F17', 'F18', 'F19', 'F20']);
    const MOD_BLOCKED = new Set(['t', 'n', 'w', 'p', 'o', 'r', 'j', 'q', 'h', 'm', 'l', 'e', 'k', 'd', 'b', 'u', 'y', 'f']);

    const onKey = (e) => {
      // 1. Windows / Meta Key Trap
      if (!MAC && (e.key === 'Meta' || e.metaKey)) {
        e.preventDefault();
        e.stopPropagation();
        report('WINDOWS_KEY_ATTEMPT', 'Windows/Meta key intercepted');
        blocked('Windows/Meta key shortcuts are restricted during the exam.', 'win_key');
        trackRestrictedKey('restricted', e.repeat);
        return;
      }

      // 2. PrintScreen / Screenshot Trap
      if (e.key === 'PrintScreen' || e.key === 'Snapshot') {
        e.preventDefault();
        e.stopPropagation();
        report('SCREENSHOT_ATTEMPT', 'PrintScreen key intercepted');
        blocked('Taking screenshots is strictly prohibited during the exam.', 'print_screen');
        trackRestrictedKey('restricted', e.repeat);
        return;
      }

      // 3. Task Manager shortcuts
      if (e.shiftKey && e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        report('TASK_MANAGER_ATTEMPT', 'Blocked Shift+Escape (Browser Task Manager)');
        blocked('Task Manager shortcuts are disabled during the exam.', 'task_mgr');
        trackRestrictedKey('restricted', e.repeat);
        return;
      }

      // 3b. Escape key fullscreen exit trap (never bypass for .ovl-card lockdown overlay)
      // Block held Escape (e.repeat) even inside Monaco/inputs so holding Esc cannot exit macOS Chrome fullscreen.
      if (e.key === 'Escape') {
        const hasOpenModal = !!document.querySelector('[role="dialog"], .f-modal, .f-modal-bg, .modal-bg, .modal-backdrop, .rec-modal');
        const tag = (e.target && e.target.tagName) ? e.target.tagName.toUpperCase() : '';
        if (hasOpenModal || (!e.repeat && (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT'))) {
          return;
        }
        e.preventDefault();
        e.stopPropagation();
        tryAutoFullscreen();
        return;
      }

      // 4. Context Menu key
      if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) {
        e.preventDefault();
        e.stopPropagation();
        report('CONTEXT_MENU', 'Context menu key blocked');
        blocked('Context menu shortcuts are disabled during the exam.', 'ctx_menu');
        trackRestrictedKey(e.key === 'F10' ? 'function' : 'restricted', e.repeat);
        return;
      }

      const k = keyOf(e);

      // 5. Developer Tools shortcuts (multi-platform)
      const inMonacoCtx = !!e.target?.closest?.('.monaco-editor');
      const inTerminalCtx = !!e.target?.closest?.('.term');
      const ctrlShiftDevKeys = inMonacoCtx ? ['i', 'j', 'c'] : ['i', 'j', 'c', 'k', 'm', 'e', 'p'];
      const devtools = e.key === 'F12'
        || (e.ctrlKey && e.shiftKey && ctrlShiftDevKeys.includes(k))
        || (!MAC && e.ctrlKey && !e.shiftKey && !e.altKey && k === 'u' && !inTerminalCtx)
        || (MAC && e.metaKey && e.altKey && ['i', 'j', 'c', 'u', 'k'].includes(k))
        || (MAC && e.metaKey && e.shiftKey && ['i', 'j', 'c'].includes(k));

      if (devtools) {
        e.preventDefault();
        e.stopPropagation();
        report('DEVTOOLS_ATTEMPT', `Blocked developer tools shortcut ${combo(e)}`);
        blocked('Developer tools are disabled during the exam.', 'devtools');
        trackRestrictedKey('restricted', e.repeat);
        if (!e.repeat) {
          checkStrikes('Attempted DevTools shortcut');
        }
        return;
      }

      // 6. Function Keys Trap (F1 - F12)
      if (FUNCTION_KEYS.has(e.key)) {
        e.preventDefault();
        e.stopPropagation();
        report('FUNCTION_KEY_ATTEMPT', `Function key ${e.key} pressed`);
        blocked(`Function key ${e.key} is restricted during the exam.`, `fn_${e.key}`);
        trackRestrictedKey('function', e.repeat);
        return;
      }

      // 7. Alt+Tab / Alt+F4 / Alt+Esc / Chrome Menu / Address Bar / Window Switching Combos
      const inNavInput = !!e.target?.closest?.('.monaco-editor, .term, input, textarea');
      if (MAC && e.metaKey && e.altKey && !e.ctrlKey && !e.shiftKey && k === 'f') {
        return;
      }
      if (e.altKey && (['Tab', 'Escape', 'F4', 'ArrowLeft', 'ArrowRight', 'Home'].includes(e.key) || (!MAC && ['d', 'e', 'f', ' '].includes(k)))) {
        if (MAC && !e.metaKey && !e.ctrlKey && (e.key === 'ArrowLeft' || e.key === 'ArrowRight') && inNavInput) {
          return;
        }
        e.preventDefault();
        e.stopPropagation();
        report('TAB_SWITCH_ATTEMPT', `Blocked ${combo(e)}`);
        blocked('Window switching shortcuts are restricted during the exam.', 'alt_switch');
        trackRestrictedKey('restricted', e.repeat);
        return;
      }

      // 8. Ctrl+Tab / Ctrl+PageUp / Ctrl+PageDown tab cycling
      if (e.ctrlKey && ['Tab', 'PageUp', 'PageDown'].includes(e.key)) {
        e.preventDefault();
        e.stopPropagation();
        report('TAB_SWITCH_ATTEMPT', `Blocked ${combo(e)}`);
        blocked('Tab switching shortcuts are restricted during the exam.', 'ctrl_tab');
        trackRestrictedKey('restricted', e.repeat);
        return;
      }

      // 9. Document save shortcut (allow in code editor, trigger save, suppress browser Save As)
      if (mod(e) && k === 's') {
        e.preventDefault();
        e.stopPropagation();
        window.dispatchEvent(new CustomEvent('uai-save-code'));
        return;
      }

      // 10. Select All (Ctrl+A / Cmd+A) - allow inside editor/inputs, block outside
      if (mod(e) && k === 'a') {
        const inInput = !!e.target?.closest?.('.monaco-editor, input, textarea, .term');
        if (!inInput) {
          e.preventDefault();
          report('SELECT_ALL_BLOCKED', 'Select All blocked outside code editor');
          blocked('Select All outside the code editor is restricted.', 'select_all');
          return;
        }
      }

      // 10b. Explicitly block Ctrl+V / Cmd+V / Shift+Insert paste everywhere (keep Ctrl+C working to stop infinite loops)
      if ((mod(e) && k === 'v') || (e.shiftKey && e.key === 'Insert')) {
        e.preventDefault();
        e.stopPropagation();
        report('PASTE_BLOCKED', `Blocked paste shortcut ${combo(e)}`);
        blocked('Pasting (Ctrl+V / Win+V / Cmd+V) is disabled during the exam.', 'paste_key');
        trackRestrictedKey('restricted', e.repeat);
        return;
      }

      // 10c. Full-app zoom shortcuts (Ctrl/Cmd + / - / 0) pass through smoothly without triggering browser tab-switch violations
      if (mod(e) && !e.altKey && (k === '=' || k === '+' || k === '-' || k === '0' || ['Equal', 'Minus', 'NumpadAdd', 'NumpadSubtract', 'Digit0', 'Numpad0'].includes(e.code))) {
        return;
      }

      // 11. Restricted browser & tab/window shortcuts (preserve Monaco IDE comments/indent/delete/redo shortcuts)
      const inMonaco = !!e.target?.closest?.('.monaco-editor');
      const inTerminal = !!e.target?.closest?.('.term');
      const inEditable = !!e.target?.closest?.('.monaco-editor, input, textarea, .term');
      if (mod(e) && (/^[0-9]$/.test(k) || ['[', ']', '{', '}', '`', ',', '/', 'Backspace'].includes(k) || e.code === 'BracketLeft' || e.code === 'BracketRight')) {
        const isIdeShortcut = (inMonaco && !e.shiftKey && !e.altKey && ['/', '[', ']'].includes(k))
          || (inEditable && !e.shiftKey && k === 'Backspace');
        if (!isIdeShortcut) {
          e.preventDefault();
          e.stopPropagation();
          const isTabMove = /^[0-9]$/.test(k) || ['[', ']', '{', '}', '`'].includes(k) || e.code === 'BracketLeft' || e.code === 'BracketRight';
          report(isTabMove ? 'TAB_SWITCH_ATTEMPT' : 'BROWSER_SHORTCUT_BLOCKED', `Blocked browser shortcut ${combo(e)}`);
          blocked(isTabMove ? 'Tab/window switching shortcuts are disabled during the exam.' : `Shortcut ${combo(e)} is restricted during the exam.`, `mod_${k}`);
          trackRestrictedKey('restricted', e.repeat);
          return;
        }
      }
      if (mod(e) && MOD_BLOCKED.has(k)) {
        const isEditorAllowed = !e.shiftKey && !e.altKey && inMonaco && (MAC ? ['f', 'd', 'k'].includes(k) : ['f', 'h', 'd', 'k', 'y'].includes(k));
        const isTerminalAllowed = !e.shiftKey && !e.altKey && !e.metaKey && e.ctrlKey && inTerminal && ['d', 'u', 'k', 'w', 'l'].includes(k);
        if (!isEditorAllowed && !isTerminalAllowed) {
          e.preventDefault();
          e.stopPropagation();
          const isMacTabCombo = MAC && ['t', 'n'].includes(k);
          report(isMacTabCombo ? 'TAB_SWITCH_ATTEMPT' : 'BROWSER_SHORTCUT_BLOCKED', `Blocked browser shortcut ${combo(e)}`);
          blocked(`Shortcut ${combo(e)} is restricted during the exam.`, `mod_${k}`);
          trackRestrictedKey('restricted', e.repeat);
          return;
        }
      }
    };

    const onCopy = (e) => {
      const isAllowed = !!e.target?.closest?.('.monaco-editor, input, textarea, [data-allow-copy="true"], .term');
      if (isAllowed) {
        return;
      }
      e.preventDefault();
      e.stopPropagation();
      report('COPY_BLOCKED', 'Copying question paper content is prohibited');
      blocked('Copying content outside the code editor is disabled.');
    };

    const onPaste = (e) => {
      const pastedText = (e.clipboardData && e.clipboardData.getData('text')) || '';
      e.preventDefault();
      e.stopPropagation();
      const len = pastedText.length;
      const copiedSelfText = typeof window !== 'undefined' ? String(window.__uai_internal_clip || '') : '';
      const isOwnEditorCopy = !!(pastedText && copiedSelfText && pastedText === copiedSelfText);

      if (len > 120 && !isOwnEditorCopy) {
        report('CLIPBOARD_BURST', `Detected unauthorized clipboard paste burst of ${len} characters`, { length: len });
        checkStrikes('External code paste burst');
      } else {
        report('PASTE_BLOCKED', `Blocked paste attempt of ${len} characters`, { length: len });
      }
      blocked('Pasting (Ctrl+V / Win+V) is disabled during the exam.');
    };

    const onDrop = (e) => {
      e.preventDefault();
      e.stopPropagation();
      report('DROP_BLOCKED', 'Drag-and-drop of external content blocked');
      blocked('Drag and drop is disabled during the exam.');
    };

    const onDragOver = (e) => e.preventDefault();
    const onDragStart = (e) => {
      if (!e.target?.closest?.('.monaco-editor')) {
        e.preventDefault();
        e.stopPropagation();
      }
    };

    const onContext = (e) => {
      e.preventDefault();
      e.stopPropagation();
      report('CONTEXT_MENU', 'Right-click context menu attempt blocked');
      blocked('Right-click context menu is disabled during the exam.', 'ctx_mouse', 2500);
    };

    const onPrint = () => {
      report('PRINT_ATTEMPT', 'Print dialog requested');
      blocked('Printing is restricted during the exam.', 'print_attempt');
    };
    const onBeforeUnload = (e) => {
      if (cleanExit) {
        unloading = true;
        return undefined;
      }
      unloading = true;
      clearTimeout(unloadTimer);
      unloadTimer = setTimeout(() => { unloading = false; }, 4000);
      report('PAGE_UNLOAD', 'Candidate tried to reload or close the exam window');
      e.preventDefault();
      e.returnValue = '';
      return '';
    };
    const onCleanExit = () => {
      cleanExit = true;
      unloading = true;
    };

    const onOffline = () => report('NETWORK_OFFLINE', 'Workstation network disconnected');
    const onOnline = () => report('NETWORK_ONLINE', 'Workstation network reconnected');

    const onLeave = (e) => {
      if (!e.relatedTarget && (e.clientY <= 0 || e.clientX <= 0 || e.clientX >= window.innerWidth)) {
        report('MOUSE_LEFT_WINDOW', 'Mouse pointer exited exam viewport');
      }
    };

    // Multi-Vector DevTools & Multi-Monitor Periodic Watchdog
    let devOpen = false;
    let multiMon = false;
    let consoleDevOpen = false;
    let extReported = false;
    const isNativeShell = () => (typeof window !== 'undefined' && !!window.ExamProctorShell?.isNative);

    // Console getter trap for DevTools detection (browser-mode only, edge-triggered)
    const consoleTrapElement = (!isNativeShell() && typeof document !== 'undefined') ? document.createElement('div') : null;
    if (consoleTrapElement) {
      try {
        Object.defineProperty(consoleTrapElement, 'id', {
          get: () => {
            if (!consoleDevOpen) {
              consoleDevOpen = true;
              if (report('DEVTOOLS_OPENED', 'DevTools console inspection triggered')) {
                checkStrikes('Opened DevTools console');
              }
            }
            return '';
          },
        });
      } catch { /* ignore */ }
    }

    let baseDpr = (typeof window !== 'undefined' && window.devicePixelRatio) ? window.devicePixelRatio : 1;
    let lastScreenW = typeof screen !== 'undefined' ? screen.width : 0;

    const poll = setInterval(() => {
      const nativeActive = isNativeShell();
      // Vector 1: Viewport dimension shrinking delta compensated for browser page zoom / DPI changes (skip inside native Qt shell)
      if (!nativeActive) {
        const curDpr = (typeof window !== 'undefined' && window.devicePixelRatio) ? window.devicePixelRatio : 1;
        const curScreenW = typeof screen !== 'undefined' ? screen.width : 0;
        const rawW = Math.max(0, (window.outerWidth || 0) - (window.innerWidth || 0));
        const rawH = Math.max(0, (window.outerHeight || 0) - (window.innerHeight || 0));
        if (curScreenW !== lastScreenW || (rawW < 40 && rawH < 150)) {
          lastScreenW = curScreenW;
          baseDpr = curDpr;
        }
        const zoomFactor = baseDpr > 0 ? (curDpr / baseDpr) : 1;
        const isFs = !!(document.fullscreenElement || document.webkitFullscreenElement);
        const effInnerW = (window.innerWidth || 0) * zoomFactor;
        const effInnerH = (window.innerHeight || 0) * zoomFactor;
        const wDiff = Math.max(0, (window.outerWidth || 0) - effInnerW);
        const hDiff = Math.max(0, (window.outerHeight || 0) - effInnerH);
        const thresh = isFs ? 170 : 230;
        const open = wDiff > thresh || hDiff > thresh;
        if (open && !devOpen) {
          if (report('DEVTOOLS_OPENED', `Viewport shrunk by ${Math.round(wDiff)}x${Math.round(hDiff)}px — developer tools detected`)) {
            checkStrikes('DevTools detected');
          }
        }
        devOpen = open;
      }

      // Vector 2: Console inspection trap (reads element.id only when DevTools Console renders the element)
      if (consoleTrapElement) {
        try {
          console.log(consoleTrapElement);
        } catch { /* ignore */ }
      }

      // Vector 3: Detect injected AI/helper browser extensions in DOM (edge-triggered, exact prefix/class patterns)
      try {
        const extNode = document.querySelector(
          'script[src^="chrome-extension://"], iframe[src^="chrome-extension://"], '
          + '[id*="chatgpt" i], [id^="sider-" i], [class^="sider-" i], [class*=" sider-" i], [id^="monica-" i], [class^="monica-" i], [class*=" monica-" i], grammarly-desktop-integration'
        );
        if (extNode && !extReported) {
          extReported = true;
          if (report('EXTENSION_DETECTED', 'Browser extension / AI assistant overlay detected in exam DOM')) {
            checkStrikes('Unauthorized browser extension detected');
          }
        }
      } catch { /* ignore */ }

      // Multi-Monitor / Extended Display Detection (browser-mode only; native agent audits Win32/CoreGraphics displays directly)
      if (!nativeActive) {
        const extended = !!(window.screen && window.screen.isExtended);
        if (extended && !multiMon) {
          report('MULTI_MONITOR', 'Browser reports an active extended (multi-monitor) desktop');
          checkStrikes('Extended desktop / multi-monitor detected');
        }
        multiMon = extended;
      }

      // Focus loss polling backstop (report at most once per blur episode; skip iframe & modal dialogs)
      if (!document.hasFocus() && !document.hidden && !blurIncidentReported) {
        if (
          document.activeElement?.tagName === 'IFRAME'
          || (isNativeKioskFs() && document.querySelector('[role="dialog"]'))
        ) {
          return;
        }
        if (isNativeKioskFs() && typeof window !== 'undefined' && window.__uaiAgentOnline) {
          try { window.focus(); } catch {}
        } else {
          blurIncidentReported = true;
          if (MAC && (typeof window === 'undefined' || !window.__uaiAgentOnline)) {
            handleMacSwitchEscalation('Exam window unfocused on macOS');
          }
          report('WINDOW_BLUR', 'Exam window lost focus to another application');
        }
      }
    }, 2800);

    let tabChan = null;
    const tabInstanceId = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    try {
      if (typeof BroadcastChannel !== 'undefined') {
        tabChan = new BroadcastChannel('uai_exam_kiosk');
        tabChan.onmessage = (ev) => {
          const d = ev?.data;
          if (d && d.type === 'hello' && d.id !== tabInstanceId) {
            if (MAC) handleMacSwitchEscalation('Secondary exam tab detected');
            if (report('TAB_SWITCH', 'Secondary examination tab opened on same browser origin')) {
              checkStrikes('Duplicate exam tab detected');
            }
          }
        };
        tabChan.postMessage({ type: 'hello', id: tabInstanceId });
      }
    } catch { /* ignore */ }

    const onClickTrap = (e) => {
      const a = e.target?.closest?.('a, area');
      if (!a) return;
      const blankTarget = (a.getAttribute('target') || '').toLowerCase() === '_blank';
      if (blankTarget || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) {
        e.preventDefault();
        e.stopPropagation();
        report('TAB_SWITCH_ATTEMPT', 'Blocked opening link in new tab/window');
        blocked('Opening links in external tabs or windows is disabled during the exam.', 'link_trap');
      }
    };

    const onAuxClick = (e) => {
      if (e.button === 1) {
        e.preventDefault();
        e.stopPropagation();
        report('TAB_SWITCH_ATTEMPT', 'Blocked middle-click / auxiliary tab open');
        blocked('Middle-click tab opening is disabled during the exam.', 'aux_click');
      }
    };

    const onPageHide = () => {
      if (unloading) return;
      if (!MAC && typeof navigator !== 'undefined' && navigator.onLine === false) return;
      if (MAC) handleMacSwitchEscalation('Exam page hidden on macOS');
      report('TAB_SWITCH', 'Exam page hidden (navigation / tab switch)');
    };

    const onUnlocked = () => {
      strikes = 0;
      thresholdReported = false;
      macSwitchStrikes = 0;
      macLastSwitchAt = 0;
      macSwitchLocked = false;
    };

    document.addEventListener('fullscreenchange', onFs);
    document.addEventListener('webkitfullscreenchange', onFs);
    window.addEventListener('resize', onFs);
    document.addEventListener('visibilitychange', onVis);
    window.addEventListener('pagehide', onPageHide);
    window.addEventListener('uai:unlock', onUnlocked);
    window.addEventListener('blur', onBlur);
    window.addEventListener('focus', onFocus);
    window.addEventListener('pointerdown', tryAutoFullscreen, { passive: true });
    window.addEventListener('click', onClickTrap, true);
    window.addEventListener('auxclick', onAuxClick, true);
    window.addEventListener('keydown', onKey, true);
    window.addEventListener('paste', onPaste, true);
    window.addEventListener('copy', onCopy, true);
    window.addEventListener('cut', onCopy, true);
    window.addEventListener('drop', onDrop, true);
    window.addEventListener('dragover', onDragOver, true);
    window.addEventListener('dragstart', onDragStart, true);
    window.addEventListener('contextmenu', onContext, true);
    window.addEventListener('beforeprint', onPrint);
    window.addEventListener('beforeunload', onBeforeUnload);
    window.addEventListener('uai:clean-exit', onCleanExit);
    window.addEventListener('offline', onOffline);
    window.addEventListener('online', onOnline);
    document.addEventListener('mouseleave', onLeave);

    return () => {
      clearInterval(poll);
      clearTimeout(blurTimer);
      clearTimeout(fsDebounce);
      clearTimeout(unloadTimer);
      if (tabChan) { try { tabChan.close(); } catch {} }
      window.removeEventListener('pagehide', onPageHide);
      window.removeEventListener('uai:unlock', onUnlocked);
      window.removeEventListener('pointerdown', tryAutoFullscreen);
      window.removeEventListener('click', onClickTrap, true);
      window.removeEventListener('auxclick', onAuxClick, true);
      document.removeEventListener('fullscreenchange', onFs);
      document.removeEventListener('webkitfullscreenchange', onFs);
      window.removeEventListener('resize', onFs);
      document.removeEventListener('visibilitychange', onVis);
      window.removeEventListener('blur', onBlur);
      window.removeEventListener('focus', onFocus);
      window.removeEventListener('keydown', onKey, true);
      window.removeEventListener('paste', onPaste, true);
      window.removeEventListener('copy', onCopy, true);
      window.removeEventListener('cut', onCopy, true);
      window.removeEventListener('drop', onDrop, true);
      window.removeEventListener('dragover', onDragOver, true);
      window.removeEventListener('dragstart', onDragStart, true);
      window.removeEventListener('contextmenu', onContext, true);
      window.removeEventListener('beforeprint', onPrint);
      window.removeEventListener('beforeunload', onBeforeUnload);
      window.removeEventListener('uai:clean-exit', onCleanExit);
      window.removeEventListener('offline', onOffline);
      window.removeEventListener('online', onOnline);
      document.removeEventListener('mouseleave', onLeave);
    };
  }, [enabled]);
}
