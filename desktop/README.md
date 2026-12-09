# Label Desk desktop apps (Mac, Windows, Linux)

The same Label Desk page as the web app, wrapped with Electron 43.8.3 (the newest Electron that still runs on
32-bit Windows). On top of the web app it talks to the printer through the computer's own Bluetooth and starts
connecting to the remembered printer the moment it opens, has its own "Choose your printer" list, opens PDFs and
images with "Open With", can share the address book through a folder, and quits completely (freeing the printer)
when its window is closed.

- **Mac:** one universal app, native on Apple Silicon and Intel (macOS 12 or later), in a .dmg.
- **Windows:** one installer holding x64, 32-bit x86 and ARM64 builds; it installs the right one (Windows 10/11).
  The Bluetooth library has no ARM64 build for Windows, so on Windows on ARM the app uses the browser engine's
  Bluetooth instead (it works the same, but reconnecting takes a few seconds).
- **Linux (experimental):** AppImages for x64 and ARM64, using the browser engine's Bluetooth (BlueZ).

| File | What it is |
|---|---|
| `main.js`, `preload.js`, `chooser.html` | The wrapper: printer list, "Open With", log file, clean quit, security settings (permissions, navigation, web views), and the shared address book: reads and writes only `…Label Desk Address Book….json` in the folder chosen, for the main window only. |
| `lan.js` | Sending address book changes straight to your other computers on an approved network: finds them (UDP 47820) and sends over HTTP, encrypted and authenticated (AES-256-GCM) with the key in the shared folder. `main.js` runs it only when switched on, and only on networks approved on that computer. |
| `ble-native.js` | Bluetooth through the computer itself (@stoprocent/noble 2.8.0: CoreBluetooth on the Mac, WinRT on Windows): connects straight to the remembered printer by its ID, starting at launch; searches only for the first-time list or as a fallback. |
| `stage.py` | Puts together `stage/`, what goes inside the apps: the wrapper, the page from `../web/` with `../android/native-bridge.js` (the same bridge the Android app uses), and only the Mac and Windows parts of the Bluetooth library. |
| `build-mac.js`, `tools/lipo` | Builds the universal Mac app from `stage/` on any OS, with Electron fuses set (`tools/lipo` stands in for Apple's lipo off a Mac). |
| `tools/make_dmg.py` | Makes the compressed .dmg on any OS. |
| `dmg/` | The installer helper and read-me that go in the .dmg. |
| `afterPack.js`, `package.json` | Windows and Linux installer settings (built from `stage/`), Electron fuses, and the Label Desk icon and name on the .exe. |
| `test/` | Automatic checks, below. |
| `build/` | App icons. |

## Build (Node 22, Python 3)

The release workflow (`.github/workflows/release.yml`) builds everything on GitHub's Mac, Windows and Linux
machines. To build yourself, from the repository folder:

```
python3 build.py
cd desktop && npm ci --ignore-scripts && python3 stage.py

# Mac .dmg (on any OS)
PATH="$PWD/tools:$PATH" node build-mac.js
chmod 755 "dmg/Install Label Desk.command"
rm -rf dmg-stage && mkdir dmg-stage && cp -a "dist-mac/Label Desk-darwin-universal/Label Desk.app" dmg/* dmg-stage/ && ln -s /Applications dmg-stage/Applications
python3 tools/make_dmg.py dmg-stage "dist/Label-Desk-mac-universal.dmg" --name "Label Desk" --icon build/icon.icns

# Windows installer (on Windows; on Linux or a Mac it needs Wine, or see the note below)
npx electron-builder --win

# Linux AppImages
npx electron-builder --linux
```

Without Wine, electron-builder can still make the Windows installer off Windows by reading the uninstaller out of
the installer instead of running it (what it does on recent macOS anyway):
`sed -i 's/if ((0, macosVersion_1.isMacOsCatalina)()) {/if (true) {/' node_modules/app-builder-lib/out/targets/nsis/NsisTarget.js`

The version is the one in `package.json`.

The apps aren't signed with a paid Apple or Microsoft certificate: see the README for getting past the first-time
warning. On a Mac, "Install Label Desk.command" in the .dmg signs the copy it installs for that Mac only.

## Checks (Linux with xvfb)

```
python3 stage.py
cd test
xvfb-run node native.test.js   # 29 checks: the computer's own Bluetooth with a simulated printer and Mac timings
xvfb-run node test.js          # 12 checks: the browser-engine Bluetooth used on Windows on ARM and Linux
xvfb-run node shared.test.js   # 4 checks: the shared address book writes only its own files in the chosen folder
xvfb-run node lan.test.js      # 9 checks: off until approved, changes across in under a second, a wrong key gets nothing
```

`native.test.js` covers the first-time printer list, printing dot-for-dot like the web app, the Mac send-queue
pacing, the packet size and sending speeds, printer replies, reconnecting after the printer drops, reconnecting by
itself when the computer wakes, releasing the printer on quit, being ready to print within one second of opening,
a printer switched on later, the fallback search, and an address label imported from Excel.

The log (`~/Library/Logs/Label Desk/label-desk.log` on the Mac, `%APPDATA%\Label Desk\logs\label-desk.log` on
Windows) has a timing line each time the app opens: `page: Connected in … ms; ready … ms after opening`.
