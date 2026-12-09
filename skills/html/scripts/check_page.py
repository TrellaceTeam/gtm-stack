#!/usr/bin/env python3
"""Check an HTML file built from this skill's templates before you hand it over.

Usage:
    python check_page.py <file.html> [<file.html> ...]

Fails the file when:
- something would load from the web or from a file beside the page: a script, style sheet,
  font, image, frame or media file, a CSS url() or @import, or a script that calls the network
- a placeholder is left, such as <Step 1> or YYYY-MM-DD
- the title, language, character set or viewport is missing
- an id repeats, or an in-page link (a citation too) points to an id that doesn't exist
- the brand block's --brand-ink text on --brand, or --brand text on --paper, has a contrast under 4.5 to 1
- a plan table has a date that isn't YYYY-MM-DD, or an End before its Start
- a flow has a different number of stage headers than its --stages setting, or a row short of cells

Notes, such as a source nobody cites or a link to a file beside the page, don't fail it.
Prints what it found and exits with status 1 when any file fails.
Standard library only, Python 3.9 or later.
"""

import re
import sys
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SELF_CLOSING = {"li": {"li"}, "p": {"p"}, "td": {"td", "th"}, "th": {"td", "th"}, "tr": {"tr"}, "dt": {"dt", "dd"}, "dd": {"dt", "dd"}, "option": {"option"}}
LOAD_ATTRS = {"src", "srcset", "poster", "data", "background", "href", "xlink:href"}
LOAD_TAGS = {"img", "iframe", "frame", "video", "audio", "source", "track", "embed", "object", "input", "image", "use", "script", "feimage"}
NO_LOAD_RELS = {"canonical", "alternate", "author", "license", "help", "next", "prev", "bookmark", "noopener", "noreferrer", "external", "nofollow"}
SAFE_URL = re.compile(r"^\s*(data:|#|about:blank)", re.I)
CSS_URL = re.compile(r"url\(\s*([\"']?)(.*?)\1\s*\)", re.I)
NETWORK_JS = re.compile(r"\bfetch\s*\(|XMLHttpRequest|WebSocket|EventSource|sendBeacon|importScripts|\bimport\s*\(|new\s+Worker\s*\(")
PLACEHOLDER = re.compile(r"<[^<>\n]{1,200}>|YYYY-MM-DD|lorem ipsum", re.I)
STAGES = re.compile(r"--stages\s*:\s*(\d+)")
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class Element:
    def __init__(self, tag, attrs, line, parent=None):
        self.tag, self.attrs, self.line, self.parent = tag, attrs, line, parent
        self.children, self.text = [], []

    @property
    def classes(self):
        return set((self.attrs.get("class") or "").split())

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()

    def text_content(self):
        return " ".join("".join(t for e in self.walk() for t in e.text).split())


class Reader(HTMLParser):
    """Builds a small element tree, and keeps text, styles and scripts with their line numbers."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Element("#root", {}, 1)
        self.stack = [self.root]
        self.texts, self.scripts, self.styles = [], [], []
        self.raw = None

    def handle_starttag(self, tag, attrs):
        line = self.getpos()[0]
        top = self.stack[-1]
        if tag in SELF_CLOSING and top.tag in SELF_CLOSING[tag]:
            self.stack.pop()
        if tag == "tr":
            while self.stack[-1].tag in ("td", "th"):
                self.stack.pop()
        el = Element(tag, {k.lower(): (v if v is not None else "") for k, v in attrs}, line, self.stack[-1])
        self.stack[-1].children.append(el)
        if tag not in VOID:
            self.stack.append(el)
        if tag in ("script", "style"):
            self.raw = tag

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID and self.stack[-1].tag == tag:
            self.stack.pop()
            self.raw = None

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.raw = None
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        line = self.getpos()[0]
        if self.raw == "script":
            self.scripts.append((line, data))
        elif self.raw == "style":
            self.styles.append((line, data))
        else:
            self.stack[-1].text.append(data)
            if data.strip():
                self.texts.append((line, data))


def color_var(block, name):
    """Return the hex value of a CSS variable in a :root block, or None when it isn't a plain hex color."""
    m = re.search(rf"(?<![\w-]){re.escape(name)}\s*:\s*([^;]+);", block)
    if not m:
        return None
    value = m.group(1).strip()
    return value if re.fullmatch(r"#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?", value) else None


def contrast(a, b):
    """WCAG contrast ratio between two hex colors."""
    def luminance(hex_color):
        h = hex_color.lstrip("#")
        h = "".join(c * 2 for c in h) if len(h) == 3 else h
        def channel(part):
            v = int(part, 16) / 255
            return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
        r, g, b_ = (channel(h[i:i + 2]) for i in (0, 2, 4))
        return 0.2126 * r + 0.7152 * g + 0.0722 * b_
    light, dark = sorted((luminance(a), luminance(b)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def parse_date(text):
    if not ISO.match(text or ""):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def check(path):
    """Return (problems, notes) for one file."""
    problems, notes = [], []
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        return [f"can't read the file as UTF-8 text: {error}"], notes
    page = Reader()
    page.feed(source)
    page.close()
    elements = list(page.root.walk())[1:]

    # One self-contained file
    for el in elements:
        tag, attrs = el.tag, el.attrs
        if tag == "base":
            problems.append(f"line {el.line}: a <base> tag changes where every link points. Remove it")
        if tag == "meta" and attrs.get("http-equiv", "").lower() == "refresh":
            problems.append(f"line {el.line}: a refresh tag sends the reader elsewhere. Remove it")
        if tag == "link" and attrs.get("href") and not SAFE_URL.match(attrs["href"]):
            rels = set(attrs.get("rel", "").lower().split())
            if not rels or not rels <= NO_LOAD_RELS:
                problems.append(f"line {el.line}: <link rel=\"{attrs.get('rel', '')}\"> loads {attrs['href']}. Put its content inside the page")
        if tag == "script" and "src" in attrs:
            problems.append(f"line {el.line}: <script src> loads {attrs['src'] or 'a file'}. Put the script inside the page")
            continue
        if tag in LOAD_TAGS:
            for name in LOAD_ATTRS & set(attrs):
                if tag == "a" or (name == "href" and tag not in ("image", "use", "feimage")):
                    continue
                # srcset candidates are split on a comma and a space, since a data: URI holds a bare comma.
                for url in [u.strip().split(" ")[0] for u in re.split(r",\s+", attrs[name])] if name == "srcset" else [attrs[name]]:
                    if url and not SAFE_URL.match(url):
                        problems.append(f"line {el.line}: <{tag}> loads {url}. Embed it as a data: URI or inline SVG, or remove it")
        for url in CSS_URL.findall(attrs.get("style", "")):
            if url[1] and not SAFE_URL.match(url[1]):
                problems.append(f"line {el.line}: a style loads {url[1]}. Embed it or remove it")
    for line, css in page.styles:
        for m in re.finditer(r"@import", css):
            problems.append(f"line {line + css[:m.start()].count(chr(10))}: a style sheet uses @import, which loads another file")
        for m in CSS_URL.finditer(css):
            if m.group(2) and not SAFE_URL.match(m.group(2)):
                problems.append(f"line {line + css[:m.start()].count(chr(10))}: a style loads {m.group(2)}. Use the system fonts, or embed the file")
    for line, js in page.scripts:
        found = NETWORK_JS.search(js)
        if found:
            problems.append(f"line {line + js[:found.start()].count(chr(10))}: a script calls the network with {found.group(0).rstrip('( ')}. Remove it")
        if re.search(r"[\"']https?://", js):
            notes.append(f"line {line}: a script holds a web address. Check that it only links, and loads nothing")

    # Basics
    html = next((el for el in elements if el.tag == "html"), None)
    if html is None or not html.attrs.get("lang"):
        problems.append("the <html> tag has no lang, such as lang=\"en\"")
    if not any(el.tag == "meta" and ("charset" in el.attrs or "charset=" in el.attrs.get("content", "").lower()) for el in elements):
        problems.append("there is no <meta charset=\"utf-8\">")
    if not any(el.tag == "meta" and el.attrs.get("name", "").lower() == "viewport" for el in elements):
        problems.append("there is no viewport tag, so phones will show it tiny")
    title = next((el for el in elements if el.tag == "title"), None)
    if title is None or not title.text_content():
        problems.append("the page has no <title>")

    # Brand contrast, read from the first :root block
    root = next((m.group(1) for _, css in page.styles for m in [re.search(r":root\s*\{([^}]*)\}", css)] if m), None)
    if root is not None and re.search(r"(?<![\w-])--brand\s*:", root):
        brand, ink, paper = color_var(root, "--brand"), color_var(root, "--brand-ink"), color_var(root, "--paper")
        if brand is None:
            notes.append("--brand isn't a hex color such as #2c5a87, so its contrast wasn't checked")
        else:
            seen_pairs = set()
            for fg, bg, what in ((ink or "#ffffff", brand, "--brand-ink text on --brand"), (brand, paper or "#ffffff", "--brand text on --paper")):
                pair = frozenset((fg.lower(), bg.lower()))
                ratio = contrast(fg, bg)
                if ratio < 4.5 and pair not in seen_pairs:
                    seen_pairs.add(pair)
                    problems.append(f"{what} ({fg} on {bg}) has a contrast of {ratio:.1f} to 1, under 4.5. Darken --brand until it passes")

    # Placeholders left from a template
    seen = set()
    for line, text in page.texts:
        for m in PLACEHOLDER.finditer(text):
            if (line, m.group(0)) not in seen:
                seen.add((line, m.group(0)))
                problems.append(f"line {line}: placeholder left: {m.group(0)}")
    for el in elements:
        if el.tag in ("script", "style"):
            continue
        for name, value in el.attrs.items():
            for m in PLACEHOLDER.finditer(value or ""):
                problems.append(f"line {el.line}: placeholder left in {name}=\"{value}\"")
                break

    # Ids and in-page links
    ids = {}
    for el in elements:
        if "id" in el.attrs:
            if el.attrs["id"] in ids:
                problems.append(f"line {el.line}: the id \"{el.attrs['id']}\" repeats. It's first used on line {ids[el.attrs['id']]}")
            ids.setdefault(el.attrs["id"], el.line)
    linked = set()
    for el in elements:
        href = el.attrs.get("href")
        if el.tag != "a" or href is None:
            continue
        if href.startswith("#"):
            target = href[1:]
            linked.add(target)
            if not target:
                problems.append(f"line {el.line}: a link points to \"#\", which goes nowhere")
            elif target not in ids:
                problems.append(f"line {el.line}: the link {href} points to an id the page doesn't have")
        elif href and not re.match(r"^(https?:|mailto:|tel:|data:)", href, re.I):
            notes.append(f"line {el.line}: the link {href} points to a file beside the page, which won't travel with it")

    # Research explorer
    for el in elements:
        if "part" in el.classes and el.tag == "section" and not el.attrs.get("id"):
            problems.append(f"line {el.line}: a section has no id, so the contents can't link to it")
        if el.tag == "ol" and "sources" in el.classes:
            for li in (c for c in el.children if c.tag == "li"):
                if li.attrs.get("id") and li.attrs["id"] not in linked:
                    notes.append(f"line {li.line}: source \"{li.attrs['id']}\" isn't cited anywhere on the page")

    # Timeline and Gantt plan table
    for table in (el for el in elements if el.tag == "table" and ("plan" in el.classes or el.attrs.get("id") == "plan")):
        body = next((c for c in table.walk() if c.tag == "tbody"), table)
        rows = [r for r in body.walk() if r.tag == "tr" and not any(c.tag == "th" for c in r.children)]
        if not rows:
            problems.append(f"line {table.line}: the plan table has no rows")
        dates = []
        for n, row in enumerate(rows, 1):
            cells = [c.text_content() for c in row.children if c.tag in ("td", "th")]
            if len(cells) < 4:
                problems.append(f"line {row.line}: plan row {n} needs Task, Group, Start and End cells")
                continue
            start, end_text = parse_date(cells[2]), cells[3]
            end = parse_date(end_text) if end_text else start
            if start is None:
                problems.append(f"line {row.line}: plan row {n} Start \"{cells[2]}\" isn't a date in YYYY-MM-DD form")
            elif end is None:
                problems.append(f"line {row.line}: plan row {n} End \"{end_text}\" isn't a date in YYYY-MM-DD form. Leave it empty for a milestone")
            elif end < start:
                problems.append(f"line {row.line}: plan row {n} ends before it starts")
            else:
                dates += [start, end]
        for name in ("data-from", "data-to"):
            if name in table.attrs:
                value = parse_date(table.attrs[name])
                if value is None:
                    problems.append(f"line {table.line}: {name} \"{table.attrs[name]}\" isn't a date in YYYY-MM-DD form")
                elif dates and ((name == "data-from" and value > min(dates)) or (name == "data-to" and value < max(dates))):
                    problems.append(f"line {table.line}: {name} cuts off part of the plan. Move it, or remove it")

    # Flow grid
    for flow in (el for el in elements if "flow" in el.classes and el.tag == "div"):
        match = STAGES.search(flow.attrs.get("style", ""))
        stages = int(match.group(1)) if match else 4
        kids = [c for c in flow.children]
        heads = [c for c in kids if "stage" in c.classes]
        if len(heads) != stages:
            problems.append(f"line {flow.line}: the flow has {len(heads)} stage headers but --stages is {stages}. Make them match")
        body = [c for c in kids if "stage" not in c.classes and "corner" not in c.classes]
        if "has-rows" in flow.classes:
            for i in range(0, len(body), stages + 1):
                group = body[i:i + stages + 1]
                if "row-label" not in group[0].classes or len(group) < stages + 1 or any("cell" not in c.classes for c in group[1:]):
                    problems.append(f"line {group[0].line}: each flow row needs a row-label, then {stages} cells. Keep an empty cell where a stage has nothing")
                    break
        else:
            if any("cell" not in c.classes for c in body) or len(body) % stages:
                problems.append(f"line {flow.line}: the flow needs {stages} cells per row, and no row labels without has-rows")

    # Trees
    for el in elements:
        if el.classes & {"tree", "mind"} and el.tag == "div" and not any(c.tag == "ul" for c in el.walk()):
            problems.append(f"line {el.line}: the chart has no <ul> list inside it, so it draws nothing")

    size = len(source.encode("utf-8"))
    if size > 5_000_000:
        notes.append(f"the file is {size // 1_000_000} MB, which is slow to open and may be too big to email")
    return problems, notes


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    if not args:
        print(__doc__)
        return 2
    failed = 0
    for name in args:
        path = Path(name)
        problems, notes = check(path)
        size = path.stat().st_size // 1024 if path.exists() else 0
        print(f"{path} ({size} KB): {'fails' if problems else 'passes'}")
        for problem in problems:
            print(f"  problem: {problem}")
        for note in notes:
            print(f"  note: {note}")
        failed += bool(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
