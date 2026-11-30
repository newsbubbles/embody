# voice

How a creature sounds: a person, a goat, a machine. A voice is a few numbers and a line of words that a voice model
(or a mind) reads. It rides on the body's own lines and signs, so whoever hears a line hears how it sounded, words or
not. The pack names no accent and no voice: those are the world's.

`pack.py` is the reference. This page is the guide.

## Set it up

1. Name it in the manifest: `"requires": ["voice"]`.
2. Give your creatures the verbs: extend `voiced`, or copy `ACTIONS` from `pack.py` into your own schema.
3. Call the pack's `install_rules(s, root, ...)` once in `populate`, with `pack.py` loaded the way your build loads any
   pack's module:

```python
install_rules(s, root, accents={"hill": {"phrase": "hill speech, slow vowels"}}, choose=True,
              delivery_words={"emotion": ["calm", "weary", "glad", "afraid"]})
give_voice(s, reeve_id, {"pitch": 0.36, "rhythm": 0.5, "musicality": 0.29, "accent": "hill",
                         "accent_thickness": 0.53, "timbre": "plain", "line": "A low, plain voice, even-paced"})
```

## A voice

`{pitch, rhythm, musicality, accent_thickness, accent, timbre, line}`, kept secret on the body under `voice`.

- `pitch`, `rhythm` (pace: 0 slow, 1 fast), `musicality` (0 flat, 1 sung) and `accent_thickness` run from 0 to 1.
- `accent` names one of the world's accents, or is left out.
- `timbre` is free words: "smoke-rough", "glassy", "reedy".
- `line` is one sentence. A mind and a voice model lean on it most.
- A world may add keys of its own. They ride along.
- With the tongues pack, `tongue_accents` `{tongue: accent}` sets the accent a line in that tongue is heard in.

Only the world sets a voice: its rules, an author with `give_voice` (which checks it), or the body itself with
`choose_voice` where the world allows it. How a world makes a voice from a description (by age, people, build) is
the world's own code; it hands the result to `give_voice`.

## What each setting does

- `accents`: `{name: {phrase, ...}}`, or a list of names. With any set, a voice names one of them or none. Keys that
  start with `_` are skipped, so a file with a `_doc` loads as it is.
- `choose` (default true): a body with no voice may set its own once, with `choose_voice` (a guest's agent at its
  first session). After that it is the world's to change.
- `delivery_words`: `{field: [words]}`. The words `emotion` and `manner` take. A field with none listed takes any
  short word. These merge with the words other packs list (the tongues pack's `tongue`), whichever installs first.

## How it is heard

- Every `say` and `gestured` event the body makes carries `payload.speaker.voice`.
- Someone too far off for the words, or a beast that does not understand them, still gets the voice and the delivery,
  with no text.
- `say(text, delivery={"emotion": "weary", "manner": "clipped", "intensity": 0.4})` says how a line is delivered. The
  engine refuses a field the pack does not declare, a number outside 0 to 1, and a word the world does not list.
- `my_voice` tells a body how it sounds, with its accent's entry.

## What it does not do yet

- A voice does not change with the body: age, a wound, a cold.
- Delivery goes on speech and signs, not on other acts.
