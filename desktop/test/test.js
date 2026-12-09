// Drives the Label Desk desktop app (Linux build of the same wrapper) and checks the desktop-only parts.
const { _electron: electron } = require('playwright-core');
const fs = require('fs'), path = require('path');
const DESK = path.resolve(__dirname, '..'), APPDIR = DESK + '/stage', PDF = path.resolve(__dirname, '../../tests/test_label.pdf');
const results = []; const check = (name, ok, detail = '') => { results.push(ok); console.log((ok ? 'PASS ' : 'FAIL ') + name + (detail ? '  (' + detail + ')' : '')); };
const MOCK = `(() => {
  const svc = { uuid: '000018f0-0000-1000-8000-00805f9b34fb', getCharacteristics: async () => [
    { uuid: '00002af1-0000-1000-8000-00805f9b34fb', properties: { write: true, writeWithoutResponse: true }, writeValueWithoutResponse: async v => { window.__sent = (window.__sent || 0) + v.length; } },
    { uuid: '00002af0-0000-1000-8000-00805f9b34fb', properties: { notify: true }, startNotifications: async function () { return this; }, addEventListener() {} }] };
  const device = { id: 'chromium-id-1', name: 'RapidLabel Neo', gatt: { connected: false, async connect() { this.connected = true; return { getPrimaryServices: async () => [svc], getPrimaryService: async () => svc }; }, disconnect() { this.connected = false; } }, addEventListener() {}, removeEventListener() {} };
  window.__requests = 0; window.__activation = [];
  Object.defineProperty(navigator, 'bluetooth', { configurable: true, value: { getAvailability: async () => true,
    requestDevice: async () => { window.__requests++; window.__activation.push(navigator.userActivation.isActive); return device; } } });
})();`;
(async () => {
  const userData = fs.mkdtempSync('/tmp/ld-ud-');
  const app = await electron.launch({ executablePath: path.join(DESK, 'node_modules/electron/dist/electron'), args: [APPDIR, '--no-sandbox', '--user-data-dir=' + userData], env: { ...process.env, LABEL_DESK_TEST: '1' } });
  const errors = [];
  const win = await app.firstWindow();
  win.on('pageerror', e => errors.push(String(e))); win.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  await win.waitForLoadState('load'); await win.waitForTimeout(800);
  check('opens Label Desk from inside the app', (await win.title()) === 'Label Desk' && win.url() === 'app://label-desk/index.html', win.url());
  // (the app's text and the labels use the bundled Arimo, the same on every computer)
  const env = await win.evaluate(async () => ({ native: !!window.labelDeskNative, help: document.querySelector('.help').hidden, font: (await document.fonts.load('700 14px Arimo')).length > 0, pdf: !!window.pdfjsLib, secure: window.isSecureContext, bt: 'bluetooth' in navigator, note: document.querySelector('#envNote').hidden }));
  check('desktop bridge present, browser-only help hidden', env.native && env.help, JSON.stringify(env));
  check('secure page with Bluetooth available, bundled fonts load', env.secure && env.bt && env.font, JSON.stringify(env));

  // "Open with": the app hands a PDF to the page; pdf.js must render it from inside the app
  await app.evaluate(({ BrowserWindow }, b64) => { const w = BrowserWindow.getAllWindows()[0]; w.webContents.send('ld:open-files', [{ name: 'test_label.pdf', data: Buffer.from(b64, 'base64') }]); }, fs.readFileSync(PDF).toString('base64'));
  await win.waitForTimeout(2500);
  const summary = await win.textContent('#fileSummary');
  const enc = await win.evaluate(async () => { const L = window.__labelDesk; const c = await L.composeFilePage(1); const m = L.toMono(c, {}); return { w: c.width, h: c.height, kb: Math.round(L.encodeLabel(m, 1).length / 1024) }; });
  check('PDF opened with "Open with" renders as a label', /2 labels/.test(summary) && enc.w === 813 && enc.h === 1219 && enc.kb > 0, summary + ' ' + JSON.stringify(enc));

  // own printer list: a scan reports devices; choosing one answers Chromium and is remembered
  const chosen = await app.evaluate(async ({ BrowserWindow }) => {
    const ld = global.__ld; let answered = null;
    const ev = { preventDefault() {} }, cb = id => { answered = id; };
    ld.onSelectDevice(ev, [{ deviceId: 'AA:01', deviceName: 'Phone' }], cb);
    await new Promise(r => setTimeout(r, 1500));
    ld.onSelectDevice(ev, [{ deviceId: 'AA:01', deviceName: 'Phone' }, { deviceId: 'C0:FF:EE', deviceName: 'RapidLabel Neo' }], cb);
    await new Promise(r => setTimeout(r, 600));
    const c = ld.chooser; if (!c) return { error: 'no chooser window' };
    const names = await c.webContents.executeJavaScript('[...document.querySelectorAll("li b")].map(b => b.textContent)');
    await c.webContents.executeJavaScript('document.querySelector("li button").click()');
    await new Promise(r => setTimeout(r, 400));
    return { names, answered, saved: ld.readPrinter(), chooserGone: !ld.chooser };
  });
  check('printer list shows found devices, printer-like names first', chosen.names && chosen.names[0] === 'RapidLabel Neo', JSON.stringify(chosen.names));
  check('picking a printer connects to it and remembers it', chosen.answered === 'C0:FF:EE' && chosen.saved && chosen.saved.id === 'C0:FF:EE' && chosen.chooserGone, JSON.stringify(chosen));

  // silent reconnect: the remembered printer is picked from a scan without showing the list
  const auto = await app.evaluate(async () => {
    const ld = global.__ld; let answered = null; const ev = { preventDefault() {} }, cb = id => { answered = id; };
    ld.setAuto(true);
    await new Promise(r => setTimeout(r, 500));
    ld.onSelectDevice(ev, [{ deviceId: 'AA:01', deviceName: 'Phone' }], cb);
    const before = answered, listShown = !!ld.chooser;
    ld.onSelectDevice(ev, [{ deviceId: 'AA:01', deviceName: 'Phone' }, { deviceId: 'C0:FF:EE', deviceName: 'RapidLabel Neo' }], cb);
    return { before, answered, listShown };
  });
  check('reconnects to the remembered printer without showing the list', auto.before === null && auto.answered === 'C0:FF:EE' && !auto.listShown, JSON.stringify(auto));

  // right after launch the engine may ignore every device during the first search: cut it short and search again
  const stuck = await app.evaluate(async () => {
    const ld = global.__ld; let answered = 'none'; const ev = { preventDefault() {} };
    ld.setAuto(true);                                                      // attempt 1: short window
    ld.onSelectDevice(ev, [], id => { answered = id; });                   // discovery started, nothing reported
    const t = Date.now(); while (answered === 'none' && Date.now() - t < 4000) await new Promise(r => setTimeout(r, 50));
    const first = { answered, ms: Date.now() - t };
    await new Promise(r => setTimeout(r, 500));
    let second = null; ld.setAuto(true);                                   // attempt 2: devices come through, printer matched at once
    const t2 = Date.now();
    ld.onSelectDevice(ev, [{ deviceId: 'C0:FF:EE', deviceName: 'RapidLabel Neo' }], id => { second = { id, ms: Date.now() - t2 }; });
    return { first, second };
  });
  check('a stuck first search is cut short and repeated', stuck.first.answered === '' && stuck.first.ms < 2000 && stuck.second && stuck.second.id === 'C0:FF:EE' && stuck.second.ms < 100, JSON.stringify(stuck));

  // full start-up path: page asks the app, the app starts a clicked-like request, the page connects
  await win.evaluate(() => localStorage.setItem('labeldesk.printer', JSON.stringify({ id: 'chromium-id-1', name: 'RapidLabel Neo', service: '000018f0-0000-1000-8000-00805f9b34fb' })));
  await win.addInitScript(MOCK);
  await win.reload(); await win.waitForLoadState('load');
  await win.waitForFunction(() => document.querySelector('#connChip').dataset.state === 'on', null, { timeout: 15000 }).catch(() => {});
  const st = await win.evaluate(() => ({ state: document.querySelector('#connChip').dataset.state, text: document.querySelector('#connText').textContent, req: window.__requests, act: window.__activation, tip: document.querySelector('#rememberTip').hidden }));
  check('connects to the printer by itself when the app opens', st.state === 'on' && st.req === 1 && st.act[0] === true && st.tip, JSON.stringify(st));
  await win.click('#btnPrint'); await win.waitForSelector('#progress', { state: 'hidden', timeout: 60000 });
  const sent = await win.evaluate(() => window.__sent || 0);
  check('prints from the desktop app', sent > 1000, Math.round(sent / 1024) + ' KB sent');

  const logText = await app.evaluate(() => global.__ld.readLog());
  const logLines = logText.split('\n');
  check('timing log written (app start, search, found, connected)', /starting/.test(logText) && /auto: found/.test(logText) && /page: Connected in \d+ ms; ready \d+ ms after opening/.test(logText),
    logLines.filter(l => /auto:|Connected in|Found /.test(l)).slice(-3).join(' | '));
  await win.screenshot({ path: require('os').tmpdir() + '/label-desk-desktop-app.png' });
  check('no script errors', errors.length === 0, errors.slice(0, 3).join('; '));
  await app.close();
  console.log(`\n${results.filter(Boolean).length} of ${results.length} checks passed`);
  process.exit(results.every(Boolean) ? 0 : 1);
})().catch(e => { console.error(e); process.exit(2); });
