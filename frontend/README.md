# ExamProctor — React Frontend

Single-page React 19 + Vite 8 application bundled locally with Monaco Editor, xterm.js, Babel Standalone, and Lucide icons (zero external CDN requirements on exam LANs).

## Application Routes

* **`/` — Student Examination Portal (`src/components/Student/`):**
  * **StudentPortalDashboard (`StudentPortalDashboard.jsx`):** Web authentication (soft blue-to-white blended split layout), Overview KPIs, My Examinations (`Live` / `Upcoming` / `Completed` tabs, view rules, entry-password modal), Results & Transcripts (score/MCQ breakdown, submitted code preview, offline HTML transcript downloads), Download App gate (Windows `.exe`/`.msi`, macOS Apple Silicon & Intel `.pkg`, plus emergency `.bat`/`.sh` restore scripts), in-app **System Check** (`isStudentNative` runtime with OS & Hardware Permissions Pre-Flight cards + emergency recovery buttons), and self-service Profile Picture & Password management.
  * **Locked Exam Shell (`StudentApp.jsx`, `PreExamBriefing.jsx`, `StudentView.jsx`, `StudentMCQView.jsx`):** Runs inside native `ExamProctor/2.0` desktop runtime via `window.ExamProctorShell` (`QWebChannel` `syncTitleBar`, `checkPermissions`, `requestPermission`, `startExamSession`, `finishExamSession`) for live Coding/SQL IDEs and MCQ/MSQ assessments, with server clock-skew-aware timers, top-right critical anomaly/invigilator alerts, bottom-left zero-point blocked-key notices, live server-offline reconnection banner, bash/readline shortcuts in `.term`, and automatic webcam disconnect/hardware-absence handling (`WebcamCapture.jsx`).
* **`/unlock` — Workstation Self-Recovery Portal (`UnlockPortal.jsx`):** Verifies student credentials and provides One-Click App Recovery (`examproctor://restore`), Offline CLI recovery (`ExamProctor --restore`), native re-installer links, and standalone Windows (`.bat`) / macOS (`.sh`) emergency restore script downloads.
* **`/faculty` — Faculty, Invigilator & Super Admin Portal (`src/components/Faculty/`):**
  * **External Browser Portal (`FacultyBrowserPortal.jsx`):** Authenticates faculty credentials and renders native Faculty app downloads (`ExamProctorFacultySetup-x64.exe`, macOS `arm64`/`x86_64` `.dmg`/`.pkg`), Overview, read-only My Exam Slots, and Profile & Password management.
  * **Native Command Center (`FacultyView.jsx`):** Slot creation, launch/complete/publish-results lifecycle, candidate enrollment, live webcam/anomaly radar (`MonitorTab.jsx`), paper & MCQ authoring (`PapersTab.jsx`), similarity analysis (`SimilarityTab.jsx`), printable candidate slips, CSV/XLSX/ZIP exports, and `SUPER_ADMIN` governance (`SettingsPage.jsx`).

## Key Capabilities

* **Native Desktop Enforcement:** Live exam execution and full faculty proctoring enforce native desktop user agents at UI, HTTP, and WebSocket boundaries; mobile phones and tablets are blocked cleanly.
* **Offline Multi-Language IntelliSense:** Local completion, hover info, signatures, diagnostics, and formatting across 13 languages (`src/services/intellisense/`), dynamically gated by slot `allow_code_completion`.
* **Pre-Exam OS & Hardware Permission Pre-Flight (`src/utils/permissionPreflight.js`):** Checks macOS TCC (`Accessibility`, `Input Monitoring`, `Camera`, `Microphone`), Windows Privacy ConsentStore, and browser `getUserMedia` readiness before exam start, cleanly exempting camera-less lab desktops.
* **Resilient Error Recovery:** Top-level `ErrorBoundary`, `lazyRetry` dynamic chunk loading, Daylight/Midnight theme synchronization with desktop chrome, and automatic WebSocket reconnect (`useStudentSocket.js`, `useFacultySocket.js`).
