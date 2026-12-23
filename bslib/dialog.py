"""'II' dialogue/text blocks (DIALOG.DAT entries, LEVLxx.DAT entry 2 sub-entries).

Layout:  'II', u16 n, n * (u16 type, u16 param, u16 text_off, u16 list_off), data
  text  : bytes up to 0x00. Control codes inside text:
            0x0A newline, 0x0D end of page/line-group (wait for key),
            0x01 xx  colour/style switch (01 01 highlight on, 01 00 off ...)
            0x02 xx  insert variable xx (02 00 = player name, 02 01 = music on/off text)
  list  : u16 count, count * u16 node index  (follow-up nodes / answer choices)
Each text and each list is word aligned (padded with one 0x00 if needed).
"""
import struct
import re

ENC = 'cp437'


def strend(s, o):
    while s[o] != 0:
        o += 2 if s[o] in (1, 2) else 1
    return o


def parse(blob):
    assert blob[:2] == b'II'
    n, = struct.unpack_from('<H', blob, 2)
    nodes = []
    for k in range(n):
        t, x, o1, o2 = struct.unpack_from('<4H', blob, 4 + 8 * k)
        text = blob[o1:strend(blob, o1)] if o1 else None
        lst = None
        if o2:
            c, = struct.unpack_from('<H', blob, o2)
            lst = list(struct.unpack_from('<%dH' % c, blob, o2 + 2))
        nodes.append({'type': t, 'param': x, 'text': text, 'list': lst, '_o1': o1, '_o2': o2})
    return nodes


def build(nodes):
    n = len(nodes)
    head = bytearray(b'II' + struct.pack('<H', n) + b'\0' * (8 * n))
    data = bytearray()
    base = len(head)
    for k, nd in enumerate(nodes):
        o1 = o2 = 0
        if nd['text'] is not None:
            o1 = base + len(data)
            data += nd['text'] + b'\0'
            if len(data) % 2:
                data += b'\0'
        if nd['list'] is not None:
            o2 = base + len(data)
            data += struct.pack('<%dH' % (len(nd['list']) + 1), len(nd['list']), *nd['list'])
        struct.pack_into('<4H', head, 4 + 8 * k, nd['type'], nd['param'], o1, o2)
    out = bytes(head + data)
    if len(out) > 0xffff:
        raise ValueError('dialog block exceeds 64 KB')
    return out


# ------------------------------------------------------------ text <-> editable string
def to_text(raw):
    """Game bytes -> editable unicode string with {tags}."""
    out = []
    i = 0
    while i < len(raw):
        b = raw[i]
        if b == 1:
            out.append('{c%d}' % raw[i + 1]); i += 2
        elif b == 2:
            out.append('{v%d}' % raw[i + 1]); i += 2
        elif b == 0x0a:
            out.append('\n'); i += 1
        elif b == 0x0d:
            out.append('{p}'); i += 1
        elif b == ord('{'):
            out.append('{{'); i += 1
        elif b < 0x20 or b == 0x7f:
            out.append('{x%02X}' % b); i += 1
        else:
            out.append(bytes([b]).decode(ENC)); i += 1
    return ''.join(out)


_TAG = re.compile(r'\{(\{|p|c\d+|v\d+|x[0-9A-Fa-f]{2})\}?')


def from_text(s, encoding=ENC):
    """Editable string -> game bytes."""
    out = bytearray()
    i = 0
    s = s.replace('\r\n', '\n')
    while i < len(s):
        if s[i] == '{':
            if s.startswith('{{', i):
                out += b'{'; i += 2; continue
            m = re.match(r'\{(p|c\d+|v\d+|x[0-9A-Fa-f]{2})\}', s[i:])
            if not m:
                raise ValueError('bad tag at: %r' % s[i:i + 12])
            t = m.group(1)
            if t == 'p':
                out.append(0x0d)
            elif t[0] == 'c':
                out += bytes([1, int(t[1:])])
            elif t[0] == 'v':
                out += bytes([2, int(t[1:])])
            else:
                v = int(t[1:], 16)
                if v in (0, 1, 2):
                    raise ValueError('{x%02X} not allowed' % v)
                out.append(v)
            i += m.end()
        elif s[i] == '\n':
            out.append(0x0a); i += 1
        else:
            try:
                out += s[i].encode(encoding)
            except UnicodeEncodeError:
                raise ValueError('character %r not representable in %s' % (s[i], encoding))
            i += 1
    return bytes(out)
