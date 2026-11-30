"""Sounds: what things and creatures sound like, and who hears it. A horn, a bell, a bleat, rain, music in a room.
Each sound is words and data a sound model reads; the engine never makes audio. README.md is the guide; this is the
reference.

A world names it in its manifest (`"requires": ["sounds"]`), calls `install_rules(s, root, ...)` once in populate,
and puts a `sounds` table in the state of what makes them (a schema's state, or one body's):
    {name: {says, loudness, prompt, lasts, every, faint}}
`says` is the words a hearer reads ("a long horn call"). `loudness` runs 0 to 1. `prompt` is free data for a sound
model ({category, texture, seconds, ...}): the pack only carries it. `lasts` (world seconds) makes a lasting sound: it
stays in its place's `ambient` that long, so every look there shows it. `every` (world seconds) has a body nobody holds
make it on its own now and then, on the routine. `faint` is the words for one who hears it at the edge of its range
(default: `says`).

Who hears it: a sound of loudness L carries `reach * L ** curve` metres in the open (the root's rules), across places on
the same map, by ctx.within. A place's state may set `carry` (how well sound travels there: open ground 1, water more,
a forest less) and `muffle` (what its walls let through, 0 to 1: a sound going out of it or into it is cut by that).
The range to a hearer is the base times the mean `carry` of the two places, times each one's `muffle` when they
differ. Within the last `faint` share of that range it is heard faint. A sound with no spot to start from is heard
by everyone in its place, and a loud one (`next_door` loudness or more) faint in the places one way off.

Each place where it is heard gets one `sounded` event per level (clear, faint), seen only by those who heard it:
    {sound, says, loudness, prompt, level, source, source_name, from_place, toward, metres, lasts}
`toward` is the compass bearing from the nearest of those hearers to the sound, `metres` how far that one stood.

`sound(ctx, source, name)` (a world script with `use("sounds")`) makes one from any rule or verb. `make_sound` is the
verb a creature uses for its own. `sounds` lists the ones a body can make.
"""

PACK = {"name": "sounds", "description": "What things and creatures sound like, carried by loudness across places on "
                                         "one map, through how each place carries sound; lasting sounds stay in "
                                         "the ambient."}

FUEL = 200_000  # a verb's or a rule's budget: a bell heard by a town
EVERY = 60      # world seconds between a vacant body's chances to make one of its routine sounds

ACTIONS = {
    "sounds": {"script": "sounds_list", "doc": "The sounds you can make"},
    "make_sound": {"script": "sounds_make", "fuel": FUEL, "duration": 2,
                   "doc": "Make one of your sounds; whoever is in range hears it",
                   "params": {"sound": "its name in your sounds list"}},
}

BEHAVIORS = [{"script": "sounds_tick", "every": EVERY}]


def define(s):
    """The sounding schema: a creature with the two verbs and the routine. Idempotent."""
    s.define_schema("sounding", extends="creature", doc="A creature that makes sounds (packs/sounds).",
                    state={"sounds": {}}, actions=ACTIONS, behaviors=BEHAVIORS)


def install_rules(s, root, reach=400.0, curve=2.0, faint=0.3, next_door=0.7, max_carry=2.0, fuel=FUEL):
    """The rules on the root's `sound_rules` and the rule that ends lasting sounds. `reach`: metres a sound of
    loudness 1 carries in the open; `curve`: how fast range falls with loudness; `faint`: the outer share of a range
    heard faint; `next_door`: the loudness at which a sound with no spot is heard one way off; `max_carry`: the most
    any place's `carry` counts for. Idempotent: run it again to change them."""
    rules = {"reach": float(reach), "curve": float(curve), "faint": float(faint), "next_door": float(next_door),
             "max_carry": float(max_carry)}
    old = (s.inspect(root).get("state") or {}).get("sound_rules") or {}
    rules["seq"] = int(old.get("seq") or 0)  # lasting sounds already running keep their ids
    s.patch(root, {"sound_rules": rules})
    s.set_rule(root, "sounds_rule", kinds=["sound_ended"], fuel=fuel)
