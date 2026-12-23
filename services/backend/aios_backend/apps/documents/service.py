"""Documents and their copies (Documents as output v1.0).

A document is kept as text in chats.db (B2, R6); a file is built from it only when the person
saves a copy, by fixed code on this computer (D1, R1, R2). Save as under an answer builds the file
straight from the answer as it is shown, with no AI (F1, D3, C9). Each copy is written once, to
the place the person picked in the system's save window (R7, B14), and recorded without content
(R12): type, size and ids, never a title or a word of it.
"""

import base64
import binascii
import json
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from aios_backend.apps.documents import repository as repo
from aios_backend.apps.documents.schemas import (
    MAX_PDF_BYTES,
    MAX_PICTURE_BYTES,
    ChangedOut,
    DocumentContentOut,
    DocumentOut,
    DocumentProgressOut,
    DocumentSourceOut,
    FromDocumentOut,
    LeftOutOut,
    PlanItemOut,
    SaveCopyIn,
    SavedOut,
    SaveTargetOut,
    SectionOut,
    SheetCellOut,
    SheetOut,
    VersionOut,
    WorkbookOut,
)
from aios_backend.errors import AppError, not_found
from aios_backend.library import levels
from aios_backend.office import blocks, excel, pdf, props, slides, word, words
from db.models import Conversation, Document, DocumentVersion, Message

WORDS_A_PAGE = 450
EXTENSIONS = ("docx", "pdf", "xlsx", "pptx")


# ------------------------------------------------------------------ reading
def _json(raw: str | None, default: Any) -> Any:
    try:
        value = json.loads(raw or "")
    except ValueError:
        return default
    return value if isinstance(value, type(default)) else default


def _sections(version: DocumentVersion | None) -> list[SectionOut]:
    out = []
    for item in _json(version.sections if version else None, []):
        if isinstance(item, dict):
            out.append(
                SectionOut(title=str(item.get("title") or ""), text=str(item.get("text") or ""))
            )
    return out


def _sources(raw: str | None) -> list[DocumentSourceOut]:
    out = []
    for item in _json(raw, []):
        if isinstance(item, dict) and item.get("title"):
            out.append(
                DocumentSourceOut(
                    title=str(item["title"]),
                    place=str(item["place"]) if item.get("place") else None,
                    url=str(item["url"]) if item.get("url") else None,
                )
            )
    return out


def _left_out(raw: str | None) -> LeftOutOut:
    data = _json(raw, {})
    try:
        return LeftOutOut.model_validate(
            {k: v for k, v in data.items() if k in LeftOutOut.model_fields}
        )
    except ValueError:
        return LeftOutOut()


def _changed(raw: str | None) -> ChangedOut | None:
    found = _json(raw, {}).get("changed")
    try:
        return ChangedOut.model_validate(found) if isinstance(found, dict) else None
    except ValueError:
        return None


def _from_document(value: Any) -> FromDocumentOut | None:
    try:
        return FromDocumentOut.model_validate(value) if isinstance(value, dict) else None
    except ValueError:
        return None


def _workbook(
    sections: list[SectionOut], language: str | None, sources: list[DocumentSourceOut]
) -> excel.Preview:
    return excel.preview(
        blocks.read(markdown(sections, numbered=False)),
        language=language,
        sources=[blocks.Source(s.title, s.place, s.url) for s in sources],
    )


def markdown(sections: list[SectionOut], *, numbered: bool = False) -> str:
    """A document as one text: each section under its own heading (the slide title in a
    presentation). ``numbered``: headings numbered as in the plan (D9: "1  Summary")."""
    parts = []
    for n, section in enumerate(sections, start=1):
        heading = section.title.strip()
        if heading and numbered:
            heading = f"{n}\u2002{heading}"
        parts.append(f"## {heading}\n\n{section.text.strip()}" if heading else section.text.strip())
    return "\n\n".join(p for p in parts if p)


def _pages(sections: list[SectionOut]) -> int:
    count = len(markdown(sections).split())
    return max(1, -(-count // WORDS_A_PAGE)) if count else 0


def _document(session: Session, document_id: str) -> Document:
    found = repo.document(session, document_id)
    if found is None:
        raise not_found("document")
    return found


def document_out(
    session: Session, document: Document, conv: Conversation | None = None
) -> DocumentOut:
    conv = conv or repo.conversation(session, document.conversation_id)
    versions = list(repo.versions(session, document.id))
    newest = versions[-1] if versions else None
    sections = _sections(newest)
    plan = _plan(document)
    left = _left_out(newest.notes if newest else None)
    notes = _json(newest.notes if newest else None, {})
    material = _json(document.material, {})
    planned = material.get("plan_notes") if isinstance(material.get("plan_notes"), dict) else {}
    workbook = None
    if document.file_type == "xlsx" and sections:
        shown = _workbook(sections, document.language, _sources(newest.sources if newest else None))
        workbook = WorkbookOut(
            tables=shown.tables,
            rows=shown.rows,
            sheets=len(shown.sheets),
        )
        left.figures_as_text, left.figures_as_text_examples = shown.kept_as_text, shown.examples
    return DocumentOut(
        id=document.id,
        conversation_id=document.conversation_id,
        conversation_title=conv.title if conv else "",
        message_id=document.message_id,
        kind=document.kind,
        file_type=document.file_type,
        title=document.title,
        status=document.status,
        version=document.version,
        sections=max(len(sections), len(plan)),
        written=len(sections),
        pages=0 if document.kind == "presentation" else _pages(sections),
        plan=plan,
        left_out=left,
        versions=[
            VersionOut(number=v.number, created_at=v.created_at, changed=_changed(v.notes))
            for v in versions
        ],
        created_at=document.created_at,
        updated_at=document.updated_at,
        audience=document.audience,
        language=document.language,
        provider=document.provider,
        model_id=document.model_id,
        from_knowledge=document.from_knowledge,
        level=levels.of_document(session, document),
        from_document=_from_document(notes.get("from_document") or planned.get("from_document")),
        plan_details_hidden=int(planned.get("details_hidden") or 0),
        plan_library_documents=int(planned.get("library_documents") or 0),
        plan_library_names=[
            str(n) for n in planned.get("library_names") or [] if isinstance(n, str)
        ][:20],
        workbook=workbook,
        project_id=conv.project_id if conv else None,
    )


def _plan(document: Document) -> list[PlanItemOut]:
    return [
        PlanItemOut(title=str(p.get("title") or ""), note=str(p.get("note") or ""))
        for p in _json(document.plan, [])
        if isinstance(p, dict)
    ]


def list_for_conversation(session: Session, conversation_id: str) -> list[DocumentOut]:
    conv = repo.conversation(session, conversation_id)
    if conv is None:
        raise not_found("conversation")
    return [document_out(session, d, conv) for d in repo.for_conversation(session, conversation_id)]


def list_for_project(session: Session, project_id: str) -> list[DocumentOut]:
    """Found again (F14): the project's documents, newest first, each with its conversation."""
    return [document_out(session, d, c) for d, c in repo.for_project(session, project_id)]


def get(session: Session, document_id: str) -> DocumentOut:
    return document_out(session, _document(session, document_id))


def content(session: Session, document_id: str, number: int | None = None) -> DocumentContentOut:
    """A version of a document for the document view (F7, F11); the newest by default."""
    document = _document(session, document_id)
    version = repo.version(session, document.id, number or document.version)
    if version is None and (number or document.version):
        raise not_found("version")
    sections = _sections(version)
    sources = _sources(version.sources if version else None)
    sheets: list[SheetOut] = []
    left = _left_out(version.notes if version else None)
    if document.file_type == "xlsx" and sections:
        shown = _workbook(sections, document.language, sources)
        sheets = [
            SheetOut(
                name=sheet.name,
                rows=[[SheetCellOut(text=c.text, kind=c.kind) for c in row] for row in sheet.rows],
                chart=sheet.chart,
            )
            for sheet in shown.sheets
        ]
        left.figures_as_text, left.figures_as_text_examples = shown.kept_as_text, shown.examples
    return DocumentContentOut(
        document_id=document.id,
        number=version.number if version else 0,
        title=document.title,
        kind=document.kind,
        language=document.language,
        sections=sections,
        sources=sources,
        left_out=left,
        audience=document.audience,
        created_at=document.created_at,
        plan=_plan(document),
        status=document.status,
        sheets=sheets,
    )


def progress(session: Session, generation: Any, document_id: str) -> DocumentProgressOut:
    """The part being written now and its text so far (F5): the same generation the window
    polls for an answer, read here for a document."""
    document = _document(session, document_id)
    active = generation is not None and generation.message_id in (document.message_id, document.id)
    phase = None
    if document.status == "writing" or active:
        phase = (
            (generation.phase if generation.phase in ("preparing", "streaming") else "preparing")
            if active
            else "waiting"
        )
    return DocumentProgressOut(
        document_id=document.id,
        status=document.status,
        active=active,
        phase=phase,
        text=generation.text if active else "",
        changing=ChangedOut(**generation.changing) if active and generation.changing else None,
        section=generation.section if active else None,
    )


# ------------------------------------------------------------------ saving a copy
def _types_for(document_kind: str, text: str) -> list[str]:
    """What a text can be saved as (F1, F8): Word and PDF, Excel when it holds a table or a
    chart; a presentation saves as PowerPoint."""
    if document_kind == "presentation":
        return ["pptx"]
    types = ["docx", "pdf"]
    if excel.has_tables(blocks.read(text)):
        types.append("xlsx")
    return types


def _restricted(conv: Conversation | None) -> bool:
    return conv is not None and conv.classification_effective == "restricted"


def _asks_first(conv: Conversation | None, level: str | None) -> bool:
    """Save as and Save a copy ask first in a Sensitive project (C19) and for material at
    CONFIDENTIAL or above (Security levels F12, B11)."""
    return _restricted(conv) or levels.asks_before_copy(level)


def _path(raw: str, extension: str) -> Path:
    path = Path(raw)
    if not path.is_absolute() or path.is_dir() or not path.parent.is_dir():
        raise AppError("invalid_path", 400)
    if path.suffix.lower() != f".{extension}":
        path = path.with_name(f"{path.name}.{extension}")
    return path


def _decode(raw: str | None, limit: int) -> bytes | None:
    if not raw:
        return None
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise AppError("invalid_file", 400) from exc
    if len(data) > limit:
        raise AppError("file_too_large", 413)
    return data


def _pictures(raw: list[str | None]) -> list[bytes | None]:
    out: list[bytes | None] = []
    for item in raw:
        data = _decode(item, MAX_PICTURE_BYTES)
        out.append(data if data and data.startswith(b"\x89PNG\r\n\x1a\n") else None)
    return out


def _build(
    text: str,
    title: str,
    file_type: str,
    kind: str,
    language: str | None,
    sources: list[blocks.Source],
    body: SaveCopyIn,
    show_title: bool,
    subtitle: str | None = None,
) -> tuple[bytes, LeftOutOut]:
    found = blocks.read(text)
    left = LeftOutOut(pictures=blocks.pictures(found))
    if file_type == "docx":
        data = word.build(
            found,
            title,
            language=language,
            sources=sources,
            chart_pictures=_pictures(body.chart_pictures),
            show_title=show_title,
            subtitle=subtitle,
        )
    elif file_type == "xlsx":
        try:
            built = excel.build(found, title, language=language, sources=sources)
        except excel.NothingForExcel as exc:
            raise AppError("no_table", 409) from exc
        data, left.figures_as_text = built.data, built.kept_as_text
        left.figures_as_text_examples = built.examples
    elif file_type == "pptx":
        if kind != "presentation":
            raise AppError("unsupported_type", 409)
        made = slides.build(found, title, language=language, sources=sources, subtitle=subtitle)
        data, left.tables_too_wide = made.data, made.tables_left_out
    else:  # pdf: the document view, printed by the desktop app (B5, D8)
        printed = _decode(body.pdf, MAX_PDF_BYTES)
        if printed is None:
            raise AppError("pdf_required", 400)
        try:
            data = pdf.clean(printed, title)
        except pdf.NotAPdf as exc:
            raise AppError("invalid_file", 400) from exc
    return data, left


def _write(path: Path, data: bytes) -> None:
    """Written once, where the person chose (R7). If it cannot be written, nothing else changes
    and the reason is said (C20)."""
    try:
        path.write_bytes(data)
    except PermissionError as exc:
        # A file already there that cannot be written is open in another program; with no file
        # there, it is the folder that cannot be written to (design: two different messages).
        if path.exists():
            raise AppError("copy_not_written_in_use", 409) from exc
        raise AppError("copy_not_written_folder", 409) from exc
    except OSError as exc:
        raise AppError("copy_not_written", 409) from exc


def _saved(path: Path, data: bytes, file_type: str, left: LeftOutOut) -> SavedOut:
    return SavedOut(
        path=str(path),
        folder=path.parent.name or str(path.parent),
        file_name=path.name,
        size_bytes=len(data),
        file_type=file_type,
        left_out=left,
    )


def save_target(session: Session, document_id: str) -> SaveTargetOut:
    document = _document(session, document_id)
    conv = repo.conversation(session, document.conversation_id)
    version = repo.version(session, document.id, document.version)
    text = markdown(_sections(version))
    level = levels.of_document(session, document)
    return SaveTargetOut(
        file_name=props.safe_file_name(document.title, "docx").rsplit(".", 1)[0],
        file_types=_types_for(document.kind, text),
        restricted=_restricted(conv),
        level=level,
        asks_first=_asks_first(conv, level),
    )


def save_copy(session: Session, document_id: str, body: SaveCopyIn) -> SavedOut:
    """Save a copy of a document (F8, F11: any version)."""
    document = _document(session, document_id)
    conv = repo.conversation(session, document.conversation_id)
    if _asks_first(conv, levels.of_document(session, document)) and not body.confirmed:
        raise AppError("confirmation_required", 400)
    number = body.version or document.version
    version = repo.version(session, document.id, number)
    if version is None:
        raise not_found("version")
    sections = _sections(version)
    text = markdown(sections)
    if body.file_type not in _types_for(document.kind, text):
        raise AppError("unsupported_type", 409)
    sources = [blocks.Source(s.title, s.place, s.url) for s in _sources(version.sources)]
    path = _path(body.path, body.file_type)
    # D9: headings numbered as in the plan, and under the title who it is for and the date.
    numbered = document.kind == "document" and body.file_type == "docx"
    data, left = _build(
        markdown(sections, numbered=numbered) if numbered else text,
        document.title,
        body.file_type,
        document.kind,
        document.language,
        sources,
        body,
        True,
        words.title_line(document.audience, document.created_at, document.language),
    )
    kept = _left_out(version.notes)
    left.library_documents, left.web_pages = kept.library_documents, kept.web_pages
    left.library_read_in_full = kept.library_read_in_full
    left.figures_not_found = kept.figures_not_found
    left.details_hidden = kept.details_hidden
    _write(path, data)
    repo.record_event(
        session,
        "document_exported",
        project_id=conv.project_id if conv else None,
        conversation_id=document.conversation_id,
        body={
            "document_id": document.id,
            "version": number,
            "file_type": body.file_type,
            "size_bytes": len(data),
            "source": "document",
        },
    )
    return _saved(path, data, body.file_type, left)


# ------------------------------------------------------------------ Save as under an answer
def _answer(session: Session, message_id: str) -> tuple[Message, Conversation]:
    found = repo.message(session, message_id)
    if found is None or found.role != "assistant":
        raise not_found("message")
    if found.status not in ("complete", "stopped", "partial") or not found.content.strip():
        raise AppError("answer_not_finished", 409)
    conv = repo.conversation(session, found.conversation_id)
    if conv is None:
        raise not_found("conversation")
    return found, conv


def answer_sources(session: Session, message_id: str) -> list[blocks.Source]:
    """The sources of an answer (F12, B12, T9): the library documents from message_sources and
    the web pages from web_searches, each once; never from the model."""
    out: list[blocks.Source] = []
    seen: set[tuple[str, str | None]] = set()
    for name, page, place in repo.library_sources(session, message_id):
        where = place or (f"page {page}" if page else None)
        if (name, where) not in seen:
            seen.add((name, where))
            out.append(blocks.Source(name, where))
    urls: set[str] = set()
    for raw in repo.web_pages(session, message_id):
        for page in _json(raw, []):
            if (
                isinstance(page, dict)
                and isinstance(page.get("url"), str)
                and page["url"] not in urls
            ):
                urls.add(page["url"])
                out.append(blocks.Source(str(page.get("title") or page["url"]), None, page["url"]))
    return out


def answer_target(session: Session, message_id: str) -> SaveTargetOut:
    """What Save as offers for an answer (F1, C1): the answer's first heading, else the title of
    the conversation, cleaned for a file name; Excel only with a table or a chart."""
    answer, conv = _answer(session, message_id)
    title = blocks.first_heading(blocks.read(answer.content)) or conv.title
    level = levels.of_answer(session, answer)
    return SaveTargetOut(
        file_name=props.safe_file_name(title, "docx").rsplit(".", 1)[0],
        file_types=_types_for("document", answer.content),
        restricted=_restricted(conv),
        level=level,
        asks_first=_asks_first(conv, level),
    )


def save_answer(session: Session, message_id: str, body: SaveCopyIn) -> SavedOut:
    """Save as (F1, D3): the file straight from the answer as it is shown, with the details put
    back (C9: the answer is kept that way). No AI is used and nothing is sent (R2)."""
    answer, conv = _answer(session, message_id)
    if _asks_first(conv, levels.of_answer(session, answer)) and not body.confirmed:
        raise AppError("confirmation_required", 400)
    if body.file_type not in _types_for("document", answer.content):
        raise AppError("unsupported_type", 409)
    title = blocks.first_heading(blocks.read(answer.content)) or conv.title
    sources = answer_sources(session, message_id)
    path = _path(body.path, body.file_type)
    data, left = _build(
        answer.content, title, body.file_type, "document", None, sources, body, False
    )
    _write(path, data)
    repo.record_event(
        session,
        "document_exported",
        project_id=conv.project_id,
        conversation_id=conv.id,
        body={
            "message_id": answer.id,
            "file_type": body.file_type,
            "size_bytes": len(data),
            "source": "answer",
        },
    )
    return _saved(path, data, body.file_type, left)


# ------------------------------------------------------------------ delete
def delete(session: Session, document_id: str) -> None:
    """Deleted means deleted (R13, F11): its text and every version. Saved copies belong to the
    person and are not touched."""
    document = _document(session, document_id)
    conv = repo.conversation(session, document.conversation_id)
    count = len(repo.versions(session, document.id))
    file_type = document.file_type
    repo.delete_document(session, document)
    repo.record_event(
        session,
        "document_deleted",
        project_id=conv.project_id if conv else None,
        conversation_id=conv.id if conv else None,
        body={"document_id": document_id, "file_type": file_type, "versions": count},
    )
