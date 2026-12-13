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
| Install / Update | the `.rpm` file of the repository's newest release |

- Put **one** `.rpm` in each release, named the usual rpm way:
  `NAME-VERSION-RELEASE.ARCH.rpm` (for example `my-app-1.2.0-1.fc45.x86_64.rpm`, or
  `noarch`). The version inside it decides when the store offers Update.
- A repository without a release shows "Not released yet".
- **Minecraft mods** are left out of the store (the MCOS launcher shows them): a repository
  with the topic `minecraft-mod`, or whose newest release has `.jar` files and no `.rpm`.
- The topic `mcos-hidden` hides a repository from the store and the launcher.
- Archived repositories are left out.

Installed apps are also kept up to date by MC-OS Update.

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

`.github/workflows/build.yml` tests the store and builds its `.rpm` (MC OS, Fedora)
and an Arch package on every push. Push a tag like `v1.0.0` to publish a release with both.

The Arch package is for trying the store on Arch: it lists the apps, signs in and reports
bugs, but the apps themselves are Fedora `.rpm` packages and install on MC OS / Fedora only.
Install it with `sudo pacman -U mcos-store-*.pkg.tar.zst`.

The store's own icon isn't drawn yet; until it is, KDE's "system-software-install"
icon is used (`data/mcos-store.desktop`).
