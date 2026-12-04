# ruff: noqa: F811 - shared fixtures imported from test_admin_privacy_pg
"""Connection checks use current grants and keep only the person's history."""

from unittest.mock import MagicMock, patch

from fastapi import HTTPException

from src.config import get_settings
from src.main import app
from tests.test_admin_privacy_pg import database, env  # noqa: F401 - shared PostgreSQL fixtures


def _clients(items):
    response = MagicMock()
    response.json.return_value = items
    return response


async def test_connect_guide_and_check_history_are_personal(env):
    http, act_as = env["http"], env["act_as"]
    original = app.dependency_overrides[get_settings]
    settings = original().model_copy(update={
        "public_mcp_url": "https://mcp.test.invalid/mcp/",
        "public_auth_url": "https://auth.test.invalid",
    })
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        with patch("src.routes._admin_request", return_value=_clients([
            {"client_id": "alice-agent", "active": True},
        ])):
            act_as("alice")
            guide = (await http.get("/api/connect")).json()
            assert guide["agents"] == ["alice-agent"] and guide["projects"] == ["atlas-p"]
            assert guide["mcp_url"] == "https://mcp.test.invalid/mcp/"
            assert [item["value"] for item in guide["formats"]] == [
                "claude-code", "agents-md", "system-prompt",
            ]
            assert all(item["host_checks_available"] is False for item in guide["formats"])
            run = await http.post("/api/verify/run")
            assert run.status_code == 200, run.text
            result = run.json()
            assert result["summary"] == {"pass": 4, "warn": 0, "fail": 0, "not_run": 2, "state": "partial"}
            assert [check["status"] for check in result["checks"][-2:]] == ["not_run", "not_run"]
            history = (await http.get("/api/verify")).json()
            assert [item["id"] for item in history["results"]] == [result["id"]]
            act_as("bob")
            assert (await http.get("/api/verify")).json()["results"] == []
            act_as("admin", "admin")
            assert (await http.get("/api/connect")).status_code == 403
            assert (await http.post("/api/verify/run")).status_code == 403
    finally:
        app.dependency_overrides[get_settings] = original


async def test_auth_failure_is_recorded_as_a_failed_check(env):
    http, act_as = env["http"], env["act_as"]
    act_as("alice")
    with patch("src.routes._admin_request", side_effect=HTTPException(503, "auth unavailable")):
        result = (await http.post("/api/verify/run")).json()
    assert result["summary"]["state"] == "fail"
    assert next(c for c in result["checks"] if c["id"] == "auth")["status"] == "fail"
    assert (await http.get("/api/verify")).json()["results"][0]["id"] == result["id"]
