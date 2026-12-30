# MCOS Store

The app store of MC OS. It shows the apps of the
[MCOperatingSystem](https://github.com/MCOperatingSystem) organization on GitHub,
installs them, and updates them when a newer version comes out.

## How an app gets into the store

Every repository of the MCOperatingSystem organization is one app (and so are the two in `OUTSIDE_REPOS` in
`src/mcos_store_catalog.py`, MC-Browser and MCOS Media Writer, which live outside it):

| In the store | Comes from |
| --- | --- |
| Name | the repository's name |
| Description | the repository's description (the "About" text) |
| Cover picture | a file named `cover image` in the repository's top folder: `cover image.png`, `.jpg`, `.jpeg` or `.webp` (`cover-image` and `cover_image` work too). Shown 16:9, cropped to the middle. Without one, the store shows `data/no-cover.png`. |
| Install / Update | the package in the repository's newest release that fits the computer: `.rpm` on MC OS and Fedora, `.deb` on Debian and Ubuntu, `.pkg.tar.zst` on Arch |

- Put one package of each kind (and one per processor, unless it fits all: `x86_64`/`amd64` for
  Intel/AMD, `aarch64`/`arm64` for ARM computers; the store picks its own) in each release, named the usual way for its kind:
  - Fedora / MC OS: `NAME-VERSION-RELEASE.ARCH.rpm`, e.g. `my-app-1.2.0-1.fc45.x86_64.rpm` (or `noarch`)
  - Debian / Ubuntu: `NAME_VERSION-REVISION_ARCH.deb`, e.g. `my-app_1.2.0-1_amd64.deb` (or `all`)
  - Windows: `NAME-VERSION-windows-setup.exe` (Intel and AMD) and `NAME-VERSION-windows-arm64-setup.exe`, made with Inno
    Setup. The name in Windows' list of programs has the same letters as NAME (or is in `mcos_store_desktop.NAMES`).
  - Mac: `NAME-VERSION-mac-apple-silicon-untested.dmg` and `-mac-intel-untested.dmg`, from `mac-kit/`
  - Arch: `NAME-VERSION-REL-ARCH.pkg.tar.zst`, e.g. `my-app-1.2.0-1-x86_64.pkg.tar.zst` (or `any`)

  Use the same NAME in all three. The version decides when the store offers Update.
- **Several apps in one repository** (like Server-Link: an app for your computers and one for
  the home server): put every app's packages in the same release and name them in
  `mcos-store.json`; each becomes its own store entry (own name, description, Install and Update):

  ```json
  {"apps": {"server-link": {"name": "Server Link", "description": "Use a home server"},
            "server-link-server": {"name": "Server Link Server", "description": "Be a home server"}}}
  ```

  Without the file, each package still gets an entry, named after the package.
  A system with no package of its kind in the release shows "Not for this computer".
- **Minecraft mods** are left out of the store (only the MCOS launcher shows them): a repository
  with the topic `minecraft-mod`, whose newest release has `.jar` files and no package, or whose
  code is a mod's.
- A repository without a release isn't shown until its first release (except a listing with `mcos-store.json`).
- The topic `mcos-hidden` hides a repository from the store and the launcher;
  `mcos-store-hidden` hides it from the store only.
- Archived repositories are left out.

### Extensions for MC-Browser and Blender

An extension in a repository's newest release is found by its file name, also next to an app's packages. Its id, name,
description and version come from the file itself (one version in both places, or it isn't listed):

- MC-Browser: `NAME-VERSION.xpi`, **with an MCOS signature** (one without isn't listed). In the repository's release workflow:

  ```yaml
  - uses: Kinggregv2/MCOS-store/extension-kit@main
    with: {files: "dist/*.xpi", key: "${{ secrets.MCOS_SIGNING_KEY }}"}
  ```

- Blender: `ID-VERSION.zip`, as `blender --command extension build` names it (`ID-VERSION-linux_x64.zip` and so on when there is
  one per system).

Install needs no password. MC-Browser adds the extension within seconds, and checks its signature again itself; Blender's own
command puts it in and turns it on. `src/mcos_store_extensions.py` has the details.

### Apps made by someone else (All Rights Reserved)

When an app's maker doesn't allow anyone else to hand out their files, don't upload them.
Make a repository with only:

- the `cover image` and the repository description, as for any app
- a file named `mcos-store.json` in the top folder:

```json
{
  "author": "Their name",
  "link": "https://their.site/download"
}
```

The store then shows **Get it from Their name**, which opens their download page in the
web browser.

If the maker offers direct download links to the packages, add them, and the store
installs the app itself and shows Update when you raise `version`:

```json
{
  "author": "Their name",
  "link": "https://their.site/download",
  "package": "their-app",
  "version": "1.2.0-1",
  "packages": {
    "rpm": "https://their.site/files/their-app-1.2.0-1.x86_64.rpm",
    "deb": "https://their.site/files/their-app_1.2.0-1_amd64.deb",
    "pacman": "https://their.site/files/their-app-1.2.0-1-x86_64.pkg.tar.zst"
  }
}
```

For an app whose GitHub project is outside the organization,
a repository in the organization with a cover, a description and this file is
enough; the store takes the packages from that project's newest release and updates it
like any other app:

```json
{ "releases": "SomeMaker/their-app" }
```

`package` is the package's own name and `version` its own version (as `rpm -q`,
`dpkg -s` or `pacman -Q` would show it). Any of the three links can be left out; a
system without one gets the "Get it from" button. The card says the app comes from the
maker's website.

On MC OS, installed apps are also kept up to date by MC-OS Update.

Pressing Update (or Update all) on an installed app doesn't ask for a password either, on any
system: it goes through `mcos-store-update-helper` (polkit action `org.mcos.store.update`), which only
installs MCOperatingSystem release packages of apps that are already installed. Installing a new app
and removing one still ask.

The system's own password window (polkit) asks. When a computer doesn't open one, the store asks in a
window of its own and uses `sudo` (`src/mcos_store_admin.py`).

"Update apps automatically" (on by default) lets the hourly check (`mcos-store-check.timer`) install
new versions of installed apps by itself, without a password, through `mcos-store-autoupdate`
(polkit action `org.mcos.store.autoupdate`). It takes no arguments and only ever updates apps that
are already installed to their newest release, so it can't install anything new.

## Can Opener

The **Can Opener** button (or dropping a file on the store, or "Open with MCOS Store" in the file
manager) installs any app from its install file and opens it, with no commands:
this computer's own package kind (.rpm / .deb / .pkg.tar.zst, through the helper, which asks for the
password), an AppImage (copied to ~/Applications with an app menu entry) or a Flatpak (.flatpak /
.flatpakref, installed for the user). A package for another system gets a plain explanation.

## Sections

The dropdown in the top right shows All apps, Minecraft, General or Artist. A repository picks its
sections with the topics `mcos-minecraft`, `mcos-general` and `mcos-artist` (any number of them).
Without one, `DEFAULT_CATEGORIES` in `src/mcos_store_catalog.py` decides, and anything else is General.

## Signing in and bug reports

A player can sign in to GitHub in the store (or open GitHub's page to make an account),
and then press **Report a bug** on any app. The report becomes an issue on that app's
repository, with the app's version and the system's version added.

Sign-in uses GitHub's device flow: the store shows a code, GitHub's own sign-in page
opens in the browser, and the player types the code there. The store never sees the
password. It needs a GitHub App, made once by the organization's owner:

1. Organization settings → Developer settings → GitHub Apps → **New GitHub App**.
2. Name: `MCOS Store`. Homepage URL: this repository. Leave Callback URL empty.
3. Tick **Enable Device Flow**. Untick **Expire user authorization tokens**.
   Untick Webhook **Active**.
4. Repository permissions → **Issues: Read and write**. Nothing else.
5. Where can this GitHub App be installed: **Any account**.
6. Create it, then **Install App** on MCOperatingSystem (all repositories) and on the
   account that holds MCOS-store (only that repository), so bug reports about the store
   itself work too.
7. Copy the app's **Client ID** into `CLIENT_ID` in `src/mcos_store_github.py`
   (or `/etc/mcos-store/github-client-id` on one computer).

Until there's a Client ID, the sign-in and bug report buttons are hidden.
Signed-in players can also ask GitHub 5000 questions an hour instead of 60.

## Building

`.github/workflows/build.yml` tests the store and builds it as `.rpm` (MC OS, Fedora),
`.deb` (Debian, Ubuntu) and Arch package on every push. Every merge to `main` publishes
a new release with all three by itself (v0.1.0, then v0.1.1, …). For a bigger version
step, make the release on GitHub's Releases page (for example `v0.2.0`); the build adds
the packages to it, and later merges continue from there.

Install on Arch with `sudo pacman -U mcos-store-*.pkg.tar.zst`, on Debian/Ubuntu with
`sudo apt install ./mcos-store_*.deb`, on Fedora with `sudo dnf install ./mcos-store-*.rpm`.

On Windows 10 and 11, open `mcos-store-*-windows-setup.exe` (`windows-arm64-setup.exe` on a PC with an ARM processor, like
a Snapdragon laptop). The store there installs, updates and removes the apps that have a Windows version.

It can also add the MCOS signature to the ones Windows trusts, when you install it or later in ☰. Windows then shows
"Verified publisher: MCOS" for MCOS apps. It asks first, needs an administrator, counts only for programs, and is taken out
when the store is removed. How the apps are signed: [windows-kit/README.md](windows-kit/README.md).

**The Mac version is not tested:** `mcos-store-*-mac-apple-silicon-untested.dmg`, or `mac-intel` for an Intel Mac. Nobody
has tried it or the apps in it on a real Mac, so parts may not work. The first time, allow it in System Settings >
Privacy & Security.
MC OS comes with it.

The store's own icon isn't drawn yet; until it is, KDE's "system-software-install"
icon is used (`data/mcos-store.desktop`).

## MCOS Updater (Android)

`android/` is a small app for phones that installs and updates the MCOS apps for Android, so
nobody has to download an APK again. Get it once:
<https://github.com/Kinggregv2/MCOS-store/releases/latest/download/mcos-updater.apk>

- It reads the `android` list of the same app list file as the store. An app gets in with a line
  in `ANDROID_APPS` (`src/mcos_store_catalog.py`) and an APK named `NAME-X.Y.Z.apk` in its
  repository's newest release, with versionCode X*1000000 + Y*1000 + Z.
- Each file is checked against GitHub's SHA-256 before it's installed. Android itself refuses an
  update signed with another key, so an app's signing key must never simply be swapped.
- One tap is enough: a download goes on where it stopped (also after leaving the app), and a question
  Android couldn't show comes up when the updater is open again.
- Android asks before the first install or update of an app. On Android 12 and newer the next
  updates need no question and happen by themselves on Wi-Fi while the phone isn't used.
- The updater's own version is `android/version.txt`: raise it when `android/` changes, or phones
  won't get the change.
- `tools/test-android-updater.sh` does all of it on an emulated phone, with real Server Link releases.

## Build from source (Advanced mode)

Advanced mode's **Build from source** builds an app's newest code on the player's computer
and installs it, without waiting for its release. The app's repository says how, in a file
`mcos-build.json` at its top (this repository has one as an example):

```json
{
  "deps": {"pacman": ["cmake"], "rpm": ["cmake", "gcc-c++"], "deb": ["cmake", "g++"]},
  "build": "packaging/mcos-build.sh"
}
```

The store installs `deps` for the system (plus base-devel / rpm-build / dpkg-dev), downloads
the newest code, and runs `build` in its folder as the player, with `MCOS_SYSTEM` (rpm, deb
or pacman), `MCOS_VERSION` (just above the newest release, below the next) and `MCOS_OUT`
(where to put the package). Then it installs the package from `MCOS_OUT`.
