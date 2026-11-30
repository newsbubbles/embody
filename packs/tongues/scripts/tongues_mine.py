use("tongues")
# The tongues you know, how well, and the one you speak when a line names none.

def apply(ctx):
    r = rules(ctx)
    table = tongue_table(r)
    me = ctx.actor
    mine = knows(me)
    kit = understood_by_kit(me)
    out = []
    for tid in sorted(table):
        k = mine.get(tid)
        lv = 3 if tid in kit else (k[0] if k else 0)
        if lv <= 0 and not (k and k[1]) and not table[tid].get("all_know"):
            continue
        out.append({"id": tid, "name": table[tid].get("name") or tid,
                    "level": 3 if table[tid].get("all_know") else lv,
                    "how_well": LEVEL_NAMES[3 if table[tid].get("all_know") else lv],
                    "through": "something you carry" if tid in kit and not (k and k[0] >= 3) else None,
                    "words": len(k[1]) if k else 0})
    speaks = line_tongue(r, table, {}, me)
    return {"tongues": out, "speaks": speaks,
            "note": "say(text, delivery={\"tongue\": id}) speaks a line in another tongue; speak_in changes your own"}
