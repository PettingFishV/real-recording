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
        self.assertEqual(digest(motion(7)), "de189d9baf14cc64")

    def test_seeds_differ(self):
        self.assertNotEqual(digest(motion(7)), digest(motion(8)))

    def test_braking_and_cadence(self):
        rng = random.Random(7)
        shapes = []
        for _ in range(600):
            plan = hi.plan_move(rng, 0, 0, rng.uniform(350, 700), 0)
            shapes.append(hi.shape(plan))
            self.assertGreater(statistics.pstdev(b[0] - a[0] for a, b in zip(plan, plan[1:])), 0.00035)
            changes = [b[0] for a, b in zip(plan, plan[1:])
                       if tuple(map(round, a[1:])) != tuple(map(round, b[1:]))]
            self.assertLess(max(b - a for a, b in zip(changes, changes[1:])), 0.1)
        self.assertTrue(0.15 <= statistics.mean(m["corrections"] > 0 for m in shapes) <= 0.25)
        self.assertTrue(30 <= statistics.median(m["peak_at"] for m in shapes) <= 40)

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
            ui.read(2, 2)
        self.assertTrue(15 <= hand.follow.call_count <= 60)
        for call in hand.follow.call_args_list:
            self.assertTrue(1 <= math.dist(call.args[0][-1][1:], hand.at) <= 3)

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
        self.assertGreaterEqual(min(same), 115)
        self.assertGreater(statistics.mean(same), statistics.mean(other))
        events = [dict(k="char", ch="g"), dict(k="back"), dict(k="char", ch="t")]
        hi._slips(events, random.Random(3))
        self.assertNotEqual(hi.FINGER[events[0]["ch"]], hi.FINGER["t"])
        self.assertEqual(events[-1]["ch"], "t")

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
