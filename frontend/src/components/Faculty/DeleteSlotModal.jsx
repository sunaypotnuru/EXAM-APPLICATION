import React, { useState } from 'react';
import {
  Trash2,
  Download,
  AlertTriangle,
  Archive,
  FileSpreadsheet,
  CheckCircle2,
  ArrowLeft,
  ArrowRight,
  ShieldAlert,
  Database,
  Users
} from 'lucide-react';
import { Modal } from './common';
import { useToast } from './facultyUtils';
import { facultyApi } from '../../services/api';

export default function DeleteSlotModal({ slot, onClose, onConfirmDelete, busy }) {
  const toast = useToast();
  const isCompleted = slot?.status === 'COMPLETED';
  const hasCandidates = Number(slot?.total_candidates || 0) > 0;
  const requiresArchivePrompt = isCompleted || hasCandidates;

  const [step, setStep] = useState(requiresArchivePrompt ? 1 : 2);
  const [downloadedZip, setDownloadedZip] = useState(false);
  const [dlBusy, setDlBusy] = useState(false);
  const [typedId, setTypedId] = useState('');

  const canDelete = !requiresArchivePrompt || typedId.trim().toUpperCase() === (slot?.exam_lab_id || '').trim().toUpperCase();

  const runArchiveDownload = async (advanceToStep2 = false) => {
    setDlBusy(true);
    try {
      await facultyApi.downloadArchive(slot.id, `${slot.exam_lab_id}_archive.zip`);
      setDownloadedZip(true);
      if (advanceToStep2) setStep(2);
    } catch (e) {
      toast(e.message || 'Archive download failed', 'error');
    } finally {
      setDlBusy(false);
    }
  };

  return (
    <Modal
      title={
        step === 1
          ? `Download Complete Exam Records — ${slot.exam_lab_id}`
          : `Permanently Delete Exam Slot — ${slot.exam_lab_id}`
      }
      subtitle={
        step === 1
          ? 'Recommended before permanently clearing slot data and freeing Supabase storage'
          : 'Final confirmation to permanently delete this slot and reclaim database space'
      }
      onClose={onClose}
      closeDisabled={busy || dlBusy}
      width={680}
      footer={
        step === 1 ? (
          <>
            <button className="f-btn" type="button" onClick={onClose} disabled={busy || dlBusy}>
              Cancel (Keep Slot)
            </button>
            <button
              className="f-btn f-btn-ghost-danger"
              type="button"
              onClick={() => setStep(2)}
              disabled={busy || dlBusy}
            >
              Skip Download & Continue <ArrowRight size={14} />
            </button>
            <button
              type="button"
              className="f-btn f-btn-success"
              disabled={busy || dlBusy}
              onClick={() => runArchiveDownload(true)}
            >
              <Download size={15} /> {dlBusy ? 'Downloading ZIP…' : 'Download ZIP & Continue'}
            </button>
          </>
        ) : (
          <>
            {requiresArchivePrompt && (
              <button
                className="f-btn"
                type="button"
                onClick={() => setStep(1)}
                disabled={busy || dlBusy}
              >
                <ArrowLeft size={14} /> Back to Downloads
              </button>
            )}
            <button className="f-btn" type="button" onClick={onClose} disabled={busy || dlBusy}>
              Cancel
            </button>
            <button
              className="f-btn f-btn-danger"
              type="button"
              disabled={!canDelete || busy}
              onClick={onConfirmDelete}
            >
              <Trash2 size={15} /> {busy ? 'Deleting & Freeing Space…' : 'Permanently Delete & Free Space'}
            </button>
          </>
        )
      }
    >
      {step === 1 ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="f-alert" style={{ background: '#fffbeb', borderColor: '#fef3c7', color: '#92400e', marginBottom: 0 }}>
            <AlertTriangle size={20} style={{ flexShrink: 0 }} />
            <div>
              <b>Warning: Permanent Storage Reclamation</b>
              <div style={{ fontSize: '0.82rem', marginTop: 3 }}>
                Deleting this slot will permanently purge all candidate submissions, code drafts, HMAC signatures, security telemetry logs, and SQL databases from Supabase and the server.
              </div>
            </div>
          </div>

          <div style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 10, padding: '14px 16px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
              <span style={{ fontSize: '0.78rem', fontWeight: 800, textTransform: 'uppercase', letterSpacing: '0.05em', color: '#475569' }}>
                Exam Overview to be Deleted
              </span>
              <span className="mono" style={{ fontSize: '0.8rem', background: '#e2e8f0', padding: '2px 8px', borderRadius: 4 }}>
                {slot.exam_lab_id}
              </span>
            </div>
            <div style={{ fontSize: '1rem', fontWeight: 700, color: '#0f172a' }}>
              {slot.subject_name || slot.exam_title}
            </div>
            <div style={{ display: 'flex', gap: 16, marginTop: 10, fontSize: '0.82rem', color: '#64748b', flexWrap: 'wrap' }}>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <Users size={14} /> {slot.total_candidates || 0} candidates enrolled
              </span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <CheckCircle2 size={14} color="#059669" /> {slot.submitted_candidates || 0} submissions sealed
              </span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <Database size={14} /> SQL dialect: {slot.sql_dialect || 'mysql'}
              </span>
            </div>
          </div>

          <div>
            <div style={{ fontSize: '0.9rem', fontWeight: 700, color: '#0f172a', marginBottom: 8 }}>
              Would you like to download the exam records before deletion?
            </div>
            <p style={{ fontSize: '0.83rem', color: '#64748b', margin: '0 0 12px 0' }}>
              We strongly recommend saving the complete archive for institutional audit trails, grade verification, and NAAC/ABET accreditation records.
            </p>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
              <div
                style={{
                  border: downloadedZip ? '2px solid #10b981' : '1px solid #cbd5e1',
                  borderRadius: 10,
                  padding: 14,
                  background: downloadedZip ? '#ecfdf5' : '#ffffff',
                  display: 'flex',
                  flexDirection: 'column',
                  justifyContent: 'space-between',
                  gap: 10
                }}
              >
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: '#0f172a', fontWeight: 700, fontSize: '0.9rem' }}>
                    <Archive size={18} color="#2563eb" /> Full Archive (ZIP)
                  </div>
                  <p style={{ fontSize: '0.78rem', color: '#64748b', margin: '6px 0 0 0', lineHeight: 1.4 }}>
                    Complete bundle containing all candidate source code, HMAC-SHA256 evidence packages, proctoring telemetry, and test reports.
                  </p>
                </div>
                <div>
                  {downloadedZip ? (
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6, color: '#059669', fontSize: '0.8rem', fontWeight: 600 }}>
                      <CheckCircle2 size={14} /> Archive download initiated
                    </div>
                  ) : (
                    <button
                      type="button"
                      className="f-btn f-btn-primary"
                      disabled={busy || dlBusy}
                      onClick={() => runArchiveDownload(false)}
                      style={{ width: '100%', justifyContent: 'center' }}
                    >
                      <Download size={14} /> {dlBusy ? 'Downloading…' : 'Download ZIP'}
                    </button>
                  )}
                </div>
              </div>

              <div
                style={{
                  border: '1px solid #cbd5e1',
                  borderRadius: 10,
                  padding: 14,
                  background: '#ffffff',
                  display: 'flex',
                  flexDirection: 'column',
                  justifyContent: 'space-between',
                  gap: 10
                }}
              >
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: '#0f172a', fontWeight: 700, fontSize: '0.9rem' }}>
                    <FileSpreadsheet size={18} color="#059669" /> Results Spreadsheets
                  </div>
                  <p style={{ fontSize: '0.78rem', color: '#64748b', margin: '6px 0 0 0', lineHeight: 1.4 }}>
                    Tabular results containing student roll numbers, scores, evaluation breakdowns, submission timings, and violation tallies.
                  </p>
                </div>
                <div style={{ display: 'flex', gap: 6 }}>
                  <button
                    type="button"
                    className="f-btn"
                    onClick={() => facultyApi.downloadFile(`/faculty/slots/${slot.id}/results.xlsx`, `${slot.exam_lab_id}_results.xlsx`).catch((e) => toast(e.message, 'error'))}
                    style={{ flex: 1, justifyContent: 'center', fontSize: '0.78rem' }}
                  >
                    <Download size={13} /> Excel (.xlsx)
                  </button>
                  <button
                    type="button"
                    className="f-btn"
                    onClick={() => facultyApi.downloadFile(`/faculty/slots/${slot.id}/results.csv`, `${slot.exam_lab_id}_results.csv`).catch((e) => toast(e.message, 'error'))}
                    style={{ flex: 1, justifyContent: 'center', fontSize: '0.78rem' }}
                  >
                    <Download size={13} /> CSV
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {downloadedZip ? (
            <div className="f-info ok" style={{ marginBottom: 0 }}>
              <CheckCircle2 size={16} />
              <span>Full archive ZIP download initiated. You can now safely delete the slot to reclaim Supabase space.</span>
            </div>
          ) : requiresArchivePrompt ? (
            <div className="f-alert" style={{ marginBottom: 0 }}>
              <AlertTriangle size={16} />
              <span><b>Notice:</b> You have not downloaded the archive ZIP. Deleting this slot will permanently destroy all records with no backup.</span>
            </div>
          ) : null}

          <div style={{ background: '#fef2f2', border: '1px solid #fecaca', borderRadius: 10, padding: 14 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: '#b91c1c', fontWeight: 700, fontSize: '0.9rem', marginBottom: 6 }}>
              <ShieldAlert size={18} /> Permanent Deletion Confirmation
            </div>
            <p style={{ fontSize: '0.82rem', color: '#7f1d1d', margin: 0, lineHeight: 1.5 }}>
              This action triggers an atomic <code>CASCADE DELETE</code> in Supabase:
            </p>
            <ul style={{ fontSize: '0.8rem', color: '#991b1b', margin: '8px 0 0 0', paddingLeft: 20, lineHeight: 1.5 }}>
              <li>All <b>{slot.total_candidates || 0} candidate records</b> and active sessions</li>
              <li>All <b>sealed submissions & HMAC-SHA256 evidence packages</b></li>
              <li>All <b>code drafts & file workspaces</b></li>
              <li>All <b>security telemetry logs & proctoring violation events</b></li>
              <li>All isolated <b>MySQL / PostgreSQL / SQLite student lab databases</b></li>
            </ul>
          </div>

          {requiresArchivePrompt && (
            <div style={{ marginTop: 4 }}>
              <label className="f-field">
                <span>
                  Please type the Exam Lab ID <strong style={{ color: '#dc2626' }}>{slot.exam_lab_id}</strong> to confirm:
                </span>
                <input
                  className="f-input"
                  type="text"
                  placeholder={slot.exam_lab_id}
                  value={typedId}
                  onChange={(e) => setTypedId(e.target.value)}
                  autoFocus
                />
              </label>
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
