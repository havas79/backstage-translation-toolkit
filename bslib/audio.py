"""Sound output through the bundled miniaudio library (bslib/miniaudio/), loaded with ctypes:
no Python packages are needed.

The library combines miniaudio (playback on every system) with Nuked-OPL3, an exact
emulation of the Yamaha OPL2/OPL3 (AdLib) chip.  Here it is used for:

* rendering the AdLib (PLX) music to WAV: music.plx_render_writes() gives the register
  writes of the game's own MUS driver, the emulated chip turns them into samples;
* playing the music live: AdLib songs are synthesised while they play, the digital
  (Sound Blaster, MDH) arrangement is mixed by music.py and streamed.

    from bslib import audio
    if audio.available():
        p = audio.Player()
        p.play_adlib(plx_bytes, loop=True)
        ...
        p.stop()
"""
import array
import ctypes
import os
import platform
import sys
import threading
import time

LIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'miniaudio')
OPL_GAIN = 1.5               # Nuked-OPL3 is half as loud as the OPL2 emulators; the loudest song peaks at 20613 x 1.5

_lib = None
_err = None


def _lib_name():
    m = platform.machine().lower()
    bits64 = sys.maxsize > 2 ** 32
    if sys.platform.startswith('win'):
        arch = 'arm64' if m in ('arm64', 'aarch64') else ('x86_64' if bits64 else 'x86')
        return 'miniaudio-windows-%s.dll' % arch
    if sys.platform == 'darwin':
        return 'miniaudio-macos-%s.dylib' % ('arm64' if m in ('arm64', 'aarch64') else 'x86_64')
    return 'miniaudio-linux-%s.so' % ('aarch64' if m in ('arm64', 'aarch64') else 'x86_64')


def load():
    """The library (ctypes.CDLL) or None; why it failed is in error()."""
    global _lib, _err
    if _lib is not None or _err is not None:
        return _lib
    p = os.path.join(LIB_DIR, _lib_name())
    try:
        lib = ctypes.CDLL(p)
    except OSError as ex:
        _err = '%s: %s' % (os.path.basename(p), ex)
        if sys.platform == 'darwin':
            _err += ' (build it once with: sh %s)' % os.path.join(LIB_DIR, 'src', 'build_macos.sh')
        return None
    I, F, S = ctypes.c_int, ctypes.c_float, ctypes.POINTER(ctypes.c_short)
    for name, res, args in (
            ('miniaudio_stream_open', I, [I, I, I]), ('miniaudio_stream_write', I, [S, I]),
            ('miniaudio_stream_writable', I, []), ('miniaudio_stream_clear', None, []),
            ('miniaudio_stream_underruns', I, []), ('miniaudio_stream_close', None, []),
            ('miniaudio_opl_reset', I, [I]), ('miniaudio_opl_write', None, [I, I]),
            ('miniaudio_opl_set_gain', None, [F]), ('miniaudio_opl_generate', I, [S, I, I]),
            ('miniaudio_opl_stream', I, [I]),
            ('miniaudio_play', I, [ctypes.c_char_p, I]), ('miniaudio_stop', None, []),
            ('miniaudio_set_volume', None, [F]), ('miniaudio_is_playing', I, [])):
        f = getattr(lib, name)
        f.restype = res
        f.argtypes = args
    _lib = lib
    return lib


def available():
    return load() is not None


def error():
    load()
    return _err


# ------------------------------------------------------------------ offline rendering
def schedule(writes, rate):
    """Sample position of every register write.  On a real card each write takes some
    microseconds (the driver waits for the chip), so writes of the same timer tick are
    spread over consecutive samples.  This matters: the driver retriggers notes with
    key off + key on in the same tick, and the chip only starts a new note if it sees
    the key off for at least one sample.  The spread is at most a few milliseconds and
    does not accumulate (positions follow the tick times)."""
    out = []
    last = -1
    for t, _, reg, val in writes:
        p = max(int(t * rate), last + 1)
        out.append((p, reg, val))
        last = p
    return out


def render_opl(writes, total, rate=44100, gain=OPL_GAIN, tail=1.0):
    """16-bit mono PCM for a list of (seconds, tick, reg, value) register writes."""
    lib = load()
    if lib is None:
        raise RuntimeError('audio library not available: %s' % _err)
    lib.miniaudio_opl_reset(rate)
    lib.miniaudio_opl_set_gain(gain)
    sched = schedule(writes, rate)
    nsamp = max(int((total + tail) * rate), (sched[-1][0] + 1) if sched else 0)
    out = (ctypes.c_short * nsamp)()
    base = ctypes.addressof(out)
    done = 0
    for p, reg, val in sched + [(nsamp, None, None)]:
        if p > done:
            lib.miniaudio_opl_generate(ctypes.cast(base + 2 * done, ctypes.POINTER(ctypes.c_short)),
                                       p - done, 1)
            done = p
        if reg is not None:
            lib.miniaudio_opl_write(reg, val)
    return bytes(out)


# ------------------------------------------------------------------ live playback
class Player:
    """Plays one song at a time on the default sound device.  A background thread keeps
    the library's ring buffer filled; stop() ends it."""

    def __init__(self):
        if load() is None:
            raise RuntimeError('audio library not available: %s' % _err)
        self.lib = _lib
        self._thread = None
        self._stop = threading.Event()
        self.rate = None
        self.channels = None
        self.position = 0.0          # seconds played (approximately)
        self.length = 0.0
        self.what = ''

    def _open(self, rate, channels=1):
        if (rate, channels) != (self.rate, self.channels):
            self.lib.miniaudio_stream_close()
            r = self.lib.miniaudio_stream_open(rate, channels, rate // 4)
            if r:
                self.rate = None
                raise RuntimeError('cannot open the sound device (error %d)' % r)
            self.rate, self.channels = rate, channels
        else:
            self.lib.miniaudio_stream_clear()
            for _ in range(100):                     # wait until the audio thread dropped it
                if self.lib.miniaudio_stream_writable():
                    break
                time.sleep(0.005)

    def stop(self):
        self._stop.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(1.0)
        self._thread = None
        if self.rate:
            self.lib.miniaudio_stream_clear()
        self.what = ''

    def close(self):
        self.stop()
        if self.rate:
            self.lib.miniaudio_stream_close()
            self.rate = None

    @property
    def playing(self):
        return self._thread is not None and self._thread.is_alive()

    def _start(self, fn, what, length):
        self.stop()
        self._stop = threading.Event()
        self.what, self.length, self.position = what, length, 0.0
        self._thread = threading.Thread(target=fn, args=(self._stop,), daemon=True)
        self._thread.start()

    # ---- AdLib: synthesised while playing
    def play_adlib(self, plx, loop=True, what='AdLib'):
        from . import music
        writes, total = music.plx_render_writes(plx)
        rate = 44100
        self._open(rate, 1)
        lib = self.lib

        sched = schedule(writes, rate)
        end = max(int((total + 0.5) * rate), sched[-1][0] + 1 if sched else 0)
        queued = rate // 4                            # what sits in the ring buffer

        def run(stop):
            while not stop.is_set():
                lib.miniaudio_opl_reset(rate)
                lib.miniaudio_opl_set_gain(OPL_GAIN)
                pos = 0
                for p, reg, val in sched + [(end, None, None)]:
                    while pos < p and not stop.is_set():
                        n = lib.miniaudio_opl_stream(min(p - pos, 2048))
                        if n == 0:
                            time.sleep(0.01)
                        pos += n
                        self.position = max(0.0, (pos - queued) / rate)
                    if stop.is_set():
                        break
                    if reg is not None:
                        lib.miniaudio_opl_write(reg, val)
                if not loop:
                    break
            self._drain(stop)
        self._start(run, what, total)

    # ---- digital (or any PCM): streamed
    def play_pcm(self, pcm, rate, loop=False, what='digital'):
        """pcm: bytes of signed 16-bit mono samples"""
        self._open(rate, 1)
        a = array.array('h')
        a.frombytes(pcm)
        n = len(a)
        buf = (ctypes.c_short * n).from_buffer(a)
        base = ctypes.addressof(buf)
        lib = self.lib

        def run(stop):
            keep = buf                                # keep the buffer alive
            while not stop.is_set():
                pos = 0
                while pos < n and not stop.is_set():
                    k = lib.miniaudio_stream_write(ctypes.cast(base + 2 * pos, ctypes.POINTER(ctypes.c_short)),
                                                   min(n - pos, 4096))
                    if k == 0:
                        time.sleep(0.01)
                    pos += k
                    self.position = max(0.0, (pos - rate // 4) / rate)
                if not loop:
                    break
            del keep
            self._drain(stop)
        self._start(run, what, n / rate)

    def play_wav(self, data, loop=False, what='wav'):
        rate, pcm = wav_pcm(data)
        self.play_pcm(pcm, rate, loop, what)

    def _drain(self, stop):
        """wait until the queued audio has been played"""
        cap = (self.rate or 1) // 4
        for _ in range(200):
            if stop.is_set() or self.lib.miniaudio_stream_writable() >= cap - 64:
                break
            time.sleep(0.01)


def wav_pcm(data):
    """(rate, signed 16-bit mono PCM) of a WAV file made by music.py / p2l.py"""
    import io
    import wave
    w = wave.open(io.BytesIO(data))
    rate, width, ch = w.getframerate(), w.getsampwidth(), w.getnchannels()
    raw = w.readframes(w.getnframes())
    if width == 1:
        raw = array.array('h', ((b - 128) << 8 for b in raw)).tobytes()
    if ch == 2:
        a = array.array('h')
        a.frombytes(raw)
        raw = array.array('h', ((a[i] + a[i + 1]) // 2 for i in range(0, len(a), 2))).tobytes()
    return rate, raw


def wav_bytes(pcm, rate):
    import io
    import wave
    b = io.BytesIO()
    w = wave.open(b, 'wb')
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(rate)
    w.writeframes(pcm)
    w.close()
    return b.getvalue()
