# Run files

Open this at steps 3 to 7: the files a run keeps, the shape of a finding, what the check script needs, the wave brief for subagents, how to hand a run to a new chat, and how to build the output by hand.

## The run folder

| File | Holds |
|---|---|
| `input.csv` | The list as you read it, unchanged |
| `plan.md` | The agreed plan from step 3, plus the person's changes and yeses |
| `findings.csv` | One line per value, found or not. The run's memory |
| `responses/` | Each paid answer, saved raw before you read it |
| `enriched.csv` | Their columns, plus each field with its source, date and label |
| `import.csv` | The same rows, with only values that meet each field's bar |
| `summary.md` | Hit rates, labels, bars, spend and problems |

In a chat app, the run folder sits in a sandbox the person can't open, and it lasts only for this chat. Keep using it, and run the script in it. Share the files as downloads at the end of each wave, or paste them in code blocks when the app can't attach files. Never point the person to a folder they can't open.

## plan.md

The check script reads the plan's field table. Keep its header as `| Field | Good enough | Sources, in order | Cost |`, give every field in the findings but a person's `Name` its own row under the same name, and start each Good enough cell with one label, such as `likely or better` or `verified`. A bar takes its label and every stronger one:

- Facts: confirmed, likely, inferred, unsure.
- Emails: verified, unverifiable, published, provider, unchecked.

When the plan names a verifier, write its name in that row, such as "ZeroBounce verifier".

## findings.csv

One line per row and field. Write the header once:

```text
row,field,value,label,source,date,credits,note
```

| Column | What goes in it |
|---|---|
| `row` | The row's id from `input.csv`, such as `7`. A person found at that company is `7.1`, the next `7.2` |
| `field` | The field's name, the same as in the plan, such as `Domain`, `Email` or `Headcount` |
| `value` | The value, or blank when not found |
| `label` | One label from the skill's Evidence section, or from [evidence.md](evidence.md#emails) for an email. In `Email guess`, only `guess`, `not found` or `not needed` |
| `source` | A URL, `provider:<name>`, `verifier:<name>`, `crm:<name>`, `input` or `person`. Separate several with ` \| ` |
| `date` | YYYY-MM-DD, YYYY-MM, YYYY or `undated`. For a signal, the event's date. For several sources, the newest |
| `credits` | Credits this lookup spent, or blank. They count against the first `provider:` or `verifier:` in `source` |
| `note` | Which of the plan's sources settled the field, by its number, and what each earlier one gave. Then what a reader needs: where you looked for a blank, what would settle a doubt, "excerpt", "official record", a failed address |

- Quote any value that holds a comma.
- A row the person told you to skip, or one the CRM check drops, gets one line with the field `Skip`, the reason as its value, and its source. It leaves the hit rates and the import file.
- For a person, give each a line for `Name` and `Title`, and one for each person field they asked for. Company fields stay on the company's row id.
- To redo a value, add a new line. The newest line for a row and field wins, so the file keeps its history.

## What the script writes

`python <skill>/scripts/waterfall.py <run folder>` reads `plan.md`, `input.csv` and `findings.csv`. Add `--bar "<Field>=<label>"` to set a bar the plan doesn't, and `--fields "<A>,<B>"` to change the column order, which otherwise follows the plan.

- **`enriched.csv`.** Every original column, unchanged, then `Row`, then for each field four columns: `<Field>`, `<Field> source`, `<Field> date` and `<Field> label`, then `Notes`. A company with people found gets one line per person, each carrying the company's columns and fields.
- **`import.csv`.** The same columns. A value below its field's bar is blanked, with its note dropped from `Notes`. `Email guess` is always blank, and skipped rows are left out. It's written only when there are no problems.
- **`summary.md`.** Rows, then per field: its bar, found, how many meet the bar, each label's count, not found, not tried and the hit rate. Then credits per source, and every problem.

It flags, among others: a value with no source or date, a label outside the lists, confirmed on one source with no official record in the note, likely or confirmed that rests only on data providers, their tools, their websites or directory sites such as Built In or Glassdoor, a LinkedIn or X page behind any value but a profile URL labeled unsure, a verified email with no verifier, a placeholder email, one email on two rows, and a field with no row in the plan. When it finds a problem, it exits with an error and writes no `import.csv`. Fix the finding and run it again.

## Wave brief

When you can start subagents and a wave has 10 rows or more, fill in this brief for each wave. They start with no memory of this chat.

```text
Enrich rows <first> to <last> of <run folder>/input.csv.
Read <run folder>/plan.md for the fields, the bar for each, and the sources in order.
Use only the sources in the plan, in its order, and spend at most <credits> credits.
For each row: lock the company's domain first, then try each field's sources in order,
and stop at the first that meets the bar. Open a page source, since an excerpt isn't trying it.
Say in each note which source settled the field.
Write one line per row and field to <run folder>/findings-<first>-<last>.csv, in this shape:
row,field,value,label,source,date,credits,note
<paste the skill's Evidence and Guardrails sections, and evidence.md>
<paste web-methods.md when the plan uses the web>
Start no further agents. Change no file except your findings file.
Return the rows done, the hit rate per field, credits spent, and any tool that failed.
```

Add each wave's lines to `findings.csv`, then delete its own file. Read a sample of five values against their sources before you keep a wave.

## Continue a run

To hand a run to a new chat:

1. Finish the row you're on and save `findings.csv`. In a chat app, give `plan.md`, `findings.csv` and `input.csv` as downloads, or in code blocks when the app can't attach files.
2. Give the person this line to paste into the new chat, with the three files attached in a chat app:

```text
Continue my enrichment-waterfall run in <run folder>. Next row: <id>.
```

When the plan names a tool the new chat lacks, ask before going on without it.

## Without Python

This is only for an app that can't run code at all. When the app can run Python, run the script, even if you wrote the files with a file tool. Build the same files by hand from the newest finding for each row and field.

- **The check.** Read every finding against each flag the script raises, listed above.
- **The tables.** Give the enriched rows as a table, a CSV download or a code block, in the script's layout above: four columns for each field, its value, source, date and label. Never one sources cell for a whole row. Leave out of the import file every value below its field's bar, and its note. For a long list in a chat with no files, give the summary and the import file, and offer the full table wave by wave.
- **The summary.** For each field, count found values by label, values that meet the bar, and blanks, and divide found by kept rows. Total credits per source from the `credits` column.

Say in the hand-back that the check was done by hand.
