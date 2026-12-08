"""What only Windows can say for the Network security skill, read without administrator rights.

One Windows PowerShell run per check reads, all at once:

* who published each program that has a connection or listens (``Get-AuthenticodeSignature``,
  which also checks the signatures of Windows' own catalog-signed files; a Microsoft Store app's
  file that is not signed itself takes the publisher of its signed package, ``Get-AppxPackage``);
* Windows Firewall for each kind of network, as it is in force (``Get-NetFirewallProfile``,
  the active store, so a company's policy counts), and firewalls of other makers that Windows
  Security reports as on (``root/SecurityCenter2``): with one of those, Windows Firewall is off
  by design;
* shared folders (``Win32_Share``, ordinary folders only, not Windows' own hidden ones), who can
  open each share (``Get-SmbShareAccess``, usually for an administrator only) and who can open
  its files (the folder's permissions).

Program paths go to PowerShell on its input as JSON, never inside the command: a program's name is
chosen by whoever made it. Accounts are matched by their SID, the same in every language.
Nothing is changed, nothing goes online, and nothing read is logged.
"""

import base64
import json
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import psutil

from aios_common.platforms.network import (
    MAX_ACCESS,
    MAX_SHARES,
    MAX_TEXT,
    Access,
    Extras,
    Firewall,
    FirewallKind,
    FirewallProfile,
    NetworkReader,
    Publisher,
    PublisherStatus,
    Reason,
    Rights,
    Share,
    Unchecked,
)

TIMEOUT_S = 60.0
_KINDS: dict[str, FirewallKind] = {"domain": "domain", "private": "private", "public": "public"}
_SIGNATURE: dict[str, PublisherStatus] = {
    "Valid": "named",
    "NotSigned": "none",
    "HashMismatch": "invalid",
    "NotTrusted": "invalid",
    "Incompatible": "invalid",
}
_SHARE_RIGHTS: dict[str, Rights] = {"Full": "full", "Change": "change", "Read": "read"}
# Folder permission bits (FileSystemRights and the generic rights an inherited entry may hold).
_FULL = 0x1F01FF
_GENERIC_ALL = 0x10000000
_GENERIC_WRITE = 0x40000000
_GENERIC_READ = 0x80000000
_WRITE = 0x2 | 0x4 | 0x10000 | 0x40000 | 0x80000  # write, append, delete, change permissions
_READ = 0x1

SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
function Why($e) {
  if ($e.CategoryInfo.Category -eq 'PermissionDenied' -or
      $e.Exception -is [System.UnauthorizedAccessException]) { 'access_denied' } else { 'failed' }
}
function Sid($name) {
  try { return (New-Object System.Security.Principal.NTAccount($name)).Translate(
    [System.Security.Principal.SecurityIdentifier]).Value } catch { return $null }
}
$out = [ordered]@{}
$paths = @()
# Windows PowerShell's ConvertFrom-Json writes a JSON list as one object: piping it on unrolls it.
try {
  $parsed = [Console]::In.ReadToEnd() | ConvertFrom-Json
  $paths = @($parsed | ForEach-Object { [string]$_ })
} catch {}
# A Microsoft Store app's files are signed as one package, not one by one, and Windows checks the
# package's signature when it installs it. A file that is not signed itself takes its package's
# publisher only for a package from the Store or Windows, in the folders Windows keeps them in,
# which a standard user cannot write to. Read once, only when needed.
$store = @{ read = $false; packages = @() }
$kept = @()
try {
  $kept = @((Join-Path $env:ProgramFiles 'WindowsApps'), (Join-Path $env:SystemRoot 'SystemApps') |
    ForEach-Object { $_.TrimEnd('\') + '\' })
} catch {}
function Under($p, $root) { $p.StartsWith($root, [System.StringComparison]::OrdinalIgnoreCase) }
function Package($p) {
  if (-not $store.read) {
    $store.read = $true
    try { $store.packages = @(Get-AppxPackage | Where-Object {
      $_.InstallLocation -and @('Store', 'System') -contains [string]$_.SignatureKind }) } catch {}
  }
  if (-not ($kept | Where-Object { Under $p $_ })) { return $null }
  foreach ($k in $store.packages) {
    if (Under $p (([string]$k.InstallLocation).TrimEnd('\') + '\')) { return $k }
  }
  return $null
}
# The publisher's name as the app shows it; the certificate's name (often a code) if not given.
function PackagePublisher($k) {
  try {
    $name = [string](Get-AppxPackageManifest -Package $k.PackageFullName).Package.Properties.PublisherDisplayName
    if ($name -and -not $name.StartsWith('ms-resource:')) { return $name }
  } catch {}
  if ([string]$k.Publisher -match '(?:^|,)\s*CN=("[^"]+"|[^,]+)') { return $matches[1].Trim().Trim('"') }
  return $null
}
$out.signatures = @(foreach ($p in $paths) {
  try {
    $s = Get-AuthenticodeSignature -LiteralPath $p
    $status = [string]$s.Status
    $signer = $null
    if ($s.SignerCertificate) {
      try { $signer = $s.SignerCertificate.GetNameInfo(
        [System.Security.Cryptography.X509Certificates.X509NameType]::SimpleName, $false) } catch {}
    }
    if ($status -eq 'NotSigned') {
      $k = Package $p
      $name = if ($k) { PackagePublisher $k } else { $null }
      if ($name) {
        $status = 'Valid'
        $signer = $name
      }
    }
    [ordered]@{ path = $p; status = $status; signer = $signer }
  } catch { [ordered]@{ path = $p; status = 'Error'; signer = $null } }
})
try {
  $out.firewall = @(Get-NetFirewallProfile -PolicyStore ActiveStore | ForEach-Object {
    [ordered]@{ name = [string]$_.Name; enabled = [string]$_.Enabled } })
} catch { $out.firewall_error = Why $_ }
try {
  $out.others = @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName FirewallProduct |
    Where-Object { ($_.productState -band 0xF000) -eq 0x1000 } |
    ForEach-Object { [string]$_.displayName })
} catch { $out.others_error = Why $_ }
try {
  $out.shares = @(Get-CimInstance -ClassName Win32_Share | Where-Object { $_.Type -eq 0 } |
    ForEach-Object {
      $item = [ordered]@{ name = [string]$_.Name; path = [string]$_.Path }
      try {
        $item.share = @(Get-SmbShareAccess -Name $_.Name |
          Where-Object { [string]$_.AccessControlType -eq 'Allow' } | ForEach-Object {
            [ordered]@{ who = [string]$_.AccountName; sid = (Sid $_.AccountName);
                        right = [string]$_.AccessRight } })
      } catch { $item.share_error = Why $_ }
      try {
        $acl = Get-Acl -LiteralPath $_.Path
        $item.files = @($acl.Access | Where-Object {
            [string]$_.AccessControlType -eq 'Allow' -and
            -not ($_.PropagationFlags -band [System.Security.AccessControl.PropagationFlags]::InheritOnly)
          } | ForEach-Object {
            $sid = $null
            try { $sid = $_.IdentityReference.Translate(
              [System.Security.Principal.SecurityIdentifier]).Value } catch {}
            [ordered]@{ who = [string]$_.IdentityReference; sid = $sid;
                        rights = [int64]$_.FileSystemRights } })
      } catch { $item.files_error = Why $_ }
      $item
    })
} catch { $out.shares_error = Why $_ }
[Console]::Out.Write(($out | ConvertTo-Json -Depth 6 -Compress))
"""


class WindowsNetworkReader(NetworkReader):
    def services(self) -> dict[int, tuple[str, ...]]:
        """The services each shared host process (svchost.exe) runs, by process id. Reading a
        service's state needs no administrator rights."""
        found: dict[int, list[str]] = {}
        services = getattr(psutil, "win_service_iter", None)
        if services is None:
            return {}
        try:
            for service in services():
                try:
                    pid = service.pid()
                    if pid:
                        found.setdefault(pid, []).append(service.display_name()[:MAX_TEXT])
                except Exception:  # noqa: S112 - one service that cannot be read is left out
                    continue
        except Exception:
            return {}
        return {pid: tuple(sorted(names)) for pid, names in found.items()}

    def extras(self, paths: list[str], stop: threading.Event) -> Extras:
        raw, reason = run_powershell(json.dumps(paths), stop)
        if raw is None:
            return Extras(unchecked=[Unchecked("firewall", reason), Unchecked("sharing", reason)])
        return parse(raw)


def _powershell() -> Path:
    root = os.environ.get("SystemRoot") or "C:\\Windows"
    return Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"


def _environment() -> dict[str, str]:
    """This environment without PSModulePath: one inherited from PowerShell 7 (AIOS started from
    its terminal, or a CI runner) points Windows PowerShell at modules it cannot load, such as
    PowerShell 7's own Get-AuthenticodeSignature. Without it, Windows PowerShell uses its own."""
    return {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}


def run_powershell(stdin: str, stop: threading.Event) -> tuple[dict[str, Any] | None, Reason]:
    """The script's answer, or None and why not. Ended at once when ``stop`` is set."""
    encoded = base64.b64encode(SCRIPT.encode("utf-16-le")).decode("ascii")
    try:
        proc = subprocess.Popen(  # noqa: S603 - a fixed program and a fixed script
            [
                str(_powershell()),
                "-NoProfile",
                "-NonInteractive",
                "-NoLogo",
                "-ExecutionPolicy",
                "Bypass",
                "-EncodedCommand",
                encoded,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=_environment(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        return None, "failed"
    result: list[bytes] = []
    reader = threading.Thread(
        target=lambda: result.append(proc.communicate(stdin.encode("utf-8"))[0]),
        name="aios-network-read",
        daemon=True,
    )
    reader.start()
    deadline = time.monotonic() + TIMEOUT_S
    while reader.is_alive():
        if stop.is_set() or time.monotonic() > deadline:
            proc.kill()
            reader.join(5)
            return None, "failed" if stop.is_set() else "timeout"  # stopped: the check is dropped
        reader.join(0.2)
    try:
        data = json.loads(result[0].decode("utf-8", errors="replace")) if result else None
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict):
        return None, "failed"
    return data, "failed"


def _list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _str(value: Any) -> str | None:
    return value[:MAX_TEXT] if isinstance(value, str) and value else None


def _why(value: Any, admin: bool = False) -> Reason:
    if value == "access_denied":
        return "needs_administrator" if admin else "access_denied"
    return "failed"


def _file_rights(bits: int) -> Rights | None:
    bits &= 0xFFFFFFFF
    if bits & _GENERIC_ALL or bits & _FULL == _FULL:
        return "full"
    if bits & _GENERIC_WRITE or bits & _WRITE:
        return "change"
    if bits & _GENERIC_READ or bits & _READ:
        return "read"
    return None


def _strongest(entries: list[Access]) -> tuple[Access, ...]:
    """One line per account, with the most it may do."""
    order = {"read": 0, "change": 1, "full": 2}
    best: dict[str, Access] = {}
    for a in entries:
        key = a.sid or a.who.lower()
        if key not in best or order[a.rights] > order[best[key].rights]:
            best[key] = a
    return tuple(list(best.values())[:MAX_ACCESS])


def parse(data: dict[str, Any]) -> Extras:
    """The script's JSON as Extras. Anything missing or odd counts as not read."""
    out = Extras()
    for s in _list(data.get("signatures")):
        path = _str(s.get("path")) if isinstance(s, dict) else None
        if path is None:
            continue
        status: PublisherStatus = _SIGNATURE.get(str(s.get("status")), "unknown")
        name = _str(s.get("signer")) if status == "named" else None
        # A valid signature whose signer's name cannot be read is not a named publisher.
        out.publishers[path] = (
            Publisher("unknown") if status == "named" and not name else (Publisher(status, name))
        )

    if "firewall_error" in data or not isinstance(data.get("firewall"), list | dict):
        out.unchecked.append(Unchecked("firewall", _why(data.get("firewall_error"))))
    else:
        profiles: dict[FirewallKind, bool | None] = {}
        for p in _list(data.get("firewall")):
            kind = _KINDS.get(str(p.get("name", "")).lower()) if isinstance(p, dict) else None
            if kind is not None:
                enabled = str(p.get("enabled"))
                profiles[kind] = (
                    True if enabled == "True" else False if enabled == "False" else None
                )
        others: tuple[str, ...] | None = None
        if "others_error" in data:
            out.unchecked.append(
                Unchecked("firewall", _why(data.get("others_error")), "other_firewalls")
            )
        else:
            others = tuple(n for n in (_str(x) for x in _list(data.get("others"))) if n)
        out.firewall = Firewall(
            tuple(FirewallProfile(k, profiles.get(k)) for k in _KINDS.values()),
            others,
        )
        for kind in _KINDS.values():
            if profiles.get(kind) is None:
                out.unchecked.append(Unchecked("firewall", "failed", kind))

    if "shares_error" in data:
        out.unchecked.append(Unchecked("sharing", _why(data.get("shares_error"))))
        return out
    shares = []
    for s in _list(data.get("shares"))[:MAX_SHARES]:
        if not isinstance(s, dict) or _str(s.get("name")) is None:
            continue
        name = _str(s.get("name")) or ""
        share_access: tuple[Access, ...] | None = None
        if "share_error" in s:
            out.unchecked.append(Unchecked("sharing", _why(s.get("share_error"), True), name))
        else:
            share_access = _strongest(
                [
                    Access(_str(a.get("who")) or "", _str(a.get("sid")) or "", right)
                    for a in _list(s.get("share"))
                    if isinstance(a, dict)
                    for right in [_SHARE_RIGHTS.get(str(a.get("right")), "change")]
                ]
            )
        file_access: tuple[Access, ...] | None = None
        if "files_error" in s:
            out.unchecked.append(Unchecked("sharing", _why(s.get("files_error")), name))
        else:
            entries = []
            for a in _list(s.get("files")):
                if not isinstance(a, dict) or not isinstance(a.get("rights"), int):
                    continue
                rights = _file_rights(a["rights"])
                if rights is not None:
                    entries.append(
                        Access(_str(a.get("who")) or "", _str(a.get("sid")) or "", rights)
                    )
            file_access = _strongest(entries)
        shares.append(Share(name, _str(s.get("path")), share_access, file_access))
    out.shares = tuple(shares)
    return out
