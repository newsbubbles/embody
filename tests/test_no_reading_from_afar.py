"""What a body reads of others is what is in reach (a flaw report, 2026-12-03): recall(about=) of someone out of reach is
who you remember, not their state as it stands now, and find's state filter is never an oracle on a secret key."""

from tests.test_grants import owner
from tests.test_ops import engine_with_two_rooms


def _jail():
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.patch("Prisoner", {"playable": True})
    gm.patch("Guard", {"post": "the vault", "orders": "watch the stair", "secret": ["post"]})
    s = eng.session("nate")
    s.join("two-rooms", "Prisoner")
    gm.link("Prisoner", "Guard", "knows", {"standing": 0})
    return eng, gm, s


def test_recall_about_someone_out_of_reach_shows_who_they_are_not_their_state():
    eng, gm, s = _jail()
    far = s.recall(about="Guard")
    assert far["about"] == {"id": far["about"]["id"], "name": "Guard", "type": far["about"]["type"], "in_reach": False}
    assert far["here"] is False
    # in reach, the card is what inspect shows (a secret stays secret)
    gm.move("Guard", "Cell")
    near = s.recall(about="Guard")["about"]
    assert near["state"]["orders"] == "watch the stair" and "post" not in near["state"] and "in_reach" not in near
    assert s.inspect("Guard")["state"]["orders"] == "watch the stair"
    # the host's hand reads it whole from anywhere
    gm.move("Guard", "Hall")
    assert gm.recall(about="Guard", entity="Prisoner")["about"]["state"]["post"] == "the vault"


def test_find_filters_only_on_keys_the_finder_may_read():
    eng, gm, s = _jail()
    gm.move("Guard", "Cell")
    assert [c["name"] for c in s.find(state={"orders": "watch the stair"})] == ["Guard"]
    assert s.find(state={"post": "the vault"}) == []  # a secret: no match, right or wrong
    assert s.find(state={"post": "the kitchen"}) == []
    assert [c["name"] for c in gm.find(state={"post": "the vault"})] == ["Guard"]
