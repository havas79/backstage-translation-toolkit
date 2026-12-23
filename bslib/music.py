"""Music of 'Backstage' (PSM 2.00 sound system by Norbert Schmidt & Jochen Hess).

Ported from the 'Dunkle Schatten' toolkit: both games use the same sound system and
the very same AdLib driver (PSMDRV.DAT module 5 "MUS"; its register table at 0x5C4 and
F-number table at 0x6D6 are byte-identical), so the sequencer below is unchanged.

Song blob (MUSIC2.DAT, ONGAME.DAT entries 0-7, BSMENU.DAT #1, ADLOGO.DAT #0, OUTRO2.DAT #0):
    +0x00  "MTCVTS PSM 2.00\\0"
    +0x10  u32 offset of the PLX (AdLib) arrangement
    +0x14  8 * u32 offset of the instrument samples ("SM8\\0"), 0 = unused
    +0x34  u32 0
    +0x38  MDH digital (Sound Blaster) arrangement
Unlike Dunkle Schatten (one library file PSMP2L.DAT with shared samples), every song
of Backstage carries its own PLX and samples.

Every song exists twice:

* MDH  - digital arrangement for the Sound Blaster drivers (PSMDRV.DAT modules
         1-4, "DMA").  Each of up to 8 channels plays one fixed sample (one of the
         song's 8 instrument samples); the stream only says "trigger channel c at
         volume step v".  No pitch.
* PLX  - FM arrangement for AdLib / OPL2, played by the "MUS" module of
         PSMDRV.DAT (module 5).  9 melodic channels.

PLX (all offsets relative to "PLX\\0"):
    +0  "PLX\\0"
    +4  u8  speed   timer ticks per row
    +5  u16 tempo   timer rate = PIT divisor (1193182 / tempo Hz), min 0x200
    +7  u16 track[9] offset of each channel's event list (0 = unused)
    instruments: 1 id byte + 11 OPL bytes: C0, mod 20 40 60 80 E0,
                 car 20 40 60 80 E0  (car 40 = KSL|TL, used as channel volume)
    event: u8 flags [operands] u8 delay(rows)
        flags 00 -> end of track (key off).  80 -> no event, delay only.
        01: u16 instrument offset   02: u8 carrier KSL|TL (volume)
        04: key off first           08: u8 note (byte offset into the F-number
        table, i.e. 2*semitone)     10: u16 raw A0/B0 frequency (if no 08)
        20: key on (with 08/10, or alone = retrigger last frequency)
        40: u16 new tempo (only alone with the bits above)

MDH:
    +0 "MDH\\0", +4 u16 0, +6 u16 offset of the stream, +8 u16 channels (1..8)
    +10 channel[n] 8 bytes: u8 0, u8 priority, u16 sample slot (0..7),
        u8 level[4] (volume per velocity step)
    stream bytes:
        00cccvv  trigger channel ccc with level[vv]  (code = byte & 3F < 20)
        01cccvv  wait 1 row, then the same as above
        10nnnnnn wait 2*n rows
        11nnnnnn nnnnnnnn  wait n rows (14 bits)
        20 00    end of song

Samples ("SM8\\0"): u16 0x0100, u16 length, u16 period, u8 PCM (unsigned).
    Playback rate = 1193180 / period Hz.
"""
import struct, io, wave, array
from . import fgroup, rib

PIT = 1193182

# F-number table of the MUS driver (module 5 at 0x6D6): 8 octaves x 12 notes,
# high byte already holds the block bits.
FNUM = [0x157, 0x16b, 0x181, 0x198, 0x1b0, 0x1ca, 0x1e5, 0x202, 0x220, 0x241, 0x263, 0x287]
NOTE_TABLE = [(blk << 10) | f for blk in range(8) for f in FNUM]
MOD_OP = [0x00, 0x01, 0x02, 0x08, 0x09, 0x0a, 0x10, 0x11, 0x12]
CAR_OP = [0x03, 0x04, 0x05, 0x0b, 0x0c, 0x0d, 0x13, 0x14, 0x15]


def sample_rate(period):
    return PIT / period if period else 11025


# --------------------------------------------------------------------------- PLX
def plx_parse(b, nch=9):
    if b[:4] != b'PLX\0':
        raise ValueError('not PLX')
    speed = b[4]
    tempo = struct.unpack_from('<H', b, 5)[0]
    offs = struct.unpack_from('<%dH' % nch, b, 7)
    tracks = []
    for o in offs:
        ev = []
        p = o
        while o:
            f = b[p]; p += 1
            e = {'flags': f}
            if f == 0:
                ev.append(e)
                break
            if f != 0x80:
                if f & 1:
                    e['ins'] = struct.unpack_from('<H', b, p)[0]; p += 2
                if f & 2:
                    e['vol'] = b[p]; p += 1
                if f & 4:
                    e['keyoff'] = True
                if f & 8:
                    e['note'] = b[p]; p += 1
                elif f & 0x10:
                    e['freq'] = struct.unpack_from('<H', b, p)[0]; p += 2
                if f & 0x38:
                    e['keyon'] = bool(f & 0x20)
                rest = f & 0xc0
                if rest == 0x40:
                    e['tempo'] = struct.unpack_from('<H', b, p)[0]; p += 2
                elif rest:
                    e['bad'] = True          # driver stops the channel here
                    ev.append(e)
                    break
            e['delay'] = b[p]; p += 1
            ev.append(e)
        tracks.append(ev)
    return dict(speed=speed, tempo=tempo, offsets=offs, tracks=tracks)


def plx_instrument(b, off):
    r = b[off + 1:off + 12]
    return dict(id=b[off], c0=r[0], mod=list(r[1:6]), car=list(r[6:11]))


# register shadow of the MUS driver as stored in PSMDRV.DAT (module 5 at 0x5C4);
# the driver writes every entry that is not FF when it initialises the card and
# afterwards only writes registers whose value changes.
OPL_INIT = bytes.fromhex(
    'ff20000000ffffff40ffffffffffffffffffffffffffffffffffffffffffffff'
    '000000000000ffff000000000000ffff000000000000ffffffffffffffffffff'
    '3f3f3f3f3f3fffff3f3f3f3f3f3fffff3f3f3f3f3f3fffffffffffffffffffff'
    'eeeeeeeeeeeeffffeeeeeeeeeeeeffffeeeeeeeeeeeeffffffffffffffffffff'
    'eeeeeeeeeeeeffffeeeeeeeeeeeeffffeeeeeeeeeeeeffffffffffffffffffff'
    'fefefefefefefe5702ffffffffffffff1f1f1f1f1f1f1f090effffffff00ffff'
    '000000000000000000ffffffffffffffffffffffffffffffffffffffffffffff'
    '000000000000ffff000000000000ffff000000000000ffffffffffffffffffff')


def plx_render_writes(b, max_rows=100000):
    """Re-implementation of the MUS driver's sequencer (checked register-for-register
    against the original driver code run in an emulator).
    Returns (list of (seconds, tick, reg, value), total seconds).  Tick 0 holds the
    card initialisation; row r is processed at timer tick (r+1)*speed."""
    P = plx_parse(b)
    speed, tempo = P['speed'], P['tempo']
    out = []
    shadow = bytearray(OPL_INIT)
    t, tick = 0.0, 0

    def w(reg, val, force=False):
        if force or shadow[reg] != val:
            shadow[reg] = val
            out.append((t, tick, reg, val))
    for reg in range(256):
        if OPL_INIT[reg] != 0xff:
            w(reg, OPL_INIT[reg], True)
    pos = [0 if tr else None for tr in P['tracks']]
    wait = [0] * 9
    freq = [0] * 9
    level = [None] * 9
    row = 0
    while row < max_rows:
        for _ in range(speed):                 # timer ticks until the next row
            t += max(tempo, 0x200) / PIT
            tick += 1
        active = 0
        for ch in range(8, -1, -1):
            tr = P['tracks'][ch]
            if pos[ch] is None:
                continue
            active += 1
            if row < wait[ch]:
                continue
            e = tr[pos[ch]]; pos[ch] += 1
            f = e['flags']
            if f == 0 or e.get('bad'):
                pos[ch] = None
                w(0xb0 + ch, shadow[0xb0 + ch] & 0xdf)
                continue
            if 'ins' in e:
                ins = plx_instrument(b, e['ins'])
                w(0xc0 + ch, ins['c0'])
                for r, v in zip((0x20, 0x40, 0x60, 0x80, 0xe0), ins['mod']):
                    w(r + MOD_OP[ch], v)
                level[ch] = ins['car'][1]
                for r, v in zip((0x20, 0x60, 0x80, 0xe0), ins['car'][:1] + ins['car'][2:]):
                    w(r + CAR_OP[ch], v)
            if 'vol' in e:
                level[ch] = e['vol']
            if e.get('keyoff'):
                w(0xb0 + ch, shadow[0xb0 + ch] & 0xdf)
            if f & 0x38:
                if 'note' in e:
                    fr = NOTE_TABLE[(e['note'] >> 1) % len(NOTE_TABLE)]
                elif 'freq' in e:
                    fr = e['freq']
                else:
                    fr = freq[ch]
                freq[ch] = fr
                on = (shadow[0xb0 + ch] | f) & 0x20
                w(0xa0 + ch, fr & 0xff)
                w(0xb0 + ch, ((fr >> 8) & 0x1f) | on)
            if 'tempo' in e:
                tempo = e['tempo']
            wait[ch] += e.get('delay', 0)
        # the volume pass at the end of every tick writes the carrier levels
        for ch in range(8, -1, -1):
            if pos[ch] is not None and level[ch] is not None:
                w(0x40 + CAR_OP[ch], level[ch])
        if not active:
            break
        row += 1
    return out, t


def plx_to_dro(b):
    """DOSBox Raw OPL v2.0 file - plays in most AdLib players (e.g. foo_adplug)."""
    writes, total = plx_render_writes(b)
    regs = sorted({r for _, _, r, _ in writes})
    cmap = {r: i for i, r in enumerate(regs)}
    body = bytearray()
    SHORT, LONG = 0xfe, 0xff
    last = 0
    pairs = 0
    for t, _, r, v in writes:
        ms = int(round(t * 1000))
        d = ms - last
        while d > 0:
            if d > 256:
                n = min(d // 256, 256)
                body += bytes([LONG, n - 1]); d -= n * 256
            else:
                body += bytes([SHORT, d - 1]); d = 0
            pairs += 1
        last = ms
        body += bytes([cmap[r], v]); pairs += 1
    hdr = b'DBRAWOPL' + struct.pack('<HHIIBBBBBB', 2, 0, pairs, int(total * 1000), 0, 0, 0,
                                     SHORT, LONG, len(regs)) + bytes(regs)
    return hdr + bytes(body)


def plx_to_wav(b, rate=44100):
    """Render the AdLib arrangement to WAV with the bundled audio library (Nuked-OPL3,
    see audio.py).  Without the library, pyopl (pip install pyopl) is used if present."""
    from . import audio
    if audio.available():
        writes, total = plx_render_writes(b)
        return _wav(audio.render_opl(writes, total, rate), rate, 2)
    import pyopl
    writes, total = plx_render_writes(b)
    opl = pyopl.opl(rate, 2, 1)
    pcm = bytearray()
    done = 0
    i = 0
    nsamp = int((total + 1.0) * rate)
    while done < nsamp:
        while i < len(writes) and int(writes[i][0] * rate) <= done + 1:
            opl.writeReg(writes[i][2], writes[i][3]); i += 1
        nxt = int(writes[i][0] * rate) if i < len(writes) else nsamp
        n = max(2, min(nxt - done, 512, nsamp - done))
        buf = bytearray(n * 2)
        opl.getSamples(buf)
        pcm += buf
        done += n
    return _wav(bytes(pcm), rate, 2)


# --------------------------------------------------------------------------- MDH
def mdh_parse(b):
    if b[:4] != b'MDH\0':
        raise ValueError('not MDH')
    _, seq, nch = struct.unpack_from('<HHH', b, 4)
    chans = []
    for c in range(nch):
        prio, slot = struct.unpack_from('<xBH', b, 10 + 8 * c)
        chans.append(dict(priority=prio, slot=slot, levels=list(b[14 + 8 * c:18 + 8 * c])))
    p, t, ev = seq, 0, []
    while p < len(b):
        x = b[p]; p += 1
        if x & 0x80:
            if x & 0x40:
                t += ((x & 0x3f) << 8) | b[p]; p += 1
            else:
                t += 2 * (x & 0x3f)
            continue
        if x & 0x40:
            t += 1
        code = x & 0x3f
        if code >= 0x20:
            break                            # 20 00 = end (anything else stops too)
        ev.append((t, code >> 2, code & 3))
    return dict(channels=chans, events=ev, rows=t)


def mdh_render(mtcv, plx, samples, rate=22050, tail=2.0):
    """The digital (Sound Blaster) arrangement mixed to mono float samples.
    Returns (array of floats in about -1..1, length of one pass in samples)."""
    M = mdh_parse(mtcv[0x38:])
    P = plx_parse(plx)
    # The MUS driver is the clock for the digital music as well: it runs the PLX
    # sequencer (silently when there is no AdLib) and, one timer tick before each
    # row, asks the digital driver for the next MDH events.  MDH row u therefore
    # plays at timer tick u*speed-1, at the PLX tempo (incl. its tempo changes).
    tchanges = []
    for tr in P['tracks']:
        r = 0
        for e in tr:
            if 'tempo' in e:
                tchanges.append(((r + 1) * P['speed'], e['tempo']))
            r += e.get('delay', 0)
    tchanges.sort()
    def tick_time(k):
        t, cur, last = 0.0, P['tempo'], 0
        for kk, tp in tchanges:
            if kk >= k:
                break
            t += (kk - last) * cur / PIT; last, cur = kk, tp
        return t + (k - last) * cur / PIT
    def row_time(r):
        return tick_time(max(0, r * P['speed'] - 1))
    smp = []
    for s in samples:
        s = s or b''
        if s[:4] == b'SM8\0':
            ln, per = struct.unpack_from('<HH', s, 6)
            smp.append((s[10:10 + ln], sample_rate(per)))
        else:
            smp.append((b'', 1))
    length = int(row_time(M['rows']) * rate)
    total = row_time(M['rows']) + tail
    n = int(total * rate)
    mix = array.array('f', bytes(4 * n))
    evs = M['events']
    for k, (row, ch, v) in enumerate(evs):
        if ch >= len(M['channels']):
            continue
        c = M['channels'][ch]
        data, sr = smp[c['slot']]
        if not data:
            continue
        start = int(row_time(row) * rate)
        stop = n
        for row2, ch2, _ in evs[k + 1:]:       # retrigger on the same channel cuts
            if ch2 == ch:
                stop = int(row_time(row2) * rate); break
        g = c['levels'][v] / 256.0          # mixer: sample * level >> 8
        step = sr / rate
        pos = 0.0
        i = start
        L = len(data)
        while i < stop and pos < L - 1:
            a = data[int(pos)]
            mix[i] += (a - 128) / 128.0 * g
            pos += step; i += 1
    return mix, length


def mdh_to_wav(mtcv, plx, samples, rate=22050):
    mix, _ = mdh_render(mtcv, plx, samples, rate)
    peak = max(1.0, max(abs(x) for x in mix))    # the driver clips; we scale instead
    pcm = array.array('h', (int(x / peak * 32000) for x in mix))
    return _wav(pcm.tobytes(), rate, 2)


def _wav(pcm, rate, width):
    buf = io.BytesIO()
    w = wave.open(buf, 'wb')
    w.setnchannels(1); w.setsampwidth(width); w.setframerate(rate)
    w.writeframes(pcm); w.close()
    return buf.getvalue()


# --------------------------------------------------------------------------- Backstage songs
SONG_SOURCES = [
    ('ADLOGO.DAT', 0, 'Title / "The Art Department" logo'),
    ('BSMENU.DAT', 1, 'Main menu'),
    ('MUSIC2.DAT', None, 'MUSIC2.DAT'),
] + [('ONGAME.DAT', i, 'In-game song %d' % (i + 1)) for i in range(8)] + [
    ('OUTRO2.DAT', 0, 'Ending'),
]
SFX_SOURCES = [('SAMPLE.DAT', i) for i in range(9)] + [('BSMENU.DAT', 0)]


def parse_song(b):
    """MTCVTS blob -> dict(mtcv, plx, samples[8] (SM8 bytes or None))."""
    if b[:16] != b'MTCVTS PSM 2.00\0':
        raise ValueError('not a PSM song')
    plx_off = struct.unpack_from('<I', b, 0x10)[0]
    soffs = struct.unpack_from('<8I', b, 0x14)
    samples = []
    for o in soffs:
        if not o:
            samples.append(None); continue
        ln = struct.unpack_from('<H', b, o + 6)[0]
        samples.append(bytes(b[o:o + 10 + ln]))
    plx_end = min([o for o in soffs if o > plx_off] + [len(b)])
    return dict(mtcv=bytes(b), plx=bytes(b[plx_off:plx_end]), samples=samples)


def _entry(game, fname, idx):
    data = game.payload(fname)
    if idx is None:
        return data
    return rib.unpack_file(fgroup.parse(data)[idx])


def songs(game):
    """Yield (label, source, song dict) for every song of the game (project.Game)."""
    for fname, idx, label in SONG_SOURCES:
        try:
            b = _entry(game, fname, idx)
            s = parse_song(b)
        except Exception:
            continue
        src = fname if idx is None else '%s #%d' % (fname, idx)
        yield label, src, s


def sound_effects(game):
    """Yield (label, SM8 bytes) for the sound effects."""
    for fname, idx in SFX_SOURCES:
        try:
            b = _entry(game, fname, idx)
        except Exception:
            continue
        if b[:4] == b'SM8\0':
            yield '%s #%d' % (fname, idx), b


def sm8_info(s):
    ln, per = struct.unpack_from('<HH', s, 6)
    return ln, sample_rate(per)


def sm8_to_wav(s):
    """SM8 sample -> 8-bit WAV bytes."""
    ln, per = struct.unpack_from('<HH', s, 6)
    return _wav(s[10:10 + ln], int(round(sample_rate(per))), 1)


def song_length(s):
    return plx_render_writes(s['plx'])[1]
