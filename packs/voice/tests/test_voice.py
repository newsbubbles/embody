"""Voice: a body's voice rides on its own lines and signs, so whoever hears them hears how it sounded; the world's
accents bound what a voice may name; a body chooses its voice only where the world lets it and only once; a line's
delivery is legal here, in the world's words."""

import shutil
import sys
from pathlib import Path

import pytest

from embody.cli import load_world
from embody.ops import AUTHOR, Engine, Rejected

REPO = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
sys.path.insert(0, str(REPO))
from packs.voice.pack import give_voice, install_rules  # noqa: E402

BUILD = '''
WORLD = {"id": "hall", "name": "Hall", "seed": 3, "description": "One hall.", "requires": ["voice"]}

def define(s):
    s.define_schema("person", extends="voiced", state={"playable": True})
    s.define_schema("goat", extends="voiced", state={"playable": True})

def populate(s):
    root = s.summary()["root"]
    hall = s.spawn("place", root, "Great Hall")["id"]
    s.spawn("person", hall, "Ada")
    s.spawn("person", hall, "Bel")
    s.spawn("goat", hall, "Nan")
    s.clock(run=False)
'''

LOW = {"pitch": 0.3, "rhythm": 0.5, "musicality": 0.2, "accent_thickness": 0.6, "accent": "hill", "timbre": "plain",
       "line": "A low, plain voice, even-paced"}


@pytest.fixture
def hall(tmp_path):
    shutil.copytree(REPO / "packs" / "voice", tmp_path / "packs" / "voice",
                    ignore=shutil.ignore_patterns("tests", "__pycache__"))
    wd = tmp_path / "worlds" / "hall"
    wd.mkdir(parents=True)
    (wd / "build.py").write_text(BUILD, encoding="utf-8")
    eng = Engine(workspace=tmp_path, record=False)
    gm = eng.session("gm", capabilities=[AUTHOR])
    load_world(gm, "hall")
    install_rules(gm, gm.summary()["root"], accents={"hill": {"phrase": "hill speech"}, "_doc": "skipped"},
                  delivery_words={"emotion": ["weary", "glad"]})
    ada, bel = eng.session("ada"), eng.session("bel")
    ada.join("hall", "Ada")
    bel.join("hall", "Bel")
    return eng, gm, ada, bel


def ent(eng, name):
    return next(e for e in eng.world("hall").find(name=name) if e["name"] == name)


def test_a_voice_rides_on_the_bodys_own_lines_and_signs(hall):
    eng, gm, ada, bel = hall
    give_voice(gm, ent(eng, "Ada")["id"], LOW)
    line = ada.say("the gate is shut", delivery={"emotion": "weary", "intensity": 0.3})["event"]
    assert line["payload"]["speaker"]["voice"]["line"] == "A low, plain voice, even-paced"
    assert line["payload"]["delivery"] == {"emotion": "weary", "intensity": 0.3}
    heard = [e for e in bel.history(kinds=["say"], limit=5) if e["payload"].get("text") == "the gate is shut"]
    assert heard and heard[0]["payload"]["speaker"]["voice"]["accent"] == "hill"
    assert ada.gesture("points at the gate")["event"]["payload"]["speaker"]["voice"]["pitch"] == 0.3
    # the voice is the body's own secret: a look at Ada shows none of it
    card = next(c for c in bel.perceive()["present"] if c["name"] == "Ada")
    assert "voice" not in card.get("state", {})
    with pytest.raises(Rejected, match="one of this world's words"):
        ada.say("hm", delivery={"emotion": "giddy"})


def test_the_worlds_accents_bound_a_voice(hall):
    eng, gm, ada, bel = hall
    with pytest.raises(ValueError, match="no accent 'sea' here: hill"):
        give_voice(gm, ent(eng, "Bel")["id"], {**LOW, "accent": "sea"})
    with pytest.raises(ValueError, match="pitch is a number from 0 to 1"):
        give_voice(gm, ent(eng, "Bel")["id"], {**LOW, "pitch": 4})
    give_voice(gm, ent(eng, "Bel")["id"], {"line": "no accent at all", "pitch": 0.5})
    assert ent(eng, "Bel")["state"]["voice"]["line"] == "no accent at all"


def test_a_body_chooses_its_voice_once_where_the_world_lets_it(hall):
    eng, gm, ada, bel = hall
    mine = ada.act("my_voice")["result"]
    assert mine["voice"] is None and mine["can_choose"]
    with pytest.raises(Rejected, match="number from 0 to 1"):
        ada.act("choose_voice", params={"voice": {"pitch": 2}})
    ada.act("choose_voice", params={"voice": {**LOW, "line": "Quick and bright"}})
    got = ada.act("my_voice")["result"]
    assert got["voice"]["line"] == "Quick and bright" and got["accent"] == {"phrase": "hill speech"}
    with pytest.raises(Rejected, match="voice already"):
        ada.act("choose_voice", params={"voice": LOW})
    install_rules(gm, gm.summary()["root"], accents=["hill"], choose=False)
    with pytest.raises(Rejected, match="you do not choose"):
        bel.act("choose_voice", params={"voice": LOW})


def test_any_creature_has_a_voice_a_goat_too(hall):
    eng, gm, ada, bel = hall
    give_voice(gm, ent(eng, "Nan")["id"], {"pitch": 0.8, "timbre": "reedy", "line": "A high, wavering bleat"})
    nan = eng.session("nan")
    nan.join("hall", "Nan")
    ev = nan.say("maa")["event"]
    assert ev["payload"]["speaker"]["voice"]["line"] == "A high, wavering bleat"
