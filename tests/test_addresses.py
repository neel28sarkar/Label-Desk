"""Checks the address book and the sender details in the built app (web/), with a simulated printer.

Run:  python3 source/build.py && python3 source/tests/test_addresses.py

Adds addresses by hand, imports Excel (.xlsx), CSV, JSON, XML, Excel 2003 XML and contacts (.vcf), searches,
prints ticked addresses and decodes what the printer received: receiver on top in the chosen share of the
label, sender below, text as large as fits, nothing inside the 5 mm margin. Labels are saved in tests/output/.
"""
import base64, json, pathlib, re, subprocess, sys, tempfile, time
from playwright.sync_api import sync_playwright
from PIL import Image
import openpyxl

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "output"; OUT.mkdir(exist_ok=True)
URL = "http://127.0.0.1:8766/web/"
from sim import MOCK, decode, ink_rows, divider_y, bbox, W, H, M   # simulated printer, label decoder

results = []
def check(name, ok, detail=""):
    results.append(ok); print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))

def make_files(d):
    d = pathlib.Path(d)
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Customers"
    ws.append(["Company Name", "Receiver's Name", "Contact Number *", "Alternate Number", "Address Line 1", "Address Line 2", "City / Town / District / Village *", "Pincode / Zipcode", "State *", "Country *", "GSTIN", "Email"])
    ws.append([None, "Priya Sharma", 9876543210, None, "12, Rose Villa, MG Road", "Near City Mall", "Pune", 411001, "Maharashtra", None, None, "priya@example.com"])
    ws.append(["Verma Traders", "Rahul Verma", "+91 90003 22233", "0120-4567890", "Flat 5B, Sunrise Towers", "Sector 18", "Noida", 201301, "Uttar Pradesh", "India", "09aaacv1234f1z5", ""])
    ws.append([None, "Anita Desai", None, None, "44 Park Street", None, "Kolkata", 700016, "West Bengal", "India", None, ""])
    ws.append([None] * 12)
    wb.save(d / "customers.xlsx")
    (d / "more.csv").write_text("Name,Company,Address,City,PIN,Phone\nSuresh Iyer,Iyer Traders,\"7 Temple Road\nMylapore\",Chennai,600004,+91 90004 12345\nPriya Sharma,,\"12, Rose Villa, MG Road\nNear City Mall\",Pune,411001,9876543210\n", encoding="utf-8")
    (d / "book.json").write_text(json.dumps({"addresses": [{"name": "Kavya Rao", "address": ["2nd Cross, Indiranagar"], "city": "Bengaluru", "pincode": "560038", "phone": "9000711122"}]}), encoding="utf-8")
    (d / "book.xml").write_text("<?xml version='1.0'?><contacts><contact><FullName>Imran Khan</FullName><Street>Banjara Hills Road 3</Street><City>Hyderabad</City><Zip>500034</Zip><Tel>9000612345</Tel></contact>"
                                "<contact><FullName>Meera Nair</FullName><Street>MG Road</Street><City>Kochi</City><Zip>682016</Zip><Tel>9000512345</Tel></contact></contacts>", encoding="utf-8")
    (d / "excel2003.xml").write_text("<?xml version='1.0'?><Workbook xmlns='urn:schemas-microsoft-com:office:spreadsheet' xmlns:ss='urn:schemas-microsoft-com:office:spreadsheet'><Worksheet ss:Name='S'><Table>"
                                     "<Row><Cell><Data ss:Type='String'>Name</Data></Cell><Cell><Data ss:Type='String'>Address</Data></Cell><Cell><Data ss:Type='String'>City</Data></Cell><Cell><Data ss:Type='String'>PIN</Data></Cell></Row>"
                                     "<Row><Cell><Data ss:Type='String'>Gurpreet Singh</Data></Cell><Cell><Data ss:Type='String'>Model Town</Data></Cell><Cell><Data ss:Type='String'>Ludhiana</Data></Cell><Cell><Data ss:Type='Number'>141002</Data></Cell></Row>"
                                     "</Table></Worksheet></Workbook>", encoding="utf-8")
    (d / "phone.vcf").write_text("BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Deepak Joshi\r\nORG:Joshi Jewellers;\r\nTEL;TYPE=CELL:+91 90002 11111\r\nADR;TYPE=WORK:;;Market Road\\, Shop 9;Mumbai;Maharashtra;400002;India\r\nEND:VCARD\r\n", encoding="utf-8")
    (d / "old.xls").write_bytes(b"\xd0\xcf\x11\xe0not really")
    return d

server = subprocess.Popen([sys.executable, "-m", "http.server", "8766", "--bind", "127.0.0.1", "-d", str(ROOT)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1)
try:
    with sync_playwright() as p, tempfile.TemporaryDirectory() as tmp:
        files = make_files(tmp)
        br = p.chromium.launch(); ctx = br.new_context(viewport={"width": 1280, "height": 1000}, accept_downloads=True); ctx.add_init_script(MOCK)
        pg = ctx.new_page(); errors = []
        pg.on("pageerror", lambda e: errors.append(str(e))); pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        pg.goto(URL); pg.wait_for_timeout(1200)
        pg.click("#tab-addr"); pg.wait_for_timeout(300)
        check("Addresses tab opens with an empty book and an example label", "No addresses yet" in pg.text_content("#abList") and "example" in pg.text_content("#stageTitle") and pg.is_disabled("#btnPrint"),
              pg.text_content("#stageTitle"))

        # the sender's own details, in Settings
        pg.click("#tab-printer")
        check("Settings tab has the sender's details, Country already India", pg.text_content("#tab-printer") == "Settings" and pg.input_value("#snd-country") == "India")
        check("From details off by default", not pg.is_checked("#sndUse") and not pg.is_visible("#snd-company"))
        pg.check("#sndUse")
        for k, v in {"company": "Sample Traders", "phone": "90000 00000", "address": "14, Lake View Road\nBallygunge", "city": "Kolkata", "state": "West Bengal", "pin": "700019", "gstin": "19abcde1234f1z5"}.items(): pg.fill("#snd-" + k, v)
        pg.click("#sndSave"); pg.wait_for_timeout(200)
        snd = pg.evaluate("window.__labelDesk.sender")
        check("sender saved (GSTIN in capitals)", snd["company"] == "Sample Traders" and snd["gstin"] == "19ABCDE1234F1Z5", json.dumps(snd))
        pg.click("#tab-addr"); pg.wait_for_timeout(200)
        check("Addresses tab shows who the sender is", "From: Sample Traders, Kolkata" in pg.text_content("#abSenderInfo"), pg.text_content("#abSenderInfo"))
        # a receiver by hand: required fields enforced
        pg.click("#abNew")
        for k, v in {"company": "Mehta Gems Pvt Ltd", "branch": "Opera House Branch", "name": "Rohan Mehta", "address": "Shop 21, Opera House\nCharni Road", "city": "Mumbai", "state": "Maharashtra", "pin": "400004", "gstin": "27aabcm1234d1z9"}.items(): pg.fill("#ab-" + k, v)
        pg.click("#abSave"); pg.wait_for_timeout(200)
        order = pg.evaluate("[...document.querySelectorAll('#abForm .field > span')].map(s => s.textContent.replace(' *', ''))")
        check("form fields in the order asked for", order == ["Company name", "Branch", "Receiver’s name", "Address", "City / Town / District", "Pincode / Zipcode", "State", "Country", "GSTIN", "Phone number", "Alternate number"], str(order))
        blocked = pg.locator("#abList .abrow").count() == 0 and "Phone number" in pg.text_content("#toast") and pg.locator("#abForm .field.bad").count() == 1
        pg.fill("#ab-phone", "90001 12345"); pg.fill("#ab-phone2", "022 2363 0000"); pg.click("#abSave"); pg.wait_for_timeout(300)
        check("new address: phone number required, then saved (Country filled in as India)", blocked and pg.locator("#abList .abrow").count() == 1 and pg.evaluate("window.__labelDesk.book[0].country") == "India",
              pg.text_content("#abCount"))

        def load(name):
            pg.set_input_files("#abFile", str(files / name)); pg.wait_for_timeout(700); return pg.text_content("#toast")
        t = load("customers.xlsx")
        check("Excel (.xlsx) import: columns matched by name, empty row skipped, incomplete ones counted", "3 addresses added" in t and "1 missing required details" in t, t)
        a = pg.evaluate("window.__labelDesk.book.find(a => a.name === 'Priya Sharma')")
        check("…address lines joined, pincode and phone kept, Country defaults to India", a and a["address"] == "12, Rose Villa, MG Road\nNear City Mall" and a["pin"] == "411001" and a["phone"] == "9876543210" and a["country"] == "India", json.dumps(a))
        v = pg.evaluate("window.__labelDesk.book.find(a => a.name === 'Rahul Verma')")
        check("…alternate number and GSTIN columns", v and v["phone2"] == "0120-4567890" and v["gstin"] == "09AAACV1234F1Z5" and v["company"] == "Verma Traders", json.dumps(v))
        check("…the one without a contact number is marked Incomplete", pg.locator(".abrow", has_text="Anita Desai").locator(".tag.miss").count() == 1)
        t = load("more.csv")
        check("CSV import: duplicates skipped", "1 address added" in t and "1 already in the book" in t, t)
        t = load("book.json"); check("JSON import", "1 address added" in t, t)
        t = load("book.xml"); check("XML import (any repeating element)", "2 addresses added" in t, t)
        t = load("excel2003.xml"); check("Excel 2003 XML import", "1 address added" in t, t)
        t = load("phone.vcf"); d = pg.evaluate("window.__labelDesk.book.find(a => a.name === 'Deepak Joshi')")
        check("contacts (.vcf) import", "1 address added" in t and d and d["city"] == "Mumbai" and d["company"] == "Joshi Jewellers" and d["pin"] == "400002", t)
        t = load("old.xls"); check("old .xls: clear message to save as .xlsx or CSV", "Save As" in t, t)
        pg.click("summary:has-text('Paste rows from Excel')")
        pg.fill("#abPaste", "Name\tAddress\tCity\tPIN\tPhone\nLata Kulkarni\tFC Road\tPune\t411004\t9000800000")
        pg.click("#abPasteAdd"); pg.wait_for_timeout(300)
        total = pg.evaluate("window.__labelDesk.book.length")
        check("rows pasted from Excel", "1 address added" in pg.text_content("#toast") and total == 11, f"{total} addresses in the book")

        pg.fill("#abSearch", "411001"); pg.wait_for_timeout(150); n1 = pg.locator("#abList .abrow").count()
        pg.fill("#abSearch", "pune lata"); pg.wait_for_timeout(150); n2 = pg.locator("#abList .abrow").count()
        pg.fill("#abSearch", "mehta gems"); pg.wait_for_timeout(150); n3 = pg.locator("#abList .abrow").count()
        check("search by PIN, by several words, by company", (n1, n2, n3) == (1, 1, 1), f"{n1}, {n2}, {n3}")

        # print: one receiver, sender below, receiver gets 3/4
        pg.locator("#abList .abrow .who").first.click(); pg.wait_for_timeout(200)
        pg.click("#btnConnect"); pg.wait_for_timeout(500)
        pg.fill("#abSearch", ""); pg.wait_for_timeout(150)
        for nm in ["Rohan Mehta", "Priya Sharma"]: pg.locator(".abrow", has_text=nm).locator("input[type=checkbox]").check()
        pg.wait_for_timeout(200)
        check("print button counts the ticked addresses", pg.text_content("#btnPrint") == "Print 2 labels", pg.text_content("#btnPrint"))
        pg.evaluate("window.__chunks = []"); pg.click("#btnPrint"); pg.wait_for_selector("#progress", state="hidden", timeout=30000)
        imgs = decode(base64.b64decode(pg.evaluate("__dump()")))
        for i, im in enumerate(imgs): im.save(OUT / f"address_{i + 1}.png")
        ok = len(imgs) == 2
        dv = [divider_y(im) for im in imgs]
        inner_h = H - 2 * M
        check("two labels, receiver on top with 3/4 of the label, then the dividing line", ok and all(d and abs(d - (M + inner_h * 0.75)) <= 4 for d in dv), f"line at {dv} (expected about {M + inner_h * 0.75:.0f})")
        bb = [Image.eval(im, lambda v: 255 - v).getbbox() for im in imgs]
        check("nothing printed inside the 5 mm margin", all(b[0] >= M and b[1] >= M and b[2] <= W - M and b[3] <= H - M for b in bb), str(bb))
        top = [bbox(im, M, d - 2) for im, d in zip(imgs, dv)]; bottom = [bbox(im, d + 3, H - M) for im, d in zip(imgs, dv)]
        fill = [max((t[2] - t[0]) / (W - 2 * M), (t[3] - t[1]) / (d - 2 - M)) for t, d in zip(top, dv)]
        check("receiver printed as large as fits (fills the width or the height of its part)", all(f > 0.9 for f in fill), ", ".join(f"{f:.0%}" for f in fill))
        fill_b = [max((b[2] - b[0]) / (W - 2 * M), (b[3] - b[1]) / (H - M - d - 3)) for b, d in zip(bottom, dv)]
        check("sender printed as large as fits in its part", all(f > 0.85 for f in fill_b), ", ".join(f"{f:.0%}" for f in fill_b))

        pg.select_option("#abShare", "0.5"); pg.evaluate("window.__chunks = []"); pg.click("#btnPrint"); pg.wait_for_selector("#progress", state="hidden", timeout=30000)
        half = decode(base64.b64decode(pg.evaluate("__dump()"))); d2 = divider_y(half[0]); half[0].save(OUT / "address_half.png")
        check("receiver share 1/2 moves the line to the middle", abs(d2 - (M + inner_h * 0.5)) <= 4, f"line at {d2}")
        pg.uncheck("#abUseSender"); pg.locator(".abrow", has_text="Priya Sharma").locator("input[type=checkbox]").uncheck()
        pg.evaluate("window.__chunks = []"); pg.click("#btnPrint"); pg.wait_for_selector("#progress", state="hidden", timeout=30000)
        solo = decode(base64.b64decode(pg.evaluate("__dump()"))); solo[0].save(OUT / "address_no_sender.png")
        sb = Image.eval(solo[0], lambda v: 255 - v).getbbox()
        check("sender switched off: one label, the receiver uses the whole label", len(solo) == 1 and divider_y(solo[0]) is None and (sb[2] - sb[0] > (W - 2 * M) * 0.9 or sb[3] - sb[1] > inner_h * 0.9), str(sb))

        fonts = pg.evaluate("""() => { const seen = []; const orig = CanvasRenderingContext2D.prototype.fillText;
          CanvasRenderingContext2D.prototype.fillText = function (t, ...r) { seen.push([t, this.font]); return orig.call(this, t, ...r); };
          const L = window.__labelDesk; L.renderAddress(L.book.find(a => a.name === 'Rohan Mehta'), L.sender, 0.75);
          CanvasRenderingContext2D.prototype.fillText = orig; return seen.filter(([t]) => t.startsWith('Ph:')).map(([t, f]) => f); }""")
        lines = pg.evaluate("""() => { const seen = []; const orig = CanvasRenderingContext2D.prototype.fillText;
          CanvasRenderingContext2D.prototype.fillText = function (t, ...r) { seen.push(t); return orig.call(this, t, ...r); };
          const L = window.__labelDesk; L.renderAddress(L.book.find(a => a.name === 'Rohan Mehta'), null, 0.75);
          CanvasRenderingContext2D.prototype.fillText = orig; return seen.join(' | '); }""").replace("\u00a0", " ")
        want = ["Mehta Gems Pvt Ltd", "Opera House Branch", "Rohan Mehta", "Shop 21", "Mumbai - 400004", "Maharashtra, India", "GSTIN", "Ph: 90001"]
        pos = [lines.find(w) for w in want]
        check("label prints in the order asked for: company, branch, name, address, city - pincode, state, GSTIN, phone last", all(p >= 0 for p in pos) and pos == sorted(pos), lines)
        drawn = pg.evaluate("""() => { const seen = []; const orig = CanvasRenderingContext2D.prototype.fillText;
          CanvasRenderingContext2D.prototype.fillText = function (t, x, ...r) { seen.push([t, this.font, this.textAlign, x]); return orig.call(this, t, x, ...r); };
          const L = window.__labelDesk; L.renderAddress(L.book.find(a => a.name === 'Rohan Mehta'), null, 0.75);
          CanvasRenderingContext2D.prototype.fillText = orig; return seen; }""")
        b_line = [r for r in drawn if r[0] == "Opera House Branch"]
        check("branch on its own line, bold italic, centred", len(b_line) == 1 and b_line[0][1].startswith("italic") and ("700" in b_line[0][1] or "bold" in b_line[0][1]) and b_line[0][2] == "center" and abs(b_line[0][3] - 813 / 2) < 2
              and all(r[2] == "left" for r in drawn if r[0] not in ("Opera House Branch", "TO")), str(b_line))
        bare = pg.evaluate("""() => { const seen = []; const orig = CanvasRenderingContext2D.prototype.fillText;
          CanvasRenderingContext2D.prototype.fillText = function (t, ...r) { seen.push(t); return orig.call(this, t, ...r); };
          const only = { company: '', branch: '', name: '', address: 'Market Road', city: 'Mumbai', pin: '', state: '', country: 'India', gstin: '', phone: '90002 11111', phone2: '' };
          window.__labelDesk.renderAddress(only, { company: 'Sample Traders', branch: '', name: '', address: '14 Lake View Road', city: 'Kolkata', pin: '', state: 'West Bengal', country: '', gstin: '', phone: '', phone2: '' }, 0.75);
          CanvasRenderingContext2D.prototype.fillText = orig; return seen; }""")
        flat = " | ".join(bare).replace("\u00a0", " ")
        check("blank fields are skipped on the label (no empty lines, no 'GSTIN:' or 'Ph:' without a value, no stray dash or comma)",
              bare == ["TO", "Market Road", "Mumbai", "India", "Ph: 90002 11111", "FROM", "Sample Traders", "14 Lake View Road", "Kolkata", "West Bengal"] or
              (all(t.strip() for t in bare) and "GSTIN" not in flat and not any(t.rstrip().endswith((" -", ",")) for t in bare) and flat.count("Ph:") == 1), flat)
        check("phone numbers printed in bold (receiver and sender), in the bundled Arimo (Arial's widths)", len(fonts) == 2 and all((f.startswith("700 ") or f.startswith("bold ")) and f.split("px ")[1].startswith("Arimo") for f in fonts), str(fonts))
        # edit, export, delete, keep after reload
        pg.locator(".abrow", has_text="Rohan Mehta").locator(".ed").click(); pg.fill("#ab-phone", "90001 99999"); pg.click("#abSave"); pg.wait_for_timeout(200)
        check("edit an address", pg.evaluate("window.__labelDesk.book.find(a => a.name === 'Rohan Mehta').phone") == "90001 99999")
        with pg.expect_download() as dl: pg.click("#abTemplate")
        tfile = pathlib.Path(tmp) / "template.xlsx"; tfile.write_bytes(pathlib.Path(dl.value.path()).read_bytes())
        check("template file name", bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}_Label Desk address template\.xlsx", dl.value.suggested_filename)), dl.value.suggested_filename)
        tpl = openpyxl.load_workbook(tfile); ws = tpl.worksheets[0]
        heads = [c.value for c in ws[1]]
        check("Excel template: the columns asked for, required ones marked, a How to fill sheet, columns kept as text",
              heads == ["Company Name", "Branch", "Receiver's Name", "Address *", "City / Town / District *", "Pincode / Zipcode", "State *", "Country *", "GSTIN", "Phone Number *", "Alternate Number"]
              and tpl.sheetnames == ["Addresses", "How to fill"] and ws.column_dimensions["G"].width > 10 and ws.max_row == 1, str(heads))
        # fill the template as Excel would and load it back
        ws.append(["Joshi Jewellers", "", "Deepak Joshi", "Market Road, Shop 9", "Mumbai", "400002", "Maharashtra", "India", "27AAAPJ1234K1Z2", "+91 90002 11111", ""])
        filled = pathlib.Path(tmp) / "filled.xlsx"; tpl.save(filled)
        pg.set_input_files("#abFile", str(filled)); pg.wait_for_timeout(600)
        check("the filled-in template loads (contact already in the book is skipped)", "1 already in the book" in pg.text_content("#toast"), pg.text_content("#toast"))
        with pg.expect_download() as dl: pg.click("#abExportXlsx")
        xlsx_export = pathlib.Path(tmp) / "export.xlsx"; xlsx_export.write_bytes(pathlib.Path(dl.value.path()).read_bytes())
        ex = openpyxl.load_workbook(xlsx_export).worksheets[0]
        rows = [[c.value for c in r] for r in ex.iter_rows(min_row=2)]
        rm = next(r for r in rows if r[2] == "Rohan Mehta")
        check("export to Excel: every address, numbers kept as typed", len(rows) == 11 and rm[1] == "Opera House Branch" and rm[9] == "90001 99999" and rm[10] == "022 2363 0000" and rm[3] == "Shop 21, Opera House\nCharni Road", f"{len(rows)} rows")
        with pg.expect_download() as dl: pg.click("#abExportJson")
        js = json.loads(pathlib.Path(dl.value.path()).read_text())
        check("export JSON (addresses and the sender)", len(js["addresses"]) == 11 and js["sender"]["company"] == "Sample Traders")
        pg.locator(".abrow", has_text="Lata Kulkarni").locator(".ed").click(); pg.click("#abDel"); pg.click("#abDel"); pg.wait_for_timeout(200)
        check("delete an address (tap twice)", pg.evaluate("window.__labelDesk.book.length") == 10)
        pg.reload(); pg.wait_for_timeout(1200); pg.click("#tab-addr"); pg.wait_for_timeout(300)
        check("address book, sender and layout kept after reopening", pg.locator("#abList .abrow").count() == 10 and pg.input_value("#abShare") == "0.5" and pg.evaluate("window.__labelDesk.sender.company") == "Sample Traders")

        # a fresh browser: re-importing the export restores the book
        ctx2 = br.new_context(); ctx2.add_init_script(MOCK); p2 = ctx2.new_page(); p2.goto(URL); p2.wait_for_timeout(1000); p2.click("#tab-addr")
        p2.set_input_files("#abFile", str(xlsx_export)); p2.wait_for_timeout(600)
        check("the Excel export loads back in", p2.evaluate("window.__labelDesk.book.length") == 11, p2.text_content("#toast"))
        pg.screenshot(path=str(OUT / "address_book.png"))
        check("no script errors", not [e for e in errors if "Failed to load resource" not in e], "; ".join(errors[:3]))
finally:
    server.terminate()
print(f"\n{sum(results)} of {len(results)} checks passed. Labels are in {OUT}")
sys.exit(0 if all(results) else 1)
