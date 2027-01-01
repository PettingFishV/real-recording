"""Mouse and keyboard input for Windows that moves like a person at the desk.

Planners (plan_move, plan_typing, ...) are pure and seedable. Hand plays plans through SendInput,
so the real system pointer moves and the app sees ordinary input.
"""
import ctypes
import ctypes.wintypes as wt
import json
import math
import os
import random
import subprocess
import threading
import time
from pathlib import Path

WINDOWS = os.name == "nt"  # elsewhere record_x11.py plays the plans
user32 = kernel32 = None
if WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32")
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    ctypes.WinDLL("winmm").timeBeginPeriod(1)

TAG = 0x52524543  # dwExtraInfo on everything we send; input without it belongs to somebody else
TICK = 0.008
SHORT_MOVE = 120  # px; a shorter move is one stroke

# wpm is effective: first to last key, pauses and corrections included. mouse scales move durations.
SPEEDS = {"fast": {"wpm": 95, "mouse": 1.0}}
DEFAULT_SPEED = "fast"
ME = "me"  # like this machine's user: their recorded mouse strokes (strokes.py) and their profile

# What a personal profile changes (habits.py, learn_fit.py). For the mouse factors on the model below; this is the preset.
PLAIN = dict.fromkeys(("near", "far", "spread", "throw", "miss", "hit", "two", "bend", "skew", "dwell", "dwell_spread", "hold", "hold_spread"), 1)
# For typing the figures themselves: learn_fit.TYPING says what they are. These are the preset's, measured on 400 plans.
TYPED = {"wpm": 95, "fixes": 1.9, "redo": 0.11, "hold": 75, "hold_spread": 0.28, "overlap": 23, "word_start": 1.35, "rhythm": 0.4}


# --- planners ---------------------------------------------------------------------------------

def _clip(v, lo, hi):
    return max(lo, min(hi, v))


def _ease(u):
    """Minimum-jerk progress: still at both ends, fastest in the middle."""
    u = _clip(u, 0.0, 1.0)
    return u * u * u * (10 - 15 * u + 6 * u * u)


def _turn(a, b):
    """Angle from b to a, -pi to pi."""
    return math.remainder(a - b, 2 * math.pi)


def _odds(p, k):
    """The share p with its odds times k."""
    return p if k == 1 else k * p / (1 - p + k * p)


def _sample_legs(x0, y0, x1, y1, legs, phase, side, waves, s2, wobble=1.0, s2_blend=0.05,
                 tremor=0.0, waves2=0.0, phase2=0.0, pace_wobble=0.0015):
    total = max(leg[1] for leg in legs)  # a loose move's last drift may end before its throw
    out, t = [], 0.0
    while t < total:
        x, y = x0, y0
        for a, b, lx, ly, bend, skew, apex, *turn in legs:
            if turn:
                # Share a transverse tangent across the apex. Both ends of
                # the blend have zero velocity relative to the main throw.
                peak, vx, vy = turn
                if t < peak:
                    u = _clip((t - a) / (peak - a), 0, 1)
                    tangent = (t - peak) * u * u
                    s = 0
                else:
                    u = _clip((t - peak) / (b - peak), 0, 1)
                    tangent = (t - peak) * (1 - u) ** 2
                    s = u * u * (3 - 2 * u)
                x += lx * s + vx * tangent * wobble
                y += ly * s + vy * tangent * wobble
                continue
            u = _clip((t - a) / (b - a), 0, 1)
            envelope = math.sin(math.pi * u) ** 2
            pw = pace_wobble if a == 0 else 0.0015
            wp = waves * 1.8 if a == 0 and pace_wobble > 0.002 else waves
            s = _ease(_clip(u + pw * wobble * envelope * math.sin(wp * u + phase), 0.0, 1.0) ** skew)
            off = bend * math.sin(math.pi * s ** apex) + 0.002 * wobble * envelope * math.sin(waves * u + side)
            if s2 and a == 0:
                off = s2_blend * off + s2 * wobble * envelope * math.sin(math.tau * s)
            if tremor and a == 0:
                span = math.hypot(lx, ly)
                if span > 1:
                    off += tremor * wobble * envelope * math.sin(waves2 * u + phase2) / span
            x, y = x + lx * s - ly * off, y + ly * s + lx * off
        out.append((t, x, y))
        t += 1 / 120
    if total - out[-1][0] < 0.002:
        out.pop()
    out.append((total, x1, y1))
    return out


def plan_move(rng, x0, y0, x1, y1, size=40, scale=1.0, care=1.0, loose=False, habits=PLAIN, bounds=None,
              memory=None):
    """[(seconds, x, y), ...]: one fast curved throw that lands beside the target, then none to two
    slower corrections. size: px across the target; small ones take longer and more corrections.
    scale multiplies durations, care divides the misses and the curve. loose: anywhere near (x1, y1) will do, so one
    unhurried stroke, now and then with a small drift at its end. habits: a profile's mouse part.
    memory: a dict kept between moves, so that a hook does not go past on the side of the last overshoot."""
    dx, dy = x1 - x0, y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 2:
        return [(0.0, x0, y0), (TICK, x1, y1)]
    size, own = _clip(size, 12, 200), habits
    reach = _clip(math.log(dist / 250) / math.log(2.8), 0, 1)  # from 250 to 700 px the far factor takes over
    pace = own["near"] ** (1 - reach) * own["far"] ** reach
    if own["spread"] > 1:
        pace = max(min(pace, 0.5), pace * _clip(rng.lognormvariate(0, 0.3 * (own["spread"] - 1)), 0.75, 1.7))
    scale *= pace  # never under half the preset: the recorder then drops frames, and an eye loses the pointer
    # Throw duration grows gently with distance so long throws stay crisp without spiking past human speeds.
    first = 0.220 * (dist / 300) ** 0.45 * _clip(rng.lognormvariate(0, 0.19 * min(1, own["spread"])), 0.78, 1.55) * own["throw"]
    if not loose:  # Fitts: a far or small target takes a little longer
        first *= _clip(0.80 + 0.06 * math.log2(dist / size + 1), 0.88, 1.15)
        if dist < SHORT_MOVE:
            # A short click is no teleport, whatever the speed scale, and no two take the same time.
            least = _clip(rng.lognormvariate(math.log(0.135 + 0.00055 * dist), 0.16), 0.125, 0.30)
            first = max(first, (least + 0.016) / max(scale, 0.1))  # click() cuts about a frame of still tail
    small = _clip(1 - (size - 16) / 36, 0, 1)
    draw = rng.random()
    far = _clip((dist - 450) / 250, 0, 1)
    if loose or dist < SHORT_MOVE or draw < _odds((0.46 - 0.28 * small) * (1 - 0.22 * far), own["hit"]):
        fixes = 0  # larger targets land in one stroke more often; small ones still correct
    else:
        most = 0.90 - 0.10 * small
        fixes = 1 if draw < (most if own["two"] == 1 else 1 - _odds(1 - most, own["two"])) else 2
        if size >= 36:
            fixes = min(fixes, 1)  # large targets do not need a second corrective leg
    ends, legs, t, overshot, ov_kind = [], [], 0.0, False, None
    p_over = (0.18 + 0.15 * far) * (0.75 + 0.5 * small)

    def sample_overshoot():
        cap = min(40, 0.055 * dist)
        u = rng.random()
        if u < 0.20:
            kind = "hook"
            m = min(rng.triangular(16, 36, 23), cap)
            sign, turned = rng.choice((-1, 1)), rng.uniform(0.45, 0.85)
            last = memory.get("side") if memory else None
            if last and sign * (dx * last[1] - dy * last[0]) > 0:
                sign = -sign
            ang = math.atan2(dy, dx) + sign * turned
        elif u < 0.85:
            kind = "micro"
            m = min(rng.uniform(6, 14), cap)
            ang = math.atan2(dy, dx) + rng.choice((-1, 1)) * rng.uniform(0.24, 0.58)
        else:
            kind = "sharp"
            m = min(rng.triangular(16, 36, 23), cap)
            ang = math.atan2(dy, dx) + rng.choice((-1, 1)) * rng.uniform(0.24, 0.58)
        return kind, m, ang

    if fixes:
        # The miss scatters around the target and grows with distance; most throws fall short.
        miss = _clip(0.10 * own["miss"] * rng.lognormvariate(0, 0.50) * dist / care, 8, min(0.20 * dist, 110 * max(1, own["miss"])))
        past = rng.random() < p_over
        if past:
            overshot = True
            ov_kind, miss, turn = sample_overshoot()
        else:
            turn = math.atan2(dy, dx) + math.pi + _clip(rng.gauss(0, 0.35), -0.6, 0.6)
        ends.append((x1 + miss * math.cos(turn), y1 + miss * math.sin(turn)))
        if fixes == 2 and not overshot:
            rest = _clip(rng.uniform(0.18, 0.38) * miss, 4, 36)
            turn += _clip(rng.gauss(0, 0.45), -0.8, 0.8)
            ends.append((x1 + rest * math.cos(turn), y1 + rest * math.sin(turn)))
    elif dist >= SHORT_MOVE:
        first *= 1.22 + 0.10 * far  # straight onto the target: the same throw with a longer brake
        if not loose and dist >= 180 and rng.random() < 0.6 * p_over:
            overshot = True
            ov_kind, miss, turn = sample_overshoot()
            px, py = x1 + miss * math.cos(turn), y1 + miss * math.sin(turn)
            if (px, py) != (x1, y1):
                ends.append((px, py))
        if loose and rng.random() < 0.4:
            drift, turn = rng.uniform(8, 24), math.atan2(dy, dx) + rng.gauss(0, 0.7)
            ends.append((x1 - drift * math.cos(turn), y1 - drift * math.sin(turn)))
    ends.append((x1, y1))
    if bounds:
        hx0, hy0, hx1, hy1 = bounds[0], bounds[1], bounds[2] - 1, bounds[3] - 1
        bx0 = max(hx0, min(hx0 + 10, x0, x1))
        bx1 = min(hx1, max(hx1 - 16, x0, x1))
        by0 = max(hy0, min(hy0 + 10, y0, y1))
        by1 = min(hy1, max(hy1 - 26, y0, y1))
        kept = []
        for px, py in ends[:-1]:
            if py > by1 and y1 < by1:
                py = 2 * y1 - py  # reflect off the bottom margin instead of sitting on y = by1
            kept.append((_clip(px, bx0, bx1), _clip(py, by0, by1)))
        ends = kept + [ends[-1]]
    if overshot and memory is not None and len(ends) > 1:
        # Which side of the way it went past, as a direction on the screen.
        across = ((ends[0][0] - x1) * -dy + (ends[0][1] - y1) * dx) / (dist * dist)
        memory["side"] = (-dy * across, dx * across)
    ax, ay, dur0, prev_d = x0, y0, first, first
    for i, (bx, by) in enumerate(ends):
        span = math.hypot(bx - ax, by - ay)
        if i == 0:
            dur0 = first * (span / dist) ** 0.55 if fixes and dist > 0 else first
            a, b = 0.0, dur0
            wide = max(1, own["bend"])
            if dist >= SHORT_MOVE:
                long = dist >= 600
                sigma = 0.020 if rng.random() < (0.25 if long else 0.35) else 0.065
                cap = min(0.10, rng.uniform(45, 95) / max(dist, span), 0.08 * dist / max(span, 1.0)) * wide / care
                bend = _clip(rng.gauss(0, sigma * own["bend"]) / care, -cap, cap)
                if dist >= 250 and care == 1 and not loose:
                    floor = min((max(18 / dist, 0.012) if long else 0.010) * own["bend"], cap)
                    if abs(bend) < floor:
                        bend = math.copysign(floor, bend if bend != 0 else rng.choice((-1, 1)))
            else:
                bend = rng.gauss(0, 0.02)
            if dist < SHORT_MOVE:
                skew = rng.uniform(0.76, 0.94) * own["skew"]
            else:
                skew = (rng.uniform(0.84, 0.98) if fixes else rng.uniform(0.74, 0.88)) * own["skew"]
            if len(ends) > 1:
                # Arc towards the side from which the correction continues, not away from it.
                swing = _turn(math.atan2(y1 - by, x1 - bx), math.atan2(by - ay, bx - ax))
                if overshot:
                    if bend * swing < 0:
                        bend = -bend
                elif abs(swing) < math.pi / 2 and bend * swing > 0:
                    bend = -bend
        else:
            # Overshoots blend in a smooth U/J arc; corrective legs overlap deeply without an in-flight dead stop.
            if i == 1:
                if overshot:
                    if ov_kind == "hook":
                        a = t - rng.uniform(0.28, 0.42) * dur0
                    elif ov_kind == "micro":
                        a = t - rng.uniform(0.20, 0.28) * dur0
                    else:
                        a = t - rng.uniform(0.16, 0.22) * dur0
                    d = t - a + _clip(rng.lognormvariate(math.log(0.115), 0.35), 0.06, 0.15)
                else:
                    blend = min(1.0, own["hit"] ** 0.5)
                    if fixes == 2:
                        overlap = rng.uniform(0.12, 0.30)
                    elif rng.random() < 0.45:
                        overlap = rng.uniform(0.04, 0.14)  # lightly joined: a second peak, no near stop before it
                    else:
                        overlap = rng.uniform(0.15, 0.36)
                    a = t - overlap * dur0 * blend
                    d = (0.085 + 0.024 * math.log2(1 + span / max(size * 0.5, 10))) * rng.uniform(0.76, 1.30)
                    if fixes == 1:
                        # Keep the secondary peak below the main throw.
                        d = max(d, 3.6 * dur0 * span / max(1, math.hypot(ax - x0, ay - y0)))
                        if span > 80:
                            d = max(d, 0.17)  # a long second stroke in a few frames reads as a second throw
            else:
                a = t - rng.uniform(0.18, 0.34) * prev_d
                d = (0.072 + 0.018 * math.log2(1 + span / max(size * 0.5, 10))) * rng.uniform(0.82, 1.22)
            b = a + d
            if i == 1 and overshot:
                bend, skew = 0.0, 1.0
            else:
                bend = _clip(rng.gauss(0, 0.08), -0.16, 0.16)
                skew = rng.uniform(0.68, 1.0)
        legs.append([a * scale, b * scale, bx - ax, by - ay, bend, skew, rng.uniform(0.75, 1.35)])
        if i == 1 and overshot:
            # The hook turns as fast as the throw was: no two moves end at the same pace.
            speed = min(rng.uniform(0.05, 0.20) * 1.9 * dist / dur0, 58 * span) / scale
            rate = math.copysign(speed / dist, dx * (by - ay) - dy * (bx - ax))
            legs[-1].extend((t * scale, -dy * rate, dx * rate))
        ax, ay, t, prev_d = bx, by, b, b - a
    # Small, correlated changes of pace and direction vanish at both ends.
    phase, side = rng.uniform(0, math.tau), rng.uniform(0, math.tau)
    waves = rng.uniform(0.9, 1.8) * math.tau
    waves2 = rng.uniform(3.0, 5.5) * math.tau
    phase2 = rng.uniform(0, math.tau)
    tremor = 0.9 * rng.uniform(0.6, 5.0) / care if dist >= SHORT_MOVE else 0.0
    pace_wobble = rng.uniform(0.004, 0.007) if dist >= 250 else 0.0015
    s2 = rng.choice((-1, 1)) * rng.uniform(8, 22) / dist if dist >= 250 and rng.random() < 0.35 else 0
    s2_blend = 1.0 if dist >= 250 and care == 1 and not loose else 0.05
    if not bounds:
        return _sample_legs(x0, y0, x1, y1, legs, phase, side, waves, s2, 1.0, s2_blend, tremor, waves2, phase2,
                            pace_wobble=pace_wobble)
    # Keep the full sampled curve inside bounds (~10 px left/top, ~16 px right, ~26 px bottom when endpoints allow).
    def inside(pts):
        return all(bx0 <= px <= bx1 and by0 <= py <= by1 for _, px, py in pts)

    out = _sample_legs(x0, y0, x1, y1, legs, phase, side, waves, s2, 1.0, s2_blend, tremor, waves2, phase2,
                       pace_wobble=pace_wobble)
    if inside(out):
        return out
    # First try flipping the arc inward toward the screen interior.
    legs[0][4] = -legs[0][4]
    if overshot and len(legs) > 1:
        legs[1][4] = -legs[1][4]
    out = _sample_legs(x0, y0, x1, y1, legs, phase, side, waves, s2, 1.0, s2_blend, tremor, waves2, phase2,
                       pace_wobble=pace_wobble)
    if inside(out):
        return out
    # Shrink |bend| (and s2) until every sampled point clears the edges.
    orig = [lg[4] for lg in legs]
    for sign in (1, -1):
        for factor in (0.75, 0.5, 0.3, 0.15, 0.05, 0.0):
            for k, lg in enumerate(legs):
                lg[4] = orig[k] * (sign if k == 0 or (k == 1 and overshot) else 1) * factor
            out = _sample_legs(x0, y0, x1, y1, legs, phase, side, waves, s2 * factor, 1.0, s2_blend, tremor, waves2, phase2,
                               pace_wobble=pace_wobble)
            if inside(out):
                return out
    for lg in legs:
        lg[4] = 0.0
    for wf in (0.5, 0.2, 0.0):
        out = _sample_legs(x0, y0, x1, y1, legs, phase, side, waves, 0.0, wf, s2_blend, tremor, waves2, phase2,
                           pace_wobble=pace_wobble)
        if inside(out):
            return out
    return out


def shape(points, still=40):
    """What a move looks like, from [(seconds, x, y), ...]: planned, logged or tracked in a video.
    ms, throw (ms until the speed falls under 12% of its peak), left (% of the distance still to go
    then), corrections, curve (largest sideways deviation, % of the distance), path (length /
    distance), peak (px/s), peak_at (% of the move)."""
    t0, t1, dt, j, pts = points[0][0], points[-1][0], 0.008, 0, []
    for i in range(int((t1 - t0) / dt) + 1):
        t = t0 + i * dt
        while j < len(points) - 2 and points[j + 1][0] < t:
            j += 1
        (ta, ax, ay), (tb, bx, by) = points[j], points[j + 1]
        u = _clip((t - ta) / (tb - ta), 0, 1)
        pts.append((ax + (bx - ax) * u, ay + (by - ay) * u))
    v = [math.dist(a, b) / dt for a, b in zip(pts, pts[1:])]
    for _ in range(2):  # single repeated frames and whole pixels are not pauses
        v = [(v[max(0, i - 1)] + 2 * v[i] + v[min(len(v) - 1, i + 1)]) / 4 for i in range(len(v))]
    live = [i for i, s in enumerate(v) if s >= still]
    if not live:
        return None
    a, b = live[0], live[-1] + 1
    v, pts = v[a:b], pts[a:b + 1]
    (ax, ay), (bx, by) = pts[0], pts[-1]
    dist = max(1.0, math.dist(pts[0], pts[-1]))
    top = max(range(len(v)), key=v.__getitem__)
    end = next((i for i in range(top, len(v)) if v[i] < 0.12 * v[top]), len(v))
    cuts = [0] + [i for i in range(1, len(v) - 1) if v[i - 1] >= v[i] < v[i + 1]] + [len(v)]
    i = 1
    while i < len(cuts) - 1:  # a stroke starts where the speed dips under 40% of both neighbours
        near = min(max(v[cuts[i - 1]:cuts[i] + 1]), max(v[cuts[i]:cuts[i + 1]]))
        if near < 80 or v[cuts[i]] > 0.4 * near:
            del cuts[i]
            i = 1
        else:
            i += 1
    side = max(abs((x - ax) * (by - ay) - (y - ay) * (bx - ax)) for x, y in pts) / dist
    return {"px": round(dist), "ms": round(len(v) * dt * 1000), "throw": round(end * dt * 1000),
            "left": round(100 * math.dist(pts[end], pts[-1]) / dist), "corrections": len(cuts) - 2,
            "curve": round(100 * side / dist, 1), "path": round(sum(map(math.dist, pts, pts[1:])) / dist, 2),
            "peak": round(v[top]), "peak_at": round(100 * top / len(v))}


def _about(rng, middle, sigma, lo, hi, wide):
    """Lognormal around middle, its spread and limits widened together."""
    if wide != 1:
        lo, hi = middle * (lo / middle) ** max(1, wide), middle * (hi / middle) ** max(1, wide)
    return _clip(rng.lognormvariate(math.log(middle), sigma * wide), lo, hi)


def pause_before_click(rng, scale=1.0, habits=PLAIN):
    return _about(rng, 0.10, 0.58, 0.018, 0.30, habits["dwell_spread"]) * scale * habits["dwell"]


def button_hold(rng, habits=PLAIN):
    return _about(rng, 0.083, 0.15, 0.055, 0.14, habits["hold_spread"]) * habits["hold"]


def plan_scroll(rng, notches):
    """[(seconds to wait, 1), ...] wheel notches in finger strokes: quick start, slower end, then a
    pause while the finger goes back. The last notches come singly, as the eye checks the place."""
    out, left, first = [], abs(notches), True
    while left:
        settle = not first and left <= 2
        burst = left if left <= 2 else min(left - 1, rng.choice((2, 3, 3, 4, 4, 5)))
        gap = rng.uniform(0.11, 0.2) if settle else rng.uniform(0.014, 0.026)
        for i in range(burst):
            out.append((gap if i else (0.0 if first else rng.uniform(0.3, 0.78)), 1))
            gap *= rng.uniform(1.05, 1.6)
        left, first = left - burst, False
    return out


def humantype_script():
    """human-typing 0.2.0, kept beside this file unchanged: the typing plans depend on its exact version."""
    return str(Path(__file__).resolve().with_name("humantype.mjs"))


FINGER = {ch: i for i, keys in enumerate(("1!qaz", "2@wsx", "3#edc", "4$5%rtfgvb",
                                         "6^7&yuhjnm", "8*ik,<", "9(ol.>", "0)-_=+p[{]};:'\"/?", " "))
          for ch in keys}


def _one_finger(a, b):
    x, y = a.get("ch", "").lower(), b.get("ch", "").lower()
    return a["k"] == "back" or (x and y and FINGER.get(x, x) == FINGER.get(y, y))


SHIFTED = dict(zip('~!@#$%^&*()_+{}|:"<>?', "`1234567890-=[]\\;',./"))  # US layout, as the recorder sets it


def _shift_flips(a, b):
    """The same physical key twice, once with Shift and once without: $ then 4."""
    x, y = a.get("ch", ""), b.get("ch", "")
    return bool(x and y and x != y and SHIFTED.get(x, x.lower()) == SHIFTED.get(y, y.lower()))


def _one_hand(a, b):
    """Both keys on the same hand; the thumb on the space bar belongs to neither."""
    i, j = (FINGER.get(e.get("ch", "").lower(), 8) for e in (a, b))
    return i < 8 and j < 8 and (i < 4) == (j < 4)


def _slips(events, rng):
    """Only change a neighbouring letter that will be erased, including delayed corrections."""
    rows = ("qwertyuiop", "asdfghjkl", "zxcvbnm")
    for i, e in enumerate(events):
        if e["k"] != "back" or not i or events[i - 1]["k"] == "back":
            continue
        j = i
        while j < len(events) and events[j]["k"] == "back":
            j += 1
        start = i - (j - i)
        if start < 0 or j == len(events):
            continue
        wrong, right = events[start].get("ch", ""), events[j].get("ch", "")
        ch = right.lower()
        if not (wrong.isalpha() and ch.isalpha() and ch in FINGER and wrong.lower() != ch):
            continue
        row, col = next((r, line.index(ch)) for r, line in enumerate(rows) if ch in line)
        prev = events[start - 1].get("ch", "").lower() if start else ""
        near = [c for r, line in enumerate(rows) for k, c in enumerate(line)
                if abs(r - row) <= 1 and abs(k - col + (r - row) * 0.4) <= 1
                and FINGER[c] not in (FINGER[ch], FINGER.get(prev))]
        if near and FINGER.get(wrong.lower()) in (FINGER[ch], FINGER.get(prev)):
            replacement = rng.choice(near)
            events[start]["ch"] = replacement.upper() if right.isupper() else replacement


def edits(events, text):
    """(corrections, needless): backspace runs that erase something wrong, and runs that erase only
    right text, which is then typed again the same."""
    typed, real, needless, erasing = "", 0, 0, False
    for e in events:
        if e["k"] == "back":
            if not erasing:
                if text.startswith(typed):
                    needless += 1
                else:
                    real += 1
            typed = typed[:-1]
        else:
            typed += e.get("text") or e.get("ch", "")
        erasing = e["k"] == "back"
    return real, needless


def set_pace(events, text, wpm, rng, habits=None):
    """Shorten the long pauses, then scale gaps and holds together until the text takes the time
    `wpm` says, a little faster or slower each time. One factor for both keeps the word rhythm and the rollover.
    The pauses around a correction do not follow that variation. habits: a profile's typing part."""
    mid = sorted(e["gap"] for e in events)[len(events) // 2]
    for e in events:
        if e["k"] in ("char", "back") and e["gap"] > 2 * mid:
            e["gap"] = 2 * mid + (e["gap"] - 2 * mid) * 0.25
    if habits:
        _own_rhythm(events, habits)
    typed = [e for e in events if e["k"] in ("char", "back")]
    short = len(text) < 15
    if short and not habits and len(typed) > 2 and mid > 0:
        for e in typed[1:]:
            if 0 < e["gap"] < mid:
                e["gap"] = mid * (e["gap"] / mid) ** 1.6
    paced = len(typed) == len(events) > 1
    # Noticing a slip, erasing it, starting again.
    fix = [b["k"] == "back" or a["k"] == "back" for a, b in zip([{"k": ""}, *events], events)]
    tempo = 1.0
    if paced:
        tempo = _clip(rng.lognormvariate(0, 0.12), 0.78, 1.25)
        # Corrections count against the time of prose, and take extra time in a short value.
        prose = len(text) >= 20 or all(fix[1:])
        keys = len(text) if len(text) >= 20 else len(events) if prose else 1 + fix[1:].count(False)
        base = (keys - 1) / 5 / wpm * 60000
        factor = base / sum(e["gap"] for e, f in zip(events[1:], fix[1:]) if prose or not f)
    else:
        factor = 72 / wpm  # one key, or with pastes: the usual factor for prose
    for e, f in zip(events, fix):
        if e["k"] not in ("char", "back"):
            continue
        own = factor if f else factor / tempo
        e["gap"] = max(24 if short else 48, e["gap"] * own)
        e["hold"] = max(32, e["hold"] * own if not habits else
                        habits["hold"] * (e["hold"] / MODEL_HOLD) ** (habits["hold_spread"] / TYPED["hold_spread"]))
    _slips(events, rng)
    floors, prev_repeat = [], None
    for idx, (a, b) in enumerate(zip(events, events[1:])):
        ch = b.get("ch", "")
        if a["k"] == b["k"] == "back":
            b["gap"] = rng.uniform(85, 130)  # one finger pressing twice, not key repeat
            floors.append(b["gap"])
            prev_repeat = None
            continue
        if ch and ch == a.get("ch"):
            # Steady ballistic rhythm for repeated taps on the same key (e.g. 000).
            if prev_repeat is None:
                tap = _clip(rng.lognormvariate(math.log(105 * (95 / max(wpm, 40)) ** 0.35), 0.18), 85, 155)
            else:
                tap = _clip(prev_repeat * rng.uniform(0.84, 1.18), 85, 155)
            b["gap"] = tap
            floors.append(tap)
            prev_repeat = tap
            continue
        prev_repeat = None
        if _shift_flips(a, b):
            floor = rng.uniform(150, 240)  # up, Shift, down again
        elif _one_finger(a, b):
            floor = _clip(rng.lognormvariate(math.log(122), 0.22), 85, 190)
        elif short:
            if not _one_hand(a, b):
                floor = rng.uniform(42, 68)
            elif idx > 0 and events[idx - 1].get("ch") == " ":
                floor = rng.uniform(65, 95)  # a word's first pair: a redraw of the page would squeeze it on screen
            else:
                floor = rng.uniform(55, 85)
        else:
            floor = rng.uniform(48, 58)
        if short and idx > 0 and a.get("ch") == " " and ch.isalpha():
            b["gap"] = max(floor, b["gap"], rng.uniform(150, 260))
            floor = b["gap"]
        if ch and (ch.isupper() or ch in '~!@#$%^&*()_+{}|:"<>?'):
            b["gap"] = max(floor, b["gap"]) + rng.uniform(35, 110)
            floor = b["gap"]
        floors.append(floor)
    # Pay for finger travel from gaps with room to spare, preserving the requested prose speed.
    gaps = [(e, floor) for e, floor, f in zip(events[1:], floors, fix[1:]) if not f]
    cost = 0
    if paced:
        fixing = 0
        for e, floor, f in zip(events[1:], floors, fix[1:]):
            if f:
                e["gap"] = max(floor, e["gap"])
                fixing += e["gap"]
        want = (max(0.5 * base, base - fixing) if prose else base) / tempo
        cost = sum(max(floor, e["gap"]) for e, floor in gaps) - want
    spare = sum(max(0, e["gap"] - floor) for e, floor in gaps)
    share = min(1, cost / spare) if spare else 0
    for e, floor in gaps:
        e["gap"] = floor + max(0, e["gap"] - floor) * (1 - share)
    if habits:
        _own_overlap(events, habits, rng)
    for a, b in zip(events, events[1:]):
        if "hold" in a and _one_finger(a, b):
            a["hold"] = min(a["hold"], b["gap"] * 0.75)
    return events


# Of humantype.mjs at its own speed: median key hold and gap inside a word, and how its two error settings
# turn into corrections per 100 keys.
MODEL_HOLD, MODEL_GAP = 100, 140
SLIPS, WORDS = 94, 10.5


def _own_rhythm(events, habits):
    """The user's unevenness inside words and their wait at the start of one."""
    before = ""
    for e in events:
        ch = e.get("ch", "") if e["k"] == "char" else ""
        if before.isalpha() and ch.isalpha():
            e["gap"] = MODEL_GAP * (e["gap"] / MODEL_GAP) ** (habits["rhythm"] / TYPED["rhythm"])
        elif before == " " and ch.isalpha():
            e["gap"] *= habits["word_start"] / TYPED["word_start"]
        before = ch


def _own_overlap(events, habits, rng):
    """Let as many keys overlap the next one as the user does; those that nearly do come first."""
    pairs = [(a, b) for a, b in zip(events, events[1:]) if a["k"] == "char" and b["k"] == "char" and not _one_finger(a, b)]
    want = int(habits["overlap"] / 100 * (len(events) - 1) + rng.random())
    for i, (a, b) in enumerate(sorted(pairs, key=lambda p: p[1]["gap"] / p[0]["hold"])):
        if i < want and a["hold"] <= b["gap"]:
            a["hold"] = min(b["gap"] * rng.uniform(1.03, 1.3), 2 * habits["hold"])
        elif i >= want and a["hold"] > b["gap"]:
            a["hold"] = b["gap"] * rng.uniform(0.8, 0.98)


# What `humantype.mjs plan --timeline` does, for many seeds in one start of node. No arguments: with its own path
# as one the module would run its command line.
DRAFTS_JS = """
import { readFileSync } from 'node:fs';
const { module, text, light, jobs } = JSON.parse(readFileSync(0, 'utf8'));
const { plan, detectSpans } = await import(module);
const spans = light ? detectSpans(text, { min: 8 }).filter(s => s.paste) : [];
console.log(JSON.stringify(jobs.map(job => {
  const p = plan(text, { ...job, spans });
  if (p.final !== text) throw new Error('plan does not reproduce text: ' + JSON.stringify(p.final));
  return p.events;
})));
"""


def draft_typing(text, jobs, paste_code=False):
    """The unpaced events of each (seed, habits, knobs) of jobs, for plan_typing(draft=...)."""
    asked = []
    for seed, habits, knobs in jobs:
        own = {"typo": habits["fixes"] / SLIPS, "retype": habits["redo"] / WORDS} if habits else {}
        asked.append({"think": 0.01, **own, **{k: v for k, v in knobs.items() if k != "wpm"}, "seed": seed})
    body = text.replace("\r\n", "\n").rstrip("\n")  # plan_typing() adds the newlines at the end
    r = subprocess.run(["node", "--input-type=module", "-e", DRAFTS_JS], capture_output=True, text=True, encoding="utf-8",
                       input=json.dumps({"module": Path(humantype_script()).as_uri(), "text": body, "light": bool(paste_code), "jobs": asked}))
    if r.returncode:
        raise RuntimeError(f"humantype plan failed: {r.stderr.strip()}")
    return json.loads(r.stdout)


def plan_typing(text, seed, paste_code=False, wpm=SPEEDS[DEFAULT_SPEED]["wpm"], habits=None, draft=None, **knobs):
    """Key events from human-typing, paced to an effective wpm: {k, ch|text, gap, hold}. Other knobs
    are its flags (typo, retype, think). draft: what draft_typing() gave for the same arguments."""
    events = draft_typing(text, [(seed, habits, knobs)], paste_code)[0] if draft is None else draft
    body = text.rstrip("\n")
    rng = random.Random(seed)
    events += [{"k": "char", "ch": "\n", "gap": rng.uniform(120, 260), "hold": rng.uniform(60, 100)} for _ in text[len(body):]]
    return set_pace(events, text, wpm, rng, habits)


# --- system input -----------------------------------------------------------------------------

class _Mouse(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("data", wt.DWORD),
                ("flags", wt.DWORD), ("time", wt.DWORD), ("extra", ctypes.c_size_t)]


class _Key(ctypes.Structure):
    _fields_ = [("vk", wt.WORD), ("scan", wt.WORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("extra", ctypes.c_size_t)]


class _Either(ctypes.Union):
    _fields_ = [("mi", _Mouse), ("ki", _Key)]


class _Input(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _Either)]


class _MouseHook(ctypes.Structure):
    _fields_ = [("pt", wt.POINT), ("data", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("extra", ctypes.c_size_t)]


class _KeyHook(ctypes.Structure):
    _fields_ = [("vk", wt.DWORD), ("scan", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("extra", ctypes.c_size_t)]


class _LastInput(ctypes.Structure):
    _fields_ = [("size", wt.UINT), ("time", wt.DWORD)]


if WINDOWS:
    _HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, _HOOKPROC, ctypes.c_void_p, wt.DWORD]
    user32.SetWindowsHookExW.restype = ctypes.c_void_p
    user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
    user32.LoadKeyboardLayoutW.restype = ctypes.c_void_p
    user32.VkKeyScanExW.argtypes = [wt.WCHAR, ctypes.c_void_p]
    user32.VkKeyScanExW.restype = ctypes.c_short
    kernel32.GetModuleHandleW.restype = ctypes.c_void_p

LEFT_DOWN, LEFT_UP, WHEEL = 0x0002, 0x0004, 0x0800
KEY_UP, KEY_UNICODE = 0x0002, 0x0004
VK = {"shift": 0x10, "ctrl": 0x11, "alt": 0x12, "enter": 0x0D, "esc": 0x1B, "tab": 0x09, "back": 0x08,
      "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "delete": 0x2E}
EXTENDED = {0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2E}


class SomebodyElse(RuntimeError):
    """A person or another program used the mouse or keyboard during the take."""


def idle_seconds():
    li = _LastInput(size=ctypes.sizeof(_LastInput))
    user32.GetLastInputInfo(ctypes.byref(li))
    return ((kernel32.GetTickCount() - li.time) & 0xFFFFFFFF) / 1000


def cursor():
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def _sleep_until(t):
    while (left := t - time.perf_counter()) > 0.003:
        time.sleep(left - 0.002)
    while time.perf_counter() < t:
        pass


class Hand:
    """Plays plans. Use as a context manager: it watches for input that is not ours and releases
    every key and button on the way out."""
    vk = VK
    SUBSTEP = 0.0025  # max substep (s) for densifying moving segments
    on_keys = False  # the hand left the mouse for the keyboard, and has not gone back

    def __init__(self, seed=None, speed=DEFAULT_SPEED, habits=None, strokes=None):
        """For the speed "me". habits: a checked profile (habits.py); a part it lacks is the preset's. strokes: a
        file of recorded strokes (strokes.py), played instead of planning moves."""
        self.strokes = None
        if speed == ME and strokes:
            from strokes import Strokes
            self.strokes = Strokes(strokes)
        self.speed, self.t0 = SPEEDS[DEFAULT_SPEED if speed == ME else speed], time.perf_counter()
        habits = (speed == ME and habits) or {}
        self.mouse_habits, self.typing_habits = habits.get("mouse") or PLAIN, habits.get("typing")
        if self.typing_habits:
            self.speed = {**self.speed, "wpm": self.typing_habits["wpm"]}
        self.seed = random.SystemRandom().randrange(1 << 30) if seed is None else seed
        self.rng = random.Random(self.seed)
        self.down, self.button, self.at, self.foreign = {}, False, None, None
        self.moved = None  # now() when the pointer last moved
        self.reloaded_at = None  # now() when the browser was last told by key to reload
        self.released_at = None  # now() when the last click let go
        self.acted = None  # now() after the last keys or scrolling
        self.on_keys = False
        self.memory = {}  # what one planned move leaves to the next
        self.bounds = None  # (left, top, right, bottom): a stray throw must not leave this screen
        self.us = user32.LoadKeyboardLayoutW("00000409", 0) if WINDOWS else None
        self.log = []  # what was played, for the take's report
        self._warm = {}  # pre-planned typing jobs keyed by call arguments

    def __enter__(self):
        ready = threading.Event()
        self._thread = threading.Thread(target=self._watch, args=(ready,), daemon=True)
        self._thread.start()
        ready.wait(5)
        if not getattr(self, "_hooks", None) or not all(self._hooks):
            raise RuntimeError("could not install the input guard")
        return self

    def __exit__(self, *exc):
        for vk in list(self.down):
            self._key(vk, up=True)
        if self.button:
            self._mouse(LEFT_UP)
        user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)  # WM_QUIT
        self._thread.join(2)

    def _watch(self, ready):
        def proc(struct, what):
            def call(code, w, l):
                if code >= 0 and ctypes.cast(l, ctypes.POINTER(struct)).contents.extra != TAG and not self.foreign:
                    self.foreign = what
                return user32.CallNextHookEx(None, code, w, l)
            return _HOOKPROC(call)

        procs = proc(_MouseHook, "mouse"), proc(_KeyHook, "keyboard")
        mod = kernel32.GetModuleHandleW(None)
        self._tid = kernel32.GetCurrentThreadId()
        self._hooks = [user32.SetWindowsHookExW(i, p, mod, 0) for i, p in zip((14, 13), procs)]
        ready.set()
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        for h in self._hooks:
            if h:
                user32.UnhookWindowsHookEx(h)

    def check(self):
        if self.foreign:
            raise SomebodyElse(f"somebody else used the {self.foreign}; aborting the take")
        if self.at:
            x, y = cursor()
            if abs(x - self.at[0]) > 4 or abs(y - self.at[1]) > 4:
                raise SomebodyElse("the pointer is not where this script left it; aborting the take")

    def _send(self, inp):
        if user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_Input)) != 1:
            raise RuntimeError("SendInput was blocked (locked desktop or an elevated window in front)")

    def _mouse(self, flags, x=0, y=0, data=0):
        self._send(_Input(0, _Either(mi=_Mouse(x, y, data & 0xFFFFFFFF, flags, 0, TAG))))
        if flags & (LEFT_DOWN | LEFT_UP):
            self.button = bool(flags & LEFT_DOWN)

    def put(self, x, y):
        x, y = round(x), round(y)
        if self.bounds:
            x, y = _clip(x, self.bounds[0], self.bounds[2] - 1), _clip(y, self.bounds[1], self.bounds[3] - 1)
        vx, vy, vw, vh = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
        self._mouse(0x0001 | 0x8000 | 0x4000, int(((x - vx) * 65536 + 32768) / vw),
                    int(((y - vy) * 65536 + 32768) / vh))
        self.at, self.moved = (x, y), self.now()

    def _key(self, vk, up=False):
        scan = user32.MapVirtualKeyW(vk, 0)
        flags = (KEY_UP if up else 0) | (1 if vk in EXTENDED else 0)
        self._send(_Input(1, _Either(ki=_Key(vk, scan, flags, 0, TAG))))
        if up:
            self.down.pop(vk, None)
        else:
            self.down[vk] = True

    # --- mouse ---

    def wait(self, lo, hi=None):
        """Stay still for a while, still watching for other input."""
        end = time.perf_counter() + (lo if hi is None else self.rng.uniform(lo, hi))
        while time.perf_counter() < end:
            self.check()
            _sleep_until(min(end, time.perf_counter() + 0.05))

    def now(self):
        return time.perf_counter()  # this module's clock: a dry run swaps it for a faster one

    def note(self, k, **what):
        self.log.append({"k": k, "t": round(time.perf_counter() - self.t0, 3), **what})

    def _move_plan(self, x, y, size, slow=1.0, care=1.0, loose=False):
        self.check()
        x0, y0 = self.at or cursor()
        # With the button down people steer; that is planned. Everything else is a stroke once made by hand.
        real = self.strokes and care == 1 and self.strokes.move(self.rng, x0, y0, x, y, self.bounds, loose)
        plan = real[0] if real else plan_move(self.rng, x0, y0, x, y, size, self.speed["mouse"] * slow, care, loose,
                                            self.mouse_habits, getattr(self, "bounds", None),
                                            getattr(self, "memory", None))
        return plan, real[1] if real else None

    def touch(self, allowed=None, brisk=False):
        """Back from the keys: the hand takes hold of the mouse, nudging it 3-10 px, before it moves off.
        Three times in ten it only pauses. With recorded strokes the nudge is a small shift once made by this hand.
        brisk: a move follows at once and is itself the first touch: only a short pause, as a nudge with a rest
        after it looks like two starts.
        allowed(plan): whether the nudge may be made; without it there is none."""
        self.on_keys = False
        if brisk:
            return self.wait(0.08, 0.22)
        self.wait(0.15, 0.35)
        if not allowed or not self.at or self.rng.random() < 0.3:
            return
        x, y = self.at
        if self.strokes and self.bounds and (plan := self.strokes.fidget(self.rng, x, y, self.bounds, within=0.6, allowed=allowed)):
            self.follow(plan, real=True)
            return self._settle()
        for _ in range(8):
            far, turn, span = self.rng.uniform(3, 10), self.rng.uniform(0, math.tau), self.rng.uniform(0.12, 0.25)
            n = round(span * 120)
            plan = [(span * i / n, x + far * math.cos(turn) * _ease(i / n), y + far * math.sin(turn) * _ease(i / n))
                    for i in range(n + 1)]
            if allowed(plan):
                self.follow(plan)
                return self._settle()

    def _settle(self):
        """The hand closes on the mouse first; a throw right after the nudge would be one jerk."""
        self.wait(_clip(self.rng.lognormvariate(math.log(0.14), 0.4), 0.06, 0.35))

    def move(self, x, y, size=40, slow=1.0, care=1.0, loose=False):
        if self.on_keys:
            self.touch()
        self.on_keys = False
        plan, real = self._move_plan(x, y, size, slow, care, loose)
        self.follow(plan, **({"real": True} if real else {}))
        return real

    def follow(self, plan, press_at=None, **what):
        self.note("move", **(shape(plan) or {}), **what)
        move = self.log[-1]
        t0, late, prev = time.perf_counter(), 0.0, None
        for i, (t, px, py) in enumerate(plan):
            if prev is None:
                _sleep_until(t0 + t)
                self.check()
                if (round(px), round(py)) != self.at:
                    self.put(px, py)
                late = max(late, time.perf_counter() - t0 - t)
            else:
                pt, ox, oy = prev
                dt = t - pt
                span = math.hypot(px - ox, py - oy)
                # Densify moving segments to <= SUBSTEP so emission jitter does not alias at 60 fps.
                sub = self.SUBSTEP
                steps = min(max(1, math.ceil(dt / sub)), max(1, math.ceil(span))) if dt > sub and span >= 1 else 1
                for k in range(1, steps + 1):
                    u = k / steps
                    tk, xk, yk = pt + dt * u, ox + (px - ox) * u, oy + (py - oy) * u
                    _sleep_until(t0 + tk)
                    self.check()
                    if (round(xk), round(yk)) != self.at:
                        self.put(xk, yk)
                    late = max(late, time.perf_counter() - t0 - tk)
            if i == press_at:
                self.note("click", glide=True)
                self.press()
            prev = (t, px, py)
        move["late"] = round(late * 1000)

    def press(self):
        self.check()
        self._mouse(LEFT_DOWN)

    def release(self):
        self._mouse(LEFT_UP)

    def click(self, x, y, size=40, times=1, glide=True, slow=1.0, stayed=False):
        """stayed: the pointer has been resting on the target, so the aiming is over and only a short pause is left."""
        if self.on_keys:
            self.touch()
        self.on_keys = False
        plan, real = self._move_plan(x, y, size, slow)
        press_at = None
        if not real:
            move_dist = math.dist(plan[0][1:], (x, y))
            # Dwell starts at the last visible pixel change.
            end = round(x), round(y)
            while len(plan) > 2 and tuple(map(round, plan[-2][1:])) == end:
                plan.pop()
            if glide and move_dist >= SHORT_MOVE and size >= 14 and times == 1 and self.rng.random() < 0.15:
                for i in range(len(plan) - 2, 0, -1):
                    if math.dist(end, tuple(map(round, plan[i][1:]))) > 1.0 or plan[-1][0] - plan[i][0] > 0.025:
                        break
                    press_at = i
        self.follow(plan, press_at, **({"real": True} if real else {}))
        if press_at is None:
            self.wait(min(real["dwell"], 400) / 1000 if real else
                      self.rng.uniform(0.0, 0.02) if stayed else
                      pause_before_click(self.rng, self.speed["mouse"], self.mouse_habits))
            # As recorded, before the limits: a pile-up at a limit can be told from the hand's own pauses.
            self.note("click", **({"dwell": real["dwell"], "hold": real["hold"]} if real else {}))
        for i in range(times):
            if i and self.strokes:
                self.wait(self.strokes.again(self.rng))
            elif i:
                self.wait(0.08, 0.14)
            elapsed = 0
            if press_at is None or i:
                self.press()
            else:
                elapsed = plan[-1][0] - plan[press_at][0]
            hold = _clip(real["hold"] / 1000, 0.04, 0.2) if real else button_hold(self.rng, self.mouse_habits)
            time.sleep(max(0, hold - elapsed))
            self.release()
        self.released_at = self.now()
        self.wait(0.08, 0.18)  # the hand does not leave in the same instant

    def drag(self, x0, y0, x1, y1, size=40, keys=()):
        """keys: modifiers held from before the press until after the release."""
        self.move(x0, y0, size)
        for name in keys:
            self._key(self.vk[name])
            self.wait(0.04, 0.1)
        self.wait(pause_before_click(self.rng, self.speed["mouse"], self.mouse_habits))
        self.press()
        self.wait(0.06, 0.12)
        self.move(x1, y1, size, slow=1.7, care=5)  # with the button down people steer: a wide curve would select other lines
        self.wait(0.1, 0.2)
        self.release()
        for name in reversed(keys):
            self.wait(0.03, 0.08)
            self._key(self.vk[name], up=True)
        self.wait(0.08, 0.18)

    def scroll(self, notches):
        """Positive scrolls down."""
        self.on_keys = False
        self.note("scroll")
        for gap, n in (self.strokes.scroll if self.strokes else plan_scroll)(self.rng, notches):
            self.wait(gap)
            self.check()
            self._mouse(WHEEL, data=-120 if notches > 0 else 120)
        self.wait(0.3, 0.5)  # the page glides to a stop
        self.acted = self.now()

    # --- keyboard ---

    def _scan(self, ch):
        """Key code of a character on the US layout, plus 256 with Shift; -1 if it has no key."""
        return user32.VkKeyScanExW(ch, self.us)

    def _text(self, text):
        """Enter characters that have no key."""
        data = text.encode("utf-16-le")
        for i in range(0, len(data), 2):
            unit = int.from_bytes(data[i:i + 2], "little")
            for f in (KEY_UNICODE, KEY_UNICODE | KEY_UP):
                self._send(_Input(1, _Either(ki=_Key(0, unit, f, 0, TAG))))

    def hotkey(self, *names):
        """hotkey('ctrl', 's'): modifiers down first, up last."""
        vks = [self.vk.get(n) or self._scan(n) & 0xFF for n in names]
        self.check()
        self.note("keys")
        for vk in vks:
            self._key(vk)
            time.sleep(self.rng.uniform(0.04, 0.1))
        for vk in reversed(vks):
            time.sleep(self.rng.uniform(0.02, 0.06))
            self._key(vk, up=True)
        self.on_keys, self.acted = True, self.now()
        if {"ctrl", "r"} <= set(names):
            self.reloaded_at = self.acted

    def _typing_key(self, text, paste_code, fixes, knobs):
        return (text, bool(paste_code), tuple(fixes) if fixes is not None else None, tuple(sorted(knobs.items())))

    def _build_typing_plan(self, rng, text, paste_code, fixes, typing_habits, knobs):
        """Starts node once for many candidates: a short text seldom has the corrections asked for, and a start for
        each took seconds. Draws from rng only the seeds it looked at."""
        ahead, jobs = random.Random(), []
        ahead.setstate(rng.getstate())
        for i in range(400):
            own = typing_habits
            if own and fixes and i > 20:  # the flow wants fewer slips than this user makes
                own = {**own, **{k: own[k] * 0.9 ** (i - 20) for k in ("fixes", "redo")}}
            jobs.append((ahead.randrange(1 << 30), own, knobs))
        spare, drafts = None, []
        for i, (_, own, _) in enumerate(jobs):
            if i == len(drafts):
                drafts += draft_typing(text, jobs[i:i + (40 if fixes else 5)], paste_code)
            events = plan_typing(text, rng.randrange(1 << 30), paste_code, habits=own, draft=drafts[i], **knobs)
            n, needless = edits(events, text)
            if fixes:
                if not needless and fixes[0] <= n <= fixes[1]:
                    return events, n
            elif not needless:
                return events, n
            else:
                spare = spare or (events, n)
                if i >= 20:  # these knobs or habits nearly always retype: better that than no text
                    return spare
        raise RuntimeError(f"no plan with {fixes} corrections in 400 tries")

    def warm_type(self, text, paste_code=False, fixes=None, **knobs):
        """Pre-plan typing in a background thread so a matching type() call starts without Node latency."""
        knobs = {"wpm": self.speed["wpm"], **knobs}
        key = self._typing_key(text, paste_code, fixes, knobs)
        sub_rng = random.Random(self.rng.randrange(1 << 30))
        habits = dict(self.typing_habits) if self.typing_habits else None
        done, box = threading.Event(), {}

        def run():
            try:
                box["ok"] = self._build_typing_plan(sub_rng, text, paste_code, fixes, habits, knobs)
            except BaseException as exc:
                box["err"] = exc
            finally:
                done.set()

        t = threading.Thread(target=run, daemon=True)
        warm = getattr(self, "_warm", None)
        if warm is None:
            warm = self._warm = {}
        warm.setdefault(key, []).append((done, box, t))
        t.start()

    def type(self, text, paste_code=False, fixes=None, nudge=False, **knobs):
        """Type text at the speed setting (wpm=... overrides it). fixes=(lo, hi) picks a plan whose number of corrections is in that range.
        nudge=True adds a small pointer shift afterwards (off by default so keyboard-only steps stay still).
        The window must use the US layout (the recorder sets it)."""
        t_enter = time.perf_counter()
        knobs = {"wpm": self.speed["wpm"], **knobs}
        key = self._typing_key(text, paste_code, fixes, knobs)
        warm = getattr(self, "_warm", None)
        queued = warm.get(key) if warm else None
        if queued:
            done, box, _ = queued.pop(0)
            if not queued:
                warm.pop(key, None)
            done.wait()
            if "err" in box:
                raise box["err"]
            events, n = box["ok"]
        else:
            events, n = self._build_typing_plan(self.rng, text, paste_code, fixes, self.typing_habits, knobs)
        planned = time.perf_counter()
        span = sum(e["gap"] for e in events[1:])
        self.note("type", chars=len(text), keys=len(events), fixes=n, ms=round(span),
                  wpm=round((len(text) - 1) / 5 / (span / 60000)) if span else 0)
        # From the mouse to the keys the hand needs a moment, whatever was waited before.
        moved, first = getattr(self, "moved", None), None
        if not self.on_keys and moved is not None:
            first = moved + _clip(self.rng.lognormvariate(math.log(0.42), 0.38), 0.30, 1.10)
        saved = None
        if any(e["k"] == "paste" for e in events):
            saved = _clipboard()
        acts, said = self._strokes(events), self.log[-1]
        due = max(t_enter + (max(0, acts[0][0]) / 1000 if acts else 0), first or 0)
        try:
            began = self._play(acts, start_at=t_enter, not_before=first)
            if began is not None:
                # A dry run's clock runs fast, the planner does not: there these are real ms.
                real = 1000 / max(1, getattr(time, "times", 1))
                said.update(waited=round((planned - t_enter) * real), behind=round((began - due) * real))
                if first is not None:
                    said["first"] = round((began - moved) * 1000)
        finally:
            if saved is not None:
                _clipboard(saved)
        self.on_keys, self.acted = not (nudge and self.at), self.now()
        if nudge and self.at:
            # Optional return-to-mouse shift when the caller knows the hand leaves the keyboard.
            self.wait(0.12, 0.22)
            (x, y), turn, far = self.at, self.rng.uniform(0, 2 * math.pi), self.rng.uniform(4, 9)
            t0, span = time.perf_counter(), self.rng.uniform(0.22, 0.3)
            for i in range(1, 41):
                _sleep_until(t0 + span * i / 40)
                self.check()
                s = _ease(i / 40)
                to = round(x + far * math.cos(turn) * s), round(y + far * math.sin(turn) * s)
                if to != self.at:
                    self.put(*to)
            self.wait(0.03, 0.08)
        else:
            self.wait(0.10, 0.24)

    def _strokes(self, events):
        """Flatten events to [(ms, order, action, arg)] with Shift wrapped around capitals."""
        acts, t, shift_up = [], 0, None
        for i, e in enumerate(events):
            t += e["gap"]
            nxt = t + events[i + 1]["gap"] if i + 1 < len(events) else t + 10000
            if e["k"] == "paste":
                acts += [(t - min(1200, e["gap"] * 0.7), "clip", e["text"]), (t, "paste", None)]
                continue
            if e["k"] == "chunk":
                acts.append((t, "text", e["text"]))
                continue
            ch = {"back": "\b"}.get(e["k"]) or e["ch"]
            scan = -1 if ch in "\b\n" else self._scan(ch)
            vk = {"\b": self.vk["back"], "\n": self.vk["enter"]}.get(ch, scan & 0xFF)
            if ch not in "\b\n" and (scan == -1 or scan >> 8 not in (0, 1)):
                acts.append((t, "text", ch))
                continue
            acts += [(t, "down", vk), (t + e["hold"], "up", vk)]
            # Shift stays down across a run of capitals and is up before the next plain key.
            if scan != -1 and scan >> 8 == 1:
                if shift_up is None:
                    acts.append((t - min(e["gap"] * 0.55, self.rng.uniform(45, 110)), "down", self.vk["shift"]))
                shift_up = min(t + e["hold"] * self.rng.uniform(0.75, 1.15), nxt - 12)
                after = events[i + 1].get("ch", "") if i + 1 < len(events) else ""
                s = self._scan(after) if after and after != "\n" else 0
                if s == -1 or s >> 8 != 1:
                    acts.append((max(t + 8, shift_up), "up", self.vk["shift"]))
                    shift_up = None
        return sorted(acts, key=lambda a: a[0])

    def _play(self, acts, start_at=None, not_before=None):
        """not_before: the earliest time of the first key. Returns when that came."""
        began = None
        self.check()
        lead = acts[0][0] if acts else 0
        now = time.perf_counter()
        if start_at is not None and lead > 0:
            # Absorb planner startup latency into the initial lead-in without compressing inter-key gaps.
            start = max(start_at, now - lead / 1000)
        else:
            start = now - min(0, lead) / 1000
        if not_before is not None:
            start = max(start, not_before - lead / 1000)
        for ms, act, arg in acts:
            due = start + ms / 1000
            while due - time.perf_counter() > 0.06:
                self.check()
                time.sleep(0.04)
            _sleep_until(due)
            began = time.perf_counter() if began is None else began
            self.check()
            if act == "down":
                if arg in self.down:  # same key again: let it go first
                    self._key(arg, up=True)
                self._key(arg)
            elif act == "up":
                if arg in self.down:
                    self._key(arg, up=True)
            elif act == "clip":
                _clipboard(arg)
            elif act == "paste":
                self.hotkey("ctrl", "v")
            else:
                self._text(arg)
        return began


def _clipboard(text=None):
    """Read the clipboard text, or replace it."""
    if not WINDOWS:
        cmd = ["xclip", "-selection", "clipboard", *(["-o"] if text is None else [])]
        # xclip stays behind to serve the text; with a pipe on stdout this call would wait for it.
        return subprocess.run(cmd, input=text, stdout=subprocess.PIPE if text is None else subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, text=True, encoding="utf-8").stdout
    if text is None:
        cmd, data = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; [Console]::Write((Get-Clipboard -Raw))", None
    else:
        cmd, data = "[Console]::InputEncoding=[Text.Encoding]::UTF8; Set-Clipboard -Value ([Console]::In.ReadToEnd())", text
    return subprocess.run(["pwsh", "-NoProfile", "-Command", cmd], input=data, capture_output=True,
                          text=True, encoding="utf-8", check=True).stdout
