"""What a line carries beside its words: the speaker's declared SPEECH_KEYS (how it sounds) and its `delivery`, held to
the fields a pack declares; both reach whoever hears the line, the words or only the sound. And ctx.within: what lies
within some metres on the same map, across places."""

import pytest

from embody.ops import AUTHOR, Rejected
from tests.test_ops import engine_with_two_rooms


def voiced(eng, w, words=None):
    w.set_meta({"pack_declares": {"talk": {"SPEECH_KEYS": ["sound_of"],
                                           "DELIVERY": {"emotion": "words", "intensity": "number"}}}})
    gm = eng.session("gm", capabilities=[AUTHOR])
    gm.use("two-rooms")
    gm.patch("Prisoner", {"sound_of": {"line": "a dry rasp"}, "secret": ["sound_of"]})
    if words is not None:
        gm.patch(gm.summary()["root"], {"delivery_words": words})
    return gm


def test_a_line_carries_the_speakers_declared_keys_and_its_delivery():
    eng, w, i = engine_with_two_rooms()
    voiced(eng, w)
    p = eng.session("p")
    p.join("two-rooms", "Prisoner")
    ev = p.say("let me out", delivery={"emotion": "weary", "intensity": 0.4})["event"]
    assert ev["payload"]["speaker"] == {"sound_of": {"line": "a dry rasp"}}
    assert ev["payload"]["delivery"] == {"emotion": "weary", "intensity": 0.4}
    sign = p.gesture("rattles the bars", delivery={"emotion": "angry"})["event"]
    assert sign["payload"]["speaker"]["sound_of"]["line"] == "a dry rasp" and sign["payload"]["delivery"]["emotion"] == "angry"
    # a body with no such key says its lines as before
    g = eng.session("g")
    g.join("two-rooms", "Guard")
    assert "speaker" not in g.say("quiet in there")["event"]["payload"]


def test_delivery_is_held_to_what_the_world_declares():
    eng, w, i = engine_with_two_rooms()
    p = eng.session("p")
    p.join("two-rooms", "Prisoner")
    with pytest.raises(Rejected, match="nothing of how a line is delivered"):
        p.say("hello", delivery={"emotion": "sad"})
    voiced(eng, w, words={"emotion": ["weary", "angry"]})
    with pytest.raises(Rejected, match="no field") as r:
        p.say("hello", delivery={"pitch": 2})
    assert "emotion" in r.value.hint
    with pytest.raises(Rejected, match="0 to 1"):
        p.say("hello", delivery={"intensity": 3})
    with pytest.raises(Rejected, match="one of this world's words") as r:
        p.say("hello", delivery={"emotion": "giddy"})
    assert "weary" in r.value.hint
    with pytest.raises(Rejected):
        p.say("hello", delivery="softly")
    assert w.events(kinds=["say"], limit=5) == []  # nothing said on a refusal


def test_one_who_hears_only_the_sound_still_hears_the_voice_and_the_delivery():
    eng, w, i = engine_with_two_rooms()
    gm = voiced(eng, w)
    gm.move("Guard", "Cell")
    gm.layout(frame={"units": "m"}, placements=[{"entity": "Cell", "at": [0, 0, 0], "size": [30, 30]},
                                                {"entity": "Prisoner", "at": [0, 0, 0]},
                                                {"entity": "Guard", "at": [10, 0, 0]}])
    p, g = eng.session("p"), eng.session("g")
    p.join("two-rooms", "Prisoner")
    g.join("two-rooms", "Guard")
    p.say("between us", low=True, delivery={"emotion": "weary"})
    heard = [e for e in g.history(kinds=["say"], limit=5)]
    assert heard and "text" not in heard[-1]["payload"]
    assert heard[-1]["payload"]["speaker"]["sound_of"]["line"] == "a dry rasp"
    assert heard[-1]["payload"]["delivery"] == {"emotion": "weary"}


AROUND = '''
def apply(ctx):
    return {"near": ctx.within(ctx.self, ctx.params["m"], type="creature")}
'''


def test_ctx_within_reaches_across_places_on_one_map():
    eng, w, i = engine_with_two_rooms()
    gm = eng.session("gm", capabilities=[AUTHOR])
    gm.use("two-rooms")
    gm.define_script("around", AROUND)
    gm.define_schema("ear", extends="creature", state={"playable": True},
                     actions={"listen": {"script": "around", "doc": "who is near", "params": {"m": "metres"}}})
    ear = gm.spawn("ear", "Hall", "Ear")["id"]
    gm.layout(frame={"units": "m"}, placements=[{"entity": "Cell", "at": [0, 0, 0], "radius": 4},
                                                {"entity": "Hall", "at": [20, 0, 0], "size": [12, 8]},
                                                {"entity": ear, "at": [18, 0, 0]}])
    s = eng.session("s")
    s.join("two-rooms", "Ear")
    near = s.act("listen", params={"m": 30})["result"]["near"]
    # the guard has no spot of its own: it counts at the hall's; the prisoner at the cell's, in the next place
    assert [(x["id"], x["metres"], x["bearing"], x["place"]) for x in near] == [
        (i["Guard"], 2.0, 90.0, i["Hall"]), (i["Prisoner"], 18.0, 270.0, i["Cell"])]
    assert [x["id"] for x in s.act("listen", params={"m": 10})["result"]["near"]] == [i["Guard"]]


MUFFLE = '''
def heard(ctx, line):
    if line["text"] == "boom":
        return {"default": {"text": [][1]}}
    if line["text"] == "sly":
        return {"default": {"to": "nobody"}}
    if line["text"] == "plain":
        return None
    return {"default": {"text": "(muffled)", "through": "the bars"}, "by": {line["to"]: {"text": line["text"]}} if line["to"] else {}}
'''


def test_a_hearing_script_says_what_each_hearer_reads_of_a_line():
    eng, w, i = engine_with_two_rooms()
    w.set_meta({"pack_declares": {"bars": {"HEARING": ["muffle"]}}})
    gm = eng.session("gm", capabilities=[AUTHOR])
    gm.use("two-rooms")
    gm.define_script("muffle", MUFFLE)
    gm.move("Guard", "Cell")
    p, g = eng.session("p"), eng.session("g")
    p.join("two-rooms", "Prisoner")
    g.join("two-rooms", "Guard")
    said = p.say("let me out")["event"]["payload"]
    assert said["text"] == "let me out" and "through" not in said  # the speaker reads it as said
    heard = g.history(kinds=["say"], limit=5)[-1]["payload"]
    assert heard["text"] == "(muffled)" and heard["through"] == "the bars" and "heard" not in heard
    assert g.history(kinds=["say"], text="let me out") == []  # the words are not there to find
    p.say("you there", to=i["Guard"])
    assert g.history(kinds=["say"], limit=5)[-1]["payload"]["text"] == "you there"  # its own reading for the guard
    p.say("plain")
    assert g.history(kinds=["say"], limit=5)[-1]["payload"]["text"] == "plain"
    whole = next(e for e in gm.history(kinds=["say"], limit=10) if e["payload"]["text"] == "let me out")["payload"]
    # an author reads the line as said and every reading of it
    assert whole["heard"]["default"]["text"] == "(muffled)"
    with pytest.raises(Rejected, match="may not change") as r:
        p.say("sly")
    assert r.value.code == "script_error"
    with pytest.raises(Rejected, match="muffle failed") as r:
        p.say("boom")
    assert r.value.code == "script_error"
