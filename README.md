# ExamProctor

> **Proctored Cross-Platform Desktop Examination Platform, Polyglot Execution Sandbox & Real-Time Invigilation System**

---

## Project Overview

**ExamProctor** is a Bring-Your-Own-Device (BYOD) and laboratory university examination platform built for high-integrity **programming, SQL database, data science/AI, and MCQ/MSQ assessments**. It combines a hardened **FastAPI** backend, an **isolated Linux polyglot + GPU sandbox**, a **React + Monaco + xterm.js** frontend, and **native PySide6/QtWebEngine desktop applications** backed by privileged OS recovery daemons on Windows and macOS.

Standard external browsers (Chrome, Edge, Firefox, Safari) are restricted solely to identity verification, portal browsing, published transcript/grade review, and installer/recovery downloads—while never modifying browser policies. Live examinations and faculty live monitoring operate strictly inside dedicated native desktop applications.

---

## Core Capabilities

* **Isolated Role-Specific Native Desktop Applications:**
  * **Student App (`ExamProctor.exe` / `ExamProctor.app`):** Opens maximized/full-screen with an interactive Student Portal (Live/Upcoming/Completed slots, Results & Transcripts, Pre-Exam OS/Hardware & Bluetooth Permission Pre-Flight, System Check, Profile & Password management) using strictly ephemeral per-launch storage so closing the app or Chrome requires re-authentication, and transitions into a hardened borderless kiosk browser backed by decoupled OS input hooks.
  * **Faculty App (`ExamProctorFaculty.exe` / `ExamProctor Faculty.app`):** Zero-lockdown native command center for exam authoring, slot lifecycle management (`DRAFT` → `LAUNCHED` → `COMPLETED`), live candidate webcam/anomaly monitoring, hardware MAC + IP session forensics, similarity analysis, evaluation, printable candidate slips, selective marks vs. transcript publishing, and evidence exports.
  * **Emergency Workstation Recovery:** Built-in atomic checkpoints (`recovery_checkpoint.json`) with privileged services (`ExamProctorService` / `com.examproctor.daemon`), a **5-minute (300s)** server-offline auto-restore failsafe (preserving zero anomaly penalty and recording MAC on reconnect), `examproctor://restore` deep-link / `--restore` CLI recovery, and downloadable standalone OS recovery scripts ([ExamProctor_Restore_Windows.bat](scripts/ExamProctor_Restore_Windows.bat) and [ExamProctor_Restore_macOS.sh](scripts/ExamProctor_Restore_macOS.sh)).
* **16-Language Polyglot & Web Preview Targets + Live SQL Engines:**
  * Isolated Linux execution per candidate UID (`200000+`) with `iptables` kernel egress filtering (`CAP_NET_ADMIN`) restricting outbound traffic strictly to internal MariaDB/MySQL and PostgreSQL containers.
  * Supports **Python 3** (NumPy, Pandas, SciPy, SymPy, Statsmodels, Scikit-learn, Matplotlib, Seaborn, PyTorch, TensorFlow, OpenCV, NetworkX, Flask), **C (GCC)**, **C++ (G++ w/ PCH)**, **Java 17**, **JavaScript (Node.js)**, **TypeScript**, **Go**, **Rust**, **PHP**, **Ruby**, **R**, **Bash**, **SQL** (MariaDB/MySQL, PostgreSQL 16, SQLite), plus sandboxed live preview targets for **HTML5**, **CSS3**, and **React (JSX/TSX)**—with optional NVIDIA CUDA/GPU container acceleration.
* **Hybrid Database Engine:**
  * Single repository abstraction supporting **Supabase (PostgREST + PostgreSQL)** and local **SQLite**, initialized from a unified [supabase_schema.sql](supabase_schema.sql) schema (including native `mac_address`, `marks_published`, `transcript_published`, and `can_publish_transcripts` columns with graceful `PGRST204` compatibility) without split-brain mid-session fallbacks.
* **Proctoring, Integrity & Accessibility Compliance:**
  * Server-authoritative countdown timers with Pause-for-Viva, late-entry windows (30-minute default on new slots), per-candidate extensions, auto-lock rules (disabled automatically when a candidate is not actively in an exam or the slot has concluded), slot-level camera/audio/completion/VM toggles, webcam absence exemption (`CAMERA_HARDWARE_ABSENT`, 0 anomaly points), Bluetooth audio/permission lockdown & restoration, foreground app window logging, hardware MAC address capture & mid-exam `DEVICE_MAC_CHANGED` detection, and multi-finger trackpad gesture suppression.
  * HMAC-SHA256 evidence sealing, AST/token similarity comparison, offline Monaco IntelliSense across 13 languages, and 5-tier role separation (`SUPER_ADMIN`, `DEAN`, `EXAM_DEPT`, `FACULTY`, `INVIGILATOR`, plus `STUDENT`).

---

## Technology Stack

| Layer | Technologies |
|---|---|
| **Backend API & Sandbox** | Python 3.12, FastAPI, Uvicorn, Pydantic v2, httpx, Cryptography, PyCryptodome, PyMySQL, psycopg2-binary, OpenPyXL, psutil |
| **Frontend SPA** | React 19, Vite 8, Monaco Editor, xterm.js, Babel Standalone, Lucide Icons |
| **Desktop Shells & Daemons** | PySide6 (`QtWebEngineWidgets` / `QtWebChannel`), Nuitka, PyObjC/AppKit/CoreGraphics (macOS), Win32 `ctypes`/WMI/COM (Windows), WiX v5 (`.msi`/`.exe`), macOS `pkgbuild`/`productbuild` (`.pkg`/`.dmg`) |
| **Databases & Runtime** | Supabase (PostgREST/PostgreSQL), SQLite, MariaDB 11.4 LTS (`exam-mysql`), PostgreSQL 16 (`exam-postgres`), Docker & Compose |

---

## Repository Structure

* `backend/` — FastAPI server, exam domain service, Supabase/SQLite repository, polyglot UID sandbox, SQL engine connectors, grading, snapshot manager, and HMAC evidence packager.
* `client_agent/` — Native QtWebEngine desktop shell (`web_shell.py`), unified CLI/URI/GUI entrypoint (`app_main.py`), Windows & POSIX proctoring watchdogs (`proctor_agent.py`, `proctor_agent_posix.py`), and privileged recovery daemons (`windows_service.py`, `posix_daemon.py`).
* `agent/` — Cross-platform platform helper abstractions (`agent_windows.py`, `agent_macos.py`, `agent_linux.py`, `cross_platform_agent.py`).
* `frontend/` — React SPA implementing Student Portal, Locked Exam IDE & MCQ Views, Workstation Self-Recovery Portal, and Faculty Command Center.
* `installer/` — WiX v5 XML definitions, branded UI themes, macOS entitlements, component property lists, `LaunchDaemon` plist, and package pre/postinstall scripts.
* `scripts/` — Native installer build scripts (`build_windows_nuitka.ps1`, `build_macos_installer.sh`), backup helper (`backup_exam_data.py`), and standalone emergency restore scripts (`ExamProctor_Restore_Windows.bat`, `ExamProctor_Restore_macOS.sh`).
* `tests/` — Automated backend, security, sandbox, SQL, WebSocket, frontend integration, and cross-platform agent verification suites.

---

For deep technical architecture, API maps, schema specifications, security mechanisms, and packaging internals, see [ARCHITECTURE.md](ARCHITECTURE.md).
