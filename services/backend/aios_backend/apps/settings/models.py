"""Tables only settings uses.

``settings`` holds one row (id 1): the user's choices and the results of the update and
catalogue checks. Chat and projects read ``default_model_id`` through ``db.lookups`` (apps do not
import each other).

After changing a table: `uv run aios-backend makemigrations -m "..."` and review the file.
"""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from db.base import Base, Timestamps, UTCDateTime

SINGLE_ROW = 1


class UserSettings(Timestamps, Base):
    __tablename__ = "settings"
    __table_args__ = (CheckConstraint("id = 1", name="single_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=SINGLE_ROW)
    update_check: Mapped[bool] = mapped_column(Boolean, default=True)
    catalogue_check: Mapped[bool] = mapped_column(Boolean, default=True)
    safe_mode_cpu: Mapped[bool] = mapped_column(Boolean, default=False)
    # Web search for the whole app (R1). On: each conversation still starts with Search the web
    # off. Off: it cannot be switched on anywhere and no search service is contacted.
    allow_web_search: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    default_model_id: Mapped[str | None] = mapped_column(String(100))
    # Voice: the languages the person speaks, main first, as Whisper codes joined by commas
    # ("it,en"). Null until chosen: the window then suggests the computer's languages.
    voice_languages: Mapped[str | None] = mapped_column(String(32))
    # Prompt masking: the categories the person switched off, joined by commas ("EMAIL,PHONE").
    # Null: every category is masked (the default). Passwords and secrets cannot be switched off.
    masking_off: Mapped[str | None] = mapped_column(String(300))
    # Prompt masking, layer D: ask the local model for health details before a message goes to a
    # linked model. "off", "restricted" (Restricted projects only) or "all". Null: "restricted".
    masking_health_check: Mapped[str | None] = mapped_column(String(16))
    # My secure knowledge used automatically (whole-library spec R12): one switch for the whole
    # app. Off: no question uses documents unless they are chosen. Chosen files still work.
    knowledge_auto: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    # Results of the checks. Null until a check has run.
    last_update_check: Mapped[datetime | None] = mapped_column(UTCDateTime)
    update_available_version: Mapped[str | None] = mapped_column(String(32))
    update_available_size: Mapped[int | None] = mapped_column(BigInteger)
    last_catalogue_check: Mapped[datetime | None] = mapped_column(UTCDateTime)
    catalogue_version: Mapped[str | None] = mapped_column(String(32))
