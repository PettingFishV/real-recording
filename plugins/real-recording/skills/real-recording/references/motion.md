# Motion: presets and measuring

## Speed

`--speed` sets mouse and typing together. Typing speed is effective: first to last key, pauses and corrections included.

| speed | typing | 350-700 px move |
|---|---|---|
| `fast` | 95 wpm | 0.368 s (0.288-0.497 s, 10th-90th percentile) |
| `me` | the user's | the user's own strokes |

`me` is the default once `learn` has 200 clicks or a profile; otherwise `fast`, a planned hand:

Changes to the planned hand (old to new), measured with `realrec measure` where noted. The speed table uses seed 1 and 4000 moves per distance band.

| Feature | Previous | Current |
|---|---|---|
| Throw duration | Capped near 0.23 s past 500 px (`min(1, dist/500) ** 0.2`) | Grows gently with distance (`0.195 * (dist/300) ** 0.36`, weighted by `(span/dist) ** 0.45`): preset median throw 184 ms (150-350 px), 232 ms (350-700 px), 296 ms (700-1200 px); median peak speed 3.8 px/ms (350-700 px) and 5.9 px/ms (700-1200 px). At a 0.78 fast-flow scale, 1100 px throws land around 220-250 ms (~8,500 px/s median). |
| Corrections, 350-700 px | Every correction waited `[-50, +160] ms` after the throw with a 0.27 s leg | Miss-and-correction strategy kept (~15% overshoot); ~42% pause briefly beside the target (10-160 ms before easing tails), ~58% blend 10-22% into the throw's braking arc; correction legs scale by distance (0.09-0.19 s). `shape()` sees 51% direct, 43% one, 6% two+; median peak at 29% (350-700 px) and 30% (700-1200 px). |
| Click | 110 ms median setting, after the full plan | 92 ms lognormal median from the last pixel change. A 26% chance of pressing in the last 1-2 px for single clicks on boxes at least 14 px across. Exact points and double clicks settle first. |
| Throw shape | Direct exponent 0.56-0.70, miss throw 0.72-0.92 | Exponent 0.86-1.06 with corrections (0.72-0.88 direct), with small waves in speed and direction fading at both ends. |
| Rest | 4-9 px after every typed passage; reading drift only at >= 0.9 s | Post-typing shift is opt-in (`nudge=False` default). A page read of at least 0.6 s has a 25% chance of a slow 1-3 px drift if it stays on the element. |
| Keys | 22 ms floor; repeated keys scaled `max(floor, gap) * 0.7-0.8`; planner cold start added to lead-in | 48-58 ms non-same-finger floor; backspace repeats 45-65 ms; repeated keys (e.g. `000`) use steady 72-110 ms taps; same-finger different keys wait 85-190 ms. `Hand.type()` absorbs planner startup latency into the initial lead-in without compressing inter-key gaps. |
| Container browser | Single tab, hidden bookmarks, no panel | Disposable profile with bookmarks, local Bookmarks and Downloads tabs, a pinned offline Notes extension, avatar and tint2/lxpanel. |
| Start | Screen centre | Seeded position to either side of centre unless the flow sets `START`. |

Moves under 120 px stay single strokes. `SPEEDS` in `human_input.py` sets the presets. `tests/test_plan.py` pins their appearance and tests the distributions.

## The user's own timing

`realrec.py learn` (Windows) records how the user moves and types, never which keys, and cuts the mouse part into strokes. Never start it on your own initiative: it needs the user's explicit wish, then `learn start --yes`. `--mouse-only` leaves the keyboard out. With enough data, clips play the user's own strokes, type like their profile and print `SPEED me`; `--speed fast` gives the preset. Such a clip shows the user's real strokes: say so before it is published. To repeat such a clip use `--profile out/verdict.json` with its seed. It stays a scripted recording: say that it plays the user's strokes, never that the user recorded it. `learn show` tells how close it is, `learn --help` the rest.

## Checking the motion

- `realrec.py track out/clip.mp4` finds the pointer in every frame of the finished video and prints, per move, duration, throw time, distance left after the throw, corrections, curve and peak speed. `actions.json` has the planned values under the same names. Over text and selections the pointer is hard to find; missing frames are filled in between, so check such a move against `actions.json`. `--text X,Y,W,H --chars N --from S --to S` adds the typing speed seen on screen. Needs ffmpeg, `numpy` and `opencv-python-headless`.
- `realrec.py track takes/*/*.mp4` ends with one `REPEATED FRAMES <n> <file>` line per take, best first. A repeated frame inside a fast stroke shows as a stutter. `realrec.py` counts them the same way and keeps a take only at 0.
- `realrec.py measure [--texts sentences.json]` prints the planners' numbers for each preset. Run it after any change to them.

Thresholds of the automatic checks, with the reason for each, are the constants at the top of `scripts/qc.py`.
