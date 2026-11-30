"""What a body witnessed, read from a long log a window at a time and prefiltered by SQLite to the body and the places it
stood in, is what reading the whole log gives: the same events, in the same order, through moves, from either end."""

import pytest

import embody.world as world_mod
from tests.test_ops import engine_with_two_rooms


def whole(w, who, since=0, kinds=None):
    where, params = w._event_where(since, None, kinds, None, None, None, None)
    return [r["seq"] for r in w._located(who, w.store.query("event", where, params, order="seq"))]


@pytest.fixture
def busy(monkeypatch):
    monkeypatch.setattr(world_mod, "LOCATED_WINDOW", 7)  # many windows for a short log
    eng, w, i = engine_with_two_rooms()
    pr, cell, hall = i["Prisoner"], i["Cell"], i["Hall"]
    for n in range(60):
        w.emit("say", actor=i["Guard"], target=i["Guard"], payload={"text": f"hall {n}"})  # the hall, where the guard is
        w.emit("say", actor=pr, target=pr, payload={"text": f"me {n}"})
        if n in (15, 40):
            w.move(pr, hall if n == 15 else cell, actor=pr)
    return w, pr


def test_a_windowed_read_from_the_newest_end_is_the_whole_reads_tail(busy):
    w, pr = busy
    want = whole(w, pr)
    for limit, offset in ((5, 0), (30, 0), (12, 9), (1000, 0)):
        got = [r["seq"] for r in w.events(touching=pr, newest=True, limit=limit, offset=offset)]
        assert got == (want[:len(want) - offset] if offset else want)[-limit:]
    # the hall's words reach it only while it stood there
    texts = [r["payload"]["text"] for r in w.events(touching=pr, limit=1000) if r["payload"].get("text", "").startswith("hall")]
    assert texts and all(16 <= int(t.split()[1]) <= 40 for t in texts)


def test_a_windowed_read_from_since_is_the_whole_reads_head(busy):
    w, pr = busy
    since = 20
    want = whole(w, pr, since=since, kinds=["say"])
    for limit, offset in ((4, 0), (25, 3), (1000, 0)):
        got = [r["seq"] for r in w.events(since=since, kinds=["say"], touching=pr, limit=limit, offset=offset)]
        assert got == want[offset:offset + limit]


def test_a_seats_newest_events_cost_what_it_saw_not_the_whole_log(monkeypatch):
    # a hosted world of 900k events slowed to a crawl when every seat's perceive decoded the whole log (2026-11-29)
    monkeypatch.setattr(world_mod, "LOCATED_WINDOW", 50)
    eng, w, i = engine_with_two_rooms()
    pr = i["Prisoner"]
    for n in range(3000):
        w.emit("say", actor=i["Guard"], target=i["Guard"], payload={"text": f"hall {n}"})  # another place
    for n in range(10):
        w.emit("say", actor=pr, target=pr, payload={"text": f"me {n}"})
    decoded = []
    real = w.store._decode
    monkeypatch.setattr(w.store, "_decode", lambda table, row: (decoded.append(table) if table == "event" else None)
                        or real(table, row))
    got = w.events(kinds=["say"], touching=pr, limit=300, newest=True)
    assert [r["payload"]["text"] for r in got] == [f"me {n}" for n in range(10)]
    assert len(decoded) < 100  # the hall's 3000 lines are never decoded


def test_a_body_that_stood_in_too_many_places_is_read_without_the_prefilter(busy, monkeypatch):
    w, pr = busy
    monkeypatch.setattr(world_mod, "NEAR_PLACES", 1)
    assert w._near(pr, 0) == ("", [])
    assert [r["seq"] for r in w.events(touching=pr, newest=True, limit=1000)] == whole(w, pr)
