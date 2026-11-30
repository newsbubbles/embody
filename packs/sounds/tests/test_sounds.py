"""Sounds: a sound is heard by whoever stands in its range on the same map, across places; how a place carries sound
and what its walls let through change that range; the edge of a range is heard faint; only those who heard it get
the event; a lasting sound stays in its place's ambient until its time is up; a sound with no spot is heard where it
is made, and a loud one next door."""

import shutil
import sys
from pathlib import Path

import pytest

from embody.cli import load_world
from embody.ops import AUTHOR, Engine, Rejected

REPO = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
sys.path.insert(0, str(REPO))
from packs.sounds.pack import EVERY, install_rules  # noqa: E402

HORN = {"says": "a long horn call", "faint": "a horn, far off", "loudness": 0.5,
        "prompt": {"category": "brass", "seconds": 3}}
FIDDLE = {"says": "a fiddle playing a reel", "loudness": 0.2, "lasts": 600}

BUILD = '''
WORLD = {"id": "vale", "name": "Vale", "seed": 4, "description": "A ridge over a valley, a lake and a hall.",
         "requires": ["sounds"]}

def define(s):
    s.define_schema("person", extends="sounding", state={"playable": True})

def populate(s):
    root = s.summary()["root"]
    ridge = s.spawn("place", root, "Ridge")["id"]
    vale = s.spawn("place", root, "Valley")["id"]
    lake = s.spawn("place", root, "Lake")["id"]
    hall = s.spawn("place", root, "Hall", state={"muffle": 0.2})["id"]
    s.spawn("person", ridge, "Rider", state={"sounds": %r})
    s.spawn("person", vale, "Shepherd")
    s.spawn("person", vale, "Far Shepherd")
    s.spawn("person", lake, "Boatman")
    s.spawn("person", hall, "Steward")
    s.spawn("person", hall, "Fiddler", state={"sounds": {"reel": %r}})
    s.clock(run=False)
''' % ({"horn": HORN}, FIDDLE)


@pytest.fixture
def vale(tmp_path):
    shutil.copytree(REPO / "packs" / "sounds", tmp_path / "packs" / "sounds",
                    ignore=shutil.ignore_patterns("tests", "__pycache__"))
    wd = tmp_path / "worlds" / "vale"
    wd.mkdir(parents=True)
    (wd / "build.py").write_text(BUILD, encoding="utf-8")
    eng = Engine(workspace=tmp_path, record=False)
    gm = eng.session("gm", capabilities=[AUTHOR])
    load_world(gm, "vale")
    install_rules(gm, gm.summary()["root"], reach=400, curve=2, faint=0.3)  # loudness 0.5: 100 m in the open
    return eng, gm


def ent(eng, name):
    return next(e for e in eng.world("vale").find(name=name) if e["name"] == name)


def lay(gm, spots):
    gm.layout(frame={"units": "m"}, placements=[{"entity": n, "at": at} for n, at in spots])


def heard(eng, name):
    w = eng.world("vale")
    me = ent(eng, name)["id"]
    return [e["payload"] for e in w.events(kinds=["sounded"], touching=me, limit=50)]


def seat(eng, name):
    s = eng.session(name.lower().replace(" ", "-"))
    s.join("vale", name)
    return s


def test_a_horn_on_the_ridge_is_heard_in_the_valley_and_faint_at_the_edge(vale):
    eng, gm = vale
    lay(gm, [("Ridge", [0, 0, 0]), ("Valley", [0, -60, 0]), ("Lake", [0, 500, 0]), ("Hall", [0, -300, 0]),
             ("Rider", [0, 0, 0]), ("Shepherd", [0, -50, 0]), ("Far Shepherd", [0, -90, 0])])
    r = seat(eng, "Rider").act("make_sound", params={"sound": "horn"})["result"]
    near, far = heard(eng, "Shepherd"), heard(eng, "Far Shepherd")
    assert near and near[0]["level"] == "clear" and near[0]["says"] == "a long horn call"
    assert near[0]["toward"] == 0.0 and near[0]["source_name"] == "Rider"  # the sound is to the north of them
    assert near[0]["prompt"] == {"category": "brass", "seconds": 3}
    assert far and far[0]["level"] == "faint" and far[0]["says"] == "a horn, far off"
    assert heard(eng, "Boatman") == [] and heard(eng, "Steward") == []  # out of range, and behind walls
    assert heard(eng, "Rider")[0]["level"] == "clear"  # the maker hears its own sound
    assert r["heard_by"] == 3


def test_water_carries_a_sound_further_and_walls_cut_it(vale):
    eng, gm = vale
    lay(gm, [("Ridge", [0, 0, 0]), ("Lake", [0, 120, 0]), ("Hall", [0, -40, 0]), ("Valley", [0, -900, 0]),
             ("Rider", [0, 0, 0]), ("Boatman", [0, 120, 0]), ("Steward", [0, -40, 0])])
    rider = seat(eng, "Rider")
    rider.act("make_sound", params={"sound": "horn"})
    assert heard(eng, "Boatman") == []  # 120 m: past the open range of 100
    gm.patch("Lake", {"carry": 1.6})
    gm.patch("Ridge", {"carry": 1.4})
    eng.world("vale").step(5)
    rider.act("make_sound", params={"sound": "horn"})
    assert heard(eng, "Boatman")  # over water it carries 150 m
    assert heard(eng, "Steward") == []  # 40 m, but the hall's walls let a fifth through


def test_a_lasting_sound_stays_in_its_places_ambient_until_its_time_is_up(vale):
    eng, gm = vale
    steward = seat(eng, "Steward")
    seat(eng, "Fiddler").act("make_sound", params={"sound": "reel"})
    amb = steward.perceive()["ambient"]
    assert [x["says"] for x in amb["sounds"]] == ["a fiddle playing a reel"]
    eng.world("vale").step(700)
    assert "sounds" not in steward.perceive()["ambient"]
    # its ending is the pack's own business: no seat sees that event
    assert all(e["kind"] != "sound_ended" for e in steward.history(limit=50))


def test_no_spot_heard_in_its_place_and_a_loud_one_next_door(vale):
    eng, gm = vale
    gm.connect("Hall", "Valley")
    fiddler = seat(eng, "Fiddler")
    fiddler.act("make_sound", params={"sound": "reel"})
    assert heard(eng, "Steward") and heard(eng, "Steward")[0]["level"] == "clear"
    assert heard(eng, "Shepherd") == []  # a quiet one stays in its room
    gm.patch("Fiddler", {"sounds": {"drum": {"says": "a war drum", "faint": "a drum somewhere", "loudness": 0.8}}})
    fiddler.act("make_sound", params={"sound": "drum"})
    assert [p["says"] for p in heard(eng, "Shepherd")] == ["a drum somewhere"]  # next door, faint
    assert heard(eng, "Boatman") == []  # the lake is not joined to the hall


def test_make_sound_refuses_with_what_it_needs(vale):
    eng, gm = vale
    with pytest.raises(Rejected, match="no sounds of your own"):
        seat(eng, "Shepherd").act("make_sound", params={"sound": "horn"})
    rider = seat(eng, "Rider")
    with pytest.raises(Rejected, match="one of horn"):
        rider.act("make_sound", params={"sound": "drum"})
    assert rider.act("sounds")["result"]["sounds"] == [{"name": "horn", "says": "a long horn call", "loudness": 0.5}]


def test_a_vacant_body_makes_its_routine_sounds(vale):
    eng, gm = vale
    gm.patch("Shepherd", {"sounds": {"whistle": {"says": "a sharp whistle", "loudness": 0.3, "every": 60}}})
    w = eng.world("vale")
    w.schedule(EVERY, "tick", entity=ent(eng, "Shepherd")["id"], payload={"script": "sounds_tick"}, every=EVERY,
               log=False)  # a body made before its schema had the routine
    for _ in range(3):
        w.step(EVERY)
    assert any(p["says"] == "a sharp whistle" for p in heard(eng, "Far Shepherd"))
