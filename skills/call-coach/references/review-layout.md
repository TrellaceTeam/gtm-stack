# The review's layout

Every review uses this layout, in this order, so the rep can read it in about a minute and `scripts/check_review.py` can check it. Square brackets show what to fill in. Keep each label exactly as written, in bold, since the script finds the parts by their labels.

## The layout

```markdown
**[Prospect company] · [call type in plain words] · [rep's full name]**

**[Verdict line: the playbook you graded against, the steps done, and the main gap in a few words.]**

**Keep doing.** [One strength worth repeating, with its quote and timestamp.]

**Try next time.** [The moment, with its quote and timestamp. What was missed.] Next time, try: "[exact words]"

**Ask on the next call.** "[One question for the next talk with this buyer, word for word]"

**Playbook walk**
- Done. [Step name]: "[quote]" ([timestamp])
- Near-miss. [Step name]: "[quote]" ([timestamp]). [What was missing, in a few words.]
- Missed. [Step name]: Not in the transcript
- Not this call. [Step name]: [The reason, in a few words.]

**Commitments**
- Ours. [What your side will do], [when]: "[quote]" ([timestamp])
- Theirs. [What they will do], [when, or no date set]: "[quote]" ([timestamp])

**For the CRM.** Who signs: [...]. Timeline: [...]. Compelling reason: [...]. Next step: [...].

**Talk time ([computed or estimate]).** [Your side] [x]%, [their side] [y]%.

**Follow-up email**
```

Under the **Follow-up email** label goes the email itself, in a code block that opens with three backticks and the word `text`, so it copies in one click. Add the **For the CRM** line when they use a CRM, as the profile's CRM field or their files show, or when they ask. Otherwise leave it out.

## Parts some calls add

These go after the walk, before Commitments. They count toward the coaching part's 400 words.

**Discovery.** The verdict line is the score, the verdict and the route, then the main gap: `**3/18. Not yet qualified. Re-qualify: no decision process, no budget signal, no booked next step.**` In place of the walk, a **Scorecard** with the nine outcomes in order, named as the playbook names them, then the **Deal.** line:

```markdown
**Scorecard**
- Yellow. Pain in their words: "[quote]" ([timestamp])
- Red. Cost of the problem: Not in the transcript

**Deal.** Not yet qualified: none of budget, authority, need and timeline counts yet.
```

The Deal line says which of budget, authority, need and timeline count, by the rule in the playbook.

**First call.** A **Qualification.** line with the four colors and the verdict:

```markdown
**Qualification.** Pain in their words: green. Decision process: yellow. Budget signal: red. Timeline tied to their date: yellow. Not yet qualified.
```

**Negotiation.** A **Concessions** part, one line for each thing the rep gave, with what came back. "Nothing asked in return" is the line to coach.

```markdown
**Concessions**
- Gave: [what]: "[quote]" ([timestamp]). Got: [what]: "[quote]" ([timestamp])
- Gave: [what]: "[quote]" ([timestamp]). Got: nothing asked in return.
```

**Any call with objections.** An **Objections** part: each objection with its quote, what the rep said, and the move to try, with the words.

```markdown
**Objections**
- "[their objection]" ([timestamp]) You: "[the rep's answer]" ([timestamp]) Label it first, try: "[words to say]"
```

## The plan against the call

When a prep note existed, add a **Plan against the call** part. It goes last, after the email, and doesn't count toward the 400 words. Name the note on its first line. Then one line per planned item, marked Happened, Partly or Didn't happen. Quote the plan first, then the call's words with their timestamp. A Didn't happen needs only the plan's words.

```markdown
**Plan against the call**

From [prep note file name].

- Happened. Question, "[planned question]": "[the call's words]" ([timestamp])
- Partly. Goal, "[planned goal]": "[the call's words]" ([timestamp])
- Didn't happen. Next step, "[planned next step]"
```

## Rules

- **Verdict line.** Name the playbook you graded against, so the rep knows whose steps these are, then the count of steps done and the main gap.
- **Walk.** One line per playbook step, in its order, with the step's name as the playbook writes it. Done means the step's job got done. Near-miss means the playbook's near-miss, or the job half done. Missed gives the quote where it should have happened, or "Not in the transcript". Not this call means the step didn't fit, such as Price on a first call where the buyer never asked.
- **Quotes.** Copied exactly from the transcript. Shorten one with "...". Give the time of the line the words come from, in the transcript's own format, as "[quote]" ([timestamp]) or At [timestamp]: "[quote]". With no timestamps in the transcript, leave them out.
- **Words to say.** Words the rep could use next time go after "try:", "say:" or "ask:", or on the Ask on the next call line. They're the only quotes not from the call.
- **Length.** The coaching part, everything above Commitments, stays under 400 words. The records from Commitments down, the email and the plan don't count. Each quote stays under 15 words.
- **Style.** Write to the rep as "you", in short plain sentences, with periods and commas. No semicolons or dashes, no greeting, no sign-off, no emoji, no tables and no headings that start with #.

## When speaker labels look wrong

When the speakers had no names, the labels swapped, or a speaker's lines read as if they belong to someone else, add this line under the header: "Speaker names are my reading of who said what, so talk time and the commitments' sides may be off." Keep it after a named copy too, since the names are still a reading. Name a speaker as "Speaker 1 (likely <name>)" until the person confirms.
