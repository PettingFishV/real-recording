# Mouse and typing model

Every move and every key is planned before it is played. The plan depends only on the flow, the seed, the speed setting and what was learned, so the same seed repeats it.

## The pointer

With `fast`, speed and direction vary slightly along the curve. Moves under 120 px take one stroke. Most longer moves also land directly. Occasional corrections begin while the pointer slows down. Drags are slower and straighter.

On a single click inside a target at least 14 px across in both dimensions, there is a 15% chance of pressing during the last 1-2 px. Double clicks and exact coordinates settle first. A move, click or drag to a locator first waits, 1.5 s at most, until the page has stopped moving it. Where the pointer already rests on the target, the press follows within 0.02 s. After typing or a shortcut the hand pauses 0.08-0.22 s before a move or click. With `ui.back_to_mouse()` it mostly nudges the mouse 3-10 px first, where nothing changes under it, and lies still for 0.06-0.35 s. A click aims a little short of the middle, on the side the pointer comes from, and a far or small target takes slightly longer. While reading a page the pointer may shift 1-14 px, mostly about 3, within one element, and now and then it moves 12-90 px to a bare spot, unhurried.

## The speeds

`--speed` sets the mouse and the typing together.

| | `fast` (default) |
| --- | --- |
| Move of 150-350 px | 256 ms (192-344) |
| Move of 350-700 px | 368 ms (280-480) |
| Move of 700-1200 px | 488 ms (384-624) |
| Moves of 350-700 px with 0 / 1 / 2 or more corrections | 90 / 10 / 0 % |
| Pause for settled clicks, 350-700 px | 99 ms (47-209) |
| Typing, first to last key | 95 wpm |

Median and, in brackets, the 10th to 90th percentile of 4000 planned moves per row. `realrec measure` prints the whole table.

The speeds were set by eye and from a small log of real desktop mouse use. They are quicker than most published averages. The typing is too: a study of 136 million keystrokes found a mean of 52 wpm ([Dhakal et al., CHI 2018](https://doi.org/10.1145/3173574.3174220)). A slower clip reads as hesitant on video, so the default is a practised user.

### Like you: `--speed me`

With recordings from `realrec learn`, no move is computed any more. Each one plays a stroke you once made, of about the same length and direction. It is mirrored where that is closer, and the few pixels missing at its end are spread along the way. Its timing, corrections, pause before the click and button time stay as they were. A target at least 12 px above the bottom of the screen gets, where there is one, a stroke that stays that far off the edge. A stroke comes once per take, scrolling and double clicks use your gaps, and while the viewer reads, the pointer sometimes shifts a little inside the element it is on. Drags are planned. This needs 200 recorded clicks.

Why not just fit the model to you? `realrec blind` asks a classifier to tell moves from your real ones, both as a 60 fps video shows them. 0.5 means it cannot, 1.0 that it always can. Earlier preset, one person on two PCs:

| Moves | 410 recorded clicks | 1713 recorded clicks |
| --- | --- | --- |
| Real ones, from the other half of the recordings | 0.53 | 0.55 |
| `me` | 0.67 | 0.61 |
| `fast` | 0.998 | 0.999 |

The model matched that person's durations and corrections well, and its curves still gave it away. More recordings bring `me` closer.

Until there are 200 clicks, and with `--profile`, the profile changes 21 numbers of the model instead: 13 factors for the mouse and 8 for typing. The typing always comes from the profile. Each number has limits, so that the clip stays easy to follow, and a part without enough data is planned as in `fast`. See [LEARNING.md](./LEARNING.md).

## Typing

The key plan comes from [human-typing](https://github.com/PettingFishV/human-typing) 0.2.0, which is included, unchanged, as one file. It gives each key its own delay and hold time. Keys overlap, words start slower than they continue, and some letters go wrong and are fixed with Backspace. RealRecording then shortens the long thinking pauses and scales the whole plan to the speed above, corrections included. Consecutive keys on one QWERTY finger have a minimum gap drawn from 115-140 ms. Slips favour nearby letters on other fingers.

`fixes=(lo, hi)` picks a plan with that many corrections, so that a clip does not show three typos by chance. `wpm`, `typo`, `retype` and `think` can be set per call.

## From plan to input

In the container the plan is played through XTEST, the X server's own input extension. The window manager and the program receive ordinary pointer and key events, and a web page sees them as trusted. Each step waits for its exact time. If a step comes more than 40 ms late, the take fails its check.

## Measuring a clip

```bash
realrec track out/clip.mp4
```

This finds the pointer in every frame of the finished video and prints for each move: distance, duration, the throw, what was left after it, corrections, curve, path length and peak speed. `take/clip/actions.json` has the planned values under the same names. Over text and selections the pointer is hard to find; missing frames are filled in from both sides, so compare such a move with the plan.

## Changing it

The presets are `SPEEDS` in `human_input.py`; the limits of a profile are in `habits.py`. `tests/test_plan.py` pins the plan for a seed: if you change the model, that test fails until you have looked at a few clips and updated it on purpose.
