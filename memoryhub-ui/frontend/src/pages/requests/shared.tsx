import React, { useState } from "react";
import { api, ApiError } from "@/api/client";
import { requestsApi } from "@/api/requests";
import { Icon, Modal, ScopeLabel, useToast } from "@/components/ui";
import { useApi } from "@/hooks/useApi";
import { buildHash } from "@/hooks/useHashRoute";
import type { ProjectRow } from "@/types";
import type {
  DuplicateRequestDetail,
  MyRequest,
  MyRequestKind,
} from "@/types/requests";
import { errorMessage, fmtMonthDay, shortId } from "@/utils/format";
import { MemoryPicker, memoryHref } from "../common";

/** Building blocks for requests, shared by My requests, the review queue, Overview and My activity. */

export const REQUEST_KIND: Record<MyRequestKind, string> = {
  promotion: "Promotion",
  shared_knowledge: "Shared knowledge",
  project_access: "Project access",
  restore: "Restore",
};

/** Project roles a person can ask for, in the words the Projects page uses. */
export const REQUESTABLE_ROLES: { value: string; label: string }[] = [
  { value: "member", label: "Contributor — read and write" },
  { value: "viewer", label: "Viewer — read only" },
  { value: "admin", label: "Project manager — manage members" },
];
const ROLE_LABEL: Record<string, string> = {
  member: "Contributor",
  viewer: "Viewer",
  admin: "Project manager",
};
export const roleLabel = (role: string | null) =>
  role ? (ROLE_LABEL[role] ?? role) : null;

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** The scope a request starts from and the one it asks for, as one label. */
export const ScopeStep: React.FC<{
  scope?: string | null;
  label?: string | null;
}> = ({ scope, label }) => {
  if (!scope) return null;
  if (scope === "quarantined")
    return <span className="lbl ylw">{label || "Quarantined"}</span>;
  if (scope === "deleted")
    return <span className="lbl red">{label || "Deleted"}</span>;
  return <ScopeLabel scope={scope}>{label || undefined}</ScopeLabel>;
};

export const ScopeChain: React.FC<{ r: MyRequest }> = ({ r }) => {
  if (r.kind === "project_access")
    return (
      <span className="chain">
        <ScopeStep scope="project" label={r.project} />
        {r.project_role && (
          <span className="sm"> · {roleLabel(r.project_role)}</span>
        )}
      </span>
    );
  return (
    <span className="chain">
      <ScopeStep scope={r.from_scope} label={r.from_label} />
      {r.from_scope && r.to_scope && (
        <span className="muted" aria-label="to">
          →
        </span>
      )}
      <ScopeStep scope={r.to_scope} label={r.to_label} />
    </span>
  );
};

/** Where a request stands: waiting (and for whom), approved, rejected or withdrawn. */
export const RequestStatus: React.FC<{ r: MyRequest; short?: boolean }> = ({
  r,
  short,
}) => {
  if (r.state === "withdrawn") return <span className="lbl">Withdrawn</span>;
  if (r.state === "decided")
    return r.outcome === "rejected" ? (
      <span className="lbl red">
        <Icon.X /> Rejected
      </span>
    ) : (
      <span className="lbl grn">
        <Icon.Check /> Approved
      </span>
    );
  return (
    <span className="lbl ylw pill-pending">
      <Icon.Clock />
      {short
        ? "Pending"
        : r.waiting_for === "project_owner"
          ? "Waiting for a Platform Admin"
          : "Waiting for review"}
    </span>
  );
};

/** The request's title, linked to its memory or project when there is one to open. */
export const RequestTitle: React.FC<{ r: MyRequest }> = ({ r }) =>
  r.memory_id && r.title !== "Memory not available" ? (
    <a href={memoryHref(r.memory_id)}>{r.title}</a>
  ) : r.project && r.kind === "project_access" ? (
    <a href={buildHash("/projects", { project: r.project })}>{r.title}</a>
  ) : (
    <span className="b6">{r.title}</span>
  );

export const requestIds = (r: MyRequest) => (
  <span className="mono hint">
    {shortId(r.id, "req")}
    {r.memory_id ? ` · ${shortId(r.memory_id)}` : ""}
  </span>
);

/** One line for a request: "Promote “Use metric units” to Organizational". */
export const RequestSentence: React.FC<{ r: MyRequest }> = ({ r }) => {
  if (r.kind === "project_access")
    return (
      <>
        Join project <b>{r.project}</b>
        {r.project_role ? ` as ${roleLabel(r.project_role)}` : ""}
      </>
    );
  if (r.kind === "promotion")
    return (
      <>
        Promote “{r.title}” to{" "}
        <ScopeStep scope={r.to_scope} label={r.to_label} />
      </>
    );
  if (r.kind === "restore") return <>Restore “{r.title}”</>;
  return (
    <>
      Share “{r.title}” as <ScopeStep scope={r.to_scope} label={r.to_label} />
    </>
  );
};

/** A 409 for an identical open request carries the id of the one already open. */
export const duplicateOf = (e: unknown): DuplicateRequestDetail | null => {
  if (!(e instanceof ApiError) || e.status !== 409) return null;
  try {
    const detail = JSON.parse(e.detail) as Partial<DuplicateRequestDetail>;
    return typeof detail.message === "string"
      ? { message: detail.message, request_id: detail.request_id ?? null }
      : null;
  } catch {
    return null;
  }
};

type PickedMemory = { id: string; stub: string; scope: string };

/**
 * Submit a request. The reviewer sees the submitted record only. Another page
 * can open it with a memory already chosen (`initialMemory`), for example a
 * deleted memory's Restore button.
 */
export const NewRequestModal: React.FC<{
  onClose: () => void;
  onCreated: (r: MyRequest) => void;
  onOpenExisting?: (id: string) => void;
  initialKind?: MyRequestKind;
  initialMemory?: PickedMemory | null;
  invited?: boolean;
}> = ({
  onClose,
  onCreated,
  onOpenExisting,
  initialKind = "promotion",
  initialMemory = null,
  invited = false,
}) => {
  const toast = useToast();
  const [kind, setKind] = useState<MyRequestKind>(initialKind);
  const [memory, setMemory] = useState<PickedMemory | null>(initialMemory);
  const [restoreId, setRestoreId] = useState(
    initialKind === "restore" && initialMemory ? initialMemory.id : "",
  );
  const [target, setTarget] = useState<"organizational" | "project">(
    invited ? "project" : "organizational",
  );
  const [targetProject, setTargetProject] = useState("");
  const [project, setProject] = useState("");
  const [projectRole, setProjectRole] = useState("member");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [duplicate, setDuplicate] = useState<DuplicateRequestDetail | null>(
    null,
  );
  const projects = useApi<{ items: ProjectRow[] }>(
    () => api.projects(false),
    [],
  );
  // Archived projects take no new members or memories (`archived` comes with Projects & teams, #755).
  const visible = (projects.data?.items ?? []).filter(
    (p) => !(p as ProjectRow & { archived?: boolean }).archived,
  );
  const joinable = visible.filter((p) => !p.my_role);
  const mine = visible.filter((p) => p.my_role);
  const promotes = kind === "promotion" || kind === "shared_knowledge";
  const restoreReady = UUID.test(restoreId.trim());
  const ready =
    kind === "project_access"
      ? Boolean(project)
      : kind === "restore"
        ? restoreReady
        : Boolean(memory) && (target !== "project" || Boolean(targetProject));

  const submit = async () => {
    setBusy(true);
    setErr(null);
    setDuplicate(null);
    try {
      const created = await requestsApi.submitRequest({
        kind,
        memory_id:
          kind === "restore"
            ? restoreId.trim()
            : promotes
              ? memory?.id
              : undefined,
        target_scope: promotes ? target : undefined,
        project:
          kind === "project_access"
            ? project
            : promotes && target === "project"
              ? targetProject
              : undefined,
        project_role: kind === "project_access" ? projectRole : undefined,
        reason: reason.trim() || undefined,
      });
      toast("Request submitted. You can follow it in My requests.");
      onCreated(created);
      onClose();
    } catch (e) {
      const dup = duplicateOf(e);
      if (dup) setDuplicate(dup);
      else setErr(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title="New request"
      onClose={onClose}
      actions={
        <>
          <button
            type="button"
            className="btn bp"
            disabled={!ready || busy}
            onClick={submit}
          >
            {busy ? "Submitting…" : "Submit request"}
          </button>
          <button type="button" className="btn bg" onClick={onClose}>
            Cancel
          </button>
        </>
      }
    >
      <div className="form-stack">
        <div>
          <label htmlFor="nr-kind" className="flabel">
            What do you need?
          </label>
          <select
            id="nr-kind"
            className="in"
            value={kind}
            onChange={(e) => setKind(e.target.value as MyRequestKind)}
            disabled={invited}
          >
            <option value="promotion">Promote a memory to a wider scope</option>
            <option value="shared_knowledge">
              Submit a memory as shared knowledge
            </option>
            <option value="project_access">Join a project</option>
            <option value="restore">
              Restore a quarantined or deleted memory
            </option>
          </select>
        </div>
        {promotes &&
          (memory ? (
            <div>
              <span className="flabel">Memory</span>
              <div className="chip">
                <ScopeLabel scope={memory.scope} />
                <span className="ellipsis" style={{ maxWidth: 320 }}>
                  {memory.stub}
                </span>
                {!invited && <button
                  type="button"
                  aria-label="Choose another memory"
                  onClick={() => setMemory(null)}
                >
                  ✕
                </button>}
              </div>
            </div>
          ) : (
            <div>
              <span className="flabel">Memory</span>
              <MemoryPicker
                onPick={setMemory}
                placeholder="Search your memories"
              />
            </div>
          ))}
        {kind === "restore" && (
          <div>
            <label htmlFor="nr-memory-id" className="flabel">
              Memory ID
            </label>
            <input
              id="nr-memory-id"
              className="in mono"
              value={restoreId}
              placeholder="00000000-0000-0000-0000-000000000000"
              onChange={(e) => setRestoreId(e.target.value)}
              aria-invalid={restoreId.trim() !== "" && !restoreReady}
            />
            <span className="hint">
              Deleted and quarantined memories are not listed in search; copy
              the ID from the memory or from My activity. Only your own or your
              agents’ memories can be asked back.
            </span>
          </div>
        )}
        {promotes && (
          <div>
            <label htmlFor="nr-target" className="flabel">
              Target scope
            </label>
            <select
              id="nr-target"
              className="in"
              value={target}
              disabled={invited}
              onChange={(e) =>
                setTarget(e.target.value as "organizational" | "project")
              }
            >
              <option value="organizational">Organizational</option>
              <option value="project">A project you belong to</option>
            </select>
          </div>
        )}
        {promotes && target === "project" && (
          <div>
            <label htmlFor="nr-target-project" className="flabel">
              Project
            </label>
            <select
              id="nr-target-project"
              className="in"
              value={targetProject}
              onChange={(e) => setTargetProject(e.target.value)}
            >
              <option value="">Choose a project</option>
              {mine.map((p) => (
                <option key={p.name} value={p.name}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>
        )}
        {kind === "project_access" && (
          <>
            <div>
              <label htmlFor="nr-project" className="flabel">
                Project
              </label>
              <select
                id="nr-project"
                className="in"
                value={project}
                onChange={(e) => setProject(e.target.value)}
              >
                <option value="">Choose a project</option>
                {joinable.map((p) => (
                  <option key={p.name} value={p.name}>
                    {p.name}
                  </option>
                ))}
              </select>
              {projects.data && joinable.length === 0 && (
                <p className="hint">
                  You are already a member of every project you can see.
                </p>
              )}
            </div>
            <div>
              <label htmlFor="nr-role" className="flabel">
                Role you ask for
              </label>
              <select
                id="nr-role"
                className="in"
                value={projectRole}
                onChange={(e) => setProjectRole(e.target.value)}
              >
                {REQUESTABLE_ROLES.map((r) => (
                  <option key={r.value} value={r.value}>
                    {r.label}
                  </option>
                ))}
              </select>
            </div>
          </>
        )}
        <div>
          <label htmlFor="nr-reason" className="flabel">
            Why (shown to the reviewer)
          </label>
          <textarea
            id="nr-reason"
            className="in"
            rows={3}
            maxLength={2000}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </div>
        <p className="hint" style={{ margin: 0 }}>
          A Platform Admin decides. For invited personal memories, the reviewer
          sees only a blinded request; the private source stays with its owner.
        </p>
        {duplicate && (
          <div className="alert" role="alert">
            <span>
              {duplicate.message}.{" "}
              {duplicate.request_id && onOpenExisting && (
                <button
                  type="button"
                  className="link-btn"
                  onClick={() => onOpenExisting(duplicate.request_id!)}
                >
                  Open it
                </button>
              )}
            </span>
          </div>
        )}
        {err && (
          <div className="alert err-a" role="alert">
            {err}
          </div>
        )}
      </div>
    </Modal>
  );
};

/** One request, opened by link (`?id=`), for example from a notification. */
export const RequestDetail: React.FC<{
  r: MyRequest;
  onClose: () => void;
  onWithdraw?: () => void;
}> = ({ r, onClose, onWithdraw }) => (
  <Modal
    title="Request"
    onClose={onClose}
    actions={
      r.state === "open" && onWithdraw ? (
        <button type="button" className="btn bs" onClick={onWithdraw}>
          Withdraw
        </button>
      ) : undefined
    }
  >
    <div className="form-stack">
      <div>
        <RequestSentence r={r} />
      </div>
      <dl
        className="id-facts"
        style={{
          display: "grid",
          gridTemplateColumns: "auto 1fr",
          gap: "6px 12px",
          margin: 0,
          fontSize: 13,
        }}
      >
        <dt className="muted">Status</dt>
        <dd style={{ margin: 0 }}>
          <RequestStatus r={r} />
        </dd>
        <dt className="muted">Type</dt>
        <dd style={{ margin: 0 }}>{REQUEST_KIND[r.kind]}</dd>
        <dt className="muted">Scope</dt>
        <dd style={{ margin: 0 }}>
          <ScopeChain r={r} />
        </dd>
        <dt className="muted">Submitted</dt>
        <dd style={{ margin: 0 }}>
          {fmtMonthDay(r.submitted_at)}
          {r.submitted_via ? ` · ${r.submitted_via}` : ""}
        </dd>
        {r.note && (
          <>
            <dt className="muted">Your note</dt>
            <dd style={{ margin: 0 }}>{r.note}</dd>
          </>
        )}
        {r.state === "decided" && (
          <>
            <dt className="muted">Decided</dt>
            <dd style={{ margin: 0 }}>
              {r.decided_by ?? "—"}
              {r.decided_at ? ` · ${fmtMonthDay(r.decided_at)}` : ""}
            </dd>
            <dt className="muted">Reason given</dt>
            <dd style={{ margin: 0 }}>{r.reason || "—"}</dd>
          </>
        )}
        {r.state === "withdrawn" && r.withdrawn_at && (
          <>
            <dt className="muted">Withdrawn</dt>
            <dd style={{ margin: 0 }}>{fmtMonthDay(r.withdrawn_at)}</dd>
          </>
        )}
      </dl>
      <div>{requestIds(r)}</div>
    </div>
  </Modal>
);
