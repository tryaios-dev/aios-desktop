"""backend.exe entry point (the shipped app). Developers use ``aios-backend serve`` instead.

1. Read the launch handshake from stdin (token never in argv/env). A bad frame exits with
   code 2 before any database is opened, and no READY line is printed.
   Then make new files private (Linux: umask 077) and ask the OS key store once: a key store
   that is missing or stays locked exits with code 5 before anything is written (R3).
2. Load the desktop profile (forced: the environment cannot switch it), set up logging.
   Start evidence-writer.exe (IPC-40) in the background, in the backend's kill-on-close job
   (IPC-50): it starts while the rest of the backend loads (Ready for testing S2).
3. Back up chats.db and run migrations; restore the backup if one fails.
4. Bind 127.0.0.1 (port 0 = the OS picks one) and serve the API (``serving``).
5. Once the writer has started, the pump sends it the queued evidence.
   Start the local AI gateway on its own loopback port (G-01, IPC-02); chat reaches the model
   only through it. Print one READY line with both ports once the servers accept requests.
6. Exit when the parent (Electron main) is gone, so a crashed app cannot leave the backend
   running (IPC-51). The engine dies with the backend through the Job Object (IPC-50).
"""

import os
import sys
import threading
import time
from concurrent.futures import Future

import psutil

from aios_backend.config import Profile, Settings, load
from aios_backend.engine.job import kill_on_close_job
from aios_backend.evidence import process as writer_process
from aios_backend.logging_setup import configure_logging
from aios_backend.startup_timing import Phases, since_process_start_ms
from aios_common import keystore, platforms
from aios_common.handshake import HandshakeError, read_handshake
from aios_common.logging import get_logger, log_event
from aios_common.platforms import ChildJob

EXIT_BAD_HANDSHAKE = 2
EXIT_SCHEMA = 4  # chats.db is newer than this build, or its pre-migration copy failed
EXIT_KEYSTORE = 5  # the OS key store is missing or stays locked: nothing was written (R3)

log = get_logger("api")


def start_writer_early(
    settings: Settings, job: ChildJob
) -> "Future[writer_process.SupervisedWriter]":
    """Start the evidence writer in a thread, so it starts while the backend loads (S2)."""
    starting: Future[writer_process.SupervisedWriter] = Future()

    def run() -> None:
        try:
            # Started again if it exits while the backend runs (crash recovery).
            writer = writer_process.SupervisedWriter(lambda: writer_process.start(settings, job))
        except BaseException as exc:  # WriterStartError: Health shows the writer as failed
            starting.set_exception(exc)
        else:
            starting.set_result(writer)

    threading.Thread(target=run, name="aios-writer-start", daemon=True).start()
    return starting


def _stop_early(starting: "Future[writer_process.SupervisedWriter]", job: ChildJob) -> None:
    """A start that ends here leaves no writer behind."""
    try:
        starting.result(timeout=writer_process.START_TIMEOUT_S).stop()
    except Exception:  # noqa: S110 - it did not start: nothing to stop
        pass
    job.close()


def main() -> None:
    began = time.perf_counter()
    imports_ms = since_process_start_ms()
    try:
        hs = read_handshake()
    except HandshakeError as exc:
        sys.stderr.write(f"backend: handshake rejected: {exc}\n")
        sys.exit(EXIT_BAD_HANDSHAKE)
    platforms.require_shipped().secure_process()
    try:
        keystore.ensure_available()
    except keystore.KeystoreUnavailable:
        sys.stderr.write("backend: the key store is locked or not available\n")
        sys.exit(EXIT_KEYSTORE)
    settings = load(Profile.DESKTOP)
    configure_logging(settings)
    log_event(log, "startup.imports", duration_ms=imports_ms)
    phases = Phases(began)
    phases.mark("startup.handshake")  # the handshake, the key store and the settings
    job = kill_on_close_job()  # the writer dies with the backend (IPC-50)
    writer_starting = start_writer_early(settings, job)

    # The rest of the backend: about a thousand modules, loaded while the writer starts.
    import asyncio

    from aios_backend.serving import serve
    from db import migrate
    from db.session import Database

    phases.mark("startup.load")
    db = Database(settings)
    try:
        migrate.upgrade(db)  # synchronous, before the event loop starts
    except migrate.NewerSchema as exc:
        # An older build on a migrated database: never touch it (E-06). The rollback is the
        # previous installer plus the named pre-migration backup (C-04 rollback procedure).
        log_event(log, "schema_newer_than_build", error_code="schema_newer_than_build")
        name = exc.backup.name if exc.backup else "none"
        sys.stderr.write(f"backend: chats.db is newer than this build; backup: {name}\n")
        _stop_early(writer_starting, job)
        sys.exit(EXIT_SCHEMA)
    except migrate.BackupFailed as exc:
        log_event(log, "backup_failed", error_code=str(exc))
        sys.stderr.write("backend: the pre-migration backup failed; nothing was changed\n")
        _stop_early(writer_starting, job)
        sys.exit(EXIT_SCHEMA)
    phases.mark("startup.migrate")  # the pre-migration backup and the migrations
    try:
        asyncio.run(
            serve(
                settings,
                db,
                hs.api_port,
                parent=psutil.Process(os.getppid()),
                phases=phases,
                writer_starting=writer_starting,
            )
        )
    finally:
        job.close()


if __name__ == "__main__":
    main()
