import React, { useState, useEffect } from 'react';
import { DiffEditor } from '@monaco-editor/react';
import { GitCompare } from 'lucide-react';
import { SetBadge, Empty, Modal } from '../../common';
import { useAsync, useToast } from '../../facultyUtils';
import { facultyApi } from '../../../../services/api';

const lang = (p) => ({
  py: 'python', c: 'c', h: 'c', cpp: 'cpp', cc: 'cpp', cxx: 'cpp', hpp: 'cpp',
  java: 'java', js: 'javascript', jsx: 'javascript', mjs: 'javascript', cjs: 'javascript',
  ts: 'typescript', tsx: 'typescript', go: 'go', rs: 'rust', php: 'php', rb: 'ruby',
  sql: 'sql', html: 'html', htm: 'html', css: 'css', sh: 'shell', bash: 'shell',
  r: 'r', json: 'json', md: 'markdown', xml: 'xml', yaml: 'yaml', yml: 'yaml',
}[(p || '').split('.').pop().toLowerCase()] || 'plaintext');

export default function SimilarityTab({ slot }) {
  const toast = useToast();
  const [threshold, setThreshold] = useState(0.45);
  const [queryThreshold, setQueryThreshold] = useState(0.45);
  useEffect(() => {
    const t = setTimeout(() => setQueryThreshold(threshold), 300);
    return () => clearTimeout(t);
  }, [threshold]);
  const { data, loading, reload } = useAsync(() => facultyApi.similarity(slot.id, queryThreshold), [slot.id, queryThreshold]);
  const [compare, setCompare] = useState(null);
  const [wideDiff, setWideDiff] = useState(() => (typeof window === 'undefined' ? true : window.innerWidth >= 820));
  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const onResize = () => setWideDiff(window.innerWidth >= 820);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  const open = async (p, file) => {
    try {
      const [a, b] = await Promise.all([facultyApi.candFiles(slot.id, p.roll_a), facultyApi.candFiles(slot.id, p.roll_b)]);
      const aFiles = a?.files || [];
      const bFiles = b?.files || [];
      const target = file || p.files?.[0]?.file;
      const fa = aFiles.find((f) => f.file_path === target) || aFiles[0];
      const fb = bFiles.find((f) => f.file_path === (fa?.file_path)) || bFiles[0];
      setCompare({ p, file: fa?.file_path, a: fa?.file_content || '', b: fb?.file_content || '' });
    } catch (e) { toast(e.message, 'error'); }
  };
  const pairs = data?.pairs || [];

  return (
    <div>
      <div className="f-toolbar">
        <div className="f-toolbar-left">
          <span className="f-muted">Winnowing fingerprints over normalised code (identifiers, literals and comments ignored; untouched starter code excluded).</span>
        </div>
        <div className="f-toolbar-right">
          <label className="f-inline">Threshold <input type="range" min={0.2} max={0.95} step={0.05} value={threshold} onChange={(e) => setThreshold(Number(e.target.value))} /> <b>{Math.round(threshold * 100)}%</b></label>
          <button className="f-btn sm" onClick={reload}>Recompute</button>
        </div>
      </div>
      {loading && !data ? <div className="f-center-pad"><div className="spinner" /></div> : pairs.length === 0 ? <Empty icon={GitCompare} text="No suspicious similarity above the threshold." /> : (
        <div className="f-table-wrap">
          <table className="f-table">
            <thead><tr><th>Similarity</th><th>Candidate A</th><th>Candidate B</th><th>Most similar files</th><th /></tr></thead>
            <tbody>
              {pairs.map((p) => (
                <tr key={`${p.roll_a}-${p.roll_b}`}>
                  <td style={{ width: 180 }}><div className="f-bar"><i style={{ width: `${Math.round(p.score * 100)}%`, background: p.score > 0.8 ? '#dc2626' : p.score > 0.6 ? '#ea580c' : '#d97706' }} /></div><b>{Math.round(p.score * 100)}%</b></td>
                  <td><b className="mono">{p.roll_a}</b> <SetBadge set={p.set_a} /><div className="f-sub">{p.name_a}</div></td>
                  <td><b className="mono">{p.roll_b}</b> <SetBadge set={p.set_b} /><div className="f-sub">{p.name_b}</div></td>
                  <td>{(p.files || []).slice(0, 3).map((f) => <button key={f.file} className="f-chip" onClick={() => open(p, f.file)}>{f.file} · {Math.round(f.score * 100)}%</button>)}</td>
                  <td><button className="f-btn sm" onClick={() => open(p)}>Compare</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {compare && (
        <Modal title={`${compare.p.roll_a} ↔ ${compare.p.roll_b}`} subtitle={`${compare.file} — ${Math.round(compare.p.score * 100)}% overall similarity`} onClose={() => setCompare(null)} width={1200}>
          <div style={{ height: '65vh' }}>
            <DiffEditor height="100%"
              theme="vs"
              language={lang(compare.file)}
              original={compare.a} modified={compare.b} options={{ readOnly: true, renderSideBySide: wideDiff, automaticLayout: true, minimap: { enabled: false } }} />
          </div>
        </Modal>
      )}
    </div>
  );
}
