"""G-02 / AC-04 / AC-07: chat answers come from the local engine, with thinking text removed."""

import asyncio
import dataclasses
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.engine_support import client as backend_client
from tests.engine_support import install_test_model
from tests.test_setup import first_run

from aios_backend.apps.chat import titles
from aios_backend.components import Components
from aios_backend.config import Settings
from aios_backend.engine import EngineManager
from aios_backend.engine.client import (
    BENCHMARK_PROMPT,
    WARM_UP_TOKENS,
    ThinkFilter,
    benchmark,
    count_tokens,
    stream_chat,
)
from aios_backend.engine.launcher import Engine
from aios_backend.local import SYSTEM_PROMPT, LocalModels
from aios_backend.main import create_app
from aios_common.canonical import jcs
from db.session import Database

PIECES = ["<thi", "nk>planning the answer</th", "ink>Hello", " there", "!"]


class FakeEngine(BaseHTTPRequestHandler):
    """llama-server's streaming chat API, as far as the backend uses it."""

    requests: list[dict[str, object]] = []
    reading: dict[str, object] | None = {"prompt_n": 130, "prompt_per_second": 95.0}
    fail_warm_up = False

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeEngine.requests.append({"auth": self.headers["Authorization"], **body})
        if self.path == "/tokenize":  # one token per word
            out = json.dumps({"tokens": list(range(len(body["content"].split())))}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
            return
        if FakeEngine.fail_warm_up and body.get("max_tokens") == WARM_UP_TOKENS:
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if body.get("stream") is False:  # the speed test's warm-up and reading pass
            reply: dict[str, object] = {"choices": [{"message": {"content": "Bread"}}]}
            if FakeEngine.reading is not None:
                reply["timings"] = FakeEngine.reading
            out = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        events = [{"choices": [{"delta": {"reasoning_content": "hidden"}}]}]
        events += [{"choices": [{"delta": {"content": p}}]} for p in PIECES]
        events.append({"choices": [{"delta": {}}], "timings": {"predicted_per_second": 14.5}})
        if body.get("stream_options") == {"include_usage": True}:  # the final usage chunk
            events.append({"choices": [], "usage": {"prompt_tokens": 11, "completion_tokens": 3}})
        for e in events:
            self.wfile.write(f"data: {json.dumps(e)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *args: object) -> None:
        pass


class FakeProcess:
    returncode = None

    def poll(self) -> None:
        return None

    def terminate(self) -> None:
        pass

    def wait(self, timeout: float | None = None) -> int:
        return 0


@pytest.fixture
def engine_port() -> Iterator[int]:
    FakeEngine.requests = []
    FakeEngine.reading = {"prompt_n": 130, "prompt_per_second": 95.0}
    FakeEngine.fail_warm_up = False
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeEngine)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()


def fake_engine(port: int, model: Path) -> Engine:
    return Engine(FakeProcess(), port, "engine-key", model)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("chunks", "expected"),
    [
        (["Hello"], "Hello"),
        (["<think>x</think>Hi"], "Hi"),
        (["<thi", "nk>abc</thi", "nk>Hi"], "Hi"),
        (["Hi <", "b>"], "Hi <b>"),  # a "<" that is not a think tag is kept
        (["<think>never closed"], ""),
    ],
)
def test_ac_07_thinking_text_is_never_part_of_the_answer(chunks: list[str], expected: str) -> None:
    f = ThinkFilter()
    assert "".join(f.feed(c) for c in chunks) + f.flush() == expected


def test_ac_04_answers_stream_from_the_engine(engine_port: int, tmp_path: Path) -> None:
    text = "".join(
        stream_chat(
            fake_engine(engine_port, tmp_path / "m.gguf"), [{"role": "user", "content": "Hi"}]
        )
    )
    assert text == "Hello there!"
    sent = FakeEngine.requests[0]
    assert sent["auth"] == "Bearer engine-key"
    assert sent["stream"] is True
    assert sent["chat_template_kwargs"] == {"enable_thinking": False}


def test_benchmark_reads_the_engine_speed(engine_port: int, tmp_path: Path) -> None:
    run = benchmark(fake_engine(engine_port, tmp_path / "m.gguf"))
    assert run.tokens_per_second == 14.5 and run.time_to_first_token_ms >= 0
    assert run.prompt_tokens_per_second == 95.0
    reading = FakeEngine.requests[-1]
    assert reading["cache_prompt"] is False and reading["max_tokens"] == 1  # read in full


def test_the_speed_test_warms_the_model_up_before_it_measures(
    engine_port: int, tmp_path: Path
) -> None:
    """The first answer after loading reads the model file from disk, and right after setup the
    computer is still busy (seen on a 2013 laptop: Slow, then Steady on a retest). A short answer
    nobody sees goes first, with a prompt of its own so the measured one is not cached."""
    benchmark(fake_engine(engine_port, tmp_path / "m.gguf"))
    warm, measured = FakeEngine.requests[0], FakeEngine.requests[1]
    assert warm["stream"] is False and warm["max_tokens"] == WARM_UP_TOKENS
    assert warm["cache_prompt"] is False and warm["messages"] != BENCHMARK_PROMPT
    assert measured["stream"] is True and measured["messages"] == BENCHMARK_PROMPT
    assert len(FakeEngine.requests) == 3  # warm-up, measured answer, reading pass


def test_a_failed_warm_up_does_not_stop_the_speed_test(engine_port: int, tmp_path: Path) -> None:
    FakeEngine.fail_warm_up = True
    run = benchmark(fake_engine(engine_port, tmp_path / "m.gguf"))
    assert run.tokens_per_second == 14.5


@pytest.mark.parametrize("timings", [None, {"prompt_n": 12, "prompt_per_second": 400.0}])
def test_a_speed_test_without_a_reading_figure_still_counts(
    engine_port: int, tmp_path: Path, timings: dict[str, object] | None
) -> None:
    """No timings, or too few tokens read (cached) for a steady figure: writing speed only."""
    FakeEngine.reading = timings
    run = benchmark(fake_engine(engine_port, tmp_path / "m.gguf"))
    assert run.tokens_per_second == 14.5 and run.prompt_tokens_per_second is None


def test_g_02_local_models_answer_with_the_installed_model(
    engine_port: int, tmp_path: Path, settings: object, client: object
) -> None:
    """Through the process manager on its event loop, called from a worker thread like chat."""
    from fastapi.testclient import TestClient

    from aios_backend.apps.models.models import InstalledModel
    from db.base import utcnow

    assert isinstance(client, TestClient)
    db = client.app.state.db  # type: ignore[attr-defined]
    model_file = tmp_path / "tiny.gguf"
    model_file.write_bytes(b"GGUF")
    with db.session() as session:
        session.add(
            InstalledModel(
                id="tiny",
                name="Tiny",
                tier="small",
                file_path=str(model_file),
                artifact_digest="0" * 64,
                size_bytes=4,
                context_length=32768,
                licence="Apache-2.0",
                source="download",
                installed_at=utcnow(),
            )
        )
        session.commit()

    started: list[Path] = []

    def start(root: Path, model: Path, temp: Path, job: object, build: str, step: int) -> Engine:
        started.append(model)
        return fake_engine(engine_port, model)

    components = Components()
    manager = EngineManager(
        tmp_path / "llama",
        tmp_path / "models",
        tmp_path / "tmp",
        components,
        start_fn=start,
        probe_fn=lambda *_: [],
    )
    local = LocalModels(db, manager, components)

    async def run() -> str:
        local.bind(asyncio.get_running_loop())
        info = local.model("local", None)
        assert info is not None and info.model_id == "tiny"
        assert info.context_length == 16384  # what the engine is started with
        assert local.model("company", None) is None
        messages = [{"role": "user", "content": "Hi"}]
        return await asyncio.to_thread(lambda: "".join(local.answer("local", "tiny", messages)))

    assert asyncio.run(run()) == "Hello there!"
    assert started == [model_file]
    # Every local conversation starts with the AIOS system message (small models otherwise
    # answer every later message with their self-introduction).
    sent = FakeEngine.requests[-1]["messages"]
    assert sent[0] == {"role": "system", "content": SYSTEM_PROMPT}
    assert sent[1:] == [{"role": "user", "content": "Hi"}]
    assert local.state().state == "ready"


def test_g03_the_engine_reports_its_token_counts(engine_port: int, tmp_path: Path) -> None:
    stream = stream_chat(
        fake_engine(engine_port, tmp_path / "m.gguf"), [{"role": "user", "content": "Hi"}]
    )
    assert "".join(stream) == "Hello there!"
    assert stream.usage == (11, 3)
    assert FakeEngine.requests[0]["stream_options"] == {"include_usage": True}


def test_g03_prepare_adds_the_aios_prompt_once() -> None:
    local = LocalModels.__new__(LocalModels)  # prepare needs no database or engine
    once = local.prepare("local", [{"role": "user", "content": "Hi"}])
    assert once[0] == {"role": "system", "content": SYSTEM_PROMPT}
    assert local.prepare("local", once) == once
    noted = local.prepare(
        "local", [{"role": "system", "content": "Note"}, {"role": "user", "content": "Hi"}]
    )
    assert noted[0]["content"] == f"{SYSTEM_PROMPT}\n\nNote"


def test_k06_a_removed_model_is_not_replaced_without_asking(tmp_path: Path, client: object) -> None:
    """A conversation whose AI model was removed is not answered by another one: chat says
    ``model_missing`` and the app asks which model carries on (I-04, K-06). Only a conversation
    with no model of its own uses the default."""
    from fastapi.testclient import TestClient

    from aios_backend.apps.models.models import InstalledModel
    from db.base import utcnow

    assert isinstance(client, TestClient)
    db = client.app.state.db  # type: ignore[attr-defined]
    model_file = tmp_path / "kept.gguf"
    model_file.write_bytes(b"GGUF")
    with db.session() as session:
        session.add(
            InstalledModel(
                id="kept",
                name="Kept",
                tier="small",
                file_path=str(model_file),
                artifact_digest="0" * 64,
                size_bytes=4,
                context_length=4096,
                licence="Apache-2.0",
                source="download",
                installed_at=utcnow(),
            )
        )
        session.commit()
    components = Components()
    manager = EngineManager(tmp_path / "llama", tmp_path / "m", tmp_path / "t", components)
    local = LocalModels(db, manager, components)
    assert local.model("local", "removed-model") is None
    kept = local.model("local", None)
    assert kept is not None and kept.model_id == "kept"
    assert local.model("local", "kept") == kept


def test_the_engine_step_size_comes_from_the_catalogue_and_the_hardware(
    tmp_path: Path, client: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sage on an 8 GB card with 6.1 GiB free reads in steps of 4096 (3.5 times faster). Without
    a hardware reading, for a file AIOS did not install, with no room on the card, or with unified
    memory (Metal, not measured yet): 512. The card is a separate one on every OS the test runs on."""
    from aios_backend.apps.models import hardware

    monkeypatch.setattr(hardware, "shares_memory", lambda: False)
    from fastapi.testclient import TestClient

    from aios_backend.apps.models import repository as models_repo
    from aios_backend.apps.models.models import InstalledModel
    from aios_backend.engine.launcher import DEFAULT_STEP
    from db.base import utcnow

    assert isinstance(client, TestClient)
    db = client.app.state.db  # type: ignore[attr-defined]
    sage = tmp_path / "Sage-A1.5.Q4_K_M.gguf"
    with db.session() as session:
        session.add(
            InstalledModel(
                id="sage-a1.5-q4_k_m-mradermacher-gguf",
                name="Sage A1.5",
                tier="large",
                file_path=str(sage),
                artifact_digest="0" * 64,
                size_bytes=4,
                context_length=32768,
                licence="Apache-2.0",
                source="download",
                installed_at=utcnow(),
            )
        )
        session.commit()
    components = Components()
    manager = EngineManager(tmp_path / "llama", tmp_path / "m", tmp_path / "t", components)
    local = LocalModels(db, manager, components)
    assert local.step_size(sage) == DEFAULT_STEP  # no hardware reading yet

    def reading(card_free_bytes: int) -> None:
        with db.session() as session:
            models_repo.save_hardware(
                session,
                {
                    "cpu": "x", "cores": 20, "physical_cores": 14, "ram_gb": 32,
                    "usable_ram_bytes": 30 * 1024**3, "free_disk_gb": 500, "os": "x",
                    "checked_at": utcnow(), "card_free_bytes": card_free_bytes,
                    "card_integrated": False, "gpu_bandwidth_gbs": 400.0,
                    "memory_bandwidth_gbs": 50.0,
                },
            )  # fmt: skip
            session.commit()

    reading(int(6.1 * 1024**3))
    assert local.step_size(sage) == 4096
    assert local.step_size(tmp_path / "other.gguf") == DEFAULT_STEP
    reading(0)
    assert local.step_size(sage) == DEFAULT_STEP
    reading(int(6.1 * 1024**3))
    monkeypatch.setattr(hardware, "shares_memory", lambda: True)
    assert local.step_size(sage) == DEFAULT_STEP


def test_g04_the_engine_counts_tokens(engine_port: int, tmp_path: Path) -> None:
    engine = fake_engine(engine_port, tmp_path / "m.gguf")
    assert count_tokens(engine, "three words here") == 3
    sent = FakeEngine.requests[-1]
    assert sent["auth"] == "Bearer engine-key" and sent["add_special"] is False


def test_g04_local_models_count_only_with_the_model_loaded(
    engine_port: int, tmp_path: Path, client: object
) -> None:
    """Counting never starts the engine: without the model loaded there is no count (None)."""
    from fastapi.testclient import TestClient

    from aios_backend.apps.models.models import InstalledModel
    from db.base import utcnow

    assert isinstance(client, TestClient)
    db = client.app.state.db  # type: ignore[attr-defined]
    model_file = tmp_path / "tiny.gguf"
    model_file.write_bytes(b"GGUF")
    with db.session() as session:
        session.add(
            InstalledModel(
                id="tiny",
                name="Tiny",
                tier="small",
                file_path=str(model_file),
                artifact_digest="0" * 64,
                size_bytes=4,
                context_length=4096,
                licence="Apache-2.0",
                source="download",
                installed_at=utcnow(),
            )
        )
        session.commit()
    started: list[Path] = []

    def start(root: Path, model: Path, temp: Path, job: object, build: str, step: int) -> Engine:
        started.append(model)
        return fake_engine(engine_port, model)

    components = Components()
    manager = EngineManager(
        tmp_path / "llama", tmp_path / "m", tmp_path / "t", components, start_fn=start
    )
    local = LocalModels(db, manager, components)

    async def run() -> tuple[int | None, int | None, int | None]:
        local.bind(asyncio.get_running_loop())
        before = await asyncio.to_thread(local.count_tokens, "local", "tiny", "one two")
        await manager.ensure(model_file)
        after = await asyncio.to_thread(local.count_tokens, "local", "tiny", "one two three")
        other = await asyncio.to_thread(local.count_tokens, "company", "tiny", "one")
        return before, after, other

    assert asyncio.run(run()) == (None, 3, None)
    assert started == [model_file]  # only the explicit ensure started it
    assert manager._leases == 0  # type: ignore[attr-defined]


# ------------------------------------------------------------------ what the engine is sent
@pytest.fixture
def local_chat(
    engine_port: int, settings: Settings, db: Database, tmp_path: Path
) -> Iterator[TestClient]:
    """Chat as backend.exe answers it (local model module, process manager), with the fake
    llama-server above in place of the real one, so its requests can be inspected."""
    model_file = tmp_path / "tiny.gguf"
    model_file.write_bytes(b"GGUF")
    install_test_model(db, model_file, "tiny")
    app = create_app(dataclasses.replace(settings, engine_root=tmp_path / "llama"), db, local=True)
    app.state.engine._start_fn = lambda root, model, temp, job, build, step: fake_engine(
        engine_port, model
    )
    app.state.engine._probe_fn = lambda *_: []
    with backend_client(app) as c:
        first_run(c)
        yield c


def _sent_to_engine() -> list[list[dict[str, str]]]:
    """The messages of every chat answer request the engine received, oldest first. The request
    for a conversation title (made after the first answer, test_chat_titles.py), in either shape,
    is left out."""
    return [
        r["messages"]
        for r in FakeEngine.requests  # type: ignore[misc]
        if r.get("stream") is True
        and not any(
            titles.TITLE_INSTRUCTION in m.get("content", "")
            or m.get("content") == titles.FOLLOW_UP_INSTRUCTION
            for m in r["messages"]
        )
    ]


def _new_conversation(c: TestClient) -> str:
    project = c.post("/projects", json={"name": "P", "classification": "internal"}).json()
    return str(c.post(f"/projects/{project['id']}/conversations", json={}).json()["id"])


def test_ac_07_no_reasoning_text_reaches_the_engine(local_chat: TestClient) -> None:
    """Request inspection: the engine thinks ("<think>...</think>" and reasoning_content) in
    every answer, and none of it is in what the next request sends."""
    conv = _new_conversation(local_chat)
    for text in ("First question", "Second question", "Third question"):
        sent = local_chat.post(f"/conversations/{conv}/messages", json={"text": text})
        assert sent.json()["assistant"]["content"] == "Hello there!"
    requests = _sent_to_engine()
    assert len(requests) == 3
    assert [m["content"] for m in requests[-1] if m["role"] == "assistant"] == ["Hello there!"] * 2
    for messages in requests:
        for m in messages:
            assert "think" not in m["content"] and "planning" not in m["content"]
            assert "hidden" not in m["content"]


def test_g04_the_same_conversation_sends_the_same_bytes(local_chat: TestClient) -> None:
    """Regenerating an answer rebuilds its context from the database: byte for byte what the
    first answer was sent, so the input commitment covers what the model saw (G-03)."""
    conv = _new_conversation(local_chat)
    for text in ("First question", "Second question"):
        local_chat.post(f"/conversations/{conv}/messages", json={"text": text})
    for _ in range(2):
        assert local_chat.post(f"/conversations/{conv}/regenerate").status_code in (200, 201)
    second, again, third = (jcs({"messages": m}) for m in _sent_to_engine()[1:])
    assert second == again == third
