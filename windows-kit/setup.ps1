# Gets the key ready for the build steps that follow (see action.yml).
$ErrorActionPreference = "Stop"
$folder = "$env:RUNNER_TEMP\mcos-signing"
New-Item -ItemType Directory -Force $folder | Out-Null
$key = $env:KEY
if ($env:GITHUB_EVENT_NAME -eq "pull_request") {
  # Pull requests never see the real key: they try everything with one that's thrown away.
  $env:MCOS_ROOT_PASSWORD = [guid]::NewGuid().ToString()
  $bash = "$env:ProgramFiles\Git\bin\bash.exe"
  & $bash "$PSScriptRoot/../tools/make-signing-key.sh" "$folder\throwaway".Replace("\", "/")
  if ($LASTEXITCODE -ne 0) { throw "making a throwaway key failed" }
  Set-Content "$folder\throwaway\password.txt" $env:MCOS_ROOT_PASSWORD
  $key = Get-Content -Raw "$folder\throwaway\github-secret.txt"
  "MCOS_TEST_ROOT=$folder\throwaway\mcos-signing-root.crt" >> $env:GITHUB_ENV
}
if (-not $key) {
  Write-Host "::warning::There is no MCOS_SIGNING_KEY secret, so this version is not signed."
  exit 0
}
[IO.File]::WriteAllBytes("$folder\key.p12", [Convert]::FromBase64String($key.Trim()))
Copy-Item "$PSScriptRoot\sign.ps1" "$folder\sign.ps1"
"MCOS_SIGN=$folder\sign.ps1" >> $env:GITHUB_ENV
# ($q is a quote and $f the file, in Inno Setup's words)
"MCOS_ISCC=/Smcos=pwsh -NoProfile -File `$q$folder\sign.ps1`$q `$f" >> $env:GITHUB_ENV
