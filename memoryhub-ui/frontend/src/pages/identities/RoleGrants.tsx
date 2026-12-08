import React, { useState } from 'react';
import { identitiesApi } from '@/api/identities';
import { ErrorState, SkLines, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { errorMessage } from '@/utils/format';

/** Memory role scopes for one agent; dashboard admin status is a separate grant. */
export const RoleGrants: React.FC<{ clientId: string; canManage: boolean }> = ({ clientId, canManage }) => {
  const toast = useToast();
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const { data, error, loading, reload } = useApi(() => identitiesApi.identityRoles(clientId), [clientId]);
  const { data: available } = useApi(() => identitiesApi.roleScopes(), [clientId]);
  const grant = async () => {
    const role = name.trim();
    if (!role) return;
    setBusy(true);
    setProblem(null);
    try {
      await identitiesApi.assignIdentityRole(clientId, role);
      setName('');
      reload();
      toast(`Role ${role} assigned.`);
    } catch (e) {
      setProblem(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const revoke = async (role: string) => {
    setBusy(true);
    setProblem(null);
    try {
      await identitiesApi.revokeIdentityRole(clientId, role);
      reload();
      toast(`Role ${role} revoked.`);
    } catch (e) {
      setProblem(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  return <section aria-label="Role scopes">
    <b className="sm">Role scopes</b>
    {loading && !data ? <SkLines lines={2} /> : error ? <ErrorState error={error} onRetry={reload} compact /> :
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 8 }}>
        {data?.items.length ? data.items.map((role) => <span className="code" key={role}>{role}
          {canManage && <button type="button" className="link-btn" style={{ marginLeft: 6 }} disabled={busy}
            aria-label={`Revoke ${role}`} onClick={() => void revoke(role)}>×</button>}
        </span>) : <span className="sm muted">No role scopes assigned.</span>}
      </div>}
    {canManage && <form style={{ display: 'flex', gap: 8, marginTop: 10 }} onSubmit={(e) => { e.preventDefault(); void grant(); }}>
      <label className="vh" htmlFor="identity-role">Role scope</label>
      <input className="in" id="identity-role" list="identity-role-options" value={name} onChange={(e) => setName(e.target.value)}
        pattern="[a-z][a-z0-9_.:-]*" maxLength={100} placeholder="Role name" />
      <datalist id="identity-role-options">{available?.items.map((role) => <option value={role} key={role} />)}</datalist>
      <button type="submit" className="btn bp sm" disabled={busy || !name.trim()}>Assign</button>
    </form>}
    {problem && <p className="sm err" role="alert">{problem}</p>}
    <p className="hint">These grants control access to role-scoped memories. They do not grant dashboard administrator access.</p>
  </section>;
};
