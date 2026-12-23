"""Previews that draw text the way Backstage itself does.

Everything here follows the game's own drawing code (addresses are in the
unpacked XP00.EXE):

Speech bubbles (0601:0103 layout, 0601:039F draw)
    CMBFNT font; every line is left aligned inside the bubble. Bubble size
    is (widest line + 0x17) & ~7 by (lines * font height + 0x13) & ~7, the
    frame is made of 8x8 tiles (CMBFNT entries 2..37, four skins). Text
    colours come from a style table (18B7:0000); code 01 n switches to
    colour n of the style ({c1} = highlight, {c0} = back to normal).
    Skins/styles: player 0/0xC, other character 1/0xF, system (help,
    game menu) 3/6. Item descriptions use the player style.
Choice menus (0601:0564)
    options are joined into one line, wrapped at 0x118 = 280 px, 12 px per
    line, size (w + 0x17) & ~7 by (h + 0x17) & ~7; skin 2 with style 0 in
    conversations, skin 3 with style 6 in the game menu / help. The
    selected option is drawn in colour 3 of the style.
Screen pages (044F:16E3 page, 037E:05CA line)
    help pages, LIVECLUB adverts: CMBFNT on the BACKGR.DAT picture, black
    outline (colour 0, offsets x 0..2, y -1..1), text colour 2; lines are
    font height + 2 apart, empty lines half of that; the block is centred.
    The first character of each line is a layout code: c/C centred, f/F
    justified to the widest line of the page (spaces get +2 px, then +1,
    from the left on one line and from the right on the next), u left.
    Any other first character: the line is drawn (without that character)
    only if it is the widest line of the page, otherwise not at all.
Credits (044F:0F8B)
    BIGFNT on black, every line centred; first character: # heading
    (font 1, colour 0xC0, +22 px), % (font 1, 0xC6, +22), ^ (font 1, 0xD8,
    +22), * names (font 0, 0xC6, +13), ? (font 0, 0xCC, +15), other/empty
    +15. BIGFNT glyphs hold 0..5, added to the colour (a shaded ramp).
Joystick set-up (044F:147C)
    BIGFNT font 0, colour 0xC0, centred lines font height + 4 apart, the
    block centred on a black screen.
Name prompt (044F:17B2)
    CMBFNT centred at y 0x50 with a black 3x3 outline, colour 2, on BACKGR;
    the name being typed (with a '_' cursor) at y 0x64.
"""
import struct

from . import gfx
from .pngimage import Image

STYLES = bytes.fromhex('fbf6f8f8f4f8fcf6f8f8f4f8f9f6f8faf6f8')
ST_MENU, ST_SYS, ST_PLAYER, ST_NPC = 0, 6, 0xC, 0xF
SKIN_PLAYER, SKIN_NPC, SKIN_TALKMENU, SKIN_SYS = 0, 1, 2, 3
BUBBLE = {'player': (SKIN_PLAYER, ST_PLAYER), 'npc': (SKIN_NPC, ST_NPC), 'system': (SKIN_SYS, ST_SYS)}
MENU = {'talk': (SKIN_TALKMENU, ST_MENU), 'system': (SKIN_SYS, ST_SYS)}
MENU_WRAP, MENU_LINE_H = 0x118, 0xC
CREDIT_STYLE = {'#': (1, 0xC0, 0x16), '%': (1, 0xC6, 0x16), '^': (1, 0xD8, 0x16),
                '*': (0, 0xC6, 0x0D), '?': (0, 0xCC, 0x0F)}
LAYOUT_CODES = 'fuc'
CREDIT_CODES = '#%^*?'

# the game's tables of screen pages (DS offsets of null-terminated far pointer lists)
PAGE_TABLES = [
    ('page', 'Help page 1 (title menu)', 0x7A1), ('page', 'Help page 2 (title menu)', 0x7D9),
    ('page', 'Help page 3: controls (title menu)', 0x80D),
    ('page', 'LIVECLUB advert: membership form 1/2', 0x684),
    ('page', 'LIVECLUB advert: membership form 2/2', 0x6C8),
    ('page', 'LIVECLUB advert: CD offers', 0x710), ('page', 'LIVECLUB advert: video offers', 0x73C),
    ('joy', 'Joystick set-up: choose', 0x859), ('joy', 'Joystick set-up: centre', 0x869),
    ('joy', 'Joystick set-up: down', 0x87D), ('joy', 'Joystick set-up: right', 0x889),
    ('joy', 'Joystick set-up: failed', 0x895),
    ('credits', 'Credits', 0x89D),
]
NAME_PROMPT, DEFAULT_NAME, MUSIC_TEXTS = 0x774, 0x1A1E, (0x1A2F, 0x1A41)


def screen_pages(exe_text):
    """[(kind, title, [string offsets])] from the (original) executable."""
    ds = bytes(exe_text.mz.image[exe_text.dsbase:])
    out = []
    for kind, title, off in PAGE_TABLES:
        offs = []
        while off + 4 <= len(ds):
            o, s = struct.unpack_from('<HH', ds, off)
            if not o and not s:
                break
            offs.append(o)
            off += 4
        out.append((kind, title, offs))
    return out


# ------------------------------------------------------------------ drawing surface
class Canvas:
    """8-bit indexed picture; None = background."""
    def __init__(self, w, h, fill=None):
        self.w, self.h = w, h
        self.px = [fill] * (w * h)

    def blit(self, bm, x, y, add=0):
        w = bm.w
        for gy in range(bm.h):
            yy = y + gy
            if not 0 <= yy < self.h:
                continue
            row = bm.pixels[gy * w:(gy + 1) * w]
            base = yy * self.w
            for gx, v in enumerate(row):
                if v >= 0 and 0 <= x + gx < self.w:
                    self.px[base + x + gx] = (v + add) & 0xFF

    def box(self, x, y, w, h, colour):
        for yy in range(max(0, y), min(self.h, y + h)):
            for xx in range(max(0, x), min(self.w, x + w)):
                self.px[yy * self.w + xx] = colour

    def image(self, palette, bg=(40, 40, 46), scale=2, marks=()):
        """RGB picture; marks: (x, y, w, h, rgb) rectangles drawn on top (outline)."""
        cols = palette.cols
        data = bytearray()
        for v in self.px:
            data += bytes(bg if v is None else cols[v])
        im = Image('RGB', (self.w, self.h), data)
        if scale != 1:
            im = im.resize((self.w * scale, self.h * scale))
        if marks:
            px = im.load()
            for x, y, w, h, rgb in marks:
                x0, y0 = x * scale - 2, y * scale - 2
                x1, y1 = (x + w) * scale + 1, (y + h) * scale + 1
                for t in range(2):
                    for xx in range(max(0, x0), min(im.width, x1 + 1)):
                        for yy in (y0 + t, y1 - t):
                            if 0 <= yy < im.height:
                                px[xx, yy] = rgb
                    for yy in range(max(0, y0), min(im.height, y1 + 1)):
                        for xx in (x0 + t, x1 - t):
                            if 0 <= xx < im.width:
                                px[xx, yy] = rgb
        return im


class GFont:
    """A game font with the game's measuring rules (068D:019E): characters
    without a glyph take no space, glyphs are 1 px apart."""
    def __init__(self, font):
        self.f = font
        self.height = font.height

    def glyph(self, c):
        k = c - self.f.first
        return self.f.glyphs[k] if 0 <= k < len(self.f.glyphs) else None

    def width(self, c):
        g = self.glyph(c)
        return g.w if g is not None else 0

    def measure(self, t, pos=0, maxlen=-1):
        w = n = sp = 0
        i = pos
        while maxlen != 0 and i < len(t):
            c = t[i]
            if c > 0x1F:
                i += 1; n += 1; maxlen -= 1
                cw = self.width(c)
                if cw:
                    w += cw + 1; sp = 1
            elif c == 1 and (maxlen < 0 or maxlen >= 2) and i + 1 < len(t):
                i += 2; n += 2; maxlen -= 2
            else:
                break
        return n, w - sp

    def text_width(self, t):
        return self.measure(t)[1]

    def draw_char(self, cv, x, y, c, colour):
        g = self.glyph(c)
        if g is not None:
            cv.blit(g, x, y, colour)
        return g.w + 1 if g is not None else 0

    def draw(self, cv, x, y, t, colour):
        for c in t:
            if c >= 0x20:
                x += self.draw_char(cv, x, y, c, colour)
        return x


# ------------------------------------------------------------------ the renderer
class GamePreview:
    bg = (40, 40, 46)              # colour around bubbles and menus

    def __init__(self, game, font_loader, name=b'Reiner Unsinn', music_text=b'Musik ausschalten'):
        """game: bslib.project.Game (original files); font_loader('CMBFNT.DAT/0') -> gfx.Font
        (so edited font sheets are used)."""
        self.game = game
        self.font_loader = font_loader
        self.name, self.music_text = name, music_text
        cmb = game.entries('CMBFNT.DAT')
        self.pal_dialog = gfx.Palette().apply(cmb[1])
        self.skins = [[gfx.decode(cmb[2 + 9 * k + i]) for i in range(9)] for k in range(4)]
        bg = game.entries('BACKGR.DAT')
        self.backgr = gfx.decode(bg[0])
        self.pal_backgr = gfx.Palette().apply(bg[1])
        big = game.entries('BIGFNT.DAT')
        self.pal_big = gfx.Palette().apply(big[2])

    def font(self, key):
        return GFont(self.font_loader(key))

    # .............................................................. dialogue
    def expand(self, t):
        """02 n variables: 0 = player name, 1 = the music on/off menu text."""
        out = bytearray()
        i = 0
        while i < len(t):
            c = t[i]
            if c in (1, 2) and i + 1 < len(t):
                if c == 1:
                    out += t[i:i + 2]
                else:
                    out += self.name if t[i + 1] == 0 else self.music_text if t[i + 1] == 1 else b'?'
                i += 2
            else:
                out.append(c)
                i += 1
        return bytes(out)

    def _frame(self, cv, x, y, w, h, skin):
        t = self.skins[skin]
        rows = [(y, 0)] + [(y + 8 + 8 * r, 3) for r in range((h >> 3) - 2)] + [(y + h - 8, 6)]
        for yy, k in rows:
            cv.blit(t[k], x, yy)
            for c in range((w >> 3) - 2):
                cv.blit(t[k + 1], x + 8 + 8 * c, yy)
            cv.blit(t[k + 2], x + w - 8, yy)

    def _text(self, f, cv, x, y, t, st, colour):
        i = 0
        while i < len(t):
            c = t[i]
            if c >= 0x20:
                x += f.draw_char(cv, x, y, c, colour)
                i += 1
            elif c == 1 and i + 1 < len(t):
                colour = STYLES[(st + t[i + 1]) % len(STYLES)]
                i += 2
            else:
                break
        return colour

    def bubbles(self, raw, kind='player', scale=2, gap=6):
        """All pages (0x0D) of a dialogue text as the game's speech bubbles, one below
        the other. Returns (image, [(page, line, width_px)])."""
        f = self.font('CMBFNT.DAT/0')
        skin, st = BUBBLE[kind]
        t = self.expand(raw)
        pages = [p for p in t.split(b'\r')]
        while len(pages) > 1 and not pages[-1]:
            pages.pop()
        layouts, widths = [], []
        for pn, p in enumerate(pages):
            lines = p.split(b'\n')
            ws = [f.measure(ln)[1] for ln in lines]
            widths += [(pn + 1, k + 1, w) for k, w in enumerate(ws)]
            W = (max(ws) + 0x17) & ~7
            H = (len(lines) * f.height + 0x13) & ~7
            layouts.append((lines, ws, W, H))
        CW = max(l[2] for l in layouts) + 4
        CH = sum(l[3] + gap for l in layouts)
        cv = Canvas(CW, CH)
        y = 0
        colour = STYLES[st]
        for lines, ws, W, H in layouts:
            x = (CW - W) >> 1
            self._frame(cv, x, y, W, H, skin)
            ty = y + ((H - len(lines) * f.height) >> 1)
            px = x + ((W - max(ws)) >> 1)
            colour = STYLES[st]                       # every page starts in the normal colour
            for ln in lines:
                colour = self._text(f, cv, px, ty, ln, st, colour)
                ty += f.height
            y += H + gap
        return cv.image(self.pal_dialog, bg=self.bg, scale=scale), widths

    def menu(self, options, selected, kind='talk', scale=2):
        """A choice menu; options: list of raw texts, selected: index (0-based)."""
        f = self.font('CMBFNT.DAT/0')
        skin, st = MENU[kind]
        lines = []
        for k, raw in enumerate(options):
            s = _normalise(self.expand(raw))
            while s and len(lines) < 0x10:
                n = _fit(f, s, MENU_WRAP) or len(s)
                lines.append((k, s[:n]))
                s = s[n:]
                if s[:1] == b' ':
                    s = s[1:]
        w = max([f.measure(t)[1] for _, t in lines] or [0])
        h = len(lines) * MENU_LINE_H
        W, H = (w + 0x17) & ~7, (h + 0x17) & ~7
        cv = Canvas(W + 4, H + 4)
        self._frame(cv, 2, 2, W, H, skin)
        ty = 2 + ((H - h) >> 1)
        tx = 2 + ((W - w) >> 1)
        widths = []
        for k, t in lines:
            colour = STYLES[st + 3] if k == selected else STYLES[st]
            self._text(f, cv, tx, ty, t, st, colour)
            if k == selected:
                widths.append(f.measure(t)[1])
            ty += MENU_LINE_H
        return cv.image(self.pal_dialog, bg=self.bg, scale=scale), widths

    # .............................................................. screens
    def page(self, lines, current=None, scale=2):
        """A help / advert page. lines: raw bytes per line, each starting with its
        layout code (empty = blank line). Returns (image, info) where info has the
        page width and, for the current line, whether the game shows it."""
        f = self.font('CMBFNT.DAT/0')
        lh = f.height + 2
        h = sum(lh if ln else lh >> 1 for ln in lines)
        y0 = (200 - h) >> 1
        widths = [f.text_width(ln[1:]) if ln else 0 for ln in lines]
        bw = max(widths or [0])
        left = (320 - bw) >> 1 if bw < 320 else 0
        cv = Canvas(320, 200)
        cv.blit(self.backgr, 0, 0)
        shown = [True] * len(lines)
        for colour, offs in ((0, [(dx, dy) for dx in (0, 1, 2) for dy in (-1, 0, 1)]), (2, [(1, 0)])):
            for dx, dy in offs:
                y, flip = y0, False
                for k, (ln, w) in enumerate(zip(lines, widths)):
                    if not ln:
                        y += lh >> 1
                        continue
                    shown[k] = self._aligned(f, cv, left + dx, y + dy, ln, w, bw, colour, flip)
                    flip = not flip
                    y += lh
        marks = []
        if current is not None and 0 <= current < len(lines):
            y = y0
            for k, ln in enumerate(lines):
                if k == current:
                    marks.append((left, y - 1, max(bw, 4) + 3, (lh if ln else lh >> 1) + 1, (255, 200, 0)))
                    break
                y += lh if ln else lh >> 1
        info = {'page_width': bw, 'line_width': widths[current] if current is not None and
                current < len(widths) else 0,
                'shown': shown[current] if current is not None and current < len(shown) else True}
        return cv.image(self.pal_backgr, scale=scale, marks=marks), info

    def _aligned(self, f, cv, x, y, ln, w, bw, colour, flip):
        code, text = chr(ln[0]), ln[1:]
        if w >= bw or code == 'u':
            f.draw(cv, x, y, text, colour)
        elif code in 'cC':
            f.draw(cv, x + ((bw - w) >> 1), y, text, colour)
        elif code in 'fF':
            extra = bw - w
            gaps = [i for i, c in enumerate(text) if c == 0x20]
            order = gaps[::-1] if flip else gaps
            add = {}
            while extra > 0 and order:
                for i in order:
                    if extra <= 0:
                        break
                    d = 2 if extra > 1 else 1
                    add[i] = add.get(i, 0) + d
                    extra -= d
            for i, c in enumerate(text):
                x += f.draw_char(cv, x, y, c, colour) + add.get(i, 0)
        else:
            return False                 # 037E:08E1 - unknown code: nothing is drawn
        return True

    def credits(self, lines, current=None, scale=2):
        """The scrolling credits as one tall picture (black background)."""
        fonts = [self.font('BIGFNT.DAT/0'), self.font('BIGFNT.DAT/1')]
        items, y = [], 8
        for k, ln in enumerate(lines):
            st = CREDIT_STYLE.get(chr(ln[0])) if ln else None
            if st:
                items.append((k, y, ln[1:], st))
                y += st[2]
            else:
                items.append((k, y, b'', None))
                y += 0x0F
        cv = Canvas(320, y + 24, 0)
        marks = []
        for k, yy, text, st in items:
            if st:
                f = fonts[st[0]]
                w = f.text_width(text)
                f.draw(cv, (320 - w) >> 1, yy, text, st[1])
                if k == current:
                    marks.append(((320 - w) >> 1, yy - 1, max(w, 4) + 1, f.height + 2, (255, 200, 0)))
            elif k == current:
                marks.append((140, yy, 40, 0x0F - 2, (255, 200, 0)))
        return cv.image(self.pal_big, scale=scale, marks=marks)

    def joystick(self, lines, current=None, scale=2):
        f = self.font('BIGFNT.DAT/0')
        lh = f.height + 4
        y = (200 - lh * len(lines)) >> 1
        cv = Canvas(320, 200, 0)
        marks = []
        for k, ln in enumerate(lines):
            w = f.text_width(ln)
            f.draw(cv, (320 - w) >> 1, y, ln, 0xC0)
            if k == current:
                marks.append(((320 - w) >> 1, y - 1, max(w, 4) + 1, f.height + 2, (255, 200, 0)))
            y += lh
        return cv.image(self.pal_big, scale=scale, marks=marks)

    def name_prompt(self, prompt, name, current=0, scale=2):
        f = self.font('CMBFNT.DAT/0')
        cv = Canvas(320, 200)
        cv.blit(self.backgr, 0, 0)
        marks = []
        for k, (y, t) in enumerate(((0x50, prompt), (0x64, name + b'_'))):
            w = f.text_width(t)
            x = 0xA0 - (w >> 1)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    f.draw(cv, x + dx, y + dy, t, 0)
            f.draw(cv, x, y, t, 2)
            if k == current:
                marks.append((x - 1, y - 2, w + 3, f.height + 3, (255, 200, 0)))
        return cv.image(self.pal_backgr, scale=scale, marks=marks)


def _normalise(s):
    """068D:01F5 - line and page breaks become spaces, runs of spaces collapse."""
    s = s.replace(b'\r', b' ').replace(b'\n', b' ')
    out = bytearray()
    for c in s:
        if c == 0x20 and (not out or out[-1] == 0x20):
            continue
        out.append(c)
    while out and out[-1] == 0x20:
        out.pop()
    return bytes(out)


def _fit(f, s, width):
    """0601:07F8 - characters of whole words that fit in `width`."""
    space = f.width(0x20) + 1
    i = used = 0
    left = width
    while True:
        j = i
        while j < len(s) and s[j] != 0x20:
            j += 2 if s[j] == 1 else 1
        left -= f.measure(s, i, j - i)[1]
        if left <= 0:
            break
        used = j
        i = j
        if i < len(s) and s[i] == 0x20:
            i += 1
            left -= space
            if left <= 0:
                break
        else:
            break
    return used
