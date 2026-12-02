import React from "react";
import { requestsApi } from "@/api/requests";
import { PageHeader, Tabs, useApp } from "@/components/Shell";
import { useApi } from "@/hooks/useApi";
import { navigate, type HashRoute } from "@/hooks/useHashRoute";
import { Contradictions } from "./Contradictions";
import {
  pendingCount,
  REVIEW_KINDS,
  ReviewQueue,
  type QueueView,
} from "./ReviewQueue";

type Tab = QueueView | "contradictions";
const TABS: Tab[] = ["open", "mine", "decided", "contradictions"];

/**
 * Review queue (#730), for platform admins: promotions to shared scopes,
 * project access, restores and hard deletes they may decide (#749, #750),
 * and contradiction reports. Requests about a personal memory never reach an
 * Admin (#667).
 */
const ReviewQueuePage: React.FC<{ route: HashRoute }> = ({ route }) => {
  const { tenant, refreshCounts } = useApp();
  const raw = route.params.get("tab");
  const tab: Tab = TABS.includes(raw as Tab) ? (raw as Tab) : "open";
  const counts = useApi(
    () => requestsApi.reviewQueue({ per_page: 1 }),
    [tab],
    30000,
  );
  const setTab = (t: Tab) =>
    navigate("/review", t === "open" ? undefined : { tab: t }, {
      replace: true,
    });
  const c = counts.data?.counts;

  return (
    <>
      <PageHeader
        title="Review queue"
        crumbs={[{ label: "Review queue" }]}
        description={`Requests in ${tenant} that you may decide, and contradiction reports in the scopes you moderate. You see the submitted record only; opening a request is logged for its requester.`}
        tabs={
          <Tabs
            label="Review queue"
            value={tab}
            onChange={setTab}
            tabs={[
              {
                value: "open",
                label: "Requests",
                count: pendingCount(c, REVIEW_KINDS),
              },
              { value: "mine", label: "Taken by me" },
              { value: "decided", label: "Decided" },
              {
                value: "contradictions",
                label: "Contradictions",
                count: c ? c.contradiction : null,
              },
            ]}
          />
        }
      />
      <div className="body">
        {tab === "contradictions" ? (
          <Contradictions route={route} />
        ) : (
          <ReviewQueue
            key={tab}
            route={route}
            view={tab}
            onChanged={() => {
              counts.reload();
              refreshCounts();
            }}
          />
        )}
      </div>
    </>
  );
};

export default ReviewQueuePage;
