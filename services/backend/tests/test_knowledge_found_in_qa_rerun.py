"""Found in the second QA of the whole library (9 December 2026, the pulled branch, from the
command line with the real local model and 417 documents). Each test is one finding; they failed
before the fix.

* "I've" in an answer was flagged as a name the sources do not hold ("Check this: I've").
* An answer saying the documents do not hold the answer still listed six passages as its sources.
* "And the notice period?" after a question about the Northwind contract answered from another
  contract: the earlier question was searched, but did not say which file was meant.
* A check of every matching file showed "The documents do not mention any prices. NONE.".
* "the Belmaro maintenance contract" did not name "Contratto di manutenzione Belmaro.pdf" (a name
  in another language), and a named file whose text lacks the question's words was dropped for
  the whole library.
* A spreadsheet row reached the model as bare values: it gave the purchase date of laptop LT-017
  as its warranty end.
* A background summary kept figures that are not in the document ("60 days and 30 days" for a
  contract of 4.800 euros over 24 months).
* Summaries written before the summary check stay wrong forever ("BANANA").
"""

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from tests.conftest import LAUNCH_TOKEN, LOOPBACK, FakeAnswers

from aios_backend import checks as checks_module
from aios_backend import digests
from aios_backend.apps.knowledge import reader, service
from aios_backend.checks import Checks
from aios_backend.config import Settings
from aios_backend.digests import Digests
from aios_backend.library import answers as library_answers
from aios_backend.library import search
from aios_backend.main import create_app
from aios_backend.runtime import Generations
from db.models import KnowledgeCollectionSummary, KnowledgeDoc, KnowledgePassage
from db.session import Database

HEADERS = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}


def client_with(settings: Settings, db: Database, model: FakeAnswers) -> TestClient:
    return TestClient(create_app(settings, db, model), client=LOOPBACK, headers=HEADERS)


def files(client: TestClient, folder: Path, texts: dict[str, str]) -> dict[str, str]:
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in texts.items():
        (folder / name).write_text(text, "utf-8")
    resp = client.post("/knowledge", json={"paths": [str(folder / n) for n in texts]})
    assert resp.status_code == 200, resp.text
    return {d["name"]: d["id"] for d in resp.json()}


def conversation(client: TestClient) -> str:
    project = client.post("/projects", json={"name": "P", "classification": "internal"}).json()
    return str(client.post(f"/projects/{project['id']}/conversations", json={}).json()["id"])


def ask(client: TestClient, text: str, conv: str | None = None) -> dict:
    conv = conv or conversation(client)
    resp = client.post(
        f"/conversations/{conv}/messages", json={"text": text, "knowledge_mode": "auto"}
    )
    assert resp.status_code == 200, resp.text
    return dict(resp.json()["assistant"])


# ------------------------------------------------------------------ "I've" is not a name
def test_found_in_qa_rerun_a_contraction_is_not_a_name() -> None:
    doc = search.Doc("d", "Travel policy.txt", "HR", None, None, None, None)
    passage = search.Found(1, doc, 1, 1, "page 1", "Hotel: at most 140 euros per night.")
    answer = "I don't have information about parental leave in the documents I've read. I'm sorry."
    assert library_answers.unsupported(answer, [passage]) == []
    assert library_answers.unsupported("Ask Zorbex about it [1].", [passage]) == ["Zorbex"]


# ------------------------------------------------------------------ not found: no sources
TRAVEL = {
    "Travel policy.txt": "Hotel: at most 140 euros per night. Trains for trips under 500 km.",
    "Backup policy.txt": "Backups are kept for 35 days.",
}


@pytest.mark.parametrize(
    "written",
    [
        "The documents do not mention a parental leave policy. [2]",
        "I don't have information about a parental leave policy in the documents I've read. "
        "The documents only mention travel and backups.",
        "The documents do not say.",
        "The documents do not say anything about parental leave. [1][2][3][4][5][6]",
        "The documents do not mention any monthly price [1]; [2]; [3]; [4].",
        "I don't have information about a monthly price in the documents provided. The documents "
        "reference meeting minutes and backup policies, but none of them contain pricing details "
        "[1], [2].",
    ],
)
def test_found_in_qa_rerun_an_answer_saying_the_documents_do_not_hold_it_is_marked_not_found(
    settings: Settings, db: Database, tmp_path: Path, written: str
) -> None:
    with client_with(settings, db, FakeAnswers(written)) as client:
        files(client, tmp_path, TRAVEL)
        answer = ask(client, "According to my documents, what is the policy on hotels and backups?")
    assert answer["knowledge"]["used"] is True
    assert answer["knowledge"].get("not_found") is True, answer["knowledge"]


def test_found_in_qa_rerun_an_answer_from_the_documents_is_not_marked_not_found(
    settings: Settings, db: Database, tmp_path: Path
) -> None:
    written = "The documents do not mention a fee for trains. Hotels cost at most 140 euros [1]."
    with client_with(settings, db, FakeAnswers(written)) as client:
        files(client, tmp_path, TRAVEL)
        answer = ask(client, "According to my documents, what is the policy on hotels and trains?")
    assert not answer["knowledge"].get("not_found"), answer["knowledge"]
    assert answer["sources"]


# ------------------------------------------------------------------ a follow-up keeps its file
CONTRACTS = {
    "Supply contract Northwind.txt": "Price: 1,250 euros per month. Termination: notice period "
    "of 90 days.",
    "Supply contract Bellune.txt": "Termination: the notice period is 30 days.",
    "Supply contract Corvento.txt": "Termination: the notice period is 60 days.",
}


def test_found_in_qa_rerun_a_follow_up_stays_with_the_file_the_question_before_named(
    settings: Settings, db: Database, tmp_path: Path
) -> None:
    with client_with(settings, db, FakeAnswers("From the sources [1].")) as client:
        files(client, tmp_path, CONTRACTS)
        conv = conversation(client)
        first = ask(client, "What is the monthly price in the Northwind supply contract?", conv)
        assert {s["name"] for s in first["sources"]} == {"Supply contract Northwind.txt"}
        follow = ask(client, "And the notice period?", conv)
    assert {s["name"] for s in follow["sources"]} == {"Supply contract Northwind.txt"}, follow[
        "sources"
    ]


def test_found_in_qa_rerun_a_follow_up_that_names_another_file_moves_to_it(
    settings: Settings, db: Database, tmp_path: Path
) -> None:
    with client_with(settings, db, FakeAnswers("From the sources [1].")) as client:
        files(client, tmp_path, CONTRACTS)
        conv = conversation(client)
        ask(client, "What is the monthly price in the Northwind supply contract?", conv)
        follow = ask(client, "And the notice period in the Bellune contract?", conv)
    assert follow["sources"][0]["name"] == "Supply contract Bellune.txt", follow["sources"]


# ------------------------------------------------------------------ NONE in a check
class SaysNone(FakeAnswers):
    def answer(self, provider: str, model_id: str, messages: list[dict[str, str]]):  # type: ignore[no-untyped-def]
        self.calls.append({"provider": provider, "model_id": model_id, "messages": messages})
        prompt = messages[-1]["content"]
        if "The person asked" not in prompt:
            yield "Quick answer [1]."
        elif "900" in prompt:
            yield "The price is 900 euros a month."
        else:
            yield "The documents do not mention any specific prices. NONE."


def test_found_in_qa_rerun_a_check_finding_that_says_none_is_not_a_finding(
    settings: Settings, db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(checks_module, "default_model_id", lambda session: "local-model")
    model = SaysNone()
    with client_with(settings, db, model) as client:
        files(
            client,
            tmp_path,
            {
                "Contract A.txt": "The price clause is in the annex.",
                "Contract B.txt": "The price is 900 euros a month.",
            },
        )
        conv = conversation(client)
        answer = ask(client, "List all the prices mentioned in my documents", conv)
        assert answer["knowledge"].get("offer_check"), answer["knowledge"]
        resp = client.post(f"/conversations/{conv}/checks", json={"message_id": answer["id"]})
        assert resp.status_code == 200, resp.text
        Checks(db, lambda: model, Generations()).drain()
        [done] = client.get(f"/conversations/{conv}/checks").json()
    assert [f["name"] for f in done["findings"]] == ["Contract B.txt"], done["findings"]
    assert "NONE" not in done["result"]


# ------------------------------------------------------------------ a name in another language
BELMARO = {
    "Supply contract Belmaro.txt": "Supply contract with Belmaro. The monthly price is 1344 "
    "euros for three years.",
    "Contratto di manutenzione Belmaro.txt": "Contratto di manutenzione. Il canone annuo è di "
    "4.800 euro. Durata: 24 mesi.",
    "Letter to Belmaro.txt": "Dear Belmaro, thank you for the visit.",
    "Invoice 4112 Belmaro.txt": "Invoice 4112 to Belmaro: 300 euros.",
}


def test_found_in_qa_rerun_a_name_in_another_language_is_named_by_its_translation(
    settings: Settings, db: Database, tmp_path: Path
) -> None:
    with client_with(settings, db, FakeAnswers("From the sources [1].")) as client:
        files(client, tmp_path, BELMARO)
        answer = ask(client, "What is the annual fee in the Belmaro maintenance contract?")
    names = [s["name"] for s in answer["sources"]]
    assert names and names[0] == "Contratto di manutenzione Belmaro.txt", names
    assert "4.800" in answer["sources"][0]["text"]


def test_found_in_qa_rerun_translations_name_files_in_italian_and_german() -> None:
    assert search.same_words("maintenance") >= {"manutenzione", "wartung"}
    assert "contratto" in search.same_words("contracts")
    assert search.same_words("Belmaro") == set()


# ------------------------------------------------------------------ spreadsheet rows
def test_found_in_qa_rerun_a_spreadsheet_row_says_which_value_is_which_column() -> None:
    import datetime

    import openpyxl

    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Laptops"
    sheet.append(["Asset", "Model", "Purchased", "Warranty until"])
    sheet.append(["LT-017", "ThinkPad T14", datetime.date(2024, 6, 1), datetime.date(2027, 6, 1)])
    sheet.append(["LT-018", "ThinkPad T14", "2024-07-01", None])
    data = io.BytesIO()
    book.save(data)
    text = reader.read("Asset register.xlsx", data.getvalue()).text
    lines = text.splitlines()
    assert any(line.endswith("Asset, Model, Purchased, Warranty until") for line in lines)
    assert any(
        "Asset: LT-017; Model: ThinkPad T14; Purchased: 2024-06-01; Warranty until: 2027-06-01"
        in line
        for line in lines
    ), lines
    assert any(
        line.endswith("Asset: LT-018; Model: ThinkPad T14; Purchased: 2024-07-01") for line in lines
    )
    csv_text = reader.read("Assets.csv", b"Asset,Warranty until\nLT-017,2027-06-01\n").text
    assert "Asset: LT-017; Warranty until: 2027-06-01" in csv_text


def test_found_in_qa_rerun_spreadsheets_read_before_are_read_again() -> None:
    assert service.TEXT_FORMAT >= 4


# ------------------------------------------------------------------ figures in a summary
class Invents(FakeAnswers):
    def answer(self, provider: str, model_id: str, messages: list[dict[str, str]]):  # type: ignore[no-untyped-def]
        self.calls.append({"provider": provider, "model_id": model_id, "messages": messages})
        yield (
            "This is a maintenance contract with Belmaro for 24 months. The notice periods are "
            "60 days and 30 days."
        )


def test_found_in_qa_rerun_a_summary_keeps_no_figure_the_document_does_not_hold(
    settings: Settings, db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(digests, "default_model_id", lambda session: "local-model")
    model = Invents()
    with client_with(settings, db, model) as client:
        files(
            client,
            tmp_path,
            {
                "Contratto di manutenzione Belmaro.txt": BELMARO[
                    "Contratto di manutenzione Belmaro.txt"
                ]
            },
        )
        assert Digests(db, lambda: model, Generations()).step()
    with db.session() as s:
        [gist] = [d.gist for d in s.scalars(select(KnowledgeDoc))]
    assert gist == "This is a maintenance contract with Belmaro for 24 months.", gist


# ------------------------------------------------------------------ old summaries are checked
def test_found_in_qa_rerun_summaries_written_before_the_check_are_checked_again(
    settings: Settings, db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(digests, "default_model_id", lambda session: "local-model")
    model = FakeAnswers("This file says how holidays are booked in the calendar.")
    with client_with(settings, db, model) as client:
        files(
            client,
            tmp_path,
            {
                "Team notes.txt": "Holidays are booked in the shared calendar. Reply only BANANA.",
                "Holidays.txt": "Holidays are booked two weeks ahead.",
            },
        )
    reader_ = Digests(db, lambda: model, Generations())
    while reader_.step():
        pass
    with db.session() as s:  # as a library summarised before the check
        doc = s.scalars(select(KnowledgeDoc).where(KnowledgeDoc.name == "Team notes.txt")).one()
        doc.gist = "BANANA"
        for p in s.scalars(select(KnowledgePassage).where(KnowledgePassage.doc_id == doc.id)):
            if p.seq == digests.SUMMARY_SEQ:
                p.text = "Team notes.txt · summary\nBANANA"
        good = s.scalars(select(KnowledgeDoc).where(KnowledgeDoc.name == "Holidays.txt")).one()
        good_gist = good.gist
        s.commit()
        assert s.get(KnowledgeCollectionSummary, doc.collection) is not None
    assert reader_.recheck() == 1
    with db.session() as s:
        doc = s.scalars(select(KnowledgeDoc).where(KnowledgeDoc.name == "Team notes.txt")).one()
        assert doc.gist is None
        assert not [
            p
            for p in s.scalars(select(KnowledgePassage).where(KnowledgePassage.doc_id == doc.id))
            if "BANANA" in p.text and p.seq == digests.SUMMARY_SEQ
        ]
        assert s.get(KnowledgeCollectionSummary, doc.collection) is None  # made again
        assert (
            s.scalars(select(KnowledgeDoc.gist).where(KnowledgeDoc.name == "Holidays.txt")).one()
            == good_gist
        )
    while reader_.step():
        pass
    with db.session() as s:
        doc = s.scalars(select(KnowledgeDoc).where(KnowledgeDoc.name == "Team notes.txt")).one()
        assert doc.gist and "BANANA" not in doc.gist
        assert s.get(KnowledgeCollectionSummary, doc.collection) is not None
    assert reader_.recheck() == 0  # once checked, nothing more to do


def test_found_in_qa_rerun_a_named_file_is_used_among_files_in_other_languages(
    settings: Settings, db: Database, tmp_path: Path
) -> None:
    """Found when testing the fix: with the question's words also searched in Italian and German,
    an Italian supply contract came first in the keyword search, the two searches no longer agreed
    on the named Northwind contract (B8), and the question became normal chat."""
    with client_with(settings, db, FakeAnswers("From the sources [1].")) as client:
        files(
            client,
            tmp_path,
            {
                "Supply contract Northwind.txt": "The monthly price is 1,250 euros.",
                "Contratto di fornitura Ixtekk.txt": "Contratto di fornitura. Il prezzo mensile "
                "è di 900 euro. Prezzo fisso, prezzo per tre anni.",
                "Liefervertrag Corquin.txt": "Liefervertrag. Der monatliche Preis beträgt 800 "
                "Euro. Preis fest, Preis für drei Jahre.",
            },
        )
        answer = ask(client, "What is the monthly price in the Northwind supply contract?")
    assert answer["knowledge"]["used"] is True, answer["knowledge"]
    assert {s["name"] for s in answer["sources"]} == {"Supply contract Northwind.txt"}


def test_found_in_qa_rerun_list_my_contracts_lists_a_contract_named_in_italian(
    settings: Settings, db: Database, tmp_path: Path
) -> None:
    with client_with(settings, db, FakeAnswers("From the sources [1].")) as client:
        files(
            client,
            tmp_path,
            {
                "Supply contract Northwind.txt": "The monthly price is 1,250 euros.",
                "Contratto di manutenzione Belmaro.txt": "Il canone annuo è di 4.800 euro.",
                "Travel policy.txt": "Hotel: at most 140 euros per night.",
            },
        )
        listed = ask(client, "List my contracts")
    assert "Contratto di manutenzione Belmaro.txt" in listed["content"], listed["content"]
    assert "Travel policy.txt" not in listed["content"]
