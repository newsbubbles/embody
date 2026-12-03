"""A schema's glance (Nate 2026-12-03): the state keys others see on a card where it is one of many in a look (who is
here, what a thing holds, a search). inspect, your own card and the host's hand read it whole; a world that names
none sees every card as before."""

import pytest

from embody.ops import Rejected
from tests.test_grants import owner
from tests.test_ops import engine_with_two_rooms

STATE = {"description": "a plain crate", "label": "SALT", "weight": 40, "stamp": "harbour office"}


def _yard(glance=None):
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.define_schema("crate", extends="thing", **({"glance": glance} if glance is not None else {}))
    gm.define_schema("small_crate", extends="crate")
    gm.patch("Prisoner", {"playable": True})
    gm.spawn("crate", "Cell", "Crate", state=dict(STATE))
    gm.spawn("small_crate", "Cell", "Box", state=dict(STATE))
    s = eng.session("nate")
    s.join("two-rooms", "Prisoner")
    return eng, gm, s


def _present(s):
    return {c["name"]: c for c in s.perceive()["present"]}


def test_a_world_that_names_no_glance_shows_every_card_whole():
    eng, gm, s = _yard()
    crate = _present(s)["Crate"]
    assert crate["state"]["weight"] == 40 and "glance" not in crate


def test_a_glance_shows_its_keys_where_others_are_one_of_many_and_inspect_shows_the_rest():
    eng, gm, s = _yard(glance=["description", "label"])
    seen = _present(s)
    assert seen["Crate"]["state"] == {"description": "a plain crate", "label": "SALT"} and seen["Crate"]["glance"]
    assert seen["Box"]["state"] == seen["Crate"]["state"]  # a type below inherits it
    assert "glance" not in seen["Rusty key"]  # a kind that names none shows whole
    assert s.inspect("Crate")["state"]["weight"] == 40 and "glance" not in s.inspect("Crate")
    assert {c["name"]: c for c in s.find(type="crate")}["Crate"]["glance"]
    # the host's hand reads it whole
    assert "glance" not in {c["name"]: c for c in gm.perceive(from_entity="Prisoner")["present"]}["Crate"]
    # what a crate holds is a glance too, from inside an inspect
    gm.spawn("crate", "Crate", "Inner", state=dict(STATE))
    assert s.inspect("Crate")["contents"][0]["state"] == {"description": "a plain crate", "label": "SALT"}


def test_redefining_a_schema_keeps_its_glance_and_a_secret_stays_secret():
    eng, gm, s = _yard(glance=["description", "stamp"])
    gm.define_schema("crate", extends="thing", doc="a crate, again")  # for something else: the glance stays
    assert set(_present(s)["Crate"]["state"]) == {"description", "stamp"}
    gm.patch("Crate", {"secret": ["stamp"]})
    assert set(_present(s)["Crate"]["state"]) == {"description"}
    gm.define_schema("crate", extends="thing", glance=[])
    assert _present(s)["Crate"]["state"] == {} and _present(s)["Crate"]["glance"]
    with pytest.raises(Rejected, match="list of state keys"):
        gm.define_schema("crate", extends="thing", glance="description")
