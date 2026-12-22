import React, { useMemo, useState, useRef, useEffect } from 'react';
import {
  Globe,
  RefreshCw,
  X,
  Monitor,
  Laptop,
  Tablet,
  Smartphone,
  Maximize2,
  Lock,
} from 'lucide-react';
import { bundle } from '../../services/webviewUtils';
import { studentApi } from '../../services/api';

const VIEWPORTS = {
  responsive: { id: 'responsive', label: 'Full', icon: Monitor, width: null, height: null },
  laptop: { id: 'laptop', label: 'Laptop 1366×768 (Chrome)', icon: Laptop, width: 1366, height: 768 },
  desktop: { id: 'desktop', label: 'Desktop 1440×900', icon: Maximize2, width: 1440, height: 900 },
  tablet: { id: 'tablet', label: 'Tablet 768×1024', icon: Tablet, width: 768, height: 1024 },
  mobile: { id: 'mobile', label: 'Mobile 375×667', icon: Smartphone, width: 375, height: 667 },
};

export default function WebviewPreview({ htmlContent, files, activeFile = 'index.html', onClose, theme = 'light', enableArtifacts = true }) {
  const [key, setKey] = useState(0);
  const [preset, setPreset] = useState('responsive');
  const [containerSize, setContainerSize] = useState({ width: 800, height: 600 });
  const [consoleLogs, setConsoleLogs] = useState([]);
  const [showConsole, setShowConsole] = useState(false);
  const containerRef = useRef(null);
  const iframeRef = useRef(null);
  const isDark = theme === 'dark';

  useEffect(() => {
    const onMsg = (e) => {
      if (iframeRef.current && e.source !== iframeRef.current.contentWindow) return;
      if (e?.data?.type === '__uai_preview_console') {
        const lvl = e.data.level || 'log';
        setConsoleLogs((prev) => [...prev.slice(-99), { level: lvl, text: String(e.data.text || ''), id: Date.now() + Math.random() }]);
        if (lvl === 'error') setShowConsole(true);
      }
    };
    window.addEventListener('message', onMsg);
    return () => window.removeEventListener('message', onMsg);
  }, []);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const { width, height } = entry.contentRect;
        if (width > 0 && height > 0) {
          setContainerSize({ width, height });
        }
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const [imageBlobMap, setImageBlobMap] = useState({});
  const blobUrlsRef = useRef({});

  const referencedImgsKey = useMemo(() => {
    const imgs = [];
    const resolveAssetPath = (rawRef) => {
      const cleanRef = String(rawRef || '').split(/[?#]/)[0].trim();
      if (!cleanRef) return '';
      if (cleanRef.startsWith('/')) return cleanRef.replace(/^\/+/, '');
      const baseParts = String(activeFile || '').replace(/^\/+/, '').split('/');
      baseParts.pop();
      const combined = cleanRef.startsWith('./')
        ? [...baseParts, ...cleanRef.slice(2).split('/')]
        : [...baseParts, ...cleanRef.split('/')];
      const norm = [];
      for (const seg of combined) {
        if (!seg || seg === '.') continue;
        if (seg === '..') {
          if (norm.length) norm.pop();
        } else {
          norm.push(seg);
        }
      }
      return norm.join('/');
    };
    const collect = (text, re) => {
      let m;
      while ((m = re.exec(text || '')) !== null) {
        const k = resolveAssetPath(m[2] ?? m[1] ?? '');
        if (k && !imgs.includes(k)) imgs.push(k);
      }
    };
    collect(htmlContent, /<img[^>]+src=["']([^"':]+(?:\.png|\.jpg|\.jpeg|\.svg|\.gif|\.webp|\.bmp)(?:[?#][^"']*)?)["']/gi);
    collect(htmlContent, /url\(\s*(['"]?)([^'"():]+(?:\.png|\.jpg|\.jpeg|\.svg|\.gif|\.webp|\.bmp)(?:[?#][^'"()]*)?)\1\s*\)/gi);
    Object.entries(files || {}).forEach(([fp, fc]) => {
      if (/\.css$/i.test(fp) && typeof fc === 'string') {
        collect(fc, /url\(\s*(['"]?)([^'"():]+(?:\.png|\.jpg|\.jpeg|\.svg|\.gif|\.webp|\.bmp)(?:[?#][^'"()]*)?)\1\s*\)/gi);
      }
    });
    return imgs.sort().join('\0');
  }, [htmlContent, files, activeFile]);

  useEffect(() => {
    return () => {
      Object.values(blobUrlsRef.current).forEach((u) => window.URL.revokeObjectURL(u));
      blobUrlsRef.current = {};
    };
  }, []);

  useEffect(() => {
    let alive = true;
    const ac = new AbortController();
    const stagedUrls = [];
    if (!referencedImgsKey || !enableArtifacts) {
      Promise.resolve().then(() => {
        if (!alive) return;
        const prev = blobUrlsRef.current;
        blobUrlsRef.current = {};
        if (Object.keys(prev).length) {
          setImageBlobMap({});
          Object.values(prev).forEach((u) => window.URL.revokeObjectURL(u));
        }
      });
      return () => { alive = false; };
    }
    const imgs = referencedImgsKey.split('\0');
    Promise.all(
      imgs.map(async (k) => {
        try {
          const url = await studentApi.fetchArtifactBlobUrl(k, String(key), ac.signal);
          stagedUrls.push(url);
          return [k, url];
        } catch {
          return null;
        }
      })
    ).then((pairs) => {
      if (!alive) {
        stagedUrls.forEach((u) => window.URL.revokeObjectURL(u));
        return;
      }
      const next = {};
      pairs.forEach((p) => { if (p) next[p[0]] = p[1]; });
      const prev = blobUrlsRef.current;
      blobUrlsRef.current = next;
      setImageBlobMap(next);
      Object.values(prev).forEach((u) => window.URL.revokeObjectURL(u));
    });
    return () => {
      alive = false;
      ac.abort();
    };
  }, [referencedImgsKey, key, enableArtifacts]);

  const [debouncedState, setDebouncedState] = useState(() => ({ html: htmlContent || '', files: files || {} }));
  useEffect(() => {
    const t = setTimeout(() => setDebouncedState({ html: htmlContent || '', files: files || {} }), 240);
    return () => clearTimeout(t);
  }, [htmlContent, files]);

  const doc = useMemo(() => {
    // Re-bundle when key or debounced content/files change
    void key;
    return bundle(debouncedState.html, debouncedState.files, theme, activeFile, referencedImgsKey ? imageBlobMap : {});
  }, [debouncedState, key, theme, activeFile, referencedImgsKey, imageBlobMap]);

  const currentVp = VIEWPORTS[preset] || VIEWPORTS.responsive;
  const isFixed = currentVp.width !== null;

  // Calculate dynamic scale factor so fixed devices never overflow preview pane
  let scale = 1;
  if (isFixed) {
    const availW = Math.max(100, containerSize.width - 32);
    const availH = Math.max(100, containerSize.height - 32);
    const scaleW = availW / currentVp.width;
    const scaleH = availH / currentVp.height;
    scale = Math.min(1, Math.min(scaleW, scaleH));
  }

  return (
    <div
      className="preview"
      style={{
        display: 'flex',
        flexDirection: 'column',
        flex: 1,
        width: '100%',
        minWidth: 0,
        height: '100%',
        backgroundColor: isDark ? '#131421' : '#f8fafc',
        color: isDark ? '#e2e8f0' : '#0f172a',
        overflow: 'hidden',
        borderLeft: isDark ? '1px solid #232541' : '1px solid #cbd5e1',
      }}
    >
      {/* Top Header Bar */}
      <div
        className="preview-head"
        style={{
          height: '38px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '0 10px',
          backgroundColor: isDark ? '#1b1c31' : '#ffffff',
          borderBottom: isDark ? '1px solid #232541' : '1px solid #cbd5e1',
          fontSize: '12px',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <Globe size={14} color="#00e8c6" />
          <span style={{ fontWeight: 700, color: isDark ? '#f1f5f9' : '#0f172a', letterSpacing: '0.03em' }}>PREVIEW</span>
          <span
            style={{
              fontSize: '10px',
              backgroundColor: isDark ? '#232541' : '#e0f2fe',
              color: isDark ? '#00e8c6' : '#0284c7',
              padding: '2px 6px',
              borderRadius: '4px',
              fontWeight: 600,
            }}
          >
            sandboxed
          </span>
        </div>

        {/* Viewport Selector Toolbar */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            backgroundColor: isDark ? '#131421' : '#f1f5f9',
            padding: '2px',
            borderRadius: '6px',
            border: isDark ? '1px solid #232541' : '1px solid #cbd5e1',
            gap: '2px',
          }}
        >
          {Object.values(VIEWPORTS).map((vp) => {
            const Icon = vp.icon;
            const active = preset === vp.id;
            return (
              <button
                key={vp.id}
                onClick={() => setPreset(vp.id)}
                title={vp.label}
                style={{
                  background: active ? (isDark ? '#232541' : '#ffffff') : 'transparent',
                  color: active ? (isDark ? '#00e8c6' : '#0284c7') : (isDark ? '#94a3b8' : '#64748b'),
                  border: 'none',
                  borderRadius: '4px',
                  padding: '3px 7px',
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '4px',
                  fontSize: '11px',
                  fontWeight: active ? 600 : 400,
                  boxShadow: active && !isDark ? '0 1px 2px rgba(0,0,0,0.06)' : 'none',
                  transition: 'all 0.15s ease',
                }}
              >
                <Icon size={13} />
                <span className="vp-label">{vp.id === 'responsive' ? 'Full' : vp.id === 'laptop' ? 'Chrome' : vp.id}</span>
              </button>
            );
          })}
        </div>

        {/* Action Controls */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
          <button
            type="button"
            onClick={() => setShowConsole((s) => !s)}
            title="Toggle Browser Console Output"
            style={{
              background: showConsole ? (isDark ? '#312e81' : '#e0f2fe') : (isDark ? '#232541' : '#ffffff'),
              border: isDark ? '1px solid #32365c' : '1px solid #cbd5e1',
              color: consoleLogs.some((l) => l.level === 'error') ? '#ef4444' : (isDark ? '#94a3b8' : '#334155'),
              padding: '4px 8px',
              borderRadius: '4px',
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              gap: '4px',
              fontSize: '11px',
              fontWeight: 600,
            }}
          >
            Console{consoleLogs.length > 0 ? ` (${consoleLogs.length})` : ''}
          </button>
          <button
            onClick={() => { setConsoleLogs([]); setKey((k) => k + 1); }}
            title="Reload Preview"
            style={{
              background: isDark ? '#232541' : '#ffffff',
              border: isDark ? '1px solid #32365c' : '1px solid #cbd5e1',
              color: isDark ? '#94a3b8' : '#334155',
              padding: '4px 8px',
              borderRadius: '4px',
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              gap: '4px',
              fontSize: '11px',
            }}
          >
            <RefreshCw size={12} /> Reload
          </button>
          <button
            onClick={onClose}
            title="Close Preview"
            style={{
              background: 'transparent',
              border: 'none',
              color: isDark ? '#64748b' : '#94a3b8',
              padding: '4px',
              borderRadius: '4px',
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
            }}
          >
            <X size={15} />
          </button>
        </div>
      </div>

      {/* Simulated Chrome Address Bar */}
      <div
        style={{
          height: '28px',
          backgroundColor: isDark ? '#17182b' : '#f1f5f9',
          borderBottom: isDark ? '1px solid #232541' : '1px solid #cbd5e1',
          display: 'flex',
          alignItems: 'center',
          padding: '0 12px',
          fontSize: '11px',
          color: isDark ? '#64748b' : '#64748b',
          gap: '8px',
        }}
      >
        <Lock size={11} color="#00e8c6" style={{ flexShrink: 0 }} />
        <span
          title={`http://localhost:3000/${activeFile || 'index.html'}`}
          style={{
            color: isDark ? '#94a3b8' : '#334155',
            fontFamily: "'JetBrains Mono', Consolas, monospace",
            minWidth: 0,
            flex: 1,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          http://localhost:3000/{activeFile || 'index.html'}
        </span>
        {isFixed && (
          <span style={{ marginLeft: 'auto', fontSize: '10px', color: isDark ? '#64748b' : '#94a3b8' }}>
            {currentVp.width} × {currentVp.height} px {scale < 1 ? `(${Math.round(scale * 100)}%)` : ''}
          </span>
        )}
      </div>

      {/* Main Viewport Container */}
      <div
        ref={containerRef}
        style={{
          flex: 1,
          overflow: 'auto',
          display: 'flex',
          alignItems: isFixed ? 'flex-start' : 'stretch',
          justifyContent: isFixed ? 'center' : 'stretch',
          backgroundColor: isFixed ? (isDark ? '#0e0f19' : '#e2e8f0') : (isDark ? '#131421' : '#ffffff'),
          padding: isFixed ? '16px' : '0',
          position: 'relative',
        }}
      >
        {!isFixed ? (
          <iframe
            ref={iframeRef}
            key={key}
            title="HTML Preview"
            sandbox="allow-scripts allow-modals allow-forms"
            srcDoc={doc || `<p style="font-family:sans-serif;color:${isDark ? '#94a3b8' : '#64748b'};padding:20px;text-align:center;">Your webpage will render here.</p>`}
            style={{
              width: '100%',
              height: '100%',
              border: 'none',
              backgroundColor: isDark ? '#131421' : '#ffffff',
            }}
          />
        ) : (
          <div
            style={{
              width: `${currentVp.width}px`,
              height: `${currentVp.height}px`,
              transform: `scale(${scale})`,
              transformOrigin: 'top center',
              boxShadow: isDark ? '0 20px 40px -15px rgba(0, 0, 0, 0.8), 0 0 0 1px #32365c' : '0 20px 40px -15px rgba(0, 0, 0, 0.15), 0 0 0 1px #cbd5e1',
              borderRadius: '8px',
              overflow: 'hidden',
              backgroundColor: isDark ? '#131421' : '#ffffff',
              flexShrink: 0,
            }}
          >
            <iframe
              ref={iframeRef}
              key={key}
              title="HTML Preview Device"
              sandbox="allow-scripts allow-modals allow-forms"
              srcDoc={doc || `<p style="font-family:sans-serif;color:${isDark ? '#94a3b8' : '#64748b'};padding:20px;text-align:center;">Your webpage will render here.</p>`}
              style={{
                width: '100%',
                height: '100%',
                border: 'none',
                backgroundColor: isDark ? '#131421' : '#ffffff',
              }}
            />
          </div>
        )}
      </div>
      {showConsole && (
        <div
          style={{
            height: 130,
            borderTop: isDark ? '1px solid #32365c' : '1px solid #cbd5e1',
            backgroundColor: isDark ? '#0b0d17' : '#f8fafc',
            display: 'flex',
            flexDirection: 'column',
            fontSize: '12px',
            flexShrink: 0,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '4px 10px', borderBottom: isDark ? '1px solid #1e2238' : '1px solid #e2e8f0', fontWeight: 700, fontSize: '11px' }}>
            <span>Preview Console ({consoleLogs.length})</span>
            <button type="button" onClick={() => setConsoleLogs([])} style={{ background: 'none', border: 'none', color: '#38bdf8', cursor: 'pointer', fontSize: '11px' }}>Clear</button>
          </div>
          <div style={{ flex: 1, overflowY: 'auto', padding: '4px 10px', fontFamily: 'ui-monospace, monospace' }}>
            {consoleLogs.length === 0 ? (
              <div style={{ color: '#64748b', fontStyle: 'italic' }}>No console messages yet. Use console.log() in your script.</div>
            ) : consoleLogs.map((entry) => (
              <div
                key={entry.id}
                style={{
                  padding: '2px 0',
                  color: entry.level === 'error' ? '#ef4444' : entry.level === 'warn' ? '#f59e0b' : (isDark ? '#e2e8f0' : '#0f172a'),
                  whiteSpace: 'pre-wrap',
                  wordBreak: 'break-word',
                }}
              >
                [{entry.level}] {entry.text}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
