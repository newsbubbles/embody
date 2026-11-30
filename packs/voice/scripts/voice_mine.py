use("voice")
# How you sound, as those who hear you hear it: speak in it.

def apply(ctx):
    v = ctx.actor.state.voice
    if not v:
        r = rules(ctx)
        return {"voice": None, "can_choose": bool(r.get("choose")),
                "note": "you have no voice of your own yet" + (": choose_voice sets one" if r.get("choose") else "")}
    accent = (rules(ctx).get("accents") or {}).get(v.get("accent")) if v.get("accent") else None
    return {"voice": dict(v), "accent": accent, "note": "this is how you sound to anyone who hears you"}
