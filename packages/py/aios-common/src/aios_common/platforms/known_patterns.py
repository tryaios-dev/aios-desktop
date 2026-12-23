"""Known attack patterns (F10): community rules, turned into fixed checks when AIOS is built.

``tools/sigma/gen_known_patterns.py`` reads the reviewed SigmaHQ rules with pySigma and writes,
for each OS, a file of checks (``windows/known-patterns.json``): each rule's title, author, link
and a tree of plain comparisons. This module compares that tree with one event's fields. Nothing
here runs code from a rule, and nothing is fetched while AIOS runs (R10).

Comparisons follow Sigma: text is compared ignoring case; a field given several values (the site
names a program looked up that gave one address) matches if any value does; a field not read
counts as missing, so a comparison with it is false and its negation true.
"""

import ipaddress
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Literal

# The seven checks agreed for version 2.0, in the order the screen lists them.
PatternGroup = Literal[
    "remote_access",  # a program other than a browser reaches a remote-access tool's servers
    "file_sharing",  # a file-sharing site often used to take data away
    "tor",  # a Tor (.onion) address
    "mining",  # a crypto-mining pool
    "windows_tool",  # one of the OS's own tools that has no reason to go online
    "odd_folder",  # a program running from a folder programs are not installed in connects out
    "remote_desktop",  # a program other than the OS's own opens a Remote Desktop connection
]
GROUPS: tuple[PatternGroup, ...] = (
    "remote_access",
    "file_sharing",
    "tor",
    "mining",
    "windows_tool",
    "odd_folder",
    "remote_desktop",
)
PatternEvent = Literal["contact", "lookup"]
Fields = Mapping[str, str | int | Sequence[str] | None]


@dataclass(frozen=True)
class PatternCheck:
    """One community rule. ``author`` is shown with every finding it makes (DRL 1.1)."""

    rule_id: str
    title: str
    author: str
    level: str | None
    group: PatternGroup
    event: PatternEvent
    url: str
    match: Mapping[str, Any]


@cache
def load(path: Path) -> tuple[PatternCheck, ...]:
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for c in data["checks"]:
        if c["group"] not in GROUPS or c["event"] not in ("contact", "lookup"):
            raise ValueError("unknown check")
        out.append(
            PatternCheck(
                c["rule_id"],
                c["title"],
                c["author"],
                c.get("level"),
                c["group"],
                c["event"],
                c["url"],
                c["match"],
            )
        )
    return tuple(out)


def matches(tree: Mapping[str, Any], fields: Fields) -> bool:
    if "all" in tree:
        return all(matches(t, fields) for t in tree["all"])
    if "any" in tree:
        return any(matches(t, fields) for t in tree["any"])
    if "not" in tree:
        return not matches(tree["not"], fields)
    value = fields.get(tree["field"])
    if tree.get("missing"):
        return value is None or value == ""
    if value is None:
        return False
    values = [value] if isinstance(value, str | int) else list(value)
    return any(_one(tree, v) for v in values)


def _one(tree: Mapping[str, Any], value: str | int) -> bool:
    if "number" in tree:
        try:
            return bool(int(value) == tree["number"])
        except ValueError:
            return False
    if "cidr" in tree:
        try:
            address = ipaddress.ip_address(str(value).split("%", 1)[0])
            return address in ipaddress.ip_network(tree["cidr"])
        except ValueError:
            return False
    text = str(value).casefold()
    for op in ("is", "starts", "ends", "has"):
        if op in tree:
            want = str(tree[op]).casefold()
            if op == "is":
                return text == want
            if op == "starts":
                return text.startswith(want)
            if op == "ends":
                return text.endswith(want)
            return want in text
    return False
