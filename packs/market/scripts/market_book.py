use("market")
# The book of one good by price level, or a line for every good with an order or a trade. Never who is behind them.

def check(ctx):
    return usable(ctx) or True

def apply(ctx):
    m = ctx.target
    p = ctx.params or {}
    good = key(p.get("good"))
    last = m.state.last or {}
    tape = m.state.tape or []
    if good:
        bids = side(ctx, m, good, True)
        offers = side(ctx, m, good, False)
        d = depth_of(m)
        out = {"good": good, "pays": m.state.pays, "tick": tick_of(m), "open": m.state.open is not False,
               "bids": level_rows(bids, d), "offers": level_rows(offers, d),
               "best_bid": bids[0].state.price if bids else None, "best_offer": offers[0].state.price if offers else None,
               "last": last.get(good), "trades": len([e for e in tape if e["good"] == good]),
               "orders": {"bids": len(bids), "offers": len(offers)}}
        if bids and offers:
            out["spread"] = offers[0].state.price - bids[0].state.price
        return out
    rows = {}
    for r in ctx.find(type="market_order", parent=vault(ctx), state={"market": m.id}, limit=None):
        g = r.state.good
        row = rows.get(g) or {"good": g, "best_bid": None, "best_offer": None, "bids": 0, "offers": 0}
        pr = r.state.price
        if r.state.buys:
            row["bids"] += 1
            row["best_bid"] = pr if row["best_bid"] is None else max(row["best_bid"], pr)
        else:
            row["offers"] += 1
            row["best_offer"] = pr if row["best_offer"] is None else min(row["best_offer"], pr)
        rows[g] = row
    for g in last:
        if g not in rows:
            rows[g] = {"good": g, "best_bid": None, "best_offer": None, "bids": 0, "offers": 0}
    out = []
    for g in sorted(list(rows.keys())):
        row = rows[g]
        row["last"] = last.get(g)
        out.append(row)
    gs = trades_here(m)
    return {"pays": m.state.pays, "tick": tick_of(m), "open": m.state.open is not False, "goods": out,
            "trades_here": gs if gs is not None else "anything but what pays",
            "hint": "book params {\"good\": ...} shows one good by price level"}
