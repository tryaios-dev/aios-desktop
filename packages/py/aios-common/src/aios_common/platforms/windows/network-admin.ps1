# AIOS Network security, administrator mode (version 2): the one approval, and switching it off.
# Run elevated, once, by aios_common/platforms/windows/network_logs.py after the person approved
# the Windows prompt. It makes only the listed changes, writes down each one with what was there
# before, and "Off" puts back only what that record says AIOS changed (R7). It clears no log.
#
#   On:  auditing of failed sign-ins, if it is off;
#        read access to the Security log for this person (by SID);
#        Windows' built-in Sysmon with AIOS's settings, if Windows has it and no Sysmon runs
#        (one that runs already, such as the company's, is only read, never changed); the
#        settings name this person's Desktop, Documents and Pictures folders, found once here,
#        so file changes there are noted (F9);
#        read access to Sysmon's log for this person.
#   Off: the record, in reverse.
#
# Nothing here runs after it ends: no service, task or driver of AIOS's (R9). The record lives in
# the registry, HKLM\SOFTWARE\AIOS\NetworkSecurity, value "Changes": only administrators can make
# a key there, so no program running as the person can plant or change it. It is read only if
# its owner and access list still say so, and only what AIOS itself writes is accepted in it.
param(
  [Parameter(Mandatory = $true)][ValidateSet('On', 'Off')][string]$Mode,
  # The person who approved, as a SID: the prompt may have been answered with another account's
  # password, and this process then runs as that account, not as the person. A local or domain
  # account (S-1-5-21-...) or a Microsoft Entra ID account (S-1-12-1-...).
  [Parameter(Mandatory = $true)][ValidatePattern('^S-1-(5-21|12-1)-\d+-\d+-\d+-\d+$')][string]$UserSid
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$hklm = [Microsoft.Win32.RegistryKey]::OpenBaseKey(
  [Microsoft.Win32.RegistryHive]::LocalMachine, [Microsoft.Win32.RegistryView]::Registry64)
$keyPath = 'SOFTWARE\AIOS\NetworkSecurity'
$sidPattern = '^S-1-(5-21|12-1)-\d+-\d+-\d+-\d+$'
# A watched folder: a full local path, with nothing Sysmon or a pattern could read as more.
$folderPattern = '^[A-Za-z]:\\[^\x00-\x1f<>"|?*%]{1,240}\z'
$folderKinds = @('desktop', 'documents', 'pictures')
$sysmonConfig = Join-Path $PSScriptRoot 'network-sysmon.xml'
# Auditing of sign-ins ("Logon"), named by its GUID: the same in every language.
$logonAudit = '{0CCE9215-69AE-11D9-BED3-505054503030}'
$sysmonLog = 'Microsoft-Windows-Sysmon/Operational'
$readAce = "(A;;0x1;;;$UserSid)"
# SYSTEM, Administrators, TrustedInstaller: the only ones who may change the record.
$admins = @('S-1-5-18', 'S-1-5-32-544',
  'S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464')
# Any right that changes a key: set value, make or link a subkey, delete, change the access list
# or the owner, and the generic all and write.
$writeRights = [long]0x500D0026

# The key: administrators and Windows change it, everyone may read it. Nothing inherited.
function MakeKey {
  $sec = New-Object System.Security.AccessControl.RegistrySecurity
  $sec.SetAccessRuleProtection($true, $false)
  $sec.SetOwner((New-Object System.Security.Principal.SecurityIdentifier('S-1-5-32-544')))
  foreach ($who in @(
      @('S-1-5-18', 'FullControl'),  # SYSTEM
      @('S-1-5-32-544', 'FullControl'),  # Administrators
      @('S-1-5-32-545', 'ReadKey'))) {  # Users
    $sid = New-Object System.Security.Principal.SecurityIdentifier($who[0])
    $sec.AddAccessRule((New-Object System.Security.AccessControl.RegistryAccessRule(
      $sid, [System.Security.AccessControl.RegistryRights]$who[1], 'ContainerInherit', 'None', 'Allow')))
  }
  $key = $hklm.CreateSubKey($keyPath, [Microsoft.Win32.RegistryKeyPermissionCheck]::ReadWriteSubTree)
  try { $key.SetAccessControl($sec) } finally { $key.Close() }
}

# True only if the key is owned by, and can be changed only by, the ones in $admins.
function AdminOnly($key) {
  $acl = $key.GetAccessControl()
  if ($acl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value -notin $admins) { return $false }
  foreach ($rule in $acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])) {
    if ($rule.AccessControlType -eq 'Allow' -and (([long]$rule.RegistryRights) -band $writeRights) -and
        $rule.IdentityReference.Value -notin $admins) { return $false }
  }
  return $true
}

function Save($r) {
  $r.at = (Get-Date).ToUniversalTime().ToString('o')
  $key = $hklm.OpenSubKey($keyPath, $true)
  try {
    $key.SetValue('Changes', ($r | ConvertTo-Json -Depth 6), [Microsoft.Win32.RegistryValueKind]::String)
  } finally { $key.Close() }
}

# The record, or $null if there is none. A record anyone else could have changed, or one holding
# anything AIOS does not write, is refused: nothing is done with it.
function LoadRecord {
  $key = $hklm.OpenSubKey($keyPath, $false)
  if (-not $key) { return $null }
  try {
    if (-not (AdminOnly $key)) { throw "record" }
    if ($null -eq $key.GetValue('Changes')) { return $null }  # made, nothing changed yet
    if ($key.GetValueKind('Changes') -ne [Microsoft.Win32.RegistryValueKind]::String) { throw "record" }
    $r = [string]$key.GetValue('Changes') | ConvertFrom-Json
  } finally { $key.Close() }
  if (-not $r -or $r.version -ne 1 -or [string]$r.user -notmatch $sidPattern) { throw "record" }
  foreach ($c in @($r.channels)) {
    if ([string]$c -notin @('Security', $sysmonLog)) { throw "record" }
  }
  if ($r.audit -and [string]$r.audit.before -notin @('No Auditing', 'Success')) { throw "record" }
  if ($r.folders) {
    $own = ProfileOf ([string]$r.user)
    foreach ($p in $r.folders.PSObject.Properties) {
      # Outside the person's own folder: not a record AIOS wrote. With that folder gone (the
      # account removed), only the shape is checked, so switching off still works.
      if ($p.Name -notin $folderKinds -or [string]$p.Value -notmatch $folderPattern -or
          ($own -and -not (InProfile ([string]$p.Value) $own))) { throw "record" }
    }
  }
  foreach ($k in @($r.folders_unread)) {
    if ($null -ne $k -and [string]$k -notin $folderKinds) { throw "record" }
  }
  return $r
}

function ChannelAccess($log) {
  $line = (wevtutil gl $log | Select-String -Pattern '^\s*channelAccess:\s*(.+)$')
  if ($LASTEXITCODE -ne 0 -or -not $line) { throw "channel" }
  return $line.Matches[0].Groups[1].Value.Trim()
}

# Read access to a log for this person: one entry added to the log's access list. "Off" takes
# out that entry and nothing else.
function GrantRead($log) {
  $before = ChannelAccess $log
  if ($before.Contains($readAce)) { return $null }  # already readable: nothing changed
  wevtutil sl $log "/ca:$before$readAce" | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "channel" }
  return $log
}

# Where Windows keeps this person's own folder (C:\Users\<name>), from the list only
# administrators can change; $null if it is not there.
function ProfileOf($sid) {
  $list = $hklm.OpenSubKey("SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\$sid", $false)
  if (-not $list) { return $null }
  try { $path = [string]$list.GetValue('ProfileImagePath') } finally { $list.Close() }
  if ($path -notmatch $folderPattern) { return $null }
  return $path.TrimEnd('\')
}

# Whether $path is a folder inside $root, the person's own folder (not that folder itself). The person's own settings
# say where Desktop, Documents and Pictures are, and any program they run can change those, so a
# folder outside their own folder (C:\Users, C:\Windows) is never watched.
function InProfile($path, $root) {
  if (-not $path -or -not $root -or $path -notmatch $folderPattern) { return $false }
  try { $full = [System.IO.Path]::GetFullPath($path).TrimEnd('\') } catch { return $false }
  return $full.StartsWith($root + '\', [System.StringComparison]::OrdinalIgnoreCase) -and
    $full.Length -gt $root.Length + 1
}

# This person's own environment names (%USERPROFILE%, %HOMEDRIVE%, %OneDrive%...), read from
# their settings by SID: this script runs as an administrator, whose own values may differ.
function UserNames {
  $names = @{}
  foreach ($sub in @('Volatile Environment', 'Environment')) {
    $key = [Microsoft.Win32.Registry]::Users.OpenSubKey("$UserSid\$sub", $false)
    if (-not $key) { continue }
    try {
      foreach ($n in $key.GetValueNames()) {
        if (-not $names.ContainsKey($n)) {
          $names[$n] = [string]$key.GetValue($n, $null, 'DoNotExpandEnvironmentNames')
        }
      }
    } finally { $key.Close() }
  }
  $own = ProfileOf $UserSid
  if ($own) { $names['USERPROFILE'] = $own }
  # Names that are the same for everyone on this computer.
  foreach ($n in @('SystemDrive', 'SystemRoot', 'PUBLIC')) {
    if (-not $names.ContainsKey($n)) { $names[$n] = [Environment]::GetEnvironmentVariable($n, 'Machine') }
    if (-not $names[$n]) { $names[$n] = [Environment]::GetEnvironmentVariable($n) }
  }
  return $names
}

# A path with this person's environment names filled in, twice for a name whose value holds
# another; $null when a name is left that has no value.
function Expand($path, $names) {
  for ($i = 0; $i -lt 2; $i++) {
    foreach ($m in [regex]::Matches($path, '%([^%]+)%')) {
      $value = $names[$m.Groups[1].Value]  # a PowerShell hashtable ignores case
      if ($value) { $path = $path.Replace($m.Value, [string]$value) }
    }
  }
  if ($path.Contains('%')) { return $null }
  return $path
}

# This person's Desktop, Documents and Pictures, wherever Windows keeps them inside their own
# folder (OneDrive may have moved them): from their own settings, found by SID. One whose place
# cannot be read, or is outside their own folder, is listed in "unread" and not watched.
function Folders {
  $out = [ordered]@{ found = [ordered]@{}; unread = @() }
  $names = UserNames
  $own = ProfileOf $UserSid
  $shell = [Microsoft.Win32.Registry]::Users.OpenSubKey(
    "$UserSid\Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders", $false)
  try {
    foreach ($pair in @(@('desktop', 'Desktop'), @('documents', 'Personal'), @('pictures', 'My Pictures'))) {
      $path = $null
      if ($shell) {
        $raw = $shell.GetValue($pair[1], $null, 'DoNotExpandEnvironmentNames')
        if ($raw) { $path = Expand ([string]$raw) $names }
      }
      if ($path) { $path = $path.TrimEnd('\') }
      if (InProfile $path $own) { $out.found[$pair[0]] = [System.IO.Path]::GetFullPath($path).TrimEnd('\') }
      else { $out.unread += $pair[0] }
    }
  } finally { if ($shell) { $shell.Close() } }
  return $out
}

# AIOS's Sysmon settings with the watched folders added, written where only administrators can
# change it (a new file in Windows' own Temp folder), for sysmon.exe to read once.
function SysmonConfig($folders) {
  $xml = New-Object System.Xml.XmlDocument
  $xml.PreserveWhitespace = $true
  $xml.Load($sysmonConfig)
  $group = $xml.SelectSingleNode("//RuleGroup[@name='aios-folders']")
  foreach ($event in @('FileCreate', 'FileDeleteDetected')) {
    $node = $group.SelectSingleNode($event)
    foreach ($path in @($folders.Values)) {
      $rule = $xml.CreateElement('TargetFilename')
      $rule.SetAttribute('condition', 'begin with')
      $rule.InnerText = "$path\"
      [void]$node.AppendChild($rule)
    }
  }
  $file = Join-Path $env:SystemRoot "Temp\aios-sysmon-$([guid]::NewGuid().ToString('N')).xml"
  $stream = [System.IO.File]::Open($file, 'CreateNew', 'Write', 'None')
  try { $xml.Save($stream) } finally { $stream.Close() }
  return $file
}

function SysmonService {
  return @(Get-Service -ErrorAction SilentlyContinue | Where-Object { $_.Name -like 'Sysmon*' })
}

# Which settings the Sysmon here runs with: a hash of the rules its driver keeps in the registry.
# "Off" removes Sysmon only while these are still the ones AIOS installed it with, so a Sysmon
# someone set up or changed after AIOS's (a company's) stays.
function SysmonRules {
  $services = 'HKLM:\SYSTEM\CurrentControlSet\Services'
  foreach ($driver in @(Get-ChildItem -LiteralPath $services -ErrorAction SilentlyContinue |
      Where-Object { $_.PSChildName -like 'SysmonDrv*' })) {
    $params = Get-ItemProperty -LiteralPath "$services\$($driver.PSChildName)\Parameters" -ErrorAction SilentlyContinue
    if ($params -and $params.Rules) {
      $hash = [System.Security.Cryptography.SHA256]::Create().ComputeHash([byte[]]$params.Rules)
      return ([BitConverter]::ToString($hash) -replace '-', '')
    }
  }
  return $null
}

function TurnOn {
  if (LoadRecord) { TurnOff }  # a record left from before: start clean
  MakeKey
  $r = [ordered]@{ version = 1; user = $UserSid; audit = $null; channels = @(); folders = [ordered]@{};
                   folders_unread = @();
                   sysmon = [ordered]@{ feature = $false; installed = $false; rules = $null };
                   sources = [ordered]@{} }
  Save $r  # written first, so a failure part-way still leaves what to put back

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

  # The folders to watch for file changes. They go in the record (so the collector reads them)
  # only once AIOS's own Sysmon settings, which name them, are in place.
  $folders = [ordered]@{ found = [ordered]@{}; unread = @($folderKinds) }
  try { $folders = Folders } catch {}
  $r.folders_unread = @($folders.unread)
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
        $config = SysmonConfig $folders.found
        try {
          & $exe -accepteula -i $config | Out-Null
          $installed = $LASTEXITCODE
        } finally { Remove-Item -LiteralPath $config -Force -ErrorAction SilentlyContinue }
        $r.sysmon.rules = SysmonRules
        Save $r
        if ($installed -ne 0) { throw "sysmon" }
        $r.folders = $folders.found
        Save $r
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
  $r = LoadRecord
  if (-not $r) { return }
  $failed = $false
  $ours = $false
  if ($r.sysmon.installed) {
    # Still AIOS's settings (or none, after an install that failed part-way): AIOS's to remove.
    $ours = (SysmonRules) -eq $r.sysmon.rules
    if ($ours) {
      try {
        & (Join-Path $env:SystemRoot 'System32\sysmon.exe') -u | Out-Null
        if ($LASTEXITCODE -ne 0) { $failed = $true }
      } catch { $failed = $true }
    }
  }
  if ($r.sysmon.feature -and ($ours -or (SysmonService).Count -eq 0)) {
    try { Disable-WindowsOptionalFeature -Online -FeatureName Sysmon -NoRestart | Out-Null } catch { $failed = $true }
  }
  # Only AIOS's own entry comes out of a log's access list: nothing is ever added back.
  $ace = "(A;;0x1;;;$($r.user))"
  foreach ($log in @($r.channels)) {
    # Sysmon removed with its log: nothing left to put back.
    if (-not (Get-WinEvent -ListLog $log -ErrorAction SilentlyContinue)) { continue }
    try {
      $now = ChannelAccess $log
      $put = $now.Replace($ace, '')
      if ($put -ne $now) {
        wevtutil sl $log "/ca:$put" | Out-Null
        if ($LASTEXITCODE -ne 0) { $failed = $true }
      }
    } catch { $failed = $true }
  }
  if ($r.audit) {
    try {
      auditpol /set /subcategory:$logonAudit /failure:disable | Out-Null
      if ($LASTEXITCODE -ne 0) { $failed = $true }
    } catch { $failed = $true }
  }
  # Something is still in place: the record stays, so switching off again finishes the job.
  if ($failed) { throw "off" }
  # AIOS's own key, with the record; SOFTWARE\AIOS too if nothing else is in it.
  $hklm.DeleteSubKeyTree($keyPath, $false)
  $parent = $hklm.OpenSubKey('SOFTWARE\AIOS', $false)
  if ($parent) {
    $empty = $parent.SubKeyCount -eq 0 -and $parent.ValueCount -eq 0
    $parent.Close()
    if ($empty) { $hklm.DeleteSubKey('SOFTWARE\AIOS', $false) }
  }
}

# Dot-sourced (by the tests on Windows): only the functions above, nothing is run.
if ($MyInvocation.InvocationName -eq '.') { return }

try {
  if ($Mode -eq 'On') { TurnOn } else { TurnOff }
  exit 0
} catch {
  exit 1
}
