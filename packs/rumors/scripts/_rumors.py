# What the rumor verbs and rule share (packs/rumors/pack.py is the reference). Nothing here names a rumor, a group or
# a word: what is said, and who passes it to whom, is in the root's `rumor_rules`.

def rules(ctx):
    return ctx.root().state.rumor_rules or {}

def held(who):
    return list(who.state.rumors or [])

def holds(who, rid):
    for r in held(who):
        if r.get("id") == rid:
            return r
    return None

def name_of(ctx, i):
    e = ctx.get(i) if i else None
    return e.name if e is not None else None

def new_id(ctx):
    root = ctx.root()
    r = dict(rules(ctx))
    r["seq"] = int(r.get("seq") or 0) + 1
    ctx.patch(root, {"rumor_rules": r})
    return "rumor-" + str(r["seq"])

def fill(ctx, line, values):
    # {key} in a line becomes its value; a value that is an entity's id becomes its name
    out = str(line)
    for k in values:
        v = values[k]
        if isinstance(v, str) and ctx.get(v) is not None:
            v = ctx.get(v).name
        out = out.replace("{" + str(k) + "}", str(v))
    return out

def keep_secret(ctx, who, changes):
    secret = list(who.state.secret or [])
    for k in changes:
        if k not in secret:
            secret.append(k)
    changes = dict(changes)
    changes["secret"] = secret
    ctx.patch(who, changes)

def hear(ctx, who, r, teller):
    # `who` hears rumor `r` from `teller` (None: first-hand). False when it already holds it.
    if holds(who, r["id"]) is not None:
        return False
    got = {"id": r["id"], "says": r["says"], "about": r.get("about"), "about_name": r.get("about_name"),
           "from": teller.id if teller is not None else None, "from_name": teller.name if teller is not None else None,
           "heard_t": ctx.t, "hops": int(r.get("hops") or 0) + (1 if teller is not None else 0), "told": []}
    keep = int(rules(ctx).get("keep") or 20)
    mine = held(who) + [got]
    keep_secret(ctx, who, {"rumors": mine[len(mine) - keep:] if len(mine) > keep else mine})
    note = rules(ctx).get("told_note" if teller is not None else "saw_note")
    if note:
        ctx.remember(who, fill(ctx, note, {"says": r["says"], "from": teller.name if teller is not None else ""}))
    ctx.emit("heard_rumor", target=who, reach=0, rumor=r["id"], says=r["says"], about=r.get("about"),
             by=teller.id if teller is not None else None, instruction=rules(ctx).get("instruction"))
    return True

def mark_told(ctx, who, rid, to):
    mine = held(who)
    for r in mine:
        if r.get("id") == rid:
            told = list(r.get("told") or [])
            if to.id not in told:
                told.append(to.id)
            r["told"] = told
    keep_secret(ctx, who, {"rumors": mine})

def pick(who, ref):
    # a rumor by its number in the `rumors` list (1 first) or by its id
    mine = held(who)
    if isinstance(ref, str) and ref.strip().isdigit():
        ref = int(ref.strip())
    if isinstance(ref, int) and not isinstance(ref, bool):
        if 1 <= ref <= len(mine):
            return mine[ref - 1]
        return None
    for r in mine:
        if r.get("id") == ref:
            return r
    return None

def shares(ctx, a, b):
    # whether the world lets these two pass word: its `share` key must match on both, when it names one
    k = rules(ctx).get("share")
    if not k:
        return True
    va = a.state.get(k)
    return va is not None and va == b.state.get(k)

def tell(ctx, me, to, r):
    # `me` says rumor `r` low to `to`, in the world's line, and `to` hears it. True when it was new to them.
    ctx.say(fill(ctx, rules(ctx).get("line") or "{says}", {"says": r["says"], "about": r.get("about_name") or ""}),
            to=to, low=True)
    mark_told(ctx, me, r["id"], to)
    return hear(ctx, to, r, me)
