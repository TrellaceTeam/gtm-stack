# Settings

What the skill remembers between sessions, and how to set it up the first time.

## Where they live

`game-tape-review/settings.md` in the project folder, with the team's playbook beside it as `playbook.md`. In a chat app, look for both among the project's files or the person's attachments.

These files never hold transcripts, run sheets or API keys. They do name your reps and hold your playbook, so in a Git repository check that Git ignores the folder, and ask where to save when it doesn't.

## Set up once

Find out everything you can yourself, starting from the GTM profile's Call recorder, Sales team and Playbook lines when there's a profile. Then ask only what's left, all in one message, with the likely answer first.

1. **Recorder.** Look for a connected call recorder, such as Fathom, Fireflies, Gong, Grain, Avoma, Otter, Read AI, tl;dv, Zoom or Google Drive with Meet transcripts. When none is connected, offer once to connect one: in Claude, Customize, then Connectors. In ChatGPT, Settings, then Plugins. In a coding agent, the recorder's MCP server. When they say no, work from transcripts they upload. A new connection may show up only in a new chat, so give them one line to paste there.
2. **Reps.** List who ran calls with outside buyers in the last 30 days, and ask whose calls to cover. With uploaded files, read the speaker names.
3. **Playbook.** Look for the team's sales playbook in the connected docs and the project files, and say which one you found. Copy it word for word into `playbook.md`, with its link and today's date on the first line. With none, use [first-call-playbook.md](first-call-playbook.md).
4. **Clip links.** Find the recorder's pattern in [recorders.md](recorders.md). Build a link to one call that opens at 1:00, and ask the person to click it. When it opens about a minute in, save the pattern. Otherwise save "none, scrub to the time". Skip the test when there's no link to build.
5. **Minutes.** Ask how long the review gets.

Then write the settings from the template and go on to the review they asked for.

## Template

```markdown
# Game tape review settings

## Calls
- Recorder: {name, and how you reach it}
- Getting transcripts: {read through the connector, or the person's download steps}
- Link pattern: {such as <share link>?timestamp={seconds}, checked {date}, or none, scrub to the time}
- Reps: {name, and the ID the recorder knows them by when there is one}
- Window: last 30 days
- Calls: first calls with outside buyers, 15 minutes or longer

## Playbook
- Playbook: {name and link, or the built-in first-call playbook}
- Match: purpose

## Sessions
- Minutes: {minutes, or ask each time}
- Leave out: pricing and discount talk, private details
- Look for: {nothing set}

## Notes
- {date}: {what the leader liked or changed, in their words}

## Suggested
- {session date}: {rep}, {good or pause}, {account} {call date}, {start} to {end}

## Played
- {the same line, once the team has watched the clip}
```

## Keep it current

- Change the settings at setup and at the end of a session.
- Write standing rules, such as "last 30 days", never one session's dates.
- Add a note only when the person says it should hold next time, or makes the same change twice.
- Suggested holds only the latest session's clips. Played keeps the last eight sessions.
- In a chat app, hand over the updated `settings.md`, and `playbook.md` when it changed, and ask the person to add them to the project's files.
