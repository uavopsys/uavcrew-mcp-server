"""User OAuth tokens: people connecting their own AI app (Claude, ChatGPT, ...).

Second way into the gateway, next to UAVCrew's T1 JWT. Same tools for both.

  1. The app signs the user in at the client's OAuth server (Ayna) and gets
     an opaque access token (prefix "aat_").
  2. The gateway checks it with RFC 7662 introspection, authenticating as its
     own confidential client (AYNA_OAUTH_CLIENT_ID / AYNA_OAUTH_CLIENT_SECRET).
  3. The token itself is passed through to the client API, which applies the
     user's own rights. The gateway never swaps it for an org key (K4).

Discovery (RFC 9728): /.well-known/oauth-protected-resource names the
authorization server, and a 401 carries a WWW-Authenticate header pointing to it.
"""

import hashlib
import logging
import os
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger(__name__)

USER_TOKEN_PREFIX = "aat_"
SCOPE_READ = "ayna:read"
SCOPE_WRITE = "ayna:write"

_TIMEOUT = 10.0
_CACHE_SECONDS = 60
_CACHE_MAX = 5000


def is_user_token(token: str) -> bool:
    return token.startswith(USER_TOKEN_PREFIX)


@dataclass
class UserTokenInfo:
    """What introspection says about an active user token."""

    sub: str
    org_id: str
    client_name: str
    scopes: list[str] = field(default_factory=list)
    exp: int = 0

    @property
    def can_write(self) -> bool:
        return SCOPE_WRITE in self.scopes


def gateway_scopes(info: UserTokenInfo, entities: list[str]) -> list[str]:
    """Map the user's grant to the gateway's per-entity scopes.

    ayna:read -> read:<entity> for every entity; ayna:write adds write:<entity>.
    The client API still enforces the user's rights on every call.
    """
    scopes = [f"read:{e}" for e in entities] if SCOPE_READ in info.scopes else []
    if info.can_write:
        scopes += [f"write:{e}" for e in entities]
    return scopes


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else ""


class UserOAuth:
    """Config plus a short-lived introspection cache."""

    def __init__(self, config: dict, api_base_url: str):
        self.enabled = bool(config)
        issuer = os.environ.get("AYNA_OAUTH_ISSUER", "").strip() or config.get(
            "issuer", ""
        ).strip() or _origin(api_base_url)
        self.issuer = issuer.rstrip("/")
        self.introspection_url = os.environ.get(
            "AYNA_OAUTH_INTROSPECTION_URL", ""
        ).strip() or (
            _origin(api_base_url) + config.get("introspection_path", "/oauth/introspect/")
        )
        self.client_id = os.environ.get("AYNA_OAUTH_CLIENT_ID", "").strip()
        self.client_secret = os.environ.get("AYNA_OAUTH_CLIENT_SECRET", "").strip()
        public_url = os.environ.get("MCP_PUBLIC_URL", "").strip().rstrip("/")
        self.resource_url = (
            os.environ.get("MCP_RESOURCE_URL", "").strip()
            or (public_url + "/mcp" if public_url else "")
        )
        self.scopes_supported = config.get("scopes", [SCOPE_READ, SCOPE_WRITE])
        self._cache: dict[str, tuple[float, UserTokenInfo]] = {}

    @property
    def ready(self) -> bool:
        return self.enabled and bool(
            self.issuer and self.introspection_url and self.client_id and self.client_secret
        )

    def resource_metadata(self, resource_url: str) -> dict:
        return {
            "resource": self.resource_url or resource_url,
            "authorization_servers": [self.issuer],
            "scopes_supported": self.scopes_supported,
            "bearer_methods_supported": ["header"],
        }

    async def introspect(self, token: str) -> UserTokenInfo | None:
        """Return token info if active, None otherwise (fail closed)."""
        if not self.ready:
            return None
        key = hashlib.sha256(token.encode()).hexdigest()
        now = time.time()
        cached = self._cache.get(key)
        if cached and cached[0] > now:
            return cached[1]

        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
                resp = await client.post(
                    self.introspection_url,
                    data={"token": token},
                    auth=(self.client_id, self.client_secret),
                )
        except httpx.HTTPError as e:
            logger.warning("Token introspection failed: %s", e)
            return None
        if resp.status_code != 200:
            logger.warning("Token introspection returned HTTP %s", resp.status_code)
            return None
        try:
            data = resp.json()
        except ValueError:
            logger.warning("Token introspection returned non-JSON")
            return None
        if not data.get("active"):
            self._cache.pop(key, None)
            return None

        info = UserTokenInfo(
            sub=str(data.get("sub", "")),
            org_id=str(data.get("org_id", "")),
            client_name=str(data.get("client_name", "")),
            scopes=str(data.get("scope", "")).split(),
            exp=int(data.get("exp") or 0),
        )
        if len(self._cache) >= _CACHE_MAX:
            self._cache.clear()
        until = now + _CACHE_SECONDS
        if info.exp:
            until = min(until, info.exp)
        self._cache[key] = (until, info)
        return info
