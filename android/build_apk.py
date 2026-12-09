#!/usr/bin/env python3
"""Build Label Desk for Android (.apk) from the web app in web/.

    python3 build_apk.py --web ../web --out "Label Desk for Android.apk"

Needs a JDK (javac, keytool) and the Ubuntu/Debian packages android-sdk-platform-23, aapt, dalvik-exchange,
zipalign and apksigner (no Gradle or Android Studio). The app has no native code, so the one .apk runs natively
on ARM and x86 phones and tablets alike. It is signed with labeldesk.jks in this folder (made the first time; never
commit it: it is in .gitignore), or with the key in LABELDESK_KEYSTORE_B64 / LABELDESK_KEYSTORE_PASSWORD when those
are set (the GitHub release build). Keep the key: Android only installs updates signed with the same key."""
import argparse, os, re, secrets, shutil, struct, subprocess, sys, tempfile, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ANDROID_JAR = "/usr/lib/android-sdk/platforms/android-23/android.jar"
KEYSTORE, ALIAS = os.path.join(HERE, "labeldesk.jks"), "labeldesk"
PASSFILE = os.path.join(HERE, "labeldesk.jks.password")
ATTR_PRIORITY, ATTR_USES_PERMISSION_FLAGS = 0x0101001C, 0x01010644     # android:priority, android:usesPermissionFlags (API 31)

def run(*cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode: sys.exit(f"{cmd[0]} failed:\n{r.stdout}\n{r.stderr}")
    return r.stdout

def stage_web(web, dst):
    """The page and its files, plus the Bluetooth bridge and pdf.js running on the page itself."""
    os.makedirs(dst)
    for name in ("index.html", "vendor", "icons"):
        s = os.path.join(web, name)
        (shutil.copytree if os.path.isdir(s) else shutil.copy)(s, os.path.join(dst, name))
    for dp, dns, fns in os.walk(dst):
        for f in fns:
            if f == ".DS_Store": os.remove(os.path.join(dp, f))
    shutil.copy(os.path.join(HERE, "native-bridge.js"), dst)
    p = os.path.join(dst, "index.html"); html = open(p, encoding="utf-8").read()
    if '<meta charset="utf-8">' not in html or '<script src="vendor/pdf.min.js"></script>' not in html:
        sys.exit("web/index.html doesn't look like a Label Desk build")
    html = html.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n<script src="native-bridge.js"></script>', 1)
    # Android's WebView may not load pdf.js's worker from inside the app; with the worker on the page pdf.js uses it directly.
    html = html.replace('<script src="vendor/pdf.min.js"></script>', '<script src="vendor/pdf.min.js"></script>\n<script src="vendor/pdf.worker.min.js" defer></script>', 1)
    open(p, "w", encoding="utf-8").write(html)

def patch_manifest(apk_in, apk_out):
    """Retarget the one android:priority attribute (on BLUETOOTH_SCAN) to android:usesPermissionFlags."""
    zin = zipfile.ZipFile(apk_in)
    m = bytearray(zin.read("AndroidManifest.xml"))
    off, hits = 8, 0
    while off < len(m):
        ctype, hsize, csize = struct.unpack_from("<HHI", m, off)
        if ctype == 0x0180:                                     # resource map: one attribute id per attribute name string
            for i in range(off + hsize, off + csize, 4):
                if struct.unpack_from("<I", m, i)[0] == ATTR_PRIORITY:
                    struct.pack_into("<I", m, i, ATTR_USES_PERMISSION_FLAGS); hits += 1
        off += csize
    if hits != 1: sys.exit(f"manifest patch: expected one android:priority, found {hits}")
    with zipfile.ZipFile(apk_out, "w") as zout:
        for info in zin.infolist():
            data = bytes(m) if info.filename == "AndroidManifest.xml" else zin.read(info.filename)
            zout.writestr(info, data, compress_type=info.compress_type)

def keystore_password():
    global KEYSTORE
    if os.environ.get("LABELDESK_KEYSTORE_B64") and os.environ.get("LABELDESK_KEYSTORE_PASSWORD"):
        import base64
        KEYSTORE = os.path.join(tempfile.mkdtemp(prefix="labeldesk-key-"), "release.jks")
        open(KEYSTORE, "wb").write(base64.b64decode(os.environ["LABELDESK_KEYSTORE_B64"]))
        return os.environ["LABELDESK_KEYSTORE_PASSWORD"]
    if not os.path.exists(KEYSTORE):
        pw = secrets.token_urlsafe(18)
        run("keytool", "-genkeypair", "-keystore", KEYSTORE, "-alias", ALIAS, "-keyalg", "RSA", "-keysize", "3072",
            "-validity", "20000", "-storepass", pw, "-keypass", pw, "-dname", "CN=Label Desk, O=Label Desk, C=IN")
        open(PASSFILE, "w").write(pw + "\n")
    return open(PASSFILE).read().strip()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--web", default=os.path.join(HERE, "..", "web"))
    ap.add_argument("--out", default=os.path.join(HERE, "Label Desk for Android.apk"))
    a = ap.parse_args()
    dx = shutil.which("dalvik-exchange") or shutil.which("dx") or sys.exit("dalvik-exchange (dx) not found")
    tmp = tempfile.mkdtemp(prefix="labeldesk-apk-")
    try:
        assets = os.path.join(tmp, "assets"); stage_web(a.web, os.path.join(assets, "web"))
        base = os.path.join(tmp, "base.apk")
        run("aapt", "package", "-f", "--no-version-vectors", "-M", os.path.join(HERE, "AndroidManifest.xml"), "-S", os.path.join(HERE, "res"),
            "-A", assets, "-I", ANDROID_JAR, "-F", base, "-0", "woff2", "-0", "png")
        patched = os.path.join(tmp, "patched.apk"); patch_manifest(base, patched)
        classes = os.path.join(tmp, "classes"); os.makedirs(classes)
        srcs = [os.path.join(dp, f) for dp, _, fs in os.walk(os.path.join(HERE, "src")) for f in fs if f.endswith(".java")]
        run("javac", "-nowarn", "--release", "8", "-encoding", "UTF-8", "-cp", ANDROID_JAR, "-d", classes, *srcs)
        dex = os.path.join(tmp, "dex"); os.makedirs(dex)
        run(dx, "--dex", "--min-sdk-version=24", "--output=" + os.path.join(dex, "classes.dex"), classes)
        run("aapt", "add", "-k", patched, os.path.join(dex, "classes.dex"))
        aligned = os.path.join(tmp, "aligned.apk"); run("zipalign", "-f", "-p", "4", patched, aligned)
        pw = keystore_password()
        run("apksigner", "sign", "--ks", KEYSTORE, "--ks-key-alias", ALIAS, "--ks-pass", "pass:" + pw, "--key-pass", "pass:" + pw,
            "--min-sdk-version", "24", "--out", a.out, aligned)
        print(run("apksigner", "verify", "--min-sdk-version", "24", "--print-certs", a.out).splitlines()[0])
        print(f"Built {a.out} ({os.path.getsize(a.out) / 1048576:.1f} MB)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

if __name__ == "__main__":
    main()
