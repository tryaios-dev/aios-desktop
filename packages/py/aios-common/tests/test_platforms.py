"""The platform layer: Windows ships, Linux waits for its security review (B14), other OSes run
dev tools only, and no OS checks leak out."""

import importlib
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
    GenericPlatform,
    LinuxPlatform,
    MacOSPlatform,
    Platform,
    PosixPlatform,
    UnsupportedPlatform,
    WindowsPlatform,
    linux,
)
from aios_common.platforms.windows import GIB, ram_gb

ON_LINUX = pytest.mark.skipif(sys.platform != "linux", reason="runs Linux programs")
# File modes and the umask as POSIX systems (macOS, Linux) have them; Windows ignores them.
ON_POSIX = pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")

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
    r"|\bdarwin\b|Library/Application Support|/etc/aios|\bsysctl|\bMTL(\d|\b)"
)


def test_only_windows_ships() -> None:
    assert WindowsPlatform.shipped is True
    assert GenericPlatform.shipped is False
    assert MacOSPlatform.shipped is False  # being ported (ADR 0024)
    # B14: Linux ships only after the security review of the Linux rules.
    assert LinuxPlatform.shipped is False
    assert platforms.require_shipped(WindowsPlatform()).id == "windows"
    for unshipped in (GenericPlatform(), MacOSPlatform(), LinuxPlatform()):
        with pytest.raises(UnsupportedPlatform):
            platforms.require_shipped(unshipped)


def test_current_platform_matches_this_machine() -> None:
    expected = {"win32": "windows", "darwin": "macos", "linux": "linux"}.get(
        sys.platform, "generic"
    )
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
    # The module, not the hardware() function the package also exports under that name.
    hardware = importlib.import_module("aios_common.platforms.windows.hardware")

    usable = hardware._usable_bytes()
    assert usable > 0
    assert hardware.ram_gb(hardware._installed_kib(), usable) >= usable // GIB


def test_installed_windows_app_keeps_models_in_its_install_folder(tmp_path: Path) -> None:
    exe = tmp_path / "AIOS" / "resources" / "backend" / "backend.exe"
    assert WindowsPlatform().installed_models_dir(exe) == tmp_path / "AIOS" / "models"


def test_elsewhere_models_live_in_the_data_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # An app bundle (macOS) or a system install folder cannot be written to.
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    exe = Path("/Applications/AIOS.app/Contents/Resources/backend/backend")
    assert GenericPlatform().installed_models_dir(exe) == tmp_path / "AIOS" / "models"


def test_posix_children_get_a_private_minimal_environment(tmp_path: Path) -> None:
    env = PosixPlatform.child_env(GenericPlatform(), tmp_path / "bin", tmp_path / "tmp")
    assert env["PATH"].startswith(f"{tmp_path / 'bin'}:")  # its own folder first
    assert {env["HOME"], env["TMPDIR"], env["XDG_CONFIG_HOME"]} == {str(tmp_path / "tmp")}
    assert not any(k.startswith(("LD_", "DYLD_")) for k in env)  # libraries come from rpath
    assert GenericPlatform.orphan_parent_pid == 1


def test_the_key_store_child_keeps_the_real_home_only_on_macos(tmp_path: Path) -> None:
    """The evidence writer reads its key from the Keychain, which is found through HOME; the
    engines keep their private HOME (child_env)."""
    pwd = pytest.importorskip("pwd")

    bin_dir, temp = tmp_path / "bin", tmp_path / "tmp"
    writer = MacOSPlatform().child_env(bin_dir, temp, key_store=True)
    engine = MacOSPlatform().child_env(bin_dir, temp)
    assert writer == engine | {"HOME": pwd.getpwuid(os.getuid()).pw_dir}
    assert engine["HOME"] == str(temp)
    # The base: nothing more is needed.
    assert GenericPlatform().child_env(
        bin_dir, temp, key_store=True
    ) == GenericPlatform().child_env(bin_dir, temp)


def test_only_macos_says_every_graphics_device_shares_the_system_memory() -> None:
    assert MacOSPlatform.gpu_shares_memory is True
    for other in (WindowsPlatform, LinuxPlatform, GenericPlatform):
        assert other.gpu_shares_memory is None  # it depends on the device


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


def test_macos_folders_keystore_and_gpu_build() -> None:
    mac = MacOSPlatform()
    assert mac.data_dir() == Path.home() / "Library" / "Application Support" / "AIOS"
    assert mac.operator_dir() == Path("/Library/Application Support/AIOS")
    assert mac.keyring_backend == "keyring.backends.macOS.Keyring"
    assert mac.gpu_build == "metal"
    assert mac.orphan_parent_pid == 1  # launchd
    exe = Path("/Applications/AIOS.app/Contents/Resources/backend/backend")
    assert mac.installed_models_dir(exe) == mac.data_dir() / "models"  # never inside the bundle


def test_macos_hardware_from_sysctl(tmp_path: Path) -> None:
    from aios_common.platforms.macos.hardware import hardware

    strings = {"machdep.cpu.brand_string": "Apple M2 Pro", "kern.osproductversion": "15.2"}
    numbers = {"hw.memsize": 32 * GIB, "hw.physicalcpu": 12}
    hw = hardware(tmp_path, strings.get, numbers.get)
    assert (hw.cpu, hw.ram_gb, hw.usable_ram_bytes, hw.physical_cores) == (
        "Apple M2 Pro",
        32,
        32 * GIB,
        12,
    )
    assert hw.vram_gb is None  # no separate card: MacOSPlatform.gpu_shares_memory
    assert hw.gpu_name == "Apple M2 Pro graphics" and hw.gpu_driver_ok is True
    assert hw.memory_bandwidth_gbs == hw.gpu_bandwidth_gbs == 200.0
    assert hw.os == "macOS 15.2"


def test_macos_hardware_of_an_unknown_chip(tmp_path: Path) -> None:
    from aios_common.platforms.macos.hardware import hardware

    hw = hardware(
        tmp_path, {"machdep.cpu.brand_string": "Apple M9"}.get, {"hw.memsize": 8 * GIB}.get
    )
    assert hw.memory_bandwidth_gbs is None and hw.ram_gb == 8


@pytest.mark.skipif(sys.platform != "darwin", reason="reads this Mac")
def test_this_mac_is_read_with_sysctl(tmp_path: Path) -> None:
    hw = MacOSPlatform().hardware(tmp_path)
    assert hw.ram_gb > 0 and hw.cpu and hw.os.startswith("macOS")


def test_a_test_build_may_start_on_an_os_that_does_not_ship() -> None:
    with pytest.raises(UnsupportedPlatform):
        platforms.require_shipped(MacOSPlatform())
    assert platforms.require_shipped(MacOSPlatform(), test_build=True).id == "macos"


@pytest.mark.parametrize("platform", [LinuxPlatform(), GenericPlatform()], ids=lambda p: p.id)
def test_the_test_build_mark_alone_does_not_get_past_the_refusal(platform: Platform) -> None:
    """The code decides which OS may have test builds, not only how a package was made: the mark
    put into the installed Linux app by hand changes nothing until its security review (B14)."""
    with pytest.raises(UnsupportedPlatform):
        platforms.require_shipped(platform, test_build=True)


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
    assert linux.wrap(["/opt/AIOS/resources/llama/cpu/llama-server", "-m", "x.gguf"]) == [
        "/usr/bin/setpriv",
        "--pdeathsig",
        "KILL",
        "--",
        "/opt/AIOS/resources/llama/cpu/llama-server",
        "-m",
        "x.gguf",
    ]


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
@pytest.mark.skipif(not Path(linux.SETPRIV).exists(), reason="needs util-linux setpriv")
def test_t11_a_child_dies_with_the_process_that_started_it(tmp_path: Path) -> None:
    """B6, proven as the requirements describe: a middle process starts a child through the
    platform, then is killed with SIGKILL; the kernel ends the child too."""
    script = tmp_path / "middle.py"
    script.write_text(
        "import subprocess, sys, time\n"
        "from aios_common.platforms import LinuxPlatform\n"
        "p = LinuxPlatform().start_child(['/bin/sleep', '60'])\n"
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
            time.sleep(0.02)  # fork, then setpriv, then exec
        assert child.cmdline()[0] == "/bin/sleep"  # setpriv replaced itself, same PID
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


@ON_POSIX
def test_r4_macos_data_folder_is_private_from_the_start(tmp_path: Path) -> None:
    """As on Linux (review of the Linux port): the data folder is private from the moment it is
    made, and made private again when an earlier run or another tool left it wider. ~/Library is
    private already; this does not rely on it."""
    data = tmp_path / "AIOS"
    MacOSPlatform().make_private_dir(data)
    assert data.stat().st_mode & 0o777 == 0o700
    data.chmod(0o755)
    MacOSPlatform().make_private_dir(data)
    assert data.stat().st_mode & 0o777 == 0o700


@ON_POSIX
def test_r4_macos_backend_files_are_private_to_the_user() -> None:
    before = os.umask(0o022)
    try:
        MacOSPlatform().secure_process()
        assert os.umask(0o022) == 0o077
    finally:
        os.umask(before)


def test_hardware_reading_is_quick_on_this_machine(tmp_path: Path) -> None:
    began = time.monotonic()
    platforms.current().hardware(tmp_path)
    assert time.monotonic() - began < 10
