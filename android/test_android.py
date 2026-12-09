# Runs the page exactly as packed in the APK, with a simulated Android Bluetooth layer (window.LDBle) and printer.
# First: python3 -c "import build_apk; build_apk.stage_web('../web', 'site')"  (from this folder)
import base64, re, subprocess, sys, time, pathlib
from playwright.sync_api import sync_playwright
from PIL import Image
HERE = pathlib.Path(__file__).parent
PDF = str(HERE.parent / "tests" / "test_label.pdf")
MOCK = r"""
(() => {
  const KIND = '%KIND%', MAXW = %MAXW%;
  const MAC = 'C0:FF:EE:12:34:56';
  const U = s => s.length === 4 ? '0000' + s + '-0000-1000-8000-00805f9b34fb' : s;
  const ids = { aiyin: ['18f0', '2af1', '2af0'], ivt: ['ff00', 'ff02', 'ff01'] }[KIND];
  const svcs = [{ uuid: U(ids[0]), chars: [{ uuid: U(ids[1]), props: 4 | 8 }, { uuid: U(ids[2]), props: 16 }].concat(KIND === 'ivt' ? [{ uuid: U('ff03'), props: 16 | 8 }] : []) }];
  window.__sent = []; window.__stats = { choose: 0, connect: 0, refused: 0, violations: 0, sizes: [] };
  let connected = false, credits = 0, remembered = localStorage.getItem('mock.remembered');
  const later = (f, ms = 3) => setTimeout(f, ms);
  const done = (id, ok, payload, n, m) => later(() => window.__ldBle.done(id, ok, payload, n || '', m || ''));
  const b64 = a => btoa(String.fromCharCode(...a));
  const flow = a => later(() => window.__ldBle.changed(MAC, U('ff00'), U('ff03'), b64(a)));
  window.LDBle = {
    remembered: () => remembered || '',
    choose(id) { __stats.choose++; later(() => { remembered = JSON.stringify({ id: MAC, name: 'RapidLabel Neo' }); localStorage.setItem('mock.remembered', remembered); done(id, true, { id: MAC, name: 'RapidLabel Neo' }); }, 40); },
    connect(id, mac) { __stats.connect++; if (window.__off) return done(id, false, null, 'NetworkError', "The printer didn't answer"); later(() => { connected = true; done(id, true, { services: svcs, maxWrite: MAXW }); }, 30); },
    write(id, mac, s, c, data, withResp) {
      if (!connected) return done(id, false, null, 'NetworkError', 'GATT Server is disconnected.');
      const u = Uint8Array.from(atob(data), ch => ch.charCodeAt(0));
      if (u.length > MAXW) { __stats.refused++; return done(id, false, null, 'NotSupportedError', 'too long'); }
      __sent.push(...u); __stats.sizes.push(u.length);
      if (KIND === 'ivt') { credits--; if (credits < 0) __stats.violations++; later(() => { credits++; flow([1, 1]); }, 2); }
      if (u.length === 3 && u[0] === 0x1b && u[1] === 0x21 && u[2] === 0x3f) later(() => window.__ldBle.changed(MAC, U(ids[0]), U(ids[2]), b64([0])), 20);
      done(id, true, null);
    },
    notify(id, mac, s, c, on) { done(id, true, null); if (KIND === 'ivt' && c === U('ff03')) later(() => { flow([2, 120, 0]); credits = 4; flow([1, 4]); }, 20); },
    read(id) { done(id, true, '""'); },
    disconnect(mac) { connected = false; },
    saveFile(id, name, mime, b64) { window.__saved = { name, mime, n: atob(b64).length, zip: atob(b64).slice(0, 2) }; done(id, true, null); }
  };
  window.__drop = () => { connected = false; window.__ldBle.disconnected(MAC); };
  window.__dump = () => { const u = Uint8Array.from(__sent); __sent = []; let s = ''; for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000)); return btoa(s); };
})();
"""
def mock(kind="aiyin", maxw=180): return MOCK.replace("%KIND%", kind).replace("%MAXW%", str(maxw))
W, H = 813, 1219
def decode(raw):
    imgs, i, img = [], 0, None
    while i < len(raw):
        if raw.startswith(b"BITMAP ", i):
            m = re.match(rb"BITMAP (\d+),(\d+),(\d+),(\d+),(\d+),", raw[i:i + 60]); x, y, wb, h, _ = map(int, m.groups()); st = i + m.end(); d = raw[st:st + wb * h]
            img = img or Image.new("L", (W, H), 255); px = img.load()
            for r in range(h):
                for b in range(wb):
                    v = d[r * wb + b]
                    for k in range(8):
                        xx, yy = x + b * 8 + k, y + r
                        if xx < W and yy < H: px[xx, yy] = 255 if v & (0x80 >> k) else 0
            i = st + wb * h
        else:
            j = raw.find(b"\r\n", i); c = raw[i:j].decode("latin1"); i = j + 2
            if c == "CLS": img = Image.new("L", (W, H), 255)
            elif c.startswith("BAR "): x, y, w, h = map(int, c[4:].split(",")); img.paste(0, (x, y, x + w, y + h))
            elif c.startswith("PRINT"): imgs.append(img); img = None
    return imgs
results = []
def check(name, ok, detail=""): results.append(ok); print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
srv = subprocess.Popen([sys.executable, "-m", "http.server", "8770", "--bind", "127.0.0.1", "-d", str(HERE / "site")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); time.sleep(1)
URL = "http://127.0.0.1:8770/index.html"
try:
    with sync_playwright() as p:
        br = p.chromium.launch(); errors = []
        def page_for(kind="aiyin", maxw=180, ctx=None):
            ctx = ctx or br.new_context(viewport={"width": 412, "height": 900}, device_scale_factor=2)
            ctx.add_init_script(mock(kind, maxw)); pg = ctx.new_page()
            pg.on("pageerror", lambda e: errors.append(str(e))); pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            pg.goto(URL); pg.wait_for_timeout(1200); return ctx, pg
        ctx, pg = page_for()
        env = pg.evaluate("({ native: window.labelDeskNative && window.labelDeskNative.platform, help: document.querySelector('.help').hidden, note: document.querySelector('#envNote').hidden, tip: document.querySelector('#rememberTip').hidden, worker: !!window.pdfjsWorker })")
        check("page runs as the Android app (bridge active, browser help and tips hidden)", env == {"native": "android", "help": True, "note": True, "tip": True, "worker": True}, str(env))
        pg.click("#btnConnect"); pg.wait_for_function("document.querySelector('#connChip').dataset.state === 'on'", timeout=8000)
        check("first connect: printer list, then connected", pg.evaluate("__stats.choose") == 1 and "RapidLabel Neo" in pg.text_content("#connText"), pg.text_content("#connDetail"))
        pg.click("#btnPrint"); pg.wait_for_selector("#progress", state="hidden", timeout=60000)
        android_bytes = base64.b64decode(pg.evaluate("__dump()"))
        ref = base64.b64decode(pg.evaluate("""(() => { const L = window.__labelDesk; return L.composeFilePage(1).then(c => { const b = L.encodeLabel(L.toMono(c, { dither: false, threshold: 160 }), 1); let s = ''; for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode.apply(null, b.subarray(i, i + 0x8000)); return btoa(s); }); })()"""))
        a_imgs, r_imgs = decode(android_bytes), decode(ref)
        check("prints the sample label dot-for-dot like the web app", len(a_imgs) == 1 and a_imgs[0].tobytes() == r_imgs[0].tobytes(), f"{len(android_bytes) // 1024} KB sent")
        pg.click("#tab-printer"); pg.click("[data-tool=status]"); pg.wait_for_timeout(500)
        check("printer replies reach the page", "ready" in pg.text_content("#toast"), pg.text_content("#toast")); pg.evaluate("__dump()")
        pg.evaluate("__drop()"); pg.wait_for_timeout(200)
        pg.wait_for_function("document.querySelector('#connChip').dataset.state === 'on'", timeout=8000)
        check("reconnects by itself after the printer drops, without the list", pg.evaluate("__stats.choose") == 1 and pg.evaluate("__stats.connect") == 2)
        # PDF shared from another app
        pdf_b64 = base64.b64encode(open(PDF, "rb").read()).decode()
        pg.click("#tab-file"); pg.evaluate("b => window.__ldBle.openFiles([{ name: 'courier label.pdf', b64: b }])", pdf_b64); pg.wait_for_timeout(2500)
        check("PDF shared from another app opens (pdf.js on the page)", "2 labels" in pg.text_content("#fileSummary") and "courier label.pdf" in pg.text_content("#fileList"), pg.text_content("#fileSummary"))
        pg.click("#btnPrint"); pg.wait_for_selector("#progress", state="hidden", timeout=60000)
        n = len(decode(base64.b64decode(pg.evaluate("__dump()"))))
        check("prints every page of the shared PDF", n == 2, f"{n} labels")
        pg.click("#tab-addr"); pg.click("#abTemplate"); pg.wait_for_timeout(400)
        sv = pg.evaluate("window.__saved || null")
        check("Excel template saved through Android's save screen", sv and sv["name"] == "Label Desk address template.xlsx" and sv["zip"] == "PK" and sv["n"] > 2000 and "Saved" in pg.text_content("#toast"), str(sv))
        pg.click("#tab-file")
        pg.screenshot(path=str(HERE / "android-phone.png"))
        # opening the app again: connects to the remembered printer with no list
        pg.reload(); pg.wait_for_function("document.querySelector('#connChip').dataset.state === 'on'", timeout=10000)
        check("connects by itself when the app is opened again", pg.evaluate("__stats.choose") == 0 and pg.evaluate("__stats.connect") == 1, pg.text_content("#connText"))
        pg.click("#btnDisconnect"); pg.wait_for_timeout(2500)
        check("stays disconnected after Disconnect", pg.evaluate("document.querySelector('#connChip').dataset.state") == "off" and pg.evaluate("__stats.connect") == 1)
        ctx.close()
        # a link that only takes 100-byte packets on this phone: the app says so, and the page sends exactly that
        ctx, pg = page_for(maxw=100)
        pg.click("#btnConnect"); pg.wait_for_function("document.querySelector('#connChip').dataset.state === 'on'", timeout=8000)
        pg.click("#btnPrint"); pg.wait_for_selector("#progress", state="hidden", timeout=60000)
        imgs = decode(base64.b64decode(pg.evaluate("__dump()"))); st = pg.evaluate("__stats")
        sz = st["sizes"]   # oversize packets are refused by the bridge before they reach Android's Bluetooth
        check("uses the largest packet the phone's link takes (100 bytes here), none refused", len(imgs) == 1 and imgs[0].tobytes() == r_imgs[0].tobytes() and max(sz) == 100 and sz.count(100) > 10 and st["refused"] == 0,
              f'{sz.count(100)} packets of 100 bytes, none over the limit reached Bluetooth')
        ctx.close()
        # the FF00 module Label Expert uses: credit pacing through notifications
        ctx, pg = page_for(kind="ivt", maxw=244)
        pg.click("#btnConnect"); pg.wait_for_function("document.querySelector('#connChip').dataset.state === 'on'", timeout=8000)
        pg.click("#btnPrint"); pg.wait_for_selector("#progress", state="hidden", timeout=60000)
        imgs = decode(base64.b64decode(pg.evaluate("__dump()"))); st = pg.evaluate("__stats")
        check("FF00 printer: waits for credits, uses its packet size", len(imgs) == 1 and imgs[0].tobytes() == r_imgs[0].tobytes() and st["violations"] == 0 and max(st["sizes"]) == 120,
              f'{len(st["sizes"])} packets, {st["violations"]} without credit')
        ctx.close()
        check("no script errors", not [e for e in errors if "Failed to load resource" not in e], "; ".join(errors[:3]))
        br.close()
finally:
    srv.terminate()
print(f"\n{sum(results)} of {len(results)} checks passed")
sys.exit(0 if all(results) else 1)
