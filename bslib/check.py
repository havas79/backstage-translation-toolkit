"""Validation of translations: encoding, control codes, glyph coverage, line widths."""
from . import dialog, gfx, project, render


class Checker:
    def __init__(self, proj_dir):
        self.proj = proj_dir
        self.game = project.Game(proj_dir + '/orig')
        self.fonts = {}

    def font(self, key):
        """key like 'CMBFNT.DAT/0'. Uses the (possibly edited) font sheet from the project."""
        if key not in self.fonts:
            fname, idx = key.split('/')
            f = gfx.parse_font(self.game.entries(fname)[int(idx)])
            stem = '%s/fonts/%s_%s' % (self.proj, fname.split('.')[0], idx)
            try:
                f = project.sheet_to_font(f, stem + '.png', stem + '.json')   # edited sheet
            except Exception:
                pass
            self.fonts[key] = render.FontRenderer(f)
        return self.fonts[key]

    def set_font(self, key, font):
        self.fonts[key] = render.FontRenderer(font)

    def to_bytes(self, entry, text):
        if entry['file'] == 'XP00.EXE':
            return project.exe_text_to_bytes(text)
        return dialog.from_text(text)

    def check(self, entry, text=None):
        """Return (errors, warnings) for an entry's translation (or given text)."""
        text = entry.get('translation', '') if text is None else text
        errors, warns = [], []
        if not text:
            return errors, warns
        try:
            b = self.to_bytes(entry, text)
        except (ValueError, UnicodeEncodeError) as ex:
            return [str(ex)], warns
        if entry.get('max_bytes') is not None and len(b) > entry['max_bytes']:
            errors.append('too long: %d bytes, the slot holds %d' % (len(b), entry['max_bytes']))
        src = entry['source']
        # control codes should match the source
        for tag in ('{v0}', '{v1}', '{crlf}'):
            if src.count(tag) != text.count(tag):
                warns.append('%s appears %d times in the source but %d times here'
                             % (tag, src.count(tag), text.count(tag)))
        if src.endswith('{p}') and not text.endswith('{p}'):
            warns.append('source ends with {p} (end of speech) but the translation does not')
        code = project.layout_code(entry) if entry['file'] == 'XP00.EXE' else ''
        allowed = 'fuc' if code in ('f', 'u', 'c') else code     # paragraph lines may switch f/u/c
        if code and text[:1] not in allowed:
            warns.append('first character %r is a layout code and should be kept' % src[:1])
        if entry['file'] == 'XP00.EXE':
            fkey = project.exe_font(entry)
            body = b[1:] if code and b[:1] and chr(b[0]) in allowed else b
        else:
            fkey = entry.get('font', 'console')
            body = b
        if fkey != 'console':
            fr = self.font(fkey)
            miss = render.missing_chars(fr, body)
            if miss:
                warns.append('characters without a glyph in %s (they will be invisible): %s'
                             % (fkey, ' '.join(miss)))
            if entry['file'] == 'XP00.EXE':
                w = fr.line_width(body)
                if w > project.WIDTH_LIMIT['screen']:
                    warns.append('line is %d px wide (about %d px fit)' % (w, project.WIDTH_LIMIT['screen']))
            else:
                for pn, page in enumerate(render.split_pages(b)):
                    for ln, line in enumerate(page):
                        w = fr.line_width(line)
                        if w > project.WIDTH_LIMIT['dialog']:
                            warns.append('page %d, line %d is %d px wide (original lines are at most %d px)'
                                         % (pn + 1, ln + 1, w, project.WIDTH_LIMIT['dialog']))
        return errors, warns
