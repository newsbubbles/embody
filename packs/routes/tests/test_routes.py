"""Routes: a walk planned by names over the ways a body knows; walking it takes world time, crosses each way by the
world's own verb halfway along it (so its locks hold and each place sees the walker come and go), shows on the map
from the clock with nothing ticking, ends off the doorway, and stops where the walker is at any deed by it or to it."""

import shutil
import sys
from pathlib import Path

import pytest

from embody.cli import load_world
from embody.ops import AUTHOR, Engine, Rejected
from embody.positions import resolve

REPO = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
sys.path.insert(0, str(REPO))
from packs.routes.pack import install_rules  # noqa: E402

BUILD = '''
WORLD = {"id": "vale", "name": "Vale", "seed": 3, "description": "Three yards on a lane.",
         "requires": ["village", "routes"]}

def define(s):
    s.define_script("wave", "def apply(ctx):\\n    return 'waved'\\n")
    s.define_schema("person", extends="traveller", state={"playable": True},
                    actions={"go": {"script": "go", "targets": "place", "scope": "exits"},
                             "wave": {"script": "wave", "targets": "creature", "scope": "here"},
                             "walk": {"script": "routes_travel", "targets": "place", "scope": "exits",
                                      "fuel": 500000}})

def populate(s):
    root = s.summary()["root"]
    vale = s.spawn("place", root, "Vale")["id"]
    for name in ["Hall", "Yard", "Gate"]:
        s.spawn("place", vale, name)
    s.spawn("place", vale, "Cellar", state={"hidden": True})
    s.spawn("place", vale, "Barn")  # off the map: no spot, no drawn way
    door = s.spawn("thing", "Yard", "Gate door", state={"open": True, "portable": False})["id"]
    s.connect("Hall", "Yard")
    s.connect("Yard", "Gate", via=door)
    s.connect("Hall", "Cellar")
    s.connect("Yard", "Barn")
    s.layout(frame={"units": "m", "bounds": [[-500, -500], [500, 500]]},
             placements=[{"entity": "Hall", "at": [0, 0], "radius": 10},
                         {"entity": "Yard", "at": [0, 100], "radius": 10,
                          "landmarks": {"Well": {"at": [6, 104]}}},
                         {"entity": "Gate", "at": [100, 100], "radius": 10,
                          "landmarks": {"Arch": {"at": [104, 96]}}},
                         {"entity": "Cellar", "at": [-50, 0], "radius": 5}],
             paths=[{"a": "Hall", "b": "Yard", "route": [[0, 10], [0, 90]]},
                    {"a": "Yard", "b": "Gate", "route": [[10, 100], [90, 100]]},
                    {"a": "Hall", "b": "Cellar", "route": [[-10, 0], [-45, 0]]}])
    s.spawn("person", "Hall", "Ann", state={"layout": {"at": [0, 0]}})
    s.spawn("person", "Yard", "Bo", state={"layout": {"at": [0, 100]}})
    s.clock(run=False)
'''


@pytest.fixture
def vale(tmp_path):
    for pack in ("village", "routes"):
        shutil.copytree(REPO / "packs" / pack, tmp_path / "packs" / pack,
                        ignore=shutil.ignore_patterns("tests", "__pycache__"))
    wd = tmp_path / "worlds" / "vale"
    wd.mkdir(parents=True)
    (wd / "build.py").write_text(BUILD, encoding="utf-8")
    eng = Engine(workspace=tmp_path, record=False)
    gm = eng.session("gm", capabilities=[AUTHOR])
    load_world(gm, "vale")
    install_rules(gm, gm.summary()["root"], pace=2.0)
    w = eng.world("vale")
    ids = {n: next(e for e in w.find(name=n) if e["name"] == n)["id"]
           for n in ["Ann", "Bo", "Hall", "Yard", "Gate", "Barn"]}
    ann, bo = eng.session("ann"), eng.session("bo")
    ann.join("vale", "Ann")
    bo.join("vale", "Bo")
    return eng, gm, w, ids, ann, bo


def mine(seat, kind):
    return [e["payload"] for e in seat.history(kinds=[kind], limit=100)]


def test_a_route_is_planned_by_names_over_known_ways_and_changes_nothing(vale):
    eng, gm, w, ids, ann, bo = vale
    r = ann.act("route", params={"to": "gate"})["result"]
    assert [(x["from"], x["to"], x["metres"]) for x in r["legs"]] == [("Hall", "Yard", 80), ("Yard", "Gate", 80)]
    assert r["to"] == "Gate" and r["metres"] == 160 and r["pace_mps"] == 2.0 and "travel(to=" in r["how"]
    assert w.get(ids["Ann"])["parent_id"] == ids["Hall"]
    with pytest.raises(Rejected) as e:
        ann.act("route", params={"to": "Cellar"})  # a hidden place nobody told her of
    assert e.value.code == "no_route" and "Yard" in e.value.hint and "Cellar" not in e.value.hint


def test_a_walk_takes_world_time_crosses_each_way_halfway_and_ends_off_the_doorway(vale):
    eng, gm, w, ids, ann, bo = vale
    out = ann.act("travel", params={"to": "Gate"})["result"]
    assert out["to"] == "Gate" and out["arrives_at"] > w.t
    w.step(20)  # 40 m on: still in the hall, out on the lane
    assert w.get(ids["Ann"])["parent_id"] == ids["Hall"]
    assert resolve(w, ids["Ann"])["at"][:2] == [0.0, 40.0]
    w.step(15)  # past halfway along the lane: she has crossed into the yard, and walks on toward the gate
    assert w.get(ids["Ann"])["parent_id"] == ids["Yard"]
    card = next(c for c in bo.perceive()["present"] if c["name"] == "Ann")
    assert card["moving"] == {"toward": "Gate"}  # Bo sees where she heads, not where her walk ends
    me = ann.perceive()["you"]["moving"]
    assert me["to"] == "Gate" and me["arrives_in"] > 0
    assert any(p.get("place") == ids["Yard"] for p in mine(bo, "arrived"))  # she came in by the world's own go
    w.step(200)
    assert w.get(ids["Ann"])["parent_id"] == ids["Gate"]
    ended = mine(ann, "journey_ended")
    assert ended[-1]["why"] == "arrived" and ended[-1]["place"] == ids["Gate"]
    at = resolve(w, ids["Ann"])["at"]
    assert at[:2] != [90.0, 100.0] and abs(at[0] - 100) <= 5 and abs(at[1] - 100) <= 5  # off the way's end
    assert "moving" not in ann.perceive()["you"]


def test_any_deed_by_the_walker_or_done_to_her_stops_her_where_she_is(vale):
    eng, gm, w, ids, ann, bo = vale
    ann.act("travel", params={"to": "Gate", "spot": "Arch"})
    w.step(60)  # 120 m: crossed into the yard, out on the gate lane
    ann.act("route", params={"to": "Hall"})  # a look at the map does not stop her
    assert "moving" in ann.perceive()["you"]
    bo.act("wave", target="Ann")
    halted = mine(ann, "halted")[-1]
    stop = resolve(w, ids["Ann"])["at"]
    assert halted["why"] == "touched" and halted["at"] == stop and 10 < stop[0] < 50 and stop[1] == 100.0
    w.step(300)  # nothing more happens: her next crossing was cancelled
    assert w.get(ids["Ann"])["parent_id"] == ids["Yard"] and resolve(w, ids["Ann"])["at"] == stop
    ann.act("travel", params={"to": "Gate", "spot": "Arch"})  # on again, from where she stopped
    w.step(300)
    assert w.get(ids["Ann"])["parent_id"] == ids["Gate"] and resolve(w, ids["Ann"])["at"][:2] == [104.0, 96.0]
    gm.move("Ann", "Hall")
    ann.act("travel", params={"to": "Yard"})
    w.step(10)
    gm.move("Ann", "Gate")  # put where her walk does not lead: it stops
    assert mine(ann, "halted")[-1]["why"] == "moved"
    w.step(300)
    assert w.get(ids["Ann"])["parent_id"] == ids["Gate"]


def test_a_shut_way_refuses_at_the_start_or_stops_the_walk_short_with_the_world_s_reason(vale):
    eng, gm, w, ids, ann, bo = vale
    door = next(e for e in w.find(name="Gate door"))["id"]
    gm.patch(door, {"open": False})
    with pytest.raises(Rejected):
        bo.act("travel", params={"to": "Gate"})  # the first way is shut: he does not set out
    ann.act("travel", params={"to": "Gate"})
    w.step(300)
    assert w.get(ids["Ann"])["parent_id"] == ids["Yard"]  # stopped short at the shut way
    ended = mine(ann, "journey_ended")[-1]
    assert ended["why"] == "refused" and "shut" in ended["reason"]
    assert "moving" not in ann.perceive()["you"]


def test_a_world_may_bind_its_own_verb_to_travel_so_a_step_through_a_way_takes_its_time(vale):
    eng, gm, w, ids, ann, bo = vale
    out = ann.act("walk", target="Yard")["result"]  # one way, named as the verb's target
    assert out["to"] == "Yard" and [x["to"] for x in out["legs"]] == ["Yard"]
    assert w.get(ids["Ann"])["parent_id"] == ids["Hall"]
    w.step(300)
    assert w.get(ids["Ann"])["parent_id"] == ids["Yard"] and mine(ann, "journey_ended")[-1]["why"] == "arrived"


def test_a_walk_of_several_ways_to_a_place_with_no_spot_still_ends(vale):
    eng, gm, w, ids, ann, bo = vale
    out = ann.act("travel", params={"to": "Barn"})["result"]
    assert [x["to"] for x in out["legs"]] == ["Yard", "Barn"]
    w.step(600)
    assert w.get(ids["Ann"])["parent_id"] == ids["Barn"]
    ended = mine(ann, "journey_ended")
    assert ended and ended[-1]["why"] == "arrived" and ended[-1]["place"] == ids["Barn"]
    assert "along" not in ((w.get(ids["Ann"])["state"] or {}).get("layout") or {})
    assert "moving" not in ann.perceive()["you"] and not mine(ann, "deed_refused")


def test_refusals_point_forward_a_self_verb_aimed_at_a_place_a_lost_name_and_go_aimed_at_a_body(vale):
    eng, gm, w, ids, ann, bo = vale
    with pytest.raises(Rejected) as e:
        ann.act("travel", target="Yard")  # aimed at the place, not given it in params
    assert e.value.code == "self_only" and "to = the place's name" in e.value.hint
    with pytest.raises(Rejected) as e:
        ann.act("route", params={"to": "gat"})
    assert "did you mean Gate?" in e.value.hint
    with pytest.raises(Rejected) as e:
        ann.act("route", params={"to": "Nowhere"})
    assert e.value.hint.startswith("no place you know goes by that name") and "Yard" in e.value.hint
    gm.spawn("place", w.root_id, "Isle")  # a place no way joins
    with pytest.raises(Rejected) as e:
        ann.act("route", params={"to": "Isle"})
    assert "Isle is not joined to here by any way you know" in e.value.hint
    with pytest.raises(Rejected) as e:
        ann.act("go", target="Bo")  # a body next door: go where it stands
    assert e.value.code == "wrong_target_type" and e.value.hint == "Bo is in Yard: go Yard"
    gm.patch("Bo", {"hidden": True})
    with pytest.raises(Rejected) as e:
        ann.act("go", target="Bo")  # a hidden body's place is not named
    assert "Yard" not in e.value.hint
    with pytest.raises(Rejected) as e:
        ann.act("go", params={"to": "Yard"})  # the place given in params
    assert e.value.code == "missing_target" and "as its target, not in params" in e.value.hint
