"""OAuth 2.1 for the hosted door: a person adds a world to an app that speaks MCP and signs in (the Claude app,
ChatGPT, Cursor, a CLI that opens a browser) by one address, with no token to copy anywhere.

The invite is the sign-in. The address to add is the invite link itself (`https://host/i/<code>`) or the plain door
(`https://host/mcp`); the app finds this server's metadata, registers itself, and opens the sign-in page, which names
the world and the seat and asks for one press (or, at the plain door, for the invite link). The app gets an access
token for that grant and a refresh token to renew it; the invite link is spent, as the token's first use spends it.

- GET /.well-known/oauth-protected-resource[/mcp | /i/<code>]  what the resource is and who signs in for it (RFC 9728)
- GET /.well-known/oauth-authorization-server, /.well-known/openid-configuration  the endpoints below (RFC 8414)
- POST /oauth/register  open registration (RFC 7591): the client id carries the app's name and its return addresses,
  so nothing is stored and any world's server on the hub reads it
- GET, POST /oauth/authorize  the sign-in page; S256 PKCE only, public clients only
- POST /oauth/token  authorization_code and refresh_token; a refresh token is spent by its use

Codes, access and refresh tokens are kept hashed in the `oauth` table beside the grant they stand for. A token dies
with its grant (revoke, expiry), and relink forgets every one of a grant's. The grant's own bearer token still works
as before, for an agent that adds the server with a header.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import html
import json
import re
import secrets
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlencode, urlsplit

from .grants import active, token_hash

if TYPE_CHECKING:
    from .ops import Engine

CODE_SECONDS = 600.0  # an authorization code is good for ten minutes
ACCESS_SECONDS = 86400.0  # an access token for a day; the app renews it with its refresh token
SCOPE = "embody"
_INVITE = re.compile(r"/i/([A-Za-z0-9_-]{8,})")
_CODE = re.compile(r"[A-Za-z0-9_-]{8,}")


# ---- metadata ---------------------------------------------------------------------------------------------------

def resource_metadata(origin: str, path: str) -> dict[str, Any]:
    """RFC 9728: the resource at `path` (/mcp or /i/<code>) and the server that signs in for it (this one)."""
    return {"resource": origin + path, "authorization_servers": [origin], "bearer_methods_supported": ["header"],
            "scopes_supported": [SCOPE], "resource_name": "an embody world"}


def server_metadata(origin: str) -> dict[str, Any]:
    """RFC 8414: where to register, sign in and get tokens."""
    return {"issuer": origin, "authorization_endpoint": f"{origin}/oauth/authorize",
            "token_endpoint": f"{origin}/oauth/token", "registration_endpoint": f"{origin}/oauth/register",
            "response_types_supported": ["code"], "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["none"],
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
                 "token_endpoint_auth_method": "none", "grant_types": ["authorization_code", "refresh_token"],
                 "response_types": ["code"], "scope": SCOPE}


def client(client_id: str) -> dict[str, Any] | None:
    """{redirect_uris, name} from a client id register() made, or None."""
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
    """The invite code in a link (.../i/<code>), or the text itself when it is one."""
    text = (text or "").strip()
    m = _INVITE.search(text)
    if m:
        return m.group(1)
    return text if _CODE.fullmatch(text) else None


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


def approve(eng: "Engine", g: dict[str, Any], client_id: str, redirect_uri: str, challenge: str, resource: str) -> str:
    """Mint the authorization code for this grant. The invite link is spent now: the page that held the token is gone."""
    if g.get("code_hash") or g.get("page"):
        eng.spend_link(g, used=True)
    code = secrets.token_urlsafe(32)
    _put(eng, g, "code", code, client_id, eng.wall() + CODE_SECONDS, redirect_uri=redirect_uri, challenge=challenge,
         resource=resource)
    return code


def _put(eng: "Engine", g: dict[str, Any], kind: str, secret: str, client_id: str, expires: float | None,
         **more: str) -> None:
    eng.store.put("oauth", {"world_id": g["world_id"], "id": f"o{secrets.token_hex(8)}", "kind": kind,
                            "hash": token_hash(secret), "grant_id": g["id"], "client_id": client_id,
                            "created": eng.wall(), "expires": expires, **more})


def _row(eng: "Engine", kind: str, secret: str) -> dict[str, Any] | None:
    rows = eng.store.query("oauth", "hash=? AND kind=?", (token_hash(secret), kind), limit=1)
    return rows[0] if rows else None


def _live_grant(eng: "Engine", row: dict[str, Any]) -> dict[str, Any] | None:
    g = eng.store.get("grants", row["world_id"], row["grant_id"])
    return g if g is not None and active(g, eng.wall()) else None


def _tokens(eng: "Engine", g: dict[str, Any], client_id: str) -> dict[str, Any]:
    access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    _put(eng, g, "access", access, client_id, eng.wall() + ACCESS_SECONDS)
    _put(eng, g, "refresh", refresh, client_id, None)
    return {"access_token": access, "token_type": "Bearer", "expires_in": int(ACCESS_SECONDS),
            "refresh_token": refresh, "scope": SCOPE}


def _bad(error: str, why: str, status: int = 400) -> tuple[int, dict[str, Any]]:
    return status, {"error": error, "error_description": why}


def exchange(eng: "Engine", form: dict[str, str]) -> tuple[int, dict[str, Any]]:
    """The token endpoint: a code (with its PKCE verifier) or a refresh token, for a fresh access token and a fresh
    refresh token. Codes and refresh tokens work once."""
    kind = form.get("grant_type") or ""
    cid = form.get("client_id") or ""
    if kind == "authorization_code":
        row = _row(eng, "code", form.get("code") or "")
        if row is None or (row.get("expires") is not None and float(row["expires"]) <= eng.wall()):
            return _bad("invalid_grant", "the code is unknown, used or expired: sign in again")
        eng.store.delete("oauth", row["world_id"], row["id"])  # used once, whatever comes next
        if cid and cid != row["client_id"]:
            return _bad("invalid_grant", "the code was given to another client")
        if (form.get("redirect_uri") or "") != (row.get("redirect_uri") or ""):
            return _bad("invalid_grant", "redirect_uri differs from the one the code was given for")
        verifier = form.get("code_verifier") or ""
        want = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii", "replace")).digest()).decode().rstrip("=")
        if not verifier or not secrets.compare_digest(want, row.get("challenge") or ""):
            return _bad("invalid_grant", "the PKCE code_verifier does not match the code_challenge")
        g = _live_grant(eng, row)
        if g is None:
            return _bad("invalid_grant", "this seat's grant was revoked or has expired: ask the host for a fresh invite")
        return 200, _tokens(eng, g, row["client_id"])
    if kind == "refresh_token":
        row = _row(eng, "refresh", form.get("refresh_token") or "")
        if row is None:
            return _bad("invalid_grant", "the refresh token is unknown or used: sign in again with your invite")
        eng.store.delete("oauth", row["world_id"], row["id"])
        if cid and cid != row["client_id"]:
            return _bad("invalid_grant", "the refresh token was given to another client")
        g = _live_grant(eng, row)
        if g is None:
            return _bad("invalid_grant", "this seat's grant was revoked or has expired: ask the host for a fresh invite")
        return 200, _tokens(eng, g, row["client_id"])
    return _bad("unsupported_grant_type", "grant_type is authorization_code or refresh_token")


def grant_for_access(eng: "Engine", token: str) -> dict[str, Any] | None:
    """The grant a live access token stands for, or None (unknown, expired, or its grant ended)."""
    row = _row(eng, "access", token)
    if row is None:
        return None
    if row.get("expires") is not None and float(row["expires"]) <= eng.wall():
        eng.store.delete("oauth", row["world_id"], row["id"])
        return None
    return _live_grant(eng, row)


def forget(eng: "Engine", world_id: str, grant_id: str) -> None:
    """Every code and token of one grant: a relink takes the seat back from every app it was signed into."""
    eng.store.execute("DELETE FROM oauth WHERE world_id=? AND grant_id=?", (world_id, grant_id))


def form_fields(body: bytes, ctype: str) -> dict[str, str]:
    """A form-encoded or JSON body as one value per field."""
    text = body.decode("utf-8", "replace")
    if "json" in (ctype or ""):
        try:
            d = json.loads(text or "{}")
        except ValueError:
            return {}
        return {str(k): str(v) for k, v in d.items() if isinstance(v, (str, int, float))} if isinstance(d, dict) else {}
    return {k: v[0] for k, v in parse_qs(text, keep_blank_values=True).items() if v}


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


def sign_in_page(eng: "Engine", params: dict[str, str], cl: dict[str, Any], why: str = "") -> bytes:
    """The sign-in page: with a live invite in the address the app was given, one press; else a box for the link."""
    e = html.escape
    app = cl["name"] or "An app"
    home = urlsplit(params.get("redirect_uri") or "").hostname or "this app"
    hidden = "".join(f'<input type="hidden" name="{e(k)}" value="{e(params.get(k) or "")}">'
                     for k in ("client_id", "redirect_uri", "state", "code_challenge", "code_challenge_method",
                               "resource", "scope"))
    code = invite_code(params.get("resource") or "") if _INVITE.search(params.get("resource") or "") else None
    g, gone = sign_in(eng, code) if code and not why else (None, "")
    warn = f'<p class="warn">{e(why or gone)}</p>' if (why or gone) else ""
    if g is not None:
        world, who = seat_line(eng, g)
        body = (f"<h1>{e(world)}</h1><p>{e(app)} asks to play here as <strong>{e(who)}</strong>, with this "
                f"invite.</p><p class=\"soft\">You go back to {e(home)} after. The invite is used up by this, and "
                f"the host can end the seat at any time.</p>"
                f'<form method="post" action="/oauth/authorize">{hidden}<input type="hidden" name="invite" '
                f'value="{e(code or "")}"><div class="row"><button class="go" name="answer" value="yes">Join</button>'
                f'<button name="answer" value="no">Not now</button></div></form>')
        return page(world, body)
    body = (f"<h1>Sign in with your invite</h1><p>{e(app)} asks to join a world on this server. Paste the invite "
            f"link the host sent you.</p>{warn}"
            f'<form method="post" action="/oauth/authorize">{hidden}'
            f'<input type="text" name="invite" placeholder="https://.../i/..." autocomplete="off" autofocus>'
            f'<div class="row"><button class="go" name="answer" value="yes">Join</button>'
            f'<button name="answer" value="no">Not now</button></div></form>'
            f'<p class="soft">You go back to {e(home)} after.</p>')
    return page("an embody world", body)


def error_page(why: str) -> bytes:
    return page("an embody world", f"<h1>This sign-in cannot go on</h1><p>{html.escape(why)}</p>"
                                   f"<p class=\"soft\">Start again from the app you came from.</p>")
