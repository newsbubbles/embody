use("market")
# Take your own orders down; what they still hold comes back to your hands.

def check(ctx):
    why = usable(ctx)
    if why:
        return why
    if not chosen(ctx):
        return "you have no order here that fits: orders lists yours"
    return True

def chosen(ctx):
    p = ctx.params or {}
    want = p.get("order")
    good = key(p.get("good"))
    out = []
    for r in mine(ctx, ctx.target, ctx.actor):
        if want not in [None, ""] and str(want) != r.id and whole(want) != r.state.n:
            continue
        if good and r.state.good != good:
            continue
        out.append(r)
    return out

def apply(ctx):
    m = ctx.target
    out = []
    for r in chosen(ctx):
        out.append({"order": r.state.n, "good": r.state.good, "buys": r.state.buys, "price": r.state.price,
                    "left": r.state.left})
        ctx.emit("order_cancelled", target=m, reach=1, order=r.state.n, good=r.state.good, buys=r.state.buys,
                 price=r.state.price, left=r.state.left)
        empty_into(ctx, r, ctx.actor)
        ctx.destroy(r)
    return {"cancelled": out, "count": len(out)}
