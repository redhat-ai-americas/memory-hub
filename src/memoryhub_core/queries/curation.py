"""Tenant and layer-aware curation rule retrieval."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, false, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.curation import CuratorRule
from memoryhub_core.models.memory import MemoryNode


def rule_visibility(tenant, owner):
    return and_(
        CuratorRule.tenant_id == tenant,
        or_(
            CuratorRule.layer.in_(("system", "organizational")),
            and_(CuratorRule.layer == "user", CuratorRule.owner_id == owner),
        ),
    )


async def rule_row(db: AsyncSession, rule_id, tenant, *, lock=False):
    stmt = select(CuratorRule).where(CuratorRule.id == rule_id, CuratorRule.tenant_id == tenant)
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def visible_rules(db: AsyncSession, access: Access, *, tier=None, enabled=None, layer=None):
    tenant_id = access.principal.tenant_id
    stmt = (
        select(CuratorRule)
        .where(
            rule_visibility(tenant_id, access.principal.username),
            CuratorRule.is_current.is_(True),
        )
        .order_by(CuratorRule.priority)
    )
    if tier:
        stmt = stmt.where(CuratorRule.tier == tier)
    if enabled is not None:
        stmt = stmt.where(CuratorRule.enabled == enabled)
    if layer:
        stmt = stmt.where(CuratorRule.layer == layer)
    result = await db.execute(stmt)
    rules = result.scalars().all()
    return rules


async def personal_rule_hit_counts(db: AsyncSession, access: Access, *, days: int = 7) -> dict[str, int]:
    """Count only this person's and their currently owned agents' writes.

    Both actor and memory owner are checked, so a transferred agent's old
    activity cannot appear in its new owner's count.
    """
    if access.principal.role != "user":
        raise ValueError("Personal rule counts require a user")
    identities = access.identities
    rule_name = AuditLog.event_metadata["rule"].astext
    stmt = (
        select(rule_name, func.count(AuditLog.id))
        .where(
            AuditLog.tenant_id == access.principal.tenant_id,
            AuditLog.event_type == "curation.rule_matched",
            AuditLog.timestamp >= datetime.now(UTC) - timedelta(days=days),
            AuditLog.actor_id.in_(identities),
            AuditLog.owner_id.in_(identities),
        )
        .group_by(rule_name)
    )
    return {name: count for name, count in (await db.execute(stmt)).all() if name}


async def scan_candidates(db: AsyncSession, access: Access, *, after=None, limit: int = 100):
    """Page only shared memories the requesting administrator can moderate."""
    if access.principal.role != "admin":
        raise ValueError("A batch scan requires an administrator")
    grants = []
    if "project" in access.moderation_scopes and access.human_project_admins:
        grants.append(and_(MemoryNode.scope == "project", MemoryNode.scope_id.in_(access.human_project_admins)))
    if "organizational" in access.moderation_scopes:
        grants.append(and_(MemoryNode.scope == "organizational", MemoryNode.owner_id.in_(access.identities)))
    stmt = (
        select(MemoryNode)
        .where(
            MemoryNode.tenant_id == access.principal.tenant_id,
            MemoryNode.is_current.is_(True), MemoryNode.status == "active",
            MemoryNode.deleted_at.is_(None), or_(*grants) if grants else false(),
        )
        .order_by(MemoryNode.id)
        .limit(limit)
    )
    if after is not None:
        stmt = stmt.where(MemoryNode.id > after)
    return (await db.execute(stmt)).scalars().all()


async def scan_event(db: AsyncSession, access: Access, job_id: str):
    """Latest status for one of this administrator's own scans."""
    stmt = (
        select(AuditLog)
        .where(AuditLog.tenant_id == access.principal.tenant_id,
               AuditLog.actor_id == access.principal.username,
               AuditLog.event_type.in_(("curation.scan_queued", "curation.scan_started",
                                        "curation.scan_completed", "curation.scan_failed")),
               AuditLog.event_metadata["job_id"].astext == job_id)
        .order_by(AuditLog.id.desc()).limit(1)
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def latest_completed_scan(db: AsyncSession, access: Access):
    stmt = (
        select(AuditLog)
        .where(AuditLog.tenant_id == access.principal.tenant_id,
               AuditLog.actor_id == access.principal.username,
               AuditLog.event_type == "curation.scan_completed")
        .order_by(AuditLog.id.desc()).limit(1)
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def history_rows(db: AsyncSession, parsed_id, tenant_id):
    # Single recursive CTE: walk backward to the oldest ancestor, then forward
    # through all descendants — replaces the previous O(N) per-version loop.
    chain_result = await db.execute(
        text("""
            WITH RECURSIVE
              ancestors(id, previous_version_id) AS (
                SELECT id, previous_version_id FROM curator_rules WHERE id = :seed_id AND tenant_id = :tenant_id
                UNION
                SELECT r.id, r.previous_version_id FROM curator_rules r
                JOIN ancestors a ON r.id = a.previous_version_id WHERE r.tenant_id = :tenant_id
              ),
              root AS (SELECT id FROM ancestors WHERE previous_version_id IS NULL),
              chain AS (
                SELECT r.id, r.version, r.is_current, r.name, r.edited_by, r.created_at,
                       r.tenant_id, r.layer, r.owner_id
                FROM curator_rules r JOIN root ON r.id = root.id WHERE r.tenant_id = :tenant_id
                UNION
                SELECT r.id, r.version, r.is_current, r.name, r.edited_by, r.created_at,
                       r.tenant_id, r.layer, r.owner_id
                FROM curator_rules r
                JOIN chain c ON r.previous_version_id = c.id WHERE r.tenant_id = :tenant_id
              )
            SELECT id, version, is_current, name, edited_by, created_at, tenant_id, layer, owner_id
            FROM chain
            ORDER BY version DESC
        """),
        {"seed_id": parsed_id, "tenant_id": tenant_id},
    )
    return chain_result.fetchall()
