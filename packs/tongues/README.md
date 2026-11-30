# tongues

Spoken languages, for any world whose speaking beings do not all speak alike: peoples, species, machines, spirits.
A body knows tongues at a level. A line said in a tongue reaches each hearer as they know it: in full, with the words
they know and the rest as that tongue's own sounds, or as sounds alone. Each word's sound comes from the word and the
tongue, so it is the same every time and to every hearer, and a player can pick a tongue up by ear. The pack names no
tongue: those are the world's.

`pack.py` is the reference. This page is the guide.

## Set it up

1. Name it in the manifest: `"requires": ["tongues"]`.
2. Give your speakers the verbs: extend `speaking`, or copy `ACTIONS` from `pack.py` into your own schema.
3. Call the pack's `install_rules(s, root, tongues, default=..., split=...)` once in `populate`, with `pack.py`
   loaded the way your build loads any pack's module. Then give bodies their tongues with `give_tongues`.

```python
install_rules(s, root, {
    "common": {"name": "Trade speech", "all_know": True},
    "deep": {"name": "Deep speech", "heard_as": "a low, rolling tongue",
             "sounds": {"onsets": ["", "b", "d", "g", "r", "th"], "vowels": ["a", "o", "u", "ai"],
                        "codas": ["", "", "r", "rn"], "letters_per_syllable": 3, "syllables": [1, 3]},
             "lexicon": {"water": "aqa", "gate": {"as": "torr", "level": 2}}},
    "shallows": {"name": "Shallows speech", "kin": ["deep"], "sounds": {"onsets": ["v", "l"], "vowels": ["e", "i"]}},
}, default="common")
give_tongues(s, miner_id, {"common": 3, "deep": {"level": 1, "words": ["bring"]}}, speaks="common")
```

## A tongue

- `name`: what those who know it call it.
- `heard_as`: what one who does not know it hears ("a low, rolling tongue").
- `sounds`: the sound sketch, which every made-up word is drawn from.
  - `onsets`, `vowels` and `codas` are lists of sounds. Put `""` in onsets or codas so a syllable may have none.
  - `letters_per_syllable` sets how long a word runs: a longer word gets more syllables.
  - `syllables` is `[fewest, most]` per word.
- `lexicon`: real words, which win over the made-up ones.
  - `{word: "its form"}` is a word anyone with a few words knows.
  - `{word: {"as": "its form", "level": 2}}` is a word only a working speaker knows (3: only the fluent).
  - Words are matched in any case.
- `kin`: tongues whose lexicon this one shares where it has no word of its own (dialects, a tongue that drifted).
- `all_know`: everyone understands it (a common tongue). Its lines read as written.

The root's rules also take `default` (the tongue a line is in when nothing names one) and `split`:

- `"words"` (the default) takes runs of letters as words, for a script that puts spaces between them.
- `"letters"` makes each letter a word of its own, for a script that does not.

## What a body knows

- `tongues`: `{id: level}` or `{id: {level, words: [...]}}`. Levels: 0 none, 1 a few words, 2 working, 3 fluent.
  `words` are words it has learned outside the lexicon.
- `tongue`: the one it speaks when a line names none. `speak_in` changes it.
- A thing on the body (in hand, worn, or one level inside those) with `understands: [ids]` makes those tongues read in
  full: a translator, a charm, an implant.

`give_tongues` keeps both keys secret on the body. What someone knows is theirs. `install_rules` keeps the world's
tongues secret on the root too, so their words are learned by ear, not read off the world.

## How it is heard

- `say(text, delivery={"tongue": "deep"})` says a line in a tongue. With no tongue named, the line is in the speaker's
  own `tongue`, else the world's `default`.
- The engine refuses a tongue the world does not have, since `install_rules` lists the tongue ids as the words this
  delivery field takes.
- The speaker always reads their line as said.
- A hearer reads the line by what they know:
  - fluent: every word;
  - a few words or working: the lexicon words up to their level and the words they learned;
  - nothing: none of it.

  Every other word comes out as the tongue's sound for it. Capitals and punctuation stay where they were.
- Each hearer also gets `in_tongue`:
  - one who knows it at all: `{id, name, level, understood}`, where `understood` is the share of words they caught;
  - one who knows nothing of it: `{known: false, sounds_like}`. They also cannot tell which tongue it was, so
    `delivery.tongue` is gone from their copy.
- Someone too far off for the words hears neither the words nor the tongue.
- `my_tongues` lists what you know, how well, and through what.

## With the voice pack

Use both, either or neither: they work alone and together.

- Install either first. Each keeps the other's delivery words.
- A voice may carry `tongue_accents: {tongue: accent}`. A line in that tongue is heard in that accent: someone who
  speaks deep speech with a burr and trade speech plainly.
- Together, a line carries its voice (how it sounds), its delivery (`emotion`, `manner`, `intensity`, `tongue`) and
  each hearer's reading of it.

## What it does not do yet

- Learning by ear: hearing a word often enough does not yet add it to a body's `words`.
- Signs and written words: only spoken lines (`say`) go through tongues. A sign or a note reads as written.
- A body may say a line in a tongue it does not know. A world that wants to stop that checks it in its own verbs.
- Hearers are found among those in the place (and in what stands in it), the one a line is to, and those in the places
  above it when it carries further. Anyone else the line reaches reads it as one who knows nothing of the tongue.
