"""Same seed, same plan: a changed hash means a changed look, which needs somebody's eye, not a new hash."""
import hashlib
import json
import math
import random
import shutil
import statistics
import subprocess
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
        self.assertEqual(digest(motion(7)), "a761adfc7beab997")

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
        self.assertTrue(0.08 <= statistics.mean(m["corrections"] > 0 for m in shapes) <= 0.25)
        self.assertTrue(26 <= statistics.median(m["peak_at"] for m in shapes) <= 44)

    def test_distance_scaling_peak_speed_and_mixed_pauses(self):
        """Throw duration scales gently with distance; peak speeds stay human; pauses mix overlap and brief stops."""
        med_dur, all_tpk, all_ratio, all_z3, pause_ms = {}, [], [], [], []
        for dist in (300, 650, 930, 1100):
            rng = random.Random(42)
            durs, vmaxs, max_steps = [], [], []
            for _ in range(250):
                pts = hi.plan_move(rng, 200, 300, 200 + dist, 300, size=40, scale=1.0)
                t_end = pts[-1][0]
                durs.append(t_end)
                n60 = max(1, int(math.ceil(t_end * 60)))
                s60, j = [], 0
                for k in range(n60 + 1):
                    tk = k / 60.0
                    while j < len(pts) - 2 and pts[j + 1][0] < tk:
                        j += 1
                    (ta, ax, ay), (tb, bx, by) = pts[j], pts[j + 1]
                    u = max(0.0, min(1.0, (tk - ta) / max(tb - ta, 1e-9)))
                    s60.append((round(ax + (bx - ax) * u), round(ay + (by - ay) * u)))
                steps = [math.hypot(s60[i][0] - s60[i - 1][0], s60[i][1] - s60[i - 1][1]) for i in range(1, len(s60))]
                nz = [i for i, v in enumerate(steps) if v > 0]
                steps = steps[nz[0]:nz[-1] + 1]
                pk = max(range(len(steps)), key=steps.__getitem__)
                vmax = steps[pk] * 60
                vmean = dist / (len(steps) / 60.0)
                vmaxs.append(vmax)
                max_steps.append(steps[pk])
                all_tpk.append((pk + 0.5) / len(steps))
                all_ratio.append(vmax / vmean)
                best_z = cur_z = 0
                for v in steps[pk:]:
                    if v == 0:
                        cur_z += 1
                        best_z = max(best_z, cur_z)
                    else:
                        cur_z = 0
                all_z3.append(best_z >= 3)
                if best_z >= 3:
                    pause_ms.append(best_z / 60.0 * 1000)
            med_dur[dist] = statistics.median(durs)
            self.assertLessEqual(statistics.median(vmaxs), 7500)
            self.assertLessEqual(sorted(max_steps)[int(0.95 * len(max_steps))], 145)
        self.assertTrue(med_dur[300] < med_dur[650] < med_dur[930] < med_dur[1100])
        self.assertTrue(0.28 <= statistics.median(all_tpk) <= 0.45)
        self.assertTrue(1.9 <= statistics.median(all_ratio) <= 3.5)
        self.assertTrue(0.03 <= statistics.mean(all_z3) <= 0.12)
        self.assertLessEqual(max(pause_ms), 110)
        # Fast flow scale (0.78) at 1100 px stays within 275-325 ms throw, <=7000 px/s median, <=135 px p95 step.
        rng = random.Random(42)
        throws, vmaxs, max_steps = [], [], []
        for _ in range(250):
            pts = hi.plan_move(rng, 200, 300, 1300, 300, size=40, scale=0.78)
            throws.append(hi.shape(pts)["throw"])
            t_end = pts[-1][0]
            n60 = max(1, int(math.ceil(t_end * 60)))
            s60, j = [], 0
            for k in range(n60 + 1):
                tk = k / 60.0
                while j < len(pts) - 2 and pts[j + 1][0] < tk:
                    j += 1
                (ta, ax, ay), (tb, bx, by) = pts[j], pts[j + 1]
                u = max(0.0, min(1.0, (tk - ta) / max(tb - ta, 1e-9)))
                s60.append((round(ax + (bx - ax) * u), round(ay + (by - ay) * u)))
            steps = [math.hypot(s60[i][0] - s60[i - 1][0], s60[i][1] - s60[i - 1][1]) for i in range(1, len(s60))]
            vmaxs.append(max(steps) * 60)
            max_steps.append(max(steps))
        self.assertTrue(275 <= statistics.median(throws) <= 325)
        self.assertLessEqual(statistics.median(vmaxs), 7000)
        self.assertLessEqual(sorted(max_steps)[int(0.95 * len(max_steps))], 135)

    def test_blended_corrections_no_inflight_dead_stops(self):
        """Non-overshoot leg 1 overlaps leg 0, cutting 3-frame dead stops and deep bimodal valleys."""
        z3, bimodal, shape_corr = [], [], []
        for dist in (200, 400, 650, 950, 1150):
            for s in range(200):
                pts = hi.plan_move(random.Random(1000 * dist + s), 200, 300, 200 + dist, 300, size=40, scale=0.78)
                shape_corr.append(hi.shape(pts)["corrections"] > 0)
                t_end = pts[-1][0]
                n60 = max(1, int(math.ceil(t_end * 60)))
                s60, j = [], 0
                for k in range(n60 + 1):
                    tk = k / 60.0
                    while j < len(pts) - 2 and pts[j + 1][0] < tk:
                        j += 1
                    (ta, ax, ay), (tb, bx, by) = pts[j], pts[j + 1]
                    u = max(0.0, min(1.0, (tk - ta) / max(tb - ta, 1e-9)))
                    s60.append((round(ax + (bx - ax) * u), round(ay + (by - ay) * u)))
                steps = [math.hypot(s60[i][0] - s60[i - 1][0], s60[i][1] - s60[i - 1][1]) for i in range(1, len(s60))]
                nz = [i for i, v in enumerate(steps) if v > 0]
                steps = steps[nz[0]:nz[-1] + 1]
                pk = max(range(len(steps)), key=steps.__getitem__)
                best_z = cur_z = 0
                for v in steps[pk:]:
                    if v == 0:
                        cur_z += 1
                        best_z = max(best_z, cur_z)
                    else:
                        cur_z = 0
                z3.append(best_z >= 3)
                v_pk, min_v, deep = steps[pk], steps[pk], False
                for v in steps[pk + 1:]:
                    min_v = min(min_v, v)
                    if min_v < 0.40 * v_pk and v >= 0.40 * v_pk:
                        deep = True
                        break
                bimodal.append(deep)
        self.assertLessEqual(statistics.mean(z3), 0.08)
        self.assertLessEqual(statistics.mean(bimodal), 0.02)
        self.assertLessEqual(statistics.mean(shape_corr), 0.18)
        # Larger targets still land directly more often than small targets.
        small_hit = statistics.mean(hi.shape(hi.plan_move(random.Random(s), 200, 300, 700, 300, size=16, scale=0.78))["corrections"] == 0 for s in range(300))
        large_hit = statistics.mean(hi.shape(hi.plan_move(random.Random(s), 200, 300, 700, 300, size=60, scale=0.78))["corrections"] == 0 for s in range(300))
        self.assertGreater(large_hit, small_hit)

    def test_bounds_curve_and_bow_cap(self):
        """Full sampled curves stay inside bounds without bottom scraping, and long bows stay capped."""
        rng = random.Random(123)
        bounds = (0, 0, 1920, 1080)
        for i in range(600):
            if i < 200:
                x0, y0, x1, y1 = 1527, 929, 587, 1013
            else:
                edge = i % 4
                if edge == 0:
                    x0, y0, x1, y1 = rng.uniform(50, 1870), rng.uniform(900, 1070), rng.uniform(50, 1870), rng.uniform(900, 1070)
                elif edge == 1:
                    x0, y0, x1, y1 = rng.uniform(50, 1870), rng.uniform(10, 150), rng.uniform(50, 1870), rng.uniform(10, 150)
                elif edge == 2:
                    x0, y0, x1, y1 = rng.uniform(10, 150), rng.uniform(50, 1030), rng.uniform(10, 150), rng.uniform(50, 1030)
                else:
                    x0, y0, x1, y1 = rng.uniform(1770, 1909), rng.uniform(50, 1030), rng.uniform(1770, 1909), rng.uniform(50, 1030)
            pts = hi.plan_move(rng, x0, y0, x1, y1, size=40, scale=0.78, bounds=bounds)
            for _, px, py in pts:
                self.assertTrue(0 <= px <= 1919 and 0 <= py <= 1079)
            self.assertLess(sum(1 for _, _, py in pts if py >= 1078.5), 3)
        # Loose 900 px strokes keep sideways deviation well below the old ~186 px giant bow.
        max_dev = max(max(abs(y - 300) for _, _, y in hi.plan_move(random.Random(s), 200, 300, 1100, 300, loose=True)) for s in range(200))
        self.assertLessEqual(max_dev, 90)

    def test_long_move_minimum_arc(self):
        """Long non-drag, non-loose moves keep a natural minimum sideways arc; short/loose/drag stay exempt."""
        for dist in (300, 650, 930):
            rng = random.Random(42)
            devs = [max(abs(y - 300) for _, _, y in hi.plan_move(rng, 200, 300, 200 + dist, 300, size=40, scale=0.78))
                    for _ in range(300)]
            self.assertGreaterEqual(min(devs) / dist, 0.013)
            self.assertGreaterEqual(sorted(devs)[int(0.05 * len(devs))] / dist, 0.019)
        # Short moves, loose moves, and drags (care > 1) can still draw near-straight paths.
        for kwargs in (dict(x1=380), dict(x1=1100, loose=True), dict(x1=1100, care=5)):
            x1 = kwargs.pop("x1")
            dist = x1 - 200
            rng = random.Random(42)
            devs = [max(abs(y - 300) for _, _, y in hi.plan_move(rng, 200, 300, x1, 300, **kwargs)) for _ in range(200)]
            self.assertLess(min(devs) / dist, 0.01)

    def test_follow_subdivides_and_preserves_press_at(self):
        """Hand.follow densifies moving segments to <= ~2.5 ms and preserves press_at and late logging."""
        plan = hi.plan_move(random.Random(7), 100, 200, 1000, 200, size=40, scale=0.78)
        press_at = len(plan) - 3
        hand = object.__new__(hi.Hand)
        hand.log, hand.t0, hand.at = [], 0.0, None
        hand.check = lambda: None
        sleeps, pressed = [], []
        hand.put = lambda x, y: setattr(hand, "at", (round(x), round(y)))
        hand.press = lambda: pressed.append((sleeps[-1], hand.at))
        with mock.patch.object(hi, "_sleep_until", lambda t: sleeps.append(t)), \
                mock.patch.object(hi.time, "perf_counter", lambda: 0.0):
            hand.follow(plan, press_at=press_at)
        self.assertGreater(len(sleeps), len(plan) * 2)
        gaps = [b - a for a, b in zip(sleeps, sleeps[1:]) if b > a]
        self.assertLessEqual(max(gaps), 0.0085)
        self.assertEqual(len(pressed), 1)
        self.assertAlmostEqual(pressed[0][0], plan[press_at][0], places=6)
        self.assertEqual(pressed[0][1], (round(plan[press_at][1]), round(plan[press_at][2])))
        self.assertIn("late", hand.log[0])

    def test_long_moves(self):
        past = crossed = 0
        correlations = []
        for seed in range(600):
            plan = hi.plan_move(random.Random(seed), 0, 100, 500, 100)
            self.assertEqual(plan[-1][1:], (500, 100))
            past += max(x for _, x, y in plan) > 502.9
            ys = [y for _, x, y in plan]
            crossed += min(ys) < 99 and max(ys) > 101
            points = [p[1:] for p in plan[:-1:2]]
            steps = [math.dist(a, b) for a, b in zip(points, points[1:])]
            residual = [steps[i] - statistics.mean(steps[i - 2:i + 3]) for i in range(2, len(steps) - 2)]
            correlations.append(statistics.correlation(residual[:-1], residual[1:]))
        self.assertTrue(60 <= past <= 160)
        self.assertTrue(45 <= crossed <= 190)
        self.assertGreater(statistics.median(correlations), 0)
        seed = next(s for s in range(200) if max(x for _, x, y in hi.plan_move(random.Random(s), 0, 100, 500, 100)) > 505)
        edge = hi.plan_move(random.Random(seed), 0, 100, 500, 100, bounds=(0, 0, 503, 200))
        self.assertTrue(500 <= max(x for _, x, y in edge) < 503)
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
        ui.read(0.25, 0.25)
        hand.follow.assert_not_called()
        for _ in range(200):
            ui.read(0.35, 0.35)
        self.assertTrue(115 <= hand.follow.call_count <= 165)
        for call in hand.follow.call_args_list:
            plan = call.args[0]
            self.assertIn(len(plan), (3, 4))
            self.assertTrue(0.18 <= plan[-1][0] <= 0.34)
            self.assertTrue(1 <= math.dist(plan[-1][1:], hand.at) <= 5)
        hand.follow.reset_mock()
        ui.page.evaluate.return_value = False
        for _ in range(30):
            ui.read(2, 2)
        hand.follow.assert_not_called()

    def test_same_place_allows_chrome_and_handles_evaluate_error(self):
        hand = mock.Mock(rng=random.Random(5), at=(90, 50), strokes=None)
        hand.now.return_value = 0
        page = mock.Mock()
        ui = record.Ui(hand, page, mock.Mock(left=0, top=0), None)
        ui.ox, ui.oy, ui.dpr = 0, 110, 1.0

        # Evaluate error (e.g. Execution context destroyed during reload) returns False without crashing.
        page.evaluate.side_effect = RuntimeError("Execution context was destroyed")
        self.assertFalse(ui.same_place([(0, 90, 50), (0.2, 92, 52)]))
        ui.read(1.0, 1.0)
        hand.follow.assert_not_called()

        # Verify the actual JS expression sent to page.evaluate for chrome vs page points.
        captured = []
        page.evaluate.side_effect = lambda js, spots: captured.append((js, spots)) or True
        self.assertTrue(ui.same_place([(0, 90, 50), (0.2, 93, 52)]))
        js, spots = captured[-1]
        self.assertEqual(spots, [[90.0, -60.0], [93.0, -58.0]])
        if shutil.which("node"):
            script = (
                "const fn = " + js + ";\n"
                "global.window = { innerWidth: 1200, innerHeight: 800 };\n"
                "const elA = { id: 'a' }, elB = { id: 'b' };\n"
                "global.document = { elementFromPoint: (x, y) => (x < 0 || y < 0 || x >= 1200 || y >= 800) ? null : (x < 500 ? elA : elB) };\n"
                "const out = {\n"
                "  chrome: fn([[90, -60], [93, -58]]),\n"
                "  cross: fn([[90, -2], [90, 2]]),\n"
                "  same: fn([[100, 100], [104, 102]]),\n"
                "  diff: fn([[499, 100], [501, 100]]),\n"
                "};\n"
                "console.log(JSON.stringify(out));\n"
            )
            r = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
            res = json.loads(r.stdout)
            self.assertEqual(res, {"chrome": True, "cross": False, "same": True, "diff": False})

    def test_wait_until_drifts_only_after_threshold_and_skips_errors(self):
        clock = [0.0]
        hand = mock.Mock(rng=random.Random(7), at=(120, 60), strokes=None)

        def fake_wait(lo, hi=None):
            clock[0] += lo if hi is None else 0.5 * (lo + hi)

        def fake_follow(plan, **kw):
            clock[0] += plan[-1][0]
            hand.at = (round(plan[-1][1]), round(plan[-1][2]))

        hand.wait.side_effect = fake_wait
        hand.follow.side_effect = fake_follow
        page = mock.Mock()
        page.evaluate.return_value = True
        ui = record.Ui(hand, page, mock.Mock(left=0, top=0), None)

        with mock.patch.object(record.time, "perf_counter", lambda: clock[0]):
            # Short wait (< 0.6 s): no drift and no evaluate calls.
            clock[0] = 0.0
            self.assertTrue(ui.wait_until(lambda: clock[0] >= 0.45, timeout=5, settle=(0.1, 0.1)))
            hand.follow.assert_not_called()
            page.evaluate.assert_not_called()

            # Long wait (> 0.6 s): drifts 2-5 px and stays within 6 px of starting spot.
            clock[0] = 0.0
            start_at = hand.at = (120, 60)
            self.assertTrue(ui.wait_until(lambda: clock[0] >= 3.0, timeout=10, settle=(0.1, 0.1)))
            self.assertGreaterEqual(hand.follow.call_count, 2)
            for call in hand.follow.call_args_list:
                plan = call.args[0]
                self.assertTrue(2 <= math.dist(plan[0][1:], plan[-1][1:]) <= 5)
                self.assertLessEqual(math.dist(start_at, plan[-1][1:]), 6.01)

            # Evaluate errors during wait_until are skipped without aborting the wait.
            hand.follow.reset_mock()
            page.evaluate.side_effect = RuntimeError("Execution context was destroyed")
            clock[0] = 0.0
            self.assertTrue(ui.wait_until(lambda: clock[0] >= 2.0, timeout=10, settle=(0.1, 0.1)))
            hand.follow.assert_not_called()

    def test_type_nudge_is_opt_in(self):
        hand = object.__new__(hi.Hand)
        hand.rng, hand.log, hand.t0 = random.Random(5), [], 0
        hand.speed, hand.typing_habits, hand.strokes = hi.SPEEDS["fast"], None, None
        hand.check = hand.wait = lambda *a, **kw: None
        moved = []
        hand.put = lambda x, y: moved.append((round(x), round(y))) or setattr(hand, "at", (round(x), round(y)))
        hand._play = lambda acts, start_at=None: None
        hand._strokes = lambda events: []
        fake_events = [dict(k="char", ch="a", gap=100, hold=60), dict(k="char", ch="b", gap=90, hold=60)]
        with mock.patch.object(hi, "plan_typing", return_value=fake_events), \
                mock.patch.object(hi, "_sleep_until", lambda t: None):
            hand.at = (100, 100)
            hand.type("ab")
            self.assertEqual(moved, [])
            hand.type("ab", nudge=True)
            self.assertTrue(moved)
            self.assertTrue(3.5 <= math.dist((100, 100), hand.at) <= 9.5)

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
        def gap(a, b, wpm=50):
            events = [dict(k="char", ch=c, gap=100, hold=60) if c else dict(k="back", gap=100, hold=60)
                      for c in (a, b)]
            return hi.set_pace(events, "ab", wpm, random.Random(8))[1]["gap"]

        self.assertTrue(45 <= gap("", "") <= 65)
        self.assertTrue(72 <= gap("0", "0", wpm=90) <= 110)
        for ch in 'B~!@#$%^&*()_+{}|:"<>?':
            self.assertTrue(35 <= gap(" ", ch) - gap(" ", "b") <= 110)

    def test_typing_floors_and_repeated_run(self):
        text = "target $48,000"
        for seed in range(1, 25):
            rng = random.Random(seed)
            events = [dict(k="char", ch=c, gap=rng.uniform(40, 220), hold=70) for c in text]
            # Simulate humantype's slow last '0'
            events[-1]["gap"] = 220.0
            paced = hi.set_pace(events, text, 90, random.Random(seed))
            gaps = [e["gap"] for e in paced[1:]]
            self.assertGreaterEqual(min(gaps), 46)
            z1, z2 = paced[-2]["gap"], paced[-1]["gap"]
            self.assertTrue(72 <= z1 <= 110 and 72 <= z2 <= 110)
            self.assertLessEqual(abs(z2 - z1), 15)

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
