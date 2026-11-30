# What the sound verbs, rule and routine share (packs/sounds/pack.py is the reference). It names no sound and no
# place: what sounds there are is in the makers' `sounds`, how far they carry in the root's `sound_rules` and each
# place's `carry` and `muffle`.

def rules(ctx):
    return ctx.root().state.sound_rules or {}

def num(x, d):
    if x is None or isinstance(x, bool):
        return d
    if isinstance(x, int) or isinstance(x, float):
        return float(x)
    return d

def table(who):
    t = who.state.sounds
    return t if isinstance(t, dict) else {}

def place_of(ctx, who):
    # where a sound starts: the place the maker stands in (a horn in a hand: the hand's place)
    cur = who
    hops = 0
    while cur is not None and hops < 16:
        if cur.is_a("place"):
            return cur
        cur = cur.parent
        hops += 1
    return None

def carry(ctx, place):
    if place is None:
        return 1.0
    c = num(place.state.carry, 1.0)
    return max(0.0, min(c, num(rules(ctx).get("max_carry"), 2.0)))

def muffle(place):
    if place is None:
        return 1.0
    return max(0.0, min(num(place.state.muffle, 1.0), 1.0))

def base(ctx, loudness):
    r = rules(ctx)
    return num(r.get("reach"), 400.0) * (max(0.0, min(loudness, 1.0)) ** num(r.get("curve"), 2.0))

def range_to(ctx, b, src_place, place):
    # the metres a sound of base range b carries from src_place to a hearer in place
    if place is None or src_place is None or place.id == src_place.id:
        return b * carry(ctx, src_place)
    return b * (carry(ctx, src_place) + carry(ctx, place)) / 2.0 * muffle(src_place) * muffle(place)

def new_id(ctx):
    root = ctx.root()
    r = dict(rules(ctx))
    r["seq"] = int(r.get("seq") or 0) + 1
    ctx.patch(root, {"sound_rules": r})
    return "sound-" + str(r["seq"])

def hearers(ctx, source, loudness):
    # {place id: {"clear": [(metres, bearing, id)], "faint": [...]}}, and the source's place
    src_place = place_of(ctx, source)
    b = base(ctx, loudness)
    edge = max(0.0, min(num(rules(ctx).get("faint"), 0.3), 1.0))
    out = {}
    near = ctx.within(source, b * num(rules(ctx).get("max_carry"), 2.0), type="creature")
    if near:
        for x in near:
            place = ctx.get(x["place"]) if x["place"] else None
            if place is not None and not place.is_a("place"):
                place = place_of(ctx, place)
            r = range_to(ctx, b, src_place, place)
            if x["metres"] > r:
                continue
            level = "faint" if x["metres"] > r * (1.0 - edge) else "clear"
            pid = place.id if place is not None else None
            if pid not in out:
                out[pid] = {"clear": [], "faint": []}
            out[pid][level].append([x["metres"], x["bearing"], x["id"]])
        return out, src_place
    if src_place is None:
        return out, src_place
    # no spot to start from: its place hears it, and a loud one is heard faint one way off
    out[src_place.id] = {"clear": [[None, None, c.id] for c in src_place.children("creature") if c.id != source.id],
                         "faint": []}
    up = src_place.parent
    if up is not None and loudness >= num(rules(ctx).get("next_door"), 0.7):
        for p in up.children("place"):
            if p.id != src_place.id and ctx.ways(src_place, p, 1) == 1:
                out[p.id] = {"clear": [], "faint": [[None, None, c.id] for c in p.children("creature")]}
    return out, src_place

def sound(ctx, source, name, entry=None):
    # make `source`'s sound `name` (or a given entry); returns {heard, places}
    src = ctx.get(source) if isinstance(source, str) else source
    e = entry if entry is not None else table(src).get(name)
    if not isinstance(e, dict):
        return {"heard": 0, "places": 0}
    loud = num(e.get("loudness"), 0.5)
    groups, src_place = hearers(ctx, src, loud)
    if src_place is not None:
        # the maker hears its own sound (and so does the hand that blew the horn)
        if src_place.id not in groups:
            groups[src_place.id] = {"clear": [], "faint": []}
        known = [x[2] for x in groups[src_place.id]["clear"]]
        for who in [src] + ([ctx.actor] if ctx.actor is not None else []):
            if who.id not in known and who.is_a("creature"):
                groups[src_place.id]["clear"].append([0.0, None, who.id])
                known.append(who.id)
    says = str(e.get("says") or name)
    lasts = num(e.get("lasts"), 0.0)
    heard = 0
    for pid in groups:
        for level in ["clear", "faint"]:
            ears = groups[pid][level]
            if not ears:
                continue
            first = ears[0]
            for x in ears:
                if x[0] is not None and (first[0] is None or x[0] < first[0]):
                    first = x
            toward = None if first[1] is None else (first[1] + 180.0) % 360.0
            ids = [x[2] for x in ears]
            ctx.emit("sounded", target=pid, reach=0, sound=name, says=str(e.get("faint") or says) if level == "faint"
                     else says, loudness=loud, prompt=e.get("prompt") or {}, level=level, source=src.id,
                     source_name=src.name, from_place=src_place.id if src_place is not None else None,
                     toward=toward, metres=first[0], lasts=lasts or None, seen_by=ids)
            heard += len(ids)
    if lasts > 0 and src_place is not None:
        sid = new_id(ctx)
        amb = dict(src_place.state.ambient or {})
        playing = [x for x in (amb.get("sounds") or [])]
        playing.append({"id": sid, "says": says, "from": src.name, "until": ctx.t + lasts})
        amb["sounds"] = playing
        ctx.patch(src_place, {"ambient": amb})
        ctx.schedule(lasts, "sound_ended", target=src_place, payload={"id": sid, "reach": 0, "seen_by": []})
    return {"heard": heard, "places": len(groups)}
