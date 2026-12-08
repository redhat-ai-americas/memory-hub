import React, { useState } from 'react';
import { savedQueriesApi } from '@/api/savedQueries';
import { Dropdown, Modal, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import type { SavedQuery } from '@/types/search';
import { errorMessage } from '@/utils/format';
import { toRequest, type SearchForm } from './model';

/** The reference's saved-query menu, backed by the same records as retrieval checks. */
export const SavedQueries: React.FC<{
  form: SearchForm;
  projects: string[];
  ownerFilter: boolean;
  onLoad: (query: SavedQuery) => void;
}> = ({ form, projects, ownerFilter, onLoad }) => {
  const toast = useToast();
  const { data, error, loading, reload } = useApi(savedQueriesApi.list);
  const [saveOpen, setSaveOpen] = useState(false);
  const [name, setName] = useState('');
  const [project, setProject] = useState('');
  const [busy, setBusy] = useState(false);

  const save = async () => {
    if (!name.trim() || !form.query.trim() || busy) return;
    setBusy(true);
    try {
      const { explain: _explain, ...request } = toRequest(form, { ownerFilter });
      const { id } = await savedQueriesApi.create({
        name: name.trim(), request, expected: [], visibility: project ? 'project' : 'private', project: project || null,
      });
      const updated = await savedQueriesApi.list();
      const created = updated.items.find((item) => item.id === id);
      if (created) onLoad(created);
      reload();
      setSaveOpen(false);
      setName('');
      setProject('');
      toast('Query saved.');
    } catch (cause) {
      toast(errorMessage(cause), 'err');
    } finally {
      setBusy(false);
    }
  };

  return <>
    <Dropdown align="right" toggle={(props) => <button type="button" className="btn bg" {...props}>Saved queries</button>}>
      {(close) => <div style={{ minWidth: 300, maxWidth: 380 }}>
        <button type="button" disabled={!form.query.trim() || Boolean(error)} onClick={() => {
          setName(form.query.slice(0, 60)); setSaveOpen(true); close();
        }}>Save current query…</button>
        {loading && <div className="mh">Loading…</div>}
        {error && <div className="mh" role="status">Saved queries are unavailable: {errorMessage(error)}</div>}
        {!loading && !error && !data?.items.length && <div className="mh">No saved queries yet</div>}
        {data?.items.map((item) => <button key={item.id} type="button" onClick={() => { onLoad(item); close(); }}>
          <span style={{ display: 'flex', justifyContent: 'space-between', gap: 10, width: '100%' }}>
            <span className="ellipsis">{item.name}</span>
            <span className="hint" style={{ whiteSpace: 'nowrap' }}>
              {item.is_check ? `check · ${item.expected.length}` : ''}{!item.mine ? ` ${item.owner}` : ''}
            </span>
          </span>
        </button>)}
      </div>}
    </Dropdown>
    {saveOpen && <Modal title="Save query" onClose={() => setSaveOpen(false)} actions={<>
      <button type="button" className="btn bp" disabled={busy || !name.trim()} onClick={() => void save()}>{busy ? 'Saving…' : 'Save'}</button>
      <button type="button" className="btn bg" onClick={() => setSaveOpen(false)}>Cancel</button>
    </>}>
      <div className="f"><label htmlFor="sqn">Name</label><input id="sqn" className="in" maxLength={255} value={name} onChange={(event) => setName(event.target.value)} /></div>
      <div className="f"><label htmlFor="sqs">Share with</label><select id="sqs" className="in" value={project} onChange={(event) => setProject(event.target.value)}>
        <option value="">Only me</option>{projects.map((item) => <option key={item} value={item}>Project {item}</option>)}
      </select></div>
    </Modal>}
  </>;
};
