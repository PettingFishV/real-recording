"""Find page code that draws click marks or lists keys and clicks: a listener on the whole document whose handler writes them. No packages needed."""
import os
import re
from pathlib import Path

TYPES = {".html", ".htm", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".tsx", ".css", ".vue", ".svelte", ".astro", ".razor", ".cshtml", ".php", ".py"}
SKIP = {"node_modules", ".git", "site-packages", ".venv", "venv", "__pycache__", "dist", "build", "vendor", "vendors", "third_party", "third-party", "lib", "libs",
        "_framework", "_content", "wwwroot/lib"}
LARGEST = 6_000_000  # bytes; bundles are smaller

LISTEN = re.compile(r"(?<![\w$.])(?:(?:window|document|globalThis|self)(?:\.(?:body|documentElement))?\??\.)?"
                    r"(?:addEventListener\s*(?:<[^>()]*>)?\s*(\()|on(key(?:down|up|press)|click|(?:pointer|mouse)(?:down|up|move))\s*=(?![=>])\s*)")
KEY = re.compile(r"key(?:down|up|press)")
PRESS = re.compile(r"(?:pointer|mouse)(?:down|up)|touchstart|click")
MOVE = re.compile(r"(?:pointer|mouse)move")
STRING = re.compile(r"//[^\n]*|/\*.*?\*/|'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"", re.S)
RINGISH = re.compile(r"(?<![a-z])(?:ring|ripple|halo|spotlight|click-?(?:mark|dot|ring)|(?:cursor|pointer)-?(?:mark|dot|ring))(?![a-z])", re.I)
WRITES = re.compile(r"\.(?:textContent|innerText|innerHTML|nodeValue)\s*\+?=(?!=)")
ADDS = re.compile(r"(?:\.(?:append|prepend|insertAdjacentText|insertAdjacentHTML)|\bcreateTextNode)\s*(?=\()")
LISTS = re.compile(r"([\w$]+)(?:\.value)?\s*(?:=(?![=>])\s*(?=\[)|\.(?:push|unshift)\s*(?=\())|\bset([A-Z]\w*)\s*(?=\()")
NAMING = re.compile(r"name|label|key|cap|format|pretty|string", re.I)
TEXT_METHOD = r"(?:toUpperCase|toLowerCase|replace|replaceAll|slice|trim|charAt|padEnd|padStart|join|at|map)\b"


def clean(text):
    """The same length without comments, and with no bracket or separator inside a string."""
    return STRING.sub(lambda m: re.sub(r"[^\n]", " ", m[0]) if m[0][0] == "/" else m[0][0] + re.sub(r"[()\[\]{};,]", " ", m[0][1:-1]) + m[0][-1], text)


def closing(text, i):
    """Index of the bracket that closes the one at i, or the end."""
    depth = 0
    for m in re.compile(r"[()\[\]{}]").finditer(text, i):
        depth += 1 if m[0] in "([{" else -1
        if depth == 0:
            return m.start()
    return len(text)


def expression(text, i):
    """The expression that starts at i."""
    depth, start = 0, i
    for m in re.compile(r"[()\[\]{};,\n]").finditer(text, i):
        c = m[0]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth < 0:
                return text[start:m.start()]
        elif depth == 0:
            if c != "\n":
                return text[start:m.start()]
            before, after = text[start:m.start()].rstrip(), text[m.end():].lstrip()
            if before and not re.search(r"(?:[=?:&|+,(\[{]|=>)$", before) and not re.match(r"[.?:&|+]", after):
                return text[start:m.start()]
    return text[start:]


def parts(text):
    """Arguments between the brackets, split at the commas on the top level."""
    got, depth, last = [], 0, 0
    for m in re.compile(r"[()\[\]{},]").finditer(text):
        if m[0] == ",":
            if depth == 0:
                got.append(text[last:m.start()])
                last = m.end()
        else:
            depth += 1 if m[0] in "([{" else -1
    return [p.strip() for p in [*got, text[last:]] if p.strip()]


def function(source):
    """(parameters, body) of the function an expression starts with, or None."""
    m = re.match(r"\s*(?:async\s+)?(?:function\b\s*[\w$]*\s*)?(?:<[^>()]*>\s*)?(\(|[\w$]+\s*=>)", source)
    if not m:
        return None
    if m[1] != "(":
        return [m[1].split("=")[0].strip()], source[m.end():]
    end = closing(source, m.end() - 1)
    rest = source[end + 1:]
    if not (arrow := re.match(r"\s*(?::[^={]*)?(?:=>|(?=\{))", rest)):
        return None
    return parts(source[m.end():end]), rest[arrow.end():]


def named(name, text):
    """The function with this name in the file."""
    if not re.fullmatch(r"[\w$]+", name):
        return None
    n = re.escape(name)
    for m in re.finditer(rf"\bfunction\s+{n}\s*(?=[<(])|(?:\b(?:const|let|var)\s+|[,;{{}}]\s*){n}\s*(?::[^=;]+)?=(?![=>])\s*", text):
        source = clean(text[m.end():m.end() + 6000])
        source = "function " + source[:closing(source, source.find("{", closing(source, source.find("(")))) + 1] if m[0].lstrip().startswith("function") else expression(source, 0)
        if got := function(source):
            return got
    return None


class Handler:
    """What a handler does with the key or the click it gets."""
    def __init__(self, params, body, text, tainted=(), target=()):
        self.body, self.text = body, text
        self.names, self.exprs, self.hit = set(tainted), [], set(target)
        if params:
            first = params[0]
            if first.startswith("{"):
                for prop, _, alias in (p.partition(":") for p in parts(first[1:closing(first, 0)])):
                    if prop.strip() in ("key", "code", "keyCode", "which"):
                        self.names.add((alias or prop).strip())
            elif not tainted and not target and (event := re.match(r"[\w$]+", first)):
                e = re.escape(event[0])
                self.exprs.append(rf"(?<![\w$.])\(?{e}(?:\s+as\s+\w+\))?\??\.(?:key|code|keyCode|which)\b")
                self.hit.add(rf"(?<![\w$.]){e}\??\.(?:target\b|composedPath\(\))")
        self.spread()

    def spread(self):
        """Variables made from the key, or from what was clicked."""
        made = [(m[1], expression(self.body, m.end())) for m in re.finditer(r"(?:\b(?:const|let|var)\s+|[,;{]\s*)([\w$]+)\s*(?::[^=;,]+)?=(?![=>])\s*", self.body)]
        for _ in range(3):
            for name, value in made:
                if self.says_key(value):
                    self.names.add(name)
                elif self.says_click(value):
                    self.hit.add(rf"(?<![\w$.]){re.escape(name)}(?![\w$])")

    def key(self):
        words = [rf"(?<![\w$.]){re.escape(n)}(?![\w$])" for n in self.names]
        return "(?:" + "|".join(words + self.exprs) + ")" if words or self.exprs else None

    def says_key(self, value):
        """The value holds the key itself; a comparison with it, or something found by it, does not count."""
        key = self.key()
        if not key:
            return False
        value = re.sub(rf"{key}(?:\.length)?\s*(?:[!=]==?|[<>]=?)\s*(?:'[^'\n]*'|\"[^\"\n]*\"|[\w$.]+)|[\w$.\])]+\s*[!=]==?\s*{key}", " ", value)
        value = re.sub(rf"\.(?:includes|has|test|get|indexOf)\(\s*{key}\s*\)", " ", value)
        value = re.sub(r"(?<![\w$.])([\w$]+)\([^()]*\)", lambda m: m[0] if NAMING.search(m[1]) else " ", value)
        value = re.sub(r"(?<!\$)\b[\w$]+\s*:(?!:)", " ", value) if "{" in value else value
        return bool(re.search(rf"{key}(?!\s*(?:=>|\())(?!\??\.(?!{TEXT_METHOD}))(?!\]\??\.(?!{TEXT_METHOD})|\]\s*\()", value))

    def says_click(self, value):
        return bool(self.hit and re.search("(?:" + "|".join(self.hit) + ")", value))

    def shown(self, name):
        """The file puts this list on the page."""
        n = re.escape(name)
        return bool(re.search(rf"v-for=[\"'][^\"']*\b(?:in|of)\s+{n}\b|\{{\{{[^}}]*\b{n}\b|\{{#each\s+{n}\b|\{{\s*{n}(?:\.\w+\([^()]*\))*\.map\(|@foreach\s*\([^)]*\bin\s+{n}\b|"
                              rf"\.(?:textContent|innerText|innerHTML)\s*=(?!=)[^;\n]*(?<![\w$.]){n}(?![\w$])|[\w$]\((?:[\w$]+,\s*)?{n}\.value\s*,\s*(?:\(|function|[\w$]+\s*=>)", self.text))

    def helpers(self):
        """Functions of the same file that the handler hands the key or the click to."""
        done = set()
        for m in re.finditer(r"(?<![\w$.])([\w$]+)\s*(?=\()", self.body):
            if m[1] in done or m[1] in ("if", "for", "while", "switch", "return", "setTimeout", "clearTimeout", "requestAnimationFrame", "function", "catch"):
                continue
            args = parts(self.body[m.end() + 1:closing(self.body, m.end())])
            key = [i for i, a in enumerate(args) if self.says_key(a)]
            click = [i for i, a in enumerate(args) if self.says_click(a) or re.match(r"['\"](?:double |right |middle )?(?:click|drag|tap)", a, re.I)]
            if not (key or click):
                continue
            if found := named(m[1], self.text):
                done.add(m[1])
                params = [re.split(r"[\s:=?]", p)[0] for p in found[0]]
                yield Handler([], found[1], self.text, [params[i] for i in key if i < len(params)],
                              [rf"(?<![\w$.]){re.escape(params[i])}(?![\w$])" for i in click if i < len(params)])

    def lists(self, says):
        for m in LISTS.finditer(self.body):
            value = expression(self.body, m.end()) if self.body[m.end():m.end() + 1] != "(" else self.body[m.end():closing(self.body, m.end())]
            name = m[1] or m[2][0].lower() + m[2][1:]
            if (m[1] or "..." in value) and says(value) and self.shown(name):
                return True
        return False

    def writes_keys(self):
        if any(self.says_key(expression(self.body, m.end())) for m in WRITES.finditer(self.body)):
            return True
        if any(self.says_key(self.body[m.end() + 1:closing(self.body, m.end())]) for m in ADDS.finditer(self.body)):
            return True
        key = self.key()
        if key and re.search(r"\.classList\.(?:add|toggle)\(", self.body) and re.search(rf"\.dataset\.\w+\s*===?\s*{key}|{key}\s*===?\s*[\w$]+\.dataset\.|\[data-[\w-]+=[^\]]*\$\{{\s*{key}", self.body):
            return True
        return self.lists(self.says_key)

    def draws_mark(self, moving):
        if not re.search(r"\b(?:client|page)[XY]\b", self.body) or not re.search(r"\b(?:left|top|translate(?:3d)?|transform|inset)\b", self.body):
            return False
        if RINGISH.search(self.body):
            return True
        gone = re.search(r"\.remove\(\)|removeChild\(|animationend", self.body)
        return not moving and "createElement" in self.body and bool(gone)


def marks(text):
    """[(line, what), ...] for the text of one file; one per kind."""
    got = {}
    for m in LISTEN.finditer(text):
        source = clean(text[m.start():m.start() + 8000])
        if m[1]:
            args = parts(source[m.start(1) - m.start() + 1:closing(source, m.start(1) - m.start())])
            if len(args) < 2:
                continue
            event, handler = args[0], args[1]
            if re.fullmatch(r"[\w$]+", event):  # for (const type of ['keydown', 'keyup'])
                event = " ".join(re.findall(rf"\b{re.escape(event)}\s+of\s*\[([^\]]*)\]", text[max(0, m.start() - 200):m.start()]))
        else:
            event, handler = m[2], expression(source, m.end() - m.start())
        kinds = bool(KEY.search(event)), bool(PRESS.search(event)), bool(MOVE.search(event))
        if not any(kinds):
            continue
        found = function(handler) or named(handler, text)
        if not found:
            continue
        first = Handler(*found, text)
        every = [first, *first.helpers()]
        line = text.count("\n", 0, m.start()) + 1
        if kinds[0] and any(h.writes_keys() for h in every):
            got.setdefault("shows the keys that are pressed", line)
        if (kinds[1] or kinds[2]) and any(h.draws_mark(not kinds[1]) for h in every):
            got.setdefault("draws a click mark at the pointer", line)
        if kinds[1] and any(h.lists(h.says_click) for h in every):
            got.setdefault("lists the clicks", line)
    return [(line, what) for what, line in got.items()]


def in_path(path, name):
    """Marks in a page file, or in every page file of a folder made for the recording."""
    if path.is_dir():
        found = []
        for top, dirs, names in os.walk(path):
            dirs[:] = sorted(d for d in dirs if d not in SKIP)
            found += [(Path(top) / n, f"{name}/{(Path(top) / n).relative_to(path).as_posix()}") for n in sorted(names)]
    else:
        found = [(path, name)]
    for p, label in found:
        if p.suffix.lower() in TYPES and not re.search(r"[.-]min\.\w+$", p.name) and p.stat().st_size <= LARGEST:
            for line, what in marks(p.read_text(encoding="utf-8", errors="replace")):
                yield f"{label} line {line}: {what}"
