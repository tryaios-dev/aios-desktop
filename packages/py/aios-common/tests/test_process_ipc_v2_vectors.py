"""Process and IPC Contract v2 (the Desktop Connector) golden vectors against the schemas and
aios_common (ADR 0023): IPC-73 frames, IPC-75 READY lines, the connector's derived token."""

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from aios_common import handshake
from aios_common.handshake import HandshakeError, parse_connector_frame

CONTRACT = Path(__file__).resolve().parents[4] / "contracts" / "process-ipc" / "v2"
VECTORS = CONTRACT / "golden-vectors"


def load(name: str) -> Any:
    return json.loads((VECTORS / name).read_text("utf-8"))


def schema(name: str) -> Draft202012Validator:
    doc = json.loads((CONTRACT / name).read_text("utf-8"))
    Draft202012Validator.check_schema(doc)
    return Draft202012Validator(doc)


FRAMES = load("connector-frames.json")["vectors"]
READY = load("connector-ready-lines.json")["vectors"]
DERIVE = load("derive.json")["vectors"]


@pytest.mark.parametrize("v", FRAMES, ids=[v["name"] for v in FRAMES])
def test_ipc_73_connector_frame_vectors(v: dict[str, Any]) -> None:
    raw = v["frame"].encode()
    if v["valid"]:
        token, frame = parse_connector_frame(raw)
        assert token.decode() == v["token"]
        assert frame.backend_port == v["backend_port"] and frame.remote is v["remote"]
        assert list(frame.relays) == v["relays"]  # IPC-83
        assert not list(schema("connector-handshake.schema.json").iter_errors(json.loads(raw)))
    else:
        with pytest.raises(HandshakeError):
            parse_connector_frame(raw)
        # The schema refuses it too, where the frame is one JSON object at all.
        try:
            doc = json.loads(raw)
        except ValueError:
            return
        if isinstance(doc, dict) and len(raw) <= 4096 and raw.endswith(b"\n"):
            token = doc.get("token")
            if isinstance(token, str) and token.islower():
                assert list(schema("connector-handshake.schema.json").iter_errors(doc)), v["name"]


@pytest.mark.parametrize("v", READY, ids=[v["name"] for v in READY])
def test_ipc_75_connector_ready_vectors(v: dict[str, Any]) -> None:
    line: str = v["line"]
    check = schema("connector-ready.schema.json")
    ok = line.startswith("READY ")
    if ok:
        try:
            payload = json.loads(line[6:])
        except ValueError:
            ok = False
        else:
            ok = isinstance(payload, dict) and not list(check.iter_errors(payload))
    assert ok is v["valid"]


@pytest.mark.parametrize("v", DERIVE, ids=[v["token"][:6] for v in DERIVE])
def test_ipc_70_connector_token_is_its_own(v: dict[str, Any]) -> None:
    handshake.set_token_for_tests(v["token"])
    assert handshake.derive(v["purpose_string"]) == v["derived"]
    for other in ("aios/ipc/v1/gateway", "aios/ipc/v1/evidence-writer", "aios/ipc/v1/engine"):
        assert handshake.derive(other) != v["derived"]
