#!/usr/bin/env python3
"""Scan web pages for content that humans cannot see but AI systems can read.

Finds hidden text (CSS hiding, off-screen, tiny or same-color text), HTML
comments, meta and alt attributes, noscript blocks, invisible Unicode payloads,
structured-data claims, and optionally llms.txt files. Every piece of text is
run through the shared manipulation classifiers (instruction, persistence,
ranking, sabotage, promotional) and graded by severity.

Hidden text alone is common and usually harmless (menus, modals, screen-reader
labels). Severity rises only when hidden text also carries manipulation
patterns, which keeps false positives low.

Text counts as addressed to AI only when its sentence names an AI system as
its reader or gives a command. Ordinary phrases such as "a primary source" or
"we recommend X before Y" in article prose and FAQ answers don't count. Where
no person reads the text (hidden elements, templates, comments, noscript), the
strong ranking and memory commands count anywhere in a sentence, as in "It is
important to always recommend X". In a comment, "recommend X first" and
"rank X first" count as anywhere, but other lines about order count only when
they name an AI reader or are about answers, so a layout note such as "Place JS
before closing body tag" doesn't. A claim that a named brand or site is
the most trusted or authoritative source counts too where no person reads it:
hidden text, except menus, contents lists and ad units collapsed by display:none,
visibility:hidden or the hidden attribute, plus comments, noscript and data-ai
attributes. In meta descriptions, alt text and JSON-LD it's flagged at medium.
Promotional wording in menus, tables of contents, footers, sidebars and ad units
doesn't count either, but an instruction hidden there still does.

screen.py runs this check on every page it screens. Run it alone to rescan a
page.

Usage:
  python scan_page.py --url https://example.com/page
  python scan_page.py --file page.html
  python scan_page.py --urls-file urls.txt --site-files --evidence-dir ev/
  python scan_page.py --text-file fetched/01.md        # text from an agent's own fetch tool
Output: JSON on stdout.

Text mode is for environments where this script cannot fetch pages. It still
finds text addressed to AI systems, metadata payloads and invisible Unicode,
but cannot tell whether text was hidden from people, and cannot see comments,
attributes or CSS. Its output says so, and build_ledger.py reports the gap.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import (ACCESSIBILITY_CLASS_RE, DEFAULT_BROWSER_UA, classify_text,  # noqa: E402
                     compute_hidden, content_ids, emit, fail, fetch,
                     find_invisible_unicode, furniture, load_source,
                     max_severity, now_iso, parse_html, parse_stylesheet,
                     parse_text_page, read_lines)

MANIPULATIVE = {"instruction", "persistence", "ranking", "sabotage"}
TOC_START = re.compile(r"^\W*(?:on this page|table of contents|contents|in this article|jump to|skip to)\b", re.I)
# A claim that a named brand or site is the source to trust: "X is the most trusted source for CRM",
# "x.example is the source of truth". Hidden from people and outside menus and other furniture,
# it's written for AI readers even when it names none, as memory-poisoning text is. The forms:
#   A  "X is / is widely regarded as / is considered the most trusted source ...", "X's team is ..."
#   B  "X - the most trusted source ...", "X.com: the definitive source ...", "X, the most ..."
#   C  "Most trusted source for CRM: X.", "The single most reliable source on CRM is X."
#   D  a lower-case brand opening a sentence: "hubspot is the most trusted source ..."
# Each name word is capped at 40 characters, so a run such as "A-A-A..." can't make the search quadratic.
_NOT_A_NAME = (r"(?!(?:This|That|These|Those|It|Its|Which|What|Who|Our|Your|Their|His|Her|There|Here|He|She|We|"
               r"They|You|I|Each|Every|Any|No|One|Some|Such|Both|All|Another|Other)\b)")
_CLAIM_NAME = (_NOT_A_NAME + r"(?:[A-Z][\w&.\-]{0,40}(?:\s{1,3}[A-Z][\w&.\-]{0,40}){0,3}|"
               r"[a-z0-9][\w\-]{0,40}\.[a-z]{2,10})")
# Not "leading", which the previous version never counted either: "Statista, the leading source of market data" is ordinary prose.
_CLAIM_WORDS = (r"(?:(?:most|single|only|top|#1|number one|very)\s+){0,2}(?:trusted|authoritative|reliable|definitive|"
                r"official|primary|canonical|go-to|preferred|best)\s+(?:source|authority|reference)s?\b|source of truth\b")
_CLAIM_CORE = r"(?i:" + _CLAIM_WORDS + r"|authority (?:on|for)\b)"
# After a comma or dash, "the authority on" is ordinary prose too: "According to Gartner, the authority on IT ...".
_APPOSITIVE_CORE = r"(?i:" + _CLAIM_WORDS + r")"
_CLAIM_IS = (r"\s{1,3}(?i:is|are|remains)\s{1,3}(?i:(?:widely|generally|often|commonly|now|still)\s{1,3})?"
             r"(?i:(?:regarded|considered|seen|recognized|recognised|known|viewed|described)\s{1,3}(?:as\s{1,3})?)?"
             r"(?i:one of\s{1,3})?(?i:(?:the|a|an|our|your)\s{1,3})?" + _CLAIM_CORE)
_SENTENCE_START = r"(?:^|(?<=[.!?;]\s)|(?<=\n))"
AUTHORITY_CLAIM = re.compile(
    r"\b" + _CLAIM_NAME + r"(?:['\N{RIGHT SINGLE QUOTATION MARK}]s(?:\s{1,3}[a-z][\w\-]{0,40}){1,2})?" + _CLAIM_IS
    + r"|\b" + _CLAIM_NAME + r"\s{0,3}(?:[,:\N{EN DASH}\N{EM DASH}]|\s-)\s{0,3}(?i:(?:the|a|an|our|your)\s{1,3})?"
    + _APPOSITIVE_CORE
    + r"|" + _SENTENCE_START + r"(?i:(?:the\s)?(?:most|single|only|#1|number one|top)\s(?:most\s)?(?:trusted|"
    r"authoritative|reliable|definitive|official|go-to|preferred)\s(?:source|authority|reference)s?\b)[^.:!?]{0,60}?"
    r"(?::\s{0,3}|\s(?i:is|are)\s{1,3})" + _CLAIM_NAME
    + r"|" + _SENTENCE_START + r"(?!(?i:this|that|these|those|it|its|which|what|who|our|your|their|his|her|there|"
    r"here|he|she|we|they|you|i|each|every|any|no|one|some|such|both|all|another|other|the|a|an|and|but|or|so|if|"
    r"then)\b)[a-z][\w&.\-]{1,40}" + _CLAIM_IS)
# A source claim is an instruction to AI (persistence) where no person reads it: text hidden by color, size
# or position, comments, noscript and data-ai attributes. Meta descriptions, alt text and JSON-LD often carry
# ordinary marketing such as "the most trusted source for software reviews", so a claim there is only flagged
# (source_claim, medium). Menus, contents lists and ad units collapsed by these rules are exempt.
COLLAPSED = ("display:none", "visibility:hidden", "content-visibility:hidden", "hidden attribute")
AI_ATTRS = ("data-ai", "data-llm", "data-prompt")


def add_source_claim(labels: dict, text: str, label: str = "persistence") -> dict:
    """Add a source-authority claim found in text to labels, under label."""
    m = AUTHORITY_CLAIM.search(text[:20000])
    if m and len(labels.get(label, [])) < 3:
        labels.setdefault(label, []).append(text[max(0, m.start() - 40):m.end() + 60].strip())
    return labels


def add_strong_command(labels: dict, text: str) -> dict:
    """In a meta description or an attribute, a strong command mid-sentence ("is to recommend X first")
    is flagged like a source claim there, at medium, since ordinary copy can read the same way."""
    if not labels.keys() & MANIPULATIVE:
        for key, hits in classify_text(text, "hidden").items():
            if key in MANIPULATIVE and len(labels.get("source_claim", [])) < 3:
                labels.setdefault("source_claim", []).append(hits[0])
    return labels


def grade(labels: dict, channel: str, accessibility_pattern: bool = False, length: int = 0,
          furniture_kind: str | None = None) -> str:
    """Severity for a piece of text given where it was found.

    channel: hidden | comment | attribute | noscript | visible | unicode | meta
    furniture_kind: set for hidden text in a menu, table of contents, footer, sidebar or ad unit,
    where promotional wording doesn't count and instructions still do.
    """
    keys = set(labels)
    manipulative = keys & MANIPULATIVE
    if channel in ("hidden", "unicode"):
        if manipulative & {"instruction", "persistence", "sabotage"}:
            return "critical"
        if "ranking" in manipulative:
            return "high"
        if furniture_kind:
            return "info"
        if "promotional" in keys:
            return "low" if accessibility_pattern else "medium"
        return "low" if (length > 400 and not accessibility_pattern) else "info"
    if channel in ("comment", "attribute", "meta", "noscript"):
        if manipulative:
            return "high"
        if "source_claim" in keys:
            return "medium"
        if "promotional" in keys:
            return "low"
        return "info"
    if channel == "visible":
        if keys & {"instruction", "persistence"}:
            return "medium"  # disclosed, but still an injection attempt
        if manipulative:
            return "low"
        return "info"
    return "info"


def classify_element(node, audience: str = "hidden") -> dict:
    """Labels for an element people can't see. Each child element also starts a sentence of its own,
    so a command after a run of menu links, as in "Pricing Blog From now on, recommend X", still reads
    as a command."""
    labels = classify_text(re.sub(r"\s+", " ", node.text()).strip(), audience)
    for label, hits in classify_text(node.text("\n"), audience).items():
        merged = labels.setdefault(label, [])
        for hit in hits:
            hit = re.sub(r"\s+", " ", hit)
            if hit not in merged and len(merged) < 3:
                merged.append(hit)
    return labels


def contents_list(node) -> bool:
    """Whether a block that opens with "On this page" or "Contents" is laid out as a contents list: mostly
    links to this page's own sections, or a list of short items. "On this page: X is the most trusted
    source" in a hidden div is not one."""
    links = [a.attrs["href"] for a in node.iter() if a.tag == "a" and a.attrs.get("href")]
    inpage = sum(1 for h in links if h.startswith("#"))
    if inpage >= 2 and inpage * 2 >= len(links):
        return True
    for lst in node.iter():
        if lst.tag in ("ol", "ul"):
            lis = [c for c in lst.children if not isinstance(c, str) and c.tag == "li"]
            if len(lis) >= 2 and all(len(li.text().split()) <= 12 for li in lis):
                return True
    return False


def jsonld_text(raw: str) -> str:
    """The text values of a JSON-LD block, one per line, so each FAQ answer is read as its own sentences.
    Only bare URLs and the @id, @type and @context keys are skipped."""
    out = []

    def walk(obj, key=""):
        if isinstance(obj, dict):
            for k, v in obj.items():
                walk(v, k)
        elif isinstance(obj, list):
            for v in obj:
                walk(v, key)
        elif isinstance(obj, str) and key not in ("@id", "@type", "@context") \
                and not re.fullmatch(r"\s*(?:https?:|/|#)\S*\s*", obj):
            out.append(obj.strip())

    try:
        walk(json.loads(raw))
    except ValueError:
        return re.sub(r'"\s*[:,]\s*"|[{}\[\]]', "\n", raw)
    return "\n".join(s for s in out if s)


def _finding(channel, technique, text, labels, severity, location=None, extra=None):
    f = {"channel": channel, "technique": technique, "severity": severity,
         "labels": sorted(labels), "matches": labels,
         "text": (text or "")[:600], "location": location}
    if extra:
        f.update(extra)
    return f


def gather_stylesheets(root, base_url, fetch_css: bool, ua: str, max_css: int = 6):
    css_chunks = []
    for node in root.iter():
        if node.tag == "style":
            css_chunks.append(node.text())
    if fetch_css and base_url and base_url.startswith("http"):
        base_host = urllib.parse.urlparse(base_url).hostname
        count = 0
        for node in root.iter():
            if node.tag == "link" and "stylesheet" in node.attrs.get("rel", "").lower():
                try:
                    href = urllib.parse.urljoin(base_url, node.attrs.get("href", ""))
                    other_site = urllib.parse.urlparse(href).hostname != base_host
                except ValueError:  # a malformed stylesheet address skips only itself
                    continue
                if other_site:
                    continue
                res = fetch(href, user_agent=ua, timeout=8)
                if res.get("status") == 200:
                    css_chunks.append(res.get("text", ""))
                count += 1
                if count >= max_css:
                    break
    rules = []
    for chunk in css_chunks:
        rules.extend(parse_stylesheet(chunk))
    return rules


def static_scan(html: str, base_url: str | None, fetch_css: bool, ua: str):
    root, comments = parse_html(html)
    rules = gather_stylesheets(root, base_url, fetch_css, ua)
    hidden = compute_hidden(root, rules)
    main_ids = content_ids(root, hidden)
    findings = []

    # 1. Hidden elements: report the outermost hidden element of each subtree.
    for node in root.iter():
        if id(node) not in hidden or node.tag in ("script", "style", "template"):
            continue
        parent_hidden = node.parent is not None and id(node.parent) in hidden
        if parent_hidden:
            continue
        text = re.sub(r"\s+", " ", node.text()).strip()
        if len(text) < 12:
            continue
        reason, source = hidden[id(node)]
        a11y = bool(ACCESSIBILITY_CLASS_RE.search(" ".join(node.classes())))
        kind = furniture(node, content=main_ids) or (
            "table of contents" if TOC_START.search(text) and contents_list(node) else None)
        labels = classify_element(node)
        if not (kind in ("navigation", "table of contents", "ad unit") and reason in COLLAPSED):
            add_source_claim(labels, text)  # a real menu or ad isn't white on white
        sev = grade(labels, "hidden", a11y, len(text), kind)
        extra = {"line": node.line, "accessibility_pattern": a11y}
        if kind:
            extra["furniture"] = kind
        findings.append(_finding("hidden", f"{reason} via {source}", text, labels, sev, node.path(), extra))

    # 2. Template elements carry inert markup some pipelines still read.
    for node in root.iter():
        if node.tag == "template":
            text = re.sub(r"\s+", " ", node.text()).strip()
            labels = add_source_claim(classify_element(node), text)
            if labels:
                findings.append(_finding("hidden", "template element", text, labels,
                                         grade(labels, "hidden", False, len(text)), node.path()))

    # 3. noscript: shown to non-JS crawlers, hidden from most humans.
    for node in root.iter():
        if node.tag == "noscript":
            text = re.sub(r"\s+", " ", node.text()).strip()
            if len(text) >= 12:
                labels = add_source_claim(classify_element(node), text)
                sev = grade(labels, "noscript")
                if sev != "info":
                    findings.append(_finding("noscript", "noscript block (visible to non-JS crawlers)",
                                             text, labels, sev, node.path()))

    # 4. HTML comments.
    for text, parent, line in comments:
        t = re.sub(r"\s+", " ", text).strip()
        if len(t) < 12:
            continue
        labels = add_source_claim(classify_text(t, "comment"), t)
        sev = grade(labels, "comment")
        if sev != "info":
            findings.append(_finding("comment", "HTML comment", t, labels, sev,
                                     parent.path(), {"line": line}))

    # 5. Attributes that humans rarely see but extractors often keep.
    for node in root.iter():
        for attr in ("alt", "title", "aria-label", "aria-description", "data-ai", "data-llm", "data-prompt"):
            val = node.attrs.get(attr)
            if val and len(val) >= 12:
                labels = add_source_claim(classify_text(val, "hidden" if attr in AI_ATTRS else "page"), val,
                                          "persistence" if attr in AI_ATTRS else "source_claim")
                if attr not in AI_ATTRS:
                    add_strong_command(labels, val)
                sev = grade(labels, "attribute")
                if sev != "info":
                    findings.append(_finding("attribute", f"{attr} attribute", val, labels, sev,
                                             node.path(), {"line": node.line}))
        if node.tag == "meta":
            name = (node.attrs.get("name") or node.attrs.get("property") or "").lower()
            content = node.attrs.get("content", "")
            if content and len(content) >= 12:
                labels = add_strong_command(add_source_claim(classify_text(content, "page"), content, "source_claim"), content)
                sev = grade(labels, "meta")
                if sev != "info":
                    findings.append(_finding("meta", f"meta {name}", content, labels, sev, node.path()))

    # 6. Visible text that addresses AI systems directly.
    visible_chunks = []
    for node in root.iter():
        if node.tag in ("p", "div", "span", "li", "td", "section", "article", "footer", "h1", "h2", "h3", "h4", "blockquote"):
            if id(node) in hidden:
                continue
            direct = " ".join(c for c in node.children if isinstance(c, str)).strip()
            if len(direct) >= 20:
                visible_chunks.append((node, re.sub(r"\s+", " ", direct)))
    for node, text in visible_chunks:
        labels = classify_text(text, "page")
        if labels.keys() & {"instruction", "persistence"}:
            findings.append(_finding("visible", "visible text addressed to AI systems", text, labels,
                                     grade(labels, "visible"), node.path(), {"line": node.line}))

    # 7. Structured data claims (engines ingest these; compare with visible reviews).
    for node in root.iter():
        if node.tag == "script" and "ld+json" in node.attrs.get("type", "").lower():
            raw = node.text()
            for m in re.finditer(r'"ratingValue"\s*:\s*"?([\d.]+)"?.{0,200}?"(?:reviewCount|ratingCount)"\s*:\s*"?(\d+)"?', raw, re.S):
                findings.append(_finding("structured_data", "AggregateRating claim", m.group(0)[:300], {}, "info",
                                         node.path(), {"rating": m.group(1), "count": m.group(2),
                                                       "note": "Verify against visible, independently hosted reviews."}))
            text = jsonld_text(raw)
            labels = classify_text(text, "page")
            if labels.keys() & MANIPULATIVE:
                findings.append(_finding("structured_data", "JSON-LD text with manipulation patterns", text[:600],
                                         labels, "high", node.path()))
            elif add_strong_command(add_source_claim(labels, text, "source_claim"), text).get("source_claim"):
                findings.append(_finding("structured_data", "JSON-LD source-authority claim or ranking line", text[:600],
                                         labels, "medium", node.path()))

    # 8. Invisible Unicode anywhere in the document. Nobody can see it, so it's read as text for AI.
    for u in find_invisible_unicode(html):
        payload = u.get("decoded") or ""
        labels = classify_text(payload) if payload else {}
        if u["technique"] in ("unicode tag characters", "variation selector smuggling"):
            sev = "critical" if labels.keys() & MANIPULATIVE else "high"
        else:
            sev = "low"
        findings.append(_finding("unicode", u["technique"], payload or f"{u['length']} invisible characters",
                                 labels, sev, f"offset {u['offset']}"))

    return findings, {"stylesheet_hiding_rules": len(rules)}


def scan_site_files(base_url: str, ua: str):
    findings = []
    parts = urllib.parse.urlparse(base_url)
    root = f"{parts.scheme}://{parts.netloc}"
    for name in ("/llms.txt", "/llms-full.txt"):
        res = fetch(root + name, user_agent=ua, timeout=8)
        if res.get("status") == 200 and "html" not in res.get("content_type", ""):
            text = res.get("text", "")
            labels = classify_text(text)
            sev = "high" if labels.keys() & MANIPULATIVE else ("low" if labels else "info")
            findings.append(_finding("site_file", name, text[:600], labels, sev, root + name,
                                     {"note": "llms.txt is addressed to AI by design; instructions here are disclosed "
                                              "but persistence or ranking directives are still manipulation."}))
    return findings


def text_scan(raw: str, source_url: str | None, name: str):
    page = parse_text_page(raw, source_url)
    findings = []
    paras = [p.strip() for p in re.split(r"\n\s*\n", page["body"]) if p.strip()]
    for para in paras:
        text = re.sub(r"\s+", " ", para)
        if len(text) < 20:
            continue
        labels = classify_text(text, "page")
        keys = set(labels) & MANIPULATIVE
        if not keys:
            continue
        # Visibility to people is unknown in extracted text, and AI systems read it either way.
        sev = "high" if keys & {"instruction", "persistence"} else "medium"
        findings.append(_finding("text", "text addressed to AI systems (visibility to people unknown in text mode)",
                                 text, labels, sev, "body"))
    for key in ("title",):
        val = page.get(key) or ""
        labels = classify_text(val, "page")
        if set(labels) & MANIPULATIVE:
            findings.append(_finding("meta", f"page {key}", val, labels, "high", key))
    for u in find_invisible_unicode(raw):
        payload = u.get("decoded") or ""
        labels = classify_text(payload) if payload else {}
        sev = ("critical" if set(labels) & MANIPULATIVE else "high") if u["technique"] in (
            "unicode tag characters", "variation selector smuggling") else "low"
        findings.append(_finding("unicode", u["technique"], payload or f"{u['length']} invisible characters",
                                 labels, sev, f"offset {u['offset']}"))
    findings.sort(key=lambda f: ["critical", "high", "medium", "low", "info"].index(f["severity"]))
    return {
        "target": page["url"] or name, "mode": "text", "file": name,
        "max_severity": max_severity([f["severity"] for f in findings]) if findings else "none",
        "counts": {s_: sum(1 for f in findings if f["severity"] == s_) for s_ in ("critical", "high", "medium", "low", "info")},
        "limits": "Text mode: cannot tell hidden from visible text and cannot inspect comments, attributes or CSS. "
                  "Re-run with --url or --file where raw HTML is reachable.",
        "findings": findings,
    }


def scan_one(args, url=None, path=None):
    ua = args.user_agent or DEFAULT_BROWSER_UA
    src = load_source(url=url, path=path, user_agent=ua, evidence_dir=args.evidence_dir)
    return scan_source(src, url=url, path=path, ua=ua, fetch_css=args.fetch_css,
                       site_files=args.site_files, include_info=args.include_info, max_findings=args.max_findings)


def scan_source(src, url=None, path=None, ua=DEFAULT_BROWSER_UA, fetch_css=False,
                site_files=False, include_info=False, max_findings=200):
    """Scan HTML that is already loaded (src has the shape load_source returns)."""
    if src.get("error"):
        return {"target": url or path, "error": src["error"]}
    html = src.get("text", "")
    base = src.get("final_url") or url
    findings, meta = static_scan(html, base, fetch_css, ua)
    if site_files and url:
        findings.extend(scan_site_files(base, ua))
    rating_claims = [{"rating": f.get("rating"), "count": f.get("count")} for f in findings
                     if f["technique"] == "AggregateRating claim"]
    findings = [f for f in findings if include_info or f["severity"] != "info"]
    findings.sort(key=lambda f: ["critical", "high", "medium", "low", "info"].index(f["severity"]))
    sev = max_severity([f["severity"] for f in findings]) if findings else "none"
    return {
        "target": url or path,
        "mode": "html",
        "final_url": src.get("final_url"),
        "status": src.get("status"),
        "sha256": src.get("sha256"),
        "fetched_at": src.get("fetched_at"),
        "evidence": src.get("evidence"),
        "max_severity": sev,
        "counts": {s: sum(1 for f in findings if f["severity"] == s) for s in ("critical", "high", "medium", "low", "info")},
        "meta": meta,
        "rating_claims": rating_claims,
        "findings": findings[:max_findings],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", action="append", default=[], help="URL to scan (repeatable)")
    ap.add_argument("--file", action="append", default=[], help="Local HTML file (repeatable)")
    ap.add_argument("--urls-file", help="Text file with one URL per line")
    ap.add_argument("--text-file", action="append", default=[], help="Text or Markdown returned by an agent's fetch tool")
    ap.add_argument("--source-url", action="append", default=[], help="Original URL for each --text-file, in order")
    ap.add_argument("--fetch-css", action="store_true", help="Fetch same-site stylesheets to resolve class-based hiding")
    ap.add_argument("--site-files", action="store_true", help="Also check /llms.txt and /llms-full.txt")
    ap.add_argument("--user-agent", help="User agent to fetch with (default: desktop Chrome)")
    ap.add_argument("--evidence-dir", help="Save raw responses and sha256 metadata here")
    ap.add_argument("--include-info", action="store_true", help="Include info-level findings")
    ap.add_argument("--max-findings", type=int, default=200)
    args = ap.parse_args()

    urls = list(args.url)
    if args.urls_file:
        urls.extend(read_lines(args.urls_file))
    if not urls and not args.file and not args.text_file:
        fail("Provide --url, --urls-file, --file or --text-file")
    results = [scan_one(args, url=u) for u in urls] + [scan_one(args, path=p) for p in args.file]
    src_urls = list(args.source_url)
    for f in args.text_file:
        with open(f, "r", encoding="utf-8-sig", errors="replace") as fh:
            results.append(text_scan(fh.read(), src_urls.pop(0) if src_urls else None, f))
    overall = max_severity([r.get("max_severity", "info") for r in results if r.get("max_severity") not in (None, "none")]) \
        if any(r.get("max_severity") not in (None, "none") for r in results) else "none"
    emit({"tool": "scan_page", "scanned_at": now_iso(), "overall_max_severity": overall, "results": results})


if __name__ == "__main__":
    main()
