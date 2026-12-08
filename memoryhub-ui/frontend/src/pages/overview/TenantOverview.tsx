import React, { useState } from "react";
import { accountsApi } from "@/api/accounts";
import { overviewApi } from "@/api/overview";
import { teamsApi } from "@/api/projects";
import { memoriesApi } from "@/api/memories";
import { ACTIVITY_RANGES, ActivityChart } from "@/components/charts";
import { PageHeader, useApp } from "@/components/Shell";
import { ErrorState, Icon, ScopeLabel, Status } from "@/components/ui";
import { useApi } from "@/hooks/useApi";
import { buildHash } from "@/hooks/useHashRoute";
import type { OverviewRange } from "@/types";
import { fmtInt, fmtTime, scopeMeta } from "@/utils/format";

const SCOPES = [
  "user",
  "project",
  "campaign",
  "role",
  "organizational",
  "enterprise",
];
const HEALTH_LABEL = {
  healthy: "Healthy",
  degraded: "Degraded",
  down: "Unavailable",
  not_configured: "Not configured",
  idle: "Idle",
};
const Tile: React.FC<{
  title: string;
  value: string;
  detail: string;
  href: string;
}> = ({ title, value, detail, href }) => (
  <a className="card kpi-card" href={href}>
    <div className="sm muted kpi-label">{title}</div>
    <div className="kpi">{value}</div>
    <div className="sm muted">{detail}</div>
  </a>
);

/** Admin projection of the shared overview. Core has already removed personal activity. */
const TenantOverview: React.FC = () => {
  const { tenant, refreshCounts } = useApp();
  const [period, setPeriod] = useState<OverviewRange>("7d");
  const [epoch, setEpoch] = useState(0);
  const state = useApi(
    () => overviewApi.tenantSnapshot(period),
    [period, epoch],
    60000,
  );
  const reviews = useApi(() => overviewApi.reviewCounts(), [epoch], 60000);
  const accounts = useApi(() => accountsApi.accounts(), [epoch], 60000);
  const teams = useApi(() => teamsApi.list(false), [epoch], 60000);
  const health = useApi(() => overviewApi.componentHealth(), [epoch], 30000);
  const quota = useApi(() => overviewApi.quotaUsage(), [epoch], 60000);
  const context = useApi(() => overviewApi.contextAssembly(), [epoch], 60000);
  const quarantined = useApi(
    () => memoriesApi.browse({ tab: "quarantined", per_page: 1 }),
    [epoch],
    60000,
  );
  const data = state.data;
  const counts = reviews.data?.counts;
  const reviewTotal = counts
    ? Object.values(counts).reduce((sum, n) => sum + n, 0)
    : null;
  const enterprisePending = counts?.enterprise ?? 0;
  const current = data?.memories.current ?? 0;
  const previous = data?.memories.previous_7d ?? 0;
  const growth =
    data && previous
      ? Math.round(((data.memories.new_7d - previous) / previous) * 100)
      : null;
  const actors = data?.activity_period === period ? data.actor_activity : [];
  const own = actors.filter((a) => a.kind === "self");
  const services = actors.filter((a) => a.kind === "service");
  const actorMax = Math.max(1, ...actors.map((a) => a.writes + a.searches));
  const categories = data?.categories ?? [];
  const categoryTotal = data?.category_assignments_total ?? categories.reduce((sum, c) => sum + c.memory_count, 0);
  const categoryNamesTotal = data?.category_names_total ?? categories.length;
  const categoryMax = Math.max(1, ...categories.map((c) => c.memory_count));
  const badHealth =
    health.data?.items.filter(
      (item) => item.status === "down" || item.status === "degraded",
    ) ?? [];
  const reload = () => {
    setEpoch((n) => n + 1);
    refreshCounts();
  };
  return (
    <>
      <PageHeader
        title="Tenant overview"
        crumbs={[{ label: "Tenant overview" }]}
        description={
          <>
            Health and activity of governed agent memory for{" "}
            <b>{tenant || "…"}</b>. People's private activity is excluded.
          </>
        }
        actions={
          <>
            <button className="btn bs" onClick={reload}>
              Refresh
            </button>
            <a className="btn bs" href={buildHash("/accounts")}>
              Manage users
            </a>
            <a className="btn bp" href={buildHash("/review")}>
              Open review queue
            </a>
          </>
        }
      />
      <div className="body">
        {state.error && !data ? (
          <div className="card">
            <ErrorState error={state.error} onRetry={state.reload} />
          </div>
        ) : (
          <>
            {enterprisePending > 0 && (
              <div className="alert" role="status">
                <Icon.Info />
                <div style={{ flex: 1 }}>
                  <b>
                    {fmtInt(enterprisePending)} enterprise approvals are
                    waiting.
                  </b>{" "}
                  Enterprise memories remain unavailable to agents until
                  approved.
                </div>
                <a href={buildHash("/review")}>Open review queue</a>
              </div>
            )}
            <div className="grid-kpi">
              <Tile
                title="Current memories"
                value={data ? fmtInt(current) : "—"}
                detail={
                  growth === null
                    ? `${fmtInt(data?.memories.new_7d)} new in 7 days`
                    : `${growth}% vs. previous 7 days`
                }
                href={buildHash("/memories")}
              />
              <Tile
                title="Service identities"
                value={
                  data?.service_identities == null
                    ? "—"
                    : fmtInt(data.service_identities)
                }
                detail="Unbound service clients; personal agents excluded"
                href={buildHash("/identities")}
              />
              <Tile
                title="Users"
                value={
                  accounts.data
                    ? fmtInt(accounts.data.items.filter((account) => account.role === "user").length)
                    : "—"
                }
                detail="Accounts assigned the User role"
                href={buildHash("/accounts")}
              />
              <Tile
                title="Teams"
                value={teams.data ? fmtInt(teams.data.total) : "—"}
                detail="Visible teams"
                href={buildHash("/projects", { kind: "teams" })}
              />
            </div>
            <div className="tenant-overview-grid">
              <section
                className="card ops"
                aria-label="Memory operations"
              >
                <div className="ops-head">
                  <div>
                    <h2 data-h="3">Memory operations</h2>
                    <div className="ops-sub">
                      {ACTIVITY_RANGES.find((r) => r.value === period)?.title}
                    </div>
                  </div>
                  <div className="ops-tools">
                    <div
                      className="ops-range"
                      role="group"
                      aria-label="Memory operation range"
                    >
                      {ACTIVITY_RANGES.map((r) => (
                        <button
                          key={r.value}
                          className={period === r.value ? "on" : ""}
                          aria-pressed={period === r.value}
                          onClick={() => setPeriod(r.value)}
                        >
                          {r.label}
                        </button>
                      ))}
                    </div>
                    <button
                      className="ops-refresh"
                      onClick={state.reload}
                      aria-label="Refresh memory operations"
                    >
                      <Icon.Refresh size={15} />
                    </button>
                  </div>
                </div>
                {data && data.activity_period !== period ? (
                  <p className="sm muted">Loading activity…</p>
                ) : data?.activity.length ? (
                  <ActivityChart
                    data={data.activity}
                    bucketSeconds={data.activity_bucket_seconds ?? 86400}
                    range={period}
                    height={250}
                  />
                ) : (
                  <p className="sm muted">
                    No visible writes or searches in this period.
                  </p>
                )}
                <div className="actor-act">
                  <div className="kind-tiles">
                    <div>
                      <span className="sm muted">Your admin actions</span>
                      <b>
                        {fmtInt(own.reduce((s, a) => s + a.writes, 0))} writes ·{" "}
                        {fmtInt(own.reduce((s, a) => s + a.searches, 0))}{" "}
                        searches
                      </b>
                    </div>
                    <div>
                      <span className="sm muted">Service agents</span>
                      <b>
                        {fmtInt(services.reduce((s, a) => s + a.writes, 0))}{" "}
                        writes ·{" "}
                        {fmtInt(services.reduce((s, a) => s + a.searches, 0))}{" "}
                        searches
                      </b>
                      <span className="hint">
                        {services.length} active in this range
                      </span>
                    </div>
                  </div>
                  <div className="scroll">
                    <table className="tbl actor-tbl">
                      <thead>
                        <tr>
                          <th>Most active</th>
                          <th>Kind</th>
                          <th>Writes &amp; updates / Searches</th>
                          <th>Total</th>
                        </tr>
                      </thead>
                      <tbody>
                        {actors.length ? (
                          actors.slice(0, 6).map((a) => (
                            <tr key={a.actor}>
                              <td>
                                <a
                                  href={buildHash("/audit", { actor: a.actor })}
                                >
                                  {a.actor}
                                </a>
                              </td>
                              <td>
                                {a.kind === "self"
                                  ? "Your admin actions"
                                  : "Service agent"}
                              </td>
                              <td style={{ width: "40%" }}>
                                <div className="stackbar">
                                  <span
                                    className="w"
                                    style={{
                                      width: `${(a.writes / actorMax) * 100}%`,
                                    }}
                                  />
                                  <span
                                    className="s"
                                    style={{
                                      width: `${(a.searches / actorMax) * 100}%`,
                                    }}
                                  />
                                </div>
                              </td>
                              <td>
                                {a.writes} · {a.searches}
                              </td>
                            </tr>
                          ))
                        ) : (
                          <tr>
                            <td colSpan={4} className="muted">
                              No visible actors in this range.
                            </td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                  <p className="hint">
                    People and personal agents are excluded from this view.
                  </p>
                </div>
              </section>
              <section className="card" aria-label="Memories by scope">
                <h2 data-h="3">Memories by scope</h2>
                <div
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    gap: 14,
                    marginTop: 16,
                  }}
                >
                  {SCOPES.map((scope) => {
                    const hidden = scope === "user";
                    const count =
                      data?.scopes.find((s) => s.scope === scope)?.count ?? 0;
                    const pct = current
                      ? Math.round((count / current) * 100)
                      : 0;
                    const body = (
                      <>
                        <div
                          style={{
                            display: "flex",
                            justifyContent: "space-between",
                          }}
                        >
                          <ScopeLabel scope={scope} />
                          <span className="sm">
                            {hidden ? (
                              "Private"
                            ) : (
                              <>
                                <b>{fmtInt(count)}</b>{" "}
                                <span className="muted">{pct}%</span>
                              </>
                            )}
                          </span>
                        </div>
                        <div className="bar">
                          <span
                            style={{
                              width: hidden ? 0 : `${pct}%`,
                              background: scopeMeta(scope).color,
                            }}
                          />
                        </div>
                      </>
                    );
                    return hidden ? (
                      <div
                        key={scope}
                        style={{
                          display: "flex",
                          flexDirection: "column",
                          gap: 6,
                        }}
                      >
                        {body}
                      </div>
                    ) : (
                      <a
                        key={scope}
                        className="link-plain"
                        href={buildHash("/memories", { scope })}
                        style={{
                          display: "flex",
                          flexDirection: "column",
                          gap: 6,
                          color: "inherit",
                        }}
                      >
                        {body}
                      </a>
                    );
                  })}
                </div>
              </section>
            </div>
            <section className="card" aria-label="Memory categories">
              <div className="ch">
                <div>
                  <h2 data-h="3">Memory categories</h2>
                  <p className="sm muted">
                    Category mix across visible shared memories, by domain tag.
                    A memory can have more than one category, so shares are of all assignments.
                  </p>
                </div>
              </div>
              <div className="cat-table">
                <div className="cat-head sm muted">
                  <span>Category</span>
                  <span />
                  <span style={{ textAlign: "right" }}>Memories</span>
                  <span style={{ textAlign: "right" }}>Share</span>
                </div>
                {categories.length ? (
                  <>
                    {categories.map((c, i) => (
                      <a
                        className="cat-row link-plain"
                        key={c.name}
                        href={buildHash("/memories", { domain: c.name })}
                      >
                        <span className="cat-name">
                          <span className="cat-rank">{i + 1}</span>
                          {c.name}
                        </span>
                        <span className="bar thin">
                          <span
                            style={{
                              width: `${(c.memory_count / categoryMax) * 100}%`,
                            }}
                          />
                        </span>
                        <span className="mono" style={{ textAlign: "right" }}>
                          {fmtInt(c.memory_count)}
                        </span>
                        <span
                          className="mono muted"
                          style={{ textAlign: "right" }}
                        >
                          {categoryTotal
                            ? Math.round((c.memory_count / categoryTotal) * 100)
                            : 0}
                          %
                        </span>
                      </a>
                    ))}
                    {categoryNamesTotal > categories.length && (
                      <p className="sm muted">
                        Showing the {categories.length} most used of {fmtInt(categoryNamesTotal)} categories.
                      </p>
                    )}
                  </>
                ) : (
                  <p className="sm muted">No categories in visible memories.</p>
                )}
              </div>
            </section>
            <div className="tenant-overview-grid">
              <div className="stack">
                <section className="card" aria-label="Recent activity">
                  <div className="ch">
                    <h2 data-h="3">Recent activity</h2>
                    <a className="sm" href={buildHash("/audit")}>
                      Open audit log
                    </a>
                  </div>
                  <div className="scroll">
                    <table className="tbl">
                      <thead>
                        <tr>
                          <th>Time</th>
                          <th>Actor</th>
                          <th>Operation</th>
                          <th>Memory</th>
                          <th>Scope</th>
                          <th>Decision</th>
                        </tr>
                      </thead>
                      <tbody>
                        {data?.recent.length ? (
                          data.recent.map((e) => (
                            <tr key={e.id}>
                              <td className="mono muted">
                                {fmtTime(e.timestamp)}
                              </td>
                              <td>{e.actor_id}</td>
                              <td className="mono">{e.event_type}</td>
                              <td>
                                {e.memory_id ? (
                                  <a href={buildHash(`/memory/${e.memory_id}`)}>
                                    {e.memory_id.slice(0, 8)}…
                                  </a>
                                ) : (
                                  "—"
                                )}
                              </td>
                              <td>
                                <ScopeLabel scope={e.scope} />
                              </td>
                              <td
                                className={
                                  e.decision === "allowed" ? "ok" : "err"
                                }
                              >
                                {e.decision === "allowed"
                                  ? "Permitted"
                                  : "Blocked"}
                              </td>
                            </tr>
                          ))
                        ) : (
                          <tr>
                            <td colSpan={6} className="muted">
                              No visible activity yet.
                            </td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </section>
                <section className="card" aria-label="Agent usage">
                  <div className="ch">
                    <h2 data-h="3">Do agents use what they get?</h2>
                    <span className="sm muted">
                      Last 30 days · service agents
                    </span>
                  </div>
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 32,
                      flexWrap: "wrap",
                    }}
                  >
                    <div>
                      <div className="statv">
                        {data?.agent_usage?.use_rate == null
                          ? "—"
                          : `${Math.round(data.agent_usage.use_rate * 100)}%`}
                      </div>
                      <div className="sm muted">
                        {data?.agent_usage
                          ? `${fmtInt(data.agent_usage.used + data.agent_usage.skipped)} measured stub deliveries · ${fmtInt(data.agent_usage.full)} full deliveries`
                          : "No measured service use yet"}
                      </div>
                    </div>
                    <div style={{ flex: 1, minWidth: 200 }}>
                      <div className="sm">Service agents</div>
                      <div className="bar thin">
                        <span
                          style={{
                            width: `${Math.round((data?.agent_usage?.use_rate ?? 0) * 100)}%`,
                          }}
                        />
                      </div>
                    </div>
                  </div>
                  <p className="hint">Personal agent activity is excluded.</p>
                </section>
              </div>
              <div className="stack">
                <section className="card" aria-label="Component health">
                  <div className="ch">
                    <h2 data-h="3">Component health</h2>
                    {health.data && (
                      <span
                        className={`lbl ${badHealth.length ? "red" : "s-org"}`}
                      >
                        {badHealth.length
                          ? `${badHealth.length} need attention`
                          : "All systems normal"}
                      </span>
                    )}
                  </div>
                  {health.error ? (
                    <ErrorState
                      error={health.error}
                      onRetry={health.reload}
                      compact
                    />
                  ) : health.data ? (
                    <div>
                      {health.data.items.map((h) => (
                        <div
                          className="hrow"
                          key={h.key}
                          title={h.detail ?? undefined}
                        >
                          <span>{h.name}</span>
                          <Status status={h.status}>
                            {HEALTH_LABEL[h.status]}
                          </Status>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="sm muted">Checking components…</p>
                  )}
                </section>
                <section className="card" aria-label="Context assembly">
                  <h2 data-h="3">Context assembly</h2>
                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "1fr 1fr",
                      gap: 12,
                    }}
                  >
                    <div>
                      <div className="sm muted">KV-cache prefix hits</div>
                      <div className="kpi" style={{ fontSize: 26 }}>
                        —
                      </div>
                    </div>
                    <div>
                      <div className="sm muted">
                        Avg tokens / injection (est.)
                      </div>
                      <div className="kpi" style={{ fontSize: 26 }}>
                        {context.data?.runs
                          ? fmtInt(Math.round(context.data.avg.tokens))
                          : "—"}
                      </div>
                    </div>
                  </div>
                  <p className="sm muted">
                    {context.data?.runs
                      ? `${fmtInt(context.data.runs)} visible search samples. Cache hit rate is not reported.`
                      : "No visible search samples yet."}
                  </p>
                </section>
                <section className="card" aria-label="Quotas and governance">
                  <h2 data-h="3">Quotas &amp; governance</h2>
                  <dl className="kv gov">
                    <dt>Memory quota</dt>
                    <dd>
                      {quota.data
                        ? `${fmtInt(quota.data.used)} / ${quota.data.limit == null ? "No limit" : fmtInt(quota.data.limit)}`
                        : "—"}
                    </dd>
                    <dt>Indexing backlog</dt>
                    <dd className="muted">Not reported</dd>
                    <dt>Policy blocks · 7 d</dt>
                    <dd>
                      {data?.policy_blocks_7d == null ? (
                        "—"
                      ) : (
                        <a href={buildHash("/audit", { decision: "denied" })}>
                          {fmtInt(data.policy_blocks_7d)}
                        </a>
                      )}
                    </dd>
                    <dt>Review queue</dt>
                    <dd>
                      <a href={buildHash("/review")}>
                        {reviewTotal === null
                          ? "—"
                          : `${fmtInt(reviewTotal)} open`}
                      </a>
                    </dd>
                    <dt>Quarantined</dt>
                    <dd>
                      <a href={buildHash("/memories", { tab: "quarantined" })}>
                        {quarantined.data
                          ? fmtInt(quarantined.data.tab_counts.quarantined)
                          : "—"}
                      </a>
                    </dd>
                    <dt>Pending hard deletes</dt>
                    <dd>
                      {counts?.hard_delete == null
                        ? "—"
                        : fmtInt(counts.hard_delete)}
                    </dd>
                    <dt>Incident grants on tenant</dt>
                    <dd className="muted">Not reported</dd>
                  </dl>
                </section>
              </div>
            </div>
          </>
        )}
      </div>
    </>
  );
};

export default TenantOverview;
