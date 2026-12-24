"""Prompt masking that the person sees and controls (AIOS: hiding private details before they
reach a cloud AI model): the preview under the message box, in "Allow once" and in Review; the
three choices per detail and "Hide this"; one placeholder per value for the whole conversation;
the record of each sent message; the lighter rule for Perplexity; moving a conversation; and what
the organisation locks.
"""

import json
import re
from collections.abc import Iterable, Iterator

import pytest
from fastapi.testclient import TestClient
from tests.conftest import FakeAnswers

from aios_backend import linked_config
from aios_backend.privacy import rules as rules_module

KEY = "sk-ant-" + "a" * 32
EMAIL = "daniel.price@harbourline.example"
PHONE = "+44 7700 900123"
TEXT = (
    "Draft a welcome note for Sara Bianchi, who joins from Northwind Design on 4 January. "
    f"Her manager is Tom Reed. Sign it from me, {EMAIL}, mobile {PHONE}."
)
NAMES = {"Sara Bianchi": "PERSON", "Tom Reed": "PERSON", "Northwind Design": "COMPANY"}


def _entities(text: str) -> Iterable[tuple[int, int, str]]:
    """A stand-in for the entity model: these names, wherever they appear."""
    for name, category in NAMES.items():
        for m in re.finditer(re.escape(name), text):
            yield m.start(), m.end(), category


@pytest.fixture
def api(chat: TestClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    store: dict[str, str] = {}
    monkeypatch.setattr(linked_config, "get_secret", store.get)
    monkeypatch.setattr(linked_config, "set_secret", store.__setitem__)
    monkeypatch.setattr(linked_config, "delete_secret", store.pop)
    monkeypatch.setattr(rules_module, "ENTITIES", _entities)
    chat.app.state.resource_check = lambda rid, key: None  # type: ignore[attr-defined]
    chat.app.state.resource_models = None  # type: ignore[attr-defined]
    yield chat


def _conversation(api: TestClient, resource: str = "claude", model: str | None = None) -> str:
    project = api.post("/projects", json={"name": "P", "classification": "internal"}).json()
    conv = str(api.post(f"/projects/{project['id']}/conversations", json={}).json()["id"])
    assert api.post(f"/resources/{resource}/link", json={"api_key": KEY}).status_code == 200
    body = {"to": "resource", "resource_id": resource, "confirmed": True}
    if model:
        body["model_id"] = model
    assert api.post(f"/conversations/{conv}/provider", json=body).status_code == 200
    return conv


def _preview(api: TestClient, conv: str, **body: object) -> dict:  # type: ignore[type-arg]
    got = api.post(f"/conversations/{conv}/masking/preview", json=body)
    assert got.status_code == 200, got.text
    return got.json()  # type: ignore[no-any-return]


def _sent_text(answers: FakeAnswers) -> str:
    return json.dumps(answers.calls[-1]["messages"])


def _shown(preview: dict) -> str:  # type: ignore[type-arg]
    return "".join(s["text"] for s in preview["messages"][0]["segments"])


# ------------------------------------------------------------------ what Review shows
def test_review_shows_exactly_what_the_model_receives(
    api: TestClient, answers: FakeAnswers
) -> None:
    conv = _conversation(api)
    got = _preview(api, conv, scope="send", text=TEXT)
    assert got["applies"] and got["hidden"] == 4 and got["sent"] == 0
    assert got["counts"] == {"EMAIL": 1, "PERSON": 2, "PHONE": 1}
    assert _shown(got) == (
        "Draft a welcome note for [PERSON_1], who joins from Northwind Design on 4 January. "
        "Her manager is [PERSON_2]. Sign it from me, [EMAIL_1], mobile [PHONE_1]."
    )  # company names are not hidden unless switched on
    assert [(d["value"], d["key"]) for d in got["details"]] == [
        ("Sara Bianchi", "PERSON_1"),
        ("Tom Reed", "PERSON_2"),
        (EMAIL, "EMAIL_1"),
        (PHONE, "PHONE_1"),
    ]
    sent = api.post(f"/conversations/{conv}/messages", json={"text": TEXT, "allowed": True})
    assert sent.status_code == 200, sent.text
    out = _sent_text(answers)
    for part in ("[PERSON_1]", "[PERSON_2]", "[EMAIL_1]", "[PHONE_1]"):
        assert part in out
    assert "Sara Bianchi" not in out and EMAIL not in out


def test_nothing_found_and_a_password(api: TestClient) -> None:
    conv = _conversation(api)
    none = _preview(api, conv, scope="send", text="Make the checklist shorter.")
    assert none["applies"] and none["hidden"] == 0 and not none["details"]
    found = _preview(
        api, conv, scope="send", text="The password is Winter2026! Tell Tom Reed how to sign in."
    )
    assert found["password"] and found["hidden"] == 2
    password = next(d for d in found["details"] if d["category"] == "PASSWORD")
    assert password["locked"] and password["key"] == "PASSWORD_1"


def test_not_sent_to_a_cloud_model_nothing_applies(api: TestClient) -> None:
    project = api.post("/projects", json={"name": "P", "classification": "internal"}).json()
    conv = str(api.post(f"/projects/{project['id']}/conversations", json={}).json()["id"])
    assert _preview(api, conv, scope="send", text=TEXT)["applies"] is False


# ------------------------------------------------------------------ the person's choices
def test_send_this_time_goes_once_and_is_shown(api: TestClient, answers: FakeAnswers) -> None:
    conv = _conversation(api)
    got = _preview(api, conv, scope="send", text=TEXT, send_once=["Sara Bianchi"])
    assert got["hidden"] == 3 and got["sent"] == 1
    sara = next(d for d in got["details"] if d["value"] == "Sara Bianchi")
    assert sara["action"] == "sent" and sara["key"] is None
    tom = next(d for d in got["details"] if d["value"] == "Tom Reed")
    assert tom["key"] == "PERSON_2"  # the others keep their numbers
    assert "Sara Bianchi" in _shown(got)
    body = {"text": TEXT, "allowed": True, "send_once": ["Sara Bianchi"]}
    assert api.post(f"/conversations/{conv}/messages", json=body).status_code == 200
    assert "Sara Bianchi" in _sent_text(answers)
    # Only this time: the next message hides it again.
    api.post(
        f"/conversations/{conv}/messages", json={"text": "Thanks Sara Bianchi", "allowed": True}
    )
    assert "Sara Bianchi" not in _sent_text(answers)


def test_always_send_in_this_conversation_and_hide_this(
    api: TestClient, answers: FakeAnswers
) -> None:
    conv = _conversation(api)
    choose = f"/conversations/{conv}/masking/choices"
    assert api.put(choose, json={"value": "Tom Reed", "choice": "send"}).status_code == 204
    assert api.put(choose, json={"value": "Northwind Design", "choice": "hide"}).status_code == 204
    got = _preview(api, conv, scope="send", text=TEXT)
    by_value = {d["value"]: d for d in got["details"]}
    assert by_value["Tom Reed"]["action"] == "sent" and by_value["Tom Reed"]["always_send"]
    assert by_value["Northwind Design"]["action"] == "hidden"
    assert by_value["Northwind Design"]["hidden_by_you"]
    api.post(f"/conversations/{conv}/messages", json={"text": TEXT, "allowed": True})
    out = _sent_text(answers)
    assert "Tom Reed" in out and "Northwind Design" not in out
    # Back to AIOS's choice.
    assert api.put(choose, json={"value": "Tom Reed", "choice": None}).status_code == 204
    assert (
        next(
            d
            for d in _preview(api, conv, scope="send", text=TEXT)["details"]
            if d["value"] == "Tom Reed"
        )["action"]
        == "hidden"
    )


def test_a_password_is_never_sent(api: TestClient, answers: FakeAnswers) -> None:
    conv = _conversation(api)
    text = "The password is Winter2026! for the intranet."
    body = {"text": text, "allowed": True, "send_once": ["Winter2026!"]}
    assert api.post(f"/conversations/{conv}/messages", json=body).status_code == 200
    assert "Winter2026!" not in _sent_text(answers)
    refused = api.put(
        f"/conversations/{conv}/masking/choices", json={"value": "Winter2026!", "choice": "send"}
    )
    assert refused.status_code == 400 and refused.json() == {"error": "masking_value_locked"}


# ------------------------------------------------------------------ one placeholder per value
def test_a_value_keeps_its_placeholder_and_every_copy_is_hidden(
    api: TestClient, answers: FakeAnswers
) -> None:
    conv = _conversation(api)
    api.post(f"/conversations/{conv}/messages", json={"text": TEXT, "allowed": True})
    answers.text = "Noted."
    second = "Also invite Tom Reed and copy Sara Bianchi."
    got = _preview(api, conv, scope="send", text=second)
    assert _shown(got) == "Also invite [PERSON_2] and copy [PERSON_1]."  # same as before
    api.post(f"/conversations/{conv}/messages", json={"text": second, "allowed": True})
    out = _sent_text(answers)
    assert "Also invite [PERSON_2] and copy [PERSON_1]." in out
    assert "Tom Reed" not in out and "Sara Bianchi" not in out


# ------------------------------------------------------------------ the record of a sent message
def test_each_sent_message_keeps_what_the_model_received(api: TestClient) -> None:
    conv = _conversation(api)
    sent = api.post(f"/conversations/{conv}/messages", json={"text": TEXT, "allowed": True}).json()
    user = sent["user"]
    assert user["hidden"] == 4 and user["sent_as_is"] == 0
    assert sent["assistant"]["hidden"] is None
    listed = api.get(f"/conversations/{conv}/messages").json()
    assert listed[0]["hidden"] == 4
    record = api.get(f"/conversations/{conv}/messages/{user['id']}/masking").json()
    assert "".join(s["text"] for s in record["text"]).startswith(
        "Draft a welcome note for [PERSON_1]"
    )
    assert {p["key"]: p["value"] for p in record["placeholders"]} == {
        "PERSON_1": "Sara Bianchi",
        "PERSON_2": "Tom Reed",
        "EMAIL_1": EMAIL,
        "PHONE_1": PHONE,
    }
    assert record["model_name"] == "Claude Opus 5.5"
    nothing = api.post(
        f"/conversations/{conv}/messages", json={"text": "Shorter please.", "allowed": True}
    ).json()
    assert nothing["user"]["hidden"] is None
    missing = api.get(f"/conversations/{conv}/messages/{nothing['user']['id']}/masking")
    assert missing.status_code == 404


# ------------------------------------------------------------------ Perplexity and moving
def test_perplexity_keeps_names_for_its_web_search(api: TestClient, answers: FakeAnswers) -> None:
    conv = _conversation(api, "perplexity", "perplexity/sonar")
    got = _preview(api, conv, scope="send", text=TEXT)
    assert got["hidden"] == 2 and "Sara Bianchi" in _shown(got)  # email and phone only
    api.post(f"/conversations/{conv}/messages", json={"text": TEXT, "allowed": True})
    out = _sent_text(answers)
    assert "Sara Bianchi" in out and EMAIL not in out


def test_moving_counts_the_details_across_the_whole_conversation(
    api: TestClient, answers: FakeAnswers
) -> None:
    project = api.post("/projects", json={"name": "P", "classification": "internal"}).json()
    conv = str(api.post(f"/projects/{project['id']}/conversations", json={}).json()["id"])
    answers.text = f"Sure, I will write to {EMAIL}."
    api.post(f"/conversations/{conv}/messages", json={"text": TEXT})  # on this computer
    assert api.post("/resources/claude/link", json={"api_key": KEY}).status_code == 200
    got = _preview(api, conv, scope="move", resource_id="claude")
    assert got["applies"] and got["hidden"] == 4
    assert [m["role"] for m in got["messages"]] == ["user", "assistant"]
    assert "[EMAIL_1]" in "".join(s["text"] for s in got["messages"][1]["segments"])


# ------------------------------------------------------------------ the organisation
def test_what_the_organisation_locks_cannot_be_switched_off_or_sent(
    api: TestClient, answers: FakeAnswers, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rules_module, "ORG_LOCKED", frozenset({"PHONE"}))
    monkeypatch.setattr(rules_module, "ORG_HIDE", ("Northwind Design",))
    settings = api.get("/settings/masking").json()
    phone = next(c for c in settings["categories"] if c["id"] == "PHONE")
    assert phone["locked"] and phone["by_organisation"]
    assert settings["organisation_hide"] == ["Northwind Design"]
    off = api.patch("/settings/masking", json={"categories": {"PHONE": False}})
    assert off.status_code == 400
    conv = _conversation(api)
    body = {"text": TEXT, "allowed": True, "send_once": [PHONE]}
    api.post(f"/conversations/{conv}/messages", json=body)
    out = _sent_text(answers)
    assert PHONE not in out and "Northwind Design" not in out


# ------------------------------------------------------------------ a name typed in lower case
def test_ac_DM_B11_a_name_in_lower_case_is_listed_and_hidden_only_where_chosen(
    api: TestClient, answers: FakeAnswers
) -> None:
    """ "bianchi" may be the word or Sara Bianchi: it goes as written and Allow once lists each
    copy in its sentence. "Hide this one" hides that copy, in this request and the next ones."""
    conv = _conversation(api)
    text = "Sara Bianchi starts Monday. Tell bianchi the desk is ready. Ask bianchi too."
    got = _preview(api, conv, scope="send", text=text)
    assert [(u["value"], u["name"], u["key"]) for u in got["unsure"]] == [
        ("bianchi", "Sara Bianchi", None),
        ("bianchi", "Sara Bianchi", None),
    ]
    first = got["unsure"][0]
    assert first["before"].endswith("Monday. Tell ") and first["after"].startswith(" the desk")
    copies = f"/conversations/{conv}/masking/copies"
    assert api.put(copies, json={"id": first["id"], "hide": True}).status_code == 204
    got = _preview(api, conv, scope="send", text=text)
    assert [u["key"] for u in got["unsure"]] == ["PERSON_1", None]
    assert [d["value"] for d in got["details"]] == ["Sara Bianchi"]  # not a choice for every copy
    api.post(f"/conversations/{conv}/messages", json={"text": text, "allowed": True})
    assert "Tell [PERSON_1] the desk is ready. Ask bianchi too." in _sent_text(answers)
    api.post(f"/conversations/{conv}/messages", json={"text": "Thanks", "allowed": True})
    assert "Tell [PERSON_1] the desk is ready. Ask bianchi too." in _sent_text(answers)
    assert api.put(copies, json={"id": first["id"], "hide": False}).status_code == 204
    assert _preview(api, conv, scope="send", text=text)["unsure"][0]["key"] is None
    assert api.put(copies, json={"id": "Sara", "hide": True}).status_code == 422
