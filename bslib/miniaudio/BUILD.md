# miniaudio: the toolkit's audio library

`src/miniaudio.c` is a small wrapper around three libraries. It has file-playback functions, streaming functions and OPL synthesis functions. The libraries are:

* **miniaudio** 0.11.26 and **stb_vorbis**. Their authors released both into the public domain, or under MIT No Attribution (see `src/miniaudio/LICENSE`).
* **Nuked-OPL3** by Nuke.YKT (`src/nuked/`, GNU LGPL 2.1 or later, see `src/nuked/LICENSE`). It emulates the Yamaha OPL2/OPL3 (AdLib) chip cycle by cycle.

`bslib/audio.py` loads the library with Python's `ctypes`, so nothing has to be installed. Nuked-OPL3 is under the LGPL, so the library as a whole is distributed under the LGPL terms. Its complete source is in `src/`, and anyone can rebuild it with the commands below.

The wrapper came from the "bc_audio" library of another game's tools. For this toolkit it was renamed: the functions and files are `miniaudio_*` / `miniaudio-*`. All binaries in this folder were built from the source in `src/`.

| File | System |
|---|---|
| `miniaudio-windows-x86_64.dll` | Windows, 64-bit Python |
| `miniaudio-windows-x86.dll` | Windows, 32-bit Python |
| `miniaudio-windows-arm64.dll` | Windows on ARM |
| `miniaudio-linux-x86_64.so` | Linux (glibc 2.17 or newer) |
| `miniaudio-linux-aarch64.so` | Linux on ARM (Raspberry Pi OS 64-bit and others) |
| `miniaudio-macos-*.dylib` | macOS: build it yourself, see below |

## Functions

| Function | Purpose |
|---|---|
| `int miniaudio_opl_reset(int sample_rate)` | (Re)initialises the emulated chip for the given output rate. Returns 0 on success. |
| `void miniaudio_opl_write(int reg, int value)` | Writes a chip register (0x000–0x1ff) at the current sample position. |
| `void miniaudio_opl_set_gain(float gain)` | Sets the output gain (default 1.0, clipped to 16 bits). |
| `int miniaudio_opl_generate(short *out, int frames, int channels)` | Renders frames (1 or 2 channels) into `out`. |
| `int miniaudio_opl_stream(int frames)` | Renders up to `frames` frames straight into the streaming ring buffer, only as many as fit. Returns how many it rendered. |
| `int miniaudio_stream_open(int sample_rate, int channels, int buffer_frames)` | Opens the default playback device (signed 16-bit) with a ring buffer. Returns 0 on success. |
| `int miniaudio_stream_write(const short *frames, int frame_count)` | Queues interleaved frames and returns how many fitted. Never blocks. |
| `int miniaudio_stream_writable(void)` | Free space in the ring buffer, in frames. |
| `void miniaudio_stream_clear(void)` | Drops all queued audio. |
| `int miniaudio_stream_underruns(void)` | How many device callbacks ran out of data. |
| `void miniaudio_stream_close(void)` | Stops and frees the device. |
| `int miniaudio_play(const char *utf8_path, int loop)`, `miniaudio_play_w`, `miniaudio_stop`, `miniaudio_set_volume`, `miniaudio_is_playing` | Play a WAV, MP3, FLAC or OGG file. |

The chip and the ring buffer belong to one host thread: call write, writable, clear and the OPL functions from the same thread.

**Timing of register writes.** The game's driver retriggers a note by writing key-off and key-on in the same timer tick. A real card needs some microseconds per write, so the chip sees the key off for at least one sample and restarts the note. `audio.schedule()` therefore puts each write at least one sample after the previous one. Without that, Nuked-OPL3 (correctly) does not retrigger, and many notes fade out.

## Building

The binaries were cross-compiled with Zig 0.13. `pip install ziglang==0.13.0` provides it as `python -m ziglang cc`. Run these from `src/`:

```
zig cc -target x86_64-windows-gnu   -O2 -shared -s -o ../miniaudio-windows-x86_64.dll miniaudio.c
zig cc -target x86-windows-gnu      -O2 -shared -s -o ../miniaudio-windows-x86.dll    miniaudio.c
zig cc -target aarch64-windows-gnu  -O2 -shared -s -o ../miniaudio-windows-arm64.dll  miniaudio.c
zig cc -target x86_64-linux-gnu.2.17  -O2 -shared -fPIC -fvisibility=hidden -s -o ../miniaudio-linux-x86_64.so  miniaudio.c -lpthread -lm -ldl
zig cc -target aarch64-linux-gnu.2.17 -O2 -shared -fPIC -fvisibility=hidden -s -o ../miniaudio-linux-aarch64.so miniaudio.c -lpthread -lm -ldl
```

**macOS** needs Apple's CoreAudio headers, which come only with Apple's tools, so there is no prebuilt file. On a Mac with the Xcode command-line tools, run `sh src/build_macos.sh` once. It writes `miniaudio-macos-arm64.dylib` or `miniaudio-macos-x86_64.dylib` into this folder.
