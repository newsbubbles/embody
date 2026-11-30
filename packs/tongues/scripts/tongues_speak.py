use("tongues")
# Speak in another tongue you know, from now on.

def check(ctx):
    tid = (ctx.params or {}).get("tongue")
    table = tongue_table(rules(ctx))
    if tid not in table:
        return {"reason": "no tongue " + str(tid) + " here", "code": "no_tongue",
                "hint": "my_tongues lists the ones you know"}
    if level_in(ctx.actor, tid)[0] < 1 and not table[tid].get("all_know"):
        return {"reason": "you do not know " + str(table[tid].get("name") or tid), "code": "unknown_tongue",
                "hint": "my_tongues lists the ones you know"}
    return True

def apply(ctx):
    tid = (ctx.params or {}).get("tongue")
    ctx.patch(ctx.actor, {"tongue": tid})
    return {"speaks": tid, "note": "your lines are in it now, unless one names another"}
