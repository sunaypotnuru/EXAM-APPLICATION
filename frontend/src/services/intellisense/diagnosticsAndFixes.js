/**
 * Real-Time Client Diagnostics, Quick Fixes & Offline Document Formatter
 * - Debounced (~350ms) live linting per model under marker owner 'uai-lint' (never clobbering 'uai')
 * - Comment/string-aware bracket/quote matching + Python, C, and C++ semantic/style checks
 * - 1-click CodeAction Quick Fixes for missing #includes, missing imports, missing colons
 * - Offline DocumentFormattingEditProvider for python, c, cpp, java, sql, go, rust, shell
 */

import { C_REQUIRED_HEADER_MAP, CPP_REQUIRED_HEADER_MAP } from './cCppData.js';
import { extractPythonSymbols, extractCSymbols, extractCppSymbols } from './symbolExtractor.js';

const LINT_OWNER = 'uai-lint';

const COMMON_PY_IMPORT_SNIPPETS = {
  np: 'import numpy as np',
  pd: 'import pandas as pd',
  plt: 'import matplotlib.pyplot as plt',
  sns: 'import seaborn as sns',
  math: 'import math',
  re: 'import re',
  json: 'import json',
  os: 'import os',
  sys: 'import sys',
  random: 'import random',
  time: 'import time',
  torch: 'import torch',
  nn: 'import torch.nn as nn',
  sqlite3: 'import sqlite3',
  cv2: 'import cv2'
};

// =============================================================================
// COMMENT & STRING-AWARE BRACKET / QUOTE LINTER
// =============================================================================
function lintBracketsAndQuotes(code, langId, monaco) {
  const markers = [];
  const stack = [];
  const pairs = { '(': ')', '[': ']', '{': '}' };
  const closers = { ')': '(', ']': '[', '}': '{' };

  const lines = code.split(/\r?\n/);
  let inBlockComment = false;
  let inTripleQuote = null; // '"""' or "'''" (Python)
  let inMultilineRaw = null; // { delim: '`' | '"#...' | "'" | '"' }

  for (let row = 0; row < lines.length; row++) {
    const lineNum = row + 1;
    const line = lines[row];
    let i = 0;

    while (i < line.length) {
      const ch = line[i];
      const next = line[i + 1];

      // Multi-line block comment (C/C++/Java/Go/Rust/PHP/SQL)
      if (inBlockComment) {
        if (ch === '*' && next === '/') {
          inBlockComment = false;
          i += 2;
        } else {
          i++;
        }
        continue;
      }

      // Python triple-quoted string
      if (inTripleQuote) {
        if (line.startsWith(inTripleQuote, i)) {
          inTripleQuote = null;
          i += 3;
        } else {
          i++;
        }
        continue;
      }

      // Multi-line raw/quoted strings (Go `` `...` ``, Rust `r#"..."#`, SQL/PHP `'...'`/`"..."`)
      if (inMultilineRaw) {
        if (inMultilineRaw.mode === 'backtick') {
          if (ch === '`') {
            inMultilineRaw = null;
          }
          i++;
          continue;
        }
        if (inMultilineRaw.mode === 'rust_raw') {
          if (line.startsWith(inMultilineRaw.endDelim, i)) {
            i += inMultilineRaw.endDelim.length;
            inMultilineRaw = null;
          } else {
            i++;
          }
          continue;
        }
        if (inMultilineRaw.mode === 'quote') {
          if (langId === 'sql' && inMultilineRaw.quote === "'" && ch === "'" && next === "'") {
            i += 2;
            continue;
          }
          if (langId !== 'sql' && ch === '\\') {
            i += 2;
            continue;
          }
          if (ch === inMultilineRaw.quote) {
            inMultilineRaw = null;
          }
          i++;
          continue;
        }
      }

      // Line comments
      if (['python', 'ruby', 'r', 'shell'].includes(langId) && ch === '#') {
        break;
      }
      if (langId === 'sql' && ch === '-' && next === '-') {
        break;
      }
      if (['c', 'cpp', 'java', 'go', 'rust', 'php'].includes(langId) && ch === '/' && next === '/') {
        break;
      }
      if (['c', 'cpp', 'java', 'go', 'rust', 'php', 'sql'].includes(langId) && ch === '/' && next === '*') {
        inBlockComment = true;
        i += 2;
        continue;
      }

      // Python triple quotes
      if (langId === 'python' && (line.startsWith('"""', i) || line.startsWith("'''", i))) {
        inTripleQuote = line.slice(i, i + 3);
        i += 3;
        continue;
      }

      // Go raw backtick string (multiline)
      if (langId === 'go' && ch === '`') {
        inMultilineRaw = { mode: 'backtick' };
        i++;
        continue;
      }

      // Rust raw string r"..." / r#"..."# (multiline)
      if (langId === 'rust' && (ch === 'r' || ch === 'b')) {
        const rawM = line.slice(i).match(/^(?:b?r)(#*)"/);
        if (rawM) {
          inMultilineRaw = { mode: 'rust_raw', endDelim: `"${rawM[1]}` };
          i += rawM[0].length;
          continue;
        }
      }

      // Rust lifetimes ('a, 'static) — skip if not a valid char literal
      if (langId === 'rust' && ch === "'") {
        const charLit = line.slice(i).match(/^'(?:\\.|[^'\\])'/);
        if (charLit) {
          i += charLit[0].length;
          continue;
        }
        // Otherwise treat as lifetime identifier `'a`
        if (/^'[a-zA-Z_]/.test(line.slice(i))) {
          i += 2;
          continue;
        }
      }

      // String / char literals (multiline allowed in SQL/PHP single quotes; single-line in others)
      if (ch === '"' || ch === "'") {
        const quote = ch;
        const startCol = i + 1;
        i++;
        let closed = false;
        while (i < line.length) {
          if (langId === 'sql' && quote === "'" && line[i] === "'" && line[i + 1] === "'") {
            i += 2;
            continue;
          }
          if (langId !== 'sql' && line[i] === '\\') {
            i += 2;
            continue;
          }
          if (line[i] === quote) {
            closed = true;
            i++;
            break;
          }
          i++;
        }
        if (!closed) {
          if (['sql', 'php', 'ruby'].includes(langId)) {
            inMultilineRaw = { mode: 'quote', quote };
          } else {
            markers.push({
              startLineNumber: lineNum,
              startColumn: startCol,
              endLineNumber: lineNum,
              endColumn: line.length + 1,
              message: `Unclosed string literal (${quote})`,
              severity: monaco.MarkerSeverity.Error
            });
          }
        }
        continue;
      }

      // C/C++ #include <...> — ignore < > as brackets, skip rest of directive line
      if ((langId === 'c' || langId === 'cpp') && ch === '#' && /^\s*#\s*include\b/.test(line)) {
        break;
      }

      if (pairs[ch]) {
        stack.push({ ch, line: lineNum, col: i + 1 });
      } else if (closers[ch]) {
        if (stack.length === 0) {
          markers.push({
            startLineNumber: lineNum,
            startColumn: i + 1,
            endLineNumber: lineNum,
            endColumn: i + 2,
            message: `Unexpected closing '${ch}'`,
            severity: monaco.MarkerSeverity.Error
          });
        } else {
          const top = stack[stack.length - 1];
          if (pairs[top.ch] === ch) {
            stack.pop();
          } else {
            markers.push({
              startLineNumber: lineNum,
              startColumn: i + 1,
              endLineNumber: lineNum,
              endColumn: i + 2,
              message: `Mismatched '${ch}' (expected '${pairs[top.ch]}' for '${top.ch}' at line ${top.line})`,
              severity: monaco.MarkerSeverity.Error
            });
            stack.pop();
          }
        }
      }

      i++;
    }
  }

  for (const unclosed of stack) {
    markers.push({
      startLineNumber: unclosed.line,
      startColumn: unclosed.col,
      endLineNumber: unclosed.line,
      endColumn: unclosed.col + 1,
      message: `Unclosed '${unclosed.ch}'`,
      severity: monaco.MarkerSeverity.Error
    });
  }

  return markers;
}

// =============================================================================
// PYTHON SPECIFIC LINTING
// =============================================================================
function lintPython(model, monaco, includeImportHints = true) {
  const code = model.getValue();
  const markers = lintBracketsAndQuotes(code, 'python', monaco);
  const syms = extractPythonSymbols(monaco, model);
  const lines = code.split(/\r?\n/);

  let hasSpaces = false;
  let hasTabs = false;
  let parenDepth = 0;
  let tripleQuote = null;

  for (let idx = 0; idx < lines.length; idx++) {
    const lineNum = idx + 1;
    const raw = lines[idx];
    const trimmed = raw.trim();
    if (!trimmed) continue;

    // Strip/track multiline Python triple-quoted strings while preserving exact character column indices
    let scanPos = 0;
    let codeNoStrRaw = '';
    if (tripleQuote) {
      const endIdx = raw.indexOf(tripleQuote);
      if (endIdx === -1) continue;
      tripleQuote = null;
      codeNoStrRaw += ' '.repeat(endIdx + 3);
      scanPos = endIdx + 3;
    }
    while (scanPos < raw.length) {
      const rest = raw.slice(scanPos);
      if (rest.startsWith('#')) {
        codeNoStrRaw += ' '.repeat(raw.length - scanPos);
        break;
      }
      if (rest.startsWith('"""') || rest.startsWith("'''")) {
        const delim = rest.slice(0, 3);
        const closeIdx = raw.indexOf(delim, scanPos + 3);
        if (closeIdx === -1) {
          tripleQuote = delim;
          codeNoStrRaw += ' '.repeat(raw.length - scanPos);
          scanPos = raw.length;
          break;
        }
        const spanLen = (closeIdx + 3) - scanPos;
        codeNoStrRaw += `""${' '.repeat(Math.max(0, spanLen - 2))}`;
        scanPos = closeIdx + 3;
        continue;
      }
      const ch = raw[scanPos];
      if (ch === '"' || ch === "'") {
        let j = scanPos + 1;
        while (j < raw.length) {
          if (raw[j] === '\\') { j += 2; continue; }
          if (raw[j] === ch) { j += 1; break; }
          j += 1;
        }
        const spanLen = Math.min(raw.length, j) - scanPos;
        codeNoStrRaw += spanLen >= 2 ? `""${' '.repeat(spanLen - 2)}` : ' ';
        scanPos = j;
        continue;
      }
      codeNoStrRaw += ch;
      scanPos += 1;
    }
    const codeNoStr = codeNoStrRaw.trim();
    if (!codeNoStr) continue;

    // 1. Mixed tabs & spaces
    const leading = raw.match(/^([ \t]+)/);
    if (leading) {
      if (leading[1].includes(' ')) hasSpaces = true;
      if (leading[1].includes('\t')) hasTabs = true;
      if (leading[1].includes(' ') && leading[1].includes('\t')) {
        markers.push({
          startLineNumber: lineNum,
          startColumn: 1,
          endLineNumber: lineNum,
          endColumn: leading[1].length + 1,
          message: 'Mixed tabs and spaces in indentation',
          severity: monaco.MarkerSeverity.Warning
        });
      }
    }

    if (parenDepth === 0) {
      // 2. Missing trailing `:` on Python block headers (allow single-line suites like `if x: return 1`)
      const blockHeader = codeNoStr.match(/^(?:async\s+)?(def|class|if|elif|else|for|while|try|except|finally|with)\b(.*)$/);
      if (blockHeader) {
        const kw = blockHeader[1];
        const rest = blockHeader[2].trim();
        const opens = (codeNoStr.match(/[([{]/g) || []).length;
        const closes = (codeNoStr.match(/[)\]}]/g) || []).length;
        const netParens = opens - closes;
        const isOneLinerLambdaOrTernary = kw === 'if' && !trimmed.startsWith('if') && !trimmed.startsWith('elif');
        let hasUnbracketedColon = false;
        let bDepth = 0;
        for (const ch of rest) {
          if (ch === '(' || ch === '[' || ch === '{') bDepth += 1;
          else if ((ch === ')' || ch === ']' || ch === '}') && bDepth > 0) bDepth -= 1;
          else if (ch === ':' && bDepth === 0) { hasUnbracketedColon = true; break; }
        }
        if (!isOneLinerLambdaOrTernary && netParens === 0 && !hasUnbracketedColon && !codeNoStr.endsWith('\\')) {
          const startsWithHeader = /^(?:async\s+)?(?:def|class|if|elif|else|for|while|try|except|finally|with)\b/.test(trimmed);
          if (startsWithHeader && (['else', 'try', 'finally'].includes(kw) ? rest === '' : rest.length > 0)) {
            markers.push({
              startLineNumber: lineNum,
              startColumn: raw.length,
              endLineNumber: lineNum,
              endColumn: raw.length + 1,
              message: `Expected ':' at end of '${kw}' statement`,
              severity: monaco.MarkerSeverity.Error,
              code: 'missing-colon'
            });
          }
        }
      }

      // 3. Python 2 print statement: `print "hello"`
      if (/^print\s+(?!\()(?:"|')/.test(trimmed)) {
        markers.push({
          startLineNumber: lineNum,
          startColumn: raw.indexOf('print') + 1,
          endLineNumber: lineNum,
          endColumn: raw.length + 1,
          message: 'Python 2 print syntax detected; use print(...) in Python 3',
          severity: monaco.MarkerSeverity.Error,
          code: 'py2-print'
        });
      }
    }

    for (const ch of codeNoStr) {
      if (ch === '(' || ch === '[' || ch === '{') parenDepth++;
      else if ((ch === ')' || ch === ']' || ch === '}') && parenDepth > 0) parenDepth--;
    }

    // 4. Common alias used without import (only when code completion/hints are enabled)
    if (includeImportHints && !/^(?:import|from)\b/.test(codeNoStr)) {
      const aliasRe = /\b(np|pd|plt|sns|math|re|json|torch|nn|sqlite3|cv2)\./g;
      let am;
      while ((am = aliasRe.exec(codeNoStrRaw)) !== null) {
        const alias = am[1];
        const isImported = Boolean(syms?.imports?.[alias] || syms?.fromImports?.[alias]);
        const isLocalVar = Boolean(syms?.localVars?.includes(alias));
        if (!isImported && !isLocalVar) {
          markers.push({
            startLineNumber: lineNum,
            startColumn: am.index + 1,
            endLineNumber: lineNum,
            endColumn: am.index + alias.length + 1,
            message: `'${alias}' is used without an import (${COMMON_PY_IMPORT_SNIPPETS[alias]})`,
            severity: monaco.MarkerSeverity.Warning,
            code: `missing-py-import:${alias}`
          });
        }
      }
    }
  }

  if (hasSpaces && hasTabs) {
    markers.push({
      startLineNumber: 1,
      startColumn: 1,
      endLineNumber: 1,
      endColumn: 2,
      message: 'File mixes tabs and spaces for indentation',
      severity: monaco.MarkerSeverity.Warning
    });
  }

  return markers;
}

// =============================================================================
// C & C++ SPECIFIC LINTING
// =============================================================================
function lintCOrCpp(model, langId, monaco, includeImportHints = true) {
  const code = model.getValue();
  const markers = lintBracketsAndQuotes(code, langId, monaco);
  const syms = langId === 'c' ? extractCSymbols(monaco, model) : extractCppSymbols(monaco, model);
  const includes = syms?.includes || new Set();
  const lines = code.split(/\r?\n/);
  let inBlockComment = false;

  const hasBitsStdCpp = langId === 'cpp' && includes.has('bits/stdc++.h');
  const headerMap = langId === 'c' ? C_REQUIRED_HEADER_MAP : CPP_REQUIRED_HEADER_MAP;

  for (let idx = 0; idx < lines.length; idx++) {
    const lineNum = idx + 1;
    const raw = lines[idx];
    let cleanLine = '';
    let i = 0;
    while (i < raw.length) {
      if (inBlockComment) {
        if (raw[i] === '*' && raw[i + 1] === '/') {
          inBlockComment = false;
          i += 2;
        } else {
          i++;
        }
        continue;
      }
      if (raw[i] === '/' && raw[i + 1] === '/') break;
      if (raw[i] === '/' && raw[i + 1] === '*') {
        inBlockComment = true;
        i += 2;
        continue;
      }
      if (raw[i] === '"' || raw[i] === "'") {
        const q = raw[i];
        cleanLine += ' ';
        i++;
        while (i < raw.length && raw[i] !== q) {
          if (raw[i] === '\\') i += 2;
          else i++;
        }
        if (i < raw.length) i++;
        cleanLine += ' ';
        continue;
      }
      cleanLine += raw[i];
      i++;
    }

    const trimmed = cleanLine.trim();
    if (!trimmed || trimmed.startsWith('#')) continue;

    // 1. Unsafe gets()
    const getsMatch = cleanLine.match(/\bgets\s*\(/);
    if (getsMatch) {
      markers.push({
        startLineNumber: lineNum,
        startColumn: getsMatch.index + 1,
        endLineNumber: lineNum,
        endColumn: getsMatch.index + 5,
        message: "Unsafe function 'gets()' removed in C11/C++14; use 'fgets()' instead",
        severity: monaco.MarkerSeverity.Error,
        code: 'unsafe-gets'
      });
    }

    // 2. Assignment '=' inside `if (...)` condition (balanced parens, excluding ==, !=, <=, >=, and C++17 init-stmt `;`)
    const ifOpenMatch = cleanLine.match(/\bif\s*\(/);
    if (ifOpenMatch) {
      const openIdx = ifOpenMatch.index + ifOpenMatch[0].length - 1;
      let pDepth = 1;
      let j = openIdx + 1;
      for (; j < cleanLine.length && pDepth > 0; j++) {
        if (cleanLine[j] === '(') pDepth++;
        else if (cleanLine[j] === ')') pDepth--;
      }
      if (pDepth === 0) {
        const cond = cleanLine.slice(openIdx + 1, j - 1);
        if (!cond.includes(';')) {
          const singleEq = cond.match(/(^|[^=!<>])=([^=]|$)/);
          if (singleEq) {
            const isDeclInit = /^\s*(?:const\s+)?(?:auto|int|long|char|bool|size_t)\s+[a-zA-Z_]\w*\s*=/.test(cond);
            if (!isDeclInit) {
              const col = openIdx + 1 + singleEq.index + (singleEq[1] ? singleEq[1].length : 0) + 1;
              markers.push({
                startLineNumber: lineNum,
                startColumn: Math.max(1, col),
                endLineNumber: lineNum,
                endColumn: Math.max(2, col + 1),
                message: "Assignment '=' inside 'if' condition (did you mean '=='?)",
                severity: monaco.MarkerSeverity.Warning
              });
            }
          }
        }
      }
    }

    // 3. Missing #include check for standard functions/containers (only when completion/hints enabled)
    if (includeImportHints && !hasBitsStdCpp) {
      const symRe = /\b([a-zA-Z_]\w*)\b/g;
      let sm;
      while ((sm = symRe.exec(cleanLine)) !== null) {
        const sym = sm[1];
        const reqHeader = headerMap[sym];
        if (!reqHeader) continue;

        // Avoid false positive if symbol is after `.` or `->` (e.g. `s.substr` or `v.size` or `v.sort`)
        const beforeSym = cleanLine.slice(0, sm.index);
        if (/(?:\.|->)\s*$/.test(beforeSym)) continue;
        // Avoid false positive if declared as user function, variable, class, struct, or typedef
        if (
          syms?.functions?.some((f) => f.name === sym)
          || syms?.variables?.[sym]
          || syms?.classes?.[sym]
          || syms?.structs?.[sym]
          || syms?.typedefs?.[sym]
        ) {
          continue;
        }
        // Check if header (or C equivalent in C++) is included
        const cEquiv = reqHeader.startsWith('c') ? `${reqHeader.slice(1)}.h` : null;
        if (!includes.has(reqHeader) && !(cEquiv && includes.has(cEquiv))) {
          markers.push({
            startLineNumber: lineNum,
            startColumn: sm.index + 1,
            endLineNumber: lineNum,
            endColumn: sm.index + sym.length + 1,
            message: `'${sym}' requires #include <${reqHeader}>`,
            severity: monaco.MarkerSeverity.Warning,
            code: `missing-include:${reqHeader}`
          });
        }
      }
    }
  }

  return markers;
}

// =============================================================================
// LIGHTWEIGHT OFFLINE DOCUMENT FORMATTER
// =============================================================================
function formatCStyleCode(code, indentStr) {
  const lines = code.split(/\r?\n/);
  const out = [];
  let depth = 0;

  for (let i = 0; i < lines.length; i++) {
    const trimmed = lines[i].trim();
    if (!trimmed) {
      if (out.length > 0 && out[out.length - 1] !== '') out.push('');
      continue;
    }

    // Preprocessor directives in C/C++ stay at column 0
    if (/^#\s*(?:include|define|ifdef|ifndef|if|elif|else|endif|pragma)\b/.test(trimmed)) {
      out.push(trimmed);
      continue;
    }

    // Strip strings/comments for brace counting (trimStart after stripping /*...*/ comments)
    const stripped = trimmed
      .replace(/"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'/g, '""')
      .replace(/\/\/.*$/, '')
      .replace(/\/\*[\s\S]*?\*\//g, '')
      .trimStart();

    let leadingCloses = 0;
    for (const c of stripped) {
      if (c === '}') leadingCloses++;
      else break;
    }

    const effectiveDepth = Math.max(0, depth - leadingCloses);
    const isCaseLabel = /^(?:case\b.*:|default\s*:|public\s*:|private\s*:|protected\s*:)$/.test(trimmed);
    const lineDepth = isCaseLabel ? Math.max(0, effectiveDepth - 1) : effectiveDepth;

    out.push(`${indentStr.repeat(lineDepth)}${trimmed}`);

    const opens = (stripped.match(/\{/g) || []).length;
    const closes = (stripped.match(/\}/g) || []).length;
    depth = Math.max(0, depth + opens - closes);
  }

  while (out.length > 0 && out[out.length - 1] === '') out.pop();
  return `${out.join('\n')}\n`;
}

function formatPythonCode(code, indentSize) {
  const unit = ' '.repeat(indentSize);
  const lines = code.split(/\r?\n/);
  const out = [];
  let lastBlank = false;

  for (const raw of lines) {
    const trimmedRight = raw.replace(/\s+$/, '');
    if (!trimmedRight) {
      if (!lastBlank && out.length > 0) {
        out.push('');
        lastBlank = true;
      }
      continue;
    }
    lastBlank = false;
    // Normalize leading tabs to spaces
    const leadingMatch = trimmedRight.match(/^([ \t]*)(.*)$/);
    const leading = leadingMatch[1].replace(/\t/g, unit);
    out.push(`${leading}${leadingMatch[2]}`);
  }
  while (out.length > 0 && out[out.length - 1] === '') out.pop();
  return `${out.join('\n')}\n`;
}

const SQL_UPPER_WORDS = /\b(select|from|where|insert\s+into|values|update|set|delete\s+from|create\s+table|primary\s+key|foreign\s+key|references|inner\s+join|left\s+join|right\s+join|full\s+outer\s+join|cross\s+join|join|on|group\s+by|having|order\s+by|asc|desc|limit|offset|distinct|union\s+all|union|as|and|or|not|null|is\s+not\s+null|is\s+null|case|when|then|else|end|over|partition\s+by|with)\b/gi;

function formatSqlCode(code) {
  const lines = code.split(/\r?\n/);
  return `${lines
    .map((l) => {
      const trimmed = l.trimEnd();
      // Uppercase SQL keywords outside single-quoted strings
      return trimmed.replace(/('(?:''|[^'])*')|([^']+)/g, (m, str, nonStr) => {
        if (str) return str;
        return nonStr.replace(SQL_UPPER_WORDS, (kw) => kw.toUpperCase());
      });
    })
    .join('\n')
    .trimEnd()}\n`;
}

// =============================================================================
// REGISTRATION
// =============================================================================
export function registerDiagnosticsAndFixes(monaco, getOptions) {
  const disposables = [];
  const modelTimers = new Map();
  const modelListeners = new Map();

  const runLint = (model) => {
    if (!model || (typeof model.isDisposed === 'function' && model.isDisposed())) return;
    const langId = model.getLanguageId ? model.getLanguageId() : '';
    const includeImportHints = Boolean(getOptions?.().isCompletionEnabled?.());
    let markers = [];

    if (langId === 'python') {
      markers = lintPython(model, monaco, includeImportHints);
    } else if (langId === 'c' || langId === 'cpp') {
      markers = lintCOrCpp(model, langId, monaco, includeImportHints);
    } else if (['java', 'go', 'rust', 'php', 'sql'].includes(langId)) {
      markers = lintBracketsAndQuotes(model.getValue(), langId, monaco);
    } else {
      monaco.editor.setModelMarkers(model, LINT_OWNER, []);
      return;
    }

    monaco.editor.setModelMarkers(model, LINT_OWNER, markers);
  };

  const scheduleLint = (model) => {
    const key = model.uri.toString();
    const existing = modelTimers.get(key);
    if (existing) clearTimeout(existing);
    modelTimers.set(
      key,
      setTimeout(() => {
        modelTimers.delete(key);
        runLint(model);
      }, 350)
    );
  };

  const attachModel = (model) => {
    if (!model) return;
    const key = model.uri.toString();
    if (modelListeners.has(key)) return;

    const d1 = model.onDidChangeContent(() => scheduleLint(model));
    const d2 = model.onWillDispose(() => {
      const t = modelTimers.get(key);
      if (t) clearTimeout(t);
      modelTimers.delete(key);
      d1.dispose();
      d2.dispose();
      modelListeners.delete(key);
    });
    modelListeners.set(key, { d1, d2 });
    runLint(model);
  };

  if (monaco?.editor?.getModels) {
    for (const m of monaco.editor.getModels()) {
      attachModel(m);
    }
  }

  if (monaco?.editor?.onDidCreateModel) {
    disposables.push(monaco.editor.onDidCreateModel((m) => attachModel(m)));
  }
  if (monaco?.editor?.onDidChangeModelLanguage) {
    disposables.push(
      monaco.editor.onDidChangeModelLanguage(({ model }) => scheduleLint(model))
    );
  }

  // CodeActionProvider (1-click Quick Fixes for 'uai-lint' markers)
  for (const langId of ['python', 'c', 'cpp']) {
    disposables.push(
      monaco.languages.registerCodeActionProvider(langId, {
        provideCodeActions: (model, _range, context) => {
          if (!getOptions().isCompletionEnabled()) return { actions: [], dispose: () => {} };
          const actions = [];
          const lintMarkers = (context.markers || []).filter((m) => m.owner === LINT_OWNER);

          for (const marker of lintMarkers) {
            const code = typeof marker.code === 'string' ? marker.code : '';

            if (code.startsWith('missing-include:')) {
              const header = code.slice('missing-include:'.length);
              actions.push({
                title: `Add #include <${header}>`,
                kind: 'quickfix',
                diagnostics: [marker],
                isPreferred: true,
                edit: {
                  edits: [
                    {
                      resource: model.uri,
                      versionId: model.getVersionId(),
                      textEdit: {
                        range: new monaco.Range(1, 1, 1, 1),
                        text: `#include <${header}>\n`
                      }
                    }
                  ]
                }
              });
            } else if (code.startsWith('missing-py-import:')) {
              const alias = code.slice('missing-py-import:'.length);
              const stmt = COMMON_PY_IMPORT_SNIPPETS[alias];
              if (stmt) {
                actions.push({
                  title: `Add '${stmt}'`,
                  kind: 'quickfix',
                  diagnostics: [marker],
                  isPreferred: true,
                  edit: {
                    edits: [
                      {
                        resource: model.uri,
                        versionId: model.getVersionId(),
                        textEdit: {
                          range: new monaco.Range(1, 1, 1, 1),
                          text: `${stmt}\n`
                        }
                      }
                    ]
                  }
                });
              }
            } else if (code === 'missing-colon') {
              const lineContent = model.getLineContent(marker.startLineNumber);
              let inQ = null;
              let commentIdx = lineContent.length;
              for (let k = 0; k < lineContent.length; k++) {
                const ch = lineContent[k];
                if (inQ) {
                  if (ch === '\\') { k++; continue; }
                  if (ch === inQ) inQ = null;
                } else if (ch === '"' || ch === "'") {
                  inQ = ch;
                } else if (ch === '#') {
                  commentIdx = k;
                  break;
                }
              }
              const trimmedEnd = lineContent.slice(0, commentIdx).trimEnd().length;
              const insertCol = Math.max(1, trimmedEnd + 1);
              actions.push({
                title: "Insert missing ':'",
                kind: 'quickfix',
                diagnostics: [marker],
                isPreferred: true,
                edit: {
                  edits: [
                    {
                      resource: model.uri,
                      versionId: model.getVersionId(),
                      textEdit: {
                        range: new monaco.Range(marker.startLineNumber, insertCol, marker.startLineNumber, insertCol),
                        text: ':'
                      }
                    }
                  ]
                }
              });
            }
          }

          return { actions, dispose: () => {} };
        }
      })
    );
  }

  // DocumentFormattingEditProvider (offline formatting for Shift+Alt+F)
  const formatLangs = ['python', 'c', 'cpp', 'java', 'sql', 'go', 'rust', 'shell'];
  for (const langId of formatLangs) {
    disposables.push(
      monaco.languages.registerDocumentFormattingEditProvider(langId, {
        provideDocumentFormattingEdits: (model, options) => {
          const text = model.getValue();
          const tabSize = options?.tabSize || 4;
          const indentStr = options?.insertSpaces === false ? '\t' : ' '.repeat(tabSize);
          let formatted = text;

          if (langId === 'python') {
            formatted = formatPythonCode(text, tabSize);
          } else if (['c', 'cpp', 'java', 'go', 'rust'].includes(langId)) {
            formatted = formatCStyleCode(text, langId === 'go' ? '\t' : indentStr);
          } else if (langId === 'sql') {
            formatted = formatSqlCode(text);
          } else if (langId === 'shell') {
            formatted = `${text.split(/\r?\n/).map((l) => l.trimEnd()).join('\n').trimEnd()}\n`;
          }

          if (formatted === text) return [];
          return [
            {
              range: model.getFullModelRange(),
              text: formatted
            }
          ];
        }
      })
    );
  }

  return {
    dispose: () => {
      for (const t of modelTimers.values()) clearTimeout(t);
      modelTimers.clear();
      for (const { d1, d2 } of modelListeners.values()) {
        d1.dispose();
        d2.dispose();
      }
      modelListeners.clear();
      if (monaco?.editor?.getModels) {
        for (const m of monaco.editor.getModels()) {
          if (!m.isDisposed()) monaco.editor.setModelMarkers(m, LINT_OWNER, []);
        }
      }
      for (const d of disposables) {
        try { d.dispose(); } catch { /* ignore */ }
      }
    }
  };
}
