import React from 'react';
import { useBranding } from '../../hooks/useBranding';
import { DEFAULT_BRANDING } from '../../context/brandingConstants';

export default function ExamLogo({ size = 32, showText = true, isLight = null, banner = false, customBranding = null }) {
  const { branding: contextBranding } = useBranding();
  const branding = customBranding || contextBranding || {};
  const logoSrc = (branding.logo_url || '').trim();
  const portalTitle = branding.portal_title || DEFAULT_BRANDING.portal_title;
  const shortName = (branding.short_name || DEFAULT_BRANDING.short_name || 'EXAM').trim();
  const institutionName = (branding.institution_name ?? DEFAULT_BRANDING.institution_name) || '';

  // Automatically adapt to dark mode if isLight is not explicitly set
  const isDarkMode = isLight !== null ? !isLight : (
    typeof document !== 'undefined' && (
      document.body?.classList.contains('theme-dark') || 
      document.documentElement?.classList.contains('dark')
    )
  );
  const effectiveLight = !isDarkMode;

  if (banner) {
    if (!logoSrc) return null;
    return (
      <img
        src={logoSrc}
        alt={institutionName || portalTitle}
        style={{
          height: `${size}px`,
          width: 'auto',
          maxWidth: '100%',
          objectFit: 'contain',
          display: 'block',
          backgroundColor: '#ffffff',
          borderRadius: '10px',
          padding: '4px 10px',
          boxShadow: '0 2px 8px rgba(0, 0, 0, 0.14)',
        }}
      />
    );
  }

  return (
    <div style={{ display: 'inline-flex', alignItems: 'center', gap: '10px', userSelect: 'none', flexShrink: 0 }}>
      {logoSrc ? (
        <div
          style={{
            height: `${size}px`,
            minWidth: `${size}px`,
            maxWidth: showText ? `${Math.round(size * 2.8)}px` : '108px',
            borderRadius: size > 40 ? '11px' : '8px',
            overflow: 'hidden',
            backgroundColor: '#ffffff',
            boxShadow: '0 2px 8px rgba(0, 0, 0, 0.15)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            flexShrink: 0,
            border: '1px solid rgba(226, 232, 240, 0.95)',
            padding: size > 40 ? '4px 8px' : '3px 6px'
          }}
        >
          <img
            src={logoSrc}
            alt={`${institutionName || portalTitle} Logo`}
            style={{
              height: '100%',
              width: 'auto',
              maxWidth: '100%',
              objectFit: 'contain',
              display: 'block'
            }}
          />
        </div>
      ) : (
        <svg
          viewBox="0 0 100 100"
          width={size}
          height={size}
          aria-hidden="true"
          style={{ width: size, height: size, borderRadius: size > 40 ? 11 : 8, flexShrink: 0, display: 'block' }}
        >
          <defs>
            <linearGradient id="examlogo-crest-bg" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stopColor="#1d4ed8" />
              <stop offset="100%" stopColor="#059669" />
            </linearGradient>
          </defs>
          <rect width="100" height="100" rx="22" fill="url(#examlogo-crest-bg)" />
          <path d="M50 18 L76 28 V49 C76 66 64.5 78.5 50 84 C35.5 78.5 24 66 24 49 V28 Z" fill="none" stroke="#ffffff" strokeWidth="6" strokeLinejoin="round" />
          <path d="M39 50 L47 58 L63 41" fill="none" stroke="#ffffff" strokeWidth="6.5" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      )}

      {showText && (
        <div style={{ display: 'flex', flexDirection: 'column', minWidth: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' }}>
            <span style={{
              fontWeight: 900,
              fontSize: size >= 44 ? '1.25rem' : size > 36 ? '1.05rem' : '0.88rem',
              letterSpacing: '-0.02em',
              lineHeight: 1.2,
              color: effectiveLight ? '#0f172a' : '#ffffff'
            }}>
              {portalTitle}
            </span>
            <span style={{
              fontSize: size <= 36 ? '0.62rem' : '0.68rem',
              fontWeight: 800,
              background: '#059669',
              color: '#ffffff',
              padding: '1px 6px',
              borderRadius: '4px',
              letterSpacing: '0.03em',
              flexShrink: 0,
            }}>
              {shortName}
            </span>
          </div>
          {institutionName && (
            <span style={{
              fontSize: size >= 44 ? '0.84rem' : size > 36 ? '0.78rem' : '0.69rem',
              fontWeight: 700,
              color: effectiveLight ? '#0284c7' : '#7dd3fc',
              letterSpacing: '0.01em',
              marginTop: '1px',
              lineHeight: 1.25,
            }}>
              {institutionName}
            </span>
          )}
        </div>
      )}
    </div>
  );
}

