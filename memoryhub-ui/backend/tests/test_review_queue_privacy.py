"""Review decisions expose a voluntary publishing request, not its private source."""

from types import SimpleNamespace

from memoryhub_core.authorization.human import Access, Principal

from src.review_adapter import _item


def _request():
    return SimpleNamespace(
        id="request-id", tenant_id="tenant-a", kind="promotion", state="open", outcome=None,
        requested_by="owner", created_at="private-time", reason="private reason",
        memory_id="private-memory-id", memory_scope="user", memory_scope_id="private-scope-id",
        memory_owner_id="owner", target_scope="project", target_scope_id="shared-project",
        project_id=None, project_role=None, assigned_to=None, assigned_at=None,
        decided_by=None, decided_at=None, decision_reason=None,
    )


def test_only_platform_admin_with_target_project_grant_decides_private_promotion():
    request = _request()
    admin = Access(Principal("reviewer", "admin", "tenant-a"), human_project_admins={"shared-project"})
    manager = Access(Principal("manager", "user", "tenant-a"), human_project_admins={"shared-project"})
    outsider = Access(Principal("outsider", "admin", "tenant-a"))

    assert admin.can_decide_request(request)
    assert not manager.can_decide_request(request)
    assert not outsider.can_decide_request(request)
    assert not Access(Principal("owner", "admin", "tenant-a"),
                      human_project_admins={"shared-project"}).can_decide_request(request)


def test_admin_review_projection_hides_private_memory_and_activity():
    request = _request()
    admin = Access(Principal("reviewer", "admin", "tenant-a"), human_project_admins={"shared-project"})
    response = _item(admin, request, None)

    assert response["id"] == "request-id"
    assert response["target_scope_id"] == "shared-project"
    assert response["memory"] is None
    assert all(response[field] is None for field in (
        "requested_by", "requested_at", "reason", "memory_id", "memory_scope_id", "decision_reason",
    ))
    assert "private" not in str(response)
