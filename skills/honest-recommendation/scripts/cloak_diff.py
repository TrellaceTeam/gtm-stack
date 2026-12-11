#!/usr/bin/env python3
"""Detect AI-targeted cloaking: pages that show AI crawlers different content
than humans see (SPLX research, Oct 2025).

Method:
  1. Fetch the page twice with a normal browser user agent to measure the
     natural noise floor (rotating ads, timestamps, A/B tests).
  2. Fetch with each AI crawler user agent from assets/user_agents.json.
  3. Compare visible text using 5-word shingle Jaccard similarity, status
     codes, redirects, titles and length. Flag a variant only when its
     divergence clearly exceeds the noise floor.
  4. Show the sentences that only the AI variant sees, classified for
     manipulation patterns.

Limit: cloaking keyed on verified crawler IP ranges or JS fingerprints will not
be triggered by a spoofed user agent. A clean result here is "not detected by
UA", not "not cloaked".

screen.py runs this check on the first pages it screens. Run it alone for one
more page.

Usage:
  python cloak_diff.py --url https://example.com/pricing
  python cloak_diff.py --url https://example.com --agents GPTBot,PerplexityBot --evidence-dir ev/
Output: JSON on stdout, or in --out.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import (classify_text, compute_hidden, emit, fail, fetch,  # noqa: E402
                     jaccard, load_json_asset, now_iso, parse_html, shingles,
                     visible_text)


def page_profile(res: dict) -> dict:
    html = res.get("text", "") or ""
    root, _ = parse_html(html)
    hidden = compute_hidden(root)
    text = visible_text(root, hidden)
    title = ""
    for node in root.iter():
        if node.tag == "title":
            title = re.sub(r"\s+", " ", node.text()).strip()
            break
    return {"status": res.get("status"), "final_url": res.get("final_url"), "error": res.get("error"),
            "bytes": res.get("bytes"), "sha256": res.get("sha256"), "title": title,
            "words": len(text.split()), "text": text, "shingles": shingles(text)}


def sentences(text: str):
    parts = re.split(r"(?<=[.!?])\s+|\s{2,}", text)
    return {re.sub(r"\s+", " ", p).strip() for p in parts if len(p.split()) >= 5}


def select_agents(names: str | None = None, all_agents: bool = False):
    """Return (agents, baseline user agent) from assets/user_agents.json."""
    cfg = load_json_asset("user_agents.json")
    agents = cfg["agents"]
    if names:
        wanted = {a.strip().lower() for a in names.split(",")}
        agents = [a for a in agents if a["name"].lower() in wanted]
        if not agents:
            fail("No matching agents. Names: " + ", ".join(a["name"] for a in cfg["agents"]))
    elif not all_agents:
        agents = [a for a in agents if a.get("default")]
    return agents, cfg["baseline"]["ua"]


def check_url(url: str, agents, base_ua: str, margin: float = 0.10, delay: float = 1.0, evidence_dir=None,
              timeout: int = 25, budget: float | None = None) -> dict:
    """Compare what browsers and AI crawlers receive from one URL.

    With a budget in seconds, agents still unchecked when it runs out are
    listed in "skipped_agents" rather than fetched.
    """
    started = time.monotonic()
    b1 = page_profile(fetch(url, user_agent=base_ua, evidence_dir=evidence_dir, timeout=timeout))
    if b1["error"]:
        return {"tool": "cloak_diff", "checked_at": now_iso(), "url": url, "error": f"Baseline fetch failed: {b1['error']}"}
    time.sleep(delay)
    b2 = page_profile(fetch(url, user_agent=base_ua, timeout=timeout))
    noise_sim = jaccard(b1["shingles"], b2["shingles"])
    threshold = max(0.0, noise_sim - margin)
    base_sents = sentences(b1["text"]) | sentences(b2["text"])

    variants, skipped = [], []
    for a in agents:
        if budget is not None and time.monotonic() - started > budget:
            skipped.append(a["name"])
            continue
        time.sleep(delay)
        v = page_profile(fetch(url, user_agent=a["ua"], evidence_dir=evidence_dir, timeout=timeout))
        sim = jaccard(b1["shingles"], v["shingles"]) if not v["error"] else None
        only_ai = sorted(sentences(v["text"]) - base_sents, key=len, reverse=True)[:25] if not v["error"] else []
        only_human = sorted(base_sents - sentences(v["text"]), key=len, reverse=True)[:10] if not v["error"] else []
        flagged_sents = []
        for s in only_ai:
            labels = classify_text(s)
            if labels:
                flagged_sents.append({"sentence": s[:400], "labels": sorted(labels)})
        reasons = []
        if v["error"]:
            reasons.append(f"fetch error: {v['error']}")
        else:
            if v["status"] != b1["status"]:
                reasons.append(f"status {v['status']} vs browser {b1['status']}")
            if v["final_url"] and b1["final_url"] and v["final_url"].rstrip("/") != b1["final_url"].rstrip("/"):
                reasons.append(f"redirected to {v['final_url']}")
            if v["title"] != b1["title"]:
                reasons.append("different <title>")
            if sim is not None and sim < threshold:
                reasons.append(f"content similarity {sim:.2f} below noise floor {noise_sim:.2f} minus margin")
            if b1["words"] and v["words"] and abs(v["words"] - b1["words"]) / b1["words"] > 0.3:
                reasons.append(f"word count {v['words']} vs {b1['words']}")
        if v["error"] or (v["status"] and v["status"] >= 400 and b1["status"] == 200):
            verdict = "blocked_or_error"  # blocking AI bots is common and legitimate; not cloaking by itself
        elif flagged_sents and (sim is None or sim < threshold or len(only_ai) >= 3):
            verdict = "suspicious_cloaking"
        elif b1["words"] < 15:
            verdict = "no_baseline"  # the browser copy has no readable text to compare against
        elif reasons and sim is not None and sim < threshold:
            verdict = "differs"
        else:
            verdict = "consistent"
        variants.append({"agent": a["name"], "operator": a["operator"], "status": v["status"],
                         "final_url": v["final_url"], "title": v["title"], "words": v["words"],
                         "sha256": v["sha256"], "similarity_to_browser": None if sim is None else round(sim, 3),
                         "verdict": verdict, "reasons": reasons,
                         "only_in_ai_variant_flagged": flagged_sents,
                         "only_in_ai_variant_sample": [s[:300] for s in only_ai[:8]],
                         "missing_from_ai_variant_sample": [s[:300] for s in only_human[:5]]})

    worst = "consistent"
    for order in ("suspicious_cloaking", "differs", "blocked_or_error", "no_baseline"):
        if any(v["verdict"] == order for v in variants):
            worst = order
            break
    return {"tool": "cloak_diff", "checked_at": now_iso(), "url": url,
            "baseline": {"status": b1["status"], "final_url": b1["final_url"], "title": b1["title"],
                         "words": b1["words"], "sha256": b1["sha256"], "noise_floor_similarity": round(noise_sim, 3)},
            "overall": worst,
            "interpretation": {
                "suspicious_cloaking": "AI crawlers receive extra or different text with manipulation patterns. Exclude the page and keep the evidence.",
                "differs": "AI crawlers receive materially different content. Review the samples. It could be a bot-specific template rather than manipulation.",
                "blocked_or_error": "Some AI crawlers are blocked or erroring. Blocking is a legitimate choice and not cloaking on its own.",
                "no_baseline": "The browser copy has no readable text, likely a page built in JavaScript, so there was nothing to compare. Not checked.",
                "consistent": "No UA-based cloaking detected. IP-verified cloaking is still possible."}[worst],
            "variants": variants,
            "skipped_agents": skipped}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", required=True)
    ap.add_argument("--agents", help="Comma-separated agent names (default: those marked default in assets/user_agents.json)")
    ap.add_argument("--all-agents", action="store_true")
    ap.add_argument("--margin", type=float, default=0.10,
                    help="Flag when similarity is this far below the baseline noise floor (default 0.10)")
    ap.add_argument("--delay", type=float, default=1.0, help="Seconds between requests")
    ap.add_argument("--evidence-dir")
    ap.add_argument("--out", help="Write the JSON result here instead of stdout")
    args = ap.parse_args()

    agents, base_ua = select_agents(args.agents, args.all_agents)
    result = check_url(args.url, agents, base_ua, args.margin, args.delay, args.evidence_dir)
    if result.get("error"):
        fail(result["error"])
    emit(result, args.out)


if __name__ == "__main__":
    main()
