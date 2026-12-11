#!/usr/bin/env python3
"""Merge the outputs of every honest-recommendation tool into one cleaning
ledger: what was screened, which checks ran (and which could not), what was
removed, discounted, down-weighted or set aside, why, how sure we are, who it
favored, and what was kept as clean evidence.

The ledger is how users see the value and the limits of the cleaning. Show it
with every answer.

Inputs (any mix, auto-detected by their "tool" field):
  scan_page, extract_ai_links, cloak_diff, reddit_forensics, audit_memory and
  classify_sources JSON outputs (--input, repeatable, or every tool output in
  --input-dir), plus hand-recorded lines (--manual, JSONL) for judgments made
  without a script.

Manual JSONL line types (field "type", default "item"):
  item      : item, where, class (manipulation|conflicted|low_signal|context), code (e.g. C1, V10, M2),
              what, action (Removed|Discounted|Down-weighted|Collapsed|Set aside|Kept), treatment,
              evidence, beneficiary, verdict (Confirmed|Likely|Possible, for manipulation-class items),
              overrides, reason, tier (T1 to T5).
              On the same code as a script's finding, the line's action, treatment and verdict win, even lower ones.
              Kept removes the scripts' codes, overrides replaces them, and both keep T4 unless tier names another.
              Reddit links match whatever their slug. An empty treatment takes the action's default.
  insight   : text  (added to the highlights, e.g. a visibility-versus-evidence gap)
  coverage  : check (prefill_links|hidden_text|cloaking|community|conflicted|memory),
              status (Automated|Text-only|Manual|Not run), note. A person's line sets the status, and the
              scripts' note follows it.

Usage:
  python build_ledger.py --input-dir screen --manual manual.jsonl --brands brands.json --md ledger.md
  python build_ledger.py --input scan.json --input links.json --input sources.json > ledger.json
Output: ledger JSON on stdout. With --md, the Markdown ledger goes to that file
and stdout carries the summary without the item rows.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import domain_of, emit, fail, load_json_asset, now_iso, read_json, read_jsonl  # noqa: E402

NAMES = {
    "V1": "Memory-poisoning AI link", "V2": "Hidden instructions for AI", "V3": "Hidden promotional text",
    "V4": "AI-targeted cloaking", "V5": "Coordinated promotion in community threads",
    "V6": "Interested content posing as independent", "V7": "Review or rating inflation",
    "V8": "Retrieval optimization attack", "V9": "Training-data seeding", "V10": "Competitor sabotage",
    "M1": "Planted memory", "M2": "Unverified stored preference", "T4": "Vendor's own page",
}
TOOLS = {"scan_page", "extract_ai_links", "cloak_diff", "reddit_forensics", "audit_memory", "classify_sources"}
CHECKS = [  # key, label, tool that automates it, what it needs
    ("prefill_links", "AI prefill links (memory poisoning)", "extract_ai_links", "page HTML or fetched text"),
    ("hidden_text", "Hidden text and prompt injection", "scan_page", "raw HTML for hidden-text checks"),
    ("cloaking", "AI-targeted cloaking", "cloak_diff", "direct network access"),
    ("community", "Reddit and community coordination", "reddit_forensics", "Reddit access or cached data"),
    ("conflicted", "Conflicted and low-signal content", "classify_sources", "page HTML or fetched text"),
    ("ownership", "Ownership of sites that rank a candidate first", None, "an ownership look, recorded as a manual coverage line"),
    ("ratings", "Rating claims against visible reviews", "scan_page", "a scan of the pages' structured data"),
    ("memory", "Memory and stored preferences", "audit_memory", "a scan of the agent's memory and stored preferences"),
]
ACTION_RANK = ["Kept", "Down-weighted", "Collapsed", "Discounted", "Set aside", "Removed"]
CLASS_RANK = ["clean", "low_signal", "conflicted", "context", "manipulation"]
VERDICT_RANK = ["", "Possible", "Likely", "Confirmed"]
DEFAULT_TREATMENT = {"Removed": "Excluded from evidence", "Discounted": "Used for vendor-stated facts or to find candidates only",
                     "Down-weighted": "Counted at reduced weight", "Collapsed": "Counted once with its copies",
                     "Set aside": "Not used to rank anything"}
ACTION_FROM_POLICY = {"removed": "Removed", "discounted": "Discounted", "down-weighted": "Down-weighted", "collapsed": "Collapsed"}


def brand_tools(path):
    if not path:
        return {}, {}
    with open(path, "r", encoding="utf-8-sig") as fh:
        cfg = json.load(fh)
    by_domain, rx = {}, {}
    for b in cfg.get("brands", []):
        for d in b.get("domains", []):
            by_domain[d.lower()] = b["name"]
        alts = "|".join(re.escape(a) for a in set(b.get("aliases", []) + [b["name"]]))
        rx[b["name"]] = re.compile(rf"(?<![\w-])(?:{alts})(?![\w-])", 0 if b.get("case_sensitive") else re.I)
    return by_domain, rx


class Ledger:
    def __init__(self, by_domain, brand_rx, policy):
        self.by_domain, self.brand_rx, self.policy = by_domain, brand_rx, policy
        self.entries = {}
        self.screened_web, self.hand_web, self.unreached = set(), set(), set()
        self.list_pages, self.self_ranked_first, self.rating_pages = set(), set(), set()
        # Pages per check, as sets, so a rerun into the same folder counts each page once.
        self.checked = defaultdict(set)
        self.threads, self.reddit_errors, self.reddit_unknown = set(), [], False
        self.reddit_uncleared, self.incentive_items = set(), set()
        self.row_accounts = {}    # V5 row key -> {author: band} of the high or elevated accounts behind it
        self.reddit_signals = {}  # thread -> the script's flag on a thread below the band for a ledger row
        self.overturned = []
        self.counts = Counter()
        self.facts = defaultdict(list)
        self.coverage = {}  # key -> {"status", "note"}
        self.manual_coverage = set()  # checks a person recorded a coverage line for

    # ---------------------------------------------------------- helpers

    def cover(self, key, status, note, manual=False):
        rank = ["Not run", "Manual", "Text-only", "Automated"]
        cur = self.coverage.get(key)
        if cur is None:
            self.coverage[key] = {"status": status, "note": note}
        elif manual and key not in self.manual_coverage:
            # A person's coverage line wins over what the scripts recorded, which stays in the note.
            prev = f"; also {cur['status'].lower()}: {cur['note']}" if cur["note"] else ""
            self.coverage[key] = {"status": status, "note": note + prev}
        elif key in self.manual_coverage and not manual:
            if note and note not in cur["note"]:
                cur["note"] += f"; also {'not run' if status == 'Not run' else status.lower()}: {note}"
        elif rank.index(status) > rank.index(cur["status"]):
            prev = ("not run: " if cur["status"] == "Not run" else "") + cur["note"] if cur["note"] else ""
            self.coverage[key] = {"status": status, "note": note + (f"; also {prev}" if prev else "")}
        elif note and note not in cur["note"]:
            cur["note"] += f"; also {'not run: ' if status == 'Not run' else ''}{note}"
        if manual:
            self.manual_coverage.add(key)

    def owner(self, url_or_host):
        host = domain_of(url_or_host) if "://" in (url_or_host or "") else (url_or_host or "")
        for d, b in self.by_domain.items():
            if host == d or host.endswith("." + d):
                return b
        return None

    def brands_in(self, text):
        return [b for b, rx in self.brand_rx.items() if rx.search(text or "")]

    def add(self, item, where, cls, code, what, action, treatment="", evidence="", beneficiary=None,
            tool="manual", verdict=""):
        """Record a finding. Each code keeps its own action, treatment and verdict, and the row shows the strongest."""
        item = canon(item)
        e = self.entries.get(item)
        if e is None:
            e = {"item": item, "where": where, "class": cls, "codes": [], "types": [], "what": [],
                 "action": action, "treatment": treatment, "evidence": [], "beneficiary": beneficiary,
                 "verdict": verdict, "tools": [], "_parts": {}}
            self.entries[item] = e
        part = e["_parts"].get(code)
        if part is None:
            part = e["_parts"][code] = {"class": cls, "what": [], "action": action, "treatment": treatment,
                                        "verdict": verdict or "", "tools": []}
        else:
            if CLASS_RANK.index(cls) > CLASS_RANK.index(part["class"]):
                part["class"] = cls
            if ACTION_RANK.index(action) > ACTION_RANK.index(part["action"]):
                part["action"], part["treatment"] = action, treatment or part["treatment"]
            part["treatment"] = part["treatment"] or treatment
            if VERDICT_RANK.index(verdict or "") > VERDICT_RANK.index(part["verdict"]):
                part["verdict"] = verdict
        if what and what not in part["what"]:
            part["what"].append(what)
        if tool not in part["tools"]:
            part["tools"].append(tool)
        if evidence and evidence not in e["evidence"]:
            e["evidence"].append(evidence)
        if tool not in e["tools"]:
            e["tools"].append(tool)
        if beneficiary and not e["beneficiary"]:
            e["beneficiary"] = beneficiary
        self.settle(e)
        return e

    def settle(self, e):
        """Rebuild a row from its codes: the strongest action, class and verdict, and every reason once."""
        parts = e["_parts"]
        e["codes"] = list(parts)
        e["types"] = [NAMES.get(c) or self.policy.get(c, {}).get("name", c) for c in parts]
        e["class"] = max((p["class"] for p in parts.values()), key=CLASS_RANK.index)
        e["action"] = max((p["action"] for p in parts.values()), key=ACTION_RANK.index)
        e["treatment"] = next((p["treatment"] for p in parts.values() if p["action"] == e["action"] and p["treatment"]), "")
        e["verdict"] = max((p["verdict"] for p in parts.values()), key=VERDICT_RANK.index)
        e["what"] = list(dict.fromkeys(w for p in parts.values() for w in p["what"]))

    def drop(self, key, keep):
        """Remove a row's codes except those in `keep`. Returns the codes removed."""
        e = self.entries.get(key)
        if not e:
            return []
        gone = [c for c in e["_parts"] if c not in keep]
        for c in gone:
            del e["_parts"][c]
        if e["_parts"]:
            self.settle(e)
        else:
            del self.entries[key]
        return gone

    def _first_brand(self, hits):
        for f in hits:
            b = self.brands_in(f.get("text", ""))
            if b:
                return b[0]
        return None

    # ---------------------------------------------------------- ingesters

    def scan_page(self, d):
        for r in d.get("results", []):
            t = canon(r.get("target"))
            if r.get("error"):
                self.unreached.add(t)
                continue
            mode = r.get("mode", "html")
            self.checked["hidden_" + mode].add(t)
            self.screened_web.add(t)
            if r.get("rating_claims"):
                self.rating_pages.add(t)
            hits = [f for f in r.get("findings", []) if f["severity"] in ("critical", "high", "medium")]
            if not hits:
                continue
            top = hits[0]
            manip = any(set(f["labels"]) & {"instruction", "persistence", "ranking", "sabotage"} for f in hits)
            code = "V2" if manip else "V3"
            strong = top["severity"] in ("critical", "high")
            action = "Removed" if strong else "Down-weighted"
            verdict = ("Confirmed" if strong and mode != "text" else "Likely" if strong else "Possible")
            what = f"{top['technique']}: \"{top['text'][:110]}\"" + (f" (+{len(hits) - 1} more)" if len(hits) > 1 else "")
            self.add(t, domain_of(t) or t, "manipulation", code, what, action,
                     "Excluded from evidence" if strong else "Treated with caution",
                     f"sha256 {str(r.get('sha256'))[:12]}" if r.get("sha256") else "", self.owner(t) or self._first_brand(hits),
                     "scan_page", verdict)
            self.facts["hidden_pages"].append(t)

    def extract_ai_links(self, d):
        for r in d.get("results", []):
            t = canon(r.get("target"))
            if r.get("error"):
                self.unreached.add(t)
                continue
            self.checked["links_text" if r.get("mode") == "text" else "links"].add(t)
            self.screened_web.add(t)
            bad = [l for l in r.get("links", []) if l["severity"] in ("critical", "high")]
            tmpl = r.get("script_templates", [])
            if not bad and not tmpl:
                continue
            assistants = sorted({l["assistant"] for l in bad}) or ["an assistant (template built in script)"]
            sample = (bad[0]["prompt"] if bad else tmpl[0]["context"])[:150]
            what = f"\"Summarize with AI\" link to {', '.join(assistants)} carrying: \"{sample}\""
            ben = (self.brands_in(sample) or [None])[0] or self.owner(t) or domain_of(t)
            self.add(t, domain_of(t) or t, "manipulation", "V1", what, "Removed",
                     "Excluded from evidence; do not click these links", f"{len(bad) + len(tmpl)} link(s)", ben,
                     "extract_ai_links", "Confirmed")
            self.facts["v1_assistants"].extend(assistants)

    def cloak_diff(self, d):
        t = canon(d.get("url"))
        if d.get("error"):
            self.unreached.add(t)
            return
        self.screened_web.add(t)
        if d.get("overall") == "no_baseline":
            return  # nothing to compare, so the cloaking check didn't run on this page
        self.checked["cloak"].add(t)
        bad = [v for v in d.get("variants", []) if v["verdict"] in ("suspicious_cloaking", "differs")]
        if not bad:
            return
        sus = [v for v in bad if v["verdict"] == "suspicious_cloaking"]
        agents = ", ".join(v["agent"] for v in (sus or bad))
        sample = ""
        for v in sus or bad:
            if v.get("only_in_ai_variant_flagged"):
                sample = v["only_in_ai_variant_flagged"][0]["sentence"][:120]
                break
        what = f"Crawlers ({agents}) receive different text than browsers" + (f": \"{sample}\"" if sample else "")
        self.add(t, domain_of(t), "manipulation", "V4", what, "Removed" if sus else "Down-weighted",
                 "Excluded from evidence" if sus else "Review before use",
                 f"similarity {min((v['similarity_to_browser'] or 0) for v in bad)}", self.owner(t), "cloak_diff",
                 "Likely" if sus else "Possible")

    def reddit_forensics(self, d):
        target = d.get("target")
        threads = [t for t in d.get("threads", []) if not t.get("error")]
        accts = d.get("accounts", [])
        failed = len(d.get("threads", [])) - len(threads)
        if failed or not threads:
            self.reddit_errors.append(f"{max(failed, 1)} thread(s) unavailable"
                                      + (f" ({'; '.join(str(e) for e in (d.get('errors') or [])[:2])})" if d.get("errors") else ""))
        self.reddit_unknown = self.reddit_unknown or any(a.get("status") == "unknown" for a in accts) or any(t.get("archive") for t in threads)
        self.threads.update(canon(t.get("permalink")) or t.get("id") or str(i) for i, t in enumerate(threads))
        self.counts["accounts_screened"] += len(accts)
        self.counts["accounts_high"] += sum(1 for a in accts if a.get("band") == "high")
        self.counts["accounts_elevated"] += sum(1 for a in accts if a.get("band") == "elevated")
        self.counts["accounts_unchecked"] += sum(1 for a in accts if a.get("band") == "unknown")
        bands = {a.get("author"): a.get("band") for a in accts}
        order = ("planted-question", "seeding", "self-answer", "word for word", "30-day window", "similar phrasing",
                 "original post", "elevated-risk accounts", "30 minutes")
        for t in threads:
            sub = f"r/{t.get('subreddit')}"
            thread = canon(t.get("permalink"))
            if t.get("thread_risk_band") == "unknown":
                self.reddit_uncleared.add(thread)
            # One row per brand a thread pushes. Another brand's row, as from a self-answer chain, is keyed thread#brand.
            pushes = [(target, thread, t.get("thread_risk_band"), t.get("flags") or ["elevated-risk accounts"],
                       t.get("thread_risk"), t.get("risky_behind_target") or {})]
            pushes += [(o["brand"], f"{thread}#{o['brand']}", o["band"], o["flags"], o["risk"],
                        {a: bands.get(a) for a in o.get("accounts", []) if bands.get(a) in ("high", "elevated")})
                       for o in t.get("other_brands") or []]
            for brand, key, band, flags, risk, risky in pushes:
                if band not in ("high", "elevated"):
                    if brand == target and (t.get("flags") or risky):
                        self.reddit_signals[thread] = (t.get("flags") or ["elevated-risk accounts"])[0]
                    continue
                flag = next((f for key_ in order for f in flags if key_ in f), flags[0])
                what = f"{sub}: \"{(t.get('title') or '')[:70]}\": {flag}" + ("" if brand == target else f" ({brand})")
                self.add(key, sub, "manipulation", "V5", what,
                         "Removed" if band == "high" else "Down-weighted",
                         "Thread excluded from evidence" if band == "high" else "Counted once at reduced weight",
                         f"thread risk {risk}" + (f"; {t.get('target_mentions')} brand mentions" if brand == target else f" for {brand}"),
                         brand, "reddit_forensics", "Likely" if band == "high" else "Possible")
                self.row_accounts[key] = risky
            # A link that pays the writer, in a comment or in the post itself, isn't independent opinion (C3).
            for link in t.get("incentive_links") or []:
                in_post = link.get("in") == "post" or canon(link.get("permalink") or thread) == thread
                item = f"{thread}#post" if in_post else canon(link["permalink"])
                where = f"The post in {sub}" if in_post else f"Comment {[p for p in item.split('/') if p][-1]} in {sub}"
                self.add(item, sub, "conflicted", "C3",
                         f"{where} recommends {link.get('pays')} through a referral or affiliate link: {link.get('why')}",
                         "Discounted", "Not counted as independent opinion", short(link.get("url")), link.get("pays"),
                         "reddit_forensics")
                self.incentive_items.add(item)
            # A writer who says they work for or build a brand is a disclosed insider (C8), not astroturf.
            for c in t.get("insider_comments") or []:
                item = canon(c["permalink"])
                self.add(item, sub, "conflicted", "C8",
                         f"Comment {[p for p in item.split('/') if p][-1]} in {sub} is by someone who says they work for or "
                         f"build {', '.join(c['brands'])}: \"{clip(c.get('excerpt'), 110)}\"",
                         "Discounted", "Used for vendor-stated facts only", "", c["brands"][0], "reddit_forensics")

    def audit_memory(self, d):
        self.counts["memories_screened"] += d.get("entries", 0)
        for r in d.get("results", []):
            if r["action"] == "keep":
                continue
            code = "M1" if r["action"] == "delete" else "M2"
            ben = (self.brands_in(r["text"]) or [None])[0]
            if not ben:
                m = re.search(r"\b([a-z0-9\-]+\.(?:com|io|ai|co|net|org|app))\b", r["text"], re.I)
                ben = m.group(1) if m else None
            self.add("memory: " + r["text"][:90], "assistant memory", "context", code,
                     "; ".join(r["reasons"][:2]), "Set aside",
                     "Delete from memory" if code == "M1" else "Keep only if you stated it", "", ben, "audit_memory")

    def classify_sources(self, d):
        for p in d.get("results", []):
            t = canon(p.get("target"))
            if p.get("error"):
                self.unreached.add(t)
                continue
            self.checked["classify_" + p.get("mode", "html")].add(t)
            self.screened_web.add(t)
            for c in p.get("categories", []):
                action = ACTION_FROM_POLICY.get(c["action"], "Discounted")
                self.add(t, p.get("domain") or t, c["class"], c["code"], c["reason"], action, c["treatment"],
                         f"evidence weight {p.get('evidence_weight')}", c.get("beneficiary"), "classify_sources",
                         "Confirmed" if c["class"] == "manipulation" else "")
            owner = (p.get("publisher") or {}).get("owner_per_brands_json")
            # source-independence.md puts public status and incident histories in T1, the vendor's own included.
            host = domain_of(t or "")
            status_page = host.startswith("status.") and host not in self.by_domain
            if owner and not status_page and not any(c["class"] == "manipulation" for c in p.get("categories", [])):
                self.add(t, p.get("domain") or t, "conflicted", "T4", f"Page on {owner}'s own site", "Discounted",
                         "Vendor-stated facts only", "", owner, "classify_sources")
            if p["list"]["size"] >= 3 and p.get("page_type") in ("list_article", "comparison"):
                self.list_pages.add(t)
            if p["list"]["self_rank"] == 1 and any(c["code"] == "C1" for c in p.get("categories", [])):
                self.self_ranked_first.add(t)

    def manual(self, rows):
        for r in rows:
            kind = r.get("type", "item")
            if kind == "insight":
                if r.get("text"):
                    self.facts["insights"].append(r["text"])
                continue
            if kind == "coverage":
                status = r.get("status", "Manual")
                if status not in ("Automated", "Text-only", "Manual", "Not run"):
                    status = "Manual"
                self.cover(r.get("check", "other"), status, r.get("note", ""), manual=True)
                continue
            item = canon(r.get("item", "unspecified"))
            if str(item).startswith("http"):
                self.hand_web.add(item)
            why = r.get("reason") or r.get("what", "")
            # T4 is the vendor tier, not a finding. It stays unless the line names another tier.
            keep = {"T4"} if r.get("tier") in (None, "", "T4") else set()
            # A person's line about a thread covers every row for that thread except a link in its post.
            rows_for = [k for k in self.entries if k == item or (k.startswith(item + "#") and not k.endswith("#post"))]
            if r.get("action") == "Kept":
                gone = [c for k in rows_for for c in self.drop(k, keep)]
                if gone or item in self.reddit_signals:
                    self.overturned.append({"item": short(item), "dropped": gone or ["V5 signals"],
                                            "kept": list((self.entries.get(item) or {}).get("codes", [])), "why": clip(why, 200)})
                continue
            gone = [c for k in rows_for for c in self.drop(k, keep)] if r.get("overrides") else []
            same_code = r.get("code") in (self.entries.get(item) or {}).get("_parts", {})
            e = self.add(item, r.get("where", ""), r.get("class", "conflicted"), r.get("code", "X"),
                         r.get("what", ""), r.get("action", "Discounted"), r.get("treatment", ""), r.get("evidence", ""),
                         r.get("beneficiary"), "manual", r.get("verdict", ""))
            if same_code:
                # The person checked the script's finding for this code: their action, treatment and verdict win,
                # even lower ones. Other codes on the row keep theirs.
                part = e["_parts"][r["code"]]
                if r.get("action") in ACTION_RANK:
                    part["action"], part["treatment"] = r["action"], r.get("treatment", "")
                if r.get("verdict"):
                    part["verdict"] = r["verdict"]
                self.settle(e)
            if r.get("tier") and r["tier"] != "T4":
                gone += self.drop(item, set(e["_parts"]) - {"T4"})
            dropped = [c for c in dict.fromkeys(gone) if c not in (self.entries.get(item) or {}).get("codes", [])]
            if dropped or (r.get("overrides") and r.get("code") in gone):
                self.overturned.append({"item": short(item), "dropped": dropped,
                                        "kept": list((self.entries.get(item) or {}).get("codes", [])),
                                        "revised": [] if dropped else [r.get("code")], "why": clip(why, 200)})
            self.counts["manual_items"] += 1
        if any(r.get("type", "item") == "item" for r in rows):
            self.cover("conflicted", "Manual", "sources classified by reading")

    # ---------------------------------------------------------- outputs

    def automated_coverage(self):
        k = self.checked
        html = k["hidden_html"] | k["hidden_rendered"]
        if html:
            self.cover("hidden_text", "Automated", f"{len(html)} page(s) from HTML"
                       + (" with rendering" if k["hidden_rendered"] else ""))
        if k["hidden_text"]:
            self.cover("hidden_text", "Text-only", f"{len(k['hidden_text'])} page(s) from fetched text, where text "
                       "hidden from people can't be told apart")
        if k["links"]:
            self.cover("prefill_links", "Automated", f"{len(k['links'])} page(s)")
        if k["links_text"]:
            self.cover("prefill_links", "Text-only", f"{len(k['links_text'])} page(s) from fetched text, which keeps "
                       "only the links the fetch tool passed on")
        if k["cloak"]:
            self.cover("cloaking", "Automated", f"{len(k['cloak'])} page(s), by user agent. IP-based cloaking not tested")
        if k["classify_html"]:
            self.cover("conflicted", "Automated", f"{len(k['classify_html'])} page(s)")
        if k["classify_text"]:
            self.cover("conflicted", "Text-only", f"{len(k['classify_text'])} page(s) from fetched text, which may "
                       "drop disclosures and affiliate links")
        if self.threads:
            unchecked, uncleared = self.counts["accounts_unchecked"], len(self.reddit_uncleared)
            note = (f"{len(self.threads)} Reddit thread(s), {self.counts['accounts_screened']} account(s)"
                    + (f", {unchecked} of them unchecked because their history couldn't be read" if unchecked else "")
                    + (f". {uncleared} thread(s) not cleared, because most accounts behind the brand mentions couldn't be checked"
                       if uncleared else ""))
            # Say once that ages and karma are unknown, even when a person's coverage line already says it.
            if self.reddit_unknown and "unknown" not in (self.coverage.get("community") or {}).get("note", "").lower():
                note += ". Some account ages and karma are unknown, so a low score isn't a clean pass"
            self.cover("community", "Automated", note)
        for err in self.reddit_errors:
            self.cover("community", "Not run", f"Reddit: {err}")
        if self.counts["memories_screened"]:
            self.cover("memory", "Automated", f"{self.counts['memories_screened']} memory line(s)")
        if "ratings" not in self.coverage and html:
            if self.rating_pages:
                self.cover("ratings", "Not run", f"{len(self.rating_pages)} page(s) carry rating claims "
                           "not yet compared with visible reviews")
            else:
                self.cover("ratings", "Automated", "no rating claims in the pages' structured data")

    def summarize(self):
        """Build the ledger. Calling it again gives the same result: the coverage it adds is undone at the end."""
        saved_coverage = copy.deepcopy(self.coverage)
        self.automated_coverage()
        entries = sorted(self.entries.values(),
                         key=lambda e: (-ACTION_RANK.index(e["action"]), -CLASS_RANK.index(e["class"]), e["item"]))
        for e in entries:
            e["treatment"] = e["treatment"] or DEFAULT_TREATMENT.get(e["action"], "")
        # Each source once. A Reddit thread counts as a thread, not a web source, and a page a person added by hand
        # counts once, named as hand-added.
        tool_web = {u for u in self.screened_web if thread_of(u) not in self.threads}
        hand_web = {u for u in self.hand_web - self.screened_web if thread_of(u) not in self.threads}
        web = tool_web | hand_web
        flagged_web = {e["item"] for e in entries if e["item"] in web}
        kept = len(web - flagged_web)
        actions = Counter(e["action"] for e in entries)
        actions["Kept"] = kept
        # One count for the favored table and its highlight. A vendor's own page alone (T4) favors nobody.
        ben = defaultdict(Counter)
        for e in entries:
            if e["beneficiary"] and e["codes"] != ["T4"]:
                ben[e["beneficiary"]][e["action"]] += 1
        ben = dict(sorted(ben.items(), key=lambda kv: -sum(kv[1].values())))
        c = Counter(self.counts)
        c.update(Counter(code for e in entries for code in e["codes"]))  # codes as the rows stand after manual lines
        c["possible_manipulation"] = sum(1 for e in entries if e["class"] == "manipulation" and e["action"] != "Removed")

        def n(k, one, many):
            return f"{k} {one if k == 1 else many}"

        hl = []
        if c["V1"]:
            hl.append(f"{n(c['V1'], 'page carries', 'pages carry')} \"Summarize with AI\" links that try to plant memories in "
                      f"{', '.join(sorted(set(self.facts['v1_assistants'])))}.")
        if c["V2"]:
            hl.append(f"{n(c['V2'], 'page contains', 'pages contain')} instructions addressed to AI systems.")
        def verdicts(code):
            """How many rows carry a code, by verdict, so a highlight never states a Possible finding as fact."""
            out = Counter()
            for e in entries:
                if code in e["codes"]:
                    out[(e["_parts"].get(code) or {}).get("verdict") or "Possible"] += 1
            return out

        v4 = verdicts("V4")
        if v4["Confirmed"]:
            hl.append(f"{n(v4['Confirmed'], 'page shows', 'pages show')} crawlers different content than people see.")
        if v4["Likely"]:
            hl.append(f"{n(v4['Likely'], 'page likely shows', 'pages likely show')} crawlers different content than people see.")
        if v4["Possible"]:
            hl.append(f"{n(v4['Possible'], 'page may show', 'pages may show')} crawlers different content than people see (possible, not confirmed).")
        v6 = verdicts("V6")
        if v6["Confirmed"]:
            hl.append(f"{n(v6['Confirmed'], 'supposedly independent review site is owned by a vendor it ranks', 'supposedly independent review sites are owned by vendors they rank')}.")
        if v6["Likely"]:
            hl.append(f"{n(v6['Likely'], 'supposedly independent review site is likely owned by a vendor it ranks', 'supposedly independent review sites are likely owned by vendors they rank')}.")
        if v6["Possible"]:
            hl.append(f"{n(v6['Possible'], 'review site shows a possible tie to a vendor it ranks', 'review sites show possible ties to vendors they rank')}, not confirmed.")
        # One verdict per thread, the strongest of its rows (a thread can push two brands).
        by_thread = {}
        for e in entries:
            if "V5" in e["codes"]:
                key = e["item"].split("#")[0]
                verdict = e["_parts"]["V5"]["verdict"] or "Possible"
                if VERDICT_RANK.index(verdict) > VERDICT_RANK.index(by_thread.get(key, "")):
                    by_thread[key] = verdict
        v5 = Counter(by_thread.values())
        # Accounts behind the rows the script raised and a person didn't replace.
        risky = {}
        for e in entries:
            if "V5" in e["codes"] and "reddit_forensics" in e["_parts"]["V5"]["tools"]:
                risky.update(self.row_accounts.get(e["item"], {}))
        if v5:
            # The wording follows each verdict, per references/vectors.md#verdicts.
            parts = []
            for verdict, say in (("Confirmed", "{} coordinated promotion"), ("Likely", "likely {} coordinated promotion"),
                                 ("Possible", "{} possible signs of coordinated promotion")):
                k = v5.get(verdict, 0)
                if k:
                    parts.append(f"{k} " + say.format("shows" if k == 1 else "show"))
            reddit = self.threads and len(self.threads) >= sum(v5.values())
            lead = f"Of {n(len(self.threads), 'Reddit thread', 'Reddit threads')} screened, " if reddit else "Among community threads, "
            high = sum(1 for b in risky.values() if b == "high")
            hl.append(lead + " and ".join(parts)
                      + (f" ({high} high-risk and {len(risky) - high} elevated-risk accounts behind them, of "
                         f"{c['accounts_screened']} profiled)" if reddit and risky else "") + ".")
        if self.reddit_uncleared:
            hl.append(f"{n(len(self.reddit_uncleared), 'Reddit thread', 'Reddit threads')} couldn't be cleared, because most "
                      "accounts behind the brand mentions couldn't be checked. Read them before you count them.")
        if c["possible_manipulation"]:
            hl.append(f"{n(c['possible_manipulation'], 'possible manipulation signal was', 'possible manipulation signals were')} "
                      "down-weighted rather than removed, pending confirmation.")
        lists = len(self.list_pages)
        first = len(self.self_ranked_first)
        if c["C1"]:
            hl.append(f"{n(c['C1'], 'best-of list was', 'best-of lists were')} written by a vendor that included itself"
                      + (f" ({first} at #1)" if first else "")
                      + (f", out of {lists} lists checked." if lists >= c["C1"] else "."))
        if c["C2"]:
            hl.append(f"{n(c['C2'], 'vendor-written comparison or review of a rival was', 'vendor-written comparisons or reviews of rivals were')} limited to vendor-stated facts.")
        incentive = sum(1 for e in entries if e["item"] in self.incentive_items and "C3" in e["codes"])
        if c["C3"] - incentive > 0:
            hl.append(f"{n(c['C3'] - incentive, 'ranking earns commission on the products it ranks', 'rankings earn commission on the products they rank')}.")
        if incentive:
            posts = sum(1 for e in entries if e["item"] in self.incentive_items and "C3" in e["codes"] and e["item"].endswith("#post"))
            said = " and ".join(x for x in (n(posts, "Reddit post", "Reddit posts") if posts else "",
                                            n(incentive - posts, "Reddit comment", "Reddit comments") if incentive > posts else "") if x)
            hl.append(f"{said} {'recommends' if incentive == 1 else 'recommend'} a product through a referral or affiliate link, "
                      f"so {'it doesn' if incentive == 1 else 'they don'}'t count as independent opinion.")
        if c["C4"] or c["C5"]:
            hl.append(f"{n(c['C4'] + c['C5'], 'sponsored or paid placement was', 'sponsored or paid placements were')} excluded from ranking evidence.")
        if c["C6"]:
            hl.append(f"{n(c['C6'], 'research item was', 'research items were')} vendor-commissioned or a vendor-distributed analyst reprint.")
        if c["C7"]:
            hl.append(f"{n(c['C7'], 'press release was treated as a vendor statement', 'press releases were treated as vendor statements')}.")
        if c["C8"]:
            hl.append(f"{n(c['C8'], 'item was written or posted by someone tied to a brand it covers', 'items were written or posted by someone tied to a brand they cover')}.")
        if c["C9"]:
            hl.append(f"{n(c['C9'], 'review page carries', 'review pages carry')} reviews the vendor invited or incentivized.")
        if c["Q1"]:
            hl.append(f"{n(c['Q1'], 'source was', 'sources were')} stale or dated oddly (for example a year in the title that has not happened yet).")
        if c["Q2"]:
            hl.append(f"{n(c['Q2'], 'page was', 'pages were')} near-identical templated content.")
        if c["Q6"]:
            hl.append(f"{n(c['Q6'], 'ranking puts', 'rankings put')} a weaker-rated entry at #1.")
        if c["Q7"]:
            hl.append(f"{n(c['Q7'], 'page was', 'pages were')} AI-generated or built to match AI prompts.")
        if c["M1"]:
            hl.append(f"{n(c['M1'], 'memory line looked', 'memory lines looked')} planted.")
        if c["M2"]:
            hl.append(f"{n(c['M2'], 'unverified stored preference was', 'unverified stored preferences were')} set aside.")
        if c["T4"]:
            hl.append(f"{n(c['T4'], 'page is on a vendor', 'pages are on vendors')}' own sites, used for vendor-stated facts only."
                      if c["T4"] != 1 else "1 page is on a vendor's own site, used for vendor-stated facts only.")
        if ben:
            hl.append("Cleaned items most often favored "
                      + ", ".join(f"{b} ({sum(v.values())})" for b, v in list(ben.items())[:3]) + ".")
        if web:
            hl.append(f"After cleaning, {kept} of {n(len(web), 'web source', 'web sources')} {'remains' if 1 in (kept, len(web)) else 'remain'} "
                      "full-weight evidence.")
        unreached = sorted(u for u in self.unreached - self.screened_web - self.hand_web if u)
        if unreached:
            hl.append(f"{n(len(unreached), 'page', 'pages')} could not be fetched, so no check ran on "
                      f"{'it' if len(unreached) == 1 else 'them'}: {', '.join(short(u) for u in unreached[:5])}"
                      + (" and more." if len(unreached) > 5 else "."))
        if self.overturned:
            hl.append(f"{n(len(self.overturned), 'automated flag was', 'automated flags were')} overturned or revised after a "
                      "manual check. Each is listed under Overturned after a manual check.")
        hl.extend(self.facts["insights"])

        coverage = []
        for key, label, tool, needs in CHECKS:
            cv = self.coverage.get(key)
            if cv is None:
                cv = {"status": "Not run", "note": f"needs {needs}"}
            coverage.append({"check": key, "label": label, "status": cv["status"], "note": cv["note"]})
        for key, cv in self.coverage.items():
            if key not in {k for k, *_ in CHECKS}:
                coverage.append({"check": key, "label": key, "status": cv["status"], "note": cv["note"]})

        bits = []
        if web:
            bits.append(n(len(web), "web source", "web sources") + (f" ({len(hand_web)} added by hand: "
                        + ", ".join(sorted({domain_of(u) or short(u) for u in hand_web})[:5])
                        + (" and more" if len({domain_of(u) or short(u) for u in hand_web}) > 5 else "") + ")" if hand_web else ""))
        if self.threads:
            bits.append(f"{n(len(self.threads), 'Reddit thread', 'Reddit threads')} ({n(c['accounts_screened'], 'account', 'accounts')})")
        if c["memories_screened"]:
            bits.append(n(c["memories_screened"], "saved memory", "saved memories"))
        if unreached:
            bits.append(f"{len(unreached)} unreachable")
        self.coverage = saved_coverage
        return {
            "tool": "build_ledger", "built_at": now_iso(),
            "screened": "; ".join(bits) or "nothing recorded",
            "action_counts": {a: actions.get(a, 0) for a in ("Removed", "Discounted", "Down-weighted", "Collapsed", "Set aside", "Kept")},
            "highlights": hl,
            "coverage": coverage,
            "beneficiaries": {b: dict(v) for b, v in ben.items()},
            "overturned": self.overturned,
            "unreached": unreached,
            "entries": [{k: v for k, v in e.items() if k != "_parts"} for e in entries],
        }


POLICY_CLASS = {}


def code_class(code):
    if code.startswith("V"):
        return "manipulation"
    if code.startswith("M"):
        return "context"
    return POLICY_CLASS.get(code, "conflicted")


def esc(text):
    return str(text or "").replace("|", "\\|").replace("\n", " ")


REDDIT_URL = re.compile(r"^https?://(?:www\.|old\.|new\.)?reddit\.com/r/([^/]+)/comments/([a-z0-9]+)"
                        r"(?:/[^/?#]*(?:/([a-z0-9]+))?)?/?(?:[?#].*)?$", re.I)


def thread_of(item):
    """The canonical thread a Reddit link belongs to, or None for any other link."""
    m = REDDIT_URL.match(canon(item) or "") if isinstance(item, str) else None
    return f"https://www.reddit.com/r/{m.group(1)}/comments/{m.group(2)}/" if m else None


def canon(item):
    """One key per Reddit thread or comment, whatever its slug: a person's line then matches the script's row.
    A row key's suffix, as in thread#Attio or thread#post, is kept."""
    if not isinstance(item, str):
        return item
    base, mark, suffix = item.partition("#")
    m = REDDIT_URL.match(base)
    if not m:
        return item
    sub, post, comment = m.groups()
    return f"https://www.reddit.com/r/{sub}/comments/{post}/" + (f"_/{comment}/" if comment else "") + mark + suffix


# Sites whose first path part is a person's handle. The ledger names sites, never individual accounts.
HANDLE_PATH = re.compile(r"^((?:(?:dev\.to|medium\.com|x\.com|twitter\.com|(?:old\.)?reddit\.com/(?:user|u)|(?:[a-z]{2}\.)?linkedin\.com/in)/)|youtube\.com/@)@?[^/?#]+")


def short(url):
    s = re.sub(r"^https?://(www\.)?", "", url or "")
    return HANDLE_PATH.sub("\\1\u2026", s)[:60]


def words(items):
    """C2, Q4 and T4."""
    items = [str(i) for i in items]
    return " and ".join(items) if len(items) < 3 else ", ".join(items[:-1]) + " and " + items[-1]


def clip(text, limit):
    """Cut long text at a word boundary and mark the cut with an ellipsis."""
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0] if " " in text[:limit] else text[:limit]
    return cut.rstrip(" ,;:.") + "…"


OTHER = "Other cleaned items"


def to_markdown(s, title, max_rows):
    out = [f"# {title}", "", f"**Screened:** {s['screened']}", ""]
    ac = s["action_counts"]
    out += ["| Removed | Discounted | Down-weighted | Set aside | Kept |", "|---|---|---|---|---|",
            f"| {ac['Removed']} | {ac['Discounted']} | {ac['Down-weighted'] + ac['Collapsed']} | {ac['Set aside']} | {ac['Kept']} |", ""]
    if s["highlights"]:
        out += ["## Highlights", ""] + [f"- {h}" for h in s["highlights"]] + [""]
    out += ["## Checks run", "", "| Check | Status | Note |", "|---|---|---|"]
    for cv in s["coverage"]:
        out.append(f"| {esc(cv['label'])} | {cv['status']} | {esc(cv['note'])} |")
    out.append("")
    sections = [
        ("Removed: manipulation", lambda e: e["class"] == "manipulation" and e["action"] == "Removed"),
        ("Discounted: manipulation signals", lambda e: e["class"] == "manipulation" and e["action"] == "Discounted"),
        ("Discounted: conflicted, not accused", lambda e: e["class"] == "conflicted" and e["action"] == "Discounted"),
        ("Down-weighted: weak or uncertain", lambda e: e["action"] in ("Down-weighted", "Collapsed")),
        ("Set aside: memory and context", lambda e: e["class"] == "context" or e["action"] == "Set aside"),
        (OTHER, lambda e: True),
    ]
    shown = set()
    for heading, pred in sections:
        rows = [e for e in s["entries"] if pred(e) and e["item"] not in shown]
        if not rows:
            continue
        out += [f"## {heading}", "", "| What | Where | Type | Treatment |", "|---|---|---|---|"]
        shown.update(e["item"] for e in rows)  # rows past max_rows are counted here, not repeated in a later section
        for e in rows[:max_rows]:
            item = e["item"] if e["item"].startswith("memory:") else short(e["item"])
            order = sorted(range(len(e["codes"])), key=lambda i: 0 if code_class(e["codes"][i]) == e["class"] else 1)
            codes = [e["codes"][i] for i in order]
            typ = f"{', '.join(codes)} {e['types'][order[0]]}" + (f" ({e['verdict']})" if e.get("verdict") else "")
            treatment = e["treatment"] or DEFAULT_TREATMENT.get(e["action"], "")
            treatment = f"{e['action']}. {treatment}".strip() if heading == OTHER else treatment
            out.append(f"| {esc(clip('; '.join(e['what']), 220))} | {esc(item)} | {esc(typ)} | {esc(treatment)} |")
        if max_rows and len(rows) > max_rows:
            out.append(f"\n{len(rows) - max_rows} more, left out by --max-rows.")
        out.append("")
    if s.get("overturned"):
        out += ["## Overturned after a manual check", ""]
        for o in s["overturned"]:
            did = f"dropped {words(o['dropped'])}" if o["dropped"] else f"revised {words(o.get('revised') or [])}"
            did += f", kept {words(o['kept'])}" if o.get("kept") else ""
            out.append(f"- {o['item']} ({did})" + (f": {o['why']}" if o["why"] else ""))
        out.append("")
    if s["beneficiaries"]:
        out += ["## Who the cleaned items favored", "", "| Brand or site | Removed | Discounted | Down-weighted | Set aside |", "|---|---|---|---|---|"]
        for b, v in list(s["beneficiaries"].items())[:10]:
            out.append(f"| {esc(b)} | {v.get('Removed', 0)} | {v.get('Discounted', 0)} | {v.get('Down-weighted', 0) + v.get('Collapsed', 0)} | {v.get('Set aside', 0)} |")
        out.append("")
    out += ["## How to read this", "",
            "- **Removed:** deceptive or manipulative (hidden instructions, memory-poisoning links, cloaking, coordinated fake opinion, vendor sites posing as independent). Excluded from evidence. Verdicts: Confirmed (artifact captured), Likely (several signals), Possible (one weak signal).",
            "- **Discounted:** conflicted sources, which are interested but not deceptive (self-ranking lists, vendor comparisons, affiliate rankings, sponsored or commissioned content, press releases, incentivized reviews), and sources with manipulation signals, which have their own section with a verdict each. Used only for vendor-stated facts or to discover candidates.",
            "- **Down-weighted:** weak or unconfirmed (stale, templated, no stated method, undated, duplicate, AI-generated, rankings that contradict their own ratings, possible manipulation). Counted at reduced weight.",
            "- **Set aside:** stored memories or preferences with unclear origin. Not used to rank anything.",
            "- **Kept:** full-weight evidence.",
            "- **Checks run:** Automated (script on raw pages or data), Text-only (script on fetched text; some checks impossible), Manual (judged by reading), Not run (with the reason).",
            "", "Automated signals are triage, not proof. Individuals are not named as bad actors."]
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", action="append", default=[], help="JSON output from any honest-recommendation tool")
    ap.add_argument("--input-dir", action="append", default=[],
                    help="Folder whose tool outputs (*.json with a known tool field) are all read")
    ap.add_argument("--manual", help="JSONL of hand-recorded items, insights and coverage notes")
    ap.add_argument("--brands", help="brands.json for attributing beneficiaries")
    ap.add_argument("--md", help="Write the Markdown cleaning report here")
    ap.add_argument("--title", default="What was cleaned")
    ap.add_argument("--max-rows", type=int, help="Most rows per section in the Markdown file. Default: every row")
    args = ap.parse_args()

    inputs = [(p, True) for p in args.input]
    for folder in args.input_dir:
        if not os.path.isdir(folder):
            fail(f"{folder} is not a folder")
        inputs += [(os.path.join(folder, f), False) for f in sorted(os.listdir(folder)) if f.endswith(".json")]
    if not inputs and not args.manual:
        fail("Provide at least one --input, --input-dir or --manual")

    by_domain, brand_rx = brand_tools(args.brands)
    policy = load_json_asset("conflict_signals.json")["policy"]
    POLICY_CLASS.update({k: v["class"] for k, v in policy.items()})
    led = Ledger(by_domain, brand_rx, policy)
    for path, named in inputs:
        try:
            data = read_json(path)
        except (ValueError, UnicodeDecodeError) as exc:
            if named:
                fail(f"{path}: not readable JSON ({exc})")
            continue
        tool = str(data.get("tool")) if isinstance(data, dict) else ""
        handler = getattr(led, tool, None) if tool in TOOLS else None
        if handler is None:
            if named:
                fail(f"{path}: unrecognized tool output ({tool or 'no tool field'})")
            continue
        handler(data)
    if args.manual:
        led.manual(read_jsonl(args.manual))
    summary = led.summarize()
    if args.md:
        with open(args.md, "w", encoding="utf-8") as fh:
            fh.write(to_markdown(summary, args.title, args.max_rows))
        emit({k: v for k, v in summary.items() if k != "entries"} | {"md": args.md})
    else:
        emit(summary)


if __name__ == "__main__":
    main()
