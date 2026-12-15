# Conversation Extraction Profiles

**Issue:** #803  
**Status:** Implemented

## Goal

Let a project choose how much information MemoryHub captures from raw
conversation threads. The choice must apply to both client-side memory-writing
guidance and server-side conversation extraction, so the two capture paths
follow the same policy.

## Profiles

- **Minimal** is the default. Keep durable, high-signal information and skip
  minor or short-lived details. Combine related details into concise memories.
- **Verbose** captures a broader range of useful information and preserves
  relevant context such as who was involved, when and where something happened,
  and why it mattered when the conversation states those details.

Both profiles skip filler, speculation, and information that is not likely to
help in a future conversation. Verbose increases coverage, but can produce more
memories and reduce retrieval focus.

## Configuration and flow

`memoryhub config init` asks the user to select a profile. Enter selects
Minimal, and `--extraction-profile` supports non-interactive setup. The choice
is stored in `.memoryhub.yaml` under `memory_capture.extraction_profile` and is
rendered into generated agent instructions.

Generated instructions apply the selected policy to direct
`memory(action="write")` calls and tell the client to pass the same value when
creating a conversation thread on the cluster server. Thread creation stores
the profile in the existing `retention_policy` JSON, so old threads continue to
use Minimal and no database migration is needed. The conversation extraction
worker selects the matching profile from
`prompts/conversation_extraction.yaml`.

The personal edition has a separate MCP-sampling extraction implementation
and prompt; it is not changed by this cloud-pipeline implementation.

## Scope

This change applies to `conversation_extraction.yaml` and client-side capture
guidance. It does not change `fact_extraction.yaml`, which processes memories
after they have already been saved.

## Costs and limitations

Verbose may create more candidate memories, increase extraction and storage
work, and return larger search responses that add downstream LLM input. These
profiles guide the model; they do not guarantee a fixed memory count or perfect
relevance. The existing reconciliation pipeline continues to handle duplicates
and candidate writes.
