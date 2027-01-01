"""Same seed, same plan: a changed hash means a changed look, which needs somebody's eye, not a new hash."""
import hashlib
import importlib.util
import json
import math
import random
import shutil
import statistics
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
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
        self.assertEqual(digest(motion(7)), "7a089900fa76b903")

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
        self.assertEqual(sum(m["corrections"] >= 2 for m in shapes), 0)
        self.assertLessEqual(statistics.mean(m["corrections"] > 0 for m in shapes), 0.42)
        self.assertTrue(31 <= statistics.median(m["peak_at"] for m in shapes) <= 40)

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
        self.assertTrue(1.7 <= statistics.median(all_ratio) <= 3.5)
        self.assertLessEqual(statistics.mean(all_z3), 0.01)  # two strokes barely joined, now and then
        # Fast flow scale (0.78) at 1100 px stays within 310-350 ms throw, <=7000 px/s median, <=135 px p95 step.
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
        self.assertTrue(310 <= statistics.median(throws) <= 350)
        self.assertLessEqual(statistics.median(vmaxs), 7000)
        self.assertLessEqual(sorted(max_steps)[int(0.95 * len(max_steps))], 145)
        self.assertLessEqual(sorted(max_steps)[int(0.99 * len(max_steps))], 10000 / 60)

    def test_blended_corrections_no_inflight_dead_stops(self):
        """Corrections join the throw, some barely; >=2-frame stops stay rare; size >= 36 caps fixes at 1."""
        for size in (40, 60, 16):
            z2, z3, bimodal, non_ov_corr, corr2, leg_counts = [], [], [], [], [], []
            orig_sample = hi._sample_legs
            flagged = [False]

            def spy(x0, y0, x1, y1, legs, *a, **kw):
                leg_counts.append(len(legs))
                if len(legs) > 1 and (x0 + legs[0][2]) > x1 + 1e-6:
                    flagged[0] = True
                return orig_sample(x0, y0, x1, y1, legs, *a, **kw)

            with mock.patch.object(hi, "_sample_legs", spy):
                for dist in (200, 400, 650, 950, 1150):
                    for s in range(200):
                        flagged[0] = False
                        pts = hi.plan_move(random.Random(10000 * size + 1000 * dist + s), 200, 300, 200 + dist, 300, size=size, scale=0.78)
                        sh = hi.shape(pts)
                        corr2.append(sh["corrections"] >= 2)
                        if not flagged[0]:
                            non_ov_corr.append(sh["corrections"] > 0)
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
                        for v in steps:
                            if v == 0:
                                cur_z += 1
                                best_z = max(best_z, cur_z)
                            else:
                                cur_z = 0
                        z2.append(best_z >= 2)
                        z3.append(best_z >= 3)
                        v_pk, min_v, deep = steps[pk], steps[pk], False
                        for v in steps[pk + 1:]:
                            min_v = min(min_v, v)
                            if min_v < 0.40 * v_pk and v >= 0.40 * v_pk:
                                deep = True
                                break
                        bimodal.append(deep)
            self.assertLessEqual(statistics.mean(z3), 0.005, f"size={size} had >=3-frame dead stops")
            self.assertLessEqual(statistics.mean(z2), 0.03, f"size={size} had >=2-frame dead stops")
            # A small target's longer throw also widens the gap of a barely joined correction.
            self.assertLessEqual(statistics.mean(bimodal), 0.01 if size >= 36 else 0.02)
            self.assertEqual(sum(corr2), 0)
            # The last approach shows its own speed peak in part of the corrected moves.
            self.assertTrue(0.04 <= statistics.mean(non_ov_corr) <= 0.20)
            if size >= 36:
                self.assertEqual(max(leg_counts), 2)
            else:
                self.assertIn(3, leg_counts)
        # Small targets still take longer on median than large targets.
        small_durs = [hi.plan_move(random.Random(s), 200, 300, 700, 300, size=16, scale=0.78)[-1][0] for s in range(300)]
        large_durs = [hi.plan_move(random.Random(s), 200, 300, 700, 300, size=60, scale=0.78)[-1][0] for s in range(300)]
        self.assertGreater(statistics.median(small_durs), statistics.median(large_durs))

    def test_smooth_velocity_no_high_freq_sawtooth(self):
        """Low-frequency pace wobble eliminates 60 fps sawtooth velocity reversals."""
        rng_d = random.Random(2026)
        cases = (
            [(1150, 42 + i) for i in range(100)],
            [(650, 1042 + i) for i in range(100)],
            [(rng_d.uniform(200, 1300), 3000 + i) for i in range(200)],
        )
        for specs in cases:
            rev3 = 0
            ct_oscs, rev_oscs = [], []
            for dist, seed in specs:
                pts = hi.plan_move(random.Random(seed), 200, 300, 200 + dist, 300, size=40, scale=0.78, bounds=(0, 0, 1920, 1080))
                t_end = pts[-1][0]
                n60 = int(t_end * 60) + 1
                s60, j = [], 0
                for k in range(n60):
                    tk = k / 60.0
                    while j < len(pts) - 2 and pts[j + 1][0] < tk:
                        j += 1
                    (ta, ax, ay), (tb, bx, by) = pts[j], pts[j + 1]
                    u = max(0.0, min(1.0, (tk - ta) / max(tb - ta, 1e-9)))
                    s60.append((round(ax + (bx - ax) * u), round(ay + (by - ay) * u)))
                vs = [math.hypot(s60[i][0] - s60[i - 1][0], s60[i][1] - s60[i - 1][1]) * 60.0 for i in range(1, len(s60))]
                revs, ps = 0, 0
                for k in range(1, len(vs)):
                    dv = vs[k] - vs[k - 1]
                    if abs(dv) >= 300.0:
                        sign = 1 if dv > 0 else -1
                        if ps and sign != ps:
                            revs += 1
                        ps = sign
                rev3 += revs >= 3
                pk = max(range(len(vs)), key=vs.__getitem__)
                ct = ro = 1.0
                for k in range(1, len(vs)):
                    if vs[k - 1] >= 400.0 and vs[k] >= 400.0:
                        if k <= pk and vs[k] < vs[k - 1]:
                            ct = max(ct, vs[k - 1] / vs[k])
                        elif k > pk and vs[k] > vs[k - 1]:
                            ct = max(ct, vs[k] / vs[k - 1])
                for k in range(2, len(vs) - 1):
                    if vs[k - 1] >= 400.0 and vs[k] >= 400.0 and (k - 1) != pk:
                        if (vs[k] - vs[k - 1]) * (vs[k - 1] - vs[k - 2]) < 0:
                            ro = max(ro, max(vs[k] / vs[k - 1], vs[k - 1] / vs[k]))
                ct_oscs.append(ct)
                rev_oscs.append(ro)
            self.assertLessEqual(rev3 / len(specs), 0.35)  # a second speed peak counts as reversals
            self.assertLessEqual(statistics.median(ct_oscs), 1.06)
            self.assertLessEqual(statistics.median(rev_oscs), 1.06)

    def test_sleep_until_tail_busy_wait(self):
        """_sleep_until sleeps until ~2 ms before target and spins through the final <=3 ms."""
        clock = [10.0]
        sleeps = []

        def fake_perf():
            clock[0] += 0.0005
            return clock[0]

        def fake_sleep(dt):
            sleeps.append(dt)
            clock[0] += dt

        with mock.patch.object(hi.time, "perf_counter", fake_perf), mock.patch.object(hi.time, "sleep", fake_sleep):
            hi._sleep_until(10.012)
        self.assertEqual(len(sleeps), 1)
        self.assertAlmostEqual(sleeps[0], 0.0095, places=4)
        self.assertGreaterEqual(clock[0], 10.012)
        # Already within 3 ms: no time.sleep call at all.
        sleeps.clear()
        clock[0] = 20.0
        with mock.patch.object(hi.time, "perf_counter", fake_perf), mock.patch.object(hi.time, "sleep", fake_sleep):
            hi._sleep_until(20.0025)
        self.assertEqual(sleeps, [])
        self.assertGreaterEqual(clock[0], 20.0025)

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

    def test_bounds_edge_margins(self):
        """Sampled curves keep 26 px bottom, 16 px right, and 10 px left/top safe margins when endpoints allow."""
        bounds = (0, 0, 1920, 1080)
        hx0, hy0, hx1, hy1 = 0, 0, 1919, 1079
        cases = (
            (1491, 935, 530, 1039),
            (200, 1030, 1700, 1040),
            (1880, 200, 1890, 900),
            (20, 200, 25, 900),
            (200, 20, 1700, 25),
            (1600, 1030, 1890, 1040),
        )
        for x0, y0, x1, y1 in cases:
            rng = random.Random(2027)
            for _ in range(500):
                pts = hi.plan_move(rng, x0, y0, x1, y1, size=40, scale=0.78, bounds=bounds)
                for _, px, py in pts:
                    self.assertGreaterEqual(px, hx0 + 10 - 1e-6)
                    self.assertLessEqual(px, hx1 - 16 + 1e-6)
                    self.assertGreaterEqual(py, hy0 + 10 - 1e-6)
                    self.assertLessEqual(py, hy1 - 26 + 1e-6)

    def test_overshoot_survival_without_dead_stops(self):
        """Overshoot branches survive past the target (>5 px) at >=90% without dead stops or bimodal dips."""
        bounds = (0, 0, 1920, 1080)
        orig_sample = hi._sample_legs
        flagged = [False]

        def spy(x0, y0, x1, y1, legs, *a, **kw):
            if len(legs) > 1 and (x0 + legs[0][2]) > x1 + 1e-6:
                flagged[0] = True
            return orig_sample(x0, y0, x1, y1, legs, *a, **kw)

        ov_total = ov_surv5 = all_ov5 = ov_z2 = ov_bimodal = 0
        per_dist, max_ov = {}, 0.0
        with mock.patch.object(hi, "_sample_legs", spy):
            for dist in (400, 650, 900, 1150):
                d_ov5 = 0
                for s in range(200):
                    flagged[0] = False
                    pts = hi.plan_move(random.Random(50000 + dist * 100 + s), 200, 300, 200 + dist, 300,
                                       size=40, scale=0.78, bounds=bounds)
                    ov = max(p[1] - (200 + dist) for p in pts)
                    max_ov = max(max_ov, ov)
                    if ov > 5.0:
                        all_ov5 += 1
                        d_ov5 += 1
                    if flagged[0]:
                        ov_total += 1
                        if ov > 5.0:
                            ov_surv5 += 1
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
                        for v in steps:
                            cur_z = cur_z + 1 if v == 0 else 0
                            best_z = max(best_z, cur_z)
                        if best_z >= 2:
                            ov_z2 += 1
                        v_pk, min_v = steps[pk], steps[pk]
                        for v in steps[pk + 1:]:
                            min_v = min(min_v, v)
                            if min_v < 0.40 * v_pk and v >= 0.40 * v_pk:
                                ov_bimodal += 1
                                break
                per_dist[dist] = d_ov5 / 200
        self.assertTrue(0.15 <= ov_total / 800 <= 0.25)
        self.assertGreaterEqual(ov_surv5 / ov_total, 0.90)
        self.assertTrue(0.14 <= all_ov5 / 800 <= 0.25)
        self.assertGreater((per_dist[900] + per_dist[1150]) / 2, per_dist[400] + 0.06)
        self.assertTrue(20 <= max_ov <= 36)
        self.assertEqual(ov_z2, 0)
        self.assertEqual(ov_bimodal, 0)

    def test_velocity_right_skewed(self):
        """Long moves peak in the first 34-40% without raising median peak speed."""
        bounds = (0, 0, 1920, 1080)
        peak_ats, tpk60s, peaks = [], [], []
        for dist in (400, 650, 900, 1150):
            for s in range(200):
                pts = hi.plan_move(random.Random(50000 + dist * 100 + s), 200, 300, 200 + dist, 300,
                                   size=40, scale=0.78, bounds=bounds)
                peak_ats.append(hi.shape(pts)["peak_at"])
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
                tpk60s.append((pk + 0.5) / len(steps))
                peaks.append(steps[pk] * 60)
        self.assertTrue(31 <= statistics.median(peak_ats) <= 40)
        self.assertTrue(0.34 <= statistics.median(tpk60s) <= 0.40)
        self.assertLessEqual(statistics.median(peaks), 5000)

    def test_long_move_minimum_arc(self):
        """Long aimed moves mix near-straight throws with wider arcs."""
        for dist in (300, 650, 930):
            rng = random.Random(42)
            devs = [max(abs(y - 300) for _, _, y in hi.plan_move(rng, 200, 300, 200 + dist, 300, size=40, scale=0.78))
                    for _ in range(300)]
            if dist >= 600:  # never a ruler line across the screen
                self.assertTrue(12 <= min(devs) <= 22)
                self.assertTrue(16 <= sorted(devs)[15] <= 26)
            else:
                self.assertTrue(0.006 <= min(devs) / dist <= 0.014)
                self.assertTrue(0.010 <= sorted(devs)[15] / dist <= 0.022)
            self.assertTrue(0.03 <= statistics.median(devs) / dist <= 0.075)
        # Short moves, loose moves, and drags (care > 1) can still draw near-straight paths.
        for kwargs in (dict(x1=380), dict(x1=1100, loose=True), dict(x1=1100, care=5)):
            x1 = kwargs.pop("x1")
            dist = x1 - 200
            rng = random.Random(42)
            devs = [max(abs(y - 300) for _, _, y in hi.plan_move(rng, 200, 300, x1, 300, **kwargs)) for _ in range(200)]
            self.assertLess(min(devs) / dist, 0.01)

    def test_follow_subdivides_and_preserves_press_at(self):
        """Hand.follow densifies to Hand.SUBSTEP (0.0025 Windows, 0.004 X11) and preserves press_at and late."""
        self.assertEqual(hi.Hand.SUBSTEP, 0.0025)
        plan = hi.plan_move(random.Random(7), 100, 200, 1000, 200, size=40, scale=0.78)
        press_at = len(plan) - 3

        def run_follow(cls):
            hand = object.__new__(cls)
            hand.log, hand.t0, hand.at = [], 0.0, None
            hand.check = lambda: None
            sleeps, pressed = [], []
            hand.put = lambda x, y: setattr(hand, "at", (round(x), round(y)))
            hand.press = lambda: pressed.append((sleeps[-1], hand.at))
            with mock.patch.object(hi, "_sleep_until", lambda t: sleeps.append(t)), \
                    mock.patch.object(hi.time, "perf_counter", lambda: 0.0):
                hand.follow(plan, press_at=press_at)
            return sleeps, pressed, hand.log

        sleeps, pressed, log = run_follow(hi.Hand)
        self.assertGreater(len(sleeps), len(plan) * 2)
        gaps = [b - a for a, b in zip(sleeps, sleeps[1:]) if b > a]
        self.assertLessEqual(max(gaps[:-1]), 0.0085)
        self.assertLessEqual(max(gaps), 0.0105)
        self.assertEqual(len(pressed), 1)
        self.assertAlmostEqual(pressed[0][0], plan[press_at][0], places=6)
        self.assertEqual(pressed[0][1], (round(plan[press_at][1]), round(plan[press_at][2])))
        self.assertIn("late", log[0])

        if importlib.util.find_spec("numpy"):
            import numpy  # noqa: F401  (avoid mock.patch.dict unloading C-extension on exit)
        stubs = {}
        if "Xlib" not in sys.modules and not importlib.util.find_spec("Xlib"):
            for name in ("Xlib", "Xlib.ext", "Xlib.protocol"):
                stubs[name] = mock.MagicMock()
        if "numpy" not in sys.modules and not importlib.util.find_spec("numpy"):
            stubs["numpy"] = mock.MagicMock()
        with mock.patch.dict(sys.modules, stubs):
            had_mod = "record_x11" in sys.modules
            prev_mod = sys.modules.pop("record_x11", None)
            try:
                import record_x11 as rx
                self.assertEqual(rx.X11Hand.SUBSTEP, 0.004)
                x_sleeps, x_pressed, x_log = run_follow(rx.X11Hand)
                self.assertGreater(len(x_sleeps), len(plan))
                self.assertLess(len(x_sleeps), len(sleeps))
                self.assertEqual(len(x_pressed), 1)
                self.assertAlmostEqual(x_pressed[0][0], plan[press_at][0], places=6)
                self.assertIn("late", x_log[0])

                # X11Hand.follow toggles moving=True during motion and resets to False even on error.
                xhand = object.__new__(rx.X11Hand)
                xhand.log, xhand.t0, xhand.at = [], 0.0, None
                xhand.check = lambda: None
                seen_moving = []
                xhand.put = lambda x, y: seen_moving.append(xhand.moving) or setattr(xhand, "at", (round(x), round(y)))
                self.assertFalse(xhand.moving)
                with mock.patch.object(hi, "_sleep_until", lambda t: None), \
                        mock.patch.object(hi.time, "perf_counter", lambda: 0.0):
                    xhand.follow(plan)
                self.assertTrue(seen_moving and all(seen_moving))
                self.assertFalse(xhand.moving)
                xhand.put = lambda x, y: (_ for _ in ()).throw(RuntimeError("boom"))
                with mock.patch.object(hi, "_sleep_until", lambda t: None), \
                        mock.patch.object(hi.time, "perf_counter", lambda: 0.0):
                    with self.assertRaises(RuntimeError):
                        xhand.follow(plan)
                self.assertFalse(xhand.moving)

                # CursorWatch skips snap() and sleeps 0.03 s while hand.moving is True, and snaps at 0.10 s when idle.
                watch = object.__new__(rx.CursorWatch)
                watch.going = True
                watch.hand = SimpleNamespace(moving=True)
                watch.eye = SimpleNamespace(d=mock.Mock(), cursors={})
                waits = []

                def fake_sleep(dt):
                    waits.append(dt)
                    if len(waits) == 2:
                        watch.hand.moving = False
                    elif len(waits) == 3:
                        watch.going = False

                with mock.patch.object(rx.X11Hand, "snap") as snap_mock, \
                        mock.patch.object(rx.time, "sleep", fake_sleep):
                    watch.run()
                self.assertEqual(waits, [0.03, 0.03, 0.10])
                self.assertEqual(snap_mock.call_count, 1)
            finally:
                if stubs:
                    if had_mod:
                        sys.modules["record_x11"] = prev_mod
                    else:
                        sys.modules.pop("record_x11", None)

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
        self.assertTrue(0.08 <= past / 600 <= 0.18)
        self.assertTrue(45 <= crossed <= 300)
        self.assertGreater(statistics.median(correlations), 0)
        seed = next(s for s in range(200) if max(x for _, x, y in hi.plan_move(random.Random(s), 0, 100, 500, 100)) > 505)
        edge = hi.plan_move(random.Random(seed), 0, 100, 500, 100, bounds=(0, 0, 503, 200))
        self.assertTrue(500 <= max(x for _, x, y in edge) < 503)
        self.assertEqual(edge[-1][1:], (500, 100))

    def test_text_aim(self):
        hand = mock.Mock(rng=random.Random(5))
        ui = record.Ui(hand, None, mock.Mock(left=0, top=0), None)
        right = []
        for seed in range(100):
            hand.rng.seed(seed)
            ui.click((10, 10, 400, 30), text=True, arrow=True)
            x = hand.click.call_args.args[0]
            self.assertTrue(34 <= x <= 106 or 346 <= x <= 386, x)  # the words, or the arrow
            right.append(x > 300)
            hand.rng.seed(seed)
            ui.click((10, 10, 400, 30), text=True)  # a field has no arrow: always on the words
            self.assertTrue(34 <= hand.click.call_args.args[0] <= 106)
            hand.rng.seed(seed)
            narrow = ui.aim((10, 10, 130, 30), text=True)
            hand.rng.seed(seed)
            self.assertEqual(narrow, ui.aim((10, 10, 130, 30)))
        self.assertTrue(0.15 <= statistics.mean(right) <= 0.35)

    def test_aim_dispersion(self):
        """Repeated clicks on tabs and wide inputs spread naturally across [0.15, 0.85] with sigma=0.16."""
        hand = mock.Mock(rng=random.Random(42))
        ui = record.Ui(hand, None, mock.Mock(left=0, top=0), None)
        spans, all_y = [], []
        for _ in range(1000):
            ys = [ui.aim((600, 265, 90, 35))[1] for _ in range(4)]
            spans.append(max(ys) - min(ys))
            all_y.extend(ys)
        self.assertGreaterEqual(statistics.median(spans), 10.0)
        self.assertGreaterEqual(statistics.mean(s >= 15.0 for s in spans), 0.15)
        self.assertGreater(max(all_y) - min(all_y), 22.0)
        xs = [ui.aim((500, 510, 340, 36), text=False)[0] for _ in range(1000)]
        self.assertGreaterEqual(statistics.pstdev(xs), 48.0)
        self.assertGreater(max(xs) - min(xs), 215.0)

    def test_press_on_last_pixels(self):
        hand = object.__new__(hi.Hand)
        hand.rng, hand.log, hand.t0 = random.Random(17), [], 0
        hand.speed, hand.mouse_habits, hand.strokes = hi.SPEEDS["fast"], hi.PLAIN, None
        hand.check = hand.release = lambda: None
        hand.put = lambda x, y: setattr(hand, "at", (round(x), round(y)))
        pressed, waits, rem_dts = [], [], []
        orig_follow = hi.Hand.follow

        def spy_follow(plan, press_at=None, **kw):
            if press_at is not None:
                rem_dts.append(plan[-1][0] - plan[press_at][0])
            return orig_follow(hand, plan, press_at, **kw)

        hand.follow = spy_follow
        hand.press = lambda: pressed.append(math.dist(hand.at, target[0]))
        hand.wait = lambda lo, hi_v=None: waits.append(lo) if hi_v is None else None
        target = [(600, 200)]
        with mock.patch.object(hi, "_sleep_until", lambda t: None), mock.patch.object(hi.time, "sleep", lambda t: None):
            # Long moves (>= 120 px) glide only within <= 1.0 px and <= 0.025 s of landing.
            for _ in range(600):
                hand.at = (0, 0)
                hand.click(600, 200)
                self.assertEqual(hand.at, (600, 200))
            self.assertTrue(0.06 <= statistics.mean(d > 0 for d in pressed) <= 0.18)
            self.assertLessEqual(max(pressed), 1.0 + 1e-9)
            self.assertTrue(rem_dts and max(rem_dts) <= 0.025 + 1e-9)
            self.assertGreater(statistics.mean(0.05 <= t <= 0.18 for t in waits), 0.6)
            self.assertTrue(0.085 <= statistics.median(waits) <= 0.118)
            self.assertGreater(statistics.mean(waits), statistics.median(waits))
            # Short moves (< 120 px) never glide.
            pressed.clear()
            rem_dts.clear()
            for dist in (40, 80, 119):
                target[0] = (dist, 0)
                for _ in range(100):
                    hand.at = (0, 0)
                    hand.click(dist, 0)
            self.assertEqual(rem_dts, [])
            self.assertEqual(max(pressed), 0.0)

        # Ui.click passes glide=False when text=True and glide=True for non-text boxes.
        mhand = mock.Mock(rng=random.Random(19), at=(10, 10), strokes=None)
        ui = record.Ui(mhand, None, mock.Mock(left=0, top=0), None)
        ui.click((300, 200, 200, 32), text=True)
        self.assertFalse(mhand.click.call_args.kwargs["glide"])
        ui.click((300, 200, 200, 32), text=False)
        self.assertTrue(mhand.click.call_args.kwargs["glide"])

    def test_reading_drift(self):
        clock = [0.0]
        hand = mock.Mock(rng=random.Random(3), at=(20, 30), strokes=None, bounds=(0, 0, 1920, 1080))
        hand.now.side_effect = lambda: clock[0]

        def fake_wait(lo, hi_v=None):
            clock[0] += lo if hi_v is None else hand.rng.uniform(lo, hi_v)

        drifts = []

        def fake_follow(plan, **kw):
            start_t = clock[0]
            clock[0] += plan[-1][0]
            hand.at = (round(plan[-1][1]), round(plan[-1][2]))
            drifts.append((start_t, clock[0], plan))

        hand.wait.side_effect = fake_wait
        hand.follow.side_effect = fake_follow
        page = mock.Mock()
        page.evaluate.return_value = True
        ui = record.Ui(hand, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)

        def read(*a, **kw):  # each pause on its own: no cooldown carried over from the one before
            ui._drift_free = None
            ui.read(*a, **kw)

        # Below 0.30 s threshold: never drifts.
        for _ in range(30):
            clock[0] = 0.0
            hand.at = (20, 30)
            read(0.28, 0.28)
        hand.follow.assert_not_called()

        # drift=False suppresses drift even on long reads.
        for _ in range(30):
            clock[0] = 0.0
            hand.at = (20, 30)
            read(0.90, 0.90, drift=False)
        hand.follow.assert_not_called()

        # Short 0.35 s pauses (>= 0.30 s) now drift with >= 0.06 s tail.
        drifts.clear()
        for _ in range(200):
            clock[0] = 0.0
            hand.at = (20, 30)
            read(0.35, 0.35)
        self.assertGreater(len(drifts), 60)

        # A pointer that has lain past its patience mostly stays; one that just moved mostly drifts.
        ui._patience = lambda: 0.6
        drifts.clear()
        margins = []
        after_still, after_motion = [], []
        for i in range(800):
            clock[0] = 0.0
            hand.at = (20, 30)
            hand.moved = -2.0 if i % 2 else -0.1
            before = len(drifts)
            read(0.50, 0.50)
            (after_still if i % 2 else after_motion).append(len(drifts) > before)
            if len(drifts) > before:
                start_t, end_t, plan = drifts[-1]
                self.assertGreaterEqual(start_t, 0.04 - 1e-9)
                margins.append(clock[0] - end_t)
                self.assertLessEqual(math.dist(plan[-1][1:], (20, 30)), 14.0 + 1e-9)
        hand.moved = None
        self.assertTrue(0.48 <= statistics.mean(after_still) <= 0.62, statistics.mean(after_still))
        self.assertTrue(0.78 <= statistics.mean(after_motion) <= 0.90)
        self.assertGreaterEqual(min(margins), 0.06 - 1e-6)
        self.assertLess(min(margins), 0.14)
        self.assertGreater(statistics.mean(m < 0.22 for m in margins), 0.20)

        # Pauses of 0.90 s and more may run a second shift, when the cooldown of the first has passed.
        seg_counts, long_tails = [], []
        for _ in range(400):
            clock[0] = 0.0
            hand.at = (20, 30)
            before = len(drifts)
            read(1.30, 1.30)
            n_seg = len(drifts) - before
            seg_counts.append(n_seg)
            if n_seg:
                long_tails.append(clock[0] - drifts[-1][1])
        self.assertLess(seg_counts.count(2) / 400, 0.2, seg_counts.count(2) / 400)
        self.assertGreaterEqual(min(long_tails), 0.06 - 1e-6)

        # When the first plan fails same_place, another direction or a shorter one is found.
        drifts.clear()
        calls = [0]

        def fail_wide_once(js, spots):
            calls[0] += 1
            return calls[0] % 2 == 0

        page.evaluate.side_effect = fail_wide_once
        for _ in range(80):
            clock[0] = 0.0
            hand.at = (20, 30)
            calls[0] = 0
            read(0.45, 0.45)  # too short for a reposition, which would ask the page as well
        self.assertGreater(len(drifts), 30)
        for _, _, plan in drifts:
            d = math.dist(plan[-1][1:], (20, 30))
            self.assertTrue(1 - 1e-9 <= d <= 14 + 1e-9)

        # If both plans fail same_place, does not drift.
        hand.follow.reset_mock()
        page.evaluate.side_effect = None
        page.evaluate.return_value = False
        for _ in range(30):
            clock[0] = 0.0
            hand.at = (20, 30)
            read(2.0, 2.0)
        hand.follow.assert_not_called()

    def test_small_shifts_have_no_favourite_length(self):
        hand = mock.Mock(rng=random.Random(31), at=(500, 400), strokes=None)
        page = mock.Mock()
        page.evaluate.return_value = True
        ui = record.Ui(hand, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        plans = [ui._pick_read_drift(0.45, hand.at) for _ in range(4000)]
        nets = [math.dist(p[0][1:], p[-1][1:]) for p in plans]
        seen = [math.dist((500, 400), map(round, p[-1][1:])) for p in plans]
        self.assertTrue(1 - 1e-9 <= min(nets) and max(nets) <= 14 + 1e-9)
        self.assertTrue(2.8 <= statistics.median(nets) <= 3.5, statistics.median(nets))
        self.assertLess(statistics.mean(abs(n - math.sqrt(5)) < 1e-6 for n in seen), 0.15)
        self.assertTrue(0.15 <= statistics.mean(n >= 5 for n in nets) <= 0.30)
        for lo in range(1, 12):  # no empty band between small and large
            self.assertTrue(any(lo <= n < lo + 1 for n in nets), lo)
        times = [p[-1][0] for p in plans]
        self.assertTrue(0.06 <= min(times) and max(times) <= 0.45)
        short = [t for t, n in zip(times, nets) if n < 2]
        long = [t for t, n in zip(times, nets) if n > 7]
        self.assertGreater(statistics.median(long), 2 * statistics.median(short))
        self.assertGreater(len({round(t, 3) for t in times}), 150)

    def test_the_room_there_is_limits_a_small_shift(self):
        hand = mock.Mock(rng=random.Random(32), at=(500, 400), strokes=None)
        page = mock.Mock()
        ui = record.Ui(hand, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        longest = {}
        for room in (2, 5, 12):
            ui.same_place = lambda plan: all(math.dist((500, 400), p[1:]) <= room for p in plan)
            plans = [ui._pick_read_drift(0.45, hand.at) for _ in range(600)]
            self.assertTrue(all(plans))
            longest[room] = max(math.dist((500, 400), p[-1][1:]) for p in plans)
        self.assertTrue(longest[2] <= 2 < 4 < longest[5] <= 5 < 9 < longest[12], longest)
        # Over the browser's own controls it stays short, and a short pause gets a quick one.
        ui.same_place = lambda plan: True
        ui.oy = 500
        self.assertLessEqual(max(math.dist((500, 400), ui._pick_read_drift(0.45, hand.at)[-1][1:]) for _ in range(600)), 6)
        quick = [ui._pick_read_drift(0.08, hand.at) for _ in range(300)]
        self.assertTrue(all(p is None or p[-1][0] <= 0.08 + 1e-9 for p in quick))

    def test_post_click_relaxation_drift(self):
        """Ui.click performs a small post-click drift (~10%) when same_place passes and skips when it fails."""
        hand = mock.Mock(rng=random.Random(41), at=(500, 400), strokes=None, bounds=(0, 0, 1920, 1080))
        page = mock.Mock()
        page.evaluate.return_value = True
        ui = record.Ui(hand, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        durs, nets = [], []
        for _ in range(400):
            hand.follow.reset_mock()
            ui.click((500, 400, 80, 32))
            if hand.follow.called:
                plan = hand.follow.call_args.args[0]
                durs.append(plan[-1][0])
                nets.append(math.hypot(plan[-1][1] - plan[0][1], plan[-1][2] - plan[0][2]))
        self.assertTrue(0.06 <= len(durs) / 400 <= 0.15)
        self.assertTrue(all(0.06 <= d <= 0.45 for d in durs))
        self.assertTrue(all(1.0 - 1e-9 <= n <= 14.0 + 1e-9 for n in nets))
        self.assertGreater(max(nets), 2.5)
        # Uneven gaps between the shifts of a wait.
        gaps = [ui._drift_gap() for _ in range(2000)]
        self.assertTrue(min(gaps) == 0.25 and max(gaps) == 0.75 and 0.45 < statistics.median(gaps) < 0.51)
        # When same_place fails, post-click drift is skipped.
        page.evaluate.return_value = False
        hand.follow.reset_mock()
        for _ in range(100):
            ui.click((500, 400, 80, 32))
        hand.follow.assert_not_called()
        # A press where the pointer already rests reads as stillness, so it drifts more often.
        page.evaluate.return_value = True
        hand.follow.reset_mock()
        hand.at = (540, 416)
        for _ in range(400):
            ui.click((500, 400, 80, 32))
        self.assertTrue(0.19 <= hand.follow.call_count / 400 <= 0.31, hand.follow.call_count)

    def test_drift_plan_goes_one_way_and_keeps_to_its_anchor(self):
        hand = mock.Mock(rng=random.Random(11), at=(500, 400), strokes=None)
        ui = record.Ui(hand, mock.Mock(), mock.Mock(left=0, top=0), None)
        for far, anchor, radius in ((1.5, None, 14), (6, None, 14), (4, (497, 400), 6), (14, (500, 400), 14.8)):
            for _ in range(250):
                plan = ui._drift_plan(far, anchor, radius)
                self.assertEqual(plan[0], (0.0, 500, 400))
                self.assertAlmostEqual(math.dist((500, 400), plan[-1][1:]), far)
                if anchor:
                    self.assertLessEqual(math.dist(anchor, map(round, plan[-1][1:])), radius + 1e-9)
                ux, uy = (plan[-1][1] - 500) / far, (plan[-1][2] - 400) / far
                along = [(x - 500) * ux + (y - 400) * uy for _, x, y in plan]
                self.assertTrue(all(b >= a - 1e-9 for a, b in zip(along, along[1:])))  # no way back
        self.assertIsNone(ui._drift_plan(10, (520, 400), 6))
        self.assertIsNone(ui._drift_plan(14, budget=0.05))

    def test_click_in_place_conditions(self):
        """Ui.click presses where the pointer rests when it is already inside the target box; otherwise it moves."""
        hand = mock.Mock(rng=random.Random(21), at=(711, 363))
        ui = record.Ui(hand, None, mock.Mock(left=0, top=0), None)
        icon = (697, 349, 28, 28)

        # Pointer anywhere inside the icon -> clicks in place, whatever the aim would have been.
        for _ in range(100):
            ui.click(icon)
            self.assertEqual(hand.click.call_args.args[:2], (711, 363))

        # 2 px in from the left edge still counts as inside.
        hand.at = (699, 363)
        for _ in range(20):
            ui.click(icon)
            self.assertEqual(hand.click.call_args.args[:2], (699, 363))

        # Just outside the 2 px inset -> moves to the aimed point.
        hand.at = (698, 363)
        moved = 0
        for _ in range(50):
            ui.click(icon)
            moved += hand.click.call_args.args[:2] != (698, 363)
        self.assertEqual(moved, 50)

        # text=True never clicks in place.
        hand.at = (711, 363)
        moved = 0
        for _ in range(50):
            ui.click(icon, text=True)
            moved += hand.click.call_args.args[:2] != (711, 363)
        self.assertEqual(moved, 50)

        # Wide button: pointer inside -> presses in place.
        hand.at = (585, 320)  # 21.25% of (500, 300, 400, 40)
        wide = (500, 300, 400, 40)
        for _ in range(50):
            ui.click(wide)
            self.assertEqual(hand.click.call_args.args[:2], (585, 320))

        # hand.at is None -> aims normally.
        hand.at = None
        ui.click(icon)
        x, y = hand.click.call_args.args[:2]
        self.assertTrue(697 <= x <= 725 and 349 <= y <= 377)

        # ui.move is unaffected even when already inside the box.
        hand.at = (711, 363)
        ui.move(icon)
        self.assertNotEqual(hand.move.call_args.args[:2], (711, 363))

    def test_overshoot_rate_and_pullback_frames(self):
        """Pullbacks take about 80-120 ms before scaling, sampled at 60 fps."""
        for scale, lo_f, hi_f in ((0.78, 3.5, 6), (1.0, 4.5, 7.5)):
            rng = random.Random(99)
            ov5 = 0
            pframes = []
            for _ in range(500):
                d = rng.uniform(180, 1100)
                pts = hi.plan_move(rng, 200, 300, 200 + d, 300, size=40, scale=scale, bounds=(0, 0, 1920, 1080))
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
                xs = [p[0] for p in s60]
                max_x = max(xs)
                if max_x - (200 + d) > 5.0:
                    ov5 += 1
                    pk_i = xs.index(max_x)
                    last_i = len(s60) - 1
                    while last_i > pk_i and s60[last_i] == s60[last_i - 1]:
                        last_i -= 1
                    pframes.append(last_i - pk_i)
            self.assertTrue(0.12 <= ov5 / 500 <= 0.23)
            self.assertTrue(lo_f <= statistics.median(pframes) <= hi_f)

    def test_overshoot_three_shapes_apex_speed_and_short_skew(self):
        """Overshoots mix 20% hooks, 65% micro and 15% sharp turns with a moving apex."""
        orig_sample = hi._sample_legs
        meta = {}

        def spy(x0, y0, x1, y1, legs, *a, **kw):
            meta["legs"] = [list(lg) for lg in legs]
            return orig_sample(x0, y0, x1, y1, legs, *a, **kw)

        hook_v, micro_v, sharp_v, angles = [], [], [], []
        rng_d = random.Random(707)
        with mock.patch.object(hi, "_sample_legs", spy):
            for s in range(1800):
                d = rng_d.uniform(300, 1100)
                pts = hi.plan_move(random.Random(1000 + s), 200, 300, 200 + d, 300, size=40, scale=0.78, bounds=(0, 0, 1920, 1080))
                legs = meta["legs"]
                if len(legs) > 1 and (200 + legs[0][2]) > (200 + d) + 1e-6:
                    lx, ly = legs[0][2] - d, legs[0][3]
                    miss = math.hypot(lx, ly)
                    ang = abs(math.atan2(ly, lx))
                    dur0 = legs[0][1]
                    overlap = (dur0 - legs[1][0]) / dur0
                    p_pk = max(range(len(pts)), key=lambda i: pts[i][1])
                    vc = 0.0
                    if 0 < p_pk < len(pts) - 1:
                        dt_c = pts[p_pk + 1][0] - pts[p_pk - 1][0]
                        vc = math.hypot(pts[p_pk + 1][1] - pts[p_pk - 1][1], pts[p_pk + 1][2] - pts[p_pk - 1][2]) / max(dt_c, 1e-9)
                    if overlap >= 0.28:  # only a hook starts back this early
                        self.assertTrue(overlap <= 0.42)
                        self.assertTrue(0.45 - 1e-6 <= ang <= 0.85 + 1e-6, ang)
                        self.assertTrue(0.06 - 1e-9 <= (pts[-1][0] - dur0) / 0.78 <= 0.15 + 1e-9)
                        _, x, y = pts[p_pk]
                        incoming = math.atan2(y - 300, x - 200)
                        outgoing = math.atan2(300 - y, 200 + d - x)
                        angle = abs(math.degrees(math.remainder(outgoing - incoming, math.tau)))
                        angles.append(angle)
                        self.assertGreaterEqual(vc, 80, s)  # the turn is as quick as its own throw
                        hook_v.append(vc)
                    elif miss <= 14.5:
                        micro_v.append(vc)
                    else:
                        sharp_v.append(vc)
        total = len(hook_v) + len(micro_v) + len(sharp_v)
        # A hook now leaves the way at a smaller angle, so it comes back more sharply.
        self.assertTrue(85 <= min(angles) and max(angles) <= 170, (min(angles), max(angles)))
        self.assertTrue(0.14 <= total / 1800 <= 0.24)
        self.assertTrue(0.14 <= len(hook_v) / total <= 0.27, len(hook_v) / total)
        self.assertTrue(0.55 <= len(micro_v) / total <= 0.75, len(micro_v) / total)
        self.assertTrue(0.08 <= len(sharp_v) / total <= 0.22, len(sharp_v) / total)
        for speeds in (hook_v, micro_v, sharp_v):
            self.assertTrue(300 <= statistics.median(speeds) <= 650)

        # Short moves (< 120 px) sample skew in [0.76, 0.94] so peaks are not stuck at 0.50.
        skews = []
        with mock.patch.object(hi, "_sample_legs", spy):
            for s in range(200):
                hi.plan_move(random.Random(3000 + s), 200, 300, 260, 310, size=40, scale=0.78)
                skews.append(meta["legs"][0][5])
        self.assertGreaterEqual(min(skews), 0.76 - 1e-9)
        self.assertLessEqual(max(skews), 0.94 + 1e-9)
        self.assertGreater(max(skews) - min(skews), 0.14)

    def test_mid_freq_tremor_raises_bezier_rms_without_roughness(self):
        """Mid-frequency tremor puts 150-500 px quadratic residual RMS in 1-3 px without degrading velocity roughness."""
        def quad_rms_and_rough(pts):
            t_end = pts[-1][0]
            n60 = int(t_end * 60) + 1
            s60, j = [], 0
            for k in range(n60):
                tk = k / 60.0
                while j < len(pts) - 2 and pts[j + 1][0] < tk:
                    j += 1
                (ta, ax, ay), (tb, bx, by) = pts[j], pts[j + 1]
                u = max(0.0, min(1.0, (tk - ta) / max(tb - ta, 1e-9)))
                s60.append((round(ax + (bx - ax) * u), round(ay + (by - ay) * u)))
            vs = [math.hypot(s60[i][0] - s60[i - 1][0], s60[i][1] - s60[i - 1][1]) * 60.0 for i in range(1, len(s60))]
            dvs = [vs[i] - vs[i - 1] for i in range(1, len(vs))]
            rough = math.sqrt(sum(d * d for d in dvs) / len(dvs)) / max(statistics.mean(vs), 1.0)
            x0, y0 = s60[0]
            dist = math.hypot(s60[-1][0] - x0, s60[-1][1] - y0)
            ux, uy = (s60[-1][0] - x0) / dist, (s60[-1][1] - y0) / dist
            proj = [(px - x0) * ux + (py - y0) * uy for px, py in s60]
            lat = [-(px - x0) * uy + (py - y0) * ux for px, py in s60]
            pk_p = max(range(len(proj)), key=proj.__getitem__)
            p_sub, l_sub = proj[:pk_p + 1], lat[:pk_p + 1]
            us = [p / max(p_sub[-1], 1.0) for p in p_sub]
            # Solve 3x3 normal equations for quadratic fit a*u^2 + b*u + c.
            m = [[sum(u ** (r + c) for u in us) for c in range(3)] for r in range(3)]
            rhs = [sum(y * (u ** r) for u, y in zip(us, l_sub)) for r in range(3)]
            for col in range(3):
                piv = max(range(col, 3), key=lambda r: abs(m[r][col]))
                m[col], m[piv] = m[piv], m[col]
                rhs[col], rhs[piv] = rhs[piv], rhs[col]
                for r in range(col + 1, 3):
                    f = m[r][col] / m[col][col]
                    for c in range(col, 3):
                        m[r][c] -= f * m[col][c]
                    rhs[r] -= f * rhs[col]
            coef = [0.0, 0.0, 0.0]
            for r in (2, 1, 0):
                coef[r] = (rhs[r] - sum(m[r][c] * coef[c] for c in range(r + 1, 3))) / m[r][r]
            sq = [(y - (coef[0] + coef[1] * u + coef[2] * u * u)) ** 2 for u, y in zip(us, l_sub)]
            return math.sqrt(sum(sq) / len(sq)), rough

        orig_sample = hi._sample_legs

        single = []

        def sample_no_tremor(x0, y0, x1, y1, legs, phase, side, waves, s2, wobble=1.0, s2_blend=0.05,
                             tremor=0.0, waves2=0.0, phase2=0.0, pace_wobble=0.0015):
            single.append(len(legs) == 1)
            return orig_sample(x0, y0, x1, y1, legs, phase, side, waves, s2, wobble, s2_blend, 0.0, 0.0, 0.0,
                               pace_wobble=pace_wobble)

        rmss_on, roughs_on, rmss_off, roughs_off = [], [], [], []
        for s in range(300):
            d = random.Random(7000 + s).uniform(150, 500)
            pts_on = hi.plan_move(random.Random(8000 + s), 200, 300, 200 + d, 300, size=40, scale=0.78, bounds=(0, 0, 1920, 1080))
            r_on, v_on = quad_rms_and_rough(pts_on)
            with mock.patch.object(hi, "_sample_legs", sample_no_tremor):
                pts_off = hi.plan_move(random.Random(8000 + s), 200, 300, 200 + d, 300, size=40, scale=0.78, bounds=(0, 0, 1920, 1080))
            r_off, v_off = quad_rms_and_rough(pts_off)
            if not single[-1]:
                continue  # a correction bends the path far more than the tremor does
            rmss_on.append(r_on)
            roughs_on.append(v_on)
            rmss_off.append(r_off)
            roughs_off.append(v_off)
        self.assertTrue(1.1 <= statistics.median(rmss_on) <= 3.0)
        self.assertGreater(statistics.median(rmss_on), statistics.median(rmss_off) + 0.35)
        self.assertLessEqual(statistics.median(roughs_on), statistics.median(roughs_off) + 0.02)

    def test_warm_type_reuses_plan_deterministically(self):
        """Hand.warm_type pre-plans in background; matching type() reuses it with deterministic seed."""
        def make_hand(seed):
            hand = object.__new__(hi.Hand)
            hand.rng, hand.log, hand.t0 = random.Random(seed), [], 0
            hand.speed, hand.typing_habits, hand.strokes = hi.SPEEDS["fast"], None, None
            hand.at = (100, 100)
            hand.check = hand.wait = lambda *a, **kw: None
            hand._strokes = lambda events: [(e["gap"], "down", e["s"]) for e in events]
            hand.played = []
            hand._play = lambda acts, **kw: hand.played.append(acts)
            return hand

        calls = []

        def fake_plan(text, seed, paste_code=False, wpm=95, habits=None, **knobs):
            calls.append((text, seed, wpm, knobs))
            return [dict(k="char", ch=c, gap=80, hold=55, s=seed) for c in text]

        with mock.patch.object(hi, "plan_typing", side_effect=fake_plan):
            h1, h2 = make_hand(77), make_hand(77)
            ui1 = record.Ui(h1, None, mock.Mock(left=0, top=0), None)
            ui1.warm_type("on target", typo=0)
            h2.warm_type("on target", typo=0)
            h1.type("on target", typo=0)
            h2.type("on target", typo=0)
            self.assertEqual(len(calls), 2)
            self.assertEqual(h1.played, h2.played)
            # Mismatched parameters do not steal an unrelated warmed entry; matching call still reuses it.
            h1.warm_type("alpha", typo=0)
            h1.type("beta", typo=0)
            h1.type("alpha", typo=0)
            self.assertEqual(len(calls), 4)
            # Background exception propagates on matching type().
            with mock.patch.object(hi, "plan_typing", side_effect=RuntimeError("node boom")):
                h1.warm_type("fail")
                with self.assertRaisesRegex(RuntimeError, "node boom"):
                    h1.type("fail")

    def test_same_place_allows_chrome_and_handles_evaluate_error(self):
        hand = mock.Mock(rng=random.Random(5), at=(90, 50), strokes=None, bounds=(0, 0, 1920, 1080))
        hand.now.return_value = 0
        page = mock.Mock()
        ui = record.Ui(hand, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        ui.ox, ui.oy, ui.dpr = 0, 110, 1.0

        # Evaluate error (e.g. Execution context destroyed during reload) allows <= 6 px on-screen drifts
        # and toolbar drifts, while rejecting > 6 px drifts, a way into the tabs and off-screen plans.
        page.evaluate.side_effect = RuntimeError("Execution context was destroyed")
        self.assertTrue(ui.same_place([(0, 200, 200), (0.2, 203, 204)]))
        self.assertTrue(ui.same_place([(0, 90, 50), (0.2, 92, 52)]))
        self.assertFalse(ui.same_place([(0, 90, 50), (0.2, 99, 50)]))
        self.assertFalse(ui.same_place([(0, 90, 43), (0.2, 90, 39)]))
        self.assertTrue(ui.same_place([(0, 90, 30), (0.2, 90, 33)]))
        self.assertFalse(ui.same_place([(0, 90, 108), (0.2, 90, 111)]))  # onto the page
        self.assertFalse(ui.same_place([(0, 200, 200), (0.2, 208, 200)]))
        self.assertFalse(ui.same_place([(0, -5, 50), (0.2, -3, 50)]))
        self.assertFalse(ui.same_place([(0, 1919, 200), (0.2, 1921, 200)]))

        # The browser's own controls are judged here; the page is asked only about itself.
        captured = []
        page.evaluate.side_effect = lambda js, spots: captured.append((js, spots)) or True
        self.assertTrue(ui.same_place([(0, 90, 50), (0.2, 93, 52)]))
        self.assertFalse(ui.same_place([(0, 90, 76), (0.2, 93, 45)]))
        self.assertEqual(captured, [])
        self.assertTrue(ui.same_place([(0, 90, 150), (0.2, 93, 152)]))
        js, spots = captured[-1]
        self.assertEqual(spots, [[90.0, 40.0], [93.0, 42.0]])
        if shutil.which("node"):
            script = (
                "const fn = " + js + ";\n"
                "global.window = { innerWidth: 1200, innerHeight: 800 };\n"
                "const elA = { id: 'a' }, elB = { id: 'b' };\n"
                "const child = host => ({ closest: s => s.split(',').includes('button') ? host : null });\n"
                "global.document = { elementFromPoint: (x, y) => (x < 0 || y < 0 || x >= 1200 || y >= 800) ? null : (x < 500 ? elA : (x < 900 ? elB : null)) };\n"
                "const out = {\n"
                "  chrome: fn([[90, -60], [93, -58]]),\n"
                "  cross: fn([[90, -2], [90, 2]]),\n"
                "  same: fn([[100, 100], [104, 102]]),\n"
                "  diff: fn([[499, 100], [501, 100]]),\n"
                "  all_null: fn([[950, 100], [954, 102]]),\n"
                "};\n"
                "document.elementFromPoint = x => child(x < 500 ? elA : elB);\n"
                "out.siblings = fn([[480, 100], [483, 101]]);\n"
                "out.hosts = fn([[499, 100], [501, 100]]);\n"
                "console.log(JSON.stringify(out));\n"
            )
            r = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
            res = json.loads(r.stdout)
            self.assertEqual(res, {"chrome": True, "cross": False, "same": True, "diff": False,
                                   "all_null": True, "siblings": True, "hosts": False})

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_same_place_hosts_and_bare_panel_shift(self):
        captured = []
        page = mock.Mock()
        page.evaluate.side_effect = lambda js, spots: captured.append(js) or True
        ui = record.Ui(mock.Mock(strokes=None), page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        ui.same_place([(0, 10, 10), (0.2, 11, 10)])
        for part in (".ant-select-selector", ".ant-select-item", ".viztype-selector-container"):
            self.assertIn(part, captured[-1])
        # x picks the element: two bare ones of one panel, then a button.
        script = (
            "global.window = { innerWidth: 1200, innerHeight: 800 };\n"
            "const panel = {}, button = {};\n"
            "const bare = () => ({ closest: s => s.includes('tabpanel') ? panel : null });\n"
            "const a = bare(), b = bare(), c = { closest: () => button };\n"
            "a.cursor = b.cursor = 'auto';\n"
            "const d = { ...bare(), cursor: 'text' }, e = { closest: s => s.includes('[title]') || s.includes('tabpanel') ? panel : null };\n"
            "global.getComputedStyle = el => el;\n"
            "global.document = { elementFromPoint: (x, y) => y > 50 ? (x < 500 ? a : y > 90 ? e : d)\n"
            "  : x < 500 ? a : (x < 900 ? b : c) };\n"
            "const fn = " + captured[-1] + ";\n"
            "console.log(JSON.stringify([fn([[499, 9], [501, 9]]), fn([[495, 9], [504, 9]]), fn([[494, 9], [505, 9]]),"
            " fn([[899, 9], [901, 9]]), fn([[497, 60], [502, 60]]), fn([[497, 99], [502, 99]])]));\n"
        )
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
        # Within 10 px; not onto a button, another pointer shape or something with a tooltip.
        self.assertEqual(json.loads(r.stdout), [True, True, False, False, False, False])

    def test_reposition_lands_on_bare_page_only(self):
        hand = mock.Mock(rng=random.Random(9), at=(600, 400), strokes=None, bounds=(0, 0, 1920, 1080),
                         speed=hi.SPEEDS["fast"], mouse_habits=hi.PLAIN)
        page = mock.Mock()
        ui = record.Ui(hand, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        page.evaluate.side_effect = lambda js, arg: "blank" if arg[0][0] > 600 else ""
        spans = []
        for _ in range(200):
            plan = ui._reposition_plan()
            if plan:
                self.assertGreater(plan[-1][1], 600)
                spans.append(math.dist((600, 400), plan[-1][1:]))
        self.assertGreater(len(spans), 180)
        self.assertTrue(all(11 <= d <= 91 for d in spans))
        self.assertTrue(30 <= statistics.median(spans) <= 55)
        # Six in ten lean towards the next target.
        page.evaluate.side_effect = lambda js, arg: "blank"
        towards = sum(ui._reposition_plan(toward=(1500, 400))[-1][1] > 600 for _ in range(400)) / 400
        self.assertTrue(0.70 <= towards <= 0.90)
        page.evaluate.side_effect = lambda js, arg: ""
        self.assertIsNone(ui._reposition_plan())
        # At most seven a take, and none with recorded strokes.
        page.evaluate.side_effect = lambda js, arg: "blank"
        self.assertEqual(sum(bool(ui._reposition(1.0)) for _ in range(20)), 7)
        ui._repositions, hand.strokes = 0, mock.Mock()
        self.assertIsNone(ui._reposition(1.0))

    def test_click_moves_off_a_tooltip_first(self):
        clock, shown = [0.0], [3]
        hand = mock.Mock(rng=random.Random(4), at=(600, 200), strokes=None, bounds=(0, 0, 1920, 1080),
                         speed=hi.SPEEDS["fast"], mouse_habits=hi.PLAIN)
        hand.now.side_effect = lambda: clock[0]
        hand.wait.side_effect = lambda lo, hi_v=None: clock.__setitem__(0, clock[0] + lo)
        page = mock.Mock()

        def evaluate(js, arg):
            if js == record.BLANK_JS:
                return "blank"
            if js == record.COVERED_JS:
                shown[0] -= 1
                return "covered" if shown[0] >= 0 else ""
            return False

        page.evaluate.side_effect = evaluate
        ui = record.Ui(hand, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        ui.click((600, 250, 80, 30))
        self.assertEqual([c[0] for c in hand.method_calls if c[0] in ("follow", "click")], ["follow", "click"])
        self.assertTrue(60 <= math.dist((600, 200), hand.follow.call_args.args[0][-1][1:]) <= 161)
        self.assertLess(clock[0], 1.5)
        # A tooltip that stays is given 1.5 s, and the click still happens.
        shown[0], clock[0] = 10 ** 6, 0.0
        ui.click((600, 250, 80, 30))
        self.assertTrue(1.5 <= clock[0] <= 1.6)
        # The reload button is above the page: no tooltip check, no detour.
        ui.oy, clock[0] = 108.75, 0.0
        hand.reset_mock()
        ui.click((81, -38, 27, 27))
        self.assertEqual([c[0] for c in hand.method_calls if c[0] in ("follow", "click")], ["click"])
        self.assertEqual(clock[0], 0.0)

    def test_a_target_is_aimed_at_after_the_page_stops_moving_it(self):
        seen = []
        target = mock.Mock()
        target.evaluate.side_effect = lambda *a, **kw: seen.append("rest")
        target.bounding_box.side_effect = lambda: seen.append("box") or {"x": 600, "y": 300, "width": 80, "height": 30}
        hand = mock.Mock(rng=random.Random(4), at=(100, 100), strokes=mock.Mock())
        ui = record.Ui(hand, mock.Mock(), SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        for call in lambda: ui.click(target), lambda: ui.move(target), lambda: ui.drag(target, (5, 5)):
            seen.clear()
            call()
            self.assertEqual(seen[:2], ["rest", "box"])
        target.evaluate.side_effect = RuntimeError("the page is reloading")
        ui.click(target)
        self.assertEqual(seen[-1], "box")

    def test_a_dialog_that_zooms_in_is_waited_for_in_a_browser(self):
        try:
            from playwright.sync_api import sync_playwright
            pw = sync_playwright().start()
        except ImportError:
            self.skipTest("needs playwright")
        self.addCleanup(pw.stop)
        try:
            browser = pw.chromium.launch()
        except Exception:
            self.skipTest("needs playwright's Chromium")
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1000, "height": 700})
        page.set_content("""<style>
            @keyframes zoom { from { transform: scale(.1) } } @keyframes spin { to { transform: rotate(1turn) } }
            @keyframes fade { from { opacity: 0 } }
            #dialog { position: absolute; left: 200px; top: 100px; width: 500px; height: 300px; transform-origin: 900px 0 }
            #dialog.in { animation: zoom .4s } button { position: absolute; left: 400px; top: 250px; width: 60px; height: 30px }
            </style><div id=dialog><button>Save</button></div>""")
        save, ends = page.get_by_role("button", name="Save"), (600, 350, 60, 30)
        ui = record.Ui(mock.Mock(rng=random.Random(4), at=(5, 5), strokes=mock.Mock()), page,
                       SimpleNamespace(left=0, top=0, right=1000, bottom=700), None)
        page.evaluate("dialog.className = 'in'")
        self.assertNotEqual(ui.box(save), ends)  # on its way
        ui.click(save)
        x, y = ui.hand.click.call_args.args[:2]
        self.assertTrue(600 <= x <= 660 and 350 <= y <= 380, (x, y))
        self.assertEqual(ui.box(save), ends)
        # What never ends or only fades is not waited for, and a long move only for so long.
        for animation, least, most in ("spin 1s infinite", 0, 0), ("fade 5s", 0, 0), ("zoom 9s", 1, 1):
            page.evaluate("a => { dialog.className = ''; dialog.style.animation = a }", animation)
            self.assertTrue(least <= save.evaluate(record.AT_REST_JS, 100) <= most, animation)

    def test_reaim_moves_a_pointer_that_rests_off_middle(self):
        hand = mock.Mock(rng=random.Random(6), at=(610, 310), strokes=None)
        ui = record.Ui(hand, None, mock.Mock(left=0, top=0), None)
        card = (600, 300, 120, 100)
        for _ in range(50):
            ui.click(card, reaim=True)
            self.assertTrue(14 <= math.dist((610, 310), hand.click.call_args.args[:2]) <= 36)
        hand.at = (662, 352)
        ui.click(card, reaim=True)
        self.assertEqual(hand.click.call_args.args[:2], (662, 352))

    def test_far_and_small_targets_take_longer(self):
        """The difficulty factor stretches a throw that has a target; a loose one is left alone."""
        dist, seen = 1000, 0
        factor = lambda size: 0.80 + 0.06 * math.log2(dist / size + 1)
        legs = []
        orig = hi._sample_legs
        with mock.patch.object(hi, "_sample_legs", lambda *a, **kw: legs.append(len(a[4])) or orig(*a, **kw)):
            for s in range(100):
                legs.clear()
                near, far = (hi.plan_move(random.Random(s), 0, 300, dist, 300, size=size)[-1][0] for size in (200, 60))
                if set(legs) == {1}:  # straight onto the target: nothing else depends on the size here
                    self.assertAlmostEqual(far / near, factor(60) / factor(200), places=6)
                    seen += 1
                legs.clear()
                near, far = (hi.plan_move(random.Random(s), 0, 300, dist, 300, size=size, loose=True)[-1][0] for size in (200, 60))
                if set(legs) == {1}:
                    self.assertEqual(near, far)
        self.assertGreater(seen, 20)

    def test_aim_stops_short_on_the_side_it_came_from(self):
        hand = mock.Mock(rng=random.Random(12))
        ui = record.Ui(hand, None, mock.Mock(left=0, top=0), None)

        def mean(at):
            hand.at = at
            points = [ui._aim_box(800, 500, 180, 50)[:2] for _ in range(3000)]
            return (statistics.mean(x - 800 for x, _ in points) / 180, statistics.mean(y - 500 for _, y in points) / 50)

        self.assertTrue(0.36 <= mean((100, 525))[0] <= 0.44)
        self.assertTrue(0.56 <= mean((1700, 525))[0] <= 0.64)
        self.assertTrue(0.56 <= mean((890, 1000))[1] <= 0.64)
        self.assertTrue(0.48 <= mean((890, 525))[0] <= 0.52)  # already inside: no side

    def test_shifts_to_nowhere_are_unhurried(self):
        hand = mock.Mock(rng=random.Random(13), at=(610, 310), strokes=None, bounds=None,
                         speed={"mouse": 0.5}, mouse_habits=hi.PLAIN)
        ui = record.Ui(hand, None, mock.Mock(left=0, top=0), None)
        with mock.patch.object(hi, "plan_move", return_value=[]) as planned:
            for _ in range(200):
                ui._loose_plan((650, 310))
        scales = [c.args[6] for c in planned.call_args_list]
        self.assertTrue(0.9 <= min(scales) < 1.0 and 1.4 < max(scales) <= 1.5)
        # The short move of a reaim is as slow; any other click is not slowed.
        ui.click((600, 300, 120, 100), reaim=True)
        self.assertTrue(1.8 <= hand.click.call_args.kwargs["slow"] <= 3.0)
        hand.at = (100, 100)
        ui.click((600, 300, 120, 100), reaim=True)
        self.assertNotIn("slow", hand.click.call_args.kwargs)

    def test_reposition_fits_its_pause_and_comes_after_a_long_gap(self):
        clock = [0.0]
        hand = mock.Mock(rng=random.Random(14), at=(600, 400), strokes=None)
        hand.now.side_effect = lambda: clock[0]
        ui = record.Ui(hand, mock.Mock(), SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        ui._reposition_plan = lambda toward=None: [(0, 600, 400), (0.2, 640, 400)]
        # A plan longer than the pause has room for is not counted.
        self.assertIsNone(ui._reposition(1.0, within=0.15))
        self.assertEqual(ui._repositions, 0)
        self.assertFalse(any(ui._reposition(0.0) for _ in range(50)))
        clock[0] = 11.0
        got = 0
        for _ in range(400):
            ui._repositions, ui._shifted = 0, 0.0
            got += bool(ui._reposition(0.0))
        self.assertTrue(0.4 <= got / 400 <= 0.6)

    def test_a_still_pointer_is_not_left_to_wait_long_before_it_drifts(self):
        clock, started = [0.0], []
        hand = mock.Mock(rng=random.Random(15), strokes=None, bounds=(0, 0, 1920, 1080))
        hand.now.side_effect = lambda: clock[0]
        hand.wait.side_effect = lambda lo, hi_v=None: clock.__setitem__(0, clock[0] + lo)
        hand.follow.side_effect = lambda plan, **kw: started.append(clock[0])
        page = mock.Mock()
        page.evaluate.return_value = True
        ui = record.Ui(hand, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        ui._patience = lambda: 0.6  # the pointer has lain longer than that
        for _ in range(200):
            clock[0], hand.at, hand.moved, ui._drift_free = 0.0, (20, 30), -1.0, None
            before = len(started)
            ui.read(1.2, 1.2, reposition=False)
            if len(started) > before:
                self.assertLessEqual(started[before], 0.25 + 1e-9)

    def test_wait_until_tops_up_and_drifts_on_a_bare_page_being_rebuilt(self):
        clock, bare = [0.0], ["blank"]
        hand = mock.Mock(rng=random.Random(16), at=(500, 400), strokes=None, bounds=(0, 0, 1920, 1080), moved=0.0)
        hand.now.side_effect = lambda: clock[0]
        hand.wait.side_effect = lambda lo, hi_v=None: clock.__setitem__(0, clock[0] + lo)
        page = mock.Mock()
        # same_place says no, as while elements are swapped.
        page.evaluate.side_effect = lambda js, *a: bare[0] if js == record.BLANK_JS else False
        ui = record.Ui(hand, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        ui._reposition_plan = lambda toward=None: None
        with mock.patch.object(record.time, "perf_counter", lambda: clock[0]):
            ui.wait_until(lambda: clock[0] >= 3.0, settle=(0.1, 0.1))
            plans = [c.args[0] for c in hand.follow.call_args_list]
            self.assertGreater(len(plans), 1)
            self.assertTrue(all(math.dist((500, 400), p[-1][1:]) <= 4 for p in plans))
            # Over something that would light up, it stays.
            bare[0], clock[0] = "", 0.0
            hand.follow.reset_mock()
            ui.wait_until(lambda: clock[0] >= 3.0, settle=(0.1, 0.1))
            hand.follow.assert_not_called()
            # A settle that ends longer than the pointer's patience after the last move adds one small shift.
            page.evaluate.side_effect = lambda js, *a: True
            for moved, want in ((-1.0, 1), (0.0, 0)):
                clock[0], hand.moved = 0.0, moved
                hand.follow.reset_mock()
                ui._drift_free, ui._patience = None, lambda: 0.6
                ui.wait_until(lambda: True, settle=(0.1, 0.1))
                self.assertEqual(hand.follow.call_count, want)

    def test_a_drift_that_ends_early_does_not_cut_the_throw_off(self):
        legs = [[0.0, 0.4, 800, 0, 0.0, 1.0, 1.0], [0.2, 0.3, 10, 0, 0.0, 1.0, 1.0]]
        pts = hi._sample_legs(0, 0, 810, 0, legs, 0.0, 0.0, 6.0, 0)
        self.assertEqual(pts[-1], (0.4, 810, 0))
        self.assertLess(abs(pts[-1][1] - pts[-2][1]), 2)

    def test_a_short_click_is_no_teleport(self):
        for d in (25, 89, 119):
            for scale in (1.0, 0.9, 0.7):  # the floor holds after the speed scale
                times = [hi.plan_move(random.Random(s), 0, 0, d, 0, 40, scale)[-1][0] for s in range(200)]
                self.assertGreaterEqual(min(times), 0.141 - 1e-9)
        self.assertLess(min(hi.plan_move(random.Random(s), 0, 0, 40, 0, loose=True)[-1][0] for s in range(200)), 0.135)

    def test_short_clicks_spread_with_distance(self):
        medians = []
        for d in (28, 70, 115):
            times = sorted(hi.plan_move(random.Random(s), 0, 0, d, 0, 40, 0.9)[-1][0] for s in range(600))
            self.assertTrue(0.141 - 1e-9 <= times[0] and times[-1] <= 0.316 + 1e-9, (d, times[0], times[-1]))
            self.assertGreater(times[-31] - times[30], 0.05)  # not one frame count
            medians.append(statistics.median(times))
        self.assertTrue(medians[0] < medians[1] < medians[2], medians)

    def test_blank_spots_leave_room_for_the_whole_arrow(self):
        hand = mock.Mock(rng=random.Random(6), at=(564, 1040), strokes=None, bounds=(0, 0, 1920, 1080))
        page = mock.Mock()
        page.evaluate.return_value = "blank"
        ui = record.Ui(hand, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        for at in ((564, 1040), (1900, 20), (15, 600)):
            hand.at = at
            spots = [spot for spot in (ui._blank_spot((12, 90, 28)) for _ in range(500)) if spot]
            self.assertGreater(len(spots), 300)
            self.assertTrue(all(12 <= x <= 1900 and 12 <= y <= 1048 for x, y in spots), at)

    def test_two_backspaces_are_one_finger_pressing_twice(self):
        gaps = []
        for seed in range(200):
            events = [dict(k="char", ch="w", gap=100, hold=60), dict(k="back", gap=100, hold=60),
                      dict(k="back", gap=100, hold=60), dict(k="char", ch="a", gap=100, hold=60)]
            gaps.append(hi.set_pace(events, "a", 90, random.Random(seed))[2]["gap"])
        self.assertTrue(85 <= min(gaps) < 95 and 120 < max(gaps) <= 130, (min(gaps), max(gaps)))

    def test_second_strokes_are_short_and_joined(self):
        orig, seen = hi._sample_legs, {}

        def spy(x0, y0, x1, y1, legs, *a, **kw):
            seen["legs"] = [list(lg) for lg in legs]
            return orig(x0, y0, x1, y1, legs, *a, **kw)

        gaps, overlaps, over, fixed = [], [], 0, 0
        with mock.patch.object(hi, "_sample_legs", spy):
            for s in range(2000):
                hi.plan_move(random.Random(s), 0, 0, 900, 0, size=40)
                legs = seen["legs"]
                if len(legs) == 1:
                    continue
                fixed += 1
                if legs[0][2] > 900:
                    over += 1
                    continue
                gaps.append(math.hypot(900 - legs[0][2], legs[0][3]))
                if len(legs) == 2:
                    overlaps.append((legs[0][1] - legs[1][0]) / legs[0][1])
        self.assertLessEqual(max(gaps), 110 + 1e-6)
        self.assertTrue(60 <= statistics.median(gaps) <= 100, statistics.median(gaps))
        # A third stroke means two corrections, whose second leg joins at 0.12-0.30.
        early = []
        with mock.patch.object(hi, "_sample_legs", spy):
            for s in range(2000):
                hi.plan_move(random.Random(s), 0, 0, 900, 0, size=16)
                legs = seen["legs"]
                if len(legs) == 3 and legs[0][2] <= 900:
                    early.append((legs[0][1] - legs[1][0]) / legs[0][1])
        self.assertTrue(0.12 - 1e-9 <= min(early) < 0.14 and 0.28 < max(early) <= 0.30 + 1e-9, (min(early), max(early)))
        # Every second stroke starts before the first has ended.
        self.assertTrue(0.04 - 1e-9 <= min(overlaps) < 0.06, min(overlaps))
        self.assertTrue(0.25 <= over / fixed <= 0.40, over / fixed)

    def test_repositions_are_spaced_over_the_take(self):
        clock = [0.0]
        hand = SimpleNamespace(rng=random.Random(2), at=(600, 400), strokes=None, t0=0.0, now=lambda: clock[0])
        ui = record.Ui(hand, None, SimpleNamespace(left=0, top=0), None)
        ui._reposition_plan = lambda toward=None: [(0, 600, 400), (0.2, 640, 400)]
        at = []
        for k in range(1, 100):
            clock[0] = k * 0.5
            if ui._reposition(1.0):
                at.append(clock[0])
        self.assertEqual(len(at), 7)
        self.assertGreaterEqual(min(b - a for a, b in zip(at, at[1:])), 4.5)
        self.assertTrue(all(i < 2 + t / 8 for i, t in enumerate(at)))
        self.assertGreater(at[-1], 30)

    def test_a_long_read_leaves_no_long_still_stretch(self):
        clock, still = [0.0], []
        hand = SimpleNamespace(rng=random.Random(3), at=(100, 100), strokes=None, bounds=(0, 0, 1920, 1080),
                               moved=0.0, now=lambda: clock[0])
        hand.wait = lambda lo, hi_v=None: clock.__setitem__(0, clock[0] + (lo if hi_v is None else hand.rng.uniform(lo, hi_v)))

        def follow(plan, **kw):
            still.append(clock[0] - hand.moved)
            clock[0] += plan[-1][0]
            hand.moved = clock[0]

        hand.follow = follow
        page = mock.Mock()
        page.evaluate.return_value = True
        ui = record.Ui(hand, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        long = 0
        for _ in range(400):
            clock[0] = hand.moved = 0.0
            ui._drift_free = None
            still.clear()
            ui.read(1.1, 1.1, reposition=False)
            long += max([*still, clock[0] - hand.moved]) >= 0.8
        self.assertLess(long / 400, 0.3)  # some stay put: the second shift waits for the cooldown
        # On a narrow control only shifts of 2 px stay put, and one is still found.
        ui.same_place = lambda plan: all(math.dist(plan[0][1:], p[1:]) <= 2 for p in plan)
        self.assertTrue(all(ui._pick_read_drift(0.5, (100, 100)) for _ in range(200)))

    def test_small_shifts_wait_for_each_other(self):
        clock, starts = [0.0], []
        hand = SimpleNamespace(rng=random.Random(5), at=(100, 100), strokes=None, moved=0.0, now=lambda: clock[0])
        hand.wait = lambda lo, hi_v=None: clock.__setitem__(0, clock[0] + (lo if hi_v is None else hand.rng.uniform(lo, hi_v)))

        def follow(plan, **kw):
            starts.append((clock[0], clock[0] + plan[-1][0]))
            clock[0] += plan[-1][0]
            hand.moved = clock[0]

        hand.follow = follow
        page = mock.Mock()
        page.evaluate.return_value = True
        ui = record.Ui(hand, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        for _ in range(600):
            ui.read(0.5, 1.4, reposition=False)
        gaps = [b[0] - a[1] for a, b in zip(starts, starts[1:])]
        self.assertGreaterEqual(min(gaps), 0.4 - 1e-9)
        self.assertGreater(sum(g >= 1.0 for g in gaps) / len(gaps), 0.2)
        patience = [ui._patience() for _ in range(3000)]
        self.assertTrue(min(patience) >= 0.35 and max(patience) <= 2.5)
        self.assertTrue(0.82 < statistics.median(patience) < 0.98)
        self.assertGreater(statistics.pstdev(patience), 0.3)

    def test_the_pointer_lies_while_the_hands_are_on_the_keys(self):
        hand = object.__new__(hi.Hand)
        hand.rng, hand.log, hand.vk, hand.t0 = random.Random(5), [], hi.VK, 0
        hand.check = hand._key = hand.press = hand.release = hand.wait = hand.follow = lambda *a, **kw: None
        hand._move_plan = lambda *a, **kw: ([(0.0, 0, 0), (0.1, 5, 5)], {"dwell": 1, "hold": 40})
        hand.strokes = None
        self.assertFalse(hand.on_keys)
        with mock.patch.object(hi.time, "sleep", lambda s: None):
            for back_to_mouse in (lambda: hand.move(5, 5), lambda: hand.click(5, 5)):
                hand.hotkey("ctrl", "back")
                self.assertTrue(hand.on_keys)
                back_to_mouse()
                self.assertFalse(hand.on_keys)
        hand.speed, hand.typing_habits = hi.SPEEDS["fast"], None
        hand._play, hand._strokes = lambda acts, **kw: None, lambda events: []
        with mock.patch.object(hi, "plan_typing", return_value=[dict(k="char", ch="a", gap=100, hold=60)]):
            hand.type("a")
        self.assertTrue(hand.on_keys)

        clock = [0.0]
        mouse = mock.Mock(rng=random.Random(7), at=(120, 60), strokes=None, moved=-9.0, on_keys=True)
        mouse.now.side_effect = lambda: clock[0]
        mouse.wait.side_effect = lambda lo, hi_v=None: clock.__setitem__(0, clock[0] + lo)
        page = mock.Mock()
        page.evaluate.return_value = True
        ui = record.Ui(mouse, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        with mock.patch.object(record.time, "perf_counter", lambda: clock[0]):
            ui.wait_until(lambda: clock[0] >= 3.0, settle=(0.1, 0.1))
        ui.read(2.0, 2.0)
        mouse.follow.assert_not_called()

    def test_a_hook_takes_the_other_side_from_the_last_overshoot(self):
        orig, legs_seen = hi._sample_legs, []

        def spy(x0, y0, x1, y1, legs, *a, **kw):
            legs_seen[:] = [list(leg) for leg in legs]
            return orig(x0, y0, x1, y1, legs, *a, **kw)

        hand, rng = object.__new__(hi.Hand), random.Random(3)
        hand.rng, hand.strokes, hand.memory, hand.mouse_habits = rng, None, {}, hi.PLAIN
        hand.speed, hand.check, hand.at = hi.SPEEDS["fast"], lambda: None, (200, 500)
        last, hooks, repeats = None, 0, 0
        with mock.patch.object(hi, "_sample_legs", spy):
            for i in range(3000):
                end = (900, 500) if i % 2 else (200, 900)
                hand.at = (200, 500)
                hand._move_plan(*end, 40)
                if len(legs_seen) < 2:
                    continue
                dx, dy = end[0] - 200, end[1] - 500
                far = math.hypot(dx, dy)
                along = (legs_seen[0][2] * dx + legs_seen[0][3] * dy) / far
                if along <= far + 1e-6:
                    continue
                side = (legs_seen[0][2] - dx * along / far, legs_seen[0][3] - dy * along / far)
                if legs_seen[0][1] - legs_seen[1][0] >= 0.28 * legs_seen[0][1] and last:  # a hook
                    hooks += 1
                    repeats += side[0] * last[0] + side[1] * last[1] > 1e-6
                last = side
        self.assertGreater(hooks, 40)
        self.assertEqual(repeats, 0)

    def test_after_the_keys_a_small_touch_comes_before_the_move(self):
        hand = object.__new__(hi.Hand)
        hand.rng, hand.strokes, hand.at = random.Random(4), None, (300, 300)
        waits, plans = [], []
        hand.wait = lambda lo, hi_v=None: waits.append((lo, hi_v))
        hand.follow = lambda plan, **kw: plans.append(plan)
        for _ in range(400):
            hand.on_keys = True
            hand.touch(lambda plan: True)
            self.assertFalse(hand.on_keys)
        # About three in ten go without the nudge; after one, the hand lies still before it throws.
        self.assertEqual(waits.count((0.15, 0.35)), 400)
        self.assertTrue(0.63 <= len(plans) / 400 <= 0.77, len(plans))
        after = [w[0] for w in waits if w != (0.15, 0.35)]
        self.assertEqual(len(after), len(plans))
        self.assertTrue(0.06 <= min(after) and max(after) <= 0.35 and 0.12 <= statistics.median(after) <= 0.16)
        self.assertTrue(all(3 <= math.dist((300, 300), p[-1][1:]) <= 10 and 0.12 <= p[-1][0] <= 0.25 for p in plans))
        # Right before a move there is one short pause: a nudge and a rest would look like two starts.
        waits.clear(), plans.clear()
        for _ in range(400):
            hand.on_keys = True
            hand.touch(lambda plan: True, brisk=True)
            self.assertFalse(hand.on_keys)
        self.assertEqual((plans, waits), ([], [(0.08, 0.22)] * 400))
        # Where every nudge would change something, and without a check, the hand only pauses.
        plans.clear()
        hand.touch(lambda plan: False)
        hand.touch()
        self.assertEqual(plans, [])

        # The page's calls nudge first, checked by same_place, and only after the keys.
        mouse = mock.Mock(rng=random.Random(5), at=(610, 310), strokes=None, on_keys=True)
        ui = record.Ui(mouse, None, mock.Mock(left=0, top=0), None)
        for call, then in ((lambda: ui.move((600, 300)), "move"), (lambda: ui.click((600, 300, 120, 100)), "click"),
                           (lambda: ui.drag((600, 300), (700, 300)), "drag")):
            mouse.reset_mock()
            call()
            self.assertEqual([c[0] for c in mouse.mock_calls][:2], ["touch", then])
            self.assertEqual(mouse.touch.call_args, mock.call(brisk=True))
        ui.back_to_mouse()  # asked for by the flow, as during a wait: the full touch
        self.assertEqual(mouse.touch.call_args, mock.call(ui._quiet_place))
        mouse.on_keys = False
        mouse.reset_mock()
        ui.move((600, 300))
        mouse.touch.assert_not_called()

    def test_back_to_mouse_only_pauses_over_a_page_being_rebuilt(self):
        mouse = mock.Mock(rng=random.Random(5), at=(610, 310), strokes=None, on_keys=True, reloaded_at=None)
        mouse.now.side_effect = lambda: 20.0
        page, state = mock.Mock(), {"ready": "complete", "telling": False}
        page.evaluate.side_effect = lambda js, arg=None: (
            state["ready"] if arg is None else state["telling"] if "telling" in js else True)
        ui = record.Ui(mouse, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        for ready, reloaded, want in (("complete", None, ui._quiet_place), ("loading", None, None),
                                      ("complete", 19.5, None), ("complete", 20.0 - record.RELOAD, ui._quiet_place)):
            state["ready"], mouse.reloaded_at = ready, reloaded
            ui.back_to_mouse()
            self.assertEqual(mouse.touch.call_args, mock.call(want), (ready, reloaded))
        # A nudge that stays over one element may still not end on an icon with a tooltip.
        plan = [(0, 610, 310), (0.2, 616, 312)]
        self.assertTrue(ui._quiet_place(plan))
        state["telling"] = True
        self.assertFalse(ui._quiet_place(plan))

    def test_the_reload_shortcut_is_noted(self):
        hand = object.__new__(hi.Hand)
        hand.rng, hand.vk, hand.reloaded_at, hand.log, hand.t0 = random.Random(5), hi.VK, None, [], 0
        hand.check, hand._key, hand._scan, hand.now = lambda: None, lambda *a, **kw: None, lambda ch: 65, lambda: 7.0
        with mock.patch.object(hi.time, "sleep", lambda s: None):
            hand.hotkey("ctrl", "a")
            self.assertIsNone(hand.reloaded_at)
            hand.hotkey("ctrl", "r")
            self.assertEqual(hand.reloaded_at, 7.0)
        self.assertEqual([set(a) for a in hand.log], [{"k", "t"}] * 2)  # that keys were used, not which

    def test_a_click_in_place_does_not_wait_twice(self):
        def waited(**how):
            hand = object.__new__(hi.Hand)
            hand.rng, hand.log, hand.t0, hand.strokes, hand.at = random.Random(5), [], 0, None, (50, 50)
            hand.speed, hand.mouse_habits, got = hi.SPEEDS["fast"], hi.PLAIN, []
            hand.check = hand.press = hand.release = hand.follow = lambda *a, **kw: None
            hand.wait = lambda lo, hi_v=None: got.append(lo)
            with mock.patch.object(hi.time, "sleep", lambda s: None):
                for _ in range(300):
                    hand.click(50, 50, **how)
            return [w for w in got if w != 0.08]  # 0.08: after the release

        self.assertTrue(all(0 <= w <= 0.02 for w in waited(stayed=True)))
        self.assertGreater(max(waited()), 0.16)
        for at, stayed in ((610, 310), True), ((100, 100), False):
            mouse = mock.Mock(rng=random.Random(5), at=at, strokes=None, on_keys=False)
            record.Ui(mouse, None, mock.Mock(left=0, top=0), None).click((600, 300, 120, 100))
            self.assertEqual(mouse.click.call_args.kwargs.get("stayed", False), stayed)

    def test_a_click_after_a_hover_does_not_ask_again_whether_the_target_rests(self):
        mouse = mock.Mock(rng=random.Random(5), at=(100, 100), strokes=None, on_keys=False)
        mouse.move.side_effect = lambda x, y, size, **kw: setattr(mouse, "at", (round(x), round(y)))
        ui, asked = record.Ui(mouse, None, mock.Mock(left=0, top=0), None), []
        ui._let_rest = asked.append
        target = 600, 300, 120, 100
        ui.move(target)
        self.assertEqual(asked, [target])
        ui.click(target)
        self.assertEqual(asked, [target])
        self.assertTrue(mouse.click.call_args.kwargs["stayed"])
        ui.click((900, 300, 120, 100))  # somewhere else
        self.assertEqual(len(asked), 2)
        mouse.at = 650, 350  # on the target, but not by move(): it may just have come up there
        ui.click(target)
        self.assertEqual(len(asked), 3)

    def test_a_reposition_waits_for_the_last_shift_and_does_not_start_sticking(self):
        clock = [0.0]
        hand = mock.Mock(rng=random.Random(6), at=(600, 400), strokes=None, bounds=(0, 0, 1920, 1080), moved=0.0,
                         speed={"mouse": 1.0}, mouse_habits=hi.PLAIN, on_keys=False)
        hand.now.side_effect = lambda: clock[0]
        hand.wait.side_effect = lambda lo, hi_v=None: clock.__setitem__(0, clock[0] + lo)
        page = mock.Mock()
        page.evaluate.return_value = True
        ui = record.Ui(hand, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        asked = []
        ui._reposition = lambda *a, **kw: asked.append(clock[0])
        ui._drift_free = 100.0
        ui.read(2.0, 2.0)
        with mock.patch.object(record.time, "perf_counter", lambda: clock[0]):
            clock[0] = 0.0
            ui.wait_until(lambda: clock[0] >= 2.0, settle=(0.1, 0.1))
            self.assertEqual(asked, [])
            clock[0], ui._drift_free = 0.0, 1.2  # cooled during the wait: asked then
            ui.wait_until(lambda: clock[0] >= 2.0, settle=(0.1, 0.1))
        self.assertEqual(len(asked), 1)
        self.assertGreaterEqual(asked[0], 1.2)

        for _ in range(200):
            plan = ui._loose_plan((640, 420))
            self.assertEqual(plan[0], (0.0, 600, 400))
            # The speed gathers over the first two frames, and the whole move is seen for 0.14 s or more.
            steps = [math.dist(a[1:], b[1:]) for a, b in zip(plan[:5], plan[1:5])]
            self.assertEqual(steps, sorted(steps))
            self.assertGreaterEqual(math.dist((600, 400), plan[4][1:]), 1.5)
            self.assertGreaterEqual(plan[4][0], 4 / 120 - 1e-9)
            self.assertGreaterEqual(max(t for t, x, y in plan if math.dist((x, y), (640, 420)) > 1), 0.14 - 1e-9)
            self.assertEqual(plan[-1][1:], (640, 420))
            self.assertTrue(all(b[0] > a[0] for a, b in zip(plan, plan[1:])))

    def test_the_first_drift_of_a_read_has_no_fixed_time(self):
        clock, starts = [0.0], []
        hand = mock.Mock(rng=random.Random(8), at=(100, 100), strokes=None, on_keys=False)
        hand.now.side_effect = lambda: clock[0]
        hand.wait.side_effect = lambda lo, hi_v=None: clock.__setitem__(
            0, clock[0] + (lo if hi_v is None else hand.rng.uniform(lo, hi_v)))
        hand.follow.side_effect = lambda plan, **kw: starts.append(clock[0] - hand.moved)
        page = mock.Mock()
        page.evaluate.return_value = True
        ui = record.Ui(hand, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)
        first = []
        for _ in range(1500):
            clock[0], ui._drift_free, starts[:] = 0.0, None, []
            hand.moved = -hand.rng.uniform(0.3, 0.7)
            ui.read(2.0, 2.0, reposition=False)
            first += starts[:1]
        self.assertLess(statistics.mean(0.55 <= s < 0.65 for s in first), 0.3)

    def test_typing_plan_never_erases_what_was_right(self):
        def keys(text):
            return [dict(k="back", gap=100, hold=60) if c == "<" else dict(k="char", ch=c, gap=100, hold=60) for c in text]

        needless, slip, both = keys("on target<<<<<<target"), keys("on tarh<get"), keys("om<n tarh<get<<et")
        self.assertEqual(hi.edits(needless, "on target"), (0, 1))
        self.assertEqual(hi.edits(slip, "on target"), (1, 0))
        self.assertEqual(hi.edits(both, "on target"), (2, 1))
        hand = object.__new__(hi.Hand)
        for fixes, plans, want in (((1, 1), [needless, slip], slip), (None, [needless, keys("on target")], keys("on target")),
                                   (None, [needless] * 400, needless)):
            with mock.patch.object(hi, "plan_typing", side_effect=plans):
                got, n = hand._build_typing_plan(random.Random(1), "on target", False, fixes, None, {})
            self.assertEqual((got, n), (want, hi.edits(want, "on target")[0]))
        with mock.patch.object(hi, "plan_typing", return_value=needless), self.assertRaises(RuntimeError):
            hand._build_typing_plan(random.Random(1), "on target", False, (0, 1), None, {})

    def test_one_start_of_node_plans_many_candidates(self):
        hand, starts, real = object.__new__(hi.Hand), [], subprocess.run

        def run(*a, **kw):
            starts.append(1)
            return real(*a, **kw)

        with mock.patch.object(hi.subprocess, "run", run):
            for seed in range(6):
                rng, slow = random.Random(seed), random.Random(seed)
                starts.clear()
                got, n = hand._build_typing_plan(rng, "target $48,000", False, (1, 1), None, {"wpm": 95})
                self.assertEqual(n, 1)
                self.assertLessEqual(len(starts), 3)  # 12 in 100 plans have one correction
                # The same plan as with a start for each seed, and no more drawn from rng.
                for _ in range(400):
                    one = hi.plan_typing("target $48,000", slow.randrange(1 << 30), wpm=95)
                    if hi.edits(one, "target $48,000") == (1, 0):
                        break
                self.assertEqual((got, rng.getstate()), (one, slow.getstate()))

    def test_move_durations_spread(self):
        times = [hi.plan_move(random.Random(s), 0, 300, 800, 300, size=40, loose=True)[-1][0] for s in range(400)]
        self.assertGreater(statistics.pstdev(times) / statistics.mean(times), 0.15)

    def test_same_hand_keys_keep_apart_in_short_text(self):
        def gaps(a, b):
            out = []
            for seed in range(200):
                events = [dict(k="char", ch=c, gap=20, hold=60) for c in (a, b, a, b)]
                out += [e["gap"] for e in hi.set_pace(events, "abab", 400, random.Random(seed))[1:]]
            return min(out)

        self.assertGreaterEqual(gaps("a", "r"), 55 - 1e-9)  # one hand, two fingers
        first = [hi.set_pace([dict(k="char", ch=c, gap=20, hold=60) for c in " ta"], " ta", 400, random.Random(s))[2]["gap"]
                 for s in range(200)]
        self.assertTrue(65 - 1e-9 <= min(first) < 70)  # the first pair of a word keeps further apart
        self.assertTrue(42 - 1e-9 <= gaps("a", "k") < 45)  # two hands

    def test_wait_until_drifts_only_after_threshold_and_skips_errors(self):
        clock = [0.0]
        hand = mock.Mock(rng=random.Random(7), at=(120, 60), strokes=None, bounds=(0, 0, 1920, 1080))

        def fake_wait(lo, hi=None):
            clock[0] += lo if hi is None else 0.5 * (lo + hi)

        def fake_follow(plan, **kw):
            clock[0] += plan[-1][0]
            hand.at = (round(plan[-1][1]), round(plan[-1][2]))

        hand.wait.side_effect = fake_wait
        hand.follow.side_effect = fake_follow
        page = mock.Mock()
        page.evaluate.return_value = True
        ui = record.Ui(hand, page, SimpleNamespace(left=0, top=0, right=1920, bottom=1080), None)

        with mock.patch.object(record.time, "perf_counter", lambda: clock[0]):
            # Short wait (< 0.28 s): no drift and no evaluate calls.
            clock[0] = 0.0
            self.assertTrue(ui.wait_until(lambda: clock[0] >= 0.25, timeout=5, settle=(0.1, 0.1)))
            hand.follow.assert_not_called()
            page.evaluate.assert_not_called()

            # Long wait (> 0.45 s): drifts 1-14 px and stays within 14 px of the starting spot.
            clock[0] = 0.0
            start_at = hand.at = (120, 60)
            self.assertTrue(ui.wait_until(lambda: clock[0] >= 3.0, timeout=10, settle=(0.1, 0.1)))
            self.assertGreaterEqual(hand.follow.call_count, 2)
            for call in hand.follow.call_args_list:
                plan = call.args[0]
                self.assertTrue(1 - 1e-9 <= math.dist(plan[0][1:], plan[-1][1:]) <= 14 + 1e-9)
                self.assertLessEqual(math.dist(start_at, plan[-1][1:]), 15)

            # Evaluate errors during reload still allow small on-screen drifts without aborting the wait.
            hand.follow.reset_mock()
            page.evaluate.side_effect = RuntimeError("Execution context was destroyed")
            clock[0] = 0.0
            hand.at = (120, 200)
            self.assertTrue(ui.wait_until(lambda: clock[0] >= 3.0, timeout=10, settle=(0.1, 0.1)))
            self.assertGreaterEqual(hand.follow.call_count, 1)

            # Off-screen coordinates during evaluate errors are skipped.
            hand.follow.reset_mock()
            clock[0] = 0.0
            hand.at = (-10, 60)
            self.assertTrue(ui.wait_until(lambda: clock[0] >= 2.0, timeout=10, settle=(0.1, 0.1)))
            hand.follow.assert_not_called()

    def test_type_nudge_is_opt_in(self):
        hand = object.__new__(hi.Hand)
        hand.rng, hand.log, hand.t0 = random.Random(5), [], 0
        hand.speed, hand.typing_habits, hand.strokes = hi.SPEEDS["fast"], None, None
        hand.check = hand.wait = lambda *a, **kw: None
        moved = []
        hand.put = lambda x, y: moved.append((round(x), round(y))) or setattr(hand, "at", (round(x), round(y)))
        hand._play = lambda acts, **kw: None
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

        self.assertTrue(85 <= gap("", "") <= 130)
        self.assertTrue(70 <= gap("0", "0", wpm=90) <= 135)
        # One key with and without Shift: up, Shift, down again.
        for a, b in "$4", "4$", "aA", "Tt", ":;", '"\'', "|\\", "~`", "<,", "+=":
            for wpm in 50, 200:
                self.assertGreaterEqual(gap(a, b, wpm), 150 - 1e-9, (a, b))
        self.assertLess(gap("$", "5", 200), 150)
        self.assertFalse(hi._shift_flips(dict(k="back"), dict(k="back")))
        for ch in 'B~!@#$%^&*()_+{}|:"<>?':
            self.assertTrue(35 <= gap(" ", ch) - gap(" ", "b") <= 110)

    def test_typing_floors_and_repeated_run(self):
        text = "target $48,000"
        all_mins, spread = [], []
        for seed in range(1, 80):
            rng = random.Random(seed)
            events = [dict(k="char", ch=c, gap=rng.uniform(40, 220), hold=70) for c in text]
            # Simulate humantype's slow last '0'
            events[-1]["gap"] = 220.0
            paced = hi.set_pace(events, text, 90, random.Random(seed))
            gaps = [e["gap"] for e in paced[1:]]
            self.assertGreaterEqual(min(gaps), 42 - 1e-9)
            all_mins.append(min(gaps))
            z1, z2 = paced[-2]["gap"], paced[-1]["gap"]
            self.assertTrue(85 <= z1 <= 155 and 85 <= z2 <= 155)
            self.assertTrue(0.84 - 1e-9 <= z2 / z1 <= 1.18 + 1e-9 or z2 in (85, 155))
            spread.append(abs(z2 - z1))
        self.assertGreater(statistics.mean(s > 8 for s in spread), 0.25)  # not the same frame count twice
        self.assertTrue(42 - 1e-9 <= min(all_mins) < 48, min(all_mins))
        # Longer text (>= 15 chars) keeps the 48 ms non-same-finger floor.
        long_text = "target $48,000 on board"
        for seed in range(1, 25):
            rng = random.Random(seed)
            events = [dict(k="char", ch=c, gap=rng.uniform(40, 220), hold=70) for c in long_text]
            paced = hi.set_pace(events, long_text, 95, random.Random(seed))
            self.assertGreaterEqual(min(e["gap"] for e in paced[1:]), 48)

    def test_short_text_rhythm(self):
        """Short phrases (< 15 chars) allow <60 ms cross-hand rolls and 150-260 ms word-boundary pauses."""
        text = "on target"
        cvs, lt60, ge150, wb_ge150, mins = [], 0, 0, 0, []
        for seed in range(400):
            rng = random.Random(seed)
            events = [dict(k="char", ch=c, gap=rng.uniform(55, 195), hold=70) for c in text]
            paced = hi.set_pace(events, text, 95, random.Random(seed + 1000))  # its own draws: the tempo is the first
            gaps = [e["gap"] for e in paced[1:]]
            cvs.append(statistics.pstdev(gaps) / statistics.mean(gaps))
            lt60 += any(g < 60 for g in gaps)
            ge150 += any(g >= 150 for g in gaps)
            wb_ge150 += paced[3]["gap"] >= 150  # ' ' -> 't'
            mins.append(min(gaps))
        self.assertGreaterEqual(statistics.median(cvs), 0.34)
        self.assertGreaterEqual(lt60 / 400, 0.14)
        self.assertGreaterEqual(ge150 / 400, 0.95)
        self.assertGreaterEqual(wb_ge150 / 400, 0.95)
        self.assertLess(min(mins), 48)
        if shutil.which("node"):
            n_cvs, n_lt60, n_ge150 = [], 0, 0
            for seed in range(40):
                paced = hi.plan_typing(text, seed, wpm=95, typo=0, retype=0)
                gaps = [e["gap"] for e in paced[1:]]
                n_cvs.append(statistics.pstdev(gaps) / statistics.mean(gaps))
                n_lt60 += any(g < 60 for g in gaps)
                n_ge150 += any(g >= 150 for g in gaps)
            self.assertGreaterEqual(statistics.median(n_cvs), 0.30)
            self.assertGreaterEqual(statistics.mean(c >= 0.22 for c in n_cvs), 0.95)
            self.assertGreaterEqual(n_lt60 / 40, 0.15)  # keys of two hands keep 42 ms or more apart
            self.assertGreaterEqual(n_ge150 / 40, 0.95)

    def test_every_text_has_its_own_tempo_and_a_correction_takes_extra_time(self):
        def speed(events):
            return (len(events) - 1) / 5 / (sum(e["gap"] for e in events[1:]) / 60000)

        plain, fixed, pauses = [], [], []
        for seed in range(600):
            rng = random.Random(seed)
            keys = [dict(k="char", ch=c, gap=rng.uniform(70, 180), hold=70) for c in "on target"]
            slip = [dict(k="char", ch="y", gap=110, hold=70), dict(k="back", gap=260, hold=70)]
            plain.append(speed(hi.set_pace([dict(e) for e in keys], "on target", 95, random.Random(seed))))
            events = hi.set_pace([dict(e) for e in keys[:5]] + slip + [dict(e) for e in keys[5:]], "on target", 95, random.Random(seed))
            fixed.append(speed(events))
            pauses.append(events[6]["gap"])
        ninths = statistics.quantiles(plain, n=10)
        self.assertTrue(92 <= statistics.median(plain) <= 98, statistics.median(plain))
        self.assertTrue(ninths[0] < 86 and ninths[-1] > 106, ninths)
        self.assertTrue(95 * 0.74 <= min(plain) and max(plain) <= 95 * 1.26, (min(plain), max(plain)))
        self.assertLess(statistics.median(fixed), statistics.median(plain) - 3)
        # The pause before erasing does not follow the tempo.
        self.assertLess(abs(statistics.correlation(pauses, plain)), 0.2)

    def test_the_first_key_waits_for_the_hand_to_come_over(self):
        hand = object.__new__(hi.Hand)
        hand.rng, hand.log, hand.t0, hand.at = random.Random(5), [], 0, None
        hand.speed, hand.typing_habits, hand.strokes = hi.SPEEDS["fast"], None, None
        clock, first = [0.0], []
        hand.down, hand.check, hand.wait = {}, lambda: None, lambda *a: None
        hand._key = lambda vk, up=False: None if up else first.append(clock[0])
        hand._strokes = lambda events: [(events[0]["gap"], "down", 65), (events[0]["gap"] + 50, "up", 65)]
        with mock.patch.object(hi, "plan_typing", return_value=[dict(k="char", ch="a", gap=150, hold=50)]), \
                mock.patch.object(hi.time, "perf_counter", lambda: clock[0]), \
                mock.patch.object(hi.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s)), \
                mock.patch.object(hi, "_sleep_until", lambda t: clock.__setitem__(0, max(clock[0], t))):
            waits = []
            for _ in range(300):
                clock[0] += 5
                hand.moved, hand.on_keys = clock[0], False
                clock[0] += 0.05
                first.clear()
                hand.type("a")
                waits.append(first[0] - hand.moved)
                said = hand.log[-1]
                self.assertEqual((said["waited"], said["behind"]), (0, 0))
                self.assertAlmostEqual(said["first"], waits[-1] * 1000, delta=1)
            self.assertTrue(0.30 - 1e-6 <= min(waits) and max(waits) <= 1.10 + 1e-6, (min(waits), max(waits)))
            self.assertTrue(0.39 <= statistics.median(waits) <= 0.45)
            self.assertGreater(statistics.quantiles(waits, n=10)[-1], 0.60)  # spread, not one usual time
            # A plan that is not ready shows, in the clip's time; a dry run's clock runs faster than the planner.
            for times, want in (1, 2000), (0.5, 2000), (10, 200):
                clock[0] += 5
                hand.moved, hand.on_keys = clock[0], False
                done = mock.Mock()
                done.wait.side_effect = lambda: clock.__setitem__(0, clock[0] + 2)
                events = [dict(k="char", ch="a", gap=150, hold=50)]
                hand._warm = {hand._typing_key("a", False, None, {"wpm": 95}): [(done, {"ok": (events, 0)}, None)]}
                with mock.patch.object(hi.time, "times", times, create=True):
                    hand.type("a")
                self.assertEqual(hand.log[-1]["waited"], want)
                self.assertTrue(0.4 * want < hand.log[-1]["behind"] < want, hand.log[-1])
            # Hands that lie on the keys, and a pointer at rest for long, add nothing.
            for hand.on_keys, rest in (True, 0.05), (False, 3.0):
                clock[0] += 5
                hand.moved = clock[0]
                clock[0] += rest
                now = clock[0]
                first.clear()
                hand.type("a")
                self.assertLessEqual(first[0] - now, 0.15 + 1e-6)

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
