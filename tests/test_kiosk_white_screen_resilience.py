import re
import sys
from pathlib import Path
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fastapi.testclient import TestClient
from backend.main import app

def test_kiosk_launchers_do_not_contain_block_new_web_contents():
    """Ensure Chromium Content-Shell testing flag --block-new-web-contents is never used in v2 shell."""
    web_shell_file = PROJECT_ROOT / "client_agent" / "web_shell.py"
    app_main_file = PROJECT_ROOT / "client_agent" / "app_main.py"

    assert web_shell_file.exists(), "client_agent/web_shell.py missing"
    assert app_main_file.exists(), "client_agent/app_main.py missing"

    ws_content = web_shell_file.read_text(encoding="utf-8", errors="ignore")
    am_content = app_main_file.read_text(encoding="utf-8", errors="ignore")

    assert "--block-new-web-contents" not in ws_content
    assert "--block-new-web-contents" not in am_content


def test_kiosk_bat_has_resilient_url_allowlist():
    """Ensure v2 QtWebEngine request/navigation interceptor allows blob:, data:, and exam origins."""
    sys.path.insert(0, str(PROJECT_ROOT / "client_agent"))
    import web_shell

    assert web_shell.is_url_allowed("blob:http://localhost:8080/abc", "http://localhost:8080") is True
    assert web_shell.is_url_allowed("data:image/png;base64,iVBOR", "http://localhost:8080") is True
    assert web_shell.is_url_allowed("http://127.0.0.1:8080/api/health", "http://localhost:8080") is True
    assert web_shell.is_url_allowed("https://evil.example/ai", "http://localhost:8080") is False

def test_spa_index_html_has_no_store_headers():
    """Ensure index.html is served with strict no-store headers to prevent caching stale bundles."""
    client = TestClient(app)
    res = client.get("/")
    assert res.status_code == 200
    cache_control = res.headers.get("Cache-Control", "")
    assert "no-store" in cache_control
    assert "no-cache" in cache_control

def test_frontend_has_error_boundary_and_lazy_retry():
    """Ensure React frontend mounts ErrorBoundary at root and wraps dynamic imports."""
    main_file = PROJECT_ROOT / "frontend" / "src" / "main.jsx"
    app_file = PROJECT_ROOT / "frontend" / "src" / "App.jsx"
    boundary_file = PROJECT_ROOT / "frontend" / "src" / "components" / "Common" / "ErrorBoundary.jsx"
    retry_file = PROJECT_ROOT / "frontend" / "src" / "utils" / "lazyRetry.js"
    
    assert boundary_file.exists(), "ErrorBoundary.jsx must exist"
    assert retry_file.exists(), "lazyRetry.js must exist"
    
    main_content = main_file.read_text(encoding="utf-8", errors="ignore")
    app_content = app_file.read_text(encoding="utf-8", errors="ignore")
    
    assert "<ErrorBoundary>" in main_content, "main.jsx must wrap root in ErrorBoundary"
    assert "<ErrorBoundary>" in app_content, "App.jsx must wrap routes in ErrorBoundary"
    assert "lazyRetry" in app_content, "App.jsx must use lazyRetry for dynamic imports"
