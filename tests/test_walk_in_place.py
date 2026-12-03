"""step(walk=True): the whole way across a place in world time (Nate, 2026-12-03, a player on a wide flat could not
reach someone a kilometre off: a step covers only what the body walks since its last). The body is `moving` while it
walks, its spot follows the clock, anything it does stops it, and `stepped` with arrived: true says it got there."""

import pytest

from embody.world import Rejected
from tests.test_beast_seats import pasture
from tests.test_ops import engine_with_two_rooms


def flat():
    eng, w, i = engine_with_two_rooms()
    gm, sam, nate = pasture(eng)
    gm.patch("Nan", {"verbs_only": ["bleat", "go", "step"]})
    gm.layout(frame={"units": "m"}, placements=[
        {"entity": "Cell", "at": [0, 0, 0], "radius": 4},
        {"entity": "Hall", "at": [500, 0, 0], "size": [1000, 40]},
        {"entity": "Nan", "at": [100, 0, 0]}, {"entity": "Guard", "at": [900, 0, 0]}])
    gm.clock(run=False)
    return eng, w, gm, sam, nate


def test_a_walk_crosses_the_place_in_world_time_and_says_when_it_arrives():
    eng, w, gm, sam, nate = flat()
    r = sam.step("Guard", walk=True)  # beside where he stands now
    assert r["walking"] and r["from"] == [100, 0, 0] and 790 < r["metres"] < 800
    assert r["arrives_in"] == pytest.approx(r["metres"] / 1.4, abs=1)
    me = sam.perceive()["you"]
    assert me["moving"]["within"] == "Hall" and me["moving"]["to"] == "Guard"
    gm.clock(step=100)
    seen = nate.wait(timeout=0, positions=True)["positions"]  # where it is now, from the clock: 140 m on
    assert list(seen.values())[0][0] == pytest.approx(240, abs=0.5)
    gm.clock(step=r["arrives_in"])
    got = [e for e in nate.wait(timeout=0)["events"] if e["kind"] == "stepped"]
    assert got and got[-1]["payload"]["arrived"] is True and got[-1]["payload"]["at"] == r["to"]
    assert "moving" not in sam.perceive()["you"]
    lay = gm.inspect("Nan")["state"]["layout"]
    assert "along" not in lay and lay["at"] == r["to"]


def test_the_walkers_spot_follows_the_clock_and_a_deed_stops_it_where_it_is():
    eng, w, gm, sam, nate = flat()
    r = sam.step([600, 0], walk=True)
    assert r["metres"] == 500
    gm.clock(step=100)  # 140 m along
    from embody.positions import resolve
    nan = gm.inspect("Nan")["id"]
    assert resolve(w, nan)["at"][0] == pytest.approx(240, abs=0.5)
    sam.act("bleat")  # anything it does stops it
    lay = gm.inspect("Nan")["state"]["layout"]
    assert "along" not in lay and lay["at"][0] == pytest.approx(240, abs=0.5)
    assert any(e["kind"] == "halted" for e in nate.wait(timeout=0)["events"])
    gm.clock(step=400)  # the cancelled timer never brings it on
    assert gm.inspect("Nan")["state"]["layout"]["at"][0] == pytest.approx(240, abs=0.5)
    assert not [e for e in nate.wait(timeout=0)["events"] if e["kind"] == "stepped"]


def test_a_new_walk_or_step_replaces_the_old_and_a_capped_step_points_to_walk():
    eng, w, gm, sam, nate = flat()
    r = sam.step([150, 0])  # a paused clock: a second's walk
    assert r["clipped"] and "walk=true" in r["hint"]
    sam.step([600, 0], walk=True)
    gm.clock(step=10)
    r2 = sam.step([100, 0], walk=True)  # turns back from where it is
    assert r2["from"][0] == pytest.approx(101.4 + 14, abs=0.5)
    gm.clock(step=1000)
    assert gm.inspect("Nan")["state"]["layout"]["at"] == [100, 0, 0]
    with pytest.raises(Rejected, match="there already"):
        sam.step([100, 0], walk=True)
    r3 = sam.step([2000, 0], walk=True)  # past the edge: as far as the place goes
    assert r3["clipped"] and r3["blocked_by"] == "the edge of Hall" and r3["to"][0] <= 1000
