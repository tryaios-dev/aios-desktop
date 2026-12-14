"""The meaning index of My secure knowledge (whole-library spec v1.0, B5, B7, B8, C4, C11, R8,
R10).

Tests use a small stand-in model that knows a few words in English and Italian, so a question in
one language finds a passage in the other only through meaning. One test runs the real pinned
model when it is installed (``AIOS_SEARCH_MODEL_DIR`` or the development models folder).
"""

import hashlib
import inspect
import os
import re
import zlib
from collections.abc import Iterator, Sequence
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from tests.conftest import LAUNCH_TOKEN, LOOPBACK, FakeAnswers

from aios_backend.config import Settings
from aios_backend.library import meaning, search
from aios_backend.main import create_app
from aios_backend.runtime import Generations
from db.models import KnowledgeVector
from db.session import Database

# The same idea in English and Italian has one concept number.
CONCEPTS = {
    "notice": 1,
    "preavviso": 1,
    "period": 2,
    "periodo": 2,
    "contract": 3,
    "contratto": 3,
    "agreement": 3,
    "ninety": 4,
    "novanta": 4,
    "days": 5,
    "giorni": 5,
    "holiday": 6,
    "holidays": 6,
    "ferie": 6,
    "calendar": 7,
    "calendario": 7,
    "budget": 8,
    "plan": 9,
    "piano": 9,
    "switches": 10,
    "network": 11,
    "rete": 11,
}


class StandIn:
    """A stand-in model: a vector of the concepts in the text."""

    # Its own scale: thresholds for found and for agreeing strongly (the real model's are higher).
    relevant = 0.3
    agree = 0.4

    def __init__(self, name: str = "stand-in-v1") -> None:
        self.name = name
        self.calls = 0

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        self.calls += 1
        out = np.zeros((len(texts), meaning.DIM), dtype=np.float32)
        for i, text in enumerate(texts):
            for word in re.findall(r"\w+", text.lower()):
                out[i, CONCEPTS.get(word, 300 + zlib.crc32(word.encode()) % 80)] += 1.0
            out[i, 383] += 0.5  # every text has a little in common
        return out / np.linalg.norm(out, axis=1, keepdims=True)


@pytest.fixture(autouse=True)
def no_model_left_over() -> Iterator[None]:
    yield
    meaning.use(None)


@pytest.fixture
def model() -> FakeAnswers:
    return FakeAnswers("From the documents [1].")


@pytest.fixture
def app_client(settings: Settings, db: Database, model: FakeAnswers) -> Iterator[TestClient]:
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as c:
        yield c


def add(client: TestClient, folder: Path, files: dict[str, str]) -> dict[str, str]:
    for name, text in files.items():
        (folder / name).write_text(text, "utf-8")
    docs = client.post("/knowledge", json={"paths": [str(folder / n) for n in files]}).json()
    return {d["name"]: d["id"] for d in docs}


def index_all(db: Database, embedder: meaning.Embedder) -> int:
    indexer = meaning.Indexer(db, Generations(), lambda: embedder)
    made = 0
    while (n := indexer.step()) > 0:
        made += n
    return made


def vectors(db: Database) -> list[KnowledgeVector]:
    with db.session() as s:
        return list(s.scalars(select(KnowledgeVector)))


def ask(client: TestClient, text: str) -> dict:
    project = client.post("/projects", json={"name": "P", "classification": "internal"}).json()
    conv = client.post(f"/projects/{project['id']}/conversations", json={}).json()
    resp = client.post(
        f"/conversations/{conv['id']}/messages", json={"text": text, "knowledge_mode": "auto"}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["assistant"]


LIBRARY = {
    "Supply contract.txt": "Either party may end this agreement with a notice period of ninety days.",
    "Team handbook.txt": "Holidays are booked in the shared calendar.",
}


def test_b5_every_passage_gets_its_vector_in_the_background(
    app_client: TestClient, db: Database, tmp_path: Path
) -> None:
    add(app_client, tmp_path, LIBRARY)
    standin = StandIn()
    assert index_all(db, standin) == 2
    rows = vectors(db)
    assert {r.model for r in rows} == {"stand-in-v1"}
    assert all(len(r.vector) == meaning.DIM * 4 for r in rows)  # 384 numbers, 1.5 KB
    assert index_all(db, standin) == 0  # nothing left to do


def test_the_indexer_waits_while_an_answer_is_written(
    app_client: TestClient, db: Database, tmp_path: Path
) -> None:
    add(app_client, tmp_path, LIBRARY)
    generations = Generations()
    generations.begin("c", "m", "local")
    assert meaning.Indexer(db, generations, lambda: StandIn()).step() == 0


def test_c4_a_question_in_another_language_finds_the_passage_by_meaning(
    app_client: TestClient, db: Database, tmp_path: Path, model: FakeAnswers
) -> None:
    docs = add(app_client, tmp_path, LIBRARY)
    standin = StandIn()
    index_all(db, standin)
    meaning.use(standin)
    answer = ask(app_client, "Cosa dice il contratto sul periodo di preavviso?")
    assert answer["knowledge"]["kind"] == "answer" and answer["knowledge"]["used"] is True
    assert answer["sources"][0]["doc_id"] == docs["Supply contract.txt"]
    assert "ninety days" in model.calls[-1]["messages"][-1]["content"]


def test_c11_without_the_model_keyword_search_still_answers(
    app_client: TestClient, db: Database, tmp_path: Path, model: FakeAnswers
) -> None:
    add(app_client, tmp_path, LIBRARY)
    meaning.use(None)
    answer = ask(app_client, "What does the contract say about the notice period?")
    assert answer["sources"][0]["name"] == "Supply contract.txt"
    # and the Italian question finds nothing without it: said plainly (C5)
    assert ask(app_client, "Cosa dice il contratto sul preavviso?")["knowledge"]["reason"] == (
        "nothing_found"
    )


def test_c11_vectors_of_another_model_are_made_again(
    app_client: TestClient, db: Database, tmp_path: Path
) -> None:
    add(app_client, tmp_path, LIBRARY)
    index_all(db, StandIn("old-model"))
    assert {r.model for r in vectors(db)} == {"old-model"}
    assert index_all(db, StandIn("new-model")) == 2
    assert {r.model for r in vectors(db)} == {"new-model"}  # replaced, not added


def test_r8_removing_a_document_removes_its_vectors(
    app_client: TestClient, db: Database, tmp_path: Path
) -> None:
    docs = add(app_client, tmp_path, LIBRARY)
    index_all(db, StandIn())
    app_client.delete(f"/knowledge/{docs['Supply contract.txt']}")
    assert len(vectors(db)) == 1
    app_client.post(f"/knowledge/{docs['Team handbook.txt']}/retry")  # read again: new passages
    with db.session() as s:
        assert s.scalar(select(func.count()).select_from(KnowledgeVector)) == 0


def test_b7_keyword_and_meaning_rankings_are_merged_by_rank(
    app_client: TestClient, db: Database, tmp_path: Path
) -> None:
    add(app_client, tmp_path, LIBRARY)
    standin = StandIn()
    index_all(db, standin)
    meaning.use(standin)
    with db.session() as s:
        result = search.search(s, "notice period ninety days", search.scope(s))
    assert result.meaning_used and result.keyword_top == result.meaning_top
    assert result.found[0].doc.name == "Supply contract.txt"
    assert result.closeness > StandIn.agree


def test_b8_one_word_of_a_file_name_does_not_bring_in_documents(
    app_client: TestClient, db: Database, tmp_path: Path, model: FakeAnswers
) -> None:
    add(
        app_client,
        tmp_path,
        {
            "Holiday policy.txt": "Holidays are booked in the shared calendar.",
            "Supply contract.txt": "The notice period is ninety days.",
            "Network plan.txt": "The office gets new network switches.",
            "Budget plan.txt": "Quarterly figures for the north office.",
        },
    )
    standin = StandIn()
    index_all(db, standin)
    meaning.use(standin)
    answer = ask(app_client, "How do I make a budget for a holiday?")
    assert answer["knowledge"] is None  # "holiday" alone does not name "Holiday policy"
    assert model.calls[-1]["messages"][-1]["content"] == "How do I make a budget for a holiday?"
    # the whole name, with both searches agreeing, does
    named = ask(app_client, "What does the budget plan say about the north office?")
    assert (
        named["knowledge"]["kind"] == "answer" and named["sources"][0]["name"] == "Budget plan.txt"
    )


def test_r10_the_model_is_opened_from_its_pinned_files_only() -> None:
    source = inspect.getsource(meaning)
    assert "from_pretrained" not in source and "hf_hub_download" not in source
    assert os.environ.get("HF_HUB_OFFLINE") == "1"
    for f in meaning.FILES:
        assert meaning.REVISION in f.url and len(f.sha256) == 64 and f.size > 0


def test_r10_a_download_with_the_wrong_bytes_is_refused(tmp_path: Path) -> None:
    def fetch(url: str, offset: int) -> Iterator[bytes]:
        size = next(f.size for f in meaning.FILES if f.url == url)
        yield b"x" * (size - offset)

    files = meaning.ModelFiles(tmp_path, fetch_fn=fetch)
    files.start()
    assert files._thread is not None
    files._thread.join(30)
    status = files.status()
    assert status["state"] == "failed" and status["error"] == "digest_mismatch"
    assert not (tmp_path / meaning.FOLDER / "model.onnx").exists()


def test_r10_pinned_files_that_arrive_whole_are_put_in_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payloads = {"model.onnx": b"m" * 64, "tokenizer.json": b"t" * 32}
    pinned = tuple(
        meaning.PinnedFile(
            n, f"https://huggingface.co/x/{n}", len(b), hashlib.sha256(b).hexdigest()
        )
        for n, b in payloads.items()
    )
    monkeypatch.setattr(meaning, "FILES", pinned)
    monkeypatch.setattr(meaning, "load", lambda models_dir: StandIn("downloaded"))

    def fetch(url: str, offset: int) -> Iterator[bytes]:
        yield payloads[url.rsplit("/", 1)[1]][offset:]

    files = meaning.ModelFiles(tmp_path, fetch_fn=fetch)
    files.start()
    assert files._thread is not None
    files._thread.join(30)
    assert files.status()["state"] == "installed"
    current = meaning.current()
    assert current is not None and current.name == "downloaded"


def test_the_search_model_endpoint_says_what_is_installed(app_client: TestClient) -> None:
    status = app_client.get("/knowledge/search-model").json()
    assert status["state"] == "not_installed" and status["total_bytes"] == meaning.TOTAL_BYTES
    # tests and development run without the downloader: nothing is fetched
    assert app_client.post("/knowledge/search-model/download").status_code == 409


def _real_model_dir() -> Path | None:
    for folder in (os.environ.get("AIOS_SEARCH_MODEL_DIR"), str(Path(".dev") / "models")):
        if folder and meaning.installed(Path(folder)):
            return Path(folder)
    return None


@pytest.mark.skipif(_real_model_dir() is None, reason="the pinned search model is not installed")
def test_c4_the_real_model_matches_across_languages() -> None:
    folder = _real_model_dir()
    assert folder is not None
    embedder = meaning.load(folder)
    assert embedder is not None and embedder.name == meaning.MODEL
    docs = embedder.embed(
        [
            "Either party may end the contract with a notice period of ninety days.",
            "Holidays are booked in the shared calendar.",
            "La riunione ha deciso di ordinare nuovi switch di rete a gennaio.",
        ]
    )
    questions = embedder.embed(
        [
            "Qual è il periodo di preavviso del contratto?",
            "When will the new network switches be ordered?",
            "How do I book a day off?",
        ]
    )
    best = (questions @ docs.T).argmax(axis=1).tolist()
    assert best == [0, 2, 1]


@pytest.mark.skipif(_real_model_dir() is None, reason="the pinned search model is not installed")
def test_b6_the_real_model_picks_a_kind_only_with_a_clear_margin() -> None:
    from aios_backend.library import kinds

    folder = _real_model_dir()
    assert folder is not None
    embedder = meaning.load(folder)
    assert embedder is not None
    # the spec's own example, which no pattern catches
    assert kinds.by_examples(embedder, "Which tasks are still open?") is not kinds.Kind.NONE
    for chat in ("Write a haiku about the sea", "What is the capital of France?"):
        assert kinds.by_examples(embedder, chat) is kinds.Kind.NONE
