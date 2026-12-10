# Sources

Open this at steps 2 and 3: how to find and test each kind of source, what each tends to cost, how to order them, and what to do when one fails.

## Find what's here

- **Tools and connectors.** Read your tool list and each tool's description. The description says what a tool returns, what it takes in and whether it charges. A connector may hold several tools, such as a finder and a verifier.
- **Keys.** When you can run commands, list key names only, never their values. In a shell such as bash:

  ```bash
  env | cut -d= -f1 | grep -iE 'key|token|secret'
  cut -d= -f1 .env 2>/dev/null
  ```

  In Windows PowerShell:

  ```powershell
  Get-ChildItem Env: | Where-Object Name -match 'KEY|TOKEN|SECRET' | Select-Object -ExpandProperty Name
  Get-Content .env -ErrorAction SilentlyContinue | ForEach-Object { ($_ -split '=')[0] }
  ```

  Match each name to its provider, then read that provider's API docs for its calls, its pricing and a call that spends nothing.
- **The CRM.** A connector, or an export the person gave. Read it only.
- **Code and files.** Try to run `python --version`, then `python3 --version`, in a shell or a code tool. A chat app's code tool counts, and step 6 needs it. Try to write a file in the project folder.

How to connect a missing source, for the proposal:

- **Claude.** Customize, then Connectors.
- **ChatGPT.** Settings, then Plugins.
- **A coding agent.** The provider's MCP server, or its key saved in the environment or a `.env` file that Git ignores.

A new connection may show up only in a new chat. Then follow the skill's Continue a run section.

## Test before you trust

- **A provider.** Make its free call, such as an account, credits or usage endpoint, and note ok, auth failed or rate limited. Only the command that makes a call reads the key, such as `curl` with the key taken from the environment. When a provider has no free call, use its cheapest call on a row you'd look up anyway, and count it in the spend.
- **Web search.** Search for the first company's name.
- **Web fetch.** Open the first company's site and note four things. Does it return the raw page or a summary, since a summary loses names, numbers and page code? Do links survive, since a press link's address often holds its date? Does a PDF open? How big a page can it take before it fails or cuts off, such as a large sitemap? Plan around each limit.
- **An extraction API.** Run one search and one page read on the first row.
- **A tool the app provides,** such as a search tool built into the chat app. It may bill the person, someone else or no one. Say who pays when you can tell, and ask in the plan when you can't.

## Kinds of source

These vendors are examples of each kind, not picks. Check each one's current pricing and terms before you use it.

| Kind | Fills | Usual cost | Watch for |
|---|---|---|---|
| The list | Whatever it holds | Free | A claim to check, never proof. Source `input` |
| The CRM | Known contacts, owners, customers, open deals | Free | Values carry the record's last-updated date, and go stale |
| Web search and fetch | Domain, people, company facts, signals, tech, published emails and phones | Free, but uses time and plan limits | The deepest free source. See [web-methods.md](web-methods.md) |
| Search and extraction API, such as Parallel, Exa, Firecrawl or Tavily | The same as the web, across many rows at once | Per search or per page | Same evidence bar as the web |
| Email finder, such as Hunter, Findymail or Prospeo | Work emails, the domain's pattern, people at a domain | Credits per found email, often nothing on a miss | Lock the domain first |
| Verifier, such as ZeroBounce, NeverBounce or Kickbox | Whether a mailbox exists | Per check | The only route to a verified email. Cite it as `verifier:<name>` |
| People and company data, such as Apollo, People Data Labs or ZoomInfo | Titles, emails, phones, headcount, industry | Credits per record | They copy each other. A title is a lead |
| Phone data, such as Lusha | Direct and mobile numbers | Credits per number, often the dearest | Note the kind of line |
| Signals and tech data, such as Crunchbase or BuiltWith | Funding, hiring, tech used | Per record or a subscription | Dates matter. Check the record's date |

## Order

- **Lock first.** A source keyed on a domain returns whoever owns that domain. On a wrong domain, every row it returns is real and wrong.
- **Then what they have, then free, then paid.** Rank paid sources by cost per useful result: the price per call divided by the share of calls that return a value good enough to keep. After the pilot, rank again on the real numbers.
- **A source that charges on a miss** goes after one that doesn't, at the same price.
- **Fit the field.** Put a paid source first when the web rarely holds the field, such as a personal work email or a direct phone, and the person values time over credits. Treat a plan they already pay for with no charge per call as free, after they confirm it.
- **One field, one stop.** A field stops at the first source that meets its bar. The one exception is the verifier, which checks every email you keep.
- **No paid second opinions from the same lineage.** A second people database rarely confirms the first, since they copy each other. Confirm a role on the web.

## Cost estimate

Take each price from the source's pricing page or its tool description, read today, or from the person. For each paid source, multiply its price per call by its calls per row. "At most" assumes every row reaches it, so say that earlier sources usually settle some rows first. Show credits, and money when the pricing page gives it. Write the credits each call spent in the finding's `credits` column, so the summary totals spend per source. They count against the first `provider:` or `verifier:` in the finding's source. When the provider has a usage endpoint, trust it over your count.

## When a tool fails

| What happens | Do |
|---|---|
| An auth error, such as 401 | Stop using that source. Tell the person which one, and where its key should be. Never print the key |
| A rate limit, such as 429 | Wait, then try once more. A second failure ends that source for the run. Say so |
| A page returns 403, a bot check or a sign-in | It's blocked. Take nothing from it, and find the fact elsewhere |
| A verifier says accept-all for a whole domain | Label every address there unverifiable, and move on |
| A fetch returns a summary, not the page | Say so in the note. A name or number from a summary needs a second page read in full |
| The same failure twice | Stop and tell the person, in place of inventing a workaround |
