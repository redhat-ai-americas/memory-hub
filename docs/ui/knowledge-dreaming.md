# Knowledge and Dreaming data paths

Knowledge and Dreaming are Labs features for people. The dashboard BFF validates
HTTP payloads and translates Core errors; it owns no persistence query or
visibility rule. Core queries apply `Access.clause` before any knowledge page,
document link, context pack, or Dreaming insight is returned. Administrators
cannot read a person's Labs data.

## Knowledge

- Documents store text or Markdown, versions, and passage offsets. Extraction
  also accepts CSV, JSON and HTML text. Extraction calls the ordinary Core
  memory write path, including curation and provenance. An edited fact retains
  the original passage excerpt for source-change detection.
- Context packs store pinned memory IDs and saved search definitions. Rendering
  rechecks every result with the viewer's current grants, then applies the
  token budget. An agent attachment records the intended consumer; it does not
  grant that agent access or introduce a second retrieval path.
- Living pages are assembled from current, readable memories on each request.
  Their facts cite source memories. Changes to access take effect at the next
  read, without a separately maintained page index.
- Shared knowledge is a filtered view over readable project, organizational
  and campaign memories. Personal memories are excluded before counting.

## Dreaming

- The dashboard's deterministic Dreaming review is separate from the MCP
  conversation extraction pipeline. It reviews only current memories the
  person can read. Each insight carries source memory IDs.
- Manual and scheduled runs use the same Core service. The BFF polls for due
  schedules; Core locks each schedule row with `SKIP LOCKED` so replicas cannot
  run it twice. The personal opt-out and current tenant policy are checked at
  execution time. When dashboard access comes from OpenShift RBAC, the BFF asks
  Auth to recheck the scheduled person's current identity and group grants
  before each run. A denied or unavailable check leaves the due time intact
  for a later poll. Schedule times are UTC.
- Dismissal writes only the decision. Acceptance rechecks current visibility
  and write permission; links, versions and consolidated memories use the
  existing Core mutation services. The decision and audit event share the
  mutation transaction. Consolidated memories pass through normal curation;
  an edited summary is submitted as part of the decision so it is written once.
- The tenant's compaction policy limits automatic actions to explicitly enabled
  safe kinds. Contradiction resolution remains in its own review workflow.
