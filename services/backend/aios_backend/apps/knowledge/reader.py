"""Read the text of a document (My secure knowledge). Offline, pure Python; nothing is logged.

Kinds and the reasons a file cannot be read use the words the UI shows
(``apps/ui/src/data/knowledge.ts``): PDF, Word, Excel, PowerPoint, text and web pages are read;
pictures, zipped folders and other files are kept in the list with the reason in a sentence.
"""

import csv
import html
import io
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from aios_backend import retrieval

KINDS = {
    "pdf": "PDF",
    "doc": "Word",
    "docx": "Word",
    "rtf": "Word",
    "xls": "Excel",
    "xlsx": "Excel",
    "csv": "Table",
    "ppt": "PowerPoint",
    "pptx": "PowerPoint",
    "txt": "Text",
    "md": "Text",
    "html": "Web page",
    "htm": "Web page",
}
PICTURES = {"jpg", "jpeg", "png", "gif", "heic", "webp", "bmp", "tif", "tiff"}
ARCHIVES = {"zip", "7z", "rar"}
MAX_BYTES = 50 * 1024 * 1024

PICTURE = "This is a picture. AIOS reads documents with text in them in this version."
ZIPPED = "This is a zipped folder. Unzip it first, then add what is inside."
UNKNOWN = "AIOS cannot read this kind of file yet."
TOO_LARGE = "This file is larger than 50 MB, so AIOS did not copy it."
NO_TEXT = (
    "This file has no text in it (it may be a scanned picture), so there is nothing for AIOS "
    "to read yet."
)
DAMAGED = "AIOS could not open this file. It may be damaged or protected with a password."
OLD_FORMAT = "This is an older {kind} format. Save it as {modern} from {kind}, then add it again."


class Unreadable(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Read:
    text: str
    pages: int | None = None
    # The document's own date, from its properties (last modified, else created): the catalogue
    # uses it to tell which copy is the latest (whole-library spec C3).
    date: datetime | None = None


# Dates the blank templates of common libraries carry: a file made from one and never saved by
# an office program keeps them, and they say nothing about the document (found in testing:
# "27 Jan 2013" and "23 Dec 2013" on files made in 2026).
_TEMPLATE_DATES = frozenset(
    {
        datetime(2013, 12, 23, 23, 15, tzinfo=UTC),  # python-docx
        datetime(2013, 1, 27, 9, 15, 58, tzinfo=UTC),  # python-pptx, modified
        datetime(2013, 1, 27, 9, 14, 16, tzinfo=UTC),  # python-pptx, created
    }
)


def _when(*values: object) -> datetime | None:
    """The first value that is a real date, in UTC (a date without a zone is taken as UTC)."""
    for value in values:
        if isinstance(value, datetime):
            when = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
            if when not in _TEMPLATE_DATES:
                return when
    return None


def ending(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def kind_of(name: str) -> str:
    e = ending(name)
    return KINDS.get(e) or ("Picture" if e in PICTURES else "File")


def reason_by_name(name: str, size_bytes: int = 0) -> str | None:
    """Why a file will not be read, judged from its name and size alone; None when it may be."""
    e = ending(name)
    if size_bytes > MAX_BYTES:
        return TOO_LARGE
    if e in PICTURES:
        return PICTURE
    if e in ARCHIVES:
        return ZIPPED
    if e not in KINDS:
        return UNKNOWN
    old = {"doc": ("Word", ".docx"), "xls": ("Excel", ".xlsx"), "ppt": ("PowerPoint", ".pptx")}
    if e in old:
        return OLD_FORMAT.format(kind=old[e][0], modern=old[e][1])
    return None


def read(name: str, data: bytes) -> Read:
    """The text of the file, or ``Unreadable`` with the reason in plain words."""
    e = ending(name)
    if e in PICTURES:
        raise Unreadable(PICTURE)
    if e in ARCHIVES:
        raise Unreadable(ZIPPED)
    if e not in KINDS:
        raise Unreadable(UNKNOWN)
    if e == "doc":
        raise Unreadable(OLD_FORMAT.format(kind="Word", modern=".docx"))
    if e == "xls":
        raise Unreadable(OLD_FORMAT.format(kind="Excel", modern=".xlsx"))
    if e == "ppt":
        raise Unreadable(OLD_FORMAT.format(kind="PowerPoint", modern=".pptx"))
    try:
        result = _READERS[e](data)
    except Unreadable:
        raise
    except Exception as exc:
        raise Unreadable(DAMAGED) from exc
    if not result.text.strip():
        raise Unreadable(NO_TEXT)
    # Documents of any length are read (whole-library spec C9): long ones are searched by
    # passage, and only a gist is written for them unless their summary is asked for.
    return result


def _text(data: bytes) -> Read:
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return Read(data.decode(encoding))
        except UnicodeDecodeError:
            continue
    return Read(data.decode("utf-8", errors="replace"))


# Marks in a document's text that keep its places for passages and sources (whole-library spec
# B3, F5): the sheet and the number of each row, and Word headings where they stand.
def sheet_mark(name: str) -> str:
    return f"[Sheet: {name}]"


def row_mark(number: int) -> str:
    return f"[Row {number}]"


def heading_mark(text: str) -> str:
    return f"[Heading: {' '.join(text.split())[:150]}]"


def _cell(value: object) -> str:
    """A cell as text: a date without a time of day as its date only."""
    if value is None:
        return ""
    if isinstance(value, datetime) and value == datetime.combine(value.date(), datetime.min.time()):
        return value.date().isoformat()
    return str(value).strip()


def _sheet_rows(rows: Iterable[Sequence[object]]) -> list[str]:
    """The rows of a sheet, each with its number. The first row with text is the header, as it
    is; every row under it says which value is in which column ("Asset: LT-017; Warranty until:
    2027-06-01"; found in QA: from bare values the local model gave the purchase date of a laptop
    as its warranty end). Empty cells are left out."""
    lines: list[str] = []
    header: list[str] | None = None
    for number, row in enumerate(rows, start=1):
        cells = [_cell(v) for v in row]
        if not any(cells):
            continue
        if header is None:
            header = cells
            lines.append(f"{row_mark(number)} " + ", ".join(cells))
            continue
        if sum(1 for h in header if h) < 2:  # no header worth naming: the values as they are
            lines.append(f"{row_mark(number)} " + ", ".join(cells))
            continue
        pairs = [
            f"{header[i]}: {v}" if i < len(header) and header[i] else v
            for i, v in enumerate(cells)
            if v
        ]
        lines.append(f"{row_mark(number)} " + "; ".join(pairs))
    return lines


def _csv(data: bytes) -> Read:
    rows = csv.reader(io.StringIO(_text(data).text))
    return Read("\n".join([sheet_mark(""), *_sheet_rows(rows)]))


def _html(data: bytes) -> Read:
    raw = _text(data).text
    raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    return Read(re.sub(r"[ \t]+", " ", html.unescape(raw)).strip())


def _rtf(data: bytes) -> Read:
    raw = _text(data).text
    raw = re.sub(r"\\par[d]?", "\n", raw)
    raw = re.sub(r"\\'[0-9a-fA-F]{2}|\\[a-zA-Z]+-?\d* ?|[{}]", "", raw)
    return Read(raw.strip())


def _pdf(data: bytes) -> Read:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise Unreadable(DAMAGED)
    # Each page starts with its mark, so a question can be answered from the right page.
    pages = [page.extract_text() or "" for page in reader.pages]
    marked = [f"{retrieval.page_mark(n)}\n{t}" for n, t in enumerate(pages, start=1) if t.strip()]
    try:
        info = reader.metadata
        date = _when(info.modification_date, info.creation_date) if info else None
    except Exception:  # a date it cannot parse: the file date is used instead
        date = None
    return Read("\n\n".join(marked), pages=len(reader.pages), date=date)


def _docx(data: bytes) -> Read:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = docx.Document(io.BytesIO(data))
    # In the order they stand: a table stays where it is (B3), a heading marks a section (F5).
    parts = []
    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            para = Paragraph(child, document)
            style = (para.style.name if para.style is not None else "") or ""
            if para.text.strip() and (style.startswith("Heading") or style == "Title"):
                parts.append(heading_mark(para.text))
            else:
                parts.append(para.text)
        elif tag == "tbl":
            for row in Table(child, document).rows:
                parts.append(" | ".join(cell.text for cell in row.cells))
    core = document.core_properties
    return Read("\n".join(parts), date=_when(core.modified, core.created))


def _xlsx(data: bytes) -> Read:
    import openpyxl

    book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    parts = []
    for sheet in book.worksheets:
        parts.append(sheet_mark(sheet.title))
        parts += _sheet_rows(sheet.iter_rows(values_only=True))
    props = book.properties
    date = _when(props.modified, props.created) if props else None
    book.close()
    return Read("\n".join(parts), date=date)


def _pptx(data: bytes) -> Read:
    import pptx

    deck = pptx.Presentation(io.BytesIO(data))
    parts = []
    for number, slide in enumerate(deck.slides, start=1):
        parts.append(f"{retrieval.page_mark(number)}\nSlide {number}")
        for shape in slide.shapes:
            if shape.has_text_frame:
                parts.append(shape.text_frame.text)
    core = deck.core_properties
    return Read("\n".join(parts), pages=len(deck.slides), date=_when(core.modified, core.created))


_READERS = {
    "pdf": _pdf,
    "docx": _docx,
    "rtf": _rtf,
    "xlsx": _xlsx,
    "csv": _csv,
    "pptx": _pptx,
    "txt": _text,
    "md": _text,
    "html": _html,
    "htm": _html,
}
