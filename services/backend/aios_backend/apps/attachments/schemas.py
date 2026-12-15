"""Files of a conversation as the API shows them. Never the text AIOS read (R8): only what the
chips need (F3, F4)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

FileStatus = Literal["reading", "ready", "failed"]


class AddChatFilesIn(BaseModel):
    """Files the person picked, dropped or pasted, each an absolute path. Electron main works
    the paths out; the window passes none of its own (B3)."""

    paths: list[str] = Field(min_length=1, max_length=50)


class ChatFileOut(BaseModel):
    id: str
    conversation_id: str
    name: str
    kind: str
    size_bytes: int
    pages: int | None
    status: FileStatus
    problem: str | None  # F4: why it could not be read, in one sentence
    has_secret: bool  # R6: the chip says that a password or key in it is never sent
    kept: bool  # F10: also in My secure knowledge
    added_at: datetime


class RefusedFileOut(BaseModel):
    """A file that was not added (C3, C4, section 03), with the reason. Nothing of it is kept."""

    name: str
    reason: str


class AddChatFilesOut(BaseModel):
    files: list[ChatFileOut]
    refused: list[RefusedFileOut]


class KeepPathOut(BaseModel):
    """Where the file is on this computer, for Also keep in My secure knowledge (B13). Electron
    main reads it; the window is never given it."""

    path: str


class KeptIn(BaseModel):
    doc_id: str = Field(min_length=1, max_length=64)
