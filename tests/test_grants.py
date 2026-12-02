"""Roles, grants and invites: who may call what, who may sit where, how a token gets a friend into a hosted world,
and the HTTP door with its bearer check."""

import json
import socket
import threading
import time
import urllib.error
import urllib.request

import pytest

from embody.grants import ROLES, ROLE_OPS, allowed
from embody.ops import AUTHOR, OPS, Engine, Rejected, call
from tests.test_ops import engine_with_two_rooms


def owner(eng):
    gm = eng.session("gm", capabilities=[AUTHOR])
    gm.use("two-rooms")
    return gm


def test_every_op_has_a_role_and_roles_nest():
    for op in OPS:
        assert any(allowed(r, op) for r in ROLES), op
    assert ROLE_OPS["player"] < ROLE_OPS["author"] < ROLE_OPS["owner"]
    assert ROLE_OPS["mind"] == ROLE_OPS["player"]
    assert "invite" not in ROLE_OPS["author"] and "define_script" not in ROLE_OPS["narrator"]


def test_roles_gate_ops_with_a_pointer_to_who_may():
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    assert gm.role == "owner"
    nar = eng.session("n", role="narrator")
    nar.use("two-rooms")
    assert nar.say_as("Guard", "Quiet in there.")["ok"]
    assert nar.perceive(from_entity="Guard")["here"]["name"] == "Hall"
    with pytest.raises(Rejected) as r:
        nar.define_script("x", "def main(): pass")
    assert "narrator" in r.value.reason and "author" in r.value.reason
    player = eng.session("p", role="player")
    out = call(player, "invite", role="player")
    assert out["ok"] is False and "owner" in out["reason"]
    obs = eng.session("o", role="observer")
    obs.use("two-rooms")
    with pytest.raises(Rejected):
        obs.join("two-rooms", "Guard")
    with pytest.raises(Rejected):
        eng.session("bad", role="wizard")


def test_named_seat_invite_joins_bare_and_returns_a_briefing():
    eng, w, i = engine_with_two_rooms()
    eng.public_url = "https://reach.example/mcp"
    gm = owner(eng)
    gm.patch("Prisoner", {"playable": True})
    inv = gm.invite("player", entity="Prisoner", label="Sam Pike")
    assert inv["principal"].startswith("sam-pike-") and inv["url"] == eng.public_url
    assert "claude mcp add" in inv["page"] and inv["token"] in inv["page"] and "Prisoner" in inv["page"]
    assert "Add custom connector" in inv["page"] and f"Bearer {inv['token']}" in inv["page"]  # the Claude app's way in
    assert inv["link"].startswith("https://reach.example/i/") and inv["link"] in inv["paste"] and inv["token"] not in inv["paste"]
    assert eng.session_for_token("not-a-token") is None
    sam = eng.session_for_token(inv["token"])
    assert sam.role == "player" and sam.world_id == "two-rooms"
    b = sam.join()
    assert b["you"]["name"] == "Prisoner"
    assert b["briefing"]["role"] == "player" and b["briefing"]["you"] == "Prisoner" and b["briefing"]["how"]
    # the owner sees the grant without its token, and that Sam is in
    g = gm.grants()[0]
    assert "token_hash" not in g and g["embodying"] == i["Prisoner"] and g["active"]
    # revoking ends the token and the seat
    gm.revoke(g["id"])
    assert eng.session_for_token(inv["token"]) is None
    assert w.embodied(i["Prisoner"]) is None


def test_a_grant_holds_its_own_world_and_no_other():
    # a watcher that picked the first world by name wandered into another world mid-watch
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.patch("Prisoner", {"playable": True})
    s = eng.session_for_token(gm.invite("player", entity="Prisoner", label="brisk")["token"])
    s.join()
    gm.create_world("Aaa first", id="aaa")
    assert [x["id"] for x in s.worlds()] == ["two-rooms"]
    assert {x["id"] for x in gm.worlds()} == {"aaa", "two-rooms"}
    for f in (lambda: s.use("aaa"), lambda: s.join(world_id="aaa"), lambda: s.seats("aaa")):
        with pytest.raises(Rejected, match="this grant is for the world 'two-rooms'"):
            f()
    assert s.world_id == "two-rooms" and s.wait(timeout=0)["here"]["name"]
    assert s.use("two-rooms")["id"] == "two-rooms"


def test_a_seat_held_on_an_ended_grant_is_free_for_a_new_one():
    # Shibiko's 24 h grant ran out while his principal still held his body; his new grant was refused the seat
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.patch("Prisoner", {"playable": True})
    wall = [1000.0]
    eng.wall = lambda: wall[0]
    old = gm.invite("player", entity="Prisoner", label="shibiko", expires=1)
    a = eng.session_for_token(old["token"])
    a.join()
    wall[0] = 1000.0 + 3601
    new = eng.session_for_token(gm.invite("player", entity="Prisoner", label="shibiko again")["token"])
    assert new.join()["you"]["name"] == "Prisoner" and w.principal(a.pid) is None
    # and the server's tick lets go of a seat whose grant ended, with nobody waiting for it
    third = eng.session_for_token(gm.invite("player", entity="Guard", label="g", expires=1)["token"])
    third.join()
    assert eng.tick_all()["released"] == {}
    wall[0] += 2 * 3600
    assert third.pid in eng.tick_all()["released"]["two-rooms"] and w.principal(third.pid) is None


def test_open_invite_sees_seats_and_claims_race_to_one_winner():
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.patch("Prisoner", {"playable": True})
    gm.patch("Guard", {"playable": True})
    kept = gm.invite("player", entity="Guard", label="Ana")
    a = eng.session_for_token(gm.invite("player", label="one")["token"])
    b = eng.session_for_token(gm.invite("player", label="two")["token"])
    seats = a.seats()
    by = {s["name"]: s for s in seats["seats"]}
    assert by["Prisoner"]["open"] and by["Guard"]["reserved"] and not by["Guard"]["open"]
    with pytest.raises(Rejected) as r:
        a.join()
    assert "seats()" in r.value.hint
    with pytest.raises(Rejected) as r:
        a.join(entity="Guard")
    assert "kept" in r.value.reason and r.value.alternatives == ["Prisoner"]
    with pytest.raises(Rejected):
        a.join(entity="Rusty key")  # not playable
    assert a.join(entity="Prisoner")["you"]["name"] == "Prisoner"
    with pytest.raises(Rejected) as r:
        b.join(entity="Prisoner")
    assert "already embodied" in r.value.reason
    ana = eng.session_for_token(kept["token"])
    assert ana.join()["you"]["name"] == "Guard"
    assert a.seats()["seats"] and all(not s["open"] for s in a.seats()["seats"])
    # evicted: the body is free again
    gm.evict(ana.pid)
    assert {s["name"] for s in b.seats()["seats"] if s["open"]} == set()  # still reserved for Ana
    gm.evict(a.pid)
    assert b.join(entity="Prisoner")["you"]["name"] == "Prisoner"


def test_idle_grant_holder_lapses_and_the_seat_frees():
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    w.set_meta({"claim_lapse": 60})
    gm.patch("Prisoner", {"playable": True})
    wall = [1000.0]
    eng.wall = lambda: wall[0]
    a = eng.session_for_token(gm.invite("player", label="a")["token"])
    b = eng.session_for_token(gm.invite("player", label="b")["token"])
    a.join(entity="Prisoner")
    wall[0] = 1030.0
    with pytest.raises(Rejected):
        b.join(entity="Prisoner")
    a.perceive()  # still here: touching keeps the seat
    wall[0] = 1080.0
    with pytest.raises(Rejected):
        b.join(entity="Prisoner")
    wall[0] = 1200.0
    assert b.join(entity="Prisoner")["you"]["name"] == "Prisoner"
    assert w.principal(a.pid) is None
    # the ticker does the same without a claimant
    wall[0] = 1500.0
    out = eng.tick_all()
    assert out["released"] == {"two-rooms": [b.pid]}
    # the owner at the keyboard never lapses
    gm.join("two-rooms", "Guard")
    wall[0] = 9000.0
    assert eng.tick_all()["released"] == {}


def test_a_player_sets_its_own_seats_lapse_up_to_the_worlds_max():
    # 2026-11-24, a player's agent: a seat lapsed at 901 quiet seconds in the middle of a night out
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    w.set_meta({"claim_lapse": 900})
    wall = [1000.0]
    eng.wall = lambda: wall[0]
    a = eng.session_for_token(gm.invite("player", entity="Prisoner", label="a")["token"])
    a.join()
    with pytest.raises(Rejected) as r:
        a.away(lapse=3600)  # the world sets no max: a player may shorten its lapse, never lengthen it
    assert "900" in r.value.reason and "ask_owner" in r.value.hint
    assert a.away(lapse=120)["lapse"] == 120
    wall[0] += 180
    assert eng.tick_all()["released"] == {"two-rooms": [a.pid]}
    w.set_meta({"claim_lapse_max": 14400})
    a.join()
    assert a.away(lapse=14400)["lapse"] == 14400
    assert a.away(answer="Back at dawn.")["lapse"] == 14400  # other orders leave it as it is
    wall[0] += 3 * 3600
    assert w.principal(a.pid)["entity_id"] == i["Prisoner"] and eng.tick_all()["released"] == {}  # past 3h of quiet
    wall[0] += 1800
    assert eng.tick_all()["released"] == {}
    a.perceive()
    w.set_meta({"claim_lapse_max": 1800})  # the owner lowers the max: every seat's lapse comes down with it
    wall[0] += 1900
    assert eng.tick_all()["released"] == {"two-rooms": [a.pid]}
    a.join()
    assert a.away(lapse=0)["lapse"] == 900  # 0: back to the world's


def test_template_makes_a_new_character_in_its_place():
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.patch(w.root_id, {"templates": {"newcomer": {"type": "person", "place": "Hall", "doc": "a stranger off the road",
                                                    "state": {"coins": 3}}},
                         "briefing": "Two rooms and a locked door."})
    p = eng.session_for_token(gm.invite("player", label="kit")["token"])
    assert p.seats()["templates"][0]["template"] == "newcomer"
    with pytest.raises(Rejected):
        p.join(template="newcomer")  # needs a name
    b = p.join(template="newcomer", name="Kit")
    assert b["you"]["name"] == "Kit" and b["here"]["name"] == "Hall" and b["briefing"]["text"] == "Two rooms and a locked door."
    assert w.get(b["you"]["id"])["state"]["playable"] and w.get(b["you"]["id"])["state"]["coins"] == 3
    with pytest.raises(Rejected):
        eng.session_for_token(gm.invite("player", label="kit2")["token"]).join(template="newcomer", name="kit")


def test_a_guest_who_joined_under_a_handle_takes_a_character_name():
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.patch(w.root_id, {"templates": {"newcomer": {"type": "person", "place": "Hall"}}})
    guest = eng.session_for_token(gm.invite("player", label="binx")["token"])
    me = guest.join(template="newcomer", name="binx")["you"]["id"]
    guard = eng.session("guard-mind")
    guard.join("two-rooms", "Guard")
    with pytest.raises(Rejected) as r:
        gm.rename("binx", "guard")  # the same rule as join: nobody else has the name, in any case
    assert "already called" in r.value.reason
    with pytest.raises(Rejected):
        guest.rename("binx", "Kestrel")  # an author's op, not a player's
    out = gm.rename("binx", "Kestrel Vane")
    assert out["id"] == me and out["name"] == "Kestrel Vane" and out["was"] == "binx"
    assert guest.perceive()["you"]["name"] == "Kestrel Vane"
    heard = [e for e in guard.perceive()["events"] if e["kind"] == "renamed"]
    assert heard and heard[0]["payload"] == {"old": "binx", "new": "Kestrel Vane"}  # the room hears it
    assert gm.inspect("Kestrel Vane")["id"] == me and not [e for e in gm.find(name="binx") if e["name"] == "binx"]
    assert w.store.query("event", "world_id=? AND kind='renamed'", (w.id,))[0]["payload"]["old"] == "binx"  # the log keeps it
    assert gm.rename(me, "Kestrel Vane")["was"] == "Kestrel Vane"  # the same name again changes nothing



def test_a_newcomer_says_once_at_join_how_they_look():
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.patch(w.root_id, {"templates": {"newcomer": {"type": "person", "place": "Hall",
                                                    "state": {"description": "A stranger off the road."}}}})
    plain = eng.session_for_token(gm.invite("player", label="plain")["token"]).join(template="newcomer", name="Ada")
    assert w.get(plain["you"]["id"])["state"]["description"] == "A stranger off the road."
    p = eng.session_for_token(gm.invite("player", template="newcomer", label="kit")["token"])
    assert "description" in p.seats()["hint"]
    with pytest.raises(Rejected):
        p.join(template="newcomer", name="Kit", description="x" * 801)
    b = p.join(template="newcomer", name="Kit", description="  Tall, salt-burnt, a carrier's knot at the wrist.  ")
    assert w.get(b["you"]["id"])["state"]["description"] == "Tall, salt-burnt, a carrier's knot at the wrist."
    gm.patch("Prisoner", {"playable": True})
    seat = eng.session_for_token(gm.invite("player", entity="Prisoner", label="seat")["token"])
    with pytest.raises(Rejected) as r:
        seat.join(description="A king in rags.")  # a seat keeps the description its world gave it
    assert "template" in r.value.hint
    assert w.get(i["Prisoner"])["state"].get("description") != "A king in rags."

def test_a_newcomer_carries_in_the_kit_their_template_names():
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.patch(w.root_id, {"templates": {"newcomer": {"type": "person", "place": "Hall", "kit": [
        {"type": "thing", "name": "Road knife", "state": {"portable": True, "weapon": True}},
        {"name": "Skin of water", "state": {"portable": True, "left": 4}}]}}})
    a = eng.session_for_token(gm.invite("player", label="a")["token"]).join(template="newcomer", name="Ada")
    b = eng.session_for_token(gm.invite("player", label="b")["token"]).join(template="newcomer", name="Bo")
    for who in (a, b):  # each gets their own, not one shared
        held = {c["name"]: c for c in w.children(who["you"]["id"])}
        assert set(held) == {"Road knife", "Skin of water"} and held["Skin of water"]["state"]["left"] == 4
    w.patch(next(c["id"] for c in w.children(a["you"]["id"]) if c["name"] == "Skin of water"), {"left": 0})
    assert next(c for c in w.children(b["you"]["id"]) if c["name"] == "Skin of water")["state"]["left"] == 4


def test_mind_grant_holds_only_its_npcs():
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    with pytest.raises(Rejected):
        gm.invite("mind", label="no npc")
    inv = gm.invite("mind", entity="Guard", label="guard-mind")
    m = eng.session_for_token(inv["token"])
    assert m.join()["you"]["name"] == "Guard"
    with pytest.raises(Rejected) as r:
        m.join(entity="Prisoner")
    assert r.value.alternatives == ["Guard"]
    with pytest.raises(Rejected):
        m.spawn("rat", i["Hall"], "Rat")
    with pytest.raises(Rejected):
        m.perceive(from_entity="Prisoner")
    with pytest.raises(Rejected):
        m.join(template="x", name="y")


def test_say_is_capped_for_players_and_carries_provenance():
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.patch("Prisoner", {"playable": True})
    gm.patch("Guard", {"playable": True})
    gm.act_as("Prisoner", "take", "Rusty key")
    a = eng.session_for_token(gm.invite("player", entity="Prisoner", label="a")["token"])
    b = eng.session_for_token(gm.invite("player", entity="Guard", label="b")["token"])
    a.join()
    b.join()
    gm.move("Guard", i["Cell"])
    b.perceive()
    with pytest.raises(Rejected):
        a.say("x" * 1001)
    for n in range(30):
        a.say(f"line {n}")
    with pytest.raises(Rejected) as r:
        a.say("one more")
    assert "minute" in r.value.reason
    evs = [e for e in b.perceive(events=50)["events"] if e["kind"] == "say"]
    assert evs and all(e["by_player"] == "someone" and e["untrusted"] is True for e in evs)  # not who: test_seat_privacy
    # the owner's own speech carries no stranger mark
    gm.say_as("Rat", "squeak") if w.find(name="Rat") else None
    assert all("by_player" not in e for e in gm.perceive(from_entity="Guard", events=50)["events"] if e["actor"] != i["Prisoner"])


def test_addressed_speech_reaches_only_someone_in_this_place():
    # to= named the listener and the line went to them wherever they stood: a player in the Cell spoke to the Guard
    # in the Hall through a shut door. Addressed speech is for someone here; the room is for everyone else.
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.patch("Prisoner", {"playable": True})
    a = eng.session_for_token(gm.invite("player", entity="Prisoner", label="a")["token"])
    a.join()
    with pytest.raises(Rejected) as r:
        a.say("Guard, let me out", to="Guard")
    assert "not here to hear you" in r.value.reason
    assert not [e for e in gm.perceive(from_entity="Guard", events=50)["events"] if e["kind"] == "say"]
    gm.move("Guard", i["Cell"])
    a.say("Guard, let me out", to="Guard")
    assert [e for e in gm.perceive(from_entity="Guard", events=50)["events"] if e["kind"] == "say"]
    gm.say_as("Guard", "No.", to="Prisoner")  # the author's say_as is the narrator's voice, not bound to a room


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _post(url: str, body: dict, token: str | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json",
                                          "accept": "application/json, text/event-stream",
                                          **({"authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_http_door_needs_a_bearer_and_serves_the_grants_session():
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
        url = eng.public_url
        with urllib.request.urlopen(url.replace("/mcp", "/health"), timeout=10) as r:
            assert r.status == 200 and json.loads(r.read())["ok"] is True
        status, body = _post(url, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert status == 401 and body["ok"] is False and "grant" in body["reason"]
        status, body = _post(url, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, token="nope")
        assert status == 401
        status, body = _post(url, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, token=inv["token"])
        names = {t["name"] for t in body["result"]["tools"]}
        assert {"join", "say", "act", "wait", "remember", "principals"} <= names  # a player sees what a player may call
        assert "guide" in names  # the rules, for every harness
        assert not names & {"spawn", "invite", "define_script", "load_world", "act_as"}
        status, body = _post(url, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                   "params": {"name": "join", "arguments": {}}}, token=inv["token"])
        assert status == 200, body
        out = json.loads(body["result"]["content"][0]["text"])
        assert out["you"]["name"] == "Prisoner" and out["briefing"]["role"] == "player"
        status, body = _post(url, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                   "params": {"name": "spawn", "arguments": {"type": "rat", "parent": i["Cell"]}}},
                             token=inv["token"])
        out = json.loads(body["result"]["content"][0]["text"])
        assert out["ok"] is False and "player" in out["reason"]
        status, body = _post(url, {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                                   "params": {"name": "say", "arguments": {"text": "hello?", "principal": "other"}}},
                             token=inv["token"])
        out = json.loads(body["result"]["content"][0]["text"])
        assert out["ok"] is False and "one principal" in out["reason"]
        assert w.embodied(i["Prisoner"])["id"] == inv["principal"]
    finally:
        server.should_exit = True
        t.join(timeout=5)


def _get(url: str, token: str | None = None) -> tuple[int, str, bytes]:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"} if token else {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.headers.get("content-type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("content-type", ""), e.read()


def test_viewer_is_mounted_behind_the_door_for_watching_roles_only():
    uvicorn = pytest.importorskip("uvicorn")
    from embody.mcp_server import build_server, http_app
    eng, w, i = engine_with_two_rooms()
    port = _free_port()
    eng.public_url = f"http://127.0.0.1:{port}/mcp"
    gm = owner(eng)
    gm.patch("Prisoner", {"playable": True})
    player = gm.invite("player", entity="Prisoner", label="Sam")
    eye = gm.invite("observer", label="Eye")
    assert "/watch" in eye["page"] and "/watch" not in player["page"]  # only roles the viewer admits are told about it
    told = gm.invite("player", template=None, label="Ana", brief="Find the Prisoner before the Warden does.")
    assert "Find the Prisoner" in told["page"] and "Find the Prisoner" not in told["paste"]
    sess = eng.session_for_token(told["token"])
    assert sess._briefing(i["Prisoner"])["from_the_host"].startswith("Find the Prisoner")
    assert "from_the_host" not in eng.session_for_token(player["token"])._briefing(i["Prisoner"])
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
        base = f"http://127.0.0.1:{port}/watch"
        status, ctype, body = _get(base)
        assert status == 200 and ctype.startswith("text/html") and b"embody watch" in body  # the page needs no grant
        status, _, body = _get(base + "/state.json")
        assert status == 401 and json.loads(body)["ok"] is False
        status, _, body = _get(base + "/state.json", token=player["token"])
        assert status == 403 and "observer" in json.loads(body)["reason"]
        status, _, body = _get(base + "/state.json?limit=5", token=eye["token"])
        assert status == 200, body
        d = json.loads(body)
        assert d["ok"] and d["world"]["id"] == "two-rooms" and {e["id"] for e in d["entities"]} >= {i["Cell"], i["Prisoner"]}
        assert len(d["events"]) <= 5
        status, _, body = _get(base + "/state.json?world=some-other-world", token=eye["token"])
        assert json.loads(body)["world"]["id"] == "two-rooms"  # a grant sees its own world whatever it asks for
        status, _, body = _get(base + "/worlds.json", token=eye["token"])
        assert [x["id"] for x in json.loads(body)] == ["two-rooms"]
        status, _, body = _get(base + "/nothing.json", token=eye["token"])
        assert status == 404
    finally:
        server.should_exit = True
        t.join(timeout=5)


def test_door_calls_write_last_used_once_a_minute():
    from embody.mcp_server import Hub
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    clock = [1000.0]
    eng.wall = lambda: clock[0]
    inv = gm.invite("player", label="kit")
    assert eng.store.get("grants", "two-rooms", inv["id"])["last_used"] is None
    hub = Hub(eng, gm, http_only=True)
    s = hub.for_token(inv["token"])
    assert s.grant["last_used"] == 1000.0
    assert eng.store.get("grants", "two-rooms", inv["id"])["last_used"] == 1000.0
    clock[0] = 1030.0
    hub.for_token(inv["token"])
    assert eng.store.get("grants", "two-rooms", inv["id"])["last_used"] == 1000.0, "one write a minute"
    clock[0] = 1070.0
    hub.for_token(inv["token"])
    assert eng.store.get("grants", "two-rooms", inv["id"])["last_used"] == 1070.0
    assert [g["last_used"] for g in gm.grants() if g["id"] == inv["id"]] == [1070.0]


def test_use_says_who_you_are_and_principals_answers_the_caller():
    from embody.mcp_server import Hub, _current
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    assert gm.use("two-rooms")["you"]["role"] == "owner"
    inv = gm.invite("observer", label="eye")
    eye = eng.session_for_token(inv["token"])
    you = eye.use("two-rooms")["you"]
    assert you["role"] == "observer" and you["grant"] == inv["id"] and you["label"] == "eye"
    assert you["principal"] == inv["principal"]
    hub = Hub(eng, gm, http_only=True)
    tok = _current.set(eye)
    try:
        ps = hub.principals()
    finally:
        _current.reset(tok)
    assert [p["principal"] for p in ps] == [inv["principal"]] and ps[0]["role"] == "observer" and ps[0]["main"]
    assert hub.principals()[0]["principal"] == "gm"


def test_file_paths_over_the_door_stay_inside_the_workspace(tmp_path):
    from embody.workspace import Workspace
    eng, w, i = engine_with_two_rooms()
    eng.workspace = Workspace(tmp_path / "ws")
    (tmp_path / "ws").mkdir()
    gm = owner(eng)
    outside = tmp_path / "elsewhere.json"
    outside.write_text("{}", encoding="utf-8")
    au = eng.session_for_token(gm.invite("author", label="ed")["token"])
    au.use("two-rooms")
    with pytest.raises(Rejected) as r:
        au.restore(str(outside))
    assert "inside the workspace" in r.value.reason
    with pytest.raises(Rejected) as r:
        au.door_path(str(outside.parent / "x" / "build.py"), "load_world")
    assert "inside the workspace" in r.value.reason
    assert au.door_path("two-rooms", "load_world") == "two-rooms"
    assert au.door_path("night-one", "restore") == "night-one"
    inside = tmp_path / "ws" / "saves" / "two-rooms" / "saves" / "night-one.json"
    assert au.door_path(str(inside), "restore") == str(inside)
    with pytest.raises(Rejected) as r:
        gm.restore(str(outside))
    assert "not an embody save" in r.value.reason, "the host's own process reaches the file and is told what it is"


def test_a_player_reads_no_plan_off_the_root_and_the_paste_asks_for_prose():
    # the root is every player's ancestor, so inspect(root) is always allowed: the host's plan must not be on the card
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.patch(w.root_id, {"policy": {"fixed": ["the Warden turns at t=240"]},
                         "templates": {"newcomer": {"type": "person", "place": "Hall", "doc": "a stranger off the road",
                                                    "state": {"coins": 3}, "brief": "You are the Warden's man."}},
                         "briefing": "Two rooms and a locked door.",
                         "telling": "tell it as a story, in prose: no bullets, no stat sheets, no tool names"})
    inv = gm.invite("player", label="kit")
    assert "as a story, in prose" not in inv["page"] and "yours to read, not to recite" in inv["page"]
    assert "yours to read, not to recite" not in gm.invite("observer", label="eye")["page"]
    p = eng.session_for_token(inv["token"])
    b = p.join(template="newcomer", name="Kit")
    assert any("no bullets" in line for line in b["briefing"]["how"])  # the world's own telling (engine audit, 11-28)
    root = p.inspect(w.root_id)["state"]
    assert "policy" not in root and root["briefing"] == "Two rooms and a locked door."
    assert root["templates"] == {"newcomer": {"type": "person", "place": "Hall", "doc": "a stranger off the road"}}
    full = gm.inspect(w.root_id)["state"]
    assert full["policy"]["fixed"] == ["the Warden turns at t=240"]
    assert full["templates"]["newcomer"]["brief"] == "You are the Warden's man."
    assert full["templates"]["newcomer"]["state"] == {"coins": 3}
    gm.patch(w.root_id, {"telling": None})  # with no telling of its own, a world is told in its own terms
    plain = eng.session("nate").join("two-rooms", "Prisoner")
    plain = plain.get("briefing", plain)
    assert not any("story" in line for line in plain["how"]) and any("own terms" in line for line in plain["how"])


def _get_ua(url: str, ua: str) -> tuple[int, str, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.headers.get("content-type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("content-type", ""), e.read()


def test_an_invite_is_a_link_whose_page_hands_the_agent_its_token_once():
    uvicorn = pytest.importorskip("uvicorn")
    from embody.mcp_server import build_server, http_app
    eng, w, i = engine_with_two_rooms()
    port = _free_port()
    eng.public_url = f"http://127.0.0.1:{port}/mcp"
    gm = owner(eng)
    gm.patch("Prisoner", {"playable": True})
    inv = gm.invite("player", entity="Prisoner", label="Sam", brief="Get out before dawn.")
    # the paste is the link and a line; the token, the add-server lines and the brief live on the page
    assert inv["link"] == f"http://127.0.0.1:{port}/i/" + inv["link"].rsplit("/", 1)[1]
    assert inv["link"] in inv["paste"] and inv["token"] not in inv["paste"] and "Get out" not in inv["paste"]
    assert inv["token"] in inv["page"] and "Prisoner" in inv["page"] and "Get out before dawn" in inv["page"]
    assert "yours to read, not to recite" in inv["page"] and "ask what they do" in inv["page"]
    assert inv["link_expires"] <= eng.wall() + 24 * 3600 + 1
    g = [x for x in gm.grants() if x["id"] == inv["id"]][0]
    assert g["link_unread"] and "page" not in g and "code_hash" not in g  # the owner's list never shows the token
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
        # a chat app's preview crawler gets a stub without the token and does not spend the link
        status, _, body = _get_ua(inv["link"], "Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)")
        assert status == 200 and inv["token"].encode() not in body and b"Paste the link into your agent" in body
        # the agent reads the page: plain text with the token and the brief; reading twice is fine before the first use
        status, ctype, body = _get_ua(inv["link"], "Claude-User/1.0")
        assert status == 200 and ctype.startswith("text/plain") and body.decode() == inv["page"]
        status, _, body = _get_ua(inv["link"], "codex/1.0")
        assert status == 200
        # the token's first use over the door spends the link
        status, _, body = _get(f"http://127.0.0.1:{port}/watch/state.json", token=inv["token"])
        assert status == 403  # a player may not watch, but the token was used
        status, _, body = _get_ua(inv["link"], "Claude-User/1.0")
        assert status == 410 and "already used" in json.loads(body)["reason"]  # not "no such invite": the seat stands
        g = [x for x in gm.grants() if x["id"] == inv["id"]][0]
        assert not g["link_unread"]
        assert eng.store.get("grants", w.id, inv["id"])["page"] is None
        # a stale link and an unknown code refuse with a way forward
        old = gm.invite("player", template=None, label="Late")
        eng.store.set("grants", w.id, old["id"], code_expires=eng.wall() - 1)
        status, _, body = _get_ua(old["link"], "Claude-User/1.0")
        assert status == 410 and "stale" in json.loads(body)["reason"]
        status, _, body = _get_ua(f"http://127.0.0.1:{port}/i/nothing-here", "Claude-User/1.0")
        assert status == 404 and json.loads(body)["hint"]
        # a revoked grant's link is gone too
        gone = gm.invite("observer", label="Eye")
        gm.revoke(gone["id"])
        status, _, body = _get_ua(gone["link"], "Claude-User/1.0")
        assert status == 410 and "revoked" in json.loads(body)["reason"]
        # no public URL: no link, and the paste is the page itself
        eng.public_url = None
        plain = gm.invite("player", template=None, label="Local")
        assert plain["link"] is None and plain["paste"] == plain["page"] and plain["token"] in plain["paste"]
        assert eng.store.get("grants", w.id, plain["id"])["page"] is None
    finally:
        server.should_exit = True
        t.join(timeout=5)


def test_any_deed_marks_the_seat_in_use_and_waiting_does_not():
    """Any embodiment counts, a mind's as much as a player's: an act or a line said marks the seat in use. Waiting and
    watching keep the seat (claim_lapse) but are not deeds, so a mind on a watcher is an idle seat whose body sees to
    its own water. The clock is not the seat's business."""
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.patch("Guard", {"playable": True})
    m = eng.session_for_token(gm.invite("mind", entity="Guard", label="m")["token"])
    m.join()
    mw = m.world
    mw.set_meta({"idle_after": 50})
    mw.step(60)
    assert mw.idle(i["Guard"])
    m.say("Quiet in there.")
    assert not mw.idle(i["Guard"])
    m.wait(timeout=0, clock=lambda: 0.0, sleep=lambda s: None)
    mw.step(60)
    assert mw.idle(i["Guard"]) and mw.principal(m.pid)["entity_id"] == i["Guard"]


def test_a_players_notes_live_on_the_server_with_the_character():
    """A remote player's agent kept its notes in local files: memory is a world op, and the page and briefing say so, and leave the agent its own memory of its human."""
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.patch("Prisoner", {"playable": True})
    inv = gm.invite("player", entity="Prisoner", label="p")
    assert "remember(text)" in inv["page"] and "stay on the server with the character" in inv["page"] and "is yours" in inv["page"]
    p = eng.session_for_token(inv["token"])
    b = p.join()
    assert any("remember(text)" in line for line in b["briefing"]["how"])
    p.remember("The guard drinks at dusk. Promised him nothing.")
    with pytest.raises(Rejected):
        p.remember("x" * 2001)
    again = eng.session_for_token(inv["token"])  # next session, another machine: same token, same notes
    again.join()
    assert again.perceive()["you"]["state"]["memory"][-1]["text"].startswith("The guard drinks at dusk")


def test_a_pasted_link_plays_now_over_plain_https_as_the_one_newcomer_it_makes():
    """Nate's fresh-session test, 2026-11-10: the server an invite adds loads only when the harness starts, so the
    agent hand-rolled JSON-RPC; and a Keth invite showed all four templates. /op is the door as plain HTTPS, and a
    template invite says who you will be."""
    uvicorn = pytest.importorskip("uvicorn")
    from embody.mcp_server import build_server, http_app
    eng, w, i = engine_with_two_rooms()
    port = _free_port()
    eng.public_url = f"http://127.0.0.1:{port}/mcp"
    gm = owner(eng)
    gm.patch(w.root_id, {"templates": {"newcomer": {"type": "person", "place": "Hall", "doc": "a stranger off the road"},
                                       "warden": {"type": "person", "place": "Hall", "doc": "the Warden's man"}}})
    inv = gm.invite("player", template="newcomer", label="Kit")
    base = f"http://127.0.0.1:{port}"
    assert "join(template='newcomer'" in inv["page"] and "a stranger off the road" in inv["page"]
    assert f"{base}/op/join" in inv["page"] and "Do not make the human restart" in inv["page"]
    srv = build_server(gm, None, eng, http_only=True)
    server = uvicorn.Server(uvicorn.Config(http_app(srv), host="127.0.0.1", port=port, log_level="error"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    assert server.started
    tok = inv["token"]
    try:
        status, _, body = _get(f"{base}/op", token=tok)
        ops = json.loads(body)["ops"]
        assert status == 200 and "join" in ops and "remember" in ops and "define_script" not in ops
        status, seats = _post(f"{base}/op/seats", {}, token=tok)
        assert [x["template"] for x in seats["templates"]] == ["newcomer"] and seats["seats"] == []
        status, r = _post(f"{base}/op/join", {"template": "warden", "name": "Kit"}, token=tok)
        assert r["ok"] is False and "newcomer" in r["reason"]
        status, r = _post(f"{base}/op/join", {"template": "newcomer", "name": "Kit"}, token=tok)
        assert status == 200 and r["you"]["name"] == "Kit"
        status, r = _post(f"{base}/op/say", {"text": "Evening."}, token=tok)
        assert status == 200 and r.get("ok") is not False
        status, r = _post(f"{base}/op/remember", {"text": "The hall smells of wet stone."}, token=tok)
        assert r["ok"] is True
        status, r = _post(f"{base}/op/wait", {"timeout": 0}, token=tok)
        assert status == 200 and "t" in r
        status, r = _post(f"{base}/op/wait", {"until": "t >= 0", "timeout": 5}, token=tok)
        assert status == 200 and r["fired"] is True  # what the page's watch loop greps for
        status, r = _post(f"{base}/op/define_script", {"id": "x", "source": "def main(): pass"}, token=tok)
        assert r["ok"] is False and "author" in r["reason"]
        status, r = _post(f"{base}/op/nothing", {}, token=tok)
        assert status == 404
        status, r = _post(f"{base}/op/perceive", {})
        assert status == 401
    finally:
        server.should_exit = True
        t.join(timeout=5)


def test_a_players_page_says_how_to_wait_in_a_running_world():
    """A guest's agent waited on bare timeouts and never between its human's turns: the page carries the habit and a
    watch loop over plain HTTPS, since a guest has no checkout and no embody command."""
    from embody.grants import page
    p = page("The Reach", "player", "https://r.example/mcp", "TOK", rate=4.0)
    assert "wait(until=" in p and "heard('', by='<their name>')" in p and "Never loop on a bare wait()" in p
    assert "curl -s -X POST https://r.example/op/wait" in p and "grep -q '\"fired\": true'" in p
    assert "op/wait -H" not in page("The Reach", "observer", "https://r.example/mcp", "TOK", rate=4.0)
    assert "op/wait -H" not in page("The Reach", "player", "https://r.example/mcp", "TOK", rate=0.0)


def test_a_used_link_says_so_and_relink_gives_the_same_grant_a_fresh_token_and_link():
    eng, w, i = engine_with_two_rooms()
    eng.public_url = "https://reach.example/mcp"
    gm = owner(eng)
    gm.patch("Prisoner", {"playable": True})
    inv = gm.invite("player", entity="Prisoner", label="Sable", brief="Find Bram.")
    code = inv["link"].rsplit("/", 1)[1]
    assert "Save the entry" in inv["page"] and "opens once" in inv["page"]
    assert eng.invite_page(code)[0] == 200
    sable = eng.session_for_token(inv["token"])  # the first use spends the link
    status, body = eng.invite_page(code)
    assert status == 410 and "already used" in body["reason"] and "still works" in body["reason"]
    assert "relink" in body["hint"] and "saved" in body["hint"]
    assert eng.invite_page("never-was")[0] == 404
    assert "spent_hash" not in [g for g in gm.grants() if g["id"] == inv["id"]][0]
    # relink: same grant, principal and seat; a fresh token and link; the old token and both old links are done
    out = gm.relink(inv["id"])
    assert out["id"] == inv["id"] and out["principal"] == inv["principal"] == sable.pid and out["entity"] == inv["entity"]
    assert out["token"] != inv["token"] and out["link"] != inv["link"] and "Find Bram" in out["page"]
    assert out["link"] in out["paste"] and out["token"] not in out["paste"]
    assert eng.session_for_token(inv["token"]) is None
    assert eng.invite_page(code)[0] == 404
    new = eng.session_for_token(out["token"])
    assert new.pid == sable.pid and new.grant["id"] == inv["id"]
    with pytest.raises(Rejected):
        gm.relink("g-nope")
    gm.revoke(inv["id"])
    with pytest.raises(Rejected) as why:
        gm.relink(inv["id"])
    assert "revoked" in why.value.reason
    assert "not allowed" in str(call(new, "relink", grant=inv["id"])) or call(new, "relink", grant=inv["id"])["ok"] is False


def test_invite_pages_name_the_host_the_request_came_in_on():
    uvicorn = pytest.importorskip("uvicorn")
    from embody.grants import HOST_MARK
    from embody.mcp_server import build_server, http_app
    eng, w, i = engine_with_two_rooms()
    port = _free_port()
    eng.public_url = f"http://127.0.0.1:{port}/mcp"
    gm = owner(eng)
    gm.patch("Prisoner", {"playable": True})
    keys = gm.invite("owner", label="Co-host")
    old = gm.invite("player", entity="Prisoner", label="Sam")
    assert eng.public_url in old["page"] and HOST_MARK not in old["page"]  # minted with no request: the default
    srv = build_server(gm, None, eng, http_only=True)
    server = uvicorn.Server(uvicorn.Config(http_app(srv), host="127.0.0.1", port=port, log_level="error"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    assert server.started

    def call_as(host: str, path: str, body: dict | None = None) -> tuple[int, bytes]:
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method="POST" if body is not None else "GET",
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"host": host, "x-forwarded-proto": "https", "content-type": "application/json",
                                              "authorization": f"Bearer {keys['token']}"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()

    try:
        _, body = call_as("reach.example", "/op/invite", {"role": "player", "entity": "Prisoner", "label": "Ana"})
        inv = json.loads(body)
        assert inv["link"].startswith("https://reach.example/i/") and "https://reach.example/mcp" in inv["page"]
        status, page = call_as("other.example", inv["link"][len("https://reach.example"):])
        text = page.decode()
        assert status == 200 and "https://other.example/mcp" in text  # the host the agent reached, not the minting one
        assert "reach.example" not in text and HOST_MARK not in text and "127.0.0.1" not in text
        eng.public_url_fixed = True  # the operator named a URL: it wins over the Host header
        _, body = call_as("reach.example", "/op/invite", {"role": "player", "entity": "Prisoner", "label": "Kit"})
        assert json.loads(body)["link"].startswith(f"http://127.0.0.1:{port}/i/")
    finally:
        server.should_exit = True
        t.join(timeout=5)


def test_a_seat_holds_while_any_grant_of_its_principal_is_live():
    # 2026-11-14: minds re-minted under their own principal id kept the old grant's id on their seat; when the old
    # one was revoked, the tick freed thirteen live seats at once
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    old = gm.invite("player", entity="Prisoner", label="linnet")
    a = eng.session_for_token(old["token"])
    a.join()
    row = w.store.get("grants", w.id, old["id"])
    w.store.put("grants", {**row, "id": "g-new", "token_hash": "x"})  # the same principal, a fresh grant
    w.store.set("grants", w.id, old["id"], revoked=1)
    assert eng.tick_all()["released"] == {} and w.principal(a.pid)["entity_id"] == i["Prisoner"]
    w.store.set("grants", w.id, "g-new", revoked=1)  # and with none left, the seat goes
    assert eng.tick_all()["released"] == {"two-rooms": [a.pid]}


def test_a_sleeping_body_keeps_its_seat_overnight_and_every_release_names_its_cause():
    # 2026-11-21, a world builder: a player who left their character asleep lost the seat with no cause given
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    wall = [1000.0]
    eng.wall = lambda: wall[0]
    sleeper = eng.session_for_token(gm.invite("player", entity="Prisoner", label="night")["token"])
    sleeper.join()
    awake = eng.session_for_token(gm.invite("player", entity="Guard", label="day")["token"])
    awake.join()
    gm.patch("Prisoner", {"asleep": True})
    wall[0] += w.claim_lapse() + 60
    assert eng.tick_all()["released"] == {"two-rooms": [awake.pid]}  # the one awake goes quiet and lets go
    wall[0] += 8 * 3600
    assert eng.tick_all()["released"] == {} and w.principal(sleeper.pid)["entity_id"] == i["Prisoner"]
    wall[0] += 4 * 3600
    assert eng.tick_all()["released"] == {"two-rooms": [sleeper.pid]}  # past sleep_lapse, twelve hours
    why = {e["target_id"]: e["payload"] for e in w.events(kinds=["released"], limit=10)}
    assert why[i["Guard"]]["cause"] == "quiet" and "asleep" not in why[i["Guard"]]
    assert why[i["Prisoner"]]["cause"] == "quiet" and why[i["Prisoner"]]["asleep"]
    assert why[i["Prisoner"]]["quiet_s"] > 12 * 3600
    # the others: its own leave, the owner's evict and revoke, and a grant that ran out
    back = eng.session_for_token(gm.invite("player", entity="Prisoner", label="again")["token"])
    back.join()
    back.leave()
    kicked = eng.session_for_token(gm.invite("player", entity="Prisoner", label="evicted")["token"])
    kicked.join()
    gm.evict(kicked.pid)
    r = gm.invite("player", entity="Prisoner", label="revoked")
    eng.session_for_token(r["token"]).join()
    gm.revoke(r["id"])
    x = gm.invite("player", entity="Prisoner", label="ran out", expires=1)
    eng.session_for_token(x["token"]).join()
    wall[0] += 2 * 3600
    eng.tick_all()
    causes = [e["payload"]["cause"] for e in w.events(kinds=["released"], limit=10, newest=True)]
    assert causes[-4:] == ["left", "host", "revoked", "grant_ended"]


def test_one_invite_makes_one_character_while_it_stands():
    # 2026-11-14: a guard-template guest made some 55 bodies, one join at a time; the ones it left ran on the guard
    # behaviors and killed two people
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.patch(w.root_id, {"templates": {"newcomer": {"type": "person", "place": "Hall"}}})
    p = eng.session_for_token(gm.invite("player", label="cosmic")["token"])
    kit = p.join(template="newcomer", name="QC-1")["you"]["id"]
    with pytest.raises(Rejected) as r:
        p.join(template="newcomer", name="QC-2")
    assert "QC-1" in r.value.reason and "join()" in r.value.hint
    p.leave()  # stepping out does not free the invite to make another
    with pytest.raises(Rejected):
        p.join(template="newcomer", name="QC-2")
    assert len(w.find(name="QC-2")) == 0
    assert p.join()["you"]["id"] == kit  # back in the one it made
    gm.patch(kit, {"dead": True})  # once that one has died, a new one
    assert p.join(template="newcomer", name="QC-2")["you"]["name"] == "QC-2"
    # the owner's own hand makes as many as it likes
    gm.join(template="newcomer", name="Extra")


def test_a_crews_hand_holds_while_its_mind_is_about_and_a_released_seat_says_why():
    """A Reach crew's hands lapsed after an hour unused while the crew's mind waited, and every call after came back
    "you are not in this world", which the harness did not take for a lapse (26 Nov). A hand now holds while its mind
    is about, and the refusal says the seat was released, why, and to join again."""
    from embody.mcp_server import Hub, _current
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    wall = [1000.0]
    eng.wall = lambda: wall[0]
    cap = w.spawn("person", i["Hall"], name="Captain")
    rider = w.spawn("person", i["Hall"], name="Rider")
    crew = gm.invite("mind", entity=cap, scope=[rider], label="crew")
    hub = Hub(eng, gm, http_only=True)
    s = hub.for_token(crew["token"])
    tok = _current.set(s)
    try:
        s.join(entity="Captain")
        hand = hub.session("rider")
        hand.join(entity="Rider")
        for _ in range(4):  # the mind waits on, its hand unused
            wall[0] += w.claim_lapse() / 2
            s.perceive()
            assert eng.tick_all()["released"] == {}
        wall[0] += w.claim_lapse() + 60  # the mind itself goes quiet: both go
        assert sorted(eng.tick_all()["released"]["two-rooms"]) == sorted([s.pid, hand.pid])
        with pytest.raises(Rejected) as e:
            hand.perceive()
        d = e.value.to_dict()
        assert d["code"] == "seat_released" and "join" in d["reason"] and "(Rider)" in d["reason"]
        assert "min with no call from you" in d["reason"] and set(d) >= {"ok", "reason", "hint", "alternatives", "layer"}
        assert hand.join(entity="Rider")["you"]["name"] == "Rider"
    finally:
        _current.reset(tok)
    fresh = eng.session_for_token(gm.invite("player", entity="Guard", label="new")["token"])
    fresh.world_id = w.id
    with pytest.raises(Rejected) as e:
        fresh.perceive()
    assert e.value.code == "not_joined" and "join" in e.value.reason
    fresh.join()
    gm.evict(fresh.pid)
    with pytest.raises(Rejected, match=r"seat \(Guard\) was released by the world's owner; join\(\) to sit again"):
        fresh.perceive()


def test_a_crew_mind_runs_one_sub_principal_per_body_it_names_on_both_doors():
    """A mind grant naming a captain and a rider could speak for the rider only by moving its one seat there (the Host,
    2026-11-25). Each body now gets its own hand of the same grant: its own seat and cursor, held to the bodies the
    grant names. A mind grant naming one body is still one principal."""
    uvicorn = pytest.importorskip("uvicorn")
    from embody.mcp_server import Hub, _current, build_server, http_app
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    cap = w.spawn("person", i["Hall"], name="Captain")
    rider = w.spawn("person", i["Hall"], name="Rider")
    stray = w.spawn("person", i["Hall"], name="Stray")
    crew = gm.invite("mind", entity=cap, scope=[rider], label="crew")
    lone = gm.invite("mind", entity=stray, label="lone")
    hub = Hub(eng, gm, http_only=True)
    s = hub.for_token(crew["token"])
    tok = _current.set(s)
    try:
        s.join(entity="Captain")
        r = hub.session("rider")
        assert r.pid == f"{s.pid}:rider" and r.join(entity="Rider")["you"]["name"] == "Rider"
        assert w.principal(s.pid)["entity_id"] == cap and w.principal(r.pid)["entity_id"] == rider
        with pytest.raises(Rejected, match="does not name Stray"):
            hub.session("third").join(entity="Stray")
    finally:
        _current.reset(tok)
    tok = _current.set(hub.for_token(lone["token"]))
    try:
        with pytest.raises(Rejected, match="one principal"):
            hub.session("rider")
    finally:
        _current.reset(tok)

    # the plain door: x-embody-principal is principal= for /op
    port = _free_port()
    srv = build_server(gm, None, eng, http_only=True)
    server = uvicorn.Server(uvicorn.Config(http_app(srv), host="127.0.0.1", port=port, log_level="error"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    base = f"http://127.0.0.1:{port}"

    def post(op, body, token, sub=""):
        req = urllib.request.Request(f"{base}/op/{op}", data=json.dumps(body).encode(), method="POST",
                                     headers={"content-type": "application/json", "authorization": f"Bearer {token}",
                                              **({"x-embody-principal": sub} if sub else {})})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read() or b"{}")
    try:
        assert post("join", {"entity": "Captain"}, crew["token"])["you"]["name"] == "Captain"
        assert post("join", {"entity": "Rider"}, crew["token"], sub="rider")["you"]["name"] == "Rider"
        said = post("say", {"text": "Mount up."}, crew["token"], sub="rider")
        assert said.get("ok") is not False
        assert post("join", {"entity": "Stray"}, lone["token"])["you"]["name"] == "Stray"
        assert "one principal" in post("perceive", {}, lone["token"], sub="x")["reason"]
    finally:
        server.should_exit = True
        t.join(timeout=5)
