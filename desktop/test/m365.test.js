// Microsoft 365 sign-in in the desktop app: only Microsoft's sign-in page is opened, the answer comes back to a one-off
// address on this computer, and the long-lived sign-in stays in the app (the page only ever gets short-lived access).
//   python3 ../stage.py && xvfb-run node m365.test.js
const { _electron: electron } = require('playwright-core');
const fs = require('fs'), os = require('os'), path = require('path'), http = require('http');
const DESK = path.resolve(__dirname, '..');
const results = [];
const check = (name, ok, detail) => { results.push(!!ok); console.log((ok ? 'PASS ' : 'FAIL ') + name + (detail ? '  (' + detail + ')' : '')); };
(async () => {
  // a stand-in for Microsoft's token service
  const seen = [];
  const login = http.createServer((req, res) => {
    let b = ''; req.on('data', d => b += d); req.on('end', () => {
      const f = new URLSearchParams(b); seen.push(f.get('grant_type'));
      const ok = (f.get('grant_type') === 'authorization_code' && f.get('code') === 'CODE1') || (f.get('grant_type') === 'refresh_token' && f.get('refresh_token') === 'RT-SECRET');
      res.writeHead(ok ? 200 : 400, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify(ok ? { access_token: f.get('grant_type') === 'refresh_token' ? 'AT2' : 'AT1', expires_in: 3600, refresh_token: 'RT-SECRET' } : { error: 'invalid_grant' }));
    });
  });
  await new Promise(r => login.listen(0, '127.0.0.1', r));
  const LOGIN = 'http://127.0.0.1:' + login.address().port;
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'ld-home-'));
  const app = await electron.launch({ executablePath: path.join(DESK, 'node_modules/electron/dist/electron'), args: [path.join(DESK, 'stage'), '--no-sandbox'],
    env: { ...process.env, HOME: home, XDG_CONFIG_HOME: path.join(home, '.config'), LABEL_DESK_TEST: '1', LABEL_DESK_TEST_LOGIN: LOGIN } });
  const win = await app.firstWindow(); const errors = []; win.on('pageerror', e => errors.push(String(e)));
  await win.waitForTimeout(1500);
  // instead of opening the browser, act as the person signing in: Microsoft sends the browser back with a code
  await app.evaluate(({ shell }) => {
    global.__opened = [];
    shell.openExternal = async url => { global.__opened.push(url); const u = new URL(url); await fetch(u.searchParams.get('redirect_uri') + '/?code=CODE1&state=' + u.searchParams.get('state')); };
  });
  const S = 'window.labelDeskShared';
  const refusedOther = await win.evaluate(`${S}.m365SignIn('https://example.com/organizations/oauth2/v2.0/authorize?x=1').then(() => false, () => true)`);
  check('only Microsoft’s sign-in page can be opened', refusedOther && (await app.evaluate(() => global.__opened.length)) === 0);
  const back = await win.evaluate(`${S}.m365SignIn('${LOGIN}/organizations/oauth2/v2.0/authorize?client_id=c&state=st1')`);
  check('the sign-in comes back to a one-off address on this computer', /^http:\/\/localhost:\d+$/.test(back.redirectUri) && back.query.includes('code=CODE1') && back.query.includes('state=st1'), JSON.stringify(back));
  const t1 = await win.evaluate(`${S}.m365Token('organizations', 'client_id=c&grant_type=authorization_code&code=CODE1&code_verifier=v')`);
  check('the page gets the access but never the long-lived sign-in', t1.access_token === 'AT1' && !('refresh_token' in t1), JSON.stringify(t1));
  const kept = path.join(home, '.config', 'Label Desk', 'm365.bin');
  const keptAny = fs.existsSync(kept) ? kept : (fs.readdirSync(path.join(home, '.config')).map(d => path.join(home, '.config', d, 'm365.bin')).find(fs.existsSync) || '');
  check('…which the app keeps itself', !!keptAny, keptAny);
  const sneaky = await win.evaluate(`${S}.m365Token('organizations', 'grant_type=refresh_token&refresh_token=RT-SECRET').then(() => false, () => true)`);
  check('the page can’t use the token service for anything else', sneaky);
  const badTenant = await win.evaluate(`${S}.m365Token('evil.com/x?', 'grant_type=authorization_code&code=CODE1').then(() => false, () => true)`);
  check('…nor send it to another address', badTenant);
  const t2 = await win.evaluate(`${S}.m365Refresh('organizations', 'c', 'User.Read offline_access')`);
  check('access is renewed with the kept sign-in', t2.access_token === 'AT2' && !('refresh_token' in t2));
  await win.evaluate(`${S}.m365SignOut()`);
  const after = await win.evaluate(`${S}.m365Refresh('organizations', 'c', 'x').then(() => false, () => true)`);
  check('signing out forgets it', after && !fs.existsSync(keptAny));
  check('no script errors', !errors.length, errors.join('; '));
  await app.close(); login.close();
  console.log(`${results.filter(Boolean).length} of ${results.length} checks passed.`);
  process.exit(results.every(Boolean) ? 0 : 1);
})().catch(e => { console.error(e); process.exit(1); });
