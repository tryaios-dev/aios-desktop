"""IPC-82 frames: length-prefixed JSON, at most 64 KiB."""

import pytest
from aios_connector import frames
from aios_connector.frames import FrameError
from connector_fakes import FakeBi

pytestmark = pytest.mark.anyio


async def test_ipc_82_round_trip() -> None:
    bi = FakeBi({"v": 1, "id": "a1", "call": "hello", "args": {"api": [1]}})
    assert frames.request(await frames.read(bi)) == ("a1", "hello", {"api": [1]})


async def test_ipc_82_too_large_is_refused() -> None:
    with pytest.raises(FrameError):
        frames.encode({"x": "a" * frames.MAX_FRAME})
    bi = FakeBi()
    bi.incoming = (frames.MAX_FRAME + 1).to_bytes(4, "big") + b"{}"
    with pytest.raises(FrameError):
        await frames.read(bi)


async def test_ipc_82_cut_short_or_not_json() -> None:
    bi = FakeBi()
    bi.incoming = (10).to_bytes(4, "big") + b"{}"
    with pytest.raises(FrameError):
        await frames.read(bi)
    bi.incoming = (3).to_bytes(4, "big") + b"abc"
    with pytest.raises(FrameError):
        await frames.read(bi)


@pytest.mark.parametrize(
    "bad",
    [
        {"v": 2, "id": "a", "call": "hello"},
        {"v": 1, "id": "", "call": "hello"},
        {"v": 1, "id": "a b", "call": "hello"},
        {"v": 1, "id": "a", "call": "settings"},
        {"v": 1, "id": "a", "call": "hello", "args": []},
    ],
)
def test_only_the_eleven_calls(bad: dict[str, object]) -> None:
    with pytest.raises(FrameError):
        frames.request(bad)
