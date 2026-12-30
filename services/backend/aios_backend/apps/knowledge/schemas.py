"""Request and response bodies for My secure knowledge (UI type KnowledgeDoc)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

# The five security levels (Security levels spec B2), strictest first.
Level = Literal["top_secret", "secret", "confidential", "restricted", "general_release"]


class SavedOriginOut(BaseModel):
    """Where a saved result came from, for its row in the library (v1.1 F20)."""

    kind: Literal["conversation", "answer"]
    project_id: str | None = None
    project_name: str = ""
    conversation_id: str | None = None
    conversation_title: str = ""
    message_id: str | None = None
    conversation_deleted: bool = False
    covers: int = 0


# Why a document stays on this computer (Document masking specs B15): a password or key, or health
# details, was found in it, or the person keeps it here.
StaysReason = Literal["password", "health", "kept"]


class PrivateOut(BaseModel):
    """A document's private details, counted by kind (F3), and whether it may leave (F6)."""

    checked: bool  # by the detector in use; until then it stays on this computer
    counts: dict[str, int] = Field(default_factory=dict)
    stays: list[StaysReason] = Field(default_factory=list)  # empty: nothing holds it back
    held: list[StaysReason] = Field(default_factory=list)  # also when it was released
    released: bool = False
    kept: bool = False


class PrivateFindOut(BaseModel):
    """One private detail and the words around the place it first stands (F4)."""

    value: str
    kind: str
    times: int = 1
    hidden: bool = True
    by: Literal["aios", "person"]
    locked: bool = False  # a password or key, or what the organisation fixed: always hidden
    place: str = ""
    before: str = ""
    after: str = ""


class PrivateDetailsOut(BaseModel):
    doc_id: str
    total: int  # different values; at most 500 are listed
    finds: list[PrivateFindOut]


class CorrectionIn(BaseModel):
    """Hide a value in the whole document, do not hide it, or (null) as AIOS found it (F5)."""

    value: str = Field(min_length=1, max_length=2000)
    hidden: bool | None


class LinkedDocIn(BaseModel):
    """Release a held-back document, or keep a document on this computer (F7)."""

    released: bool | None = None
    kept: bool | None = None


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
    # A saved conversation or answer (v1.1 F20): where it came from. None for other documents.
    saved: SavedOriginOut | None = None
    private: PrivateOut | None = None
    # Security levels (F5, R3): the level that counts, and the document's own level when it was
    # raised above its collection (None: Same as the collection).
    level: Level = "secret"
    own_level: Level | None = None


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
    # Of its ready documents: how many stay here although the collection's level lets linked AI
    # models use it, and how many are not checked for private details yet (Document masking).
    stay_here: int = 0
    checking: int = 0
    # Security levels (F1, F13, R14): the level that counts, the one the person gave it, and
    # whether the organisation's lowest level holds it above that.
    level: Level = "secret"
    own_level: Level = "secret"
    set_by_organisation: bool = False


class CollectionScopeIn(BaseModel):
    """Leave a collection out of automatic use, or let Auto use it again. Chosen files still
    work either way."""

    name: str = Field(min_length=1, max_length=260)
    auto_use: bool


class CollectionLevelIn(BaseModel):
    """Set a collection's level (Security levels F2, F3, B12). Raising takes effect at once;
    lowering needs ``confirmed``, set by the window after it asked (R12). A document keeps its own
    level unless the person chose, for that document, to remove it: ``remove_own``, its id."""

    name: str = Field(min_length=1, max_length=260)
    level: Level
    confirmed: bool = False
    remove_own: list[str] = Field(default_factory=list)


class DocLevelIn(BaseModel):
    """Raise one document above its collection, or put it back (None: Same as the collection,
    F5, R13). A lowering needs ``confirmed``."""

    level: Level | None = None
    confirmed: bool = False


class LevelOut(BaseModel):
    level: Level
    label: str
    words: str  # the one sentence of the picker (F1)
    choosable: bool
    why_not: str | None = None  # F13, C19: why it cannot be chosen


class LevelsOut(BaseModel):
    """The five levels as the picker shows them, strictest first, and the organisation's lowest
    level (R14) if it set one."""

    levels: list[LevelOut]
    lowest: Level | None = None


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


# ------------------------------------------------------------------ Save to my knowledge (v1.1)
class SavedSummary(BaseModel):
    """The summary of a saved conversation under its four headings (F15)."""

    asked: str = Field(default="", max_length=4_000)
    concluded: str = Field(default="", max_length=4_000)
    decided: str = Field(default="", max_length=4_000)
    still_open: str = Field(default="", max_length=4_000)


class SavedAnswerOut(BaseModel):
    """An answer of the conversation, with its question: kept in full when ticked (F16)."""

    message_id: str
    question: str
    answer: str
    kept: bool = True


class SavedSourceOut(BaseModel):
    """A source the result was based on (F17, F18): a document of the library (linked, never
    copied, R18) or a web page (its title and address only, R19). ``key`` names it in a save."""

    key: str
    kind: Literal["document", "web"]
    name: str
    doc_id: str | None = None
    places: list[str] = Field(default_factory=list)
    passages: int = 0
    url: str | None = None
    service: str | None = None
    date: datetime | None = None
    words: str | None = None
    ticked: bool = True
    link_only: bool = False  # a web page: AIOS keeps the link, not the page (R19)
    removed: bool = False  # the document was removed from the library later (C16)
    # C17: a newer version of the linked document is in the library (its name); the link stays
    # on the version that was used.
    newer_version: str | None = None


class SavedBriefOut(BaseModel):
    """An earlier save of this conversation or answer (F22, F23)."""

    doc_id: str
    at: datetime
    newer: int = 0  # messages after the save


class SavedDraftIn(BaseModel):
    """Open the save window: the whole conversation, or one answer (``message_id``, F19)."""

    conversation_id: str = Field(min_length=1, max_length=36)
    message_id: str | None = Field(default=None, max_length=36)


class SavedDraftOut(BaseModel):
    """What the save window shows (F14). Nothing is stored until Save (R14).

    ``summary_state``: written (by the local AI), kept (the person's earlier edit, F23),
    no_result (C13), no_local_ai (C15: the person may write it), busy (the local AI is answering;
    try again), failed, none (a saved answer has no summary, F19). ``flagged``: figures, dates
    and names in the summary that the conversation does not hold (R15)."""

    kind: Literal["conversation", "answer"]
    conversation_id: str
    message_id: str | None = None
    title: str
    summary: SavedSummary | None = None
    summary_state: Literal["written", "kept", "no_result", "no_local_ai", "busy", "failed", "none"]
    flagged: list[str] = Field(default_factory=list)
    answers: list[SavedAnswerOut] = Field(default_factory=list)
    sources: list[SavedSourceOut] = Field(default_factory=list)
    messages: int = 0
    project_name: str = ""
    saved: SavedBriefOut | None = None
    # Security levels C13, F11: the level the result gets, said before it is saved.
    level: Level = "secret"


class SavedIn(BaseModel):
    """Save (or Update, B21): what the person kept in the window. ``keep``: the answers kept in
    full (message ids); ``sources``: the keys of the sources left ticked."""

    conversation_id: str = Field(min_length=1, max_length=36)
    message_id: str | None = Field(default=None, max_length=36)
    title: str = Field(min_length=1, max_length=200)
    summary: SavedSummary | None = None
    summary_edited: bool = False
    # Who wrote the summary, as the window knows it: aios, or the person (C15). Worked out from
    # ``summary_edited`` when not given.
    summary_by: Literal["aios", "person"] | None = None
    keep: list[str] = Field(default_factory=list, max_length=2_000)
    sources: list[str] = Field(default_factory=list, max_length=2_000)


class SavedPatchIn(BaseModel):
    """Edit a saved result in the library (F24): its title or its summary."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    summary: SavedSummary | None = None


class SavedResultOut(BaseModel):
    """A saved result (B14): where it came from, what it says and what it was based on."""

    doc_id: str
    kind: Literal["conversation", "answer"]
    title: str
    saved_at: datetime
    updated_at: datetime
    conversation_id: str | None
    conversation_deleted: bool  # C18: the saved result stays, the link back does not
    conversation_title: str
    message_id: str | None
    project_id: str | None
    project_name: str
    summary: SavedSummary | None
    summary_by: Literal["aios", "person", "none"]
    edited: bool
    answers: list[SavedAnswerOut]
    sources: list[SavedSourceOut]
    covers: int  # messages the save covers
    level: Level = "secret"  # Security levels R9, F11: the level the result has


class SavedLinksOut(BaseModel):
    """How many saved results link a document (C16: said before it is removed)."""

    saved_results: int
