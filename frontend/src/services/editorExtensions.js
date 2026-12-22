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
            inlineClassName: `error-lens-msg-${level}`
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
// 3. Auto Close Tag & HTML Bracket / Tab Tag Expansion (Always Active)
// =============================================================================
const HTML_VOID_TAGS = new Set([
  'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input',
  'link', 'meta', 'param', 'source', 'track', 'wbr'
]);

const HTML_EMMET_TAGS = new Set([
  'a', 'abbr', 'address', 'area', 'article', 'aside', 'audio', 'b', 'base',
  'blockquote', 'body', 'br', 'button', 'canvas', 'caption', 'cite', 'code',
  'col', 'colgroup', 'data', 'datalist', 'dd', 'del', 'details', 'dfn', 'dialog',
  'div', 'dl', 'dt', 'em', 'embed', 'fieldset', 'figcaption', 'figure', 'footer',
  'form', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'head', 'header', 'hgroup', 'hr',
  'html', 'i', 'iframe', 'img', 'input', 'ins', 'kbd', 'label', 'legend', 'li',
  'link', 'main', 'map', 'mark', 'menu', 'meta', 'meter', 'nav', 'noscript',
  'object', 'ol', 'optgroup', 'option', 'output', 'p', 'param', 'picture', 'pre',
  'progress', 'q', 's', 'samp', 'script', 'search', 'section', 'select', 'small',
  'source', 'span', 'strong', 'style', 'sub', 'summary', 'sup', 'svg', 'table',
  'tbody', 'td', 'template', 'textarea', 'tfoot', 'th', 'thead', 'time', 'title',
  'tr', 'track', 'u', 'ul', 'var', 'video', 'wbr'
]);

const HTML_DEFAULT_ATTRS = {
  a: { attrs: ' href=""', offsetFromStart: 9 },
  img: { attrs: ' src="" alt=""', offsetFromStart: 6 },
  link: { attrs: ' rel="stylesheet" href=""', offsetFromStart: 23 },
  input: { attrs: ' type="text"', offsetFromStart: 7 },
  form: { attrs: ' action=""', offsetFromStart: 10 },
  meta: { attrs: ' charset="UTF-8"', offsetFromStart: 16 }
};

export function getEmbeddedHtmlContext(model, position) {
  if (!model || !position) return 'markup';
  const startLine = Math.max(1, position.lineNumber - 500);
  const parts = [];
  for (let ln = startLine; ln < position.lineNumber; ln += 1) {
    parts.push(model.getLineContent(ln));
  }
  const curLine = model.getLineContent(position.lineNumber) || '';
  parts.push(curLine.substring(0, Math.max(0, position.column - 1)));
  const before = parts.join('\n');

  let active = 'markup';
  const tagRe = /<\/?(script|style)(?:\s[^>]*?)?(\/?)>/gi;
  let m;
  while ((m = tagRe.exec(before)) !== null) {
    const full = m[0];
    const tag = m[1].toLowerCase();
    const selfClosed = m[2] === '/';
    if (full.startsWith('</')) {
      if (active === tag) active = 'markup';
    } else if (!selfClosed) {
      active = tag;
    }
  }
  return active;
}

function extractOpeningTagName(tagPrefix) {
  if (!tagPrefix) return null;
  if (tagPrefix.endsWith('=') || tagPrefix.endsWith('/')) return null;
  const match = tagPrefix.match(
    /(?:^|[\s(=:?{[,>]|return)\s*<([a-zA-Z][a-zA-Z0-9._-]*)(?:\s+[a-zA-Z_:][a-zA-Z0-9_.:-]*(?:\s*=\s*(?:"[^"]*"|'[^']*'|\{[^}]*\}|[^\s>]+))?)*\s*$/
  );
  if (!match) return null;
  const tagName = match[1];
  if (!tagName || HTML_VOID_TAGS.has(tagName.toLowerCase())) return null;
  return tagName;
}

export function buildHtmlTagTabExpansion(rawToken, indent = '', hadLessThan = false) {
  if (!rawToken) return null;
  if (rawToken === '!' && !hadLessThan) {
    const innerIndent = `${indent}  `;
    const bodyMarker = `${innerIndent}`;
    const docLines = [
      '<!DOCTYPE html>',
      `${indent}<html lang="en">`,
      `${indent}<head>`,
      `${innerIndent}<meta charset="UTF-8" />`,
      `${innerIndent}<meta name="viewport" content="width=device-width, initial-scale=1.0" />`,
      `${innerIndent}<title>Document</title>`,
      `${indent}</head>`,
      `${indent}<body>`,
      bodyMarker,
      `${indent}</body>`,
      `${indent}</html>`
    ];
    const text = docLines.join('\n');
    const bodyLineIdx = text.indexOf(`${indent}<body>\n`) + `${indent}<body>\n`.length + innerIndent.length;
    return { text, cursorOffset: bodyLineIdx };
  }

  // Match `<tag`, `tag`, `tag.cls1.cls2`, `tag#id`, `tag#id.cls`, or `tag.cls#id`
  const emmetM = rawToken.match(/^([a-zA-Z][a-zA-Z0-9]*)((?:(?:#|\.)[a-zA-Z_][\w-]*)*)$/);
  if (!emmetM) return null;

  const tag = emmetM[1].toLowerCase();
  if (!hadLessThan && !HTML_EMMET_TAGS.has(tag)) return null;

  const suffix = emmetM[2] || '';
  const idMatch = suffix.match(/#([a-zA-Z_][\w-]*)/);
  const classMatches = [...suffix.matchAll(/\.([a-zA-Z_][\w-]*)/g)].map((x) => x[1]);
  const idPart = idMatch ? ` id="${idMatch[1]}"` : '';
  const classPart = classMatches.length ? ` class="${classMatches.join(' ')}"` : '';

  const openPrefix = `<${tag}${idPart}${classPart}`;
  if (HTML_VOID_TAGS.has(tag)) {
    const def = HTML_DEFAULT_ATTRS[tag];
    if (def && !idPart && !classPart) {
      const text = `${openPrefix}${def.attrs} />`;
      return { text, cursorOffset: openPrefix.length + def.offsetFromStart };
    }
    const text = `${openPrefix} />`;
    return { text, cursorOffset: text.length };
  }

  const def = (!idPart && !classPart) ? HTML_DEFAULT_ATTRS[tag] : null;
  if (def) {
    const text = `${openPrefix}${def.attrs}></${tag}>`;
    return { text, cursorOffset: openPrefix.length + def.offsetFromStart };
  }

  const openTag = `${openPrefix}>`;
  return { text: `${openTag}</${tag}>`, cursorOffset: openTag.length };
}

export function setupAutoCloseTag(editor, monaco, onInternalEdit = null) {
  const tagLangs = new Set(['html', 'javascript', 'typescript', 'xml', 'php']);
  let internalEdit = false;

  const setExternalInternal = (active) => {
    try {
      if (typeof onInternalEdit === 'function') {
        onInternalEdit(active);
      } else if (onInternalEdit && typeof onInternalEdit === 'object' && 'current' in onInternalEdit) {
        onInternalEdit.current = active;
      }
    } catch { /* ignore */ }
  };

  const runInternalEdit = (edits, nextPos) => {
    internalEdit = true;
    setExternalInternal(true);
    try {
      editor.executeEdits('auto-close-tag', edits);
      if (nextPos) editor.setPosition(nextPos);
    } finally {
      internalEdit = false;
      setExternalInternal(false);
    }
  };

  const changeDisp = editor.onDidChangeModelContent((event) => {
    if (internalEdit || event.isUndoing || event.isRedoing) return;
    if (editor.getOption(monaco.editor.EditorOption.readOnly)) return;

    const model = editor.getModel();
    if (!model) return;

    const lang = model.getLanguageId();
    if (!tagLangs.has(lang)) return;
    // Avoid triggering on TypeScript generics unless the file is JSX/TSX
    if (lang === 'typescript' && !/\.tsx$/i.test(model.uri?.path || '')) return;

    for (const change of event.changes) {
      const pos = editor.getPosition();
      if (!pos) continue;

      const tokCtx = getCursorTokenContext(monaco, model, pos);
      const line = model.getLineContent(pos.lineNumber);
      const textBefore = line.substring(0, pos.column - 1);
      const textAfter = line.substring(pos.column - 1);

      // 1. HTML `<` auto-closes `>` and `<!--` auto-closes ` -->` cleanly in markup
      if (lang === 'html') {
        const htmlCtx = getEmbeddedHtmlContext(model, pos);
        if (htmlCtx === 'markup') {
          if (change.text === '<' && !tokCtx.inComment && !tokCtx.inString) {
            const beforeLt = textBefore.slice(0, -1);
            if (!beforeLt.endsWith('<') && !textAfter.startsWith('>')) {
              runInternalEdit(
                [{ range: new monaco.Range(pos.lineNumber, pos.column, pos.lineNumber, pos.column), text: '>', forceMoveMarkers: false }],
                pos
              );
            }
            continue;
          }
          if (change.text === '-' && textBefore.endsWith('<!--') && textAfter.startsWith('>')) {
            runInternalEdit(
              [{ range: new monaco.Range(pos.lineNumber, pos.column, pos.lineNumber, pos.column + 1), text: ' -->', forceMoveMarkers: false }],
              pos
            );
            continue;
          }
        }
      }

      // 2. Typing `>` inserts closing `</tag>` right after cursor
      if (change.text !== '>') continue;
      if (tokCtx.inComment || tokCtx.inString) continue;
      if (lang === 'html' && getEmbeddedHtmlContext(model, pos) !== 'markup') continue;

      if (!textBefore.endsWith('>')) continue;
      if (textBefore.endsWith('=>') || textBefore.endsWith('>=') || textBefore.endsWith('/>')) continue;

      const tagPrefix = textBefore.slice(0, -1);
      const tagName = extractOpeningTagName(tagPrefix);
      if (!tagName) continue;

      if (textAfter.startsWith(`</${tagName}>`)) continue;

      runInternalEdit(
        [{ range: new monaco.Range(pos.lineNumber, pos.column, pos.lineNumber, pos.column), text: `</${tagName}>`, forceMoveMarkers: false }],
        pos
      );
    }
  });

  const keyDisp = editor.onKeyDown((e) => {
    if (editor.getOption(monaco.editor.EditorOption.readOnly)) return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;

    const model = editor.getModel();
    const pos = editor.getPosition();
    const sel = editor.getSelection();
    if (!model || !pos || !sel || !sel.isEmpty()) return;

    const lang = model.getLanguageId();
    if (lang !== 'html') return;

    const line = model.getLineContent(pos.lineNumber);
    const textBefore = line.substring(0, pos.column - 1);
    const textAfter = line.substring(pos.column - 1);

    // A. Backspace inside empty `<|>` deletes the pair cleanly
    if (e.keyCode === monaco.KeyCode.Backspace && !e.shiftKey) {
      if (textBefore.endsWith('<') && textAfter.startsWith('>') && getEmbeddedHtmlContext(model, pos) === 'markup') {
        e.preventDefault();
        e.stopPropagation();
        runInternalEdit(
          [{ range: new monaco.Range(pos.lineNumber, pos.column - 1, pos.lineNumber, pos.column + 1), text: '' }],
          { lineNumber: pos.lineNumber, column: pos.column - 1 }
        );
      }
      return;
    }

    // B. Typing `>` when `>` was already auto-inserted (`<div|>`) overtypes `>` and inserts `</div>`
    if (e.browserEvent?.key === '>') {
      if (!textAfter.startsWith('>')) return;
      if (getEmbeddedHtmlContext(model, pos) !== 'markup') return;
      const tokCtx = getCursorTokenContext(monaco, model, pos);
      if (tokCtx.inComment || tokCtx.inString) return;

      e.preventDefault();
      e.stopPropagation();
      const nextPos = { lineNumber: pos.lineNumber, column: pos.column + 1 };
      const tagName = extractOpeningTagName(textBefore);
      const afterGt = textAfter.slice(1);
      if (tagName && !afterGt.startsWith(`</${tagName}>`)) {
        runInternalEdit(
          [{ range: new monaco.Range(pos.lineNumber, pos.column + 1, pos.lineNumber, pos.column + 1), text: `</${tagName}>`, forceMoveMarkers: false }],
          nextPos
        );
      } else {
        editor.setPosition(nextPos);
      }
      return;
    }

    // C. Tab expansion for HTML tags (`html`, `div`, `<html|>`, `<div.box`, `!`) even when suggestions are OFF
    if (e.keyCode === monaco.KeyCode.Tab && !e.shiftKey) {
      const domNode = editor.getDomNode?.();
      if (domNode?.querySelector('.suggest-widget.visible')) return;
      if (getEmbeddedHtmlContext(model, pos) !== 'markup') return;

      const tokCtx = getCursorTokenContext(monaco, model, pos);
      if (tokCtx.inComment || tokCtx.inString) return;

      const indent = (line.match(/^(\s*)/) || ['', ''])[1];
      const m = textBefore.match(/(?:^|[\s>])(<)?(!|[a-zA-Z][a-zA-Z0-9]*(?:(?:#|\.)[a-zA-Z_][\w-]*)*)$/);
      if (!m) return;

      const hadLessThan = Boolean(m[1]);
      const rawToken = m[2];
      const expanded = buildHtmlTagTabExpansion(rawToken, indent, hadLessThan);
      if (!expanded) return;

      e.preventDefault();
      e.stopPropagation();

      const replaceLen = (hadLessThan ? 1 : 0) + rawToken.length;
      const startCol = pos.column - replaceLen;
      const consumeClosingGt = hadLessThan && textAfter.startsWith('>') ? 1 : 0;
      const endCol = pos.column + consumeClosingGt;

      const beforeCursorText = expanded.text.slice(0, expanded.cursorOffset);
      const insertedLines = beforeCursorText.split('\n');
      const cursorLine = pos.lineNumber + insertedLines.length - 1;
      const cursorCol = insertedLines.length === 1
        ? startCol + insertedLines[0].length
        : insertedLines[insertedLines.length - 1].length + 1;

      editor.pushUndoStop();
      runInternalEdit(
        [{ range: new monaco.Range(pos.lineNumber, startCol, pos.lineNumber, endCol), text: expanded.text }],
        { lineNumber: cursorLine, column: cursorCol }
      );
      editor.pushUndoStop();
    }
  });

  return {
    dispose: () => {
      try { changeDisp?.dispose?.(); } catch { /* ignore */ }
      try { keyDisp?.dispose?.(); } catch { /* ignore */ }
    }
  };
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
