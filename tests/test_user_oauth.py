"""User OAuth tokens: people connecting their own AI app to the gateway.

Covers discovery, the 401 hint, introspection (with cache), scope mapping,
token pass-through, and that X-Agent is not sent for user tokens.
"""

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

import mcp_server.server as srv
from mcp_server.user_oauth import UserOAuth, UserTokenInfo, gateway_scopes

INTROSPECT_URL = "https://app.test/oauth/introspect/"


@pytest.fixture
def oauth(monkeypatch):
    monkeypatch.setenv("AYNA_OAUTH_CLIENT_ID", "gw-id")
    monkeypatch.setenv("AYNA_OAUTH_CLIENT_SECRET", "gw-secret")
    monkeypatch.setenv("MCP_PUBLIC_URL", "https://mcp.test")
    cfg = UserOAuth({"introspection_path": "/oauth/introspect/"}, "https://app.test/api/v1")
    orig_oauth, orig_pk = srv._user_oauth, srv._public_key
    srv._user_oauth = cfg
    srv._public_key = b"k3-configured"
    yield cfg
    srv._user_oauth, srv._public_key = orig_oauth, orig_pk


def _mock_introspection(monkeypatch, payload, status=200, calls=None):
    real = httpx.AsyncClient

    def handler(request: httpx.Request):
        if calls is not None:
            calls.append(request)
        return httpx.Response(status, json=payload)

    monkeypatch.setattr(
        "mcp_server.user_oauth.httpx.AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
    )


ACTIVE = {
    "active": True,
    "scope": "ayna:read",
    "client_name": "Claude",
    "sub": "profile-1",
    "org_id": "org-1",
    "exp": 4102444800,
}


def test_config_derives_from_api_base(oauth):
    assert oauth.issuer == "https://app.test"
    assert oauth.introspection_url == INTROSPECT_URL
    assert oauth.resource_url == "https://mcp.test/mcp"
    assert oauth.ready


def test_scope_mapping():
    read = UserTokenInfo(sub="", org_id="", client_name="", scopes=["ayna:read"])
    write = UserTokenInfo(sub="", org_id="", client_name="", scopes=["ayna:read", "ayna:write"])
    assert gateway_scopes(read, ["aircraft", "pilot"]) == ["read:aircraft", "read:pilot"]
    assert "write:pilot" in gateway_scopes(write, ["aircraft", "pilot"])


@pytest.mark.anyio
async def test_protected_resource_metadata(oauth):
    async with AsyncClient(transport=ASGITransport(app=srv.app), base_url="http://test") as c:
        for path in (
            "/.well-known/oauth-protected-resource",
            "/.well-known/oauth-protected-resource/mcp",
        ):
            resp = await c.get(path)
            assert resp.status_code == 200
            data = resp.json()
            assert data["authorization_servers"] == ["https://app.test"]
            assert data["resource"] == "https://mcp.test/mcp"


@pytest.mark.anyio
async def test_401_points_to_metadata(oauth):
    async with AsyncClient(transport=ASGITransport(app=srv.app), base_url="http://test") as c:
        resp = await c.post("/mcp", json={})
    assert resp.status_code == 401
    assert (
        resp.headers["www-authenticate"]
        == 'Bearer resource_metadata="https://mcp.test/.well-known/oauth-protected-resource/mcp"'
    )


@pytest.mark.anyio
async def test_inactive_token_rejected(oauth, monkeypatch):
    _mock_introspection(monkeypatch, {"active": False})
    async with AsyncClient(transport=ASGITransport(app=srv.app), base_url="http://test") as c:
        resp = await c.post("/mcp", json={}, headers={"Authorization": "Bearer aat_x"})
    assert resp.status_code == 401


@pytest.mark.anyio
async def test_introspection_uses_basic_auth_and_caches(oauth, monkeypatch):
    calls = []
    _mock_introspection(monkeypatch, ACTIVE, calls=calls)
    info = await oauth.introspect("aat_abc")
    again = await oauth.introspect("aat_abc")
    assert info and again and info.client_name == "Claude"
    assert len(calls) == 1
    assert calls[0].url == INTROSPECT_URL
    assert calls[0].headers["authorization"].startswith("Basic ")
    assert b"token=aat_abc" in calls[0].content


@pytest.mark.anyio
async def test_introspection_fails_closed(oauth, monkeypatch):
    _mock_introspection(monkeypatch, {"error": "invalid_client"}, status=401)
    assert await oauth.introspect("aat_abc") is None


@pytest.mark.anyio
async def test_not_ready_without_credentials(monkeypatch):
    monkeypatch.delenv("AYNA_OAUTH_CLIENT_ID", raising=False)
    monkeypatch.delenv("AYNA_OAUTH_CLIENT_SECRET", raising=False)
    cfg = UserOAuth({"introspection_path": "/oauth/introspect/"}, "https://app.test/api/v1")
    assert not cfg.ready
    assert await cfg.introspect("aat_abc") is None


@pytest.mark.anyio
async def test_user_token_passed_through_without_x_agent(oauth, monkeypatch):
    _mock_introspection(monkeypatch, ACTIVE)
    seen = {}

    async def fake_get(path, token, extra_headers=None, **kw):
        seen.update(token=token, headers=extra_headers, claims=srv._get_claims())
        return {"success": True, "data": {"id": "1"}}

    monkeypatch.setattr(srv._api_client, "get", fake_get)

    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "get_entity", "arguments": {"entity": "aircraft", "id": "1"}},
    }
    headers = {
        "Authorization": "Bearer aat_abc",
        "Accept": "application/json, text/event-stream",
    }
    async with srv.mcp_app.lifespan(srv.app):
        async with AsyncClient(transport=ASGITransport(app=srv.app), base_url="http://test") as c:
            resp = await c.post("/mcp", json=body, headers=headers)
    assert resp.status_code == 200, resp.text
    assert seen["token"] == "aat_abc"
    assert seen["headers"] is None
    assert seen["claims"].agent == "Claude"
    assert "read:aircraft" in seen["claims"].scope
    assert "write:aircraft" not in seen["claims"].scope
