import struct
def parse(d):
    """FGROUP: N u32 offsets, u32 0, N u32 sizes, then data."""
    first = struct.unpack_from('<I', d, 0)[0]
    n = (first // 4 - 1) // 2
    offs = struct.unpack_from('<%dI' % n, d, 0)
    assert struct.unpack_from('<I', d, 4 * n)[0] == 0
    sizes = struct.unpack_from('<%dI' % n, d, 4 * n + 4)
    return [d[o:o + s] for o, s in zip(offs, sizes)]
def is_fgroup(d):
    if len(d) < 12: return False
    first = struct.unpack_from('<I', d, 0)[0]
    if first % 8 != 4 or first > len(d) or first < 12: return False
    n = (first // 4 - 1) // 2
    try:
        offs = struct.unpack_from('<%dI' % n, d, 0)
        if struct.unpack_from('<I', d, 4 * n)[0] != 0: return False
        sizes = struct.unpack_from('<%dI' % n, d, 4 * n + 4)
    except struct.error: return False
    return all(o + s <= len(d) for o, s in zip(offs, sizes))
def build(entries):
    n = len(entries); hdr = 8 * n + 4
    offs = []; p = hdr
    for e in entries: offs.append(p); p += len(e)
    return struct.pack('<%dI' % (2 * n + 1), *offs, 0, *map(len, entries)) + b''.join(entries)
