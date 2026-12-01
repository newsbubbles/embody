"""A herd that lives by the clock: beasts nobody holds roam about their spots (layout `roam`, positions.roam_at), set
going by one tick that then stops, so nothing ticks and nothing is written while they roam (a goat a minute filled the
log); beasts that walk in spread out; a held beast moves only as its holder steps it; a step roams on from where it
stepped; and an upgrade gives beasts already in a world the tick their schema gained since they were born."""

import math

from embody.positions import resolve
from embody.workspace import standing_ticks
from packs.beasts.tests.test_beasts import DAY, wild  # noqa: F401  (the fixture)


def ridge(gm, n=3):
    gm.world.set_pace({"beast_amble": 30})
    gm.layout(frame={"units": "m"}, placements=[{"entity": "Ridge", "at": [0, 0, 0], "size": [40, 30]}])
    return [gm.spawn("beast", "Ridge", f"Goat {k}", state={"species": "goat", "stage": "adult", "fed": 3,
                                                            "sex": "f", "home": "Ridge"})["id"] for k in range(n)]


def run(gm, secs):
    # thirty seconds at a time, as a running clock delivers them: one long step fires a periodic tick once
    for _ in range(int(secs // 30)):
        gm.clock(step=30)


def at(gm, eid):
    return (gm.world.need(eid)["state"].get("layout") or {}).get("at")


def drawn(gm, eid):
    return resolve(gm.world, eid)["at"]


def ambles(gm, eid):
    return [i for i in gm.world.pending() if i["entity_id"] == eid and i["payload"].get("script") == "beast_amble"]


def written(gm, since, ids):
    return [e for e in gm.world.store.query("event", "world_id=? AND seq>?", (gm.world.id, since), order="seq")
            if e["actor_id"] in ids or e["target_id"] in ids]


def inside(p):
    return -20 <= p[0] <= 20 and -15 <= p[1] <= 15


def test_goats_spread_out_then_roam_by_the_clock_with_nothing_ticking_or_written(wild):
    eng, gm = wild
    goats = ridge(gm)
    gm.clock(step=31)
    spots = [at(gm, g) for g in goats]
    assert all(spots) and all(inside(p) for p in spots)
    assert all(math.dist(a[:2], b[:2]) >= 0.5 for i, a in enumerate(spots) for b in spots[i + 1:])
    assert not any(ambles(gm, g) for g in goats)  # set going, the tick stopped
    gm.move("Ada", "Ridge")
    ada = eng.session("ada")
    ada.join("wild", "Ada")
    seq = gm.world.store.next_seq(gm.world.id) - 1
    seen = {g: set() for g in goats}
    for _ in range(30):
        run(gm, 30)
        for g in goats:
            p = drawn(gm, g)
            assert p == drawn(gm, g) and inside(p) and math.dist(p[:2], at(gm, g)[:2]) <= 4.01  # its spot, nearby
            seen[g].add(tuple(p[:2]))
    assert all(len(v) >= 5 for v in seen.values())  # each goat moves about
    assert not written(gm, seq, set(goats)) and [at(gm, g) for g in goats] == spots  # and the log has none of it
    xs = [drawn(gm, g) for g in goats]
    cx, cy = sum(p[0] for p in xs) / 3, sum(p[1] for p in xs) / 3
    assert all(math.dist(p[:2], (cx, cy)) < 14 for p in xs)  # the herd keeps together


def test_a_held_goat_moves_only_as_stepped_and_a_still_one_stays(wild):
    eng, gm = wild
    goats = ridge(gm)
    gm.clock(step=31)
    sam = eng.session("sam")
    sam.join("wild", "Goat 0")
    for _ in range(10):
        run(gm, 30)
        assert drawn(gm, goats[0])[:2] == at(gm, goats[0])[:2]  # held: it does not drift under its holder
    sam.leave()
    run(gm, 300)
    assert drawn(gm, goats[0])[:2] != at(gm, goats[0])[:2] or drawn(gm, goats[0]) != (run(gm, 90) or drawn(gm, goats[0]))
    gm.patch(goats[1], {"amble": False})  # a beast (or its species) that keeps still
    gm.world.schedule(1, "tick", entity=goats[1], payload={"script": "beast_amble"}, every=30, log=False)
    run(gm, 60)
    assert "roam" not in gm.world.need(goats[1])["state"]["layout"] and not ambles(gm, goats[1])
    assert all(drawn(gm, goats[1]) == at(gm, goats[1]) for _ in [run(gm, 90), run(gm, 90)])
    gm.patch(goats[2], {"asleep": True})
    assert drawn(gm, goats[2]) == at(gm, goats[2])  # asleep, it lies where it stands
    gm.patch(goats[2], {"asleep": False})
    w = gm.world
    to = [at(gm, goats[2])[0] + 1, at(gm, goats[2])[1]]
    from embody.positions import stepped, walk
    spot, _, _ = walk(w, goats[2], to, None)
    stepped(w, goats[2], {"at": spot})
    assert drawn(gm, goats[2])[:2] == spot[:2]  # it roams on from where it stepped
    run(gm, 120)
    assert math.dist(drawn(gm, goats[2])[:2], spot[:2]) <= 4.01


def test_an_upgrade_gives_old_beasts_the_tick_their_schema_gained(wild):
    eng, gm = wild
    goats = ridge(gm, n=2)
    w = gm.world
    w.store.execute("DELETE FROM scheduled WHERE world_id=? AND entity_id=? AND payload LIKE '%beast_amble%'",
                    (w.id, goats[0]))
    assert standing_ticks(w) == 1 and standing_ticks(w) == 0
    tick = [i for i in w.pending() if i["entity_id"] == goats[0] and i["payload"].get("script") == "beast_amble"]
    assert len(tick) == 1 and tick[0]["every"] == 30.0  # the world's pace, not the schema's beat
