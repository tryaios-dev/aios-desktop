"""HTTP endpoints for My secure knowledge. Thin: validate, call the service."""

from fastapi import APIRouter, Request, Response, status

from aios_backend.apps.knowledge import finds, saved, service
from aios_backend.apps.knowledge.queue import ReadingQueue
from aios_backend.apps.knowledge.schemas import (
    AddFilesIn,
    AddFolderIn,
    CollectionLevelIn,
    CollectionOut,
    CollectionScopeIn,
    CorrectionIn,
    DocLevelIn,
    DocTextOut,
    FolderPreviewOut,
    KnowledgeDocOut,
    LevelsOut,
    LibraryProgressOut,
    LinkedDocIn,
    PrivateDetailsOut,
    SavedDraftIn,
    SavedDraftOut,
    SavedIn,
    SavedLinksOut,
    SavedPatchIn,
    SavedResultOut,
    SearchModelOut,
)
from aios_backend.runtime import GenerationsDep
from db.session import DbSession

router = APIRouter(tags=["knowledge"])


def _queue(request: Request) -> ReadingQueue | None:
    """The background queue (backend.exe); None in tests and development: files are read as they
    are added."""
    queue: ReadingQueue | None = getattr(request.app.state, "knowledge_queue", None)
    return queue


def _woken(queue: ReadingQueue | None) -> None:
    if queue is not None:
        queue.wake()


def _check_details(request: Request, session: DbSession) -> None:
    """Private details are found in the background (backend.exe); without its thread (tests,
    development) at once, for the documents whose level lets them go to a linked model."""
    check: finds.DetailsCheck | None = getattr(request.app.state, "details_check", None)
    if check is None:
        finds.check_now(session)
    else:
        session.commit()
        check.wake()


@router.get("/knowledge", summary="Documents in My secure knowledge, newest first")
def list_docs(session: DbSession) -> list[KnowledgeDocOut]:
    return service.list_docs(session)


@router.get("/knowledge/progress", summary="How many files are at each stage (one bar)")
def progress(session: DbSession) -> LibraryProgressOut:
    return service.progress(session)


@router.get("/knowledge/search-model", summary="The search model and the meaning index")
def search_model(session: DbSession, request: Request) -> SearchModelOut:
    return service.search_model(session, getattr(request.app.state, "search_model", None))


@router.post(
    "/knowledge/search-model/download",
    summary="Download the pinned search model (about 124 MB) through the network door",
)
def download_search_model(session: DbSession, request: Request) -> SearchModelOut:
    return service.download_search_model(session, getattr(request.app.state, "search_model", None))


@router.get("/knowledge/collections", summary="Collections, and whether Auto may use each")
def collections(session: DbSession) -> list[CollectionOut]:
    return service.collections(session)


@router.put(
    "/knowledge/collections/auto",
    summary="Leave a collection out of automatic use, or use it again",
)
def set_auto_use(body: CollectionScopeIn, session: DbSession) -> list[CollectionOut]:
    return service.set_auto_use(session, body.name, body.auto_use)


@router.get("/knowledge/levels", summary="The five security levels, and which can be chosen")
def security_levels() -> LevelsOut:
    return service.levels_out()


@router.put(
    "/knowledge/collections/level",
    summary="Set a collection's security level; lowering needs the window's confirmation",
)
def set_collection_level(
    body: CollectionLevelIn, session: DbSession, request: Request
) -> list[CollectionOut]:
    service.set_collection_level(session, body.name, body.level, body.confirmed, body.remove_own)
    _check_details(request, session)
    return service.collections(session)


@router.put(
    "/knowledge/documents/{doc_id}/level",
    summary="Raise one document above its collection, or put it back (null)",
)
def set_doc_level(
    doc_id: str, body: DocLevelIn, session: DbSession, request: Request
) -> KnowledgeDocOut:
    out = service.set_doc_level(session, doc_id, body.level, body.confirmed)
    _check_details(request, session)
    return out


@router.post("/knowledge", summary="Copy files in to be read; originals are never changed")
def add_files(body: AddFilesIn, session: DbSession, request: Request) -> list[KnowledgeDocOut]:
    queue = _queue(request)
    out = service.add_files(session, body.paths, body.collection, read_now=queue is None)
    _woken(queue)
    _check_details(request, session)
    return out


@router.post("/knowledge/folder/preview", summary="What adding a folder would copy; adds nothing")
def preview_folder(body: AddFolderIn, session: DbSession) -> FolderPreviewOut:
    return service.preview_folder(session, body.path)


@router.post("/knowledge/folder", summary="Copy the files of a folder in, as one collection")
def add_folder(body: AddFolderIn, session: DbSession, request: Request) -> list[KnowledgeDocOut]:
    queue = _queue(request)
    out = service.add_folder(session, body.path, read_now=queue is None)
    _woken(queue)
    _check_details(request, session)
    return out


@router.post("/knowledge/{doc_id}/retry", summary="Read a document again from its encrypted copy")
def retry(doc_id: str, session: DbSession, request: Request) -> KnowledgeDocOut:
    queue = _queue(request)
    out = service.retry(session, doc_id, read_now=queue is None)
    session.commit()
    _woken(queue)
    _check_details(request, session)
    return out


@router.get("/knowledge/{doc_id}/text", summary="The text AIOS read from a document")
def doc_text(doc_id: str, session: DbSession) -> DocTextOut:
    return service.doc_text(session, doc_id)


@router.get("/knowledge/{doc_id}/private", summary="The private details AIOS found in a document")
def private_details(doc_id: str, session: DbSession) -> PrivateDetailsOut:
    return finds.details(session, doc_id)


@router.put(
    "/knowledge/{doc_id}/private",
    summary="Hide a value AIOS missed in a document, or unhide a wrong find",
)
def correct_private(doc_id: str, body: CorrectionIn, session: DbSession) -> PrivateDetailsOut:
    return finds.correct(session, doc_id, body.value, body.hidden)


@router.put(
    "/knowledge/{doc_id}/linked",
    summary="Release a held-back document, or keep a document on this computer",
)
def set_linked(doc_id: str, body: LinkedDocIn, session: DbSession) -> KnowledgeDocOut:
    return service.set_linked(session, doc_id, body.released, body.kept)


@router.delete(
    "/knowledge/{doc_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove the encrypted copy; the original file is not touched",
)
def remove(doc_id: str, session: DbSession) -> Response:
    service.remove(session, doc_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ Save to my knowledge (v1.1)
@router.post(
    "/knowledge/saved/draft",
    summary="What the save window shows; the local AI writes the summary. Stores nothing",
)
def saved_draft(
    body: SavedDraftIn, session: DbSession, request: Request, generations: GenerationsDep
) -> SavedDraftOut:
    answers = getattr(request.app.state, "answers", None)
    busy = generations.busy()
    with generations.first():  # the person waits for this summary: the background gives way
        return saved.draft(session, answers, busy, body.conversation_id, body.message_id)


@router.post("/knowledge/saved", summary="Save a conversation or an answer, or update the save")
def save_result(body: SavedIn, session: DbSession) -> SavedResultOut:
    return saved.save(session, body)


@router.get(
    "/knowledge/saved/{doc_id}", summary="A saved result: where it came from and its sources"
)
def saved_result(doc_id: str, session: DbSession) -> SavedResultOut:
    return saved.get(session, doc_id)


@router.patch("/knowledge/saved/{doc_id}", summary="Edit a saved result's title or summary")
def edit_saved(doc_id: str, body: SavedPatchIn, session: DbSession) -> SavedResultOut:
    return saved.edit(session, doc_id, body)


@router.get(
    "/knowledge/{doc_id}/saved-links",
    summary="How many saved results name a document as a source (asked before removing it)",
)
def saved_links(doc_id: str, session: DbSession) -> SavedLinksOut:
    return SavedLinksOut(saved_results=saved.links(session, doc_id))
