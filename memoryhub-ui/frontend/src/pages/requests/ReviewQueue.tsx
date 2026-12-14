import React, { useState } from "react";
import { ApiError } from "@/api/client";
import { requestsApi } from "@/api/requests";
import { useApp } from "@/components/Shell";
import { Empty, ErrorState, Seg, SkLines, useToast } from "@/components/ui";
import { useApi } from "@/hooks/useApi";
import { navigate, type HashRoute } from "@/hooks/useHashRoute";
import type {
  ReviewKind,
  ReviewQueueResponse,
  ReviewRequestDetail,
  ReviewRequestItem,
} from "@/types/requests";
import {
  errorMessage,
  fmtMonthDay,
  fmtRelative,
  shortId,
} from "@/utils/format";
import { ConfirmModal, memoryHref } from "../common";
import { roleLabel, ScopeStep } from "./shared";

export const REVIEW_KIND: Record<ReviewKind, string> = {
  promotion: "Promotion",
  shared_knowledge: "Shared knowledge",
  project_access: "Project access",
  restore: "Restore",
  hard_delete: "Hard delete",
};
export const REVIEW_KINDS = Object.keys(REVIEW_KIND) as ReviewKind[];

const APPROVE_LABEL: Record<ReviewKind, string> = {
  promotion: "Approve and promote",
  shared_knowledge: "Approve and publish",
  project_access: "Approve and add member",
  restore: "Approve and restore",
  hard_delete: "Remove for good",
};

const HISTORY_LABEL: Record<string, string> = {
  "request.created": "Submitted",
  "request.read": "Opened by a reviewer",
  "request.assigned": "Taken",
  "request.unassigned": "Handed back",
  "request.decided": "Decided",
  "request.withdrawn": "Withdrawn",
};

export type QueueView = "open" | "mine" | "decided";

/**
 * The requests a reviewer may decide (GET /api/review, #749): a list and the
 * selected request. Admins see it as the Review queue; a person who manages a
 * project sees the project-access requests to it under My requests. Params
 * are prefixed (`prefix`) so the page that embeds it keeps its own.
 */
export const ReviewQueue: React.FC<{
  route: HashRoute;
  view: QueueView;
  prefix?: string;
  allowedKinds?: ReviewKind[];
  memoryStatus?: 'quarantined';
  showKindFilter?: boolean;
  onChanged?: () => void;
}> = ({ route, view, prefix = "", allowedKinds = REVIEW_KINDS, memoryStatus, showKindFilter = true, onChanged }) => {
  const { refreshCounts } = useApp();
  const p = (name: string) => `${prefix}${name}`;
  const rawKind = route.params.get(p("kind"));
  const kind = allowedKinds.includes(rawKind as ReviewKind)
    ? (rawKind as ReviewKind)
    : "";
  const requestedPage = Number(route.params.get(p("page")) ?? "1");
  const page =
    Number.isSafeInteger(requestedPage) && requestedPage > 0
      ? requestedPage
      : 1;
  const selectedId = route.params.get(p("id"));
  const { data, error, loading, reload } = useApi<ReviewQueueResponse>(
    () =>
      requestsApi.reviewQueue({
        state: view === "decided" ? "decided" : "open",
        assigned: view === "mine" ? "me" : undefined,
        kind: kind ? [kind] : allowedKinds,
        memory_status: memoryStatus,
        page,
      }),
    [view, kind, page, allowedKinds.join(","), memoryStatus],
    30000,
  );
  const setParams = (changes: Record<string, string | undefined>) => {
    const next = new URLSearchParams(route.params);
    Object.entries(changes).forEach(([k, v]) =>
      v ? next.set(p(k), v) : next.delete(p(k)),
    );
    navigate(route.path, next, { replace: true });
  };
  const items = data?.items ?? [];
  const pages = Math.max(
    1,
    Math.ceil((data?.total ?? 0) / (data?.per_page ?? 50)),
  );
  // Nothing opens on its own: opening a request is recorded as a read the requester sees.
  const selected = items.find((i) => i.id === selectedId);
  const changed = () => {
    reload();
    refreshCounts();
    onChanged?.();
  };

  return (
    <>
      {showKindFilter && <div className="filters">
        <Seg<ReviewKind | "">
          label="Request type"
          value={kind}
          onChange={(v) =>
            setParams({ kind: v || undefined, page: undefined, id: undefined })
          }
          options={[
            { value: "", label: "All types" },
            ...allowedKinds.filter(
              (k) => !data || data.counts[k] > 0 || k === kind,
            ).map((k) => ({
              value: k,
              label:
                view !== "decided" && data
                  ? `${REVIEW_KIND[k]} (${data.counts[k]})`
                  : REVIEW_KIND[k],
            })),
          ]}
        />
      </div>}
      {error && !data ? (
        <div className="card">
          <ErrorState
            error={error}
            onRetry={reload}
            title={
              error instanceof ApiError && error.status === 404
                ? "The review queue is not available on this server yet"
                : "The review queue could not be loaded"
            }
          />
        </div>
      ) : (
        <div className="row-wrap rq-layout">
          <aside className="rq-list card" aria-label="Requests">
            {loading && !data ? (
              <SkLines lines={6} />
            ) : items.length === 0 ? (
              <Empty
                compact
                title={
                  view === "decided"
                    ? "Nothing decided yet"
                    : view === "mine"
                      ? "Nothing assigned to you"
                      : "Nothing to review"
                }
              >
                {view === "decided"
                  ? "Requests you or other reviewers decided are kept here."
                  : view === "mine"
                    ? "Take a request to show others you are on it."
                    : "Requests you may decide appear here when someone submits one."}
              </Empty>
            ) : (
              items.map((i) => (
                <button
                  key={i.id}
                  type="button"
                  data-review={i.id}
                  className={`rq-item ${selected?.id === i.id ? "on" : ""}`}
                  onClick={() => setParams({ id: i.id })}
                >
                  <div className="rq-item-head">
                    <b>{i.title}</b>
                    <span className="sm muted">
                      {i.requested_at ? fmtRelative(i.requested_at) : "Private request"}
                    </span>
                  </div>
                  <div className="sm rq-item-sub">
                    {REVIEW_KIND[i.kind]} · {i.requested_by ?? "Memory owner"}
                    {i.state === "decided" ? (
                      <>
                        {" "}
                        · {i.outcome === "approved" ? "approved" : "rejected"}
                      </>
                    ) : i.assigned_to ? (
                      <>
                        {" "}
                        · taken by{" "}
                        {i.assigned_to === data?.viewer ? "you" : i.assigned_to}
                      </>
                    ) : null}
                  </div>
                </button>
              ))
            )}
            {pages > 1 && (
              <nav
                aria-label="Review pages"
                style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 12 }}
              >
                <button
                  type="button"
                  className="btn bs sm"
                  disabled={page <= 1}
                  onClick={() => setParams({ page: String(page - 1), id: undefined })}
                >
                  Previous
                </button>
                <span className="sm muted">Page {page} of {pages}</span>
                <button
                  type="button"
                  className="btn bs sm"
                  disabled={page >= pages}
                  onClick={() => setParams({ page: String(page + 1), id: undefined })}
                >
                  Next
                </button>
              </nav>
            )}
          </aside>
          <div className="rq-main">
            <section
              className="card rq-detail"
              aria-label="Request under review"
            >
              {selected ? (
                <RequestReview
                  key={selected.id}
                  summary={selected}
                  viewer={data?.viewer ?? ""}
                  onChanged={changed}
                />
              ) : loading && !data ? (
                <SkLines lines={10} />
              ) : (
                <Empty compact title={items.length ? 'Pick a request' : 'Nothing selected'}>
                  {items.length ? 'Opening a request shows its record and is logged for the requester.' : 'Requests appear on the left.'}
                </Empty>
              )}
            </section>
          </div>
        </div>
      )}
    </>
  );
};

/** Where the request starts and what it asks for. */
const Ask: React.FC<{ r: ReviewRequestItem }> = ({ r }) =>
  r.kind === "project_access" ? (
    <span className="chain">
      <ScopeStep scope="project" label={r.project} />
      {r.project_role && (
        <span className="sm"> · {roleLabel(r.project_role)}</span>
      )}
    </span>
  ) : r.kind === "restore" || r.kind === "hard_delete" ? (
    <span className="chain">
      <ScopeStep
        scope={r.memory_scope}
        label={r.memory_scope === "project" ? r.memory_scope_id : null}
      />
      {r.memory?.deleted && <span className="lbl red">Deleted</span>}
      {r.memory?.status === "quarantined" && (
        <span className="lbl ylw">Quarantined</span>
      )}
    </span>
  ) : (
    <span className="chain">
      <ScopeStep
        scope={r.memory_scope}
        label={r.memory_scope === "project" ? r.memory_scope_id : null}
      />
      <span className="muted" aria-label="to">
        →
      </span>
      <ScopeStep
        scope={r.target_scope}
        label={r.target_scope === "project" ? r.target_scope_id : null}
      />
    </span>
  );

const RequestReview: React.FC<{
  summary: ReviewRequestItem;
  viewer: string;
  onChanged: () => void;
}> = ({ summary, viewer, onChanged }) => {
  const toast = useToast();
  const { data, error, loading, reload } = useApi<ReviewRequestDetail>(
    () => requestsApi.reviewRequest(summary.id),
    [summary.id],
  );
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  // Changes made here update the view in place: fetching the request again would record another read.
  const [local, setLocal] = useState<Partial<ReviewRequestItem>>({});
  const r = { ...(data ?? summary), ...local };
  const open = r.state === "open";
  const mine = r.assigned_to === viewer;
  const canDecide = comment.trim().length > 0;

  const act = async (
    run: () => Promise<Partial<ReviewRequestItem>>,
    done: string,
  ) => {
    setBusy(true);
    setErr(null);
    try {
      const changes = await run();
      setLocal((prev) => ({ ...prev, ...changes }));
      toast(done);
      onChanged();
    } catch (e) {
      setErr(
        e instanceof ApiError && e.status === 501
          ? `This server cannot apply ${REVIEW_KIND[r.kind].toLowerCase()} decisions yet.`
          : errorMessage(e),
      );
    } finally {
      setBusy(false);
    }
  };
  const decide = (decision: "approve" | "reject") =>
    act(
      () =>
        requestsApi.decideReview(r.id, decision, comment.trim()),
      decision === "approve" ? "Request approved." : "Request rejected.",
    );

  return (
    <>
      <div className="rq-head">
        <div>
          <div className="sm muted">
            {REVIEW_KIND[r.kind]} ·{" "}
            <span className="mono">{shortId(r.id, "req")}</span>
          </div>
          <h2 className="rq-title">{r.title}</h2>
        </div>
        {open && (
          <button
            type="button"
            className="btn bs sm"
            disabled={busy}
            onClick={() =>
              act(
                () => requestsApi.assignReview(r.id, !mine),
                mine ? "Handed back." : "You took this request.",
              )
            }
          >
            {mine
              ? "Hand back"
              : r.assigned_to
                ? `Take over from ${r.assigned_to}`
                : "Take"}
          </button>
        )}
      </div>
      <dl className="rq-facts" style={{ margin: 0 }}>
        <div>
          <dt className="sm muted">Requested by</dt>
          <dd style={{ margin: 0 }}>
            {r.requested_by ?? "Memory owner"}
            {r.requested_at ? ` · ${fmtMonthDay(r.requested_at)}` : ""}
          </dd>
        </div>
        <div>
          <dt className="sm muted">Asks for</dt>
          <dd style={{ margin: 0 }}>
            <Ask r={r} />
          </dd>
        </div>
        <div>
          <dt className="sm muted">Status</dt>
          <dd style={{ margin: 0 }}>
            {r.state === "decided" ? (
              <span
                className={`lbl ${r.outcome === "approved" ? "grn" : "red"}`}
              >
                {r.outcome === "approved" ? "Approved" : "Rejected"}
              </span>
            ) : r.state === "withdrawn" ? (
              <span className="lbl">Withdrawn</span>
            ) : r.assigned_to ? (
              <span className="lbl ylw">
                Taken by {mine ? "you" : r.assigned_to}
              </span>
            ) : (
              <span className="lbl ylw">Waiting</span>
            )}
          </dd>
        </div>
      </dl>
      {r.reason && (
        <div className="rq-mem">
          <div className="sm muted">Why, in the requester’s words</div>
          <p>{r.reason}</p>
        </div>
      )}
      {r.memory_scope === "user" && !r.memory && (
        <div className="rq-hidden" role="note">
          This personal memory is unavailable to preview. Only current and
          active memories are shown; the owner's identity and activity remain
          private.
        </div>
      )}
      {r.memory?.scope === "user" && !r.memory.redacted && (
        <div className="rq-hidden" role="note">
          This personal memory is visible here because its owner submitted it
          for promotion to {r.target_scope_id}. It is not available in the
          general Admin memory browser.
        </div>
      )}
      {r.memory &&
        (r.memory.redacted ? (
          <div className="rq-hidden">
            Content hidden. This memory is personal; its content is not shown to
            Admins.
          </div>
        ) : (
          <div className="rq-mem">
            <div className="sm muted mono">
              {shortId(r.memory.id)} · v{r.memory.version}
              {r.memory.is_current ? "" : " · not the current version"}
            </div>
            <p>{r.memory.content ?? r.memory.stub}</p>
            {!r.memory.deleted && r.memory.scope !== "user" && (
              <a className="sm" href={memoryHref(r.memory.id)}>
                Open memory
              </a>
            )}
          </div>
        ))}
      {r.state === "decided" && (
        <div className="rq-mem">
          <div className="sm muted">
            Decided by {r.decided_by}
            {r.decided_at ? ` · ${fmtMonthDay(r.decided_at)}` : ""}
          </div>
          <p>{r.decision_reason || "No reason given."}</p>
        </div>
      )}
      {open && (
        <div className="rq-decide">
          <div>
            <label htmlFor="rv-comment" className="flabel">
              Reason (required; the requester sees it)
            </label>
            <textarea
              id="rv-comment"
              className="in"
              rows={3}
              maxLength={2000}
              required
              value={comment}
              onChange={(e) => setComment(e.target.value)}
            />
          </div>
          <div className="rq-actions">
            {r.kind === "hard_delete" ? (
              <button
                type="button"
                className="btn bd"
                disabled={busy || !canDecide}
                onClick={() => setConfirmRemove(true)}
              >
                {APPROVE_LABEL[r.kind]}
              </button>
            ) : (
              <button
                type="button"
                className="btn bp"
                disabled={busy || !canDecide}
                onClick={() => decide("approve")}
              >
                {APPROVE_LABEL[r.kind]}
              </button>
            )}
            <button
              type="button"
              className="btn bs"
              disabled={busy || !canDecide}
              onClick={() => decide("reject")}
            >
              Reject
            </button>
          </div>
          {err && (
            <div className="alert err-a" role="alert">
              {err}
            </div>
          )}
          <p className="sm muted" style={{ margin: 0 }}>
            The decision and the change it makes are saved together. Nobody
            decides their own request.
          </p>
        </div>
      )}
      <section aria-label="History">
        <b className="sm">History</b>
        {r.memory_scope === "user" ? (
          <p className="sm muted">Private activity is not shown to reviewers.</p>
        ) : error && !data ? (
          <p className="sm muted">{errorMessage(error)}</p>
        ) : loading && !data ? (
          <SkLines lines={3} />
        ) : (
          <ol className="sm" style={{ margin: "6px 0 0", paddingLeft: 18 }}>
            {(data?.history ?? []).map((h, n) => (
              <li key={n}>
                {HISTORY_LABEL[h.event_type] ?? h.event_type}
                {h.outcome ? ` (${h.outcome})` : ""} · {h.actor_id} ·{" "}
                {fmtRelative(h.timestamp)}
              </li>
            ))}
          </ol>
        )}
      </section>
      {confirmRemove && (
        <ConfirmModal
          title="Remove this memory for good?"
          confirmLabel="Remove for good"
          danger
          onClose={() => setConfirmRemove(false)}
          onConfirm={async () => {
            await requestsApi.decideReview(
              r.id,
              "approve",
              comment.trim(),
            );
            toast("Memory removed for good.");
            reload();
            onChanged();
          }}
        >
          Every version and descendant of <b>{r.title}</b> is deleted and cannot
          be restored. The audit log keeps a record of the removal.
        </ConfirmModal>
      )}
    </>
  );
};

/** Pending items for the menu badge and page tabs: open requests plus open contradiction reports. */
export const pendingCount = (
  counts: ReviewQueueResponse["counts"] | undefined,
  kinds: readonly string[] = [...REVIEW_KINDS, "contradiction"],
) =>
  counts
    ? kinds.reduce((sum, k) => sum + (counts[k as keyof typeof counts] ?? 0), 0)
    : null;
