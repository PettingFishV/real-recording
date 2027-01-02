"""Record one take of a flow on the real Windows desktop. IT TAKES OVER THE MOUSE AND KEYBOARD of this PC.

The window goes to a virtual display (docs/en/WINDOWS-DESKTOP.md); the input is the system's own.

  python record.py flow.py --out takes/1 --seed 7 [--speed fast|me] [--rehearse] [--idle 300] [--max-wait 120]
  python record.py flow.py --out takes/2 --again takes/1/take.json --set NAME=value

The flow is a Python file (see SKILL.md):
  URL = "http://..."            open this in a clean Chrome window, or
  LAUNCH = ["app.exe", ...]     start any other app
  SCALE = 1.25                  optional, Chrome device scale
  VALUES = {"NAME": "text"}     optional, what --set may change; use VALUES["NAME"] in the flow
  def prepare(ui): ...          optional, lay the page out before recording (DevTools, no system input)
  def perform(ui): ...          the take; ui.hand has the input, ui.page the Playwright page (Chrome)
"""
import argparse
import ctypes
import ctypes.wintypes as wt
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import human_input as hi
from human_input import user32

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
CAPTURE = Path(__file__).resolve().parent / "windows"
VANISH_GET, VANISH_SET = 0x1020, 0x1021  # SPI_*MOUSEVANISH: hide the pointer while typing

if hi.WINDOWS:
    for f in ("GetForegroundWindow", "GetKeyboardLayout", "MonitorFromWindow"):
        getattr(user32, f).restype = ctypes.c_void_p


class MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("mon", wt.RECT), ("work", wt.RECT), ("flags", wt.DWORD)]


def capture_script(name, *args):
    r = subprocess.run(["pwsh", "-NoProfile", "-File", str(CAPTURE / name), *args],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    print(r.stdout.strip(), flush=True)
    if r.returncode:
        raise RuntimeError(f"{name}: {r.stderr.strip()[-600:]}")
    return r.stdout


def screen_command():
    """REALREC_SCREEN_COMMAND, also from the user's settings: a program started before it was set does not have it."""
    command = os.environ.get("REALREC_SCREEN_COMMAND")
    if command is None and sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                command = winreg.QueryValueEx(key, "REALREC_SCREEN_COMMAND")[0]
        except OSError:
            pass
    return command


def switch_screen(word):
    """Run the user's command with "on" or "off", for a virtual display that is only on during a take."""
    command = screen_command()
    if not command:
        return
    r = subprocess.run(f"{command} {word}", capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    if r.returncode:
        raise RuntimeError(f"REALREC_SCREEN_COMMAND {word}: {(r.stderr or r.stdout).strip()[-600:]}")


def other_recording():
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq ffmpeg.exe", "/NH"], capture_output=True)
    return b"ffmpeg.exe" in r.stdout


def wait_free(idle, limit):
    """Until nobody has used the machine for `idle` s and no other ffmpeg runs."""
    t0, said = time.time(), None
    while True:
        away, busy = hi.idle_seconds(), other_recording()
        if away >= idle and not busy:
            print(f"FREE idle={away:.0f}s", flush=True)
            return
        why = "another ffmpeg is running" if busy else f"last input under {idle} s ago"
        if why != said:
            print(f"WAIT {time.strftime('%H:%M:%S')} {why}", flush=True)
            said = why
        if time.time() - t0 > limit * 60:
            raise SystemExit(f"GAVE UP after {limit} min: {why}")
        time.sleep(3)


def windows():
    """{handle: process id} of the visible windows with a title."""
    found = {}

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def each(h, _):
        owner = wt.DWORD()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(h), ctypes.byref(owner))
        if user32.IsWindowVisible(ctypes.c_void_p(h)) and user32.GetWindowTextLengthW(ctypes.c_void_p(h)):
            found[h] = owner.value
        return True

    user32.EnumWindows(each, 0)
    return found


def image(pid):
    """Lower-case file name of a process."""
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = ctypes.c_void_p
    h = ctypes.c_void_p(kernel.OpenProcess(0x1000, False, pid))
    buf, n = ctypes.create_unicode_buffer(1024), wt.DWORD(1024)
    kernel.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n))
    kernel.CloseHandle(h)
    return Path(buf.value).name.lower()


def main_window(app, name, before, timeout=20):
    """(window, process id). Store apps such as Notepad start a second process of the same name and
    leave. A name already running may hand over to the user's own session, so that is refused earlier."""
    end = time.time() + timeout
    while time.time() < end:
        for h, pid in windows().items():
            if pid == app.pid or before is not None and h not in before and image(pid) == name:
                return h, pid
        time.sleep(0.3)
    raise RuntimeError(f"process {app.pid} shows no window")


def bring_up(hwnd, x, y):
    """Put the window above the others and make sure a click at (x, y) lands on it. With the lid closed the
    virtual display is the only screen, so the user's own windows lie there too."""
    for after in (-1, -2):  # topmost, then normal again: needs no right to take the foreground
        user32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(after), 0, 0, 0, 0, 0x0013)
    time.sleep(0.3)
    user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = [wt.POINT], ctypes.c_void_p
    user32.GetAncestor.argtypes, user32.GetAncestor.restype = [ctypes.c_void_p, wt.UINT], ctypes.c_void_p
    if user32.GetAncestor(user32.WindowFromPoint(wt.POINT(x, y)), 2) != hwnd:
        raise RuntimeError("another window covers the one to record")


UNHURRIED = 1.8, 3.0  # times the duration of a move that has no target to hit
TAB_STRIP = 41  # CSS px from the top of a maximised Chrome window to its toolbar
DRIFT_MIDDLE, DRIFT_MOST = 3.0, 14.0  # px a resting hand shifts: median, longest
FAMILIAR = 0.45  # s: a read() that starts below this is a step the user knows, not a result to look at
KNOWN = 0.9  # s: the longest of those
GLANCE = 0.22  # s: the shortest of those; what has just come up is seen before the hand goes to it
RELOAD = 3.0  # s after the reload shortcut in which the page is taken to be still drawing itself

# What answers the pointer: a move stays over one of these, and a rest is taken beside them.
HOSTS = ("button,a,[role=tab],[role=button],[role=option],input,textarea,select,[aria-label],.ant-select-selector,.ant-select-item,.viztype-selector-container")

# Whether a visible tooltip lies over the page point p. Tooltips often have pointer-events: none, which
# elementFromPoint looks through.
COVERED_JS = """p => [...document.querySelectorAll('[role=tooltip]')].some(t => {
  const r = t.getBoundingClientRect(), s = getComputedStyle(t);
  return s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity > 0.05 && r.width > 0 && r.height > 0
    && p[0] >= r.left && p[0] <= r.right && p[1] >= r.top && p[1] <= r.bottom;
}) ? 'covered' : ''"""

# Resolves once no animation moves or sizes el or what it lies in, after ms at most: a dialog that zooms in
# carries its buttons along. Endless ones and mere fades do not count.
AT_REST_JS = """(el, ms) => {
  const shifts = /^(transform|translate|scale|rotate|zoom|left|right|top|bottom|inset.*|width|height|(min|max)(Width|Height)|margin.*|padding.*)$/;
  const moving = el.ownerDocument.getAnimations().filter(a => a.playState === 'running' && a.effect && a.effect.target
    && a.effect.target.contains(el) && a.effect.getComputedTiming().endTime < Infinity
    && a.effect.getKeyframes().some(k => Object.keys(k).some(p => shifts.test(p))));
  return Promise.race([Promise.allSettled(moving.map(a => a.finished)), new Promise(done => setTimeout(done, ms))])
    .then(() => moving.length);
}"""

# What else may change under the pointer.
TELLING = ("label,[role=menuitem],[role=tooltip],[title],[data-tooltip],.ant-tooltip-open,.ant-tooltip-trigger,.ant-select,"
           "img,svg,canvas,video,iframe")

# Whether the page point p is bare: a container with no text of its own and nothing that answers the pointer.
BLANK_JS = """([p, hosts]) => {
  const el = document.elementFromPoint(...p);
  if (!el || p[0] < 0 || p[1] < 0 || p[0] >= window.innerWidth || p[1] >= window.innerHeight) return '';
  if (el.closest(hosts + ',""" + TELLING + """')) return '';
  if ([...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) return '';
  return ['', 'auto', 'default'].includes(getComputedStyle(el).cursor) ? 'blank' : '';
}"""


class Ui:
    """Turns page elements into screen pixels and hands them to the Hand."""

    def __init__(self, hand, page, area, out):
        self.hand, self.page, self.area, self.out = hand, page, area, out
        self.ox, self.oy, self.dpr = area.left, area.top, 1.0
        self.t0, self.marks = time.perf_counter(), []
        self._repositions, self._shifted = 0, None
        self._drift_free = None  # hand.now() before which no further small shift is made
        self._ready_at = None  # hand.now() when the page last gave what was waited for
        self._read_at = None  # hand.now() after the last read()
        self._hovered = None  # where the last move() left the pointer

    def calibrate(self):
        """Find where the page's (0, 0) is on screen from one real mouse move."""
        if not self.page:
            return
        self.dpr = self.page.evaluate("devicePixelRatio")
        self.page.evaluate("addEventListener('mousemove', e => window.__hi = [e.clientX, e.clientY], true)")
        x, y = (self.area.left + self.area.right) // 2, (self.area.top + self.area.bottom) // 2
        for px, py in ((x - 9, y - 9), (x, y)):
            self.hand.put(px, py)
            time.sleep(0.3)
        seen = self.page.evaluate("window.__hi")
        if not seen:
            raise RuntimeError("the page did not see the mouse: is its window in front?")
        self.ox, self.oy = x - seen[0] * self.dpr, y - seen[1] * self.dpr

    def start_pointer(self, flow):
        if hasattr(flow, "START"):
            return self.hand.put(*self.aim(flow.START)[:2])
        rng, area = self.hand.rng, self.area
        offset = rng.choice((-1, 1)) * rng.uniform(0.09, 0.38)
        self.hand.put(area.left + (area.right - area.left) * (0.5 + offset),
                      area.top + (area.bottom - area.top) * rng.uniform(0.38, 0.82))

    def mark(self, name):
        """Name this moment: it goes to take.json, and pair.py shows the frame."""
        self.marks.append((name, time.perf_counter() - self.t0))
        print(f"T {self.marks[-1][1]:5.1f} {name}", flush=True)

    def ready(self):
        """The next target can be used from now on: qc.py measures how long the hand waits after this.
        Call it inside the condition of a wait_until(), at the first look that finds the page usable."""
        self.hand.note("ready")

    def _on_keys(self):
        return getattr(self.hand, "on_keys", False) is True

    def _cooled(self):
        now = self.hand.now()
        return self._drift_free is None or not isinstance(now, float) or now >= self._drift_free

    def _drifted(self):
        """Call after a shift: the next small one waits, so that two do not come as a pair."""
        now = self.hand.now()
        if isinstance(now, float):
            self._drift_free = now + min(2.5, max(0.4, self.hand.rng.lognormvariate(math.log(0.9), 0.45)))

    def _patience(self):
        """Seconds a pointer lies before it counts as still, a different time each time."""
        return min(2.5, max(0.35, self.hand.rng.lognormvariate(math.log(0.9), 0.5)))

    def back_to_mouse(self):
        """After typing or a shortcut, a first small touch over what the pointer is on. While the page is rebuilt
        only a pause: nobody can say what will come up under the pointer."""
        if self._on_keys():
            reloaded, now = getattr(self.hand, "reloaded_at", None), self.hand.now()
            fresh = isinstance(reloaded, float) and now - reloaded < RELOAD
            self.hand.touch(None if fresh or self.page and self._rebuilding() else self._quiet_place)

    def _quiet_place(self, plan):
        """same_place(), and the way does not end on something that may answer with a tooltip."""
        if not self.same_place(plan):
            return False
        x, y = plan[-1][1:]
        if not self.page or x < self.ox or y < self.oy:
            return True
        try:
            return not self.page.evaluate("([p, telling]) => !!document.elementFromPoint(...p)?.closest(telling)",
                                          [self._page_point(x, y), TELLING])
        except Exception:
            return False

    def _take_mouse(self):
        """back_to_mouse() right before a move: a short pause, and the move is the first touch."""
        if self._on_keys():
            self.hand.touch(brisk=True)

    def _pause_start(self):
        """hand.now() when the pause still running began: the last click let go or the page was ready, whichever
        came later. None when something else has been done since."""
        since = [t for t in (getattr(self.hand, "released_at", None), self._ready_at) if isinstance(t, float)]
        later = [t for t in (getattr(self.hand, k, None) for k in ("moved", "acted")) if isinstance(t, float)]
        later += [self._read_at] if self._read_at is not None else []
        return max(since) if since and max(since) >= max(later, default=-math.inf) else None

    def _rebuilding(self):
        try:
            return self.page.evaluate("document.readyState") == "loading"
        except Exception:
            return True

    def wait_until(self, condition, timeout=15, settle=(0.25, 0.45), toward=None):
        """Poll condition() (read state only), then pause briefly. Returns its value.
        toward: the target that comes next, if the hand may already edge towards it."""
        start = time.perf_counter()
        end = start + timeout
        own = self.hand.strokes
        next_drift = start + self.hand.rng.uniform(*((0.65, 1.15) if own else (0.18, 0.34)))
        asked_at = self.hand.now()
        anchor, asked = self.hand.at, False
        while not (got := condition()):
            now = time.perf_counter()
            if now > end:
                raise RuntimeError(f"still waiting after {timeout} s")
            if not asked and now - start >= 0.6 and not self._on_keys() and self._cooled():
                asked = True
                plan = self._reposition(0.35, toward)
                if plan:
                    self.hand.follow(plan)
                    self._drifted()
                    anchor = self.hand.at
                    next_drift = time.perf_counter() + self._drift_gap()
                    continue
            if now >= next_drift:
                if anchor is None and self.hand.at:
                    anchor = self.hand.at
                if self.hand.at and self.page and not self._on_keys() and self.hand.rng.random() < (0.25 if own else 0.90):
                    cooled = self._cooled()
                    if not cooled:  # only the shift of a page being rebuilt does not wait
                        plan, real = None if self.hand.strokes or not self._rebuilding() else self._reload_drift(), False
                    elif own:  # eyes on a page being rebuilt or on the browser's controls: the hand lies still
                        still = self.hand.at[1] < self.oy or self._rebuilding()
                        plan, real = (None, False) if still else self._own_shift(0.6)
                    else:
                        plan = self._pick_read_drift(0.45, anchor) or self._reload_drift()
                        real = False
                    if plan:
                        self.hand.follow(plan, **({"real": True} if real else {}))
                        self._drifted()
                        next_drift = time.perf_counter() + self._drift_gap()
                        continue
                next_drift = time.perf_counter() + self._drift_gap()
            self.hand.wait(0.05)
        if own:
            now = self.hand.now()
            # What was there at the first look starts no new pause.
            if now - asked_at > 0.1 or self._pause_start() is None:
                self._ready_at = now
        self.hand.wait(*settle)
        moved = getattr(self.hand, "moved", None)
        if (not self.hand.strokes and self.page and self.hand.at and isinstance(moved, float)
                and not self._on_keys() and self._cooled() and self.hand.now() - moved > self._patience()):
            if plan := self._pick_read_drift(0.45, self.hand.at):
                self.hand.follow(plan)
                self._drifted()
        return got

    def _drift_gap(self):
        """Seconds to the next small shift of a wait: uneven, so that it does not tick."""
        return min(0.75, max(0.25, self.hand.rng.lognormvariate(math.log(0.48), 0.35)))

    def _reload_drift(self):
        """A shift of at most 4 px while the page is rebuilt: still on screen, and either the page
        does not answer or every point of the way is bare, so nothing lights up. Elsewhere, 1-2 px
        that stay over one element."""
        plan = self._drift_plan(self._drift_far(4), self.hand.at, 4)
        if not plan or not all(self._in_screen(x, y) for _, x, y in plan):
            return None
        try:
            if self.page.evaluate("document.readyState") == "loading":
                return plan
            bare = all(self.page.evaluate(BLANK_JS, [self._page_point(x, y), HOSTS]) == "blank"
                       for x, y in dict.fromkeys((round(x), round(y)) for _, x, y in plan))
        except Exception:
            return plan
        if bare:
            return plan
        plan = self._drift_plan(self.hand.rng.uniform(1, 2), self.hand.at)
        return plan if plan and self.same_place(plan) else None

    def _let_rest(self, target):
        """Wait until the page stops moving the target: a point aimed at before is beside it when the button goes down."""
        if self.page and hasattr(target, "bounding_box"):
            try:
                target.evaluate(AT_REST_JS, 1500, timeout=1000)
            except Exception:
                pass  # box() names a target that is not there

    def _hovers(self, target):
        """Whether the pointer still lies on the target where move() left it: move() has waited for it to rest."""
        at = self.hand.at
        if not isinstance(at, (tuple, list)) or at != self._hovered:
            return False
        x, y, w, h = self.box(target)
        return x + 2 <= at[0] <= x + w - 2 and y + 2 <= at[1] <= y + h - 2

    def box(self, target):
        """Screen box (x, y, w, h) of a Playwright locator, or of (x, y) / (x, y, w, h): page CSS
        pixels in Chrome, pixels from the window's top left elsewhere."""
        if hasattr(target, "bounding_box"):
            b = target.bounding_box()
            if not b:
                raise RuntimeError(f"not visible: {target}")
            b = (b["x"], b["y"], b["width"], b["height"])
        else:
            b = (*target, 0, 0)[:4]
        return self.ox + b[0] * self.dpr, self.oy + b[1] * self.dpr, b[2] * self.dpr, b[3] * self.dpr

    def _aim_box(self, bx, by, bw, bh, text=False, arrow=False):
        rng = self.hand.rng
        mx = my = 0.5
        at = getattr(self.hand, "at", None)
        if isinstance(at, (tuple, list)) and not (bx <= at[0] <= bx + bw and by <= at[1] <= by + bh):
            # People stop a little short: on the side they came from.
            dx, dy = bx + bw / 2 - at[0], by + bh / 2 - at[1]
            far, short = math.hypot(dx, dy) or 1.0, rng.uniform(0.08, 0.14)
            mx, my = 0.5 - short * dx / far, 0.5 - short * dy / far
        sx, edge = (0.22, 0.14) if bw > 80 else (0.16, 0.15)
        fx = max(edge, min(1 - edge, rng.gauss(mx, sx)))
        fy = max(0.15, min(0.85, rng.gauss(my, 0.16)))
        if text and bw > 130:
            # On the words, now and then on the arrow of a drop-down; seldom on the bare middle.
            fx = rng.uniform(0.84, 0.94) if arrow and rng.random() < 0.25 else rng.uniform(0.06, 0.24)
        return bx + bw * fx, by + bh * fy, min(bw, bh) or 40

    def aim(self, target, text=False, arrow=False):
        """(x, y, size): a point people would hit, near the middle and rarely the exact centre, and
        how many px across the target is."""
        return self._aim_box(*self.box(target), text=text, arrow=arrow)

    def move(self, target, loose=False):
        """loose: no exact target, as when the pointer only gets out of the way."""
        self._take_mouse()
        self._let_rest(target)
        self.hand.move(*self.aim(target), loose=loose)
        self._hovered = self.hand.at

    def click(self, target, times=1, text=False, reaim=False, arrow=False):
        """text: a field with words, aimed at their start. arrow: a drop-down, whose arrow is hit now and then.
        reaim: a pointer already inside the target but well off its middle still makes a short move."""
        self._take_mouse()
        if not self._hovers(target):
            self._let_rest(target)
        bx, by, bw, bh = self.box(target)
        if self._covered(bx + bw / 2, by + bh / 2):
            self._uncover(bx + bw / 2, by + bh / 2)
            bx, by, bw, bh = self.box(target)
        x, y, size = self._aim_box(bx, by, bw, bh, text=text, arrow=arrow)
        glide = not text and (hasattr(target, "bounding_box") or len(target) == 4)
        at, unhurried = self.hand.at, {}
        if (not text and isinstance(at, (tuple, list)) and len(at) == 2 and bw > 0 and bh > 0
                and bx + 2 <= at[0] <= bx + bw - 2
                and by + 2 <= at[1] <= by + bh - 2):
            x, y = at[0], at[1]
            far = math.hypot(bx + bw / 2 - x, by + bh / 2 - y)
            if reaim and far > 12:
                step = min(far, self.hand.rng.uniform(15, 35)) / far
                x, y = x + (bx + bw / 2 - x) * step, y + (by + bh / 2 - y) * step
                unhurried = {"slow": self.hand.rng.uniform(*UNHURRIED)}
        stayed = (x, y) == at
        self.hand.click(x, y, size, times=times, glide=glide, **({"stayed": True} if stayed else {}), **unhurried)
        at = self.hand.at
        if (not self.hand.strokes and self.page
                and isinstance(at, (tuple, list)) and len(at) == 2
                and not self._on_keys() and self._cooled()
                and self.hand.rng.random() < (0.25 if stayed else 0.10)):  # in place: hover, click and read add up
            if plan := self._pick_read_drift(0.45, at):
                self.hand.follow(plan)
                self._drifted()

    def _page_point(self, x, y):
        return [(x - self.ox) / self.dpr, (y - self.oy) / self.dpr]

    def _covered(self, x, y):
        """Whether a visible tooltip lies over the screen point. Never for the browser's own controls,
        left of or above the page."""
        if not self.page or x < self.ox or y < self.oy:
            return False
        try:
            return self.page.evaluate(COVERED_JS, self._page_point(x, y)) == "covered"
        except Exception:
            return False  # the page is reloading

    def _uncover(self, x, y):
        """Move off whatever holds a tooltip over (x, y), and give it up to 1.5 s to go."""
        hand = self.hand
        if hand.at and (spot := self._blank_spot((60, 160, 100))):
            hand.follow(self._loose_plan(spot))
        end = hand.now() + 1.5
        while self._covered(x, y) and hand.now() < end:
            hand.wait(0.05)

    def _blank_spot(self, distance, toward=None):
        """A bare screen point at triangular(*distance) (low, high, mode) px from the pointer, or None.
        Six in ten lean towards `toward`."""
        rng, (x, y) = self.hand.rng, self.hand.at
        aim = None
        if toward is not None and rng.random() < 0.6:
            try:
                bx, by, bw, bh = self.box(toward)
                aim = math.atan2(by + bh / 2 - y, bx + bw / 2 - x)
            except Exception:
                pass  # not on the page yet
        for i in range(10):
            far = rng.triangular(*distance)
            turn = aim + rng.gauss(0, 0.4) if aim is not None and i < 5 else rng.uniform(0, math.tau)
            px, py = round(x + far * math.cos(turn)), round(y + far * math.sin(turn))
            # Room for the whole arrow: it hangs below and right of its tip.
            if not (self._in_screen(px - 12, py - 12) and self._in_screen(px + 19, py + 31)):
                continue
            try:
                if self.page.evaluate(BLANK_JS, [self._page_point(px, py), HOSTS]) == "blank":
                    return px, py
            except Exception:
                return None
        return None

    def _reposition_plan(self, toward=None):
        """A middle-sized move to a bare spot, as a resting hand shifts its grip on the mouse."""
        if not self.page or not self.hand.at:
            return None
        spot = self._blank_spot((12, 90, 28), toward)
        return spot and self._loose_plan(spot)

    def _loose_plan(self, spot):
        hand = self.hand
        slow = hand.speed["mouse"] * hand.rng.uniform(*UNHURRIED)  # going nowhere is no sprint
        plan = hi.plan_move(hand.rng, *hand.at, *spot, 40, slow, 1.0, True, hand.mouse_habits, hand.bounds)
        # Under 1.5 px the start is a few single steps with rests between: the pointer seems to stick.
        # Two frames of gathering speed take their place.
        if not plan:
            return plan
        x0, y0 = plan[0][1:]
        for i, (t, x, y) in enumerate(plan):
            if math.dist((x0, y0), (x, y)) >= 1.5:
                lead = [(k / 120, x0 + (x - x0) * (k / 4) ** 2, y0 + (y - y0) * (k / 4) ** 2) for k in range(4)]
                plan = lead + [(at - t + 4 / 120, px, py) for at, px, py in plan[i:]]
                break
        # What is seen of it ends within a pixel of the spot.
        seen = next((t for t, x, y in reversed(plan) if math.dist((x, y), plan[-1][1:]) > 1), 0)
        if 0 < seen < 0.14:
            plan = [(t * 0.14 / seen, x, y) for t, x, y in plan]
        return plan

    def _reposition(self, chance, toward=None, within=None):
        """The plan of a reposition, this often; half the time or more after 10 s without one. At most two,
        one more for every 8 s of the take and seven in all, 4.5 s apart or more. within: the longest it may
        take, in s."""
        if self.hand.strokes or self._repositions >= 7 or not self.hand.at:
            return None
        now = self.hand.now()
        if isinstance(now, float):
            start = getattr(self.hand, "t0", None)
            if isinstance(start, float) and self._repositions >= 2 + (now - start) / 8:
                return None
            if self._repositions and self._shifted is not None and now - self._shifted < 4.5:
                return None
            if self._shifted is None:
                self._shifted = now
            elif now - self._shifted > 10:
                chance = max(chance, 0.5)
        if self.hand.rng.random() >= chance:
            return None
        plan = self._reposition_plan(toward)
        if not plan or within is not None and plan[-1][0] >= within:
            return None
        self._repositions += 1
        self._shifted = now if isinstance(now, float) else None
        return plan

    def drag(self, start, end, keys=()):
        self._take_mouse()
        self._let_rest(start)
        self._let_rest(end)
        (x0, y0, size), (x1, y1, _) = self.aim(start), self.aim(end)
        self.hand.drag(x0, y0, x1, y1, size, keys)

    def warm_type(self, text, **kw):
        """Pre-plan a future ui.type() call in the background."""
        self.hand.warm_type(text, **kw)

    def type(self, text, park=None, **kw):
        """park: where to put the pointer first, so that it does not cover the text."""
        if park is not None:
            self.move(park, loose=True)
        self.hand.type(text, **kw)

    def scroll(self, notches):
        self.hand.scroll(notches)

    def _drift_plan(self, far, anchor=None, max_radius=DRIFT_MOST, budget=0.45):
        """One small shift of `far` px in a random direction: slightly bent, longer the farther it goes, done
        within budget s and max_radius of the anchor. None when it does not fit."""
        rng, (x, y) = self.hand.rng, self.hand.at
        span = min(0.45, max(0.06, 0.085 * far ** 0.6 * rng.lognormvariate(0, 0.25)))
        if span > budget:
            if span * 0.65 > budget:
                return None
            span = budget
        for _ in range(16):
            turn = rng.uniform(0, math.tau)
            ex, ey = x + far * math.cos(turn), y + far * math.sin(turn)
            end = round(ex), round(ey)
            if (end[0] - x) ** 2 + (end[1] - y) ** 2 == 5 and rng.random() < 0.5:
                continue  # in whole pixels many lengths end at (1, 2): take it less often
            if anchor is None or math.dist(end, anchor) <= max_radius:
                break
        else:
            return None
        bow, skew = far * max(-0.25, min(0.25, rng.gauss(0, 0.1))), rng.uniform(0.8, 1.2)
        n, plan = max(6, round(span * 120)), []
        for i in range(n + 1):
            u = i / n
            along, side = far * hi._ease(u ** skew), bow * math.sin(math.pi * hi._ease(u))
            plan.append((span * u, x + along * math.cos(turn) - side * math.sin(turn),
                         y + along * math.sin(turn) + side * math.cos(turn)))
        return plan

    def _drift_far(self, most):
        """How far a resting hand shifts, px: mostly about 3, now and then much more."""
        for _ in range(40):
            if 1 <= (far := self.hand.rng.lognormvariate(math.log(DRIFT_MIDDLE), 0.65)) <= most:
                return far
        return self.hand.rng.uniform(1, most)

    def _pick_read_drift(self, budget, anchor):
        """A small shift that shows nothing new. Each length is tried in several directions before a shorter
        one, so that only the room there is limits it; 1-2 px is the last resort."""
        at = self.hand.at
        # The browser's own buttons cannot be asked what lies under the pointer.
        most = 6.0 if at[0] < self.ox or at[1] < self.oy else DRIFT_MOST
        for _ in range(4):
            far = self._drift_far(most)
            for _ in range(3):
                plan = self._drift_plan(far, anchor, budget=budget)
                if plan and self.same_place(plan):
                    return plan
            most = max(1.5, far * 0.7)
        for _ in range(4):  # a narrow control
            plan = self._drift_plan(self.hand.rng.uniform(1, 2), anchor, budget=budget)
            if plan and self.same_place(plan):
                return plan
        return None

    def _own_shift(self, budget, wide=False):
        """(plan, whether it was recorded): a small shift once made by this user, done within budget s; a planned
        one when none fits. wide: on bare page also a change of grip, 20-60 px."""
        hand = self.hand
        if not hand.at or not hand.bounds or not self.page:
            return None, False
        if wide and self._bare([(0, *hand.at)]):
            plan = hand.strokes.fidget(hand.rng, *hand.at, hand.bounds, (20, 60), budget, self._bare)
            if plan:
                return plan, True
        plan = hand.strokes.fidget(hand.rng, *hand.at, hand.bounds, within=budget, allowed=self.same_place)
        return (plan, True) if plan else (self._pick_read_drift(min(budget, 0.45), hand.at), False)

    def _bare(self, plan):
        """Whether the way lies on bare page, asked every few points and at its end."""
        try:
            return all(self.page.evaluate(BLANK_JS, [self._page_point(x, y), HOSTS]) == "blank"
                       for _, x, y in (*plan[:-1:6], plan[-1]))
        except Exception:
            return False

    def read(self, lo=0.8, hi=1.2, drift=True, reposition=True, toward=None):
        """Give the viewer time to read. A small shift must stay over the same element or outside the page.
        A longer pause may also move the pointer to a bare spot nearby, towards `toward` if given;
        reposition=False where the pointer must stay, as on a hover.
        With recorded strokes the time since the click or the page's answer counts as part of the pause, and a
        pause after one with lo under FAMILIAR takes a hand's usual time instead of lo..hi."""
        hand = self.hand
        since = self._pause_start() if hand.strokes and not self._on_keys() else None
        familiar = since is not None and lo < FAMILIAR
        if familiar:
            while (duration := hand.rng.lognormvariate(math.log(0.38), 0.5)) > KNOWN:
                pass  # drawn again: a limit would pile up at one value
            if duration < GLANCE:  # drawn again below the median, which stays; not all at one value
                duration = hand.rng.uniform(GLANCE, 0.36)
        else:
            duration = hand.rng.uniform(lo, hi)
        end = (hand.now() if since is None else since) + duration
        if self._on_keys():  # the hand is not on the mouse
            return hand.wait(max(0, end - hand.now()))
        if not hand.strokes:
            moved = getattr(hand, "moved", None)
            still = duration >= 0.35 and isinstance(moved, float) and hand.now() - moved > self._patience()
            # A hover gets its drift: the click in place that follows it adds to the stillness. A pointer
            # that has lain, or would lie for 0.8 s, mostly stays: a resting hand is often quite still.
            lain = still or isinstance(moved, float) and end - moved > 0.8
            chance = 1.0 if not reposition else 0.55 if lain else 0.85
            if (drift and reposition and duration >= 0.5 and self.page
                    and self._cooled() and (plan := self._reposition(0.35, toward, end - hand.now() - 0.2))):
                lead = max(0.08, 0.4 * (end - hand.now() - plan[-1][0]))
                hand.wait(hand.rng.uniform(0.08, min(lead, 0.25) if still else lead))
                hand.follow(plan, rest=True)
                self._drifted()
            elif drift and duration >= 0.30 and hand.at and self.page and hand.rng.random() < chance:
                anchor = hand.at
                two = duration >= 0.90 and hand.rng.random() < 0.65
                for seg in range(2 if two else 1):
                    rem = end - hand.now()
                    tail = hand.rng.uniform(0.06, 0.28)
                    lead_lo = 0.08 if seg else 0.04
                    reserve = 0.34 if two and seg == 0 else 0.0
                    budget = rem - tail - lead_lo - reserve
                    if budget <= 0.06:
                        break
                    plan = self._pick_read_drift(budget, anchor)
                    if not plan:
                        break
                    avail = rem - plan[-1][0] - tail - reserve
                    if avail <= lead_lo:
                        break
                    hi_wait = min(avail, 0.38 * rem) if two and seg == 0 else avail
                    if not seg and isinstance(moved, float):  # do not add to the stillness before this pause
                        hi_wait = min(hi_wait, 0.15 if still else max(lead_lo, self._patience() - (hand.now() - moved)))
                    hand.wait(hand.rng.uniform(lead_lo, max(lead_lo, hi_wait)))
                    if self._cooled():
                        hand.follow(plan, rest=True)
                        self._drifted()
            if drift and isinstance(moved, float) and hand.at and self.page and end - hand.now() > 0.7:
                hand.wait(0.2, 0.4)  # what is left would lie still: one more small shift
                if self._cooled() and (plan := self._pick_read_drift(end - hand.now() - 0.1, hand.at)):
                    hand.follow(plan, rest=True)
                    self._drifted()
            return hand.wait(max(0, end - hand.now()))
        # A hand that has just clicked mostly rests: a shift now and then, and only in a pause with room around it.
        if drift and reposition and not familiar and end - hand.now() >= 0.65 and self._cooled() and hand.rng.random() < 0.3:
            tail = hand.rng.uniform(0.15, 0.30)
            plan, real = self._own_shift(end - hand.now() - tail - 0.08, wide=duration > 1.2)
            if plan:
                hand.wait(hand.rng.uniform(0.08, max(0.08, end - hand.now() - plan[-1][0] - tail)))
                hand.follow(plan, rest=True, **({"real": True} if real else {}))
                self._drifted()
        hand.wait(max(0, end - hand.now()))
        self._read_at = hand.now()

    def _in_screen(self, x, y):
        bounds = getattr(self.hand, "bounds", None)
        if isinstance(bounds, (tuple, list)) and len(bounds) == 4 and all(isinstance(v, (int, float)) for v in bounds):
            return bounds[0] <= x < bounds[2] and bounds[1] <= y < bounds[3]
        area = self.area
        if area is not None:
            vals = tuple(getattr(area, k, None) for k in ("left", "top", "right", "bottom"))
            if all(isinstance(v, (int, float)) for v in vals):
                return vals[0] <= x < vals[2] and vals[1] <= y < vals[3]
        return x >= 0 and y >= 0

    def same_place(self, plan):
        """Whether the pointer stays over one element all the way. Outside the page nobody can be asked: within
        6 px, and not from the toolbar into the tabs."""
        if not self.page or not plan:
            return False
        x0, y0 = plan[0][1:]
        near = all(math.hypot(x - x0, y - y0) <= 6.0 + 1e-9 for _, x, y in plan)
        if x0 < self.ox or y0 < self.oy:
            tabs = self.area.top + TAB_STRIP * self.dpr
            return (near and all((x < self.ox or y < self.oy) and self._in_screen(x, y) for _, x, y in plan)
                    and (y0 < tabs or all(y >= tabs for _, _, y in plan)))
        spots = [self._page_point(x, y) for _, x, y in plan]
        try:
            return bool(self.page.evaluate(
                "s => { const out = p => p[0] < 0 || p[1] < 0 || p[0] >= window.innerWidth || p[1] >= window.innerHeight; "
                "if (s.every(out)) return " + json.dumps(near) + "; "
                "if (s.some(out)) return false; "
                "const live = el => el?.closest?.('" + HOSTS + "'); "
                "const raw = s.map(p => document.elementFromPoint(...p)), e = raw.map(el => live(el) || el); "
                "if (e.every(x => x === e[0])) return true; "
                # Bare parts of one panel answer nothing, so a short shift across them shows nothing new. Past
                # 3 px no point may have a tooltip, a picture or another pointer shape.
                "const panel = el => el?.closest?.('[role=dialog],[role=tabpanel],.ant-modal,section,aside,main,body'); "
                "if (!raw.every(el => !live(el) && panel(el) && panel(el) === panel(raw[0]))) return false; "
                "const far = Math.max(...s.map(p => Math.hypot(p[0] - s[0][0], p[1] - s[0][1]))); "
                "return far <= 3 || far <= 10 && raw.every(el => !el.closest('" + TELLING + "') "
                "&& getComputedStyle(el).cursor === getComputedStyle(raw[0]).cursor); }",
                spots))
        except Exception:
            return near and all(self._in_screen(x, y) for _, x, y in plan)


def load_flow(path):
    spec = importlib.util.spec_from_file_location("flow", path)
    flow = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(flow)
    return flow


def encoder():
    """NVENC when it works: software encoding drops frames at 1080p60, and the pointer stutters."""
    probe = ["ffmpeg", "-loglevel", "quiet", "-f", "lavfi", "-i", "color=s=640x360", "-frames:v", "5",
             "-c:v", "h264_nvenc", "-f", "null", "-"]
    if subprocess.run(probe).returncode == 0:
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "14"]
    return ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "12"]


def start_ffmpeg(raw, vdd, mon, area):
    """Grab a frame whenever the screen or the pointer changes. At framerate=60 ddagrab sleeps between
    frames, wakes unevenly, and a smooth pointer moves in jerks; asked for 1000 it never sleeps."""
    w, h = (area.right - area.left) // 2 * 2, (area.bottom - area.top) // 2 * 2
    return subprocess.Popen([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-init_hw_device", f"d3d11va=hc:{vdd[0]}", "-filter_hw_device", "hc", "-filter_complex",
        f"ddagrab=output_idx={vdd[1]}:framerate=1000:dup_frames=0:draw_mouse=1,hwdownload,format=bgra,"
        f"crop={w}:{h}:{area.left - mon.left}:{area.top - mon.top}[v]",
        "-map", "[v]", "-t", "600", *encoder(),
        "-pix_fmt", "yuv420p", str(raw)], stdin=subprocess.PIPE, creationflags=subprocess.HIGH_PRIORITY_CLASS)


def stop_ffmpeg(ff, hand):
    """A still screen gives no frames, and ffmpeg sees the quit key only at the next one: nudge the
    pointer until it goes. The nudges fall after the end of the cut."""
    if hand.foreign or not hand.at:
        ff.kill()  # somebody is at the machine: hands off, the take is lost anyway
        return
    ff.stdin.write(b"q")
    ff.stdin.close()
    x, y = hand.at
    for i in range(150):
        if ff.poll() is not None:
            return
        hand.put(x + i % 2, y)
        time.sleep(0.1)
    ff.kill()
    raise RuntimeError("ffmpeg did not finish; the recording is cut short")


def take(flow, args, out):
    home, front = hi.cursor(), user32.GetForegroundWindow()
    vanish, hwnd, old_layout = wt.BOOL(), None, None
    user32.SystemParametersInfoW(VANISH_GET, 0, ctypes.byref(vanish), 0)
    app = ff = pid = None
    before = windows()
    profile = tempfile.mkdtemp(prefix="realrec-")
    web = getattr(flow, "URL", None)
    name = None if web else Path(flow.LAUNCH[0]).name.lower()
    moved = switched = False
    try:
        with hi.Hand(args.seed, args.speed, args.habits, args.strokes) as hand:
            print(f"SEED {hand.seed}", flush=True)
            switched = True
            switch_screen("on")
            check = capture_script("find-vdd.ps1", "-Check")
            vdd = re.search(r"confirmed: adapter=(\d+) output_idx=(\d+)", check)
            if not vdd:
                raise RuntimeError("the virtual display did not pass its check")
            user32.SystemParametersInfoW(VANISH_SET, 0, None, 0)  # Chrome reads it when it starts
            if web:
                app = subprocess.Popen([
                    CHROME, f"--user-data-dir={profile}", f"--remote-debugging-port={args.port}", "--no-first-run",
                    "--no-default-browser-check", "--lang=en-US", "--disable-extensions",
                    "--allow-browser-signin=false",
                    f"--force-device-scale-factor={getattr(flow, 'SCALE', 1.25)}",
                    "--disable-features=Translate", "--new-window", web])
            else:
                if name in map(image, before.values()):
                    raise RuntimeError(f"{name} is already open: close it first, a new window could join it")
                app = subprocess.Popen(flow.LAUNCH)
            hwnd, pid = main_window(app, name, None if web else before)
            capture_script("place-window.ps1", "-Handle", str(hwnd))
            user32.ShowWindow(ctypes.c_void_p(hwnd), 3)  # maximised: clear of the taskbar
            time.sleep(1)
            mi = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
            user32.GetMonitorInfoW(ctypes.c_void_p(user32.MonitorFromWindow(ctypes.c_void_p(hwnd), 2)), ctypes.byref(mi))

            pw = page = None
            if web:
                from playwright.sync_api import sync_playwright
                pw = sync_playwright().start()
            try:
                if pw:
                    pages = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{args.port}").contexts[0].pages
                    page = next(p for p in pages if p.url.startswith(("http", "file:")))
                ui = Ui(hand, page, mi.work, out)
                if hasattr(flow, "prepare"):
                    flow.prepare(ui)
                # Preparing took a while: nobody may have come back, or started a recording, since.
                hand.check()
                if other_recording():
                    raise hi.SomebodyElse("another ffmpeg started meanwhile")

                moved = True
                hand.bounds = mi.work.left, mi.work.top, mi.work.right, mi.work.bottom
                # A click on the title bar brings the window to the front.
                title = (mi.work.left + mi.work.right) // 2, mi.work.top + 12
                bring_up(hwnd, *title)
                hand.put(*title)
                hand.press()
                time.sleep(0.08)
                hand.release()
                time.sleep(0.4)
                if user32.GetForegroundWindow() != hwnd:
                    raise RuntimeError("the window did not come to the front")
                # US keyboard, so keys mean what they say and no input-method bar shows.
                tid = user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), None)
                old_layout = user32.GetKeyboardLayout(tid)
                user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0050, None, ctypes.c_void_p(hand.us))
                time.sleep(0.8)
                ui.calibrate()
                ui.start_pointer(flow)
                time.sleep(0.4)
                raw = out / "raw.mkv"
                if not args.rehearse:
                    ff = start_ffmpeg(raw, vdd.groups(), mi.mon, mi.work)
                    started = time.perf_counter()
                    time.sleep(1.5)
                    if ff.poll() is not None:
                        raise RuntimeError("ffmpeg did not start")
                ui.t0 = hand.t0 = time.perf_counter()
                flow.perform(ui)
                ui.mark("end")
                ended = time.perf_counter()
                length = ended - ui.t0
                lead = ui.t0 - started - 1.1 if ff else 0  # from the start of the clip to t0
                (out / "take.json").write_text(json.dumps({
                    "flow": str(Path(args.flow).resolve()), "url": web, "seed": hand.seed, "speed": args.speed, "habits": args.habits, "fps": args.fps,
                    "window": [mi.work.right - mi.work.left, mi.work.bottom - mi.work.top],
                    "scale": getattr(flow, "SCALE", 1.25) if web else None, "values": getattr(flow, "VALUES", {}),
                    "marks": [[name, round(lead + t, 2)] for name, t in ui.marks]}, indent=1, ensure_ascii=False), encoding="utf-8")
                (out / "actions.json").write_text(json.dumps({"seed": hand.seed, "speed": args.speed, "seconds": round(length, 1),
                                                              "actions": hand.log}, indent=1))
            finally:
                if ff and ff.poll() is None:
                    stop_ffmpeg(ff, hand)
                if pw:
                    pw.stop()
        if ff:
            mp4 = out / "take.mp4"
            # Even frames; skip most of the lead-in; hold the last picture, as a still screen gave no frames.
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw),
                            "-vf", f"fps={args.fps},tpad=stop_mode=clone:stop_duration=60,trim=start=0.8,setpts=PTS-STARTPTS",
                            "-t", f"{ended - started - 1.1:.2f}", "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p",
                            "-movflags", "+faststart", str(mp4)], check=True)
            print(f"RECORDED {mp4.resolve()}", flush=True)
    finally:
        if ff and ff.poll() is None:
            ff.kill()
        if old_layout:
            user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0050, None, ctypes.c_void_p(old_layout))
            time.sleep(0.3)
        for p in {pid, app.pid if app and app.poll() is None else None} - {None}:
            subprocess.run(["taskkill", "/PID", str(p), "/T", "/F"], capture_output=True)
        user32.SystemParametersInfoW(VANISH_SET, 0, ctypes.c_void_p(vanish.value), 0)
        if moved:
            user32.SetCursorPos(*home)
        if front:
            user32.SetForegroundWindow(ctypes.c_void_p(front))
        time.sleep(1)
        shutil.rmtree(profile, ignore_errors=True)
        if switched:
            try:
                switch_screen("off")
            except (RuntimeError, OSError, subprocess.SubprocessError) as e:
                print(f"the display may still be on: {e}", flush=True)  # the take itself is fine
        print("CLEANED UP", flush=True)


def common_arguments(doc):
    """What this recorder and record_x11.py share."""
    ap = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("flow")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, help="same seed, same planned motion and typing")
    ap.add_argument("--speed", choices=[*hi.SPEEDS, hi.ME], default=hi.DEFAULT_SPEED, help="mouse and typing speed; me needs --strokes or --profile")
    ap.add_argument("--profile", help="a profile made by realrec learn, for --speed me")
    ap.add_argument("--strokes", help="recorded mouse strokes (strokes.py), for --speed me")
    ap.add_argument("--again", help="take.json of an earlier take: same seed, speed, fps, url and values")
    ap.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="change one of the flow's VALUES")
    ap.add_argument("--url", help="open this instead of the flow's URL")
    ap.add_argument("--rehearse", action="store_true", help="do everything except record")
    ap.add_argument("--fps", type=int, default=60)
    return ap


def load_settings(args):
    """The flow with --again, --set and --url applied; --again also fills seed, speed, profile and fps."""
    flow = load_flow(args.flow)
    values, old = getattr(flow, "VALUES", {}), {}
    args.habits = getattr(args, "habits", None)  # the studio hands it over ready
    if getattr(args, "profile", None):
        import habits
        args.habits, args.speed = habits.load(args.profile), hi.ME
    if args.again:
        old = json.loads(Path(args.again).read_text(encoding="utf-8"))
        args.seed, args.speed, args.habits, args.fps = old["seed"], old["speed"], old.get("habits"), old["fps"]
        values.update(old["values"])
    if args.speed not in (*hi.SPEEDS, hi.ME):
        sys.exit(f"there is no speed {args.speed!r} any more: use me or fast")
    for item in args.set:
        name, _, value = item.partition("=")
        if name not in values:
            sys.exit(f"the flow has no VALUES[{name!r}]")
        values[name] = value
    if args.speed not in (*hi.SPEEDS, hi.ME):
        sys.exit(f"there is no speed {args.speed!r}: use {' or '.join((*hi.SPEEDS, hi.ME))}")
    if args.speed == hi.ME and not (args.habits or args.strokes):
        sys.exit("--speed me needs --strokes FILE or --profile FILE")
    if hasattr(flow, "URL"):
        flow.URL = args.url or old.get("url") or flow.URL
    return flow


def main():
    ap = common_arguments(__doc__)
    ap.add_argument("--idle", type=int, default=300, help="seconds without input before a take")
    ap.add_argument("--max-wait", type=int, default=120, help="minutes to wait for the machine to be free")
    ap.add_argument("--port", type=int, default=9388)
    args = ap.parse_args()
    flow, out = load_settings(args), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    wait_free(args.idle, args.max_wait)
    try:
        take(flow, args, out)
    except hi.SomebodyElse as e:
        sys.exit(f"ABORTED: {e}. Run it again; it waits until the machine is free.")


if __name__ == "__main__":
    main()
