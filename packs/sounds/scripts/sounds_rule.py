use("sounds")
# A lasting sound's time is up: it leaves its place's ambient (a None drops the key, since a patch merges).

def on(ctx, event):
    sid = (event.payload or {}).get("id")
    place = ctx.get(event.target) if isinstance(event.target, str) else event.target
    if place is None or not sid:
        return
    amb = place.state.ambient or {}
    playing = [x for x in (amb.get("sounds") or []) if x.get("id") != sid]
    ctx.patch(place, {"ambient": {"sounds": playing if playing else None}})
