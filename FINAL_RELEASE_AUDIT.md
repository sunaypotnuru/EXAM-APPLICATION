# ExamProctor v2 — Release Audit & Laptop QA Guide

**Repository:** `https://github.com/sunaypotnuru/EXAM-APPLICATION.git` (`main`)  
**Default Server Port:** `8473` (`HOST_PORT=8473` → container `8000`; LAN/Mobile Hotspot default: `http://192.168.137.1:8473`)  
**Status:** Windows x64 Student & Faculty builds complete (`build_windows_nuitka.ps1`); Docker server updated; macOS Student & Faculty build/code parity implemented ([MAC_HANDOFF_GUIDE.md](MAC_HANDOFF_GUIDE.md)). Ready for full Windows Student & Faculty testing.

---

## 1. Transition Summary (v1 → v2)

| Dimension | Legacy v1 | Current v2 Architecture |
|---|---|---|
| **Client Distribution** | Per-student `.zip` with `.bat`/`.sh`/`.ps1` scripts | Native installers: `ExamProctorSetup-x64.exe` / `.msi` (Student) & `ExamProctorFacultySetup-x64.exe` / `.msi` (Faculty) on Windows; Student `.pkg`/`.dmg` + Faculty `.dmg`/`.pkg` on macOS |
| **Browser Engine** | External Chrome (`--kiosk`) + Registry/plist policy writes | Embedded `PySide6-WebEngine`: `ExamProctor/2.0` (`ExamProctorStudent` persistent Portal profile → ephemeral RAM-only locked exam profile); `ExamProctorFaculty/2.0` unlocked Command Center |
| **External Browsers** | Treated as kiosk shell via Chrome policy overrides | Restricted strictly to Authentication, Portal Read-Only Overview/Profile, & Post-Login Download Gate (zero Chrome/Edge policy tampering; closed during active exams) |
| **Recovery** | Standalone scripts & `finished*.flag` | Privileged `ExamProctorService` (`LocalSystem`) / `com.examproctor.daemon` (`LaunchDaemon`), atomic `recovery_checkpoint.json`, `ExamProctor --restore`, & `examproctor://restore` |
| **Legacy Routes** | Served `.zip` / `.bat` / `.ps1` / `.sh` payloads | Return `HTTP 410 Gone` (`401` when unauthenticated on student routes) |

---

## 2. Hardening & Audit Fixes Applied

1. **Pre-Install Setup Wizard, Branding Consistency & Clean Uninstall (`installer/windows/*.wxs`, `client_agent/`)**:
   - WiX Burn EXE (`ExamProctorSetup-x64.exe` / `ExamProctorFacultySetup-x64.exe`) presents Privacy/EULA acceptance and Desktop shortcut consent **before installation begins**, carries unified `ExamProctor.ico` branding in installers and ARP/Control Panel uninstaller, and cleanly deduplicates Desktop shortcuts without causing taskbar/Explorer freezes on uninstall.
   - `FILE_FLAG_FIRST_PIPE_INSTANCE` hardening on `windows_service.py` named pipe server + clean `DestroyWindow` / `UnregisterClassW` session-watcher teardown in `proctor_agent.py`.
2. **UI/UX, Alert Clarity & Anti-Flicker Stabilization (`frontend/`, `client_agent/`)**:
   - Synchronized native window titlebar (`ExamProctor` / `ExamProctor Faculty`) with live portal/exam state, plus soft radial blue-to-white blended split login layout.
   - **Alert Separation**: Zero-point blocked-key notifications appear as clean warnings in the **bottom-left**, while critical anomalies (including explicit causes such as camera disabled/disconnected) and invigilator warnings render prominently in the **top-right** (`StudentApp.jsx`, `StudentView.jsx`, `StudentMCQView.jsx`).
   - Fixed desktop/window focus flickering during Pause-for-Viva, Exit Exam modals, and Backspace passcode edits (`proctor_agent.py` focus suppression), plus server clock-skew-aware timers, terminal `Ctrl+Enter`/`Ctrl+D/U/K/W/L` usability, and automatic webcam retry/reattach (`WebcamCapture.jsx`).
3. **Concurrent Session Eviction & Portal Hardening (`backend/`, `frontend/src/components/Faculty/`)**:
   - `session_epoch` tracking in `exchange_launch_ticket`, `reset_session`, and `/api/agent/heartbeat` evicts stale sessions cleanly; locked `logout()` checks native shell exit errors safely.
   - Added `Modal` `closeDisabled` guards across Faculty/Admin dialogs during async submits, hidden `<iframe>` slip printing fallback when popups are blocked, strict non-empty student full-name validation, and live socket refresh hardening.
4. **Full macOS Student & Faculty Parity (`scripts/build_macos_installer.sh`, `installer/macos/*`, `client_agent/proctor_agent_posix.py`, `client_agent/posix_daemon.py`, `web_shell.py`, `.github/workflows/ci.yml`)**:
   - `build_macos_installer.sh` compiles both Student (`ExamProctor-*.pkg`/`.dmg`, `.pkg`-first download & `.pkg`-only `.dmg`) and Faculty (`ExamProctorFaculty-*.dmg`/`.pkg`), complete with JIT/camera/mic entitlements, non-relocatable component plists, `.examproctor` `QFileOpenEvent` support, `--use-mock-keychain`, multi-monitor curtain AX exclusion, and macOS 15 Local Network guidance. CI builds both Apple Silicon (`macos-latest` / `arm64`) and Intel (`macos-15-intel` / `x86_64`), and `/api/kiosk/installer/{macos,faculty-macos}?arch={arm64,x86_64}` serves the matching installer (`--include-module=certifi` used in Nuitka builds; override server URL via `ExamProctorSetup-x64.exe SERVER_URL=...` or `--server ...`).

*(Note on Windows SmartScreen: unsigned internal builds show the SmartScreen warning on first download until signed with an OV/EV Authenticode or Azure Trusted Signing certificate; click **More info → Run anyway** for local lab installs.)*

---

## 3. Pre-QA Checks Before Testing on Windows & Mac Laptops

1. **Update Host Firewall Rule for Port `8473`**:
   - Right-click `open_server_firewall.bat` → **Run as administrator** so Windows Defender Firewall allows inbound TCP `8473` across Private/Public profiles (Mobile Hotspot).
2. **Supabase Schema Migration** (run once in Supabase SQL Editor when using Supabase backend):
   ```sql
   ALTER TABLE IF EXISTS public.academic_students
       ADD COLUMN IF NOT EXISTS profile_pic_b64 TEXT NOT NULL DEFAULT '';

   NOTIFY pgrst, 'reload schema';
   ```
3. **Windows Mobile Hotspot QA (`http://<host-ip>:8473`, typically `192.168.137.1:8473`)**:
   - On Laptop #2 (External Chrome/Edge): confirm login pages (`/`, `/faculty`) show **zero** download links before sign-in; after sign-in, inspect Portal tabs and download `ExamProctorSetup-x64.exe` (Student) and `ExamProctorFacultySetup-x64.exe` (Faculty).
   - Install both apps side-by-side; verify Privacy/EULA & Desktop shortcut prompts appear inside the setup wizard before installation; verify custom `ExamProctor.ico` branding and zero taskbar freeze on uninstall.
   - Run full Student end-to-end exam (`Start Exam` → kiosk transition → blackout curtains → zero-point blocked keys at bottom-left vs anomaly/camera warnings at top-right → Pause for Viva typing/Backspace with zero flicker → webcam → submit with `finish_password` → automatic desktop restore) and kill-process crash recovery (`ExamProctorService` restores within ~2s).
   - Run `ExamProctorFaculty` desktop app and verify live monitoring, unlock/extend, password display, slip printing, and ZIP export without any workstation lockdown.
4. **macOS QA**:
   - Follow [MAC_HANDOFF_GUIDE.md](MAC_HANDOFF_GUIDE.md) to build and test both Student `.pkg` and Faculty `.dmg`/`.pkg` on Apple Silicon / Intel Macs.
