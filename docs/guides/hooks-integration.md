# MemoryHub Hooks Integration for Claude Code

Load project and user memories into Claude Code sessions at startup, before the first prompt. Memories are injected as plain text context with zero MCP overhead.

## How it works

Claude Code supports [SessionStart hooks](https://docs.anthropic.com/en/docs/claude-code/hooks) that run a shell command when a session starts. The hook runs the `memoryhub` CLI to search for relevant memories and prints them to stdout in a compact, content-only format. Claude Code injects the output into the conversation context before your first message.

The result is a `<memoryhub-context>` block visible to the model:

```
<memoryhub-context project="my-project">
- FastAPI is the preferred web framework for new services
- Deploy scripts must be run in main conversation context, never sub-agents
- Auth service requires RS256 keys, not HS256
</memoryhub-context>
```

No memory IDs, timestamps, weights, or structural metadata. Just the content the model needs.

The MCP server remains available for mid-conversation searches and writes. The hook handles startup reads; the MCP server handles runtime reads and all writes.

## Prerequisites

1. **MemoryHub CLI** (v0.8.0+): `pip install memoryhub-cli>=0.8.0`
2. **API key**: Obtain from your MemoryHub administrator. Format: `mh-dev-<hex>`.
3. **Server URL**: The MemoryHub MCP server endpoint.
4. **Some memories written**: The hook searches existing memories. If the project has no memories yet, the hook produces no output (and that's fine).

## Setup

### 1. Store credentials

The CLI resolves credentials from environment variables first, then config files. For hooks (which run non-interactively), the config file approach is most reliable.

```bash
# Create the config directory
mkdir -p ~/.config/memoryhub

# Store your API key and server URL (mode 0600 -- never commit this)
cat > ~/.config/memoryhub/credentials << 'EOF'
[default]
api_key = mh-dev-your-key-here
url = https://your-memoryhub-server.example.com/mcp/
EOF
chmod 600 ~/.config/memoryhub/credentials
```

Alternatively, set `MEMORYHUB_API_KEY` and `MEMORYHUB_URL` environment variables in your shell profile. The legacy flat file `~/.config/memoryhub/api-key` is still supported as a fallback.

### 2. Initialize project configuration

Run the interactive wizard from your project root:

```bash
memoryhub config init
```

With the default Claude Code format, the wizard writes or merges:

- `.memoryhub.yaml` -- project-level configuration
- `.claude/rules/memoryhub-loading.md` -- generated agent instructions
- `.claude/hooks/load-memories.sh` -- startup memory loader
- `.memoryhub/hooks/activity-hook.sh` -- shared activity recorder
- `.claude/settings.json` and `.codex/hooks.json` -- host hook registrations

The activity hooks report successful saves, updates, and searches, and remind
an agent after 10 user turns without a successful write or update. Counts and
timestamps are stored locally in
`~/.config/memoryhub/activity/activity.sqlite3`; prompts and memory contents
are not stored. If you choose `--format agents-md`, the CLI prints the
framework-neutral instructions for `AGENTS.md` and installs the Codex
activity hooks. Add the printed instructions to your `AGENTS.md` yourself.

The CLI credentials used by the startup shell hook do not configure the
MemoryHub MCP server in Claude Code or Codex. Connect the MCP server separately
so the agent can use MemoryHub tools.

Turn-time hooks provide the activity summary before the agent responds.
`SessionEnd` cannot add context to a response that has already finished, so it
stores a local session snapshot for the next session's startup hook. The
last-write time is the latest successful save or update observed on this
machine for this project; it may not include activity from another machine.

Commit the generated project configuration, instructions, scripts, and hook
registrations so collaborators can use the same setup. Keep credentials and
the local activity database out of the repository.

### 3. Review the host hook setup

`config init` merges its hook entries with existing settings. Review
`.claude/settings.json` and `.codex/hooks.json` to make sure your existing
hooks remain present and the MemoryHub activity entries appear under
`SessionStart`, `PostToolUse`, `UserPromptSubmit`, and `SessionEnd`.

Codex requires newly added project hooks to be reviewed and trusted before it
runs them. Use `/hooks` in Codex to review the generated entries. The hook
scripts are local commands, so install the MemoryHub CLI on each machine that
will use them.

### 4. Verify activity reporting

Start a Claude Code or Codex session in the project with the MemoryHub MCP
server connected. Successful MemoryHub calls should add a short activity
summary to the agent's context. The summary reports counts for the current
session and the most recent successful save or update observed locally. After
10 user turns without a successful save or update, the hook adds a reminder.

If activity is missing, check that the host hook configuration points to
`.memoryhub/hooks/activity-hook.sh`, the MemoryHub CLI is available on `PATH`
or in the documented project virtual environment, and (for Codex) the hooks
have been trusted with `/hooks`.

## What to commit

Commit these files to your repository:

- `.memoryhub.yaml` -- project configuration
- `.claude/rules/memoryhub-loading.md` -- agent instructions
- `.claude/hooks/load-memories.sh` -- hook script
- `.memoryhub/hooks/activity-hook.sh` -- shared activity hook runner
- `.claude/settings.json` -- hook configuration (merge with existing settings)
- `.codex/hooks.json` -- Codex hook configuration (merge with existing hooks)

Do NOT commit:

- `~/.config/memoryhub/credentials` -- per-operator API keys and server URLs
- `~/.config/memoryhub/config.json` -- per-operator OAuth/connection config

## Design rationale

**Why a CLI hook instead of an MCP tool hook?** MCP tool hooks on SessionStart typically fire before servers finish connecting. A shell command calling the CLI is reliable and doesn't depend on the MCP server lifecycle.

**Why content-only output?** Structural metadata (weights, scopes, timestamps) in the context window activates model reasoning about memory management instead of the user's task. Smaller models are especially sensitive to this. The compact format strips everything except the content.

**Why graceful degradation?** The hook exits 0 on every failure path and injects a reason plus a `memoryhub doctor` suggestion. A missing CLI, unreachable server, or expired API key should never block a session from starting. The MCP server remains available as a fallback.

**Why `startup`, `compact`, and `clear` matchers?** The startup loader runs for a new session and after context changes caused by compaction or clearing. Resume does not reload memories because the prior conversation context is still present. Activity hooks use separate turn-time events to update the current counts and provide nudges.

## Relationship to MCP server

The hook and MCP server serve complementary roles:

| Concern | Hook (startup) | MCP server (runtime) |
|---------|----------------|----------------------|
| Read memories | Yes (pre-loaded) | Yes (on-demand search) |
| Write memories | No | Yes |
| Update/delete | No | Yes |
| Contradiction reporting | No | Yes |
| Token cost | Zero (plain text) | Per-call (tool I/O) |
| Authentication | API key via credentials file | API key via `register_session` |

The agent should defer `register_session` until the first time it needs to search (topic pivot) or write. If the hook succeeded, no MCP calls are needed until then.

## Troubleshooting

**Hook produces no output**: A successful search with no matching memories produces no output. If there is a `<memoryhub-context>` warning, follow its suggested action. Otherwise run the search command manually and check that the project has memories and the API key / server URL are correct.

**Hook times out**: The default timeout is 5 seconds. If your server is slow, increase the timeout in `.claude/settings.json`. If Python startup is the bottleneck (~0.5s on cold start), ensure the CLI is installed in a venv local to the project rather than a global install.

**Memories appear but agent ignores them**: Check that `.claude/rules/memoryhub-loading.md` has the hook-aware session-start block that references `<memoryhub-context>`. Without this instruction, the agent may not know to look for pre-loaded memories.

**Duplicate memory loading**: If the agent searches again at startup despite the hook succeeding, check that the generated rule file has the hook-aware session-start instructions. After changing `.memoryhub.yaml`, run `memoryhub config regenerate` to refresh the rule file.
