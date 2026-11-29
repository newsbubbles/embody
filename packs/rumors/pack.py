"""Rumors: word that travels between people. A body holds the rumors it has heard; a body nobody holds passes one on,
on its routine, by a roll, to someone it is with; a mind reads what it has heard and tells it only if it wants to.
README.md is the guide; this is the reference.

A world names it in its manifest (`"requires": ["rumors"]`), calls `install_rules(s, root, ...)` once in populate,
and gives its people the two verbs and the routine: extend `gossip` (a creature with them), or copy `ACTIONS` and
`BEHAVIORS` into its own schema (a body spawned before its schema had the routine needs it scheduled). The
pack names no rumor and no group: what a rumor says, what makes one and who passes it to whom are the world's.

A rumor, as a body holds it in its secret state `rumors` (newest last, at most `keep`):
    {id, says, about, about_name, from, from_name, heard_t, hops, told}
`id` is the same on every copy, so one body never holds a rumor twice. `about` is whom it is about (an id, or None).
`from` is who told it (None: it saw it happen, or the world planted it). `hops` counts the tellings since it began.
`told` lists whom this body has told it. A body that hears a rumor also gets one line in its memory and a
`heard_rumor` event (reach 0) carrying the world's `instruction`, so a mind learns of it whether it asks or not.

Where rumors start:
- `plant(s, body, says, about=None)`: an author puts one on a body (it knows it first-hand).
- `news` in the rules: {event kind: line}. When the world emits one of those kinds, every creature in the place it
  happened (the event's target's place, or the target itself when it is a place) hears a rumor of it, the one it is
  about left out. The line fills `{actor}` and `{target}` with names, and `{<key>}` with that payload key (an id
  becomes the name). Its `about` is the event's target, when that is a creature, else its actor.

How word moves:
- `tell` (a verb): you say a rumor low to someone here, in the world's `line` (default "{says}"), and they hear it.
  A mind's choice, always: nothing makes a mind tell.
- The routine (`rumors_tick`, every `EVERY` world seconds; a world copying `BEHAVIORS` sets its own): a body nobody
  holds that holds a rumor picks one creature in its place it has not told everything it holds, at random, and rolls
  `die` + its own `gossip` (a number; default 0) against `dc`. On a roll that meets it, it tells that one the
  newest rumor they have not had from it, low, as `tell` does. One roll a tick. With `share` set to a state key, only
  two bodies with the same value of it pass word (the same faction, the same crew); `fresh_for` (world seconds) stops
  a vacant body passing on a rumor older than that. A held body never runs it: a mind tells or keeps quiet.

`rumors` (a verb) lists what you have heard, numbered, with who told you, how long ago, how many tellings it came
through, whom it is about, whom you have told, and the world's `instruction`.

The rules sit on the root's `rumor_rules`: {die, dc, share, fresh_for, keep, line, instruction, told_note, saw_note,
news}. `told_note` ("{from} told you: {says}") and `saw_note` ("You saw it yourself: {says}") are the memory lines, in
the world's words; None writes none.
"""

PACK = {"name": "rumors", "description": "Word that travels: bodies hold the rumors they heard, vacant ones pass them on "
                                         "by a roll when paths cross, minds read them and choose to tell."}

FUEL = 200_000  # a verb's or the news rule's budget: a crowded square, a few rumors each
EVERY = 300     # world seconds between a vacant body's chances to pass word on

INSTRUCTION = ("These are things you have heard, not things you know: weigh who told you and how many mouths it passed "
               "through. Pass one on with tell(rumor, to) only if you believe it and want this person to know.")

TOLD_NOTE = "{from} told you: {says}"
SAW_NOTE = "You saw it yourself: {says}"

ACTIONS = {
    "rumors": {"script": "rumors_list", "fuel": FUEL, "doc": "What you have heard: each rumor, who told you, how long "
                                                            "ago, how many tellings it passed through"},
    "tell": {"script": "rumors_tell", "fuel": FUEL, "targets": "creature", "scope": "here", "duration": 5,
             "doc": "Say a rumor you have heard low to someone here; they hear it from you. Only if you want them to know",
             "params": {"rumor": "its number in your rumors list, or its id"}},
}

BEHAVIORS = [{"script": "rumors_tick", "every": EVERY}]


def define(s):
    """The gossip schema: a creature with the two verbs and its `gossip`. Idempotent."""
    s.define_schema("gossip", extends="creature", doc="A creature that hears and passes on rumors (packs/rumors).",
                    state={"gossip": 0}, actions=ACTIONS, behaviors=BEHAVIORS)


def install_rules(s, root, news=None, die="1d20", dc=15, share=None, fresh_for=None, keep=20, line="{says}",
                  instruction=INSTRUCTION, told_note=TOLD_NOTE, saw_note=SAW_NOTE, fuel=FUEL):
    """The rule on the root and its settings (see the module doc). Idempotent: run it again to change them."""
    rules = {"die": str(die), "dc": int(dc), "share": share, "fresh_for": fresh_for, "keep": int(keep),
             "line": str(line), "instruction": str(instruction), "told_note": told_note, "saw_note": saw_note,
             "news": dict(news or {}), "seq": 0}
    old = (s.inspect(root).get("state") or {}).get("rumor_rules") or {}
    rules["seq"] = int(old.get("seq") or 0)  # ids already handed out stay handed out
    s.patch(root, {"rumor_rules": rules})
    if rules["news"]:
        s.set_rule(root, "rumors_rule", kinds=sorted(rules["news"]), fuel=fuel)
    else:
        s.clear_rule(root, "rumors_rule")  # a rule with no kinds would hear everything


def plant(s, body, says, about=None):
    """An author's rumor on one body, first-hand. Returns its id. Needs install_rules first."""
    root = s.summary()["root"]
    rules = dict((s.inspect(root).get("state") or {}).get("rumor_rules") or {})
    if not rules:
        raise ValueError("install_rules(s, root) first: the rumor rules live on the root")
    rules["seq"] = int(rules.get("seq") or 0) + 1
    s.patch(root, {"rumor_rules": rules})
    rid = "rumor-" + str(rules["seq"])
    e = s.inspect(body)
    who = s.inspect(about) if about else None
    st = e.get("state") or {}
    held = list(st.get("rumors") or [])
    held.append({"id": rid, "says": str(says), "about": who["id"] if who else None,
                 "about_name": who["name"] if who else None, "from": None, "from_name": None,
                 "heard_t": s.summary().get("t", 0), "hops": 0, "told": []})
    secret = list(st.get("secret") or [])
    if "rumors" not in secret:
        secret.append("rumors")
    s.patch(e["id"], {"rumors": held[-int(rules.get("keep") or 20):], "secret": secret})
    return rid
