import React from 'react';
import { ShieldAlert, RotateCcw, LogOut, ChevronDown, ChevronUp } from 'lucide-react';
import ExamLogo from './ExamLogo';

export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = {
      hasError: false,
      error: null,
      errorInfo: null,
      countdown: 10,
      paused: false,
      showDetails: false,
    };
    this.timer = null;
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }

  componentDidCatch(error, errorInfo) {
    this.setState({ errorInfo });
    // Log error to console for diagnostics
    console.error('[ExamProctor Error Boundary Caught Exception]:', error, errorInfo);

    // If chunk load failure detected, auto-reload immediately to bust cache
    const isChunkError =
      error?.message &&
      (error.message.includes('dynamically imported module') ||
        error.message.includes('Loading chunk') ||
        error.message.includes('Importing a module script failed') ||
        error.message.includes('Failed to fetch'));

    if (isChunkError && typeof window !== 'undefined') {
      try {
        if (!sessionStorage.getItem('uai_chunk_err_reloaded')) {
          sessionStorage.setItem('uai_chunk_err_reloaded', '1');
          window.location.reload(true);
          return;
        }
      } catch {
        /* ignore */
      }
    }

    // Start countdown for automatic recovery
    this.startCountdown();
  }

  componentDidUpdate(_prevProps, prevState) {
    if (prevState.countdown > 0 && this.state.countdown === 0 && !this.state.paused && this.state.hasError) {
      this.handleReload();
    }
  }

  componentWillUnmount() {
    if (this.timer) clearInterval(this.timer);
  }

  startCountdown = () => {
    if (this.timer) clearInterval(this.timer);
    this.timer = setInterval(() => {
      this.setState((prev) => {
        if (prev.paused) return prev;
        if (prev.countdown <= 1) {
          clearInterval(this.timer);
          return { ...prev, countdown: 0 };
        }
        return { ...prev, countdown: prev.countdown - 1 };
      });
    }, 1000);
  };

  handleReload = () => {
    try {
      window.location.reload(true);
    } catch {
      window.location.reload();
    }
  };

  handleReset = () => {
    try {
      localStorage.removeItem('uai_student_token');
      localStorage.removeItem('uai_faculty_token');
      sessionStorage.clear();
      const path = window.location.pathname.toLowerCase();
      if (path.startsWith('/faculty')) {
        window.location.href = '/faculty';
      } else if (path.startsWith('/unlock')) {
        window.location.href = '/unlock';
      } else {
        window.location.href = '/';
      }
    } catch {
      window.location.reload();
    }
  };

  togglePause = () => {
    this.setState((prev) => ({ paused: !prev.paused }));
  };

  render() {
    if (!this.state.hasError) {
      return this.props.children;
    }

    const { error, countdown, paused, showDetails } = this.state;
    const isDark =
      typeof document !== 'undefined' &&
      (document.body?.classList.contains('theme-dark') || document.documentElement?.getAttribute('data-theme') === 'dark');

    return (
      <div
        className="stu-center"
        style={{
          minHeight: '100vh',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          padding: 24,
          background: isDark ? '#0b0c15' : '#f1f5f9',
          color: isDark ? '#f8fafc' : '#0f172a',
          fontFamily: 'Inter, system-ui, sans-serif',
        }}
      >
        <div
          className="stu-card"
          style={{
            maxWidth: 580,
            width: '100%',
            background: isDark ? '#131421' : '#ffffff',
            border: isDark ? '1.5px solid #ef4444' : '1.5px solid #dc2626',
            borderRadius: 16,
            padding: 32,
            boxShadow: '0 20px 40px rgba(0, 0, 0, 0.3)',
            textAlign: 'center',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 16 }}>
            <ExamLogo size={48} showText isLight={!isDark} />
          </div>

          <div
            style={{
              width: 56,
              height: 56,
              borderRadius: '50%',
              background: isDark ? 'rgba(239, 68, 68, 0.15)' : '#fee2e2',
              color: '#ef4444',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              margin: '0 auto 16px',
            }}
          >
            <ShieldAlert size={32} />
          </div>

          <h2 style={{ fontSize: '1.45rem', fontWeight: 800, margin: '0 0 10px', color: isDark ? '#f8fafc' : '#1e293b' }}>
            Examination Interface Recovery
          </h2>

          <p style={{ fontSize: '0.92rem', color: isDark ? '#94a3b8' : '#475569', lineHeight: 1.6, margin: '0 0 20px' }}>
            A temporary client interface exception was safely intercepted. Your exam answers, active session, and server records remain cryptographically secured.
          </p>

          <div
            style={{
              padding: '12px 18px',
              borderRadius: 10,
              background: isDark ? 'rgba(59, 130, 246, 0.1)' : '#eff6ff',
              border: isDark ? '1px solid rgba(59, 130, 246, 0.3)' : '1px solid #bfdbfe',
              color: isDark ? '#93c5fd' : '#1d4ed8',
              fontSize: '0.86rem',
              fontWeight: 600,
              marginBottom: 20,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: 8,
            }}
          >
            {paused ? (
              <span>Auto-reload paused. Click &quot;Reload Interface&quot; below.</span>
            ) : (
              <span>
                Auto-reloading interface in <strong>{countdown}s</strong>...{' '}
                <button
                  type="button"
                  onClick={this.togglePause}
                  style={{
                    background: 'transparent',
                    border: 'none',
                    color: isDark ? '#60a5fa' : '#2563eb',
                    textDecoration: 'underline',
                    cursor: 'pointer',
                    fontWeight: 700,
                    fontSize: '0.82rem',
                    marginLeft: 6,
                  }}
                >
                  Pause
                </button>
              </span>
            )}
          </div>

          <div style={{ display: 'flex', gap: 12, justifyContent: 'center', flexWrap: 'wrap', marginBottom: 20 }}>
            <button
              type="button"
              onClick={this.handleReload}
              className="stu-btn stu-btn-primary"
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 8,
                padding: '10px 22px',
                borderRadius: 8,
                background: '#2563eb',
                color: '#ffffff',
                border: 'none',
                fontWeight: 700,
                cursor: 'pointer',
              }}
            >
              <RotateCcw size={16} /> Reload Interface
            </button>
            <button
              type="button"
              onClick={this.handleReset}
              className="stu-btn stu-btn-ghost"
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 8,
                padding: '10px 18px',
                borderRadius: 8,
                background: isDark ? '#232541' : '#e2e8f0',
                color: isDark ? '#cbd5e1' : '#334155',
                border: 'none',
                fontWeight: 600,
                cursor: 'pointer',
              }}
            >
              <LogOut size={16} /> Return to Login
            </button>
          </div>

          <div style={{ borderTop: isDark ? '1px solid #232541' : '1px solid #e2e8f0', paddingTop: 14 }}>
            <button
              type="button"
              onClick={() => this.setState({ showDetails: !showDetails })}
              style={{
                background: 'transparent',
                border: 'none',
                color: isDark ? '#64748b' : '#94a3b8',
                fontSize: '0.78rem',
                cursor: 'pointer',
                display: 'inline-flex',
                alignItems: 'center',
                gap: 4,
              }}
            >
              {showDetails ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
              {showDetails ? 'Hide technical diagnostics' : 'Show technical diagnostics'}
            </button>

            {showDetails && (
              <div
                style={{
                  marginTop: 10,
                  textAlign: 'left',
                  background: isDark ? '#0b0c15' : '#f8fafc',
                  padding: 12,
                  borderRadius: 8,
                  fontSize: '0.75rem',
                  fontFamily: 'Consolas, monospace',
                  color: isDark ? '#f87171' : '#dc2626',
                  overflowX: 'auto',
                  maxHeight: 140,
                  border: isDark ? '1px solid #334155' : '1px solid #cbd5e1',
                }}
              >
                <div><strong>Error:</strong> {String(error?.message || error)}</div>
                {error?.stack && <div style={{ marginTop: 6, opacity: 0.8, whiteSpace: 'pre-wrap' }}>{error.stack}</div>}
              </div>
            )}
          </div>
        </div>
      </div>
    );
  }
}
