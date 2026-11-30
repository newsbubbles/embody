"""Tongues: a line said in a tongue reaches each hearer as they know it (in full, with the words they know, or as the
tongue's sounds alone, the same every time); the speaker reads it as said; a lexicon sets real words and kin tongues
share them; a thing that understands a tongue makes it plain; a common tongue and a line in none read as written;
the voice pack's accent follows the tongue; and none of it leaks the words to someone too far off."""

import shutil
import sys
from pathlib import Path

import pytest

from embody.cli import load_world
from embody.ops import AUTHOR, Engine, Rejected

REPO = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
sys.path.insert(0, str(REPO))
from packs.tongues.pack import give_tongues, install_rules  # noqa: E402
from packs.voice.pack import give_voice, install_rules as voice_rules  # noqa: E402

BUILD = '''
WORLD = {"id": "fair", "name": "Fair", "seed": 5, "description": "A market stall in a square.",
         "requires": ["tongues", "voice"]}

def define(s):
    s.define_schema("person", extends="speaking", state={"playable": True})

def populate(s):
    root = s.summary()["root"]
    square = s.spawn("place", root, "Square")["id"]
    market = s.spawn("place", square, "Market")["id"]
    for name in ["Ada", "Bel", "Cat", "Dov"]:
        s.spawn("person", market, name)
    s.spawn("person", square, "Eli")
    s.clock(run=False)
'''

TONGUES = {
    "common": {"name": "Common", "all_know": True},
    "hill": {"name": "Hill speech", "heard_as": "a rolling, burring tongue",
             "sounds": {"onsets": ["", "b", "d", "g", "r", "th"], "vowels": ["a", "o", "u", "ai"],
                        "codas": ["", "", "r", "rn"], "letters_per_syllable": 3, "syllables": [1, 3]},
             "lexicon": {"Water": "aqa", "gate": {"as": "torr", "level": 2}}},
    "vale": {"name": "Vale speech", "kin": ["hill"], "sounds": {"onsets": ["v", "l"], "vowels": ["e", "i"]}},
}
LINE = "Bring the water to the gate."


@pytest.fixture
def fair(tmp_path):
    for pack in ("tongues", "voice"):
        shutil.copytree(REPO / "packs" / pack, tmp_path / "packs" / pack,
                        ignore=shutil.ignore_patterns("tests", "__pycache__"))
    wd = tmp_path / "worlds" / "fair"
    wd.mkdir(parents=True)
    (wd / "build.py").write_text(BUILD, encoding="utf-8")
    eng = Engine(workspace=tmp_path, record=False)
    gm = eng.session("gm", capabilities=[AUTHOR])
    load_world(gm, "fair")
    root = gm.summary()["root"]
    install_rules(gm, root, TONGUES, default="common")
    voice_rules(gm, root, delivery_words={"emotion": ["calm", "urgent"]})  # after tongues: both word lists stay
    w = eng.world("fair")
    ids = {n: next(e for e in w.find(name=n) if e["name"] == n)["id"] for n in ["Ada", "Bel", "Cat", "Dov", "Eli"]}
    give_tongues(gm, ids["Ada"], {"common": 3, "hill": 3, "vale": 3}, speaks="common")
    give_tongues(gm, ids["Bel"], {"common": 3, "hill": 3})
    give_tongues(gm, ids["Cat"], {"common": 3, "hill": {"level": 1, "words": ["bring"]}})
    give_tongues(gm, ids["Dov"], {"common": 3})
    give_tongues(gm, ids["Eli"], {"hill": 3})
    seats = {}
    for n in ids:
        seats[n] = eng.session(n.lower())
        seats[n].join("fair", n)
    return eng, gm, ids, seats


def last_line(seat):
    return [e for e in seat.history(kinds=["say"], limit=50)][-1]["payload"]


def test_each_hearer_reads_the_line_as_they_know_the_tongue(fair):
    eng, gm, ids, s = fair
    said = s["Ada"].say(LINE, delivery={"tongue": "hill"})["event"]["payload"]
    assert said["text"] == LINE and said["delivery"] == {"tongue": "hill"}  # the speaker reads it as said
    assert last_line(s["Ada"])["text"] == LINE
    bel = last_line(s["Bel"])
    assert bel["text"] == LINE and bel["in_tongue"] == {"id": "hill", "name": "Hill speech", "level": 3,
                                                        "understood": 1.0}
    dov = last_line(s["Dov"])
    assert "water" not in dov["text"].lower() and "gate" not in dov["text"].lower()
    assert "aqa" in dov["text"] and "torr" in dov["text"]  # the lexicon's real words
    assert dov["text"][0].isupper() and dov["text"].endswith(".") and dov["text"].count(" ") == 5
    assert dov["in_tongue"] == {"known": False, "sounds_like": "a rolling, burring tongue"}
    assert not dov.get("delivery")  # nor can they tell which tongue it was
    assert "heard" not in dov and "heard" not in bel
    cat = last_line(s["Cat"])  # a few words: the level-1 word and the one learned, the rest as sound
    words = cat["text"].rstrip(".").split(" ")
    assert words[0] == "Bring" and words[2] == "water" and words[5] == "torr"
    assert cat["in_tongue"]["level"] == 1 and cat["in_tongue"]["understood"] == pytest.approx(2 / 6, abs=0.01)


def test_the_same_word_sounds_the_same_every_time_to_everyone(fair):
    eng, gm, ids, s = fair
    s["Ada"].say("Bring it.", delivery={"tongue": "hill"})
    first = last_line(s["Dov"])["text"].split(" ")[0]
    eng.world("fair").step(3600)
    s["Bel"].say("bring bread", delivery={"tongue": "hill"})
    again = last_line(s["Dov"])["text"].split(" ")[0]
    assert first.lower() == again and first[0].isupper()
    # a kin tongue shares the lexicon where it has no word of its own; its own sounds make the rest
    s["Ada"].say("water", delivery={"tongue": "vale"})
    assert last_line(s["Dov"])["text"] == "aqa"


def test_a_thing_that_understands_a_tongue_makes_it_plain(fair):
    eng, gm, ids, s = fair
    gm.spawn("thing", ids["Dov"], "Ear charm", state={"understands": ["hill"]})
    s["Ada"].say(LINE, delivery={"tongue": "hill"})
    dov = last_line(s["Dov"])
    assert dov["text"] == LINE and dov["in_tongue"]["level"] == 3
    mine = {t["id"]: t for t in s["Dov"].act("my_tongues")["result"]["tongues"]}
    assert mine["hill"]["through"] == "something you carry"


def test_a_common_tongue_and_a_line_in_none_read_as_written(fair):
    eng, gm, ids, s = fair
    s["Ada"].say("plain words")
    assert last_line(s["Dov"])["text"] == "plain words"
    s["Ada"].say("still plain", delivery={"tongue": "common"})
    assert last_line(s["Dov"])["text"] == "still plain"
    with pytest.raises(Rejected, match="one of this world's words"):
        s["Ada"].say("hm", delivery={"tongue": "sea"})
    s["Ada"].say("calm now", delivery={"emotion": "calm"})  # the voice pack's words survived the tongues install


def test_speak_in_sets_the_tongue_a_line_is_in(fair):
    eng, gm, ids, s = fair
    with pytest.raises(Rejected, match="you do not know Vale speech"):
        s["Bel"].act("speak_in", params={"tongue": "vale"})
    s["Bel"].act("speak_in", params={"tongue": "hill"})
    s["Bel"].say("the gate")
    assert "torr" in last_line(s["Dov"])["text"]
    mine = s["Cat"].act("my_tongues")["result"]
    assert {t["id"]: t["how_well"] for t in mine["tongues"]} == {"common": "fluent", "hill": "a few words"}
    assert mine["speaks"] == "common"


def test_a_voice_takes_its_accent_for_the_tongue(fair):
    eng, gm, ids, s = fair
    give_voice(gm, ids["Ada"], {"pitch": 0.4, "accent": "town", "line": "A quick voice",
                                "tongue_accents": {"hill": "hill burr"}})
    s["Ada"].say(LINE, delivery={"tongue": "hill"})
    assert last_line(s["Dov"])["speaker"]["voice"]["accent"] == "hill burr"
    assert last_line(s["Bel"])["speaker"]["voice"]["accent"] == "hill burr"
    s["Ada"].say("in town speech")
    assert last_line(s["Dov"])["speaker"]["voice"]["accent"] == "town"


def test_too_far_off_hears_no_words_and_no_tongue(fair):
    eng, gm, ids, s = fair
    gm.patch("Market", {"voice_radius": 5})
    gm.layout(frame={"units": "m"}, placements=[{"entity": "Market", "at": [0, 0, 0]},
                                                {"entity": "Ada", "at": [0, 0, 0]}, {"entity": "Bel", "at": [2, 0, 0]},
                                                {"entity": "Dov", "at": [30, 0, 0]}])
    s["Ada"].say(LINE, delivery={"tongue": "hill"})
    dov = last_line(s["Dov"])
    assert dov.get("too_far") and "text" not in dov and not dov.get("delivery")
    assert last_line(s["Bel"])["text"] == LINE


def test_the_world_s_tongues_are_not_read_off_the_world(fair):
    eng, gm, ids, s = fair
    root = gm.summary()["root"]
    assert "aqa" not in str(s["Dov"].inspect(root)) and "tongue_rules" not in str(s["Dov"].inspect(root))
    s["Ada"].say(LINE, delivery={"tongue": "hill"})
    assert "aqa" in last_line(s["Dov"])["text"]  # the hearing script still reads them


def test_a_line_carried_out_of_the_place_is_read_as_known_where_it_reaches(fair):
    eng, gm, ids, s = fair
    s["Ada"].say(LINE, delivery={"tongue": "hill"}, reach=2)  # carried past the market
    assert last_line(s["Eli"])["text"] == LINE
