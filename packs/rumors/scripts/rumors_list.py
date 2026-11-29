use("rumors")
# What you have heard, numbered, newest last, with the world's word on what to do with it.

def apply(ctx):
    out = []
    n = 0
    for r in held(ctx.actor):
        n += 1
        out.append({"n": n, "id": r.get("id"), "says": r.get("says"), "about": r.get("about_name"),
                    "from": r.get("from_name"), "first_hand": r.get("from") is None,
                    "ago": ctx.t - float(r.get("heard_t") or 0), "tellings": int(r.get("hops") or 0),
                    "you_told": [name_of(ctx, i) for i in r.get("told") or []]})
    return {"rumors": out, "count": n, "instruction": rules(ctx).get("instruction")}
