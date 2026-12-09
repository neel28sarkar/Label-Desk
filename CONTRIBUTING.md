# Contributing to Label Desk

Thanks for helping. Label Desk is small on purpose: one page (`label-desk.html`) that runs the same everywhere, plus
thin wrappers for the desktop and Android apps. Please keep it that way.

## Ground rules

- **Local and private.** No servers, accounts, analytics or calls to outside services. Anything new must work
  offline and keep data on the device (or in a folder the user chose).
- **No new runtime dependencies** without a very good reason. Libraries go in `vendor/` with their licence, so the
  app never loads anything from the internet.
- **Keep the Content Security Policy strict.** Don't add `unsafe-eval`, outside script sources or network access.
- **Never commit personal data or keys:** real addresses, phone numbers, GST numbers, signing keys or passwords.
  Use made-up sample data in tests (`.gitignore` already blocks address book files and signing keys).
- **Plain words in the app.** Short, clear sentences; say what happens, not how it's built.
- **Files the app saves** start with the date: `YYYY-MM-DD_…`.

## Working on it

```
python3 build.py                     # builds web/
python3 -m http.server -d web 8000   # open http://localhost:8000 in Chrome or Edge
```

Run the checks before a pull request (see the README), and add a check for what you change. A simulated printer
(`tests/sim.py`) decodes what would be printed, so most printing changes can be checked without hardware.

## Adding a printer

If your printer isn't TSPL or ESC/POS, or needs different Bluetooth settings, open an issue with:
- the printer's make and model, and the name it shows in the Bluetooth list;
- what Settings › Advanced shows in the log when you connect and print;
- whether the maker's own app prints with it.

## Pull requests

- One topic per pull request, with a short description of what changes for people using the app.
- Tests pass, and new behaviour has a check.
- By contributing, you agree that your contribution is licensed under the Apache License 2.0.
