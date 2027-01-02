"""Playing recorded strokes. Invented ones only, never a real folder."""
import gzip
import json
import math
import os
import random
import statistics
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/real-recording/skills/real-recording/scripts"))
import human_input as hi
import qc
import record
import strokes

LEFT, UP = 1, 2


def line(dx, dy, n=30, bend=0.1):
    """[[ms, x, y], ...] of an uneven curve."""
    out = []
    for i in range(n + 1):
        s = (i / n) ** 0.6
        off = bend * math.sin(math.pi * s)
        out.append([i * 8, round(dx * s - dy * off), round(dy * s + dx * off)])
    return out


def library(folder, clicks=260, **more):
    rng = random.Random(5)
    click = []
    for _ in range(clicks):
        far, way = 60 * 20 ** rng.random(), rng.uniform(-math.pi, math.pi)
        click.append({"p": line(far * math.cos(way), far * math.sin(way), rng.randint(20, 70)), "dwell": 50, "hold": 80})
    free = [{"p": line(rng.uniform(25, 90), rng.uniform(-60, 60), 20)} for _ in range(60)]
    micro = [{"p": line(far * math.cos(way), far * math.sin(way), 14)}
             for far, way in ((rng.uniform(4, 13), rng.uniform(-math.pi, math.pi)) for _ in range(80))]
    path = Path(folder) / strokes.NAME
    path.write_bytes(gzip.compress(json.dumps({"id": "test", "click": click, "free": free, "micro": micro, "wheel": [[0, 20, 30], [400, 15]], "double": [70] * 12, **more}).encode()))
    return path


def recording(home, clicks=strokes.ENOUGH + 60):
    """Write a segment as the recorder would, of an invented hand."""
    import learn_log as ll
    rng, rows = random.Random(3), ["{}", "@1 mouse"]
    for _ in range(clicks):
        last, way, far = 0, rng.uniform(-math.pi, math.pi), 40 * 30 ** rng.random()
        for ms, x, y in line(far * math.cos(way), far * math.sin(way), rng.randint(20, 60)):
            rows.append(f"{ms - last or 400},{900 + x},{500 + y},1")
            last = ms
        at = rows[-1].split(",")[1:3]
        rows += [f"50,{at[0]},{at[1]},1,{LEFT},0", f"80,{at[0]},{at[1]},1,{UP},0"]
    return ll.store(home, "seg-20260101T000000Z", "\n".join(rows) + "\n")


class CutTest(unittest.TestCase):
    def rows(self, points, press=True):
        """A move, a rest of 60 ms and a click of 80 ms."""
        out, t = [], 0
        for ms, x, y in points:
            out.append((ms - t, 500 + x, 400 + y, 1, 0, 0))
            t = ms
        x, y = out[-1][1:3]
        return out + ([(60, x, y, 1, LEFT, 0), (80, x, y, 1, UP, 0)] if press else [])

    def test_a_click_keeps_its_way_and_times_but_no_place(self):
        got = strokes.cut(self.rows(line(300, 90)))
        (s,) = got["click"]
        self.assertEqual((s["dwell"], s["hold"]), (60, 80))
        self.assertEqual(s["p"][0], [0, 0, 0])
        self.assertEqual(s["p"][-1][1:], [300, 90])
        self.assertEqual(got["free"], [])

    def test_a_move_without_a_click_is_free(self):
        for rest in 400, 5000:
            got = strokes.cut(self.rows(line(300, 90), press=False) + [(rest, 801, 490, 1, 0, 0)])
            self.assertEqual((len(got["click"]), len(got["free"])), (0, 1), rest)

    def test_drag_and_left_out_input_give_nothing(self):
        move = self.rows(line(300, 90), press=False)
        drag = move + [(50, 800, 490, 1, LEFT, 0), (90, 900, 490, 1, 0, 0), (90, 900, 490, 1, UP, 0)]
        self.assertEqual(strokes.cut(drag)["click"], [])
        cut = self.rows(line(300, 90))
        cut[-2] = (None, *cut[-2][1:])
        self.assertEqual(strokes.cut(cut)["click"], [])

    def test_small_shifts_have_a_pool_of_their_own(self):
        for far, pool in (2, None), (5, "micro"), (14, "micro"), (17, None), (40, "free"):
            for rest in 400, 5000:
                got = strokes.cut(self.rows(line(far, 0, 12, 0), press=False) + [(rest, 501 + far, 400, 1, 0, 0)])
                self.assertEqual([k for k in ("click", "free", "micro") if got[k]], [pool] if pool else [], (far, rest))
        # The last touch of a longer move is no resting hand, and aiming before a click is none either.
        tail = self.rows(line(300, 0), press=False) + [(200 if i == 0 else 8, 801 + i, 400, 1, 0, 0) for i in range(8)]
        self.assertEqual(strokes.cut(tail + [(400, 900, 400, 1, 0, 0)])["micro"], [])
        self.assertEqual(strokes.cut(self.rows(line(8, 0, 12, 0)))["micro"], [])

    def test_double_click_and_wheel(self):
        rows = self.rows(line(300, 90)) + [(70, 800, 490, 1, LEFT, 0), (80, 800, 490, 1, UP, 0)]
        rows += [(gap, 800, 490, 1, 0x400, 120) for gap in (3500, 20, 25, 600, 18)]
        got = strokes.cut(rows)
        self.assertEqual(got["double"], [70])
        self.assertEqual(got["wheel"], [[0, 20, 25], [600, 18]])


class PlayTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.own = strokes.Strokes(library(self.tmp.name))

    def test_ends_on_the_target_inside_the_screen_and_not_twice_the_same(self):
        rng, box, seen = random.Random(1), (0, 0, 1920, 1080), set()
        x, y = 960, 540
        for _ in range(40):
            to = rng.uniform(30, 1890), rng.uniform(30, 1050)
            got = self.own.move(rng, x, y, *to, box)
            if not got:
                continue
            plan, stroke = got
            self.assertEqual(plan[0], (0, x, y))
            self.assertAlmostEqual(math.dist(plan[-1][1:], to), 0)
            self.assertTrue(all(0 <= a < 1920 and 0 <= b < 1080 for _, a, b in plan))
            self.assertNotIn(id(stroke), seen)
            seen.add(id(stroke))
            x, y = to
        self.assertGreater(len(seen), 30)

    def test_a_target_near_the_bottom_is_not_overshot_onto_the_edge(self):
        box, edge = (0, 0, 1920, 1080), 1080 - strokes.FLOOR
        dips = lambda depth: {"p": [[0, 0, 0], [80, 60, 200], [160, 90, 300 + depth], [240, 100, 300]], "dwell": 50, "hold": 80}

        def lowest(own, y0, y1, seed):
            own.used.clear()
            got = own.move(random.Random(seed), 500, y0, 600, y1, box)
            return got and max(y for _, _, y in got[0])

        own = strokes.Strokes(library(self.tmp.name, click=[dips(25 if i % 2 else 5) for i in range(260)]))
        self.assertTrue(all(lowest(own, 750, 1050, seed) < edge for seed in range(30)))
        # Nothing else is alike: the old rule, the screen itself, is what is left.
        deep = strokes.Strokes(library(self.tmp.name, click=[dips(25) for _ in range(260)]))
        self.assertEqual(lowest(deep, 750, 1050, 1), 1075)
        self.assertEqual(len(deep.used), 1)
        # A target on the edge itself may be reached by any of them.
        self.assertTrue(any(lowest(own, 770, 1070, seed) >= edge for seed in range(30)))

    def test_a_click_notes_the_recorded_pause_and_hold(self):
        hand = hi.Hand(3, hi.ME, None, library(self.tmp.name, click=[
            {"p": line(400, 200), "dwell": 900, "hold": 300} for _ in range(260)]))
        hand.put = lambda x, y: setattr(hand, "at", (round(x), round(y)))
        hand.check, hand.at = lambda: None, (100, 100)
        hand.press = hand.release = lambda: None
        waits = []
        hand.wait = lambda lo, hi_v=None: waits.append(lo)
        with mock.patch.object(hi.time, "sleep", lambda s: None):
            hand.click(500, 300)
        self.assertEqual([(a["dwell"], a["hold"]) for a in hand.log if a["k"] == "click"], [(900, 300)])
        self.assertEqual(waits[0], 0.4)

    def test_the_same_seed_plays_the_same(self):
        plans = [strokes.Strokes(library(self.tmp.name)).move(random.Random(4), 0, 0, 400, 100)[0] for _ in range(2)]
        self.assertEqual(*plans)

    def test_fit_turns_when_the_way_is_another(self):
        for to in ((300, 90), (-300, 90), (0, -500)):
            out = strokes.fit(line(300, 90), (1, 1), *to)
            self.assertAlmostEqual(math.dist(out[-1][1:], to), 0)

    def test_a_fidget_is_small_unless_asked_and_a_refused_one_stays(self):
        rng, box = random.Random(3), (0, 0, 1920, 1080)
        self.assertIsNone(self.own.fidget(rng, 500, 400, box, allowed=lambda plan: False))
        self.assertEqual(self.own.used, set())
        far = [math.dist((500, 400), self.own.fidget(rng, 500, 400, box)[-1][1:]) for _ in range(40)]
        self.assertTrue(all(3 <= f <= 14 for f in far), far)
        self.assertEqual(len(self.own.used), 40)
        wide = self.own.fidget(rng, 500, 400, box, reach=(20, 60))
        self.assertTrue(20 <= math.dist((500, 400), wide[-1][1:]) <= 60)
        self.assertIsNone(self.own.fidget(rng, 500, 400, box, within=0.05))
        old = strokes.Strokes(library(self.tmp.name, micro=[]))
        self.assertIsNone(old.fidget(rng, 500, 400, box))  # never a longer one in its place

    def test_scroll_gives_every_notch(self):
        for n in (1, 4, -9):
            self.assertEqual(len(self.own.scroll(random.Random(2), n)), abs(n))

    def test_a_small_log_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "only 20 recorded clicks"):
            strokes.Strokes(library(self.tmp.name, clicks=20))

    def test_recorded_strokes_are_not_judged_as_plans(self):
        same = [{"k": "move", "px": 400, "ms": 500, "corrections": 2} for _ in range(4)]
        self.assertTrue(qc.failed(qc.plan_checks(same)))
        self.assertFalse(qc.failed(qc.plan_checks([{**a, "real": True} for a in same])))


class FindTest(unittest.TestCase):
    def test_made_from_the_recordings_and_gone_with_them(self):
        """The whole way: a recorded segment, the strokes from it, `forget`."""
        import habits
        import learn
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, REALREC_DATA=tmp):
            home = habits.folder()
            self.assertIsNone(strokes.find())
            home.mkdir(parents=True)
            recording(home)
            path = strokes.find()
            self.assertEqual(path, home / strokes.NAME)
            self.assertGreaterEqual(len(strokes.Strokes(path).click), strokes.ENOUGH)
            self.assertEqual(learn.clean(home, learn.RECORDED), 2)
            self.assertIsNone(strokes.find())


class HandTest(unittest.TestCase):
    def test_me_plays_strokes_and_the_preset_does_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = library(tmp)
            mine, plain = hi.Hand(3, hi.ME, None, path), hi.Hand(3, "fast", None, path)
        self.assertIsNone(plain.strokes)
        for hand in mine, plain:
            put = []
            hand.put = lambda x, y: (put.append((x, y)), setattr(hand, "at", (round(x), round(y))))
            hand.check, hand.at = lambda: None, (100, 100)
            hand.move(500, 300)
            self.assertLess(math.dist(put[-1], (500, 300)), 1)  # whole pixels
            self.assertEqual(hand.log[-1].get("real", False), hand is mine)


class RestTest(unittest.TestCase):
    """What the pointer does between the strokes, with --speed me."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path, self.clock, self.plans = library(tmp.name), [0.0], []

    def ui(self, seed, bare=False):
        clock, plans = self.clock, self.plans
        hand = SimpleNamespace(rng=random.Random(seed), at=(600, 400), bounds=(0, 0, 1920, 1080), moved=0.0, on_keys=False,
                               strokes=strokes.Strokes(self.path), now=lambda: clock[0])
        hand.wait = lambda lo, hi_v=None: clock.__setitem__(0, clock[0] + (lo if hi_v is None else hand.rng.uniform(lo, hi_v)))

        def follow(plan, **how):
            plans.append((clock[0], plan, how))
            clock[0] += plan[-1][0]
        hand.follow = follow
        page = mock.Mock()
        page.evaluate.side_effect = lambda js, arg=None: ("blank" if bare else "") if js == record.BLANK_JS else True
        return record.Ui(hand, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)

    def test_a_read_takes_its_time_and_shifts_now_and_then(self):
        shifted, lengths = 0, []
        for seed in range(400):
            ui, start, n = self.ui(seed), self.clock[0], len(self.plans)
            ui.read(0.65, 1.1)
            took = self.clock[0] - start
            self.assertTrue(0.65 <= took <= 1.1 + 1e-6, took)
            for at, plan, how in self.plans[n:]:
                shifted += 1
                lengths.append(math.dist(plan[0][1:], plan[-1][1:]))
                self.assertEqual(how, {"real": True, "rest": True})
                self.assertGreaterEqual(self.clock[0] - at - plan[-1][0], 0.15 - 1e-6)  # lies still at the end
        self.assertTrue(0.22 <= shifted / 400 <= 0.38, shifted)
        self.assertTrue(all(3 <= f <= 14 for f in lengths))

    def test_a_short_read_a_hover_and_a_still_one_do_not_shift(self):
        for seed in range(150):
            for how in dict(lo=0.18, hi=0.42), dict(lo=1, hi=2, reposition=False), dict(lo=1, hi=2, drift=False):
                start = self.clock[0]
                self.ui(seed).read(**how)
                self.assertTrue(how["lo"] <= self.clock[0] - start <= how["hi"] + 1e-6)
        ui = self.ui(1)
        ui._drift_free = self.clock[0] + 999  # one has just been made
        for _ in range(60):
            ui.read(1, 2)
        self.assertEqual(self.plans, [])

    def test_a_change_of_grip_needs_bare_page_and_a_long_pause(self):
        def far(bare, lo, hi_v):
            self.plans.clear()
            for seed in range(200):
                self.ui(seed, bare).read(lo, hi_v)
            return [math.dist(p[0][1:], p[-1][1:]) for _, p, _ in self.plans]

        self.assertTrue(all(f <= 14 for f in far(False, 1.3, 2)))
        self.assertTrue(all(f <= 14 for f in far(True, 0.7, 1.2)))
        wide = far(True, 1.3, 2)
        self.assertTrue(wide and all(20 <= f <= 60 for f in wide), wide)

    def test_waiting_uses_small_shifts(self):
        ui, end = self.ui(2), 6.0
        with mock.patch.object(record.time, "perf_counter", lambda: self.clock[0]):
            ui.wait_until(lambda: self.clock[0] >= end, timeout=10, settle=(0.1, 0.1))
        self.assertTrue(self.plans)
        self.assertTrue(all(math.dist(p[0][1:], p[-1][1:]) <= 14 for _, p, _ in self.plans))
        gaps = [b[0] - a[0] - a[1][-1][0] for a, b in zip(self.plans, self.plans[1:])]
        self.assertTrue(all(g >= 0.4 - 1e-6 for g in gaps), gaps)

    def wait(self, ui, seconds):
        start = self.clock[0]
        with mock.patch.object(record.time, "perf_counter", lambda: self.clock[0]):
            ui.wait_until(lambda: self.clock[0] >= start + seconds, settle=(0.1, 0.1))

    def test_a_wait_shifts_late_and_seldom_and_not_over_a_page_being_rebuilt(self):
        first = []
        for seed in range(200):
            ui, start, n = self.ui(seed), self.clock[0], len(self.plans)
            self.wait(ui, 1.5)
            first += [at - start for at, _, _ in self.plans[n:n + 1]]
        self.assertGreaterEqual(min(first), 0.65)
        self.assertTrue(0.25 <= len(first) / 200 <= 0.60, len(first))
        self.plans.clear()
        for seed in range(60):
            ui = self.ui(seed)
            ui.page.evaluate.side_effect = lambda js, arg=None: "loading" if arg is None else True
            self.wait(ui, 3)
            ui = self.ui(seed)
            ui.oy = 500  # the pointer is on the browser's own controls
            self.wait(ui, 3)
        self.assertEqual(self.plans, [])

    def clicked(self, seed, ago=0.13):
        ui = self.ui(seed)
        ui.hand.moved = self.clock[0]
        self.clock[0] += 0.08
        ui.hand.released_at = self.clock[0]
        self.clock[0] += ago
        return ui

    def test_a_pause_after_a_click_is_drawn_once(self):
        """Counted from the release or the page's answer: what was waited since is part of it."""
        familiar = []
        for seed in range(600):
            ui = self.clicked(seed)
            self.wait(ui, 0.3)
            ready = self.clock[0] - 0.1
            self.wait(ui, 0)  # true at the first look: no new pause
            ui.read(0.18, 0.42)
            familiar.append(self.clock[0] - ready)
        self.assertEqual(self.plans, [])
        # 0.1 s each of settling is a floor.
        self.assertTrue(0.2 - 1e-6 <= min(familiar) and max(familiar) <= 0.9 + 0.06, (min(familiar), max(familiar)))
        self.assertTrue(0.35 <= statistics.median(familiar) <= 0.43, statistics.median(familiar))
        self.assertTrue(0.2 <= statistics.mean(f < 0.3 for f in familiar) <= 0.45)
        quick = []
        for seed in range(600):
            ui = self.clicked(seed, ago=0.08)
            released = ui.hand.released_at
            ui.read(0.18, 0.42)
            quick.append(self.clock[0] - released)
        self.assertGreaterEqual(min(quick), 0.22 - 1e-6)  # never off before the new content was seen
        self.assertLess(sum(q < 0.221 for q in quick), 12)  # and not all at that value
        self.assertTrue(0.35 <= statistics.median(quick) <= 0.42, statistics.median(quick))
        self.assertLessEqual(max(quick), 0.9 + 1e-6)
        self.assertLess(sum(q > 0.88 for q in quick), 12)  # drawn again, not cut off at the longest
        for seed in range(100):
            ui = self.clicked(seed)
            released = ui.hand.released_at
            ui.read(0.85, 1.35)
            self.assertTrue(0.85 - 1e-6 <= self.clock[0] - released <= 1.35 + 1e-6)
            start = self.clock[0]  # a second read has nothing left to count from
            ui.read(0.5, 0.6)
            self.assertTrue(0.5 - 1e-6 <= self.clock[0] - start <= 0.6 + 1e-6)

    def test_what_is_done_after_the_click_ends_its_pause(self):
        for what in "moved", "acted", "on_keys":
            for seed in range(40):
                ui = self.clicked(seed, ago=2.0)
                setattr(ui.hand, what, True if what == "on_keys" else self.clock[0])
                start = self.clock[0]
                ui.read(0.2, 0.4)
                self.assertTrue(0.2 - 1e-6 <= self.clock[0] - start <= 0.4 + 1e-6, what)

    def test_the_hand_notes_when_it_let_go_and_when_it_last_acted(self):
        hand, clock = hi.Hand(4, hi.ME, None, self.path), self.clock
        hand.at, hand.check, hand.press, hand.release = (100, 100), lambda: None, lambda: None, lambda: None
        hand._mouse = hand._key = lambda *a, **kw: None
        hand.now = lambda: clock[0]
        hand.wait = lambda lo, hi_v=None: clock.__setitem__(0, clock[0] + lo)
        hand.follow = lambda plan, *a, **kw: None
        with mock.patch.object(hi.time, "sleep", lambda s: None):
            hand.click(500, 300)
            self.assertAlmostEqual(clock[0] - hand.released_at, 0.08)
            hand.scroll(3)
            self.assertEqual(hand.acted, clock[0])
            clock[0] += 1
            hand.hotkey("ctrl", "back")
            self.assertEqual(hand.acted, clock[0])

    def test_the_touch_after_the_keys_is_a_recorded_shift(self):
        hand = hi.Hand(4, hi.ME, None, self.path)
        plans, waits = [], []
        hand.at, hand.bounds = (600, 400), (0, 0, 1920, 1080)
        hand.wait, hand.follow = lambda lo, hi_v=None: waits.append((lo, hi_v)), lambda plan, **how: plans.append((plan, how))
        for _ in range(60):
            hand.on_keys = True
            hand.touch(lambda plan: True)
            self.assertFalse(hand.on_keys)
        self.assertTrue(30 <= len(plans) <= 52, len(plans))  # three in ten only pause
        self.assertTrue(all(how == {"real": True} and 3 <= math.dist(p[0][1:], p[-1][1:]) <= 14 for p, how in plans))
        self.assertEqual(len(waits), 60 + len(plans))  # and the hand settles after each
        # Without small strokes the planned nudge takes over.
        hand.strokes.micro, plans[:] = [], []
        for _ in range(60):
            hand.touch(lambda plan: True)
        self.assertTrue(plans and all(not how and 3 <= math.dist(p[0][1:], p[-1][1:]) <= 10 for p, how in plans))


if __name__ == "__main__":
    unittest.main()
