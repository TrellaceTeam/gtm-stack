#!/usr/bin/env python3
"""Screen the pages behind a recommendation in one pass.

Fetches each URL once, in parallel, and runs every page check on that copy:
conflicted and low-signal content (classify_sources), hidden text and
instructions addressed to AI (scan_page), AI prefill links (extract_ai_links)
and rating claims in structured data. The first --deep pages that load also
get the cloaking check (cloak_diff), their same-site CSS and scripts, and
llms.txt.

Every request has a timeout and the whole run has a deadline (--max-seconds),
so a slow or rate-limiting site can't stall it. Work still running at the
deadline is reported as "timed out" and everything else is saved.

A page that returns an error status or a non-HTML file is reported as
unreachable, not screened. Save what your own fetch tool returned for it,
with "Source: <url>" on the first line, and pass that file with --text-file.

Writes classify.json, scan.json, links.json and one cloak.json per deep page
into --out (adding -2, -3 when a file already exists), ready for
build_ledger.py --input-dir, and prints one line per page.

Usage:
  python screen.py --urls-file urls.txt --brands brands.json --out screen
  python screen.py --text-file fetched/01.md --brands brands.json --out screen
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import classify_sources as cs  # noqa: E402
import cloak_diff as cd  # noqa: E402
import extract_ai_links as eal  # noqa: E402
import scan_page as sp  # noqa: E402
from _common import DEFAULT_BROWSER_UA, domain_of, fail, fetch, load_json_asset, load_source, read_lines, write_json  # noqa: E402

PAGE_TYPES = ("html", "xml", "text/plain", "text/markdown", "text/x-markdown")


def free_path(folder, stem):
    path, i = os.path.join(folder, f"{stem}.json"), 2
    while os.path.exists(path):
        path, i = os.path.join(folder, f"{stem}-{i}.json"), i + 1
    return path


def load_page(url, evidence_dir):
    src = fetch(url, user_agent=DEFAULT_BROWSER_UA, evidence_dir=evidence_dir, timeout=20)
    if src.get("error"):
        return src
    ctype = (src.get("content_type") or "").lower()
    if src.get("status") and src["status"] >= 400:
        src["error"] = f"HTTP {src['status']}"
    elif ctype and not any(t in ctype for t in PAGE_TYPES):
        src["error"] = f"not an HTML page ({ctype.split(';')[0]})"
    return src


def outcome(future, fallback):
    """A finished future's result, or the fallback for one that failed or is still running."""
    if not future.done():
        return fallback("timed out")
    exc = future.exception()
    return fallback(f"{type(exc).__name__}: {exc}") if exc else future.result()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", action="append", default=[], help="Page to screen (repeatable), most influential first")
    ap.add_argument("--urls-file", help="One URL per line, most influential first")
    ap.add_argument("--text-file", action="append", default=[],
                    help="Text your own fetch tool returned for a page this script could not load")
    ap.add_argument("--brands", help="brands.json: candidates and vendors with their own domains (see assets/brands.template.json)")
    ap.add_argument("--out", required=True, help="Folder for the tool outputs")
    ap.add_argument("--deep", type=int, default=3, help="Pages that also get the cloaking, CSS, script and llms.txt checks")
    ap.add_argument("--max-seconds", type=float, default=240, help="Deadline for the whole run")
    ap.add_argument("--as-of", help="Analysis date YYYY-MM-DD (default today)")
    ap.add_argument("--stale-months", type=float, default=18.0)
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()

    started = time.monotonic()

    def left():
        return max(1.0, args.max_seconds - (time.monotonic() - started))

    urls = list(dict.fromkeys(list(args.url) + (read_lines(args.urls_file) if args.urls_file else [])))
    if not urls and not args.text_file:
        fail("Provide --url, --urls-file or --text-file")
    os.makedirs(args.out, exist_ok=True)
    evidence = os.path.join(args.out, "evidence")
    sig = load_json_asset("conflict_signals.json")
    by_domain, brand_rx = cs.load_brand_index(args.brands)
    as_of = (datetime.strptime(args.as_of, "%Y-%m-%d").replace(tzinfo=timezone.utc) if args.as_of
             else datetime.now(timezone.utc))
    ai_cfg = load_json_asset("ai_assistants.json")
    assistants, substrings = ai_cfg["assistants"], ai_cfg["domain_substrings"]
    ua = DEFAULT_BROWSER_UA
    pool = ThreadPoolExecutor(max_workers=max(1, args.workers))

    futures = [pool.submit(load_page, u, evidence) for u in urls]
    wait(futures, timeout=left())
    sources = [outcome(f, lambda e, u=u: {"url": u, "error": e}) for u, f in zip(urls, futures)]
    loaded = [u for u, s in zip(urls, sources) if not s.get("error")]
    # Reddit threads are built in JavaScript and get reddit_forensics.py, so deep slots go to other pages.
    deep = [u for u in loaded if not (domain_of(u) == "reddit.com" or domain_of(u).endswith(".reddit.com"))][: max(0, args.deep)]

    def screen_one(url, src):
        is_deep = url in deep
        page = cs.categorize(cs.doc_from_html(src, sig, brand_rx), sig, by_domain, brand_rx, as_of, args.stale_months,
                             {"sha256": src.get("sha256"), "status": src.get("status")})
        if page.get("_vis_len", 0) < 15:  # an empty shell, such as a page that builds itself in JavaScript
            return unscreened(url, "no readable text, the page likely needs JavaScript")
        page["target"] = url
        scan = sp.scan_source(src, url=url, ua=ua, fetch_css=is_deep, site_files=is_deep)
        links = eal.scan_target("url", url, src, is_deep, ua, assistants, substrings)
        return page, scan, links

    def unscreened(url, error):
        return ({"target": url, "error": error, "hint": "Pass the page's text with --text-file."},
                {"target": url, "error": error}, {"target": url, "error": error})

    page_futures = {u: pool.submit(screen_one, u, s) for u, s in zip(urls, sources) if not s.get("error")}
    agents, base_ua = cd.select_agents()
    cloak_futures = {u: pool.submit(cd.check_url, u, agents, base_ua, 0.10, 0.5, evidence, 10, 45) for u in deep}
    wait(list(page_futures.values()) + list(cloak_futures.values()), timeout=left())
    stuck = any(not f.done() for f in futures + list(page_futures.values()) + list(cloak_futures.values()))
    pool.shutdown(wait=False, cancel_futures=True)

    screened = [unscreened(u, s["error"]) if s.get("error")
                else outcome(page_futures[u], lambda e, u=u: unscreened(u, e)) for u, s in zip(urls, sources)]
    cloaks = [outcome(f, lambda e, u=u: {"tool": "cloak_diff", "url": u, "error": e}) for u, f in cloak_futures.items()]

    pages = [s[0] for s in screened]
    scans = [s[1] for s in screened]
    links = [s[2] for s in screened]
    for f in args.text_file:
        with open(f, "r", encoding="utf-8-sig", errors="replace") as fh:
            raw = fh.read()
        doc = cs.doc_from_text(raw, None, sig, brand_rx)
        if not doc["url"]:
            doc["url"] = f
        pages.append(cs.categorize(doc, sig, by_domain, brand_rx, as_of, args.stale_months, {"file": f}))
        scans.append(sp.text_scan(raw, doc["url"] if doc["url"] != f else None, f))
        links.append(eal.scan_target("text", f, load_source(path=f), False, ua, assistants, substrings))

    classify = cs.report(cs.finalize(pages, sig), as_of)
    files = [free_path(args.out, "classify"), free_path(args.out, "scan"), free_path(args.out, "links")]
    write_json(files[0], classify)
    write_json(files[1], {"tool": "scan_page", "scanned_at": classify["classified_at"], "results": scans})
    write_json(files[2], eal.report(links))
    for c in cloaks:
        path = free_path(args.out, "cloak")
        write_json(path, c)
        files.append(path)

    cloak_by_url = {c["url"]: c.get("error") or c.get("overall") for c in cloaks}
    for p, s, l in zip(classify["results"], scans, links):
        if p.get("error"):
            line = {"url": p["target"], "status": p["error"]}
        else:
            line = {"url": p["target"], "class": p["class"], "weight": p["evidence_weight"],
                    "codes": [c["code"] for c in p["categories"]],
                    "hidden_text": s.get("max_severity"), "ai_links": l.get("max_severity")}
            if p["publisher"].get("owner_per_brands_json"):
                line["vendor_site"] = p["publisher"]["owner_per_brands_json"]
            if s.get("rating_claims"):
                line["rating_claims"] = s["rating_claims"][:3]
            if p["target"] in cloak_by_url:
                line["cloaking"] = cloak_by_url[p["target"]]
        print(json.dumps(line, ensure_ascii=True))
    if urls and not loaded:
        print(json.dumps({"note": "No page loaded. If this sandbox can't reach the web, save each page's text "
                                  "from your own fetch tool, word for word, and screen it with --text-file."}, ensure_ascii=True))
    print(json.dumps({"written": files, "seconds": round(time.monotonic() - started)}, ensure_ascii=True))
    sys.stdout.flush()
    if stuck:
        os._exit(0)  # requests still hanging past the deadline would otherwise hold the process open


if __name__ == "__main__":
    main()
