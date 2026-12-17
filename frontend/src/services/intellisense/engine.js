/**
 * Offline Polyglot IntelliSense Engine
 * - Comment & String suppression via monaco.editor.tokenize + multiline fallback
 * - Tiered Ranking (Local -> Prefix -> Case-Insensitive Prefix -> Initials -> Fuzzy) + MRU Boost
 * - Separate providers for Python, C, C++, Java, JS/TS (supplemental), SQL, Go, Rust, PHP, Ruby, R, Shell
 */

import {
  PY_MODULES,
  PY_MEMBERS,
  PY_BUILTINS,
  PY_KEYWORDS,
} from './pythonData.js';
import {
  C_HEADERS,
  C_FUNCTIONS,
  C_TYPES_AND_MACROS,
  C_KEYWORDS,
  CPP_HEADERS,
  CPP_CONTAINER_MEMBERS,
  CPP_STD_ITEMS,
  CPP_KEYWORDS,
} from './cCppData.js';
import {
  JAVA_IMPORTS,
  JAVA_CLASS_MEMBERS,
  JAVA_BUILTINS,
  JAVA_KEYWORDS,
  JS_TS_MEMBERS,
  JS_TS_INSTANCE_METHODS,
  JS_TS_GLOBALS,
  SQL_KEYWORDS,
  SQL_FUNCTIONS,
  GO_PACKAGES,
  GO_BUILTINS,
  GO_KEYWORDS,
  RUST_METHODS,
  RUST_BUILTINS,
  RUST_KEYWORDS,
  PHP_BUILTINS,
  RUBY_ITEMS,
  R_ITEMS,
  SHELL_ITEMS
} from './languagesData.js';
import {
  extractPythonSymbols,
  extractCSymbols,
  extractCppSymbols,
  extractJavaSymbols,
  extractSqlSymbols,
  extractGenericSymbols
} from './symbolExtractor.js';

// Session-wide MRU accept tracking
const mruCounts = new Map(); // label -> { count, lastSeq }
let mruSeq = 0;

export function recordCompletionAccept(label) {
  if (!label || typeof label !== 'string') return;
  mruSeq += 1;
  const prev = mruCounts.get(label) || { count: 0, lastSeq: 0 };
  mruCounts.set(label, { count: prev.count + 1, lastSeq: mruSeq });
}

// =============================================================================
// COMMENT & STRING CONTEXT GUARD (monaco.editor.tokenize + multiline fallback)
// =============================================================================
function hasUnclosedMultilineCommentBefore(model, lineNumber) {
  const startLine = Math.max(1, lineNumber - 120);
  let inBlock = false;
  for (let ln = startLine; ln < lineNumber; ln++) {
    const text = model.getLineContent(ln);
    let i = 0;
    let inStr = null;
    while (i < text.length) {
      const ch = text[i];
      if (!inBlock && !inStr) {
        if (ch === '/' && text[i + 1] === '/') break;
        if (ch === '"' || ch === "'") {
          inStr = ch;
          i++;
        } else if (ch === '/' && text[i + 1] === '*') {
          inBlock = true;
          i += 2;
        } else {
          i++;
        }
      } else if (inStr) {
        if (ch === '\\') { i += 2; continue; }
        if (ch === inStr) inStr = null;
        i++;
      } else {
        if (ch === '*' && text[i + 1] === '/') {
          inBlock = false;
          i += 2;
        } else {
          i++;
        }
      }
    }
  }
  return inBlock;
}

function isInsidePythonTripleQuote(model, lineNumber, lineUntilCursor = '') {
  const startLine = Math.max(1, lineNumber - 120);
  let quote = null;
  const scanLine = (text) => {
    let i = 0;
    let singleStr = null;
    while (i < text.length) {
      if (quote) {
        if (text[i] === '\\') { i += 2; continue; }
        if (text.startsWith(quote, i)) {
          quote = null;
          i += 3;
        } else {
          i++;
        }
      } else if (singleStr) {
        if (text[i] === '\\') { i += 2; continue; }
        if (text[i] === singleStr) singleStr = null;
        i++;
      } else {
        if (text[i] === '#') break;
        if (text.startsWith('"""', i)) {
          quote = '"""';
          i += 3;
        } else if (text.startsWith("'''", i)) {
          quote = "'''";
          i += 3;
        } else if (text[i] === '"' || text[i] === "'") {
          singleStr = text[i];
          i++;
        } else {
          i++;
        }
      }
    }
  };
  for (let ln = startLine; ln < lineNumber; ln++) {
    scanLine(model.getLineContent(ln));
  }
  scanLine(lineUntilCursor);
  return Boolean(quote);
}

function isInsidePythonFStringExpr(lineUntilCursor) {
  let i = 0;
  const n = lineUntilCursor.length;
  let inStr = null;
  let isFStr = false;
  let isRaw = false;
  let braceDepth = 0;
  let innerStr = null;

  while (i < n) {
    const ch = lineUntilCursor[i];
    if (!inStr) {
      if (ch === '#') return false;
      const fMatch = lineUntilCursor.slice(i).match(/^([fFrRuUbB]{1,2})("""|'''|"|')/);
      if (fMatch) {
        isFStr = /f/i.test(fMatch[1]);
        isRaw = /r/i.test(fMatch[1]);
        inStr = fMatch[2];
        i += fMatch[0].length;
        continue;
      }
      if (ch === '"' || ch === "'") {
        isFStr = false;
        isRaw = false;
        inStr = ch;
        i++;
        continue;
      }
      i++;
    } else {
      if (!isRaw && ch === '\\') {
        i += 2;
        continue;
      }
      if (isFStr && braceDepth === 0 && ch === '{') {
        if (lineUntilCursor[i + 1] === '{') {
          i += 2;
          continue;
        }
        braceDepth = 1;
        innerStr = null;
        i++;
        continue;
      }
      if (isFStr && braceDepth > 0) {
        if (innerStr) {
          if (ch === '\\') { i += 2; continue; }
          if (ch === innerStr) innerStr = null;
        } else {
          if (ch === '"' || ch === "'") innerStr = ch;
          else if (ch === '{') braceDepth++;
          else if (ch === '}') braceDepth--;
        }
        i++;
        continue;
      }
      if (lineUntilCursor.startsWith(inStr, i)) {
        const qLen = inStr.length;
        inStr = null;
        isFStr = false;
        isRaw = false;
        braceDepth = 0;
        i += qLen;
        continue;
      }
      i++;
    }
  }
  return Boolean(inStr && isFStr && braceDepth > 0);
}

export function getCursorTokenContext(monaco, model, position) {
  const langId = model.getLanguageId ? model.getLanguageId() : '';
  const line = model.getLineContent(position.lineNumber);
  const colIdx = Math.max(0, position.column - 1);
  const lineUntilCursor = line.substring(0, colIdx);

  let inComment = false;
  let inString = false;

  // 1. Use Monaco tokenizer on current line
  try {
    if (monaco?.editor?.tokenize) {
      const tokensList = monaco.editor.tokenize(line, langId);
      const tokens = tokensList && tokensList[0];
      if (tokens && tokens.length > 0) {
        let activeToken = tokens[0];
        // Check token immediately before cursor if cursor is at a boundary
        const checkOffset = colIdx > 0 ? colIdx - 1 : 0;
        for (let i = 0; i < tokens.length; i++) {
          if (tokens[i].offset <= checkOffset) {
            activeToken = tokens[i];
          } else {
            break;
          }
        }
        const t = (activeToken.type || '').toLowerCase();
        if (t.includes('comment')) inComment = true;
        if (t.includes('string')) inString = true;
      }
    }
  } catch {
    // Fallback below
  }

  // 2. Multiline comment / docstring fallback
  if (!inComment && ['c', 'cpp', 'java', 'javascript', 'typescript', 'go', 'rust', 'php', 'css', 'sql'].includes(langId)) {
    if (hasUnclosedMultilineCommentBefore(model, position.lineNumber)) {
      const closeIdx = lineUntilCursor.indexOf('*/');
      if (closeIdx === -1) inComment = true;
    }
  }
  if (!inString && langId === 'python') {
    if (isInsidePythonTripleQuote(model, position.lineNumber, lineUntilCursor)) {
      inString = true;
    }
  }

  // 3. Fallback single-line comment check if tokenizer missed
  if (!inComment) {
    if (['python', 'ruby', 'r', 'shell'].includes(langId)) {
      // Check unquoted #
      let q = null;
      for (let i = 0; i < lineUntilCursor.length; i++) {
        const c = lineUntilCursor[i];
        if (q) {
          if (c === '\\') { i++; continue; }
          if (c === q) q = null;
        } else {
          if (c === '"' || c === "'") q = c;
          else if (c === '#') { inComment = true; break; }
        }
      }
    } else if (langId === 'sql') {
      if (/--/.test(lineUntilCursor.replace(/'[^']*'/g, ''))) inComment = true;
    }
  }

  const inIncludeString =
    (langId === 'c' || langId === 'cpp') &&
    (/^\s*#\s*include\s*"[^"]*$/.test(lineUntilCursor) || /^\s*#\s*include\s*<[^>]*$/.test(lineUntilCursor));
  const inFStringExpr = langId === 'python' && isInsidePythonFStringExpr(lineUntilCursor);

  return {
    inComment,
    inString,
    inIncludeString,
    inFStringExpr,
    shouldSuppress: inComment || (inString && !inIncludeString && !inFStringExpr)
  };
}

// =============================================================================
// TIERED RANKING & FUZZY / CAMELCASE / SNAKE_CASE INITIALS MATCHING
// =============================================================================
function extractWordInitials(label) {
  // Split camelCase, PascalCase, snake_case, and dot/colon boundaries
  const words = label
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .split(/[^a-zA-Z0-9]+/)
    .filter(Boolean);
  return words.map((w) => w[0].toLowerCase()).join('');
}

export function computeMatchRank(query, label, isLocalScope = false) {
  if (!query) {
    return { matched: true, tier: isLocalScope ? 0 : 1, subScore: 0 };
  }
  const qLower = query.toLowerCase();
  const lLower = label.toLowerCase();

  // Tier 1: Exact case-sensitive prefix
  if (label.startsWith(query)) {
    return { matched: true, tier: isLocalScope ? 0 : 1, subScore: label.length };
  }
  // Tier 2: Case-insensitive prefix
  if (lLower.startsWith(qLower)) {
    return { matched: true, tier: isLocalScope ? 0 : 2, subScore: label.length };
  }
  // Tier 3: Word-boundary / CamelCase / snake_case initials (e.g. tp -> ThreadPool, tts -> train_test_split, pb -> push_back)
  const initials = extractWordInitials(label);
  if (initials.startsWith(qLower) || (qLower.length >= 2 && initials.includes(qLower))) {
    return { matched: true, tier: isLocalScope ? 0 : 3, subScore: initials.indexOf(qLower) * 10 + label.length };
  }
  // Tier 4: Substring or fuzzy ordered subsequence
  const subIdx = lLower.indexOf(qLower);
  if (subIdx !== -1) {
    return { matched: true, tier: isLocalScope ? 0 : 4, subScore: subIdx * 10 + label.length };
  }
  // Fuzzy subsequence (only for 3+ chars so 1-2 char prefixes like 'im' stay crisp like VS Code)
  if (qLower.length >= 3) {
    let qi = 0;
    let gapScore = 0;
    let lastPos = -1;
    for (let i = 0; i < lLower.length && qi < qLower.length; i++) {
      if (lLower[i] === qLower[qi]) {
        if (lastPos !== -1) gapScore += (i - lastPos - 1);
        lastPos = i;
        qi++;
      }
    }
    if (qi === qLower.length) {
      return { matched: true, tier: isLocalScope ? 0 : 4, subScore: 200 + gapScore + label.length };
    }
  }
  return { matched: false, tier: 9, subScore: 9999 };
}

function buildSortText(tier, subScore, label) {
  const mru = mruCounts.get(label);
  // MRU boost: higher accept count -> lower number (sorts earlier within same tier)
  const mruWeight = mru ? Math.max(0, 99 - Math.min(99, mru.count * 10)) : 99;
  const tierStr = String(tier).padStart(2, '0');
  const mruStr = String(mruWeight).padStart(2, '0');
  const scoreStr = String(Math.min(9999, Math.max(0, Math.round(subScore)))).padStart(4, '0');
  return `${tierStr}_${mruStr}_${scoreStr}_${label}`;
}

function isFloatLiteralBeforeDot(lineUntilCursor) {
  // Matches `3.` or `3.14` or `123.` NOT preceded by identifier char
  return /(?:^|[^a-zA-Z0-9_])\d+\.\d*$/.test(lineUntilCursor);
}

function hasParenAfterCursor(model, position) {
  const line = model.getLineContent ? (model.getLineContent(position.lineNumber) || '') : '';
  const rest = line.substring(Math.max(0, position.column - 1));
  return /^\s*\(/.test(rest);
}

// =============================================================================
// MASTER REGISTRATION
// =============================================================================
export function registerPolyglotCompletions(monaco, getOptions) {
  const disposables = [];
  const Kind = monaco.languages.CompletionItemKind;

  // Register internal MRU tracking command
  if (monaco?.editor?.registerCommand) {
    try {
      disposables.push(
        monaco.editor.registerCommand('uai.intellisense.trackAccept', (_, label) => {
          recordCompletionAccept(label);
        })
      );
    } catch {
      // Ignore if already registered by another instance
    }
  }

  const mkItem = (label, kind, insertText, doc, range, options = {}) => {
    const {
      isSnippet = false,
      detail = undefined,
      query = '',
      isLocalScope = false,
      filterText = undefined
    } = options;
    const rank = computeMatchRank(query, label, isLocalScope);
    const item = {
      label,
      kind: typeof kind === 'string' ? (Kind[kind] ?? Kind.Text) : kind,
      insertText: insertText ?? label,
      insertTextRules: isSnippet ? monaco.languages.CompletionItemInsertTextRule.InsertAsSnippet : undefined,
      detail,
      documentation: typeof doc === 'string' ? { value: doc } : doc,
      range,
      sortText: buildSortText(rank.tier, rank.subScore, label),
      filterText: filterText ?? label,
      command: {
        id: 'uai.intellisense.trackAccept',
        title: 'Track completion accept',
        arguments: [label]
      }
    };
    return item;
  };

  const rankAndMap = (items, query, range, opts = {}) => {
    const out = [];
    const seen = new Set();
    for (const raw of items) {
      if (!raw || !raw.label || seen.has(raw.label)) continue;
      const matchTarget = raw.filterText || raw.label;
      const rank = computeMatchRank(query, matchTarget, opts.isLocalScope || raw.isLocalScope);
      if (!rank.matched) continue;
      seen.add(raw.label);
      const isCallableKind =
        raw.kind === 'Function' ||
        raw.kind === Kind.Function ||
        raw.kind === 'Method' ||
        raw.kind === Kind.Method;
      const shouldAddParens =
        !raw.allowCustomInsert &&
        isCallableKind &&
        !opts.skipParens &&
        !opts.hasParenAfter &&
        !raw.noParens &&
        !raw.label.endsWith('?') &&
        !raw.label.includes('(');
      const rawInsert = raw.allowCustomInsert
        ? (raw.insert ?? raw.insertText ?? raw.label)
        : shouldAddParens
          ? `${raw.label}($0)`
          : raw.label;
      const item = mkItem(raw.label, raw.kind || Kind.Text, rawInsert, raw.doc, range, {
        isSnippet: Boolean((raw.allowCustomInsert && raw.isSnippet) || shouldAddParens),
        detail: raw.detail || raw.signature,
        query,
        isLocalScope: Boolean(opts.isLocalScope || raw.isLocalScope),
        filterText: raw.filterText
      });
      item.sortText = buildSortText(rank.tier, rank.subScore, matchTarget);
      out.push(item);
    }
    return out;
  };

  const wordRangeAt = (model, position) => {
    const word = model.getWordUntilPosition(position);
    return {
      range: {
        startLineNumber: position.lineNumber,
        endLineNumber: position.lineNumber,
        startColumn: word.startColumn,
        endColumn: word.endColumn
      },
      word: word.word
    };
  };

  // ---------------------------------------------------------------------------
  // 1. PYTHON PROVIDER
  // ---------------------------------------------------------------------------
  disposables.push(
    monaco.languages.registerCompletionItemProvider('python', {
      triggerCharacters: ['.', ' ', '(', ',', ':', '"', "'", '@', '{'],
      provideCompletionItems: (model, position) => {
        if (!getOptions().isCompletionEnabled()) return { suggestions: [] };
        const ctx = getCursorTokenContext(monaco, model, position);
        if (ctx.shouldSuppress) return { suggestions: [] };

        const line = model.getLineContent(position.lineNumber);
        const lineUntilCursor = line.substring(0, position.column - 1);
        const { range: defaultRange, word: queryWord } = wordRangeAt(model, position);
        const syms = extractPythonSymbols(monaco, model);

        // A. `from pkg.mod import sym` (check before `importMatch` so ` import sym` doesn't steal focus)
        const fromImpMatch = lineUntilCursor.match(/^\s*from\s+([a-zA-Z_0-9.]+)\s+import\s+([a-zA-Z_0-9,\s]*)$/);
        if (fromImpMatch) {
          const modName = fromImpMatch[1];
          const rawTail = fromImpMatch[2].split(',').pop() || '';
          const lastTok = (rawTail.match(/([a-zA-Z_0-9]+)$/) || ['', ''])[1];
          const replaceRange = {
            startLineNumber: position.lineNumber,
            endLineNumber: position.lineNumber,
            startColumn: position.column - lastTok.length,
            endColumn: position.column
          };
          const members = PY_MEMBERS[modName] || [];
          if (members.length > 0) {
            return {
              suggestions: rankAndMap(
                members.map((m) => ({ ...m, insert: m.label, isSnippet: false })),
                lastTok,
                replaceRange,
                { skipParens: true }
              )
            };
          }
          return { suggestions: [] };
        }

        // B. `import mod` or `from mod`
        const importMatch = lineUntilCursor.match(/^\s*(?:import|from)\s+([a-zA-Z_0-9.]*)$/);
        if (importMatch) {
          const q = importMatch[1];
          const replaceRange = {
            startLineNumber: position.lineNumber,
            endLineNumber: position.lineNumber,
            startColumn: position.column - q.length,
            endColumn: position.column
          };
          const modItems = PY_MODULES.map((m) => ({
            label: m.name,
            kind: Kind.Module,
            insert: m.name,
            doc: m.doc
          }));
          return { suggestions: rankAndMap(modItems, q, replaceRange) };
        }

        // C. Dot member access (never on float literals like 3.14!)
        if (!isFloatLiteralBeforeDot(lineUntilCursor)) {
          const dotMatch = lineUntilCursor.match(/([a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*)\.([a-zA-Z_]\w*)?$/);
          if (dotMatch) {
            const chain = dotMatch[1];
            const propPrefix = dotMatch[2] || '';
            const dotRange = {
              startLineNumber: position.lineNumber,
              endLineNumber: position.lineNumber,
              startColumn: position.column - propPrefix.length,
              endColumn: position.column
            };

            const parts = chain.split('.');
            const root = parts[0];
            let memberList = null;

            // 1) `self.` inside class
            if (root === 'self' && parts.length === 1 && syms?.classes) {
              // Find enclosing class
              let bestClass = null;
              for (const cls of Object.values(syms.classes)) {
                if (cls.line <= position.lineNumber && (!bestClass || cls.line > bestClass.line)) {
                  bestClass = cls;
                }
              }
              if (bestClass) {
                memberList = [
                  ...bestClass.attributes.map((a) => ({
                    label: a.name,
                    kind: Kind.Field,
                    insert: a.name,
                    doc: a.type ? `Attribute (${a.type}) of ${bestClass.name}` : `Attribute of ${bestClass.name}`,
                    isLocalScope: true
                  })),
                  ...bestClass.methods.map((m) => ({
                    label: m.name,
                    kind: Kind.Method,
                    insert: m.name,
                    detail: `def ${m.name}(${m.rawParams})`,
                    doc: m.doc || `Method of ${bestClass.name}`,
                    isLocalScope: true
                  }))
                ];
              }
            }

            // 2) Resolve module alias chain (e.g. `import numpy as n; n.random.` -> `numpy.random`)
            if (!memberList && syms?.imports?.[root]) {
              const resolvedChain = [syms.imports[root], ...parts.slice(1)].join('.');
              if (PY_MEMBERS[resolvedChain]) {
                memberList = PY_MEMBERS[resolvedChain];
              }
            }

            // 3) Resolve `from pkg import sub` (e.g. `from torch import nn; nn.`)
            if (!memberList && syms?.fromImports?.[root]) {
              const fi = syms.fromImports[root];
              const resolvedChain = [`${fi.module}.${fi.symbol}`, ...parts.slice(1)].join('.');
              if (PY_MEMBERS[resolvedChain]) {
                memberList = PY_MEMBERS[resolvedChain];
              }
            }

            // 4) Inferred variable type (e.g. `my_df.` -> DataFrame, `obj.` -> MyClass)
            if (!memberList && parts.length === 1 && syms?.varTypes?.[root]) {
              const vType = syms.varTypes[root];
              if (syms.classes?.[vType]) {
                const cls = syms.classes[vType];
                memberList = [
                  ...cls.attributes.map((a) => ({ label: a.name, kind: Kind.Field, insert: a.name, doc: `Attribute of ${vType}`, isLocalScope: true })),
                  ...cls.methods.filter((m) => m.name !== '__init__').map((m) => ({
                    label: m.name,
                    kind: Kind.Method,
                    insert: m.name,
                    detail: `def ${m.name}(${m.rawParams})`,
                    doc: m.doc || `Method of ${vType}`,
                    isLocalScope: true
                  }))
                ];
              } else if (PY_MEMBERS[vType]) {
                memberList = PY_MEMBERS[vType];
              }
            }

            // 5) Direct known module/alias lookup (np., pd., plt., os.path., etc.)
            if (!memberList && PY_MEMBERS[chain]) {
              memberList = PY_MEMBERS[chain];
            }

            if (memberList && memberList.length > 0) {
              return { suggestions: rankAndMap(memberList, propPrefix, dotRange, { isLocalScope: true, hasParenAfter: hasParenAfterCursor(model, position) }) };
            }

            // NEVER dump unrelated global keywords/builtins after an unresolved dot!
            return { suggestions: [] };
          }
        }

        // D. Top-level scope: Local symbols + Aliases + Builtins + Keywords + Snippets
        const candidates = [];

        if (syms) {
          for (const [alias, mod] of Object.entries(syms.imports)) {
            candidates.push({ label: alias, kind: Kind.Module, insert: alias, doc: `Imported module: ${mod}`, isLocalScope: true });
          }
          for (const [alias, info] of Object.entries(syms.fromImports)) {
            const origMember = PY_MEMBERS[info.module]?.find((m) => m.label === info.symbol);
            candidates.push({
              label: alias,
              kind: origMember?.kind || Kind.Function,
              insert: alias,
              detail: origMember?.signature,
              doc: origMember?.doc || `Imported from ${info.module}: ${info.symbol}`,
              isLocalScope: true
            });
          }
          for (const fn of syms.functions) {
            candidates.push({
              label: fn.name,
              kind: Kind.Function,
              insert: fn.name,
              detail: `def ${fn.name}(${fn.rawParams})${fn.returnType ? ` -> ${fn.returnType}` : ''}`,
              doc: fn.doc || `User-defined function \`${fn.name}\``,
              isLocalScope: true
            });
          }
          for (const cls of Object.values(syms.classes)) {
            candidates.push({
              label: cls.name,
              kind: Kind.Class,
              insert: cls.name,
              doc: cls.doc || `User-defined class \`${cls.name}\``,
              isLocalScope: true
            });
          }
          for (const v of syms.localVars) {
            const vt = syms.varTypes[v];
            candidates.push({
              label: v,
              kind: Kind.Variable,
              insert: v,
              doc: vt ? `Local variable (${vt})` : 'Local variable',
              isLocalScope: true
            });
          }
        }

        candidates.push(...PY_BUILTINS);
        for (const kw of PY_KEYWORDS) {
          candidates.push({ label: kw, kind: Kind.Keyword, insert: kw, doc: `Python keyword \`${kw}\`` });
        }

        return { suggestions: rankAndMap(candidates, queryWord, defaultRange, { hasParenAfter: hasParenAfterCursor(model, position), skipParens: /^\s*@/.test(lineUntilCursor) }) };
      }
    })
  );

  // ---------------------------------------------------------------------------
  // 2. C PROVIDER (100% SEPARATE from C++)
  // ---------------------------------------------------------------------------
  disposables.push(
    monaco.languages.registerCompletionItemProvider('c', {
      triggerCharacters: ['.', '>', '<', '(', ',', ' ', '"'],
      provideCompletionItems: (model, position) => {
        if (!getOptions().isCompletionEnabled()) return { suggestions: [] };
        const ctx = getCursorTokenContext(monaco, model, position);
        if (ctx.shouldSuppress) return { suggestions: [] };

        const line = model.getLineContent(position.lineNumber);
        const lineUntilCursor = line.substring(0, position.column - 1);
        const lineAfterCursor = line.substring(position.column - 1);
        const { range: defaultRange, word: queryWord } = wordRangeAt(model, position);
        const syms = extractCSymbols(monaco, model);

        // A. `#include <...>` (handles trailing `>` cleanly!)
        const incAngle = lineUntilCursor.match(/#\s*include\s*<([^>]*)$/);
        if (incAngle) {
          const typed = incAngle[1];
          const hasClosing = lineAfterCursor.startsWith('>');
          const replaceRange = {
            startLineNumber: position.lineNumber,
            endLineNumber: position.lineNumber,
            startColumn: position.column - typed.length,
            endColumn: position.column + (hasClosing ? 1 : 0)
          };
          const items = C_HEADERS.map((h) => ({
            label: `<${h.name}>`,
            filterText: h.name,
            kind: Kind.Module,
            insert: `${h.name}>`,
            allowCustomInsert: true,
            doc: h.doc
          }));
          return { suggestions: rankAndMap(items, typed, replaceRange) };
        }

        // B. Struct / Union member access (`n.` or `head->`), never on float literals!
        if (!isFloatLiteralBeforeDot(lineUntilCursor)) {
          const memMatch = lineUntilCursor.match(/([a-zA-Z_]\w*)\s*(\.|->)\s*([a-zA-Z_]\w*)?$/);
          if (memMatch) {
            const varName = memMatch[1];
            const propPrefix = memMatch[3] || '';
            const memRange = {
              startLineNumber: position.lineNumber,
              endLineNumber: position.lineNumber,
              startColumn: position.column - propPrefix.length,
              endColumn: position.column
            };

            const vInfo = syms?.variables?.[varName];
            if (vInfo?.structName && syms.structs[vInfo.structName]) {
              const fields = syms.structs[vInfo.structName].map((f) => ({
                label: f.name,
                kind: Kind.Field,
                insert: f.name,
                detail: `${f.type}${f.isPtr ? '*' : ''}`,
                doc: `Field \`${f.type}${f.isPtr ? ' *' : ' '}${f.name}\` of \`${vInfo.structName}\``,
                isLocalScope: true
              }));
              return { suggestions: rankAndMap(fields, propPrefix, memRange, { isLocalScope: true, hasParenAfter: hasParenAfterCursor(model, position) }) };
            }

            // If unknown variable, collect all declared struct fields as fallback or return empty
            const allStructFields = [];
            if (syms?.structs) {
              for (const [sName, fields] of Object.entries(syms.structs)) {
                for (const f of fields) {
                  allStructFields.push({
                    label: f.name,
                    kind: Kind.Field,
                    insert: f.name,
                    detail: `${sName}.${f.name}`,
                    doc: `Field \`${f.type}\` of \`${sName}\``
                  });
                }
              }
            }
            return { suggestions: rankAndMap(allStructFields, propPrefix, memRange, { hasParenAfter: hasParenAfterCursor(model, position) }) };
          }
        }

        // C. Top-level C scope (zero C++ STL!)
        const candidates = [];
        if (syms) {
          for (const fn of syms.functions) {
            candidates.push({
              label: fn.name,
              kind: Kind.Function,
              insert: fn.name,
              detail: `${fn.returnType} ${fn.name}(${fn.rawParams})`,
              doc: `User function \`${fn.returnType} ${fn.name}(${fn.rawParams})\``,
              isLocalScope: true
            });
          }
          for (const mc of syms.macros) {
            candidates.push({
              label: mc.name,
              kind: Kind.Constant,
              insert: mc.name,
              doc: `#define ${mc.name} ${mc.value}`,
              isLocalScope: true
            });
          }
          for (const [vName, vInfo] of Object.entries(syms.variables)) {
            candidates.push({
              label: vName,
              kind: Kind.Variable,
              insert: vName,
              doc: `Local variable (${vInfo.type}${vInfo.isPtr ? ' *' : ''})`,
              isLocalScope: true
            });
          }
          for (const sName of Object.keys(syms.structs)) {
            candidates.push({ label: sName, kind: Kind.Struct, insert: sName, doc: `Struct/Union \`${sName}\``, isLocalScope: true });
          }
          for (const en of syms.enums) {
            for (const ev of en.values) {
              candidates.push({ label: ev, kind: Kind.EnumMember, insert: ev, doc: `Enum constant (${en.name})`, isLocalScope: true });
            }
          }
        }

        candidates.push(...C_FUNCTIONS);
        candidates.push(...C_TYPES_AND_MACROS);
        for (const kw of C_KEYWORDS) {
          candidates.push({ label: kw, kind: Kind.Keyword, insert: kw, doc: `C keyword \`${kw}\`` });
        }

        return { suggestions: rankAndMap(candidates, queryWord, defaultRange, { hasParenAfter: hasParenAfterCursor(model, position), skipParens: /^\s*@/.test(lineUntilCursor) }) };
      }
    })
  );

  // ---------------------------------------------------------------------------
  // 3. C++ PROVIDER
  // ---------------------------------------------------------------------------
  disposables.push(
    monaco.languages.registerCompletionItemProvider('cpp', {
      triggerCharacters: ['.', ':', '>', '<', '(', ',', ' ', '"'],
      provideCompletionItems: (model, position) => {
        if (!getOptions().isCompletionEnabled()) return { suggestions: [] };
        const ctx = getCursorTokenContext(monaco, model, position);
        if (ctx.shouldSuppress) return { suggestions: [] };

        const line = model.getLineContent(position.lineNumber);
        const lineUntilCursor = line.substring(0, position.column - 1);
        const lineAfterCursor = line.substring(position.column - 1);
        const { range: defaultRange, word: queryWord } = wordRangeAt(model, position);
        const syms = extractCppSymbols(monaco, model);

        // A. `#include <...>` (fixes double `>>` when `>` is already auto-closed!)
        const incAngle = lineUntilCursor.match(/#\s*include\s*<([^>]*)$/);
        if (incAngle) {
          const typed = incAngle[1];
          const hasClosing = lineAfterCursor.startsWith('>');
          const replaceRange = {
            startLineNumber: position.lineNumber,
            endLineNumber: position.lineNumber,
            startColumn: position.column - typed.length,
            endColumn: position.column + (hasClosing ? 1 : 0)
          };
          const items = CPP_HEADERS.map((h) => ({
            label: `<${h}>`,
            filterText: h,
            kind: Kind.Module,
            insert: `${h}>`,
            allowCustomInsert: true,
            doc: `C++ Standard Library Header <${h}>`
          }));
          return { suggestions: rankAndMap(items, typed, replaceRange, { skipParens: true }) };
        }

        // B. `std::` completions (filtered by typed prefix!)
        const stdMatch = lineUntilCursor.match(/std::([a-zA-Z_]\w*)?$/);
        if (stdMatch) {
          const prefix = stdMatch[1] || '';
          const stdRange = {
            startLineNumber: position.lineNumber,
            endLineNumber: position.lineNumber,
            startColumn: position.column - prefix.length,
            endColumn: position.column
          };
          return { suggestions: rankAndMap(CPP_STD_ITEMS, prefix, stdRange, { hasParenAfter: hasParenAfterCursor(model, position) }) };
        }

        // C. Member access (`vec.`, `ptr->`, `this->`, `uptr->`, `it->`)
        if (!isFloatLiteralBeforeDot(lineUntilCursor)) {
          const memMatch = lineUntilCursor.match(/([a-zA-Z_]\w*)\s*(\.|->)\s*([a-zA-Z_]\w*)?$/);
          if (memMatch) {
            const varName = memMatch[1];
            const op = memMatch[2];
            const propPrefix = memMatch[3] || '';
            const memRange = {
              startLineNumber: position.lineNumber,
              endLineNumber: position.lineNumber,
              startColumn: position.column - propPrefix.length,
              endColumn: position.column
            };
            const hasParen = hasParenAfterCursor(model, position);

            // 1) `this->` inside class/struct
            if (varName === 'this' && op === '->' && syms?.classes) {
              const allMembers = [];
              for (const cls of Object.values(syms.classes)) {
                for (const f of cls.fields) {
                  allMembers.push({ label: f.name, kind: Kind.Field, insert: f.name, detail: f.type, doc: `Member field of ${cls.name}`, isLocalScope: true });
                }
                for (const m of cls.methods) {
                  allMembers.push({ label: m.name, kind: Kind.Method, insert: m.name, doc: `Method of ${cls.name}`, isLocalScope: true });
                }
              }
              if (allMembers.length > 0) {
                return { suggestions: rankAndMap(allMembers, propPrefix, memRange, { isLocalScope: true, hasParenAfter: hasParen }) };
              }
            }

            const vInfo = syms?.variables?.[varName];
            if (vInfo) {
              // Smart pointer `->` dereferences inner type T!
              if (vInfo.containerType === 'smart_ptr' && op === '->' && vInfo.innerType) {
                const innerClean = vInfo.innerType.replace(/^std::/, '').split('<')[0].trim();
                if (syms.classes?.[innerClean]) {
                  const cls = syms.classes[innerClean];
                  const items = [
                    ...cls.fields.map((f) => ({ label: f.name, kind: Kind.Field, insert: f.name, detail: f.type, doc: `Field of ${innerClean}`, isLocalScope: true })),
                    ...cls.methods.map((m) => ({ label: m.name, kind: Kind.Method, insert: m.name, doc: `Method of ${innerClean}`, isLocalScope: true }))
                  ];
                  return { suggestions: rankAndMap(items, propPrefix, memRange, { isLocalScope: true, hasParenAfter: hasParen }) };
                }
                if (CPP_CONTAINER_MEMBERS[innerClean]) {
                  return { suggestions: rankAndMap(CPP_CONTAINER_MEMBERS[innerClean], propPrefix, memRange, { isLocalScope: true, hasParenAfter: hasParen }) };
                }
              }

              // User class/struct instance or pointer
              if (vInfo.userClass && syms.classes?.[vInfo.userClass]) {
                const cls = syms.classes[vInfo.userClass];
                const items = [
                  ...cls.fields.map((f) => ({ label: f.name, kind: Kind.Field, insert: f.name, detail: f.type, doc: `Field of ${vInfo.userClass}`, isLocalScope: true })),
                  ...cls.methods.map((m) => ({ label: m.name, kind: Kind.Method, insert: m.name, doc: `Method of ${vInfo.userClass}`, isLocalScope: true }))
                ];
                return { suggestions: rankAndMap(items, propPrefix, memRange, { isLocalScope: true, hasParenAfter: hasParen }) };
              }

              // Specific STL container
              if (vInfo.containerType && CPP_CONTAINER_MEMBERS[vInfo.containerType]) {
                return { suggestions: rankAndMap(CPP_CONTAINER_MEMBERS[vInfo.containerType], propPrefix, memRange, { isLocalScope: true, hasParenAfter: hasParen }) };
              }
            }

            // Unresolved dot/arrow -> return empty instead of polluting with keywords/main
            return { suggestions: [] };
          }
        }

        // D. Top-level C++ scope
        const candidates = [];
        if (syms) {
          for (const fn of syms.functions) {
            candidates.push({
              label: fn.name,
              kind: Kind.Function,
              insert: fn.name,
              detail: `${fn.returnType} ${fn.name}(${fn.rawParams})`,
              doc: `User function \`${fn.returnType} ${fn.name}(${fn.rawParams})\``,
              isLocalScope: true
            });
          }
          for (const cls of Object.values(syms.classes)) {
            candidates.push({ label: cls.name, kind: Kind.Class, insert: cls.name, doc: `Class/Struct \`${cls.name}\``, isLocalScope: true });
          }
          for (const [vName, vInfo] of Object.entries(syms.variables)) {
            candidates.push({ label: vName, kind: Kind.Variable, insert: vName, doc: `Variable (${vInfo.rawType})`, isLocalScope: true });
          }
          for (const mc of syms.macros) {
            candidates.push({ label: mc.name, kind: Kind.Constant, insert: mc.name, doc: `#define ${mc.name} ${mc.value}`, isLocalScope: true });
          }
          for (const td of Object.keys(syms.typedefs)) {
            candidates.push({ label: td, kind: Kind.TypeParameter, insert: td, doc: `Type alias \`${syms.typedefs[td]}\``, isLocalScope: true });
          }
        }

        if (syms?.usingNamespaceStd) {
          candidates.push(...CPP_STD_ITEMS);
        }
        for (const kw of CPP_KEYWORDS) {
          candidates.push({ label: kw, kind: Kind.Keyword, insert: kw, doc: `C++ keyword \`${kw}\`` });
        }

        return { suggestions: rankAndMap(candidates, queryWord, defaultRange, { hasParenAfter: hasParenAfterCursor(model, position), skipParens: /^\s*@/.test(lineUntilCursor) }) };
      }
    })
  );

  // ---------------------------------------------------------------------------
  // 4. JAVA PROVIDER
  // ---------------------------------------------------------------------------
  disposables.push(
    monaco.languages.registerCompletionItemProvider('java', {
      triggerCharacters: ['.', '(', ',', ' ', '<'],
      provideCompletionItems: (model, position) => {
        if (!getOptions().isCompletionEnabled()) return { suggestions: [] };
        const ctx = getCursorTokenContext(monaco, model, position);
        if (ctx.shouldSuppress) return { suggestions: [] };

        const line = model.getLineContent(position.lineNumber);
        const lineUntilCursor = line.substring(0, position.column - 1);
        const { range: defaultRange, word: queryWord } = wordRangeAt(model, position);
        const syms = extractJavaSymbols(model);

        const impM = lineUntilCursor.match(/import\s+java\.([a-zA-Z_0-9.*]*)$/);
        if (impM) {
          const q = impM[1];
          const r = {
            startLineNumber: position.lineNumber,
            endLineNumber: position.lineNumber,
            startColumn: position.column - q.length,
            endColumn: position.column
          };
          return {
            suggestions: rankAndMap(
              JAVA_IMPORTS.map((p) => ({ label: p, kind: Kind.Module, insert: p, doc: `Import java.${p}` })),
              q,
              r,
              { skipParens: true }
            )
          };
        }

        if (!isFloatLiteralBeforeDot(lineUntilCursor)) {
          const dotM = lineUntilCursor.match(/([a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*)\.([a-zA-Z_]\w*)?$/);
          if (dotM) {
            const obj = dotM[1];
            const prefix = dotM[2] || '';
            const dotRange = {
              startLineNumber: position.lineNumber,
              endLineNumber: position.lineNumber,
              startColumn: position.column - prefix.length,
              endColumn: position.column
            };
            const hasParen = hasParenAfterCursor(model, position);

            if (JAVA_CLASS_MEMBERS[obj]) {
              return { suggestions: rankAndMap(JAVA_CLASS_MEMBERS[obj], prefix, dotRange, { isLocalScope: true, hasParenAfter: hasParen }) };
            }
            const vType = syms?.variables?.[obj];
            if (vType && JAVA_CLASS_MEMBERS[vType]) {
              return { suggestions: rankAndMap(JAVA_CLASS_MEMBERS[vType], prefix, dotRange, { isLocalScope: true, hasParenAfter: hasParen }) };
            }
            return { suggestions: [] };
          }
        }

        const candidates = [];
        if (syms) {
          for (const m of syms.methods) {
            candidates.push({ label: m.name, kind: Kind.Method, insert: m.name, doc: `${m.returnType} ${m.name}(${m.rawParams})`, isLocalScope: true });
          }
          for (const [v, t] of Object.entries(syms.variables)) {
            candidates.push({ label: v, kind: Kind.Variable, insert: v, doc: `Variable (${t})`, isLocalScope: true });
          }
        }
        candidates.push(...JAVA_BUILTINS);
        for (const kw of JAVA_KEYWORDS) {
          candidates.push({ label: kw, kind: Kind.Keyword, insert: kw, doc: `Java keyword \`${kw}\`` });
        }

        return { suggestions: rankAndMap(candidates, queryWord, defaultRange, { hasParenAfter: hasParenAfterCursor(model, position), skipParens: /^\s*@/.test(lineUntilCursor) }) };
      }
    })
  );

  // ---------------------------------------------------------------------------
  // 5. JAVASCRIPT / TYPESCRIPT / REACT (+ INLINE <script> IN HTML) PROVIDER
  // ---------------------------------------------------------------------------
  const isInsideHtmlScriptBlock = (model, position) => {
    const startLine = Math.max(1, position.lineNumber - 500);
    const parts = [];
    for (let ln = startLine; ln < position.lineNumber; ln += 1) {
      parts.push(model.getLineContent(ln));
    }
    const curLine = model.getLineContent(position.lineNumber) || '';
    parts.push(curLine.substring(0, Math.max(0, position.column - 1)));
    const before = parts.join('\n');

    let inScript = false;
    const tagRe = /<\/?(script)(?:\s[^>]*?)?(\/?)>/gi;
    let m;
    while ((m = tagRe.exec(before)) !== null) {
      if (m[0].startsWith('</')) inScript = false;
      else if (m[2] !== '/') inScript = true;
    }
    return inScript;
  };

  const provideJsTsCompletions = (model, position, symLang) => {
    if (!getOptions().isCompletionEnabled()) return { suggestions: [] };
    const ctx = getCursorTokenContext(monaco, model, position);
    if (ctx.shouldSuppress) return { suggestions: [] };

    const line = model.getLineContent(position.lineNumber);
    const lineUntilCursor = line.substring(0, position.column - 1);
    const { range, word } = wordRangeAt(model, position);
    const syms = extractGenericSymbols(model, symLang);
    const hasParen = hasParenAfterCursor(model, position);

    if (!isFloatLiteralBeforeDot(lineUntilCursor)) {
      const dotM = lineUntilCursor.match(/([a-zA-Z_$][\w$]*)\.([a-zA-Z_$][\w$]*)?$/);
      if (dotM) {
        const obj = dotM[1];
        const prefix = dotM[2] || '';
        const dotRange = {
          startLineNumber: position.lineNumber,
          endLineNumber: position.lineNumber,
          startColumn: position.column - prefix.length,
          endColumn: position.column
        };
        const members = JS_TS_MEMBERS[obj] || JS_TS_INSTANCE_METHODS;
        return {
          suggestions: rankAndMap(members, prefix, dotRange, {
            isLocalScope: Boolean(JS_TS_MEMBERS[obj]),
            hasParenAfter: hasParen
          })
        };
      }
    }

    const candidates = [];
    if (syms) {
      for (const fn of syms.functions) {
        candidates.push({
          label: fn.name,
          kind: Kind.Function,
          insert: fn.name,
          doc: `function ${fn.name}(${fn.rawParams})`,
          isLocalScope: true
        });
      }
      for (const v of syms.variables) {
        candidates.push({ label: v, kind: Kind.Variable, insert: v, doc: 'Local variable', isLocalScope: true });
      }
    }
    candidates.push(...JS_TS_GLOBALS);

    return { suggestions: rankAndMap(candidates, word, range, { hasParenAfter: hasParen }) };
  };

  for (const jsLang of ['javascript', 'typescript']) {
    disposables.push(
      monaco.languages.registerCompletionItemProvider(jsLang, {
        triggerCharacters: ['.', '('],
        provideCompletionItems: (model, position) => provideJsTsCompletions(model, position, jsLang)
      })
    );
  }

  disposables.push(
    monaco.languages.registerCompletionItemProvider('html', {
      triggerCharacters: ['.', '('],
      provideCompletionItems: (model, position) => {
        if (!getOptions().isCompletionEnabled()) return { suggestions: [] };
        if (!isInsideHtmlScriptBlock(model, position)) return { suggestions: [] };
        return provideJsTsCompletions(model, position, 'javascript');
      }
    })
  );

  // ---------------------------------------------------------------------------
  // 6. SQL PROVIDER
  // ---------------------------------------------------------------------------
  disposables.push(
    monaco.languages.registerCompletionItemProvider('sql', {
      triggerCharacters: [' ', '(', ',', '.'],
      provideCompletionItems: (model, position) => {
        if (!getOptions().isCompletionEnabled()) return { suggestions: [] };
        const ctx = getCursorTokenContext(monaco, model, position);
        if (ctx.shouldSuppress) return { suggestions: [] };

        const line = model.getLineContent(position.lineNumber);
        const lineUntilCursor = line.substring(0, position.column - 1);
        const { range, word } = wordRangeAt(model, position);
        const syms = extractSqlSymbols(monaco, model);

        const dotM = lineUntilCursor.match(/([a-zA-Z_]\w*)\.([a-zA-Z_]\w*)?$/);
        if (dotM) {
          const ident = dotM[1].toLowerCase();
          const colPrefix = dotM[2] || '';
          const dotRange = {
            startLineNumber: position.lineNumber,
            endLineNumber: position.lineNumber,
            startColumn: position.column - colPrefix.length,
            endColumn: position.column
          };
          const tblName = syms?.aliases?.[ident] || ident;
          const tbl = syms?.tables?.[tblName];
          if (tbl) {
            return {
              suggestions: rankAndMap(
                tbl.columns.map((c) => ({ label: c.name, kind: Kind.Field, insert: c.name, detail: c.type, doc: `Column \`${tbl.name}.${c.name}\` (${c.type})`, isLocalScope: true })),
                colPrefix,
                dotRange,
                { isLocalScope: true, skipParens: true }
              )
            };
          }
          return { suggestions: [] };
        }

        const candidates = [];
        if (syms?.tables) {
          for (const tbl of Object.values(syms.tables)) {
            candidates.push({ label: tbl.name, kind: Kind.Struct, insert: tbl.name, doc: `Table \`${tbl.name}\` (${tbl.columns.length} cols)`, isLocalScope: true });
            for (const c of tbl.columns) {
              candidates.push({ label: c.name, kind: Kind.Field, insert: c.name, detail: `${tbl.name}.${c.name} (${c.type})`, doc: `Column of ${tbl.name}`, isLocalScope: true });
            }
          }
        }
        for (const kw of SQL_KEYWORDS) {
          candidates.push({ label: kw, kind: Kind.Keyword, insert: kw, doc: `SQL keyword: ${kw}` });
        }
        for (const fn of SQL_FUNCTIONS) {
          candidates.push({ ...fn, kind: Kind.Function });
        }

        return { suggestions: rankAndMap(candidates, word, range, { skipParens: true }) };
      }
    })
  );

  // ---------------------------------------------------------------------------
  // 7. GO PROVIDER
  // ---------------------------------------------------------------------------
  disposables.push(
    monaco.languages.registerCompletionItemProvider('go', {
      triggerCharacters: ['.', '(', ' ', '"'],
      provideCompletionItems: (model, position) => {
        if (!getOptions().isCompletionEnabled()) return { suggestions: [] };
        const ctx = getCursorTokenContext(monaco, model, position);
        if (ctx.shouldSuppress) return { suggestions: [] };

        const line = model.getLineContent(position.lineNumber);
        const lineUntilCursor = line.substring(0, position.column - 1);
        const { range, word } = wordRangeAt(model, position);
        const syms = extractGenericSymbols(model, 'go');
        const hasParen = hasParenAfterCursor(model, position);

        if (!isFloatLiteralBeforeDot(lineUntilCursor)) {
          const dotM = lineUntilCursor.match(/([a-zA-Z_]\w*)\.([a-zA-Z_]\w*)?$/);
          if (dotM) {
            const pkg = dotM[1];
            const prefix = dotM[2] || '';
            const dotRange = {
              startLineNumber: position.lineNumber,
              endLineNumber: position.lineNumber,
              startColumn: position.column - prefix.length,
              endColumn: position.column
            };
            if (GO_PACKAGES[pkg]) {
              return { suggestions: rankAndMap(GO_PACKAGES[pkg], prefix, dotRange, { isLocalScope: true, hasParenAfter: hasParen }) };
            }
            return { suggestions: [] };
          }
        }

        const candidates = [];
        if (syms) {
          for (const fn of syms.functions) {
            candidates.push({ label: fn.name, kind: Kind.Function, insert: fn.name, doc: `func ${fn.name}(${fn.rawParams})`, isLocalScope: true });
          }
          for (const v of syms.variables) {
            candidates.push({ label: v, kind: Kind.Variable, insert: v, doc: 'Local Go variable', isLocalScope: true });
          }
        }
        for (const pkg of Object.keys(GO_PACKAGES)) {
          candidates.push({ label: pkg, kind: Kind.Module, insert: pkg, doc: `Go standard package \`${pkg}\`` });
        }
        candidates.push(...GO_BUILTINS);
        for (const kw of GO_KEYWORDS) {
          candidates.push({ label: kw, kind: Kind.Keyword, insert: kw, doc: `Go keyword \`${kw}\`` });
        }

        return { suggestions: rankAndMap(candidates, word, range, { hasParenAfter: hasParen }) };
      }
    })
  );

  // ---------------------------------------------------------------------------
  // 8. RUST PROVIDER
  // ---------------------------------------------------------------------------
  disposables.push(
    monaco.languages.registerCompletionItemProvider('rust', {
      triggerCharacters: ['.', ':', '!', '(', ' ', '"'],
      provideCompletionItems: (model, position) => {
        if (!getOptions().isCompletionEnabled()) return { suggestions: [] };
        const ctx = getCursorTokenContext(monaco, model, position);
        if (ctx.shouldSuppress) return { suggestions: [] };

        const line = model.getLineContent(position.lineNumber);
        const lineUntilCursor = line.substring(0, position.column - 1);
        const { range, word } = wordRangeAt(model, position);
        const syms = extractGenericSymbols(model, 'rust');
        const hasParen = hasParenAfterCursor(model, position);

        if (!isFloatLiteralBeforeDot(lineUntilCursor)) {
          const dotM = lineUntilCursor.match(/([a-zA-Z_]\w*)\.([a-zA-Z_]\w*)?$/);
          if (dotM) {
            const prefix = dotM[2] || '';
            const dotRange = {
              startLineNumber: position.lineNumber,
              endLineNumber: position.lineNumber,
              startColumn: position.column - prefix.length,
              endColumn: position.column
            };
            return { suggestions: rankAndMap(RUST_METHODS, prefix, dotRange, { hasParenAfter: hasParen }) };
          }
        }

        const candidates = [];
        if (syms) {
          for (const fn of syms.functions) {
            candidates.push({ label: fn.name, kind: Kind.Function, insert: fn.name, doc: `fn ${fn.name}(${fn.rawParams})`, isLocalScope: true });
          }
          for (const v of syms.variables) {
            candidates.push({ label: v, kind: Kind.Variable, insert: v, doc: 'Local Rust binding', isLocalScope: true });
          }
        }
        candidates.push(...RUST_BUILTINS);
        for (const kw of RUST_KEYWORDS) {
          candidates.push({ label: kw, kind: Kind.Keyword, insert: kw, doc: `Rust keyword/type \`${kw}\`` });
        }

        return { suggestions: rankAndMap(candidates, word, range, { hasParenAfter: hasParen }) };
      }
    })
  );

  // ---------------------------------------------------------------------------
  // 9. PHP, RUBY, R, SHELL PROVIDERS
  // ---------------------------------------------------------------------------
  const registerSimplePolyglot = (langId, triggerChars, staticItems) => {
    disposables.push(
      monaco.languages.registerCompletionItemProvider(langId, {
        triggerCharacters: triggerChars,
        provideCompletionItems: (model, position) => {
          if (!getOptions().isCompletionEnabled()) return { suggestions: [] };
          const ctx = getCursorTokenContext(monaco, model, position);
          if (ctx.shouldSuppress) return { suggestions: [] };

          const { range, word } = wordRangeAt(model, position);
          const syms = extractGenericSymbols(model, langId);
          const candidates = [];
          if (syms) {
            for (const fn of syms.functions) {
              candidates.push({ label: fn.name, kind: Kind.Function, insert: fn.name, doc: `User function ${fn.name}(${fn.rawParams})`, isLocalScope: true });
            }
            for (const v of syms.variables) {
              candidates.push({ label: v, kind: Kind.Variable, insert: v, doc: `Local variable ${v}`, isLocalScope: true });
            }
          }
          candidates.push(...staticItems.filter((x) => x.kind !== 'Snippet'));
          return {
            suggestions: rankAndMap(candidates, word, range, {
              hasParenAfter: hasParenAfterCursor(model, position),
              skipParens: langId === 'shell'
            })
          };
        }
      })
    );
  };

  registerSimplePolyglot('php', ['$', '-', '>', '(', ' '], PHP_BUILTINS);
  registerSimplePolyglot('ruby', ['.', ':', ' '], RUBY_ITEMS);
  registerSimplePolyglot('r', ['$', '(', ' ', '.'], R_ITEMS);
  registerSimplePolyglot('shell', ['$', ' ', '-'], SHELL_ITEMS);

  return disposables;
}
