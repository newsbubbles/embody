"""A verb that declares its `params` takes those and no others (Nate, 2026-12-04): a key under another name was
dropped without a word, and the deed fell back to its default (a draw from the wrong store, a whole skin poured). The
refusal names the stray key and the params the verb takes; a verb that declares none is as before."""

import pytest

from embody.world import Rejected
from tests.test_grants import owner
from tests.test_ops import engine_with_two_rooms

DRAW = '''
def apply(ctx):
    ctx.emit("drew", target=ctx.actor, reach=1, src=ctx.params.get("from") or "the fullest", n=ctx.params.get("amount"))
'''


def _well():
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.define_script("draw", DRAW)
    gm.define_script("hum", "def apply(ctx):\n    ctx.emit('hummed', target=ctx.actor, reach=1, tune=ctx.params.get('tune'))\n")
    gm.define_schema("drawer", extends="creature", actions={
        "draw": {"script": "draw", "reach": "self", "params": {"from": "the store to draw from", "amount": "how many"}},
        "hum": {"script": "hum", "reach": "self"}})
    gm.spawn("drawer", "Cell", "Ada", state={"playable": True})
    s = eng.session("ada")
    s.join("two-rooms", "Ada")
    return gm, s


def test_a_key_the_verb_does_not_declare_is_refused_naming_the_ones_it_does():
    gm, s = _well()
    with pytest.raises(Rejected) as r:
        s.act("draw", params={"source": "the cask"})
    e = r.value
    assert e.code == "unknown_param" and "source" in e.reason and "from" in e.reason and "amount" in e.reason
    assert not [x for x in s.perceive()["events"] if x["kind"] == "drew"]  # nothing was done
    assert any(x["kind"] == "act_refused" for x in gm.history(kinds=["act_refused"]))
    with pytest.raises(Rejected, match="count"):
        s.act("draw", params={"from": "the cask", "count": 1})  # one stray among good ones still refuses


def test_declared_keys_pass_and_a_verb_that_declares_none_is_as_before():
    gm, s = _well()
    r = s.act("draw", params={"from": "the cask", "amount": 1})
    got = [x for x in r["events"] if x["kind"] == "drew"][-1]["payload"]
    assert got["src"] == "the cask" and got["n"] == 1
    r = s.act("hum", params={"tune": "low"})  # declares none: a key its script reads still passes
    assert [x for x in r["events"] if x["kind"] == "hummed"][-1]["payload"]["tune"] == "low"
    with pytest.raises(Rejected, match="no params"):
        s.act("hum", params={"volume": 3})  # and one nothing reads is refused, as before
    res = s.act_many([{"verb": "draw", "params": {"from": "a"}}, {"verb": "draw", "params": {"source": "b"}}])
    assert res["ok"] is False and res["failed_at"] == 1 and res["code"] == "unknown_param"
