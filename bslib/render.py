"""Text preview rendering with the game's own fonts."""
from .pngimage import Image


CP = 'cp437'


class FontRenderer:
    def __init__(self, font, color=(255, 255, 255), shade=None, spacing=1):
        self.font = font
        self.spacing = spacing
        ramp = shade or [color] + [tuple(max(0, c - 30 * i) for c in color) for i in range(1, 16)]
        self.ramp = ramp

    def glyph(self, code):
        k = code - self.font.first
        if 0 <= k < len(self.font.glyphs):
            return self.font.glyphs[k]
        return None

    def has(self, ch):
        try:
            code = ch.encode(CP)[0]
        except UnicodeEncodeError:
            return False
        return self.glyph(code) is not None

    def line_width(self, codes):
        w = 0
        for c in codes:
            g = self.glyph(c)
            if g is not None:
                w += g.w + self.spacing
        return max(0, w - self.spacing)

    def draw_line(self, im, x, y, codes):
        px = im.load()
        for c in codes:
            g = self.glyph(c)
            if g is None:
                continue
            for gy in range(g.h):
                for gx in range(g.w):
                    v = g.pixels[gy * g.w + gx]
                    if v >= 0 and 0 <= x + gx < im.width and 0 <= y + gy < im.height:
                        px[x + gx, y + gy] = self.ramp[v % len(self.ramp)]
            x += g.w + self.spacing
        return x


def split_pages(game_bytes):
    """Split raw game text into pages (0x0D) of lines (0x0A); control codes
    0x01/0x02 xx are dropped (variables shown as placeholders)."""
    pages, lines, cur = [], [], []
    i = 0
    while i < len(game_bytes):
        b = game_bytes[i]
        if b in (1, 2):
            if b == 2:
                cur += list(('<%s>' % ('name' if game_bytes[i + 1] == 0 else 'var%d' % game_bytes[i + 1])).encode(CP))
            i += 2; continue
        if b == 0x0a:
            lines.append(cur); cur = []
        elif b == 0x0d:
            lines.append(cur); pages.append(lines); lines, cur = [], []
        else:
            cur.append(b)
        i += 1
    if cur or lines:
        lines.append(cur); pages.append(lines)
    return pages


def render_bubble(fr, game_bytes, scale=2, bg=(40, 170, 170), fg=(255, 255, 255), maxw=300,
                  canvas_bg=(60, 60, 60)):
    """Render all pages of a dialogue text as speech bubbles, one below the other.
    Returns (image, list of warnings)."""
    pages = split_pages(game_bytes)
    lh = fr.font.height + 1
    warn = []
    imgs = []
    for pn, lines in enumerate(pages):
        widths = [fr.line_width(l) for l in lines]
        for ln, w in enumerate(widths):
            if w > maxw:
                warn.append('page %d line %d is %d px wide (limit ~%d)' % (pn + 1, ln + 1, w, maxw))
        w = max(widths + [10]) + 12
        h = lh * max(1, len(lines)) + 8
        im = Image.new('RGB', (w, h), bg)
        for ln, l in enumerate(lines):
            fr.draw_line(im, 6 + (max(widths) - widths[ln]) // 2, 4 + ln * lh, l)
        imgs.append(im)
    if not imgs:
        imgs = [Image.new('RGB', (40, 16), bg)]
    W = max(i.width for i in imgs) + 4
    H = sum(i.height + 4 for i in imgs)
    out = Image.new('RGB', (W, H), canvas_bg)
    y = 0
    for i in imgs:
        out.paste(i, (2, y)); y += i.height + 4
    return out.resize((out.width * scale, out.height * scale), Image.NEAREST), warn


def render_paragraph(fr, codes, width=320, scale=2, bg=(230, 230, 240), fg=None):
    """EXE texts: first char is a layout code (f/u/c) - show one line."""
    im = Image.new('RGB', (width, fr.font.height + 4), bg)
    align = chr(codes[0]) if codes and chr(codes[0]) in 'fuc#*?^%' else ''
    body = codes[1:] if align else codes
    w = fr.line_width(body)
    x = (width - w) // 2 if align in ('c', '#', '*', '?', '^', '%') else 2
    fr.draw_line(im, x, 2, body)
    warn = []
    if w > width - 4:
        warn.append('line is %d px wide (screen is %d)' % (w, width))
    return im.resize((im.width * scale, im.height * scale), Image.NEAREST), warn


def missing_chars(fr, text_bytes):
    out = set()
    i = 0
    while i < len(text_bytes):
        b = text_bytes[i]
        if b in (1, 2):
            i += 2; continue
        if b >= 0x20 and fr.glyph(b) is None:
            out.add(bytes([b]).decode(CP))
        i += 1
    return sorted(out)
