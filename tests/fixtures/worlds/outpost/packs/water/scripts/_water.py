# The walks to water and the thirst that kills, for this world's water verbs (packs/water). Taken out of the engine's
# d20 pack on 2026-11-28 with what they read: the ways a body knows, the sides that outlawed it, and when a body thirst
# put down gets up or fades. A script here starts with use("common") (d20's), use("needs") and use("water").

def known_way(who, place):
    # a hidden place is on a body's map only if it is its own side's
    return not (place.state.hidden and place.state.known_to != who.state.faction)

def way_out(place):
    # a place you may step out of into the place that holds it, with no way drawn between them: one that says
    # `way_out` (a tent, a cart), or a vehicle (the vehicles pack: its way out is alight)
    if place.state.way_out is not None:
        return bool(place.state.way_out)
    return place.is_a("vehicle")

def ways_from(ctx, pid):
    # the places one step from a place: its ways, and the place that holds it when it may be stepped out of
    out = [e["target"] for e in ctx.edges(pid, "connects_to", "out")]
    p = ctx.get(pid)
    if p is not None and p.parent is not None and way_out(p):
        out.append(p.parent.id)
    return out

def first_step(ctx, who, here, goal, limit):
    # breadth-first over the ways (and out of a vehicle or anything else that may be stepped out of): the first step
    # on the shortest way this body knows to `goal` (a place id), or, with goal None, to the nearest place with water
    # in it. None when there is none within `limit` steps. It never steps into or through a place where someone of a
    # side that has outlawed this body stands (watched): the walk goes around them, or waits.
    foes = outlawed_by(ctx, who)
    seen = {here.id: True}
    frontier = [[here.id, None]]
    for depth in range(limit):
        nxt = []
        for item in frontier:
            for tid in ways_from(ctx, item[0]):
                if tid in seen:
                    continue
                seen[tid] = True
                t = ctx.get(tid)
                if t is None or watched(ctx, t, foes):
                    continue
                first = item[1] if item[1] is not None else tid
                if tid == goal:
                    return ctx.get(first)
                if not known_way(who, t):
                    continue
                if goal is None and water_here(ctx, t, who) is not None:
                    return ctx.get(first)
                nxt.append([tid, first])
        frontier = nxt
    return None

def outlawed_by(ctx, who):
    # the names of the sides that have outlawed this body, once time has forgiven what it will
    out = []
    for f in ctx.find(type="faction", limit=20):
        if (f.state.hostile or {}).get(who.id) and outlaw_of(ctx, f, who):
            out.append(f.name)
    return out

def watched(ctx, place, foes):
    # someone of one of these sides stands here, on their feet: a place a body's own walks keep clear of
    if not foes:
        return False
    for p in ctx.children(place, "creature"):
        if p.state.faction in foes and not p.state.down and not p.state.dead:
            return True
    return False

def water_near(ctx, who, here):
    # the first step toward the nearest water this body knows the way to (six steps at most)
    return first_step(ctx, who, here, None, 6)

def revive(ctx, who, water):
    # a body thirst put down gets up when it has drunk; a blade's work stays done until someone sees to it
    st = who.state
    if st.down and st.downed_by == "thirst" and water > 3:
        ctx.patch(who, {"down": False, "downed_by": None, "hp": max(1, int(st.hp or 0)), "dry_since": None, "fading": None})
        ctx.emit("rose", target=who, reach=1, by="water")

# how many world days a body left down and dry lasts, by its body: the days for a body of at least that much. A world
# tunes it with `thirst_death_days` on its root (the same shape), or false for a thirst that never kills.
THIRST_DEATH_DAYS = {"0": 1, "3": 2, "4": 3}

def thirst_days(ctx, who):
    table = ctx.root().state.thirst_death_days
    if table is False:
        return None
    table = table or THIRST_DEATH_DAYS
    body = int(who.state.body or 0)
    days = None
    best = -1
    for k in table:
        if int(k) <= body and int(k) > best:
            best = int(k)
            days = table[k]
    return days

def fade(ctx, who):
    # a body thirst put down that stays dry: `fading` each world day it lasts, so whoever finds it sees the time
    # running out, and `died` (why thirst) when its days are spent. The count starts when it went down.
    st = who.state
    days = thirst_days(ctx, who)
    if days is None:
        return
    if st.dry_since is None:
        ctx.patch(who, {"dry_since": ctx.t})  # down before deaths by thirst existed: its days start now
        return
    gone = (ctx.t - float(st.dry_since)) / ctx.day_seconds()
    if gone >= float(days):
        ctx.patch(who, {"dead": True, "hp": 0, "dry_since": None, "fading": None})
        ctx.emit("died", target=who, reach=-1, why="thirst", days=days)
        return
    n = int(gone)
    if n >= 1 and n > int(st.fading or 0):
        ctx.patch(who, {"fading": n})
        ctx.emit("fading", target=who, reach=1, why="thirst", day=n, of=days)
