"""embody command line: the same ops, from a shell.

    embody worlds
    embody create "Harbor Town" --seed 3
    embody load worlds/harbor_town.py
    embody join harbor-town smuggler --as nate
    embody perceive
    embody act go tavern
    embody act say --param text="who is asking?"
    embody wait --timeout 20
    embody op define_schema --json '{"id": "door", "extends": "thing"}'
    embody serve --as gm --author        # MCP server on stdio

State that must survive between commands (which principal, which world) lives in
`.embody.json` beside the database. Agents should prefer the MCP server.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from pathlib import Path
from typing import Any

from .grants import default_url
from .ops import AUTHOR, OBSERVER, OPS, Engine, Rejected, Session, call
from .workspace import Workspace
from .workspace import load_world as _load_world

DEFAULT_DB = Path("embody.db")
LEGACY_DB = Path("worlds") / "embody.db"


def db_path(args: argparse.Namespace) -> Path:
    """--db, then $EMBODY_DB, then embody.db in the current folder (the workspace root). A workspace from before
    the folders, with its database at worlds/embody.db and none at the root, keeps working. On a hub's volume
    (`embody hub`: one file per world at <folder of $EMBODY_DB>/worlds/<world>.db), --world picks that world's own
    file, so `embody --world W invite ...` run inside the container writes where the world lives, not into the old single file."""
    given = args.db or os.environ.get("EMBODY_DB")
    world = getattr(args, "world", None)
    if not args.db and given and world and (Path(given).parent / "worlds" / f"{world}.db").is_file():
        given = str(Path(given).parent / "worlds" / f"{world}.db")
    if given:
        p = Path(given)
    elif not DEFAULT_DB.exists() and LEGACY_DB.exists():
        p = LEGACY_DB
    else:
        p = DEFAULT_DB
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def state_file(db: Path) -> Path:
    return db.parent / ".embody.json"


def load_state(db: Path) -> dict[str, Any]:
    f = state_file(db)
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_state(db: Path, st: dict[str, Any]) -> None:
    state_file(db).write_text(json.dumps(st, indent=2), encoding="utf-8")


def open_session(args: argparse.Namespace) -> tuple[Engine, Session, dict[str, Any]]:
    db = db_path(args)
    eng = Engine(db, workspace=os.environ.get("EMBODY_WORKSPACE"))  # the folder with worlds/ and packs/; default: the database's
    st = load_state(db)
    principal = getattr(args, "as_", None) or os.environ.get("EMBODY_AS") or st.get("principal") or "cli"
    caps = list(st.get("capabilities", {}).get(principal, []))
    if getattr(args, "author", False) and AUTHOR not in caps:
        caps.append(AUTHOR)
    if getattr(args, "observer", False) and OBSERVER not in caps:
        caps.append(OBSERVER)
    world = getattr(args, "world", None) or st.get("worlds", {}).get(principal)
    s = eng.session(principal, world_id=world if world and eng.store.get("world", None, world) else None,
                    capabilities=caps)
    st["principal"] = principal
    st.setdefault("capabilities", {})[principal] = caps
    return eng, s, st


def remember(db: Path, st: dict[str, Any], s: Session) -> None:
    if s.world_id:
        st.setdefault("worlds", {})[s.pid] = s.world_id
    st.setdefault("capabilities", {})[s.pid] = s.capabilities
    save_state(db, st)


# ---- rendering ---------------------------------------------------------------------------


def render_perceive(b: dict[str, Any]) -> str:
    out = [f"RULES CHANGED: {b['rules_notice']}"] if b.get("rules_notice") and not b.get("rules_said") else []
    you = b["you"]
    here = b["here"]
    if here:
        crumb = " / ".join(x["name"] for x in reversed(here["breadcrumb"]))
        out.append(f"== {here['name']} ({here['id']})  [{crumb}]  t={b['t']:g}")
        if here["state"].get("description"):
            out.append(here["state"]["description"])
    out.append(f"You are {you['name']} ({you['id']}, {you['type']})" +
               (f" at {you['pos']}" if you.get("pos") is not None else ""))
    st = {k: v for k, v in you["state"].items() if k not in ("description", "hidden")}
    if st:
        out.append("  " + ", ".join(f"{k}={json.dumps(v)}" for k, v in st.items()))
    if b["holding"]:
        out.append("Holding: " + ", ".join(f"{c['name']} ({c['id']})" for c in b["holding"]))
    if b["present"]:
        out.append("Here:")
        for c in b["present"]:
            tags = []
            if c.get("embodied_by"):
                tags.append(f"played by {c['embodied_by']}")
            if c.get("pos") is not None:
                tags.append(f"at {c['pos']}")
            if c.get("from_you"):
                tags.append(c["from_you"])
            desc = c["state"].get("description", "")
            out.append(f"  {c['name']} ({c['id']}, {c['type']})" + (f" [{'; '.join(tags)}]" if tags else "")
                       + (f": {desc}" if desc else ""))
    if b["exits"]:
        out.append("Exits:")
        for x in b["exits"]:
            via = ""
            if x.get("via"):
                st_ = "open" if x.get("open") else "closed"
                if x.get("locked"):
                    st_ += ", locked"
                via = f" via {x['via_name']} ({x['via']}, {st_})"
            out.append(f"  {x['name']} ({x['to']}){via}")
    if b["relations"]:
        out.append("Relations: " + "; ".join(
            f"{r['relation']} {r.get('direction', '')} {r.get('name') or r.get('participants')}" for r in b["relations"]))
    ok = [a for a in b["affordances"] if a["ok"]]
    no = [a for a in b["affordances"] if not a["ok"]]
    if ok:
        out.append("You can: " + ", ".join(f"{a['verb']} {a['target_name'] or ''}".strip() + f" ({a['target']})"
                                            if a["target"] else a["verb"] for a in ok))
    if no:
        out.append("Not now: " + "; ".join(f"{a['verb']} {a['target_name'] or ''}".strip() + f": {a['reason']}" for a in no[:8]))
    if b["events"]:
        out.append("Since you last looked:")
        for e in b["events"]:
            out.append("  " + render_event(e))
    if b.get("timed_out"):
        out.append("(nothing happened)")
    return "\n".join(out)


def parse_span(text: str) -> float:
    """'90s', '20m', '8h', '1.5h' or plain seconds, as real seconds."""
    t = str(text).strip().lower()
    mult = {"s": 1.0, "m": 60.0, "h": 3600.0, "d": 86400.0}.get(t[-1:], None)
    try:
        return float(t[:-1]) * mult if mult else float(t)
    except ValueError:
        raise SystemExit(f"--for {text!r}: say 90s, 20m or 8h") from None


def watch_local(s: Session, args: argparse.Namespace) -> dict[str, Any]:
    """`embody watch` on this machine's database: loop wait(until=...) until it fires or the time is up."""
    import time as _t
    end = _t.monotonic() + parse_span(args.for_)
    since = None
    while True:
        left = end - _t.monotonic()
        if args.until:
            r = s.wait(timeout=max(0.0, min(left, 60.0)), until=args.until, since=since, full=args.full)
        else:
            r = s.wait(timeout=max(0.0, min(left, 60.0)), full=args.full)
        if not r.get("timed_out") or left <= 60.0:
            return r
        since = r.get("since", since)


def render_minds(r: dict[str, Any]) -> str:
    """The minds table as lines: alerts first, then one line per character."""
    out = [f"ALERT {a}" for a in r["alerts"]] or ["no alerts"]
    for m in r["minds"]:
        who = (m["label"] or m["mind"]) if m["mind"] else "no mind"
        seat = ("seated" + (f", quiet {m['quiet_min']:g} min" if "quiet_min" in m else "")) if m["seated"] else (
            "lapsed" if m["mind"] else "")
        line = f"  {m['name']} ({m['id']}) at {m['place'] or 'nowhere'}: {who}" + (f", {seat}" if seat else "")
        if m.get("players_here"):
            line += f"; players here: {', '.join(m['players_here'])}"
        if m.get("owed"):
            line += f"; OWED {m['owed']['by']} {m['owed']['min']:g} min: {m['owed']['text'][:60]!r}"
        out.append(line)
    return "\n".join(out)


def rearm_line(args: argparse.Namespace) -> str:
    """The last line of every `embody watch`: the command that arms it again. A mind that stops without a watch is a
    seat nobody hears until someone wakes it."""
    def q(x: str) -> str:  # "heard('x')" reads better than shlex's 'heard('"'"'x'"'"')', and pastes the same
        if x and not set(x) & set(" \t'\"$`\\!*?;&|<>()[]{}#~"):
            return x
        return f'"{x}"' if not set(x) & set('"$`\\!') else shlex.quote(x)

    a = getattr(args, "argv_", None)
    return "re-arm before you stop: embody " + " ".join(q(x) for x in a) if a else ""


def render_watch(b: dict[str, Any]) -> str:
    """What a watcher prints: FIRED or TIME UP, then the light bundle; RULES CHANGED first while the seat is behind."""
    if b.get("rules_notice") and not b.get("rules_said"):
        b["rules_said"] = True  # render_perceive below would say it twice
        return f"RULES CHANGED: {b['rules_notice']}\n" + render_watch(b)
    if b.get("timed_out"):
        return (f"TIME UP at t={b['t']:g}: {b.get('until') or 'any event'} never came true"
                + (f"; here {b['here']}" if isinstance(b.get("here"), str) else "")
                + (f"; present: {', '.join(b['present'])}" if b.get("present") and isinstance(b["present"][0], str) else ""))
    head = f"FIRED: {b['until']}\n" if b.get("until") else ""
    if b.get("already"):
        head += f"ALREADY TRUE: {b.get('note', '')}\n"
    return head + (render_perceive(b) if "affordances" in b else render_wait(b))


def render_wait(b: dict[str, Any]) -> str:
    """The light bundle wait() returns: where, who, what happened."""
    out = [f"RULES CHANGED: {b['rules_notice']}"] if b.get("rules_notice") and not b.get("rules_said") else []
    here = b.get("here")
    head = f"== {here['name']} ({here['id']})" if here else "== nowhere"
    head += f"  t={b['t']:g}"
    if b.get("timed_out"):
        head += "  (nothing happened)"
    out.append(head)
    if b.get("ambient"):
        out.append("  " + ", ".join(f"{k}: {v}" for k, v in b["ambient"].items()))
    if b.get("present"):
        out.append("Here: " + ", ".join(f"{c['name']} ({c['id']})" for c in b["present"]))
    for e in b.get("events", []):
        out.append("  " + render_event(e))
    out.append(f"cursor {b['cursor']}")
    return "\n".join(out)


def render_event(e: dict[str, Any]) -> str:
    p = e["payload"]
    k = e["kind"]
    if k == "say" and p.get("low") and p.get("heard") is False:
        return f"{e['actor']} says something low" + (f" to {p['to']}" if p.get("to") else "")
    if k == "say" and p.get("too_far"):
        return (f"{e['actor']} " + ("shouts" if p.get("tone") == "shout" else "says") + " something"
                + (f" to {p['to']}" if p.get("to") else "") + ", too far off to catch the words")
    if k == "say":
        return (f"{e['actor']} " + ("shouts" if p.get("loud") else "says") + (" low" if p.get("low") else "")
                + f": {p.get('text', '')}")
    if k == "act":
        return f"{e['actor']} {p.get('verb')} {p.get('target') or ''}".strip()
    if k == "moved":
        return f"{e['target']} moved {p.get('from')} -> {p.get('to')}" + (f" {p.get('to_pos')}" if p.get("to_pos") else "")
    if k == "spawned":
        return f"{p.get('name') or p.get('type')} ({e['target']}) appeared in {p.get('parent')}"
    if k == "patched":
        return f"{e['target']} changed: " + ", ".join(f"{a}={json.dumps(v)}" for a, v in p.get("changes", {}).items())
    return f"{k} {e['actor'] or ''}->{e['target'] or ''} {json.dumps(p, ensure_ascii=False)}"


def render_act(r: dict[str, Any]) -> str:
    out = [f"ok: {r['verb']} {r.get('target') or ''}".strip()]
    if r.get("result") is not None:
        out.append(f"result: {json.dumps(r['result'])}")
    for e in r.get("events", []):
        if e["kind"] != "act":
            out.append("  " + render_event(e))
    for line in r.get("logs", []):
        out.append("  log: " + line)
    return "\n".join(out)


# The list ops that take a window, as CLI subcommands: name -> (op, help, [(flag, dest, type, default, help)]).
# `embody op <op> '<json>'` reaches the same ops with any argument.
PAGED_CLI = {
    "requests": ("requests", "(owner) seat requests on the world's page, newest first", [
        ("--limit", "limit", int, 50, "at most this many (1 to 500)"), ("--offset", "offset", int, 0, "skip this many"),
        ("--side", "side", str, "", "only this side (one side the oracle names)"),
        ("--state", "state", str, "", "only waiting, ready or closed")]),
    "flaws": ("flaws", "(owner) holes reported with report_flaw, newest first", [
        ("--limit", "limit", int, 50, "at most this many (1 to 500)"), ("--offset", "offset", int, 0, "skip this many"),
        ("--severity", "severity", str, "", "only low, medium or high")]),
    "asks": ("asks_to_owner", "asks made with ask_owner, newest first, with status and answer", [
        ("--limit", "limit", int, 50, "at most this many (1 to 500)"), ("--offset", "offset", int, 0, "skip this many"),
        ("--status", "status", str, "", "only this status (open, seen, escalated, answered, declined)"),
        ("--kind", "kind", str, "", "only this kind of ask"), ("--mine", "mine", bool, False, "only your own asks")]),
    "schemas": ("schemas", "the kinds of thing this world defines", [
        ("--limit", "limit", int, None, "at most this many (default all)"), ("--offset", "offset", int, 0, "skip this many"),
        ("--extends", "extends", str, "", "only kinds that extend this one"), ("--sort", "sort", str, "", "sort by id or extends (descending: --sort=-field)")]),
    "scripts": ("scripts", "the scripts this world stores", [
        ("--limit", "limit", int, None, "at most this many (default all)"), ("--offset", "offset", int, 0, "skip this many"),
        ("--name", "name", str, "", "only ids containing this"), ("--sort", "sort", str, "", "sort by id, version or lines (descending: --sort=-field)")]),
    "timers": ("timers", "what is scheduled and when", [
        ("--limit", "limit", int, None, "at most this many (default all)"), ("--offset", "offset", int, 0, "skip this many"),
        ("--sort", "sort", str, "", "sort by a field, e.g. at or -in (descending: --sort=-field)")]),
    "programs": ("programs", "the verbs put on a thing, or what your frames have made", [
        ("--thing", "thing", str, None, "the verbs on this thing"), ("--frame", "frame", str, None, "(owner) one frame's made verbs"),
        ("--limit", "limit", int, None, "at most this many (default all)"), ("--offset", "offset", int, 0, "skip this many")]),
}


def _paged_parser(sub: Any) -> None:
    for name, (_op, help_, flags) in PAGED_CLI.items():
        c = sub.add_parser(name, help=help_)
        for flag, dest, typ, default, text in flags:
            if typ is bool:
                c.add_argument(flag, dest=dest, action="store_true", help=text)
            else:
                c.add_argument(flag, dest=dest, type=typ, default=default, help=text)


def emit(args: argparse.Namespace, data: Any, text: str | None = None) -> None:
    if getattr(args, "json", False) or text is None:
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    else:
        print(text)


def fail(args: argparse.Namespace, r: dict[str, Any]) -> int:
    if getattr(args, "json", False):
        print(json.dumps(r, indent=2, ensure_ascii=False))
    else:
        msg = f"rejected: {r['reason']}"
        if r.get("hint"):
            msg += f"\n  hint: {r['hint']}"
        if r.get("alternatives"):
            msg += "\n  you could: " + ", ".join(r["alternatives"][:10])
        print(msg, file=sys.stderr)
    return 2


def parse_params(items: list[str] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for it in items or []:
        if "=" not in it:
            raise SystemExit(f"--param wants key=value, got {it!r}")
        k, v = it.split("=", 1)
        try:
            out[k] = json.loads(v)
        except json.JSONDecodeError:
            out[k] = v
    return out


# ---- world files -------------------------------------------------------------------


def load_world(session: Session, ref: str | Path, upgrade: bool = False, hosted: bool = False) -> dict[str, Any]:
    """Build a world from its folder under <workspace>/worlds, or renew a live one with upgrade=True.

    `ref` is a world id (the folder name), a folder, a build.py, or a legacy single-file world. The folder's
    build.py carries a WORLD manifest and define/populate/upgrade; scripts are the files in its scripts/; packs it
    `requires` come from <workspace>/packs. hosted=True also runs the build's host(s). See embody.workspace."""
    return _load_world(session, ref, upgrade=upgrade, hosted=hosted)


def load_world_file(session: Session, path: Path, upgrade: bool = False) -> dict[str, Any]:
    """The old name: a path to a world file or folder."""
    return _load_world(session, path, upgrade=upgrade)


def init_workspace(root: Path) -> dict[str, Any]:
    """Make a folder a workspace: worlds/, packs/, a .gitignore for the database, an .mcp.json for the agent."""
    made = []
    for sub in ("worlds", "packs"):
        p = root / sub
        if not p.exists():
            p.mkdir(parents=True)
            made.append(str(p))
    gi = root / ".gitignore"
    lines = ["embody.db", "embody.db-journal", "*.db-shm", "*.db-wal", ".embody.json", "mirror/", "__pycache__/"]
    have = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
    add = [ln for ln in lines if ln not in have]
    if add:
        with gi.open("a", encoding="utf-8") as f:
            if have and have[-1].strip():
                f.write("\n")
            f.write("\n".join(add) + "\n")
        made.append(str(gi))
    mcp = root / ".mcp.json"
    if not mcp.exists():
        mcp.write_text(json.dumps({"mcpServers": {"embody": {"command": "embody", "args": ["serve", "--as", "claude", "--author"]}}},
                                  indent=2) + "\n", encoding="utf-8")
        made.append(str(mcp))
    ws = Workspace(root)
    return {"ok": True, "root": str(root), "made": made, "worlds": [w["id"] for w in ws.list_worlds()], "packs": ws.list_packs(),
            "hint": "create_world(name, id=...) makes worlds/<id>/ with a build.py; load_world(id) builds it into embody.db"}


# ---- commands --------------------------------------------------------------------------


def _utf8_out() -> None:
    """Print UTF-8 whatever the console's code page: a Windows console's cp1252 cannot print a '≈' in someone's note,
    and an `embody watch` that crashed on one line kept losing its door and watched nothing."""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8_out()
    ap = argparse.ArgumentParser(prog="embody", description="A deterministic world engine for agents.")
    ap.add_argument("--db", help=f"database file (default {DEFAULT_DB} or $EMBODY_DB)")
    ap.add_argument("--as", dest="as_", help="principal id (default $EMBODY_AS, then the last used)")
    ap.add_argument("--world", help="world id (default: the last one this principal used)")
    ap.add_argument("--author", action="store_true", help="grant this principal the author capability")
    ap.add_argument("--observer", action="store_true", help="grant the observer capability")
    ap.add_argument("--json", action="store_true", help="machine output")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("worlds", help="list worlds")
    c = sub.add_parser("create", help="create an empty world (author)")
    c.add_argument("name")
    c.add_argument("--seed", type=int, default=0)
    c.add_argument("--id")
    c.add_argument("--description", default="")
    c = sub.add_parser("load", help="build a world from worlds/<id>/build.py (author)")
    c.add_argument("ref", help="a world id, a world folder, or a world file")
    c.add_argument("--upgrade", action="store_true",
                   help="run the packs, scripts, define and upgrade against the current world: new code, same state")
    c.add_argument("--hosted", action="store_true",
                   help="also run the build's host(s): the world as a hosted place (pace, lapse, real-time timers)")
    c = sub.add_parser("init", help="make this folder a workspace: worlds/, packs/, .gitignore, .mcp.json")
    c = sub.add_parser("save", help="write this world's state to worlds/<id>/saves/<name>.json (author)")
    c.add_argument("name", nargs="?")
    c = sub.add_parser("restore", help="a world from a save file (author)")
    c.add_argument("path")
    c.add_argument("--id", help="restore under a new id")
    c = sub.add_parser("use", help="point at a world without embodying")
    c.add_argument("world_id")
    c = sub.add_parser("join", help="embody an entity")
    c.add_argument("world_id")
    c.add_argument("entity", help="id or unique name")
    sub.add_parser("leave", help="release the entity you embody")
    c = sub.add_parser("perceive", help="what you sense from where you are")
    c.add_argument("--from", dest="from_entity", help="(author/observer) perceive from another entity")
    c.add_argument("--cursor", type=int)
    c = sub.add_parser("inspect", help="one entity in full")
    c.add_argument("entity")
    c.add_argument("--limit", type=int, default=None, help="contents and relations: at most this many (default all)")
    c.add_argument("--offset", type=int, default=0, help="contents and relations: skip this many")
    c = sub.add_parser("find", help="search entities")
    c.add_argument("--type")
    c.add_argument("--name")
    c.add_argument("--under")
    c.add_argument("--limit", type=int, default=30)
    c.add_argument("--offset", type=int, default=0)
    c = sub.add_parser("history", help="events")
    c.add_argument("--since", type=int, default=0)
    c.add_argument("--kinds", nargs="*")
    c.add_argument("--touching")
    c.add_argument("--limit", type=int, default=50)
    c = sub.add_parser("act", help="do a verb, optionally on a target")
    c.add_argument("verb")
    c.add_argument("target", nargs="?")
    c.add_argument("--param", action="append", help="key=value (value parsed as JSON when possible)")
    c = sub.add_parser("say", help="speak; everyone in your place hears")
    c.add_argument("text")
    c.add_argument("--reach", type=int, default=1)
    c.add_argument("--to", help="who you address (name or id); without it the room hears")
    c.add_argument("--low", action="store_true", help="only those within a few metres hear the words")
    c.add_argument("--loud", action="store_true", help="shout it: carries further where the world sets a voice range")
    c = sub.add_parser("wait", help="block until something happens near you")
    c.add_argument("--timeout", type=float, default=30)
    c.add_argument("--kinds", nargs="*")
    c.add_argument("--full", action="store_true", help="return the whole perceive bundle, not the light one")
    c.add_argument("--present", action="store_true", help="you are in the scene: your away lines stay quiet meanwhile")
    c = sub.add_parser("watch", help="wait for a condition, for hours if need be, then print what happened and exit: "
                                      "embody watch --door .mcp.json --until \"came('Mara')\" --for 8h")
    c.add_argument("--until", default="", help="the condition, one expression (see wait's until); empty: any event near you")
    c.add_argument("--for", dest="for_", default="1h", help="how long to watch in real time: 90s, 20m, 8h (default 1h)")
    c.add_argument("--door", help="a .mcp.json (or a file with the URL and 'Bearer <token>'), or the server's URL with the "
                                  "token in EMBODY_TOKEN: watch a hosted world over its door")
    c.add_argument("--server", help="which server in the .mcp.json (default: the first http one)")
    c.add_argument("--principal", help="watch as this sub-principal of the connection (a mind run over the same grant)")
    c.add_argument("--rejoin", action="store_true", help="if the seat lapsed, take it again with join() and keep watching")
    c.add_argument("--full", action="store_true", help="print the whole perceive bundle when it fires")
    c.add_argument("--world", default=argparse.SUPPRESS, help="which world (also accepted before watch)")
    c.add_argument("--as", dest="as_", default=argparse.SUPPRESS)
    c.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    c = sub.add_parser("minds", help="the minds table (owner, author, narrator): each character a mind runs or should, "
                                      "its seat, minutes quiet, players waiting on it, and the alerts")
    c.add_argument("--quiet", type=float, default=40, help="alert on a mind quiet this many real minutes (default 40)")
    c.add_argument("--owed", type=float, default=10, help="alert on a player owed an answer this long (default 10)")
    c.add_argument("--limit", type=int, default=None, help="rows: at most this many (alerts are always whole)")
    c.add_argument("--offset", type=int, default=0, help="rows: skip this many")
    c.add_argument("--seated", choices=["yes", "no"], default=None, help="only minds whose seat is held (yes) or not (no)")
    c.add_argument("--where", default="", help="only minds at this place")
    c.add_argument("--sort", default="", help="sort by a field, e.g. quiet_min or -quiet_min (descending: --sort=-field)")
    c = sub.add_parser("clock", help="show or set the world clock (author to set)")
    c.add_argument("--run", action="store_true")
    c.add_argument("--pause", action="store_true")
    c.add_argument("--rate", type=float)
    c.add_argument("--step", type=float, help="advance world time by this many seconds")
    c.add_argument("--turn", type=float, help="seconds each act moves a paused world (0: off)")
    c.add_argument("--drivers", nargs="*", default=None, help="whose acts move it: players, or principal ids (none: all)")
    c.add_argument("--catch-up", choices=["on", "off"], default=None, help="a long paused step replays every beat")
    c = sub.add_parser("mirror", help="write the markdown projection (author)")
    c.add_argument("--path")
    sub.add_parser("summary", help="world summary")
    c = sub.add_parser("op", help="call any op by name with JSON arguments")
    c.add_argument("name", help="one of: " + ", ".join(OPS))
    c.add_argument("--json-args", dest="json_args", default="{}", help="JSON object of keyword arguments")
    c = sub.add_parser("serve", help="run the MCP server: on stdio (embody serve --as gm --author), or hosted with "
                                     "--http (bearer grants only; embody invite makes them)")
    c.add_argument("--name", default="")
    c.add_argument("--http", action="store_true", help="serve streamable HTTP at /mcp instead of stdio")
    c.add_argument("--host", default="127.0.0.1", help="bind address for --http (0.0.0.0 for a public host)")
    c.add_argument("--port", type=int, default=8900)
    c.add_argument("--url", help="the public URL printed into invites (default http://host:port/mcp, or $EMBODY_URL)")
    c.add_argument("--site", help="a folder served at / beside the door (default $EMBODY_SITE, or worlds/<world>/site)")
    c.add_argument("--log-level", dest="log_level", default=None)

    c = sub.add_parser("hub", help="host many worlds on one port: one `serve` per world, each on its own database file "
                                   "(EMBODY_WORLDS=a,b embody hub --data /data); src/embody/hub.py has the routing")
    c.add_argument("--worlds", help="the worlds, comma-separated, the first the default (default $EMBODY_WORLDS)")
    c.add_argument("--data", help="the folder for worlds/<id>.db, hub.json and maintenance/ (default the folder of $EMBODY_DB)")
    c.add_argument("--domains", help="host=world,host=world (default $EMBODY_DOMAINS, then hub.json)")
    c.add_argument("--remotes", help="world=https://its-server,... for worlds that run elsewhere (default $EMBODY_REMOTES)")
    c.add_argument("--legacy", help="the old single database to move into the first world's file (default <data>/embody.db)")
    c.add_argument("--host", default="0.0.0.0")
    c.add_argument("--port", type=int, default=None, help="default $PORT, else 8900")
    c.add_argument("--base-port", dest="base_port", type=int, default=9100, help="the first world's own port, on 127.0.0.1")
    c.add_argument("--log-level", dest="log_level", default=None)

    c = sub.add_parser("invite", help="(owner) make a grant and print the link to send: embody --author --world W invite player --entity reeve --label Sam")
    c.add_argument("role", help="owner (the host's own agent), author, builder, narrator, player, mind or observer")
    c.add_argument("--entity", help="the seat kept for them (player) or the NPC they hold (mind)")
    c.add_argument("--brief", default="", help="your word to this guest alone: orders, a first goal; rides the paste and their join()")
    c.add_argument("--scope", nargs="*", default=None, help="(mind) more entities they hold")
    c.add_argument("--template", help="the template their new character may use")
    c.add_argument("--label", default="", help="who this is for; becomes their principal id")
    c.add_argument("--expires", type=float, help="hours until the token stops working")
    c.add_argument("--url", help="server URL for the paste (default $EMBODY_URL)")
    c.add_argument("--principal", help="their principal id (default from the label)")
    c.add_argument("--parts", nargs="*", default=None, help="the world's own parts they play (angel, demon...): which handbook pages they read")
    c.add_argument("--under", help="(builder, narrator, author) the entity whose subtree the grant may change")
    c.add_argument("--types", nargs="*", default=None, help="the types the grant may spawn (default any)")
    c.add_argument("--scripts", help="the prefix of the grant's scripts, schemas and event kinds")
    _paged_parser(sub)
    c = sub.add_parser("grants", help="(owner) list the grants on the world, without tokens")
    c.add_argument("--limit", type=int, default=None, help="at most this many (default all)")
    c.add_argument("--offset", type=int, default=0, help="skip this many")
    c.add_argument("--role", default=None, help="only this role (player, mind, owner, ...)")
    c.add_argument("--active", choices=["yes", "no"], default=None, help="only active (yes) or ended (no) grants")
    c = sub.add_parser("revoke", help="(owner) end a grant")
    c.add_argument("id")
    c = sub.add_parser("hold-seat", help="(owner) hold a player's or a mind's grant to one seat, or to none")
    c.add_argument("grant")
    c.add_argument("--body", default=None, help="the body it may sit in (omit: nowhere)")
    c.add_argument("--why", default="", help="the line the holder reads when another seat is refused")
    c.add_argument("--release", action="store_true", help="give the grant back its own seats")
    c = sub.add_parser("seats", help="the open seats and templates of the world")
    c.add_argument("--limit", type=int, default=None, help="seats: at most this many (default all)")
    c.add_argument("--offset", type=int, default=0, help="seats: skip this many")
    c.add_argument("--held", choices=["yes", "no"], default=None, help="only seats held (yes) or not (no)")
    c.add_argument("--type", default="", help="only this type of seat")
    c.add_argument("--place", default="", help="only seats at this place")
    c.add_argument("--sort", default="", help="sort by a field, e.g. name or -type (descending: --sort=-field)")
    # the global flags again on every subcommand, so they may follow it (`embody serve --as claude --author` is how
    # .mcp.json files are written); a subcommand that already has one keeps its own
    for p in sub.choices.values():
        have = {o for a in p._actions for o in a.option_strings}
        for flags, kw in ((("--db",), {}), (("--as",), {"dest": "as_"}), (("--world",), {}),
                          (("--author",), {"action": "store_true"}), (("--observer",), {"action": "store_true"}),
                          (("--json",), {"action": "store_true"})):
            if not have & set(flags):
                p.add_argument(*flags, default=argparse.SUPPRESS, **kw)

    args = ap.parse_args(argv)
    args.argv_ = list(sys.argv[1:] if argv is None else argv)
    if args.cmd == "serve":
        from .mcp_server import serve
        return serve(args)
    if args.cmd == "hub":
        from .hub import main as hub_main
        return hub_main(args)
    if args.cmd == "watch" and args.door:
        from .watch_door import watch_door
        return watch_door(args)

    eng, s, st = open_session(args)
    db = db_path(args)
    try:
        if args.cmd == "worlds":
            ws = s.worlds()
            emit(args, ws, "\n".join(f"{w['id']:20} {w['name']:24} entities={w['entities']} t={w['t']:g}"
                                     + (" running" if w["running"] else "") for w in ws) or "no worlds yet")
        elif args.cmd == "create":
            r = s.create_world(args.name, seed=args.seed, id=args.id, description=args.description)
            emit(args, r, f"created {r['id']} ({r['name']}), root {r['root']}")
        elif args.cmd == "load":
            r = load_world(s, args.ref, upgrade=args.upgrade, hosted=args.hosted)
            added = f" (+{r['ticks_added']} standing ticks)" if r.get("ticks_added") else ""  # ahead of the cut below
            emit(args, r, f"{'upgraded' if args.upgrade else 'loaded'}{' (hosted)' if args.hosted else ''} {s.world_id}{added}: "
                          f"{json.dumps(r, default=str)[:400]}")
        elif args.cmd == "init":
            r = init_workspace(Path.cwd())
            emit(args, r, f"workspace at {r['root']}: made {len(r['made'])} item(s); worlds {r['worlds'] or 'none'}, packs {r['packs'] or 'none'}")
        elif args.cmd == "save":
            r = s.save(args.name)
            emit(args, r, f"saved {r['world']} to {r['path']} ({r['entities']} entities, {r['events']} events)")
        elif args.cmd == "restore":
            r = s.restore(args.path, id=args.id)
            emit(args, r, f"restored {r['id']} ({r['name']}), {r['entities']} entities")
        elif args.cmd == "use":
            emit(args, s.use(args.world_id))
        elif args.cmd == "join":
            b = s.join(args.world_id, args.entity)
            emit(args, b, render_perceive(b))
        elif args.cmd == "invite":
            eng.public_url = args.url or default_url()
            r = s.invite(args.role, entity=args.entity, template=args.template, label=args.label, expires=args.expires,
                         principal=args.principal, scope=args.scope, brief=args.brief, parts=args.parts,
                         limits={k: v for k, v in (("under", args.under), ("types", args.types), ("scripts", args.scripts))
                                 if v is not None} or None)
            emit(args, r, f"grant {r['id']} for {r['principal']} ({r['role']}). Send them this:\n\n{r['paste']}"
                 + (f"\n\n(What the link serves, in case they cannot fetch it:\n\n{r['page']})" if r.get("link") else ""))
        elif args.cmd == "grants":
            r = s.grants(limit=args.limit, offset=args.offset, role=args.role,
                         active=None if args.active is None else args.active == "yes")
            emit(args, r, "\n".join(f"{g['id']:10} {g['role']:9} {g['principal_id']:24} seat={g['entity_id'] or '-':8} "
                                    f"{'active' if g['active'] else 'ended'}" + (f" in as {g['embodying']}" if g['embodying'] else "")
                                    for g in r) or "no grants")
        elif args.cmd == "revoke":
            emit(args, s.revoke(args.id))
        elif args.cmd == "hold-seat":
            emit(args, s.hold_seat(args.grant, body=args.body, why=args.why, release=args.release))
        elif args.cmd == "seats":
            r = s.seats(limit=args.limit, offset=args.offset,
                        held=None if args.held is None else args.held == "yes",
                        type=args.type, place=args.place, sort=args.sort)
            emit(args, r, "\n".join(f"{x['id']:6} {x['name']:20} {x['type']:10} at {x['place'] or '-':16} "
                                    + ("open" if x["open"] else ("held by " + x["embodied_by"] if x["embodied_by"] else "kept"))
                                    for x in r["seats"]) + ("\ntemplates: " + ", ".join(t["template"] for t in r["templates"])
                                                            if r["templates"] else ""))
        elif args.cmd == "leave":
            emit(args, s.leave())
        elif args.cmd == "perceive":
            b = s.perceive(cursor=args.cursor, from_entity=args.from_entity)
            emit(args, b, render_perceive(b))
        elif args.cmd == "inspect":
            emit(args, s.inspect(args.entity, limit=args.limit, offset=args.offset))
        elif args.cmd == "find":
            r = s.find(type=args.type, name=args.name, under=args.under, limit=args.limit, offset=args.offset)
            emit(args, r, "\n".join(f"{c['id']:6} {c['type']:12} {c['name']}" for c in r) or "nothing")
        elif args.cmd == "history":
            r = s.history(since=args.since, kinds=args.kinds, touching=args.touching, limit=args.limit)
            emit(args, r, "\n".join(f"{e['seq']:5} t={e['t']:g} " + render_event(e) for e in r) or "nothing yet")
        elif args.cmd == "act":
            r = s.act(args.verb, args.target, parse_params(args.param))
            emit(args, r, render_act(r))
        elif args.cmd == "say":
            emit(args, s.say(args.text, reach=args.reach, to=args.to, low=args.low, loud=args.loud), "said.")
        elif args.cmd == "wait":
            b = s.wait(timeout=args.timeout, kinds=args.kinds, full=args.full, present=args.present)
            emit(args, b, render_perceive(b) if args.full else render_wait(b))
        elif args.cmd == "watch":
            try:
                r = watch_local(s, args)
            except Rejected as x:
                raise Rejected(x.reason, hint=f"{x.hint + '; ' if x.hint else ''}fix the condition, then "
                                              f"{rearm_line(args).replace('re-arm before you stop: ', '')}") from None
            r["rearm"] = rearm_line(args)
            emit(args, r, render_watch(r) + "\n" + r["rearm"])
        elif args.cmd == "minds":
            r = s.minds(quiet_min=args.quiet, owed_min=args.owed, limit=args.limit, offset=args.offset,
                        seated=None if args.seated is None else args.seated == "yes", where=args.where, sort=args.sort)
            emit(args, r, render_minds(r))
        elif args.cmd == "clock":
            run = True if args.run else (False if args.pause else None)
            r = s.clock(run=run, rate=args.rate, step=args.step, turn=args.turn, drivers=args.drivers,
                        catch_up=None if args.catch_up is None else args.catch_up == "on")
            emit(args, r, f"t={r['t']:g} running={r['running']} rate={r['rate']:g} pending={r['pending']}"
                 + (f"\n" + "\n".join("  " + render_event(e) for e in r["events"]) if r.get("events") else ""))
        elif args.cmd == "mirror":
            r = s.mirror(args.path)
            emit(args, r, f"mirror at {r['root']}: {r['files']} files, {r['removed']} removed")
        elif args.cmd == "summary":
            emit(args, s.summary())
        elif args.cmd in PAGED_CLI:
            op, _help, flags = PAGED_CLI[args.cmd]
            kw = {dest: getattr(args, dest) for _f, dest, _t, _d, _h in flags}
            if "mine" in kw and not kw["mine"]:
                kw.pop("mine")  # asks_to_owner takes mine only when it is asked for
            for k in [k for k, v in kw.items() if v in ("", None) and k not in ("limit",)]:
                kw.pop(k)  # an empty filter or an unset window is not passed: the op's own default applies
            r = call(s, op, **kw)
            if isinstance(r, dict) and r.get("ok") is False and "reason" in r:
                remember(db, st, s)
                return fail(args, r)
            emit(args, r)
        elif args.cmd == "op":
            kw = json.loads(args.json_args)
            r = call(s, args.name, **kw)
            if isinstance(r, dict) and r.get("ok") is False and "reason" in r:
                remember(db, st, s)
                return fail(args, r)
            emit(args, r)
        remember(db, st, s)
        return 0
    except Rejected as r:
        remember(db, st, s)
        return fail(args, r.to_dict())


if __name__ == "__main__":
    sys.exit(main())
