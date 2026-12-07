/**
 * Offline SignatureHelpProvider & HoverProvider
 * - Walks backward over balanced parens/brackets/braces skipping strings & comments
 * - Supports built-ins, stdlib, module aliases, container methods, and user-defined symbols
 */

import {
  PY_MODULES,
  PY_MEMBERS,
  PY_BUILTINS,
  PY_SIGNATURES
} from './pythonData.js';
import {
  C_FUNCTIONS,
  C_TYPES_AND_MACROS,
  C_SIGNATURES,
  CPP_STD_ITEMS,
  CPP_CONTAINER_MEMBERS,
  CPP_SIGNATURES
} from './cCppData.js';
import {
  JAVA_CLASS_MEMBERS,
  JAVA_BUILTINS,
  SQL_FUNCTIONS,
  GO_PACKAGES,
  GO_BUILTINS,
  RUST_METHODS,
  RUST_BUILTINS,
  PHP_BUILTINS,
  RUBY_ITEMS,
  R_ITEMS,
  SHELL_ITEMS,
  OTHER_LANG_SIGNATURES
} from './languagesData.js';
import {
  extractPythonSymbols,
  extractCSymbols,
  extractCppSymbols,
  extractJavaSymbols,
  extractSqlSymbols,
  extractGenericSymbols
} from './symbolExtractor.js';
import { getCursorTokenContext } from './engine.js';

/**
 * Walk backward from cursor across up to 30 lines, skipping strings and comments,
 * to find the innermost unclosed `(` call expression and top-level comma count.
 */
function findEnclosingCall(model, position, langId) {
  const startLine = Math.max(1, position.lineNumber - 30);
  const parts = [];
  for (let ln = startLine; ln < position.lineNumber; ln++) {
    parts.push(model.getLineContent(ln));
  }
  const curLine = model.getLineContent(position.lineNumber);
  parts.push(curLine.substring(0, position.column - 1));
  const text = parts.join('\n');

  let parenDepth = 0;
  let bracketDepth = 0;
  let braceDepth = 0;
  let commaCount = 0;
  let i = text.length - 1;

  // Helper to skip backward over string literal ending at idx
  const skipStringBackward = (idx, quote) => {
    let j = idx - 1;
    while (j >= 0) {
      if (text[j] === quote) {
        let backslashes = 0;
        let k = j - 1;
        while (k >= 0 && text[k] === '\\') {
          backslashes++;
          k--;
        }
        if (backslashes % 2 === 0) return j - 1;
      }
      j--;
    }
    return -1;
  };

  function findUnquotedCommentIndex(linePrefix) {
    let inQ = null;
    for (let idx = 0; idx < linePrefix.length; idx += 1) {
      const ch = linePrefix[idx];
      if (inQ) {
        if (langId === 'sql' && inQ === "'" && ch === "'" && linePrefix[idx + 1] === "'") {
          idx += 1;
          continue;
        }
        if (langId !== 'sql' && ch === '\\') {
          idx += 1;
          continue;
        }
        if (ch === inQ) inQ = null;
        continue;
      }
      if (ch === '"' || ch === "'" || (langId === 'javascript' && ch === '`')) {
        inQ = ch;
        continue;
      }
      if (['python', 'ruby', 'r', 'shell'].includes(langId) && ch === '#') return idx;
      if (langId === 'sql' && ch === '-' && linePrefix[idx + 1] === '-') return idx;
      if (!['python', 'ruby', 'r', 'shell', 'sql'].includes(langId) && ch === '/' && linePrefix[idx + 1] === '/') return idx;
    }
    return -1;
  }

  while (i >= 0) {
    const ch = text[i];

    // Check if current position is inside a line comment (# or // or --) using string-aware scan
    const lineStart = text.lastIndexOf('\n', i) + 1;
    const linePrefix = text.slice(lineStart, i + 1);
    if (findUnquotedCommentIndex(linePrefix) !== -1) {
      i = lineStart - 1;
      continue;
    }

    // Block comment end */
    if (ch === '/' && i > 0 && text[i - 1] === '*') {
      const openIdx = text.lastIndexOf('/*', i - 2);
      if (openIdx !== -1) {
        i = openIdx - 1;
        continue;
      }
    }

    if (ch === '"' || ch === "'" || ch === '`') {
      i = skipStringBackward(i, ch);
      continue;
    }

    if (ch === ')') parenDepth++;
    else if (ch === ']') bracketDepth++;
    else if (ch === '}') braceDepth++;
    else if (ch === '(') {
      if (parenDepth === 0 && bracketDepth === 0 && braceDepth === 0) {
        // Found the opening `(` of our call! Extract identifier chain before `(`
        const beforeParen = text.slice(0, i).trimEnd();
        const calleeMatch = beforeParen.match(/([a-zA-Z_$][\w$]*(?:(?:\.|::|->)[a-zA-Z_$][\w$]*)*)$/);
        if (!calleeMatch) return null;
        return { callee: calleeMatch[1], activeParameter: commaCount };
      }
      if (parenDepth > 0) parenDepth--;
    } else if (ch === '[') {
      if (bracketDepth > 0) bracketDepth--;
    } else if (ch === '{') {
      if (braceDepth > 0) braceDepth--;
    } else if (ch === ',' && parenDepth === 0 && bracketDepth === 0 && braceDepth === 0) {
      commaCount++;
    }

    i--;
  }
  return null;
}

function splitParamsClean(paramStr) {
  const params = [];
  let cur = '';
  let depth = 0;
  let inQ = null;
  for (let i = 0; i < paramStr.length; i++) {
    const c = paramStr[i];
    if (inQ) {
      cur += c;
      if (c === '\\' && i + 1 < paramStr.length) {
        cur += paramStr[++i];
      } else if (c === inQ) {
        inQ = null;
      }
      continue;
    }
    if (c === '"' || c === "'") {
      inQ = c;
      cur += c;
    } else if (c === '(' || c === '[' || c === '<' || c === '{') {
      depth++;
      cur += c;
    } else if (c === ')' || c === ']' || c === '>' || c === '}') {
      if (depth > 0) depth--;
      cur += c;
    } else if (c === ',' && depth === 0) {
      if (cur.trim()) params.push(cur.trim());
      cur = '';
    } else {
      cur += c;
    }
  }
  if (cur.trim()) params.push(cur.trim());
  return params;
}

function parseSignatureMeta(sigStr, doc = '') {
  const openIdx = sigStr.indexOf('(');
  if (openIdx === -1) {
    return { label: sigStr, documentation: doc ? { value: doc } : undefined, parameters: [] };
  }
  let depth = 0;
  let closeIdx = -1;
  let inQ = null;
  for (let i = openIdx; i < sigStr.length; i += 1) {
    const ch = sigStr[i];
    if (inQ) {
      if (ch === '\\') { i += 1; continue; }
      if (ch === inQ) inQ = null;
      continue;
    }
    if (ch === '"' || ch === "'") { inQ = ch; continue; }
    if (ch === '(') depth += 1;
    else if (ch === ')') {
      depth -= 1;
      if (depth === 0) { closeIdx = i; break; }
    }
  }
  const inner = closeIdx !== -1 ? sigStr.slice(openIdx + 1, closeIdx) : sigStr.slice(openIdx + 1);
  const paramList = splitParamsClean(inner).filter((p) => p !== '/' && p !== '*');
  return {
    label: sigStr,
    documentation: doc ? { value: doc } : undefined,
    parameters: paramList.map((p) => ({ label: p, documentation: '' }))
  };
}

function resolveSignatureForCall(monaco, model, langId, callee) {
  if (!callee) return null;

  if (langId === 'python') {
    const syms = extractPythonSymbols(monaco, model);
    const parts = callee.split('.');
    let lookup = callee;

    if (syms) {
      // User-defined function
      if (parts.length === 1) {
        const userFn = syms.functions.find((f) => f.name === callee);
        if (userFn) {
          const sig = `def ${userFn.name}(${userFn.rawParams})${userFn.returnType ? ` -> ${userFn.returnType}` : ''}`;
          return parseSignatureMeta(sig, userFn.doc || 'User-defined Python function');
        }
        // Check class constructor __init__
        if (syms.classes[callee]) {
          const cls = syms.classes[callee];
          const initM = cls.methods.find((m) => m.name === '__init__');
          const pStr = initM ? initM.params.filter((p) => p !== 'self').join(', ') : '';
          return parseSignatureMeta(`${callee}(${pStr})`, cls.doc || `Class \`${callee}\``);
        }
        // Check `from mod import sym as alias`
        if (syms.fromImports[callee]) {
          const fi = syms.fromImports[callee];
          lookup = `${fi.module}.${fi.symbol}`;
        }
      } else {
        // Resolve `alias.fn` or `var.method`
        const root = parts[0];
        if (syms.imports[root]) {
          lookup = [syms.imports[root], ...parts.slice(1)].join('.');
        } else if (syms.varTypes[root]) {
          const vType = syms.varTypes[root];
          const methodName = parts[parts.length - 1];
          if (syms.classes[vType]) {
            const m = syms.classes[vType].methods.find((x) => x.name === methodName);
            if (m) {
              const pList = m.params.filter((p) => p !== 'self').join(', ');
              return parseSignatureMeta(`${vType}.${m.name}(${pList})`, m.doc || '');
            }
          }
          lookup = `${vType}.${methodName}`;
        }
      }
    }

    const found = PY_SIGNATURES[lookup] || PY_SIGNATURES[parts[parts.length - 1]];
    if (found) return parseSignatureMeta(found.signature, found.doc);
    return null;
  }

  if (langId === 'c') {
    const syms = extractCSymbols(monaco, model);
    if (syms) {
      const fn = syms.functions.find((f) => f.name === callee);
      if (fn) {
        return parseSignatureMeta(`${fn.returnType} ${fn.name}(${fn.rawParams})`, 'User-defined C function');
      }
      const mc = syms.macros.find((m) => m.name === callee && m.params);
      if (mc) {
        return parseSignatureMeta(`#define ${mc.name}(${mc.params})`, mc.value);
      }
    }
    const found = C_SIGNATURES[callee];
    if (found) return parseSignatureMeta(found.signature, found.doc);
    return null;
  }

  if (langId === 'cpp') {
    const syms = extractCppSymbols(monaco, model);
    const bare = callee.replace(/^std::/, '').split(/\.|->/).pop();
    if (syms) {
      const fn = syms.functions.find((f) => f.name === bare);
      if (fn) {
        return parseSignatureMeta(`${fn.returnType} ${fn.name}(${fn.rawParams})`, 'User-defined C++ function');
      }
      // Check member call `var.method` or `var->method`
      const memM = callee.match(/^([a-zA-Z_]\w*)(?:\.|->)([a-zA-Z_]\w*)$/);
      if (memM && syms.variables[memM[1]]) {
        const vInfo = syms.variables[memM[1]];
        if (vInfo.userClass && syms.classes[vInfo.userClass]) {
          const m = syms.classes[vInfo.userClass].methods.find((x) => x.name === memM[2]);
          if (m) return parseSignatureMeta(`${m.returnType} ${m.name}(${m.rawParams})`, `Method of ${vInfo.userClass}`);
        }
        if (vInfo.containerType && CPP_CONTAINER_MEMBERS[vInfo.containerType]) {
          const mem = CPP_CONTAINER_MEMBERS[vInfo.containerType].find((x) => x.label === memM[2]);
          if (mem?.signature) return parseSignatureMeta(mem.signature, mem.doc);
        }
      }
    }
    const found = CPP_SIGNATURES[callee] || CPP_SIGNATURES[bare];
    if (found) return parseSignatureMeta(found.signature, found.doc);
    return null;
  }

  if (langId === 'java') {
    const syms = extractJavaSymbols(model);
    const parts = callee.split('.');
    const methodName = parts[parts.length - 1];
    if (syms) {
      const um = syms.methods.find((m) => m.name === methodName);
      if (um) return parseSignatureMeta(`${um.returnType} ${um.name}(${um.rawParams})`, 'User-defined Java method');
      if (parts.length === 2 && syms.variables[parts[0]]) {
        const cls = syms.variables[parts[0]];
        const m = JAVA_CLASS_MEMBERS[cls]?.find((x) => x.label === methodName);
        if (m?.signature) return parseSignatureMeta(m.signature, m.doc);
      }
    }
    const found = OTHER_LANG_SIGNATURES.java[callee] || OTHER_LANG_SIGNATURES.java[methodName];
    if (found) return parseSignatureMeta(found.signature, found.doc);
    return null;
  }

  if (['go', 'rust', 'php', 'r', 'sql'].includes(langId)) {
    const syms = langId !== 'sql' ? extractGenericSymbols(model, langId) : null;
    const bare = callee.split(/\.|::/).pop();
    if (syms?.functions) {
      const fn = syms.functions.find((f) => f.name === bare);
      if (fn) {
        return parseSignatureMeta(`${fn.name}(${fn.rawParams})`, `User-defined ${langId} function`);
      }
    }
    const table = OTHER_LANG_SIGNATURES[langId] || {};
    const found = table[callee] || table[bare] || table[callee.toUpperCase()];
    if (found) return parseSignatureMeta(found.signature, found.doc);
  }

  return null;
}

// =============================================================================
// HOVER LOOKUP
// =============================================================================
function buildHoverMarkdown(title, subtitle, doc) {
  const parts = [];
  if (title) parts.push(`\`\`\`${subtitle || ''}\n${title}\n\`\`\``);
  if (doc) parts.push(doc);
  return parts.length > 0 ? { contents: parts.map((p) => ({ value: p })) } : null;
}

function resolveHover(monaco, model, position, langId) {
  const wordObj = model.getWordAtPosition(position);
  if (!wordObj) return null;
  const word = wordObj.word;
  const line = model.getLineContent(position.lineNumber);
  const beforeWord = line.substring(0, wordObj.startColumn - 1);

  if (langId === 'python') {
    const syms = extractPythonSymbols(monaco, model);
    const chainM = beforeWord.match(/([a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*)\.$/);
    if (chainM) {
      const root = chainM[1].split('.')[0];
      const modResolved = syms?.imports?.[root]
        ? [syms.imports[root], ...chainM[1].split('.').slice(1)].join('.')
        : chainM[1];
      const vType = syms?.varTypes?.[root];
      const lookupKey = PY_MEMBERS[modResolved] ? modResolved : (vType && PY_MEMBERS[vType] ? vType : null);
      if (lookupKey) {
        const mem = PY_MEMBERS[lookupKey].find((m) => m.label === word);
        if (mem) return buildHoverMarkdown(mem.signature || `${lookupKey}.${mem.label}`, 'python', mem.doc);
      }
      if (vType && syms?.classes?.[vType]) {
        const cls = syms.classes[vType];
        const m = cls.methods.find((x) => x.name === word);
        if (m) return buildHoverMarkdown(`def ${m.name}(${m.rawParams})`, 'python', m.doc);
        const a = cls.attributes.find((x) => x.name === word);
        if (a) return buildHoverMarkdown(`self.${a.name}${a.type ? `: ${a.type}` : ''}`, 'python', `Attribute of \`${vType}\``);
      }
    }

    if (syms) {
      const fn = syms.functions.find((f) => f.name === word);
      if (fn) {
        return buildHoverMarkdown(
          `def ${fn.name}(${fn.rawParams})${fn.returnType ? ` -> ${fn.returnType}` : ''}`,
          'python',
          fn.doc || `Defined at line ${fn.line}`
        );
      }
      if (syms.classes[word]) {
        const c = syms.classes[word];
        return buildHoverMarkdown(`class ${c.name}${c.base ? `(${c.base})` : ''}`, 'python', c.doc || `Class defined at line ${c.line}`);
      }
      if (syms.imports[word]) {
        const modInfo = PY_MODULES.find((m) => m.name === syms.imports[word]);
        return buildHoverMarkdown(`import ${syms.imports[word]} as ${word}`, 'python', modInfo?.doc || `Module \`${syms.imports[word]}\``);
      }
      if (syms.fromImports[word]) {
        const fi = syms.fromImports[word];
        const mem = PY_MEMBERS[fi.module]?.find((m) => m.label === fi.symbol);
        return buildHoverMarkdown(mem?.signature || `from ${fi.module} import ${fi.symbol}`, 'python', mem?.doc || `Imported from \`${fi.module}\``);
      }
      if (syms.varTypes[word]) {
        return buildHoverMarkdown(`${word}: ${syms.varTypes[word]}`, 'python', 'Inferred variable type');
      }
    }

    const builtin = PY_BUILTINS.find((b) => b.label === word);
    if (builtin) return buildHoverMarkdown(builtin.signature || builtin.label, 'python', builtin.doc);
    const mod = PY_MODULES.find((m) => m.name === word);
    if (mod) return buildHoverMarkdown(`module ${mod.name}`, 'python', mod.doc);
    return null;
  }

  if (langId === 'c') {
    const syms = extractCSymbols(monaco, model);
    if (syms) {
      const fn = syms.functions.find((f) => f.name === word);
      if (fn) return buildHoverMarkdown(`${fn.returnType} ${fn.name}(${fn.rawParams})`, 'c', 'User-defined C function');
      const mc = syms.macros.find((m) => m.name === word);
      if (mc) return buildHoverMarkdown(`#define ${mc.name}${mc.params ? `(${mc.params})` : ''} ${mc.value}`, 'c', 'Preprocessor macro');
      if (syms.structs[word]) {
        const fList = syms.structs[word].map((f) => `  ${f.type}${f.isPtr ? ' *' : ' '}${f.name};`).join('\n');
        return buildHoverMarkdown(`struct ${word} {\n${fList}\n};`, 'c', 'User-defined struct');
      }
      if (syms.variables[word]) {
        const v = syms.variables[word];
        return buildHoverMarkdown(`${v.type}${v.isPtr ? ' *' : ' '}${word}`, 'c', 'Local/parameter variable');
      }
    }
    const cfn = C_FUNCTIONS.find((f) => f.label === word);
    if (cfn) return buildHoverMarkdown(cfn.signature, 'c', `${cfn.doc}\n\nHeader: \`<${cfn.header}>\``);
    const ctm = C_TYPES_AND_MACROS.find((t) => t.label === word);
    if (ctm) return buildHoverMarkdown(ctm.label, 'c', ctm.doc);
    return null;
  }

  if (langId === 'cpp') {
    const syms = extractCppSymbols(monaco, model);
    const recvM = beforeWord.match(/([a-zA-Z_]\w*)\s*(?:\.|->)\s*$/);
    if (recvM) {
      const recv = recvM[1];
      const v = syms?.variables?.[recv];
      if (v) {
        if (v.containerType && CPP_CONTAINER_MEMBERS[v.containerType]) {
          const mem = CPP_CONTAINER_MEMBERS[v.containerType].find((m) => m.label === word);
          if (mem) return buildHoverMarkdown(mem.signature || `${v.containerType}::${mem.label}()`, 'cpp', mem.doc);
        }
        if (v.userClass && syms?.classes?.[v.userClass]) {
          const uCls = syms.classes[v.userClass];
          const um = uCls.methods.find((m) => m.name === word);
          if (um) return buildHoverMarkdown(`${um.returnType} ${uCls.name}::${um.name}(${um.rawParams})`, 'cpp', `Method of \`${uCls.name}\``);
          const uf = uCls.fields.find((f) => f.name === word);
          if (uf) return buildHoverMarkdown(`${uf.type}${uf.isPtr ? ' *' : ' '}${uf.name}`, 'cpp', `Field of \`${uCls.name}\``);
        }
      }
      if (syms?.classes?.[recv]) {
        const uCls = syms.classes[recv];
        const um = uCls.methods.find((m) => m.name === word);
        if (um) return buildHoverMarkdown(`${um.returnType} ${uCls.name}::${um.name}(${um.rawParams})`, 'cpp', `Member of \`${uCls.name}\``);
      }
    }
    if (syms) {
      const fn = syms.functions.find((f) => f.name === word);
      if (fn) return buildHoverMarkdown(`${fn.returnType} ${fn.name}(${fn.rawParams})`, 'cpp', 'User-defined C++ function');
      if (syms.classes[word]) return buildHoverMarkdown(`class/struct ${word}`, 'cpp', `User-defined type (${syms.classes[word].methods.length} methods, ${syms.classes[word].fields.length} fields)`);
      if (syms.variables[word]) return buildHoverMarkdown(`${syms.variables[word].rawType} ${word}`, 'cpp', 'Declared variable');
    }
    const stdItem = CPP_STD_ITEMS.find((s) => s.label === word);
    if (stdItem) return buildHoverMarkdown(stdItem.signature || `std::${stdItem.label}`, 'cpp', stdItem.doc);
    for (const [cType, members] of Object.entries(CPP_CONTAINER_MEMBERS)) {
      const mem = members.find((m) => m.label === word);
      if (mem) return buildHoverMarkdown(mem.signature || `${cType}::${mem.label}()`, 'cpp', mem.doc);
    }
    const cfn = C_FUNCTIONS.find((f) => f.label === word);
    if (cfn) return buildHoverMarkdown(cfn.signature, 'cpp', cfn.doc);
    return null;
  }

  if (langId === 'java') {
    const syms = extractJavaSymbols(model);
    const recvM = beforeWord.match(/([a-zA-Z_]\w*)\.\s*$/);
    if (recvM) {
      const recv = recvM[1];
      const recvType = syms?.variables?.[recv] || recv;
      if (JAVA_CLASS_MEMBERS[recvType]) {
        const mem = JAVA_CLASS_MEMBERS[recvType].find((m) => m.label === word);
        if (mem) return buildHoverMarkdown(mem.signature || `${recvType}.${mem.label}`, 'java', mem.doc);
      }
    }
    if (syms) {
      const m = syms.methods.find((x) => x.name === word);
      if (m) return buildHoverMarkdown(`${m.returnType} ${m.name}(${m.rawParams})`, 'java', 'User-defined method');
      if (syms.variables[word]) return buildHoverMarkdown(`${syms.variables[word]} ${word}`, 'java', 'Local variable');
    }
    const jb = JAVA_BUILTINS.find((b) => b.label === word);
    if (jb) return buildHoverMarkdown(jb.label, 'java', jb.doc);
    for (const [cls, members] of Object.entries(JAVA_CLASS_MEMBERS)) {
      const mem = members.find((m) => m.label === word);
      if (mem) return buildHoverMarkdown(mem.signature || `${cls}.${mem.label}`, 'java', mem.doc);
    }
    return null;
  }

  if (langId === 'sql') {
    const syms = extractSqlSymbols(monaco, model);
    const tbl = syms?.tables?.[word.toLowerCase()];
    if (tbl) {
      const cols = tbl.columns.map((c) => `- \`${c.name}\` (${c.type})`).join('\n');
      return buildHoverMarkdown(`TABLE ${tbl.name}`, 'sql', cols || 'SQL Table');
    }
    const fn = SQL_FUNCTIONS.find((f) => f.label.toLowerCase() === word.toLowerCase());
    if (fn) return buildHoverMarkdown(fn.signature || fn.label, 'sql', fn.doc);
    return null;
  }

  if (['go', 'rust', 'php', 'ruby', 'r', 'shell'].includes(langId)) {
    const syms = extractGenericSymbols(model, langId);
    const ufn = syms?.functions?.find((f) => f.name === word);
    if (ufn) return buildHoverMarkdown(`${ufn.name}(${ufn.rawParams})`, langId, 'User-defined function');

    const lists = {
      go: [...GO_BUILTINS, ...Object.values(GO_PACKAGES).flat()],
      rust: [...RUST_BUILTINS, ...RUST_METHODS],
      php: PHP_BUILTINS,
      ruby: RUBY_ITEMS,
      r: R_ITEMS,
      shell: SHELL_ITEMS
    };
    const item = (lists[langId] || []).find((x) => x.label === word);
    if (item) return buildHoverMarkdown(item.signature || item.label, langId, item.doc);
  }

  return null;
}

// =============================================================================
// REGISTRATION
// =============================================================================
export function registerSignatureAndHover(monaco, getOptions) {
  const disposables = [];
  const sigLangs = ['python', 'c', 'cpp', 'java', 'go', 'rust', 'php', 'r', 'sql'];
  const hoverLangs = ['python', 'c', 'cpp', 'java', 'sql', 'go', 'rust', 'php', 'ruby', 'r', 'shell'];

  for (const langId of sigLangs) {
    disposables.push(
      monaco.languages.registerSignatureHelpProvider(langId, {
        signatureHelpTriggerCharacters: ['(', ','],
        signatureHelpRetriggerCharacters: [','],
        provideSignatureHelp: (model, position) => {
          if (!getOptions().isCompletionEnabled()) return null;
          const ctx = getCursorTokenContext(monaco, model, position);
          if (ctx.inComment || (ctx.inString && !ctx.inFStringExpr)) return null;

          const call = findEnclosingCall(model, position, langId);
          if (!call) return null;
          const sigInfo = resolveSignatureForCall(monaco, model, langId, call.callee);
          if (!sigInfo) return null;

          const activeParam = sigInfo.parameters.length > 0
            ? Math.min(call.activeParameter, sigInfo.parameters.length - 1)
            : 0;

          return {
            value: {
              signatures: [sigInfo],
              activeSignature: 0,
              activeParameter: activeParam
            },
            dispose: () => {}
          };
        }
      })
    );
  }

  for (const langId of hoverLangs) {
    disposables.push(
      monaco.languages.registerHoverProvider(langId, {
        provideHover: (model, position) => {
          if (!getOptions().isCompletionEnabled()) return null;
          const ctx = getCursorTokenContext(monaco, model, position);
          if (ctx.inComment) return null;
          return resolveHover(monaco, model, position, langId);
        }
      })
    );
  }

  return disposables;
}
