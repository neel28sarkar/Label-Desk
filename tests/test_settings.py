"""Checks darkness that follows speed, the darkness check label, branding with the business name, and choosing which
From details print, in the built app (web/) with a simulated printer.

Run:  python3 source/build.py && python3 source/tests/test_settings.py
"""
import base64, json, pathlib, re, subprocess, sys, time
from playwright.sync_api import sync_playwright
from PIL import Image
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from sim import MOCK, decode, divider_y, W, H, M   # simulated printer, label decoder

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "output"; OUT.mkdir(exist_ok=True)
URL = "http://127.0.0.1:8767/web/"

results = []
def check(name, ok, detail=""):
    results.append(ok); print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))

def header(pg):
    raw = base64.b64decode(pg.evaluate("__dump()"))
    return raw, {k: v for k, v in re.findall(rb"(SPEED|DENSITY) (\d+)", raw)}

server = subprocess.Popen([sys.executable, "-m", "http.server", "8767", "--bind", "127.0.0.1", "-d", str(ROOT)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1)
try:
    with sync_playwright() as p:
        br = p.chromium.launch()
        ctx = br.new_context(viewport={"width": 1280, "height": 1000}, accept_downloads=True); ctx.add_init_script(MOCK)
        pg = ctx.new_page(); errors = []
        pg.on("pageerror", lambda e: errors.append(str(e))); pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        pg.goto(URL); pg.wait_for_timeout(1200)
        L = "window.__labelDesk"

        # ---------------------------------------------------------------- darkness follows speed
        pg.click("#tab-printer")
        check("defaults unchanged: Speed 4, Darkness 8, follows speed ticked", pg.input_value("#sSpeed") == "4" and pg.input_value("#sDensity") == "8" and pg.is_checked("#sDarkAuto")
              and b"SPEED 4" in pg.evaluate(f"new TextDecoder().decode({L}.tsplHeader())").encode() and b"DENSITY 8" in pg.evaluate(f"new TextDecoder().decode({L}.tsplHeader())").encode())
        def slide(sel, v): pg.eval_on_selector(sel, "(e, v) => { e.value = v; e.dispatchEvent(new Event('input', { bubbles: true })); }", str(v))
        hdr = lambda: pg.evaluate(f"new TextDecoder().decode({L}.tsplHeader())")
        slide("#sSpeed", 6)
        check("Speed 6: darkness rises to 10 by itself (slider and what is sent)", pg.input_value("#sDensity") == "10" and pg.text_content("#sDensityVal") == "10" and "SPEED 6" in hdr() and "DENSITY 10" in hdr(), hdr().replace("\r\n", " | "))
        slide("#sSpeed", 2)
        check("Speed 2: darkness 6 (slower prints darker by itself)", pg.input_value("#sDensity") == "6" and "DENSITY 6" in hdr())
        slide("#sSpeed", 6); slide("#sDensity", 12); slide("#sSpeed", 4)
        check("darkness set by hand at Speed 6 (12) is 10 at Speed 4", pg.input_value("#sDensity") == "10" and "DENSITY 10" in hdr())
        slide("#sSpeed", 6); slide("#sDensity", 15); slide("#sSpeed", 5)
        check("never above 15 or below 1", pg.input_value("#sDensity") == "14" and pg.evaluate(f"{L}.printDensity()") == 14)
        pg.uncheck("#sDarkAuto"); slide("#sSpeed", 3)
        check("follows speed unticked: darkness stays as set", pg.input_value("#sDensity") == "14" and "DENSITY 14" in hdr())
        pg.check("#sDarkAuto"); slide("#sSpeed", 4)
        check("ticked again: carries on from what was shown", pg.input_value("#sDensity") == "15")
        pg.reload(); pg.wait_for_timeout(900); pg.click("#tab-printer")
        check("kept after reopening", pg.input_value("#sSpeed") == "4" and pg.input_value("#sDensity") == "15" and pg.is_checked("#sDarkAuto"))

        # settings saved by 1.0.6 (no "follows speed" yet): print exactly as dark as before
        def old(settings):
            c = br.new_context(); c.add_init_script(MOCK)
            c.add_init_script("localStorage.setItem('labeldesk.settings', " + json.dumps(json.dumps(settings)) + ")")
            q = c.new_page(); q.goto(URL); q.wait_for_timeout(900)
            r = (q.evaluate(f"new TextDecoder().decode({L}.tsplHeader())"), q.evaluate(f"{L}.S.darkAuto"), q.evaluate(f"{L}.S.density")); c.close(); return r
        h1, a1, d1 = old({"v": 2, "speed": 6, "density": 9})
        h2, a2, d2 = old({"v": 2, "speed": 1, "density": 15})
        h3, a3, d3 = old({"v": 2, "speed": 4, "density": 11})
        check("updating keeps old settings printing the same (Speed 6 / Darkness 9 → still 9)", "SPEED 6" in h1 and "DENSITY 9" in h1 and a1 is True and d1 == 7, f"base {d1}")
        check("…where it can't follow (Speed 1 / Darkness 15), follows speed is left off and 15 kept", "DENSITY 15" in h2 and a2 is False, f"darkAuto {a2}")
        check("…Speed 4 settings unchanged", "DENSITY 11" in h3 and a3 is True and d3 == 11)

        # ---------------------------------------------------------------- darkness check label
        slide("#sDensity", 8); slide("#sSpeed", 6)
        pg.click("#btnConnect"); pg.wait_for_timeout(600); pg.evaluate("__dump()")
        pg.click("[data-tool=darkcheck]"); pg.wait_for_timeout(2500)
        raw, hv = header(pg); imgs = decode(raw)
        if imgs: imgs[0].save(OUT / "darkness_check.png")
        bb = Image.eval(imgs[0], lambda v: 255 - v).getbbox() if imgs else None
        check("darkness check: one label at the current speed and darkness", len(imgs) == 1 and hv.get(b"SPEED") == b"6" and hv.get(b"DENSITY") == b"10" and raw.count(b"PRINT 1,1") == 1,
              f"{len(raw) // 1024} KB, {hv}")
        check("…everything inside the 5 mm margin and over most of the label", bb and bb[0] >= M - 1 and bb[1] >= M - 1 and bb[2] <= W - M + 1 and bb[3] <= H - M + 1 and (bb[3] - bb[1]) > (H - 2 * M) * 0.6, str(bb))
        px = imgs[0].load()
        # the three thin lines: 1, 2 and 3 dots tall, somewhere in the right half
        runs = []; x = int(W * 0.75); y = M; prev = 255; start = 0
        while y < H - M:
            v = px[x, y]
            if v < 128 and prev >= 128: start = y
            if v >= 128 and prev < 128: runs.append(y - start)
            prev = v; y += 1
        check("…thin lines 1, 2 and 3 dots thick, a solid block", any(runs[i:i + 3] == [1, 2, 3] for i in range(len(runs))) and any(r >= 90 for r in runs), str(runs[:10]))
        check("…then asks how it came out", pg.is_visible("#darkAsk"), pg.text_content("#toast"))
        pg.click("[data-dark='1']")
        check("Too light: one step darker (11 at Speed 6), question hidden", pg.input_value("#sDensity") == "11" and not pg.is_visible("#darkAsk") and "10 → 11" in pg.text_content("#toast"), pg.text_content("#toast"))
        pg.click("[data-tool=darkcheck]"); pg.wait_for_timeout(2500); pg.evaluate("__dump()"); pg.click("[data-dark='-1']")
        check("Too dark: one step lighter", pg.input_value("#sDensity") == "10")
        pg.click("[data-tool=darkcheck]"); pg.wait_for_timeout(2500); pg.evaluate("__dump()"); pg.click("[data-dark='0']")
        check("Looks right: kept", pg.input_value("#sDensity") == "10" and "kept" in pg.text_content("#toast"))
        small = pg.evaluate(f"""() => {{ const L = {L}; const S = L.S, w = S.w, h = S.h; S.w = 50; S.h = 30;
            const c = L.renderTemplate(L.darkCheckTemplate(), {{}}).canvas; S.w = w; S.h = h; return [c.width, c.height]; }}""")
        check("darkness check also fits a small roll (50 × 30 mm)", small == [400, 240], str(small))
        slide("#sSpeed", 4); slide("#sDensity", 8)

        # ---------------------------------------------------------------- branding
        check("unbranded: Label Desk", pg.text_content(".brand h1") == "Label Desk" and pg.title() == "Label Desk")
        pg.fill("#brName", "  Sample   Traders "); pg.press("#brName", "Enter"); pg.locator("#brName").blur(); pg.wait_for_timeout(200)
        check("business name brands the app: header and window title", pg.text_content(".brand h1") == "Sample Traders Label Desk" and pg.title() == "Sample Traders Label Desk", pg.text_content(".brand h1"))
        check("…and fills in the From company name when it was empty", pg.evaluate(f"{L}.sender.company") == "Sample Traders")
        logo = OUT / "logo_test.png"; Image.new("RGB", (900, 300), (180, 20, 30)).save(logo)
        pg.set_input_files("#brLogoFile", str(logo)); pg.wait_for_timeout(500)
        dims = pg.evaluate("[document.querySelector('#brandLogo').naturalWidth, document.querySelector('#brandLogo').naturalHeight, document.querySelector('#brandLogo').hidden, document.querySelector('.brand .mark').hidden]")
        check("logo shown in the header (kept small), in place of the Label Desk mark", dims[0] == 256 and dims[1] == 85 and dims[2] is False and dims[3] is True, str(dims))
        pg.click("#tab-addr"); pg.wait_for_timeout(200)
        with pg.expect_download() as dl: pg.click("#abTemplate")
        check("saved files carry the name", bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}_Sample Traders Label Desk address template\.xlsx", dl.value.suggested_filename)), dl.value.suggested_filename)
        pg.reload(); pg.wait_for_timeout(1000)
        check("branding kept after reopening", pg.title() == "Sample Traders Label Desk" and pg.is_visible("#brandLogo"))
        pg.screenshot(path=str(OUT / "branded_header.png"), clip={"x": 0, "y": 0, "width": 1280, "height": 90})
        pg.click("#tab-printer"); pg.click("#brLogoClear"); pg.wait_for_timeout(100)
        check("logo can be removed", not pg.is_visible("#brandLogo") and pg.is_visible(".brand .mark"))

        # ---------------------------------------------------------------- From details: off by default, pick what prints
        check("From details off by default; details hidden until ticked", not pg.is_checked("#sndUse") and not pg.is_visible("#sndForm") and pg.is_visible("#sndOff"))
        pg.check("#sndUse"); pg.wait_for_timeout(100)
        boxes = pg.evaluate("[...document.querySelectorAll('#sndForm [data-pf]')].map(b => [b.dataset.pf, b.checked])")
        check("ticking it asks what to print: a Print tick on every detail, all ticked", len(boxes) == 11 and all(c for _, c in boxes) and pg.is_visible("#snd-company"), str(boxes))
        check("no detail is compulsory for the sender", pg.locator("#sndForm .field > span i").count() == 0)
        for k, v in {"address": "14, Lake View Road\nBallygunge", "city": "Kolkata", "state": "West Bengal", "pin": "700019", "gstin": "19abcde1234f1z5", "phone": "90000 00000", "name": "Asha"}.items(): pg.fill("#snd-" + k, v)
        pg.click("#sndSave"); pg.wait_for_timeout(200)
        check("details saved without asking for anything else", "saved" in pg.text_content("#toast") and pg.evaluate(f"{L}.sender.gstin") == "19ABCDE1234F1Z5", pg.text_content("#toast"))
        for k in ["name", "address", "pin", "phone"]: pg.uncheck(f"#sndForm [data-pf='{k}']")
        info = pg.text_content("#sndInfo")
        check("skip Name, Address, Pincode and Phone: says what will print", info == "Prints: Company name, City / Town / District, State, Country, GSTIN.", info)
        check("skipped details greyed out", pg.locator("#sndForm .field.skip").count() == 4)

        pg.click("#tab-addr"); pg.wait_for_timeout(150)
        pg.click("#abNew")
        for k, v in {"company": "Mehta Gems Pvt Ltd", "name": "Rohan Mehta", "address": "Shop 21, Opera House", "city": "Mumbai", "state": "Maharashtra", "pin": "400004", "phone": "90001 12345"}.items(): pg.fill("#ab-" + k, v)
        pg.click("#abSave"); pg.wait_for_timeout(200)
        check("Addresses tab: From ticked there too, says what prints", pg.is_checked("#abUseSender") and "From: Sample Traders, Kolkata · 5 details" in pg.text_content("#abSenderInfo"), pg.text_content("#abSenderInfo"))
        seen = pg.evaluate(f"""() => {{ const seen = []; const orig = CanvasRenderingContext2D.prototype.fillText;
          CanvasRenderingContext2D.prototype.fillText = function (t, ...r) {{ seen.push(t); return orig.call(this, t, ...r); }};
          const L = {L}; const c = L.renderAddress(L.book[0], (() => {{ const s = {{}}; for (const k of Object.keys(L.sender)) s[k] = L.abOpts.fromPrint.includes(k) ? L.sender[k] : ''; return s; }})(), 0.75);
          CanvasRenderingContext2D.prototype.fillText = orig; return seen; }}""")
        frm = " | ".join(seen[seen.index("FROM"):]).replace(" ", " ") if "FROM" in seen else ""
        check("From prints only the ticked details", frm.startswith("FROM | Sample Traders") and "Kolkata" in frm and "GSTIN: 19ABCDE1234F1Z5" in frm and "Lake View" not in frm and "Ph:" not in frm and "Asha" not in frm and "700019" not in frm, frm)
        pg.evaluate("__dump()"); pg.click("#btnPrint"); pg.wait_for_selector("#progress", state="hidden", timeout=30000)
        lab = decode(base64.b64decode(pg.evaluate("__dump()")))
        if lab: lab[0].save(OUT / "address_from_picked.png")
        check("printed: receiver on top, the chosen From below the line", len(lab) == 1 and divider_y(lab[0]) is not None)
        inner = H - 2 * M
        for val, share, name in [("0.833", 0.833, "1/6"), ("0.8", 0.8, "1/5"), ("0.6", 0.6, "2/5")]:
            pg.select_option("#abShare", val); pg.evaluate("__dump()"); pg.click("#btnPrint"); pg.wait_for_selector("#progress", state="hidden", timeout=30000)
            im = decode(base64.b64decode(pg.evaluate("__dump()")))[0]; im.save(OUT / f"address_from_{name.replace('/', 'of')}.png"); d = divider_y(im)
            bb = Image.eval(im.crop((0, d + 3, W, H)), lambda v: 255 - v).getbbox()
            check(f"From takes the bottom {name}: line moves there, From still printed below it", d is not None and abs(d - (M + inner * share)) <= 4 and bb is not None, f"line at {d}, expected about {M + inner * share:.0f}")
        opts = pg.evaluate("[...document.querySelectorAll('#abShare option')].map(o => o.textContent)")
        check("choices offered from the sender's side: 1/6, 1/5, 1/4, 1/3, 2/5, 1/2", [o.split(' ·')[0] for o in opts] == ["Bottom 1/6", "Bottom 1/5", "Bottom 1/4", "Bottom 1/3", "Bottom 2/5", "Bottom 1/2"], str(opts))
        sizes = pg.evaluate(f"""async () => {{ await document.fonts.ready; const L = {L}; const out = {{}};
          const to = {{ company: 'Bluebell Gems & Ornaments Pvt Ltd', branch: '', name: '', address: 'Rampur', city: 'Rampur', pin: '700100', state: 'West Bengal', country: 'India', gstin: '19BBBBB1111B1Z6', phone: '9000000002', phone2: '' }};
          const from = {{ company: 'SAMPLE TRADERS', branch: '', name: '', address: '1, Example Street', city: 'Kolkata', pin: '700001', state: 'West Bengal', country: 'India', gstin: '19AAAAA0000A1Z5', phone: '9000000001', phone2: '' }};
          for (const s of [0.833, 0.75]) {{ const seen = []; const orig = CanvasRenderingContext2D.prototype.fillText;
            CanvasRenderingContext2D.prototype.fillText = function (t, x, y) {{ const m = this.getTransform(); seen.push([t, this.font, m.e + x * m.a + y * m.c, m.f + x * m.b + y * m.d, m.b]); return orig.apply(this, arguments); }};
            L.renderAddress(to, from, s); CanvasRenderingContext2D.prototype.fillText = orig;
            const i = seen.findIndex(r => r[0] === 'FROM'); out[s] = {{ tag: seen[i], first: seen[i + 1], px: parseInt(seen[i + 1][1].split('px')[0].split(' ').pop()) }}; }}
          return out; }}""")
        six, quarter = sizes["0.833"], sizes["0.75"]
        check("bottom 1/6: FROM turned on its side as a bar on the left, details beside it (about 3.5 mm or more with all details)", six["tag"][4] < -0.99 and six["tag"][2] < six["first"][2] - 20 and six["px"] >= 27, f"{six['px']} dots = {six['px'] / 8:.1f} mm; tag at x {six['tag'][2]:.0f}, details at x {six['first'][2]:.0f}")
        check("…while a part with room keeps the tag above, level (bottom 1/4)", abs(quarter["tag"][4]) < 0.01 and quarter["first"][3] > quarter["tag"][3] + 20, f"tag y {quarter['tag'][3]:.0f}, details y {quarter['first'][3]:.0f}")
        real = pg.evaluate(f"""async () => {{ await document.fonts.ready; const L = {L}; const res = [];
          const to = {{ company: 'Bluebell Gems & Ornaments Pvt Ltd', branch: '', name: '', address: 'Ramnagarpur\\nBhabanipuri Road, Ramnagarpur Bazar, Near Gopalji Store', city: 'Ramnagarpur', pin: '700200', state: 'West Bengal', country: 'India', gstin: '19BBBBB1111B1Z6', phone: '9000000003', phone2: '' }};
          const from = {{ company: 'SAMPLE TRADERS', branch: '', name: '', address: '', city: 'Kolkata', pin: '700001', state: 'West Bengal', country: 'India', gstin: '19AAAAA0000A1Z5', phone: '9000000001', phone2: '' }};
          for (const count of [null, {{ i: 1, n: 2 }}]) {{ const seen = []; const orig = CanvasRenderingContext2D.prototype.fillText;
            CanvasRenderingContext2D.prototype.fillText = function (t, x, y) {{ const m = this.getTransform(); seen.push([t, this.font, m.e + x * m.a + y * m.c, m.b]); return orig.apply(this, arguments); }};
            L.renderAddress(to, from, 0.833, count); CanvasRenderingContext2D.prototype.fillText = orig;
            const i = seen.findIndex(r => r[0] === 'FROM'), px = r => parseInt(r[1].split('px')[0].split(' ').pop());
            res.push({{ from: px(seen[i + 1]), side: seen[i][3], num: seen.filter(r => / OF /.test(r[0])).map(r => [r[0], px(r), r[2]]) }}); }}
          return res; }}""")
        alone, numbered = real
        check("your From details (no address) at 1/6 with 1 OF 2: FROM bar on the left, number big on the right, details kept at 4/5 of their size or more",
              numbered["side"] < -0.99 and numbered["num"] and numbered["num"][0][1] >= 60 and numbered["num"][0][2] > 813 * 0.6 and numbered["from"] >= alone["from"] * 0.8,
              f"details {alone['from']} → {numbered['from']} dots, number {numbered['num'][0][1] if numbered['num'] else '-'} dots")
        pg.uncheck("#abUseSender"); pg.wait_for_timeout(100)
        check("From switched off on the Addresses tab: off in Settings too, share choice hidden", not pg.evaluate("document.querySelector('#sndUse').checked") and not pg.is_visible("#abShareBox"))
        pg.click("#btnPrint"); pg.wait_for_selector("#progress", state="hidden", timeout=30000)
        solo = decode(base64.b64decode(pg.evaluate("__dump()")))
        check("…and the receiver gets the whole label", len(solo) == 1 and divider_y(solo[0]) is None)
        # an older install where From printed: switched off once on updating, choices kept from then on
        c = br.new_context(); c.add_init_script(MOCK); c.add_init_script("if (!sessionStorage.getItem('x')) { sessionStorage.setItem('x', 1); localStorage.setItem('labeldesk.addressOpts', JSON.stringify({ useSender: true, share: 0.5, picked: [], current: '' })); }")
        q = c.new_page(); q.goto(URL); q.wait_for_timeout(900); q.click("#tab-addr")
        first = (q.is_checked("#abUseSender"), q.input_value("#abShare"))
        q.check("#abUseSender"); q.reload(); q.wait_for_timeout(900); q.click("#tab-addr")
        check("updating from 1.0.6: From off once (share kept), and ticking it again sticks", first == (False, "0.5") and q.is_checked("#abUseSender"), str(first))
        c.close()
        # ---------------------------------------------------------------- several labels for one address, numbered 1 OF 3…
        pg.click("#tab-addr"); pg.wait_for_timeout(200)
        pg.locator(".abrow").first.locator(".who").click(); pg.wait_for_timeout(150)
        row = pg.locator(".abrow").first
        check("each address has a number of labels, 1 to start with; the box under the preview says Labels", row.locator(".qty input").input_value() == "1" and pg.text_content("label[for=copies]") == "Labels" and pg.input_value("#copies") == "1")
        row.locator(".qty input").fill("3"); pg.wait_for_timeout(250)
        check("typing 3 for an address: Print 3 labels, and the box under the preview shows 3", pg.text_content("#btnPrint") == "Print 3 labels" and pg.input_value("#copies") == "3", pg.text_content("#btnPrint"))
        pg.click("#cPlus"); pg.wait_for_timeout(200)
        check("…+ under the preview changes the same number (4), shown in the list too", pg.locator(".abrow").first.locator(".qty input").input_value() == "4" and pg.text_content("#btnPrint") == "Print 4 labels")
        pg.click("#cMinus"); pg.wait_for_timeout(200)
        pg.click("#tab-file"); pg.wait_for_timeout(200)
        files_box = (pg.text_content("label[for=copies]"), pg.input_value("#copies"))
        pg.click("#tab-addr"); pg.wait_for_timeout(200)
        check("PDF tab keeps its own Copies (1); back on Addresses it is Labels 3 again", files_box == ("Copies", "1") and pg.input_value("#copies") == "3", str(files_box))
        def print_capture():
            pg.evaluate("""() => { window.__drawn = []; const orig = CanvasRenderingContext2D.prototype.fillText; window.__origFill = orig;
              CanvasRenderingContext2D.prototype.fillText = function (t) { window.__drawn.push([String(t), this.font, this.fillStyle]); return orig.apply(this, arguments); }; }""")
            pg.evaluate("__dump()"); pg.click("#btnPrint"); pg.wait_for_selector("#progress", state="hidden", timeout=60000)
            raw = base64.b64decode(pg.evaluate("__dump()")); drawn = pg.evaluate("() => { CanvasRenderingContext2D.prototype.fillText = window.__origFill; return window.__drawn; }")
            return raw, decode(raw), drawn
        def badge_ink(im):   # share of black in the bottom-right corner where the number goes
            box = im.crop((W - M - 250, H - M - 60, W - M - 10, H - M - 10)); px = list(box.getdata()); return sum(1 for v in px if v < 128) / len(px)
        raw, labs, drawn = print_capture()
        for k, im in enumerate(labs): im.save(OUT / f"address_count_{k + 1}_of_3.png")
        texts = [d[0] for d in drawn if " OF " in d[0]]
        check("prints 3 labels numbered 1 OF 3, 2 OF 3, 3 OF 3 in bold capitals, white on black", texts == ["1 OF 3", "2 OF 3", "3 OF 3"] and all(d[1].startswith(("700 ", "bold ")) and d[2] in ("#ffffff", "#fff") for d in drawn if " OF " in d[0]) and len(labs) == 3, str(texts))
        sizes = [d[1].split("px")[0].split()[-1] for d in drawn if " OF " in d[0]]
        check("…big (about 10 mm type) and the same size on every label, in the bottom-right corner", len(set(sizes)) == 1 and int(sizes[0]) >= 70 and all(badge_ink(im) > 0.35 for im in labs), f"{sizes[0]} dots; corner ink {[round(badge_ink(im), 2) for im in labs]}")
        same = labs and all(im.crop((0, 0, W, H - M - 130)).tobytes() == labs[0].crop((0, 0, W, H - M - 130)).tobytes() for im in labs)
        check("…the rest of the label identical on all three", same)
        pg.check("#abUseSender"); pg.wait_for_timeout(150)
        raw2, labs2, drawn2 = print_capture()
        if labs2: labs2[0].save(OUT / "address_count_with_from.png")
        fr = [d for d in drawn2 if d[0] == "FROM"]
        d2 = divider_y(labs2[0]) if labs2 else None
        right = labs2[0].crop((int(W * 0.62), d2 + 8, W - M, H - M)) if d2 else None
        rink = sum(1 for v in right.getdata() if v < 128) / (right.width * right.height) if right else 0
        check("with From on: the number sits on the right of the From part, beside the details", len(labs2) == 3 and d2 is not None and rink > 0.08 and len(fr) == 3, f"right side {rink:.0%} black")
        pg.uncheck("#abUseSender"); pg.uncheck("#abNumber"); pg.wait_for_timeout(150)
        raw3, labs3, drawn3 = print_capture()
        check("numbering switched off: 3 identical copies sent once (PRINT 1,3), no number printed", len(labs3) == 1 and b"PRINT 1,3" in raw3 and not any(" OF " in d[0] for d in drawn3), f"{len(labs3)} label image(s) sent")
        pg.check("#abNumber"); pg.locator(".abrow").first.locator(".qty input").fill("1"); pg.wait_for_timeout(250)
        check("set back to 1: Print 1 label, and the single label shows 1 OF 1", pg.text_content("#btnPrint") == "Print 1 label")

        # ---------------------------------------------------------------- the address list A to Z: company, then branch
        order = pg.evaluate("""() => { const L = window.__labelDesk, F = ['company','branch','name','address','city','pin','state','country','gstin','phone','phone2'];
          const mk = (id, company, branch, city) => Object.assign(Object.fromEntries(F.map(k => [k, ''])), { id, company, branch, city, address: 'Main Road', state: 'West Bengal', country: 'India', phone: '9000900000' });
          const saved = localStorage.getItem('labeldesk.addressBook');
          localStorage.setItem('labeldesk.addressBook', JSON.stringify([mk('s1', 'Bluebell Gems & Ornaments Pvt Ltd', 'Siliguri', 'Siliguri'), mk('s2', 'Zenith Traders', '', 'Pune'),
            mk('s3', 'bluebell gems & ornaments pvt ltd', 'Balurghat', 'Balurghat'), mk('s4', 'Aarohi Jewels', 'Store 10', 'Kolkata'), mk('s5', 'Aarohi Jewels', 'Store 2', 'Kolkata'),
            mk('s6', 'Bluebell Gems & Ornaments Pvt Ltd', 'Raiganj', 'Raiganj'), mk('s7', 'Aarohi Jewels', '', 'Kolkata')]));
          return saved; }""")
        pg.reload(); pg.wait_for_timeout(900); pg.click("#tab-addr"); pg.wait_for_timeout(300)
        top = pg.evaluate("[...document.querySelectorAll('#abList > .abgroup, #abList > .abrow')].map(r => r.classList.contains('abgroup') ? 'G ' + r.querySelector('.gname b').textContent + ' (' + r.querySelector('.n').textContent + ')' : 'R ' + r.querySelector('.who b').firstChild.textContent.trim())")
        check("address list grouped by company, A to Z; companies with several addresses start closed", [s.lower() for s in top] == ["g aarohi jewels (3 branches)", "g bluebell gems & ornaments pvt ltd (3 branches)", "r zenith traders"]
              and pg.locator(".abrow.sub").count() == 0, " | ".join(top))
        pg.click(".abgroup[data-key^='bluebell'] .gname"); pg.wait_for_timeout(200)
        branches = pg.evaluate("[...document.querySelectorAll('.abrow.sub .who b')].map(b => b.firstChild.textContent.trim())")
        check("clicking a company opens its branches, A to Z", branches == ["Balurghat", "Raiganj", "Siliguri"] and pg.get_attribute(".abgroup[data-key^='bluebell']", "aria-expanded") == "true", str(branches))
        pg.click(".abgroup[data-key^='aarohi'] .gname"); pg.wait_for_timeout(200)
        aar = pg.evaluate("[...document.querySelectorAll('.abrow.sub .who b')].map(b => b.firstChild.textContent.trim())")
        check("…any capitals, Store 2 before Store 10, the one without a branch first", aar[:3] == ["Kolkata", "Store 2", "Store 10"], str(aar))
        pg.click(".abgroup[data-key^='aarohi'] .gname"); pg.wait_for_timeout(200)
        check("clicking it again closes it (the other stays open)", pg.get_attribute(".abgroup[data-key^='aarohi']", "aria-expanded") == "false" and pg.locator(".abrow.sub").count() == 3)
        pg.fill("#abSearch", "kolkata"); pg.wait_for_timeout(200)
        found = pg.evaluate("[...document.querySelectorAll('.abrow.sub .who b')].map(b => b.firstChild.textContent.trim())")
        check("searching opens the companies with matches (Aarohi was closed)", found == ["Kolkata", "Store 2", "Store 10"] and pg.get_attribute(".abgroup[data-key^='aarohi']", "aria-expanded") == "true", str(found))
        pg.fill("#abSearch", "store 2"); pg.wait_for_timeout(200)
        one = pg.evaluate("[...document.querySelectorAll('#abList > .abrow .who')].map(w => w.textContent)")
        check("…a single match shows as one plain row with its company", len(one) == 1 and "Aarohi Jewels" in one[0] and "Store 2" in one[0], str(one))
        pg.fill("#abSearch", ""); pg.wait_for_timeout(200)
        pg.check(".abgroup[data-key^='bluebell'] .gtick"); pg.wait_for_timeout(200)
        ticked = pg.evaluate("[...document.querySelectorAll('.abrow.sub input[type=checkbox]')].filter(c => c.checked).length")
        check("a company's tick box ticks all its branches: Print 3 labels", ticked == 3 and pg.text_content("#btnPrint") == "Print 3 labels" and "3 ticked" in pg.text_content(".abgroup[data-key^='bluebell'] .n"), pg.text_content("#btnPrint"))
        pg.locator(".abrow.sub", has_text="Raiganj").locator("input[type=checkbox]").uncheck(); pg.wait_for_timeout(200)
        check("…one unticked: the company's box shows part-ticked", pg.evaluate("document.querySelector(\".abgroup[data-key^='bluebell'] .gtick\").indeterminate") is True)
        pg.locator(".abrow.sub", has_text="Raiganj").locator("input[type=checkbox]").check(); pg.wait_for_timeout(200)
        _, _, drawn_o = print_capture()
        seq = [d[0] for d in drawn_o if d[0] in ("Siliguri", "Balurghat", "Raiganj")]
        seq = [s for i, s in enumerate(seq) if i == 0 or s != seq[i - 1]]      # (branch and city are the same word here)
        check("ticked addresses print in the same A to Z order", seq == ["Balurghat", "Raiganj", "Siliguri"], " → ".join(seq))
        pg.evaluate("(saved) => { if (saved) localStorage.setItem('labeldesk.addressBook', saved); }", order)

        # ---------------------------------------------------------------- one bundled font everywhere
        f = pg.evaluate("""async () => { await document.fonts.ready; await new Promise(r => setTimeout(r, 300));
          const faces = [...document.fonts].map(x => [x.family.replace(/"/g, ''), x.style, x.weight, x.unicodeRange, x.status]);
          const css = await (await fetch('vendor/fonts/fonts.css')).text();
          return { body: getComputedStyle(document.body).fontFamily, h1: getComputedStyle(document.querySelector('.brand h1')).fontFamily,
            sans: window.__labelDesk.renderAddress ? null : null, faces, local: !/https?:/.test(css), css: css.length,
            loaded: ['400 14px Arimo', '700 14px Arimo', 'italic 700 14px Arimo', '400 14px Cousine', '400 14px Tinos', '700 14px "Roboto Condensed"'].map(s => document.fonts.check(s, 'Aa₹')) }; }""")
        check("the app's own text uses the bundled Arimo (not each computer's own font)", f["body"].startswith("Arimo") and f["h1"].startswith("Arimo"), f["body"])
        check("fonts come from the app itself (works offline), and all are loaded before printing, ₹ included", f["local"] and all(f["loaded"]), str(f["loaded"]))
        dz = pg.evaluate("""async () => { await document.fonts.ready; const L = window.__labelDesk; const seen = []; const orig = CanvasRenderingContext2D.prototype.fillText;
          CanvasRenderingContext2D.prototype.fillText = function (t) { seen.push(this.font); return orig.apply(this, arguments); };
          const t = { elements: ['sans', 'cond', 'mono', 'serif'].map((font, i) => ({ id: 'f' + i, type: 'text', text: 'Price ₹ 450', x: 5, y: 5 + i * 10, w: 80, size: 5, font, bold: false, align: 'left', inverse: false })) };
          L.renderTemplate(t, {}); CanvasRenderingContext2D.prototype.fillText = orig; return seen.map(s => s.split('px ')[1].split(',')[0].replace(/"/g, '')); }""")
        check("designer fonts are bundled too: Sans = Arimo, Condensed = Roboto Condensed, Typewriter = Cousine, Serif = Tinos", dz == ["Arimo", "Roboto Condensed", "Cousine", "Tinos"], str(dz))
        check("no script errors", not [e for e in errors if "Failed to load resource" not in e], "; ".join(errors[:3]))
finally:
    server.terminate()
print(f"\n{sum(results)} of {len(results)} checks passed. Pictures are in {OUT}")
sys.exit(0 if all(results) else 1)
