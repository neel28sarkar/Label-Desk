// Label Desk apps (Android, Mac, Windows): gives the page the same navigator.bluetooth calls it uses in Chrome,
// carried out by the app's own Bluetooth code (window.LDBle): Android's Bluetooth in the Android app, the computer's
// own Bluetooth in the Mac and Windows apps. It also tells the page it runs inside an app (window.labelDeskNative).
(() => {
  'use strict';
  const B = window.LDBle;
  if (!B) return;
  const calls = new Map(); let seq = 0;
  const call = (fn, ...args) => new Promise((resolve, reject) => { const id = ++seq; calls.set(id, { resolve, reject }); B[fn](id, ...args); });
  const err = (name, msg) => new DOMException(msg, name);
  const devices = new Map();
  let autoPick = false, filesHandler = null; const queuedFiles = [];
  const fromB64 = s => { const b = atob(s), u = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) u[i] = b.charCodeAt(i); return u; };
  const toB64 = v => {
    const u = v instanceof Uint8Array ? v : ArrayBuffer.isView(v) ? new Uint8Array(v.buffer, v.byteOffset, v.byteLength) : new Uint8Array(v);
    let s = ''; for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000));
    return [btoa(s), u.length];
  };
  const P = { 2: 'read', 4: 'writeWithoutResponse', 8: 'write', 16: 'notify', 32: 'indicate' };

  class Characteristic extends EventTarget {
    constructor(service, uuid, props) {
      super(); this.service = service; this.uuid = uuid; this.value = null;
      this.properties = { broadcast: false, read: false, writeWithoutResponse: false, write: false, notify: false, indicate: false, authenticatedSignedWrites: false };
      for (const [bit, name] of Object.entries(P)) if (props & +bit) this.properties[name] = true;
    }
    _write(v, withResponse) {
      const gatt = this.service.device.gatt, [b64, n] = toB64(v);
      if (!gatt.connected) return Promise.reject(err('NetworkError', 'GATT Server is disconnected.'));
      if (n > gatt._maxWrite) return Promise.reject(err('NotSupportedError', 'Value too long for this connection (' + gatt._maxWrite + ' bytes max)'));
      return call('write', this.service.device.id, this.service.uuid, this.uuid, b64, !!withResponse).then(() => undefined);
    }
    writeValueWithoutResponse(v) { return this._write(v, false); }
    writeValueWithResponse(v) { return this._write(v, true); }
    writeValue(v) { return this._write(v, !this.properties.writeWithoutResponse); }
    async startNotifications() { await call('notify', this.service.device.id, this.service.uuid, this.uuid, true); return this; }
    async stopNotifications() { await call('notify', this.service.device.id, this.service.uuid, this.uuid, false); return this; }
    async readValue() { const b = fromB64(await call('read', this.service.device.id, this.service.uuid, this.uuid)); this.value = new DataView(b.buffer); return this.value; }
  }
  class Service {
    constructor(device, s) { this.device = device; this.uuid = s.uuid; this.isPrimary = true; this._chars = s.chars.map(c => new Characteristic(this, c.uuid, c.props)); }
    async getCharacteristics(u) { const l = u ? this._chars.filter(c => c.uuid === norm(u)) : this._chars; if (!l.length) throw err('NotFoundError', 'No characteristics found'); return l; }
    async getCharacteristic(u) { return (await this.getCharacteristics(u))[0]; }
  }
  const norm = u => typeof u === 'number' ? '0000' + u.toString(16).padStart(4, '0') + '-0000-1000-8000-00805f9b34fb' : String(u).toLowerCase();
  class Gatt {
    constructor(device) { this.device = device; this.connected = false; this._services = []; this._maxWrite = 20; }
    async connect() {
      const r = await call('connect', this.device.id);
      this._services = r.services.map(s => new Service(this.device, s)); this._maxWrite = r.maxWrite || 20; this.connected = true;
      return this;
    }
    disconnect() { B.disconnect(this.device.id); this._gone(); }
    _gone() { if (!this.connected) return; this.connected = false; setTimeout(() => this.device.dispatchEvent(new Event('gattserverdisconnected')), 0); }
    async getPrimaryServices(u) {
      if (!this.connected) throw err('NetworkError', 'GATT Server is disconnected.');
      const l = u ? this._services.filter(s => s.uuid === norm(u)) : this._services;
      if (!l.length) throw err('NotFoundError', 'No services found'); return l;
    }
    async getPrimaryService(u) { return (await this.getPrimaryServices(u))[0]; }
  }
  class Device extends EventTarget { constructor(id, name) { super(); this.id = id; this.name = name || ''; this.gatt = new Gatt(this); } }
  const device = d => { let x = devices.get(d.id); if (!x) { x = new Device(d.id, d.name); devices.set(d.id, x); } if (d.name) x.name = d.name; return x; };

  // Answers from the app
  window.__ldBle = {
    done(id, ok, payload, name, message) { const c = calls.get(id); if (!c) return; calls.delete(id); if (ok) c.resolve(payload); else c.reject(err(name || 'NetworkError', message || 'Bluetooth error')); },
    changed(devId, svc, chr, b64) {
      const d = devices.get(devId); if (!d) return;
      for (const s of d.gatt._services) if (s.uuid === svc) for (const c of s._chars) if (c.uuid === chr) {
        const u = fromB64(b64); c.value = new DataView(u.buffer); c.dispatchEvent(new Event('characteristicvaluechanged'));
      }
    },
    disconnected(devId) { const d = devices.get(devId); if (d) d.gatt._gone(); },
    ready() { window.dispatchEvent(new Event('labeldesk-printer-back')); },     // the app reconnected by itself (computer woke)
    openFiles(list) { const files = list.map(f => ({ name: f.name, data: fromB64(f.b64) })); if (filesHandler) filesHandler(files); else queuedFiles.push(...files); }
  };
  // Desktop apps hand their answers over through a callback; the Android app calls window.__ldBle directly.
  if (B.onEvent) B.onEvent((type, a, b, c, d, e) => window.__ldBle[type](a, b, c, d, e));

  Object.defineProperty(navigator, 'bluetooth', { configurable: true, value: {
    getAvailability: () => Promise.resolve(true),
    async requestDevice() {
      if (autoPick) {                                       // reconnecting to the printer used last time: no list
        autoPick = false; const r = JSON.parse(B.remembered() || 'null');
        if (!r) throw err('NotFoundError', 'No printer remembered');
        return device(r);
      }
      return device(await call('choose'));
    },
    async getDevices() { const r = JSON.parse(B.remembered() || 'null'); return r ? [device(r)] : []; }
  } });

  const host = window.labelDeskHost || null;          // desktop apps: platform, log file, files opened with "Open With"
  window.labelDeskNative = {
    platform: host ? host.platform : 'android',
    pickRemembered: async () => { if (!B.remembered()) return false; autoPick = true; window.__ldNativeRequest && window.__ldNativeRequest(); return true; },
    autoDone: () => { autoPick = false; },
    log: host ? host.log : undefined,
    setPace: B.pace ? level => B.pace(level) : undefined,
    saveFile: B.saveFile ? (name, mime, bytes) => call('saveFile', name, mime, toB64(bytes)[0]) : undefined,
    onOpenFiles: cb => { filesHandler = cb; if (host) host.onOpenFiles(cb); if (queuedFiles.length) cb(queuedFiles.splice(0)); },
    // Microsoft 365 sign-in carried out by the Android app (the desktop apps have their own, in labelDeskShared)
    m365: !host && B.m365Token ? {
      open: url => B.m365Open(url),
      token: (tenant, body) => call('m365Token', tenant, body),
      refresh: (tenant, clientId, scope) => call('m365Refresh', tenant, clientId, scope),
      signOut: () => B.m365SignOut()
    } : undefined
  };
})();
