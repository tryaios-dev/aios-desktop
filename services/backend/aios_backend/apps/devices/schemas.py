"""Request and response bodies of the devices app (Phones and tablets page, connector paths)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ENDPOINT = r"^[0-9a-f]{64}$"
Firewall = Literal["added", "declined", "needed", "not_needed"]
# How a phone is connected (MOB-CONN-04): on this network, direct over the internet, or through
# the organisation's relay. The link library reports it; "local" is the only one without remote.
LinkPath = Literal["local", "direct", "relay"]


class DeviceOut(BaseModel):
    id: str
    name: str
    platform: str
    paired_at: datetime
    last_seen: datetime | None
    connected: bool
    path: LinkPath | None  # how it is connected now (MOB-CONN-04)
    projects: list[str]
    collections: list[str]


class PhonesOut(BaseModel):
    enabled: bool
    locked: bool
    running: bool  # the connector is up and reachable on this network
    addresses: int  # on-link addresses the connector found; 0 = not on a network
    # False while the phone link has just started and not yet reported its addresses: the page
    # says it is starting, not that the computer is off the network.
    addresses_known: bool = True
    firewall: Firewall
    # Remote access (MOB-CONN-01): available only while the organisation names a relay
    # (operator.json, MOB-RLY-02); ``remote`` is the switch, off until the user turns it on.
    remote_available: bool = False
    remote: bool = False
    relay_hosts: list[str] = Field(default_factory=list)  # the relays' host names, for the page
    devices: list[DeviceOut]


class ChangesOut(BaseModel):
    """How many times phones changed a conversation since AIOS started. The window reloads its
    lists when the number moves; it carries no content and no ids."""

    chats: int


class AccessIn(BaseModel):
    enabled: bool


class LockIn(BaseModel):
    locked: bool


class RemoteIn(BaseModel):
    """Remote access on needs ``confirmed``: the window sets it only after the relay was
    explained and the user agreed (MOB-CONN-01). Off never asks."""

    enabled: bool
    confirmed: bool = False


class PairingRequestOut(BaseModel):
    request_id: str
    name: str
    platform: str
    code: str


class PairingOut(BaseModel):
    state: Literal["closed", "open", "waiting"]
    qr: str | None = None  # PNG data URL; the secret is never sent as text
    expires_at: int | None = None
    request: PairingRequestOut | None = None


class GrantsIn(BaseModel):
    projects: list[str] = Field(default_factory=list, max_length=500)
    collections: list[str] = Field(default_factory=list, max_length=500)


# Connector paths (/connector/v1, connector token only) ------------------------------------------


class WatchOut(BaseModel):
    version: int
    locked: bool
    peers: list[str]
    pairing: bool
    kick: list[str]
    # The phone access switch: off is not "removed", so the connector says "off" (optional).
    enabled: bool = True


class AddressesIn(BaseModel):
    addresses: list[str] = Field(default_factory=list, max_length=32)
    # With remote access on: the relay the connector is reachable at now (IPC-83).
    home_relay: str | None = Field(default=None, max_length=300)


class PairIn(BaseModel):
    endpoint_id: str = Field(pattern=ENDPOINT)
    secret: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=60)
    platform: Literal["android", "ios"]


class PairOut(BaseModel):
    request_id: str


class PairStateOut(BaseModel):
    state: Literal["waiting", "approved", "rejected", "expired"]
    host_name: str | None = None


class SessionIn(BaseModel):
    endpoint_id: str = Field(pattern=ENDPOINT)
    event: Literal["open", "close", "refused"]
    path: LinkPath = "local"
