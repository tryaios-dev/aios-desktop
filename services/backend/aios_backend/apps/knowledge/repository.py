"""chats.db access for My secure knowledge."""

from collections.abc import Sequence

from sqlalchemy import case, func, select, text
from sqlalchemy import delete as delete_
from sqlalchemy.orm import Session

from aios_backend.apps.knowledge.passages import Hit, Piece
from db import outbox
from db.models import (
    Conversation,
    KnowledgeCollectionSummary,
    KnowledgeDoc,
    KnowledgePassage,
    KnowledgeScope,
    Message,
    MessageSource,
    Project,
    SavedResult,
    SavedResultSource,
    WebSearch,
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


def _put_scope(session: Session, collection: str, auto_use: bool, level: str | None) -> None:
    """A row that says nothing (used by Auto, SECRET) is not kept: no row means just that."""
    row = session.get(KnowledgeScope, collection)
    if auto_use and level is None:
        if row is not None:
            session.delete(row)
    elif row is None:
        session.add(KnowledgeScope(collection=collection, auto_use=auto_use, level=level))
    else:
        row.auto_use = auto_use
        row.level = level
    session.flush()


def set_scope(session: Session, collection: str, auto_use: bool) -> None:
    row = session.get(KnowledgeScope, collection)
    _put_scope(session, collection, auto_use, row.level if row is not None else None)


def set_collection_level(session: Session, collection: str, level: str | None) -> None:
    """A collection's level (Security levels B3); None is SECRET."""
    row = session.get(KnowledgeScope, collection)
    _put_scope(session, collection, row.auto_use if row is not None else True, level)


def collection_docs(session: Session, collection: str) -> Sequence[KnowledgeDoc]:
    return session.scalars(select(KnowledgeDoc).where(KnowledgeDoc.collection == collection)).all()


def count_in(session: Session, collection: str) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(KnowledgeDoc)
            .where(KnowledgeDoc.collection == collection)
        )
        or 0
    )


def drop_collection_summary(session: Session, collection: str) -> None:
    """Written again in the background, from the documents it may hold (Security levels B15)."""
    session.execute(
        delete_(KnowledgeCollectionSummary).where(
            KnowledgeCollectionSummary.collection == collection
        )
    )


def saved_made_from(session: Session, doc_ids: Sequence[str]) -> Sequence[KnowledgeDoc]:
    """The saved results that name any of these documents as a source (Security levels B10)."""
    if not doc_ids:
        return []
    saved_ids = select(SavedResultSource.saved_id).where(SavedResultSource.doc_id.in_(doc_ids))
    return session.scalars(select(KnowledgeDoc).where(KnowledgeDoc.id.in_(saved_ids))).all()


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


# ------------------------------------------------------------------ saved results (v1.1)
def conversation(session: Session, conversation_id: str) -> Conversation | None:
    return session.get(Conversation, conversation_id)


def project_name(session: Session, project_id: str | None) -> str:
    project = session.get(Project, project_id) if project_id else None
    return project.name if project is not None else ""


def messages(session: Session, conversation_id: str) -> Sequence[Message]:
    return session.scalars(
        select(Message).where(Message.conversation_id == conversation_id).order_by(Message.position)
    ).all()


def complete_count(session: Session, conversation_id: str) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(Message)
            .where(Message.conversation_id == conversation_id, Message.status == "complete")
        )
        or 0
    )


def answer_sources(
    session: Session, message_ids: Sequence[str]
) -> list[tuple[MessageSource, str, str | None]]:
    """The passages the answers were written from, with each file's name and group, in order."""
    if not message_ids:
        return []
    rows = session.execute(
        select(MessageSource, KnowledgeDoc.name, KnowledgeDoc.group_key)
        .join(KnowledgeDoc, KnowledgeDoc.id == MessageSource.doc_id)
        .where(MessageSource.message_id.in_(message_ids))
        .order_by(MessageSource.message_id, MessageSource.n)
    ).all()
    return [(s, name, group) for s, name, group in rows]


def web_searches(session: Session, message_ids: Sequence[str]) -> Sequence[WebSearch]:
    if not message_ids:
        return []
    return session.scalars(
        select(WebSearch)
        .where(WebSearch.message_id.in_(message_ids))
        .order_by(WebSearch.created_at, WebSearch.id)
    ).all()


def saved_result(session: Session, doc_id: str) -> SavedResult | None:
    return session.get(SavedResult, doc_id)


def saved_for_conversation(session: Session, conversation_id: str) -> SavedResult | None:
    """The one saved result of a conversation (B21: Update keeps one)."""
    return session.scalars(
        select(SavedResult).where(
            SavedResult.conversation_id == conversation_id, SavedResult.kind == "conversation"
        )
    ).first()


def saved_for_answer(session: Session, message_id: str) -> SavedResult | None:
    return session.scalars(
        select(SavedResult).where(
            SavedResult.message_id == message_id, SavedResult.kind == "answer"
        )
    ).first()


def saved_sources(session: Session, saved_id: str) -> Sequence[SavedResultSource]:
    return session.scalars(
        select(SavedResultSource)
        .where(SavedResultSource.saved_id == saved_id)
        .order_by(SavedResultSource.id)
    ).all()


def replace_saved_sources(session: Session, saved_id: str, rows: list[SavedResultSource]) -> None:
    session.execute(delete_(SavedResultSource).where(SavedResultSource.saved_id == saved_id))
    session.add_all(rows)
    session.flush()


def saved_links(session: Session, doc_id: str) -> int:
    """How many saved results name this document as a source (C16)."""
    return int(
        session.scalar(
            select(func.count(func.distinct(SavedResultSource.saved_id))).where(
                SavedResultSource.doc_id == doc_id
            )
        )
        or 0
    )


def saved_by_doc(session: Session) -> dict[str, SavedResult]:
    """Every saved result, by its document (the library list, F20)."""
    return {r.doc_id: r for r in session.scalars(select(SavedResult))}


def newest_in_group(session: Session, group_key: str) -> KnowledgeDoc | None:
    """The newest ready document of a group of copies and versions (C17)."""
    return session.scalars(
        select(KnowledgeDoc)
        .where(KnowledgeDoc.group_key == group_key, KnowledgeDoc.status == "ready")
        .order_by(
            func.coalesce(
                KnowledgeDoc.doc_date, KnowledgeDoc.file_date, KnowledgeDoc.created_at
            ).desc()
        )
        .limit(1)
    ).first()
