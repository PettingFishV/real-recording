# Motion: presets and measuring

## Speed

`--speed` sets mouse and typing together. Typing speed is effective: first to last key, pauses and corrections included.

| speed | typing | 350-700 px move |
|---|---|---|
| `fast` | 95 wpm | 0.424 s (0.352-0.520 s, 10th-90th percentile) |
| `me` | the user's | the user's own strokes |

`me` is the default once `learn` has 200 clicks or a profile; otherwise `fast`, a planned hand:

Changes to the planned hand (old to new), measured with `realrec measure` where noted. The speed table uses seed 1 and 4000 moves per distance band.

| Feature | Previous | Current |
|---|---|---|
| Corrections, 350-700 px | 25% direct, 60% one, 16% two or more | 80% direct, 18% one, 2% two or more. Corrections start 4.5-8.5% of a leg before it ends, capped at 35 ms before scaling. Previously they could start 160 ms late. |
| Click | 110 ms median setting, after the full plan | 92 ms lognormal median from the last pixel change. A 26% chance of pressing in the last 1-2 px for single clicks on boxes at least 14 px across. Exact points and double clicks settle first. |
| Throw | Smooth easing, direct exponent 0.56-0.70 | Exponent 0.72-0.84 with small waves in speed and direction fading at both ends. Median peak at 37% for 350-700 px. |
| Rest | 4-9 px after every typed passage | No automatic shift after typing. A page read of at least a second has a 20% chance of a 1-3 px shift if it stays on the element. |
| Keys | Repeated keys waited for release | Same QWERTY finger waits at least 115-140 ms between presses. Corrected slips favour nearby letters on other fingers. Finger travel takes priority over requested wpm. |
| Motion events | Even steps of about 8 ms | Random 3-5.5 ms steps with a final step to the endpoint. |
| Container browser | Single tab, hidden bookmarks, no panel | Disposable profile with bookmarks, local Bookmarks and Downloads tabs, a pinned offline Notes extension, avatar and tint2 panel. |
| Start | Screen centre | Seeded position to either side of centre unless the flow sets `START`. |

Moves under 120 px stay single strokes. `SPEEDS` in `human_input.py` sets the presets. `tests/test_plan.py` pins their appearance and tests the distributions.

## The user's own timing

`realrec.py learn` (Windows) records how the user moves and types, never which keys, and cuts the mouse part into strokes. Never start it on your own initiative: it needs the user's explicit wish, then `learn start --yes`. `--mouse-only` leaves the keyboard out. With enough data, clips play the user's own strokes, type like their profile and print `SPEED me`; `--speed fast` gives the preset. Such a clip shows the user's real strokes: say so before it is published. To repeat such a clip use `--profile out/verdict.json` with its seed. It stays a scripted recording: say that it plays the user's strokes, never that the user recorded it. `learn show` tells how close it is, `learn --help` the rest.

## Checking the motion

- `realrec.py track out/clip.mp4` finds the pointer in every frame of the finished video and prints, per move, duration, throw time, distance left after the throw, corrections, curve and peak speed. `actions.json` has the planned values under the same names. Over text and selections the pointer is hard to find; missing frames are filled in between, so check such a move against `actions.json`. `--text X,Y,W,H --chars N --from S --to S` adds the typing speed seen on screen. Needs ffmpeg, `numpy` and `opencv-python-headless`.
- `realrec.py track takes/*/*.mp4` ends with one `REPEATED FRAMES <n> <file>` line per take, best first. A repeated frame inside a fast stroke shows as a stutter. `realrec.py` counts them the same way and keeps a take only at 0.
- `realrec.py measure [--texts sentences.json]` prints the planners' numbers for each preset. Run it after any change to them.

Thresholds of the automatic checks, with the reason for each, are the constants at the top of `scripts/qc.py`.
