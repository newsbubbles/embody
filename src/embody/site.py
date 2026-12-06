"""The public face of a hosted world, for anyone, with no grant: a landing page served from a folder at `/`, and three
answers built on the server from the world as it is.

  GET /chronicle.json    the world's own prose (scene events by default) told in the open, oldest first, and the days
                         the owner published with publish_chronicle: no player's words unless the owner put them there
  GET /now.json          the clock, the day's phases, and counts (bodies held, people, open seats): no names, no places
                         (/reach.json is the same feed by its first world's name, kept for pages already out)
  POST /seat-request     someone asking for a seat; kept in a file beside the database for the owner's `requests()`.
                         The answer carries a private status link, /seat-request/<token>, theirs alone
  GET /seat-request/<token>
                         that request's status: waiting, or the owner's answer (answer_request) with its note and
                         invite. The page folder's seat-request.html when it has one (the page reads <token>.json),
                         else the JSON itself
  GET /chronicle.xml     the published days as RSS 2.0, newest first, for a world whose meta sets `public_rss`;
                         otherwise the page folder's own chronicle.xml, if it has one

The two feeds answer only for a world whose meta says `public_feed: true`, so a site folder alone never makes a world's
log public. The page is plain files; a path that names a hidden file or climbs out of the folder is nobody's."""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import mimetypes
import re
import secrets
import time
from datetime import datetime, timezone
from email.utils import format_datetime, parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote

# Bookkeeping that is not something happening: "last_event_ago" skips it.
QUIET_KINDS = {"patched", "spawned", "destroyed", "linked", "unlinked", "related", "unrelated", "embodied", "released",
               "left", "joined", "intended", "remembered", "clock", "scheduled", "unscheduled", "tick", "opinion", "act_refused",
               "program_refused", "hand"}
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".json": "application/json", ".svg": "image/svg+xml", ".mp4": "video/mp4", ".vtt": "text/vtt; charset=utf-8",
         ".woff2": "font/woff2", ".woff": "font/woff", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
         ".webp": "image/webp", ".txt": "text/plain; charset=utf-8", ".ico": "image/x-icon",
         ".xml": "application/xml; charset=utf-8"}
CHUNK = 256 * 1024
LIMITS = {"name": 60, "contact": 120, "why": 400, "about": 1500}
NOTE_MAX, INVITE_MAX = 1500, 2000  # an owner's answer to a request: the note they read, the invite's paste
BODY_MAX = 24 * 1024           # bytes a seat request may be, form-encoded: room for `about` in any script
PER_ADDRESS = (3, 3600.0)       # requests one address may send in this many seconds
PER_DAY = 200                   # requests the door takes in a day, from everyone
RSS_ITEMS = 20                  # days the RSS feed carries, newest first


def _headers(scope: dict[str, Any]) -> dict[bytes, bytes]:
    return dict(scope.get("headers") or [])


async def _send(send: Any, status: int, body: bytes, ctype: str, extra: tuple = (), head: bool = False) -> None:
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", ctype.encode()), (b"content-length", str(len(body)).encode()), *extra]})
    await send({"type": "http.response.body", "body": b"" if head else body})


class Site:
    """One hosted world's public face. `root` is the page's folder (or None: no page, only the feeds); `requests` the
    file seat requests are appended to (or None: the door says it keeps none)."""

    def __init__(self, engine: Any, world_id: str | None, root: str | Path | None = None,
                 requests: str | Path | None = None):
        self.engine = engine
        self.world_id = world_id
        self.root = Path(root).resolve() if root else None
        self.requests = Path(requests) if requests else None
        self._cache: dict[str, tuple[float, bytes]] = {}
        self._asks: dict[str, list[float]] = {}
        self._day: list[float] = []

    # ---- routing ----------------------------------------------------------------------------------------------

    async def handle(self, scope: dict[str, Any], receive: Any, send: Any, path: str) -> bool:
        """Answer if this path is the site's; False hands it on to the door."""
        method = scope.get("method") or "GET"
        if path.startswith("/seat-request/") and method in ("GET", "HEAD"):
            await self._seat_status(scope, send, path[len("/seat-request/"):], method == "HEAD")
            return True
        if path == "/seat-request":
            if method != "POST":
                await _send(send, 405, b'{"ok": false, "reason": "a seat request is a POST"}', "application/json")
            else:
                await self._seat_request(scope, receive, send)
            return True
        if method not in ("GET", "HEAD"):
            return False
        head = method == "HEAD"
        if path in ("/chronicle.json", "/now.json", "/reach.json"):
            body = await self._feed("/now.json" if path == "/reach.json" else path)
            if body is None:
                return False
            await _send(send, 200, body, "application/json", extra=((b"cache-control", b"no-store"),), head=head)
            return True
        if path == "/chronicle.xml":
            host = _headers(scope).get(b"host", b"").decode("latin-1").strip()
            body = await self._feed(path, host)
            if body is not None:
                await _send(send, 200, body, "application/rss+xml; charset=utf-8",
                            extra=((b"cache-control", b"no-store"),), head=head)
                return True  # else the page folder's own file, below, the way a world with no public_rss has it
        f = self._file(path)
        if f is None:
            if path == "/robots.txt" and self.root is not None:
                # a link preview's crawler (X, Slack) reads this first; a refusal here reads as "keep out" and no card
                await _send(send, 200, b"User-agent: *\nAllow: /\n", "text/plain; charset=utf-8", head=head)
                return True
            return False
        await self._serve_file(scope, send, f, head)
        return True

    # ---- the page --------------------------------------------------------------------------------------------

    def _file(self, path: str) -> Path | None:
        if self.root is None:
            return None
        rel = unquote(path).lstrip("/")
        if rel == "" or rel.endswith("/"):
            rel += "index.html"
        parts = rel.split("/")
        if any(p in ("", "..") or p.startswith(".") for p in parts):
            return None
        f = (self.root / rel).resolve()
        if self.root not in f.parents or not f.is_file():
            return None
        return f

    async def _serve_file(self, scope: dict[str, Any], send: Any, f: Path, head: bool, extra: tuple = ()) -> None:
        """A file, whole or by one byte range (a phone's video player asks for ranges and plays nothing without them)."""
        size = f.stat().st_size
        ctype = TYPES.get(f.suffix.lower()) or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        cache = b"no-cache" if f.suffix.lower() in (".html", ".json") else b"public, max-age=3600"
        start, end, status = 0, size - 1, 200
        rng = _headers(scope).get(b"range", b"").decode("latin-1").strip()
        if rng.startswith("bytes=") and "," not in rng and size:
            a, _, b = rng[6:].partition("-")
            try:
                if a:
                    start, end = int(a), (min(int(b), size - 1) if b else size - 1)
                else:
                    start, end = max(0, size - int(b)), size - 1
            except ValueError:
                start, end = 0, -1
            if start > end or start >= size:
                await _send(send, 416, b"", "text/plain", extra=((b"content-range", f"bytes */{size}".encode()),))
                return
            status = 206
        length = end - start + 1 if size else 0
        hdrs = [(b"content-type", ctype.encode()), (b"content-length", str(length).encode()),
                (b"accept-ranges", b"bytes"), (b"cache-control", cache), *extra]
        if status == 206:
            hdrs.append((b"content-range", f"bytes {start}-{end}/{size}".encode()))
        await send({"type": "http.response.start", "status": status, "headers": hdrs})
        if head or length == 0:
            await send({"type": "http.response.body", "body": b""})
            return
        left = length
        with f.open("rb") as fh:
            fh.seek(start)
            while left > 0:
                chunk = fh.read(min(CHUNK, left))
                if not chunk:
                    break
                left -= len(chunk)
                await send({"type": "http.response.body", "body": chunk, "more_body": left > 0})
        if left > 0:
            await send({"type": "http.response.body", "body": b""})

    # ---- the feeds -------------------------------------------------------------------------------------------

    async def _feed(self, path: str, host: str = "") -> bytes | None:
        """Built under the engine's lock, kept a few seconds, so a crowd on the page costs what one visitor does."""
        ttl = 5.0 if path == "/now.json" else 30.0
        key = path + "|" + host
        hit = self._cache.get(key)
        now = time.monotonic()
        if hit and now - hit[0] < ttl:
            return hit[1]

        def build() -> Any:
            with self.engine.lock:
                if path == "/chronicle.xml":
                    return self.rss(host)
                return self.reach() if path == "/now.json" else self.chronicle()

        out = await asyncio.to_thread(build)
        if out is None:
            return None
        body = out if isinstance(out, bytes) else json.dumps(out, ensure_ascii=False).encode("utf-8")
        self._cache[key] = (now, body)
        return body

    def _world(self) -> Any:
        if not self.world_id or not self.engine.store.get("world", None, self.world_id):
            return None
        w = self.engine.world(self.world_id)
        return w if w.meta().get("public_feed") else None

    @staticmethod
    def _phases(w: Any, day: float) -> list[dict[str, Any]]:
        """When in the day each of the world's public timers comes round, from the next one pending of each kind."""
        public = set(w.meta().get("public_timers") or [])
        at: dict[str, float] = {}
        for s in w.pending():
            if s["kind"] in public and s["kind"] not in at:
                at[s["kind"]] = round(float(s["t"]) % day)
        return [{"name": k, "at": v} for k, v in sorted(at.items(), key=lambda kv: kv[1])]

    @staticmethod
    def _phase_now(phases: list[dict[str, Any]], t: float, day: float) -> str | None:
        if not phases:
            return None
        tod = t % day
        before = [p for p in phases if p["at"] <= tod]
        return (before[-1] if before else phases[-1])["name"]

    def chronicle(self) -> dict[str, Any] | None:
        """The world's own prose, oldest first: the kinds its meta lists as `public_chronicle` (default: scene), each
        text once, and only what was told in the open (`_open`)."""
        w = self._world()
        if w is None:
            return None
        meta = w.meta()
        day = float(meta.get("day_seconds") or 86400)
        kinds = [str(k) for k in (meta.get("public_chronicle") or ["scene"])]
        marks = ",".join("?" * len(kinds))
        rows = w.store.query("event", f"world_id=? AND kind IN ({marks})", [w.id, *kinds], order="seq DESC", limit=400)
        is_open = self._open(w, meta)
        entries, told = [], set()
        for r in reversed(rows):
            text = str((r.get("payload") or {}).get("text") or "").strip()
            if text and text not in told and is_open(r):  # a line the world says every day is told once
                told.add(text)
                entries.append({"day": int(float(r["t"]) // day) + 1, "kind": r["kind"], "text": text, "t": round(float(r["t"]))})
        phases = self._phases(w, day)
        days = self._told(w)
        return {"now": {"day": int(w.t // day) + 1, "phase": self._phase_now(phases, w.t, day)}, "entries": entries,
                "days": [{k: v for k, v in days[d].items() if k != "wall"} for d in sorted(days)]}

    @staticmethod
    def _told(w: Any) -> dict[int, dict[str, Any]]:
        """The published days by number, each in its last telling, with `wall`: the real time it was first told (None
        for a day told before the engine kept it), which a later telling never moves."""
        days: dict[int, dict[str, Any]] = {}
        first: dict[int, float] = {}
        for r in w.store.query("event", "world_id=? AND kind='chronicled'", (w.id,), order="seq"):
            p = r.get("payload") or {}
            d = int(p.get("day") or 0)
            if p.get("text"):
                if p.get("wall") is not None and d not in first:
                    first[d] = float(p["wall"])
                days[d] = {"day": d, "title": p.get("title"), "text": str(p["text"]), "t": round(float(r["t"])),
                           "wall": first.get(d)}
            else:
                days.pop(d, None)  # withdrawn
        return days

    def rss(self, host: str = "") -> bytes | None:
        """The published days as RSS 2.0, newest first, the latest RSS_ITEMS, for a world whose meta sets
        `public_rss` {title, description, link, day_link, self, language, item_title}; None (the page folder's own
        file answers) for any other, or while no day is told. Every name and address is the world's: `link` is the
        page (default the host's root), `day_link` a day's address with {day} (default the page's #day-{day}) and its
        guid too, so a reader never sees a day twice; `item_title` a day's title with {day} and {title} (default the
        title, else the day's number). A day's date is when it was first told in real time, else the date the page
        folder's own feed already gave it, else worked out from the clock; it never moves, and no two days share a
        minute."""
        w = self._world()
        cfg = w.meta().get("public_rss") if w is not None else None
        if not isinstance(cfg, dict):
            return None
        days = self._told(w)
        if not days:
            return None
        from . import prose
        base = str(cfg.get("link") or (("https://" + host + "/") if host else "/"))
        page = base.split("#")[0]
        day_link = str(cfg.get("day_link") or (page + "#day-{day}"))
        own = str(cfg.get("self") or (page.rstrip("/") + "/chronicle.xml"))
        known = self._dates_on_file()
        rate = float(w.clock().get("rate") or 0)
        now = float(w.wall())
        items = []
        for d in sorted(days):
            x = days[d]
            link = day_link.replace("{day}", str(d))
            when = x["wall"]
            if when is None:
                when = known.get(link)
            if when is None:
                when = now - ((w.t - x["t"]) / rate if rate > 0 else 0.0)
            items.append({"day": d, "title": x["title"], "text": x["text"], "link": link, "when": float(when) // 60 * 60})
        for a, b in zip(items, items[1:]):
            if b["when"] <= a["when"]:
                b["when"] = a["when"] + 60  # a reader that sorts by date keeps the days in their order
        items = list(reversed(items))[:RSS_ITEMS]
        title_of = str(cfg.get("item_title") or "{title}")

        def esc(text: Any) -> str:
            return html.escape(str(text), quote=False)

        def stamp(t: float) -> str:
            return format_datetime(datetime.fromtimestamp(t, timezone.utc), usegmt=True)

        out = ['<?xml version="1.0" encoding="UTF-8"?>', '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">',
               "<channel>", f"  <title>{esc(cfg.get('title') or w.name)}</title>", f"  <link>{esc(base)}</link>",
               f"  <description>{esc(cfg.get('description') or cfg.get('title') or w.name)}</description>"]
        if cfg.get("language"):
            out.append(f"  <language>{esc(cfg['language'])}</language>")
        out.append(f"  <lastBuildDate>{stamp(items[0]['when'])}</lastBuildDate>")
        out.append(f'  <atom:link href="{html.escape(own)}" rel="self" type="application/rss+xml"/>')
        for it in items:
            named = prose.plain(it["title"]) if it["title"] else ""
            line = title_of.replace("{day}", str(it["day"])).replace("{title}", named or str(it["day"]))
            out += ["  <item>", f"    <title>{esc(line)}</title>", f"    <link>{esc(it['link'])}</link>",
                    f'    <guid isPermaLink="true">{esc(it["link"])}</guid>', f"    <pubDate>{stamp(it['when'])}</pubDate>",
                    f"    <description>{esc(prose.html(it['text'], head=3))}</description>", "  </item>"]
        out += ["</channel>", "</rss>", ""]
        # plain ASCII, the rest as character references: it reads the same whatever a reader assumes of its encoding
        return "".join(c if ord(c) < 128 else f"&#{ord(c)};" for c in chr(10).join(out)).encode("ascii")

    def _dates_on_file(self) -> dict[str, float]:
        """The date each item in the page folder's own chronicle.xml already carries, by guid: a day a reader has seen
        keeps the date it was given."""
        f = self._file("/chronicle.xml")
        if f is None:
            return {}
        try:
            raw = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return {}
        found: dict[str, float] = {}
        for block in re.findall(r"<item>(.*?)</item>", raw, re.S):
            guid = re.search(r"<guid[^>]*>(.*?)</guid>", block, re.S)
            date = re.search(r"<pubDate>(.*?)</pubDate>", block, re.S)
            if guid and date:
                try:
                    found[html.unescape(guid.group(1).strip())] = parsedate_to_datetime(date.group(1).strip()).timestamp()
                except (TypeError, ValueError):
                    pass
        return found

    @staticmethod
    def _open(w: Any, meta: dict[str, Any]) -> Any:
        """Whether a scene was told in the open, for anyone to read: not to one body (reach 0), not veiled (`seen_by`),
        not a dream, not one its world marked `public: false`, and no place or body in it (its path then, its actor, and its target's
        places now) hidden then or now, or one of the world's own fences (meta `public_exclude`: ids of places, whose
        insides stay off the feed too)."""
        from .ops import hidden_when
        hidden_then = hidden_when(w)
        fence = {str(x) for x in (meta.get("public_exclude") or []) if x}
        up: dict[str, list[str]] = {}

        def hidden(eid: str, t: float) -> bool:
            e = w.get(eid)
            return eid in fence or bool(e and e["state"].get("hidden")) or hidden_then(eid, t)

        def is_open(r: dict[str, Any]) -> bool:
            p = r.get("payload") or {}
            if r.get("reach") == 0 or p.get("seen_by") is not None or p.get("dream") or p.get("public") is False:
                return False
            ids = list(r.get("path") or [])
            if r.get("actor_id"):
                ids.append(r["actor_id"])  # a hidden body's deed is not the open's either
            tgt = r.get("target_id")
            if tgt:
                if tgt not in up:
                    up[tgt] = w.ancestors(tgt) if w.get(tgt) else []
                ids += [tgt, *up[tgt]]
            return not any(hidden(i, float(r["t"])) for i in dict.fromkeys(ids))
        return is_open

    def reach(self) -> dict[str, Any] | None:
        """The world right now, for anyone: the clock and counts, nothing anyone could be found by."""
        w = self._world()
        if w is None:
            return None
        meta = w.meta()
        day = float(meta.get("day_seconds") or 86400)
        ck = w.clock()
        out: dict[str, Any] = {"clock": {"t": round(w.t), "rate": ck["rate"], "running": ck["running"], "day_seconds": day,
                                         "phases": self._phases(w, day)}}
        # awake: bodies someone holds now, a player or a mind (a mind that waits on a watcher is still there)
        out["awake"] = sum(1 for p in w.principals() if p.get("entity_id") and w.get(p["entity_id"]))
        people = str(meta.get("people_type") or "person")
        is_person: dict[str, bool] = {}
        everyone = w.find(limit=None)
        n = 0
        for e in everyone:
            if e["type"] not in is_person:
                is_person[e["type"]] = any(s["id"] == people for s in w.schema_chain(e["type"]))
            if is_person[e["type"]] and not e["state"].get("dead"):
                n += 1
        out["people"] = n
        kept = {g["entity_id"] for g in w.store.query("grants", "world_id=? AND revoked=0", (w.id,)) if g.get("entity_id")}
        out["seats_open"] = sum(1 for e in everyone
                                if e["state"].get("playable") and not w.embodied(e["id"]) and e["id"] not in kept)
        for r in w.store.query("event", "world_id=?", (w.id,), order="seq DESC", limit=200):
            if r["kind"] not in QUIET_KINDS:
                if ck["rate"]:
                    out["last_event_ago"] = round(max(0.0, w.t - float(r["t"])) / ck["rate"])
                break
        board = meta.get("public_board")
        if isinstance(board, list):
            out["board"] = board[:3]
        return out

    # ---- seat requests ---------------------------------------------------------------------------------------

    def _address(self, scope: dict[str, Any]) -> str:
        fwd = _headers(scope).get(b"x-forwarded-for", b"").decode("latin-1").split(",")[0].strip()
        return fwd or str((scope.get("client") or ("?",))[0])

    async def _seat_request(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        """Someone asks for a seat. Checked again here (the page's checks are the browser's), limited by address, and
        appended to the requests file; the address itself is never written down."""
        raw = b""
        while True:
            msg = await receive()
            raw += msg.get("body", b"")
            if len(raw) > BODY_MAX:
                await _send(send, 413, b'{"ok": false, "reason": "too long"}', "application/json")
                return
            if not msg.get("more_body"):
                break
        form = "application/x-www-form-urlencoded" in _headers(scope).get(b"content-type", b"").decode("latin-1")

        async def answer(status: int, reason: str = "", token: str = "") -> None:
            if form:  # a browser without JavaScript posted the form: on to its status page, or back to the form
                where = (b"/seat-request/" + token.encode() if token else b"/#seat") if status < 300 \
                    else b"/?seat=" + str(status).encode() + b"#seat"
                await send({"type": "http.response.start", "status": 303,
                            "headers": [(b"location", where), (b"content-length", b"0")]})
                await send({"type": "http.response.body", "body": b""})
            else:
                await _send(send, status, json.dumps({"ok": status < 300, **({"reason": reason} if reason else {}),
                                                      **({"key": token, "status": "/seat-request/" + token}
                                                         if token else {})}).encode(),
                            "application/json")

        try:
            if form:
                d: Any = {k: v[0] for k, v in parse_qs(raw.decode("utf-8"), keep_blank_values=True).items()}
            else:
                d = json.loads(raw.decode("utf-8") or "{}")
            if not isinstance(d, dict):
                raise ValueError("not an object")
        except (ValueError, UnicodeDecodeError):
            await answer(400, "the body is not a JSON object")
            return
        if str(d.get("website") or "").strip():
            await answer(202)  # the field people cannot see: something filled it in; it looks taken and is kept nowhere
            return
        ask = {k: " ".join(str(d.get(k) or "").split()) for k in ("name", "contact", "side", "why")}
        ask["about"] = _lines(d.get("about"))
        sides = None
        if self.world_id and self.engine.store.get("world", None, self.world_id):
            sides = self.engine.world(self.world_id).meta().get("seat_sides")
        bad = [k for k in ("name", "contact") if not ask[k]] + [k for k, n in LIMITS.items() if len(ask[k]) > n]
        if (sides and ask["side"] not in sides) or len(ask["side"]) > 40:
            bad.append("side")
        if bad:
            await answer(422, "check " + ", ".join(sorted(set(bad))))
            return
        if self.requests is None:
            await answer(503, "this server keeps no seat requests")
            return
        now = time.time()
        who = self._address(scope)
        mine = [t for t in self._asks.get(who, []) if now - t < PER_ADDRESS[1]]
        self._day = [t for t in self._day if now - t < 86400]
        if len(mine) >= PER_ADDRESS[0] or len(self._day) >= PER_DAY:
            await answer(429, "too many requests; try again later")
            return
        self._asks[who] = mine + [now]
        self._day.append(now)
        token = secrets.token_urlsafe(18)
        row = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "world": self.world_id,
               "id": "req-" + secrets.token_hex(4), "key": _key(token), **ask}
        try:
            self.requests.parent.mkdir(parents=True, exist_ok=True)
            with self.requests.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            await answer(500, "the request could not be kept")
            return
        await answer(201, token=token)

    async def _seat_status(self, scope: dict[str, Any], send: Any, rest: str, head: bool) -> None:
        """One request's status, for whoever holds its link. Only the token's hash is kept, so the file alone opens
        no status page; the page and its JSON send no referrer, so the link never leaves on a click to the join."""
        raw = rest.endswith(".json")
        token = rest[:-5] if raw else rest
        quiet = ((b"cache-control", b"no-store"), (b"referrer-policy", b"no-referrer"), (b"x-robots-tag", b"noindex"))
        page = self._file("/seat-request.html")
        if not raw and page is not None:
            await self._serve_file(scope, send, page, head, extra=quiet[1:])
            return
        found = None
        if re.fullmatch(r"[A-Za-z0-9_-]{16,64}", token) and self.world_id:
            found = await asyncio.to_thread(seat_status, self.requests, self.world_id, token)
        if found is None:
            await _send(send, 404, b'{"ok": false, "reason": "no request with that link"}', "application/json",
                        extra=quiet, head=head)
            return
        await _send(send, 200, json.dumps({"ok": True, **found}, ensure_ascii=False).encode("utf-8"),
                    "application/json", extra=quiet, head=head)


def _state(answer: dict[str, Any] | None) -> str:
    return "waiting" if not answer else ("ready" if answer.get("invite") else "closed")


def _key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _lines(text: Any) -> str:
    """Free text kept with its line breaks: each line's spaces squeezed, at most one blank line in a row."""
    out: list[str] = []
    for line in str(text or "").splitlines():
        line = " ".join(line.split())
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


def _rows(path: str | Path | None, world_id: str) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """One world's requests, oldest first, and the last answer to each by request id. A request from before ids
    has one made from what it says, the same on every read."""
    if not path or not Path(path).is_file():
        return [], {}
    asks: list[dict[str, Any]] = []
    answers: dict[str, dict[str, Any]] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if not isinstance(r, dict) or r.get("world") != world_id:
            continue
        if r.get("answer"):
            answers[r["answer"]] = r
            continue
        if not r.get("id"):
            made = "|".join(str(r.get(k) or "") for k in ("at", "name", "contact"))
            r["id"] = "req-" + hashlib.sha256(made.encode("utf-8")).hexdigest()[:8]
        asks.append(r)
    return asks, answers


def read_requests(path: str | Path | None, world_id: str, limit: int | None = 50) -> list[dict[str, Any]]:
    """The seat requests kept for one world, newest first, each with its id and `state` (waiting; ready, answered
    with an invite; closed, answered without one): never the status link's key, nor the invite an answer carries. limit None: every one."""
    asks, answers = _rows(path, world_id)
    out = []
    for r in reversed(asks):  # newest first
        a = answers.get(r["id"])
        row = {k: v for k, v in r.items() if k != "key"}
        row["link"] = bool(r.get("key"))  # whether the asker has a status link to read an answer at
        row["state"] = _state(a)
        if a:
            row["answered"] = a.get("at")
            row["note"] = a.get("note", "")
            row["invited"] = bool(a.get("invite"))
        out.append(row)
    return out if limit is None else out[:limit]


def seat_status(path: str | Path | None, world_id: str, token: str) -> dict[str, Any] | None:
    """What the holder of a status link reads: when they asked, and the owner's answer once there is one. Nothing
    of what they wrote is sent back, so a link that leaks shows nobody their name or contact."""
    key = _key(token)
    asks, answers = _rows(path, world_id)
    r = next((r for r in asks if r.get("key") and secrets.compare_digest(r["key"], key)), None)
    if r is None:
        return None
    a = answers.get(r["id"])
    out: dict[str, Any] = {"world": world_id, "asked": r.get("at"), "state": _state(a)}
    if a:
        out.update({"answered": a.get("at"), "note": a.get("note", ""), "invite": a.get("invite", "")})
    return out


def answer_request(path: str | Path, world_id: str, request_id: str, note: str, invite: str, by: str) -> dict[str, Any]:
    """Keep the owner's answer to one request, after the request it answers; the last answer is the one read."""
    asks, _ = _rows(path, world_id)
    r = next((r for r in asks if r["id"] == request_id), None)
    if r is None:
        raise KeyError(request_id)
    row = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "world": world_id, "answer": request_id,
           "by": by, "note": note, **({"invite": invite} if invite else {})}
    with Path(path).open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return r
