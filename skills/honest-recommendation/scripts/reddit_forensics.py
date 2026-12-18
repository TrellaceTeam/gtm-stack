#!/usr/bin/env python3
"""Score Reddit threads and accounts for brand astroturfing signals.

Reddit is the most heavily seeded surface for AI citation manipulation
(fake first-person reviews, planted questions answered by brand accounts,
aged accounts, vote manipulation, brand-run subreddits). This script turns
the public posting record into explainable risk signals.

Signals are probabilistic. Real fans, disclosed employees and new users can
trip them. Treat scores as triage for human review, never as proof, and never
use them to harass or deanonymise anyone. Report through Reddit and moderators.

Data access:
  * Live: Reddit's public JSON endpoints, rate-limited, with no sign-in or key.
  * When Reddit refuses (403 or 429), the Arctic Shift archive's copy of the thread
    and its authors' posts. One refused thread sends the rest of the run there. It holds no account age or karma, so those count as
    unknown, and its scores settle about 36 hours after posting. Calls to it start at least 1 s apart, whatever
    --delay is, and when it asks to slow down (HTTP 422 "slow down", or 429) the run waits and retries within a fixed budget.
    Run threads in one call (repeat --thread) or one after another, never side by side.
    Each call has a 30 s limit and the run a --deadline (300 s by default). What the deadline cuts off is
    listed under time_limit and its accounts count as unchecked.
  * An account whose history can't be read is "unknown", never low, and a thread whose
    brand mentions come mostly from unknown accounts isn't cleared.
  * A writer who says they work for or build a tracked brand is a disclosed insider (C8): listed under
    insider_comments and left out of the astroturf scoring for that brand. A denial ("I'm not affiliated
    with X") is no disclosure: the comment stays in the scoring and is noted.
  * Endorsements count only brands in brands.json. Recommending many named products across many
    subreddits is its own signal (promotion breadth), and a question from such an account is flagged.
  * One progress line per account goes to stderr.
  * --cache-dir saves every raw response (evidence, and re-runs are free).
  * --offline-dir reads only from a cache directory (no network).

Usage:
  python reddit_forensics.py --thread https://www.reddit.com/r/<sub>/comments/<id>/... --brands brands.json --brand <name>
  python reddit_forensics.py --search "<name>" --subreddit <subreddit> --max-threads 5 --brands brands.json --cache-dir rf_cache
  python reddit_forensics.py --thread <id> --brand <name> --offline-dir rf_cache --as-of 2026-10-01
Output: JSON on stdout, or in --out.
"""
from __future__ import annotations

import argparse
import email.utils
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from itertools import combinations

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import emit, fail, jaccard, load_json_asset, now_iso, shingles  # noqa: E402

DEFAULT_UA = "script:honest-recommendation:1.0 (research)"
ARCHIVE = "https://arctic-shift.photon-reddit.com/api"
SKIP_AUTHORS = {"[deleted]", "AutoModerator", None, ""}
# The archive's README: "a couple requests per second" is fine, limits move with server load, and a
# 429 carries X-RateLimit-Reset (seconds). Going faster gets HTTP 422 {"error": "Timeout. Maybe slow down a bit"}.
ARCHIVE_GAP = 1.0        # seconds between archive calls
ARCHIVE_TRIES = 4        # tries per call while the archive asks to slow down (waits 2, 4 and 8 s)
THROTTLE_BUDGET = 90.0   # most seconds one run waits on slow-down answers, then it stops retrying
MAX_WAIT = 60.0          # longest single wait, even when X-RateLimit-Reset asks for more
SLOW_DOWN = re.compile(r"slow down|\btime(?:d)?\s?out\b|rate.?limit", re.I)
# Only the fields account_features reads, so author lookups come back about five times smaller.
FIELDS = {"comments": "id,link_id,subreddit,created_utc,body", "posts": "id,subreddit,created_utc,title,selftext,url"}
EARLY_MINUTES = 360      # an "early" answer comes within six hours of the post
FAST_REPLY = 5           # minutes: a reply this fast to its parent comment is "fast"
CALL_TIMEOUT = 30.0      # seconds one network call may take, response included
DEFAULT_DEADLINE = 300   # seconds a run may spend on the network (--deadline), then it skips what's left
BREADTH_NAMES, BREADTH_SUBS = 10, 8  # recommending this many named products across this many subreddits
# ... from a history spread thin: at least this many subreddits, and at least this share of its items in distinct ones.
# A seeding account comments once each in dozens of unrelated subreddits. A heavy commenter keeps to a few.
BREADTH_SPREAD_SUBS, BREADTH_SPREAD_SHARE = 20, 0.5

FIRST_PERSON_POS = re.compile(
    r"\b(?:i|we|my team|our team|my company|our company)\b[^.!?\n]{0,50}\b(?:use|uses|using|used|switched|love|loves|loved|recommend|recommends|tried|went with|moved to|chose|picked)\b"
    r"|\b(?:game[- ]?changer|life ?saver|highly recommend|can'?t recommend [^.!?]{0,20} enough|hands down|best decision|changed my life|worth every penny|no brainer)\b",
    re.I)
# Choices stated without "I" or "we": "Landed on X because", "X ended up being the sweet spot for us", "X surprised me".
CHOICE_RX = re.compile(
    r"\b(?:landed on|settled on|stuck with|went with|(?:keep|kept) coming back to"
    r"|ended up (?:on|with|going with|using|choosing|picking|switching to|moving to|being)"
    r"|sweet spot|surprised me|haven['’]?t looked back|(?:works?|worked) (?:great|well|perfectly) for (?:us|me))\b", re.I)
# The brand is the thing left or turned down: "switched from X", "chose Y over X", "don't use X", "better than X".
# Read only the last NOT_FOR_WINDOW characters before the brand. \w and \W never overlap, so the match is linear.
NOT_FOR = re.compile(r"(?:\b(?:from|than|instead of|not|never|avoid(?:ed)?|ditch(?:ed)?|dropped|left|quit|stop|stopped|cancel(?:l?ed)?)"
                     r"|\bover(?!\s+to\b)|n['’]t)\W+(?:\w+\W+)?$", re.I)
NOT_FOR_WINDOW = 40
# A complaint in the same clause after the brand: "We tried Pipedrive and hated it", "Pipedrive was too basic".
NEG_AFTER = re.compile(r"\b(?:hated?|hates|awful|terrible|horrible|worst|overpriced|clunky|buggy|useless|garbage|nightmare|sucks?"
                       r"|regret(?:ted)?|disappoint\w*|frustrat\w*|broken|too (?:basic|expensive|pricey|limited|slow|complex|complicated))\b",
                       re.I)
# Where a complaint stops being about the brand: a clause break, or a turning word followed by another name, as in
# "We switched to Pipedrive because Salesforce was too expensive". "We used Pipedrive and after a month it was a
# nightmare" keeps its complaint, since no name follows "after".
CLAUSE_END = re.compile(r"[,;:]|\b(?i:but|while|whereas|though|because|since|after|than|over|unlike|instead\s+of"
                        r"|compared\s+(?:to|with))\s+(?=(?!(?:I|It|Its|The|This|That|These|Those|They|We|My|Our|Their|He|She)\b)[A-Z])")
SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
# One name token: "Notably", "Monday.com", "Fireflies.ai". No trailing full stop, so "Ellis. It's" reads as "Ellis".
_NAME = r"[A-Z][\w&\-]{2,}(?:\.[a-z]{2,4})?"
ENDORSE_NAME = re.compile(
    r"(?i:\b(?:switched to|been using|started using|i use|we use|i love|we love|highly recommend|i recommend|we recommend|went with|moved to|try|tried|check out)\b)"
    rf"\s+({_NAME}(?: {_NAME})?)")
NAME_STOP = {"The", "This", "That", "These", "Those", "It", "Its", "My", "Our", "Their", "Your", "His", "Her",
             "Them", "They", "We", "You", "Reddit", "Google", "Excel", "Sheets", "Word", "ChatGPT", "Claude",
             "Gemini", "Copilot", "AI", "Yes", "No", "Not", "But", "And", "Also", "Just", "Some", "Any",
             "One", "Two", "Monday", "Friday", "Amazon", "Apple", "Windows", "Linux", "Mac", "iPhone", "Android",
             "YouTube", "Youtube", "Facebook", "Instagram", "TikTok", "Twitter", "LinkedIn", "Discord", "Netflix",
             "Been", "Then", "There", "Here", "What", "When", "Where", "Which", "Both", "Each", "Every", "All",
             "Something", "Anything", "Everything", "Maybe", "Please"}
QUESTION_RX = re.compile(r"\b(?:recommend|recommendations?|best|alternatives?|which|looking for|suggestions?|vs\.?|worth it|any good)\b|\?", re.I)
# A writer's stated tie to a product: "I work for X", "I'm the founder of X", "I'm part of the team behind X".
_WHO = r"((?:[^.,;:!?()\n]|\.(?=\w)){1,40})"  # a dot only inside a name, as in forms.app
TIE_RX = re.compile(
    rf"\bi\s+(?:work|worked)\s+(?:for|at)\s+{_WHO}"
    rf"|\b(?:i['’]?m|i\s+am)\s+(?:the\s+|a\s+|an\s+|one\s+of\s+the\s+)?(?:co-?)?(?:founder|ceo|cto|developer|dev|maker|creator|employee)s?\s+(?:of|at|behind)\s+{_WHO}"
    rf"|\b(?:i['’]?m|i\s+am|we['’]?re|we\s+are)\s+(?:a\s+)?(?:part\s+of\s+|on\s+)?the\s+team\s+(?:at|behind|that\s+(?:built|builds|makes))\s+{_WHO}",
    re.I)  # Not a bare "I built X": "I built an Apollo alternative" is a rival.
# "Disclosure: I work with BoldSign", "(Full disclosure: I work for them.)": a marker plus an insider word.
# "I'm not affiliated with X", "I don't work for X", "no ties to X": a denial, not a tie. Often an astroturf line.
DENIED_TIE = re.compile(r"(?:\b(?:not|never|no)|n['’]t)\s+(?:\w+\s+){0,2}?(?:affiliated|affiliation|ties?|tied|connected|connection"
                        r"|associated|work|works|worked|working|employee|employed|paid|sponsored|partner(?:ed)?|relationship)\b"
                        r"|\bunaffiliated\b|\bjust\s+an?\s+(?:happy\s+|satisfied\s+)?(?:user|customer|fan)\b", re.I)
DISCLOSE_MARK = re.compile(r"\bdisclos(?:ure|ing)\b|\bdisclaimer\b|\bfor\s+transparency\b", re.I)
INSIDER_WORD = re.compile(r"\b(?:work|worked|working|employee|co-?founders?|cofounders?|founders?|team|built|build|building|builders?"
                          r"|dev|developer|run|ceo|cto|my\s+company|our\s+(?:product|company|tool)|affiliated)\b", re.I)

_SIG = load_json_asset("conflict_signals.json")
AFFILIATE_HOSTS = [d.lower() for d in _SIG["affiliate_domains"]]
AFFILIATE_KEYS = {k.lower() for k in _SIG["affiliate_query_keys"]}
# A path segment that is a referral marker: /r/, /ref/, /refer/, /referral/, /user-referral/, /aff/. Not /reference/.
REF_SEGMENT = re.compile(r"^(?:[a-z0-9]+[-_])?(?:r|ref|refer|referral|referrals|aff|affiliate|affiliates)$", re.I)
UTM_PARTNER = re.compile(r"partner|affiliate|referr?al|\bref\b|\baff\b", re.I)
TRACKING_KEYS = AFFILIATE_KEYS | {"tag", "subid", "sub_id", "clickid", "click_id", "affid"}
# A redirect subdomain on someone's own domain, as in go.amitsarda.xyz/tt.
REDIRECT_HOST = re.compile(r"^(?:go|get|try|link|links|click|track|trk|join|refer|ref|r)\.", re.I)
LINK_RX = re.compile(r"\[([^\]\n]{1,80})\]\((https?://[^)\s]+)\)|(?<!\w)(https?://[^\s)\]>]+)", re.I)


# ------------------------------------------------------------------ data access

class RedditSource:
    def __init__(self, cache_dir=None, offline_dir=None, delay=2.0, user_agent=DEFAULT_UA, progress=False, deadline=None,
                 clock=time.monotonic, sleep=time.sleep):
        self.cache_dir = cache_dir or offline_dir
        self.offline = bool(offline_dir)
        self.delay = delay
        self.ua = user_agent
        self.requests = 0
        self.blocked = False  # Reddit refused a thread, so the rest of the run reads the archive
        self.errors = []
        self.progress = progress
        self.clock, self.sleep = clock, sleep  # tests pass a fake clock whose sleep moves it forward
        self.base_gap = self.gap = ARCHIVE_GAP  # the floor, whatever --delay says
        self.next_call = 0.0
        self.until = clock() + deadline if deadline else None
        self.deadline_hit = False
        self.skipped = []  # cache keys never read because the run's time limit came first
        self.budget = THROTTLE_BUDGET
        self.archive_calls = self.slow_downs = 0
        self.waited = 0.0
        if self.cache_dir:
            os.makedirs(self.cache_dir, exist_ok=True)

    def say(self, message):
        if self.progress:
            print(message, file=sys.stderr, flush=True)

    def time_left(self):
        return None if self.until is None else self.until - self.clock()

    def out_of_time(self, key=None):
        """True once the run's deadline has passed. Records the key it stops before."""
        left = self.time_left()
        if left is None or left > 0:
            return False
        if not self.deadline_hit:
            self.errors.append("time limit reached: the rest of the run was skipped")
        self.deadline_hit = True
        if key and key not in self.skipped:
            self.skipped.append(key)
        return True

    def call_timeout(self):
        left = self.time_left()
        return CALL_TIMEOUT if left is None else max(1.0, min(CALL_TIMEOUT, left))

    def _cache_path(self, key):
        safe = re.sub(r"[^\w.\-]", "_", key)[:150]
        return os.path.join(self.cache_dir, safe + ".json")

    def get(self, key: str, path: str):
        """path is relative, e.g. '/comments/abc.json?limit=500'."""
        if self.cache_dir and os.path.exists(self._cache_path(key)):
            with open(self._cache_path(key), "r", encoding="utf-8-sig") as fh:
                return json.load(fh)
        if self.offline or self.out_of_time(key):
            return None
        if self.blocked:
            return self.archived(key)
        url = "https://www.reddit.com" + path
        headers = {"User-Agent": self.ua}
        sep = "&" if "?" in url else "?"
        url += f"{sep}raw_json=1"
        rate_limited = False
        for attempt in range(4):
            if not rate_limited:  # after a 429 the wait it asked for already spaced this call
                left = self.time_left()
                self.sleep(self.delay if left is None else max(0.0, min(self.delay, left)))
            rate_limited = False
            if self.out_of_time(key):
                return None
            self.requests += 1
            try:
                limit = self.call_timeout()
                with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=limit) as r:
                    data = json.loads(read_body(r, self.clock() + limit, self.clock))
                if self.cache_dir:
                    with open(self._cache_path(key), "w", encoding="utf-8") as fh:
                        json.dump(data, fh)
                return data
            except urllib.error.HTTPError as exc:
                if exc.code == 429:
                    # Wait what Reddit asks (seconds or a date), at least 5 s more each time, at most MAX_WAIT,
                    # and never past the run's deadline.
                    wait = min(MAX_WAIT, max(reset_seconds(exc.headers) or 0, 5 * (attempt + 1)))
                    left = self.time_left()
                    if left is not None and wait >= left:
                        self.errors.append(f"rate limited past the run's time limit: {path}")
                        break
                    self.sleep(wait)
                    rate_limited = True
                    continue
                if exc.code in (403, 404):
                    self.errors.append(f"{exc.code} for {path}")
                    self.blocked = self.blocked or (exc.code == 403 and key.startswith("thread_"))
                    return (self.archived(key) if exc.code == 403 else None) or {"_status": exc.code}
                self.errors.append(f"HTTP {exc.code} for {path}")
                return None
            except Exception as exc:
                self.errors.append(f"{type(exc).__name__} for {path}: {exc}")
                return None
        self.errors.append(f"rate limited: {path}")
        self.blocked = True
        return self.archived(key)

    def archived(self, key: str):
        """The archive's copy of a thread or an author's posts, in the shape Reddit returns."""
        kind, _, name = key.partition("_")
        q = urllib.parse.quote(name)
        if kind != "about" and self.out_of_time(key):
            return None
        if kind == "about":
            data = {"data": {}}
        elif kind == "thread":
            post = self.archive_get(f"/posts/ids?ids={q}")
            tree = self.archive_get(f"/comments/tree?link_id={q}&limit=9999") if post else None
            if tree is None:
                return None
            data = [{"data": {"children": [{"data": dict(post[0], _archive=True)}]}}, {"data": {"children": tree}}]
        elif kind == "overview":
            found, partial = [], None
            for what in ("comments", "posts"):  # a failed comments lookup skips the posts one
                items = self.archive_get(f"/{what}/search?author={q}&limit=100&fields={FIELDS[what]}")
                if items is None and what == "comments":
                    return None
                if items is None:  # keep the comments, and say the posts are missing
                    partial = "posts"
                    break
                found.append(items)
            data = {"data": {"after": "unknown", "children": [{"data": d} for items in found for d in items]}}
            if partial:
                data["_missing"] = partial
        else:
            return None
        if self.cache_dir:
            with open(self._cache_path(key), "w", encoding="utf-8") as fh:
                json.dump(data, fh)
        return data

    def _pace(self):
        """Start archive calls at least `gap` seconds apart."""
        now = self.clock()
        if self.gap and now < self.next_call:
            self.sleep(self.next_call - now)
        self.next_call = self.clock() + self.gap

    def archive_get(self, path: str):
        """One archive call. When the archive asks to slow down, wait and retry, within the run's budget."""
        error = "no data"
        for attempt in range(ARCHIVE_TRIES):
            self._pace()
            if self.out_of_time():
                error = "skipped: the run's time limit was reached"
                break
            self.requests += 1
            self.archive_calls += 1
            wait = None
            try:
                limit = self.call_timeout()
                with urllib.request.urlopen(urllib.request.Request(ARCHIVE + path, headers={"User-Agent": self.ua}), timeout=limit) as r:
                    data = json.loads(read_body(r, self.clock() + limit, self.clock))
                if isinstance(data, dict) and data.get("data") is not None:
                    self.gap = max(self.base_gap, self.gap * 0.75)
                    return data["data"]
                error = (data.get("error") if isinstance(data, dict) else None) or error
                wait = 2.0 ** (attempt + 1) if SLOW_DOWN.search(error) else None
            except urllib.error.HTTPError as exc:
                msg = error_text(exc)
                error = f"HTTP {exc.code}" + (f" {msg}" if msg else f" {exc.reason}")
                if exc.code == 429:
                    wait = reset_seconds(exc.headers) or 2.0 ** (attempt + 1)
                elif exc.code in (422, 503) and SLOW_DOWN.search(msg):
                    wait = 2.0 ** (attempt + 1)
            except Exception as exc:  # a timeout or a dropped connection gets one more try
                error = f"{type(exc).__name__}: {exc}"
                wait = 2.0 if attempt == 0 else None
            if wait is None or attempt == ARCHIVE_TRIES - 1:
                break
            wait = min(wait, MAX_WAIT)
            if wait > self.budget:
                error += " (stopped retrying: the run's wait budget for archive slow-downs is spent)"
                break
            if self.time_left() is not None and wait > self.time_left():
                error += " (stopped retrying: the run's time limit is near)"
                break
            self.budget -= wait
            self.slow_downs += 1
            self.waited += wait
            self.gap = min(self.base_gap * 4, self.gap * 2)
            self.sleep(wait)
            self.next_call = 0.0  # the wait already spaced this call from the last one
        self.errors.append(f"archive: {error} for {path}")
        return None


def read_body(resp, until, clock=time.monotonic):
    """Read a response in pieces and give up once `until` passes, so a server that trickles bytes can't hang the run.
    read1 returns whatever has arrived, where read(n) waits for n bytes. Each wait on the socket is cut to the time left."""
    chunks = []
    read = getattr(resp, "read1", None) or resp.read
    sock = getattr(getattr(getattr(resp, "fp", None), "raw", None), "_sock", None)
    while True:
        left = until - clock()
        if left <= 0:
            raise TimeoutError("the response was still arriving at the call's time limit")
        if sock is not None:
            try:
                sock.settimeout(left)
            except OSError:
                pass
        try:
            piece = read(65536)
        except TypeError:  # a stand-in response without a size argument
            return resp.read()
        if not piece:
            return b"".join(chunks)
        chunks.append(piece)


def error_text(exc):
    """The archive's error message from an HTTP error body, e.g. 'Timeout. Maybe slow down a bit'."""
    try:
        raw = exc.read() or b""
    except Exception:
        return ""
    try:
        return str(json.loads(raw).get("error") or "")[:160]
    except Exception:
        return raw.decode("utf-8", "replace").strip()[:160]


def reset_seconds(headers):
    """Seconds to wait after a 429, from X-RateLimit-Reset, X-RateLimit-Reset-At or Retry-After."""
    try:
        if headers.get("X-RateLimit-Reset"):
            return max(1.0, float(headers["X-RateLimit-Reset"]))
        if headers.get("X-RateLimit-Reset-At"):
            at = float(headers["X-RateLimit-Reset-At"])
            return max(1.0, (at / 1000 if at > 1e11 else at) - time.time())
        if headers.get("Retry-After"):
            value = headers["Retry-After"]
            try:
                return max(1.0, float(value))
            except ValueError:  # an HTTP date, as in "Wed, 21 Oct 2026 07:28:00 GMT"
                return max(1.0, email.utils.parsedate_to_datetime(value).timestamp() - time.time())
    except (AttributeError, TypeError, ValueError, IndexError, OverflowError):
        pass
    return None


# ------------------------------------------------------------------ helpers

def load_brands(path, single):
    if path:
        with open(path, "r", encoding="utf-8-sig") as fh:
            cfg = json.load(fh)
        brands = cfg["brands"]
        target = single or cfg.get("target") or brands[0]["name"]
    elif single:
        brands = [{"name": single, "aliases": [single], "domains": []}]
        target = single
    else:
        fail("Provide --brands brands.json or --brand NAME")
    compiled = {}
    for b in brands:
        flags = 0 if b.get("case_sensitive") else re.I
        alts = "|".join(re.escape(a) for a in sorted(set(b.get("aliases", []) + [b["name"]]), key=len, reverse=True))
        compiled[b["name"]] = {"rx": re.compile(rf"(?<![\w-])(?:{alts})(?![\w-])", flags),
                               "domains": [d.lower() for d in b.get("domains", [])]}
    if target not in compiled:
        fail(f"Target brand '{target}' is not in the brand list")
    return target, compiled


def post_id_from(thread: str) -> str:
    m = re.search(r"/comments/([a-z0-9]+)", thread)
    if m:
        return m.group(1)
    if re.fullmatch(r"[a-z0-9]{5,10}", thread):
        return thread
    fail(f"Cannot find a post id in {thread}")


def endorses(text, rx, others=()):
    """True when one sentence names the brand and says the writer chose or likes it, and the brand isn't the thing
    left or turned down. 'We've been using Optivise' in one sentence and 'Pipedrive is overkill' in another is no
    Pipedrive endorsement. A complaint counts against the brand only when no clause break, turning word or other brand
    (`others`, compiled patterns) sits between them: 'We switched to Pipedrive because Salesforce was too expensive'
    endorses Pipedrive."""
    for s in SENTENCE.split(text or ""):
        if not (FIRST_PERSON_POS.search(s) or CHOICE_RX.search(s)):
            continue
        for m in rx.finditer(s):
            after = s[m.end():m.end() + 80]
            cuts = [x.start() for x in [CLAUSE_END.search(after)] + [o.search(after) for o in others] if x]
            after = after[:min(cuts)] if cuts else after
            if not NOT_FOR.search(s[max(0, m.start() - NOT_FOR_WINDOW):m.start()]) and not NEG_AFTER.search(after):
                return True
    return False


def others_of(brands, b):
    """Every tracked brand's pattern but b's."""
    return [v["rx"] for k, v in brands.items() if k != b]


def disclosed_ties(text, brands):
    """Tracked brands the writer says they work for, founded or build, as in 'Disclosure: I work for BoldSign'.
    After "I work for", "I'm the founder of" and the like, the brand must open the name, so 'I work at a law firm that
    uses Pipedrive' ties nothing. A sentence with a disclosure marker and an insider word ('Disclosure: I work with X',
    '(Full disclosure: I work for them.)') ties the brands it names, or else those in the sentence before it.
    A sentence that denies a tie ('I'm not affiliated with X', 'I don't work for X') ties nothing."""
    tied = []

    def tie(found):
        tied.extend(b for b in found if b not in tied)

    sentences = SENTENCE.split(text or "")
    for i, s in enumerate(sentences):
        named = []
        for m in TIE_RX.finditer(s):  # "I work for X" can't match "I don't work for X"
            who = re.sub(r"^[\[*_\s]+|^(?:the|a|an)\s+", "", next(g for g in m.groups() if g).strip(), flags=re.I)
            named += [b for b, v in brands.items() if v["rx"].match(who)]
        # A marker with a denial ("Disclaimer: I'm not affiliated with X") is no tie, and stays in the scoring.
        if not named and DISCLOSE_MARK.search(s) and INSIDER_WORD.search(s) and not DENIED_TIE.search(s):
            named = [b for b, v in brands.items() if v["rx"].search(s)]
            if not named and i:
                named = [b for b, v in brands.items() if v["rx"].search(sentences[i - 1])]
        tie(named)
    return tied


def incentive_links(text, brands):
    """Links that pay the writer: an affiliate network host, a referral or affiliate parameter, partner utm tracking,
    a referral path segment (/r/, /ref/, /refer/, /referral/, /aff/), or a link labelled with a tracked brand that goes
    to another domain through a redirect subdomain (go., try., link.) or with tracking parameters."""
    out = []
    for m in LINK_RX.finditer(text or ""):
        label, url = (m.group(1), m.group(2)) if m.group(2) else (None, m.group(3))
        url = url.rstrip(".,;:!?'\"")
        try:
            p = urllib.parse.urlparse(url)
            host = (p.hostname or "").lower()
        except ValueError:  # a broken link such as http://[fe80::1 is skipped, not fatal
            continue
        if not host or host.endswith(("reddit.com", "redd.it", "redditmedia.com")):
            continue
        q = urllib.parse.parse_qs(p.query)
        lower = {k.lower(): v for k, v in q.items()}
        keys = set(lower) & AFFILIATE_KEYS
        segments = [seg for seg in p.path.split("/") if seg]
        why = None
        # Who the link pays: the brand whose domain it goes to, else the brand it's labelled with, else its site.
        pays = next((b for b, v in brands.items() if any(host == d or host.endswith("." + d) for d in v["domains"])), None)
        if not pays and label:
            pays = next((b for b, v in brands.items() if v["rx"].search(label)), None)
        pays = pays or re.sub(r"^(?:www|app|go|try|get)\.", "", host)
        if any(host == d or host.endswith("." + d) for d in AFFILIATE_HOSTS):
            why = f"affiliate network ({host})"
        elif "amazon." in host and "tag" in lower:
            why = "Amazon associates tag"
        elif keys:
            why = f"referral parameter ({', '.join(sorted(keys))})"
        elif any(k.startswith("utm_") and UTM_PARTNER.search(" ".join(v)) for k, v in lower.items()):
            why = "partner or referral tracking (utm)"
        elif any(REF_SEGMENT.match(seg) for seg in segments):
            why = "referral path (/" + next(seg for seg in segments if REF_SEGMENT.match(seg)) + "/)"
        elif label:
            tracked = (set(lower) & TRACKING_KEYS) or any(k.startswith("utm_") for k in lower)
            for b, v in brands.items():
                if (v["domains"] and v["rx"].search(label) and not any(host == d or host.endswith("." + d) for d in v["domains"])
                        and (tracked or REDIRECT_HOST.match(host))):
                    why = f"link labelled {b} goes to {host}, not {v['domains'][0]}"
                    break
        if why:
            out.append({"url": url[:200], "why": why, "pays": pays})
    return out


def account_band(a):
    """An account we couldn't read is unknown, never low."""
    return "unknown" if a.get("checked") is False else band(a.get("score", 0))


def walk_comments(children, out, depth=0):
    more = 0
    for c in children or []:
        if c.get("kind") == "more":
            more += len(c.get("data", {}).get("children", []))
            continue
        if c.get("kind") != "t1":
            continue
        d = c["data"]
        out.append({"id": d.get("id"), "author": d.get("author"), "body": d.get("body") or "",
                    "created_utc": d.get("created_utc"), "score": d.get("score"), "depth": depth,
                    "parent_id": d.get("parent_id"), "permalink": d.get("permalink"),
                    "distinguished": d.get("distinguished"), "author_flair_text": d.get("author_flair_text")})
        rep = d.get("replies")
        if isinstance(rep, dict):
            more += walk_comments(rep.get("data", {}).get("children"), out, depth + 1)
    return more


def account_features(name, about, overview, target, brands, as_of, missing="network or rate limit"):
    f = {"author": name, "signals": [], "score": 0}
    if about is None:
        f["checked"] = False
        f["signals"].append(f"profile unavailable ({missing}), so this account is unchecked")
        return f
    if about.get("_status") == 404:
        f.update({"status": "deleted_or_shadowbanned", "checked": True})
        f["signals"].append("account not found (deleted or shadowbanned)")
        f["score"] = 25
        return f
    d = about.get("data", {}) if isinstance(about, dict) else {}
    if d.get("is_suspended"):
        f.update({"status": "suspended", "score": 40, "checked": True})
        f["signals"].append("account suspended by Reddit")
        return f
    created = d.get("created_utc")
    known = "link_karma" in d or "comment_karma" in d
    karma = (d.get("link_karma") or 0) + (d.get("comment_karma") or 0) if known else None
    age_days = (as_of - created) / 86400 if created else None
    f.update({"status": "active" if known else "unknown", "age_days": round(age_days, 1) if age_days is not None else None,
              "karma": karma, "verified_email": d.get("has_verified_email")})

    items = []
    after = None
    if overview and isinstance(overview, dict) and overview.get("data"):
        after = overview["data"].get("after")
        for c in overview["data"].get("children", []):
            dd = c.get("data", {})
            text = (dd.get("body") or "") + " " + (dd.get("title") or "") + " " + (dd.get("selftext") or "")
            items.append({"text": text, "subreddit": dd.get("subreddit"), "created_utc": dd.get("created_utc")})
    f["items_sampled"] = len(items)
    failed = overview is None or (isinstance(overview, dict) and bool(overview.get("_status")))
    history_complete = after is None and not failed
    f["history_complete"] = history_complete
    # Nothing known: no age or karma and no history. Its score of 0 is not a pass.
    f["checked"] = karma is not None or bool(items)

    score, sig = 0, f["signals"]
    if age_days is not None:
        if age_days < 30:
            score += 20; sig.append(f"account {age_days:.0f} days old")
        elif age_days < 180:
            score += 10; sig.append(f"account {age_days:.0f} days old")
    if isinstance(overview, dict) and overview.get("_missing"):
        sig.append(f"the archive returned comments but not {overview['_missing']}, so the history is partial")
    if karma is None:
        sig.append("account age and karma unknown")
        if not f["checked"]:
            sig.append(f"history couldn't be read ({missing}), so this account is unchecked" if failed
                       else "no posts or comments found, so this account is unchecked")
    elif karma < 10:
        score += 15; sig.append(f"very low karma ({karma})")
    elif karma < 50:
        score += 10; sig.append(f"low karma ({karma})")

    if items:
        times = [i["created_utc"] for i in items if i["created_utc"]]
        first = min(times) if times else None
        if history_complete and first and created and (first - created) / 86400 >= 180:
            gap = (first - created) / 86400
            score += 15; sig.append(f"dormant {gap:.0f} days after creation, then became active (aged-account pattern)")
        rx = brands[target]["rx"]
        # A post that says the writer works for or builds the target is disclosed insider talk (C8), not astroturf.
        disclosed = [i for i in items if target in disclosed_ties(i["text"], brands)]
        if disclosed:
            f["insider_of"] = target
            sig.append(f"says they work for or build {target} in {len(disclosed)} item(s): a disclosed insider (C8), "
                       "so only their undisclosed posts count below")
        quiet = [i for i in items if not any(i is x for x in disclosed)]
        t_hits = [i for i in quiet if rx.search(i["text"])]
        rate = len(t_hits) / len(items)
        f["target_mentions"] = len(t_hits)
        f["target_mention_rate"] = round(rate, 3)
        if len(t_hits) >= 5:
            score += 25; sig.append(f"mentions {target} in {len(t_hits)} of {len(items)} recent items")
        elif len(t_hits) >= 2 and rate >= 0.2:
            score += 20; sig.append(f"mentions {target} in {len(t_hits)} of {len(items)} recent items")
        doms = brands[target]["domains"]
        if doms and any(d in i["text"].lower() for i in quiet for d in doms):
            score += 10; sig.append(f"links to {target} domain")
        # Endorsements count tracked brands only, so words like HKEY or Docker never make a serial endorser.
        endorsed, subs = set(), set()
        for i in items:
            for b, v in brands.items():
                if v["rx"].search(i["text"]) and endorses(i["text"], v["rx"], others_of(brands, b)):
                    endorsed.add(b)
                    subs.add(i["subreddit"])
        f["endorsed_names"] = sorted(endorsed)
        if len(endorsed) >= 3 and len(subs) >= 2:
            score += 15; sig.append(f"endorses {len(endorsed)} of the tracked products across {len(subs)} subreddits (serial-endorser pattern)")
        # Breadth: recommending many different named products across many subreddits, as a seeding account does.
        # Names here are any capitalised word after an endorsement verb (Lisbon counts as much as Pipedrive), so it
        # takes a high count and a history spread thin over many subreddits, which a heavy commenter's isn't.
        named, named_subs = {}, set()
        for i in items:
            for m in ENDORSE_NAME.finditer(i["text"]):
                words = m.group(1).split()
                if words[0] in NAME_STOP:
                    continue
                nm = " ".join(words[:1] if len(words) > 1 and words[1] in NAME_STOP else words)
                named.setdefault(nm.casefold(), nm)
                named_subs.add(i["subreddit"])
        f["products_named"] = len(named)
        spread = len({i["subreddit"] for i in items})
        if (len(named) >= BREADTH_NAMES and len(named_subs) >= BREADTH_SUBS
                and spread >= BREADTH_SPREAD_SUBS and spread >= BREADTH_SPREAD_SHARE * len(items)):
            f["promotes_widely"] = True
            f["promotion_sample"] = sorted(named.values())[:10]
            score += 20; sig.append(f"recommends {len(named)} different named products across {len(named_subs)} subreddits, "
                                    f"in a history spread over {spread} subreddits (promotion breadth)")
        f["subreddits"] = len({i["subreddit"] for i in items})
    elif karma is not None and karma > 100:
        score += 5; sig.append("history hidden or wiped despite karma")
    f["score"] = min(100, score)
    return f


def band(score):
    return "high" if score >= 60 else ("elevated" if score >= 35 else "low")


# ------------------------------------------------------------------ analysis

def self_answer_chains(comments, op, asks, brands):
    """The asker names a product in their own thread, another account backs it within FAST_REPLY minutes, and the
    asker answers back as fast. Scored for the brand both name and the reply endorses, whatever --brand is.
    Bounded: one chain per brand per thread, 25 points, 35 with the asker's fast reply back."""
    if not asks or op in SKIP_AUTHORS:
        return {}
    kids = defaultdict(list)
    for c in comments:
        if (c.get("parent_id") or "").startswith("t1_"):
            kids[c["parent_id"][3:]].append(c)
    found = {}
    for c1 in comments:
        if c1["author"] != op:
            continue
        for c2 in kids[c1["id"]]:
            gap = c2.get("minutes_after_parent")
            if c2["author"] in SKIP_AUTHORS or c2["author"] == op or gap is None or gap > FAST_REPLY:
                continue
            back = any(c3["author"] == op and c3.get("minutes_after_parent") is not None
                       and c3["minutes_after_parent"] <= FAST_REPLY for c3 in kids[c2["id"]])
            points = 25 + 10 * back
            # The asker must name the brand in their own comment, in any case ("i keep coming back to fathom"), and the
            # reply must back it. "Pipedrive was awful for us" is no chain, and an insider backing their own product
            # is disclosed promotion, not a chain.
            backed = [b for b in c2["mentions"]
                      if re.search(brands[b]["rx"].pattern, c1["body"], re.I)
                      and endorses(c2["body"], brands[b]["rx"], others_of(brands, b)) and b not in c2.get("ties", [])]
            for b in backed:
                if points > found.get(b, {}).get("points", 0):
                    found[b] = {"points": points, "accounts": [op, c2["author"]], "permalink": c2.get("permalink"),
                                "flag": f"the asker named {b} in their own thread, another account backed it {max(gap, 0.1):.1f} "
                                        f"minute(s) later" + (" and the asker answered back as fast" if back else "")
                                        + " (self-answer chain)"}
    return found


def analyze_thread(src, pid, target, brands, as_of, max_accounts, accounts_cache):
    raw = src.get(f"thread_{pid}", f"/comments/{pid}.json?limit=500&sort=old")
    if not raw or (isinstance(raw, dict) and raw.get("_status")):
        late = f"thread_{pid}" in src.skipped
        return {"post_id": pid, "error": "skipped: the run's time limit was reached" if late else "thread unavailable"}
    post = raw[0]["data"]["children"][0]["data"]
    comments = []
    more = walk_comments(raw[1]["data"]["children"], comments)
    t0 = post.get("created_utc") or 0
    rx = brands[target]["rx"]
    by_id = {c["id"]: c for c in comments}

    for c in comments:
        c["mentions"] = [b for b, v in brands.items() if v["rx"].search(c["body"])]
        c["ties"] = disclosed_ties(c["body"], brands)
        # A writer who says they work for the target is a disclosed insider (C8), not evidence of astroturfing.
        c["endorses_target"] = endorses(c["body"], rx, others_of(brands, target)) and target not in c["ties"]
        c["denies_tie"] = bool(DENIED_TIE.search(c["body"])) and target in c["mentions"]
        c["incentive_links"] = incentive_links(c["body"], brands)
        c["minutes_after_post"] = round((c["created_utc"] - t0) / 60, 1) if c.get("created_utc") else None
        # Reply speed is measured from the parent comment when there is one, not from the post.
        pid_ = c.get("parent_id") or ""
        parent = by_id.get(pid_[3:]) if pid_.startswith("t1_") else None
        c["minutes_after_parent"] = (round((c["created_utc"] - parent["created_utc"]) / 60, 1)
                                     if parent and c.get("created_utc") and parent.get("created_utc") else None)

    authors = []
    for c in sorted(comments, key=lambda c: (target not in c["mentions"], c.get("created_utc") or 0)):
        if c["author"] not in SKIP_AUTHORS and c["author"] not in authors:
            authors.append(c["author"])
    op = post.get("author")
    if op not in SKIP_AUTHORS and op not in authors:
        authors.insert(0, op)
    profiled = authors[:max_accounts]
    todo = [a for a in profiled if a not in accounts_cache]
    src.say(f"reddit {pid}: {len(comments)} comments" + (" from the archive" if post.get("_archive") else "")
            + f", reading {len(todo)} account(s)")
    for i, name in enumerate(todo, 1):
        started, calls = time.monotonic(), src.requests
        if src.out_of_time(f"overview_{name}"):
            about = overview = None
            missing = "skipped at the run's time limit"
        else:
            missing = "not in cache" if src.offline else "network or rate limit"
            about = src.get(f"about_{name}", f"/user/{name}/about.json")
            overview = src.get(f"overview_{name}", f"/user/{name}/overview.json?limit=100")
        a = accounts_cache[name] = account_features(name, about, overview, target, brands, as_of, missing)
        state = f"{a.get('items_sampled', 0)} items, risk {a['score']}" if a.get("checked") else f"unchecked ({missing})"
        src.say(f"reddit {pid} [{i}/{len(todo)}] {name}: {state}, {src.requests - calls} request(s), "
                f"{time.monotonic() - started:.1f}s")

    def acct(name):
        return accounts_cache.get(name, {"score": 0, "checked": False, "signals": ["not fetched (max-accounts limit)"]})

    target_comments = [c for c in comments if target in c["mentions"]]
    # Disclosed insider comments about the target are listed apart and left out of the astroturf scoring.
    counted = [c for c in target_comments if target not in c["ties"]]
    endorsers = sorted({c["author"] for c in comments if c["endorses_target"] and c["author"] not in SKIP_AUTHORS})
    flags = []

    # Creation-date clustering among endorsers.
    created = sorted((as_of - acct(a)["age_days"] * 86400) for a in endorsers if acct(a).get("age_days") is not None)
    best_window = 0
    for i in range(len(created)):
        j = i
        while j + 1 < len(created) and created[j + 1] - created[i] <= 30 * 86400:
            j += 1
        best_window = max(best_window, j - i + 1)
    if best_window >= 3:
        flags.append(f"{best_window} endorsing accounts were created within the same 30-day window")

    # Near-duplicate phrasing across different authors, the post included when it names the target.
    texts = [(c["author"], c["body"], "comment") for c in target_comments]
    selftext = post.get("selftext") or ""
    if op not in SKIP_AUTHORS and rx.search(selftext):
        texts.insert(0, (op, selftext, "post"))
    similar_pairs, copies = [], []
    sh = [(a, body, kind, shingles(body, 3)) for a, body, kind in texts if len(body.split()) >= 12]
    for (a1, b1, k1, s1), (a2, b2, k2, s2) in combinations(sh, 2):
        if a1 != a2:
            sim = jaccard(s1, s2)
            if sim >= 0.2:
                similar_pairs.append({"a": a1, "b": a2, "similarity": round(sim, 2)} | ({"of": "post"} if k1 == "post" else {}))
                if sim >= 0.8 and min(len(b1), len(b2)) >= 200:
                    copies.append(f"another account repeated {'the post' if k1 == 'post' else 'a comment'} nearly word for word "
                                  f"({min(len(b1), len(b2)):,} characters)")
    if similar_pairs:
        flags.append(f"{len(similar_pairs)} pair(s) of comments from different accounts share unusually similar phrasing")
    flags.extend(dict.fromkeys(copies))

    # Planted question: the early answers must endorse the target, come from elevated-risk accounts, and be early.
    op_feat = acct(op) if op not in SKIP_AUTHORS else {"score": 0}
    early = sorted([c for c in comments if c.get("minutes_after_post") is not None
                    and c["minutes_after_post"] <= EARLY_MINUTES], key=lambda c: c["created_utc"])[:10]
    early_backers = [c for c in early if c["endorses_target"] and c["author"] != op and acct(c["author"])["score"] >= 35]
    asks = bool(QUESTION_RX.search((post.get("title") or "") + " " + (post.get("selftext") or "")[:500]))
    if asks and (op_feat.get("score", 0) >= 35 or (op_feat.get("age_days") or 9999) < 90) and early_backers:
        flags.append("question posted by a new or elevated-risk account and endorsed early (within "
                     f"{EARLY_MINUTES // 60} hours) for the target brand by elevated-risk accounts (planted-question pattern)")
    # A question from an account that recommends many unrelated products across many subreddits (seeding pattern).
    seeded = asks and bool(op_feat.get("promotes_widely"))
    if seeded:
        flags.append(f"question asked by an account that recommends {op_feat.get('products_named')} different named products "
                     "across many subreddits (seeding pattern)")

    fast = [c for c in counted if c["minutes_after_post"] is not None and c["minutes_after_post"] <= 30
            and acct(c["author"])["score"] >= 35]
    if fast:
        flags.append(f"{len(fast)} target mention(s) within 30 minutes of posting from elevated-risk accounts")

    chains = self_answer_chains(comments, op, asks, brands)
    if target in chains:
        flags.append(chains[target]["flag"])

    removed = sum(1 for c in comments if c["body"] in ("[removed]", "[deleted]"))
    elevated_share = (sum(1 for c in counted if acct(c["author"])["score"] >= 35) / len(counted)) if counted else 0.0
    if elevated_share >= 0.5 and len(counted) >= 2:
        flags.append(f"{elevated_share:.0%} of comments mentioning {target} come from elevated-risk accounts")
    if post.get("selftext") and rx.search(post.get("selftext") or "") and op_feat.get("score", 0) >= 35 \
            and target not in disclosed_ties(selftext, brands):
        flags.append("original post itself promotes the target brand from an elevated-risk account")

    load = set(endorsers) | {c["author"] for c in counted}
    load = sorted(a for a in load if a not in SKIP_AUTHORS)
    top = sorted((acct(a)["score"] for a in load), reverse=True)[:3]
    risk = (sum(top) / len(top)) if top else 0
    risk += 15 * any("30-day window" in f for f in flags)
    risk += 15 * bool(similar_pairs)
    risk += 20 * bool(copies)
    risk += 15 * any("planted-question" in f for f in flags)
    risk += 35 * seeded
    risk += 10 * (elevated_share >= 0.5 and len(counted) >= 2)
    risk += chains.get(target, {}).get("points", 0)
    risk = min(100, round(risk))

    # The accounts behind the target mentions. When most couldn't be read, a low score isn't a pass.
    unchecked_behind = [a for a in load if not acct(a).get("checked", False)]
    risk_band = band(risk)
    if load and unchecked_behind:
        note = (f"{len(unchecked_behind)} of {len(load)} account(s) behind the {target} mentions couldn't be checked")
        if risk_band == "low" and 2 * len(unchecked_behind) >= len(load):
            risk_band = "unknown"
            flags.append(note + ", so the low score isn't a clean pass")

    incentives = []
    for c in [{"author": op, "body": selftext, "mentions": [b for b, v in brands.items() if v["rx"].search(selftext)],
               "permalink": post.get("permalink"), "incentive_links": incentive_links(selftext, brands), "in": "post"}] + comments:
        for link in c["incentive_links"]:
            incentives.append({"author": c["author"], "pays": link["pays"], "url": link["url"], "why": link["why"],
                               "in": c.get("in", "comment"), "permalink": "https://www.reddit.com" + (c.get("permalink") or "")})
    if incentives:
        named = sorted({i["pays"] for i in incentives})
        flags.append(f"{len(incentives)} referral or affiliate link(s) in the thread ({', '.join(named)}): "
                     "an incentive, so those recommendations aren't independent")

    # Praise with "I'm not affiliated" stays in the scoring. It's noted, with no points of its own.
    deniers = [c for c in counted if c["denies_tie"] and c["endorses_target"]]
    if deniers:
        flags.append(f"{len(deniers)} comment(s) praise {target} while saying the writer has no tie to it "
                     "(a common astroturf line, weak on its own)")

    insiders = []
    for c in comments:
        if c["ties"]:
            said = next((x for x in SENTENCE.split(c["body"]) if TIE_RX.search(x)), c["body"])
            insiders.append({"author": c["author"], "brands": c["ties"], "excerpt": said.strip()[:160],
                             "permalink": "https://www.reddit.com" + (c.get("permalink") or "")})

    return {
        "post_id": pid, "archive": bool(post.get("_archive")), "subreddit": post.get("subreddit"), "title": post.get("title"),
        "permalink": "https://www.reddit.com" + (post.get("permalink") or ""),
        "op": op, "op_risk": op_feat.get("score"), "comments_analyzed": len(comments),
        "comments_not_loaded": more, "removed_or_deleted": removed,
        "target_mentions": len(target_comments), "target_endorsements": len(endorsers),
        "brand_mention_counts": {b: sum(1 for c in comments if b in c["mentions"]) for b in brands},
        "thread_risk": risk, "thread_risk_band": risk_band, "flags": flags,
        "accounts_profiled": len(profiled),
        "unchecked_in_thread": [a for a in profiled if not acct(a).get("checked", False)],
        "accounts_behind_target": len(load), "unchecked_behind_target": unchecked_behind,
        "risky_behind_target": {a: account_band(acct(a)) for a in load if acct(a)["score"] >= 35},
        "other_brands": [{"brand": b, "risk": v["points"], "band": band(v["points"]), "flags": [v["flag"]],
                          "accounts": v["accounts"], "permalink": "https://www.reddit.com" + (v.get("permalink") or "")}
                         for b, v in sorted(chains.items()) if b != target],
        "insider_comments": insiders[:20],
        "incentive_links": incentives[:20],
        "similar_phrasing_pairs": similar_pairs[:10],
        "target_comments": [{"author": c["author"], "author_risk": acct(c["author"])["score"],
                             "author_band": account_band(acct(c["author"])),
                             "minutes_after_post": c["minutes_after_post"], "minutes_after_parent": c["minutes_after_parent"],
                             "endorses": c["endorses_target"], "discloses": c["ties"], "denies_tie": c["denies_tie"],
                             "incentive_links": c["incentive_links"],
                             "score": c["score"], "excerpt": c["body"][:280],
                             "permalink": "https://www.reddit.com" + (c.get("permalink") or "")}
                            for c in target_comments][:40],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--thread", action="append", default=[], help="Thread URL or post id (repeatable)")
    ap.add_argument("--search", help="Search Reddit for threads mentioning this query")
    ap.add_argument("--subreddit", help="Restrict --search to one subreddit")
    ap.add_argument("--time", default="year", choices=["day", "week", "month", "year", "all"])
    ap.add_argument("--max-threads", type=int, default=5)
    ap.add_argument("--brands", help="brands.json (see assets/brands.template.json)")
    ap.add_argument("--brand", help="Single target brand name if no brands.json")
    ap.add_argument("--max-accounts", type=int, default=30, help="Accounts to profile per thread")
    ap.add_argument("--cache-dir", help="Save raw API responses here (evidence)")
    ap.add_argument("--offline-dir", help="Read only from a cache directory; no network")
    ap.add_argument("--delay", type=float, default=2.0, help="Seconds between Reddit requests. Archive calls are always at least 1 s apart")
    ap.add_argument("--deadline", type=float, default=DEFAULT_DEADLINE,
                    help="Seconds the run may spend on the network. What's left is skipped and listed (default %(default)s)")
    ap.add_argument("--as-of", help="Analysis date YYYY-MM-DD (default now; set for reproducible re-runs)")
    ap.add_argument("--out", help="Write the JSON result here instead of stdout")
    args = ap.parse_args()

    target, brands = load_brands(args.brands, args.brand)
    as_of = (datetime.strptime(args.as_of, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
             if args.as_of else time.time())
    src = RedditSource(cache_dir=args.cache_dir, offline_dir=args.offline_dir, delay=args.delay,
                       progress=not args.offline_dir, deadline=None if args.offline_dir else args.deadline)
    started = time.monotonic()

    pids = [post_id_from(t) for t in args.thread]
    if args.search:
        q = urllib.parse.quote(args.search)
        path = (f"/r/{args.subreddit}/search.json?q={q}&restrict_sr=1&sort=relevance&t={args.time}&limit=25"
                if args.subreddit else f"/search.json?q={q}&sort=relevance&t={args.time}&limit=25&type=link")
        key = "search_" + hashlib.sha1(path.encode()).hexdigest()[:12]
        res = src.get(key, path)
        if res and isinstance(res, dict) and res.get("data"):
            pids += [c["data"]["id"] for c in res["data"]["children"]][: args.max_threads]
    if not pids:
        fail("No threads to analyze", errors=src.errors)

    accounts = {}
    threads = [analyze_thread(src, pid, target, brands, as_of, args.max_accounts, accounts) for pid in dict.fromkeys(pids)]
    ranked_accounts = sorted(accounts.values(), key=lambda a: a.get("score", 0), reverse=True)
    for a in ranked_accounts:
        a["band"] = account_band(a)
    seconds = round(time.monotonic() - started, 1)
    skipped_accounts = sorted({k.partition("_")[2] for k in src.skipped if k.startswith(("about_", "overview_"))})
    skipped_threads = sorted({k.partition("_")[2] for k in src.skipped if k.startswith("thread_")})
    src.say(f"reddit: done in {seconds}s, {src.requests} request(s), {src.archive_calls} to the archive, "
            f"{src.slow_downs} slow-down wait(s) totalling {src.waited:.0f}s"
            + (f". Time limit reached: skipped {len(skipped_threads)} thread(s) and {len(skipped_accounts)} account(s)"
               if src.deadline_hit else ""))
    emit({
        "tool": "reddit_forensics", "analyzed_at": now_iso(), "target": target,
        "as_of": args.as_of or "now", "requests_made": src.requests, "seconds": seconds,
        "archive": {"requests": src.archive_calls, "slow_downs": src.slow_downs, "waited_seconds": round(src.waited, 1)},
        "time_limit": {"seconds": None if args.offline_dir else args.deadline, "reached": src.deadline_hit,
                       "skipped_threads": skipped_threads, "skipped_accounts": skipped_accounts},
        "caveat": "Risk scores are triage signals, not proof. Genuine users can trip them. Verify manually, "
                  "report through Reddit and subreddit moderators, and do not publish or harass individual accounts.",
        "threads": sorted(threads, key=lambda t: t.get("thread_risk", 0), reverse=True),
        "accounts": ranked_accounts,
        "errors": src.errors[:30],
    }, args.out)


if __name__ == "__main__":
    main()
