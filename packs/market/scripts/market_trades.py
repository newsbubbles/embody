use("market")
# The tape, newest first, paged, with the count, volume and prices of what it chose.

def check(ctx):
    why = usable(ctx)
    if why:
        return why
    p = ctx.params or {}
    for k in ["page", "size"]:
        if p.get(k) not in [None, ""] and (whole(p.get(k)) is None or whole(p.get(k)) < 1):
            return k + " is a whole number, 1 or more, not " + quote(p.get(k))
    return True

def apply(ctx):
    m = ctx.target
    p = ctx.params or {}
    good = key(p.get("good"))
    rows = [e for e in (m.state.tape or []) if not good or e["good"] == good]
    size = min(whole(p.get("size")) or 20, 100)
    page = whole(p.get("page")) or 1
    newest = list(reversed(rows))
    start = (page - 1) * size
    out = {"good": good or None, "page": page, "size": size, "pages": (len(rows) + size - 1) // size,
           "trades": newest[start:start + size], "stats": trade_stats(rows)}
    if not rows:
        out["hint"] = "no trades kept here" + (" in " + good if good else "") + " yet"
    return out
