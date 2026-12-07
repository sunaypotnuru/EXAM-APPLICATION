import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ToastCtx } from './facultyUtils';

export function ToastProvider({ children }) {
  const [items, setItems] = useState([]);
  const timersRef = useRef(new Set());

  useEffect(() => {
    const timers = timersRef.current;
    return () => {
      timers.forEach(clearTimeout);
      timers.clear();
    };
  }, []);

  const push = useCallback((text, kind = 'info', ttl = 5000) => {
    let id;
    try {
      id = (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function')
        ? crypto.randomUUID()
        : `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
    } catch {
      id = `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
    }
    setItems((x) => [...x.slice(-4), { id, text, kind }]);
    const timer = setTimeout(() => {
      timersRef.current.delete(timer);
      setItems((x) => x.filter((i) => i.id !== id));
    }, ttl);
    timersRef.current.add(timer);
  }, []);

  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="f-toasts">
        {items.map((t) => (
          <div key={t.id} className={`f-toast ${t.kind}`} onClick={() => setItems((x) => x.filter((i) => i.id !== t.id))}>
            {t.text}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}
