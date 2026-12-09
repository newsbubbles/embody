"""Realtime poses: a thing turned any way (orient), moving by the clock with nothing written until it settles (motion),
held in its holder's frame (hold), and spots told as finely as the thing's size is worth."""

import math

import pytest

from embody import layout as geo
from embody.ops import Rejected
from tests.test_layout import laid_out

DOWN_NOSE_UP = [math.sin(math.pi / 4), 0.0, 0.0, math.cos(math.pi / 4)]  # 90 degrees about east: its front looks up


def kinds_since(w, seq):
    return [r["kind"] for r in w.store.query("event", "world_id=? AND seq>?", (w.id, seq), order="seq")]


def last_seq(w):
    return w.store.next_seq(w.id) - 1


def test_a_tipped_box_keeps_its_heading_as_yaw_and_stands_by_its_turned_corners():
    eng, w, i, gm, r = laid_out()
    gm.layout(placements=[{"entity": "Rusty key", "at": [1, 1, 0], "size": [1, 2, 0.5], "orient": DOWN_NOSE_UP}])
    lay = w.get(i["Rusty key"])["state"]["layout"]
    assert lay["heading"] == 0.0  # standing on its end, it still faces north
    assert geo.z_range(lay) == pytest.approx((-1.0, 1.0))  # its depth now stands upright
    assert geo.area(lay) == pytest.approx(0.5)  # 1 wide by its 0.5 height, lying on the ground
    gm.layout(placements=[{"entity": "Rusty key", "heading": 90}])  # a turn keeps the tilt
    lay = w.get(i["Rusty key"])["state"]["layout"]
    assert lay["heading"] == pytest.approx(90.0)
    assert geo.rotate(lay["orient"], [0, 1, 0]) == pytest.approx([0, 0, 1], abs=1e-9)  # its front still looks up
    row = next(e for e in gm.map(under="Cell")["entities"] if e["name"] == "Rusty key")
    assert row["orient"] == pytest.approx([round(v, 6) for v in lay["orient"]])
    with pytest.raises(Rejected):
        gm.layout(placements=[{"entity": "Rusty key", "orient": [0, 0, 0, 0]}])


def test_a_motion_moves_by_the_clock_writes_nothing_on_the_way_and_settles_once_at_its_until():
    eng, w, i, gm, r = laid_out()
    t = w.t
    gm.layout(placements=[{"entity": "Rusty key", "motion": {"vel": [0, 1, 0], "until": t + 2}}])
    seq = last_seq(w)
    w.step(1.0)
    at = next(e for e in gm.map(under="Cell")["entities"] if e["name"] == "Rusty key")["at"]
    assert at == [1, 2, 0]
    assert "patched" not in kinds_since(w, seq) and "settled" not in kinds_since(w, seq)
    w.step(5.0)
    assert [k for k in kinds_since(w, seq) if k in ("patched", "laid_out", "settled", "scheduled")] == ["settled"]
    lay = w.get(i["Rusty key"])["state"]["layout"]
    assert "motion" not in lay and lay["at"] == pytest.approx([1, 3, 0])  # it rests where until left it
    ev = w.store.query("event", "world_id=? AND kind='settled'", (w.id,))[-1]
    assert ev["payload"]["why"] == "until" and ev["payload"]["from"]["at"] == [1, 1, 0]


def test_letting_go_settles_where_it_is_now_and_a_spin_turns_it():
    eng, w, i, gm, r = laid_out()
    gm.layout(placements=[{"entity": "Rusty key", "motion": {"vel": [0.5, 0, 0], "acc": [0, 0, -1],
                                                              "spin": [0, 0, math.pi / 2]}}])
    w.step(1.0)
    seq = last_seq(w)
    out = gm.layout(placements=[{"entity": "Rusty key", "motion": None}])
    assert out["ok"] and kinds_since(w, seq) == ["settled", "laid_out"]
    lay = w.get(i["Rusty key"])["state"]["layout"]
    assert lay["at"] == pytest.approx([1.5, 1, -0.5]) and "motion" not in lay
    assert lay["heading"] == pytest.approx(270.0)  # a quarter turn counter-clockwise: from north to west


def test_a_route_motion_and_a_walk_read_as_one_motion_form_on_the_map():
    eng, w, i, gm, r = laid_out()
    t = w.t
    gm.layout(placements=[{"entity": "Rusty key", "motion": {"route": [[1, 1], [1, 2], [0, 2]], "until": t + 4}}])
    w.step(3.0)
    row = next(e for e in gm.map(under="Cell", precision=0)["entities"] if e["name"] == "Rusty key")
    assert row["at"] == pytest.approx([0.5, 2, 0]) and row["motion"]["route"][0] == [1, 1, 0]
    with pytest.raises(Rejected):
        gm.layout(placements=[{"entity": "Rusty key", "motion": {"route": [[0, 0], [1, 1]]}}])  # no until


def test_moving_a_thing_elsewhere_ends_its_motion_there():
    eng, w, i, gm, r = laid_out()
    gm.layout(placements=[{"entity": "Rusty key", "motion": {"vel": [0, 1, 0]}}])
    w.step(1.0)
    w.move(i["Rusty key"], i["Hall"])
    lay = w.get(i["Rusty key"])["state"]["layout"]
    assert "motion" not in lay
    assert w.store.query("event", "world_id=? AND kind='settled'", (w.id,))[-1]["payload"]["why"] == "moved"


def test_a_held_thing_sits_in_its_holders_frame_and_turns_with_them_until_put_down():
    eng, w, i, gm, r = laid_out()
    gm.layout(placements=[{"entity": "Prisoner", "at": [0, 0, 0], "heading": 90}])
    w.move(i["Rusty key"], i["Prisoner"])
    gm.layout(placements=[{"entity": "Rusty key", "hold": {"at": [0.3, 0.4, 1.1]}}])
    assert w.get(i["Rusty key"])["state"]["layout"]["hold"]["on"] == i["Prisoner"]
    key = next(e for e in gm.map(under="Prisoner", precision=0)["entities"] if e["name"] == "Rusty key")
    assert key["at"] == pytest.approx([0.4, -0.3, 1.1])  # facing east: ahead is east, right is south
    gm.layout(placements=[{"entity": "Prisoner", "heading": 0}])
    key = next(e for e in gm.map(under="Prisoner", precision=0)["entities"] if e["name"] == "Rusty key")
    assert key["at"] == pytest.approx([0.3, 0.4, 1.1])
    w.move(i["Rusty key"], i["Cell"], at=[2, 2])
    assert w.get(i["Rusty key"])["state"]["layout"]["at"][:2] == [2, 2]  # put down: the hold lapses


def test_a_spot_is_told_to_a_share_of_the_things_own_size_with_no_floor_in_any_unit():
    assert geo.step_for(1000) == 1 and geo.step_for(1000, geo.GRAINS["middle"]) == 10
    assert geo.step_for(1000, geo.GRAINS["coarse"]) == 100 and geo.step_for(None) is None
    eng, w, i, gm, r = laid_out()
    gm.layout(placements=[{"entity": "Rusty key", "at": [1.234567, 1.007123, 0], "size": [1, 1, 1]}])
    rows = {e["name"]: e for e in gm.map(under="Cell")["entities"]}
    assert rows["Rusty key"]["at"] == [1.235, 1.007, 0]  # a crate a metre wide: to the millimetre
    gm.layout(placements=[{"entity": "Rusty key", "radius": 0.02}])
    rows = {e["name"]: e for e in gm.map(under="Cell")["entities"]}
    assert rows["Rusty key"]["at"] == [1.23457, 1.00712, 0]  # a ring 4 cm across: to the hundredth of a millimetre
    coarse = {e["name"]: e for e in gm.map(under="Cell", precision="coarse")["entities"]}
    assert coarse["Rusty key"]["at"] == [1.235, 1.007, 0]  # a tenth of a ring is still 4 mm
    assert {e["name"]: e for e in gm.map(precision="coarse")["entities"]}["Hall"]["at"] == [0, 20, 0]
    exact = {e["name"]: e for e in gm.map(under="Cell", precision=0)["entities"]}
    assert exact["Rusty key"]["at"] == [1.234567, 1.007123, 0]
    for bad in (-1, "rough", True):
        with pytest.raises(Rejected):
            gm.map(precision=bad)


def test_one_rotation_is_always_spelled_the_same_way():
    eng, w, i, gm, r = laid_out()
    gm.layout(placements=[{"entity": "Rusty key", "at": [1, 1, 0], "orient": [-v for v in DOWN_NOSE_UP]}])
    assert w.get(i["Rusty key"])["state"]["layout"]["orient"] == pytest.approx(DOWN_NOSE_UP)
