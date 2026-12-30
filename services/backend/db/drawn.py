"""Record the collections an answer was written from (MOB-KNOW-06), in the caller's transaction.

Chat calls ``record`` when it stores an answer or a document card written from My secure
knowledge; the devices app reads the rows to hold back conversations a phone may not see.
"""

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.models import DrawnCollection, KnowledgeDoc


def record(session: Session, conversation_id: str, message_id: str, doc_ids: Iterable[str]) -> None:
    ids = {d for d in doc_ids if isinstance(d, str) and d}
    if not ids:
        return
    found = dict(
        session.execute(
            select(KnowledgeDoc.id, KnowledgeDoc.collection).where(KnowledgeDoc.id.in_(ids))
        ).all()
    )
    collections = set(found.values())
    if len(found) < len(ids):
        collections.add(DrawnCollection.UNKNOWN)
    have = set(
        session.scalars(
            select(DrawnCollection.collection).where(
                DrawnCollection.conversation_id == conversation_id,
                DrawnCollection.message_id == message_id,
            )
        )
    )
    for name in sorted(collections - have):
        session.add(
            DrawnCollection(conversation_id=conversation_id, message_id=message_id, collection=name)
        )
    session.flush()
