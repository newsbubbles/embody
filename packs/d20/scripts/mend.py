use("common")
def tick(ctx):
    # rest: a body mends a point of hp a beat (the world's pace for mend), down or up, and one a wound put down gets
    # up at 2. Asleep it mends twice as fast. The world's needs say when rest may mend, what it costs and which downs
    # it does not lift (the needs pack: may_rest, rested, rest_lifts).
    me = ctx.self
    st = me.state
    if st.dead:
        return
    if st.bruised_with:
        forgive_all(ctx, me)  # the days since a fight: the factions it bruised forgive a point a day
    if not may_rest(me):
        return
    v = int(st.hp or 0)
    mx = int(st.max_hp or 6)
    if v >= mx:
        return
    # asleep, a body mends two points a beat for the cost of one
    v = min(mx, v + (2 if st.asleep else 1))
    changes = {"hp": v}
    extra = rested(ctx, me, changes)
    if v > mx // 2 and st.wounded:
        changes["wounded"] = False
    rose = bool(st.down and rest_lifts(me) and v >= 2)
    if rose:
        changes["down"] = False
    ctx.patch(me, changes)
    ctx.emit("mended", target=me, reach=0, payload=extra, hp=v, wounded=changes.get("wounded", st.wounded))
    if rose:
        ctx.emit("rose", target=me, reach=1, by="rest")
