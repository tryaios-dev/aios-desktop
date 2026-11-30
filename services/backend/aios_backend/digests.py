"""Reading whole documents in the background (My secure knowledge, up to 50 pages).

The local model reads a few pages at a time, so a question about a long document is answered
from the pages that match it (``aios_backend.retrieval``). So that nothing in a document is out of
sight, the local model also reads every document once, in the background, section by section
(about 2,000 tokens each): it writes a short note on each section, then an overview of the whole
document from the notes. A question then gets the overview and the notes on every section, plus
the matching pages word for word.

Rules:

* Only on this computer, with the local model chosen in Settings: nothing leaves the computer.
* A person's question always comes first: a section is started only while no answer is being
  generated, so a question waits at most for the section being read.
* Each note is saved as soon as it is written, so reading carries on after a restart.
* Logs hold event names and counts only, never a word of a document (invariant 6).
"""

import json
import threading
from collections.abc import Callable, Iterator
from typing import Any

from sqlalchemy import select

from aios_backend import retrieval
from aios_backend.apps.chat.answers import AnswerSource
from aios_backend.runtime import Generations
from aios_common.logging import get_logger, log_event
from db.lookups import default_model_id
from db.models import KnowledgeDoc
from db.session import Database

SECTION_CHARS = retrieval.SECTION_CHARS
NOTE_CHARS = 600  # a note on a section: about three sentences
OVERVIEW_CHARS = 1_500  # the overview of the whole document

SECTION_PROMPT = (
    'Below is part {part} of {parts} (pages {pages}) of the document "{name}". In at most three '
    "short sentences, say what this part contains. Keep names, numbers, dates and amounts "
    "exactly as written. Do not add anything that is not in the text.\n\n{text}"
)
OVERVIEW_PROMPT = (
    'Below are notes on every part of the document "{name}" ({total} pages), in order. In at '
    "most eight sentences, write an overview of the whole document: what it is for, its main "
    "topics, and its key names, numbers and dates. Use only the notes.\n\n{notes}"
)

log = get_logger("digests")


def _capped(chunks: Iterator[str], limit: int) -> str:
    """The answer text, at most ``limit`` characters: past it the request is closed (the engine
    stops) and the text ends at its last full sentence."""
    parts: list[str] = []
    length = 0
    try:
        for chunk in chunks:
            parts.append(chunk)
            length += len(chunk)
            if length > limit:
                text = "".join(parts)[:limit]
                end = max(text.rfind(". "), text.rfind(".\n"))
                return (text[: end + 1] if end > 0 else text).strip()
    finally:
        close = getattr(chunks, "close", None)
        if callable(close):
            close()
    return "".join(parts).strip()


class Digests:
    """The background reader. ``answers`` gives the answer source in use (the provider router
    once the gateway runs); ``poll`` is how often it looks for a document to read when idle."""

    def __init__(
        self,
        db: Database,
        answers: Callable[[], AnswerSource | None],
        generations: Generations,
        poll: float = 15.0,
    ) -> None:
        self._db = db
        self._answers = answers
        self._generations = generations
        self._poll = poll
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="aios-digests", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                worked = self.step()
            except Exception as exc:  # tried again on the next round
                log_event(log, "document_read_failed", error_code=type(exc).__name__)
                worked = False
            self._stop.wait(0.5 if worked else self._poll)

    def step(self) -> bool:
        """Read one section (or write one overview). True if something was done."""
        if self._generations.busy():
            return False
        answers = self._answers()
        if answers is None:
            return False
        with self._db.session() as session:
            model_id = default_model_id(session)
            doc = session.scalars(
                select(KnowledgeDoc)
                .where(KnowledgeDoc.status == "ready", KnowledgeDoc.overview.is_(None))
                .order_by(KnowledgeDoc.created_at)
                .limit(1)
            ).first()
            if model_id is None or doc is None:
                return False
            doc_id, name, text, pages = doc.id, doc.name, doc.text, doc.pages
            notes: list[dict[str, Any]] = json.loads(doc.notes or "[]")
        if answers.model("local", model_id) is None:
            return False  # no local model can answer now
        parts = retrieval.sections(text, pages, SECTION_CHARS)
        if not parts:
            return self._save(doc_id, len(notes), notes, "The document has no text.")
        if len(notes) < len(parts):
            span, body = parts[len(notes)]
            prompt = SECTION_PROMPT.format(
                part=len(notes) + 1, parts=len(parts), pages=span, name=name, text=body
            )
            note = self._ask(answers, model_id, prompt, NOTE_CHARS)
            return self._save(doc_id, len(notes), [*notes, {"pages": span, "note": note}])
        listed = "\n".join(f"- pages {n.get('pages')}: {n.get('note')}" for n in notes)
        prompt = OVERVIEW_PROMPT.format(
            name=name, total=retrieval.count_pages(text, pages), notes=listed
        )
        overview = self._ask(answers, model_id, prompt, OVERVIEW_CHARS)
        done = self._save(doc_id, len(notes), notes, overview or "(no overview)")
        if done:
            log_event(log, "document_read_in_full", sections=len(parts))
        return done

    def _ask(self, answers: AnswerSource, model_id: str, prompt: str, limit: int) -> str:
        chunks = answers.answer("local", model_id, [{"role": "user", "content": prompt}])
        return _capped(iter(chunks), limit)

    def _save(
        self, doc_id: str, had: int, notes: list[dict[str, Any]], overview: str | None = None
    ) -> bool:
        """Store the notes (and the overview), unless the document was removed or read again
        meanwhile (its notes are then not the ones this round started from)."""
        with self._db.session() as session:
            doc = session.get(KnowledgeDoc, doc_id)
            if doc is None or doc.status != "ready":
                return False
            if len(json.loads(doc.notes or "[]")) != had:
                return False
            doc.notes = json.dumps(notes)
            if overview is not None:
                doc.overview = overview
            session.commit()
        return True
