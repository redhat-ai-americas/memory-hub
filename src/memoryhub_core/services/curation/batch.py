"""Background curation scan using the same rule engine as write-time checks."""

import logging
import uuid
from collections import Counter

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.queries.curation import scan_candidates, visible_rules
from memoryhub_core.services.curation.pipeline import run_curation_pipeline
from memoryhub_core.services.curation.rules import seed_default_rules

logger = logging.getLogger(__name__)
SHARED_LAYERS = frozenset({"system", "organizational"})


def _event(access: Access, job_id: str, state: str, **details) -> AuditLog:
    actor = access.principal.username
    return AuditLog(
        event_type=f"curation.scan_{state}", actor_id=actor, driver_id=actor,
        scope="tenant", owner_id=actor, tenant_id=access.principal.tenant_id,
        decision="allowed" if state != "failed" else "denied",
        event_metadata={"job_id": job_id, **details},
    )


async def queue_scan(db: AsyncSession, access: Access) -> str:
    """Persist a queued job before an HTTP adapter schedules the worker."""
    if access.principal.role != "admin":
        raise ValueError("A batch scan requires an administrator")
    job_id = str(uuid.uuid4())
    db.add(_event(access, job_id, "queued"))
    await db.commit()
    return job_id


async def run_queued_scan(engine: AsyncEngine, access: Access, job_id: str) -> None:
    """Evaluate only moderated shared memories and store content-free totals.

    The queued and completion records live in the append-only audit log. A
    worker crash leaves a queued/started scan visible rather than inventing a
    successful result. A later scan can be started without changing old rows.
    """
    async with AsyncSession(bind=engine) as db:
        try:
            db.add(_event(access, job_id, "started"))
            await db.commit()
            await seed_default_rules(db, tenant_id=access.principal.tenant_id, commit=False)
            rules = await visible_rules(db, access)
            shared_names = {rule.name for rule in rules if rule.layer in SHARED_LAYERS}
            counts: Counter[str] = Counter()
            scanned = skipped = 0
            after = None
            while True:
                nodes = await scan_candidates(db, access, after=after)
                if not nodes:
                    break
                for node in nodes:
                    after = node.id
                    if not access.can_moderate(node) or access.hides_content(node):
                        continue
                    if node.storage_type != "inline":
                        skipped += 1
                        continue
                    result = await run_curation_pipeline(
                        content=node.content, embedding=node.embedding,
                        owner_id=node.owner_id, scope=node.scope,
                        session=db, tenant_id=access.principal.tenant_id,
                        commit_seed=False, exclude_memory_id=node.id,
                        allowed_layers=SHARED_LAYERS,
                    )
                    counts.update(name for name in result["matched_rules"] if name in shared_names)
                    scanned += 1
                if len(nodes) < 100:
                    break
            db.add(_event(
                access, job_id, "completed", scanned=scanned, skipped=skipped,
                rules=len(shared_names), counts=dict(counts),
            ))
            await db.commit()
        except Exception as exc:
            logger.exception("Curation scan %s failed", job_id)
            await db.rollback()
            db.add(_event(access, job_id, "failed", error=type(exc).__name__))
            await db.commit()
