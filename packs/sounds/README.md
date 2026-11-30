# sounds

What things and creatures sound like, and who hears it: a horn on a ridge, a bell, a bleat, rain, a fiddle in a hall.
A sound is words plus data that a sound model (or a mind) reads. The engine makes no audio. Loudness and the places
in between decide who hears a sound, clear or faint. The pack names no sound and no place: those are the world's.

`pack.py` is the reference. This page is the guide.

## Set it up

1. Name it in the manifest: `"requires": ["sounds"]`.
2. Give the makers the verbs: extend `sounding`, or copy `ACTIONS` and `BEHAVIORS` from `pack.py` into your own schema.
3. Call the pack's `install_rules(s, root, ...)` once in `populate`, with `pack.py` loaded the way your build loads any
   pack's module.
4. Put a `sounds` table in the state of what makes them (a schema's state for every goat, one body's for one horn).

```python
install_rules(s, root, reach=400, curve=2, faint=0.3)
s.patch(goat_id, {"sounds": {"bleat": {"says": "a goat's bleat", "faint": "a far-off bleat", "loudness": 0.4,
                                       "every": 900, "prompt": {"category": "animal", "seconds": 1}}}})
s.patch(lake_id, {"carry": 1.6})      # sound runs over water
s.patch(hall_id, {"muffle": 0.2})     # thick walls let a fifth through
```

## A sound

`{name: {says, loudness, prompt, lasts, every, faint}}` in the maker's `sounds`.

- `says`: the words a hearer reads ("a long horn call").
- `loudness`: 0 to 1.
- `faint`: the words for one at the edge of its range. Default: `says`.
- `prompt`: free data for a sound model (`category`, `texture`, `seconds`, ...). The pack only carries it.
- `lasts`: world seconds. A lasting sound stays in its place's `ambient.sounds` for that long, so every look there
  shows it (music, rain, a mill wheel).
- `every`: world seconds. A body nobody holds makes the sound on its own about that often, on the routine.

## How far it carries

- In the open, a sound of loudness L carries `reach * L ** curve` metres. The world sets `reach` (what loudness 1
  means) and `curve`.
- A place may set `carry`: how well sound travels there. Open ground is 1, water more, a forest less. It counts for
  at most `max_carry`.
- A place may set `muffle`: what its walls let through, 0 to 1. A sound going out of that place or into it is cut by
  that share.
- The range to a hearer in the same place is the base times that place's `carry`. To a hearer in another place, it is
  the base times the mean `carry` of the two places, times the `muffle` of each.
- A hearer in the outer `faint` share of the range hears it faint.
- Hearers are found by distance on the map (`ctx.within`), across places in the same frame.
- A sound with no spot to start from is heard clear by everyone in its place. A loud one (`next_door` loudness or
  more) is heard faint in the places one way off.

## How it is heard

- Each place where it is heard gets one `sounded` event per level (clear, faint). Only those who heard it see it.
  The payload: `{sound, says, loudness, prompt, level, source, source_name, from_place, toward, metres, lasts}`.
- `toward` is the compass bearing from the nearest of those hearers to the sound. `metres` is how far that one stood.
- The maker, and whoever made it sound, always hear it.
- `make_sound` (param `sound`) is the verb a creature uses for its own sounds. `sounds` lists them.
- A world script with `use("sounds")` can call `sound(ctx, source, name)`, or `sound(ctx, source, name, entry)` with
  an entry of its own, from any verb or rule: a bell when the hour strikes, a crash when a wall falls.

## What it does not do yet

- The places between the maker and a hearer are not traced. Only the two ends count.
- A lasting sound stays in the place where it started, even if its maker walks away.
- Echo and wind are not modelled.
