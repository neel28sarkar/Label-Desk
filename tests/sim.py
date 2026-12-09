"""The simulated Bluetooth printer and the label decoder shared by the browser tests."""
import re
from PIL import Image

W, H, M = 813, 1219, 40          # 4 x 6 in at 203 dpi, 5 mm margin

MOCK = r"""
(() => {
  window.__chunks = [];
  const svc = { uuid: '000018f0-0000-1000-8000-00805f9b34fb', getCharacteristics: async () => [
    { uuid: '00002af1-0000-1000-8000-00805f9b34fb', properties: { write: true, writeWithoutResponse: true },
      writeValueWithoutResponse: async v => { window.__chunks.push(new Uint8Array(v.buffer ? v.buffer.slice(v.byteOffset, v.byteOffset + v.byteLength) : v)); },
      writeValue: async v => { window.__chunks.push(new Uint8Array(v.buffer ? v.buffer.slice(v.byteOffset, v.byteOffset + v.byteLength) : v)); } }] };
  const device = { id: 'sim-1', name: 'Simulated printer', gatt: { connected: false, async connect() { this.connected = true; return { getPrimaryServices: async () => [svc], getPrimaryService: async () => svc }; }, disconnect() { this.connected = false; } }, addEventListener() {}, removeEventListener() {} };
  Object.defineProperty(navigator, 'bluetooth', { configurable: true, value: { getAvailability: async () => true, requestDevice: async () => device, getDevices: async () => [device] } });
  window.__dump = () => { const n = window.__chunks.reduce((s, c) => s + c.length, 0), all = new Uint8Array(n); let o = 0; for (const c of window.__chunks) { all.set(c, o); o += c.length; } window.__chunks = []; let s = ''; for (let i = 0; i < all.length; i += 0x8000) s += String.fromCharCode.apply(null, all.subarray(i, i + 0x8000)); return btoa(s); };
})();
"""

def decode(raw):
    imgs, i, img = [], 0, None
    while i < len(raw):
        if raw.startswith(b"BITMAP ", i):
            m = re.match(rb"BITMAP (\d+),(\d+),(\d+),(\d+),(\d+),", raw[i:i + 60]); x, y, wb, h, _ = map(int, m.groups()); st = i + m.end(); d = raw[st:st + wb * h]
            img = img or Image.new("L", (W, H), 255); px = img.load()
            for r in range(h):
                for b in range(wb):
                    v = d[r * wb + b]
                    if v == 0xff: continue
                    for k in range(8):
                        xx, yy = x + b * 8 + k, y + r
                        if xx < W and yy < H and not v & (0x80 >> k): px[xx, yy] = 0
            i = st + wb * h
        else:
            j = raw.find(b"\r\n", i)
            if j < 0: break
            c = raw[i:j].decode("latin1"); i = j + 2
            if c == "CLS": img = Image.new("L", (W, H), 255)
            elif c.startswith("BAR "):
                x, y, w, h = map(int, c[4:].split(",")); img = img or Image.new("L", (W, H), 255); img.paste(0, (x, y, x + w, y + h))
            elif c.startswith("PRINT"): imgs.append(img); img = None
    return imgs

def ink_rows(img):
    """y ranges of inked rows (to find the blocks and the dividing line)"""
    px = img.load(); rows = [any(px[x, y] < 128 for x in range(0, W, 2)) for y in range(H)]
    return rows

def divider_y(img):
    """A row inked across (almost) the whole inner width = the line between receiver and sender"""
    px = img.load()
    for y in range(M, H - M):
        if sum(1 for x in range(M, W - M) if px[x, y] < 128) > (W - 2 * M) * 0.97: return y
    return None

def bbox(img, y0, y1):
    return Image.eval(img.crop((0, y0, W, y1)), lambda v: 255 - v).getbbox()

