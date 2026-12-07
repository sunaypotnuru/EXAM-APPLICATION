/**
 * EXAMPROCTOR v6.0 CLOUD — SPEECH SYNTHESIS & AUDIBLE ALERT ANNOUNCER
 * Speaks high-priority audible room warnings for invigilators and candidates,
 * with Web Audio API chime fallback and Chrome autoplay unlock handlers.
 */

class VoiceAnnouncer {
  constructor() {
    this.synth = typeof window !== 'undefined' ? window.speechSynthesis : null;
    this.audioCtx = null;
    this.lastSpokenAt = 0;
    this.lastKeyWarnAt = 0;
    this.lastAnomalyWarnAt = 0;
    this.lastExamStartAt = 0;
    this.lastExamCompleteAt = 0;
    this.lastSpeechStartedAt = 0;
    this.lastSpeechEndedAt = 0;
    this._externalSpeechUntil = 0;
    this.minIntervalMs = 2500;
    this.voices = [];
    this.isUnlocked = false;
    this._hasAnnouncedLock = false;
    this._pendingSpeech = null;
    this._retryTimer = null;
    this._queue = [];
    this._safetyDrainTimer = null;
    this.currentUtterance = null;

    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
      window.addEventListener('uai:unlock', () => {
        this._hasAnnouncedLock = false;
      });
    }

    if (this.synth) {
      this.loadVoices();
      const onVoices = () => {
        this.loadVoices();
        if (this._pendingSpeech && !this.synth.speaking && !this.synth.pending) {
          const pending = this._pendingSpeech;
          this._pendingSpeech = null;
          this.speak(pending.text, true, pending.chimeFreq, pending.issueKey || '');
        }
      };
      if (typeof this.synth.addEventListener === 'function') {
        this.synth.addEventListener('voiceschanged', onVoices);
      } else {
        this.synth.onvoiceschanged = onVoices;
      }
    }
    if (typeof document !== 'undefined') {
      const autoUnlock = () => {
        this.unlockAudio();
        if (this._pendingSpeech && this.synth && !this.synth.speaking && !this.synth.pending) {
          const pending = this._pendingSpeech;
          this._pendingSpeech = null;
          this.speak(pending.text, true, pending.chimeFreq, pending.issueKey || '');
        }
        document.removeEventListener('pointerdown', autoUnlock, true);
        document.removeEventListener('keydown', autoUnlock, true);
      };
      document.addEventListener('pointerdown', autoUnlock, { capture: true, once: true });
      document.addEventListener('keydown', autoUnlock, { capture: true, once: true });
    }
  }

  loadVoices() {
    if (!this.synth) return;
    try {
      this.voices = this.synth.getVoices() || [];
    } catch {
      this.voices = [];
    }
  }

  /**
   * Must be called during a user gesture (e.g., clicking "Enter Examination")
   * to unlock browser autoplay restrictions in Chrome / Edge.
   */
  unlockAudio() {
    try {
      if (!this.audioCtx && typeof window !== 'undefined') {
        const AudioContextClass = window.AudioContext || window.webkitAudioContext;
        if (AudioContextClass) {
          this.audioCtx = new AudioContextClass();
        }
      }
      if (this.audioCtx && this.audioCtx.state === 'suspended') {
        this.audioCtx.resume().catch(() => {});
      }
      if (this.synth) {
        this.synth.resume();
      }
      this.isUnlocked = true;
    } catch (e) {
      console.warn('Audio unlock warning:', e);
    }
  }

  /**
   * Play an audible oscillator chime via Web Audio API.
   */
  playChime(frequency = 520, duration = 0.25, type = 'sine') {
    try {
      // Do not attempt chime playback or AudioContext initialization before user unlock
      if (!this.isUnlocked) return;
      if (!this.audioCtx && typeof window !== 'undefined') {
        const AudioContextClass = window.AudioContext || window.webkitAudioContext;
        if (AudioContextClass) this.audioCtx = new AudioContextClass();
      }
      if (!this.audioCtx) return;
      if (this.audioCtx.state === 'suspended') {
        this.audioCtx.resume().then(() => {
          this._renderTone(frequency, duration, type);
        }).catch(() => {});
        return;
      }
      this._renderTone(frequency, duration, type);
    } catch (e) {
      console.warn('Chime playback error:', e);
    }
  }

  _renderTone(frequency, duration, type) {
    if (!this.audioCtx || this.audioCtx.state !== 'running') return;
    try {
      const osc = this.audioCtx.createOscillator();
      const gain = this.audioCtx.createGain();

      osc.type = type;
      osc.frequency.setValueAtTime(frequency, this.audioCtx.currentTime);

      gain.gain.setValueAtTime(0.3, this.audioCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, this.audioCtx.currentTime + duration);

      osc.connect(gain);
      gain.connect(this.audioCtx.destination);

      osc.start();
      osc.stop(this.audioCtx.currentTime + duration);
    } catch {
      // Ignore oscillator playback issues
    }
  }

  cancelByIssue(issueKey) {
    if (!issueKey) return;
    this._queue = this._queue.filter((q) => q.issueKey !== issueKey);
    if (this._pendingSpeech && this._pendingSpeech.issueKey === issueKey) {
      this._pendingSpeech = null;
    }
    if (this.currentUtterance && this.currentUtterance.__issueKey === issueKey && this.synth) {
      const wasSpeaking = !!(this.synth.speaking || this.synth.pending);
      try {
        this.synth.cancel();
      } catch { /* ignore */ }
      this.currentUtterance = null;
      this._clearTimers();
      // WebKit/Chrome macOS may keep synth.speaking true briefly right after cancel(); yield briefly before draining next item.
      if (wasSpeaking && typeof setTimeout === 'function') {
        setTimeout(() => this._drainNext(), 45);
      } else {
        this._drainNext();
      }
    }
  }

  speak(text, priority = false, chimeFreq = 580, issueKey = '') {
    if (!text || !String(text).trim()) return;
    const lower = String(text).toLowerCase();
    // Voice announcements are strictly reserved for critical lifecycle events (exam start,
    // lock, exam completion) and explicit faculty Text + Voice alerts.
    const isAllowedSpeech = (
      lower.includes('exam started')
      || lower.includes('examination completed')
      || lower.includes('exam completed')
      || lower.includes('system locked')
      || lower.includes('screen locked')
      || lower.includes('workstation is locked')
      || lower.includes('exam has been locked')
      || lower.includes('exam is locked')
      || lower.includes('system is locked')
      || lower.includes('official warning from invigilator')
      || lower.includes('announcement from invigilator')
      || lower.includes('message from invigilator')
    );
    if (!isAllowedSpeech) return;

    const now = Date.now();
    if (!priority && now - this.lastSpokenAt < this.minIntervalMs) {
      return;
    }

    // Play attention chime only when announcement passes throttle check
    if (!this.synth) {
      this.playChime(chimeFreq, 0.22, 'triangle');
      this.lastSpeechEndedAt = Date.now();
      return;
    }

    const cleanText = String(text).trim();
    const currentlySpeaking = Boolean(this.currentUtterance || this.synth.speaking || this.synth.pending);
    if (currentlySpeaking) {
      if (this.currentUtterance?.text === cleanText || this._queue.some((q) => q.text === cleanText)) {
        return;
      }
      // Cap non-critical queue depth so announcements never lag indefinitely
      if (this._queue.length < 5) {
        this._queue.push({ text: cleanText, chimeFreq, issueKey });
      }
      return;
    }

    this.lastSpeechStartedAt = now;
    this.playChime(chimeFreq, 0.22, 'triangle');
    this._startUtterance(cleanText, chimeFreq, now, issueKey);
  }

  _clearTimers() {
    if (this._retryTimer) {
      clearTimeout(this._retryTimer);
      this._retryTimer = null;
    }
    if (this._safetyDrainTimer) {
      clearTimeout(this._safetyDrainTimer);
      this._safetyDrainTimer = null;
    }
  }

  _drainNext() {
    this._clearTimers();
    if (!this._queue.length || !this.synth) return;
    if (this.currentUtterance || this.synth.speaking || this.synth.pending) return;
    const nextItem = this._queue.shift();
    if (!nextItem) return;
    this.playChime(nextItem.chimeFreq, 0.22, 'triangle');
    this._startUtterance(nextItem.text, nextItem.chimeFreq, Date.now(), nextItem.issueKey || '');
  }

  _startUtterance(text, chimeFreq, now, issueKey = '') {
    try {
      if (typeof this.synth.resume === 'function') this.synth.resume();
      this._clearTimers();
      this.lastSpeechStartedAt = now || Date.now();

      const utterance = new SpeechSynthesisUtterance(text);
      utterance.__issueKey = issueKey;
      utterance.rate = 1.0;
      utterance.pitch = 1.0;
      utterance.volume = 1.0;
      utterance.lang = 'en-US';
      this.currentUtterance = utterance;
      if (typeof window !== 'undefined') {
        window.__uaiCurrentUtterance = utterance;
      }
      let started = false;
      let settled = false;
      const clearRefs = () => {
        if (this.currentUtterance === utterance) this.currentUtterance = null;
        if (typeof window !== 'undefined' && window.__uaiCurrentUtterance === utterance) {
          window.__uaiCurrentUtterance = null;
        }
      };
      const finish = () => {
        if (settled) return;
        settled = true;
        this.lastSpeechEndedAt = Date.now();
        clearRefs();
        this._drainNext();
      };
      utterance.onstart = () => {
        started = true;
        this.lastSpeechStartedAt = Date.now();
        this._pendingSpeech = null;
      };
      utterance.onend = () => {
        this._pendingSpeech = null;
        finish();
      };
      utterance.onerror = (ev) => {
        const err = ev?.error || '';
        if (!started && err === 'not-allowed') {
          this._pendingSpeech = { text, chimeFreq, issueKey };
        }
        finish();
      };

      if (this.voices.length === 0) {
        this.loadVoices();
      }

      const isPreferredEn = (v) =>
        v.lang.startsWith('en') &&
        (v.name.includes('Natural') || v.name.includes('David') || v.name.includes('Zira') || v.name.includes('Mark') || v.name.includes('Samantha') || v.name.includes('Google'));
      // Prefer offline OS local voices first so air-gapped / blocked-WAN exam kiosks never stall on cloud TTS
      const engVoice =
        this.voices.find(v => v.localService !== false && isPreferredEn(v)) ||
        this.voices.find(v => v.localService !== false && v.lang.startsWith('en')) ||
        this.voices.find(isPreferredEn) ||
        this.voices.find(v => v.lang.startsWith('en'));

      if (engVoice) {
        utterance.voice = engVoice;
      }

      this.lastSpokenAt = now;
      try {
        if (this.currentUtterance === utterance) {
          this.synth.speak(utterance);
          if (typeof this.synth.resume === 'function') this.synth.resume();
        }
      } catch { /* ignore */ }

      // Retry once if browser was busy switching fullscreen / loading voices and never started speaking
      this._retryTimer = setTimeout(() => {
        this._retryTimer = null;
        if (!started && !settled && this.currentUtterance === utterance && this.synth && !this.synth.speaking) {
          try {
            if (typeof this.synth.resume === 'function') this.synth.resume();
            this.synth.speak(utterance);
          } catch { /* ignore */ }
        }
      }, 650);

      // Guard against browser engines that occasionally omit onend so queued items never freeze
      this._safetyDrainTimer = setTimeout(() => {
        if (!settled && this.currentUtterance === utterance && (!this.synth || (!this.synth.speaking && !this.synth.pending))) {
          finish();
        }
      }, 15000);
    } catch (e) {
      console.warn('Voice announcement error:', e);
    }
  }

  noteExternalSpeech(graceMs = 6000) {
    this._externalSpeechUntil = Math.max(this._externalSpeechUntil || 0, Date.now() + graceMs);
  }

  isAudioOutputActive(graceMs = 4500) {
    const now = Date.now();
    const activeTts = Boolean(
      this.currentUtterance
      || this._queue.length > 0
      || (this.synth && (this.synth.speaking || this.synth.pending))
    );
    if (activeTts) return true;
    if (now < (this._externalSpeechUntil || 0)) return true;
    if (this.lastSpeechEndedAt && (now - this.lastSpeechEndedAt) < graceMs) return true;
    if (this.lastSpeechStartedAt && (now - this.lastSpeechStartedAt) < 6500) return true;
    return false;
  }

  waitForSpeechCompletion(maxWaitMs = 7000) {
    return new Promise((resolve) => {
      if (typeof window === 'undefined') {
        resolve();
        return;
      }
      const startedAt = Date.now();
      let sawSpeech = Boolean(
        this.currentUtterance
        || this._queue.length > 0
        || (this.synth && (this.synth.speaking || this.synth.pending))
      );
      let idleSince = sawSpeech ? 0 : startedAt;
      const timer = setInterval(() => {
        const now = Date.now();
        const active = Boolean(
          this.currentUtterance
          || this._queue.length > 0
          || (this.synth && (this.synth.speaking || this.synth.pending))
        );
        if (active) {
          sawSpeech = true;
          idleSince = 0;
        } else if (!idleSince) {
          idleSince = now;
        }
        const elapsed = now - startedAt;
        const doneAfterSpeech = sawSpeech && idleSince && (now - idleSince >= 450);
        const neverStarted = !sawSpeech && elapsed >= 1200;
        if (doneAfterSpeech || neverStarted || elapsed >= maxWaitMs) {
          clearInterval(timer);
          resolve();
        }
      }, 120);
    });
  }

  announceExamStart(_examTitle) {
    const now = Date.now();
    if (now - this.lastExamStartAt < 5000) return;
    this.lastExamStartAt = now;
    this.speak('Exam started.', true, 660);
  }

  announceExamComplete() {
    const now = Date.now();
    if (now - this.lastExamCompleteAt < 8000) return;
    this.lastExamCompleteAt = now;
    this.speak('Exam completed.', true, 660, 'complete');
  }

  announceRestrictedKeyWarning(_kind = 'restricted') {
    // Non-critical shortcut/key blocks stay visual toast + server INFO telemetry only.
  }

  announceAnomalyEscalation(_points, _maxPoints = null) {
    // Non-lock anomaly escalations stay visual toast + server telemetry only.
  }

  announceFullscreenExit() {
    // Fullscreen recovery stays visual overlay + INFO telemetry only.
  }

  announceTabSwitch() {
    // Tab switch remains visual warning + telemetry only.
  }

  announcePasteBlocked() {
    // Paste block remains visual toast + INFO telemetry only.
  }

  announceTenMinutesLeft() {
    // Kept visual-only per announcement policy
  }

  announceQuarantineLock() {
    if (this._hasAnnouncedLock) return;
    this._hasAnnouncedLock = true;
    this.speak('System locked. Contact invigilator.', true, 440, 'lock');
  }

  resetLockAnnouncement() {
    this._hasAnnouncedLock = false;
    this.cancelByIssue('lock');
  }
}

export const voiceAnnouncer = new VoiceAnnouncer();
