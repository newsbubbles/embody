# What every market verb shares (packs/market/pack.py is the reference). A market names what pays and what it trades
# in its state; nothing here names a good or a money. Names match by name or kind, in any case, as the world wrote them.

def key(v):
    return str(v if v is not None else "").strip().lower()

def quote(v):
    return "\"" + str(v) + "\""

def whole(v):
    # a whole number from a param (4, 4.0, "4"), else None
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v) if v == int(v) else None
    if isinstance(v, str) and v.strip().isdigit():
        return int(v.strip())
    return None

def tick_of(m):
    t = whole(m.state.tick)
    return t if t is not None and t > 0 else 1

def is_unit(c, what):
    if c.state.attached or c.state.hidden:
        return False
    return key(c.name) == what or (c.state.kind is not None and key(c.state.kind) == what)

def held(ctx, holder, what):
    n = 0
    for c in holder.children():
        if is_unit(c, what):
            n += ctx.count(c)
    return n

def pull(ctx, frm, what, n, to):
    # move n units of what out of frm into to, stacks first come first; returns how many moved
    left = n
    for c in frm.children():
        if left <= 0:
            break
        if not is_unit(c, what):
            continue
        k = ctx.count(c)
        take = min(k, left)
        ctx.transfer(c, to, take if c.state.count is not None else None)
        left -= take
    return n - left

def empty_into(ctx, frm, to):
    for c in frm.children():
        ctx.transfer(c, to)

def vault(ctx):
    got = ctx.find(type="market_vault", parent=ctx.root(), limit=1)
    return got[0] if got else ctx.spawn("market_vault", ctx.root(), "Market vault")

def ready_why(ctx, m):
    if not m.state.pays:
        return m.name + " takes nothing yet: its owner sets pays (the name or kind of what pays)"
    return None

def usable(ctx):
    m = ctx.target
    return ready_why(ctx, m)

def trades_here(m):
    gs = m.state.goods
    if gs is None:
        return None
    if isinstance(gs, str):
        gs = [gs]
    return [key(g) for g in gs]

def good_why(m, p):
    # why the good param is not one this market trades, or None
    good = key(p.get("good"))
    if not good:
        return "say which good: params {\"good\": its name or kind}"
    if good == key(m.state.pays):
        return good + " is what " + m.name + " pays with: bid or offer a good for it"
    gs = trades_here(m)
    if gs is not None and good not in gs:
        return m.name + " does not trade " + quote(good) + ": it trades " + (", ".join(gs) or "nothing yet")
    return None

def place_why(ctx, buys):
    # why this bid or offer cannot go up, or None; checked before its time is spent and again when it lands
    m = ctx.target
    who = ctx.actor
    p = ctx.params or {}
    if m.state.open is False:
        return m.state.shut_why or (m.name + " is closed: nothing new goes up")
    why = good_why(m, p)
    if why:
        return why
    qty = whole(p.get("qty"))
    if qty is None or qty < 1:
        return "qty is a whole number of units, 1 or more, not " + quote(p.get("qty"))
    price = whole(p.get("price"))
    t = tick_of(m)
    if price is None or price < t or price % t != 0:
        return ("price is a whole number of " + str(m.state.pays) + " a unit, a multiple of " + str(t) + ", not " +
                quote(p.get("price")))
    good = key(p.get("good"))
    if buys:
        need = qty * price
        have = held(ctx, who, key(m.state.pays))
        if have < need:
            return ("a bid of " + str(qty) + " at " + str(price) + " needs " + str(need) + " " + str(m.state.pays) +
                    " in your hands; you hold " + str(have))
    else:
        have = held(ctx, who, good)
        if have < qty:
            return "an offer of " + str(qty) + " " + good + " needs them in your hands; you hold " + str(have)
    return None

def side(ctx, m, good, buys):
    # the waiting orders on one side of a good's book, best first: bids highest, offers lowest, then oldest
    rows = ctx.find(type="market_order", parent=vault(ctx), state={"market": m.id, "good": good, "buys": buys},
                    limit=None)
    keyed = []
    at = {}
    for r in rows:
        pr = r.state.price
        keyed.append([-pr if buys else pr, r.state.n])
        at[r.state.n] = r
    keyed = sorted(keyed)
    return [at[k[1]] for k in keyed]

def mine(ctx, m, who):
    out = []
    for r in ctx.find(type="market_order", parent=vault(ctx), state={"market": m.id, "by": who.id}, limit=None):
        out.append(r)
    return out

def due(ctx, m, by, make):
    got = ctx.find(type="market_due", parent=vault(ctx), state={"market": m.id, "by": by}, limit=1)
    if got:
        return got[0]
    if not make:
        return None
    return ctx.spawn("market_due", vault(ctx), "due", {"market": m.id, "by": by})

def pay_out(ctx, m, by, what, n, frm):
    # n units of what from frm to the body `by`: into its hands when the market delivers, else held for it to collect
    body = ctx.get(by)
    if m.state.deliver and body is not None:
        return pull(ctx, frm, what, n, body)
    return pull(ctx, frm, what, n, due(ctx, m, by, True))

def place(ctx, buys):
    m = ctx.target
    who = ctx.actor
    p = ctx.params or {}
    why = usable(ctx) or place_why(ctx, buys)
    if why:
        ctx.reject(why)
    good = key(p.get("good"))
    qty = whole(p.get("qty"))
    price = whole(p.get("price"))
    pays = key(m.state.pays)
    named = not m.state.anonymous
    seq = (m.state.seq or 0) + 1
    tape = list(m.state.tape or [])
    keep = whole(m.state.keep)
    keep = keep if keep is not None and keep >= 0 else 500
    last = dict(m.state.last or {})
    left = qty
    fills = []
    for r in side(ctx, m, good, not buys):
        if left <= 0:
            break
        rp = r.state.price
        if (buys and rp > price) or (not buys and rp < price):
            break
        if r.state.by == who.id:
            continue  # never trade with your own order
        n = min(left, r.state.left)
        if buys:
            pay_out(ctx, m, r.state.by, pays, n * rp, who)
            pull(ctx, r, good, n, who)
        else:
            pay_out(ctx, m, r.state.by, good, n, who)
            pull(ctx, r, pays, n * rp, who)
        left -= n
        rest = r.state.left - n
        buy_n = seq if buys else r.state.n
        sell_n = r.state.n if buys else seq
        tape.append({"t": ctx.t, "good": good, "qty": n, "price": rp, "buy": buy_n, "sell": sell_n})
        last[good] = rp
        ev = {"good": good, "qty": n, "price": rp, "buy_order": buy_n, "sell_order": sell_n}
        if named:
            ev["buyer"] = who.id if buys else r.state.by
            ev["seller"] = r.state.by if buys else who.id
        ctx.emit("traded", target=m, reach=1, payload=ev)
        theirs = {"order": r.state.n, "good": good, "buys": not buys, "qty": n, "price": rp, "left": rest,
                  "market": m.id, "item": good, "count": n}
        if named:
            theirs["with"] = who.id
        if ctx.get(r.state.by) is not None:
            ctx.emit("filled", target=r.state.by, reach=0, payload=theirs)
        fills.append({"qty": n, "price": rp, "order": r.state.n})
        if rest > 0:
            ctx.patch(r, {"left": rest})
        else:
            empty_into(ctx, r, due(ctx, m, r.state.by, True))  # nothing is left in a filled order; never lose a unit
            ctx.destroy(r)
    got = qty - left
    if got > 0:
        mine_ev = {"order": seq, "good": good, "buys": buys, "qty": got, "price": fills[-1]["price"], "left": left,
                   "market": m.id, "item": good, "count": got}
        ctx.emit("filled", target=who, reach=0, payload=mine_ev)
    order = None
    if left > 0:
        order = ctx.spawn("market_order", vault(ctx), "order", {"market": m.id, "good": good, "buys": buys,
                                                                 "price": price, "qty": qty, "left": left,
                                                                 "by": who.id, "n": seq, "t": ctx.t})
        if buys:
            pull(ctx, who, pays, left * price, order)
        else:
            pull(ctx, who, good, left, order)
    if keep < len(tape):
        tape = tape[len(tape) - keep:]
    ctx.patch(m, {"seq": seq, "tape": tape, "last": last})
    ctx.emit("order_placed", target=m, reach=1, order=seq, good=good, buys=buys, qty=qty, price=price, left=left)
    spent = 0
    for f in fills:
        spent += f["qty"] * f["price"]
    out = {"order": seq, "good": good, "buys": buys, "qty": qty, "price": price, "traded": got, "fills": fills,
           "left": left, "id": order.id if order is not None else None}
    if got > 0:
        out["mean_price"] = round(spent / got, 4)
        out["paid" if buys else "earned"] = spent
    if left > 0:
        out["waiting"] = (str(left) + " wait on the book at " + str(price) + "; cancel takes them down" +
                          ("" if m.state.deliver else "; what they earn waits here to collect"))
    return out

def level_rows(rows, depth):
    out = []
    for r in rows:
        pr = r.state.price
        if out and out[-1]["price"] == pr:
            out[-1]["qty"] += r.state.left
            out[-1]["orders"] += 1
        else:
            if len(out) >= depth:
                break
            out.append({"price": pr, "qty": r.state.left, "orders": 1})
    return out

def depth_of(m):
    d = whole(m.state.depth)
    return d if d is not None and d > 0 else 10

def trade_stats(rows):
    if not rows:
        return {"count": 0, "volume": 0}
    vol = 0
    val = 0
    hi = rows[0]["price"]
    lo = rows[0]["price"]
    for e in rows:
        vol += e["qty"]
        val += e["qty"] * e["price"]
        hi = max(hi, e["price"])
        lo = min(lo, e["price"])
    return {"count": len(rows), "volume": vol, "high": hi, "low": lo, "first": rows[0]["price"],
            "last": rows[-1]["price"], "mean_price": round(val / vol, 4)}

def show_order(r):
    return {"id": r.id, "order": r.state.n, "good": r.state.good, "buys": r.state.buys, "price": r.state.price,
            "qty": r.state.qty, "left": r.state.left, "t": r.state.t}

def show_due(ctx, d):
    out = []
    for c in d.children():
        out.append({"name": c.name, "count": ctx.count(c)})
    return out
