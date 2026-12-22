import React, { useState, useRef, useEffect } from 'react';
import { ZoomIn, ZoomOut, RotateCcw, Download, Image as ImageIcon } from 'lucide-react';
import { studentApi } from '../../services/api';

export default function ImageViewer({ filePath, fileInfo, theme = 'light' }) {
  const [scale, setScale] = useState(1);
  const [position, setPosition] = useState({ x: 0, y: 0 });
  const [isDragging, setIsDragging] = useState(false);
  const [dragStart, setDragStart] = useState({ x: 0, y: 0 });
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState(false);
  const containerRef = useRef(null);

  useEffect(() => {
    const handleGlobalMouseUp = () => setIsDragging(false);
    if (isDragging) {
      window.addEventListener('mouseup', handleGlobalMouseUp);
      return () => window.removeEventListener('mouseup', handleGlobalMouseUp);
    }
  }, [isDragging]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const onWheel = (e) => {
      e.preventDefault();
      if (e.deltaY < 0) {
        setScale((s) => Math.min(s * 1.15, 5));
      } else {
        setScale((s) => Math.max(s / 1.15, 0.25));
      }
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }, []);

  const [blobUrl, setBlobUrl] = useState('');

  useEffect(() => {
    let revoked = false;
    let currentUrl = '';
    const ac = new AbortController();
    studentApi.fetchArtifactBlobUrl(filePath, String(fileInfo?.updated_at || ''), ac.signal)
      .then((url) => {
        if (revoked) {
          window.URL.revokeObjectURL(url);
          return;
        }
        currentUrl = url;
        setError(false);
        setLoaded(false);
        setBlobUrl(url);
      })
      .catch((err) => {
        if (!revoked && err?.name !== 'AbortError') setError(true);
      });
    return () => {
      revoked = true;
      ac.abort();
      if (currentUrl) window.URL.revokeObjectURL(currentUrl);
    };
  }, [filePath, fileInfo?.updated_at]);

  const zoomIn = () => setScale((s) => Math.min(s * 1.25, 5));
  const zoomOut = () => setScale((s) => Math.max(s / 1.25, 0.25));
  const resetZoom = () => {
    setScale(1);
    setPosition({ x: 0, y: 0 });
  };

  const handleMouseDown = (e) => {
    if (scale <= 1) return;
    setIsDragging(true);
    setDragStart({ x: e.clientX - position.x, y: e.clientY - position.y });
  };

  const handleMouseMove = (e) => {
    if (!isDragging) return;
    setPosition({
      x: e.clientX - dragStart.x,
      y: e.clientY - dragStart.y,
    });
  };

  const handleMouseUp = () => setIsDragging(false);

  const handleDownload = () => {
    studentApi.downloadArtifact(filePath, filePath.split('/').pop() || 'plot.png').catch(() => {});
  };

  const isDark = theme === 'dark';

  return (
    <div
      ref={containerRef}
      className="image-viewer-container"
      style={{
        display: 'flex',
        flexDirection: 'column',
        width: '100%',
        height: '100%',
        backgroundColor: isDark ? '#131421' : '#f8fafc',
        color: isDark ? '#e2e8f0' : '#0f172a',
        overflow: 'hidden',
        userSelect: 'none',
        position: 'relative',
      }}
      onMouseUp={handleMouseUp}
      onMouseLeave={handleMouseUp}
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
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', minWidth: 0, flex: 1 }}>
          <ImageIcon size={16} color="#00e8c6" style={{ flexShrink: 0 }} />
          <span title={filePath} style={{ fontWeight: 600, color: isDark ? '#f1f5f9' : '#0f172a', minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{filePath}</span>
          <span
            style={{
              fontSize: '11px',
              backgroundColor: isDark ? '#232541' : '#e0f2fe',
              color: isDark ? '#00e8c6' : '#0369a1',
              padding: '2px 8px',
              borderRadius: '4px',
              fontWeight: 600,
            }}
          >
            Generated Plot
          </span>
          {fileInfo?.size && (
            <span style={{ fontSize: '11px', color: '#64748b' }}>
              {(fileInfo.size / 1024).toFixed(1)} KB
            </span>
          )}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
          <button
            onClick={zoomOut}
            title="Zoom Out"
            style={{
              background: isDark ? '#232541' : '#f1f5f9',
              border: `1px solid ${isDark ? '#32365c' : '#cbd5e1'}`,
              color: isDark ? '#f8fafc' : '#334155',
              padding: '4px 8px',
              borderRadius: '4px',
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
            }}
          >
            <ZoomOut size={14} />
          </button>
          <span style={{ minWidth: '45px', textAlign: 'center', fontSize: '12px', color: '#64748b', fontWeight: 600 }}>
            {Math.round(scale * 100)}%
          </span>
          <button
            onClick={zoomIn}
            title="Zoom In"
            style={{
              background: isDark ? '#232541' : '#f1f5f9',
              border: `1px solid ${isDark ? '#32365c' : '#cbd5e1'}`,
              color: isDark ? '#f8fafc' : '#334155',
              padding: '4px 8px',
              borderRadius: '4px',
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
            }}
          >
            <ZoomIn size={14} />
          </button>
          <button
            onClick={resetZoom}
            title="Reset Zoom"
            style={{
              background: isDark ? '#232541' : '#f1f5f9',
              border: `1px solid ${isDark ? '#32365c' : '#cbd5e1'}`,
              color: isDark ? '#f8fafc' : '#334155',
              padding: '4px 8px',
              borderRadius: '4px',
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              gap: '4px',
              fontSize: '12px',
            }}
          >
            <RotateCcw size={13} /> Reset
          </button>
          {!window?.ExamProctorShell?.isKioskLocked && (
            <button
              onClick={handleDownload}
              title="Download Graph Image"
              style={{
                background: '#0284c7',
                border: 'none',
                color: '#ffffff',
                padding: '4px 10px',
                borderRadius: '4px',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: '4px',
                fontSize: '12px',
                fontWeight: 600,
              }}
            >
              <Download size={13} /> Download
            </button>
          )}
        </div>
      </div>

      {/* Main Image Display Area with subtle grid pattern */}
      <div
        style={{
          flex: 1,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          overflow: 'hidden',
          cursor: scale > 1 ? (isDragging ? 'grabbing' : 'grab') : 'default',
          backgroundImage: isDark
            ? 'radial-gradient(rgba(255, 255, 255, 0.08) 1px, transparent 1px), radial-gradient(rgba(255, 255, 255, 0.04) 1px, #131421 1px)'
            : 'radial-gradient(rgba(0, 0, 0, 0.06) 1px, transparent 1px), radial-gradient(rgba(0, 0, 0, 0.03) 1px, #f8fafc 1px)',
          backgroundSize: '20px 20px',
          backgroundPosition: '0 0, 10px 10px',
        }}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
      >
        {error ? (
          <div style={{ textAlign: 'center', color: '#f87171' }}>
            <p>Failed to load image artifact.</p>
            <p style={{ fontSize: '12px', color: '#64748b' }}>Make sure your script saved the file properly or invoked plt.show().</p>
          </div>
        ) : blobUrl ? (
          <img
            src={blobUrl}
            alt={filePath}
            onLoad={() => setLoaded(true)}
            onError={() => setError(true)}
            style={{
              maxWidth: scale === 1 ? '92%' : 'none',
              maxHeight: scale === 1 ? '92%' : 'none',
              objectFit: 'contain',
              boxShadow: isDark
                ? '0 12px 30px -5px rgba(0, 0, 0, 0.7), 0 8px 12px -6px rgba(0, 0, 0, 0.7)'
                : '0 12px 30px -5px rgba(0, 0, 0, 0.15), 0 8px 12px -6px rgba(0, 0, 0, 0.1)',
              borderRadius: '8px',
              border: `1px solid ${isDark ? '#232541' : '#cbd5e1'}`,
              backgroundColor: isDark ? '#1b1c31' : '#ffffff',
              transform: `scale(${scale}) translate(${position.x / scale}px, ${position.y / scale}px)`,
              transition: isDragging ? 'none' : 'transform 0.15s ease-out',
              opacity: loaded ? 1 : 0,
            }}
          />
        ) : null}
      </div>
    </div>
  );
}
