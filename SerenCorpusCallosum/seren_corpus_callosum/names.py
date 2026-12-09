"""
seren_corpus_callosum.names
═══════════════════════════════════════════════════════════════════════

Names: what two stores have in common when their numbers have nothing.

A whole day (25 Nov 2026) went into finding a ruler both stores could be held
to: their scores cannot be compared, their distances are in different units,
and any number either reports moves when its embedder changes. The answer was
that Memory's topics are the parallel to Loci's keys. A memory carries topic tags; a
fact lives at a project and a key. Both are NAMES a person chose, they survive
every model swap, and they can be read.

Checked the same night on a real memory, eight questions, each of Loci's top
eight facts against the names on the top five memories: a question no fact
answered had 0 of 8 facts sharing a name, which no distance had been able to
say; a question about one project had 8 of 8; the two facts about the thing
asked shared its name and the six beside them shared nothing.

What a shared name means, and does not:
  shared     the stores AGREE what the question is about; the row is on the subject
  not shared the stores DISAGREE, and that is all. It does not say which is
             right: asked what licence the repos are under, the answer was
             Loci's first and nearest fact and shared nothing, because it was
             Memory that had nothing on the subject.

    name_tokens   the words in a tag or a key ("own-mcp-door" -> own, mcp, door)
    row_names     a row's names: its topic tags, and a fact's project and key
    same_name     equal, or one word spelled two ways (licence / license,
                  satellite / satallite); never two different things that only
                  belong together (server / service)
    NameTally     which names are on nearly everything in THIS install and so say
                  nothing. Learned, never listed: no name is built in.

It only works where topics name things. A topic that is a kind of event
("war_declared") names nobody and joins nothing.
"""
from __future__ import annotations

import re
from collections import Counter, deque
from typing import Iterable

_WORD = re.compile(r"[a-z0-9]+")
MIN_LEN = 3            # shorter than this is not a name ("a", "of", "to")
WINDOW = 4000          # rows the tally remembers
WARM = 200             # rows seen before any name can be called common
COMMON_SHARE = 0.15    # a name on more than this share of the rows says nothing


# Words that hold a key together and name nothing ("the-punch-list-lives-in-the-
# kitchen"). English, few, and only the kind no one tags a memory with; the
# words an INSTALL overuses are learned by the tally, never listed here.
_GLUE = frozenset({"the", "and", "for", "but", "not", "with", "from", "that", "this", "are", "was", "its"})


def name_tokens(text) -> set[str]:
    """The words of a tag, a key or a project, lowercased, without the glue."""
    return {w for w in _WORD.findall(str(text or "").lower()) if len(w) >= MIN_LEN and w not in _GLUE}


# What a question is padded with and nobody looks anything up by. English and
# few, like the glue above. A question in another language keeps every word,
# which only makes the share below a little harder to reach.
_FILLER = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "did", "do", "does", "for", "from", "had", "has", "have",
    "how", "i", "in", "is", "it", "its", "me", "my", "of", "on", "or", "our", "should", "that", "the", "their", "there",
    "this", "to", "was", "we", "were", "what", "when", "where", "which", "who", "why", "will", "with", "would", "you",
    "your"})


def question_words(text) -> set[str]:
    """The words of a question a row can be held to: lowercased, three letters
    or more, without the filler. A question that is all filler keeps every word."""
    raw = _WORD.findall(str(text or "").lower())
    return {w for w in raw if len(w) >= MIN_LEN and w not in _FILLER and w not in _GLUE} or set(raw)


def said(name, words: Iterable[str]) -> bool:
    """Whether a question says a name: one of the name's words is one of the
    question's, exactly or as its plural. Never a spelling slip, which is what
    same_name forgives: 'stores' is one slip from 'stories', and a question
    about backups is not a question about a tale."""
    words = set(words)
    for t in name_tokens(name):
        if t in words or (len(t) >= 4 and (t + "s" in words or (t.endswith("s") and t[:-1] in words))):
            return True
    return False


def words_held(text, words: Iterable[str]) -> float:
    """The share of a question's words that a row's text holds, 0 to 1. A
    question with no words holds nothing against anybody: 1."""
    words = set(words)
    if not words:
        return 1.0
    return len(words & set(_WORD.findall(str(text or "").lower()))) / len(words)


def row_names(hit) -> set[str]:
    """The names a row answers to: its topic tags and, for a fact, its project
    and key. A project of '*' (true everywhere) is no name."""
    md = getattr(hit, "metadata", None) or {}
    out = name_tokens(md.get("topic"))
    if md.get("key") is not None:
        out |= name_tokens(md.get("key"))
        if md.get("project") not in (None, "", "*"):
            out |= name_tokens(md.get("project"))
    return out


def _edits(a: str, b: str, limit: int) -> int:
    """Edit distance (a swap of neighbours counts once), cut off past `limit`."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2: list[int] = []
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


def same_name(a: str, b: str) -> bool:
    """Equal, a plural, or one word spelled two ways: one slip in a word of six
    letters or more, two in one of nine or more, the first letter the same.
    Short words must match exactly: one slip turns 'store' into 'stone'."""
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    if len(short) >= 4 and long_ == short + "s":
        return True
    if len(short) < 6 or a[0] != b[0]:
        return False
    allowed = 2 if len(short) >= 9 else 1
    return _edits(a, b, allowed) <= allowed


def shared_names(mine: Iterable[str], theirs: Iterable[str]) -> list[str]:
    """Those of `mine` that some name in `theirs` is the same as, sorted."""
    theirs = list(theirs)
    return sorted(n for n in set(mine) if any(same_name(n, t) for t in theirs))


def clamp_share(v) -> float:
    """A share of the rows, held to (0, 1]. Anything unreadable, or zero or less
    (which would call every name common and ask nothing), is the default."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return COMMON_SHARE
    return COMMON_SHARE if v <= 0 else min(v, 1.0)


class NameTally:
    """Which names are on nearly everything here. An install's own name, its
    person's, its partner's turn up in most tags and say nothing about any one
    question; which names those are differs install to install, so they are
    counted, not listed. Until WARM rows have been seen nothing is common."""

    def __init__(self, window: int = WINDOW, warm: int = WARM, share: float = COMMON_SHARE):
        self._window, self._warm, self._share = max(1, window), max(1, warm), share
        self._rows: deque[frozenset[str]] = deque()
        self._count: Counter[str] = Counter()
        self.changes = 0                    # bumped on every note: learned.py saves only when it moved

    def note(self, rows: Iterable[Iterable[str]]) -> None:
        """Remember the names of each row of a packet."""
        for names in rows:
            names = frozenset(names)
            self._rows.append(names)
            self._count.update(names)
            self.changes += 1
            if len(self._rows) > self._window:
                old = self._rows.popleft()
                self._count.subtract(old)

    def forget(self) -> None:
        """Drop every row it remembers, so a tally learned somewhere else can be
        taken in its place (routes/learned.py)."""
        self._rows.clear()
        self._count.clear()
        self.changes += 1

    def rows(self) -> list[list[str]]:
        """The rows it remembers, oldest first, each as sorted names. Kept whole
        (not only the counts) because the window slides by dropping its oldest
        row; learned.py writes these and note() reads them back."""
        return [sorted(r) for r in self._rows]

    def common(self, name: str) -> bool:
        n = len(self._rows)
        return n >= self._warm and self._count.get(name, 0) / n > self._share

    @property
    def share(self) -> float:
        return self._share

    def set_share(self, share: float) -> None:
        """Change how much of the rows a name must be on to be called common.
        What has been counted stays: only the line moves. 1.0 is never."""
        self._share = clamp_share(share)

    def usual(self) -> dict:
        """For a person to read: how many rows it is built from and which names
        it currently holds to be on everything."""
        n = len(self._rows)
        common = sorted((k for k, v in self._count.items() if n >= self._warm and v / n > self._share),
                        key=lambda k: -self._count[k])
        return {"rows": n, "warm": n >= self._warm, "share": self._share, "common": common[:40]}
