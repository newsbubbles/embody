use("routes")
# A walk's own next step, queued by travel and by itself (ctx.later): cross the next way by the world's verb, then
# queue the one after; at the end, stand where the walk ends and say so (journey_ended).

def ended(ctx, me, why, reason=None):
    ctx.emit("journey_ended", target=me, reach=0, why=why, place=me.parent.id,
             **({"reason": reason} if reason else {}))

def apply(ctx):
    me = ctx.actor
    ctx.witnesses()
    al = (me.state.layout or {}).get("along") or {}
    j = al.get("journey")
    if not j:
        return None
    path = j["path"]
    i = j["i"]
    if i < len(path) - 1:
        nxt = path[i + 1]
        r = ctx.act(me, j["go"], nxt)
        if not r["ok"]:
            ctx.halt(me, "refused")
            ended(ctx, me, "refused", r["reason"])
            return None
        if me.parent.id != nxt:
            ctx.halt(me, "lost")
            ended(ctx, me, "lost")
            return None
        j["i"] = i + 1
        more = j["i"] < len(path) - 1
        due = j["cross"][j["i"]] if more else al["t1"]
        sid = ctx.later(max(0, due - ctx.t), "routes_step")
        ctx.patch(me, {"layout": {"along": {"to": path[j["i"] + 1] if more else path[-1], "timer": sid, "journey": j},
                                  **({"at": j.get("spot")} if j.get("spot") else {})}})
        return None
    ctx.patch(me, {"layout": {"along": None, **({"at": j.get("spot")} if j.get("spot") else {})}})
    ended(ctx, me, "arrived")
    return None
