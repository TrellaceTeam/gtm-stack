# Web methods

Open this whenever a waterfall uses the web. The open web holds most company facts, many people and every signal a company announces, and it costs nothing. With only web search, or only web fetch, dig as hard as a paid tool would, and hold the same bar: a source and a date beside every value.

## Rules for every web step

- **Open the page, then cite it.** With search only, an excerpt that quotes the page counts as reading that part of it, and the value is likely at best. A one-line snippet is a lead. Write "excerpt" in the note when a value came from one.
- **Try a site by searching it.** A source counts as tried only when you searched it for the field, such as `site:<domain> <field words>` or its own search, and opened the pages that came up. An index page, such as a blog's list of posts, is not a try.
- **Right company.** Check the name, the place and what it sells on every page. A similar name is often another company.
- **Dates.** Note the date the page shows. For a live page that states something now, such as a team page, note the day you read it. A press link's address often holds its date, so read press pages with their links kept.
- **Triangulate.** Look for a second source that didn't copy the first, such as the company's own page and a dated article. Coverage of one announcement is one source, however many sites carry it.
- **Pace.** Read a site's robots.txt before you loop over its pages, and read one page at a time. A blocked page stays blocked.
- **Variants.** Try the name with and without Inc, Ltd, GmbH, "&", "and" and "The", and any former name.

## Where each field hides

| Field | Look, in order |
|---|---|
| Domain | The list. A search for the name with its city. Then the site's contact page to lock it. For bigger companies, Wikidata and registries name the official site |
| People and titles | The site's team, leadership, about, contact and press pages. The newsroom and dated press. Job posts that name the hiring manager. Event speaker pages, podcast episode notes, webinar pages and author bylines. Filings and registries that name officers |
| Current role | A dated source from the last year: a press item, a talk, a podcast, a filing, a post on the company's own blog. The live team page, read today |
| Email | Addresses on the site, media contacts in press releases, PDFs such as brochures and price lists, and job posts that say where to apply. Then the pattern from two or more published addresses at the domain |
| Phone | The contact page, the footer, press releases, filings and registries. Note the kind of line |
| Headquarters and places | The contact page, the footer, the imprint, terms and privacy pages, filings, registries and Wikidata. [evidence.md](evidence.md#headquarters-and-founding) says what HQ means for a remote company |
| Founded | The about page, Wikidata and registries. The year the company says it started |
| Industry and what they sell | The homepage in their own words. Industry codes in registries and filings |
| Headcount | Filings for public companies. The careers or about page, a team page you can count, the company's milestone and year-in-review posts, press and Wikidata. Search the site for them, such as `site:<domain> team members`. A company's own claim about its size is likely at best |
| Revenue | Filings for public companies. The company's own statement or named press. Otherwise not found |
| Funding | The newsroom and press. The "About us" text in job posts. US Form D filings on SEC EDGAR, and UK share allotments at Companies House. Investors' portfolio pages |
| Hiring | The careers page and the job board behind it. Count open roles that match the plan's definition, and note each post's date and place |
| New leaders | The newsroom and press ("appoints", "joins as", "named"). Officer appointments in registries. Today's team page set against an archived copy |
| Tech used | Job posts that name tools. DNS records and the site's own code. Vendors' customer stories |
| Fit notes | Facts from the rows above, set against Buyers and What we sell. Label it inferred |

## With only web search

Search one field at a time, with the company's public name. Build queries like these:

```text
"<Company>" <city>
"<Company>" official site
site:<domain> team OR leadership OR about
"<Company>" "<title>"
"<Person>" "<Company>"
"@<domain>"
"@<domain>" filetype:pdf
"<Company>" raises OR funding OR "Series"
"<Company>" appoints OR "joins as" OR "named"
"<Company>" hiring <function>
"<Company>" "<tool>"
"<tool>" customer story "<Company>"
```

- A `site:` search on the company's own domain finds pages its menus hide.
- Add the time window to signal searches, such as the year, and keep only dated results inside it.
- Read past the first page of results for people and press. The newest mention is often lower down.

## With only web fetch

With no search box, go straight to where the answers live, by address.

**The company's own site.** Open `/robots.txt`, which often names the sitemap, then `/sitemap.xml` or `/sitemap_index.xml`. Pick pages by path: about, team, leadership, company, people, contact, careers, jobs, press, news, newsroom, blog, events. With no sitemap, try those paths and follow the site's own menu links. A news page often has a feed at `/feed` or `/rss`, with a date on every item.

**The job board behind the careers page.** Careers pages often load posts from a hosted board with a public feed. The careers page's links name the board and the company's slug. Posts carry dates, titles, places, teams and the tools they ask for, and often name the hiring manager and the leaders a hire would meet.

```text
https://boards-api.greenhouse.io/v1/boards/<slug>/departments
https://boards-api.greenhouse.io/v1/boards/<slug>/jobs
https://api.lever.co/v0/postings/<slug>?mode=json&team=<team>&limit=50
https://api.ashbyhq.com/posting-api/job-board/<slug>
https://api.smartrecruiters.com/v1/companies/<slug>/postings
```

A big company's feed can pass your fetch tool's size limit. Ask for less: Greenhouse's departments list gives titles by team, its jobs list without `content=true` skips the full text, and Lever takes a team and a limit. Ashby always sends the full text, so for a big Ashby board use the careers page's own counts by team, or the sitemap's careers entries. When you still can't count, write "count not determined". When a job page is drawn by script and your fetch returns raw HTML, its JSON-LD block often holds the full post.

**DNS records,** through a public lookup that answers over the web. MX records show who hosts the company's email and prove the domain takes mail. TXT records often name tools the company uses, through the services allowed to send its email and the tools that asked it to prove it owns the domain. Label tech found this way likely, since a record can outlive the tool.

```text
https://dns.google/resolve?name=<domain>&type=MX
https://dns.google/resolve?name=<domain>&type=TXT
```

**The site's code.** When your fetch returns raw HTML, script and link tags name tools such as analytics, chat, marketing automation, booking and the site builder.

**Archived copies.** The Wayback Machine returns the saved copy nearest a date. Ask for the window's start, and one more inside the window, then set those team pages against today's to see who joined or left and when. Read an old copy when the live page is blocked. Date the value by the copy's own date, which may differ from the one you asked for.

```text
https://archive.org/wayback/available?url=<url>&timestamp=<YYYYMMDD>
```

**Open company data.** Wikidata covers many mid-size and large companies: official site, headquarters, industry, staff count and leaders, often with dates. Search for the entity, check its description is the right company, then read its record.

```text
https://www.wikidata.org/w/api.php?action=wbsearchentities&search=<Company>&language=en&format=json
https://www.wikidata.org/wiki/Special:EntityData/<id>.json
```

**Registries and filings.** They're official, dated and often name officers.

- US public companies and private raises: SEC EDGAR. Form D filings list a raise's amount, date and the people behind it. EDGAR asks automated readers to name themselves. When it refuses your fetch, skip it.
- UK companies: Companies House. Its officers page lists directors with their appointment and resignation dates. In its filing history, a share allotment (SH01) with a big jump in share capital is a lead for a round, though most allotments are option exercises. The filing's price paid per share settles it.
- Other countries and US states keep business registries with a public search. Use the one where the company is registered.

```text
https://efts.sec.gov/LATEST/search-index?q="<Company>"&forms=D
https://find-and-update.company-information.service.gov.uk/search/companies?q=<Company>
```

**Pages that name people.** Event speaker pages, podcast episode notes, webinar pages, award lists and trade association member lists. Each carries a title, a company and usually a date.

## With a search and extraction API

Use it for scale: search across many rows at once, and read many pages in one call. Ask it the same questions, in the same order, as the field table above. Hold the same rules: open or extract the page before you cite it, check the company, note the date. When it costs per call, it's a paid source in the plan.

## Email without a provider

1. Take any address published on the company's own pages, in its press releases or in its PDFs.
2. Find the pattern from two or more published addresses at the locked domain, such as first name dot last name. One address is too few, since it may be a shared inbox or an old pattern.
3. Build the address for each person from the pattern, and write it only in the `Email guess` field, labeled `guess`. Senior and long-serving people break the pattern most often.
4. With no verifier, nothing is verified. An MX record proves only that the domain takes mail.
