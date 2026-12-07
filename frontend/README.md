# ExamProctor — React Frontend

Single-page Vite + React application bundled locally with Monaco Editor, xterm.js, and Lucide icons (zero external CDN requirements on exam LANs).

## Application Routes

- `/` — Student Examination Portal (`src/components/Student`):
  - **StudentPortalDashboard (`StudentPortalDashboard.jsx`)**: Web authentication (soft blue-to-white blended split layout), Overview, My Examinations (`Live` / `Upcoming` / `Completed` tabs), Results & Transcripts, `System Check` (`isStudentNative` desktop runtime only), self-service Profile Picture & Password management, and post-login Download Gate for external browsers (`ExamProctorSetup-x64.exe` / Apple Silicon & Intel macOS `.pkg`).
  - **Locked Exam Shell (`StudentApp.jsx`, `StudentView.jsx`, `StudentMCQView.jsx`)**: Runs strictly inside native `ExamProctor/2.0` desktop runtime via `window.ExamProctorShell` QWebChannel (`syncDesktopChrome`, `startExamSession`, `finishExamSession`) for live Coding/SQL IDE and TCS iON-style MCQ/MSQ assessments, with `localStorage` (`uai_portal_token`, `uai_faculty_token`) vs `sessionStorage` (`uai_student_token`), server clock-skew-aware timers, top-right anomaly/invigilator alerts, bottom-left zero-point blocked-key toasts, bash/readline shortcuts in `.term`, and automatic webcam disconnect/permission retry (`WebcamCapture.jsx`).
- `/unlock` (or `/#/unlock`) — Workstation Self-Recovery Portal (`UnlockPortal.jsx`): authenticates student credentials against the backend and guides native workstation restoration (`examproctor://restore` and `ExamProctor --restore`).
- `/faculty` (or `/#/faculty`) — Faculty, Invigilator & Super Admin Portal (`src/components/Faculty`):
  - **External Browser Portal (`FacultyBrowserPortal.jsx`)**: Authenticates faculty credentials and renders `Download App` (`ExamProctorFacultySetup-x64.exe` / Apple Silicon & Intel macOS `.dmg` & `.pkg` with Gatekeeper + macOS 15 Local Network guidance), `Overview`, read-only `My Exam Slots` (`Live` / `Draft` / `Completed`), and `Profile & Password` management.
  - **Native Command Center (`FacultyView.jsx`, inside `ExamProctorFaculty/2.0`)**: Full slot creation & lifecycle management, live webcam/anomaly monitoring (`MonitorTab.jsx`), paper & MCQ authoring (`PapersTab.jsx`), similarity analysis, printable candidate slips (with hidden `<iframe>` print fallback), CSV/XLSX/ZIP exports, `Modal` busy-close guards, and `SUPER_ADMIN` governance (`SettingsPage.jsx`).

## Key Implemented Capabilities

- **Native Desktop Enforcement**: Live exam routes and full faculty proctoring controls enforce native desktop user agents alongside HTTP/WebSocket validation on the backend; mobile phones and tablets are blocked cleanly.
- **Offline Multi-Language IntelliSense**: Local completion, hover, signatures, diagnostics, and formatting across 13 languages (`src/services/intellisense/`), dynamically gated by `allow_code_completion` (including Monaco built-in language workers).
- **Live Proctoring & Webcam Pipeline**: Fullscreen, focus, DevTools trap, multi-monitor (`screen.isExtended`), clipboard burst telemetry (`useProctoring.js`), and automatic webcam blackout/face/voice activity snapshots (`WebcamCapture.jsx`).
- **Role-Scoped Faculty Controls**: Matches backend `SUPER_ADMIN`, slot-owner `FACULTY`, assigned non-owner `FACULTY`, and `INVIGILATOR` permissions across Settings, Slots, Candidates, Papers, Results, and Candidate Drawer views.
- **Resilient Error Recovery**: Top-level `ErrorBoundary`, `lazyRetry` dynamic chunk loading, high-contrast Light/Dark themes, and WebSocket auto-reconnect (`useStudentSocket.js`, `useFacultySocket.js`).

## Development & Verification

```bash
cd frontend
npm ci --legacy-peer-deps   # or: npm install
npm run dev                  # Vite dev server (proxies /api and /ws to VITE_API_PORT, default 8473)
npm test                     # Run Vitest unit tests
npm run lint                 # Run oxlint across src/
npm run build                # Build production bundle into frontend/dist/
```
