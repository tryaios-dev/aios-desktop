"""Passages of a document and the words of a question (whole-library spec v1.0, B3, B4, F5, C12).

A document is cut into short passages of about ``PASSAGE_WORDS`` words that keep their place and
start with a line naming the file and the place, so a search finds a file by its name too and a
source says where it came from (F5):

* a PDF by page ("page 4"), a presentation by slide ("slide 3");
* a Word document by heading ("Decisions"), its tables where they stand (B3);
* a sheet by its name and rows ("sheet Open, rows 8 to 14"), with the sheet's header row repeated
  at the top of each passage, so every passage says what its columns are (B3).

They are stored with the document and searched with one FTS5 keyword index (migration 0024),
instead of being cut again for every question.

A question becomes an FTS5 query of quoted words only: quotes, brackets, ``*``, ``:`` and the
words AND, OR, NOT and NEAR are never operators, so no question can break the search (C12).
Everything happens on this computer; nothing is logged.
"""

import re
from dataclasses import dataclass

from aios_backend import retrieval
from aios_backend.library.door import head
from aios_backend.library.search import match_query

__all__ = ["PASSAGE_WORDS", "Hit", "Piece", "match_query", "split"]

PASSAGE_WORDS = 200  # about 200 words a passage (spec: starting number, tuned in testing)
PLACE_CHARS = 120  # a heading as a place is shortened to this

# The marks the reader writes (``library.reader``): sheets and rows, and Word headings.
_SHEET = re.compile(r"^\[Sheet: (.*)\]$")
_ROW = re.compile(r"^\[Row (\d+)\] ?(.*)$")
_HEADING = re.compile(r"^\[Heading: (.*)\]$")


@dataclass(frozen=True)
class Piece:
    """A passage before it is stored."""

    seq: int
    page: int
    place: str
    text: str


@dataclass(frozen=True)
class Hit:
    """A passage found by the keyword index, best first (``score``: lower is better, bm25)."""

    passage_id: int
    doc_id: str
    seq: int
    page: int
    place: str
    text: str
    score: float


def split(name: str, text: str, pages: int | None = None, kind: str | None = None) -> list[Piece]:
    """The passages of a document in order, each starting with "<file name> · <place>"."""
    lines = text.splitlines()
    if any(_SHEET.match(line) for line in lines):
        return _sheets(name, lines)
    if any(_HEADING.match(line) for line in lines):
        return _sections(name, lines)
    label = "slide" if kind == "PowerPoint" else "page"
    pieces: list[Piece] = []
    for number, body in retrieval.page_texts(text, pages):
        words = body.split()
        for i in range(0, len(words), PASSAGE_WORDS):
            place = f"{label} {number}"
            chunk = " ".join(words[i : i + PASSAGE_WORDS])
            pieces.append(Piece(len(pieces), number, place, head(name, place) + chunk))
    return pieces


def _sheets(name: str, lines: list[str]) -> list[Piece]:
    """Each sheet in passages of whole rows, its header row at the top of every one."""
    sheets: list[tuple[str, list[tuple[int, str]]]] = []
    for line in lines:
        if m := _SHEET.match(line):
            sheets.append((m.group(1), []))
        elif (m := _ROW.match(line)) and sheets:
            sheets[-1][1].append((int(m.group(1)), m.group(2)))
    pieces: list[Piece] = []
    for index, (sheet, rows) in enumerate(sheets, start=1):
        if not rows:
            continue
        header = rows[0]
        data = rows[1:] or rows[:1]
        batches: list[list[tuple[int, str]]] = [[]]
        size = 0
        for row in data:
            cost = len(row[1].split())
            if batches[-1] and size + cost > PASSAGE_WORDS:
                batches.append([])
                size = 0
            batches[-1].append(row)
            size += cost
        for batch in batches:
            first, last = batch[0][0], batch[-1][0]
            rows_text = f"row {first}" if first == last else f"rows {first} to {last}"
            place = (f"sheet {sheet}, {rows_text}" if sheet else rows_text)[:200]
            lines_out = [r[1] for r in batch]
            if batch[0] is not header:
                lines_out.insert(0, header[1])  # what the columns are (B3)
            body = "\n".join(lines_out)
            pieces.append(Piece(len(pieces), index, place, head(name, place) + body))
    return pieces


def _sections(name: str, lines: list[str]) -> list[Piece]:
    """The document by heading; a long section in several passages. The page is counted at
    about ``retrieval.WORDS_PER_PAGE`` words a page."""
    sections: list[tuple[str | None, list[str]]] = [(None, [])]
    for line in lines:
        if m := _HEADING.match(line):
            sections.append((m.group(1), [m.group(1)]))
        else:
            sections[-1][1].append(line)
    pieces: list[Piece] = []
    before = 0
    for heading, body in sections:
        words = " ".join(body).split()
        for i in range(0, len(words), PASSAGE_WORDS):
            page = 1 + (before + i) // retrieval.WORDS_PER_PAGE
            place = heading[:PLACE_CHARS] if heading else f"page {page}"
            chunk = " ".join(words[i : i + PASSAGE_WORDS])
            pieces.append(Piece(len(pieces), page, place, head(name, place) + chunk))
        before += len(words)
    return pieces
