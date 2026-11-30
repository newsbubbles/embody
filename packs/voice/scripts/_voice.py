# What the voice verbs share (packs/voice/pack.py is the reference). It names no accent and no voice: those are the
# world's, in the root's `voice_rules`.

NUMBERS = ["pitch", "rhythm", "musicality", "accent_thickness"]
WORDS = ["accent", "timbre", "line"]
WORD_MAX = 300

def rules(ctx):
    return ctx.root().state.voice_rules or {}

def problems(ctx, voice):
    # the same checks as pack.problems, one line or None
    if not isinstance(voice, dict) or not voice:
        return "a voice is {pitch, rhythm, musicality, accent_thickness, accent, timbre, line}"
    for k in NUMBERS:
        v = voice.get(k)
        if v is not None and (isinstance(v, bool) or not (isinstance(v, int) or isinstance(v, float)) or v < 0 or v > 1):
            return k + " is a number from 0 to 1"
    for k in WORDS:
        v = voice.get(k)
        if v is not None and (not isinstance(v, str) or len(v) > WORD_MAX):
            return k + " is words, at most " + str(WORD_MAX) + " characters"
    accents = rules(ctx).get("accents") or {}
    if voice.get("accent") and accents and voice.get("accent") not in accents:
        return "no accent " + str(voice.get("accent")) + " here: " + ", ".join(sorted(accents))
    return None
