use("routes")
# Set out for a place by name. The walk takes world time; each way is crossed by the world's own verb, as a deed of
# the walker's own queued for the moment it is halfway along (routes_step), and the walk ends with journey_ended.

def apply(ctx):
    me = ctx.actor
    p = plan(ctx, me, wanted(ctx, me))
    if p.get("why"):
        ctx.reject(p["why"], hint=p["hint"], code="no_route")
    path = p["path"]
    go = str(rules(ctx).get("go") or "go")
    if len(path) > 1:
        ok = ctx.check_act(me, go, path[1])
        if not ok["ok"]:
            ctx.reject("you cannot set out: " + ok["reason"], hint="route(to) shows the way; deal with the first way first",
                       code="way_shut")
    w = walk(ctx, me, p, ctx.params.get("spot"))
    if w.get("why"):
        ctx.reject(w["why"], hint="travel(to, spot=\"<a landmark there>\"), or leave spot out", code="no_spot")
    mps = pace(ctx, me)
    if w["total"] < 0.5:
        ctx.reject("you are there already", hint="step(to=...) walks you a little way inside a place", code="here")
    t1 = ctx.t + w["total"] / mps
    cross = [ctx.t + m / mps for m in w["cross"]]
    due = cross[0] if cross else t1
    sid = ctx.later(max(0, due - ctx.t), "routes_step")
    j = {"path": path, "cross": cross, "i": 0, "spot": w["final"], "go": go}
    along = {"route": w["pts"], "t0": ctx.t, "t1": t1, "to": path[1] if len(path) > 1 else path[0], "dest": path[-1],
             "timer": sid, "journey": j}
    ctx.patch(me, {"layout": {"along": None}})
    ctx.patch(me, {"layout": {"along": along, **({"at": w["final"]} if w["final"] and len(path) == 1 else {})}})
    dest = ctx.get(path[-1]).name
    return {"to": dest, "legs": legs(ctx, p, mps), "minutes": round(w["total"] / mps / 60, 1), "arrives_at": round(t1),
            "how": "you are on your way; wait for journey_ended. Anything you do stops you where you are; travel "
                   "again goes on from there"}
