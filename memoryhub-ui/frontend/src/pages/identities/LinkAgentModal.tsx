import React, { useState } from 'react';
import { identitiesApi } from '@/api/identities';
import { Modal } from '@/components/ui';
import type { IdentityView } from '@/types/identities';
import { errorMessage } from '@/utils/format';

/** A person links an agent they already run, proving it with one of its API keys (POST /api/identities/link). */
export const LinkAgentModal: React.FC<{ onClose: () => void; onLinked: (identity: IdentityView) => void }> = ({ onClose, onLinked }) => {
  const [apiKey, setApiKey] = useState('');
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true);
    setErr(null);
    try {
      onLinked(await identitiesApi.linkAgent(apiKey.trim()));
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal
      title="Link an existing agent"
      onClose={onClose}
      actions={
        <>
          <button type="button" className="btn bp" disabled={busy || !apiKey.trim()} onClick={submit}>
            {busy ? 'Checking…' : 'Link agent'}
          </button>
          <button type="button" className="btn bg" onClick={onClose}>
            Cancel
          </button>
        </>
      }
    >
      <p className="sm muted" style={{ margin: 0 }}>
        Prove the agent is yours with one of its active API keys. The key is checked with the auth service and not stored. An agent that already belongs to
        someone cannot be linked; ask a platform admin to reassign it.
      </p>
      <div className="f">
        <label htmlFor="link-key">Agent API key</label>
        <input
          id="link-key"
          className="in mono"
          type="password"
          autoComplete="off"
          value={apiKey}
          onChange={(e) => setApiKey(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && apiKey.trim() && !busy && void submit()}
        />
      </div>
      {err && (
        <div className="alert err-a" role="alert">
          {err}
        </div>
      )}
    </Modal>
  );
};
