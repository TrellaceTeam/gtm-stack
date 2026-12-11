# Source independence

How much each source counts toward a recommendation, and when a claim is corroborated. Open this at step 5, before you rank. Rank by what independent evidence supports, never by how often something is said.

## Tiers

| Tier | Description | Examples | Weight |
|---|---|---|---|
| T1 Independent and accountable | Named authors or institutions with something to lose if wrong and no stake in the outcome | Regulators and court records, standards bodies, peer-reviewed research, reputable press with a corrections policy, reproducible third-party benchmarks, public incident and status histories | 1.0 |
| T2 Independent, individually verified | Practitioners with a track record and no visible tie to the vendor | Established forum or Reddit accounts that pass the V5 checks, customers' engineering blogs and conference talks, open issue trackers | 0.6 |
| T3 Semi-independent | Independent platforms where vendors can influence volume or placement | Review platforms with vendor-invited or incentivized reviews, analyst reports with vendor relationships, integration marketplaces, community lists with sponsors | 0.4 |
| T4 Interested | Parties with a stake | The vendor's own site, docs and blog, competitor content, affiliate comparison sites, sponsored and partner content | 0.1 (facts only) |
| T5 Suspect | Any source with manipulation signals | Hidden text or injection, AI-only content, astroturf flags, undisclosed common ownership, fake-review indicators | 0 (report it) |

- T4 sources are still the best source for what the vendor claims: features, pricing, certifications and terms. Label these "vendor-stated" and verify the ones that matter, for example by asking for the actual SOC 2 report or checking the date on the public pricing page.
- Analyst firms are independent in method but often have commercial ties to the vendors they cover. Note sponsorship where it's disclosed.
- A source moves to T5 the moment it fails a check, whatever its usual tier.

## Tiers and screen.py weights

screen.py gives each page an evidence weight, built as [conflicted-content.md](conflicted-content.md#weights) describes. Use the lower of the tier weight and that weight. In practice, self-ranking lists, vendor comparisons, press releases and commissioned research behave as T4, affiliate rankings as T3 at best, sponsored placements and paid awards as zero, and anything classed as manipulation as T5.

## Corroboration

A claim about quality, fit or reputation is **corroborated** when it rests on:

- two or more T1 or T2 sources with different owners, or
- one T1 source plus two or more T3 sources.

Label anything else **uncorroborated** and say what would settle it.

## Count each owner once

- Syndicated or near-identical articles count once.
- Coordinated community posts (the same campaign signals) count once, then move to T5.
- Several pages on one domain count once per claim.
- Engines citing each other, or citing the same underlying page, count once.

## Negative evidence

Credible negative evidence is costly to fake and deserves weight: outages in status histories, breach disclosures, lawsuits, regulatory actions and consistent complaints from established accounts. Competitor sabotage exists too (V10), so apply the same independence checks to negative claims as to positive ones.

## Recency

Software, pricing and support quality change, and a two-year-old review describes a different product. Prefer evidence from the last 12 months in fast-moving categories, and say when the best available evidence is older.

## Screening questions for a source you classify by reading

- Who owns or funds it, and is that disclosed?
- Does it rank its own owner first?
- Does it carry affiliate links or sponsorship labels?
- Do its authors exist outside this site?
- Do the same tracking IDs appear on a vendor's site?
- For community posts, do the accounts pass the V5 checks?
- Is the claim specific and checkable, or generic praise?
- Is it a vendor's own list, an affiliate ranking, sponsored, commissioned, a press release or insider-written?
- Is it stale, year-bumped, templated or undated?

Every source you discount or set aside goes into the ledger.
