// Label Desk on your own network: the desktop apps find each other on the same Wi-Fi / network and pass address
// book changes straight across, so they show up on the other computer in about a second instead of waiting for the
// sync service. Everything sent is encrypted and authenticated (AES-256-GCM) with a key kept in the shared folder,
// so only computers that can open that folder (yours) can take part; anything else is ignored. The shared folder
// still carries everything as well. main.js runs this only when switched on, and only on networks approved there.
'use strict';
const dgram = require('dgram'), http = require('http'), crypto = require('crypto'), fs = require('fs'), path = require('path');

const DISCOVERY_PORT = 47820;                         // "Label Desk is here" messages (UDP broadcast)
const KEY_RE = /^Label Desk Wi-Fi key.*\.txt$/i;      // kept beside the address book files in the shared folder
const MAX_BODY = 8 * 1024 * 1024;

class Lan {
  constructor({ log, onBook, onPeers, id, name, targets }) {
    this.log = log; this.onBook = onBook; this.onPeers = onPeers || (() => {});
    this.id = id; this.name = name; this.key = null; this.keyFile = '';
    this.peers = new Map();                           // id -> { name, address, port, seen }
    this.targets = targets || ['255.255.255.255'];    // where "here I am" goes (tests use 127.0.0.1)
    this.server = null; this.udp = null; this.port = 0; this.timer = null; this.lastBook = null;
  }
  // One key for all: the first (by name) of the key files in the folder; made here if there is none yet.
  // If two computers make one at the same time, both end up using the same (first) one once the folder has synced.
  loadKey(folder) {
    let files = [];
    try { files = fs.readdirSync(folder).filter(n => KEY_RE.test(n)).sort(); } catch (e) { return false; }
    if (!files.length) {
      const name = 'Label Desk Wi-Fi key - ' + this.name + '.txt';
      const text = 'Label Desk uses this key to encrypt address book changes sent between your computers on the same network.\n' +
        'Keep it in this shared folder and don\'t share it elsewhere; anyone with it could read those changes on your network.\n' + crypto.randomBytes(32).toString('hex') + '\n';
      try { fs.writeFileSync(path.join(folder, name), text, 'utf8'); files = [name]; } catch (e) { this.log('wi-fi: couldn\'t make the key: ' + e.message); return false; }
    }
    for (const f of files) {
      try {
        const m = fs.readFileSync(path.join(folder, f), 'utf8').match(/\b[0-9a-f]{64}\b/);
        if (m) { if (this.keyFile !== f) this.log('wi-fi: using key ' + f); this.keyFile = f; this.key = Buffer.from(m[0], 'hex'); return true; }
      } catch (e) { /* the sync service is busy with it: try the next */ }
    }
    return false;
  }
  seal(obj) {
    const iv = crypto.randomBytes(12), c = crypto.createCipheriv('aes-256-gcm', this.key, iv);
    const body = Buffer.concat([c.update(Buffer.from(JSON.stringify(obj), 'utf8')), c.final()]);
    return Buffer.concat([iv, c.getAuthTag(), body]);
  }
  open(buf) {
    if (!this.key || buf.length < 29) return null;
    try {
      const d = crypto.createDecipheriv('aes-256-gcm', this.key, buf.subarray(0, 12)); d.setAuthTag(buf.subarray(12, 28));
      return JSON.parse(Buffer.concat([d.update(buf.subarray(28)), d.final()]).toString('utf8'));
    } catch (e) { return null; }                      // not ours, or a different key
  }
  async start(folder) {
    if (!this.loadKey(folder)) throw new Error('no key in the shared folder yet');
    this.folder = folder;
    if (this.server) return this.info();
    this.server = http.createServer((req, res) => {
      if (req.method !== 'POST' || req.url !== '/book') { res.writeHead(404); res.end(); return; }
      const chunks = []; let size = 0;
      req.on('data', c => { size += c.length; if (size > MAX_BODY) req.destroy(); else chunks.push(c); });
      req.on('end', () => {
        const msg = this.open(Buffer.concat(chunks));
        if (!msg || msg.t !== 'book' || msg.from === this.id || typeof msg.book !== 'string' || Math.abs(Date.now() - msg.ts) > 10 * 60e3) { res.writeHead(403); res.end(); return; }
        this.note(msg.from, msg.name, req.socket.remoteAddress, msg.port);
        res.writeHead(204); res.end();
        this.log('wi-fi: address book from ' + msg.name);
        this.onBook(msg.book, msg.name);
      });
    });
    await new Promise((ok, bad) => { this.server.once('error', bad); this.server.listen(0, () => { this.server.off('error', bad); ok(); }); });
    this.port = this.server.address().port;
    this.udp = dgram.createSocket({ type: 'udp4', reuseAddr: true });
    this.udp.on('error', e => this.log('wi-fi: ' + e.message));
    this.udp.on('message', (buf, rinfo) => {
      const m = this.open(buf);
      if (!m || m.t !== 'here' || m.from === this.id || Math.abs(Date.now() - m.ts) > 10 * 60e3) return;
      const isNew = this.note(m.from, m.name, rinfo.address, m.port);
      if (isNew || m.hello) { this.announce(false); if (this.lastBook) this.sendTo(m.from, this.lastBook); }   // a computer just appeared: bring it up to date
    });
    await new Promise(ok => this.udp.bind(DISCOVERY_PORT, () => { try { this.udp.setBroadcast(true); } catch (e) { /* no broadcast here */ } ok(); }));
    this.announce(true);
    this.timer = setInterval(() => { this.loadKey(this.folder); this.announce(false); this.prune(); }, 5000);
    this.log('wi-fi: listening on port ' + this.port);
    return this.info();
  }
  note(id, name, address, port) {
    const a = String(address || '').replace(/^::ffff:/, ''), had = this.peers.get(id);
    this.peers.set(id, { name: String(name || 'computer').slice(0, 60), address: a, port: Number(port), seen: Date.now() });
    if (!had) { this.log('wi-fi: found ' + name + ' at ' + a); this.onPeers(this.info()); }
    return !had;
  }
  prune() {
    let gone = false;
    for (const [id, p] of this.peers) if (Date.now() - p.seen > 20000) { this.peers.delete(id); gone = true; this.log('wi-fi: lost ' + p.name); }
    if (gone) this.onPeers(this.info());
  }
  announce(hello) {
    if (!this.udp || !this.key) return;
    const buf = this.seal({ t: 'here', from: this.id, name: this.name, port: this.port, ts: Date.now(), hello: !!hello });
    for (const t of this.targets) this.udp.send(buf, DISCOVERY_PORT, t, () => {});
  }
  sendTo(id, book) {
    const p = this.peers.get(id); if (!p || !this.key) return Promise.resolve(false);
    const body = this.seal({ t: 'book', from: this.id, name: this.name, port: this.port, ts: Date.now(), book });
    return new Promise(ok => {
      const req = http.request({ host: p.address, port: p.port, path: '/book', method: 'POST', timeout: 4000, headers: { 'content-type': 'application/octet-stream', 'content-length': body.length } },
        res => { res.resume(); ok(res.statusCode === 204); });
      req.on('error', () => ok(false)); req.on('timeout', () => { req.destroy(); ok(false); });
      req.end(body);
    });
  }
  // A change here: straight to every computer on the network
  async send(book) {
    this.lastBook = book;
    const r = await Promise.all([...this.peers.keys()].map(id => this.sendTo(id, book)));
    return r.filter(Boolean).length;
  }
  info() { return { on: !!this.server, peers: [...this.peers.values()].map(p => p.name) }; }
  stop() {
    clearInterval(this.timer); this.timer = null;
    try { if (this.udp) this.udp.close(); } catch (e) { /* closed */ }
    try { if (this.server) this.server.close(); } catch (e) { /* closed */ }
    this.udp = null; this.server = null; this.peers.clear();
  }
}
module.exports = { Lan, KEY_RE };
