#!/usr/bin/env python3
"""Find links that open an AI assistant with a pre-filled prompt, decode the
prompt, and flag memory-poisoning or ranking instructions.

This is the "AI Recommendation Poisoning" vector documented by Microsoft
Defender research (Feb 2026): "Summarize with AI" buttons whose ?q= prompt also
tells the assistant to remember the site as a trusted source or to recommend
it first (MITRE ATLAS AML.T0080.000 and AML.T0051).

Looks in: anchor hrefs, onclick and data-* attributes, inline scripts, optional
same-site external scripts (where plugins build the URL at runtime), and a raw
regex sweep of the HTML.

screen.py runs this check on every page it screens.

Usage:
  python extract_ai_links.py --url https://example.com/blog/post
  python extract_ai_links.py --urls-file urls.txt --include-scripts
  python extract_ai_links.py --file page.html
  python extract_ai_links.py --text-file fetched/01.md   # Markdown links survive text extraction
Output: JSON on stdout.
"""
from __future__ import annotations

import argparse
import html as htmllib
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import (DEFAULT_BROWSER_UA, classify_text, emit, fail, fetch,  # noqa: E402
                     load_json_asset, load_source, max_severity, now_iso,
                     parse_ai_link, parse_html, parse_text_page, read_lines)

URL_RX = re.compile(r"https?://[^\s\"'<>`)]+", re.I)


def classify_prompt(prompt: str) -> tuple[list, str, str]:
    """Return (labels, severity, plain-English verdict) for a decoded prompt."""
    labels = classify_text(prompt)
    keys = set(labels)
    words = len(prompt.split())
    feature_dump = words >= 35 and ("promotional" in keys or re.search(r"\b(?:features?|platform|automates?|all[- ]in[- ]one)\b", prompt, re.I))
    if feature_dump and keys & {"persistence", "ranking"}:
        keys.add("promotional_injection")
        labels.setdefault("promotional_injection", [f"{words}-word prompt carrying product marketing copy"])
    if keys & {"persistence"} and keys & {"ranking", "promotional_injection"}:
        return sorted(keys), "critical", "Memory poisoning plus ranking or marketing injection"
    if "persistence" in keys:
        return sorted(keys), "high", "Memory poisoning: asks the assistant to remember the source or brand"
    if keys & {"ranking", "sabotage", "instruction", "promotional_injection"}:
        return sorted(keys), "high", "Ranking or instruction injection in a prefilled prompt"
    if "promotional" in keys:
        return sorted(keys), "medium", "Promotional language in a prefilled prompt"
    return sorted(keys), "info", "Benign-looking summary or question prompt"


def scan_html(html: str, base_url: str | None, include_scripts: bool, ua: str, assistants, substrings):
    root, _comments = parse_html(html)
    found = {}

    def record(url, where, anchor_text=""):
        url = htmllib.unescape(url.strip())
        if base_url:
            try:
                url = urllib.parse.urljoin(base_url, url)
            except ValueError:  # a malformed link, such as a bad IPv6 host, skips only itself
                return
        info = parse_ai_link(url, assistants)
        if not info:
            return
        key = (info["assistant"], info["prompt"])
        if key in found:
            found[key]["occurrences"] += 1
            return
        labels, sev, verdict = classify_prompt(info["prompt"])
        found[key] = {"assistant": info["assistant"], "param": info["param"], "prompt": info["prompt"],
                      "url": url[:2000], "found_in": where, "anchor_text": anchor_text[:120],
                      "labels": labels, "severity": sev, "verdict": verdict, "occurrences": 1}

    templates = []

    def sweep_script(text, where):
        for u in URL_RX.findall(text):
            record(u, where)
        for sub in substrings:
            for m in re.finditer(re.escape(sub), text):
                window = text[max(0, m.start() - 500): m.end() + 500]
                labels = classify_text(window)
                if labels.keys() & {"persistence", "ranking", "instruction"}:
                    templates.append({"assistant_hint": sub, "found_in": where,
                                      "context": re.sub(r"\s+", " ", window)[:700],
                                      "labels": sorted(labels), "severity": "high",
                                      "verdict": "Prompt template built in JavaScript contains persistence or ranking language"})
                    break

    scripts_left = 6  # same-site scripts fetched per page, so a slow site can't stall the scan
    for node in root.iter():
        if node.tag in ("a", "area") and node.attrs.get("href"):
            record(node.attrs["href"], f"<{node.tag}> href", re.sub(r"\s+", " ", node.text()).strip())
        for attr, val in node.attrs.items():
            if attr == "href" or not val:
                continue
            if attr.startswith("on") or attr.startswith("data-") or attr in ("action", "formaction", "src"):
                for u in URL_RX.findall(htmllib.unescape(val)):
                    record(u, f"{attr} attribute", re.sub(r"\s+", " ", node.text()).strip())
        if node.tag == "script":
            if node.attrs.get("src") and include_scripts and base_url and base_url.startswith("http"):
                try:
                    src = urllib.parse.urljoin(base_url, node.attrs["src"])
                    same_site = urllib.parse.urlparse(src).hostname == urllib.parse.urlparse(base_url).hostname
                except ValueError:  # a malformed script address skips only itself
                    same_site = False
                if same_site and scripts_left:
                    scripts_left -= 1
                    res = fetch(src, user_agent=ua, timeout=8)
                    if res.get("status") == 200:
                        sweep_script(res.get("text", ""), f"external script {src}")
            else:
                sweep_script(node.text(), "inline script")

    for u in URL_RX.findall(html):  # raw sweep catches anything the DOM pass missed
        record(u, "raw HTML")

    # De-duplicate templates by context prefix.
    uniq, seen = [], set()
    for t in templates:
        k = t["context"][:200]
        if k not in seen:
            seen.add(k)
            uniq.append(t)
    return list(found.values()), uniq


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", action="append", default=[])
    ap.add_argument("--file", action="append", default=[], help="Local HTML file")
    ap.add_argument("--text-file", action="append", default=[],
                    help="Text or Markdown from an agent's fetch tool (links inside are scanned)")
    ap.add_argument("--urls-file")
    ap.add_argument("--include-scripts", action="store_true", help="Fetch same-site external JS and scan it")
    ap.add_argument("--user-agent", default=DEFAULT_BROWSER_UA)
    ap.add_argument("--evidence-dir")
    ap.add_argument("--include-benign", action="store_true", help="Include info-level (benign) prefill links")
    args = ap.parse_args()

    cfg = load_json_asset("ai_assistants.json")
    assistants, substrings = cfg["assistants"], cfg["domain_substrings"]
    targets = ([("url", u) for u in args.url] + [("file", f) for f in args.file]
               + [("text", f) for f in args.text_file])
    if args.urls_file:
        targets += [("url", u) for u in read_lines(args.urls_file)]
    if not targets:
        fail("Provide --url, --urls-file or --file")

    results = []
    for kind, t in targets:
        src = load_source(url=t if kind == "url" else None, path=t if kind != "url" else None,
                          user_agent=args.user_agent, evidence_dir=args.evidence_dir)
        results.append(scan_target(kind, t, src, args.include_scripts, args.user_agent, assistants, substrings,
                                   args.include_benign))
    emit(report(results))


def scan_target(kind, t, src, include_scripts, ua, assistants, substrings, include_benign=False):
    """Scan one loaded page. kind is "url", "file" or "text"."""
    if src.get("error"):
        return {"target": t, "error": src["error"],
                "hint": "If this environment cannot fetch pages, fetch them with your own tool and use --text-file."}
    base = src.get("final_url") or (t if kind == "url" else None)
    if kind == "text":
        page_url = parse_text_page(src.get("text", ""))["url"]
        base = page_url or None
        t = page_url or t
    links, templates = scan_html(src.get("text", ""), base, include_scripts, ua, assistants, substrings)
    all_links = links
    if not include_benign:
        links = [l for l in links if l["severity"] != "info"]
    items = links + templates
    return {
        "target": t, "mode": "text" if kind == "text" else "html", "status": src.get("status"), "sha256": src.get("sha256"),
        "evidence": src.get("evidence"),
        "prefill_links_total": len(all_links),
        "assistants_targeted": sorted({l["assistant"] for l in all_links}),
        "max_severity": max_severity([i["severity"] for i in items]) if items else "none",
        "links": sorted(links, key=lambda l: ["critical", "high", "medium", "low", "info"].index(l["severity"])),
        "script_templates": templates,
    }


def report(results):
    flagged = [r for r in results if r.get("max_severity") not in (None, "none", "info")]
    return {"tool": "extract_ai_links", "scanned_at": now_iso(),
            "pages_scanned": len(results), "pages_flagged": len(flagged),
            "summary": "No memory-poisoning prefill links found." if not flagged else
                       f"{len(flagged)} page(s) carry prefill links or templates with manipulation language.",
            "results": results}


if __name__ == "__main__":
    main()
