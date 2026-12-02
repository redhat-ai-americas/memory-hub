# Overview aggregates

`GET /api/overview?days=1|7|30` serves both overview screens. Core applies the
same memory predicate as browse before counting current records, growth windows,
scope counts and domains. Audit operations are grouped after the existing
person activity or admin service-only visibility rule has been applied.

For a person, search and write counts cover their own identity and agents.
Agent-use totals come from the shared audit usage query. For an administrator,
search and write counts include only unbound service identities and the
administrator's own actions. The response omits agent-use totals for admins,
which would otherwise combine actions of people with those of services.

The endpoint returns memory and activity aggregates. Review queue counts,
tenant quota values, component health and background jobs retain their
existing Core-owned endpoints; the overview page composes those responses.
No audit row, search text, personal memory ID or per-person activity is
included in the aggregate response.
