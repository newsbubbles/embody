use("sounds")
# The sounds you can make, by name.

def apply(ctx):
    mine = table(ctx.actor)
    return {"sounds": [{"name": k, "says": mine[k].get("says"), "loudness": mine[k].get("loudness")}
                       for k in sorted(mine) if isinstance(mine[k], dict)]}
