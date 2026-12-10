"""Every way people ask about their documents uses them, and normal chat stays normal chat.

Found in testing: "could you read my documeunt … in my use my knnowledge" was answered as normal
chat. These prompts, in English, Italian, German and Roman Urdu, with and without "my", with typos,
must all go through My secure knowledge in Auto (whole-library spec F2, B6, B8); the normal chat
prompts must not (T7). With one document, a request to read it gives its summary.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.conftest import LAUNCH_TOKEN, LOOPBACK, FakeAnswers

from aios_backend.config import Settings
from aios_backend.main import create_app
from db.session import Database

ABOUT_DOCUMENTS = [
    # asking to read or summarise
    "could you read my documeunt that are here in my use my knnowledge",
    "why you not read my document which are here in my secure knowledge",
    "Can you read my documents?",
    "please read my files",
    "Summarize the pdf",
    "Summarise this document",
    "Give me a summary of the document",
    "What is this document about?",
    "What's in the pdf?",
    "Explain the document to me",
    "Tell me about my document",
    "Go through my files and tell me what they say",
    "Read the attached file",
    "What does the document contain?",
    "Check my knowledge and tell me what is there",
    "did you have all my document access",
    "Do you have access to my files?",
    "kya tum mere documents dekh sakte ho",
    "Use my knowledge to answer: what is the backend status?",
    "Analyse the pdf",
    "Review this file",
    "Open my document",
    "What are the main points in my documents?",
    # asking about something in them
    "What does the status document say about the search tab?",
    "According to my documents, which endpoints are missing?",
    "In the pdf, what is the status of the knowledge tab?",
    "From my files, what work items are left?",
    "What do my documents say about the backend?",
    "Is there anything about evidence in my files?",
    "Find the backend status document",
    "Which of my files mention the search tab?",
    "Give me a summary of all my documents.",
    "What are the outstanding work items mentioned in my files?",
    # Italian and German
    "Cosa dice il documento sullo stato del backend?",
    "Riassumi i miei documenti",
    "Was steht in meinen Dokumenten über das Backend?",
    "Fasse meine Dateien zusammen",
    # Roman Urdu
    "mere document parho",
    "mere documents ko parh kr batao",
    "is file mein kya likha hai?",
    "is pdf mein kya hai",
    "pdf ka khulasa batao",
    "meri files mein backend ka status kya hai",
    "document parho aur batao",
    "mere sare documents ka summary do",
    "ye document mein kya hai",
    "apne knowledge se batao backend status",
]

NORMAL_CHAT = [
    "hi",
    "hello, how are you?",
    "Write a short poem about spring.",
    "What is the capital of France?",
    "Translate this sentence to Italian: good morning",
    "How do I fix a Python import error?",
    "Explain how a contract works in general",
    "Give me a recipe for pancakes",
    "Tell me a joke",
    "What is 15 percent of 240?",
    "Write an email to thank a colleague",
    "How does photosynthesis work?",
    "What is network security?",
    "How do I make a budget for a holiday?",
    "Explain recursion to a child",
    "What day is it today?",
    "kaise ho?",
    "mujhe ek kahani sunao",
    "python mein list kaise banate hain",
    "aaj mausam kaisa hai",
    "ek email likho shukriya ke liye",
    "What is the difference between TCP and UDP?",
    "Write a haiku about the sea",
    "Can you help me plan a trip to Rome?",
    "What should I eat for dinner?",
    "How do I learn Italian faster?",
    "Summarise the plot of Romeo and Juliet",
    "What is a PDF file format?",
    "How do I convert a Word document to PDF?",
]


@pytest.fixture
def model() -> FakeAnswers:
    return FakeAnswers("From the documents [1].")


@pytest.fixture
def app_client(settings: Settings, db: Database, model: FakeAnswers) -> Iterator[TestClient]:
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as c:
        yield c


@pytest.fixture
def one_document(app_client: TestClient, tmp_path: Path) -> str:
    path = tmp_path / "AIOS-Backend-Status-New-UI.txt"
    path.write_text(
        "AIOS backend status for the new UI. The search tab is done. The knowledge tab is in "
        "progress. Missing endpoints: evidence export and work items. Work items left: titles, "
        "web search.",
        "utf-8",
    )
    [doc] = app_client.post("/knowledge", json={"paths": [str(path)]}).json()
    return str(doc["id"])


def ask(client: TestClient, text: str) -> dict:
    project = client.post("/projects", json={"name": "P", "classification": "internal"}).json()
    conv = client.post(f"/projects/{project['id']}/conversations", json={}).json()
    resp = client.post(
        f"/conversations/{conv['id']}/messages", json={"text": text, "knowledge_mode": "auto"}
    )
    assert resp.status_code == 200, resp.text
    return dict(resp.json()["assistant"])


def test_every_way_of_asking_about_documents_uses_them(
    app_client: TestClient, one_document: str, model: FakeAnswers
) -> None:
    missed = []
    for prompt in ABOUT_DOCUMENTS:
        answer = ask(app_client, prompt)
        knowledge = answer["knowledge"] or {}
        # "Do you have access…" is answered by AIOS itself ("Yes. AIOS can use…").
        used = knowledge.get("used") is True or answer["content"].startswith("Yes. AIOS can use")
        if not used:
            missed.append((prompt, knowledge))
    assert missed == [], "\n".join(f"{p!r}: {k}" for p, k in missed)


def test_normal_chat_never_uses_documents(
    app_client: TestClient, one_document: str, model: FakeAnswers
) -> None:
    used = []
    for prompt in NORMAL_CHAT:
        answer = ask(app_client, prompt)
        if (answer["knowledge"] or {}).get("used"):
            used.append(prompt)
    assert used == []


def test_a_request_to_read_the_only_document_gives_its_summary(
    app_client: TestClient, one_document: str, model: FakeAnswers
) -> None:
    for prompt in ("Summarize the pdf", "mere document parho", "What is this document about?"):
        answer = ask(app_client, prompt)
        assert answer["knowledge"]["summary_of"] == one_document, prompt
        assert "search tab is done" in model.calls[-1]["messages"][-1]["content"]


@pytest.mark.parametrize(
    "prompt",
    [
        "how much document are here in my secure knowledge ?",
        "How many documents are in my library?",
        "How many files do I have?",
        "mere kitne documents hain?",
        "documents kitne hain",
        "Quanti documenti ho?",
        "Wie viele Dokumente habe ich?",
    ],
)
def test_found_in_testing_a_count_is_written_by_code_not_the_ai(
    app_client: TestClient, one_document: str, model: FakeAnswers, prompt: str
) -> None:
    """Found in testing: "how much document are here in my secure knowledge ?" went to the AI,
    which wrote "[1] [2] … [483]". A count comes from the catalogue (R7)."""
    before = len(model.calls)
    answer = ask(app_client, prompt)
    assert len(model.calls) == before  # no AI request
    assert answer["content"].startswith("My secure knowledge holds **1** document: 1 ready")


def test_found_in_testing_every_collection_left_out_is_said_plainly(
    app_client: TestClient, one_document: str
) -> None:
    """Found in testing: with the only collection switched off, the answer said "My secure
    knowledge has no documents yet"."""
    app_client.put(
        "/knowledge/collections/auto", json={"name": "Added one by one", "auto_use": False}
    )
    answer = ask(app_client, "What does the status document say about the search tab?")
    assert answer["knowledge"]["reason"] == "left_out"
    assert (
        "left out of automatic use" in answer["content"]
        and "no documents yet" not in answer["content"]
    )


def test_found_in_testing_a_count_counts_the_whole_library_and_names_what_is_left_out(
    app_client: TestClient, one_document: str, tmp_path: Path
) -> None:
    """Found in testing: with a collection left out of Auto, "how many documents" said 1 while the
    library held 394."""
    folder = tmp_path / "Archive"
    folder.mkdir()
    for i in range(3):
        (folder / f"Old {i}.txt").write_text(f"Old note {i}.", "utf-8")
    app_client.post("/knowledge/folder", json={"path": str(folder)})
    app_client.put("/knowledge/collections/auto", json={"name": "Archive", "auto_use": False})
    answer = ask(app_client, "how many documents are in my secure knowledge?")
    assert answer["content"].startswith("My secure knowledge holds **4** documents")
    assert "**Archive**: 3 documents (left out of automatic use)" in answer["content"]
    assert "Auto searches 1 of them" in answer["content"]
