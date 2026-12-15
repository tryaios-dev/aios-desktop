"""chats.db access for the files of a conversation. Never reads My secure knowledge (R4)."""

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db import outbox
from db.models import ChatFile, Conversation

record_event = outbox.record


def conversation(session: Session, conversation_id: str) -> Conversation | None:
    return session.get(Conversation, conversation_id)


def files(session: Session, conversation_id: str) -> Sequence[ChatFile]:
    return session.scalars(
        select(ChatFile)
        .where(ChatFile.conversation_id == conversation_id)
        .order_by(ChatFile.added_at, ChatFile.id)
    ).all()


def count(session: Session, conversation_id: str) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(ChatFile)
            .where(ChatFile.conversation_id == conversation_id)
        )
        or 0
    )


def get(session: Session, file_id: str) -> ChatFile | None:
    return session.get(ChatFile, file_id)


def same_content(session: Session, conversation_id: str, content_hash: str) -> ChatFile | None:
    return session.scalars(
        select(ChatFile).where(
            ChatFile.conversation_id == conversation_id, ChatFile.content_hash == content_hash
        )
    ).first()


def waiting(session: Session, limit: int = 20) -> Sequence[ChatFile]:
    return session.scalars(
        select(ChatFile)
        .where(ChatFile.status == "reading")
        .order_by(ChatFile.added_at)
        .limit(limit)
    ).all()


def add(session: Session, file: ChatFile) -> None:
    session.add(file)
    session.flush()


def delete(session: Session, file: ChatFile) -> None:
    session.delete(file)
    session.flush()
