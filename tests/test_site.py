"""The public face of a hosted world: the page at /, the two feeds, and seat requests."""

import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from embody.ops import AUTHOR
from tests.test_grants import _free_port, owner
from tests.test_ops import engine_with_two_rooms


def _serve(eng, w, tmp_path, site_root=None):
    uvicorn = pytest.importorskip("uvicorn")
    from embody.mcp_server import build_server, http_app
    from embody.site import Site
    port = _free_port()
    eng.public_url = f"http://127.0.0.1:{port}/mcp"
    gm = owner(eng)
    site = Site(eng, w.id, root=site_root, requests=tmp_path / "seat-requests.jsonl")
    srv = build_server(gm, None, eng, http_only=True)
    server = uvicorn.Server(uvicorn.Config(http_app(srv, site=site), host="127.0.0.1", port=port, log_level="error"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    assert server.started
    return gm, server, t, f"http://127.0.0.1:{port}"


def _call(url, body=None, headers=None, method=None, form=False):
    data = None
    h = dict(headers or {})
    if body is not None:
        if form:
            from urllib.parse import urlencode
            data, h["content-type"] = urlencode(body).encode(), "application/x-www-form-urlencoded"
        else:
            data, h["content-type"] = json.dumps(body).encode(), "application/json"
    req = urllib.request.Request(url, data=data, headers=h, method=method or ("POST" if body is not None else "GET"))

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=10) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def test_the_page_is_served_at_the_root_with_byte_ranges_and_nothing_hidden(tmp_path):
    eng, w, i = engine_with_two_rooms()
    root = tmp_path / "site"
    (root / "media").mkdir(parents=True)
    (root / "index.html").write_text("<h1>The Reach</h1>", encoding="utf-8")
    (root / "media" / "film.mp4").write_bytes(bytes(range(256)) * 4)
    (root / ".secret").write_text("no", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("no", encoding="utf-8")
    gm, server, t, base = _serve(eng, w, tmp_path, site_root=root)
    try:
        status, h, body = _call(base + "/")
        assert status == 200 and body == b"<h1>The Reach</h1>" and h["content-type"].startswith("text/html")
        status, h, body = _call(base + "/media/film.mp4", headers={"range": "bytes=10-19"})
        assert status == 206 and body == bytes(range(10, 20)) and h["content-range"] == "bytes 10-19/1024"
        assert h["content-type"] == "video/mp4" and h["accept-ranges"] == "bytes"
        status, h, body = _call(base + "/media/film.mp4", headers={"range": "bytes=-4"})
        assert status == 206 and body == bytes(range(252, 256))
        status, _, _ = _call(base + "/media/film.mp4", headers={"range": "bytes=5000-"})
        assert status == 416
        for path in ("/.secret", "/../outside.txt", "/%2e%2e/outside.txt", "/nothing.html"):
            status, _, _ = _call(base + path)
            assert status == 401, path  # not the site's: the door answers, and it wants a grant
        status, _, body = _call(base + "/robots.txt")
        assert status == 200 and b"Allow: /" in body  # a link preview needs it, or there is no card
        status, _, _ = _call(base + "/mcp", body={})
        assert status == 401  # the door is still the door
    finally:
        server.should_exit = True
        t.join(timeout=5)


def test_the_feeds_answer_only_for_a_public_world_and_name_nobody(tmp_path):
    eng, w, i = engine_with_two_rooms()
    gm, server, t, base = _serve(eng, w, tmp_path)
    try:
        assert _call(base + "/now.json")[0] == 401  # not public: the feeds are nobody's
        assert _call(base + "/chronicle.json")[0] == 401
        w.set_meta({"public_feed": True, "public_timers": ["dawn"], "people_type": "creature",
                    "public_board": [{"label": "The wall", "text": "Nine men.", "have": 9, "want": 20}]})
        gm.schedule(30, "dawn", entity=w.root_id, every=86400)
        w.emit("scene", target=i["Cell"], reach=1, payload={"text": "Water drips somewhere you cannot see."})
        gm.say_as("Prisoner", "my secret plan")
        status, _, body = _call(base + "/chronicle.json")
        d = json.loads(body)
        assert status == 200 and [e["text"] for e in d["entries"]] == ["Water drips somewhere you cannot see."]
        assert d["entries"][0]["day"] == 1 and d["now"]["day"] == 1 and "my secret plan" not in body.decode()
        assert _call(base + "/reach.json")[2] == _call(base + "/now.json")[2]  # the old name, for pages already out
        status, _, body = _call(base + "/now.json")
        r = json.loads(body)
        assert status == 200 and r["clock"]["phases"] == [{"name": "dawn", "at": round(w.t + 30)}]
        assert r["people"] >= 1 and r["board"][0]["have"] == 9 and "awake" in r and "seats_open" in r
        text = body.decode()
        assert "Prisoner" not in text and "Cell" not in text  # counts, never names or places
    finally:
        server.should_exit = True
        t.join(timeout=5)


def test_a_seat_request_is_checked_limited_and_kept_for_the_owner_alone(tmp_path):
    eng, w, i = engine_with_two_rooms()
    w.set_meta({"seat_sides": ["hold", "keth", "any"]})
    gm, server, t, base = _serve(eng, w, tmp_path)
    try:
        ok = {"name": "Wen", "contact": "wen@example.com", "side": "keth", "why": "I want to carry water."}
        assert _call(base + "/seat-request", ok)[0] == 201
        assert _call(base + "/seat-request", {**ok, "side": "dreyer"})[0] == 422  # not one of this world's sides
        assert _call(base + "/seat-request", {**ok, "name": ""})[0] == 422
        assert _call(base + "/seat-request", {**ok, "why": "x" * 401})[0] == 422
        assert _call(base + "/seat-request", {**ok, "website": "http://spam"})[0] == 202  # the hidden field: kept nowhere
        assert _call(base + "/seat-request", method="GET")[0] == 405
        status, h, _ = _call(base + "/seat-request", {**ok, "name": "Kit"}, form=True)
        assert status == 303 and h["location"].startswith("/seat-request/")  # no JavaScript: on to its status page
        assert _call(base + "/seat-request", {**ok, "name": "Ana"})[0] == 201
        assert _call(base + "/seat-request", {**ok, "name": "Too many"})[0] == 429  # three an hour from one address
        eng.requests_path = tmp_path / "seat-requests.jsonl"
        got = gm.requests()
        assert [r["name"] for r in got] == ["Ana", "Kit", "Wen"] and got[-1]["contact"] == "wen@example.com"
        assert all("127.0.0.1" not in json.dumps(r) for r in got)  # the address is never written down
        gm.patch("Prisoner", {"playable": True})
        player = eng.session_for_token(gm.invite("player", entity="Prisoner", label="Sam")["token"])
        from embody.ops import Rejected
        with pytest.raises(Rejected):
            player.requests()  # the owner's alone
    finally:
        server.should_exit = True
        t.join(timeout=5)


def test_a_seat_request_gets_a_private_status_link_the_owner_answers_with_the_seat(tmp_path):
    eng, w, i = engine_with_two_rooms()
    root = tmp_path / "site"
    root.mkdir()
    gm, server, t, base = _serve(eng, w, tmp_path)
    eng.requests_path = tmp_path / "seat-requests.jsonl"
    try:
        about = "I keep bees.\n\n\n\nI talk too   much."
        status, _, body = _call(base + "/seat-request", {"name": "Wen", "contact": "wen@example.com", "about": about})
        link = json.loads(body)["status"]
        assert status == 201 and link == "/seat-request/" + json.loads(body)["key"]
        assert _call(base + "/seat-request", {"name": "Lo", "contact": "lo", "about": "x" * 1501})[0] == 422
        status, h, body = _call(base + link)
        mine = json.loads(body)
        assert status == 200 and mine["state"] == "waiting" and "Wen" not in body.decode()  # nothing they wrote
        assert h["referrer-policy"] == "no-referrer" and h["cache-control"] == "no-store"
        assert _call(base + "/seat-request/" + "A" * 24)[0] == 404
        assert _call(base + "/seat-request/../seat-requests.jsonl")[0] == 404

        row = gm.requests(state="waiting")[0]
        assert row["about"] == "I keep bees.\n\nI talk too much." and row["link"] is True
        assert "key" not in row and link.rsplit("/", 1)[1] not in json.dumps(gm.requests())  # the link is theirs alone
        from embody.ops import Rejected
        with pytest.raises(Rejected):
            gm.answer_request(row["id"])  # an answer says something
        with pytest.raises(Rejected):
            gm.answer_request("req-nothing", note="hi")
        gm.patch("Prisoner", {"playable": True})
        paste = gm.invite("player", entity="Prisoner", label="Wen")["paste"]
        out = gm.answer_request(row["id"], note="You are the Prisoner, who kept bees.", invite=paste)
        assert out["ok"] and out["invited"] and "nothing to send" in out["note"]
        got = json.loads(_call(base + link + ".json")[2])
        assert got["state"] == "ready" and got["invite"] == paste and got["note"].startswith("You are")
        listed = gm.requests()[0]
        assert listed["state"] == "ready" and listed["invited"] and paste not in json.dumps(gm.requests())
        assert gm.requests(state="waiting") == []

        (root / "seat-request.html").write_text("<p>status</p>", encoding="utf-8")
        status, h, body = _call(base + link)
        assert status == 200 and json.loads(body)["state"] == "ready"  # no page folder yet: the JSON itself
    finally:
        server.should_exit = True
        t.join(timeout=5)

    gm2, server2, t2, base2 = _serve(eng, w, tmp_path, site_root=root)
    try:
        status, h, body = _call(base2 + link)
        assert status == 200 and body == b"<p>status</p>" and h["referrer-policy"] == "no-referrer"
        assert json.loads(_call(base2 + link + ".json")[2])["state"] == "ready"  # the page reads its JSON
        assert _call(base2 + "/seat-request.html")[2] == b"<p>status</p>"  # the page itself is a plain file
        gm2.answer_request(row["id"], note="No seats this week.")  # answered again: the last answer stands
        assert json.loads(_call(base2 + link + ".json")[2])["state"] == "closed"
        assert gm2.requests(state="closed")[0]["note"] == "No seats this week."
    finally:
        server2.should_exit = True
        t2.join(timeout=5)


def test_a_published_day_is_on_the_chronicle_feed_once_in_its_last_telling(tmp_path):
    eng, w, i = engine_with_two_rooms()
    gm, server, t, base = _serve(eng, w, tmp_path)
    try:
        w.set_meta({"public_feed": True})
        tok = gm.invite("author", label="Chronicler")["token"]  # over the door, as a hosted owner or author does it
        auth = {"authorization": f"Bearer {tok}"}
        status, _, body = _call(base + "/op/chronicle", {}, headers=auth)
        assert status == 200 and json.loads(body)["day"] == 1
        assert _call(base + "/op/publish_chronicle", {"day": 1, "text": "Day one.", "title": "One"}, headers=auth)[0] == 200
        status, _, body = _call(base + "/op/publish_chronicle", {"day": 1, "text": "Day one, in the host's hand.", "title": "One"},
                                headers=auth)  # the feed keeps 30 s, so one look
        assert status == 200 and json.loads(body)["ok"]
        d = json.loads(_call(base + "/chronicle.json")[2])
        assert d["days"] == [{"day": 1, "title": "One", "text": "Day one, in the host's hand.", "t": d["days"][0]["t"]}]
    finally:
        server.should_exit = True
        t.join(timeout=5)


def test_the_chronicle_feed_tells_only_what_happened_in_the_open():
    # the host of a hosted world, 2026-11-25: the feed showed every scene, a hidden place's and one told to one body too
    from embody.site import Site
    eng, w, i = engine_with_two_rooms()
    w.set_meta({"public_feed": True})
    vault = w.spawn("place", parent=i["Hall"], name="Vault", state={"hidden": True})
    inner = w.spawn("place", parent=vault, name="Inner Vault")
    w.emit("scene", target=i["Cell"], payload={"text": "Rain on the cell's one window."})
    w.emit("scene", target=i["Prisoner"], reach=0, payload={"text": "A memory comes back, whole."})
    w.emit("scene", target=inner, payload={"text": "Deep in the vault a lamp is lit."})
    w.emit("scene", target=i["Hall"], payload={"text": "You dream of the sea.", "dream": True})
    w.emit("scene", target=i["Hall"], payload={"text": "Only the guard sees it.", "seen_by": [i["Guard"]]})
    w.emit("scene", target=i["Hall"], payload={"text": "The hall's torches gutter."})
    w.emit("scene", target=i["Hall"], payload={"text": "A slate says a name aloud.", "public": False})
    site = Site(eng, w.id)
    assert [e["text"] for e in site.chronicle()["entries"]] == ["Rain on the cell's one window.", "The hall's torches gutter."]
    w.set_meta({"public_exclude": [i["Hall"]]})  # the world fences a region off: the hall and what is in it
    assert [e["text"] for e in site.chronicle()["entries"]] == ["Rain on the cell's one window."]
    w.set_meta({"public_exclude": []})
    w.step(60)
    w.patch(vault, {"hidden": False})  # revealed later: what happened in it while hidden stays off the feed
    w.emit("scene", target=inner, payload={"text": "The vault stands open to the hall."})
    assert "Deep in the vault a lamp is lit." not in [e["text"] for e in site.chronicle()["entries"]]
    assert "The vault stands open to the hall." in [e["text"] for e in site.chronicle()["entries"]]


def _days(eng, w, gm, n):
    """n published days, a world day apart, each told at a real minute the test sets."""
    for d in range(1, n + 1):
        if d > 1:
            w.step(86400)
        eng.wall = lambda d=d: 1_800_000_000.0 + d * 3600 + 17
        gm.publish_chronicle(d, f"Day {d} told.\n\n**Bold** and *lean* été.\n\n- one\n- two", title=f"The *{d}th*")


def test_the_rss_feed_is_the_worlds_own_and_its_dates_never_move(tmp_path):
    from embody.site import Site
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    root = tmp_path / "site"
    root.mkdir()
    site = Site(eng, w.id, root=root)
    w.set_meta({"public_feed": True})
    _days(eng, w, gm, 3)
    assert site.rss("pit.test") is None  # no public_rss: the page folder's own file answers, as before
    w.set_meta({"public_rss": {"title": "The Pit: news", "link": "https://pit.test/#news", "item_title": "Day {day}: {title}"}})
    xml = site.rss("ignored.test").decode("ascii")
    assert "<title>The Pit: news</title>" in xml and "<link>https://pit.test/#news</link>" in xml
    assert 'atom:link href="https://pit.test/chronicle.xml"' in xml
    assert xml.index("Day 3: The 3th") < xml.index("Day 2: The 2th") < xml.index("Day 1: The 1th")  # newest first
    assert "<guid isPermaLink=\"true\">https://pit.test/#day-2</guid>" in xml
    assert "&lt;strong&gt;Bold&lt;/strong&gt;" in xml and "&lt;li&gt;two&lt;/li&gt;" in xml
    assert "&#233;t&#233;" in xml and "<language>" not in xml  # ASCII, and no language the world did not name
    first = [line for line in xml.splitlines() if "<pubDate>" in line]
    assert first[2] == "    <pubDate>Fri, 15 Jan 2027 09:00:00 GMT</pubDate>"  # day 1, told at its real minute
    eng.wall = lambda: 1_900_000_000.0
    gm.publish_chronicle(1, "Day 1 told again.", title="One")
    site._cache.clear()
    again = site.rss("pit.test").decode("ascii")
    assert [line for line in again.splitlines() if "<pubDate>" in line] == first  # a new telling never moves the date
    assert "Day 1 told again." in again


def test_a_day_told_before_dates_were_kept_keeps_the_one_its_page_gave_it(tmp_path):
    from embody.site import Site
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    root = tmp_path / "site"
    root.mkdir()
    (root / "chronicle.xml").write_text(
        '<rss><channel><item><guid isPermaLink="true">https://pit.test/#day-1</guid>'
        "<pubDate>Sun, 29 Nov 2026 09:55:00 GMT</pubDate></item></channel></rss>", encoding="utf-8")
    w.set_meta({"public_feed": True, "public_rss": {"link": "https://pit.test/"}})
    w.emit("chronicled", target=w.root_id, reach=0, payload={"day": 1, "title": None, "text": "Old."})  # no wall
    w.step(86400)
    w.emit("chronicled", target=w.root_id, reach=0, payload={"day": 2, "title": None, "text": "Older still, same minute."})
    xml = Site(eng, w.id, root=root).rss("pit.test").decode("ascii")
    dates = [line.strip() for line in xml.splitlines() if "<pubDate>" in line]
    assert dates[1] == "<pubDate>Sun, 29 Nov 2026 09:55:00 GMT</pubDate>"
    assert dates[0] != dates[1] and "<title>2</title>" in xml  # no title: the day's number


def test_the_door_serves_chronicle_xml_built_or_the_folders_file(tmp_path):
    eng, w, i = engine_with_two_rooms()
    root = tmp_path / "site"
    root.mkdir()
    (root / "chronicle.xml").write_text("<rss>on file</rss>", encoding="utf-8")
    gm, server, t, base = _serve(eng, w, tmp_path, site_root=root)
    try:
        status, h, body = _call(base + "/chronicle.xml")
        assert status == 200 and body == b"<rss>on file</rss>" and h["content-type"].startswith("application/xml")
        w.set_meta({"public_feed": True, "public_rss": {"title": "The Pit"}})
        status, h, body = _call(base + "/chronicle.xml")
        assert body == b"<rss>on file</rss>"  # nothing told yet: the file, never an empty feed
        gm.publish_chronicle(1, "It began.", title="One")
        status, h, body = _call(base + "/chronicle.xml")
        assert status == 200 and h["content-type"] == "application/rss+xml; charset=utf-8" and b"It began." in body
        assert h["cache-control"] == "no-store" and b"<link>https://127.0.0.1:" in body
    finally:
        server.should_exit = True
        t.join(timeout=5)
