"""Answers code writes from the catalogue, never the AI (whole-library spec v1.0, R7, F7, F9,
B11, C3, T4, T5, T6).

* Find or list: the matching files, each with its date and the line that matched; newest first
  when the question asks for the latest, and then the date says what it is (C3).
* Summarise: what the library holds, collection by collection, from the summaries made in the
  background, with counts taken from the catalogue (T6).
* Two files fit a name equally well: the answer asks which one (F9).

The text is Markdown, in English, like the rest of the app.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from aios_backend.library import catalogue
from aios_backend.library.search import (
    ASKING_WORDS,
    Coverage,
    Doc,
    Found,
    Scope,
    catalogue_docs,
    light_stem,
    matching_docs,
    named_scored,
    with_same_stems,
    words,
)
from db.models import KnowledgeCollectionSummary, KnowledgeDoc

LIST_MAX = 20  # files listed in an answer; the coverage line says how many matched
LINE_CHARS = 160  # the matching line shown under a file
_LATEST = re.compile(r"\b(?:latest|newest|most recent|ultima|ultimo|più recente)\b", re.I)


@dataclass(frozen=True)
class Listed:
    """A file in a list answer."""

    doc: Doc
    line: str  # the line that matched, or ""
    date_kind: str  # catalogue.DOCUMENT_DATE, FILE_DATE or VERSION


def wants_latest(question: str) -> bool:
    return bool(_LATEST.search(question))


def _day(doc: Doc) -> tuple[str, str]:
    kind, when = catalogue.date_used(doc.doc_date, doc.file_date)
    return kind, when.strftime("%d %b %Y") if when else ""


def _line(text: str, terms: Sequence[str]) -> str:
    """The line of a passage that holds the most of the question's words, shortened."""
    lines = [ln.strip() for ln in text.splitlines()[1:] if ln.strip()] or [text.strip()]
    body = " ".join(lines)
    sentences = re.split(r"(?<=[.!?;])\s+", body)
    lowered = [s.lower() for s in sentences]
    best = max(range(len(sentences)), key=lambda i: sum(t in lowered[i] for t in terms))
    line = " ".join(sentences[best].split())
    return line if len(line) <= LINE_CHARS else line[: LINE_CHARS - 1].rstrip() + "…"


def name_matches(session: Session, question: str, where: Scope) -> list[Doc]:
    """Files whose name holds a word of the question (find "the requirements document")."""
    # In any of the three languages: "contracts" lists "Contratto di manutenzione.pdf".
    terms = with_same_stems(light_stem(t) for t in words(question, ASKING_WORDS))
    if not terms:
        return []
    out = []
    for doc in catalogue_docs(session, where):
        name = re.findall(r"[^\W_]+", doc.name.lower())
        if terms & {light_stem(w) for w in name}:  # "contracts" lists "Supply contract.docx"
            out.append(doc)
    return out


def find(session: Session, question: str, found: Sequence[Found], where: Scope) -> list[Listed]:
    """The files a find or list question asks for: files the search found and files whose name
    matches, best first; newest first when the latest is asked for, and then only the newest
    of copies and versions of one document comes first (T5)."""
    terms = words(question, ASKING_WORDS)
    lines: dict[str, str] = {}
    for f in found:
        lines.setdefault(f.doc.id, _line(f.text, terms))
    # The files the question names come first, the strongest first; then the files whose
    # passages match; then other files whose name holds one of its words.
    named_first = [d for _, d in named_scored(session, question, where) if d.status == "ready"]
    order: dict[str, Doc] = {}
    for doc in [*named_first, *matching_docs(found), *name_matches(session, question, where)]:
        order.setdefault(doc.id, doc)
    docs = list(order.values())
    if wants_latest(question):
        # The newest of the files the question names first (its versions and copies), then the
        # rest, newest first too.
        named_ids = {d.id for d in named_first}
        head = sorted(
            (d for d in docs if d.id in named_ids), key=lambda d: d.latest_key, reverse=True
        )
        tail = sorted(
            (d for d in docs if d.id not in named_ids), key=lambda d: d.latest_key, reverse=True
        )
        docs = head + tail
    out = []
    for doc in docs:
        kind, _ = _day(doc)
        out.append(Listed(doc, lines.get(doc.id, ""), kind))
    return out


def find_text(listed: Sequence[Listed], question: str) -> str:
    if not listed:
        return "I found no documents that match this in My secure knowledge."
    latest = wants_latest(question)
    head = (
        f"The latest is **{listed[0].doc.name}**."
        if latest
        else f"I found {len(listed)} matching document{'s' if len(listed) != 1 else ''}."
    )
    rows = []
    for item in listed[:LIST_MAX]:
        kind, day = _day(item.doc)
        when = f" · {day} ({kind})" if day else ""
        version = f" · version {item.doc.version}" if item.doc.version else ""
        row = f"- **{item.doc.name}**{when}{version} · {item.doc.collection}"
        if item.line:
            row += f"\n  > {item.line}"
        rows.append(row)
    more = (
        f"\n\n{len(listed) - LIST_MAX} more matched; ask with more words to narrow the list."
        if len(listed) > LIST_MAX
        else ""
    )
    note = (
        "\n\nNewest first, by the document's own date, else the file date, then the version in "
        "the name."
        if latest
        else ""
    )
    return f"{head}\n\n" + "\n".join(rows) + more + note


def summary_text(session: Session, where: Scope, cover: Coverage) -> tuple[str, int]:
    """What the library holds, collection by collection, and how many files it covers: counts
    from the catalogue (T6), words from the summaries made in the background (B11)."""
    stmt = (
        select(KnowledgeDoc.collection, func.count(), func.count(KnowledgeDoc.gist))
        .where(KnowledgeDoc.status == "ready")
        .group_by(KnowledgeDoc.collection)
        .order_by(KnowledgeDoc.collection)
    )
    if where.off_docs:  # TOP SECRET documents of a collection are left out too (R5)
        stmt = stmt.where(KnowledgeDoc.id.not_in(where.off_docs))
    rows = [(c, int(n), int(g)) for c, n, g in session.execute(stmt).all() if where.allows(c)]
    made = {s.collection: s for s in session.scalars(select(KnowledgeCollectionSummary))}
    if cover.total == 0:
        return "My secure knowledge has no documents yet.", 0
    covered = sum(g for _, _, g in rows)
    lines = [
        f"My secure knowledge holds **{cover.total}** document{'s' if cover.total != 1 else ''} "
        f"in **{len(rows)}** collection{'s' if len(rows) != 1 else ''}: {cover.ready} ready, "
        f"{cover.waiting} still being read, {cover.failed} could not be read."
    ]
    for collection, count, gisted in rows:
        summary = made.get(collection)
        if summary is not None:
            body = " ".join(summary.summary.split())
        elif gisted:
            gists = session.scalars(
                select(KnowledgeDoc.gist)
                .where(
                    KnowledgeDoc.collection == collection,
                    KnowledgeDoc.status == "ready",
                    KnowledgeDoc.gist.is_not(None),
                    KnowledgeDoc.id.not_in(where.off_docs),
                )
                .order_by(KnowledgeDoc.name)
                .limit(5)
            ).all()
            body = " ".join(" ".join((g or "").split()) for g in gists)
        else:
            body = "Not summarised yet: AIOS summarises documents while the computer is idle."
        lines.append(f"**{collection}** ({count} file{'s' if count != 1 else ''}): {body}")
    lines.append(
        f"This summary covers {covered} of {cover.total} documents (those summarised so far)."
    )
    return "\n\n".join(lines), covered


def choice_text(labels: Sequence[str]) -> str:
    """Two or more files fit the name equally well: ask which (F9)."""
    names = ", ".join(f"**{label}**" for label in labels)
    return f"More than one file fits that name: {names}. Which one did you mean?"


def count_text(session: Session, where: Scope, cover: Coverage) -> str:
    """How many documents the whole library holds, by collection, from the catalogue (R7). A
    collection left out of automatic use is counted too, and said to be left out. TOP SECRET
    is neither counted nor named (Security levels R5)."""
    from aios_backend.library.search import coverage, listable

    shown = listable(session)
    whole = coverage(session, shown)
    stmt = (
        select(KnowledgeDoc.collection, func.count())
        .group_by(KnowledgeDoc.collection)
        .order_by(func.count().desc(), KnowledgeDoc.collection)
    )
    if shown.off_docs:
        stmt = stmt.where(KnowledgeDoc.id.not_in(shown.off_docs))
    rows = [(c, n) for c, n in session.execute(stmt).all() if shown.allows(c)]
    head = (
        f"My secure knowledge holds **{whole.total}** document{'s' if whole.total != 1 else ''}: "
        f"{whole.ready} ready, {whole.waiting} still being read, {whole.failed} could not be read."
    )
    left_out = [c for c, _ in rows if not where.allows(c)]
    if len(rows) <= 1 and not left_out:
        return head
    lines = []
    for collection, n in rows[:20]:
        note = " (left out of automatic use)" if collection in left_out else ""
        lines.append(f"- **{collection}**: {n} document{'s' if n != 1 else ''}{note}")
    tail = (
        f"\n\nAuto searches {cover.total} of them; turn “Used by Auto” on in My secure "
        "knowledge to search the rest."
        if left_out
        else ""
    )
    return head + "\n\n" + "\n".join(lines) + tail
