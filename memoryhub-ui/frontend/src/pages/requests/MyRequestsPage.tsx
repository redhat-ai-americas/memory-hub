import React, { useState } from "react";
import { ApiError } from "@/api/client";
import { requestsApi } from "@/api/requests";
import { PageHeader, Tabs } from "@/components/Shell";
import {
  Empty,
  ErrorState,
  Icon,
  SkTable,
  useToast,
} from "@/components/ui";
import { useApi } from "@/hooks/useApi";
import { buildHash, navigate, type HashRoute } from "@/hooks/useHashRoute";
import type {
  MyRequest,
  MyRequestKind,
  MyRequestsResponse,
  ReceivedPromotionInvitation,
  RequestState,
} from "@/types/requests";
import { fmtMonthDay } from "@/utils/format";
import { ConfirmModal } from "../common";
import {
  NewRequestModal,
  REQUEST_KIND,
  RequestDetail,
  requestIds,
  RequestStatus,
  RequestTitle,
  ScopeChain,
} from "./shared";

const STATES: RequestState[] = ["open", "decided", "withdrawn"];
const KINDS = Object.keys(REQUEST_KIND) as MyRequestKind[];

/**
 * My requests (#719): everything the viewer submitted — promotions,
 * shared-knowledge submissions, project access and restores (GET
 * /api/me/requests, #748). A person submits and withdraws; a Platform Admin
 * decides in the review queue.
 */
const MyRequestsPage: React.FC<{ route: HashRoute }> = ({ route }) => {
  const toast = useToast();
  const rawTab = route.params.get("tab");
  const tab: RequestState = STATES.includes(rawTab as RequestState)
    ? (rawTab as RequestState)
    : "open";
  const rawKind = route.params.get("kind");
  const kind: MyRequestKind | "" = KINDS.includes(rawKind as MyRequestKind)
    ? (rawKind as MyRequestKind)
    : "";
  const openId = route.params.get("id");
  const { data, error, loading, reload } = useApi<MyRequestsResponse>(
    () => requestsApi.myRequests(tab),
    [tab],
    60000,
  );
  const recent = useApi<MyRequestsResponse | null>(
    () => tab === "open" ? requestsApi.myRequests("decided") : Promise.resolve(null),
    [tab],
    60000,
  );
  const detail = useApi<MyRequest | null>(
    () => (openId ? requestsApi.myRequest(openId) : Promise.resolve(null)),
    [openId],
  );
  const invitations = useApi<{ items: ReceivedPromotionInvitation[] }>(
    () => requestsApi.receivedPromotionInvitations(), [], 60000,
  );
  const [selectedInvitation, setSelectedInvitation] = useState<ReceivedPromotionInvitation | null>(null);
  const [creating, setCreating] = useState(route.params.get("new") === "1");
  const [withdrawing, setWithdrawing] = useState<MyRequest | null>(null);

  const setParams = (changes: Record<string, string | undefined>) => {
    const next = new URLSearchParams(route.params);
    Object.entries(changes).forEach(([k, v]) =>
      v ? next.set(k, v) : next.delete(k),
    );
    navigate("/review", next, { replace: true });
  };
  const changed = () => {
    reload();
    recent.reload();
    detail.reload();
  };

  const rows = (data?.items ?? [])
    .filter((r) => !kind || r.kind === kind)
    .sort((a, b) =>
      tab === "decided"
        ? (b.decided_at ?? "").localeCompare(a.decided_at ?? "")
        : tab === "withdrawn"
          ? (b.withdrawn_at ?? "").localeCompare(a.withdrawn_at ?? "")
          : b.submitted_at.localeCompare(a.submitted_at),
    );

  return (
    <>
      <PageHeader
        title="My requests"
        description="Everything you submitted: promotions, shared-knowledge submissions, project access and restore requests. A Platform Admin decides; you follow the status and see the reason."
        actions={
          <button
            type="button"
            className="btn bp"
            onClick={() => setCreating(true)}
          >
            <Icon.Plus />
            New request
          </button>
        }
        tabs={
          <Tabs<RequestState>
            label="Request state"
            value={tab}
            onChange={(t) =>
              setParams({
                tab: t === "open" ? undefined : t,
                kind: undefined,
                id: undefined,
              })
            }
            tabs={[
              {
                value: "open",
                label: "Open",
                count: data?.counts.open ?? null,
              },
              {
                value: "decided",
                label: "Decided",
                count: data?.counts.decided ?? null,
              },
              {
                value: "withdrawn",
                label: "Withdrawn",
                count: data?.counts.withdrawn ?? null,
              },
            ]}
          />
        }
      />
      <div className="body">
        <div className="alert" role="note">
          <Icon.Info
            stroke="#0066cc"
            style={{ flex: "none", marginTop: 1 }}
          />
          <div>
            <b>You can submit and withdraw, not decide.</b> Only your own
            submissions are listed here. A Platform Admin sees only the request
            metadata for personal memories. Their content stays private.
          </div>
        </div>
        {invitations.data && invitations.data.items.length > 0 && <section className="card" aria-label="Invitations to propose publication">
          <div className="ch"><h2 data-h="3">Invitations to propose publication</h2></div>
          <p className="sm muted">An owner invited you to propose publishing one personal memory to a project you belong to. A Platform Admin decides.</p>
          {invitations.data.items.map(invitation => <div className="row" key={invitation.id}>
            <span className="sm"><b>{invitation.stub}</b> · from {invitation.owner}</span>
            <button type="button" className="btn bs" onClick={() => setSelectedInvitation(invitation)}>Propose to a project</button>
          </div>)}
        </section>}
        {/* The design has no type filter; ?kind= from links still narrows the list. */}

        {error && !data ? (
          <div className="card">
            <ErrorState
              error={error}
              onRetry={reload}
              title={
                error instanceof ApiError && error.status === 404
                  ? "My requests is not available on this server yet"
                  : "Your requests could not be loaded"
              }
            />
          </div>
        ) : loading && !data ? (
          <div className="card">
            <SkTable rows={4} cols={5} />
          </div>
        ) : (
          <>
            <section className="card" style={{ minWidth: 0 }}>
              <div className="ch">
                <h2 data-h="3">
                  {tab === "open"
                    ? "Open"
                    : tab === "decided"
                      ? "Decided"
                      : "Withdrawn"}
                </h2>
                <span className="sm muted">
                  {rows.length} request{rows.length === 1 ? "" : "s"}
                </span>
              </div>
              {rows.length === 0 ? (
                <Empty
                  compact
                  title={
                    kind
                      ? "No requests of this type"
                      : tab === "open"
                        ? "Nothing waiting"
                        : tab === "decided"
                          ? "No decisions yet"
                          : "Nothing withdrawn"
                  }
                >
                  {kind
                    ? "Choose All types to see the rest."
                    : tab === "open"
                      ? "Promote a memory, ask to join a project or ask for a restore with New request."
                      : tab === "decided"
                        ? "Decided requests appear here with the reviewer’s reason."
                        : "Requests you withdraw before a decision are kept here."}
                </Empty>
              ) : tab === "decided" ? (
                <DecidedTable
                  rows={rows}
                  onOpen={(id) => setParams({ id })}
                />
              ) : (
                <RequestTable
                  rows={rows}
                  withdrawn={tab === "withdrawn"}
                  onOpen={(id) => setParams({ id })}
                  onWithdraw={setWithdrawing}
                />
              )}
            </section>
            {tab === "open" && (
              <div className="row-wrap">
                <section className="card" aria-label="Recently decided" style={{ flex: '999 1 560px', minWidth: 0 }}>
                  <div className="ch">
                    <h2 data-h="3">Recently decided</h2>
                    <a className="sm" href={buildHash('/review', { tab: 'decided' })}>All decided</a>
                  </div>
                  {recent.error ? <ErrorState error={recent.error} onRetry={recent.reload} compact /> :
                    recent.loading && !recent.data ? <SkTable rows={2} cols={4} /> :
                      recent.data?.items.length ?
                        <DecidedTable
                          rows={[...recent.data.items].sort((a, b) => (b.decided_at ?? '').localeCompare(a.decided_at ?? '')).slice(0, 3)}
                          onOpen={(id) => setParams({ tab: 'decided', id })}
                          recent
                        /> :
                        <p className="sm muted">No decisions yet.</p>}
                </section>
                <HowRequestsMove />
              </div>
            )}
          </>
        )}
      </div>

      {creating && (
        <NewRequestModal
          initialKind={route.params.get("kind") === "project_access" ? "project_access" : undefined}
          onClose={() => { setCreating(false); if (route.params.has("new")) setParams({ new: undefined }); }}
          onCreated={() =>
            tab === "open" ? reload() : setParams({ tab: undefined, new: undefined })
          }
          onOpenExisting={(id) => {
            setCreating(false);
            setParams({ id, tab: undefined, new: undefined });
          }}
        />
      )}
      {selectedInvitation && <NewRequestModal key={selectedInvitation.id} invited initialKind="promotion"
        initialMemory={{ id: selectedInvitation.memory_id, stub: selectedInvitation.stub, scope: 'user' }}
        onClose={() => setSelectedInvitation(null)} onCreated={changed}
        onOpenExisting={id => { setSelectedInvitation(null); setParams({ id, tab: undefined }); }} />}
      {openId && detail.data && !withdrawing && (
        <RequestDetail
          r={detail.data}
          onClose={() => setParams({ id: undefined })}
          onWithdraw={() => setWithdrawing(detail.data)}
        />
      )}
      {openId && detail.error && (
        <ConfirmModal
          title="Request not found"
          confirmLabel="Back to My requests"
          onConfirm={() => setParams({ id: undefined })}
          onClose={() => setParams({ id: undefined })}
        >
          This request is not one of yours, or it no longer exists.
        </ConfirmModal>
      )}
      {withdrawing && (
        <ConfirmModal
          title="Withdraw request?"
          confirmLabel="Withdraw"
          onClose={() => setWithdrawing(null)}
          onConfirm={async () => {
            await requestsApi.withdrawRequest(withdrawing.id);
            toast(
              "Request withdrawn. It is no longer open for review.",
            );
            changed();
          }}
        >
          <b>{withdrawing.title}</b> leaves the review queue. Nothing changes in
          your memory; you can submit it again later.
        </ConfirmModal>
      )}
    </>
  );
};

const RequestTable: React.FC<{
  rows: MyRequest[];
  withdrawn: boolean;
  onOpen: (id: string) => void;
  onWithdraw: (r: MyRequest) => void;
}> = ({ rows, withdrawn, onOpen, onWithdraw }) => (
  <div className="scroll">
    <table className="tbl" style={{ minWidth: 720 }}>
      <thead>
        <tr>
          <th>Request</th>
          <th>Type</th>
          <th>Target scope</th>
          <th>{withdrawn ? "Withdrawn" : "Submitted"}</th>
          <th>Status</th>
          {!withdrawn && (
            <th>
              <span className="vh">Actions</span>
            </th>
          )}
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.id} data-request={r.id}>
            <td style={{ minWidth: 180, maxWidth: 280 }}>
              <RequestTitle r={r} />
              <div>
                <button
                  type="button"
                  className="link-btn sm"
                  aria-label={`Details of ${r.title}`}
                  onClick={() => onOpen(r.id)}
                >
                  {requestIds(r)}
                </button>
              </div>
            </td>
            <td className="sm">{REQUEST_KIND[r.kind]}</td>
            <td>
              <ScopeChain r={r} />
            </td>
            <td className="sm">
              {withdrawn
                ? r.withdrawn_at
                  ? fmtMonthDay(r.withdrawn_at)
                  : "—"
                : fmtMonthDay(r.submitted_at)}
              {!withdrawn && (
                <div className="hint">
                  by you{r.submitted_via ? ` · ${r.submitted_via}` : ""}
                </div>
              )}
            </td>
            <td style={{ maxWidth: 220 }}>
              <RequestStatus r={r} />
              {r.note && (
                <div className="hint" style={{ marginTop: 4, maxWidth: 240 }}>
                  {r.note}
                </div>
              )}
            </td>
            {!withdrawn && (
              <td>
                <button
                  type="button"
                  className="btn bl sm"
                  aria-label={`Withdraw ${r.title}`}
                  onClick={() => onWithdraw(r)}
                >
                  Withdraw
                </button>
              </td>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  </div>
);

const DecidedTable: React.FC<{
  rows: MyRequest[];
  onOpen: (id: string) => void;
  /** The short list under Open: titles link to the decided request, rows are not list entries. */
  recent?: boolean;
}> = ({ rows, onOpen, recent }) => (
  <div className="scroll">
    <table className="tbl" style={{ minWidth: 620 }}>
      <thead>
        <tr>
          <th>Request</th>
          <th>Outcome</th>
          <th>Decided by</th>
          <th>Reason given</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.id} data-request={recent ? undefined : r.id}>
            <td style={{ minWidth: 220, maxWidth: 320 }}>
              {recent ? <a href={buildHash('/review', { tab: 'decided', id: r.id })}>{r.title}</a> : <RequestTitle r={r} />}
              <div className="hint">
                <button
                  type="button"
                  className="link-btn"
                  aria-label={`Details of ${r.title}`}
                  onClick={() => onOpen(r.id)}
                >
                  {r.kind === "promotion" && r.to_label
                    ? `Promotion to ${r.to_label}`
                    : REQUEST_KIND[r.kind]}
                </button>
              </div>
            </td>
            <td>
              <RequestStatus r={r} />
            </td>
            <td className="sm">
              {r.decided_by ?? "—"}
              <div className="hint">
                {r.decided_at ? fmtMonthDay(r.decided_at) : ""}
              </div>
            </td>
            <td className="sm">{r.reason || "—"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  </div>
);

const HowRequestsMove: React.FC = () => (
  <aside className="card" style={{ flex: '1 1 300px' }}>
    <h2 data-h="3" style={{ marginBottom: 14 }}>
      How a request moves
    </h2>
    <ol className="steps">
      <li className="done">
        <span className="n">1</span>You submit
      </li>
      <li className="now">
        <span className="n">2</span>A Platform Admin reviews this request
      </li>
      <li>
        <span className="n">3</span>Decision + reason
      </li>
      <li>
        <span className="n">4</span>Applied, or nothing changes
      </li>
    </ol>
    <p className="sm muted" style={{ margin: "14px 0 0" }}>
      For a personal memory the reviewer sees only the request metadata; its content stays private.{" "}
      <a href={buildHash("/audit")}>My activity</a> shows who opened and decided your requests. You can withdraw until a decision is made.
    </p>
  </aside>
);

export default MyRequestsPage;
