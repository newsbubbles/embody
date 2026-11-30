"""ctx.run_pure: code an actor supplies, run as a pure function over the data a world's verb gives it, changing
nothing (a thinking body's inner hand, Nate 2026-11-28)."""

import pytest

from embody.ops import Rejected
from tests.test_grants import owner
from tests.test_ops import engine_with_two_rooms

THINK = """
def apply(ctx):
    return ctx.run_pure(ctx.params.get("code"), [{"coins": ctx.actor.state.coins, "seen": ctx.params.get("seen")}],
                        fuel=ctx.params.get("fuel") or 20000)
"""

LEAKY = """
def apply(ctx):
    return ctx.run_pure("def main(x): return 1", [ctx.actor])
"""


def thinker():
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.define_script("think", THINK)
    gm.define_script("leaky", LEAKY)
    gm.define_schema("thinker", extends="creature", actions={
        "think": {"script": "think", "reach": "self", "params": {"code": "str", "seen": "str", "fuel": "int"}},
        "leak": {"script": "leaky", "reach": "self"}})
    gm.spawn("thinker", "Hall", "Pim", state={"playable": True, "coins": 7})
    sam = eng.session("sam")
    sam.join("two-rooms", "Pim")
    return eng, w, sam


def test_supplied_code_works_over_what_the_verb_gives_it_and_changes_nothing():
    eng, w, sam = thinker()
    code = "def main(me):\n    me['coins'] = 0\n    return [me['coins'], me.seen[::-1], sha256(me.seen)[:6]]\n"
    before = w.store.next_seq(w.id)
    out = sam.act("think", params={"code": code, "seen": "cord"})["result"]
    assert out["ok"] and out["value"][:2] == [0, "droc"]
    assert w.find(name="Pim")[0]["state"]["coins"] == 7  # its copy, never the body
    kinds = {e["kind"] for e in w.events(since=before - 1, limit=50)}
    assert not kinds & {"patched", "say", "spawned"}


@pytest.mark.parametrize("code, said", [
    ("def main(me):\n    while True:\n        pass\n", "ran out of fuel"),
    ("def main(me):\n    return main(me)\n", "too deep"),
    ("def helper():\n    return 1\n", "defines no main"),
    ("def main(me):\n    return main\n", "not plain data"),
    ("def main(me):\n    return 'x' * 9000 + 'y' * 9000 + 'z' * 9000\n", "longer than"),
    ("import os\n", "not allowed"),
    ("", "empty"),
])
def test_supplied_code_that_fails_comes_back_as_a_reason_the_verb_can_tell(code, said):
    eng, w, sam = thinker()
    out = sam.act("think", params={"code": code, "seen": "x"})["result"]
    assert out["ok"] is False and said in out["reason"].lower() + " " + (out["hint"] or "").lower()


def test_nothing_of_the_world_crosses_into_supplied_code():
    eng, w, sam = thinker()
    with pytest.raises(Rejected) as e:
        sam.act("leak")
    assert "plain data" in e.value.reason and "never a view" in e.value.hint


def test_supplied_fuel_is_capped_a_call():
    eng, w, sam = thinker()
    spin = "def main(me):\n    n = 0\n    for i in range(60000):\n        n += 1\n    return n\n"
    out = sam.act("think", params={"code": spin, "seen": "x", "fuel": 10 ** 9})["result"]
    assert out["ok"] is False and "fuel" in out["reason"]


def test_one_run_of_a_verb_spends_at_most_its_run_budget_on_supplied_code():
    eng, w, sam = thinker()
    owner(eng).define_script("think", """
def apply(ctx):
    spin = chr(10).join(["def main():", "    n = 0", "    while True:", "        n += 1", ""])
    return [ctx.run_pure(spin, fuel=50000)["reason"] for i in range(5)]
""")
    said = sam.act("think", params={"code": "x", "seen": "x"})["result"]
    assert said[:4] == ["script ran out of fuel"] * 4 and "spent all 200000" in said[4]


def test_supplied_code_says_the_fuel_it_used_so_a_world_can_grade_a_lean_program():
    eng, w, sam = thinker()
    lean = sam.act("think", params={"code": "def main(me):\n    return me.seen.isupper()\n", "seen": "ROOF"})["result"]
    loop = "def main(me):\n    n = 0\n    for c in me.seen:\n        n += c.islower()\n    return n\n"
    long = sam.act("think", params={"code": loop, "seen": "a" * 200})["result"]
    assert lean["ok"] and lean["value"] is True and long["ok"] and long["value"] == 200
    assert 0 < lean["fuel"] < long["fuel"] <= 20000
    spun = sam.act("think", params={"code": "def main(me):\n    while True:\n        pass\n", "seen": "x",
                                    "fuel": 3000})["result"]
    assert spun["ok"] is False and spun["fuel"] == 3000


def bystander(eng):
    gm = owner(eng)
    gm.define_script("bid", "def apply(ctx):\n    return ctx.params.get('amount')\n")
    gm.define_schema("bidder", extends="thinker", actions={
        "bid": {"script": "bid", "reach": "self", "params": {"amount": "int", "lot": "str"}, "secret_params": ["amount"]},
        "shout_bid": {"script": "bid", "reach": "self", "params": {"amount": "int"}, "secret_params": True}})
    gm.spawn("bidder", "Hall", "Bo", state={"playable": True, "coins": 1})
    bo = eng.session("bo")
    bo.join("two-rooms", "Bo")
    return bo


def acts(seat, verb):
    return [e["payload"] for e in seat.history(kinds=["act"], limit=50) if e["payload"]["verb"] == verb]


def test_code_the_doer_supplied_is_theirs_the_room_sees_the_deed_not_the_program():
    eng, w, sam = thinker()
    bo = bystander(eng)
    code = "def main(me):\n    return 41 + 1\n"
    sam.act("think", params={"code": code, "seen": "the tide"})
    theirs = acts(bo, "think")[-1]
    assert theirs["params"] == {"seen": "the tide"} and theirs["kept"] == ["code"]
    assert acts(sam, "think")[-1]["params"]["code"] == code  # the doer reads it all
    stored = [e["payload"] for e in w.events(kinds=["act"], limit=50) if e["payload"]["verb"] == "think"]
    assert stored[-1]["params"]["code"] == code  # the record keeps it, for rules and authors


def test_a_verb_names_the_params_only_its_doer_reads():
    eng, w, sam = thinker()
    bo = bystander(eng)
    sam_bo = eng.session("cal")
    owner(eng).spawn("bidder", "Hall", "Cal", state={"playable": True, "coins": 1})
    sam_bo.join("two-rooms", "Cal")
    sam_bo.act("bid", params={"amount": 40, "lot": "the blue jar"})
    sam_bo.act("shout_bid", params={"amount": 9})
    assert acts(bo, "bid")[-1]["params"] == {"lot": "the blue jar"}
    assert acts(bo, "shout_bid")[-1]["params"] == {}
    assert acts(sam_bo, "bid")[-1]["params"] == {"amount": 40, "lot": "the blue jar"}


def test_a_verb_queues_its_doer_s_own_next_deed_and_a_refusal_comes_back_to_the_body():
    eng, w, sam = thinker()
    gm = owner(eng)
    gm.define_script("plan_ahead", "def apply(ctx):\n    return ctx.later(60, ctx.params.get('then'))\n")
    gm.define_script("rested", "def apply(ctx):\n    ctx.patch(ctx.actor, {'rested': True})\n")
    gm.define_script("rule_later", "def apply(ctx):\n    ctx.later(5, 'rest')\n")
    gm.define_schema("planner", extends="thinker", actions={
        "plan_ahead": {"script": "plan_ahead", "reach": "self", "params": {"then": "str"}},
        "rest": {"script": "rested", "reach": "self"}})
    gm.spawn("planner", "Hall", "Ida", state={"playable": True})
    ida = eng.session("ida")
    ida.join("two-rooms", "Ida")
    ida.act("plan_ahead", params={"then": "rest"})
    w.step(30)
    assert not w.find(name="Ida")[0]["state"].get("rested")
    w.step(40)  # held by a seat, all the same: the deed is her own
    assert w.find(name="Ida")[0]["state"]["rested"] is True
    ida.act("plan_ahead", params={"then": "fly"})
    w.step(70)
    refused = [e["payload"] for e in ida.history(kinds=["deed_refused"], limit=10)]
    assert refused and refused[-1]["verb"] == "fly" and refused[-1]["reason"]
    s = w.script("rule_later")
    from embody.world import Ctx
    ctx = Ctx(w, actor=w.find(name="Ida")[0]["id"], target=None, owner=None, params=None, event=None, verb=None,
              caused_by=None, seed=1)
    with pytest.raises(Rejected) as e:
        ctx.run(s, "apply", [ctx], fuel=1000)  # a rule (no chosen verb) queues no deed of anyone's
    assert "doer's own next deed" in e.value.reason
