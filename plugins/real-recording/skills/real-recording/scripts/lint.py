"""Read a flow without running it: its settings, the mistakes that can be seen in the text, and marks it would add to the picture."""
import ast
import os
import re
from pathlib import Path

import pagemarks

SETTINGS = {"URL", "LAUNCH", "SERVE", "BEFORE", "AFTER", "FILES", "PACKAGES", "BASE", "NETWORK", "WINDOWS", "START", "SCALE", "VALUES"}
UI = {"click", "move", "drag", "type", "warm_type", "back_to_mouse", "scroll", "read", "mark", "ready", "wait_until", "hand", "page", "widget", "box", "aim", "out"}
ACTS = {"click", "dblclick", "fill", "press", "press_sequentially", "type", "check", "uncheck", "select_option", "hover", "tap",
        "drag_to", "set_input_files", "goto", "reload", "dispatch_event", "clear", "focus"}

# Marks on the picture. An app may draw what it likes; the flow, its helpers and pages made for the recording may not (pagemarks.py).
TOOLS = re.compile(r"(?:^|[\s;&|/=('\"])(screenkey|key-?mon|showmethekey(?:-gtk|-cli)?|wshowkeys|keycastr|kmcaster|carnac|keyviz|gromit(?:-mpx)?|"
                   r"highlight-pointer|find-cursor|osd_cat|aosd_cat|xosd-bin|ardesia)(?=$|[\s;&|)'\".:=])", re.I)
WINDOW = re.compile(r"\b(create_window|XCreateWindow|XCreateSimpleWindow|shape_mask|shape_rectangles|XShapeCombine\w+)\b")
SHAPED = re.compile(r"\b(shape_mask|shape_rectangles|XShapeCombine\w+|override_redirect|record_create_context)\b")
FILTER = re.compile(r"\b(drawtext|drawbox)\b|\]\s*(overlay)\b|(?:^|[\s,;'\"])(overlay)=(?=[\w(:'])")
INJECT = re.compile(r"createElement(?:NS)?\b|insertAdjacent(?:HTML|Element|Text)\b|(?:inner|outer)HTML\s*\+?=(?!=)|adoptedStyleSheets|insertRule\b|attachShadow\b|"
                    r"\.style(?:\.\w+|\[[^\]]+\])?\s*\+?=(?!=)|style\.setProperty\b|cssText\b|<style\b|setAttribute\(\s*['\"]style\b")
RUNS_JS = {"evaluate", "evaluate_handle", "evaluate_all", "eval_on_selector", "eval_on_selector_all", "wait_for_function", "add_init_script", "send"}
ALWAYS = {"add_style_tag": "adds CSS to the page", "add_script_tag": "adds a script to the page", "highlight": "draws a box over the page"}
TOOLKITS = {"tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6", "wx", "pygame"}
SKIP = {"node_modules", ".git", "site-packages", ".venv", "venv", "__pycache__", "dist", "build"}


def settings(tree):
    """The flow's constant settings."""
    got = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id in SETTINGS:
            try:
                got[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                pass  # computed; the container sees the value
    return got


def root(node):
    while isinstance(node, (ast.Attribute, ast.Call, ast.Subscript)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else None


def through_ui(func):
    """ui.click(...) or ui.hand.hotkey(...), but not ui.page....click()."""
    while isinstance(func, ast.Attribute):
        if func.attr == "page":
            return False
        func = func.value
    return isinstance(func, ast.Name) and func.id == "ui"


def in_text(text, name, whole):
    """Marks in a shell script, or in any text of a helper."""
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        if hit := TOOLS.search(line):
            yield f"{name} line {n}: {hit[1]} shows keys or clicks on the screen"
        elif whole and (hit := FILTER.search(line)):
            yield f"{name} line {n}: ffmpeg {hit[1] or hit[2] or hit[3]} draws on the picture"


def in_python(text, name, folder):
    """Marks added by a flow or a helper module."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return
    quiet, asked, runs_js, strings = set(), set(), False, []
    for n in ast.walk(tree):
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):
            quiet.add(id(n.value))  # a docstring
        elif isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in SETTINGS for t in n.targets):
            asked |= {id(c) for c in ast.walk(n.value)}
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            what = n.func.attr
            if isinstance(n.func.value, ast.Name) and n.func.value.id == "ui":
                quiet |= {id(a) for a in n.args}  # what the viewer sees typed or named
            runs_js |= what in RUNS_JS
            if what in ALWAYS:
                yield f"{name} line {n.lineno}: .{what}() {ALWAYS[what]}"
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for kit in {(a.name if isinstance(n, ast.Import) else n.module or "").split(".")[0] for a in n.names} & TOOLKITS:
                yield f"{name} line {n.lineno}: {kit} opens a window of its own"
        if isinstance(n, ast.Attribute) and (hit := WINDOW.search(n.attr)):
            yield f"{name} line {n.lineno}: {hit[1]} puts a window of its own on the screen"
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            strings.append(n)
    for n in strings:
        if id(n) in quiet:
            continue
        for said, rule in (("{} shows keys or clicks on the screen", TOOLS), ("{} puts a window of its own on the screen", WINDOW),
                           ("ffmpeg {} draws on the picture", FILTER), *([("{} adds to the page", INJECT)] if runs_js else [])):
            if hit := rule.search(n.value):
                line = n.lineno + n.value[:hit.start(hit.lastindex or 0)].count("\n")
                yield f"{name} line {line}: {said.format((hit[hit.lastindex] if hit.lastindex else hit[0]).strip())}"
        if runs_js and id(n) not in asked and re.fullmatch(r"[^\n]+\.(js|mjs|css)", n.value) and (folder / n.value).is_file():
            for i, line in enumerate((folder / n.value).read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if hit := INJECT.search(line):
                    yield f"{n.value} line {i}: {hit[0].strip()} adds to the page"
                    break


def in_file(path, name, folder):
    """Marks added by one of FILES. In a folder, which is the app, only what no app needs counts."""
    if path.is_dir():
        for top, dirs, names in os.walk(path):
            dirs[:] = sorted(d for d in dirs if d not in SKIP)
            for p in (Path(top) / n for n in sorted(names) if n.endswith((".py", ".sh"))):
                text, label = p.read_text(encoding="utf-8", errors="replace"), f"{name}/{p.relative_to(path).as_posix()}"
                yield from in_text(text, label, False)
                if SHAPED.search(text) and (hit := re.search(r"\bcreate_window\b|\bXCreate\w*Window\b|\brecord_create_context\b", text)):
                    yield f"{label} line {text[:hit.start()].count(chr(10)) + 1}: {hit[0]} for marks over other windows"
    elif path.suffix == ".py":
        yield from in_python(path.read_text(encoding="utf-8", errors="replace"), name, folder)
    elif path.suffix in (".sh", ".bash"):
        yield from in_text(path.read_text(encoding="utf-8", errors="replace"), name, True)


def page_folder(url, folder):
    """What realrec copies and serves for this URL: the top folder of the path, or None."""
    name = url.split("?")[0].split("#")[0]
    page = next((p for p in (folder / name, Path.cwd() / name) if p.is_file()), None) if "://" not in url else None
    parts = Path(name).parts
    return page and (page.parents[len(parts) - 2] if len(parts) > 1 and ".." not in parts and not Path(name).is_absolute() else page.parent)


def overlays(path, files=(), commands=(), urls=()):
    """[what would add a mark to the picture, ...] in the flow, its pages and FILES, and more files, commands and pages from the command line."""
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    try:
        flow = settings(ast.parse(text))
    except SyntaxError:
        return []  # check() names it
    got = [*in_python(text, path.name, path.parent), *(line.replace(" line 1:", ":", 1) for c in commands for line in in_text(c, "--serve", True))]
    pages = {}
    for name in [*flow.get("FILES", []), *files]:
        found = next((p for p in (path.parent / name, Path.cwd() / name) if p.exists()), None)
        if found:
            got += in_file(found, Path(name).name, path.parent)
            pages[found.resolve()] = Path(name).name
    for url in [*urls, *(flow.get(k) for k in ("URL", "BEFORE", "AFTER"))]:
        if isinstance(url, str) and (top := page_folder(url, path.parent)):
            pages[top.resolve()] = top.resolve().name
    if "BASE" in flow and path.parent.resolve() not in pages:  # the page is in the image; its source usually lies beside the flow
        pages |= {p.resolve(): p.name for p in sorted(path.parent.iterdir())
                  if p.name not in pagemarks.SKIP and (p.is_dir() or p.suffix.lower() in pagemarks.TYPES - {".py"})}
    for found, name in pages.items():
        got += pagemarks.in_path(found, name)
    return list(dict.fromkeys(got))


def check(path, pair=False):
    """(settings, [problem, ...])."""
    text = Path(path).read_text(encoding="utf-8")
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        return {}, [f"line {e.lineno}: {e.msg}"]
    got, bad = settings(tree), []
    names = {t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    if not names & {"URL", "LAUNCH", "BEFORE"}:
        bad.append('needs URL = "http://..." or "app/index.html", or LAUNCH = ["program"]')
    if "perform" not in funcs:
        return got, bad + ["needs def perform(ui)"]
    calls, checks = [], 0
    for name, func in funcs.items():
        if name in ("prepare", "reset"):
            continue
        for n in ast.walk(func):
            checks += isinstance(n, ast.Assert)
            if not isinstance(n, ast.Call) or not isinstance(n.func, ast.Attribute):
                continue
            what, owner = n.func.attr, root(n.func)
            calls.append(what)
            checks += what == "wait_until"
            if owner == "time" and what == "sleep":
                bad.append(f"line {n.lineno}: time.sleep: use ui.read() for the viewer or ui.wait_until() for the app")
            elif isinstance(n.func.value, ast.Name) and owner == "ui" and what not in UI:
                bad.append(f"line {n.lineno}: ui.{what} does not exist; there are {', '.join(sorted(UI - {'box', 'aim', 'out', 'hand', 'page'}))}")
            elif what in ACTS and not through_ui(n.func):
                bad.append(f"line {n.lineno}: .{what}() acts on the page without the pointer: use ui.{'type' if what in ('fill', 'press', 'press_sequentially') else 'click'}")
    if not checks:
        bad.append("perform() checks nothing: assert the result, or ui.wait_until(lambda: ...) on it")
    if pair and "mark" not in calls:
        bad.append("a pair needs ui.mark(name) at the moment to compare")
    last = funcs["perform"].body[-1]
    if not (isinstance(last, ast.Expr) and isinstance(last.value, ast.Call) and getattr(last.value.func, "attr", "") == "read"):
        bad.append("perform() must end with ui.read(1.4, 1.9), so that the result stays on screen")
    return got, bad
