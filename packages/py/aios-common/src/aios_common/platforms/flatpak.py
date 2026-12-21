"""AIOS installed as a Flatpak, on any x86_64 Linux desktop with Flatpak (ADR 0022).

The same as :class:`LinuxPlatform` except where the sandbox makes a difference:

- the runtime has no ``setpriv``, so its Python asks for the parent-death signal;
- ``/etc`` and ``/etc/os-release`` are the runtime's; the computer's own are under ``/run/host``;
- the keys have their own name in the login keyring, because the data folder is a different one:
  a restore in one installation must never replace the keys of a ``.deb`` beside it;
- the other programs are not visible, so Network security says so instead of finding nothing.

The data folder needs nothing here: Flatpak sets ``XDG_DATA_HOME`` to the app's own folder.
"""

from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING

import psutil

from aios_common.platforms.linux import LinuxPlatform
from aios_common.platforms.network import NetworkReader

if TYPE_CHECKING:
    from psutil._ntuples import sconn

#: Flatpak puts this file in every sandbox; nothing outside one has it.
SANDBOX_INFO = Path("/.flatpak-info")
#: What ``setpriv --pdeathsig KILL`` does: PR_SET_PDEATHSIG (1) with SIGKILL (9), then the program
#: takes this process's place (same PID). If the kernel refuses, the program does not start.
#: Python itself adds LC_CTYPE when no locale is set; the program gets exactly its list (IPC-32).
_DIE_WITH_PARENT = (
    "import ctypes, os, sys\n"
    "if ctypes.CDLL(None).prctl(1, 9): sys.exit('prctl failed')\n"
    "os.environ.pop('LC_CTYPE', None)\n"
    "os.execv(sys.argv[1], sys.argv[1:])"
)


class SandboxedNetworkReader(NetworkReader):
    """The sandbox hides which program a connection belongs to. The connections left would be
    AIOS's own, which would read as "nothing found": report them as not readable (R6)."""

    def sockets(self) -> list["sconn"]:
        raise psutil.AccessDenied()


class FlatpakPlatform(LinuxPlatform):
    id = "linux-flatpak"
    shipped = False  # its own switch: True only after the security review of ADR 0022
    key_service = "AIOS (Flatpak)"
    os_release = "/run/host/os-release"
    # -I and -S: nothing from the environment or the user's folders is imported.
    child_launcher = ("/usr/bin/python3", "-IS", "-c", _DIE_WITH_PARENT)

    def operator_dir(self) -> Path:
        # The computer's /etc/aios, read-only (--filesystem=host-etc:ro in electron-builder.yml).
        return Path("/run/host/etc/aios")

    def network_reader(self, own_pids: Iterable[int] = ()) -> NetworkReader:
        return SandboxedNetworkReader(own_pids)
