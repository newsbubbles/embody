"""A waiting seat sleeps until an event that may reach it is put: an event elsewhere in the world does not wake it,
one where it stands wakes it at once, and a wait that ends takes its bell down with it."""

import gc
import threading
import time
from collections import Counter

from embody.ops import AUTHOR, Engine, _until_timed
from embody.store import Store
from tests.test_world import build


def test_a_bell_rings_for_an_event_naming_one_of_its_ids_and_drops_when_its_wait_is_gone():
    st = Store()
    here, anywhere = st.bell("w", ["me", "room"]), st.bell("w", None)
    st._ring({"world_id": "w", "actor_id": "other", "path": ["box", "hall"]})
    assert not here.rung.is_set() and anywhere.rung.is_set()
    st._ring({"world_id": "x", "actor_id": "me", "path": []})  # another world's
    assert not here.rung.is_set()
    st._ring({"world_id": "w", "actor_id": None, "path": '["cup", "room"]'})  # a path as the store writes it
    assert here.rung.is_set()
    here.clear()
    st.tune(here, "w", ["me", "yard"])  # it walked to the yard
    st._ring({"world_id": "w", "actor_id": "other", "path": ["room"]})
    assert not here.rung.is_set()
    del here, anywhere
    gc.collect()
    st._ring({"world_id": "w", "actor_id": "me", "path": ["yard"]})
    assert not st._bells  # every wait hung there has ended


def test_until_reads_the_clock_only_when_it_names_it():
    assert not _until_timed("to_me()") and not _until_timed("arrived('Mara') or me.get('hp', 0) < 3")
    assert _until_timed("t >= 43200") and _until_timed("ambient.get('time_of_day') == 'dusk'")


class _Counting:
    """The engine's lock, counting who takes it."""

    def __init__(self) -> None:
        self.lock, self.holds = threading.RLock(), Counter()

    def __enter__(self):
        self.holds[threading.current_thread().name] += 1
        return self.lock.__enter__()

    def __exit__(self, *a):
        return self.lock.__exit__(*a)

    def acquire(self, *a, **k):
        self.holds[threading.current_thread().name] += 1
        return self.lock.acquire(*a, **k)

    def release(self):
        return self.lock.release()


def test_a_real_wait_sleeps_through_events_elsewhere_and_wakes_at_once_for_one_where_it_stands():
    eng = Engine()
    w = build(eng.store)
    eng._worlds[w.id] = w
    eng.lock = _Counting()
    eng.ticking = True  # a ticker runs the clocks, as on a server
    ids = {e["name"]: e["id"] for e in w.find()}
    gm = eng.session("gm", capabilities=[AUTHOR])
    gm.use("two-rooms")
    guard, watcher = eng.session("guard"), eng.session("watcher")
    w.spawn("person", ids["Hall"], "Watcher")
    watcher.join("two-rooms", "Watcher")
    guard.join("two-rooms", "Guard")  # in the hall, with nothing new to hear
    got: dict[str, tuple[dict, float]] = {}
    started = threading.Barrier(3)

    def wait(s, name, **kw):
        started.wait()
        b = s.wait(timeout=20, **kw)
        got[name] = (b, time.perf_counter())

    ts = [threading.Thread(target=wait, args=(guard, "plain"), name="plain"),
          threading.Thread(target=wait, args=(watcher, "until"), kwargs={"until": "heard('halt')"}, name="until")]
    for t in ts:
        t.start()
    started.wait()
    time.sleep(0.3)
    eng.lock.holds.clear()
    for n in range(60):  # the cell next door is busy; nobody in the hall hears it
        with eng.lock:
            w.emit("noise", target=ids["Prisoner"], reach=1, payload={"n": n})
    time.sleep(0.3)
    assert eng.lock.holds["plain"] <= 2 and eng.lock.holds["until"] <= 2
    assert not got
    with eng.lock:
        w.emit("said", actor=ids["Hall"], target=ids["Hall"], reach=0, payload={"text": "halt"})
        said = time.perf_counter()
    for t in ts:
        t.join(5)
    assert set(got) == {"plain", "until"}
    assert any(e["kind"] == "said" for e in got["plain"][0]["events"]) and got["until"][0].get("fired")
    assert max(at for _, at in got.values()) - said < 1.0  # at once, not at a timer's next look
