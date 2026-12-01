# Routes: the shared helpers (pack.py is the reference). A plan is the shortest walk by metres over the ways a body
# knows; a walk is that plan laid along the clock, with one queued deed for each crossing and one for the end.

OFFSETS = [[3, 0], [0, 3], [-3, 0], [0, -3], [4, 4], [-4, 4], [4, -4], [-4, -4]]

def rules(ctx):
    return ctx.root().state.route_rules or {}

def pace(ctx, me):
    v = me.state.speed_mps or rules(ctx).get("pace") or ctx.root().state.walk_mps or 1.4
    return max(0.05, float(v))

def dist(a, b):
    a = list(a) + [0, 0, 0]
    b = list(b) + [0, 0, 0]
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5

def line_m(pts):
    n = 0.0
    for i in range(len(pts) - 1):
        n += dist(pts[i], pts[i + 1])
    return n

def lay(e):
    return e.state.layout or {}

def own_frame(p):
    return bool(lay(p).get("frame"))

def way_route(ctx, a, b):
    # the drawn way from a to b: the route on the way a -> b, else the way b -> a run backwards; None when undrawn
    for e in ctx.edges(a, "connects_to", "out"):
        if e["target"] == b and (e["data"] or {}).get("route"):
            return list(e["data"]["route"])
    for e in ctx.edges(b, "connects_to", "out"):
        if e["target"] == a and (e["data"] or {}).get("route"):
            return list(reversed(e["data"]["route"]))
    return None

def way_m(ctx, a, b, data):
    rt = way_route(ctx, a, b)
    if rt:
        return line_m(rt)
    if (data or {}).get("length"):
        return float(data["length"])
    pa = lay(ctx.get(a)).get("at")
    pb = lay(ctx.get(b)).get("at")
    if pa and pb:
        return dist(pa, pb)
    return float(rules(ctx).get("leg_m") or 20)

def wanted(ctx, me):
    # where to: the `to` param, else the verb's target (a world's own go bound to travel names its place that way)
    to = ctx.params.get("to")
    if not to and ctx.target is not None and ctx.target.id != me.id:
        to = ctx.target.id
    return to

def plan(ctx, me, to):
    # {path: [place ids], metres: [one per way]} for the shortest walk to the place named `to`, or {why, hint}
    here = me.parent.id
    want = str(to or "").strip()
    if not want:
        return {"why": "name the place to walk to", "hint": "route(to=\"<a place's name>\")"}
    low = want.lower()
    most = int(rules(ctx).get("places_max") or 300)
    far = {here: 0.0}
    prev = {}
    done = []
    frontier = [here]
    goal = None
    while frontier and len(done) < most:
        best = frontier[0]
        for p in frontier:
            if far[p] < far[best]:
                best = p
        frontier.remove(best)
        done.append(best)
        if best == want or ctx.get(best).name.lower() == low:
            goal = best
            break
        for e in ctx.edges(best, "connects_to", "out"):
            t = e["target"]
            if t in done or ctx.get(t) is None or not ctx.knows_way(me, t):
                continue
            d = far[best] + way_m(ctx, best, t, e["data"])
            if t not in far or d < far[t]:
                far[t] = d
                prev[t] = best
                if t not in frontier:
                    frontier.append(t)
    if goal is None:
        names = [ctx.get(p).name for p in done if p != here][:12]
        known = ("places you know the way to: " + ", ".join(names)) if names else \
            "you know no way out of here: perceive lists the exits"
        return {"why": "you know no way to " + want + " from here", "hint": lost_hint(ctx, me, want, len(done) >= most, known)}
    path = [goal]
    while path[-1] != here:
        path.append(prev[path[-1]])
    path.reverse()
    metres = [way_m(ctx, path[i], path[i + 1], data_of(ctx, path[i], path[i + 1])) for i in range(len(path) - 1)]
    return {"path": path, "metres": metres}

def lost_hint(ctx, me, want, cut, known):
    # why no walk was found, in what the body may know: a place it has not been shown counts as no place at all
    low = want.lower()
    seen = [p for p in ctx.find(type="place", name=want, limit=20) if ctx.knows_way(me, p)]
    same = [p for p in seen if p.name.lower() == low]
    if same and cut:
        return (same[0].name + " is further than one walk is planned (" + str(int(rules(ctx).get("places_max") or 300))
                + " places): travel to a place on the way first. " + known)
    if same:
        return (same[0].name + " is not joined to here by any way you know: the way may pass a hidden place nobody has "
                "shown you (its known_to names who knows it), or need more than walking. " + known)
    if seen:
        return "no place you know goes by that name; did you mean " + ", ".join(p.name for p in seen[:6]) + "? " + known
    return "no place you know goes by that name. " + known

def data_of(ctx, a, b):
    for e in ctx.edges(a, "connects_to", "out"):
        if e["target"] == b:
            return e["data"] or {}
    return {}

def end_spot(ctx, me, dest, spot):
    # where the walk ends in its last place: the landmark named `spot`, else a spot a few metres off the place's own
    # (picked by the walker, the same each time), so walkers do not stand in the doorway. None: the place has none
    marks = lay(dest).get("landmarks") or {}
    if spot:
        for k in marks:
            if k.lower() == str(spot).strip().lower() and (marks[k] or {}).get("at"):
                return list(marks[k]["at"]), None
        return None, "there is no " + str(spot) + " in " + dest.name + (
            ": its landmarks are " + ", ".join(list(marks)[:12]) if marks else ": it names no landmarks")
    at = lay(dest).get("at")
    if not at:
        return None, None
    o = OFFSETS[int(sha256(me.id)[:4], 16) % len(OFFSETS)]
    return [float(at[0]) + o[0], float(at[1]) + o[1]] + ([float(at[2])] if len(at) > 2 else []), None

def walk(ctx, me, p, spot):
    # lay a plan along the clock: {pts (empty off the map), cross: [metres from the start to each crossing], total}
    path = p["path"]
    start = lay(me).get("at")
    dest = ctx.get(path[-1])
    final, why = end_spot(ctx, me, dest, spot)
    if why:
        return {"why": why}
    routes = [way_route(ctx, path[i], path[i + 1]) for i in range(len(path) - 1)]
    drawn = bool(start) and None not in routes and not any(own_frame(ctx.get(x)) for x in path)
    cross = []
    if drawn:
        pts = [list(start)]
        run = 0.0
        for rt in routes:
            run += dist(pts[-1], rt[0])
            cross.append(run + line_m(rt) / 2)
            run += line_m(rt)
            pts = pts + [list(x) for x in rt]
        if final:
            run += dist(pts[-1], final)
            pts.append(final)
        return {"pts": pts, "cross": cross, "total": run, "final": final}
    run = 0.0
    for m in p["metres"]:
        cross.append(run + m / 2)
        run += m
    return {"pts": [], "cross": cross, "total": run, "final": None}

def legs(ctx, p, mps):
    out = []
    for i in range(len(p["metres"])):
        m = p["metres"][i]
        out.append({"from": ctx.get(p["path"][i]).name, "to": ctx.get(p["path"][i + 1]).name, "metres": round(m),
                    "minutes": round(m / mps / 60, 1)})
    return out
