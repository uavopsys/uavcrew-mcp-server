"""Lead contact logging routes through the generic action tool."""

import asyncio
from unittest.mock import AsyncMock

from mcp_server import server
from mcp_server.auth import DelegationClaims
from mcp_server.manifest import load_manifest


def test_manifest_has_lead_log_contact_action():
    action = load_manifest("manifest.json")["entities"]["lead"]["actions"]["log_contact"]
    assert action["method"] == "POST"
    assert action["path"] == "/leads/{id}/contact-log"
    assert "notes" in action["description"]
    assert "channel" in action["description"]


def test_lead_log_contact_action(monkeypatch):
    request = AsyncMock(return_value={"success": True, "status_code": 201})
    monkeypatch.setattr(server._api_client, "request", request)
    claims = DelegationClaims(
        tenant_id="tenant-1", org_id="org-1", agent="tucker", scope=["read:lead"],
    )
    claims_context = server._current_claims.set(claims)
    token_context = server._current_token.set("tenant-api-key")
    params = {"channel": "call", "notes": "Called Dana; wants a quote for Friday."}
    try:
        fn = getattr(server.action, "fn", server.action)
        result = asyncio.run(fn(entity="lead", action="log_contact", id="lead-uuid", params=params))
        assert result["success"] is True
        request.assert_awaited_once_with(
            "POST", "/leads/lead-uuid/contact-log", "tenant-api-key",
            params=params, query=None, extra_headers={"X-Agent": "tucker"},
        )
    finally:
        server._current_token.reset(token_context)
        server._current_claims.reset(claims_context)
