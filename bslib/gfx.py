"""Graphics formats of Backstage (1993, DOS, VGA mode 13h).

PALETTE  : u8 first_index, u8 count, count*3 bytes RGB (6-bit VGA values 0..63)
RAW4     : u16 width, u16 height, width*height pixels (full screens, buttons)
RAW8     : u16 width, u16 height, u16 0, u16 0, width*height pixels (panels)
RLE      : u16 width, u16 height, u16 1, u16 0, rows..., terminator(2 bytes, code 0)
           Every row starts with: u8 length (bytes following the code byte), u8 code
             code 2 : empty row
             code 4 : opaque row, width pixels follow
             code 6 : u8 rskip, u8 n, n pixels            (pixels at x=0)
             code 8 : u8 lskip, u8 n, n pixels            (pixels reach right edge)
             code 10: u8 gap, u8 n1, n1 px, u8 n2, n2 px  (touches both edges)
             code 12: u8 lskip, u8 rskip, u8 n, n px
             code 14: u8 lskip, u8 nseg, nseg * (u8 skip_after, u8 n, n px)
FONT     : u16 size, u16 first_char, u16 count, u16 a, u16 height,
           count * (u16 flag, u16 w, u16 h, u16 offset), glyph sprites (RLE) at 10+offset.
           Characters first..first+count-1 (0x20..0xE1, so 0xE1 = German sharp s).
TILESET  : u16 ncolors(32), u16 ntiles, u16 pal_off(12), u16 0, u16 data_off(0x70),
           u16 0, palette ncolors*3 @pal_off, ntiles * 16x16 raw pixels @data_off
"""
import struct

TRANSPARENT = -1


# ---------------------------------------------------------------- palettes
def parse_palette(data):
    first, count = data[0], data[1]
    if count == 0:
        count = 256
    cols = [tuple(c * 255 // 63 for c in data[2 + 3 * i:5 + 3 * i]) for i in range(count)]
    return first, cols


def is_palette(data):
    if len(data) < 5:
        return False
    first, count = data[0], data[1] or 256
    return len(data) == 2 + 3 * count and first + count <= 256 and max(data[2:]) < 64


def build_palette(first, cols):
    out = bytearray([first, len(cols) & 0xff])
    for c in cols:
        out += bytes(min(63, (v * 63 + 127) // 255) for v in c)
    return bytes(out)


class Palette:
    """256-entry RGB palette assembled from partial chunks."""
    def __init__(self):
        self.cols = [(0, 0, 0)] * 256

    def apply(self, data_or_first, cols=None):
        if cols is None:
            first, cols = parse_palette(data_or_first)
        else:
            first = data_or_first
        for i, c in enumerate(cols):
            if first + i < 256:
                self.cols[first + i] = c
        return self

    def copy(self):
        p = Palette(); p.cols = list(self.cols); return p

    def flat(self):
        return [v for c in self.cols for v in c]


# ---------------------------------------------------------------- bitmaps
class Bitmap:
    """Indexed image; pixels are ints 0..255, or -1 for transparent."""
    def __init__(self, w, h, pixels, kind):
        self.w, self.h, self.pixels, self.kind = w, h, pixels, kind

    def row(self, y):
        return self.pixels[y * self.w:(y + 1) * self.w]


def sprite_kind(data):
    """Return 'raw4', 'raw8', 'rle' or None."""
    if len(data) < 4:
        return None
    w, h = struct.unpack_from('<HH', data)
    if w == 0 or h == 0 or w > 320 or h > 200:
        return None
    if len(data) == w * h + 4:
        return 'raw4'
    if len(data) >= 8:
        f, z = struct.unpack_from('<HH', data, 4)
        if f == 0 and z == 0 and len(data) == w * h + 8:
            return 'raw8'
        if f == 1 and z == 0:
            try:
                decode_rle(data)
                return 'rle'
            except Exception:
                return None
    return None


def decode(data):
    k = sprite_kind(data)
    if k == 'raw4':
        w, h = struct.unpack_from('<HH', data)
        return Bitmap(w, h, list(data[4:4 + w * h]), k)
    if k == 'raw8':
        w, h = struct.unpack_from('<HH', data)
        return Bitmap(w, h, list(data[8:8 + w * h]), k)
    if k == 'rle':
        return decode_rle(data)
    raise ValueError('not a bitmap')


def decode_rle(data, pos=0, need_end=True):
    w, h, f, z = struct.unpack_from('<4H', data, pos)
    if f != 1:
        raise ValueError('not RLE')
    p = pos + 8
    px = []
    for y in range(h):
        ln, code = data[p], data[p + 1]
        q = p + 2
        row = [TRANSPARENT] * w
        if code == 2:
            pass
        elif code == 4:
            row = list(data[q:q + w]); q += w
        elif code == 6:
            r, n = data[q], data[q + 1]; row[0:n] = data[q + 2:q + 2 + n]; q += 2 + n
            if n + r != w: raise ValueError('bad row6')
        elif code == 8:
            l, n = data[q], data[q + 1]; row[l:l + n] = data[q + 2:q + 2 + n]; q += 2 + n
            if l + n != w: raise ValueError('bad row8')
        elif code == 10:
            g, n1 = data[q], data[q + 1]; row[0:n1] = data[q + 2:q + 2 + n1]; q += 2 + n1
            n2 = data[q]; row[n1 + g:n1 + g + n2] = data[q + 1:q + 1 + n2]; q += 1 + n2
            if n1 + g + n2 != w: raise ValueError('bad row10')
        elif code == 12:
            l, r, n = data[q:q + 3]; row[l:l + n] = data[q + 3:q + 3 + n]; q += 3 + n
            if l + n + r != w: raise ValueError('bad row12')
        elif code == 14:
            l, ns = data[q], data[q + 1]; q += 2; x = l
            for _ in range(ns):
                s, n = data[q], data[q + 1]
                row[x:x + n] = data[q + 2:q + 2 + n]; x += n + s; q += 2 + n
            if x != w: raise ValueError('bad row14')
        else:
            raise ValueError('bad code %d' % code)
        if len(row) != w or q - p - 2 != ln:
            raise ValueError('row length mismatch')
        px += row
        p = q
    if data[p + 1] != 0:
        raise ValueError('missing terminator')
    end = p + 2
    if need_end and end != len(data):
        raise ValueError('trailing data')
    bm = Bitmap(w, h, px, 'rle')
    bm.end = end
    return bm


def _encode_row(row):
    w = len(row)
    runs = []  # (start, pixels)
    x = 0
    while x < w:
        if row[x] == TRANSPARENT:
            x += 1; continue
        s = x
        while x < w and row[x] != TRANSPARENT:
            x += 1
        runs.append((s, row[s:x]))
    if not runs:
        return bytes([0, 2])
    if len(runs) == 1 and runs[0][0] == 0 and len(runs[0][1]) == w:
        body, code = bytes(row), 4
    elif len(runs) == 1 and len(runs[0][1]) < 256:
        s, p = runs[0]; l, n = s, len(p); r = w - l - n
        if l == 0 and r < 256:
            code, body = 6, bytes([r, n]) + bytes(p)
        elif r == 0 and l < 256:
            code, body = 8, bytes([l, n]) + bytes(p)
        elif l < 256 and r < 256:
            code, body = 12, bytes([l, r, n]) + bytes(p)
        else:
            code, body = None, None
    else:
        code = None
    if code is None:
        if (len(runs) == 2 and runs[0][0] == 0 and runs[1][0] + len(runs[1][1]) == w
                and all(len(p) < 256 for _, p in runs) and runs[1][0] - len(runs[0][1]) < 256):
            (s1, p1), (s2, p2) = runs
            code = 10
            body = bytes([s2 - len(p1), len(p1)]) + bytes(p1) + bytes([len(p2)]) + bytes(p2)
        else:
            segs = []
            for i, (s, p) in enumerate(runs):
                nxt = runs[i + 1][0] if i + 1 < len(runs) else w
                # split long runs / long gaps
                p = list(p)
                while len(p) > 255:
                    segs.append([0, p[:255]]); p = p[255:]
                gap = nxt - (s + len(runs[i][1]))
                while gap > 255:
                    # pad: cannot express gap>255 except via an empty segment
                    segs.append([255, p]); p = []; gap -= 255
                segs.append([gap, p])
            l = runs[0][0]
            if l > 255:
                raise ValueError('left skip > 255 not encodable')
            code = 14
            body = bytes([l, len(segs)])
            for gap, p in segs:
                body += bytes([gap, len(p)]) + bytes(p)
            if len(segs) > 255:
                raise ValueError('too many segments')
    if len(body) > 255:
        raise ValueError('RLE row longer than 255 bytes (image row too complex/wide)')
    return bytes([len(body), code]) + body


def encode(bm, kind=None):
    kind = kind or bm.kind
    w, h = bm.w, bm.h
    if kind in ('raw4', 'raw8'):
        px = bytes(0 if p == TRANSPARENT else p for p in bm.pixels)
        hdr = struct.pack('<HH', w, h) if kind == 'raw4' else struct.pack('<4H', w, h, 0, 0)
        return hdr + px
    out = bytearray(struct.pack('<4H', w, h, 1, 0))
    for y in range(h):
        out += _encode_row(bm.row(y))
    out += b'\0\0'
    return bytes(out)


# ---------------------------------------------------------------- fonts
class Font:
    """first: code of glyph 0; glyphs[i] is the Bitmap for character first+i (or None).
    spacing[i] is the per-glyph flag word stored in the record (kept as is)."""
    def __init__(self, first, a, height, glyphs, flags):
        self.first, self.a, self.height = first, a, height
        self.glyphs, self.flags = glyphs, flags

    @property
    def last(self):
        return self.first + len(self.glyphs) - 1


def is_font(data):
    if len(data) < 20:
        return False
    size, first, count, a, height = struct.unpack_from('<5H', data)
    return size == len(data) and 0 < first < 256 and 0 < count <= 256 and 10 + 8 * count <= size


def parse_font(data):
    """FONT: u16 size, u16 first_char, u16 count, u16 a, u16 height,
    count * (u16 flag, u16 w, u16 h, u16 offset); glyph sprite at 10 + offset."""
    size, first, count, a, height = struct.unpack_from('<5H', data)
    glyphs, flags = [], []
    for i in range(count):
        f, w, h, off = struct.unpack_from('<4H', data, 10 + 8 * i)
        flags.append(f)
        if w == 0 or h == 0:
            glyphs.append(None); continue
        p = off + 10
        gw, gh, gf, _ = struct.unpack_from('<4H', data, p)
        if (gw, gh) != (w, h):
            raise ValueError('font glyph %d header mismatch' % i)
        if gf == 1:
            g = decode_rle(data, p, need_end=False)
        else:
            g = Bitmap(w, h, list(data[p + 8:p + 8 + w * h]), 'raw8')
        glyphs.append(g)
    return Font(first, a, height, glyphs, flags)


def build_font(font):
    n = len(font.glyphs)
    table = bytearray()
    blobs = bytearray()
    base = 10 + 8 * n
    for g, f in zip(font.glyphs, font.flags):
        if g is None:
            table += struct.pack('<4H', 0, 0, 0, 0)
            continue
        e = encode(g, 'raw8' if g.kind == 'raw8' else 'rle')
        table += struct.pack('<4H', 1, g.w, g.h, base + len(blobs) - 10)
        blobs += e
    total = base + len(blobs)
    if total > 0xffff:
        raise ValueError('font too large')
    return struct.pack('<5H', total, font.first, n, font.a, font.height) + table + blobs


# ---------------------------------------------------------------- tilesets
def is_tileset(data):
    if len(data) < 0x70:
        return False
    nc, nt, po, z, do, z2 = struct.unpack_from('<6H', data)
    return po == 12 and do >= po + 3 * nc and len(data) == do + 256 * nt


def parse_tileset(data):
    nc, nt, po, z, do, z2 = struct.unpack_from('<6H', data)
    pal = [tuple(c * 255 // 63 for c in data[po + 3 * i:po + 3 * i + 3]) for i in range(nc)]
    tiles = [data[do + 256 * i:do + 256 * (i + 1)] for i in range(nt)]
    return pal, tiles, data[:do]


def build_tileset(header, tiles):
    h = bytearray(header)
    struct.pack_into('<H', h, 2, len(tiles))
    return bytes(h) + b''.join(bytes(t) for t in tiles)
