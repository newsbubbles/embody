# rumors

Word that travels between people. A body holds the rumors it has heard. A body nobody holds passes one on during its
routine, by a roll, to someone it is with. A mind reads what it has heard and tells it only when it wants to. The
pack names no rumor and no group: what a rumor says, what starts one and who passes word to whom are the world's.

`pack.py` is the reference. This page is the guide.

## Set it up

1. Name it in the manifest: `"requires": ["rumors"]`.
2. Give your people the verbs and the routine. Either extend `gossip` (a creature with `rumors`, `tell` and the
   routine), or copy `ACTIONS` and `BEHAVIORS` from `pack.py` into your own schema. A body spawned before its schema
   had the routine needs the routine scheduled.
3. Call the pack's `install_rules(s, root, ...)` once in `populate`, with `pack.py` loaded the way your build loads
   any pack's module. Run it again to change a setting:

```python
install_rules(s, root, dc=14, share="faction", fresh_for=86400,
              news={"outlawed": "{target} is outlawed by the {faction}"})
plant(s, crier_id, "The ferry stops at the next new moon", about=None)
```

## What each setting does

- `die` (default `"1d20"`) and `dc` (default 15): a vacant body passes a rumor on when `die` + its own `gossip`
  meets `dc`. `gossip` is a number on the body (default 0). A loud market crier has a high one, a hermit a low one.
- `share`: a state key. When it is set, only two bodies with the same value of that key pass word on the routine
  (the same faction, the same crew). A mind can still `tell` anyone.
- `fresh_for`: world seconds. A vacant body stops passing on a rumor older than this. A mind still holds it and can
  tell it.
- `keep` (default 20): how many rumors one body holds. The oldest goes first.
- `line` (default `"{says}"`): what the teller says, low, when it tells. It can use `{says}` and `{about}`.
- `instruction`: what a mind reads with its rumors and with each new one. The default tells it to weigh who told it,
  and to pass a rumor on only if it believes it and wants that person to know.
- `told_note` and `saw_note`: the line written into a body's memory when it hears one. `None` writes none.
- `news`: `{event kind: line}`. When the world emits one of those kinds, every creature in the place it happened hears
  a rumor of it first-hand. The one it is about is left out. In the line, `{actor}` and `{target}` become names, and
  `{<key>}` becomes that key of the event's payload (an id becomes the name).

## How word moves

- **A mind chooses.** On a new rumor it gets a `heard_rumor` event and a line in its memory. `rumors` lists what it
  holds, numbered. `tell` with `{"rumor": <number>}` says one low to someone here. Nothing makes a mind tell.
- **A vacant body rolls.** Every `EVERY` world seconds (300 unless your schema says otherwise), a body nobody holds
  that holds a rumor picks one person here at random. It skips people it has told everything it holds, the person a
  rumor is about, and the one who told it the rumor. It rolls once, and on a hit tells that person the newest rumor
  they have not had from it. The engine never runs the routine on a held body.
- **One record, every copy.** A rumor keeps one `id` everywhere it goes, so nobody holds it twice. Each copy says who
  told it and how many tellings it came through (`hops`), so a mind can weigh fourth-hand word against something it
  saw.
- **The line is real speech.** A telling is a low `say`. Those close by hear the words, and the rest of the room hears
  that something was said low. The pack does not read speech, so a mind that passes a rumor on in its own words gives
  the listener only what the listener's own mind makes of it.

## What it does not do yet

- A rumor does not change as it travels (a name dropping to a description, a detail lost).
- Someone who overhears a low telling does not get the record. They have heard the words, as speech.
- Rumors do not contradict or replace each other.

## Events

- `heard_rumor`, reach 0, on the one who heard: `{rumor, says, about, by, instruction}`. `by` is None when they saw
  it first-hand.
- Each telling is a `say` with `low: true` and `to`.
