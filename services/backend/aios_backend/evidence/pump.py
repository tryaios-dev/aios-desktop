"""Send queued evidence to the writer and keep its replies in chats.db (F-05).

Order of every action (MVP 16, F-05): the app does the action, writes its local state and the
full event draft to ``evidence_outbox`` in the same transaction; this pump then sends the draft to
the writer under its ``event_id`` as intent id. The writer treats a repeated intent id as the same
event, so a retry after a timeout or a crash can never create a second event. On the writer's
receipt the row gets its ``seq`` and chain hashes (``evidence_receipts``); until then the event
shows as pending. The pump runs at start-up, then as soon as a transaction that queued evidence
commits; while events wait or the writer is down it looks every second, so whatever is left in the
outbox when the writer comes back is replayed in order. With nothing queued it rests and looks
again every ``IDLE_S`` (Ready for testing R1: at rest means at rest).
"""

import asyncio
import json
import threading
from datetime import datetime
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy import event as orm_events
from sqlalchemy.orm import Session

from aios_backend.apps.evidence import service as evidence
from aios_backend.apps.evidence.models import EvidenceCheckpoint
from aios_backend.components import Components, ComponentState
from aios_backend.evidence.client import WriterClient, WriterUnavailable
from aios_common.canonical import utc_time
from aios_common.logging import get_logger, log_event
from db import lookups
from db.base import utcnow
from db.models import EvidenceOutbox
from db.session import Database

BATCH = 200
INTERVAL_S = 1.0  # while events wait or the writer does not answer
IDLE_S = 30.0  # nothing queued: look again after this long, or as soon as an event is queued
# The writer writes these itself (a continuation on restore); drafts of them are never sent.
WRITER_ONLY = ("continuation",)

log = get_logger("evidence")
# One drain at a time in this process: the pump's (in a worker thread, which a cancelled task does
# not stop) and the shutdown checkpoint's would otherwise mirror the same checkpoint twice.
_draining = threading.RLock()


def _intent(row: EvidenceOutbox) -> dict[str, Any]:
    return {
        "intent_id": row.event_id,
        "type": row.type,
        "time": utc_time(row.time),
        "body": json.loads(row.body),
        "project_id": row.project_id,
        "conversation_id": row.conversation_id,
    }


def _mirror_checkpoints(session: Session, writer: WriterClient) -> None:
    last = session.scalar(select(func.max(EvidenceCheckpoint.seq_to)))
    known = set(session.scalars(select(EvidenceCheckpoint.id)))
    previous = -1 if last is None else int(last)
    for cp in writer.checkpoints(from_seq=None if last is None else int(last)):
        cp_id = f"{cp['seq']}-{cp['key_id'][:16]}"
        if cp_id in known:
            previous = max(previous, cp["seq"])
            continue
        evidence.record_checkpoint(
            session,
            cp_id,
            epoch=cp["epoch"],
            seq_from=min(previous + 1, cp["seq"]),
            seq_to=cp["seq"],
            root_hash=cp["event_hash"],
            signer_key_id=cp["key_id"],
            signature=cp["sig"],
        )
        known.add(cp_id)
        previous = max(previous, cp["seq"])


def _adopt_writer_events(session: Session, writer: WriterClient) -> None:
    """A restore makes the writer write a ``continuation`` itself; the backend queued a mirror
    row for it. Match pending mirror rows to the writer's continuation events, in order."""
    pending = session.scalars(
        select(EvidenceOutbox)
        .where(EvidenceOutbox.seq.is_(None), EvidenceOutbox.type.in_(WRITER_ONLY))
        .order_by(EvidenceOutbox.id)
    ).all()
    if not pending:
        return
    last = session.scalar(select(func.max(EvidenceOutbox.seq)))
    found = [
        e
        for e in writer.events(after_seq=None if last is None else int(last))
        if e["event"]["type"] in WRITER_ONLY
    ]
    for row, event in zip(pending, found, strict=False):
        evidence.record_append(
            session,
            row.id,
            event["seq"],
            event["epoch"],
            event["event"]["prev_hash"],
            event["event_hash"],
        )


def drain(db: Database, writer: WriterClient, batch: int = BATCH) -> int:
    """Send up to ``batch`` pending events; return how many were appended. Raises
    ``WriterUnavailable`` when the writer cannot be reached; nothing is lost then."""
    with _draining:
        return _drain(db, writer, batch)


def _drain(db: Database, writer: WriterClient, batch: int) -> int:
    with db.session() as session:
        identity = lookups.store_identity(session)
        if identity is None:
            return 0  # no store yet: nothing can be chained
        status = writer.status()
        if status.get("stream_id") is None:
            status = writer.init_stream(identity[0])
        _adopt_writer_events(session, writer)
        rows = session.scalars(
            select(EvidenceOutbox)
            .where(EvidenceOutbox.seq.is_(None), EvidenceOutbox.type.not_in(WRITER_ONLY))
            # The chain must start with store_created (genesis), but first run queues events
            # before the store exists (a model downloaded in setup step 3, the store created in
            # step 5): send store_created first, the rest in the order they were recorded.
            .order_by(case((EvidenceOutbox.type == "store_created", 0), else_=1), EvidenceOutbox.id)
            .limit(batch)
        ).all()
        if rows:
            reply = writer.append([_intent(r) for r in rows])
            receipts = {r["intent_id"]: r for r in reply["receipts"]}
            for row in rows:
                r = receipts[row.event_id]
                evidence.record_append(
                    session, row.id, r["seq"], r["epoch"], r["prev_hash"], r["event_hash"]
                )
            status = reply["status"]
        _mirror_checkpoints(session, writer)
        evidence.record_writer_report(
            session,
            status.get("device_id"),
            status.get("epoch"),
            status.get("prior_tip_hash"),
            status.get("tip_hash"),
        )
        session.commit()
        return len(rows)


def shutdown_checkpoint(db: Database, writer: WriterClient) -> None:
    """IPC-52: flush what is queued, then have the writer sign the tip."""
    with _draining:
        drain(db, writer)
        writer.checkpoint()
        with db.session() as session:
            _mirror_checkpoints(session, writer)
            session.commit()


def waiting(db: Database, before: datetime | None = None) -> int:
    """Events still waiting for the writer (``before``: only those queued before that time).
    None waiting while no store exists yet: first-run events wait for it, not for the writer."""
    with db.session() as session:
        if lookups.store_identity(session) is None:
            return 0
        query = (
            select(func.count())
            .select_from(EvidenceOutbox)
            .where(EvidenceOutbox.seq.is_(None), EvidenceOutbox.type.not_in(WRITER_ONLY))
        )
        if before is not None:
            query = query.where(EvidenceOutbox.time < before)
        return int(session.scalar(query) or 0)


async def _count(db: Database, before: datetime | None = None) -> int:
    try:
        return await asyncio.to_thread(waiting, db, before)
    except Exception:  # the store is locked: treated as nothing waiting
        return 0


#: When this backend process started (this module is imported at start-up): events queued before
#: it were left by the last run, which ends by flushing what it can, so the writer was down then.
PROCESS_START = utcnow()


class _Waiters:
    """Wakes the running pumps when a transaction that queued evidence commits. A commit can come
    from any thread (requests run in a thread pool), so each pump's event is set on its own loop."""

    def __init__(self) -> None:
        self._pumps: list[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = []

    def add(self) -> asyncio.Event:
        woken = asyncio.Event()
        self._pumps.append((asyncio.get_running_loop(), woken))
        return woken

    def remove(self, woken: asyncio.Event) -> None:
        self._pumps = [(loop, e) for loop, e in self._pumps if e is not woken]

    def wake(self) -> None:
        for loop, woken in list(self._pumps):
            if not loop.is_closed():
                loop.call_soon_threadsafe(woken.set)


_waiters = _Waiters()
_QUEUED = "aios_evidence_queued"


@orm_events.listens_for(Session, "before_flush")
def _note_queued(session: Session, _ctx: object, _instances: object) -> None:
    if any(isinstance(obj, EvidenceOutbox) for obj in session.new):
        session.info[_QUEUED] = True


@orm_events.listens_for(Session, "after_commit")
def _wake_after_commit(session: Session) -> None:
    if session.info.pop(_QUEUED, False):
        _waiters.wake()


@orm_events.listens_for(Session, "after_rollback")
def _forget_after_rollback(session: Session) -> None:
    session.info.pop(_QUEUED, None)


async def _rest(woken: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(woken.wait(), seconds)
    except TimeoutError:
        pass
    woken.clear()


async def run(
    db: Database,
    writer: WriterClient,
    components: Components,
    left_before: datetime | None = None,
) -> None:
    """Background loop for the app's lifetime. A writer that does not answer marks the
    component failed (shown in Settings > Health); events stay pending and are retried.

    Events that had to wait (queued while the writer was down, or left from the last run, which
    ends by flushing everything it can) set ``components.evidence_caught_up_at`` once they are
    all recorded, so the window can say "Activity recording has caught up". ``left_before``:
    events queued before then count as left from the last run (default: this process's start)."""
    woken = _waiters.add()
    try:
        await _pump(db, writer, components, left_before, woken)
    finally:
        _waiters.remove(woken)


async def _pump(
    db: Database,
    writer: WriterClient,
    components: Components,
    left_before: datetime | None,
    woken: asyncio.Event,
) -> None:
    backlog = await _count(db, before=left_before or PROCESS_START) > 0
    while True:
        busy = True  # events still wait, or the writer must be asked again soon
        try:
            sent = await asyncio.to_thread(drain, db, writer)
            components.evidence_writer = ComponentState.OK
            busy = sent > 0 or backlog
            if backlog and sent < BATCH and await _count(db) == 0:
                backlog = False
                components.evidence_caught_up_at = utcnow()
                log_event(log, "writer_caught_up")
        except WriterUnavailable as exc:
            if components.evidence_writer is not ComponentState.FAILED:
                log_event(log, "writer_unavailable", error_code=exc.code, status=exc.status)
            components.evidence_writer = ComponentState.FAILED
            backlog = backlog or await _count(db) > 0
            sent = 0
        except Exception as exc:  # e.g. the store is locked: retry later
            log_event(log, "pump_error", error_code=type(exc).__name__)
            components.evidence_writer = ComponentState.DEGRADED
            sent = 0
        if sent >= BATCH:
            await asyncio.sleep(0)
        elif busy:
            await _rest(woken, INTERVAL_S)
        else:
            await _rest(woken, IDLE_S)
