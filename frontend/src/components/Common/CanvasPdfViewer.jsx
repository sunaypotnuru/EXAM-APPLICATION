import React, { useEffect, useRef, useState } from 'react';
import * as pdfjsLib from 'pdfjs-dist';
import pdfWorkerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
import { ZoomIn, ZoomOut } from 'lucide-react';

pdfjsLib.GlobalWorkerOptions.workerSrc = pdfWorkerUrl;

/**
 * Offline-safe PDF renderer backed by bundled pdfjs-dist canvas rendering.
 * Never depends on external CDNs or native OS browser PDF plugins, with
 * an automatic iframe fallback if canvas decoding fails.
 */
export default function CanvasPdfViewer({ src, title = 'PDF Document', theme = 'light', minHeight = 200 }) {
  const containerRef = useRef(null);
  const [state, setState] = useState({ pdfDoc: null, numPages: 0, loading: true, fallbackIframe: false, forSrc: '' });
  const [zoom, setZoom] = useState(1.1);
  const [containerWidth, setContainerWidth] = useState(640);
  const isDark = theme === 'dark';
  const pdfDoc = state.forSrc === src ? state.pdfDoc : null;
  const numPages = state.forSrc === src ? state.numPages : 0;
  const loading = state.forSrc === src ? state.loading : Boolean(src);
  const fallbackIframe = state.forSrc === src ? state.fallbackIframe : false;

  useEffect(() => {
    const el = containerRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const w = Math.floor(entry.contentRect.width);
        if (w > 120) setContainerWidth(w);
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    if (!src) return undefined;
    let alive = true;
    let loadedDoc = null;
    const ac = new AbortController();

    (async () => {
      try {
        const resp = await fetch(src, { signal: ac.signal });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const buf = await resp.arrayBuffer();
        if (!alive) return;
        const task = pdfjsLib.getDocument({ data: new Uint8Array(buf) });
        loadedDoc = await task.promise;
        if (!alive) {
          loadedDoc.destroy().catch(() => {});
          return;
        }
        setState({ pdfDoc: loadedDoc, numPages: loadedDoc.numPages || 0, loading: false, fallbackIframe: false, forSrc: src });
      } catch (err) {
        if (!alive || err?.name === 'AbortError') return;
        setState({ pdfDoc: null, numPages: 0, loading: false, fallbackIframe: true, forSrc: src });
      }
    })();

    return () => {
      alive = false;
      ac.abort();
      if (loadedDoc) {
        loadedDoc.destroy().catch(() => {});
      }
    };
  }, [src]);

  useEffect(() => {
    const host = containerRef.current;
    if (!pdfDoc || !numPages || !host) return undefined;
    let cancelled = false;
    const activeTasks = [];

    (async () => {
      const availW = Math.max(240, (containerWidth || host.clientWidth || 640) - 36);
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      for (let pageNo = 1; pageNo <= numPages; pageNo += 1) {
        if (cancelled) return;
        const canvas = host.querySelector(`canvas[data-pdf-page="${pageNo}"]`);
        if (!canvas) continue;
        try {
          const page = await pdfDoc.getPage(pageNo);
          if (cancelled) return;
          const baseVp = page.getViewport({ scale: 1 });
          const fitScale = availW / Math.max(1, baseVp.width);
          const cssScale = Math.max(0.4, Math.min(3.0, fitScale * zoom));
          const vp = page.getViewport({ scale: cssScale });
          canvas.width = Math.max(1, Math.floor(vp.width * dpr));
          canvas.height = Math.max(1, Math.floor(vp.height * dpr));
          canvas.style.width = `${Math.floor(vp.width)}px`;
          canvas.style.height = `${Math.floor(vp.height)}px`;
          const ctx = canvas.getContext('2d');
          if (!ctx) continue;
          ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
          const renderTask = page.render({ canvasContext: ctx, viewport: vp });
          activeTasks.push(renderTask);
          await renderTask.promise;
        } catch {
          /* ignore cancelled render */
        }
      }
    })();

    return () => {
      cancelled = true;
      activeTasks.forEach((t) => {
        try { t.cancel(); } catch { /* ignore */ }
      });
    };
  }, [pdfDoc, numPages, zoom, containerWidth]);

  if (fallbackIframe && src) {
    return (
      <iframe
        src={`${src}#toolbar=0&navpanes=0&scrollbar=1`}
        title={title}
        style={{ width: '100%', flex: 1, minHeight, border: 'none', borderRadius: 6, background: '#fff' }}
      />
    );
  }

  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        width: '100%',
        flex: 1,
        minHeight,
        border: `1px solid ${isDark ? '#232541' : '#cbd5e1'}`,
        borderRadius: 6,
        overflow: 'hidden',
        background: isDark ? '#0f172a' : '#e2e8f0',
      }}
    >
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '4px 10px',
          fontSize: '11px',
          background: isDark ? '#1b1c31' : '#f8fafc',
          borderBottom: `1px solid ${isDark ? '#232541' : '#cbd5e1'}`,
          color: isDark ? '#cbd5e1' : '#334155',
          gap: 8,
        }}
      >
        <span>{loading ? 'Rendering PDF…' : `${numPages} page${numPages === 1 ? '' : 's'}`}</span>
        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <button
            type="button"
            onClick={() => setZoom((z) => Math.max(0.6, Number((z - 0.15).toFixed(2))))}
            title="Zoom out PDF"
            style={{ background: 'transparent', border: 'none', cursor: 'pointer', color: 'inherit', display: 'inline-flex', alignItems: 'center', padding: 2 }}
          >
            <ZoomOut size={13} />
          </button>
          <span style={{ minWidth: 38, textAlign: 'center', fontWeight: 600 }}>{Math.round(zoom * 100)}%</span>
          <button
            type="button"
            onClick={() => setZoom((z) => Math.min(2.2, Number((z + 0.15).toFixed(2))))}
            title="Zoom in PDF"
            style={{ background: 'transparent', border: 'none', cursor: 'pointer', color: 'inherit', display: 'inline-flex', alignItems: 'center', padding: 2 }}
          >
            <ZoomIn size={13} />
          </button>
        </div>
      </div>
      <div
        ref={containerRef}
        style={{
          flex: 1,
          overflowY: 'auto',
          overflowX: 'auto',
          padding: '12px',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          gap: '12px',
        }}
      >
        {loading && !numPages && (
          <div style={{ padding: 20, fontSize: '.84rem', opacity: 0.8 }}>Loading PDF document…</div>
        )}
        {Array.from({ length: numPages }, (_, i) => i + 1).map((pageNo) => (
          <canvas
            key={pageNo}
            data-pdf-page={pageNo}
            style={{
              background: '#ffffff',
              boxShadow: '0 2px 10px rgba(15, 23, 42, 0.22)',
              borderRadius: 4,
              maxWidth: 'none',
            }}
          />
        ))}
      </div>
    </div>
  );
}
