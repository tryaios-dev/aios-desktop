"""Places, dates and checks of My secure knowledge (whole-library spec v1.0, B3, B4, B6, B10, C6,
C7, F5).

Sources name the place they come from: a slide, a sheet and rows, a heading (F5). A sheet's
header row is repeated in each of its passages and Word tables stay where they are (B3).
Overviews and gists are searchable (B4). Each passage the AI reads carries its file's date, so
sources that disagree can be told apart (C6), and figures across files are listed side by side
by code, never added up (C7). Figures, dates and names in an answer that no source holds are
flagged (B10).
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from tests.conftest import LAUNCH_TOKEN, LOOPBACK, FakeAnswers
from tests.test_knowledge import write_pptx

from aios_backend.apps.chat import documents
from aios_backend.apps.knowledge import service
from aios_backend.config import Settings
from aios_backend.library import answers as library_answers
from aios_backend.library import kinds, search
from aios_backend.main import create_app
from db.models import KnowledgeDoc, KnowledgePassage
from db.session import Database


@pytest.fixture
def model() -> FakeAnswers:
    return FakeAnswers("From the sources [1].")


@pytest.fixture
def app_client(settings: Settings, db: Database, model: FakeAnswers) -> Iterator[TestClient]:
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as c:
        yield c


def add(client: TestClient, *paths: Path) -> list[dict]:
    resp = client.post("/knowledge", json={"paths": [str(p) for p in paths]})
    assert resp.status_code == 200, resp.text
    return list(resp.json())


def stored(db: Database, doc_id: str) -> list[KnowledgePassage]:
    with db.session() as s:
        return list(
            s.scalars(
                select(KnowledgePassage)
                .where(KnowledgePassage.doc_id == doc_id)
                .order_by(KnowledgePassage.seq)
            )
        )


def ask(client: TestClient, text: str) -> dict:
    project = client.post("/projects", json={"name": "P", "classification": "internal"}).json()
    conv = client.post(f"/projects/{project['id']}/conversations", json={}).json()
    resp = client.post(
        f"/conversations/{conv['id']}/messages", json={"text": text, "knowledge_mode": "auto"}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["assistant"]


def test_f5_b3_a_sheet_is_cut_by_rows_with_its_header_row_in_each_passage(
    app_client: TestClient, db: Database, tmp_path: Path
) -> None:
    import openpyxl

    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Open"
    sheet.append(["Task", "Owner", "Due date"])
    for i in range(1, 120):
        sheet.append(
            [f"Task number {i} for the warehouse team", f"Person {i}", f"2025-03-{1 + i % 28:02}"]
        )
    path = tmp_path / "Tasks Q4.xlsx"
    book.save(str(path))
    [doc] = add(app_client, path)
    rows = stored(db, doc["id"])
    assert len(rows) > 1
    assert rows[0].place.startswith("sheet Open, rows 2 to ")
    for r in rows:
        assert r.text.startswith(f"Tasks Q4.xlsx · {r.place}\n")
        assert r.text.splitlines()[1] == "Task, Owner, Due date"  # the header in every passage
    assert rows[-1].place.endswith("to 120")


def test_f5_b3_word_keeps_its_headings_and_its_tables_where_they_stand(
    app_client: TestClient, db: Database, tmp_path: Path
) -> None:
    import docx

    document = docx.Document()
    document.add_heading("Introduction", level=1)
    document.add_paragraph("This plan covers the office network.")
    document.add_heading("Decisions", level=1)
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Item", "Decision"
    table.cell(1, 0).text, table.cell(1, 1).text = "Switches", "Order four new ones"
    document.add_paragraph("The order goes out in January.")
    path = tmp_path / "Network plan.docx"
    document.save(str(path))
    [doc] = add(app_client, path)
    rows = stored(db, doc["id"])
    places = [r.place for r in rows]
    assert places == ["Introduction", "Decisions"]
    decisions = rows[1].text
    # the table stands between the heading and the paragraph after it, as in the document
    assert decisions.index("Order four new ones") < decisions.index("goes out in January")


def test_f5_a_presentation_is_cited_by_slide(
    app_client: TestClient, db: Database, tmp_path: Path
) -> None:
    path = tmp_path / "Quarterly review.pptx"
    write_pptx(path, "Revenue grew in the north region")
    [doc] = add(app_client, path)
    assert [r.place for r in stored(db, doc["id"])] == ["slide 1"]


def test_documents_read_before_get_their_places_once(
    app_client: TestClient, db: Database, tmp_path: Path
) -> None:
    import openpyxl

    book = openpyxl.Workbook()
    book.active.title = "Costs"
    book.active.append(["Item", "Cost"])
    book.active.append(["Rent", "1200"])
    path = tmp_path / "Costs.xlsx"
    book.save(str(path))
    [doc] = add(app_client, path)
    with db.session() as s:  # as a library from before this version
        row = s.get(KnowledgeDoc, doc["id"])
        assert row is not None
        row.text, row.text_format, row.overview = "Sheet: Costs\nItem, Cost\nRent, 1200", 1, "Kept."
        s.commit()
    with db.session() as s:
        assert service.read_again_old(s) == 1
        s.commit()
    with db.session() as s:
        row = s.get(KnowledgeDoc, doc["id"])
        assert (
            row is not None
            and row.text_format == service.TEXT_FORMAT
            and "[Sheet: Costs]" in row.text
        )
        assert row.overview == "Kept."  # what the local model wrote of it stays
        assert service.read_again_old(s) == 0
    assert stored(db, doc["id"])[0].place == "sheet Costs, row 2"


def test_b4_overviews_and_gists_are_searched_too(
    app_client: TestClient, db: Database, tmp_path: Path
) -> None:
    from aios_backend import digests

    path = tmp_path / "Report.txt"
    path.write_text("Plain words about deliveries.", "utf-8")
    [doc] = add(app_client, path)
    with db.session() as s:
        row = s.get(KnowledgeDoc, doc["id"])
        assert row is not None
        digests._searchable(
            s, row, digests.OVERVIEW_SEQ, "overview", "A turquoise flamingo summary."
        )
        s.commit()
    with db.session() as s:
        found = search.search(s, "turquoise flamingo", search.scope(s)).found
    assert found and found[0].place == "overview" and found[0].doc.id == doc["id"]
    # read again: the overview goes with the old text
    app_client.post(f"/knowledge/{doc['id']}/retry")
    assert [r.place for r in stored(db, doc["id"])] == ["page 1"]


def test_c6_each_passage_reaches_the_ai_and_the_window_with_its_date(
    app_client: TestClient, tmp_path: Path, model: FakeAnswers
) -> None:
    import os

    old = tmp_path / "Price list north.txt"
    new = tmp_path / "Price list south.txt"
    old.write_text("The service price is 100 euros.", "utf-8")
    new.write_text("The service price is 120 euros.", "utf-8")
    os.utime(old, (datetime(2024, 1, 5, tzinfo=UTC).timestamp(),) * 2)
    os.utime(new, (datetime(2025, 6, 9, tzinfo=UTC).timestamp(),) * 2)
    add(app_client, old, new)
    answer = ask(app_client, "What is the service price in my documents?")
    messages = model.calls[-1]["messages"]
    prompt = messages[-1]["content"] + "\n" + messages[0]["content"]  # passages and the rules
    assert "05 Jan 2024 (file date)" in prompt and "09 Jun 2025 (file date)" in prompt
    dates = {s["name"]: s["date"] for s in answer["sources"]}
    assert dates == {"Price list north.txt": "2024-01-05", "Price list south.txt": "2025-06-09"}
    assert "disagree, give both" in prompt


def test_c7_figures_across_files_are_listed_side_by_side_never_added(
    app_client: TestClient, tmp_path: Path, model: FakeAnswers
) -> None:
    for region, revenue in (("North", "410000"), ("South", "385000")):
        (tmp_path / f"Report {region}.txt").write_text(
            f"Financial information. Revenue {region} 2025: {revenue} euros. Costs rose slightly.",
            "utf-8",
        )
    add(app_client, tmp_path / "Report North.txt", tmp_path / "Report South.txt")
    answer = ask(app_client, "Compare the financial information across my documents.")
    figures = answer["knowledge"]["figures"]
    assert {f["name"] for f in figures} == {"Report North.txt", "Report South.txt"}
    assert all(f["date"] and "Revenue" in f["line"] for f in figures)
    assert "never add them up" in model.calls[-1]["messages"][-1]["content"]  # with the passages
    assert "795000" not in str(answer)  # nothing is added up


def test_b10_names_that_no_source_holds_are_flagged() -> None:
    doc = search.Doc("d", "a.txt", "c", None, None, None, None)
    given = [
        search.Found(1, doc, 0, 1, "page 1", "a.txt · page 1\nMaria Rossi signed for Arvento.")
    ]
    answer = "The contract was signed by Maria Rossi for Arvento [1]. Luca Bianchi approved it."
    assert library_answers.unsupported(answer, given) == ["Bianchi"]


def test_b6_examples_decide_only_with_a_clear_margin() -> None:
    import numpy as np

    class Topics:
        """A stand-in model: tasks and files on one axis, poems and recipes on another."""

        name = "topics"

        def embed(self, texts: list[str]) -> np.ndarray:
            out = []
            for t in texts:
                low = t.lower()
                doc = sum(w in low for w in ("task", "file", "document", "contract", "decid"))
                chat = sum(w in low for w in ("poem", "recipe", "joke", "capital", "explain"))
                v = np.array([doc, chat, 0.3], dtype=np.float32)
                out.append(v / np.linalg.norm(v))
            return np.array(out)

    assert (
        kinds.by_examples(Topics(), "Which tasks in the files are still open?")
        is not kinds.Kind.NONE
    )
    assert kinds.by_examples(Topics(), "Write a poem with a recipe in it") is kinds.Kind.NONE


def test_plan_uses_example_closeness_only_when_the_patterns_find_nothing(
    app_client: TestClient, db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aios_backend.library import meaning

    (tmp_path / "Work items.txt").write_text("Open task: order switches.", "utf-8")
    add(app_client, tmp_path / "Work items.txt")
    seen: list[str] = []
    monkeypatch.setattr(meaning, "current", lambda: object())
    monkeypatch.setattr(documents, "meaning", meaning)

    def fake(embedder: object, question: str) -> kinds.Kind:
        seen.append(question)
        return kinds.Kind.ACROSS

    monkeypatch.setattr(documents, "by_examples", fake)
    monkeypatch.setattr(search, "by_meaning", lambda *a, **k: None)
    with db.session() as s:
        from aios_backend.apps.chat.answers import ModelInfo

        info = ModelInfo("m", 8192, "x")
        p = documents.plan(
            s, "Which tasks are still open?", "local", info, 6000, [], documents.AUTO
        )
        assert p is not None and p.kind is kinds.Kind.ACROSS
        p = documents.plan(
            s, "Find the work items document", "local", info, 6000, [], documents.AUTO
        )
        assert p is not None and p.kind is kinds.Kind.FIND
    assert seen == ["Which tasks are still open?"]  # patterns first; examples only after


def test_found_in_testing_a_template_date_is_not_the_document_s_date(
    app_client: TestClient, tmp_path: Path
) -> None:
    """Found in testing: files made from a library's blank template showed "23 Dec 2013"."""
    import docx

    path = tmp_path / "Plain.docx"
    docx.Document().save(str(path))  # never saved by an office program: the template's date
    with path.open("ab"):
        pass
    import docx as d2

    document = d2.Document(str(path))
    document.add_paragraph("Some text.")
    document.save(str(path))
    [doc] = add(app_client, path)
    assert doc["doc_date"] is None or not doc["doc_date"].startswith("2013")


def test_found_in_testing_figures_are_amounts_not_slide_numbers(
    app_client: TestClient, tmp_path: Path, model: FakeAnswers
) -> None:
    """Found in testing: "Compare the financial information" listed "Slide 3 Financial
    information: costs and margin" as a figure, and missed the revenue on slide 2."""
    for region, revenue in (("North", "410000"), ("South", "385000")):
        deck = tmp_path / f"Report {region}.pptx"
        import pptx

        p = pptx.Presentation()
        for text in (
            f"Report {region}",
            f"Revenue {region} 2025: {revenue} euros",
            "Financial information: costs and margin",
        ):
            p.slides.add_slide(p.slide_layouts[5]).shapes.title.text = text
        p.save(str(deck))
    add(app_client, tmp_path / "Report North.pptx", tmp_path / "Report South.pptx")
    answer = ask(app_client, "Compare the financial information across my documents.")
    lines = [f["line"] for f in answer["knowledge"].get("figures", [])]
    assert lines and all("Revenue" in line for line in lines), lines
    assert not any(line.startswith("Slide 3") for line in lines)


def test_found_in_testing_files_of_one_name_are_told_apart_by_their_folder(
    app_client: TestClient, tmp_path: Path
) -> None:
    """Found in testing: two "Budget plan.txt" in one collection had the same label."""
    root = tmp_path / "Checks"
    for office, text in (("North office", "52000 euros"), ("South office", "37000 euros")):
        (root / office).mkdir(parents=True)
        (root / office / "Budget plan.txt").write_text(f"Budget plan: {text} for 2026.", "utf-8")
    app_client.post("/knowledge/folder", json={"path": str(root)})
    answer = ask(app_client, "What does the budget plan say about 2026?")
    assert sorted(answer["knowledge"]["choice_labels"]) == [
        "Budget plan.txt · North office",
        "Budget plan.txt · South office",
    ]


def _offices(app_client: TestClient, tmp_path: Path) -> None:
    root = tmp_path / "Checks"
    for office, text in (("North office", "52000 euros"), ("South office", "37000 euros")):
        (root / office).mkdir(parents=True)
        (root / office / "Budget plan.txt").write_text(f"Budget plan: {text} for 2026.", "utf-8")
    app_client.post("/knowledge/folder", json={"path": str(root)})


def test_found_in_testing_a_question_naming_both_folders_uses_both_files(
    app_client: TestClient, tmp_path: Path
) -> None:
    """Found in testing: "Compare the budget in the North and South office budget plans" asked
    which file was meant, though the question names both."""
    _offices(app_client, tmp_path)
    answer = ask(app_client, "Compare the budget in the North and South office budget plans")
    assert "choices" not in answer["knowledge"], answer["knowledge"]
    places = {s["place"] or "" for s in answer["sources"]}
    texts = " ".join(s["text"] for s in answer["sources"])
    assert "52000" in texts and "37000" in texts, (places, texts)


def test_found_in_testing_a_question_naming_one_folder_uses_that_file(
    app_client: TestClient, tmp_path: Path
) -> None:
    _offices(app_client, tmp_path)
    answer = ask(app_client, "What does the South office budget plan say?")
    assert "choices" not in answer["knowledge"], answer["knowledge"]
    texts = " ".join(s["text"] for s in answer["sources"])
    assert "37000" in texts and "52000" not in texts, texts


def test_found_in_testing_lines_of_only_passage_numbers_are_removed() -> None:
    """Found in testing: an answer ended with a line holding only "[2]"."""
    answer = "The tasks are:\n- fix the login page [6]\n- add export [4]\n\n[2]\n"
    assert documents.tidy(answer) == "The tasks are:\n- fix the login page [6]\n- add export [4]"
    assert documents.tidy("[1] [2] [3] [4]") == ""
