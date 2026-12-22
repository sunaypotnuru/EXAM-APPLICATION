import React, { useState, useRef, useEffect } from 'react';
import { FileText, Download, Maximize2, Minimize2, RefreshCw, Shield } from 'lucide-react';
import { studentApi } from '../../services/api';
import CanvasPdfViewer from '../Common/CanvasPdfViewer';

export default function PdfViewer({ filePath, fileInfo, theme = 'light' }) {
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [blobUrl, setBlobUrl] = useState('');
  const [error, setError] = useState('');
  const containerRef = useRef(null);
  const prevUrlRef = useRef('');

  useEffect(() => {
    let revoked = false;
    const ac = new AbortController();
    studentApi.fetchArtifactBlobUrl(filePath, `${fileInfo?.updated_at || ''}-${reloadKey}`, ac.signal)
      .then((url) => {
        if (revoked) {
          window.URL.revokeObjectURL(url);
          return;
        }
        if (prevUrlRef.current && prevUrlRef.current !== url) {
          window.URL.revokeObjectURL(prevUrlRef.current);
        }
        prevUrlRef.current = url;
        setError('');
        setBlobUrl(url);
      })
      .catch((err) => {
        if (!revoked && err?.name !== 'AbortError') {
          setError(err?.message || 'Failed to load PDF document.');
        }
      });
    return () => {
      revoked = true;
      ac.abort();
    };
  }, [filePath, fileInfo?.updated_at, reloadKey]);

  useEffect(() => () => {
    if (prevUrlRef.current) {
      window.URL.revokeObjectURL(prevUrlRef.current);
      prevUrlRef.current = '';
    }
  }, []);

  useEffect(() => {
    const closeFs = () => setIsFullscreen(false);
    window.addEventListener('uai:close-fullscreen-preview', closeFs);
    return () => window.removeEventListener('uai:close-fullscreen-preview', closeFs);
  }, []);

  const isDark = theme === 'dark';
  const fileName = filePath ? filePath.split('/').pop() : 'document.pdf';

  const toggleFullscreen = () => {
    setIsFullscreen((v) => !v);
  };

  const handleDownload = () => {
    studentApi.downloadArtifact(filePath, fileName).catch(() => {});
  };

  const handleReload = () => {
    setReloadKey((k) => k + 1);
  };

  return (
    <div
      ref={containerRef}
      className="pdf-viewer-container"
      style={{
        display: 'flex',
        flexDirection: 'column',
        width: '100%',
        height: '100%',
        backgroundColor: isDark ? '#131421' : '#f8fafc',
        color: isDark ? '#e2e8f0' : '#0f172a',
        overflow: 'hidden',
        ...(isFullscreen
          ? { position: 'fixed', inset: 0, zIndex: 8000 }
          : { position: 'relative' }),
      }}
    >
      {/* Top Toolbar */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '8px 16px',
          backgroundColor: isDark ? '#1b1c31' : '#ffffff',
          borderBottom: `1px solid ${isDark ? '#232541' : '#e2e8f0'}`,
          fontSize: '13px',
          zIndex: 10,
          boxShadow: isDark ? '0 1px 3px rgba(0,0,0,0.4)' : '0 1px 3px rgba(0,0,0,0.05)',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px', minWidth: 0, flex: 1 }}>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              width: '26px',
              height: '26px',
              borderRadius: '6px',
              backgroundColor: 'rgba(239, 68, 68, 0.15)',
              color: '#ef4444',
              flexShrink: 0,
            }}
          >
            <FileText size={16} />
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', minWidth: 0, flex: 1 }}>
            <span title={fileName} style={{ fontWeight: 600, fontSize: '13px', letterSpacing: '-0.01em', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {fileName}
            </span>
            <span title={filePath} style={{ fontSize: '11px', color: isDark ? '#94a3b8' : '#64748b', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {filePath}
            </span>
          </div>
          <span
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '4px',
              padding: '2px 8px',
              fontSize: '10px',
              fontWeight: 700,
              textTransform: 'uppercase',
              letterSpacing: '0.04em',
              borderRadius: '999px',
              backgroundColor: isDark ? '#232541' : '#f1f5f9',
              color: isDark ? '#38bdf8' : '#0284c7',
              border: `1px solid ${isDark ? '#334155' : '#cbd5e1'}`,
              marginLeft: '4px',
            }}
          >
            <Shield size={10} />
            Reference Material
          </span>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
          <button
            onClick={handleReload}
            title="Reload PDF Viewer"
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: '4px',
              padding: '5px 9px',
              fontSize: '11px',
              fontWeight: 500,
              backgroundColor: isDark ? '#232541' : '#f1f5f9',
              color: isDark ? '#e2e8f0' : '#475569',
              border: `1px solid ${isDark ? '#334155' : '#cbd5e1'}`,
              borderRadius: '5px',
              cursor: 'pointer',
              transition: 'background 0.15s ease',
            }}
          >
            <RefreshCw size={12} />
            <span>Reload</span>
          </button>

          {!window?.ExamProctorShell?.isKioskLocked && (
            <button
              onClick={handleDownload}
              title="Download PDF"
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '4px',
                padding: '5px 9px',
                fontSize: '11px',
                fontWeight: 500,
                backgroundColor: isDark ? '#232541' : '#f1f5f9',
                color: isDark ? '#e2e8f0' : '#475569',
                border: `1px solid ${isDark ? '#334155' : '#cbd5e1'}`,
                borderRadius: '5px',
                cursor: 'pointer',
                transition: 'background 0.15s ease',
              }}
            >
              <Download size={12} />
              <span>Download</span>
            </button>
          )}

          <button
            onClick={toggleFullscreen}
            title={isFullscreen ? 'Exit Fullscreen' : 'View Fullscreen'}
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              width: '28px',
              height: '28px',
              backgroundColor: isDark ? '#232541' : '#f1f5f9',
              color: isDark ? '#e2e8f0' : '#475569',
              border: `1px solid ${isDark ? '#334155' : '#cbd5e1'}`,
              borderRadius: '5px',
              cursor: 'pointer',
            }}
          >
            {isFullscreen ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
          </button>
        </div>
      </div>

      {/* Main PDF Frame */}
      <div
        style={{
          flex: 1,
          width: '100%',
          height: '100%',
          backgroundColor: '#525659',
          position: 'relative',
          overflow: 'hidden',
        }}
      >
        {error ? (
          <div style={{ padding: 24, color: '#fca5a5', textAlign: 'center' }}>{error}</div>
        ) : blobUrl ? (
          <div style={{ width: '100%', height: '100%', display: 'flex', flexDirection: 'column' }}>
            <CanvasPdfViewer key={`${filePath}-${reloadKey}`} src={blobUrl} title={`PDF Preview: ${fileName}`} theme={theme} />
          </div>
        ) : (
          <div style={{ padding: 24, color: '#cbd5e1', textAlign: 'center' }}>Loading PDF…</div>
        )}
      </div>
    </div>
  );
}
