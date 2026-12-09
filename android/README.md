# Label Desk for Android

The same Label Desk page, packed inside an Android app that does the Bluetooth part itself (Android's WebView has
no Web Bluetooth). It starts connecting to the remembered printer as the app opens, opens PDFs and images shared
from other apps, saves the address book's Excel files through Android's own save screen, and works offline. There's
no native code, so the one .apk runs natively on ARM and x86 phones and tablets (Android 7 or later).

| File | What it is |
|---|---|
| `src/.../MainActivity.java` | The app: shows the page, Bluetooth (connect at launch, bigger packets, ordered writes, printer replies), printer list, files in and out. |
| `native-bridge.js` | Gives the page the same `navigator.bluetooth` it uses in Chrome, carried out by the app. The desktop apps use this same file. |
| `AndroidManifest.xml`, `res/` | App settings, version, permissions and icon. |
| `build_apk.py` | Builds and signs the .apk without Android Studio or Gradle. |
| `test_android.py` | Optional checks of the page as packed in the app, with a simulated Android Bluetooth layer. |

## Build (Ubuntu/Debian, JDK 17+)

```
sudo apt install android-sdk-platform-23 aapt dalvik-exchange zipalign apksigner
python3 build.py
python3 android/build_apk.py --out "Label-Desk.apk"
```

The first build makes a signing key, `android/labeldesk.jks` with its password in `labeldesk.jks.password`.
**Keep both safe and never commit them** (they're in `.gitignore`): Android only installs updates signed with the
same key. The release workflow signs with the key in the repository secrets `LABELDESK_KEYSTORE_B64` (the .jks,
base64-encoded) and `LABELDESK_KEYSTORE_PASSWORD`; without them it skips the Android build.

Raise `versionCode` (and `versionName`) in `AndroidManifest.xml` for each new version, or Android won't update it.
