"""Build Label Desk's web app from label-desk.html.

    python3 build.py

Writes web/: the web app (installable, works offline) that the Mac, Windows, Linux and Android apps are built from.
Python standard library only.
"""
import hashlib, json, pathlib, shutil, sys, zipfile

HERE = pathlib.Path(__file__).resolve().parent
SRC, VENDOR, ICONS = HERE / "label-desk.html", HERE / "vendor", HERE / "icons"
OUT = HERE / "web"

src = SRC.read_text(encoding="utf-8")
# Files are overwritten in place (nothing is deleted), so a rebuild also works where deleting isn't allowed.
(OUT / "vendor" / "fonts").mkdir(parents=True, exist_ok=True)
shutil.copytree(ICONS, OUT / "icons", dirs_exist_ok=True)

# ------------------------------------------------------------------ libraries: local copies so the app works offline
CDN = {
    "https://cdn.jsdelivr.net/npm/pdfjs-dist@3.11.174/build/pdf.min.js": "pdf.min.js",
    "https://cdn.jsdelivr.net/npm/jsbarcode@3.11.6/dist/JsBarcode.all.min.js": "JsBarcode.all.min.js",
    "https://cdn.jsdelivr.net/npm/qrcode-generator@1.4.4/qrcode.js": "qrcode.js",
}
for url, name in CDN.items():
    if url not in src:
        raise SystemExit(f"Expected script tag not found in label-desk.html: {url}")
    shutil.copy(VENDOR / name, OUT / "vendor" / name)
    src = src.replace(url, "vendor/" + name)
shutil.copy(VENDOR / "pdf.worker.min.js", OUT / "vendor" / "pdf.worker.min.js")
# One set of fonts, bundled, so the app looks the same and labels print the same on every computer and phone:
# Arimo (the same letter widths as Arial; the app's text and labels), and for the label designer Roboto Condensed,
# Cousine (typewriter, the widths of Courier New) and Tinos (serif, the widths of Times New Roman).
# All under the SIL Open Font License; each licence travels with its font.
LATIN = "U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD"
LATIN_EXT = "U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF"
FACES = [   # family, file, weight, style, characters (None: all in the file)
    ("Arimo", "arimo-latin.woff2", "400 700", "normal", LATIN), ("Arimo", "arimo-latin-ext.woff2", "400 700", "normal", LATIN_EXT),
    ("Arimo", "arimo-latin-italic.woff2", "400 700", "italic", LATIN), ("Arimo", "arimo-latin-ext-italic.woff2", "400 700", "italic", LATIN_EXT),
    ("Roboto Condensed", "roboto-condensed-400.woff2", "400", "normal", None), ("Roboto Condensed", "roboto-condensed-700.woff2", "700", "normal", None),
    ("Cousine", "cousine-400.woff2", "400", "normal", None), ("Cousine", "cousine-700.woff2", "700", "normal", None),
    ("Tinos", "tinos-400.woff2", "400", "normal", None), ("Tinos", "tinos-700.woff2", "700", "normal", None),
]
LICENCES = ["ARIMO-LICENSE.txt", "ROBOTO-CONDENSED-LICENSE.txt", "COUSINE-LICENSE.txt", "TINOS-LICENSE.txt"]
for name in [f[1] for f in FACES] + LICENCES:
    shutil.copy(VENDOR / "fonts" / name, OUT / "vendor" / "fonts" / name)
(OUT / "vendor/fonts/fonts.css").write_text("".join(
    f"@font-face{{font-family:'{fam}';font-style:{style};font-display:swap;font-weight:{weight};"
    + (f"unicode-range:{chars};" if chars else "") + f"src:url(./{file}) format('woff2')}}\n"
    for fam, file, weight, style, chars in FACES), encoding="utf-8")
SHIPPED_FONTS = {"vendor/fonts/" + n for n in [f[1] for f in FACES] + LICENCES + ["fonts.css"]}

# Google Fonts links → local font stylesheet
src = "\n".join(l for l in src.splitlines() if "fonts.googleapis.com" not in l and "fonts.gstatic.com" not in l)

# ------------------------------------------------------------------ full HTML document with install metadata
head_extra = "\n".join([
    '<meta name="ld-pwa" content="1">',
    '<meta name="ld-pdf-worker" content="vendor/pdf.worker.min.js">',
    '<link rel="manifest" href="manifest.webmanifest">',
    '<meta name="theme-color" content="#eceef2" media="(prefers-color-scheme: light)">',
    '<meta name="theme-color" content="#111317" media="(prefers-color-scheme: dark)">',
    '<link rel="icon" type="image/png" sizes="48x48" href="icons/favicon-48.png">',
    '<link rel="apple-touch-icon" href="icons/apple-touch-icon.png">',
    '<link rel="stylesheet" href="vendor/fonts/fonts.css">',
])
head, sep, body = src.partition('<div class="wrap">')
if not sep:
    raise SystemExit('label-desk.html must contain <div class="wrap">')
reset = (":root{color-scheme:light;padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)}"
         "body{margin:0;font:14px system-ui,-apple-system,sans-serif}img{max-width:100%}[hidden]{display:none!important}")
page = (f"<style>{reset}</style>\n{head.strip()}\n{head_extra}\n</head>\n<body>\n{sep}{body.strip()}\n</body>\n</html>\n")
# Content Security Policy: the page may load and run only its own files and its own inline scripts (by hash), and
# may not connect anywhere but itself and, for the optional Microsoft 365 sharing, Microsoft's sign-in and Graph services.
import base64, re
hashes = sorted({"'sha256-" + base64.b64encode(hashlib.sha256(m.encode("utf-8")).digest()).decode() + "'"
                 for m in re.findall(r"<script>(.*?)</script>", page, re.S)})
csp = "; ".join([
    "default-src 'self'", "script-src 'self' " + " ".join(hashes), "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:", "font-src 'self' data:",
    # Microsoft 365 sharing (only used when switched on): Microsoft's sign-in, Microsoft Graph, SharePoint/OneDrive files
    "connect-src 'self' data: blob: https://login.microsoftonline.com https://graph.microsoft.com https://*.sharepoint.com",
    "worker-src 'self' blob:",
    "object-src 'none'", "base-uri 'none'", "form-action 'self'", "frame-src 'none'", "manifest-src 'self'"])
(OUT / "index.html").write_text(
    "<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
    f"<meta http-equiv=\"Content-Security-Policy\" content=\"{csp}\">\n"
    "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1,viewport-fit=cover\">\n" + page,
    encoding="utf-8")

# ------------------------------------------------------------------ manifest: install, "Open with", Android share
manifest = {
    "name": "Label Desk",
    "short_name": "Label Desk",
    "description": "Print shipping and product labels to Bluetooth label printers.",
    "id": "./", "start_url": "./", "scope": "./",
    "display": "standalone",
    "background_color": "#eceef2", "theme_color": "#eceef2",
    "categories": ["business", "productivity", "utilities"],
    "icons": [
        {"src": "icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
        {"src": "icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
        {"src": "icons/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
    ],
    "file_handlers": [{
        "action": "./",
        "accept": {"application/pdf": [".pdf"], "image/png": [".png"], "image/jpeg": [".jpg", ".jpeg"]},
    }],
    "share_target": {
        "action": "./share-target", "method": "POST", "enctype": "multipart/form-data",
        "params": {"files": [{"name": "file", "accept": ["application/pdf", ".pdf", "image/*"]}]},
    },
}
(OUT / "manifest.webmanifest").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

# ------------------------------------------------------------------ service worker (offline + share target)
GENERATED_LATER = {"sw.js", ".htaccess"}
# (fonts from older versions that couldn't be deleted from web/ are left out)
assets = sorted(a for a in (p.relative_to(OUT).as_posix() for p in OUT.rglob("*") if p.is_file() and p.name != ".DS_Store")
                if a not in GENERATED_LATER and (not a.startswith("vendor/fonts/") or a in SHIPPED_FONTS))
digest = hashlib.sha256()
for a in assets:
    digest.update(a.encode()); digest.update((OUT / a).read_bytes())
version = "labeldesk-" + digest.hexdigest()[:10]
(OUT / "sw.js").write_text("""// Label Desk offline support. Generated by source/build.py; the version changes whenever any file changes.
const VERSION = %s;
const SHARE_CACHE = 'labeldesk-share';
const ASSETS = %s;

self.addEventListener('install', event => {
  event.waitUntil(caches.open(VERSION).then(c => c.addAll(ASSETS)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k !== VERSION && k !== SHARE_CACHE).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', event => {
  const req = event.request, url = new URL(req.url);
  if (req.method === 'POST' && url.pathname.endsWith('/share-target')) { event.respondWith(receiveShare(req)); return; }
  if (req.method !== 'GET' || url.origin !== self.location.origin) return;
  if (req.mode === 'navigate') {
    // The page itself: fresh copy when online (so updates arrive), saved copy when offline.
    event.respondWith(
      fetch(req)
        .then(res => { if (res.ok) { const copy = res.clone(); caches.open(VERSION).then(c => c.put('index.html', copy)); } return res; })
        .catch(() => caches.match('index.html'))
    );
    return;
  }
  event.respondWith(caches.match(req, { ignoreSearch: true }).then(hit => hit || fetch(req)));
});

// Android share sheet -> Label Desk: keep the files, then open the app, which picks them up.
async function receiveShare(req) {
  try {
    const form = await req.formData();
    const files = form.getAll('file').filter(f => f && typeof f === 'object' && f.size > 0);
    const cache = await caches.open(SHARE_CACHE);
    for (let i = 0; i < files.length; i++) {
      await cache.put('shared-file-' + i, new Response(files[i], { headers: {
        'content-type': files[i].type || 'application/octet-stream',
        'x-file-name': encodeURIComponent(files[i].name || 'shared-file')
      } }));
    }
    await cache.put('shared-count', new Response(String(files.length)));
  } catch (e) { /* the app shows a message if nothing arrived */ }
  return Response.redirect(new URL('./?shared=1', self.registration.scope).href, 303);
}
""" % (json.dumps(version), json.dumps(["./"] + assets, indent=2)), encoding="utf-8")

files = [p for p in OUT.rglob("*") if p.is_file()]
print(f"Built web/ ({len(files)} files, {sum(p.stat().st_size for p in files)/1024:.0f} KB). Version {version}.")

# --site: also put together the GitHub Pages site in _site/: the download page (site/) with the web app in app/
if "--site" in sys.argv:
    SITE = HERE / "_site"
    shutil.rmtree(SITE, ignore_errors=True)
    shutil.copytree(HERE / "site", SITE)
    shutil.copytree(OUT, SITE / "app")
    (SITE / ".nojekyll").write_text("")
    print(f"Built _site/ (download page, web app in app/).")
