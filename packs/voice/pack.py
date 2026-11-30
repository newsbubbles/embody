"""Voice: how a creature sounds, as numbers and a line a voice model reads. Any creature: a person, a goat, a machine.
README.md is the guide; this is the reference.

A world names it in its manifest (`"requires": ["voice"]`), calls `install_rules(s, root, ...)` once in populate,
and gives its people the two verbs: extend `voiced` (a creature with them), or copy `ACTIONS` into its own schema.

A voice, as a body holds it in its secret state `voice` (written by the world's rules and authors, never by a hand):
    {pitch, rhythm, musicality, accent_thickness, accent, timbre, line}
pitch, rhythm (pace), musicality and accent_thickness run 0 to 1 (rhythm 0 slow to 1 fast, musicality 0 flat to 1
sung). `accent` names one of the world's accents; `timbre` is free words ("smoke-rough", "glassy"); `line` is the
sentence a mind and a voice model lean on most ("A low, plain voice, even-paced"). A world may add keys of its own.

What it changes: the pack declares `voice` a SPEECH_KEY, so every line and sign the body makes carries its voice under
`payload.speaker.voice`, and whoever hears the line hears how it sounded, words or not. It declares the DELIVERY
fields `emotion`, `manner` (words) and `intensity` (0 to 1), so `say(text, delivery={...})` is legal; the root's
`delivery_words` (from install_rules) lists the words a field takes, or it takes any short word.

The rules sit on the root's `voice_rules`: {accents: {name: {phrase, ...}}, choose: bool}. With accents set, a voice
names one of them or none. `choose` lets a body's own hand set its voice once it has none (`choose_voice`); a guest's
agent at its first session, say. The world's own way of making a voice from a description is the world's, not this
pack's: it hands the result to `give_voice`.
"""

PACK = {"name": "voice", "description": "How a creature sounds: numbers and a line for a voice model, carried on its "
                                        "own speech, with a declared way to say how a line is delivered."}

BODY_KEYS = ["voice"]
SPEECH_KEYS = ["voice"]
DELIVERY = {"emotion": "words", "manner": "words", "intensity": "number"}

NUMBERS = ("pitch", "rhythm", "musicality", "accent_thickness")
WORDS = ("accent", "timbre", "line")
WORD_MAX = 300  # a timbre or a line: one sentence

ACTIONS = {
    "my_voice": {"script": "voice_mine", "doc": "How you sound: your voice as a voice model reads it, and your accent"},
    "choose_voice": {"script": "voice_choose", "doc": "Set how you sound, if you have no voice yet and this world lets "
                                                      "you choose",
                     "params": {"voice": "{pitch, rhythm, musicality, accent_thickness (0 to 1), accent, timbre, line}"}},
}


def define(s):
    """The voiced schema: a creature with the two verbs. Idempotent."""
    s.define_schema("voiced", extends="creature", doc="A creature with a voice (packs/voice).", actions=ACTIONS)


def install_rules(s, root, accents=None, choose=True, delivery_words=None):
    """The rules on the root (see the module doc). `accents` {name: {phrase, ...}} (a list of names works too);
    `delivery_words` {field: [words]} for emotion and manner. Idempotent: run it again to change them."""
    if isinstance(accents, (list, tuple)):
        accents = {str(a): {} for a in accents}
    rules = {"accents": {str(k): dict(v or {}) for k, v in (accents or {}).items() if not str(k).startswith("_")},
             "choose": bool(choose)}
    changes = {"voice_rules": rules}
    if delivery_words:  # merged with the words other packs list (the tongues pack's `tongue`), never in their place
        changes["delivery_words"] = {str(k): [str(w) for w in v] for k, v in delivery_words.items()}
    s.patch(root, changes)


def problems(voice, rules):
    """What is wrong with a voice under these rules, as one line, or None."""
    if not isinstance(voice, dict) or not voice:
        return "a voice is {pitch, rhythm, musicality, accent_thickness, accent, timbre, line}"
    for k in NUMBERS:
        v = voice.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1):
            return k + " is a number from 0 to 1"
    for k in WORDS:
        v = voice.get(k)
        if v is not None and (not isinstance(v, str) or len(v) > WORD_MAX):
            return k + " is words, at most " + str(WORD_MAX) + " characters"
    accents = (rules or {}).get("accents") or {}
    if voice.get("accent") and accents and voice["accent"] not in accents:
        return "no accent " + repr(voice["accent"]) + " here: " + ", ".join(sorted(accents))
    return None


def give_voice(s, body, voice):
    """An author's voice for one body, checked against the world's rules. Returns the body's id."""
    root = s.summary()["root"]
    rules = (s.inspect(root).get("state") or {}).get("voice_rules") or {}
    bad = problems(voice, rules)
    if bad:
        raise ValueError(bad)
    e = s.inspect(body)
    secret = list((e.get("state") or {}).get("secret") or [])
    if "voice" not in secret:
        secret.append("voice")
    s.patch(e["id"], {"voice": dict(voice), "secret": secret})
    return e["id"]
