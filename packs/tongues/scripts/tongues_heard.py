use("tongues")
# The pack's HEARING script: what each hearer reads of a line said in a tongue. The speaker reads it as said, and one
# the engine does not list here reads it as one who knows nothing of the tongue.

def heard(ctx, line):
    r = rules(ctx)
    table = tongue_table(r)
    if not table:
        return None
    me = ctx.actor
    tid = line_tongue(r, table, line, me)
    if tid is None:
        return None
    t = table[tid]
    if t.get("all_know"):
        return None
    text = line.get("text") or ""
    toks = tokens(text, r.get("split") == "letters")
    forms = {}
    need = {}
    sounds = t.get("sounds") or {}
    for tk in toks:
        if tk[0]:
            w = tk[1].lower()
            if w not in forms:
                e = entry(table, tid, w, 0)
                forms[w] = e[0] if e else made(sounds, tid, w)
                need[w] = e[1] if e else 3
    delivery = dict(line.get("delivery") or {})
    delivery.pop("tongue", None)
    plain = {"id": tid, "name": t.get("name") or tid}
    out = {"default": {"text": reading(toks, forms, need, 0, [])[0],
                       "delivery": delivery if delivery else None,
                       "in_tongue": {"known": False, "sounds_like": t.get("heard_as") or "a tongue you do not know"}},
           "by": {}}
    # with the voice pack: a voice may carry an accent for each tongue it speaks
    sp = line.get("speaker") or {}
    voice = sp.get("voice") if isinstance(sp, dict) else None
    if isinstance(voice, dict) and isinstance(voice.get("tongue_accents"), dict) and voice["tongue_accents"].get(tid):
        v = dict(voice)
        v["accent"] = voice["tongue_accents"][tid]
        s2 = dict(sp)
        s2["voice"] = v
        out["default"]["speaker"] = s2
    hs = hearers(ctx, line, me)
    for hid in hs:
        lw = level_in(hs[hid], tid)
        if lw[0] <= 0 and not lw[1]:
            continue
        got = reading(toks, forms, need, lw[0], lw[1])
        out["by"][hid] = {"text": got[0], "delivery": line.get("delivery"),
                          "in_tongue": {"id": tid, "name": plain["name"], "level": lw[0],
                                        "understood": round(got[1], 2)}}
    return out
