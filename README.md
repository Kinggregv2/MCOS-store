# MCOS Store

The app store of MC OS. It shows the apps of the
[MCOperatingSystem](https://github.com/MCOperatingSystem) organization on GitHub,
installs them, and updates them when a newer version comes out.

## How an app gets into the store

Every repository of the MCOperatingSystem organization is one app:

| In the store | Comes from |
| --- | --- |
| Name | the repository's name |
| Description | the repository's description (the "About" text) |
| Cover picture | a file named `cover image` in the repository's top folder: `cover image.png`, `.jpg`, `.jpeg` or `.webp` (`cover-image` and `cover_image` work too). Shown 16:9, cropped to the middle. |
| Install / Update | the package in the repository's newest release that fits the computer: `.rpm` on MC OS and Fedora, `.deb` on Debian and Ubuntu, `.pkg.tar.zst` on Arch |

- Put one package of each kind in each release, named the usual way for its kind:
  - Fedora / MC OS: `NAME-VERSION-RELEASE.ARCH.rpm`, e.g. `my-app-1.2.0-1.fc45.x86_64.rpm` (or `noarch`)
  - Debian / Ubuntu: `NAME_VERSION-REVISION_ARCH.deb`, e.g. `my-app_1.2.0-1_amd64.deb` (or `all`)
  - Arch: `NAME-VERSION-REL-ARCH.pkg.tar.zst`, e.g. `my-app-1.2.0-1-x86_64.pkg.tar.zst` (or `any`)

  Use the same NAME in all three. The version decides when the store offers Update.
  A system with no package of its kind in the release shows "Not for this computer".
- A repository without a release shows "Not released yet".
- **Minecraft mods** are left out of the store (the MCOS launcher shows them): a repository
  with the topic `minecraft-mod`, or whose newest release has `.jar` files and no package.
- The topic `mcos-hidden` hides a repository from the store and the launcher.
- Archived repositories are left out.

On MC OS, installed apps are also kept up to date by MC-OS Update.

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
MC OS comes with it.

The store's own icon isn't drawn yet; until it is, KDE's "system-software-install"
icon is used (`data/mcos-store.desktop`).
