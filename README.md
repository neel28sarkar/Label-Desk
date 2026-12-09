# Label Desk

Print shipping labels, PDFs, pictures and address labels straight to a Bluetooth label printer: no vendor app,
no account, nothing sent anywhere. Runs on Mac, Windows, Linux and Android, and in Chrome or Edge as a web app.

- **Files:** drop in PDFs or pictures (Amazon, Flipkart, Meesho or any courier's label, a whole A4 sheet or just its
  top half). Every page becomes one label, trimmed, turned and scaled to the largest size that fits, with the
  margins you choose. Print many at once.
- **Design:** make your own labels with text, barcodes, QR codes and pictures, and keep them as templates.
- **Addresses:** an address book with your sender details. Pick addresses and print "To" and "From" labels,
  numbered 1 OF 2, 2 OF 2... Bring addresses in from Excel, CSV, JSON, XML or a Tally voucher, and export them.
- **Shared address book (optional):** keep the address book and sender details in a folder that OneDrive, Google
  Drive, Dropbox, iCloud Drive or a network drive keeps in step, and every computer sees the same book.
- **Looks at home:** the Windows 11 design on Windows, the Apple look everywhere else, light and dark.

Label Desk speaks TSPL (most 4 × 6 inch shipping-label printers) and ESC/POS raster. It was made with a Helett
RapidLabel Neo; other TSPL Bluetooth printers should work, and reports are welcome.

## Private by design

- Everything happens on your own computer or phone. There is no server, account, tracking or analytics.
- The page is locked down so it can't send anything off the device: it may only load and connect to its own files.
- Your address book and sender details stay on the device, or in the folder **you** choose to share them through.
- The optional "send straight across the network" feature is off until you switch it on, runs only on networks
  you approve (your home or office, never public Wi-Fi), and is encrypted with a key only your computers have.

See [SECURITY.md](SECURITY.md) for the details and how to report a problem.

## Download and install

Get the newest version from **[Releases](https://github.com/neel28sarkar/Label-Desk/releases)**. Each release lists
the SHA-256 checksum of every file, so you can check your download.

| | File | Runs on |
|---|---|---|
| Mac | `Label-Desk-<version>-mac-universal.dmg` | Apple Silicon and Intel, macOS 12 or later |
| Windows | `Label-Desk-Setup-<version>.exe` | Windows 10 and 11: x64, ARM64 and 32-bit |
| Linux | `Label-Desk-<version>-linux-x64.AppImage` / `-arm64` | Most desktop Linux (experimental) |
| Android | `Label-Desk-<version>.apk` (when included) | Android 7 or later |
| Web app | [neel28sarkar.github.io/Label-Desk](https://neel28sarkar.github.io/Label-Desk/) | Chrome or Edge on a computer or Android |

The apps are open source but **not signed with a paid Apple or Microsoft certificate**, so your computer warns you the
first time. That is expected; here is how to get past it. Only do this for files you downloaded from this project's
Releases page.

### Mac

1. Open the .dmg and double-click **Install Label Desk.command**.
2. If macOS says it "can't be opened because it is from an unidentified developer" or "Apple could not verify":
   - **macOS 15 (Sequoia) or later:** click **Done**, open **System Settings › Privacy & Security**, scroll down to
     the message about "Install Label Desk.command" and click **Open Anyway**, then **Open Anyway** again and enter
     your password.
   - **macOS 14 or earlier:** right-click (or Control-click) **Install Label Desk.command**, choose **Open**, then
     **Open** again.
3. The installer copies Label Desk into Applications, signs that copy for your Mac only (so macOS lets it run), and
   opens it. When macOS asks whether Label Desk may use **Bluetooth**, click **Allow**.

Prefer to drag the app yourself? Drag Label Desk onto Applications, then run this once in Terminal:

```
xattr -cr "/Applications/Label Desk.app" && codesign --force --deep --sign - "/Applications/Label Desk.app"
```

### Windows

1. Run **Label-Desk-Setup-<version>.exe**.
2. If **"Windows protected your PC"** (SmartScreen) appears: click **More info**, then **Run anyway**.
3. If your browser warns about the download, choose **Keep** (in Edge: **…** › **Keep** › **Keep anyway**).
4. Follow the installer. Label Desk opens from the Start menu and the desktop shortcut.

### Linux

Make the AppImage runnable (`chmod +x Label-Desk-*.AppImage`) and open it. Bluetooth goes through the system's
BlueZ; your user needs access to Bluetooth.

### Android

Open the .apk on the phone and allow **Install unknown apps** for the app you opened it from when Android asks.

### Web app

Open the [web app](https://neel28sarkar.github.io/Label-Desk/) in Chrome or Edge and choose **Install** in the
address bar to keep it like an app. It works offline after the first visit. (Safari and Firefox have no Web
Bluetooth, so they can't reach the printer.)

## First start

Label Desk asks two things:

1. **Where to keep your address book and sender details:** on this computer only, or in a folder shared between
   your computers (one that OneDrive, Google Drive, Dropbox, iCloud Drive or a network drive keeps in step).
   You can change this any time on the Addresses tab.
2. **Your sender details,** printed as the "From" on address labels.

Then switch the printer on, press **Connect printer** and pick it once. Label Desk reconnects by itself after that.

## Sharing the address book between computers

Choose the same synced folder on each computer (Addresses › **Share through a folder…**). Each computer writes
its own file there, `YYYY-MM-DD_Label Desk Address Book - <computer>.json`, and reads everyone's, so the sync
service never has to choose between two versions of one file. Changes are merged address by address: the newest
change wins, deletions travel too, and an address added on two computers is kept once. Each app keeps its own
copy, so it works offline and catches up later. The file format is documented in
[docs/address-book-format.md](docs/address-book-format.md), so you can read it from your own tools.

**Faster on your own network:** in the desktop apps, switch on **Also send changes straight to my other computers on
this network** and approve your home or office network once. Changes then reach the other computer in about a second.

## Build it yourself

Everything is plain files: one page (`label-desk.html`), a small Python build script, and thin wrappers for the
desktop and Android apps.

```
python3 build.py                     # makes web/, the web app (Python 3, standard library only)
python3 -m http.server -d web 8000   # try it at http://localhost:8000 in Chrome or Edge
```

Desktop apps (Node 22): see [desktop/README.md](desktop/README.md). Android: see
[android/README.md](android/README.md). Tagging a version (`v1.2.3`) builds every installer on GitHub and publishes
a release with checksums: see [.github/workflows/release.yml](.github/workflows/release.yml).

### Checks

```
pip install playwright openpyxl pillow && python3 -m playwright install chromium
python3 build.py
python3 tests/test_app.py          # printing, offline mode, sharing to the app
python3 tests/test_addresses.py    # the address book, imports and exports
python3 tests/test_settings.py     # settings, branding, From labels
python3 tests/test_shared.py       # the shared address book and first-start setup
```

The desktop apps have their own checks in `desktop/test/` (see [desktop/README.md](desktop/README.md)).

### Project layout

| Path | What it is |
|---|---|
| `label-desk.html` | The whole app: page, styles and code. |
| `build.py` | Builds `web/`: the installable web app, with local copies of the libraries and fonts and a strict content policy. |
| `vendor/` | Bundled libraries and fonts, with their licences. |
| `desktop/` | The Mac, Windows and Linux apps (Electron). |
| `android/` | The Android app (no Gradle needed). |
| `tests/` | Automated checks with a simulated printer. |
| `docs/` | The address book file format and other notes. |

## Contributing

Ideas, printer reports and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

Apache License 2.0: see [LICENSE](LICENSE) and [NOTICE](NOTICE). You may use Label Desk, change it, and build it
into your own setup, including in a business. Bundled libraries and fonts keep their own licences (`vendor/licenses/`).

Printer names are trademarks of their owners. Label Desk is an independent project, not made or endorsed by any
printer maker.
