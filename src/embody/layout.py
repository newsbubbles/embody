"""Layout: where things are, in one frame for the whole world (DESIGN.md, section 8, "Layout").

The tree says how the story moves; a layout says where an entity is. Pure geometry here, no world access: checking
a frame and a layout, the outline of an extent, containment, distance and bearing, and a text sketch for agents.
Extents are 2.5D: a footprint on the ground (a circle, a turned box or a polygon) and an optional floor and ceiling.
"""

from __future__ import annotations

import math
from typing import Any

from .world import Rejected

FRAME_KEYS = {"units", "up", "north", "bounds", "geo", "note", "aligned_with"}
LAYOUT_KEYS = {"at", "heading", "orient", "radius", "size", "footprint", "floor", "ceiling", "mesh", "note", "landmarks",
               "solid", "terrain", "roam", "motion", "hold"}
ROAM_KEYS = {"r", "every", "pace", "t0"}
MOTION_KEYS = {"t0", "at", "vel", "acc", "orient", "spin", "until", "route"}
HOLD_KEYS = {"at", "orient", "on"}
TERRAIN_KEYS = {"origin", "cell_m", "cols", "rows", "z", "version", "source"}
TERRAIN_MAX_CELLS = 16384  # 64 x 256: a ridge at 20 m cells, a valley at 50
COMPASS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
DEFAULT_FRAME = {"units": "m", "up": "z", "north": "y"}


def _num(x: Any, what: str) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(float(x)):
        raise Rejected(f"{what} must be a number, got {x!r}")
    return float(x)


def _vec(x: Any, what: str, lo: int, hi: int) -> list[float]:
    if not isinstance(x, (list, tuple)) or not lo <= len(x) <= hi:
        raise Rejected(f"{what} is a list of {lo} to {hi} numbers, got {x!r}")
    return [_num(v, what) for v in x]


def check_frame(frame: dict[str, Any]) -> dict[str, Any]:
    """The root's frame, checked: units, which axis is up and which is north, optional bounds and a geo anchor."""
    if not isinstance(frame, dict):
        raise Rejected("frame is a dict", hint='{"units": "m", "up": "z", "north": "y"}')
    bad = set(frame) - FRAME_KEYS
    if bad:
        raise Rejected(f"frame does not know {sorted(bad)}", hint=f"frame keys: {sorted(FRAME_KEYS)}")
    out = {**DEFAULT_FRAME, **frame}
    if out["up"] != "z" or out["north"] != "y":
        raise Rejected("this engine's frame is z up and y north", hint='leave "up" and "north" out, or say "z" and "y"')
    if "bounds" in out and out["bounds"] is not None:
        b = out["bounds"]
        if not isinstance(b, (list, tuple)) or len(b) != 2:
            raise Rejected("bounds is [min corner, max corner]", hint="[[-10000, -10000], [10000, 10000]]")
        out["bounds"] = [_vec(b[0], "bounds", 2, 3), _vec(b[1], "bounds", 2, 3)]
    if "geo" in out and out["geo"] is not None:
        g = out["geo"]
        if not isinstance(g, dict) or set(g) - {"lat", "lon"} or not {"lat", "lon"} <= set(g):
            raise Rejected("geo is {lat, lon}: where x = y = 0 lies on a real map")
        out["geo"] = {"lat": _num(g["lat"], "geo.lat"), "lon": _num(g["lon"], "geo.lon")}
    if out.get("aligned_with") is not None and not isinstance(out["aligned_with"], str):
        raise Rejected("aligned_with names one other frame with the same origin and units (its place's id or name)")
    return out


def check_layout(lay: dict[str, Any]) -> dict[str, Any]:
    """One entity's layout, checked. Every key is optional but a layout with no `at` places nothing."""
    if not isinstance(lay, dict):
        raise Rejected("a layout is a dict", hint='{"at": [x, y, z], "radius": 40}')
    bad = set(lay) - LAYOUT_KEYS
    if bad:
        raise Rejected(f"a layout does not know {sorted(bad)}", hint=f"layout keys: {sorted(LAYOUT_KEYS)}")
    out: dict[str, Any] = {}
    if lay.get("at") is not None:
        at = _vec(lay["at"], "at", 2, 3)
        out["at"] = at if len(at) == 3 else at + [0.0]
    if lay.get("heading") is not None:
        out["heading"] = _num(lay["heading"], "heading") % 360.0
    if lay.get("orient") is not None:
        out["orient"] = check_quat(lay["orient"], "orient")
        out["heading"] = heading_of_quat(out["orient"])  # heading is the orientation's yaw, always
    shapes = [k for k in ("radius", "size", "footprint") if lay.get(k) is not None]
    if len(shapes) > 1:
        raise Rejected(f"one extent per layout, got {shapes}", hint="radius (a circle), size (a box) or footprint (a polygon)")
    if lay.get("radius") is not None:
        r = _num(lay["radius"], "radius")
        if r <= 0:
            raise Rejected("radius must be above zero")
        out["radius"] = r
    if lay.get("size") is not None:
        sz = _vec(lay["size"], "size", 2, 3)
        if any(v <= 0 for v in sz):
            raise Rejected("every side of size must be above zero")
        out["size"] = sz
    if lay.get("footprint") is not None:
        fp = lay["footprint"]
        if not isinstance(fp, (list, tuple)) or len(fp) < 3:
            raise Rejected("a footprint is at least three [x, y] points, in the world frame")
        out["footprint"] = [_vec(p, "footprint point", 2, 2) for p in fp]
        if abs(polygon_area(out["footprint"])) < 1e-9:
            raise Rejected("that footprint has no area", hint="three or more points that are not on one line")
    for k in ("floor", "ceiling"):
        if lay.get(k) is not None:
            out[k] = _num(lay[k], k)
    if "floor" in out and "ceiling" in out and out["ceiling"] <= out["floor"]:
        raise Rejected("ceiling must be above floor")
    if lay.get("solid") is not None:
        if not isinstance(lay["solid"], bool):
            raise Rejected("solid is true or false: false lets others stand in this thing's extent (a rug, a shadow)")
        out["solid"] = lay["solid"]
    if lay.get("landmarks") is not None:
        out["landmarks"] = check_landmarks(lay["landmarks"])
    if lay.get("roam") is not None:
        rm = lay["roam"]
        if not isinstance(rm, dict) or set(rm) - ROAM_KEYS:
            raise Rejected("roam is {r: metres, every: seconds, pace: m/s, t0: world time}",
                           hint='{"r": 2, "every": 60, "pace": 0.9}: a walk to a point within r of its spot each minute')
        out["roam"] = {k: _num(v, f"roam {k}") for k, v in rm.items()}
        if out["roam"].get("r", 2) < 0 or out["roam"].get("every", 60) <= 0 or out["roam"].get("pace", 0.9) < 0:
            raise Rejected("roam's r and pace are at least zero, and every is above zero")
    if lay.get("motion") is not None:
        out["motion"] = check_motion(lay["motion"])
    if lay.get("hold") is not None:
        out["hold"] = check_hold(lay["hold"])
    for k in ("mesh", "note"):
        if lay.get(k) is not None:
            if not isinstance(lay[k], str):
                raise Rejected(f"{k} is text")
            out[k] = lay[k]
    if out.get("footprint") and "at" not in out:
        c = centroid(out["footprint"])
        out["at"] = [c[0], c[1], out.get("floor", 0.0)]
    if lay.get("terrain") is not None:
        out["terrain"] = check_terrain(lay["terrain"], out)
    return out


def check_quat(q: Any, what: str) -> list[float]:
    """A rotation as a unit quaternion [x, y, z, w] in the world frame (z up, y north), normalised."""
    v = _vec(q, what, 4, 4)
    n = math.sqrt(sum(c * c for c in v))
    if n < 1e-9:
        raise Rejected(f"{what} is a quaternion [x, y, z, w] of non-zero length",
                       hint="[0, 0, 0, 1] stands upright, facing north")
    return canon([c / n for c in v])


def canon(q: list[float]) -> list[float]:
    """One spelling per rotation: q and -q turn a thing the same way, so the one with w at or above zero is kept."""
    return [-c for c in q] if q[3] < 0 or (q[3] == 0 and next((c for c in q[:3] if c), 0) < 0) else list(q)


def check_motion(m: Any) -> dict[str, Any]:
    """A motion segment: {t0, at, vel, acc?, orient?, spin?, until?} (from `at` at world time t0, at velocity `vel`
    m/s, speeding up by `acc` m/s2, turning at `spin` rad/s about a world axis from `orient`, until world time `until`),
    or the route form {t0, until, route: [[x, y, z], ...]} (along the route at an even pace, arriving at `until`)."""
    if not isinstance(m, dict) or set(m) - MOTION_KEYS:
        raise Rejected(f"motion is {{t0, at, vel, acc?, orient?, spin?, until?}} or {{t0, until, route}}, got {m!r}",
                       hint='{"vel": [0, 2, 0], "until": 3}: from where it is now, 2 m/s north, for 3 seconds')
    out: dict[str, Any] = {"t0": _num(m.get("t0"), "motion t0")}
    if m.get("until") is not None:
        out["until"] = _num(m["until"], "motion until")
        if out["until"] < out["t0"]:
            raise Rejected("motion until comes after its t0")
    if m.get("route") is not None:
        if any(m.get(k) is not None for k in ("at", "vel", "acc", "spin")) or "until" not in out:
            raise Rejected("a route motion is {t0, until, route}: it arrives at the route's end at until")
        route = [_vec(p, "route point", 2, 3) for p in m["route"]] if isinstance(m["route"], (list, tuple)) else []
        if len(route) < 2:
            raise Rejected("a motion route is two or more points")
        out["route"] = [p if len(p) == 3 else p + [0.0] for p in route]
    else:
        at = _vec(m.get("at"), "motion at", 2, 3)
        out["at"] = at if len(at) == 3 else at + [0.0]
        out["vel"] = _vec(m["vel"], "motion vel", 3, 3) if m.get("vel") is not None else [0.0, 0.0, 0.0]
        for k in ("acc", "spin"):
            if m.get(k) is not None:
                out[k] = _vec(m[k], f"motion {k}", 3, 3)
    if m.get("orient") is not None:
        out["orient"] = check_quat(m["orient"], "motion orient")
    return out


def check_hold(h: Any) -> dict[str, Any]:
    """A held thing's pose in its holder's own frame: {at: [x, y, z] from the holder's spot, turned with it; orient: a
    quaternion relative to the holder's; on: the holder it was set on (the engine fills it in)}."""
    if not isinstance(h, dict) or set(h) - HOLD_KEYS:
        raise Rejected(f"hold is {{at: [x, y, z], orient?: [x, y, z, w]}} in the holder's frame, got {h!r}",
                       hint='{"at": [0.3, 0.4, 1.1]}: right of, ahead of and above the spot of whoever holds it')
    out: dict[str, Any] = {}
    if h.get("at") is not None:
        at = _vec(h["at"], "hold at", 2, 3)
        out["at"] = at if len(at) == 3 else at + [0.0]
    if h.get("orient") is not None:
        out["orient"] = check_quat(h["orient"], "hold orient")
    if h.get("on") is not None:
        if not isinstance(h["on"], str):
            raise Rejected("hold on is the holder's id")
        out["on"] = h["on"]
    return out


# ---- rotation: quaternions [x, y, z, w]; heading turns clockwise from north, so it is a turn of -heading about z ----

IDENTITY = [0.0, 0.0, 0.0, 1.0]


def quat_mul(a: list[float], b: list[float]) -> list[float]:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return [aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz]


def quat_conj(q: list[float]) -> list[float]:
    return [-q[0], -q[1], -q[2], q[3]]


def rotate(q: list[float], v: list[float]) -> list[float]:
    """Vector v turned by q."""
    return quat_mul(quat_mul(q, [v[0], v[1], v[2], 0.0]), quat_conj(q))[:3]


def yaw_quat(heading: float) -> list[float]:
    a = -math.radians(float(heading)) / 2.0
    return [0.0, 0.0, math.sin(a), math.cos(a)]


def heading_of_quat(q: list[float]) -> float:
    """The compass heading a rotation faces: where its forward (local +y) points on the ground. Facing straight up or
    down, the way its top (local +z) leans says it instead."""
    f = rotate(q, [0.0, 1.0, 0.0])
    if math.hypot(f[0], f[1]) < 1e-6:
        u = rotate(q, [0.0, 0.0, 1.0])
        f = [-u[0], -u[1]] if f[2] > 0 else u[:2]
    return round(math.degrees(math.atan2(f[0], f[1])) % 360.0, 6) % 360.0


def with_yaw(q: list[float], heading: float) -> list[float]:
    """q turned to face `heading`, keeping its tilt."""
    tilt = quat_mul(quat_conj(yaw_quat(heading_of_quat(q))), q)
    return quat_mul(yaw_quat(heading), tilt)


def spin_quat(spin: list[float], dt: float) -> list[float]:
    """The turn made in dt seconds at angular velocity `spin` (rad/s about a world axis)."""
    w = math.sqrt(sum(c * c for c in spin))
    if w < 1e-12 or dt <= 0:
        return list(IDENTITY)
    s = math.sin(w * dt / 2.0) / w
    return [spin[0] * s, spin[1] * s, spin[2] * s, math.cos(w * dt / 2.0)]


def route_point(pts: list[list[float]], f: float) -> list[float]:
    """The point a share f (0 to 1) of the way along a route, measured on the ground (in 3D when the route runs straight
    up or down)."""
    segs = [math.dist(a[:2], b[:2]) for a, b in zip(pts, pts[1:])]
    if sum(segs) <= 0:
        segs = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
    goal, run = f * sum(segs), 0.0
    for (a, b), d in zip(zip(pts, pts[1:]), segs):
        if d > 0 and run + d >= goal:
            k = (goal - run) / d
            return [a[i] + (b[i] - a[i]) * k for i in range(3)]
        run += d
    return list(pts[-1])


def motion_pose(m: dict[str, Any], t: float,
                base: list[float] | None = None) -> tuple[list[float], list[float] | None]:
    """Where a motion segment has its thing at world time t, and its orientation (`base` when the segment says nothing
    of turning). Before t0 it is at its start; after until it rests where until left it."""
    t0 = float(m["t0"])
    dt = max(0.0, float(t) - t0)
    if m.get("until") is not None:
        dt = min(dt, float(m["until"]) - t0)
    if m.get("route"):
        span = float(m["until"]) - t0
        at = route_point(m["route"], 1.0 if span <= 0 else dt / span)
    else:
        a = m.get("acc") or [0.0, 0.0, 0.0]
        at = [m["at"][i] + m["vel"][i] * dt + 0.5 * a[i] * dt * dt for i in range(3)]
    q = m.get("orient") or base
    if m.get("spin"):
        q = quat_mul(spin_quat(m["spin"], dt), q or IDENTITY)
    return at, q


GRAINS = {"coarse": 0.1, "middle": 0.01, "fine": 0.001}  # a share of the thing's own size


def step_for(extent: float | None, share: float = GRAINS["fine"]) -> float | None:
    """How finely a thing's spot is told: a share of its own size (fine is a thousandth: a 1 km field to the metre, a
    crate to the millimetre), down to the power of ten at or below it. No floor and no ceiling in any unit: the
    thing's size alone sets it. None (exact) when there is no size to go by."""
    if not extent or extent <= 0:
        return None
    return 10.0 ** math.floor(math.log10(extent * share) + 1e-9)


def extent_of(lay: dict[str, Any]) -> float | None:
    """A layout's largest span on any side, or None when it has no extent."""
    if lay.get("radius"):
        return 2.0 * lay["radius"]
    if lay.get("size"):
        return max(lay["size"])
    if lay.get("footprint"):
        xs, ys = [p[0] for p in lay["footprint"]], [p[1] for p in lay["footprint"]]
        return max(max(xs) - min(xs), max(ys) - min(ys))
    return None


def snap(x: float, step: float | None) -> float:
    """x to the nearest step (0 or None: exact)."""
    if not step:
        return float(x)
    places = max(0, math.ceil(-math.log10(step) - 1e-9))
    return round(round(float(x) / step) * step, places)


def check_terrain(t: Any, lay: dict[str, Any]) -> dict[str, Any]:
    """A place's ground as a height grid in the frame its own spot is in: {origin: its south-west corner [x, y],
    cell_m, cols, rows, z: rows*cols absolute heights row by row from the south, west to east, version, source}. It
    must lie within the place's extent's bounding box, give or take a cell."""
    if not isinstance(t, dict):
        raise Rejected("terrain is a dict", hint='{"origin": [x, y], "cell_m": 20, "cols": 62, "rows": 124, '
                                                 '"z": [...rows*cols heights...], "version": 1, "source": "..."}')
    bad = set(t) - TERRAIN_KEYS
    if bad:
        raise Rejected(f"terrain does not know {sorted(bad)}", hint=f"terrain keys: {sorted(TERRAIN_KEYS)}")
    origin = _vec(t.get("origin"), "terrain.origin", 2, 2)
    cell = _num(t.get("cell_m"), "terrain.cell_m")
    if cell <= 0:
        raise Rejected("terrain.cell_m must be above zero")
    cols, rows = t.get("cols"), t.get("rows")
    if not all(isinstance(n, int) and not isinstance(n, bool) and n >= 2 for n in (cols, rows)):
        raise Rejected("terrain.cols and terrain.rows are whole numbers, 2 or more")
    if cols * rows > TERRAIN_MAX_CELLS:
        raise Rejected(f"terrain is at most {TERRAIN_MAX_CELLS} heights; {cols} x {rows} is {cols * rows}",
                       hint="use a coarser cell_m")
    z = t.get("z")
    if not isinstance(z, (list, tuple)) or len(z) != cols * rows:
        raise Rejected(f"terrain.z is {cols * rows} heights (rows x cols, row by row from the south), "
                       f"got {len(z) if isinstance(z, (list, tuple)) else z!r}")
    zs = [_num(v, "terrain.z") for v in z]
    out: dict[str, Any] = {"origin": origin, "cell_m": cell, "cols": cols, "rows": rows, "z": zs}
    if t.get("version") is not None:
        if not isinstance(t["version"], int) or isinstance(t["version"], bool):
            raise Rejected("terrain.version is a whole number")
        out["version"] = t["version"]
    if t.get("source") is not None:
        if not isinstance(t["source"], str) or len(t["source"]) > 200:
            raise Rejected("terrain.source is text, at most 200 characters")
        out["source"] = t["source"]
    poly = outline(lay)
    if poly is not None:
        lo = [min(p[0] for p in poly) - cell, min(p[1] for p in poly) - cell]
        hi = [max(p[0] for p in poly) + cell, max(p[1] for p in poly) + cell]
        far_x, far_y = origin[0] + (cols - 1) * cell, origin[1] + (rows - 1) * cell
        if origin[0] < lo[0] or origin[1] < lo[1] or far_x > hi[0] or far_y > hi[1]:
            raise Rejected(f"terrain runs from {origin} to {[far_x, far_y]}, outside the place's extent "
                           f"({[round(v + cell, 1) for v in lo]} to {[round(v - cell, 1) for v in hi]})",
                           hint="origin is the grid's south-west corner in the frame the place's own spot is in")
    return out


def height(t: dict[str, Any] | None, x: float, y: float) -> float | None:
    """The ground's height at (x, y) from a terrain grid, by bilinear interpolation; None off the grid."""
    if not t:
        return None
    cell, cols, rows = float(t["cell_m"]), int(t["cols"]), int(t["rows"])
    fx, fy = (x - t["origin"][0]) / cell, (y - t["origin"][1]) / cell
    if fx < 0 or fy < 0 or fx > cols - 1 or fy > rows - 1:
        return None
    i, j = min(int(fx), cols - 2), min(int(fy), rows - 2)
    dx, dy = fx - i, fy - j
    z = t["z"]
    a, b = z[j * cols + i], z[j * cols + i + 1]
    c, d = z[(j + 1) * cols + i], z[(j + 1) * cols + i + 1]
    return (a * (1 - dx) + b * dx) * (1 - dy) + (c * (1 - dx) + d * dx) * dy


def terrain_summary(t: dict[str, Any]) -> dict[str, Any]:
    """A terrain grid without its heights: what an agent's map needs; terrain=true asks for the grid."""
    zs = t.get("z") or [0.0]
    return {**{k: v for k, v in t.items() if k != "z"}, "z_min": min(zs), "z_max": max(zs)}


def check_landmarks(lms: Any) -> dict[str, dict[str, Any]]:
    """A place's named spots: {name: {at, radius?, note?}}, at most 60, in the world frame."""
    eg = '{"the well": {"at": [12, -4, 0], "radius": 3}, "the gate": {"at": [0, 40, 0]}}'
    if not isinstance(lms, dict):
        raise Rejected("landmarks is {name: {at, radius}}", hint=eg)
    if len(lms) > 60:
        raise Rejected("60 landmarks a place at most", hint="name the spots people would say, not every stone")
    out: dict[str, dict[str, Any]] = {}
    for name, v in lms.items():
        if not isinstance(name, str) or not name.strip() or len(name) > 60:
            raise Rejected("a landmark's name is a short phrase", hint=eg)
        if v is None:
            continue
        if not isinstance(v, dict) or v.get("at") is None or set(v) - {"at", "radius", "note"}:
            raise Rejected(f"landmark {name!r} is {{at, radius?, note?}}", hint=eg)
        at = _vec(v["at"], f"{name} at", 2, 3)
        row: dict[str, Any] = {"at": at if len(at) == 3 else at + [0.0]}
        if v.get("radius") is not None:
            r = _num(v["radius"], f"{name} radius")
            if r <= 0:
                raise Rejected(f"{name}: radius must be above zero")
            row["radius"] = r
        if v.get("note") is not None:
            row["note"] = str(v["note"])[:200]
        out[name.strip()] = row
    return out


def merge(old: dict[str, Any] | None, new: dict[str, Any], replace: bool = False) -> dict[str, Any]:
    """A layout write: keys merge over the old layout (None deletes one), or replace it whole. One extent at a time:
    a new radius, size or footprint drops the other two."""
    base = {} if replace else dict(old or {})
    if any(new.get(k) is not None for k in ("radius", "size", "footprint")):
        for k in ("radius", "size", "footprint"):
            base.pop(k, None)
    if new.get("heading") is not None and "orient" not in new and base.get("orient"):
        base["orient"] = with_yaw(base["orient"], _num(new["heading"], "heading"))  # a turn keeps any tilt
    for k, v in new.items():
        if v is None:
            base.pop(k, None)
        elif k == "landmarks" and isinstance(v, dict) and not replace:
            lm = dict(base.get("landmarks") or {})
            for name, spot in v.items():
                if spot is None:
                    lm.pop(name, None)
                else:
                    lm[name] = spot
            base[k] = lm
        else:
            base[k] = v
    return check_layout(base)


# ---- plane geometry ------------------------------------------------------------------------------------------------

def polygon_area(pts: list[list[float]]) -> float:
    """Signed area (shoelace): positive when the points run counter-clockwise."""
    a = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        a += x1 * y2 - x2 * y1
    return a / 2.0


def centroid(pts: list[list[float]]) -> list[float]:
    a = polygon_area(pts)
    if abs(a) < 1e-12:
        return [sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)]
    cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        f = x1 * y2 - x2 * y1
        cx += (x1 + x2) * f
        cy += (y1 + y2) * f
    return [cx / (6 * a), cy / (6 * a)]


def in_polygon(p: list[float], pts: list[list[float]]) -> bool:
    x, y = p[0], p[1]
    inside = False
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1:
            inside = not inside
    return inside


def outline(lay: dict[str, Any], sides: int = 24) -> list[list[float]] | None:
    """The extent as a polygon on the ground (a circle as `sides` points), or None for a layout with no extent."""
    at = lay.get("at") or [0.0, 0.0, 0.0]
    if lay.get("footprint"):
        return [list(p) for p in lay["footprint"]]
    if lay.get("radius"):
        r = lay["radius"]
        return [[at[0] + r * math.sin(2 * math.pi * i / sides), at[1] + r * math.cos(2 * math.pi * i / sides)]
                for i in range(sides)]
    if lay.get("size") and lay.get("orient"):
        return _hull([[at[0] + c[0], at[1] + c[1]] for c in _box_corners(lay)])
    if lay.get("size"):
        w, d = lay["size"][0] / 2.0, lay["size"][1] / 2.0
        h = math.radians(lay.get("heading", 0.0))
        out = []
        for dx, dy in ((-w, -d), (w, -d), (w, d), (-w, d)):
            # heading turns clockwise from north: a local +y (depth) axis points along the heading
            out.append([at[0] + dx * math.cos(h) + dy * math.sin(h), at[1] - dx * math.sin(h) + dy * math.cos(h)])
        return out
    return None


def _box_corners(lay: dict[str, Any]) -> list[list[float]]:
    """A sized box's eight corners turned by its orient, from its spot (the middle of its base)."""
    sz = lay["size"]
    w, d, h = sz[0] / 2.0, sz[1] / 2.0, (sz[2] if len(sz) > 2 else 0.0)
    return [rotate(lay["orient"], [x, y, z]) for x in (-w, w) for y in (-d, d) for z in (0.0, h)]


def _hull(pts: list[list[float]]) -> list[list[float]]:
    """The convex hull of points on the ground, counter-clockwise (monotone chain)."""
    p = sorted({(round(x, 9), round(y, 9)) for x, y in pts})
    if len(p) < 3:
        return [list(q) for q in p]

    def half(seq: list[tuple[float, float]]) -> list[tuple[float, float]]:
        h: list[tuple[float, float]] = []
        for q in seq:
            while len(h) >= 2 and (h[-1][0] - h[-2][0]) * (q[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (q[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(q)
        return h

    lo, hi = half(p), half(p[::-1])
    return [list(q) for q in lo[:-1] + hi[:-1]]


def z_range(lay: dict[str, Any]) -> tuple[float, float] | None:
    """The extent's floor and ceiling, when it has any height."""
    at = lay.get("at") or [0.0, 0.0, 0.0]
    if lay.get("orient") and lay.get("size") and len(lay["size"]) == 3 and "floor" not in lay and "ceiling" not in lay:
        zs = [at[2] + c[2] for c in _box_corners(lay)]  # a tipped box reaches from its lowest corner to its highest
        return (min(zs), max(zs))
    lo = lay.get("floor", at[2])
    hi = lay.get("ceiling")
    if hi is None and lay.get("size") and len(lay["size"]) == 3:
        hi = lo + lay["size"][2]
    if hi is None and "floor" not in lay:
        return None
    return (lo, hi if hi is not None else math.inf)


def contains(lay: dict[str, Any], p: list[float]) -> bool | None:
    """Is point p inside this extent (on the ground, and between floor and ceiling when it has them)? None: no extent."""
    if lay.get("radius"):
        at = lay["at"]
        inside = math.hypot(p[0] - at[0], p[1] - at[1]) <= lay["radius"]
    else:
        poly = outline(lay)
        if poly is None:
            return None
        inside = in_polygon(p, poly)
    zr = z_range(lay)
    if inside and zr is not None and len(p) > 2:
        inside = zr[0] <= p[2] <= zr[1]
    return inside


def area(lay: dict[str, Any]) -> float | None:
    if lay.get("radius"):
        return math.pi * lay["radius"] ** 2
    poly = outline(lay)
    return abs(polygon_area(poly)) if poly else None


def _segments_cross(a: list[float], b: list[float], c: list[float], d: list[float]) -> bool:
    def side(p: list[float], q: list[float], r: list[float]) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    d1, d2, d3, d4 = side(c, d, a), side(c, d, b), side(a, b, c), side(a, b, d)
    return (d1 > 0) != (d2 > 0) and (d3 > 0) != (d4 > 0)


def overlap(a: dict[str, Any], b: dict[str, Any]) -> bool | None:
    """Do two extents share ground (and, when both have heights, some height)? None when either has no extent."""
    pa, pb = outline(a), outline(b)
    if pa is None or pb is None:
        return None
    hit = any(in_polygon(p, pb) for p in pa) or any(in_polygon(p, pa) for p in pb) or any(
        _segments_cross(p1, p2, q1, q2) for p1, p2 in zip(pa, pa[1:] + pa[:1]) for q1, q2 in zip(pb, pb[1:] + pb[:1]))
    za, zb = z_range(a), z_range(b)
    if hit and za is not None and zb is not None:
        hit = za[0] < zb[1] and zb[0] < za[1]
    return hit


def bearing(a: list[float], b: list[float]) -> tuple[float, str]:
    """Compass bearing from a to b: degrees clockwise from north, and the 16-point name."""
    deg = math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360.0
    return round(deg, 1), COMPASS[int((deg + 11.25) // 22.5) % 16]


def ground(a: list[float], b: list[float]) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def dist3(a: list[float], b: list[float]) -> float:
    return math.sqrt(sum((y - x) ** 2 for x, y in zip(a[:3], b[:3])))


def route_length(pts: list[list[float]]) -> float:
    return sum(dist3(p + [0.0] * (3 - len(p)), q + [0.0] * (3 - len(q))) for p, q in zip(pts, pts[1:]))


def edge_distance(lay: dict[str, Any], p: list[float]) -> float | None:
    """How far point p is from the edge of an extent on the ground: 0 inside, else the gap."""
    if lay.get("radius"):
        return max(0.0, ground(lay["at"], p) - lay["radius"])
    poly = outline(lay)
    if poly is None:
        return None
    if in_polygon(p, poly):
        return 0.0
    best = math.inf
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        dx, dy = x2 - x1, y2 - y1
        t = max(0.0, min(1.0, ((p[0] - x1) * dx + (p[1] - y1) * dy) / ((dx * dx + dy * dy) or 1e-12)))
        best = min(best, math.hypot(p[0] - (x1 + t * dx), p[1] - (y1 + t * dy)))
    return best


# ---- a sketch for agents --------------------------------------------------------------------------------------------

def sketch(items: list[dict[str, Any]], paths: list[dict[str, Any]], width: int = 64, height: int = 32) -> str:
    """A top-down text map: north up, each extent's outline in dots, each path in dashes, each entity's place a
    letter keyed below. items: {name, at, layout?}. paths: {route}. Enough to see a layout is the shape meant."""
    pts: list[list[float]] = []
    for it in items:
        pts.append(it["at"])
        poly = outline(it.get("layout") or {}) if it.get("layout") else None
        pts.extend(poly or [])
    for p in paths:
        pts.extend(p["route"])
    if not pts:
        return "(nothing laid out)"
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    span = max(x1 - x0, (y1 - y0) * 2.0 * width / max(1, 2 * height), 1e-9)
    sx = (width - 1) / span
    sy = sx / 2.0  # a text cell is about twice as tall as it is wide
    height = max(3, min(height, int((y1 - y0) * sy) + 1))
    grid = [[" "] * width for _ in range(height)]

    def cell(p: list[float]) -> tuple[int, int]:
        return (min(width - 1, max(0, int(round((p[0] - x0) * sx)))),
                min(height - 1, max(0, height - 1 - int(round((p[1] - y0) * sy)))))

    def line(a: list[float], b: list[float], ch: str) -> None:
        (c0, r0), (c1, r1) = cell(a), cell(b)
        n = max(abs(c1 - c0), abs(r1 - r0), 1)
        for i in range(n + 1):
            c, r = round(c0 + (c1 - c0) * i / n), round(r0 + (r1 - r0) * i / n)
            if grid[r][c] == " ":
                grid[r][c] = ch

    for it in items:
        poly = outline(it.get("layout") or {}) if it.get("layout") else None
        if poly:
            for a, b in zip(poly, poly[1:] + poly[:1]):
                line(a, b, ".")
    for p in paths:
        for a, b in zip(p["route"], p["route"][1:]):
            line(a, b, "-")
    keys = []
    for i, it in enumerate(items):
        k = chr(ord("A") + i) if i < 26 else chr(ord("a") + i - 26) if i < 52 else "*"
        c, r = cell(it["at"])
        if grid[r][c].isalnum():  # the first listed (the outer place) keeps the cell; the rest are keyed to it
            keys.append(f"{k} {it['name']} (at {grid[r][c]} at this scale)")
            continue
        grid[r][c] = k
        keys.append(f"{k} {it['name']}")
    scale = f"one column is {1 / sx:.0f} {'m'}; north is up"
    return "\n".join("".join(row).rstrip() for row in grid) + "\n" + scale + "\n" + "\n".join(keys)
