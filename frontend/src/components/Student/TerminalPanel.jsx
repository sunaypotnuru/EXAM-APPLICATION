import React, { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';
import { Play, Square, Trash2, Terminal as TerminalIcon, Copy, Check } from 'lucide-react';
import { tokens, wsUrl, studentApi, isMac } from '../../services/api';

const XTERM_THEMES = {
  light: {
    background: '#f8fafc',
    foreground: '#0f172a',
    cursor: '#0284c7',
    selectionBackground: 'rgba(2, 132, 199, 0.25)',
    black: '#0f172a',
    red: '#dc2626',
    green: '#16a34a',
    yellow: '#d97706',
    blue: '#2563eb',
    magenta: '#9333ea',
    cyan: '#0284c7',
    white: '#f8fafc',
    brightBlack: '#64748b',
    brightRed: '#ef4444',
    brightGreen: '#22c55e',
    brightYellow: '#f59e0b',
    brightBlue: '#3b82f6',
    brightMagenta: '#a855f7',
    brightCyan: '#06b6d4',
    brightWhite: '#0f172a',
  },
  dark: {
    background: '#131421',
    foreground: '#e2e8f0',
    cursor: '#00e8c6',
    selectionBackground: 'rgba(0, 232, 198, 0.25)',
    black: '#1b1c31',
    red: '#f87171',
    green: '#4ade80',
    yellow: '#facc15',
    blue: '#60a5fa',
    magenta: '#9b6bdf',
    cyan: '#00e8c6',
    white: '#f8fafc',
    brightBlack: '#64748b',
    brightRed: '#fca5a5',
    brightGreen: '#86efac',
    brightYellow: '#fde047',
    brightBlue: '#93c5fd',
    brightMagenta: '#c084fc',
    brightCyan: '#00e8c6',
    brightWhite: '#ffffff',
  },
  contrast: {
    background: '#000000',
    foreground: '#ffffff',
    cursor: '#60a5fa',
    selectionBackground: 'rgba(96,165,250,.45)',
    black: '#000000',
    red: '#ff4d4f',
    green: '#52c41a',
    yellow: '#faad14',
    blue: '#1890ff',
    magenta: '#722ed1',
    cyan: '#13c2c2',
    white: '#ffffff',
    brightBlack: '#8c8c8c',
    brightRed: '#ff7875',
    brightGreen: '#73d13d',
    brightYellow: '#ffc53d',
    brightBlue: '#40a9ff',
    brightMagenta: '#9254de',
    brightCyan: '#36cfc9',
    brightWhite: '#ffffff',
  },
};

/**
 * High-performance interactive execution terminal.
 * Features:
 * - High-throughput output buffering (via requestAnimationFrame) to prevent UI freezing on heavy loops.
 * - Automatic EOL conversion (convertEol: true) for clean ANSI and batch mode output without staircasing.
 * - Interactive stdin buffering & immediate Ctrl+C interrupt handling.
 * - Automatic PTY resizing and leak-free resource lifecycle.
 */
const TerminalPanel = forwardRef(function TerminalPanel({
  entryFile,
  onBeforeRun,
  onDiagnostics,
  onRunningChange,
  disabled,
  theme = 'light',
  wsPath = '/ws/run',
  getToken = null,
  wsParams = null,
  getInitPayload = null,
  onRestFallback = null,
  onRunOverride = null,
  title = 'TERMINAL',
}, ref) {
  const hostRef = useRef(null);
  const termRef = useRef(null);
  const fitRef = useRef(null);
  const wsRef = useRef(null);
  const modeRef = useRef({ pty: true, line: '', sigintSent: false });
  const startedRef = useRef(false);
  const runRef = useRef(null);
  const restRunningRef = useRef(false);
  const runningRef = useRef(false);
  const stopRequestedRef = useRef(false);
  const runIdRef = useRef(0);
  const runStartingRef = useRef(false);
  const stopFallbackTimerRef = useRef(null);
  const [running, setRunning] = useState(false);

  const cfgRef = useRef({ entryFile, wsPath, getToken, wsParams, getInitPayload, onRestFallback, onRunOverride });
  useEffect(() => {
    cfgRef.current = { entryFile, wsPath, getToken, wsParams, getInitPayload, onRestFallback, onRunOverride };
  });

  // High-throughput output buffering
  const outputQueueRef = useRef([]);
  const animFrameRef = useRef(null);
  const isMountedRef = useRef(true);

  const themeRef = useRef(theme);
  useEffect(() => {
    themeRef.current = theme;
    if (termRef.current) {
      termRef.current.options.theme = XTERM_THEMES[theme] || (theme === 'dark' ? XTERM_THEMES.dark : XTERM_THEMES.light);
    }
  }, [theme]);

  const setRun = (v) => {
    runningRef.current = v;
    setRunning(v);
    if (onRunningChange) onRunningChange(v);
  };

  const flushOutput = () => {
    animFrameRef.current = null;
    const term = termRef.current;
    if (!term || outputQueueRef.current.length === 0) return;
    const chunk = outputQueueRef.current.join('');
    outputQueueRef.current = [];
    term.write(chunk);
  };

  const queueOutput = (text) => {
    if (!text) return;
    outputQueueRef.current.push(text);
    if (!animFrameRef.current) {
      animFrameRef.current = requestAnimationFrame(flushOutput);
    }
  };

  useEffect(() => {
    isMountedRef.current = true;
    const term = new Terminal({
      cursorBlink: true,
      fontSize: 13,
      convertEol: true, // Prevents staircase effect on batch/pipe mode output
      scrollback: 5000,
      fontFamily: "'JetBrains Mono', 'Fira Code', Consolas, monospace",
      theme: XTERM_THEMES[themeRef.current] || (themeRef.current === 'dark' ? XTERM_THEMES.dark : XTERM_THEMES.light),
    });

    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(hostRef.current);

    const fitTimer = setTimeout(() => {
      try {
        if (isMountedRef.current) fit.fit();
      } catch {
        /* ignore */
      }
    }, 50);

    term.writeln('\x1b[1;36mLab Examinations — Execution Terminal\x1b[0m');
    term.writeln(`\x1b[90mPress \x1b[0mRun\x1b[90m (${isMac() ? 'Cmd' : 'Ctrl'}+Enter) to compile & run the active file. Type program input directly here.\x1b[0m\r\n`);

    term.attachCustomKeyEventHandler((ev) => {
      if (ev.type !== 'keydown') return true;
      const mac = isMac();
      const hasMod = mac ? (ev.metaKey && !ev.ctrlKey) : (ev.ctrlKey && !ev.metaKey);
      const low = (ev.key || '').toLowerCase();
      if (hasMod && !ev.altKey && ev.key === 'Enter') {
        ev.preventDefault();
        ev.stopPropagation();
        if (!runningRef.current && !runStartingRef.current && cfgRef.current.entryFile) {
          runRef.current?.();
        }
        return false;
      }
      if (hasMod && !ev.altKey && !ev.shiftKey && low === 's') {
        ev.preventDefault();
        ev.stopPropagation();
        window.dispatchEvent(new CustomEvent('uai-save-code'));
        return false;
      }
      return true;
    });

    term.onData((data) => {
      const ws = wsRef.current;
      if (!ws || ws.readyState !== WebSocket.OPEN) return;

      // Handle Ctrl+C interrupt: before started (e.g. during compile) send kill immediately;
      // in PTY mode send SIGINT (\x03) on first press without duplicating '^C' echo, then kill on second press.
      if (data === '\x03') {
        if (!startedRef.current) {
          ws.send(JSON.stringify({ type: 'kill' }));
          return;
        }
        if (modeRef.current.pty) {
          if (!modeRef.current.sigintSent) {
            modeRef.current.sigintSent = true;
            ws.send(JSON.stringify({ type: 'stdin', data: '\x03' }));
          } else {
            ws.send(JSON.stringify({ type: 'kill' }));
          }
        } else {
          ws.send(JSON.stringify({ type: 'kill' }));
        }
        return;
      }

      if (modeRef.current.pty) {
        ws.send(JSON.stringify({ type: 'stdin', data }));
        return;
      }

      // Pipe mode (Windows / non-PTY server fallback): filter raw ANSI cursor/arrow escape sequences
      const ESC = String.fromCharCode(0x1b);
      const cleanData = data
        .replace(new RegExp(`${ESC}\\[[0-9;?]*[ -/]*[@-~]`, 'g'), '')
        .replace(new RegExp(`${ESC}O[A-Za-z0-9]`, 'g'), '')
        .replace(new RegExp(`${ESC}[^${ESC}]?`, 'g'), '');
      for (let i = 0; i < cleanData.length; i += 1) {
        const ch = cleanData[i];
        if (ch === '\r' || ch === '\n') {
          // If CRLF sequence, skip duplicate LF
          if (ch === '\r' && i + 1 < cleanData.length && cleanData[i + 1] === '\n') {
            i += 1;
          }
          term.write('\r\n');
          ws.send(JSON.stringify({ type: 'stdin', data: `${modeRef.current.line}\n` }));
          modeRef.current.line = '';
        } else if (ch === '\x7f' || ch === '\x08') {
          if (modeRef.current.line) {
            const removed = modeRef.current.line.slice(-1);
            modeRef.current.line = modeRef.current.line.slice(0, -1);
            if (removed === '\t') {
              term.write('\b \b\b \b\b \b\b \b');
            } else {
              term.write('\b \b');
            }
          }
        } else if (ch === '\x04') {
          if (modeRef.current.line) {
            ws.send(JSON.stringify({ type: 'stdin', data: `${modeRef.current.line}\n` }));
            modeRef.current.line = '';
          }
          ws.send(JSON.stringify({ type: 'eof' }));
        } else if (ch === '\t') {
          modeRef.current.line += '\t';
          term.write('    ');
        } else if (ch >= ' ') {
          modeRef.current.line += ch;
          term.write(ch);
        }
      }
    });

    termRef.current = term;
    fitRef.current = fit;

    let roFrameId = null;
    const ro = new ResizeObserver(() => {
      if (roFrameId) cancelAnimationFrame(roFrameId);
      roFrameId = requestAnimationFrame(() => {
        roFrameId = null;
        try {
          if (!isMountedRef.current || !hostRef.current) return;
          if (hostRef.current.clientWidth <= 0 || hostRef.current.clientHeight <= 0) return;
          fit.fit();
          const ws = wsRef.current;
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'resize', cols: term.cols, rows: term.rows }));
          }
        } catch {
          /* ignore */
        }
      });
    });
    ro.observe(hostRef.current);

    return () => {
      isMountedRef.current = false;
      clearTimeout(fitTimer);
      if (stopFallbackTimerRef.current) clearTimeout(stopFallbackTimerRef.current);
      if (roFrameId) cancelAnimationFrame(roFrameId);
      if (animFrameRef.current) cancelAnimationFrame(animFrameRef.current);
      ro.disconnect();
      try {
        term.dispose();
      } catch {
        /* ignore */
      }
      try {
        if (wsRef.current) wsRef.current.close();
      } catch {
        /* ignore */
      }
    };
  }, []);

  const restRun = async (term, file) => {
    const fallbackFn = cfgRef.current.onRestFallback;
    if (fallbackFn) {
      await fallbackFn(term, file);
      return;
    }
    try {
      const res = await studentApi.run(file, '');
      if (!isMountedRef.current) return;
      if (res.stdout) term.write(res.stdout);
      if (res.stderr) term.write(`\x1b[31m${res.stderr}\x1b[0m`);
      term.writeln(`\r\n\x1b[${res.exit_code === 0 ? '32' : '31'}m[Process exited with code ${res.exit_code}${res.duration != null ? ` in ${res.duration}s` : ''}]\x1b[0m`);
      if (onDiagnostics) onDiagnostics(res.diagnostics || [], file);
    } catch (e) {
      if (!isMountedRef.current) return;
      term.writeln(`\r\n\x1b[31m[Execution Failed] ${e.message || 'Run error'}\x1b[0m`);
    }
  };

  const run = async (overrideEntry = null) => {
    const cfg = cfgRef.current;
    const activeEntry = overrideEntry || cfg.entryFile;
    const term = termRef.current;
    if (!term || !activeEntry || runningRef.current || runStartingRef.current || running || disabled) return;
    runStartingRef.current = true;
    stopRequestedRef.current = false;
    const thisRunId = ++runIdRef.current;
    if (stopFallbackTimerRef.current) {
      clearTimeout(stopFallbackTimerRef.current);
      stopFallbackTimerRef.current = null;
    }
    if (cfg.onRunOverride) {
      try {
        const handled = await cfg.onRunOverride(activeEntry, term);
        if (handled || stopRequestedRef.current || runIdRef.current !== thisRunId) {
          runStartingRef.current = false;
          return;
        }
      } catch (e) {
        runStartingRef.current = false;
        term.writeln(`\r\n\x1b[31m[RUN ERROR] ${e.message || 'Execution error'}\x1b[0m`);
        return;
      }
    }
    runStartingRef.current = false;
    setRun(true);
    try {
      if (onBeforeRun) await onBeforeRun();
    } catch (e) {
      if (stopRequestedRef.current || runIdRef.current !== thisRunId) {
        if (runIdRef.current === thisRunId) setRun(false);
        return;
      }
      term.writeln(`\r\n\x1b[31m[SAVE FAILED] ${e.message}\x1b[0m`);
      setRun(false);
      return;
    }
    if (stopRequestedRef.current || runIdRef.current !== thisRunId || !isMountedRef.current) {
      if (runIdRef.current === thisRunId && isMountedRef.current) setRun(false);
      return;
    }

    if (wsRef.current) {
      try { wsRef.current.close(); } catch { /* ignore */ }
      wsRef.current = null;
    }

    term.writeln(`\r\n\x1b[33m▶ ${activeEntry}\x1b[0m`);
    if (onDiagnostics) onDiagnostics([], activeEntry);
    modeRef.current = { pty: true, line: '', sigintSent: false };
    startedRef.current = false;
    restRunningRef.current = false;
    let opened = false;

    let ws;
    try {
      const tok = cfg.getToken ? cfg.getToken() : (tokens.student() || '');
      const extra = typeof cfg.wsParams === 'function' ? cfg.wsParams() : (cfg.wsParams || {});
      ws = new WebSocket(wsUrl(cfg.wsPath || '/ws/run', {
        token: tok,
        entry_file: activeEntry,
        cols: term.cols,
        rows: term.rows,
        ...extra,
      }));
    } catch {
      restRunningRef.current = true;
      restRun(term, activeEntry)
        .catch((e) => {
          if (isMountedRef.current) term.writeln(`\x1b[31m${e.message}\x1b[0m`);
        })
        .finally(() => {
          restRunningRef.current = false;
          if (isMountedRef.current) setRun(false);
        });
      return;
    }
    wsRef.current = ws;

    ws.onopen = () => {
      opened = true;
      if (cfg.getInitPayload) {
        try {
          const payload = cfg.getInitPayload(activeEntry);
          if (payload) ws.send(JSON.stringify({ type: 'init', ...payload }));
        } catch {
          /* ignore */
        }
      }
      if (termRef.current) termRef.current.focus();
    };

    ws.onmessage = (ev) => {
      let m;
      try {
        m = JSON.parse(ev.data);
      } catch {
        return;
      }
      if (m.type === 'stdout') {
        queueOutput(m.data);
      } else if (m.type === 'stderr') {
        queueOutput(`\x1b[31m${m.data}\x1b[0m`);
      } else if (m.type === 'status') {
        flushOutput();
        term.writeln(`\x1b[90m${m.data}\x1b[0m`);
      } else if (m.type === 'started') {
        startedRef.current = true;
        modeRef.current.pty = !!m.pty;
        if (m.interactive === false) {
          flushOutput();
          term.writeln('\x1b[90m(batch mode — full file execution)\x1b[0m');
        }
      } else if (m.type === 'compile_error') {
        flushOutput();
        term.writeln('\x1b[1;31m✖ Compilation failed\x1b[0m');
        term.write(`\x1b[31m${m.stderr || ''}\x1b[0m\r\n`);
        if (onDiagnostics) onDiagnostics(m.diagnostics || [], activeEntry);
      } else if (m.type === 'exit') {
        flushOutput();
        term.writeln(`\r\n\x1b[${m.exit_code === 0 ? '32' : '31'}m[Process exited with code ${m.exit_code}${m.duration != null ? ` in ${m.duration}s` : ''}]\x1b[0m`);
        if (m.diagnostics && m.diagnostics.length && onDiagnostics) onDiagnostics(m.diagnostics, activeEntry);
      } else if (m.type === 'error') {
        flushOutput();
        term.writeln(`\r\n\x1b[31m${m.data}\x1b[0m`);
      }
    };

    ws.onclose = () => {
      flushOutput();
      if (stopFallbackTimerRef.current) {
        clearTimeout(stopFallbackTimerRef.current);
        stopFallbackTimerRef.current = null;
      }
      if (wsRef.current === ws) wsRef.current = null;
      if (isMountedRef.current && !restRunningRef.current && runIdRef.current === thisRunId) setRun(false);
    };

    ws.onerror = async () => {
      flushOutput();
      if (stopRequestedRef.current || runIdRef.current !== thisRunId) {
        if (wsRef.current === ws) wsRef.current = null;
        if (isMountedRef.current && runIdRef.current === thisRunId) setRun(false);
        return;
      }
      if (!opened && !restRunningRef.current) {
        restRunningRef.current = true;
        try {
          await restRun(term, activeEntry);
        } catch (e) {
          if (isMountedRef.current) term.writeln(`\x1b[31m${e.message}\x1b[0m`);
        } finally {
          restRunningRef.current = false;
          if (isMountedRef.current && runIdRef.current === thisRunId) setRun(false);
        }
      }
    };
  };

  const stop = () => {
    stopRequestedRef.current = true;
    const activeRunId = runIdRef.current;
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      try {
        ws.send(JSON.stringify({ type: 'kill' }));
      } catch {
        /* ignore */
      }
      if (stopFallbackTimerRef.current) clearTimeout(stopFallbackTimerRef.current);
      stopFallbackTimerRef.current = setTimeout(() => {
        stopFallbackTimerRef.current = null;
        if (!isMountedRef.current || runIdRef.current !== activeRunId) return;
        try {
          if (wsRef.current === ws) ws.close();
        } catch {
          /* ignore */
        }
        if (wsRef.current === ws) wsRef.current = null;
        setRun(false);
      }, 1500);
      return;
    }
    if (ws) {
      try { ws.close(); } catch { /* ignore */ }
      wsRef.current = null;
    }
    restRunningRef.current = false;
    setRun(false);
  };
  useEffect(() => {
    runRef.current = run;
  });

  const [copied, setCopied] = useState(false);
  const copyTimerRef = useRef(null);

  useEffect(() => () => {
    if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
  }, []);

  const copyOutput = async () => {
    const term = termRef.current;
    if (!term) return;
    let text = term.getSelection();
    if (!text) {
      const buffer = term.buffer.active;
      const lines = [];
      for (let i = 0; i < buffer.length; i++) {
        const line = buffer.getLine(i);
        if (line) lines.push(line.translateToString(true));
      }
      while (lines.length && !lines[lines.length - 1].trim()) {
        lines.pop();
      }
      text = lines.join('\n');
    }
    if (text) {
      let ok = false;
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(text);
          ok = true;
        }
      } catch {
        /* fallback below */
      }
      if (!ok) {
        try {
          const ta = document.createElement('textarea');
          ta.value = text;
          ta.style.position = 'fixed';
          ta.style.opacity = '0';
          document.body.appendChild(ta);
          ta.select();
          ok = document.execCommand('copy');
          document.body.removeChild(ta);
        } catch {
          /* ignore */
        }
      }
      if (ok && isMountedRef.current) {
        setCopied(true);
        if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
        copyTimerRef.current = setTimeout(() => {
          if (isMountedRef.current) setCopied(false);
        }, 2000);
      }
    }
  };

  const clear = () => {
    outputQueueRef.current = [];
    if (termRef.current) termRef.current.clear();
  };

  useImperativeHandle(ref, () => ({
    run,
    stop,
    clear,
    copyOutput,
    write: (t) => {
      if (termRef.current) termRef.current.writeln(t);
    },
  }));

  return (
    <div
      className="term"
      onKeyDown={(e) => {
        if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && entryFile && !disabled && !running) {
          e.preventDefault();
          run();
        }
      }}
    >
      <div className="term-head">
        <span><TerminalIcon size={14} color="#38bdf8" /> {title} {entryFile ? <em>— {entryFile}</em> : null}</span>
        <div style={{ display: 'flex', gap: '6px', alignItems: 'center' }}>
          {running ? (
            <button className="stu-mini danger" onClick={stop} title="Stop process (Ctrl+C)"><Square size={12} /> Stop</button>
          ) : (
            <button className="stu-mini success" onClick={() => run()} disabled={!entryFile || disabled} title={`Run active file (${isMac() ? 'Cmd' : 'Ctrl'}+Enter)`}><Play size={12} /> Run</button>
          )}
          <button className="stu-mini" onClick={copyOutput} title="Copy terminal output to clipboard">
            {copied ? <Check size={12} color="#4ade80" /> : <Copy size={12} />} {copied ? 'Copied' : 'Copy'}
          </button>
          <button className="stu-mini" onClick={clear} title="Clear terminal"><Trash2 size={12} /> Clear</button>
        </div>
      </div>
      <div ref={hostRef} className="term-body" />
    </div>
  );
});

export default TerminalPanel;
