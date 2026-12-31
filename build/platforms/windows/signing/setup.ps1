# Installs what sign.ps1 needs on a GitHub-hosted Windows runner (release builds only):
# the Azure Artifact Signing dlib (NuGet) and signtool from the Windows SDK. Writes their paths
# to $env:GITHUB_ENV as AIOS_SIGN_DLIB and AIOS_SIGNTOOL. Prints only file paths.
$ErrorActionPreference = "Stop"
nuget install Microsoft.Trusted.Signing.Client -OutputDirectory "$env:RUNNER_TEMP\signing" -NonInteractive | Out-Null
$dlib = Get-ChildItem "$env:RUNNER_TEMP\signing" -Recurse -Filter Azure.CodeSigning.Dlib.dll | Where-Object { $_.FullName -match '\\x64\\' } | Select-Object -First 1
$signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin" -Recurse -Filter signtool.exe | Where-Object { $_.FullName -match '\\x64\\' } | Sort-Object FullName -Descending | Select-Object -First 1
if (-not $dlib -or -not $signtool) { throw "signing tools not found" }
"AIOS_SIGN_DLIB=$($dlib.FullName)" >> $env:GITHUB_ENV
"AIOS_SIGNTOOL=$($signtool.FullName)" >> $env:GITHUB_ENV
