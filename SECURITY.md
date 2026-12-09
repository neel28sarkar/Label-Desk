# Security

Label Desk is built to keep your data on your own devices. This page says what it does to protect you, what it
doesn't do, and how to report a problem.

## Reporting a problem

Please report security problems privately through **GitHub › Security › Report a vulnerability** on this repository
(private vulnerability reporting), not in a public issue. Say what you found, how to reproduce it, and which version
and system you used. You'll get an answer as soon as possible; fixes are released as a new version with a note in
the release.

## What Label Desk does

**No servers, no accounts, no tracking.** Label Desk never contacts a server of its own and collects nothing. The
only things that leave the app are the labels sent to your printer over Bluetooth, files you choose to save, and,
only if you switch them on, the shared address book files in a folder you chose and the encrypted messages to your
own computers described below.

**The page can't send data anywhere.** The web app and every app built from it carry a strict Content Security
Policy: the page may load only its own files, run only its own scripts (checked by hash), and connect only to
itself. Text in a PDF, an address or an imported file can't load outside code or send data off the device.

**Desktop apps (Electron):**
- The page runs sandboxed with context isolation; it can't touch files or the system directly.
- It reaches the system only through a few narrow calls: the printer, and the shared address book. The shared
  address book calls accept requests only from the main window, and read and write only files named
  `…Label Desk Address Book….json` inside the folder you chose (checked by name; no other paths).
- It can't open other web pages inside the app or embed web views, and it gets no browser permissions beyond
  Bluetooth, the clipboard and files you pick yourself. Links to `https://` pages open in your browser.
- Electron fuses are set so the app can't be run as plain Node.js, can't take Node options or debugger arguments
  from outside, and loads only its own packaged code.

**Sending changes across your own network (desktop apps, optional):**
- Off until you switch it on, and then active only on networks you approve on that computer (recognised by your
  router's hardware address). On any other network, such as public Wi-Fi, it doesn't listen at all.
- Every message is encrypted and authenticated with AES-256-GCM, using a random 256-bit key kept in the shared folder
  (`Label Desk Wi-Fi key - ….txt`). Messages without the right key are ignored; old messages (over 10 minutes)
  are refused; incoming data is size-limited.
- Anyone who can read that shared folder has the key. Keep the folder private to you, and don't share the key file.

**Shared address book files** are plain JSON in the folder you choose. Their safety is your sync service's: anyone
with access to that folder can read them. Label Desk merges what it finds there; it never runs it as code and shows
it as plain text.

## What it doesn't do (yet)

- **Installers aren't signed** with paid Apple or Microsoft certificates, so your computer warns you the first time
  (the README says how to continue). To check a download, compare its SHA-256 checksum with the one in the release
  notes: `shasum -a 256 <file>` on a Mac, `Get-FileHash <file>` in Windows PowerShell. Releases are built by GitHub
  Actions from the tagged source, in public, and nowhere else.
- **Data on your device isn't encrypted by Label Desk.** It's in the app's own storage, protected by your account on
  the device like any other app's data. Use your system's disk encryption (FileVault, BitLocker).
- **The Bluetooth link to the printer is not encrypted;** label printers don't support it. Someone within Bluetooth
  range could in principle see what is printed.

## Dependencies

The apps include only the libraries listed in [NOTICE](NOTICE), at pinned versions. The tools that build the
installers have known advisories that don't reach the apps themselves; Dependabot watches all of them.
