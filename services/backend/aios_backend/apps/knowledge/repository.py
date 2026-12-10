"""chats.db access for My secure knowledge."""

from collections.abc import Sequence

from sqlalchemy import case, func, select, text
from sqlalchemy import delete as delete_
from sqlalchemy.orm import Session

from aios_backend.apps.knowledge.passages import Hit, Piece
from db import outbox
from db.models import (
    KnowledgeCollectionSummary,
    KnowledgeDoc,
    KnowledgePassage,
    KnowledgeScope,
)

record_event = outbox.record


def all_docs(session: Session) -> Sequence[KnowledgeDoc]:
    return session.scalars(select(KnowledgeDoc).order_by(KnowledgeDoc.created_at.desc())).all()


def get(session: Session, doc_id: str) -> KnowledgeDoc | None:
    return session.get(KnowledgeDoc, doc_id)


def find_same(session: Session, name: str, origin: str, size_bytes: int) -> KnowledgeDoc | None:
    """The copy of this very file, if it was added before (same name, folder and size)."""
    return session.scalars(
        select(KnowledgeDoc).where(
            KnowledgeDoc.name == name,
            KnowledgeDoc.origin == origin,
            KnowledgeDoc.size_bytes == size_bytes,
        )
    ).first()


def find_by_hash(session: Session, content_hash: str) -> KnowledgeDoc | None:
    """An exact copy already in the library (the same SHA-256)."""
    return session.scalars(
        select(KnowledgeDoc).where(KnowledgeDoc.content_hash == content_hash).limit(1)
    ).first()


def next_waiting(session: Session) -> KnowledgeDoc | None:
    return session.scalars(
        select(KnowledgeDoc)
        .where(KnowledgeDoc.status.in_(("waiting", "reading")))
        .order_by(KnowledgeDoc.created_at, KnowledgeDoc.id)
        .limit(1)
    ).first()


def count_by_status(session: Session, statuses: Sequence[str]) -> int:
    return int(
        session.scalar(
            select(func.count()).select_from(KnowledgeDoc).where(KnowledgeDoc.status.in_(statuses))
        )
        or 0
    )


def add(session: Session, doc: KnowledgeDoc) -> None:
    session.add(doc)
    session.flush()


def delete(session: Session, doc: KnowledgeDoc) -> None:
    """The document and, in the same step, its passages and their index rows (R8)."""
    session.execute(delete_(KnowledgePassage).where(KnowledgePassage.doc_id == doc.id))
    session.delete(doc)
    session.flush()


def replace_passages(session: Session, doc_id: str, pieces: list[Piece]) -> None:
    """A document's passages, instead of any it had (the index follows through triggers)."""
    session.execute(delete_(KnowledgePassage).where(KnowledgePassage.doc_id == doc_id))
    session.add_all(
        KnowledgePassage(doc_id=doc_id, seq=p.seq, page=p.page, place=p.place, text=p.text)
        for p in pieces
    )
    session.flush()


def search_passages(session: Session, match: str, limit: int) -> list[Hit]:
    """The passages the keyword index ranks best for an FTS5 query, best first."""
    rows = session.execute(
        text(
            "SELECT p.id, p.doc_id, p.seq, p.page, p.place, p.text, bm25(knowledge_search) AS score"
            " FROM knowledge_search JOIN knowledge_passages p ON p.id = knowledge_search.rowid"
            " WHERE knowledge_search MATCH :match ORDER BY score LIMIT :limit"
        ),
        {"match": match, "limit": limit},
    ).all()
    return [Hit(r[0], r[1], r[2], r[3], r[4], r[5], float(r[6])) for r in rows]


def docs_without_passages(session: Session) -> Sequence[KnowledgeDoc]:
    """Readable documents that have no passages yet (read before passages existed)."""
    has = select(KnowledgePassage.doc_id).distinct()
    return session.scalars(
        select(KnowledgeDoc).where(
            KnowledgeDoc.status == "ready", KnowledgeDoc.text != "", KnowledgeDoc.id.not_in(has)
        )
    ).all()


def collections(session: Session) -> list[tuple[str, int, int]]:
    """(collection, documents, ready) for every collection, by name."""
    ready = func.sum(case((KnowledgeDoc.status == "ready", 1), else_=0))
    rows = session.execute(
        select(KnowledgeDoc.collection, func.count(), ready)
        .group_by(KnowledgeDoc.collection)
        .order_by(KnowledgeDoc.collection)
    ).all()
    return [(c, int(n), int(r or 0)) for c, n, r in rows]


def scopes(session: Session) -> dict[str, bool]:
    return {s.collection: s.auto_use for s in session.scalars(select(KnowledgeScope))}


def collection_summaries(session: Session) -> dict[str, str]:
    return {s.collection: s.summary for s in session.scalars(select(KnowledgeCollectionSummary))}


def set_scope(session: Session, collection: str, auto_use: bool) -> None:
    row = session.get(KnowledgeScope, collection)
    if auto_use:
        if row is not None:
            session.delete(row)
    elif row is None:
        session.add(KnowledgeScope(collection=collection, auto_use=False))
    session.flush()


def stage_counts(session: Session) -> dict[str, int]:
    """Files at each stage (F10)."""
    gist = KnowledgeDoc.gist.is_not(None)
    full = KnowledgeDoc.overview.is_not(None)
    row = session.execute(
        select(
            func.count(),
            func.sum(case((KnowledgeDoc.status == "waiting", 1), else_=0)),
            func.sum(case((KnowledgeDoc.status == "reading", 1), else_=0)),
            func.sum(case((KnowledgeDoc.status == "ready", 1), else_=0)),
            func.sum(case(((KnowledgeDoc.status == "ready") & gist & ~full, 1), else_=0)),
            func.sum(case(((KnowledgeDoc.status == "ready") & full, 1), else_=0)),
            func.sum(case((KnowledgeDoc.status == "failed", 1), else_=0)),
        )
    ).one()
    keys = ("total", "waiting", "reading", "ready", "summarised", "read_in_full", "failed")
    return {k: int(v or 0) for k, v in zip(keys, row, strict=True)}


def docs_of_format_before(session: Session, text_format: int, limit: int) -> Sequence[KnowledgeDoc]:
    return session.scalars(
        select(KnowledgeDoc).where(KnowledgeDoc.text_format < text_format).limit(limit)
    ).all()
