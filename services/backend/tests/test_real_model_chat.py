"""M-03: the chat flow with a real model. The backend as backend.exe runs it (local answers,
the process manager, the real llama-server) answers a question, and the stored answer, its
evidence and the engine's own token counts are checked.

Skipped unless AIOS_LLAMA_SERVER (a built llama-server inside a ``cpu`` folder) and
AIOS_TEST_MODEL (a small GGUF) are set, as in the CI engine jobs.
"""

import dataclasses
import json
import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any

import psutil
import pytest
import uvicorn
from fastapi.testclient import TestClient
from tests.conftest import LAUNCH_TOKEN, LOOPBACK
from tests.engine_support import install_test_model
from tests.test_setup import first_run

from aios_backend.__main__ import bind_loopback
from aios_backend.apps.models.models import InstalledModel
from aios_backend.config import Settings
from aios_backend.engine import client as engine_client
from aios_backend.gateway.app import create_gateway_app
from aios_backend.main import create_app
from aios_backend.providers import ProviderRouter
from db.base import utcnow
from db.session import Database

SERVER = os.environ.get("AIOS_LLAMA_SERVER")
MODEL = os.environ.get("AIOS_TEST_MODEL")
pytestmark = pytest.mark.skipif(
    not (SERVER and MODEL), reason="set AIOS_LLAMA_SERVER and AIOS_TEST_MODEL"
)


@pytest.fixture
def real(settings: Settings, db: Database, tmp_path: Path) -> Iterator[TestClient]:
    s = dataclasses.replace(
        settings, engine_root=Path(str(SERVER)).parent.parent, models_dir=tmp_path / "models"
    )
    with db.session() as session:
        session.add(
            InstalledModel(
                id="test-model",
                name="Test model",
                tier="small",
                file_path=str(MODEL),
                artifact_digest="0" * 64,
                size_bytes=Path(str(MODEL)).stat().st_size,
                context_length=2048,
                licence="Apache-2.0",
                source="offline",
                installed_at=utcnow(),
            )
        )
        session.commit()
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(s, db, local=True), client=LOOPBACK, headers=headers) as c:
        yield c


def _conversation(c: TestClient) -> str:
    first_run(c)
    project = c.post("/projects", json={"name": "Real", "classification": "internal"}).json()
    return str(c.post(f"/projects/{project['id']}/conversations", json={}).json()["id"])


def test_m03_a_real_model_answers_and_the_answer_is_recorded(real: TestClient) -> None:
    conv = _conversation(real)
    resp = real.post(f"/conversations/{conv}/messages", json={"text": "Say hello in one word."})
    assert resp.status_code in (200, 201), resp.text
    answer = resp.json()["assistant"]
    assert answer["status"] == "complete" and answer["content"].strip()
    assert answer["model_id"] == "test-model"
    assert answer["prompt_tokens"] > 0 and answer["completion_tokens"] > 0
    event = [e for e in real.get("/evidence").json() if e["event_type"] == "inference_completed"][
        -1
    ]
    assert event["payload"]["tokens_in"] == answer["prompt_tokens"]
    assert event["payload"]["provider"] == "local"


def test_m03_a_real_model_streams_its_answer(real: TestClient) -> None:
    conv = _conversation(real)
    with real.stream(
        "POST", f"/conversations/{conv}/messages/stream", json={"text": "Count to three."}
    ) as resp:
        assert resp.status_code == 200
        events = [line[6:].strip() for line in resp.iter_lines() if line.startswith("event:")]
    assert events[0] == "started" and events[-1] == "done"
    assert "delta" in events
    stored = real.get(f"/conversations/{conv}/messages").json()
    assert stored[-1]["role"] == "assistant" and stored[-1]["content"].strip()
    assert json.dumps(stored)  # nothing unserialisable was stored


@contextmanager
def through_the_gateway(c: TestClient) -> Iterator[None]:
    """Chat answers the way backend.exe wires them: provider router -> gateway (its own loopback
    server) -> the local model module -> llama-server."""
    local = c.app.state.answers  # type: ignore[attr-defined]
    sock = bind_loopback(0)
    server = uvicorn.Server(
        uvicorn.Config(create_gateway_app(local), log_config=None, access_log=False, lifespan="off")
    )
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    while not server.started:
        assert thread.is_alive()
        time.sleep(0.01)
    c.app.state.answers = ProviderRouter(local, f"http://127.0.0.1:{sock.getsockname()[1]}")  # type: ignore[attr-defined]
    try:
        yield
    finally:
        c.app.state.answers = local  # type: ignore[attr-defined]
        server.should_exit = True
        thread.join(10)


@pytest.mark.parametrize("path", ["direct", "gateway"])
def test_g02_stop_halts_the_real_engine_and_it_keeps_answering(
    real: TestClient, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stop mid-answer: the engine stops working on it at once (its CPU time stops growing; an
    answer still being written would keep at least one core busy), the words so far are kept,
    and the same engine process answers the next question."""
    with through_the_gateway(real) if path == "gateway" else nullcontext():
        _stop_and_ask_again(real, monkeypatch)


def _stop_and_ask_again(real: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    conv = _conversation(real)
    sent: dict[str, Any] = {}
    # A small model writes a whole answer in a blink. The engine ignores its end-of-answer token
    # for this request, so the answer is still being written when Stop arrives.
    body = engine_client._body
    with monkeypatch.context() as m:
        m.setattr(engine_client, "_body", lambda *a: {**body(*a), "ignore_eos": True})
        _stop(real, conv, sent)
    _check_stopped_and_ask_again(real, conv)


def _stop(real: TestClient, conv: str, sent: dict[str, Any]) -> None:
    long = "Count from 1 to 1000, one number per line."
    worker = threading.Thread(
        target=lambda: sent.update(
            r=real.post(f"/conversations/{conv}/messages", json={"text": long})
        )
    )
    worker.start()
    deadline = time.monotonic() + 120  # the first start loads the model
    while not (real.get(f"/conversations/{conv}/generation").json()["text"] or "").strip():
        assert time.monotonic() < deadline, "no words arrived"
        time.sleep(0.02)

    stopped = real.post(f"/conversations/{conv}/stop")
    worker.join(10)
    assert not worker.is_alive()
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["status"] == "stopped" and stopped.json()["content"].strip()


def _check_stopped_and_ask_again(real: TestClient, conv: str) -> None:
    engine = real.app.state.engine._engine  # type: ignore[attr-defined]
    proc = psutil.Process(engine.process.pid)
    # Measure the engine's CPU time in 1 s windows until one is quiet. A slow, busy runner can take
    # more than a moment to drop the request, but an answer still being written keeps at least one
    # core busy in every window, so a Stop that does not stop still fails here.
    deadline = time.monotonic() + 10
    while True:
        before = sum(proc.cpu_times()[:2])
        time.sleep(1.0)
        busy = sum(proc.cpu_times()[:2]) - before
        if busy < 0.3 or time.monotonic() > deadline:
            break
    assert busy < 0.3, f"the engine kept working for {busy:.2f} s of CPU a second after Stop"

    again = real.post(f"/conversations/{conv}/messages", json={"text": "Say hello in one word."})
    assert again.status_code in (200, 201), again.text
    assert again.json()["assistant"]["status"] == "complete"
    assert real.app.state.engine._engine.process.pid == engine.process.pid  # type: ignore[attr-defined]
    assert real.get("/health").json()["engine"] == "ok"


@pytest.mark.parametrize("path", ["direct", "gateway"])
def test_removing_network_security_mid_explanation_frees_the_model_for_chat(
    settings: Settings, db: Database, tmp_path: Path, path: str
) -> None:
    """Removed before the explanation's first word (the model still loading or reading): chat
    can answer within about a second, not once that first word arrives."""
    from tests.test_network_security import CLIENTS, FakeReader, reading, settled

    s = dataclasses.replace(
        settings, engine_root=Path(str(SERVER)).parent.parent, models_dir=tmp_path / "models"
    )
    install_test_model(db, Path(str(MODEL)), "test-model")
    reader = FakeReader()
    reader.reading = reading(shares=(CLIENTS,))
    app = create_app(s, db, local=True, network_reader=lambda: reader)
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(app, client=LOOPBACK, headers=headers) as c:
        conv = _conversation(c)
        with through_the_gateway(c) if path == "gateway" else nullcontext():
            c.post("/skills/network-security")
            fid = settled(c, lambda st: bool(st["findings"]))["findings"][0]["id"]
            c.post(f"/network-security/findings/{fid}/explain")
            c.delete("/skills/network-security")
            started = time.monotonic()
            while app.state.generations.busy():
                assert time.monotonic() - started < 2, "the explanation kept the model"
                time.sleep(0.02)
            answer = c.post(f"/conversations/{conv}/messages", json={"text": "Say hello."})
            assert answer.status_code in (200, 201), answer.text
            assert answer.json()["assistant"]["status"] == "complete"
