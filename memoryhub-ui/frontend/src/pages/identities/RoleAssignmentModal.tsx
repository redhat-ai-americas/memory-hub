import React, { useState } from 'react';
import { identitiesApi } from '@/api/identities';
import { ErrorState, Modal, SkLines, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import type { AdminIdentityDirectoryRow, IdentityDirectoryPerson } from '@/types/identities';
import { errorMessage } from '@/utils/format';

type SubjectKind = 'person' | 'client';

export const RoleAssignmentModal: React.FC<{
  people: IdentityDirectoryPerson[];
  identities: AdminIdentityDirectoryRow[];
  initial?: { kind: SubjectKind; id: string };
  onClose: () => void;
  onChanged: () => void;
}> = ({ people, identities, initial, onClose, onChanged }) => {
  const toast = useToast();
  const [kind, setKind] = useState<SubjectKind>(initial?.kind ?? 'person');
  const [subjectId, setSubjectId] = useState(initial?.id ?? '');
  const [roleName, setRoleName] = useState('');
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const { data: directory, error, loading, reload } = useApi(
    () => identitiesApi.roleScopes(subjectId ? [subjectId] : []),
    [subjectId],
  );
  const options = kind === 'person'
    ? people.map((person) => ({ id: person.username, label: person.display_name || person.username, sublabel: person.username }))
    : identities.map((identity) => ({
      id: identity.client_id,
      label: identity.name || identity.client_id,
      sublabel: `${identity.client_id} · ${identity.identity_type === 'service' ? 'service identity' : 'user agent'}`,
    }));
  const assigned = subjectId ? directory?.subject_roles?.[subjectId] ?? [] : [];

  const changeRole = async (role: string, revoke: boolean) => {
    if (!subjectId) return;
    setBusy(true);
    setProblem(null);
    try {
      if (revoke) await identitiesApi.revokeRole(kind, subjectId, role);
      else await identitiesApi.assignRole(kind, subjectId, role);
      const created = !revoke && !directory?.items.includes(role);
      toast(revoke
        ? `Role ${role} removed from ${subjectId}.`
        : created ? `Memory role ${role} created and granted to ${subjectId}.` : `Role ${role} granted to ${subjectId}.`);
      setRoleName('');
      await reload();
      onChanged();
    } catch (cause) {
      setProblem(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title="Assign memory role" onClose={onClose}>
      <p className="hint">
        A memory role grants direct access to memories in the matching role scope through Core authorization. It
        does not grant dashboard, project-management, or OpenShift permissions. A new role is created by its first grant.
      </p>
      <div className="f">
        <label htmlFor="role-subject-kind">Assign to</label>
        <select id="role-subject-kind" className="in" value={kind} disabled={Boolean(initial)} onChange={(event) => {
          setKind(event.target.value as SubjectKind);
          setSubjectId('');
        }}>
          <option value="person">Person</option>
          <option value="client">Agent identity</option>
        </select>
      </div>
      <div className="f">
        <label htmlFor="role-subject">{kind === 'person' ? 'Person' : 'Agent identity'}</label>
        <select id="role-subject" className="in" value={subjectId} disabled={Boolean(initial)} onChange={(event) => setSubjectId(event.target.value)}>
          <option value="">Choose {kind === 'person' ? 'a person' : 'an identity'}</option>
          {options.map((option) => <option key={option.id} value={option.id}>{option.label} · {option.sublabel}</option>)}
        </select>
      </div>
      {subjectId && <section aria-label="Current memory roles" style={{ margin: '12px 0' }}>
        <b className="sm">Current memory roles</b>
        {loading && !directory ? <SkLines lines={1} /> : error ? <ErrorState error={error} onRetry={reload} compact /> :
          assigned.length ? <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 8 }}>
            {assigned.map((role) => <span className="code" key={role}>
              {role}
              <button type="button" className="link-btn" disabled={busy} aria-label={`Remove ${role} from ${subjectId}`}
                style={{ marginLeft: 6 }} onClick={() => void changeRole(role, true)}>×</button>
            </span>)}
          </div> : <p className="sm muted">No memory roles assigned.</p>}
      </section>}
      <div className="f">
        <label htmlFor="role-name">Memory role</label>
        <input id="role-name" className="in" list="memory-role-options" value={roleName} onChange={(event) => setRoleName(event.target.value)}
          pattern="[a-z][a-z0-9_.:-]*" maxLength={100} placeholder="e.g. curator" disabled={!subjectId || busy} />
        <datalist id="memory-role-options">{directory?.items.map((role) => <option key={role} value={role} />)}</datalist>
        <span className="hint">Use a lowercase name. If it is new, assigning it creates that role.</span>
      </div>
      {problem && <p className="sm err" role="alert">{problem}</p>}
      <div className="modal-actions">
        <button type="button" className="btn bp" disabled={busy || !subjectId || !roleName.trim()}
          onClick={() => void changeRole(roleName.trim(), false)}>{busy ? 'Saving…' : 'Assign role'}</button>
        <button type="button" className="btn bg" onClick={onClose}>Done</button>
      </div>
    </Modal>
  );
};
