"""Option 1: a person links a cloud AI model with their own account and pays the provider.

Covers what the backend adds for it: the providers' dated list prices (no prices in code), the
monthly limit changed after linking, the estimated cost of each answer, the move line naming the
model, no company key, and why a provider did not answer (key refused, no credit, busy).
"""

import json
from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.conftest import FakeAnswers

from aios_backend import company, linked_config, prices
from aios_backend.providers import ProviderRefused

KEY = "sk-ant-" + "a" * 32
RID = "claude"


@pytest.fixture
def keystore(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    store: dict[str, str] = {}
    monkeypatch.setattr(linked_config, "get_secret", store.get)
    monkeypatch.setattr(linked_config, "set_secret", store.__setitem__)
    monkeypatch.setattr(linked_config, "delete_secret", store.pop)
    return store


@pytest.fixture
def api(chat: TestClient, keystore: dict[str, str]) -> Iterator[TestClient]:
    chat.app.state.resource_check = lambda rid, key: None  # type: ignore[attr-defined]
    chat.app.state.resource_models = None  # type: ignore[attr-defined]
    yield chat


def _linked_conversation(api: TestClient, model_id: str = "claude-sonnet-5-5") -> str:
    assert api.post(f"/resources/{RID}/link", json={"api_key": KEY}).status_code == 200
    project = api.post("/projects", json={"name": "P", "classification": "internal"}).json()
    conv = str(api.post(f"/projects/{project['id']}/conversations", json={}).json()["id"])
    moved = api.post(
        f"/conversations/{conv}/provider",
        json={"to": "resource", "resource_id": RID, "model_id": model_id, "confirmed": True},
    )
    assert moved.status_code == 200, moved.text
    return conv


# ------------------------------------------------------------------ the price list
def test_the_price_list_ships_with_the_app_and_is_dated() -> None:
    found = prices.parse(json.loads(prices.BUNDLED.read_text("utf-8")))
    assert found.checked == date(2026, 12, 2)
    assert set(found.providers) == {
        "claude",
        "chatgpt",
        "gemini-3-pro",
        "mistral",
        "deepseek-v4",
        "kimi-k2",
        "perplexity",
    }
    assert found.price("claude", "claude-sonnet-5-5") == (2.0, 10.0)
    assert found.price("mistral", "mistral-large-2512") == (0.7, 2.1)  # a dated id of Large
    assert found.price("perplexity", "perplexity/sonar") == (None, None)  # no list price
    assert not found.stale(date(2026, 12, 30))
    assert found.stale(date(2027, 1, 2))  # more than 30 days old


def test_the_price_list_endpoint_and_check_again(chat: TestClient) -> None:
    got = chat.get("/resources/prices").json()
    assert got["checked"] == "2026-12-02"
    claude = next(p for p in got["providers"] if p["id"] == "claude")
    assert claude["provider"] == "Anthropic" and claude["headline"] == "claude-sonnet-5-5"
    assert [m["name"] for m in claude["models"]][:2] == ["Claude Fable 5.2", "Claude Opus 5.5"]
    assert claude["keys_site"] == "platform.claude.com"
    again = chat.post("/resources/prices/check")
    assert again.status_code == 200 and again.json()["checked"] == "2026-12-02"


def test_a_bad_price_list_is_refused() -> None:
    data = json.loads(prices.BUNDLED.read_text("utf-8"))
    data["currency"] = "EUR"
    with pytest.raises(ValueError):
        prices.parse(data)


# ------------------------------------------------------------- limit, usage and cost
def test_the_limit_can_be_changed_after_linking(api: TestClient) -> None:
    assert api.patch(f"/resources/{RID}", json={"monthly_limit": 10}).status_code == 404
    api.post(f"/resources/{RID}/link", json={"api_key": KEY, "monthly_limit": 25})
    changed = api.patch(f"/resources/{RID}", json={"monthly_limit": 10})
    assert changed.status_code == 200 and changed.json()["monthly_limit"] == 10
    cleared = api.patch(f"/resources/{RID}", json={"monthly_limit": None})
    assert cleared.json()["monthly_limit"] is None


def test_linked_models_carry_their_list_price(api: TestClient) -> None:
    linked = api.post(f"/resources/{RID}/link", json={"api_key": KEY}).json()
    by_id = {m["id"]: m for m in linked["models"]}
    assert (by_id["claude-sonnet-5-5"]["price_in"], by_id["claude-sonnet-5-5"]["price_out"]) == (
        2.0,
        10.0,
    )
    assert by_id["claude-fable-5-2"]["price_in"] == 8.0


def test_an_answer_carries_its_estimated_cost_and_the_move_names_the_model(
    api: TestClient,
) -> None:
    conv = _linked_conversation(api)
    sent = api.post(f"/conversations/{conv}/messages", json={"text": "Hello", "allowed": True})
    assert sent.status_code == 200, sent.text
    answer = sent.json()["assistant"]
    expected = (answer["prompt_tokens"] * 2 + answer["completion_tokens"] * 10) / 1_000_000
    assert answer["cost"] == pytest.approx(expected)
    assert sent.json()["user"]["cost"] is None
    moves = api.get(f"/conversations/{conv}").json()["moves"]
    assert moves[-1]["model_id"] == "claude-sonnet-5-5"
    assert moves[-1]["model_name"] == "Claude Sonnet 5.5"


def test_no_company_key_is_used(api: TestClient, keystore: dict[str, str]) -> None:
    keystore["resource-claude-provisioned-key"] = KEY
    resp = api.post(f"/resources/{RID}/link", json={"monthly_limit": None})
    assert resp.status_code == 400 and resp.json()["error"] == "resource_key_missing"


# ------------------------------------------------------------- why a provider did not answer
class _Reply:
    def __init__(self, status: int, text: str = "") -> None:
        self.status_code = status
        self.text = text

    def read(self) -> bytes:
        return self.text.encode()


@pytest.mark.parametrize(
    ("status", "body", "reason"),
    [
        (401, "", "key_rejected"),
        (403, "", "key_rejected"),
        (402, "", "no_credit"),
        (429, '{"error": {"type": "insufficient_quota"}}', "no_credit"),
        (400, '{"error": {"message": "Your credit balance is too low"}}', "no_credit"),
        (429, '{"error": {"type": "rate_limit_error"}}', "busy"),
        (529, '{"error": {"type": "overloaded_error"}}', "busy"),
        (503, "", "busy"),
        (500, "", "unreachable"),
    ],
)
def test_provider_replies_are_told_apart(status: int, body: str, reason: str) -> None:
    assert company.refusal(_Reply(status, body)) == reason


def test_the_router_passes_on_only_known_reasons() -> None:
    assert ProviderRefused.from_event({"error": {"code": "resource_no_credit"}}).code == (
        "resource_no_credit"
    )
    assert ProviderRefused.from_event({"error": {"code": "something else"}}).code == "engine_failed"


class RefusingAnswers(FakeAnswers):
    """A linked provider that refuses before writing anything."""

    def __init__(self) -> None:
        super().__init__()
        self.refusal: str | None = None

    def answer(self, provider: str, model_id: str, messages: list[dict[str, str]]) -> Iterator[str]:
        if provider == "resource" and self.refusal is not None:
            self.calls.append({"provider": provider, "model_id": model_id, "messages": messages})
            raise ProviderRefused(self.refusal)
        yield from super().answer(provider, model_id, messages)


@pytest.mark.parametrize(
    "code", ["resource_key_rejected", "resource_no_credit", "resource_busy", "resource_unreachable"]
)
def test_a_refusal_is_named_and_nothing_is_kept(
    settings: Any, db: Any, keystore: dict[str, str], code: str
) -> None:
    from tests.conftest import LAUNCH_TOKEN, LOOPBACK

    from aios_backend.main import create_app

    refusing = RefusingAnswers()
    app = create_app(settings, db, refusing)
    app.state.resource_check = lambda rid, key: None
    app.state.resource_models = None
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(app, client=LOOPBACK, headers=headers) as client:
        conv = _linked_conversation(client)
        client.post(f"/conversations/{conv}/messages", json={"text": "First", "allowed": True})
        refusing.refusal = code
        before = client.get(f"/conversations/{conv}/messages").json()
        sent = client.post(
            f"/conversations/{conv}/messages", json={"text": "Second", "allowed": True}
        )
        assert sent.status_code == 502 and sent.json() == {"error": code}
        assert client.get(f"/conversations/{conv}/messages").json() == before
        again = client.post(f"/conversations/{conv}/regenerate", json={"allowed": True})
        assert again.status_code == 502 and again.json() == {"error": code}
        after = client.get(f"/conversations/{conv}/messages").json()
        assert after[-1]["content"] == before[-1]["content"]  # the earlier answer is back


# ------------------------------------------------------------- the price feed
def _feed(checked: str, sonnet_in: float = 3.0) -> bytes:
    data = json.loads(prices.BUNDLED.read_text("utf-8"))
    data["checked"] = checked
    for m in data["providers"]["claude"]["models"]:
        if m["id"] == "claude-sonnet-5-5":
            m["in"] = sonnet_in
    return json.dumps(data).encode()


def _serve(monkeypatch: pytest.MonkeyPatch, body: bytes | None) -> list[str]:
    import httpx

    asked: list[str] = []

    def answer(req: httpx.Request) -> httpx.Response:
        asked.append(str(req.url))
        return httpx.Response(200, content=body) if body is not None else httpx.Response(503)

    monkeypatch.setattr(prices, "transport", httpx.MockTransport(answer))
    return asked


def test_check_again_downloads_a_newer_list_and_keeps_it(
    chat: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    asked = _serve(monkeypatch, _feed("2027-01-05"))
    got = chat.post("/resources/prices/check").json()
    assert asked == [prices.FEED_URL]
    assert got["checked"] == "2027-01-05"
    claude = next(p for p in got["providers"] if p["id"] == "claude")
    assert next(m for m in claude["models"] if m["id"] == "claude-sonnet-5-5")["price_in"] == 3.0
    # Kept in the data folder: read again after a restart, even offline.
    assert prices._downloaded is not None and prices._downloaded.exists()
    _serve(monkeypatch, None)
    prices.use_folder(prices._downloaded.parent)
    assert prices.current().checked == date(2027, 1, 5)


def test_an_older_or_broken_list_or_no_internet_changes_nothing(
    chat: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    for body in (_feed("2026-11-01"), b"not json", b'{"version": 1, "currency": "EUR"}', None):
        _serve(monkeypatch, body)
        got = chat.post("/resources/prices/check")
        assert got.status_code == 200 and got.json()["checked"] == "2026-12-02"


def _checks_done() -> None:
    import threading

    for t in threading.enumerate():
        if t.name == "price-check":
            t.join(5)


def test_a_stale_list_is_checked_by_itself_once_a_day_only_with_update_checks_on(
    chat: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = _serve(monkeypatch, None)
    # Fresh whatever today's date is: the shipped list itself goes stale after 30 days.
    monkeypatch.setattr(prices, "STALE_AFTER", prices.timedelta.max)
    chat.get("/resources/prices")
    _checks_done()
    assert asked == []  # fresh: nothing is fetched
    monkeypatch.setattr(prices, "STALE_AFTER", prices.timedelta(days=-1))
    assert chat.get("/resources/prices").json()["stale"] is True
    chat.get("/resources/prices")
    _checks_done()
    assert len(asked) == 1  # once a day
    monkeypatch.setattr(prices, "_last_try", None)
    assert chat.patch("/settings", json={"update_check": False}).status_code == 200
    chat.get("/resources/prices")
    _checks_done()
    assert len(asked) == 1  # the person switched checks for updates off


def test_reading_the_prices_never_waits_for_the_network(
    chat: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading
    import time

    import httpx

    release = threading.Event()

    def hang(req: httpx.Request) -> httpx.Response:
        release.wait(10)  # a network that does not answer
        return httpx.Response(503)

    monkeypatch.setattr(prices, "transport", httpx.MockTransport(hang))
    monkeypatch.setattr(prices, "STALE_AFTER", prices.timedelta(days=-1))
    started = time.monotonic()
    got = chat.get("/resources/prices")
    took = time.monotonic() - started
    release.set()
    _checks_done()
    assert got.status_code == 200 and got.json()["checked"] == "2026-12-02"
    assert took < 2


# ------------------------------------------------------------- Perplexity
def test_perplexity_answers_and_its_evidence_keeps_to_the_contract(
    api: TestClient, answers: FakeAnswers, db: Any
) -> None:
    import re as _re

    from db import models

    assert api.post("/resources/perplexity/link", json={"api_key": KEY}).status_code == 200
    project = api.post("/projects", json={"name": "P", "classification": "internal"}).json()
    conv = str(api.post(f"/projects/{project['id']}/conversations", json={}).json()["id"])
    moved = api.post(
        f"/conversations/{conv}/provider",
        json={
            "to": "resource",
            "resource_id": "perplexity",
            "model_id": "perplexity/sonar",
            "confirmed": True,
        },
    )
    assert moved.status_code == 200, moved.text
    sent = api.post(f"/conversations/{conv}/messages", json={"text": "Hello", "allowed": True})
    assert sent.status_code == 200, sent.text
    assert answers.calls[-1]["model_id"] == "perplexity/sonar"  # the provider gets its own name
    assert sent.json()["assistant"]["cost"] is None  # no list price
    with db.session() as session:
        bodies = [
            json.loads(r.body) if isinstance(r.body, str) else r.body
            for r in session.query(models.EvidenceOutbox).all()
        ]
    done = [b for b in bodies if b.get("message_id") == sent.json()["assistant"]["id"]]
    assert done and done[0]["model_id"] == "perplexity-sonar"
    assert _re.fullmatch(r"[a-z0-9][a-z0-9._-]{1,63}", str(done[0]["model_id"]))


@pytest.mark.parametrize(
    ("given", "recorded"),
    [
        ("claude-sonnet-5-5", "claude-sonnet-5-5"),
        ("perplexity/sonar", "perplexity-sonar"),
        ("models/gemini-3.1-pro-preview", "models-gemini-3.1-pro-preview"),
        ("Qwen3:8B", "Qwen3:8B"),  # recorded as before: it always could be
        ("/", "unknown"),
    ],
)
def test_model_ids_in_evidence_follow_the_contract(given: str, recorded: str) -> None:
    from aios_backend.apps.chat.service import evidence_model_id

    assert evidence_model_id(given) == recorded
