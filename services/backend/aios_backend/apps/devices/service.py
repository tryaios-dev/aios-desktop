"""Phones and tablets: switches, pairing, permissions and the checks every phone call passes.

The rules are those of the spec "Mobile and Desktop Connectivity v1.1" and device API v1:
nothing is allowed by default (MOB-PAIR-05), a phone sees only what it was given and nothing
else exists for it (MOB-KNOW-01), a conversation is shown whole or not at all (MOB-KNOW-06), and
every change takes effect on the next call (MOB-TPD-06). Events carry ids and counts only.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import cast
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from aios_backend.apps.devices import repository as repo
from aios_backend.apps.devices.models import Device, DeviceRequest
from aios_backend.apps.devices.pairing import PairingRefused, PhoneRuntime, qr_png, qr_text
from aios_backend.apps.devices.schemas import (
    DeviceOut,
    Firewall,
    LinkPath,
    PairingOut,
    PairingRequestOut,
    PairOut,
    PairStateOut,
    PhonesOut,
    WatchOut,
)
from aios_backend.errors import AppError, not_found
from db.base import utcnow

# Starts or stops the connector; set by main.py (backend.exe), a fake in tests.
Switch = Callable[[bool], None]
# Starts a running connector again, so it reads the remote access setting anew.
Restart = Callable[[], None]


def _prefix(device_id: str) -> str:
    return device_id[:8]


# The Phones and tablets page --------------------------------------------------------------------


def remote_now(session: Session, relays: Sequence[str]) -> tuple[bool, list[str]]:
    """Whether remote access is in effect, and the relays it uses (MOB-CONN-01, MOB-CONN-02).

    On only while the user switched it on *and* the organisation names a relay: without one,
    nothing changes and no relay is named anywhere (the connector stays local-only)."""
    on = bool(relays) and repo.access(session).remote
    return on, list(relays) if on else []


def relays_for_phone(relays: list[str], home: str | None) -> list[str]:
    """The relays as the phone gets them in hello (DEV-10): the one the computer is reachable at
    now first, so the phone dials that one. Only relays the organisation named, never another."""
    return sorted(relays, key=lambda url: url != home)


def status(
    session: Session, runtime: PhoneRuntime, firewall: Firewall, relays: Sequence[str] = ()
) -> PhonesOut:
    row = repo.access(session)
    remote, _ = remote_now(session, relays)
    out = []
    for device in repo.devices(session):
        projects, collections = repo.grants(session, device.id)
        path = runtime.connected.get(device.id)
        out.append(
            DeviceOut(
                id=device.id,
                name=device.name,
                platform=device.platform,
                paired_at=device.paired_at,
                last_seen=device.last_seen,
                connected=path is not None,
                path=cast(LinkPath, path) if path is not None else None,
                projects=projects,
                collections=collections,
            )
        )
    return PhonesOut(
        enabled=row.enabled,
        locked=row.locked,
        running=runtime.running,
        addresses=len(runtime.addresses),
        addresses_known=runtime.addresses_known or not runtime.running,
        firewall=firewall,
        remote_available=bool(relays),
        remote=remote,
        relay_hosts=[urlsplit(u).hostname or "" for u in relays],
        devices=out,
    )


def set_access(session: Session, runtime: PhoneRuntime, switch: Switch, enabled: bool) -> None:
    """Phone access on starts the connector; off stops it and ends every session (MOB-PAIR-01)."""
    row = repo.access(session)
    if row.enabled == enabled:
        return
    row.enabled = enabled
    repo.record_event(
        session, "phone_access_changed", body={"enabled": enabled, "locked": row.locked}
    )
    session.commit()
    switch(enabled)
    runtime.changed()


def set_remote(
    session: Session,
    runtime: PhoneRuntime,
    restart: Restart,
    relays: Sequence[str],
    enabled: bool,
    confirmed: bool,
) -> None:
    """Remote access, the second switch (MOB-CONN-01): off by default, never switched on by AIOS.

    On needs a relay named by the organisation (``remote_unavailable`` otherwise) and the user's
    agreement after the relay was explained (``confirm_needed``). Off never asks. A running
    connector starts again so the link follows the new setting at once (MOB-CONN-02)."""
    row = repo.access(session)
    if enabled and not relays:
        raise AppError("remote_unavailable", 409)
    if enabled and not confirmed:
        raise AppError("confirm_needed", 409)
    if row.remote == enabled:
        return
    row.remote = enabled
    repo.record_event(session, "phone_remote_changed", body={"remote": enabled})
    session.commit()
    if row.enabled:
        restart()
    runtime.changed()


def set_lock(session: Session, runtime: PhoneRuntime, locked: bool) -> None:
    """Lock phone access: every session closes at once, new ones are refused (MOB-AVL-02)."""
    row = repo.access(session)
    if row.locked == locked:
        return
    row.locked = locked
    repo.record_event(
        session, "phone_access_changed", body={"enabled": row.enabled, "locked": locked}
    )
    session.commit()
    if locked:
        runtime.close_window()
    runtime.changed()


def record_firewall(session: Session, state: str) -> None:
    row = repo.access(session)
    row.firewall = state
    repo.record_event(session, "phone_firewall_changed", body={"state": state})
    session.commit()


def firewall_seen(session: Session) -> str | None:
    return repo.access(session).firewall


def open_pairing(session: Session, runtime: PhoneRuntime) -> PairingOut:
    row = repo.access(session)
    if not row.enabled or not runtime.running or runtime.endpoint_id is None:
        raise AppError("phone_access_off", 409)
    if row.locked:
        raise AppError("phone_access_locked", 409)
    if not runtime.addresses:
        raise AppError("no_local_network", 409)
    window = runtime.open_window()
    text = qr_text(
        runtime.endpoint_id, runtime.addresses, window.secret, window.expires_at, runtime.host_name
    )
    repo.record_event(session, "pairing_opened")
    session.commit()
    return PairingOut(state="open", qr=qr_png(text), expires_at=window.expires_at)


def pairing(runtime: PhoneRuntime) -> PairingOut:
    window = runtime.current()
    if window is None:
        return PairingOut(state="closed")
    request = window.request
    if request is None:
        return PairingOut(state="open", expires_at=window.expires_at)
    return PairingOut(
        state="waiting",
        expires_at=window.expires_at,
        request=PairingRequestOut(
            request_id=request.request_id,
            name=request.name,
            platform=request.platform,
            code=request.code,
        ),
    )


def close_pairing(runtime: PhoneRuntime) -> None:
    runtime.close_window()


def _checked_grants(
    session: Session, projects: list[str], collections: list[str]
) -> tuple[list[str], list[str]]:
    known_projects = repo.existing_projects(session, projects)
    known_collections = repo.existing_collections(session, collections)
    if set(projects) - known_projects:
        raise not_found("project")
    if set(collections) - known_collections:
        raise not_found("collection")
    return projects, collections


def approve(
    session: Session,
    runtime: PhoneRuntime,
    request_id: str,
    projects: list[str],
    collections: list[str],
) -> DeviceOut:
    """Approved at the computer, with what was ticked; nothing ticked is allowed (MOB-PAIR-05)."""
    window = runtime.current()
    if window is None or window.request is None or window.request.request_id != request_id:
        raise not_found("pairing_request")
    projects, collections = _checked_grants(session, projects, collections)
    request = window.request
    existing = repo.device(session, request.endpoint_id)
    if existing is not None:  # the same key again: a fresh pairing replaces the old one
        repo.delete_device(session, existing)
    device = Device(id=request.endpoint_id, name=request.name, platform=request.platform)
    repo.add_device(session, device)
    repo.set_grants(session, device.id, projects, collections)
    repo.record_event(
        session,
        "device_paired",
        body={
            "device": _prefix(device.id),
            "platform": device.platform,
            "projects": len(projects),
            "collections": len(collections),
        },
    )
    session.commit()
    runtime.decide(request_id, "approved")
    return DeviceOut(
        id=device.id,
        name=device.name,
        platform=device.platform,
        paired_at=device.paired_at,
        last_seen=None,
        connected=False,
        path=None,
        projects=projects,
        collections=collections,
    )


def reject(session: Session, runtime: PhoneRuntime, request_id: str) -> None:
    if runtime.decide(request_id, "rejected") is None:
        raise not_found("pairing_request")
    repo.record_event(session, "pairing_rejected")
    session.commit()


def set_grants(
    session: Session,
    runtime: PhoneRuntime,
    device_id: str,
    projects: list[str],
    collections: list[str],
) -> None:
    """Withdrawn or given at any time; it holds from the next call (MOB-TPD-06)."""
    if repo.device(session, device_id) is None:
        raise not_found("device")
    projects, collections = _checked_grants(session, projects, collections)
    repo.set_grants(session, device_id, projects, collections)
    repo.record_event(
        session,
        "device_permissions_changed",
        body={
            "device": _prefix(device_id),
            "projects": len(projects),
            "collections": len(collections),
        },
    )
    session.commit()
    runtime.changed()


def remove(session: Session, runtime: PhoneRuntime, device_id: str, by: str = "user") -> None:
    """Remove: the key is deleted and its sessions close; later connections are refused and
    recorded (MOB-DEV-02, VAL-11). ``by`` is "device" for Disconnect this phone (MOB-DEV-03)."""
    device = repo.device(session, device_id)
    if device is None:
        raise not_found("device")
    repo.delete_device(session, device)
    repo.record_event(
        session,
        "device_removed",
        actor="user" if by == "user" else "app",
        body={"device": _prefix(device_id), "by": by},
    )
    session.commit()
    runtime.connected.pop(device_id, None)
    runtime.changed()


def end_session(session: Session, runtime: PhoneRuntime, device_id: str) -> None:
    """Disconnect now: the session ends, the pairing stays (MOB-DEV-02)."""
    if repo.device(session, device_id) is None:
        raise not_found("device")
    runtime.kick(device_id)


# The connector's paths ----------------------------------------------------------------------------


def watch(session_factory: Callable[[], Session], runtime: PhoneRuntime, version: int) -> WatchOut:
    current = runtime.wait_for_change(version) if version == runtime.version else runtime.version
    with session_factory() as session:
        row = repo.access(session)
        peers = [] if row.locked or not row.enabled else repo.device_ids(session)
        locked = row.locked
        enabled = row.enabled
    return WatchOut(
        version=current,
        locked=locked,
        enabled=enabled,
        peers=peers,
        pairing=runtime.current() is not None and not locked,
        kick=runtime.take_kicked(),
    )


def claim(
    session: Session, runtime: PhoneRuntime, endpoint_id: str, secret: str, name: str, platform: str
) -> PairOut:
    if repo.access(session).locked:
        raise AppError("locked", 423)
    try:
        request = runtime.claim(endpoint_id, secret, name, platform)
    except PairingRefused as refused:
        code = str(refused)
        repo.record_event(session, "pairing_refused", actor="app", body={"reason": code})
        session.commit()
        status = 410 if code == "expired" else 403 if code == "bad_secret" else 409
        raise AppError(code, status) from None
    return PairOut(request_id=request.request_id)


def pair_state(runtime: PhoneRuntime, request_id: str) -> PairStateOut:
    request = runtime.wait_decision(request_id)
    if request is None:
        return PairStateOut(state="expired")
    state = request.state
    if state not in ("waiting", "approved", "rejected", "expired"):
        state = "expired"
    return PairStateOut(
        state=state,
        host_name=runtime.host_name if state == "approved" else None,
    )


def session_event(
    session: Session, runtime: PhoneRuntime, endpoint_id: str, event: str, path: str = "local"
) -> None:
    """``path``: how the link reports the connection (MOB-CONN-04). An opened connection, and a
    change of path, is recorded with the path only (B10: device, path; no address)."""
    device = repo.device(session, endpoint_id)
    if event == "refused":  # closed before any request was read (MOB-PAIR-07): recorded
        repo.record_event(
            session, "device_refused", actor="app", body={"device": _prefix(endpoint_id)}
        )
        session.commit()
        return
    if device is None:
        return
    if event == "open" and runtime.connected.get(endpoint_id) != path:
        repo.record_event(
            session,
            "device_connected",
            actor="app",
            body={"device": _prefix(endpoint_id), "path": path},
        )
    runtime.session(endpoint_id, event, path)
    device.last_seen = utcnow()
    session.commit()


# The checks of every phone call (aios_backend.device_api) ----------------------------------------


@dataclass(frozen=True)
class Caller:
    """The phone a call came from, as the link proved it, and what it may use now."""

    device_id: str
    name: str
    projects: frozenset[str]
    collections: frozenset[str]


def caller(session: Session, device_id: str | None) -> Caller:
    """DEV-01: a key that is not paired is refused; so is every call while access is locked.
    With phone access off the answer is "off", never "device": the phone keeps its pairing."""
    if not device_id:
        raise AppError("device", 403)
    row = repo.access(session)
    if not row.enabled:
        raise AppError("off", 403)
    if row.locked:
        raise AppError("locked", 423)
    device = repo.device(session, device_id)
    if device is None:
        repo.record_event(
            session, "device_refused", actor="app", body={"device": _prefix(device_id)}
        )
        session.commit()
        raise AppError("device", 403)
    projects, collections = repo.grants(session, device_id)
    return Caller(device.id, device.name, frozenset(projects), frozenset(collections))


def held_back(session: Session, who: Caller, conversation_ids: list[str]) -> set[str]:
    return repo.held_back(session, conversation_ids, set(who.collections))


def may_open(session: Session, who: Caller, conversation_id: str) -> str:
    """The conversation's project, if this phone may see the conversation; else not_found."""
    project = repo.conversation_project(session, conversation_id)
    if project is None or project not in who.projects:
        raise AppError("not_found", 404)
    if held_back(session, who, [conversation_id]):
        raise AppError("not_found", 404)
    return project


def may_use_project(who: Caller, project_id: str) -> None:
    if project_id not in who.projects:
        raise AppError("not_found", 404)


def remember_request(
    session: Session, who: Caller, request_id: str, conversation_id: str
) -> str | None:
    """DEV-07: None the first time; the conversation id when this identifier already ran."""
    seen = repo.request_seen(session, request_id)
    if seen is not None:
        return seen.conversation_id if seen.device_id == who.device_id else ""
    repo.add_request(
        session,
        DeviceRequest(
            request_id=request_id, device_id=who.device_id, conversation_id=conversation_id
        ),
    )
    session.commit()
    return None


def record_call(session: Session, who: Caller, call: str, result: str) -> None:
    """DEV-09: one content-free activity event per call."""
    repo.record_event(
        session,
        "device_call",
        actor="app",
        body={"device": _prefix(who.device_id), "call": call, "result": result},
    )
    session.commit()
