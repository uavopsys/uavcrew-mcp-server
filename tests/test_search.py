"""The search tool goes through the backend's unified search endpoint.

The per-entity list endpoints ignore a search term, and the old
gateway called ``/search`` without the trailing slash, which 404s.
"""

import pytest

from mcp_server import server as srv

_search = getattr(srv.search, "fn", srv.search)


@pytest.fixture
def calls(monkeypatch):
    seen = []

    async def fake_get(path, token, query=None, extra_headers=None):
        seen.append({"path": path, "token": token, "query": query})
        return {"success": True, "data": {"results": {}, "total": 0}}

    monkeypatch.setattr(srv._api_client, "get", fake_get)
    monkeypatch.setattr(srv, "_resolve_token", lambda: "tok")
    monkeypatch.setattr(srv, "_agent_headers", lambda: None)
    return seen


@pytest.mark.anyio
async def test_untyped_search_uses_unified_endpoint(calls):
    result = await _search(query="MerriMax")
    assert result["success"] is True
    assert len(calls) == 1
    assert calls[0]["path"] == "/search/"
    assert calls[0]["query"]["q"] == "MerriMax"
    types = calls[0]["query"]["types"].split(",")
    assert "aircraft" in types
    assert set(types) <= srv.UNIFIED_SEARCH_TYPES


@pytest.mark.anyio
async def test_typed_search_is_scoped_and_keeps_the_query(calls):
    await _search(query="MerriMax", entity="aircraft")
    assert calls[0]["path"] == "/search/"
    assert calls[0]["query"] == {"q": "MerriMax", "types": "aircraft"}


@pytest.mark.anyio
async def test_entity_without_backend_search_says_so(calls):
    entity = next(
        name
        for name in srv.get_entity_names(srv._manifest)
        if (srv.get_entity(srv._manifest, name) or {}).get("search")
        and name not in srv.UNIFIED_SEARCH_TYPES
    )
    result = await _search(query="x", entity=entity)
    assert result["available"] is False
    assert "list_entities" in result["message"]
    assert calls == []
