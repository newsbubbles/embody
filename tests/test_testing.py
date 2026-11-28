"""embody.testing.built: a copy of one build holds what the build holds and plays out exactly as it does."""

from pathlib import Path

from embody.cli import load_world
from embody.ops import AUTHOR, Engine
from embody.testing import _rows, built, forget

REPO = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
WORLDS = [REPO / "tests" / "fixtures" / "worlds" / "outpost", REPO / "examples" / "ferry-at-dusk"]


def fixed_clock(eng):
    # the engine's two clocks tick a fixed step on every read, so two engines read the same times in the same order
    t = [1_800_000_000.0]

    def tick():
        t[0] += 0.5
        return t[0]
    eng.now = eng.wall = tick
    return eng


def play(eng, gm):
    fixed_clock(eng)
    for _ in range(16):
        gm.clock(step=1800)
    return _rows(eng, gm.world_id)


def test_a_copy_holds_what_a_fresh_build_holds_and_plays_out_the_same():
    forget()
    for world in WORLDS:
        eng = Engine(workspace=REPO)
        gm = eng.session("gm", capabilities=[AUTHOR])
        load_world(gm, world)
        fresh_rows = _rows(eng, gm.world_id)
        fresh_play = play(eng, gm)
        for _ in range(2):  # the first copy and a later one, after another test changed its own
            e2, g2 = built(world, REPO)
            assert _rows(e2, g2.world_id) == fresh_rows, world.name
            assert play(e2, g2) == fresh_play, world.name


def test_a_build_and_its_own_copy_play_out_the_same():
    # a build that rolls something of its own (a lock's code, by the secrets module) is never twice the same, so the
    # strict test is a build against a copy of itself: whatever an engine holds besides its rows would show here
    import sqlite3
    for world in WORLDS:
        eng = Engine(workspace=REPO)
        gm = eng.session("gm", capabilities=[AUTHOR])
        load_world(gm, world)
        keep = sqlite3.connect(":memory:")
        eng.store.conn.backup(keep)
        e2 = Engine(workspace=REPO)
        keep.backup(e2.store.conn)
        g2 = e2.session("gm", capabilities=[AUTHOR])
        g2.use(gm.world_id)
        assert _rows(e2, g2.world_id) == _rows(eng, gm.world_id)
        assert play(e2, g2) == play(eng, gm), world.name


def test_each_copy_is_its_own_and_a_changed_environment_builds_again(monkeypatch):
    forget()
    world = WORLDS[1]
    e1, g1 = built(world, REPO)
    g1.patch("Mara", {"default_line": "changed"})
    e2, g2 = built(world, REPO)
    assert g2.inspect("Mara")["state"]["default_line"] != "changed"
    import embody.testing as T
    n = len(T._BUILT)
    monkeypatch.setenv("EMBODY_TESTING_PROBE", "1")
    built(world, REPO)
    assert len(T._BUILT) == n  # the build for the old environment gave way to the new one
    assert all(dict(k[5]).get("EMBODY_TESTING_PROBE") == "1" for k in T._BUILT if k[0] == str(world.absolute()))
