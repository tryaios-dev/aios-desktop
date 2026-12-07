"""Prompt masking for linked third-party AI models (AIOS-Prompt-Masking-Feature, AC-PM-xx).

Before a conversation goes to a linked model (Claude, ChatGPT, ...), AIOS replaces private details
with numbered placeholders ([EMAIL_1], [IBAN_1], ...) and puts the real values back in the answer.
The placeholder table lives only in memory for one request. The company server and the local model
are sent exactly what they were sent before.

This first part covers the pattern layer (spec section 6, layer A). Names and companies (layer B,
an entity model) and the always-hide list (layer C) come later.
"""

import json
import logging
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.conftest import LAUNCH_TOKEN, LOOPBACK, FakeAnswers

from aios_backend import linked_config, privacy
from aios_backend.apps.chat import service as chat_service
from aios_backend.apps.chat.answers import ModelInfo
from aios_backend.config import Settings
from aios_backend.main import create_app
from aios_common.canonical import b64url_decode, jcs, tagged_hash
from db.models import Message
from db.session import Database

KEY = "sk-ant-" + "a" * 32

EMAIL = "john.carter@example.com"
PHONE = "+39 333 123 4567"
IBAN = "IT60X0542811101000000123456"  # valid mod-97
CARD = "4111 1111 1111 1111"  # valid Luhn
SSN = "123-45-6789"
FISCAL = "RSSMRA85T10A562S"  # Italian codice fiscale
CNIC = "35202-1234567-1"  # Pakistani CNIC
PASSWORD = "Summer2026!"
OPENAI_KEY = "sk-proj-" + "Ab3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF"
GITHUB = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
AWS = "AKIAIOSFODNN7EXAMPLE"
IP = "192.0.2.10"
CRED_URL = "https://admin:hunter22@intranet.example.com/login"

PRIVATE = (
    f"Mail me at {EMAIL} or call {PHONE}. Pay to IBAN {IBAN} with card {CARD}. "
    f"My SSN is {SSN}, codice fiscale {FISCAL}, CNIC {CNIC}. password: {PASSWORD} "
    f"Keys: {OPENAI_KEY} {GITHUB} {AWS}. Server {IP}, see {CRED_URL}."
)
VALUES = (
    EMAIL,
    PHONE,
    IBAN,
    CARD,
    SSN,
    FISCAL,
    CNIC,
    PASSWORD,
    OPENAI_KEY,
    GITHUB,
    AWS,
    IP,
    CRED_URL,
)


def _user(text: str) -> list[dict[str, str]]:
    return [{"role": "system", "content": "You are AIOS."}, {"role": "user", "content": text}]


# ------------------------------------------------------------------------------- the masker
def test_ac_pm_01_every_value_is_replaced_by_its_placeholder() -> None:
    masked = privacy.mask(_user(PRIVATE))
    out = json.dumps(masked.messages)
    for value in VALUES:
        assert value not in out, value
    for tag in (
        "EMAIL",
        "PHONE",
        "IBAN",
        "CARD",
        "ID_NUMBER",
        "PASSWORD",
        "SECRET",
        "IP_ADDRESS",
        "URL",
    ):
        assert f"[{tag}_1]" in out, tag
    # Only the categories, never the values, are counted.
    assert masked.counts["SECRET"] == 3 and masked.counts["EMAIL"] == 1


def test_numbers_that_fail_their_check_are_not_masked() -> None:
    """An order number that fails Luhn, or an IBAN with a wrong check digit, stays as written."""
    text = "Order 4111 1111 1111 1112 and IBAN IT61X0542811101000000123456 total EUR 5,000."
    masked = privacy.mask(_user(text))
    assert "[CARD_" not in json.dumps(masked.messages)
    assert "[IBAN_" not in json.dumps(masked.messages)
    assert "EUR 5,000" in masked.messages[-1]["content"]  # money amounts are kept


def test_age_is_generalised_and_date_of_birth_masked() -> None:
    masked = privacy.mask(_user("I am 34 years old, born 04/07/1990."))
    content = masked.messages[-1]["content"]
    assert "34" not in content and "in their 30s" in content
    assert "04/07/1990" not in content and "[DATE_OF_BIRTH_1]" in content


def test_ac_pm_03_same_value_same_placeholder_across_messages() -> None:
    history = [
        {"role": "system", "content": "You are AIOS."},
        {"role": "user", "content": f"Write to {EMAIL}."},
        {"role": "assistant", "content": f"Sure, I will write to {EMAIL}."},
        {"role": "user", "content": f"Also copy other@example.org and {EMAIL}."},
    ]
    masked = privacy.mask(history)
    assert masked.messages[1]["content"] == "Write to [EMAIL_1]."
    assert masked.messages[2]["content"] == "Sure, I will write to [EMAIL_1]."
    assert masked.messages[3]["content"] == "Also copy [EMAIL_2] and [EMAIL_1]."


def test_the_model_is_told_to_keep_placeholders() -> None:
    masked = privacy.mask(_user(f"Mail {EMAIL}"))
    assert privacy.INSTRUCTION in masked.messages[0]["content"]
    assert masked.messages[0]["content"].startswith("You are AIOS.")
    # Nothing to hide: the messages go as they are, with no instruction.
    plain = privacy.mask(_user("What is the capital of France?"))
    assert plain.messages == _user("What is the capital of France?")


def test_ac_pm_02_restore_also_when_a_placeholder_is_split() -> None:
    masked = privacy.mask(_user(f"Mail {EMAIL} about IBAN {IBAN}"))
    answer = "I will write to [EMAIL_1] and pay [IBAN_1]."
    stream = masked.stream()
    out = "".join(stream.feed(answer[i : i + 3]) for i in range(0, len(answer), 3)) + stream.flush()
    assert out == f"I will write to {EMAIL} and pay {IBAN}."


def test_restoring_is_tolerant_and_never_guesses() -> None:
    masked = privacy.mask(_user(f"Mail {EMAIL}"))
    assert masked.restore("[EMAIL_1]'s inbox") == f"{EMAIL}'s inbox"
    assert masked.restore("Write to EMAIL_1 now") == f"Write to {EMAIL} now"
    assert masked.restore("Write to [email_1]") == f"Write to {EMAIL}"
    assert masked.restore("Ask [PERSON_7] and [EMAIL_9]") == "Ask [PERSON_7] and [EMAIL_9]"
    stream = masked.stream()
    text = "An open [bracket that never closes " + "x" * 60
    assert stream.feed(text) + stream.flush() == text


def test_ac_pm_12_placeholder_like_text_the_person_typed_is_kept() -> None:
    masked = privacy.mask(_user(f"Keep [EMAIL_1] as written; mail {EMAIL}"))
    content = masked.messages[-1]["content"]
    assert content.startswith("Keep [EMAIL_1] as written; mail [EMAIL_2]")
    assert masked.restore("Kept [EMAIL_1], mailed [EMAIL_2].") == f"Kept [EMAIL_1], mailed {EMAIL}."


def test_code_names_are_left_alone_but_secrets_in_code_are_masked() -> None:
    code = f'api_key = "{OPENAI_KEY}"\ndef send_email(user_email): pass'
    content = privacy.mask(_user(code)).messages[-1]["content"]
    assert OPENAI_KEY not in content and "send_email(user_email)" in content


# ------------------------------------------------------------------ the chat path, end to end
@pytest.fixture
def keystore(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    store: dict[str, str] = {}
    monkeypatch.setattr(linked_config, "get_secret", store.get)
    monkeypatch.setattr(linked_config, "set_secret", store.__setitem__)
    monkeypatch.setattr(linked_config, "delete_secret", store.pop)
    return store


@pytest.fixture
def resources(chat: TestClient, keystore: dict[str, str]) -> Iterator[TestClient]:
    chat.app.state.resource_check = lambda rid, key: None  # type: ignore[attr-defined]
    chat.app.state.resource_models = None  # type: ignore[attr-defined]
    yield chat


def _conversation(api: TestClient) -> str:
    project = api.post("/projects", json={"name": "P", "classification": "internal"}).json()
    return str(api.post(f"/projects/{project['id']}/conversations", json={}).json()["id"])


def _on_claude(api: TestClient, conv: str) -> None:
    api.post("/resources/claude/link", json={"api_key": KEY})
    moved = api.post(
        f"/conversations/{conv}/provider",
        json={"to": "resource", "resource_id": "claude", "confirmed": True},
    )
    assert moved.status_code == 200, moved.text


def test_ac_pm_01_a_linked_model_never_receives_the_values(
    resources: TestClient, answers: FakeAnswers
) -> None:
    conv = _conversation(resources)
    _on_claude(resources, conv)
    sent = resources.post(
        f"/conversations/{conv}/messages", json={"text": PRIVATE, "allowed": True}
    )
    assert sent.status_code == 200, sent.text
    out = json.dumps(answers.calls[-1]["messages"])
    for value in VALUES:
        assert value not in out, value
    assert "[EMAIL_1]" in out and privacy.INSTRUCTION in out
    # The person's own message is stored as they wrote it.
    stored = resources.get(f"/conversations/{conv}/messages").json()
    assert stored[0]["content"] == PRIVATE


def test_ac_pm_02_the_answer_shown_and_stored_has_the_real_values(
    resources: TestClient, answers: FakeAnswers
) -> None:
    answers.text = "I will write to [EMAIL_1] today."
    conv = _conversation(resources)
    _on_claude(resources, conv)
    sent = resources.post(
        f"/conversations/{conv}/messages", json={"text": f"Mail {EMAIL}", "allowed": True}
    )
    assert sent.json()["assistant"]["content"] == f"I will write to {EMAIL} today."
    stream = resources.post(
        f"/conversations/{conv}/messages/stream", json={"text": f"Again {EMAIL}", "allowed": True}
    )
    assert stream.status_code == 200, stream.text
    deltas = "".join(
        json.loads(line[6:])["text"]
        for block in stream.text.split("\n\n")
        if block.startswith("event: delta")
        for line in block.split("\n")
        if line.startswith("data: ")
    )
    assert deltas == f"I will write to {EMAIL} today."
    stored = resources.get(f"/conversations/{conv}/messages").json()
    assert stored[-1]["content"] == f"I will write to {EMAIL} today."
    assert "[EMAIL_1]" not in json.dumps(stored)


def test_ac_pm_04_local_model_requests_are_unchanged(
    chat: TestClient, answers: FakeAnswers
) -> None:
    conv = _conversation(chat)
    sent = chat.post(f"/conversations/{conv}/messages", json={"text": PRIVATE})
    assert sent.status_code == 200, sent.text
    out = json.dumps(answers.calls[-1]["messages"])
    assert EMAIL in out and IBAN in out and "[EMAIL_1]" not in out
    assert privacy.INSTRUCTION not in out


def test_ac_pm_05_the_input_commitment_covers_the_masked_bytes(
    resources: TestClient, answers: FakeAnswers, db: Database
) -> None:
    conv = _conversation(resources)
    _on_claude(resources, conv)
    sent = resources.post(
        f"/conversations/{conv}/messages", json={"text": f"Mail {EMAIL}", "allowed": True}
    )
    assistant_id = sent.json()["assistant"]["id"]
    call = answers.calls[-1]
    with db.session() as session:
        row = session.get(Message, assistant_id)
        assert row is not None and row.input_nonce
        nonce = b64url_decode(row.input_nonce)
        event = [e for e in _events(session) if e.get("message_id") == assistant_id][0]
    expected = tagged_hash(
        chat_service.INPUT_TAG,
        nonce + jcs({"model": call["model_id"], "messages": call["messages"]}),
    )
    assert event["input_commitment"] == expected
    assert EMAIL not in json.dumps(call["messages"])


def _events(session: object) -> list[dict[str, object]]:
    from db import models

    rows = session.query(models.EvidenceOutbox).all()  # type: ignore[attr-defined]
    return [json.loads(r.body) if isinstance(r.body, str) else r.body for r in rows]


def test_ac_pm_07_if_masking_fails_nothing_is_sent(
    resources: TestClient, answers: FakeAnswers, monkeypatch: pytest.MonkeyPatch
) -> None:
    conv = _conversation(resources)
    _on_claude(resources, conv)
    before = len(answers.calls)

    def broken(_messages: object) -> object:
        raise RuntimeError("detector crashed")

    monkeypatch.setattr(privacy, "mask", broken)
    sent = resources.post(
        f"/conversations/{conv}/messages", json={"text": f"Mail {EMAIL}", "allowed": True}
    )
    assert sent.status_code == 422
    assert sent.json()["error"] == "masking_failed"
    assert len(answers.calls) == before


def test_ac_pm_08_history_moved_to_a_linked_model_and_ask_again_are_masked(
    resources: TestClient, answers: FakeAnswers
) -> None:
    conv = _conversation(resources)
    # Written on this computer first: the local model gets the real text.
    resources.post(f"/conversations/{conv}/messages", json={"text": f"My IBAN is {IBAN}"})
    assert IBAN in json.dumps(answers.calls[-1]["messages"])
    _on_claude(resources, conv)
    resources.post(
        f"/conversations/{conv}/messages", json={"text": "Summarise this.", "allowed": True}
    )
    assert IBAN not in json.dumps(answers.calls[-1]["messages"])
    again = resources.post(f"/conversations/{conv}/regenerate", json={"allowed": True})
    assert again.status_code == 200, again.text
    assert IBAN not in json.dumps(answers.calls[-1]["messages"])
    assert "[IBAN_1]" in json.dumps(answers.calls[-1]["messages"])


def test_ac_pm_11_masking_is_on_with_no_setup(resources: TestClient, answers: FakeAnswers) -> None:
    conv = _conversation(resources)
    _on_claude(resources, conv)
    resources.post(
        f"/conversations/{conv}/messages", json={"text": f"password: {PASSWORD}", "allowed": True}
    )
    assert PASSWORD not in json.dumps(answers.calls[-1]["messages"])


# ------------------------------------------------------- more kinds of detail (spec section 5)
def test_bank_accounts_addresses_and_health_details_are_masked() -> None:
    text = (
        "Account number: 12345678 at SWIFT DEUTDEFF500. Ship to 221B Baker Street and to "
        "12 Via Roma, Milan. She has diabetes and starts chemioterapia next week."
    )
    content = privacy.mask(_user(text)).messages[-1]["content"]
    for value in (
        "12345678",
        "DEUTDEFF500",
        "221B Baker Street",
        "12 Via Roma",
        "diabetes",
        "chemioterapia",
    ):
        assert value not in content, value
    assert "[BANK_ACCOUNT_1]" in content and "[ADDRESS_1]" in content
    assert "[HEALTH_1]" in content
    assert "next week" in content  # the rest of the sentence stays


def test_always_hide_and_never_hide_words() -> None:
    rules = privacy.policy(hide=["Northgate", "Project Falcon"], allow=["press@example.com"])
    text = "Tell northgate about Project Falcon; cc press@example.com and john@example.com."
    content = privacy.mask(_user(text), rules).messages[-1]["content"]
    assert content == "Tell [TERM_1] about [TERM_2]; cc press@example.com and [EMAIL_1]."


def test_switched_off_categories_are_sent_and_locked_ones_never_are() -> None:
    rules = privacy.policy(off=["EMAIL", "PASSWORD", "SECRET"])
    text = f"Mail {EMAIL}, password: {PASSWORD}, key {AWS}"
    content = privacy.mask(_user(text), rules).messages[-1]["content"]
    assert EMAIL in content
    assert PASSWORD not in content and AWS not in content


def test_an_entity_model_can_add_names_and_companies(monkeypatch: pytest.MonkeyPatch) -> None:
    """Layer B: once an entity model is installed, its names and companies are masked too. A
    stand-in model finds John and Adobe here (the example in the spec)."""
    from aios_backend.privacy import rules as rules_module

    def finder(text: str) -> list[tuple[int, int, str]]:
        found = []
        for word, kind in (("John", "PERSON"), ("Adobe", "COMPANY")):
            at = text.find(word)
            if at >= 0:
                found.append((at, at + len(word), kind))
        return found

    monkeypatch.setattr(rules_module, "ENTITIES", finder)
    masked = privacy.mask(_user("My name is John and I am working at Adobe."))
    assert masked.messages[-1]["content"] == (
        "My name is [PERSON_1] and I am working at [COMPANY_1]."
    )
    answer = masked.stream()
    out = answer.feed("Nice to meet you, [PERSON_1]. What do you do at [COMP")
    out += answer.feed("ANY_1]?") + answer.flush()
    assert out == "Nice to meet you, John. What do you do at Adobe?"


# ------------------------------------------------------------- Settings and the word lists
def _workspace(api: TestClient) -> str:
    return str(api.get("/workspaces").json()[0]["id"])


def test_masking_settings_default_on_and_locked_categories(chat: TestClient) -> None:
    got = chat.get("/settings/masking").json()
    cats = got["categories"]
    # Company names, places, health details and ages are not hidden unless switched on
    # (hiding them usually makes the answer useless); everything else is hidden by default.
    assert {c["id"] for c in cats if not c["on"]} == {"COMPANY", "PLACE", "HEALTH", "AGE"}
    assert {c["id"] for c in cats if c["group"] == "off"} == {"COMPANY", "PLACE", "HEALTH", "AGE"}
    assert {c["id"] for c in cats if c["locked"]} == {"PASSWORD", "SECRET"}
    assert {c["id"] for c in cats if c["group"] == "always_hidden"} == {"PASSWORD", "SECRET"}
    assert got["health_check"] == "off"  # left out of the first version unless switched on
    off = chat.patch("/settings/masking", json={"categories": {"EMAIL": False}})
    assert off.status_code == 200
    assert {c["id"]: c["on"] for c in off.json()["categories"]}["EMAIL"] is False
    locked = chat.patch("/settings/masking", json={"categories": {"SECRET": False}})
    assert locked.status_code == 400 and locked.json() == {"error": "masking_category_locked"}
    unknown = chat.patch("/settings/masking", json={"categories": {"SHOE_SIZE": False}})
    assert unknown.status_code == 400 and unknown.json() == {"error": "masking_category_unknown"}
    back = chat.patch("/settings/masking", json={"categories": {"EMAIL": True, "COMPANY": True}})
    on = {c["id"]: c["on"] for c in back.json()["categories"]}
    assert on["EMAIL"] and on["COMPANY"] and not on["PLACE"]
    everything = chat.patch(
        "/settings/masking",
        json={"categories": {"PLACE": True, "HEALTH": True, "AGE": True}},
    )
    assert all(c["on"] for c in everything.json()["categories"])  # a saved "nothing off" stays


def test_a_switched_off_category_reaches_the_linked_model(
    resources: TestClient, answers: FakeAnswers
) -> None:
    resources.patch("/settings/masking", json={"categories": {"EMAIL": False}})
    conv = _conversation(resources)
    _on_claude(resources, conv)
    resources.post(
        f"/conversations/{conv}/messages",
        json={"text": f"Mail {EMAIL}, password: {PASSWORD}", "allowed": True},
    )
    out = json.dumps(answers.calls[-1]["messages"])
    assert EMAIL in out and PASSWORD not in out


def test_ac_pm_09_always_hide_words_are_masked_and_kept_only_in_chats_db(
    resources: TestClient, answers: FakeAnswers, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    conv = _conversation(resources)
    wid = _workspace(resources)
    url = f"/workspaces/{wid}/masking-terms"
    added = resources.post(url, json={"term": "Northgate", "kind": "hide"})
    assert added.status_code == 201, added.text
    dup = resources.post(url, json={"term": "northgate", "kind": "hide"})
    assert dup.status_code == 409 and dup.json() == {"error": "masking_term_exists"}
    _on_claude(resources, conv)
    resources.post(
        f"/conversations/{conv}/messages",
        json={"text": "Draft a reply to Northgate.", "allowed": True},
    )
    out = json.dumps(answers.calls[-1]["messages"])
    assert "Northgate" not in out and "[TERM_1]" in out
    assert "Northgate" not in caplog.text
    listed = resources.get(url).json()
    assert [(t["term"], t["kind"]) for t in listed] == [("Northgate", "hide")]
    assert resources.delete(f"{url}/{listed[0]['id']}").status_code == 204
    assert resources.get(url).json() == []
    missing = resources.get("/workspaces/00000000-0000-0000-0000-000000000000/masking-terms")
    assert missing.status_code == 404


def test_ac_pm_06_evidence_and_logs_hold_counts_only(
    resources: TestClient, answers: FakeAnswers, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    answers.text = "Sent to [EMAIL_1]."
    conv = _conversation(resources)
    _on_claude(resources, conv)
    resources.post(
        f"/conversations/{conv}/messages",
        json={"text": f"Mail {EMAIL} and {OPENAI_KEY}", "allowed": True},
    )
    done = [
        e for e in resources.get("/evidence").json() if e["event_type"] == "inference_completed"
    ]
    masked = {k: v for k, v in done[-1]["payload"].items() if k.startswith("masked_")}
    assert masked == {"masked_email": 1, "masked_secret": 1}
    everything = json.dumps(resources.get("/evidence").json()) + caplog.text
    for value in (EMAIL, OPENAI_KEY, "[EMAIL_1]", "Sent to"):
        assert value not in everything, value
    # A conversation on this computer has no masked field.
    local = _conversation(resources)
    resources.post(f"/conversations/{local}/messages", json={"text": f"Mail {EMAIL}"})
    events = resources.get("/evidence").json()
    last = [e for e in events if e["event_type"] == "inference_completed"][-1]
    assert not any(k.startswith("masked_") for k in last["payload"])


# ------------------------------------------------------- layer B: the bundled entity model
def test_the_entity_model_masks_names_companies_and_cities() -> None:
    """The spec's example, with the real model (spaCy xx_ent_wiki_sm, on this computer)."""
    masked = privacy.mask(_user("My name is John and I am working at Adobe."))
    assert masked.messages[-1]["content"] == (
        "My name is [PERSON_1] and I am working at [COMPANY_1]."
    )
    assert masked.restore("Nice to meet you, [PERSON_1]. What do you do at [COMPANY_1]?") == (
        "Nice to meet you, John. What do you do at Adobe?"
    )
    italian = privacy.mask(_user("Maria Rossi lavora presso Ferrero a Torino."))
    content = italian.messages[-1]["content"]
    for value in ("Maria Rossi", "Ferrero", "Torino"):
        assert value not in content, value


def test_countries_and_code_names_are_kept() -> None:
    masked = privacy.mask(_user("Sara Bianchi moved from Milan to Italy last year."))
    content = masked.messages[-1]["content"]
    assert "Sara Bianchi" not in content and "Milan" not in content
    assert "Italy" in content
    code = "def send_email(user_name):\n    return smtp.send(user_name)"
    assert privacy.mask(_user(code)).messages[-1]["content"] == code


def test_a_public_name_can_be_left_unmasked_with_the_never_hide_list() -> None:
    """The name is the question ("What was Adobe's revenue?"): the never-hide list keeps it."""
    rules = privacy.policy(allow=["Adobe"])
    content = privacy.mask(_user("What was Adobe's revenue last year?"), rules).messages[-1]
    assert "Adobe" in content["content"]


# ------------------------------------------------------- layer D: the local-model health check
class HealthAnswers(FakeAnswers):
    """The local model names one health detail; a linked model answers as usual."""

    def __init__(self) -> None:
        super().__init__(text="Noted.")
        self.local_reply = '["chronic migraine"]'

    def model(self, provider: str, model_id: str | None) -> ModelInfo | None:
        # No local model until one is chosen (``_local_model`` in the tests).
        if provider == "local" and model_id is None:
            return None
        return super().model(provider, model_id)

    def answer(self, provider: str, model_id: str, messages: list[dict[str, str]]) -> Iterator[str]:
        if provider == "local":
            self.calls.append({"provider": provider, "model_id": model_id, "messages": messages})
            yield self.local_reply
            return
        yield from super().answer(provider, model_id, messages)


@pytest.fixture
def health_answers() -> HealthAnswers:
    return HealthAnswers()


@pytest.fixture
def health_api(
    settings: Settings, db: Database, health_answers: HealthAnswers, keystore: dict[str, str]
) -> Iterator[TestClient]:
    app = create_app(settings, db, health_answers)
    app.state.resource_check = lambda rid, key: None
    app.state.resource_models = None
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(app, client=LOOPBACK, headers=headers) as c:
        yield c


def _conversation_in(api: TestClient, classification: str) -> str:
    project = api.post("/projects", json={"name": "P", "classification": classification}).json()
    return str(api.post(f"/projects/{project['id']}/conversations", json={}).json()["id"])


def _local_model(api: TestClient, db: Database) -> None:
    from db import lookups

    api.get("/settings")  # creates the settings row
    # The health check is off unless switched on, and so are health details.
    switched = api.patch(
        "/settings/masking", json={"categories": {"HEALTH": True}, "health_check": "restricted"}
    )
    assert switched.status_code == 200
    with db.session() as session:
        assert lookups.choose_default_model(session, "qwen3-8b-q4km")
        session.commit()


TEXT = "Please reschedule: I have chronic migraine attacks on Mondays."


def test_restricted_projects_ask_the_local_model_for_health_details(
    health_api: TestClient, health_answers: HealthAnswers, db: Database
) -> None:
    _local_model(health_api, db)
    conv = _conversation_in(health_api, "restricted")
    _on_claude(health_api, conv)
    sent = health_api.post(f"/conversations/{conv}/messages", json={"text": TEXT, "allowed": True})
    assert sent.status_code == 200, sent.text
    local = [c for c in health_answers.calls if c["provider"] == "local"]
    assert local and TEXT in json.dumps(local[-1]["messages"])  # read on this computer
    out = json.dumps(health_answers.calls[-1]["messages"])
    assert health_answers.calls[-1]["provider"] == "resource"
    assert "chronic migraine" not in out and "[HEALTH_1]" in out


def test_the_local_model_cannot_add_words_that_are_not_in_the_text(
    health_api: TestClient, health_answers: HealthAnswers, db: Database
) -> None:
    _local_model(health_api, db)
    health_answers.local_reply = 'Sure! ["Mondays-only flu", "reschedule"] done'
    conv = _conversation_in(health_api, "restricted")
    _on_claude(health_api, conv)
    health_api.post(f"/conversations/{conv}/messages", json={"text": TEXT, "allowed": True})
    out = json.dumps(health_answers.calls[-1]["messages"])
    assert "Mondays-only flu" not in out  # not in the text: ignored
    assert "[HEALTH_1]" in out  # "reschedule" is in the text, so it is hidden as asked


def test_other_projects_and_off_skip_the_health_check(
    health_api: TestClient, health_answers: HealthAnswers, db: Database
) -> None:
    _local_model(health_api, db)
    conv = _conversation_in(health_api, "internal")
    _on_claude(health_api, conv)
    health_api.post(f"/conversations/{conv}/messages", json={"text": TEXT, "allowed": True})
    assert not [c for c in health_answers.calls if c["provider"] == "local"]
    assert "chronic migraine" in json.dumps(health_answers.calls[-1]["messages"])
    health_api.patch("/settings/masking", json={"health_check": "off"})
    restricted = _conversation_in(health_api, "restricted")
    _on_claude(health_api, restricted)
    health_api.post(f"/conversations/{restricted}/messages", json={"text": TEXT, "allowed": True})
    assert not [c for c in health_answers.calls if c["provider"] == "local"]
    got = health_api.get("/settings/masking").json()
    assert got["health_check"] == "off" and got["enabled"] is True


def test_without_a_local_model_the_other_layers_still_mask(
    health_api: TestClient, health_answers: HealthAnswers
) -> None:
    conv = _conversation_in(health_api, "restricted")
    _on_claude(health_api, conv)
    sent = health_api.post(
        f"/conversations/{conv}/messages",
        json={"text": f"{TEXT} Mail {EMAIL}", "allowed": True},
    )
    assert sent.status_code == 200, sent.text
    out = json.dumps(health_answers.calls[-1]["messages"])
    assert EMAIL not in out and "[EMAIL_1]" in out


# ------------------------------------------------------------------ the operator's switch
def test_the_operator_can_switch_prompt_masking_off(
    settings: Settings, db: Database, answers: FakeAnswers, keystore: dict[str, str], tmp_path: Path
) -> None:
    from aios_backend import config
    from aios_backend.privacy import rules as rules_module

    operator = tmp_path / "operator.json"
    operator.write_text(json.dumps({"prompt_masking": False}), "utf-8")
    assert config.masking_from_file(operator) == {"prompt_masking": False}
    operator.write_text(json.dumps({"prompt_masking": False, "api_key": "x"}), "utf-8")
    assert config.masking_from_file(operator) == {}  # an unexpected file keeps masking on
    assert config.masking_from_file(tmp_path / "missing.json") == {}

    app = create_app(replace(settings, prompt_masking=False), db, answers)
    app.state.resource_check = lambda rid, key: None
    app.state.resource_models = None
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    try:
        with TestClient(app, client=LOOPBACK, headers=headers) as api:
            assert api.get("/settings/masking").json()["enabled"] is False
            conv = _conversation(api)
            _on_claude(api, conv)
            api.post(
                f"/conversations/{conv}/messages", json={"text": f"Mail {EMAIL}", "allowed": True}
            )
            out = json.dumps(answers.calls[-1]["messages"])
            assert EMAIL in out and privacy.INSTRUCTION not in out
    finally:
        rules_module.ENABLED = True


def test_a_single_stop_word_is_never_a_name() -> None:
    """spaCy's English and Italian stop words, read when they are first needed (not at import)."""
    pytest.importorskip("spacy")
    from aios_backend.privacy import entities

    assert not entities._keep("The", "PERSON") and not entities._keep("Questo", "PERSON")
    assert not entities._keep("Keep", "PERSON")  # AIOS's own list
    assert entities._keep("Marco Rossi", "PERSON")
