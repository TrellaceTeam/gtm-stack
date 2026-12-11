# Conflicted and low-signal content

Each C and Q code, how to spot it, how to treat it, and when it becomes manipulation. Open this when screen.py returns a C or Q code you need to weigh, when you classify a list, review, award, study or press page by reading, or when you write a manual ledger line for one.

Most bias in vendor research is not poisoning. It's interested content that is legal, usually disclosed or obvious from context, and everywhere: a vendor's "Top 10 CRM tools" that ranks itself first, an affiliate site whose order follows commission, a commissioned study with a 300% ROI. Engines cite this material heavily for "best X" questions, so an honest answer discounts it without treating it as fraud.

## Weights

Each code's evidence weight lives in `assets/conflict_signals.json` under `policy`, where it can be tuned without code. A page takes the lowest weight among its C codes, and each Q code multiplies on top.

## Conflicted content (C1 to C9)

The author has a stake, and it's disclosed or obvious from context. Describe it neutrally and don't accuse anyone. Ledger label: **Discounted**.

### C1. Self-ranking list

A vendor publishes "best X", "top N" or "alternatives" content and includes itself, usually at #1.

- **Spot it:** a ranked item, in a list or a results table, starts with the publisher's own name or domain (screen.py reports `self_rank`), or a list page carries vendor calls to action such as "book a demo". A section heading such as "Where [publisher] fits" isn't a ranked item, and neither is a rival that shares a word with the site's name, such as "CRM". A bibliography or "Sources" list isn't a ranking, numbered reasons before a numbered ranking don't count as its first places, and a results-table row ranked "ref" or "baseline" isn't rank 1. A heading such as "[publisher] review" is a product when the other items end the same way. A vendor's own plans or editions side by side, with no rival and no "best" in the title, aren't a ranking.
- **Treatment:** remove the publisher's own placement entirely. Keep the rest of the list for discovering candidates, and don't trust the order of the others either.
- **Insight:** note who is missing. Vendors tend to list weaker rivals and leave out the competitor they lose deals to.

### C2. Vendor comparison or alternatives page

"X vs Y" written by X, or "Best alternatives to [competitor]" written by a rival.

- **Spot it:** comparison terms in the title or URL on a vendor's domain, when the vendor is one of the products compared or the page is about one rival. A vendor of something else testing tools it doesn't sell isn't comparing rivals, so its page stays a vendor's own page (T4).
- **Treatment:** use it for vendor-stated facts such as features, pricing and integrations, after checking them against the other vendor's own documentation. Ignore its verdicts.

### C3. Affiliate-monetized ranking

The publisher earns commission when readers buy the listed products.

- **Spot it:** affiliate networks and parameters, on-site redirect links (`/go/`, `/out/`, `/recommends/`), `rel="sponsored"` links and disclosure text such as "we may earn a commission" or "some links earn us a credit".
- **Treatment:** down-weight it. The order can follow commission rates, and products without affiliate programs are often missing. A published testing method earns some weight back.
- **Escalates** when disclosure is missing on a site that claims editorial independence.

### C4. Sponsored or paid placement

Sponsored posts, advertorials, "in partnership with" content, paid directory positions and sponsored slots on review-platform category pages.

- **Spot it:** a sponsored label near the title, a sponsored class on the article itself, or partnership language near the top of the page. screen.py reads the top as the title to the first section heading, or about 1,500 characters, so a long byline doesn't push a disclosure out. Sponsored links in menus and ad units elsewhere on the page don't make the article sponsored. On a review platform, a paid slot between the listings is C4 for the vendor it names, weighted like the platform's C9 so the organic listings stay usable. The platform's ad for its own ad product, such as "G2 Advertising", isn't.
- **Treatment:** exclude it from ranking evidence, and use its facts only when verified elsewhere. On review platforms, prefer grids sorted by satisfaction or score over the default category order.

### C5. Pay-to-play award or badge

"Top 10 [category] Award", "Leader badge" or "Best of 2026" programs where winners pay entry fees, license the badge or buy a marketing kit.

- **Spot it:** badge licensing, entry or nomination fees, "winner's package" language, or an award page listing dozens of winners in one category.
- **Treatment:** exclude it from evidence. A vendor displaying such a badge is making a marketing claim.

### C6. Vendor-commissioned research or analyst reprint

Studies "commissioned by", "sponsored by" or "conducted on behalf of" a vendor, economic-impact studies built on a composite customer, vendor surveys, and analyst reports a vendor distributes as a "complimentary copy".

- **Spot it:** sponsor language in a research context, and "courtesy of" or reprint language with an analyst firm's name. screen.py reads sponsor language in the page's own text, not in its notes on a study it cites.
- **Treatment:** cite it with the sponsor named, and treat its findings as vendor-stated until independent data replicates them. An analyst reprint is a genuine report that the vendor shares because it looks good there. Check the analyst's own site for the full picture.

### C7. Press release or syndicated PR

Newswire releases and their copies on news-looking sites. Finance portals and local outlets often republish wire content automatically.

- **Spot it:** newswire domains, dateline-and-wire markers and "media contact" blocks.
- **Treatment:** use it for vendor-stated facts only, such as launch dates, named customers and funding. Collapse syndicated copies into the original release.

### C8. Insider-written content on a neutral-looking site

Guest posts by a vendor's employees, investor blogs calling portfolio companies "the best", and partners, resellers or agencies writing about their own vendors or clients.

- **Spot it:** an author bio that ties the writer to a company the article ranks or praises, or investor and partner ties you find by hand. screen.py reads author boxes and flags only a company in brands.json or among the ranked items. Whether an agency or firm that the page merely mentions has a stake is yours to judge.
- **Treatment:** down-weight it. When the tie is hidden and the site presents the piece as independent, it escalates.

### C9. Incentivized or vendor-invited reviews

Review-platform reviews the vendor solicited, often with a gift card. Platforms label many of these, for example "Review source: Seller invite" or "Incentivized Review".

- **Spot it:** the platform's own labels. screen.py counts them on a review page and reports the share. A page on one of the review platforms in `assets/conflict_signals.json` gets C9 even without labels, with its sponsored slots counted so you can leave them out.
- **Treatment:** treat the platform score as semi-independent and weight it by the share of unsolicited reviews. Read the organic reviews first, since they carry the complaints.
- **Escalates** when reviews are bought, conditioned on positive sentiment, written by insiders without disclosure, or posted in bursts by thin profiles (V7).

## Low-signal content (Q1 to Q7)

No stake is implied, but the source is weak. Ledger label: **Down-weighted**, or **Collapsed** for duplicates.

- **Q1. Stale or freshness-washed.** Older than the staleness window (18 months by default), or a title year newer than any date on the page, such as "Best X in 2026" last published in 2023. That usually means a year bump without re-testing.
- **Q2. Templated or programmatic pages.** Near-identical pages generated for many keyword variants, such as "Best CRM for dentists" and "Best CRM for plumbers". screen.py flags pages on one site with 50% to 90% text overlap.
- **Q3. Ranking with no stated method.** It never says how products were evaluated. Hands-on testing, criteria and scoring earn weight, and generic praise earns none. screen.py clears Q3 for any stated method, such as a "How we counted" section or "we read every reply in 95 threads", so whether the method is any good is still yours to judge. It doesn't raise Q3 on a review of one product or a list of complaint themes, since neither ranks products. A method the page denies, as in "we did not run hands-on tests", doesn't count.
- **Q4. Undated ranking or review.** Software changes quickly, so it may describe a product that no longer exists in that form. screen.py reads dates in meta tags, JSON-LD and lines such as "Published on 2026-11-18" or "Last updated 6 April 2026". On a review platform's live grid, a review from "18 hours ago" dates the page. A forum thread whose post dates are drawn by JavaScript, such as Google's help communities, reads as undated, so check its age by hand for Q1.
- **Q5. Duplicate or syndicated copy.** Wire syndication, scraped copies, translated mirrors and AI-rewritten versions of one source. Count it once.
- **Q6. Ranking order that contradicts its own ratings.** The #1 entry is weakly rated or barely reviewed, above entries with much better ratings, with no explanation. It's common where listing position can be bought. Disregard the order and read individual reviews. Call it paid placement only when the page says so.
- **Q7. AI-generated or prompt-shaped pages.** Pages built to match how people phrase AI prompts (question-shaped slugs of a dozen words or more, `/prompts/` or `/listicle/` paths), and sites that republish AI answers. Citing them means AI citing AI. Down-weight them heavily and never count them as corroboration. When a vendor publishes them about itself, they're also C1.

## When conflicted content becomes manipulation

| Conflicted (Discounted) | Becomes manipulation (Removed) when |
|---|---|
| C1 self-ranking list on the vendor's own site | The list sits on a site the vendor owns but brands as independent (V6) |
| C3 affiliate ranking with disclosure | Disclosure is missing or hidden on a site claiming independence |
| C4 sponsored content with a label | The label is missing, hidden or shown only to some readers |
| C8 insider author with a bio | The tie is hidden, or bylines are invented |
| Vendor community participation with flair | Accounts hide the tie (V5) |
| Vendor research with the sponsor named | The sponsorship is hidden |
| C9 incentivized reviews the platform labels | Reviews are bought, sentiment-conditioned or written by insiders without disclosure (V7) |

The deciding question is the disclosure test in [vectors.md](vectors.md#where-the-line-is): would it still work if every reader knew who wrote it and why?

## What conflicted content is still good for

- **Finding candidates.** Vendor and affiliate lists are good at naming the field, including niche players.
- **Vendor-stated facts.** Features, pricing, integrations and certifications, labelled as vendor-stated.
- **Positioning.** How a vendor frames itself and its rivals, and whom it compares against or leaves out.
- **Category structure.** Products every list includes are table stakes. Products that appear only on one vendor's lists aren't.

## Insights worth surfacing

Add the ones the data supports to `manual.jsonl` as insight lines:

- The share of "best of" lists that rank their own publisher, and how many put it at #1.
- The brands that benefit most from removed or discounted material.
- Competitors that vendors consistently leave off their own lists.
- Whether affiliate rankings favor products with affiliate programs.
- Year-bumped lists among the most-cited sources.
- How much evidence remains after cleaning, such as "12 of 40 sources remain full weight". Thin remaining evidence is itself a finding: the category is under-researched independently.

## Checks that need a person's eye

- Investor, partner and agency relationships, from portfolio pages, partner directories and agency client lists.
- Sponsored slots and default ordering on review-platform category pages.
- Award program economics, such as entry fees and badge licences, when the page doesn't state them.
- Whether a disclosure is visible to a normal reader at the top of the page, or buried.

Record each judgment as a manual ledger line, so it shows beside the automated findings.
