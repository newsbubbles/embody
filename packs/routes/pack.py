"""Routes: walking from here to a place by name, the way a map app plans a trip. README.md is the guide; this is the
reference.

A world names it in its manifest (`"requires": ["routes"]`) and gives its walkers the verbs: extend `traveller` (a
creature with them), or copy `ACTIONS` into its own schema. Nothing else is needed; `install_rules` changes the
defaults.

`route(to)` plans and changes nothing: the shortest walk by metres over the ways the body knows (a hidden way only
when it knows it), from the place it stands in to the place named `to` (a place's name, or its id), with each way
by name, its metres and minutes, the whole walk's minutes and the world time it would end. No ids are needed.

`travel(to, spot)` walks it. The walk takes time: metres over the body's pace (its `speed_mps`, else the rules'
`pace`, else the root's `walk_mps`, else 1.4 m/s). Nothing ticks while a body walks; it crosses each way by the
world's own verb for that (`go`, or the rules' `go`), as a queued deed of its own (ctx.later) at the moment it is
halfway along the way, so the world's own checks (a lock, a hidden way, a storm that pins it) and events (who sees it
leave and come in) hold as for a step by hand, and those in each place it passes see it come and go. The first way is
checked before it sets out. Its last stretch takes it off the way's end into the place: to `spot` (a landmark's name
there), else a spot near the place's own, so walkers do not stand in its doorway.

Where it is on the way: on a world whose places and ways are drawn on one map (every way it walks has a `route`, the
place it stands in has a spot, and no place on the way starts its own frame), its `layout.along` carries the whole
walk, so the map, `apart`, `nearness` and the watch page work out its spot from the clock whenever they look. On a
world with no map the walk still takes its time, and the body is where the engine puts it at each crossing.

A walk stops where the walker is (the engine's `halted` {at, to, why}) when it does anything else (a deed, a step;
`route` is a look, and does not stop it), when anyone does a deed to it, or when anything moves it where the walk does
not lead; `travel` again plans afresh from there. A crossing the world refuses stops it short too. On arriving, or
when a crossing is refused, the walker gets `journey_ended` {why: arrived | refused | lost, place, reason?} (reach 0),
so a mind's wait() wakes then; a halt is its own `halted`. While it walks, perceive shows it `moving` {toward: the next place it crosses into} to everyone
who sees it, and to itself also {to, arrives_in}.

The rules sit on the root's `route_rules` (install_rules): {go, pace, leg_m, places_max}. `go` is the verb that
crosses a way (default "go"); `leg_m` the metres of a way with no route, no `length` and no spots to measure between
(default 20); `places_max` how many places a plan looks through (default 300).
"""

PACK = {"name": "routes", "description": "Walking from here to a place by name: plan the way over the ways a body "
                                         "knows, then walk it in world time, crossing each way by the world's own verb."}

FUEL = 500_000  # a plan over a few hundred places
GO = "go"
LEG_M = 20
PLACES_MAX = 300

ACTIONS = {
    "route": {"script": "routes_plan", "reach": "self", "fuel": FUEL, "moving_ok": True, "secret_params": True,
              "doc": "Plan a walk to a place you know the way to, by name: each way, its metres and minutes, and when "
                     "you would get there. Changes nothing; travel(to) walks it",
              "params": {"to": "the place's name"}},
    "travel": {"script": "routes_travel", "reach": "self", "fuel": FUEL, "secret_params": True,
               "doc": "Walk to a place you know the way to, by name. It takes world time; you get journey_ended when "
                      "you arrive. Anything you do on the way stops you where you are",
               "params": {"to": "the place's name", "spot": "a landmark's name there to walk to (optional)"}},
    "routes_step": {"script": "routes_step", "reach": "self", "fuel": FUEL, "hidden": True,
                    "doc": "A walk's own next step (it runs itself)"},
}


def define(s):
    """The traveller schema: a creature with the verbs. Idempotent."""
    s.define_schema("traveller", extends="creature", doc="A creature that plans and walks routes (packs/routes).",
                    actions=ACTIONS)


def install_rules(s, root, go=GO, pace=None, leg_m=LEG_M, places_max=PLACES_MAX):
    """The settings on the root (see the module doc). Idempotent: run it again to change them."""
    if pace is not None and not (isinstance(pace, (int, float)) and pace > 0):
        raise ValueError("pace is metres a second, more than 0")
    s.patch(root, {"route_rules": {"go": str(go), "pace": pace, "leg_m": float(leg_m),
                                   "places_max": int(places_max)}})
