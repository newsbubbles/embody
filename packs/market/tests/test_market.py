"""Market: bids and offers in escrow, matched by price then time at the waiting order's price, partial fills, cancel,
collect and delivery, the book and the tape, refusals that say what they need, and no unit made or lost."""

import shutil
from pathlib import Path

import pytest

from embody.cli import load_world
from embody.ops import AUTHOR, Engine, Rejected

REPO = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())

BUILD = '''
WORLD = {"id": "stalls", "name": "Stalls", "seed": 3, "description": "A square with a board, and a lane.",
         "requires": ["market"]}

def define(s):
    s.define_schema("board", extends="market", doc="A trading board.", state={"pays": "bead", "tick": 1})

def populate(s):
    root = s.summary()["root"]
    sq = s.spawn("place", root, "Square")["id"]
    lane = s.spawn("place", root, "Lane")["id"]
    s.spawn("board", sq, "Board")
    s.spawn("market", sq, "Grain Board", state={"pays": "bead", "goods": ["grain"], "tick": 5, "deliver": True,
                                                  "anonymous": False})
    s.spawn("market", sq, "Bare Board")
    for name, where in [("Ada", sq), ("Bo", sq), ("Cy", sq), ("Di", lane)]:
        b = s.spawn("creature", where, name, state={"playable": True})["id"]
        s.spawn("thing", b, "Bead", state={"portable": True, "count": 200, "bulk": 0})
        s.spawn("thing", b, "Salt", state={"portable": True, "count": 50, "bulk": 0})
        s.spawn("thing", b, "Rye", state={"portable": True, "count": 40, "bulk": 0, "kind": "grain"})
    s.clock(run=False)
'''


def world(tmp_path):
    ws = tmp_path / "ws"
    shutil.copytree(REPO / "packs" / "market", ws / "packs" / "market", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    (ws / "worlds" / "stalls").mkdir(parents=True)
    (ws / "worlds" / "stalls" / "build.py").write_text(BUILD, encoding="utf-8")
    eng = Engine(None, workspace=ws, record=False)
    gm = eng.session("gm", capabilities=[AUTHOR])
    load_world(gm, "stalls")
    seats = {}
    for n in ["Ada", "Bo", "Cy", "Di"]:
        seats[n] = eng.session(n.lower())
        seats[n].join("stalls", n)
    return eng, gm, seats


def has(gm, who, what):
    w = gm.world
    body = gm.inspect(who)["id"]
    return sum(int(c["state"].get("count") or 1) for c in w.children(body)
               if c["name"].lower() == what or str(c["state"].get("kind") or "").lower() == what)


def everywhere(gm, what):
    w = gm.world
    return sum(int(e["state"].get("count") or 1) for e in w.find(name=what, limit=None) if e["name"].lower() == what)


def bid(s, good, qty, price, on="Board"):
    return s.act("bid", on, params={"good": good, "qty": qty, "price": price})["result"]


def offer(s, good, qty, price, on="Board"):
    return s.act("offer", on, params={"good": good, "qty": qty, "price": price})["result"]


def test_an_offer_waits_and_a_bid_takes_it_at_the_waiting_price(tmp_path):
    eng, gm, s = world(tmp_path)
    o = offer(s["Ada"], "Salt", 10, 5)
    assert (o["traded"], o["left"]) == (0, 10) and o["id"]
    assert has(gm, "Ada", "salt") == 40  # ten held in escrow, not in her hands
    b = bid(s["Bo"], "salt", 4, 6)
    assert (b["traded"], b["left"], b["paid"], b["mean_price"]) == (4, 0, 20, 5)  # the offer's price, not the bid's
    assert has(gm, "Bo", "salt") == 54 and has(gm, "Bo", "bead") == 180
    assert has(gm, "Ada", "bead") == 200  # what her waiting order earned waits at the board
    mine = s["Ada"].act("orders", "Board")["result"]
    assert mine["orders"][0]["left"] == 6 and mine["to_collect"] == [{"name": "Bead", "count": 20}]
    got = s["Ada"].act("collect", "Board")["result"]
    assert got["collected"] == [{"name": "Bead", "count": 20}] and has(gm, "Ada", "bead") == 220
    book = s["Cy"].act("book", "Board", params={"good": "salt"})["result"]
    assert book["offers"] == [{"price": 5, "qty": 6, "orders": 1}] and book["bids"] == []
    assert (book["best_offer"], book["last"], book["trades"]) == (5, 5, 1)
    with pytest.raises(Rejected, match="nothing waits for you"):
        s["Ada"].act("collect", "Board")


def test_best_price_first_then_who_came_first(tmp_path):
    eng, gm, s = world(tmp_path)
    offer(s["Ada"], "salt", 5, 7)
    offer(s["Cy"], "salt", 5, 5)
    offer(s["Ada"], "salt", 5, 5)
    b = bid(s["Bo"], "salt", 12, 8)
    assert [(f["order"], f["qty"], f["price"]) for f in b["fills"]] == [(2, 5, 5), (3, 5, 5), (1, 2, 7)]
    assert b["paid"] == 64 and b["left"] == 0
    book = s["Bo"].act("book", "Board", params={"good": "salt"})["result"]
    assert book["offers"] == [{"price": 7, "qty": 3, "orders": 1}]
    # a bid that rests; an offer under it sells to the highest bid first, at the bid's price
    bid(s["Cy"], "salt", 3, 4)
    bid(s["Bo"], "salt", 3, 6)
    o = offer(s["Ada"], "salt", 4, 3)
    assert [(f["qty"], f["price"]) for f in o["fills"]] == [(3, 6), (1, 4)] and o["earned"] == 22
    book = s["Bo"].act("book", "Board", params={"good": "salt"})["result"]
    assert book["bids"] == [{"price": 4, "qty": 2, "orders": 1}] and book["spread"] == 3


def test_escrow_holds_what_is_up_and_cancel_gives_it_back(tmp_path):
    eng, gm, s = world(tmp_path)
    bid(s["Bo"], "salt", 30, 6)
    assert has(gm, "Bo", "bead") == 20
    with pytest.raises(Rejected, match="needs 30 bead in your hands; you hold 20"):
        bid(s["Bo"], "salt", 5, 6)
    offer(s["Bo"], "salt", 5, 9)
    out = s["Bo"].act("cancel", "Board", params={"good": "salt"})["result"]
    assert out["count"] == 2 and has(gm, "Bo", "bead") == 200 and has(gm, "Bo", "salt") == 50
    with pytest.raises(Rejected, match="no order here that fits"):
        s["Bo"].act("cancel", "Board")
    one = bid(s["Bo"], "salt", 1, 1)
    bid(s["Bo"], "salt", 1, 2)
    out = s["Bo"].act("cancel", "Board", params={"order": one["id"]})["result"]
    assert [c["order"] for c in out["cancelled"]] == [one["order"]]
    assert s["Bo"].act("orders", "Board")["result"]["count"] == 1
    with pytest.raises(Rejected, match="no order here that fits"):
        s["Ada"].act("cancel", "Board", params={"order": one["order"] + 1})  # never another's


def test_you_never_trade_with_yourself(tmp_path):
    eng, gm, s = world(tmp_path)
    offer(s["Ada"], "salt", 5, 5)
    b = bid(s["Ada"], "salt", 5, 6)
    assert b["traded"] == 0 and b["left"] == 5
    b = bid(s["Bo"], "salt", 5, 6)
    assert b["traded"] == 5 and b["fills"][0]["price"] == 5


def test_a_market_that_delivers_and_names_both_sides(tmp_path):
    eng, gm, s = world(tmp_path)
    w = gm.world
    offer(s["Ada"], "grain", 10, 10, on="Grain Board")  # her rye is grain by kind
    ada = gm.inspect("Ada")["id"]
    bo = gm.inspect("Bo")["id"]
    before = w.store.next_seq(w.id)
    gm.move("Ada", "Lane")
    b = bid(s["Bo"], "grain", 4, 15, on="Grain Board")
    assert b["traded"] == 4 and has(gm, "Ada", "bead") == 240  # into her hands in the lane
    evs = w.events(since=before - 1, limit=200)
    traded = [e for e in evs if e["kind"] == "traded"]
    assert traded and traded[0]["payload"]["buyer"] == bo and traded[0]["payload"]["seller"] == ada
    filled = [e for e in evs if e["kind"] == "filled" and e["target_id"] == ada]
    assert filled[0]["payload"]["with"] == bo and filled[0]["payload"]["count"] == 4
    with pytest.raises(Rejected, match="does not trade \"salt\": it trades grain"):
        bid(s["Bo"], "salt", 1, 5, on="Grain Board")
    with pytest.raises(Rejected, match="a multiple of 5"):
        bid(s["Bo"], "grain", 1, 7, on="Grain Board")


def test_an_anonymous_book_names_nobody(tmp_path):
    eng, gm, s = world(tmp_path)
    w = gm.world
    before = w.store.next_seq(w.id)
    offer(s["Ada"], "salt", 2, 5)
    bid(s["Bo"], "salt", 2, 5)
    evs = w.events(since=before - 1, limit=200)
    traded = [e for e in evs if e["kind"] == "traded"][0]["payload"]
    assert "buyer" not in traded and "seller" not in traded
    assert all("with" not in e["payload"] for e in evs if e["kind"] == "filled")
    book = s["Cy"].act("book", "Board")["result"]
    assert book["goods"] == [{"good": "salt", "best_bid": None, "best_offer": None, "bids": 0, "offers": 0, "last": 5}]
    order = w.find(type="market_order", limit=None)
    assert order == []  # filled orders are gone; nothing hidden stays behind


def test_refusals_say_what_they_need(tmp_path):
    eng, gm, s = world(tmp_path)
    with pytest.raises(Rejected, match="qty is a whole number"):
        bid(s["Bo"], "salt", 1.5, 5)
    with pytest.raises(Rejected, match="price is a whole number"):
        bid(s["Bo"], "salt", 1, 0)
    with pytest.raises(Rejected, match="what Board pays with"):
        offer(s["Bo"], "bead", 1, 1)
    with pytest.raises(Rejected, match="say which good"):
        s["Bo"].act("bid", "Board", params={"qty": 1, "price": 1})
    with pytest.raises(Rejected, match="you hold 0"):
        offer(s["Bo"], "pearl", 1, 1)
    with pytest.raises(Rejected, match="takes nothing yet"):
        bid(s["Bo"], "salt", 1, 1, on="Bare Board")
    with pytest.raises(Rejected, match="not within reach"):
        s["Di"].act("book", "Board")
    gm.patch("Board", {"open": False, "shut_why": "the board is covered for the night"})
    with pytest.raises(Rejected, match="covered for the night"):
        bid(s["Bo"], "salt", 1, 1)
    assert s["Bo"].act("book", "Board")["result"]["open"] is False


def test_the_tape_pages_newest_first_and_keeps_only_its_last(tmp_path):
    eng, gm, s = world(tmp_path)
    gm.patch("Board", {"keep": 5})
    for i in range(7):
        offer(s["Ada"], "salt", 1, 3 + i)
        bid(s["Bo"], "salt", 1, 3 + i)
    t = s["Cy"].act("trades", "Board", params={"good": "salt", "size": 2})["result"]
    assert [e["price"] for e in t["trades"]] == [9, 8] and t["pages"] == 3
    assert t["stats"] == {"count": 5, "volume": 5, "high": 9, "low": 5, "first": 5, "last": 9, "mean_price": 7.0}
    with pytest.raises(Rejected, match="size is a whole number"):
        s["Cy"].act("trades", "Board", params={"size": "lots"})


def test_no_unit_is_made_or_lost(tmp_path):
    eng, gm, s = world(tmp_path)
    beads, salt = everywhere(gm, "bead"), everywhere(gm, "salt")
    plan = [("Ada", False, 7, 5), ("Bo", True, 3, 6), ("Cy", True, 9, 5), ("Ada", False, 4, 4), ("Bo", False, 6, 7),
            ("Cy", True, 8, 8), ("Ada", True, 2, 9), ("Bo", True, 5, 4), ("Cy", False, 10, 3)]
    for who, buys, qty, price in plan:
        (bid if buys else offer)(s[who], "salt", qty, price)
        assert (everywhere(gm, "bead"), everywhere(gm, "salt")) == (beads, salt)
    for who in ["Ada", "Bo", "Cy"]:
        if s[who].act("orders", "Board")["result"]["count"]:
            s[who].act("cancel", "Board")
        if s[who].act("orders", "Board")["result"]["to_collect"]:
            s[who].act("collect", "Board")
    assert sum(has(gm, n, "bead") for n in ["Ada", "Bo", "Cy", "Di"]) == beads
    assert sum(has(gm, n, "salt") for n in ["Ada", "Bo", "Cy", "Di"]) == salt
