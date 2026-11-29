use("market")
# Your own open orders here, and what your filled ones earned that waits for you.

def check(ctx):
    return usable(ctx) or True

def apply(ctx):
    m = ctx.target
    rows = sorted([[r.state.n, r] for r in mine(ctx, m, ctx.actor)])
    d = due(ctx, m, ctx.actor.id, False)
    out = {"orders": [show_order(x[1]) for x in rows], "count": len(rows),
           "to_collect": show_due(ctx, d) if d is not None else []}
    if out["to_collect"]:
        out["hint"] = "collect takes it into your hands"
    return out
