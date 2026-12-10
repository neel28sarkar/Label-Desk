// Drives the desktop app as it ships (stage/) with the computer's-own-Bluetooth path, using a simulated Bluetooth
// stack with Mac behaviour (fake-noble.js). Checks the first-time printer list, printing, replies, drop + reconnect,
// clean release on quit, and above all how soon after opening the app is ready to print.
const { _electron: electron } = require('playwright-core');
const fs = require('fs'), path = require('path'), { execFileSync } = require('child_process');
const DESK = path.resolve(__dirname, '..'), APPDIR = DESK + '/stage', PDF = path.resolve(__dirname, '../../tests/test_label.pdf');
const PRN = 'c0ffee00112233445566778899aabbcc', NAME = 'H30C_9300_BLE';
const results = []; const check = (name, ok, detail = '') => { results.push(ok); console.log((ok ? 'PASS ' : 'FAIL ') + name + (detail ? '  (' + detail + ')' : '')); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const devices = (printer = {}) => [
  { id: 'aaaa0000aaaa0000aaaa0000aaaa0000', name: 'Asha’s iPhone', connectMs: 60 },
  { id: 'bbbb0000bbbb0000bbbb0000bbbb0000', name: '' },
  Object.assign({ id: PRN, name: NAME, connectMs: 120 }, printer)];
const fakeLog = '/tmp/ld-fake.log';
const readFake = () => { try { return fs.readFileSync(fakeLog, 'utf8').trim().split('\n').filter(Boolean).map(JSON.parse); } catch (e) { return []; } };

async function launch(userData, cfg) {
  fs.writeFileSync(fakeLog, '');
  const t0 = Date.now();
  const app = await electron.launch({ executablePath: path.join(DESK, 'node_modules/electron/dist/electron'), args: [APPDIR, '--no-sandbox', '--user-data-dir=' + userData],
    env: { ...process.env, LABEL_DESK_TEST: '1', LABEL_DESK_FAKE_NOBLE: __dirname + '/fake-noble.js', LABEL_DESK_FAKE_MAC: '1', LABEL_DESK_FAKE_CFG: JSON.stringify(cfg), LABEL_DESK_FAKE_LOG: fakeLog } });
  const win = await app.firstWindow(); const errors = [];
  win.on('pageerror', e => errors.push(String(e))); win.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  return { app, win, errors, t0 };
}
const state = win => win.evaluate(() => ({ state: document.querySelector('#connChip').dataset.state, text: document.querySelector('#connText').textContent }));
const waitOn = (win, ms) => win.waitForFunction(() => document.querySelector('#connChip').dataset.state === 'on', null, { timeout: ms }).then(() => true, () => false);
const log = app => app.evaluate(() => global.__ld.readLog());
// "+  1234 ms  page: Connected in 80 ms; ready 950 ms after opening" -> 1234 (time since the app process started)
const readyAt = text => { const l = text.split('\n').filter(x => /page: Connected in/.test(x)).pop(); const m = l && l.match(/\+\s*(\d+) ms/); return m ? +m[1] : null; };
const lastRun = text => text.slice(text.lastIndexOf('---- Label Desk'));

(async () => {
  const userData = fs.mkdtempSync('/tmp/ld-native-');
  // ------------------------------------------------------------------ 1. first start: choose the printer once
  let { app, win, errors } = await launch(userData, { devices: devices() });
  await win.waitForLoadState('load'); await sleep(600);
  const env = await win.evaluate(() => ({ platform: window.labelDeskNative && window.labelDeskNative.platform, bridge: !!window.LDBle && !!window.__ldBle, log: typeof (window.labelDeskNative || {}).log,
    bt: !!navigator.bluetooth && !/native code/.test(String(navigator.bluetooth.requestDevice)) }));
  check('page uses the computer\'s own Bluetooth (bridge in place of the browser engine)', env.platform === 'linux' && env.bridge && env.bt && env.log === 'function', JSON.stringify(env));
  check('nothing remembered yet: no searching at start', /computer's own Bluetooth; no printer chosen yet/.test(await log(app)) && !readFake().some(e => e.type === 'scan-start'));
  await win.click('#btnConnect');
  let list = null; const tList = Date.now();
  while (Date.now() - tList < 5000) {
    await sleep(150);
    list = await app.evaluate(async () => { const c = global.__ld.chooser; if (!c || c.webContents.isLoading()) return null; return c.webContents.executeJavaScript('[...document.querySelectorAll("li b")].map(b => b.textContent)'); });
    if (list && list.length >= 2) break;
  }
  if (!list || list.length < 2) console.log('DEBUG', JSON.stringify(await app.evaluate(async () => { const ld = global.__ld; return { devs: ld.ble.devices(), pending: ld.pending && { mode: ld.pending.mode, seen: [...ld.pending.seen] }, chooser: !!ld.chooser, url: ld.chooser && ld.chooser.webContents.getURL(), html: ld.chooser && await ld.chooser.webContents.executeJavaScript('document.body.innerText') }; })), readFake());
  check('printer list: named devices only, the printer first', list && list[0] === NAME && list.length === 2 && !list.includes('Unnamed device'), JSON.stringify(list));
  // (clicked a moment later, so the list window closing on the click can't cut this call short)
  await app.evaluate(() => { global.__ld.chooser.webContents.executeJavaScript('setTimeout(() => document.querySelector("li button").click(), 0)').catch(() => {}); });
  const firstOn = await waitOn(win, 5000);
  const saved1 = await app.evaluate(() => global.__ld.readPrinter());
  check('picking it connects and remembers its Bluetooth ID', firstOn && saved1 && saved1.nid === PRN && saved1.name === NAME, JSON.stringify(saved1));
  check('scan stopped once the printer was chosen', readFake().some(e => e.type === 'scan-stop'));

  // ------------------------------------------------------------------ 2. print: same dots as the web app, Mac send-queue barrier
  await app.evaluate(({ BrowserWindow }, b64) => { BrowserWindow.getAllWindows()[0].webContents.send('ld:open-files', [{ name: 'test_label.pdf', data: Buffer.from(b64, 'base64') }]); }, fs.readFileSync(PDF).toString('base64'));
  await sleep(2500);
  await app.evaluate(() => { global.__fakeNoble.rec.writes.length = 0; });
  let tPrint = Date.now();
  await win.click('#btnPrint'); await win.waitForSelector('#progress', { state: 'hidden', timeout: 60000 });
  const standardMs = Date.now() - tPrint;
  const w = await app.evaluate(() => { const ws = global.__fakeNoble.rec.writes; return { b64: Buffer.concat(ws.map(x => x.data)).toString('base64'), n: ws.length, confirmed: ws.filter(x => !x.withoutResponse).length, max: Math.max(...ws.map(x => x.data.length)) }; });
  const ref = await win.evaluate(async () => { const L = window.__labelDesk; const out = []; for (let p = 1; p <= 2; p++) { const c = await L.composeFilePage(p); out.push(...L.encodeLabel(L.toMono(c, { dither: false, threshold: 160 }), 1)); } let s = ''; const u = Uint8Array.from(out); for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000)); return btoa(s); });
  fs.writeFileSync('/tmp/ld-sent.bin', Buffer.from(w.b64, 'base64')); fs.writeFileSync('/tmp/ld-ref.bin', Buffer.from(ref, 'base64'));
  const cmp = JSON.parse(execFileSync('python3', [__dirname + '/compare.py', '/tmp/ld-sent.bin', '/tmp/ld-ref.bin']).toString());
  check('prints both labels dot-for-dot like the web app', cmp.same && cmp.labels_sent === 2, JSON.stringify(cmp) + ', ' + Math.round(Buffer.from(w.b64, 'base64').length / 1024) + ' KB in ' + w.n + ' packets of up to ' + w.max + ' bytes');
  check('one Bluetooth operation at a time (none overtaken and lost)', !readFake().some(e => e.type === 'lost-write'), readFake().filter(e => e.type === 'lost-write').length + ' lost');
  check('Mac: every 8th quick packet waits for the printer (no lost data)', w.confirmed >= Math.floor(w.n / 8) - 1 && w.confirmed <= Math.ceil(w.n / 8) + 1, w.confirmed + ' of ' + w.n);
  check('packets as big as the link takes (not 180)', w.max === 185, 'up to ' + w.max + ' bytes');
  const kb = Buffer.from(w.b64, 'base64').length / 1024, rateKBs = kb / (standardMs / 1000);
  check('Standard speed stays at the rate used before (about 13 KB/s, not faster)', rateKBs < 14.5 && rateKBs > 8, rateKBs.toFixed(1) + ' KB/s, ' + (standardMs / 1000).toFixed(1) + ' s for ' + kb.toFixed(0) + ' KB');
  // Settings › Advanced › Sending speed: Fast
  await win.click('#tab-printer'); await win.click('summary:has-text("Advanced and troubleshooting")'); await win.selectOption('#aRate', 'fast'); await sleep(200);
  const pace = await app.evaluate(() => global.__ld.ble.pace);
  await win.click('#tab-file'); await app.evaluate(() => { global.__fakeNoble.rec.writes.length = 0; });
  tPrint = Date.now(); await win.click('#btnPrint'); await win.waitForSelector('#progress', { state: 'hidden', timeout: 60000 });
  const fastMs = Date.now() - tPrint;
  const wf = await app.evaluate(() => { const ws = global.__fakeNoble.rec.writes; return { b64: Buffer.concat(ws.map(x => x.data)).toString('base64'), n: ws.length, confirmed: ws.filter(x => !x.withoutResponse).length }; });
  fs.writeFileSync('/tmp/ld-sent-fast.bin', Buffer.from(wf.b64, 'base64'));
  const cmpF = JSON.parse(execFileSync('python3', [__dirname + '/compare.py', '/tmp/ld-sent-fast.bin', '/tmp/ld-ref.bin']).toString());
  check('Sending speed Fast: reaches the app, same dots, checks in every 16th packet, quicker', pace === 'fast' && cmpF.same && wf.confirmed >= Math.floor(wf.n / 16) - 1 && wf.confirmed <= Math.ceil(wf.n / 16) + 1 && fastMs < standardMs * 0.75,
    'pace ' + pace + ', ' + wf.confirmed + ' of ' + wf.n + ' confirmed, ' + (fastMs / 1000).toFixed(1) + ' s instead of ' + (standardMs / 1000).toFixed(1) + ' s');
  await win.click('#tab-printer'); await win.selectOption('#aRate', 'standard'); await sleep(200);
  const saved2 = await app.evaluate(() => global.__ld.readPrinter());
  check('remembers the print service, so later connections only look there', saved2.service === '000018f0-0000-1000-8000-00805f9b34fb', saved2.service);
  await win.click('#tab-printer'); await win.click('[data-tool=status]'); await sleep(500);
  check('printer replies reach the page', /ready/i.test(await win.textContent('#toast')), await win.textContent('#toast'));

  // address book in the desktop app: Excel import, then an address label printed through the computer's Bluetooth
  const xlsx = '/tmp/ld-addr.xlsx';
  execFileSync('python3', ['-c', "import openpyxl,sys; wb=openpyxl.Workbook(); ws=wb.active; ws.append(['Name','Address 1','City','Pincode','Mobile']); ws.append(['Priya Sharma','12 Rose Villa, MG Road','Pune',411001,9876543210]); wb.save(sys.argv[1])", xlsx]);
  await win.click('#tab-addr'); await win.setInputFiles('#abFile', xlsx); await sleep(800);
  const abToast = await win.textContent('#toast');
  await app.evaluate(() => { global.__fakeNoble.rec.writes.length = 0; });
  await win.click('#btnPrint'); await win.waitForSelector('#progress', { state: 'hidden', timeout: 60000 });
  const aw = await app.evaluate(() => Buffer.concat(global.__fakeNoble.rec.writes.map(x => x.data)).toString('base64'));
  fs.writeFileSync('/tmp/ld-addr.bin', Buffer.from(aw, 'base64'));
  const aref = await win.evaluate(() => { const L = window.__labelDesk; const a = L.book[0]; const u = L.encodeLabel(L.toMono(L.renderAddress(a, null, 0.75, { i: 1, n: 1 }), { threshold: 150 }), 1); let s = ''; for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000)); return btoa(s); });
  fs.writeFileSync('/tmp/ld-addr-ref.bin', Buffer.from(aref, 'base64'));
  const acmp = JSON.parse(execFileSync('python3', [__dirname + '/compare.py', '/tmp/ld-addr.bin', '/tmp/ld-addr-ref.bin']).toString());
  check('address book: Excel import, address label prints through the computer\'s Bluetooth', /1 address added/.test(abToast) && acmp.same && acmp.labels_sent === 1, abToast + ' ' + JSON.stringify(acmp));
  await win.click('#tab-file');

  // ------------------------------------------------------------------ 3. printer drops (sleeps): back by itself, no list
  const before = readFake().filter(e => e.type === 'direct-connect').length;
  const tDrop = Date.now(); await app.evaluate((_, id) => global.__fakeNoble.drop(id), PRN);
  await sleep(100);
  const back = await waitOn(win, 5000), backMs = Date.now() - tDrop, dropLog = lastRun(await log(app));
  check('reconnects by itself after the printer drops, without the list', /page: Printer disconnected/.test(dropLog) && back && !(await app.evaluate(() => !!global.__ld.chooser)) && readFake().filter(e => e.type === 'direct-connect').length > before,
    'back ' + backMs + ' ms after the drop');
  // ------------------------------------------------------------------ 3b. the computer sleeps (its Bluetooth goes off) and wakes
  // (behind the lock screen the page counts as hidden and doesn't retry by itself; a test screen can't lock, so it is told so)
  const hiddenNow = await win.evaluate(() => { Object.defineProperty(document, 'hidden', { configurable: true, get: () => true }); return document.hidden; });
  await app.evaluate(() => global.__fakeNoble.noble.power(false)); await sleep(1500);
  const offState = await state(win);
  const tWake = Date.now(); await app.evaluate(() => global.__fakeNoble.noble.power(true));
  const woke = await win.waitForFunction(() => document.querySelector('#connChip').dataset.state === 'on', null, { timeout: 6000, polling: 50 }).then(() => true, () => false);
  const wakeMs = Date.now() - tWake, wakeLog = lastRun(await log(app));
  check('computer wakes: reconnected by itself while the window is still hidden (lock screen)', hiddenNow && offState.state !== 'on' && woke && /back on; reconnecting/.test(wakeLog) && wakeMs < 2000,
    'ready ' + wakeMs + ' ms after Bluetooth came back; window hidden: ' + hiddenNow + '; while off: "' + offState.text + '"');
  await win.evaluate(() => { delete document.hidden; }); await sleep(200);
  check('no script errors (first start)', errors.length === 0, errors.slice(0, 3).join('; '));
  await app.close();
  const q = readFake();
  check('lets go of the printer on quit (free at once for the next start)', q.some(e => e.type === 'disconnect' && e.was === 'connected'), q.filter(e => e.type === 'disconnect').map(e => e.was).join(','));

  // ------------------------------------------------------------------ 4. opening again: ready within a second
  const times = [];
  for (let run = 0; run < 3; run++) {
    ({ app, win, errors } = await launch(userData, { devices: devices() }));
    const on = await waitOn(win, 6000);
    const text = lastRun(await log(app)); const at = readyAt(text); times.push(at);
    const fk = readFake();
    if (run === 0) {
      check('opening again connects with no list and no search (straight to the printer by ID)', on && !fk.some(e => e.type === 'scan-start') && fk.some(e => e.type === 'direct-connect' && e.id === PRN) && !(await app.evaluate(() => !!global.__ld.chooser)), (await state(win)).text);
      const asked = fk.filter(e => e.type === 'discover-services').map(e => e.asked);
      check('only the remembered print service is looked up', asked.length === 1 && asked[0] === 1, JSON.stringify(asked));
      check('connecting starts before the window is shown', /connecting to H30C_9300_BLE now/.test(text) && text.indexOf('printer ready') < text.indexOf('page: Connected in') && text.indexOf('connecting to') < text.indexOf('window shown'),
        text.split('\n').filter(l => /bluetooth: H30C|printer ready|window shown|page loaded|page: Connected/.test(l)).map(l => l.replace(/^\S+\s+/, '')).join(' | '));
    }
    if (run < 2) await app.close();
  }
  check('ready to print within 1 second of opening (3 starts)', times.every(t => t !== null && t <= 1000), times.join(' ms, ') + ' ms after the app started (this test computer; the Mac is faster)');
  check('no script errors (reopening)', errors.length === 0, errors.slice(0, 3).join('; '));
  await app.close();

  // ------------------------------------------------------------------ 5. printer switched on only after the app opened
  ({ app, win, errors } = await launch(userData, { devices: devices({ appearAt: 3000 }) }));
  await sleep(1500); const waiting = await state(win);
  const lateOn = await waitOn(win, 8000);
  const lateAt = readyAt(lastRun(await log(app)));
  check('printer switched on later: shows it is waiting, connects as soon as it is on', waiting.state !== 'on' && lateOn && lateAt - 3000 <= 900, 'while off: "' + waiting.text + '"; ready ' + (lateAt - 3000) + ' ms after the printer came on');
  await app.close();

  // ------------------------------------------------------------------ 6. a computer that doesn't know the printer's ID: falls back to searching
  ({ app, win, errors } = await launch(userData, { devices: devices({ retrievable: false }) }));
  const fbOn = await waitOn(win, 8000); const fbAt = readyAt(lastRun(await log(app)));
  check('if the direct connection gets no answer, it searches and still connects', fbOn && readFake().some(e => e.type === 'scan-start') && fbAt < 2500, 'ready ' + fbAt + ' ms after the app started');
  await app.close();

  // ------------------------------------------------------------------ 6b. reconnecting with the printer's details cached: the packet size comes late
  ({ app, win, errors } = await launch(userData, { devices: devices({ lateMtu: 300 }) }));
  const lmOn = await waitOn(win, 8000); const lmLog = lastRun(await log(app));
  check('waits for the agreed packet size instead of sending 20-byte packets', lmOn && /packet size agreed after \d+ ms/.test(lmLog) && /writes up to 185 bytes/.test(lmLog),
    lmLog.split('\n').filter(l => /packet size|writes up to/.test(l)).map(l => l.replace(/^\S+\s+/, '')).join(' | '));
  await app.close();

  // ------------------------------------------------------------------ 7. updating from 1.0.1 (printer remembered by name only)
  fs.writeFileSync(path.join(userData, 'printer.json'), JSON.stringify({ id: 'chromium-id-1', name: NAME }));
  ({ app, win, errors } = await launch(userData, { devices: devices() }));
  const migOn = await waitOn(win, 20000); const migSaved = await app.evaluate(() => global.__ld.readPrinter());
  check('a printer remembered by the previous version reconnects (found by name), and its ID is kept', migOn && migSaved.nid === PRN && readFake().some(e => e.type === 'scan-start'), JSON.stringify(migSaved));
  await app.close();
  ({ app, win, errors } = await launch(userData, { devices: devices() }));
  const nextOn = await waitOn(win, 6000);
  check('…and from then on connects straight away', nextOn && !readFake().some(e => e.type === 'scan-start'), 'ready ' + readyAt(lastRun(await log(app))) + ' ms after the app started');
  await win.screenshot({ path: require('os').tmpdir() + '/label-desk-desktop-native.png' });
  check('no script errors', errors.length === 0, errors.slice(0, 3).join('; '));
  await app.close();

  console.log(`\n${results.filter(Boolean).length} of ${results.length} checks passed`);
  process.exit(results.every(Boolean) ? 0 : 1);
})().catch(e => { console.error(e); process.exit(2); });
