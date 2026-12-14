# AIOS Network security (version 2): what Windows' own logs say since the last read, read as a
# standard user. Run by aios_common/platforms/windows_network_logs.py; where to start comes in on
# stdin as JSON ({"sign_ins": "<record id>", "activity_log": "<record id>", "max": n, "folders":
# {"documents": "C:\\Users\\...\\Documents", ...}}), the answer goes out on stdout as JSON. It
# reads; it changes nothing, and it reads no account name. A file made or deleted in a watched
# folder comes out as which folder it was, never the file's name.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
function Why($e) {
  if ($e.CategoryInfo.Category -eq 'PermissionDenied' -or
      $e.Exception -is [System.UnauthorizedAccessException]) { 'access_denied' } else { 'failed' }
}
$in = @{}
try { $in = [Console]::In.ReadToEnd() | ConvertFrom-Json } catch {}
$max = 5000
if ($in.max -is [int] -and $in.max -gt 0) { $max = $in.max }
# The watched folders (from administrator mode's record), the longest first, so a folder inside
# another counts as itself.
$folders = @()
if ($in.folders) {
  foreach ($p in $in.folders.PSObject.Properties) {
    if ($p.Name -in @('desktop', 'documents', 'pictures') -and $p.Value -is [string] -and $p.Value) {
      $folders += [pscustomobject]@{ kind = $p.Name; path = $p.Value.TrimEnd('\') + '\' }
    }
  }
}
$folders = @($folders | Sort-Object { $_.path.Length } -Descending)
function FolderOf($path) {
  foreach ($f in $folders) {
    if ($path.StartsWith($f.path, [System.StringComparison]::OrdinalIgnoreCase)) { return $f.kind }
  }
  return $null
}

# Events after the record last read, oldest first; the first time, those of the last day. A log
# cleared since then numbers its records from 1 again: when its newest record is below where AIOS
# read up to, it is read as the first time (the last day), so reading never stops unseen.
function Events($log, $ids, $after) {
  $which = ($ids | ForEach-Object { "EventID=$_" }) -join ' or '
  $since = 'TimeCreated[timediff(@SystemTime) <= 86400000]'
  if ("$after" -match '^\d+$') {
    $newest = @(Get-WinEvent -LogName $log -MaxEvents 1 -ErrorAction SilentlyContinue)
    if ($newest.Count -eq 0 -or $newest[0].RecordId -ge [long]$after) { $since = "EventRecordID > $after" }
  }
  try {
    return @(Get-WinEvent -LogName $log -FilterXPath "*[System[($which) and $since]]" `
      -MaxEvents ($max + 1) -Oldest)
  } catch [System.Exception] {
    if ($_.FullyQualifiedErrorId -like 'NoMatchingEventsFound*') { return @() }
    throw
  }
}
function Fields($e) {
  $x = [xml]$e.ToXml()
  $f = @{}
  foreach ($d in $x.Event.EventData.Data) { $f[[string]$d.Name] = [string]$d.'#text' }
  return $f
}
function Read($name, $log, $ids, $shape) {
  try {
    if (-not (Get-WinEvent -ListLog $log -ErrorAction SilentlyContinue)) {
      $out["${name}_error"] = 'not_on'
      return
    }
    $found = Events $log $ids $in.$name
    $out["${name}_more"] = $found.Count -gt $max
    $found = @($found | Select-Object -First $max)
    $out[$name] = @(foreach ($e in $found) { & $shape $e (Fields $e) })
    $out["${name}_last"] = if ($found.Count) { [string]$found[-1].RecordId } else { [string]$in.$name }
  } catch { $out["${name}_error"] = Why $_ }
}
$out = [ordered]@{}

# Failed sign-ins (4625): how, from where, and whether the name typed is an account here.
# Never the name typed (R11).
Read 'sign_ins' 'Security' @(4625) {
  param($e, $f)
  [ordered]@{ at = $e.TimeCreated.ToUniversalTime().ToString('o'); type = [int]$f.LogonType;
    address = $f.IpAddress; workstation = $f.WorkstationName;
    unknown_account = ([string]$f.SubStatus).ToLower() -eq '0xc0000064' }
}

# Sysmon: a program connected (3, outgoing only) or looked up a name (22); with watched folders,
# it made or overwrote (11) or deleted (26) a file in one of them.
$ids = if ($folders.Count) { @(3, 22, 11, 26) } else { @(3, 22) }
Read 'activity_log' 'Microsoft-Windows-Sysmon/Operational' $ids {
  param($e, $f)
  if ($e.Id -eq 3) {
    if ($f.Initiated -ne 'true') { return }
    [ordered]@{ kind = 'contact'; at = $e.TimeCreated.ToUniversalTime().ToString('o');
      image = $f.Image; address = $f.DestinationIp; port = [int]$f.DestinationPort }
  } elseif ($e.Id -eq 11 -or $e.Id -eq 26) {
    $where = FolderOf ([string]$f.TargetFilename)
    if (-not $where) { return }
    [ordered]@{ kind = 'file'; at = $e.TimeCreated.ToUniversalTime().ToString('o');
      image = $f.Image; folder = $where; change = $(if ($e.Id -eq 26) { 'deleted' } else { 'made' }) }
  } else {
    [ordered]@{ kind = 'lookup'; at = $e.TimeCreated.ToUniversalTime().ToString('o');
      image = $f.Image; name = $f.QueryName; results = $f.QueryResults }
  }
}
[Console]::Out.Write(($out | ConvertTo-Json -Depth 5 -Compress))
