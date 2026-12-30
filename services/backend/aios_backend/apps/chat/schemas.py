"""Request and response bodies for conversations and messages (UI types Conversation, Message)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Classification = Literal["restricted", "internal", "public"]
ClassificationSource = Literal["project", "import", "review"]
Provider = Literal["local", "company", "resource"]


class ProviderMoveOut(BaseModel):
    to: Provider
    at: datetime
    # A move to a linked cloud model: which model, so the divider always names it.
    model_id: str | None = None
    model_name: str | None = None


class ConversationOut(BaseModel):
    id: str
    project_id: str
    title: str
    classification_effective: Classification
    classification_source: ClassificationSource
    provider_mode: Provider
    current_provider: Provider
    model_id: str | None
    archived: bool
    created_at: datetime
    updated_at: datetime
    last_message_preview: str | None
    moves: list[ProviderMoveOut]
    # Search the web, on for this conversation only (F1): off in every new one.
    web_search: bool = False
    # Saved to My secure knowledge (v1.1, F22): when, and how many messages came after.
    saved: "SavedMarkOut | None" = None


class SavedMarkOut(BaseModel):
    """A conversation's saved result (F22): its document, when it was saved, and the messages
    written since, which an Update would add (F23)."""

    doc_id: str
    at: datetime
    newer: int = 0


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=500)


class ConversationPatch(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    archived: bool | None = None
    model_id: str | None = Field(default=None, max_length=100)
    # Search the web for this conversation. On needs web search allowed in Settings and a
    # linked search service.
    web_search: bool | None = None


class ProviderChange(BaseModel):
    to: Provider
    confirmed: bool = False  # moving to Company always asks first (M-09)
    # Which linked resource (Resources page id) when ``to`` is "resource"; None: the first linked.
    resource_id: str | None = Field(default=None, max_length=64)
    # Which of the resource's models (Claude Opus, GPT-6.2 Sol, ...); None: its default.
    model_id: str | None = Field(default=None, max_length=100)


class SourceOut(BaseModel):
    """A passage an answer was written from (whole-library spec F5, R5): the file and the place,
    and the passage itself, so a click can open it."""

    n: int  # the number the answer cites it by: [1]
    doc_id: str
    name: str
    page: int
    place: str
    text: str
    # The file's date (its own date, else the file date), so sources that disagree can be told
    # apart (C6); ``date_kind`` says which it is.
    date: str | None = None
    date_kind: str | None = None
    # The document's kind: "Saved result" for a saved conversation or answer (v1.1 F21).
    kind: str | None = None
    # Its security level as it is now (Security levels C6: each source shows its own level).
    level: str | None = None


class MessageOut(BaseModel):
    id: str
    conversation_id: str
    role: Literal["user", "assistant"]
    content: str
    classification_effective: Classification
    classification_source: ClassificationSource
    status: Literal["complete", "partial", "error", "stopped"]
    provider: Provider
    model_id: str | None
    prompt_tokens: int
    completion_tokens: int
    created_at: datetime
    evidence_pending: bool  # the writer has not appended the event yet
    evidence_seq: int | None
    previous_versions: list[str]
    continued_from: str | None
    # An answer from a linked cloud model: its estimated cost in US dollars, from the provider's
    # list price and the tokens it reported. None for other answers or without a list price.
    cost: float | None = None
    # A message sent to a cloud AI model: how many private details were hidden from it, and how
    # many the person chose to send as they are (prompt masking). None when it was not sent there.
    hidden: int | None = None
    sent_as_is: int | None = None
    parts_sent: int | None = None  # parts of documents that went with it (Document masking F12)
    # An answer that used the web (F7): the pages AIOS gave the AI and the words searched.
    web: "WebOut | None" = None
    # An answer from My secure knowledge (whole-library spec F8, R3): the kind of question
    # ("find", "answer", "summarise", "across", "chosen"), how many documents were searched and
    # how many could not be ("searched", "total", "waiting", "failed"), whether documents were
    # used ("used"), and, where they apply, "reason" ("nothing_found", "still_indexing", "left_out",
    # "no_documents"), "local_only" (another model: documents need the local AI), "here" (AIOS
    # answered it itself in a conversation with a linked model; nothing was sent), "choices" (two
    # files fit a name, F9), "offer_check" ({"files": n}, F11), "cited" and "unsupported" (B10).
    knowledge: dict[str, Any] | None = None
    sources: list[SourceOut] = Field(default_factory=list)
    # This answer saved on its own to My secure knowledge (v1.1, F19): its saved result.
    saved_doc_id: str | None = None
    # Files in a conversation v1.0: on a question, the files it was asked with (F7) and, for
    # each, what the answer was given (F8): "Read in full", "pages 7, 8 and 12 of 42", "" when
    # it was not used. A file removed since keeps its name, without its id (C19).
    files: list["MessageFileOut"] = Field(default_factory=list)
    # Documents as output v1.0 (F6): the document whose card this answer shows.
    document_id: str | None = None
    # The version a card or a change line is about (F10, F11): an earlier one folds to one line.
    document_version: int | None = None
    # A document line left after the document was deleted (R13): no title, no text.
    document_deleted: bool = False
    # A request started with Create a document (F3): the kind picked, "Asked for: Presentation".
    asked_for: Literal["document", "workbook", "presentation"] | None = None


class MessageFileOut(BaseModel):
    """A file a question was asked with (F7, F8)."""

    file_id: str | None  # None: removed since (C19)
    name: str
    kind: str
    read: str


class WebSourceOut(BaseModel):
    """A web page an answer was given (F7)."""

    title: str
    url: str


class WebOut(BaseModel):
    """What an answer used from the web: the search service, the exact words sent (after the
    person's check) and the pages AIOS gave the AI. Kept with the message, encrypted."""

    service: str  # staan | brave
    searches: int
    words: list[str]
    sources: list[WebSourceOut]
    # The page text is still in memory, so Ask again can read the same pages; once it is gone,
    # Ask again searches again (with the check) when Search the web is on.
    pages_kept: bool = False


class SuggestIn(BaseModel):
    """Ask the conversation's model what to search for. ``search_id``: a later round of the same
    question. ``allowed``: Allow once, for a linked model (asked once for the question).
    ``knowledge_ids``: the documents chosen in the composer; a suggested search holding a private
    detail from them is marked."""

    text: str = Field(min_length=1, max_length=200_000)
    search_id: str | None = Field(default=None, max_length=64)
    allowed: bool = False
    send_once: list[str] = Field(default_factory=list, max_length=200)
    knowledge_ids: list[str] = Field(default_factory=list, max_length=50)


class SuggestOut(BaseModel):
    search_id: str
    service: str
    language: str | None
    # The searches to check, in order. Empty with ``done``: nothing more to search for.
    words: list[str]
    # The model suggested nothing, so these are the person's own words (the message as typed).
    as_typed: bool = False
    # Searches holding a detail hidden from a linked model: shown in full, and marked.
    flagged: list[str] = []
    searches_so_far: int = 0
    done: bool = False


class RunIn(BaseModel):
    """The searches the person checked: exactly these words are sent (R2, T3)."""

    search_id: str = Field(min_length=1, max_length=64)
    words: list[str] = Field(min_length=1, max_length=3)


class SearchResultOut(BaseModel):
    words: str
    # "ok", or why it did not run: search_key_rejected, search_refused, search_timeout,
    # search_unreachable.
    status: str
    pages: int = 0


class RunOut(BaseModel):
    search_id: str
    results: list[SearchResultOut]
    searches_so_far: int
    # Every search failed: the reason the window shows (the AI can still answer without).
    failed: str | None = None
    # Details the conversation hides from a linked model that these searches are about. Their
    # results do not go to it: the person answers here, or always sends the detail
    # (``search_names_hidden``).
    held: list[str] = []


KnowledgeMode = Literal["auto", "chosen", "off"]


class SendIn(BaseModel):
    # The request the person was shown, with parts of documents (``MaskPreviewOut.prepared_id``).
    prepared_id: str | None = Field(default=None, max_length=64)
    text: str = Field(min_length=1, max_length=200_000)
    # Documents from My secure knowledge to answer from; their text goes with the question.
    knowledge_ids: list[str] = Field(default_factory=list, max_length=50)
    # "Allow once": the person allowed this send to a linked resource (asked every time).
    allowed: bool = False
    # Prompt masking: details the person chose to send as they are, this time only ("Send this
    # time" in Review). Passwords and keys are never sent, whatever is listed here.
    send_once: list[str] = Field(default_factory=list, max_length=200)
    # A question searched for first: its results go in front of it (F7).
    search_id: str | None = Field(default=None, max_length=64)
    # Use my knowledge (whole-library spec F1): "auto" lets AIOS find the documents; "chosen"
    # uses ``knowledge_ids`` only; "off" (and no value, as before) uses no documents.
    knowledge_mode: KnowledgeMode | None = None
    # Keep an Auto question to one collection (R11).
    collection: str | None = Field(default=None, min_length=1, max_length=260)
    # Files in a conversation v1.0 (B9, B10): the files of this conversation that go with the
    # question. Their text is read here, never sent by the window.
    attachment_ids: list[str] = Field(default_factory=list, max_length=10)


class RegenerateIn(BaseModel):
    # The request the person was shown, with parts of documents (``MaskPreviewOut.prepared_id``).
    prepared_id: str | None = Field(default=None, max_length=64)
    # "Allow once" for asking a linked resource again.
    allowed: bool = False
    # Documents from My secure knowledge to ask it with again (those chosen in the composer).
    knowledge_ids: list[str] | None = Field(default=None, max_length=50)
    send_once: list[str] = Field(default_factory=list, max_length=200)
    knowledge_mode: KnowledgeMode | None = None
    collection: str | None = Field(default=None, min_length=1, max_length=260)
    # A new search for the question (its pages were gone): the new answer reads these.
    search_id: str | None = Field(default=None, max_length=64)


class Exchange(BaseModel):
    """The user's message and the answer it produced."""

    user: MessageOut | None
    assistant: MessageOut


class CompanyStatus(BaseModel):
    """The Company AI server as Settings > Network shows it. Never holds the API key."""

    reachable: bool
    base_url: str | None
    model_name: str | None
    checked_at: datetime


class ProvidersStatus(BaseModel):
    local_ready: bool
    company_enabled: bool
    company: CompanyStatus | None = None  # null while the operator flag is off


class SummaryOut(BaseModel):
    """The summary of the earlier part of a long conversation (M-07), shown above the messages."""

    id: str
    conversation_id: str
    covers_until_message_id: str
    content: str
    classification_effective: Classification
    classification_source: ClassificationSource
    model_id: str
    provider: Provider
    created_at: datetime


class GenerationOut(BaseModel):
    """Whether this conversation is answering right now (list dot, Stop button)."""

    generating: bool
    message_id: str | None
    phase: Literal["loading_engine", "preparing", "streaming"] | None
    provider: Provider | None
    # The answer so far while it is written (live answers in the desktop app); null otherwise.
    text: str | None = None
    # What the document step found, before the answer starts (whole-library spec F3, F4): the
    # answer's ``knowledge`` and its sources.
    knowledge: dict[str, Any] | None = None
    sources: list[SourceOut] = Field(default_factory=list)


class ContinueIn(BaseModel):
    """Exactly one: the interrupted answer to continue, or the message that could not be sent."""

    partial_message_id: str | None = Field(default=None, max_length=64)
    text: str | None = Field(default=None, min_length=1, max_length=200_000)


class ContinueOut(BaseModel):
    conversation: ConversationOut
    user: MessageOut | None
    assistant: MessageOut


# ------------------------------------------------------------------ prompt masking
MaskAction = Literal["hidden", "sent", "age"]


class MaskSegment(BaseModel):
    """A piece of a message as the cloud model will receive it: plain text, or one detail
    (hidden as ``key``, or sent as it is)."""

    text: str
    key: str | None = None  # "PERSON_1" when hidden
    category: str | None = None
    action: MaskAction | None = None
    # In a preview only: the person's own text of this detail, where it stands in their message
    # (to underline it in the message box). Never in a record of what was sent.
    original: str | None = None


class MaskMessage(BaseModel):
    role: Literal["user", "assistant"]
    segments: list[MaskSegment]


class MaskPart(BaseModel):
    """A part of a document as the linked model gets it (Document masking F10), under its plain
    label. ``name``: the document's own name, shown on this computer only."""

    label: str
    doc_id: str | None = None
    name: str | None = None
    segments: list[MaskSegment]


class MaskDocument(BaseModel):
    """A document parts of which would be sent, with how many details are hidden in it (F9)."""

    doc_id: str
    name: str
    hidden: int


class MaskBlocked(BaseModel):
    """A document the person chose that may not leave, and the gate that is closed (F14)."""

    doc_id: str
    name: str
    reason: Literal[
        "locked",
        "restricted",
        "level",
        "password",
        "health",
        "kept",
        "unchecked",
        "removed",
    ]


class MaskDetail(BaseModel):
    """One private detail found, with its real value (shown only on this computer)."""

    value: str
    category: str
    key: str | None  # the placeholder when hidden
    action: MaskAction
    locked: bool  # passwords, keys and what the organisation locked: never sent
    always_send: bool  # "Always send in this conversation"
    hidden_by_you: bool  # "Hide this"


class MaskUnsure(BaseModel):
    """A copy of a hidden name typed in lower case ("ask rossi"): it may be the name or the word.
    It goes as written unless the person hides this copy ("Hide this one")."""

    id: str  # the copy, for ``MaskCopyIn``
    value: str  # as written
    name: str  # the hidden name it may be
    key: str | None  # its placeholder when hidden; None: sent as written
    before: str  # the text around it, as the window shows it
    after: str


class MaskPreviewIn(BaseModel):
    """What would be sent: ``send`` a new message (``text``), ``regenerate`` the last question,
    or ``move`` the whole conversation to a linked model (``resource_id``, ``model_id``)."""

    scope: Literal["send", "regenerate", "move"] = "send"
    text: str | None = Field(default=None, max_length=200_000)
    send_once: list[str] = Field(default_factory=list, max_length=200)
    resource_id: str | None = Field(default=None, max_length=64)
    model_id: str | None = Field(default=None, max_length=100)
    # The documents of the question (send, regenerate), as they will be sent with it.
    knowledge_ids: list[str] | None = Field(default=None, max_length=50)
    knowledge_mode: KnowledgeMode | None = None
    collection: str | None = Field(default=None, min_length=1, max_length=260)
    # The files of the conversation it is sent with (send; Ask again uses the same ones).
    attachment_ids: list[str] | None = Field(default=None, max_length=10)
    # A web search already made for it, when it is shown again: its pages go with it.
    search_id: str | None = Field(default=None, max_length=64)


class MaskPreviewOut(BaseModel):
    applies: bool  # False: not going to a cloud model, or masking switched off by the operator
    # AIOS answers it itself, from the library, on this computer: nothing is sent, so the person
    # is not asked (Document masking F8).
    here: bool = False
    messages: list[MaskMessage]
    details: list[MaskDetail]
    hidden: int
    sent: int
    counts: dict[str, int]  # hidden per category
    password: bool  # a password or key was found (always hidden)
    # Documents (Document masking specs v1.0). ``prepared_id``: this request, kept for ten
    # minutes; a send that names it sends exactly these parts (B12). Without it none are sent.
    documents: list[MaskDocument] = Field(default_factory=list)
    parts: list[MaskPart] = Field(default_factory=list)
    prepared_id: str | None = None
    part_tokens: int = 0  # about how many tokens the parts add
    left_out: int = 0  # documents that matched and stay on this computer (F13)
    blocked: list[MaskBlocked] = Field(default_factory=list)
    unsure: list[MaskUnsure] = Field(default_factory=list)  # in the question and documents shown


class MaskChoiceIn(BaseModel):
    """The person's choice for one value in this conversation: ``send`` (always send it here),
    ``hide`` (hide it for the rest of the conversation, "Hide this"), or None (AIOS decides)."""

    value: str = Field(min_length=1, max_length=2000)
    choice: Literal["send", "hide"] | None


class MaskCopyIn(BaseModel):
    """Hide one copy of a name typed in lower case (``MaskUnsure.id``), or send it as written."""

    id: str = Field(pattern=r"^[0-9a-f]{32}$")
    hide: bool


class MaskPlaceholder(BaseModel):
    key: str
    value: str


class MaskRecordOut(BaseModel):
    """What one message looked like when it left this computer ("What Claude received")."""

    message_id: str
    sent_at: datetime
    model_id: str | None
    model_name: str | None
    text: list[MaskSegment]
    parts: list[MaskPart] = Field(default_factory=list)  # the parts of documents with it
    placeholders: list[MaskPlaceholder]
    hidden: int
    sent_as_is: int


MessageOut.model_rebuild()  # ``web`` names WebOut, defined after it


class AddAnswerIn(BaseModel):
    """Send an answer written from documents to another model too (true), or keep it back."""

    added: bool


class CheckIn(BaseModel):
    """Check every matching file for the question an answer was written for (F11): the answer
    that offered it (``offer_check`` in its ``knowledge``)."""

    message_id: str = Field(min_length=1, max_length=36)


class FindingOut(BaseModel):
    """What the local model found in one file, with the file as its source."""

    doc_id: str
    name: str
    text: str


class CheckOut(BaseModel):
    """A check across many files: its progress (F11) and what it has found so far. ``paused``:
    it waits while an answer is being written."""

    id: str
    message_id: str
    status: Literal["running", "stopped", "done"]
    paused: bool
    done: int
    total: int
    findings: list[FindingOut]
    result: str  # one list, put together by code, with the file of each line


# ------------------------------------------------------------------ Documents as output v1.0
DocumentKindIn = Literal["document", "presentation"]
DocumentFileType = Literal["docx", "pdf", "xlsx", "pptx"]


class DocumentIntentIn(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)


class DocumentIntentOut(BaseModel):
    """What the word rule found in a message (B7): a request for a document ("create"), a change
    to one in this conversation ("change", F10, C17), or nothing (an ordinary message)."""

    action: Literal["create", "change"] | None
    kind: DocumentKindIn | None = None
    file_type: DocumentFileType | None = None
    document_id: str | None = None


class DocumentPlanIn(BaseModel):
    """Ask for a document (F2, F3): the request, and with Create a document the kind and file
    type picked first. The same choices as a message: Allow once, what to send as it is, the
    library documents and the files of the conversation. ``local``: write it on this computer
    (C15, from My secure knowledge)."""

    text: str = Field(min_length=1, max_length=200_000)
    kind: DocumentKindIn | None = None
    file_type: DocumentFileType | None = None
    allowed: bool = False
    send_once: list[str] | None = Field(default=None, max_length=200)
    knowledge_ids: list[str] | None = Field(default=None, max_length=50)
    knowledge_mode: Literal["off", "auto", "chosen"] | None = None
    attachment_ids: list[str] | None = Field(default=None, max_length=10)
    local: bool = False
    # Started with Create a document (F3): what was picked, shown under the message.
    asked_for: Literal["document", "workbook", "presentation"] | None = None


class DocumentPlanOut(BaseModel):
    """The plan (F4), or ``wanted`` false when the model says no file is wanted (B9): then the
    message is answered as usual. ``short``: up to one page, written at once without a plan."""

    wanted: bool
    document_id: str | None = None
    message_id: str | None = None
    short: bool = False


class PlanItemIn(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    note: str = Field(default="", max_length=200)


class DocumentPlanUpdateIn(BaseModel):
    """The plan as the person changed it (F4): renamed, reordered, added to or cut."""

    title: str = Field(min_length=1, max_length=120)
    items: list[PlanItemIn] = Field(min_length=1, max_length=40)


class DocumentWriteIn(BaseModel):
    allowed: bool = False
    send_once: list[str] | None = Field(default=None, max_length=200)


class DocumentChangeIn(BaseModel):
    """A change by asking (F10): "Make section 2 shorter"."""

    text: str = Field(min_length=1, max_length=200_000)
    allowed: bool = False
    send_once: list[str] | None = Field(default=None, max_length=200)


class DocumentEstimateIn(BaseModel):
    kind: DocumentKindIn = "document"
    sections: int | None = Field(default=None, ge=1, le=40)
    text: str = Field(default="", max_length=200_000)


class DocumentEstimateOut(BaseModel):
    """What Allow once shows for a document (R4): how many requests and their estimated cost
    together. ``cost`` is None without a list price."""

    requests: int
    tokens_in: int
    tokens_out: int
    cost: float | None
    # Without a plan yet (R4): the range for the fewest and the most sections AIOS proposes.
    sections_low: int | None = None
    sections_high: int | None = None
    cost_low: float | None = None
    cost_high: float | None = None
