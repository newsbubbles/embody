use("rumors")
# Say a rumor you heard low to someone here; they hear it from you. A mind's choice: nothing makes it tell.

def check(ctx):
    t = ctx.target
    if t is None or t.id == ctx.actor.id:
        return "tell whom? name someone here"
    if t.parent is None or ctx.actor.parent is None or t.parent.id != ctx.actor.parent.id:
        return t.name + " is not here"
    if not held(ctx.actor):
        return "you have heard no rumors to tell"
    ref = (ctx.params or {}).get("rumor")
    if ref is None:
        return "say which: params {\"rumor\": its number in your rumors list}"
    if pick(ctx.actor, ref) is None:
        return "you hold no rumor " + str(ref) + ": your rumors list numbers them from 1"
    return True

def apply(ctx):
    me, t = ctx.actor, ctx.target
    r = pick(me, (ctx.params or {}).get("rumor"))
    new = tell(ctx, me, t, r)
    return {"told": t.name, "rumor": r["id"], "new_to_them": new}
