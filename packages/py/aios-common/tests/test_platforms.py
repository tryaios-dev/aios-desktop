"""The platform layer: Windows ships, Linux waits for its security review (B14), other OSes run
dev tools only, and no OS checks leak out."""

import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil
import pytest

from aios_common import keystore, paths, platforms
from aios_common.platforms import (
    FlatpakPlatform,
    GenericPlatform,
    LinuxPlatform,
    UnsupportedPlatform,
    WindowsPlatform,
    linux,
)
from aios_common.platforms.windows import GIB, ram_gb

ON_LINUX = pytest.mark.skipif(sys.platform != "linux", reason="runs Linux programs")

ROOT = Path(__file__).resolve().parents[4]
PLATFORM_DIR = ROOT / "packages/py/aios-common/src/aios_common/platforms"
# Production Python code (tests and build tools may name an OS).
SOURCES = [
    ROOT / "packages/py/aios-common/src",
    ROOT / "services/backend/aios_backend",
    ROOT / "services/backend/db",
]
OS_SPECIFIC = re.compile(
    r"\bwinreg\b|\bwindll\b|getwindowsversion|sys\.platform|os\.name\b|LOCALAPPDATA|XDG_"
    r"|[Ff]latpak"
)


def test_only_windows_ships() -> None:
    assert WindowsPlatform.shipped is True
    assert GenericPlatform.shipped is False
    # B14: Linux ships only after the security review of the Linux rules.
    assert LinuxPlatform.shipped is False
    assert FlatpakPlatform.shipped is False  # its own review (ADR 0022)
    assert platforms.require_shipped(WindowsPlatform()).id == "windows"
    for unshipped in (GenericPlatform(), LinuxPlatform(), FlatpakPlatform()):
        with pytest.raises(UnsupportedPlatform):
            platforms.require_shipped(unshipped)


def test_current_platform_matches_this_machine() -> None:
    expected = {"win32": "windows", "linux": "linux"}.get(sys.platform, "generic")
    assert platforms.current().id == expected
    assert platforms.for_id("linux").id == "linux"


def test_windows_data_folder_is_under_local_app_data(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert WindowsPlatform().data_dir() == tmp_path / "AIOS"


def test_windows_operator_folder_is_machine_wide(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """G-06: settings an operator sets for every user (the Company AI server) live outside the
    per-user data folder, in the machine-wide program-data folder."""
    monkeypatch.setenv("ProgramData", str(tmp_path))
    assert WindowsPlatform().operator_dir() == tmp_path / "AIOS"


def test_generic_operator_folder_is_the_config_home(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert GenericPlatform().operator_dir() == tmp_path / "AIOS"


def test_hardware_of_this_machine(tmp_path: Path) -> None:
    hw = platforms.current().hardware(tmp_path / "models")
    assert hw.cores >= 1 and hw.ram_gb >= 0 and hw.free_disk_gb >= 0 and hw.cpu and hw.os
    if sys.platform == "win32":
        assert hw.os.startswith("Windows") and hw.ram_gb > 0


@pytest.mark.parametrize(
    ("installed_gib", "usable_gib", "expected"),
    [
        (8, 7.4, 8),  # 8 GB laptop, graphics take a share: still 8 GB (test findings, issue 2)
        (8, 6.0, 8),  # 2 GB kept for the graphics
        (16, 15.8, 16),
        (20, 19.7, 20),
        (4, 3.6, 4),  # still under the 8 GB minimum
        (None, 7.4, 8),  # Windows cannot say what is installed: usable, rounded up
        (None, 3.6, 4),
    ],
)
def test_memory_is_what_is_installed_not_what_windows_can_use(
    installed_gib: int | None, usable_gib: float, expected: int
) -> None:
    installed_kib = installed_gib * 1024 * 1024 if installed_gib else None
    assert ram_gb(installed_kib, int(usable_gib * GIB)) == expected


@pytest.mark.skipif(sys.platform != "win32", reason="reads this Windows machine")
def test_installed_memory_is_at_least_the_usable_memory() -> None:
    from aios_common.platforms import windows

    usable = windows._usable_bytes()
    assert usable > 0
    assert windows.ram_gb(windows._installed_kib(), usable) >= usable // GIB


def test_os_specific_code_lives_only_in_the_platform_layer() -> None:
    offenders = [
        f"{path.relative_to(ROOT)}:{n}"
        for source in SOURCES
        for path in source.rglob("*.py")
        if PLATFORM_DIR not in path.parents
        for n, line in enumerate(path.read_text("utf-8").splitlines(), 1)
        if OS_SPECIFIC.search(line)
    ]
    assert offenders == [], "move OS-specific code into aios_common/platforms: " + ", ".join(
        offenders
    )


def test_shipped_platform_refuses_an_unexpected_key_store(monkeypatch: pytest.MonkeyPatch) -> None:
    class PlaintextKeyring:  # what a misconfigured machine could fall back to
        pass

    monkeypatch.setattr(platforms, "current", WindowsPlatform)
    monkeypatch.setattr(keystore.keyring, "get_keyring", PlaintextKeyring)
    keystore._checked.cache_clear()
    try:
        with pytest.raises(keystore.KeystoreUnavailable):
            keystore.get_secret("db-key")
    finally:
        keystore._checked.cache_clear()


# ---- Linux (AIOS for Linux Requirements v1.0) -----------------------------------------------


def test_b2_linux_data_folder_follows_xdg_data_home(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert LinuxPlatform().data_dir() == tmp_path / "aios"


def test_b2_linux_data_folder_defaults_to_local_share(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Path.home() reads this one on Windows
    for value in (None, "", "relative/path"):  # unset, empty or relative: the XDG default
        if value is None:
            monkeypatch.delenv("XDG_DATA_HOME", raising=False)
        else:
            monkeypatch.setenv("XDG_DATA_HOME", value)
        assert LinuxPlatform().data_dir() == tmp_path / ".local" / "share" / "aios"


def test_b2_linux_operator_file_is_in_etc() -> None:
    assert LinuxPlatform().operator_dir() == Path("/etc/aios")


def test_b3_linux_key_store_is_the_login_keyring_through_secret_service() -> None:
    assert LinuxPlatform.keyring_backend == "keyring.backends.SecretService.Keyring"


def test_r3_linux_refuses_any_other_key_store(monkeypatch: pytest.MonkeyPatch) -> None:
    class PlaintextKeyring:
        pass

    monkeypatch.setattr(platforms, "current", LinuxPlatform)
    monkeypatch.setattr(keystore.keyring, "get_keyring", PlaintextKeyring)
    keystore._checked.cache_clear()
    try:
        with pytest.raises(keystore.KeystoreUnavailable):
            keystore.ensure_available()
    finally:
        keystore._checked.cache_clear()


def test_r3_a_locked_keyring_stops_the_start_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class SecretServiceStandIn:
        written: list[str] = []

        def get_password(self, service: str, name: str) -> str | None:
            raise RuntimeError("KeyringLocked")  # the person did not unlock it

        def set_password(self, service: str, name: str, value: str) -> None:
            self.written.append(name)

    SecretServiceStandIn.__module__ = "keyring.backends.SecretService"
    SecretServiceStandIn.__name__ = "Keyring"
    store = SecretServiceStandIn()
    monkeypatch.setattr(platforms, "current", LinuxPlatform)
    monkeypatch.setattr(keystore.keyring, "get_keyring", lambda: store)
    monkeypatch.setattr(keystore.keyring, "get_password", store.get_password)
    keystore._checked.cache_clear()
    try:
        with pytest.raises(keystore.KeystoreUnavailable):
            keystore.ensure_available()
    finally:
        keystore._checked.cache_clear()
    assert store.written == []


@pytest.mark.parametrize(
    ("kib", "expected"),
    [
        (7_990_000, 8),  # an 8 GB laptop: the kernel and graphics keep some; still 8 (B4)
        (8 * 1024 * 1024, 8),
        (16_314_544, 16),
        (3_900_000, 4),  # still under the 8 GB minimum
    ],
)
def test_b4_linux_memory_is_rounded_up_to_a_whole_gb(kib: int, expected: int) -> None:
    meminfo = f"MemTotal:       {kib} kB\nMemFree:         1000 kB\n"
    assert linux.ram_gb(linux.mem_total_bytes(meminfo)) == expected


def test_b4_linux_hardware_files_are_read() -> None:
    assert linux.cpu_name("processor\t: 0\nmodel name\t: AMD Ryzen 7  7840U\n") == (
        "AMD Ryzen 7 7840U"
    )
    assert linux.os_name('NAME="Ubuntu"\nPRETTY_NAME="Ubuntu 26.04 LTS"\n') == "Ubuntu 26.04 LTS"
    assert linux.mem_total_bytes("") == 0


def test_b4_linux_graphics_cards_come_from_sys_class_drm(tmp_path: Path) -> None:
    def card(name: str, vendor: str, vram: int | None = None, driver: bool = True) -> None:
        device = tmp_path / name / "device"
        device.mkdir(parents=True)
        (device / "vendor").write_text(vendor + "\n")
        if vram is not None:
            (device / "mem_info_vram_total").write_text(f"{vram}\n")
            (device / "product_name").write_text("Radeon RX 7600\n")
        if driver:
            (device / "driver").mkdir()

    card("card0", "0x8086")
    card("card1", "0x1002", vram=8 * GIB)
    (tmp_path / "card1-HDMI-A-1").mkdir()  # a connector, not a card
    card("card2", "0x1234")  # not a graphics vendor AIOS knows
    assert linux.drm_cards(tmp_path) == [
        ("Intel graphics", None, True),
        ("Radeon RX 7600", 8 * GIB, True),
    ]


def test_b5_linux_child_environment_is_exactly_the_list(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name in ("LLAMA_ARG_MODEL", "HTTPS_PROXY", "DISPLAY"):
        monkeypatch.setenv(name, "leak")
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/1000/bus")
    bin_dir, temp = tmp_path / "bin", tmp_path / "tmp"
    engine = LinuxPlatform().child_env(bin_dir, temp)
    assert engine == {
        "PATH": str(bin_dir),
        "LD_LIBRARY_PATH": str(bin_dir),
        "HOME": str(temp),
        "XDG_CONFIG_HOME": str(temp),
        "XDG_CACHE_HOME": str(temp),
        "TMPDIR": str(temp),
    }
    writer = LinuxPlatform().child_env(bin_dir, temp, key_store=True)
    assert writer == engine | {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus"}
    assert LinuxPlatform.exe_suffix == ""


def test_b6_linux_children_start_through_setpriv() -> None:
    assert LinuxPlatform.child_launcher == ("/usr/bin/setpriv", "--pdeathsig", "KILL", "--")


@ON_LINUX
def test_b6_every_child_starts_from_the_same_long_lived_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    threads: list[int] = []

    def fake_popen(argv: list[str], popen: dict[str, object]) -> object:
        threads.append(threading.get_ident())
        return object()

    monkeypatch.setattr(linux, "_popen", fake_popen)
    starter = linux._ChildStarter()
    callers = [threading.Thread(target=starter.start, args=(["x"], {})) for _ in range(3)]
    for t in callers:
        t.start()
        t.join()  # each caller thread has ended before the next one starts
    assert len(set(threads)) == 1
    assert threads[0] not in {t.ident for t in callers}


@ON_LINUX
@pytest.mark.parametrize("platform", [LinuxPlatform, FlatpakPlatform])
def test_t11_a_child_dies_with_the_process_that_started_it(
    platform: type[LinuxPlatform], tmp_path: Path
) -> None:
    """B6, proven as the requirements describe: a middle process starts a child through the
    platform, then is killed with SIGKILL; the kernel ends the child too."""
    if not Path(platform.child_launcher[0]).exists():
        pytest.skip(f"needs {platform.child_launcher[0]}")
    script = tmp_path / "middle.py"
    script.write_text(
        "import subprocess, sys, time\n"
        f"from aios_common.platforms import {platform.__name__}\n"
        f"p = {platform.__name__}().start_child(['/bin/sleep', '60'])\n"
        "print(p.pid, flush=True)\n"
        "time.sleep(60)\n"
    )
    middle = subprocess.Popen(  # noqa: S603 - test helper
        [sys.executable, str(script)], stdout=subprocess.PIPE, env={**os.environ}
    )
    assert middle.stdout is not None
    child = psutil.Process(int(middle.stdout.readline()))
    try:
        deadline = time.monotonic() + 10
        while child.cmdline()[:1] != ["/bin/sleep"] and time.monotonic() < deadline:
            time.sleep(0.02)  # fork, then the launcher, then exec
        assert child.cmdline() == ["/bin/sleep", "60"]  # it replaced itself, same PID
        middle.kill()
        middle.wait()
        child.wait(timeout=10)
    finally:
        if child.is_running():
            child.kill()
    assert not child.is_running()


@ON_LINUX
def test_b6_linux_job_kills_its_children_on_close() -> None:
    job = LinuxPlatform().kill_on_close_job()
    proc = LinuxPlatform().start_child(["/bin/sleep", "60"])
    job.assign(proc)
    job.close()
    assert proc.wait(10) is not None


def test_b7_linux_orphans_are_adopted_by_init_or_the_users_systemd(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Parent:
        def __init__(self, pid: int, name: str, uid: int) -> None:
            self.pid, self._name, self._uid = pid, name, uid

        def name(self) -> str:
            return self._name

        def uids(self) -> object:
            return type("Uids", (), {"real": self._uid})()

    me = os.getuid() if hasattr(os, "getuid") else 1000
    # The Linux platform asks os.getuid(), which Windows does not have; the test stands in for it.
    monkeypatch.setattr(os, "getuid", lambda: me, raising=False)
    p = LinuxPlatform()
    assert p.is_orphan_parent(None)
    assert p.is_orphan_parent(Parent(1, "systemd", 0))  # type: ignore[arg-type]
    assert p.is_orphan_parent(Parent(2412, "systemd", me))  # type: ignore[arg-type]
    assert not p.is_orphan_parent(Parent(2412, "systemd", me + 1))  # type: ignore[arg-type]
    assert not p.is_orphan_parent(Parent(5120, "backend", me))  # type: ignore[arg-type]


def test_b10_models_folder_windows_beside_the_program_linux_in_the_data_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    program = tmp_path / "AIOS" / "resources" / "backend" / "backend.exe"
    assert WindowsPlatform().installed_models_dir(program) == (tmp_path / "AIOS" / "models")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    assert LinuxPlatform().installed_models_dir(Path("/opt/AIOS/resources/backend/backend")) == (
        tmp_path / "share" / "aios" / "models"
    )


@ON_LINUX
def test_r4_linux_data_folder_is_private(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(platforms, "current", LinuxPlatform)
    (tmp_path / "aios").mkdir(mode=0o755)  # made wider by an earlier run or another tool
    paths.ensure_dirs()
    assert (tmp_path / "aios").stat().st_mode & 0o777 == 0o700


@ON_LINUX
def test_r4_linux_backend_files_are_private_to_the_user() -> None:
    before = os.umask(0o022)
    try:
        LinuxPlatform().secure_process()
        assert os.umask(0o022) == 0o077
    finally:
        os.umask(before)


def test_hardware_reading_is_quick_on_this_machine(tmp_path: Path) -> None:
    began = time.monotonic()
    platforms.current().hardware(tmp_path)
    assert time.monotonic() - began < 10


# ---- the Flatpak (ADR 0022) -----------------------------------------------------------------


def test_flatpak_is_chosen_only_inside_a_flatpak_sandbox(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    info = tmp_path / ".flatpak-info"
    monkeypatch.setattr(platforms, "SANDBOX_INFO", info)
    monkeypatch.setattr(sys, "platform", "linux")
    choose = platforms.current.__wrapped__  # without the per-process cache
    assert choose().id == "linux"
    info.write_text("[Application]\n")
    assert choose().id == platforms.for_id("linux-flatpak").id == "linux-flatpak"
    monkeypatch.setattr(sys, "platform", "win32")
    assert choose().id == "windows"


def test_flatpak_keys_are_kept_apart_from_the_deb(monkeypatch: pytest.MonkeyPatch) -> None:
    """Both can be installed for one person, each with its own database. A restore writes the
    keys, so a shared name would lock the other installation out of its database."""
    stored: dict[tuple[str, str], str] = {}
    monkeypatch.setattr(keystore, "_checked", lambda: None)
    monkeypatch.setattr(
        keystore.keyring, "set_password", lambda s, n, v: stored.__setitem__((s, n), v)
    )
    monkeypatch.setattr(keystore.keyring, "get_password", lambda s, n: stored.get((s, n)))
    monkeypatch.setattr(platforms, "current", LinuxPlatform)
    keystore.set_secret("db-key", "deb")
    monkeypatch.setattr(platforms, "current", FlatpakPlatform)
    assert keystore.get_secret("db-key") is None
    keystore.set_secret("db-key", "flatpak")
    monkeypatch.setattr(platforms, "current", LinuxPlatform)
    assert keystore.get_secret("db-key") == "deb"
    # Installed copies already keep their keys under this name.
    assert WindowsPlatform.key_service == LinuxPlatform.key_service == "AIOS"


@ON_LINUX
def test_flatpak_launcher_adds_nothing_to_the_childs_environment(tmp_path: Path) -> None:
    """IPC-32: exactly the list, also after a Python start that likes to add a locale."""
    env = FlatpakPlatform().child_env(tmp_path, tmp_path)
    out = subprocess.run(  # noqa: S603 - test helper, fixed programs
        [*FlatpakPlatform.child_launcher, "/usr/bin/env"], env=env, capture_output=True, text=True
    )
    assert dict(line.split("=", 1) for line in out.stdout.splitlines()) == env


def test_flatpak_reads_the_computers_own_operator_file_and_name() -> None:
    assert FlatpakPlatform().operator_dir() == Path("/run/host/etc/aios")
    assert FlatpakPlatform.os_release == "/run/host/os-release"


def test_flatpak_says_it_cannot_see_other_programs() -> None:
    """R6: never "nothing there" for something that could not be read."""
    reading = FlatpakPlatform().network_reader().read(lambda part: None, threading.Event())
    assert reading.connected == reading.listening == ()
    assert {u.part for u in reading.unchecked} == {"connected", "listening", "firewall", "sharing"}
