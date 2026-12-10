// Bridge between the Label Desk page and the desktop app. Exposes only these few calls.
'use strict';
const { contextBridge, ipcRenderer } = require('electron');

let filesHandler = null;
const queued = [];
ipcRenderer.on('ld:open-files', (e, files) => { if (filesHandler) filesHandler(files); else queued.push(...files); });
const onOpenFiles = cb => { filesHandler = cb; if (queued.length) cb(queued.splice(0)); };
const log = line => ipcRenderer.send('ld:log', String(line));

// The shared address book: files in a folder you choose (main.js reads and writes only those files)
const shared = (channel, ...a) => ipcRenderer.invoke(channel, ...a).then(r => { if (!r || !r.ok) throw new Error(r ? r.message : 'no answer'); return r.value; });
contextBridge.exposeInMainWorld('labelDeskShared', {
  platform: process.platform,
  defaultFolder: () => shared('shared:default'),
  choose: current => shared('shared:choose', String(current || '')),
  list: folder => shared('shared:list', String(folder || '')),
  write: (folder, name, text) => shared('shared:write', String(folder || ''), String(name), String(text)),
  remove: (folder, name) => shared('shared:remove', String(folder || ''), String(name)),
  deviceName: () => shared('shared:device'),
  m365SignIn: url => shared('m365:signin', String(url)),
  m365Token: (tenant, body) => shared('m365:token', String(tenant), String(body)),
  m365Refresh: (tenant, clientId, scope) => shared('m365:refresh', String(tenant), String(clientId), String(scope)),
  m365SignOut: () => shared('m365:signout'),
  backupList: folder => shared('backup:list', String(folder || '')),
  backupRead: (folder, name) => shared('backup:read', String(folder || ''), String(name)),
  backupWrite: (folder, name, text) => shared('backup:write', String(folder || ''), String(name), String(text)),
  backupRemove: (folder, name) => shared('backup:remove', String(folder || ''), String(name)),
  watch: folder => shared('shared:watch', String(folder || '')),
  onChange: cb => ipcRenderer.on('shared:changed', () => cb()),
  // the same address book straight to your other computers on an approved network
  lanStart: folder => shared('lan:start', String(folder || '')),
  lanSend: book => shared('lan:send', String(book)),
  lanStop: () => shared('lan:stop'),
  lanApprove: () => shared('lan:approve'),
  lanForget: () => shared('lan:forget'),
  onLanBook: cb => ipcRenderer.on('lan:book', (e, book, from) => cb(String(book), String(from))),
  onLanPeers: cb => ipcRenderer.on('lan:peers', (e, info) => cb(info))
});

// The printer list window
contextBridge.exposeInMainWorld('labelDeskChooser', {
  onDevices: cb => ipcRenderer.on('ld:devices', (e, list) => cb(list)),
  choose: id => ipcRenderer.send('ld:choose', id),
  cancel: () => ipcRenderer.send('ld:cancel')
});

if (ipcRenderer.sendSync('ble:mode') === 'native') {
  // Bluetooth through the computer itself: the page's native-bridge.js uses these, the same calls as the Android app.
  let handler = null; const early = [];
  ipcRenderer.on('ble:event', (e, ...a) => { if (handler) handler(...a); else early.push(a); });
  const call = (channel, id, ...args) => ipcRenderer.invoke(channel, ...args).then(r => { if (handler) handler('done', id, r.ok, r.ok ? (r.value === undefined ? null : r.value) : null, r.name || '', r.message || ''); });
  contextBridge.exposeInMainWorld('LDBle', {
    onEvent: cb => { handler = cb; for (const a of early.splice(0)) cb(...a); },
    remembered: () => ipcRenderer.sendSync('ble:remembered'),
    choose: id => call('ble:choose', id),
    connect: (id, dev) => call('ble:connect', id, dev),
    write: (id, dev, svc, chr, b64, withResponse) => call('ble:write', id, dev, svc, chr, b64, withResponse),
    notify: (id, dev, svc, chr, on) => call('ble:notify', id, dev, svc, chr, on),
    read: (id, dev, svc, chr) => call('ble:read', id, dev, svc, chr),
    disconnect: dev => ipcRenderer.send('ble:disconnect', dev),
    pace: level => ipcRenderer.send('ble:pace', String(level))
  });
  contextBridge.exposeInMainWorld('labelDeskHost', { platform: process.platform, log, onOpenFiles });
} else {
  // Bluetooth through the browser engine (Windows on ARM)
  contextBridge.exposeInMainWorld('labelDeskNative', {
    platform: process.platform,
    pickRemembered: () => ipcRenderer.invoke('ld:pick-remembered'),
    autoDone: () => ipcRenderer.send('ld:auto-done'),
    log, onOpenFiles
  });
}
