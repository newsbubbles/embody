# What the tongue verbs and the hearing script share (packs/tongues/pack.py is the reference). It names no tongue:
# the world's tongues, how they sound and their words are in the root's `tongue_rules`, and what a body knows in its
# own `tongues`.

LEVEL_NAMES = ["none", "a few words", "working", "fluent"]

def rules(ctx):
    r = ctx.root().state.tongue_rules
    return r if isinstance(r, dict) else {}

def tongue_table(r):
    t = r.get("tongues")
    return t if isinstance(t, dict) else {}

def level_of(x):
    if isinstance(x, bool):
        return 0
    if isinstance(x, int) or isinstance(x, float):
        return max(0, min(3, int(x)))
    return 0

def knows(who):
    # {tongue: [level, [words]]} from a body's `tongues`, in either shape
    raw = who.state.tongues
    out = {}
    if not isinstance(raw, dict):
        return out
    for k in raw:
        v = raw[k]
        if isinstance(v, dict):
            out[k] = [level_of(v.get("level")), [str(w).lower() for w in (v.get("words") or [])]]
        else:
            out[k] = [level_of(v), []]
    return out

def understood_by_kit(who):
    # tongues a thing on the body makes plain: in hand, worn, or one level inside those
    out = []
    for c in who.children():
        if c.is_a("creature"):
            continue
        for t in (c.state.understands or []):
            out.append(t)
        for d in c.children():
            if not d.is_a("creature"):
                for t in (d.state.understands or []):
                    out.append(t)
    return out

def level_in(who, tid):
    if tid in understood_by_kit(who):
        return [3, []]
    k = knows(who).get(tid)
    return k if k else [0, []]

def entry(table, tid, w, depth):
    # the lexicon's entry for a word: the tongue's own, else its kin's; [form, level] or None
    t = table.get(tid) or {}
    e = (t.get("lexicon") or {}).get(w)
    if e is not None:
        if isinstance(e, dict):
            return [str(e.get("as")), level_of(e.get("level")) or 1]
        return [str(e), 1]
    if depth < 3:
        for k in (t.get("kin") or []):
            got = entry(table, k, w, depth + 1)
            if got is not None:
                return got
    return None

def num(x, d):
    if isinstance(x, bool):
        return d
    if isinstance(x, int) or isinstance(x, float):
        return x
    return d

def made(sounds, tid, w):
    # a word's sound in a tongue: syllables drawn from its sketch by a hash of the tongue and the word
    onsets = sounds.get("onsets") or [""]
    vowels = sounds.get("vowels") or ["a"]
    codas = sounds.get("codas") or [""]
    per = max(1, int(num(sounds.get("letters_per_syllable"), 3)))
    span = sounds.get("syllables") or [1, 4]
    lo = max(1, int(span[0]))
    hi = max(lo, int(span[1]))
    h = sha256(str(tid) + ":" + w)
    n = (len(w) + per - 1) // per + int(h[0:2], 16) % 3 - 1
    n = max(lo, min(hi, n))
    out = ""
    for i in range(n):
        while 8 + i * 6 > len(h):
            h = h + sha256(h)
        a = int(h[2 + i * 6:4 + i * 6], 16)
        b = int(h[4 + i * 6:6 + i * 6], 16)
        c = int(h[6 + i * 6:8 + i * 6], 16)
        out = out + onsets[a % len(onsets)] + vowels[b % len(vowels)] + codas[c % len(codas)]
    return out

def cased(word, form):
    # the form in the word's case: Capital, CAPITALS or as it is
    if not form or word[0:1] == word[0:1].lower():
        return form
    if len(word) > 1 and word == word.upper():
        return form.upper()
    return form[0:1].upper() + form[1:]

def tokens(text, by_letter):
    # [[is a word, piece], ...]: runs of letters (an apostrophe between two letters stays in the word) and what lies
    # between them, as written; by_letter makes each letter a word of its own
    out = []
    cur = ""
    word = False
    n = len(text)
    for i in range(n):
        ch = text[i]
        if by_letter and ch.isalpha():
            if cur:
                out.append([word, cur])
            out.append([True, ch])
            cur = ""
            word = False
            continue
        inword = ch.isalpha() or (ch == "'" and word and i + 1 < n and text[i + 1].isalpha())
        if inword != word and cur:
            out.append([word, cur])
            cur = ""
        word = inword
        cur = cur + ch
    if cur:
        out.append([word, cur])
    return out

def reading(toks, forms, need, level, words):
    # the line as one who knows the tongue at `level` (and these learned words) hears it: [text, share understood]
    out = ""
    total = 0
    got = 0
    for tk in toks:
        if not tk[0]:
            out = out + tk[1]
            continue
        w = tk[1].lower()
        total += 1
        if level >= 3 or need[w] <= level or w in words:
            got += 1
            out = out + tk[1]
        else:
            out = out + cased(tk[1], forms[w])
    return [out, (got / total) if total else 1.0]

def line_tongue(r, table, line, who):
    d = line.get("delivery") or {}
    t = d.get("tongue") or who.state.tongue or r.get("default")
    return t if t in table else None

def hearers(ctx, line, speaker):
    # the bodies who may hear the line and need their own reading: the one it is to, those in the place (and in what
    # stands in it), and, for a line carried further (reach past 1), those standing in the places above it, as far
    # as it carries. Anyone else reads it as one who knows nothing.
    out = {}
    if line.get("to"):
        t = ctx.get(line.get("to"))
        if t is not None:
            out[t.id] = t
    place = ctx.get(line.get("place")) if line.get("place") else None
    if place is None:
        return out
    for c in place.children():
        if c.is_a("creature"):
            out[c.id] = c
        else:
            for d in c.children("creature"):
                out[d.id] = d
    up = place.parent
    more = (line.get("reach") or 0) - 1
    while up is not None and more > 0:
        for c in up.children("creature"):
            out[c.id] = c
        up = up.parent
        more -= 1
    out.pop(speaker.id, None)
    return out
