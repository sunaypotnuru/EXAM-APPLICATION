# ExamProctor v2

> **High-Security, Cross-Platform Native Desktop Laboratory, SQL, and MCQ Examination Platform**  
> Native desktop applications (`ExamProctor.exe` / `ExamProctor.app` for Students; `ExamProctorFaculty.exe` / `ExamProctor Faculty.app` for Faculty) backed by privileged crash-recovery daemons (`ExamProctorService` on Windows / `com.examproctor.daemon` LaunchDaemon on macOS / `systemd` daemon on Linux). Smartphones and tablets are blocked at the portal, API, and WebSocket layers.

---

## 1. Project Overview

**ExamProctor** is a Bring-Your-Own-Device (BYOD) university examination platform designed for proctored programming, database, and objective assessments. In **v2**, students and faculty install clean native desktop applications (`ExamProctorSetup-x64.exe` / `.msi` & `ExamProctorFacultySetup-x64.exe` / `.msi` on Windows; `.dmg` / `.pkg` on macOS) instead of downloading `.bat`/`.sh` scripts or tampering with Google Chrome / Edge policies:

- **External Browsers Restricted to Authentication + Download Gate**: Chrome, Edge, Firefox, and Safari allow students and faculty to sign in, review schedules/results/profiles, change passwords, and download the official desktop installers, while live exams and faculty proctoring run strictly inside the native desktop runtimes.
- **Native Embedded Kiosk Shell (`ExamProctor`)**: Built with `PySide6-WebEngine`, custom synchronized native titlebar, strict same-origin `QWebEngineUrlRequestInterceptor`, disabled DevTools/popups, blocked Paste while preserving `Ctrl+C` terminal interrupts, dynamic multi-monitor black curtains, and strict process blocking during locked exams. Student Portal mode (`"ExamProctorStudent"`) uses a persistent isolated profile so login persists across restarts, then swaps cleanly to an ephemeral RAM-only profile (`NoCache`, `NoPersistentCookies`) during locked exams (`window.ExamProctorShell.startExamSession()` / `finishExamSession()`).
- **Student Exam Portal (`/`)**: Sign-in (`POST /api/student/portal-login`) with Live, Upcoming, and Completed examinations (`GET /api/student/portal/exams`), self-service profile picture upload and password change (`POST /api/student/portal/profile`, `POST /api/student/portal/change-password`), in-app **System Check** (`isStudentNative` only), and seamless handoff via single-use 60s launch tickets (`examproctor://launch?ticket=...&server=...`). Zero-point blocked-key notifications appear at the bottom-left while critical point-scoring anomaly alerts and invigilator warnings appear at the top-right.
- **Faculty Command Center (`ExamProctorFaculty` / `ExamProctor Faculty.app` + `/faculty` Browser Portal)**: Role-scoped browser portal (Download Gate, Overview KPIs, read-only Live/Draft/Completed slot browser, Profile & Password management) paired with the zero-lockdown **ExamProctor Faculty** desktop application for slot/paper authoring, live anomaly radar, remote lock/unlock/extend, code & SQL grading, and ZIP evidence exports.
- **Polyglot & Multi-SQL Sandbox**: Server-side isolated execution across **13 languages** + **SQLite / MySQL / PostgreSQL** + interactive `xterm.js` terminal + bundled Monaco Editor.
- **Crash & Reboot Recovery**: Privileged OS daemons maintain atomic checkpoints (`recovery_checkpoint.json`), monitor orphan PIDs, and restore workstation policies automatically on crash, power loss, uninstall (`--uninstall-restore`), or `--restore`.

---

## 2. Architecture & Port Map

```text
Student Laptop (Native ExamProctor App + OS Recovery Daemon)
   ├── Windows: ExamProctorSetup-x64.exe / .msi -> ExamProctor.exe + ExamProctorService (LocalSystem)
   ├── macOS:   ExamProctor-*.pkg (Student + LaunchDaemon) & ExamProctorFaculty-*.dmg/.pkg (Faculty)
   └── Faculty: ExamProctorFacultySetup-x64.exe / .msi & ExamProctor Faculty.app (full Command Center)
                + Browser Portal at http://<server>:8473/faculty (LAN/Hotspot default: http://192.168.137.1:8473)
         │
         ▼ HTTP / WebSocket (HOST_PORT default: 8473 -> Container Port: 8000)
Docker Compose Stack (examproctor)
   ├── exam-server     (FastAPI + React dist + Polyglot Sandbox w/ CAP_NET_ADMIN iptables isolation)
   ├── exam-mysql      (MariaDB 11.4 LTS, internal only — port 3306)
   └── exam-postgres   (PostgreSQL 16 Alpine, internal only — port 5432, default DB: examlab)
```

---

## 3. Quick Start & Building Native Installers

### A. Docker Production / Lab Server Setup

1. Copy `.env.example` to `.env` and configure `APP_SECRET_KEY`, `EXAM_HMAC_SECRET`, `SUPER_ADMIN_EMAIL`, `SUPER_ADMIN_PASSWORD`, `MYSQL_ROOT_PASSWORD`, `POSTGRES_PASSWORD`, and `DB_BACKEND` (`auto`, `supabase`, or `sqlite`).
2. Build and launch the stack:
   ```bash
   docker compose up -d --build
   ```
   Admin helpers: `quick_deploy.bat`, `open_server_firewall.bat` (run as Administrator for LAN/Hotspot port `8473`), `pre_exam_check.bat`, `stop_server.bat`, `stop_server.sh`.
3. Access the portals (default port `8473`):
   - **Student Portal**: `http://localhost:8473/` (or `http://<server-ip>:8473/` over LAN/Hotspot — external browsers sign in first and access schedules/profile + the Download Gate; exams run inside `ExamProctor` Desktop)
   - **Faculty Portal**: `http://localhost:8473/faculty` (external browsers verify credentials, browse read-only slot summaries & change password, and download `ExamProctorFacultySetup-x64.exe`; `ExamProctorFaculty.exe` opens full Faculty Command Center)
   - **Self-Recovery Portal**: `http://localhost:8473/unlock` (`examproctor://restore` / `ExamProctor --restore`)

### B. Building Windows & macOS Installers (`release-assets/`)

- **Windows (`ExamProctor-x64.msi`, `ExamProctorSetup-x64.exe`, `ExamProctorFaculty-x64.msi`, `ExamProctorFacultySetup-x64.exe`)**:
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\build_windows_nuitka.ps1 -Version "1.0.0"
  ```
- **Server URL Resolution Order**: `EXAMPROCTOR_DEFAULT_SERVER` env → `prefs.json` (`%LOCALAPPDATA%\ExamProctor*\prefs.json` or `~/Library/Application Support/ExamProctor*/prefs.json`) → OS admin config (`HKLM`/`HKCU\SOFTWARE\ExamProctor*\ServerUrl` or `/Library/Application Support/ExamProctor*/config.json`) → `_build_config.DEFAULT_SERVER_URL` → `http://192.168.137.1:8473`. Override with `--server <url>` or Windows `SERVER_URL=<url>`.
- **Windows SmartScreen / macOS Gatekeeper (Unsigned QA Builds)**: On unsigned lab builds, click **More info → Run anyway** on Windows SmartScreen, or **System Settings → Privacy & Security → Open Anyway** (and `xattr -cr /Applications/ExamProctor*.app`) on macOS.
- **macOS (`arm64` Apple Silicon + `x86_64` Intel — see [MAC_HANDOFF_GUIDE.md](MAC_HANDOFF_GUIDE.md))**:
  ```bash
  VERSION="1.0.0" BUILD_TARGET=all bash ./scripts/build_macos_installer.sh
  ```
  *(CI builds both `macos-latest` (`arm64`) and `macos-15-intel` (`x86_64`), and `/api/kiosk/installer/{macos,faculty-macos}?arch={arm64,x86_64}` serves the matching architecture. Linux `.deb`/`.rpm` packaging is not yet scripted in `scripts/`; `client_agent/posix_daemon.py` provides `systemd` recovery support.)*

---

## 4. Maintenance & Data Management

- **Backups**: `python scripts/backup_exam_data.py` (or `backup_exam_data.bat`) saves SQLite, workspace `/app/data`, MySQL dump, and PostgreSQL dump into `backups/<timestamp>/`.
- **Database Reset (Preserving Super Admin)**: `python clear_database.py` (interactive `CONFIRM` prompt; pass `--dry-run` to inspect counts) or `clear_database.bat`.
- **Old Evidence Archival & Pruning**: `cleanup_old_data.bat`.
- **GPU Setup**: See [docs/GPU_SETUP_GUIDE.md](docs/GPU_SETUP_GUIDE.md) for optional NVIDIA GPU Docker acceleration.

---

## 5. Local Development & Running Tests

### Frontend (React + Vite + oxlint)
```bash
cd frontend
npm ci --legacy-peer-deps
npm run lint
npm run build
```

### Backend & Agent Test Suite (`pytest`)
Run the full host suite against an isolated temporary SQLite database (managed automatically by `tests/conftest.py`):
```bash
python -m pytest tests -q
```
Run the full Docker container verification suite (including Linux privilege-drop, egress firewall, and runtime library verification) inside the running `exam-server` container:
```bash
docker exec -e TMPDIR=/app/data/pytest_tmp -e TEST_BASE_URL=http://localhost:8000 exam-server \
  python3 -m pytest /app/tests --ignore=/app/tests/test_client_agent_and_scripts.py --ignore=/app/tests/test_electron_packager.py -q
```
