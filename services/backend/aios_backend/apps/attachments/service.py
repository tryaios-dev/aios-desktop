"""Files in a conversation v1.0: add, read, list, remove and keep the files of a conversation.

A file is read on this computer by the library's own reader (R1, R13) and only the text AIOS read
is kept, in chats.db with the conversation (R8). Adding returns at once; the text is read
outside the request (B6). Nothing here ever reads My secure knowledge (R4). Activity records
IDs, kinds, sizes and counts, never a name or any text (R12).
"""

import hashlib
import uuid
from pathlib import Path

from sqlalchemy.orm import Session

from aios_backend import linked_config
from aios_backend.apps.attachments import repository as repo
from aios_backend.apps.attachments.schemas import (
    AddChatFilesOut,
    ChatFileOut,
    KeepPathOut,
    RefusedFileOut,
)
from aios_backend.errors import AppError, not_found
from aios_backend.library import door, reader
from aios_common.logging import get_logger, log_event
from db.models import ChatFile, Conversation
from db.session import Database

log = get_logger("files")

READING, READY, FAILED = "reading", "ready", "failed"
MAX_FILES = 10  # files in use at once in a conversation (Build details)

# The reasons a file is not added (C3, C4), in one sentence each (F4).
ALREADY = "This file is already in this conversation."
TOO_MANY = "A conversation can use 10 files at once. Remove one to add another."
FOLDER = "This is a folder. Add the files that are inside it."
MISSING = "AIOS cannot find this file on this computer."
MOVED = "AIOS cannot find this file any more. Add it in My secure knowledge."


def kind_code(kind: str) -> str:
    """The kind as an evidence body value: "Web page" -> "web_page". The outbox refuses a space
    as content, so with the kind as it is shown, removing an html file failed."""
    return kind.lower().replace(" ", "_")


def out(f: ChatFile) -> ChatFileOut:
    return ChatFileOut(
        id=f.id,
        conversation_id=f.conversation_id,
        name=f.name,
        kind=f.kind,
        size_bytes=f.size_bytes,
        pages=f.pages,
        status=f.status,
        problem=f.problem,
        has_secret=f.has_secret,
        kept=f.kept_doc_id is not None,
        added_at=f.added_at,
    )


def _conversation(session: Session, conversation_id: str) -> Conversation:
    conv = repo.conversation(session, conversation_id)
    if conv is None:
        raise not_found("conversation")
    return conv


def list_files(session: Session, conversation_id: str) -> list[ChatFileOut]:
    _conversation(session, conversation_id)
    return [out(f) for f in repo.files(session, conversation_id)]


def _refusal(path: Path, size: int) -> str | None:
    """Why a file is refused before it is read, by its name and size (section 03, C4)."""
    if reader.is_key_file(path.name):
        return reader.KEY_FILE
    if size > reader.MAX_BYTES:
        return reader.FILE_TOO_LARGE
    return reader.reason_by_name(path.name, size)


def add(session: Session, conversation_id: str, paths: list[str]) -> AddChatFilesOut:
    """Add the files the person picked, dropped or pasted (F2). Each is checked by its name,
    size and content first; a refused one is reported with its reason and nothing of it is kept
    (T2). The rest are read in the background (``read_waiting``)."""
    conv = _conversation(session, conversation_id)
    added: list[ChatFile] = []
    refused: list[RefusedFileOut] = []
    in_use = repo.count(session, conversation_id)
    for raw in paths:
        path = Path(raw)
        name = path.name or raw
        if not path.is_absolute():
            raise AppError("invalid_path", 400)
        if path.is_dir():
            refused.append(RefusedFileOut(name=name, reason=FOLDER))
            continue
        if not path.is_file():
            refused.append(RefusedFileOut(name=name, reason=MISSING))
            continue
        size = path.stat().st_size
        reason = _refusal(path, size)
        if reason is not None:
            refused.append(RefusedFileOut(name=name, reason=reason))
            continue
        if in_use >= MAX_FILES:
            refused.append(RefusedFileOut(name=name, reason=TOO_MANY))
            continue
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if repo.same_content(session, conversation_id, digest) is not None or any(
            f.content_hash == digest for f in added
        ):
            refused.append(RefusedFileOut(name=name, reason=ALREADY))
            continue
        file = ChatFile(
            id=str(uuid.uuid4()),
            conversation_id=conversation_id,
            name=name[:260],
            kind=reader.kind_of(name),
            size_bytes=size,
            content_hash=digest,
            path=str(path)[:1024],
            status=READING,
        )
        repo.add(session, file)
        added.append(file)
        in_use += 1
    # R12: IDs, kind, size and counts; never a name, a path or any text. An evidence body holds
    # flat values only, so each added file is its own event; the first also counts the refused.
    bodies: list[dict[str, str | int | bool | None]] = [
        {
            "file_id": f.id,
            "kind": kind_code(f.kind),
            "size_bytes": f.size_bytes,
            "files": 1,
            "refused": len(refused) if i == 0 else 0,
        }
        for i, f in enumerate(added)
    ] or ([{"files": 0, "refused": len(refused)}] if refused else [])
    for body in bodies:
        repo.record_event(
            session,
            "file_added",
            project_id=conv.project_id,
            conversation_id=conversation_id,
            body=body,
        )
    return AddChatFilesOut(files=[out(f) for f in added], refused=refused)


def read_one(file: ChatFile) -> None:
    """Read the file's text on this computer (R1). Only the text is kept (R8): the file is read
    from where it is and nothing of it is copied. A file that changed since it was added is read
    as it is now (C17 is about later changes)."""
    try:
        data = Path(file.path).read_bytes()
    except OSError:
        file.status, file.problem = FAILED, MISSING
        return
    if len(data) > reader.MAX_BYTES:
        file.status, file.problem = FAILED, reader.FILE_TOO_LARGE
        return
    try:
        result = reader.read(file.name, data)
    except reader.Unreadable as exc:
        file.status, file.problem = FAILED, exc.reason
        return
    file.text = result.text
    file.pages = result.pages
    file.has_secret = reader.holds_secret(result.text)
    file.status, file.problem = READY, None


def _find_details(session: Session, file: ChatFile) -> None:
    """Its private details, before a linked model could be asked about it (Document masking B19).
    The file is Ready already. If this fails, it is tried again when the file would be sent."""
    try:
        door.file_finds(file)
        session.commit()
    except Exception:  # the names model could not run
        session.rollback()
        log_event(log, "file_not_checked")


def read_waiting(db: Database) -> int:
    """Read every file that is waiting, one at a time, each in its own transaction (B6)."""
    done = 0
    while True:
        with db.session() as session:
            batch = list(repo.waiting(session, limit=1))
            if not batch:
                return done
            file = batch[0]
            read_one(file)
            session.commit()
            done += 1
            if file.status == READY and linked_config.any_linked():
                _find_details(session, file)


def remove(session: Session, conversation_id: str, file_id: str) -> None:
    """Remove a file: its text goes in the same step (R9). Messages asked with it keep its name
    only (C19)."""
    file = repo.get(session, file_id)
    if file is None or file.conversation_id != conversation_id:
        raise not_found("file")
    kind, size = file.kind, file.size_bytes
    conv = _conversation(session, conversation_id)
    repo.delete(session, file)
    repo.record_event(
        session,
        "file_removed",
        project_id=conv.project_id,
        conversation_id=conversation_id,
        body={"file_id": file_id, "kind": kind_code(kind), "size_bytes": size},  # R12
    )


def keep_path(session: Session, conversation_id: str, file_id: str) -> KeepPathOut:
    """Where the file is, for Also keep in My secure knowledge (F10, B13); a file that has moved
    cannot be kept (C18)."""
    file = repo.get(session, file_id)
    if file is None or file.conversation_id != conversation_id:
        raise not_found("file")
    if file.status != READY:
        raise AppError("file_not_ready", 409)
    if not Path(file.path).is_file():
        raise AppError("file_moved", 409)
    return KeepPathOut(path=file.path)


def kept(session: Session, conversation_id: str, file_id: str, doc_id: str) -> ChatFileOut:
    file = repo.get(session, file_id)
    if file is None or file.conversation_id != conversation_id:
        raise not_found("file")
    file.kept_doc_id = doc_id
    session.flush()
    return out(file)
