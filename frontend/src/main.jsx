import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { loader } from '@monaco-editor/react';
import * as monaco from 'monaco-editor';
import EditorWorker from 'monaco-editor/editor/editor.worker?worker';
import JsonWorker from 'monaco-editor/language/json/json.worker?worker';
import CssWorker from 'monaco-editor/language/css/css.worker?worker';
import HtmlWorker from 'monaco-editor/language/html/html.worker?worker';
import TsWorker from 'monaco-editor/language/typescript/ts.worker?worker';
import './index.css';
import App from './App.jsx';
import { BrandingProvider } from './context/BrandingContext.jsx';
import ErrorBoundary from './components/Common/ErrorBoundary.jsx';

// Polyfill crypto.randomUUID for insecure HTTP environments (e.g. LAN access http://<IP>:8000)
if (typeof window !== 'undefined') {
  if (!window.crypto) {
    window.crypto = {};
  }
  if (typeof window.crypto.randomUUID !== 'function') {
    window.crypto.randomUUID = function () {
      return '10000000-1000-4000-8000-100000000000'.replace(/[018]/g, (c) =>
        (+c ^ ((window.crypto?.getRandomValues ? window.crypto.getRandomValues(new Uint8Array(1))[0] : Math.floor(Math.random() * 256)) & (15 >> (+c / 4)))).toString(16)
      );
    };
  }
}

// Disable voice dictation input APIs while preserving window.speechSynthesis for hall announcements
if (typeof window !== 'undefined') {
  try {
    window.SpeechRecognition = undefined;
    window.webkitSpeechRecognition = undefined;
  } catch { /* ignore */ }
}

// Initialize default theme: Daylight White ('light')
let initialTheme = 'light';
try {
  if (typeof window !== 'undefined') {
    initialTheme = localStorage.getItem('uai_theme') || 'light';
  }
} catch {
  initialTheme = 'light';
}
if (typeof document !== 'undefined') {
  document.body.classList.remove('theme-dark', 'theme-light', 'theme-contrast');
  document.body.classList.add(`theme-${initialTheme}`);
  document.documentElement.setAttribute('data-theme', initialTheme);
}

// Bundle Monaco + its web workers locally (the exam network has no CDN access).
self.MonacoEnvironment = {
  getWorker(_, label) {
    if (label === 'json') return new JsonWorker();
    if (label === 'css' || label === 'scss' || label === 'less') return new CssWorker();
    if (label === 'html' || label === 'handlebars' || label === 'razor') return new HtmlWorker();
    if (label === 'typescript' || label === 'javascript') return new TsWorker();
    return new EditorWorker();
  },
};
loader.config({ monaco });

// Configure offline TypeScript/JavaScript/React IntelliSense in Monaco 0.57.0
if (monaco.typescript) {
  const compilerOptions = {
    target: monaco.typescript.ScriptTarget.ES2022 ?? monaco.typescript.ScriptTarget.ESNext,
    lib: ['es2022', 'dom', 'dom.iterable'],
    module: monaco.typescript.ModuleKind.ESNext,
    moduleResolution: monaco.typescript.ModuleResolutionKind.NodeJs,
    jsx: monaco.typescript.JsxEmit.ReactJSX,
    allowJs: true,
    allowNonTsExtensions: true,
    esModuleInterop: true,
  };

  const reactAmbientDts = `
declare module 'react' {
  export type ReactNode = string | number | boolean | null | undefined | JSX.Element | ReactNode[];
  export type FC<P = {}> = (props: P & { children?: ReactNode }) => JSX.Element | null;
  export function useState<T>(initialState: T | (() => T)): [T, (value: T | ((prev: T) => T)) => void];
  export function useEffect(effect: () => void | (() => void), deps?: readonly unknown[]): void;
  export function useMemo<T>(factory: () => T, deps: readonly unknown[]): T;
  export function useCallback<T extends (...args: any[]) => any>(callback: T, deps: readonly unknown[]): T;
  export function useRef<T>(initialValue: T): { current: T };
  export function useContext<T>(context: { _currentValue?: T }): T;
  export function useReducer<S, A>(reducer: (state: S, action: A) => S, initialState: S): [S, (action: A) => void];
  const React: {
    useState: typeof useState;
    useEffect: typeof useEffect;
    useMemo: typeof useMemo;
    useCallback: typeof useCallback;
    useRef: typeof useRef;
    useContext: typeof useContext;
    useReducer: typeof useReducer;
  };
  export default React;
}

declare namespace JSX {
  interface Element {}
  interface IntrinsicElements {
    [elemName: string]: any;
    div: any;
    span: any;
    p: any;
    h1: any;
    h2: any;
    h3: any;
    button: any;
    input: any;
    form: any;
    label: any;
    ul: any;
    ol: any;
    li: any;
    a: any;
    img: any;
    section: any;
    main: any;
    header: any;
    footer: any;
    table: any;
    thead: any;
    tbody: any;
    tr: any;
    th: any;
    td: any;
  }
}
`;

  if (monaco.typescript.typescriptDefaults) {
    monaco.typescript.typescriptDefaults.setCompilerOptions(compilerOptions);
    monaco.typescript.typescriptDefaults.setEagerModelSync(true);
    monaco.typescript.typescriptDefaults.addExtraLib(reactAmbientDts, 'file:///node_modules/@types/react/index.d.ts');
  }
  if (monaco.typescript.javascriptDefaults) {
    monaco.typescript.javascriptDefaults.setCompilerOptions(compilerOptions);
    monaco.typescript.javascriptDefaults.setEagerModelSync(true);
    monaco.typescript.javascriptDefaults.addExtraLib(reactAmbientDts, 'file:///node_modules/@types/react/index.d.ts');
  }
}

try {
  if (typeof window !== 'undefined') {
    try {
      localStorage.removeItem('uai_student_token');
      localStorage.removeItem('uai_portal_token');
      localStorage.removeItem('uai_faculty_token');
    } catch { /* ignore */ }
    if (window.sessionStorage) {
      sessionStorage.removeItem('uai_chunk_reloaded');
      sessionStorage.removeItem('uai_chunk_err_reloaded');

      // Require fresh login whenever app/browser window is closed and reopened (including
      // Chrome "Continue where you left off" / tab restoration), while keeping quick F5 reloads
      // and bootstrap_token exam handoffs seamless.
      const params = new URLSearchParams(window.location.search || '');
      const hasBootstrap = Boolean((params.get('bootstrap_token') || '').trim());
      if (!hasBootstrap) {
        const navEntries = window.performance?.getEntriesByType?.('navigation');
        const navType = (navEntries && navEntries[0]?.type) || '';
        const unloadTs = Number(sessionStorage.getItem('uai_tab_unload_ts') || 0);
        const aliveTs = Number(sessionStorage.getItem('uai_tab_alive_ts') || 0);
        const lastTs = unloadTs || aliveTs;
        const isQuickReload = navType === 'reload' && lastTs > 0 && (Date.now() - lastTs) <= 3500;
        if (!isQuickReload) {
          sessionStorage.removeItem('uai_student_token');
          sessionStorage.removeItem('uai_portal_token');
          sessionStorage.removeItem('uai_faculty_token');
          sessionStorage.removeItem('uai_kiosk');
        }
      }
      sessionStorage.removeItem('uai_tab_unload_ts');
      const pulseAlive = () => {
        try { sessionStorage.setItem('uai_tab_alive_ts', String(Date.now())); } catch { /* ignore */ }
      };
      pulseAlive();
      window.setInterval(pulseAlive, 1000);
      window.addEventListener('pagehide', () => {
        try { sessionStorage.setItem('uai_tab_unload_ts', String(Date.now())); } catch { /* ignore */ }
      });
    }
  }
} catch {
  /* ignore */
}

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <ErrorBoundary>
      <BrandingProvider>
        <App />
      </BrandingProvider>
    </ErrorBoundary>
  </StrictMode>,
);
