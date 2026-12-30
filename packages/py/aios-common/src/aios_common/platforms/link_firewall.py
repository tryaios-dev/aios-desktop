"""The firewall rule the phone link needs on this computer (ADR 0023, VAL-09).

``state()``: ``added``, ``needed`` (the system blocks the link until a rule is added) or
``not_needed`` (no rule is needed, or this build runs from source). ``add()`` and ``remove()``
return the new state, or ``declined`` when the person said no to the system's prompt; they never
raise for that. Base: nothing is needed.
"""

from pathlib import Path


class LinkFirewall:
    def __init__(self, program: Path | None) -> None:
        self.program = program

    def state(self) -> str:
        return "not_needed"

    def add(self) -> str:
        return self.state()

    def remove(self) -> str:
        return self.state()
