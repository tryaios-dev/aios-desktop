# AIOS phone access: the one inbound firewall rule for the phone link (ADR 0023, VAL-09).
# Run elevated, once, by aios_common/platforms/windows/link_firewall.py after the person approved
# the Windows prompt. AIOS installs per user, so the installer cannot add it.
#
#   Add:    one rule, "AIOS phone link": inbound, UDP, the program connector.exe only, from the
#           local subnet only, all profiles. An older rule of that name is replaced.
#   Remove: that rule, and nothing else.
#
# Nothing here stays running. No port is opened for any other program, and no router is asked to
# open a port (MOB-CONN-02).
param(
  [Parameter(Mandatory = $true)][ValidateSet('Add', 'Remove')][string]$Mode,
  # The installed connector: a full local path ending in \connector.exe.
  [Parameter(Mandatory = $false)][ValidatePattern('^[A-Za-z]:\\[^\x00-\x1f<>"|?*%]{1,240}\\connector\.exe\z')][string]$Program
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$name = 'AIOS phone link'

Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule
if ($Mode -eq 'Remove') { exit 0 }

if (-not $Program -or -not (Test-Path -LiteralPath $Program -PathType Leaf)) { exit 3 }
New-NetFirewallRule -DisplayName $name `
  -Description 'Lets phones paired with AIOS reach it on this network. Added by AIOS with your approval.' `
  -Direction Inbound -Action Allow -Protocol UDP -Program $Program `
  -RemoteAddress LocalSubnet -Profile Any -Enabled True | Out-Null
exit 0
