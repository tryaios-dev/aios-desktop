"""The meaning index of My secure knowledge (whole-library spec v1.0, B5, C4, C11, R1, R8, R10).

A small multilingual model, IBM granite-embedding-97m-multilingual-r2 (Apache 2.0), quantised for
processors, run with ONNX Runtime, makes 384 numbers for each passage and each question; NumPy
compares them exactly (no vector database). A question then finds a passage that says the same
thing in other words, or in another language (C4).

R10: the model is two pinned files with their sizes and SHA-256, downloaded through the network
door like the speech model (``voice.model.ModelDownloader``). Nothing here asks a library to fetch
anything: the tokenizer and the model are opened from those files only. Without them keyword
search still answers (C11); each vector names the model that made it, and vectors of another
model are made again in the background.

Vectors live in the encrypted chats.db with their passage and go with it (R8). The vectors of the
library are kept in memory for search and loaded again when the library changes. Logs hold
counts, never text (SR-07).
"""

import os
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from aios_backend.runtime import Generations
from aios_common.logging import get_logger, log_event
from db.models import KnowledgeDoc, KnowledgePassage, KnowledgeVector
from db.session import Database

# No library may go online by itself for a model (R10): the Hugging Face libraries stay offline.
os.environ.setdefault("HF_HUB_OFFLINE", "1")

MODEL = "granite-embedding-97m-multilingual-r2-q8"  # the name each vector carries (C11)
DIM = 384
MAX_TOKENS = 512
BATCH = 16
FOLDER = "search-model"  # in the models folder
REVISION = "d0638e6c9b1f30388df3fd3187951b547c422883"
_BASE = (
    f"https://huggingface.co/ibm-granite/granite-embedding-97m-multilingual-r2/resolve/{REVISION}"
)


@dataclass(frozen=True)
class PinnedFile:
    name: str  # in the folder
    url: str
    size: int
    sha256: str


FILES = (
    PinnedFile(
        "model.onnx",
        f"{_BASE}/onnx/model_quint8_avx2.onnx",
        98_247_878,
        "a6022dd8220ea6f6595562a1328ee216f4a94faa55362f2f4747c80f1e78772e",
    ),
    PinnedFile(
        "tokenizer.json",
        f"{_BASE}/tokenizer.json",
        25_301_672,
        "4f2842d568e2724370aec203652a42ac783c7937f8347a1a2cc7506d71f1582f",
    ),
)
TOTAL_BYTES = sum(f.size for f in FILES)

log = get_logger("knowledge")


class Embedder(Protocol):
    """What makes vectors: the real model, or a stand-in in tests."""

    name: str

    def embed(self, texts: Sequence[str]) -> np.ndarray: ...


class OnnxEmbedder:
    """The pinned model, from its two files. Vectors are unit length (CLS token, as the model's
    own pooling settings say)."""

    name = MODEL

    def __init__(self, folder: Path, threads: int = 2) -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self._tok = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self._tok.enable_truncation(MAX_TOKENS)
        self._tok.enable_padding()
        options = ort.SessionOptions()
        # A few threads only: the local AI model needs the processor more than this does.
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        self._session = ort.InferenceSession(
            str(folder / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self._lock = threading.Lock()

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, DIM), dtype=np.float32)
        with self._lock:
            encoded = self._tok.encode_batch(list(texts))
            ids = np.array([e.ids for e in encoded], dtype=np.int64)
            mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
            out = self._session.run(None, {"input_ids": ids, "attention_mask": mask})[0]
        vectors = np.asarray(out[:, 0, :], dtype=np.float32)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        return np.asarray(vectors / np.maximum(norms, 1e-12), dtype=np.float32)


def complete(folder: Path, files: Sequence[PinnedFile]) -> bool:
    """Every pinned file is there, at its pinned size (its SHA-256 is checked when it arrives)."""
    return all(
        (folder / f.name).is_file() and (folder / f.name).stat().st_size == f.size for f in files
    )


def installed(models_dir: Path) -> bool:
    return complete(models_dir / FOLDER, FILES)


# ---------------------------------------------------------------- the model in use
_current: Embedder | None = None
_current_lock = threading.Lock()


def use(embedder: Embedder | None) -> None:
    """Set the model in use (start-up, after a download, tests). None: keyword search only."""
    global _current
    with _current_lock:
        _current = embedder
    CACHE.clear()


def current() -> Embedder | None:
    return _current


def load(models_dir: Path) -> Embedder | None:
    """The installed model, or None (not installed, or it cannot be opened)."""
    if not installed(models_dir):
        return None
    try:
        return OnnxEmbedder(models_dir / FOLDER)
    except Exception as exc:  # a damaged file: keyword search carries on (C11)
        log_event(log, "search_model_unusable", error_code=type(exc).__name__)
        return None


# ---------------------------------------------------------------- vectors
def to_blob(vector: np.ndarray) -> bytes:
    return np.asarray(vector, dtype="<f4").tobytes()


def from_blob(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype="<f4")


def missing(session: Session, model: str, limit: int) -> list[tuple[int, str]]:
    """Passages of ready documents with no vector from ``model`` (none yet, or another model's):
    (passage id, text)."""
    have = select(KnowledgeVector.passage_id).where(KnowledgeVector.model == model)
    rows = session.execute(
        select(KnowledgePassage.id, KnowledgePassage.text)
        .join(KnowledgeDoc, KnowledgeDoc.id == KnowledgePassage.doc_id)
        .where(KnowledgeDoc.status == "ready", KnowledgePassage.id.not_in(have))
        .order_by(KnowledgePassage.id)
        .limit(limit)
    ).all()
    return [(int(r[0]), str(r[1])) for r in rows]


def store(session: Session, model: str, ids: Sequence[int], vectors: np.ndarray) -> int:
    """Save vectors, replacing another model's; a passage removed meanwhile is skipped."""
    still = set(
        session.scalars(select(KnowledgePassage.id).where(KnowledgePassage.id.in_(list(ids))))
    )
    keep = [(pid, vec) for pid, vec in zip(ids, vectors, strict=True) if pid in still]
    if not keep:
        return 0
    session.execute(
        delete(KnowledgeVector).where(KnowledgeVector.passage_id.in_([pid for pid, _ in keep]))
    )
    session.add_all(
        KnowledgeVector(passage_id=pid, model=model, vector=to_blob(vec)) for pid, vec in keep
    )
    session.flush()
    return len(keep)


def index_some(session: Session, embedder: Embedder, limit: int = BATCH) -> int:
    """Make the vectors of up to ``limit`` passages. Returns how many were made."""
    todo = missing(session, embedder.name, limit)
    if not todo:
        return 0
    vectors = embedder.embed([t for _, t in todo])
    return store(session, embedder.name, [pid for pid, _ in todo], vectors)


def progress(session: Session, model: str | None) -> tuple[int, int]:
    """(passages with a vector from ``model``, passages of ready documents)."""
    total = int(
        session.scalar(
            select(func.count())
            .select_from(KnowledgePassage)
            .join(KnowledgeDoc, KnowledgeDoc.id == KnowledgePassage.doc_id)
            .where(KnowledgeDoc.status == "ready")
        )
        or 0
    )
    if model is None:
        return 0, total
    done = int(
        session.scalar(
            select(func.count())
            .select_from(KnowledgeVector)
            .join(KnowledgePassage, KnowledgePassage.id == KnowledgeVector.passage_id)
            .join(KnowledgeDoc, KnowledgeDoc.id == KnowledgePassage.doc_id)
            .where(KnowledgeVector.model == model, KnowledgeDoc.status == "ready")
        )
        or 0
    )
    return done, total


class Indexer:
    """Makes vectors in the background, a few passages at a time, while no answer is being
    written. ``embedder`` gives the model in use (None: nothing to do)."""

    def __init__(
        self,
        db: Database,
        generations: Generations,
        embedder: Callable[[], Embedder | None] = current,
        poll: float = 5.0,
    ) -> None:
        self._db = db
        self._generations = generations
        self._embedder = embedder
        self._poll = poll
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="aios-meaning", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                made = self.step()
            except Exception as exc:  # removed meanwhile, or chats.db busy: tried again
                log_event(log, "meaning_index_failed", error_code=type(exc).__name__)
                made = 0
            self._stop.wait(0.05 if made else self._poll)

    def step(self) -> int:
        if self._generations.busy():
            return 0  # the person's answer comes first
        embedder = self._embedder()
        if embedder is None:
            return 0
        with self._db.session() as session:
            made = index_some(session, embedder)
            session.commit()
        if made:
            CACHE.clear()
        return made


# ---------------------------------------------------------------- search
class _Cache:
    """The vectors of the library in memory, loaded again when the library changed."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stamp: tuple[Any, ...] | None = None
        self.ids = np.zeros(0, dtype=np.int64)
        self.docs: list[str] = []
        self.matrix = np.zeros((0, DIM), dtype=np.float32)

    def clear(self) -> None:
        with self._lock:
            self._stamp = None

    def load(self, session: Session, model: str) -> "_Cache":
        stamp = (
            model,
            session.scalar(select(func.count()).select_from(KnowledgeVector)),
            session.scalar(select(func.max(KnowledgeVector.passage_id))),
            session.scalar(select(func.count()).select_from(KnowledgePassage)),
        )
        with self._lock:
            if stamp == self._stamp:
                return self
            rows = session.execute(
                select(KnowledgeVector.passage_id, KnowledgePassage.doc_id, KnowledgeVector.vector)
                .join(KnowledgePassage, KnowledgePassage.id == KnowledgeVector.passage_id)
                .where(KnowledgeVector.model == model)
                .order_by(KnowledgeVector.passage_id)
            ).all()
            self.ids = np.array([r[0] for r in rows], dtype=np.int64)
            self.docs = [str(r[1]) for r in rows]
            self.matrix = (
                np.vstack([from_blob(r[2]) for r in rows]).astype(np.float32)
                if rows
                else np.zeros((0, DIM), dtype=np.float32)
            )
            self._stamp = stamp
            return self


CACHE = _Cache()


def nearest(
    session: Session,
    embedder: Embedder,
    question: str,
    allowed_docs: set[str],
    limit: int = 50,
) -> list[tuple[int, float]]:
    """(passage id, closeness) of the passages closest in meaning to the question, among the
    documents allowed (ready and in scope), best first."""
    cache = CACHE.load(session, embedder.name)
    if not len(cache.ids) or not allowed_docs:
        return []
    query = embedder.embed([question])[0]
    scores = cache.matrix @ query
    keep = np.array([d in allowed_docs for d in cache.docs], dtype=bool)
    scores = np.where(keep, scores, -np.inf)
    count = min(limit, int(keep.sum()))
    if count == 0:
        return []
    top = np.argpartition(-scores, count - 1)[:count]
    top = top[np.argsort(-scores[top])]
    return [(int(cache.ids[i]), float(scores[i])) for i in top]


# ---------------------------------------------------------------- download (R10)
class ModelFiles:
    """Downloads the pinned files of a model, one after the other, through the network door, like
    the speech model: resumed after a drop, and only a file with its pinned size and SHA-256 is
    kept. When all are there the model is put in use (``ready``). The search model, unless others
    are named (the names model of prompt masking)."""

    def __init__(
        self,
        models_dir: Path,
        fetch_fn: Any = None,
        *,
        model: str = MODEL,
        folder: str = FOLDER,
        files: Sequence[PinnedFile] | None = None,
        ready: Callable[[], None] | None = None,
    ) -> None:
        from aios_backend.voice import model as pinned

        self._folder = models_dir / folder
        self._model = model
        self._files = tuple(FILES if files is None else files)
        self._ready = ready or (lambda: use(load(models_dir)))
        extra = {"fetch_fn": fetch_fn} if fetch_fn is not None else {}
        self._downloads = [
            pinned.ModelDownloader(self._folder / f.name, f.sha256, url=f.url, size=f.size, **extra)
            for f in self._files
        ]
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.error: str | None = None

    def installed(self) -> bool:
        return complete(self._folder, self._files)

    def status(self) -> dict[str, Any]:
        """For the window: installed, downloading (with bytes) or failed (with a code)."""
        received = sum(
            (d.state.received_bytes if not (self._folder / f.name).is_file() else f.size)
            for d, f in zip(self._downloads, self._files, strict=True)
        )
        running = self._thread is not None and self._thread.is_alive()
        state = (
            "installed"
            if self.installed()
            else "downloading"
            if running
            else "failed"
            if self.error
            else "not_installed"
        )
        total = sum(f.size for f in self._files)
        return {
            "state": state,
            "received_bytes": min(received, total),
            "total_bytes": total,
            "error": self.error if state == "failed" else None,
            "model": self._model,
        }

    def start(self) -> dict[str, Any]:
        with self._lock:
            if self.installed() or (self._thread is not None and self._thread.is_alive()):
                return self.status()
            self.error = None
            self._thread = threading.Thread(
                target=self._work, name="aios-search-model", daemon=True
            )
            self._thread.start()
        return self.status()

    def _work(self) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        for download, f in zip(self._downloads, self._files, strict=True):
            if (self._folder / f.name).is_file():
                continue
            state = download.start()
            if state.thread is not None:
                state.thread.join()
            if download.state.status != "done":
                self.error = download.state.error or "unreachable"
                return
        self._ready()
        log_event(
            log, "search_model_installed" if self._model == MODEL else "names_model_installed"
        )

    def stop(self) -> None:
        for d in self._downloads:
            d.stop(2.0)
