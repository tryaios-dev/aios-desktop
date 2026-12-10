# AIOS Network security: what only Windows can say, read without administrator rights.
# Run by aios_common/platforms/windows_network.py (run_powershell); program paths come in
# on stdin as JSON, the answer goes out on stdout as JSON. It reads; it changes nothing.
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
# The kind of each network connected now: Windows Firewall uses that kind's setting on it.
try {
  $out.networks = @(Get-NetConnectionProfile | ForEach-Object { [string]$_.NetworkCategory })
} catch { $out.networks_error = Why $_ }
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
