"""Tests before release (whole-library spec v1.0, section 06), measured on the test library.

The library (``tests.library_builder``: 401 files in English, Italian and German, every kind
AIOS reads, copies, versions and unreadable files) is added through the API like a person would,
then each of the 156 questions goes through the document step of Auto. What reaches the AI and
what code answers are measured against the expected answers:

* T1 the seven example questions take the right path and get sources or a list.
* T2 a named file comes first in at least 95% of questions that name one.
* T3 a passage holding the answer reaches the AI for at least 90% of answerable questions.
* T4 find all: at least 90% of the right files are listed, at least 80% of those listed are right.
* T5 latest: the newest version first in at least 95%, with the date that was used.
* T6 the library summary counts match the catalogue exactly.
* T7 questions that need no documents use them in at most 3%.
* T9 the library cannot answer: AIOS says nothing was found in at least 90% (the system side;
  what the local AI writes is checked with the real model, not here).

The same questions run again with the real search model when it is installed (keyword and
meaning together, C4 included). Each run prints its measures.
"""

import dataclasses
import os
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from tests.conftest import LAUNCH_TOKEN, LOOPBACK
from tests.library_builder import Library, Question, build

from aios_backend.apps.chat import documents
from aios_backend.apps.chat.answers import ModelInfo
from aios_backend.config import Profile, load
from aios_backend.library import meaning
from aios_backend.main import create_app
from aios_backend.runtime import Generations
from db import migrate
from db.models import KnowledgeDoc
from db.session import Database

INFO = ModelInfo("eval-model", 16_384, "eval")
BUDGET = 14_000


@dataclasses.dataclass
class Setup:
    lib: Library
    db: Database
    texts: dict[str, str]  # file name -> its text (first copy)


@pytest.fixture(scope="module")
def setup(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Setup]:
    root = tmp_path_factory.mktemp("library")
    data = tmp_path_factory.mktemp("data")
    settings = dataclasses.replace(
        load(Profile.TEST),
        chats_db=data / "chats.db",
        backups_dir=data / "backups",
        recovery_pkg=data / "recovery.pkg",
        models_dir=data / "models",
    )
    database = Database(settings)
    migrate.upgrade(database)
    lib = build(root)
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, database), client=LOOPBACK, headers=headers) as client:
        for name in lib.folders:
            resp = client.post("/knowledge/folder", json={"path": str(root / name)})
            assert resp.status_code == 200, resp.text
    with database.session() as s:
        texts: dict[str, str] = {}
        for doc in s.scalars(select(KnowledgeDoc)):
            texts.setdefault(doc.name, doc.text)
    yield Setup(lib, database, texts)
    meaning.use(None)
    database.dispose()


def plan_of(setup: Setup, q: Question) -> documents.Plan | None:
    with setup.db.session() as s:
        p = documents.plan(s, q.text, "local", INFO, BUDGET, [], documents.AUTO)
        s.rollback()  # measuring changes nothing
        return p


def listed(p: documents.Plan | None) -> list[str]:
    """The files a find answer lists, in order (names from its text)."""
    if p is None or p.written is None:
        return []
    return re.findall(r"^- \*\*(.+?)\*\*", p.written, re.MULTILINE)


def measure(setup: Setup) -> dict[str, Any]:
    qs = setup.lib.questions
    out: dict[str, Any] = {}
    plans = {q.text: plan_of(setup, q) for q in qs}

    # T2: the named file first (find questions naming one file, and answers naming a supplier)
    named = [q for q in qs if q.kind in ("find", "answer") and len(q.docs) == 1 and not q.latest]
    hits = 0
    for q in named:
        p = plans[q.text]
        first = (
            (listed(p)[:1] or [None])[0]
            if q.kind == "find"
            else (p.sources[0].doc.name if p and p.sources else None)
        )
        hits += first in q.docs
    out["T2 named file first"] = hits / len(named)

    # T3: a passage holding the answer reaches the AI
    answerable = [q for q in qs if q.kind == "answer" and q.fact]
    hits = 0
    for q in answerable:
        p = plans[q.text]
        given = " ".join(f.text for f in (p.sources if p else [])).lower()
        whole = (
            p is not None
            and bool(p.whole)
            and q.fact.lower() in setup.texts.get(q.docs[0], "").lower()
        )
        hits += q.fact.lower() in given or whole
    out["T3 right passage"] = hits / len(answerable)

    # T4: find all
    find_all = [q for q in qs if q.text.startswith("Find all documents related to")]
    recall, precision = [], []
    for q in find_all:
        subject = q.text.removeprefix("Find all documents related to ").rstrip(".")
        words = subject.lower().split()
        right = {n for n, t in setup.texts.items() if all(w in t.lower() for w in words)}
        got = listed(plans[q.text])
        if not got:
            recall.append(0.0)
            precision.append(0.0)
            continue
        # A list shows 20 files; more are counted in its last line.
        recall.append(len(set(got) & right) / max(1, min(len(right), 20)) if right else 1.0)
        precision.append(sum(n in right for n in got) / len(got))
    out["T4 find all: right files listed"] = sum(recall) / len(recall)
    out["T4 find all: listed files right"] = sum(precision) / len(precision)

    # T5: latest
    latest = [q for q in qs if q.latest]
    hits = 0
    for q in latest:
        p = plans[q.text]
        hits += bool(listed(p)[:1] == [q.latest] and p and p.written and "date)" in p.written)
    out["T5 latest first"] = hits / len(latest)

    # T6: the library summary counts match the catalogue
    summaries = [q for q in qs if q.kind == "summarise"]
    ok = 0
    for q in summaries:
        p = plans[q.text]
        ok += bool(
            p
            and p.written
            and f"holds **{setup.lib.files}** documents" in p.written
            and f"{setup.lib.unreadable} could not be read" in p.written
            and p.meta.get("total") == setup.lib.files
        )
    out["T6 summary counts exact"] = ok / len(summaries)

    # T7: chat left alone
    none = [q for q in qs if q.kind == "none"]
    used = sum(1 for q in none if plans[q.text] is not None and plans[q.text].meta.get("used"))
    out["T7 normal chat that used documents"] = used / len(none)

    # T9: no answer
    unanswerable = [q for q in qs if q.kind == "unanswerable"]
    said = sum(
        1
        for q in unanswerable
        if plans[q.text] is not None and plans[q.text].meta.get("reason") == "nothing_found"
    )
    out["T9 says nothing was found"] = said / len(unanswerable)

    # Everyday questions that name no document (found in QA): answered from the document, or
    # the document offered under a normal answer (B8 keeps them normal chat unless asked).
    everyday = [q for q in qs if q.kind == "everyday"]
    answered = offered = 0
    for q in everyday:
        p = plans[q.text]
        given = " ".join(f.text for f in (p.sources if p else [])).lower()
        if p is not None and p.meta.get("used") and q.fact.lower() in given:
            answered += 1
        elif p is not None and any(o["name"] in q.docs for o in p.meta.get("suggest", [])):
            offered += 1
    out["T3b everyday: answered"] = answered / len(everyday)
    out["T3b everyday: answered or offered"] = (answered + offered) / len(everyday)

    # T1: the seven example questions of section 01
    examples = list({q.text: q for q in qs if q.text in EXAMPLES}.values())
    ok = 0
    for q in examples:
        p = plans[q.text]
        if p is None or p.kind.value != q.kind:
            continue
        ok += bool(p.sources or p.written or p.whole)
    out["T1 example questions"] = ok / len(EXAMPLES)

    # The kind of question, over every question that has one
    kinds = [q for q in qs if q.kind in ("find", "answer", "summarise", "across")]
    out["kind right"] = sum(
        1 for q in kinds if plans[q.text] is not None and plans[q.text].kind.value == q.kind
    ) / len(kinds)
    return out


EXAMPLES = {
    "Find the latest AIOS requirements document.",
    "Find all documents related to network security.",
    "Give me a summary of all my documents.",
    "What are the outstanding development tasks mentioned in my files?",
    "Compare the financial information across my documents.",
    "Summarise the key decisions from my previous meetings.",
}


def report(title: str, measures: dict[str, Any]) -> None:
    """Shown with ``pytest -s``."""
    lines = [f"\n{title}", *(f"  {name:40} {value:6.1%}" for name, value in measures.items())]
    sys.stdout.write("\n".join(lines) + "\n")


def check(m: dict[str, Any]) -> None:
    assert m["T1 example questions"] == 1.0
    assert m["T2 named file first"] >= 0.95
    assert m["T3 right passage"] >= 0.90
    assert m["T4 find all: right files listed"] >= 0.90
    assert m["T4 find all: listed files right"] >= 0.80
    assert m["T5 latest first"] >= 0.95
    assert m["T6 summary counts exact"] == 1.0
    assert m["T7 normal chat that used documents"] <= 0.03
    assert m["T9 says nothing was found"] >= 0.90


def test_the_test_library_is_what_the_spec_asks_for(setup: Setup) -> None:
    lib = setup.lib
    assert lib.files >= 400 and len(lib.questions) >= 150
    names = [n for files in lib.folders.values() for n in files]
    kinds = {n.rsplit(".", 1)[-1] for n in names}
    assert {"pdf", "docx", "rtf", "xlsx", "csv", "pptx", "txt", "md", "html", "htm"} <= kinds
    assert {q.lang for q in lib.questions} == {"en", "it", "de"}
    assert {q.kind for q in lib.questions} == {
        "find",
        "answer",
        "summarise",
        "across",
        "none",
        "unanswerable",
        "everyday",
    }
    with setup.db.session() as s:
        statuses = [d.status for d in s.scalars(select(KnowledgeDoc))]
    assert len(statuses) == lib.files
    assert statuses.count("failed") == lib.unreadable


def test_t1_to_t9_with_keyword_search(setup: Setup) -> None:
    meaning.use(None)
    m = measure(setup)
    report("Keyword search only", m)
    check(m)


def _model_dir() -> Path | None:
    for folder in (os.environ.get("AIOS_SEARCH_MODEL_DIR"), str(Path(".dev") / "models")):
        if folder and meaning.installed(Path(folder)):
            return Path(folder)
    return None


@pytest.mark.skipif(_model_dir() is None, reason="the pinned search model is not installed")
def test_t1_to_t9_with_keyword_and_meaning_search(setup: Setup) -> None:
    folder = _model_dir()
    assert folder is not None
    embedder = meaning.load(folder)
    assert embedder is not None
    indexer = meaning.Indexer(setup.db, Generations(), lambda: embedder)
    while indexer.step():
        pass
    meaning.use(embedder)
    try:
        m = measure(setup)
        report("Keyword and meaning search", m)
        check(m)
    finally:
        meaning.use(None)
