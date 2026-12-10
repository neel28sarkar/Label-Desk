"""Checks the download page (site/, published to GitHub Pages with the web app in app/).

Run:  python3 build.py --site && python3 tests/test_site.py

GitHub's release information is stood in for, so the check needs no network: each kind of device gets the right
file, the list shows every file with its size, iPhone and iPad are told why there's no download, and without
GitHub every link still goes to the Releases page.
"""
import functools, http.server, json, pathlib, socketserver, sys, threading
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = ROOT / "_site"
PORT = 8772
URL = f"http://127.0.0.1:{PORT}/"
D = "https://github.com/neel28sarkar/Label-Desk/releases/download/v9.8.7/"
RELEASE = {"tag_name": "v9.8.7", "html_url": "https://github.com/neel28sarkar/Label-Desk/releases/tag/v9.8.7", "assets": [
    {"name": n, "size": s, "browser_download_url": D + n} for n, s in [
        ("Label-Desk-9.8.7-mac-universal.dmg", 200 * 1048576), ("Label-Desk-Setup-9.8.7.exe", 295 * 1048576),
        ("Label-Desk-9.8.7-linux-x86_64.AppImage", 101 * 1048576), ("Label-Desk-9.8.7-linux-arm64.AppImage", 99 * 1048576),
        ("Label-Desk-9.8.7.apk", 1048576), ("Label-Desk-9.8.7-web.zip", 900000), ("SHA256SUMS.txt", 600)]]}
UA = {
    "mac": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "win": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "linux-x64": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "android": "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36",
    "ios": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1",
}
PLATFORM = {"mac": "MacIntel", "win": "Win32", "linux-x64": "Linux x86_64", "android": "Linux armv8l", "ios": "iPhone"}

results = []
def check(name, ok, detail=""):
    ok = bool(ok); results.append(ok); print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))

class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
class S(socketserver.ThreadingMixIn, http.server.HTTPServer): daemon_threads = True
srv = S(("127.0.0.1", PORT), functools.partial(Q, directory=str(SITE)))
threading.Thread(target=srv.serve_forever, daemon=True).start()

with sync_playwright() as p:
    br = p.chromium.launch()
    def page(kind, api=True, mobile=False):
        ctx = br.new_context(user_agent=UA[kind], viewport={"width": 390, "height": 844} if mobile else {"width": 1200, "height": 900})
        ctx.add_init_script(f"Object.defineProperty(navigator, 'platform', {{ get: () => {json.dumps(PLATFORM[kind])} }}); Object.defineProperty(navigator, 'userAgentData', {{ get: () => undefined }});")
        if api: ctx.route("https://api.github.com/**", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(RELEASE)))
        else: ctx.route("https://api.github.com/**", lambda r: r.abort())
        pg = ctx.new_page(); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        pg.goto(URL); pg.wait_for_timeout(500)
        return pg, errs

    for kind, file in [("mac", "mac-universal.dmg"), ("win", "Setup-9.8.7.exe"), ("linux-x64", "linux-x86_64.AppImage"), ("android", "9.8.7.apk")]:
        pg, errs = page(kind, mobile=kind == "android")
        href = pg.get_attribute("#mainBtn", "href") or ""
        check(f"{kind}: the big button downloads the {file}", href.endswith(file) and "9.8.7" in pg.text_content("#mainMeta"), href)
        check(f"{kind}: its install steps are open and its row is marked", pg.locator(".help details[open]").count() == 1 and pg.locator("#files li.mine").count() == 1)
        check(f"{kind}: no script or content-policy errors", not errs, "; ".join(errs[:2]))
        if kind == "mac":
            pg.screenshot(path="/tmp/site-mac.png", full_page=True)
            rows = pg.locator("#files li .get").evaluate_all("l => l.map(a => a.getAttribute('href'))")
            check("every file in the list links to its own download", all(r and (r.startswith(D) or r == "app/") for r in rows) and len(set(rows)) == 6, str(rows))
            check("…with its size", "200 MB" in pg.text_content("#files") and "1 MB" in pg.text_content("#files"))
            check("the checksums file is linked", pg.get_attribute("#sums a", "href") == D + "SHA256SUMS.txt")
            check("the version is shown", "version 9.8.7" in pg.text_content("#ver"))
            check("the web app is linked in app/", pg.get_attribute("#altLine a", "href") == "app/")
        if kind == "android": pg.screenshot(path="/tmp/site-android.png", full_page=True)

    pg, errs = page("ios", mobile=True)
    check("iPhone: no download offered, with the reason", pg.get_attribute("#mainBtn", "href") is None and "Bluetooth" in pg.text_content("#mainMeta") and pg.is_hidden("#altLine"))
    pg, errs = page("mac", api=False)
    check("without GitHub: the button still goes to the Releases page", "/releases/latest" in pg.get_attribute("#mainBtn", "href") and "Releases page" in pg.text_content("#mainMeta"))
    pg.goto(URL + "app/"); pg.wait_for_timeout(800)
    check("the web app opens from app/", pg.locator("#tab-addr").count() == 1)
    br.close()
srv.shutdown()
print(f"\n{sum(results)} of {len(results)} checks passed.")
sys.exit(0 if all(results) else 1)
