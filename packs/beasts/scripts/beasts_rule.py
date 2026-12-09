use("beasts")
# The beasts' day and what they do when something happens near them. Any event kind the world names at install
# (dawn) is a day: forage regrows, beasts age and grow, go hungry or eat, keep or lose their loyalty, give birth,
# conceive and give what they give. The kinds named as the night (root `beast_night`) are when predators hunt; with
# none they hunt at the start of the day. With strike kinds too (root `beast_strike`), the night only brings a pack to
# its prey (stalks) or across a place (prowls), and the strike is when it falls on it. `arrived`: a kept guard growls at a stranger. `hit`, `missed`: a kept guard
# takes up its owner's fight, and an owner's blow costs loyalty; a wild beast a person hurts to half breaks off and
# runs (break_off). `killed`: a beast killed leaves a carcass.

def on(ctx, event):
    k = event.kind
    if k == "arrived":
        growl(ctx, event)
    elif k == "hit" or k == "missed":
        blows(ctx, event)
    elif k == "killed":
        t = ctx.get(event.target) if event.target else None
        if t is not None and t.state.beast:
            carcass(ctx, t)
    elif k in (ctx.root().state.beast_strike or []):
        strikes(ctx)
    elif k in (ctx.root().state.beast_night or []):
        hunts(ctx)
    else:
        day(ctx)

def growl(ctx, event):
    who = ctx.get(event.payload.get("who"))
    place = ctx.get(event.payload.get("place"))
    if who is None or place is None or who.state.beast or not who.is_a("creature"):
        return
    for b in ctx.children(place, "beast"):
        if not able(b) or b.state.down or b.state.asleep or b.state.owner is None or b.state.owner == who.id:
            continue
        sp = species_of(ctx, b)
        if not sv(b, sp, "guards", False):
            continue
        owner = ctx.get(b.state.owner)
        if owner is not None and owner.state.faction is not None and owner.state.faction == who.state.faction:
            continue
        ctx.emit("growled", target=place, reach=1, by=b.id, at=who.id)
        return

def blows(ctx, event):
    k = event.kind
    t = ctx.get(event.target) if event.target else None
    by = ctx.get(event.payload.get("by")) if event.payload.get("by") else None
    if t is None or by is None or t.parent is None:
        return
    if t.state.beast and t.state.owner == by.id:
        ctx.patch(t, {"loyalty": max(0, int(t.state.loyalty or 0) - 1)})
        ctx.emit("beast_loyalty", target=t, reach=0, loyalty=max(0, int(t.state.loyalty or 0) - 1), why="struck")
        return
    if k == "hit" and t.state.beast and t.state.owner is None and not by.state.beast:
        break_off(ctx, t, by, event.payload.get("hp"))
    for b in ctx.children(t.parent, "beast"):
        if b.state.owner != t.id or b.id == by.id or not able(b) or b.state.down:
            continue
        if sv(b, species_of(ctx, b), "guards", False) and b.state.attacked_by != by.id:
            ctx.patch(b, {"attacked_by": by.id, "asleep": False})  # its fighter tick takes up the fight

def break_off(ctx, b, by, hp):
    # a wild beast a person has hurt to half its hp (and not down) stops fighting and runs: one way out, home first,
    # else a place with no people in it, else any open way. Cornered, with no way open, it fights on.
    hp = int(b.state.hp or 0) if hp is None else int(hp)
    mx = int(b.state.max_hp or 0)
    if b.parent is None or b.state.dead or hp <= 0 or mx <= 0 or hp * 2 > mx:
        return
    home = ref(ctx, b.state.home)
    ways = []
    for e in ctx.edges(b.parent, "connects_to", "out"):
        q = ctx.get(e["target"])
        if q is not None and open_way(ctx, b, b.parent, q):
            ways.append(q)
    if len(ways) == 0:
        return
    to = None
    for q in ways:
        if home is not None and q.id == home.id:
            to = q
    if to is None:
        for q in ways:
            if to is None and len([c for c in ctx.children(q, "creature") if not c.state.beast]) == 0:
                to = q
    to = to or ways[0]
    ctx.patch(b, {"attacked_by": None, "attacked_at": None})
    ctx.emit("beast_broke_off", target=b.parent, reach=1, beast=b.id, species=b.state.species, by=by.id, to=to.id,
             hp=hp)
    walk_to(ctx, b, to, "broke off")

def day(ctx):
    ended = today(ctx)
    d = ended + 1
    ctx.patch(ctx.root(), {"beast_day": d})
    for p in ctx.find(type="place", limit=100000):
        f = p.state.forage
        if not f:
            continue
        new = {}
        for k, v in f.items():
            row = dict(v)
            mx = int(row.get("max") or 0)
            row["left"] = min(mx, int(row.get("left") or 0) + int(row.get("regrow") or 0)) if mx else int(row.get("left") or 0) + int(row.get("regrow") or 0)
            new[k] = row
        ctx.patch(p, {"forage": new})
    rot(ctx, d)
    if not ctx.root().state.beast_night:
        hunts(ctx)
    beasts = [b for b in ctx.find(type="beast", limit=100000) if able(b)]
    specs = {}
    for b in beasts:
        if b.state.species not in specs:
            specs[b.state.species] = species_of(ctx, b)
    for b in beasts:
        # the night is over: a pack that stalked or prowled and never struck goes back to its den
        if b.state.stalking or b.state.prowling:
            going(ctx, b, "dawn")
        elif predator(b, specs[b.state.species]):
            home = ref(ctx, b.state.home)
            out_far(ctx, b, specs[b.state.species], home is not None and b.parent.id != home.id)
    for b in beasts:
        age(ctx, b, specs[b.state.species])
    beasts = [b for b in beasts if not b.state.dead]
    full = {}
    for b in beasts:
        full[b.id] = int(b.state.fed or 0) >= int(sv(b, specs[b.state.species], "fed_max", 3))
    hunger(ctx, beasts, specs)
    beasts = [b for b in beasts if not b.state.dead]
    for b in beasts:
        # a wild grazer away from home goes back a way a day when home has more of what it eats than where it stands
        # (a goat that fled to a bare well); a hungry one has already walked to eat, and hunters keep to where they hunt
        sp = specs[b.state.species]
        if kept(b) or not b.state.home or b.state.down or b.state.dead or b.state.hungry or predator(b, sp):
            continue
        home = ref(ctx, b.state.home)
        if home is not None and forage_left(home, diet(b, sp)) > forage_left(b.parent, diet(b, sp)):
            step_home(ctx, b, "home")
    for b in beasts:
        if kept(b):
            loyalty(ctx, b, ended, d, full[b.id])
    births(ctx, beasts, specs, d)
    conceive(ctx, [b for b in beasts if not b.state.dead and b.parent is not None], specs, ended, d)
    for b in beasts:
        yields(ctx, b, specs[b.state.species])
    wanders_in(ctx)

def age(ctx, b, sp):
    a = int(b.state.age or 0) + 1
    ctx.patch(b, {"age": a})
    st = stage_for(sp, a)
    if st is not None and st.get("name") != b.state.stage:
        grow_into(ctx, b, sp, st)
    life = sv(b, sp, "lifespan", None)
    if life is not None and a > int(life) and ctx.rand.chance(float(sv(b, sp, "old_death", 0.2))):
        die(ctx, b, "age")

def hunger(ctx, beasts, specs):
    # every beast is a meal shorter; then they eat what the place gives, a meal each first so the land is shared,
    # then the rest of what they are short
    need = {}
    for b in beasts:
        sp = specs[b.state.species]
        fed = max(0, int(b.state.fed if b.state.fed is not None else sv(b, sp, "fed_max", 3)) - 1)
        need[b.id] = [fed, int(sv(b, sp, "fed_max", 3))]
    # the grown first, then the young, the old last: when the land is short it is the old who go, and the one at the
    # back goes without until it starves or leaves, which keeps a herd at what its land carries. A species that
    # `shares` (or a beast) eats emptiest first instead (the least fed, then the most days hungry), the grown before
    # the young among those, equals in an order drawn fresh each dawn: a shortfall moves round and kills nobody while
    # the land feeds most of them, though it leaves them all too thin to breed
    by = {}
    keys = []
    i = 0
    for b in beasts:
        by[b.id] = b
        share = bool(sv(b, specs[b.state.species], "shares", False))
        keys.append([1 if old(b, specs) else 0, need[b.id][0] if share else 0,
                     -int(b.state.hungry_days or 0) if share else 0, 1 if b.state.stage == "young" else 0,
                     ctx.rand.random() if share else 0, i, b.id])
        i = i + 1
    order = [by[k[6]] for k in sorted(keys)]
    for rnd in [1, 2]:
        for b in order:
            if b.state.down:
                continue
            fed, mx = need[b.id]
            want = min(1, mx - fed) if rnd == 1 else mx - fed
            if want > 0:
                eats = diet(b, specs[b.state.species])
                got = eat_forage(ctx, b.parent, eats, want)
                if got < want:
                    got = got + eat_carcass(ctx, b.parent, eats, want - got)
                need[b.id][0] = fed + got
    for b in beasts:
        sp = specs[b.state.species]
        fed = need[b.id][0]
        if fed > 0:
            ctx.patch(b, {"fed": fed, "hungry": False, "hungry_days": 0})
            continue
        hd = int(b.state.hungry_days or 0) + 1
        ctx.patch(b, {"fed": 0, "hungry": True, "hungry_days": hd})
        ctx.emit("beast_hungry", target=b, reach=1, days=hd, species=b.state.species)
        if not kept(b):
            if hd >= int(sv(b, sp, "starve_days", 2)):
                die(ctx, b, "hunger")
            elif not b.state.down:
                wander(ctx, b, diet(b, sp))

def old(b, specs):
    return b.state.stage in tags(sv(b, specs[b.state.species], "old_stages", ["old"]))

def wander(ctx, b, eats):
    # a hungry wild beast goes one way over, to where there is the most it eats; with nothing near, a way toward home
    best = None
    best_n = 0
    for e in ctx.edges(b.parent, "connects_to", "out"):
        p = ctx.get(e["target"])
        if p is None or not open_way(ctx, b, b.parent, p):
            continue
        n = forage_left(p, eats)
        if n > best_n:
            best = p
            best_n = n
    if best is not None:
        walk_to(ctx, b, best, "hunger")
    elif b.state.home and forage_left(ref(ctx, b.state.home) or b.parent, eats) > 0:
        step_home(ctx, b, "hunger")

def loyalty(ctx, b, ended, d, was_full):
    l = int(b.state.loyalty if b.state.loyalty is not None else 3)
    fed_by = b.state.fed_by or {}
    why = None
    if b.state.owner is not None:
        owner = ctx.get(b.state.owner)
        if owner is None or owner.state.dead:
            feral(ctx, b, "owner gone")
            return
        if fed_by.get(owner.id) == ended:
            l = l + 1
        elif not was_full:  # a day it could have eaten and its owner gave it nothing: neglect
            l = l - 1
            why = "not fed"
        if owner.parent is not None and b.parent is not None and owner.parent.id == b.parent.id:
            ctx.patch(b, {"with_owner": d})
        elif d - int(b.state.with_owner if b.state.with_owner is not None else d) >= 2:
            l = l - 1
            why = "left alone"
    elif any([v == ended for v in fed_by.values()]):
        l = l + 1
    if b.state.hungry:
        l = l - 1
        why = "hungry"
    l = max(0, min(5, l))
    ctx.patch(b, {"loyalty": l})
    if l <= 0:
        feral(ctx, b, why or "neglect")

def births(ctx, beasts, specs, d):
    for m in beasts:
        c = m.state.carrying
        if not c or m.state.dead or int(c.get("due") or 0) > d:
            continue
        sp = specs[m.state.species]
        ctx.patch(m, {"carrying": None})
        lit = tags(sv(m, sp, "litter", [1, 1]))
        n = ctx.rand.randint(int(lit[0]), int(lit[-1]))
        st0 = stage_for(sp, 0)
        base = sv(m, sp, "young_name", None) or (str(m.state.species).capitalize() + " young")
        young = []
        for i in range(n):
            sex = ctx.rand.choice(["m", "f"])
            state = {"species": m.state.species, "sex": sex, "age": 0, "fed": 2, "beast": True,
                     "owner": m.state.owner, "herd": m.state.herd, "follows": m.state.owner,
                     "loyalty": m.state.loyalty if kept(m) else None, "with_owner": d if m.state.owner else None,
                     "home": m.state.home, "pack": m.state.pack, "stage_names": True, "mother": m.id}
            if st0 is not None:
                state.update(stage_state(st0, sex, False, m))
            y = ctx.spawn(m.type, m.parent, name=unique_name(ctx, base), state=state)
            if st0 is not None:
                give_parts(ctx, y, st0)
            young.append(y.id)
        ctx.emit("beast_born", target=m, reach=1, mother=m.id, young=young, species=m.state.species)

def conceive(ctx, beasts, specs, ended, d):
    for f in beasts:
        sp = specs[f.state.species]
        if f.state.sex != "f" or f.state.carrying or f.state.down or int(f.state.fed or 0) < 2:
            continue
        if f.state.stage not in tags(sv(f, sp, "breeds", ["adult"])):
            continue
        if sv(f, sp, "season", False) and not (sp is not None and sp.state.in_season):
            continue
        mate = None
        for m in beasts:
            if (m.state.sex == "m" and m.state.species == f.state.species and m.parent.id == f.parent.id
                    and not m.state.down and int(m.state.fed or 0) >= 2 and m.state.stage in tags(sv(m, sp, "sires", ["adult", "old"]))):
                mate = m
                break
        if mate is None:
            continue
        # the land must carry one more: fewer of them here than it regrows a day, unless a keeper fed her by hand. The
        # old do not count: they eat last and go first, so a herd at its limit still makes young to follow them. The
        # young on the way do (a litter's least each): three nannies that conceive at one dawn are three more mouths
        kin = [b for b in beasts if b.parent.id == f.parent.id and b.state.species == f.state.species]
        here = len([b for b in kin if not old(b, specs)])
        here = here + sum([int(tags(sv(b, sp, "litter", [1, 1]))[0]) for b in kin if b.state.carrying])
        hand = any([v == ended for v in (f.state.fed_by or {}).values()])
        # a hunter's room is its prey, not the ground: well fed is enough (`room`: "fed"; grazers "forage")
        room = sv(f, sp, "room", "prey" if sv(f, sp, "preys_on", None) else "forage")
        if room == "forage" and here >= forage_regrow(f.parent, diet(f, sp)) and not hand:
            continue
        if room == "prey" and not hand:
            # a hunter's room is its prey: at least `prey_per` (3) of them within reach for each hunter there, one more
            kinds = tags(sv(f, sp, "preys_on", []))
            prey = 0
            for p in in_range(ctx, f, 1):
                prey = prey + len([c for c in ctx.children(p, "beast") if not c.state.dead and c.state.species in kinds])
            if prey < int(sv(f, sp, "prey_per", 3)) * (here + 1):
                continue
        if ctx.rand.chance(float(sv(f, sp, "breed_chance", 0.25))):
            ctx.patch(f, {"carrying": {"due": d + int(sv(f, sp, "gestation", 6)), "sire": mate.id}})
            ctx.emit("beast_carrying", target=f, reach=1, species=f.state.species)

def yields(ctx, b, sp):
    y = sv(b, sp, "yields", None)
    if not y or b.state.dead or not kept(b) or int(b.state.fed or 0) < 2:
        return
    if b.state.stage not in tags(y.get("stages") or ["adult"]):
        return
    if y.get("sex") and y.get("sex") != b.state.sex:
        return
    have = [c for c in ctx.children(b.parent, "thing") if c.state.yield_of == b.id]
    if len(have) >= int(y.get("max") or 2):
        return
    state = dict(y.get("state") or {})
    state["yield_of"] = b.id
    it = ctx.spawn(y.get("type") or "thing", b.parent, name=y.get("name") or "Yield", state=state)
    ctx.emit("beast_yielded", target=b, reach=1, item=it.id)

def rot(ctx, d):
    # meat a day, carrion two more, then bones. Each day it lies as carrion it feeds the ground it lies on, if its
    # species (or it) says what: `feeds_ground` {"forage": <a forage tag of the world's>, "regrow": n}, n more of
    # that row that day, up to its max. Only a row the place has; off unless declared
    for c in ctx.find(type="beast", limit=100000):
        cd = c.state.carcass_day
        if cd is None or not c.state.dead or c.state.food is None:
            continue
        if d - int(cd) >= 3:
            ctx.patch(c, {"food": None, "meals": 0, "description": "Bones, picked clean."})
            continue
        if d - int(cd) >= 1 and "meat" in tags(c.state.food):
            ctx.patch(c, {"food": ["carrion"]})
        if d - int(cd) >= 1:
            feed_ground(ctx, c)

def feed_ground(ctx, c):
    fg = sv(c, species_of(ctx, c), "feeds_ground", None)
    p = c.parent
    if not isinstance(fg, dict) or p is None or not p.state.forage:
        return
    tag = fg.get("forage")
    n = int(fg.get("regrow") or 0)
    row = p.state.forage.get(tag) if tag else None
    if row is None or n <= 0:
        return
    new = {k: dict(v) for k, v in p.state.forage.items()}
    mx = int(row.get("max") or 0)
    left = int(row.get("left") or 0) + n
    new[tag]["left"] = min(mx, left) if mx else left
    if new[tag]["left"] != int(row.get("left") or 0):
        ctx.patch(p, {"forage": new})

def predator(b, sp):
    return bool(sv(b, sp, "preys_on", None)) and not kept(b)

def hunts(ctx):
    # each hungry pack of wild predators (one species in one place) hunts once: the weakest prey within its range. With
    # strike kinds it only stalks a beast now (a person it still hunts at once), or some nights prowls (`prowls`)
    two = bool(ctx.root().state.beast_strike) and bool(ctx.root().state.beast_night)
    beasts = [b for b in ctx.find(type="beast", limit=100000) if able(b) and not b.state.down]
    specs = {}
    for b in beasts:
        if b.state.species not in specs:
            specs[b.state.species] = species_of(ctx, b)
    packs = {}
    for b in beasts:
        if predator(b, specs[b.state.species]) and not b.state.asleep:
            key = str(b.state.species) + "@" + b.parent.id
            packs.setdefault(key, []).append(b)
    for key in sorted(packs.keys()):
        pk = [b for b in packs[key] if not b.state.dead and not b.state.down]
        if not pk:
            continue
        sp = specs[pk[0].state.species]
        below = int(sv(pk[0], sp, "hunts_below", 1))  # only the hungry hunt: fed 0 by default
        if min([int(b.state.fed or 0) for b in pk]) >= below:
            continue
        hd = max([int(b.state.hungry_days or 0) for b in pk])
        ranging = hd >= int(sv(pk[0], sp, "range_after", 2))
        if two and not ranging and ctx.rand.chance(float(sv(pk[0], sp, "prowls", 0))) and prowl(ctx, pk, sp):
            continue
        prey = pick_prey(ctx, pk, sp, hd)
        if prey is None:
            continue
        if two and prey.state.beast:
            stalk(ctx, pk, prey, sp)
        else:
            hunt(ctx, pk, prey, sp, ranging)

def strikes(ctx):
    # the packs that stalk fall on their prey now: the one they marked, or the weakest in reach now if it went or
    # another is weaker; fed by now, or with nothing left in reach, they call it off
    marked = {}
    for b in ctx.find(type="beast", limit=100000):
        if able(b) and b.state.stalking:
            marked.setdefault(str(b.state.species) + ">" + str(b.state.stalking), []).append(b)
    for key in sorted(marked.keys()):
        group = marked[key]
        was = group[0].state.stalking
        for b in group:
            ctx.patch(b, {"stalking": None})
        pk = [b for b in group if not b.state.dead and not b.state.down]
        if not pk:
            continue
        sp = species_of(ctx, pk[0])
        below = int(sv(pk[0], sp, "hunts_below", 1))
        if min([int(b.state.fed or 0) for b in pk]) >= below:
            ctx.emit("beast_called_off", target=pk[0].parent, reach=1, hunters=[h.id for h in pk], prey=was, why="fed")
            continue
        hd = max([int(b.state.hungry_days or 0) for b in pk])
        prey = pick_prey(ctx, pk, sp, hd)
        if prey is None:
            ctx.emit("beast_called_off", target=pk[0].parent, reach=1, hunters=[h.id for h in pk], prey=was, why="no prey")
            continue
        hunt(ctx, pk, prey, sp, hd >= int(sv(pk[0], sp, "range_after", 2)))

def stalk(ctx, pk, prey, sp):
    # the pack comes to where its prey is and waits for the strike: anyone there sees it
    place = prey.parent
    for h in pk:
        if h.parent.id != place.id:
            walk_to(ctx, h, place, "stalk")
        ctx.patch(h, {"stalking": prey.id, "prowling": None})
        out_far(ctx, h, sp, True)
    ctx.emit("beast_stalks", target=place, reach=1, hunters=[h.id for h in pk], prey=prey.id, place=place.id,
             species=pk[0].state.species)

def prowl(ctx, pk, sp):
    # a night it only crosses a place in its reach, strikes nothing, and goes home at dawn
    lead = pk[0]
    home = ref(ctx, lead.state.home) or lead.parent
    places = [p for p in in_range(ctx, lead, 1) if p.id != home.id]
    if not places:
        return False
    to = ctx.rand.choice(places)
    for h in pk:
        if h.parent.id != to.id:
            walk_to(ctx, h, to, "prowl")
        ctx.patch(h, {"prowling": to.id, "stalking": None})
        out_far(ctx, h, sp, True)
    ctx.emit("beast_prowls", target=to, reach=1, hunters=[h.id for h in pk], place=to.id, species=lead.state.species)
    return True

def going(ctx, b, why):
    # done for the night (or driven off): back to its den
    ctx.patch(b, {"stalking": None, "prowling": None})
    home = ref(ctx, b.state.home)
    if home is not None and b.parent is not None and b.parent.id != home.id:
        walk_to(ctx, b, home, why)
    out_far(ctx, b, species_of(ctx, b), False)

def out_far(ctx, b, sp, out):
    # a pack out of its den is seen from afar by its species' `far_out` line; home, it is not
    line = sv(b, sp, "far_out", None)
    if line is None:
        return
    want = line if out else None
    if b.state.far != want:
        ctx.patch(b, {"far": want})

def herders(ctx, prey, place):
    # the people standing with a herd beast: awake and up, of the faction its `herd` names, or its owner and theirs
    owner = ctx.get(prey.state.owner) if prey.state.owner else None
    out = []
    for c in ctx.children(place, "creature"):
        if c.state.beast or c.state.dead or c.state.down or c.state.asleep:
            continue
        f = c.state.faction
        if prey.state.herd is not None and f is not None and f == prey.state.herd:
            out.append(c)
        elif owner is not None and (c.id == owner.id or (f is not None and f == owner.state.faction)):
            out.append(c)
    return out

def in_range(ctx, b, steps):
    # its place, its home, and the places next to its home; one step further when it ranges
    start = ref(ctx, b.state.home) or b.parent
    seen = {b.parent.id: b.parent, start.id: start}
    edge = [start]
    for i in range(steps):
        nxt = []
        for p in edge:
            for e in ctx.edges(p, "connects_to", "out"):
                q = ctx.get(e["target"])
                if q is not None and q.id not in seen and open_way(ctx, b, p, q):
                    seen[q.id] = q
                    nxt.append(q)
        edge = nxt
    return [seen[k] for k in sorted(seen.keys())]

def pick_prey(ctx, pk, sp, hd):
    # the weakest: young or old, hurt, alone, nobody's
    lead = pk[0]
    kinds = tags(sv(lead, sp, "preys_on", []))
    ranging = hd >= int(sv(lead, sp, "range_after", 2))
    places = in_range(ctx, lead, 2 if ranging else 1)
    people = bool(sv(lead, sp, "attacks_people", False)) or ranging
    ids = [x.id for x in pk]
    # scarce prey hide: a species keeps its last `refuge` (default 2) within the pack's reach out of its teeth
    # and the last grown male and the last grown female of it, so a herd can always come back
    count = {}
    for p in places:
        for c in ctx.children(p, "beast"):
            if not c.state.dead and c.state.species in kinds:
                count[c.state.species] = count.get(c.state.species, 0) + 1
                if c.state.stage == "adult":
                    k = c.state.species + ":" + str(c.state.sex)
                    count[k] = count.get(k, 0) + 1
    best = None
    best_s = 0
    for p in places:
        here = ctx.children(p, "creature")
        persons = [c for c in here if not c.state.beast and not c.state.dead and not c.state.down]
        for c in here:
            if c.state.dead or c.state.down or c.id in ids:
                continue
            if c.state.beast:
                if c.state.species not in kinds:
                    continue
                psp = species_of(ctx, c)
                if count.get(c.state.species, 0) <= int(sv(c, psp, "refuge", 2)):
                    continue
                if c.state.stage == "adult" and count.get(c.state.species + ":" + str(c.state.sex), 0) <= 1:
                    continue
            elif not people or len(persons) != 1:
                continue  # a person only alone, and only to the bold or the starving
            herd = len([x for x in here if x.state.beast and x.state.species == c.state.species and not x.state.down and x.id != c.id])
            weak = 0 if c.state.stage in ["young", "old"] else 3
            score = int(c.state.hp or 0) + weak + 2 * herd + (2 if c.state.owner else 0)
            if best is None or score < best_s:
                best = c
                best_s = score
    return best

def hunt(ctx, pk, prey, sp, ranging=False):
    place = prey.parent
    for h in pk:
        if h.parent.id != place.id:
            walk_to(ctx, h, place, "hunt")
        out_far(ctx, h, sp, True)
    ctx.emit("beast_hunts", target=place, reach=1, hunters=[h.id for h in pk], prey=prey.id, species=pk[0].state.species)
    if not prey.state.beast:
        for h in pk:  # a person is fought for real, at the pace of the fighters' ticks: they can run or fight
            ctx.patch(h, {"attacked_by": prey.id})
        return
    # each herder standing with it may turn the pack back: d20 + survival against 10 + 2 a hunter, 4 more if starving
    for g in herders(ctx, prey, place):
        roll = ctx.rand.roll("1d20") + bonus(g, "survival", ctx)
        if roll >= 10 + 2 * len(pk) + (4 if ranging else 0):
            ctx.emit("beast_turned_back", target=place, reach=1, by=g.id, hunters=[h.id for h in pk], prey=prey.id,
                     roll=roll)
            for h in pk:
                going(ctx, h, "turned back")
            return
    flee = ctx.rand.roll("1d20") + bonus(prey, "survival", ctx)
    if flee >= 10 + 2 * len(pk):
        ways = [ctx.get(e["target"]) for e in ctx.edges(place, "connects_to", "out")]
        ways = [w for w in ways if w is not None and open_way(ctx, prey, place, w)]
        if ways:
            walk_to(ctx, prey, ctx.rand.choice(ways), "fled")
            ctx.emit("beast_fled", target=prey, reach=1, hunters=[h.id for h in pk], roll=flee)
            return
    # the herd stands with its own (wild with wild, kept with kept), and the owner's guard beasts with the owner's
    owner = prey.state.owner
    guard = []
    for b in ctx.children(place, "beast"):
        if b.state.down or b.state.dead or b.id == prey.id:
            continue
        herd = b.state.species == prey.state.species and b.state.stage != "young" and kept(b) == kept(prey)
        dog = owner is not None and b.state.owner == owner and sv(b, species_of(ctx, b), "guards", False)
        if herd or dog:
            guard.append(b)
    for rnd in range(6):
        for h in pk:
            if not h.state.down and not prey.state.down:
                strike(ctx, h, prey, False)
        if prey.state.down:
            break
        standing = [h for h in pk if not h.state.down]
        for g in guard:
            if not g.state.down and standing:
                strike(ctx, g, ctx.rand.choice(standing), False)
        if len([h for h in pk if h.state.down]) * 2 >= len(pk):
            break
    if prey.state.down:
        ctx.patch(prey, {"dead": True})
        ctx.emit("killed", target=prey, reach=1, by=pk[0].id, why="hunt")
        carcass(ctx, prey)
    else:
        ctx.emit("beast_hunt_failed", target=place, reach=1, hunters=[h.id for h in pk], prey=prey.id)

def wanders_in(ctx):
    # a hunter gone from the map comes back from beyond it once its prey is plentiful again
    for sp in ctx.find(type="species", limit=1000):
        w = sp.state.wanders_in
        if not w:
            continue
        mine = [b for b in ctx.find(type="beast", state={"species": sp.name}, limit=100000) if not b.state.dead and not kept(b)]
        if mine:
            continue
        kinds = tags(sp.state.preys_on)
        prey = [b for b in ctx.find(type="beast", limit=100000) if not b.state.dead and b.state.species in kinds]
        if len(prey) < int(w.get("prey") or 4):
            continue
        at = ref(ctx, w.get("at"))
        if at is None:
            continue
        n = tags(w.get("count") or [2, 2])
        st = None
        for s0 in (sp.state.stages or []):
            if s0.get("name") == "adult":
                st = s0
        come = []
        for i in range(ctx.rand.randint(int(n[0]), int(n[-1]))):
            sex = "m" if i == 0 else ctx.rand.choice(["m", "f"])
            state = {"species": sp.name, "sex": sex, "age": int(st.get("from") or 0) if st else 0, "fed": 1, "beast": True,
                     "home": at.id, "pack": True, "stage_names": True}
            if st is not None:
                state.update(stage_state(st, sex, False, sp))
            base = stage_name(st, sex) if st else None
            b = ctx.spawn(w.get("type") or "beast", at, name=unique_name(ctx, base or sp.name.capitalize()), state=state)
            if st is not None:
                give_parts(ctx, b, st)
            come.append(b.id)
        ctx.emit("beast_wandered_in", target=at, reach=1, species=sp.name, beasts=come)
