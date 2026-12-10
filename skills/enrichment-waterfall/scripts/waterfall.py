"""Join an enrichment run's findings to its list, check every value, and write the output.

Usage:
    python waterfall.py <run folder> [--bar "Email=verified"] [--fields "Domain,Email"] [--check]

Reads <run folder>/input.csv, findings.csv and plan.md. Each field's bar is the first
label word in its "Good enough" cell in plan.md, unless --bar sets it. Writes
enriched.csv, summary.md and, when nothing is wrong, import.csv, unless --check is
given. Prints the summary and every problem, and exits 1 when there is a problem.

Python 3.8 or later, standard library only.
"""
import argparse
import csv
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlparse

LADDER = ["confirmed", "likely", "inferred", "unsure"]
EMAIL_LADDER = ["verified", "unverifiable", "published", "provider", "unchecked"]
LABELS = set(LADDER) | {"not found"}
EMAIL_LABELS = set(EMAIL_LADDER) | {"not found"}
GUESS_LABELS = {"guess", "not found", "not needed"}
DEFAULT_BAR = {"general": "likely", "email": "provider"}
NEEDS_NOTE = {"unsure", "inferred", "not found"}
PLACEHOLDERS = {"doe", "johndoe", "jdoe", "jsmith", "john.smith", "test", "example",
                "firstname.lastname", "first.last", "firstname", "yourname", "your.name", "name", "email"}
BARRED = ("linkedin.com", "x.com", "twitter.com")
DATA_SITES = {"crunchbase.com", "pitchbook.com", "cbinsights.com", "tracxn.com", "dealroom.co", "craft.co",
              "owler.com", "growjo.com", "zoominfo.com", "apollo.io", "rocketreach.co", "lusha.com",
              "leadiq.com", "signalhire.com", "contactout.com", "tipranks.com", "reveliolabs.com",
              "glassdoor.com", "comparably.com", "wellfound.com", "theorg.com", "prospeo.io", "startuphub.ai"}
BUILT_IN = re.compile(r"^builtin[a-z]*\.(com|org)$")
FINDING_COLUMNS = ["row", "field", "value", "label", "source", "date", "credits", "note"]
ROW_ID = re.compile(r"^(\d+)(?:\.(\d+))?$")
DATE = re.compile(r"^(\d{4}(-\d{2}(-\d{2})?)?|undated)$")
ADDRESS = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SOURCE = re.compile(r"^(https?://[^\s]+|(provider|verifier|crm):[^\s].*|input|person)$")


def read_text(path):
    data = path.read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def read_input(path):
    text = read_text(path)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [r for r in csv.reader(text.splitlines(), dialect) if any(c.strip() for c in r)]
    if not rows:
        sys.exit(f"{path} is empty")
    header, body = rows[0], rows[1:]
    width = len(header)
    return header, [r + [""] * (width - len(r)) if len(r) < width else r for r in body]


def read_findings(path):
    reader = csv.DictReader(read_text(path).splitlines())
    names = {(n or "").strip().lower(): n for n in (reader.fieldnames or [])}
    missing = [c for c in FINDING_COLUMNS if c not in names]
    if missing:
        sys.exit(f"{path} lacks the columns: {', '.join(missing)}. Its header must be: {','.join(FINDING_COLUMNS)}")
    out = []
    for n, raw in enumerate(reader, 2):
        f = {c: (raw.get(names[c]) or "").strip() for c in FINDING_COLUMNS}
        f["line"] = n
        f["label"] = f["label"].lower()
        m = ROW_ID.match(f["row"])
        if m:
            f["row"] = str(int(m.group(1))) + (f".{int(m.group(2))}" if m.group(2) else "")
        out.append(f)
    return out


def plain(name):
    return re.sub(r"\(.*?\)|[`*_]", "", name).strip().lower()


def first_label(text, ladder):
    hits = [(m.start(), w) for w in ladder for m in re.finditer(rf"\b{w}\b", text.lower())]
    return min(hits)[1] if hits else None


def read_plan(path):
    """Return {field: bar cell}, the plan's field order, and words on lines that name a verifier."""
    cells, order, verifier_text = {}, [], ""
    if not path.is_file():
        return cells, order, verifier_text
    columns = None
    for line in read_text(path).splitlines():
        if "verif" in line.lower():
            verifier_text += " " + line.lower()
        if not line.strip().startswith("|"):
            columns = None
            continue
        parts = [p.strip() for p in line.strip().strip("|").split("|")]
        lowered = [p.lower() for p in parts]
        if "field" in lowered and "good enough" in lowered:
            columns = (lowered.index("field"), lowered.index("good enough"))
            continue
        if columns and len(parts) > max(columns) and not set(parts[0]) <= set("-: "):
            name = plain(parts[columns[0]])
            if name:
                cells[name] = parts[columns[1]]
                order.append(name)
    return cells, order, verifier_text


def is_email(field):
    return "email" in field.lower() and "guess" not in field.lower()


def is_guess(field):
    return "email" in field.lower() and "guess" in field.lower()


def site(url):
    host = urlparse(url).netloc.lower().rsplit("@", 1)[-1].split(":")[0]
    host = host[4:] if host.startswith("www.") else host
    parts = host.split(".")
    if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in {"co", "com", "org", "net", "ac", "gov", "edu"}:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def barred(url):
    host = site(url) if url.startswith("http") else ""
    return any(host == b for b in BARRED)


def from_provider(source):
    """A data provider's tool, or its own website, directories and profile sites included.
    A provider's news site is journalism, not data."""
    if source.startswith(("provider:", "verifier:")):
        return True
    host = urlparse(source).netloc.lower() if source.startswith("http") else ""
    return bool(host) and not host.startswith("news.") and (site(source) in DATA_SITES or bool(BUILT_IN.match(site(source))))


def check(f, rows, verifier_text, problems):
    where = f"findings.csv line {f['line']} (row {f['row']}, {f['field'] or 'no field'})"
    m = ROW_ID.match(f["row"])
    if not m or not 1 <= int(m.group(1)) <= rows:
        problems.append(f"{where}: row id must be 1 to {rows}, or a person at a row such as 7.1")
        return
    if not f["field"]:
        problems.append(f"{where}: no field name")
        return
    value, label, field, note = f["value"], f["label"], f["field"], f["note"]
    if field.lower() == "skip":
        if not value or not f["source"]:
            problems.append(f"{where}: a Skip line needs the reason as its value, and a source")
        if m.group(2):
            problems.append(f"{where}: skip a company's row, not one person")
        return
    allowed = GUESS_LABELS if is_guess(field) else EMAIL_LABELS if is_email(field) else LABELS
    if label not in allowed:
        hint = ". A pattern guess belongs in an Email guess field" if label == "guess" else ""
        problems.append(f"{where}: label '{label}' must be one of: {', '.join(sorted(allowed))}{hint}")
    blank_labels = {"not found", "not needed"}
    if not value and label not in blank_labels:
        problems.append(f"{where}: a blank value must be labeled not found")
    if value and label in blank_labels:
        problems.append(f"{where}: a value labeled {label}. Blank it, or give its real label")
    if label in NEEDS_NOTE and not note:
        problems.append(f"{where}: '{label}' needs a note: what would settle it, what it rests on, or where you looked")
    if f["credits"]:
        try:
            if float(f["credits"]) < 0:
                raise ValueError
        except ValueError:
            problems.append(f"{where}: credits must be a number, or blank")
    if not value:
        return
    parts = [p.strip() for p in f["source"].split("|") if p.strip()]
    if not parts:
        problems.append(f"{where}: a value with no source")
    for p in parts:
        if not SOURCE.match(p):
            problems.append(f"{where}: source '{p}' must be a URL, provider:<name>, verifier:<name>, crm:<name>, input or person")
        elif barred(p) and not (label == "unsure" and any(b in value.lower() for b in BARRED)):
            problems.append(f"{where}: {p} can't back a value, since its pages are never opened. "
                            "Cite a page you opened. Only a profile URL seen in a search result may cite it, labeled unsure")
    if not DATE.match(f["date"]):
        problems.append(f"{where}: date '{f['date']}' must be YYYY-MM-DD, YYYY-MM, YYYY or undated")
    pages = [p for p in parts if p.startswith("http") and not from_provider(p)]
    if label in ("confirmed", "likely") and parts and all(from_provider(p) for p in parts):
        problems.append(f"{where}: data providers alone are unsure, whether a tool or their websites. "
                        "Find a page that isn't a data provider's, or label it unsure")
    elif label == "confirmed" and "official record" not in note.lower():
        groups = {site(p) for p in pages}
        groups |= {"data providers" for p in parts if from_provider(p)}
        if len(groups) < 2 or not pages:
            problems.append(f"{where}: confirmed needs two independent sources, one a page you opened, "
                            "or a note that names an official record")
    if is_email(field) or is_guess(field):
        if not ADDRESS.match(value):
            problems.append(f"{where}: '{value}' isn't an email address")
        elif value.lower().split("@")[0] in PLACEHOLDERS:
            problems.append(f"{where}: '{value}' is a placeholder address. Drop it")
        if label == "verified":
            named = [p.split(":", 1)[1].strip().lower() for p in parts if p.startswith(("verifier:", "provider:"))]
            if not any(p.startswith("verifier:") for p in parts) and not any(n and n in verifier_text for n in named):
                problems.append(f"{where}: verified needs the verifier as a source, as verifier:<name>, "
                                "or a provider the plan names as the verifier")


def meets(label, bar, ladder):
    return label in ladder and bar in ladder and ladder.index(label) <= ladder.index(bar)


def main():
    ap = argparse.ArgumentParser(description="Check an enrichment run and write its output files.")
    ap.add_argument("folder", type=Path)
    ap.add_argument("--bar", action="append", default=[], help="a field's bar, such as Email=verified. Repeat for more")
    ap.add_argument("--fields", help="the new columns' order, comma separated")
    ap.add_argument("--check", action="store_true", help="check and summarize only, write nothing")
    args = ap.parse_args()
    folder = args.folder
    for name in ("input.csv", "findings.csv"):
        if not (folder / name).is_file():
            sys.exit(f"No {name} in {folder}")
    header, body = read_input(folder / "input.csv")
    findings = read_findings(folder / "findings.csv")
    plan_cells, plan_order, verifier_text = read_plan(folder / "plan.md")
    for item in args.bar:
        key, _, word = item.partition("=")
        plan_cells[plain(key)] = word
    problems = []

    credits = Counter()
    for f in findings:
        try:
            spent = float(f["credits"]) if f["credits"] else 0
        except ValueError:
            spent = 0
        if spent:
            payers = [p.strip() for p in f["source"].split("|") if p.strip().startswith(("provider:", "verifier:"))]
            credits[payers[0] if payers else "no provider named"] += spent

    latest = {}
    for f in findings:
        latest[(f["row"], f["field"])] = f
    for f in latest.values():
        check(f, len(body), verifier_text, problems)

    fields = []
    for f in findings:
        if f["field"] and f["field"].lower() != "skip" and f["field"] not in fields:
            fields.append(f["field"])
    rank = {name: i for i, name in enumerate(plan_order)}
    fields.sort(key=lambda x: rank.get(plain(x), len(rank)))
    if args.fields:
        wanted = [x.strip() for x in args.fields.split(",") if x.strip()]
        fields = [x for x in wanted if x in fields] + [x for x in fields if x not in wanted]
    lowered = Counter(x.lower() for x in fields)
    for x in sorted(k for k, n in lowered.items() if n > 1):
        problems.append(f"Field names differ only in case: {', '.join(y for y in fields if y.lower() == x)}. Use one")

    if plan_order:
        for x in fields:
            if plain(x) not in plan_cells and plain(x) != "name":
                problems.append(f"Field '{x}' has no row in plan.md's table. Use the plan's name for it, or add its row with a bar")
    bars = {}
    for x in fields:
        ladder = EMAIL_LADDER if is_email(x) else LADDER
        cell = plan_cells.get(plain(x), "")
        word = first_label(cell, ladder)
        if is_guess(x):
            bars[x] = ("none", "never imported")
        elif word:
            bars[x] = (word, "plan.md" if not any(plain(b.partition("=")[0]) == plain(x) for b in args.bar) else "--bar")
        else:
            bars[x] = (DEFAULT_BAR["email" if is_email(x) else "general"], "default, no bar read from plan.md")

    skipped = {}
    for (row, field), f in latest.items():
        if field.lower() == "skip" and f["value"]:
            skipped[row] = f["value"]
    people = defaultdict(list)
    for row, _ in latest:
        m = ROW_ID.match(row)
        if m and m.group(2) and 1 <= int(m.group(1)) <= len(body):
            if row not in people[m.group(1)]:
                people[m.group(1)].append(row)
    person_fields = {field for (row, field) in latest if "." in row}

    units = []
    for i in range(1, len(body) + 1):
        base = str(i)
        for uid in sorted(people[base], key=lambda r: int(r.split(".")[1])) or [base]:
            units.append((base, uid))

    taken = set(header)
    new_columns = ["Row" if "Row" not in taken else "Enriched row"]
    for x in fields:
        four = [x, f"{x} source", f"{x} date", f"{x} label"]
        new_columns += [f"Enriched {c}" for c in four] if any(c in taken for c in four) else four
    new_columns.append("Notes" if "Notes" not in taken else "Enriched notes")
    out_header = header + new_columns

    enriched, importable = [], []
    tally = {x: Counter() for x in fields}
    seen = {x: set() for x in fields}
    addresses = defaultdict(set)
    for base, uid in units:
        original = body[int(base) - 1]
        if base in skipped:
            enriched.append(original + [uid] + [""] * (4 * len(fields)) + [f"Skipped: {skipped[base]}"])
            continue
        cells, safe, notes, safe_notes = [uid], [uid], [], []
        for x in fields:
            f = latest.get((uid, x)) or latest.get((base, x))
            if f is None:
                key = uid if x in person_fields else base
                if key not in seen[x]:
                    seen[x].add(key)
                    tally[x]["not tried"] += 1
                cells += ["", "", "", ""]
                safe += ["", "", "", ""]
                continue
            ladder = EMAIL_LADDER if is_email(x) else LADDER
            ok = bool(f["value"]) and not is_guess(x) and meets(f["label"], bars[x][0], ladder)
            if f["row"] not in seen[x]:
                seen[x].add(f["row"])
                if f["label"] == "not needed":
                    tally[x]["not needed"] += 1
                else:
                    tally[x]["found" if f["value"] else "not found"] += 1
                if f["value"]:
                    tally[x][f["label"]] += 1
                    tally[x]["meets bar"] += ok
                if f["value"] and is_email(x):
                    addresses[f["value"].lower()].add(f["row"])
            four = [f["value"], f["source"], f["date"], f["label"]]
            cells += four
            safe += four if ok else ["", "", "", ""]
            if f["note"]:
                notes.append(f"{x}: {f['note']}")
                if ok or not f["value"]:
                    safe_notes.append(f"{x}: {f['note']}")
        enriched.append(original + cells + [" | ".join(notes)])
        importable.append(original + safe + [" | ".join(safe_notes)])

    for address, rows in sorted(addresses.items()):
        if len(rows) > 1:
            problems.append(f"{address} is on more than one row: {', '.join(sorted(rows))}. One of them is wrong")

    kept = len(body) - len(skipped)
    lines = ["# Enrichment summary", "",
             f"{len(body)} rows in the list, {kept} kept, {len(skipped)} skipped. {len(units)} output lines.", "",
             "| Field | Bar | Found | Meets bar | Hit rate | By label | Not found | Not tried |",
             "|---|---|---|---|---|---|---|---|"]
    for x in fields:
        t = tally[x]
        total = t["found"] + t["not found"] + t["not tried"]
        rate = f"{100 * t['found'] / total:.0f}%" if total else "n/a"
        allowed = GUESS_LABELS if is_guess(x) else EMAIL_LABELS if is_email(x) else LABELS
        by = ", ".join(f"{k} {t[k]}" for k in sorted(allowed - {"not found"}) if t[k])
        lines.append(f"| {x} | {bars[x][0]} | {t['found']} | {t['meets bar']} | {rate} | {by or 'none'} | "
                     f"{t['not found']} | {t['not tried']} |")
    lines += ["", "Bars: " + ". ".join(f"{x}, {b} ({how})" for x, (b, how) in bars.items()) + "."]
    if skipped:
        lines += ["", "## Skipped", ""] + [f"- {r}: {n}" for r, n in Counter(skipped.values()).most_common()]
    lines += ["", "## Spend", ""]
    lines += [f"- {s}: {c:g} credits" for s, c in credits.most_common()] or ["- No credits recorded."]
    lines += ["", "## Problems", ""] + ([f"- {p}" for p in problems] or ["None."])
    summary = "\n".join(lines) + "\n"

    written = []
    if not args.check:
        outputs = [("enriched.csv", enriched)] + ([] if problems else [("import.csv", importable)])
        for name, rows in outputs:
            with open(folder / name, "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.writer(fh)
                w.writerow(out_header)
                w.writerows(rows)
            written.append(name)
        (folder / "summary.md").write_text(summary, encoding="utf-8")
        written.append("summary.md")
        stale = folder / "import.csv"
        if problems and stale.exists():
            stale.unlink()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(summary)
    if written:
        print(f"Wrote {', '.join(written)} in {folder}.")
    if problems:
        print("No import.csv until every problem is fixed. Fix them in findings.csv and run this again.")
    else:
        print("End the hand-back with these two lines, filled in:")
        print("Page reads: <n> in all, about <n> a row (plan: <n>).")
        print("Would add the most: <source>, for <field>.")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
