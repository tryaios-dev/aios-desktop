"""The names model of prompt masking (Document masking specs v1.0, D7, B5): privaite once it is
downloaded, spaCy until then, and spaCy counted beside it for a while.

The model itself is not in the repository: its own test runs where it is installed
(``AIOS_NAMES_MODEL_DIR``, a models folder holding ``names-model``).
"""

import hashlib
import logging
import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aios_backend import privacy
from aios_backend.library import meaning
from aios_backend.privacy import entities, privaite

Finds = list[tuple[int, int, str]]


def _reader(*names: tuple[str, str]) -> Callable[[str], Finds]:
    return lambda text: [
        (text.index(value), text.index(value) + len(value), kind)
        for value, kind in names
        if value in text
    ]


@pytest.fixture(autouse=True)
def back_to_spacy() -> Iterator[None]:
    entities.use_folder(None)
    yield
    entities.use_folder(None)


def _use(monkeypatch: pytest.MonkeyPatch, reader: Callable[[str], Finds]) -> None:
    monkeypatch.setattr(entities, "_folder", Path("names-model"))
    monkeypatch.setattr(entities, "_privaite", reader)
    entities._cache.clear()


def _content(text: str) -> str:
    masked = privacy.mask([{"role": "user", "content": text}], instruct=False)
    return masked.messages[-1]["content"]


def test_a_name_typed_without_capitals_is_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch, _reader(("maria", "PERSON"), ("eod", "PERSON"), ("rome", "PLACE")))
    assert _content("call maria by eod from rome") == "call [PERSON_1] by eod from rome"


def test_ac_dm_t3_the_models_addresses_and_birth_dates_are_hidden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = "Lives at Vesterbrogade 44. Birth: 02/09/1968. Again 02/09/1968."
    _use(monkeypatch, _reader(("Vesterbrogade 44", "ADDRESS"), ("02/09/1968", "DATE_OF_BIRTH")))
    assert _content(text) == (
        "Lives at [ADDRESS_1]. Birth: [DATE_OF_BIRTH_1]. Again [DATE_OF_BIRTH_1]."
    )


def test_spacy_is_counted_beside_privaite_and_hides_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    text = "Sara Bianchi met Paolo Greco and Project Manager."
    _use(monkeypatch, _reader(("Sara Bianchi", "PERSON"), ("Paolo Greco", "PERSON")))
    monkeypatch.setattr(entities, "COMPARE", True)
    monkeypatch.setattr(entities, "_model", object())
    spacy = _reader(("Sara Bianchi", "PERSON"), ("Project Manager", "PERSON"))
    monkeypatch.setattr(entities, "_spacy", lambda t: iter(spacy(t)))
    with caplog.at_level(logging.INFO):
        assert _content(text) == "[PERSON_1] met [PERSON_2] and Project Manager."
    (line,) = [r for r in caplog.records if "names_compared" in r.getMessage()]
    said = str(line.__dict__)
    assert not any(word in said for word in ("Sara", "Greco", "Manager"))  # SR-07: counts only


def test_spacy_failing_beside_privaite_stops_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_text: str) -> Iterator[tuple[int, int, str]]:
        raise RuntimeError

    _use(monkeypatch, _reader(("Sara Bianchi", "PERSON")))
    monkeypatch.setattr(entities, "COMPARE", True)
    monkeypatch.setattr(entities, "_model", object())
    monkeypatch.setattr(entities, "_spacy", broken)
    assert _content("Ask Sara Bianchi.") == "Ask [PERSON_1]."


def test_ac_dm_t13_privaite_failing_sends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_text: str) -> Finds:
        raise RuntimeError

    _use(monkeypatch, broken)
    with pytest.raises(RuntimeError):
        _content("Ask Sara Bianchi.")


def _payloads(monkeypatch: pytest.MonkeyPatch) -> dict[str, bytes]:
    payloads = {"model.onnx": b"m" * 64, "tokenizer.json": b"t" * 32}
    pinned = tuple(
        meaning.PinnedFile(
            n, f"https://huggingface.co/x/{n}", len(b), hashlib.sha256(b).hexdigest()
        )
        for n, b in payloads.items()
    )
    monkeypatch.setattr(privaite, "FILES", pinned)
    return payloads


def test_ac_dm_t16_the_downloaded_model_is_used_and_changes_the_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payloads = _payloads(monkeypatch)
    monkeypatch.setattr(privaite, "Privaite", lambda folder: _reader(("maria", "PERSON")))
    before = entities.version()
    files = meaning.ModelFiles(
        tmp_path,
        lambda url, offset: iter([payloads[url.rsplit("/", 1)[1]][offset:]]),
        model=privaite.MODEL,
        folder=privaite.FOLDER,
        files=privaite.FILES,
        ready=lambda: entities.use_folder(tmp_path),
    )
    files.start()
    assert files._thread is not None
    files._thread.join(30)
    assert files.status()["state"] == "installed" and files.status()["total_bytes"] == 96
    assert entities.version() == privaite.MODEL != before
    assert _content("call maria") == "call [PERSON_1]"


def test_a_damaged_file_leaves_spacy_in_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / privaite.FOLDER
    folder.mkdir()
    for name, data in _payloads(monkeypatch).items():
        (folder / name).write_bytes(data)  # the right size, but no model
    entities.use_folder(tmp_path)
    assert "[PERSON_1]" in _content("Please write to Paolo Greco today.")
    assert entities.version().startswith("spacy")


def test_the_pinned_files_name_one_revision() -> None:
    for f in privaite.FILES:
        assert privaite.REVISION in f.url and len(f.sha256) == 64 and f.size > 0


def test_the_names_model_endpoint_says_what_is_installed(client: TestClient) -> None:
    status = client.get("/settings/names-model").json()
    assert status["state"] == "not_installed" and status["total_bytes"] == 135_185_195
    # tests and development run without the downloader: nothing is fetched
    assert client.post("/settings/names-model/download").status_code == 409


_REAL = Path(os.environ.get("AIOS_NAMES_MODEL_DIR") or Path(".dev") / "models")


@pytest.mark.skipif(
    not meaning.complete(_REAL / privaite.FOLDER, privaite.FILES),
    reason="the pinned names model is not installed",
)
def test_ac_dm_t4_the_real_model_finds_names_spacy_misses() -> None:
    entities.use_folder(_REAL)
    out = _content(
        "call ornella vitali tomorrow. Gentile Aminata Fall, il contratto è pronto. "
        "The Project Manager and the Company agree. " + "Nothing here is private. " * 80 + "Ask "
        "Leila Haddad."
    )
    assert not any(n in out for n in ("ornella", "Aminata", "Leila", "Haddad"))
    assert "Project Manager and the Company agree" in out
