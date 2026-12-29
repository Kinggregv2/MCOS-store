# Installs the built installer, opens the app like a person would, and removes it again.
$ErrorActionPreference = "Stop"
$setup = Get-ChildItem out\*-setup.exe | Select-Object -First 1
$p = Start-Process $setup.FullName "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG=$env:RUNNER_TEMP\setup.log" -PassThru -Wait
if ($p.ExitCode -ne 0) { Get-Content "$env:RUNNER_TEMP\setup.log"; throw "the installer failed: $($p.ExitCode)" }
$app = "$env:LOCALAPPDATA\Programs\MCOS Store"
if (-not (Test-Path "$app\MCOS Store.exe")) { $app = "$env:ProgramFiles\MCOS Store" }
if ($env:MCOS_SIGN) { & "$PSScriptRoot\try-signature.ps1" $setup.FullName $app }
# the store puts a real app in, finds it, and takes it out
$env:MCOS_STORE_PROGRAM = "$app\MCOS Store.exe"
python tests/e2e_desktop.py
if ($LASTEXITCODE -ne 0) { throw "the store can't install apps" }
schtasks /Query /TN "MCOS Store updates"
if ($LASTEXITCODE -ne 0) { throw "the hourly check isn't set up" }
$p = Start-Process "$app\MCOS Store.exe" -PassThru
$title = ""
for ($i = 0; $i -lt 60 -and -not $title; $i++) { Start-Sleep 1; $p.Refresh(); $title = $p.MainWindowTitle }
Start-Sleep 8
$p.Refresh()
# a look at it, in the log of pull requests (base64 of a .jpg)
if ($env:GITHUB_EVENT_NAME -eq "pull_request") {
  Add-Type -AssemblyName System.Windows.Forms, System.Drawing
  $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
  $bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
  [System.Drawing.Graphics]::FromImage($bmp).CopyFromScreen(0, 0, 0, 0, $bmp.Size)
  $bmp.Save("$env:RUNNER_TEMP\look.jpg", [System.Drawing.Imaging.ImageFormat]::Jpeg)
  "PICTURE " + [Convert]::ToBase64String([IO.File]::ReadAllBytes("$env:RUNNER_TEMP\look.jpg"))
}
if ($p.HasExited) { throw "the app closed by itself: $($p.ExitCode)" }
Write-Host "Window: $($p.MainWindowTitle)"
if ($p.MainWindowTitle -notlike "*MCOS Store*") { throw "the app's window didn't open" }
taskkill /F /T /PID $p.Id
Start-Sleep 2
$p = Start-Process "$app\unins000.exe" "/VERYSILENT /SUPPRESSMSGBOXES" -PassThru -Wait
if ($p.ExitCode -ne 0) { throw "removing it failed" }
if ($env:MCOS_SIGN -and (Get-ChildItem Cert:\LocalMachine\Root | Where-Object Subject -like "CN=MCOS Signing Root*")) {
  throw "removing the store left the MCOS signature in Windows"
}
Write-Host "Installed, opened and removed."
exit 0
