// Label Desk desktop: talks to the printer through the computer's own Bluetooth (CoreBluetooth on the Mac,
// WinRT on Windows) instead of the browser engine. The browser engine has to search before every connection,
// and right after launch it can miss the printer for many seconds. Here the printer remembered by its ID is
// connected directly, without searching, starting the moment the app launches.
// Used when @stoprocent/noble loads; otherwise (Windows on ARM) the app falls back to the browser engine.
'use strict';
const { EventEmitter } = require('events');

// Bluetooth services Label Desk prints through (the same list the page uses), in noble's short form.
const PRINT_SERVICES = ['18f0', 'ff00', 'ffe0', 'fee7', 'ae30', 'ae3a', 'ae00', 'fff0', 'ffb0', 'abf0', 'ff80', 'e0ff', 'ffd0',
  '49535343fe7d4ae58fa99fafd205e455', 'e7810a7173ae499d8c15faa9aef0c3f2', '6e400001b5a3f393e0a9e50e24dcca9e'];
const PROPS = { read: 2, writeWithoutResponse: 4, write: 8, notify: 16, indicate: 32 };
// Mac: every 8th quick write (every 16th when sending faster than Standard) waits for the printer, so the Mac's
// send queue never overflows (it drops data silently when full).
const BARRIER_EVERY = { standard: 8, fast: 16, full: 16 };

const full = u => { u = String(u).toLowerCase().replace(/-/g, ''); if (u.length === 4) u = '0000' + u + '00001000800000805f9b34fb';
  return u.length === 32 ? u.slice(0, 8) + '-' + u.slice(8, 12) + '-' + u.slice(12, 16) + '-' + u.slice(16, 20) + '-' + u.slice(20) : u; };
const short = u => { const s = String(u).toLowerCase().replace(/-/g, ''); return /^0000[0-9a-f]{4}00001000800000805f9b34fb$/.test(s) ? s.slice(4, 8) : s; };
const err = (name, message) => Object.assign(new Error(message), { bleName: name });
const withTimeout = (p, ms, what) => { let t; return Promise.race([p, new Promise((_, rej) => { t = setTimeout(() => rej(err('NetworkError', what)), ms); })]).finally(() => clearTimeout(t)); };

class NativeBle extends EventEmitter {
  constructor(noble, log, store) {
    super();
    this.noble = noble; this.log = log; this.store = store;        // store: { read() -> {nid,name,service}|null, write(p) }
    this.links = new Map(); this.scanUsers = 0; this.found = new Map(); this.pace = 'standard';
    this.isMac = process.platform === 'darwin' || process.env.LABEL_DESK_FAKE_MAC === '1';
    noble.on('stateChange', s => this.log('bluetooth: ' + s));
    noble.on('discover', p => this._onDiscover(p));
  }
  powered(ms = 4000) {
    if (this.noble.state === 'poweredOn') return Promise.resolve();
    return withTimeout(this.noble.waitForPoweredOnAsync(ms + 500), ms, 'Bluetooth is switched off or not allowed for Label Desk')
      .catch(e => { throw err(this.noble.state === 'unauthorized' ? 'SecurityError' : 'NetworkError',
        this.noble.state === 'unauthorized' ? 'Allow Bluetooth for Label Desk in System Settings › Privacy & Security › Bluetooth' : e.message); });
  }

  // ---------------------------------------------------------------- searching (first-time printer list, and fallback)
  async startScan() {
    this.scanUsers++;
    if (this.scanUsers !== 1) return;
    try { await this.powered(); await this.noble.startScanningAsync([], false); this.log('bluetooth: searching'); }
    catch (e) { this.scanUsers = 0; throw e; }
  }
  async stopScan() {
    this.scanUsers = Math.max(0, this.scanUsers - 1);
    if (!this.scanUsers) { try { await this.noble.stopScanningAsync(); } catch (e) { /* already stopped */ } }
  }
  _onDiscover(p) {
    const name = (p.advertisement && p.advertisement.localName) || '';
    const known = this.found.get(p.id);
    if (!known || (name && !known.name)) { this.found.set(p.id, { id: p.id, name: name || (known && known.name) || '', peripheral: p }); this.emit('devices'); }
    this.emit('seen', p, name);
  }
  devices() { return [...this.found.values()].map(d => ({ id: d.id, name: d.name })); }

  // ---------------------------------------------------------------- connecting
  // The printer used last time. One remembered before this version (by the browser engine) has no ID here yet:
  // it is then found by its name once, and its ID kept from then on.
  remembered() {
    const r = this.store.read();
    if (r && r.nid) return { id: r.nid, name: r.name || '' };
    return r && r.name ? { id: 'name:' + r.name, name: r.name } : null;
  }
  remember(id, name) {
    const r = this.store.read() || {}, same = r.nid ? r.nid === id : !!(r.name && r.name === name);
    this.store.write(Object.assign(r, { nid: id, name: name || r.name || '', service: same ? r.service : undefined }));
  }

  // Connect (or join a connection already starting); resolves with the printer's services for the page.
  connect(id) {
    let link = this.links.get(id);
    if (link && link.state === 'ready') return Promise.resolve(link.payload);
    if (link && link.state === 'connecting') return link.promise;
    link = { id, state: 'connecting', t0: Date.now(), writes: 0, chars: new Map(), q: Promise.resolve() };
    this.links.set(id, link);
    link.promise = this._open(link).then(payload => { link.state = 'ready'; link.payload = payload; return payload; },
      e => { link.state = 'closed'; if (this.links.get(id) === link) this.links.delete(id); this._drop(link); throw e; });
    link.promise.catch(() => {});
    return link.promise;
  }
  async _open(link) {
    await this.powered();
    const saved = this.store.read() || {};
    let peripheral = await this._reach(link, saved);
    link.peripheral = peripheral;
    const tConnected = Date.now();
    peripheral.once('disconnect', () => this._closed(link, 'printer disconnected'));
    const wanted = saved.service ? [short(saved.service)] : PRINT_SERVICES;
    // (noble's "some services" call fails unless the printer has every one asked for, so: services, then their characteristics)
    const look = uuids => withTimeout(peripheral.discoverServicesAsync(uuids), 6000, "Couldn't read the printer's services");
    let list = await look(wanted);
    if (!list.length && saved.service) list = await look(PRINT_SERVICES);   // the remembered service has gone (another printer with that name?)
    // Packet size: the computer agrees it with the printer a moment after connecting. When the printer's details are
    // already known (reconnecting after it woke up) everything above is done before that, and the size still reads
    // as 20 bytes, which would make printing ten times slower. Wait for the agreed size; the Mac only reports it
    // when asked, so it is asked again each time.
    if (!(peripheral.mtu > 23)) {
      const t = Date.now(), limit = this.isMac ? 1500 : 600;
      while (!(peripheral.mtu > 23) && Date.now() - t < limit && peripheral.state === 'connected') {
        await new Promise(r => setTimeout(r, 100));
        if (this.isMac && list.length) list = await look(list.map(x => x.uuid));
      }
      this.log('bluetooth: packet size ' + (peripheral.mtu > 23 ? 'agreed' : 'not reported') + ' after ' + (Date.now() - t) + ' ms');
    }
    const found = await Promise.all(list.map(async s => ({ uuid: s.uuid, characteristics: await withTimeout(s.discoverCharacteristicsAsync([]), 6000, "Couldn't read the printer's services") })));
    if (!saved.service && found.length === 1) this.store.write(Object.assign(this.store.read() || {}, { service: full(found[0].uuid) }));
    const services = found.map(s => ({ uuid: full(s.uuid), chars: s.characteristics.map(c => {
      link.chars.set(full(s.uuid) + '/' + full(c.uuid), c);
      return { uuid: full(c.uuid), props: (c.properties || []).reduce((n, p) => n | (PROPS[p] || 0), 0) };
    }) }));
    // Largest write the link takes: the Mac reports it; Windows doesn't, so start large and let the page step down if refused.
    const mtu = peripheral.mtu;
    const maxWrite = this.isMac ? (mtu && mtu > 20 ? Math.min(512, mtu) : 20) : (mtu && mtu > 23 ? Math.min(512, mtu - 3) : 512);
    this.log('bluetooth: ' + (peripheral.advertisement && peripheral.advertisement.localName || link.id) + ' connected in ' + (tConnected - link.t0) + ' ms, services in ' + (Date.now() - tConnected) + ' ms, writes up to ' + maxWrite + ' bytes');
    return { services, maxWrite };
  }
  // Reach the printer: straight to its ID (no search). If that ID isn't known to this computer yet, or nothing has
  // happened after a moment, also search, and connect to it the moment it is seen (by ID, or by its name).
  async _reach(link, saved) {
    const noble = this.noble;
    // a printer remembered by name only (from before this version) whose ID has been learned since
    const id = link.id.startsWith('name:') && saved.nid && saved.name === link.id.slice(5) ? saved.nid : link.id;
    return new Promise((resolve, reject) => {
      let done = false, searching = false, fallback, direct = false;
      const finish = (e, p) => {
        if (done) return; done = true; clearTimeout(fallback); clearTimeout(overall);
        this.removeListener('seen', onSeen); if (searching) this.stopScan();
        e ? reject(e) : resolve(p);
      };
      const tryConnect = (p) => p.connectAsync().then(() => finish(null, p), e => { if (!link.cancelled) this.log('bluetooth: connect attempt failed: ' + e.message); });
      const onSeen = (p, name) => {
        if (done || link.cancelled) return;
        if (p.id === id && direct && !searching) return;   // the direct connection is already under way (the Mac reports it as found)
        if (p.id === id || (saved.name && name === saved.name)) {
          if (p.id !== id) { this.log('bluetooth: printer found by name; remembering its ID'); this.remember(p.id, name || saved.name); }
          if (p.state !== 'connected' && p.state !== 'connecting') tryConnect(p);
        }
      };
      this.on('seen', onSeen);
      const search = () => { if (searching || done) return; searching = true; this.startScan().catch(e => finish(e)); };
      link.target = id;
      const overall = setTimeout(() => { if (!done) { link.cancelled = true; try { noble.cancelConnect(id); } catch (e) { /* nothing pending */ } finish(err('NetworkError', "The printer didn't answer")); } }, 15000);
      link.cancel = () => { link.cancelled = true; try { noble.cancelConnect(id); } catch (e) { /* nothing pending */ } finish(err('NetworkError', 'Cancelled')); };
      // direct connection by ID: on the Mac this waits until the printer is in reach, then connects at once
      if (/^[0-9a-f]{12}$|^[0-9a-f]{32}$/.test(id)) {
        direct = true;
        noble.connectAsync(id).then(p => finish(null, p), e => { direct = false; if (!done) { this.log('bluetooth: direct connect failed: ' + e.message); search(); } });
        fallback = setTimeout(search, this.isMac ? 1200 : 2500);
      } else search();
    });
  }
  _closed(link, why) {
    if (link.state === 'closed') return;
    const was = link.state; link.state = 'closed';
    if (this.links.get(link.id) === link) this.links.delete(link.id);
    this.log('bluetooth: ' + why);
    if (was === 'ready') this.emit('disconnected', link.id);
  }
  _drop(link) { try { if (link.peripheral) link.peripheral.disconnect(); } catch (e) { /* already gone */ } }
  disconnect(id) {
    const link = this.links.get(id); if (!link) return;
    if (link.cancel && link.state === 'connecting') link.cancel();
    this._closed(link, 'disconnected by Label Desk'); this._drop(link);
  }

  // ---------------------------------------------------------------- talking to the printer
  _char(id, svc, chr) {
    const link = this.links.get(id);
    if (!link || link.state !== 'ready') throw err('NetworkError', 'GATT Server is disconnected.');
    const c = link.chars.get(full(svc) + '/' + full(chr));
    if (!c) throw err('NotFoundError', 'No such characteristic');
    return [link, c];
  }
  // One operation at a time per printer: noble keeps only the latest callback for an operation still under way.
  _serial(link, fn) { const run = link.q.then(fn); link.q = run.catch(() => {}); return run; }
  write(id, svc, chr, data, withResponse) { const [link] = this._char(id, svc, chr); return this._serial(link, () => this._write(id, svc, chr, data, withResponse)); }
  notify(id, svc, chr, on) { const [link] = this._char(id, svc, chr); return this._serial(link, () => this._notify(id, svc, chr, on)); }
  read(id, svc, chr) { const [link] = this._char(id, svc, chr); return this._serial(link, () => this._read(id, svc, chr)); }
  async _write(id, svc, chr, data, withResponse) {
    const [link, c] = this._char(id, svc, chr);
    let quick = !withResponse;
    // Mac: quick writes don't wait for the Mac's send queue, which drops data when it overflows. Every 8th one
    // goes as a confirmed write, so the queue never holds more than a few packets.
    if (quick && this.isMac && (c.properties || []).includes('write') && ++link.writes % (BARRIER_EVERY[this.pace] || 8) === 0) quick = false;
    if (!link.serviceKept) {                       // keep the service printed through, so the next connection only looks there
      link.serviceKept = true; const r = this.store.read();
      if (r && (r.nid === link.id || r.nid === link.target) && r.service !== full(svc)) this.store.write(Object.assign(r, { service: full(svc) }));
    }
    await withTimeout(c.writeAsync(Buffer.from(data), quick), 6000, 'The printer stopped answering');
  }
  async _notify(id, svc, chr, on) {
    const [link, c] = this._char(id, svc, chr);
    if (on) {
      if (!c._ldListening) { c._ldListening = true; c.on('data', d => this.emit('changed', link.id, full(svc), full(chr), Buffer.from(d))); }
      await withTimeout(c.subscribeAsync(), 6000, "Couldn't switch on printer replies");
    } else await withTimeout(c.unsubscribeAsync(), 6000, "Couldn't switch off printer replies");
  }
  async _read(id, svc, chr) { const [, c] = this._char(id, svc, chr); return Buffer.from(await withTimeout(c.readAsync(), 6000, 'Read failed')); }
}

function load(log) {
  try {
    if (process.env.LABEL_DESK_FAKE_NOBLE) return require(process.env.LABEL_DESK_FAKE_NOBLE);   // automatic checks only
    if (process.platform !== 'darwin' && process.platform !== 'win32') return null;
    return require('@stoprocent/noble');
  } catch (e) { log('bluetooth: native Bluetooth not available here (' + e.message + '); using the browser engine'); return null; }
}

module.exports = { NativeBle, load, full, short };
