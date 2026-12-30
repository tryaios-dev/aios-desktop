"""Tables only the devices app uses: paired phones, what each may use, request identifiers and
the phone access switches."""

from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, false
from sqlalchemy.orm import Mapped, mapped_column

from db.base import Base, UTCDateTime, utcnow


class Device(Base):
    """A paired phone or tablet, known by the public key it proves on every connection
    (MOB-PAIR-07). No secret of the device is kept: the key is public."""

    __tablename__ = "devices"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # endpoint id, 64 hex
    name: Mapped[str] = mapped_column(String(60))
    platform: Mapped[str] = mapped_column(String(16))  # android | ios
    paired_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_seen: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class DeviceGrant(Base):
    """One project or one collection a device may use (MOB-PAIR-05, MOB-TPD-02): nothing by
    default, nothing by class."""

    __tablename__ = "device_grants"
    __table_args__ = (Index("ix_device_grants_unique", "device_id", "kind", "value", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("devices.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16))  # project | collection
    value: Mapped[str] = mapped_column(String(260))  # project id or collection name


class DeviceRequest(Base):
    """A send's request identifier, kept with the question so it never runs twice (C5)."""

    __tablename__ = "device_requests"

    request_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    device_id: Mapped[str] = mapped_column(String(64), index=True)
    conversation_id: Mapped[str] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PhoneAccess(Base):
    """The switches at the computer (MOB-PAIR-01, MOB-AVL-02, MOB-CONN-01), one row. ``remote``:
    Remote access, off by default and only ever switched on by the user, after the relay is
    explained; it has effect only while the organisation names a relay. ``firewall``: the Windows rule (ADR 0023) as last seen: added,
    declined or None (not asked, or not needed on this system)."""

    __tablename__ = "phone_access"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    remote: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    firewall: Mapped[str | None] = mapped_column(String(16), nullable=True)
