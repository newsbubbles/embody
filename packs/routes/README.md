# Routes

Walking from here to a place by name. A body plans the way, then walks it in world time. Each way is crossed by the world's own verb, so the world's rules still hold. The pack names no place and no way.

## For a world's owner

1. Add `"routes"` to the manifest's `requires`.
2. Give your walkers the verbs. Either extend `traveller` (a creature with them), or copy `ACTIONS` from `pack.py` into your own person schema next to your `go`.
3. Optional: `install_rules(s, root, go="go", pace=None, leg_m=20, places_max=300)`.
   - `go` is the verb that crosses one way. Use your own if you have one.
   - `pace` is metres a second for every walker. Without it, a body's `speed_mps` counts, else the root's `walk_mps`, else 1.4.
   - `leg_m` is the length of a way with no drawing, no `length` and no spots to measure between.

To make every step through a way take its time, not just `travel`: rename your own instant crossing verb (say `cross`, marked `"hidden": True`), bind your `go` to `travel`'s script (`{"script": "routes_travel", "targets": "place", "scope": "exits", "fuel": 500000}`), and call `install_rules(s, root, go="cross")`. `go` with a target then walks to that place, crossing by `cross`.

A walk looks best on a world laid out on one map: places with spots, and ways with drawn routes (`layout(paths=...)`). There, a walker's spot is worked out from the clock whenever anyone looks, so the map, nearness and the watch page show it moving along the road. On a world with no map, the walk still takes its time, and the walker appears at each place when it crosses into it.

## For a walker

- `route(to="The Gate")` plans the walk and changes nothing. You get each way with its metres and minutes, the whole walk's minutes, and the world time you would arrive. It only uses ways you know. A hidden way counts only once you know it.
- `travel(to="The Gate")` walks it. `spot="The Arch"` ends the walk at a landmark there. Without it, you end a few metres off the middle of the place, not in its doorway.
- Halfway along each way you cross into the next place by the world's own verb, as if you had stepped through yourself. Those there see you come in. A lock, a hidden way or anything else the world checks can stop you there.
- You get `journey_ended` when you arrive (`why: arrived`) or when a crossing is refused (`why: refused`, with the world's `reason`). Wait for it.
- Anything you do on the way stops you where you are, and so does anything anyone does to you. You get `halted` with your spot. `route` is only a look at the map, so it does not stop you. Call `travel` again to go on from where you stand.
- While you walk, perceive shows you `moving: {toward, to, arrives_in}`. Others see `moving: {toward}`: the next place you head into, never where your walk ends.

## How it works

`travel` plans, checks the first crossing, and lays the whole walk along the clock in `layout.along` (`route`, `t0`, `t1`, `to`, `dest`, `timer`, `journey`). It then queues one deed of the walker's own (`ctx.later`) for the first crossing. Each crossing, `routes_step`, does the world's `go` and queues the next. The last one ends the walk. Nothing runs between those moments.

A halt comes from the engine (`World.halt_on_way`). It fixes the spot, drops `along` and cancels the queued step. Halts happen:
- on any deed of the walker's own, except the walk's own step and verbs marked `moving_ok`;
- on any deed done to the walker;
- on a move somewhere the walk does not lead;
- on a step.

Not in it yet:
- ways of travel other than walking (rides, boats, flight);
- a needs pack's cost of walking a long way;
- followers walking along rather than arriving with the walker at each crossing.
