# Mac kit

Builds an MCOS app for Mac (Apple silicon and Intel) from the PyInstaller spec of its Windows version.
A job in the app's workflow, on `macos-15` and `macos-15-intel`:

```yaml
- uses: Kinggregv2/MCOS-store/mac-kit@main
  with: {name: Texture Pack Merger, slug: texture-pack-merger, version: 1.2.3, pip: PyQt6}
```

It opens the app once on GitHub's Mac and makes `out/SLUG-VERSION-mac-CHIP-untested.dmg`.

**Nothing is tested on a real Mac.** The file's name, the note inside the .dmg, the app's first
start and the release notes all say so. Keep it that way until somebody does test them.

The apps aren't signed with an Apple developer account, so macOS asks to allow them in
System Settings > Privacy & Security the first time.
