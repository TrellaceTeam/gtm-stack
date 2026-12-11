#!/usr/bin/env python3
"""Classify sources that are biased without being deceptive, so they can be
discounted instead of trusted or condemned.

Conflicted (C1 to C9): self-ranking "best of" lists, vendor comparison and
alternatives pages, affiliate-monetized rankings, sponsored placements,
pay-to-play awards, vendor-commissioned research and analyst reprints, press
releases, insider-authored content on neutral-looking sites, and incentivized
or vendor-invited reviews.

Low-signal (Q1 to Q7): stale or year-bumped content, templated programmatic
pages, rankings with no stated method, undated rankings, duplicates, ranking
orders that contradict their own ratings, and AI-generated or prompt-shaped
pages.

One case escalates to manipulation (V6): a site that brands.json says is owned
by a vendor, presented under a neutral name, ranking that vendor in its list.

Self-ranking counts when a ranked item, in a list or a results table, starts
with the publisher's own name. Sponsorship counts when a label marks the page
itself, not a menu link, an ad unit or a paid slot between listings.

Input can be raw HTML (fetched by this script or saved locally) or the text or
Markdown that an agent's own fetch tool returned (--text-file). Text mode
covers every check above except CSS-based sponsored labels and link rel
attributes, which need HTML.

screen.py runs this check on every page it screens.

Usage:
  python classify_sources.py --url https://vendor.com/blog/best-crm-tools --brands brands.json
  python classify_sources.py --urls-file urls.txt --brands brands.json --as-of 2026-10-26
  python classify_sources.py --file page.html --source-url https://vendor.com/blog/best-crm
  python classify_sources.py --text-file fetched/01.md --text-file fetched/02.md --brands brands.json
Output: JSON on stdout.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import (DEFAULT_BROWSER_UA, compute_hidden, content_ids, domain_of, emit,  # noqa: E402
                     fail, furniture, jaccard, load_json_asset, load_source, now_iso,
                     page_meta, parse_date, parse_html, parse_text_page, read_lines,
                     root_label, shingles, visible_text)

NUMBERED = re.compile(r"^\s*(?:#\s?\d{1,2}|\d{1,2}[.):]|no\.\s*\d{1,2}[.:]?)\s*", re.I)
SPLIT_NAME = re.compile(r"\s*(?::|\u2013|\u2014|\s-\s|\||\(|,\s(?:the|a|an|best)\b)\s*", re.I)
YEAR = re.compile(r"\b(20\d\d)\b")
RATING = re.compile(r"(\d(?:\.\d{1,2})?)\s*(?:/\s*5\b|out of 5\b|stars?\b)", re.I)
RESEARCH_RX = re.compile(r"\b(?:report|study|survey|research|whitepaper|white paper|economic impact|benchmark|index)\b", re.I)
REPRINT_RX = re.compile(r"(?:courtesy of|reprint(?:ed)?(?: with permission)?|complimentary copy|download the)\b[^.]{0,80}\b(?:gartner|forrester|idc|everest|g2 grid|magic quadrant|wave)\b", re.I)
INSIDER_RX = re.compile(
    r"(?i:\b(?:ceo|cto|cmo|coo|founder|co-founder|head of [a-z ]{2,25}?|vp[a-z ]{0,25}?|vice president[a-z ]{0,25}?|"
    r"director[a-z ]{0,25}?|manager[a-z ]{0,25}?|marketer|evangelist|employee|works|working)\b[^.]{0,30}?\bat)\s+"
    r"([A-Z][\w.&\-]+(?:\s[A-Z][\w.&\-]+)?)")
COMMISSIONER_RX = re.compile(r"(?:commissioned by|sponsored by|conducted on behalf of|funded by)\s+([A-Z][\w.&\-]+(?:\s[A-Z][\w.&\-]+)?)")
QUESTION_SLUG = re.compile(r"^(?:which|what|how|who|best|is|are|can|should|why|when|my)-", re.I)
# A vendor page that names a rival in a title like these is a review of that rival, not an integration page.
REVIEW_TITLE = re.compile(r"\b(?:reviews?|vs\.?|versus|alternatives?|compar\w*|pros and cons|worth it|limitations|"
                          r"problems|drawbacks|downsides|is it (?:good|enough|worth))\b", re.I)
# A stated method, in other words than the fixed phrases in conflict_signals.json: "How we counted",
# "How we built this ranking", "We read every reply in 95 threads", "one vote per person".
METHOD_RX = re.compile(
    r"\bhow (?:we|i|this|the|our) (?:[\w-]+ ){0,3}?(?:tests?|tested|chose|choose|picked|pick|"
    r"evaluated|evaluate|rank|ranked|rate|rated|review|reviewed|compare|compared|score|scored|count|counted|"
    r"built|build|select|selected|research|researched|grade|graded|measure|measured|analy[sz]ed|works?|made|"
    r"calculated|collected|sampled|checked)\b"
    # "How these numbers were made", but not a heading such as "how they compare".
    r"|\bhow (?:these|they|my) (?:[\w-]+ ){0,2}?(?:were|are|was|is) (?:tested|chosen|picked|evaluated|ranked|rated|"
    r"reviewed|compared|scored|counted|built|selected|graded|measured|analy[sz]ed|made|calculated|collected|"
    r"sampled|checked)\b"
    r"|\b(?:we|i|our team)\s+(?:[\w-]+\s+){0,2}?(?:tested|counted|read|analy[sz]ed|reviewed|scored|evaluated|"
    r"measured|compared|collected|surveyed|tracked|ran|graded|sampled|pulled|labell?ed|interviewed|verified|"
    r"benchmarked|checked)\b[^.]{0,80}?\b\d[\d,.]{0,15}\s*%?\s*(?:[\w-]+\s+){0,2}?(?:threads?|comments?|posts?|replies|"
    r"reviews?|tools?|products?|apps?|vendors?|providers?|contacts?|emails?|meetings?|calls?|users?|people|"
    r"respondents|accounts?|records|samples?|tests?|searches|queries|hours|weeks|days|months|criteria|"
    r"companies|leads|platforms|domains|sites)\b"
    r"|\bone vote per (?:person|user|account)\b|\ba sample of \d[\d,]*\b"
    r"|\b(?:checked|verified) against (?:[\w-]+ ){0,2}?(?:prices|pricing|plan limits)\b"
    r"|\bevery (?:tool|product|app|vendor|platform) (?:i|we) (?:review|test|rank|rate)\b", re.I)
# Disclosures in other words than conflict_signals.json's phrases: "Some links earn us a commission",
# "referral links that may earn us a credit". Not "earn a credit card".
DISCLOSURE_RX = re.compile(
    r"\b(?:earns? (?:us|me)|(?:may|might|we|i) earn(?: us| me)?) (?:a |an )?(?:small )?(?:commissions?|credits?|"
    r"(?:referral )?fees?)\b(?!\s*cards?)|\bwe may earn\b", re.I)
# Reference lists: a page's sources, footnotes and bibliography. Names and "funded by" there describe the
# works it cites, not its own ranking or study.
REF_TOKEN = re.compile(r"^(?:bibliography|references?|refs|footnotes?|endnotes?|citations?)$", re.I)
REF_HEADING = re.compile(r"^(?:references|sources|notes|footnotes|endnotes|bibliography|citations|works cited|"
                         r"sources and notes|notes and sources)[:.]?$", re.I)
# Section headings that aren't ranked products.
HEADING_PREFIX = ("what ", "why ", "how ", "who ", "when ", "which ", "where ", "is ", "are ", "can ", "should ",
                  "do ", "does ")
# Column headers that name the products in a results table.
NAME_HEADER = re.compile(r"^(?:#\s*)?(?:provider|tool|product|vendor|software|platform|name|company|solution|app|"
                         r"service|brand|option|finder|crm)s?(?: name)?$", re.I)
RANK_HEADER = re.compile(r"^(?:#|rank(?:ing)?|position|place|no\.?)$", re.I)
# "TechRadar verdict", "X's pick": the publisher's name on a section heading, not on a product. Not when
# the other items end in the same word, as in "1. Y review" among "2. X review".
PUBLISHER_HEADING_WORDS = {"verdict", "review", "reviews", "rating", "ratings", "score", "scores", "pick", "picks",
                           "choice", "recommends", "says", "editors", "approved", "test", "tests", "tested",
                           "fits", "take", "opinion", "newsletter", "deals"}
SHARE_LINK = re.compile(r"(?:twitter\.com|x\.com)/(?:intent|share)|facebook\.com/(?:sharer|dialog/share)|"
                        r"linkedin\.com/(?:shareArticle|sharing|feed/\?shareActive)|reddit\.com/submit|"
                        r"pinterest\.com/pin/create|news\.ycombinator\.com/submitlink|wa\.me/|t\.me/share|"
                        r"bsky\.app/intent|mailto:", re.I)
# The product a paid slot promotes: "Sponsored SalesIntel 4.3/5" or a "Sponsored" line before the name.
SLOT_NAME = re.compile(r"^([A-Z0-9][\w.&'-]*(?:\s+[A-Z][\w.&'-]*){0,2})")
INLINE_SLOT = re.compile(r"(?:^|\s)(?:Sponsored|Promoted)\s+(?!by\b|[Cc]ontent\b|[Pp]osts?\b)([A-Z0-9].*)")
NEGATED = re.compile(r"\b(?:no|not|never|don't|do not|doesn't|does not|didn't|haven't|hasn't|without|zero)\b[^.]{0,30}$", re.I)
# A relative date on a review platform's live grid: "Reviewed ... about 18 hours ago", "7 days ago".
RELATIVE_DATE = re.compile(r"\b(?:about\s)?(\d{1,3}|an?)\s(minute|hour|day|week)s?\sago\b", re.I)
# A vendor's own plans or editions side by side ("Compare Business editions") rank nothing, unless the title
# says it's a ranking or names a rival.
RANKING_TITLE = re.compile(r"\b(?:best|top\s*\d*|\d+\s+(?:best|top)|alternatives?|vs\.?|versus|ranked|ranking|leading)\b", re.I)


# ------------------------------------------------------------ brand index

def load_brand_index(path):
    if not path:
        return {}, {}
    with open(path, "r", encoding="utf-8-sig") as fh:
        cfg = json.load(fh)
    by_domain, rx = {}, {}
    for b in cfg.get("brands", []):
        for d in b.get("domains", []):
            by_domain[d.lower()] = b["name"]
        alts = "|".join(re.escape(a) for a in sorted(set(b.get("aliases", []) + [b["name"]]), key=len, reverse=True))
        rx[b["name"]] = re.compile(rf"(?<![\w-])(?:{alts})(?![\w-])", 0 if b.get("case_sensitive") else re.I)
    return by_domain, rx


def owner_of(host, by_domain):
    for d, brand in by_domain.items():
        if host == d or host.endswith("." + d):
            return brand
    return None


def clean_name(text):
    text = NUMBERED.sub("", text).strip()
    name = SPLIT_NAME.split(text, maxsplit=1)[0].strip(" .*\"'")
    return name[:60]


def any_phrase(text_lower, phrases):
    return [p for p in phrases if p in text_lower]


def _find_all(text, phrase, limit=50):
    """Start of each occurrence of phrase in text, up to limit."""
    out, i = [], text.find(phrase)
    while i >= 0 and len(out) < limit:
        out.append(i)
        i = text.find(phrase, i + 1)
    return out


def is_generic(t, generic):
    tl = t.lower().strip(" :?")
    return tl in generic or tl.startswith(HEADING_PREFIX) or t.strip().endswith("?")


def branded_count(names, brand_rx):
    """How many names start with a brand from brands.json."""
    return sum(1 for x in names if any(rx.match(x) for rx in (brand_rx or {}).values()))


def table_names(rows, brand_rx):
    """Product names from a results table, in row order, or [] when it isn't one.

    rows: lists of cell texts, header first. A results table names its products in a column headed
    Provider, Tool, Product and the like (or a first column of known brands), and scores or ranks
    them in another column.
    """
    rows = [[re.sub(r"\s+", " ", c).strip() for c in r] for r in rows if r]
    if len(rows) < 4:
        return []
    header, data = rows[0], rows[1:]
    # A row ranked "ref" or "baseline" is the product the others are measured against, not rank 1.
    rcol = next((i for i, h in enumerate(header) if RANK_HEADER.match(h.strip())), None)
    if rcol is not None:
        data = [r for r in data if len(r) <= rcol or not r[rcol].strip() or re.search(r"\d", r[rcol])]
    col = next((i for i, h in enumerate(header) if NAME_HEADER.match(h.strip(" :*"))), None)
    if col is None:
        known = sum(1 for r in data if r and any(rx.search(r[0]) for rx in brand_rx.values()))
        col = 0 if known >= 2 else None
    if col is None:
        return []
    names = [clean_name(r[col]) for r in data if len(r) > col and r[col]]
    scored = any(RANK_HEADER.match(h.strip()) for h in header) or any(
        sum(1 for r in data if len(r) > i and re.search(r"\d", r[i])) * 2 >= len(data)
        for i in range(len(header)) if i != col)
    return names if len(names) >= 3 and scored else []


def numbered_run(heads, generic, brand_rx):
    """The ranking among numbered headings, as heading texts, from (level, text) pairs.

    Each heading level is read on its own, and numbering that starts again starts a new run: five
    numbered reasons in h3 and then eleven numbered products in h2 are two runs. Generic headings
    ("3. What to look for") don't count. The run that names the most brands from brands.json wins,
    else the longest.
    """
    runs, last = {}, {}
    for lvl, t in heads:
        if not NUMBERED.match(t) or len(t.split()) > 14 or not clean_name(t) or is_generic(NUMBERED.sub("", t), generic):
            continue
        num = int(re.search(r"\d+", t).group())
        if lvl not in last or num <= last[lvl]:
            runs.setdefault(lvl, []).append([])
        runs[lvl][-1].append(t)
        last[lvl] = num
    found = [r for rs in runs.values() for r in rs if len(r) >= 3]
    return max(found, key=lambda r: (branded_count([clean_name(t) for t in r], brand_rx), len(r)), default=[])


def repeats(names):
    """Names that mostly repeat, such as one publisher's pages in a list of sources."""
    return len({x.lower() for x in names}) * 2 <= len(names)


def reference_ids(nodes):
    """ids of reference lists: an element classed as bibliography, references or footnotes, or a list
    under a heading such as "Sources" or "Notes"."""
    out, under_ref = set(), False
    for n in nodes:
        if n.tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            under_ref = bool(REF_HEADING.match(re.sub(r"\s+", " ", n.text()).strip()))
        elif n.tag in ("ol", "ul") and under_ref:
            out.add(id(n))
        if n.tag not in ("html", "body", "main", "article") and any(
                REF_TOKEN.match(t) for t in re.split(r"[\s_\-]+", (n.attrs.get("class", "") + " " + n.attrs.get("id", "")))):
            out.add(id(n))
    return out


def not_a_ranking(node, ref_ids):
    """A list in a reference list, an author box or the site header ranks nothing."""
    header = False
    for a in _ancestors(node):
        if id(a) in ref_ids:
            return True
        if a.tag in ("article", "main"):
            return False
        if a.tag not in ("html", "body") and re.search(r"author|byline", a.attrs.get("class", "") + " " + a.attrs.get("id", ""), re.I):
            return True
        header = header or a.tag == "header"
    return header


def reference_lines(lines):
    """Line numbers of a text page's reference sections ("## Sources") and footnotes ("[^1]: ...")."""
    out, level = set(), None
    for i, line in enumerate(lines):
        hm = re.match(r"^(#{1,6})\s+(.*)$", line.strip())
        if hm:
            if level is not None and len(hm.group(1)) <= level:
                level = None
            if level is None and REF_HEADING.match(re.sub(r"[*_#\[\]`]", "", hm.group(2)).strip()):
                level = len(hm.group(1))
        if level is not None or re.match(r"^\s*\[\^[^\]]+\]:", line):
            out.add(i)
    return out


# ------------------------------------------------------------ doc builders
# A "doc" is the common shape both input modes produce:
#   url, title, site_name, publisher, author_text, published, modified,
#   text, text_no_refs, head_text, items, list_source, table_items, links[{href, rel, anchor}],
#   sponsored_labels, sponsored_slots, item_ratings, mode
# text_no_refs is the text without reference lists (bibliography, footnotes, a "Sources" list).
# sponsored_labels counts labels that mark the page itself as sponsored: near its title, or a
# sponsored class on the article. sponsored_slots lists the names after labels further down, such as
# paid slots between a review platform's listings ("" when no name follows). Labels in menus and ad
# units count as neither.

NAV_KINDS = ("navigation", "footer")


def doc_from_html(src, sig, brand_rx=None):
    html = src.get("text", "") or ""
    url = src.get("final_url") or src.get("source_url") or src.get("url") or ""
    root, _ = parse_html(html)
    hidden = compute_hidden(root)
    meta = page_meta(root)
    generic = set(sig["generic_headings"])
    nodes = list(root.iter())
    order = {id(n): i for i, n in enumerate(nodes)}
    main_ids = content_ids(root, hidden)

    def furn(n, kinds=("navigation", "footer", "sidebar", "ad unit")):
        return furniture(n, kinds, content=main_ids)

    heads = [n for n in nodes if n.tag in ("h2", "h3", "h4") and id(n) not in hidden and not furn(n, NAV_KINDS)]
    texts = [re.sub(r"\s+", " ", n.text()).strip() for n in heads]
    items, source = [], None
    ref_ids = reference_ids(nodes)
    run = numbered_run([(int(n.tag[1]), t) for n, t in zip(heads, texts)], generic, brand_rx)
    if run:
        items, source = [clean_name(t) for t in run], "numbered headings"
    if not items:
        for n in nodes:
            if n.tag != "ol" or id(n) in hidden or furn(n, NAV_KINDS) or not_a_ranking(n, ref_ids):
                continue
            lis = [c for c in n.children if not isinstance(c, str) and c.tag == "li"]
            found = []
            for li in lis:
                strong = next((c for c in li.iter() if c.tag in ("strong", "b", "a", "h3", "h4")), None)
                raw = re.sub(r"\s+", " ", (strong.text() if strong else li.text())).strip()
                if raw:
                    found.append(clean_name(" ".join(raw.split()[:8])))
            # A list led by known brands ranks them, even in a sidebar verdict box or as links to this
            # page's sections. Other lists there are tables of contents and widgets.
            branded = branded_count(found, brand_rx) >= 2
            anchors = sum(1 for li in lis if any(a.tag == "a" and a.attrs.get("href", "").split("#")[0] in ("", url)
                                                 and "#" in a.attrs.get("href", "") for a in li.iter()))
            if not branded and (furn(n) or (lis and anchors * 10 >= len(lis) * 6)):
                continue
            if len(found) >= 3 and not repeats(found):
                items, source = found, "ordered list"
                break
    if not items:
        short = [clean_name(t) for t in texts if 1 <= len(t.split()) <= 6 and not is_generic(t, generic)]
        if len(short) >= 4:
            items, source = short, "short headings"
    table_items = []
    for t in nodes:
        if t.tag != "table" or id(t) in hidden or furn(t, NAV_KINDS):
            continue
        rows = [[re.sub(r"\s+", " ", c.text()) for c in tr.children if not isinstance(c, str) and c.tag in ("td", "th")]
                for tr in t.iter() if tr.tag == "tr"]
        table_items = table_names(rows, brand_rx or {})
        if table_items:
            break

    links = []
    for n in nodes:
        if n.tag == "a" and n.attrs.get("href") and not SHARE_LINK.search(n.attrs["href"]):
            links.append({"href": n.attrs["href"], "rel": n.attrs.get("rel", "").lower(),
                          "anchor": re.sub(r"\s+", " ", n.text()).strip()[:80]})

    h1 = next((n for n in nodes if n.tag == "h1" and id(n) not in hidden), None)
    h1_at = order[id(h1)] if h1 else None
    first_h2 = next((order[id(n)] for n in nodes if n.tag == "h2" and id(n) not in hidden and not furn(n)
                     and (h1_at is None or order[id(n)] > h1_at)), len(nodes))
    # The head runs from the title to the first section heading, or for about 1,500 visible characters, so a
    # byline with a row of share icons doesn't push "This guide is sponsored by ..." out of it.
    head_end, seen = first_h2, 0
    for n in nodes[h1_at or 0:first_h2]:
        if id(n) not in hidden and n.tag not in ("script", "style"):
            seen += len(" ".join(c for c in n.children if isinstance(c, str)).strip())
            if seen >= 1500:
                head_end = order[id(n)] + 1
                break
    h1_line = set()
    n = h1.parent if h1 else None
    while n is not None:
        h1_line.add(id(n))
        n = n.parent
    labels, slots, head_bits = 0, [], []
    for n in nodes:
        if id(n) in hidden or n.tag in ("script", "style") or furn(n, ("navigation", "footer", "ad unit")):
            continue
        in_head = order[id(n)] < head_end
        direct = " ".join(c for c in n.children if isinstance(c, str)).strip()
        if in_head and direct:
            head_bits.append(direct)
        cls = (n.attrs.get("class", "") + " " + n.attrs.get("id", "")).lower()
        if re.search(r"\b(?:sponsor\w*|advertorial|paid-post|partner-content)\b", cls) and (
                n.tag in ("body", "main", "article") or id(n) in h1_line):
            labels += 1
        label = direct.lower().strip(" :|")
        ups = list(_ancestors(n))
        # A "Sponsored" menu link isn't a label. A linked kicker beside the title is.
        if label and len(label.split()) <= 4 and label in sig["sponsored_labels"] \
                and (not any(a.tag == "a" for a in ups) or (h1 is not None and h1.parent in ups[:4])):
            if in_head:
                labels += 1
            else:
                rest = re.sub(r"\s+", " ", n.parent.text() if n.parent is not None else "").strip()
                m = SLOT_NAME.match(rest[rest.find(direct) + len(direct):].strip() if direct in rest else "")
                slots.append(m.group(1) if m else "")
    author_text = meta["author"] or ""
    for n in nodes:
        marker = (n.attrs.get("class", "") + " " + n.attrs.get("id", "") + " " + n.attrs.get("rel", "")).lower()
        if "author" in marker or "byline" in marker:
            author_text += " " + re.sub(r"\s+", " ", n.text())
    vis = visible_text(root, hidden)
    return {"mode": "html", "url": url, "title": meta["title"] or "", "site_name": meta["site_name"],
            "publisher": meta["publisher"], "author_text": author_text, "published": meta["published"],
            "modified": meta["modified"], "text": vis,
            "text_no_refs": visible_text(root, set(hidden) | ref_ids) if ref_ids else vis,
            "head_text": re.sub(r"\s+", " ", " ".join(head_bits)), "items": items,
            "list_source": source, "table_items": table_items, "links": links, "sponsored_labels": labels,
            "sponsored_slots": slots, "item_ratings": [None] * len(items)}


def _ancestors(node):
    n = node
    while n is not None and n.tag != "#root":
        yield n
        n = n.parent


def doc_from_text(raw, source_url, sig, brand_rx=None):
    p = parse_text_page(raw, source_url)
    generic = set(sig["generic_headings"])
    body = p["body"]
    items, source, anchors = [], None, []
    ref_lines = reference_lines(body.splitlines())
    run = numbered_run([(lvl, h) for lvl, h in p["headings"] if lvl >= 2], generic, brand_rx)
    if run:
        items, source, anchors = [clean_name(h) for h in run], "numbered headings", run
    if not items:  # "#1 Top pick" cards followed by a linked name
        cards = re.findall(r"#(\d{1,2})[^\n]{0,200}\n\s*\[([^\]]{1,200})\]", body)
        if len(cards) >= 3:
            items, source = [clean_name(n) for _, n in cards], "ranked cards"
            anchors = [f"[{n}]" for _, n in cards]
    if not items:
        ol = [m.groups() for i, line in enumerate(body.splitlines()) if i not in ref_lines
              for m in [re.match(r"^\s*(\d{1,2})[.)]\s+(.+)$", line)] if m]
        names = []
        for _, line in ol:
            bold = re.search(r"\*\*([^*]+)\*\*|\[([^\]]+)\]", line)
            names.append(clean_name(bold.group(1) or bold.group(2) if bold else " ".join(line.split()[:8])))
        # A table of contents links to this page's sections. A ranked shortlist led by known brands may too.
        if ol and sum(1 for _, line in ol if "](#" in line) * 10 >= len(ol) * 6 and branded_count(names, brand_rx) < 2:
            ol = []
        if names and repeats(names):
            ol = []
        if len(ol) >= 3:
            items, source, anchors = names, "ordered list", [l for _, l in ol]
    if not items:
        short = [h for lvl, h in p["headings"] if lvl >= 2 and 1 <= len(h.split()) <= 6 and not is_generic(h, generic)]
        if len(short) >= 4:
            items, source, anchors = [clean_name(h) for h in short], "short headings", short

    # Rating per item: first "x/5" or "x out of 5" after the item's anchor and before the next one.
    ratings = []
    positions = []
    for a in anchors:
        i = body.find(a)
        positions.append(i if i >= 0 else None)
    for k, pos in enumerate(positions):
        if pos is None:
            ratings.append(None)
            continue
        nxt = next((q for q in positions[k + 1:] if q is not None and q > pos), len(body))
        m = RATING.search(body[pos:nxt])
        val = float(m.group(1)) if m else None
        ratings.append(val if val is not None and 0 < val <= 5 else None)

    lines = body.splitlines()
    # The head of the page: the title line and the few lines around it, before the first section heading.
    title_at = next((i for i, line in enumerate(lines) if re.match(r"^#\s", line.strip())), None)
    if title_at is None and p["title"]:
        title_at = next((i for i, line in enumerate(lines) if line.strip() and line.strip() == p["title"].strip()), None)
    head, seen = set(), 0
    for i in range(max(0, title_at - 3) if title_at is not None else 0, len(lines)):
        if re.match(r"^#{2,}\s", lines[i].strip()) or seen >= (9 if title_at is not None else 8):
            break
        if lines[i].strip():
            head.add(i)
            seen += 1
    labels, slots = 0, []
    for i, line in enumerate(lines):
        bare = re.sub(r"[*_#\[\]()`>]", "", line).strip()
        if bare.lower().strip(" :|") in sig["sponsored_labels"]:
            if i in head:
                labels += 1
            else:
                after = next((x.strip() for x in lines[i + 1:i + 4] if x.strip()), "")
                m = SLOT_NAME.match(re.sub(r"[*_#\[\]()`>]", "", after).strip())
                slots.append(m.group(1) if m else "")
        elif i not in head:
            slots += [SLOT_NAME.match(m.group(1)).group(1) for m in INLINE_SLOT.finditer(bare)]
    table_items, block = [], []
    for line in lines + [""]:
        if line.strip().startswith("|"):
            if not re.match(r"^\|?\s*:?-{3,}", line.strip()):
                block.append([c for c in line.strip().strip("|").split("|")])
            continue
        if block and not table_items:
            table_items = table_names(block, brand_rx or {})
        block = []
    author_text = p["author"] + " " + " ".join(
        line for line in lines[:80] if re.search(r"\b(?:by|author|written by|about the author)\b", line, re.I))
    author_text += " " + " ".join(line for line in lines if re.search(r"(?i)\babout the author\b|\bauthor bio\b", line))
    no_refs = parse_text_page("\n".join(x for i, x in enumerate(lines) if i not in ref_lines))["text"] if ref_lines else p["text"]
    return {"mode": "text", "url": p["url"], "title": p["title"], "site_name": p["site_name"], "publisher": p["publisher"],
            "author_text": author_text, "published": p["published"], "modified": p["modified"], "text": p["text"],
            "text_no_refs": no_refs,
            "head_text": re.sub(r"\s+", " ", " ".join(lines[i] for i in sorted(head))),
            "items": items, "list_source": source, "table_items": table_items, "links":
            [lk for lk in p["links"] if not SHARE_LINK.search(lk["href"])], "sponsored_labels": labels,
            "sponsored_slots": slots, "item_ratings": ratings}


# ------------------------------------------------------------ categorization

def categorize(doc, sig, by_domain, brand_rx, as_of, stale_months, extra=None):
    url = doc["url"] or ""
    host = domain_of(url) if url.startswith("http") else ""
    vis, title = doc["text"], doc["title"] or ""
    low = vis.lower()
    root_lbl = root_label(host) if host else ""
    owner = owner_of(host, by_domain) if host else None
    items = doc["items"]
    table = doc.get("table_items") or []
    generic = set(sig["generic_headings"])
    publisher_label = doc["site_name"] or doc["publisher"] or root_lbl or "unknown"
    # The publisher's own names, matched as whole names: "SaaS CRM Review" is the publisher, while
    # "Zoho CRM" only shares the category word.
    pub_names = [re.findall(r"[a-z0-9]+", n.lower()) for n in (doc["site_name"], doc["publisher"]) if n]
    pub_names = [n for n in pub_names if n]

    def names_publisher(text, at_start=False):
        """Whether text names the publisher: its brand from brands.json, its site name or its domain."""
        text = (text or "").strip()
        if owner and owner in brand_rx and (brand_rx[owner].match(text) if at_start else brand_rx[owner].search(text)):
            return True
        words = re.findall(r"[a-z0-9]+", text.lower())
        starts = [0] if at_start else range(len(words))
        for s in starts:
            if any(words[s:s + len(n)] == n for n in pub_names):
                return True
            if root_lbl and len(root_lbl) >= 3 and any("".join(words[s:s + k]) == root_lbl for k in range(1, 5)):
                return True
        return False

    def is_publisher(item, pool=()):
        """A ranked item is the publisher's own product when the item starts with the publisher's name.
        "Where X fits", "Try X free" and "X verdict" are section headings, not products,
        unless most other items in pool end in the same word, as in "Y review", "X review"."""
        if not names_publisher(item, at_start=True):
            return False
        rest = item.lower().split()[1:]
        if rest and " ".join(rest) in generic:
            return False
        if rest and rest[-1] in PUBLISHER_HEADING_WORDS:
            others = [x for x in pool if x is not item]
            return bool(others) and sum(1 for x in others if x.lower().split()[-1:] == rest[-1:]) * 2 >= len(others)
        return True

    self_rank = next((i + 1 for i, it in enumerate(items) if is_publisher(it, items)), None)
    rank_source, ranked = doc["list_source"], items
    if self_rank is None and table:
        self_rank = next((i + 1 for i, it in enumerate(table) if is_publisher(it, table)), None)
        if self_rank is not None:
            rank_source, ranked = "results table", table
    # The title without its site-name suffix, such as "| X" or "· X".
    segs = re.split("\\s+[|\u00b7\u2013\u2014-]\\s+", title)
    while len(segs) > 1 and len(segs[-1].split()) <= 4 and names_publisher(segs[-1]):
        segs.pop()
    title_core = " - ".join(segs)

    aff, rel_sp, networks = 0, 0, set()
    for l in doc["links"]:
        try:
            href = urllib.parse.urljoin(url or "http://local/", l["href"])
            p = urllib.parse.urlparse(href)
        except ValueError:  # a malformed link skips only itself
            continue
        h = (p.hostname or "").lower()
        if "sponsored" in l.get("rel", ""):
            rel_sp += 1
        hit = False
        if any(h == d or h.endswith("." + d) for d in sig["affiliate_domains"]):
            hit = True
            networks.add(h)
        elif "amazon." in h and "tag=" in p.query:
            hit = True
            networks.add("amazon associates")
        else:
            keys = {k.lower() for k in urllib.parse.parse_qs(p.query)}
            if keys & set(sig["affiliate_query_keys"]) and h and h != host:
                hit = True
            elif h == host and not owner and any(seg in p.path.lower() for seg in sig["affiliate_redirect_paths"]):
                # On a vendor's own site, /go/ and /out/ links are its own signup redirects.
                hit = True
                networks.add("on-site redirect links")
        aff += hit

    disclosure = any_phrase(low, sig["disclosure_phrases"])
    if not disclosure:  # "doesn't earn us a commission" denies
        disclosure = [m.group(0) for m in DISCLOSURE_RX.finditer(low)
                      if not NEGATED.search(low[max(0, m.start() - 40):m.start()])][:1]
    if re.search(r"\bproduct links may be affiliate links\b|\bmay be paid placements\b|\baffiliate links\b", low) and not disclosure:
        disclosure = ["affiliate links"]
    # "Some placements may be paid" discloses, "we do not allow paid placements" denies.
    paid_placement_disclosed = any(not NEGATED.search(low[max(0, m.start() - 40):m.start()])
                                   for m in re.finditer(r"\bpaid placements?\b", low))
    head = (doc.get("head_text") or vis[:1500]).lower()
    sponsored_phr = any_phrase(head + " " + title.lower(), sig["sponsored_phrases"])
    research_ctx = bool(RESEARCH_RX.search(title)) or bool(RESEARCH_RX.search(low[:1500]))
    # "Funded by" in the page's own text, not in the notes on a study it cites.
    own = doc.get("text_no_refs", vis)
    commissioned = any_phrase(own.lower(), sig["commissioned_phrases"]) if research_ctx else []
    if "total economic impact" in low and "total economic impact" not in commissioned:
        commissioned.append("total economic impact")
    reprint = bool(REPRINT_RX.search(vis)) or "/reprint" in url.lower()
    commissioner = COMMISSIONER_RX.search(own)
    awards = any_phrase(low, sig["award_phrases"]) if re.search(r"\b(?:award|badge|winner|honou?ree)\b", title + " " + low[:1500], re.I) else []
    press = (any(host == d or host.endswith("." + d) for d in sig["press_wire_domains"]), any_phrase(low, sig["press_phrases"]))
    ctas = any_phrase(low, sig["vendor_cta_phrases"])
    # A method phrase counts where it isn't denied: "we did not run hands-on tests" states no hands-on testing.
    method = [p for p in any_phrase(low, sig["methodology_phrases"])
              if any(not NEGATED.search(low[max(0, i - 40):i]) for i in _find_all(low, p))] \
        or [m.group(0) for m in METHOD_RX.finditer(title + ". " + vis)][:3]
    incentive_hits = max((low.count(p) for p in sig["review_incentive_phrases"]), default=0)
    review_markers = max((low.count(p) for p in sig["review_marker_phrases"]), default=0)
    ai_phr = any_phrase(low, sig["ai_generated_phrases"])
    path = urllib.parse.urlparse(url).path.lower()
    slug = path.rstrip("/").split("/")[-1] if path else ""
    prompt_url = any(m in path for m in sig["prompt_url_markers"]) or (
        len(slug.split("-")) >= 12 and bool(QUESTION_SLUG.match(slug)))

    is_list = bool(re.search(sig["list_title_regex"], title, re.I)) and len(items) >= 3
    is_comparison = bool(re.search(sig["comparison_regex"], title + " " + path.replace("-", " "), re.I))
    vendor_site = bool(owner) or (len(ctas) >= 2 and (self_rank is not None or names_publisher(title_core)))
    rivals_in_title = [b for b, rx in brand_rx.items() if b != owner and rx.search(title_core)]
    # A vendor's own plans or editions side by side, such as Google's "Compare Business editions": the title
    # names no rival and no ranking, and no other known brand leads a list item. It ranks and compares nothing,
    # like a pricing page.
    rival_rx = {b: rx for b, rx in brand_rx.items() if b != owner}
    own_lineup = vendor_site and not rivals_in_title and not RANKING_TITLE.search(title_core) \
        and branded_count([x for x in items + table if not is_publisher(x)], rival_rx) < 2
    if own_lineup:
        is_list = is_comparison = False
    insider = INSIDER_RX.search(doc["author_text"] or "")
    # A country site such as uk.trustpilot.com is the same platform. Other subdomains, such as a
    # platform's own help or sales site, aren't a review grid.
    review_platform = any(host == d or (host.endswith("." + d) and len(host) - len(d) == 3)
                          for d in sig.get("review_platform_domains", []))

    pub, mod = parse_date(doc["published"]), parse_date(doc["modified"])
    newest = max([d for d in (pub, mod) if d], default=None)
    if newest is None:  # "Updated: September 25, 2026", "Published 6 April 2026", "Published on 2026-11-18"
        m = re.search(r"(?i)\b(?:updated|published|last updated)(?: on)?[:\s]+((?:[a-z]{3,9}\.? \d{1,2}(?:st|nd|rd|th)?,? |"
                      r"\d{1,2}(?:st|nd|rd|th)? [a-z]{3,9}\.?,? )20\d\d|20\d\d-\d{1,2}-\d{1,2}\b)", vis)
        newest = parse_date(m.group(1)) if m else None
    if newest is None and review_platform:  # a live grid: its newest review was "about 18 hours ago"
        found = RELATIVE_DATE.findall(vis[:300000])[:200]
        if found:
            days = {"minute": 1 / 1440, "hour": 1 / 24, "day": 1, "week": 7}
            newest = as_of - timedelta(days=min((int(n) if n.isdigit() else 1) * days[u.lower()] for n, u in found))
    age_months = round((as_of - newest).days / 30.44, 1) if newest else None
    years = [int(y) for y in YEAR.findall(title)]
    title_year = max(years) if years else None

    pol = sig["policy"]
    cats = []

    def add(code, reason, beneficiary=None, weight=None):
        c = dict(pol[code])
        c.update({"code": code, "reason": reason, "beneficiary": beneficiary})
        if weight is not None:
            c["weight"] = weight
        cats.append(c)

    # A list or comparison page ranks products, and so does a results table that scores them.
    ranking = not own_lineup and (((is_list or is_comparison) and len(items) >= 3) or rank_source == "results table")
    # The vendor's own site under its own name (google.com for "Google Workspace") is not posing.
    own_name = owner and (brand_rx.get(owner) and brand_rx[owner].search(publisher_label)
                          or root_lbl in re.findall(r"[a-z0-9]+", owner.lower())
                          or root_lbl == re.sub(r"[^a-z0-9]", "", owner.lower()))
    posing = bool(owner) and ranking and self_rank is not None and not own_name
    where = "its own results table" if rank_source == "results table" else "its own ranking"
    if posing:
        add("V6", f"Site is owned by {owner} (per brands.json) but presents as '{publisher_label}', and ranks {owner} #{self_rank} of {len(ranked)}", owner)
    elif ranking and self_rank is not None:
        add("C1", f"'{publisher_label}' lists itself at #{self_rank} of {len(ranked)} in {where}", owner or publisher_label)
    # A vendor comparing rivals is interested only when it competes with them: it names itself among
    # the products compared, or writes about a single rival. A vendor of something else testing three
    # tools it doesn't sell is not a rival of any of them.
    competes = names_publisher(title_core) or self_rank is not None or len(rivals_in_title) <= 1
    rival = rivals_in_title[0] if owner and rivals_in_title and REVIEW_TITLE.search(title_core) else None
    if (is_comparison or rival) and vendor_site and not posing and competes:
        add("C2", (f"Page by a vendor ('{publisher_label}') about a rival, {rival}, named in its title" if rival and not is_comparison
                   else f"Comparison or alternatives page published by a vendor ('{publisher_label}')"), owner or publisher_label)
    first_brand = next((b for b, rx in brand_rx.items() if items and rx.search(items[0])), None)
    # A review or list that discloses commission is monetized even when its affiliate links load by script.
    affiliate = aff >= 2 or rel_sp >= 2 or (disclosure and (
        aff >= 1 or is_list or bool(table) or bool(re.search(sig["list_title_regex"], title_core, re.I))))
    if affiliate and (not owner or networks):  # a vendor's own site counts only with real affiliate networks
        parts = []
        if aff:
            parts.append(f"{aff} affiliate-style links" + (f" via {', '.join(sorted(networks))}" if networks else ""))
        if disclosure:
            parts.append(f"discloses affiliate links ('{disclosure[0]}')")
        if rel_sp:
            parts.append(f"{rel_sp} links marked rel=sponsored")
        detail = "; ".join(parts)
        detail = detail[0].upper() + detail[1:]
        add("C3", detail, first_brand, 0.6 if method else None)
    other_sponsor = [p for p in sponsored_phr if p != "paid placement"]
    slots = doc.get("sponsored_slots") or []

    def house_ad(name):
        """A review platform's ad for its own ad product, such as "G2 Advertising" on g2.com."""
        words = re.findall(r"[a-z0-9]+", name.lower())
        return bool(root_lbl) and any("".join(words[i:j]) == root_lbl
                                      for i in range(len(words)) for j in range(i + 1, min(len(words), i + 3) + 1))

    # On a review platform, a paid slot between the listings promotes the vendor it names.
    vendor_slots = list(dict.fromkeys(x for x in slots if x and not house_ad(x))) if review_platform else []
    if doc["sponsored_labels"] or other_sponsor or (paid_placement_disclosed and is_list):
        if doc["sponsored_labels"] or other_sponsor:
            why = "Marked as sponsored or partner content" + (f" ('{other_sponsor[0]}')" if other_sponsor else "")
        else:
            why = "Discloses that some placements may be paid"
        add("C4", why, owner)
    elif vendor_slots:
        who = next((b for x in vendor_slots for b, rx in brand_rx.items() if rx.match(x)), vendor_slots[0])
        add("C4", f"Sponsored slots between the listings for {', '.join(vendor_slots[:3])}. The organic listings "
            "around them aren't paid", who, pol["C9"]["weight"])
    if awards:
        add("C5", f"Award or badge programme with paid elements ('{awards[0]}')")
    if commissioned or reprint:
        who = commissioner.group(1) if commissioner else None
        add("C6", ("Analyst report reprint distributed by a vendor" if reprint and not commissioned else
                   f"Research commissioned or sponsored{' by ' + who if who else ''} ('{(commissioned or ['reprint'])[0]}')"), who or owner)
    if press[0] or len(press[1]) >= 2:
        add("C7", "Press release" + (" on a newswire" if press[0] else f" (markers: {', '.join(press[1][:2])})"), owner)
    if insider and not vendor_site:
        org = insider.group(1)
        # Only a brand from brands.json or a ranked item. An employer the page merely mentions is the agent's
        # call, and a byline can run into its buttons: "CTO at Gilzor Share on LinkedIn".
        if any(org.lower() in it.lower() for it in items) or any(rx.search(org) for rx in brand_rx.values()):
            add("C8", f"Author bio ties the writer to {org}, which the content covers", org)
    if incentive_hits:
        share = f"{incentive_hits} of about {review_markers}" if review_markers >= incentive_hits else str(incentive_hits)
        add("C9", f"{share} reviews on this page are labelled incentivized or vendor-invited", owner)
    elif review_platform:
        add("C9", "Review platform where vendors can invite reviews and buy placement"
            + (f"; {len(slots)} sponsored slot{'s' if len(slots) != 1 else ''} among the listings, not evidence"
               if slots else ""))

    if title_year and newest and title_year > newest.year:
        add("Q1", f"Title claims {title_year} but newest page date is {newest.date()} (possible year bump)")
    elif title_year and title_year > as_of.year:
        add("Q1", f"Title claims {title_year}, which is after the analysis date ({as_of.date()})")
    elif age_months is not None and age_months > stale_months:
        add("Q1", f"Last dated {newest.date()} ({age_months} months before analysis date)")
    # Q3 asks how products were ranked. "Attio review" and "what 258 reviews say" rank none.
    # A forum thread is a conversation, even when its title asks for the best tool.
    forum = host in ("reddit.com", "old.reddit.com", "news.ycombinator.com", "quora.com") or host.endswith(".reddit.com")
    ranks_products = not forum and ((is_list and bool(re.search(sig["list_title_regex"], re.sub(r"(?i)\breviews?\b", " ", title), re.I)))
                                    or is_comparison or rank_source == "results table")
    if ranks_products and not method:
        add("Q3", "Ranks or compares products without describing how they were evaluated")
    if (is_list or is_comparison) and newest is None and not forum:
        add("Q4", "No publication or update date found")
    rated = [(i, r) for i, r in enumerate(doc["item_ratings"]) if r is not None]
    if len(rated) >= 3 and rated[0][0] == 0:
        top = rated[0][1]
        best_below = max(r for i, r in rated[1:])
        if best_below - top >= 0.5:
            add("Q6", f"#1 entry is rated {top}/5 while lower-ranked entries reach {best_below}/5", first_brand)
    if prompt_url or ai_phr:
        add("Q7", "Prompt-shaped or AI-answer URL" if prompt_url else f"Page says it is AI-generated ('{ai_phr[0]}')",
            owner or (publisher_label if self_rank else None))

    page_type = ("press_release" if any(c["code"] == "C7" for c in cats) else
                 "research" if any(c["code"] == "C6" for c in cats) else
                 "reviews" if review_markers >= 3 else
                 "comparison" if is_comparison else "list_article" if is_list else "other")
    out = {
        "target": url, "mode": doc["mode"], "domain": host, "title": title[:200], "page_type": page_type,
        "publisher": {"label": publisher_label, "owner_per_brands_json": owner, "vendor_site": vendor_site},
        "list": {"items": items[:15], "size": len(items), "source": doc["list_source"], "self_rank": self_rank,
                 "self_rank_source": rank_source if self_rank else None, "table_items": table[:15],
                 "ratings": doc["item_ratings"][:15]},
        "dates": {"published": str(pub.date()) if pub else None, "modified": str(mod.date()) if mod else None,
                  "newest": str(newest.date()) if newest else None, "age_months": age_months, "title_year": title_year},
        "signals": {"affiliate_links": aff, "affiliate_networks": sorted(networks), "rel_sponsored": rel_sp,
                    "disclosure": disclosure[:3], "sponsored_markers": doc["sponsored_labels"] + len(sponsored_phr),
                    "sponsored_slots": len(slots),
                    "commissioned": commissioned[:3], "analyst_reprint": reprint, "press_markers": press[1][:3],
                    "vendor_ctas": ctas[:4], "methodology": method[:3], "incentivized_reviews": incentive_hits,
                    "insider_author": insider.group(0)[:120] if insider else None, "prompt_shaped_url": prompt_url},
        "categories": cats,
        "_shingles": shingles(vis),
        "_vis_len": len(vis.split()),
    }
    if doc["mode"] == "text":
        out["limits"] = "Text mode: CSS sponsored labels and link rel attributes were not available."
    if extra:
        out.update(extra)
    return out


def finalize(pages, sig):
    """Cross-page checks (templated clusters, duplicates), class and weight."""
    pol = sig["policy"]
    for i, a in enumerate(pages):
        for b in pages[i + 1:]:
            if a.get("error") or b.get("error") or a["_vis_len"] < 80 or b["_vis_len"] < 80:
                continue
            sim = jaccard(a["_shingles"], b["_shingles"])
            if a["domain"] and a["domain"] == b["domain"] and 0.5 <= sim < 0.9:
                for p, other in ((a, b), (b, a)):
                    if not any(c["code"] == "Q2" for c in p["categories"]):
                        c = dict(pol["Q2"]); c.update({"code": "Q2", "beneficiary": None,
                                                      "reason": f"{sim:.0%} text overlap with {other['target']} on the same site"})
                        p["categories"].append(c)
            elif sim >= 0.8:
                if not any(c["code"] == "Q5" for c in b["categories"]):
                    c = dict(pol["Q5"]); c.update({"code": "Q5", "beneficiary": None,
                                                  "reason": f"{sim:.0%} identical to {a['target']}"})
                    b["categories"].append(c)
    for p in pages:
        if p.get("error"):
            continue
        p.pop("_shingles", None)
        p.pop("_vis_len", None)
        classes = {c["class"] for c in p["categories"]}
        p["class"] = ("manipulation" if "manipulation" in classes else "conflicted" if "conflicted" in classes
                      else "low_signal" if "low_signal" in classes else "clean")
        c_w = [c["weight"] for c in p["categories"] if c["class"] in ("conflicted", "manipulation")]
        q_w = [c["weight"] for c in p["categories"] if c["class"] == "low_signal"]
        w = min(c_w) if c_w else 1.0
        for q in q_w:
            w *= q
        p["evidence_weight"] = round(w, 2)
    return pages


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", action="append", default=[])
    ap.add_argument("--urls-file")
    ap.add_argument("--file", action="append", default=[], help="Local HTML file (pair with --source-url)")
    ap.add_argument("--text-file", action="append", default=[],
                    help="Text or Markdown returned by an agent's fetch tool (source URL read from its metadata, "
                         "a first line 'Source: URL', or --source-url)")
    ap.add_argument("--source-url", action="append", default=[],
                    help="Original URL for each --file, then each --text-file, in order")
    ap.add_argument("--brands", help="brands.json; owned domains enable vendor and posing-as-independent checks")
    ap.add_argument("--as-of", help="Analysis date YYYY-MM-DD (default today)")
    ap.add_argument("--stale-months", type=float, default=18.0)
    ap.add_argument("--delay", type=float, default=0.5)
    ap.add_argument("--user-agent", default=DEFAULT_BROWSER_UA)
    ap.add_argument("--evidence-dir")
    args = ap.parse_args()

    sig = load_json_asset("conflict_signals.json")
    by_domain, brand_rx = load_brand_index(args.brands)
    as_of = (datetime.strptime(args.as_of, "%Y-%m-%d").replace(tzinfo=timezone.utc) if args.as_of
             else datetime.now(timezone.utc))
    urls = list(args.url) + (read_lines(args.urls_file) if args.urls_file else [])
    if not urls and not args.file and not args.text_file:
        fail("Provide --url, --urls-file, --file or --text-file")

    src_urls = list(args.source_url)
    pages = []
    for u in urls:
        src = load_source(url=u, user_agent=args.user_agent, evidence_dir=args.evidence_dir)
        if src.get("error"):
            pages.append({"target": u, "error": src["error"],
                          "hint": "If this environment cannot fetch pages, fetch them with your own tool and use --text-file."})
        else:
            pages.append(categorize(doc_from_html(src, sig, brand_rx), sig, by_domain, brand_rx, as_of, args.stale_months,
                                    {"sha256": src.get("sha256"), "status": src.get("status")}))
        time.sleep(args.delay)
    for f in args.file:
        src = load_source(path=f)
        if src_urls:
            src["source_url"] = src_urls.pop(0)
        doc = doc_from_html(src, sig, brand_rx)
        if not doc["url"].startswith("http"):
            doc["url"] = f
        pages.append(categorize(doc, sig, by_domain, brand_rx, as_of, args.stale_months, {"sha256": src.get("sha256")}))
    for f in args.text_file:
        with open(f, "r", encoding="utf-8-sig", errors="replace") as fh:
            raw = fh.read()
        doc = doc_from_text(raw, src_urls.pop(0) if src_urls else None, sig, brand_rx)
        if not doc["url"]:
            doc["url"] = f
        pages.append(categorize(doc, sig, by_domain, brand_rx, as_of, args.stale_months, {"file": f}))
    emit(report(finalize(pages, sig), as_of))


def report(pages, as_of):
    ok = [p for p in pages if not p.get("error")]
    by_code = {}
    for p in ok:
        for c in p["categories"]:
            by_code.setdefault(c["code"], {"name": c["name"], "class": c["class"], "pages": 0})["pages"] += 1
    lists = [p for p in ok if p["list"]["size"] >= 3 and p["page_type"] in ("list_article", "comparison")]
    return {"tool": "classify_sources", "classified_at": now_iso(), "as_of": as_of.strftime("%Y-%m-%d"),
            "pages": len(pages), "modes": sorted({p.get("mode", "error") for p in pages}),
            "class_counts": {k: sum(1 for p in ok if p["class"] == k) for k in ("manipulation", "conflicted", "low_signal", "clean")},
            "category_counts": dict(sorted(by_code.items())),
            "list_articles": len(lists),
            "self_ranking_lists": sum(1 for p in ok if any(c["code"] in ("C1", "V6") for c in p["categories"])),
            "self_ranked_first": sum(1 for p in ok if p["list"]["self_rank"] == 1),
            "results": pages}


if __name__ == "__main__":
    main()
