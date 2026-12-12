import React, { useEffect } from 'react';
import { X, Keyboard } from 'lucide-react';
import { isMac } from '../../services/api';
import { backdropDismissHandlers } from '../../utils/backdropDismiss';

// Windows/Linux shortcuts are listed with Ctrl/Alt; macOS shows the matching Command/Option keys.
const macKeys = (keys) => keys.map((k) => ({ Ctrl: '⌘', Alt: '⌥', Shift: '⇧' }[k] || k));

const SHORTCUT_GROUPS = [
  {
    title: 'Execution & Saving',
    shortcuts: [
      { keys: ['Ctrl', 'Enter'], desc: 'Run active file in interactive terminal' },
      { keys: ['Ctrl', 'S'], desc: 'Save all modified files to server' },
      { keys: ['Ctrl', 'C'], macLiteral: ['Ctrl', 'C'], desc: 'Stop / interrupt running terminal process (SIGINT)' },
    ],
  },
  {
    title: 'Display & Screen Zoom',
    shortcuts: [
      { keys: ['Ctrl', '+'], desc: 'Increase full application screen zoom' },
      { keys: ['Ctrl', '-'], desc: 'Decrease full application screen zoom' },
      { keys: ['Ctrl', '0'], desc: 'Reset full application zoom to 100%' },
      { keys: ['A- / A+'], macLiteral: ['A- / A+'], desc: 'Decrease or increase question / code text size only' },
    ],
  },
  {
    title: 'Code Editing & Navigation',
    shortcuts: [
      { keys: ['Alt', 'Shift', 'F'], desc: 'Format active document' },
      { keys: ['Ctrl', 'F'], desc: 'Find in current editor' },
      { keys: ['Ctrl', 'H'], macKeys: ['Ctrl', 'Alt', 'F'], desc: 'Find and Replace' },
      { keys: ['Ctrl', 'C'], desc: 'Copy selected code inside editor' },
      { keys: ['Ctrl', '/'], desc: 'Toggle line comment' },
      { keys: ['Alt', '↑ / ↓'], desc: 'Move current line up or down' },
      { keys: ['Ctrl', 'D'], desc: 'Select next matching word / occurrence' },
      { keys: ['Ctrl', 'Z'], desc: 'Undo last edit' },
      { keys: ['Ctrl', 'Y'], macKeys: ['Ctrl', 'Shift', 'Z'], desc: 'Redo last edit' },
    ],
  },
  {
    title: 'Workspace & Visualizer',
    shortcuts: [
      { keys: ['Double-Click'], desc: 'Reset horizontal or vertical splitters to default sizes' },
      { keys: ['Alt + Click'], desc: 'Add multiple cursors in Monaco Editor' },
    ],
  },
];

export default function ShortcutsModal({ onClose }) {
  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  return (
    <div
      role="dialog"
      aria-modal="true"
      style={{
        position: 'fixed',
        inset: 0,
        backgroundColor: 'rgba(5, 10, 22, 0.88)',
        zIndex: 11000,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '16px',
      }}
      {...backdropDismissHandlers(onClose)}
    >
      <div
        style={{
          width: '100%',
          maxWidth: '520px',
          backgroundColor: '#0f172a',
          border: '1px solid #334155',
          borderRadius: '12px',
          boxShadow: '0 25px 50px -12px rgba(0, 0, 0, 0.7)',
          overflow: 'hidden',
          color: '#e2e8f0',
        }}
      >
        {/* Header */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '12px 18px',
            backgroundColor: '#0a0f1d',
            borderBottom: '1px solid #1e293b',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <Keyboard size={18} color="#38bdf8" />
            <span style={{ fontWeight: 700, fontSize: '14px', color: '#f8fafc' }}>
              Keyboard Shortcuts & Cheatsheet
            </span>
          </div>
          <button
            onClick={onClose}
            style={{
              background: 'transparent',
              border: 'none',
              color: '#94a3b8',
              cursor: 'pointer',
              display: 'flex',
              padding: '4px',
              borderRadius: '4px',
            }}
          >
            <X size={16} />
          </button>
        </div>

        {/* Content */}
        <div style={{ padding: '16px 18px', maxHeight: '70vh', overflowY: 'auto' }}>
          {SHORTCUT_GROUPS.map((group) => (
            <div key={group.title} style={{ marginBottom: '16px' }}>
              <div
                style={{
                  fontSize: '11px',
                  fontWeight: 700,
                  textTransform: 'uppercase',
                  color: '#38bdf8',
                  letterSpacing: '0.05em',
                  marginBottom: '8px',
                }}
              >
                {group.title}
              </div>
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '6px',
                  backgroundColor: '#060a12',
                  padding: '8px 10px',
                  borderRadius: '6px',
                  border: '1px solid #1e293b',
                }}
              >
                {group.shortcuts.map((sc, i) => (
                  <div
                    key={i}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      fontSize: '12px',
                    }}
                  >
                    <span style={{ color: '#cbd5e1' }}>{sc.desc}</span>
                    <div style={{ display: 'flex', gap: '4px' }}>
                      {(isMac() ? (sc.macLiteral || macKeys(sc.macKeys || sc.keys)) : sc.keys).map((k, j) => (
                        <kbd
                          key={j}
                          style={{
                            backgroundColor: '#1e293b',
                            border: '1px solid #334155',
                            color: '#f8fafc',
                            fontFamily: "'JetBrains Mono', Consolas, monospace",
                            fontSize: '11px',
                            fontWeight: 600,
                            padding: '2px 6px',
                            borderRadius: '4px',
                            boxShadow: '0 1px 2px rgba(0,0,0,0.4)',
                          }}
                        >
                          {k}
                        </kbd>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>

        {/* Footer */}
        <div
          style={{
            padding: '10px 18px',
            backgroundColor: '#0a0f1d',
            borderTop: '1px solid #1e293b',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            fontSize: '11px',
            color: '#64748b',
          }}
        >
          <span>All shortcuts are active inside the proctored editor.</span>
          <button
            onClick={onClose}
            style={{
              background: '#0284c7',
              border: 'none',
              color: '#ffffff',
              padding: '4px 12px',
              borderRadius: '4px',
              cursor: 'pointer',
              fontWeight: 500,
            }}
          >
            Got it
          </button>
        </div>
      </div>
    </div>
  );
}
