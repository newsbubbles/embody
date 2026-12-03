"""The workspace: folders of worlds and packs around one database.

    <workspace>/
      embody.db              the running state: a build of the folders below, plus every game played in them
      worlds/<id>/           one world, one folder; the folder name is the world id
        build.py             WORLD manifest, define(s) for schemas, populate(s) for entities, upgrade(s) for additions
        scripts/*.py         the world's scripts, one file each; the file stem is the script id
        changes.jsonl        live authoring since the build (an author's spawn, patch, define_schema...), replayed
                             after populate on a fresh build; the author folds lines into build.py or deletes them
        saves/*.json         state files written by save(); restore() makes a world from one
        notes/ tests/ assets/ and anything else the world owns: the engine never looks at those
      packs/<name>/          define-only code more than one world uses
        pack.py              PACK manifest, define(s) for schemas, helpers a build.py may import
        scripts/*.py         the pack's scripts

The folder is canonical and the database is derived from it. Git in the world folder gives versions, forks,
backups and sharing; `create_world` starts one when the folder is not inside a repository already.

A script file may include another script's text with a line `use("common")`: the loader replaces the line with
the source of the script of that name (from the same folder, a pack loaded before it, or the world's stored
scripts). The interpreter never sees `use`.
"""

from __future__ import annotations

import datetime as _dt
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from .world import Rejected

if TYPE_CHECKING:
    from .ops import Engine, Session

USE_LINE = re.compile(r'^\s*use\(\s*["\']([\w./-]+)["\']\s*\)\s*(#.*)?$')
RECORDED_OPS = ["define_schema", "set_glance", "spawn", "introduce", "patch", "rename", "move", "destroy", "link",
                "connect", "unlink", "relate", "unrelate", "set_rule", "clear_rule", "schedule", "unschedule", "rules_changed"]

BUILD_SKELETON = '''"""{name}: a world for embody. Edit this file and the scripts beside it; load it with
`load_world("{id}")`, renew a live game with `load_world("{id}", upgrade=True)`."""

WORLD = {{
    "id": "{id}",
    "name": {name!r},
    "seed": {seed},
    "description": {description!r},
    "requires": [],  # packs from <workspace>/packs, installed before this world's own scripts and schemas
}}


def define(s):
    """Schemas. Scripts come from scripts/*.py (the file stem is the script id). Safe to run again on a live world."""


def populate(s):
    """Places, people, things, connections, rules and timers. Runs once, on build."""


def upgrade(s):
    """What an older build of this world lacks. Every step checks before it acts, so it runs twice without change."""
'''

WORLD_GITIGNORE = "mirror/\n__pycache__/\n"


class Workspace:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

    @classmethod
    def from_db(cls, db: str | Path) -> "Workspace":
        """The workspace around a database: its folder, or the folder above a legacy `worlds/embody.db`."""
        p = Path(db).resolve().parent
        if p.name == "worlds":
            p = p.parent
        return cls(p)

    @property
    def worlds_dir(self) -> Path:
        return self.root / "worlds"

    @property
    def packs_dir(self) -> Path:
        return self.root / "packs"

    def world_dir(self, world_id: str) -> Path:
        return self.worlds_dir / world_id

    def pack_dir(self, name: str) -> Path:
        return self.packs_dir / name

    def list_worlds(self) -> list[dict[str, Any]]:
        """World folders with a build.py, with the manifest when it parses."""
        out = []
        if not self.worlds_dir.exists():
            return out
        for d in sorted(self.worlds_dir.iterdir()):
            if (d / "build.py").exists():
                out.append({"id": d.name, "folder": str(d), "manifest": _manifest(d / "build.py")})
        return out

    def list_packs(self) -> list[str]:
        if not self.packs_dir.exists():
            return []
        return sorted(d.name for d in self.packs_dir.iterdir() if (d / "pack.py").exists())

    def resolve(self, ref: str | Path) -> Path:
        """A world id, a world folder, a build.py, or a legacy single-file world."""
        p = Path(ref)
        if p.exists():
            if p.is_dir():
                if not (p / "build.py").exists():
                    raise Rejected(f"{p} has no build.py", hint="a world folder holds build.py and scripts/")
                return p.resolve()
            return p.resolve()
        d = self.world_dir(str(ref))
        if (d / "build.py").exists():
            return d
        legacy = self.worlds_dir / f"{ref}.py"
        if legacy.exists():
            return legacy
        known = [w["id"] for w in self.list_worlds()]
        raise Rejected(f"no world {str(ref)!r} in {self.worlds_dir}",
                       hint=("worlds here: " + ", ".join(known)) if known else "create one with create_world, or load a folder by path")

    # ---- folders -------------------------------------------------------------------------

    def scaffold_world(self, world_id: str, name: str, seed: int = 0, description: str = "") -> dict[str, Any]:
        """Make the world's folder with a build.py skeleton. Touches nothing that exists."""
        d = self.world_dir(world_id)
        made = []
        for sub in ("", "scripts", "notes"):
            p = d / sub if sub else d
            if not p.exists():
                p.mkdir(parents=True)
                made.append(str(p))
        if not (d / "build.py").exists():
            (d / "build.py").write_text(BUILD_SKELETON.format(id=world_id, name=name, seed=seed, description=description),
                                        encoding="utf-8")
            made.append(str(d / "build.py"))
        if not (d / ".gitignore").exists():
            (d / ".gitignore").write_text(WORLD_GITIGNORE, encoding="utf-8")
        if not (d / "README.md").exists():
            (d / "README.md").write_text(f"# {name}\n\n{description}\n\nA world for embody. `build.py` builds it, "
                                         f"`scripts/` holds its verbs and rules, `notes/` what play taught us.\n", encoding="utf-8")
        return {"folder": str(d), "made": made}

    def git_init(self, folder: Path) -> str:
        """Start a repository in the folder unless it already sits inside one. Returns what happened. The walk is on
        the resolved folder: a world folder linked in from its own repository is inside that one, not the link's."""
        folder = Path(folder).resolve()
        for p in [folder] + list(folder.parents):
            if (p / ".git").exists():
                return f"inside {p}"
        try:
            r = subprocess.run(["git", "init", "-q"], cwd=str(folder), capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as e:
            return f"git not run: {e}"
        return "initialized" if r.returncode == 0 else f"git init failed: {r.stderr.strip()}"

    def write_script(self, world_id: str, script_id: str, source: str) -> Path | None:
        """A live define_script lands in the world's scripts/ first. None when the world has no folder."""
        d = self.world_dir(world_id)
        if not (d / "build.py").exists():
            return None
        (d / "scripts").mkdir(exist_ok=True)
        p = d / "scripts" / f"{script_id}.py"
        p.write_text(source if source.endswith("\n") else source + "\n", encoding="utf-8")
        return p

    def record(self, world_id: str, op: str, args: dict[str, Any], by: str) -> bool:
        """Append one line of live authoring to the world's changes.jsonl. False when the world has no folder."""
        d = self.world_dir(world_id)
        if not (d / "build.py").exists():
            return False
        line = {"op": op, "args": args, "by": by, "at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")}
        with (d / "changes.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, default=str) + "\n")
        return True

    def changes(self, world_id: str) -> list[dict[str, Any]]:
        p = self.world_dir(world_id) / "changes.jsonl"
        if not p.exists():
            return []
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                out.append(json.loads(line))
        return out

    # ---- saves ---------------------------------------------------------------------------

    def home(self, world_id: str, meta_of: Callable[[str], dict[str, Any] | None]) -> str:
        """The world whose folder a game belongs to: itself, or up the forked_from / restored_from chain to the
        first world that has a folder here. A fork runs its source's code, so its saves live with the source."""
        seen: set[str] = set()
        wid = world_id
        while wid not in seen:
            seen.add(wid)
            if (self.world_dir(wid) / "build.py").exists():
                return wid
            meta = meta_of(wid) or {}
            src = (meta.get("forked_from") or meta.get("restored_from") or {}).get("world")
            if not src:
                break
            wid = src
        return world_id

    def save_path(self, world_id: str, name: str | None = None, home: str | None = None) -> Path:
        """worlds/<home>/saves/<name>.json; home is the world whose folder this game belongs to (see home()).
        A game with no folder anywhere saves under saves/<id>/ at the root. The default name is the time; a game
        saving into another world's folder gets its own id in front of the name."""
        home = home or world_id
        d = self.world_dir(home) if (self.world_dir(home) / "build.py").exists() else self.root / "saves" / world_id
        (d / "saves").mkdir(parents=True, exist_ok=True)
        name = name or _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ")
        if home != world_id:
            name = f"{world_id}-{name}"
        return d / "saves" / f"{name}.json"


# ---- scripts as files -----------------------------------------------------------------------


def read_scripts(folder: Path) -> dict[str, str]:
    """scripts/*.py of a world or pack folder, raw, keyed by file stem."""
    d = folder / "scripts"
    if not d.exists():
        return {}
    return {p.stem: p.read_text(encoding="utf-8") for p in sorted(d.glob("*.py"))}


def resolve_uses(sid: str, raw: dict[str, str], known: dict[str, str], stack: tuple[str, ...] = ()) -> str:
    """Replace every `use("x")` line with x's source: from this folder first, then from what was loaded before."""
    if sid in stack:
        raise Rejected(f"script {sid!r} includes itself through {' > '.join(stack)}", hint="drop the cycle in use()")
    out = []
    for line in raw[sid].splitlines():
        m = USE_LINE.match(line)
        if not m:
            out.append(line)
            continue
        name = m.group(1)
        if name not in raw and "_" + name in raw:
            name = "_" + name  # an include-only file: scripts/_common.py is used as use("common")
        if name in raw:
            out.append(resolve_uses(name, raw, known, stack + (sid,)))
        elif name in known or "_" + name in known:
            key = name if name in known else "_" + name
            text = known[key]
            if any(USE_LINE.match(x) for x in text.splitlines()):
                # an include read raw from a pack's folder (a live define) may use() another: expand it as the build does
                text = resolve_uses(key, {key: text}, known, stack + (sid,))
            out.append(text)
        else:
            raise Rejected(f"script {sid!r} uses {name!r}, which is not in this folder, a pack loaded before it, or the world",
                           hint="name a script file beside it, add the pack to requires, or define the script first")
    return "\n".join(out) + "\n"


def define_scripts(session: "Session", folder: Path, known: dict[str, str], shadowed: set[str] = frozenset()) -> list[str]:
    """Define every scripts/*.py of the folder. A file whose name starts with `_` is an include for use(), not a script.
    `shadowed` names the scripts the world has its own file for: a pack's version of those is never defined, so the
    world's replaces it outright (a world's own `go` over the village pack's)."""
    return _define_raw(session, read_scripts(folder), known, shadowed)


def _define_raw(session: "Session", raw: dict[str, str], known: dict[str, str], shadowed: set[str] = frozenset()) -> list[str]:
    done = []
    for sid in raw:
        src = resolve_uses(sid, raw, known)
        if sid.startswith("_"):
            known[sid] = src
            continue
        if sid in shadowed:
            continue
        known[sid] = src
        session.define_script(sid, src)
        done.append(sid)
    return done


def _import(path: Path, name: str, roots: list[Path]) -> Any:
    for r in roots:
        if str(r) not in sys.path:
            sys.path.insert(0, str(r))
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise Rejected(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _manifest(build_py: Path) -> dict[str, Any] | None:
    """The WORLD dict of a build.py without importing it: a literal, read with ast."""
    import ast
    try:
        tree = ast.parse(build_py.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "WORLD" for t in node.targets):
            try:
                return ast.literal_eval(node.value)
            except ValueError:
                return None
    return None


# ---- the loader --------------------------------------------------------------------------------


def install_pack(session: "Session", ws: Workspace, name: str, known: dict[str, str],
                 shadowed: set[str] = frozenset(), folder: Path | None = None,
                 done: set[str] | None = None, out: list[dict[str, Any]] | None = None,
                 _path: tuple[str, ...] = ()) -> dict[str, Any]:
    """Install the pack `name` a world requires, after the packs it requires itself (its pack.py's REQUIRES, a list
    of names; a pack a world extends adds the world's REQUIRES to its own). The world folder's own packs/<name>/
    comes first: it overrides the workspace's pack of that name (only the world's is installed), or, when its pack.py
    says EXTENDS = True, extends it (the workspace's files, with the world's files of the same name in their place
    and its new ones beside them; the workspace pack's define, then the world's). Without a world pack, the
    workspace's packs/<name>/. `done` and `out` carry what one load has installed, so a pack two others require is
    installed once; each install's result is appended to `out`."""
    done = set() if done is None else done
    if name in _path:
        raise Rejected(f"packs require each other in a ring: {' -> '.join((*_path, name))}",
                       hint="a pack's REQUIRES names only what it reads; move the shared part into a pack both require")
    layers, origin = _pack_layers(ws, name, folder)
    for dep in dict.fromkeys(d for _, mod, _ in layers for d in (getattr(mod, "REQUIRES", None) or [])):
        if dep not in done:
            install_pack(session, ws, str(dep), known, shadowed, folder, done, out, (*_path, name))
    r = _install(session, name, layers, known, shadowed, origin)
    done.add(name)
    if out is not None:
        out.append(r)
    return r


def install_packs(session: "Session", ws: Workspace, names: list[str], known: dict[str, str],
                  shadowed: set[str] = frozenset(), folder: Path | None = None) -> list[dict[str, Any]]:
    """Every pack a world requires, each after what it requires, each once, in that order."""
    done: set[str] = set()
    out: list[dict[str, Any]] = []
    for n in names:
        if n not in done:
            install_pack(session, ws, n, known, shadowed, folder, done, out)
    return out


def _pack_layers(ws: Workspace, name: str, folder: Path | None) -> tuple[list[tuple[Path, Any, str]], str]:
    """Where the pack `name` comes from for one world: its folders and modules, and which origin that is."""
    own = folder / "packs" / name if folder is not None else None
    if own is not None and (own / "pack.py").exists():
        mod = _import(own / "pack.py", f"embody_world_{folder.name}_pack_{name}", [folder, ws.root])
        if getattr(mod, "EXTENDS", False) is not True:
            return [(own, mod, name)], "world"
        base = ws.pack_dir(name)
        if not (base / "pack.py").exists():
            raise Rejected(f"{own / 'pack.py'} extends the pack {name!r}, and there is no {name!r} in {ws.packs_dir}",
                           hint="drop EXTENDS to make the world's pack the whole pack, or name a pack that is there: "
                                + (", ".join(ws.list_packs()) or "none"))
        return [(base, _import(base / "pack.py", f"embody_pack_{name}", [ws.root]), name),
                (own, mod, f"{name}.world")], "world+workspace"
    d = ws.pack_dir(name)
    if not (d / "pack.py").exists():
        where = f"{ws.packs_dir}" + (f" or {folder / 'packs'}" if folder is not None else "")
        raise Rejected(f"no pack {name!r} in {where}",
                       hint=("packs here: " + ", ".join(ws.list_packs())) if ws.list_packs() else "a pack is packs/<name>/pack.py plus scripts/")
    return [(d, _import(d / "pack.py", f"embody_pack_{name}", [ws.root]), name)], "workspace"


def _install(session: "Session", name: str, layers: list[tuple[Path, Any, str]], known: dict[str, str],
             shadowed: set[str], origin: str) -> dict[str, Any]:
    """One pack from one folder or more, later folders' files over earlier ones; each folder's define in order, the
    declarations merged under the pack's name, each folder's RULES under its own source."""
    raw: dict[str, str] = {}
    for d, _, _ in layers:
        raw.update(read_scripts(d))
    scripts = _define_raw(session, raw, known, shadowed)
    for _, mod, _ in layers:
        if hasattr(mod, "define"):
            mod.define(session)
    record_declares(session.world, name, *(mod for _, mod, _ in layers))
    for _, mod, source in layers:
        log_folder_rules(session, mod, source)
    return {"pack": name, "scripts": scripts, "from": origin}


def record_declares(world: Any, name: str, *mods: Any) -> None:
    """A pack's declarations (world.PACK_DECLARES) into the world's meta under `pack_declares`, written only when they
    changed, so a renew of the same code writes nothing. Several modules (a pack a world extends, then the world's)
    merge: lists join, a later text for the same key wins."""
    from .world import PACK_DECLARES
    decl: dict[str, Any] = {}
    for mod in mods:
        for k in PACK_DECLARES:
            v = getattr(mod, k, None)
            if not v:
                continue
            if isinstance(v, dict):
                decl[k] = {**decl.get(k, {}), **{str(a): str(b) for a, b in v.items()}}
            else:
                decl[k] = sorted(set(decl.get(k, [])) | {str(x) for x in v})
    have = dict(world.meta().get("pack_declares") or {})
    if have.get(name, {}) == decl:
        return
    if decl:
        have[name] = decl
    else:
        have.pop(name, None)
    world.set_meta({"pack_declares": have or None})


def log_folder_rules(session: "Session", mod: Any, source: str) -> int:
    """A pack's or a world folder's RULES = [{id, date, was, now, recheck, guide, retired}, ...] into the world's
    rules changelog, oldest first; what is logged already stays at its version. An entry's own `source` keeps the
    key it was first logged under, so a rule that moves from one pack to another is not news again. Returns how many
    were new."""
    from .ops import log_rules
    n = 0
    for entry in getattr(mod, "RULES", None) or []:
        n += not log_rules(session.world, entry, source=str(entry.get("source") or source)).get("unchanged")
    return n


def load_world(session: "Session", ref: str | Path, upgrade: bool = False, workspace: Workspace | None = None,
               hosted: bool = False) -> dict[str, Any]:
    """Build a world from its folder (or renew a live one with upgrade=True).

    A folder's build.py carries a WORLD manifest (id, name, seed, description, requires), `define(s)` for schemas,
    `populate(s)` for entities and `upgrade(s)` for additions. Scripts are the files in scripts/. Packs named in
    `requires` are installed first. A build replays changes.jsonl after populate. Upgrade runs the packs' define,
    the scripts, define and upgrade against the world the session points at: new code, same state and history.

    hosted=True also runs the folder's `host(s)` after populate or upgrade: how this world differs as a hosted
    place (its pace, its seats' lapse, timers scaled to real time). A build without one hosts as it is.

    A legacy single file with `build(session)` (or define/populate/upgrade) still loads as before.

    A load is one transaction: a rejection anywhere in it (a module, a placement, a pack) undoes all of it, so a world
    is never left half built or half upgraded. A line of changes.jsonl that fails is skipped and reported, as before."""
    ws = workspace or session.engine.workspace or Workspace(Path.cwd())
    target = ws.resolve(ref)
    if target.is_file() and target.name != "build.py":
        return _load_legacy(session, target, upgrade)
    eng, before = session.engine, session.world_id
    eng.store.begin()
    try:
        r = _load_folder(session, ws, target, upgrade, hosted)
        eng.store.commit()
        return r
    except BaseException as e:
        eng.store.rollback()
        eng._worlds.clear()  # reopened from the database: nothing in memory stays ahead of it
        eng.__dict__.pop("_far_cache", None)
        session.world_id = before
        if isinstance(e, Rejected):
            e.reason = f"{e.reason}. Nothing of this load was kept: the world is as it was before it began"
            e.args = (e.reason,)
        raise


def _load_folder(session: "Session", ws: Workspace, target: Path, upgrade: bool, hosted: bool) -> dict[str, Any]:
    folder = target if target.is_dir() else target.parent
    mod = _import(folder / "build.py", f"embody_world_{folder.name}", [folder, ws.root])
    manifest = getattr(mod, "WORLD", None)
    known: dict[str, str] = {}
    own = {sid for sid in read_scripts(folder) if not sid.startswith("_")}
    with session.building():
        if upgrade:
            if not session.world_id:
                raise Rejected("point the session at the world to upgrade first", hint="use(world_id)")
            packs = install_packs(session, ws, (manifest or {}).get("requires", []), known, own, folder)
            scripts = define_scripts(session, folder, known)
            if hasattr(mod, "define"):
                mod.define(session)
            if hasattr(mod, "upgrade"):
                mod.upgrade(session)
            ticks = standing_ticks(session.world)
            log_folder_rules(session, mod, "world")
            if hosted and hasattr(mod, "host"):
                mod.host(session)
            r = session.summary()
            r.update(upgraded=True, hosted=hosted, folder=str(folder), packs=[p["pack"] for p in packs], scripts=scripts)
            if ticks:
                r["ticks_added"] = ticks
            return r
        if manifest is None:
            if not hasattr(mod, "build"):
                raise Rejected(f"{folder / 'build.py'} has neither a WORLD manifest nor build(session)",
                               hint="WORLD = {'id': ..., 'name': ..., 'seed': 0, 'requires': []} plus define(s) and populate(s)")
            r = mod.build(session) or session.summary()
            r["folder"] = str(folder)
            return r
        wid = manifest.get("id") or folder.name
        if session.engine.store.get("world", None, wid):
            raise Rejected(f"world {wid!r} already exists", hint=f"load_world({wid!r}, upgrade=True) renews its code; fork_world or restore for a new game")
        session.create_world(manifest.get("name") or wid, seed=int(manifest.get("seed", 0)), id=wid,
                             description=manifest.get("description", ""))
        packs = install_packs(session, ws, manifest.get("requires", []), known, own, folder)
        scripts = define_scripts(session, folder, known)
        if hasattr(mod, "define"):
            mod.define(session)
        if hasattr(mod, "populate"):
            mod.populate(session)
        log_folder_rules(session, mod, "world")
        replayed, errors = replay_changes(session, ws, wid)
        if hosted and hasattr(mod, "host"):
            mod.host(session)
    git = ws.git_init(folder)
    r = session.summary()
    r.update(folder=str(folder), hosted=hosted, packs=[p["pack"] for p in packs], scripts=scripts, replayed=replayed, git=git)
    if errors:
        r["replay_errors"] = errors
    return r


def replay_changes(session: "Session", ws: Workspace, world_id: str) -> tuple[int, list[str]]:
    n, errors = 0, []
    for line in ws.changes(world_id):
        op = line.get("op")
        if op not in RECORDED_OPS:
            errors.append(f"line {n + 1}: unknown op {op!r}")
            continue
        try:
            getattr(session, op)(**line.get("args", {}))
            n += 1
        except Rejected as e:
            errors.append(f"{op}: {e}")
        except Exception as e:  # a bad line never stops the build
            errors.append(f"{op}: {type(e).__name__}: {e}")
    return n, errors


def standing_ticks(w: Any) -> int:
    """Every behavior a body's schema names, standing for that body: spawn schedules the ones its schema had then, so
    a pack that adds a behavior reaches the bodies already in a world here, on its next upgrade. The new tick fires
    one beat from now (the world's pace, else the schema's `every`). The dead get none. Returns how many were added."""
    have = {(i["entity_id"], (i["payload"] or {}).get("script")) for i in w.pending() if i["kind"] == "tick"}
    pace = w._row["meta"].get("pace") or {}
    wants: dict[str, list[dict[str, Any]]] = {}
    n = 0
    for e in w.find(limit=None):
        if e["type"] not in wants:
            wants[e["type"]] = w.schema_components(e["type"], "behaviors")
        if not wants[e["type"]] or e["state"].get("dead"):
            continue
        for b in wants[e["type"]]:
            if (e["id"], b["script"]) in have:
                continue
            every = float(pace.get(b["script"], b.get("every", 10)))
            w.schedule(every, "tick", entity=e["id"], payload={"script": b["script"], "always": bool(b.get("always"))},
                       every=every, log=False)
            n += 1
    return n


def _load_legacy(session: "Session", path: Path, upgrade: bool) -> dict[str, Any]:
    mod = _import(path, f"embody_world_{path.stem}", [path.parent])
    with session.building():
        if upgrade:
            if not hasattr(mod, "define"):
                raise Rejected(f"{path} has no define(session) function to upgrade with",
                               hint="split build into define(s) for scripts and schemas and populate(s) for entities")
            if not session.world_id:
                raise Rejected("point the session at the world to upgrade first", hint="use(world_id)")
            mod.define(session)
            if hasattr(mod, "upgrade"):
                mod.upgrade(session)
            r = session.summary()
            r["upgraded"] = True
            return r
        if not hasattr(mod, "build"):
            raise Rejected(f"{path} has no build(session) function",
                           hint="def build(s): s.create_world(...); s.define_schema(...); s.spawn(...)")
        return mod.build(session) or session.summary()


# ---- saves ---------------------------------------------------------------------------------------

SAVE_TABLES = ("schema", "script", "entity", "edge", "hyperedge", "event", "scheduled", "principal", "rules_change")


def save_world(engine: "Engine", world_id: str, path: Path) -> dict[str, Any]:
    """Everything the database holds about one world, as one JSON file."""
    st = engine.store
    row = st.get("world", None, world_id)
    if row is None:
        raise Rejected(f"no world {world_id!r}")
    data: dict[str, Any] = {"embody_save": 1, "world": dict(row), "tables": {}}
    for t in SAVE_TABLES:
        try:
            data["tables"][t] = [dict(r) for r in st.query(t, "world_id=?", (world_id,))]
        except Exception:
            data["tables"][t] = []
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, default=str), encoding="utf-8")
    return {"ok": True, "path": str(path), "world": world_id, "entities": len(data["tables"]["entity"]),
            "events": len(data["tables"]["event"])}


def restore_world(engine: "Engine", path: Path, id: str | None = None) -> dict[str, Any]:
    """A world from a save file, under its own id or a new one. Principals are not restored: nobody is in it."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("embody_save") != 1:
        raise Rejected(f"{path} is not an embody save")
    row = dict(data["world"])
    wid = id or row["id"]
    st = engine.store
    if st.get("world", None, wid):
        raise Rejected(f"world {wid!r} already exists", hint="restore(path, id=<new id>)")
    source = row["id"]
    row["id"] = wid
    meta = dict(row.get("meta") or {})
    meta["restored_from"] = {"path": str(path), "world": source}
    row["meta"] = meta
    st.begin()
    try:
        st.put("world", row)
        for t in SAVE_TABLES:
            if t == "principal":
                continue
            for r in data["tables"].get(t, []):
                r = dict(r)
                r["world_id"] = wid
                st.put(t, r)
        st.commit()
    except Exception:
        st.rollback()
        raise
    engine._worlds.pop(wid, None)
    return engine.world(wid).summary()
