use("sounds")
# A vacant body's routine: now and then it makes one of its sounds that has an `every` (the engine runs it only while
# nobody holds the body).

def tick(ctx):
    me = ctx.self
    mine = table(me)
    if not mine or me.parent is None or not rules(ctx):
        return
    for name in sorted(mine):
        e = mine[name]
        if not isinstance(e, dict):
            continue
        every = num(e.get("every"), 0.0)
        if every > 0 and ctx.rand.chance(min(1.0, 60.0 / every)):
            sound(ctx, me, name)
            return
