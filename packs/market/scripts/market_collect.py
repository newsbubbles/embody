use("market")
# Take what your filled orders earned into your hands.

def check(ctx):
    why = usable(ctx)
    if why:
        return why
    d = due(ctx, ctx.target, ctx.actor.id, False)
    if d is None or not d.children():
        return "nothing waits for you at " + ctx.target.name + ": orders shows what you have up"
    return True

def apply(ctx):
    d = due(ctx, ctx.target, ctx.actor.id, False)
    got = show_due(ctx, d)
    empty_into(ctx, d, ctx.actor)
    ctx.destroy(d)
    return {"collected": got}
