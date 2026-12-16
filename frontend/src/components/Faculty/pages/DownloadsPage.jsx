import React, { useState } from 'react';
import {
  Download, Monitor, Laptop, ShieldCheck, ShieldAlert, CheckCircle2, Wrench, Apple,
} from 'lucide-react';
import { useToast } from '../facultyUtils';
import {
  detectPlatform, detectMacArch, detectNativeRuntime, facultyApi, studentApi,
} from '../../../services/api';

function DownloadCard({ title, badge, items, busyKey, onDownload }) {
  return (
    <section className="f-card" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
        <div>
          <h3 style={{ margin: 0, fontSize: '1rem' }}>{title}</h3>
        </div>
        {badge && <span className="f-badge blue">{badge}</span>}
      </div>
      <div style={{ display: 'grid', gap: 10 }}>
        {items.map((item) => (
          <div
            key={item.key}
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 12,
              padding: '10px 12px',
              borderRadius: 10,
              border: '1px solid #e2e8f0',
              background: '#f8fafc',
              flexWrap: 'wrap',
            }}
          >
            <div>
              <div style={{ fontWeight: 700, fontSize: '.9rem', color: '#0f172a' }}>{item.label}</div>
              <div className="f-sub" style={{ fontSize: '.78rem' }}>{item.sub}</div>
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {item.actions.map((act) => (
                <button
                  key={act.id}
                  type="button"
                  className={`f-btn sm ${act.primary ? 'f-btn-primary' : ''}`}
                  disabled={busyKey === act.id}
                  onClick={() => onDownload(act.id, act.run, act.label)}
                >
                  <Download size={14} /> {busyKey === act.id ? 'Downloading…' : act.text}
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

export default function DownloadsPage({ user }) {
  const toast = useToast();
  const [busyKey, setBusyKey] = useState('');
  const plat = detectPlatform();
  const macArch = plat === 'macos' ? detectMacArch() : '';
  const { isFacultyNative } = detectNativeRuntime();
  const detectedOsLabel = plat === 'macos'
    ? `macOS (${macArch === 'x86_64' ? 'Intel x86_64' : 'Apple Silicon arm64'})`
    : plat === 'linux'
      ? 'Linux Desktop'
      : 'Windows 10 / 11 (x64)';

  const trigger = async (id, fn, label) => {
    setBusyKey(id);
    try {
      await fn();
      toast(`Started download: ${label}`, 'success');
    } catch (err) {
      toast(err?.message || `Unable to download ${label}`, 'error');
    } finally {
      setBusyKey('');
    }
  };

  const facultyItems = [
    {
      key: 'fac-win',
      label: 'Windows 10 / 11 (64-bit)',
      sub: 'ExamProctor Faculty Command Center (.exe Setup or .msi)',
      actions: [
        {
          id: 'fac-win-exe',
          text: 'Setup (.exe)',
          label: 'ExamProctorFacultySetup-x64.exe',
          primary: plat === 'windows',
          run: () => facultyApi.downloadInstaller('windows', 'x64', 'exe'),
        },
        {
          id: 'fac-win-msi',
          text: 'Enterprise (.msi)',
          label: 'ExamProctorFaculty-x64.msi',
          run: () => facultyApi.downloadInstaller('windows', 'x64', 'msi'),
        },
      ],
    },
    {
      key: 'fac-mac-arm',
      label: 'macOS Apple Silicon (M1 / M2 / M3 / M4)',
      sub: 'ExamProctor Faculty Desktop for arm64 Macs (.dmg or .pkg)',
      actions: [
        {
          id: 'fac-mac-arm-dmg',
          text: 'DMG',
          label: 'ExamProctorFaculty-arm64.dmg',
          primary: plat === 'macos' && macArch !== 'x86_64',
          run: () => facultyApi.downloadInstaller('macos', 'arm64', 'dmg'),
        },
        {
          id: 'fac-mac-arm-pkg',
          text: 'PKG',
          label: 'ExamProctorFaculty-arm64.pkg',
          run: () => facultyApi.downloadInstaller('macos', 'arm64', 'pkg'),
        },
      ],
    },
    {
      key: 'fac-mac-x64',
      label: 'macOS Intel (x86_64)',
      sub: 'ExamProctor Faculty Desktop for Intel Macs (.dmg or .pkg)',
      actions: [
        {
          id: 'fac-mac-x64-dmg',
          text: 'DMG',
          label: 'ExamProctorFaculty-x86_64.dmg',
          primary: plat === 'macos' && macArch === 'x86_64',
          run: () => facultyApi.downloadInstaller('macos', 'x86_64', 'dmg'),
        },
        {
          id: 'fac-mac-x64-pkg',
          text: 'PKG',
          label: 'ExamProctorFaculty-x86_64.pkg',
          run: () => facultyApi.downloadInstaller('macos', 'x86_64', 'pkg'),
        },
      ],
    },
  ];

  const studentItems = [
    {
      key: 'stu-win',
      label: 'Windows 10 / 11 (64-bit)',
      sub: 'ExamProctor Student Kiosk + Security Service (.exe or .msi)',
      actions: [
        {
          id: 'stu-win-exe',
          text: 'Setup (.exe)',
          label: 'ExamProctorSetup-x64.exe',
          run: () => studentApi.downloadInstaller('windows', 'x64', 'exe'),
        },
        {
          id: 'stu-win-msi',
          text: 'MSI (.msi)',
          label: 'ExamProctor-x64.msi',
          run: () => studentApi.downloadInstaller('windows', 'x64', 'msi'),
        },
      ],
    },
    {
      key: 'stu-mac-arm',
      label: 'macOS Apple Silicon (M1 / M2 / M3 / M4)',
      sub: 'ExamProctor Student Kiosk + LaunchDaemon (arm64)',
      actions: [
        {
          id: 'stu-mac-arm-pkg',
          text: 'PKG Installer',
          label: 'ExamProctor-arm64.pkg',
          run: () => studentApi.downloadInstaller('macos', 'arm64', 'pkg'),
        },
        {
          id: 'stu-mac-arm-dmg',
          text: 'DMG',
          label: 'ExamProctor-arm64.dmg',
          run: () => studentApi.downloadInstaller('macos', 'arm64', 'dmg'),
        },
      ],
    },
    {
      key: 'stu-mac-x64',
      label: 'macOS Intel (x86_64)',
      sub: 'ExamProctor Student Kiosk + LaunchDaemon (x86_64)',
      actions: [
        {
          id: 'stu-mac-x64-pkg',
          text: 'PKG Installer',
          label: 'ExamProctor-x86_64.pkg',
          run: () => studentApi.downloadInstaller('macos', 'x86_64', 'pkg'),
        },
        {
          id: 'stu-mac-x64-dmg',
          text: 'DMG',
          label: 'ExamProctor-x86_64.dmg',
          run: () => studentApi.downloadInstaller('macos', 'x86_64', 'dmg'),
        },
      ],
    },
  ];

  return (
    <div className="f-page">
      <div className="f-page-head">
        <div>
          <h1>Download Desktop Applications</h1>
          <p>Download ExamProctor Faculty (optional for staff — full portal works directly in Chrome) and Student ExamProctor installers.</p>
        </div>
        <span className={`f-badge ${isFacultyNative ? 'green' : 'blue'}`} style={{ fontSize: '.8rem', padding: '6px 12px' }}>
          {isFacultyNative ? <CheckCircle2 size={14} /> : <Monitor size={14} />}
          {isFacultyNative ? 'Running in ExamProctor Faculty App' : `Running in Desktop Browser · ${detectedOsLabel}`}
        </span>
      </div>

      <section className="f-card" style={{ borderLeft: '4px solid #2563eb', marginBottom: 16 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <div style={{ width: 42, height: 42, borderRadius: 10, background: '#eff6ff', color: '#2563eb', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <ShieldCheck size={22} />
            </div>
            <div>
              <div style={{ fontWeight: 750, fontSize: '.96rem', color: '#0f172a' }}>
                Signed in as {user?.full_name || user?.email} ({(user?.role || 'FACULTY').replace('_', ' ')})
              </div>
              <div className="f-sub">
                Full slot creation, live proctoring, lock/unlock, grading, and result publishing work directly in Google Chrome and the Desktop App.
              </div>
            </div>
          </div>
          {plat !== 'linux' && (
            <button
              type="button"
              className="f-btn f-btn-primary"
              disabled={busyKey === 'quick-fac'}
              onClick={() => trigger(
                'quick-fac',
                () => facultyApi.downloadInstaller(plat === 'macos' ? 'macos' : 'windows', plat === 'macos' ? macArch : 'x64'),
                `ExamProctor Faculty (${detectedOsLabel})`
              )}
            >
              <Download size={15} /> {busyKey === 'quick-fac' ? 'Downloading…' : `Quick Download Faculty (${plat === 'macos' ? 'macOS' : 'Windows'})`}
            </button>
          )}
        </div>
      </section>

      <div className="f-grid2" style={{ gap: 16, alignItems: 'start', marginBottom: 16 }}>
        <DownloadCard
          title="ExamProctor Faculty Desktop"
          badge="Windows & macOS"
          items={facultyItems}
          busyKey={busyKey}
          onDownload={trigger}
        />
        <DownloadCard
          title="ExamProctor Student Kiosk"
          badge="Required for Students"
          items={studentItems}
          busyKey={busyKey}
          onDownload={trigger}
        />
      </div>

      <section className="f-card" style={{ display: 'grid', gap: 12 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Apple size={18} />
            <h3 style={{ margin: 0, fontSize: '.98rem' }}>First-Launch Notes &amp; Emergency Workstation Recovery</h3>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="f-btn sm"
              disabled={busyKey === 'restore-win'}
              onClick={() => trigger('restore-win', () => studentApi.downloadRestoreScript('windows'), 'ExamProctor_Restore_Windows.bat')}
            >
              <Wrench size={14} /> Windows Recovery (.bat)
            </button>
            <button
              type="button"
              className="f-btn sm"
              disabled={busyKey === 'restore-mac'}
              onClick={() => trigger('restore-mac', () => studentApi.downloadRestoreScript('macos'), 'ExamProctor_Restore_macOS.sh')}
            >
              <Laptop size={14} /> macOS Recovery (.sh)
            </button>
          </div>
        </div>
        <div style={{ display: 'grid', gap: 8, fontSize: '.84rem', color: '#334155', lineHeight: 1.55 }}>
          <div>
            <b>macOS (12+ Apple Silicon &amp; Intel):</b> If Gatekeeper shows an unsigned app notice on first open, go to{' '}
            <b>System Settings → Privacy &amp; Security → Open Anyway</b> (or run{' '}
            <code>xattr -cr &quot;/Applications/ExamProctor Faculty.app&quot;</code>). On macOS 15+, click <b>Allow</b> on the <b>Local Network</b> permission prompt so the app can reach the exam server.
          </div>
          <div>
            <ShieldAlert size={14} style={{ verticalAlign: 'text-bottom', marginRight: 4, color: '#d97706' }} />
            <b>Windows SmartScreen:</b> Click <b>More info → Run anyway</b> if Windows Defender SmartScreen prompts on the unsigned installer.
          </div>
        </div>
      </section>
    </div>
  );
}
