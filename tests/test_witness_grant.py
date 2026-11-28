"""A grant that watches through one body (an observer with limits.as): a camera, a spectator, a parent at a child's
seat. It reads what that body perceives wherever it goes, as the body itself reads it, never the body's notes, goals,
brief or memory and nothing hidden from it, and writes nothing."""

import pytest

from embody.world import Rejected
from tests.test_grants import owner
from tests.test_ops import engine_with_two_rooms


def witness(eng, body="Prisoner"):
    gm = owner(eng)
    gm.spawn("thing", "Cell", "Loose stone", state={"hidden": True})
    gm.patch(body, {"brief": "You were jailed for a theft you did not do.", "secret": ["alias"], "alias": "the Fox"})
    gm.remember("the key is under the loose stone", entity=body)
    gm.intend("get out before the guard changes", entity=body)
    inv = gm.invite("observer", label="the camera", limits={"as": body})
    s = eng.session_for_token(inv["token"])
    s.use("two-rooms")
    return gm, s, inv


def test_it_perceives_as_the_body_without_its_notes_goals_brief_or_memory():
    eng, w, i = engine_with_two_rooms()
    gm, s, inv = witness(eng)
    assert "watches through Prisoner" in inv["page"]
    seat = eng.session("nate")
    seat.join("two-rooms", "Prisoner")
    seat.perceive()
    before = w.principal("nate")["cursor_seq"]
    b = s.perceive()
    assert b["you"]["id"] == i["Prisoner"] and b["here"]["name"] == "Cell"
    assert "goals" not in b
    assert not {"memory", "brief", "goals", "policy", "cooldowns", "idle_orders"} & set(b["you"]["state"])
    assert b["you"]["state"]["alias"] == "the Fox"  # the body knows its own secrets; a host's are the host's
    assert "Loose stone" not in {c["name"] for c in b["present"]}  # nothing the body does not see
    kinds = {e["kind"] for e in s.perceive(cursor=0)["events"]}
    assert not kinds & {"remembered", "intended", "patched", "embodied", "released"}
    assert w.principal("nate")["cursor_seq"] == before  # watching moves nobody's "since I last looked"
    assert all(c.get("embodied_by") in (None, "someone") for c in [b["you"], *b["present"]])
    with pytest.raises(Rejected, match="watches through Prisoner alone"):
        s.perceive(from_entity="Guard")
    assert s.perceive(from_entity="Prisoner")["you"]["id"] == i["Prisoner"]


def test_it_follows_the_body_and_hears_what_reaches_it():
    eng, w, i = engine_with_two_rooms()
    gm, s, inv = witness(eng)
    c0 = s.wait(timeout=0)["cursor"]
    gm.say_as("Guard", "Quiet in there.")  # in the hall: the prisoner does not hear it
    seat = eng.session("nate")
    seat.join("two-rooms", "Prisoner")
    seat.act_many([{"verb": "take", "target": "Rusty key"}, {"verb": "unlock", "target": "Iron door"},
                   {"verb": "open", "target": "Iron door"}, {"verb": "go", "target": "Hall"}])
    assert s.perceive()["here"]["name"] == "Hall"  # the grant follows the body, no limit on where
    gm.say_as("Guard", "Back in your cell.")
    gm.remember("he lies about the key", entity="Prisoner")
    feed = s.wait(since=c0, timeout=0)
    said = [e for e in feed["events"] if e["kind"] == "say"]
    assert [e["payload"]["text"] for e in said] == ["Back in your cell."]
    assert not {e["kind"] for e in feed["events"]} & {"remembered", "intended", "patched"}
    assert s.wait(since=feed["cursor"], timeout=0)["events"] == []
    with pytest.raises(Rejected, match="feed of what reaches its body"):
        s.wait(until="True")
    log = s.history(limit=200)
    assert any(e["kind"] == "say" for e in log)
    assert not {e["kind"] for e in log} & {"remembered", "intended", "patched"}
    with pytest.raises(Rejected, match="watches through Prisoner alone"):
        s.history(touching="Guard")


def test_it_writes_nothing_and_is_shown_only_what_it_may_call():
    from embody.ops import OPS, _WITNESS_OPS, call
    eng, w, i = engine_with_two_rooms()
    gm, s, inv = witness(eng)
    shown = {op for op in OPS if s.may(op)}
    assert shown == {op for op in _WITNESS_OPS if op in OPS} and "perceive" in shown and "wait" in shown
    for op in set(OPS) - shown:
        assert "watches through one body" in call(s, op)["reason"], op
    assert not s._privileged() and not s._reader()
    with pytest.raises(Rejected, match="as=<entity> alone"):
        gm.invite("observer", limits={"as": "Prisoner", "under": "Cell"})


def test_a_body_gone_says_so():
    eng, w, i = engine_with_two_rooms()
    gm, s, inv = witness(eng)
    gm.destroy("Prisoner")
    with pytest.raises(Rejected, match="is gone from the world") as e:
        s.perceive()
    assert e.value.code == "body_gone"
