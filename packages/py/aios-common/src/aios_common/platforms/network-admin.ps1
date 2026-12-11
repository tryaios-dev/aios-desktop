# AIOS Network security, administrator mode (version 2): the one approval, and switching it off.
# Run elevated, once, by aios_common/platforms/windows_network_logs.py after the person approved
# the Windows prompt. It makes only the listed changes, writes down each one with what was there
# before, and "Off" puts back only what that record says AIOS changed (R7). It clears no log.
#
#   On:  firewall logging of blocked connections, into a folder of AIOS's own;
#        auditing of failed sign-ins, if it is off;
#        read access to the Security log for this person (by SID);
#        Windows' built-in Sysmon with AIOS's settings, if Windows has it and no Sysmon runs
#        (one that runs already, such as the company's, is only read, never changed);
#        read access to Sysmon's log for this person.
#   Off: the record, in reverse.
#
# Nothing here runs after it ends: no service, task or driver of AIOS's (R9). The record lives in
# %ProgramData%\AIOS\network-security\changes.json, which only administrators can change.
param(
  [Parameter(Mandatory = $true)][ValidateSet('On', 'Off')][string]$Mode,
  # The person who approved, as a SID: the prompt may have been answered with another account's
  # password, and this process then runs as that account, not as the person.
  [Parameter(Mandatory = $true)][ValidatePattern('^S-1-5-21-\d+-\d+-\d+-\d+$')][string]$UserSid
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$folder = Join-Path $env:ProgramData 'AIOS\network-security'
$record = Join-Path $folder 'changes.json'
$firewallLog = Join-Path $folder 'firewall.log'
$sysmonConfig = Join-Path $PSScriptRoot 'network-sysmon.xml'
# Auditing of sign-ins ("Logon"), named by its GUID: the same in every language.
$logonAudit = '{0CCE9215-69AE-11D9-BED3-505054503030}'
$sysmonLog = 'Microsoft-Windows-Sysmon/Operational'
$readAce = "(A;;0x1;;;$UserSid)"

function Save($r) {
  $r.at = (Get-Date).ToUniversalTime().ToString('o')
  $tmp = "$record.tmp"
  [IO.File]::WriteAllText($tmp, ($r | ConvertTo-Json -Depth 6), [Text.UTF8Encoding]::new($false))
  Move-Item -LiteralPath $tmp -Destination $record -Force
}

# The folder: administrators and Windows change it, the firewall writes its log in it, and the
# person who approved may read it. Nobody else.
function MakeFolder {
  if (-not (Test-Path -LiteralPath $folder)) { New-Item -ItemType Directory -Path $folder | Out-Null }
  $acl = New-Object System.Security.AccessControl.DirectorySecurity
  $acl.SetAccessRuleProtection($true, $false)
  $inherit = [System.Security.AccessControl.InheritanceFlags]'ContainerInherit, ObjectInherit'
  $none = [System.Security.AccessControl.PropagationFlags]::None
  $allow = [System.Security.AccessControl.AccessControlType]::Allow
  foreach ($who in @(
      @('S-1-5-18', 'FullControl'),  # SYSTEM
      @('S-1-5-32-544', 'FullControl'),  # Administrators
      @('S-1-5-80-3088073201-1464728630-1879813800-1107566885-823218052', 'Modify'),  # NT SERVICE\MpsSvc
      @($UserSid, 'ReadAndExecute'))) {
    $sid = New-Object System.Security.Principal.SecurityIdentifier($who[0])
    $acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule(
      $sid, [System.Security.AccessControl.FileSystemRights]$who[1], $inherit, $none, $allow)))
  }
  Set-Acl -LiteralPath $folder -AclObject $acl
}

function ChannelAccess($log) {
  $line = (wevtutil gl $log | Select-String -Pattern '^\s*channelAccess:\s*(.+)$')
  if ($LASTEXITCODE -ne 0 -or -not $line) { throw "channel" }
  return $line.Matches[0].Groups[1].Value.Trim()
}

# Read access to a log for this person: one entry added to the log's access list, the list
# before kept to put back.
function GrantRead($log) {
  $before = ChannelAccess $log
  if ($before.Contains($readAce)) { return $null }  # already readable: nothing changed
  wevtutil sl $log "/ca:$before$readAce" | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "channel" }
  return [ordered]@{ log = $log; before = $before; after = "$before$readAce" }
}

function SysmonService {
  return @(Get-Service -ErrorAction SilentlyContinue | Where-Object { $_.Name -like 'Sysmon*' })
}

function TurnOn {
  if (Test-Path -LiteralPath $record) { TurnOff }  # a record left from before: start clean
  MakeFolder
  $r = [ordered]@{ version = 1; user = $UserSid; firewall = @(); audit = $null; channels = @();
                   sysmon = [ordered]@{ feature = $false; installed = $false }; sources = [ordered]@{} }
  Save $r  # written first, so a failure part-way still leaves what to put back

  # Firewall logging of blocked connections. A company policy that sets logging wins over the
  # computer's own settings: then it is the company's, and left as it is.
  try {
    $policy = @(Get-NetFirewallProfile -PolicyStore RSOP -ErrorAction SilentlyContinue |
      Where-Object { [string]$_.LogBlocked -ne 'NotConfigured' -or [string]$_.LogFileName -ne 'NotConfigured' })
    if ($policy.Count -gt 0) {
      $r.sources.firewall_log = 'managed'
    } else {
      foreach ($p in @(Get-NetFirewallProfile -PolicyStore PersistentStore)) {
        $r.firewall += [ordered]@{ name = [string]$p.Name; log_blocked = [string]$p.LogBlocked;
          file = [string]$p.LogFileName; size_kb = [int64]$p.LogMaxSizeKilobytes }
        Save $r
        Set-NetFirewallProfile -PolicyStore PersistentStore -Name $p.Name -LogBlocked True `
          -LogFileName $firewallLog -LogMaxSizeKilobytes 4096
      }
      $r.sources.firewall_log = 'ready'
    }
  } catch { $r.sources.firewall_log = 'failed' }
  Save $r

  # Failed sign-ins: audited by default on Windows; switched on only if it is off.
  try {
    $row = @(auditpol /get /subcategory:$logonAudit /r | ConvertFrom-Csv)[0]
    $setting = [string]$row.'Inclusion Setting'
    # Windows writes these words in its own language: a setting it words otherwise is left as
    # it is, never guessed (and so never "put back" wrongly).
    $known = $setting -in @('No Auditing', 'Success', 'Failure', 'Success and Failure')
    if ($known -and $setting -notmatch 'Failure') {
      $r.audit = [ordered]@{ before = $setting }
      Save $r
      auditpol /set /subcategory:$logonAudit /failure:enable | Out-Null
      if ($LASTEXITCODE -ne 0) { throw "audit" }
    }
    $grant = GrantRead 'Security'
    if ($grant) { $r.channels += $grant }
    $r.sources.sign_ins = 'ready'
  } catch { $r.sources.sign_ins = 'failed' }
  Save $r

  # Sysmon. One that runs already (the company's) is read, never changed or removed.
  try {
    if ((SysmonService).Count -eq 0) {
      $feature = Get-WindowsOptionalFeature -Online -FeatureName Sysmon -ErrorAction SilentlyContinue
      if (-not $feature) {
        $r.sources.activity_log = 'not_available'
      } else {
        if ([string]$feature.State -ne 'Enabled') {
          $r.sysmon.feature = $true
          Save $r
          Enable-WindowsOptionalFeature -Online -FeatureName Sysmon -NoRestart | Out-Null
        }
        $exe = Join-Path $env:SystemRoot 'System32\sysmon.exe'
        $r.sysmon.installed = $true
        Save $r
        & $exe -accepteula -i $sysmonConfig | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "sysmon" }
      }
    }
    if (-not $r.sources.Contains('activity_log')) {
      $grant = GrantRead $sysmonLog
      if ($grant) { $r.channels += $grant }
      $r.sources.activity_log = 'ready'
    }
  } catch { $r.sources.activity_log = 'failed' }
  $r.on = $true
  Save $r
}

function TurnOff {
  if (-not (Test-Path -LiteralPath $record)) { return }
  $r = Get-Content -LiteralPath $record -Raw | ConvertFrom-Json
  $failed = $false
  if ($r.sysmon.installed) {
    try { & (Join-Path $env:SystemRoot 'System32\sysmon.exe') -u | Out-Null } catch { $failed = $true }
  }
  if ($r.sysmon.feature) {
    try { Disable-WindowsOptionalFeature -Online -FeatureName Sysmon -NoRestart | Out-Null } catch { $failed = $true }
  }
  # A log's access list goes back only if nobody changed it since; otherwise only AIOS's entry
  # comes out of it.
  foreach ($c in @($r.channels)) {
    try {
      $now = ChannelAccess $c.log
      $put = if ($now -eq $c.after) { $c.before } else { $now.Replace($readAce, '') }
      if ($put -ne $now) { wevtutil sl $c.log "/ca:$put" | Out-Null }
    } catch {}  # Sysmon removed with its log: nothing left to put back
  }
  if ($r.audit) {
    try { auditpol /set /subcategory:$logonAudit /failure:disable | Out-Null } catch { $failed = $true }
  }
  foreach ($p in @($r.firewall)) {
    try {
      Set-NetFirewallProfile -PolicyStore PersistentStore -Name $p.name -LogBlocked $p.log_blocked `
        -LogFileName $p.file -LogMaxSizeKilobytes $p.size_kb
    } catch { $failed = $true }
  }
  if ($failed) { throw "off" }
  # AIOS's own folder, with the firewall log AIOS asked for. No log of Windows' own is touched.
  Remove-Item -LiteralPath $folder -Recurse -Force -ErrorAction SilentlyContinue
}

try {
  if ($Mode -eq 'On') { TurnOn } else { TurnOff }
  exit 0
} catch {
  exit 1
}
