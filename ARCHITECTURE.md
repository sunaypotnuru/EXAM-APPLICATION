# ExamProctor — Technical Architecture & System Reference

---

## Table of Contents

1. [System Topology & Container Architecture](#1-system-topology--container-architecture)
2. [Backend Architecture (`backend/`)](#2-backend-architecture-backend)
3. [Polyglot Execution Sandbox & Kernel Network Isolation](#3-polyglot-execution-sandbox--kernel-network-isolation)
4. [Native Desktop Shells & Privileged Recovery Daemons (`client_agent/`)](#4-native-desktop-shells--privileged-recovery-daemons-client_agent)
5. [Security Model, Proctoring Policies & Failsafe Architecture](#5-security-model-proctoring-policies--failsafe-architecture)
6. [Frontend React SPA Architecture (`frontend/`)](#6-frontend-react-spa-architecture-frontend)
7. [Database Schema & Indexing (`supabase_schema.sql`)](#7-database-schema--indexing-supabase_schemaSql)
8. [HTTP & WebSocket API Reference](#8-http--websocket-api-reference)
9. [Native Installer Packaging & CI/CD Workflows](#9-native-installer-packaging--cicd-workflows)

---

## 1. System Topology & Container Architecture

ExamProctor uses a client-server architecture designed to operate reliably over institutional LANs, Wi-Fi networks, or mobile hotspots without requiring external internet CDNs at exam time:

```text
+------------------------------------------------------------------------------+
|  Student / Faculty Workstation (Windows x64 | macOS Apple Silicon & Intel)   |
|                                                                              |
|  Student App:  ExamProctor.exe / ExamProctor.app                             |
|    - Embedded PySide6 QtWebEngine (ExamProctor/2.0)                          |
|    - QWebChannel bridge (window.ExamProctorShell)                            |
|    - Persistent Portal profile -> Ephemeral RAM-only Exam profile            |
|    - Low-level input & foreground hooks (WH_KEYBOARD_LL / CGEventTap)        |
|    - Privileged Daemon: ExamProctorService (LocalSystem) / LaunchDaemon      |
|                                                                              |
|  Faculty App:  ExamProctorFaculty.exe / ExamProctor Faculty.app              |
|    - Zero-lockdown Command Center (ExamProctorFaculty/2.0)                   |
|    - Isolated WebEngine storage & config; no privileged service/hooks        |
+---------------------------------------+--------------------------------------+
                                        |
                                        | HTTP / WebSocket (HOST_PORT: 8473 -> Container: 8000)
                                        | (WebEngine loopback TCP proxy bridges LAN HTTP -> 127.0.0.1 for WebRTC)
                                        v
+------------------------------------------------------------------------------+
|  Docker Compose Stack (`examproctor`, docker-compose.yml)                    |
|                                                                              |
|  [exam-server] (examproctor-cloud:v1)                                        |
|    - FastAPI + Uvicorn (HTTP/WS, 8000) + Pre-built Vite/React bundle         |
|    - 16-Language Targets (GCC, G++, Java 17, Node/TS, Go, Rust, PHP, etc. + HTML/CSS/React) |
|    - Polyglot Sandbox: Per-student POSIX UIDs (200000..249999) via setuid()  |
|    - Egress Firewall: docker-entrypoint.sh iptables rules (CAP_NET_ADMIN)    |
|    - Optional GPU Pass-through: docker-compose.gpu.yml (CUDA / PyTorch / TF) |
|                                                                              |
|  [exam-mysql] (mariadb:11.4, internal network only, port 3306)               |
|  [exam-postgres] (postgres:16.14-alpine, internal network only, port 5432)   |
+---------------------------------------+--------------------------------------+
                                        |
                                        v
+------------------------------------------------------------------------------+
|  Persistence Layer (`backend/database.py`)                                   |
|    - Supabase PostgREST / PostgreSQL (production multi-slot persistence)     |
|    - Local SQLite (`local_exam_store_v7.sqlite3`) via identical schema       |
+------------------------------------------------------------------------------+
```

### Container Services (`docker-compose.yml` & `Dockerfile`)

1. **`exam-server`** (`python:3.12.8-slim-bookworm`, multi-stage build with `node:22.18.0-bookworm-slim` frontend stage):
   * Serves API routes (`/api/*`), WebSockets (`/ws/*`), native installer payloads (`release-assets/`), emergency recovery scripts (`scripts/`), and the static React SPA (`/app/frontend/dist`).
   * Configured with `CAP_NET_ADMIN` (for `iptables` sandbox egress locking), `no-new-privileges:true`, `nofile` ulimit `65536`, `3.0` CPUs / `6G` RAM (upgraded to `4.0` CPUs / `8G` RAM / `2gb` `/dev/shm` under `docker-compose.gpu.yml`), and a `/tmp` `tmpfs` (`1G`, `noexec,nosuid,nodev`).
   * Bootstrapped by `tini` + `docker-entrypoint.sh`, which enforces kernel egress rules, registers NVIDIA/WSL2 CUDA libraries (`/etc/ld.so.conf.d/01-nvidia-runtime.conf`), and restricts permissions across `/app/backend`, `/app/data`, and `/app/scripts`.
2. **`exam-mysql`** (`mariadb:11.4`):
   * Dedicated MySQL-compatible sandbox database server for candidate SQL assessments and interactive SQL shells (`max-connections=800`, `max-statement-time=60s`, `utf8mb4`, `lower-case-table-names=1`). Never exposed outside Docker network.
3. **`exam-postgres`** (`postgres:16.14-alpine`):
   * Dedicated PostgreSQL 16 sandbox database server (`max_connections=600`, `statement_timeout=60000ms`, default DB `examlab`). Never exposed outside Docker network.

---

## 2. Backend Architecture (`backend/`)

The backend separates HTTP/WebSocket transport (`main.py`), domain logic (`exam_service.py`), storage (`database.py`), security (`security.py`), and execution/grading helpers into focused modules:

| Module | Responsibility |
|---|---|
| **`backend/config.py`** | Loads `.env` and `backend/.env`, resolves `PROJECT_ROOT`, `DATA_DIR`, `REACT_DIST_DIR`, `CLIENT_AGENT_DIR`, ephemeral secrets, database selection (`DB_BACKEND`), concurrency caps, timeout bounds, and strict HTTP proxy settings. |
| **`backend/main.py`** | FastAPI entrypoint defining middleware (`_SelectiveGZipMiddleware`, CORS, strict proxy HTTPS redirect, DDoS token-bucket flood shield `TokenBucketShield`, `_DownloadGuard`, `_WsConnectionGuard`), Pydantic request models, REST routes, WebSocket handlers, native installer serving, and emergency `.bat`/`.sh` script routes. |
| **`backend/main_state.py`** | Shared mutable server runtime state (`BOOT_TIME`, in-memory presence/WebSocket registry `presence`) tracking connected candidates, heartbeats, active epochs, and live faculty monitors. |
| **`backend/exam_service.py`** | Core domain engine (`service` singleton): slot lifecycle state machine (`DRAFT` → `LAUNCHED` → `COMPLETED`), candidate enrollment, portal authentication, single-use launch tickets, `session_epoch` eviction, server-authoritative timers (with viva pause and per-student extensions), telemetry event rules (`EVENT_RULES`) & weighted auto-lock, auto-submission/unsubmit, MCQ shuffling & evaluation, and audit logging. |
| **`backend/database.py`** | Thread-safe repository interface (`repo`) implemented identically by `SupabaseBackend` (pooled `httpx` PostgREST client with retry logic, `PGRST204` missing-column fallback, `ReadTimeout` non-idempotent POST protection, and explicit HTTP error propagation) and `SQLiteBackend` (runtime translator for `supabase_schema.sql` with boolean/JSON column round-tripping and write locks). Chosen deterministically at startup—zero split-brain fallback. |
| **`backend/security.py`** | Password hashing (`PBKDF2-SHA256`, default 120,000 iterations), NIST SP 800-63B password validation (`validate_password_strength`), HMAC-SHA256 token signing/verification (`sign_token`, `verify_token`), per-candidate `agent_key`, sliding-window `RateLimiter`, `AccountLockout`, `TokenBucketShield`, upload checks, mobile UA rejection (`is_mobile_user_agent`), and desktop shell detection (`is_native_examproctor_runtime`). |
| **`backend/events.py`** | Async pub/sub hub (`hub`) routing live WebSocket events (candidate status changes, anomaly alerts, lock/unlock/extend/evacuate commands, broadcast messages) between backend worker threads and FastAPI async loops. |
| **`backend/polyglot_sandbox.py`** | Isolated compilation, batch execution, unit test runner, and interactive PTY/pipe execution across 13 executable/SQL targets + 3 web preview targets (`html`, `css`, `react`) + per-student UID management (`200000+`). |
| **`backend/sandbox_hooks/sitecustomize.py`** | Python interpreter hook injected cleanly into student code runs (configuring Matplotlib non-interactive cache `/opt/uai_mpl_cache` and GPU memory growth limits without exposing server internals). |
| **`backend/sql_engines.py`** | Isolated schema provisioning, query execution, reset, and multi-engine adapters for SQLite, MariaDB/MySQL, and PostgreSQL (`DIALECT_LABELS`), isolating each candidate inside per-slot/per-roll databases/schemas. |
| **`backend/grading.py`** | Output normalization & comparison (`output_matches`), test case sanitization (`sanitize_test_cases` stripping hidden test outputs from student APIs), and code similarity analysis (`similarity_report`). |
| **`backend/evidence_packager.py`** | Creates and verifies deterministic HMAC-SHA256 sealed ZIP evidence bundles containing candidate source drafts, snapshots, telemetry, MCQ responses, and verification manifests (`package_draft_files`, `verify_and_unpack`). |
| **`backend/snapshot_manager.py`** | Manages periodic code snapshots (`code_snapshots`) and binary/plot workspace artifacts (`student/artifacts`) produced during code execution. |
| **`backend/gpu_config.py`** | Probes NVIDIA GPU hardware (`nvidia-smi`), enforces concurrent GPU job quotas (`MAX_CONCURRENT_GPU_JOBS`), and exports per-process memory caps (`GPU_MEMORY_LIMIT_MB`, `TF_FORCE_GPU_ALLOW_GROWTH`, `PYTORCH_CUDA_ALLOC_CONF`). |
| **`backend/seed_content.py`** | Built-in template question sets (`DEMO_SETS`, `GENERIC_SET_TEMPLATE`) used when initializing or seeding sample slots cleanly. |

---

## 3. Polyglot Execution Sandbox & Kernel Network Isolation

### Supported Language & Execution Targets (16 Total: 13 Sandbox Runtimes + 3 Live Preview Targets)

Configured across `Dockerfile`, `backend/polyglot_sandbox.py`, and `frontend/src/components/Student/WebviewPreview.jsx`:

| Language / Runtime | Container Toolchain / Engine | Compilation / Execution Characteristics |
|---|---|---|
| **Python 3** | Python 3.12.8 + `requirements.txt` scientific/ML stack | Direct execution; includes NumPy, Pandas, SciPy, SymPy, Matplotlib, Seaborn, Scikit-learn, TensorFlow (CUDA 12/CPU), PyTorch + torchvision/torchaudio (CUDA 13/CPU), OpenCV, Pillow, NetworkX, Flask, BeautifulSoup4, Requests, PyMySQL, psycopg2. |
| **C / C++** | GCC 12 / G++ (`stdc++.h` precompiled header at `/opt/uai_pch/bits`) | Compiled via `gcc`/`g++ -std=gnu++20` with bounded compilation semaphore (`_compile_sem`). |
| **Java** | OpenJDK 17 (`openjdk-17-jdk-headless`) | `javac` compilation + `java` execution with heap caps. |
| **JavaScript / TypeScript** | Node.js + TypeScript 5 (`tsc` + `@types/node@20`) | Direct Node execution / `tsc` transpilation to ES/CommonJS. |
| **Go / Rust / PHP / Ruby / R / Bash** | `golang-go`, `rustc`, `php-cli`, `ruby`, `r-base-core`, `/bin/bash` | Compiled or interpreted inside per-student working directory with bounded output size (`MAX_OUTPUT_BYTES`) and CPU/wall-clock limits. |
| **SQL** | `sqlite3`, `mariadb-client`, `postgresql-client-16` | Candidate queries execute inside isolated candidate-scoped schemas/databases in `exam-mysql`, `exam-postgres`, or ephemeral SQLite files. |
| **HTML5 / CSS3 / React (JSX/TSX)** | Built-in client sandbox (`iframe sandbox="allow-scripts allow-modals"` + local `@babel/standalone`) | Real-time browser preview pane for frontend/web labs with zero `allow-same-origin` privilege; reported natively in `GET /api/faculty/system` health checks. |

### Four-Layer Sandbox Isolation

1. **Dynamic Unprivileged UID Allocation (POSIX / Docker):** Every student receives a deterministic private UNIX UID (`200000`–`249999`), persisted across runs so students cannot read or tamper with peer workspaces, and kernel `RLIMIT_NPROC` prevents fork bombs from starving the host or container.
2. **Process-Group Resource Caps (`RLIMIT_*`):** Separate semaphores govern heavy compilation (`_compile_sem`), batch runs (`_sem`), interactive PTY terminal sessions (`_interactive_sem`), and GPU jobs (`_gpu_sem`). Programs run inside dedicated process groups (`setsid()`) for guaranteed tree termination on timeout or WebSocket disconnect.
3. **Environment Scrubbing:** Child processes receive minimal sanitized environments stripped of `.env`, database credentials, `APP_SECRET_KEY`, and `EXAM_HMAC_SECRET`.
4. **Kernel Egress Firewall (`docker-entrypoint.sh`):** When running with `CAP_NET_ADMIN`, `docker-entrypoint.sh` configures an `iptables` `UAI_SANDBOX` chain matching `-m owner --uid-owner 200000-249999`:
   * **Allowed:** Loopback non-8000 traffic and resolved IPs/ports for `exam-mysql:3306` and `exam-postgres:5432`.
   * **Blocked:** All internet access, local LAN access, loopback port `8000` (the exam server API itself), and IPv6 traffic for sandbox UIDs (`ip6tables`).

---

## 4. Native Desktop Shells & Privileged Recovery Daemons (`client_agent/`)

### Runtime Entrypoints & Process Model

* **`client_agent/app_main.py`:** Unified application entrypoint handling CLI flags (`--faculty`, `--restore`, `--uninstall-restore`, `--server`, `--self-check`, `--launch-uri`), deep-link parsing (`examproctor://launch?...` / `examproctor://restore`), `.examproctor` JSON launchfile loading, IPC single-instance activation (`QLocalServer`/`QLocalSocket`), and offline watchdog supervision.
* **`client_agent/web_shell.py`:** Hardened embedded Chromium shell (`PySide6` `QMainWindow` + `QWebEngineView` + `QWebChannel` `NativeProctorBridge`):
  * **Ephemeral Student Profile & Startup Fullscreen:** Student desktop sessions run exclusively with ephemeral RAM-only `QWebEngineProfile` storage (`NoCache`, `NoPersistentCookies`, paired with `sessionStorage` in Chrome/SPA) so closing and reopening always requires fresh credential entry; desktop shells default to maximized/fullscreen on startup. Faculty uses isolated `ExamProctorFaculty` storage (`%LOCALAPPDATA%\ExamProctorFaculty` / `~/Library/Application Support/ExamProctorFaculty`).
  * **Hardware MAC Telemetry (`X-Device-MAC`):** Both `ExamRequestInterceptor` and `proctor_agent` / `proctor_agent_posix` inject the workstation's primary physical MAC address header so NAT/Docker proxy IPs never obscure device identity.
  * **LAN HTTP WebRTC Proxy (`_LocalhostTcpBridge`):** Translates non-TLS LAN origins (`http://10.x.x.x:8473`, `http://192.168.137.1:8473`) transparently to `http://127.0.0.1:<ephemeral_port>` inside Chromium so camera/microphone `getUserMedia()` succeeds on LAN exam networks without self-signed certificates.
  * **Strict Request Interceptor (`ExamRequestInterceptor`):** Blocks navigation away from the exam origin and strips unauthorized file/DevTools/external URL requests during locked sessions.
  * **Shortcut & UI Hardening:** Application-level `QShortcut` guards block Refresh/DevTools/Close/Paste shortcuts during locked exams (preserving terminal `Ctrl+C`), while `MultiMonitorCurtainManager` monitors `screenAdded`/`screenRemoved` to render borderless level-`1000` black curtains over every non-primary display.
  * **OS Permission Pre-Flight Bridge (`checkPermissions`, `requestPermission`):** Probes Windows Privacy ConsentStore (`webcam`/`microphone`) and macOS TCC (`Accessibility`, `Input Monitoring`, `Screen Recording`, `Camera`, `Microphone`) before exam entry so OS prompts never interrupt an active session.
  * **macOS Apple Silicon & AppKit Kiosk Hardening:** Dedicated `--disable-gpu-rasterization` software compositing fallback support, macOS notch `safeAreaInsets.top` layout offsets (`_sync_mac_notch_margin`), AppKit `NSWindow` level `1000` (`> NSMainMenuWindowLevel`) + `setStyleMask(0)` + `NSApplicationPresentation` (`HideDock | HideMenuBar | DisableAppleMenu | DisableProcessSwitching | DisableForceQuit | DisableSessionTermination | DisableHideApplication`), and dynamic reassertion timer (`_mac_kiosk_timer`) preventing Space switching or menu bar hover leaks.

### Platform Lockdown & Recovery Watchdogs

| Component | Platform & Mechanism | Responsibilities |
|---|---|---|
| **`client_agent/proctor_agent.py`** | Windows (`ctypes` Win32 + WMI + WinRT + Registry) | Detached `WH_KEYBOARD_LL` hook thread (`GetMessageW` decoupled from UI thread), background forbidden-app termination (external browsers, AI assistants/IDEs, remote-desktop/screen-capture tools), foreground app window capture on violation, `Shell_TrayWnd` taskbar/Explorer policies, Windows Bluetooth radio suppression & speaker fallback, Precision Touchpad / ELAN / Synaptics / ALPS / ASUS multi-finger swipe/tap suppression (preserving cursor pointer/click), Accessibility (`FilterKeys`/`StickyKeys`/`ToggleKeys`) suppression, VM detection, secondary display monitoring, `X-Device-MAC` heartbeat & reconnect telemetry, **5-minute (300s)** server-offline auto-restore failsafe, and atomic policy cleanup (`_restore_system_policies`) + `explorer.exe` recovery. |
| **`client_agent/windows_service.py`** | Windows `LocalSystem` Service (`ExamProctorService`) | Named Pipe server (`\\.\pipe\ExamProctorDaemon` with `FILE_FLAG_FIRST_PIPE_INSTANCE` and caller executable verification in `Program Files\ExamProctor`), manages `recovery_checkpoint.json` & `touchpad_lock_backup.json`, executes `PRECLEAN_SERVICES`, `ENTER_EXAM_LOCK`, `HEARTBEAT_PING`, and `RESTORE_ALL` commands across local (`S-1-5-21-*`) and Entra ID (`S-1-12-1-*`) user hives, detects hung/crashed `ExamProctor.exe` PIDs, and restores OS state automatically on crash or boot. |
| **`client_agent/proctor_agent_posix.py`** | macOS & Linux (`CGEventTap` / X11 / Wayland) | Detached `CGEventTap` + `CFRunLoopRun` hook thread blocking `Cmd+Tab`, `Cmd+Space`, `Mission Control`, `Cmd+Q/H/M`, and top-bezel cursor hovers; foreground app capture; `preclean_posix()` terminating regular non-allowed macOS `.app` bundles; `defaults` snapshot-before-write backup (`dock_state.json`, `bt_state.json`, `volume_state.json`); Bluetooth permission & radio suppression; speaker volume unmute fallback; multi-finger trackpad & Magic Mouse swipe/pinch suppression; MacBook notch detection; `X-Device-MAC` heartbeat telemetry; **5-minute (300s)** server-offline failsafe; and atomic Dock/Trackpad/WindowManager/Hotkeys/BT/Audio restoration (`restore_posix_dock_state`). |
| **`client_agent/posix_daemon.py`** | macOS `LaunchDaemon` (`com.examproctor.daemon`) / Linux `systemd` | Unix domain socket (`/var/run/examproctor.sock`) with caller binary path validation (`proc_pidpath`), checkpoint persistence (`recovery_checkpoint.json`), active console-user session awareness (`gui/<uid>` checks so backups aren't discarded before Aqua login), and crash/reboot auto-restoration. |
| **`scripts/ExamProctor_Restore_Windows.bat` & `scripts/ExamProctor_Restore_macOS.sh`** | Standalone Emergency Recovery | Self-contained offline OS recovery scripts downloadable directly from `/api/kiosk/restore-script/{windows,macos}` and the Student Portal / Unlock UI; replays saved `touchpad_lock_backup.json` / `dock_state.json` / `bt_state.json` / `volume_state.json` snapshots (plus vendor touchpad, Entra ID SIDs, firewall rule preservation, Magic Mouse & WindowManager tiling cleanup) to restore full workstation control even if the native client or daemon was removed or crashed. |

---

## 5. Security Model, Proctoring Policies & Failsafe Architecture

### Authentication, Sessions & Rate Limiting

* **Role Separation (`backend/security.py` & `backend/exam_service.py`):** Distinct signed HMAC tokens across 5 administrative/staff roles (`SUPER_ADMIN`, `DEAN`, `EXAM_DEPT`, `FACULTY`, `INVIGILATOR`) plus `STUDENT` and `student_portal` scopes. `FACULTY` owners can publish **Marks Only**, whereas releasing **Marks & Transcripts** (slot-wide or per-student) is restricted to `SUPER_ADMIN`, `DEAN`, `EXAM_DEPT`, or faculty explicitly granted `can_publish_transcripts` by Admin.
* **Single-Session & `session_epoch` Enforcement:** Student portal login and exam ticket exchange increment `session_epoch`; stale WebSocket connections or HTTP heartbeats from superseded sessions are immediately rejected/evicted. Wrong exam entry passwords inside the portal return `401` retry errors without terminating the student's active session or unfairly incrementing lockouts unless tampered.
* **No Secrets on Disk:** Native desktop launches exchange single-use 60-second tickets (`POST /api/agent/exchange-ticket`) to hold `agent_key` and `kiosk_bootstrap_token` exclusively in volatile memory; Portal APIs strip `entry_password`, `viva_password`, `finish_password`, and test cases.
* **DDoS & Request Flood Protection:** `TokenBucketShield` separates API, static assets, heavy installer downloads (`_HEAVY_DOWNLOAD_PATHS`), WebSockets, and `/api/health`; `_DownloadGuard` bounds concurrent large binary transfers per IP and globally.

### Telemetry, Camera & Bluetooth Policy

* **Weighted Anomaly Scoring (`EVENT_RULES`):** Security violations (tab/focus switches, secondary display changes, prohibited processes, VM indicators, DevTools probes, webcam obstruction/missing face, audio threshold triggers) contribute weighted risk points and increment the candidate anomaly tally toward optional auto-lock (`auto_lock` threshold).
* **Zero-Point Exemptions:**
  * Blocked keyboard/shortcut attempts (`KB_SHORTCUT_BLOCKED`) emit informative bottom-left warnings without penalizing student scores.
  * **Hardware Camera Absence (`CAMERA_HARDWARE_ABSENT` = 0 pts):** Lab workstations lacking physical cameras (detected via `enumerateDevices()` / OS probe) or slots with `enable_camera_proctoring = false` never penalize students or trigger camera lockouts.
  * **Bluetooth Blocking (`BLUETOOTH_AUDIO_BLOCKED` = 0 pts):** Bluetooth audio interfaces are disabled during exams to prevent earpiece bypasses (forcing speaker audio announcements) and automatically re-enabled on completion with 0 anomaly penalty.
* **5-Minute Server-Offline Failsafe & MAC Reconnect Forensics:** Both Windows and macOS watchdogs track consecutive missed server health probes (`offline_since >= 300s`, `>= 4` probes, guarded against laptop sleep/wake clock jumps `> 25s`), log to `offline_restore_audit.log`, and automatically execute `RESTORE_ALL` + unlock the UI to an offline recovery summary page so students are never stranded on locked workstations. When connectivity returns, `AGENT_ONLINE` logs `0` anomaly points, audits cleanly, and captures/updates the workstation MAC address (`DEVICE_MAC_CHANGED` adds `+2 HIGH` only if hardware MAC changes mid-exam).

---

## 6. Frontend React SPA Architecture (`frontend/`)

Built with React 19 + Vite 8 (`frontend/src/`) and served locally with zero external network dependencies:

### Primary Application Views

* **Student Portal (`StudentPortalDashboard.jsx`):**
  * Branded split login screen, desktop runtime chip (`Desktop App` vs `Web Portal`), and `/unlock` link.
  * Views: **Overview KPIs**, **My Examinations** (`Live`, `Upcoming`, `Completed`, Rules modal, Entry Password launch, Resume Exam), **Results & Transcripts** (score breakdown, MCQ review, submitted code preview, offline HTML transcript download), **Download App** (platform/architecture-specific installer buttons + emergency `.bat`/`.sh` recovery downloads), **System Check** (latency probe + **OS & Hardware Permissions Pre-Flight** granting native OS & `getUserMedia` access before exam start), and **Profile & Password**.
* **Locked Exam Workspace (`StudentApp.jsx`, `StudentView.jsx`, `StudentMCQView.jsx`, `PreExamBriefing.jsx`):**
  * **Coding / SQL IDE (`StudentView.jsx`):** Bundled Monaco Editor (`@monaco-editor/react`), 13 offline custom IntelliSense providers (`src/services/intellisense/` supporting completion, hover, signatures, diagnostics, formatting when `allow_code_completion` is enabled), multi-file workspace explorer, interactive `xterm.js` terminal (`@xterm/xterm`, bash/readline shortcuts), SQL result viewer, live output & artifact image/PDF viewers, and custom sample/hidden test runner.
  * **MCQ / MSQ Assessment (`StudentMCQView.jsx`):** TCS iON-style question palette (Answered, Marked for Review, Not Visited), randomized question/option ordering (`shuffle_questions`, `shuffle_options`), instant answer persistence, and configurable negative marking.
  * **Proctoring & Communication (`useProctoring.js`, `WebcamCapture.jsx`, `voice.js`):** Real-time WebSocket command sync (`lock`, `unlock`, `pause`, `resume`, `extend`, `evacuate`, `force-submit`), webcam blacks-out / face presence checks, spoken invigilator/system alerts via Web Speech / native speech bridge, bottom-left 0-pt notices vs top-right anomaly banners, and live server-offline reconnection banner.
* **Workstation Self-Recovery Portal (`UnlockPortal.jsx` at `/unlock`):**
  * Pre-verify quick-download bar + credential verification (`POST /api/unlock/verify`) exposing three recovery paths: One-Click `examproctor://restore` deep link, CLI `ExamProctor --restore`, and direct Windows `.bat` / macOS `.sh` emergency recovery script downloads.
* **Faculty Command Center (`FacultyBrowserPortal.jsx`, `FacultyView.jsx`, `components/Faculty/pages/*`):**
  * Multi-page console with `DashboardPage`, `SlotsPage`, `SlotDetailPage` (`MonitorTab`, `CandidatesTab`, `PapersTab`, `ResultsTab`, `SimilarityTab`, `SlotAnomaliesTab`, `ActivityTab`), `AnomaliesPage`, `SubjectsPage`, `StudentsPage`, `AuditPage`, and `SUPER_ADMIN` `SettingsPage` (institution branding, academic years, departments, user management, and designations).

---

## 7. Database Schema & Indexing (`supabase_schema.sql`)

All structured state resides in **13 normalized PostgreSQL/Supabase tables** (automatically translated for local SQLite when `DB_BACKEND=sqlite`), plus summary views (`v_slot_overview`, `v_candidate_summary`) and composite indexes for low-latency exam queries:

| Table | Purpose & Key Columns |
|---|---|
| **`faculty_users`** | Staff accounts (`email` PK, `full_name`, `role` (`SUPER_ADMIN`/`DEAN`/`EXAM_DEPT`/`FACULTY`/`INVIGILATOR`), `can_publish_transcripts`, `designation`, `department`, `profile_pic_b64`, `password_hash`, `token_version`, `is_active`). |
| **`academic_subjects`** | Course catalog (`id` PK, `subject_code`, `subject_name`, `department`). |
| **`academic_students`** | Persistent institutional student directory (`id` PK, `roll_number` UNIQUE, `email`, `full_name`, `year`, `section`, `department`, `password_hash`, `profile_pic_b64`). |
| **`exam_slots`** | Exam definitions & policy flags (`id` PK, `exam_lab_id`, `exam_type`, `status` (`DRAFT`/`LAUNCHED`/`COMPLETED`), `faculty_email`, `duration_mins`, `late_entry_mins`, `scheduled_start`, `require_agent`, `block_vm`, `auto_lock`, `max_violations`, `enable_camera_proctoring`, `audio_proctoring`, `allow_code_completion`, `allow_file_create`, `allow_viva_pause`, `marks_published`, `results_published`, `results_publish_mode`, `entry_password`, `viva_password`, `finish_password`). Indexed on `status`, `exam_lab_id`, `faculty_email`, and `(faculty_email, status)`. |
| **`question_sets`** | Per-slot question papers (`slot_id`, `set_code`, `files` starter JSON, `test_cases` JSON, `questions` MCQ JSON, `total_marks`). |
| **`candidates`** | Per-slot candidate sessions (`(slot_id, roll_number)` UNIQUE, `status`, `assigned_set`, `violation_points`, `is_locked`, `is_paused`, `extra_mins`, `active_session_id`, `last_ip`, `mac_address`, `agent_info` JSON, `transcript_published`). Indexed on `slot_id`, `roll_number`, `status`, `(slot_id, roll_number)`, `(slot_id, status)`. |
| **`code_drafts`** | Latest auto-saved workspace files (`(slot_id, roll_number, file_path)`, `file_content`). |
| **`code_snapshots`** | Time-series code snapshots for keystroke/edit timeline playback (`(slot_id, roll_number, created_at)`). |
| **`security_telemetry`** | Timestamped proctoring events, foreground app details, OS detections, and agent telemetry (`slot_id`, `roll_number`, `event_type`, `points`, `severity`, `details` JSON, `client_ip`, `timestamp`). Indexed across `(slot_id, timestamp DESC)`, `(slot_id, roll_number)`, and `(slot_id, roll_number, timestamp DESC)`. |
| **`final_submissions`** | Sealed exam outcomes (`(slot_id, roll_number)`, `evaluation` JSON, `score`, `max_score`, `faculty_marks`, `faculty_remarks`, `submit_mode`, `hmac_signature`). |
| **`broadcast_messages`** | Invigilator announcements & targeted candidate warnings (`slot_id`, `roll_number`, `message`, `sender`, `created_at`). |
| **`audit_log`** | Immutable actor-attributed security & administrative action trail (`actor`, `actor_role`, `action`, `slot_id`, `target`, `details` JSON, `ip`, `mac_address`, `created_at`). |
| **`system_settings`** | Key-value runtime configuration (`academic_years`, `departments`, institution branding, designation taxonomy, faculty avatar cache). |

---

## 8. HTTP & WebSocket API Reference

### Public, Recovery & Installer Distribution (`/api/public/*`, `/api/kiosk/*`, `/api/unlock/*`)

* `GET /api/health` — Live health probe (database connectivity, writability, monitor loop health, dropped event counter).
* `GET /api/public/languages`, `GET /api/public/branding`, `GET /api/public/vm-policy`, `GET /api/public/platforms` — Runtime capabilities, institutional branding, VM enforcement metadata, and supported client platforms.
* `GET|HEAD /api/kiosk/installer/{os_name}` — Serves role- and arch-matched native installers (`windows`, `faculty-windows`, `macos?arch=arm64|x86_64`, `faculty-macos?arch=arm64|x86_64`).
* `GET|HEAD /api/kiosk/restore-script/{os_name}` — Serves standalone emergency recovery scripts (`windows` → `ExamProctor_Restore_Windows.bat`, `macos` → `ExamProctor_Restore_macOS.sh`).
* `POST /api/unlock/verify`, `POST /api/student/unlock-verify` — Authenticates student credentials for `/unlock` recovery actions (`examproctor://restore`, `ExamProctor --restore`, script download URLs).
* *(Legacy v1 script/zip routes `/api/kiosk/launcher.*`, `/api/kiosk/restore`, `/api/kiosk/restore_workstation.*`, `/unlock.ps1`, etc. explicitly return `410 Gone`.)*

### Student Portal, Exam Session & Agent Telemetry (`/api/student/*`, `/api/agent/*`, `/ws/*`)

* **Portal Auth & Launch:** `POST /api/student/portal-login`, `GET /api/student/portal/exams`, `GET /api/student/portal/exams/{slot_id}`, `GET /api/student/portal/exams/{slot_id}/transcript`, `GET /api/student/portal/exams/{slot_id}/transcript/download`, `GET|POST /api/student/portal/profile`, `POST /api/student/portal/change-password`, `POST /api/student/portal/launch-exam`, `POST /api/student/launch-ticket`, `GET /api/student/kiosk-launchfile`, `POST /api/student/bootstrap-login`.
* **Live Exam Execution & State:** `POST /api/student/login`, `POST /api/student/logout`, `GET /api/student/state`, `POST /api/student/start`, `GET /api/student/paper`, `GET|PUT /api/student/files`, `PUT|POST /api/student/save`, `POST /api/student/files/delete`, `POST /api/student/files/rename`, `POST /api/student/run`, `POST /api/student/tests/run`, `GET /api/student/sql-info`, `POST /api/student/sql/reset`, `GET /api/student/artifacts`, `GET /api/student/artifacts/{file_path:path}`.
* **MCQ, Viva, Integrity & Submit:** `GET /api/student/mcq/questions`, `POST /api/student/mcq/response`, `POST /api/student/mcq/submit`, `POST /api/student/telemetry`, `POST /api/student/viva`, `POST /api/student/submit`, `POST /api/student/unlock`, `GET /api/student/messages`, `POST /api/student/snapshot`.
* **Native Agent Protocol:** `POST /api/agent/exchange-ticket`, `POST /api/agent/register`, `POST /api/agent/heartbeat`, `POST /api/agent/snapshot`.
* **WebSockets:** `WS /ws/student` (real-time notifications, lock/unlock/extend commands), `WS /ws/run` (interactive student PTY sandbox shell), `WS /ws/faculty/run` (faculty test-run PTY shell), `WS /ws/faculty` (live slot telemetry & candidate updates).

### Faculty & Super Admin Endpoints (`/api/faculty/*`)

* **Auth & Profile:** `POST /api/faculty/login`, `GET /api/faculty/me`, `POST /api/faculty/logout`, `POST /api/faculty/me/password`, `POST /api/faculty/change-password`, `PATCH /api/faculty/profile`.
* **Overview & Governance (`SUPER_ADMIN`):** `GET /api/faculty/dashboard`, `GET /api/faculty/system`, `GET|PUT /api/faculty/academic-years`, `GET|PUT /api/faculty/departments`, `GET|PUT /api/faculty/designations`, `GET|PUT /api/faculty/settings/branding`, `GET|POST|DELETE /api/faculty/subjects`, `GET|POST|PUT|PATCH|DELETE /api/faculty/users`, `POST /api/faculty/users/{email}/reset-password`.
* **Student Directory:** `GET|POST /api/faculty/students`, `POST /api/faculty/students/bulk`, `POST /api/faculty/students/upload`, `GET /api/faculty/students/template`, `DELETE /api/faculty/students/{roll}`, `POST /api/faculty/students/{roll}/password`.
* **Slot Lifecycle & Papers:** `GET|POST /api/faculty/slots`, `GET|PUT|DELETE /api/faculty/slots/{slot_id}`, `POST /api/faculty/slots/{slot_id}/passwords/reveal`, `POST /api/faculty/slots/{slot_id}/{launch,complete,reopen,publish-results,clone}`, `POST /api/faculty/slots/{slot_id}/candidates/{roll}/publish-transcript`, `GET /api/faculty/slots/{slot_id}/papers`, `PUT /api/faculty/slots/{slot_id}/papers/{set_code}`, `POST /api/faculty/slots/{slot_id}/mcq/propagate`, `POST /api/faculty/slots/{slot_id}/papers/{set_code}/test-run`, `POST /api/faculty/slots/{slot_id}/{shuffle,extend,message,broadcast}`, `GET /api/faculty/slots/{slot_id}/messages`.
* **Candidate Control & Proctoring:** `GET|POST /api/faculty/slots/{slot_id}/candidates`, `POST /api/faculty/slots/{slot_id}/candidates/{enroll,bulk-import}`, `DELETE /api/faculty/slots/{slot_id}/candidates/{roll}`, `POST /api/faculty/slots/{slot_id}/candidates/{roll}/{set,lock,unlock,pause,resume,extend,reset-session,evacuate,force-submit,unsubmit,message,warn,incident,incident-note,reset-password}`, `POST /api/faculty/slots/{slot_id}/lock-all`, `GET /api/faculty/slots/{slot_id}/candidates/{roll}/{risk,files,snapshots,telemetry,evidence,snapshot,snapshot-info}`.
* **Evaluation, Similarity & Exports:** `POST /api/faculty/slots/{slot_id}/candidates/{roll}/{evaluate,run}`, `PUT /api/faculty/slots/{slot_id}/candidates/{roll}/marks`, `POST /api/faculty/slots/{slot_id}/evaluate-all`, `GET /api/faculty/slots/{slot_id}/evaluate-job/{job_id}`, `GET /api/faculty/slots/{slot_id}/similarity`, `GET /api/faculty/slots/{slot_id}/results.{csv,xlsx}`, `POST|GET /api/faculty/slots/{slot_id}/export-job`, `GET /api/faculty/slots/{slot_id}/export.zip`, `POST /api/faculty/verify-evidence`, `GET /api/faculty/slots/{slot_id}/audit`, `GET /api/faculty/audit`.

---

## 9. Native Installer Packaging & CI/CD Workflows

### Windows Native Installers (`scripts/build_windows_nuitka.ps1`, `installer/windows/*.wxs`)

* Compiles standalone Nuitka distributions (`ExamProctor.exe`, `ExamProctorService.exe`, and `ExamProctorFaculty.exe`) embedding `PySide6-WebEngine`, `certifi`, stripped unnecessary Chromium locale/debug blobs, and runs `--self-check` integrity verification before WiX packaging.
* WiX Toolset v5 produces both silent/enterprise `.msi` packages (`Product.wxs`, `FacultyProduct.wxs`) and branded Burn `.exe` wizards (`Bundle.wxs`, `FacultyBundle.wxs`, `ExamProctorUI.wxs`) with pre-install Privacy/EULA & Desktop shortcut selection, `examproctor://` & `.examproctor` associations, same-version upgrade support (`MajorUpgrade AllowSameVersionUpgrades="yes"`), and Windows service registration (`ExamProctorService`).

### macOS Native Installers (`scripts/build_macos_installer.sh`, `installer/macos/*`)

* Compiles architecture-locked (`arm64` for M1–M4 or `x86_64` for Intel) `.app` bundles (`ExamProctor.app`, `ExamProctor Faculty.app`) plus root `examproctor-daemon` (`com.examproctor.daemon` LaunchDaemon).
* Applies Hardened Runtime entitlements (`entitlements.plist`, `entitlements-faculty.plist`, and dedicated JIT-enabled `entitlements-webengine.plist` for `QtWebEngineProcess` helper processes), configures `NSScreenCaptureUsageDescription`, camera/microphone/Local Network `Info.plist` keys, `NSSupportsAutomaticGraphicsSwitching`, and `LSArchitecturePriority`.
* Signs inside-out before running `--self-check` and `verify_signed_app`, then packages non-relocatable `.pkg` installers (`preinstall` stopping prior daemon cleanly; `postinstall` enabling `system/com.examproctor.daemon` and launching onboarding into the active Aqua GUI session) and `.dmg` distribution images.

### Continuous Integration & Security Workflows (`.github/workflows/`)

* **`ci.yml`:** Compute-budget-aware matrix across `ubuntu-latest`, `windows-latest`, `macos-latest` (`arm64`), and split parallel `macos-15-intel` (`x86_64` Student & Faculty) runners: runs `oxlint` + Vite build, full `pytest` cross-platform suites, Docker Buildx + container verification, and native Windows/macOS installer compilation with automated build verification.
* **`docker-publish.yml` & `security-scan.yml`:** Container publishing and automated vulnerability/dependency scanning (`bandit`, `pip-audit`, Trivy, `npm audit`) workflows.
