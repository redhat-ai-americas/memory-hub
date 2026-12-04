import React, { useState } from 'react';
import { api } from '@/api/client';
import { Dropdown, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import type { BrowseParams, SavedBrowseQuery } from '@/types';
import { errorMessage } from '@/utils/format';

/** Private named selections. Search playground checks use the same backend store with a different surface. */
export const SavedBrowseQueries: React.FC<{
  filters: BrowseParams;
  onApply: (filters: SavedBrowseQuery['filters']) => void;
}> = ({ filters, onApply }) => {
  const toast = useToast();
  const { data, error, loading, reload } = useApi(() => api.savedBrowseQueries());
  const [name, setName] = useState('');
  const [renaming, setRenaming] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState('');
  const [busy, setBusy] = useState(false);

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!name.trim() || busy) return;
    const { page: _page, per_page: _perPage, ...selection } = filters;
    setBusy(true);
    try {
      await api.saveBrowseQuery(name.trim(), selection);
      setName('');
      reload();
      toast('Query saved.');
    } catch (err) {
      toast(errorMessage(err), 'err');
    } finally {
      setBusy(false);
    }
  };

  const rename = async (id: string) => {
    if (!renameValue.trim() || busy) return;
    setBusy(true);
    try {
      await api.renameBrowseQuery(id, renameValue.trim());
      setRenaming(null);
      reload();
      toast('Query renamed.');
    } catch (err) {
      toast(errorMessage(err), 'err');
    } finally {
      setBusy(false);
    }
  };

  const remove = async (id: string, label: string) => {
    if (!window.confirm(`Delete saved query “${label}”?`) || busy) return;
    setBusy(true);
    try {
      await api.deleteBrowseQuery(id);
      reload();
      toast('Query deleted.');
    } catch (err) {
      toast(errorMessage(err), 'err');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dropdown align="right" toggle={(props) => <button type="button" className="btn bs" {...props}>Saved queries</button>}>
      {(close) => (
        <div style={{ width: 310, padding: 14 }}>
          <strong>Saved queries</strong>
          {loading && <p className="muted sm">Loading…</p>}
          {error && <p role="alert">{errorMessage(error)}</p>}
          {!loading && !error && !data?.items.length && <p className="muted sm">No saved queries yet.</p>}
          {data?.items.map((item) => (
            <div key={item.id} style={{ borderTop: '1px solid #ddd', padding: '8px 0' }}>
              {renaming === item.id ? (
                <form onSubmit={(event) => { event.preventDefault(); void rename(item.id); }}>
                  <label className="vh" htmlFor={`rename-${item.id}`}>New query name</label>
                  <input id={`rename-${item.id}`} className="in" value={renameValue} maxLength={255}
                    onChange={(event) => setRenameValue(event.target.value)} />
                  <button type="submit" className="btn bs" disabled={busy || !renameValue.trim()}>Save name</button>
                </form>
              ) : (
                <>
                  <button type="button" onClick={() => { onApply(item.filters); close(); }}>{item.name}</button>
                  <div style={{ display: 'flex', gap: 6, marginTop: 4 }}>
                    <button type="button" className="muted sm" onClick={() => { setRenaming(item.id); setRenameValue(item.name); }}>Rename</button>
                    <button type="button" className="muted sm" onClick={() => void remove(item.id, item.name)}>Delete</button>
                  </div>
                </>
              )}
            </div>
          ))}
          <form onSubmit={(event) => void save(event)} style={{ borderTop: '1px solid #ddd', paddingTop: 10 }}>
            <label htmlFor="saved-browse-name">Save current filters</label>
            <input id="saved-browse-name" className="in" value={name} maxLength={255} placeholder="Query name"
              onChange={(event) => setName(event.target.value)} />
            <button type="submit" className="btn bp" disabled={busy || !name.trim()}>Save query</button>
          </form>
        </div>
      )}
    </Dropdown>
  );
};
