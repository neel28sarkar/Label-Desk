// The desktop app shares the address book through a folder chosen for it, writing only its own file there.
//   python3 ../stage.py && xvfb-run node shared.test.js
const { _electron: electron } = require('playwright-core');
const fs = require('fs'), os = require('os'), path = require('path');
const DESK = path.resolve(__dirname, '..');
(async () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'ld-home-'));
  const folder = path.join(home, 'Sync', 'Label Desk');
  fs.mkdirSync(folder, { recursive: true });
  const app = await electron.launch({ executablePath: path.join(DESK, 'node_modules/electron/dist/electron'), args: [path.join(DESK, 'stage'), '--no-sandbox'],
    env: { ...process.env, HOME: home, XDG_CONFIG_HOME: path.join(home, '.config'), LABEL_DESK_TEST: '1' } });
  const win = await app.firstWindow(); const errors = []; win.on('pageerror', e => errors.push(String(e)));
  await win.waitForTimeout(1500);
  await win.evaluate(f => { const L = window.__labelDesk; L.abSync.folder = f; L.abSync.mode = 'shared'; return L.absSyncNow(); }, path.join(folder, 'Address Book'));   // as if chosen in the folder dialog
  await win.evaluate(() => { const L = window.__labelDesk; L.book.push({ id: 'z1', company: 'Northwind Jewellers Ltd', branch: 'Lakeside', name: '', address: '22 Lake Avenue', city: 'Kolkata', pin: '700029', state: 'West Bengal', country: 'India', gstin: '', phone: '90000 11111', phone2: '' }); L.saveBook(); });
  await win.waitForTimeout(2500);
  const dir = path.join(folder, 'Address Book'), files = fs.existsSync(dir) ? fs.readdirSync(dir).filter(n => n.endsWith('.json')) : [];
  const ok1 = files.length === 1 && /^\d{4}-\d{2}-\d{2}_Label Desk Address Book - Linux - .+\.json$/.test(files[0]);
  const data = ok1 ? JSON.parse(fs.readFileSync(path.join(dir, files[0]), 'utf8')) : null;
  const ok2 = data && data.addresses.length === 1 && data.addresses[0].branch === 'Lakeside';
  // a write outside the address book file is refused
  const refused = await win.evaluate(f => window.labelDeskShared.write(f, '../evil.txt', 'x').then(() => false, () => true), dir)
    && await win.evaluate(f => window.labelDeskShared.write(f, '2026-01-01_Label Desk Address Book.json/../../x.json', 'x').then(() => false, () => true), dir)
    && !fs.existsSync(path.join(dir, '..', 'evil.txt'));
  console.log((ok1 ? 'PASS' : 'FAIL') + ' shares through the chosen folder, writing its own dated address book file (' + files.join(', ') + ')');
  console.log((ok2 ? 'PASS' : 'FAIL') + ' an address saved in the app is in the shared file');
  console.log((refused ? 'PASS' : 'FAIL') + ' the app can write only the address book file');
  console.log((!errors.length ? 'PASS' : 'FAIL') + ' no script errors ' + errors.join('; '));
  await app.close();
  process.exit(ok1 && ok2 && refused && !errors.length ? 0 : 1);
})().catch(e => { console.error(e); process.exit(1); });
