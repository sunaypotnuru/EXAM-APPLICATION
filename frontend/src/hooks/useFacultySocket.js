import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { tokens, wsUrl } from '../services/api';

export const LiveContext = createContext({ connected: false, subscribe: () => () => {}, feed: [] });
export const useLive = () => useContext(LiveContext);

/**
 * One WebSocket per faculty tab. Components subscribe to events
 * (telemetry, presence, candidate_changed, submission, slot_changed, evaluation).
 */
export default function useFacultySocket(enabled) {
  const [connected, setConnected] = useState(false);
  const [feed, setFeed] = useState([]);
  const subs = useRef(new Set());

  const subscribe = useCallback((fn) => {
    subs.current.add(fn);
    return () => subs.current.delete(fn);
  }, []);

  useEffect(() => {
    if (!enabled) return undefined;
    let stop = false;
    let ws = null;
    let retry = 0;
    let ping = null;
    let timer = null;
    const connect = () => {
      const sock = new WebSocket(wsUrl('/ws/faculty', { token: tokens.faculty() || '' }));
      ws = sock;
      sock.onopen = () => {
        if (ws !== sock) return;
        retry = 0;
        setConnected(true);
        ping = setInterval(() => {
          if (sock.readyState === 1) {
            try { sock.send(JSON.stringify({ type: 'ping' })); } catch { /* ignore */ }
          }
        }, 20000);
      };
      sock.onmessage = (ev) => {
        if (ws !== sock) return;
        let m; try { m = JSON.parse(ev.data); } catch { return; }
        if (m.event === 'auth_error') {
          stop = true;
          clearInterval(ping);
          try { sock.close(); } catch { /* ignore */ }
          window.dispatchEvent(new CustomEvent('uai:faculty-unauthorized', { detail: m.detail }));
          return;
        }
        if (m.event === 'telemetry' && m.telemetry) {
          const t = m.telemetry.slot_id || !m.slot_id
            ? m.telemetry
            : { ...m.telemetry, slot_id: m.slot_id };
          if (t.severity !== 'INFO' || Number(t.points || 0) > 0 || t.is_anomaly) {
            setFeed((f) => [t, ...f].slice(0, 800));
          }
        }
        if (m.event === 'slot_changed' && (m.status === 'DELETED' || m.deleted) && m.slot_id) {
          setFeed((f) => f.filter((t) => t.slot_id !== m.slot_id));
        }
        subs.current.forEach((fn) => { try { fn(m); } catch { /* ignore */ } });
      };
      sock.onclose = (ev) => {
        if (ws !== sock) return;
        setConnected(false);
        clearInterval(ping);
        if (ev?.code === 1008 && ev?.reason && /revok|unauthor|expir|invalid|session/i.test(ev.reason)) {
          stop = true;
          window.dispatchEvent(new CustomEvent('uai:faculty-unauthorized', { detail: ev.reason }));
          return;
        }
        if (stop) return;
        retry += 1;
        timer = setTimeout(connect, Math.min(10000, 1000 * retry));
      };
      sock.onerror = () => { try { sock.close(); } catch { /* ignore */ } };
    };
    connect();
    return () => {
      stop = true;
      setConnected(false);
      clearInterval(ping);
      clearTimeout(timer);
      try {
        if (ws) ws.close();
      } catch { /* ignore */ }
    };
  }, [enabled]);

  return useMemo(() => ({ connected, subscribe, feed, setFeed }), [connected, subscribe, feed]);
}

/** Subscribe to live events inside a component. */
export function useLiveEvent(handler, deps = []) {
  const { subscribe } = useLive();
  const h = useRef(handler);
  useEffect(() => {
    h.current = handler;
  });
  useEffect(() => subscribe((m) => {
    if (h.current) h.current(m);
  }), [subscribe, ...deps]); // eslint-disable-line react-hooks/exhaustive-deps
}
