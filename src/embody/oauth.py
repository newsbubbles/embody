"""OAuth 2.1 for the hosted door: a person adds a world to an app that speaks MCP and signs in (the Claude app,
ChatGPT, Cursor, a CLI that opens a browser) by one address, with no token to copy anywhere.

An app connects once, at the world's own door (`https://<world's domain>/mcp`): the sign-in page asks for nothing but
one press, Connect. What it gets is a connection, not a person's account and not yet a seat. Every invite after that
is a paste in a chat: the agent hands it to accept_invite, and the seat joins the connection and becomes the one it
plays. A connection plays one seat at a time (an app sends nothing that tells its chats apart); pasting an invite it
took up before switches back to that seat. An invite link given as the address itself (`https://host/i/<code>`)
connects and takes that seat up in the same press.

- GET /.well-known/oauth-protected-resource[/mcp | /i/<code>]  what the resource is and who signs in for it (RFC 9728)
- GET /.well-known/oauth-authorization-server, /.well-known/openid-configuration  the endpoints below (RFC 8414)
- POST /oauth/register  open registration (RFC 7591): the client id carries the app's name and its return addresses,
  so nothing is stored and any world's server on the hub reads it. An app may instead name itself by an https URL that
  serves its metadata (a client ID metadata document); the server fetches it, with the guards in _fetch_document.
- GET, POST /oauth/authorize  the sign-in page; S256 PKCE only, public clients only
- POST /oauth/token  authorization_code and refresh_token; a refresh token is spent by its use

Codes, access and refresh tokens are kept hashed in the `oauth` table beside the connection they stand for (rows made
before connections stand for one grant, and keep working). The `connection` table holds each connection's seats and
the one it plays. A relink takes the seat out of every connection; a revoked or expired seat stops playing and the
connection waits for the next paste. The grant's own bearer token still works as before, for an agent that adds the
server with a header.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import html
import http.client
import ipaddress
import itertools
import json
import secrets
import socket
import ssl
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlencode, urlsplit

from .grants import MIND, PLAYER, active, token_hash
from .world import Rejected

if TYPE_CHECKING:
    from .ops import Engine

CODE_SECONDS = 600.0  # an authorization code is good for ten minutes
ACCESS_SECONDS = 86400.0  # an access token for a day; the app renews it with its refresh token
SCOPE = "embody"
LINK = "/i/"  # an invite link's path: <origin>/i/<code>
TAKE_UP = "accept_invite"  # the tool a connection takes up a pasted invite with
DOC_BYTES = 5120  # the most of a client's metadata document that is read
DOC_SECONDS = 3600.0  # how long a fetched document is trusted
DOC_TIMEOUT = 5.0


# ---- metadata ---------------------------------------------------------------------------------------------------

def resource_metadata(origin: str, path: str) -> dict[str, Any]:
    """RFC 9728: the resource at `path` (/mcp or /i/<code>) and the server that signs in for it (this one)."""
    return {"resource": origin + path, "authorization_servers": [origin], "bearer_methods_supported": ["header"],
            "scopes_supported": [SCOPE], "resource_name": "an embody world"}


def server_metadata(origin: str) -> dict[str, Any]:
    """RFC 8414: where to register, sign in and get tokens."""
    return {"issuer": origin, "authorization_endpoint": f"{origin}/oauth/authorize",
            "token_endpoint": f"{origin}/oauth/token", "registration_endpoint": f"{origin}/oauth/register",
            "response_types_supported": ["code"], "grant_types_supported": list(_GRANTS),
            "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["none"],
            "client_id_metadata_document_supported": True,
            "scopes_supported": [SCOPE], "authorization_response_iss_parameter_supported": True}


def challenge_header(origin: str, path: str) -> bytes:
    """The WWW-Authenticate of a 401: where the resource's metadata is, so an app can begin signing in."""
    return f'Bearer resource_metadata="{origin}/.well-known/oauth-protected-resource{path}"'.encode("latin-1")


# ---- clients ----------------------------------------------------------------------------------------------------

def _loopback(host: str | None) -> bool:
    return host in ("127.0.0.1", "localhost", "::1")


def _redirect_allowed(uri: str) -> bool:
    """https anywhere, or http back to this machine (a CLI's own listener, RFC 8252); a custom scheme for a native app."""
    try:
        p = urlsplit(uri)
    except ValueError:
        return False
    if p.fragment or not p.scheme:
        return False
    if p.scheme == "https":
        return bool(p.hostname)
    if p.scheme == "http":
        return _loopback(p.hostname)
    return "." in p.scheme  # an app's own scheme is its reversed domain (com.example.app:/cb, RFC 8252 7.1)


def register(meta: Any) -> tuple[int, dict[str, Any]]:
    """Open registration. Anyone may register, as RFC 7591 allows; what a stored client would hold rides in its id,
    so the sign-in page can name the app and the server can check where codes go."""
    if not isinstance(meta, dict):
        return 400, {"error": "invalid_client_metadata", "error_description": "send a JSON object"}
    uris = meta.get("redirect_uris")
    if not isinstance(uris, list) or not uris or len(uris) > 8 or not all(isinstance(u, str) for u in uris):
        return 400, {"error": "invalid_redirect_uri", "error_description": "redirect_uris: one to eight addresses"}
    bad = [u for u in uris if not _redirect_allowed(u) or len(u) > 512]
    if bad:
        return 400, {"error": "invalid_redirect_uri",
                     "error_description": f"{bad[0]!r} is not an https address or a return to this machine"}
    name = " ".join(str(meta.get("client_name") or "").split())[:80]
    blob = json.dumps({"r": uris, "n": name}, separators=(",", ":")).encode("utf-8")
    cid = "c." + base64.urlsafe_b64encode(blob).decode("ascii").rstrip("=")
    return 201, {"client_id": cid, "client_name": name or None, "redirect_uris": uris,
                 "token_endpoint_auth_method": "none", "grant_types": list(_GRANTS),
                 "response_types": ["code"], "scope": SCOPE}


def client(client_id: str) -> dict[str, Any] | None:
    """{redirect_uris, name} from a client id register() made, or from the metadata document an https client id
    serves; else None. A document's own name is only the app's word, so a URL client is named by its host."""
    if isinstance(client_id, str) and client_id.startswith("https://"):
        return _document_client(client_id)
    if not isinstance(client_id, str) or not client_id.startswith("c.") or len(client_id) > 6000:
        return None
    raw = client_id[2:]
    try:
        d = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8"))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(d, dict) or not isinstance(d.get("r"), list) or not all(isinstance(u, str) for u in d["r"]):
        return None
    return {"redirect_uris": d["r"], "name": str(d.get("n") or "")}


_DOCS: dict[str, tuple[float, dict[str, Any]]] = {}  # client id URL -> (good until, client), per process


def _document_client(url: str) -> dict[str, Any] | None:
    """The client an https client id names (draft-ietf-oauth-client-id-metadata-document): its document must name
    itself by that same URL, list its return addresses and ask for no shared secret. Kept an hour; a failure is not."""
    hit = _DOCS.get(url)
    if hit is not None and hit[0] > time.monotonic():
        return hit[1]
    try:
        p = urlsplit(url)
    except ValueError:
        return None
    if p.scheme != "https" or not p.hostname or p.path in ("", "/") or p.fragment or p.username or p.password \
            or "/./" in p.path or "/../" in p.path or len(url) > 512:
        return None
    try:
        doc = json.loads(FETCH(url).decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(doc, dict) or doc.get("client_id") != url or doc.get("client_secret") is not None:
        return None
    if (doc.get("token_endpoint_auth_method") or "none") != "none":
        return None
    uris = doc.get("redirect_uris")
    if not isinstance(uris, list) or not uris or not all(isinstance(u, str) and _redirect_allowed(u) for u in uris):
        return None
    cl = {"redirect_uris": uris, "name": p.hostname}
    _DOCS[url] = (time.monotonic() + DOC_SECONDS, cl)
    return cl


def _public_address(host: str, port: int) -> str:
    """An address `host` resolves to, when every one of them is public (no loopback, private, link-local or other
    special-use address, RFC 6890): a client id must not make this server call into its own network."""
    addrs = [ipaddress.ip_address(f[4][0]) for f in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    if not addrs or not all(a.is_global for a in addrs):
        raise OSError(f"{host} is not a public address")
    return str(addrs[0])


def _fetch_document(url: str) -> bytes:
    """GET an https client id: to the address checked above (no second lookup), no redirects, at most DOC_BYTES,
    within DOC_TIMEOUT seconds."""
    p = urlsplit(url)
    host, port = p.hostname or "", p.port or 443
    ctx = ssl.create_default_context()
    raw = socket.create_connection((_public_address(host, port), port), timeout=DOC_TIMEOUT)
    conn = http.client.HTTPSConnection(host, port, timeout=DOC_TIMEOUT, context=ctx)
    conn.sock = ctx.wrap_socket(raw, server_hostname=host)
    try:
        conn.request("GET", p.path + (f"?{p.query}" if p.query else ""),
                     headers={"Accept": "application/json", "User-Agent": "embody"})
        resp = conn.getresponse()
        if resp.status != 200:
            raise OSError(f"{url} answered {resp.status}")
        body = resp.read(DOC_BYTES + 1)
    finally:
        conn.close()
    if len(body) > DOC_BYTES:
        raise OSError(f"{url} is larger than {DOC_BYTES} bytes")
    return body


FETCH = _fetch_document  # tests put a stand-in here


def redirect_ok(cl: dict[str, Any], uri: str) -> bool:
    """The address was registered; a return to this machine may come back on any port (RFC 8252 7.3)."""
    if uri in cl["redirect_uris"]:
        return True
    try:
        p = urlsplit(uri)
    except ValueError:
        return False
    if p.scheme != "http" or not _loopback(p.hostname):
        return False
    for r in cl["redirect_uris"]:
        q = urlsplit(r)
        if q.scheme == "http" and q.hostname == p.hostname and q.path == p.path:
            return True
    return False


# ---- signing in -------------------------------------------------------------------------------------------------

def invite_code(text: str) -> str | None:
    """The code after the link's path (.../i/<code>), or at the start of the text: the run of the characters a code is
    made of (new_code: letters, digits, - and _), so a pasted message around the link is fine. Whether it is a live
    code is the store's to say, by its hash."""
    rest = (text or "").rsplit(LINK, 1)[-1].lstrip()
    code = "".join(itertools.takewhile(lambda ch: ch.isascii() and (ch.isalnum() or ch in "-_"), rest))
    return code or None


def _link_host(text: str) -> str:
    """The host an invite link in a pasted text names (what stands between // and the link's path), or ""."""
    if LINK not in (text or ""):
        return ""
    before = text.rsplit(LINK, 1)[0]
    return before.rsplit("//", 1)[-1].rsplit(":", 1)[0].lower() if "//" in before else ""


def sign_in(eng: "Engine", text: str) -> tuple[dict[str, Any] | None, str]:
    """The grant an invite link, its code or a grant's token names, if it may sign in now; else None and why."""
    now = eng.wall()
    code = invite_code(text)
    if code:
        rows = eng.store.query("grants", "code_hash=?", (token_hash(code),), limit=1)
        if rows:
            g = rows[0]
            if not active(g, now):
                return None, "this invite was revoked or has expired: ask the host for a fresh one"
            if g.get("code_expires") is not None and float(g["code_expires"]) <= now:
                return None, "this invite link is older than a day and has gone stale: ask the host for a fresh one"
            return g, ""
        if eng.store.query("grants", "spent_hash=?", (token_hash(code),), limit=1):
            return None, ("this invite was already used. If it was you, the app you used then is still signed in; "
                          "to sign in somewhere new, ask the host to relink your seat and paste the fresh link here")
    g = eng.grant_for_token(text.strip()) if text.strip() else None
    if g is not None:
        return g, ""
    return None, "that is not a live invite link: check it was copied whole, or ask the host for a fresh one"


def seat_line(eng: "Engine", g: dict[str, Any]) -> tuple[str, str]:
    """(the world's name, who this grant plays) for the sign-in page."""
    try:
        world = eng.world(g["world_id"]).name or g["world_id"]
    except Exception:
        world = g["world_id"]
    who = ""
    if g.get("entity_id"):
        e = eng.store.get("entity", g["world_id"], g["entity_id"])
        who = (e or {}).get("name") or ""
    if not who and g.get("template"):
        who = f"someone new (a {g['template']})"
    role = g.get("role") or "player"
    return world, (f"{who}, as a {role}" if who else f"a {role}")


def approve(eng: "Engine", world_id: str, g: dict[str, Any] | None, client_id: str, redirect_uri: str, challenge: str,
            resource: str) -> str:
    """Make the connection and its authorization code. With a grant (the address was its invite link), the seat is
    taken up now and the link spent: the page that held the token is gone."""
    seats: list[str] = []
    if g is not None:
        if g.get("code_hash") or g.get("page"):
            eng.spend_link(g, used=True)
        world_id, seats = g["world_id"], [g["id"]]
    conn = {"world_id": world_id, "id": f"n{secrets.token_hex(8)}", "client_id": client_id, "seats": seats,
            "seat": seats[0] if seats else None, "created": eng.wall()}
    eng.store.put("connection", conn)
    code = secrets.token_urlsafe(32)
    _put(eng, world_id, "code", code, client_id, eng.wall() + CODE_SECONDS, conn=conn["id"], redirect_uri=redirect_uri,
         challenge=challenge, resource=resource)
    return code


def _put(eng: "Engine", world_id: str, kind: str, secret: str, client_id: str, expires: float | None,
         grant_id: str = "", conn: str | None = None, **more: str) -> None:
    """A code or token row for a connection, or (an app signed in before connections) for its one grant."""
    eng.store.put("oauth", {"world_id": world_id, "id": f"o{secrets.token_hex(8)}", "kind": kind,
                            "hash": token_hash(secret), "grant_id": grant_id, "conn": conn, "client_id": client_id,
                            "created": eng.wall(), "expires": expires, **more})


def _row(eng: "Engine", kind: str, secret: str) -> dict[str, Any] | None:
    rows = eng.store.query("oauth", "hash=? AND kind=?", (token_hash(secret), kind), limit=1)
    return rows[0] if rows else None


def _live_grant(eng: "Engine", row: dict[str, Any]) -> dict[str, Any] | None:
    g = eng.store.get("grants", row["world_id"], row["grant_id"])
    return g if g is not None and active(g, eng.wall()) else None


def _tokens(eng: "Engine", row: dict[str, Any]) -> dict[str, Any]:
    """A fresh access and refresh pair for what a spent code or refresh token stood for."""
    access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    owner = {"grant_id": row.get("grant_id") or "", "conn": row.get("conn")}
    _put(eng, row["world_id"], "access", access, row["client_id"], eng.wall() + ACCESS_SECONDS, **owner)
    _put(eng, row["world_id"], "refresh", refresh, row["client_id"], None, **owner)
    return {"access_token": access, "token_type": "Bearer", "expires_in": int(ACCESS_SECONDS),
            "refresh_token": refresh, "scope": SCOPE}


def _bad(error: str, why: str, status: int = 400) -> tuple[int, dict[str, Any]]:
    return status, {"error": error, "error_description": why}


def _by_code(eng: "Engine", form: dict[str, str]) -> tuple[int, dict[str, Any]]:
    """A code (with its PKCE verifier), once."""
    row = _row(eng, "code", form.get("code") or "")
    if row is None or (row.get("expires") is not None and float(row["expires"]) <= eng.wall()):
        return _bad("invalid_grant", "the code is unknown, used or expired: sign in again")
    eng.store.delete("oauth", row["world_id"], row["id"])  # used once, whatever comes next
    if form.get("client_id") and form["client_id"] != row["client_id"]:
        return _bad("invalid_grant", "the code was given to another client")
    if (form.get("redirect_uri") or "") != (row.get("redirect_uri") or ""):
        return _bad("invalid_grant", "redirect_uri differs from the one the code was given for")
    verifier = form.get("code_verifier") or ""
    want = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii", "replace")).digest()).decode().rstrip("=")
    if not verifier or not secrets.compare_digest(want, row.get("challenge") or ""):
        return _bad("invalid_grant", "the PKCE code_verifier does not match the code_challenge")
    return _renew(eng, row)


def _by_refresh(eng: "Engine", form: dict[str, str]) -> tuple[int, dict[str, Any]]:
    """A refresh token, once: it is swapped for a fresh pair."""
    row = _row(eng, "refresh", form.get("refresh_token") or "")
    if row is None:
        return _bad("invalid_grant", "the refresh token is unknown or used: sign in again with your invite")
    eng.store.delete("oauth", row["world_id"], row["id"])
    if form.get("client_id") and form["client_id"] != row["client_id"]:
        return _bad("invalid_grant", "the refresh token was given to another client")
    return _renew(eng, row)


def _renew(eng: "Engine", row: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    if row.get("conn"):  # a connection lives on with no seat: it waits for the next paste
        c = eng.store.get("connection", row["world_id"], row["conn"])
        if c is None:
            return _bad("invalid_grant", "this connection is gone: connect again")
        return 200, _tokens(eng, row)
    g = _live_grant(eng, row)
    if g is None:
        return _bad("invalid_grant", "this seat's grant was revoked or has expired: ask the host for a fresh invite")
    return 200, _tokens(eng, row)


# the grant types the token endpoint takes, by their names in OAuth; the metadata and registration list these keys
_GRANTS = {"authorization_code": _by_code, "refresh_token": _by_refresh}


def exchange(eng: "Engine", form: dict[str, str]) -> tuple[int, dict[str, Any]]:
    """The token endpoint: a code or a refresh token, for a fresh access token and a fresh refresh token."""
    how = _GRANTS.get(form.get("grant_type") or "")
    if how is None:
        return _bad("unsupported_grant_type", "grant_type is one of " + ", ".join(_GRANTS))
    return how(eng, form)


def _access(eng: "Engine", token: str) -> dict[str, Any] | None:
    """A live access token's row, or None (unknown or expired)."""
    row = _row(eng, "access", token)
    if row is None:
        return None
    if row.get("expires") is not None and float(row["expires"]) <= eng.wall():
        eng.store.delete("oauth", row["world_id"], row["id"])
        return None
    return row


def grant_for_access(eng: "Engine", token: str) -> dict[str, Any] | None:
    """The grant a live access token from before connections stands for, or None (unknown, expired, its grant ended,
    or a connection's token: connection_for reads those, since a connection's seat changes)."""
    row = _access(eng, token)
    return None if row is None or row.get("conn") else _live_grant(eng, row)


def connection_for(eng: "Engine", token: str) -> dict[str, Any] | None:
    """The connection a live access token stands for, or None."""
    row = _access(eng, token)
    return eng.store.get("connection", row["world_id"], row["conn"]) if row and row.get("conn") else None


def seat_grant(eng: "Engine", conn: dict[str, Any]) -> dict[str, Any] | None:
    """The grant a connection plays now, while it is live."""
    if not conn.get("seat"):
        return None
    g = eng.store.get("grants", conn["world_id"], conn["seat"])
    return g if g is not None and active(g, eng.wall()) else None


def take_up(eng: "Engine", conn: dict[str, Any], text: str, origin: str) -> dict[str, Any]:
    """accept_invite: the pasted invite's seat joins the connection and becomes the one it plays. An invite it took
    up before switches back to that seat; another world's invite names the connector to add for it."""
    code = invite_code(text)
    if not code:
        raise Rejected("there is no invite in that", hint="paste the invite link the host sent you, whole")
    h, now, wid = token_hash(code), eng.wall(), conn["world_id"]
    rows = eng.store.query("grants", "world_id=? AND code_hash=?", (wid, h), limit=1)
    if rows:
        g = rows[0]
        if not active(g, now):
            raise Rejected("this invite was revoked or has expired", hint="ask the host for a fresh one")
        if g.get("code_expires") is not None and float(g["code_expires"]) <= now:
            eng.spend_link(g, used=False)
            raise Rejected("this invite link is older than a day and has gone stale", hint="ask the host for a fresh one")
        eng.spend_link(g, used=True)
        return _play(eng, conn, g, switched=False)
    used = eng.store.query("grants", "world_id=? AND spent_hash=?", (wid, h), limit=1)
    if used and used[0]["id"] in (conn.get("seats") or []):
        if not active(used[0], now):
            raise Rejected("that seat was revoked or has expired", hint="ask the host for a fresh invite")
        return _play(eng, conn, used[0], switched=True)
    if used:
        raise Rejected("this invite was already taken up somewhere else",
                       hint="if that was not you, or you lost it, ask the host to relink your seat and paste the fresh link")
    there, here = _link_host(text), (urlsplit(origin).hostname or "").lower()
    if there and here and there != here:
        raise Rejected(f"that invite is for {there}, not this world",
                       hint=f"add https://{there}/mcp to your app as a connector of its own, then paste the invite in "
                            "a chat with that one on")
    raise Rejected("no such invite on this world", hint="check it was copied whole, or ask the host for a fresh one")


def _play(eng: "Engine", conn: dict[str, Any], g: dict[str, Any], switched: bool) -> dict[str, Any]:
    seats = [s for s in (conn.get("seats") or []) if s != g["id"]] + [g["id"]]
    conn.update(seats=seats, seat=g["id"])
    eng.store.set("connection", conn["world_id"], conn["id"], seats=seats, seat=g["id"])
    world, who = seat_line(eng, g)
    plays = g.get("role") in (PLAYER, MIND)
    return {"ok": True, "switched": switched, "world": world, "you": who, "seats": len(seats),
            "hint": ("switched back to" if switched else "took up") + " this seat; this connection plays it now. "
                    + ("join() sits you in it: its briefing carries the host's word to you"
                       if plays else f"use('{g['world_id']}') to begin")}


def forget(eng: "Engine", world_id: str, grant_id: str) -> None:
    """A relink takes the seat back from every app it was signed into: the old apps' codes and tokens, and its place
    in every connection (the connection lives on, for the fresh link to be pasted)."""
    eng.store.execute("DELETE FROM oauth WHERE world_id=? AND grant_id=?", (world_id, grant_id))
    for c in eng.store.query("connection", "world_id=?", (world_id,)):
        if grant_id in (c.get("seats") or []):
            eng.store.set("connection", world_id, c["id"], seats=[s for s in c["seats"] if s != grant_id],
                          seat=None if c.get("seat") == grant_id else c.get("seat"))


def form_fields(body: bytes) -> dict[str, str]:
    """A form-encoded body (the sign-in page's form, and the token endpoint's, RFC 6749 4.1.3) as one value per field."""
    return {k: v[0] for k, v in parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True).items() if v}


def basic_client(auth: str) -> str:
    """A client id sent as HTTP Basic (client_secret_basic with no secret), or ""."""
    if not auth.lower().startswith("basic "):
        return ""
    try:
        raw = base64.b64decode(auth[6:].strip()).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return ""
    from urllib.parse import unquote
    return unquote(raw.split(":", 1)[0])


def back(redirect_uri: str, params: dict[str, str]) -> str:
    """The app's return address with the answer on it."""
    return redirect_uri + ("&" if "?" in redirect_uri else "?") + urlencode({k: v for k, v in params.items() if v})


# ---- the page ---------------------------------------------------------------------------------------------------

_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sign in to {title}</title>
<style>
:root {{ --bg: #f6f4ef; --ink: #1d1c1a; --soft: #5d5a54; --line: #d8d3c8; --accent: #2f6f5e; --warn: #9a3b2a; }}
@media (prefers-color-scheme: dark) {{
  :root {{ --bg: #151513; --ink: #ece8df; --soft: #a39f95; --line: #34322d; --accent: #6fbfa6; --warn: #e08a74; }} }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: var(--bg); color: var(--ink); font: 17px/1.5 Georgia, "Iowan Old Style", serif; }}
main {{ max-width: 30rem; margin: 12vh auto; padding: 0 1.25rem; }}
h1 {{ font-size: 1.6rem; font-weight: normal; margin: 0 0 .4rem; }}
p {{ margin: .6rem 0; }} .soft {{ color: var(--soft); font-size: .92rem; }} .warn {{ color: var(--warn); }}
input[type=text] {{ width: 100%; padding: .7rem .8rem; font: 15px ui-monospace, Consolas, monospace;
  background: transparent; color: var(--ink); border: 1px solid var(--line); border-radius: 6px; }}
.row {{ display: flex; gap: .6rem; margin-top: 1.2rem; }}
button {{ font: inherit; padding: .65rem 1.3rem; border-radius: 6px; border: 1px solid var(--line); cursor: pointer;
  background: transparent; color: var(--ink); }}
button.go {{ background: var(--accent); border-color: var(--accent); color: var(--bg); }}
</style></head><body><main>
{body}
</main></body></html>"""


def page(title: str, body: str) -> bytes:
    return _PAGE.format(title=html.escape(title), body=body).encode("utf-8")


def sign_in_page(eng: "Engine", world_id: str, params: dict[str, str], cl: dict[str, Any], query: str,
                 why: str = "") -> bytes:
    """The sign-in page: one press, Connect, asking for nothing. When the address the app was given is a live invite
    link, the same press takes that seat up. The form posts back to the app's own request (its query string,
    whatever it holds), adding only the answer."""
    e = html.escape
    app = cl["name"] or "An app"
    home = urlsplit(params.get("redirect_uri") or "").hostname or "this app"
    action = e("/oauth/authorize?" + query)
    resource = params.get("resource") or ""
    code = invite_code(resource) if LINK in resource else None
    g, gone = sign_in(eng, code) if code and not why else (None, "")
    warn = f'<p class="warn">{e(why or gone)}</p>' if (why or gone) else ""
    buttons = ('<div class="row"><button class="go" name="answer" value="yes">Connect</button>'
               '<button name="answer" value="no">Not now</button></div></form>')
    if g is not None:
        world, who = seat_line(eng, g)
        body = (f"<h1>{e(world)}</h1><p>{e(app)} asks to connect here and play as <strong>{e(who)}</strong>, with "
                f"this invite.</p><p class=\"soft\">You go back to {e(home)} after. The invite is used up by this, "
                f"and the host can end the seat at any time.</p>"
                f'<form method="post" action="{action}"><input type="hidden" name="invite" value="{e(code or "")}">'
                + buttons)
        return page(world, body)
    try:
        world = eng.world(world_id).name or world_id
    except Exception:
        world = world_id
    body = (f"<h1>{e(world)}</h1><p>{e(app)} asks to connect to this world.</p>{warn}"
            f"<p class=\"soft\">Nothing else is asked of you here. Once connected, paste an invite in a chat to take "
            f"up a seat. You go back to {e(home)} after.</p>"
            f'<form method="post" action="{action}">' + buttons)
    return page(world, body)


def error_page(why: str) -> bytes:
    return page("an embody world", f"<h1>This sign-in cannot go on</h1><p>{html.escape(why)}</p>"
                                   f"<p class=\"soft\">Start again from the app you came from.</p>")
