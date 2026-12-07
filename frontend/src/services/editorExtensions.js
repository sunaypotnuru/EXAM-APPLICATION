/**
 * EXAMPROCTOR — MONACO VS CODE EXTENSIONS & POLYGLOT INTELLISENSE SUITE
 * 1. Obsidian Dark Theme
 * 2. Error Lens (theme-aware, clean disposal)
 * 3. Auto Close Tag (tokenizer & generic/comparison guarded)
 * 4. Offline Builtin Worker Config Toggle (TS/JS/CSS/HTML/JSON)
 * 5. Polyglot IntelliSense Suite (Completions, SignatureHelp, Hover, Live Diagnostics, Quick Fixes, Formatting)
 */

import { getCursorTokenContext, registerPolyglotCompletions } from './intellisense/engine.js';
import { registerSignatureAndHover } from './intellisense/signatureAndHover.js';
import { registerDiagnosticsAndFixes } from './intellisense/diagnosticsAndFixes.js';

// =============================================================================
// 1. Obsidian Dark Theme Definition
// =============================================================================
let obsidianDarkThemeRegistered = false;
export function registerObsidianDarkTheme(monaco) {
  if (!monaco || obsidianDarkThemeRegistered) return;
  obsidianDarkThemeRegistered = true;
  monaco.editor.defineTheme('obsidian-dark', {
    base: 'vs-dark',
    inherit: true,
    rules: [
      { token: '', foreground: 'e1e3e8', background: '060608' },
      { token: 'comment', foreground: '646875', fontStyle: 'italic' },
      { token: 'keyword', foreground: '569cd6', fontStyle: 'bold' },
      { token: 'keyword.control', foreground: 'c586c0' },
      { token: 'operator', foreground: 'd4d4d4' },
      { token: 'string', foreground: 'ce9178' },
      { token: 'string.escape', foreground: 'd7ba7d' },
      { token: 'number', foreground: 'b5cea8' },
      { token: 'type', foreground: '4ec9b0', fontStyle: 'italic' },
      { token: 'class', foreground: '4ec9b0' },
      { token: 'function', foreground: 'dcdcaa' },
      { token: 'identifier', foreground: '9cdcfe' },
      { token: 'variable', foreground: '9cdcfe' },
      { token: 'variable.parameter', foreground: '9cdcfe', fontStyle: 'italic' },
      { token: 'delimiter', foreground: '808080' },
      { token: 'tag', foreground: '569cd6', fontStyle: 'bold' },
      { token: 'tag.id', foreground: '9cdcfe' },
      { token: 'attribute.name', foreground: '9cdcfe' },
      { token: 'attribute.value', foreground: 'ce9178' }
    ],
    colors: {
      'editor.background': '#060608',
      'editor.foreground': '#e1e3e8',
      'editorCursor.foreground': '#3b82f6',
      'editor.lineHighlightBackground': '#111015',
      'editorLineNumber.foreground': '#4b5563',
      'editorLineNumber.activeForeground': '#60a5fa',
      'editor.selectionBackground': '#1e3a8a50',
      'editor.inactiveSelectionBackground': '#1e3a8a25',
      'editorIndentGuide.background': '#1e293b',
      'editorIndentGuide.activeBackground': '#3b82f6',
      'editorBracketMatch.background': '#3b82f630',
      'editorBracketMatch.border': '#3b82f6'
    }
  });
}

// =============================================================================
// 2. Error Lens Extension (Theme-aware via index.css, clean disposal)
// =============================================================================
export function setupErrorLens(editor, monaco) {
  let decorations = [];

  // Remove legacy dark-only injected style tag if present from hot-reload
  if (typeof document !== 'undefined') {
    const legacy = document.getElementById('error-lens-styles');
    if (legacy) legacy.remove();
  }

  const updateDecorations = () => {
    const model = editor.getModel();
    if (!model) {
      decorations = editor.deltaDecorations(decorations, []);
      return;
    }

    const markers = monaco.editor.getModelMarkers({ resource: model.uri });
    const seenLines = new Map();
    for (const marker of markers) {
      const existing = seenLines.get(marker.startLineNumber);
      // Prioritize Error over Warning over Info on the same line
      if (!existing || marker.severity > existing.severity) {
        seenLines.set(marker.startLineNumber, marker);
      }
    }

    const newDecorations = Array.from(seenLines.values()).map((marker) => {
      const isError = marker.severity === monaco.MarkerSeverity.Error;
      const isWarning = marker.severity === monaco.MarkerSeverity.Warning;
      const level = isError ? 'error' : isWarning ? 'warning' : 'info';
      const icon = isError ? '❌' : isWarning ? '⚠️' : 'ℹ️';

      return {
        range: new monaco.Range(marker.startLineNumber, 1, marker.startLineNumber, 1),
        options: {
          isWholeLine: true,
          className: `error-lens-line-${level}`,
          after: {
            content: `   ${icon} ${marker.message}`,
            inlineClassName: `error-lens-msg-${level}`,
            inlineClassNameAffectsLetterSpacing: true
          }
        }
      };
    });

    decorations = editor.deltaDecorations(decorations, newDecorations);
  };

  const markerDisposable = monaco.editor.onDidChangeMarkers((uris) => {
    const currentModel = editor.getModel();
    if (currentModel && uris.some((u) => u.toString() === currentModel.uri.toString())) {
      updateDecorations();
    }
  });

  const modelChangeDisposable = editor.onDidChangeModel(() => {
    updateDecorations();
  });

  updateDecorations();

  return {
    dispose: () => {
      markerDisposable.dispose();
      modelChangeDisposable.dispose();
      try {
        decorations = editor.deltaDecorations(decorations, []);
      } catch {
        decorations = [];
      }
    }
  };
}

// =============================================================================
// 3. Auto Close Tag Extension (Tokenizer + Generics/Operators Guarded)
// =============================================================================
export function setupAutoCloseTag(editor, monaco) {
  const voidTags = new Set([
    'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input',
    'link', 'meta', 'param', 'source', 'track', 'wbr'
  ]);
  const tagLangs = new Set(['html', 'javascript', 'typescript', 'xml', 'php']);

  return editor.onDidChangeModelContent((event) => {
    if (event.isUndoing || event.isRedoing) return;
    for (const change of event.changes) {
      if (change.text !== '>') continue;
      const model = editor.getModel();
      if (!model) continue;

      const lang = model.getLanguageId();
      if (!tagLangs.has(lang)) continue;
      // Avoid triggering on TypeScript generics unless the file is JSX/TSX
      if (lang === 'typescript' && !/\.tsx$/i.test(model.uri?.path || '')) continue;

      const pos = editor.getPosition();
      if (!pos) continue;

      // Suppress inside comments or strings
      const tokCtx = getCursorTokenContext(monaco, model, pos);
      if (tokCtx.inComment || tokCtx.inString) continue;

      const line = model.getLineContent(pos.lineNumber);
      const textBefore = line.substring(0, pos.column - 1);

      // Guard against arrow functions (`=>`), comparisons (`>=`, `a > b`), self-closing (`/>`)
      if (textBefore.endsWith('=>') || textBefore.endsWith('>=') || textBefore.endsWith('/>')) continue;
      if (textBefore.endsWith('=') || textBefore.endsWith('/')) continue;

      // Match valid HTML/JSX opening tag not preceded by identifier/dot (avoids TS generics like Array<string>)
      const match = textBefore.match(
        /(?:^|[\s(=:?{[,>]|return)\s*<([a-zA-Z][a-zA-Z0-9._-]*)(?:\s+[a-zA-Z_:][a-zA-Z0-9_.:-]*(?:\s*=\s*(?:"[^"]*"|'[^']*'|\{[^}]*\}|[^\s>]+))?)*\s*$/
      );
      if (!match) continue;

      const tagName = match[1];
      if (!tagName || voidTags.has(tagName.toLowerCase())) continue;

      // Avoid double closing tag if `</Tag>` is already right after cursor
      const textAfter = line.substring(pos.column - 1);
      if (textAfter.startsWith(`</${tagName}>`)) continue;

      const closingTag = `</${tagName}>`;
      editor.executeEdits('auto-close-tag', [
        {
          range: new monaco.Range(pos.lineNumber, pos.column, pos.lineNumber, pos.column),
          text: closingTag,
          forceMoveMarkers: false
        }
      ]);
      editor.setPosition(pos);
    }
  });
}

// =============================================================================
// 4. Builtin Worker Completion Toggle (TS/JS/CSS/HTML/JSON)
// =============================================================================
export function setBuiltinWorkersCompletionEnabled(monaco, enabled) {
  if (!monaco) return;
  const flag = Boolean(enabled);

  const tsMode = {
    completionItems: flag,
    hovers: flag,
    signatureHelp: flag,
    inlayHints: flag,
    codeActions: flag,
    diagnostics: true
  };

  if (monaco.typescript) {
    if (monaco.typescript.typescriptDefaults?.setModeConfiguration) {
      monaco.typescript.typescriptDefaults.setModeConfiguration({
        ...(monaco.typescript.typescriptDefaults.modeConfiguration || {}),
        ...tsMode
      });
    }
    if (monaco.typescript.javascriptDefaults?.setModeConfiguration) {
      monaco.typescript.javascriptDefaults.setModeConfiguration({
        ...(monaco.typescript.javascriptDefaults.modeConfiguration || {}),
        ...tsMode
      });
    }
  }

  const webMode = {
    completionItems: flag,
    hovers: flag,
    diagnostics: true
  };

  if (monaco.css?.cssDefaults?.setModeConfiguration) {
    monaco.css.cssDefaults.setModeConfiguration({
      ...(monaco.css.cssDefaults.modeConfiguration || {}),
      ...webMode
    });
  }
  if (monaco.html?.htmlDefaults?.setModeConfiguration) {
    monaco.html.htmlDefaults.setModeConfiguration({
      ...(monaco.html.htmlDefaults.modeConfiguration || {}),
      ...webMode
    });
  }
  if (monaco.json?.jsonDefaults?.setModeConfiguration) {
    monaco.json.jsonDefaults.setModeConfiguration({
      ...(monaco.json.jsonDefaults.modeConfiguration || {}),
      ...webMode
    });
  }
}

// =============================================================================
// 5. Polyglot IntelliSense Suite Registration (Singleton-safe + Live Options)
// =============================================================================
let activeSuiteDisposable = null;
let liveOptionsGetter = () => ({ isCompletionEnabled: () => true });

function normalizeOptionsGetter(optionsOrGetter) {
  if (!optionsOrGetter) {
    return () => ({ isCompletionEnabled: () => true });
  }
  if (typeof optionsOrGetter === 'function') {
    return () => {
      const res = optionsOrGetter();
      if (typeof res === 'boolean') return { isCompletionEnabled: () => res };
      if (res && typeof res.isCompletionEnabled === 'function') return res;
      if (res && typeof res.isCompletionEnabled === 'boolean') {
        const val = res.isCompletionEnabled;
        return { isCompletionEnabled: () => val };
      }
      return { isCompletionEnabled: () => true };
    };
  }
  if (typeof optionsOrGetter === 'object') {
    return () => {
      if (typeof optionsOrGetter.isCompletionEnabled === 'function') {
        return optionsOrGetter;
      }
      if (typeof optionsOrGetter.isCompletionEnabled === 'boolean') {
        return { isCompletionEnabled: () => optionsOrGetter.isCompletionEnabled };
      }
      return { isCompletionEnabled: () => true };
    };
  }
  return () => ({ isCompletionEnabled: () => true });
}

export function registerPylanceIntelliSense(monaco, optionsOrGetter) {
  if (!monaco) return { dispose: () => {} };

  if (optionsOrGetter !== undefined) {
    liveOptionsGetter = normalizeOptionsGetter(optionsOrGetter);
  }

  // If already registered, update live options getter without duplicating providers!
  if (activeSuiteDisposable) {
    return activeSuiteDisposable;
  }

  const getOptions = () => {
    const opts = liveOptionsGetter();
    return {
      isCompletionEnabled: () => {
        try {
          return Boolean(opts?.isCompletionEnabled?.());
        } catch {
          return true;
        }
      }
    };
  };

  const completionDisposables = registerPolyglotCompletions(monaco, getOptions);
  const sigHoverDisposables = registerSignatureAndHover(monaco, getOptions);
  const diagnosticsDisposable = registerDiagnosticsAndFixes(monaco, getOptions);

  let disposed = false;
  activeSuiteDisposable = {
    dispose: () => {
      if (disposed) return;
      disposed = true;
      for (const d of completionDisposables) {
        try { d.dispose(); } catch { /* ignore */ }
      }
      for (const d of sigHoverDisposables) {
        try { d.dispose(); } catch { /* ignore */ }
      }
      try { diagnosticsDisposable.dispose(); } catch { /* ignore */ }
      activeSuiteDisposable = null;
    }
  };

  return activeSuiteDisposable;
}
