"""Checks the shared address book (files in a synced folder, used by every Label Desk) in the built app (web/).

Run:  python3 source/build.py && python3 source/tests/test_shared.py

Two copies of Label Desk stand in for the Mac app and the Windows app, both pointed at the same folder (as OneDrive
would keep it on each computer) through the same calls the desktop apps provide. A third copy is the web app, using
a folder chosen in the browser. Checks: the Mac's existing addresses go into the shared file on updating, the PC
picks them up, edits and deletions travel both ways, OneDrive's conflict copies are merged in and removed, an
unreadable file is never overwritten, sharing can be stopped (the app keeps its addresses), and saved files are dated.
"""
import json, os, pathlib, re, subprocess, sys, tempfile, time
from playwright.sync_api import sync_playwright

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
URL = "http://127.0.0.1:8767/web/"
from sim import MOCK

results = []
def check(name, ok, detail=""):
    results.append(ok); print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))

MAC_BOOK = [
    {"id": "m1", "company": "Northwind Jewellers Ltd", "branch": "Lakeside", "name": "", "address": "22, Lake Avenue", "city": "Kolkata", "pin": "700029", "state": "West Bengal", "country": "India", "gstin": "19CCCCC2222C1Z7", "phone": "90000 11111", "phone2": ""},
    {"id": "m2", "company": "Northwind Jewellers Ltd", "branch": "Salt Lake", "name": "", "address": "CK 12, Sector II", "city": "Kolkata", "pin": "700091", "state": "West Bengal", "country": "India", "gstin": "", "phone": "90000 22222", "phone2": ""},
    {"id": "m3", "company": "Bluebell Gems", "branch": "", "name": "Arjun Rao", "address": "Market Road", "city": "Mumbai", "pin": "400002", "state": "Maharashtra", "country": "India", "gstin": "", "phone": "90001 33333", "phone2": ""},
]

HOST = """
(() => {
  const P = %s;
  window.labelDeskShared = {
    platform: P,
    defaultFolder: () => window.__sh_default(),
    choose: cur => window.__sh_default(),
    list: f => window.__sh_list(f).then(r => { if (r.error) throw new Error(r.error); return r.value; }),
    write: (f, n, t) => window.__sh_write(f, n, t).then(r => { if (r.error) throw new Error(r.error); }),
    remove: (f, n) => window.__sh_remove(f, n).then(r => { if (r.error) throw new Error(r.error); }),
    deviceName: () => Promise.resolve(%s)
  };
})();
"""

def files_in(d):
    return sorted(p.name for p in pathlib.Path(d).iterdir() if "Address Book" in p.name)

server = subprocess.Popen([sys.executable, "-m", "http.server", "8767", "--bind", "127.0.0.1", "-d", str(ROOT)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1)
try:
    with sync_playwright() as p, tempfile.TemporaryDirectory() as tmp:
        onedrive = pathlib.Path(tmp) / "OneDrive - Sample Traders" / "Shared" / "Label Desk" / "Address Book"
        br = p.chromium.launch(); errors = []; busy = set()

        def app(platform, device, seed=None, share=True):
            ctx = br.new_context(viewport={"width": 1280, "height": 1000}, accept_downloads=True)
            ctx.add_init_script(MOCK)
            def lst(f):
                try:
                    d = pathlib.Path(f); d.mkdir(parents=True, exist_ok=True)
                    return {"value": [({"name": x.name, "error": "EDEADLK"} if x.name in busy else {"name": x.name, "text": x.read_text(encoding="utf-8")}) for x in sorted(d.iterdir()) if re.search(r"Label Desk Address Book.*\.json$", x.name)]}
                except Exception as e: return {"error": str(e)}
            def wr(f, n, t):
                try: pathlib.Path(f, n).write_text(t, encoding="utf-8"); return {}
                except Exception as e: return {"error": str(e)}
            def rm(f, n):
                try: pathlib.Path(f, n).unlink(); return {}
                except Exception as e: return {"error": str(e)}
            ctx.expose_function("__sh_default", lambda: str(onedrive))
            ctx.expose_function("__sh_list", lst); ctx.expose_function("__sh_write", wr); ctx.expose_function("__sh_remove", rm)
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errors.append(str(e))); pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            if seed is not None:            # the Mac app as it was before this version: addresses in its own storage, no sharing
                pg.goto(URL); pg.wait_for_timeout(500)
                pg.evaluate("b => { localStorage.clear(); localStorage.setItem('labeldesk.addressBook', JSON.stringify(b)); }", seed)
            ctx.add_init_script(HOST % (json.dumps(platform), json.dumps(device)))
            pg.goto(URL); pg.wait_for_timeout(800)
            if share:                       # sharing is switched on by choosing the folder (Addresses tab)
                pg.click("#tab-addr"); pg.click("#abSharedChoose"); pg.wait_for_timeout(800); pg.click("#tab-file")
            return pg

        def sync(pg): pg.evaluate("window.__labelDesk.absSyncNow()"); pg.wait_for_timeout(150)
        def names(pg): return sorted(pg.evaluate("window.__labelDesk.book.map(a => (a.company || a.name) + '|' + a.branch + '|' + a.phone)"))
        today = time.strftime("%Y-%m-%d")
        MACF = today + "_Label Desk Address Book - Mac - studio-mac.json"
        PCF = today + "_Label Desk Address Book - Windows - office-pc.json"
        def doc(name): return json.loads((onedrive / name).read_text(encoding="utf-8"))

        # tonight's 1.0.11 clash: the PC made the one shared file empty, the Mac made its own with the same name;
        # OneDrive kept the Mac's as a conflict copy
        onedrive.mkdir(parents=True, exist_ok=True)
        empty = {"format": "label-desk-address-book", "version": 1, "addresses": [], "deleted": []}
        (onedrive / (today + "_Label Desk Address Book.json")).write_text(json.dumps(empty), encoding="utf-8")
        mac_old = dict(empty, addresses=[dict(a, updated="1970-01-01T00:00:00.001Z") for a in MAC_BOOK])
        (onedrive / (today + "_Label Desk Address Book-Studio-Mac.json")).write_text(json.dumps(mac_old), encoding="utf-8")

        mac = app("darwin", "studio-mac.local", MAC_BOOK)
        fl = files_in(onedrive)
        check("Mac app, sharing switched on: writes its own file, named after the Mac, dated", fl == [MACF], str(fl))
        s = doc(MACF)
        check("…the Mac's 3 addresses are in it, every field kept", len(s["addresses"]) == 3 and {a["id"]: a["gstin"] for a in s["addresses"]}["m1"] == "19CCCCC2222C1Z7" and s["savedBy"] == "Mac app", json.dumps(s)[:200])
        check("…the clashing 1.0.11 files were merged in and tidied away", len(names(mac)) == 3 and len(fl) == 1)
        mac.click("#tab-addr"); mac.wait_for_timeout(200)
        info = mac.text_content("#abSharedInfo")
        check("Addresses tab says where it is shared and that it is in step", "Shared through the folder" in info and "Label Desk › Address Book" in info and "3 addresses, in step" in info, info)

        pc = app("win32", "office-pc")
        check("the PC (empty before) shows the Mac's address book", names(pc) == names(mac), str(names(pc)))
        check("…and writes its own file beside the Mac's", files_in(onedrive) == sorted([MACF, PCF]), str(files_in(onedrive)))
        pc.click("#tab-addr"); pc.wait_for_timeout(200)
        check("…grouped by company in the list like its own", pc.locator("#abList .abgroup", has_text="Northwind Jewellers Ltd").count() == 1)
        sync(mac); mac.wait_for_timeout(100)
        check("each says it is in step with the other computer", "with 1 other computer" in mac.text_content("#abSharedInfo") and "with 1 other computer" in pc.text_content("#abSharedInfo"), mac.text_content("#abSharedInfo")[:160])

        pc.evaluate("() => { const L = window.__labelDesk; const a = L.book.find(x => x.id === 'm3'); a.phone = '90001 99999'; L.saveBook(); }")
        pc.wait_for_timeout(1200); sync(mac)
        check("a phone number changed on the PC reaches the Mac", mac.evaluate("window.__labelDesk.book.find(x => x.id === 'm3').phone") == "90001 99999")
        mac.evaluate("""() => { const L = window.__labelDesk; L.book.push({ id: 'm4', company: 'Starlight Jewels', branch: 'Park Street', name: '', address: '22 Park Street', city: 'Kolkata', pin: '700016', state: 'West Bengal', country: 'India', gstin: '', phone: '90000 44444', phone2: '' });
                       L.book = L.book.filter(x => x.id !== 'm2'); L.saveBook(); }""")
        mac.wait_for_timeout(1200); sync(pc)
        ids = sorted(pc.evaluate("window.__labelDesk.book.map(a => a.id)"))
        check("an address added and one deleted on the Mac: the same on the PC", ids == ["m1", "m3", "m4"], str(ids))
        check("…the deletion is recorded in the files, so it can't come back from another copy", [d["id"] for d in doc(PCF)["deleted"]] == ["m2"] and [d["id"] for d in doc(MACF)["deleted"]] == ["m2"])

        # each computer writes only its own file: changes on both at once never clash
        mac.evaluate("() => { const L = window.__labelDesk; L.book.push({ id: 'm5', company: 'Acme Paper Co', branch: '', name: 'Ravi Kumar', address: 'Andheri East', city: 'Mumbai', pin: '400069', state: 'Maharashtra', country: 'India', gstin: '', phone: '90001 66666', phone2: '' }); L.saveBook(); }")
        pc.evaluate("() => { const L = window.__labelDesk; L.book.push({ id: 'p1', company: 'Lakeside Stitching', branch: '', name: '', address: 'Topsia Road', city: 'Kolkata', pin: '700039', state: 'West Bengal', country: 'India', gstin: '', phone: '90000 77777', phone2: '' }); L.saveBook(); }")
        mac.wait_for_timeout(1200); sync(mac); sync(pc); sync(mac)
        check("addresses added on both computers at once: both kept everywhere, still one file each", names(mac) == names(pc) and len(names(mac)) == 5 and files_in(onedrive) == sorted([MACF, PCF]), str(names(mac)))
        rec = "{ company: 'Hillview Works', branch: '', name: '', address: 'Metiabruz', city: 'Kolkata', pin: '700024', state: 'West Bengal', country: 'India', gstin: '', phone: '90000 88888', phone2: '' }"
        mac.evaluate("() => { const L = window.__labelDesk; L.book.push(Object.assign({ id: 'dupA' }, " + rec + ")); L.saveBook(); }"); mac.wait_for_timeout(1000)
        pc.evaluate("() => { const L = window.__labelDesk; L.book.push(Object.assign({ id: 'dupB' }, " + rec + ")); L.saveBook(); }"); pc.wait_for_timeout(1000)
        sync(mac); sync(pc)
        n = [pg.evaluate("window.__labelDesk.book.filter(a => a.company === 'Hillview Works').length") for pg in (mac, pc)]
        check("the same address entered on both computers is kept once", n == [1, 1], str(n))
        mac.reload(); mac.wait_for_timeout(1500)
        check("after reopening, the Mac keeps the same file name and is still in step", names(mac) == names(pc) and files_in(onedrive) == sorted([MACF, PCF]))

        # a file OneDrive is still busy with (macOS: "Resource deadlock avoided") is skipped, never overwritten
        busy.add(MACF); before = (onedrive / MACF).read_text(encoding="utf-8")
        pc.evaluate("() => { const L = window.__labelDesk; L.book.find(x => x.id === 'm1').phone2 = '033 2465 0000'; L.saveBook(); }"); pc.wait_for_timeout(1200)
        check("a file OneDrive is busy with is left alone; this computer's own file still updates", (onedrive / MACF).read_text(encoding="utf-8") == before and "033 2465 0000" in (onedrive / PCF).read_text(encoding="utf-8")
              and "Waiting for the sync service" in pc.text_content("#abSharedInfo"), pc.text_content("#abSharedInfo")[:200])
        busy.clear(); sync(mac)
        check("…and the other computer picks the change up from it", mac.evaluate("window.__labelDesk.book.find(x => x.id === 'm1').phone2") == "033 2465 0000")

        # sender details travel too: the newest wins
        mac.evaluate("() => window.__labelDesk.setSender({ company: 'Sunrise Traders', city: 'Pune', phone: '90000 00009' })"); mac.wait_for_timeout(1200); sync(pc)
        check("sender details set on one computer reach the other", pc.evaluate("window.__labelDesk.sender.company") == "Sunrise Traders" and doc(MACF)["sender"]["city"] == "Pune", json.dumps(doc(MACF).get("sender")))
        pc.evaluate("() => window.__labelDesk.setSender({ phone: '90000 00010' })"); pc.wait_for_timeout(1200); sync(mac)
        check("…and a later change on the other comes back", mac.evaluate("window.__labelDesk.sender.phone") == "90000 00010" and mac.evaluate("window.__labelDesk.sender.company") == "Sunrise Traders")

        # stop sharing: the app keeps its addresses, its file stays
        pc.click("#abSharedStop"); pc.wait_for_timeout(200)
        pc.evaluate("() => { const L = window.__labelDesk; L.book.push({ id: 'p2', company: 'Local Only', branch: '', name: '', address: 'X', city: 'Y', pin: '1', state: 'Z', country: 'India', gstin: '', phone: '1', phone2: '' }); L.saveBook(); }")
        pc.wait_for_timeout(1200)
        check("Stop sharing: this app keeps its addresses and stops writing to the folder", len(names(pc)) == len(names(mac)) + 1 and "p2" not in (onedrive / PCF).read_text(encoding="utf-8")
              and pc.is_visible("#abSharedChoose") and not pc.is_visible("#abSharedStop"), pc.text_content("#abSharedInfo")[:120])
        check("…and it doesn't switch itself back on when reopened", (pc.reload(), pc.wait_for_timeout(1500), pc.evaluate("window.__labelDesk.abSync.mode"))[2] == "local")
        main = MACF

        # the web app: a folder chosen in the browser
        ctx = br.new_context(viewport={"width": 1280, "height": 1000}, accept_downloads=True); ctx.add_init_script(MOCK)
        web = ctx.new_page(); web.on("pageerror", lambda e: errors.append(str(e)))
        web.goto(URL); web.wait_for_timeout(800)
        web.evaluate("""async t => { const root = await navigator.storage.getDirectory(); const d = await root.getDirectoryHandle('Address Book', { create: true });
                        const h = await d.getFileHandle(t[1], { create: true }); const w = await h.createWritable(); await w.write(t[0]); await w.close(); window.__opfs = d;
                        window.showDirectoryPicker = async () => d; }""", [(onedrive / main).read_text(encoding="utf-8"), MACF])
        web.click("#tab-addr"); web.wait_for_timeout(200)
        before = web.text_content("#abSharedInfo")
        web.click("#abSharedChoose"); web.wait_for_timeout(800)
        check("web app: starts unshared, then shares through a folder chosen in the browser", "Kept on this computer only" in before and names(web) == names(mac) and "Shared through the folder Address Book" in web.text_content("#abSharedInfo"),
              web.text_content("#abSharedInfo")[:120])
        wf = web.evaluate("async () => { const o = []; for await (const [n] of window.__opfs.entries()) o.push(n); return o.sort(); }")
        check("…writing its own file beside the Mac's", len(wf) == 2 and MACF in wf and any(" - Web app - " in x for x in wf), str(wf))
        # reopened: a fresh window, as after closing the app. (Skipped on GitHub's machines, where headless Chromium
        # crashes when it reads back a saved folder handle of its private test storage; real folders aren't affected.)
        if not os.environ.get("CI"):
            web.wait_for_timeout(1500); web.close()
            web = ctx.new_page(); web.on("pageerror", lambda e: errors.append(str(e))); web.goto(URL); web.wait_for_timeout(1500)
            check("…and finds that folder again when reopened", web.evaluate("window.__labelDesk.abSync.mode") == "shared" and web.evaluate("window.__labelDesk.absState.status") == "ok", web.evaluate("JSON.stringify(window.__labelDesk.absState)"))

        # first time: the setup asks where to keep things, then the sender details
        ctx2 = br.new_context(viewport={"width": 1280, "height": 1000})
        ctx2.add_init_script("window.__ldWantSetup = true;"); ctx2.add_init_script(MOCK)
        ctx2.expose_function("__sh_default", lambda: str(onedrive)); ctx2.expose_function("__sh_list", lambda f: {"value": [{"name": x.name, "text": x.read_text(encoding="utf-8")} for x in sorted(onedrive.iterdir()) if x.name.endswith(".json")]})
        ctx2.expose_function("__sh_write", lambda f, n, t: (pathlib.Path(f, n).write_text(t, encoding="utf-8"), {})[1]); ctx2.expose_function("__sh_remove", lambda f, n: {})
        ctx2.add_init_script(HOST % (json.dumps("linux"), json.dumps("lab-pc")))
        nw = ctx2.new_page(); nw.on("pageerror", lambda e: errors.append(str(e))); nw.goto(URL); nw.wait_for_timeout(800)
        check("a new install opens the setup", nw.is_visible("#setup") and "Welcome to Label Desk" in nw.text_content("#setup") and "nothing sent anywhere" in nw.text_content("#setup"))
        nw.click("#setupNext"); nw.wait_for_timeout(150)
        nw.check("input[name=setupWhere][value=shared]"); nw.click("#setupNext"); nw.wait_for_timeout(150)
        check("…won't go on with “shared” until a folder is chosen", nw.is_visible("text=In a folder shared between my computers"))
        nw.click("#setupFolder"); nw.wait_for_timeout(1000)
        check("…choosing the folder shares at once and brings in the address book", "Sharing through" in nw.text_content("#setupFolderName") and len(names(nw)) == len(names(mac)), nw.text_content("#setupFolderName"))
        nw.click("#setupNext"); nw.wait_for_timeout(150)
        check("…then asks for the sender details, already filled from the shared folder", nw.input_value("#su-company") == "Sunrise Traders")
        nw.fill("#su-name", "Asha"); nw.click("#setupNext"); nw.wait_for_timeout(1200)
        nw.click("#setupNext"); nw.wait_for_timeout(300)
        check("…and closes; the sender change is shared", not nw.is_visible("#setup") and any("lab-pc" in f.name and '"name": "Asha"' in f.read_text(encoding="utf-8") for f in onedrive.iterdir()))
        nw.reload(); nw.wait_for_timeout(800)
        check("…and doesn't come back", not nw.is_visible("#setup"))

        # files the app saves start with the date
        web.click("#tab-addr"); web.wait_for_timeout(200)
        with web.expect_download() as dl: web.click("#abExportXlsx")
        check("saved files start with the date (YYYY-MM-DD_)", dl.value.suggested_filename == today + "_Label Desk addresses.xlsx", dl.value.suggested_filename)
        check("no script errors", not errors, "; ".join(errors[:3]))
        br.close()
finally:
    server.terminate()
print(f"\n{sum(results)} of {len(results)} checks passed.")
sys.exit(0 if all(results) else 1)
