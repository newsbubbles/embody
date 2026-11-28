use("common")
def on(ctx, event):
    # installed on the root: the dead do nothing, the down do little, a brace lasts until your next deed and so does sleep
    a = ctx.get(event.actor) if event.actor else None
    if a is None:
        return
    verb = event.payload.get("verb")
    if event.kind == "before_act":
        if a.state.dead:
            ctx.reject("the dead do nothing", "this seat is over; join another or watch")
        if a.state.down:
            # yield and crawl, and what the world's needs let a body that is down still do (down_verbs)
            ways = [["yield", "<who>"]] + down_verbs() + [["crawl", "<place>"]]
            if verb not in [w[0] for w in ways]:
                names = [w[0] for w in ways]
                calls = ["act('" + w[0] + "', " + w[1] + ")" for w in ways]
                ctx.reject("you are down: you can " + ", ".join(names[:-1]) + " or " + names[-1],
                           ", ".join(calls[:-1]) + " or " + calls[-1])
    elif event.kind == "act":
        if a.state.braced and verb != "brace":
            ctx.patch(a, {"braced": False})
        if a.state.asleep and verb not in ["sleep", "wake"]:
            # a deed wakes the one who does it
            ctx.patch(a, {"asleep": False})
            ctx.emit("woke", target=a, reach=1, by=a.id, why="rose")
        # what a deed costs the body, in the world's needs (the needs pack: none by default)
        after_deed(ctx, a, verb, event)
