"""HTTP endpoints of the devices app. Thin: validate, call the service.

``/devices`` is the Phones and tablets page (launch token). ``/connector/v1`` is for the Desktop
Connector only: the middleware accepts its token there and nowhere else (process-ipc v2, IPC-71).
"""

from typing import Annotated, cast

from fastapi import APIRouter, Depends, Query, Request, Response, status

from aios_backend.apps.devices import service
from aios_backend.apps.devices.pairing import PhoneRuntime
from aios_backend.apps.devices.schemas import (
    AccessIn,
    AddressesIn,
    ChangesOut,
    DeviceOut,
    Firewall,
    GrantsIn,
    LockIn,
    PairIn,
    PairingOut,
    PairOut,
    PairStateOut,
    PhonesOut,
    RemoteIn,
    SessionIn,
    WatchOut,
)
from db.session import DbSession

router = APIRouter(tags=["devices"])
connector_router = APIRouter(prefix="/connector/v1", tags=["connector"], include_in_schema=False)


def get_runtime(request: Request) -> PhoneRuntime:
    runtime: PhoneRuntime = request.app.state.phone
    return runtime


Runtime = Annotated[PhoneRuntime, Depends(get_runtime)]


def _firewall(request: Request, session: DbSession) -> Firewall:
    """What the page shows about the Windows rule: the platform layer reads it (ADR 0023)."""
    check = request.app.state.phone_firewall
    found: str = check.state()
    if found == "needed" and service.firewall_seen(session) == "declined":
        return "declined"
    return cast(Firewall, found)


def _relays(request: Request) -> tuple[str, ...]:
    """The organisation's relays for remote access (operator.json); empty: none named."""
    relays: tuple[str, ...] = request.app.state.settings.phone_relay_urls
    return relays


def _status(request: Request, session: DbSession, runtime: PhoneRuntime) -> PhonesOut:
    return service.status(session, runtime, _firewall(request, session), _relays(request))


@router.get("/devices", summary="Phones and tablets: switches and paired devices")
def phones(request: Request, session: DbSession, runtime: Runtime) -> PhonesOut:
    return _status(request, session, runtime)


@router.get("/devices/changes", summary="How many times phones changed a conversation")
def changes(runtime: Runtime) -> ChangesOut:
    return ChangesOut(chats=runtime.chats)


@router.put("/devices/access", summary="Switch phone access on or off")
def set_access(body: AccessIn, request: Request, session: DbSession, runtime: Runtime) -> PhonesOut:
    service.set_access(session, runtime, request.app.state.phone_switch, body.enabled)
    return _status(request, session, runtime)


@router.put(
    "/devices/remote",
    summary="Switch remote access on (after the relay is explained and confirmed) or off",
)
def set_remote(body: RemoteIn, request: Request, session: DbSession, runtime: Runtime) -> PhonesOut:
    service.set_remote(
        session,
        runtime,
        request.app.state.phone_restart,
        _relays(request),
        body.enabled,
        body.confirmed,
    )
    return _status(request, session, runtime)


@router.put("/devices/lock", summary="Lock phone access: every session ends at once")
def set_lock(body: LockIn, request: Request, session: DbSession, runtime: Runtime) -> PhonesOut:
    service.set_lock(session, runtime, body.locked)
    return _status(request, session, runtime)


@router.post(
    "/devices/firewall",
    summary="Allow phones on this network through the firewall (asks for administrator approval)",
)
def add_firewall(request: Request, session: DbSession, runtime: Runtime) -> PhonesOut:
    result: str = request.app.state.phone_firewall.add()
    service.record_firewall(session, result)
    return _status(request, session, runtime)


@router.delete("/devices/firewall", summary="Remove the firewall rule for phones")
def remove_firewall(request: Request, session: DbSession, runtime: Runtime) -> PhonesOut:
    result: str = request.app.state.phone_firewall.remove()
    service.record_firewall(session, result)
    return _status(request, session, runtime)


@router.post("/devices/pairing", summary="Open a pairing window: a QR code for two minutes")
def open_pairing(session: DbSession, runtime: Runtime) -> PairingOut:
    return service.open_pairing(session, runtime)


@router.get("/devices/pairing", summary="The pairing window and the phone waiting in it")
def pairing(runtime: Runtime) -> PairingOut:
    return service.pairing(runtime)


@router.delete(
    "/devices/pairing", status_code=status.HTTP_204_NO_CONTENT, summary="Close the pairing window"
)
def close_pairing(runtime: Runtime) -> Response:
    service.close_pairing(runtime)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/devices/pairing/{request_id}/approve",
    summary="Approve the phone, with the projects and collections it may use",
)
def approve(request_id: str, body: GrantsIn, session: DbSession, runtime: Runtime) -> DeviceOut:
    return service.approve(session, runtime, request_id, body.projects, body.collections)


@router.post(
    "/devices/pairing/{request_id}/reject",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Reject the phone; nothing is kept",
)
def reject(request_id: str, session: DbSession, runtime: Runtime) -> Response:
    service.reject(session, runtime, request_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put(
    "/devices/{device_id}/permissions",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="What this device may use",
)
def set_permissions(
    device_id: str, body: GrantsIn, session: DbSession, runtime: Runtime
) -> Response:
    service.set_grants(session, runtime, device_id, body.projects, body.collections)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/devices/{device_id}/disconnect",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="End this device's session; it stays paired",
)
def disconnect(device_id: str, session: DbSession, runtime: Runtime) -> Response:
    service.end_session(session, runtime, device_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/devices/{device_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a device: its key is deleted and its sessions close",
)
def remove(device_id: str, session: DbSession, runtime: Runtime) -> Response:
    service.remove(session, runtime, device_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# The Desktop Connector (connector token only) ----------------------------------------------------


@connector_router.get("/watch")
def watch(request: Request, runtime: Runtime, version: Annotated[int, Query()] = -1) -> WatchOut:
    return service.watch(request.app.state.db.session, runtime, version)


@connector_router.post("/addresses", status_code=status.HTTP_204_NO_CONTENT)
def addresses(body: AddressesIn, runtime: Runtime) -> Response:
    runtime.addresses = list(body.addresses)
    runtime.addresses_known = True
    runtime.home_relay = body.home_relay
    runtime.changed()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@connector_router.post("/pair")
def pair(body: PairIn, session: DbSession, runtime: Runtime) -> PairOut:
    return service.claim(session, runtime, body.endpoint_id, body.secret, body.name, body.platform)


@connector_router.get("/pair/{request_id}")
def pair_state(request_id: str, runtime: Runtime) -> PairStateOut:
    return service.pair_state(runtime, request_id)


@connector_router.post("/session", status_code=status.HTTP_204_NO_CONTENT)
def session_event(body: SessionIn, session: DbSession, runtime: Runtime) -> Response:
    service.session_event(session, runtime, body.endpoint_id, body.event, body.path)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
