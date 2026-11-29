use("rumors")
# A vacant body's routine: one roll a tick to pass on a rumor to someone it is with (the engine runs it only while
# nobody holds the body).

def fresh(ctx, r):
    f = rules(ctx).get("fresh_for")
    return f is None or ctx.t - float(r.get("heard_t") or 0) <= float(f)

def untold(me, to, ctx):
    # the newest rumor `me` holds that `to` has not had from it, did not tell it, and is not about
    best = None
    for r in held(me):
        if to.id not in (r.get("told") or []) and to.id not in (r.get("about"), r.get("from")) and fresh(ctx, r):
            best = r
    return best

def tick(ctx):
    me = ctx.self
    if not held(me) or me.parent is None or not rules(ctx):
        return
    near = [c for c in ctx.children(me.parent, "creature")
            if c.id != me.id and shares(ctx, me, c) and untold(me, c, ctx) is not None]
    if not near:
        return
    to = ctx.rand.choice(near)
    rr = rules(ctx)
    if ctx.rand.roll(str(rr.get("die") or "1d20")) + int(me.state.gossip or 0) < int(rr.get("dc") or 15):
        return
    tell(ctx, me, to, untold(me, to, ctx))
