"""Request and response bodies for My secure knowledge (UI type KnowledgeDoc)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class KnowledgeDocOut(BaseModel):
    id: str
    name: str
    kind: str
    size_bytes: int
    pages: int | None
    collection: str
    origin: str
    added_at: datetime
    # waiting and reading: the background queue has not finished with it yet (spec B1)
    status: Literal["waiting", "reading", "ready", "failed"]
    # The stage beside the file (F10): waiting, reading, ready, summarised (has its gist),
    # read_in_full, failed.
    stage: Literal["waiting", "reading", "ready", "summarised", "read_in_full", "failed"] = "ready"
    problem: str | None
    # The catalogue (B2, C3): the original file's date, the document's own date and the version
    # in its name.
    file_date: datetime | None = None
    doc_date: datetime | None = None
    version: str | None = None
    # The local model reads every document once, part by part, in the background
    # (aios_backend.digests): how far it got, and whether the whole document is read.
    read_in_full: bool = False
    parts_read: int = 0
    parts: int = 0


class AddFilesIn(BaseModel):
    """Files chosen in the system file dialog (or dropped on the page), each an absolute path."""

    paths: list[str] = Field(min_length=1, max_length=10_000)
    collection: str | None = Field(default=None, min_length=1, max_length=260)


class AddFolderIn(BaseModel):
    """A folder chosen in the system folder dialog: its files are added as one collection."""

    path: str = Field(min_length=1, max_length=1024)


class DocTextOut(BaseModel):
    id: str
    text: str


class FolderFileOut(BaseModel):
    name: str
    size_bytes: int
    kind: str
    problem: str | None
    already: bool  # the same file is in My secure knowledge


class FolderPreviewOut(BaseModel):
    """What adding a folder would copy. Shown before anything is added; nothing is read yet."""

    name: str
    path: str
    files: list[FolderFileOut]


class CollectionOut(BaseModel):
    """A collection of My secure knowledge and whether Auto may use it (whole-library spec R11)."""

    name: str
    documents: int
    ready: int
    auto_use: bool
    summary: str | None = None  # what it holds, written in the background (B11)


class CollectionScopeIn(BaseModel):
    """Leave a collection out of automatic use, or let Auto use it again. Chosen files still
    work either way."""

    name: str = Field(min_length=1, max_length=260)
    auto_use: bool


class SearchModelOut(BaseModel):
    """The search model of the meaning index (whole-library spec B5, R10): installed or not,
    its download, and how many passages have their vector."""

    state: Literal["installed", "downloading", "failed", "not_installed"]
    received_bytes: int
    total_bytes: int
    error: str | None = None
    model: str
    indexed: int = 0  # passages with a vector from this model
    passages: int = 0  # passages of ready documents


class LibraryProgressOut(BaseModel):
    """One bar for the whole library (F10): how many files are at each stage."""

    total: int
    waiting: int
    reading: int
    ready: int
    summarised: int
    read_in_full: int
    failed: int
