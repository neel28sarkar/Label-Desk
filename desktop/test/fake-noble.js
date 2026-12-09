// A stand-in for @stoprocent/noble (the computer's own Bluetooth) for the automatic checks: a label printer and a
// couple of other devices, with the timings of a real Mac. Settings come from LABEL_DESK_FAKE_CFG (JSON):
//   powerOnMs: when Bluetooth reports "poweredOn" (default 40)
//   devices: [{ id, name, appearAt (ms, when it starts advertising), connectMs, retrievable (direct connect by ID works),
//               lateMtu (ms after connecting before the packet size is agreed; reads as 20 bytes until then) }]
// Everything the app does is kept in global.__fakeNoble and appended to LABEL_DESK_FAKE_LOG (one JSON line each).
'use strict';
const { EventEmitter } = require('events');
const fs = require('fs');
const cfg = Object.assign({ powerOnMs: 40, devices: [] }, JSON.parse(process.env.LABEL_DESK_FAKE_CFG || '{}'));
const T0 = Date.now();
const rec = { events: [], writes: [], discovers: [] };
const note = (type, extra = {}) => {
  const e = Object.assign({ type, t: Date.now() - T0 }, extra); rec.events.push(e);
  if (process.env.LABEL_DESK_FAKE_LOG) fs.appendFileSync(process.env.LABEL_DESK_FAKE_LOG, JSON.stringify(e) + '\n');
};
const later = (f, ms) => setTimeout(f, Math.max(0, ms));
const inReachAt = d => d.appearAt || 0;

class Char extends EventEmitter {
  constructor(p, svc, uuid, properties) { super(); this.p = p; this.svc = svc; this.uuid = uuid; this.properties = properties; }
  // like noble: a write started while another is still under way on this characteristic takes over its callback,
  // so the earlier one never finishes (recorded as "lost-write")
  writeAsync(buf, withoutResponse) {
    if (this.p.state !== 'connected') return Promise.reject(new Error('not connected'));
    if (this.inflight) { note('lost-write'); this.inflight.lost = true; }
    rec.writes.push({ data: Buffer.from(buf), withoutResponse: !!withoutResponse, svc: this.svc, chr: this.uuid });
    if (buf.length === 3 && buf[0] === 0x1b && buf[1] === 0x21 && buf[2] === 0x3f) later(() => this.p._notify(Buffer.from([0])), 15);   // status query: "ready"
    const op = { lost: false }; this.inflight = op;
    return new Promise(res => later(() => { if (this.inflight === op) this.inflight = null; if (!op.lost) res(); }, withoutResponse ? 0 : 4));
  }
  async subscribeAsync() { note('subscribe', { chr: this.uuid }); this.p.subscribed = this; }
  async unsubscribeAsync() { note('unsubscribe', { chr: this.uuid }); }
  async readAsync() { return Buffer.from('ok'); }
}

class Peripheral extends EventEmitter {
  constructor(d) {
    super(); this.d = d; this.id = d.id; this.address = d.id; this.state = 'disconnected'; this.mtu = null;
    this.advertisement = { localName: d.name || undefined };
  }
  _connect(cb) {
    const wait = Math.max(0, inReachAt(this.d) - (Date.now() - T0)) + (this.d.connectMs || 80);
    this.state = 'connecting'; note('connecting', { id: this.id });
    this._timer = later(() => { if (this.state !== 'connecting') return; this.state = 'connected'; this.connectedAt = Date.now(); this.mtu = this.d.lateMtu ? 20 : 185; note('connected', { id: this.id }); cb(null); this.emit('connect'); }, wait);
  }
  async connectAsync() { if (this.state === 'connected') return; if (noble.state !== 'poweredOn') throw new Error('Bluetooth is off'); return new Promise((res, rej) => this._connect(e => e ? rej(e) : res())); }
  disconnect() { const was = this.state; clearTimeout(this._timer); this.state = 'disconnected'; note('disconnect', { id: this.id, was }); if (was === 'connected') later(() => this.emit('disconnect', 'local'), 5); }
  _drop() { if (this.state !== 'connected') return; this.state = 'disconnected'; note('dropped', { id: this.id }); this.emit('disconnect', 'remote'); }
  _notify(buf) { if (this.subscribed) this.subscribed.emit('data', buf, true); }
  async discoverServicesAsync(svcs) {
    if (this.state !== 'connected') throw new Error('not connected');
    rec.discovers.push(svcs.slice()); note('discover-services', { asked: svcs.length });
    // like the Mac: the agreed packet size is only reported when asked (on a look at the services), and only once agreed
    if (this.d.lateMtu && Date.now() - this.connectedAt >= this.d.lateMtu) this.mtu = 185;
    await new Promise(r => setTimeout(r, 40));
    const has = '18f0';
    if (svcs.length && !svcs.includes(has)) return [];
    const p = this;
    return [{ uuid: has, async discoverCharacteristicsAsync() { await new Promise(r => setTimeout(r, 20)); return [new Char(p, has, '2af1', ['write', 'writeWithoutResponse']), new Char(p, has, '2af0', ['notify'])]; } }];
  }
  // like noble: fails unless the device has every service asked for
  async discoverSomeServicesAndCharacteristicsAsync(svcs) {
    const list = await this.discoverServicesAsync(svcs);
    if (list.length < svcs.length) throw new Error('Could not find all requested services');
    const chars = (await Promise.all(list.map(s => s.discoverCharacteristicsAsync([])))).flat();
    return { services: list.map(s => Object.assign(s, { characteristics: chars })), characteristics: chars };
  }
}

class FakeNoble extends EventEmitter {
  constructor() {
    super(); this.state = 'unknown'; this.peripherals = new Map(); this.scanning = false;
    later(() => { this.state = 'poweredOn'; note('poweredOn'); this.emit('stateChange', 'poweredOn'); }, cfg.powerOnMs);
    for (const d of cfg.devices) later(() => { if (this.scanning) this._advertise(d); }, inReachAt(d));
  }
  _p(d) { let p = this.peripherals.get(d.id); if (!p) { p = new Peripheral(d); this.peripherals.set(d.id, p); } return p; }
  _advertise(d) { if (Date.now() - T0 >= inReachAt(d)) this.emit('discover', this._p(d)); }
  async waitForPoweredOnAsync(ms = 10000) {
    if (this.state === 'poweredOn') return;
    return new Promise((res, rej) => { const t = setTimeout(() => rej(new Error('Timeout waiting for Noble to be powered on')), ms); this.once('stateChange', () => { clearTimeout(t); res(); }); });
  }
  // the computer's Bluetooth switched off (it went to sleep) and back on (it woke): connections drop when it goes off
  power(on) {
    if (on) { this.state = 'poweredOn'; note('poweredOn'); this.emit('stateChange', 'poweredOn'); return; }
    for (const p of this.peripherals.values()) p._drop();
    this.state = 'poweredOff'; this.scanning = false; note('poweredOff'); this.emit('stateChange', 'poweredOff');
  }
  async startScanningAsync() {
    if (this.state !== 'poweredOn') throw new Error('not powered on');
    this.scanning = true; note('scan-start');
    for (const d of cfg.devices) later(() => { if (this.scanning) this._advertise(d); }, 30 + Math.floor(Math.random() * 60));
  }
  async stopScanningAsync() { if (this.scanning) note('scan-stop'); this.scanning = false; }
  // like the Mac: straight to a device by its ID; nothing ever comes back when the Mac doesn't know that ID
  connectAsync(id) {
    note('direct-connect', { id });
    if (this.state !== 'poweredOn') return Promise.reject(new Error('Bluetooth is off'));
    const d = cfg.devices.find(x => x.id === id);
    return new Promise((res, rej) => {
      this._pending = { id, rej };
      if (!d || d.retrievable === false) return;
      const p = this._p(d);
      p._connect(e => { this._pending = null; e ? rej(e) : res(p); });
    });
  }
  cancelConnect(id) { note('cancel-connect', { id }); const p = this.peripherals.get(id); if (p && p.state === 'connecting') p.disconnect(); if (this._pending && this._pending.id === id) { this._pending.rej(new Error('connection canceled!')); this._pending = null; } }
}

const noble = new FakeNoble();
global.__fakeNoble = { rec, noble, drop: id => { const p = noble.peripherals.get(id); if (p) p._drop(); }, cfg };
note('loaded');
module.exports = noble;
