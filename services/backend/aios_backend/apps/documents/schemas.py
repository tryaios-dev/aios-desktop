"""Documents as the API shows them (F6, F7, F11, F14) and the save requests (F1, F8, B14)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

DocumentKind = Literal["document", "presentation"]
FileType = Literal["docx", "pdf", "xlsx", "pptx"]
DocumentStatus = Literal["plan", "writing", "stopped", "done", "failed"]

MAX_PDF_BYTES = 50 * 1024 * 1024
MAX_PICTURE_BYTES = 5 * 1024 * 1024


class PlanItemOut(BaseModel):
    title: str
    note: str = ""


class SectionOut(BaseModel):
    title: str
    text: str  # Markdown, as answers use


class DocumentSourceOut(BaseModel):
    title: str
    place: str | None = None
    url: str | None = None


class FigureOut(BaseModel):
    """A figure not found in the material it was written from (R14), and the section it is in.
    It says where the figure is, never that it is wrong."""

    figure: str
    section: str = ""


class LeftOutOut(BaseModel):
    """What the second line of the card says (F13, R14): what the text was written from and what
    was left out."""

    library_documents: int = 0
    library_read_in_full: bool = False
    web_pages: int = 0
    pictures: int = 0
    tables_too_wide: int = 0
    figures_as_text: int = 0
    # Up to three of the figures kept as text, as written (C2).
    figures_as_text_examples: list[str] = Field(default_factory=list)
    figures_not_found: list[FigureOut] = Field(default_factory=list)
    # Details hidden from a linked model and put back on this computer (R3).
    details_hidden: int = 0


class ChangedSectionOut(BaseModel):
    number: int
    title: str


class ChangedOut(BaseModel):
    """What a version changed (F10, F11): one section written again, one added or removed, or the
    whole document."""

    op: Literal["change", "add", "remove", "all"]
    sections: list[ChangedSectionOut] = Field(default_factory=list)


class VersionOut(BaseModel):
    number: int
    created_at: datetime
    changed: ChangedOut | None = None  # None: the first version, from the plan


class FromDocumentOut(BaseModel):
    """An earlier document of the conversation it was written from ("from the report")."""

    id: str
    title: str
    version: int


class WorkbookOut(BaseModel):
    """An Excel workbook's shape for the card (F6): its tables, their rows and the sheets."""

    tables: int
    rows: int
    sheets: int


class DocumentOut(BaseModel):
    """The document card (F6): name, type, length and version, with the versions it keeps."""

    id: str
    conversation_id: str
    conversation_title: str
    message_id: str | None
    kind: DocumentKind
    file_type: FileType
    title: str
    status: DocumentStatus
    version: int
    sections: int  # sections, or slides for a presentation
    written: int  # sections (or slides) written so far: less than ``sections`` when not finished
    pages: int  # about how many pages (0 for a presentation)
    plan: list[PlanItemOut]
    left_out: LeftOutOut
    versions: list[VersionOut]
    created_at: datetime
    updated_at: datetime
    audience: str | None = None
    language: str | None = None
    provider: str | None = None
    model_id: str | None = None
    from_knowledge: bool = False
    # Security levels F11: the level of its material (None: nothing from My secure knowledge).
    level: str | None = None
    from_document: FromDocumentOut | None = None
    # What the plan was made with, before anything is written (F4): details hidden, library
    # documents read.
    plan_details_hidden: int = 0
    plan_library_documents: int = 0
    # The library documents the plan was made from, by name, for its card (F4). Only in the
    # window: never in an event or a log.
    plan_library_names: list[str] = Field(default_factory=list)
    workbook: WorkbookOut | None = None
    project_id: str | None = None


class DocumentProgressOut(BaseModel):
    """While a document is written or changed (F5): which part, of how many, and the text of
    that part so far (memory only, with the details put back). ``phase`` is the model's: waiting
    while another answer is written, preparing, streaming."""

    document_id: str
    status: DocumentStatus
    active: bool
    phase: Literal["waiting", "preparing", "streaming"] | None
    text: str = ""
    # A change (F10): the parts being written again, and the number of the one written now.
    changing: ChangedOut | None = None
    section: int | None = None


class SheetCellOut(BaseModel):
    text: str
    kind: Literal["header", "number", "percent", "text", "kept"]


class SheetOut(BaseModel):
    """A sheet of a workbook as the view shows it (F7), the same as in the file."""

    name: str
    rows: list[list[SheetCellOut]]
    chart: bool = False


class DocumentContentOut(BaseModel):
    """One version of a document, for the document view (F7)."""

    document_id: str
    number: int
    title: str
    kind: DocumentKind
    language: str | None
    sections: list[SectionOut]
    sources: list[DocumentSourceOut]
    left_out: LeftOutOut
    audience: str | None = None
    created_at: datetime | None = None
    plan: list[PlanItemOut] = Field(default_factory=list)
    status: DocumentStatus = "done"
    sheets: list[SheetOut] = Field(default_factory=list)  # a workbook's, for its view


class SaveCopyIn(BaseModel):
    """Save a copy (F8, B14). ``path`` is what the person picked in the system's save window;
    Electron main shows the window and passes it, never the window. ``pdf`` is the printed
    document view (B5), base64, for a PDF. ``chart_pictures`` are the charts the window drew
    (B13), base64 PNG, in the order of the charts, for Word. ``confirmed``: the person confirmed
    saving from a Restricted project (C19)."""

    path: str = Field(min_length=1, max_length=1024)
    file_type: FileType
    version: int | None = None
    confirmed: bool = False
    pdf: str | None = Field(default=None, max_length=MAX_PDF_BYTES * 4 // 3 + 8)
    chart_pictures: list[str | None] = Field(default_factory=list, max_length=40)


class SavedOut(BaseModel):
    """Said when it leaves (F9): where the copy is; from now on it is outside AIOS."""

    path: str
    folder: str
    file_name: str
    size_bytes: int
    file_type: FileType
    left_out: LeftOutOut


class SaveTargetOut(BaseModel):
    """What the save window offers (B14, C1): the title cleaned for a file name."""

    file_name: str
    file_types: list[FileType]
    restricted: bool  # C19: ask the person to confirm first
    # Security levels F12, B11: the level of the material (None: nothing from My secure
    # knowledge), and whether the window asks before writing the file.
    level: str | None = None
    asks_first: bool = False
