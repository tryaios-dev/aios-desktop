"""Fail if a built iroh library still holds port-mapping or hosted-service code (VAL-13).

    uv run python build/iroh/check.py <file> [<file> ...]

ADR 0023: AIOS never asks a router to open a port (MOB-CONN-02), and the publisher's hosted
services are not used. The patch leaves both out of the build; this check reads the built
library's strings and refuses names that only that code carries. "igd" alone is not refused:
it appears inside unrelated words ("Conf|igd|ropping"). The published packages fail it.
"""

import re
import sys
from pathlib import Path

# Crate paths and module names that only the left-out code carries. The bindings' own error
# text names ``preset_iroh_services`` once; a name in a message is not code, so the hosted
# services are matched by their crate path and module separator only.
REFUSED = (
    b"portmapper",
    b"igd_next",
    b"igd-next",
    b"natpmp",
    b"nat_pmp",
    b"nat-pmp",
    b"iroh_services::",
    b"iroh-services-",
    b"upnp",
)
_STRINGS = re.compile(rb"[\x20-\x7e]{4,}")
# A builder's own folder left in the library (its home folder names the person). build.py
# renames them; this refuses a build where one is left.
_HOME_PATH = re.compile(rb"[A-Za-z]:\\Users\\|[A-Za-z]:/Users/|/home/[^/\s]+/|/Users/[^/\s]+/")


def findings(data: bytes) -> dict[str, int]:
    found: dict[str, int] = {}
    for match in _STRINGS.finditer(data):
        text = match.group()
        for word in REFUSED:
            if word in text:
                found[word.decode()] = found.get(word.decode(), 0) + 1
        if _HOME_PATH.search(text):
            found["a builder's home folder"] = found.get("a builder's home folder", 0) + 1
    return found


def main(paths: list[str]) -> int:
    if not paths:
        print("usage: check.py <library or wheel contents> ...")
        return 2
    failed = False
    for name in paths:
        found = findings(Path(name).read_bytes())
        if found:
            failed = True
            print(f"{name}: refused code present: {found}")
        else:
            print(f"{name}: clean")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
