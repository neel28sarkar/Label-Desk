// Label Desk desktop app (Mac and Windows). It runs the same Label Desk page, served from inside the app,
// and adds what a browser can't: it remembers the printer and reconnects to it without asking, needs no
// browser setting, has its own printer list, and opens PDFs with "Open with".
'use strict';
const http = require('http');
const { app, BrowserWindow, protocol, net, ipcMain, shell, Menu, session, dialog } = require('electron');
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');
const { pathToFileURL } = require('url');

const T0 = Date.now();                                  // when the app started, for the timing log
const APP_DIR = path.join(__dirname, 'app');
const ORIGIN = 'app://label-desk';
const FILE_RE = /\.(pdf|png|jpe?g)$/i;

protocol.registerSchemesAsPrivileged([{ scheme: 'app', privileges: { standard: true, secure: true, supportFetchAPI: true, corsEnabled: true, stream: true } }]);
if (!app.requestSingleInstanceLock()) { app.quit(); return; }
app.setName('Label Desk');
app.setAppLogsPath();

// ------------------------------------------------------------------ log file (Mac: ~/Library/Logs/Label Desk; Windows: in the app's data folder)
let logFile = null;
function mlog(msg) {
  try {
    if (!logFile) {
      fs.mkdirSync(app.getPath('logs'), { recursive: true });
      logFile = path.join(app.getPath('logs'), 'label-desk.log');
      try { if (fs.statSync(logFile).size > 1500000) fs.renameSync(logFile, logFile + '.old'); } catch (e) { /* new file */ }
    }
    fs.appendFileSync(logFile, new Date().toISOString() + '  +' + String(Date.now() - T0).padStart(6) + ' ms  ' + msg + '\n');
  } catch (e) { /* logging must never break the app */ }
}
mlog('---- Label Desk ' + app.getVersion() + ' starting (' + process.platform + ' ' + process.arch + ')');

// ------------------------------------------------------------------ the printer chosen last time
const printerFile = () => path.join(app.getPath('userData'), 'printer.json');
function readPrinter() { try { return JSON.parse(fs.readFileSync(printerFile(), 'utf8')); } catch (e) { return null; } }
function writePrinter(p) { try { fs.writeFileSync(printerFile(), JSON.stringify(p)); } catch (e) { /* not fatal */ } }

// ------------------------------------------------------------------ Bluetooth through the computer itself (Mac, Windows x64/x86)
// Starts connecting to the remembered printer right now, before the window even exists.
const { NativeBle, load: loadNoble } = require('./ble-native');
const nobleLib = loadNoble(mlog);
const ble = nobleLib ? new NativeBle(nobleLib, mlog, { read: readPrinter, write: writePrinter }) : null;
if (ble) {
  const r = ble.remembered();
  mlog('bluetooth: computer\'s own Bluetooth' + (r ? '; connecting to ' + (r.name || r.id) + ' now' : '; no printer chosen yet'));
  if (r) ble.connect(r.id).then(() => mlog('bluetooth: printer ready'), e => mlog('bluetooth: early connect failed: ' + e.message));
}
const toPage = (...a) => { if (win && !win.isDestroyed()) win.webContents.send('ble:event', ...a); };
if (ble) {
  ble.on('changed', (id, svc, chr, buf) => toPage('changed', id, svc, chr, buf.toString('base64')));
  ble.on('disconnected', id => toPage('disconnected', id));
  ble.on('devices', () => { if (pending && pending.mode === 'native') { for (const d of ble.devices()) if (d.name) pending.seen.set(d.id, d.name); sendDevices(); } });
  // The computer switches Bluetooth off while it sleeps, which drops the printer. When it wakes and Bluetooth is back,
  // reconnect at once, even while the window is still behind the lock screen, so the printer is ready when you are.
  let btWasOff = false;
  nobleLib.on('stateChange', s => {
    if (s !== 'poweredOn') { btWasOff = true; return; }
    if (!btWasOff) return;
    btWasOff = false;
    const r = ble.remembered(); if (!r || ble.links.size) return;
    mlog('bluetooth: back on; reconnecting to ' + (r.name || r.id));
    ble.connect(r.id).then(() => { mlog('bluetooth: printer ready'); toPage('ready', r.id); }, e => mlog('bluetooth: reconnect after waking failed: ' + e.message));
  });
}
const wrap = fn => async (e, ...a) => { try { return { ok: true, value: await fn(...a) } } catch (x) { return { ok: false, name: x.bleName || 'NetworkError', message: x.message } } };
ipcMain.on('ble:mode', e => { e.returnValue = ble ? 'native' : 'browser'; });
ipcMain.on('ble:remembered', e => { const r = ble && ble.remembered(); e.returnValue = r ? JSON.stringify(r) : ''; });
ipcMain.handle('ble:choose', wrap(() => nativeChoose()));
ipcMain.handle('ble:connect', wrap(id => ble.connect(id)));
ipcMain.handle('ble:write', wrap((id, svc, chr, b64, withResponse) => ble.write(id, svc, chr, Buffer.from(b64, 'base64'), withResponse)));
ipcMain.handle('ble:notify', wrap((id, svc, chr, on) => ble.notify(id, svc, chr, on)));
ipcMain.handle('ble:read', wrap(async (id, svc, chr) => (await ble.read(id, svc, chr)).toString('base64')));
ipcMain.on('ble:disconnect', (e, id) => { if (ble) ble.disconnect(id); });
ipcMain.on('ble:pace', (e, level) => { if (ble) { ble.pace = String(level); mlog('bluetooth: sending speed ' + ble.pace); } });
// The first-time printer list, filled from the computer's own Bluetooth search.
function nativeChoose() {
  if (pending) answer('');
  return new Promise((resolve, reject) => {
    pending = { mode: 'native', seen: new Map(), resolve, reject, cleanup: () => ble.stopScan().catch(() => {}) };
    openChooser();
    ble.startScan().catch(e => { if (pending && pending.mode === 'native') { const p = pending; pending = null; p.cleanup = null; if (chooser) { const c = chooser; chooser = null; c.destroy(); } reject(e); } });
  });
}

let win = null, chooser = null, pending = null, autoMode = false, lastAnswered = 0;
// Reconnecting: right after the app opens, the Bluetooth engine can ignore every device for the whole first search
// (when the adapter finishes powering up just after the search began). So the first search is cut short and
// repeated at once; later ones get longer. A found printer resets this.
let autoAttempt = 0, autoStartedAt = 0;
const autoWindowMs = () => autoAttempt <= 1 ? 1500 : autoAttempt === 2 ? 4000 : 12000;
const queuedFiles = [];

// ------------------------------------------------------------------ files opened with "Open with" / dropped on the icon
function sendFiles(paths) {
  const ok = paths.filter(p => FILE_RE.test(p) && fs.existsSync(p));
  if (!ok.length) return;
  if (!win || win.webContents.isLoading()) { queuedFiles.push(...ok); return; }
  const files = ok.map(p => ({ name: path.basename(p), data: fs.readFileSync(p) }));
  win.webContents.send('ld:open-files', files);
  if (win.isMinimized()) win.restore();
  win.focus();
}
app.on('open-file', (e, p) => { e.preventDefault(); sendFiles([p]); });                      // Mac
app.on('second-instance', (e, argv) => { sendFiles(argv.slice(1)); if (win) { if (win.isMinimized()) win.restore(); win.focus(); } });

// ------------------------------------------------------------------ Bluetooth: own printer list + silent reconnect
// Chromium asks the app to pick a device; it calls this again each time the scan finds another one.
function onSelectDevice(event, deviceList, callback) {
  event.preventDefault();
  if (!pending) {
    if (!autoMode && Date.now() - lastAnswered < 300) return;    // a late update for a request already answered
    pending = { mode: autoMode ? 'auto' : 'manual', seen: new Map() };
    autoMode = false;
    if (pending.mode === 'auto') {
      const left = Math.max(200, autoWindowMs() - (Date.now() - autoStartedAt));
      pending.timer = setTimeout(() => { mlog('auto: printer not seen within ' + autoWindowMs() + ' ms, searching again'); answer(''); }, left);
    } else openChooser();
  }
  pending.callback = callback;
  for (const d of deviceList) pending.seen.set(d.deviceId, d.deviceName || '');
  if (pending.mode === 'auto') {
    const p = readPrinter();
    const hit = p && (deviceList.find(d => d.deviceId === p.id) || (p.name && deviceList.find(d => d.deviceName === p.name)));
    if (hit) { mlog('auto: found ' + (hit.deviceName || hit.deviceId) + ' after ' + (Date.now() - autoStartedAt) + ' ms (attempt ' + autoAttempt + ', ' + deviceList.length + ' devices seen)'); autoAttempt = 0; answer(hit.deviceId); }
  } else sendDevices();
}
function sendDevices() {
  if (!chooser || !pending || !chooser.ldReady) return;           // the list page isn't listening yet: it gets the list once loaded
  const p = readPrinter();
  chooser.webContents.send('ld:devices', [...pending.seen].map(([id, name]) => ({ id, name, last: !!p && (p.id === id || p.nid === id) })));
}
function answer(id) {
  if (!pending) return;
  const req = pending; pending = null; lastAnswered = Date.now(); clearTimeout(req.timer);
  if (req.cleanup) req.cleanup();
  if (req.mode === 'native') {
    if (id) { const name = req.seen.get(id) || ''; ble.remember(id, name); mlog('bluetooth: printer chosen: ' + (name || id)); req.resolve({ id, name }); }
    else req.reject(Object.assign(new Error('User cancelled the requestDevice() chooser.'), { bleName: 'NotFoundError' }));
  }
  if (id && req.mode === 'manual') writePrinter({ id, name: req.seen.get(id) || '' });
  if (req.callback) { try { req.callback(id); } catch (e) { /* request already gone */ } }
  if (chooser) { const c = chooser; chooser = null; c.destroy(); }
}
function openChooser() {
  chooser = new BrowserWindow({
    parent: win, modal: true, width: 440, height: 500, resizable: false, minimizable: false, maximizable: false, fullscreenable: false,
    title: 'Choose your printer', backgroundColor: '#ffffff', show: false, autoHideMenuBar: true,
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, sandbox: true }
  });
  chooser.once('ready-to-show', () => chooser && chooser.show());
  const c = chooser;
  c.webContents.on('did-finish-load', () => { c.ldReady = true; if (chooser === c) sendDevices(); });
  chooser.on('closed', () => { chooser = null; if (pending && (pending.mode === 'manual' || pending.mode === 'native')) answer(''); });
  chooser.loadURL(ORIGIN + '/chooser.html');
}
ipcMain.on('ld:choose', (e, id) => { if (chooser && e.sender === chooser.webContents) answer(String(id || '')); });
ipcMain.on('ld:cancel', e => { if (chooser && e.sender === chooser.webContents) answer(''); });
// The page asks to reconnect to the remembered printer: start a request it is allowed to make (as if clicked)
// and answer it ourselves as soon as that printer shows up in the scan.
ipcMain.handle('ld:pick-remembered', async e => {
  if (!win || e.sender !== win.webContents || pending || !readPrinter()) return false;
  autoMode = true; autoAttempt++; autoStartedAt = Date.now();
  mlog('auto: looking for the remembered printer (attempt ' + autoAttempt + ', up to ' + autoWindowMs() + ' ms)');
  try { await win.webContents.executeJavaScript('window.__ldNativeRequest ? window.__ldNativeRequest() : false', true); return true; }
  catch (err) { autoMode = false; return false; }
});
ipcMain.on('ld:auto-done', () => { autoMode = false; if (pending && pending.mode === 'auto') answer(''); });
ipcMain.on('ld:log', (e, line) => mlog('page: ' + String(line).slice(0, 400)));

// ------------------------------------------------------------------ shared address book (files in a folder you choose)
// The page reads and writes "…Label Desk Address Book….json" files in the folder chosen for it (one kept in step by
// OneDrive, Google Drive, Dropbox, iCloud Drive or a network drive): only those files there, nothing else, and only
// for the main window.
const SHARED_FILE = /^[^\\/]*Label Desk Address Book[^\\/]*\.json$/i;
const BACKUP_FILE = /^\d{4}-\d{2}-\d{2}_Label Desk Backup - [A-Za-z0-9 ._-]+\.json$/;   // in the Backups folder beside them
const ABS_PROBE = 'Label Desk Address Book.json';
function sharedPath(folder, name) {
  if (typeof folder !== 'string' || !path.isAbsolute(folder)) throw new Error('no shared folder chosen');
  if (typeof name !== 'string' || !SHARED_FILE.test(name)) throw new Error('not an address book file: ' + name);
  return path.join(folder, name);
}
// Where the folder dialog opens: the first sync-service folder found in the home folder, else the home folder
function suggestFolder() {
  const home = app.getPath('home'), dirs = [];
  for (const v of [process.env.OneDriveCommercial, process.env.OneDrive]) if (v) dirs.push(v);
  const scan = dir => { try { for (const n of fs.readdirSync(dir)) if (/^(onedrive|google ?drive|dropbox|icloud)/i.test(n)) dirs.push(path.join(dir, n)); } catch (e) { /* not there */ } };
  if (process.platform === 'darwin') scan(path.join(home, 'Library', 'CloudStorage'));
  scan(home);
  return dirs.find(d => { try { return fs.statSync(d).isDirectory(); } catch (e) { return false; } }) || home;
}
const sharedWrap = fn => async (e, ...a) => {
  try {
    if (!win || e.sender !== win.webContents) throw new Error('not allowed from this window');
    return { ok: true, value: await fn(...a) };
  } catch (x) { mlog('shared address book: ' + x.message); return { ok: false, message: x.message }; }
};
ipcMain.handle('shared:default', sharedWrap(() => ''));      // (older pages asked for an automatic folder: there is none)
ipcMain.handle('shared:choose', sharedWrap(async current => {
  const r = await dialog.showOpenDialog(win, { title: 'Folder for the shared address book', buttonLabel: 'Share here',
    message: 'Choose a folder that a sync service (OneDrive, Google Drive, Dropbox, iCloud Drive) or a network drive keeps in step on your computers.',
    defaultPath: current || suggestFolder(), properties: ['openDirectory', 'createDirectory'] });
  return r.canceled || !r.filePaths.length ? '' : r.filePaths[0];
}));
ipcMain.handle('shared:list', sharedWrap(folder => {
  sharedPath(folder, ABS_PROBE);
  if (!fs.existsSync(folder)) {
    if (!fs.existsSync(path.dirname(folder))) throw new Error('the folder ' + folder + ' isn’t there (is the sync service running?)');
    fs.mkdirSync(folder);
  }
  // A file the sync service is still downloading or uploading can refuse to be read for a moment: try again once, else skip it this time
  const read = name => { try { return fs.readFileSync(path.join(folder, name), 'utf8'); } catch (e) { return e; } };
  return fs.readdirSync(folder).filter(n => SHARED_FILE.test(n)).map(name => {
    let r = read(name); if (r instanceof Error) { const until = Date.now() + 300; while (Date.now() < until) { /* short wait */ } r = read(name); }
    return r instanceof Error ? { name, error: r.code || r.message } : { name, text: r };
  });
}));
// Tell the page as soon as anything changes in the folder (another computer's file arriving through the sync service)
let sharedWatcher = null, sharedTimer = 0;
ipcMain.handle('shared:watch', sharedWrap(folder => {
  sharedPath(folder, ABS_PROBE);
  if (sharedWatcher) { sharedWatcher.close(); sharedWatcher = null; }
  sharedWatcher = fs.watch(folder, (ev, name) => {
    if (name && !SHARED_FILE.test(String(name))) return;
    clearTimeout(sharedTimer); sharedTimer = setTimeout(() => { if (win && !win.isDestroyed()) win.webContents.send('shared:changed'); }, 250);
  });
  sharedWatcher.on('error', () => { try { sharedWatcher.close(); } catch (e) { /* gone */ } sharedWatcher = null; });
  return true;
}));
ipcMain.handle('shared:device', sharedWrap(() => require('os').hostname()));

// ------------------------------------------------------------------ the same address book straight across the network
// Off until the page switches it on, and then only on networks approved here once (your home or office), recognised
// by the router's hardware address. Everything sent is encrypted with the key kept in the shared folder.
const { Lan } = require('./lan');
const { execFile } = require('child_process');
let lan = null, lanWanted = '', lanTimer = 0, lanLast = { on: false, peers: [] };
function lanId() {
  const f = path.join(app.getPath('userData'), 'lan-id.txt');
  try { const v = fs.readFileSync(f, 'utf8').trim(); if (v) return v; } catch (e) { /* first time */ }
  const v = require('crypto').randomBytes(8).toString('hex'); try { fs.writeFileSync(f, v); } catch (e) { /* kept for this run */ } return v;
}
const lanName = () => ({ darwin: 'Mac', win32: 'Windows', linux: 'Linux' }[process.platform] || 'Computer') + ' - ' + require('os').hostname().replace(/\.local$/i, '');
const netFile = () => path.join(app.getPath('userData'), 'lan-networks.json');
const approved = () => { try { const a = JSON.parse(fs.readFileSync(netFile(), 'utf8')); return Array.isArray(a) ? a : []; } catch (e) { return []; } };
const run = (cmd, args) => new Promise(ok => execFile(cmd, args, { timeout: 4000, windowsHide: true }, (err, out) => ok(err ? '' : String(out))));
// The network this computer is on: its router's address and hardware (MAC) address
async function currentNetwork() {
  if (process.env.LABEL_DESK_TEST_NETWORK) return { id: process.env.LABEL_DESK_TEST_NETWORK, label: 'test network' };
  let gw = '', mac = '';
  if (process.platform === 'darwin') {
    gw = ((await run('/sbin/route', ['-n', 'get', 'default'])).match(/gateway:\s*(\d+\.\d+\.\d+\.\d+)/) || [])[1] || '';
    if (gw) mac = ((await run('/usr/sbin/arp', ['-n', gw])).match(/ at ([0-9a-f]{1,2}(?::[0-9a-f]{1,2}){5})/i) || [])[1] || '';
  } else if (process.platform === 'win32') {
    gw = ((await run('route', ['print', '-4', '0.0.0.0'])).match(/^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\d+\.\d+\.\d+\.\d+)/m) || [])[1] || '';
    if (gw) mac = ((await run('arp', ['-a', gw])).match(new RegExp(gw.replace(/\./g, '\\.') + '\\s+([0-9a-f]{2}(?:-[0-9a-f]{2}){5})', 'i')) || [])[1] || '';
  } else {
    gw = ((await run('ip', ['route', 'show', 'default'])).match(/via (\d+\.\d+\.\d+\.\d+)/) || [])[1] || '';
    if (gw) mac = ((await run('ip', ['neigh', 'show', gw])).match(/lladdr ([0-9a-f:]{17})/i) || [])[1] || '';
  }
  if (!gw || !mac) return null;
  return { id: require('crypto').createHash('sha256').update(gw + '|' + mac.toLowerCase().replace(/-/g, ':')).digest('hex').slice(0, 24), label: 'router ' + gw };
}
function lanTell(info) { lanLast = info; if (win && !win.isDestroyed()) win.webContents.send('lan:peers', info); return info; }
async function lanRefresh() {
  if (!lanWanted) { if (lan) lan.stop(); return lanTell({ on: false, peers: [] }); }
  const n = await currentNetwork();
  if (!n || !approved().includes(n.id)) {
    if (lan && lan.server) { lan.stop(); mlog('wi-fi: paused on a network not approved here'); }
    return lanTell({ on: false, peers: [], reason: n ? 'unapproved' : 'nonetwork', network: n ? n.label : '' });
  }
  if (!lan) lan = new Lan({ log: mlog, id: lanId(), name: lanName(), targets: process.env.LABEL_DESK_LAN_TARGETS ? process.env.LABEL_DESK_LAN_TARGETS.split(',') : undefined,
    onBook: (book, from) => { if (win && !win.isDestroyed()) win.webContents.send('lan:book', book, from); },
    onPeers: info => lanTell(info) });
  if (!lan.server) await lan.start(lanWanted);
  return lanTell(lan.info());
}
ipcMain.handle('lan:start', sharedWrap(async folder => {
  sharedPath(folder, ABS_PROBE); lanWanted = folder;
  clearInterval(lanTimer); lanTimer = setInterval(() => lanRefresh().catch(e => mlog('wi-fi: ' + e.message)), 30000);   // notices a change of network
  return lanRefresh();
}));
ipcMain.handle('lan:stop', sharedWrap(() => { lanWanted = ''; clearInterval(lanTimer); if (lan) lan.stop(); return lanTell({ on: false, peers: [] }); }));
ipcMain.handle('lan:approve', sharedWrap(async () => {
  const n = await currentNetwork(); if (!n) throw new Error('this network can’t be recognised');
  const a = approved(); if (!a.includes(n.id)) { a.push(n.id); fs.writeFileSync(netFile(), JSON.stringify(a)); mlog('wi-fi: approved ' + n.label); }
  return lanRefresh();
}));
ipcMain.handle('lan:forget', sharedWrap(async () => {
  const n = await currentNetwork(); if (n) fs.writeFileSync(netFile(), JSON.stringify(approved().filter(x => x !== n.id)));
  return lanRefresh();
}));
ipcMain.handle('lan:send', sharedWrap(book => lan && lan.server ? lan.send(String(book)) : 0));
ipcMain.handle('shared:write', sharedWrap((folder, name, text) => {
  if (String(text).length > 20 * 1024 * 1024) throw new Error('address book too large');
  const file = sharedPath(folder, name), tmp = path.join(folder, '.' + name + '.saving');
  fs.mkdirSync(folder, { recursive: true });
  fs.writeFileSync(tmp, String(text), 'utf8');
  try { fs.renameSync(tmp, file); }                     // whole file at once, so the sync service never uploads half of it
  catch (e) { try { fs.unlinkSync(tmp); } catch (x) { /* gone */ } fs.writeFileSync(file, String(text), 'utf8'); }
  mlog('shared address book: saved ' + name);
}));
ipcMain.handle('shared:remove', sharedWrap((folder, name) => { fs.unlinkSync(sharedPath(folder, name)); mlog('shared address book: merged and removed ' + name); }));
// ------------------------------------------------------------------ Microsoft 365 sign-in (for sharing through SharePoint/OneDrive)
// Microsoft's sign-in page opens in the browser and comes back to a one-off address on this computer
// (http://localhost:<port>). The long-lived sign-in (refresh token) is kept here, encrypted with the system's own
// protected storage, and never given to the page; the page gets only short-lived access tokens.
const { safeStorage } = require('electron');
const LOGIN = process.env.LABEL_DESK_TEST === '1' && process.env.LABEL_DESK_TEST_LOGIN || 'https://login.microsoftonline.com';   // (a stand-in only in the test runs)
const m365File = () => path.join(app.getPath('userData'), 'm365.bin');
function m365Keep(rt) {
  try {
    if (!rt) { fs.rmSync(m365File(), { force: true }); return; }
    const data = safeStorage.isEncryptionAvailable() ? safeStorage.encryptString(rt) : Buffer.from('plain:' + rt);
    fs.writeFileSync(m365File(), data, { mode: 0o600 });
  } catch (e) { mlog('microsoft 365: couldn’t keep the sign-in: ' + e.message); }
}
function m365Kept() {
  try { const b = fs.readFileSync(m365File()); return b.subarray(0, 6).toString() === 'plain:' ? b.subarray(6).toString() : safeStorage.decryptString(b); } catch (e) { return ''; }
}
const tenantOk = t => typeof t === 'string' && /^[A-Za-z0-9.-]{1,100}$/.test(t);
async function m365Post(tenant, body) {
  if (!tenantOk(tenant)) throw new Error('bad directory name');
  const r = await fetch(LOGIN + '/' + tenant + '/oauth2/v2.0/token', { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: String(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { if (j.error === 'invalid_grant') m365Keep(''); throw new Error(j.error_description ? j.error_description.split('\r\n')[0] : (j.error || 'sign-in refused')); }
  if (j.refresh_token) m365Keep(j.refresh_token);
  delete j.refresh_token; return j;
}
ipcMain.handle('m365:signin', sharedWrap(authUrl => new Promise((resolve, reject) => {
  if (typeof authUrl !== 'string' || !authUrl.startsWith(LOGIN + '/') || !/\/oauth2\/v2\.0\/authorize\?/.test(authUrl)) throw new Error('not a Microsoft sign-in address');
  let done = false, redirect = '';
  const server = http.createServer((req, res) => {
    const u = new URL(req.url, 'http://localhost');
    if (u.pathname !== '/' || !(u.searchParams.get('code') || u.searchParams.get('error'))) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
    res.end('<!doctype html><meta charset="utf-8"><title>Label Desk</title><body style="font:16px system-ui;padding:40px">' + (u.searchParams.get('code') ? 'Signed in. You can close this tab and go back to Label Desk.' : 'Not signed in. You can close this tab.') + '</body>');
    done = true; clearTimeout(timer); server.close();
    if (win && !win.isDestroyed()) { if (win.isMinimized()) win.restore(); win.focus(); }
    resolve({ query: u.search, redirectUri: redirect });
  });
  const timer = setTimeout(() => { if (!done) { server.close(); reject(new Error('the sign-in took too long')); } }, 10 * 60e3);
  server.listen(0, '127.0.0.1', () => {
    redirect = 'http://localhost:' + server.address().port;
    shell.openExternal(authUrl + '&redirect_uri=' + encodeURIComponent(redirect));
  });
})));
ipcMain.handle('m365:token', sharedWrap((tenant, body) => {
  const b = new URLSearchParams(String(body));
  if (b.get('grant_type') !== 'authorization_code') throw new Error('not allowed');
  return m365Post(tenant, b);
}));
ipcMain.handle('m365:refresh', sharedWrap((tenant, clientId, scope) => {
  const rt = m365Kept(); if (!rt) throw new Error('signed out');
  return m365Post(tenant, new URLSearchParams({ client_id: String(clientId), grant_type: 'refresh_token', refresh_token: rt, scope: String(scope) }));
}));
ipcMain.handle('m365:signout', sharedWrap(() => { m365Keep(''); return true; }));

// Backups: only "YYYY-MM-DD_Label Desk Backup - ….json" files, only in the Backups folder inside the chosen folder
function backupPath(folder, name) {
  sharedPath(folder, ABS_PROBE);
  if (name !== undefined && (typeof name !== 'string' || !BACKUP_FILE.test(name))) throw new Error('not a backup file: ' + name);
  return name === undefined ? path.join(folder, 'Backups') : path.join(folder, 'Backups', name);
}
ipcMain.handle('backup:list', sharedWrap(folder => {
  const d = backupPath(folder); if (!fs.existsSync(d)) return [];
  return fs.readdirSync(d).filter(n => BACKUP_FILE.test(n)).map(name => { let size = 0; try { size = fs.statSync(path.join(d, name)).size; } catch (e) { /* busy */ } return { name, size }; });
}));
ipcMain.handle('backup:read', sharedWrap((folder, name) => fs.readFileSync(backupPath(folder, name), 'utf8')));
ipcMain.handle('backup:write', sharedWrap((folder, name, text) => {
  if (String(text).length > 50 * 1024 * 1024) throw new Error('backup too large');
  const file = backupPath(folder, name); fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = file + '.saving'; fs.writeFileSync(tmp, String(text), 'utf8');
  try { fs.renameSync(tmp, file); } catch (e) { try { fs.unlinkSync(tmp); } catch (x) { /* gone */ } fs.writeFileSync(file, String(text), 'utf8'); }
}));
ipcMain.handle('backup:remove', sharedWrap((folder, name) => { fs.unlinkSync(backupPath(folder, name)); }));

// ------------------------------------------------------------------ window
function createWindow() {
  win = new BrowserWindow({
    width: 1320, height: 900, minWidth: 380, minHeight: 520, title: 'Label Desk', backgroundColor: '#eceef2', show: false,
    autoHideMenuBar: true, icon: path.join(__dirname, 'build', 'icon.png'),
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, sandbox: true, enableBlinkFeatures: 'WebBluetooth' }
  });
  win.once('ready-to-show', () => { mlog('window shown'); win.show(); });
  win.webContents.on('will-navigate', (e, url) => { if (!url.startsWith(ORIGIN + '/')) { e.preventDefault(); if (/^https:/i.test(url)) shell.openExternal(url); } });
  win.webContents.on('will-redirect', (e, url) => { if (!url.startsWith(ORIGIN + '/')) e.preventDefault(); });
  win.webContents.on('select-bluetooth-device', onSelectDevice);
  win.webContents.on('did-finish-load', () => { mlog('page loaded'); sendFiles(queuedFiles.splice(0)); });
  win.on('closed', () => { win = null; });
  win.loadURL(ORIGIN + '/index.html');
}

// Nothing but this app's own pages, no embedded web views, and only the browser permissions Label Desk needs
app.on('web-contents-created', (e, wc) => {
  wc.on('will-attach-webview', ev => ev.preventDefault());
  wc.setWindowOpenHandler(({ url }) => { if (/^https:/i.test(url)) shell.openExternal(url); return { action: 'deny' }; });
});
const ALLOWED_PERMISSIONS = new Set(['bluetooth', 'clipboard-sanitized-write', 'clipboard-read', 'fileSystem']);
app.whenReady().then(() => {
  const ours = u => String(u || '').startsWith(ORIGIN + '/');
  session.defaultSession.setPermissionRequestHandler((wc, perm, cb, d) => cb(ALLOWED_PERMISSIONS.has(perm) && ours(d && d.requestingUrl || wc.getURL())));
  session.defaultSession.setPermissionCheckHandler((wc, perm, origin) => ALLOWED_PERMISSIONS.has(perm) && ours(String(origin || '') + '/'));
  protocol.handle('app', req => {
    const { pathname } = new URL(req.url);
    const file = path.normalize(path.join(APP_DIR, decodeURIComponent(pathname)));
    if (!file.startsWith(APP_DIR + path.sep)) return new Response('Not found', { status: 404 });
    return net.fetch(pathToFileURL(file).toString());
  });
  if (process.platform === 'darwin') {
    Menu.setApplicationMenu(Menu.buildFromTemplate([{ role: 'appMenu' }, { role: 'fileMenu' }, { role: 'editMenu' }, { role: 'viewMenu' }, { role: 'windowMenu' }]));
  } else Menu.setApplicationMenu(null);
  createWindow();
  if (process.platform !== 'darwin') sendFiles(process.argv.slice(1));
  app.on('activate', () => { if (!win) createWindow(); });
});
app.on('window-all-closed', () => app.quit());
// Closing: let go of the printer cleanly (so it is free again at once, for this app's next start or a phone),
// save what the page stored, and make sure the app really ends: on the Mac the Bluetooth library's own thread
// can otherwise keep a closed Label Desk running in the background.
let released = false;
app.on('will-quit', e => {
  if (released) return;
  released = true; e.preventDefault();
  mlog('quitting');
  if (ble) { for (const id of [...ble.links.keys()]) ble.disconnect(id); ble.stopScan().catch(() => {}); }
  if (lan) lan.stop();
  try { session.defaultSession.flushStorageData(); } catch (x) { /* nothing to save */ }
  // safety net, run outside the app: if Label Desk is still there a few seconds after closing, end it
  try {
    const pid = process.pid;
    // (Windows: not detached, because a detached command shows its window even when asked to hide it)
    if (process.platform === 'win32') spawn('cmd.exe', ['/d', '/c', 'ping -n 5 127.0.0.1 >nul & taskkill /F /FI "PID eq ' + pid + '" /FI "IMAGENAME eq Label Desk.exe" >nul 2>&1'], { stdio: 'ignore', windowsHide: true }).unref();
    else spawn('/bin/sh', ['-c', 'sleep 4; ps -p ' + pid + ' -o comm= | grep -q "Label Desk" && kill -9 ' + pid], { detached: true, stdio: 'ignore' }).unref();
  } catch (x) { mlog('quit: safety net not started: ' + x.message); }
  setTimeout(() => {
    if (ble) { try { ble.noble.stop(); } catch (x) { /* already stopped */ } }
    mlog('closed');
    app.exit(0);
  }, ble ? 300 : 50);
});

// for the automatic checks only
if (process.env.LABEL_DESK_TEST === '1') global.__ld = { onSelectDevice, readPrinter, writePrinter, ble, get win() { return win; }, get pending() { return pending; }, get chooser() { return chooser; },
  setAuto: v => { autoMode = v; if (v) { autoAttempt++; autoStartedAt = Date.now(); } }, readLog: () => { try { return fs.readFileSync(logFile, 'utf8'); } catch (e) { return ''; } } };
