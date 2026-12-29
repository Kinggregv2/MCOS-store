# sign.ps1 FILE-OR-FOLDER...   Signs the file, or the .exe files right in the folder (the app's own programs).
$ErrorActionPreference = "Stop"
$tool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" |
  Sort-Object { [version]$_.Directory.Parent.Name } | Select-Object -Last 1
if (-not $tool) { throw "signtool.exe is not on this computer" }
$files = foreach ($a in $args) {
  if (Test-Path -PathType Container $a) { (Get-ChildItem $a -Filter *.exe).FullName } else { $a }
}
# The time stamp keeps a signature good after the key has run out. A server that doesn't answer is
# tried again, then the next one.
$servers = "http://timestamp.digicert.com", "http://timestamp.sectigo.com", "http://timestamp.acs.microsoft.com"
foreach ($file in $files) {
  (Get-Item $file).IsReadOnly = $false  # (jpackage's programs are)
  $done = $false
  for ($try = 0; $try -lt 9 -and -not $done; $try++) {
    if ($try) { Start-Sleep -Seconds (2 * $try) }
    & $tool.FullName sign /q /f "$PSScriptRoot\key.p12" /fd sha256 /tr $servers[$try % 3] /td sha256 /d "MCOS" $file
    $done = $LASTEXITCODE -eq 0
  }
  if (-not $done) { throw "couldn't sign $file" }
  Write-Host "Signed $file"
}
exit 0
