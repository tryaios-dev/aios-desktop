"""Long documents for the local model: the parts of a document that answer a question.

A document from My secure knowledge can be of any length (whole-library spec C9), far more than
the local model reads at once (about 7 pages); those of up to ``MAX_PAGES`` are also read in full
in the background (``aios_backend.digests``). So a document that does not fit is split into parts of
about a page, each with its page number, and for every question only the parts that match it go
to the model, best first, as many as fit. The model is never trained on anything: it is shown the
right pages, like opening a book at the right place.

Everything happens here, on this computer, in memory: no network, no new files, nothing logged
(invariants 3 and 6). Matching is keyword ranking (BM25) with two extras people expect: a
question that names a page ("page 20", "the last page") gets that page, and a question with no
words in common with the document (for example "summarise this") gets parts spread over the
whole document.
"""

import json
import math
import re
from collections import Counter
from dataclasses import dataclass

MAX_PAGES = 50  # the longest document read in full in the background; longer ones get a gist
WORDS_PER_PAGE = 500  # for files without pages (Word, text): how pages are counted
PART_WORDS = 300  # a page is split into parts of about this many words (half a page)
SECTION_CHARS = 6_000  # what the local model reads at once when it reads a whole document
PAGE_MARK = re.compile(r"^\[Page (\d+)\]$", re.MULTILINE)

_WORD = re.compile(r"\w+", re.UNICODE)
# Words too common to tell parts apart.
_STOP = frozenset(
    "a an and are as at be by do does for from has have how i in is it its of on or that the "
    "this to was were what when where which who why will with you your me my our we they them "
    "there their can could should would about into than then so if not no yes all any".split()
)
STOP_WORDS = _STOP  # also used by knowledge.passages
_K1, _B = 1.5, 0.75


@dataclass(frozen=True)
class Part:
    doc: int  # which document (its place in the list given)
    seq: int  # its place in the document
    page: int  # the page it is on (1-based)
    text: str


def page_mark(number: int) -> str:
    """The line that starts a page in a document's text (``knowledge.reader`` writes it)."""
    return f"[Page {number}]"


def count_pages(text: str, pages: int | None = None) -> int:
    """Pages of a document: the pages it says it has, else its marks, else words / 500."""
    if pages:
        return pages
    marks = [int(m) for m in PAGE_MARK.findall(text)]
    if marks:
        return max(marks)
    return max(1, math.ceil(len(text.split()) / WORDS_PER_PAGE))


def _pages(text: str, pages: int | None) -> list[tuple[int, str]]:
    """(page number, its text). Marked pages are exact; otherwise the text is cut into the number
    of pages the document has (a PDF read before pages were marked), or 500-word pages."""
    found = list(PAGE_MARK.finditer(text))
    if found:
        out = []
        for i, m in enumerate(found):
            end = found[i + 1].start() if i + 1 < len(found) else len(text)
            out.append((int(m.group(1)), text[m.end() : end].strip()))
        return [(n, t) for n, t in out if t]
    words = text.split()
    total = pages or max(1, math.ceil(len(words) / WORDS_PER_PAGE))
    size = max(1, math.ceil(len(words) / total))
    return [
        (i // size + 1, " ".join(words[i : i + size]))
        for i in range(0, len(words), size)
        if words[i : i + size]
    ]


def page_texts(text: str, pages: int | None = None) -> list[tuple[int, str]]:
    """(page number, its text) for every page that has text (``knowledge.passages`` too)."""
    return _pages(text, pages)


def split(doc: int, text: str, pages: int | None = None) -> list[Part]:
    """A document's parts in order: a page each, a long page in several parts."""
    parts: list[Part] = []
    for number, body in _pages(text, pages):
        words = body.split()
        for i in range(0, len(words), PART_WORDS):
            parts.append(Part(doc, len(parts), number, " ".join(words[i : i + PART_WORDS])))
    return parts


# Endings dropped so the forms of one word match: "owns", "owner", "owned" and "owning" are
# all "own". Longest first; a word keeps at least 3 letters.
_ENDINGS = ("ings", "ers", "ing", "ies", "ied", "er", "ed", "ly", "s")


def _stem(word: str) -> str:
    if word.isdigit():
        return word
    if word.endswith(("sses", "xes", "zes", "ches", "shes")):
        return word[:-2]  # "boxes" -> "box"; "houses" keeps its "e": "house"
    for ending in _ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word[: -len(ending)]
            if ending in ("ies", "ied"):
                word += "y"
            break
    if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "aeiouls":
        word = word[:-1]  # "running" -> "runn" -> "run"
    return word


def _terms(text: str) -> list[str]:
    words = (t.lower() for t in _WORD.findall(text))
    return [_stem(w) for w in words if w not in _STOP and len(w) > 1]


def _meant(question: str, last: dict[int, int], names: list[str] | None) -> dict[int, int]:
    """The documents a page in the question refers to: those it names ("the last page of
    report.pdf"), else every document."""
    if not names:
        return last
    asked = question.lower()
    named = {
        d: n
        for d, n in last.items()
        if d < len(names)
        and (names[d].lower() in asked or names[d].rsplit(".", 1)[0].lower() in asked)
    }
    return named or last


def _named_pages(
    question: str, last: dict[int, int], names: list[str] | None = None
) -> set[tuple[int, int]]:
    """(document, page) pairs the question names: "page 20", "p. 7", "the last page", in the
    documents it names, if it names any."""
    last = _meant(question, last, names)
    named: set[tuple[int, int]] = set()
    for m in re.finditer(r"\b(?:page|p\.)\s*(\d{1,3})\b", question, re.IGNORECASE):
        named |= {(d, int(m.group(1))) for d in last}
    if re.search(r"\b(last|final|end)\s+page\b|\bend of the document\b", question, re.I):
        named |= {(d, n) for d, n in last.items()}
    if re.search(r"\b(first|opening)\s+page\b", question, re.IGNORECASE):
        named |= {(d, 1) for d in last}
    return named


def _spread(n: int) -> list[int]:
    """0..n-1 in an order that covers the whole range early: ends, middle, quarters, ..."""
    order = list(dict.fromkeys([0, n - 1]))
    spans = [(0, n - 1)]
    while spans:
        lo, hi = spans.pop(0)
        if hi - lo < 2:
            continue
        mid = (lo + hi) // 2
        order.append(mid)
        spans += [(lo, mid), (mid, hi)]
    return order + [i for i in range(n) if i not in set(order)]


def rank(parts: list[Part], question: str, names: list[str] | None = None) -> list[Part]:
    """Parts best first: pages the question names, then BM25 over the question's words, then
    (with no match at all) parts spread evenly over each document."""
    if not parts:
        return []
    docs = [Counter(_terms(p.text)) for p in parts]
    lengths = [sum(d.values()) for d in docs]
    average = (sum(lengths) / len(lengths)) or 1.0
    # The words of a document's name ("AIOS-40-page-test.pdf") say which document, not what to
    # find in it; "page" is on every page.
    skip = {"page"} | {t for name in names or [] for t in _terms(name)}
    query = set(_terms(question)) - skip
    having = Counter(t for d in docs for t in query if d[t])
    n = len(parts)
    scores = []
    for d, length in zip(docs, lengths, strict=True):
        score = 0.0
        for t in query:
            if not d[t]:
                continue
            idf = math.log(1 + (n - having[t] + 0.5) / (having[t] + 0.5))
            score += idf * d[t] * (_K1 + 1) / (d[t] + _K1 * (1 - _B + _B * length / average))
        scores.append(score)
    last: dict[int, int] = {}
    for p in parts:
        last[p.doc] = max(last.get(p.doc, 0), p.page)
    named = _named_pages(question, last, names)
    # A named page comes first, but only its best part: its other parts take their turn by
    # score, so one long page does not use up the room other answers need.
    first: dict[tuple[int, int], int] = {}
    for i, part in enumerate(parts):
        key = (part.doc, part.page)
        if key in named and (key not in first or scores[i] > scores[first[key]]):
            first[key] = i
    ahead = set(first.values())
    order = list(range(n))
    if named or any(scores):
        order.sort(key=lambda i: (i not in ahead, -scores[i], i))
        return [parts[i] for i in order]
    # Nothing to match on: every part matters about the same, so take them spread over the
    # document (first, last, middle, then the quarters, ...), not just its beginning.
    picked = _spread(n)
    return [parts[i] for i in picked]


# What the local model wrote when it read a whole document (``aios_backend.digests``): an
# overview, and a note for each part with the pages it covers.
Reading = tuple[str, list[tuple[str, str]]]


def reading(overview: str | None, notes: str | None) -> Reading | None:
    """The stored overview and notes (a JSON list of {"pages", "note"}) of a document read in
    full, or None while it is still being read."""
    if not overview:
        return None
    try:
        listed = json.loads(notes or "[]")
    except ValueError:
        listed = []
    return overview, [
        (str(n.get("pages", "")), str(n.get("note", ""))) for n in listed if isinstance(n, dict)
    ]


def sections(text: str, pages: int | None, max_chars: int) -> list[tuple[str, str]]:
    """The document in consecutive sections of at most ``max_chars``, whole pages where they fit,
    each with the pages it covers ("4-7"): what the local model reads one at a time."""
    out: list[tuple[str, str]] = []
    first = last = 0
    body: list[str] = []
    size = 0
    for part in split(0, text, pages):
        piece = f"{page_mark(part.page)}\n{part.text}"
        if body and size + len(piece) > max_chars:
            out.append((_span(first, last), "\n\n".join(body)))
            body, size = [], 0
        if not body:
            first = part.page
        body.append(piece)
        size += len(piece) + 2
        last = part.page
    if body:
        out.append((_span(first, last), "\n\n".join(body)))
    return out


def _span(first: int, last: int) -> str:
    return str(first) if first == last else f"{first}-{last}"


def _reading_text(reading: Reading, room: int) -> str:
    """The overview first, then a line per part, as many as fit in ``room``."""
    overview, notes = reading
    text = f"Overview of the whole document: {overview.strip()}"
    lines = [f"- pages {pages}: {' '.join(note.split())}" for pages, note in notes]
    if lines:
        text += "\nWhat each part of the document says:"
        for line in lines:
            if len(text) + len(line) + 1 > room:
                break
            text += "\n" + line
    return text[:room]


def select(
    documents: list[tuple[str, str, int | None]],
    question: str,
    room_chars: int,
    readings: list[Reading | None] | None = None,
) -> list[tuple[str, str]]:
    """For each document (name, text, pages), the text to give the model with this question,
    within ``room_chars`` in all. A document set that fits is given whole. Otherwise, for a
    document read in full (``readings``), its overview and notes on every part come first (at
    most half the room), so nothing in it is out of sight; then the parts that best answer the
    question, word for word, in page order, each under its page number."""
    if sum(len(t) for _, t, _ in documents) <= room_chars:
        return [(name, text.strip()) for name, text, _ in documents]
    read = list(readings or [])
    read += [None] * (len(documents) - len(read))
    head: dict[int, str] = {}
    count = sum(1 for r in read if r)
    for i, reading in enumerate(read):
        if reading:
            head[i] = _reading_text(reading, (room_chars // 2) // count)
    room = room_chars - sum(len(h) + 2 for h in head.values())
    parts = [p for i, (_, text, pages) in enumerate(documents) for p in split(i, text, pages)]
    chosen: list[Part] = []
    used = 0
    ranked = rank(parts, question, [name for name, _, _ in documents])
    # Every document chosen is seen: first the best part of each, then the rest by rank.
    best: dict[int, Part] = {}
    for part in ranked:
        best.setdefault(part.doc, part)
    for part in [*best.values(), *ranked]:
        cost = len(part.text) + 16
        if part in chosen or used + cost > room:
            continue
        chosen.append(part)
        used += cost
    out = []
    for i, (name, _, pages) in enumerate(documents):
        mine = sorted((p for p in chosen if p.doc == i), key=lambda p: p.seq)
        if not mine and i not in head:
            continue
        body = "\n\n".join(f"{page_mark(p.page)}\n{p.text}" for p in mine)
        total = count_pages(documents[i][1], pages)
        if i in head:
            note = (
                f"[The whole {total}-page document was read: its overview and notes on every "
                "part are first. After them come the pages that match the question, word for "
                "word.]"
            )
            out.append((name, f"{note}\n\n{head[i]}\n\n{body}".strip()))
        else:
            note = (
                f"[Only the parts of this {total}-page document that match the question are "
                "shown; say so if the answer may be on another page.]"
            )
            out.append((name, f"{note}\n\n{body}"))
    return out
