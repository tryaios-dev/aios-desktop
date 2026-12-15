"""The catalogue of My secure knowledge (whole-library spec v1.0, B2, C2, C3).

For each document: the version in its name ("v3", "version 1.2"), a date in its name
("2025-03-01", "20250301"), and a group key that copies and versions of one document share (the
name without its version, copy marks, dates and extension). Which copy is the latest is worked
out by code from these, never by the AI (R7): the document's own date first, then the file date,
then the version in the name (C3), and the answer says which date was used.

Only names and dates are read here; nothing is logged.
"""

import re
from datetime import UTC, date, datetime

_EXTENSION = re.compile(r"\.[A-Za-z0-9]{1,5}$")
_VERSION = re.compile(r"(?i)(?<![a-z])(?:v|ver|version|rev)[ ._-]?(\d+(?:\.\d+){0,2})(?![\d])")
_COPY = re.compile(
    r"(?i)\s*(?:\(\d+\)|\[\d+\]|-\s*copy(?:\s*\(\d+\))?|\bcopy of\b|\bcopia di\b|\bcopia\b|"
    r"\bcopy\b|\bfinal\b|\bdefinitivo\b|\bdraft\b|\bbozza\b)"
)
_ISO_DATE = re.compile(
    r"(?<!\d)(20\d\d|19\d\d)[-_. ]?(0[1-9]|1[0-2])[-_. ]?(0[1-9]|[12]\d|3[01])(?!\d)"
)
_NOT_WORD = re.compile(r"[\W_]+", re.UNICODE)


def stem(name: str) -> str:
    """The name without its extension."""
    return _EXTENSION.sub("", name)


def version_of(name: str) -> str | None:
    """The version written in a file name: "Network plan v3.docx" is "3"; None if there is none."""
    m = _VERSION.search(stem(name))
    return m.group(1) if m else None


def date_in_name(name: str) -> datetime | None:
    """A date written in a file name ("2025-03-01 Minutes.docx"), at midnight UTC."""
    m = _ISO_DATE.search(stem(name))
    if not m:
        return None
    try:
        return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=UTC)
    except ValueError:
        return None


def group_key(name: str) -> str:
    """What copies and versions of one document have in common: "Network plan v3.docx",
    "Network plan v2 (1).docx" and "network-plan final.docx" are all "network plan"."""
    text = stem(name)
    text = _VERSION.sub(" ", text)
    text = _ISO_DATE.sub(" ", text)
    text = _COPY.sub(" ", text)
    words = _NOT_WORD.sub(" ", text.lower()).split()
    return " ".join(words)[:260] or stem(name).lower()[:260]


def version_key(version: str | None) -> tuple[int, ...]:
    """A version for sorting: "1.10" comes after "1.9"; no version comes first."""
    if not version:
        return ()
    return tuple(int(p) for p in version.split(".") if p.isdigit())


SAVED_RESULT = "Saved result"  # the kind of a saved result (``saving.SAVED_KIND``)
SAVED_COLLECTION = "Saved from conversations"  # where saved results are kept


def shown_day(when: datetime, kind: str | None) -> date:
    """The day a source is shown with. A saved result was saved at a moment, so its day is the
    day on this computer (found in testing: saved at 02:30 on 15 Dec, the chip said 14 Dec,
    the UTC day). A document's date stays the calendar day it is (C3)."""
    return when.astimezone().date() if kind == SAVED_RESULT else when.date()


def as_utc(when: datetime | None) -> datetime | None:
    if when is None:
        return None
    return when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)


# What the answer says it used to decide which copy is the latest (C3).
DOCUMENT_DATE = "document date"
FILE_DATE = "file date"
VERSION = "version in the name"


# Marks a copy gets from Windows, Office or a person: "Plan - Copy.docx", "Plan (1).docx",
# "Copy of Plan.docx", "Copia di Plan.docx", "Plan - Kopie.docx".
_COPY_MARK = re.compile(
    r"(?i)(?:\(\d+\)|\[\d+\]|-\s*(?:copy|copia|kopie)\b|\b(?:copy|copia|kopie) (?:of|di|von)\b)"
)


def is_copy(name: str) -> bool:
    """The name carries a copy mark (a copy, not the original)."""
    return bool(_COPY_MARK.search(stem(name)))


def latest_key(
    doc_date: datetime | None,
    file_date: datetime | None,
    version: str | None,
    name: str = "",
) -> tuple[datetime, tuple[int, ...], int]:
    """Sort key, newest last: the document's own date, else the file date; then the version;
    then the original before its copy, when nothing else tells them apart (found in QA:
    "Network plan v2 - Copy.docx" was shown as the latest and cited instead of the original)."""
    floor = datetime.min.replace(tzinfo=UTC)
    return (
        as_utc(doc_date) or as_utc(file_date) or floor,
        version_key(version),
        0 if is_copy(name) else 1,
    )


def date_used(doc_date: datetime | None, file_date: datetime | None) -> tuple[str, datetime | None]:
    """The date a list shows for a document and what it is (C3)."""
    if doc_date is not None:
        return DOCUMENT_DATE, as_utc(doc_date)
    if file_date is not None:
        return FILE_DATE, as_utc(file_date)
    return VERSION, None
