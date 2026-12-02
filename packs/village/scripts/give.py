def find_item(ctx):
    want = str(ctx.params.get("item", "")).lower()
    for it in ctx.actor.children():
        if it.id == want or (it.name or "").lower() == want:
            return it
    return None

def how_many(ctx, it):
    c = ctx.params.get("count")
    return ctx.count(it) if c is None else int(c)

def check(ctx):
    if not ctx.params or "item" not in ctx.params:
        return ("say what to give: params {\"item\": <id or name of something you hold>, \"count\": how many of a stack "
                "(a stack needs one), "
                "\"pays_for\": what it pays for, when it is a price paid and not a gift}")
    it = find_item(ctx)
    if it is None:
        return "you hold no such thing"
    if ctx.target.parent.id != ctx.actor.parent.id:
        return "they are not here"
    have = ctx.count(it)
    if ctx.params.get("count") is None and have > 1:
        # a stack is handed over by number: with none, the giver says how many rather than losing the lot
        paid = pays_for(ctx)
        return ("you hold " + str(have) + " of " + it.name + ": say count, 1 to " + str(have)
                + (", for how many pay for " + paid if paid else "") + " (count " + str(have) + " gives all of them)")
    n = how_many(ctx, it)
    if n < 1 or n > have:
        return "you hold " + str(have) + " of " + it.name + ": give 1 to " + str(have)
    # what weighs nothing (a letter) always fits, even in hands already over their carry
    weight = ctx.bulk(it) * n / have
    if ctx.target.state.carry and weight > 0 and ctx.load(ctx.target) + weight > float(ctx.target.state.carry):
        return "their hands are full: they cannot take it until they put something down"
    return True

def pays_for(ctx):
    # what this give pays for (a meal, a night's bed), when it is a price paid: listeners count it as a payment, not a gift
    return " ".join(str(ctx.params.get("pays_for") or "").split())[:120]

def apply(ctx):
    it = find_item(ctx)
    n = how_many(ctx, it)
    piece = ctx.split(it, n)
    ctx.patch(piece, {"given_by": ctx.actor.id, "given_before_by": piece.state.given_by})
    got = ctx.transfer(piece, ctx.target)
    paid = pays_for(ctx)
    if paid:
        ctx.emit("given", target=ctx.target, reach=1, item=got.id, count=n, by=ctx.actor.id, pays_for=paid)
    else:
        ctx.emit("given", target=ctx.target, reach=1, item=got.id, count=n, by=ctx.actor.id)
