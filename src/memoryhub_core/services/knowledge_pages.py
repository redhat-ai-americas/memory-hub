"""Living knowledge pages assembled from currently readable memories."""

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.queries import knowledge as knowledge_queries


async def page(db: AsyncSession, access: Access, *, kind: str, subject: str) -> dict:
    nodes, source_count = await knowledge_queries.page_memories(db, access, kind=kind, subject=subject)
    truncated = source_count > 500
    nodes = nodes[:500]
    now = datetime.now(UTC)
    questions = await knowledge_queries.open_questions(db, access, [node.id for node in nodes])

    def fact(node):
        return {
            "text": node.stub, "memory_id": str(node.id), "memory_ids": [str(node.id)],
            "similar": 0, "scope": node.scope, "weight": node.weight,
            "updated_at": node.updated_at.isoformat(),
            "stale": bool(node.relevant_until and node.relevant_until <= now),
            "contradicted": questions.get(node.id, 0),
        }

    grouped = defaultdict(list)
    for node in nodes:
        grouped[(node.domains or ["General"])[0]].append(fact(node))
    stale = [fact(node) for node in nodes if node.relevant_until and node.relevant_until <= now]
    open_items = [
        {"kind": "contradiction", "memory_id": str(node.id), "text": node.stub,
         "count": questions[node.id]}
        for node in nodes if node.id in questions
    ]
    summary = {
        "facts": len(nodes), "folded": 0, "sections": len(grouped),
        "entities": 0, "open_questions": len(open_items), "stale": len(stale),
    }
    return {
        "subject": {"kind": kind, "id": subject, "title": "You" if kind == "me" else subject},
        "generated_at": now.isoformat(), "rebuilt": True, "truncated": truncated,
        "source_count": source_count,
        "last_source_change": nodes[0].updated_at.isoformat() if nodes else None,
        "summary": summary,
        "highlights": [fact(node) for node in sorted(nodes, key=lambda row: row.weight, reverse=True)[:5]],
        "sections": [{"title": title, "facts": facts} for title, facts in sorted(grouped.items())],
        "entities": [],
        "recent": [
            {"memory_id": str(node.id), "text": node.stub, "updated_at": node.updated_at.isoformat(),
             "change": "new" if node.created_at >= now - timedelta(days=7) else "updated",
             "version": node.version}
            for node in nodes[:10]
        ],
        "questions": open_items, "stale": stale, "changes": None,
        "scopes": dict(Counter(node.scope for node in nodes)),
    }


async def index(db: AsyncSession, access: Access) -> list[dict]:
    if access.principal.role != "user":
        raise PermissionError("Knowledge pages are available to people only")
    subjects = [("me", "me"), *(("project", project) for project in sorted(access.human_projects))]
    result = []
    for kind, subject in subjects:
        data = await page(db, access, kind=kind, subject=subject)
        result.append({
            "kind": kind, "id": subject, "title": data["subject"]["title"],
            "source_count": data["source_count"], "generated_at": data["generated_at"],
            "fresh": True, "summary": data["summary"],
            "sections": [section["title"] for section in data["sections"]],
        })
    return result
