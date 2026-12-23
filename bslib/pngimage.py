"""A small PNG image class built only on the standard library (zlib).

It replaces the part of Pillow this toolkit used, with the same method names,
so the rest of the code reads the same:

    from .pngimage import Image
    im = Image.open('x.png');  im.size, im.mode, im.info, im.getdata()
    im.convert('RGBA'), im.resize((w, h), Image.NEAREST), im.paste(other, (x, y))
    Image.new('RGB', (w, h), colour);  Image.frombytes('P', (w, h), data)
    im.putpalette(flat);  im.save(path, transparency=0)

Modes: 'P' (paletted), 'RGB', 'RGBA'.  The reader accepts every standard PNG
(grey, grey+alpha, RGB, RGBA and paletted; 1 to 16 bits; interlaced or not;
tRNS transparency).  Grey images open as RGB or RGBA, and 16-bit samples are
reduced to their high byte, the same as Pillow's conversions.  Ancillary
chunks (gamma, colour profiles, text) are ignored.

For Tkinter, `to_photo(im)` returns a tk.PhotoImage (Tk 8.6 reads PNG itself).
"""
import struct
import zlib

_SIG = b'\x89PNG\r\n\x1a\n'
NEAREST = 0
_BPP = {'P': 1, 'RGB': 3, 'RGBA': 4}
_ADAM7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
          (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))


class PNGError(ValueError):
    pass


class Image:
    NEAREST = NEAREST

    def __init__(self, mode, size, data=None, palette=None, info=None):
        if mode not in _BPP:
            raise ValueError('unsupported mode %r' % mode)
        self.mode = mode
        self.width, self.height = size
        n = self.width * self.height * _BPP[mode]
        self.data = bytearray(data) if data is not None else bytearray(n)
        if len(self.data) != n:
            raise ValueError('expected %d bytes of pixel data, got %d' % (n, len(self.data)))
        self.palette = list(palette or [])          # [(r, g, b), ...]
        self.info = dict(info or {})

    # ---------------------------------------------------- Pillow-style API
    @property
    def size(self):
        return (self.width, self.height)

    @staticmethod
    def new(mode, size, color=0):
        bpp = _BPP[mode]
        if isinstance(color, int):
            color = (color,) * bpp if mode != 'P' else (color,)
        if mode == 'RGBA' and len(color) == 3:
            color = tuple(color) + (255,)
        return Image(mode, size, bytes(color) * (size[0] * size[1]))

    @staticmethod
    def frombytes(mode, size, data):
        return Image(mode, size, data)

    @staticmethod
    def open(path):
        with open(path, 'rb') as f:
            return decode(f.read())

    def load(self):
        return _Access(self)

    def copy(self):
        return Image(self.mode, self.size, self.data, self.palette, self.info)

    def putpalette(self, flat):
        flat = list(flat)
        self.palette = [tuple(flat[i:i + 3]) for i in range(0, len(flat) - 2, 3)]

    def getpalette(self):
        if self.mode != 'P':
            return None
        out = []
        for c in self.palette:
            out += list(c)
        return out

    def getdata(self):
        if self.mode == 'P':
            return list(self.data)
        b = _BPP[self.mode]
        d = self.data
        return [tuple(d[i:i + b]) for i in range(0, len(d), b)]

    def convert(self, mode):
        if mode == self.mode:
            return self.copy()
        if mode == 'P':
            raise ValueError('conversion to P is not supported')
        out = bytearray()
        if self.mode == 'P':
            pal = self.palette + [(0, 0, 0)] * (256 - len(self.palette))
            alpha = [255] * 256
            tr = self.info.get('transparency')
            if isinstance(tr, int):
                alpha[tr] = 0
            elif isinstance(tr, (bytes, bytearray)):
                alpha[:len(tr)] = list(tr)
            lut = [bytes(pal[i]) + (bytes([alpha[i]]) if mode == 'RGBA' else b'') for i in range(256)]
            out = b''.join(lut[v] for v in self.data)
        elif self.mode == 'RGBA':                    # RGBA -> RGB: drop alpha
            d = self.data
            out = bytearray(len(d) // 4 * 3)
            out[0::3], out[1::3], out[2::3] = d[0::4], d[1::4], d[2::4]
        else:                                        # RGB -> RGBA
            d = self.data
            out = bytearray(len(d) // 3 * 4)
            out[0::4], out[1::4], out[2::4] = d[0::3], d[1::3], d[2::3]
            out[3::4] = b'\xff' * (len(d) // 3)
        return Image(mode, self.size, out)

    def resize(self, size, resample=NEAREST):
        W, H = size
        b = _BPP[self.mode]
        w, h = self.size
        xs = [((2 * x + 1) * w // (2 * W)) * b for x in range(W)]
        out = bytearray()
        d = self.data
        for y in range(H):
            row = ((2 * y + 1) * h // (2 * H)) * w * b
            out += b''.join(d[row + x:row + x + b] for x in xs)
        return Image(self.mode, size, out, self.palette, self.info)

    def paste(self, im, box):
        """Copy `im` onto this image at box=(x, y); modes are converted."""
        if im.mode != self.mode:
            im = im.convert(self.mode)
        b = _BPP[self.mode]
        x0, y0 = box
        for y in range(im.height):
            Y = y0 + y
            if not 0 <= Y < self.height:
                continue
            xa, xb = max(0, x0), min(self.width, x0 + im.width)
            if xa >= xb:
                continue
            s = (y * im.width + (xa - x0)) * b
            t = (Y * self.width + xa) * b
            self.data[t:t + (xb - xa) * b] = im.data[s:s + (xb - xa) * b]

    def alpha_composite(self, im):
        """Blend RGBA `im` over this RGBA image (same size)."""
        d, s = self.data, im.data
        for i in range(0, len(d), 4):
            a = s[i + 3]
            if a == 255:
                d[i:i + 4] = s[i:i + 4]
            elif a:
                for k in range(3):
                    d[i + k] = (s[i + k] * a + d[i + k] * (255 - a) + 127) // 255
                d[i + 3] = a + d[i + 3] * (255 - a) // 255

    def save(self, path, transparency=None):
        if transparency is None:
            transparency = self.info.get('transparency')
        with open(path, 'wb') as f:
            f.write(encode(self, transparency))

    def tobytes(self):
        return bytes(self.data)


class _Access:
    """Pixel access like Pillow's im.load(): px[x, y] (get and set)."""
    def __init__(self, im):
        self.im, self.b = im, _BPP[im.mode]

    def __getitem__(self, xy):
        i = (xy[1] * self.im.width + xy[0]) * self.b
        if self.b == 1:
            return self.im.data[i]
        return tuple(self.im.data[i:i + self.b])

    def __setitem__(self, xy, v):
        i = (xy[1] * self.im.width + xy[0]) * self.b
        if self.b == 1:
            self.im.data[i] = v if isinstance(v, int) else v[0]
        else:
            v = tuple(v) + ((255,) if self.b == 4 and len(v) == 3 else ())
            self.im.data[i:i + self.b] = bytes(v)


# ------------------------------------------------------------------ decoding
def _chunks(png):
    if png[:8] != _SIG:
        raise PNGError('not a PNG file')
    p = 8
    while p + 8 <= len(png):
        n, typ = struct.unpack_from('>I4s', png, p)
        body = png[p + 8:p + 8 + n]
        if len(body) != n:
            raise PNGError('truncated PNG')
        yield typ, body
        p += 12 + n
        if typ == b'IEND':
            return


def _unfilter(raw, pos, width, height, bpp_bits, channels):
    """Undo the PNG row filters for one (sub)image; returns rows and new pos."""
    stride = (width * bpp_bits + 7) // 8
    fb = max(1, bpp_bits // 8)
    prev = bytearray(stride)
    rows = []
    for _ in range(height):
        ft = raw[pos]
        line = bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        if ft == 1:
            for i in range(fb, stride):
                line[i] = (line[i] + line[i - fb]) & 0xFF
        elif ft == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ft == 3:
            for i in range(stride):
                left = line[i - fb] if i >= fb else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ft == 4:
            for i in range(stride):
                a = line[i - fb] if i >= fb else 0
                b = prev[i]
                c = prev[i - fb] if i >= fb else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        elif ft != 0:
            raise PNGError('bad filter type %d' % ft)
        rows.append(line)
        prev = line
    return rows, pos


def _samples(line, width, depth, channels):
    """Samples of one row (raw values; 16-bit samples as ints up to 65535)."""
    n = width * channels
    if depth == 8:
        return line[:n]
    if depth == 16:
        return list(struct.unpack('>%dH' % n, bytes(line[:2 * n])))
    out = bytearray(n)
    per = 8 // depth
    mask = (1 << depth) - 1
    for i in range(n):
        out[i] = (line[i // per] >> (8 - depth * (i % per + 1))) & mask
    return out


def decode(png):
    ihdr = None
    plte = trns = None
    idat = []
    for typ, body in _chunks(png):
        if typ == b'IHDR':
            ihdr = struct.unpack('>IIBBBBB', body)
        elif typ == b'PLTE':
            plte = [tuple(body[i:i + 3]) for i in range(0, len(body) - 2, 3)]
        elif typ == b'tRNS':
            trns = bytes(body)
        elif typ == b'IDAT':
            idat.append(body)
    if ihdr is None:
        raise PNGError('missing IHDR')
    w, h, depth, ctype, comp, filt, interlace = ihdr
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if channels is None or comp or filt:
        raise PNGError('unsupported PNG (colour type %d)' % ctype)
    if ctype == 3 and plte is None:
        raise PNGError('paletted PNG without palette')
    raw = zlib.decompress(b''.join(idat))
    bits = depth * channels
    samples = [0] * (w * h * channels) if depth == 16 else bytearray(w * h * channels)
    if not interlace:
        rows, _ = _unfilter(raw, 0, w, h, bits, channels)
        for y, line in enumerate(rows):
            samples[y * w * channels:(y + 1) * w * channels] = _samples(line, w, depth, channels)
    else:
        pos = 0
        for x0, y0, dx, dy in _ADAM7:
            pw = (w - x0 + dx - 1) // dx
            ph = (h - y0 + dy - 1) // dy
            if pw <= 0 or ph <= 0:
                continue
            rows, pos = _unfilter(raw, pos, pw, ph, bits, channels)
            for j, line in enumerate(rows):
                s = _samples(line, pw, depth, channels)
                y = y0 + j * dy
                for i in range(pw):
                    t = (y * w + x0 + i * dx) * channels
                    samples[t:t + channels] = s[i * channels:(i + 1) * channels]

    if ctype == 3:
        info = {}
        if trns:
            if trns.count(0) == 1 and all(a == 255 for a in trns if a != 0):
                info['transparency'] = trns.index(0)
            elif any(a != 255 for a in trns):
                info['transparency'] = trns
        return Image('P', (w, h), samples, plte, info)

    # transparent colour key (tRNS for grey / RGB), compared at full precision
    key = None
    if trns and ctype == 0:
        key = struct.unpack('>H', trns[:2])[0]
    elif trns and ctype == 2:
        key = struct.unpack('>3H', trns[:6])
    if ctype in (0, 2) and key is not None:
        c = 1 if ctype == 0 else 3
        alpha = bytes(0 if (samples[i] if c == 1 else tuple(samples[i:i + 3])) == key else 255
                      for i in range(0, len(samples), c))
    else:
        alpha = None
    if depth == 16:                                  # 16 -> 8 bits: high byte
        samples = bytes(v >> 8 for v in samples)
    elif depth < 8:                                  # grey 1/2/4 bits: scale up
        scale = 255 // ((1 << depth) - 1)
        samples = bytes(v * scale for v in samples)

    if ctype in (0, 4):
        g = bytes(samples[0::channels])
        if ctype == 4 or alpha is not None:
            out = bytearray(w * h * 4)
            out[0::4] = out[1::4] = out[2::4] = g
            out[3::4] = samples[1::2] if ctype == 4 else alpha
            return Image('RGBA', (w, h), out)
        out = bytearray(w * h * 3)
        out[0::3] = out[1::3] = out[2::3] = g
        return Image('RGB', (w, h), out)
    if ctype == 2:
        if alpha is not None:
            out = bytearray(w * h * 4)
            out[0::4], out[1::4], out[2::4] = samples[0::3], samples[1::3], samples[2::3]
            out[3::4] = alpha
            return Image('RGBA', (w, h), out)
        return Image('RGB', (w, h), samples)
    return Image('RGBA', (w, h), samples)


# ------------------------------------------------------------------ encoding
def _chunk(typ, body):
    return struct.pack('>I', len(body)) + typ + body + struct.pack('>I', zlib.crc32(typ + body) & 0xFFFFFFFF)


def encode(im, transparency=None, level=9):
    w, h = im.size
    b = _BPP[im.mode]
    ctype = {'P': 3, 'RGB': 2, 'RGBA': 6}[im.mode]
    stride = w * b
    raw = bytearray()
    d = im.data
    for y in range(h):
        raw.append(0)
        raw += d[y * stride:(y + 1) * stride]
    out = _SIG + _chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, ctype, 0, 0, 0))
    if im.mode == 'P':
        pal = list(im.palette)[:256]
        n = max(len(pal), (max(d) + 1) if d else 1)
        pal += [(0, 0, 0)] * (n - len(pal))
        out += _chunk(b'PLTE', b''.join(bytes(c) for c in pal))
        if isinstance(transparency, int):
            out += _chunk(b'tRNS', b'\xff' * transparency + b'\x00')
        elif isinstance(transparency, (bytes, bytearray)):
            out += _chunk(b'tRNS', bytes(transparency))
    out += _chunk(b'IDAT', zlib.compress(bytes(raw), level))
    out += _chunk(b'IEND', b'')
    return out


# ------------------------------------------------------------------ Tkinter
def to_photo(im):
    """tk.PhotoImage of an image (needs a Tk root to exist)."""
    import base64
    import tkinter as tk
    if im.mode != 'RGB':
        im = im.convert('RGB')
    return tk.PhotoImage(data=base64.b64encode(encode(im, level=1)).decode('ascii'), format='png')
