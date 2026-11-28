# This world's needs: the water a body carries in it (packs/needs/pack.py in the engine has the hooks; this file
# fills them). Taken with its helpers out of the engine's d20 pack on 2026-11-28, unchanged in what it does: thirst
# costs 2 on a roll, rest mends only a body with water in it and costs a point for every second point, a thirst-down
# is water's to undo, bare-hands tending washes the wound with a draw, a body that is down may still drink, and heavy
# deeds sweat (the `sweat` table on the root). The verbs, the thirst and the walks to water are in packs/water.

def endless(thing):
    # a source with no level never runs dry: a well, a spring, a place that is a source; drawing from it costs nobody's count
    return thing is not None and bool(thing.state.water_source) and thing.state.left is None

def kept_for(src, who):
    # whether a body's own idle care may drink from this source: `keep_for` names whose water it is (a faction,
    # an id, or a list of them); none means anyone's. A seat that chooses to drink from another's store still can.
    keep = src.state.keep_for
    if who is None or keep is None:
        return True
    names = keep if isinstance(keep, list) else [keep]
    return who.id in names or (who.state.faction is not None and who.state.faction in names)

def water_here(ctx, place, who=None):
    # the place itself if it is a source, else the thing here that is one with the most left (an endless one
    # first). With `who`, only the water kept for them (kept_for).
    if place is None:
        return None
    if place.state.water_source and kept_for(place, who):
        return place
    best = None
    for p in ctx.children(place, "thing"):
        if not p.state.water_source or not kept_for(p, who):
            continue
        if p.state.left is None:
            return p
        if int(p.state.left) > 0 and (best is None or int(p.state.left) > int(best.state.left)):
            best = p
    return best

# heavy work makes a body sweat: a point of water for a blow in a fight, a harvest, a dig, dressing stone, forcing a
# lock, or a walk to or from open ground under more than half its carry. A world tunes it with `sweat` on its root: a
# table of costs by key (a verb, or "fight" and "heavy_walk") over these, or false for none.
SWEAT = {"fight": 1, "harvest": 1, "dig": 1, "dress": 1, "break": 1, "heavy_walk": 1}

def sweat_cost(ctx, key):
    table = ctx.root().state.sweat
    if table is False:
        return 0
    if table and table.get(key) is not None:
        return table.get(key)
    return SWEAT.get(key, 0)

def sweat(ctx, who, key):
    n = sweat_cost(ctx, key)
    st = who.state
    if not n or st.dead or st.water is None:
        return 0
    water = max(0, int(st.water) - int(n))
    changes = {"water": water}
    if water <= 3 and not st.thirsty:
        changes["thirsty"] = True
    ctx.patch(who, changes)
    ctx.emit("sweated", target=who, reach=0, by=key, cost=n, water=water)
    if changes.get("thirsty"):
        ctx.emit("thirsty", target=who, reach=0, water=water)
    return n

def dig_water(ctx):
    # what a grave dug or opened takes from a body that keeps water (root `burial.water`, default 2)
    v = (ctx.root().state.burial or {}).get("water")
    return 2 if v is None else int(v)

def unfit(ctx, who, work):
    if work == "dig":
        # burial: digging takes water from a body that keeps it (root `burial.water`, default 2)
        w = dig_water(ctx)
        if w > 0 and who.state.water is not None and int(who.state.water) < w:
            return "you are too dry to dig: drink first (digging takes " + str(w) + " water)"
        return None
    if work == "tend":
        # tending with bare hands washes the wound first
        if wash_source(ctx, who) is None:
            return "a wound bound dry festers: hold a skin with water in it, or tend them beside a cask or a source"
        return None
    if work == "works":
        # a crew member who is thirsty goes to no site and works nowhere until it has drunk
        if who.state.water is not None and int(who.state.water) <= 3:
            return "thirsty"
        return None
    return None

def charge(ctx, who, work):
    if work == "fight":
        return sweat(ctx, who, "fight") > 0
    if work == "dig":
        w = dig_water(ctx)
        if w > 0 and who.state.water is not None:
            ctx.patch(who, {"water": int(who.state.water) - w})
            return True
        return False
    if work == "works":
        # two hours of a crew's labour cost a point of water
        if who.state.water is None:
            return False
        ctx.patch(who, {"water": max(0, int(who.state.water) - 1)})
        return True
    return False

def after_deed(ctx, who, verb, event):
    # heavy deeds cost water (the table above); a fight's blows pay in strike (charge "fight"), works labour in its tick
    if verb in ["go", "crawl"]:
        here = who.parent
        to = ctx.get(event.payload.get("target")) if event.payload.get("target") else None
        carry = who.state.carry
        if carry and ctx.load(who) > float(carry) / 2 and ((here and here.state.open) or (to and to.state.open)):
            sweat(ctx, who, "heavy_walk")
    elif verb not in ["fight", "heavy_walk"]:
        sweat(ctx, who, verb)

def roll_mod(who):
    # thirsty costs 2 on every roll
    if who.state.thirsty:
        return -2
    return 0

def may_rest(who):
    # a dry body does not mend
    st = who.state
    return int(st.water if st.water is not None else 10) > 3

def rested(ctx, who, changes):
    # mending is thirsty work: every second beat of mending costs a point of water
    st = who.state
    water = int(st.water if st.water is not None else 10)
    owed = int(st.mend_owed or 0) + 1
    changes["mend_owed"] = owed % 2
    if owed >= 2:
        changes["water"] = water - 1
    return {"water": changes.get("water", water)}

def rest_lifts(who):
    # thirst's down is water's to undo, not rest's
    return who.state.downed_by != "thirst"

def wash_source(ctx, who):
    # a skin in hand with water in it, else the water here (a cask, the jars, a well)
    for it in who.children():
        if it.state.capacity is not None and int(it.state.left or 0) > 0:
            return it
    return water_here(ctx, who.parent)

def wash(ctx, who):
    # a draw of the wash water, spent now
    src = wash_source(ctx, who)
    if src is None:
        return None
    if src.state.left is not None:
        left = int(src.state.left) - 1
        changes = {"left": left}
        if left <= 0 and src.state.description_empty:
            changes["description"] = src.state.description_empty
        ctx.patch(src, changes)
    return src.id

def lifted(ctx, who, changes):
    # got up: the count of dry days stops
    changes["dry_since"] = None
    changes["fading"] = None

def down_verbs():
    # a body that is down may still drink
    return [["drink", "<skin>"]]
