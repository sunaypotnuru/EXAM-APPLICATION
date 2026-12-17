import React, { useEffect, useRef } from 'react';
import { studentApi } from '../../services/api';
import { voiceAnnouncer } from '../../services/voice';

/**
 * Proctor Webcam Display & Audio Monitoring Engine.
 *
 * Capabilities:
 *  1. Live Photographic Evidence:
 *     - Captures baseline snapshot at start and routine 60-second snapshots for Faculty/Admin display
 *     - Hardware permission/disconnect & covered-lens blackout detection: CAMERA_BLOCKED
 *     - Virtual camera / virtual audio device checks
 *  2. Real-time Audio Proctoring:
 *     - Web Audio API (AudioContext + AnalyserNode) voice activity monitoring: AUDIO_ANOMALY
 */
const COOLDOWN_MS = {
  CAMERA_BLOCKED: 25000,
  AUDIO_ANOMALY: 20000,
  AUDIO_BLOCKED: 60000,
};

export default function WebcamCapture({
  cameraProctoringEnabled = true,
  audioProctoringEnabled = false,
  paused = false,
}) {
  const videoRef = useRef(null);
  const canvasRef = useRef(null);
  const streamRef = useRef(null);
  const audioStreamRef = useRef(null);
  const audioCtxRef = useRef(null);
  const reportAnomalyRef = useRef(null);
  const audioEnabledRef = useRef(!!audioProctoringEnabled);
  const pausedRef = useRef(!!paused);
  const lastReportedRef = useRef({
    CAMERA_BLOCKED: 0,
    AUDIO_ANOMALY: 0,
    AUDIO_BLOCKED: 0,
  });

  useEffect(() => {
    audioEnabledRef.current = !!audioProctoringEnabled;
  }, [audioProctoringEnabled]);

  useEffect(() => {
    pausedRef.current = !!paused;
  }, [paused]);

  const dispatchTelemetryEvent = (eventType, details) => {
    studentApi.sendTelemetry(eventType, details)
      .then((res) => {
        if (res && Number(res.points_added || 0) > 0 && typeof window !== 'undefined') {
          window.dispatchEvent(new CustomEvent('uai:anomaly-alert', {
            detail: {
              event_type: res.event_type || eventType,
              points_added: Number(res.points_added || 0),
              violation_points: res.violation_points,
              max_violations: res.max_violations,
              severity: res.severity || 'HIGH',
              label: res.label || '',
              reason: res.reason || details?.detail || '',
            },
          }));
        }
      })
      .catch(() => {});
  };

  useEffect(() => {
    if (!cameraProctoringEnabled) return undefined;
    let alive = true;
    let baselineTimerId = null;
    let analysisTimerId = null;
    let reportedCamAbsent = false;

    // Tracking state counters for temporal debouncing
    let blackoutTicks = 0;
    let streamReadyAt = 0;
    const lastReported = lastReportedRef.current;

    const dispatchTelemetry = dispatchTelemetryEvent;

    /**
     * Captures the current frame and uploads it as evidence, followed by anomaly telemetry.
     */
    const captureVideoToCanvas = async (video, canvas) => {
      const ctx = canvas.getContext('2d', { willReadFrequently: true });
      if (!ctx) return null;
      const w = canvas.width;
      const h = canvas.height;
      const hasDims = video.readyState >= 2 && video.videoWidth > 0 && video.videoHeight > 0 && !video.paused && !video.ended;
      let drew = false;
      if (hasDims) {
        try {
          ctx.drawImage(video, 0, 0, w, h);
          drew = true;
        } catch { /* ignore */ }
      }
      // On NVIDIA DXVA / Windows hybrid GPU laptops, occluded <video> surfaces can draw solid black pixels.
      // Fallback to direct track frame grab when available if pixels are completely zero.
      let needGrab = !drew;
      if (drew) {
        try {
          const px = ctx.getImageData(0, 0, Math.min(w, 32), Math.min(h, 32)).data;
          let sum = 0;
          for (let i = 0; i < px.length; i += 4) sum += px[i] + px[i + 1] + px[i + 2];
          if (sum === 0) needGrab = true;
        } catch { /* ignore */ }
      }
      if (needGrab && typeof window !== 'undefined' && typeof window.ImageCapture === 'function') {
        const vTrack = streamRef.current?.getVideoTracks?.()[0];
        if (vTrack && vTrack.readyState === 'live') {
          try {
            const ic = new window.ImageCapture(vTrack);
            const bitmap = await ic.grabFrame();
            ctx.drawImage(bitmap, 0, 0, w, h);
            if (typeof bitmap.close === 'function') bitmap.close();
            drew = true;
          } catch { /* ignore */ }
        }
      }
      return drew ? ctx : null;
    };

    const reportAnomalyWithSnapshot = async (eventType, details) => {
      const now = Date.now();
      const cooldown = COOLDOWN_MS[eventType] || 14000;
      if (now - (lastReported[eventType] || 0) < cooldown) return;
      lastReported[eventType] = now;

      if (!videoRef.current || !canvasRef.current) {
        dispatchTelemetry(eventType, {
          ...details,
          timestamp: new Date().toISOString(),
          has_snapshot_evidence: false,
        });
        return;
      }
      const video = videoRef.current;
      const canvas = canvasRef.current;
      const ctx = await captureVideoToCanvas(video, canvas);
      if (!ctx || !alive || pausedRef.current) {
        dispatchTelemetry(eventType, {
          ...details,
          timestamp: new Date().toISOString(),
          has_snapshot_evidence: false,
        });
        return;
      }

      canvas.toBlob(
        (blob) => {
          if (!alive || pausedRef.current) return;
          if (blob) {
            studentApi.uploadSnapshot(blob).catch(() => {});
          }
          dispatchTelemetry(eventType, {
            ...details,
            timestamp: new Date().toISOString(),
            has_snapshot_evidence: !!blob,
          });
        },
        'image/jpeg',
        0.75
      );
    };
    reportAnomalyRef.current = reportAnomalyWithSnapshot;

    /**
     * Periodic baseline snapshot upload (immediate upon start and every 60 seconds).
     */
    let hasCapturedBaseline = false;
    let baselineInFlight = false;
    let baselineDarkRetries = 0;
    let baselineRetryTimerId = null;
    let pollReadyTimerId = null;
    let readyDelayTimerId = null;
    let muteTimerId = null;
    const captureBaselineSnapshot = async () => {
      if (!alive || pausedRef.current || baselineInFlight || !videoRef.current || !canvasRef.current) return;
      const video = videoRef.current;
      const canvas = canvasRef.current;
      if (video.readyState < 2 || video.videoWidth <= 0 || video.videoHeight <= 0) {
        if (baselineRetryTimerId) clearTimeout(baselineRetryTimerId);
        baselineRetryTimerId = setTimeout(captureBaselineSnapshot, 500);
        return;
      }

      baselineInFlight = true;
      const ctx = await captureVideoToCanvas(video, canvas);
      if (!ctx || !alive || pausedRef.current) {
        baselineInFlight = false;
        return;
      }
      try {
        const probe = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
        let sum = 0;
        let n = 0;
        for (let i = 0; i < probe.length; i += 16) {
          sum += 0.299 * probe[i] + 0.587 * probe[i + 1] + 0.114 * probe[i + 2];
          n += 1;
        }
        const avg = n ? (sum / n) : 0;
        if (avg < 4 && baselineDarkRetries < 5) {
          baselineDarkRetries += 1;
          baselineInFlight = false;
          if (baselineRetryTimerId) clearTimeout(baselineRetryTimerId);
          baselineRetryTimerId = setTimeout(captureBaselineSnapshot, 450);
          return;
        }
      } catch { /* ignore */ }

      canvas.toBlob(
        (blob) => {
          if (!alive || !blob) {
            baselineInFlight = false;
            return;
          }
          studentApi.uploadSnapshot(blob)
            .then(() => {
              hasCapturedBaseline = true;
            })
            .catch((err) => {
              console.warn('[WebcamProctor] Snapshot upload error:', err?.message || err);
            })
            .finally(() => {
              baselineInFlight = false;
            });
        },
        'image/jpeg',
        0.80
      );
    };

    /**
     * Checks for extreme lens blackout / covered camera only.
     * Live student face snapshots are displayed directly to faculty without automated multi-face or gaze scoring.
     */
    let frameAnalyzing = false;
    const analyzeVideoFrame = async () => {
      if (!alive || pausedRef.current || frameAnalyzing || !videoRef.current || !canvasRef.current) {
        blackoutTicks = 0;
        return;
      }
      if (!streamReadyAt || Date.now() - streamReadyAt < 6000) return;
      if (typeof document !== 'undefined' && document.hidden) return;
      frameAnalyzing = true;
      try {
      const video = videoRef.current;
      const canvas = canvasRef.current;
      const width = canvas.width;
      const height = canvas.height;
      const ctx = await captureVideoToCanvas(video, canvas);
      if (!ctx) return;

      // Blackout / Blocked Camera Detection (Luminance & Variance Analysis)
      let imgData = null;
      try {
        imgData = ctx.getImageData(0, 0, width, height);
      } catch {
        return;
      }

      const data = imgData.data;
      let totalLuma = 0;
      let totalLumaSq = 0;

      // Sample every 3rd pixel for sub-millisecond execution
      const step = 3;
      let sampledCount = 0;

      for (let y = 0; y < height; y += step) {
        for (let x = 0; x < width; x += step) {
          const idx = (y * width + x) * 4;
          const r = data[idx];
          const g = data[idx + 1];
          const b = data[idx + 2];

          const luma = 0.299 * r + 0.587 * g + 0.114 * b;
          totalLuma += luma;
          totalLumaSq += luma * luma;
          sampledCount += 1;
        }
      }

      if (!sampledCount) return;
      const avgLuma = totalLuma / sampledCount;
      const variance = (totalLumaSq / sampledCount) - (avgLuma * avgLuma);
      const stdDev = Math.sqrt(Math.max(0, variance));

      // Camera blocked / blacked out (require both dark frame and near-zero detail, or flat solid cap)
      if ((avgLuma < 8 && stdDev < 3.5) || stdDev < 1.8) {
        blackoutTicks += 1;
        if (blackoutTicks >= 4) {
          blackoutTicks = 0;
          reportAnomalyWithSnapshot('CAMERA_BLOCKED', {
            detail: `Camera lens appears covered or blacked out (avg luma: ${avgLuma.toFixed(1)}, stdDev: ${stdDev.toFixed(1)})`,
            luma: avgLuma,
            std_dev: stdDev,
          });
        }
        return;
      } else {
        blackoutTicks = Math.max(0, blackoutTicks - 1);
      }
      } finally {
        frameAnalyzing = false;
      }
    };

    /**
     * Initializes webcam proctoring (audio recognition runs in its own toggleable effect below).
     */
    let camRetryTimerId = null;
    let camRetryCount = 0;
    const stopActiveStream = () => {
      if (baselineRetryTimerId) { clearTimeout(baselineRetryTimerId); baselineRetryTimerId = null; }
      if (pollReadyTimerId) { clearTimeout(pollReadyTimerId); pollReadyTimerId = null; }
      if (readyDelayTimerId) { clearTimeout(readyDelayTimerId); readyDelayTimerId = null; }
      if (muteTimerId) { clearTimeout(muteTimerId); muteTimerId = null; }
      if (baselineTimerId) { clearInterval(baselineTimerId); baselineTimerId = null; }
      if (analysisTimerId) { clearInterval(analysisTimerId); analysisTimerId = null; }
      if (streamRef.current) {
        try { streamRef.current.getTracks().forEach((t) => t.stop()); } catch { /* ignore */ }
        streamRef.current = null;
      }
    };
    const scheduleCamRetry = () => {
      if (!alive || pausedRef.current || camRetryTimerId || camRetryCount >= 3) return;
      camRetryTimerId = setTimeout(() => {
        camRetryTimerId = null;
        if (!alive || pausedRef.current) return;
        camRetryCount += 1;
        stopActiveStream();
        initProctorMedia();
      }, 8000);
    };

    const initProctorMedia = async () => {
      try {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
          if (alive && !pausedRef.current && !reportedCamAbsent) {
            reportedCamAbsent = true;
            dispatchTelemetry('CAMERA_HARDWARE_ABSENT', {
              detail: 'Webcam capture API unavailable in browser (exempted from camera anomalies)',
              has_camera: false,
            });
          }
          return;
        }

        const hasAnyVideoInput = async () => {
          try {
            if (!navigator.mediaDevices?.enumerateDevices) return null;
            const devs = await navigator.mediaDevices.enumerateDevices();
            return devs.some((d) => d.kind === 'videoinput');
          } catch {
            return null;
          }
        };

        const preHasCam = await hasAnyVideoInput();
        if (preHasCam === false) {
          if (alive && !pausedRef.current && !reportedCamAbsent) {
            reportedCamAbsent = true;
            dispatchTelemetry('CAMERA_HARDWARE_ABSENT', {
              detail: 'No camera hardware detected on this workstation (camless desktop exempted)',
              has_camera: false,
            });
          }
          return;
        }

        let stream = null;
        const acquireStream = () => navigator.mediaDevices.getUserMedia({
          video: {
            width: { ideal: 320 },
            height: { ideal: 240 },
            facingMode: 'user',
          },
          audio: false,
        });
        try {
          try {
            stream = await acquireStream();
          } catch (firstErr) {
            const firstErrName = String(firstErr?.name || '');
            // NVIDIA Broadcast / UVC drivers occasionally hold the handle briefly after preflight cleanup.
            if (firstErrName === 'NotReadableError' || firstErrName === 'AbortError') {
              await new Promise((r) => setTimeout(r, 380));
              if (!alive) return;
              stream = await acquireStream();
            } else {
              throw firstErr;
            }
          }
        } catch (camErr) {
          const errName = String(camErr?.name || '');
          const postHasCam = await hasAnyVideoInput();
          if (
            errName === 'NotFoundError'
            || errName === 'DevicesNotFoundError'
            || errName === 'OverconstrainedError'
            || postHasCam === false
          ) {
            if (alive && !pausedRef.current && !reportedCamAbsent) {
              reportedCamAbsent = true;
              dispatchTelemetry('CAMERA_HARDWARE_ABSENT', {
                detail: `No usable camera hardware detected (${errName || 'NotFoundError'}) — camless system exempted`,
                has_camera: false,
              });
            }
            return;
          }
          if (alive && !pausedRef.current) {
            const now = Date.now();
            if (now - (lastReported.CAMERA_BLOCKED || 0) >= COOLDOWN_MS.CAMERA_BLOCKED) {
              lastReported.CAMERA_BLOCKED = now;
              dispatchTelemetry('CAMERA_BLOCKED', {
                detail: 'Webcam permission denied or camera blocked during examination',
                has_camera: true,
              });
            }
          }
          scheduleCamRetry();
          return;
        }

        if (!alive || !stream) {
          if (stream) stream.getTracks().forEach((t) => t.stop());
          return;
        }

        camRetryCount = 0;
        blackoutTicks = 0;
        streamReadyAt = Date.now();
        streamRef.current = stream;

        // Anti-Malpractice: Virtual Camera Inspection
        const vTrack = stream.getVideoTracks()[0];
        if (vTrack) {
          vTrack.addEventListener('ended', () => {
            if (muteTimerId) {
              clearTimeout(muteTimerId);
              muteTimerId = null;
            }
            if (alive && !pausedRef.current) {
              const now = Date.now();
              if (now - (lastReported.CAMERA_BLOCKED || 0) >= COOLDOWN_MS.CAMERA_BLOCKED) {
                lastReported.CAMERA_BLOCKED = now;
                dispatchTelemetry('CAMERA_BLOCKED', {
                  detail: 'Webcam video track ended or camera was disconnected during exam',
                });
              }
              scheduleCamRetry();
            }
          });
          vTrack.addEventListener('mute', () => {
            // macOS AVFoundation/Continuity Camera can emit a brief mute during exposure/startup; debounce 2.5s.
            if (muteTimerId) clearTimeout(muteTimerId);
            muteTimerId = setTimeout(() => {
              muteTimerId = null;
              if (alive && !pausedRef.current && vTrack.muted) {
                const now = Date.now();
                if (now - (lastReported.CAMERA_BLOCKED || 0) >= COOLDOWN_MS.CAMERA_BLOCKED) {
                  lastReported.CAMERA_BLOCKED = now;
                  dispatchTelemetry('CAMERA_BLOCKED', {
                    detail: 'Webcam video feed muted or obscured during exam',
                  });
                }
              }
            }, 2500);
          });
          vTrack.addEventListener('unmute', () => {
            if (muteTimerId) {
              clearTimeout(muteTimerId);
              muteTimerId = null;
            }
          });
        }
        if (vTrack && vTrack.label) {
          const vLabel = vTrack.label.toLowerCase();
          const VIRT_CAM_PAT = /(obs\s*virtual|manycam|vmix|vcam|fake|droidcam|iriun|epoccam|camo|snap\s*camera|virtual\s*webcam|splitcam|e2esoft)/i;
          if (VIRT_CAM_PAT.test(vLabel)) {
            studentApi.sendTelemetry('VIRTUAL_CAMERA_DETECTED', { label: vTrack.label, severity: 'CRITICAL', points: 5 }).catch(() => {});
          }
        }

        if (videoRef.current) {
          const video = videoRef.current;
          video.srcObject = stream;
          const scheduleBaseline = () => {
            if (!alive || hasCapturedBaseline) return;
            if (readyDelayTimerId) clearTimeout(readyDelayTimerId);
            readyDelayTimerId = setTimeout(captureBaselineSnapshot, 600);
          };
          const onReady = () => {
            if (!alive) return;
            video.play().catch(() => {});
            scheduleBaseline();
          };
          video.onloadedmetadata = onReady;
          video.oncanplay = onReady;
          video.play().catch(() => {});

          // Fallback poll in case onloadedmetadata or canplay was already fired
          let attempts = 0;
          const pollReady = () => {
            if (!alive || hasCapturedBaseline) return;
            if (video.readyState >= 2) {
              captureBaselineSnapshot();
            } else if (attempts++ < 15) {
              pollReadyTimerId = setTimeout(pollReady, 500);
            }
          };
          pollReadyTimerId = setTimeout(pollReady, 800);
        }

        // Periodic video tracking loop every 900ms
        analysisTimerId = setInterval(analyzeVideoFrame, 900);

        // Periodic baseline snapshot every 60 seconds
        baselineTimerId = setInterval(captureBaselineSnapshot, 60000);
      } catch (err) {
        console.warn('[WebcamProctor] Initialization notice:', err?.message || err);
      }
    };

    initProctorMedia();
    const onDeviceChange = () => {
      if (!alive || pausedRef.current) return;
      const hasLive = !!(streamRef.current && streamRef.current.getVideoTracks().some((t) => t.readyState === 'live'));
      if (!hasLive) {
        camRetryCount = 0;
        stopActiveStream();
        initProctorMedia();
      }
    };
    navigator.mediaDevices?.addEventListener?.('devicechange', onDeviceChange);

    return () => {
      alive = false;
      reportAnomalyRef.current = null;
      navigator.mediaDevices?.removeEventListener?.('devicechange', onDeviceChange);
      if (camRetryTimerId) clearTimeout(camRetryTimerId);
      stopActiveStream();
    };
  }, [cameraProctoringEnabled]);

  // Optional slot-controlled Web Audio voice detection (OFF by default; paused during system/faculty voice warnings)
  useEffect(() => {
    if (!audioProctoringEnabled) return undefined;
    let audioAlive = true;
    let audioTimerId = null;
    let cleanupAudioUnlock = null;
    let voiceActivityTicks = 0;

    const initAudioMonitor = async () => {
      try {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return;
        let aStream = null;
        try {
          aStream = await navigator.mediaDevices.getUserMedia({
            video: false,
            audio: {
              echoCancellation: true,
              noiseSuppression: true,
              autoGainControl: false,
            },
          });
        } catch {
          if (audioAlive && !pausedRef.current) {
            const now = Date.now();
            if (now - (lastReportedRef.current.AUDIO_BLOCKED || 0) >= COOLDOWN_MS.AUDIO_BLOCKED) {
              lastReportedRef.current.AUDIO_BLOCKED = now;
              studentApi.sendTelemetry('AUDIO_BLOCKED', {
                detail: 'Microphone permission denied or audio device unavailable while audio recognition is enabled',
              }).catch(() => {});
            }
          }
          return;
        }
        if (!audioAlive || !aStream) {
          if (aStream) aStream.getTracks().forEach((t) => t.stop());
          return;
        }
        audioStreamRef.current = aStream;

        const aTrack = aStream.getAudioTracks()[0];
        if (aTrack && aTrack.label) {
          const aLabel = aTrack.label.toLowerCase();
          const VIRT_AUD_PAT = /(voicemeeter|vb-audio|virtual\s*audio|cable\s*input|cable\s*output|soundflower|blackhole)/i;
          if (VIRT_AUD_PAT.test(aLabel)) {
            studentApi.sendTelemetry('VIRTUAL_AUDIO_DETECTED', { label: aTrack.label, severity: 'HIGH', points: 3 }).catch(() => {});
          }
        }

        if (aStream.getAudioTracks().length === 0) return;
        const AudioContextClass = window.AudioContext || window.webkitAudioContext;
        if (!AudioContextClass) return;

        const audioCtx = new AudioContextClass();
        audioCtxRef.current = audioCtx;
        if (audioCtx.state === 'suspended') {
          const unlockAudio = () => {
            audioCtx.resume().catch(() => {});
            document.removeEventListener('pointerdown', unlockAudio);
            document.removeEventListener('keydown', unlockAudio);
            cleanupAudioUnlock = null;
          };
          document.addEventListener('pointerdown', unlockAudio, { once: true });
          document.addEventListener('keydown', unlockAudio, { once: true });
          cleanupAudioUnlock = () => {
            document.removeEventListener('pointerdown', unlockAudio);
            document.removeEventListener('keydown', unlockAudio);
          };
        }

        const source = audioCtx.createMediaStreamSource(aStream);
        const analyser = audioCtx.createAnalyser();
        analyser.fftSize = 512;
        analyser.smoothingTimeConstant = 0.82;
        source.connect(analyser);

        const timeBuf = new Uint8Array(analyser.fftSize);
        const freqBuf = new Uint8Array(analyser.frequencyBinCount);

        let quietTicks = 0;
        const checkAudio = () => {
          if (!audioAlive || pausedRef.current || !audioEnabledRef.current || !audioCtxRef.current) {
            voiceActivityTicks = 0;
            quietTicks = 0;
            return;
          }
          // Temporarily pause audio scanning during local TTS or server/faculty voice warning grace windows
          if (voiceAnnouncer.isAudioOutputActive(4500)) {
            voiceActivityTicks = 0;
            quietTicks = 0;
            return;
          }
          analyser.getByteTimeDomainData(timeBuf);
          analyser.getByteFrequencyData(freqBuf);

          let sumSq = 0;
          for (let i = 0; i < timeBuf.length; i += 1) {
            const norm = (timeBuf[i] - 128) / 128;
            sumSq += norm * norm;
          }
          const rms = Math.sqrt(sumSq / timeBuf.length);

          // Human vocal frequency band (~300 Hz to ~3400 Hz, bins 3 to 38)
          let vocalSum = 0;
          let vocalCount = 0;
          for (let i = 3; i <= 38 && i < freqBuf.length; i += 1) {
            vocalSum += freqBuf[i];
            vocalCount += 1;
          }
          const vocalAvg = vocalCount ? vocalSum / vocalCount : 0;

          if (rms > 0.065 && vocalAvg > 38) {
            quietTicks = 0;
            voiceActivityTicks += 1;
            if (voiceActivityTicks >= 3) {
              voiceActivityTicks = 0;
              const audioDetails = {
                detail: `Sustained speech or voice activity detected (rms: ${rms.toFixed(3)}, vocal: ${vocalAvg.toFixed(1)})`,
                rms,
                vocal_energy: vocalAvg,
              };
              if (reportAnomalyRef.current) {
                reportAnomalyRef.current('AUDIO_ANOMALY', audioDetails);
              } else {
                const now = Date.now();
                if (now - (lastReportedRef.current.AUDIO_ANOMALY || 0) >= COOLDOWN_MS.AUDIO_ANOMALY) {
                  lastReportedRef.current.AUDIO_ANOMALY = now;
                  dispatchTelemetryEvent('AUDIO_ANOMALY', {
                    ...audioDetails,
                    timestamp: new Date().toISOString(),
                    has_snapshot_evidence: false,
                  });
                }
              }
            }
          } else {
            quietTicks += 1;
            if (quietTicks >= 2) {
              voiceActivityTicks = 0;
            }
          }
        };

        audioTimerId = setInterval(checkAudio, 800);
      } catch (audioErr) {
        console.warn('[WebcamProctor] Web Audio setup warning:', audioErr);
      }
    };

    initAudioMonitor();

    return () => {
      audioAlive = false;
      if (cleanupAudioUnlock) cleanupAudioUnlock();
      if (audioTimerId) clearInterval(audioTimerId);
      if (audioCtxRef.current) {
        try {
          audioCtxRef.current.close().catch(() => {});
        } catch { /* ignore */ }
        audioCtxRef.current = null;
      }
      if (audioStreamRef.current) {
        try {
          audioStreamRef.current.getTracks().forEach((t) => t.stop());
        } catch { /* ignore */ }
        audioStreamRef.current = null;
      }
    };
  }, [audioProctoringEnabled]);

  return (
    <div style={{ position: 'fixed', bottom: 0, right: 0, width: 160, height: 120, opacity: 0.015, pointerEvents: 'none', overflow: 'hidden', zIndex: 0 }} aria-hidden="true">
      <video ref={videoRef} playsInline muted autoPlay width="320" height="240" style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
      <canvas ref={canvasRef} width="320" height="240" />
    </div>
  );
}
