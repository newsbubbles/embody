use("beasts")
def tick(ctx):
    # a beast nobody holds roams about its spot by the clock (layout `roam`, positions.roam_at): this tick only sets it
    # going, then stops, so nothing ticks and nothing is written while it roams, and the log keeps the story. One with
    # no spot of its own in a laid-out place takes a free one by its herd first, so beasts that walk in spread out
    # instead of standing on one point. Its `amble` (the species' or its own) sets the roam: {"every": 60 (seconds
    # between walks), "step_m": [1, 4] (the longest walk is the last), "pace": 0.9 (m/s)}, or false to keep still.
    b = ctx.self
    if not able(b):
        return
    place = b.parent
    if not (place.state.layout or {}).get("at"):
        ctx.stop_ticking()
        return  # a place with no extent of its own: nowhere to roam
    am = sv(b, species_of(ctx, b), "amble", True)
    lay = b.state.layout or {}
    if not am:
        if lay.get("roam"):
            ctx.patch(b, {"layout": {"roam": None}})
        ctx.stop_ticking()
        return
    am = am if isinstance(am, dict) else {}
    if not lay.get("at"):
        herd = herd_spot(ctx, b, place)
        ctx.step(b, to=[herd[0], herd[1]], max_m=0)
    hi = float((am.get("step_m") or [1, 4])[-1])
    every = float(am.get("every") or 30.0 / max(0.05, float(am.get("chance", 0.5))))
    want = {"r": round(hi / 2, 2), "every": round(every, 1), "pace": float(am.get("pace", 0.9))}
    old = (b.state.layout or {}).get("roam") or {}
    if old.get("r") != want["r"] or old.get("every") != want["every"] or old.get("pace") != want["pace"]:
        want["t0"] = int(ctx.t)
        ctx.patch(b, {"layout": {"roam": want}})
    ctx.stop_ticking()

def herd_spot(ctx, b, place):
    # where its herd stands: the middle of the others of its kind here that have spots, else the middle of the place
    xs = []
    ys = []
    for c in ctx.children(place, "beast"):
        at = (c.state.layout or {}).get("at")
        if c.id != b.id and at and c.state.species == b.state.species and not c.state.dead:
            xs.append(at[0])
            ys.append(at[1])
    if xs:
        return [sum(xs) / len(xs), sum(ys) / len(ys)]
    at = place.state.layout.get("at")
    return [at[0], at[1]]
