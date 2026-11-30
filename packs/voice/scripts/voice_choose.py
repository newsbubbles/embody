use("voice")
# Set your own voice, once, where the world lets a body choose; after that it is the world's to change.

def check(ctx):
    if not rules(ctx).get("choose"):
        return "this world gives voices; you do not choose one here"
    if ctx.actor.state.voice:
        return "you have a voice already: my_voice says how you sound"
    bad = problems(ctx, (ctx.params or {}).get("voice"))
    if bad:
        return bad
    return True

def apply(ctx):
    v = dict((ctx.params or {}).get("voice"))
    secret = list(ctx.actor.state.secret or [])
    if "voice" not in secret:
        secret.append("voice")
    ctx.patch(ctx.actor, {"voice": v, "secret": secret})
    return {"voice": v, "note": "this is how you sound now"}
