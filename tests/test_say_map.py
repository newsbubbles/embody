"""A say map: patterns a world declares that turn back a spoken line from the seats it names, with the world's reason,
or let it through with a note; the seats it does not name (a guest's, a player's) are never turned back."""

import pytest

from embody.ops import Rejected
from tests.test_grants import owner
from tests.test_ops import engine_with_two_rooms

MAP = {
    # the host's own hands voicing anyone (say_as), and the seats the world gave its keeper part
    "applies_to": {"roles": ["owner", "author", "narrator"], "parts": ["keeper"]},
    "max_rejects": 2,
    "rules": [
        {"id": "owning", "pattern": r"\bthat'?s on me\b", "level": "reject",
         "reason": "people here do not talk of owning things; say what you will do"},
        {"id": "frame", "pattern": r"\bit'?s not \w+, it'?s\b", "level": "note", "reason": "say what it is"},
        {"id": "very", "pattern": r"\bvery\b", "min_hits": 2, "level": "reject", "reason": "one very is plenty",
         "unless": {"trade": ["crier", "bard"]}},
    ],
}


@pytest.fixture
def hall():
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.patch("Guard", {"playable": True})
    gm.spawn("creature", "Hall", "Wren", state={"playable": True})
    gm.spawn("creature", "Hall", "Pim", state={"playable": True})
    gm.patch(w.root_id, {"say_map": MAP})
    keeper = eng.session_for_token(gm.invite("mind", entity="Guard", label="keeper", parts=["keeper"])["token"])
    keeper.join()
    guest = eng.session_for_token(gm.invite("mind", entity="Wren", label="guest harness")["token"])
    guest.join()
    pim = eng.session("pim")
    pim.join("two-rooms", "Pim")
    return eng, w, gm, keeper, guest, pim


def lines(seat):
    return [e["payload"].get("text") for e in seat.history(kinds=["say"], limit=50)]


def test_a_reject_rule_turns_the_line_back_with_the_world_s_reason_and_nobody_hears_it(hall):
    eng, w, gm, keeper, guest, pim = hall
    before = w.store.next_seq(w.id)
    with pytest.raises(Rejected) as r:
        keeper.say("Sorry, That's on me.")
    assert r.value.code == "say_map" and "owning" in r.value.reason and '"That\'s on me"' in r.value.reason
    assert "say what you will do" in r.value.reason and "own words" in r.value.hint
    assert w.store.next_seq(w.id) == before  # no event at all
    assert "Sorry, That's on me." not in lines(pim)
    keeper.say("I will mend the gate by dark.")
    assert "I will mend the gate by dark." in lines(pim)


def test_a_note_rule_lets_the_line_through_and_tells_the_speaker(hall):
    eng, w, gm, keeper, guest, pim = hall
    out = keeper.say("It's not rust, it's blood.")
    assert out["say_map"] == [{"rule": "frame", "level": "note", "matched": ["It's not rust, it's"],
                               "reason": "say what it is"}]
    assert "It's not rust, it's blood." in lines(pim)
    assert "say_map" not in pim.history(kinds=["say"], limit=1)[-1]["payload"]


def test_min_hits_and_unless(hall):
    eng, w, gm, keeper, guest, pim = hall
    assert "say_map" not in keeper.say("A very cold night.")
    with pytest.raises(Rejected, match="one very is plenty"):
        keeper.say("A very, very cold night.")
    gm.patch("Guard", {"trade": "crier"})
    keeper.say("A very, very cold night.")


def test_rejects_in_a_row_are_bounded_so_a_seat_is_never_stuck(hall):
    eng, w, gm, keeper, guest, pim = hall
    for _ in range(2):
        with pytest.raises(Rejected):
            keeper.say("that's on me")
    out = keeper.say("that's on me")
    assert out["say_map"][0]["rule"] == "owning" and out["say_map"][0]["let_through"]
    with pytest.raises(Rejected):  # the count starts again after a line is said
        keeper.say("that's on me")


def test_seats_the_map_does_not_name_are_never_turned_back(hall):
    eng, w, gm, keeper, guest, pim = hall
    assert "say_map" not in guest.say("That's on me, it's not you, it's me.")  # a mind without the world's part
    assert "say_map" not in pim.say("That's on me.")  # a player
    with pytest.raises(Rejected, match="owning"):
        gm.say_as("Guard", "that's on me")  # the narrator voicing the world's own keeper, named by its role


def test_the_map_is_checked_when_written_and_kept_from_the_seats(hall):
    eng, w, gm, keeper, guest, pim = hall
    with pytest.raises(Rejected, match="does not compile"):
        gm.patch(w.root_id, {"say_map": {"rules": [{"id": "x", "pattern": "(", "reason": "r"}]}})
    with pytest.raises(Rejected, match="applies_to"):
        gm.patch(w.root_id, {"say_map": {"rules": []}}, replace=True)
    with pytest.raises(Rejected, match="no role 'minds'"):
        gm.patch(w.root_id, {"say_map": {"applies_to": {"roles": ["minds"]}}})
    for seat in (keeper, pim):
        assert "say_map" not in str(seat.inspect(w.root_id))
