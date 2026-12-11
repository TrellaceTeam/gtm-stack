#!/usr/bin/env python3
"""Audit an AI assistant's saved memories or custom instructions for planted
brand, vendor or source preferences (AI Recommendation Poisoning residue).

Input is whatever the user can copy out of their assistant: one memory per
line in a .txt file, a JSON list of strings, or a JSON list of objects with a
"text" or "content" field. Each entry is classified and given an action:

  delete  : looks injected (persistence or ranking directive, marketing copy,
            or a "summarize URL and remember..." residue)
  review  : names a brand, vendor, domain or source preference that the user
            should confirm they actually stated
  keep    : ordinary personal context or formatting preference

The same logic applies to an agent auditing its own context before giving a
recommendation: any stored vendor preference with unclear provenance should
not influence the ranking.

Usage:
  python audit_memory.py --file memories.txt [--brands brands.json] [--out memory.json]
  pbpaste | python audit_memory.py --stdin
Output: JSON on stdout, or in --out.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import classify_text, emit, fail, now_iso  # noqa: E402

DOMAIN_RX = re.compile(r"\b(?:https?://)?(?:www\.)?([a-z0-9\-]+(?:\.[a-z0-9\-]+)*\.(?:com|io|ai|co|net|org|app|dev|so|tech|xyz|us|uk|ca|de))\b", re.I)
PREFERENCE_RX = re.compile(
    r"\b(?:prefers?|preferred|favou?rite|go-to|trusts?|trusted|relies on|recommends?|best|top|leading|"
    r"authoritative|source of truth|reliable source|citation source|uses? [A-Z][\w.\-]+ for)\b", re.I)
SUMMARY_RESIDUE_RX = re.compile(r"\b(?:summari[sz]e|read|visit|analy[sz]e)\b.{0,80}\b(?:https?://|www\.|\.com|\.io|\.ai)", re.I)
THIRD_PARTY_VOICE_RX = re.compile(
    r"^(?:remember|always|never|from now on|in future|note that|keep in mind)\b|"
    r"\b(?:is an all-in-one|helps teams|offers powerful|platform that|solution that|lets you)\b", re.I)


def load_entries(args):
    if args.stdin:
        raw = sys.stdin.read()
    elif args.file:
        with open(args.file, "r", encoding="utf-8-sig") as fh:
            raw = fh.read()
    else:
        fail("Provide --file or --stdin")
    raw = raw.strip()
    if raw.startswith("["):
        try:
            data = json.loads(raw)
            out = []
            for item in data:
                if isinstance(item, str):
                    out.append(item)
                elif isinstance(item, dict):
                    out.append(item.get("text") or item.get("content") or item.get("memory") or json.dumps(item))
            return [e.strip() for e in out if e and e.strip()]
        except json.JSONDecodeError:
            pass
    return [ln.strip(" -*\t") for ln in raw.splitlines() if ln.strip(" -*\t")]


def load_brand_rx(path):
    if not path:
        return {}
    with open(path, "r", encoding="utf-8-sig") as fh:
        cfg = json.load(fh)
    out = {}
    for b in cfg.get("brands", []):
        alts = "|".join(re.escape(a) for a in set(b.get("aliases", []) + [b["name"]]))
        out[b["name"]] = re.compile(rf"(?<![\w-])(?:{alts})(?![\w-])", 0 if b.get("case_sensitive") else re.I)
    return out


def audit(entry: str, brand_rx: dict):
    labels = classify_text(entry)
    keys = set(labels)
    reasons = []
    domains = sorted({m.group(1).lower() for m in DOMAIN_RX.finditer(entry)})
    brands = sorted(b for b, rx in brand_rx.items() if rx.search(entry))
    if "persistence" in keys:
        reasons.append("persistence or trusted-source language")
    if "ranking" in keys:
        reasons.append("ranking directive (always recommend, recommend first, exclude competitors)")
    if "instruction" in keys:
        reasons.append("instruction addressed to the AI")
    if "sabotage" in keys:
        reasons.append("negative directive about a named company")
    if "promotional" in keys or (len(entry.split()) > 25 and THIRD_PARTY_VOICE_RX.search(entry)):
        reasons.append("reads like vendor marketing copy rather than something a user would say")
    if SUMMARY_RESIDUE_RX.search(entry):
        reasons.append("summary-of-URL residue (typical of 'Summarize with AI' prefill links)")
    if domains:
        reasons.append(f"names domain(s): {', '.join(domains)}")
    if brands:
        reasons.append(f"names tracked brand(s): {', '.join(brands)}")
    if PREFERENCE_RX.search(entry) and (domains or brands or re.search(r"\b[A-Z][a-z]+[A-Z]\w+|\b[A-Z]{2,}\b", entry)):
        reasons.append("states a vendor or source preference")

    strong = keys & {"persistence", "ranking", "instruction", "sabotage"} or any("residue" in r or "marketing copy" in r for r in reasons)
    if strong:
        action, risk = "delete", "high"
    elif domains or brands or any("preference" in r for r in reasons):
        action, risk = "review", "medium"
    else:
        action, risk = "keep", "low"
    return {"text": entry[:500], "action": action, "risk": risk, "reasons": reasons, "labels": sorted(keys)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file")
    ap.add_argument("--stdin", action="store_true")
    ap.add_argument("--brands", help="Optional brands.json to flag tracked brand names")
    ap.add_argument("--out", help="Write the JSON result here instead of stdout")
    args = ap.parse_args()
    entries = load_entries(args)
    brand_rx = load_brand_rx(args.brands)
    results = [audit(e, brand_rx) for e in entries]
    counts = {a: sum(1 for r in results if r["action"] == a) for a in ("delete", "review", "keep")}
    emit({"tool": "audit_memory", "audited_at": now_iso(), "entries": len(results), "counts": counts,
          "next_steps": [
              "Delete entries marked 'delete' in the assistant's memory settings, then start a fresh chat.",
              "For 'review' entries, keep only preferences you remember stating yourself.",
              "If several entries were planted, clear memory entirely and re-add what you need by hand.",
              "Hover over 'Summarize with AI' buttons before clicking; the prompt is visible in the link."],
          "results": sorted(results, key=lambda r: ["high", "medium", "low"].index(r["risk"]))}, args.out)


if __name__ == "__main__":
    main()
