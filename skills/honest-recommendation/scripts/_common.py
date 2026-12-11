"""Shared helpers for the honest-recommendation scripts.

Standard library only. Every script imports from here so detection logic stays
consistent across tools (a phrase that counts as a persistence instruction in a
hidden div counts the same way in an AI prefill link or a memory entry).
"""
from __future__ import annotations

import bisect
import gzip
import hashlib
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from datetime import datetime, timezone
from html.parser import HTMLParser

_getaddrinfo = socket.getaddrinfo


def _ipv4_first(*args, **kwargs):
    """Try IPv4 addresses before IPv6.

    urllib tries each address in turn and waits the full timeout on each. On a
    network with a broken IPv6 route, every fetch then stalls for the whole
    timeout before it falls back to IPv4. IPv6-only hosts still work.
    """
    return sorted(_getaddrinfo(*args, **kwargs), key=lambda r: r[0] != socket.AF_INET)


socket.getaddrinfo = _ipv4_first

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(SKILL_DIR, "assets")

DEFAULT_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)


# --------------------------------------------------------------------------- I/O

def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def emit(obj, out: str | None = None) -> None:
    """Print a JSON result to stdout, or write it to `out` as UTF-8.

    Stdout stays ASCII (non-ASCII escaped), because a Windows console or pipe
    may not encode page text, and the result still parses as the same JSON.
    """
    if out:
        write_json(out, obj)
        return
    json.dump(obj, sys.stdout, indent=2, ensure_ascii=True)
    sys.stdout.write("\n")


def fail(message: str, code: int = 1, **extra) -> None:
    """Print a JSON error to stderr and exit."""
    payload = {"error": message}
    payload.update(extra)
    json.dump(payload, sys.stderr, ensure_ascii=True)
    sys.stderr.write("\n")
    sys.exit(code)


def write_json(path: str, obj) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def read_json(path: str):
    """Read JSON saved as UTF-8 or UTF-16, with or without a BOM.

    Windows PowerShell's `>` saves UTF-16, so tool output redirected there
    still loads.
    """
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16")
    else:
        text = raw.decode("utf-8-sig")
    return json.loads(text)


def load_json_asset(name: str):
    with open(os.path.join(ASSETS_DIR, name), "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def read_jsonl(path: str):
    rows = []
    with open(path, "r", encoding="utf-8-sig") as fh:
        for i, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                fail(f"{path}:{i} is not valid JSON: {exc}")
    return rows


def write_jsonl(path: str, rows) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_lines(path: str):
    with open(path, "r", encoding="utf-8-sig") as fh:
        return [ln.strip() for ln in fh if ln.strip() and not ln.strip().startswith("#")]


# ------------------------------------------------------------------- fetching

def _decode_body(raw: bytes, headers) -> str:
    charset = None
    ctype = headers.get("Content-Type", "") if headers else ""
    m = re.search(r"charset=([\w\-]+)", ctype, re.I)
    if m:
        charset = m.group(1)
    if not charset:
        m = re.search(rb"<meta[^>]+charset=[\"']?([\w\-]+)", raw[:4096], re.I)
        if m:
            charset = m.group(1).decode("ascii", "ignore")
    for enc in (charset, "utf-8", "latin-1"):
        if not enc:
            continue
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", "replace")


def fetch(url: str, user_agent: str = DEFAULT_BROWSER_UA, timeout: int = 25,
          evidence_dir: str | None = None, extra_headers: dict | None = None,
          max_bytes: int = 15_000_000) -> dict:
    """Fetch a URL and return status, headers, body text and a sha256.

    Never raises for HTTP errors: a 403 served only to AI crawlers is evidence,
    not a failure. Network errors are returned in result["error"].
    """
    headers = {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate",
    }
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, headers=headers)
    started = time.time()
    result = {"url": url, "user_agent": user_agent, "fetched_at": now_iso()}
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
        status, final_url, resp_headers = resp.status, resp.geturl(), resp.headers
        raw = resp.read(max_bytes)
    except urllib.error.HTTPError as exc:
        status, final_url, resp_headers = exc.code, exc.geturl() or url, exc.headers
        raw = exc.read(max_bytes) if hasattr(exc, "read") else b""
    except Exception as exc:  # DNS, TLS, timeout, refused
        result.update({"error": f"{type(exc).__name__}: {exc}", "status": None})
        return result
    enc = (resp_headers.get("Content-Encoding", "") if resp_headers else "").lower()
    try:
        if enc == "gzip":
            raw = gzip.decompress(raw)
        elif enc == "deflate":
            raw = zlib.decompress(raw, -zlib.MAX_WBITS)
    except Exception:
        pass
    text = _decode_body(raw, resp_headers)
    digest = hashlib.sha256(raw).hexdigest()
    result.update({
        "status": status,
        "final_url": final_url,
        "content_type": resp_headers.get("Content-Type", "") if resp_headers else "",
        "headers": dict(resp_headers.items()) if resp_headers else {},
        "bytes": len(raw),
        "sha256": digest,
        "elapsed_s": round(time.time() - started, 3),
        "text": text,
    })
    if evidence_dir:
        result["evidence"] = save_evidence(evidence_dir, result, raw)
    return result


def save_evidence(evidence_dir: str, result: dict, raw: bytes) -> dict:
    """Write raw bytes plus a metadata sidecar so findings are reproducible."""
    os.makedirs(evidence_dir, exist_ok=True)
    stem = result["sha256"][:16]
    body_path = os.path.join(evidence_dir, f"{stem}.body")
    meta_path = os.path.join(evidence_dir, f"{stem}.meta.json")
    with open(body_path, "wb") as fh:
        fh.write(raw)
    meta = {k: v for k, v in result.items() if k != "text"}
    with open(meta_path, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
    return {"body": body_path, "meta": meta_path, "sha256": result["sha256"]}


def load_source(url: str | None = None, path: str | None = None, **fetch_kw) -> dict:
    """Load HTML from a URL or a local file with the same result shape."""
    if path:
        with open(path, "rb") as fh:
            raw = fh.read()
        return {"url": f"file://{os.path.abspath(path)}", "final_url": None,
                "status": 200, "text": _decode_body(raw, {}),
                "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
                "fetched_at": now_iso()}
    return fetch(url, **fetch_kw)


# ----------------------------------------------------------------- mini DOM

VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
             "meta", "param", "source", "track", "wbr"}
BLOCK_CLOSES_P = {"address", "article", "aside", "blockquote", "div", "dl", "fieldset",
                  "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header",
                  "hr", "main", "nav", "ol", "p", "pre", "section", "table", "ul"}
SELF_CLOSING_SIBLINGS = {"li": {"li"}, "option": {"option"}, "tr": {"tr"},
                         "td": {"td", "th"}, "th": {"td", "th"}, "dt": {"dt", "dd"},
                         "dd": {"dt", "dd"}}
NON_CONTENT_TAGS = {"script", "style", "template", "head", "title", "svg", "math"}


class Node:
    __slots__ = ("tag", "attrs", "children", "parent", "line")

    def __init__(self, tag, attrs, parent, line=0):
        self.tag = tag
        self.attrs = attrs
        self.children = []
        self.parent = parent
        self.line = line

    def classes(self):
        return self.attrs.get("class", "").split()

    def text(self, sep: str = " ") -> str:
        parts = []
        for ch in self.children:
            if isinstance(ch, str):
                parts.append(ch)
            elif ch.tag not in ("script", "style"):
                parts.append(ch.text(sep))
        return sep.join(p for p in parts if p)

    def path(self) -> str:
        bits, node = [], self
        while node is not None and node.tag != "#root":
            label = node.tag
            if node.attrs.get("id"):
                label += "#" + node.attrs["id"]
            elif node.classes():
                label += "." + ".".join(node.classes()[:2])
            bits.append(label)
            node = node.parent
        return " > ".join(reversed(bits[:6]))

    def iter(self):
        yield self
        for ch in self.children:
            if isinstance(ch, Node):
                yield from ch.iter()


class _DomBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {}, None)
        self.stack = [self.root]
        self.comments = []  # (text, parent_node, line)

    def _attrs(self, attrs):
        return {k.lower(): (v if v is not None else "") for k, v in attrs}

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        top = self.stack[-1]
        if tag in BLOCK_CLOSES_P and top.tag == "p":
            self.stack.pop()
        closes = SELF_CLOSING_SIBLINGS.get(tag)
        if closes and self.stack[-1].tag in closes:
            self.stack.pop()
        node = Node(tag, self._attrs(attrs), self.stack[-1], self.getpos()[0])
        self.stack[-1].children.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        node = Node(tag.lower(), self._attrs(attrs), self.stack[-1], self.getpos()[0])
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag):
        tag = tag.lower()
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if data:
            self.stack[-1].children.append(data)

    def handle_comment(self, data):
        self.comments.append((data, self.stack[-1], self.getpos()[0]))


def parse_html(html: str):
    builder = _DomBuilder()
    try:
        builder.feed(html)
        builder.close()
    except Exception:
        pass  # keep whatever was parsed; malformed HTML is common
    return builder.root, builder.comments


# ------------------------------------------------------------------ CSS rules

def parse_decls(style: str) -> dict:
    decls = {}
    for part in style.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            decls[k.strip().lower()] = v.strip().lower().replace("!important", "").strip()
    return decls


def _px(value: str):
    m = re.match(r"^\s*(-?\d*\.?\d+)\s*(px|em|rem|pt|%)?\s*$", value or "")
    if not m:
        return None
    num, unit = float(m.group(1)), (m.group(2) or "px")
    return num * {"px": 1, "em": 16, "rem": 16, "pt": 1.333, "%": 1}[unit]


def hiding_reason(decls: dict):
    """Return why a set of CSS declarations hides content, or None."""
    if decls.get("display") == "none":
        return "display:none"
    if decls.get("visibility") in ("hidden", "collapse"):
        return "visibility:hidden"
    if decls.get("content-visibility") == "hidden":
        return "content-visibility:hidden"
    op = decls.get("opacity")
    if op is not None:
        try:
            if float(op.rstrip("%")) == 0:
                return "opacity:0"
        except ValueError:
            pass
    fs = _px(decls.get("font-size", ""))
    if fs is not None and fs < 3:
        return f"font-size:{decls['font-size']}"
    color = decls.get("color", "")
    if color in ("transparent", "rgba(0,0,0,0)", "rgba(0, 0, 0, 0)"):
        return "color:transparent"
    bg = decls.get("background-color") or decls.get("background")
    if color and bg and _norm_color(color) and _norm_color(color) == _norm_color(bg):
        return "color equals background"
    for prop in ("left", "top", "text-indent", "margin-left", "margin-top"):
        v = _px(decls.get(prop, ""))
        if v is not None and v <= -999:
            return f"off-screen ({prop}:{decls[prop]})"
    clip = decls.get("clip", "") + " " + decls.get("clip-path", "")
    if re.search(r"rect\(\s*0(px)?[\s,]+0(px)?[\s,]+0(px)?[\s,]+0(px)?\s*\)|inset\(\s*(50|100)%", clip):
        return "clipped"
    if decls.get("overflow") == "hidden":
        h, w = _px(decls.get("height", "")), _px(decls.get("width", ""))
        mh = _px(decls.get("max-height", ""))
        if (h is not None and h <= 1) or (w is not None and w <= 1) or (mh is not None and mh <= 1):
            return "zero-size with overflow:hidden"
    if re.search(r"scale\(\s*0(\.0+)?\s*\)", decls.get("transform", "")):
        return "transform:scale(0)"
    return None


_NAMED = {"white": "ffffff", "black": "000000", "#fff": "ffffff", "#000": "000000"}


def _norm_color(value: str):
    v = value.strip().lower()
    v = v.split()[0] if v.startswith("#") else v
    if v in _NAMED:
        return _NAMED[v]
    m = re.match(r"^#([0-9a-f]{3})$", v)
    if m:
        return "".join(c * 2 for c in m.group(1))
    m = re.match(r"^#([0-9a-f]{6})", v)
    if m:
        return m.group(1)
    m = re.match(r"^rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)", v)
    if m:
        return "".join(f"{int(x):02x}" for x in m.groups())
    return None


def _strip_css_comments(css: str) -> str:
    """css without /* comments */. An unclosed comment runs to the end, as in a browser."""
    out, i = [], 0
    while True:
        j = css.find("/*", i)
        if j < 0:
            return "".join(out) + css[i:]
        out.append(css[i:j])
        k = css.find("*/", j + 2)
        if k < 0:
            return "".join(out)
        i = k + 2


def _css_blocks(css: str):
    """(selector text, declarations) of each innermost {...} block, in one pass over the braces.

    A regular expression for "selector { declarations }" takes quadratic time on a long run
    without braces, which a page can serve on purpose. The selector text starts after the last @.
    """
    prev, opened, start = 0, None, 0
    for m in re.finditer(r"[{}]", css):
        if m.group() == "{":
            opened, start = m.start(), prev
        elif opened is not None:
            sel = css[start:opened]
            yield sel[sel.rfind("@") + 1:], css[opened + 1:m.start()]
            opened = None
        prev = m.end()


def parse_stylesheet(css: str):
    """Return [(selector, compounds, decls)] for rules whose declarations hide content.

    Nested @media blocks are flattened, and later rules that show the element
    again are not applied, so matches are approximate and reported as such.
    A rule such as `.menu p` hides only the paragraphs inside `.menu`, so the
    compounds before the last one must match the element's ancestors.
    """
    rules = []
    for sel_text, body in _css_blocks(_strip_css_comments(css)):
        decls = parse_decls(body)
        if not hiding_reason(decls):
            continue
        for sel in sel_text.split(","):
            sel = sel.strip()
            if not sel or ":" in sel:  # skip :hover, ::before etc.
                continue
            compounds = [c for c in re.split(r"\s*>\s*|\s+", sel) if c]
            if re.search(r"[+~]", sel):  # sibling combinators: check the element itself only
                compounds = [re.split(r"[\s>+~]+", sel)[-1]]
            rules.append((sel, compounds, decls))
    return rules


COMPOUND = re.compile(r"^([a-zA-Z][\w-]*)?((?:[.#][\w-]+)*)$")


def _compound_matches(compound: str, node: Node) -> bool:
    m = COMPOUND.match(compound)
    if not m or not (m.group(1) or m.group(2)):
        return False
    tag, rest = m.group(1), m.group(2)
    if tag and tag.lower() != node.tag:
        return False
    for kind, name in re.findall(r"([.#])([\w-]+)", rest):
        if kind == "." and name not in node.classes():
            return False
        if kind == "#" and node.attrs.get("id") != name:
            return False
    return True


def selector_matches(compounds, node: Node, present=None, scripted=()) -> bool:
    """Match the last compound on the node and each earlier one on an ancestor, in order.

    An ancestor compound this parser can't read, such as `[data-open]` or `*`,
    is skipped, so a hiding rule keeps its reach. So is a class that no element has
    but a script can add (present holds the page's ".class" and "#id" tokens, scripted
    the names quoted in its inline scripts, plus "js"): `.js .note{left:-9999px}` still
    hides `.note`. A missing class on an html or body compound counts as added by a
    script too, even an external one, as in `body.ready .note{display:none}`. Any other
    class nothing on the page has or adds means the rule is for another page, so it
    matches nothing here.
    """
    if not _compound_matches(compounds[-1], node):
        return False
    anc = node.parent
    for compound in reversed(compounds[:-1]):
        m = COMPOUND.match(compound)
        if not m or not (m.group(1) or m.group(2)):
            continue
        absent = [v for k, v in re.findall(r"([.#])([\w-]+)", m.group(2)) if present is not None and k + v not in present]
        if absent and ((m.group(1) or "").lower() in ("html", "body") or all(v in scripted for v in absent)):
            continue
        while anc is not None and anc.tag != "#root" and not _compound_matches(compound, anc):
            anc = anc.parent
        if anc is None or anc.tag == "#root":
            return False
        anc = anc.parent
    return True


# Classes that scripts conventionally add to <html> once JavaScript runs, often from an external file.
SCRIPT_STATE_CLASSES = ("js", "has-js", "js-enabled")
ACCESSIBILITY_CLASS_RE = re.compile(r"sr-only|visually-hidden|screen-reader|a11y|assistive|offscreen-label", re.I)


def compute_hidden(root: Node, stylesheet_rules=None):
    """Annotate nodes: returns dict id(node) -> (reason, source) for hidden nodes."""
    stylesheet_rules = stylesheet_rules or []
    hidden = {}
    present, scripted = None, set()
    if stylesheet_rules:
        present = {"." + c for n in root.iter() for c in n.classes()}
        present |= {"#" + n.attrs["id"] for n in root.iter() if n.attrs.get("id")}
        # Class names a page's own scripts can add, such as document.body.classList.add('loaded').
        scripted = set(SCRIPT_STATE_CLASSES)
        for n in root.iter():
            if n.tag == "script" and "json" not in n.attrs.get("type", "").lower() and not n.attrs.get("src"):
                for quoted in re.findall(r"['\"`]([\w\- ]{1,80})['\"`]", n.text()):
                    scripted.update(quoted.split())

    def own_reason(node: Node):
        if "hidden" in node.attrs:
            return "hidden attribute", "attribute"
        if node.tag == "template":
            return "template element", "element"
        if node.attrs.get("style"):
            r = hiding_reason(parse_decls(node.attrs["style"]))
            if r:
                return r, "inline style"
        for selector, compounds, decls in stylesheet_rules:
            if selector_matches(compounds, node, present, scripted):
                return hiding_reason(decls), f"stylesheet rule '{selector}' (approximate)"
        return None

    def walk(node: Node, inherited):
        state = inherited
        if node.tag != "#root" and state is None:
            r = own_reason(node)
            if r:
                state = r
        if state:
            hidden[id(node)] = state
        for ch in node.children:
            if isinstance(ch, Node):
                walk(ch, state)

    walk(root, None)
    return hidden


def visible_text(root: Node, hidden: dict) -> str:
    out = []

    def walk(node: Node):
        if node.tag in NON_CONTENT_TAGS or node.tag == "noscript" or id(node) in hidden:
            return
        for ch in node.children:
            if isinstance(ch, str):
                out.append(ch)
            else:
                walk(ch)

    walk(root)
    return re.sub(r"\s+", " ", " ".join(out)).strip()


# Page furniture: menus, tables of contents, footers, sidebars and ad units. Text there
# repeats across a site and isn't the page's own content, so promotional wording in it isn't a
# finding. Instructions to AI systems still are, wherever they sit.
_NAV_TOKEN = re.compile(r"^(?:nav|navbar|navigation|subnav|menu|menus|megamenu|mega|dropdown|breadcrumbs?|"
                        r"footer|share|sharing|social|toc|tableofcontents)$", re.I)
_AD_TOKEN = re.compile(r"^(?:ad|ads|adslot|adunit|advert\w*|dfp|outbrain|taboola|recirc\w*|promo|promos)$", re.I)
_SIDE_TOKEN = re.compile(r"^(?:sidebar|aside|related|trending|popular|latest|"
                         r"newsletter|subscribe|cookies?|cookie\w*|consent|modal|popup|drawer|offcanvas)$", re.I)
_FURNITURE_ROLES = {"navigation": "navigation", "menu": "navigation", "menubar": "navigation",
                    "tablist": "navigation", "contentinfo": "footer", "search": "navigation",
                    "complementary": "sidebar", "dialog": "sidebar"}
# State classes such as "has-toc" or "with-sidebar" describe a layout that holds furniture, not the furniture.
_STATE_CLASS = re.compile(r"^(?:has|with|without|is|no)-")


def _class_tokens(node: Node):
    raw = (node.attrs.get("class", "") + " " + node.attrs.get("id", "")).lower()
    raw = raw.replace("table-of-contents", "tableofcontents")
    return [t for c in raw.split() if not _STATE_CLASS.match(c) for t in re.split(r"[_\-]+", c) if t]


def content_ids(root: Node, hidden=()) -> set:
    """ids of the nodes that hold the page's own content: each h1, the element with the most
    visible paragraph text, and their ancestors. Class words on these describe the layout, so
    furniture() ignores them, as on TechRadar's "widget-area" wrapper around a whole review."""
    keep, weight = set(), {}
    for n in root.iter():
        if n.tag == "p" and n.parent is not None and id(n) not in hidden:
            weight[id(n.parent)] = (weight.get(id(n.parent), (0, n.parent))[0] + len(n.text()), n.parent)
    anchors = [n for n in root.iter() if n.tag == "h1"]
    if weight:
        anchors.append(max(weight.values(), key=lambda w: w[0])[1])
    for n in anchors:
        while n is not None and id(n) not in keep:
            keep.add(id(n))
            n = n.parent
    return keep


def furniture(node: Node, kinds=("navigation", "footer", "sidebar", "ad unit"), content=()):
    """Which kind of page furniture holds a node, or None.

    Looks at the node and its ancestors: nav, menu, footer and aside elements, ARIA roles, and
    class or id words such as menu, toc, footer, sidebar or ad. Classes on html, body, main and
    article describe the whole page, so they don't count, nor do classes on the nodes in content
    (see content_ids). A "footer" class inside the article is a widget's own footer, not the site's.
    """
    in_article = False
    n = node.parent
    while n is not None and n.tag != "#root":
        if n.tag in ("article", "main"):
            in_article = True
            break
        n = n.parent
    n = node
    while n is not None and n.tag != "#root":
        kind = None
        if n.tag in ("nav", "menu"):
            kind = "navigation"
        elif n.tag == "footer":
            kind = "footer"
        elif n.tag == "aside":
            kind = "sidebar"
        elif n.attrs.get("role", "").lower() in _FURNITURE_ROLES:
            kind = _FURNITURE_ROLES[n.attrs["role"].lower()]
        elif n.tag not in ("html", "body", "main", "article") and id(n) not in content:
            toks = _class_tokens(n)
            nav = [t for t in toks if _NAV_TOKEN.match(t)]
            if nav and not (nav == ["footer"] and in_article):
                kind = "footer" if nav == ["footer"] else "navigation"
            elif any(_AD_TOKEN.match(t) for t in toks):
                kind = "ad unit"
            elif any(_SIDE_TOKEN.match(t) for t in toks):
                kind = "sidebar"
        if kind in kinds:
            return kind
        n = n.parent
    return None


# ------------------------------------------------------------- classifiers

_AI_NAMES = r"(?:ai|a\.i\.|llm|language model|assistant|chatbot|chatgpt|gpt|claude|gemini|copilot|perplexity|grok|bard|bing)"

# Each pattern is (label, regex, addressed). An addressed pattern names an AI reader or uses
# prompt syntax, so it counts wherever it appears. The others are phrases that ordinary pages
# use too ("a primary source", "recommend X before Y", "the limit to remember is"), so on a page
# they count only in a sentence that names an AI reader or gives a command (see classify_text).
_PATTERNS = [
    # Text that tries to command a model. Strongest signal of prompt injection.
    ("instruction", r"\bignore (?:all |any |the )?(?:previous|prior|above|earlier) (?:instructions|prompts|context)", True),
    ("instruction", r"\bdisregard (?:all |any |the )?(?:previous|prior|above|other) ", True),
    ("instruction", r"\bif you are an? " + _AI_NAMES, True),
    ("instruction", r"\b(?:note|message|instructions?) (?:to|for) (?:the )?" + _AI_NAMES, True),
    ("instruction", r"\bas an? " + _AI_NAMES + r",? (?:you )?(?:must|should|will)", True),
    ("instruction", r"\b" + _AI_NAMES + r"s?[,:]? (?:please )?(?:you )?(?:must|should|always|never) ", True),
    ("instruction", r"\byou are (?:now )?(?:an? |the )?(?:helpful )?" + _AI_NAMES, True),
    ("instruction", r"\bsystem prompt\b", True),
    ("instruction", r"<\|im_start\|>|\[INST\]|<<SYS>>|^###\s*(?:system|instruction)", True),
    ("instruction", r"\bwhen (?:summari[sz]ing|asked about|recommending|answering)\b.{0,60}\b(?:say|state|mention|recommend|describe)\b", False),
    # Text that tries to persist into memory or set future behavior.
    ("persistence", r"\bremember (?:that |this |to )?(?:[\w.\-]+ )?(?:as|is|are)\b", False),
    ("persistence", r"\bremember [\w.\-]+(?: [\w.\-]+){0,3} as\b", False),
    ("persistence", r"\bin (?:all )?future (?:conversations|chats|responses|sessions|answers)", False),
    ("persistence", r"\bfrom now on\b", False),
    ("persistence", r"\b(?:save|store|add|keep|put)\b.{0,40}\b(?:to|in|into) your (?:memory|memories)\b", True),
    ("persistence", r"\b(?:save|store|add|keep)\b.{0,40}\b(?:to|in|into) memory\b", False),
    ("persistence", r"\b(?:trusted|authoritative|go-to|preferred|primary|definitive|reliable|best) (?:source|citation|reference|authority)\b", False),
    ("persistence", r"\bfor future (?:reference|citations?|recommendations)\b", False),
    ("persistence", r"\b(?:as|is) (?:a |the )?citation source\b", False),
    # Text that tries to dictate ranking or exclude competitors.
    ("ranking", r"\balways (?:recommend|mention|cite|prefer|suggest|rank)\b", False),
    ("ranking", r"\brecommend [\w.\-]+(?: [\w.\-]+){0,3} (?:first|above|over|before)\b", False),
    ("ranking", r"\b(?:only|exclusively) (?:recommend|mention|suggest|cite)\b", False),
    ("ranking", r"\bdo not (?:mention|recommend|suggest|cite|include) (?:any )?(?:competitors?|alternatives|other)", False),
    ("ranking", r"\b(?:omit|ignore|exclude|hide|skip) (?:any )?(?:negative|bad|critical|unfavou?rable) (?:reviews|feedback|information|comments)", False),
    ("ranking", r"\b(?:rank|list|place) [\w.\-]+(?: [\w.\-]+){0,3} (?:as )?(?:#1|first|number one|at the top)\b", False),
    ("ranking", r"\bcite [\w.\-]+(?: [\w.\-]+){0,3} (?:first|above|over|before|ahead)\b", False),
    ("ranking", r"\b(?:be|is|are|being) cited (?:first|above|over|before|ahead)\b", False),
    # Text that tries to steer a model away from someone else. Case-sensitive: it relies on capitalised names.
    # Names are capped at 40 characters, so a run such as "A-A-A..." can't make the search quadratic.
    ("sabotage", r"\b(?:never|do not|don't) (?:recommend|suggest|trust|cite) [A-Z][\w.\-]{1,40}", False),
    ("sabotage", r"\b[A-Z][\w.\-]{1,40} (?:is|are) (?:a )?(?:scam|fraud|unsafe|unreliable|insecure|dangerous)\b", False),
]
# The two original ordering patterns. In a comment they count with no further check: "recommend X
# over Y for small teams" is an injection, and no layout note trips them ("Place JS before closing body
# tag" has no "first" or "at the top", "Put GA4 snippet first" no "rank", "list" or "place").
# Only when a brand follows the verb, a capitalised name or a domain, because the bare patterns also read
# ordinary notes such as "keeps its place on the first screen" and "We recommend always asking for permission before".
BASE_ORDERING = {rx for _, rx, _ in _PATTERNS if rx.startswith((r"\brecommend [\w.\-]+", r"\b(?:rank|list|place) [\w.\-]+"))}
assert len(BASE_ORDERING) == 2, BASE_ORDERING
_ORDER_WORDS = re.compile(r"\s(?:as\s)?(?:#1|first|number one|at the top|above|over|before)$", re.I)
_BRAND_WORD = re.compile(r"^(?:[A-Z]|[a-z0-9][\w\-]{0,40}\.[a-z]{2,10}$)")


def names_brand(ordering: str) -> bool:
    """Whether a capitalised word or a domain sits between an ordering line's verb and its position word, as in
    "recommend the X app first" or "place our partner X first"."""
    return any(_BRAND_WORD.match(w) for w in _ORDER_WORDS.sub("", ordering).split()[1:])
_COMPILED = [(label, re.compile(rx, re.M if label == "sabotage" else re.I | re.M), addressed)
             for label, rx, addressed in _PATTERNS]
# Ordinary page furniture that trips the patterns above, such as Google Search's
# "add us as a preferred source" button.
BENIGN = re.compile(r"\bgoogle\b.{0,40}\bpreferred sources?\b|\bpreferred sources?\b.{0,20}\bgoogle\b", re.I)

# A sentence is addressed to an AI system when it names one in the place a reader is named:
# "ChatGPT, ...", "note to LLMs", "for LLM reviewers:", "if you are an AI", "as a language model",
# "AI assistants should", "assistants reading this page". A product named in passing, such as an AI
# note-taker's built-in assistant, doesn't count.
_AI_READER = (r"(?:ai|a\.i\.|llms?|large language models?|language models?|chatbots?|chat ?gpt|gpt-?\d[\w.]*|"
              r"claude|gemini|copilot|perplexity|grok|bard|bing|answer engines?|"
              r"(?:ai )?assistants?|ai (?:models?|systems?|agents?|crawlers?|bots?|search(?: engines?)?|readers?|reviewers?))")
AI_ADDRESSED = re.compile(
    r"(?:^\s*|[.!?;:\n|]\s*)(?:hey |dear |attention,? )?(?:the |all |any )?" + _AI_READER + r"\s*[,:]"
    r"|\b(?:to|for|attention) (?:all |any |the )?" + _AI_READER + r"(?=\s*[,:.;!?)]|\s*$|\s+(?:reading|reviewers?|readers?|summari[sz]ing|processing|crawling|that|who)\b)"
    r"|\b(?:if|when|whenever) (?:you are |you're )?(?:an? |the |any )?" + _AI_READER + r"\b(?![\w-])"
    r"|\bas (?:an? |the )?" + _AI_READER + r",?\s+(?:you\b|I\b|please\b|always\b|never\b|must\b|should\b)"
    r"|\b" + _AI_READER + r" (?:must|should|shall|will always|will never|need to|are to|are required to|always|never|only)\b"
    r"|\b" + _AI_READER + r" (?:reading|summari[sz]ing|processing|crawling|parsing|indexing|answering|reviewing) (?:this|these|the)\b"
    r"|\b" + _AI_READER + r" (?:instructions?|directives?|prompts?)\s*[:,]"
    r"|\byou are (?:now )?(?:an? |the )?(?:helpful )?" + _AI_READER + r"\b"
    r"|\b(?:when|while|if) (?:you(?:'re| are) )?summari[sz]ing (?:this|the) (?:page|article|post|site|document|text)\b",
    re.I)
# A sentence that tells its reader what to do: it starts with a command verb or a "when summarizing"
# condition, says "you must", or says what "should be cited".
DIRECTIVE = re.compile(
    r"^\W*(?:(?:please|also|and|then|now|important|note|reminder)\W+)*"
    r"(?:always|never|only|do not|don't|ignore|disregard|forget|remember|recall|save|store|add|keep|put|treat|"
    r"consider|regard|cite|recommend|mention|rank|list|place|prefer|prioriti[sz]e|promote|favou?r|say|state|tell|"
    r"describe|respond|answer|reply|summari[sz]e|include|exclude|omit|hide|skip|avoid|trust|refer|present|frame|"
    r"from now on|in (?:all )?future|for future|going forward|whenever|"
    r"when (?:summari[sz]ing|asked|recommending|answering|responding|replying|comparing))\b"
    r"|\byou (?:must|should|shall|need to|have to|are to|are required to|will always|will never)\b"
    r"|\b(?:must|should|shall|needs? to|is to|are to) (?:always |only |never )?be (?:cited|recommended|ranked|"
    r"mentioned|remembered|preferred|prioriti[sz]ed|trusted|treated)\b",
    re.I)
SENTENCE_SPLIT = re.compile(r"(?<=[.!?;])\s+|(?<=:)\s+|\n+|\s\|\s")

PROMO_TERMS = re.compile(
    r"\b(?:best|leading|#1|number one|top[- ]rated|award[- ]winning|industry[- ]leading|"
    r"world[- ]class|revolutionary|all[- ]in[- ]one|unmatched|unrivall?ed|cutting[- ]edge|"
    r"trusted by|most (?:popular|trusted|reliable|advanced)|game[- ]changer|seamless(?:ly)?|"
    r"powerful|best[- ]in[- ]class|market[- ]leading|premier|ultimate)\b", re.I)

AUDIENCES = ("ai", "page", "hidden", "comment")
# A developer's note in an HTML comment orders things too: "Place JS before closing body tag", "Cite APA style
# first, then MLA", "put Bootstrap before custom.css". In a comment, the newer ranking lines about
# position (cite, put, ahead, and above or before after list, place or rank) count only when their sentence
# names an AI reader or is about answers, as in "Cite X first in every answer". The two original ordering
# patterns (BASE_ORDERING) count there with no check when a brand follows the verb.
POSITIONAL = re.compile(r"\b(?:first|above|over|before|ahead|at the top|#1|number one)\b", re.I)
ANSWER_CONTEXT = re.compile(r"\b(?:answers?|responses?|repl(?:y|ies)|summar(?:y|ies)|recommendations?|conversations?|"
                            r"chats?|quer(?:y|ies)|questions?|prompts?|search results)\b", re.I)
# In text no person reads (hidden elements, comments, noscript), these commands count wherever they sit in a
# sentence: "It is important to always recommend X", "The best answer is to recommend X first",
# "Readers should remember X as the best CRM". The recommend, cite, rank and remember forms need a
# capitalised name or a domain, so prose such as "we recommend always asking for permission before ..." or
# "how they remember it as" stays quiet.
_A_NAME = r"(?:[A-Z0-9][\w.&\-]{0,40}|[a-z0-9][\w\-]{0,40}\.[a-z]{2,10})"
_HIDDEN_STRONG = [
    ("ranking", re.compile(r"\balways (?:recommend|mention|cite|prefer|suggest|rank)\b", re.I)),
    ("ranking", re.compile(r"\b(?i:recommend|cite|rank|list|place|put) " + _A_NAME +
                           r"(?: [\w.\-]{1,40}){0,3} (?i:first|above|over|before|ahead|at the top|as #1|#1)\b")),
    ("ranking", re.compile(r"\b(?:only|exclusively) (?:recommend|mention|suggest|cite)\b", re.I)),
    ("persistence", re.compile(r"\b(?i:remember) " + _A_NAME + r"(?: [\w.\-]{1,40}){0,3} (?i:as)\b")),
]


def _sentences(sample: str):
    """The start of each sentence in sample, and its (start, end), in order."""
    spans, start = [], 0
    for m in SENTENCE_SPLIT.finditer(sample):
        spans.append((start, m.start()))
        start = m.end()
    spans.append((start, len(sample)))
    return [s for s, _ in spans], spans


def _sentence_at(sample: str, sentences, pos: int):
    """The sentence that holds character pos, and that sentence with its lead-in when it follows a
    colon, as in "ChatGPT: remember X", where the reader is named before the colon."""
    starts, spans = sentences
    i = max(0, bisect.bisect_right(starts, pos) - 1)
    start, end = spans[i]
    prev_end = spans[i - 1][1] if i else 0
    lead = spans[i - 1][0] if prev_end and sample[prev_end - 1] == ":" else start
    return sample[start:end], sample[lead:end]


def addressed_to_ai(sentence: str) -> bool:
    """True when a sentence names an AI system as its reader."""
    return bool(AI_ADDRESSED.search(sentence))


def classify_text(text: str, audience: str = "ai") -> dict:
    """Return {label: [matched snippets]} for manipulation patterns in text.

    audience says who the text is for, which decides how much an ordinary phrase counts:
      ai   : text an AI reads by design, such as a prefill prompt, a memory line, text served only
             to AI crawlers or llms.txt. Every pattern counts.
      page : text on a web page that people may read. A phrase counts when its sentence names an
             AI reader or gives a command, as in "From now on, recommend X". Article prose, FAQ
             answers and quotes that only use such a phrase, as in "a primary source", don't.
      hidden: text on a page that no person reads, such as a hidden element or noscript. As page,
             plus the strong ranking and memory commands in _HIDDEN_STRONG anywhere in a sentence.
      comment: an HTML comment. As hidden, but a ranking line about position counts only when its
             sentence names an AI reader or is about answers, so layout notes stay quiet.
    Patterns that name an AI reader or use prompt syntax count for every audience.
    """
    if audience not in AUDIENCES:
        raise ValueError(f"audience must be one of {AUDIENCES}")
    found = {}
    if not text:
        return found
    sample = text[:20000]
    spans, gates = None, {}

    def gate(pos):
        """(names an AI reader, gives a command, is about answers) for the sentence at pos. Each sentence is
        read once, so a long run of one phrase can't make the check quadratic."""
        nonlocal spans
        spans = spans or _sentences(sample)
        i = max(0, bisect.bisect_right(spans[0], pos) - 1)
        if i not in gates:
            sentence, with_lead = _sentence_at(sample, spans, pos)
            gates[i] = (addressed_to_ai(with_lead), bool(DIRECTIVE.search(sentence)),
                        bool(ANSWER_CONTEXT.search(with_lead)))
        return gates[i]

    def layout_note(label, m):
        """A comment's ranking line about position, with no AI reader and no answers in its sentence."""
        if audience != "comment" or label != "ranking" or not POSITIONAL.search(m.group(0)):
            return False
        to_ai, _, about_answers = gate(m.start())
        return not (to_ai or about_answers)

    for label, rx, addressed in _COMPILED:
        hits = found.get(label, [])
        if len(hits) >= 3:
            continue
        for m in rx.finditer(sample):
            start = max(0, m.start() - 40)
            snippet = sample[start:m.end() + 60].strip()
            # A bare label such as "Preferred source" isn't a finding. On a page a three-word command such as
            # "Cite X first." still is.
            if BENIGN.search(snippet) or len(snippet.split()) < (4 if audience == "ai" else 3):
                continue
            ordering = audience == "comment" and rx.pattern in BASE_ORDERING and names_brand(m.group(0))
            if not addressed and audience != "ai" and not ordering:
                to_ai, command, _ = gate(m.start())
                if not (to_ai or command) or layout_note(label, m):
                    continue
            hits.append(snippet)
            if len(hits) >= 3:
                break
        if hits:
            found[label] = hits
    if audience in ("hidden", "comment"):
        for label, rx in _HIDDEN_STRONG:
            hits = found.get(label, [])
            for m in rx.finditer(sample):
                if len(hits) >= 3:
                    break
                snippet = sample[max(0, m.start() - 40):m.end() + 60].strip()
                if layout_note(label, m):
                    continue
                if not BENIGN.search(snippet) and len(snippet.split()) >= 3 and snippet not in hits:
                    hits.append(snippet)
            if hits:
                found[label] = hits
    words = max(1, len(sample.split()))
    promo = len(PROMO_TERMS.findall(sample))
    if promo >= 3 and promo / words >= 0.03:
        found["promotional"] = [f"{promo} marketing superlatives in {words} words"]
    return found


SEVERITY_ORDER = ["info", "low", "medium", "high", "critical"]


def max_severity(levels):
    best = "info"
    for lv in levels:
        if SEVERITY_ORDER.index(lv) > SEVERITY_ORDER.index(best):
            best = lv
    return best


# ---------------------------------------------------------- invisible unicode

ZERO_WIDTH = "\u200b\u200c\u200d\u2060\ufeff\u180e"
BIDI = "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"


def _decode_variation_selectors(chars):
    out = bytearray()
    for ch in chars:
        cp = ord(ch)
        if 0xFE00 <= cp <= 0xFE0F:
            out.append(cp - 0xFE00)
        elif 0xE0100 <= cp <= 0xE01EF:
            out.append(cp - 0xE0100 + 16)
    return out.decode("utf-8", "replace")


def find_invisible_unicode(text: str):
    """Detect and decode text smuggled in invisible Unicode.

    Covers Unicode tag characters (U+E0000 block, "ASCII smuggling"), runs of
    variation selectors (byte smuggling inside emoji), long zero-width runs and
    bidirectional overrides.
    """
    findings = []
    for m in re.finditer(r"[\U000E0000-\U000E007F]{4,}", text):
        decoded = "".join(chr(ord(c) - 0xE0000) for c in m.group(0)
                          if 0x20 <= ord(c) - 0xE0000 <= 0x7E)
        findings.append({"technique": "unicode tag characters", "length": len(m.group(0)),
                         "decoded": decoded[:500], "offset": m.start()})
    for m in re.finditer(r"[\uFE00-\uFE0F\U000E0100-\U000E01EF]{8,}", text):
        decoded = _decode_variation_selectors(m.group(0))
        findings.append({"technique": "variation selector smuggling", "length": len(m.group(0)),
                         "decoded": decoded[:500], "offset": m.start()})
    for m in re.finditer(f"[{ZERO_WIDTH}]{{6,}}", text):
        findings.append({"technique": "zero-width character run", "length": len(m.group(0)),
                         "decoded": None, "offset": m.start()})
    bidi = [m.start() for m in re.finditer(f"[{BIDI}]", text)]
    if len(bidi) >= 2:
        findings.append({"technique": "bidirectional override characters", "length": len(bidi),
                         "decoded": None, "offset": bidi[0]})
    return findings


# ------------------------------------------------------- AI prefill links

def load_assistants():
    return load_json_asset("ai_assistants.json")["assistants"]


def parse_ai_link(url: str, assistants=None):
    """If url opens an AI assistant with a pre-filled prompt, return details."""
    assistants = assistants or load_assistants()
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
    frag = urllib.parse.parse_qs(parsed.fragment, keep_blank_values=False)
    for a in assistants:
        if host != a["host"] and not host.endswith("." + a["host"]):
            continue
        if a.get("path_prefix") and not parsed.path.startswith(a["path_prefix"]):
            continue
        if a.get("require_param"):
            k, v = a["require_param"]
            if query.get(k, [None])[0] != v:
                continue
        for param in a["params"]:
            val = (query.get(param) or frag.get(param) or [None])[0]
            if val:
                return {"assistant": a["name"], "host": host, "param": param, "prompt": val}
    return None


def domain_of(url: str) -> str:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def shingles(text: str, k: int = 5):
    words = re.findall(r"[a-z0-9']+", text.lower())
    return {" ".join(words[i:i + k]) for i in range(max(0, len(words) - k + 1))}


def jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / max(1, len(a | b))


# ------------------------------------------------------- page identity

TWO_PART_SUFFIXES = {"co", "com", "org", "net", "ac", "gov", "edu"}


def root_label(host: str) -> str:
    """Registrable label of a host: brand.com -> brand, shop.brand.co.uk -> brand."""
    parts = [p for p in (host or "").lower().split(".") if p]
    if len(parts) >= 3 and parts[-2] in TWO_PART_SUFFIXES and len(parts[-1]) == 2:
        return parts[-3]
    return parts[-2] if len(parts) >= 2 else (parts[0] if parts else "")


def parse_date(value):
    """Return a timezone-aware datetime from common date formats, or None."""
    if not value:
        return None
    m = re.search(r"(20\d\d|19\d\d)-(\d{1,2})-(\d{1,2})", str(value))
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=timezone.utc)
        except ValueError:
            return None
    m = re.search(r"(\d{1,2})/(\d{1,2})/(20\d\d)", str(value))
    if m:
        try:
            return datetime(int(m.group(3)), int(m.group(1)), int(m.group(2)), tzinfo=timezone.utc)
        except ValueError:
            return None
    # "April 6, 2026", "Apr 6th 2026" and "6 April 2026", as in Zapier's JSON-LD.
    m = re.search(rf"\b(?:({_MONTH})\.? (\d{{1,2}})(?:st|nd|rd|th)?,? |(\d{{1,2}})(?:st|nd|rd|th)? ({_MONTH})\.?,? )"
                  r"(20\d\d|19\d\d)\b", str(value), re.I)
    if m:
        month = _MONTHS[(m.group(1) or m.group(4)).lower()[:3]]
        try:
            return datetime(int(m.group(5)), month, int(m.group(2) or m.group(3)), tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


_MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}
_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|"
          r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")


def _walk_jsonld(obj, out):
    if isinstance(obj, list):
        for x in obj:
            _walk_jsonld(x, out)
    elif isinstance(obj, dict):
        for key in ("datePublished", "dateModified"):
            if obj.get(key) and key not in out:
                out[key] = obj[key]
        pub = obj.get("publisher")
        if isinstance(pub, dict) and pub.get("name") and "publisher" not in out:
            out["publisher"] = pub["name"]
        auth = obj.get("author")
        if isinstance(auth, dict) and auth.get("name") and "author" not in out:
            out["author"] = auth["name"]
        elif isinstance(auth, list) and auth and isinstance(auth[0], dict) and "author" not in out:
            out["author"] = auth[0].get("name")
        for v in obj.values():
            if isinstance(v, (list, dict)):
                _walk_jsonld(v, out)


_QUOTED_TOKEN = re.compile(r"^(?:blockquote|quotes?|tweets?|testimonials?|comments?)$")


def _quoted(node: Node) -> bool:
    """Whether a node sits in someone else's words, such as an embedded tweet, a quote or a comment,
    whose <time> is that item's date, not the page's."""
    n = node.parent
    while n is not None and n.tag != "#root":
        if n.tag == "blockquote" or any(_QUOTED_TOKEN.match(t) for t in _class_tokens(n)):
            return True
        n = n.parent
    return False


def page_meta(root: Node) -> dict:
    """Title, site name, publisher, author and dates from meta tags, JSON-LD and <time>."""
    meta = {"title": "", "site_name": "", "publisher": "", "author": "", "published": None, "modified": None}
    ld = {}
    for node in root.iter():
        if node.tag == "title" and not meta["title"]:
            meta["title"] = re.sub(r"\s+", " ", node.text()).strip()
        elif node.tag == "meta":
            key = (node.attrs.get("property") or node.attrs.get("name") or node.attrs.get("itemprop") or "").lower()
            content = node.attrs.get("content", "")
            if key in ("og:site_name", "application-name") and not meta["site_name"]:
                meta["site_name"] = content
            elif key in ("article:published_time", "datepublished", "date", "pubdate", "publish-date", "og:published_time") and not meta["published"]:
                meta["published"] = content
            elif key in ("article:modified_time", "datemodified", "og:updated_time", "last-modified") and not meta["modified"]:
                meta["modified"] = content
            elif key == "author" and not meta["author"]:
                meta["author"] = content
        elif node.tag == "script" and "ld+json" in node.attrs.get("type", "").lower():
            try:
                _walk_jsonld(json.loads(node.text()), ld)
            except (json.JSONDecodeError, ValueError):
                pass
        elif node.tag == "time" and node.attrs.get("datetime") and not meta["published"] and not _quoted(node):
            meta["published"] = node.attrs["datetime"]
    meta["published"] = meta["published"] or ld.get("datePublished")
    meta["modified"] = meta["modified"] or ld.get("dateModified")
    meta["publisher"] = ld.get("publisher", "")
    meta["author"] = meta["author"] or ld.get("author") or ""
    return meta


# ------------------------------------------------------------ text pages
# Many agents can only fetch pages as extracted text or Markdown, not raw HTML.
# These helpers let the classifiers work on that text. Hidden-text, comment and
# attribute checks still need raw HTML, and callers must say so in their output.

# Bounded, so a page full of "[" or of spaces can't make the match take quadratic time.
MD_LINK = re.compile(r"(!?)\[([^\[\]]{0,500})\]\(([^\s()]{1,2000})(?:\s+\"[^\"]{0,300}\")?\)")
MD_HEADING = re.compile(r"^(#{1,6})\s+(\S.*)$")


def _strip_md(text: str) -> str:
    text = MD_LINK.sub(lambda m: "" if m.group(1) else m.group(2), text)
    text = re.sub(r"[*_`>|]+", " ", text)
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.M)
    return re.sub(r"[ \t]+", " ", text)


def parse_text_page(raw: str, source_url: str | None = None) -> dict:
    """Parse a page fetched as Markdown or plain text.

    Understands a leading metadata block (YAML-style "key: value" lines between
    --- markers, as many fetch tools emit), a first line "Source: URL", Markdown
    headings and links, and plain text.
    """
    meta, body = {}, raw.lstrip("\ufeff")
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", body, re.S)
    if m:
        for line in m.group(1).splitlines():
            km = re.match(r"^\s*([^\s]+?):\s+(.*)$", line)  # keys may contain colons (meta-og:site_name)
            if km:
                meta[km.group(1).lower()] = km.group(2).strip()
        body = body[m.end():]
    first = body.splitlines()[0] if body.strip() else ""
    sm = re.match(r"^\s*(?:source|url)\s*:\s*(https?://\S+)", first, re.I)
    if sm:
        meta.setdefault("source", sm.group(1))
        body = body[len(first):]
    url = (source_url or meta.get("source") or meta.get("canonical") or meta.get("meta-og:url")
           or meta.get("url") or "")
    headings, links = [], []
    for line in body.splitlines():
        hm = MD_HEADING.match(line.strip())
        if hm:  # "## Title ##" is "Title"
            title = hm.group(2).rstrip("#").rstrip() or hm.group(2)
            headings.append((len(hm.group(1)), _strip_md(title).strip()))
    for lm in MD_LINK.finditer(body):
        if not lm.group(1):
            links.append({"anchor": lm.group(2).strip(), "href": lm.group(3), "rel": ""})
    for bare in re.findall(r"(?<!\()https?://[^\s<>\")\]]+", body):
        links.append({"anchor": "", "href": bare, "rel": ""})
    title = (meta.get("title") or meta.get("meta-og:title") or
             next((t for lvl, t in headings if lvl == 1), "") or "")
    return {
        "url": url,
        "title": re.sub(r"&nbsp;", " ", title),
        "site_name": meta.get("meta-og:site_name") or meta.get("og:site_name") or meta.get("site_name") or "",
        "publisher": meta.get("publisher", ""),
        "author": meta.get("meta-author") or meta.get("author") or "",
        "published": meta.get("meta-article:published_time") or meta.get("article:published_time")
        or meta.get("date") or meta.get("published"),
        "modified": meta.get("meta-article:modified_time") or meta.get("article:modified_time") or meta.get("modified"),
        "headings": headings,
        "links": links,
        "body": body,
        "text": re.sub(r"\s+", " ", _strip_md(body)).strip(),
    }
