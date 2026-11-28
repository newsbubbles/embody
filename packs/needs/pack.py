"""A body's needs: the hook points where a world says what deeds and rest cost a body and allow it. Nothing here is a
need. Every hook does nothing until a world fills it: a world that wants hunger, thirst, fatigue or air keeps its own
`packs/needs/` with `EXTENDS = True` and a `scripts/_needs.py` of its own in place of this one, and every pack that
reads these hooks reads the world's.

A pack that lets a world's needs bear on it names this one in its REQUIRES and starts its scripts with `use("needs")`.
d20 (checks, mending, tending, a body that is down), burial (digging) and works (a crew's labour) do. The hooks, and
what each does by default:

- `unfit(ctx, who, work)`: a reason this body cannot do `work` now (a short line, said to it), or None. Default None.
- `charge(ctx, who, work)`: what `work` costs the body, taken now. True when it took something. Default False.
- `after_deed(ctx, who, verb, event)`: a deed is done (the `act` event); its toll on the body. Default nothing.
- `roll_mod(who)`: what the body's needs add to a roll (a negative number for a penalty). Default 0.
- `may_rest(who)`: whether rest may mend this body now. Default True.
- `rested(ctx, who, changes)`: rest mended it: add to `changes` what mending cost; returns extra fields for the
  `mended` event. Default {}.
- `rest_lifts(who)`: whether rest may get this body up off the ground, or only something else may. Default True.
- `wash(ctx, who)`: what someone tending a wound with bare hands washes it with, used up now: its id, or None. Default
  None.
- `lifted(ctx, who, changes)`: a body is got up: add to `changes` what its needs clear with it. Default nothing.
- `down_verbs()`: the verbs a body that is down may still use beyond yield and crawl, each `[verb, what it takes]`.
  Default none.

`work` is a word the calling pack documents ("fight", "dig", "works"); a world's hooks read the ones it cares about
and let the rest pass.
"""

PACK = {"name": "needs", "description": "Hook points for a body's needs: what deeds and rest cost and allow, filled by a world."}
