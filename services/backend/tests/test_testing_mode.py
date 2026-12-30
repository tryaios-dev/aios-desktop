"""Testing mode, from source only: with {"offline_cloud": true} in services/backend/.dev/local.json
a linked cloud model answers on this computer (``aios_backend.testing_mode``), so masking can be
tried with no account, no cost and nothing sent."""

import re
from collections.abc import Iterable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.conftest import LAUNCH_TOKEN, LOOPBACK

from aios_backend import config, linked, linked_config, testing_mode
from aios_backend.apps.chat.answers import ModelInfo
from aios_backend.config import Settings
from aios_backend.main import create_app
from aios_backend.privacy import rules
from db.session import Database


@pytest.mark.parametrize(
    ("local", "frozen", "on"),
    [
        ('{"offline_cloud": true}', False, True),
        ('{"offline_cloud": true}', True, False),  # the installed backend never reads the file
        ('{"shipped": true}', False, False),
        ("", False, False),
    ],
)
def test_testing_mode_is_on_only_from_source_when_the_file_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local: str, frozen: bool, on: bool
) -> None:
    (tmp_path / "local.json").write_text(local, "utf-8")
    monkeypatch.setattr(config, "LOCAL", tmp_path / "local.json")
    monkeypatch.setattr(config.sys, "frozen", frozen, raising=False)
    assert config.offline_cloud() is on


class Local:
    """This computer's model, which these tests do not use."""

    def model(self, provider: str, model_id: str | None) -> ModelInfo | None:
        return None


class Router:
    """As the provider router does: each provider to its own source."""

    def __init__(self) -> None:
        self.sources = {"local": Local(), "resource": testing_mode.EchoLinked()}

    def model(self, provider: str, model_id: str | None) -> ModelInfo | None:
        return self.sources[provider].model(provider, model_id)

    def answer(self, provider: str, model_id: str, messages: list[dict[str, str]]) -> Iterator[str]:
        source = self.sources[provider]
        assert isinstance(source, testing_mode.EchoLinked)
        yield from source.answer(provider, model_id, source.prepare(provider, messages))


def _rossi(text: str) -> Iterable[tuple[int, int, str]]:
    return [(m.start(), m.end(), "PERSON") for m in re.finditer("Marco Rossi", text)]


@pytest.fixture
def api(settings: Settings, db: Database, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    for module, names in (
        (linked_config, ("get_secret", "set_secret", "delete_secret")),
        (linked, ("check", "chat_models")),
    ):
        for name in names:  # what stand_ins replaces is put back after the test
            monkeypatch.setattr(module, name, getattr(module, name))
    monkeypatch.setattr(rules, "ENTITIES", _rossi)
    testing_mode.stand_ins()
    app = create_app(settings, db, Router())
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(app, client=LOOPBACK, headers=headers) as c:
        yield c


def test_a_linked_model_takes_any_key_and_answers_here_with_what_it_received(
    api: TestClient,
) -> None:
    assert testing_mode.EchoLinked().model("resource", None) is None  # nothing linked yet
    linked_now = api.post("/resources/claude/link", json={"api_key": "sk-made-up-0000000000"})
    assert linked_now.status_code == 200, linked_now.text
    assert linked_config.stored_key("claude") == "sk-made-up-0000000000"  # in memory only
    project = api.post("/projects", json={"name": "P", "classification": "internal"}).json()
    conv = api.post(f"/projects/{project['id']}/conversations", json={}).json()["id"]
    body = {"to": "resource", "resource_id": "claude", "confirmed": True}
    assert api.post(f"/conversations/{conv}/provider", json=body).status_code == 200

    text = "Marco Rossi signed the lease."
    sent = api.post(f"/conversations/{conv}/messages", json={"text": text, "allowed": True})
    assert sent.status_code == 200, sent.text
    answer = sent.json()["assistant"]["content"]
    assert answer.startswith(testing_mode.NOTE)
    assert answer.endswith(text)  # AIOS puts the name back, as in a real answer
    asked = sent.json()["user"]["id"]
    record = api.get(f"/conversations/{conv}/messages/{asked}/masking").json()
    received = "".join(s["text"] for s in record["text"])
    assert received == "[PERSON_1] signed the lease."
