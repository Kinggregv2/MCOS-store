# Signing the MCOS apps for Windows

Every MCOS app's Windows installer gets the same MCOS signature. On a PC where the MCOS Store was allowed
to add it, Windows shows "Verified publisher: MCOS" for them.

What it does not do: it doesn't change SmartScreen ("Windows protected your PC", for files downloaded with a
browser) or Smart App Control. Those only listen to companies in Microsoft's own list, and nothing here turns
them off. Apps installed by the store don't get the SmartScreen window, because it's only for browser downloads.

## The key (once)

1. `bash tools/make-signing-key.sh` on your own computer makes the files and says what each one is for.
2. The public `mcos-signing-root.crt` goes into this repository as `data/mcos-signing-root.crt`.
3. The text in `github-secret.txt` goes into the secret `MCOS_SIGNING_KEY`: once for the whole
   organization MCOperatingSystem, and once for this repository, which isn't in it.

## In an app's repository

In the workflow, before `packaging/windows/build.ps1`:

```yaml
- uses: Kinggregv2/MCOS-store/windows-kit@main
  with:
    key: ${{ github.event_name != 'pull_request' && secrets.MCOS_SIGNING_KEY || '' }}
```

In `build.ps1`, once the programs are made, and where Inno Setup starts:

```powershell
if ($env:MCOS_SIGN) { & $env:MCOS_SIGN "dist\APP NAME" }
$sign = if ($env:MCOS_ISCC) { @("/DSign", $env:MCOS_ISCC) } else { @() }
& $iscc @sign ...
```

In `app.iss`, under `[Setup]` (this signs the uninstaller too):

```
#ifdef Sign
SignTool=mcos
#endif
```

Without the secret the app is built like before, unsigned.
