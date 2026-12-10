# Evidence

Open this at step 3 for the labels a bar can use, and at steps 4 and 5 while you work. For company facts alone, read Lock the company, Labels in practice, Headquarters and founding, Signals and funding, and Conflicts, and skip the rest.

## Lock the company

Every email and every source keyed on a domain depends on the right domain, so prove it before anything uses it. A domain is locked when every check that applies passes:

1. **It names itself.** The company's name, or a plain short form, is on the home, about or contact page. A directory listing or a page on a shared platform isn't the company's site.
2. **It says something only this company would.** Its street address, phone or a named leader, on its own pages. When the site names none of these, an independent page that names a leader and links to the domain, such as a customer story or an investor's page, can lock it.
3. **It's in the right place.** The city, region or country matches the list, when the list gives one.
4. **It isn't taken.** No other row in this run already uses it for a different company.

Write the domain as its own field, with the page that proved it as the source. A locked domain is likely. It's confirmed when a registry, a filing or Wikidata also names it.

| Trap | What it looks like | Do |
|---|---|---|
| Parked lookalike | The list's domain is for sale, and the company lives at a close variant | Find the real site from the company's own links, listings or a search with its city |
| Same-name company elsewhere | The domain belongs to a business with the same name in another place or trade | Check the place and the business. When you can't find the right one, the domain is not found |
| Sister company | A parent, a sales arm, a distributor or a subsidiary shares the name or the domain | Find which one employs the buyer, and treat the others as separate companies |
| Mail on another domain | Staff write from a different domain than the website's | Check the contact page and published addresses. Write the mail domain in the note |

When a domain won't lock, write a finding for the field `Domain` with a blank value, the label `not found`, and a note that says what would settle it, such as "call the main line and confirm the website". Build no email on a domain that failed a check.

## Labels in practice

- **Company facts.** The company's own current page is one good source, so likely. An official record, such as a filing or a registry, or two independent sources, makes it confirmed. A company's claim about its own size or results is likely at best.
- **A person's role.** Confirmed needs two independent sources, at least one dated in the last year. The company's live team page alone is likely. A data provider's title alone is unsure, since providers copy each other and go stale.
- **Excerpts.** A value seen only in search excerpts is likely at best. Confirmed needs at least one page you opened.
- **Ranges.** A range that spans sourced figures takes the label of its weakest source. Inferred is for a value you work out from other facts, such as a fit note, and only when the person asked for one.
- **One official record.** When a single official record settles a value, write "official record" and its name in the note, so the check script accepts confirmed on one source. A third-party copy of a registry counts when it shows the registry number.
- **Independence.** Two pages on the company's site are one source. Several data providers are one source. Directory and profile sites are data providers too, even when the company edits its own profile: Built In, Crunchbase, PitchBook, Tracxn, Dealroom, Craft, Owler, Glassdoor, ZoomInfo's public pages and the like. Coverage of one announcement is one source, however many outlets carry it. A company page that links an article is the company's page, so open the article to count it as a second source. The company's site, a dated article and a filing are three.
- **Names.** Write a name as its own page spells it.

## Headquarters and founding

- **HQ** is the main office the company names, on its contact page, footer or legal pages. A registered address that differs goes in the note.
- **A remote company's HQ** is its legal or registered address, from the imprint, privacy policy, terms or a registry, with "remote" in the note. Many remote companies use the same mailbox address, so don't read it as an office.
- **The current legal page wins.** The address on a remote company's current terms, privacy page or imprint beats older company pages and every profile. Put the others in the note. Apply this the same way to every row.
- **A dateline is not an HQ.** A press release's city line says where the news was filed.
- **Founded** is the year the company says it started, with the incorporation year in the note when it differs.

## Signals and funding

- **Dates.** A signal's date is the event's date. Put the day you read it in the note.
- **Not found.** For a signal with no event inside the window, the value is blank and labeled not found, and the note gives the latest event you saw and its date, even outside the window.
- **Hiring.** Settle in the plan which roles count, such as whether sales engineers and account managers count as sales. When a job feed is too big to count, write "count not determined" in the note, never a guess.
- **New leaders.** A leader gone from a page with no successor named is a change, not a new leader. Label it unsure, give the dates of both copies you compared, and say what would settle it.
- **Funding** is the latest primary equity round, with its date. "Latest" has no window. With no outside equity, write Bootstrapped. Tender offers, secondary and founder share sales, and debt aren't rounds, and data providers often label them as rounds. Note any that came after the last round.
- **A confirmed round** needs two of: the company's own post, a lead investor's own post, or a filing such as a Form D. Press coverage of the announcement counts as one source with the announcement, however many outlets carry it. The company's post alone is likely.
- **Latest.** A "latest" value is confirmed only when the round is confirmed and a dated search for anything newer found nothing. Say in the note what you searched.

## Is the person still there

A real person in a role they've left is the most common bad row. For each person you keep:

- Find the newest dated evidence that they hold the role here today.
- Look for signs they've left: a live job post for their seat, a newer page naming someone else in it, an announcement of a successor, or a data provider showing a new employer or an end date. Any one makes the role unsure at best, with the sign in the note.
- When it's settled, try once to break it. Assume the person has left and search for proof. Keep the person only when that search finds none.
- When the list names a person and you find they've left, keep their row, blank the role's value, and say so in the note, with the source. Add whoever holds the seat now as a new contact row when the person wants people found.

## LinkedIn URLs

Never fetch LinkedIn or X, or copies of their pages on other sites. Every fact in a search excerpt from them, such as a title, a headcount or an email, is a lead to confirm on a page you can read. A profile URL as a value is:

- **likely** when a page the person or company controls links it, cited as that page
- **confirmed** when two such pages link it
- **unsure** when only a search result shows it. Cite the result's URL as its source.

## Emails

| Label | Means |
|---|---|
| verified | A verifier said the mailbox exists |
| unverifiable | A verifier ran and couldn't tell, such as on a server that accepts every address, or one that wouldn't answer |
| published | On a page you read. No verifier ran |
| provider | A data provider returned it. No verifier ran |
| unchecked | It came with the list or from the CRM, and nothing has checked it |
| not found | No address you can stand behind |

The labels run from strongest to weakest, so a bar of `published` also takes `unverifiable` and `verified`.

- **Verify every address you keep,** whatever found it, when a verifier is in the plan. That includes published ones and those that came with the list. A verified email cites the verifier as `verifier:<name>`, beside the source that found it.
- **Invalid.** Leave the email field blank, label it not found, and put the failed address in the note.
- **A guess** comes from the domain's pattern, seen in two or more published addresses. It goes only in the `Email guess` field, labeled `guess`, and never in the email field. When a verifier says valid, write it in the email field as verified. Label `Email guess` as `not needed` when the row has an email or the person didn't ask for guesses.
- **Whose address.** The email field holds the person's own work address. Put a shared inbox, such as `sales@`, in a company email field, and a personal address in the note, unless the person asked for them. Never use an address that belongs to another named person.
- **Old addresses.** A published address more than a year old, or from before a role change, stays published, but its note says so, and step 7 lists it to settle by hand.
- **Placeholders.** Drop addresses such as `doe@`, `jdoe@`, `jsmith@`, `john.smith@`, `test@`, `example@` and `firstname.lastname@` on sight. They come from templates and spread through scraped data.
- **Hidden addresses.** Leave an address a site hides, such as behind an email protection script. Don't decode it.
- **One address, one row.** When two rows share an address, one of them is wrong. Find which.

## Phones

Note the kind of every number: direct, mobile, department, front desk or switchboard. Take the main line from the company's own site. A direct line needs a page that publishes it, or a data provider that returns it. A mobile number from a provider is personal data, so keep it only when the person asked for mobiles.

## Conflicts

The value holds the best-supported version, or a range for a number. The note gives each side with its source, and what would settle it. Then label it:

- **unsure** when independent pages disagree and no official record settles it.
- **likely** when a dated first-party page disagrees only with data providers. A data provider never outvotes a dated page. Put the providers' figures in the note.
- **likely** when the newest dated source is the person's or the company's own statement, and every contrary source is older or undated.

Drop a figure that's ten times or more off from the rest, such as a provider's headcount in the thousands for a team of thirty, and name it in the note.
