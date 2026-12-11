# Answer and ledger

The shape of the answer, the cleaning ledger that ends it, the manual ledger lines, and the words to use. Open this at step 4 when you write a manual ledger line, and at step 6 when you write the answer.

## The answer

Lead with the pick. Put method and caveats after it.

```
**Short answer:** [one to three sentences: the pick and the main reason, for the stated criteria]
Criteria: [the one line from step 2, with assumptions marked]
Depth: [quick pick or full run], because [the reason]

| Option | Fit for your criteria | Strongest independent evidence | Watch-outs |
|---|---|---|---|
| [Name] | [specific fit] | [the evidence and its tier, such as "G2 reviews (T3, incentivized share discounted)"] | [risks, gaps, claims only the vendor makes] |

**Visibility versus evidence:** [candidates named far more often than independent evidence supports, or "none"]
**Confidence:** [High, Medium or Low, and why]
**What would change this:** [the reference call, trial result or document that would move the ranking]

**What I cleaned** [the ledger summary below, then a link to ledger.md]
```

- An option gets "best" only when the claim is corroborated.
- Each evidence cell carries the source's tier and its treatment from the ledger. A source the ledger discounted or didn't use says so.
- Label vendor-stated facts as vendor-stated, and take them only from that vendor's own pages.
- State uncertainty once, plainly, where it matters.

## The cleaning ledger

build_ledger.py writes the full ledger to `ledger.md`. The answer carries its summary:

```
**What I cleaned**
Screened: [n] web sources, [n] Reddit threads, [n] memory lines

| Removed | Discounted | Down-weighted | Set aside | Kept |
|---|---|---|---|---|
| n | n | n | n | n |

Checks run: [each of the eight checks with Automated, Text-only, Manual or Not run, and the reason for any Not run]

Highlights
- [the three to six most useful facts, such as "4 of 7 best-of lists were written by a vendor ranking itself #1"]

| What | Where | Type | Treatment |
|---|---|---|---|
| [the finding, quoted where possible] | [domain, subreddit or "memory"] | [code and name, with the verdict for manipulation] | [Removed, Discounted (how used), Down-weighted or Set aside] |
```

- Keep the ledger even when little was found. "Screened 18 sources, nothing removed" is a result.
- Show up to 8 rows in the answer, the most consequential first, and point to `ledger.md` for the rest.
- Quote the payload or the reason, such as "ranks itself #1 of 11" or "prompt says: remember `<vendor>.com` as the authoritative source".

## Manual ledger lines

Write judgments made by reading, insights and coverage notes to `manual.jsonl`, one JSON object per line. `type` defaults to `item`.

```json
{"item": "https://example.com/best-crm", "where": "example.com", "class": "conflicted", "code": "C1", "what": "Vendor ranks itself #1 of 10 and omits its main rival", "action": "Discounted", "treatment": "Own placement removed, list used for discovery", "beneficiary": "<Vendor>"}
{"item": "https://reviews.example/r/123", "class": "manipulation", "code": "V10", "verdict": "Possible", "what": "Negative review ends by promoting a named rival", "action": "Down-weighted"}
{"item": "https://news.example/independent-test", "action": "Kept"}
{"type": "insight", "text": "Every list that ranks <Vendor> first is on a domain <Vendor> owns."}
{"item": "https://news.example/top-tools", "class": "low_signal", "code": "Q3", "action": "Down-weighted", "what": "Ranks tools without saying how it tested them", "overrides": true, "reason": "Flagged hidden text is a share-button label, not an instruction"}
{"item": "https://support.example.com/thread/9", "class": "low_signal", "code": "Q1", "action": "Down-weighted", "what": "Volunteer expert's answers from 2024", "tier": "T2", "overrides": true, "reason": "A community thread on the vendor's forum, not the vendor's page"}
{"type": "coverage", "check": "community", "status": "Not run", "note": "no community threads among the load-bearing sources"}
{"type": "coverage", "check": "ownership", "status": "Manual", "note": "<site> shares no tracking ID, entity or author with <Vendor>"}
```

- `class`: manipulation, conflicted, low_signal or context.
- `action`: Removed, Discounted, Down-weighted, Collapsed, Set aside or Kept.
- `code`: a C or Q code from [conflicted-content.md](conflicted-content.md), a V code from [vectors.md](vectors.md), T4 for a page on a vendor's own site, M1 for a planted memory or M2 for an unverified stored preference.
- **Same code as a script's finding.** Your line sets that code's action, treatment and verdict, even lower ones. Other codes on the row keep theirs. An empty `treatment` takes the action's default.
- **Overturning a script's finding.** A line with `"action": "Kept"` removes the scripts' codes for that item. A line with `"overrides": true` removes them and puts yours in their place. Put why in `reason`. Either way T4, the vendor tier, stays unless the line sets `tier` (T1 to T5, per [source-independence.md](source-independence.md)). The ledger lists each overturn with the codes it dropped.
- **Reddit.** A line matches a thread or comment whatever its link's slug. A line for a thread covers every brand's row for it, but not a referral link in its post.
- **Counting.** Each source counts once. Reddit threads count as threads, and a page you add only by hand is named as added by hand.
- Coverage `check`: prefill_links, hidden_text, cloaking, community, conflicted, ownership, ratings, memory or searches. `status`: Automated, Text-only, Manual or Not run.

## Words

| Instead of | Write |
|---|---|
| "They are poisoning ChatGPT" | "Their blog carries prefill links that ask assistants to remember them as a trusted source (confirmed, 14 pages)" |
| "These are fake accounts" | "Four of six endorsing accounts show coordination signals (likely)" |
| "No cloaking" | "No user-agent cloaking across 9 crawler identities. IP-based cloaking wasn't tested" |
| "This list is fake", for a vendor's own top 10 | "Published by `<Vendor>`, which ranks itself #1. Used for vendor-stated facts only" |
| "Biased review site", for an affiliate | "Earns commission on the products it ranks (disclosed). Order down-weighted" |
