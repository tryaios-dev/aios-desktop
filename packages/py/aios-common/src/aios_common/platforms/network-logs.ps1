# AIOS Network security (version 2): what Windows' own logs say since the last read, read as a
# standard user. Run by aios_common/platforms/windows_network_logs.py; where to start comes in on
# stdin as JSON ({"sign_ins": "<record id>", "sign_ins_at": "<its time>", "activity_log": ...,
# "activity_log_at": ..., "max": n, "folders":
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

function One($log, $filter, [switch]$Oldest) {
  return @(Get-WinEvent -LogName $log -FilterXPath $filter -MaxEvents 1 -Oldest:$Oldest `
    -ErrorAction SilentlyContinue)
}
# When a record was written, as a number that compares exactly.
function Stamp($e) { return [string]$e.TimeCreated.ToUniversalTime().ToFileTimeUtc() }

# Events after the record last read ($after, written at $at) up to $top, the log's newest record
# when this read began, oldest first; the first time, those of the last day. A log cleared since
# then numbers its records from 1 again, so the last day is read again when the record AIOS read
# last is no longer there as it was: the newest record is below it, or the record with its number
# was written at another time (cleared, and filled past it before this read). A log that filled up
# and overwrote records AIOS had not read yet (its oldest record is past where AIOS read up to) is
# read from its oldest, and that is said ("lost").
function Events($name, $log, $ids, $after, $at, $top) {
  $which = ($ids | ForEach-Object { "EventID=$_" }) -join ' or '
  $since = 'TimeCreated[timediff(@SystemTime) <= 86400000]'
  if ("$after" -match '^\d+$') {
    $since = "EventRecordID > $after"
    $oldest = One $log '*' -Oldest
    if ($top.RecordId -lt [long]$after) {
      $since = 'TimeCreated[timediff(@SystemTime) <= 86400000]'  # cleared
    } elseif ($oldest.Count -and $oldest[0].RecordId -gt [long]$after + 1) {
      $out["${name}_lost"] = $true  # overwritten before it was read
    } elseif ("$at" -match '^\d+$') {
      $last = One $log "*[System[EventRecordID=$after]]"
      if ($last.Count -and (Stamp $last[0]) -ne "$at") {
        $since = 'TimeCreated[timediff(@SystemTime) <= 86400000]'  # cleared, and filled past it
      }
    }
  }
  $upTo = "EventRecordID <= $($top.RecordId)"
  try {
    return @(Get-WinEvent -LogName $log -FilterXPath "*[System[($which) and $since and $upTo]]" `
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
    $top = One $log '*'
    if (-not $top.Count) {  # an empty log: nothing to read, the position stays
      $out[$name] = @()
      $out["${name}_last"] = [string]$in.$name
      $out["${name}_at"] = [string]$in."${name}_at"
      return
    }
    $found = Events $name $log $ids $in.$name $in."${name}_at" $top[0]
    $cut = $found.Count -gt $max
    $out["${name}_more"] = $cut
    $found = @($found | Select-Object -First $max)
    $out[$name] = @(foreach ($e in $found) { & $shape $e (Fields $e) })
    # Where the next read starts: the newest record checked, matching or not, so a log with no
    # matching entries for a long time does not fall behind its own oldest record. When the read
    # was cut, the last record kept, so the rest are read next time.
    $next = if ($cut) { $found[-1] } else { $top[0] }
    $out["${name}_last"] = [string]$next.RecordId
    $out["${name}_at"] = Stamp $next
  } catch { $out["${name}_error"] = Why $_ }
}
$out = [ordered]@{}

# Failed sign-ins (4625): how, from where, and whether the name typed is an account here.
# Never the name typed (R11).
Read 'sign_ins' 'Security' @(4625) {
  param($e, $f)
  [ordered]@{ at = $e.TimeCreated.ToUniversalTime().ToString('o'); record = [long]$e.RecordId;
    type = [int]$f.LogonType; address = $f.IpAddress; workstation = $f.WorkstationName;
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
      record = [long]$e.RecordId; image = $f.Image; folder = $where
      change = $(if ($e.Id -eq 26) { 'deleted' } else { 'made' }) }
  } else {
    [ordered]@{ kind = 'lookup'; at = $e.TimeCreated.ToUniversalTime().ToString('o');
      image = $f.Image; name = $f.QueryName; results = $f.QueryResults }
  }
}
[Console]::Out.Write(($out | ConvertTo-Json -Depth 5 -Compress))
