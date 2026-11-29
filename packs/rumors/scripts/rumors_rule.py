use("rumors")
# The world's rule for its news kinds: each makes a rumor for those in the place it happened, first-hand.

def place_of(ctx, e):
    if e is None:
        return None
    if e.is_a("creature") or e.is_a("thing"):
        return e.parent
    return e

def on(ctx, event):
    line = (rules(ctx).get("news") or {}).get(event.kind)
    if line is None:
        return
    tgt = ctx.get(event.target) if event.target else None
    act = ctx.get(event.actor) if event.actor else None
    about = tgt if tgt is not None and tgt.is_a("creature") else act
    where = place_of(ctx, tgt) if tgt is not None else place_of(ctx, act)
    if where is None:
        return
    values = dict(event.payload)
    values["actor"] = act.name if act is not None else ""
    values["target"] = tgt.name if tgt is not None else ""
    r = {"id": new_id(ctx), "says": fill(ctx, line, values), "about": about.id if about is not None else None,
         "about_name": about.name if about is not None else None, "hops": 0}
    for c in ctx.children(where, "creature"):
        if about is None or c.id != about.id:
            hear(ctx, c, r, None)
