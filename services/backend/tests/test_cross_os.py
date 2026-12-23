"""Packages made on one operating system open on another (ADR 0023).

A backup (the encrypted chats.db and its Recovery Package) and a Project Package hold paths, text
and a database file: separators, line endings and the SQLCipher build could all differ between
Windows, macOS and Linux. Every run makes both here and opens them again on a clean device.

CI also hands them between operating systems (ci.yml, macos.yml):
    AIOS_CROSS_OS_OUT=<folder>   keep this OS's packages there, to be uploaded;
    AIOS_CROSS_OS_IN=<folder>    open every OS's packages found under it, one subfolder each.
The recovery key next to them is a test key protecting throw-away test data.
"""

import json
import os
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.test_backup import choose
from tests.test_projects import make_project
from tests.test_setup import first_run, fresh_device

from aios_backend.config import Settings

PROJECT = "Cross-platform ✓ Zürich"  # not only ASCII, on purpose
QUESTION = "Payment terms for the Zürich supplier?\nNet 30, or 60?"
EXPECTED = "expected.json"


def make(chat: TestClient, out: Path) -> None:
    """A store with one project and one answered question, exported and backed up into ``out``."""
    key = first_run(chat)["recovery_key"]
    project = make_project(chat, name=PROJECT)
    conv = chat.post(f"/projects/{project['id']}/conversations", json={}).json()
    sent = chat.post(f"/conversations/{conv['id']}/messages", json={"text": QUESTION})
    assert sent.status_code in (200, 201), sent.text
    out.mkdir(parents=True, exist_ok=True)
    exported = chat.post(
        f"/projects/{project['id']}/export", json={"path": str(out / "project.aiosproj")}
    ).json()
    assert "error" not in exported, exported
    location = out / "backups"
    location.mkdir()
    choose(chat, location)
    done = chat.post("/backup").json()
    assert "path" in done, done
    shutil.move(done["path"], out / "backup")  # a fixed name: the folder's name holds the time
    shutil.rmtree(location)
    (out / EXPECTED).write_text(json.dumps({"recovery_key": key}), "utf-8")


def check(settings: Settings, workdir: Path, made: Path) -> None:
    """Restore the backup and import the Project Package on a clean device, and read them back."""
    key = json.loads((made / EXPECTED).read_text("utf-8"))["recovery_key"]
    device = fresh_device(settings, workdir)
    restored = device.post(
        "/restore", json={"backup_path": str(made / "backup"), "recovery_key": key}
    )
    assert restored.status_code == 200, restored.text
    projects = {p["name"]: p for p in device.get("/projects").json()}
    assert PROJECT in projects, sorted(projects)
    convs = device.get(f"/projects/{projects[PROJECT]['id']}/conversations").json()
    assert len(convs) == 1, convs
    texts = [m["content"] for m in device.get(f"/conversations/{convs[0]['id']}/messages").json()]
    assert texts[0] == QUESTION and len(texts) == 2, texts

    imported = device.post("/projects/import", json={"path": str(made / "project.aiosproj")})
    out = imported.json()
    assert "error" not in out, out
    assert (out["conversations"], out["messages"]) == (1, 2)


def test_packages_made_here_open_again(
    chat: TestClient, settings: Settings, tmp_path: Path
) -> None:
    out = Path(os.environ.get("AIOS_CROSS_OS_OUT") or tmp_path / "made")
    make(chat, out)
    check(settings, tmp_path / "device", out)


@pytest.mark.skipif(
    not os.environ.get("AIOS_CROSS_OS_IN"), reason="CI hands the packages between systems"
)
def test_packages_made_on_other_operating_systems_open_here(
    settings: Settings, tmp_path: Path
) -> None:
    root = Path(os.environ["AIOS_CROSS_OS_IN"])
    made = sorted(p for p in root.iterdir() if (p / EXPECTED).is_file())
    assert made, f"no packages under {root}"
    for folder in made:
        check(settings, tmp_path / folder.name, folder)
