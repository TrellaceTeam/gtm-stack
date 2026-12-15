# GTM Stack

Go-to-market skills for founders and CROs who run sales using Claude, ChatGPT, or other coding agents.

A skill is a set of written instructions your AI assistant follows. Each one here comes from a skill we use in our own work. They're plain text, so read them, change them and make them yours.

| Skill | Say | You get |
|---|---|---|
| [gtm-profile](skills/gtm-profile/SKILL.md) | "Set up my GTM profile" | One file on what you sell, who buys and how you sell, which every skill here reads first |
| [meeting-prep](skills/meeting-prep/SKILL.md) | "Prep my next call" | A note to run the call from: what was said and promised last time, who's new, an agenda with lines to say, and one next step |
| [call-coach](skills/call-coach/SKILL.md) | "How did my call go? Draft the follow-up" | A graded review with exact quotes and timestamps, what each side promised, and the follow-up email |
| [game-tape-review](skills/game-tape-review/SKILL.md) | "Prep a game tape review for Monday" | A run sheet of short clips from your team's own calls, with links, exact quotes and questions for the room |
| [research](skills/research/SKILL.md) | "Do a competitor analysis of our two closest rivals" | A report where every claim links to its source |
| [honest-recommendation](skills/honest-recommendation/SKILL.md) | "Which CRM should we buy?" | A shortlist ranked on independent evidence, and a ledger of the paid, self-ranked and planted sources it set aside |
| [enrichment-waterfall](skills/enrichment-waterfall/SKILL.md) | "Add emails to this list" | Your list back with the fields you asked for, such as contacts, verified emails, company facts or signals, each with its source and date |
| [html](skills/html/SKILL.md) | "Turn this into a one-page HTML" | One file that opens offline and prints cleanly: a page, a research explorer, a flow, a timeline or an org chart |

## Install

Pick one. Then start a new chat and say "Set up my GTM profile", or go straight to "Prep my next call".

Each skill also comes as a ZIP, for the steps that need one: [Skill downloads](https://github.com/TrellaceTeam/gtm-stack/releases/tag/skills).

<details open>
<summary><strong>Claude</strong></summary>

**Paid plans.** Open **Customize**, then **Plugins**. Click **Add**, then **Add marketplace**, then **Add from a repository**. Enter `TrellaceTeam/gtm-stack`, then add **gtm-stack**. It also shows up in Cowork and Claude Code.

**Free plan.** Download a ZIP. Open **Customize**, then **Skills**. Click **+**, then **Create skill**, then **Upload a skill**. Code execution has to be on, under **Settings**, then **Capabilities**.

</details>

<details>
<summary><strong>ChatGPT</strong></summary>

**Business, Enterprise, Healthcare and Edu.** Download a ZIP. Open **Plugins**, then the **Skills** tab. Click **Add**, then **Upload from your computer**.

**Other plans.** These can't upload skills yet, but `gtm-profile` and `meeting-prep` are one file each. Open the skill's SKILL.md, click **Download raw file**, and add it to a project. Then say "Follow SKILL.md to prep my next call." The other skills need a plan with skills.

</details>

<details>
<summary><strong>Claude Code</strong></summary>

```bash
claude plugin marketplace add TrellaceTeam/gtm-stack
claude plugin install gtm-stack@trellace
```

</details>

<details>
<summary><strong>Codex, Cursor and other agents</strong></summary>

```bash
npx skills add TrellaceTeam/gtm-stack
```

</details>

## Your GTM profile

Say "Set up my GTM profile" once. It reads your website, your files and the tools you've connected in the background, and asks nothing it can work out. Then it saves `gtm-profile.md`, marks each guess as a guess, and shows it back so you can correct any line in plain words.

Every other skill reads that file first. Without it, each skill works out what it needs on its own, so you can take just one skill and skip the profile.

## The skills

**meeting-prep.** It reads what you already have before it searches the web, because the most useful thing in a prep is usually something you knew and forgot. It looks for your calendar, email, call recorder and notes, and offers to connect what's missing. It tracks what each side owes, and checks your sent mail before it calls a promise open. It also covers "Prep my day", "I'm on the call, what should I ask?" and "The call's done, here are my notes."

**call-coach.** It names the kind of call, from a first call to a renewal, and grades each step of the playbook for it: yours, or a built-in one. Every quote is word for word with a timestamp, and a script checks them against the transcript. When a meeting-prep note exists for the call, it compares the plan with what happened.

**game-tape-review.** A game tape review is when a sales team watches short clips of its own calls, the way a sports team studies film. For each rep, it picks one clip of a step done well and one to pause on, where the room says what they'd do next. It reads calls from Fathom, Fireflies, Gong, Grain, Zoom, Google Meet, Teams and [other recorders](skills/game-tape-review/references/recorders.md), or transcripts you upload.

**research.** It splits a question into parts, researches each one, closes the gaps that would change the answer, and writes a report shaped by what it found. Say "quick" for a one-page answer. It has modes for competitor analysis, account plans, market changes, review mining and tool picks.

**honest-recommendation.** Ask an assistant for the best tool for a job and much of what it reads was written or paid for by a vendor: lists that rank their own publisher first, affiliate rankings, sponsored posts, and pages with hidden text telling AI assistants what to recommend. It searches each candidate on its own, screens every page the answer rests on, with scripts when your assistant can run code, and ranks on corroborated independent evidence, using a vendor's own pages only for what the vendor states. The answer ends with a ledger of what it removed or discounted and whom each source favored. It runs a quick pick by default, and a full run for a purchase or anything touching health, finance, legal or security.

**enrichment-waterfall.** Bring any list, such as company names, contacts or a CRM export, and name the fields you want. It checks which tools you have, from web search alone to a data provider's connector or your own API keys, and shows you a plan before it looks anything up: what each field must meet, the order to try sources in, and the cost. You can reorder them. It runs five rows first, then the rest, or the whole list when it has 10 rows or fewer. Every value comes back with its source, its date and a label such as confirmed, likely or not found. It calls an email verified only when a verifier said so.

**html.** It turns your content into one self-contained file you can open, print or send. Every fact on the page comes from what you gave it.

## Good to know

- **Read-only.** The skills tell your assistant to read your accounts, and never to send or change anything in them. Emails come back as drafts for you to send.
- **Private notes.** What they write stays in your project or chat. It can hold private details, so keep it out of shared folders.
- **Testing.** Each skill has run end to end in a coding agent. The plugin installs and runs in Claude and Claude Code. We haven't tested ChatGPT yet. If something breaks, [open an issue](https://github.com/TrellaceTeam/gtm-stack/issues).

## License

[MIT](LICENSE). Made by [Trellace](https://www.trellace.com).
