"""Rumors: a body tells what it heard low, and the one told holds it with who said it; a body nobody holds passes word
by a roll on its routine, a held one never; the world's `share` key keeps word among its own; news kinds make rumors
for those who saw; what a body heard is its own secret."""

import shutil
import sys
from pathlib import Path

import pytest

from embody.cli import load_world
from embody.ops import AUTHOR, Engine, Rejected

REPO = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
sys.path.insert(0, str(REPO))
from packs.rumors.pack import EVERY, install_rules, plant  # noqa: E402

BUILD = '''
WORLD = {"id": "lanes", "name": "Lanes", "seed": 5, "description": "A square and a lane.", "requires": ["rumors"]}

def define(s):
    s.define_schema("person", extends="gossip", state={"playable": True},
                    actions={"proclaim": {"script": "proclaim", "doc": "Name someone here", "targets": "creature",
                                          "scope": "here", "params": {"title": "what to name them"}}})

def populate(s):
    root = s.summary()["root"]
    sq = s.spawn("place", root, "Square")["id"]
    lane = s.spawn("place", root, "Lane")["id"]
    s.spawn("person", sq, "Ada")
    s.spawn("person", sq, "Bel")
    s.spawn("person", sq, "Crier", state={"gossip": 10})
    s.spawn("person", lane, "Dov")
    s.spawn("person", lane, "Eve")
    s.clock(run=False)
'''

PROCLAIM = '''
def apply(ctx):
    ctx.emit("proclaimed", target=ctx.target, reach=1, title=(ctx.params or {}).get("title"))
'''


@pytest.fixture
def lanes(tmp_path):
    shutil.copytree(REPO / "packs" / "rumors", tmp_path / "packs" / "rumors",
                    ignore=shutil.ignore_patterns("tests", "__pycache__"))
    wd = tmp_path / "worlds" / "lanes"
    (wd / "scripts").mkdir(parents=True)
    (wd / "build.py").write_text(BUILD, encoding="utf-8")
    (wd / "scripts" / "proclaim.py").write_text(PROCLAIM, encoding="utf-8")
    eng = Engine(workspace=tmp_path, record=False)
    gm = eng.session("gm", capabilities=[AUTHOR])
    load_world(gm, "lanes")
    ada, bel = eng.session("ada"), eng.session("bel")
    ada.join("lanes", "Ada")
    bel.join("lanes", "Bel")
    return eng, gm, ada, bel


def ent(eng, name):
    w = eng.world("lanes")
    return next(e for e in w.find(name=name) if e["name"] == name)  # "Lane", not the world's root "Lanes"


def rumors(eng, name):
    return ent(eng, name)["state"].get("rumors") or []


def events(eng, kind):
    w = eng.world("lanes")
    return [e for e in w.store.query("event", "world_id=? AND kind=?", (w.id, kind), order="seq")]


def setup(gm, **kw):
    install_rules(gm, gm.summary()["root"], **kw)


def test_tell_says_it_low_and_the_one_told_holds_it_with_who_said_it(lanes):
    eng, gm, ada, bel = lanes
    setup(gm, dc=99)
    rid = plant(gm, ent(eng, "Ada")["id"], "the mill burned", about=ent(eng, "Dov")["id"])
    r = ada.act("tell", "Bel", params={"rumor": 1})
    assert r["ok"]
    got = rumors(eng, "Bel")
    assert [g["id"] for g in got] == [rid]
    assert got[0]["from_name"] == "Ada" and got[0]["hops"] == 1 and got[0]["about_name"] == "Dov"
    assert rumors(eng, "Ada")[0]["told"] == [ent(eng, "Bel")["id"]]
    says = [e for e in events(eng, "say") if e["actor_id"] == ent(eng, "Ada")["id"]]
    assert says and says[-1]["payload"]["text"] == "the mill burned"
    heard = events(eng, "heard_rumor")
    assert heard[-1]["target_id"] == ent(eng, "Bel")["id"] and heard[-1]["payload"]["instruction"]
    assert any("Ada told you: the mill burned" == m["text"] for m in ent(eng, "Bel")["state"]["memory"])
    # told again, nothing new: one body never holds a rumor twice
    ada.act("tell", "Bel", params={"rumor": rid})
    assert len(rumors(eng, "Bel")) == 1


def test_the_list_numbers_what_you_heard_with_the_worlds_instruction(lanes):
    eng, gm, ada, bel = lanes
    setup(gm, dc=99, instruction="Weigh it.")
    plant(gm, ent(eng, "Ada")["id"], "one")
    plant(gm, ent(eng, "Ada")["id"], "two")
    out = ada.act("rumors")["result"]
    assert [x["n"] for x in out["rumors"]] == [1, 2] and out["rumors"][1]["says"] == "two"
    assert out["rumors"][0]["first_hand"] and out["instruction"] == "Weigh it."


def test_tell_refuses_with_what_it_needs(lanes):
    eng, gm, ada, bel = lanes
    setup(gm, dc=99)
    with pytest.raises(Rejected, match="no rumors"):
        ada.act("tell", "Bel", params={"rumor": 1})
    plant(gm, ent(eng, "Ada")["id"], "one")
    with pytest.raises(Rejected, match="numbers them"):
        ada.act("tell", "Bel", params={"rumor": 7})
    with pytest.raises(Rejected):
        ada.act("tell", "Dov", params={"rumor": 1})


def ticks(eng, n=1):
    for _ in range(n):
        eng.world("lanes").step(EVERY)  # one routine round a step: a long step skips ahead


def test_a_vacant_body_passes_word_by_a_roll_on_its_routine(lanes):
    eng, gm, ada, bel = lanes
    root = gm.summary()["root"]
    setup(gm, dc=99)  # a roll that cannot meet the number passes nothing
    plant(gm, ent(eng, "Crier")["id"], "the toll is doubled")
    gm.move(ent(eng, "Dov")["id"], ent(eng, "Square")["id"])
    ticks(eng, 3)
    assert rumors(eng, "Dov") == []
    install_rules(gm, root, dc=1)
    ticks(eng, 4)  # one roll a tick, to one of the three here
    got = rumors(eng, "Dov")
    assert got and got[0]["from_name"] == "Crier" and got[0]["hops"] == 1
    told = [e for e in events(eng, "say") if e["actor_id"] == ent(eng, "Crier")["id"]]
    assert told and told[0]["payload"]["text"] == "the toll is doubled"
    # Dov holds it now, and nobody holds Dov: he passes it on in the lane
    gm.move(ent(eng, "Dov")["id"], ent(eng, "Lane")["id"])
    ticks(eng, 2)
    assert rumors(eng, "Eve") and rumors(eng, "Eve")[0]["hops"] == 2


def test_a_held_body_never_passes_word_by_the_roll(lanes):
    eng, gm, ada, bel = lanes
    setup(gm, dc=1)
    plant(gm, ent(eng, "Ada")["id"], "held word")
    gm.move(ent(eng, "Dov")["id"], ent(eng, "Square")["id"])
    ticks(eng, 4)
    assert rumors(eng, "Dov") == [] and rumors(eng, "Crier") == []


def test_share_keeps_word_among_the_worlds_own(lanes):
    eng, gm, ada, bel = lanes
    setup(gm, dc=1, share="crew")
    gm.patch(ent(eng, "Crier")["id"], {"crew": "north"})
    gm.patch(ent(eng, "Dov")["id"], {"crew": "south"})
    gm.patch(ent(eng, "Eve")["id"], {"crew": "north"})
    gm.patch(ent(eng, "Ada")["id"], {"crew": "south"})
    gm.patch(ent(eng, "Bel")["id"], {"crew": "south"})
    plant(gm, ent(eng, "Crier")["id"], "crew word")
    gm.move(ent(eng, "Dov")["id"], ent(eng, "Square")["id"])
    ticks(eng, 3)
    assert rumors(eng, "Dov") == []
    gm.move(ent(eng, "Eve")["id"], ent(eng, "Square")["id"])
    ticks(eng, 2)
    assert rumors(eng, "Eve")[0]["says"] == "crew word" and rumors(eng, "Dov") == []


def test_fresh_for_stops_old_word_on_vacant_lips(lanes):
    eng, gm, ada, bel = lanes
    setup(gm, dc=1, fresh_for=60)
    plant(gm, ent(eng, "Crier")["id"], "stale")
    gm.move(ent(eng, "Dov")["id"], ent(eng, "Square")["id"])
    ticks(eng, 3)
    assert rumors(eng, "Dov") == []


def test_a_news_kind_is_a_rumor_for_those_who_saw_it(lanes):
    eng, gm, ada, bel = lanes
    setup(gm, dc=99, news={"proclaimed": "{actor} named {target} {title}"})
    ada.act("proclaim", "Bel", params={"title": "warden"})
    seen = rumors(eng, "Crier")
    assert seen and seen[0]["says"] == "Ada named Bel warden" and seen[0]["from"] is None
    assert seen[0]["about_name"] == "Bel"
    assert rumors(eng, "Ada") and rumors(eng, "Bel") == []  # the one it is about is left out
    assert rumors(eng, "Dov") == []  # elsewhere, unseen
    assert any(m["text"].startswith("You saw it yourself") for m in ent(eng, "Crier")["state"]["memory"])


def test_what_a_body_heard_is_its_own_secret(lanes):
    eng, gm, ada, bel = lanes
    setup(gm, dc=99)
    plant(gm, ent(eng, "Ada")["id"], "mine alone")
    seen = bel.perceive()
    ada_card = next(c for c in seen["present"] if c["name"] == "Ada")
    assert "rumors" not in ada_card["state"]
    mine = ada.perceive()
    assert mine["you"]["state"]["rumors"][0]["says"] == "mine alone"


def test_keep_caps_what_a_body_holds(lanes):
    eng, gm, ada, bel = lanes
    setup(gm, dc=99, keep=2)
    plant(gm, ent(eng, "Ada")["id"], "d")
    for word in ("a", "b", "c"):
        plant(gm, ent(eng, "Bel")["id"], word)
    assert [r["says"] for r in rumors(eng, "Bel")] == ["b", "c"]
    ada.act("tell", "Bel", params={"rumor": 1})
    assert [r["says"] for r in rumors(eng, "Bel")] == ["c", "d"]
