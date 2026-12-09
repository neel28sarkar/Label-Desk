// Two Label Desk desktop apps on one network pass address book changes straight across, encrypted with the key
// from the shared folder; only when switched on, and only on a network approved on that computer. Here each has its own copy of the folder (only the key is the same), so the
// change can only have come across the network, not through the sync service.
//   python3 ../stage.py && xvfb-run node lan.test.js
const { _electron: electron } = require('playwright-core');
const fs = require('fs'), os = require('os'), path = require('path');
const DESK = path.resolve(__dirname, '..');
const results = []; const check = (n, ok, d) => { results.push(ok); console.log((ok ? 'PASS ' : 'FAIL ') + n + (d ? '  (' + d + ')' : '')); };
const folderOf = h => path.join(h, 'Sync', 'Label Desk', 'Address Book');
function home(tag) {
  const h = fs.mkdtempSync(path.join(os.tmpdir(), 'ld-' + tag + '-'));
  const f = folderOf(h); fs.mkdirSync(f, { recursive: true });
  return { h, f };
}
async function launch(h, targets) {
  const app = await electron.launch({ executablePath: path.join(DESK, 'node_modules/electron/dist/electron'), args: [path.join(DESK, 'stage'), '--no-sandbox'],
    env: { ...process.env, HOME: h, XDG_CONFIG_HOME: path.join(h, '.config'), LABEL_DESK_TEST: '1', LABEL_DESK_LAN_TARGETS: targets, LABEL_DESK_TEST_NETWORK: 'home-net' } });
  const win = await app.firstWindow(); await win.waitForTimeout(1200);
  await win.evaluate(f => { const L = window.__labelDesk; L.abSync.folder = f; L.abSync.mode = 'shared'; return L.absSyncNow(); }, folderOf(h));
  return { app, win };
}
const ids = w => w.evaluate(() => window.__labelDesk.book.map(a => a.id).sort());
(async () => {
  const A = home('a'), B = home('b'), C = home('c'), T = '127.255.255.255';
  const a = await launch(A.h, T);
  // switched on: paused on a network not yet approved here, listening on nothing
  await a.win.click('#tab-addr'); await a.win.check('#abLan'); await a.win.waitForTimeout(800);
  check('switched on, it waits until this network is approved', /Paused/.test(await a.win.textContent('#abLanInfo')) && await a.win.isVisible('#abLanApprove'), await a.win.textContent('#abLanInfo'));
  await a.win.click('#abLanApprove'); await a.win.waitForTimeout(1500);
  const key = fs.readdirSync(A.f).find(n => /^Label Desk Wi-Fi key.*\.txt$/.test(n));
  check('the first app makes the Wi-Fi key in the shared folder', !!key, key);
  fs.copyFileSync(path.join(A.f, key), path.join(B.f, key));                        // as the sync service would
  fs.writeFileSync(path.join(C.f, 'Label Desk Wi-Fi key - other.txt'), 'x\n' + 'ab'.repeat(32) + '\n');   // someone else's key
  const b = await launch(B.h, T), c = await launch(C.h, T);
  for (const x of [b, c]) { await x.win.click('#tab-addr'); await x.win.check('#abLan'); await x.win.waitForTimeout(500); await x.win.click('#abLanApprove'); }
  await b.win.waitForTimeout(3500);
  const info = await b.win.textContent('#abLanInfo');
  check('the two apps find each other on the network', /On this network with/.test(info) && /Linux - /.test(info), info.slice(-140));
  const t0 = Date.now();
  await a.win.evaluate(() => { const L = window.__labelDesk; L.book.push({ id: 'w1', company: 'Northwind Jewellers Ltd', branch: 'Ranchi', name: '', address: 'Main Road', city: 'Ranchi', pin: '834001', state: 'Jharkhand', country: 'India', gstin: '', phone: '90000 12345', phone2: '' }); L.saveBook(); });
  let got = false; while (Date.now() - t0 < 5000) { if ((await ids(b.win)).includes('w1')) { got = true; break; } await b.win.waitForTimeout(100); }
  const ms = Date.now() - t0;
  check('an address added on one shows on the other straight across the network', got, ms + ' ms');
  check('…within about a second and a half', got && ms < 1600, ms + ' ms');
  check('…and is written to the other computer\'s own file too', fs.readdirSync(B.f).some(n => / - Linux - /.test(n) && fs.readFileSync(path.join(B.f, n), 'utf8').includes('"w1"')));
  await b.win.evaluate(() => { const L = window.__labelDesk; L.book = L.book.filter(x => x.id !== 'w1'); L.saveBook(); });
  await a.win.waitForTimeout(1500);
  check('a deletion goes back the other way', !(await ids(a.win)).includes('w1'));
  check('an app with a different key gets nothing', (await ids(c.win)).length === 0 && !/On this network with/.test(await c.win.textContent('#abLanInfo')));
  // switched off: stops listening at once
  await a.win.uncheck('#abLan'); await a.win.waitForTimeout(500);
  const before = (await ids(b.win)).length;
  await a.win.evaluate(() => { const L = window.__labelDesk; L.book.push({ id: 'w2', company: 'Off Test', branch: '', name: '', address: 'X', city: 'Y', pin: '1', state: 'Z', country: 'India', gstin: '', phone: '1', phone2: '' }); L.saveBook(); });
  await b.win.waitForTimeout(2000);
  check('switched off, nothing more goes across the network', (await ids(b.win)).length === before && /^Off\./.test(await a.win.textContent('#abLanInfo')));
  for (const x of [a, b, c]) await x.app.close();
  console.log('\n' + results.filter(Boolean).length + ' of ' + results.length + ' checks passed.');
  process.exit(results.every(Boolean) ? 0 : 1);
})().catch(e => { console.error(e); process.exit(1); });
