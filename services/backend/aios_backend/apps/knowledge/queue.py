"""The background queue of My secure knowledge (whole-library spec v1.0, B1).

Adding files returns at once: they are copied in and wait here. One thread reads them one by one,
oldest first, and records each stage (Waiting, Reading, then Ready or the reason it could not be
read), so the window shows how far it got (F10). A file left Reading when the app stopped is read
again after a restart. Removing a file while it waits or is read removes it (R8): its reading is
then dropped.

Only this computer is involved; logs hold event names and counts, never a name or a word (SR-07).
"""

import threading

from aios_backend.apps.knowledge import service
from aios_common.logging import get_logger, log_event
from db.session import Database

log = get_logger("knowledge")


class ReadingQueue:
    """``poll``: how often it looks for waiting files when nothing woke it."""

    def __init__(self, db: Database, poll: float = 5.0) -> None:
        self._db = db
        self._poll = poll
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="aios-knowledge", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def wake(self) -> None:
        """Files were added: look now instead of at the next poll."""
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                worked = self.step()
            except Exception as exc:  # removed meanwhile, or chats.db busy: tried again
                log_event(log, "knowledge_read_failed", error_code=type(exc).__name__)
                worked = False
            if not worked:
                self._wake.wait(self._poll)
                self._wake.clear()

    def step(self) -> bool:
        """Read the next waiting file. True if there was one."""
        with self._db.session() as session:
            doc = service.next_waiting(session)
            if doc is None:
                return False
            doc_id = doc.id
            doc.status = service.READING
            session.commit()
        with self._db.session() as session:
            doc = service.get_doc(session, doc_id)
            if doc is None:  # removed while it waited
                return True
            service.read_doc(session, doc)
            session.commit()
        return True

    def drain(self, limit: int = 100_000) -> int:
        """Read every waiting file now (tests, and a library opened without the thread)."""
        done = 0
        while done < limit and self.step():
            done += 1
        return done
