from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aios_backend.components import ComponentState
from aios_backend.config import Profile, Settings, load
from aios_backend.main import create_app
from aios_common import platforms
from aios_common.platforms import GenericPlatform, UnsupportedPlatform, WindowsPlatform
from db.session import Database


def test_health_with_token(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {
        "backend": "ok",
        "database": "ok",
        "engine": "not_started",
        "engine_build": None,
        "engine_model": None,
        "engine_cpu_fallback": False,
        "engine_idle_unloaded": False,
        "evidence_writer": "not_started",
        "version": "0.1.0",
    }


def test_health_reports_component_states(client: TestClient) -> None:
    client.app.state.components.engine = ComponentState.STARTING  # type: ignore[attr-defined]
    assert client.get("/health").json()["engine"] == "starting"


def test_ac_10_request_without_token_is_rejected(anonymous: TestClient) -> None:
    assert anonymous.get("/health").status_code == 401


def test_ac_10_unknown_path_without_token_reveals_nothing(anonymous: TestClient) -> None:
    assert anonymous.get("/does-not-exist").status_code == 401


def test_ac_10_wrong_token_is_rejected(anonymous: TestClient) -> None:
    assert anonymous.get("/health", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_ac_10_non_loopback_caller_is_forbidden(settings: Settings, db: Database) -> None:
    remote = TestClient(create_app(settings, db), client=("10.0.0.5", 50000))
    resp = remote.get("/health", headers={"Authorization": "Bearer test-launch-token"})
    assert resp.status_code == 403


def test_shipped_app_has_no_web_surface(client: TestClient) -> None:
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_desktop_profile_ignores_environment(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("AIOS_ENV", "dev")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(platforms, "current", WindowsPlatform)  # also on a Linux CI runner
    desktop = load(Profile.DESKTOP)
    assert desktop.chats_db == tmp_path / "AIOS" / "data" / "chats.db"
    assert desktop.profile is Profile.DESKTOP
    assert desktop.public_paths == frozenset()
    assert desktop.db_key is None  # key only from the keystore


def test_desktop_profile_refuses_an_os_aios_does_not_ship_for(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(platforms, "current", GenericPlatform)
    with pytest.raises(UnsupportedPlatform):
        load(Profile.DESKTOP)


def test_dev_profile_opens_health_and_docs_without_token() -> None:
    dev = TestClient(create_app(load(Profile.DEV)), client=("127.0.0.1", 50000))
    assert dev.get("/docs").status_code == 200
    assert dev.get("/other").status_code == 401  # everything else still needs the token


def test_only_an_installed_app_with_the_marker_is_a_test_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aios_backend import config

    exe = tmp_path / "resources" / "backend" / "backend"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setattr(config.sys, "executable", str(exe))
    assert config.is_test_build() is False  # from source: never
    monkeypatch.setattr(config.sys, "frozen", True, raising=False)
    assert config.is_test_build() is False  # installed, no marker
    (tmp_path / "resources" / config.TEST_BUILD_MARKER).write_text("test build")
    assert config.is_test_build() is True
