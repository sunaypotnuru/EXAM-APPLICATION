/**
 * AST-Lite Live Buffer & Workspace Symbol Extractor
 * Parses the active Monaco model (plus workspace sibling models) per language,
 * caching results per (uri, versionId) for fast offline IntelliSense.
 */

const cache = new Map(); // uri -> { versionId, data }
const MAX_CACHE_ENTRIES = 40;

function readBalancedDelimited(text, openIdx, openCh, closeCh) {
  let depth = 0;
  let inQ = null;
  for (let i = openIdx; i < text.length; i += 1) {
    const ch = text[i];
    if (inQ) {
      if (ch === '\\') { i += 1; continue; }
      if (ch === inQ) inQ = null;
      continue;
    }
    if (ch === '"' || ch === "'") { inQ = ch; continue; }
    if (ch === openCh) depth += 1;
    else if (ch === closeCh) {
      depth -= 1;
      if (depth === 0) return { inner: text.slice(openIdx + 1, i), endIdx: i };
    }
  }
  return null;
}

function splitTopLevelCommas(text) {
  const parts = [];
  let depthParen = 0;
  let depthAngle = 0;
  let depthBrace = 0;
  let inQ = null;
  let start = 0;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (inQ) {
      if (ch === '\\') { i += 1; continue; }
      if (ch === inQ) inQ = null;
      continue;
    }
    if (ch === '"' || ch === "'" || ch === '`') { inQ = ch; continue; }
    if (ch === '(') depthParen += 1;
    else if (ch === ')') depthParen = Math.max(0, depthParen - 1);
    else if (ch === '{') depthBrace += 1;
    else if (ch === '}') depthBrace = Math.max(0, depthBrace - 1);
    else if (ch === '<') depthAngle += 1;
    else if (ch === '>' && depthAngle > 0) depthAngle -= 1;
    else if (ch === ',' && depthParen === 0 && depthAngle === 0 && depthBrace === 0) {
      parts.push(text.slice(start, i));
      start = i + 1;
    }
  }
  parts.push(text.slice(start));
  return parts;
}

function stripTopLevelClassBodies(code) {
  let out = '';
  let i = 0;
  const classHdrRe = /\b(?:class|struct)\s+[a-zA-Z_]\w*(?:\s*:\s*[^{;]*)?\{/g;
  let m;
  while ((m = classHdrRe.exec(code)) !== null) {
    out += code.slice(i, m.index);
    const openBrace = m.index + m[0].length - 1;
    const blk = readBalancedDelimited(code, openBrace, '{', '}');
    if (!blk) {
      i = openBrace + 1;
      continue;
    }
    i = blk.endIdx + 1;
    classHdrRe.lastIndex = i;
  }
  out += code.slice(i);
  return out;
}

function getCached(model, builder) {
  if (!model) return null;
  const uri = model.uri ? model.uri.toString() : '__anon__';
  const langId = typeof model.getLanguageId === 'function' ? model.getLanguageId() : '';
  const key = `${uri}::${langId}`;
  const ver = typeof model.getVersionId === 'function' ? model.getVersionId() : 0;
  const entry = cache.get(key);
  if (entry && entry.versionId === ver) {
    return entry.data;
  }
  const data = builder(model.getValue(), model);
  if (cache.size >= MAX_CACHE_ENTRIES) {
    const oldest = cache.keys().next().value;
    cache.delete(oldest);
  }
  cache.set(key, { versionId: ver, data });
  return data;
}

/**
 * Strip C-style comments (// and /* *\/) and string literals preserving line count.
 */
function stripCLikeCommentsAndStrings(code, keepIncludeStrings = false) {
  let out = '';
  let i = 0;
  const n = code.length;
  while (i < n) {
    const ch = code[i];
    const next = code[i + 1];
    // Line comment
    if (ch === '/' && next === '/') {
      while (i < n && code[i] !== '\n') i++;
      continue;
    }
    // Block comment
    if (ch === '/' && next === '*') {
      i += 2;
      while (i < n && !(code[i] === '*' && code[i + 1] === '/')) {
        if (code[i] === '\n') out += '\n';
        i++;
      }
      i += 2;
      continue;
    }
    // String or char literal
    if (ch === '"' || ch === "'") {
      if (keepIncludeStrings && ch === '"') {
        const lineStart = out.lastIndexOf('\n') + 1;
        const linePrefix = out.slice(lineStart);
        if (/^\s*#\s*include\s*$/.test(linePrefix)) {
          out += ch;
          i++;
          while (i < n && code[i] !== '"' && code[i] !== '\n') {
            out += code[i];
            i++;
          }
          if (i < n && code[i] === '"') {
            out += '"';
            i++;
          }
          continue;
        }
      }
      const quote = ch;
      out += quote;
      i++;
      while (i < n && code[i] !== quote && code[i] !== '\n') {
        if (code[i] === '\\' && i + 1 < n) {
          i += 2;
        } else {
          i++;
        }
      }
      out += quote;
      if (i < n && code[i] === quote) i++;
      continue;
    }
    out += ch;
    i++;
  }
  return out;
}

// =============================================================================
// PYTHON EXTRACTOR
// =============================================================================
const SKLEARN_CLASSES = new Set([
  'LinearRegression', 'LogisticRegression', 'Ridge', 'Lasso', 'ElasticNet', 'SGDClassifier',
  'RandomForestClassifier', 'RandomForestRegressor', 'GradientBoostingClassifier',
  'GradientBoostingRegressor', 'AdaBoostClassifier', 'VotingClassifier',
  'StandardScaler', 'MinMaxScaler', 'RobustScaler', 'LabelEncoder', 'OneHotEncoder',
  'OrdinalEncoder', 'PolynomialFeatures', 'DecisionTreeClassifier', 'DecisionTreeRegressor',
  'KMeans', 'DBSCAN', 'AgglomerativeClustering', 'SVC', 'SVR', 'LinearSVC',
  'KNeighborsClassifier', 'KNeighborsRegressor', 'GaussianNB', 'MultinomialNB', 'BernoulliNB',
  'MLPClassifier', 'MLPRegressor', 'PCA', 'TruncatedSVD', 'FastICA',
  'TfidfVectorizer', 'CountVectorizer', 'SelectKBest', 'RFE', 'SimpleImputer', 'KNNImputer',
  'Pipeline', 'GridSearchCV', 'RandomizedSearchCV'
]);

const PY_ANNOTATION_TO_TYPE = {
  DataFrame: 'DataFrame',
  'pd.DataFrame': 'DataFrame',
  Series: 'Series',
  'pd.Series': 'Series',
  ndarray: 'ndarray',
  'np.ndarray': 'ndarray',
  Tensor: 'Tensor',
  'torch.Tensor': 'Tensor',
  list: 'list',
  List: 'list',
  dict: 'dict',
  Dict: 'dict',
  set: 'set',
  Set: 'set',
  str: 'str',
  TextIO: 'TextIO',
  Path: 'Path',
  'pathlib.Path': 'Path',
  Axes: 'Axes',
  Figure: 'Figure'
};

function inferPythonExprType(expr, imports, fromImports, varTypes, classes) {
  if (!expr) return null;
  const e = expr.trim();

  // Direct string literal
  if (/^(?:[fFrRbBuU]{0,2})(?:"""|'''|"|')/.test(e)) return 'str';
  // List literal or comprehension
  if (/^\[/.test(e) || /^list\s*\(/.test(e)) return 'list';
  // Set vs Dict literal
  if (/^dict\s*\(/.test(e) || /^\{\s*\}/.test(e)) return 'dict';
  if (/^\{/.test(e)) {
    // Heuristic: top-level colon outside nested brackets -> dict, else set
    let depth = 0;
    let hasTopColon = false;
    for (let i = 1; i < e.length - 1; i++) {
      const c = e[i];
      if (c === '(' || c === '[' || c === '{') depth++;
      else if (c === ')' || c === ']' || c === '}') depth--;
      else if (c === ':' && depth === 0) { hasTopColon = true; break; }
    }
    return hasTopColon ? 'dict' : 'set';
  }
  if (/^set\s*\(/.test(e)) return 'set';
  if (/^str\s*\(/.test(e)) return 'str';
  if (/^open\s*\(/.test(e)) return 'TextIO';

  // Function/constructor call match: mod.fn(...) or fn(...)
  const callMatch = e.match(/^([a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*)\s*\(/);
  if (callMatch) {
    const rawCallee = callMatch[1];
    const parts = rawCallee.split('.');
    let resolvedCallee = rawCallee;

    if (parts.length >= 2 && imports[parts[0]]) {
      resolvedCallee = `${imports[parts[0]]}.${parts.slice(1).join('.')}`;
    } else if (parts.length === 1 && fromImports[parts[0]]) {
      const fi = fromImports[parts[0]];
      resolvedCallee = `${fi.module}.${fi.symbol}`;
    }

    const lastPart = resolvedCallee.split('.').pop();
    if (/^(?:pandas|pd)\.(?:DataFrame|read_csv|read_excel|read_json|read_sql|concat|merge|pivot_table|get_dummies)$/.test(resolvedCallee) || lastPart === 'DataFrame') {
      return 'DataFrame';
    }
    if (/^(?:pandas|pd)\.Series$/.test(resolvedCallee) || lastPart === 'Series') {
      return 'Series';
    }
    if (/^(?:numpy|np)\.(?:array|zeros|ones|empty|full|arange|linspace|eye|random\.\w+|reshape|concatenate|vstack|hstack|stack)$/.test(resolvedCallee)) {
      return 'ndarray';
    }
    if (/^(?:torch)\.(?:tensor|zeros|ones|randn|rand|arange|matmul|cat|stack)$/.test(resolvedCallee)) {
      return 'Tensor';
    }
    if (/^(?:torch\.nn|nn)\.(?:Linear|Conv2d|Sequential|LSTM|Embedding)$/.test(resolvedCallee)) {
      return 'nn.Module';
    }
    if (/^(?:matplotlib\.pyplot|plt)\.figure$/.test(resolvedCallee)) return 'Figure';
    if (/\.add_subplot$/.test(resolvedCallee)) return 'Axes';
    if (/^(?:sqlite3)\.connect$/.test(resolvedCallee)) return 'Connection';
    if (parts.length === 2 && varTypes[parts[0]] === 'Connection' && parts[1] === 'cursor') return 'Cursor';
    if (/^(?:re)\.compile$/.test(resolvedCallee)) return 'Pattern';
    if (/^(?:pathlib\.)?Path$/.test(resolvedCallee)) return 'Path';
    if (SKLEARN_CLASSES.has(lastPart)) return 'estimator';
    if (classes[lastPart]) return lastPart;

    // Chained DataFrame/ndarray/str methods returning same type
    if (parts.length >= 2 && varTypes[parts[0]]) {
      const baseType = varTypes[parts[0]];
      if (baseType === 'DataFrame' && ['head', 'tail', 'dropna', 'fillna', 'drop', 'sort_values', 'reset_index', 'set_index', 'rename', 'merge', 'join', 'copy', 'drop_duplicates'].includes(lastPart)) {
        return 'DataFrame';
      }
      if (baseType === 'ndarray' && ['reshape', 'flatten', 'ravel', 'transpose', 'astype', 'copy', 'squeeze', 'clip'].includes(lastPart)) {
        return 'ndarray';
      }
      if (baseType === 'str' && ['strip', 'lstrip', 'rstrip', 'lower', 'upper', 'title', 'replace', 'format', 'zfill'].includes(lastPart)) {
        return 'str';
      }
      if (baseType === 'str' && ['split', 'rsplit', 'splitlines'].includes(lastPart)) {
        return 'list';
      }
    }
  }

  // Variable alias: x = y
  if (/^[a-zA-Z_]\w*$/.test(e) && varTypes[e]) {
    return varTypes[e];
  }
  return null;
}

function parsePython(code) {
  const imports = {};      // alias -> full module name (e.g., n -> numpy)
  const fromImports = {};  // alias -> { module, symbol }
  const functions = [];    // { name, params, rawParams, returnType, doc, line }
  const classes = {};      // ClassName -> { base, methods: [], attributes: [], doc, line }
  const varTypes = {};     // varName -> inferredType
  const localVars = new Set();

  const lines = code.split(/\r?\n/);
  let currentClass = null;
  let currentClassIndent = -1;
  let currentMethod = null;
  let inTripleQuote = null;

  for (let idx = 0; idx < lines.length; idx++) {
    const lineNum = idx + 1;
    const rawLine = lines[idx];

    // Track multiline triple-quoted strings crudely so we skip body text inside them
    if (inTripleQuote) {
      if (rawLine.includes(inTripleQuote)) {
        inTripleQuote = null;
      }
      continue;
    }

    const stripped = rawLine.trim();
    if (!stripped || stripped.startsWith('#')) continue;

    // Detect triple-quote start (single line or assignment like `x = """...`)
    const tqMatch = stripped.match(/(?:^|[^\\])("""|''')/);
    if (tqMatch && !/^[^"'#]*(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')/.test(stripped.slice(0, stripped.indexOf(tqMatch[1])))) {
      const q = tqMatch[1];
      const afterOpen = stripped.slice(stripped.indexOf(q) + 3);
      if (!afterOpen.includes(q)) {
        inTripleQuote = q;
        continue;
      }
    }

    const indent = rawLine.length - rawLine.trimStart().length;
    if (currentClass && indent <= currentClassIndent && !/^(?:class|def|@|\s*#)/.test(rawLine)) {
      currentClass = null;
      currentClassIndent = -1;
      currentMethod = null;
    }
    if (currentClass && indent <= currentClassIndent && /^(?:class|def)\b/.test(stripped)) {
      currentClass = null;
      currentClassIndent = -1;
      currentMethod = null;
    }

    // Remove trailing inline comment outside strings for parsing
    const codeLine = (() => {
      let sq = null;
      for (let i = 0; i < stripped.length; i++) {
        const ch = stripped[i];
        if (sq) {
          if (ch === '\\') { i++; continue; }
          if (ch === sq) sq = null;
        } else {
          if (ch === '"' || ch === "'") sq = ch;
          else if (ch === '#') return stripped.slice(0, i).trim();
        }
      }
      return stripped;
    })();

    // 1. import ...
    const impMatch = codeLine.match(/^import\s+(.+)$/);
    if (impMatch) {
      const parts = impMatch[1].split(',');
      for (const p of parts) {
        const m = p.trim().match(/^([a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*)(?:\s+as\s+([a-zA-Z_]\w*))?$/);
        if (m) {
          const mod = m[1];
          const alias = m[2] || mod.split('.')[0];
          imports[alias] = mod;
          if (!m[2] && mod.includes('.')) {
            imports[mod] = mod;
          }
        }
      }
      continue;
    }

    // 2. from ... import ...
    const fromMatch = codeLine.match(/^from\s+([a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*)\s+import\s+(.+)$/);
    if (fromMatch) {
      const mod = fromMatch[1];
      const syms = fromMatch[2].replace(/[()]/g, '').split(',');
      for (const s of syms) {
        const m = s.trim().match(/^([a-zA-Z_]\w*)(?:\s+as\s+([a-zA-Z_]\w*))?$/);
        if (m) {
          const sym = m[1];
          const alias = m[2] || sym;
          fromImports[alias] = { module: mod, symbol: sym };
          // If importing a submodule like `from torch import nn`, also map alias in imports
          if (['nn', 'optim', 'pyplot', 'stats', 'optimize', 'linalg', 'random', 'model_selection', 'metrics', 'linear_model', 'ensemble', 'preprocessing', 'tree', 'cluster', 'svm', 'neighbors', 'naive_bayes', 'decomposition', 'impute', 'pipeline', 'datasets'].includes(sym)) {
            imports[alias] = `${mod}.${sym}`;
          }
        }
      }
      continue;
    }

    // 3. class Cls(Base):
    const clsMatch = codeLine.match(/^class\s+([a-zA-Z_]\w*)(?:\(([^)]*)\))?\s*:/);
    if (clsMatch) {
      const clsName = clsMatch[1];
      const base = (clsMatch[2] || '').trim();
      let doc = '';
      if (idx + 1 < lines.length) {
        const nextStr = lines[idx + 1].trim();
        const dm = nextStr.match(/^(?:"""|''')(.*?)(?:"""|''')?$/);
        if (dm) doc = dm[1].trim();
      }
      classes[clsName] = { name: clsName, base, methods: [], attributes: [], doc, line: lineNum };
      currentClass = classes[clsName];
      currentClassIndent = indent;
      currentMethod = null;
      continue;
    }

    // 4. [async] def func(params) -> ret: (handles balanced parens in default tuples/type hints)
    let defMatch = null;
    const defHeader = codeLine.match(/^(?:async\s+)?def\s+([a-zA-Z_]\w*)\s*\(/);
    if (defHeader) {
      let depth = 1;
      const openParen = codeLine.indexOf('(', defHeader[0].length - 1);
      let pIdx = openParen + 1;
      let inQ = null;
      for (; pIdx < codeLine.length && depth > 0; pIdx += 1) {
        const ch = codeLine[pIdx];
        if (inQ) {
          if (ch === '\\') { pIdx += 1; continue; }
          if (ch === inQ) inQ = null;
          continue;
        }
        if (ch === '"' || ch === "'") { inQ = ch; continue; }
        if (ch === '(') depth += 1;
        else if (ch === ')') depth -= 1;
      }
      if (depth === 0) {
        const rawParamsStr = codeLine.slice(openParen + 1, pIdx - 1);
        const afterParen = codeLine.slice(pIdx).trim();
        const retM = afterParen.match(/^(?:->\s*([^:]+))?\s*:/);
        if (retM) {
          defMatch = [null, defHeader[1], rawParamsStr, retM[1] || ''];
        }
      }
    }
    if (defMatch) {
      const fnName = defMatch[1];
      const rawParams = defMatch[2].trim();
      const returnType = (defMatch[3] || '').trim();
      const params = rawParams
        ? rawParams.split(',').map((p) => p.trim()).filter(Boolean)
        : [];
      let doc = '';
      if (idx + 1 < lines.length) {
        const nextStr = lines[idx + 1].trim();
        const dm = nextStr.match(/^(?:"""|''')(.*?)(?:"""|''')?$/);
        if (dm) doc = dm[1].trim();
      }

      // Extract parameter type annotations
      for (const p of params) {
        const pm = p.match(/^\*{0,2}([a-zA-Z_]\w*)(?:\s*:\s*([^=]+))?/);
        if (pm && pm[1] !== 'self' && pm[1] !== 'cls') {
          localVars.add(pm[1]);
          if (pm[2]) {
            const ann = pm[2].trim().split('[')[0].trim();
            if (PY_ANNOTATION_TO_TYPE[ann]) {
              varTypes[pm[1]] = PY_ANNOTATION_TO_TYPE[ann];
            } else if (classes[ann]) {
              varTypes[pm[1]] = ann;
            }
          }
        }
      }

      if (currentClass && indent > currentClassIndent) {
        currentMethod = { name: fnName, params, rawParams, returnType, doc, line: lineNum };
        currentClass.methods.push(currentMethod);
      } else {
        functions.push({ name: fnName, params, rawParams, returnType, doc, line: lineNum });
        currentMethod = null;
      }
      continue;
    }

    // 5. self.attr = ... inside class method
    if (currentClass && indent > currentClassIndent) {
      const selfAttrMatch = codeLine.match(/^self\.([a-zA-Z_]\w*)\s*(?::\s*[^=]+)?=\s*(.+)$/);
      if (selfAttrMatch) {
        const attrName = selfAttrMatch[1];
        const rhs = selfAttrMatch[2].trim();
        const inferred = inferPythonExprType(rhs, imports, fromImports, varTypes, classes);
        if (!currentClass.attributes.some((a) => a.name === attrName)) {
          currentClass.attributes.push({ name: attrName, type: inferred || '', line: lineNum });
        }
        continue;
      }
    }

    // 6. with open(...) as f:
    const withMatch = codeLine.match(/^with\s+(.+?)\s+as\s+([a-zA-Z_]\w*)\s*:/);
    if (withMatch) {
      const vName = withMatch[2];
      localVars.add(vName);
      const inferred = inferPythonExprType(withMatch[1], imports, fromImports, varTypes, classes);
      if (inferred) varTypes[vName] = inferred;
      continue;
    }

    // 7. for idx, val in enumerate(...):
    const forMatch = codeLine.match(/^for\s+([a-zA-Z_]\w*(?:\s*,\s*[a-zA-Z_]\w*)*)\s+in\s+/);
    if (forMatch) {
      for (const v of forMatch[1].split(',')) {
        const clean = v.trim();
        if (clean) localVars.add(clean);
      }
      continue;
    }

    // 8. Tuple unpacking: fig, ax = plt.subplots(...) or X_train, X_test, y_train, y_test = train_test_split(...)
    const tupleAssignMatch = codeLine.match(/^([a-zA-Z_]\w*(?:\s*,\s*[a-zA-Z_]\w*)+)\s*=\s*(.+)$/);
    if (tupleAssignMatch) {
      const lhsVars = tupleAssignMatch[1].split(',').map((s) => s.trim()).filter(Boolean);
      const rhs = tupleAssignMatch[2].trim();
      for (const v of lhsVars) localVars.add(v);

      const subMatch = rhs.match(/^([a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*)\.subplots\s*\(/);
      if (subMatch && lhsVars.length >= 2) {
        const modAlias = subMatch[1];
        const resolved = imports[modAlias] || modAlias;
        if (resolved === 'matplotlib.pyplot' || resolved === 'plt') {
          varTypes[lhsVars[0]] = 'Figure';
          varTypes[lhsVars[1]] = 'Axes';
        }
      }
      continue;
    }

    // 9. Single variable assignment / type annotation: x[: Type] = expr (never `==`)
    const assignMatch = codeLine.match(/^([a-zA-Z_]\w*)(?:\s*:\s*([a-zA-Z_][\w.[\]]*))?\s*(?<![=!<>])=(?!=)\s*(.+)$/);
    if (assignMatch && !codeLine.startsWith('return ')) {
      const vName = assignMatch[1];
      const ann = assignMatch[2] ? assignMatch[2].split('[')[0].trim() : null;
      const rhs = assignMatch[3];
      localVars.add(vName);
      if (ann && (PY_ANNOTATION_TO_TYPE[ann] || classes[ann])) {
        varTypes[vName] = PY_ANNOTATION_TO_TYPE[ann] || ann;
      } else {
        const inferred = inferPythonExprType(rhs, imports, fromImports, varTypes, classes);
        if (inferred) varTypes[vName] = inferred;
      }
    }
  }

  return { imports, fromImports, functions, classes, varTypes, localVars: Array.from(localVars) };
}

export function extractPythonSymbols(monaco, activeModel) {
  const active = getCached(activeModel, parsePython);
  if (!active) return null;

  // Merge workspace sibling Python files (functions & classes)
  const workspaceFunctions = [...active.functions];
  const workspaceClasses = { ...active.classes };
  const models = monaco?.editor?.getModels ? monaco.editor.getModels() : [];
  const activeUri = activeModel?.uri?.toString();

  for (const m of models) {
    if (!m || m.uri?.toString() === activeUri) continue;
    if (m.getLanguageId && m.getLanguageId() === 'python') {
      const parsed = getCached(m, parsePython);
      if (parsed) {
        for (const fn of parsed.functions) {
          if (!workspaceFunctions.some((f) => f.name === fn.name)) {
            workspaceFunctions.push(fn);
          }
        }
        for (const [k, v] of Object.entries(parsed.classes)) {
          if (!workspaceClasses[k]) workspaceClasses[k] = v;
        }
      }
    }
  }

  return {
    ...active,
    functions: workspaceFunctions,
    classes: workspaceClasses
  };
}

// =============================================================================
// C EXTRACTOR
// =============================================================================
function parseC(code) {
  const clean = stripCLikeCommentsAndStrings(code, true);
  const includes = new Set();
  const macros = [];
  const typedefs = {};
  const structs = {};   // Name -> [{ name, type, isPtr }]
  const enums = [];
  const functions = []; // { name, returnType, params, rawParams, line }
  const variables = {}; // varName -> { type, isPtr, structName }

  const lines = clean.split(/\r?\n/);

  // 1. #include and #define
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i].trim();
    const inc = l.match(/^#\s*include\s*[<"]([^>"]+)[>"]/);
    if (inc) {
      includes.add(inc[1]);
      continue;
    }
    const defM = l.match(/^#\s*define\s+([a-zA-Z_]\w*)(?:\(([^)]*)\))?(?:\s+(.*))?$/);
    if (defM) {
      macros.push({ name: defM[1], params: defM[2] || null, value: (defM[3] || '').trim(), line: i + 1 });
    }
  }

  // 2. typedef struct [Tag] { fields } Alias; and struct Name { fields };
  const structBlockRe = /\b(typedef\s+)?(struct|union)(?:\s+([a-zA-Z_]\w*))?\s*\{([\s\S]*?)\}\s*([a-zA-Z_]\w*)?\s*;/g;
  let sm;
  while ((sm = structBlockRe.exec(clean)) !== null) {
    const isTypedef = Boolean(sm[1]);
    const tagName = sm[3] || '';
    const body = sm[4];
    const aliasName = sm[5] || '';
    const fields = [];

    for (const stmt of body.split(';')) {
      const s = stmt.trim();
      if (!s) continue;
      const fm = s.match(/^(?:const\s+|unsigned\s+|signed\s+|struct\s+|enum\s+)?([a-zA-Z_]\w*)\s*(\*+)?\s*([a-zA-Z_]\w*(?:\s*\[[^\]]*\])?(?:\s*,\s*\*?\s*[a-zA-Z_]\w*(?:\s*\[[^\]]*\])?)*)$/);
      if (fm) {
        const fType = fm[1];
        const basePtr = Boolean(fm[2]);
        for (const decl of fm[3].split(',')) {
          const dm = decl.trim().match(/^(\*+)?\s*([a-zA-Z_]\w*)/);
          if (dm) {
            fields.push({ name: dm[2], type: fType, isPtr: basePtr || Boolean(dm[1]) });
          }
        }
      }
    }

    if (tagName) structs[tagName] = fields;
    if (isTypedef && aliasName) {
      structs[aliasName] = fields;
      if (tagName) typedefs[aliasName] = `struct ${tagName}`;
    }
  }

  // 3. Simple typedefs: typedef oldType NewAlias;
  const simpleTdRe = /\btypedef\s+(?!struct\b|union\b|enum\b)([^;{}]+?)\s+([a-zA-Z_]\w*)\s*;/g;
  let td;
  while ((td = simpleTdRe.exec(clean)) !== null) {
    typedefs[td[2]] = td[1].trim();
  }

  // 4. Enums
  const enumRe = /\b(?:typedef\s+)?enum(?:\s+([a-zA-Z_]\w*))?\s*\{([\s\S]*?)\}\s*([a-zA-Z_]\w*)?\s*;/g;
  let em;
  while ((em = enumRe.exec(clean)) !== null) {
    const vals = em[2].split(',').map((v) => v.trim().split('=')[0].trim()).filter((v) => /^[a-zA-Z_]\w*$/.test(v));
    enums.push({ name: em[3] || em[1] || 'enum', values: vals });
  }

  // 5. Function prototypes & definitions
  const fnRe = /(?:^|\n)\s*(?:static\s+|inline\s+|extern\s+)*((?:const\s+|unsigned\s+|signed\s+|struct\s+)?[a-zA-Z_]\w*(?:\s*\*+)?)\s+([a-zA-Z_]\w*)\s*\(([^)]*)\)\s*(?:\{|;)/g;
  const C_CONTROL = new Set(['if', 'for', 'while', 'switch', 'return', 'sizeof']);
  let fnm;
  while ((fnm = fnRe.exec(clean)) !== null) {
    const fnName = fnm[2];
    if (C_CONTROL.has(fnName)) continue;
    const rawParams = fnm[3].trim();
    const params = rawParams && rawParams !== 'void'
      ? rawParams.split(',').map((p) => p.trim()).filter(Boolean)
      : [];
    functions.push({ name: fnName, returnType: fnm[1].trim(), params, rawParams });

    // Also register parameters as local variables
    for (const p of params) {
      const pm = p.match(/^(?:const\s+)?(?:struct\s+)?([a-zA-Z_]\w*)\s*(\*+)?\s*([a-zA-Z_]\w*)(?:\s*\[.*\])?$/);
      if (pm) {
        const t = pm[1];
        variables[pm[3]] = { type: t, isPtr: Boolean(pm[2]), structName: structs[t] ? t : null };
      }
    }
  }

  // 6. Variable declarations (including struct Node* head;, int* p;, Node n;, FILE *fp;)
  const varRe = /(?:^|[;{}])\s*(?:const\s+|static\s+|extern\s+|unsigned\s+|signed\s+)*(?:(struct|union)\s+)?([a-zA-Z_]\w*)(?:\s+|\s*(?=\*))([^;()={}]*?)(?=[=;])/g;
  let vm;
  while ((vm = varRe.exec(clean)) !== null) {
    const kindPrefix = vm[1];
    const typeName = vm[2];
    if (['return', 'typedef', 'struct', 'union', 'enum', 'if', 'else', 'for', 'while', 'switch', 'case', 'break', 'continue', 'goto'].includes(typeName)) continue;
    const declList = vm[3].split(',');
    for (const d of declList) {
      const dm = d.trim().match(/^(\*+)?\s*([a-zA-Z_]\w*)(?:\s*\[[^\]]*\])?$/);
      if (dm) {
        const varName = dm[2];
        const isPtr = Boolean(dm[1]);
        const resolvedStruct = structs[typeName] ? typeName : (typedefs[typeName] && structs[typedefs[typeName].replace(/^struct\s+/, '')] ? typedefs[typeName].replace(/^struct\s+/, '') : null);
        variables[varName] = { type: kindPrefix ? `${kindPrefix} ${typeName}` : typeName, isPtr, structName: resolvedStruct };
      }
    }
  }

  return { includes, macros, typedefs, structs, enums, functions, variables };
}

export function extractCSymbols(monaco, activeModel) {
  const active = getCached(activeModel, parseC);
  if (!active) return null;

  const structs = { ...active.structs };
  const functions = [...active.functions];
  const macros = [...active.macros];
  const models = monaco?.editor?.getModels ? monaco.editor.getModels() : [];
  const activeUri = activeModel?.uri?.toString();

  for (const m of models) {
    if (!m || m.uri?.toString() === activeUri) continue;
    if (m.getLanguageId && m.getLanguageId() === 'c') {
      const p = getCached(m, parseC);
      if (p) {
        Object.assign(structs, p.structs);
        for (const fn of p.functions) {
          if (!functions.some((f) => f.name === fn.name)) functions.push(fn);
        }
        for (const mc of p.macros) {
          if (!macros.some((x) => x.name === mc.name)) macros.push(mc);
        }
      }
    }
  }

  return { ...active, structs, functions, macros };
}

// =============================================================================
// C++ EXTRACTOR
// =============================================================================
const CPP_CONTAINER_TYPES = new Set([
  'vector', 'string', 'string_view', 'map', 'unordered_map', 'multimap',
  'set', 'unordered_set', 'multiset', 'queue', 'priority_queue', 'stack',
  'deque', 'list', 'array', 'pair', 'bitset', 'optional',
  'unique_ptr', 'shared_ptr', 'stringstream', 'istringstream', 'ostringstream',
  'ifstream', 'ofstream', 'fstream'
]);

function normalizeCppContainer(rawType) {
  const stripped = rawType.replace(/\bstd::/g, '').trim();
  const m = stripped.match(/^([a-zA-Z_]\w*)(?:\s*<([\s\S]+)>)?/);
  if (!m) return { containerType: null, innerType: null, baseName: stripped };
  const baseName = m[1];
  const innerRaw = m[2] ? m[2].trim() : null;
  let containerType = CPP_CONTAINER_TYPES.has(baseName) ? baseName : null;
  if (baseName === 'unique_ptr' || baseName === 'shared_ptr') containerType = 'smart_ptr';
  if (['stringstream', 'istringstream', 'ostringstream', 'ifstream', 'ofstream', 'fstream'].includes(baseName)) {
    containerType = 'stream';
  }
  return { containerType, innerType: innerRaw, baseName };
}

function parseCpp(code) {
  const clean = stripCLikeCommentsAndStrings(code, true);
  const includes = new Set();
  const macros = [];
  const typedefs = {};
  const classes = {};   // Name -> { fields: [], methods: [] }
  const functions = []; // { name, returnType, params, rawParams }
  const variables = {}; // varName -> { containerType, innerType, isPtr, rawType, userClass }
  const usingNamespaceStd = /\busing\s+namespace\s+std\s*;/.test(clean);

  for (const line of clean.split(/\r?\n/)) {
    const l = line.trim();
    const inc = l.match(/^#\s*include\s*[<"]([^>"]+)[>"]/);
    if (inc) includes.add(inc[1]);
    const defM = l.match(/^#\s*define\s+([a-zA-Z_]\w*)(?:\(([^)]*)\))?(?:\s+(.*))?$/);
    if (defM) macros.push({ name: defM[1], params: defM[2] || null, value: (defM[3] || '').trim() });
  }

  // `using Alias = Type;`
  const usingRe = /\busing\s+([a-zA-Z_]\w*)\s*=\s*([^;]+);/g;
  let um;
  while ((um = usingRe.exec(clean)) !== null) {
    typedefs[um[1]] = um[2].trim();
  }

  // `class Name { ... };` / `struct Name { ... };` (brace-balanced)
  const classHdrRe = /\b(class|struct)\s+([a-zA-Z_]\w*)(?:\s*:\s*[^{;]*)?\{/g;
  let cm;
  while ((cm = classHdrRe.exec(clean)) !== null) {
    const clsName = cm[2];
    const openBrace = cm.index + cm[0].length - 1;
    const blk = readBalancedDelimited(clean, openBrace, '{', '}');
    if (!blk) continue;
    classHdrRe.lastIndex = blk.endIdx + 1;
    const body = blk.inner;
    const fields = [];
    const methods = [];

    // Strip nested brace blocks inside methods so statements split cleanly on top-level semicolons
    let topBody = '';
    for (let bi = 0; bi < body.length; bi += 1) {
      if (body[bi] === '{') {
        const innerBlk = readBalancedDelimited(body, bi, '{', '}');
        if (innerBlk) {
          topBody += ';';
          bi = innerBlk.endIdx;
          continue;
        }
      }
      topBody += body[bi];
    }

    // Methods inside class
    const mRe = /(?:virtual\s+|inline\s+|static\s+|explicit\s+|constexpr\s+)*((?:const\s+|unsigned\s+|signed\s+|std::)*[a-zA-Z_]\w*(?:\s*<(?:[^<>]|<[^<>]*>)*>)?(?:\s*[*&]+)?)\s+([a-zA-Z_]\w*)\s*\(([^)]*)\)\s*(?:const\s*)?(?:override\s*|noexcept\s*)*(?:;|=)?/g;
    let mm;
    while ((mm = mRe.exec(topBody)) !== null) {
      const mName = mm[2];
      if (['if', 'for', 'while', 'switch', 'return', clsName].includes(mName)) continue;
      methods.push({ name: mName, returnType: mm[1].trim(), rawParams: mm[3].trim() });
    }

    // Fields inside class (top-level statements ending with ; without () )
    for (const stmt of topBody.split(';')) {
      const s = stmt.replace(/\b(?:public|private|protected)\s*:/g, '').trim();
      if (!s || s.includes('(') || s.includes('{')) continue;
      const fm = s.match(/^(?:const\s+|static\s+|mutable\s+)?((?:std::)?[a-zA-Z_]\w*(?:\s*<(?:[^<>]|<[^<>]*>)*>)?)\s*([*&]+)?\s*([a-zA-Z_]\w*)(?:\s*(?:=|\{).*)?$/);
      if (fm && !['return', 'using', 'typedef', 'friend'].includes(fm[1])) {
        fields.push({ name: fm[3], type: fm[1].trim(), isPtr: Boolean(fm[2] && fm[2].includes('*')) });
      }
    }

    classes[clsName] = { name: clsName, fields, methods };
  }

  // Top-level functions (scanned outside class/struct bodies)
  const cleanTop = stripTopLevelClassBodies(clean);
  const fnRe = /(?:^|\n)\s*(?:template\s*<[^>]+>\s*)?(?:inline\s+|static\s+|constexpr\s+)*((?:const\s+|unsigned\s+|signed\s+|std::)*[a-zA-Z_]\w*(?:<(?:[^<>]|<[^<>]*>)*>)?(?:\s*[*&]+)?)\s+([a-zA-Z_]\w*)\s*\(([^)]*)\)\s*(?:\{|;)/g;
  const CPP_CTL = new Set(['if', 'for', 'while', 'switch', 'return', 'catch', 'sizeof']);
  let fnm;
  while ((fnm = fnRe.exec(cleanTop)) !== null) {
    const fnName = fnm[2];
    if (CPP_CTL.has(fnName)) continue;
    const rawParams = fnm[3].trim();
    const params = rawParams && rawParams !== 'void'
      ? rawParams.split(',').map((p) => p.trim()).filter(Boolean)
      : [];
    functions.push({ name: fnName, returnType: fnm[1].trim(), params, rawParams });

    // Extract function parameters into variables
    for (const p of params) {
      const pm = p.match(/^(?:const\s+)?((?:std::)?[a-zA-Z_]\w*(?:\s*<[^>]+>)?)\s*([*&]+)?\s*([a-zA-Z_]\w*)(?:\s*=.*)?$/);
      if (pm) {
        const norm = normalizeCppContainer(pm[1]);
        const isPtr = Boolean(pm[2] && pm[2].includes('*'));
        variables[pm[3]] = {
          containerType: norm.containerType,
          innerType: norm.innerType,
          isPtr,
          rawType: pm[1].trim(),
          userClass: classes[norm.baseName] ? norm.baseName : null
        };
      }
    }
  }

  // STL & user class variable declarations: `vector<int> v;`, `std::unordered_map<string, vector<int>> mp(n);`, `MyClass *ptr = ...;`
  const declRe = /(?:^|[;{}])\s*(?:const\s+|static\s+)?((?:std::)?[a-zA-Z_]\w*(?:\s*<(?:[^<>]|<[^<>]*>)*>)?)\s*([*&]+)?\s+([a-zA-Z_]\w*(?:\s*(?:\([^)]*\)|\{[^}]*\}))?(?:\s*,\s*[*&]?\s*[a-zA-Z_]\w*(?:\s*(?:\([^)]*\)|\{[^}]*\}))?)*)\s*(?=[=;])/g;
  const SKIP_TYPES = new Set(['return', 'using', 'typedef', 'namespace', 'class', 'struct', 'enum', 'if', 'else', 'for', 'while', 'switch', 'case', 'break', 'continue', 'throw', 'delete', 'new', 'auto']);
  let dm;
  while ((dm = declRe.exec(clean)) !== null) {
    const rawType = dm[1].trim();
    const baseTypeToken = rawType.replace(/^std::/, '').split('<')[0].trim();
    if (SKIP_TYPES.has(baseTypeToken)) continue;
    const resolvedType = typedefs[baseTypeToken] || rawType;
    const norm = normalizeCppContainer(resolvedType);
    const ptrPrefix = Boolean(dm[2] && dm[2].includes('*'));

    for (const part of dm[3].split(',')) {
      const vm = part.trim().match(/^([*&]+)?\s*([a-zA-Z_]\w*)/);
      if (vm) {
        const varName = vm[2];
        const isPtr = ptrPrefix || Boolean(vm[1] && vm[1].includes('*'));
        variables[varName] = {
          containerType: norm.containerType,
          innerType: norm.innerType,
          isPtr,
          rawType: resolvedType,
          userClass: classes[norm.baseName] ? norm.baseName : null
        };
      }
    }
  }

  // `auto it = mp.find(...)` -> map_iterator (has first, second) or `auto var = make_unique<T>(...)`
  const autoRe = /\bauto\s+([a-zA-Z_]\w*)\s*=\s*([^;]+);/g;
  let am;
  while ((am = autoRe.exec(clean)) !== null) {
    const vName = am[1];
    const rhs = am[2].trim();
    if (/\.(?:find|lower_bound|upper_bound|begin|end|rbegin|rend)\s*\(/.test(rhs)) {
      const objM = rhs.match(/^([a-zA-Z_]\w*)\./);
      const targetVar = objM ? variables[objM[1]] : null;
      if (targetVar && ['map', 'unordered_map', 'multimap'].includes(targetVar.containerType)) {
        variables[vName] = { containerType: 'pair', innerType: null, isPtr: true, rawType: 'iterator', userClass: null };
      } else {
        variables[vName] = { containerType: null, innerType: null, isPtr: true, rawType: 'auto', userClass: null };
      }
    } else if (/make_unique\s*<([^>]+)>|make_shared\s*<([^>]+)>/.test(rhs)) {
      const mu = rhs.match(/make_(?:unique|shared)\s*<([^>]+)>/);
      const inner = mu ? (mu[1] || mu[2]).trim() : null;
      variables[vName] = { containerType: 'smart_ptr', innerType: inner, isPtr: false, rawType: `smart_ptr<${inner}>`, userClass: null };
    } else if (/make_pair\s*\(/.test(rhs)) {
      variables[vName] = { containerType: 'pair', innerType: null, isPtr: false, rawType: 'pair', userClass: null };
    } else {
      variables[vName] = { containerType: null, innerType: null, isPtr: false, rawType: 'auto', userClass: null };
    }
  }

  // Structured bindings & range-for variables
  const bindRe = /\b(?:const\s+)?auto\s*[&*]?\s*\[([^\]]+)\]/g;
  let bm;
  while ((bm = bindRe.exec(clean)) !== null) {
    for (const v of bm[1].split(',')) {
      const vn = v.trim();
      if (/^[a-zA-Z_]\w*$/.test(vn)) {
        variables[vn] = { containerType: null, innerType: null, isPtr: false, rawType: 'auto', userClass: null };
      }
    }
  }
  const rangeForRe = /\bfor\s*\(\s*(?:const\s+)?([a-zA-Z_][\w:<>]*)\s*[*&]?\s+([a-zA-Z_]\w*)\s*:/g;
  let rf;
  while ((rf = rangeForRe.exec(clean)) !== null) {
    const norm = normalizeCppContainer(rf[1]);
    variables[rf[2]] = {
      containerType: norm.containerType,
      innerType: norm.innerType,
      isPtr: false,
      rawType: rf[1],
      userClass: classes[norm.baseName] ? norm.baseName : null
    };
  }

  return { includes, usingNamespaceStd, macros, typedefs, classes, functions, variables };
}

export function extractCppSymbols(monaco, activeModel) {
  const active = getCached(activeModel, parseCpp);
  if (!active) return null;

  const classes = { ...active.classes };
  const functions = [...active.functions];
  const models = monaco?.editor?.getModels ? monaco.editor.getModels() : [];
  const activeUri = activeModel?.uri?.toString();

  for (const m of models) {
    if (!m || m.uri?.toString() === activeUri) continue;
    if (m.getLanguageId && m.getLanguageId() === 'cpp') {
      const p = getCached(m, parseCpp);
      if (p) {
        Object.assign(classes, p.classes);
        for (const fn of p.functions) {
          if (!functions.some((f) => f.name === fn.name)) functions.push(fn);
        }
      }
    }
  }

  return { ...active, classes, functions };
}

// =============================================================================
// JAVA EXTRACTOR
// =============================================================================
const JAVA_KNOWN_TYPES = new Set([
  'Scanner', 'BufferedReader', 'StringTokenizer', 'String', 'StringBuilder',
  'ArrayList', 'LinkedList', 'List', 'HashMap', 'TreeMap', 'Map',
  'HashSet', 'TreeSet', 'Set', 'Queue', 'PriorityQueue', 'ArrayDeque', 'Stack'
]);

function parseJava(code) {
  const clean = stripCLikeCommentsAndStrings(code, false);
  const classes = {};
  const methods = [];
  const variables = {};

  // Methods
  const methodRe = /(?:public|private|protected|static|final|synchronized|\s)+([a-zA-Z_][\w<>[\]]*)\s+([a-zA-Z_]\w*)\s*\(([^)]*)\)\s*(?:throws\s+[^{]+)?\{/g;
  let mm;
  while ((mm = methodRe.exec(clean)) !== null) {
    const mName = mm[2];
    if (['if', 'for', 'while', 'switch', 'catch'].includes(mName)) continue;
    methods.push({ name: mName, returnType: mm[1].trim(), rawParams: mm[3].trim() });
    for (const p of mm[3].split(',')) {
      const pm = p.trim().match(/^([a-zA-Z_]\w*)(?:\s*<[^>]+>)?(\[\])?\s+([a-zA-Z_]\w*)$/);
      if (pm) {
        const base = pm[2] ? 'array' : (JAVA_KNOWN_TYPES.has(pm[1]) ? pm[1] : pm[1]);
        variables[pm[3]] = base;
      }
    }
  }

  // Class definitions
  const clsRe = /\bclass\s+([a-zA-Z_]\w*)/g;
  let cm;
  while ((cm = clsRe.exec(clean)) !== null) {
    classes[cm[1]] = { name: cm[1] };
  }

  // Variable declarations: `HashMap<String, List<Integer>> map = ...;` or `int[] arr = ...;`
  const varRe = /(?:^|[;{}])\s*(?:final\s+)?([a-zA-Z_]\w*)(?:\s*<(?:[^<>]|<[^<>]*>)*>)?(\s*\[\s*\])?\s+([a-zA-Z_]\w*)\s*(?:=|;)/g;
  const SKIP = new Set(['return', 'import', 'package', 'class', 'interface', 'new', 'throw', 'case', 'else']);
  let vm;
  while ((vm = varRe.exec(clean)) !== null) {
    const t = vm[1];
    if (SKIP.has(t)) continue;
    variables[vm[3]] = vm[2] ? 'array' : t;
  }

  return { classes, methods, variables };
}

export function extractJavaSymbols(activeModel) {
  return getCached(activeModel, parseJava);
}

// =============================================================================
// SQL EXTRACTOR
// =============================================================================
const SQL_NON_ALIAS = new Set([
  'WHERE', 'ON', 'JOIN', 'INNER', 'LEFT', 'RIGHT', 'FULL', 'OUTER', 'CROSS',
  'SET', 'GROUP', 'ORDER', 'HAVING', 'LIMIT', 'OFFSET', 'UNION', 'EXCEPT',
  'INTERSECT', 'AS', 'USING', 'VALUES', 'AND', 'OR'
]);

function parseSql(code) {
  const tables = {};  // lowerName -> { name, columns: [{ name, type }] }
  const aliases = {}; // alias -> lowerTableName

  const cleanSql = code
    .replace(/--[^\n]*/g, '')
    .replace(/\/\*[\s\S]*?\*\//g, '');

  const createHdrRe = /CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?\s+[`"[]?([a-zA-Z_]\w*)[`"\]]?\s*\(/gi;
  let cm;
  while ((cm = createHdrRe.exec(cleanSql)) !== null) {
    const tableName = cm[1];
    const openParen = cm.index + cm[0].length - 1;
    const blk = readBalancedDelimited(cleanSql, openParen, '(', ')');
    if (!blk) continue;
    createHdrRe.lastIndex = blk.endIdx + 1;
    const columns = [];
    for (const part of splitTopLevelCommas(blk.inner)) {
      const colStr = part.trim();
      if (!colStr || /^(?:PRIMARY|FOREIGN|UNIQUE|CHECK|CONSTRAINT)\b/i.test(colStr)) continue;
      const colM = colStr.match(/^[`"[]?([a-zA-Z_]\w*)[`"\]]?\s+([a-zA-Z_]\w*(?:\([^)]*\))?)/i);
      if (colM) {
        columns.push({ name: colM[1], type: colM[2].toUpperCase() });
      }
    }
    tables[tableName.toLowerCase()] = { name: tableName, columns };
  }

  const aliasRe = /\b(?:FROM|JOIN)\s+[`"[]?([a-zA-Z_]\w*)[`"\]]?(?:\s+(?:AS\s+)?([a-zA-Z_]\w*))?/gi;
  let am;
  while ((am = aliasRe.exec(code)) !== null) {
    const tbl = am[1].toLowerCase();
    const alias = am[2];
    if (alias && !SQL_NON_ALIAS.has(alias.toUpperCase())) {
      aliases[alias.toLowerCase()] = tbl;
    }
  }

  return { tables, aliases };
}

export function extractSqlSymbols(monaco, activeModel) {
  const active = getCached(activeModel, parseSql);
  if (!active) return null;
  const tables = { ...active.tables };
  const models = monaco?.editor?.getModels ? monaco.editor.getModels() : [];
  const activeUri = activeModel?.uri?.toString();
  for (const m of models) {
    if (!m || m.uri?.toString() === activeUri) continue;
    if (m.getLanguageId && m.getLanguageId() === 'sql') {
      const p = getCached(m, parseSql);
      if (p) Object.assign(tables, p.tables);
    }
  }
  return { tables, aliases: active.aliases };
}

// =============================================================================
// GENERIC EXTRACTOR (Go, Rust, PHP, Ruby, R, Shell)
// =============================================================================
function parseGenericLang(code, langId) {
  const functions = [];
  const variables = new Set();

  if (langId === 'javascript' || langId === 'typescript') {
    for (const m of code.matchAll(/\bfunction\s+([a-zA-Z_$][\w$]*)\s*\(([^)]*)\)/g)) {
      functions.push({ name: m[1], rawParams: m[2].trim() });
    }
    for (const m of code.matchAll(/\b(?:const|let|var)\s+([a-zA-Z_$][\w$]*)\s*=\s*(?:async\s+)?(?:\([^)]*\)|[a-zA-Z_$][\w$]*)\s*=>/g)) {
      functions.push({ name: m[1], rawParams: '' });
    }
    for (const m of code.matchAll(/\b(?:const|let|var)\s+([a-zA-Z_$][\w$]*)\s*(?::[^=]+)?=/g)) {
      if (!functions.some((f) => f.name === m[1])) {
        variables.add(m[1]);
      }
    }
    for (const m of code.matchAll(/\b(?:const|let)\s+\[\s*([a-zA-Z_$][\w$]*)\s*,\s*([a-zA-Z_$][\w$]*)\s*\]\s*=/g)) {
      variables.add(m[1]);
      if (!functions.some((f) => f.name === m[2])) {
        functions.push({ name: m[2], rawParams: 'value' });
      }
    }
  } else if (langId === 'go') {
    for (const m of code.matchAll(/\bfunc\s+(?:\([^)]+\)\s*)?([a-zA-Z_]\w*)\s*\(([^)]*)\)/g)) {
      functions.push({ name: m[1], rawParams: m[2].trim() });
    }
    for (const m of code.matchAll(/\b([a-zA-Z_]\w*)\s*:=/g)) variables.add(m[1]);
    for (const m of code.matchAll(/\bvar\s+([a-zA-Z_]\w*)/g)) variables.add(m[1]);
  } else if (langId === 'rust') {
    for (const m of code.matchAll(/\bfn\s+([a-zA-Z_]\w*)\s*\(([^)]*)\)/g)) {
      functions.push({ name: m[1], rawParams: m[2].trim() });
    }
    for (const m of code.matchAll(/\blet\s+(?:mut\s+)?([a-zA-Z_]\w*)/g)) variables.add(m[1]);
  } else if (langId === 'php') {
    for (const m of code.matchAll(/\bfunction\s+([a-zA-Z_]\w*)\s*\(([^)]*)\)/g)) {
      functions.push({ name: m[1], rawParams: m[2].trim() });
    }
    for (const m of code.matchAll(/(\$[a-zA-Z_]\w*)\s*=/g)) variables.add(m[1]);
  } else if (langId === 'ruby') {
    for (const m of code.matchAll(/\bdef\s+([a-zA-Z_]\w*[!?]?)(?:\(([^)]*)\))?/g)) {
      functions.push({ name: m[1], rawParams: (m[2] || '').trim() });
    }
    for (const m of code.matchAll(/^\s*([a-z_]\w*)\s*=/gm)) variables.add(m[1]);
  } else if (langId === 'r') {
    for (const m of code.matchAll(/([a-zA-Z_][\w.]*)\s*<-\s*function\s*\(([^)]*)\)/g)) {
      functions.push({ name: m[1], rawParams: m[2].trim() });
    }
    for (const m of code.matchAll(/([a-zA-Z_][\w.]*)\s*<-/g)) variables.add(m[1]);
  } else if (langId === 'shell') {
    for (const m of code.matchAll(/^\s*(?:function\s+)?([a-zA-Z_]\w*)\s*\(\s*\)/gm)) {
      functions.push({ name: m[1], rawParams: '' });
    }
    for (const m of code.matchAll(/^\s*(?:local\s+|export\s+)?([A-Za-z_]\w*)=/gm)) variables.add(m[1]);
  }

  return { functions, variables: Array.from(variables) };
}

export function extractGenericSymbols(activeModel, langId) {
  return getCached(activeModel, (code) => parseGenericLang(code, langId));
}
