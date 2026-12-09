#!/usr/bin/env python3
"""Make a compressed macOS disk image (.dmg, UDZO) from a folder, on any OS.

    make_dmg.py <folder> <out.dmg> [--name "Volume Name"] [--icon volume.icns]

The folder's contents become the root of an HFS+ volume (case-insensitive, non-journaled, the same layout
Apple's newfs_hfs writes), with files, folders, symbolic links and permissions kept. The volume is then wrapped
in a zlib-compressed UDIF image, which macOS opens with a double-click like any other .dmg.
Pass --raw <out.hfs> to also keep the uncompressed volume (for checking with fsck.hfsplus)."""
import argparse, os, plistlib, stat, struct, sys, time, uuid, zlib

BLOCK = 4096
CAT_NODE = 4096
EXT_NODE = 4096
ATTR_NODE = 8192
HFS_EPOCH = 2082844800                     # seconds from 1904-01-01 to 1970-01-01
ROOT_PARENT, ROOT_ID, FIRST_USER_ID = 1, 2, 16
FOLDER, FILE, FOLDER_THREAD, FILE_THREAD = 1, 2, 3, 4
UNKNOWN_UID = 99                           # macOS shows these as owned by whoever is looking

# ------------------------------------------------------------------ the tree to store
class Item:
    __slots__ = ("path", "name", "parent", "cnid", "kind", "mode", "data", "children", "start", "blocks", "finder_flags", "ftype", "creator")

def scan(root, volume_icon):
    items = []
    def add(path, name, parent):
        it = Item(); it.path, it.name, it.parent = path, name, parent
        it.children, it.start, it.blocks, it.finder_flags, it.ftype, it.creator, it.data = [], 0, 0, 0, b"\0\0\0\0", b"\0\0\0\0", b""
        st = os.lstat(path) if path else None
        if path is None or stat.S_ISDIR(st.st_mode):
            it.kind, it.mode = "dir", stat.S_IFDIR | 0o755
        elif stat.S_ISLNK(st.st_mode):
            it.kind, it.mode, it.data = "link", stat.S_IFLNK | 0o755, os.readlink(path).encode("utf-8")
            it.ftype, it.creator = b"slnk", b"rhap"
        elif stat.S_ISREG(st.st_mode):
            it.kind, it.mode = "file", stat.S_IFREG | (0o755 if st.st_mode & 0o111 else 0o644)
        else:
            sys.exit(f"make_dmg: unsupported file type: {path}")
        if name and name.startswith("."):
            it.finder_flags |= 0x4000      # kIsInvisible
        items.append(it)
        if parent: parent.children.append(it)
        if it.kind == "dir" and path:
            for n in sorted(os.listdir(path)):
                if n == ".DS_Store": continue
                add(os.path.join(path, n), n, it)
        return it
    root_item = add(root, None, None)
    if volume_icon:
        icon = Item(); icon.path, icon.name, icon.parent, icon.children = volume_icon, ".VolumeIcon.icns", root_item, []
        icon.kind, icon.mode, icon.data, icon.start, icon.blocks = "file", stat.S_IFREG | 0o644, b"", 0, 0
        icon.finder_flags, icon.ftype, icon.creator = 0x4000, b"\0\0\0\0", b"\0\0\0\0"
        root_item.children.append(icon); items.append(icon)
        root_item.finder_flags |= 0x0400   # kHasCustomIcon
    for it in items:
        if it.name is not None:
            u = it.name.encode("utf-16-be")
            if len(u) > 510 or any(ord(c) > 0x7e or ord(c) < 0x20 or c == ":" for c in it.name):
                sys.exit(f"make_dmg: unsupported file name (keep names plain ASCII): {it.name!r}")
    return root_item, items

def size_of(it):
    if it.kind == "file": return os.path.getsize(it.path)
    if it.kind == "link": return len(it.data)
    return 0

# ------------------------------------------------------------------ catalog records
def uni(s): b = s.encode("utf-16-be"); return struct.pack(">H", len(b) // 2) + b
def cat_key(parent, name): body = struct.pack(">I", parent) + uni(name); return struct.pack(">H", len(body)) + body
def sort_key(parent, name): return (parent, name.lower())   # HFS+ case-insensitive order (plain ASCII names)

def bsd(it): return struct.pack(">IIBBHI", UNKNOWN_UID, UNKNOWN_UID, 0, 0, it.mode, 0)

def fork(logical, start, blocks, clump=0):
    ext = struct.pack(">II", start, blocks) if blocks else b""
    return struct.pack(">QII", logical, clump, blocks) + ext.ljust(64, b"\0")

def folder_rec(it, t):
    user = struct.pack(">8sHIH", b"\0" * 8, it.finder_flags, 0, 0)       # FolderInfo: windowBounds, finderFlags, location, reserved
    return struct.pack(">hHII5I", FOLDER, 0, len(it.children), it.cnid, t, t, t, t, 0) + bsd(it) + user + b"\0" * 16 + struct.pack(">II", 0, 0)

def file_rec(it, t):
    user = struct.pack(">4s4sHIH", it.ftype, it.creator, it.finder_flags, 0, 0)  # FileInfo: type, creator, finderFlags, location, reserved
    rec = struct.pack(">hHII5I", FILE, 0x0002, 0, it.cnid, t, t, t, t, 0) + bsd(it) + user + b"\0" * 16 + struct.pack(">II", 0, 0)
    return rec + fork(size_of(it), it.start, it.blocks) + fork(0, 0, 0)

def thread_rec(it, volname):
    kind = FOLDER_THREAD if it.kind == "dir" else FILE_THREAD
    parent = it.parent.cnid if it.parent else ROOT_PARENT
    return struct.pack(">hHI", kind, 0, parent) + uni(it.name if it.parent else volname)

# ------------------------------------------------------------------ B-trees
def node(kind, height, records, size, flink=0, blink=0):
    body = b"".join(records)
    offs, o = [], 14
    for r in records: offs.append(o); o += len(r)
    offs.append(o)
    room = size - 14 - len(body) - 2 * len(offs)
    if room < 0: raise ValueError("node overflow")
    n = struct.pack(">IIbBHH", flink, blink, kind, height, len(records), 0) + body + b"\0" * room
    return n + b"".join(struct.pack(">H", x) for x in reversed(offs))

def header_node(size, depth, root, leaf_recs, first, last, max_key, total, free, clump, cmp_type, attrs):
    hdr = struct.pack(">HIIIIHHIIHIBBI", depth, root, leaf_recs, first, last, size, max_key, total, free, 0, clump, 0, cmp_type, attrs) + b"\0" * 64
    used = total - free
    bitmap = bytearray(size - 14 - 106 - 128 - 8)
    if used > len(bitmap) * 8: raise ValueError("B-tree needs map nodes; make it smaller")
    for i in range(used): bitmap[i // 8] |= 0x80 >> (i % 8)
    return node(1, 0, [hdr, b"\0" * 128, bytes(bitmap)], size)

def empty_tree(size, total, max_key, attrs, cmp_type=0):
    return header_node(size, 0, 0, 0, 0, 0, max_key, total, total - 1, size * total, cmp_type, attrs) + b"\0" * (size * (total - 1))

def build_catalog(records):
    """records: list of (sort key, key bytes, record bytes), already sorted. Returns the catalog file bytes."""
    leaves, cur, cur_len = [], [], 0
    for _, k, r in records:
        rec = k + r
        if cur and 14 + cur_len + len(rec) + 2 * (len(cur) + 2) > CAT_NODE:
            leaves.append(cur); cur, cur_len = [], 0
        cur.append((k, rec)); cur_len += len(rec)
    if cur: leaves.append(cur)
    levels = [leaves]
    while len(levels[-1]) > 1:                     # index levels: first key of each child + child node number
        ups, cur, cur_len = [], [], 0
        for child in levels[-1]:
            rec = child[0][0]                          # placeholder; child numbers filled in below
            if cur and 14 + cur_len + len(rec) + 4 + 2 * (len(cur) + 2) > CAT_NODE:
                ups.append(cur); cur, cur_len = [], 0
            cur.append((child[0][0], None)); cur_len += len(rec) + 4
        if cur: ups.append(cur)
        levels.append(ups)
    # number the nodes: 0 = header, then leaves, then each index level upwards
    numbers, n = [], 1
    for lvl in levels: numbers.append(list(range(n, n + len(lvl)))); n += len(lvl)
    used = n
    total = max(used + 64, int(used * 1.5))
    out = [None] * used
    for li, lvl in enumerate(levels):
        nums = numbers[li]
        for i, recs in enumerate(lvl):
            flink = nums[i + 1] if i + 1 < len(lvl) else 0
            blink = nums[i - 1] if i > 0 else 0
            if li == 0:
                out[nums[i]] = node(-1, 1, [r for _, r in recs], CAT_NODE, flink, blink)
            else:
                child_nums = numbers[li - 1]
                start = sum(len(x) for x in lvl[:i])
                rs = [k + struct.pack(">I", child_nums[start + j]) for j, (k, _) in enumerate(recs)]
                out[nums[i]] = node(0, li + 1, rs, CAT_NODE, flink, blink)
    root = numbers[-1][0]
    out[0] = header_node(CAT_NODE, len(levels), root, len(records), numbers[0][0], numbers[0][-1], 516, total, total - used, CAT_NODE * total, 0xCF, 6)
    return b"".join(out) + b"\0" * (CAT_NODE * (total - used))

# ------------------------------------------------------------------ volume
def build_volume(src, volname, icon):
    root, items = scan(src, icon)
    cnid = FIRST_USER_ID
    for it in items:
        if it is root: it.cnid = ROOT_ID
        else: it.cnid = cnid; cnid += 1
    t = int(time.time()) + HFS_EPOCH

    ext_tree = empty_tree(EXT_NODE, 32, 10, 2)
    attr_tree = empty_tree(ATTR_NODE, 16, 266, 6)
    # first pass: lay out the catalog size with placeholder file positions (record sizes don't depend on them)
    def records():
        recs = []
        for it in items:
            parent = it.parent.cnid if it.parent else ROOT_PARENT
            name = it.name if it.parent else volname
            recs.append((sort_key(parent, name), cat_key(parent, name), folder_rec(it, t) if it.kind == "dir" else file_rec(it, t)))
            recs.append((sort_key(it.cnid, ""), cat_key(it.cnid, ""), thread_rec(it, volname)))
        recs.sort(key=lambda r: r[0])
        return recs
    cat_len = len(build_catalog(records()))
    data_bytes = sum((size_of(it) + BLOCK - 1) // BLOCK * BLOCK for it in items if it.kind != "dir")
    meta = len(ext_tree) + len(attr_tree) + cat_len
    total_blocks = (BLOCK + meta + data_bytes) // BLOCK + 16
    total_blocks += total_blocks // 50 + 256                       # a little free space, as Finder expects
    bitmap_len = ((total_blocks + 7) // 8 + BLOCK - 1) // BLOCK * BLOCK
    total_blocks += bitmap_len // BLOCK
    bitmap_len = ((total_blocks + 7) // 8 + BLOCK - 1) // BLOCK * BLOCK

    nxt = 1
    def alloc(nbytes):
        nonlocal nxt
        b = (nbytes + BLOCK - 1) // BLOCK; s = nxt; nxt += b; return s, b
    a_start, a_blocks = alloc(bitmap_len)
    e_start, e_blocks = alloc(len(ext_tree))
    t_start, t_blocks = alloc(len(attr_tree))
    c_start, c_blocks = alloc(cat_len)
    for it in items:
        if it.kind != "dir" and size_of(it):
            it.start, it.blocks = alloc(size_of(it))
    if nxt >= total_blocks - 1: sys.exit("make_dmg: internal size error")
    catalog = build_catalog(records())
    assert len(catalog) == cat_len

    used = set(range(0, nxt)) | {total_blocks - 1}               # block 0 (boot + header), files, last block (alternate header)
    bitmap = bytearray(bitmap_len)
    for b in used: bitmap[b // 8] |= 0x80 >> (b % 8)
    free_blocks = total_blocks - len(used)

    files = sum(1 for it in items if it.kind != "dir")
    folders = sum(1 for it in items if it.kind == "dir") - 1
    vol_uuid = uuid.uuid4().bytes[:8]
    vh = struct.pack(">2sHI4s15IQ", b"H+", 4, 0x80000100, b"10.0", 0, t, t, 0, t, files, folders, BLOCK, total_blocks, free_blocks,
                     nxt, 65536, 65536, cnid, 0, 1)
    vh += struct.pack(">6I", 0, 0, 0, 0, 0, 0) + vol_uuid
    vh += fork(bitmap_len, a_start, a_blocks, BLOCK) + fork(len(ext_tree), e_start, e_blocks, len(ext_tree))
    vh += fork(cat_len, c_start, c_blocks, cat_len) + fork(len(attr_tree), t_start, t_blocks, len(attr_tree)) + fork(0, 0, 0)
    assert len(vh) == 512

    def chunks():                                                 # the volume, in order, without holding it all in memory
        yield b"\0" * 1024 + vh + b"\0" * (BLOCK - 1536)
        for s, data in ((a_start, bitmap), (e_start, ext_tree), (t_start, attr_tree), (c_start, catalog)):
            yield data
        for it in items:
            if it.kind == "dir" or not size_of(it): continue
            if it.kind == "link": data = it.data
            else:
                with open(it.path, "rb") as f: data = f.read()
            yield data + b"\0" * (it.blocks * BLOCK - len(data))
        tail = (total_blocks - nxt) * BLOCK
        while tail > BLOCK:
            n = min(tail - BLOCK, 64 * BLOCK); yield b"\0" * n; tail -= n
        yield b"\0" * (BLOCK - 1024) + vh + b"\0" * 512
    return chunks, total_blocks * BLOCK, files, folders

# ------------------------------------------------------------------ UDIF (.dmg) wrapper
SECTOR, CHUNK_SECTORS = 512, 0x200

def write_udif(chunks, size, out_path, raw_path=None):
    sectors = size // SECTOR
    runs, data_crc, plain_crc, off = [], 0, 0, 0
    raw = open(raw_path, "wb") if raw_path else None
    buf, sector = bytearray(), 0
    with open(out_path, "wb") as out:
        def flush(piece):
            nonlocal data_crc, plain_crc, off, sector
            plain_crc = zlib.crc32(piece, plain_crc)
            z = zlib.compress(piece, 9)
            out.write(z); data_crc = zlib.crc32(z, data_crc)
            n = len(piece) // SECTOR
            runs.append(struct.pack(">IIQQQQ", 0x80000005, 0, sector, n, off, len(z)))
            off += len(z); sector += n
        step = CHUNK_SECTORS * SECTOR
        for c in chunks():
            if raw: raw.write(c)
            mv, i = memoryview(c), 0
            if buf:                                   # top up the partial chunk left from before
                need = step - len(buf); buf += mv[:need]; i = need
                if len(buf) < step: continue
                flush(bytes(buf)); buf = bytearray()
            while len(c) - i >= step:
                flush(mv[i:i + step]); i += step
            buf += mv[i:]
        if buf: flush(bytes(buf))
        assert sector == sectors, (sector, sectors)
        runs.append(struct.pack(">IIQQQQ", 0xFFFFFFFF, 0, sectors, 0, off, 0))
        csum = struct.pack(">II", 2, 32) + struct.pack(">I", plain_crc) + b"\0" * 124
        mish = struct.pack(">4sIQQQII", b"mish", 1, 0, sectors, 0, 0x208, 0xFFFFFFFE) + b"\0" * 24 + csum + struct.pack(">I", len(runs)) + b"".join(runs)
        xml = plistlib.dumps({"resource-fork": {"blkx": [{
            "Attributes": "0x0050", "CFName": "whole disk (Apple_HFS : 0)", "Data": mish, "ID": "0", "Name": "whole disk (Apple_HFS : 0)"}]}})
        out.write(xml)
        master = zlib.crc32(struct.pack(">I", plain_crc))
        koly = struct.pack(">4sIII", b"koly", 4, 512, 1)
        koly += struct.pack(">QQQQQ", 0, 0, off, 0, 0)                    # running offset, data fork offset/length, rsrc fork offset/length
        koly += struct.pack(">II", 1, 1) + uuid.uuid4().bytes              # segment number/count, segment id
        koly += struct.pack(">II", 2, 32) + struct.pack(">I", data_crc) + b"\0" * 124
        koly += struct.pack(">QQ", off, len(xml)) + b"\0" * 120
        koly += struct.pack(">II", 2, 32) + struct.pack(">I", master) + b"\0" * 124
        koly += struct.pack(">IQ", 1, sectors) + b"\0" * 12
        assert len(koly) == 512
        out.write(koly)
    if raw: raw.close()

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("folder"); ap.add_argument("out")
    ap.add_argument("--name", default=None); ap.add_argument("--icon", default=None); ap.add_argument("--raw", default=None)
    a = ap.parse_args()
    name = a.name or os.path.splitext(os.path.basename(a.out))[0]
    chunks, size, files, folders = build_volume(a.folder, name, a.icon)
    write_udif(chunks, size, a.out, a.raw)
    print(f"{a.out}: volume \"{name}\", {files} files, {folders} folders, {size / 1048576:.0f} MB volume, {os.path.getsize(a.out) / 1048576:.0f} MB image")
