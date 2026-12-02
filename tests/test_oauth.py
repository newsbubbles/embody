"""Signing in (oauth.py): an app that speaks MCP adds the invite link as its server, signs in on our page, and plays."""
from __future__ import annotations

import base64
import hashlib
import html
import json
import re
import secrets
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from embody.grants import CODE_MARK, HOST_MARK
from tests.test_grants import _free_port, owner
from tests.test_ops import engine_with_two_rooms

REDIRECT = "http://127.0.0.1:5555/callback"


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    return verifier, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


@pytest.fixture()
def door():
    uvicorn = pytest.importorskip("uvicorn")
    from embody.mcp_server import build_server, http_app
    eng, w, i = engine_with_two_rooms()
    port = _free_port()
    eng.public_url = f"http://127.0.0.1:{port}/mcp"
    gm = owner(eng)
    gm.patch("Prisoner", {"playable": True})
    inv = gm.invite("player", entity="Prisoner", label="Sam")
    srv = build_server(gm, None, eng, http_only=True)
    server = uvicorn.Server(uvicorn.Config(http_app(srv), host="127.0.0.1", port=port, log_level="error"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    assert server.started
    try:
        yield eng, gm, inv, f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        t.join(timeout=5)


def _client(origin: str):
    httpx2 = pytest.importorskip("httpx2")
    return httpx2.Client(base_url=origin, follow_redirects=False, timeout=10)


def _register(c) -> str:
    r = c.post("/oauth/register", json={"redirect_uris": [REDIRECT], "client_name": "Test App"})
    assert r.status_code == 201, r.text
    return r.json()["client_id"]


def _authorize(c, client_id: str, challenge: str, resource: str, invite: str, state: str = "s1") -> dict[str, str]:
    q = {"response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT, "state": state,
         "code_challenge": challenge, "code_challenge_method": "S256", "resource": resource}
    r = c.post("/oauth/authorize?" + urlencode(q), data={"invite": invite, "answer": "yes"})
    assert r.status_code == 302, r.text
    got = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
    assert got["state"] == state and "code" in got
    return got


def test_the_invite_link_is_the_server_and_signing_in_is_one_press(door):
    eng, gm, inv, origin = door
    code = inv["link"].rsplit("/", 1)[1]
    assert inv["link"] in inv["page"] and CODE_MARK not in inv["page"] and HOST_MARK not in inv["page"]
    c = _client(origin)
    # an app with no token is told where to sign in, at /mcp and at the invite link's address
    r = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401
    assert f'resource_metadata="{origin}/.well-known/oauth-protected-resource/mcp"' in r.headers["www-authenticate"]
    r = c.post(f"/i/{code}", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401 and f"oauth-protected-resource/i/{code}" in r.headers["www-authenticate"]
    prm = c.get(f"/.well-known/oauth-protected-resource/i/{code}").json()
    assert prm["resource"] == f"{origin}/i/{code}" and prm["authorization_servers"] == [origin]
    meta = c.get("/.well-known/oauth-authorization-server").json()
    assert meta["issuer"] == origin and meta["token_endpoint"] == f"{origin}/oauth/token"
    assert "S256" in meta["code_challenge_methods_supported"]
    assert c.get("/.well-known/oauth-protected-resource/nope").status_code == 404
    # the page an app opens names the world and the seat; the reader's own GET of the invite still works
    client_id = _register(c)
    verifier, challenge = _pkce()
    q = {"response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT, "state": "s1",
         "code_challenge": challenge, "code_challenge_method": "S256", "resource": f"{origin}/i/{code}"}
    page = c.get("/oauth/authorize?" + urlencode(q))
    text = html.unescape(page.text)
    assert page.status_code == 200 and "Test App asks to play here as" in text and "Prisoner" in text and "Join" in text
    assert page.headers["x-frame-options"] == "DENY"
    assert c.get(f"/i/{code}").status_code == 200
    # Not now goes back with access_denied; a wrong link stays on the page and says why
    r = c.post("/oauth/authorize?" + urlencode(q), data={"invite": code, "answer": "no"})
    assert r.status_code == 302 and "error=access_denied" in r.headers["location"]
    r = c.post("/oauth/authorize?" + urlencode(q), data={"invite": "https://x.example/i/notarealcode", "answer": "yes"})
    assert r.status_code == 200 and "not a live invite" in html.unescape(r.text)
    got = _authorize(c, client_id, challenge, f"{origin}/i/{code}", code)
    assert got["iss"] == origin
    assert c.get(f"/i/{code}").status_code == 410  # signing in used the link up
    # the code is single use and bound to the verifier
    form = {"grant_type": "authorization_code", "code": got["code"], "redirect_uri": REDIRECT, "client_id": client_id,
            "code_verifier": "wrong" + verifier}
    r = c.post("/oauth/token", data=form)
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    r = c.post("/oauth/token", data={**form, "code_verifier": verifier})
    assert r.status_code == 400  # burned by the bad try
    # the plain door: the person pastes what they have (here the token); then the exchange
    verifier, challenge = _pkce()
    got = _authorize(c, client_id, challenge, f"{origin}/mcp", inv["token"], state="s2")
    r = c.post("/oauth/token", data={"grant_type": "authorization_code", "code": got["code"], "redirect_uri": REDIRECT,
                                     "client_id": client_id, "code_verifier": verifier})
    assert r.status_code == 200, r.text
    tok = r.json()
    assert tok["token_type"].lower() == "bearer" and tok["expires_in"] > 0 and tok["refresh_token"]
    assert r.headers["cache-control"] == "no-store"
    auth = {"authorization": f"Bearer {tok['access_token']}"}
    j = c.post("/op/join", json={}, headers=auth).json()
    assert j.get("ok") is not False and "Prisoner" in json.dumps(j)
    # refresh rotates: the new pair works, the old refresh token does not
    r = c.post("/oauth/token", data={"grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
                                     "client_id": client_id})
    assert r.status_code == 200, r.text
    tok2 = r.json()
    assert c.post("/oauth/token", data={"grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
                                        "client_id": client_id}).status_code == 400
    auth = {"authorization": f"Bearer {tok2['access_token']}"}
    assert c.post("/op/perceive", json={}, headers=auth).status_code == 200
    # relinking the seat signs every app out
    gm.relink(grant=inv["id"])
    assert c.post("/op/perceive", json={}, headers=auth).status_code == 401
    assert c.post("/oauth/token", data={"grant_type": "refresh_token", "refresh_token": tok2["refresh_token"],
                                        "client_id": client_id}).status_code == 400


def test_registration_and_the_sign_in_page_refuse_what_they_should(door):
    eng, gm, inv, origin = door
    c = _client(origin)
    assert c.post("/oauth/register", json={"redirect_uris": ["javascript:alert(1)"]}).status_code == 400
    assert c.post("/oauth/register", json={"redirect_uris": ["http://evil.example/cb"]}).status_code == 400
    client_id = _register(c)
    _, challenge = _pkce()
    q = {"response_type": "code", "client_id": client_id, "redirect_uri": "https://evil.example/cb",
         "code_challenge": challenge, "code_challenge_method": "S256"}
    assert c.get("/oauth/authorize?" + urlencode(q)).status_code == 400  # never sent to an address it did not register
    q = {"response_type": "code", "client_id": "c.forged", "redirect_uri": REDIRECT, "code_challenge": challenge}
    assert c.get("/oauth/authorize?" + urlencode(q)).status_code == 400
    q = {"response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT, "state": "x"}
    r = c.get("/oauth/authorize?" + urlencode(q))
    assert r.status_code == 302 and "error=invalid_request" in r.headers["location"]  # PKCE is required
    # a loopback redirect may come back on another port (RFC 8252)
    q = {"response_type": "code", "client_id": client_id, "redirect_uri": "http://127.0.0.1:6000/callback",
         "code_challenge": challenge, "code_challenge_method": "S256"}
    assert c.get("/oauth/authorize?" + urlencode(q)).status_code == 200


def test_an_mcp_client_signs_in_with_the_invite_link_and_plays(door):
    """The MCP SDK's own OAuth client, as Claude Code, the Claude app and others run it: discovery, registration,
    PKCE, the page, the exchange, then the tools, all at the invite link's address."""
    import anyio
    mcp = pytest.importorskip("mcp")
    httpx2 = pytest.importorskip("httpx2")
    from mcp.client.auth import OAuthClientProvider
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client
    from mcp.shared.auth import AuthorizationCodeResult, OAuthClientMetadata
    eng, gm, inv, origin = door
    link = inv["link"]
    got: dict[str, str] = {}

    class Memory:
        tokens = None
        info = None

        async def get_tokens(self):
            return self.tokens

        async def set_tokens(self, tokens):
            self.tokens = tokens

        async def get_client_info(self):
            return self.info

        async def set_client_info(self, info):
            self.info = info

    async def press_join(url: str) -> None:  # the person's browser: open the page, press Join
        async with httpx2.AsyncClient(follow_redirects=False, timeout=10) as b:
            page = await b.get(url)
            assert page.status_code == 200 and "Join" in page.text
            action = html.unescape(re.search(r'<form method="post" action="([^"]+)"', page.text).group(1))
            invite = html.unescape(re.search(r'name="invite" value="([^"]*)"', page.text).group(1))
            r = await b.post(origin + action, data={"invite": invite, "answer": "yes"})
            assert r.status_code == 302, r.text
            got.update({k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()})

    async def come_back() -> AuthorizationCodeResult:
        return AuthorizationCodeResult(code=got["code"], state=got.get("state"), iss=got.get("iss"))

    storage = Memory()
    provider = OAuthClientProvider(link, OAuthClientMetadata(redirect_uris=[REDIRECT], client_name="SDK client",
                                                             token_endpoint_auth_method="none",
                                                             grant_types=["authorization_code", "refresh_token"],
                                                             response_types=["code"]),
                                   storage, redirect_handler=press_join, callback_handler=come_back)

    async def run() -> tuple[list[str], str]:
        async with create_mcp_http_client(auth=provider) as http:
            async with streamable_http_client(link, http_client=http) as (read, write, *_):
                async with ClientSession(read, write) as s:
                    await s.initialize()
                    tools = [t.name for t in (await s.list_tools()).tools]
                    joined = await s.call_tool("join", {})
                    return tools, json.dumps([getattr(c, "text", "") for c in joined.content])

    tools, joined = anyio.run(run)
    assert "join" in tools and "perceive" in tools and "Prisoner" in joined
    assert storage.tokens is not None and storage.tokens.refresh_token
