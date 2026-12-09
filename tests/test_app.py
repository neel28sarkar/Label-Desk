"""End-to-end check of the built app with a simulated Bluetooth printer (no real printer needed).

Setup once:   pip3 install playwright pillow && python3 -m playwright install chromium
Run:          python3 source/build.py && python3 source/tests/test_app.py

It serves web/ on http://127.0.0.1:8765, then checks: install readiness, offline mode, share-to-app,
connecting, the 4 x 6 in default, printing several PDFs and images at once with 5 mm margins and
largest-fit rotation, the designer with table rows, the status reply, and that the bytes sent to the
printer decode back into the expected label images (saved in source/tests/output/).
"""
import base64, pathlib, re, subprocess, sys, time
from playwright.sync_api import sync_playwright
from PIL import Image, ImageDraw

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
OUTDIR = HERE / "output"; OUTDIR.mkdir(exist_ok=True)
PDF = HERE / "test_label.pdf"
URL = "http://127.0.0.1:8765/web/"

# Fake printers. "aiyin": BLE service 18f0 (write 2af1, notify 2af0).
# "ivt": the FF00 module Label Expert talks to: write FF02, replies FF01, flow control FF03 ([01 n] credits, [02 lo hi] packet size).
# "issc": the 49535343 module: write 8841, replies 1E4D; Label Expert sends 182-byte acknowledged packets.
MOCK_TEMPLATE = r"""
(() => {
  const KIND = '%KIND%', REMEMBER = %REMEMBER%, MAXW = %MAXW%;
  window.__chunks = []; window.__flow = { violations: 0, sizes: [], withResponse: 0, withoutResponse: 0, refused: 0 }; window.__chooser = 0; window.__connects = 0;
  const replies = [], flowListeners = [];
  const notify = (ls, bytes) => ls.forEach(f => f({ target: { value: new DataView(Uint8Array.from(bytes).buffer) } }));
  let credits = 0;
  const rec = (v, resp) => { const u = v instanceof Uint8Array ? v : new Uint8Array(v.buffer || v);
    if (!device.gatt.connected) throw new DOMException('GATT Server is disconnected.', 'NetworkError');
    if (MAXW && u.length > MAXW) { window.__flow.refused++; throw new DOMException('Value too long', 'NotSupportedError'); }
    window.__chunks.push(Array.from(u));
    window.__flow.sizes.push(u.length); if (resp) window.__flow.withResponse++; else window.__flow.withoutResponse++;
    if (KIND === 'ivt') { credits--; if (credits < 0) window.__flow.violations++; setTimeout(() => { credits++; notify(flowListeners, [1, 1]); }, 2); }
    if (u.length === 3 && u[0] === 0x1b && u[1] === 0x21 && u[2] === 0x3f) setTimeout(() => notify(replies, [0]), 50); };
  const U = s => s.length === 4 ? '0000' + s + '-0000-1000-8000-00805f9b34fb' : s;
  const ids = { aiyin: ['18f0', '2af1', '2af0'], ivt: ['ff00', 'ff02', 'ff01'],
    issc: ['49535343-fe7d-4ae5-8fa9-9fafd205e455', '49535343-8841-43f4-a8d4-ecbe34729bb3', '49535343-1e4d-4bd9-ba61-23c647249616'] }[KIND];
  const cWrite = { uuid: U(ids[1]), properties: { write: true, writeWithoutResponse: true },
    writeValueWithoutResponse: async v => rec(v, false), writeValueWithResponse: async v => { await new Promise(r => setTimeout(r, 1)); rec(v, true); }, writeValue: async v => rec(v, true) };
  const cNotify = { uuid: U(ids[2]), properties: { notify: true }, startNotifications: async function () { return this; }, addEventListener: (t, f) => replies.push(f) };
  const chars = [cWrite, cNotify];
  if (KIND === 'ivt') chars.push({ uuid: U('ff03'), properties: { notify: true, write: true },
    startNotifications: async function () { setTimeout(() => { notify(flowListeners, [2, 120, 0]); credits = 4; notify(flowListeners, [1, 4]); }, 30); return this; },
    addEventListener: (t, f) => flowListeners.push(f) });
  const svc = { uuid: U(ids[0]), getCharacteristics: async () => chars };
  const server = { getPrimaryServices: async () => [svc],
    getPrimaryService: async u => { if (u === svc.uuid) return svc; throw new DOMException('No such service', 'NotFoundError'); } };
  const gone = new Set();
  const device = { id: 'sim-printer-1', name: 'Simulated printer',
    gatt: { connected: false, async connect() { if (window.__offline) { await new Promise(r => setTimeout(r, 200)); if (window.__offline) throw new DOMException('Connection failed', 'NetworkError'); }
      this.connected = true; window.__connects++; return server; },
      disconnect() { const was = this.connected; this.connected = false; if (was) setTimeout(() => gone.forEach(f => f({ target: device })), 0); } },
    addEventListener(t, f) { if (t === 'gattserverdisconnected') gone.add(f); }, removeEventListener(t, f) { if (t === 'gattserverdisconnected') gone.delete(f); } };
  window.__drop = () => device.gatt.disconnect();          // the printer goes to sleep or out of range
  const bt = { requestDevice: async () => { window.__chooser++; return device; }, getAvailability: async () => true };
  if (REMEMBER) bt.getDevices = async () => [device];
  Object.defineProperty(navigator, 'bluetooth', { configurable: true, value: bt });
  window.__dump = () => { const n = window.__chunks.reduce((s, c) => s + c.length, 0), all = new Uint8Array(n); let o = 0; for (const c of window.__chunks) { all.set(c, o); o += c.length; } window.__chunks = []; let s = ''; for (let i = 0; i < all.length; i += 0x8000) s += String.fromCharCode.apply(null, all.subarray(i, i + 0x8000)); return btoa(s); };
})();
"""
def mock(kind="aiyin", remember=False, maxw=0):
    return MOCK_TEMPLATE.replace("%KIND%", kind).replace("%REMEMBER%", "true" if remember else "false").replace("%MAXW%", str(maxw))
MOCK = mock()

W_DOTS, H_DOTS, MARGIN = 813, 1219, 40          # 4 x 6 in at 203 dpi; 5 mm = 40 dots
boxes = {}                                        # tag -> list of content bounding boxes

images = {}                                       # tag -> decoded label images, in print order

def decode(raw, tag):
    """Turn a TSPL byte stream back into PNGs, one per printed label (CLS ... BITMAP/BAR ... PRINT), the way the
    printer draws it. Returns (text commands, label count)."""
    i, n, cmds, img = 0, 0, [], None
    new = lambda: Image.new("L", (W_DOTS, H_DOTS), 255)
    while i < len(raw):
        if raw.startswith(b"BITMAP ", i):
            m = re.match(rb"BITMAP (\d+),(\d+),(\d+),(\d+),(\d+),", raw[i:i + 60])
            x, y, wb, h, _ = map(int, m.groups()); start = i + m.end(); data = raw[start:start + wb * h]
            img = img or new(); px = img.load()
            for r in range(h):
                for b in range(wb):
                    byte = data[r * wb + b]
                    for k in range(8):
                        xx, yy = x + b * 8 + k, y + r
                        if xx < W_DOTS and yy < H_DOTS: px[xx, yy] = 255 if byte & (0x80 >> k) else 0   # mode 0 overwrites
            cmds.append(f"BITMAP {x},{y},{wb},{h}")
            i = start + wb * h
        else:
            j = raw.find(b"\r\n", i)
            if j < 0: break
            c = raw[i:j].decode("latin1"); cmds.append(c); i = j + 2
            if c == "CLS": img = new()
            elif c.startswith("BAR "):
                x, y, w, h = map(int, c[4:].split(",")); img = img or new(); img.paste(0, (x, y, x + w, y + h))
            elif c.startswith("PRINT "):
                img = img or new(); n += 1; img.save(OUTDIR / f"{tag}_{n}.png")
                images.setdefault(tag, []).append(img)
                boxes.setdefault(tag, []).append(Image.eval(img, lambda v: 255 - v).getbbox()); img = None
    return [c for c in cmds if c], n

results = []
def check(name, ok, detail=""):
    results.append(ok); print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))

server = subprocess.Popen([sys.executable, "-m", "http.server", "8765", "--bind", "127.0.0.1", "-d", str(ROOT)],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1)
try:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1280, "height": 900}); ctx.add_init_script(MOCK)
        page = ctx.new_page(); errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(URL); page.wait_for_timeout(1500)
        page.evaluate("navigator.serviceWorker.ready"); page.reload(); page.wait_for_timeout(1200)
        check("offline worker active", page.evaluate("!!navigator.serviceWorker.controller"))
        cdp = ctx.new_cdp_session(page)
        errs = cdp.send("Page.getInstallabilityErrors")["installabilityErrors"]
        check("installable in Chrome/Edge", errs == [], str(errs))

        page.click("#btnConnect"); page.wait_for_timeout(400)
        check("connects to printer", "Simulated printer" in page.text_content("#connText"), page.text_content("#connDetail"))
        page.click("#btnPrint"); page.wait_for_selector("#progress", state="hidden", timeout=60000)
        cmds, n = decode(base64.b64decode(page.evaluate("window.__dump()")), "sample")
        check("prints sample label on 4 x 6 in", n == 1 and "PRINT 1,1" in cmds and cmds[0] == "SIZE 4,6" and cmds[1] == "GAP 0.079,0", ", ".join(cmds[:2]))

        page.click("#tab-printer"); page.click("[data-tool=status]"); page.wait_for_timeout(600)
        check("reads printer status", "ready" in page.text_content("#toast")); page.evaluate("window.__dump()")

        page.click("#tab-design"); page.wait_for_timeout(500)
        page.click("#btnPrint"); page.wait_for_selector("#progress", state="hidden", timeout=60000)
        cmds, n = decode(base64.b64decode(page.evaluate("window.__dump()")), "design")
        check("designer prints one label per row", n == 3 and cmds.count("PRINT 1,1") == 3, f"{n} labels")

        # several files at once: a 2-page PDF, a wide (landscape) image and a tall image
        wide, tall = OUTDIR / "wide-label.png", OUTDIR / "tall-label.png"
        for path, size in ((wide, (1500, 900)), (tall, (600, 1100))):
            im = Image.new("RGB", size, "white"); d = ImageDraw.Draw(im)
            d.rectangle([20, 20, size[0] - 21, size[1] - 21], outline="black", width=12)
            d.line([20, 20, size[0] - 21, size[1] - 21], fill="black", width=10); im.save(path)
        page.click("#tab-file"); page.set_input_files("#fileInput", [str(PDF), str(wide), str(tall)]); page.wait_for_timeout(3000)
        check("opens several files at once", page.locator("#fileList .filerow").count() == 3 and "4 labels" in page.text_content("#fileSummary"),
              page.text_content("#fileSummary"))
        check("margin defaults to 5 mm", page.input_value("#fMargin") == "5")
        page.click("#btnPrint"); page.wait_for_selector("#progress", state="hidden", timeout=90000)
        cmds, n = decode(base64.b64decode(page.evaluate("window.__dump()")), "files")
        check("prints every page of every file", n == 4 and cmds.count("PRINT 1,1") == 4, f"{n} labels")
        bx = boxes.get("files", [])
        inside = all(b and b[0] >= MARGIN - 1 and b[1] >= MARGIN - 1 and b[2] <= W_DOTS - MARGIN + 1 and b[3] <= H_DOTS - MARGIN + 1 for b in bx)
        check("keeps 5 mm clear on all four sides", inside, str(bx))
        wb, tb = bx[2], bx[3]
        check("turns the wide image to print it largest", (wb[3] - wb[1]) > (wb[2] - wb[0]) and (wb[3] - wb[1]) >= H_DOTS - 2 * MARGIN - 6, str(wb))
        check("fills the width with the tall image", (tb[2] - tb[0]) >= W_DOTS - 2 * MARGIN - 6 or (tb[3] - tb[1]) >= H_DOTS - 2 * MARGIN - 6, str(tb))

        pdf_b64 = base64.b64encode(PDF.read_bytes()).decode()
        page.evaluate("""async b64 => { const bin = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
            const fd = new FormData(); fd.append('file', new File([bin], 'shared-label.pdf', {type: 'application/pdf'}));
            fd.append('file', new File([bin], 'second-label.pdf', {type: 'application/pdf'}));
            await fetch('share-target', {method: 'POST', body: fd, redirect: 'manual'}); }""", pdf_b64)
        page.goto(URL + "?shared=1"); page.wait_for_timeout(2500)
        names = page.locator("#fileList .nm").all_text_contents()
        check("receives shared PDFs (Android share)", names == ["shared-label.pdf", "second-label.pdf"], str(names))

        ctx.set_offline(True); page.reload(); page.wait_for_timeout(1500)
        check("works offline", page.evaluate("!!window.pdfjsLib && !!window.JsBarcode && !!window.qrcode") and page.title() == "Label Desk")
        ctx.set_offline(False)
        # the two Bluetooth modules Label Expert supports
        for kind in ("ivt", "issc"):
            c2 = browser.new_context(viewport={"width": 1280, "height": 900}); c2.add_init_script(mock(kind))
            pg = c2.new_page(); pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(URL); pg.wait_for_timeout(1200)
            pg.click("#btnConnect"); pg.wait_for_timeout(600)
            pg.click("#btnPrint"); pg.wait_for_selector("#progress", state="hidden", timeout=180000)
            cmds, n = decode(base64.b64decode(pg.evaluate("window.__dump()")), "module_" + kind)
            flow = pg.evaluate("window.__flow"); sizes = flow["sizes"]
            if kind == "ivt":
                check("FF00 printer: waits for credits, uses its packet size", n == 1 and flow["violations"] == 0 and max(sizes) == 120 and flow["withResponse"] == 0,
                      f'{len(sizes)} packets, max {max(sizes)} bytes, {flow["violations"]} sent without credit')
            else:
                check("49535343 printer: 182-byte acknowledged packets", n == 1 and max(sizes) == 182 and flow["withoutResponse"] == 0,
                      f'{len(sizes)} packets, max {max(sizes)} bytes')
            c2.close()
        # compact sending: the same dots as one plain bitmap, with far fewer bytes
        def encode_both(pg, how):
            return pg.evaluate('''async how => { const L = window.__labelDesk; let c;
                if (how === 'design') c = L.renderTemplate(L.tpl, { item: 'Kraft paper bag with twisted handle', size: '10 x 12 x 4 in', qty: '250', batch: 'B-2410-07', sku: 'PB-KR-1012', n: '1', total: '3', date: '27-10-2026' }).canvas;
                else c = await L.composeFilePage(1);
                const m = L.toMono(c, { threshold: 150 }), b64 = u => { let s = ''; for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000)); return btoa(s); };
                L.S.compact = true; const a = L.encodeLabel(m, 1); L.S.compact = false; const p = L.encodeLabel(m, 1); L.S.compact = true;
                return [b64(a), b64(p)]; }''', how)
        c3 = browser.new_context(viewport={"width": 1280, "height": 900}); c3.add_init_script(mock()); pg = c3.new_page()
        pg.goto(URL); pg.wait_for_timeout(1200)
        for how in ("sample", "design"):
            a, p_ = (base64.b64decode(x) for x in encode_both(pg, how))
            _, na = decode(a, "compact_" + how); _, np_ = decode(p_, "plain_" + how)
            same = na == np_ == 1 and images["compact_" + how][0].tobytes() == images["plain_" + how][0].tobytes()
            check(f"compact {how} label prints dot-for-dot the same", same, f"{len(a) // 1024} KB instead of {len(p_) // 1024} KB")
            check(f"compact {how} label sends under half the data", len(a) < len(p_) * 0.5, f"{100 * len(a) // len(p_)}% of before")
        pg.set_input_files("#fileInput", [str(PDF)]); pg.wait_for_timeout(2000)
        a, p_ = (base64.b64decode(x) for x in encode_both(pg, "file"))
        decode(a, "compact_pdf"); decode(p_, "plain_pdf")
        check("compact PDF label prints dot-for-dot the same", images["compact_pdf"][0].tobytes() == images["plain_pdf"][0].tobytes(),
              f"{len(a) // 1024} KB instead of {len(p_) // 1024} KB")
        c3.close()

        # automatic connection
        c4 = browser.new_context(viewport={"width": 1280, "height": 900}); c4.add_init_script(mock())
        pg = c4.new_page(); pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(URL); pg.wait_for_timeout(1200)
        pg.click("#btnConnect"); pg.wait_for_timeout(500)
        pg.evaluate("window.__drop()"); pg.wait_for_timeout(300)
        dropped = "disconnected" in pg.text_content("#connText") or "Reconnect" in pg.text_content("#connText")
        pg.wait_for_selector("#connChip[data-state='on']", timeout=8000)
        check("reconnects by itself after the printer drops", dropped and pg.evaluate("window.__chooser") == 1, pg.text_content("#connText"))
        pg.evaluate("window.__offline = true; window.__drop()"); pg.wait_for_timeout(2500)
        pg.evaluate("window.__offline = false; window.__chunks = []")
        pg.click("#btnPrint"); pg.wait_for_selector("#progress", state="hidden", timeout=60000)
        cmds, n = decode(base64.b64decode(pg.evaluate("window.__dump()")), "after_drop")
        check("Print reconnects without asking to choose the printer again", n == 1 and pg.evaluate("window.__chooser") == 1, f"{n} label, chooser opened {pg.evaluate('window.__chooser')} time(s)")
        check("shows the one-time tip where the browser can't remember printers", pg.is_visible("#rememberTip") and "enable-web-bluetooth-new-permissions-backend" in pg.text_content("#rememberTip"))
        pg.click("#btnDisconnect"); pg.wait_for_timeout(2500)
        check("stays disconnected after pressing Disconnect", pg.evaluate("document.querySelector('#connChip').dataset.state") == "off" and pg.evaluate("window.__connects") >= 3)
        c4.close()

        c5 = browser.new_context(viewport={"width": 1280, "height": 900}); c5.add_init_script(mock(remember=True))
        pg = c5.new_page(); pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(URL); pg.wait_for_timeout(1000)
        pg.click("#btnConnect"); pg.wait_for_timeout(500)
        pg.reload(); pg.wait_for_selector("#connChip[data-state='on']", timeout=8000)
        check("reconnects when Label Desk is opened again", pg.evaluate("window.__chooser") == 0 and pg.is_hidden("#rememberTip"), pg.text_content("#connText"))
        c5.close()

        # a link that refuses big packets: step down once and keep the size, instead of 20-byte packets
        c6 = browser.new_context(viewport={"width": 1280, "height": 900}); c6.add_init_script(mock(maxw=100))
        pg = c6.new_page(); pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(URL); pg.wait_for_timeout(1200)
        pg.click("#btnConnect"); pg.wait_for_timeout(500)
        pg.click("#btnPrint"); pg.wait_for_selector("#progress", state="hidden", timeout=60000)
        cmds, n = decode(base64.b64decode(pg.evaluate("window.__dump()")), "small_packets")
        flow = pg.evaluate("window.__flow")
        same = n == 1 and images["small_packets"][0].tobytes() == images["sample"][0].tobytes()
        sizes = flow["sizes"]          # the first packet is the short setup header; label data follows in 64-byte packets
        check("steps down to the largest packet the link takes", same and flow["refused"] == 2 and max(sizes) <= 100 and sizes.count(64) > 10
              and sum(1 for s in sizes if s < 64) <= 2, f'{sizes.count(64)} packets of 64 bytes, {flow["refused"]} refused')
        c6.close()

        check("no script errors", not [e for e in errors if "Failed to load resource" not in e], "; ".join(errors[:3]))
        browser.close()
finally:
    server.terminate()

print(f"\n{sum(results)} of {len(results)} checks passed. Decoded labels are in {OUTDIR}")
sys.exit(0 if all(results) else 1)
