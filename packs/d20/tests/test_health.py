"""One health bar (hp), one readable condition on every body, and "you are dead" before any other refusal (Nate,
2026-11-14). Death by thirst is a world's water (the outpost fixture's packs/water/tests/test_thirst_death.py)."""

import shutil
from pathlib import Path

import pytest

from embody.cli import load_world
from embody.ops import AUTHOR, Engine, Rejected
from embody.store import Store
from embody.world import World

REPO = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())

BUILD = '''
WORLD = {"id": "flats", "name": "Flats", "seed": 5, "description": "Open sand and a well.", "requires": ["d20", "village"]}

from packs.d20.pack import install_rules

def define(s):
    s.define_schema("person", extends="combatant",
                    actions={"go": {"script": "go", "doc": "Walk", "targets": "place", "scope": "exits"}})

def populate(s):
    root = s.summary()["root"]
    install_rules(s, root)
    well = s.spawn("place", root, "Well", state={"water_source": True})["id"]
    sand = s.spawn("place", root, "Sand", state={"open": True})["id"]
    s.connect(well, sand)
    for name, body in (("Ada", 2), ("Bel", 3), ("Cass", 4)):
        s.spawn("person", sand, name, state={"body": body})
    s.spawn("person", well, "Dov")
    s.clock(run=False)
'''


@pytest.fixture
def flats(tmp_path):
    for p in ("village", "d20", "needs"):
        shutil.copytree(REPO / "packs" / p, tmp_path / "packs" / p, ignore=shutil.ignore_patterns("tests", "__pycache__"))
    (tmp_path / "packs" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "worlds" / "flats").mkdir(parents=True)
    (tmp_path / "worlds" / "flats" / "build.py").write_text(BUILD, encoding="utf-8")
    eng = Engine(workspace=tmp_path, record=False)
    gm = eng.session("gm", capabilities=[AUTHOR])
    load_world(gm, "flats")
    return eng, gm


def events(eng, kind):
    w = eng.world("flats")
    return [e for e in w.store.query("event", "world_id=? AND kind=?", (w.id, kind), order="seq")]


def cond(gm, name):
    c = gm.inspect(name)
    return c["condition"], c.get("way_out")


def test_one_bar_called_hp():
    w = World.create(Store(), "Bare")
    cr = w.spawn("creature", w.root_id, "Someone")
    assert w.get(cr)["state"]["hp"] == 10 and "vigor" not in w.get(cr)["state"]  # the core's bar is the same one


def test_conditions_and_their_ways_out(flats):
    eng, gm = flats
    assert cond(gm, "Dov") == ("fine", None)
    gm.patch("Dov", {"hp": 3, "max_hp": 6})
    assert cond(gm, "Dov")[0] == "hurt" and "-2" in cond(gm, "Dov")[1]
    gm.patch("Dov", {"down": True, "hp": 0})
    assert cond(gm, "Dov") == ("down (wounds)", "rest, or someone tends you")
    gm.patch("Dov", {"dead": True})
    assert cond(gm, "Dov") == ("dead", None)
    gm.patch(gm.summary()["root"], {"condition_notes": {"hurt": "see the leech"}})
    gm.patch("Dov", {"dead": None, "down": None, "downed_by": None, "hp": 1})
    assert cond(gm, "Dov") == ("hurt", "see the leech")
    # in a look too, not only an inspect
    p = eng.session("p")
    p.join("flats", "Ada")
    assert {c["name"]: c["condition"] for c in p.perceive()["present"]}["Bel"] == "fine"


def test_the_dead_hear_you_are_dead_first(flats):
    eng, gm = flats
    p = eng.session("p")
    p.join("flats", "Ada")
    gm.patch("Ada", {"dead": True, "down": True, "hp": 0})
    for verb, target in (("go", "Well"), ("check", None)):
        with pytest.raises(Rejected) as r:
            p.act(verb, target)
        assert r.value.reason == "you are dead"
    with pytest.raises(Rejected) as r:
        p.say("help")
    assert r.value.reason == "you are dead"
    assert p.perceive()["you"]["condition"] == "dead"  # still in the seat, still seeing


def test_vigor_becomes_hp_on_install():
    from packs.d20.pack import hp_from_vigor
    w = World.create(Store(), "Old")
    a = w.spawn("creature", w.root_id, "Ruhl", state={"vigor": 8, "max_vigor": 8, "body": 3})
    sp = w.spawn("thing", w.root_id, "goat", state={"stages": [{"name": "kid", "state": {"max_vigor": 2}}]})
    w.patch(w.root_id, {"templates": {"guard": {"state": {"vigor": 6, "max_vigor": 6}}}})
    assert hp_from_vigor(w) == 3
    st = w.get(a)["state"]
    assert (st["hp"], st["max_hp"], st["body"]) == (8, 8, 3) and "vigor" not in st and "max_vigor" not in st
    assert w.get(sp)["state"]["stages"][0]["state"] == {"max_hp": 2}
    assert w.get(w.root_id)["state"]["templates"]["guard"]["state"] == {"hp": 6, "max_hp": 6}
    assert hp_from_vigor(w) == 0  # idempotent
