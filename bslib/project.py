"""Translation project: export game assets to an editable folder, rebuild game files.

Project folder layout
    project.json            settings (game title, created-with version)
    orig/                   pristine copy of the game (XP00.EXE unpacked as orig/XP00_UNPACKED.EXE)
    text/texts.json         every translatable string (source + translation)
    images/<FILE>/...png    every bitmap (RGBA PNG, alpha = transparent sprite pixel)
    images/manifest.json    bookkeeping for the images
    fonts/<FILE>_<n>.png    font sheets (+ .json metrics)
"""
import hashlib
import json
import os
import shutil
import struct


from . import dialog, exe, fgroup, gfx, rib
from .pngimage import Image, encode as png_encode

VERSION = 1
GAME_FILES_TEXT = ['DIALOG.DAT'] + ['LEVL%02d.DAT' % i for i in range(13)]
FONT_FILES = {'BIGFNT.DAT': [0, 1], 'CMBFNT.DAT': [0]}

SPEAKER = {0: 'player (choice/line)', 1: 'player (comment)', 2: 'other character'}

# glyph colour ramp used in font sheets (value -> RGB)
FONT_RAMP = [(255, 255, 255), (200, 200, 255), (150, 150, 235), (110, 110, 210), (75, 75, 175),
             (45, 45, 140), (255, 200, 120), (255, 140, 60), (200, 90, 30), (120, 50, 20),
             (120, 255, 120), (60, 200, 60), (30, 140, 30), (255, 255, 0), (0, 255, 255), (255, 0, 0)]
FONT_OUTSIDE = (255, 0, 255)   # outside of the glyph box
FONT_BOX = (32, 32, 32)        # inside the glyph box, but transparent


def _json_dump(obj, path):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def _json_load(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def _sha(b):
    return hashlib.sha1(b).hexdigest()[:16]


# =====================================================================  game access
class Game:
    """Read-only access to an (original) game directory."""
    def __init__(self, root):
        self.root = root
        self.res = os.path.join(root, 'RESOURCE')
        self._cache = {}

    def path(self, name):
        return os.path.join(self.res, name)

    def raw(self, name):
        with open(self.path(name), 'rb') as f:
            return f.read()

    def payload(self, name):
        if name not in self._cache:
            d = self.raw(name)
            self._cache[name] = (d[:4] == b'RIB\0', rib.unpack_file(d))
        return self._cache[name][1]

    def entries(self, name):
        return fgroup.parse(self.payload(name))

    def resource_files(self):
        return sorted(f for f in os.listdir(self.res) if f.upper().endswith('.DAT'))


def base_palette(game):
    pal = gfx.Palette()
    try:
        lev = game.entries('LEVL00.DAT')[3]
        cols, _, _ = gfx.parse_tileset(lev)
        pal.apply(0, cols)
    except Exception:
        pass
    for name, idx in (('PANELS.DAT', 0), ('BIGFNT.DAT', 2), ('CMBFNT.DAT', 1)):
        try:
            pal.apply(game.entries(name)[idx])
        except Exception:
            pass
    return pal


def palette_for(game, fname, entries, idx, base):
    """Palette for top-level entry `idx` of file `fname`."""
    pal = base.copy()
    allowed = set()
    if fname.startswith('LEVL') and gfx.is_tileset(entries[3]):
        cols, _, _ = gfx.parse_tileset(entries[3])
        pal.apply(0, cols)
        allowed |= set(range(len(cols)))
        return pal, allowed
    pals = [i for i, e in enumerate(entries) if gfx.is_palette(e)]
    if pals:
        after = [i for i in pals if i > idx]
        before = [i for i in pals if i < idx]
        pick = after[0] if after else (before[-1] if before else pals[0])
        # apply the others first, the picked one last
        for i in pals:
            if i != pick:
                pal.apply(entries[i])
        pal.apply(entries[pick])
        first, cols = gfx.parse_palette(entries[pick])
        allowed |= set(range(first, first + len(cols)))
    return pal, allowed


# =====================================================================  image helpers
TRANSPARENT_SHOWN = (255, 0, 255)       # colour of the transparent index in exported PNGs


def bitmap_to_png(bm, pal, path=None, allowed=()):
    """Return the picture as an 8-bit paletted PNG (and write it to `path` if given).
    The PNG carries the game's 256-colour palette for this picture, so every pixel
    keeps its exact palette index. Transparent pixels (sprites) get an index the
    picture does not use and does not own; that entry is shown as magenta and
    marked fully transparent (tRNS)."""
    used = set(p for p in bm.pixels if p >= 0)
    cols = list(pal.cols)
    trans = None
    if gfx.TRANSPARENT in bm.pixels:
        free = [i for i in range(255, -1, -1) if i not in used and i not in allowed]
        free = free or [i for i in range(255, -1, -1) if i not in used]
        trans = free[0]
        cols[trans] = TRANSPARENT_SHOWN
    idx = bytes(trans if p < 0 else p for p in bm.pixels)
    data = png_encode(Image('P', (bm.w, bm.h), idx, cols), transparency=trans)
    if path:
        with open(path, 'wb') as f:
            f.write(data)
    return data


def _write_original(proj_dir, rel, data):
    """Keep a pristine copy under originals/ (used by 'Revert to original')."""
    p = os.path.join(proj_dir, 'originals', rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'wb') as f:
        f.write(data)


def _same_pixels(png_a, png_b):
    from .pngimage import decode
    try:
        a, b = decode(png_a).convert('RGBA'), decode(png_b).convert('RGBA')
        if a.size != b.size:
            return False
        if a.data == b.data:
            return True
        # the colour of a fully transparent pixel does not matter (older exports
        # stored black there, indexed exports the magenta transparent entry)
        for pa, pb in zip(a.getdata(), b.getdata()):
            if pa != pb and not (pa[3] < 128 and pb[3] < 128):
                return False
        return True
    except Exception:
        return False


def _write_keep_edits(path, data, stats):
    """Write `data` unless the user already has an edited file at `path`."""
    if os.path.exists(path):
        with open(path, 'rb') as f:
            cur = f.read()
        if cur != data and not _same_pixels(cur, data):
            stats['kept'] += 1
            return
    with open(path, 'wb') as f:
        f.write(data)


def png_to_indices(path, orig_bm, pal, allowed, transparent_ok, notes=None):
    """Convert an edited PNG back to palette indices.

    Paletted PNG whose palette still matches the game's: every index is taken
    exactly as painted (the transparent index becomes a transparent pixel).
    Otherwise (RGB/RGBA, or an editor reordered/changed the palette): unchanged
    pixels keep their original index and changed pixels get the nearest colour
    among `allowed` indices. Remarks are appended to `notes`."""
    notes = notes if notes is not None else []
    src = Image.open(path)
    if src.size != (orig_bm.w, orig_bm.h):
        raise ValueError('%s: size changed from %dx%d to %dx%d (size changes are not supported)'
                         % (path, orig_bm.w, orig_bm.h, src.width, src.height))
    cols = pal.cols
    if src.mode == 'P':
        tr = src.info.get('transparency')
        if isinstance(tr, int):
            clear = {tr}
        elif isinstance(tr, (bytes, bytearray)):
            clear = {i for i, a in enumerate(tr) if a < 128}
        else:
            clear = set()
        plte = list(src.palette)
        used = set(src.data)
        bad = [i for i in used - clear if i >= len(plte) or tuple(plte[i]) != tuple(cols[i])]
        if not bad:
            own = set(allowed) | set(p for p in orig_bm.pixels if p >= 0)
            out = []
            for p, v in zip(orig_bm.pixels, src.data):
                if v in clear:
                    out.append(gfx.TRANSPARENT if transparent_ok else (p if p >= 0 else 0))
                else:
                    out.append(v)
            if clear and not transparent_ok and any(v in clear and p >= 0
                                                    for p, v in zip(orig_bm.pixels, src.data)):
                notes.append('transparent pixels are not possible here; the original pixels were kept')
            foreign = sorted(set(v for v in src.data if v not in clear) - own)
            if foreign:
                notes.append('uses palette entries %s that belong to other game files; they may show '
                             'other colours where those files load a different palette' % _short_list(foreign))
            return out
        notes.append('its palette was changed by the image editor (entries %s differ), so changed '
                     'pixels were matched to the nearest game colour' % _short_list(bad))
    elif src.mode in ('RGB', 'RGBA'):
        notes.append('was saved as %s, not indexed, so changed pixels were matched to the nearest '
                     'game colour' % src.mode)
    im = src.convert('RGBA')
    allowed = sorted(set(allowed) | set(p for p in orig_bm.pixels if p >= 0))
    cache = {}
    out = []
    for p, (r, g, b, a) in zip(orig_bm.pixels, im.getdata()):
        if a < 128:
            out.append(gfx.TRANSPARENT if transparent_ok else (p if p >= 0 else 0))
            continue
        if p >= 0 and cols[p] == (r, g, b):
            out.append(p); continue
        key = (r, g, b)
        if key not in cache:
            cache[key] = min(allowed, key=lambda i: (cols[i][0] - r) ** 2 + (cols[i][1] - g) ** 2
                             + (cols[i][2] - b) ** 2)
        out.append(cache[key])
    return out


def _short_list(nums, n=10):
    nums = sorted(nums)
    return ', '.join(map(str, nums[:n])) + (', ...' if len(nums) > n else '')


# =====================================================================  font sheets
def font_to_sheet(font, path_png=None, path_json=None):
    """Return (png_bytes, json_bytes); write them if paths are given."""
    glyphs = font.glyphs
    maxw = max([g.w for g in glyphs if g] + [8])
    maxh = max([g.h for g in glyphs if g] + [font.height])
    cw, ch = maxw + 6, maxh + 4
    cols = 16
    rows = (len(glyphs) + cols - 1) // cols
    im = Image.new('RGB', (cols * cw, rows * ch), FONT_OUTSIDE)
    px = im.load()
    for k, g in enumerate(glyphs):
        if not g:
            continue
        x0, y0 = (k % cols) * cw, (k // cols) * ch
        for y in range(g.h):
            for x in range(g.w):
                v = g.pixels[y * g.w + x]
                px[x0 + x, y0 + y] = FONT_BOX if v < 0 else FONT_RAMP[v % len(FONT_RAMP)]
    png = png_encode(im)
    meta = {'first_char': font.first, 'count': len(font.glyphs), 'line_height': font.height,
            'unknown_a': font.a, 'cell_w': cw, 'cell_h': ch, 'columns': cols,
            'help': 'Each cell holds one character, starting with first_char, 16 per row. '
                    'Magenta = outside the glyph. The glyph box (width x height) is the area '
                    'from the top-left corner of the cell that is not magenta; dark grey '
                    '(32,32,32) = transparent pixel inside the box. Other colours are glyph '
                    'pixels (white = colour 0, the further ramp colours are shading values).',
            'ramp': FONT_RAMP}
    js = json.dumps(meta, ensure_ascii=False, indent=1).encode('utf-8')
    if path_png:
        open(path_png, 'wb').write(png)
    if path_json:
        open(path_json, 'wb').write(js)
    return png, js


def sheet_to_font(orig_font, path_png, path_json):
    meta = _json_load(path_json)
    im = Image.open(path_png).convert('RGB')
    px = im.load()
    cw, ch, cols = meta['cell_w'], meta['cell_h'], meta['columns']
    ramp = [tuple(c) for c in meta.get('ramp', FONT_RAMP)]
    glyphs = []
    n = len(orig_font.glyphs)
    for k in range(n):
        x0, y0 = (k % cols) * cw, (k // cols) * ch
        w = h = 0
        for y in range(ch):
            for x in range(cw):
                if x0 + x < im.width and y0 + y < im.height and px[x0 + x, y0 + y] != FONT_OUTSIDE:
                    w = max(w, x + 1); h = max(h, y + 1)
        if w == 0:
            glyphs.append(None); continue
        pix = []
        for y in range(h):
            for x in range(w):
                c = px[x0 + x, y0 + y]
                if c == FONT_OUTSIDE or c == FONT_BOX:
                    pix.append(gfx.TRANSPARENT)
                elif c in ramp:
                    pix.append(ramp.index(c))
                else:
                    pix.append(min(range(len(ramp)), key=lambda i: sum((a - b) ** 2 for a, b in zip(ramp[i], c))))
        og = orig_font.glyphs[k]
        if og is not None and og.w == w and og.h == h and og.pixels == pix:
            glyphs.append(og)          # unchanged: keep original encoding
        else:
            glyphs.append(gfx.Bitmap(w, h, pix, 'rle'))
    f = gfx.Font(orig_font.first, meta.get('unknown_a', orig_font.a),
                 meta.get('line_height', orig_font.height), glyphs, [1 if g else 0 for g in glyphs])
    return f


# =====================================================================  text extraction
def text_entries(game, exe_bytes):
    out = []
    # dialogue blocks
    for fname in GAME_FILES_TEXT:
        if not os.path.exists(game.path(fname)):
            continue
        ents = game.entries(fname)
        if fname == 'DIALOG.DAT':
            blocks = [('%d' % i, b) for i, b in enumerate(ents)]
        else:
            blocks = [('2.%d' % i, b) for i, b in enumerate(fgroup.parse(ents[2]))]
        for bid, blob in blocks:
            nodes = dialog.parse(blob)
            for k, nd in enumerate(nodes):
                if nd['text'] is None:
                    continue
                txt = dialog.to_text(nd['text'])
                out.append({'id': '%s/%s/%d' % (fname, bid, k), 'file': fname, 'source': txt,
                            'translation': '', 'font': 'CMBFNT.DAT/0',
                            'speaker': SPEAKER.get(nd['type'], 'type %d' % nd['type']),
                            'next': nd['list'], 'note': ''})
    # executable
    et = exe.ExeText(exe_bytes)
    for e in et.entries:
        t = e['text'].decode('cp437')
        fmt = ''
        if e['mode'] == 'reloc' and t and t[0] in 'fuc':
            fmt = {'f': 'justified', 'u': 'left aligned (last line of paragraph)', 'c': 'centered'}[t[0]]
        note = ''
        if e['mode'] == 'inplace':
            note = 'Fixed slot: at most %d bytes.' % len(e['text'])
        if fmt:
            note += ' First character is a layout code (%s), keep it.' % fmt
        if t and t[0] in '#*?^%' and e['mode'] == 'reloc':
            note += ' First character is a credits layout code, keep it.'
        out.append({'id': 'XP00.EXE/%04X' % e['off'], 'file': 'XP00.EXE',
                    'source': t.replace('\r\n', '{crlf}'), 'translation': '',
                    'font': _exe_font(t, e['mode'], e['off']),
                    'speaker': 'program text', 'next': None,
                    'max_bytes': len(e['text']) if e['mode'] == 'inplace' else None,
                    'note': note.strip()})
    return out


def _exe_font(t, mode, off=None):
    """The font the game draws an executable string with (see gamepreview)."""
    if off is not None and 0x1680 <= off < 0x1836:
        return 'BIGFNT.DAT/0'                   # joystick set-up screens
    if mode == 'reloc' and t[:1] in ('#', '%', '^'):
        return 'BIGFNT.DAT/1'                   # credits: headings, LIVECLUB, The Art Department
    if mode == 'reloc' and t[:1] in ('*', '?'):
        return 'BIGFNT.DAT/0'                   # credits: names, small headings
    if mode == 'reloc' or 'Vornamen' in t:
        return 'CMBFNT.DAT/0'
    return 'console'


def exe_offset(entry):
    return int(entry['id'].split('/')[1], 16)


def exe_font(entry):
    """Font of an XP00.EXE entry, worked out from the original text (projects made
    by older versions stored a few credits lines with the wrong font)."""
    if entry.get('font') == 'console':
        return 'console'
    mode = 'inplace' if entry.get('max_bytes') is not None else 'reloc'
    return _exe_font(entry['source'].replace('{crlf}', '\r\n'), mode, exe_offset(entry))


def layout_code(entry):
    """The layout character an XP00.EXE screen line starts with ('' if none):
    f/u/c on help and advert pages, # % ^ * ? in the credits."""
    if entry.get('file') != 'XP00.EXE' or entry.get('max_bytes') is not None:
        return ''
    c = entry['source'][:1]
    off = exe_offset(entry)
    if 0x1836 <= off < 0x1A1E and c in '#%^*?':
        return c
    if 0x0935 <= off < 0x1680 and c in 'fuc':
        return c
    return ''


# preview width limits (pixels) per font usage
WIDTH_LIMIT = {'dialog': 224, 'screen': 300}


def exe_text_to_bytes(s):
    s = s.replace('{crlf}', '\r\n')
    return s.encode('cp437')


# =====================================================================  export
def export(game_dir, proj_dir, log=print):
    game = Game(game_dir)
    os.makedirs(proj_dir, exist_ok=True)
    orig = os.path.join(proj_dir, 'orig')
    if not os.path.exists(orig):
        log('Copying original game files ...')
        shutil.copytree(game_dir, orig)
    game = Game(orig)
    exe_path = os.path.join(orig, 'XP00.EXE')
    unp_path = os.path.join(orig, 'XP00_UNPACKED.EXE')
    if not os.path.exists(unp_path):
        data = open(exe_path, 'rb').read()
        if exe.is_packed(data):
            log('Unpacking XP00.EXE ...')
            data = exe.unpack(data)
        open(unp_path, 'wb').write(data)
    exe_bytes = open(unp_path, 'rb').read()

    # ---- text
    os.makedirs(os.path.join(proj_dir, 'text'), exist_ok=True)
    tpath = os.path.join(proj_dir, 'text', 'texts.json')
    entries = text_entries(game, exe_bytes)
    if os.path.exists(tpath):
        old = {e['id']: e for e in _json_load(tpath)}
        for e in entries:
            if e['id'] in old:
                e['translation'] = old[e['id']].get('translation', '')
                e['note'] = old[e['id']].get('note', e['note']) or e['note']
    _json_dump(entries, tpath)
    log('Exported %d text entries -> %s' % (len(entries), tpath))

    # ---- images
    base = base_palette(game)
    manifest = []
    stats = {'kept': 0}
    idir = os.path.join(proj_dir, 'images')
    os.makedirs(idir, exist_ok=True)
    for fname in game.resource_files():
        pl = game.payload(fname)
        if not fgroup.is_fgroup(pl):
            continue
        ents = fgroup.parse(pl)
        for i, e in enumerate(ents):
            pal, allowed = palette_for(game, fname, ents, i, base)
            items = []
            if fname.startswith('LEVL') and i == 0 and fgroup.is_fgroup(e):
                for j, s in enumerate(fgroup.parse(e)):
                    if gfx.sprite_kind(s):
                        items.append(('%d.%d' % (i, j), s, 'objects_%02d' % j))
            elif gfx.sprite_kind(e):
                items.append(('%d' % i, e, 'entry_%02d' % i))
            elif gfx.is_tileset(e):
                cols, tiles, hdr = gfx.parse_tileset(e)
                n = len(tiles)
                tw = 16
                w = 16 * tw; h = 16 * ((n + tw - 1) // tw)
                px = [gfx.TRANSPARENT] * (w * h)
                for t, tile in enumerate(tiles):
                    ox, oy = (t % tw) * 16, (t // tw) * 16
                    for y in range(16):
                        for x in range(16):
                            px[(oy + y) * w + ox + x] = tile[y * 16 + x]
                bm = gfx.Bitmap(w, h, px, 'tiles')
                os.makedirs(os.path.join(idir, fname), exist_ok=True)
                rel = '%s/tiles_%02d.png' % (fname, i)
                png = bitmap_to_png(bm, pal, allowed=allowed)
                _write_keep_edits(os.path.join(idir, rel), png, stats)
                _write_original(proj_dir, 'images/' + rel, png)
                manifest.append({'file': fname, 'path': '%d' % i, 'kind': 'tiles', 'png': rel,
                                 'w': w, 'h': h, 'ntiles': n, 'sha': _sha(png)})
            for path, data, label in items:
                bm = gfx.decode(data)
                os.makedirs(os.path.join(idir, fname), exist_ok=True)
                rel = '%s/%s.png' % (fname, label)
                png = bitmap_to_png(bm, pal, allowed=allowed)
                _write_keep_edits(os.path.join(idir, rel), png, stats)
                _write_original(proj_dir, 'images/' + rel, png)
                manifest.append({'file': fname, 'path': path, 'kind': bm.kind, 'png': rel,
                                 'w': bm.w, 'h': bm.h, 'sha': _sha(png)})
    _json_dump(manifest, os.path.join(idir, 'manifest.json'))
    log('Exported %d images -> %s (%d edited images kept)' % (len(manifest), idir, stats['kept']))

    # ---- fonts
    fdir = os.path.join(proj_dir, 'fonts')
    os.makedirs(fdir, exist_ok=True)
    fman = []
    for fname, idxs in FONT_FILES.items():
        ents = game.entries(fname)
        for i in idxs:
            f = gfx.parse_font(ents[i])
            stem = '%s_%d' % (fname.split('.')[0], i)
            png, js = font_to_sheet(f)
            pp, pj = os.path.join(fdir, stem + '.png'), os.path.join(fdir, stem + '.json')
            if os.path.exists(pp) and os.path.exists(pj) and \
                    ((open(pp, 'rb').read() != png and not _same_pixels(open(pp, 'rb').read(), png))
                     or open(pj, 'rb').read() != js):
                stats['kept'] += 1
            else:
                open(pp, 'wb').write(png); open(pj, 'wb').write(js)
            _write_original(proj_dir, 'fonts/' + stem + '.png', png)
            _write_original(proj_dir, 'fonts/' + stem + '.json', js)
            fman.append({'file': fname, 'index': i, 'png': stem + '.png', 'json': stem + '.json',
                         'sha': _sha(png + js)})
    _json_dump(fman, os.path.join(fdir, 'manifest.json'))
    log('Exported %d fonts -> %s' % (len(fman), fdir))
    export_reference(game, proj_dir, log)
    _json_dump({'game': 'Backstage (LIVECLUB, 1993)', 'tool_version': VERSION}, os.path.join(proj_dir, 'project.json'))
    return entries


def render_level_map(game, fname):
    ents = game.entries(fname)
    cols, tiles, _ = gfx.parse_tileset(ents[3])
    m = ents[4]
    w, h = struct.unpack_from('<HH', m)
    cells = m[4:]
    rows = len(cells) // w
    im = Image.new('RGB', (w * 16, rows * 16))
    cache = {}
    for r in range(rows):
        for c in range(w):
            t = cells[r * w + c]
            if t >= len(tiles):
                continue
            if t not in cache:
                ti = Image('RGB', (16, 16), b''.join(bytes(cols[p]) if p < len(cols) else b'\xff\0\xff'
                                                     for p in tiles[t]))
                cache[t] = ti
            im.paste(cache[t], (c * 16, r * 16))
    return im


def sm8_to_wav(data, path):
    """SM8 sample -> WAV file (rate = 1193180 / period, see music.py)."""
    from . import music
    with open(path, 'wb') as f:
        f.write(music.sm8_to_wav(data))


def export_reference(game, proj_dir, log=print):
    """Read-only reference material: rendered level maps and sound samples."""
    rdir = os.path.join(proj_dir, 'reference')
    os.makedirs(os.path.join(rdir, 'maps'), exist_ok=True)
    os.makedirs(os.path.join(rdir, 'sounds'), exist_ok=True)
    n = 0
    for f in game.resource_files():
        if f.startswith('LEVL'):
            try:
                render_level_map(game, f).save(os.path.join(rdir, 'maps', f.split('.')[0] + '.png')); n += 1
            except Exception:
                pass
    ns = 0
    for f in game.resource_files():
        try:
            pl = game.payload(f)
        except Exception:
            continue
        if not fgroup.is_fgroup(pl):
            continue
        for i, e in enumerate(fgroup.parse(pl)):
            e = rib.unpack_file(e)
            if e[:4] == b'SM8\0':
                sm8_to_wav(e, os.path.join(rdir, 'sounds', '%s_%02d.wav' % (f.split('.')[0], i))); ns += 1
    log('Reference: %d level maps, %d sound samples -> %s' % (n, ns, rdir))


# =====================================================================  build
def _set_path(entries, path, value):
    """Replace entry at dotted index path inside a list of FGROUP entries."""
    parts = [int(p) for p in path.split('.')]
    if len(parts) == 1:
        entries[parts[0]] = value
    else:
        sub = fgroup.parse(entries[parts[0]])
        _set_path(sub, '.'.join(map(str, parts[1:])), value)
        entries[parts[0]] = fgroup.build(sub)


def _get_path(entries, path):
    parts = [int(p) for p in path.split('.')]
    e = entries[parts[0]]
    for p in parts[1:]:
        e = fgroup.parse(e)[p]
    return e


# files the player creates or changes in the game folder: kept when they exist
KEEP_IF_PRESENT = ('PSMCFG3.DAT',)


def _keep_existing(name):
    n = name.upper()
    return n.endswith('.SAV') or n in KEEP_IF_PRESENT


def check_output_dir(proj_dir, out_dir):
    """Refuse to build into a folder that holds the original, untranslated game."""
    oexe = os.path.join(out_dir, 'XP00.EXE')
    org = os.path.join(proj_dir, 'orig', 'XP00.EXE')
    if os.path.isfile(oexe) and os.path.isfile(org):
        with open(oexe, 'rb') as a, open(org, 'rb') as b:
            if a.read() == b.read():
                raise BuildError(['%s holds the original, untranslated game. Choose another '
                                  '(empty) folder for the translated game.' % out_dir])


def copy_original(orig, out_dir, log=print):
    """Copy the original game into out_dir without deleting anything: game files are
    overwritten (this also undoes files of an earlier build), save games and the sound
    set-up are only copied when missing, and every other file is left alone."""
    kept = []
    for root, dirs, files in os.walk(orig):
        rel = os.path.relpath(root, orig)
        dst_dir = out_dir if rel == '.' else os.path.join(out_dir, rel)
        os.makedirs(dst_dir, exist_ok=True)
        for f in files:
            if rel == '.' and f == 'XP00_UNPACKED.EXE':
                continue
            dst = os.path.join(dst_dir, f)
            if _keep_existing(f) and os.path.exists(dst):
                kept.append(os.path.normpath(os.path.join(rel, f)))
                continue
            shutil.copy2(os.path.join(root, f), dst)
    if kept:
        log('kept in the output folder: %s' % ', '.join(sorted(kept)))


def build(proj_dir, out_dir, log=print, only_changed_files=False):
    orig = os.path.join(proj_dir, 'orig')
    check_output_dir(proj_dir, out_dir)
    game = Game(orig)
    texts = _json_load(os.path.join(proj_dir, 'text', 'texts.json'))
    tr = {e['id']: e['translation'] for e in texts if e.get('translation', '').strip() != ''
          and e['translation'] != e['source']}
    errors = []
    modified = {}          # file name -> list of FGROUP entries (decompressed payload)

    def ents_of(fname):
        if fname not in modified:
            modified[fname] = game.entries(fname)
        return modified[fname]

    # ---- dialogue text
    by_block = {}
    for tid, t in tr.items():
        if tid.startswith('XP00.EXE/'):
            continue
        fname, bid, node = tid.split('/')
        by_block.setdefault((fname, bid), {})[int(node)] = t
    for (fname, bid), changes in sorted(by_block.items()):
        ents = ents_of(fname)
        blob = _get_path(ents, bid)
        nodes = dialog.parse(blob)
        for k, t in changes.items():
            try:
                nodes[k]['text'] = dialog.from_text(t)
            except ValueError as ex:
                errors.append('%s/%s/%d: %s' % (fname, bid, k, ex))
        _set_path(ents, bid, dialog.build(nodes))

    # ---- images
    base = base_palette(game)
    idir = os.path.join(proj_dir, 'images')
    manifest = _json_load(os.path.join(idir, 'manifest.json')) if os.path.exists(os.path.join(idir, 'manifest.json')) else []
    nimg = 0
    for m in manifest:
        p = os.path.join(idir, m['png'])
        if not os.path.exists(p) or _sha(open(p, 'rb').read()) == m['sha']:
            continue
        fname = m['file']
        ents = ents_of(fname)
        top = int(m['path'].split('.')[0])
        pal, allowed = palette_for(game, fname, game.entries(fname), top, base)
        try:
            if m['kind'] == 'tiles':
                data = _get_path(ents, m['path'])
                cols, tiles, hdr = gfx.parse_tileset(data)
                w, h = m['w'], m['h']
                px = [gfx.TRANSPARENT] * (w * h)
                for t, tile in enumerate(tiles):
                    ox, oy = (t % 16) * 16, (t // 16) * 16
                    for y in range(16):
                        for x in range(16):
                            px[(oy + y) * w + ox + x] = tile[y * 16 + x]
                obm = gfx.Bitmap(w, h, px, 'tiles')
                notes = []
                new = png_to_indices(p, obm, pal, set(range(len(cols))), False, notes)
                nt = []
                for t in range(len(tiles)):
                    ox, oy = (t % 16) * 16, (t // 16) * 16
                    nt.append(bytes(new[(oy + y) * w + ox + x] for y in range(16) for x in range(16)))
                _set_path(ents, m['path'], gfx.build_tileset(hdr, nt))
            else:
                data = _get_path(ents, m['path'])
                obm = gfx.decode(data)
                notes = []
                new = png_to_indices(p, obm, pal, allowed, obm.kind == 'rle', notes)
                if new != obm.pixels:
                    nb = gfx.Bitmap(obm.w, obm.h, new, obm.kind)
                    _set_path(ents, m['path'], gfx.encode(nb))
            nimg += 1
            changed = any(a != b for a, b in zip(new, obm.pixels) if not (m['kind'] == 'tiles' and b < 0))
            if changed:
                for n in notes:
                    log('note: image %s: %s' % (m['png'], n))
        except Exception as ex:
            errors.append('image %s: %s' % (m['png'], ex))
    log('%d edited images' % nimg)

    # ---- fonts
    fdir = os.path.join(proj_dir, 'fonts')
    fman = _json_load(os.path.join(fdir, 'manifest.json')) if os.path.exists(os.path.join(fdir, 'manifest.json')) else []
    for m in fman:
        pp, pj = os.path.join(fdir, m['png']), os.path.join(fdir, m['json'])
        if _sha(open(pp, 'rb').read() + open(pj, 'rb').read()) == m['sha']:
            continue
        ents = ents_of(m['file'])
        try:
            of = gfx.parse_font(ents[m['index']])
            nf = sheet_to_font(of, pp, pj)
            ents[m['index']] = gfx.build_font(nf)
            log('font %s rebuilt' % m['png'])
        except Exception as ex:
            errors.append('font %s: %s' % (m['png'], ex))

    # ---- executable
    exe_bytes = open(os.path.join(orig, 'XP00_UNPACKED.EXE'), 'rb').read()
    et = exe.ExeText(exe_bytes)
    exe_tr = {}
    for tid, t in tr.items():
        if tid.startswith('XP00.EXE/'):
            try:
                exe_tr[int(tid.split('/')[1], 16)] = exe_text_to_bytes(t)
            except UnicodeEncodeError as ex:
                errors.append('%s: character not representable in CP437 (%s)' % (tid, ex))
    if errors:
        raise BuildError(errors)
    try:
        new_exe = et.patch(exe_tr, log=log)
    except ValueError as ex:
        raise BuildError([str(ex)])

    # ---- write output
    if not only_changed_files:
        copy_original(orig, out_dir, log)
    os.makedirs(os.path.join(out_dir, 'RESOURCE'), exist_ok=True)
    with open(os.path.join(out_dir, 'XP00.EXE'), 'wb') as f:
        f.write(new_exe)
    written = ['XP00.EXE']
    for fname, ents in modified.items():
        payload = fgroup.build(ents)
        if payload == game.payload(fname):
            continue
        if game.raw(fname)[:4] == b'RIB\0':
            data = rib.compress(payload)
            if rib.check_inplace(data) != payload or rib.check_windows(data):
                raise BuildError(['internal error: compression check failed for ' + fname])
        else:
            data = payload
        with open(os.path.join(out_dir, 'RESOURCE', fname), 'wb') as f:
            f.write(data)
        grow = len(payload) - len(game.payload(fname))
        log('wrote RESOURCE/%s (%d bytes unpacked, %+d)' % (fname, len(payload), grow))
        written.append('RESOURCE/' + fname)
    return written


class BuildError(Exception):
    def __init__(self, errors):
        super().__init__('\n'.join(errors))
        self.errors = errors
