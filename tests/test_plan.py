"""Same seed, same plan: a changed hash means a changed look, which needs somebody's eye, not a new hash."""
import hashlib
import json
import math
import random
import shutil
import statistics
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/real-recording/skills/real-recording/scripts"))
import human_input as hi
import record


def digest(value):
    return hashlib.sha256(json.dumps(value).encode()).hexdigest()[:16]


def motion(seed):
    rng = random.Random(seed)
    moves = [hi.plan_move(rng, 100, 100, 100 + dx, 100 + dy, size, scale, 1.0, loose)
             for dx, dy in ((40, 10), (300, -60), (900, 500), (-1200, 80)) for size in (14, 60) for scale in (1.0, 0.8) for loose in (False, True)]
    return [[[round(v, 3) for v in p] for p in m] for m in moves], [hi.plan_scroll(rng, n) for n in (1, 5, -12)], [
        round(hi.pause_before_click(rng), 5), round(hi.button_hold(rng), 5)]


class PlanTest(unittest.TestCase):
    def test_motion_is_the_accepted_one(self):
        self.assertEqual(digest(motion(7)), "6c37634b870fd5e6")

    def test_seeds_differ(self):
        self.assertNotEqual(digest(motion(7)), digest(motion(8)))

    def test_braking_and_cadence(self):
        rng = random.Random(7)
        shapes = []
        for _ in range(600):
            plan = hi.plan_move(rng, 0, 0, rng.uniform(350, 700), 0)
            shapes.append(hi.shape(plan))
            for a, b in zip(plan, plan[1:-1]):
                self.assertAlmostEqual(b[0] - a[0], 1 / 120)
            changes = [b[0] for a, b in zip(plan, plan[1:])
                       if tuple(map(round, a[1:])) != tuple(map(round, b[1:]))]
            self.assertLess(max(b - a for a, b in zip(changes, changes[1:])), 0.3)
        self.assertTrue(0.80 <= statistics.mean(m["corrections"] > 0 for m in shapes) <= 0.95)
        self.assertTrue(8 <= statistics.median(m["peak_at"] for m in shapes) <= 22)

    def test_long_moves(self):
        past = crossed = 0
        correlations = []
        for seed in range(600):
            plan = hi.plan_move(random.Random(seed), 0, 100, 500, 100)
            self.assertEqual(plan[-1][1:], (500, 100))
            past += 502.9 <= max(x for _, x, y in plan) <= 514
            ys = [y for _, x, y in plan]
            crossed += min(ys) < 99 and max(ys) > 101
            points = [p[1:] for p in plan[:-1:2]]
            steps = [math.dist(a, b) for a, b in zip(points, points[1:])]
            residual = [steps[i] - statistics.mean(steps[i - 2:i + 3]) for i in range(2, len(steps) - 2)]
            correlations.append(statistics.correlation(residual[:-1], residual[1:]))
        self.assertTrue(25 <= past <= 90)
        self.assertTrue(45 <= crossed <= 190)
        self.assertGreater(statistics.median(correlations), 0)
        seed = next(s for s in range(200) if max(x for _, x, y in hi.plan_move(random.Random(s), 0, 100, 500, 100)) > 502.9)
        edge = hi.plan_move(random.Random(seed), 0, 100, 500, 100, bounds=(0, 0, 503, 200))
        self.assertTrue(502 < max(x for _, x, y in edge) < 503)
        self.assertEqual(edge[-1][1:], (500, 100))

    def test_text_aim(self):
        hand = mock.Mock(rng=random.Random(5))
        ui = record.Ui(hand, None, mock.Mock(left=0, top=0), None)
        for seed in range(100):
            hand.rng.seed(seed)
            ui.click((10, 10, 400, 30), text=True)
            self.assertTrue(42 <= hand.click.call_args.args[0] <= 138)
            hand.rng.seed(seed)
            narrow = ui.aim((10, 10, 130, 30), text=True)
            hand.rng.seed(seed)
            self.assertEqual(narrow, ui.aim((10, 10, 130, 30)))

    def test_press_on_last_pixels(self):
        hand = object.__new__(hi.Hand)
        hand.rng, hand.log, hand.t0 = random.Random(17), [], 0
        hand.speed, hand.mouse_habits, hand.strokes = hi.SPEEDS["fast"], hi.PLAIN, None
        hand.check = hand.release = lambda: None
        hand.put = lambda x, y: setattr(hand, "at", (round(x), round(y)))
        pressed, waits = [], []
        hand.press = lambda: pressed.append(math.dist(hand.at, (600, 200)))
        hand.wait = lambda lo, hi=None: waits.append(lo) if hi is None else None
        with mock.patch.object(hi, "_sleep_until", lambda t: None), mock.patch.object(hi.time, "sleep", lambda t: None):
            for _ in range(600):
                hand.at = (0, 0)
                hand.click(600, 200)
                self.assertEqual(hand.at, (600, 200))
        self.assertTrue(0.2 <= statistics.mean(d > 0 for d in pressed) <= 0.3)
        self.assertLessEqual(max(pressed), 2)
        self.assertGreater(statistics.mean(0.05 <= t <= 0.15 for t in waits), 0.65)
        self.assertGreater(statistics.mean(waits), statistics.median(waits))

    def test_reading_drift(self):
        hand = mock.Mock(rng=random.Random(3), at=(20, 30), strokes=None)
        hand.now.return_value = 0
        ui = record.Ui(hand, mock.Mock(), mock.Mock(left=0, top=0), None)
        ui.read(0.7, 0.7)
        hand.follow.assert_not_called()
        for _ in range(200):
            ui.read(0.9, 0.9)
        self.assertTrue(50 <= hand.follow.call_count <= 90)
        for call in hand.follow.call_args_list:
            self.assertTrue(1 <= math.dist(call.args[0][-1][1:], hand.at) <= 3)
        hand.follow.reset_mock()
        ui.page.evaluate.return_value = False
        for _ in range(30):
            ui.read(2, 2)
        hand.follow.assert_not_called()

    def test_start_respects_flow_and_monitor(self):
        hand = mock.Mock(rng=random.Random(3))
        ui = record.Ui(hand, None, mock.Mock(left=-1920, top=0, right=0, bottom=1080), None)
        for _ in range(30):
            ui.start_pointer(object())
            x, y = hand.put.call_args.args
            self.assertTrue(-1920 < x < 0 and 0 < y < 1080 and abs(x + 960) > 150)
        ui.start_pointer(mock.Mock(START=(120, 300)))
        hand.put.assert_called_with(-1800, 300)

    def test_finger_travel_and_erased_letter(self):
        text = "rgtfvbay" * 10
        events = [dict(k="char", ch=c, gap=80, hold=60) for c in text]
        hi.set_pace(events, text, 110, random.Random(8))
        same = [e["gap"] for i, e in enumerate(events) if i % 8 in range(1, 6)]
        other = [e["gap"] for i, e in enumerate(events) if i % 8 in (6, 7)]
        self.assertGreaterEqual(min(same), 85)
        self.assertGreater(statistics.pstdev(same), 10)
        self.assertGreater(statistics.mean(same), statistics.mean(other))
        events = [dict(k="char", ch="g"), dict(k="back"), dict(k="char", ch="t")]
        hi._slips(events, random.Random(3))
        self.assertNotEqual(hi.FINGER[events[0]["ch"]], hi.FINGER["t"])
        self.assertEqual(events[-1]["ch"], "t")

    def test_special_gaps(self):
        def gap(a, b):
            events = [dict(k="char", ch=c, gap=100, hold=60) if c else dict(k="back", gap=100, hold=60)
                      for c in (a, b)]
            return hi.set_pace(events, "ab", 50, random.Random(8))[1]["gap"]

        self.assertTrue(32 <= gap("", "") <= 60)
        self.assertTrue(0.7 <= gap("0", "0") / gap("a", "b") <= 0.8)
        for ch in 'B~!@#$%^&*()_+{}|:"<>?':
            self.assertTrue(35 <= gap(" ", ch) - gap(" ", "b") <= 110)

    def test_presets_are_the_accepted_ones(self):
        self.assertEqual(hi.SPEEDS, {"fast": {"wpm": 95, "mouse": 1.0}})
        self.assertEqual(hi.DEFAULT_SPEED, "fast")

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_typing_repeats_with_its_seed(self):
        a, b, c = (hi.plan_typing("Two boxes were hidden", s) for s in (3, 3, 4))
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)


if __name__ == "__main__":
    unittest.main()
