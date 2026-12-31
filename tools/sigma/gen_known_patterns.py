"""Turn the reviewed SigmaHQ rules into Network security's fixed checks (F10, B7, R10; ADR 0021).

    uv run python tools/sigma/gen_known_patterns.py          # write platforms/windows/known-patterns.json
    uv run python tools/sigma/gen_known_patterns.py --check  # fail if it is not current (CI)

The rules in ``tools/sigma/rules/`` are copied unchanged from SigmaHQ/sigma at ``REVISION``
(Detection Rule License 1.1, ``licenses/third-party/SigmaHQ-DRL-1.1.txt``). pySigma (LGPL-2.1)
reads each one and parses its condition here, at build time; it is not shipped. What ships is
``platforms/windows/known-patterns.json`` (in the platform layer: the rules name Windows paths): for each rule its title, author, link and a tree of plain comparisons
(equals, starts with, ends with, contains, a number, an address range, missing), which the backend
compares with Sysmon's events (``aios_common/platforms/known_patterns.py``). A rule cannot run code, and
nothing is fetched while AIOS runs.

A rule is refused here if it compares a field AIOS does not read, or a value shape the checks do
not know (a wildcard in the middle, a regular expression): it would otherwise never match, or
match wrongly, without anyone noticing.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from sigma.conditions import (
    ConditionAND,
    ConditionFieldEqualsValueExpression,
    ConditionNOT,
    ConditionOR,
)
from sigma.rule import SigmaRule
from sigma.types import SigmaCIDRExpression, SigmaNull, SigmaNumber, SigmaString, SpecialChars

ROOT = Path(__file__).resolve().parents[2]
RULES = Path(__file__).with_name("rules")
OUT = ROOT / "packages/py/aios-common/src/aios_common/platforms/windows/known-patterns.json"
REPO = "https://github.com/SigmaHQ/sigma"
REVISION = "97a340da810a1dc0a0f937caf462c912a9923528"  # 2026-12-10

# The seven checks agreed with arbaz07 (2026-12-14), in the order the screen lists them, and the
# rules behind each. Only Sysmon's events 3 (a program connected) and 22 (it looked up a name).
GROUPS: dict[str, list[str]] = {
    # A program other than a browser reaches a remote-access tool's servers.
    "remote_access": ["dns_query_win_remote_access_software_domains_non_browsers"],
    # File-sharing sites often used to take data away.
    "file_sharing": ["dns_query_win_mega_nz", "dns_query_win_anonymfiles_com"],
    "tor": ["dns_query_win_tor_onion_domain_query"],
    "mining": ["net_connection_win_domain_crypto_mining_pools"],
    # Windows tools that have no reason to go online.
    "windows_tool": [
        "net_connection_win_certutil_initiated_connection",
        "net_connection_win_finger",
        "net_connection_win_cmstp_initiated_connection",
        "net_connection_win_imewdbld",
        "net_connection_win_addinutil_initiated",
        "net_connection_win_dialer_initiated_connection",
    ],
    # A program running from a folder programs are not installed in connects out.
    "odd_folder": ["net_connection_win_susp_initiated_uncommon_or_suspicious_locations"],
    # A program other than Windows' own Remote Desktop opens a Remote Desktop connection.
    "remote_desktop": ["net_connection_win_rdp_outbound_over_non_standard_tools"],
}

# What AIOS reads of each event (network-logs.ps1). DestinationHostname: Sysmon leaves it empty
# (its own lookups are off, R3), so it is the names the same program looked up that gave the
# address. Initiated: only connections this computer started are read.
FIELDS = {
    "dns_query": ("lookup", {"Image", "QueryName"}),
    "network_connection": (
        "contact",
        {"Image", "Initiated", "DestinationIp", "DestinationPort", "DestinationHostname"},
    ),
}
# Fields a rule may compare that AIOS does not read: only inside a filter that then never
# applies, so the rule can only say more, never less. Each one named here, with why.
NOT_READ: dict[str, set[str]] = {
    # Its filter for a DNS server (dns.exe answering on port 53 over UDP): Windows Server only.
    "net_connection_win_rdp_outbound_over_non_standard_tools": {"SourcePort", "Protocol"},
}


class Refused(Exception):
    pass


def text(value: SigmaString, where: str) -> dict[str, str]:
    parts = list(value.s)
    star = SpecialChars.WILDCARD_MULTI
    inner = [p for p in parts if p is not star]
    if any(not isinstance(p, str) for p in inner) or len(inner) > 1:
        raise Refused(f"{where}: a value with wildcards inside")
    word = inner[0] if inner else ""
    lead, trail = parts[:1] == [star], parts[-1:] == [star] and len(parts) > 1
    op = "has" if lead and trail else "ends" if lead else "starts" if trail else "is"
    return {op: word}


def node(n: Any, fields: set[str], absent: set[str], where: str) -> dict[str, Any]:
    if isinstance(n, ConditionAND | ConditionOR):
        items = [node(a, fields, absent, where) for a in n.args]
        return {"all" if isinstance(n, ConditionAND) else "any": items}
    if isinstance(n, ConditionNOT):
        return {"not": node(n.args[0], fields, absent, where)}
    if isinstance(n, ConditionFieldEqualsValueExpression):
        if n.field not in fields and n.field not in absent:
            raise Refused(f"{where}: field {n.field} is not read")
        out: dict[str, Any] = {"field": n.field}
        value = n.value
        if isinstance(value, SigmaString):
            out.update(text(value, where))
        elif isinstance(value, SigmaNumber):
            out["number"] = int(value.number)
        elif isinstance(value, SigmaCIDRExpression):
            out["cidr"] = str(value.network)
        elif isinstance(value, SigmaNull):
            out["missing"] = True
        else:
            raise Refused(f"{where}: a {type(value).__name__} value")
        return out
    raise Refused(f"{where}: a {type(n).__name__} in the condition")


def check(name: str, group: str) -> dict[str, Any]:
    path = RULES / f"{name}.yml"
    rule = SigmaRule.from_yaml(path.read_text(encoding="utf-8"))
    category = rule.logsource.category
    if rule.logsource.product != "windows" or category not in FIELDS:
        raise Refused(f"{name}: logsource {rule.logsource}")
    event, fields = FIELDS[category]
    conditions = rule.detection.parsed_condition
    if len(conditions) != 1:
        raise Refused(f"{name}: more than one condition")
    folder = "dns_query" if category == "dns_query" else "network_connection"
    return {
        "rule_id": str(rule.id),
        "title": rule.title,
        "author": rule.author,
        "level": str(rule.level.name).lower() if rule.level else None,
        "group": group,
        "event": event,
        "url": f"{REPO}/blob/{REVISION}/rules/windows/{folder}/{name}.yml",
        "match": node(conditions[0].parse(), fields, NOT_READ.get(name, set()), name),
    }


def build() -> str:
    listed = {name for names in GROUPS.values() for name in names}
    present = {p.stem for p in RULES.glob("*.yml")}
    if listed != present:
        raise Refused(f"rules folder and GROUPS differ: {sorted(listed ^ present)}")
    checks = [check(name, group) for group, names in GROUPS.items() for name in names]
    data = {
        "_comment": "Made by tools/sigma/gen_known_patterns.py from SigmaHQ rules: do not edit.",
        "source": REPO,
        "revision": REVISION,
        "licence": "DRL-1.1",
        "checks": checks,
    }
    return json.dumps(data, indent=1, ensure_ascii=True) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="fail if the file is not current")
    args = parser.parse_args()
    try:
        made = build()
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    if args.check:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != made:
            print(f"{OUT.relative_to(ROOT)} is not current: run {Path(__file__).name}")
            return 1
        return 0
    OUT.write_text(made, encoding="utf-8", newline="\n")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(json.loads(made)['checks'])} checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
