"""Testing mode, from source only: with ``{"offline_cloud": true}`` in this computer's
services/backend/.dev/local.json (``config.offline_cloud``), a linked cloud model answers on this
computer, so masking can be tried with no account, no cost and nothing sent. Linking a chat model
takes any key of the right form and keeps it in memory until the backend stops, never in the key
store. The router, the gateway, masking, the names model and the local model are the real ones.
The installed backend never reads the file."""

from typing import Any

from aios_backend import linked, linked_config
from aios_backend.apps.chat.answers import ModelInfo
from aios_backend.engine.client import Streamed

NOTE = (
    "(Testing mode: nothing left this computer. AIOS puts hidden details back in an answer, so "
    "the shield under this answer shows what the cloud model would have received.) You said: "
)


def stand_ins() -> None:
    """Linking a chat model asks no provider, and its key stays in memory."""
    keys: dict[str, str] = {}
    vars(linked_config).update(  # where linked_config keeps the key store's functions
        get_secret=keys.get, set_secret=keys.__setitem__, delete_secret=lambda n: keys.pop(n, None)
    )
    check, models = linked.check, linked.chat_models

    def offline_check(resource_id: str, key: str, **client: Any) -> str | None:
        return None if resource_id in linked_config.RESOURCES else check(resource_id, key, **client)

    def offline_models(resource_id: str, key: str, **client: Any) -> list[str] | str:
        if resource_id in linked_config.RESOURCES:
            return linked_config.model_ids(resource_id)
        return models(resource_id, key, **client)

    linked.check, linked.chat_models = offline_check, offline_models


class EchoLinked(linked.LinkedResources):
    """A linked chat model that answers here by repeating the question it received, masked."""

    def model(self, provider: str, model_id: str | None) -> ModelInfo | None:
        if provider != self.provider or self._pick(model_id) is None:
            return None
        return ModelInfo(model_id or "offline", 131_072, "testing-mode")

    def answer(self, provider: str, model_id: str, messages: list[dict[str, str]]) -> Streamed:
        out = Streamed()
        out._chunks = iter((NOTE, messages[-1]["content"] if messages else ""))
        return out

    def recheck(self) -> ModelInfo | None:
        return self.model(self.provider, None)
