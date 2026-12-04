"""A body standing under a hidden place never reads its name in perceive's breadcrumb (Nate, 2026-12-04: a hidden
place's name came to everyone living two levels under it). It shows to those it shows itself to and to those who know
the way to it; the host's hand reads every one."""

import json

from tests.test_grants import owner
from tests.test_ops import engine_with_two_rooms


def _under_a_hidden_place():
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    root = gm.summary()["root"]
    veil = gm.spawn("place", root, "The Veiled Quarter", state={"hidden": True})["id"]
    lane = gm.spawn("place", veil, "Back lane")["id"]
    nook = gm.spawn("place", lane, "Nook")["id"]
    gm.spawn("creature", nook, "Resident", state={"playable": True})
    s = eng.session("res")
    s.join("two-rooms", "Resident")
    return eng, gm, s, veil


def test_a_hidden_place_two_levels_up_is_not_named_to_a_body_under_it():
    eng, gm, s, veil = _under_a_hidden_place()
    b = s.perceive()
    assert [c["name"] for c in b["here"]["breadcrumb"]] == ["Back lane", "Two Rooms"]
    assert "Veiled Quarter" not in json.dumps(b)
    # the host's hand, looking through the same body, reads the whole chain
    host = gm.perceive(from_entity="Resident")
    assert "The Veiled Quarter" in [c["name"] for c in host["here"]["breadcrumb"]]


def test_it_shows_to_those_who_know_the_way_or_whom_it_shows_itself_to():
    eng, gm, s, veil = _under_a_hidden_place()
    me = s.perceive()["you"]["id"]
    gm.patch(veil, {"known_to": [me]})
    assert "The Veiled Quarter" in [c["name"] for c in s.perceive()["here"]["breadcrumb"]]
    gm.patch(veil, {"known_to": None, "shown_to": [me]})
    assert "The Veiled Quarter" in [c["name"] for c in s.perceive()["here"]["breadcrumb"]]
    gm.patch(veil, {"shown_to": None})
    assert "The Veiled Quarter" not in [c["name"] for c in s.perceive()["here"]["breadcrumb"]]
