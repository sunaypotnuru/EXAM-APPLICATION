import * as Babel from '@babel/standalone';
import reactBundleText from '../../public/vendor/react-bundle.min.js?raw';

/**
 * Transpile JSX/React code using Babel standalone (classic runtime: React.createElement).
 */
export function transpileJsx(code, filename = '') {
  if (!code) return '';
  const presets = [['react', { runtime: 'classic' }]];
  const isTs = /\.tsx?$/i.test(filename || '');
  if (isTs) {
    presets.push('typescript');
  }
  try {
    const res = Babel.transform(code, {
      filename: filename || (isTs ? 'App.tsx' : 'App.jsx'),
      presets,
    });
    return res.code || '';
  } catch (err) {
    console.warn('[Babel Transpile Error]', err);
    throw err;
  }
}

function cleanReactSource(code) {
  let out = (code || '').replace(
    /^\s*import\s+type\s+[\s\S]*?\s+from\s+['"][^'"]+['"];?\s*$/gm,
    ''
  );
  out = out.replace(
    /^\s*import\s+(?:[A-Za-z_$][\w$]*\s*,\s*)?\{([^}]+)\}\s+from\s+['"]react['"];?\s*$/gm,
    (_, named) => {
      const mapped = named
        .split(',')
        .map((part) => part.trim())
        .filter((part) => part && !/^type\s+/.test(part))
        .map((part) => part.replace(/\s+as\s+/, ': '))
        .join(', ');
      return mapped ? `var { ${mapped} } = React;` : '';
    }
  );
  out = out
    .replace(/^\s*import\s+[\s\S]*?\s+from\s+['"][^'"]+['"];?\s*$/gm, '')
    .replace(/^\s*import\s+['"][^'"]+['"];?\s*$/gm, '');
  let hasReplacedDefault = false;
  let needsAppFallback = false;
  out = out.replace(
    /(\/\/[^\n]*|\/\*[\s\S]*?\*\/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)|(\bexport\s+default\s+(?:function|class)\b)|(\bexport\s+default\b)/g,
    (m, skipped, defDecl, defExpr) => {
      if (skipped !== undefined) return skipped;
      if (hasReplacedDefault) return m;
      if (defDecl) {
        hasReplacedDefault = true;
        return defDecl.replace(/\bexport\s+default\s+/, 'var App = ');
      }
      if (defExpr) {
        hasReplacedDefault = true;
        needsAppFallback = true;
        return 'var __UAI_EXPORT_DEFAULT__ =';
      }
      return m;
    }
  );
  if (needsAppFallback) {
    out += '\nvar App = typeof __UAI_EXPORT_DEFAULT__ !== "undefined" ? __UAI_EXPORT_DEFAULT__ : App;';
  }
  return out.replace(/^\s*export\s+(?=(?:const|let|var|function|class|async\s+function)\b)/gm, '');
}

function escapeHtml(str) {
  return String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

export const isHtmlFile = (p) => {
  const ext = (p || '').split('.').pop().toLowerCase();
  return ext === 'html' || ext === 'htm';
};

export const isReactFile = (p) => {
  const ext = (p || '').split('.').pop().toLowerCase();
  return ext === 'jsx' || ext === 'tsx';
};

export const isPreviewable = (p) => isHtmlFile(p) || isReactFile(p);

/**
 * Inline workspace CSS/JS, resolve relative workspace images, transpile React/JSX,
 * and inject strict Content-Security-Policy into student preview documents.
 */
export function bundle(content, files = {}, theme = 'light', targetFile = 'index.html', imageBlobMap = {}) {
  if (!content && !targetFile) return '';
  const resolve = (p) => {
    const cleanRef = String(p || '').split(/[?#]/)[0].trim();
    if (!cleanRef) return '';
    if (cleanRef.startsWith('/')) {
      return cleanRef.replace(/^\/+/, '');
    }
    const baseParts = String(targetFile || '').replace(/^\/+/, '').split('/');
    baseParts.pop(); // directory of current HTML/CSS document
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
    const joined = norm.join('/');
    if (files && files[joined] !== undefined) return joined;
    if (imageBlobMap && imageBlobMap[joined] !== undefined) return joined;
    const flat = cleanRef.replace(/^(\.\/|\/)/, '');
    return flat;
  };
  const findAsset = (rawRef) => {
    const k = resolve(rawRef);
    const flat = String(rawRef || '').split(/[?#]/)[0].replace(/^(\.\/|\/)/, '');
    if (imageBlobMap && (imageBlobMap[k] || imageBlobMap[flat])) {
      return imageBlobMap[k] || imageBlobMap[flat];
    }
    const rawFile = files && (files[k] !== undefined ? files[k] : (files[flat] !== undefined ? files[flat] : files[rawRef]));
    if (typeof rawFile === 'string' && rawFile.startsWith('data:')) {
      return rawFile;
    }
    if (typeof rawFile === 'string' && /\.svg$/i.test(k || flat) && rawFile.includes('<svg')) {
      return `data:image/svg+xml;utf8,${encodeURIComponent(rawFile)}`;
    }
    return null;
  };
  const rewriteCssUrls = (cssText) => String(cssText || '').replace(
    /url\(\s*(['"]?)([^'"():]+(?:\.png|\.jpg|\.jpeg|\.svg|\.gif|\.webp|\.bmp)(?:[?#][^'"()]*)?)\1\s*\)/gi,
    (m, q, assetRef) => {
      const resolvedUrl = findAsset(assetRef);
      return resolvedUrl ? `url("${escapeHtml(resolvedUrl)}")` : m;
    },
  );
  const consoleCaptureScript = `<script data-uai-console="1">
(function() {
  var post = function(level, args) {
    try {
      var parts = Array.prototype.slice.call(args).map(function(a) {
        if (typeof a === 'string') return a;
        if (a instanceof Error) return a.stack || (a.name + ': ' + a.message);
        try { return JSON.stringify(a); } catch (e) { return String(a); }
      });
      if (window.parent && window.parent !== window) {
        window.parent.postMessage({ type: '__uai_preview_console', level: level, text: parts.join(' ') }, '*');
      }
    } catch (e) {}
  };
  ['log', 'info', 'warn', 'error'].forEach(function(lvl) {
    var orig = console[lvl];
    console[lvl] = function() {
      post(lvl, arguments);
      if (orig) return orig.apply(console, arguments);
    };
  });
  window.addEventListener('error', function(e) {
    var msg = (e && e.message) ? (e.message + (e.lineno ? ' (line ' + e.lineno + ')' : '')) : 'Uncaught runtime error';
    post('error', [msg]);
  });
  window.addEventListener('unhandledrejection', function(e) {
    var r = e && e.reason;
    post('error', ['Unhandled Promise Rejection: ' + (r && (r.message || r.stack) ? (r.message || r.stack) : String(r))]);
  });
})();
</script>`;
  const isDark = theme === 'dark';
  const defaultBg = isDark ? '#131421' : '#ffffff';
  const defaultColor = isDark ? '#e2e8f0' : '#0f172a';

  const origin = typeof window !== 'undefined' ? window.location.origin : '';
  const cspMeta = `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src 'self' data: blob: ${origin}; font-src 'self' data:; connect-src 'none'; form-action 'none'; frame-src 'none'; object-src 'none'; media-src 'none'; base-uri 'none'; manifest-src 'none'; worker-src 'none';">`;

  const themeBaseStyle = `<style data-uai-theme="base">
  :root { color-scheme: ${isDark ? 'dark' : 'light'}; }
  body {
    background-color: ${defaultBg};
    color: ${defaultColor};
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    margin: 0;
    padding: 12px;
  }
</style>`;

  const preKeysScript = `<script data-uai-prekeys="1">
var __uaiPreKeys = {};
try { Object.keys(window).forEach(function(k) { __uaiPreKeys[k] = 1; }); } catch (e) {}
</script>`;

  const iframeHardeningScript = `<script data-uai-proctor="iframe-lockdown">
(function() {
  window.addEventListener('contextmenu', function(e) { e.preventDefault(); e.stopPropagation(); }, true);
  window.addEventListener('keydown', function(e) {
    var raw = typeof e.key === 'string' ? e.key : '';
    var k = raw.toLowerCase();
    var fn = /^F([1-9]|1[0-2])$/.test(raw);
    var mod = e.ctrlKey || e.metaKey;
    if (fn || raw === 'Meta' || raw === 'PrintScreen' || raw === 'Escape' ||
        (e.altKey && (raw === 'Tab' || raw === 'Escape' || raw === 'F4' || raw === 'ArrowLeft' || raw === 'ArrowRight')) ||
        (e.ctrlKey && (raw === 'Tab' || raw === 'PageUp' || raw === 'PageDown')) ||
        (mod && e.shiftKey && ['i','j','c','k','m','e','p','[',']','{','}'].indexOf(k) !== -1) ||
        (mod && e.altKey && ['i','j','c','u','k','arrowleft','arrowright'].indexOf(k) !== -1) ||
        (mod && (/^[0-9]$/.test(k) || ['u','s','p','o','t','n','w','r','h','j','y','l','e','k','d','b','q','m','[',']','\x60',','].indexOf(k) !== -1))) {
      e.preventDefault(); e.stopPropagation();
    }
  }, true);
  window.addEventListener('click', function(e) {
    var a = e.target && e.target.closest ? e.target.closest('a, area') : null;
    if (a && (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || (a.getAttribute('target') || '').toLowerCase() === '_blank')) {
      e.preventDefault(); e.stopPropagation();
    }
  }, true);
  window.addEventListener('auxclick', function(e) {
    if (e.button === 1 || (e.target && e.target.closest && e.target.closest('a, area'))) {
      e.preventDefault(); e.stopPropagation();
    }
  }, true);
  window.addEventListener('paste', function(e) { e.preventDefault(); e.stopPropagation(); }, true);
  window.addEventListener('copy', function(e) { e.preventDefault(); e.stopPropagation(); }, true);
  window.addEventListener('dragover', function(e) { e.preventDefault(); }, true);
  window.addEventListener('drop', function(e) { e.preventDefault(); e.stopPropagation(); }, true);
  const attachSubmitGuard = function() {
    window.addEventListener('submit', function(e) {
      if (!e.defaultPrevented) {
        e.preventDefault();
      }
    }, false);
  };
  if (document.readyState === 'loading') {
    window.addEventListener('DOMContentLoaded', attachSubmitGuard, false);
  } else {
    attachSubmitGuard();
  }
})();
</script>`;

  const reactRuntimeScript = `${preKeysScript}\n<script data-uai-react="runtime">
${reactBundleText}
if (typeof React !== 'undefined') {
  ['useState','useEffect','useRef','useMemo','useCallback','useContext','useReducer','useLayoutEffect','useId','Fragment','createContext','forwardRef','memo','createElement'].forEach(function(k) {
    if (typeof window[k] === 'undefined' && React[k]) window[k] = React[k];
  });
}
if (typeof ReactDOM !== 'undefined' && typeof window.createRoot === 'undefined' && ReactDOM.createRoot) {
  window.createRoot = ReactDOM.createRoot;
}
</script>`;

  // CASE 1: Standalone React Component file (.jsx, .tsx)
  if (isReactFile(targetFile) || (!isHtmlFile(targetFile) && /import\s+React|function\s+[A-Z]|const\s+[A-Z].*=>|<[A-Z]/.test(content || ''))) {
    // 1. Collect all CSS in workspace
    let inlinedCss = '';
    Object.entries(files).forEach(([fpath, fcontent]) => {
      if (fpath.endsWith('.css') && typeof fcontent === 'string') {
        inlinedCss += `\n/* === ${fpath} === */\n${rewriteCssUrls(fcontent)}\n`;
      }
    });

    // 2. Transpile component JSX/TSX
    let transpiled = '';
    let transpileError = null;
    try {
      const cleanedCode = cleanReactSource(content);
      transpiled = transpileJsx(cleanedCode, targetFile);
    } catch (err) {
      transpileError = err;
    }

    if (transpileError) {
      return `<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  ${cspMeta}
  ${themeBaseStyle}
  ${consoleCaptureScript}
  ${iframeHardeningScript}
</head>
<body>
  <div style="margin: 20px; padding: 20px; border-radius: 8px; border: 1px solid #ef4444; background: ${isDark ? '#1e1b2e' : '#fef2f2'}; color: #ef4444; font-family: monospace;">
    <h3 style="margin-top:0; display:flex; align-items:center; gap:8px;">⚠️ React JSX Compilation Error</h3>
    <pre style="white-space: pre-wrap; font-size: 13px; line-height: 1.5; color: ${isDark ? '#fca5a5' : '#b91c1c'};">${escapeHtml(transpileError.message)}</pre>
    <p style="font-size: 11px; margin-bottom: 0; color: #94a3b8;">Fix the syntax error in ${escapeHtml(targetFile)} and the preview will update automatically.</p>
  </div>
</body>
</html>`;
    }

    return `<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  ${cspMeta}
  ${themeBaseStyle}
  ${consoleCaptureScript}
  ${inlinedCss ? `<style data-source="workspace-css">${inlinedCss.replace(/<\/style/gi, '<\\/style')}</style>` : ''}
  ${reactRuntimeScript}
  ${iframeHardeningScript}
</head>
<body>
  <div id="root"></div>
  <script data-source="${escapeHtml(targetFile)}">
  try {
    ${transpiled.replace(/<\/script/gi, '<\\/script')}
    var ComponentToMount = typeof App !== 'undefined' ? App : null;
    if (!ComponentToMount) {
      var candidates = Object.keys(window).filter(function(k) { return (!__uaiPreKeys || !__uaiPreKeys[k]) && /^[A-Z]/.test(k) && typeof window[k] === 'function' && ['React', 'ReactDOM', 'App'].indexOf(k) === -1; });
      if (candidates.length > 0) ComponentToMount = window[candidates[candidates.length - 1]];
    }
    if (ComponentToMount) {
      var rootEl = document.getElementById('root');
      var root = ReactDOM.createRoot(rootEl);
      root.render(React.createElement(ComponentToMount));
    } else {
      document.getElementById('root').innerHTML = '<div style="padding:24px;font-family:sans-serif;color:#94a3b8;">' +
        '<h4>No React component exported</h4>' +
        '<p>Please declare a component named <code>App</code> (e.g. <code>function App() { ... }</code>) or use <code>export default function App()</code>.</p>' +
        '</div>';
    }
  } catch (err) {
    var safeMsg = String((err && (err.stack || err.message)) || err || 'Unknown runtime error')
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    document.getElementById('root').innerHTML = '<div style="margin:16px;padding:16px;border-radius:6px;background:${isDark ? '#271924' : '#fee2e2'};border:1px solid #ef4444;color:#ef4444;font-family:monospace;">' +
      '<h4 style="margin-top:0;">Runtime Error in Component</h4>' +
      '<pre style="white-space:pre-wrap;font-size:12px;">' + safeMsg + '</pre>' +
      '</div>';
  }
  </script>
</body>
</html>`;
  }

  // CASE 2: HTML Project document (index.html, etc.)
  let out = content || '';

  // 1. Bundle CSS
  out = out.replace(/<link[^>]+href=["']([^"':]+\.css(?:\?[^"']*)?)["'][^>]*>/gi, (m, href) => {
    const key = resolve(href);
    const flat = String(href || '').split(/[?#]/)[0].replace(/^(\.\/|\/)/, '');
    const inlined = files && (files[key] !== undefined ? files[key] : (files[flat] !== undefined ? files[flat] : files[href]));
    return inlined !== undefined
      ? `<style data-source="${escapeHtml(key)}">\n${rewriteCssUrls(inlined).replace(/<\/style/gi, '<\\/style')}\n</style>`
      : m;
  });

  // 2. Bundle external JS / MJS / JSX referenced via <script src="...">
  out = out.replace(/<script([^>]*)src=["']([^"':]+(?:\.js|\.mjs|\.jsx|\.tsx)(?:\?[^"']*)?)["']([^>]*)>\s*<\/script>/gi, (m, a, src, b) => {
    const key = resolve(src);
    const flat = String(src || '').split(/[?#]/)[0].replace(/^(\.\/|\/)/, '');
    let inlined = files && (files[key] !== undefined ? files[key] : (files[flat] !== undefined ? files[flat] : files[src]));
    if (inlined === undefined) return m;

    const combinedAttrs = `${a} ${b}`;
    const hadDefer = /\bdefer\b/i.test(combinedAttrs);
    const stripDeferred = (s) => s
      .replace(/\s+\b(?:defer|async)\b(?:=["'][^"']*["'])?/gi, '')
      .replace(/\s+type=["']module["']/gi, '');

    if (key.endsWith('.jsx') || key.endsWith('.tsx')) {
      try {
        const cleaned = cleanReactSource(inlined);
        inlined = transpileJsx(cleaned, key);
      } catch (err) {
        inlined = `console.error("Babel transpile error in " + ${JSON.stringify(key)} + ":", ${JSON.stringify(err.message)});`;
      }
      const cleanA = stripDeferred(a).replace(/type=["'][^"']*["']/gi, '');
      const cleanB = stripDeferred(b).replace(/type=["'][^"']*["']/gi, '');
      return `<script${cleanA} type="text/javascript"${cleanB}>\n${inlined.replace(/<\/script/gi, '<\\/script')}\n</script>`;
    }
    const safeCode = String(inlined).replace(/<\/script/gi, '<\\/script');
    const wrapped = hadDefer
      ? `if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', function() {\n${safeCode}\n}); } else {\n${safeCode}\n}`
      : safeCode;
    return `<script${stripDeferred(a)}${stripDeferred(b)}>\n${wrapped}\n</script>`;
  });

  // 3. Transpile inline <script type="text/babel"> or <script type="text/jsx">
  out = out.replace(/<script([^>]*)type=["']text\/(?:babel|jsx)["']([^>]*)>([\s\S]*?)<\/script>/gi, (m, a, b, code) => {
    try {
      const transpiled = transpileJsx(cleanReactSource(code), 'inline.jsx');
      return `<script${a}type="text/javascript"${b}>\n${transpiled.replace(/<\/script/gi, '<\\/script')}\n</script>`;
    } catch (err) {
      return `<script${a}type="text/javascript"${b}>\nconsole.error("Babel transpile error:", ${JSON.stringify(err.message)});\n</script>`;
    }
  });

  // 4. Resolve relative workspace image artifacts using authenticated blob URLs (never leaking JWT in srcDoc)
  out = out.replace(/<img([^>]+)src=["']([^"':]+(?:\.png|\.jpg|\.jpeg|\.svg|\.gif|\.webp|\.bmp)(?:[?#][^"']*)?)["']([^>]*)>/gi, (m, a, src, b) => {
    const resolvedUrl = findAsset(src);
    return resolvedUrl ? `<img${a}src="${escapeHtml(resolvedUrl)}"${b}>` : m;
  });
  out = out.replace(/<style\b([^>]*)>([\s\S]*?)<\/style>/gi, (m, attrs, cssBody) => `<style${attrs}>${rewriteCssUrls(cssBody)}</style>`);

  // 5. Inject CSP, theme styles, console capture, React runtime, and proctoring lockdown
  // Use function replacer so $ patterns inside minified reactBundleText ($$typeof, -$&, $1) are never interpreted
  const injectBlock = `\n  ${cspMeta}\n  ${themeBaseStyle}\n  ${consoleCaptureScript}\n  ${reactRuntimeScript}\n  ${iframeHardeningScript}`;

  if (/<head[^>]*>/i.test(out)) {
    out = out.replace(/(<head[^>]*>)/i, (m) => `${m}${injectBlock}`);
  } else if (/<html[^>]*>/i.test(out)) {
    out = out.replace(/(<html[^>]*>)/i, (m) => `${m}\n<head>${injectBlock}\n</head>`);
  } else {
    out = `${injectBlock}\n${out}`;
  }

  return out;
}
