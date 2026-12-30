"""My secure knowledge rules: copy files in, read them, list, retry, remove.

A file is copied into chats.db, which SQLCipher encrypts, and its text is read so a question can
be asked with it. The original is only read, never moved or changed. A file that cannot be read
stays in the list with the reason in plain words, so the person knows what happened. Events record
the kind and size only: no names, folders or content (SR-07).

Whole library (spec v1.0): adding returns at once and a background queue reads the files one by
one (B1, ``knowledge.queue``), recording each stage; without the queue (tests, development) files
are read as they are added. Files are copied 100 at a time, each hundred in its own transaction,
so folders of any size can be added. Each document gets its catalogue entry (B2) and passages
for the keyword index (B3, B4).
"""

import hashlib
import json
import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from aios_backend import retrieval
from aios_backend.apps.knowledge import finds, passages
from aios_backend.apps.knowledge import repository as repo
from aios_backend.apps.knowledge.schemas import (
    CollectionOut,
    DocTextOut,
    FolderFileOut,
    FolderPreviewOut,
    KnowledgeDocOut,
    LevelOut,
    LevelsOut,
    LibraryProgressOut,
    SavedOriginOut,
    SearchModelOut,
)
from aios_backend.errors import AppError, not_found
from aios_backend.library import catalogue, levels, meaning, reader
from aios_backend.privacy import documents
from db.models import KnowledgeDoc, SavedResult

ONE_BY_ONE = "Added one by one"
BATCH = 100  # files copied in one transaction (spec: "read 100 files at a time")
# The stages shown beside every file (spec section 02, F10). The names are fixed by the spec.
WAITING, READING, READY, FAILED = "waiting", "reading", "ready", "failed"
# 2: headings, sheets and rows kept (B3, F5). 3: no template dates as a document's own date.
# 4: each spreadsheet row says which value is in which column (found in QA).
TEXT_FORMAT = 4
_PLACES_CHANGED = ("Word", "Excel", "Table", "PowerPoint")
# Files Windows, macOS and Office leave about that nobody means to add.
JUNK = {"desktop.ini", "thumbs.db", ".ds_store"}


def _origin(saved: SavedResult | None) -> SavedOriginOut | None:
    if saved is None:
        return None
    return SavedOriginOut(
        kind="answer" if saved.kind == "answer" else "conversation",
        project_id=saved.project_id,
        project_name=saved.project_name,
        conversation_id=saved.conversation_id,
        conversation_title=saved.conversation_title,
        message_id=saved.message_id,
        conversation_deleted=saved.conversation_id is None,
        covers=saved.covers_count,
    )


def _out(
    doc: KnowledgeDoc,
    saved: SavedResult | None = None,
    collection_level: str | None = None,
    counts: dict[str, int] | None = None,
) -> KnowledgeDocOut:
    return KnowledgeDocOut(
        level=levels.effective(collection_level, doc.level),
        own_level=levels.known(doc.level) if doc.level else None,
        id=doc.id,
        name=doc.name,
        kind=doc.kind,
        size_bytes=doc.size_bytes,
        pages=doc.pages,
        collection=doc.collection,
        origin=doc.origin,
        added_at=doc.created_at,
        status=doc.status if doc.status in (WAITING, READING, READY) else FAILED,
        stage=stage_of(doc),
        problem=doc.problem,
        file_date=catalogue.as_utc(doc.file_date),
        doc_date=catalogue.as_utc(doc.doc_date),
        version=doc.version,
        saved=_origin(saved),
        private=finds.private_out(doc, counts) if doc.status == READY else None,
        **_reading(doc),
    )


def stage_of(doc: KnowledgeDoc) -> str:
    """Waiting, Reading, Ready, Ready · summarised (has its gist), Ready · read in full, or
    failed (with the reason)."""
    if doc.status != READY:
        return doc.status if doc.status in (WAITING, READING) else FAILED
    if doc.overview:
        return "read_in_full"
    return "summarised" if doc.gist else READY


def _reading(doc: KnowledgeDoc) -> dict[str, int | bool]:
    """How far the local model has read the whole document (aios_backend.digests)."""
    if doc.status != "ready" or not doc.text:
        return {"read_in_full": False, "parts_read": 0, "parts": 0}
    parts = len(retrieval.sections(doc.text, doc.pages, retrieval.SECTION_CHARS))
    try:
        read = len(json.loads(doc.notes or "[]"))
    except ValueError:
        read = 0
    return {"read_in_full": bool(doc.overview), "parts_read": min(read, parts), "parts": parts}


def _is_junk(path: Path) -> bool:
    name = path.name.lower()
    return name in JUNK or name.startswith(("~$", "._")) or name.startswith(".")


def _read_into(doc: KnowledgeDoc) -> None:
    try:
        result = reader.read(doc.name, doc.data)
    except reader.Unreadable as exc:
        doc.status, doc.problem, doc.text = FAILED, exc.reason, ""
        return
    doc.status, doc.problem, doc.text, doc.pages = READY, None, result.text, result.pages
    doc.doc_date = result.date or catalogue.date_in_name(doc.name)
    doc.text_format = TEXT_FORMAT
    doc.notes = doc.overview = doc.gist = None  # read in full again (aios_backend.digests)


def read_doc(session: Session, doc: KnowledgeDoc) -> None:
    """Read a document from its encrypted copy: its text, its own date and its passages."""
    _read_into(doc)
    _index(session, doc)
    session.flush()


def _group(session: Session, name: str, folder: str, content_hash: str | None) -> str:
    """The group of copies and versions (C2): an exact copy joins the group of the file it
    copies, wherever it is; versions are files of one folder whose names differ only by version,
    copy marks and dates. Two different files of one name in two folders are two documents
    (F9 asks which one is meant)."""
    if content_hash:
        twin = repo.find_by_hash(session, content_hash)
        if twin is not None and twin.group_key:
            return twin.group_key
    return f"{folder}|{catalogue.group_key(name)}"[:260]


def _add_one(
    session: Session, path: Path, collection: str, read_now: bool
) -> tuple[KnowledgeDoc, bool]:
    """The document, and whether it is new (the same file again keeps the one copy). Read now,
    or left waiting for the background queue."""
    stat = path.stat()
    size = stat.st_size
    same = repo.find_same(session, path.name, str(path.parent), size)
    if same is not None:
        return same, False
    problem: str | None
    if size > reader.MAX_BYTES:
        data, problem = b"", reader.TOO_LARGE
    else:
        # A picture, a zipped folder or an older format is kept with its reason at once, without
        # a turn in the queue; its copy stays, so a newer AIOS can read it again.
        data, problem = path.read_bytes(), reader.reason_by_name(path.name, size)
    content_hash = hashlib.sha256(data).hexdigest() if data else None
    doc = KnowledgeDoc(
        id=str(uuid.uuid4()),
        name=path.name,
        kind=reader.kind_of(path.name),
        size_bytes=size,
        pages=None,
        collection=collection,
        origin=str(path.parent),
        status=FAILED if problem else WAITING,
        problem=problem,
        text="",
        data=data,
        content_hash=content_hash,
        file_date=datetime.fromtimestamp(stat.st_mtime, UTC),
        doc_date=catalogue.date_in_name(path.name),
        version=catalogue.version_of(path.name),
        group_key=_group(session, path.name, str(path.parent), content_hash),
    )
    repo.add(session, doc)
    if read_now and problem is None:
        read_doc(session, doc)
    return doc, True


def next_waiting(session: Session) -> KnowledgeDoc | None:
    """The next document for the background queue: oldest first. One left Reading when the app
    stopped is read again (B1: the queue resumes after a restart)."""
    return repo.next_waiting(session)


def get_doc(session: Session, doc_id: str) -> KnowledgeDoc | None:
    return repo.get(session, doc_id)


def waiting_count(session: Session) -> int:
    return repo.count_by_status(session, (WAITING, READING))


def _index(session: Session, doc: KnowledgeDoc) -> None:
    """The document's passages for the keyword index (B3, B4): none if it could not be read."""
    readable = doc.status == READY and bool(doc.text)
    pieces = passages.split(doc.name, doc.text, doc.pages, doc.kind) if readable else []
    repo.replace_passages(session, doc.id, pieces)


def search_passages(session: Session, question: str, limit: int = 50) -> list[passages.Hit]:
    """The passages of the whole library that match a question's words, best first. A question
    with no words worth searching for finds nothing; no question can break the search (C12)."""
    match = passages.match_query(question)
    return repo.search_passages(session, match, limit) if match else []


def read_again_old(session: Session, limit: int = 50) -> int:
    """Documents read before headings, sheets and rows were kept: read again from the encrypted
    copy, with new passages. Notes and summaries made of their text stay (it says the same).
    A few at a time; returns how many."""
    docs = repo.docs_of_format_before(session, TEXT_FORMAT, limit)
    for doc in docs:
        if doc.kind not in _PLACES_CHANGED or doc.status != READY or not doc.data:
            doc.text_format = TEXT_FORMAT
            continue
        try:
            result = reader.read(doc.name, doc.data)
        except reader.Unreadable:
            doc.text_format = TEXT_FORMAT
            continue
        doc.doc_date = result.date or catalogue.date_in_name(doc.name)
        doc.text_format = TEXT_FORMAT
        if result.text != doc.text:  # read differently: new passages (the date alone keeps them)
            doc.text, doc.pages = result.text, result.pages
            _index(session, doc)
    session.flush()
    return len(docs)


def index_missing(session: Session) -> int:
    """Passages for documents read before they existed. Returns how many documents got them."""
    docs = repo.docs_without_passages(session)
    for doc in docs:
        _index(session, doc)
    return len(docs)


def _added(session: Session, results: list[tuple[KnowledgeDoc, bool]]) -> list[KnowledgeDocOut]:
    """One event for what one addition brought in: counts and size only, no names (SR-07)."""
    new = [d for d, fresh in results if fresh]
    if new:
        usable = [d for d in new if d.status != FAILED]
        repo.record_event(
            session,
            "knowledge_added",
            actor="user",
            body={
                "documents": len(usable),
                "could_not_read": len(new) - len(usable),
                "size_bytes": sum(d.size_bytes for d in new),
            },
        )
    by_collection = levels.collection_levels(session)
    return [_out(d, None, by_collection.get(d.collection)) for d, _ in results]


def _add_many(
    session: Session, paths: Iterable[Path], collection: str, read_now: bool
) -> list[KnowledgeDocOut]:
    """Files added a hundred at a time, each hundred committed with its own event, so a large
    folder neither holds every copy in memory nor is lost as a whole if the app stops."""
    out: list[KnowledgeDocOut] = []
    batch: list[Path] = []
    for path in [*paths, None]:
        if path is not None:
            batch.append(path)
            if len(batch) < BATCH:
                continue
        if batch:
            out += _added(session, [_add_one(session, p, collection, read_now) for p in batch])
            session.commit()
            batch = []
    return out


def _checked(path_text: str) -> Path:
    path = Path(path_text)
    if not path.is_absolute() or not path.is_file():
        raise AppError("invalid_path", 400)
    return path


def list_docs(session: Session) -> list[KnowledgeDocOut]:
    saved = repo.saved_by_doc(session)
    by_collection = levels.collection_levels(session)
    counts = repo.find_counts(session)
    return [
        _out(d, saved.get(d.id), by_collection.get(d.collection), counts.get(d.id))
        for d in repo.all_docs(session)
    ]


def add_files(
    session: Session, paths: list[str], collection: str | None = None, read_now: bool = True
) -> list[KnowledgeDocOut]:
    """Files chosen one by one (or dropped): checked first, so a bad path adds nothing."""
    checked = [_checked(p) for p in paths]
    wanted = [p for p in checked if not _is_junk(p)]
    return _add_many(session, wanted, collection or ONE_BY_ONE, read_now)


def _folder_files(path_text: str) -> tuple[Path, list[Path]]:
    folder = Path(path_text)
    if not folder.is_absolute() or not folder.is_dir():
        raise AppError("invalid_path", 400)
    # Folders of any size (whole-library spec): copied a hundred files at a time.
    files = sorted(p for p in folder.rglob("*") if p.is_file() and not _is_junk(p))
    return folder, files


def preview_folder(session: Session, path_text: str) -> FolderPreviewOut:
    """What adding the folder would copy, and what is already here. Nothing is added or read."""
    folder, files = _folder_files(path_text)
    out = []
    for p in files:
        size = p.stat().st_size
        out.append(
            FolderFileOut(
                name=p.name,
                size_bytes=size,
                kind=reader.kind_of(p.name),
                problem=reader.reason_by_name(p.name, size),
                already=repo.find_same(session, p.name, str(p.parent), size) is not None,
            )
        )
    return FolderPreviewOut(name=folder.name, path=str(folder), files=out)


def add_folder(session: Session, path_text: str, read_now: bool = True) -> list[KnowledgeDocOut]:
    """Every file in the folder and its subfolders, as one collection named after the folder."""
    folder, files = _folder_files(path_text)
    return _add_many(session, files, folder.name, read_now)


def _doc(session: Session, doc_id: str) -> KnowledgeDoc:
    doc = repo.get(session, doc_id)
    if doc is None:
        raise not_found("document")
    return doc


def retry(session: Session, doc_id: str, read_now: bool = True) -> KnowledgeDocOut:
    """Read again from the encrypted copy (a newer version of AIOS may read more kinds): now, or
    by the background queue."""
    doc = _doc(session, doc_id)
    if doc.data and read_now:
        read_doc(session, doc)
    elif doc.data:
        doc.status, doc.problem = WAITING, None
    session.flush()
    return _out(doc, None, levels.collection_level(session, doc.collection))


def doc_text(session: Session, doc_id: str) -> DocTextOut:
    doc = _doc(session, doc_id)
    return DocTextOut(id=doc.id, text=doc.text)


def remove(session: Session, doc_id: str) -> None:
    doc = _doc(session, doc_id)
    # Evidence takes plain codes only: "Web page" is recorded as "web-page".
    kind = doc.kind.lower().replace(" ", "-")
    collection = doc.collection
    levels.keep_for_answers(session, doc_id)
    repo.delete(session, doc)
    if repo.count_in(session, collection) == 0:
        # Security levels C3, B3: an emptied collection goes back to SECRET, so a new one of the
        # same name starts at SECRET. Whether Auto uses it stays as the person set it.
        repo.set_collection_level(session, collection, None)
    repo.record_event(
        session, "knowledge_removed", actor="user", body={"doc_id": doc_id, "kind": kind}
    )


def collections(session: Session) -> list[CollectionOut]:
    """Every collection, how many files it has, and whether Auto may use it (R11)."""
    scopes = repo.scopes(session)
    summaries = repo.collection_summaries(session)
    by_collection = levels.collection_levels(session)
    counts = repo.linked_counts(session, documents.version())
    out = []
    for name, count, ready in repo.collections(session):
        own = by_collection.get(name, levels.DEFAULT)
        level = levels.effective(own)
        out.append(
            CollectionOut(
                name=name,
                documents=count,
                ready=ready,
                auto_use=scopes.get(name, True),
                summary=summaries.get(name),
                level=level,
                own_level=own,
                set_by_organisation=level != own,
                stay_here=counts.get(name, (0, 0))[0],
                checking=counts.get(name, (0, 0))[1],
            )
        )
    return out


def set_auto_use(session: Session, name: str, auto_use: bool) -> list[CollectionOut]:
    """Leave a collection out of automatic use, or use it again (R11). Recorded without its
    name (SR-07)."""
    repo.set_scope(session, name, auto_use)
    repo.record_event(session, "knowledge_scope_changed", actor="user", body={"auto_use": auto_use})
    return collections(session)


def set_linked(
    session: Session, doc_id: str, released: bool | None, kept: bool | None
) -> KnowledgeDocOut:
    return _one(session, finds.set_linked(session, doc_id, released, kept))


def _one(session: Session, doc: KnowledgeDoc) -> KnowledgeDocOut:
    level = levels.collection_level(session, doc.collection)
    counts = repo.find_counts(session, doc.id).get(doc.id)
    return _out(doc, repo.saved_result(session, doc.id), level, counts)


# ------------------------------------------------------------------ security levels (v1.0)
def levels_out() -> LevelsOut:
    """The five levels for the picker (F1, F13, C19)."""
    return LevelsOut(
        levels=[LevelOut.model_validate(lv) for lv in levels.levels_out()],
        lowest=levels.floor(),
    )


def _checked_level(level: str) -> None:
    if not levels.choosable(level):  # R14, C19, T11, T15: by the window or a direct call
        raise AppError("level_not_allowed", 409)


def _changed(session: Session, scope: str, before: str, after: str, documents: int) -> None:
    """Recorded without content (R15, F14): two levels and a count, never a name."""
    if before == after:
        return
    repo.record_event(
        session,
        "knowledge_level_changed",
        actor="user",
        body={"scope": scope, "from": before, "to": after, "documents": documents, "by": "user"},
    )


def _follow_up(session: Session, docs: list[KnowledgeDoc]) -> None:
    """Documents were raised: saved results made from them follow them up, never down (B10, R10),
    and the releases of all of them end."""
    now = levels.of_docs(session, [d.id for d in docs])
    all_raised = list(docs)
    for _ in range(3):  # a saved result can itself be the source of another one
        raised: list[KnowledgeDoc] = []
        for saved in repo.saved_made_from(session, list(now)):
            sources = [lv for i, lv in now.items() if i in _sources_of(session, saved.id)]
            wanted = levels.highest(sources)
            # Its own level, not the one that counts: that one may be the collection's, for now.
            if wanted is not None and (
                saved.level is None or levels.rank(wanted) > levels.rank(saved.level)
            ):
                saved.level, saved.level_by = wanted, "aios"
                raised.append(saved)
        if not raised:
            break
        session.flush()
        all_raised += raised
        now = levels.of_docs(session, [d.id for d in raised])
    _unrelease(session, all_raised)


def _unrelease(session: Session, docs: list[KnowledgeDoc]) -> None:
    """A release was given for the level a document had: raised to one that stays here, it is held
    back again, and lowering it later asks for a new release."""
    level = levels.of_docs(session, [d.id for d in docs])
    for doc in docs:
        if doc.released and not levels.needs_door(level[doc.id]):
            finds.set_linked(session, doc.id, released=False, kept=None)


def _sources_of(session: Session, saved_id: str) -> set[str]:
    return {r.doc_id for r in repo.saved_sources(session, saved_id) if r.doc_id}


def set_collection_level(
    session: Session, name: str, level: str, confirmed: bool, remove_own: Sequence[str] = ()
) -> list[CollectionOut]:
    """A collection's level (F2, F3, B12). Raising takes effect at once for every document in
    it; lowering needs the window's confirmation (R12). A document keeps its own level, also one
    the collection now reaches: it counts again when the collection is lowered. Only the person
    removes one, document by document (``remove_own``), and that is confirmed too."""
    _checked_level(level)
    docs = list(repo.collection_docs(session, name))
    if not docs:
        raise not_found("collection")
    before = levels.effective(levels.collection_level(session, name))
    after = levels.effective(level)
    removed = [d for d in docs if d.id in set(remove_own)]
    if len(removed) != len(set(remove_own)):
        raise not_found("document")
    if (levels.lowered(before, after) or removed) and not confirmed:
        raise AppError("confirmation_required", 409)
    was = levels.of_docs(session, [d.id for d in removed])
    repo.set_collection_level(session, name, None if level == levels.DEFAULT else level)
    for doc in removed:
        doc.level, doc.level_by = None, None
    if levels.rank(after) > levels.rank(before):
        _follow_up(session, docs)
    if levels.TOP_SECRET in (before, after, *was.values()):
        repo.drop_collection_summary(session, name)  # B15: written again without TOP SECRET
    _changed(session, "collection", before, after, len(docs))
    for doc_level in was.values():
        if levels.lowered(doc_level, after):
            _changed(session, "document", doc_level, after, 1)
    session.flush()
    return collections(session)


def set_doc_level(
    session: Session, doc_id: str, level: str | None, confirmed: bool
) -> KnowledgeDocOut:
    """Raise one document above its collection, or put it back with Same as the collection
    (F5, R13: never below its collection). A lowering needs the window's confirmation."""
    doc = _doc(session, doc_id)
    collection_level = levels.collection_level(session, doc.collection)
    if level is not None:
        _checked_level(level)
        if levels.rank(level) < levels.rank(collection_level):
            raise AppError("below_collection", 409)
    before = levels.effective(collection_level, doc.level)
    after = levels.effective(collection_level, level)
    if levels.lowered(before, after) and not confirmed:
        raise AppError("confirmation_required", 409)
    doc.level, doc.level_by = level, ("person" if level is not None else None)
    session.flush()
    if levels.rank(after) > levels.rank(before):
        _follow_up(session, [doc])
    if levels.TOP_SECRET in (before, after):
        repo.drop_collection_summary(session, doc.collection)  # C4, B15
    _changed(session, "document", before, after, 1)
    session.flush()
    return _one(session, doc)


def search_model(session: Session, files: Any) -> SearchModelOut:
    """The search model and how far the meaning index got (B5)."""
    status = (
        files.status()
        if files is not None
        else {
            "state": "not_installed",
            "received_bytes": 0,
            "total_bytes": meaning.TOTAL_BYTES,
            "model": meaning.MODEL,
        }
    )
    model = meaning.current()
    indexed, total = meaning.progress(session, model.name if model else None)
    return SearchModelOut(**status, indexed=indexed, passages=total)


def download_search_model(session: Session, files: Any) -> SearchModelOut:
    """Start the download (pinned files, through the network door), recorded without content."""
    if files is None:
        raise AppError("search_model_unavailable", 409)
    files.start()
    repo.record_event(session, "search_model_download_started", actor="user", body={})
    return search_model(session, files)


def progress(session: Session) -> LibraryProgressOut:
    """One bar for the whole library (F10)."""
    return LibraryProgressOut(**repo.stage_counts(session))
