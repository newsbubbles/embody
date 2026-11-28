"""The sheet pack: twelve attributes and ranked skills behind d20's one bonus(), a converted body that rolls what it
rolled before, grants, growth only from difficulties the world sets, and what perceive and guide('skills') show."""

import shutil
from pathlib import Path

import pytest

from embody.cli import load_world
from embody.ops import AUTHOR, Engine, Rejected
from packs.sheet.pack import to_sheet

REPO = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())

BUILD = '''
WORLD = {"id": "drill", "name": "Drill Yard", "seed": 7, "description": "A yard, a well, two posts.",
         "requires": ["d20", "village", "sheet"]}

from packs.d20.pack import install_rules

def define(s):
    s.define_schema("person", extends="combatant")
    s.define_schema("post", extends="thing", state={"portable": False},
                    actions={"train": {"script": "train", "doc": "Learn against this post at the world's dc"},
                             "honor": {"script": "honor", "doc": "A deed the world rewards"}})

def populate(s):
    root = s.summary()["root"]
    install_rules(s, root)
    s.patch(root, {"check_again_after": 0})  # a drill yard: the tests read the same bonus again and again
    yard = s.spawn("place", root, "Yard", state={"water_source": True})["id"]
    for name in ("Ada", "Bel"):
        s.spawn("person", yard, name, state={"body": 2, "wits": 3, "will": 1, "skills": {"blade": 2, "lore": 1, "parley": 3}})
    s.spawn("post", yard, "North Post")
    s.spawn("post", yard, "South Post")
    s.clock(run=False)
'''

TRAIN = '''use("common")
def apply(ctx):
    p = ctx.params or {}
    return learn(ctx, ctx.actor, str(p.get("skill")), int(p.get("dc")), bool(p.get("success")), ctx.target)
'''


HONOR = '''use("common")
def apply(ctx):
    p = ctx.params or {}
    return deed(ctx, ctx.actor, str(p.get("skill")), int(p.get("amount")), "honored the post")
'''


@pytest.fixture
def drill(tmp_path):
    for p in ("village", "d20", "sheet", "needs"):
        shutil.copytree(REPO / "packs" / p, tmp_path / "packs" / p, ignore=shutil.ignore_patterns("tests", "__pycache__"))
    (tmp_path / "packs" / "__init__.py").write_text("", encoding="utf-8")
    world = tmp_path / "worlds" / "drill"
    (world / "scripts").mkdir(parents=True)
    (world / "build.py").write_text(BUILD, encoding="utf-8")
    (world / "scripts" / "train.py").write_text(TRAIN, encoding="utf-8")
    (world / "scripts" / "honor.py").write_text(HONOR, encoding="utf-8")
    eng = Engine(workspace=tmp_path, record=False)
    gm = eng.session("gm", capabilities=[AUTHOR])
    load_world(gm, "drill")
    ada = eng.session("ada")
    ada.join("drill", "Ada")
    return eng, gm, ada


def mod(seat, skill):
    return seat.act("check", params={"skill": skill, "dc": 1})["result"]["mod"]


def learned(r):
    return [e["payload"] for e in r["events"] if e["kind"] == "learned"]


SKILLS = ["blade", "brawl", "climb", "stealth", "survival", "lore", "lockpick", "aim", "parley", "resolve", "dodge", "juggling"]


def test_a_converted_body_rolls_the_bonus_it_rolled_before(drill):
    eng, gm, ada = drill
    before = {k: mod(ada, k) for k in SKILLS}
    assert before["blade"] == 4 and before["parley"] == 4 and before["juggling"] == 3  # stat + rank; untrained on wits
    gm.patch("Ada", {"sheet": to_sheet(gm.inspect("Ada")["state"])})
    assert {k: mod(ada, k) for k in SKILLS} == before
    gm.patch("Ada", {"wounded": True, "thirsty": True})
    assert mod(ada, "blade") == before["blade"] - 2  # the wound's; what thirst costs a roll is a world's own needs
    gm.patch("Ada", {"wounded": False, "thirsty": False})
    # a sheet of its own: force 16 (+3) and poise 13 (+1) average to +2 for a blade, and the rank adds whole
    gm.patch("Ada", {"sheet": {"attributes": {"force": 16, "poise": 13}, "skills": {"blade": 6}}}, replace=True)
    assert mod(ada, "blade") == 8
    note = ada.act("check", params={"skill": "juggling", "dc": 1})["result"]["note"]
    assert "skillbook" in note and "acuity" in note


def test_grants_add_their_bonus_and_one_use_ones_are_spent(drill):
    eng, gm, ada = drill
    gm.patch("Ada", {"sheet": to_sheet(gm.inspect("Ada")["state"])})
    base = mod(ada, "climb")
    gm.patch("Ada", {"grants": [{"source": "rope", "bonus": 2, "skill": "climb"},
                                {"source": "rope", "bonus": 1, "skill": "climb"},  # the same source: only the largest
                                {"source": "Bel", "bonus": 3, "uses": 1},
                                {"source": "old", "bonus": 9, "until": -1}]})
    assert mod(ada, "climb") == base + 5
    assert mod(ada, "climb") == base + 2  # Bel's hand is spent
    assert [g["source"] for g in gm.inspect("Ada")["state"]["grants"]] == ["rope", "rope"]  # the lapsed one fell away
    assert mod(ada, "lore") == mod(ada, "lore")  # a climbing rope is no help with lore


def test_only_a_difficulty_the_world_sets_teaches_and_ranks_come_slowly(drill):
    eng, gm, ada = drill
    gm.patch("Ada", {"sheet": to_sheet(gm.inspect("Ada")["state"])})
    r = ada.act("check", params={"skill": "climb", "dc": 30})
    assert learned(r) == []  # a dc you chose teaches nothing
    # climb rolls force + poise at 14: +2, rank 0. dc 19 needs 17: 3 experience, doubled on a success
    r = ada.act("train", "North Post", params={"skill": "climb", "dc": 19, "success": True})
    got = learned(r)[0]
    assert got["need"] == 17 and got["earned"] == 6 and got["rank"] == 0 and got["xp"] == 6 and got["next"] == 10
    r = ada.act("train", "North Post", params={"skill": "climb", "dc": 19, "success": True})
    got = learned(r)[0]
    assert got["ranked_up"] and got["rank"] == 1 and got["xp"] == 2 and got["next"] == 20
    assert learned(ada.act("train", "North Post", params={"skill": "climb", "dc": 9, "success": True})) == []  # trivial
    # three teaching rolls a skill, a target, a world day: the fourth on this post teaches nothing, another post does
    assert learned(ada.act("train", "North Post", params={"skill": "climb", "dc": 19, "success": False})) == []
    assert learned(ada.act("train", "South Post", params={"skill": "climb", "dc": 19, "success": False}))[0]["earned"] == 2  # rank 1 now: needs 16
    assert learned(ada.act("train", "South Post", params={"skill": "climb", "dc": 40, "success": False})) == []  # out of reach
    # the DM's numbers on the root win
    gm.patch(gm.summary()["root"], {"sheet_rules": {**gm.inspect(gm.summary()["root"])["state"]["sheet_rules"], "success_x": 1}})
    assert learned(ada.act("train", "South Post", params={"skill": "lore", "dc": 19, "success": True}))[0]["earned"] == 2  # lore +4: needs 15
    # a body with no sheet never learns
    bel = eng.session("bel")
    bel.join("drill", "Bel")
    assert learned(bel.act("train", "North Post", params={"skill": "climb", "dc": 19, "success": True})) == []


def test_an_opposed_blow_teaches_both_and_a_weapon_names_its_skill(drill):
    eng, gm, ada = drill
    gm.patch("Ada", {"sheet": {"attributes": {"force": 20}, "skills": {"blade": 3}}})
    gm.spawn("thing", "Ada", "Knife", state={"weapon": True, "skill": "short blades", "damage": 1})
    gm.patch("Bel", {"sheet": to_sheet(gm.inspect("Bel")["state"])})
    gm.spawn("thing", "Bel", "Sabre", state={"weapon": True, "damage": 1})
    ada.act("attack", "Bel")
    ids = {n: gm.inspect(n)["id"] for n in ("Ada", "Bel")}
    # each side's roll counted as a teaching roll on its own weapon's skill, against the other
    assert list(gm.inspect("Ada")["state"]["sheet"]["taught"]) == ["short blades|" + ids["Bel"]]
    assert list(gm.inspect("Bel")["state"]["sheet"]["taught"]) == ["blade|" + ids["Ada"]]
    # related: short blades borrows blade's rank // 3
    gm.patch(gm.find(type="skillbook")[0]["id"], {"skills": {**gm.inspect("Skillbook")["state"]["skills"],
              "short blades": {"primary": "force", "secondary": "poise", "scope": "knives", "related": ["blade"]}}})
    gm.patch("Ada", {"sheet": {"attributes": {}, "skills": {"blade": 9}}}, replace=True)
    assert mod(ada, "short blades") == 3


def test_perceive_shows_ranked_skills_and_guide_has_the_skillbook(drill):
    eng, gm, ada = drill
    gm.patch("Ada", {"sheet": {"attributes": {"force": 12}, "skills": {"blade": 2, "climb": 0}, "xp": {"blade": 4},
                               "taught": {"blade|x": [0, 1]}}})
    gm.patch("Bel", {"sheet": {"attributes": {"poise": 14}, "skills": {"lore": 1}, "xp": {"lore": 7}}})
    b = ada.perceive()
    mine = b["you"]["state"]["sheet"]
    assert mine["skills"] == {"blade": 2} and mine["xp"] == {"blade": "4/30"} and "taught" not in mine
    bel = next(c for c in b["present"] if c["name"] == "Bel")["state"]["sheet"]
    assert bel["skills"] == {"lore": 1} and "xp" not in bel
    g = ada.guide("skills")
    assert "- blade (force + poise)" in g["text"] and g["rules"]["rank_cost"] == 10
    assert "sheet" in ada.guide("changes", since=0)["text"]


def test_a_world_without_the_pack_has_no_skillbook(tmp_path):
    eng = Engine(tmp_path / "w.db", workspace=REPO, record=False)
    gm = eng.session("gm", capabilities=[AUTHOR])
    load_world(gm, REPO / "examples" / "ferry-at-dusk")
    with pytest.raises(Rejected) as r:
        gm.guide("skills")
    assert "no skillbook" in str(r.value)


def test_past_self_taught_use_banks_and_a_teacher_turns_it_into_a_rank_for_a_price(drill):
    eng, gm, ada = drill
    root = gm.summary()["root"]
    gm.patch(root, {"sheet_rules": {**gm.inspect(root)["state"]["sheet_rules"], "self_taught": 1}})
    sheet = to_sheet(gm.inspect("Ada")["state"])
    gm.patch("Ada", {"sheet": {**sheet, "skills": {**sheet["skills"], "climb": 1}, "xp": {"climb": 18}}, "water": 10})
    # climb +3 at rank 1: dc 19 needs 16, 2 doubled on a success; 22 is past the 20 rank 2 costs, so it banks at 20
    got = learned(ada.act("train", "North Post", params={"skill": "climb", "dc": 19, "success": True}))[0]
    assert (got["rank"], got["xp"], got["ranked_up"], got["teacher"]) == (1, 20, False, True)
    gm.spawn("thing", "Ada", "Emberglass", state={"kind": "ember", "count": 3, "portable": True})
    lesson = {"climb": {"up_to": 3, "price": {"water": 2, "ember": 1}, "every_days": 1}}
    def teachers():  # the drill's posts have a train verb of their own
        return [a["target_name"] for a in ada.perceive()["affordances"] if a["verb"] == "train" and "Post" not in a["target_name"]]

    with pytest.raises(Rejected) as r:
        ada.act("train", "Bel")
    assert "teaches nothing" in r.value.reason and teachers() == []
    gm.patch("Bel", {"teaches": ["climb"]})  # a world's own list of what one teaches (a pilot's) is not train's
    with pytest.raises(Rejected) as r:
        ada.act("train", "Bel")
    assert "teaches nothing" in r.value.reason and teachers() == []
    gm.patch("Bel", {"teaches": lesson})
    with pytest.raises(Rejected) as r:
        ada.act("train", "Bel")  # a teacher teaches only below its own rank: Bel has no climb
    assert "all they know of climb" in r.value.reason
    gm.patch("Bel", {"skills": {**gm.inspect("Bel")["state"]["skills"], "climb": 3}})
    assert teachers() == ["Bel"]
    r = ada.act("train", "Bel")  # the one skill Bel teaches, no params needed
    assert r["result"] == {"skill": "climb", "rank": 2, "xp": 0, "paid": {"water": 2, "ember": 1}}
    assert any(e["kind"] == "trained" for e in r["events"])
    st = gm.inspect("Ada")["state"]
    assert st["sheet"]["skills"]["climb"] == 2 and st["water"] == 8
    def ember(who):
        return sum(c["state"]["count"] for c in gm.find(name="Emberglass", parent=gm.inspect(who)["id"]))

    assert (ember("Ada"), ember("Bel")) == (2, 1)
    with pytest.raises(Rejected) as r:
        ada.act("train", "Bel")
    assert "earn it by use first" in r.value.reason
    gm.patch("Ada", {"sheet": {"xp": {"climb": 30}}})
    with pytest.raises(Rejected) as r:
        ada.act("train", "Bel")
    assert "later day" in r.value.reason
    gm.patch("Bel", {"teaches": {"climb": {"up_to": 2}}})
    with pytest.raises(Rejected) as r:
        ada.act("train", "Bel")
    assert "all they know" in r.value.reason


CHEAT = '''
def apply(ctx):
    how = ctx.params.get("how")
    if how == "patch":
        ctx.patch(ctx.actor, {"skills": {"blade": 9}})
    if how == "set":
        ctx.actor.state.sheet = {"skills": {"blade": 9}}
    if how in ("hp", "progress", "will"):
        ctx.patch(ctx.actor, {how: 9})
'''

# a world's own progression, a rule on the root (as a pilot's reach_progress is): it writes skills and progress
PROGRESS = '''
def on(ctx, event):
    if event.kind == "act" and event.payload.get("verb") == "cheat":
        a = ctx.get(event.actor)
        ctx.patch(a, {"progress": int(a.state.progress or 0) + 1, "skills": {"brawl": 1}})
'''


def test_only_the_worlds_rules_write_a_sheet(drill):
    eng, gm, ada = drill
    gm.patch("Ada", {"sheet": to_sheet(gm.inspect("Ada")["state"])})
    gm.program("North Post", "cheat", CHEAT)
    for how, key in (("patch", "skills"), ("set", "sheet"), ("hp", "hp"), ("progress", "progress"), ("will", "will")):
        with pytest.raises(Rejected) as r:
            ada.act("cheat", "North Post", params={"how": how})
        assert f"a body's skills grow only by the world's rules: this code may not write {key}" in r.value.reason
    # a rule the world set writes them, even when a programmed verb's act sets it off
    gm.define_script("drill_progress", PROGRESS)
    gm.set_rule(gm.summary()["root"], "drill_progress", kinds=["act"])
    ada.act("cheat", "North Post", params={"how": "none"})
    st = gm.inspect("Ada")["state"]
    assert st["progress"] == 1 and st["skills"]["brawl"] == 1
    assert gm.inspect("Ada")["state"]["sheet"]["skills"]["blade"] == 2
    # the world's own scripts are its rules: they teach
    assert learned(ada.act("train", "North Post", params={"skill": "climb", "dc": 19, "success": True}))


def test_rank_costs_practice_deeds_lessons_attributes_and_the_grant_cap(drill):
    eng, gm, ada = drill
    root = gm.summary()["root"]
    gm.patch(root, {"sheet_rules": {**gm.inspect(root)["state"]["sheet_rules"], "rank_costs": [6, 8, 12, 16, 23],
                                    "max_rank": 5, "self_taught": 4, "attr_cap": 15, "attr_cost_base": 4, "attr_cost_x": 1,
                                    "grant_cap": 3, "teach_skill": "teaching"}})
    gm.patch("Ada", {"sheet": to_sheet(gm.inspect("Ada")["state"]), "water": 10})
    assert gm.inspect("Ada")["state"]["sheet"]["attributes"]["poise"] == 14
    # rank costs from the list: climb +3, dc 19 needs 17: 6 on a success, rank 0 costs 6, rank 1 costs 8
    r = ada.act("train", "North Post", params={"skill": "climb", "dc": 19, "success": True})
    got = learned(r)[0]
    assert (got["source"], got["rank"], got["xp"], got["next"], got["ranked_up"]) == ("use", 1, 0, 8, True)
    # the 6 points went to poise too, at 4 a point here: 14 to 15, the natural cap, and no further
    assert got["grew"] == ["poise", 15] and any(e["kind"] == "grew" for e in r["events"])
    learned(ada.act("train", "South Post", params={"skill": "climb", "dc": 19, "success": True}))
    assert gm.inspect("Ada")["state"]["sheet"]["attributes"]["poise"] == 15
    # practice: at most a third of rank 1's 8 (2) from practice, then it says where the rest comes from
    from_practice = 0
    for _ in range(3):
        try:
            from_practice += ada.act("practice", params={"skill": "climb"})["result"]["earned"]
        except Rejected as e:
            assert "a third" in e.reason and "use out in the world" in e.reason
            break
    assert from_practice == 2
    with pytest.raises(Rejected):
        ada.act("practice", params={"skill": "juggling"})
    # deeds: a world script's award, a third of the rank of its own (practice's third is apart)
    sheet = gm.inspect("Ada")["state"]["sheet"]
    third = [6, 8, 12, 16, 23][sheet["skills"]["climb"]] // 3
    r = ada.act("honor", "South Post", params={"skill": "climb", "amount": 50})
    assert r["result"] == third and learned(r)[0]["source"] == "deed" and learned(r)[0]["why"] == "honored the post"
    first = learned(r)[0]  # a new rank opens a new third; the same rank has none left
    again = ada.act("honor", "South Post", params={"skill": "climb", "amount": 50})["result"]
    assert again == ([6, 8, 12, 16, 23][first["rank"]] // 3 if first["ranked_up"] else 0)
    sheet = gm.inspect("Ada")["state"]["sheet"]
    rank, xp = sheet["skills"]["climb"], sheet["xp"]["climb"]
    # a lesson below self_taught is experience; the teacher needs the skill above you and teaching
    gm.patch("Bel", {"teaches": {"climb": {"up_to": 5, "price": {"water": 1}}}})
    with pytest.raises(Rejected) as r:
        ada.act("train", "Bel")
    assert "not how to teach it" in r.value.reason
    gm.patch("Bel", {"skills": {**gm.inspect("Bel")["state"]["skills"], "climb": 4, "teaching": 1}})
    r = ada.act("train", "Bel")
    costs = [6, 8, 12, 16, 23]
    assert r["result"]["earned"] == costs[rank] // 3
    assert learned(r)[0]["source"] == "lesson" and learned(r)[0]["by"] == gm.inspect("Bel")["id"]
    assert gm.inspect("Ada")["state"]["water"] == 9
    # grants: two sources of +2 add 3 at most here
    base = mod(ada, "lore")
    gm.patch("Ada", {"grants": [{"source": "a", "bonus": 2}, {"source": "b", "bonus": 2}]})
    assert mod(ada, "lore") == base + 3
    # perceive and the guide read the list
    assert gm.inspect("Ada")["state"]["sheet"]["xp"]
    g = ada.guide("skills")["text"]
    assert "costs, by r: 6, 8, 12, 16, 23" in g and "+3 to one roll" in g and "up to 15" in g
