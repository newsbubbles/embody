use("routes")
# Plan a walk and change nothing: each way by name, its metres and minutes, and when the walk would end.

def apply(ctx):
    me = ctx.actor
    ctx.witnesses()
    p = plan(ctx, me, wanted(ctx, me))
    if p.get("why"):
        ctx.reject(p["why"], hint=p["hint"], code="no_route")
    mps = pace(ctx, me)
    w = walk(ctx, me, p, None)
    secs = w["total"] / mps if w.get("total") is not None else sum(p["metres"]) / mps
    dest = ctx.get(p["path"][-1]).name
    return {"to": dest, "legs": legs(ctx, p, mps), "metres": round(sum(p["metres"])), "minutes": round(secs / 60, 1),
            "arrives_at": round(ctx.t + secs), "pace_mps": mps,
            "how": "travel(to=\"" + dest + "\") walks it; you get journey_ended when you arrive, and anything you do "
                   "on the way stops you where you are"}
