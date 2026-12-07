import { useContext } from 'react';
import { BrandingContext, DEFAULT_BRANDING } from '../context/brandingConstants';

export function useBranding() {
  const ctx = useContext(BrandingContext);
  return ctx || { branding: DEFAULT_BRANDING, reloadBranding: async () => {}, setBrandingState: () => {} };
}
