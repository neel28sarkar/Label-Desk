"""Checks Microsoft 365 sharing (SharePoint or OneDrive through Microsoft Graph), sender profiles and backups in the
built web app (web/), against a small stand-in for Microsoft's sign-in and Graph services.

Run:  python3 build.py && python3 tests/test_m365.py

Two browsers stand in for two devices. Checks: signing in (with PKCE, state checked) and choosing OneDrive or a
SharePoint site, the Label Desk › Address Book folders made there, each device's own file, changes both ways, access
renewed when it runs out, signing out; several sender profiles shared and chosen per device; daily backups on the
device and in the Backups folder, and restoring one.
"""
import base64, http.server, json, re, socketserver, sys, threading, time, urllib.parse, pathlib
from playwright.sync_api import sync_playwright

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
PORT = 8771
ORIGIN = f"http://127.0.0.1:{PORT}"
URL = ORIGIN + "/web/"
from sim import MOCK

results = []
def check(name, ok, detail=""):
    ok = bool(ok); results.append(ok); print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))

# ---- a stand-in for Microsoft's sign-in and Graph: one drive per "OneDrive" / site, items in memory
items, seq, log = {}, [0], []
def new_id():
    seq[0] += 1; return f"i{seq[0]}"
def mk(drive, parent, name, folder=False, content=None):
    i = new_id(); items[i] = {"id": i, "drive": drive, "parent": parent, "name": name, "folder": folder, "content": content, "etag": i + ".1"}; return items[i]
ROOTS = {"D1": mk("D1", None, "root", True), "D2": mk("D2", None, "root", True)}
def child(parent, name):
    return next((x for x in items.values() if x["parent"] == parent and x["name"] == name), None)
def walk(start, path):
    cur = items.get(start)
    for part in [urllib.parse.unquote(p) for p in path.split("/") if p]:
        cur = cur and child(cur["id"], part)
    return cur
def as_json(x):
    o = {"id": x["id"], "name": x["name"], "eTag": x["etag"]}
    if x["folder"]: o["folder"] = {}
    else: o["file"] = {}; o["@microsoft.graph.downloadUrl"] = ORIGIN + "/dl/" + x["id"]
    return o
tokens = {"AT1": True}
def jwt(user):
    b = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return b({"alg": "none"}) + "." + b({"preferred_username": user}) + ".x"

class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=str(ROOT), **k)
    def log_message(self, *a): pass
    def send(self, code, body=None, ctype="application/json", headers=None):
        data = (json.dumps(body) if isinstance(body, (dict, list)) else (body or "")).encode() if not isinstance(body, bytes) else body
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(data)
    def authed(self):
        a = self.headers.get("Authorization", "")
        if not a.startswith("Bearer ") or a[7:] not in tokens: self.send(401, {"error": {"message": "no access"}}); return False
        return True
    def body(self):
        n = int(self.headers.get("Content-Length") or 0); return self.rfile.read(n).decode() if n else ""
    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = urllib.parse.parse_qs(u.query); p = u.path
        log.append("GET " + p)
        if re.match(r"^/login/[^/]+/oauth2/v2\.0/authorize$", p):
            assert q["code_challenge_method"] == ["S256"] and q["code_challenge"][0]
            return self.send(302, "", headers={"Location": q["redirect_uri"][0] + "?code=CODE123&state=" + q["state"][0] + "&session_state=x"})
        if p.startswith("/dl/"):
            x = items.get(p[4:]); return self.send(200 if x else 404, x["content"] if x else "", "application/octet-stream")
        if not p.startswith("/graph/v1.0/"): return super().do_GET()
        if not self.authed(): return
        g = p[len("/graph/v1.0"):]
        if g == "/me/drive": return self.send(200, {"id": "D1"})
        if g == "/sites": return self.send(200, {"value": [{"id": "S1", "displayName": "Operations", "webUrl": "https://example.sharepoint.com/sites/ops"}] if "oper" in q.get("search", [""])[0].lower() else []})
        if g == "/sites/S1/drive": return self.send(200, {"id": "D2"})
        m = re.match(r"^/drives/([^/]+)/root$", g)
        if m: return self.send(200, as_json(ROOTS[m.group(1)]))
        m = re.match(r"^/drives/([^/]+)/items/([^/:]+)(?::/(.+?):?)?(/children)?$", g)
        if m:
            x = walk(m.group(2), m.group(3) or "")
            if not x: return self.send(404, {"error": {"message": "not found"}})
            if m.group(4): return self.send(200, {"value": [as_json(y) for y in items.values() if y["parent"] == x["id"]]})
            return self.send(200, as_json(x))
        return self.send(404, {"error": {"message": "unknown " + g}})
    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path; b = self.body(); log.append("POST " + p)
        if re.match(r"^/login/[^/]+/oauth2/v2\.0/token$", p):
            f = urllib.parse.parse_qs(b)
            if f["grant_type"] == ["authorization_code"]:
                if f.get("code") != ["CODE123"] or not f.get("code_verifier") or "offline_access" not in f["scope"][0]: return self.send(400, {"error": "invalid_grant"})
                return self.send(200, {"access_token": "AT1", "expires_in": 3600, "refresh_token": "RT1", "id_token": jwt("asha@example.com")})
            if f["grant_type"] == ["refresh_token"] and f.get("refresh_token") == ["RT1"]:
                tokens["AT2"] = True; return self.send(200, {"access_token": "AT2", "expires_in": 3600, "refresh_token": "RT1"})
            return self.send(400, {"error": "invalid_grant"})
        if not self.authed(): return
        m = re.match(r"^/graph/v1\.0/drives/([^/]+)/items/([^/]+)/children$", p)
        if m:
            d = json.loads(b); x = items.get(m.group(2))
            if child(x["id"], d["name"]): return self.send(409, {"error": {"message": "exists"}})
            return self.send(201, as_json(mk(m.group(1), x["id"], d["name"], True)))
        return self.send(404, {})
    def do_PUT(self):
        p = urllib.parse.urlparse(self.path).path; b = self.body(); log.append("PUT " + p)
        if not self.authed(): return
        m = re.match(r"^/graph/v1\.0/drives/([^/]+)/items/([^/:]+):/(.+):/content$", p)
        if not m: return self.send(404, {})
        parts = [urllib.parse.unquote(x) for x in m.group(3).split("/")]
        parent = walk(m.group(2), "/".join(urllib.parse.quote(x) for x in parts[:-1]))
        if not parent: return self.send(404, {"error": {"message": "no folder"}})
        x = child(parent["id"], parts[-1])
        if x: x["content"] = b; x["etag"] = x["id"] + "." + str(time.time())
        else: x = mk(m.group(1), parent["id"], parts[-1], False, b)
        return self.send(200, as_json(x))
    def do_DELETE(self):
        p = urllib.parse.urlparse(self.path).path; log.append("DELETE " + p)
        if not self.authed(): return
        m = re.match(r"^/graph/v1\.0/drives/([^/]+)/items/([^/]+)$", p)
        if m and m.group(2) in items: del items[m.group(2)]; return self.send(204, "")
        return self.send(404, {})

class S(socketserver.ThreadingMixIn, http.server.HTTPServer): daemon_threads = True
srv = S(("127.0.0.1", PORT), H); threading.Thread(target=srv.serve_forever, daemon=True).start()

CFG = json.dumps({"clientId": "test-client", "tenant": "organizations", "graph": ORIGIN + "/graph/v1.0", "login": ORIGIN + "/login"})
def folder_files(drive):
    ab = walk(ROOTS[drive]["id"], "Label%20Desk/Address%20Book"); return sorted(x["name"] for x in items.values() if ab and x["parent"] == ab["id"] and not x["folder"])
def file_doc(drive, needle):
    ab = walk(ROOTS[drive]["id"], "Label%20Desk/Address%20Book")
    x = next(x for x in items.values() if ab and x["parent"] == ab["id"] and needle in x["name"]); return json.loads(x["content"])

with sync_playwright() as p:
    br = p.chromium.launch(); errors = []
    def device(seed_book=None):
        ctx = br.new_context(viewport={"width": 1280, "height": 1000}, accept_downloads=True)
        ctx.add_init_script(MOCK)
        ctx.add_init_script("try { if (!localStorage.getItem('labeldesk.m365cfg')) localStorage.setItem('labeldesk.m365cfg', " + json.dumps(CFG) + "); localStorage.setItem('labeldesk.setupDone', 'true'); } catch (e) {}")
        pg = ctx.new_page(); pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text and "404" not in m.text and "409" not in m.text else None)
        pg.goto(URL); pg.wait_for_timeout(600)
        if seed_book is not None:
            pg.evaluate("b => { localStorage.setItem('labeldesk.addressBook', JSON.stringify(b)); }", seed_book); pg.reload(); pg.wait_for_timeout(600)
        return pg
    L = "window.__labelDesk"
    def sync(pg): pg.evaluate(f"{L}.absSyncNow()"); pg.wait_for_timeout(250)
    def ids(pg): return sorted(pg.evaluate(f"{L}.book.map(a => a.id)"))

    BOOK = [{"id": "a1", "company": "Northwind Jewellers Ltd", "branch": "Lakeside", "name": "", "address": "22 Lake Avenue", "city": "Pune", "pin": "411001", "state": "Maharashtra", "country": "India", "gstin": "", "phone": "90000 00001", "phone2": ""},
            {"id": "a2", "company": "Bluebell Gems", "branch": "", "name": "Arjun Rao", "address": "Market Road", "city": "Mumbai", "pin": "400002", "state": "Maharashtra", "country": "India", "gstin": "", "phone": "90000 00002", "phone2": ""}]
    a = device(BOOK)
    a.click("#tab-addr"); a.wait_for_timeout(200)
    check("the Addresses tab offers Microsoft 365 next to a shared folder", a.is_visible("#abM365") and "Microsoft 365" in a.text_content("#abSharedInfo"))
    a.click("#abM365"); a.wait_for_load_state(); a.wait_for_timeout(1500)   # off to the sign-in page and back
    check("signing in goes to Microsoft (with PKCE) and comes back signed in", a.evaluate(f"{L}.m365.who()") == "asha@example.com" and "code=" not in a.url and a.is_visible("#m365Pick"), a.url)
    check("…the long-lived sign-in of the web app stays in this browser only", a.evaluate("JSON.parse(localStorage.getItem('labeldesk.m365tok')).rt") == "RT1")
    a.click("#m365Mine"); a.wait_for_timeout(1500)
    fl = folder_files("D1")
    check("“My OneDrive”: makes Label Desk › Address Book there and writes this device's own file", len(fl) == 1 and " - Web app - " in fl[0], str(fl))
    check("…with the 2 addresses in it", len(file_doc("D1", "Web app")["addresses"]) == 2)
    check("…and says where it is kept", "OneDrive › Label Desk › Address Book" in a.text_content("#abSharedInfo") and "asha@example.com" in a.text_content("#abSharedInfo"), a.text_content("#abSharedInfo")[:200])

    b = device([])
    b.click("#tab-addr"); b.click("#abM365"); b.wait_for_load_state(); b.wait_for_timeout(1500); b.click("#m365Mine"); b.wait_for_timeout(1500)
    check("a second device signs in and gets the address book", ids(b) == ["a1", "a2"], str(ids(b)))
    check("…and writes its own file beside the first", len(folder_files("D1")) == 2, str(folder_files("D1")))
    b.evaluate(f"() => {{ const x = {L}.book.find(a => a.id === 'a2'); x.phone = '90000 00099'; {L}.saveBook(); }}"); b.wait_for_timeout(1200)
    t0 = time.time(); got = False
    while time.time() - t0 < 8:
        if a.evaluate(f"{L}.book.find(a => a.id === 'a2').phone") == "90000 00099": got = True; break
        a.wait_for_timeout(250)
    check("a change on one reaches the other by itself within seconds", got, f"{time.time() - t0:.1f} s")
    a.evaluate(f"() => {{ {L}.book = {L}.book.filter(x => x.id !== 'a1'); {L}.saveBook(); }}"); a.wait_for_timeout(1200); sync(b)
    check("a deletion travels too", ids(b) == ["a2"])

    # access runs out: renewed with the long-lived sign-in
    a.evaluate("() => { const t = JSON.parse(localStorage.getItem('labeldesk.m365tok')); t.exp = 0; localStorage.setItem('labeldesk.m365tok', JSON.stringify(t)); }")
    sync(a); a.wait_for_timeout(300)
    check("when access runs out it is renewed by itself", a.evaluate("JSON.parse(localStorage.getItem('labeldesk.m365tok')).access") == "AT2" and a.evaluate(f"{L}.absState.status") == "ok", a.evaluate(f"JSON.stringify({L}.absState)"))

    # sender profiles
    a.evaluate(f"() => {L}.setSender({{ company: 'Sunrise Traders', city: 'Pune', label: 'Head office' }})")
    a.click("#tab-printer"); a.wait_for_timeout(200)
    a.check("#sndUse"); a.click("#sndNew"); a.wait_for_timeout(200)
    a.fill("#sndLabel", "Online shop"); a.fill("#snd-company", "Sunrise Online"); a.fill("#snd-city", "Nashik"); a.click("#sndSave"); a.wait_for_timeout(1500)
    check("a second sender profile can be added and named", a.evaluate(f"{L}.senders.map(x => x.label)") == ["Head office", "Online shop"], str(a.evaluate(f"{L}.senders.map(x => x.label)")))
    sync(b)
    check("…both profiles reach the other device", sorted(b.evaluate(f"{L}.senders.map(x => x.label)")) == ["Head office", "Online shop"], str(b.evaluate(f"{L}.senders.map(x => x.label)")))
    check("…each device keeps its own choice of profile", a.evaluate(f"{L}.sender.label") == "Online shop" and b.evaluate(f"{L}.sender.label") == "Head office")
    b.click("#tab-addr"); b.check("#abUseSender"); b.wait_for_timeout(200)
    check("the Addresses tab lets you pick the From profile", b.is_visible("#abSenderPick") and b.locator("#abSenderPick option").count() == 2)
    b.select_option("#abSenderPick", label="Online shop"); b.wait_for_timeout(200)
    check("…and From labels then use it", "Sunrise Online" in b.text_content("#abSenderInfo"), b.text_content("#abSenderInfo")[:120])
    d = file_doc("D1", "Web app")
    check("the shared files hold the profiles", len(d["senders"]) == 2 and d["version"] == 2, json.dumps(d.get("senders"))[:200])

    # a SharePoint site instead
    c = device([])
    c.click("#tab-addr"); c.click("#abM365"); c.wait_for_load_state(); c.wait_for_timeout(1500)
    c.fill("#m365Q", "Oper"); c.wait_for_timeout(900)
    check("searching finds SharePoint sites", c.locator("#m365Sites [data-site]").count() == 1)
    c.click("#m365Sites [data-site]"); c.wait_for_timeout(1500)
    check("a SharePoint site's documents get Label Desk › Address Book too", len(folder_files("D2")) == 1 and "SharePoint Operations" in c.text_content("#abSharedInfo"), c.text_content("#abSharedInfo")[:200])

    # backups
    a.evaluate(f"{L}.backupNow()"); a.wait_for_timeout(1500)
    bk = walk(ROOTS["D1"]["id"], "Label%20Desk/Address%20Book/Backups")
    bks = [x["name"] for x in items.values() if bk and x["parent"] == bk["id"]]
    check("a dated backup goes into the Backups folder", len(bks) == 1 and re.match(r"^\d{4}-\d{2}-\d{2}_Label Desk Backup - Web app - .+\.json$", bks[0]), str(bks))
    check("…and one stays on the device", len(a.evaluate(f"{L}.bkIdb('keys')")) == 1)
    a.click("#tab-addr"); a.wait_for_timeout(600)
    check("the Backups list shows both", a.locator("#bkList option").count() == 2, str(a.locator("#bkList option").all_text_contents()))
    # lose an address, then restore the backup
    a.evaluate(f"() => {{ {L}.book = []; {L}.saveBook(); }}"); a.wait_for_timeout(300)
    a.once("dialog", lambda dlg: dlg.accept())
    a.select_option("#bkList", index=1); a.click("#bkRestore"); a.wait_for_timeout(2500)
    check("restoring a backup brings the addresses back (and to the other devices)", ids(a) == ["a2"], str(ids(a)))
    sync(b); check("…on the other device too", ids(b) == ["a2"], str(ids(b)))
    a.click("#tab-addr"); a.wait_for_timeout(300)
    with a.expect_download() as dl: a.click("#bkNow")
    check("“Back up to a file” saves a dated backup file", re.match(r"^\d{4}-\d{2}-\d{2}_Label Desk backup\.json$", dl.value.suggested_filename), dl.value.suggested_filename)

    # signing out
    a.once("dialog", lambda dlg: dlg.accept()); a.click("#abM365Out"); a.wait_for_timeout(400)
    check("signing out keeps the addresses here and stops sharing", a.evaluate(f"{L}.abSync.mode") == "local" and ids(a) == ["a2"] and a.evaluate("localStorage.getItem('labeldesk.m365tok')") == "null")
    check("no script errors", not errors, "; ".join(errors[:3]))
    br.close()
srv.shutdown()
print(f"\n{sum(results)} of {len(results)} checks passed.")
sys.exit(0 if all(results) else 1)
