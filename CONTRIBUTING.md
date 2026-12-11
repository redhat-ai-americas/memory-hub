# Contributing to MemoryHub

Thanks for your interest in MemoryHub. This guide covers how the repo is laid out, how to set up a development environment for each subproject, the conventions we follow, and how to file issues and PRs.

If anything here is unclear, file an issue and tag it `documentation` -- that's a good first contribution in itself.

## Repo layout in one paragraph

MemoryHub is a monorepo with one server-side library (`src/memoryhub_core/`) and four deployable subprojects (`memory-hub-mcp/`, `memoryhub-auth/`, `memoryhub-ui/`, plus the published Python `sdk/`) and one CLI client (`memoryhub-cli/`). The MCP server, BFF, alembic migrations, and the seed-OAuth-clients script all import from the server-side library; the SDK and CLI are independent and never touch the server-side code. See [`docs/SYSTEMS.md`](docs/SYSTEMS.md) for the per-subsystem inventory and [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the system overview.

## Roles and governance

- **Maintainers** have merge rights, deploy access to the shared demo cluster, and own project board triage. The current list, the process for becoming a maintainer, and review/merge rules live in [`MAINTAINERS.md`](MAINTAINERS.md).
- **Contributors** can file issues, open PRs, and deploy to their own clusters. No approval needed to file issues.

All participation is subject to our [Code of Conduct](CODE_OF_CONDUCT.md).

**Questions and discussion:** use [GitHub Discussions](../../discussions) for questions, ideas, and anything that isn't a concrete bug or feature request. Issues are for actionable work items.

## Setting up a dev environment

Each subproject has its own venv. Pick the one(s) you need.

### Server-side library + root tests + alembic

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest tests/ -q
```

The integration helper runs ephemeral PostgreSQL/pgvector, Valkey, and MinIO services, then starts the auth service and MCP server locally for the cross-service test. Install the root dev and MCP dependencies once, then run the helper (Podman Compose is required for the local service containers):

```bash
pip install -r memory-hub-mcp/requirements.txt
make test-integration
```

### MCP server (`memory-hub-mcp/`)

```bash
cd memory-hub-mcp
make install
.venv/bin/pytest tests/ -q --ignore=tests/examples/
```

### Python SDK (`sdk/`)

```bash
cd sdk
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest tests/ -q --ignore=tests/test_rbac_live.py
```

### CLI (`memoryhub-cli/`)

```bash
cd memoryhub-cli
python -m venv .venv && source .venv/bin/activate
pip install -e .
pytest tests/ -q
```

### Dashboard BFF (`memoryhub-ui/backend/`)

```bash
cd memoryhub-ui/backend
python -m venv .venv && source .venv/bin/activate
pip install -e .
pytest tests/ -q
```

### Auth service (`memoryhub-auth/`)

```bash
cd memoryhub-auth
python -m venv .venv && source .venv/bin/activate
pip install -e .
pytest tests/ -q
```

### Frontend (`memoryhub-ui/frontend/`)

```bash
cd memoryhub-ui/frontend
npm install
npm run build
```

## Cluster access

Most contributions never need to touch the demo OpenShift cluster. Local development against SQLite or a podman-run PostgreSQL is enough for almost everything. Contributors can deploy to their own OpenShift clusters freely. The shared demo cluster (`mcp-rhoai` context) is maintainer-managed; read-only access is granted on request, but deploy access is not shared. See [`docs/admin/contributor-cluster-access.md`](docs/admin/contributor-cluster-access.md) for details.

## Filing issues

> **Security vulnerabilities are the exception to everything below: do not file a public issue.** Use GitHub's private vulnerability reporting instead -- see [`SECURITY.md`](SECURITY.md).

Use the issue templates (`bug_report`, `feature_request`, `design_proposal`) -- they encode our conventions. Maintainers working with the project's agent tooling can use the `/issue-tracker` slash command, which enforces the same rules automatically. Either way, the rules are:

- **Every issue references a design document.** For new designs, use the `design_proposal` template. If the design doesn't exist yet, file the design issue first or write a skeleton in `docs/design/`. We don't accept feature issues without a design pointer.
- **Every issue starts in the Backlog column** of the MemoryHub project board. Issues flow Backlog -> In Progress -> Done.
- **File issues under your own GitHub identity.** Do NOT add AI attribution to issue authors. Other developers need to know who to contact about an issue, and the human owner is the point of contact, not the AI assistant that helped draft the body.
- **No internal-tooling issues on this public repo.** If something internal to your dev environment is broken, mention it in conversation rather than filing a public issue that reveals private infrastructure details.

### Issue labels

Use these labels consistently. If an issue doesn't fit a category, leave it unlabeled and ask a maintainer.

| Label | When to use | Examples |
|-------|-------------|---------|
| `bug` | Something that used to work no longer does, or behavior contradicts the design doc | Search returns stale results after update; migration fails on fresh install |
| `feature` | New capability that doesn't exist yet | Add MOF export format; per-scope consent toggles |
| `chore` | Maintenance work that doesn't change user-visible behavior | Dependency updates; CI pipeline fixes; linting cleanup |
| `design` | A design proposal or design document update | New design doc for context assembly pipeline; revise trust provenance design |
| `documentation` | Docs-only changes with no code | Fix broken links in ARCHITECTURE.md; add contributor guide section |
| `good first issue` | Scoped work suitable for someone's first contribution | Issues that touch one file, have a clear design doc to follow, and don't require cluster access |

A single issue can carry multiple labels (e.g., `feature` + `design` for a feature that needs a design doc first). Use your judgment.

## Working on issues

Any collaborator can pick up an open issue. Here's the workflow:

1. **Find an issue.** Browse the [MemoryHub project board](https://github.com/orgs/redhat-ai-americas/projects/1) Backlog column, or filter the issue list by label (`good first issue` is a good starting point). The [stakeholder analysis](https://github.com/redhat-ai-americas/memory-hub-scratchpad/blob/main/planning/open-issues-by-stakeholder.md) groups issues by who they serve if you want to pick something aligned with your interests.
2. **Assign yourself.** Click "assign yourself" on the issue page. If you want to discuss approach before committing, leave a comment first. Do not start work on an issue that is already assigned to someone else without coordinating with them.
3. **Move it to In Progress** on the project board when you start work.
4. **Open a PR** that links the issue (`Closes #NN` in the PR description).
5. **When the PR merges**, the issue moves to Done automatically (GitHub handles this via the `Closes` keyword).

If you can't finish an issue you've claimed, unassign yourself and leave a comment summarizing what you learned and where you got stuck. This saves the next person from repeating your work.

## Submitting pull requests

1. **Read the relevant design doc first.** Most subsystems have one in `docs/`. If you're touching the agent-memory-ergonomics work, read [`docs/agent-memory-ergonomics/design.md`](docs/agent-memory-ergonomics/design.md). If you're touching auth, read [`docs/design/governance.md`](docs/design/governance.md). If you're touching the package layout, see the repo-layout section above (historical record of the #55 rename: [`planning/archive/package-layout.md`](https://github.com/redhat-ai-americas/memory-hub-scratchpad/blob/main/planning/archive/package-layout.md)).
2. **Create a branch off `main`.** We don't use feature flags or long-lived branches. Branch names: `<subsystem>/<short-description>` (e.g. `sdk/fix-focus-param`) or `issue-NN-<short-description>`.
3. **Keep PRs small and single-purpose.** One issue per PR where possible. If a change grows past ~500 lines of non-generated diff, consider splitting it -- small PRs get reviewed faster and reverted more safely.
4. **Run the relevant test suite locally** before opening the PR. Each subproject's `pytest tests/ -q` is fast (under a second on a recent laptop).
5. **CI must pass before merge.** GitHub Actions runs the test matrix (`.github/workflows/test.yml`), version-consistency checks, and secret scanning on every PR. Local green is not a substitute -- a PR with failing CI will not be merged.
6. **Don't commit secrets.** CI runs [gitleaks](https://github.com/gitleaks/gitleaks) on every PR; running it locally before pushing (`gitleaks detect --source .`) saves you a round-trip. We don't depend on git pre-commit hooks. (Maintainers with the project agent tooling can use the `/pre-commit` slash command.)
7. **Open the PR with a clear description** that links the issue number and references the design doc. Fill in the PR template. Reviewers check the design first, then the diff.
8. **Expect review from a maintainer.** Every PR requires approval from at least one maintainer who is not the author. The current maintainer list is in [`MAINTAINERS.md`](MAINTAINERS.md).
9. **Update `CHANGELOG.md`** in the same PR for any user-visible change to a released component (SDK, CLI, MCP server). Releases are cut by tagging (`sdk/vX.Y.Z`, `mcp/vX.Y.Z`, `memoryhub-cli/vX.Y.Z`); `.github/workflows/version-check.yml` enforces version consistency and `release.yml` publishes.
10. **Be ready to iterate.** We optimize for the right design, not the fastest merge.

## Commit messages

Use the conventional commit format with a subsystem prefix:

```
subsystem: Description in imperative mood

Optional body explaining the *why*, with context that a future
maintainer reading the log will need.

Closes #NN.
```

Examples from the actual log:

- `mcp-server: Add mode/token-budget and branch-handling to search_memory`
- `sdk: Add .memoryhub.yaml schema and surface new search params (#59, #73)`
- `memoryhub-cli: Add 'memoryhub config init' for project setup (#60)`

(You may find older commits in the log using an issue-number prefix like `#58: ...` -- that style predates this guide; use the `subsystem:` prefix for new commits.)

Imperative mood: write "Add foo" not "Adds foo" or "Added foo." Body explains why; the diff explains what.

If your commit was assisted by an AI tool, add an `Assisted-by:` trailer (e.g., `Assisted-by: Claude Code (Opus 4.6)`). Do not add `Co-authored-by:` trailers for AI tools -- the human author is the author of record. `Co-authored-by:` is fine (and encouraged) for human pairing. This project does not require a DCO sign-off or CLA; contributions are accepted under the inbound=outbound Apache-2.0 terms in the License section below. `Signed-off-by:` trailers are optional -- add one manually if your own workflow requires it, but don't let tooling add it for you.

**Commit author identity.** Your commits' `Author` field must be your real Git identity (your name and an email tied to your GitHub account), not an automation or agent tool's identity. If your tooling commits under a bot account by default (for example `bot@ambient-code.local`), set `git config user.name` and `git config user.email` for this repo before pushing. We use the author field for contributor recognition and `git log --author` queries; bot identities break both. If you only notice after pushing, `git commit --amend --reset-author` followed by a force-push fixes it.

## Coding conventions

These conventions are enforced by review, not by linters (mostly).

- **Python**: FastAPI for services. Pydantic v2 for data models. SQLAlchemy 2.0 async for the database layer. `pytest` for tests. `ruff` for linting where it's configured.
- **Containers**: Podman, not Docker. `Containerfile`, not `Dockerfile`. Red Hat UBI9 base images only. FIPS compliance is inherited from the cluster.
- **Architecture**: Build `linux/amd64` containers when targeting OpenShift from a Mac (`podman build --platform linux/amd64`).
- **File permissions**: `chmod 644` source files before any container build (Claude Code's Write tool creates 600, which OpenShift's non-root container UIDs cannot read).
- **No early optimization.** Get basic functionality working first. Don't add abstraction for hypothetical future requirements.
- **Don't mock to work around errors.** Let broken things stay visibly broken so they get fixed. Mocks belong in tests, not in production code.
- **Match the existing style.** A new Pydantic model should look like the existing Pydantic models in the same file.

## The same-commit consumer audit rule

When you change the response shape of an MCP tool (rename a field, add a field, remove a field), grep `memoryhub-ui/backend/`, `sdk/`, and `memoryhub-cli/` in the **same commit** that changes the tool. Pydantic's `extra="allow"` masks shape mismatches silently -- the consumer doesn't crash, it just sees `None` where data should be. We've been bitten by this twice; the rule exists because of an actual broken-in-production incident.

The recipe is:

```bash
grep -rn 'old_field_name' memoryhub-ui/backend/ sdk/ memoryhub-cli/
```

If anything matches, update it in the same commit. If nothing matches, the change is safe to land.

Consumer priority order (check in this order): `memoryhub-ui/backend/` (breaks visibly on the dashboard), then `sdk/` (published -- breakage reaches external users), then `memoryhub-cli/`. If this order changes, update it here -- this file is the source of truth for contributors without access to the project's agent memory.

## Mock-vs-real test discipline

Unit tests alone don't prove a server-side change is deploy-ready. Add integration tests for code that touches embeddings or pgvector (`tests/integration/test_pgvector.py`), and run `mcp-test-mcp` against the deployed pod after any MCP server deploy. The full mock-vs-real boundary audit, with two detailed case studies, is in the [#58 retrospective](retrospectives/2026-04-07_session-focus-vector-58/RETRO.md) under "Patterns."

## Test data identification and cleanup

All test data created against a live deployment must be identifiable for automated cleanup. Prefix test memory content with `[test]` (e.g., `[test] RBAC scope isolation a1b2c3`). Run `python scripts/cleanup-test-data.py` locally (dry-run by default, `--execute` to soft-delete) or rely on the weekly cluster cronjob (`deploy/cleanup/cronjob.yaml`). See the cleanup script for the full list of known test `owner_id` values.

## Documentation expectations

- **Update docs in the same PR as the code change.** A new feature with a stale design doc is worse than a new feature with no doc.
- **New features require a design document in `docs/design/`.** The design doc should be included in the PR or already exist. Bug fixes should reference an existing design doc. If reviewers can't understand why a change exists by reading the design doc, the PR is not ready.
- **`SYSTEMS.md` and `ARCHITECTURE.md` are the repo's front door.** Keep them current. If you add or remove a subsystem, update both.
- **Per-subsystem docs in `docs/design/`** are the design source of truth. If implementation drifts from design, update the design first (or file an issue tracking the drift).
- **Retrospectives.** See the "How we work" section below for when and how to run retros.

## How we work: epics, sessions, and retros

We organize work into **epics** (multi-session efforts toward a goal) and **sessions** (individual working blocks, usually a few hours). Six slash commands in `.claude/skills/` drive the process. You don't need to memorize the details of each skill; the instructions are in the skill files themselves. What matters is understanding the workflow and knowing when to run each one.

### The workflow

```
/plan-epics  →  /plan-epic  →  /plan-next-session  →  [do the work]  →  /session-close
                                                                              ↓
                                                          /reconcile  ←  (periodically)
                                                          /retro      ←  (after major efforts)
```

### The skills

| Skill | When to run | What it does |
|---|---|---|
| `/plan-epics` | Monthly, or when picking a focus | Portfolio view across all active epics. Identifies stalled or finished epics, surfaces new ones, helps you decide which to push next. |
| `/plan-epic` | When starting a new epic or replanning an existing one | Decomposes one epic into phases with definitions-of-done, dependency gating, and ordering. Writes the multi-session arc. |
| `/plan-next-session` | At the start of a working session | Reflects on what landed last time, triages open issues, and slices the next session's work from the epic plan. |
| `/session-close` | Before wrapping up a session | Runs a checklist (tests, lint, uncommitted changes, secrets, docs), remediates safe issues, and writes a durable session summary. |
| `/reconcile` | After a big session or several moderate ones | Reconciles the backlog against what recent sessions actually did. Catches issues that decayed or were quietly satisfied by adjacent work. |
| `/retro` | After completing a major effort | Reviews what was planned versus what was built, identifies gaps and recurring patterns, and produces follow-up action items. |

### Why session summaries

Every `/session-close` produces a session summary in `session-summaries/`. These are the project's audit trail. Future sessions read them to understand what landed and where work stopped. The `/reconcile` step reads them to catch drift between what the backlog says and what actually happened. Without summaries, each session starts from scratch and duplicate work follows.

### Why retros

Retros (`/retro`) are where institutional knowledge accumulates. They catch recurring patterns across sessions, surface things that worked and things that didn't, and produce follow-up issues for structural problems. The `retrospectives/` directory is the project's long-term memory. Read past retros before starting work in an area they cover.

### Why reconcile

Issues describe a point in time. Sessions can quietly satisfy or decay issues without anyone noticing. `/reconcile` catches this drift before it causes duplicate work or stale issues piling up in the backlog. Run it after a big push, when the backlog feels off, or when you're about to plan the next session and want a clean starting point.

## Project workflows reference

This project uses Claude Code slash commands (skills) for structured workflows. These are available to anyone with Claude Code installed and the repo cloned. They're optional for contributors but required for maintainers.

### Issue and project management

| Workflow | What it does |
|----------|-------------|
| `/issue-tracker` | File, update, or close issues with enforced conventions (design doc reference, project board placement, label assignment). Use this instead of manual issue creation. |
| `/pre-commit` | Scan for secrets before committing. Use this or run `gitleaks detect --source .` directly. |

### MCP server development

These workflows are sequential. Run them in order when adding new MCP tools.

| Workflow | What it does |
|----------|-------------|
| `/plan-tools` | Design new tools and update `TOOLS_PLAN.md`. No code generated. |
| `/create-tools` | Generate scaffolds from the plan and implement the tools. |
| `/exercise-tools` | Test tool ergonomics by simulating how a consuming agent would use them. |
| `/deploy-mcp` | Deploy the MCP server to OpenShift with pre-flight checks and post-deploy verification. |

### Quality and review

| Workflow | What it does |
|----------|-------------|
| `/code-review` | Review the working diff for bugs, style issues, and security concerns. |
| `/security-review` | Security-focused review of pending changes on the current branch. |

## Project conventions reference

For the full list of conventions (Podman, FIPS, OpenShift namespace handling, MCP server scaffold rules, and more), see [`CLAUDE.md`](CLAUDE.md). It's the agent-facing version of this guide and the two should stay in sync.

## License

By submitting a contribution, you agree that your contribution will be licensed under the project's [Apache License 2.0](LICENSE).

---

Copyright 2026 MemoryHub Contributors · Apache 2.0
