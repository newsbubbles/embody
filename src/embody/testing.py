"""Built worlds for a world's tests: one build per test run, a fresh copy for each test.

A world's tests often begin by building the whole world (`load_world`), and a big world takes seconds to build, so a
suite of hundreds of tests spends most of its time building the same thing. `built(world, workspace)` builds it
once per process, keeps that database, and hands each caller a new engine on its own copy of it: the same rows a
fresh build writes, opened as a server opens a database after a restart. A test changes its copy and nothing else.

    from embody.testing import built

    def reach():
        eng, gm = built(WORLD, EMBODY)
        return eng, gm

The build is made again when anything that could change it changes: the world's folder or the workspace's packs
(a file added, removed or edited), the engine's own source, the load's arguments, or the environment (a test that
sets a variable before building gets a build of its own; pytest's per-test variable aside). A test that needs the
build itself, or what the build did on the wall clock, calls load_world as before. Opt in per test; nothing else in
the engine reads this.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .cli import load_world
from .ops import AUTHOR, Engine, Session

_SKIP_DIRS = {".git", "__pycache__", "notes", "ref", "saves", "mirror", "site", ".venv", ".pytest_cache"}
_BUILT: dict[tuple, tuple[sqlite3.Connection, str]] = {}
_LOCK = threading.Lock()


def _stamp(root: Path) -> tuple:
    """Every file under root that a build could read, with its size and time: a change to any is a new build."""
    out = []
    if not root.exists():
        return ()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        for f in sorted(filenames):
            if f.endswith((".db", ".db-wal", ".db-shm", ".db-journal", ".pyc")):
                continue
            p = Path(dirpath) / f
            try:
                st = p.stat()
            except OSError:
                continue
            out.append((str(p.relative_to(root)), st.st_size, st.st_mtime_ns))
    return tuple(out)


def _key(world: Path, workspace: Path, principal: str, upgrade: bool, hosted: bool) -> tuple:
    env = tuple(sorted((k, v) for k, v in os.environ.items() if not k.startswith("PYTEST_")))
    return (str(world), str(workspace), principal, upgrade, hosted, env, _stamp(world), _stamp(workspace / "packs"),
            _stamp(Path(__file__).resolve().parent))


def built(world: str | Path, workspace: str | Path, principal: str = "gm", upgrade: bool = False,
          hosted: bool = False) -> tuple[Engine, Session]:
    """An engine with `world` loaded, on a copy of this process's one build of it, and the author session `principal`
    pointed at it: what `Engine(workspace=workspace)`, `session(principal, capabilities=[AUTHOR])` and
    `load_world(gm, world)` give, without building again. `world` is a folder or a world id under the workspace."""
    ws = Path(workspace).absolute()
    w = Path(world)
    w = (w if w.is_absolute() or w.exists() else ws / "worlds" / str(world)).absolute()
    key = _key(w, ws, principal, upgrade, hosted)
    with _LOCK:
        have = _BUILT.get(key)
        if have is None:
            eng = Engine(workspace=ws)
            gm = eng.session(principal, capabilities=[AUTHOR])
            load_world(gm, w, upgrade=upgrade, hosted=hosted)
            keep = sqlite3.connect(":memory:", check_same_thread=False)
            eng.store.conn.backup(keep)
            have = (keep, gm.world_id)
            for old in [k for k in _BUILT if k[:5] == key[:5]]:  # the same world built before a change: let it go
                _BUILT.pop(old)[0].close()
            _BUILT[key] = have
            eng.store.close()
        keep, world_id = have
        eng = Engine(workspace=ws)
        keep.backup(eng.store.conn)
    gm = eng.session(principal, capabilities=[AUTHOR])
    gm.use(world_id)
    return eng, gm


def forget() -> None:
    """Drop every kept build (a test that wants the next built() to build again)."""
    with _LOCK:
        while _BUILT:
            _BUILT.popitem()[1][0].close()


__all__ = ["built", "forget"]


def _rows(eng: Engine, world_id: str) -> dict[str, Any]:  # for tests of this module: a world's whole stored state
    out = {}
    for (name,) in eng.store.conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        cols = [r[1] for r in eng.store.conn.execute(f"PRAGMA table_info({name})")]
        q = f"SELECT * FROM {name}" + (" WHERE world_id=?" if "world_id" in cols else "")
        rows = eng.store.conn.execute(q, (world_id,) if "world_id" in cols else ()).fetchall()
        out[name] = sorted(tuple(r) for r in rows)
    return out
