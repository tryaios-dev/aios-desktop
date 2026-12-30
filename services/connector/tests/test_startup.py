"""IPC-73 to IPC-75 and IPC-79 on the real entry point."""

import json
import subprocess
import sys

import pytest

TOKEN = "ab" * 32
MARKER = "MARKER-PHRASE-7Q"


def run(stdin: bytes) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, "-m", "aios_connector", "--profile", "dev"],
        input=stdin,
        capture_output=True,
        timeout=60,
        check=False,
    )


@pytest.mark.parametrize(
    "frame",
    [
        b"",
        b"not json\n",
        json.dumps({"token": TOKEN, "backend_port": 1}).encode() + b"\n",
        json.dumps({"token": TOKEN.upper(), "backend_port": 1, "remote": False}).encode() + b"\n",
        json.dumps({"token": MARKER, "backend_port": 1, "remote": False}).encode() + b"\n",
    ],
)
def test_ipc_73_bad_frame_exits_2_before_the_link(frame: bytes) -> None:
    done = run(frame)
    assert done.returncode == 2
    assert b"READY" not in done.stdout
    assert b"handshake rejected" in done.stderr
    assert MARKER.encode() not in done.stderr and TOKEN.encode() not in done.stderr


def test_ipc_75_no_ready_without_the_link_library() -> None:
    try:
        import iroh  # noqa: F401
    except ImportError:
        pass
    else:
        pytest.skip("the link library is installed here")
    done = run(json.dumps({"token": TOKEN, "backend_port": 1, "remote": False}).encode() + b"\n")
    assert done.returncode == 4 and done.stdout == b""
    assert TOKEN.encode() not in done.stderr
