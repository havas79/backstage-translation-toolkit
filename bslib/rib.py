"""RIB compression used by Backstage (1993). Data is decoded backwards:
the stream is read from its last byte towards the first, output is written
from the last byte towards the first."""
import struct

def decompress(src, size):
    out = bytearray(size)
    si = len(src) - 1
    di = size - 1
    def rd():
        nonlocal si
        v = src[si]; si -= 1; return v
    while di >= 0:
        if si >= di:            # in-place decoding: rest is already stored verbatim
            out[:di + 1] = src[:di + 1]
            return bytes(out), 0
        c = rd()
        hi = c >> 4
        if hi >= 6 or hi == 5 or hi == 4 and c >= 0x41:
            if hi >= 6:
                cnt = hi - 2; off = ((c & 0xf) << 8 | rd()) + 2
            elif hi == 5:
                lo = rd(); cnt = rd() + 14; off = ((c & 0xf) << 8 | lo) + 2
            elif c == 0x41:
                h = rd(); l = rd(); off = h << 8 | l
                h = rd(); l = rd(); cnt = h << 8 | l
            elif c == 0x42:
                h = rd(); l = rd(); off = h << 8 | l
                cnt = rd() + 0x11
            else:
                cnt = (c & 0xf) + 1; h = rd(); l = rd(); off = h << 8 | l
            s = di + off
            for _ in range(cnt):
                out[di] = out[s]; di -= 1; s -= 1
        elif hi == 4:  # 0x40: 16-bit literal count
            h = rd(); l = rd(); cnt = h << 8 | l
            for _ in range(cnt): out[di] = rd(); di -= 1
        elif hi == 3:
            cnt = ((c & 0xf) << 8 | rd()) + 0x11
            for _ in range(cnt): out[di] = rd(); di -= 1
        elif hi == 2:
            cnt = (c & 0xf) + 1
            for _ in range(cnt): out[di] = rd(); di -= 1
        elif hi == 1:
            cnt = ((c & 0xf) << 8 | rd()) + 0x14; v = rd()
            for _ in range(cnt): out[di] = v; di -= 1
        else:
            cnt = c + 4; v = rd()
            for _ in range(cnt): out[di] = v; di -= 1
    return bytes(out), si + 1   # si+1 = unused leading bytes

def unpack_file(data):
    if data[:4] != b'RIB\0':
        return data
    size = struct.unpack_from('<I', data, 4)[0]
    out, left = decompress(data[8:], size)
    if left: raise ValueError('%d unconsumed bytes' % left)
    return out


# ------------------------------------------------------------------ compressor
def _ops(R, maxchain=48):
    """Greedy LZ over the reversed data R. Yields (kind, length, payload_bytes).

    The game's decoder works on 0xFFE0-byte windows (output index o lies in window
    o // 0xFFE0). Like the original packer we never let an op cross a window
    boundary and only copy from inside the current window."""
    n = len(R)
    W = 0xffe0

    def room(p):            # bytes left in the current window (towards output start)
        return (n - 1 - p) % W + 1

    def maxdist(p):
        return W - 1 - (n - 1 - p) % W
    head = {}
    prev = [-1] * n
    lits = bytearray()
    ops = []

    def flush():
        nonlocal lits
        i = 0
        while i < len(lits):
            k = min(len(lits) - i, 0xffff)
            chunk = bytes(lits[i:i + k])
            if k <= 16:
                ops.append((k, bytes([0x20 | (k - 1)]) + chunk))
            elif k <= 4112:
                v = k - 17
                ops.append((k, bytes([0x30 | (v >> 8), v & 0xff]) + chunk))
            else:
                ops.append((k, bytes([0x40, k >> 8, k & 0xff]) + chunk))
            i += k
        lits = bytearray()

    def insert(p):
        if p + 2 < n:
            h = R[p] | R[p + 1] << 8 | R[p + 2] << 16
            prev[p] = head.get(h, -1)
            head[h] = p

    p = 0
    while p < n:
        rm = room(p)
        if lits and rm == W:
            flush()         # never let a literal run cross a window boundary
        md = maxdist(p)
        # run (fill)
        run = 1
        while p + run < n and R[p + run] == R[p] and run < min(4115, rm):
            run += 1
        # match
        best_len, best_d = 0, 0
        if p + 3 < n:
            h = R[p] | R[p + 1] << 8 | R[p + 2] << 16
            c = head.get(h, -1)
            chain = 0
            lim = min(n - p, 0xffff, rm)
            while c >= 0 and chain < maxchain:
                d = p - c
                if d > 0xffff or d > md:
                    break
                if d >= 1:
                    L = 0
                    while L < lim and R[c + L] == R[p + L]:
                        L += 1
                    # cost-aware: short distances are cheaper
                    if L > best_len or (L == best_len and d < best_d):
                        best_len, best_d = L, d
                        if L == lim:
                            break
                c = prev[c]
                chain += 1
        if best_len >= 4 and best_d == 1 and run < best_len:
            best_len = 0  # distance 1 only via long codes; prefer run handling
        if run >= 4 and run >= best_len:
            flush()
            v = R[p]
            if run <= 19:
                ops.append((run, bytes([run - 4, v])))
            else:
                ops.append((run, bytes([0x10 | ((run - 20) >> 8), (run - 20) & 0xff, v])))
            for q in range(p, p + run):
                insert(q)
            p += run
            continue
        L, d = best_len, best_d
        if L >= 4:
            if 2 <= d <= 4097 and L <= 13:
                code = bytes([((L + 2) << 4) | ((d - 2) >> 8), (d - 2) & 0xff])
            elif 2 <= d <= 4097 and L <= 269 and L >= 14:
                code = bytes([0x50 | ((d - 2) >> 8), (d - 2) & 0xff, L - 14])
            elif 2 <= d <= 4097 and L > 269:
                L = 269
                code = bytes([0x50 | ((d - 2) >> 8), (d - 2) & 0xff, L - 14])
            elif L <= 16:
                code = bytes([0x40 | (L - 1), d >> 8, d & 0xff])
            elif L <= 272:
                code = bytes([0x42, d >> 8, d & 0xff, L - 0x11])
            else:
                code = bytes([0x41, d >> 8, d & 0xff, L >> 8, L & 0xff])
            if len(code) < L:
                flush()
                ops.append((L, code))
                for q in range(p, p + L):
                    insert(q)
                p += L
                continue
        lits.append(R[p])
        insert(p)
        p += 1
    flush()
    return ops


def compress(data):
    """Return a complete RIB file (header + stream) for `data`."""
    N = len(data)
    R = data[::-1]
    ops = _ops(R)
    # choose number of kept ops m so that in-place decoding is safe:
    # prefix sums of (out - coded) must reach a strict record at m.
    best_m, best_P, P = 0, 0, 0
    for i, (ln, code) in enumerate(ops):
        P += ln - len(code)
        if P > best_P:
            best_P, best_m = P, i + 1
    kept = ops[:best_m]
    produced = sum(ln for ln, _ in kept)
    K = N - produced
    stream = bytearray(data[:K])
    S = b''.join(code for _, code in kept)
    stream += S[::-1]
    out = b'RIB\0' + struct.pack('<I', N) + bytes(stream)
    return out


def check_inplace(rib_file):
    """Simulate the game's in-place decompression (shared buffer) and return output."""
    size = struct.unpack_from('<I', rib_file, 4)[0]
    src = rib_file[8:]
    buf = bytearray(size)
    if len(src) > size:
        raise ValueError('packed larger than unpacked buffer')
    buf[:len(src)] = src
    si, di = len(src) - 1, size - 1
    def rd():
        nonlocal si
        v = buf[si]; si -= 1; return v
    while di >= 0:
        if si >= di:
            return bytes(buf)
        c = rd(); hi = c >> 4
        def put(v):
            nonlocal di
            if di <= si: raise ValueError('in-place overlap at %d' % di)
            buf[di] = v; di -= 1
        if hi >= 6 or hi == 5 or (hi == 4 and c >= 0x41):
            if hi >= 6: cnt = hi - 2; off = ((c & 0xf) << 8 | rd()) + 2
            elif hi == 5: lo = rd(); cnt = rd() + 14; off = ((c & 0xf) << 8 | lo) + 2
            elif c == 0x41: h = rd(); l = rd(); off = h << 8 | l; h = rd(); l = rd(); cnt = h << 8 | l
            elif c == 0x42: h = rd(); l = rd(); off = h << 8 | l; cnt = rd() + 0x11
            else: cnt = (c & 0xf) + 1; h = rd(); l = rd(); off = h << 8 | l
            for _ in range(cnt): put(buf[di + off])
        elif hi == 4:
            h = rd(); l = rd()
            for _ in range(h << 8 | l): put(rd())
        elif hi == 3:
            cnt = ((c & 0xf) << 8 | rd()) + 0x11
            for _ in range(cnt): put(rd())
        elif hi == 2:
            for _ in range((c & 0xf) + 1): put(rd())
        elif hi == 1:
            cnt = ((c & 0xf) << 8 | rd()) + 0x14; v = rd()
            for _ in range(cnt): put(v)
        else:
            cnt = c + 4; v = rd()
            for _ in range(cnt): put(v)
    return bytes(buf)


def check_windows(rib_file):
    """Verify the 0xFFE0 window rules of the game's decoder (see _ops)."""
    size = struct.unpack_from('<I', rib_file, 4)[0]
    src = rib_file[8:]
    W = 0xffe0
    si, di = len(src) - 1, size - 1
    def rd():
        nonlocal si
        v = src[si]; si -= 1; return v
    while di >= 0 and si < di:
        c = rd(); hi = c >> 4; o = di; dist = None
        if hi >= 6 or hi == 5 or (hi == 4 and c >= 0x41):
            if hi >= 6: cnt = hi - 2; dist = ((c & 0xf) << 8 | rd()) + 2
            elif hi == 5: lo = rd(); cnt = rd() + 14; dist = ((c & 0xf) << 8 | lo) + 2
            elif c == 0x41: h = rd(); l = rd(); dist = h << 8 | l; h = rd(); l = rd(); cnt = h << 8 | l
            elif c == 0x42: h = rd(); l = rd(); dist = h << 8 | l; cnt = rd() + 0x11
            else: cnt = (c & 0xf) + 1; h = rd(); l = rd(); dist = h << 8 | l
        elif hi == 4: h = rd(); l = rd(); cnt = h << 8 | l; si -= cnt
        elif hi == 3: cnt = ((c & 0xf) << 8 | rd()) + 0x11; si -= cnt
        elif hi == 2: cnt = (c & 0xf) + 1; si -= cnt
        elif hi == 1: cnt = ((c & 0xf) << 8 | rd()) + 0x14; rd()
        else: cnt = c + 4; rd()
        if o // W != (o - cnt + 1) // W:
            return 'op at output %d crosses a 64K window' % o
        if dist is not None and (o % W) + dist > W - 1:
            return 'match at output %d reaches outside its window' % o
        di -= cnt
    return None
