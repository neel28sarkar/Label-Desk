# Decodes two TSPL byte streams into label images and says whether they print the same dots.
# python3 compare.py sent.bin reference.bin  -> prints JSON {labels_sent, labels_ref, same}
import json, re, sys
from PIL import Image
W, H = 813, 1219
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
a, b = decode(open(sys.argv[1], "rb").read()), decode(open(sys.argv[2], "rb").read())
print(json.dumps({"labels_sent": len(a), "labels_ref": len(b), "same": len(a) == len(b) and all(x.tobytes() == y.tobytes() for x, y in zip(a, b))}))
