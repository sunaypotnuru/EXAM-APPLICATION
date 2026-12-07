# ExamProctor v2 — macOS Implementation & Build Guide

**Repository:** `https://github.com/sunaypotnuru/EXAM-APPLICATION.git` (`main`)  
**Scope:** Both **Student (`ExamProctor.app` + `com.examproctor.daemon`)** and **Faculty (`ExamProctor Faculty.app`)** macOS builds + POSIX lockdown hardening are implemented in the repository; the remaining execution step is compiling `.pkg`/`.dmg` artifacts on a physical Apple Silicon / Intel macOS host (or macOS CI runner) and running physical TCC QA.

---

## 1. Summary of Implemented macOS & Cross-Platform Changes

### A. Backend, Routing & Session Eviction (`backend/`, `docker-compose.yml`, `supabase_schema.sql`)
- **Default Port `8473`**: `.env.example`, `docker-compose.yml` (`${HOST_PORT:-8473}:8000`), `frontend/vite.config.js`, helper scripts, and `client_agent/` default cleanly to port `8473`.
- **Installer Endpoint Priority (`backend/main.py` — `GET/HEAD /api/kiosk/installer/{os_name}`)**:
  - `macos` / `mac` / `darwin` serves **`ExamProctor-*.pkg` first** (so LaunchDaemon + `.app` install together automatically) with `.dmg` fallback.
  - `faculty-macos` / `faculty-mac` serves **`ExamProctorFaculty-*.dmg`** / **`ExamProctorFaculty-*.pkg`**.
  - All retired v1 launcher routes (`/api/student/kiosk-launcher`, `/api/student/kiosk-zip`, `/api/kiosk/*.bat|*.ps1|*.sh`) return **`410 Gone`**.
- **Runtime Gate & Instant `session_epoch` Eviction (`backend/security.py`, `backend/exam_service.py`, `backend/main.py`)**:
  - Live exam endpoints and WebSockets enforce `ExamProctor/` (`is_native_examproctor_runtime`), rejecting mobile/external browsers and `ExamProctorFaculty/` with `HTTP 403`.
  - `exchange_launch_ticket` & `reset_session` increment persistent `agent_info.session_epoch`; `/api/agent/heartbeat` immediately returns `command: "exit", status: "EVICTED"` when a superseded desktop heartbeat arrives or an active session is reset by faculty.

### B. Client Shell & Native macOS Parity (`client_agent/web_shell.py`, `client_agent/app_main.py`)
- **PySide6 WebEngine macOS Packaging & Isolation**:
  - `verify_webengine_resources()` locates `QtWebEngineProcess.app/Contents/MacOS/QtWebEngineProcess` inside Nuitka macOS `.app` bundles.
  - Sets `QTWEBENGINE_CHROMIUM_FLAGS="--use-mock-keychain --disable-background-timer-throttling"` on `darwin` inside `_ensure_qapp()` (plus `--disable-gpu-compositing` when `software_gpu.flag`, `--software-gpu`, or `EXAMPROCTOR_SOFTWARE_GPU=1` is present) to suppress spurious Keychain unlock prompts and handle GPU fallback cleanly.
  - Handles `QEvent.Type.FileOpen` (`FileOpen`) so Finder double-clicks on `.examproctor` files (preserving `server_url`) and `examproctor://launch?...` deep links transition cleanly into the active shell without spawning duplicate processes, while safely ignoring `examproctor://restore` in live portal state.
  - Distinguishes physical `Ctrl` (`MetaModifier` in Qt on macOS) from `Cmd` (`ControlModifier`) in `ExamKeyEventFilter`, blocks `Cmd+H`/`Cmd+M` and `ShortcutOverride` when locked, removes/disables the unlocked `Edit` `QMenuBar` actions (which include `Paste` in unlocked Student Portal & Faculty) upon entering locked exam mode, applies `NSWindow.setSharingType_(0)` (re-applied cleanly post-fullscreen) across lock/unlock modes, renders non-`Tool` secondary-monitor curtains with `NSWindowCollectionBehaviorCanJoinAllSpaces`, and includes a `QSizeGrip` + offline Retry Connection / macOS 15 Local Network guidance.
  - `app_main.py` isolates Student (`ExamProctor`) vs Faculty (`ExamProctorFaculty`) `prefs.json`, caches, logs (`~/Library/Logs/ExamProctor*`), branding icons (`Resources/ExamProctor.{png,ico}`), guards `--restore` on Faculty builds, attaches `console_user` + `agent_create_time` metadata on `ENTER_EXAM_LOCK`, populates `session_epoch` on the watchdog, and checks POSIX daemon modules in `run_self_check()`.

### C. macOS Watchdog & LaunchDaemon Hardening (`client_agent/proctor_agent_posix.py`, `client_agent/posix_daemon.py`)
- **`posix_daemon.py`**: Resolves caller PID path via `libSystem.B.dylib` `proc_pidpath()` (`4096`-byte buffer) with `ps -o comm=` fallback, validates `agent_create_time` against PID reuse, handles Unix IPC concurrently per thread with `conn.settimeout(3.0)`, persists `console_user` so `--recover-boot` at `loginwindow` restores the student's preferences (instead of `/var/root`), and supports `--self-check` and `--uninstall-restore`.
- **`proctor_agent_posix.py`**:
  - Adds `examproctor-daemon` to `PROTECTED` and skips it in `_disambiguate_chrome()`.
  - Gates `MacEventTap` & `LinuxKeyboardGuard` via `is_enforcing` and guards `watchdog_loop`, `volume_loop`, `_scan_processes`, `_check_foreground`, `_fast_foreground_loop`, and TCC revocation checks with `self._is_exam_active()` so Pause-for-Viva and Pre-Exam Briefing generate zero false penalties.
  - Exempts macOS auth/TCC overlays (`UserNotificationCenter`, `CoreServicesUIAgent`, `LocalAuthentication.UIAgent`, `CoreAuthenticationUI`, `authorizationhost`) and opens System Settings cleanly when `not _kbd_ok`, while snapping Notification Center / Control Center back without false 4-strike locks.
  - Uses `CGGetActiveDisplayList` in `count_displays()` (fixing closed-lid clamshell dual counts), skips ExamProctor's own invisible/floating windows (`_mac_blacklisted_visible_window`, layer 0 & 3 in `_mac_chrome_window_visible`), avoids webcam grab contention when QtWebEngine is active, excludes idle Zoom/Teams/Krisp HAL drivers and HDMI/DP/Continuity audio while deduplicating `BLUETOOTH_AUDIO_BLOCKED` to 300s per device, and binds `_dock_lock_impl` / `start()` / `stop()` cleanly.
  - Permits wired 3.5mm built-in headphones (`coreaudio_device_transport_builtin`) while blocking Bluetooth/USB/active virtual audio routing, allows `Cmd+D` / `Cmd+K` when Exam IDE is foreground, reduces `_fast_foreground_loop` busy polling to `25ms`, and checks both `AXIsProcessTrusted()` and `MacEventTap.input_monitoring_trusted()`.

- **macOS Profile, Daemon & Cache Isolation (`client_agent/web_shell.py`, `client_agent/app_main.py`, `client_agent/proctor_agent_posix.py`, `client_agent/posix_daemon.py`)**:
  - Student Portal (`ExamProctorStudent`, `~/Library/Application Support/ExamProctor/WebEngine/{Storage,Cache}`) and Faculty (`ExamProctorFaculty`, `~/Library/Application Support/ExamProctorFaculty/WebEngine/{Storage,Cache}`) persist login across restarts, while Student exam entry (`startExamSession`) swaps cleanly into an ephemeral RAM-only `QWebEngineProfile` (`NoCache`, `NoPersistentCookies`).
  - System-wide server overrides resolve via `EXAMPROCTOR_DEFAULT_SERVER` → `~/Library/Application Support/ExamProctor*/prefs.json` → `/Library/Application Support/ExamProctor*/config.json` → `_build_config.DEFAULT_SERVER_URL` → `http://192.168.137.1:8473` (or `open -a ExamProctor --args --server http://<ip>:8473`).
  - Logs & recovery artifacts live at `~/Library/Logs/ExamProctor/app.log`, `~/Library/Logs/ExamProctorFaculty/app.log`, `/Library/Logs/ExamProctor/daemon.{stdout,stderr}.log`, `/var/run/examproctor.sock`, and `/Library/Application Support/ExamProctor/recovery_checkpoint.json` (`sudo launchctl kickstart -k system/com.examproctor.daemon` to restart daemon).
  - External browser Portals (`StudentPortalDashboard.jsx` / `FacultyBrowserPortal.jsx`) restrict Student live exam launches to native `ExamProctor` (where `System Check` runs) and offer explicit Apple Silicon (`?arch=arm64`) and Intel (`?arch=x86_64`) download links (with `--include-module=certifi` across Nuitka builds).

### D. Unified macOS Build Pipeline (`scripts/build_macos_installer.sh`, `installer/macos/*`, `.github/workflows/ci.yml`)
- Both GitHub Actions (`macos-latest` for `arm64` Apple Silicon M1–M4 + `macos-15-intel` for `x86_64` Intel Macs) and local [build_macos_installer.sh](file:///c:/PROJECTS/Online_Exam_Deployment/scripts/build_macos_installer.sh) compile **both** Student & Faculty targets (`BUILD_TARGET=all`):
  1. **Student (`ExamProctor-${VERSION}-${ARCH}.pkg` + `.pkg`-wrapped `.dmg`)**:
     - Compiles `ExamProctor.app` (`in.universalai.examproctor`) + `Contents/Helpers/daemon/examproctor-daemon` (`psutil`/`proctor_agent`/`proctor_agent_posix`/`certifi` bundled, verified with `--self-check`), copies `com.examproctor.daemon.plist`, patches `Info.plist` (`CFBundleShortVersionString`/`CFBundleVersion`, `NSHighResolutionCapable`, `UTExportedTypeDeclarations` for `.examproctor`, `examproctor://` URL handler, `NSLocalNetworkUsageDescription`, Camera/Mic/AppleEvents descriptions), copies icons to `Contents/Resources/`, excludes `*.debug.*`, prunes non-English `.pak` locales, uses non-relocatable `installer/macos/component-student.plist`, enables & bootstraps daemon in `postinstall`, and wraps **only the `.pkg` + instructions** inside the `.dmg` so drag-and-drop cannot bypass daemon installation.
  2. **Faculty (`ExamProctorFaculty-${VERSION}-${ARCH}.dmg` + `.pkg`)**:
     - Compiles `"ExamProctor Faculty.app"` (`in.universalai.examproctor.faculty`) with `APP_ROLE="faculty"` and **zero** proctoring/daemon modules, verifies `--faculty --self-check`, uses non-relocatable `installer/macos/component-faculty.plist` + `installer/macos/scripts/faculty-postinstall`, and packages both `.dmg` (app + `/Applications` link) and `.pkg`.
  3. **Entitlements & Signing (`installer/macos/entitlements.plist`)**: Grants Chromium JIT (`allow-jit`, `allow-unsigned-executable-memory`, `disable-library-validation`), Camera, Mic, and AppleEvents; signs strictly bottom-up (inside-out `.dylib`/`.so` → inner executables → `QtWebEngineProcess.app` → `.framework` → `.app`) with entitlements in both Developer ID (`CODESIGN_IDENTITY`) and local ad-hoc (`-`) modes, optionally notarizes/staples with `NOTARY_PROFILE`, and defaults `DEFAULT_SERVER_URL` to `http://192.168.137.1:8473`.

> [!NOTE]
> **Estimated macOS Build Time:** Expect **~10–15 minutes** on an Apple Silicon M1/M2/M3/M4 Mac (or ~15–25 minutes on Intel `macos-15-intel` / GitHub-hosted runners) for a clean single-architecture `BUILD_TARGET=all` compile (Student `ExamProctor.app` + `examproctor-daemon` + Faculty `ExamProctor Faculty.app` + `.pkg`/`.dmg` packaging + optional notarization wait of ~1–3 min). Building **both** `arm64` and `x86_64` sequentially on local Macs (or via both CI runners in parallel) takes ~15–25 minutes in CI or ~25–35 minutes back-to-back across two machines.

---

## 2. Building on a macOS Host (`arm64` Apple Silicon / `x86_64` Intel)

```bash
# 1. Build frontend dist first if running pytest locally
cd frontend && npm ci --legacy-peer-deps && npm run build && cd ..

# 2. Install Xcode CLI Tools & dedicated build venv (Python 3.10 - 3.12 recommended)
xcode-select --install
python3 -m venv .venv_build
source .venv_build/bin/activate
python3 -m pip install --upgrade pip
pip install PySide6 PySide6-Addons psutil certifi requests nuitka ordered-set zstandard

# 3. Ensure script execute bits & build BOTH Student and Faculty installers for this Mac arch
chmod +x scripts/build_macos_installer.sh installer/macos/scripts/preinstall installer/macos/scripts/postinstall installer/macos/scripts/faculty-postinstall stop_server.sh
VERSION="1.0.0" BUILD_TARGET=all PYTHON_BIN=python3 bash ./scripts/build_macos_installer.sh
```
For `$0` unsigned local lab builds: right-click `.pkg` → **Open** (or `sudo installer -pkg ExamProctor-*.pkg -target /`), or approve **System Settings → Privacy & Security → Open Anyway**, or run `xattr -cr "/Applications/ExamProctor.app"` / `xattr -cr "/Applications/ExamProctor Faculty.app"`. After every ad-hoc rebuild, remove (`-`) and re-add (`+`) **ExamProctor** under **Privacy & Security → Accessibility** and **Input Monitoring** so macOS refreshes the cached CDHash.

---

## 3. macOS Automated Tests & Physical Laptop QA Checklist

### A. Automated Host Tests on macOS
```bash
python3 -m pytest tests \
  --ignore=tests/test_docker_comprehensive.py \
  --ignore=tests/test_docker_privilege_and_runtime.py \
  --ignore=tests/test_client_agent_and_scripts.py -q
```
Specifically verify: `test_v2_native_architecture.py`, `test_web_shell_and_logging.py`, `test_cross_platform_agent.py`, and `test_cross_platform_downloads.py`.

### B. Physical macOS Laptop Verification (Student & Faculty)
1. **Student Installer & Daemon**: Install `ExamProctor-*.pkg`, confirm `/Applications/ExamProctor.app` exists, and confirm `sudo launchctl list | grep com.examproctor.daemon` is active.
2. **Faculty App**: Install `ExamProctorFaculty-*.dmg` or `.pkg`, open `ExamProctor Faculty.app`, verify zero lockdown/kiosk restrictions, connect over LAN/Hotspot (`http://192.168.137.1:8473`), test live monitoring, password reveal, and ZIP archive export.
3. **First-Run TCC Permissions (Student)**: Grant **Accessibility**, **Input Monitoring**, **Camera**, **Microphone**, **Automation**, and **macOS 15+ Local Network** when prompted.
4. **Live Exam & Recovery**: Verify `examproctor://` / `.examproctor` single-instance activation, zero `/Library/Managed Preferences/` writes, external Chrome/Safari closure, secondary-screen curtains, webcam `getUserMedia` via `_LocalhostTcpBridge`, blocked Cmd+Tab / Cmd+V alongside working `Ctrl+C` in `.term`, and automatic restoration within 2–5s after `killall -9 ExamProctor` or `open "examproctor://restore"`.
