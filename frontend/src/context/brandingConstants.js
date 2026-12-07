import { createContext } from 'react';

export const DEFAULT_BRANDING = {
  institution_name: '',
  portal_title: 'Online Examination System',
  short_name: 'EXAM',
  logo_url: '/uai-logo.jpg',
};

export const BrandingContext = createContext({
  branding: DEFAULT_BRANDING,
  reloadBranding: async () => {},
  setBrandingState: () => {},
});
