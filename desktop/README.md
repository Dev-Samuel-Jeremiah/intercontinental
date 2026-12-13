# Intercontinental School — desktop app

The Windows, macOS and Linux app. Like the Android app (`mobile/`), it is a window onto the live portal
(`https://intercontinentalschools.com.ng/app/`), so **every change released on the website appears in the
app at once**. A new installer is only needed when this folder changes (icon, window, menus).

| Download | Electron | Runs on |
|---|---|---|
| `Intercontinental-School-Setup-<v>.exe` | current | Windows 10 and 11 (64-bit) |
| `Intercontinental-School-Setup-<v>-Windows7.exe` | 22.3.27 | Windows 7 SP1, 8, 8.1 (and 10/11), 64- and 32-bit in one installer |
| `Intercontinental-School-<v>-macOS.dmg` | current | macOS 12+, Apple silicon and Intel |
| `Intercontinental-School-<v>-macOS-older.dmg` | 22.3.27 | macOS 10.13–11 (Intel) |
| `Intercontinental-School-<v>-Linux-x86_64.AppImage` | current | any 64-bit Linux |
| `Intercontinental-School-<v>-Linux-amd64.deb` | current | Ubuntu, Debian, Mint… |

Electron 22 is the last Electron for Windows 7/8/8.1 and macOS 10.13–11, so `main.js` and `preload.js` must
keep working on it: plain JavaScript that Node 16 understands, and Electron APIs both versions have.

## Try it

    cd desktop && npm ci && npm start

## Build

On Linux (Wine is needed for the Windows installers):

    npm run build:linux
    npm run build:win            # Windows 10/11
    npm run build:win-legacy     # Windows 7/8/8.1 + 32-bit

The Mac installers can only be built on a Mac: GitHub → Actions → **Desktop app** → Run workflow builds all
six on real Windows, Mac and Linux machines (and test-installs the Windows ones). The files are under the
run's Artifacts.

## Publish

    scripts/publish.sh

uploads everything in `dist/` to `/srv/intercontinental/downloads/desktop/<version>/` and updates
`/srv/intercontinental/downloads/desktop.json`, which the home page's **Get the app** section and the
`/download/<kind>/` links read (`mobileapp/desktop.py`). Kinds not in `dist/` keep their current file, so
the Mac files can be published separately.

For a new version: raise `version` in `package.json`, build, publish. Installed apps check
`/app/config/` and offer the new installer; set `DESKTOP_MIN_VERSION` in the server's `.env` to tell older
apps the update is needed.

## Signing (not done yet)

The installers are not code-signed, so the first time:

* **Windows** SmartScreen shows "Windows protected your PC" → *More info* → *Run anyway*.
  A code-signing certificate (set `CSC_LINK`/`CSC_KEY_PASSWORD` when building) removes this.
* **macOS** says the app is from an unidentified developer → right-click the app → *Open* (macOS 15:
  System Settings → Privacy & Security → *Open Anyway*). An Apple Developer ID and notarisation removes this.
