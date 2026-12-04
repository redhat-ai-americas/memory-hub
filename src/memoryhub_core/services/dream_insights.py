"""Personal, deterministic Dreaming reviews over currently readable memories.

This is the dashboard review job. Conversation extraction in services.dreaming
is a separate MCP pipeline. Both use the same memory and curation services for
accepted writes; no LLM runs on this review path.
"""

import logging
import re
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access, Principal
from memoryhub_core.models.knowledge import DreamRun, DreamSchedule
from memoryhub_core.models.schemas import MemoryNodeCreate, MemoryNodeUpdate, RelationshipCreate, RelationshipType
from memoryhub_core.queries import dreams as dream_queries
from memoryhub_core.queries import knowledge as knowledge_queries
from memoryhub_core.queries.identities import load_human_grants
from memoryhub_core.services import user_prefs
from memoryhub_core.services.audit import stage_event
from memoryhub_core.services.curation.similarity import get_similar_memories
from memoryhub_core.services.embeddings import EmbeddingService
from memoryhub_core.services.graph import create_relationship
from memoryhub_core.services.memory import create_memory, update_memory

logger = logging.getLogger(__name__)
KINDS = ("duplicates", "connections", "fading", "contradictions", "themes")
DEFAULT_SETTINGS = {
    "schedule": "off", "window": "06:00", "auto": {"connections": False, "fading": False},
    "kinds": {kind: True for kind in KINDS},
}


def _next_due(values: dict, now: datetime, last_run: datetime | None = None) -> datetime | None:
    cadence = values["schedule"]
    if cadence == "off":
        return None
    hour, minute = map(int, values["window"].split(":"))
    next_at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if next_at <= now:
        next_at += timedelta(days=1)
    if cadence == "weekly" and last_run:
        earliest = last_run + timedelta(days=7)
        while next_at < earliest:
            next_at += timedelta(days=1)
    return next_at


def _person(access: Access) -> str:
    if access.principal.role != "user":
        raise PermissionError("Dreaming is available to people only")
    return access.principal.username


async def settings(db: AsyncSession, access: Access) -> dict:
    person = _person(access)
    tenant = access.principal.tenant_id
    policy = await user_prefs.tenant_policy(db, tenant)
    prefs = (await user_prefs.load_prefs(db, tenant, person)).prefs
    saved = await dream_queries.schedule(db, access)
    result = {
        **DEFAULT_SETTINGS,
        **(saved.values if saved else {}),
        "auto": {**DEFAULT_SETTINGS["auto"], **((saved.values or {}).get("auto", {}) if saved else {})},
        "kinds": {**DEFAULT_SETTINGS["kinds"], **((saved.values or {}).get("kinds", {}) if saved else {})},
    }
    cadence = policy["curation"]["dreaming_schedule"]
    if not prefs["dreaming"]["enabled"] or cadence == "Manual":
        result["schedule"] = "off"
    elif cadence == "Weekly 06:00" and result["schedule"] == "nightly":
        result["schedule"] = "weekly"
    return result


async def save_settings(db: AsyncSession, access: Access, values: dict) -> dict:
    person = _person(access)
    current = await settings(db, access)
    next_values = {**current, **values}
    next_values["auto"] = {**current["auto"], **values.get("auto", {})}
    next_values["kinds"] = {**current["kinds"], **values.get("kinds", {})}
    if next_values["schedule"] not in ("off", "nightly", "weekly"):
        raise ValueError("Schedule must be off, nightly or weekly")
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", next_values["window"]):
        raise ValueError("Schedule window must be UTC HH:MM")
    if set(next_values["auto"]) != {"connections", "fading"} or not all(
        type(value) is bool for value in next_values["auto"].values()
    ):
        raise ValueError("Invalid automatic actions")
    if set(next_values["kinds"]) != set(KINDS) or not all(
        type(value) is bool for value in next_values["kinds"].values()
    ):
        raise ValueError("Invalid insight kinds")
    policy = await user_prefs.tenant_policy(db, access.principal.tenant_id)
    if next_values["schedule"] != "off" and policy["curation"]["dreaming_schedule"] == "Manual":
        raise ValueError("Tenant policy allows manual Dreaming only")
    if next_values["schedule"] == "nightly" and policy["curation"]["dreaming_schedule"] == "Weekly 06:00":
        raise ValueError("Tenant policy allows weekly Dreaming at most")
    row = await dream_queries.schedule(db, access, lock=True)
    if row is None:
        row = DreamSchedule(tenant_id=access.principal.tenant_id, user_id=person)
        db.add(row)
    row.values = next_values
    row.updated_at = datetime.now(UTC)
    row.next_due_at = _next_due(next_values, row.updated_at, row.last_run_at)
    stage_event(db, actor_id=person, tenant_id=access.principal.tenant_id,
                event_type="dream.settings_changed", scope="user", owner_id=person,
                metadata={"schedule": next_values["schedule"]})
    await db.commit()
    return await settings(db, access)


def _memory(node, access: Access) -> dict:
    return {
        "id": str(node.id), "stub": node.stub, "scope": node.scope,
        "owner_id": access.visible_identity(node.owner_id), "weight": node.weight,
        "version": node.version, "updated_at": node.updated_at.isoformat(),
    }


def _insight(kind: str, title: str, detail: str, nodes: list, action: dict,
             access: Access, confidence: float | None = None) -> dict:
    return {
        "id": str(uuid.uuid4()), "kind": kind, "title": title, "detail": detail,
        "memories": [_memory(node, access) for node in nodes], "action": action,
        "confidence": confidence, "status": "proposed", "result": None, "auto": False,
    }


async def _suggestions(db: AsyncSession, access: Access, nodes: list, enabled: dict,
                       policy: dict, total_memories: int, personal_fade_days: int) -> list[dict]:
    now = datetime.now(UTC)
    result = []
    by_id = {node.id: node for node in nodes}
    questions = await knowledge_queries.open_questions(db, access, list(by_id))
    reads = await dream_queries.last_reads(db, access, list(by_id))
    linked = await dream_queries.linked_pairs(db, access, list(by_id))
    cutoff = now - timedelta(days=max(1, policy["curation"]["age_trigger_days"]))
    personal_cutoff = now - timedelta(days=personal_fade_days)

    if enabled["contradictions"]:
        for node in nodes:
            if questions.get(node.id):
                result.append(_insight(
                    "contradictions", "Open contradiction", "Review the unresolved report on this memory.",
                    [node], {"type": "review", "memory_id": str(node.id)}, access,
                ))
    if enabled["fading"]:
        for node in nodes:
            age_cutoff = (personal_cutoff if node.scope == "user" and node.owner_id == access.principal.username
                          else cutoff)
            if (node.weight > 0.3 and node.updated_at < age_cutoff
                    and (node.id not in reads or reads[node.id] < age_cutoff) and access.can_write(node)):
                result.append(_insight(
                    "fading", "Memory has not been used recently", "Consider reducing its retrieval weight.",
                    [node], {"type": "fade", "weight": round(max(0.1, node.weight * 0.5), 2)}, access,
                ))

    if enabled["duplicates"] or enabled["connections"]:
        seen_pairs = set()
        for node in nodes[:50]:
            if node.embedding is None or not access.can_write(node):
                continue
            neighbors = await get_similar_memories(
                node.id, db, tenant_id=access.principal.tenant_id, threshold=0.78, max_results=5,
            )
            for neighbor in neighbors["results"]:
                other = by_id.get(neighbor["id"])
                if (other is None or not access.can_write(other) or other.scope != node.scope
                        or other.scope_id != node.scope_id
                        or (node.scope == "user" and other.owner_id != node.owner_id)):
                    continue
                pair = frozenset((node.id, other.id))
                if pair in seen_pairs or pair in linked:
                    continue
                seen_pairs.add(pair)
                if neighbor["score"] >= 0.93 and enabled["duplicates"]:
                    keep, older = sorted((node, other), key=lambda row: row.updated_at, reverse=True)
                    result.append(_insight(
                        "duplicates", "Near-duplicate memories", "Keep the newer memory and fade the older one.",
                        [keep, older], {"type": "merge", "keep": str(keep.id), "older": str(older.id)},
                        access, neighbor["score"],
                    ))
                elif enabled["connections"]:
                    result.append(_insight(
                        "connections", "Related memories are not linked", "Link these memories for graph retrieval.",
                        [node, other], {"type": "link", "source": str(node.id), "target": str(other.id)},
                        access, neighbor["score"],
                    ))
                if len(result) >= 100:
                    break

    # The tenant trigger concerns the full visible corpus, not the bounded
    # sample used to build a review. A large configured value must stay large.
    if (enabled["themes"] and policy["curation"]["compaction"] != "off"
            and total_memories >= policy["curation"]["size_trigger_records"]):
        groups = defaultdict(list)
        for node in nodes:
            if access.can_read(node):
                for domain in node.domains or []:
                    groups[domain].append(node)
        for domain, group in groups.items():
            if len(group) < 3:
                continue
            selected = group[:8]
            result.append(_insight(
                "themes", f"Consolidate {domain}", "Write one personal summary with links to these memories.",
                selected, {"type": "consolidate", "domain": domain}, access,
            ))
    return result[:100]


def _report(row: DreamRun) -> dict:
    return {
        "id": str(row.id), "started_at": row.started_at.isoformat(), "duration_ms": row.duration_ms,
        "trigger": row.trigger, "reviewed": row.reviewed, "insights": row.insights,
        "counts": dict(Counter(insight["kind"] for insight in row.insights)),
    }


async def list_runs(db: AsyncSession, access: Access) -> dict:
    current = await settings(db, access)
    rows = await dream_queries.runs(db, access)
    history = [
        {key: report[key] for key in ("id", "started_at", "duration_ms", "trigger", "reviewed", "counts")}
        | {"accepted": sum(i["status"] == "accepted" for i in row.insights),
           "dismissed": sum(i["status"] == "dismissed" for i in row.insights),
           "total": len(row.insights)}
        for row in rows for report in [_report(row)]
    ]
    return {"settings": current, "last": _report(rows[0]) if rows else None, "history": history}


async def run_now(db: AsyncSession, access: Access, *, trigger: str = "manual",
                  embedding: EmbeddingService, scheduled_at: datetime | None = None) -> dict:
    person = _person(access)
    if trigger not in ("manual", "scheduled"):
        raise ValueError("Unknown Dreaming trigger")
    tenant = access.principal.tenant_id
    prefs = (await user_prefs.load_prefs(db, tenant, person)).prefs
    if not prefs["dreaming"]["enabled"]:
        raise PermissionError("Dreaming is turned off in Preferences")
    policy = await user_prefs.tenant_policy(db, tenant)
    current = await settings(db, access)
    started = time.monotonic()
    nodes, total_memories = await knowledge_queries.dream_memories(db, access)
    insights = await _suggestions(db, access, nodes[:500], current["kinds"], policy, total_memories,
                                  prefs["dreaming"]["fade_after_days"])
    row = DreamRun(id=uuid.uuid4(), tenant_id=tenant, user_id=person, trigger=trigger,
                   reviewed=len(nodes), insights=insights,
                   duration_ms=round((time.monotonic() - started) * 1000))
    db.add(row)
    if trigger == "scheduled":
        schedule = await dream_queries.schedule(db, access, lock=True)
        if schedule is None:
            raise ValueError("A scheduled run requires an active schedule")
        schedule.last_run_at = scheduled_at or datetime.now(UTC)
        schedule.next_due_at = _next_due(current, schedule.last_run_at, schedule.last_run_at)
    stage_event(db, actor_id=person, tenant_id=tenant, event_type="dream.run_created",
                scope="user", owner_id=person,
                metadata={"run_id": str(row.id), "reviewed": len(nodes), "insights": len(insights)})
    await db.commit()
    await db.refresh(row)
    if policy["curation"]["compaction"] == "auto":
        for insight in insights:
            if current["auto"].get(insight["kind"], False):
                try:
                    await decide_insight(db, access, row.id, uuid.UUID(insight["id"]), decision="accept", auto=True,
                                         embedding=embedding)
                except Exception:
                    logger.exception("Automatic Dreaming action failed for run %s", row.id)
                    await db.rollback()
    return _report(row)


async def run_due(db: AsyncSession, *, allowed_users: set[str], embedding: EmbeddingService,
                  eligible: Callable[[str, str], Awaitable[bool]] | None = None,
                  limit: int = 20, now: datetime | None = None) -> list[dict]:
    """Run due schedules under row locks so multiple BFF replicas cannot run one twice."""
    now = now or datetime.now(UTC)
    attempted: set[tuple[str, str]] = set()
    completed = []
    for _ in range(limit):
        schedule = await dream_queries.due_schedule(db, now, attempted)
        if schedule is None:
            break
        key = (schedule.tenant_id, schedule.user_id)
        attempted.add(key)
        access = Access(Principal(username=schedule.user_id, role="user", tenant_id=schedule.tenant_id))
        try:
            allowed = (await eligible(schedule.tenant_id, schedule.user_id)
                       if eligible is not None else schedule.user_id in allowed_users)
            if not allowed:
                # Access lists are not the source of truth when dashboard roles
                # come from OpenShift RBAC. Preserve the due time so a temporary
                # denial (or an unavailable role source) cannot erase a person's
                # saved schedule.
                await db.rollback()
                continue
            await load_human_grants(db, access)
            current = await settings(db, access)
            if current["schedule"] == "off":
                # Personal or tenant opt-out may be temporary; check again later.
                schedule.next_due_at = (now + timedelta(days=1)
                                        if schedule.values.get("schedule") != "off" else None)
                await db.commit()
                continue
            # Tenant policy can reduce a personal nightly schedule to weekly.
            if (current["schedule"] == "weekly" and schedule.last_run_at
                    and schedule.last_run_at + timedelta(days=7) > now):
                schedule.next_due_at = _next_due(current, now, schedule.last_run_at)
                await db.commit()
                continue
            completed.append(await run_now(db, access, trigger="scheduled", embedding=embedding,
                                           scheduled_at=now))
        except Exception:
            await db.rollback()
            logger.exception("Scheduled Dreaming failed for tenant %s", schedule.tenant_id)
    return completed


async def decide_insight(db: AsyncSession, access: Access, run_id: uuid.UUID,
                         insight_id: uuid.UUID, *, decision: str, auto: bool = False,
                         embedding: EmbeddingService | None = None,
                         content: str | None = None) -> dict:
    person = _person(access)
    if decision not in ("accept", "dismiss"):
        raise ValueError("Decision must be accept or dismiss")
    row = await dream_queries.run(db, access, run_id, lock=True)
    if row is None:
        raise LookupError("Dreaming run not found")
    index = next((index for index, item in enumerate(row.insights) if item["id"] == str(insight_id)), None)
    if index is None:
        raise LookupError("Insight not found")
    insight = dict(row.insights[index])
    if content is not None and (decision != "accept" or insight["action"]["type"] != "consolidate"):
        raise ValueError("Custom content is only available for a consolidated memory")
    if insight["status"] != "proposed":
        raise ValueError("Insight has already been decided")
    if decision == "accept" and insight["action"]["type"] == "review":
        raise ValueError("Open the contradiction in Memory detail to review it")
    insight["status"] = "accepted" if decision == "accept" else "dismissed"
    insight["auto"] = auto
    updated = list(row.insights)
    updated[index] = insight
    row.insights = updated
    stage_event(db, actor_id=person, tenant_id=access.principal.tenant_id,
                event_type="dream.insight_decided", scope="user", owner_id=person,
                metadata={"run_id": str(run_id), "insight_id": str(insight_id), "decision": decision})
    if decision == "dismiss":
        await db.commit()
        return insight

    ids = [uuid.UUID(item["id"]) for item in insight["memories"]]
    visible = await knowledge_queries.visible_memories(db, access, ids)
    if len(visible) != len(ids):
        raise LookupError("A source memory is no longer available")
    nodes = {node.id: node for node in visible}
    if insight["action"]["type"] != "consolidate" and not all(access.can_write(node) for node in visible):
        raise PermissionError("Source memory can no longer be changed")

    action = insight["action"]
    if action["type"] in ("link", "merge"):
        source_id = uuid.UUID(action.get("source") or action["keep"])
        target_id = uuid.UUID(action.get("target") or action["older"])
        source, target = nodes[source_id], nodes[target_id]
        if (source.scope != target.scope or source.scope_id != target.scope_id
                or (source.scope == "user" and source.owner_id != target.owner_id)):
            raise PermissionError("The memories no longer share a writable scope")
        relationship = await create_relationship(RelationshipCreate(
            source_id=source_id, target_id=target_id,
            relationship_type=RelationshipType.related_to if action["type"] == "link"
            else RelationshipType.supersedes,
            created_by=person,
        ), db, commit=False)
        insight["result"] = str(relationship.id)
        row.insights = [insight if i == index else item for i, item in enumerate(row.insights)]
        stage_event(db, actor_id=person, tenant_id=access.principal.tenant_id,
                    event_type="memory.relationship_created", scope=source.scope, owner_id=source.owner_id,
                    memory_id=source.id,
                    metadata={"target_id": str(target.id), "relationship_type":
                              "related_to" if action["type"] == "link" else "supersedes"})
        if action["type"] == "link":
            await db.commit()
            return insight
        older = target
        stage_event(db, actor_id=person, tenant_id=access.principal.tenant_id,
                    event_type="memory.update", scope=older.scope, owner_id=older.owner_id,
                    memory_id=older.id, metadata={"reason": "dream_deduplication"})
        await update_memory(older.id, MemoryNodeUpdate(weight=round(max(0.1, older.weight * 0.5), 2)),
                            db, embedding, actor_id=person, driver_id=person)
        return insight
    if action["type"] == "fade":
        source = visible[0]
        insight["result"] = "Weight reduced"
        row.insights = [insight if i == index else item for i, item in enumerate(row.insights)]
        stage_event(db, actor_id=person, tenant_id=access.principal.tenant_id,
                    event_type="memory.update", scope=source.scope, owner_id=source.owner_id,
                    memory_id=source.id, metadata={"reason": "dream_fading"})
        await update_memory(source.id, MemoryNodeUpdate(weight=action["weight"]),
                            db, embedding, actor_id=person, driver_id=person)
        return insight
    if action["type"] == "consolidate":
        if embedding is None:
            raise ValueError("Embedding service is required for consolidation")
        content = content.strip() if content is not None else (
            f"{action['domain']}: " + "; ".join(node.stub for node in visible)
        )
        if not content:
            raise ValueError("A consolidated memory needs content")

        def audit_write(session, node):
            insight["result"] = str(node.id)
            row.insights = [insight if i == index else item for i, item in enumerate(row.insights)]
            stage_event(session, actor_id=person, tenant_id=access.principal.tenant_id,
                        event_type="dream.memory_consolidated", scope="user", owner_id=person,
                        memory_id=node.id, metadata={"run_id": str(run_id), "sources": [str(i) for i in ids]})
            stage_event(session, actor_id=person, tenant_id=access.principal.tenant_id,
                        event_type="memory.write", scope="user", owner_id=person,
                        memory_id=node.id, metadata={"source": "dreaming"})

        created, result = await create_memory(MemoryNodeCreate(
            content=content, scope="user", owner_id=person, actor_id=person, driver_id=person,
            source="dreaming", content_type="knowledge", weight=0.7,
            metadata={"dream_run_id": str(run_id), "source_memory_ids": [str(i) for i in ids]},
        ), db, embedding, tenant_id=access.principal.tenant_id,
            before_commit=audit_write, commit_seed=False)
        if created is None:
            await db.rollback()
            raise ValueError(result.get("reason") or "Curation blocked the consolidation")
        return insight
    raise ValueError("Unsupported insight action")
