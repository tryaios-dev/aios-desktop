"""chats.db access for the devices app."""

import json
from collections.abc import Iterable, Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from aios_backend.apps.devices.models import Device, DeviceGrant, DeviceRequest, PhoneAccess
from db import outbox
from db.models import Conversation, DrawnCollection, KnowledgeDoc, Message, Project

record_event = outbox.record


def access(session: Session) -> PhoneAccess:
    row = session.get(PhoneAccess, 1)
    if row is None:
        row = PhoneAccess(id=1, enabled=False, locked=False, remote=False, firewall=None)
        session.add(row)
        session.flush()
    return row


def devices(session: Session) -> Sequence[Device]:
    return session.scalars(select(Device).order_by(Device.paired_at)).all()


def device(session: Session, device_id: str) -> Device | None:
    return session.get(Device, device_id)


def device_ids(session: Session) -> list[str]:
    return list(session.scalars(select(Device.id)))


def add_device(session: Session, row: Device) -> None:
    session.add(row)
    session.flush()


def delete_device(session: Session, row: Device) -> None:
    session.execute(delete(DeviceGrant).where(DeviceGrant.device_id == row.id))
    session.execute(delete(DeviceRequest).where(DeviceRequest.device_id == row.id))
    session.delete(row)
    session.flush()


def grants(session: Session, device_id: str) -> tuple[list[str], list[str]]:
    rows = session.execute(
        select(DeviceGrant.kind, DeviceGrant.value)
        .where(DeviceGrant.device_id == device_id)
        .order_by(DeviceGrant.id)
    ).all()
    return [v for k, v in rows if k == "project"], [v for k, v in rows if k == "collection"]


def set_grants(
    session: Session, device_id: str, projects: Iterable[str], collections: Iterable[str]
) -> None:
    session.execute(delete(DeviceGrant).where(DeviceGrant.device_id == device_id))
    for kind, values in (("project", projects), ("collection", collections)):
        for value in dict.fromkeys(values):  # keeps order, drops repeats
            session.add(DeviceGrant(device_id=device_id, kind=kind, value=value))
    session.flush()


def existing_projects(session: Session, ids: Iterable[str]) -> set[str]:
    wanted = set(ids)
    if not wanted:
        return set()
    return set(session.scalars(select(Project.id).where(Project.id.in_(wanted))))


def existing_collections(session: Session, names: Iterable[str]) -> set[str]:
    wanted = set(names)
    if not wanted:
        return set()
    found = session.scalars(
        select(KnowledgeDoc.collection).where(KnowledgeDoc.collection.in_(wanted)).distinct()
    )
    return set(found)


def conversation_project(session: Session, conversation_id: str) -> str | None:
    return session.scalar(select(Conversation.project_id).where(Conversation.id == conversation_id))


def held_back(session: Session, conversation_ids: Iterable[str], allowed: set[str]) -> set[str]:
    """Conversations a phone may not see (MOB-KNOW-06): one answer or document drawn from a
    collection it may not use, or from one that cannot be told, keeps the whole conversation out.
    An answer marked as written from My secure knowledge with no recorded collection counts as
    unknown too, so a path that forgot to record can only hide, never show."""
    ids = set(conversation_ids)
    if not ids:
        return set()
    out: set[str] = set()
    known: dict[str, set[str]] = {}
    for conv_id, message_id, collection in session.execute(
        select(
            DrawnCollection.conversation_id, DrawnCollection.message_id, DrawnCollection.collection
        ).where(DrawnCollection.conversation_id.in_(ids))
    ).all():
        known.setdefault(message_id, set()).add(collection)
        if collection not in allowed:
            out.add(conv_id)
    for conv_id, message_id, knowledge in session.execute(
        select(Message.conversation_id, Message.id, Message.knowledge).where(
            Message.conversation_id.in_(ids - out), Message.knowledge.is_not(None)
        )
    ).all():
        if message_id not in known and knowledge is not None and _used(knowledge):
            out.add(conv_id)
    return out


def _used(raw: str) -> bool:
    try:
        meta = json.loads(raw)
    except ValueError:
        return True  # cannot be read: treated as written from documents
    return isinstance(meta, dict) and bool(meta.get("used"))


def request_seen(session: Session, request_id: str) -> DeviceRequest | None:
    return session.get(DeviceRequest, request_id)


def add_request(session: Session, row: DeviceRequest) -> None:
    session.add(row)
    session.flush()
