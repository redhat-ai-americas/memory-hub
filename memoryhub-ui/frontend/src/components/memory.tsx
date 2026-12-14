import React, { useState } from 'react';
import { ApiError } from '@/api/http';
import { memoriesApi } from '@/api/memories';
import { ConfirmModal } from '@/pages/common';
import type { MemoryCapabilities, MemoryLifecycle, PendingRequest } from '@/types';
import { fmtInt } from '@/utils/format';

/**
 * Memory pieces shared by the Memory browser and the memory page: the
 * lifecycle state, open lifecycle requests, the actions a memory offers and
 * the moderation dialogs. Which action is offered comes from the server's
 * capabilities (Core memory views), never from the role or the tab.
 */

type LifecycleSource = { lifecycle?: MemoryLifecycle; status: string; deleted_at?: string | null };

/** The memory's state; servers before #772 send only status and deleted_at. */
export const lifecycleOf = (m: LifecycleSource): MemoryLifecycle =>
  m.lifecycle ?? (m.deleted_at ? 'deleted' : m.status === 'quarantined' ? 'quarantined' : 'active');

export const LIFECYCLE_LABEL: Record<MemoryLifecycle, string> = {
  active: 'Active',
  quarantined: 'Quarantined',
  deleted: 'Deleted',
};

/** Nothing for a live memory; a red or grey label when it is held or deleted. */
export const LifecycleBadge: React.FC<{ memory: LifecycleSource }> = ({ memory }) => {
  const state = lifecycleOf(memory);
  if (state === 'active') return null;
  return <span className={`lbl ${state === 'quarantined' ? 'red' : 'g'}`}>{state === 'quarantined' ? 'quarantined' : 'deleted'}</span>;
};

const PENDING_LABEL: Record<PendingRequest['kind'], [string, string]> = {
  restore: ['Restore requested', 'You asked to restore it'],
  hard_delete: ['Removal for good requested', 'You asked to remove it for good'],
};

/** Open restore and hard-delete requests. Who asked is never shown, only whether it was you. */
export const PendingBadges: React.FC<{ pending?: PendingRequest[] }> = ({ pending }) => (
  <>
    {(pending ?? []).map((r) => (
      <span key={r.kind} className="lbl ylw" title="Waiting for a moderator's decision in the review queue">
        {PENDING_LABEL[r.kind][r.mine ? 1 : 0]}
      </span>
    ))}
  </>
);

export type MemoryAction = keyof Omit<MemoryCapabilities, 'promote'> | 'promote';

/** Whether every memory in a selection offers the action (an empty selection offers nothing). */
export const allCan = (items: { capabilities?: MemoryCapabilities }[], action: MemoryAction): boolean =>
  items.length > 0 &&
  items.every((m) => {
    const value = m.capabilities?.[action];
    return Array.isArray(value) ? value.length > 0 : Boolean(value);
  });

const plural = (n: number, one: string, many: string) => `${fmtInt(n)} ${n === 1 ? one : many}`;

/** Quarantine: agents stop receiving the memories at once; a moderator releases them. */
export const QuarantineModal: React.FC<{
  ids: string[];
  onClose: () => void;
  onDone: (message: string) => void;
}> = ({ ids, onClose, onDone }) => {
  const [reason, setReason] = useState('');
  return (
    <ConfirmModal
      title={`Quarantine ${plural(ids.length, 'memory', 'memories')}?`}
      confirmLabel="Quarantine"
      danger
      onClose={onClose}
      onConfirm={async () => {
        const res = await memoriesApi.bulk({ action: 'quarantine', ids, reason: reason.trim() || undefined });
        onDone(`${plural(res.done.length, 'memory', 'memories')} quarantined — agents stop receiving ${ids.length === 1 ? 'it' : 'them'}.`);
      }}
    >
      Agents stop receiving {ids.length === 1 ? 'it' : 'them'} at once. Quarantined memories wait in the Quarantined tab, where a moderator releases them. Audited.
      <div className="f" style={{ marginTop: 12 }}>
        <label htmlFor="quarantine-reason">Reason</label>
        <input
          id="quarantine-reason"
          className="in"
          maxLength={500}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder="e.g. Contains a customer contract number"
        />
      </div>
    </ConfirmModal>
  );
};

/** Release from quarantine: agents receive the memories again. */
export const ReleaseModal: React.FC<{
  ids: string[];
  onClose: () => void;
  onDone: (message: string) => void;
}> = ({ ids, onClose, onDone }) => {
  const [reason, setReason] = useState('');
  return (
    <ConfirmModal
      title={`Release ${plural(ids.length, 'memory', 'memories')} from quarantine?`}
      confirmLabel="Release"
      onClose={onClose}
      onConfirm={async () => {
        const res = await memoriesApi.bulk({ action: 'restore', ids, reason: reason.trim() || undefined });
        onDone(`${plural(res.done.length, 'memory', 'memories')} released — agents get ${ids.length === 1 ? 'it' : 'them'} again.`);
      }}
    >
      Agents receive {ids.length === 1 ? 'it' : 'them'} again from the next search. Audited.
      <div className="f" style={{ marginTop: 12 }}>
        <label htmlFor="release-reason">Reason</label>
        <input id="release-reason" className="in" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Optional" />
      </div>
    </ConfirmModal>
  );
};

/**
 * Removal for good is decided by two moderators: this one asks with a reason,
 * a second one approves in the review queue. Only then are the memory, every
 * version and every branch removed; the audit keeps a content hash.
 */
export const HardDeleteRequestModal: React.FC<{
  memory: { id: string; stub: string; redacted?: boolean };
  onClose: () => void;
  onDone: (message: string) => void;
}> = ({ memory, onClose, onDone }) => {
  const [reason, setReason] = useState('');
  return (
    <ConfirmModal
      title="Ask to remove this memory for good?"
      confirmLabel="Send request"
      danger
      confirmDisabled={!reason.trim()}
      onClose={onClose}
      onConfirm={async () => {
        try {
          await memoriesApi.requestHardDelete(memory.id, reason.trim());
        } catch (err) {
          if (err instanceof ApiError && err.status === 409) throw new Error('A request to remove this memory for good is already open.');
          throw err;
        }
        onDone('Request sent — a second moderator decides in the review queue.');
      }}
    >
      {memory.redacted ? 'This memory' : <b>“{memory.stub}”</b>} and every version and branch of it would be removed for good. A second moderator decides in the review
      queue; nothing changes until then. The audit log keeps the reason and a content hash, never the content.
      <div className="f" style={{ marginTop: 12 }}>
        <label htmlFor="hard-delete-reason">Reason (required)</label>
        <textarea
          id="hard-delete-reason"
          className="in"
          rows={3}
          maxLength={2000}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder="e.g. Contains a leaked credential"
        />
      </div>
    </ConfirmModal>
  );
};

const requestError = (err: unknown, duplicate: string) => {
  if (err instanceof ApiError && err.status === 409) return new Error(duplicate);
  return err;
};

/**
 * The author of a removed memory asks for it back. A moderator of its scope
 * decides in the review queue; the request shows in My requests.
 */
export const RestoreRequestModal: React.FC<{
  memory: { id: string; lifecycle: MemoryLifecycle };
  onClose: () => void;
  onDone: (message: string) => void;
}> = ({ memory, onClose, onDone }) => {
  const [reason, setReason] = useState('');
  return (
    <ConfirmModal
      title="Ask to restore this memory?"
      confirmLabel="Send request"
      onClose={onClose}
      onConfirm={async () => {
        try {
          await memoriesApi.requestRestore(memory.id, reason.trim());
        } catch (err) {
          throw requestError(err, 'You have already asked to restore this memory.');
        }
        onDone('Request sent — a moderator decides; follow it in My requests.');
      }}
    >
      {memory.lifecycle === 'deleted'
        ? 'It was deleted. If a moderator approves, it comes back with every version and branch deleted with it.'
        : 'A moderator quarantined it. If a moderator approves, agents receive it again.'}
      <div className="f" style={{ marginTop: 12 }}>
        <label htmlFor="restore-reason">Why it should come back</label>
        <textarea id="restore-reason" className="in" rows={3} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Optional" />
      </div>
    </ConfirmModal>
  );
};

const TARGET_LABEL: Record<string, string> = { project: 'A project', organizational: 'The organization' };

/** Ask reviewers to share a memory more widely; the targets come from the memory's capabilities. */
export const PromoteRequestModal: React.FC<{
  memory: { id: string; scope: string };
  targets: string[];
  projects: string[];
  onClose: () => void;
  onDone: (message: string) => void;
}> = ({ memory, targets, projects, onClose, onDone }) => {
  const [target, setTarget] = useState(targets[0] ?? '');
  const [project, setProject] = useState(projects[0] ?? '');
  const [reason, setReason] = useState('');
  const needsProject = target === 'project';
  return (
    <ConfirmModal
      title="Propose a promotion?"
      confirmLabel="Send request"
      confirmDisabled={!target || (needsProject && !project)}
      onClose={onClose}
      onConfirm={async () => {
        try {
          await memoriesApi.requestPromotion(memory.id, { target_scope: target, project: needsProject ? project : undefined, reason: reason.trim() || undefined });
        } catch (err) {
          throw requestError(err, 'You have already proposed this promotion.');
        }
        onDone('Promotion proposed — reviewers decide; follow it in My requests.');
      }}
    >
      Reviewers of the target decide. Until then nothing changes, and agents keep receiving this memory where they do today.
      {memory.scope === 'user' && needsProject && (
        <p className="sm muted" role="note">
          By submitting, you let reviewers authorized for this project see this personal memory in the review request. It remains hidden from the general Admin memory browser.
        </p>
      )}
      <div className="f" style={{ marginTop: 12 }}>
        <label htmlFor="promote-target">Share with</label>
        <select id="promote-target" className="in" value={target} onChange={(e) => setTarget(e.target.value)}>
          {targets.map((t) => (
            <option key={t} value={t}>
              {TARGET_LABEL[t] ?? t}
            </option>
          ))}
        </select>
      </div>
      {needsProject && (
        <div className="f">
          <label htmlFor="promote-project">Project</label>
          {projects.length ? (
            <select id="promote-project" className="in" value={project} onChange={(e) => setProject(e.target.value)}>
              {projects.map((p) => (
                <option key={p}>{p}</option>
              ))}
            </select>
          ) : (
            <span className="sm muted">You are not a member of a project yet.</span>
          )}
        </div>
      )}
      <div className="f">
        <label htmlFor="promote-reason">Why</label>
        <textarea id="promote-reason" className="in" rows={3} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Optional" />
      </div>
    </ConfirmModal>
  );
};
