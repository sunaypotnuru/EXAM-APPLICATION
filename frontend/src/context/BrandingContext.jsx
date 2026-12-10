import React, { useEffect, useState, useCallback, useRef } from 'react';
import { publicApi, syncDesktopChrome } from '../services/api';
import { BrandingContext, DEFAULT_BRANDING } from './brandingConstants';

export function BrandingProvider({ children }) {
  const [branding, setBranding] = useState(() => {
    try {
      const cached = localStorage.getItem('uai_branding');
      if (cached) return { ...DEFAULT_BRANDING, ...JSON.parse(cached) };
    } catch {
      /* ignore */
    }
    return DEFAULT_BRANDING;
  });
  const genRef = useRef(0);

  const reloadBranding = useCallback(async () => {
    const myGen = ++genRef.current;
    try {
      const data = await publicApi.branding();
      if (myGen === genRef.current && data && typeof data === 'object') {
        setBranding((prev) => {
          const next = {
            ...prev,
            ...data,
            logo_url: (data.logo_url || '').trim() || DEFAULT_BRANDING.logo_url,
          };
          try {
            localStorage.setItem('uai_branding', JSON.stringify(next));
            localStorage.setItem('uai_branding_ts', String(Date.now()));
          } catch {
            /* ignore */
          }
          return next;
        });
      }
    } catch {
      // offline or server starting up; cached / default values persist
    }
  }, []);

  useEffect(() => {
    let ignore = false;
    try {
      const lastTs = Number(localStorage.getItem('uai_branding_ts') || 0);
      const hasCached = !!localStorage.getItem('uai_branding');
      if (hasCached && lastTs && (Date.now() - lastTs) < 60000) {
        return undefined;
      }
    } catch {
      /* ignore */
    }
    const myGen = genRef.current;
    publicApi.branding().then((data) => {
      if (!ignore && myGen === genRef.current && data && typeof data === 'object') {
        setBranding((prev) => {
          const next = {
            ...prev,
            ...data,
            logo_url: (data.logo_url || '').trim() || DEFAULT_BRANDING.logo_url,
          };
          try {
            localStorage.setItem('uai_branding', JSON.stringify(next));
            localStorage.setItem('uai_branding_ts', String(Date.now()));
          } catch {
            /* ignore */
          }
          return next;
        });
      }
    }).catch(() => {
      /* ignore */
    });
    return () => {
      ignore = true;
    };
  }, []);

  useEffect(() => {
    const syncOnVisible = () => {
      if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return;
      try {
        const lastTs = Number(localStorage.getItem('uai_branding_ts') || 0);
        if (lastTs && (Date.now() - lastTs) < 20000) return;
      } catch {
        /* ignore */
      }
      reloadBranding();
    };
    window.addEventListener('focus', syncOnVisible);
    document.addEventListener('visibilitychange', syncOnVisible);
    return () => {
      window.removeEventListener('focus', syncOnVisible);
      document.removeEventListener('visibilitychange', syncOnVisible);
    };
  }, [reloadBranding]);

  useEffect(() => {
    const title = branding?.portal_title || DEFAULT_BRANDING.portal_title;
    document.title = title;
    const shortName = (branding?.short_name || '').trim();
    const isFaculty = typeof window !== 'undefined' && window.ExamProctorShell?.role === 'faculty';
    syncDesktopChrome({
      title: isFaculty
        ? (shortName ? `${shortName} · ExamProctor Faculty` : 'ExamProctor Faculty')
        : (shortName ? `${shortName} · ExamProctor` : title),
    });
  }, [branding?.portal_title, branding?.short_name]);

  useEffect(() => {
    if (typeof document === 'undefined') return;
    const logo = (branding?.logo_url || '').trim();
    let iconEl = document.querySelector('link[rel="icon"]');
    if (logo) {
      if (!iconEl) {
        iconEl = document.createElement('link');
        iconEl.setAttribute('rel', 'icon');
        document.head.appendChild(iconEl);
      }
      iconEl.setAttribute('href', logo);
      iconEl.removeAttribute('type');
    } else if (iconEl) {
      iconEl.remove();
    }
  }, [branding?.logo_url]);

  const setBrandingState = useCallback((newValues) => {
    genRef.current += 1;
    setBranding((prev) => {
      const updated = { ...prev, ...newValues };
      try {
        localStorage.setItem('uai_branding', JSON.stringify(updated));
        localStorage.setItem('uai_branding_ts', String(Date.now()));
      } catch {
        /* ignore */
      }
      return updated;
    });
  }, []);

  return (
    <BrandingContext.Provider value={{ branding, reloadBranding, setBrandingState }}>
      {children}
    </BrandingContext.Provider>
  );
}
