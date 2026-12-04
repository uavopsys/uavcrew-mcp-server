"""GET actions (e.g. membership.render) route params to the query string.

HTTP GET bodies are ignored, so ApiClient.request only forwards `query` for
GET. The generic action tool must pass GET action params as query, not body.
"""

import asyncio
from unittest.mock import AsyncMock

from mcp_server import server
from mcp_server.manifest import load_manifest


def test_manifest_membership_entity():
    """Membership is its own CRUD entity on the flat no-slash route."""
    entity = load_manifest("manifest.json")["entities"]["membership"]
    assert entity["path"] == "/campaigns/memberships"
    assert entity["read"] is True
    assert entity["search"] is False
    actions = entity["actions"]
    assert actions["create"]["method"] == "POST"
    assert actions["create"]["path"] == "/campaigns/memberships"
    assert actions["render"]["method"] == "GET"
    assert actions["render"]["path"] == "/campaigns/memberships/{id}/render"
    for verb in ("approve", "exclude", "reset", "touch", "reply"):
        assert actions[verb]["method"] == "POST"
        assert actions[verb]["path"] == f"/campaigns/memberships/{{id}}/{verb}"
        assert not actions[verb]["path"].endswith("/")


def test_manifest_campaign_is_crud_only():
    actions = load_manifest("manifest.json")["entities"]["campaign"]["actions"]
    assert set(actions) == {"create", "update"}
    assert actions["create"]["method"] == "POST"
    assert actions["create"]["path"] == "/campaigns/"
    assert actions["update"]["method"] == "PATCH"
    assert actions["update"]["path"] == "/campaigns/{id}"


def _run_action(monkeypatch, **kwargs):
    request = AsyncMock(return_value={"success": True, "status_code": 200})
    monkeypatch.setattr(server._api_client, "request", request)
    token_context = server._current_token.set("tenant-api-key")
    try:
        fn = getattr(server.action, "fn", server.action)
        result = asyncio.run(fn(**kwargs))
    finally:
        server._current_token.reset(token_context)
    return result, request


def test_get_action_params_become_query(monkeypatch):
    result, request = _run_action(
        monkeypatch,
        entity="membership",
        action="render",
        id="membership-uuid",
        params={"channel": "text"},
    )
    assert result["success"] is True
    request.assert_awaited_once_with(
        "GET",
        "/campaigns/memberships/membership-uuid/render",
        "tenant-api-key",
        params=None,
        query={"channel": "text"},
        extra_headers=None,
    )


def test_post_action_params_stay_in_body(monkeypatch):
    params = {"channel": "call", "outcome": "no_reply"}
    result, request = _run_action(
        monkeypatch,
        entity="membership",
        action="touch",
        id="membership-uuid",
        params=params,
    )
    assert result["success"] is True
    request.assert_awaited_once_with(
        "POST",
        "/campaigns/memberships/membership-uuid/touch",
        "tenant-api-key",
        params=params,
        query=None,
        extra_headers=None,
    )


def test_membership_create_uses_flat_collection_path(monkeypatch):
    params = {"campaign_id": "campaign-uuid", "lead_id": "lead-uuid"}
    result, request = _run_action(
        monkeypatch, entity="membership", action="create", params=params
    )
    assert result["success"] is True
    request.assert_awaited_once_with(
        "POST",
        "/campaigns/memberships",
        "tenant-api-key",
        params=params,
        query=None,
        extra_headers=None,
    )
