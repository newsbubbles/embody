use("sounds")
# Make one of your own sounds; whoever is in range hears it.

def check(ctx):
    name = (ctx.params or {}).get("sound")
    mine = table(ctx.actor)
    if not mine:
        return "you make no sounds of your own here"
    if name not in mine:
        return "say which: one of " + ", ".join(sorted(mine))
    return True

def apply(ctx):
    name = (ctx.params or {}).get("sound")
    out = sound(ctx, ctx.actor, name)
    return {"sound": name, "heard_by": out["heard"]}
