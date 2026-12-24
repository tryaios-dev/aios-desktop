"""The private details of each document, and whether it may leave this computer (Document masking
specs v1.0, B3 to B6, B15, B16, B20).

* ``DetailsCheck`` finds them in the background, a document at a time, passage by passage, giving
  way to answers. It keeps them with the document, with the version of the detector that found
  them. With another detector the document is checked again, and may not leave until then (R5).
* A document with a password or key, or with ``HEALTH_HOLD`` different health terms, stays here
  until the person releases it (``stays``). The person can keep any document here.
* Corrections: a detail the person hides, or a find they switch off. By value, for the whole
  document, so they hold when it is read or checked again (F5).

Values are content: in the encrypted chats.db only, never logged or put in an event (R14).
"""

import threading
from collections.abc import Callable, Iterable

from sqlalchemy.orm import Session

from aios_backend import linked_config
from aios_backend.apps.knowledge import repository as repo
from aios_backend.apps.knowledge.schemas import PrivateDetailsOut, PrivateFindOut, PrivateOut
from aios_backend.errors import AppError, not_found
from aios_backend.library import door
from aios_backend.privacy import documents, policy, rules
from aios_backend.privacy.detect import CATEGORIES, always_hidden
from aios_backend.runtime import Generations
from aios_common.logging import get_logger, log_event
from db.models import KnowledgeDoc
from db.session import Database

log = get_logger("knowledge.finds")

HEALTH_HOLD = 3  # different health terms in one document (spec: starting number)
LISTED = 500  # different values listed for one document; the counts are always complete
CONTEXT = 90  # characters shown before and after a find


def reasons(found: Iterable[tuple[str, str]]) -> str | None:
    """Why a document with these finds (kind, value) stays on this computer (B15)."""
    finds = list(found)
    why = []
    if any(kind in rules.LOCKED or always_hidden(kind, value) for kind, value in finds):
        why.append("password")
    if len({value.casefold() for kind, value in finds if kind == "HEALTH"}) >= HEALTH_HOLD:
        why.append("health")
    return ",".join(why) or None


def checked(doc: KnowledgeDoc) -> bool:
    return doc.detector == documents.version()


def stays(doc: KnowledgeDoc) -> list[str]:
    """Why the document stays on this computer; empty when nothing holds it back."""
    return door.held_back(doc.held, doc.released, doc.kept)


def private_out(doc: KnowledgeDoc, counts: dict[str, int] | None) -> PrivateOut:
    order = {kind: n for n, kind in enumerate(CATEGORIES)}
    return PrivateOut(
        checked=checked(doc),
        counts=dict(sorted((counts or {}).items(), key=lambda c: order.get(c[0], len(order)))),
        stays=stays(doc),
        held=doc.held.split(",") if doc.held else [],
        released=doc.released,
        kept=doc.kept,
    )


# ------------------------------------------------------------------ the check
def _find(rows: list[repo.PassageRow], name: str, kind: str) -> Iterable[list[repo.FindRow]]:
    """The finds of each passage, one passage at a time. The line naming the file is left out: it
    is never sent (B8)."""
    for row in rows:
        body = door.body(name, row.place, row.text)
        at = len(row.text) - len(body)
        yield [
            repo.FindRow(row.id, at + start, at + end, category, body[start:end])
            for start, end, category in documents.find(body, kind in documents.SHEETS)
        ]


def _keep(
    session: Session, doc_id: str, rows: list[repo.PassageRow], found: list[repo.FindRow], by: str
) -> None:
    """Keep what one check found, unless the document was removed or read again meanwhile."""
    doc = repo.get(session, doc_id)
    if doc is None or repo.passage_ids(session, doc_id) != [r.id for r in rows]:
        return
    repo.replace_finds(session, doc_id, found)
    held = reasons((f.kind, f.value) for f in found)
    if set((held or "").split(",")) - set((doc.held or "").split(",")) - {""}:
        doc.released = False  # a release covers only the reasons the person was shown
        repo.record_event(
            session,
            "knowledge_held",
            actor="app",
            body={"doc_id": doc_id, "reason": (held or "").replace(",", "-")},
        )
    doc.held, doc.detector = held, by
    session.flush()


def check_switched_on(session: Session) -> None:
    """Check the documents of the collections a linked model may use, now (tests and development,
    which have no background thread)."""
    by = documents.version()
    for doc_id in repo.unchecked(session, by, switched_on=True):
        doc = repo.get(session, doc_id)
        if doc is not None:
            rows = repo.passages_of(session, doc_id)
            _keep(session, doc_id, rows, sum(_find(rows, doc.name, doc.kind), []), by)


class DetailsCheck:
    """Checks the library in the background (B20), the collections switched on first. ``wanted``:
    whether an AI model is linked. Without one only the collections switched on are checked: for a
    library nobody means to use with a linked model, the names model, a few hundred megabytes, is
    not loaded."""

    def __init__(
        self,
        db: Database,
        generations: Generations,
        wanted: Callable[[], bool] = linked_config.any_linked,
        poll: float = 5.0,
    ) -> None:
        self._db = db
        self._generations = generations
        self._wanted = wanted
        self._poll = poll
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._failed: set[tuple[str, str]] = set()  # not tried again until the next start

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="aios-details", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def wake(self) -> None:
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                worked = self.step()
            except Exception as exc:  # chats.db busy: tried again
                log_event(log, "details_check_failed", error_code=type(exc).__name__)
                worked = False
            if not worked:
                self._wake.wait(self._poll)
                self._wake.clear()

    def step(self) -> bool:
        """Check the next document. True if there was one."""
        if rules.documents_locked() or self._generations.busy():
            return False
        by, switched_on = documents.version(), not self._wanted()
        with self._db.session() as session:
            failed = {doc_id for doc_id, version in self._failed if version == by}
            waiting = repo.unchecked(session, by, switched_on)
            doc_id = next((d for d in waiting if d not in failed), None)
            doc = repo.get(session, doc_id) if doc_id is not None else None
            if doc_id is None or doc is None:
                return False
            name, kind = doc.name, doc.kind
            rows = repo.passages_of(session, doc_id)
        found: list[repo.FindRow] = []
        try:
            for some in _find(rows, name, kind):
                found += some
                while self._generations.busy() and not self._stop.wait(0.2):
                    pass  # the person's answer comes first
                if self._stop.is_set():
                    return False
        except Exception as exc:  # it stays unchecked, so it stays here; the others go on
            self._failed.add((doc_id, by))
            log_event(log, "details_check_failed", error_code=type(exc).__name__)
            return True
        with self._db.session() as session:
            _keep(session, doc_id, rows, found, by)
            session.commit()
        return True


# ------------------------------------------------------------------ what the person sees and decides
def _doc(session: Session, doc_id: str) -> KnowledgeDoc:
    doc = repo.get(session, doc_id)
    if doc is None:
        raise not_found("document")
    return doc


def details(session: Session, doc_id: str) -> PrivateDetailsOut:
    """What AIOS found in a document (F3, F4): each value once, where it first stands."""
    doc = _doc(session, doc_id)
    corrections = {c.value.casefold(): c for c in repo.corrections(session, doc_id)}
    fixed = policy().fixed
    out: dict[tuple[str, str], PrivateFindOut] = {}
    for f, place, text in repo.finds_with_text(session, doc_id):
        key = (f.kind, f.value.casefold())
        if key in out:
            out[key].times += 1
            continue
        start = max(text.index("\n") + 1 if "\n" in text[: f.start] else 0, f.start - CONTEXT)
        correction = corrections.get(key[1])
        out[key] = PrivateFindOut(
            value=f.value,
            kind=f.kind,
            hidden=correction is None or correction.hidden or fixed(f.kind, f.value),
            by="aios",
            locked=fixed(f.kind, f.value),
            place=place,
            before=text[start : f.start],
            after=text[f.end : f.end + CONTEXT],
        )
    found = {value for _, value in out}
    by_person = [
        PrivateFindOut(value=c.value, kind=c.kind, by="person")
        for value, c in corrections.items()
        if c.hidden and value not in found
    ]
    finds = [*by_person, *out.values()]
    return PrivateDetailsOut(doc_id=doc.id, total=len(finds), finds=finds[:LISTED])


def correct(session: Session, doc_id: str, value: str, hidden: bool | None) -> PrivateDetailsOut:
    """Hide what AIOS missed, or unhide a wrong find, in the whole document (F4, F5). None: as
    AIOS found it. A password or key cannot be unhidden (R4)."""
    doc = _doc(session, doc_id)
    clean = " ".join(value.split())
    if not clean or clean.casefold() not in " ".join(doc.text.split()).casefold():
        raise AppError("value_not_in_document", 400)
    kinds = repo.kinds_of(session, doc_id, clean)
    fixed = policy().fixed
    if hidden is False and any(fixed(kind, clean) for kind in (*kinds, "TERM", "URL")):
        raise AppError("masking_value_locked", 400)
    repo.set_correction(session, doc_id, clean, kinds[0] if kinds else "TERM", hidden)
    return details(session, doc_id)


def set_linked(
    session: Session, doc_id: str, released: bool | None, kept: bool | None
) -> KnowledgeDoc:
    """Release a held-back document, or keep any document on this computer (F7)."""
    doc = _doc(session, doc_id)
    before = stays(doc)
    if released is not None:
        doc.released = released and doc.held is not None
    if kept is not None:
        doc.kept = kept
    after = stays(doc)
    if after != before:
        repo.record_event(
            session,
            "knowledge_held" if after else "knowledge_released",
            actor="user",
            body={"doc_id": doc.id, **({"reason": "-".join(after)} if after else {})},
        )
    session.flush()
    return doc
