import { useEffect, useState } from 'react';

/**
 * Compensates on native macOS notched displays when AppKit shifts the locked
 * kiosk NSWindow down by the notch height while keeping its height equal to
 * screen.height, which would otherwise clip the bottom footer (and Submit Exam)
 * below the physical display edge.
 */
export function useViewportHeightClip() {
  const [clippedHeight, setClippedHeight] = useState(null);

  useEffect(() => {
    if (typeof window === 'undefined' || typeof navigator === 'undefined') return undefined;
    const ua = navigator.userAgent || '';
    if (!ua.includes('ExamProctor/') || !ua.includes('Macintosh')) return undefined;

    const measure = () => {
      try {
        const topOffset = Math.max(0, Number(window.screenTop ?? window.screenY ?? 0) || 0);
        const scrH = Number(window.screen?.height || 0);
        const innerH = Number(window.innerHeight || 0);
        if (scrH > 0 && innerH > 0 && (topOffset + innerH) > scrH) {
          const overflow = Math.min(140, Math.ceil(topOffset + innerH - scrH));
          const target = Math.max(480, innerH - overflow);
          setClippedHeight((prev) => (prev === target ? prev : target));
          if (window.scrollY > 0 || window.scrollX > 0) {
            window.scrollTo(0, 0);
          }
          return;
        }
        setClippedHeight((prev) => (prev === null ? prev : null));
      } catch {
        setClippedHeight(null);
      }
    };

    measure();
    window.addEventListener('resize', measure);
    window.addEventListener('focus', measure);
    const t1 = window.setTimeout(measure, 150);
    const t2 = window.setTimeout(measure, 600);
    const t3 = window.setTimeout(measure, 1500);
    const pollId = window.setInterval(measure, 2000);
    return () => {
      window.removeEventListener('resize', measure);
      window.removeEventListener('focus', measure);
      window.clearTimeout(t1);
      window.clearTimeout(t2);
      window.clearTimeout(t3);
      window.clearInterval(pollId);
    };
  }, []);

  return clippedHeight;
}
