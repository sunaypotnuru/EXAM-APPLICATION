# ExamProctor v2 — Native Desktop & Zero-Chrome Architecture

> **Status:** **Implemented on `main` (`https://github.com/sunaypotnuru/EXAM-APPLICATION.git`)** (Windows x64 Student & Faculty installers built & verified; macOS Student & Faculty build scripts & runtime parity implemented — see `MAC_HANDOFF_GUIDE.md` for Mac host execution/QA)  
> **Default Server Port:** `8473` (`HOST_PORT=8473 -> 8000` inside `exam-server`)

---

## Executive Architecture Summary

ExamProctor v2 eliminates all legacy `.bat` / `.ps1` / `.sh` kiosk launchers, ZIP self-deletion scripts, and Chrome/Edge registry/plist policy tampering by embedding Chromium directly inside native Nuitka-compiled desktop runtimes backed by privileged OS recovery daemons:

1. **Zero Google Chrome / Edge Policy Dependency**:
   - External browsers (`chrome.exe`, `msedge.exe`, `firefox.exe`, `Safari`) are **never** modified via `Policies\Google\Chrome`, `/Library/Managed Preferences/com.google.Chrome.plist`, `/etc/opt/chrome/policies`, or `cfprefsd`.
   - Instead, external browsers act strictly as **Authentication + Portal Overview + Post-Login Installer Download Gates** for both Students (`/`) and Faculty (`/faculty`).
   - During a live locked exam, external browsers plus AI assistants/IDEs (`keylo.exe`, `antigravity.exe`, `agy.exe`, `cursor.exe`, `kiro.exe`, `code.exe`, etc.) and visible non-system GUI windows are terminated by the detached watchdog.
2. **Dual Native Desktop Applications (Role- & Storage-Isolated)**:
   - **Student App (`ExamProctor.exe` / `ExamProctor.app`, `ExamProctor/2.0`)**:
     - Installs to `C:\Program Files\ExamProctor\` (Windows) or `/Applications/ExamProctor.app` (macOS via non-relocatable `.pkg`).
     - Persistent Student Portal profile (`ExamProctorStudent` under `%LOCALAPPDATA%\ExamProctor\WebEngine\` / `~/Library/Application Support/ExamProctor/WebEngine/`) swaps cleanly into an ephemeral RAM-only `QWebEngineProfile` (`NoCache`, `NoPersistentCookies`) during locked exams (`window.ExamProctorShell.startExamSession()` or CLI `--launch-uri`), with a custom synchronized native titlebar and pre-install WiX Burn EULA + Desktop shortcut selection.
     - Isolated config/branding/logs under `%LOCALAPPDATA%\ExamProctor\` (`~/Library/Application Support/ExamProctor/` + `~/Library/Logs/ExamProctor/` on macOS) and `HKLM\SOFTWARE\ExamProctor` / `/Library/Application Support/ExamProctor/config.json`.
     - Registers `examproctor://` URI scheme & `.examproctor` launch files, plus privileged recovery service `ExamProctorService` (`LocalSystem`, Named Pipe `\\.\pipe\ExamProctorDaemon` with `FILE_FLAG_FIRST_PIPE_INSTANCE`) / `com.examproctor.daemon` (`LaunchDaemon` on `/var/run/examproctor.sock` via `proc_pidpath`).
   - **Faculty App (`ExamProctorFaculty.exe` / `ExamProctor Faculty.app`, `ExamProctorFaculty/2.0`)**:
     - Zero exam lockdown (normal Faculty multitasking).
     - Installs side-by-side to `C:\Program Files\ExamProctorFaculty\` (`UpgradeCode` `{A73812F4-9C41-4807-B1D9-5B1A3309D641}`, `FacultyProduct.wxs` / `FacultyBundle.wxs`, `FacultyStartMenuShortcut` / `FacultyDesktopLaunchShortcut`), `HKLM\SOFTWARE\ExamProctorFaculty`, or `/Applications/ExamProctor Faculty.app` (`in.universalai.examproctor.faculty`) on macOS.
     - Dedicated `QWebEngineProfile("ExamProctorFaculty")` with storage/cache/prefs/logs strictly isolated under `%LOCALAPPDATA%\ExamProctorFaculty\` (`~/Library/Application Support/ExamProctorFaculty/` on macOS).
     - No privileged service dependencies compiled or installed (`--nofollow-import-to=proctor_agent,proctor_agent_posix,windows_service,posix_daemon,psutil`; Nuitka `--include-module=certifi`).
3. **Zero Disk Secrets, Ticket Launch Flow & Instant Session Eviction**:
   - Student Portal endpoints (`/api/student/portal/*`) strip `entry_password`, `viva_password`, `finish_password`, and `question_sets`.
   - Entering a live exam swaps `examproctor://launch?ticket=...&server=...` into single-use `kiosk_bootstrap_token`, volatile RAM `agent_key`, and incremented `session_epoch` (`POST /api/agent/exchange-ticket`), immediately evicting any superseded session on the next `/api/agent/heartbeat`.
   - LAN/Mobile Hotspot HTTP (`http://192.168.137.1:8473`) is bridged automatically inside `web_shell.py` (`_LocalhostTcpBridge`) to `http://127.0.0.1:<ephemeral_port>` so WebRTC `getUserMedia` works cleanly without self-signed HTTPS certs.
4. **Decoupled Input Hooks, Anti-Flicker Password Guard & Multi-Monitor Curtains (`client_agent/`)**:
   - Low-level input hooks (`WH_KEYBOARD_LL` / `CGEventTap`) execute in dedicated OS threads outside the QtWebEngine UI thread and communicate via `AgentHookBridge` Qt signals, preventing `LowLevelHooksTimeout` unhooking.
   - Viva/Exit modal input transitions suppress redundant `enforce_foreground` flicker while typing/backspacing passcodes inside the exam shell.
   - `MultiMonitorCurtainManager` monitors `screenAdded`/`screenRemoved` to cover every non-primary screen with an always-on-top black widget (ignored cleanly by `_mac_chrome_window_count` / `_mac_ax_cleanup_chrome_windows`).
   - Non-destructive `--self-check` entrypoints verify `certifi/cacert.pem`, image codecs (`png`/`ico`), and `QtWebEngineProcess` resources during both Windows and macOS builds.

---

## Packaging & Implementation Status

| Component | Script / Sources | Output / Status |
|---|---|---|
| **Windows Nuitka + WiX v5** | `scripts/build_windows_nuitka.ps1`, `installer/windows/{Product,Bundle,FacultyProduct,FacultyBundle}.wxs` | **Implemented & Built** (`ExamProctor-x64.msi`, `ExamProctorSetup-x64.exe`, `ExamProctorFaculty-x64.msi`, `ExamProctorFacultySetup-x64.exe` in `release-assets/`) |
| **macOS Nuitka + `pkgbuild`** | `scripts/build_macos_installer.sh`, `installer/macos/{entitlements.plist,component-*.plist,com.examproctor.daemon.plist,scripts/*}`, `client_agent/posix_daemon.py` | **Student + Faculty Scripts & Parity Implemented** (run on macOS host / `macos-latest` CI for `.pkg`/`.dmg` output) |
| **Linux `systemd` Daemon** | `client_agent/posix_daemon.py`, `client_agent/proctor_agent_posix.py` | **Runtime Daemon Implemented** (`.deb`/`.rpm` `nfpm` packaging deferred) |

### Phase Completion Checklist
- [x] **Phase 1**: Retired legacy `.bat`/`.sh`/`.ps1` launchers, `finished*.flag`, ZIP self-deletion, and Chrome/Edge policy tampering; added `logging_setup.py`, `web_shell.py`, and protected process hardening.
- [x] **Phase 2**: Implemented `windows_service.py` (`LocalSystem`), `posix_daemon.py` (`LaunchDaemon` / `systemd`), `app_main.py`, ticket/portal/profile/password APIs, `StudentPortalDashboard.jsx`, and `FacultyBrowserPortal.jsx`.
- [x] **Phase 3 (Windows)**: Built hardened Windows Student + Faculty Nuitka + WiX v5 MSI/Burn installers (`--include-package=certifi`, `--include-qt-plugins=sensible`, stripped `*.debug.pak` and non-English translation bloat, `--self-check`, role-isolated caches/prefs/registry/WXS `<MajorUpgrade AllowSameVersionUpgrades="yes">`, pre-install EULA + Desktop shortcut prompt, zero taskbar freeze on uninstall).
- [x] **Phase 4 (macOS Code & Build Parity)**: Extended `scripts/build_macos_installer.sh`, `.github/workflows/ci.yml`, `web_shell.py`, `proctor_agent_posix.py`, and `posix_daemon.py` to support both Student `.pkg`/`.dmg` and Faculty `.dmg`/`.pkg` with JIT entitlements, inside-out codesigning hooks, `.examproctor` `QFileOpenEvent`, and macOS 15 Local Network guidance *(physical Apple Silicon / Intel host build + TCC QA pending on Mac laptop)*.
