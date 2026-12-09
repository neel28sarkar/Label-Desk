#!/usr/bin/env python3
"""Put together what goes inside the Mac and Windows apps, in stage/:
the app's own code, the Label Desk page (from web/) with the Bluetooth bridge, and the one library the app
needs at run time (the computer's own Bluetooth, @stoprocent/noble, with only its Mac and Windows parts).

    python3 stage.py --web ../web        (then: node build-mac.js, or npx electron-builder --win)"""
import argparse, json, os, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
STAGE = os.path.join(HERE, "stage")
NM = os.path.join(HERE, "node_modules")
BRIDGE = os.path.join(HERE, "..", "android", "native-bridge.js")      # shared with the Android app

def copy(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    (shutil.copytree if os.path.isdir(src) else shutil.copy2)(src, dst)

def stage_web(web, dst):
    for name in ("index.html", "vendor", "icons"):
        copy(os.path.join(web, name), os.path.join(dst, name))
    copy(os.path.join(HERE, "chooser.html"), os.path.join(dst, "chooser.html"))
    copy(BRIDGE, os.path.join(dst, "native-bridge.js"))
    p = os.path.join(dst, "index.html"); html = open(p, encoding="utf-8").read()
    if '<meta charset="utf-8">' not in html: sys.exit("web/index.html doesn't look like a Label Desk build")
    html = html.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n<script src="native-bridge.js"></script>', 1)
    open(p, "w", encoding="utf-8").write(html)

def stage_noble(dst):
    src = os.path.join(NM, "@stoprocent", "noble")
    pkg = json.load(open(os.path.join(src, "package.json")))
    if pkg["version"] != "2.8.0": sys.exit("expected @stoprocent/noble 2.8.0, found " + pkg["version"])
    for f in ("index.js", "LICENSE"): copy(os.path.join(src, f), os.path.join(dst, f))
    lib = os.path.join(src, "lib")
    for f in os.listdir(lib):
        if f.endswith((".js", ".json")): copy(os.path.join(lib, f), os.path.join(dst, "lib", f))
    for sub in ("mac", "win"): copy(os.path.join(lib, sub, "bindings.js"), os.path.join(dst, "lib", sub, "bindings.js"))
    copy(os.path.join(lib, "hci-socket", "hci-status.json"), os.path.join(dst, "lib", "hci-socket", "hci-status.json"))   # error texts used on every OS
    for arch in ("darwin-x64+arm64", "win32-x64", "win32-ia32"):
        copy(os.path.join(src, "prebuilds", arch), os.path.join(dst, "prebuilds", arch))
    # only what runs: no build tools, no Linux parts
    keep = {k: pkg[k] for k in ("name", "version", "description", "license", "main", "types") if k in pkg}
    keep["dependencies"] = {k: pkg["dependencies"][k] for k in ("debug", "node-gyp-build")}
    json.dump(keep, open(os.path.join(dst, "package.json"), "w"), indent=2)
    for dep in ("debug", "ms", "node-gyp-build"):
        d = os.path.join(NM, dep)
        shutil.copytree(d, os.path.join(STAGE, "node_modules", dep), ignore=shutil.ignore_patterns("*.md", "test", "bin.js", "build-test.js", "optional.js"))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--web", default=os.path.join(HERE, "..", "web"))
    a = ap.parse_args()
    shutil.rmtree(STAGE, ignore_errors=True); os.makedirs(STAGE)
    for f in ("main.js", "preload.js", "ble-native.js", "lan.js"): copy(os.path.join(HERE, f), os.path.join(STAGE, f))
    copy(os.path.join(HERE, "build", "icon.png"), os.path.join(STAGE, "build", "icon.png"))
    root = json.load(open(os.path.join(HERE, "package.json")))
    app_pkg = {k: root[k] for k in ("name", "productName", "version", "description", "author", "license", "private", "main")}
    app_pkg["dependencies"] = {"@stoprocent/noble": "2.8.0"}
    json.dump(app_pkg, open(os.path.join(STAGE, "package.json"), "w"), indent=2)
    stage_web(a.web, os.path.join(STAGE, "app"))
    stage_noble(os.path.join(STAGE, "node_modules", "@stoprocent", "noble"))
    for dp, dns, fns in os.walk(STAGE):
        for f in fns:
            if f == ".DS_Store": os.remove(os.path.join(dp, f))
    size = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fns in os.walk(STAGE) for f in fns)
    print(f"Staged {STAGE} ({size / 1048576:.1f} MB)")

if __name__ == "__main__":
    main()
