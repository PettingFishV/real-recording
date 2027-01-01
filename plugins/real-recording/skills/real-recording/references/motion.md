# Motion: presets and measuring

## Speed

`--speed` sets mouse and typing together. Typing speed is effective: first to last key, pauses and corrections included.

| speed | typing | 350-700 px move |
|---|---|---|
| `fast` | 95 wpm | 0.352 s (0.280-0.448 s, 10th-90th percentile) |
| `me` | the user's | the user's own strokes |

`me` is the default once `learn` has 200 clicks or a profile; otherwise `fast`, a planned hand:

Changes to the planned hand (old to new), measured with `realrec measure` where noted. The speed table uses seed 1 and 4000 moves per distance band.

| Feature | Previous | Current |
|---|---|---|
| Throw duration | Capped near 0.23 s past 500 px (`min(1, dist/500) ** 0.2`) | Grows gently with distance (`0.220 * (dist/300) ** 0.45`, weighted by `(span/dist) ** 0.55`): preset median throw 216 ms (150-350 px), 288 ms (350-700 px), 376 ms (700-1200 px); median peak speed 2.9 px/ms (350-700 px) and 4.1 px/ms (700-1200 px). At a 0.78 fast-flow scale, 1150 px moves land around 347 ms (~6,482 px/s median, <=135 px p95 frame step). |
| Corrections, 350-700 px | Every correction waited `[-50, +160] ms` after the throw with a 0.27 s leg | Miss-and-correction strategy kept; overshoot probability grows with distance (`p_over = (0.18 + 0.15 * far) * (0.75 + 0.5 * small)`, applied to corrective moves and direct moves `>= 250 px`), with `16-36 px` (mode `23`, capped at `min(40, 0.055*dist)` px) blended `6-14%` of `dur0` into a smooth U/J arc so `>5 px` overshoots survive without dead stops; larger targets (`size >= 40`) land in one stroke ~37-58% of the time (`(0.58 - 0.30 * small) * (1 - 0.22 * far)`), and `size >= 36` caps `fixes` at 1; `fixes == 2` remains for `size < 36` with leg 2 overlapping leg 1 by `5-30%` of `prev_d`; non-overshoot leg 1 overlaps leg 0 by `15-36%` of `dur0`, or by `-3-10%` 45% of the time when it is the only correction, so that the last approach shows its own speed peak (scaled by `min(1, own["hit"] ** 0.5)` for learned profiles) with wider leg-1 duration (`0.76-1.30`) and `skew` (`0.68-1.0`). The first leg's duration varies by `lognormal(0, 0.19)` within `0.78-1.55`. On the 19 long moves of one 40 s take, 300 seeds: 24% of moves have a second speed peak (was 4%), duration against distance (log-log) r 0.88 (was 0.94), 99th-percentile peak speed 8,670 px/s (1 of 5700 moves above 10,000). |
| Click | 110 ms median setting, after the full plan | 92 ms lognormal median from the last pixel change. A 26% chance of pressing in the last 1-2 px for single clicks on boxes at least 14 px across. Exact points and double clicks settle first. `Ui.aim()` scatters clicks across `[0.15, 0.85]` with `sigma=0.16` (wide text inputs keep `fx` in `[0.08, 0.32]`). |
| Throw shape | Direct exponent 0.56-0.70, miss throw 0.72-0.92; high-frequency longitudinal wobble (`0.006`, 3.5-5.5 cycles) | Right-skewed exponent `0.84-0.98` with corrections (`0.74-0.88` direct) so median peak lands at 36-37% with a 58-68% deceleration tail; bow capped to `min(70 px, 0.08*dist)` with a minimum natural arc floor of `0.010` of the distance, or `max(18/dist, 0.012)` from 600 px (times `own["bend"]`, at most the cap) and additive S-ripple for `dist >= 250`, `care == 1`, `not loose` (checked across the full sampled curve against `bounds` with 10 px left/top, 16 px right, and 26 px bottom safe margins when endpoints allow, flipping inward or shrinking `|bend|` before sampling); low-frequency longitudinal pace wobble (`0.0015`, 0.9-1.8 cycles, <=2% speed modulation) eliminates 60 fps sawtooth reversals. `Hand.follow()` densifies moving segments to `<= Hand.SUBSTEP` (`2.5 ms` on Windows; `X11Hand.SUBSTEP = 4 ms` paired with `CursorWatch` pausing `xfixes` polling during `X11Hand.follow()` and sleeping `0.10 s` when idle to eliminate Xvfb lock contention), and `_sleep_until()` sleeps to 2 ms before target then busy-waits the final `<= 3 ms`. |
| Rest | 4-9 px after every typed passage; straight 2-3 step reading drift only at >= 0.9 s | Post-typing shift is opt-in (`nudge=False` default). A page read of at least 0.6 s has a 25% chance, and a `wait_until()` past 0.6 s a 35% chance, of one 12-90 px move to bare page, at most two plus one per 8 s of the take, seven in all and 4.5 s apart. Otherwise a read of at least 0.30 s drifts with an 85% chance (always once the pointer has lain still for 0.6 s or the read would leave it still for 0.8 s; a long tail gets one more), in two parts for 65% of reads from 0.9 s. A drift stays over the same element or control, may shift up to 3 px across bare parts of one panel, or lies outside the page viewport. `wait_until()` also keeps its small drifts (~every 0.5 s at 55% probability). A click first moves off a `[role=tooltip]` that covers its target and waits up to 1.5 s for it to go. A move, click or drag to a locator waits up to 1.5 s for animations that move the target to end. |
| Keys | 22 ms floor; repeated keys scaled `max(floor, gap) * 0.7-0.8`; planner cold start added to lead-in | 48-58 ms non-same-finger floor (for short phrases `< 15` chars: 24-52 ms between hands, 55-85 ms between two fingers of one hand, with widened sub-median roll contrast and 150-260 ms word-boundary pauses); backspace repeats 45-65 ms; repeated keys (e.g. `000`) use steady 72-110 ms taps; same-finger different keys wait 85-190 ms. `Hand.type()` absorbs planner startup latency into the initial lead-in without compressing inter-key gaps. |
| Container browser | Single tab, hidden bookmarks, no panel | Disposable profile with bookmarks, local Bookmarks and Downloads tabs, an unpinned offline Notes extension (`pinned_extensions: []`), default Chromium avatar (no custom `avatar_index`), and tint2/lxpanel (opt out per flow with `PANEL = False`). |
| Start | Screen centre | Seeded position to either side of centre unless the flow sets `START`. |

Moves under 120 px stay single strokes. `SPEEDS` in `human_input.py` sets the presets. `tests/test_plan.py` pins their appearance and tests the distributions.

## The user's own timing

`realrec.py learn` (Windows) records how the user moves and types, never which keys, and cuts the mouse part into strokes. Never start it on your own initiative: it needs the user's explicit wish, then `learn start --yes`. `--mouse-only` leaves the keyboard out. With enough data, clips play the user's own strokes, type like their profile and print `SPEED me`; `--speed fast` gives the preset. Such a clip shows the user's real strokes: say so before it is published. To repeat such a clip use `--profile out/verdict.json` with its seed. It stays a scripted recording: say that it plays the user's strokes, never that the user recorded it. `learn show` tells how close it is, `learn --help` the rest.

## Checking the motion

- `realrec.py track out/clip.mp4` finds the pointer in every frame of the finished video and prints, per move, duration, throw time, distance left after the throw, corrections, curve and peak speed. `actions.json` has the planned values under the same names. Over text and selections the pointer is hard to find; missing frames are filled in between, so check such a move against `actions.json`. `--text X,Y,W,H --chars N --from S --to S` adds the typing speed seen on screen. Needs ffmpeg, `numpy` and `opencv-python-headless`.
- `realrec.py track takes/*/*.mp4` ends with one `REPEATED FRAMES <n> <file>` line per take, best first. A repeated frame inside a fast stroke shows as a stutter. `realrec.py` counts them the same way and keeps a take only at 0.
- `realrec.py measure [--texts sentences.json]` prints the planners' numbers for each preset. Run it after any change to them.

Thresholds of the automatic checks, with the reason for each, are the constants at the top of `scripts/qc.py`.
