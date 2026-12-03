"""SQLite persistence for embody worlds.

One file holds one or more worlds. Every table is keyed by world_id. The
event table is the append-only log; everything else is a projection of it.
The schema is plain SQL so a Postgres driver later is a port, not a redesign.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import weakref
from pathlib import Path
from typing import Any, Iterable, Iterator

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS world (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    seed INTEGER NOT NULL,
    t REAL NOT NULL DEFAULT 0,
    clock_rate REAL NOT NULL DEFAULT 1,
    clock_running INTEGER NOT NULL DEFAULT 0,
    root_id TEXT,
    counters TEXT NOT NULL DEFAULT '{}',
    meta TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS schema (
    world_id TEXT NOT NULL, id TEXT NOT NULL,
    extends TEXT,
    doc TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT '{}',
    space TEXT,
    actions TEXT NOT NULL DEFAULT '{}',
    listeners TEXT NOT NULL DEFAULT '[]',
    behaviors TEXT NOT NULL DEFAULT '[]',
    senses TEXT NOT NULL DEFAULT '[]',
    version INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (world_id, id)
);
CREATE TABLE IF NOT EXISTS script (
    world_id TEXT NOT NULL, id TEXT NOT NULL,
    source TEXT NOT NULL,
    doc TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (world_id, id)
);
CREATE TABLE IF NOT EXISTS entity (
    world_id TEXT NOT NULL, id TEXT NOT NULL,
    type TEXT NOT NULL,
    parent_id TEXT,
    name TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT '{}',
    pos TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    created_seq INTEGER NOT NULL,
    updated_seq INTEGER NOT NULL,
    PRIMARY KEY (world_id, id)
);
CREATE INDEX IF NOT EXISTS entity_parent ON entity (world_id, parent_id);
CREATE INDEX IF NOT EXISTS entity_type ON entity (world_id, type);
CREATE TABLE IF NOT EXISTS edge (
    world_id TEXT NOT NULL, id TEXT NOT NULL,
    source TEXT NOT NULL, target TEXT NOT NULL,
    relation TEXT NOT NULL,
    data TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (world_id, id)
);
CREATE INDEX IF NOT EXISTS edge_source ON edge (world_id, source, relation);
CREATE INDEX IF NOT EXISTS edge_target ON edge (world_id, target, relation);
CREATE TABLE IF NOT EXISTS hyperedge (
    world_id TEXT NOT NULL, id TEXT NOT NULL,
    relation TEXT NOT NULL,
    participants TEXT NOT NULL,
    data TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (world_id, id)
);
CREATE TABLE IF NOT EXISTS event (
    world_id TEXT NOT NULL, seq INTEGER NOT NULL,
    t REAL NOT NULL,
    kind TEXT NOT NULL,
    actor_id TEXT,
    target_id TEXT,
    reach INTEGER NOT NULL DEFAULT 1,
    payload TEXT NOT NULL DEFAULT '{}',
    caused_by INTEGER,
    path TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (world_id, seq)
);
CREATE INDEX IF NOT EXISTS event_target ON event (world_id, target_id, seq);
CREATE INDEX IF NOT EXISTS event_actor ON event (world_id, actor_id, kind, target_id, seq);
CREATE TABLE IF NOT EXISTS scheduled (
    world_id TEXT NOT NULL, id TEXT NOT NULL,
    t REAL NOT NULL,
    kind TEXT NOT NULL,
    entity_id TEXT,
    payload TEXT NOT NULL DEFAULT '{}',
    every REAL,
    PRIMARY KEY (world_id, id)
);
CREATE INDEX IF NOT EXISTS scheduled_t ON scheduled (world_id, t);
CREATE TABLE IF NOT EXISTS principal (
    world_id TEXT NOT NULL, id TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    capabilities TEXT NOT NULL DEFAULT '[]',
    entity_id TEXT,
    cursor_seq INTEGER NOT NULL DEFAULT 0,
    role TEXT,
    grant_id TEXT,
    last_seen REAL,
    acted_t REAL,
    lapse REAL,
    PRIMARY KEY (world_id, id)
);
CREATE TABLE IF NOT EXISTS grants (
    world_id TEXT NOT NULL, id TEXT NOT NULL,
    principal_id TEXT NOT NULL,
    role TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT '[]',
    entity_id TEXT,
    template TEXT,
    label TEXT NOT NULL DEFAULT '',
    token_hash TEXT,
    created REAL NOT NULL,
    expires REAL,
    revoked INTEGER NOT NULL DEFAULT 0,
    last_used REAL,
    PRIMARY KEY (world_id, id)
);
CREATE INDEX IF NOT EXISTS grants_token ON grants (token_hash);
CREATE TABLE IF NOT EXISTS oauth (
    world_id TEXT NOT NULL, id TEXT NOT NULL,
    kind TEXT NOT NULL,
    hash TEXT NOT NULL,
    grant_id TEXT NOT NULL,
    client_id TEXT NOT NULL,
    redirect_uri TEXT NOT NULL DEFAULT '',
    challenge TEXT NOT NULL DEFAULT '',
    resource TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL,
    expires REAL,
    PRIMARY KEY (world_id, id)
);
CREATE INDEX IF NOT EXISTS oauth_hash ON oauth (hash, kind);
CREATE INDEX IF NOT EXISTS oauth_grant ON oauth (world_id, grant_id);
CREATE TABLE IF NOT EXISTS connection (
    world_id TEXT NOT NULL, id TEXT NOT NULL,
    client_id TEXT NOT NULL,
    seats TEXT NOT NULL DEFAULT '[]',
    seat TEXT,
    created REAL NOT NULL,
    PRIMARY KEY (world_id, id)
);
CREATE TABLE IF NOT EXISTS rules_change (
    world_id TEXT NOT NULL, id TEXT NOT NULL,
    version INTEGER NOT NULL,
    date TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    was TEXT NOT NULL DEFAULT '',
    now TEXT NOT NULL DEFAULT '',
    recheck TEXT NOT NULL DEFAULT '[]',
    guide TEXT NOT NULL DEFAULT '[]',
    retired TEXT NOT NULL DEFAULT '[]',
    t REAL,
    PRIMARY KEY (world_id, id)
);
CREATE INDEX IF NOT EXISTS rules_change_version ON rules_change (world_id, version);
CREATE TABLE IF NOT EXISTS links (
    world_id TEXT NOT NULL, id TEXT NOT NULL,
    url TEXT NOT NULL,
    secret TEXT NOT NULL,
    accept TEXT NOT NULL DEFAULT '[]',
    template TEXT,
    arrive TEXT,
    created REAL NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (world_id, id)
);
CREATE TABLE IF NOT EXISTS link_nonce (
    world_id TEXT NOT NULL, id TEXT NOT NULL,
    t REAL NOT NULL,
    PRIMARY KEY (world_id, id)
);
CREATE TABLE IF NOT EXISTS seat_offer (
    world_id TEXT NOT NULL, id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    body_id TEXT NOT NULL,
    why TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    grant_id TEXT,
    claimed REAL,
    PRIMARY KEY (world_id, id)
);
"""

# Columns added after a table was first shipped: a database from before gets them on open.
_ADDED_COLS = {"principal": (("role", "TEXT"), ("grant_id", "TEXT"), ("last_seen", "REAL"), ("acted_t", "REAL"),
                              ("lapse", "REAL")),
               "grants": (("brief", "TEXT"), ("code_hash", "TEXT"), ("code_expires", "REAL"), ("page", "TEXT"),
                          ("limits", "TEXT"), ("parent_id", "TEXT"), ("slots", "INTEGER"),
                          ("made", "TEXT"), ("vouched", "INTEGER"), ("spent_hash", "TEXT"), ("held", "TEXT"),
                          ("parts", "TEXT"), ("traveller", "TEXT")),
               "oauth": (("conn", "TEXT"),),
               "schema": (("glance", "TEXT"),)}

JSON_COLS = {
    "world": {"counters", "meta"},
    "schema": {"state", "space", "actions", "listeners", "behaviors", "senses", "glance"},
    "script": set(),
    "entity": {"state", "pos"},
    "edge": {"data"},
    "hyperedge": {"participants", "data"},
    "event": {"payload", "path"},
    "scheduled": {"payload"},
    "principal": {"capabilities"},
    "grants": {"scope", "limits", "held", "parts"},
    "oauth": set(),
    "connection": {"seats"},
    "rules_change": {"recheck", "guide", "retired"},
    "seat_offer": set(),
    "links": {"accept"},
    "link_nonce": set(),
}


class Bell:
    """One waiting caller's doorbell (Store.bell): rung when an event is put that its keys say may reach it. The store
    hangs it weakly, so a wait that ends (returns or raises) takes its bell down with it."""
    __slots__ = ("rung", "keys", "__weakref__")

    def __init__(self) -> None:
        self.rung = threading.Event()
        self.keys: frozenset[tuple[str, str | None]] = frozenset()

    def clear(self) -> None:
        self.rung.clear()

    def wait(self, timeout: float) -> bool:
        return self.rung.wait(max(0.0, timeout))


def _dumps(v: Any) -> str:
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class Store:
    """Thin dict-in, dict-out layer over SQLite. No business logic lives here."""

    def __init__(self, path: str | Path | None = None):
        self.path = str(path) if path else ":memory:"
        self._bells: dict[tuple[str, str | None], weakref.WeakSet[Bell]] = {}  # (world, id) -> whom its events may reach
        self._bells_lock = threading.Lock()
        self.conn = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=OFF")
        if self.path != ":memory:":
            self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA_SQL)
        for table, cols in _ADDED_COLS.items():
            have = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            for col, typ in cols:
                if col not in have:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
        if self.path != ":memory:":  # table statistics, so a read by speaker or by mover takes its own index, not the
            self.conn.execute("PRAGMA optimize=0x10002")  # place's: a second or so on a big log, once a start
        self._depth = 0

    def close(self) -> None:
        self.conn.close()

    # ---- transactions ---------------------------------------------------

    def begin(self) -> None:
        """A transaction, or a savepoint inside one: a rollback undoes only its own level, so a rejected op inside a
        world load leaves the rest of the load to decide."""
        self.conn.execute("BEGIN" if self._depth == 0 else f"SAVEPOINT s{self._depth}")
        self._depth += 1

    def commit(self) -> None:
        self._depth -= 1
        self.conn.execute("COMMIT" if self._depth == 0 else f"RELEASE s{self._depth}")

    def rollback(self) -> None:
        self._depth = max(self._depth - 1, 0)
        if self._depth == 0:
            self.conn.execute("ROLLBACK")
        else:
            self.conn.execute(f"ROLLBACK TO s{self._depth}")
            self.conn.execute(f"RELEASE s{self._depth}")

    # ---- generic row helpers --------------------------------------------

    def _encode(self, table: str, row: dict[str, Any]) -> dict[str, Any]:
        out = {}
        for k, v in row.items():
            if k in JSON_COLS[table]:
                out[k] = None if v is None else _dumps(v)
            elif isinstance(v, bool):
                out[k] = int(v)
            else:
                out[k] = v
        return out

    def _decode(self, table: str, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        out = dict(row)
        for k in JSON_COLS[table]:
            if k in out and out[k] is not None:
                out[k] = json.loads(out[k])
        return out

    def put(self, table: str, row: dict[str, Any]) -> None:
        enc = self._encode(table, row)
        cols = ", ".join(enc)
        marks = ", ".join("?" for _ in enc)
        self.conn.execute(f"INSERT OR REPLACE INTO {table} ({cols}) VALUES ({marks})", list(enc.values()))
        if table == "event":
            self._ring(row)

    def bell(self, world_id: str, ids: Iterable[str] | None = None) -> Bell:
        """A doorbell for a waiting caller, rung by each event put in this world whose actor or path names one of
        `ids` (None: every event in the world). A caller clears it, looks, and sleeps on it; drop it when done."""
        b = Bell()
        self.tune(b, world_id, ids)
        return b

    def tune(self, bell: Bell, world_id: str, ids: Iterable[str] | None = None) -> None:
        """Change what rings a bell (a waiting body that moved stands somewhere else)."""
        keys = frozenset([(world_id, None)] if ids is None else ((world_id, i) for i in ids if i))
        if keys == bell.keys:
            return
        with self._bells_lock:
            self._unhang(bell)
            bell.keys = keys
            for k in keys:
                self._bells.setdefault(k, weakref.WeakSet()).add(bell)

    def drop(self, bell: Bell) -> None:
        with self._bells_lock:
            self._unhang(bell)
            bell.keys = frozenset()

    def _unhang(self, bell: Bell) -> None:
        for k in bell.keys:
            hung = self._bells.get(k)
            if hung is not None:
                hung.discard(bell)
                if not hung:
                    del self._bells[k]

    def _ring(self, ev: dict[str, Any]) -> None:
        """Ring the bells an event may reach: those hung on its actor, on an id in its path, or on its whole world."""
        if not self._bells:
            return
        wid, path = ev.get("world_id"), ev.get("path") or ()
        names = {ev.get("actor_id"), *(json.loads(path) if isinstance(path, str) else path)} - {None}
        hit: list[Bell] = []
        with self._bells_lock:
            for k in [(wid, None)] + [(wid, n) for n in names]:
                hung = self._bells.get(k)
                if hung is not None:
                    hit += list(hung)
                    if not hung:
                        del self._bells[k]  # every wait hung here has ended
        for b in hit:
            b.rung.set()

    def get(self, table: str, world_id: str | None, id: str) -> dict[str, Any] | None:
        if table == "world":
            cur = self.conn.execute("SELECT * FROM world WHERE id=?", (id,))
        else:
            cur = self.conn.execute(f"SELECT * FROM {table} WHERE world_id=? AND id=?", (world_id, id))
        return self._decode(table, cur.fetchone())

    def parent_of(self, world_id: str, id: str) -> tuple[bool, str | None]:
        """(the entity exists, its parent id), without decoding its state: walks up the tree read only this."""
        row = self.conn.execute("SELECT parent_id FROM entity WHERE world_id=? AND id=?", (world_id, id)).fetchone()
        return (False, None) if row is None else (True, row[0])

    def rules_of(self, world_id: str, id: str) -> tuple[str, list[Any]] | None:
        """(type, state.rules) of an entity, read out of its state by SQLite: a place's or the root's state can be
        large, and listener lookups run for every ancestor of every act and affordance."""
        row = self.conn.execute("SELECT type, json_type(state, '$.rules'), json_extract(state, '$.rules') FROM entity "
                                "WHERE world_id=? AND id=?", (world_id, id)).fetchone()
        if row is None:
            return None
        kind, raw = row[1], row[2]
        return row[0], (json.loads(raw) if kind in ("array", "object") else [] if raw is None else raw)

    def delete(self, table: str, world_id: str, id: str) -> None:
        self.conn.execute(f"DELETE FROM {table} WHERE world_id=? AND id=?", (world_id, id))

    def set(self, table: str, world_id: str, id: str, **fields: Any) -> None:
        """Change named columns of one row; the row must exist."""
        enc = self._encode(table, fields)
        sets = ", ".join(f"{k}=?" for k in enc)
        self.conn.execute(f"UPDATE {table} SET {sets} WHERE world_id=? AND id=?", [*enc.values(), world_id, id])

    def query(self, table: str, where: str = "", params: Iterable[Any] = (), order: str = "",
              limit: int | None = None, offset: int = 0) -> list[dict[str, Any]]:
        sql = f"SELECT * FROM {table}"
        if where:
            sql += " WHERE " + where
        if order:
            sql += " ORDER BY " + order
        if limit is not None:
            sql += f" LIMIT {int(limit)}"
            if offset:
                sql += f" OFFSET {int(offset)}"
        cur = self.conn.execute(sql, list(params))
        return [self._decode(table, r) for r in cur.fetchall()]

    def scan(self, table: str, where: str = "", params: Iterable[Any] = (), order: str = "") -> Iterator[sqlite3.Row]:
        """The rows one at a time and undecoded, so a caller that stops early or skips a row never pays for reading
        its JSON. decode(table, row) reads one."""
        sql = f"SELECT * FROM {table}"
        if where:
            sql += " WHERE " + where
        if order:
            sql += " ORDER BY " + order
        cur = self.conn.execute(sql, list(params))
        try:
            yield from cur
        finally:
            cur.close()

    def decode(self, table: str, row: sqlite3.Row) -> dict[str, Any]:
        return self._decode(table, row)

    def child_ids(self, world_id: str, id: str) -> list[str]:
        """The ids of an entity's children, oldest first, without decoding any of them."""
        return [r[0] for r in self.conn.execute("SELECT id FROM entity WHERE world_id=? AND parent_id=? "
                                                "ORDER BY created_seq", (world_id, id))]

    def count(self, table: str, where: str = "", params: Iterable[Any] = ()) -> int:
        sql = f"SELECT COUNT(*) FROM {table}"
        if where:
            sql += " WHERE " + where
        return int(self.conn.execute(sql, list(params)).fetchone()[0])

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        return self.conn.execute(sql, list(params))

    # ---- world-specific ---------------------------------------------------

    def list_worlds(self) -> list[dict[str, Any]]:
        return [self._decode("world", r) for r in self.conn.execute("SELECT * FROM world ORDER BY name").fetchall()]

    def next_seq(self, world_id: str) -> int:
        row = self.conn.execute("SELECT MAX(seq) FROM event WHERE world_id=?", (world_id,)).fetchone()
        return (row[0] or 0) + 1
