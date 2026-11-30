"""Tongues: spoken languages, for any world whose speaking beings do not all speak alike. README.md is the guide; this
is the reference.

A tongue is how its words sound (a sound sketch) and, if the world wants, some real words (a lexicon). A body knows
tongues at a level: 0 none, 1 a few words, 2 working, 3 fluent. A line said in a tongue reaches each hearer as they
know it: in full, with the words they know and the rest as the tongue's sounds, or as sounds alone. The sounds are
made from each word and the tongue, the same every time, to every hearer, so a player can pick a tongue up by ear.
The pack names no tongue: the world's tongues are in the root's `tongue_rules`, from install_rules.

    tongue_rules = {
      tongues: {id: {name, heard_as, sounds, lexicon, kin, all_know}},
      default: the tongue a line is in when nobody names one,
      split: "words" (runs of letters; a script that puts spaces between words) or "letters" (one sign at a time),
    }
    sounds  = {onsets: [...], vowels: [...], codas: [...], letters_per_syllable: 3, syllables: [1, 4]}
    lexicon = {word: "its form" | {as: "its form", level: 1..3}}   # level: who knows it (1: a few words)
    kin     = [tongue ids whose lexicon this one shares where its own has no entry]  # dialects, drift
    all_know: true makes a tongue everyone understands (a common tongue): its lines read as written

On a body: `tongues` {id: level} or {id: {level, words: [...]}} (words learned outside the lexicon), and `tongue`, the
one it speaks when a line names none (else the root's default). A thing a body carries or wears (in hand, on it, or one
level inside those) with `understands` [ids] makes those tongues read in full: a translator.

A line names its tongue with `say(text, delivery={"tongue": id})`; the pack declares that delivery field, and
install_rules lists the world's tongue ids as its words, so the engine refuses one that is not there. The pack's
HEARING script `tongues_heard` gives each hearer their reading: `text`, `in_tongue` ({id, name, level, understood}
when they know it at all, else {known: False, sounds_like}) and `delivery` without the tongue for one who cannot tell
it. With the voice pack, a voice's `tongue_accents` {tongue: accent} sets the accent the line is heard in.
"""

PACK = {"name": "tongues", "description": "Spoken languages: each body knows tongues at a level, and a line in a "
                                          "tongue reaches each hearer as they know it, the rest as that tongue's "
                                          "own sounds, the same every time."}

BODY_KEYS = ["tongues", "tongue"]
DELIVERY = {"tongue": "words"}
HEARING = ["tongues_heard"]

LEVELS = ("none", "a few words", "working", "fluent")
SPLITS = ("words", "letters")
SOUND_LISTS = ("onsets", "vowels", "codas")

ACTIONS = {
    "my_tongues": {"script": "tongues_mine", "doc": "The tongues you know, how well, and the one you speak"},
    "speak_in": {"script": "tongues_speak", "doc": "Speak in another tongue you know from now on (a line may name "
                                                   "one too: delivery={\"tongue\": ...})",
                 "params": {"tongue": "the id of a tongue you know"}},
}


def define(s):
    """The speaking schema: a creature with the two verbs. Idempotent."""
    s.define_schema("speaking", extends="creature", doc="A creature that speaks tongues (packs/tongues).",
                    actions=ACTIONS)


def problems(tongues, default=None, split="words"):
    """What is wrong with a world's tongues, as one line, or None."""
    if not isinstance(tongues, dict) or not tongues:
        return "tongues is {id: {name, heard_as, sounds, lexicon, kin, all_know}}"
    for tid, t in tongues.items():
        if not isinstance(t, dict):
            return f"tongue {tid!r} is a dict"
        snd = t.get("sounds") or {}
        if not isinstance(snd, dict):
            return f"tongue {tid!r}: sounds is {{onsets, vowels, codas, letters_per_syllable, syllables}}"
        for k in SOUND_LISTS:
            v = snd.get(k)
            if v is not None and (not isinstance(v, list) or not v or not all(isinstance(x, str) for x in v)):
                return f"tongue {tid!r}: sounds.{k} is a list of strings"
        if not t.get("all_know") and not any(snd.get("vowels") or [""]):
            return f"tongue {tid!r}: sounds.vowels needs a sound that is not empty (a tongue all know needs none)"
        span = snd.get("syllables")
        if span is not None and (not isinstance(span, list) or len(span) != 2 or
                                 not all(isinstance(x, int) and not isinstance(x, bool) and x >= 1 for x in span)):
            return f"tongue {tid!r}: sounds.syllables is [fewest, most], whole numbers from 1"
        lex = t.get("lexicon") or {}
        if not isinstance(lex, dict):
            return f"tongue {tid!r}: lexicon is {{word: form}}"
        for w, e in lex.items():
            form = e.get("as") if isinstance(e, dict) else e
            if not isinstance(form, str) or not form:
                return f"tongue {tid!r}: lexicon {w!r} needs its form"
            if isinstance(e, dict) and e.get("level") not in (None, 1, 2, 3):
                return f"tongue {tid!r}: lexicon {w!r} level is 1, 2 or 3"
        for k in t.get("kin") or []:
            if k not in tongues:
                return f"tongue {tid!r}: kin {k!r} is not a tongue here"
    if default is not None and default not in tongues:
        return f"default {default!r} is not a tongue here"
    if split not in SPLITS:
        return "split is " + " or ".join(SPLITS)
    return None


def install_rules(s, root, tongues, default=None, split="words"):
    """The world's tongues on the root's `tongue_rules` (see the module doc), and their ids as the words the
    delivery field `tongue` takes. Raises ValueError with what is wrong. Idempotent: run it again to change them."""
    bad = problems(tongues, default, split)
    if bad:
        raise ValueError(bad)
    lower = {}
    for tid, t in tongues.items():
        t = dict(t)
        if t.get("lexicon"):
            t["lexicon"] = {str(w).lower(): e for w, e in t["lexicon"].items()}
        lower[str(tid)] = t
    s.patch(root, {"tongue_rules": {"tongues": lower, "default": default, "split": split}}, replace=True)
    s.patch(root, {"delivery_words": {"tongue": sorted(lower)}})
    secret = list(((s.inspect(root).get("state") or {}).get("secret")) or [])
    if "tongue_rules" not in secret:  # a tongue's words are learned by ear, not read off the world
        s.patch(root, {"secret": secret + ["tongue_rules"]}, replace=True)


def give_tongues(s, body, tongues, speaks=None):
    """An author's tongues for one body: {id: level} or {id: {level, words}}, and the one it speaks. Kept secret on
    the body, as what someone knows is. Returns the body's id."""
    root = s.summary()["root"]
    have = ((s.inspect(root).get("state") or {}).get("tongue_rules") or {}).get("tongues") or {}
    if not isinstance(tongues, dict):
        raise ValueError("tongues is {id: level}")
    for tid, v in tongues.items():
        level = v.get("level") if isinstance(v, dict) else v
        if tid not in have:
            raise ValueError(f"no tongue {tid!r} here: " + ", ".join(sorted(have)))
        if level not in (0, 1, 2, 3):
            raise ValueError(f"{tid}: a level is 0 to 3 ({', '.join(LEVELS)})")
    if speaks is not None and speaks not in tongues:
        raise ValueError(f"it speaks {speaks!r} but does not know it")
    e = s.inspect(body)
    secret = list((e.get("state") or {}).get("secret") or [])
    for k in ("tongues", "tongue"):
        if k not in secret:
            secret.append(k)
    changes = {"tongues": dict(tongues), "secret": secret}
    if speaks is not None:
        changes["tongue"] = speaks
    s.patch(e["id"], changes, replace=True)
    return e["id"]
