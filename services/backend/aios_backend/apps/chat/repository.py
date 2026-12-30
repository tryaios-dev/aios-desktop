"""chats.db access for conversations, messages and provider moves."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete as delete_
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db import lookups, outbox
from db.models import (
    ChatFile,
    Conversation,
    Document,
    DocumentVersion,
    EvidenceOutbox,
    KnowledgeCheck,
    KnowledgeDoc,
    KnowledgePassage,
    LinkedModelPrice,
    LinkedResource,
    MaskingPart,
    MaskingRecord,
    MaskingValue,
    Message,
    MessageFile,
    MessageSource,
    Project,
    ProviderMove,
    SavedResult,
    Skill,
    Summary,
    WebSearch,
)

record_event = outbox.record


def get_project(session: Session, project_id: str) -> Project | None:
    return session.get(Project, project_id)


def get_conversation(session: Session, conversation_id: str) -> Conversation | None:
    return session.get(Conversation, conversation_id)


def conversations(session: Session, project_id: str) -> Sequence[Conversation]:
    stmt = select(Conversation).where(Conversation.project_id == project_id)
    return session.scalars(stmt.order_by(Conversation.updated_at.desc())).all()


def moves(session: Session, conversation_ids: Sequence[str]) -> Sequence[ProviderMove]:
    if not conversation_ids:
        return []
    stmt = select(ProviderMove).where(ProviderMove.conversation_id.in_(conversation_ids))
    return session.scalars(stmt.order_by(ProviderMove.id)).all()


def messages(session: Session, conversation_id: str) -> Sequence[Message]:
    stmt = select(Message).where(Message.conversation_id == conversation_id)
    return session.scalars(stmt.order_by(Message.position)).all()


def knowledge_docs(session: Session, ids: Sequence[str]) -> list[KnowledgeDoc]:
    """The chosen documents, in the order chosen; missing ids are left out."""
    if not ids:
        return []
    found = {d.id: d for d in session.scalars(select(KnowledgeDoc).where(KnowledgeDoc.id.in_(ids)))}
    return [found[i] for i in ids if i in found]


SourceRow = tuple[MessageSource, str, datetime | None, datetime | None, str]


def sources(session: Session, message_ids: Sequence[str]) -> dict[str, list[SourceRow]]:
    """The sources saved with each answer (whole-library spec R5), with each file's name, its own
    date, its file date and its kind ("Saved result" names a saved result, v1.1 F21)."""
    if not message_ids:
        return {}
    rows = session.execute(
        select(
            MessageSource,
            KnowledgeDoc.name,
            KnowledgeDoc.doc_date,
            KnowledgeDoc.file_date,
            KnowledgeDoc.kind,
        )
        .join(KnowledgeDoc, KnowledgeDoc.id == MessageSource.doc_id)
        .where(MessageSource.message_id.in_(message_ids))
        .order_by(MessageSource.message_id, MessageSource.n)
    ).all()
    out: dict[str, list[SourceRow]] = {}
    for source, name, doc_date, file_date, kind in rows:
        out.setdefault(source.message_id, []).append((source, name, doc_date, file_date, kind))
    return out


def saved_conversations(
    session: Session, conversation_ids: Sequence[str]
) -> dict[str, SavedResult]:
    """The saved result of each conversation that has one (My secure knowledge v1.1, F22)."""
    if not conversation_ids:
        return {}
    rows = session.scalars(
        select(SavedResult).where(
            SavedResult.conversation_id.in_(conversation_ids), SavedResult.kind == "conversation"
        )
    ).all()
    return {r.conversation_id: r for r in rows if r.conversation_id is not None}


def saved_answers(session: Session, message_ids: Sequence[str]) -> dict[str, str]:
    """message id -> the saved result of that one answer (F19)."""
    if not message_ids:
        return {}
    rows = session.execute(
        select(SavedResult.message_id, SavedResult.doc_id).where(
            SavedResult.message_id.in_(message_ids), SavedResult.kind == "answer"
        )
    ).all()
    return {m: d for m, d in rows if m is not None}


def complete_counts(session: Session, conversation_ids: Sequence[str]) -> dict[str, int]:
    if not conversation_ids:
        return {}
    rows = session.execute(
        select(Message.conversation_id, func.count())
        .where(Message.conversation_id.in_(conversation_ids), Message.status == "complete")
        .group_by(Message.conversation_id)
    ).all()
    return {c: int(n) for c, n in rows}


def chat_files(session: Session, conversation_id: str, ids: Sequence[str]) -> list[ChatFile]:
    """The files of this conversation a question is asked with, in the order given. A file of
    another conversation, or one removed, is left out (B10, R9)."""
    if not ids:
        return []
    found = {
        f.id: f
        for f in session.scalars(
            select(ChatFile).where(
                ChatFile.id.in_(ids), ChatFile.conversation_id == conversation_id
            )
        )
    }
    return [found[i] for i in dict.fromkeys(ids) if i in found]


def message_files(session: Session, message_ids: Sequence[str]) -> dict[str, list[MessageFile]]:
    """The files each question was asked with (F7), in the order they were given."""
    if not message_ids:
        return {}
    rows = session.scalars(
        select(MessageFile).where(MessageFile.message_id.in_(message_ids)).order_by(MessageFile.id)
    )
    out: dict[str, list[MessageFile]] = {}
    for row in rows:
        out.setdefault(row.message_id, []).append(row)
    return out


def set_message_files(session: Session, message_id: str, rows: Sequence[MessageFile]) -> None:
    """The files a question was asked with, replaced (Ask again reads them again, F9)."""
    session.execute(delete_(MessageFile).where(MessageFile.message_id == message_id))
    session.add_all(rows)


def clear_sources(session: Session, message_id: str) -> None:
    """An answer asked again gets its sources again."""
    session.execute(delete_(MessageSource).where(MessageSource.message_id == message_id))


def enabled_skill_instructions(session: Session) -> list[str]:
    """What each skill that is on asks of the AI, oldest skill first."""
    stmt = select(Skill.instruction).where(Skill.enabled.is_(True)).order_by(Skill.created_at)
    return list(session.scalars(stmt))


def latest_summary(session: Session, conversation_id: str) -> Summary | None:
    """The newest summary of a conversation (M-07); None while it fits the model's context."""
    return session.scalars(
        select(Summary)
        .where(Summary.conversation_id == conversation_id)
        .order_by(Summary.created_at.desc())
        .limit(1)
    ).first()


def next_position(session: Session, conversation_id: str) -> int:
    stmt = select(func.max(Message.position)).where(Message.conversation_id == conversation_id)
    current = session.scalar(stmt)
    return 0 if current is None else int(current) + 1


def evidence_seqs(session: Session, outbox_ids: Sequence[int]) -> dict[int, int | None]:
    if not outbox_ids:
        return {}
    stmt = select(EvidenceOutbox.id, EvidenceOutbox.seq).where(EvidenceOutbox.id.in_(outbox_ids))
    return {row_id: seq for row_id, seq in session.execute(stmt)}


def add(session: Session, *rows: object) -> None:
    session.add_all(rows)
    session.flush()


def delete(session: Session, row: object) -> None:
    session.delete(row)
    session.flush()


default_model_id = lookups.default_model_id
masking_rules = lookups.masking_rules


def linked_resource(session: Session, resource_id: str) -> LinkedResource | None:
    return session.get(LinkedResource, resource_id)


def model_tokens(
    session: Session, model_ids: list[str], since: datetime
) -> dict[str, tuple[int, int]]:
    """Tokens each of a linked resource's models read and wrote since ``since``."""
    query = (
        select(
            Message.model_id,
            func.coalesce(func.sum(Message.prompt_tokens), 0),
            func.coalesce(func.sum(Message.completion_tokens), 0),
        )
        .where(
            Message.provider == "resource",
            Message.model_id.in_(model_ids),
            Message.role == "assistant",
            Message.created_at >= since,
        )
        .group_by(Message.model_id)
    )
    return {str(m): (int(i), int(o)) for m, i, o in session.execute(query).all()}


def model_prices(
    session: Session, model_ids: list[str]
) -> dict[str, tuple[float | None, float | None]]:
    rows = session.scalars(
        select(LinkedModelPrice).where(LinkedModelPrice.model_id.in_(model_ids))
    ).all()
    return {r.model_id: (r.price_in, r.price_out) for r in rows}


# ------------------------------------------------------------------ prompt masking
def masking_values(session: Session, conversation_id: str) -> list[MaskingValue]:
    return list(
        session.scalars(
            select(MaskingValue)
            .where(MaskingValue.conversation_id == conversation_id)
            .order_by(MaskingValue.created_at, MaskingValue.id)
        )
    )


def add_masking_value(session: Session, row: MaskingValue) -> None:
    session.add(row)


def masking_record(session: Session, message_id: str) -> MaskingRecord | None:
    return session.get(MaskingRecord, message_id)


def put_masking_record(session: Session, row: MaskingRecord) -> None:
    session.merge(row)


def masking_records(session: Session, message_ids: list[str]) -> list[MaskingRecord]:
    if not message_ids:
        return []
    return list(
        session.scalars(select(MaskingRecord).where(MaskingRecord.message_id.in_(message_ids)))
    )


def masking_parts(session: Session, message_ids: list[str]) -> list[MaskingPart]:
    """The parts of documents and files as a linked model received them, in order."""
    if not message_ids:
        return []
    return list(
        session.scalars(
            select(MaskingPart)
            .where(MaskingPart.message_id.in_(message_ids))
            .order_by(MaskingPart.message_id, MaskingPart.n)
        )
    )


def set_masking_parts(session: Session, message_id: str, rows: list[MaskingPart]) -> None:
    session.execute(delete_(MaskingPart).where(MaskingPart.message_id == message_id))
    session.add_all(rows)
    session.flush()


def passage_sizes(session: Session, doc_ids: list[str]) -> list[tuple[int, int]]:
    """(passage id, characters) of these documents, in reading order, document by document."""
    rows = session.execute(
        select(KnowledgePassage.id, func.length(KnowledgePassage.text), KnowledgePassage.doc_id)
        .where(KnowledgePassage.doc_id.in_(doc_ids))
        .order_by(KnowledgePassage.seq)
    ).all()
    order = {doc_id: n for n, doc_id in enumerate(doc_ids)}
    return [(int(i), int(size)) for i, size, _ in sorted(rows, key=lambda r: order[r[2]])]


def passages_there(session: Session, ids: list[int]) -> set[int]:
    return set(session.scalars(select(KnowledgePassage.id).where(KnowledgePassage.id.in_(ids))))


def searches_since(session: Session, service: str, since: datetime) -> int:
    """Searches sent to a web search service since ``since``: what its monthly limit counts."""
    query = select(func.count()).select_from(WebSearch).where(WebSearch.service == service)
    return int(session.execute(query.where(WebSearch.created_at >= since)).scalar_one())


def web_searches(session: Session, ids: Sequence[str]) -> Sequence[WebSearch]:
    if not ids:
        return []
    return session.scalars(select(WebSearch).where(WebSearch.id.in_(ids))).all()


def message_searches(session: Session, message_ids: Sequence[str]) -> Sequence[WebSearch]:
    """The searches each answer used, oldest first."""
    if not message_ids:
        return []
    stmt = select(WebSearch).where(WebSearch.message_id.in_(message_ids))
    return session.scalars(stmt.order_by(WebSearch.created_at, WebSearch.id)).all()


def web_search_allowed(session: Session) -> bool:
    """Web search for the whole app (Settings, R1)."""
    return lookups.setting_flag(session, "allow_web_search")


def checks(session: Session, conversation_id: str) -> Sequence[KnowledgeCheck]:
    return session.scalars(
        select(KnowledgeCheck)
        .where(KnowledgeCheck.conversation_id == conversation_id)
        .order_by(KnowledgeCheck.created_at)
    ).all()


def get_check(session: Session, check_id: str) -> KnowledgeCheck | None:
    return session.get(KnowledgeCheck, check_id)


def doc_names(
    session: Session, ids: Sequence[str]
) -> dict[str, tuple[str, datetime | None, datetime | None]]:
    """(name, its own date, file date) of each document still in the library."""
    if not ids:
        return {}
    rows = session.execute(
        select(
            KnowledgeDoc.id, KnowledgeDoc.name, KnowledgeDoc.doc_date, KnowledgeDoc.file_date
        ).where(KnowledgeDoc.id.in_(ids))
    )
    return {doc_id: (name, doc_date, file_date) for doc_id, name, doc_date, file_date in rows}


# ------------------------------------------------------------------ Documents as output v1.0
def message(session: Session, message_id: str) -> Message | None:
    return session.get(Message, message_id)


def documents(session: Session, conversation_id: str) -> Sequence[Document]:
    """A conversation's documents, oldest first (C17: a change goes to the newest)."""
    return session.scalars(
        select(Document)
        .where(Document.conversation_id == conversation_id)
        .order_by(Document.created_at, Document.id)
    ).all()


def document_version(session: Session, document_id: str, number: int) -> DocumentVersion | None:
    return session.scalars(
        select(DocumentVersion).where(
            DocumentVersion.document_id == document_id, DocumentVersion.number == number
        )
    ).first()


def document_versions(session: Session, document_id: str) -> Sequence[DocumentVersion]:
    return session.scalars(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document_id)
        .order_by(DocumentVersion.number)
    ).all()


def documents_for_messages(session: Session, message_ids: Sequence[str]) -> dict[str, str]:
    """The document whose card each message shows (F6)."""
    if not message_ids:
        return {}
    rows = session.execute(
        select(Document.message_id, Document.id).where(Document.message_id.in_(message_ids))
    ).all()
    return {mid: did for mid, did in rows if mid is not None}
