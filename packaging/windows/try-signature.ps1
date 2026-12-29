# try-signature.ps1 SETUP APP-FOLDER   Windows doesn't know the MCOS signature, is told about it, and believes it then.
param([string]$Setup, [string]$App)
$ErrorActionPreference = "Stop"
$root = Get-ChildItem "$App\_internal" -Filter mcos-signing-root.crt
if (-not $root) { Write-Host "This store came without the MCOS certificate."; exit 0 }
$files = $Setup, "$App\MCOS Store.exe", "$App\unins000.exe"
function Status($file) { (Get-AuthenticodeSignature $file).Status }
function Store($what) {
  $p = Start-Process "$App\MCOS Store.exe" "--helper trust $what" -PassThru -Wait
  if ($p.ExitCode -ne 0) { throw "trust $what failed: $($p.ExitCode)" }
}
# a silent install, like an update by itself, adds nothing
foreach ($f in $files) {
  $s = Get-AuthenticodeSignature $f
  Write-Host "$f : $($s.Status), $($s.SignerCertificate.Subject), time stamp $($s.TimeStamperCertificate.Subject)"
  if (-not $s.SignerCertificate) { throw "$f isn't signed" }
  if (-not $s.TimeStamperCertificate) { throw "$f has no time stamp" }
  if ($s.Status -eq "Valid") { throw "$f is trusted before anyone said yes" }
}
Store "add"
foreach ($f in $files) { if ((Status $f) -ne "Valid") { throw "$f isn't trusted: $(Status $f)" } }

# it counts for programs and not for websites
$chain = [Security.Cryptography.X509Certificates.X509Chain]::new()
$chain.ChainPolicy.RevocationMode = "NoCheck"
$signer = (Get-AuthenticodeSignature $Setup).SignerCertificate
[void]$chain.ChainPolicy.ApplicationPolicy.Add([Security.Cryptography.Oid]"1.3.6.1.5.5.7.3.3")
if (-not $chain.Build($signer)) { throw "not good for programs: $($chain.ChainStatus.StatusInformation)" }
if ($env:MCOS_TEST_ROOT) {
  # a website's certificate made with the root itself, which only the owner of the root key could do
  $dir = Split-Path $env:MCOS_TEST_ROOT
  $openssl = "$env:ProgramFiles\Git\usr\bin\openssl.exe"
  Set-Content "$dir\web.ext" "extendedKeyUsage=serverAuth`nsubjectAltName=DNS:example.com"
  Set-Content "$dir\web.cnf" "[req]`nprompt=no`ndistinguished_name=dn`n[dn]`nCN=example.com"
  $rootPassword = Get-Content "$dir\password.txt"
  & $openssl req -new -newkey rsa:2048 -nodes -keyout "$dir\web.key" -out "$dir\web.csr" -config "$dir\web.cnf"
  & $openssl x509 -req -in "$dir\web.csr" -CA $env:MCOS_TEST_ROOT -CAkey "$dir\KEEP-SECRET-root.key" -passin "pass:$rootPassword" -set_serial 7 -days 30 -extfile "$dir\web.ext" -out "$dir\web.crt"
  if ($LASTEXITCODE -ne 0) { throw "making the website's certificate failed" }
  $web = [Security.Cryptography.X509Certificates.X509Certificate2]::new("$dir\web.crt")
  $chain = [Security.Cryptography.X509Certificates.X509Chain]::new()
  $chain.ChainPolicy.RevocationMode = "NoCheck"
  [void]$chain.ChainPolicy.ApplicationPolicy.Add([Security.Cryptography.Oid]"1.3.6.1.5.5.7.3.1")
  $good = $chain.Build($web)
  Write-Host "A website's certificate: trusted $good, $($chain.ChainStatus.Status)"
  if ($good) { throw "the MCOS root vouches for websites too" }
}

# a changed file is noticed, and the store doesn't install it
$bad = "$env:RUNNER_TEMP\mcos-command-generator-9.9.9-windows-setup.exe"
$bytes = [IO.File]::ReadAllBytes($Setup)
$bytes[[int]($bytes.Length / 2)] = $bytes[[int]($bytes.Length / 2)] -bxor 255
[IO.File]::WriteAllBytes($bad, $bytes)
python -c "import sys; sys.path.insert(0, 'src'); import mcos_store_desktop as d; sys.exit([d.tampered(p) for p in sys.argv[1:]] != [True, False])" $bad $Setup
if ($LASTEXITCODE -ne 0) { throw "the store doesn't tell a changed file from a good one" }
$p = Start-Process "$App\MCOS Store.exe" "--helper install `"$bad`"" -PassThru -Wait
if ($p.ExitCode -eq 0) { throw "the store installed a changed file" }

# off and on again; removing the store must take it out itself (checked in try.ps1)
Store "remove"
if ((Status $Setup) -eq "Valid") { throw "still trusted after taking it out" }
Store "add"
Write-Host "The MCOS signature works."
