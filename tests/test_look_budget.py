"""No tool floods an agent's context (Nate 2026-12-02: a player's look in a crowded place came back 115,000 characters,
two thirds of it each verb's doc said once a target). A look writes a verb's doc once, and over MCP every answer past
the budget comes back cut, with more() reading on; a program on /op still gets it whole."""

import asyncio
import json

from embody.mcp_server import build_server
from embody.ops import REPLY_PAGE
from tests.test_grants import owner
from tests.test_ops import engine_with_two_rooms

KNOCK = """def apply(ctx):
    return {'heard': 'a dull knock'}
"""


def _crowded(n: int = 150):
    eng, w, i = engine_with_two_rooms()
    gm = owner(eng)
    gm.define_script("knock", KNOCK)
    gm.define_schema("crate", extends="thing",
                     actions={"tap": {"script": "knock", "doc": "Knock on it to hear what it holds."}})
    gm.define_schema("bell", extends="thing", actions={"tap": {"script": "knock", "doc": "Ring it."}})
    gm.patch("Prisoner", {"playable": True})
    for k in range(n):
        gm.spawn("crate", "Cell", f"Crate {k}", state={"description": "a plain crate, nailed shut " * 8})
    gm.spawn("bell", "Cell", "Bell")
    return eng, i


def _tool(srv, name: str, args: dict) -> dict:
    r = asyncio.run(srv.call_tool(name, args))
    out = getattr(r, "structured_content", None) or getattr(r, "structuredContent", None)
    return out["result"]


def test_a_look_writes_each_verbs_doc_once():
    eng, i = _crowded(30)
    s = eng.session("nate")
    s.join("two-rooms", "Prisoner")
    b = s.perceive()
    taps = [a for a in b["affordances"] if a["verb"] == "tap"]
    assert len(taps) == 31 and b["verb_docs"]["tap"] == "Knock on it to hear what it holds."
    # the one thing that carries the verb its own way keeps its own doc on its row; the rest say nothing again
    assert [a["doc"] for a in taps if "doc" in a] == ["Ring it."]
    assert all("doc" not in a for a in b["affordances"] if a["verb"] != "tap")


def test_a_crowded_look_over_mcp_comes_back_cut_and_reads_on(tmp_path):
    eng, i = _crowded()
    srv = build_server(eng.session("nate"), tmp_path / "x.db", engine=eng)
    joined = _tool(srv, "join", {"world_id": "two-rooms", "entity": "Prisoner"})
    assert "more" in joined and len(json.dumps(joined)) < REPLY_PAGE["budget"] * 4 + 4000  # join is a look too
    b = _tool(srv, "perceive", {})
    assert len(json.dumps(b)) < REPLY_PAGE["budget"] * 4 + 4000
    # every key of the look stays (where it stands, the cursor), only what they hold is cut
    assert {"world", "cursor", "you", "here", "present", "affordances", "verb_docs"} <= set(b)
    present = next(c for c in b["more"]["cuts"] if c["path"] == "present")
    assert present["total"] == 153  # the crates, the bell, the cell's door and key and len(b["present"]) == present["shown"] < 153
    page = _tool(srv, "more", {"handle": b["more"]["handle"], "path": "present", "offset": present["shown"]})
    assert page["ok"] and page["value"][0]["name"].startswith(("Crate", "Bell")) and page["total"] == 153
    # inspect over MCP is held the same way; a short answer comes back whole
    cell = _tool(srv, "inspect", {"entity": "Cell"})
    assert "more" in cell and len(json.dumps(cell)) < REPLY_PAGE["budget"] * 4 + 4000
    key = _tool(srv, "inspect", {"entity": "Bell"})
    assert "more" not in key and key["name"] == "Bell"


def test_a_program_on_the_engine_still_gets_the_whole_look():
    eng, i = _crowded()
    s = eng.session("nate")
    s.join("two-rooms", "Prisoner")
    b = s.perceive()
    assert "more" not in b and len(b["present"]) == 153


def test_a_look_carries_the_last_exchanges_only_with_those_here():
    from tests.test_minds import ferry
    eng, gm = ferry()
    you = eng.session("you")
    you.join("ferry-at-dusk", "Traveler")
    you.act("talk", "Mara", {"about": "ferry"})
    mara = next(k for k in you.perceive()["knows"] if k["name"] == "Mara")
    assert mara["here"] is True and mara["last_exchanges"]
    gm.move("Traveler", "The Reeds")
    mara = next(k for k in you.perceive()["knows"] if k["name"] == "Mara")
    assert mara["here"] is False and "last_exchanges" not in mara and mara["count"] >= 1
    assert you.recall(about="Mara")["exchanges"]  # all that passed is one call away
