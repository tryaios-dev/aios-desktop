"""Tables in chats.db. After changing a model: `uv run aios-backend makemigrations -m "..."`.

These tables are shared: several apps read them (chat reads projects, search reads messages,
projects exports conversations), and apps never import each other, so the tables live here in
the top-level db package. Each app's own ``models.py`` holds tables only that app uses.

Field names follow MVP 9.1 and the UI types in ``apps/ui/src/lib/types.ts``.
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from db.base import ID, Base, Timestamps, UTCDateTime, utcnow

ENUM = String(16)  # classification, provider, role, status: checked by the API schemas


class Workspace(Timestamps, Base):
    """A set of projects the menu switches between. A workspace's projects, their conversations
    and its search results never show in another workspace. The first one is made on first run,
    or on upgrade for the projects that already exist (migration 0019)."""

    __tablename__ = "workspaces"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))


class Project(Timestamps, Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    classification: Mapped[str] = mapped_column(ENUM)
    classification_source: Mapped[str] = mapped_column(ENUM)  # project | import | review
    # A reviewed lower-class copy points at the project it was copied from (M-04).
    derived_from_project_id: Mapped[str | None] = mapped_column(ID, nullable=True)
    # Provenance of an imported project (Project Package v1, section 6.5).
    imported_project_id: Mapped[str | None] = mapped_column(ID, nullable=True)
    imported_package_id: Mapped[str | None] = mapped_column(ID, nullable=True)
    company_ai_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    # Fields this version does not understand, kept from an imported Project Package and written
    # back on export (MVP 9.5), plus the original classification source of an imported item.
    extensions: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")


class Conversation(Timestamps, Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(500))
    classification_effective: Mapped[str] = mapped_column(ENUM)
    classification_source: Mapped[str] = mapped_column(ENUM)
    provider_mode: Mapped[str] = mapped_column(ENUM)
    current_provider: Mapped[str] = mapped_column(ENUM)
    model_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    last_message_preview: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Search the web, switched on for this conversation only (F1, R1): off in every new one.
    web_search: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # True while AIOS may still choose the title (a new conversation the person did not name).
    # False once the person renames it, once the local model has titled it, and for conversations
    # from before automatic titles (their titles may have been typed: never replaced).
    title_auto: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Fields this version does not understand, kept from an imported Project Package and written
    # back on export (MVP 9.5), plus the original classification source of an imported item.
    extensions: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")


class ProviderMove(Base):
    """A point where a conversation moved between Local, Company and a linked cloud model (drawn as a
    divider)."""

    __tablename__ = "provider_moves"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    to_provider: Mapped[str] = mapped_column(ENUM)
    at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    # The model it moved to (a linked cloud model), so the divider can always name it.
    model_id: Mapped[str | None] = mapped_column(String(100), nullable=True)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_conversation_position", "conversation_id", "position"),)

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)  # order inside the conversation
    role: Mapped[str] = mapped_column(ENUM)  # user | assistant
    content: Mapped[str] = mapped_column(Text)
    classification_effective: Mapped[str] = mapped_column(ENUM)
    classification_source: Mapped[str] = mapped_column(ENUM)
    status: Mapped[str] = mapped_column(ENUM)  # complete | partial | error | stopped
    provider: Mapped[str] = mapped_column(ENUM)
    model_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    # Hiding-commitment nonces (Evidence Wire Format v1, section 8). Kept only in chats.db.
    input_nonce: Mapped[str | None] = mapped_column(String(43), nullable=True)
    output_nonce: Mapped[str | None] = mapped_column(String(43), nullable=True)
    # Outbox row of the inference event; null until the answer is recorded.
    evidence_outbox_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    previous_versions: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON list
    continued_from: Mapped[str | None] = mapped_column(ID, nullable=True)
    # An answer written from My secure knowledge (whole-library spec R3, F8): a JSON object with
    # the kind of question and how many documents were searched. Null for every other message.
    knowledge: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Fields this version does not understand, kept from an imported Project Package and written
    # back on export (MVP 9.5), plus the original classification source of an imported item.
    extensions: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")


class MaskingValue(Base):
    """A private detail of one conversation sent to a cloud AI model (prompt masking): its
    placeholder, so it keeps the same one from message to message, and the person's choice for it
    in this conversation. The value is content: it is kept only here, in the encrypted chats.db,
    with the conversation, and never logged, sent or written to evidence."""

    __tablename__ = "masking_values"
    __table_args__ = (
        Index("ix_masking_values_conversation", "conversation_id"),
        # One value per placeholder in a conversation: two requests at once cannot both give
        # [PERSON_2] to different people (the second fails and nothing is sent).
        Index(
            "uq_masking_values_conversation_placeholder",
            "conversation_id",
            "placeholder",
            unique=True,
        ),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    value: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(32))
    placeholder: Mapped[str | None] = mapped_column(String(48), nullable=True)  # "PERSON_1"
    # "send": always send in this conversation; "hide": hidden by the person ("Hide this");
    # "hide_copy": one copy of a name typed in lower case, hidden ("Hide this one"); value: its id.
    choice: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class MaskingRecord(Base):
    """What one message looked like when it went to a cloud AI model: the text with its
    placeholders (no real values) and the placeholders in it. The values are in ``masking_values``
    of the same conversation. Shown under the message ("4 details hidden from Claude")."""

    __tablename__ = "masking_records"

    message_id: Mapped[str] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True
    )
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    sent_text: Mapped[str] = mapped_column(Text)
    placeholders: Mapped[str] = mapped_column(Text, default="")  # "PERSON_1,EMAIL_1"
    sent_as_is: Mapped[int] = mapped_column(Integer, default=0)  # details the person chose to send
    model_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class MaskingPart(Base):
    """A part of a document (or of a file of the conversation) as a linked model received it: the
    text with placeholders, never a real value (Document masking specs v1.0, B13). It belongs to
    the message it was asked with and to the document: removing either removes it (R15)."""

    __tablename__ = "masking_parts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[str] = mapped_column(
        ID, ForeignKey("messages.id", ondelete="CASCADE"), index=True
    )
    doc_id: Mapped[str | None] = mapped_column(
        ID, ForeignKey("knowledge_docs.id", ondelete="CASCADE"), nullable=True, index=True
    )
    file_id: Mapped[str | None] = mapped_column(
        ID, ForeignKey("chat_files.id", ondelete="CASCADE"), nullable=True, index=True
    )
    # No foreign key: the document may be read again later, with new passages.
    passage_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    n: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(80))  # "Document 1, page 4"
    text: Mapped[str] = mapped_column(Text)


class Summary(Base):
    __tablename__ = "summaries"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    covers_until_message_id: Mapped[str] = mapped_column(ID)
    content: Mapped[str] = mapped_column(Text)
    classification_effective: Mapped[str] = mapped_column(ENUM)
    classification_source: Mapped[str] = mapped_column(ENUM)
    model_id: Mapped[str] = mapped_column(String(100))
    provider: Mapped[str] = mapped_column(ENUM)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    # Fields this version does not understand, kept from an imported Project Package (MVP 9.5).
    extensions: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    # The ids of the answers it was made from (JSON list): when one of them may not go to a model
    # any more, neither may the summary. None: not known, so any answer it covers counts.
    read_answers: Mapped[str | None] = mapped_column(Text, nullable=True)


class Provider(Timestamps, Base):
    """Where a conversation can run (MVP 9.1): ``local`` (the engine on this device) and, behind
    the operator flag, ``company``. The API key is never here: ``credential_ref`` names the OS key
    store entry that holds it (FR-30)."""

    __tablename__ = "providers"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # local | company
    type: Mapped[str] = mapped_column(ENUM)  # local | company
    base_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    credential_ref: Mapped[str | None] = mapped_column(String(100), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)


class EvidenceOutbox(Base):
    """Evidence events waiting for the evidence writer (CLAUDE.md invariant 5).

    The backend never opens evidence.db. It queues content-free event drafts here, inside the
    same transaction as the change they describe; the writer appends them to the hash chain
    exactly once and records the sequence number it assigned (``seq``). Until then an event is
    pending.
    """

    __tablename__ = "evidence_outbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(ID, unique=True)
    type: Mapped[str] = mapped_column(String(64), index=True)
    actor: Mapped[str] = mapped_column(ENUM)  # user | app
    time: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    project_id: Mapped[str | None] = mapped_column(ID, nullable=True, index=True)
    conversation_id: Mapped[str | None] = mapped_column(ID, nullable=True)
    body: Mapped[str] = mapped_column(Text)  # JSON object, content-free
    seq: Mapped[int | None] = mapped_column(Integer, nullable=True)  # set by the writer
    acknowledged_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class KnowledgeDoc(Timestamps, Base):
    """A document in My secure knowledge: an encrypted copy (chats.db is SQLCipher) and its text.

    Read by the knowledge app (add, list, remove) and by chat (a question asked with documents).
    The original file is never moved or changed; ``origin`` is the folder it is still in.
    """

    __tablename__ = "knowledge_docs"
    # Every question reads the catalogue (search.catalogue_docs) and the door (door.may_leave)
    # over all documents. Their columns come after ``text`` and ``data`` in a row, so without
    # this index SQLite reads and decrypts every document to reach them (measured: 1.3 s for
    # 600 MB of documents, 0.08 s with it). A column they read goes in here too.
    __table_args__ = (
        Index(
            "ix_knowledge_docs_catalogue",
            *("status", "collection", "id", "name", "group_key", "version", "doc_date"),
            *("file_date", "detector", "kept", "held", "released", "level"),
        ),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    name: Mapped[str] = mapped_column(String(260))
    kind: Mapped[str] = mapped_column(String(32))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    pages: Mapped[int | None] = mapped_column(Integer, nullable=True)
    collection: Mapped[str] = mapped_column(String(260))
    origin: Mapped[str] = mapped_column(String(1024))
    # waiting | reading (the background queue, whole-library spec B1) | ready | failed
    status: Mapped[str] = mapped_column(String(16))
    problem: Mapped[str | None] = mapped_column(String(300), nullable=True)
    text: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[bytes] = mapped_column(LargeBinary)
    # The whole document read by the local model, part by part (``aios_backend.digests``): a
    # JSON list of {"pages": "1-5", "note": ...} and an overview of the whole document. None
    # until it has been read; cleared when the document is read again.
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    overview: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The catalogue (whole-library spec B2, C2, C3): the copy's SHA-256, the original file's date,
    # the document's own date (from its properties or its name), the version in its name ("3",
    # "1.2") and a group for copies and versions of one document (its name without them).
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    file_date: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    doc_date: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    group_key: Mapped[str | None] = mapped_column(String(260), nullable=True, index=True)
    # A short gist written in the background by the local model (B11), before notes on every
    # section. Library summaries are made from gists.
    gist: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Read in full because its summary was asked for (whole-library spec C9): a document longer
    # than ``retrieval.MAX_PAGES`` gets notes on every section only then.
    read_wanted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # How the text was read: 2 keeps headings, sheets and rows (whole-library spec B3, F5). A
    # document read before is read again once, at start-up, from its encrypted copy.
    text_format: Mapped[int] = mapped_column(Integer, default=3, server_default="1")
    # Document masking specs v1.0. ``detector``: the version that found its private details (B5);
    # any other than the one in use, and the document may not leave. ``held``: why it stays on
    # this computer until the person releases it ("password", "health" or both, B15). ``kept``:
    # the person keeps it here, whatever its level says.
    detector: Mapped[str | None] = mapped_column(String(80), nullable=True)
    held: Mapped[str | None] = mapped_column(String(32), nullable=True)
    released: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    kept: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    # Security levels (spec v1.0, B4): the document's own level when it was raised above its
    # collection; None while it follows the collection. A collection that reaches it does not
    # erase it: it counts again once the collection is lowered. ``level_by``: who set it, person (the window) or aios (a saved result from its sources, B9, B10).
    level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    level_by: Mapped[str | None] = mapped_column(String(16), nullable=True)


class KnowledgeScope(Base):
    """A collection's settings: left out of automatic use (whole-library spec R11) and its
    security level (Security levels spec B3). A collection with no row is used automatically and
    is SECRET. Chosen files can still use its documents."""

    __tablename__ = "knowledge_scopes"

    collection: Mapped[str] = mapped_column(String(260), primary_key=True)
    auto_use: Mapped[bool] = mapped_column(Boolean, default=False)
    # One of the five codes of ``aios_backend.library.levels``; None is SECRET (R2).
    level: Mapped[str | None] = mapped_column(String(32), nullable=True)


class KnowledgeCollectionSummary(Base):
    """What a collection holds, written by the local model from its documents' gists (B11) and
    kept ready for a question such as "give me a summary of all my documents"."""

    __tablename__ = "knowledge_collection_summaries"

    collection: Mapped[str] = mapped_column(String(260), primary_key=True)
    summary: Mapped[str] = mapped_column(Text)
    docs: Mapped[int] = mapped_column(Integer)  # how many gists it was made from
    made_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class MessageSource(Base):
    """A passage an answer was written from (whole-library spec R5, F5): saved with the message,
    so its sources are still there after a restart. Gone with the message, and with the document
    (R8, T14: a removed document appears in no later answer)."""

    __tablename__ = "message_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[str] = mapped_column(
        ID, ForeignKey("messages.id", ondelete="CASCADE"), index=True
    )
    doc_id: Mapped[str] = mapped_column(
        ID, ForeignKey("knowledge_docs.id", ondelete="CASCADE"), index=True
    )
    n: Mapped[int] = mapped_column(Integer)  # the number the answer cites it by: [1]
    page: Mapped[int] = mapped_column(Integer)
    place: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)


class KnowledgeCheck(Timestamps, Base):
    """A check across many files (whole-library spec B12, F11): a background job that reads each
    matching file and keeps what it finds, with sources. ``status``: running | paused | stopped |
    done. Its results are kept when it is stopped."""

    __tablename__ = "knowledge_checks"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        ID, ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    message_id: Mapped[str] = mapped_column(ID)  # the quick answer it was offered under
    question: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))
    doc_ids: Mapped[str] = mapped_column(Text)  # JSON list, in reading order
    done: Mapped[int] = mapped_column(Integer, default=0)
    findings: Mapped[str] = mapped_column(Text, default="[]")  # JSON list of {doc_id, n, text}
    result_message_id: Mapped[str | None] = mapped_column(ID, nullable=True)


class KnowledgeVector(Base):
    """The meaning of a passage (whole-library spec B5): 384 numbers from the search model, kept
    in the encrypted chats.db like the text itself (R8: research has rebuilt passages from their
    vectors) and gone with the passage. ``model`` names the model that made it (C11): vectors of
    another model are made again in the background."""

    __tablename__ = "knowledge_vectors"

    passage_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("knowledge_passages.id", ondelete="CASCADE"), primary_key=True
    )
    model: Mapped[str] = mapped_column(String(64))
    vector: Mapped[bytes] = mapped_column(LargeBinary)  # float32, little-endian


class KnowledgePassage(Base):
    """A short passage of a document in My secure knowledge (whole-library spec B3): about 200
    words that keep their place (page) and start with a line naming the file, so search finds a
    file by its name too. Made when the document is read, gone with it (R8). The FTS5 keyword
    index ``knowledge_search`` follows this table through triggers (migration 0024)."""

    __tablename__ = "knowledge_passages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doc_id: Mapped[str] = mapped_column(
        ID, ForeignKey("knowledge_docs.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(Integer)  # its place in the document, from 0
    page: Mapped[int] = mapped_column(Integer)  # the page it is on, from 1
    place: Mapped[str] = mapped_column(String(200))  # how a source names it: "page 4"
    text: Mapped[str] = mapped_column(Text)


class KnowledgeFind(Base):
    """A private detail in a document (Document masking specs v1.0, B4), in the encrypted chats.db
    only, and gone with the document (R15). Found by AIOS: where it stands in its passage. Found
    by the person: a correction for the whole document, with no passage, so it stays when the
    document is read or checked again (F5): the value is always hidden, or (``hidden`` off) it is
    no private detail."""

    __tablename__ = "knowledge_finds"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doc_id: Mapped[str] = mapped_column(
        ID, ForeignKey("knowledge_docs.id", ondelete="CASCADE"), index=True
    )
    passage_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("knowledge_passages.id", ondelete="CASCADE"), nullable=True, index=True
    )
    start: Mapped[int] = mapped_column(Integer, default=0)
    end: Mapped[int] = mapped_column(Integer, default=0)
    kind: Mapped[str] = mapped_column(String(32))
    value: Mapped[str] = mapped_column(Text)
    found_by: Mapped[str] = mapped_column(String(8))  # aios | person
    hidden: Mapped[bool] = mapped_column(Boolean, default=True)


class Skill(Timestamps, Base):
    """A skill added to the AI: one from the AIOS list or one from a ``.aios-skill`` file.

    Read by the skills app (add, switch, remove) and by chat (an enabled skill's instruction goes
    with every question). The instruction is kept here so chat never needs the skills app.
    """

    __tablename__ = "skills"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    line: Mapped[str] = mapped_column(String(300))
    detail: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(32))
    publisher: Mapped[str] = mapped_column(String(120))
    licence: Mapped[str] = mapped_column(String(64))
    open_source: Mapped[bool] = mapped_column(Boolean, default=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    version: Mapped[str] = mapped_column(String(32))
    uses: Mapped[str] = mapped_column(Text)  # a JSON list of plain sentences
    example: Mapped[str] = mapped_column(String(500))
    instruction: Mapped[str] = mapped_column(Text)
    own: Mapped[bool] = mapped_column(Boolean, default=False)  # added from a file
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class LinkedResource(Timestamps, Base):
    """A cloud AI model linked on the Resources page. Shared: the resources app links it and shows
    its usage, chat stops sending once its monthly limit is reached. Its API key is not here: it
    lives only in the OS key store (``aios_backend.linked_config.key_name``, invariant 3)."""

    __tablename__ = "linked_resources"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # Monthly spending limit; None: no limit was set.
    monthly_limit: Mapped[float | None] = mapped_column(Float, nullable=True)
    # What the company charges per million tokens read (in) and written (out); None: not set,
    # only tokens are counted. Set by an operator (``aios-backend resource price``).
    price_in: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_out: Mapped[float | None] = mapped_column(Float, nullable=True)
    # The chat models its key can use, as the provider listed them at link time: a JSON list of
    # model ids (None: not known; the resource's own models are offered).
    models: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A web search service's search language (Staan's market, Brave's search_lang); None for a
    # model, or the service's default.
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)


class WebSearch(Base):
    """One search sent to a web search service (B8): it counts once towards the month's usage
    and the monthly limit, and its words and pages stay with the answer that used them. Kept
    when the conversation or the message goes (``SET NULL``): the month's count must not drop.
    Never the page text, only each page's title and address."""

    __tablename__ = "web_searches"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    service: Mapped[str] = mapped_column(String(32), index=True)  # staan | brave
    conversation_id: Mapped[str | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # The answer that used it, set when the answer is written; None until then, or for the key
    # check made when the service was linked.
    message_id: Mapped[str | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), nullable=True, index=True
    )
    words: Mapped[str] = mapped_column(Text)  # exactly what was sent, after the person's check
    pages: Mapped[str] = mapped_column(Text, default="[]")  # JSON: [{"title", "url"}]
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class LinkedModelPrice(Timestamps, Base):
    """What the company charges for one model of a linked resource (Claude Opus, GPT-6.2 Sol, ...),
    per million tokens read (in) and written (out). A model without a row is charged at its
    resource's price (``LinkedResource``). Set by an operator (``aios-backend resource price
    --model``); kept when the resource is unlinked and linked again."""

    __tablename__ = "linked_model_prices"

    model_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    resource_id: Mapped[str] = mapped_column(String(64))
    price_in: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_out: Mapped[float | None] = mapped_column(Float, nullable=True)


class MaskingTerm(Timestamps, Base):
    """A word a workspace always hides from linked third-party AI models (client names, project
    codenames: kind ``hide``) or never hides (a public name the question is about: kind
    ``allow``). Prompt masking, spec section 6 layer C. Shared: settings edits the lists, chat and
    media read them. Kept only here, in the encrypted chats.db; never logged or sent."""

    __tablename__ = "masking_terms"
    __table_args__ = (Index("ix_masking_terms_workspace_kind", "workspace_id", "kind"),)

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(ENUM)  # hide | allow
    term: Mapped[str] = mapped_column(String(200))


class SavedResult(Timestamps, Base):
    """The record of a Saved result (My secure knowledge v1.1, B14): the result of a conversation,
    or one answer, put into the library. The text the library searches is the knowledge document
    itself (``doc_id``, kind "Saved result", B13); this row says where it came from and what the
    person kept. Gone with its document (B23); kept when the conversation goes (R20, C18).

    ``kind``: conversation | answer. ``summary``: JSON {asked, concluded, decided, still_open}, or
    None for a saved answer or when nothing was concluded. ``summary_by``: aios | person | none.
    ``answers``: JSON [{message_id, question, answer}], kept word for word (F16). ``unticked``: JSON
    of the answers and sources the person left out, kept for Update (C19)."""

    __tablename__ = "saved_results"

    doc_id: Mapped[str] = mapped_column(
        ID, ForeignKey("knowledge_docs.id", ondelete="CASCADE"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(String(16))
    conversation_id: Mapped[str | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    message_id: Mapped[str | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), nullable=True, index=True
    )
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), nullable=True
    )
    project_name: Mapped[str] = mapped_column(String(200), default="")
    conversation_title: Mapped[str] = mapped_column(String(500), default="")
    # The last message the save covers (C19: newer messages are counted after it), and how many.
    covers_until: Mapped[str | None] = mapped_column(String(36), nullable=True)
    covers_count: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_by: Mapped[str] = mapped_column(String(16), default="none")
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    answers: Mapped[str] = mapped_column(Text, default="[]")
    unticked: Mapped[str] = mapped_column(Text, default="[]")


class SavedResultSource(Base):
    """A source a Saved result was based on (B15, F17, F18): a document in the library, linked to
    the copy that was used and its places (R18: never a second copy), or a web page as its title,
    address, service, date and the words searched (R19). A removed document leaves the row with
    no ``doc_id``: the saved result shows that a source was removed (C16, T28)."""

    __tablename__ = "saved_result_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    saved_id: Mapped[str] = mapped_column(
        ID, ForeignKey("saved_results.doc_id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16))  # document | web
    doc_id: Mapped[str | None] = mapped_column(
        ID, ForeignKey("knowledge_docs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(500), default="")
    places: Mapped[str] = mapped_column(Text, default="[]")  # JSON: ["page 4", "Decisions"]
    passages: Mapped[int] = mapped_column(Integer, default=0)
    group_key: Mapped[str | None] = mapped_column(String(260), nullable=True)  # C17
    service: Mapped[str | None] = mapped_column(String(32), nullable=True)
    url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    words: Mapped[str | None] = mapped_column(Text, nullable=True)
    searched_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class ChatFile(Base):
    """A file added to a conversation (Files in a conversation v1.0, B4, R8). Only the text AIOS
    read is kept, never the file. Kept apart from My secure knowledge (R4): the code that would
    send to a linked model reads this table, never ``knowledge_docs``. Gone with its conversation
    (R9, B13). ``status``: reading | ready | failed."""

    __tablename__ = "chat_files"
    __table_args__ = (Index("ix_chat_files_conversation", "conversation_id", "added_at"),)

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(260))
    kind: Mapped[str] = mapped_column(String(32))
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    pages: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text: Mapped[str] = mapped_column(Text, default="")
    content_hash: Mapped[str] = mapped_column(String(64), default="")  # C3
    path: Mapped[str] = mapped_column(String(1024), default="")  # for Also keep (F10, C18)
    status: Mapped[str] = mapped_column(ENUM, default="reading")
    problem: Mapped[str | None] = mapped_column(String(300), nullable=True)  # F4, in a sentence
    has_secret: Mapped[bool] = mapped_column(Boolean, default=False)  # R6, C12
    # Its private details (JSON, value -> kind) and the detector that found them (Document masking
    # specs B19): hidden wherever they stand when the file goes to a linked model.
    finds: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    detector: Mapped[str | None] = mapped_column(String(80), nullable=True)
    kept_doc_id: Mapped[str | None] = mapped_column(ID, nullable=True)  # F10: also in the library
    added_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class MessageFile(Base):
    """A file a question was asked with (F7, F8, F9): its name stays when the file is removed
    (C19), the text never does. ``read``: what the answer was given, as the line under it says
    ("Read in full", "pages 7, 8 and 12 of 42"); empty when it was not used."""

    __tablename__ = "message_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[str] = mapped_column(
        ID, ForeignKey("messages.id", ondelete="CASCADE"), index=True
    )
    file_id: Mapped[str | None] = mapped_column(
        ID, ForeignKey("chat_files.id", ondelete="SET NULL"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(260))
    kind: Mapped[str] = mapped_column(String(32))
    read: Mapped[str] = mapped_column(String(300), default="")


class Document(Timestamps, Base):
    """A document the AI wrote in a conversation (Documents as output v1.0, B2, D5, R6): kept as
    text in the encrypted chats.db, never as a file. A file is built from it only when the person
    saves a copy. Gone with its conversation (R13). ``kind``: document | presentation;
    ``file_type``: docx | xlsx | pdf | pptx, what was asked for; ``status``: plan | writing |
    stopped (shown as Not finished) | done | failed. ``plan``: JSON list of the sections or slides
    the person agreed to, each ``{"title", "note"}``. ``request`` is what the person asked for."""

    __tablename__ = "documents"
    __table_args__ = (Index("ix_documents_conversation", "conversation_id", "created_at"),)

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    # The answer that shows the card; the document stays if that message goes.
    message_id: Mapped[str | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), nullable=True, index=True
    )
    kind: Mapped[str] = mapped_column(ENUM, default="document")
    file_type: Mapped[str] = mapped_column(ENUM, default="docx")
    title: Mapped[str] = mapped_column(String(300))
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Who it is for, from the plan ("for the board"): under the title with the date (D9).
    audience: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(ENUM, default="plan")
    plan: Mapped[str] = mapped_column(Text, default="[]")
    request: Mapped[str] = mapped_column(Text, default="")
    # Written from My secure knowledge (R5, C15): only the AI on this computer may write it.
    from_knowledge: Mapped[bool] = mapped_column(Boolean, default=False)
    provider: Mapped[str | None] = mapped_column(ENUM, nullable=True)
    model_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=0)  # the newest version's number
    # What the parts are written from (B11): JSON ``{"knowledge_ids", "mode", "attachment_ids"}``
    # as the request chose them; ids only, never text.
    material: Mapped[str] = mapped_column(Text, default="{}")
    # Allow once was given for this document (R4): asked once, with the cost of all its requests.
    allowed: Mapped[bool] = mapped_column(Boolean, default=False)


class DocumentVersion(Base):
    """One version of a document (F10, F11): its sections as the Markdown answers use, the sources
    found by code (B12) and what was left out (F13). The last 10 are kept; deleting the document
    removes them all (R13). ``sections``: JSON list of ``{"title", "text"}``; ``sources``: JSON
    list of ``{"title", "place", "url"}``; ``notes``: JSON object of counts and figures."""

    __tablename__ = "document_versions"
    __table_args__ = (Index("ix_document_versions_document", "document_id", "number", unique=True),)

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    sections: Mapped[str] = mapped_column(Text, default="[]")
    sources: Mapped[str] = mapped_column(Text, default="[]")
    notes: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class DrawnCollection(Base):
    """A collection of My secure knowledge that an answer or a document in a conversation was
    written from (Mobile and Desktop Connectivity v1.1, MOB-KNOW-06). Kept with the conversation
    after the document is removed, so a phone that may not use the collection never sees the
    conversation. ``collection`` is ``UNKNOWN`` when it could not be told (its document was
    already gone): such a conversation is shown on no phone. Written by chat, read by devices."""

    __tablename__ = "drawn_collections"
    __table_args__ = (
        Index(
            "ix_drawn_collections_unique",
            "conversation_id",
            "message_id",
            "collection",
            unique=True,
        ),
    )

    UNKNOWN = "?"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(
        ID, ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    # The answer it was written for. No foreign key: an answer asked again keeps its earlier
    # versions' text (previous_versions), so the record outlives the row.
    message_id: Mapped[str] = mapped_column(ID)
    collection: Mapped[str] = mapped_column(String(260))
