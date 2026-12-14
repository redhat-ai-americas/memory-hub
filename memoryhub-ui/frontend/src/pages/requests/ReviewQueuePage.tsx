import React from "react";
import { requestsApi } from "@/api/requests";
import { PageHeader, Tabs, useApp } from "@/components/Shell";
import { Empty } from "@/components/ui";
import { useApi } from "@/hooks/useApi";
import { buildHash, navigate, type HashRoute } from "@/hooks/useHashRoute";
import type { ReviewKind } from "@/types/requests";
import { fmtRelative } from "@/utils/format";
import { Contradictions } from "./Contradictions";
import {
  ReviewQueue,
} from "./ReviewQueue";

type Tab = "assigned" | "promotions" | "contradictions" | "approvals" | "quarantine" | "hard_delete" | "history";
const TABS: Tab[] = ["assigned", "promotions", "contradictions", "approvals", "quarantine", "hard_delete", "history"];
const PROMOTION_KINDS: ReviewKind[] = ["promotion", "shared_knowledge"];
const HARD_DELETE_KINDS: ReviewKind[] = ["hard_delete"];
const RESTORE_KINDS: ReviewKind[] = ["restore"];

const HistoryPreview: React.FC = () => {
  const { data } = useApi(() => requestsApi.reviewQueue({ state: "decided", per_page: 3 }), []);
  return <section className="card" aria-label="Recent review history" style={{ marginTop: 16 }}>
    <div className="card-head"><h2 data-h="3">History</h2><a href={buildHash('/review', { tab: 'history' })}>All decisions</a></div>
    {data?.items.length ? <ul className="ev-list">{data.items.map((item) => <li key={item.id}>
      <span>{item.title}</span><span className="muted">{item.outcome}</span>
      {item.decided_at && <span className="muted">{fmtRelative(item.decided_at)}</span>}
    </li>)}</ul> : <p className="sm muted">No decisions yet.</p>}
  </section>;
};

/**
 * Review queue (#730), for platform admins: promotions to shared scopes,
 * project access, restores and hard deletes they may decide (#749, #750),
 * and contradiction reports. An owner's personal-memory publication request
 * is reviewed without revealing the private source (#667).
 */
const ReviewQueuePage: React.FC<{ route: HashRoute }> = ({ route }) => {
  const { tenant, refreshCounts } = useApp();
  const raw = route.params.get("tab");
  const tab: Tab = TABS.includes(raw as Tab) ? (raw as Tab) : "assigned";
  const counts = useApi(
    () => requestsApi.reviewQueue({ per_page: 1 }),
    [tab],
    30000,
  );
  const setTab = (t: Tab) =>
    navigate("/review", t === "assigned" ? undefined : { tab: t }, {
      replace: true,
    });
  const c = counts.data?.counts;

  return (
    <>
      <PageHeader
        title="Review queue"
        crumbs={[{ label: "Review queue" }]}
        description={`Promotions, contradiction reports, enterprise approvals, quarantine follow-ups and hard-delete requests for ${tenant}. Opening an item shows only the submitted record. You can never decide your own request; the author is notified with your reason.`}
        tabs={
          <Tabs
            label="Review queue"
            value={tab}
            onChange={setTab}
            tabs={[
              { value: "assigned", label: "Assigned to me", count: counts.data?.assigned_to_me ?? null },
              { value: "promotions", label: "Promotions", count: c ? c.promotion + c.shared_knowledge : null },
              {
                value: "contradictions",
                label: "Contradictions",
                count: c ? c.contradiction : null,
              },
              { value: "approvals", label: "Enterprise approvals" },
              { value: "quarantine", label: "Quarantine follow-ups", count: counts.data?.quarantine_followups ?? null },
              { value: "hard_delete", label: "Hard-delete requests", count: c ? c.hard_delete : null },
              { value: "history", label: "History" },
            ]}
          />
        }
      />
      <div className="body">
        {tab === "contradictions" ? (
          <Contradictions route={route} />
        ) : tab === "approvals" ? (
          <div className="row-wrap rq-layout"><aside className="rq-list card"><Empty compact title="Workflow not available">This review type is not available from the current backend.</Empty></aside>
            <div className="rq-main"><section className="card rq-detail"><Empty compact title="Nothing to review">The Core review queue needs this decision workflow before items can appear here.</Empty></section></div>
          </div>
        ) : (
          <>
            <ReviewQueue
              key={tab}
              route={route}
              view={tab === 'history' ? 'decided' : 'open'}
              allowedKinds={tab === 'promotions' ? PROMOTION_KINDS : tab === 'hard_delete' ? HARD_DELETE_KINDS : tab === 'quarantine' ? RESTORE_KINDS : undefined}
              memoryStatus={tab === 'quarantine' ? 'quarantined' : undefined}
              showKindFilter={false}
              onChanged={() => { counts.reload(); refreshCounts(); }}
            />
            {tab === 'assigned' && <HistoryPreview />}
          </>
        )}
      </div>
    </>
  );
};

export default ReviewQueuePage;
