"""Judge a take from numbers: every rule that decides whether a clip is good enough. No pictures, no packages.

Each check gives (name, ok, kind, what to say). kind: "take" is bad luck, another take helps; "flow" needs an edit.
"""
import statistics

LENGTH = 5, 60       # s
FROZEN = 6.0         # s in which nothing but a resting pointer changes
LEAD = 0.4           # s of video before the flow's clock starts (record_x11.LEAD)
HOLD = 0.8           # s the last change stays on screen
GAP = 60             # ms between two grabs of which the second shows something new
RESTLESS = 0.25      # share of the tenths of each second with something new from which a page counts as always moving
POINTER = 150        # changed pixels of a 480x270 picture: more than a moved pointer
LATE = 40            # ms an input event came after its plan
FIRST_KEY = 150      # ms the first key of a text came after the hand was ready for it
IDLE = 2.5           # s from the moment the flow calls a page ready to the next input
LONG = 650           # px from end to end from which the speed of a move is judged frame by frame
JITTER = 0.08        # rms of the part of the speed that flips between frames, over its peak; planned moves stay near 0.05
SPIKE_FROM = 250     # px from end to end from which single frames are judged
SPIKE = 0.20         # one frame's speed against the mean of its neighbours, over the peak, where fast
BUSY = "no repeated frames", "even capture", "input on time", "steady strokes"  # failures of a machine that did not keep up


def jitter(move):
    """How much the speed of [(seconds, x, y), ...], one point a frame, goes up and down from frame to frame:
    the rms of what a 1-4-6-4-1 smoothing takes away, over the peak. A hand has inertia; uneven sampling has not."""
    v = [((b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2) ** 0.5 for a, b in zip(move, move[1:])]
    live = [i for i, s in enumerate(v) if s]
    if not live:
        return 0.0
    v = v[live[0]:live[-1] + 1]
    wide = [v[0], v[0], *v, v[-1], v[-1]]
    off = [s - (wide[i] + 4 * wide[i + 1] + 6 * wide[i + 2] + 4 * wide[i + 3] + wide[i + 4]) / 16 for i, s in enumerate(v)]
    return (sum(d * d for d in off) / len(off)) ** 0.5 / max(v)


def spike(move):
    """The largest jump of one frame's speed away from the mean of its two neighbours, over the peak, in frames
    faster than 40% of it. jitter() averages over the whole move, so a single such frame hides in it."""
    v = [((b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2) ** 0.5 for a, b in zip(move, move[1:])]
    live = [i for i, s in enumerate(v) if s]
    if not live:
        return 0.0
    v = v[live[0]:live[-1] + 1]
    top = max(v)
    return max((abs(b - (a + c) / 2) for a, b, c in zip(v, v[1:], v[2:]) if b > 0.4 * top), default=0.0) / top


def moves_of(actions):
    return [a for a in actions if a["k"] == "move" and a.get("px", 0) >= 120]


def alike(moves):
    """Three or more moves that all take the same time and the same corrections look like a machine."""
    if len(moves) < 3:
        return False
    ms = [m["ms"] for m in moves]
    return len({m["corrections"] for m in moves}) == 1 and (max(ms) - min(ms)) / statistics.mean(ms) < 0.10


def nervous(moves):
    """Two corrections in most moves look unsure."""
    return len(moves) >= 3 and sum(m["corrections"] >= 2 for m in moves) / len(moves) > 0.6


def plan_checks(actions):
    """What the seed alone decides: known after the dry run, before anything is recorded."""
    m = [a for a in moves_of(actions) if not a.get("real")]  # a recorded stroke is a person's as it is
    return [("moves differ", not alike(m), "take", "the moves are too alike"),
            ("moves calm", not nervous(m), "take", "two corrections in most moves")]


def typing_checks(actions):
    """A hand that lies over the keys and does nothing: the typing plan was not ready. Known after the dry run too."""
    late = max((a.get("behind", 0) for a in actions if a["k"] == "type"), default=0)
    return [("first key on time", late <= FIRST_KEY, "take",
             f"the first key of a text came {late} ms late: call ui.warm_type() with the same arguments earlier in the flow")]


def idle(actions):
    """(longest wait from a ui.ready() to the next input, when it starts). A small shift of a resting hand is no input.
    A page that is drawn but still loading, and a script that waits for the load, pass "not frozen": the tab's spinner turns."""
    used = [a["t"] for a in actions if a["k"] in ("click", "type", "keys", "scroll") or a["k"] == "move" and a.get("px", 0) >= 15]
    waits = [(min(t for t in used if t >= a["t"]) - a["t"], a["t"] + LEAD) for a in actions
             if a["k"] == "ready" and any(t >= a["t"] for t in used)]
    return max(waits, default=(0.0, 0.0))


def still(changes, seconds, actions=()):
    """(longest stretch without a change, when it starts). A small change counts only during an action: a resting hand drifts."""
    busy = [(a["t"] + LEAD - 0.1, a["t"] + LEAD + a.get("ms", 0) / 1000 + 1) for a in actions]
    at = [0.0, *(t for t, n in changes if n > POINTER or any(a <= t <= b for a, b in busy)), seconds]
    return max((b - a, a) for a, b in zip(at, at[1:]))


def restless(changes, seconds):
    """Whether something on the page always moves: in every second of the last LENGTH[0] s. Loading comes in bursts, 3 s at
    most in nine real clips of dashboards, and would pass for an animation by its share of a short clip. An animation
    may start late, so the time before does not count.
    Summed over tenths of a second: the smoother an animation is drawn, the less changes from one frame to the next, so
    single frames of a slowed take stay under POINTER. Twice that, as a pointer that crosses the screen adds up too."""
    sums = {}
    for t, n in changes:
        sums[int(t * 10)] = sums.get(int(t * 10), 0) + n
    end = int(seconds * 10)
    return all(sum(sums.get(k, 0) > 2 * POINTER for k in range(at, at + 10)) > RESTLESS * 10
               for at in range(max(0, end - int(LENGTH[0] * 10)), max(1, end - 9)))


def judge(facts, actions, marks, expected_marks, windows=()):
    """facts: from finish.finish(). windows: titles that came up beside the program's own."""
    waited, ready = idle(actions)
    actions = [a for a in actions if a["k"] not in ("ready", "keys", "scroll")]  # only idle() needs these
    repeats = sum(n for _, n in facts["repeats"])
    seen = 1 - facts["unseen"] / facts["moving"] if facts["moving"] else 0
    frozen, since = still(facts["changes"], facts["seconds"], actions)
    big = [t for t, n in facts["changes"] if n > POINTER]
    last = big[-1] if big else 0
    if restless(facts["changes"], facts["seconds"]):  # an animation never ends: what stays is the state after the last action
        # A hand that shifts while the viewer reads does nothing to the page.
        last = max((a["t"] + LEAD + a.get("ms", 0) / 1000 for a in actions if not a.get("rest")), default=0)
    late = max((a.get("late", 0) for a in actions), default=0)
    names = [n for n, _ in marks]
    # A recorded stroke is a person's as it is, jerks and all.
    rough = [] if any(a.get("real") for a in actions) else sorted(
        [(t, j) for t, j in facts.get("jitter", []) if j > JITTER]
        + [(t, j) for t, j in facts.get("spike", []) if j > SPIKE])
    return [
        ("no black picture", not facts["black"], "take", f"{facts['black']} black or empty frames"),
        ("no repeated frames", not repeats, "take", f"{repeats} repeated frames in fast strokes at " + ", ".join(f"{t} s" for t, _ in facts["repeats"])),
        ("even capture", facts["grab"]["lost"] <= GAP, "take", f"the capture stood still for {facts['grab']['lost']} ms while the picture changed"),
        ("input on time", late <= LATE, "take", f"input came {late} ms late: the machine was busy"),
        ("steady strokes", not rough, "take", "the speed of long moves jumps from frame to frame at "
         + ", ".join(f"{t} s ({j:.3f})" for t, j in rough)),
        ("pointer found", facts["moving"] > 0 and seen >= 0.8, "take", f"the pointer is visible in {seen:.0%} of the frames in which it moves"),
        ("length", LENGTH[0] <= facts["seconds"] <= LENGTH[1], "flow", f"the clip is {facts['seconds']} s long, not {LENGTH[0]}-{LENGTH[1]} s"),
        ("not frozen", frozen <= FROZEN, "flow", f"nothing but the pointer changes for {frozen:.1f} s from {since:.1f} s on: cut or shorten that wait"),
        ("no idle wait", waited <= IDLE, "take", f"the page is ready at {ready:.1f} s and the hand does nothing for {waited:.1f} s: wait for what the next step needs, not for the page's load event"),
        ("something happens", bool(big), "flow", "nothing but the pointer changes"),
        ("result stays", not big or facts["seconds"] - last >= HOLD, "flow", "the last change is on screen too briefly: end with ui.read(1.4, 1.9)"),
        ("marks", names == list(expected_marks) and all(0 <= t <= facts["seconds"] for _, t in marks), "flow",
         f"marks {names} differ from the dry run's {list(expected_marks)}"),
        ("no other window", not windows, "flow", f"another window came up: {', '.join(windows)}; name it in WINDOWS if it belongs to the story"),
        *typing_checks(actions),
        *plan_checks(actions)]


def failed(checks):
    return [c for c in checks if not c[1]]


def best(takes):
    """Index of the take to keep: fewest failed checks, then fewest repeated frames, then the earliest."""
    return min(range(len(takes)), key=lambda i: (len(failed(takes[i]["checks"])), takes[i]["repeats"], i))
