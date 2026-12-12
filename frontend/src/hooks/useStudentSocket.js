import { useEffect, useRef, useState, useCallback } from 'react';
import { tokens, wsUrl } from '../services/api';
import { isExamFullscreen } from '../utils/kioskFullscreen';

/**
 * High-resilience student WebSocket hook.
 * Handles:
 * - Realtime connection to /ws/student
 * - Self-healing exponential backoff reconnection
 * - 5s heartbeat keepalive with active focus/fullscreen telemetry
 * - Zero-leak cleanup on unmount
 */
export default function useStudentSocket({ enabled = true, onMessage }) {
  const [connected, setConnected] = useState(false);
  const wsRef = useRef(null);
  const onMessageRef = useRef(onMessage);

  useEffect(() => {
    onMessageRef.current = onMessage;
  }, [onMessage]);

  useEffect(() => {
    if (!enabled || !tokens.student()) return undefined;

    let closedByUs = false;
    let retry = 0;
    let hbTimer = null;
    let reconnectTimer = null;

    const connect = () => {
      const token = tokens.student();
      if (!token) return;
      const ws = new WebSocket(wsUrl('/ws/student', { token }));
      wsRef.current = ws;

      ws.onopen = () => {
        if (wsRef.current !== ws) {
          try { ws.close(); } catch { /* ignore */ }
          return;
        }
        retry = 0;
        setConnected(true);
        hbTimer = setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            try {
              ws.send(JSON.stringify({
                type: 'hb',
                visible: !document.hidden,
                focus: document.hasFocus(),
                fs: isExamFullscreen(),
              }));
            } catch {
              /* ignore */
            }
          }
        }, 5000);
      };

      ws.onmessage = (ev) => {
        let msg;
        try {
          msg = JSON.parse(ev.data);
        } catch {
          return;
        }
        if (onMessageRef.current) {
          onMessageRef.current(msg);
        }
      };

      ws.onclose = (ev) => {
        if (wsRef.current !== ws) return;
        setConnected(false);
        clearInterval(hbTimer);
        if (closedByUs) return;
        if (ev?.code === 1008 && ev?.reason && /revok|unauthor|expir|invalid|session/i.test(ev.reason)) {
          window.dispatchEvent(new CustomEvent('uai:student-unauthorized', {
            detail: ev.reason,
          }));
          return;
        }
        retry += 1;
        reconnectTimer = setTimeout(connect, Math.min(8000, 800 * retry));
      };

      ws.onerror = () => {
        try {
          ws.close();
        } catch {
          /* ignore */
        }
      };
    };

    connect();

    return () => {
      closedByUs = true;
      setConnected(false);
      clearInterval(hbTimer);
      clearTimeout(reconnectTimer);
      try {
        if (wsRef.current) wsRef.current.close();
      } catch {
        /* ignore */
      }
    };
  }, [enabled]);

  const send = useCallback((data) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      try {
        ws.send(typeof data === 'string' ? data : JSON.stringify(data));
        return true;
      } catch {
        return false;
      }
    }
    return false;
  }, []);

  return { connected, send, wsRef };
}
