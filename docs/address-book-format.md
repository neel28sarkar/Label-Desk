# Shared address book file format

When the address book is shared through a folder, each Label Desk writes one file there, named

```
YYYY-MM-DD_Label Desk Address Book - <Kind> - <computer>.json
```

where the date is the day that file was first made, `<Kind>` is `Mac`, `Windows`, `Linux` or `Web app`, and
`<computer>` is the computer's name. A computer only ever writes its own file and reads all of them. The folder may
also hold `Label Desk Wi-Fi key - ….txt` (see [SECURITY.md](../SECURITY.md)).

## The file

UTF-8 JSON:

```json
{
 "about": "Label Desk shared address book: one file per computer, written by Label Desk on that computer. …",
 "format": "label-desk-address-book",
 "version": 1,
 "saved": "2026-12-09T10:15:00.000Z",
 "savedBy": "Mac app",
 "fields": ["company", "branch", "name", "address", "city", "pin", "state", "country", "gstin", "phone", "phone2"],
 "addresses": [
  {
   "id": "k3x9q2",
   "company": "Sunrise Traders", "branch": "Park Street", "name": "Ravi Kumar",
   "address": "22 Lake Avenue\nNear City Mall", "city": "Pune", "pin": "411001",
   "state": "Maharashtra", "country": "India", "gstin": "", "phone": "90000 00001", "phone2": "",
   "updated": "2026-12-09T10:14:58.120Z"
  }
 ],
 "deleted": [ { "id": "a1b2c3", "deleted": "2026-12-08T17:02:11.000Z" } ],
 "sender": {
  "company": "Your Business", "branch": "", "name": "", "address": "1 Example Street", "city": "Mumbai",
  "pin": "400001", "state": "Maharashtra", "country": "India", "gstin": "", "phone": "", "phone2": "",
  "updated": "2026-12-09T09:00:00.000Z"
 }
}
```

| Key | Meaning |
|---|---|
| `addresses` | Every address, each with a stable `id` and the time it last changed (`updated`, ISO 8601, UTC). All fields are strings; `address` may hold line breaks. |
| `deleted` | Addresses deleted on some computer, with when. A deletion wins over an older copy of the address and is remembered for 400 days. |
| `sender` | The sender ("From") details and when they last changed, or `null`. |
| `saved`, `savedBy` | When and by which kind of app the file was last written. For information only. |

## How the files are merged

Every app merges its own copy with all the files it finds:

1. For each `id`, the version with the newest `updated` wins.
2. A deletion wins if it is at least as new as the newest version of that address.
3. Two different `id`s with the same company, branch, name, address and pincode are the same address added on two
   computers: the newest is kept and the other is marked deleted.
4. The sender details with the newest `updated` win.

Files that don't follow the per-computer name (an older single shared file, or a copy a sync service made when two
computers saved at once) are merged in and then removed.

## Using the files from your own tools

Read every `*Label Desk Address Book*.json` in the folder and apply the rules above, or simply read the newest file:
each one holds the full merged book as that computer last saw it. To add or change addresses from outside, use
Label Desk's import (Excel, CSV, JSON or XML) rather than writing these files, so the merge stays consistent.
