# Changelog

## Unreleased

- On a page where something always moves, a small shift of the resting hand during the last `ui.read` no longer counts as the last action, and such a page is recognised however often it is drawn. Both refused good takes and kept them from being played slower. Something has to move in every second of the last 5 s, so a short clip of a page that is loading does not count as such a page.
- Typing plans start `node` once for up to 40 candidates instead of once for each, so a short text with `fixes=(1, 1)` is planned in a fraction of a second. The plan for a seed is the same.
- A new check, also with `--dry`, refuses a take in which the first key of a text comes over 150 ms after the hand was ready for it. `actions.json` says for each text how long it waited for its plan (`waited`), when the first key came after the pointer's last move (`first`) and how late that was (`behind`), in ms.
- New: `ui.ready()` in a flow notes that the page can be used. A take in which the next input comes over 2.5 s later is refused. Call it inside the condition of a `ui.wait_until()`.
- After the keys, a move, click or drag starts after a pause of 0.08-0.22 s and no nudge. `ui.back_to_mouse()` in a flow still nudges, but only pauses while the page is rebuilt and for 3 s after Ctrl+R, and never ends on something that may have a tooltip.
- A click where the pointer already rests waits at most 0.02 s before the press, and after `ui.move()` to the same target the click no longer asks again whether the target has stopped moving.
- `--speed me`: a move to a target at least 12 px above the bottom edge of the screen no longer runs onto that edge, unless no recorded stroke alike stays clear of it.
- `--speed me`: `actions.json` notes the recorded pause before each click (`dwell`) and how long the button was held (`hold`), in ms, before any limit.
- A move, click or drag to a locator first waits, 1.5 s at most, until the page has stopped moving it. A click on a button of a dialog that was still zooming in landed beside it and closed the dialog.
- `--speed me`: a pause is drawn once and counted from the click's release or the page's answer, whichever is later. After one, `ui.read(lo, hi)` with `lo` under 0.45 s takes 0.22-0.9 s, mostly about 0.38 s, and a longer draw is made again; other pauses last as long as the flow says. The flow guide now says to start at 0.45 after a click that changes the page.
- `--speed me`: while a page loads, the first small shift comes after 0.65 s or more and is rare; there is none while the page is being rebuilt or on the browser's own controls.
- Planned typing: the same key with and without Shift, such as `$` then `4`, is at least 150-240 ms apart.
- `--speed me`: the pointer shifts in about three of ten longer ones. The shifts are your own recorded ones of 3-14 px; 20-60 px only on bare page in pauses over 1.2 s. A hover and `drift=False` keep the pointer still. The strokes file is cut again once for this.
- `--speed me`: after typing or a shortcut the hand nudges the mouse with a recorded small shift, or a planned one when there is none.
- The first key comes at least 0.30-1.10 s, mostly about 0.42 s, after the pointer last moved.
- Planned typing: each text has its own tempo, 0.78-1.25 times the set speed, which the pauses around a correction do not follow.
- A resting pointer on the browser's own controls shifts at most 6 px and never into the tabs.
- Flows can now call `ui.back_to_mouse()` after typing or using a keyboard shortcut.
- Planned pointer: small shifts of a resting hand are 1-14 px, mostly about 3, as long as the room on the element allows, and take 0.06-0.45 s; they are no longer a few single-pixel steps.
- Planned pointer: after the nudge that follows typing or a shortcut the pointer lies 0.06-0.35 s before it moves off, and three times in ten there is no nudge; a reposition gathers speed over two frames and lasts at least 0.14 s.
- Planned typing: the same key pressed twice in a row is 85-155 ms apart.
- Planned pointer: overshoots mostly continue along the way instead of hooking sideways, and a hook takes the other side from the last overshoot; the pause before a click is a little longer and gliding presses are rarer.
- Planned pointer: after typing or a shortcut the hand nudges the mouse before the next move; a reposition waits for the last small shift, starts without single-pixel sticking, and the first drift of a read no longer comes at a fixed time.
- Planned typing: a correction always fixes something wrong; right text is no longer erased and typed again.
- Planned pointer: small shifts wait for each other, so they no longer come in pairs, and a still pointer waits a different time before one; shifts after a click are rarer.
- Planned pointer: after typing or a shortcut the pointer lies until the next move or click.
- Planned pointer: a long second stroke of a move is slower.
- Planned pointer: move durations vary more, some corrections show their own speed peak, and a resting hand sometimes moves 12-90 px to bare page. A click waits for a tooltip over its target to go.
- Planned typing: in short phrases, keys of one hand are at least 55 ms apart.
- Planned pointer: a click lands a little short of the middle, on the side it came from; far and small targets take slightly longer; shifts to nowhere are two to three times slower and more frequent; the pause before a click is shorter; waits leave the pointer still less often.
- A new check refuses a take in which the speed of a long move jumps from frame to frame, and plays it again slower.
- Planned pointer: a short click takes at least 0.135 s (before the speed scale); a second stroke is shorter and no longer stops in the air; throws pass the target a little more often; a loose move no longer jumps to its end when its last drift ends early.
- Planned pointer: a click on a field with text stays on the words (`ui.click(..., arrow=True)` for a drop-down also hits its arrow); shifts to bare page are up to seven a take, spread over it; long pauses lie still less often.
- The steady-strokes check also refuses a single frame that jumps, in moves from 250 px.
- Planned pointer: a short click takes at least 0.145 s after the speed scale; a second stroke starts before the first ends; the end of an overshoot varies in speed and length; small drifts are straighter and never loop back to their start.
- Planned typing: two backspaces in a row are 85-130 ms apart.
- Planned pointer: short clicks take longer the farther they go, each a different time; a resting hand shifts 1-3 px at uneven intervals, and never to a spot where the screen edge would cut the arrow off; a correction after an overshoot ends sooner.
- Planned typing: a repeated key varies more, and in short phrases keys of two hands are at least 42 ms apart.
- The pointer lies still less often: after typing, while a hovered page is read, and after a click in place.
- The same seed now gives a different plan.
- A click on the browser's own controls skips the tooltip check.
- The lint step refuses a flow, or a page made for it, that draws on the picture: click rings, key displays, lists of keys or clicks, captions. `--owner-approved-overlay REASON` is the only way past it, and `verdict.json` keeps the reason.
- `--real-desktop`: `REALREC_SCREEN_COMMAND` switches a virtual display on before a take and off after it.
- `--real-desktop`: records with the lid closed, when your own windows share the virtual display, and opens local `file:` pages.

## 0.1.1

- `npm install -g real-recording` installs the `realrec` command. It still needs Python 3.10 or later.

## 0.1.0

First public release.

- `realrec flow.py --out out`: lint, fast dry run, up to 5 takes, 13 checks, and a 1080p60 H.264 clip with a contact sheet and `verdict.json`.
- Records web pages, apps with a server, apps in their own image, Linux desktop programs, and 64-bit Windows programs under Wine (tried with PuTTY).
- Before/after pairs from one flow, with a side-by-side picture.
- Planned mouse motion and typing that repeat with their seed.
- Slowed clocks when a machine cannot keep up, so that busy or weak PCs and WebGL pages still give 60 fps (`--pace`).
- `realrec doctor`, `track`, `pair`, `measure` and `blind`.
- `realrec learn`, off by default: records on Windows how you move and type, without any key content. Clips then play your own mouse strokes and type at your rhythm (`--speed me`). Everything stays on your machine.
- An agent skill and a Claude Code plugin that use the same code.
- Optional recording of the real Windows desktop, which takes over the mouse and keyboard.
