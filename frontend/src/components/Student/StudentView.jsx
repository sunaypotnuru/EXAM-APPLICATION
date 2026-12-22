import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Editor from '@monaco-editor/react';
import {
  AlertTriangle, BookOpen, CheckCircle, Clock, Database, FileCode, FilePlus, FileText, FlaskConical, Globe, Lock, Maximize2, Minimize2, MessageSquare,
  Pencil, Play, Save, ShieldAlert, ShieldCheck, Trash2, Wifi, WifiOff, X, Files, BarChart2, Image as ImageIcon,
  HelpCircle, Sparkles, Sun, Moon, ChevronUp, ChevronDown, Bookmark, RotateCcw, ChevronLeft, ChevronRight, Loader2,
  Folder, FolderPlus, FolderOpen, EyeOff, WrapText,
} from 'lucide-react';
import TerminalPanel from './TerminalPanel';
import WebviewPreview from './WebviewPreview';
import LockdownOverlay from './LockdownOverlay';
import AssistantModal from './AssistantModal';
import VisualizerPanel from './VisualizerPanel';
import ImageViewer from './ImageViewer';
import PdfViewer from './PdfViewer';
import CanvasPdfViewer from '../Common/CanvasPdfViewer';
import ShortcutsModal from './ShortcutsModal';
import ConfirmModal from './ConfirmModal';
import AnomalyListModal from './AnomalyListModal';
import TimeWarningModal from './TimeWarningModal';
import { TestsPanel, DatabasePanel, MessagesPanel, PreviewPanel } from './SidePanels';
import ExamLogo from '../Common/ExamLogo';
import { useBranding } from '../../hooks/useBranding';
import { useViewportHeightClip } from '../../hooks/useViewportHeightClip';
import useProctoring from '../../hooks/useProctoring';
import { isExamFullscreen, isNativeKioskFs } from '../../utils/kioskFullscreen';
import { installAppZoomHandler } from '../../utils/appZoom';
import { studentApi, draftStore, isMac, syncDesktopChrome } from '../../services/api';
import { voiceAnnouncer } from '../../services/voice';
import { isPreviewable } from '../../services/webviewUtils';

const PREVIEW_TAB = '__preview__';
const IDLE_SCRATCH_PATH = '__idle_scratch__';
const isVirtualWorkspacePath = (p) => !p || p === PREVIEW_TAB || p === IDLE_SCRATCH_PATH;
const ALLOWED_FILE_EXTS = new Set([
  'py', 'java', 'c', 'cpp', 'cc', 'cxx', 'h', 'hpp', 'js', 'mjs', 'cjs', 'jsx',
  'ts', 'tsx', 'go', 'rs', 'php', 'rb', 'r', 'sh', 'bash', 'sql', 'txt', 'md',
  'json', 'csv', 'tsv', 'dat', 'xml', 'yaml', 'yml', 'html', 'htm', 'css', 'pdf', 'doc', 'docx',
  'xlsx', 'xls', 'parquet', 'zip', 'gz', 'tar', 'bin',
  'png', 'jpg', 'jpeg', 'svg', 'gif', 'webp', 'bmp',
]);

const MOD = isMac() ? 'Cmd' : 'Ctrl';
import { registerObsidianDarkTheme, setupErrorLens, setupAutoCloseTag, setBuiltinWorkersCompletionEnabled, registerPylanceIntelliSense } from '../../services/editorExtensions';

const LANG_BY_EXT = {
  py: 'python', c: 'c', h: 'c', cpp: 'cpp', cc: 'cpp', cxx: 'cpp', hpp: 'cpp', java: 'java', js: 'javascript', jsx: 'javascript', mjs: 'javascript', cjs: 'javascript',
  ts: 'typescript', tsx: 'typescript', go: 'go', rs: 'rust', php: 'php', rb: 'ruby', r: 'r', sh: 'shell', bash: 'shell', sql: 'sql', html: 'html', htm: 'html',
  css: 'css', json: 'json', md: 'markdown', xml: 'xml', yaml: 'yaml', yml: 'yaml', txt: 'plaintext', csv: 'plaintext',
};
const RUNNABLE = { py: 'python', c: 'c', cpp: 'cpp', cc: 'cpp', cxx: 'cpp', java: 'java', js: 'javascript', mjs: 'javascript', cjs: 'javascript', ts: 'typescript', go: 'go', rs: 'rust', php: 'php', rb: 'ruby', r: 'r', sh: 'bash', bash: 'bash', sql: 'sql' };

const LANG_OPTIONS = [
  { id: 'python', label: 'Python 3', ext: 'py' },
  { id: 'c', label: 'C (GCC)', ext: 'c' },
  { id: 'cpp', label: 'C++ (G++)', ext: 'cpp' },
  { id: 'java', label: 'Java (OpenJDK)', ext: 'java' },
  { id: 'javascript', label: 'JavaScript (Node)', ext: 'js' },
  { id: 'typescript', label: 'TypeScript', ext: 'ts' },
  { id: 'html', label: 'HTML5 (Live Preview)', ext: 'html' },
  { id: 'css', label: 'CSS3 (Stylesheet)', ext: 'css' },
  { id: 'react', label: 'React (JSX / Live Preview)', ext: 'jsx' },
  { id: 'go', label: 'Go', ext: 'go' },
  { id: 'rust', label: 'Rust', ext: 'rs' },
  { id: 'php', label: 'PHP', ext: 'php' },
  { id: 'ruby', label: 'Ruby', ext: 'rb' },
  { id: 'r', label: 'R (Rscript)', ext: 'r' },
  { id: 'bash', label: 'Bash / Shell', ext: 'sh' },
  { id: 'sql', label: 'SQL (RDBMS)', ext: 'sql' },
];

const LANG_TEMPLATES = {
  python: '# Python 3 Solution\n\ndef main():\n    # Write your solution here\n    pass\n\nif __name__ == "__main__":\n    main()\n',
  c: '#include <stdio.h>\n\nint main() {\n    // Write your solution here\n    return 0;\n}\n',
  cpp: '#include <iostream>\nusing namespace std;\n\nint main() {\n    // Write your solution here\n    return 0;\n}\n',
  java: 'import java.util.*;\n\npublic class Main {\n    public static void main(String[] args) {\n        // Write your solution here\n    }\n}\n',
  javascript: '// JavaScript Solution\nfunction main() {\n    // Write your solution here\n}\nmain();\n',
  typescript: '// TypeScript Solution\nfunction main(): void {\n    // Write your solution here\n}\nmain();\n',
  html: '<!DOCTYPE html>\n<html lang="en">\n<head>\n  <meta charset="UTF-8" />\n  <title>Solution</title>\n  <link rel="stylesheet" href="styles.css" />\n</head>\n<body>\n  <main id="app">\n    <h1>Hello World</h1>\n  </main>\n</body>\n</html>\n',
  css: '/* Stylesheet */\nbody {\n  font-family: system-ui, sans-serif;\n  margin: 0;\n  padding: 24px;\n}\n',
  react: 'import React, { useState } from "react";\n\nexport default function App() {\n  const [count, setCount] = useState(0);\n  return (\n    <div style={{ fontFamily: "system-ui, sans-serif", padding: 20 }}>\n      <h2>React Application</h2>\n      <button onClick={() => setCount((c) => c + 1)}>Clicks: {count}</button>\n    </div>\n  );\n}\n',
  go: 'package main\n\nimport "fmt"\n\nfunc main() {\n    // Write your solution here\n    fmt.Println("Running")\n}\n',
  rust: 'fn main() {\n    // Write your solution here\n}\n',
  php: "<?php\n// PHP Solution\n",
  ruby: "# Ruby Solution\n",
  r: "# R Solution\n",
  bash: "#!/usr/bin/env bash\n# Bash Solution\n",
  sql: '-- SQL Solution\nSELECT 1;\n',
};

const LANG_MAIN_FILES = {
  python: 'solution.py',
  c: 'main.c',
  cpp: 'main.cpp',
  java: 'Main.java',
  javascript: 'solution.js',
  typescript: 'solution.ts',
  html: 'index.html',
  css: 'styles.css',
  react: 'App.jsx',
  go: 'main.go',
  rust: 'main.rs',
  php: 'solution.php',
  ruby: 'solution.rb',
  r: 'solution.R',
  bash: 'solution.sh',
  sql: 'solution.sql',
};
const ext = (p) => (p || '').split('.').pop().toLowerCase();
const IMAGE_EXTS = new Set(['png', 'jpg', 'jpeg', 'svg', 'gif', 'webp', 'bmp']);
const isImage = (p) => IMAGE_EXTS.has(ext(p));
const PDF_EXTS = new Set(['pdf']);
const isPdf = (p) => PDF_EXTS.has(ext(p));
const DOC_EXTS = new Set(['doc', 'docx']);
const isDoc = (p) => DOC_EXTS.has(ext(p));
const DATASET_BIN_EXTS = new Set(['xlsx', 'xls', 'parquet', 'zip', 'gz', 'tar', 'bin']);
const isDatasetBinary = (p) => DATASET_BIN_EXTS.has(ext(p));
const isBinary = (p) => isImage(p) || isPdf(p) || isDoc(p) || isDatasetBinary(p);
const monacoLang = (p) => LANG_BY_EXT[ext(p)] || 'plaintext';
const runLang = (p) => RUNNABLE[ext(p)] || null;
const fmt = (secs) => {
  const s = Math.max(0, Math.floor(secs));
  return `${String(Math.floor(s / 3600)).padStart(2, '0')}:${String(Math.floor((s % 3600) / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
};
const computeIdeRemaining = (t, isPaused, nowMs = Date.now()) => {
  if (!t) return 0;
  if (isPaused) return Math.max(0, t.remaining_seconds ?? 0);
  const anchor = t.localAnchor || nowMs;
  const serverNowStr = t.serverNow || t.server_now;
  if (t.started && t.deadline && serverNowStr) {
    const srvMs = Date.parse(serverNowStr);
    const ddlMs = Date.parse(t.deadline);
    if (!Number.isNaN(srvMs) && !Number.isNaN(ddlMs)) {
      const estimatedServerNow = srvMs + Math.max(0, nowMs - anchor);
      return Math.max(0, (ddlMs - estimatedServerNow) / 1000);
    }
  }
  return Math.max(0, (t.remaining_seconds ?? 0) - Math.max(0, nowMs - anchor) / 1000);
};
function StudentIdeTimer({ timing, isPaused }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!timing?.started || isPaused) return undefined;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [timing?.started, isPaused]);
  const rem = computeIdeRemaining(timing, isPaused, now);
  return (
    <div className={`ide-timer ${rem < 600 ? 'warn pulse' : ''} ${isPaused ? 'paused' : ''}`} title="Time remaining (kept by the server)">
      <Clock size={16} /> {isPaused ? 'PAUSED ' : ''}{fmt(rem)}
    </div>
  );
}

export default function StudentView({
  state,
  setState,
  connected,
  agentOnline,
  messages,
  setMessages,
  anomalyHistory = [],
  onRefreshAnomalies,
  onSubmitted,
}) {
  const { branding } = useBranding();
  const clippedHeight = useViewportHeightClip();
  const roll = state.roll_number;
  const allowCodeCompletion = state.slot?.allow_code_completion ?? true;
  const backupKey = `uai_unsaved_${state.slot?.id}_${roll}`;
  const [files, setFiles] = useState([]); // [{file_path}]
  const [contents, setContents] = useState({});
  const [dirty, setDirty] = useState({});
  const [readOnly, setReadOnly] = useState([]);
  const [activeFile, setActiveFile] = useState(null);
  const [tabs, setTabs] = useState([]);
  const [paper, setPaper] = useState(null);
  const [side, setSide] = useState('files');
  const [visualizerRefresh, setVisualizerRefresh] = useState(0);
  const [showAnomaliesModal, setShowAnomaliesModal] = useState(false);
  const [anomaliesLoading, setAnomaliesLoading] = useState(false);
  const anomalyHoverTimerRef = useRef(null);
  const lastAnomalyFetchRef = useRef(0);
  const openAnomalyOverlay = useCallback(() => {
    if (anomalyHoverTimerRef.current) clearTimeout(anomalyHoverTimerRef.current);
    setShowAnomaliesModal(true);
    const now = Date.now();
    if (onRefreshAnomalies && now - lastAnomalyFetchRef.current > 2500) {
      lastAnomalyFetchRef.current = now;
      setAnomaliesLoading(true);
      Promise.resolve(onRefreshAnomalies()).finally(() => setAnomaliesLoading(false));
    }
  }, [onRefreshAnomalies]);
  const scheduleCloseAnomalyOverlay = useCallback(() => {
    if (anomalyHoverTimerRef.current) clearTimeout(anomalyHoverTimerRef.current);
    anomalyHoverTimerRef.current = setTimeout(() => setShowAnomaliesModal(false), 180);
  }, []);
  useEffect(() => () => {
    if (anomalyHoverTimerRef.current) clearTimeout(anomalyHoverTimerRef.current);
  }, []);
  const [paperPdfBlobUrl, setPaperPdfBlobUrl] = useState('');
  const [paperPdfError, setPaperPdfError] = useState('');
  const [paperExpandedWindow, setPaperExpandedWindow] = useState(false);
  const [paperWinBox, setPaperWinBox] = useState(() => ({ width: 720, height: 480, x: null, y: null }));
  const [isFullscreen, setIsFullscreen] = useState(() => isExamFullscreen());
  const [assistant, setAssistant] = useState(null);
  const [preparingSubmit, setPreparingSubmit] = useState(false);
  const [saveStatus, setSaveStatus] = useState('saved');
  const [lastSaved, setLastSaved] = useState(null);
  const [previewSourceFile, setPreviewSourceFile] = useState('index.html');
  const [running, setRunning] = useState(false);
  const [newName, setNewName] = useState(null);
  const [newFolderName, setNewFolderName] = useState(null);
  const [customFolders, setCustomFolders] = useState(() => new Set());
  const [collapsedFolders, setCollapsedFolders] = useState(() => new Set());
  const [renaming, setRenaming] = useState(null);
  const [disconnectedSecs, setDisconnectedSecs] = useState(0);
  const [timeOver, setTimeOver] = useState(() => Boolean(state.timing?.started && !state.is_paused && computeIdeRemaining(state.timing, state.is_paused) <= 0));
  const [terminalHeight, setTerminalHeight] = useState(200);
  const [isDraggingH, setIsDraggingH] = useState(false);
  const [questionHeight, setQuestionHeight] = useState(150);
  const [questionCollapsed, setQuestionCollapsed] = useState(true);
  const [showQuestion, setShowQuestion] = useState(true);
  const [questionZoom, setQuestionZoom] = useState(100);
  const [isDraggingQ, setIsDraggingQ] = useState(false);
  const [sidebarWidth, setSidebarWidth] = useState(260);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [isDraggingSide, setIsDraggingSide] = useState(false);
  const [wordWrap, setWordWrap] = useState(false);
  const [fontSize, setFontSize] = useState(14);
  const [showShortcuts, setShowShortcuts] = useState(false);
  const [confirmModal, setConfirmModal] = useState(null);
  const [theme, setTheme] = useState(() => {
    if (typeof window !== 'undefined') {
      const stored = localStorage.getItem('uai_theme');
      if (stored === 'dark' || stored === 'light') return stored;
    }
    return 'light';
  });

  const [activeQuestionIdx, setActiveQuestionIdx] = useState(0);
  const [markedForReview, setMarkedForReview] = useState({});
  const [questionStatus, setQuestionStatus] = useState({ 0: 'visited' });

  useEffect(() => {
    try {
      localStorage.setItem('uai_theme', theme);
    } catch { /* ignore */ }
    if (typeof document !== 'undefined') {
      document.body.classList.remove('theme-dark', 'theme-light', 'theme-contrast');
      document.body.classList.add(`theme-${theme}`);
      document.documentElement.setAttribute('data-theme', theme);
    }
    const isDark = theme === 'dark';
    syncDesktopChrome({
      theme: isDark ? 'dark' : 'light',
      bg: isDark ? '#131421' : '#f8fafc',
      bgCss: '',
      border: isDark ? '#232541' : '#e2e8f0',
      text: isDark ? '#f8fafc' : '#0f172a',
      muted: isDark ? '#94a3b8' : '#64748b',
      iconColor: isDark ? '#94a3b8' : '#64748b',
      subtitle: state?.slot?.exam_lab_id ? `Exam Mode · ${state.slot.exam_lab_id}` : 'Exam Mode',
      online: !!connected,
    });
  }, [theme, state?.slot?.exam_lab_id, connected]);

  const editorRef = useRef(null);
  const monacoRef = useRef(null);
  const termRef = useRef(null);
  const contentsRef = useRef(contents);
  const dirtyRef = useRef(dirty);
  const activeFileRef = useRef(activeFile);
  const customFoldersRef = useRef(customFolders);
  const readOnlyRef = useRef(readOnly);
  const virtualPaperPathRef = useRef(null);
  const keystrokesRef = useRef(0);
  const clipRef = useRef('');
  const internalEditRef = useRef(false);
  const internalEditDepthRef = useRef(0);
  const suggestAcceptUntilRef = useRef(0);
  const savePromiseRef = useRef(null);
  const saveRetryTimerRef = useRef(null);
  const workspaceMutationLockRef = useRef(false);
  const saveAllRef = useRef(null);
  const announcedRef = useRef({});
  const setInternalEdit = useCallback((active) => {
    internalEditDepthRef.current = Math.max(0, internalEditDepthRef.current + (active ? 1 : -1));
    internalEditRef.current = internalEditDepthRef.current > 0;
  }, []);
  const [timeWarnModal, setTimeWarnModal] = useState(null);
  const getRemainingSecs = useCallback(
    () => computeIdeRemaining(state.timing, state.is_paused, Date.now()),
    [state.timing, state.is_paused],
  );
  const knownPlotsRef = useRef(new Set());
  const boilerplatesRef = useRef({});
  const allowCodeCompletionRef = useRef(allowCodeCompletion);
  const allowCompletionCtxRef = useRef(null);
  const errorLensDispRef = useRef(null);
  const autoCloseDispRef = useRef(null);
  const contentChangeDispRef = useRef(null);
  const keyDownDispRef = useRef(null);
  const mouseDownDispRef = useRef(null);
  const editorDisposeDispRef = useRef(null);

  const disposeEditorListeners = useCallback(() => {
    try { errorLensDispRef.current?.dispose?.(); } catch {}
    try { autoCloseDispRef.current?.dispose?.(); } catch {}
    try { contentChangeDispRef.current?.dispose?.(); } catch {}
    try { keyDownDispRef.current?.dispose?.(); } catch {}
    try { mouseDownDispRef.current?.dispose?.(); } catch {}
    try { editorDisposeDispRef.current?.dispose?.(); } catch {}
    errorLensDispRef.current = null;
    autoCloseDispRef.current = null;
    contentChangeDispRef.current = null;
    keyDownDispRef.current = null;
    mouseDownDispRef.current = null;
    editorDisposeDispRef.current = null;
    allowCompletionCtxRef.current = null;
  }, []);

  useEffect(() => {
    allowCodeCompletionRef.current = allowCodeCompletion;
    if (allowCompletionCtxRef.current) {
      allowCompletionCtxRef.current.set(!!allowCodeCompletion);
    }
    if (monacoRef.current) {
      setBuiltinWorkersCompletionEnabled(monacoRef.current, !!allowCodeCompletion);
    }
  }, [allowCodeCompletion]);

  useEffect(() => () => {
    disposeEditorListeners();
  }, [disposeEditorListeners]);

  useEffect(() => {
    contentsRef.current = contents;
    dirtyRef.current = dirty;
  }, [contents, dirty]);

  useEffect(() => {
    activeFileRef.current = activeFile;
  }, [activeFile]);

  useEffect(() => {
    customFoldersRef.current = customFolders;
  }, [customFolders]);

  useEffect(() => {
    readOnlyRef.current = readOnly;
  }, [readOnly]);

  const toast = useCallback((text, kind = 'warn') => {
    if (!text) return;
    try {
      window.dispatchEvent(new CustomEvent('uai:proctor-notice', { detail: { text: String(text), kind } }));
    } catch { /* ignore */ }
  }, []);

  const formatCode = useCallback(() => {
    const ed = editorRef.current;
    if (!ed) return;
    const action = ed.getAction('editor.action.formatDocument');
    if (action) {
      setInternalEdit(true);
      let released = false;
      const release = () => {
        if (released) return;
        released = true;
        setInternalEdit(false);
      };
      Promise.resolve(action.run())
        .then(() => toast('Document formatted', 'info'))
        .catch(() => toast('Formatting unavailable or failed for this document', 'warn'))
        .finally(() => {
          setTimeout(release, 250);
        });
    }
  }, [setInternalEdit, toast]);

  const startDragH = useCallback((e) => {
    e.preventDefault();
    setIsDraggingH(true);
    const startY = e.clientY;
    const startH = terminalHeight;

    const onMouseMove = (moveEvent) => {
      const deltaY = startY - moveEvent.clientY;
      const maxHeight = Math.max(200, window.innerHeight * 0.75);
      const newH = Math.min(maxHeight, Math.max(90, startH + deltaY));
      setTerminalHeight(newH);
    };

    const onMouseUp = () => {
      setIsDraggingH(false);
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
      window.removeEventListener('blur', onMouseUp);
    };

    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);
    window.addEventListener('blur', onMouseUp);
  }, [terminalHeight]);

  const startDragQ = useCallback((e) => {
    e.preventDefault();
    setIsDraggingQ(true);
    const startY = e.clientY;
    const startH = questionHeight;

    const onMouseMove = (moveEvent) => {
      const deltaY = moveEvent.clientY - startY;
      const maxHeight = Math.max(160, window.innerHeight * 0.55);
      const newH = Math.min(maxHeight, Math.max(70, startH + deltaY));
      setQuestionHeight(Math.round(newH));
      if (questionCollapsed && newH > 70) setQuestionCollapsed(false);
    };

    const onMouseUp = () => {
      setIsDraggingQ(false);
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
      window.removeEventListener('blur', onMouseUp);
    };

    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);
    window.addEventListener('blur', onMouseUp);
  }, [questionHeight, questionCollapsed]);

  const startDragSide = useCallback((e) => {
    e.preventDefault();
    setIsDraggingSide(true);
    const startX = e.clientX;
    const initialWidth = sidebarCollapsed ? 0 : sidebarWidth;

    const onMouseMove = (moveEvent) => {
      const deltaX = moveEvent.clientX - startX;
      const rawW = initialWidth + deltaX;
      if (rawW < 150) {
        setSidebarCollapsed(true);
      } else {
        setSidebarCollapsed(false);
        setSidebarWidth(Math.round(Math.min(540, Math.max(200, rawW))));
      }
    };

    const onMouseUp = () => {
      setIsDraggingSide(false);
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
      window.removeEventListener('blur', onMouseUp);
    };

    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);
    window.addEventListener('blur', onMouseUp);
  }, [sidebarWidth, sidebarCollapsed]);

  const workable = state.status === 'ACTIVE' && !state.is_locked && !state.is_paused && state.slot?.status === 'LAUNCHED';

  // ---- server timer (isolated 1s tick prevents re-rendering Monaco IDE every second) --------
  const lastRemainingRef = useRef(computeIdeRemaining(state.timing, state.is_paused));
  useEffect(() => {
    const check = () => {
      const rem = computeIdeRemaining(state.timing, state.is_paused, Date.now());
      const nextOver = Boolean(state.timing?.started && rem <= 0 && !state.is_paused);
      setTimeOver((prev) => (prev === nextOver ? prev : nextOver));
      if (!state.timing?.started || state.is_paused || nextOver) {
        lastRemainingRef.current = rem;
        return;
      }
      const prevRem = lastRemainingRef.current;
      if (rem > prevRem + 15) {
        for (const m of [30, 10, 5, 1]) {
          if (rem > m * 60 + 5) delete announcedRef.current[m];
        }
        setTimeWarnModal((cur) => (cur && rem > cur * 60 + 5 ? null : cur));
      }
      lastRemainingRef.current = rem;
      const mins = Math.ceil(rem / 60);
      for (const m of [1, 5, 10, 30]) {
        const thresh = m * 60;
        const crossed = rem <= thresh && (mins === m || prevRem > thresh);
        if (crossed && rem > 0 && !announcedRef.current[m]) {
          announcedRef.current[m] = true;
          if (m === 10 || m === 5) {
            setTimeWarnModal(m);
            break;
          } else {
            toast(`${m} minute${m > 1 ? 's' : ''} remaining`, 'info');
            break;
          }
        }
      }
    };
    check();
    if (!state.timing?.started || state.is_paused) return undefined;
    const t = setInterval(check, 1000);
    return () => clearInterval(t);
  }, [state.timing, state.is_paused, toast]);

  useEffect(() => {
    if (!connected) {
      const t = setInterval(() => setDisconnectedSecs((s) => s + 1), 1000);
      return () => {
        clearInterval(t);
        setDisconnectedSecs(0);
      };
    }
    return undefined;
  }, [connected]);

  // ---- initial load ---------------------------------------------------------------
  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const [fres, pres, artRes] = await Promise.all([
          studentApi.files(),
          studentApi.paper(),
          studentApi.artifacts().catch(() => ({ artifacts: [] })),
        ]);
        if (!alive) return;
        const loadedFolders = new Set(
          (fres.files || []).filter((f) => f.is_directory).map((f) => f.file_path)
        );
        setCustomFolders(loadedFolders);
        const map = {};
        fres.files.filter((f) => !f.is_directory).forEach((f) => {
          map[f.file_path] = f.file_content || '';
          boilerplatesRef.current[f.file_path] = f.file_content || '';
        });
        let restoredDirty = {};
        const roSet = new Set(fres.read_only || []);
        try {
          const backup = JSON.parse(draftStore.get(backupKey) || '{}');
          Object.entries(backup).forEach(([p, c]) => {
            if ((p in map) && !roSet.has(p) && !isBinary(p) && !isVirtualWorkspacePath(p) && map[p] !== c) {
              map[p] = c;
              restoredDirty[p] = true;
            }
          });
        } catch { restoredDirty = {}; }
        const filePaths = new Set(Object.keys(map));
        const artifacts = (artRes?.artifacts || []).filter((a) => a.type === 'image' || isImage(a.path));
        const artifactMap = new Map();
        artifacts.forEach((a) => {
          filePaths.add(a.path);
          knownPlotsRef.current.add(a.path);
          artifactMap.set(a.path, a);
        });
        const list = Array.from(filePaths).sort().map((p) => {
          const art = artifactMap.get(p);
          return art ? { file_path: p, size: art.size, updated_at: art.updated_at } : { file_path: p };
        });
        const vLetter = (String(pres?.set_code || state.assigned_set || 'SET_A').split('_').pop() || 'A').toUpperCase();
        const vPath = pres
          ? (pres.workspace_paper_file || (pres.has_pdf ? `Question_Paper_Set_${vLetter}.pdf` : `Question_Paper_Set_${vLetter}.txt`))
          : null;
        let finalList = list;
        let finalReadOnly = fres.read_only || [];
        if (vPath) {
          if (!filePaths.has(vPath)) {
            finalList = [...list, { file_path: vPath, isVirtualQuestionPaper: true }].sort((a, b) => a.file_path.localeCompare(b.file_path));
          }
          if (!pres.has_pdf && map[vPath] === undefined) {
            const qBody = pres.questions?.length > 1
              ? pres.questions.map((q, qi) => `Question ${qi + 1}\n${q.description || ''}`).join('\n\n---\n\n')
              : (pres.description || 'Complete the tasks in the provided files.');
            map[vPath] = `Question Paper Set ${vLetter}\n${'='.repeat(26)}\n\n${qBody}\n`;
          }
          finalReadOnly = Array.from(new Set([...finalReadOnly, vPath]));
        }
        setFiles(finalList);
        setContents(map);
        setDirty(restoredDirty);
        setReadOnly(finalReadOnly);
        setPaper(pres);
        const first = finalList.find((f) => f.file_path !== vPath && /^index\.html?$/i.test(f.file_path.split('/').pop() || ''))
          || finalList.find((f) => f.file_path !== vPath && isPreviewable(f.file_path))
          || finalList.find((f) => f.file_path !== vPath && runLang(f.file_path))
          || finalList.find((f) => f.file_path !== vPath)
          || finalList[0];
        if (first) { setActiveFile(first.file_path); setTabs([first.file_path]); }
        if (Object.keys(restoredDirty).length) toast('Restored unsaved changes from this browser.', 'info');
      } catch (e) {
        toast(`Could not load workspace: ${e.message}`, 'error');
      }
    })();
    return () => { alive = false; };
  }, [roll]); // eslint-disable-line react-hooks/exhaustive-deps

  const [prevPausedState, setPrevPausedState] = useState(state.is_paused);
  if (prevPausedState !== state.is_paused) {
    setPrevPausedState(state.is_paused);
    if ((state.is_paused && assistant === 'PAUSE') || (!state.is_paused && assistant === 'RESUME')) {
      setAssistant(null);
    }
  }

  // ---- autosave -----------------------------------------------------------------------
  const saveAll = useCallback(async ({ all = false } = {}) => {
    if (workspaceMutationLockRef.current) return false;
    while (savePromiseRef.current) {
      const pending = savePromiseRef.current;
      try {
        await pending;
      } catch {
        /* ignore previous save errors so current save can proceed */
      }
      if (savePromiseRef.current === pending) {
        savePromiseRef.current = null;
      }
    }

    const dirtyPaths = Object.keys(dirtyRef.current).filter((p) => dirtyRef.current[p]);
    const rawPaths = all ? Object.keys(contentsRef.current) : dirtyPaths;
    const isNonEditable = (p) => isVirtualWorkspacePath(p) || customFolders.has(p) || readOnly.includes(p) || isBinary(p);
    const staleVirtual = dirtyPaths.filter(isNonEditable);
    const paths = rawPaths.filter((p) => !isNonEditable(p));
    if (!paths.length && !staleVirtual.length) return true;

    const runSave = async () => {
      if (saveRetryTimerRef.current) {
        clearTimeout(saveRetryTimerRef.current);
        saveRetryTimerRef.current = null;
      }
      setSaveStatus('saving');
      const payload = paths.filter((p) => !readOnly.includes(p) && !isBinary(p)).map((p) => ({ file_path: p, file_content: contentsRef.current[p] ?? '' }));
      const ks = keystrokesRef.current;
      const savedMap = new Map();
      let lastPerFileErr = null;
      try {
        if (payload.length) {
          try {
            await studentApi.save(payload, ks);
            keystrokesRef.current = Math.max(0, keystrokesRef.current - ks);
            payload.forEach((item) => savedMap.set(item.file_path, item.file_content));
          } catch (batchErr) {
            // If ONE bad/colliding file rejected the batch (400/403/409/413), isolate and save every valid file individually
            if (payload.length > 1 && batchErr?.status && [400, 403, 409, 413].includes(batchErr.status)) {
              let ksSent = false;
              let aborted = false;
              for (const item of payload) {
                if (aborted) break;
                const oneKs = !ksSent ? ks : 0;
                try {
                  await studentApi.save([item], oneKs);
                  if (!ksSent && oneKs > 0) {
                    ksSent = true;
                    keystrokesRef.current = Math.max(0, keystrokesRef.current - oneKs);
                  }
                  savedMap.set(item.file_path, item.file_content);
                } catch (oneErr) {
                  lastPerFileErr = oneErr;
                  if (oneErr?.status === 401) aborted = true;
                }
              }
              if (savedMap.size === 0) throw (lastPerFileErr || batchErr);
            } else {
              throw batchErr;
            }
          }
        }
        const nextDirty = { ...dirtyRef.current };
        staleVirtual.forEach((vp) => { delete nextDirty[vp]; });
        savedMap.forEach((savedContent, p) => {
          if (nextDirty[p] && contentsRef.current[p] === savedContent) {
            delete nextDirty[p];
          }
        });
        const remainingDirty = Object.keys(nextDirty).filter((k) => nextDirty[k]);
        const stillDirty = remainingDirty.length > 0;
        if (!stillDirty) {
          draftStore.remove(backupKey);
        } else {
          try {
            draftStore.set(backupKey, JSON.stringify(Object.fromEntries(remainingDirty.map((k) => [k, contentsRef.current[k]]))));
          } catch { /* ignore */ }
        }
        dirtyRef.current = nextDirty;
        setDirty(nextDirty);
        setSaveStatus(lastPerFileErr ? 'error' : (stillDirty ? 'dirty' : 'saved'));
        setLastSaved(new Date());
        if (lastPerFileErr) {
          if (!lastPerFileErr.status || lastPerFileErr.status === 0 || lastPerFileErr.status === 503 || lastPerFileErr.status === 429) {
            saveRetryTimerRef.current = setTimeout(() => {
              saveRetryTimerRef.current = null;
              if (Object.values(dirtyRef.current).some(Boolean)) saveAllRef.current?.().catch(() => {});
            }, 1500);
          } else {
            toast(`Some file(s) could not be saved: ${lastPerFileErr.message}`, 'error');
          }
        }
        return !lastPerFileErr;
      } catch (e) {
        try {
          const dNow = Object.keys(dirtyRef.current).filter((k) => dirtyRef.current[k]);
          if (dNow.length) {
            draftStore.set(backupKey, JSON.stringify(Object.fromEntries(dNow.map((k) => [k, contentsRef.current[k]]))));
          }
        } catch { /* ignore */ }
        setSaveStatus('error');
        if (!e.status || e.status === 0 || e.status === 503 || e.status === 429) {
          saveRetryTimerRef.current = setTimeout(() => {
            saveRetryTimerRef.current = null;
            if (Object.values(dirtyRef.current).some(Boolean)) saveAllRef.current?.().catch(() => {});
          }, 1500);
        } else {
          toast(`Save failed: ${e.message}`, 'error');
        }
        throw e;
      } finally {
        savePromiseRef.current = null;
      }
    };

    savePromiseRef.current = runSave();
    return savePromiseRef.current;
  }, [backupKey, customFolders, readOnly, toast]);

  useEffect(() => {
    saveAllRef.current = saveAll;
  }, [saveAll]);

  useEffect(() => {
    const t = setInterval(() => {
      if (workable && Object.values(dirtyRef.current).some(Boolean)) saveAll().catch(() => {});
    }, 4000);
    return () => clearInterval(t);
  }, [workable, saveAll]);

  // final flush + fallback state poll when time runs out (server grace window)
  useEffect(() => {
    if (!timeOver || state.status !== 'ACTIVE') return undefined;
    saveAll({ all: true }).catch(() => {});
    const t = setInterval(() => {
      studentApi.state().then((st) => {
        const fresh = st?.state || st;
        if (fresh?.status && fresh.status !== 'ACTIVE') {
          setState(fresh.timing ? { ...fresh, timing: { ...fresh.timing, localAnchor: Date.now() } } : fresh);
          if (fresh.status === 'SUBMITTED') onSubmitted?.(st?.submission || { mode: 'TIMEOUT' });
        }
      }).catch(() => {});
    }, 3500);
    return () => clearInterval(t);
  }, [timeOver, state.status]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const handleSave = async () => {
      if (!workable) return;
      try {
        let ok = await saveAll();
        if (ok === false) {
          await new Promise((r) => setTimeout(r, 250));
          ok = await saveAll();
        }
        if (ok) toast('All changes saved (Ctrl+S)', 'success', 2000);
      } catch { /* saveAll handles error feedback */ }
    };
    window.addEventListener('uai-save-code', handleSave);
    return () => {
      window.removeEventListener('uai-save-code', handleSave);
      if (saveRetryTimerRef.current) {
        clearTimeout(saveRetryTimerRef.current);
        saveRetryTimerRef.current = null;
      }
    };
  }, [workable, saveAll, toast]);

  // Full-app zoom (Ctrl+/Ctrl- on Windows, Cmd+/Cmd- on macOS) & global Mod+Enter Run
  useEffect(() => {
    const uninstallZoom = installAppZoomHandler();
    const onModEnter = (e) => {
      const mac = isMac();
      const hasMod = mac ? (e.metaKey && !e.ctrlKey) : (e.ctrlKey && !e.metaKey);
      if (hasMod && !e.altKey && e.key === 'Enter' && !e.target?.closest?.('.monaco-editor, .term')) {
        e.preventDefault();
        e.stopPropagation();
        termRef.current?.run?.();
      }
    };
    window.addEventListener('keydown', onModEnter, true);
    return () => {
      uninstallZoom();
      window.removeEventListener('keydown', onModEnter, true);
    };
  }, []);

  // Load Question Paper PDF Blob URL once when paper.has_pdf is true
  const prevPaperPdfUrlRef = useRef('');
  useEffect(() => {
    if (!paper?.has_pdf) return undefined;
    let revoked = false;
    const ac = new AbortController();
    studentApi.fetchPaperPdfBlobUrl(paper.set_code || '', ac.signal)
      .then((u) => {
        if (revoked) {
          window.URL.revokeObjectURL(u);
          return;
        }
        if (prevPaperPdfUrlRef.current && prevPaperPdfUrlRef.current !== u) {
          window.URL.revokeObjectURL(prevPaperPdfUrlRef.current);
        }
        prevPaperPdfUrlRef.current = u;
        setPaperPdfError('');
        setPaperPdfBlobUrl(u);
      })
      .catch((err) => {
        if (!revoked && err?.name !== 'AbortError') {
          setPaperPdfError(err?.message || 'Unable to load question paper PDF.');
        }
      });
    return () => {
      revoked = true;
      ac.abort();
    };
  }, [paper?.has_pdf, paper?.set_code]);
  useEffect(() => () => {
    if (prevPaperPdfUrlRef.current) {
      window.URL.revokeObjectURL(prevPaperPdfUrlRef.current);
      prevPaperPdfUrlRef.current = '';
    }
  }, []);

  const effectivePaperPdfBlobUrl = paper?.has_pdf ? paperPdfBlobUrl : '';
  const effectivePaperPdfError = paper?.has_pdf ? paperPdfError : '';

  // local backup of unsaved edits (debounced by 500ms so keystrokes stay 60fps)
  useEffect(() => {
    const d = Object.keys(dirty).filter((p) => dirty[p]);
    if (!d.length) return undefined;
    const timer = setTimeout(() => {
      try {
        draftStore.set(backupKey, JSON.stringify(Object.fromEntries(d.map((p) => [p, contents[p]]))));
      } catch { /* ignore */ }
    }, 500);
    return () => clearTimeout(timer);
  }, [contents, dirty, backupKey]);

  // ---- proctoring -------------------------------------------------------------------
  useProctoring({
    enabled: state.status === 'ACTIVE' && !state.is_locked && !state.is_paused,
    onFullscreenChange: setIsFullscreen,
    onServerResult: (r) => {
      if (!r || r.throttled) return;
      if (r.is_locked) {
        if (typeof window !== 'undefined' && window.__uaiAgentOnline) {
          voiceAnnouncer.noteExternalSpeech(7500);
        } else {
          voiceAnnouncer.announceQuarantineLock();
        }
      }
      setState((s) => ({
        ...s,
        violation_points: r.violation_points !== undefined ? r.violation_points : s.violation_points,
        total_violations: r.total_violations !== undefined ? r.total_violations : s.total_violations,
        max_violations: r.max_violations !== undefined ? r.max_violations : s.max_violations,
        is_locked: r.is_locked !== undefined ? r.is_locked : s.is_locked,
        ...(r.is_locked ? { lock_reason: r.lock_reason || s.lock_reason || '' } : {}),
      }));
    },
  });

  // ---- editor wiring ----------------------------------------------------------------
  const beforeMount = (monaco) => {
    registerObsidianDarkTheme(monaco);
    setBuiltinWorkersCompletionEnabled(monaco, !!allowCodeCompletionRef.current);
    registerPylanceIntelliSense(monaco, () => allowCodeCompletionRef.current);
  };
  const onMount = (editor, monaco) => {
    disposeEditorListeners();
    editorRef.current = editor;
    monacoRef.current = monaco;
    errorLensDispRef.current = setupErrorLens(editor, monaco);
    autoCloseDispRef.current = setupAutoCloseTag(editor, monaco, setInternalEdit);
    allowCompletionCtxRef.current = editor.createContextKey('allowCodeCompletion', !!allowCodeCompletionRef.current);
    const K = monaco.KeyMod.CtrlCmd;
    const selText = () => {
      const model = editor.getModel();
      const sel = editor.getSelection();
      if (!model || !sel) return '';
      if (sel.isEmpty()) return `${model.getLineContent(sel.startLineNumber)}\n`;
      return model.getValueInRange(sel);
    };
    editor.addCommand(K | monaco.KeyCode.KeyC, () => {
      const text = selText();
      clipRef.current = text;
      if (typeof window !== 'undefined') window.__uai_internal_clip = text;
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).catch(() => {});
        }
      } catch { /* ignore */ }
    });
    editor.addCommand(K | monaco.KeyCode.KeyX, () => {
      if (editor.getOption(monaco.editor.EditorOption.readOnly)) return;
      const text = selText();
      clipRef.current = text;
      if (typeof window !== 'undefined') window.__uai_internal_clip = text;
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).catch(() => {});
        }
      } catch { /* ignore */ }
      const sel = editor.getSelection();
      if (!sel) return;
      const range = sel.isEmpty() ? new monaco.Range(sel.startLineNumber, 1, sel.startLineNumber + 1, 1) : sel;
      editor.executeEdits('uai-cut', [{ range, text: '' }]);
    });
    editor.addCommand(K | monaco.KeyCode.KeyV, () => {
      studentApi.telemetry('PASTE_BLOCKED', { detail: 'Blocked Ctrl+V / Cmd+V paste inside code editor' }).catch(() => {});
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new CustomEvent('uai:proctor-notice', { detail: { text: 'Pasting (Ctrl+V / Win+V) is disabled during the exam.', kind: 'warn' } }));
      }
    });
    editor.addCommand(K | monaco.KeyCode.KeyS, () => { saveAllRef.current?.().catch(() => {}); });
    editor.addCommand(K | monaco.KeyCode.Enter, () => termRef.current && termRef.current.run());
    editor.addCommand(monaco.KeyMod.Shift | monaco.KeyMod.Alt | monaco.KeyCode.KeyF, () => formatCode());
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.Space, () => {}, '!allowCodeCompletion');
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyMod.Shift | monaco.KeyCode.Space, () => {}, '!allowCodeCompletion');
    keyDownDispRef.current = editor.onKeyDown((e) => {
      if (
        allowCodeCompletionRef.current &&
        (e.keyCode === monaco.KeyCode.Tab || e.keyCode === monaco.KeyCode.Enter)
      ) {
        const domNode = editor.getDomNode?.();
        if (domNode?.querySelector('.suggest-widget.visible')) {
          suggestAcceptUntilRef.current = Date.now() + 250;
        }
      }
    });
    mouseDownDispRef.current = editor.onMouseDown(() => {
      if (allowCodeCompletionRef.current) {
        const domNode = editor.getDomNode?.();
        if (domNode?.querySelector('.suggest-widget.visible')) {
          suggestAcceptUntilRef.current = Date.now() + 350;
        }
      }
    });
    contentChangeDispRef.current = editor.onDidChangeModelContent((e) => {
      if (e.isFlush) return;
      const model = editor.getModel();
      const modelPath = (model?.uri?.path || '').replace(/^\/+/, '');
      const curActive = activeFileRef.current;
      if (
        editor.getOption(monaco.editor.EditorOption.readOnly) ||
        isVirtualWorkspacePath(modelPath) ||
        isVirtualWorkspacePath(curActive) ||
        curActive === virtualPaperPathRef.current ||
        isBinary(curActive) ||
        customFoldersRef.current.has(curActive) ||
        (modelPath && curActive && modelPath !== curActive)
      ) {
        return;
      }
      let typed = 0;
      for (const ch of e.changes) {
        const len = ch.text.length;
        if (len <= 2) typed += 1;
      }
      keystrokesRef.current += typed;
    });
    editorDisposeDispRef.current = editor.onDidDispose(() => {
      disposeEditorListeners();
    });
  };

  const handleChange = useCallback((value, ev) => {
    if (ev?.isFlush) return;
    const curActive = activeFileRef.current;
    const modelPath = (editorRef.current?.getModel()?.uri?.path || '').replace(/^\/+/, '');
    if (
      !curActive ||
      curActive === virtualPaperPathRef.current ||
      isVirtualWorkspacePath(curActive) ||
      isBinary(curActive) ||
      customFoldersRef.current.has(curActive) ||
      readOnlyRef.current.includes(curActive) ||
      (modelPath && modelPath !== curActive)
    ) {
      return;
    }
    const nextVal = value ?? '';
    contentsRef.current = { ...contentsRef.current, [curActive]: nextVal };
    dirtyRef.current = { ...dirtyRef.current, [curActive]: true };
    setContents((c) => ({ ...c, [curActive]: nextVal }));
    setDirty((d) => ({ ...d, [curActive]: true }));
    setSaveStatus('dirty');
  }, []);

  const setDiagnostics = useCallback((diags, file) => {
    const monaco = monacoRef.current;
    if (!monaco) return;
    monaco.editor.getModels().forEach((m) => {
      const p = m?.uri?.path?.replace(/^\//, '');
      if (p && (p === file || p.endsWith(`/${file}`))) {
        monaco.editor.setModelMarkers(m, 'uai', (diags || []).map((d) => ({
          startLineNumber: d.line, startColumn: d.column || 1, endLineNumber: d.line, endColumn: 1000,
          message: d.message, severity: d.severity === 'warning' ? monaco.MarkerSeverity.Warning : monaco.MarkerSeverity.Error,
        })));
      }
    });
  }, []);

  // ---- file operations -------------------------------------------------------------------
  const allowed = useMemo(() => state.slot?.allowed_languages || [], [state.slot?.allowed_languages]);
  const openFile = (p) => {
    activeFileRef.current = p;
    setActiveFile(p);
    setTabs((t) => (t.includes(p) ? t : [...t, p]));
  };
  const closeTab = (p, e) => {
    if (e && e.stopPropagation) e.stopPropagation();
    const nextTabs = tabs.filter((x) => x !== p);
    setTabs(nextTabs);
    if (activeFile === p) {
      const nextActive = nextTabs[nextTabs.length - 1] || null;
      activeFileRef.current = nextActive;
      setActiveFile(nextActive);
    }
  };
  const lastCodeTabRef = useRef(null);
  useEffect(() => {
    if (activeFile && activeFile !== PREVIEW_TAB) {
      lastCodeTabRef.current = activeFile;
      if (!isBinary(activeFile)) {
        const raf = requestAnimationFrame(() => {
          try {
            editorRef.current?.layout?.();
          } catch { /* ignore */ }
        });
        return () => cancelAnimationFrame(raf);
      }
    }
    return undefined;
  }, [activeFile]);
  const openPreview = useCallback((p) => {
    const target = p || (isPreviewable(activeFile) ? activeFile : (files.find((f) => isPreviewable(f.file_path))?.file_path || 'index.html'));
    setPreviewSourceFile(target);
    setTabs((t) => (t.includes(PREVIEW_TAB) ? t : [...t, PREVIEW_TAB]));
    activeFileRef.current = PREVIEW_TAB;
    setActiveFile(PREVIEW_TAB);
  }, [activeFile, files]);
  const togglePreview = useCallback(() => {
    if (activeFile === PREVIEW_TAB) {
      const lastCodeTab =
        (lastCodeTabRef.current && tabs.includes(lastCodeTabRef.current) ? lastCodeTabRef.current : null)
        || tabs.find((t) => t !== PREVIEW_TAB)
        || (contents[previewSourceFile] !== undefined ? previewSourceFile : null);
      activeFileRef.current = lastCodeTab;
      setActiveFile(lastCodeTab);
    } else {
      const fallbackHtml = (files.some((f) => f.file_path === previewSourceFile) && isPreviewable(previewSourceFile))
        ? previewSourceFile
        : (files.find((f) => isPreviewable(f.file_path))?.file_path || 'index.html');
      openPreview(isPreviewable(activeFile) ? activeFile : fallbackHtml);
    }
  }, [activeFile, contents, files, openPreview, previewSourceFile, tabs]);
  const allFolderPaths = useMemo(() => {
    const set = new Set(customFolders);
    files.forEach((f) => {
      const parts = f.file_path.split('/');
      if (parts.length > 1) {
        let cur = '';
        for (let i = 0; i < parts.length - 1; i++) {
          cur = cur ? `${cur}/${parts[i]}` : parts[i];
          set.add(cur);
        }
      }
    });
    return set;
  }, [files, customFolders]);
  const allFolderPathsRef = useRef(allFolderPaths);
  useEffect(() => {
    allFolderPathsRef.current = allFolderPaths;
  }, [allFolderPaths]);

  const validName = (name, ignoreFrom = null) => {
    const n = (name || '').trim().replace(/\\/g, '/');
    if (!n || n.length > 200 || n.startsWith('/') || n.includes('..') || n.split('/').some((s) => s.startsWith('.') || !s)) return 'Invalid file name.';
    if (!/^[\w\-./ ]+$/.test(n)) return 'Use letters, digits, - _ . / only.';
    const parts = n.split('/');
    if (parts.length > 6) return 'Folder nesting depth cannot exceed 6 levels.';
    if (parts.some((seg) => /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$/i.test(seg.trim()))) {
      return 'Reserved system file or folder name is not allowed.';
    }
    const base = parts[parts.length - 1] || '';
    const dotIdx = base.lastIndexOf('.');
    const upperBase = base.toUpperCase();
    const hasExt = dotIdx > 0 && dotIdx < base.length - 1;
    if (!hasExt && upperBase !== 'MAKEFILE' && upperBase !== 'README') {
      return 'Add a file extension (e.g. .py, .cpp, .sql, .html).';
    }
    const fext = hasExt ? base.slice(dotIdx + 1).toLowerCase() : '';
    if (fext && !ALLOWED_FILE_EXTS.has(fext)) {
      return `File type .${fext} is not permitted in this examination.`;
    }
    const lang = (fext === 'jsx' || fext === 'tsx')
      ? 'react'
      : (fext === 'html' || fext === 'htm')
        ? 'html'
        : (fext === 'css')
          ? 'css'
          : runLang(n);
    if (lang && allowed.length && !allowed.includes(lang)) return `${lang} is not permitted in this exam.`;
    const nLow = n.toLowerCase();
    if (
      files.some((f) => f.file_path !== ignoreFrom && f.file_path.toLowerCase() === nLow) ||
      Object.keys(contentsRef.current).some((k) => k !== ignoreFrom && k.toLowerCase() === nLow) ||
      Array.from(allFolderPathsRef.current).some((fp) => fp.toLowerCase() === nLow)
    ) {
      return 'A file or folder with that name already exists.';
    }
    let prefix = '';
    for (let i = 0; i < parts.length - 1; i++) {
      prefix = prefix ? `${prefix}/${parts[i]}` : parts[i];
      const pLow = prefix.toLowerCase();
      if (files.some((f) => f.file_path !== ignoreFrom && f.file_path.toLowerCase() === pLow)) {
        return `Parent path "${prefix}" collides with an existing file.`;
      }
    }
    return null;
  };
  const createFile = async () => {
    const err = validName(newName);
    if (err) { toast(err, 'error'); return; }
    const p = newName.trim().replace(/\\/g, '/');
    contentsRef.current = { ...contentsRef.current, [p]: '' };
    dirtyRef.current = { ...dirtyRef.current, [p]: true };
    setContents((c) => ({ ...c, [p]: '' }));
    setFiles((f) => [...f, { file_path: p }].sort((a, b) => a.file_path.localeCompare(b.file_path)));
    setDirty((d) => ({ ...d, [p]: true }));
    setNewName(null);
    openFile(p);
    try {
      while (savePromiseRef.current) {
        try { await savePromiseRef.current; } catch { /* ignore */ }
      }
      const runCreateSave = async () => {
        const latestBody = contentsRef.current[p] ?? '';
        await studentApi.save([{ file_path: p, file_content: latestBody }]);
        if (contentsRef.current[p] === latestBody) {
          const nextDirtyRef = { ...dirtyRef.current };
          delete nextDirtyRef[p];
          dirtyRef.current = nextDirtyRef;
          setDirty((d) => {
            if (contentsRef.current[p] !== latestBody) return d;
            const n = { ...d };
            delete n[p];
            return n;
          });
        }
      };
      const pending = runCreateSave();
      savePromiseRef.current = pending;
      try {
        await pending;
      } finally {
        if (savePromiseRef.current === pending) savePromiseRef.current = null;
      }
    } catch (e) {
      const isTransient = !e?.status || e.status === 0 || e.status === 429 || e.status >= 500;
      if (isTransient) {
        try {
          const dNow = Object.keys(dirtyRef.current).filter((k) => dirtyRef.current[k]);
          if (dNow.length) {
            draftStore.set(backupKey, JSON.stringify(Object.fromEntries(dNow.map((k) => [k, contentsRef.current[k]]))));
          }
        } catch { /* ignore */ }
        if (!saveRetryTimerRef.current) {
          saveRetryTimerRef.current = setTimeout(() => {
            saveRetryTimerRef.current = null;
            if (Object.values(dirtyRef.current).some(Boolean)) saveAllRef.current?.().catch(() => {});
          }, 1500);
        }
        toast(e?.message || 'Saved locally; retrying server sync...', 'warning');
      } else {
        if ((contentsRef.current[p] || '') === '') {
          const nextContentsRef = { ...contentsRef.current };
          delete nextContentsRef[p];
          contentsRef.current = nextContentsRef;
          const nextDirtyRef = { ...dirtyRef.current };
          delete nextDirtyRef[p];
          dirtyRef.current = nextDirtyRef;
          setFiles((f) => f.filter((x) => x.file_path !== p));
          setContents((c) => { const n = { ...c }; delete n[p]; return n; });
          setDirty((d) => { const n = { ...d }; delete n[p]; return n; });
          setTabs((t) => t.filter((x) => x !== p));
          if (activeFileRef.current === p) {
            const nxt = tabs.filter((x) => x !== p).slice(-1)[0] || null;
            activeFileRef.current = nxt;
            setActiveFile(nxt);
          }
        }
        toast(e.message, 'error');
      }
    }
  };
  const deleteFile = async (p) => {
    if (readOnly.includes(p)) { toast('Question-paper files cannot be deleted.', 'error'); return; }
    if (state.slot?.allow_file_create === false) { toast('Deleting workspace files is disabled by exam policy.', 'error'); return; }
    workspaceMutationLockRef.current = true;
    try {
      while (savePromiseRef.current) {
        try { await savePromiseRef.current; } catch { /* ignore stale save before delete */ }
      }
      await studentApi.remove(p);
      const monaco = monacoRef.current;
      if (monaco) {
        const oldModel = monaco.editor.getModels().find((m) => {
          const path = m?.uri?.path;
          return path && (path.replace(/^\//, '') === p || path.endsWith(`/${p}`));
        });
        if (oldModel) oldModel.dispose();
      }
      const nextContentsRef = { ...contentsRef.current };
      delete nextContentsRef[p];
      contentsRef.current = nextContentsRef;
      const nextDirtyRef = { ...dirtyRef.current };
      delete nextDirtyRef[p];
      dirtyRef.current = nextDirtyRef;
      if (lastCodeTabRef.current === p) lastCodeTabRef.current = null;
      setFiles((f) => f.filter((x) => x.file_path !== p));
      setContents((c) => { const n = { ...c }; delete n[p]; return n; });
      setDirty((d) => { const n = { ...d }; delete n[p]; return n; });
      setTabs((t) => {
        const n = t.filter((x) => x !== p);
        if (activeFileRef.current === p) {
          const nxt = n[n.length - 1] || null;
          activeFileRef.current = nxt;
          setActiveFile(nxt);
        }
        return n;
      });
      try {
        const backup = JSON.parse(draftStore.get(backupKey) || '{}');
        if (backup[p] !== undefined) {
          delete backup[p];
          draftStore.set(backupKey, JSON.stringify(backup));
        }
      } catch { /* ignore */ }
      toast(`Deleted ${p}`, 'info');
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      workspaceMutationLockRef.current = false;
    }
  };
  const renameFile = async () => {
    if (state.slot?.allow_file_create === false) {
      setRenaming(null);
      toast('Renaming workspace files is disabled by exam policy.', 'error');
      return;
    }
    const { from, to, isDir } = renaming || {};
    if (!from) return;
    if (isDir) {
      await renameFolder();
      return;
    }
    const cleanTo = (to || '').trim().replace(/\\/g, '/');
    const err = cleanTo === from ? null : validName(cleanTo, from);
    if (err) { toast(err, 'error'); return; }
    if (cleanTo === from) { setRenaming(null); return; }
    workspaceMutationLockRef.current = true;
    try {
      while (savePromiseRef.current) {
        try { await savePromiseRef.current; } catch { /* ignore stale save before rename */ }
      }
      if (dirtyRef.current[from] && contentsRef.current[from] !== undefined) {
        try {
          await studentApi.save([{ file_path: from, file_content: contentsRef.current[from] ?? '' }]);
        } catch {
          /* continue rename even if pre-flush failed cleanly */
        }
      }
      await studentApi.rename(from, cleanTo);
      const monaco = monacoRef.current;
      if (monaco) {
        const oldModel = monaco.editor.getModels().find((m) => {
          const path = m?.uri?.path;
          return path && (path.replace(/^\//, '') === from || path.endsWith(`/${from}`));
        });
        if (oldModel) oldModel.dispose();
      }
      if (boilerplatesRef.current[from] !== undefined) {
        boilerplatesRef.current[cleanTo] = boilerplatesRef.current[from];
        delete boilerplatesRef.current[from];
      }
      try {
        const backup = JSON.parse(draftStore.get(backupKey) || '{}');
        if (backup[from] !== undefined) {
          backup[cleanTo] = backup[from];
          delete backup[from];
          draftStore.set(backupKey, JSON.stringify(backup));
        }
      } catch { /* ignore */ }
      const movedContent = contentsRef.current[from] ?? '';
      const nextContentsRef = { ...contentsRef.current, [cleanTo]: movedContent };
      delete nextContentsRef[from];
      contentsRef.current = nextContentsRef;
      const nextDirtyRef = { ...dirtyRef.current };
      if (nextDirtyRef[from]) {
        nextDirtyRef[cleanTo] = true;
        delete nextDirtyRef[from];
      }
      dirtyRef.current = nextDirtyRef;
      if (previewSourceFile === from) setPreviewSourceFile(cleanTo);
      if (lastCodeTabRef.current === from) lastCodeTabRef.current = cleanTo;
      setContents((c) => { const n = { ...c, [cleanTo]: movedContent }; delete n[from]; return n; });
      setDirty((d) => { const n = { ...d }; if (n[from]) { n[cleanTo] = true; delete n[from]; } return n; });
      setFiles((f) => f.map((x) => (x.file_path === from ? { file_path: cleanTo } : x)).sort((a, b) => a.file_path.localeCompare(b.file_path)));
      setTabs((t) => t.map((x) => (x === from ? cleanTo : x)));
      if (activeFileRef.current === from) {
        activeFileRef.current = cleanTo;
        setActiveFile(cleanTo);
      }
      setRenaming(null);
    } catch (e) { toast(e.message, 'error'); } finally {
      workspaceMutationLockRef.current = false;
    }
  };

  const validFolderName = (name, ignoreFrom = null) => {
    const n = (name || '').trim().replace(/\\/g, '/').replace(/\/+$/, '');
    if (!n || n.length > 200 || n.startsWith('/') || n.includes('..') || n.split('/').some((s) => s.startsWith('.') || !s)) return 'Invalid folder name.';
    if (!/^[\w\-/ ]+$/.test(n)) return 'Use letters, digits, - _ / spaces only in folder names.';
    const parts = n.split('/');
    if (parts.length > 6) return 'Folder nesting depth cannot exceed 6 levels.';
    if (parts.some((seg) => /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$/i.test(seg.trim()))) {
      return 'Reserved system folder name is not allowed.';
    }
    const nLow = n.toLowerCase();
    const ignoreLow = ignoreFrom ? ignoreFrom.toLowerCase() : null;
    if (files.some((f) => f.file_path.toLowerCase() === nLow)) {
      return 'A file with that name already exists.';
    }
    let prefix = '';
    for (let i = 0; i < parts.length - 1; i++) {
      prefix = prefix ? `${prefix}/${parts[i]}` : parts[i];
      const pLow = prefix.toLowerCase();
      if (files.some((f) => f.file_path.toLowerCase() === pLow)) {
        return `Parent path "${prefix}" collides with an existing file.`;
      }
    }
    if (Array.from(allFolderPathsRef.current).some((fp) => fp !== ignoreFrom && (!ignoreLow || !fp.toLowerCase().startsWith(`${ignoreLow}/`)) && fp.toLowerCase() === nLow)) {
      return 'A folder with that name already exists.';
    }
    return null;
  };

  const createFolder = async (folderPath) => {
    if (state.slot?.allow_file_create === false) {
      setNewFolderName(null);
      toast('Creating folders is disabled by exam policy.', 'error');
      return;
    }
    const target = (folderPath || newFolderName || '').trim().replace(/\\/g, '/').replace(/\/+$/, '');
    const err = validFolderName(target);
    if (err) { toast(err, 'error'); return; }
    const nextFolders = new Set([...customFoldersRef.current, target]);
    customFoldersRef.current = nextFolders;
    setCustomFolders(nextFolders);
    setNewFolderName(null);
    try {
      await studentApi.save([{ file_path: target, file_content: '', is_directory: true }]);
      toast(`Folder "${target}" created`, 'success');
    } catch (e) {
      const rollback = new Set(customFoldersRef.current);
      rollback.delete(target);
      customFoldersRef.current = rollback;
      setCustomFolders(rollback);
      toast(e.message, 'error');
    }
  };

  const renameFolder = async () => {
    const { from, to } = renaming || {};
    if (!from) return;
    const cleanTo = (to || '').trim().replace(/\\/g, '/').replace(/\/+$/, '');
    if (cleanTo === from) { setRenaming(null); return; }
    const err = validFolderName(cleanTo, from);
    if (err) { toast(err, 'error'); return; }
    if (cleanTo.startsWith(`${from}/`)) {
      toast('Cannot move a folder inside itself.', 'error');
      return;
    }
    const prefix = `${from}/`;
    const newPrefix = `${cleanTo}/`;
    workspaceMutationLockRef.current = true;
    try {
      while (savePromiseRef.current) {
        try { await savePromiseRef.current; } catch { /* ignore stale save before folder rename */ }
      }
      const dirtyInside = Object.keys(dirtyRef.current).filter((k) => dirtyRef.current[k] && k.startsWith(prefix));
      if (dirtyInside.length) {
        try {
          await studentApi.save(dirtyInside.map((k) => ({ file_path: k, file_content: contentsRef.current[k] ?? '' })));
        } catch {
          /* proceed with rename */
        }
      }
      await studentApi.rename(from, cleanTo);
      const monaco = monacoRef.current;
      if (monaco) {
        monaco.editor.getModels().forEach((m) => {
          const mp = (m?.uri?.path || '').replace(/^\//, '');
          if (mp === from || mp.startsWith(prefix)) m.dispose();
        });
      }
      Object.keys(boilerplatesRef.current).forEach((k) => {
        if (k.startsWith(prefix)) {
          boilerplatesRef.current[newPrefix + k.slice(prefix.length)] = boilerplatesRef.current[k];
          delete boilerplatesRef.current[k];
        }
      });
      try {
        const backup = JSON.parse(draftStore.get(backupKey) || '{}');
        let changed = false;
        Object.keys(backup).forEach((k) => {
          if (k.startsWith(prefix)) {
            backup[newPrefix + k.slice(prefix.length)] = backup[k];
            delete backup[k];
            changed = true;
          }
        });
        if (changed) draftStore.set(backupKey, JSON.stringify(backup));
      } catch { /* ignore */ }
      const nextContents = { ...contentsRef.current };
      Object.keys(contentsRef.current).forEach((k) => {
        if (k.startsWith(prefix)) {
          nextContents[newPrefix + k.slice(prefix.length)] = nextContents[k];
          delete nextContents[k];
        }
      });
      contentsRef.current = nextContents;
      setContents(nextContents);
      const nextDirty = { ...dirtyRef.current };
      Object.keys(dirtyRef.current).forEach((k) => {
        if (k.startsWith(prefix)) {
          nextDirty[newPrefix + k.slice(prefix.length)] = nextDirty[k];
          delete nextDirty[k];
        }
      });
      dirtyRef.current = nextDirty;
      setDirty(nextDirty);
      const nextFolders = new Set();
      customFoldersRef.current.forEach((fp) => {
        if (fp === from) nextFolders.add(cleanTo);
        else if (fp.startsWith(prefix)) nextFolders.add(newPrefix + fp.slice(prefix.length));
        else nextFolders.add(fp);
      });
      customFoldersRef.current = nextFolders;
      setCustomFolders(nextFolders);
      setFiles((prev) => prev.map((f) => (f.file_path.startsWith(prefix) ? { ...f, file_path: newPrefix + f.file_path.slice(prefix.length) } : f)).sort((a, b) => a.file_path.localeCompare(b.file_path)));
      setTabs((prev) => prev.map((t) => (t.startsWith(prefix) ? newPrefix + t.slice(prefix.length) : t)));
      if (previewSourceFile.startsWith(prefix)) setPreviewSourceFile(newPrefix + previewSourceFile.slice(prefix.length));
      if (lastCodeTabRef.current && lastCodeTabRef.current.startsWith(prefix)) {
        lastCodeTabRef.current = newPrefix + lastCodeTabRef.current.slice(prefix.length);
      }
      if (activeFileRef.current && activeFileRef.current.startsWith(prefix)) {
        const nxt = newPrefix + activeFileRef.current.slice(prefix.length);
        activeFileRef.current = nxt;
        setActiveFile(nxt);
      }
      setRenaming(null);
      toast(`Renamed folder to "${cleanTo}"`, 'info');
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      workspaceMutationLockRef.current = false;
    }
  };

  const deleteFolder = async (folderPath) => {
    workspaceMutationLockRef.current = true;
    try {
      while (savePromiseRef.current) {
        try { await savePromiseRef.current; } catch { /* ignore */ }
      }
      await studentApi.remove(folderPath);
      const prefix = folderPath.endsWith('/') ? folderPath : `${folderPath}/`;
      const monaco = monacoRef.current;
      if (monaco) {
        monaco.editor.getModels().forEach((m) => {
          const p = (m?.uri?.path || '').replace(/^\//, '');
          if (p === folderPath || p.startsWith(prefix)) {
            m.dispose();
          }
        });
      }
      const nextContentsRef = { ...contentsRef.current };
      Object.keys(nextContentsRef).forEach((k) => {
        if (k.startsWith(prefix) || k === folderPath) delete nextContentsRef[k];
      });
      contentsRef.current = nextContentsRef;
      const nextDirtyRef = { ...dirtyRef.current };
      Object.keys(nextDirtyRef).forEach((k) => {
        if (k.startsWith(prefix) || k === folderPath) delete nextDirtyRef[k];
      });
      dirtyRef.current = nextDirtyRef;
      if (lastCodeTabRef.current && (lastCodeTabRef.current === folderPath || lastCodeTabRef.current.startsWith(prefix))) {
        lastCodeTabRef.current = null;
      }
      try {
        const backup = JSON.parse(draftStore.get(backupKey) || '{}');
        let changed = false;
        Object.keys(backup).forEach((k) => {
          if (k === folderPath || k.startsWith(prefix)) {
            delete backup[k];
            changed = true;
          }
        });
        if (changed) draftStore.set(backupKey, JSON.stringify(backup));
      } catch { /* ignore */ }
      setFiles((prev) => prev.filter((f) => !f.file_path.startsWith(prefix) && f.file_path !== folderPath));
      setContents((prev) => {
        const next = { ...prev };
        Object.keys(next).forEach((k) => {
          if (k.startsWith(prefix) || k === folderPath) delete next[k];
        });
        return next;
      });
      setDirty((prev) => {
        const next = { ...prev };
        Object.keys(next).forEach((k) => {
          if (k.startsWith(prefix) || k === folderPath) delete next[k];
        });
        return next;
      });
      setTabs((prev) => {
        const remainingTabs = prev.filter((p) => !p.startsWith(prefix) && p !== folderPath);
        if (activeFileRef.current && (activeFileRef.current === folderPath || activeFileRef.current.startsWith(prefix))) {
          const nxt = remainingTabs[remainingTabs.length - 1] || null;
          activeFileRef.current = nxt;
          setActiveFile(nxt);
        }
        return remainingTabs;
      });
      const nextFolders = new Set(customFoldersRef.current);
      nextFolders.delete(folderPath);
      for (const f of nextFolders) {
        if (f.startsWith(prefix)) nextFolders.delete(f);
      }
      customFoldersRef.current = nextFolders;
      setCustomFolders(nextFolders);
      toast(`Folder "${folderPath}" deleted`, 'info');
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      workspaceMutationLockRef.current = false;
    }
  };

  const toggleFolder = (folderPath) => {
    setCollapsedFolders((prev) => {
      const next = new Set(prev);
      if (next.has(folderPath)) next.delete(folderPath);
      else next.add(folderPath);
      return next;
    });
  };

  const fileTree = useMemo(() => {
    const root = { name: '', path: '', isDir: true, children: {}, files: [] };
    allFolderPaths.forEach((fPath) => {
      const parts = fPath.split('/');
      let cur = root;
      let curPath = '';
      parts.forEach((part) => {
        curPath = curPath ? `${curPath}/${part}` : part;
        if (!cur.children[part]) {
          cur.children[part] = { name: part, path: curPath, isDir: true, children: {}, files: [] };
        }
        cur = cur.children[part];
      });
    });

    files.forEach((file) => {
      const parts = file.file_path.split('/');
      if (parts.length === 1) {
        root.files.push(file);
      } else {
        const dirParts = parts.slice(0, -1);
        let cur = root;
        let curPath = '';
        dirParts.forEach((part) => {
          curPath = curPath ? `${curPath}/${part}` : part;
          if (!cur.children[part]) {
            cur.children[part] = { name: part, path: curPath, isDir: true, children: {}, files: [] };
          }
          cur = cur.children[part];
        });
        cur.files.push(file);
      }
    });

    return root;
  }, [files, allFolderPaths]);

  const renderTree = (node, level = 0) => {
    const subfolderKeys = Object.keys(node.children).sort();
    const sortedFiles = [...node.files].sort((a, b) => a.file_path.localeCompare(b.file_path));

    return (
      <React.Fragment key={node.path || 'root'}>
        {subfolderKeys.map((key) => {
          const childNode = node.children[key];
          const isCollapsed = collapsedFolders.has(childNode.path);
          if (renaming?.from === childNode.path && renaming?.isDir) {
            return (
              <div key={childNode.path} className="side-input" style={{ paddingLeft: `${8 + level * 14}px` }}>
                <input
                  autoFocus
                  value={renaming.to}
                  onChange={(e) => setRenaming({ from: childNode.path, to: e.target.value, isDir: true })}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') renameFolder();
                    if (e.key === 'Escape') setRenaming(null);
                  }}
                />
                <button onClick={renameFolder}>OK</button>
              </div>
            );
          }
          return (
            <div key={childNode.path}>
              <div
                className="file-row folder-row"
                style={{ paddingLeft: `${8 + level * 14}px`, userSelect: 'none' }}
                onClick={() => toggleFolder(childNode.path)}
              >
                <span style={{ display: 'inline-flex', alignItems: 'center', flexShrink: 0, marginRight: 4, color: 'var(--muted, #9ca3af)' }}>
                  {isCollapsed ? <ChevronRight size={13} /> : <ChevronDown size={13} />}
                </span>
                {isCollapsed ? <Folder size={14} color="#60a5fa" /> : <FolderOpen size={14} color="#93c5fd" />}
                <span className="mono" style={{ fontWeight: 600, fontSize: '.84rem' }}>
                  {childNode.name}
                </span>
                {workable && state.slot?.allow_file_create !== false && (
                  <span className="file-actions">
                    <button
                      title="New file in this folder"
                      onClick={(e) => {
                        e.stopPropagation();
                        setNewName(`${childNode.path}/`);
                        if (collapsedFolders.has(childNode.path)) toggleFolder(childNode.path);
                      }}
                    >
                      <FilePlus size={12} />
                    </button>
                    <button
                      title="Rename folder"
                      onClick={(e) => {
                        e.stopPropagation();
                        setRenaming({ from: childNode.path, to: childNode.path, isDir: true });
                      }}
                    >
                      <Pencil size={12} />
                    </button>
                    <button
                      title="Delete folder"
                      onClick={(e) => {
                        e.stopPropagation();
                        setConfirmModal({
                          title: 'Delete folder',
                          message: `Delete folder "${childNode.path}" and all files inside it?`,
                          confirmText: 'Delete folder',
                          confirmStyle: 'danger',
                          onConfirm: () => {
                            setConfirmModal(null);
                            deleteFolder(childNode.path);
                          },
                        });
                      }}
                    >
                      <Trash2 size={12} />
                    </button>
                  </span>
                )}
              </div>
              {!isCollapsed && renderTree(childNode, level + 1)}
            </div>
          );
        })}

        {sortedFiles.map((f) => {
          const p = f.file_path;
          const basename = p.split('/').pop();
          if (renaming?.from === p) {
            return (
              <div key={p} className="side-input" style={{ paddingLeft: `${8 + level * 14}px` }}>
                <input
                  autoFocus
                  value={renaming.to}
                  onChange={(e) => setRenaming({ from: p, to: e.target.value })}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') renameFile();
                    if (e.key === 'Escape') setRenaming(null);
                  }}
                />
                <button onClick={renameFile}>OK</button>
              </div>
            );
          }
          return (
            <div
              key={p}
              className={`file-row ${activeFile === p ? 'on' : ''}`}
              style={{ paddingLeft: `${8 + (level > 0 ? (level * 14 + 18) : 4)}px` }}
              onClick={() => openFile(p)}
            >
              {readOnly.includes(p) ? <Lock size={13} /> : isPdf(p) ? <FileText size={14} color="#ef4444" /> : isDoc(p) ? <FileText size={14} color="#3b82f6" /> : isImage(p) ? <ImageIcon size={14} color="#38bdf8" /> : <FileCode size={14} />}
              <span className="mono" title={p}>{basename}</span>
              {dirty[p] && <i className="dirty-dot" />}
              {!readOnly.includes(p) && workable && state.slot?.allow_file_create !== false && (p in contents) && (
                <span className="file-actions">
                  <button title="Rename" onClick={(e) => { e.stopPropagation(); setRenaming({ from: p, to: p }); }}><Pencil size={12} /></button>
                  <button title="Delete" onClick={(e) => { e.stopPropagation(); deleteFile(p); }}><Trash2 size={12} /></button>
                </span>
              )}
            </div>
          );
        })}
      </React.Fragment>
    );
  };

  // ---- actions ---------------------------------------------------------------------------
  const runTests = async (id) => {
    await saveAll();
    const allDrafts = Object.keys(contentsRef.current)
      .filter((p) => p !== virtualPaperPath && !isVirtualWorkspacePath(p) && !customFolders.has(p) && !readOnlyRef.current.includes(p) && !isBinary(p))
      .map((p) => ({
        file_path: p,
        file_content: contentsRef.current[p] ?? '',
      }));
    return studentApi.tests(id || null, allDrafts);
  };
  const reenterFs = async () => {
    try {
      if (isNativeKioskFs()) {
        setIsFullscreen(true);
        return;
      }
      const el = document.documentElement;
      const fn = el.requestFullscreen || el.webkitRequestFullscreen;
      if (fn) await fn.call(el);
      if (navigator.keyboard && typeof navigator.keyboard.lock === 'function') {
        try {
          await navigator.keyboard.lock(['Escape']);
        } catch { /* ignore */ }
      }
      if (document.fullscreenElement || document.webkitFullscreenElement) {
        setIsFullscreen(true);
      }
    } catch { /* ignore */ }
  };
  const handleSubmitExamClick = async () => {
    if (preparingSubmit) return;
    setPreparingSubmit(true);
    try {
      setSaveStatus('saving');
      await saveAll({ all: true });
      setSaveStatus('saved');
    } catch (e) {
      console.warn('Pre-submit save warning:', e);
    } finally {
      setPreparingSubmit(false);
    }
    setAssistant('SUBMIT');
  };

  const confirmAssistant = async (pw) => {
    if (assistant === 'SUBMIT') {
      try {
        await saveAll({ all: true });
      } catch (e) {
        console.warn('Final save warning:', e);
      }
      const all = Object.keys(contentsRef.current)
        .filter((p) => !isVirtualWorkspacePath(p) && !customFolders.has(p) && !readOnly.includes(p) && !isBinary(p))
        .map((p) => ({ file_path: p, file_content: contentsRef.current[p] ?? '' }));
      const res = await studentApi.submit(pw, all);
      draftStore.remove(backupKey);
      setAssistant(null);
      if (typeof window !== 'undefined') window.dispatchEvent(new Event('uai:clean-exit'));
      if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
      onSubmitted(res);
      return;
    }
    if (assistant === 'PAUSE') {
      if (state.is_paused) { setAssistant(null); return; }
      await saveAll().catch(() => {});
    }
    if (assistant === 'RESUME' && !state.is_paused) { setAssistant(null); return; }
    const st = await studentApi.viva(assistant, pw);
    setState((prev) => (st ? { ...st, timing: st.timing ? { ...st.timing, localAnchor: Date.now() } : prev?.timing } : st));
    setAssistant(null);
  };

  const unreadMsgs = messages.filter((m) => m.fresh).length;

  const questions = useMemo(() => {
    if (paper?.questions && Array.isArray(paper.questions) && paper.questions.length > 0) {
      return paper.questions;
    }
    if (paper?.title || paper?.description) {
      return [{
        id: 'q1',
        title: paper.title || 'Question 1',
        description: paper.description || '',
        marks: paper.total_marks || 10,
        test_cases: paper.test_cases || [],
      }];
    }
    return [];
  }, [paper]);

  const curQuestionIdx = (questions.length > 0 && activeQuestionIdx >= questions.length) ? 0 : activeQuestionIdx;
  const activeQ = questions[curQuestionIdx] || questions[0] || null;
  const selectQuestion = (nextIdx) => {
    setActiveQuestionIdx(nextIdx);
    setQuestionStatus((s) => (s[nextIdx] ? s : { ...s, [nextIdx]: 'visited' }));
  };

  const availableLanguages = useMemo(() => {
    if (allowed && allowed.length > 0) {
      return LANG_OPTIONS.filter((opt) => allowed.includes(opt.id) || allowed.includes(opt.ext));
    }
    return LANG_OPTIONS;
  }, [allowed]);

  const inferMonacoLang = useCallback((p) => {
    const e = ext(p);
    if (e === 'h') {
      const hasCppSibling = files.some((f) => ['cpp', 'cc', 'cxx', 'hpp'].includes(ext(f.file_path)));
      const content = contents[p] || '';
      if (hasCppSibling || /#include\s*<(iostream|vector|string|map|set|algorithm|bits\/stdc\+\+\.h)>|\bstd::|\bnamespace\b|\bclass\b/.test(content)) {
        return 'cpp';
      }
      return 'c';
    }
    return monacoLang(p);
  }, [files, contents]);

  const activeExt = ext(activeFile);
  const currentActiveLang = (activeExt === 'jsx' || activeExt === 'tsx')
    ? 'react'
    : (activeExt === 'htm' || activeExt === 'html')
      ? 'html'
      : (activeExt === 'css')
        ? 'css'
        : (runLang(activeFile) || inferMonacoLang(activeFile));

  const handleLanguageChange = (langId) => {
    if (!langId) return;
    const targetFile = LANG_MAIN_FILES[langId] || `solution.${langId}`;
    const existingKey = Object.keys(contentsRef.current).find((k) => k.toLowerCase() === targetFile.toLowerCase());
    if (existingKey !== undefined) {
      openFile(existingKey);
    } else {
      if (state.slot?.allow_file_create === false) {
        toast('Creating new files is disabled by exam policy.', 'error');
        return;
      }
      const nameErr = validName(targetFile);
      if (nameErr) {
        toast(nameErr, 'error');
        return;
      }
      const tpl = LANG_TEMPLATES[langId] || '';
      contentsRef.current = { ...contentsRef.current, [targetFile]: tpl };
      dirtyRef.current = { ...dirtyRef.current, [targetFile]: true };
      setContents((c) => ({ ...c, [targetFile]: tpl }));
      boilerplatesRef.current[targetFile] = tpl;
      setFiles((f) => [...f, { file_path: targetFile }].sort((a, b) => a.file_path.localeCompare(b.file_path)));
      setDirty((d) => ({ ...d, [targetFile]: true }));
      openFile(targetFile);
      (async () => {
        try {
          while (savePromiseRef.current) {
            try { await savePromiseRef.current; } catch { /* ignore */ }
          }
          const runLangSave = async () => {
            const latestTpl = contentsRef.current[targetFile] ?? tpl;
            await studentApi.save([{ file_path: targetFile, file_content: latestTpl }]);
            if (contentsRef.current[targetFile] === latestTpl) {
              const nd = { ...dirtyRef.current };
              delete nd[targetFile];
              dirtyRef.current = nd;
              setDirty((d) => {
                if (contentsRef.current[targetFile] !== latestTpl) return d;
                const n = { ...d };
                delete n[targetFile];
                return n;
              });
            }
          };
          const pending = runLangSave();
          savePromiseRef.current = pending;
          try {
            await pending;
          } finally {
            if (savePromiseRef.current === pending) savePromiseRef.current = null;
          }
        } catch (e) {
          const isTransient = !e?.status || e.status === 0 || e.status === 429 || e.status >= 500;
          if (isTransient) {
            try {
              const dNow = Object.keys(dirtyRef.current).filter((k) => dirtyRef.current[k]);
              if (dNow.length) {
                draftStore.set(backupKey, JSON.stringify(Object.fromEntries(dNow.map((k) => [k, contentsRef.current[k]]))));
              }
            } catch { /* ignore */ }
            if (!saveRetryTimerRef.current) {
              saveRetryTimerRef.current = setTimeout(() => {
                saveRetryTimerRef.current = null;
                if (Object.values(dirtyRef.current).some(Boolean)) saveAllRef.current?.().catch(() => {});
              }, 1500);
            }
          } else {
            if ((contentsRef.current[targetFile] ?? tpl) === tpl) {
              const nextContents = { ...contentsRef.current };
              delete nextContents[targetFile];
              contentsRef.current = nextContents;
              const nextDirty = { ...dirtyRef.current };
              delete nextDirty[targetFile];
              dirtyRef.current = nextDirty;
              delete boilerplatesRef.current[targetFile];
              setFiles((f) => f.filter((x) => x.file_path !== targetFile));
              setContents((c) => { const n = { ...c }; delete n[targetFile]; return n; });
              setDirty((d) => { const n = { ...d }; delete n[targetFile]; return n; });
              setTabs((t) => t.filter((x) => x !== targetFile));
              if (activeFileRef.current === targetFile) {
                const nxt = tabs.filter((x) => x !== targetFile).slice(-1)[0] || null;
                activeFileRef.current = nxt;
                setActiveFile(nxt);
              }
            }
            toast(e?.message || `Failed to create ${targetFile}`, 'error');
          }
        }
      })();
    }
    toast(`Language active: ${langId.toUpperCase()}`, 'info');
  };

  const handleResetCode = () => {
    if (!activeFile || readOnly.includes(activeFile)) return;
    const targetFile = activeFile;
    const currentLangKey = currentActiveLang;
    const original = boilerplatesRef.current[targetFile] ?? (LANG_TEMPLATES[currentLangKey] || '');
    setConfirmModal({
      title: 'Reset Template Code',
      message: `Reset "${targetFile}" back to initial template code? Any unsaved edits will be discarded.`,
      confirmText: 'Reset Code',
      confirmStyle: 'warning',
      icon: 'reset',
      onConfirm: () => {
        setInternalEdit(true);
        contentsRef.current = { ...contentsRef.current, [targetFile]: original };
        dirtyRef.current = { ...dirtyRef.current, [targetFile]: true };
        setContents((c) => ({ ...c, [targetFile]: original }));
        setDirty((d) => ({ ...d, [targetFile]: true }));
        setSaveStatus('dirty');
        setTimeout(() => { setInternalEdit(false); }, 150);
        toast(`Reset ${targetFile} to boilerplate`, 'info');
      },
    });
  };

  const toggleMarkForReview = () => {
    const nextVal = !markedForReview[curQuestionIdx];
    setMarkedForReview((prev) => ({ ...prev, [curQuestionIdx]: nextVal }));
    toast(nextVal ? `Question ${curQuestionIdx + 1} marked for review` : `Question ${curQuestionIdx + 1} unmarked`, 'info');
  };
  useEffect(() => {
    if (side === 'messages' && unreadMsgs) setMessages((ms) => ms.map((m) => ({ ...m, fresh: false })));
  }, [side, unreadMsgs, setMessages]);

  const paperSetCode = paper?.set_code || state.assigned_set || 'SET_A';
  const paperSetLetter = (String(paperSetCode).split('_').pop() || 'A').toUpperCase();
  const paperHeaderTitle = `Question Paper Set ${paperSetLetter}`;
  const virtualPaperPath = paper
    ? (paper.workspace_paper_file || (paper.has_pdf ? `Question_Paper_Set_${paperSetLetter}.pdf` : `Question_Paper_Set_${paperSetLetter}.txt`))
    : null;
  useEffect(() => {
    virtualPaperPathRef.current = virtualPaperPath;
  }, [virtualPaperPath]);

  const isVirtualPaperActive = Boolean(virtualPaperPath && activeFile === virtualPaperPath);
  const resolvedRunTarget = activeFile === PREVIEW_TAB ? previewSourceFile : activeFile;
  const hasPreviewable = useMemo(() => files.some((f) => isPreviewable(f.file_path)) || isPreviewable(activeFile), [files, activeFile]);
  const isCssTarget = Boolean(resolvedRunTarget && /\.css$/i.test(resolvedRunTarget) && hasPreviewable);
  const isBrowserWebJs = useMemo(() => {
    if (!resolvedRunTarget || !/\.(?:js|mjs)$/i.test(resolvedRunTarget) || !hasPreviewable) return false;
    const jsBody = contents[resolvedRunTarget] || '';
    if (/\b(?:document|window|alert|confirm|prompt)\b/.test(jsBody)) return true;
    const jsBase = resolvedRunTarget.split('/').pop();
    return files.some((f) => isPreviewable(f.file_path) && (contents[f.file_path] || '').includes(jsBase));
  }, [resolvedRunTarget, hasPreviewable, contents, files]);
  const isPreviewTarget = Boolean(resolvedRunTarget && ((isPreviewable(resolvedRunTarget) || isCssTarget) || isBrowserWebJs));
  const showPreviewActivity = hasPreviewable || allowed.length === 0 || allowed.some((l) => ['html', 'css', 'react'].includes(l));
  const canRun = Boolean(runLang(resolvedRunTarget) || isPreviewTarget) && !isVirtualPaperActive && workable && !timeOver;
  const runEntryFile = (runLang(resolvedRunTarget) || isPreviewTarget) ? resolvedRunTarget : null;
  const hasSql = (allowed.length === 0 || allowed.includes('sql'));
  const dirtyCount = Object.values(dirty).filter(Boolean).length;
  const vp = state.violation_points || 0;
  const vmax = state.max_violations ?? state.slot?.max_violations ?? 10;

  const activities = useMemo(() => [
    ['files', Files, 'Explorer'],
    ...(showPreviewActivity ? [['preview', Globe, 'Live Preview (HTML / React)']] : []),
    ['tests', FlaskConical, 'Test cases'],
    ...(hasSql ? [['db', Database, 'SQL database']] : []),
    ['visualizer', BarChart2, 'Plots & Visualizer'],
    ['messages', MessageSquare, 'Messages'],
  ], [hasSql, showPreviewActivity]);

  const handleRunningChange = useCallback(async (isRunning) => {
    setRunning(isRunning);
    if (!isRunning) {
      setVisualizerRefresh((k) => k + 1);
      try {
        const artRes = await studentApi.artifacts();
        const artifacts = artRes?.artifacts || [];
        const imageArtifacts = artifacts.filter((a) => a.type === 'image' || isImage(a.path));
        const newImages = imageArtifacts.filter((a) => !knownPlotsRef.current.has(a.path));

        if (imageArtifacts.length > 0) {
          setFiles((prevFiles) => {
            const existing = new Set(prevFiles.map((f) => f.file_path));
            const additions = imageArtifacts
              .filter((a) => !existing.has(a.path))
              .map((a) => ({ file_path: a.path, size: a.size, updated_at: a.updated_at }));
            if (additions.length) {
              return [...prevFiles, ...additions].sort((a, b) => a.file_path.localeCompare(b.file_path));
            }
            return prevFiles;
          });
        }
        // Open newly produced plot tab in background without wiping current Monaco focus/cursor
        if (newImages.length > 0) {
          const latest = newImages[0];
          setTabs((t) => (t.includes(latest.path) ? t : [...t, latest.path]));
          toast(`Generated plot ready: ${latest.name} (click tab or Visualizer to inspect)`, 'info');
        }
        imageArtifacts.forEach((a) => knownPlotsRef.current.add(a.path));
      } catch {
        /* ignore */
      }
    }
  }, [toast]);

  const handleRunOverride = useCallback(async (targetFile, term) => {
    const rawTarget = targetFile || (activeFile === PREVIEW_TAB ? previewSourceFile : activeFile);
    if (!rawTarget) return false;
    const isCss = /\.css$/i.test(rawTarget) && hasPreviewable;
    const rawBase = rawTarget.split('/').pop() || '';
    const isRawBrowserJs = Boolean(
      /\.(?:js|mjs)$/i.test(rawTarget) && hasPreviewable && (
        /\b(?:document|window|alert|confirm|prompt)\b/.test(contentsRef.current[rawTarget] || '')
        || files.some((f) => isPreviewable(f.file_path) && (contentsRef.current[f.file_path] || '').includes(rawBase))
      )
    );
    const shouldPreview = isPreviewable(rawTarget) || isCss || isRawBrowserJs;
    if (!shouldPreview) return false;
    try {
      await saveAll();
    } catch (e) {
      toast(`Autosave warning: ${e?.message || 'save failed'}`, 'warn');
    }
    const rawStem = rawBase.replace(/\.[^.]+$/, '').toLowerCase();
    const rawDir = rawTarget.includes('/') ? rawTarget.slice(0, rawTarget.lastIndexOf('/')) : '';
    const previewables = files.map((f) => f.file_path).filter((fp) => isPreviewable(fp));
    const referencingHtml = !isPreviewable(rawTarget)
      ? previewables.find((fp) => (contentsRef.current[fp] || '').includes(rawBase))
      : null;
    const siblingStemHtml = !isPreviewable(rawTarget)
      ? previewables.find((fp) => {
        const fDir = fp.includes('/') ? fp.slice(0, fp.lastIndexOf('/')) : '';
        const fStem = (fp.split('/').pop() || '').replace(/\.[^.]+$/, '').toLowerCase();
        return fDir === rawDir && fStem === rawStem;
      }) || previewables.find((fp) => (fp.includes('/') ? fp.slice(0, fp.lastIndexOf('/')) : '') === rawDir)
      : null;
    const fallbackPreview = referencingHtml
      || siblingStemHtml
      || ((files.some((f) => f.file_path === previewSourceFile) && isPreviewable(previewSourceFile)) ? previewSourceFile : null)
      || previewables[0]
      || 'index.html';
    const previewEntry = isPreviewable(rawTarget) ? rawTarget : fallbackPreview;
    openPreview(previewEntry);
    if (term) term.writeln(`\r\n\x1b[32m▶ Live Preview opened for ${previewEntry}\x1b[0m`);
    return true;
  }, [activeFile, files, hasPreviewable, openPreview, previewSourceFile, saveAll, toast]);

  return (
    <div className="ide" style={clippedHeight ? { height: `${clippedHeight}px` } : undefined}>
      {/* ---------- top bar ---------- */}
      <header className="ide-top">
        <div className="ide-top-left">
          <ExamLogo size={28} showText={false} />
          <div className="ide-exam">
            <b>{branding?.institution_name ? `${branding.institution_name} • ${state.slot?.exam_lab_id}` : state.slot?.exam_lab_id}</b>
            <span>{state.slot?.subject_name || state.slot?.exam_title}</span>
          </div>
          <span className={`set-badge set-badge-${(state.assigned_set || 'SET_A').split('_')[1]?.toLowerCase()}`}>{state.assigned_set?.replace('_', ' ')}</span>
        </div>
        <StudentIdeTimer timing={state.timing} isPaused={state.is_paused} />
        <div className="ide-top-right">
          <select
            className="stu-select sm"
            value={availableLanguages.some((l) => l.id === currentActiveLang) ? currentActiveLang : ''}
            onChange={(e) => handleLanguageChange(e.target.value)}
            disabled={!workable || isBinary(activeFile)}
            title="Select Language / Starter Template"
          >
            {!availableLanguages.some((l) => l.id === currentActiveLang) && (
              <option value="">{currentActiveLang ? `${currentActiveLang.toUpperCase()} (current)` : 'Select language...'}</option>
            )}
            {availableLanguages.map((l) => (
              <option key={l.id} value={l.id}>{l.label}</option>
            ))}
          </select>
          <button
            className="stu-btn stu-btn-ghost sm"
            onClick={handleResetCode}
            disabled={!workable || !activeFile || isBinary(activeFile)}
            title="Reset active file to original starter boilerplate"
          >
            <RotateCcw size={13} /> Reset
          </button>
          <button
            className="stu-btn stu-btn-success sm"
            onClick={() => termRef.current && termRef.current.run()}
            disabled={!canRun || running}
            title={runLang(resolvedRunTarget) ? `Run (${MOD}+Enter)` : isPreviewTarget ? `Run & Live Preview (${MOD}+Enter)` : 'Open a runnable or previewable source file'}
          >
            {running ? <Loader2 size={13} className="spin" /> : <Play size={13} fill="#fff" />} {running ? 'Running…' : isPreviewTarget ? 'Run / Preview' : 'Run'}
          </button>
          {hasPreviewable && (
            <button
              className={`stu-btn sm ${activeFile === PREVIEW_TAB ? 'stu-btn-primary' : 'stu-btn-ghost'}`}
              onClick={togglePreview}
              title={activeFile === PREVIEW_TAB ? 'Return to Code Editor' : 'Open Live Preview (HTML / React)'}
            >
              <Globe size={13} /> {activeFile === PREVIEW_TAB ? 'Code' : 'Preview'}
            </button>
          )}
          {paper && (
            <button
              className={`stu-btn sm ${showQuestion ? 'stu-btn-ghost' : 'stu-btn-primary'}`}
              onClick={() => setShowQuestion((s) => !s)}
              title={showQuestion ? 'Hide Question Panel to expand Editor space' : 'Show Question Panel'}
            >
              {showQuestion ? <EyeOff size={13} /> : <BookOpen size={13} />}
              {' '}{showQuestion ? 'Hide Question' : 'View Question'}
            </button>
          )}
          <button className="stu-btn stu-btn-ghost sm" onClick={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))} title={`Current: ${theme === 'dark' ? 'Dark' : 'Light'}. Click to toggle.`}>
            {theme === 'dark' ? <Moon size={13} color="#60a5fa" /> : <Sun size={13} color="#f59e0b" />}
            {' '}{theme === 'dark' ? 'Dark' : 'Light'}
          </button>
          <button
            className={`stu-btn sm ${wordWrap ? 'stu-btn-primary' : 'stu-btn-ghost'}`}
            onClick={() => setWordWrap((w) => !w)}
            disabled={isBinary(activeFile)}
            title={wordWrap ? 'Word wrap ON (click for horizontal code scrolling)' : 'Horizontal scroll ON (click to wrap long lines)'}
          >
            <WrapText size={13} /> Wrap
          </button>
          <button className="stu-btn stu-btn-ghost sm" onClick={formatCode} disabled={!workable || !activeFile || isBinary(activeFile) || isVirtualPaperActive} title={`Format Document (${isMac() ? '⌥+⇧+F' : 'Alt+Shift+F'})`}><Sparkles size={13} /> Format</button>
          <button className="stu-btn stu-btn-ghost sm" onClick={reenterFs} title="Fullscreen"><Maximize2 size={14} /></button>
          <div className="ide-user">
            {state.profile_pic_b64 ? (
              <img src={state.profile_pic_b64} alt={state.full_name || roll} className="ide-user-avatar" />
            ) : (
              <span className="ide-user-avatar fallback">{(state.full_name || roll || 'S').slice(0, 2).toUpperCase()}</span>
            )}
            <div className="ide-user-meta"><b>{state.full_name}</b><span className="mono">{roll}</span></div>
          </div>
        </div>
      </header>


      <div className="ide-main">
        {/* ---------- activity bar ---------- */}
        <nav className="ide-activity">
          {activities.map(([key, Icon, label]) => (
            <button
              key={key}
              className={!sidebarCollapsed && side === key ? 'on' : ''}
              onClick={() => {
                if (side === key) {
                  setSidebarCollapsed((c) => !c);
                } else {
                  setSide(key);
                  setSidebarCollapsed(false);
                }
              }}
              title={!sidebarCollapsed && side === key ? `${label} (click to hide sidebar)` : label}
            >
              <Icon size={20} />
              {key === 'messages' && unreadMsgs > 0 && <i className="ide-badge">{unreadMsgs}</i>}
            </button>
          ))}
        </nav>

        {/* ---------- side panel ---------- */}
        {!sidebarCollapsed && (
        <aside className="ide-side" style={{ width: `${sidebarWidth}px` }}>
          {side === 'files' && (
            <div className="side-scroll">
              <div className="side-title-row">
                <span>WORKSPACE</span>
                {state.slot?.allow_file_create !== false && (
                  <div style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
                    <button className="icon-btn" title="New file" onClick={() => setNewName('')} disabled={!workable}>
                      <FilePlus size={15} />
                    </button>
                    <button className="icon-btn" title="New folder" onClick={() => setNewFolderName('')} disabled={!workable}>
                      <FolderPlus size={15} />
                    </button>
                  </div>
                )}
              </div>
              {newName !== null && (
                <div className="side-input">
                  <input
                    autoFocus
                    placeholder="name.ext or path/name.ext"
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') createFile();
                      if (e.key === 'Escape') setNewName(null);
                    }}
                  />
                  <button onClick={createFile}>Add</button>
                  <button onClick={() => setNewName(null)}>Cancel</button>
                </div>
              )}
              {newFolderName !== null && (
                <div className="side-input">
                  <input
                    autoFocus
                    placeholder="folder_name"
                    value={newFolderName}
                    onChange={(e) => setNewFolderName(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') createFolder();
                      if (e.key === 'Escape') setNewFolderName(null);
                    }}
                  />
                  <button onClick={() => createFolder()}>Add</button>
                  <button onClick={() => setNewFolderName(null)}>Cancel</button>
                </div>
              )}
              {renderTree(fileTree, 0)}
              <div className="side-hint">{MOD}+Enter run · {MOD}+S save · Paste ({MOD}+V) disabled · Ctrl+C stops loops.</div>
            </div>
          )}
          {side === 'preview' && (
            <PreviewPanel
              files={files}
              activeFile={activeFile === PREVIEW_TAB ? previewSourceFile : activeFile}
              onOpenPreview={openPreview}
              isDark={theme === 'dark'}
            />
          )}
          {side === 'tests' && <TestsPanel paper={paper} question={activeQ} onRunTests={runTests} disabled={!workable} />}
          {side === 'db' && <DatabasePanel dialect={state.slot?.sql_dialect} />}
          {side === 'visualizer' && (
            <VisualizerPanel
              onOpenFile={(p) => openFile(p)}
              refreshTrigger={visualizerRefresh}
              theme={theme}
            />
          )}
          {side === 'messages' && <MessagesPanel messages={messages} />}
        </aside>
        )}

        {/* Vertical Splitter between Sidebar and Center */}
        <div
          className={`split-handle-v sidebar-split-handle ${isDraggingSide ? 'active' : ''}`}
          onMouseDown={startDragSide}
          onDoubleClick={() => { setSidebarCollapsed(false); setSidebarWidth(260); }}
          title="Drag to resize sidebar (drag narrow to hide, double-click to reset to 260px)"
        />

        {/* ---------- editor + terminal ---------- */}
        <section className="ide-center">
          {/* ---------- Top Question Strip ---------- */}
          {paper && showQuestion && (
            <div
              className={`ide-question-strip ${questionCollapsed ? 'collapsed' : ''} ${isDraggingQ ? 'dragging' : ''}`}
              style={{ height: questionCollapsed ? '36px' : `${questionHeight}px` }}
            >
              <div className="ide-question-header">
                <div className="ide-question-header-left">
                  <BookOpen size={14} className="question-header-icon" />
                  <span className="question-header-title" title={paperHeaderTitle}>
                    {paperHeaderTitle}
                  </span>

                  {/* Question Palette Buttons */}
                  {questions.length > 1 && (
                    <div className="question-palette">
                      {questions.map((q, idx) => {
                        const isCur = idx === curQuestionIdx;
                        const isMkd = markedForReview[idx];
                        const isAtt = questionStatus[idx] === 'attempted';
                        const isVis = questionStatus[idx] === 'visited' || isCur;
                        let cls = 'palette-btn';
                        if (isCur) cls += ' current';
                        if (isMkd) cls += ' marked';
                        else if (isAtt) cls += ' attempted';
                        else if (isVis) cls += ' visited';
                        return (
                          <button
                            key={q.id || idx}
                            className={cls}
                            onClick={() => selectQuestion(idx)}
                            title={`Jump to Q${idx + 1}: ${q.title || ''} (${isMkd ? 'Marked for Review' : isAtt ? 'Attempted' : isVis ? 'Visited' : 'Unvisited'})`}
                          >
                            {idx + 1}
                            {isMkd && <Bookmark size={9} className="palette-mark-icon" fill="currentColor" />}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>

                <div className="ide-question-header-right">
                  {/* Prev / Next / Mark for Review */}
                  {questions.length > 1 && (
                    <div className="question-nav-controls">
                      <button
                        className="question-nav-btn"
                        disabled={curQuestionIdx === 0}
                        onClick={() => selectQuestion(Math.max(0, curQuestionIdx - 1))}
                        title="Previous Question"
                      >
                        <ChevronLeft size={13} /> Prev
                      </button>
                      <button
                        className="question-nav-btn"
                        disabled={curQuestionIdx >= questions.length - 1}
                        onClick={() => selectQuestion(Math.min(questions.length - 1, curQuestionIdx + 1))}
                        title="Next Question"
                      >
                        Next <ChevronRight size={13} />
                      </button>
                    </div>
                  )}

                  <button
                    className={`question-action-btn ${markedForReview[curQuestionIdx] ? 'marked-review' : ''}`}
                    onClick={toggleMarkForReview}
                    title="Toggle Mark for Review"
                  >
                    <Bookmark size={13} fill={markedForReview[curQuestionIdx] ? 'currentColor' : 'none'} />
                    <span>{markedForReview[curQuestionIdx] ? 'Marked' : 'Review'}</span>
                  </button>

                  {!questionCollapsed && (
                    <div className="question-zoom-controls">
                      <button
                        className="question-zoom-btn"
                        title="Decrease text size"
                        onClick={() => setQuestionZoom((z) => Math.max(80, z - 10))}
                      >
                        A-
                      </button>
                      <span className="question-zoom-label">{questionZoom}%</span>
                      <button
                        className="question-zoom-btn"
                        title="Increase text size"
                        onClick={() => setQuestionZoom((z) => Math.min(160, z + 10))}
                      >
                        A+
                      </button>
                    </div>
                  )}
                  <button
                    className="question-collapse-btn"
                    onClick={() => setQuestionCollapsed((c) => !c)}
                    title={questionCollapsed ? 'Open Question Strip Inline' : 'Collapse Question Strip'}
                  >
                    {questionCollapsed ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
                    <span>{questionCollapsed ? 'Show Inline' : 'Collapse'}</span>
                  </button>
                  <button
                    className="question-collapse-btn"
                    onClick={() => {
                      setPaperExpandedWindow((prev) => !prev);
                    }}
                    title="Open adjustable question paper window"
                  >
                    {paperExpandedWindow ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
                    <span>{paperExpandedWindow ? 'Dock' : 'Expand'}</span>
                  </button>
                  <button
                    className="question-collapse-btn"
                    onClick={() => setShowQuestion(false)}
                    title="Hide Question Panel (Click 'View Question' in the top bar to show again)"
                  >
                    <EyeOff size={14} />
                    <span>Hide</span>
                  </button>
                </div>
              </div>

              {!questionCollapsed && (
                <div className="ide-question-body" style={{ fontSize: `${questionZoom * 0.01 * 0.88}rem`, ...(paper?.has_pdf ? { display: 'flex', flexDirection: 'column', gap: 8 } : {}) }}>
                  {paper?.has_pdf ? (
                    <>
                      {paper.description && (
                        <div className="ide-question-content" style={{ flexShrink: 0 }}>
                          {paper.description}
                        </div>
                      )}
                      {effectivePaperPdfError ? (
                        <div style={{ color: '#ef4444', fontSize: '.82rem', padding: 8 }}>{effectivePaperPdfError}</div>
                      ) : effectivePaperPdfBlobUrl ? (
                        <CanvasPdfViewer
                          src={effectivePaperPdfBlobUrl}
                          title={paperHeaderTitle}
                          theme={theme}
                          minHeight={160}
                        />
                      ) : (
                        <div style={{ padding: 12, fontSize: '.82rem', opacity: 0.75 }}>Loading PDF question paper…</div>
                      )}
                    </>
                  ) : (
                    <>
                      <div className="ide-question-content">
                        {activeQ?.description || paper.description || 'Complete the tasks in the provided files.'}
                      </div>
                      {((activeQ?.test_cases?.length > 0) || (paper.test_cases?.length > 0)) && (
                        <div className="ide-question-samples">
                          <div className="sample-title">Sample Test Cases</div>
                          <div className="sample-cards">
                            {(activeQ?.test_cases?.length ? activeQ.test_cases : paper.test_cases).filter((tc) => !tc.hidden).slice(0, 3).map((tc, idx) => (
                              <div key={idx} className="sample-card">
                                <div className="sample-card-head">
                                  <b>Case #{idx + 1}</b>
                                </div>
                                {(tc.stdin || tc.input) && (
                                  <div className="sample-card-sec">
                                    <small>Input:</small>
                                    <pre>{tc.stdin || tc.input}</pre>
                                  </div>
                                )}
                                {tc.expected_output && (
                                  <div className="sample-card-sec">
                                    <small>Output:</small>
                                    <pre>{tc.expected_output}</pre>
                                  </div>
                                )}
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}
            </div>
          )}

          {/* Horizontal Splitter between Question Strip and Editor */}
          {paper && showQuestion && !questionCollapsed && (
            <div
              className={`split-handle-h question-split-handle ${isDraggingQ ? 'active' : ''}`}
              onMouseDown={startDragQ}
              onDoubleClick={() => setQuestionHeight(150)}
              title="Drag to resize question (Double-click to reset to 150px)"
            >
              <div className="split-handle-bar" />
            </div>
          )}
          <div className="ide-tabs">
            {tabs.map((t) => {
              if (t === PREVIEW_TAB) {
                return (
                  <div key={t} className={`ide-tab ide-tab-preview ${activeFile === t ? 'on' : ''}`} onClick={() => openFile(t)}>
                    <Globe size={13} color="#38bdf8" />
                    <span>Preview ({previewSourceFile})</span>
                    <button onClick={(e) => closeTab(t, e)} title="Close preview tab"><X size={12} /></button>
                  </div>
                );
              }
              return (
                <div key={t} className={`ide-tab ${activeFile === t ? 'on' : ''}`} onClick={() => openFile(t)} title={t}>
                  {isPdf(t) ? <FileText size={13} color="#ef4444" /> : isDoc(t) ? <FileText size={13} color="#3b82f6" /> : isImage(t) ? <ImageIcon size={13} color="#38bdf8" /> : <FileCode size={13} />}
                  <span>{t.split('/').pop()}</span>
                  {dirty[t] && <i className="dirty-dot" />}
                  <button onClick={(e) => closeTab(t, e)}><X size={12} /></button>
                </div>
              );
            })}
          </div>
          {activeFile && activeFile !== PREVIEW_TAB && (
            <div className="ide-breadcrumbs">
              {activeFile.split('/').map((segment, idx, arr) => (
                <React.Fragment key={idx}>
                  {idx > 0 && <span className="breadcrumb-separator">/</span>}
                  <span className={`breadcrumb-item ${idx === arr.length - 1 ? 'active' : ''}`}>
                    {segment}
                  </span>
                </React.Fragment>
              ))}
            </div>
          )}
          <div className="ide-editor-row">
            {activeFile === PREVIEW_TAB && (
              <div style={{ width: '100%', height: '100%', display: 'flex' }}>
                <WebviewPreview
                  htmlContent={contents[previewSourceFile] || ''}
                  files={contents}
                  activeFile={previewSourceFile}
                  onClose={() => closeTab(PREVIEW_TAB)}
                  theme={theme}
                />
              </div>
            )}
            <div className="ide-editor" style={{ width: '100%', display: activeFile === PREVIEW_TAB ? 'none' : undefined }}>
              {isVirtualPaperActive && (
                <div className={`stu-paper-readonly-sheet ${theme === 'dark' ? 'is-dark' : 'is-light'}`} style={{ fontSize: `${questionZoom * 0.01 * 0.94}rem` }}>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', borderBottom: '1px solid rgba(148,163,184,0.28)', paddingBottom: 10, gap: 10 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontWeight: 750, fontSize: '1rem', flexWrap: 'wrap' }}>
                      <BookOpen size={16} color="#38bdf8" />
                      <span>{paperHeaderTitle}</span>
                      <span style={{ fontSize: '.7rem', fontWeight: 700, padding: '2px 7px', borderRadius: 999, background: 'rgba(148,163,184,0.18)', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                        <Lock size={11} /> Read-Only
                      </span>
                    </div>
                  </div>
                  {paper?.has_pdf ? (
                    <div style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column', gap: 8 }}>
                      {paper.description && (
                        <div style={{ whiteSpace: 'pre-wrap', fontSize: '.88rem', lineHeight: 1.55 }}>{paper.description}</div>
                      )}
                      {effectivePaperPdfError ? (
                        <div style={{ color: '#ef4444', fontSize: '.86rem' }}>{effectivePaperPdfError}</div>
                      ) : effectivePaperPdfBlobUrl ? (
                        <CanvasPdfViewer
                          src={effectivePaperPdfBlobUrl}
                          title={paperHeaderTitle}
                          theme={theme}
                          minHeight={360}
                        />
                      ) : (
                        <div className="side-empty">Loading PDF question paper…</div>
                      )}
                    </div>
                  ) : (
                    <>
                      <div style={{ whiteSpace: 'pre-wrap', lineHeight: 1.65 }}>
                        {activeQ?.description || paper?.description || 'Complete the tasks in the provided files.'}
                      </div>
                      {((activeQ?.test_cases?.length > 0) || (paper?.test_cases?.length > 0)) && (
                        <div className="ide-question-samples">
                          <div className="sample-title">Sample Test Cases</div>
                          <div className="sample-cards">
                            {(activeQ?.test_cases?.length ? activeQ.test_cases : paper.test_cases).filter((tc) => !tc.hidden).slice(0, 3).map((tc, idx) => (
                              <div key={idx} className="sample-card">
                                <div className="sample-card-head"><b>Case #{idx + 1}</b></div>
                                {(tc.stdin || tc.input) && (
                                  <div className="sample-card-sec"><small>Input:</small><pre>{tc.stdin || tc.input}</pre></div>
                                )}
                                {tc.expected_output && (
                                  <div className="sample-card-sec"><small>Output:</small><pre>{tc.expected_output}</pre></div>
                                )}
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}
              {!isVirtualPaperActive && activeFile && isImage(activeFile) && (
                <ImageViewer key={`${activeFile}:${files.find((f) => f.file_path === activeFile)?.updated_at || ''}`} filePath={activeFile} fileInfo={files.find((f) => f.file_path === activeFile)} theme={theme} />
              )}
              {!isVirtualPaperActive && activeFile && isPdf(activeFile) && (
                <PdfViewer key={activeFile} filePath={activeFile} fileInfo={files.find((f) => f.file_path === activeFile)} theme={theme} />
              )}
              {!isVirtualPaperActive && activeFile && isDoc(activeFile) && (
                <div className="side-empty" style={{ padding: 24, textAlign: 'center' }}>
                  <div>
                    <p style={{ fontWeight: 600, marginBottom: 8 }}>Binary document: <code>{activeFile}</code></p>
                    <p style={{ opacity: 0.75, fontSize: '.86rem' }}>Word (.doc/.docx) files cannot be edited as plain text in the code editor.</p>
                  </div>
                </div>
              )}
              {!isVirtualPaperActive && activeFile && isDatasetBinary(activeFile) && (
                <div className="side-empty" style={{ padding: 24, textAlign: 'center' }}>
                  <div>
                    <p style={{ fontWeight: 600, marginBottom: 8 }}>Dataset / Binary Asset: <code>{activeFile}</code></p>
                    <p style={{ opacity: 0.75, fontSize: '.86rem' }}>
                      This binary dataset file is automatically placed in your sandbox working directory and can be read directly by your code (e.g. pandas / C / Python).
                    </p>
                  </div>
                </div>
              )}
              {!activeFile && <div className="side-empty">Select a file from the explorer.</div>}
              <div style={{ width: '100%', height: '100%', display: (!isVirtualPaperActive && activeFile && !isImage(activeFile) && !isPdf(activeFile) && !isDoc(activeFile) && !isDatasetBinary(activeFile) && !customFolders.has(activeFile) && activeFile !== PREVIEW_TAB) ? 'block' : 'none' }}>
                {(() => {
                  const editorTargetPath = (!isVirtualPaperActive && activeFile && !isVirtualWorkspacePath(activeFile) && !isBinary(activeFile) && !customFolders.has(activeFile))
                    ? activeFile
                    : IDLE_SCRATCH_PATH;
                  return (
                    <Editor
                      path={editorTargetPath}
                      language={editorTargetPath === IDLE_SCRATCH_PATH ? 'plaintext' : inferMonacoLang(editorTargetPath)}
                      value={editorTargetPath === IDLE_SCRATCH_PATH ? '' : (contents[editorTargetPath] ?? '')}
                      keepCurrentModel={true}
                      theme={theme === 'dark' ? 'obsidian-dark' : 'vs'}
                      beforeMount={beforeMount}
                      onMount={onMount}
                      onChange={handleChange}
                  loading={<div className="side-empty"><div className="spinner" /></div>}
                  options={{
                    fontSize, fontFamily: "'JetBrains Mono', 'Fira Code', Consolas, monospace", fontLigatures: false, minimap: { enabled: false },
                    bracketPairColorization: { enabled: true }, guides: { indentation: true, bracketPairs: true }, tabSize: 4, automaticLayout: true,
                    scrollBeyondLastLine: false, wordWrap: wordWrap ? 'on' : 'off', scrollbar: { vertical: 'auto', horizontal: 'auto', verticalScrollbarSize: 10, horizontalScrollbarSize: 10 }, dragAndDrop: false, dropIntoEditor: { enabled: false }, contextmenu: false,
                    pasteAs: { enabled: false }, readOnly: !workable || isVirtualPaperActive || isVirtualWorkspacePath(activeFile) || isBinary(activeFile) || customFolders.has(activeFile) || readOnly.includes(activeFile), formatOnPaste: false, copyWithSyntaxHighlighting: false,
                    autoClosingBrackets: 'always',
                    autoClosingQuotes: 'always',
                    autoClosingDelete: 'always',
                    autoClosingOvertype: 'always',
                    autoSurround: 'languageDefined',
                    quickSuggestions: allowCodeCompletion ? { other: true, comments: false, strings: false } : false,
                    suggestOnTriggerCharacters: allowCodeCompletion,
                    hover: { enabled: allowCodeCompletion },
                    inlineSuggest: { enabled: allowCodeCompletion },
                    parameterHints: { enabled: allowCodeCompletion },
                    wordBasedSuggestions: allowCodeCompletion ? 'currentDocument' : 'off',
                    snippetSuggestions: 'none',
                    tabCompletion: allowCodeCompletion ? 'on' : 'off',
                    suggest: {
                      showWords: allowCodeCompletion,
                      showSnippets: false,
                      showFunctions: allowCodeCompletion,
                      showMethods: allowCodeCompletion,
                      showKeywords: allowCodeCompletion,
                      showVariables: allowCodeCompletion,
                      showClasses: allowCodeCompletion,
                      showModules: allowCodeCompletion,
                      showProperties: allowCodeCompletion,
                      showInterfaces: allowCodeCompletion,
                      showConstructors: allowCodeCompletion,
                      showFields: allowCodeCompletion,
                      showValues: allowCodeCompletion,
                      showUnits: allowCodeCompletion,
                      showEvents: allowCodeCompletion,
                      showOperators: allowCodeCompletion,
                    }
                  }}
                />
                  );
                })()}
              </div>
            </div>
          </div>

          {/* Horizontal Splitter between Editor and Terminal */}
          <div
            className={`split-handle-h ${isDraggingH ? 'active' : ''}`}
            onMouseDown={startDragH}
            onDoubleClick={() => setTerminalHeight(200)}
            title="Drag to resize terminal (Double-click to reset to 200px)"
          >
            <div className="split-handle-bar" />
          </div>

          <div className="ide-terminal" style={{ height: `${terminalHeight}px` }}>
            <TerminalPanel
              ref={termRef}
              entryFile={runEntryFile}
              onBeforeRun={() => saveAll()}
              onRunOverride={handleRunOverride}
              onDiagnostics={setDiagnostics}
              onRunningChange={handleRunningChange}
              disabled={!canRun}
              theme={theme}
            />
          </div>
        </section>
      </div>

      {/* Global Drag Overlay to guarantee smooth dragging over iframes/Monaco */}
      {(isDraggingH || isDraggingQ || isDraggingSide) && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            zIndex: 99999,
            cursor: (isDraggingH || isDraggingQ) ? 'row-resize' : 'col-resize',
            userSelect: 'none',
          }}
          onMouseUp={() => {
            setIsDraggingH(false);
            setIsDraggingQ(false);
            setIsDraggingSide(false);
          }}
        />
      )}

      {/* ---------- status bar ---------- */}
      <footer className="ide-status">
        <div className="ide-status-left">
          <span className={connected ? 'ok' : 'bad'}>
            {connected ? <Wifi size={13} /> : <WifiOff size={13} />} {connected ? 'Connected' : 'Reconnecting…'}
          </span>
          <button
            className="ide-status-btn"
            onClick={() => saveAll().catch(() => {})}
            disabled={!dirtyCount || !workable}
            title={dirtyCount ? `${dirtyCount} unsaved change(s) - click to save` : 'All changes saved'}
          >
            <Save size={12} /> {saveStatus === 'saving' ? 'Saving…' : saveStatus === 'error' ? 'Save failed' : dirtyCount ? `${dirtyCount} unsaved` : `Saved${lastSaved ? ` ${lastSaved.toLocaleTimeString()}` : ''}`}
          </button>
          <button className="ide-status-btn" onClick={() => setShowShortcuts(true)} title="Keyboard Shortcuts">
            <HelpCircle size={12} /> Shortcuts
          </button>
          <span className={agentOnline ? 'ok' : state.slot?.require_agent ? 'bad' : ''}>
            {agentOnline ? <ShieldCheck size={13} /> : <ShieldAlert size={13} />} Agent {agentOnline ? 'online' : 'offline'}
          </span>
        </div>

        <div className="ide-status-center">
          <button
            type="button"
            className={`ide-status-btn ${vp === 0 ? 'ok' : vp >= vmax * 0.6 ? 'bad' : 'warn'}`}
            onMouseEnter={openAnomalyOverlay}
            onMouseLeave={scheduleCloseAnomalyOverlay}
            onClick={openAnomalyOverlay}
            title="Click to inspect recorded anomaly descriptions"
            style={{
              fontWeight: 600,
              borderColor: vp === 0 ? 'rgba(16, 185, 129, 0.35)' : vp >= vmax * 0.6 ? 'rgba(239, 68, 68, 0.45)' : 'rgba(245, 158, 11, 0.45)',
            }}
          >
            <AlertTriangle size={13} /> Violations {vp}/{vmax}
          </button>
          <span title="Editor Font Size" style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
            <button
              style={{ background: 'transparent', border: '1px solid var(--d-border, rgba(148,163,184,0.35))', color: 'inherit', borderRadius: '3px', padding: '0 5px', fontSize: '10px', cursor: 'pointer' }}
              onClick={() => setFontSize((s) => Math.max(11, s - 1))}
            >
              A-
            </button>
            <span style={{ minWidth: '28px', textAlign: 'center' }}>{fontSize}px</span>
            <button
              style={{ background: 'transparent', border: '1px solid var(--d-border, rgba(148,163,184,0.35))', color: 'inherit', borderRadius: '3px', padding: '0 5px', fontSize: '10px', cursor: 'pointer' }}
              onClick={() => setFontSize((s) => Math.min(22, s + 1))}
            >
              A+
            </button>
          </span>
          <span>{inferMonacoLang(activeFile).toUpperCase()}</span>
        </div>

        <div className="ide-status-right">
          <span>{state.slot?.faculty_in_charge}</span>
          {state.slot?.allow_viva_pause && state.slot?.exam_type !== 'MCQ' && (
            <button
              className="ide-status-btn viva"
              onClick={() => setAssistant('PAUSE')}
              disabled={!workable}
              title="Pause exam for oral viva examination"
            >
              <Clock size={12} /> Pause for Viva
            </button>
          )}
          <button
            className="ide-status-btn submit"
            onClick={handleSubmitExamClick}
            disabled={state.status !== 'ACTIVE' || state.is_locked}
            title="Submit and cryptographically seal your exam"
          >
            <CheckCircle size={13} /> Submit Exam
          </button>
        </div>
      </footer>

      <LockdownOverlay
        state={state}
        isFullscreen={isFullscreen}
        connected={connected}
        disconnectedSecs={disconnectedSecs}
        agentOnline={agentOnline}
        timeOver={timeOver}
        onReenterFullscreen={reenterFs}
        onResumeViva={() => setAssistant('RESUME')}
        onUnlocked={(_cand) => setState((s) => ({ ...s, is_locked: false, lock_reason: '', violation_points: 0 }))}
      />
      {!state.is_locked && assistant && !(!state.is_paused && assistant === 'RESUME') && !(state.is_paused && assistant === 'PAUSE') && (
        <AssistantModal action={assistant} onConfirm={confirmAssistant} onClose={() => setAssistant(null)} />
      )}
      {!state.is_locked && showShortcuts && <ShortcutsModal onClose={() => setShowShortcuts(false)} />}
      {!state.is_locked && confirmModal && (
        <ConfirmModal
          isOpen={!!confirmModal}
          title={confirmModal.title}
          message={confirmModal.message}
          confirmText={confirmModal.confirmText}
          cancelText={confirmModal.cancelText}
          confirmStyle={confirmModal.confirmStyle}
          icon={confirmModal.icon}
          onConfirm={confirmModal.onConfirm}
          onClose={() => setConfirmModal(null)}
        />
      )}
      {!state.is_locked && !state.is_paused && !timeOver && isFullscreen && paperExpandedWindow && paper && (
        <div
          role="dialog"
          aria-label={paperHeaderTitle}
          className={`stu-paper-expand-win ${theme === 'dark' ? 'is-dark' : 'is-light'}`}
          style={{
            width: `${paperWinBox.width}px`,
            height: `${paperWinBox.height}px`,
            left: paperWinBox.x != null ? `${paperWinBox.x}px` : `max(20px, calc(50vw - ${Math.round(paperWinBox.width / 2)}px))`,
            top: paperWinBox.y != null ? `${paperWinBox.y}px` : `max(52px, calc(46vh - ${Math.round(paperWinBox.height / 2)}px))`,
            maxWidth: '94vw',
            maxHeight: '86vh',
          }}
        >
          <div
            className="stu-paper-expand-head"
            onMouseDown={(e) => {
              if (e.target.closest('button')) return;
              e.preventDefault();
              const rect = e.currentTarget.parentElement.getBoundingClientRect();
              const startX = e.clientX;
              const startY = e.clientY;
              const origX = rect.left;
              const origY = rect.top;
              const onMove = (mv) => {
                setPaperWinBox((b) => ({
                  ...b,
                  x: Math.max(8, Math.min(window.innerWidth - 160, Math.round(origX + (mv.clientX - startX)))),
                  y: Math.max(8, Math.min(window.innerHeight - 100, Math.round(origY + (mv.clientY - startY)))),
                }));
              };
              const onUp = () => {
                window.removeEventListener('mousemove', onMove);
                window.removeEventListener('mouseup', onUp);
              };
              window.addEventListener('mousemove', onMove);
              window.addEventListener('mouseup', onUp);
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontWeight: 750, fontSize: '.92rem' }}>
              <BookOpen size={15} color="#38bdf8" />
              <span>{paperHeaderTitle}</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              {!paper.has_pdf && (
                <div className="question-zoom-controls">
                  <button type="button" className="question-zoom-btn" onClick={() => setQuestionZoom((z) => Math.max(80, z - 10))}>A-</button>
                  <span className="question-zoom-label">{questionZoom}%</span>
                  <button type="button" className="question-zoom-btn" onClick={() => setQuestionZoom((z) => Math.min(160, z + 10))}>A+</button>
                </div>
              )}
              <button
                type="button"
                className="question-collapse-btn"
                onClick={() => setPaperExpandedWindow(false)}
                title="Close expanded window"
              >
                <X size={14} /> <span>Close</span>
              </button>
            </div>
          </div>
          <div className="stu-paper-expand-body" style={{ fontSize: `${questionZoom * 0.01 * 0.94}rem` }}>
            {paper.has_pdf ? (
              <>
                {paper.description && (
                  <div style={{ whiteSpace: 'pre-wrap', lineHeight: 1.55 }}>{paper.description}</div>
                )}
                {effectivePaperPdfError ? (
                  <div style={{ color: '#ef4444', fontSize: '.85rem' }}>{effectivePaperPdfError}</div>
                ) : effectivePaperPdfBlobUrl ? (
                  <CanvasPdfViewer
                    src={effectivePaperPdfBlobUrl}
                    title={paperHeaderTitle}
                    theme={theme}
                    minHeight={220}
                  />
                ) : (
                  <div className="side-empty">Loading PDF question paper…</div>
                )}
              </>
            ) : (
              <>
                <div style={{ whiteSpace: 'pre-wrap', lineHeight: 1.65 }}>
                  {activeQ?.description || paper.description || 'Complete the tasks in the provided files.'}
                </div>
                {((activeQ?.test_cases?.length > 0) || (paper.test_cases?.length > 0)) && (
                  <div className="ide-question-samples">
                    <div className="sample-title">Sample Test Cases</div>
                    <div className="sample-cards">
                      {(activeQ?.test_cases?.length ? activeQ.test_cases : paper.test_cases).filter((tc) => !tc.hidden).slice(0, 3).map((tc, idx) => (
                        <div key={idx} className="sample-card">
                          <div className="sample-card-head"><b>Case #{idx + 1}</b></div>
                          {(tc.stdin || tc.input) && (
                            <div className="sample-card-sec"><small>Input:</small><pre>{tc.stdin || tc.input}</pre></div>
                          )}
                          {tc.expected_output && (
                            <div className="sample-card-sec"><small>Output:</small><pre>{tc.expected_output}</pre></div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </>
            )}
          </div>
          <div
            className="stu-paper-resize-handle"
            title="Drag to resize window"
            onMouseDown={(e) => {
              e.preventDefault();
              e.stopPropagation();
              const startX = e.clientX;
              const startY = e.clientY;
              const startW = paperWinBox.width;
              const startH = paperWinBox.height;
              const onMove = (mv) => {
                setPaperWinBox((b) => ({
                  ...b,
                  width: Math.max(360, Math.min(Math.round(window.innerWidth * 0.94), Math.round(startW + (mv.clientX - startX)))),
                  height: Math.max(240, Math.min(Math.round(window.innerHeight * 0.86), Math.round(startH + (mv.clientY - startY)))),
                }));
              };
              const onUp = () => {
                window.removeEventListener('mousemove', onMove);
                window.removeEventListener('mouseup', onUp);
              };
              window.addEventListener('mousemove', onMove);
              window.addEventListener('mouseup', onUp);
            }}
          />
        </div>
      )}
      <TimeWarningModal
        open={Boolean(timeWarnModal)}
        minutes={timeWarnModal || 0}
        getRemainingSecs={getRemainingSecs}
        isPaused={Boolean(state.is_paused)}
        timeOver={timeOver}
        isLocked={Boolean(state.is_locked)}
        onDismiss={() => setTimeWarnModal(null)}
      />
      {!state.is_locked && showAnomaliesModal && (
        <AnomalyListModal
          variant="hover-overlay"
          theme={theme}
          open={showAnomaliesModal}
          onMouseEnter={openAnomalyOverlay}
          onMouseLeave={scheduleCloseAnomalyOverlay}
          onClose={() => setShowAnomaliesModal(false)}
          anomalies={anomalyHistory}
          violationPoints={vp}
          maxViolations={vmax}
          loading={anomaliesLoading}
        />
      )}
    </div>
  );
}
