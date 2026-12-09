#!/usr/bin/env python3
"""Check a drafted call review against its transcript, and count talk time.

Usage:
    python check_review.py --talk call.txt --seller "<rep>, <colleague>" [--company "<their company>"]
    python check_review.py review.md --transcript call.txt --playbook demo.md --seller "<rep>" [--prep prep.md]
    python check_review.py review.md --transcript named-copy.txt --original export.md --seller "<rep>"
    python check_review.py review.md --transcript call.txt --seller "<rep>" --parts commitments,email

The model grades. This script counts and checks. Python 3.9 or later, standard library only.

It reads only the transcript's turns, written as "Name: words", "[0:00:06] Name: words"
or "**Name** [0:00:06]: words". It skips front matter between --- lines, and anything
above a "Transcript" heading or the first turn, such as a recorder's summary. It stops
with a plain message, and exit code 1, when it finds no turns or when the speakers look
like field names, such as "title".

--talk counts the words each speaker says and prints the talk time line the
review carries, such as "**Talk time (computed).** <Rep> 44%, <Buyer> 56%."
Everyone named in --seller counts as one side, rep first. A line starting with
"check:" flags speaker labels that look wrong, such as "Speaker 1", or a rep
whose name isn't a label.

Given a review, it checks these things.
- Every quote from the call is in the transcript's turns, with the time of its line.
- Each commitment has a when, and quotes its own side: ours a seller, theirs anyone else.
  When speakers have no names, such as "Speaker 1", it says it couldn't check who said each quote.
- With --original, the transcript is a named copy, and every word and time still matches the original.
- The playbook walk names each numbered step of --playbook once.
- A discovery scorecard's score, routing and verdict, recounted from its colors.
- A first call's Qualification line, recounted the same way.
- Talk time marked computed matches the count.
- The coaching part stays under about 400 words, each quote under 15, the email under about 150.
- The email sits in a code block with no [placeholder], and no semicolon or dash sits outside a quote.

Words the rep could say next time follow "try:", "say:" or "ask:", or sit on the
Ask on the next call line, and aren't checked. With --prep, a planned line in
the Plan against the call part may come from the prep note.

Exit code is 1 when there's a problem.
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from collections import Counter
from pathlib import Path

# ---------- the discovery rules, from references/playbooks/discovery.md ----------

OUTCOMES = [
    "Pain in their words",
    "Cost of the problem",
    "Why now",
    "Current approach",
    "What success looks like",
    "Decision process",
    "Budget signal",
    "Timeline tied to their date",
    "Next step on the calendar",
]
POINTS = {"green": 2, "yellow": 1, "red": 0}
REQUALIFY_ON_RED = [6, 7, 8, 9]
COACH_REVIEW_ON_RED = [1, 2, 3, 4, 5]
COACH_REVIEW_YELLOWS = 3
ROUTING_LABEL = {"requalify": "Re-qualify", "coach_review": "Coach review", "self_review": "Self-review", "pass": "Pass"}
VERDICT_LABEL = {"qualified": "Qualified", "not_yet": "Not yet qualified"}
# The four outcomes a first call's Qualification line grades, and the BANT letter each stands for.
QUALIFICATION = {"need": "Pain in their words", "authority": "Decision process", "budget": "Budget signal",
                 "timeline": "Timeline tied to their date"}

MAX_WORDS = 440        # the layout asks for under 400 in the coaching part
MAX_EMAIL_WORDS = 165  # the layout asks for under 150
MAX_QUOTE_WORDS = 14   # the layout asks for quotes under 15 words

# ---------- patterns ----------

STAMP = r"\d{1,2}:\d{2}(?::\d{2})?"
# A speaker name: letters in any alphabet, with spaces, dots, apostrophes and hyphens, and an
# optional number at the end, as in "Speaker 2".
NAME = r"[^\W\d_](?:[^\W\d_]|[.'\- ]){0,40}?(?: ?\d{1,3})?"
STAMPED = re.compile(rf"^\s*[\[(]?({STAMP})(?:[.,]\d+)?[\])]?\s*(?:\*\*)?([^\W\d_][^:*]{{0,58}}?)(?:\*\*)?\s*:\s+(.*)$")
STAMPED_AFTER = re.compile(rf"^\s*(?:\*\*)?({NAME})(?:\*\*)?\s*[\[(]({STAMP})(?:[.,]\d+)?[\])]\s*:\s+(.*)$")
UNSTAMPED = re.compile(r"^\s*(?:\*\*)?(" + NAME + r")(?:\*\*)?\s*:\s+(.*)$")
GENERIC = re.compile(r"^(?:speaker|participant|unknown|guest|user|caller)\b", re.IGNORECASE)
# Where a recorder export's transcript starts: "## Transcript", "**Transcript**" or "Transcript:".
TRANSCRIPT_HEADING = re.compile(r"^\s*(?:#{1,6}\s+)?(?:\*\*)?transcript(?:\*\*)?\s*:?\s*(?:\*\*)?\s*$", re.IGNORECASE)
# Labels that are an export's fields, not people.
FIELD_NAMES = {"title", "date", "time", "duration", "organizer", "organiser", "host", "attendees", "participants",
               "gist", "summary", "overview", "notes", "keywords", "topics", "tags", "subject", "location", "url",
               "link", "id", "language", "agenda", "action items", "meeting", "recording", "source", "type",
               "status", "created", "updated", "description"}
NO_TURNS = ("found no speaker turns, such as \"[0:01:10] Name: words\", so it couldn't count talk time or check "
            "who said each quote. When the file holds a summary or header too, save the transcript part alone "
            "and run again")
FIELD_SPEAKERS = ("the speakers look like field names ({}), not people. Save the transcript part alone, "
                  "from its first turn, and run again")
NO_NAMES = ("the speakers have no names ({}), so it couldn't check who said each quote. Check who said each "
            "one by hand, or name the speakers in a copy and check against it with --original <the export>")

HEADER = re.compile(r"^\*\*(.+?) · (.+?) · (.+?)\*\*\s*$")
LABEL = re.compile(r"^\*\*([^*]+?)\*\*\s*(.*)$")
HEADLINE = re.compile(r"\*\*(\d+)/(\d+)\. (Qualified|Not yet qualified)\. (Pass|Self-review|Coach review|Re-qualify)\b")
CUSTOM_HEADLINE = re.compile(r"\*\*(\d+)/(\d+)\.")
SCORE_LINE = re.compile(r"^- (Green|Yellow|Red)\. ([^:]+): (.*)$")
WALK_LINE = re.compile(r"^- (Done|Near-miss|Missed|Not this call)\. ([^:]+): (.*)$")
MARKED_LINE = re.compile(r"^- ([^.:\"]+)\. (.*)$")
DEAL_LINE = re.compile(r"^(Qualified|Not yet qualified)\b")
QUOTE = re.compile(r'"([^"]+)"')
STAMP_AFTER = re.compile(rf"^\s*\(({STAMP})\)")
STAMP_BEFORE = re.compile(rf"\bat ({STAMP})\b[^\"]{{0,30}}$", re.IGNORECASE)
SUGGESTION_BEFORE = re.compile(r"\b(?:try|say|ask|first|instead)\s*:\s*$", re.IGNORECASE)
FENCE = re.compile(r"^\s*(```|~~~)")
# A commitment's when, as it was said: a day or date, "in two weeks", "next quarter", "once legal signs off".
WHEN = re.compile(
    r"\b(?:by|before|after|within|until|today|tonight|tomorrow|this morning|this afternoon|this evening|later today|"
    r"end of day|this week|next week|this month|next month|days?|weeks?|months?|quarters?|years?|q[1-4]|"
    r"next(?! steps?\b)|once|when|soon|shortly|asap|right away|"
    r"end of|monday|tuesday|wednesday|thursday|friday|saturday|sunday|january|february|march|april|may|"
    r"june|july|august|september|october|november|december|no date|on the call|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}|"
    r"\d{1,2}(?:st|nd|rd|th))\b",
    re.IGNORECASE,
)
PLACEHOLDER = re.compile(r"\[[^\]\n]{1,60}\]")

SECTIONS = {
    "keep doing": "keep",
    "try next time": "try",
    "ask on the next call": "ask",
    "scorecard": "scorecard",
    "playbook walk": "walk",
    "qualification": "qualification",
    "deal": "deal",
    "concessions": "concessions",
    "objections": "objections",
    "commitments": "commitments",
    "for the crm": "crm",
    "talk time": "talk",
    "follow-up email": "email",
    "plan against the call": "plan",
}
# The records after the coaching don't count toward its words. Qualification, Concessions and Objections do.
AFTER_REVIEW = {"commitments", "crm", "talk", "email", "plan"}
REQUIRED = ["keep", "try", "ask", "commitments", "talk", "email"]
CRM_FIELDS = ["Who signs:", "Timeline:", "Compelling reason:", "Next step:"]
PLAN_FOUND = {"happened", "partly"}
PLAN_NOT_FOUND = {"didn't happen"}
PARTS = {"commitments": "commitments", "crm": "crm", "email": "email", "plan": "plan", "concessions": "concessions"}


# ---------- discovery arithmetic ----------

def recompute(grades: list[str]) -> dict:
    """Score, routing and BANT verdict from nine colors."""
    grade = {i + 1: g for i, g in enumerate(grades)}

    def green(n: int) -> bool:
        return grade.get(n) == "green"

    points = sum(POINTS.get(g, 0) for g in grades)
    yellows = grades.count("yellow")
    if any(grade.get(n) == "red" for n in REQUALIFY_ON_RED):
        action = "requalify"
    elif any(grade.get(n) == "red" for n in COACH_REVIEW_ON_RED) or yellows >= COACH_REVIEW_YELLOWS:
        action = "coach_review"
    elif yellows > 0:
        action = "self_review"
    else:
        action = "pass"
    letters = {
        "budget": green(7),
        "authority": green(6),
        "need": green(1) and (green(2) or green(3)),
        "timeline": green(8),
    }
    return {"points": points, "max": len(grades) * 2, "action": action, "verdict": verdict(letters),
            "letters": letters, "reason": deal_reason(letters)}


def verdict(letters: dict) -> str:
    """Qualified when budget counts plus at least two of authority, need and timeline."""
    others = sum((letters["authority"], letters["need"], letters["timeline"]))
    return "qualified" if letters["budget"] and others >= 2 else "not_yet"


def and_list(items: list[str]) -> str:
    return "".join(items) if len(items) < 2 else f"{', '.join(items[:-1])} and {items[-1]}"


def deal_reason(letters: dict) -> str:
    """Which BANT letters count, in plain words."""
    names = ["budget", "authority", "need", "timeline"]
    yes = [n for n in names if letters[n]]
    no = [n for n in names if not letters[n]]
    if not no:
        return "budget, authority, need and timeline all count."
    if not yes:
        return "none of budget, authority, need and timeline counts yet."
    missing = and_list(no)
    verb = "doesn't" if len(no) == 1 else "don't"
    return f"{and_list(yes)} {'counts' if len(yes) == 1 else 'count'}. {missing[0].upper() + missing[1:]} {verb}."


def headline(result: dict) -> str:
    return f"{result['points']}/{result['max']}. {VERDICT_LABEL[result['verdict']]}. {ROUTING_LABEL[result['action']]}."


# ---------- text helpers ----------

def normalize(text: str) -> str:
    text = text.lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"[^a-z0-9$%' ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def seconds(stamp: str) -> int:
    parts = [int(p) for p in stamp.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def fmt(total: int) -> str:
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def first_name(name: str) -> str:
    parts = str(name or "").strip().split()
    return parts[0] if parts else ""


def same_person(a: str, b: str) -> bool:
    """The same name, or a first name against a full name."""
    x, y = str(a or "").strip().lower(), str(b or "").strip().lower()
    if not x or not y:
        return False
    return x == y or first_name(x) == y or x == first_name(y)


def step_key(name: str) -> str:
    """A step name compared loosely: no numbering, no trailing note in brackets, no punctuation."""
    name = re.sub(r"^\s*\d+\.\s*", "", name)
    name = re.sub(r"\s*\([^)]*\)\s*$", "", name)
    return normalize(name)


def words(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9$%][^\s]*", text))


def js_round(x: float) -> int:
    """Round halves up."""
    return math.floor(x + 0.5)


# ---------- the transcript's turns ----------

def parse_turn(raw: str) -> dict | None:
    """One turn's time, speaker and words, or None when the line isn't a turn."""
    match = STAMPED.match(raw)
    if match:
        turn = {"stamp": match.group(1), "speaker": match.group(2), "words": match.group(3)}
    else:
        match = STAMPED_AFTER.match(raw)
        if match:
            turn = {"stamp": match.group(2), "speaker": match.group(1), "words": match.group(3)}
        else:
            match = UNSTAMPED.match(raw)
            if not match:
                return None
            turn = {"stamp": None, "speaker": match.group(1), "words": match.group(2)}
    turn["speaker"] = re.sub(r"\s+", " ", turn["speaker"]).strip()
    if len(turn["speaker"].split(" ")) > 5:
        return None
    return turn


def transcript_part(text: str) -> list[str]:
    """The lines from the first turn on. Skips front matter, and anything above a Transcript heading or the first turn."""
    lines = text.replace("\r\n", "\n").splitlines()
    start = 0
    first = next((i for i, line in enumerate(lines) if line.strip()), None)
    if first is not None and lines[first].strip() == "---":
        end = next((i for i in range(first + 1, len(lines)) if lines[i].strip() in ("---", "...")), None)
        if end is not None:
            start = end + 1
    for i in range(start, len(lines)):
        if TRANSCRIPT_HEADING.match(lines[i]):
            start = i + 1
            break
    rest = lines[start:]
    turns = [(i, t) for i, t in ((i, parse_turn(line)) for i, line in enumerate(rest)) if t]
    stamped = [i for i, t in turns if t["stamp"]]
    if stamped:
        return rest[stamped[0]:]
    counts = Counter(t["speaker"] for _, t in turns)
    for i, t in turns:
        if counts[t["speaker"]] > 1:
            return rest[i:]
    return rest


def read_turns(text: str) -> list[dict]:
    return [t for t in (parse_turn(line) for line in transcript_part(text)) if t]


def real_speakers(turns: list[dict]) -> list[str]:
    """Speakers with more than one turn, in first-seen order, when at least two have. A label seen once is a header line."""
    counts = Counter(t["speaker"] for t in turns)
    repeat = [name for name in counts if counts[name] > 1]
    return repeat if len(repeat) >= 2 else []


def speaker_trouble(turns: list[dict]) -> str | None:
    """Why the turns can't be used at all: none found, or field names in place of people."""
    names = real_speakers(turns)
    if not names:
        return NO_TURNS
    fields = [n for n in names if n.lower() in FIELD_NAMES or "_" in n]
    if fields and 2 * len(fields) >= len(names):
        return FIELD_SPEAKERS.format(", ".join(fields))
    return None


def without_labels(text: str) -> list[tuple]:
    """The transcript part with each turn's speaker label dropped: all a named copy must keep."""
    out = []
    for raw in transcript_part(text):
        turn = parse_turn(raw)
        if turn:
            out.append((seconds(turn["stamp"]) if turn["stamp"] else None, " ".join(turn["words"].split())))
        elif raw.strip():
            out.append((None, " ".join(raw.split())))
    return out


def compare_original(copy: str, original: str) -> str | None:
    """Why a named copy isn't the original with only its labels changed, or None when it is."""
    ours, theirs = without_labels(copy), without_labels(original)
    for n, (mine, source) in enumerate(zip(ours, theirs), start=1):
        if mine != source:
            where = fmt(source[0]) if source[0] is not None else f"line {n} of the turns"
            return (f"the transcript doesn't match --original at {where}, which reads \"{source[1][:60]}\". "
                    "A named copy may change speaker labels only")
    if len(ours) != len(theirs):
        return (f"the transcript has {len(ours)} lines from its first turn, and --original has {len(theirs)}. "
                "A named copy may change speaker labels only")
    return None


# ---------- talk time ----------

def label(name: str) -> str:
    """How talk time names a speaker: the first name, or the whole label when it's generic, as in "Speaker 2"."""
    return name if GENERIC.match(name) else first_name(name)


def talk_stats(transcript: str) -> dict:
    """Words per speaker, from the transcript's turns."""
    turns = read_turns(transcript)
    trouble = speaker_trouble(turns)
    if trouble:
        return {"labeled": False, "error": trouble, "total_words": 0, "speakers": []}
    names = real_speakers(turns)
    counts = {n: 0 for n in names}
    for t in turns:
        if t["speaker"] in counts:
            counts[t["speaker"]] += len(re.findall(r"\S+", t["words"]))
    total = sum(counts.values())
    if total == 0:
        return {"labeled": False, "error": NO_TURNS, "total_words": 0, "speakers": []}
    speakers = [{"name": n, "words": counts[n]} for n in names]
    speakers.sort(key=lambda s: -s["words"])  # stable, so ties keep their first-seen order
    return {"labeled": True, "error": None, "total_words": total, "speakers": speakers}


def talk_time(transcript: str, sellers: list[str], company: str = "") -> dict:
    """The talk time line for the review, and checks on labels that look wrong."""
    stats = talk_stats(transcript)
    if not stats["labeled"]:
        return {"labeled": False, "speakers": [], "line": "", "checks": [], "error": stats["error"]}

    def is_seller(name: str) -> bool:
        return any(same_person(name, s) for s in sellers)

    speakers = stats["speakers"]
    total = stats["total_words"]
    matched = any(is_seller(s["name"]) for s in speakers)

    def pct(count: int) -> int:
        return js_round(count / total * 100)

    if not matched:
        line = "**Talk time (computed).** " + ", ".join(f"{label(s['name'])} {pct(s['words'])}%" for s in speakers) + "."
    else:
        # Each seller who spoke, in the order --seller gives, so the rep comes first.
        side: list[str] = []
        for seller in sellers:
            for s in speakers:
                if same_person(s["name"], seller) and s["name"] not in side:
                    side.append(s["name"])
        others = [s for s in speakers if not is_seller(s["name"])]
        other_label = label(others[0]["name"]) if len(others) == 1 else (company or "their side")
        ours = pct(sum(s["words"] for s in speakers if is_seller(s["name"])))
        line = f"**Talk time (computed).** {and_list([label(n) for n in side])} {ours}%, {other_label} {100 - ours}%."

    checks = []
    generic = [s["name"] for s in speakers if GENERIC.match(s["name"])]
    if generic:
        checks.append(f"generic speaker labels ({', '.join(generic)}). The count by label is right only when the labels "
                      "never swap. Work out who's who before you trust talk time or commitments")
    if sellers and not matched:
        checks.append(f"no speaker label matches your side ({', '.join(sellers)}). The labels are: "
                      + ", ".join(s["name"] for s in speakers))
    return {"labeled": True, "speakers": speakers, "line": line, "checks": checks, "error": None}


# ---------- the transcript index ----------

def index_transcript(text: str, whole_file: bool = False) -> dict:
    """Each line's time, speaker and normalized words, plus all the text. A transcript is read from its first turn."""
    part = text.replace("\r\n", "\n").splitlines() if whole_file else transcript_part(text)
    lines = []
    for raw in part:
        turn = parse_turn(raw)
        if turn:
            lines.append({"stamp": seconds(turn["stamp"]) if turn["stamp"] else None, "speaker": turn["speaker"],
                          "norm": normalize(turn["words"])})
        else:
            lines.append({"stamp": None, "speaker": None, "norm": normalize(raw)})
    return {"lines": lines, "whole": " " + normalize("\n".join(part)) + " ", "stamped": any(l["stamp"] is not None for l in lines)}


def find_quote(quote: str, index: dict) -> tuple[bool, list[dict]]:
    """Whether every part of a quote is in the text, and the lines that hold its first part."""
    parts = [normalize(p) for p in re.split(r"\.\.\.|…", quote)]
    parts = [p for p in parts if p]
    if not parts:
        return True, []
    if not all(f" {p} " in index["whole"] for p in parts):
        return False, []
    holders = [line for line in index["lines"] if f" {parts[0]} " in f" {line['norm']} "]
    return True, holders


def playbook_steps(text: str) -> list[str]:
    """The numbered steps of a playbook: headings such as '## 3. Show it', or bold numbered items."""
    steps = []
    in_fence = False
    for line in text.replace("\r\n", "\n").splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = re.match(r"^#{2,4}\s+\d+\.\s+(.+?)\s*$", line)
        if match:
            steps.append(re.sub(r"\s*\([^)]*\)\s*$", "", match.group(1)).strip())
    if not steps:
        for line in text.splitlines():
            match = re.match(r"^\s*\d+\.\s+\*\*(.+?)\.?\*\*", line)
            if match:
                steps.append(match.group(1).strip())
    return steps


# ---------- the review ----------

def section_key(label: str) -> str | None:
    text = re.sub(r"\([^)]*\)", "", label).strip().rstrip(".:").strip().lower()
    return SECTIONS.get(text)


def parse_review(message: str) -> dict:
    """Split a review into its header, verdict line, sections and email."""
    lines = message.replace("\r\n", "\n").split("\n")
    review = {"header": None, "verdict": None, "sections": {}, "email": [], "review_words": 0}
    current = None
    in_fence = False
    for number, line in enumerate(lines, start=1):
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            if current == "email":
                review["email"].append(line)
            continue
        stripped = line.strip()
        if not stripped:
            continue
        if review["header"] is None:
            match = HEADER.match(stripped)
            if match:
                review["header"] = tuple(part.strip() for part in match.groups())
                review["review_words"] += words(stripped)
                continue
        label = LABEL.match(stripped)
        key = section_key(label.group(1)) if label else None
        if key:
            current = key
            review["sections"].setdefault(key, []).append((number, stripped, label.group(2)))
        elif label and review["verdict"] is None and current is None:
            review["verdict"] = (number, stripped)
        elif current:
            review["sections"][current].append((number, stripped, stripped))
        if current not in AFTER_REVIEW:
            review["review_words"] += words(stripped)
    return review


def section_lines(review: dict, key: str) -> list[tuple[int, str, str]]:
    return review["sections"].get(key, [])


def quotes_in(text: str, key: str) -> list[dict]:
    """Every quoted string in a line, marked as a suggestion or as words from the call."""
    found = []
    for match in QUOTE.finditer(text):
        before, after = text[:match.start()], text[match.end():]
        stamp = STAMP_AFTER.match(after) or STAMP_BEFORE.search(before)
        suggestion = key == "ask" or bool(SUGGESTION_BEFORE.search(before))
        found.append({"quote": match.group(1), "stamp": stamp.group(1) if stamp else None, "suggestion": suggestion})
    return found


class Checker:
    def __init__(self, review: dict, transcript: str | None, prep: str | None, sellers: list[str]):
        self.review = review
        self.index = index_transcript(transcript) if transcript is not None else None
        self.prep = index_transcript(prep, whole_file=True) if prep is not None else None
        self.sellers = sellers
        self.problems: list[str] = []
        self.checked = 0
        self.sides_checkable = True  # False when the speakers have no names, which check() reports once

    def problem(self, number: int | None, text: str) -> None:
        self.problems.append(f"line {number}: {text}" if number else text)

    def in_prep(self, quote: str, key: str) -> bool:
        return key == "plan" and self.prep is not None and find_quote(quote, self.prep)[0]

    def check_quote(self, number: int, item: dict, key: str) -> tuple[bool, list[dict]]:
        """Check one quote from the call. Return whether it was found, and the lines that hold it."""
        quote = item["quote"]
        if quote.strip().lower().rstrip(".") == "not in the transcript":
            return False, []
        if self.index is None:
            return True, []
        self.checked += 1
        found, holders = find_quote(quote, self.index)
        if not found:
            if self.in_prep(quote, key):
                return False, []
            hint = ". When it's from the prep note, add --prep" if key == "plan" and self.prep is None else ""
            self.problem(number, f"quote not in the transcript: \"{quote}\"{hint}")
            return False, []
        if len(quote.replace("...", " ").split()) > MAX_QUOTE_WORDS:
            self.problem(number, f"a quote of {len(quote.split())} words. Keep each under 15, and shorten it with ...: \"{quote[:60]}\"")
        if self.index["stamped"]:
            stamps = {h["stamp"] for h in holders if h["stamp"] is not None}
            if item["stamp"] is None:
                if not self.in_prep(quote, key):
                    self.problem(number, f"no timestamp with the quote \"{quote[:60]}\". Add the time of its line after it, in brackets")
            elif stamps and seconds(item["stamp"]) not in stamps:
                actual = ", ".join(sorted(fmt(s) for s in stamps))
                self.problem(number, f"the quote \"{quote[:60]}\" is at {actual}, the review says {item['stamp']}")
        return True, holders

    def call_quotes(self, number: int, text: str, key: str) -> list[tuple[dict, list[dict]]]:
        """Check every non-suggestion quote in text. Return the ones found in the call, with their lines."""
        found = []
        for item in quotes_in(text, key):
            if item["suggestion"]:
                continue
            ok, holders = self.check_quote(number, item, key)
            if ok:
                found.append((item, holders))
        return found

    def is_seller(self, speaker: str) -> bool:
        return any(same_person(speaker, s) for s in self.sellers)


def check(message: str, transcript: str | None = None, prep: str | None = None,
          steps: list[str] | None = None, sellers: list[str] | None = None, parts: list[str] | None = None,
          original: str | None = None) -> dict:
    """Problems with a drafted review, and what the grades work out to.

    parts names the only parts a short reply holds, such as ["commitments", "email"]. Without it,
    the draft is a full review and needs every part of the layout. original is the export a named
    copy of the transcript was made from.
    """
    message = message.replace("\r\n", "\n").strip()
    review = parse_review(message)
    header = review["header"]
    rep = header[2] if header else ""
    c = Checker(review, transcript, prep, [s for s in (sellers or [rep]) if s])
    result: dict = {"kind": "", "grades": [], "recomputed": None, "walk": [], "quotes_checked": 0,
                    "words": review["review_words"], "header": list(header) if header else None, "original": None}

    # Who said what can only be checked when the transcript has real turns with named speakers.
    if transcript is not None:
        turns = read_turns(transcript)
        trouble = speaker_trouble(turns)
        unnamed = [n for n in real_speakers(turns) if GENERIC.match(n)]
        if trouble:
            c.problem(None, trouble)
        elif unnamed:
            c.problem(None, NO_NAMES.format(", ".join(unnamed)))
        c.sides_checkable = not trouble and not unnamed
        if original is not None:
            mismatch = compare_original(transcript, original)
            result["original"] = mismatch is None
            if mismatch:
                c.problem(None, mismatch)

    scorecard = [(n, SCORE_LINE.match(t)) for n, t, _ in section_lines(review, "scorecard") if t.startswith("- ")]
    walk = section_lines(review, "walk")
    verdict_text = review["verdict"][1] if review["verdict"] else ""
    if "not a sales call" in (verdict_text + " " + (header[1] if header else "")).lower():
        result["kind"] = "not_a_sales_call"
    elif scorecard or HEADLINE.search(message) or "scorecard" in review["sections"]:
        result["kind"] = "discovery"
    elif parts and not walk:
        result["kind"] = "parts"
    else:
        result["kind"] = "walk"

    if parts:
        for part in parts:
            key = PARTS.get(part.strip().lower())
            if key is None:
                c.problem(None, f"--parts takes {', '.join(PARTS)}, not {part}")
            elif key not in review["sections"]:
                c.problem(None, f"no **{key.capitalize() if key != 'crm' else 'For the CRM'}** part, which --parts names")
    else:
        if not header:
            c.problem(None, "no header line. Start with **[Prospect company] · [call type] · [rep name]**")
        if result["kind"] != "not_a_sales_call" and review["verdict"] is None:
            c.problem(None, "no verdict line in bold right after the header")

    if result["kind"] == "discovery":
        check_scorecard(c, message, scorecard, steps, result)
    elif result["kind"] == "walk":
        check_walk(c, walk, steps, result)

    if result["kind"] not in ("not_a_sales_call", "parts"):
        for key in REQUIRED:
            if key not in review["sections"]:
                name = next(label for label, k in SECTIONS.items() if k == key)
                c.problem(None, f"no **{name[0].upper() + name[1:]}** part. Every review has it")
        check_try_and_ask(c, review)
    if result["kind"] != "not_a_sales_call":
        check_commitments(c, review)
        check_crm(c, review)

    check_qualification(c, review)
    check_concessions(c, review)
    check_talk(c, review, transcript)
    check_email(c, review)
    check_plan(c, review)

    # Quotes in the remaining parts: the verdict line, the coaching, the CRM fields and the objections.
    if review["verdict"]:
        c.call_quotes(review["verdict"][0], review["verdict"][1], "verdict")
    for key in ("keep", "try", "objections", "crm", "deal"):
        for number, _, rest in section_lines(review, key):
            c.call_quotes(number, rest, key)

    if review["review_words"] > MAX_WORDS:
        c.problem(None, f"{review['review_words']} words in the coaching part, everything above the commitments. Keep it under 400")
    outside = "\n".join(t for rows in review["sections"].values() for _, t, _ in rows) + "\n" + verdict_text
    outside = QUOTE.sub("", outside)
    for mark, name in ((";", "semicolon"), ("—", "em dash"), ("–", "en dash")):
        if mark in outside:
            c.problem(None, f"a {name} outside a quote. Use a period or a comma")

    result["quotes_checked"] = c.checked
    result["problems"] = c.problems
    return result


def check_scorecard(c: Checker, message: str, scorecard: list, steps: list[str] | None, result: dict) -> None:
    for number, match in scorecard:
        if not match:
            c.problem(number, "a scorecard line needs the form - Green. [Outcome]: \"quote\" (timestamp)")
    lines = [(n, m) for n, m in scorecard if m]
    names = [m.group(2).strip() for _, m in lines]
    grades = [m.group(1).lower() for _, m in lines]
    result["grades"] = grades
    for number, match in lines:
        found = c.call_quotes(number, match.group(3), "scorecard")
        if match.group(1) != "Red" and not found and c.index is not None:
            c.problem(number, f"{match.group(1)} on {match.group(2)} needs a quote from the call")
    if steps and [step_key(s) for s in steps] != [step_key(o) for o in OUTCOMES]:
        # The team's own outcomes: check the names and the score. The routing is theirs to recount.
        if [step_key(n) for n in names] != [step_key(s) for s in steps]:
            c.problem(None, f"the scorecard needs your playbook's outcomes in order, found: {names}")
        head = CUSTOM_HEADLINE.search(message)
        points = sum(POINTS[g] for g in grades)
        if not head or (int(head.group(1)), int(head.group(2))) != (points, 2 * len(grades)):
            c.problem(None, f"the headline should start **{points}/{2 * len(grades)}. Recount the routing and verdict by your playbook's rules")
        result["recomputed"] = {"points": points, "max": 2 * len(grades), "custom": True}
        return
    if names != OUTCOMES:
        c.problem(None, f"the scorecard needs the nine outcomes in order with the playbook's names, found: {names}")
    if len(grades) != 9:
        return
    r = recompute(grades)
    result["recomputed"] = r
    head = HEADLINE.search(message)
    if not head:
        c.problem(None, f"no headline in the form **[score]/18. [verdict]. [routing]. It should start {headline(r)}")
    else:
        points, maximum, said_verdict, routing = int(head.group(1)), int(head.group(2)), head.group(3), head.group(4)
        if (points, maximum) != (r["points"], r["max"]):
            c.problem(None, f"the headline says {points}/{maximum}, the grades add up to {r['points']}/{r['max']}")
        if said_verdict != VERDICT_LABEL[r["verdict"]]:
            c.problem(None, f"the headline says {said_verdict}, the BANT rule gives {VERDICT_LABEL[r['verdict']]}")
        if routing != ROUTING_LABEL[r["action"]]:
            c.problem(None, f"the headline says {routing}, the routing rule gives {ROUTING_LABEL[r['action']]}")
    deal = section_lines(c.review, "deal")
    if not deal:
        c.problem(None, "no **Deal.** line")
    else:
        match = DEAL_LINE.match(deal[0][2])
        if not match or match.group(1) != VERDICT_LABEL[r["verdict"]]:
            c.problem(deal[0][0], f"the Deal line should say {VERDICT_LABEL[r['verdict']]}: {r['reason']}")


def check_walk(c: Checker, walk: list, steps: list[str] | None, result: dict) -> None:
    if not walk:
        c.problem(None, "no **Playbook walk**. Every call that isn't discovery gets one line per playbook step")
        return
    seen: dict[str, int] = {}
    names = []
    for number, text, rest in walk:
        if number == walk[0][0] and not text.startswith("- "):
            continue
        match = WALK_LINE.match(text)
        if not match:
            c.problem(number, "a walk line needs the form - Done. [Step]: \"quote\" (timestamp). Marks: Done, Near-miss, Missed, Not this call")
            continue
        mark, name, detail = match.group(1), match.group(2).strip(), match.group(3)
        names.append(name)
        result["walk"].append({"step": name, "mark": mark})
        seen[step_key(name)] = seen.get(step_key(name), 0) + 1
        found = c.call_quotes(number, detail, "walk")
        if mark in ("Done", "Near-miss") and not found and c.index is not None:
            c.problem(number, f"{mark} on {name} needs a quote from the call")
        if mark == "Missed" and not found and "not in the transcript" not in detail.lower() and c.index is not None:
            c.problem(number, f"Missed on {name} needs the quote where it should have happened, or Not in the transcript")
        if mark == "Not this call" and len(detail.split()) < 2:
            c.problem(number, f"Not this call on {name} needs a short reason")
    if steps:
        wanted = {step_key(s): s for s in steps}
        for key, step in wanted.items():
            if seen.get(key, 0) == 0:
                c.problem(None, f"the walk has no line for the playbook step \"{step}\"")
            elif seen[key] > 1:
                c.problem(None, f"the walk has {seen[key]} lines for \"{step}\". Give each step one line")
        for name in names:
            if step_key(name) not in wanted:
                c.problem(None, f"\"{name}\" isn't a step in the playbook. Use the playbook's step names")


def check_try_and_ask(c: Checker, review: dict) -> None:
    rows = section_lines(review, "try")
    if rows and not any(q["suggestion"] for _, _, rest in rows for q in quotes_in(rest, "try")):
        c.problem(rows[0][0], "Try next time needs the exact words to say, as Next time, try: \"...\"")
    rows = section_lines(review, "ask")
    if rows and not any(QUOTE.search(rest) for _, _, rest in rows):
        c.problem(rows[0][0], "Ask on the next call needs the question in quotes, word for word")


def check_commitments(c: Checker, review: dict) -> None:
    rows = [(n, t) for n, t, _ in section_lines(review, "commitments") if t.startswith("- ")]
    sides = {"Ours": 0, "Theirs": 0}
    for number, text in rows:
        match = re.match(r"^- (Ours|Theirs)\. (.*)$", text)
        if not match:
            c.problem(number, "a commitment line starts - Ours. or - Theirs.")
            continue
        side, detail = match.group(1), match.group(2)
        sides[side] += 1
        if detail.lower().startswith("none"):
            continue
        if not WHEN.search(detail.split('"', 1)[0]):
            c.problem(number, f"a commitment with no when: {detail[:60]}. Say when, or write no date set")
        found = c.call_quotes(number, detail, "commitments")
        if not found and c.index is not None:
            c.problem(number, "each commitment needs the quote where it was made")
            continue
        speakers = [h["speaker"] for _, holders in found for h in holders if h["speaker"]]
        if speakers and c.sides_checkable:
            ours = [s for s in speakers if c.is_seller(s)]
            if side == "Ours" and not ours:
                c.problem(number, f"an Ours commitment quotes {speakers[0]}, who isn't a seller. Quote your side's words, or name your side with --seller")
            if side == "Theirs" and len(ours) == len(speakers):
                c.problem(number, f"a Theirs commitment quotes {speakers[0]}, a seller. Quote the buyer's words")
    if rows:
        for side, count in sides.items():
            if count == 0:
                c.problem(None, f"no {side} line under Commitments. Write - {side}. None on the call, when there were none")


def check_crm(c: Checker, review: dict) -> None:
    rows = section_lines(review, "crm")
    if not rows:
        return
    text = " ".join(rest for _, _, rest in rows)
    for field in CRM_FIELDS:
        if field not in text:
            c.problem(rows[0][0], f"For the CRM needs {field} Write Not in the transcript when the call didn't say")


def check_qualification(c: Checker, review: dict) -> None:
    rows = section_lines(review, "qualification")
    if not rows:
        return
    number, _, text = rows[0]
    grades = {name.strip(): color.lower() for name, color in re.findall(r"([A-Z][A-Za-z' ]+?): (green|yellow|red)\b", text, re.IGNORECASE)}
    missing = [name for name in QUALIFICATION.values() if name not in grades]
    if missing:
        c.problem(number, f"the Qualification line needs a color for {', '.join(missing)}")
        return
    letters = {letter: grades[name] == "green" for letter, name in QUALIFICATION.items()}
    expected = VERDICT_LABEL[verdict(letters)]
    said = "Not yet qualified" if "not yet qualified" in text.lower() else ("Qualified" if "qualified" in text.lower() else None)
    if said != expected:
        c.problem(number, f"the Qualification line should end {expected}: {deal_reason(letters)}")


def check_concessions(c: Checker, review: dict) -> None:
    for number, text, _ in section_lines(review, "concessions"):
        if not text.startswith("- "):
            continue
        if "Gave:" not in text or "Got:" not in text:
            c.problem(number, "a concession line needs Gave: and Got:, even when you got nothing")
            continue
        gave, got = text.split("Got:", 1)
        if not c.call_quotes(number, gave, "concessions") and c.index is not None:
            c.problem(number, "each concession needs the quote where it was offered")
        if not c.call_quotes(number, got, "concessions") and "nothing" not in got.lower() and c.index is not None:
            c.problem(number, "say what you got for it with its quote, or write Got: nothing asked in return")


def check_talk(c: Checker, review: dict, transcript: str | None) -> None:
    """A talk time marked computed must match the count."""
    rows = section_lines(review, "talk")
    if not rows or transcript is None or "(computed)" not in rows[0][1].lower():
        return
    result = talk_time(transcript, c.sellers)
    if not result["labeled"]:
        c.problem(rows[0][0], "talk time says computed, but the transcript has no speaker turns to count. Label it estimate")
        return
    said = re.findall(r"(\d+)%", rows[0][2])
    expected = re.findall(r"(\d+)%", result["line"])
    if said != expected:
        c.problem(rows[0][0], f"talk time says {', '.join(said)} percent, the count gives {result['line'].split('** ', 1)[-1]}")


def check_email(c: Checker, review: dict) -> None:
    if "email" not in review["sections"]:
        return
    first = review["sections"]["email"][0][0]
    body = "\n".join(review["email"]).strip()
    if not body:
        c.problem(first, "put the follow-up email in a code block under its label")
        return
    count = words(body)
    if count > MAX_EMAIL_WORDS:
        c.problem(first, f"the follow-up email has {count} words. Keep it under 150")
    for match in PLACEHOLDER.finditer(body):
        c.problem(first, f"the follow-up email still has a placeholder, {match.group(0)}. Fill it in or ask")


def check_plan(c: Checker, review: dict) -> None:
    for number, text, rest in section_lines(review, "plan"):
        if not text.startswith("- "):
            c.call_quotes(number, rest, "plan")
            continue
        match = MARKED_LINE.match(text)
        mark = match.group(1).strip().lower() if match else ""
        if mark not in PLAN_FOUND | PLAN_NOT_FOUND:
            c.problem(number, "a plan line starts with one of: Happened, Partly, Didn't happen")
            continue
        found = c.call_quotes(number, match.group(2), "plan")
        if mark in PLAN_FOUND and not found and c.index is not None:
            c.problem(number, f"{match.group(1)} needs the quote from the call that shows it")


# ---------- the command line ----------

def read(path: str) -> str:
    if path == "-":
        return sys.stdin.buffer.read().decode("utf-8-sig", errors="replace")
    return Path(path).read_text(encoding="utf-8-sig", errors="replace")


def report(name: str, result: dict, transcript_given: bool) -> None:
    r = result["recomputed"]
    if result["kind"] == "discovery" and r and not r.get("custom"):
        print(f"{name}: discovery call. The grades give: {headline(r)}")
        print(f"Deal: {VERDICT_LABEL[r['verdict']]}: {r['reason']}")
    elif result["kind"] == "discovery" and r:
        print(f"{name}: discovery call on your own outcomes. The grades give {r['points']}/{r['max']}.")
    elif result["kind"] == "discovery":
        print(f"{name}: discovery call, but the scorecard doesn't have its outcomes in order.")
    elif result["kind"] == "walk":
        marks = [w["mark"] for w in result["walk"]]
        counts = ", ".join(f"{marks.count(m)} {m.lower()}" for m in ("Done", "Near-miss", "Missed", "Not this call") if marks.count(m))
        print(f"{name}: playbook walk, {len(marks)} steps: {counts or 'none'}.")
    elif result["kind"] == "parts":
        print(f"{name}: a short reply, checked part by part.")
    else:
        print(f"{name}: not a sales call.")
    if transcript_given:
        print(f"Quotes checked against the transcript: {result['quotes_checked']}")
        if result["original"]:
            print("Every word and time matches --original. Only speaker labels changed.")
    else:
        print("Quotes not checked. Add --transcript to check them.")
    print(f"Words in the coaching part: {result['words']}")
    for problem in result["problems"]:
        print(f"PROBLEM: {problem}")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("review", nargs="?", help="The drafted review, a Markdown file, or - for standard input.")
    parser.add_argument("--talk", metavar="TRANSCRIPT", help="Print the talk time line for this transcript, and stop.")
    parser.add_argument("--transcript", help="The call transcript, to check every quote.")
    parser.add_argument("--playbook", help="The playbook the review walks, to check it has each numbered step once.")
    parser.add_argument("--prep", help="The prep note, for planned lines in the Plan against the call part.")
    parser.add_argument("--original", help="When --transcript is a copy with speaker names added, the export it came from, to prove only labels changed.")
    parser.add_argument("--seller", default="", help="Everyone on your side of the call, comma-separated, rep first. Default: the rep in the header.")
    parser.add_argument("--company", default="", help="With --talk, the name for their side when more than one person spoke for it.")
    parser.add_argument("--parts", default="", help="For a short reply, the only parts it holds, comma-separated: " + ", ".join(PARTS) + ".")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sellers = [s.strip() for s in args.seller.split(",") if s.strip()]

    if args.talk:
        result = talk_time(read(args.talk), sellers, args.company)
        if result["error"]:
            print(f"PROBLEM: {result['error'][0].upper()}{result['error'][1:]}.")
            return 1
        print(result["line"])
        total = sum(s["words"] for s in result["speakers"])
        for s in result["speakers"]:
            print(f"- {s['name']}: {s['words']} words, {js_round(s['words'] / total * 100)}%")
        for line in result["checks"]:
            print(f"check: {line}")
        return 0

    if not args.review:
        parser.error("give a review file, or --talk <transcript>")
    steps = None
    if args.playbook:
        steps = playbook_steps(read(args.playbook))
        if not steps:
            print("PROBLEM: no numbered steps in the playbook, such as '## 1. Open'. Number its steps in a copy first")
            print("check_review: 1 problems")
            return 1
    transcript = read(args.transcript) if args.transcript else None
    if args.original and transcript is None:
        parser.error("--original needs --transcript, the named copy")
    parts = [p.strip() for p in args.parts.split(",") if p.strip()] or None
    result = check(read(args.review), transcript, read(args.prep) if args.prep else None, steps, sellers or None, parts,
                   read(args.original) if args.original else None)
    report(Path(args.review).name if args.review != "-" else "review", result, transcript is not None)
    print(f"check_review: {len(result['problems'])} problems")
    return 1 if result["problems"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
