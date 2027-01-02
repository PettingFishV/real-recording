"""Lint, checks, choice of take and contact-sheet times. No packages needed."""
import contextlib
import copy
import importlib.util
import io
import json
import math
import random
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/real-recording/skills/real-recording/scripts"))
import clip
import human_input as hi
import lint
import qc

GOOD = '''URL = "app/index.html"
def perform(ui):
    ui.click(ui.page.locator("#a"))
    assert ui.page.locator("#b").count()
    ui.mark("done")
    ui.read(1.4, 1.9)
'''


class LintTest(unittest.TestCase):
    def problems(self, old="", new="", pair=False):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "flow.py"
            path.write_text(GOOD.replace(old, new) if old else GOOD, encoding="utf-8")
            return lint.check(path, pair)[1]

    def test_good_flow(self):
        self.assertEqual(self.problems(pair=True), [])
        self.assertEqual(self.problems('ui.click(ui.page.locator("#a"))', 'ui.warm_type("hello")\n    ui.click(ui.page.locator("#a"))'), [])

    def test_back_to_mouse(self):
        self.assertEqual(self.problems("ui.click(", "ui.back_to_mouse()\n    ui.click("), [])

    def test_each_mistake_is_named(self):
        for old, new, said in (
                ('ui.click(ui.page.locator("#a"))', 'ui.page.locator("#a").click()', "without the pointer"),
                ('ui.click(ui.page.locator("#a"))', 'ui.page.fill("#a", "x")', "ui.type"),
                ('ui.click(ui.page.locator("#a"))', 'ui.press("a")', "does not exist"),
                ("ui.click(", "ui._back_to_mouse()\n    ui.click(", "ui._back_to_mouse does not exist"),
                ('ui.mark("done")', "time.sleep(1)", "time.sleep"),
                ('assert ui.page.locator("#b").count()', "pass", "checks nothing"),
                ("ui.read(1.4, 1.9)", "pass", "must end with ui.read"),
                ('URL = "app/index.html"', "", "needs URL"),
                ("def perform", "def play", "needs def perform"),
                ("ui.click(", "ui.click((", "line 3")):
            with self.subTest(new):
                self.assertIn(said, " ".join(self.problems(old, new)))

    def test_pair_needs_a_mark(self):
        self.assertIn("ui.mark", " ".join(self.problems('ui.mark("done")', "pass", pair=True)))

    def test_prepare_may_act_on_the_page(self):
        self.assertEqual(self.problems("def perform", 'def prepare(ui):\n    ui.page.click("#x")\ndef perform'), [])


RING = '''ring = screen.root.create_window(0, 0, 76, 76, 0, 24, X.InputOutput)
ring.shape_mask(shape.SO.Set, shape.SK.Bounding, 0, 0, mask)
'''
BADGE = "() => { const keys = document.createElement('div'); document.body.append(keys) }"


# Shapes seen in real recordings: (file, text, what the message says).
PAGE_MARKS = [
    ("main.js", """addEventListener('pointerdown', e => { const r = document.createElement('div'); r.className = 'ring';
  r.style.left = e.clientX + 'px'; r.style.top = e.clientY + 'px'; document.body.append(r); setTimeout(() => r.remove(), 620); }, true);""", "click mark"),
    ("main.js", """window.addEventListener("mousedown",t=>{const n=document.createElement("i");n.style.cssText=`left:${t.pageX}px;top:${t.pageY}px`,document.body.appendChild(n),setTimeout(()=>n.remove(),400)})""", "click mark"),
    ("main.js", """const halo = document.querySelector('#halo');
document.addEventListener('mousemove', e => { halo.style.left = e.clientX + 'px'; });""", "click mark"),
    ("page.html", """<b id=keys></b><script>const keys = document.getElementById('keys');
addEventListener('keydown', e => { keys.textContent = e.key === ' ' ? 'Space' : e.key; keys.style.visibility = 'visible'; }, true);</script>""", "keys"),
    ("main.ts", """const names: Record<string, string> = { ' ': 'Space' }
const add = (text: string, kind = '') => {
  const key = document.createElement('kbd')
  key.textContent = text // it's the name
  strip.append(key)
}
document.addEventListener(
  'keydown',
  event => {
    if (event.isComposing || ['Shift', 'Process'].includes(event.key)) return
    if (event.ctrlKey) add(`Ctrl + ${event.key.toUpperCase()}`, 'chord')
    else add(names[event.key] ?? event.key)
  },
  true,
)""", "keys"),
    ("main.ts", """document.addEventListener('keydown', ({ key, code, repeat }) => {
    if (repeat) return;
    const chip = document.createElement('kbd');
    const name = names[key] ?? (plus.includes('Ctrl') ? key.toUpperCase() : key);
    chip.textContent = [...plus, name].join('+');
    held.set(code, chip);
}, true);""", "keys"),
    ("main.js", """window.addEventListener('keydown', e => {
    const [keys, time] = line.children;
    if (e.key.length === 1) { keys.append(e.key); }
});""", "keys"),
    ("Keys.vue", """<script setup lang="ts">
const keys = ref<{ name: string; count: number }[]>([])
onMounted(() =>
  document.addEventListener('keydown', (ev) => {
      const name = names[ev.code]
      if (!name) return
      keys.value = [...keys.value.slice(-3), { name, count: 1 }]
    }, true)
)
</script>
<template><kbd v-for="(key, i) in keys" :key="i">{{ key.name }}</kbd></template>""", "keys"),
    ("Keys.tsx", """useEffect(() => { window.addEventListener('keydown', onKey) }, [])
function onKey(e: KeyboardEvent) { setPressed(list => [...list, e.key]) }
return <p>{pressed.map(k => <kbd>{k}</kbd>)}</p>""", "keys"),
    ("main.ts", """for (const type of ['keydown', 'keyup', 'blur']) {
  window.addEventListener(type, event => {
      const key = (event as KeyboardEvent).key;
      document.querySelectorAll<HTMLElement>('[data-cap]').forEach(cap => {
        if (type === 'blur' || cap.dataset.cap === key) cap.classList.toggle('down', type === 'keydown');
      });
    }, true);
}""", "keys"),
    ("main.js", """document.addEventListener("keydown",({key:e,code:t,repeat:r})=>{if(r)return;const o=[...c],s=document.createElement("kbd"),d=g[e]??(o.includes("Ctrl")?e.toUpperCase():e);s.textContent=[...o,d].join("+"),s.className="down"},!0);""", "keys"),
    ("main.js", """for(const t of["keydown","keyup","blur"])window.addEventListener(t,e=>{const n=e.key;document.querySelectorAll("[data-cap]").forEach(o=>{(t==="blur"||o.dataset.cap===n)&&o.classList.toggle("down",t==="keydown")})},!0);""", "keys"),
    ("main.js", """const seen = [];
document.addEventListener('click', e => {
  const at = e.composedPath().find(n => n.tagName === 'BUTTON');
  if (!at) return;
  seen.push(at.tagName === 'INPUT' ? 'search box' : at.textContent.trim());
  line.textContent = 'Clicks: ' + seen.slice(-6).join(' > ');
}, true);""", "clicks"),
    ("List.vue", """<script setup>
const add = (name) => { log.value = [...log.value.slice(-5), { name, count: 1 }] }
onMounted(() => { addEventListener('click', (ev) => ev.detail && add('Click'), true) })
</script>
<template><kbd v-for="one in log">{{ one.name }}</kbd></template>""", "clicks"),
]
PAGE_PLAIN = [
    "document.addEventListener('keydown', e => { if (e.key === 'Escape') { menu.remove(); status.textContent = 'Closed'; } });",
    "window.addEventListener('keydown', e => { const run = commands[e.key]; if (run) { run(); title.textContent = run.label; } });",
    "document.addEventListener('keydown', e => { const hit = rows.find(r => r.hotkey === e.key); if (hit) name.textContent = hit.name; });",
    "const pressed = new Set(); addEventListener('keydown', e => { pressed.add(e.code); }); addEventListener('keyup', e => pressed.delete(e.code));",
    "const typed = []; addEventListener('keydown', e => { typed.push(e.key); if (typed.join('') === SECRET) start(); });",
    "input.addEventListener('keydown', e => { hint.textContent = e.key; });",
    "document.addEventListener('mousedown', e => { if (!menu.contains(e.target)) menu.classList.remove('open'); });",
    "document.addEventListener('click', e => { const id = e.target.dataset.id; open.push(id); label.textContent = 'Saved'; });",
    "document.addEventListener('pointerdown', e => { x = e.clientX; box.style.left = x + 'px'; });",
    "document.addEventListener('pointermove', e => { dragged.style.left = e.clientX - dx + 'px'; });",
    "canvas.addEventListener('click', e => { const p = document.createElement('div'); p.className = 'popup'; p.style.left = e.clientX + 'px'; document.body.append(p); setTimeout(() => p.focus()); });",
    "document.addEventListener('keydown', e => { document.querySelectorAll('button').forEach(b => b.classList.toggle('focus', b === active)); });",
    "document.addEventListener('keydown', onKey",
]


class OverlayTest(unittest.TestCase):
    def found(self, flow, files=(), extra=(), commands=()):
        """What the overlay check says about this flow, with files {path: text} beside it."""
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in {"flow.py": flow, **dict(files)}.items():
                path = Path(tmp) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            return lint.overlays(Path(tmp) / "flow.py", [Path(tmp) / f for f in extra], commands)

    def test_marks_drawn_by_the_flow(self):
        act = 'ui.click(ui.page.locator("#a"))'
        for new, said in (
                ("w = screen.root.create_window(0, 0, 9, 9)", "window"),
                ("w.shape_mask(1, 2, 3)", "window"),
                ("import tkinter", "window"),
                ('open("/tmp/ring.py", "w").write("root.create_window(0, 0, 9, 9)")', "window"),
                ('subprocess.Popen(["screenkey", "--no-systray"])', "screenkey"),
                ('subprocess.run("sleep 1; /usr/bin/key-mon &", shell=True)', "key-mon"),
                ('ui.page.add_style_tag(content="#a { outline: 3px solid red }")', "add_style_tag"),
                ('ui.page.add_script_tag(url="ring.js")', "add_script_tag"),
                (f'ui.page.add_init_script("""{BADGE}""")', "createElement"),
                (f'ui.page.evaluate("""{BADGE}""")', "createElement"),
                ("ui.page.locator('#a').evaluate(\"e => e.style.outline = '3px solid red'\")", "style"),
                ("ui.page.evaluate(\"document.body.insertAdjacentHTML('beforeend', '<b>Ctrl+C</b>')\")", "insertAdjacentHTML"),
                ('ui.page.locator("#a").highlight()', "highlight"),
                ('subprocess.run(["ffmpeg", "-i", "a.mp4", "-vf", "drawtext=text=Save", "b.mp4"])', "drawtext"),
                ('subprocess.run(["ffmpeg", "-filter_complex", "[0][1]overlay=10:10", "b.mp4"])', "overlay")):
            with self.subTest(new):
                self.assertIn(said, " ".join(self.found(GOOD.replace(act, act + "\n    " + new))))

    def test_a_script_kept_in_a_constant_is_named_by_its_line(self):
        flow = f'JS = """\n{BADGE}"""\n' + GOOD.replace("def perform", "def prepare(ui):\n    ui.page.evaluate(JS)\n\n\ndef perform")
        self.assertRegex(self.found(flow)[0], r"^flow\.py line 2: .*createElement")

    def test_marks_in_the_settings_and_files(self):
        for line, files in (
                ('PACKAGES = ["screenkey"]', {}),
                ('SERVE = "node echo.js & sleep 1; exec screenkey --mouse"', {}),
                ('FILES = ["tools/screenkey"]', {"tools/screenkey": "x"}),
                ('FILES = ["ring.py"]', {"ring.py": RING}),
                ('FILES = ["marks.py"]', {"marks.py": f'def on(page):\n    page.evaluate("""{BADGE}""")\n'}),
                ('FILES = ["app"]', {"app/ring.py": RING}),
                ('FILES = ["app"]', {"app/start.sh": "#!/bin/sh\nscreenkey &\nexec app\n"})):
            with self.subTest(line=line, files=list(files)):
                self.assertTrue(self.found(line + "\n" + GOOD, files))

    def test_marks_from_the_command_line(self):
        self.assertTrue(self.found(GOOD, {"ring.py": RING}, extra=["ring.py"]))
        self.assertTrue(self.found(GOOD, commands=["screenkey & npm start"]))

    def test_script_file_beside_the_flow(self):
        flow = GOOD.replace("    assert", '    ui.page.add_init_script(path="ring.js")\n    assert')
        self.assertTrue(self.found(flow, {"ring.js": BADGE}))
        self.assertEqual(self.found(flow, {"ring.js": "Date.now = () => 0"}), [])

    def test_the_app_and_ordinary_flows_pass(self):
        act = 'ui.click(ui.page.locator("#a"))'
        for flow, files in (
                (GOOD, {}),
                ('"""Records without screenkey; nothing calls create_window."""\n' + GOOD, {}),
                (GOOD.replace(act, 'ui.type("screenkey")'), {}),
                (GOOD.replace(act, "ui.wait_until(lambda: ui.page.evaluate(\"document.querySelector('#a').style.color === 'red'\"))"), {}),
                (GOOD.replace(act, 'ui.page.add_init_script("localStorage.setItem(\'theme\', \'dark\')")'), {}),
                (GOOD.replace(act, 'ui.click(ui.page.locator(".overlay .caption"))'), {}),
                ('FILES = ["app"]\nLAUNCH = ["python3", "app/tool.py"]\n' + GOOD,
                 {"app/tool.py": "import tkinter\ntip = tkinter.Toplevel()\ntip.overrideredirect(True)\n",
                  "app/index.js": BADGE, "app/node_modules/x/run.sh": "screenkey\n"})):
            with self.subTest(flow):
                self.assertEqual(self.found(flow, files), [])

    PAGE = GOOD.replace("app/index.html", "page/index.html")

    def test_marks_drawn_by_a_page_made_for_the_recording(self):
        for name, text, said in PAGE_MARKS:
            with self.subTest(name + ": " + text[:60]):
                hits = self.found(self.PAGE, {"page/index.html": "<script src=main.js></script>", f"page/{name}": text})
                self.assertEqual(len(hits), 1, hits)
                self.assertIn(said, hits[0])
                self.assertIn(f"page/{name} line ", hits[0])

    def test_where_page_files_are_looked_for(self):
        ring = PAGE_MARKS[0][1]
        flow = 'URL = "http://localhost:8000/"\nSERVE = "serve"\n' + self.PAGE.split("\n", 1)[1]
        self.assertTrue(self.found('FILES = ["app"]\n' + flow, {"app/x.ts": ring}))
        self.assertTrue(self.found('FILES = ["x.js"]\n' + flow, {"x.js": ring}))
        self.assertTrue(self.found('FILES = ["app"]\n' + flow, {"app/board.py": f'MARKS = """<script>{ring}</script>"""\n'}))
        self.assertTrue(self.found('BASE = "my-image"\n' + flow, {"env/page.html": f"<script>{ring}</script>"}))
        self.assertTrue(self.found(self.PAGE.replace("URL", "BEFORE", 1), {"page/index.html": "", "page/x.js": ring}))
        self.assertEqual(self.found(flow, {"env/page.html": f"<script>{ring}</script>"}), [])
        for path in ("page/node_modules/a/x.js", "page/dist/x.js", "page/vendor/x.js", "page/x.min.js"):
            with self.subTest(path):
                self.assertEqual(self.found(self.PAGE, {"page/index.html": "", path: ring}), [])

    def test_ordinary_page_code_passes(self):
        for text in PAGE_PLAIN:
            with self.subTest(text[:70]):
                self.assertEqual(self.found(self.PAGE, {"page/index.html": "", "page/main.js": text}), [])

    def test_the_flows_of_this_repository_pass(self):
        top = Path(__file__).resolve().parents[1]
        flows = [*top.glob("examples/*/flow.py"), *top.glob("evals/flows/*.py")]
        self.assertGreaterEqual(len(flows), 5)
        for flow in flows:
            with self.subTest(flow.name):
                self.assertEqual(lint.overlays(flow), [])


class OverlayCommandTest(unittest.TestCase):
    """realrec up to the point where Docker would start."""
    def run_clip(self, *options):
        with tempfile.TemporaryDirectory() as tmp:
            flow, out = Path(tmp) / "flow.py", Path(tmp) / "out"
            flow.write_text('PACKAGES = ["screenkey"]\n' + GOOD.replace("app/index.html", "http://example.test/"), encoding="utf-8")
            pack = io.BytesIO()
            with tarfile.open(fileobj=pack, mode="w") as tar:
                data = json.dumps({"pass": True, "clips": {}}).encode()
                info = tarfile.TarInfo("verdict.json")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            said = io.StringIO()
            with mock.patch.object(sys, "argv", ["realrec", str(flow), "--out", str(out), "--speed", "fast", *options]), \
                    mock.patch.object(clip.rc, "find_docker", return_value=["docker"]), mock.patch.object(clip.rc, "build", return_value="tag"), \
                    mock.patch.object(clip, "play", return_value=pack.getvalue()) as play, \
                    contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
                try:
                    clip.main()
                    code = 0
                except SystemExit as e:
                    code = e.code
            verdict = out / "verdict.json"
            return code, said.getvalue(), play.called, json.loads(verdict.read_text(encoding="utf-8")) if verdict.exists() else None

    def test_stops_before_recording(self):
        code, said, played, verdict = self.run_clip()
        self.assertEqual((code, played, verdict), (2, False, None))
        self.assertRegex(said, r"(?s)^FAIL .*screenkey.*-> .*ask the owner")

    def test_a_python_without_safe_unpacking_is_refused(self):
        with mock.patch.object(clip, "tarfile", SimpleNamespace()):
            code, said, played, _ = self.run_clip("--owner-approved-overlay", "client wants keys, asked 3 May")
        self.assertEqual((code, played), (4, False))
        self.assertIn("is too old", said)

    @unittest.skipUnless(hasattr(tarfile, "data_filter"), "clip.py refuses this Python")  # 3.10.11, the last 3.10 installer for macOS and Windows
    def test_the_owner_can_allow_it_and_the_verdict_says_so(self):
        code, said, played, verdict = self.run_clip("--owner-approved-overlay", "client wants keys, asked 3 May")
        self.assertEqual((code, played), (0, True))
        self.assertEqual(verdict["owner_approved_overlay"]["reason"], "client wants keys, asked 3 May")
        self.assertIn("screenkey", " ".join(verdict["owner_approved_overlay"]["found"]))
        self.assertIn("client wants keys", said)

    def test_the_approval_needs_a_reason(self):
        code, _, played, _ = self.run_clip("--owner-approved-overlay", " ")
        self.assertEqual((code, played), (2, False))


def move(ms, corrections, px=400):
    return {"k": "move", "t": 1, "px": px, "ms": ms, "corrections": corrections, "late": 1}


FACTS = {"seconds": 12.0, "frames": 720, "black": 0, "repeats": [], "moving": 100, "unseen": 2, "hidden": 5,
         "changes": [(1.0, 900), (4.0, 30), (6.0, 2000), (10.0, 5000)], "grab": {"fps": 120, "median": 8, "p99": 9, "max": 9, "lost": 9}}
ACTIONS = [move(500, 1), move(640, 2), move(430, 0)]
MARKS = [["done", 10.0], ["end", 11.8]]


class CheckTest(unittest.TestCase):
    def bad(self, actions=ACTIONS, marks=MARKS, windows=(), **change):
        facts = {**copy.deepcopy(FACTS), **change}
        return [c[0] for c in qc.failed(qc.judge(facts, actions, marks, ["done", "end"], windows))]

    def test_good_take(self):
        self.assertEqual(self.bad(), [])

    def test_a_page_that_never_rests_is_judged_by_its_last_action(self):
        always = [(k / 60, 900) for k in range(720)]
        self.assertEqual(self.bad(changes=always), [])
        self.assertEqual(self.bad(changes=always, actions=ACTIONS + [{**move(500, 3), "t": 10.9}]), ["result stays"])
        self.assertEqual(self.bad(changes=always, actions=ACTIONS + [{**move(200, 0, 4), "t": 10.9, "rest": True}]), [])

    def test_a_page_never_rests_however_often_it_is_drawn(self):
        for what, every, n, want in (("each frame, little by little", 1, 130, True), ("15 times a second", 4, 400, True),
                                     ("a pointer under way", 1, 27, False), ("once a second", 60, 900, False)):
            with self.subTest(what):
                self.assertEqual(qc.restless([(k / 60, n) for k in range(0, 720, every)], 12.0), want)

    def test_a_short_clip_of_a_page_that_loads_does_not_count_as_always_moving(self):
        def bursts(*spans):
            return [(k / 60, 900) for a, b in spans for k in range(round(a * 60), round(b * 60))]
        for what, seconds, changes, want in (
                ("one long load", 5.0, bursts((0.5, 3.5)), False),
                ("a load at the end", 6.0, bursts((3.0, 6.0)), False),
                ("loads in each third", 5.0, bursts((0.2, 1.0), (2.0, 2.8), (4.0, 4.9)), False),
                ("an animation in a short clip", 5.0, bursts((0, 5)), True),
                ("an animation after a blank start", 6.0, bursts((0.9, 6)), True),
                ("an animation that a click starts", 12.0, bursts((6.5, 12)), True),
                ("an animation that ended", 12.0, bursts((0, 10)), False)):
            with self.subTest(what):
                self.assertEqual(qc.restless(changes, seconds), want)

    def test_a_load_that_ends_with_a_short_clip_is_refused(self):
        loads = {"seconds": 6.0, "frames": 360, "changes": [(k / 60, 900) for a, b in ((1.0, 2.2), (4.5, 5.7)) for k in range(round(a * 60), round(b * 60))]}
        self.assertEqual(self.bad(marks=[["done", 4.0], ["end", 5.8]], **loads), ["result stays"])

    def test_each_broken_take_fails_its_own_check(self):
        for want, change in (
                ("no black picture", {"black": 3}),
                ("no repeated frames", {"repeats": [(3.2, 1)]}),
                ("even capture", {"grab": {**FACTS["grab"], "max": 250, "lost": 250}}),
                ("pointer found", {"unseen": 60}),
                ("length", {"seconds": 75.0, "changes": [(t, 900) for t in range(1, 74)]}),
                ("not frozen", {"changes": [(1.0, 900), (10.0, 900)]}),
                ("no idle wait", {"actions": ACTIONS + [{"k": "ready", "t": 5.0}, {"k": "click", "t": 7.6}]}),
                ("result stays", {"changes": FACTS["changes"] + [(11.8, 900)]}),
                ("something happens", {"changes": [(t, 20) for t in range(1, 12)], "actions": [{**m, "t": 3 * i, "ms": 2500} for i, m in enumerate(ACTIONS + [move(800, 1)])]}),
                ("marks", {"marks": MARKS[1:]}),
                ("no other window", {"windows": ["Update available"]}),
                ("input on time", {"actions": ACTIONS + [{**move(700, 0), "late": 90}]}),
                ("first key on time", {"actions": ACTIONS + [{"k": "type", "t": 5, "ms": 900, "behind": 151}]}),
                ("moves differ", {"actions": [move(500, 1), move(505, 1), move(510, 1)]}),
                ("moves calm", {"actions": [move(500, 2), move(640, 3), move(800, 2)]})):
            with self.subTest(want):
                self.assertEqual(self.bad(**change), [want])

    def test_the_wait_from_ready_to_the_next_input(self):
        ready = {"k": "ready", "t": 5.0}
        # Measured in a take: drawn at 12.4 s, a shift of 4 px at 18.0 s, the next move at 18.7 s.
        taken = [{"k": "keys", "t": 11.0}, {**ready, "t": 12.4}, {**move(80, 0, px=4), "t": 17.97}, {**move(256, 0, px=311), "t": 18.72}]
        self.assertAlmostEqual(qc.idle(taken)[0], 6.32)
        self.assertAlmostEqual(qc.idle(taken)[1], 12.8)
        for k in "click", "type", "keys", "scroll":
            self.assertEqual(qc.idle([ready, {"k": k, "t": 6.0}, {"k": "click", "t": 9.0}]), (1.0, 5.4))
        self.assertEqual(qc.idle([{"k": "click", "t": 4.0}, ready]), (0.0, 0.0))  # nothing comes after it
        self.assertEqual(qc.idle(ACTIONS), (0.0, 0.0))
        self.assertEqual(self.bad(actions=ACTIONS + [ready, {"k": "click", "t": 7.5}]), [])

    def test_speed_that_flips_between_frames(self):
        def track(steps):
            x, points = 0, [(0.0, 0, 0)]
            for i, s in enumerate(steps):
                x += s
                points.append(((i + 1) / 60, x, 0))
            return points

        smooth = [round(120 * math.sin(math.pi * (i + 0.5) / 18) ** 2) for i in range(18)]
        self.assertLess(qc.jitter(track([0, *smooth, 0, 0])), 0.05)
        # Measured in a take: the hand seemed to speed up and slow down every other frame.
        self.assertGreater(qc.jitter(track([66, 125, 79, 128, 153, 65, 94, 110, 39, 46])), qc.JITTER)
        self.assertEqual(qc.jitter(track([0, 0])), 0.0)
        self.assertEqual(self.bad(jitter=[(3.0, 0.05)]), [])
        self.assertEqual(self.bad(jitter=[(3.0, 0.114)]), ["steady strokes"])
        self.assertIn("steady strokes", qc.BUSY)
        self.assertEqual(self.bad(jitter=[(3.0, 0.114)], actions=ACTIONS + [{**move(500, 1), "real": True}]), [])

    def test_one_frame_that_jumps(self):
        def track(steps):
            x, points = 0, [(0.0, 0, 0)]
            for i, s in enumerate(steps):
                x += s
                points.append(((i + 1) / 60, x, 0))
            return points

        # Measured in a take: rms 0.069 let it pass, one frame at double the speed did not look like a hand.
        taken = track([1, 14, 36, 58, 66, 130, 102, 126, 104, 86, 84, 52, 28, 11, 5, 14, 14, 10, 1])
        self.assertLess(qc.jitter(taken), qc.JITTER)
        self.assertGreater(qc.spike(taken), qc.SPIKE)
        smooth = [round(120 * math.sin(math.pi * (i + 0.5) / 18) ** 2) for i in range(18)]
        self.assertLess(qc.spike(track(smooth)), 0.1)
        self.assertEqual(qc.spike(track([0, 0])), 0.0)
        self.assertEqual((qc.SPIKE_FROM, qc.SPIKE), (250, 0.20))
        self.assertEqual(self.bad(spike=[(3.0, 0.2)]), [])
        self.assertEqual(self.bad(spike=[(3.0, 0.23)]), ["steady strokes"])
        self.assertEqual(self.bad(spike=[(3.0, 0.35)]), ["steady strokes"])
        self.assertEqual(self.bad(spike=[(3.0, 0.35)], actions=ACTIONS + [{**move(500, 1), "real": True}]), [])

    def test_only_long_moves_are_judged_for_jitter(self):
        stubs = {name: mock.MagicMock() for name in ("av", "cv2", "numpy") if not importlib.util.find_spec(name)}
        with mock.patch.dict(sys.modules, stubs):
            for name in ("finish", "track") if stubs else ():
                sys.modules.pop(name, None)
            import finish
        points = [(i / 60, 100 * min(i, 8), 0) for i in range(30)] + [(i / 60, 800 + 40 * min(i - 30, 8), 0) for i in range(30, 60)]
        facts = finish.pointer_facts(points, [], None, 0.0, 60)
        self.assertEqual([t for t, _ in facts["jitter"]], [0.0])
        self.assertEqual([t for t, _ in facts["spike"]], [0.0, 0.5])  # from 250 px, jitter only from 650

    def test_planner_seldom_fails_the_motion_checks(self):
        rng, bad = random.Random(5), 0
        for _ in range(400):
            log = []
            for _ in range(4):
                log.append({"k": "move", **hi.shape(hi.plan_move(rng, 0, 0, rng.uniform(200, 900), rng.uniform(-300, 300), rng.uniform(20, 80)))})
            bad += bool(qc.failed(qc.plan_checks(log)))
        self.assertLess(bad / 400, 0.1)

    def test_best_take(self):
        take = lambda repeats, *ok: {"repeats": repeats, "checks": [("c", o, "take", "") for o in ok]}
        self.assertEqual(qc.best([take(3, False, True), take(0, True, True), take(0, True, True)]), 1)
        self.assertEqual(qc.best([take(3, False), take(1, False), take(2, False)]), 1)


class StudioMaxPaceTest(unittest.TestCase):
    def _run_with_flow(self, flow_text, start_pace=1, tries=5, dry=False, actions=()):
        if importlib.util.find_spec("numpy"):
            import numpy  # noqa: F401  (avoid mock.patch.dict unloading C-extension on exit)
        stubs = {}
        for mod in ("Xlib", "Xlib.ext", "Xlib.protocol", "cv2", "av", "numpy"):
            if mod not in sys.modules and not importlib.util.find_spec(mod.split(".")[0]):
                stubs[mod] = mock.MagicMock()
        with mock.patch.dict(sys.modules, stubs):
            had_studio = "studio" in sys.modules
            prev_studio = sys.modules.pop("studio", None)
            had_rx = "record_x11" in sys.modules
            prev_rx = sys.modules.pop("record_x11", None)
            try:
                import studio
                with tempfile.TemporaryDirectory() as tmp:
                    flow_path = Path(tmp) / "flow.py"
                    flow_path.write_text(flow_text, encoding="utf-8")
                    job = SimpleNamespace(
                        flow=str(flow_path), targets=[("clip", "http://example.test/")],
                        static=False, serve=None, user="viewer", seed=7, again=None,
                        habits=None, strokes=None, speed="fast", set=[], size="1920x1080",
                        fps=60, grab=None, tries=tries, pace=start_pace, look=False, dry=dry,
                        keep_raw=False,
                    )
                    paces_set = []
                    take_paces = []

                    class FakeStudio(studio.Studio):
                        def __init__(self, j):
                            self.job = j
                            self.screen = SimpleNamespace(pace=1)
                            self.last_flow = None

                        def set_pace(self, p):
                            paces_set.append(p)
                            self.screen.pace = p

                        def rehearse(self, url, seed):
                            self.flow(url, seed)
                            return ["end"], list(actions), None, None, ""

                        def take(self, name, url, seed, expected, last=True):
                            self.flow(url, seed)
                            take_paces.append(self.screen.pace)
                            return {
                                "name": name, "seed": seed, "pace": self.screen.pace,
                                "out": Path(tmp), "repeats": 1,
                                "checks": [("no repeated frames", False, "take", "busy")],
                            }

                        def close(self):
                            pass

                    with mock.patch.object(studio, "Studio", FakeStudio), \
                            mock.patch.object(studio, "verdict", return_value={"pass": False}), \
                            mock.patch.object(studio, "say"):
                        self.verdict = studio.run(job)
                    return paces_set, take_paces
            finally:
                if stubs:
                    if had_studio:
                        sys.modules["studio"] = prev_studio
                    else:
                        sys.modules.pop("studio", None)
                    if had_rx:
                        sys.modules["record_x11"] = prev_rx
                    else:
                        sys.modules.pop("record_x11", None)

    def test_a_dry_run_fails_when_a_text_had_to_wait_for_its_plan(self):
        for behind, good in (150, True), (151, False):
            self._run_with_flow(GOOD, dry=True, actions=[{"k": "type", "t": 1, "ms": 900, "behind": behind}])
            self.assertEqual(self.verdict["pass"], good)
        self.assertIn("warm_type", self.verdict["reason"])
        self.assertEqual(self.verdict["kind"], "flow")

    def test_max_pace_caps_escalation(self):
        paces_set, take_paces = self._run_with_flow("MAX_PACE = 2\n" + GOOD, start_pace=1, tries=4)
        self.assertEqual(paces_set, [2])
        self.assertEqual(take_paces, [1, 2, 2, 2])
        # Starting at MAX_PACE never escalates further.
        paces_set2, take_paces2 = self._run_with_flow("MAX_PACE = 2\n" + GOOD, start_pace=2, tries=3)
        self.assertEqual(paces_set2, [2])
        self.assertEqual(take_paces2, [2, 2, 2])

    def test_default_pace_escalates_to_slowest(self):
        paces_set, take_paces = self._run_with_flow(GOOD, start_pace=1, tries=5)
        self.assertEqual(paces_set, [2, 4, 8])
        self.assertEqual(take_paces, [1, 2, 4, 8, 8])


if __name__ == "__main__":
    unittest.main()
