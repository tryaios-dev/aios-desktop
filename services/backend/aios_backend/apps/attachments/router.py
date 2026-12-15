"""HTTP endpoints for the files of a conversation (Files in a conversation v1.0). Thin: validate,
call the service. Reading happens after the response (B6)."""

from fastapi import APIRouter, BackgroundTasks, Response, status

from aios_backend.apps.attachments import service
from aios_backend.apps.attachments.schemas import (
    AddChatFilesIn,
    AddChatFilesOut,
    ChatFileOut,
    KeepPathOut,
    KeptIn,
)
from db.session import Db, DbSession

router = APIRouter(tags=["attachments"])


@router.get("/conversations/{conversation_id}/files", summary="The files of a conversation")
def list_files(conversation_id: str, session: DbSession) -> list[ChatFileOut]:
    return service.list_files(session, conversation_id)


@router.post(
    "/conversations/{conversation_id}/files",
    summary="Add files to a conversation; they are read on this computer in the background",
)
def add(
    conversation_id: str,
    body: AddChatFilesIn,
    session: DbSession,
    db: Db,
    background: BackgroundTasks,
) -> AddChatFilesOut:
    result = service.add(session, conversation_id, body.paths)
    if result.files:
        session.commit()  # the rows are there before the reading starts on its own session
        background.add_task(service.read_waiting, db)
    return result


@router.delete(
    "/conversations/{conversation_id}/files/{file_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a file from a conversation; its text is deleted in the same step",
)
def remove(conversation_id: str, file_id: str, session: DbSession) -> Response:
    service.remove(session, conversation_id, file_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/conversations/{conversation_id}/files/{file_id}/path",
    summary="Where a file is, for Also keep in My secure knowledge (Electron main only)",
)
def keep_path(conversation_id: str, file_id: str, session: DbSession) -> KeepPathOut:
    return service.keep_path(session, conversation_id, file_id)


@router.put(
    "/conversations/{conversation_id}/files/{file_id}/kept",
    summary="Mark a file as also kept in My secure knowledge",
)
def kept(conversation_id: str, file_id: str, body: KeptIn, session: DbSession) -> ChatFileOut:
    return service.kept(session, conversation_id, file_id, body.doc_id)
