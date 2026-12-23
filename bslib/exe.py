"""XP00.EXE handling: unpacking, MZ editing and string patching.

The shipped XP00.EXE is packed in two layers, both undone in plain Python
(unpacker taken over from the 'Dunkle Schatten' toolkit, same publisher):

1. PARSEC wrapper ('PRSC' at 0x1C).  The entry stub decrypts itself (a running
   XOR keyed by its own last 0x49 bytes), then a 5-word header with a second
   XOR/RCR key; the header points to the next stage and ends in 'NS'.
2. LZEXE 0.91.  The standard LZEXE 0.91 decompressor; its header holds the
   original SS:SP and CS:IP, the compressed program starts at offset 0 of the
   load image and a delta-coded relocation table follows the decompressor.

The result is a normal, runnable MZ executable.
"""
import re
import struct

DS_STRING_RE = re.compile(rb'[\x20-\x7e\x80-\xa8\xe1\x0a\x0d]')


# ------------------------------------------------------------------ unpacking
def is_packed(data):
    return data[:2] == b'MZ' and data[0x1c:0x20] == b'PRSC'


def _mz_image(data):
    h = struct.unpack('<14H', data[:28])
    size = (h[2] - 1) * 512 + h[1] if h[1] else h[2] * 512
    return data[h[4] * 16:size], h


def _parsec_header(img, cs):
    """Decrypt the PARSEC stub at image offset cs; return its 5-word header."""
    d = bytearray(img[cs:cs + 0x21A])
    si, cx, bp = 0xC, 0x1C2 >> 1, 0
    while cx:
        dx, bx = 0x49, 0x1D0
        while True:
            ax = struct.unpack_from('<H', d, si)[0] ^ bp ^ struct.unpack_from('<H', d, bx)[0]
            bp = (bp + ax) & 0xFFFF
            struct.pack_into('<H', d, si, ax)
            si += 2; bx += 1; dx -= 1; cx -= 1
            if cx == 0 or dx == 0:
                break
    key, hdr = 0x1234, []
    for i in range(5):
        w = struct.unpack_from('<H', d, 2 * i)[0] ^ key
        hdr.append(w)
        t = key + w                                   # add bx,ax ; rcr bx,1
        key = ((t & 0xFFFF) >> 1) | ((t >> 16) << 15)
    if hdr[4] != 0x534E:
        raise ValueError('PARSEC header check failed')
    return hdr


def _lzexe91(src):
    """Decompress LZEXE 0.91 data starting at src[0]."""
    out = bytearray()
    pos = 0
    bp = src[0] | src[1] << 8; pos = 2; cnt = 16

    def bit():
        nonlocal bp, cnt, pos
        b = bp & 1; bp >>= 1; cnt -= 1
        if cnt == 0:
            bp = src[pos] | src[pos + 1] << 8; pos += 2; cnt = 16
        return b

    while True:
        if bit():
            out.append(src[pos]); pos += 1
            continue
        if not bit():
            n = bit() << 1
            n |= bit()
            n += 2
            off = src[pos] - 0x100; pos += 1
        else:
            lo, hi = src[pos], src[pos + 1]; pos += 2
            off = ((((hi >> 3) | 0xE0) << 8) | lo) - 0x10000
            n = hi & 7
            if n:
                n += 2
            else:
                b = src[pos]; pos += 1
                if b == 0:
                    break                             # end of data
                if b == 1:
                    continue                          # segment change, no-op here
                n = b + 1
        for _ in range(n):
            out.append(out[off])
    return out


def _lzexe91_relocs(img, p):
    """Linear addresses from the LZEXE 0.91 relocation table at img[p]."""
    seg = off = 0
    out = []
    while True:
        b = img[p]; p += 1
        if b == 0:
            w = img[p] | img[p + 1] << 8; p += 2
            if w == 0:
                seg += 0xFFF
                continue
            if w == 1:
                return out
            off += w
        else:
            off += b
        seg += off >> 4; off &= 0xF
        out.append(seg * 16 + off)


def unpack(data):
    """Return an unpacked MZ executable (bytes)."""
    img, h = _mz_image(data)
    ph = _parsec_header(img, h[11] * 16)
    lz = ph[1] * 16                                   # LZEXE stage (IP 0x0E)
    ip, cs, sp, ss = struct.unpack_from('<4H', img, lz)
    prog = _lzexe91(img)
    relocs = sorted(_lzexe91_relocs(img, lz + 0x158))
    top = ss * 16 + sp
    if len(prog) < top:
        prog += bytes(top - len(prog))
    prog = prog[:top]
    prog[ss * 16:top] = bytes(top - ss * 16)          # stack area
    while len(prog) > 16 and prog[-1] == 0:
        prog.pop()
    nrel = len(relocs)
    hdrsize = (28 + 4 * nrel + 15) // 16 * 16
    total = hdrsize + len(prog)
    need = len(img) + h[5] * 16
    minalloc = max((need - len(prog) + 15) // 16, (top - len(prog) + 15) // 16 + 1)
    hdr = bytearray(struct.pack('<14H', 0x5A4D, total % 512, (total + 511) // 512, nrel, hdrsize // 16,
                                minalloc, 0xFFFF, ss, sp, 0, ip, cs, 28, 0))
    for a in relocs:
        hdr += struct.pack('<HH', a & 0xF, a >> 4)    # normalised seg:off
    hdr += bytes(hdrsize - len(hdr))
    return bytes(hdr + prog)



# ------------------------------------------------------------------ MZ container
class MZ:
    def __init__(self, data):
        h = list(struct.unpack('<14H', data[:28]))
        self.h = h
        hdr = h[4] * 16
        size = (h[2] - 1) * 512 + (h[1] or 512)
        self.image = bytearray(data[hdr:size])
        self.overlay = data[size:]
        self.relocs = []
        for i in range(h[3]):
            o, s = struct.unpack_from('<HH', data, h[12] + 4 * i)
            self.relocs.append(s * 16 + o)

    @classmethod
    def new(cls, image, relocs, cs, ip, ss, sp, minalloc):
        m = cls.__new__(cls)
        m.h = [0x5a4d, 0, 0, 0, 0, minalloc, 0xffff, ss, sp, 0, ip, cs, 0x1c, 0]
        m.image = bytearray(image); m.relocs = list(relocs); m.overlay = b''
        return m

    def tobytes(self):
        h = list(self.h)
        n = len(self.relocs)
        hdrsz = (0x1c + 4 * n + 15) // 16 * 16
        tot = hdrsz + len(self.image)
        h[1] = tot % 512; h[2] = (tot + 511) // 512; h[3] = n; h[4] = hdrsz // 16; h[12] = 0x1c
        out = bytearray(struct.pack('<14H', *h))
        for r in sorted(self.relocs):
            seg = r >> 4
            out += struct.pack('<HH', r - seg * 16, seg)
        out += b'\0' * (hdrsz - len(out))
        return bytes(out + self.image + self.overlay)

    def word(self, lin):
        return struct.unpack_from('<H', self.image, lin)[0]

    def setword(self, lin, v):
        struct.pack_into('<H', self.image, lin, v & 0xffff)

    def insert_paragraphs(self, at_seg, blob):
        """Insert `blob` (padded to paragraphs) at segment `at_seg`; fix all
        relocated segment values and relocation positions behind it."""
        blob = bytes(blob) + b'\0' * (-len(blob) % 16)
        k = len(blob) // 16
        at = at_seg * 16
        vals = {}
        for r in self.relocs:
            vals[r] = self.word(r)
        self.image[at:at] = blob
        newrel = []
        for r in self.relocs:
            v = vals[r]
            nr = r + len(blob) if r >= at else r
            if v >= at_seg:
                v += k
            self.setword(nr, v)
            newrel.append(nr)
        self.relocs = newrel
        if self.h[7] >= at_seg:
            self.h[7] += k
        if self.h[11] >= at_seg:
            self.h[11] += k
        return k

    def dgroup(self):
        """Turbo C start-up begins with `mov dx, DGROUP`."""
        ent = self.h[11] * 16 + self.h[10]
        if self.image[ent] != 0xba:
            raise ValueError('unexpected start-up code')
        return self.word(ent + 1)


# ------------------------------------------------------------------ strings
# strings that must never be translated (file names, internal tags ...)
def _is_internal(s):
    t = s.decode('cp437', 'replace')
    return (t.startswith('RESOURCE\\') or t.startswith('*') and t.endswith(('.DAT', '.SAV')) or
            t in ('#Memory', '#ShortCut', '#DEBUG', 'PLX', 'RIB', 'NULLPTR', '/VERSION',
                  'Dialog.next.size == 0') or 'Turbo-C' in t or 'PSM2CFG' in t or
            t.startswith(('Div/0', 'print scanf')))


class ExeText:
    """Finds the game's strings in the data segment and their references."""
    def __init__(self, exe_bytes):
        self.mz = MZ(exe_bytes)
        self.dg = self.mz.dgroup()
        self.dsbase = self.dg * 16
        self._scan()

    def _scan(self):
        mz, img, dsb = self.mz, self.mz.image, self.dsbase
        ds = bytes(img[dsb:])
        self.far = {}      # ds_off -> list of linear positions of far pointer (offset word)
        for r in self.mz.relocs:
            if r >= dsb + 2 and mz.word(r) == self.dg:
                p = r - 2
                off = mz.word(p)
                if off < len(ds):
                    self.far.setdefault(off, []).append(p)
        self.near = {}     # ds_off -> list of linear positions of imm16 in 'push ds; push imm16'
        code = bytes(img[:dsb])
        for m in re.finditer(rb'\x1e\x68(..)', code, re.S):
            self.near.setdefault(struct.unpack('<H', m.group(1))[0], []).append(m.start() + 2)
        # candidate strings: far/near targets and regex hits
        cands = set(self.far) | set(o for o in self.near if o < len(ds))
        for m in re.finditer(rb'[\x20-\x7e\x80-\xa8\xe1\x0a\x0d]{4,}\x00', ds):
            cands.add(m.start())
        self.strings = {}
        empties = []
        for o in sorted(cands):
            if o >= len(ds):
                continue
            e = ds.index(b'\0', o)
            st = ds[o:e]
            if st and not all(DS_STRING_RE.match(bytes([c])) for c in st):
                continue
            if not st:
                if o in self.far:
                    empties.append(o)
                continue
            if len(st) < 2:
                continue
            self.strings[o] = st
        # an empty string counts as text only if it is the terminator of a text string
        ends = {q + len(v) for q, v in self.strings.items()}
        for o in empties:
            if o in ends:
                self.strings[o] = b''
        # remove candidates that start inside another string (coincidental references)
        starts = sorted(self.strings)
        inside = set()
        for o in starts:
            s_ = self.strings[o]
            for q in starts:
                if o < q <= o + len(s_) - 1 and self.strings[q]:
                    inside.add(q)
        self.entries = []
        for o, st in sorted(self.strings.items()):
            if o in inside:
                continue
            if _is_internal(st):
                continue
            refs_far_ = self.far.get(o, []); refs_near_ = self.near.get(o, [])
            if not refs_far_ and not refs_near_ and (b' ' not in st or len(st) < 8):
                continue
            refs_far = self.far.get(o, [])
            refs_near = self.near.get(o, [])
            mode = 'reloc' if refs_far and not refs_near else 'inplace'
            self.entries.append({'off': o, 'text': st, 'far': refs_far, 'near': refs_near,
                                 'mode': mode})

    def list(self):
        return self.entries

    def patch(self, newtexts, log=print):
        """newtexts: dict ds_off -> bytes. Returns patched exe bytes."""
        mz, dsb = self.mz, self.dsbase
        ents = {e['off']: e for e in self.entries}
        # 1) in-place strings
        for o, t in newtexts.items():
            e = ents[o]
            if e['mode'] == 'inplace':
                if len(t) > len(e['text']):
                    raise ValueError('EXE string @%04X is limited to %d bytes (got %d): %r' %
                                     (o, len(e['text']), len(t), t))
                mz.image[dsb + o:dsb + o + len(e['text']) + 1] = t + b'\0' * (len(e['text']) + 1 - len(t))
        # 2) relocatable strings: free all their spans, then re-allocate
        rel = [e for e in self.entries if e['mode'] == 'reloc']
        spans = []
        for e in rel:
            spans.append((e['off'], e['off'] + len(e['text']) + 1))
        # merge spans
        spans.sort()
        free = []
        for a, b in spans:
            if free and a <= free[-1][1]:
                free[-1][1] = max(free[-1][1], b)
            else:
                free.append([a, b])
        protect = set()
        for e in self.entries:
            if e['mode'] == 'inplace':
                protect.update(range(e['off'], e['off'] + len(e['text']) + 1))
        cut = []
        for a, b in free:
            cur = None
            for x in range(a, b):
                if x in protect:
                    if cur: cut.append(cur); cur = None
                else:
                    if cur is None: cur = [x, x + 1]
                    else: cur[1] = x + 1
            if cur: cut.append(cur)
        free = cut
        for a, b in free:
            mz.image[dsb + a:dsb + b] = b'\0' * (b - a)
        texts = {e['off']: newtexts.get(e['off'], e['text']) for e in rel}
        placed = {}
        overflow = []

        def try_sequential():
            pl = {}
            fr = [list(x) for x in free]
            i = 0
            last_nul = None
            for e in rel:
                t = texts[e['off']]
                if not t and last_nul is not None:
                    pl[e['off']] = ('ds', last_nul); continue
                need = len(t) + 1
                while i < len(fr) and fr[i][1] - fr[i][0] < need:
                    i += 1
                if i == len(fr):
                    return None
                pl[e['off']] = ('ds', fr[i][0]); last_nul = fr[i][0] + len(t); fr[i][0] += need
            return pl

        pl = try_sequential()
        if pl is None:
            pl = {}
            fr = [list(x) for x in free]
            uniq = sorted(set(texts.values()), key=len, reverse=True)
            where = {}
            for t in uniq:
                need = len(t) + 1
                cand = [f for f in fr if f[1] - f[0] >= need]
                if cand:
                    f = min(cand, key=lambda f: f[1] - f[0])
                    where[t] = ('ds', f[0]); f[0] += need
                else:
                    overflow.append(t)
            blobpos = 0
            for t in overflow:
                where[t] = ('new', blobpos); blobpos += len(t) + 1
            for e in rel:
                pl[e['off']] = where[texts[e['off']]]
        for e in rel:
            kind, off = pl[e['off']]
            if kind == 'ds':
                t = texts[e['off']]
                mz.image[dsb + off:dsb + off + len(t)] = t
        placed = pl
        newseg = None
        if overflow:
            blob = bytearray()
            for t in overflow:
                blob += t + b'\0'
            if len(blob) > 0xfff0:
                raise ValueError('too much text for the extra segment')
            at = self.dg
            k = mz.insert_paragraphs(at, blob)
            newseg = at
            log('EXE: %d strings did not fit into the original space; added a %d byte text segment'
                % (len(overflow), k * 16))
            shift = k * 16
        else:
            shift = 0
        for e in rel:
            kind, off = placed[e['off']]
            for p in e['far']:
                q = p + shift if p >= self.dsbase else p
                mz.setword(q, off)
                if kind == 'new':
                    mz.setword(q + 2, newseg)
        return mz.tobytes()
