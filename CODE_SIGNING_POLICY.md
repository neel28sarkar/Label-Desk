# Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org).

## What is signed

The Windows installer (`Label-Desk-Setup-<version>.exe`) attached to each release on
[github.com/neel28sarkar/Label-Desk/releases](https://github.com/neel28sarkar/Label-Desk/releases).

Every signed installer is built by GitHub Actions (`.github/workflows/release.yml`) from the source tagged for that
release in this repository, and nowhere else. Nothing built on a personal computer is signed. Each signing request is
approved by hand before it is signed.

The Mac, Linux, Android and web versions are not covered by this certificate.

## Team

| Role | Who |
| --- | --- |
| Authors (may change the source without further review) | [@neel28sarkar](https://github.com/neel28sarkar) |
| Reviewers (review changes from anyone else before they are merged) | [@neel28sarkar](https://github.com/neel28sarkar) |
| Approvers (approve each signing request) | [@neel28sarkar](https://github.com/neel28sarkar) |

Everyone in these roles uses multi-factor authentication on GitHub and SignPath.

## Privacy

Label Desk does not send information to any other networked system unless the person using it asks it to:

- **Printing** goes only to the label printer the person picks (Bluetooth or USB).
- **Sharing the address book through a folder** writes files only into the folder the person picks.
- **Home Wi-Fi sharing** is off until the person turns it on and approves their network; it then talks only to other
  Label Desk copies on that network, encrypted with a key kept in the shared folder.
- **Microsoft 365 sharing** is off until the person signs in. It then talks only to Microsoft
  (`login.microsoftonline.com`, `graph.microsoft.com`, `*.sharepoint.com`) to keep the address book in the OneDrive or
  SharePoint folder they choose. Microsoft's own privacy statement applies to that:
  [privacy.microsoft.com](https://privacy.microsoft.com/privacystatement).

There is no analytics, tracking, advertising or automatic update check. See [SECURITY.md](SECURITY.md) for more.

## Uninstalling

Windows: **Settings › Apps › Installed apps › Label Desk › Uninstall**. The uninstaller removes the app; your address
book stays in your user folder (and in any shared folder you chose) unless you delete it yourself.
