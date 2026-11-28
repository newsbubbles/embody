"""This world's water: a body carries it, the land takes it, and a skin, a cask and a source give it back. Taken out
of the engine's d20 pack on 2026-11-28 with everything it leans on (its verbs, the thirst, the walks to water, the
waterskin and its rules history), so the d20 pack is dice and blows for any world. The hooks it fills in the d20 rules
(thirst on a roll, rest that needs water, a thirst-down, washing a wound, sweat) are this world's packs/needs.

- Water: `water` (0 to 10) falls by 1 a beat under shade and 2 on open ground, nothing beside a source (a
  place with `water_source`, or a cask or cistern here with something `left`). The beat is a minute in a
  turn-based story; a hosted world sets its own with `set_pace` (the Reach: one point every 2.4 world hours).
  At 3 you are thirsty; at 0 you lose hp instead, down to 0 and no further: thirst puts a body down
  (`downed_by: thirst`) and a drink brings it back up (`rose`). Left down and dry it dies: `fading` each world
  day it lasts (with `day` and `of`), `died` (`why: thirst`) when its days are spent, counted from when it went
  down. The days go by `body`: 1 for a body of 2 or less, 2 for 3, 3 for 4 and up. A world sets
  `thirst_death_days` on its root in the same shape (`{"0": 1, "3": 2, "4": 3}`: the days for a body of at least
  that much), or false for a thirst that never kills. `drink` from a waterskin (+4; a
  full body refuses, so no draw is poured away), `fill` one at a source, and `pour` what one holds into a store here
  (a thing with `water_source` and a `left`: a cask, a jar, a cistern), a skin, or someone here (their first skin with
  room): all of it by default or `amount` draws, never past the store's `capacity` (none: no cap); the rest stays in
  the skin, and `poured` says by, item, store, amount, left and kept. An endless source takes nothing. A body
  nobody embodies looks after itself (the `quench` behavior): thirsty, it drinks from a skin in hand, else from a source here; with nothing
  here it walks toward the nearest water it knows the way to (up to six steps, one step a look; hidden places
  only for their own faction) and walks back to its `post` the same way. No walk steps into or through a place
  where someone of a side that has outlawed the body stands on their feet: it goes around, or waits. A held seat
  gone idle (a mind on a watcher) looks after itself the same way. Stepping out of a vehicle (its way out is
  alight) or of any place with `way_out: true` counts as a step, into the place that holds it, so a body aboard a
  dry hauler climbs down for water; `way_out: false` keeps a sealed place's own. The walks arrive `quiet`. At an endless
  source (a place with `water_source`, or a source thing with no `left`) it drinks its fill (a draw a look until
  it is within a draw of full) and fills its skin; a store with a count (`left`) gives it one draw, the fullest
  store first, and no skinful, so idle bodies never drink a cask dry. A source with `keep_for` (a faction, an
  entity id, or a list of them) is not drunk or walked to by anyone else's idle care; held seats and deeds are
  not stopped by it. A body that is down drinks what is
  put in its hand. An embodied seat decides for itself while it is in use; quench is an `idle` behavior, so a
  seat that has done nothing for the world's `idle_after` (a mind on a watcher, a player asleep) drinks what is
  in reach, a skin in hand or a source here, and never walks: where a held body stands is its seat's choice. `python packs/water/soak.py <world> --days N` runs a world that long with nobody playing and says who
  went dry and which sources ran out.
- Sweat: heavy work costs water on top of the beat. A blow in a fight (`attack`, or a fighter's own), `harvest`,
  `dig`, `dress`, `break` (a lock forced) and a walk (`go`, `crawl`) to or from open ground under more than half
  your `carry` each cost a point (`sweated`, reach 0, with `by` and `cost`). Talk, look, wait, `pick` and `drink`
  are free; works labour pays in its own tick. A world sets `sweat` on its root to tune it: a table by key (a verb,
  or `fight` and `heavy_walk`) laid over the default `{fight: 1, harvest: 1, dig: 1, dress: 1, break: 1,
  heavy_walk: 1}`, or `false` for none.
"""

PACK = {"name": "water", "description": "Water a body carries: thirst, drinking, skins, sources, and the walks to water."}
REQUIRES = ["d20"]

BODY_KEYS = ["water", "max_water", "thirsty"]
CHRONICLE_ROUTINE = ["sweated", "drank", "filled", "thirsty", "parched"]
WAYS_OUT = {"down (wounds)": "rest with water, or someone tends you", "down (thirst)": "drink, before the days run out"}

# The water rules' history, as the d20 pack logged it before they moved here: each keeps the source it was logged
# under (`source`), so a world that has them sees nothing new.
RULES = [{'id': 'rest-mends', 'date': '2026-11-10', 'was': 'A wound stayed until someone healed it.', 'now': 'Rest mends: a body with water in it gets a point of hp back each beat, and one a wound put down gets up on its own at 2. tend (survival vs 12) gets someone down up at 1; medicine heals at once. Mending costs water: a point for every second point given back, and a bare-hands tend spends a draw.', 'recheck': ['notes on healing', 'plans that wait for a wound to close'], 'guide': ['player', 'mind'], 'source': 'd20'}, {'id': 'sweat', 'date': '2026-11-11', 'was': 'Only time made a body thirsty.', 'now': 'Heavy deeds cost a point of water each (sweated): a blow, harvest, dig, dress, break, and walking to or from open ground under more than half your carry. Talk, look, wait, pick and drink are free. A sleeper dries at half the pace.', 'recheck': ['water plans', 'watch filters on water'], 'guide': ['player', 'mind'], 'source': 'd20'}, {'id': 'thirst-kills', 'date': '2026-11-14', 'was': 'Thirst put a body down and never killed it.', 'now': 'Thirst kills, slowly: a body thirst put down that stays dry gets fading each world day and dies (died, why: thirst) after 1, 2 or 3 days by its body. Water or a tend clears the count.', 'recheck': ['water plans', 'watch filters: wake on fading'], 'guide': ['player', 'mind'], 'source': 'd20'}, {'id': 'thirst-walks-stay-safe', 'date': '2026-11-21', 'was': 'A held seat gone idle (a mind on a watcher) walked its body to the nearest water on its own, and the walk went through any place, even one where the people who had outlawed it stood.', 'now': 'A held seat drinks what is in reach while idle (a skin in hand, a source here) and never walks; a thirsty idle seat stays where its mind left it, so carry water. A body nobody holds still walks for water, but never into or through a place where someone of a side that outlawed it stands.', 'recheck': ['minds that count on idle care to fetch water', 'watchers left far from water'], 'guide': ['player', 'mind'], 'source': 'd20'}, {'id': 'held-seats-fetch-water', 'date': '2026-11-21', 'was': 'A held seat gone idle drank only what was in reach and never walked, so a mind on a watcher far from water went down from thirst.', 'now': 'A held seat gone idle looks after itself again as a body nobody holds does: thirsty, it walks to the nearest water it knows and back to its post, by the same safe way (never into or through a place where someone of a side that outlawed it stands).', 'recheck': ['minds that carry water only because idle care would not fetch it'], 'guide': ['player', 'mind'], 'source': 'd20'}, {'id': 'idle-seats-keep-their-place', 'date': '2026-11-23', 'was': "A held seat gone idle (a player or a mind on a watcher) was walked back to its post, a template's or an old water walk's, even where its player had walked it on purpose.", 'now': 'A held seat gone idle walks only for water, and back only to the place it left for it, while its player has done nothing since. A post is for a body nobody holds. A body whose state says `stays` drinks what is at hand and is never walked, for water or a post.', 'recheck': ['watch filters that expect a quiet arrived at the post', 'minds that count on idle care to bring them home'], 'guide': ['player', 'mind'], 'source': 'd20'}]

WATER_STATE = {"water": 10, "max_water": 10, "thirsty": False}
WATER_ACTIONS = {'drink': {'script': 'drink', 'doc': 'Drink from a skin or a vessel within reach (+4 water)', 'targets': 'thing', 'scope': 'any', 'duration': 2}, 'fill': {'script': 'fill', 'doc': 'Fill a skin you hold at a source here', 'targets': 'thing', 'scope': 'held', 'duration': 5}, 'pour': {'script': 'pour', 'doc': 'Pour what a skin you hold carries into a store here (a cask, a jar, a cistern), a skin, or someone here (into their skin), up to what it holds', 'targets': 'any', 'scope': 'here', 'listed': 'ok', 'duration': 5, 'params': {'item': 'the skin you pour from (default: the first you hold with water in it)', 'amount': 'draws to pour (default: all)'}}}
WATER_BEHAVIORS = [{"script": "thirst", "every": 60, "always": True}, {"script": "quench", "every": 60, "idle": True}]


def _with(d, after, more):
    # d with `more` set right after the key `after`, in order (a card and a verb list read in the order they were written)
    out = {}
    for k, v in d.items():
        out[k] = v
        if k == after:
            out.update(more)
    return out


def define(s):
    """The combatant again with water in it (d20 defines it first), and the waterskin. Idempotent."""
    from packs.d20.pack import COMBATANT_ACTIONS, COMBATANT_BEHAVIORS, COMBATANT_STATE
    state = _with(_with(COMBATANT_STATE, "max_hp", {"water": 10, "max_water": 10}), "yielded", {"thirsty": False})
    s.define_schema("combatant", extends="creature",
                    doc="Someone the d20 rules apply to: three stats, skills, hp, water, and the verbs of a fight.",
                    state=state, actions=_with(COMBATANT_ACTIONS, "challenge", WATER_ACTIONS),
                    behaviors=[*WATER_BEHAVIORS, *COMBATANT_BEHAVIORS])
    s.define_schema("waterskin", extends="thing", doc="Holds water. left out of capacity.",
                    state={"portable": True, "capacity": 3, "left": 3, "description": "A goatskin, heavy and cool.",
                           "description_full": "A goatskin, heavy and cool.", "description_empty": "A goatskin, slack and dry."})
