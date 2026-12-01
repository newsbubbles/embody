"""watch looks into a place next door. A hidden one is seen only by those its known_to names: one faction, or a list
of factions and bodies (a led-in outsider is added to the list), read as the engine's knows_way reads it."""

import shutil
from pathlib import Path

import pytest

from embody.cli import load_world
from embody.ops import AUTHOR, Engine, Rejected

REPO = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())

BUILD = '''
WORLD = {"id": "lane", "name": "The lane", "seed": 4, "description": "A yard and a den.", "requires": ["village"]}

def define(s):
    s.define_schema("person", extends="creature",
                    actions={"watch": {"script": "watch", "targets": "place", "scope": "exits"}})

def populate(s):
    root = s.summary()["root"]
    yard = s.spawn("place", root, "Yard")["id"]
    den = s.spawn("place", root, "Den", state={"hidden": True, "known_to": "herders"})["id"]
    s.connect(yard, den)
    s.spawn("person", yard, "Ruhl", state={"faction": "herders"})
    s.spawn("person", yard, "Pell", state={"faction": "riders"})
    s.spawn("person", yard, "Moss")
    s.spawn("person", den, "Vass")
    s.clock(run=False)
'''


def test_a_hidden_place_is_watched_by_a_faction_or_body_its_known_to_names_as_a_name_or_a_list(tmp_path):
    ws = tmp_path / "ws"
    shutil.copytree(REPO / "packs" / "village", ws / "packs" / "village",
                    ignore=shutil.ignore_patterns("tests", "__pycache__"))
    (ws / "worlds" / "lane").mkdir(parents=True)
    (ws / "worlds" / "lane" / "build.py").write_text(BUILD, encoding="utf-8")
    eng = Engine(None, workspace=ws, record=False)
    gm = eng.session("gm", capabilities=[AUTHOR])
    load_world(gm, "lane")
    seats = {}
    for name in ["Ruhl", "Pell", "Moss"]:
        seats[name] = eng.session(name.lower())
        seats[name].join("lane", name)

    def sees(name):
        try:
            return "Vass" in seats[name].act("watch", target="Den")["result"]["who"]
        except Rejected:
            return False

    assert [sees(n) for n in ["Ruhl", "Pell", "Moss"]] == [True, False, False]  # one faction, as a string
    gm.patch("Den", {"known_to": ["herders", gm.inspect("Moss")["id"]]})  # Moss was led in
    assert [sees(n) for n in ["Ruhl", "Pell", "Moss"]] == [True, False, True]
    gm.patch("Den", {"known_to": None})  # hidden, and known to nobody
    assert [sees(n) for n in ["Ruhl", "Pell", "Moss"]] == [False, False, False]
    gm.patch("Den", {"hidden": False})
    assert [sees(n) for n in ["Ruhl", "Pell", "Moss"]] == [True, True, True]
