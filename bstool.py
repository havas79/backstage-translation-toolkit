#!/usr/bin/env python3
"""Backstage (LIVECLUB, 1993) translation toolkit: translator window and command line.

  bstool.py                                  open the translator window (last project)
  bstool.py PROJECT_DIR                      open the translator window with that project
  bstool.py gui     [PROJECT_DIR]            the same

  bstool.py export  GAME_DIR PROJECT_DIR     create/refresh a translation project
  bstool.py build   PROJECT_DIR OUT_DIR      write a translated copy of the game (keeps saves and
                                             your own files in OUT_DIR)
  bstool.py check   PROJECT_DIR              validate all translations
  bstool.py stats   PROJECT_DIR              translation progress
  bstool.py csv-export PROJECT_DIR FILE.csv  texts -> spreadsheet (UTF-8 CSV)
  bstool.py csv-import PROJECT_DIR FILE.csv  spreadsheet -> texts (column 'translation')
  bstool.py music   GAME_OR_PROJECT OUT_DIR  all songs (AdLib + Sound Blaster) and sound effects as WAV

Low level helpers:
  bstool.py unpack-exe   XP00.EXE OUT.EXE    remove the EXE packer (PARSEC + LZEXE 0.91)
  bstool.py decompress   FILE.DAT OUT.BIN    RIB -> raw
  bstool.py compress     IN.BIN  FILE.DAT    raw -> RIB
  bstool.py dump         GAME_DIR OUT_DIR    dump every container entry as raw .bin files

The window has the tabs Text (dialogues, item descriptions, menus), Program strings, Images & fonts,
Music and Build.  Sound plays through the bundled miniaudio library (bslib/miniaudio), loaded with
ctypes.  Needs Python 3.8+; the window also needs Tkinter (Tk 8.6).  No other packages.  The
commands work without Tkinter.
"""
import csv
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import traceback

try:
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    TK_ERROR = None
except ImportError as _ex:      # commands still work without Tk; only the window needs it
    tk = filedialog = messagebox = None

    class ttk:                  # stand-in so the window classes can be defined
        class Frame:
            pass
    TK_ERROR = _ex

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from bslib import check, dialog, exe, fgroup, gamepreview, project, render, rib  # noqa: E402
from bslib.pngimage import Image, to_photo  # noqa: E402


# ---------------------------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------------------------

def cmd_export(a):
    project.export(a[0], a[1])


def cmd_build(a):
    try:
        files = project.build(a[0], a[1])
    except project.BuildError as ex:
        print('BUILD FAILED:')
        for e in ex.errors:
            print('  ' + e)
        sys.exit(1)
    print('Done. Changed files:', ', '.join(files))


def cmd_check(a):
    texts = json.load(open(os.path.join(a[0], 'text', 'texts.json'), encoding='utf-8'))
    ck = check.Checker(a[0])
    ne = nw = 0
    for e in texts:
        errs, warns = ck.check(e)
        for x in errs:
            print('ERROR   %s: %s' % (e['id'], x)); ne += 1
        for x in warns:
            print('warning %s: %s' % (e['id'], x)); nw += 1
    print('%d errors, %d warnings' % (ne, nw))
    sys.exit(1 if ne else 0)


def cmd_stats(a):
    texts = json.load(open(os.path.join(a[0], 'text', 'texts.json'), encoding='utf-8'))
    by = {}
    for e in texts:
        t = by.setdefault(e['file'], [0, 0])
        t[0] += 1
        t[1] += bool(e.get('translation'))
    tot = [sum(v[0] for v in by.values()), sum(v[1] for v in by.values())]
    for f, (n, d) in sorted(by.items()):
        print('%-12s %4d / %4d' % (f, d, n))
    print('%-12s %4d / %4d  (%.1f%%)' % ('total', tot[1], tot[0], 100.0 * tot[1] / max(1, tot[0])))


def cmd_csv_export(a):
    texts = json.load(open(os.path.join(a[0], 'text', 'texts.json'), encoding='utf-8'))
    with open(a[1], 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['id', 'speaker', 'source', 'translation', 'note'])
        for e in texts:
            w.writerow([e['id'], e.get('speaker', ''), e['source'], e.get('translation', ''), e.get('note', '')])
    print('wrote', a[1])


def cmd_csv_import(a):
    p = os.path.join(a[0], 'text', 'texts.json')
    texts = json.load(open(p, encoding='utf-8'))
    idx = {e['id']: e for e in texts}
    n = 0
    with open(a[1], newline='', encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            e = idx.get(row.get('id'))
            if e is not None and row.get('translation') is not None:
                if e.get('translation', '') != row['translation']:
                    e['translation'] = row['translation'].replace('\r\n', '\n'); n += 1
                if row.get('note'):
                    e['note'] = row['note']
    json.dump(texts, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('updated %d translations' % n)


def cmd_gui(a):
    run_gui(a[:1])


def cmd_music(a):
    from bslib import audio, music
    root = a[0] if os.path.exists(os.path.join(a[0], 'RESOURCE')) else os.path.join(a[0], 'orig')
    g = project.Game(root)
    os.makedirs(a[1], exist_ok=True)
    adlib = audio.available()
    if not adlib:
        print('AdLib rendering not available (%s); only the Sound Blaster versions are written.' % audio.error())
    for i, (label, src, s) in enumerate(music.songs(g)):
        stem = os.path.join(a[1], 'song_%02d' % i)
        open(stem + '_soundblaster.wav', 'wb').write(music.mdh_to_wav(s['mtcv'], s['plx'], s['samples']))
        open(stem + '_adlib.dro', 'wb').write(music.plx_to_dro(s['plx']))
        if adlib:
            open(stem + '_adlib.wav', 'wb').write(music.plx_to_wav(s['plx']))
        print('%s  %-36s %s' % (os.path.basename(stem), label, src))
    for k, (label, b) in enumerate(music.sound_effects(g)):
        open(os.path.join(a[1], 'sfx_%02d.wav' % k), 'wb').write(music.sm8_to_wav(b))
    print('written to', a[1])


def cmd_unpack_exe(a):
    d = open(a[0], 'rb').read()
    if not exe.is_packed(d):
        print('not packed'); return
    open(a[1], 'wb').write(exe.unpack(d))


def cmd_decompress(a):
    open(a[1], 'wb').write(rib.unpack_file(open(a[0], 'rb').read()))


def cmd_compress(a):
    open(a[1], 'wb').write(rib.compress(open(a[0], 'rb').read()))


def cmd_dump(a):
    g = project.Game(a[0])
    os.makedirs(a[1], exist_ok=True)

    def walk(prefix, data):
        data = rib.unpack_file(data)
        if fgroup.is_fgroup(data):
            for i, e in enumerate(fgroup.parse(data)):
                walk('%s.%02d' % (prefix, i), e)
        else:
            open(os.path.join(a[1], prefix + '.bin'), 'wb').write(data)
    for f in g.resource_files():
        walk(f.split('.')[0], g.raw(f))
    print('dumped to', a[1])


# ---------------------------------------------------------------------------------------------
# Translator window
# ---------------------------------------------------------------------------------------------

APP = 'Backstage – Translator'
SETTINGS = os.path.join(HERE, 'translator_settings.json')
# dark colour theme
C = dict(
    bg='#1e1f22',          # window background
    panel='#2b2d31',       # tabs, headings, row frames
    field='#26282c',       # editable fields
    field_ro='#212226',    # read-only text (German original)
    fg='#dcdde1',          # text
    dim='#9a9ca3',         # secondary text
    border='#3d4047',
    btn='#34373d', btn_hi='#41454d', btn_down='#4a4f58',
    sel='#2f5785',         # selection
    cur='#253246',         # current row
    accent='#5b9bea',
    warn='#f0a848', warn_bg='#3a2f1c',
    ok='#69c779',
    bad_bg='#a8323a', bad_fg='#ffffff',     # characters the game cannot show
    ctx_this='#4b3f17', say='#8ab6ff',
    canvas='#3a3c42', preview='#16171a',
)
SPEAKER_COLOURS = {'player': '#86b0ff', 'choice': '#7fd88d', 'other': '#ff9ac8'}
FONT_DELTA = 2             # points added to every font of the interface
PREVIEW_BG = (22, 23, 26)
MAX_LINE_PX = project.WIDTH_LIMIT['dialog']
SCREEN_LINE_PX = project.WIDTH_LIMIT['screen']

LEVEL_NAMES = {
    0: 'Subway train', 1: 'Your flat', 2: 'Car workshop', 3: 'LIVECLUB magazine',
    4: 'Pizzeria "Ristorante Italia"', 5: 'LIVECLUB shop', 6: 'Department store "Kaufrausch"',
    7: 'Radio station', 8: 'Concert hall', 9: 'Swimming pool',
    10: 'Street: workshop / magazine', 11: 'Street: pizzeria / shop / store',
    12: 'Street: radio / Music Hall / pool',
}
DIALOG_BLOCKS = {0: 'Escape menu', 1: 'Help menu', 18: 'Debug location menu (F10, only with the #ShortCut switch)'}


def who_of(e):
    s = e.get('speaker', '')
    if s.startswith('player (choice'):
        return 'choice'
    if s.startswith('player'):
        return 'player'
    if s.startswith('other'):
        return 'other'
    return None


SHORT_LEVEL = {0: 'Subway', 1: 'Flat', 2: 'Workshop', 3: 'Magazine', 4: 'Pizzeria', 5: 'LC shop',
               6: 'Kaufrausch', 7: 'Radio', 8: 'Concert hall', 9: 'Pool', 10: 'Street 1', 11: 'Street 2',
               12: 'Street 3'}


def short_block(fname, bid):
    if fname == 'DIALOG.DAT':
        b = int(bid)
        return DIALOG_BLOCKS.get(b, 'Item %d' % (b - 1) if 2 <= b <= 17 else 'Block %d' % b)
    lv = int(fname[4:6])
    return '%s · talk %s' % (SHORT_LEVEL.get(lv, 'L%02d' % lv), bid.split('.')[-1])


def block_title(fname, bid):
    if fname == 'DIALOG.DAT':
        b = int(bid)
        return DIALOG_BLOCKS.get(b, 'Item description %d' % (b - 1) if 2 <= b <= 17 else 'Block %d' % b)
    lv = int(fname[4:6])
    return '%s · conversation %s' % (LEVEL_NAMES.get(lv, 'Level %02d' % lv), bid.split('.')[-1])


def location_key(e):
    if e['file'] == 'DIALOG.DAT':
        return (1, 0)
    return (0, int(e['file'][4:6]))


def location_title(k):
    if k[0] == 1:
        return 'Menus, help, items, debug location menu'
    return 'Level %02d – %s' % (k[1], LEVEL_NAMES.get(k[1], ''))


EXE_GROUPS = [(0x0000, 0x0774, 'DOS error message'), (0x0774, 0x0935, 'name prompt'),
              (0x0935, 0x101D, 'LIVECLUB membership form'), (0x101D, 0x142B, 'intro screen'),
              (0x142B, 0x1680, 'controls / help screen'), (0x1680, 0x1836, 'joystick set-up'),
              (0x1836, 0x1A1E, 'credits'), (0x1A1E, 0x1A2F, 'default player name'),
              (0x1A2F, 0x1A53, 'menu: music on/off'), (0x1A53, 0x10000, 'save game message')]


def exe_group(e):
    off = int(e['id'].split('/')[1], 16)
    for a, b, t in EXE_GROUPS:
        if a <= off < b:
            return t
    return 'program'


# ======================================================================= settings
def load_settings():
    try:
        with open(SETTINGS, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_settings(s):
    try:
        with open(SETTINGS, 'w', encoding='utf-8') as f:
            json.dump(s, f, indent=2)
    except OSError:
        pass


# ======================================================== right mouse button menus
READONLY = set()          # Text widgets whose content may be selected but not changed


def _is_readonly(w):
    try:
        return str(w) in READONLY or str(w.cget('state')) in ('disabled', 'readonly')
    except tk.TclError:
        return True


def _clipboard(w):
    try:
        return w.clipboard_get()
    except tk.TclError:
        return ''


def _has_sel(w):
    try:
        if isinstance(w, tk.Text):
            return bool(w.tag_ranges('sel'))
        return w.selection_present()
    except tk.TclError:
        return False


def popup_edit_menu(event, extra=()):
    w = event.widget
    try:
        w.focus_set()
    except tk.TclError:
        pass
    ro = _is_readonly(w)
    sel = _has_sel(w)
    m = tk.Menu(w, tearoff=0)
    if isinstance(w, tk.Text) and not ro:
        m.add_command(label='Undo', accelerator='Ctrl+Z', command=lambda: _safe(w.edit_undo))
        m.add_command(label='Redo', accelerator='Ctrl+Y', command=lambda: _safe(w.edit_redo))
        m.add_separator()
    m.add_command(label='Cut', accelerator='Ctrl+X', state='normal' if sel and not ro else 'disabled',
                  command=lambda: w.event_generate('<<Cut>>'))
    m.add_command(label='Copy', accelerator='Ctrl+C', state='normal' if sel else 'disabled',
                  command=lambda: w.event_generate('<<Copy>>'))
    m.add_command(label='Paste', accelerator='Ctrl+V',
                  state='normal' if (not ro and _clipboard(w)) else 'disabled',
                  command=lambda: w.event_generate('<<Paste>>'))
    m.add_command(label='Delete', state='normal' if sel and not ro else 'disabled',
                  command=lambda: w.event_generate('<<Clear>>'))
    m.add_separator()
    m.add_command(label='Select All', accelerator='Ctrl+A', command=lambda: select_all(w))
    for item in extra:
        if item is None:
            m.add_separator()
        else:
            label, fn, ok = item
            m.add_command(label=label, command=fn, state='normal' if ok else 'disabled')
    m.tk_popup(event.x_root, event.y_root)
    return 'break'


def _safe(fn):
    try:
        fn()
    except tk.TclError:
        pass


def select_all(w):
    if isinstance(w, tk.Text):
        w.tag_add('sel', '1.0', 'end-1c')
        w.mark_set('insert', 'end-1c')
    else:
        w.select_range(0, 'end')
        w.icursor('end')
    return 'break'


def install_edit_menus(root):
    """right-click Cut / Copy / Paste / Select All for every Entry and Text of the application"""
    for cls in ('Text', 'Entry', 'TEntry', 'TCombobox', 'Spinbox', 'TSpinbox'):
        root.bind_class(cls, '<Button-3>', popup_edit_menu)
        root.bind_class(cls, '<Control-a>', lambda e: select_all(e.widget))
        root.bind_class(cls, '<Control-A>', lambda e: select_all(e.widget))
    if sys.platform == 'darwin':
        for cls in ('Text', 'Entry', 'TEntry', 'TCombobox'):
            root.bind_class(cls, '<Button-2>', popup_edit_menu)


def make_readonly(t):
    """a Text that can be selected and copied but not edited"""
    READONLY.add(str(t))

    def key(e):
        if e.state & 4 and e.keysym.lower() in ('c', 'a', 'insert'):
            return None
        if e.keysym in ('Left', 'Right', 'Up', 'Down', 'Home', 'End', 'Prior', 'Next',
                        'Shift_L', 'Shift_R', 'Control_L', 'Control_R', 'Tab', 'ISO_Left_Tab'):
            return None
        return 'break'
    t.bind('<Key>', key)
    for ev in ('<<Cut>>', '<<Paste>>', '<<Clear>>', '<<PasteSelection>>', '<Button-2>'):
        t.bind(ev, lambda e: 'break')


# =============================================================== small helpers
def px(w):
    """a width designed for the standard font, scaled to the font in use"""
    from tkinter import font as tkfont
    try:
        return int(w * tkfont.nametofont('TkDefaultFont').measure('0') / 7 + 0.5)
    except (tk.TclError, RuntimeError):
        return w


def scrolled(parent, widget_cls, **kw):
    f = ttk.Frame(parent)
    w = widget_cls(f, **kw)
    sb = ttk.Scrollbar(f, orient='vertical', command=w.yview)
    w.configure(yscrollcommand=sb.set)
    w.pack(side='left', fill='both', expand=True)
    sb.pack(side='right', fill='y')
    return f, w


def wheel_delta(e):
    if e.num == 4:
        return -1
    if e.num == 5:
        return 1
    if sys.platform == 'darwin':
        return -e.delta
    return -1 if e.delta > 0 else 1


def open_path(p):
    if sys.platform.startswith('win'):
        os.startfile(p)  # noqa
    elif sys.platform == 'darwin':
        os.system('open "%s"' % p)
    else:
        os.system('xdg-open "%s" >/dev/null 2>&1 &' % p)


def short(s, n=80):
    s = s.replace('\n', ' ⏎ ')
    return s if len(s) <= n else s[:n - 1] + '…'




# =========================================================== virtual row editor
# =========================================================== virtual row editor
class RowEditor(ttk.Frame):
    """A two column editor (read-only original | editable translation) that keeps only the
    visible rows as widgets, so thousands of lines scroll smoothly.

    model callbacks:  count(), info(i) -> (text, colour), de(i), en(i), set_en(i, text),
                      status(i) -> '' | 'ok' | 'warn', on_focus(i), illegal_spans(text, i),
                      report_illegal(chars)"""

    def __init__(self, parent, model, de_title='German original', en_title='Translation', font=None,
                 info_width=18):
        super().__init__(parent)
        self.model = model
        self.top = 0
        self.current = None
        self.rows = []
        self.visible = 0
        self.font = font or 'TkTextFont'
        self.info_width = info_width
        self._loading = False
        hdr = ttk.Frame(self)
        hdr.pack(fill='x')
        hdr.columnconfigure(1, weight=1, uniform='c')
        hdr.columnconfigure(2, weight=1, uniform='c')
        ttk.Label(hdr, text='', width=info_width).grid(row=0, column=0)
        ttk.Label(hdr, text=de_title, font='TkHeadingFont').grid(row=0, column=1, sticky='w', padx=4)
        ttk.Label(hdr, text=en_title, font='TkHeadingFont').grid(row=0, column=2, sticky='w', padx=4)
        body = ttk.Frame(self)
        body.pack(fill='both', expand=True)
        self.sb = ttk.Scrollbar(body, orient='vertical', command=self._scroll_cmd)
        self.sb.pack(side='right', fill='y')
        self.area = tk.Frame(body, bg=C['bg'])
        self.area.pack(side='left', fill='both', expand=True)
        self.area.bind('<Configure>', lambda e: self.after_idle(self.refresh))
        self.area.bind('<Map>', lambda e: self.after(30, self.refresh))     # shown for the first time
        self._wheel(self.area)

    # ------------------------------------------------------------ widgets
    def _wheel(self, w):
        w.bind('<MouseWheel>', self._on_wheel)
        w.bind('<Button-4>', self._on_wheel)
        w.bind('<Button-5>', self._on_wheel)

    def _on_wheel(self, e):
        self.scroll(3 * wheel_delta(e))
        return 'break'

    def _make_row(self):
        r = tk.Frame(self.area, bg=C['panel'], bd=0, highlightthickness=1, highlightbackground=C['border'])
        r.columnconfigure(1, weight=1, uniform='c')
        r.columnconfigure(2, weight=1, uniform='c')
        info = tk.Label(r, text='', width=self.info_width, anchor='nw', justify='left', bg=C['panel'],
                        fg=C['fg'], font='TkSmallCaptionFont')
        info.grid(row=0, column=0, sticky='nsew', padx=(4, 2), pady=2)
        de = tk.Text(r, height=1, wrap='word', font=self.font, bg=C['field_ro'], fg=C['fg'], relief='flat',
                     padx=4, pady=3, cursor='xterm', takefocus=0, exportselection=True)
        de.grid(row=0, column=1, sticky='nsew', padx=2, pady=2)
        make_readonly(de)
        en = tk.Text(r, height=1, wrap='word', font=self.font, undo=True, maxundo=-1,
                     relief='flat', bd=0, highlightthickness=1, highlightbackground=C['border'],
                     highlightcolor=C['accent'], padx=4, pady=3, exportselection=True)
        en.tag_configure('bad', background=C['bad_bg'], foreground=C['bad_fg'])
        en.grid(row=0, column=2, sticky='nsew', padx=2, pady=2)
        row = {'frame': r, 'info': info, 'de': de, 'en': en, 'index': None}
        for w in (r, info, de, en):
            self._wheel(w)
        de.bind('<Button-3>', lambda e, row=row: popup_edit_menu(e, self._de_extra(row)))
        en.bind('<Button-3>', lambda e, row=row: popup_edit_menu(e, self._en_extra(row)))
        if sys.platform == 'darwin':
            de.bind('<Button-2>', lambda e, row=row: popup_edit_menu(e, self._de_extra(row)))
            en.bind('<Button-2>', lambda e, row=row: popup_edit_menu(e, self._en_extra(row)))
        en.bind('<<Modified>>', lambda e, row=row: self._modified(row))
        en.bind('<FocusIn>', lambda e, row=row: self._focus(row))
        de.bind('<FocusIn>', lambda e, row=row: self._focus(row))
        de.bind('<Button-1>', lambda e, row=row: (de.focus_set(), None)[1])
        info.bind('<Button-1>', lambda e, row=row: en.focus_set())
        en.bind('<Tab>', lambda e: self.move(1))
        en.bind('<Shift-Tab>', lambda e: self.move(-1))
        if en.tk.call('tk', 'windowingsystem') == 'x11':      # Shift+Tab on Linux
            en.bind('<ISO_Left_Tab>', lambda e: self.move(-1))
        en.bind('<Control-Down>', lambda e: self.move(1))
        en.bind('<Control-Up>', lambda e: self.move(-1))
        en.bind('<Prior>', lambda e: self.move(-max(1, self.visible - 1)))
        en.bind('<Next>', lambda e: self.move(max(1, self.visible - 1)))
        en.bind('<Control-d>', lambda e, row=row: self.copy_original(row))
        en.bind('<Control-D>', lambda e, row=row: self.copy_original(row))
        en.bind('<Control-y>', lambda e: (_safe(en.edit_redo), 'break')[1])
        return row

    def _de_extra(self, row):
        return [None, ('Copy German text into the translation', lambda: self.copy_original(row), True)]

    def _en_extra(self, row):
        return [None, ('Copy German original here  (Ctrl+D)', lambda: self.copy_original(row), True),
                ('Clear translation', lambda: self._set_text(row, ''), True)]

    def copy_original(self, row):
        if row['index'] is None:
            return 'break'
        self._set_text(row, self.model.de(row['index']))
        return 'break'

    def _set_text(self, row, s):
        en = row['en']
        en.edit_separator()
        en.delete('1.0', 'end')
        en.insert('1.0', s)
        en.edit_separator()
        en.focus_set()

    def _modified(self, row):
        en = row['en']
        if not en.edit_modified():
            return
        en.edit_modified(False)
        if self._loading or row['index'] is None:
            return
        self.model.set_en(row['index'], en.get('1.0', 'end-1c'))
        self._mark_illegal(row, report=True)
        self._decorate(row)
        old = int(row['en'].cget('height'))
        self._fit(row)
        if int(row['en'].cget('height')) != old:
            self.after_idle(self.refresh)

    def _mark_illegal(self, row, report=False):
        """highlight the characters the game cannot show, as the user types"""
        en = row['en']
        en.tag_remove('bad', '1.0', 'end')
        fn = getattr(self.model, 'illegal_spans', None)
        if fn is None or row['index'] is None:
            return
        s = en.get('1.0', 'end-1c')
        spans = fn(s, row['index'])
        for a, b in spans:
            en.tag_add('bad', '1.0 + %d chars' % a, '1.0 + %d chars' % b)
        if report and hasattr(self.model, 'report_illegal'):
            self.model.report_illegal(''.join(sorted(set(s[a:b] for a, b in spans))))

    def _focus(self, row):
        if row['index'] is None:
            return
        if self.current != row['index']:
            self.current = row['index']
            for r in self.rows:
                self._decorate(r)
            self.model.on_focus(row['index'])

    # ---------------------------------------------------------- layout
    def count(self):
        return self.model.count()

    def _decorate(self, row):
        i = row['index']
        if i is None:
            return
        st = self.model.status(i)
        bg = C['cur'] if i == self.current else C['panel']
        row['frame'].configure(bg=bg, highlightbackground=C['accent'] if i == self.current else C['border'])
        txt, colour = self.model.info(i)
        mark = {'ok': '✔ ', 'warn': '⚠ '}.get(st, '')
        row['info'].configure(text=mark + txt, bg=bg, fg=colour or C['fg'])
        row['en'].configure(bg={'warn': C['warn_bg']}.get(st, C['field']))

    def _fit(self, row):
        """height in display lines (the larger of both columns)"""
        h = 1
        for t in (row['de'], row['en']):
            try:
                n = t.count('1.0', 'end', 'displaylines')
                n = n[0] if isinstance(n, tuple) else n
            except tk.TclError:
                n = None
            if not n:
                n = int(t.index('end-1c').split('.')[0])
            h = max(h, n)
        h = min(h, 12)
        if int(row['de'].cget('height')) != h:
            row['de'].configure(height=h)
            row['en'].configure(height=h)

    def refresh(self, keep_focus=True):
        n = self.count()
        self.top = max(0, min(self.top, n - 1)) if n else 0
        area_h = max(50, self.area.winfo_height())
        focus = self.focus_get()
        focused_index = None
        for r in self.rows:
            if focus is r['en'] and r['index'] is not None:
                focused_index = r['index']
        y = 0
        k = 0
        self._loading = True
        try:
            while self.top + k < n and y < area_h:
                if k >= len(self.rows):
                    self.rows.append(self._make_row())
                row = self.rows[k]
                i = self.top + k
                if row['index'] != i or not keep_focus:
                    row['index'] = i
                    for key, t in (('de', self.model.de(i)), ('en', self.model.en(i))):
                        w = row[key]
                        w.delete('1.0', 'end')
                        w.insert('1.0', t)
                    row['en'].edit_reset()
                    row['en'].edit_modified(False)
                    self._mark_illegal(row)
                self._decorate(row)
                row['frame'].place(x=0, y=y, relwidth=1)
                row['frame'].update_idletasks()
                self._fit(row)
                row['frame'].update_idletasks()
                y += row['frame'].winfo_reqheight()
                k += 1
        finally:
            self._loading = False
        for row in self.rows[k:]:
            row['frame'].place_forget()
            row['index'] = None
        self.visible = k
        full = k if y <= area_h else max(1, k - 1)
        if n:
            self.sb.set(self.top / n, min(1.0, (self.top + full) / n))
        else:
            self.sb.set(0, 1)
        if focused_index is not None:
            self.focus_index(focused_index, scroll=False)

    def _scroll_cmd(self, *a):
        n = self.count()
        if a[0] == 'moveto':
            self.top = int(float(a[1]) * n)
        elif a[0] == 'scroll':
            step = int(a[1]) * (max(1, self.visible - 1) if a[2] == 'pages' else 1)
            self.top += step
        self.top = max(0, min(self.top, n - 1))
        self.refresh()

    def scroll(self, k):
        self.top = max(0, min(self.top + k, self.count() - 1))
        self.refresh()

    def row_of(self, i):
        for r in self.rows:
            if r['index'] == i and r['frame'].winfo_ismapped():
                return r
        return None

    def focus_index(self, i, scroll=True):
        n = self.count()
        if not n:
            return
        i = max(0, min(i, n - 1))
        if scroll:
            last_full = self.top + max(1, self.visible - 1) - 1
            if i < self.top or i > last_full:
                if i > last_full and i - self.top < self.visible + 3:
                    self.top = max(0, i - max(1, self.visible - 2))
                else:
                    self.top = max(0, i - 2) if i < self.top else max(0, min(i, n - max(3, self.visible - 1)))
                self.refresh()
            r = self.row_of(i)
            if r is not None:
                y = r['frame'].winfo_y() + r['frame'].winfo_height()
                if y > self.area.winfo_height() and self.top < i:
                    self.top += 1
                    self.refresh()
        r = self.row_of(i)
        if r is not None:
            r['en'].focus_set()
            r['en'].see('insert')
            self._focus(r)

    def move(self, d):
        cur = self.current if self.current is not None else self.top
        self.focus_index(cur + d)
        return 'break'

    def reload(self, reset=False):
        """the model changed (filter, project): rebuild the visible rows"""
        if reset:
            self.top = 0
            self.current = None
        for r in self.rows:
            r['index'] = None
        self.refresh(keep_focus=False)



def fill_context(t, blocks):
    """write context blocks into a Text widget"""
    t.delete('1.0', 'end')
    mark = None
    for b in blocks:
        t.insert('end', b['head'] + '\n', ('head',))
        for tag, s in b['items']:
            if tag == 'sep':
                t.insert('end', '\n')
            elif tag == 'act':
                t.insert('end', '• ' + s + '\n', ('act',))
            elif tag == 'cond':
                t.insert('end', s + '\n', ('cond',))
            elif tag == 'note':
                t.insert('end', s + '\n', ('note',))
            elif tag == 'this':
                mark = t.index('end-1c')
                t.insert('end', s + '\n', ('dlg', 'this'))
            else:
                t.insert('end', s + '\n', ('dlg',))
        t.insert('end', '\n')
    if mark:
        t.see(mark)
    else:
        t.see('1.0')


def context_text(parent, app):
    f, t = scrolled(parent, tk.Text, height=8, wrap='word', font=app.text_font, bg=C['field_ro'],
                    padx=6, pady=4, spacing1=1, spacing3=1)
    make_readonly(t)
    t.tag_configure('head', foreground=C['accent'], font='TkHeadingFont', spacing1=4)
    t.tag_configure('act', lmargin1=8, lmargin2=22)
    t.tag_configure('cond', lmargin1=22, lmargin2=22, foreground=C['warn'])
    t.tag_configure('note', lmargin1=22, lmargin2=22, foreground=C['dim'])
    t.tag_configure('dlg', lmargin1=8, lmargin2=52, foreground=C['fg'])
    t.tag_configure('this', background=C['ctx_this'])
    return f, t

CODE_RE = re.compile(r'\{\{|\{p\}|\{c\d+\}|\{v\d+\}|\{x[0-9A-Fa-f]{2}\}|\{crlf\}')


def illegal_spans(s, fr=None):
    """character ranges the game cannot show: not in code page 437, or without a glyph in
    the font used for this text.  Control codes {..} are skipped."""
    out = []
    skip = set()
    for m in CODE_RE.finditer(s):
        skip.update(range(m.start(), m.end()))
    for k, ch in enumerate(s):
        if k in skip or ch in '\n\r':
            continue
        try:
            b = ch.encode('cp437')[0]
        except UnicodeEncodeError:
            out.append((k, k + 1))
            continue
        if fr is not None and b >= 0x20 and fr.glyph(b) is None:
            out.append((k, k + 1))
    return out


# ======================================================= shared text-model logic
class _EntryModel:
    """model callbacks shared by the Text and Program-strings tabs (self.items = entries)"""

    def count(self):
        return len(self.items)

    def de(self, i):
        return self.items[i]['source']

    def en(self, i):
        return self.items[i].get('translation') or ''

    def set_en(self, i, s):
        e = self.items[i]
        if s == (e.get('translation') or ''):
            return
        e['translation'] = s
        self.app.set_dirty()
        if e is self.cur:
            self._changed_soon()

    def status(self, i):
        e = self.items[i]
        if self.app.warnings(e):
            return 'warn'
        return 'ok' if e.get('translation') else ''

    def illegal_spans(self, s, i=None):
        e = self.items[i] if i is not None else self.cur
        return illegal_spans(s, self.app.font_for(e) if e else None)

    def report_illegal(self, chars):
        if chars:
            self.app.status('⚠ The game cannot show: %s   (marked red; not in its font or code page)'
                            % '  '.join(chars), warn=True)
        else:
            self.app.status('')

    def _changed_soon(self):
        if getattr(self, '_ch_job', None):
            self.after_cancel(self._ch_job)
        self._ch_job = self.after(150, self._changed)

    def _changed(self):
        self._ch_job = None

    def next_untranslated(self):
        if not self.items:
            return
        start = (self.editor.current if self.editor.current is not None else -1) + 1
        n = len(self.items)
        for k in range(n):
            i = (start + k) % n
            if not self.items[i].get('translation'):
                self.editor.focus_index(i)
                return
        messagebox.showinfo(APP, 'Every line shown is translated.', parent=self)


def preview_canvas(parent, height=110):
    cf = ttk.Frame(parent)
    c = tk.Canvas(cf, height=height, bg=C['preview'], highlightthickness=0)
    ys = ttk.Scrollbar(cf, orient='vertical', command=c.yview)
    c.configure(yscrollcommand=ys.set)
    ys.pack(side='right', fill='y')
    c.pack(fill='both', expand=True)
    return cf, c


# ================================================================== Text tab
class TextTab(ttk.Frame, _EntryModel):
    ALL = 'All locations'
    SPEAKERS = ['all', 'player choice', 'player comment', 'other character']

    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.items = []
        self.cur = None
        self.preview_img = None
        # ---- filter bar
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=6, pady=(6, 2))
        ttk.Label(bar, text='Search:').pack(side='left')
        self.q = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.q, width=28)
        e.pack(side='left', padx=(4, 10))
        self.search_entry = e
        e.bind('<Return>', lambda ev: self.apply_filter())
        e.bind('<KeyRelease>', lambda ev: self._filter_soon())
        ttk.Label(bar, text='Speaker:').pack(side='left')
        self.who = tk.StringVar(value='all')
        cb = ttk.Combobox(bar, textvariable=self.who, state='readonly', width=15, values=self.SPEAKERS)
        cb.pack(side='left', padx=(4, 10))
        cb.bind('<<ComboboxSelected>>', lambda ev: self.apply_filter())
        ttk.Label(bar, text='Location:').pack(side='left')
        self.loc = tk.StringVar(value=self.ALL)
        self.loc_cb = ttk.Combobox(bar, textvariable=self.loc, state='readonly', width=36, values=[self.ALL])
        self.loc_cb.pack(side='left', padx=(4, 10))
        self.loc_cb.bind('<<ComboboxSelected>>', lambda ev: self.apply_filter())
        ttk.Button(bar, text='Next untranslated  (F3)', command=self.next_untranslated).pack(side='left', padx=6)
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=6, pady=(0, 2))
        self.untranslated = tk.BooleanVar()
        ttk.Checkbutton(bar, text='Untranslated only', variable=self.untranslated,
                        command=self.apply_filter).pack(side='left', padx=(0, 4))
        self.problems_only = tk.BooleanVar()
        ttk.Checkbutton(bar, text='With problems', variable=self.problems_only,
                        command=self.apply_filter).pack(side='left', padx=4)
        self.count_lbl = ttk.Label(bar, text='', foreground=C['dim'])
        self.count_lbl.pack(side='right')
        # ---- editor + bottom panes
        pw = ttk.PanedWindow(self, orient='vertical')
        pw.pack(fill='both', expand=True, padx=6, pady=4)
        self.editor = RowEditor(pw, self, font=app.text_font)
        pw.add(self.editor, weight=4)
        bottom = ttk.PanedWindow(pw, orient='horizontal')
        pw.add(bottom, weight=2)
        self._panes = (pw, bottom)
        self.bind('<Map>', self._first_layout, add=True)
        pf = ttk.LabelFrame(bottom, text='Game-font preview')
        bottom.add(pf, weight=3)
        top = ttk.Frame(pf)
        top.pack(fill='x')
        self.pv_info = ttk.Label(top, text='', foreground=C['dim'])
        self.pv_info.pack(side='left', padx=4)
        self.zoom = tk.IntVar(value=2)
        for z in (3, 2, 1):
            ttk.Radiobutton(top, text='%dx' % z, value=z, variable=self.zoom,
                            command=self.update_preview).pack(side='right')
        cf, self.pv_canvas = preview_canvas(pf)
        cf.pack(fill='both', expand=True, padx=4, pady=2)
        self.pv_canvas.bind('<Configure>', lambda e: self._preview_soon())
        self.pv_problems = tk.Label(pf, text='', fg=C['warn'], bg=C['bg'], anchor='w', justify='left',
                                    wraplength=600)
        self.pv_problems.pack(fill='x', padx=4, pady=(0, 4))
        pf.bind('<Configure>', lambda e: self.pv_problems.configure(wraplength=max(200, e.width - 20)))
        cfr = ttk.LabelFrame(bottom, text='The conversation around this line')
        bottom.add(cfr, weight=2)
        f, self.ctx = context_text(cfr, app)
        f.pack(fill='both', expand=True, padx=2, pady=2)
        self._filter_job = None

    def _first_layout(self, e=None):
        if getattr(self, '_laid_out', False):
            return
        self._laid_out = True

        def go():
            pw, bottom = self._panes
            h = pw.winfo_height()
            w = bottom.winfo_width()
            if h > 400:
                pw.sashpos(0, h - max(270, h // 3))
            if w > 900:
                bottom.sashpos(0, int(w * 0.52))
        self.after(50, go)

    # ------------------------------------------------------------ model API
    def info(self, i):
        e = self.items[i]
        fname, bid, node = e['id'].split('/')
        spk = {'choice': 'player choice', 'player': 'player thinks', 'other': 'other'}.get(who_of(e), '')
        lab = '%s\n#%s %s' % (short_block(fname, bid), node, spk)
        return lab, SPEAKER_COLOURS.get(who_of(e))

    def on_focus(self, i):
        self.cur = self.items[i]
        self.update_preview()
        self.update_context()

    def _changed(self):
        self._ch_job = None
        self.update_preview()

    # ------------------------------------------------------------ filter
    def _filter_soon(self):
        if self._filter_job:
            self.after_cancel(self._filter_job)
        self._filter_job = self.after(300, self.apply_filter)

    def fill_locations(self):
        groups = {}
        for e in self.app.entries:
            if e['file'] == 'XP00.EXE':
                continue
            k = location_key(e)
            groups[k] = groups.get(k, 0) + 1
        self.loc_labels = {}
        for k in sorted(groups):
            self.loc_labels['%s  (%d)' % (location_title(k), groups[k])] = k
        self.loc_cb.configure(values=[self.ALL] + list(self.loc_labels))
        if self.loc.get() not in self.loc_labels:
            self.loc.set(self.ALL)

    def apply_filter(self, keep=True):
        self._filter_job = None
        if not self.app.proj:
            self.items = []
            self.editor.reload(True)
            return
        q = self.q.get().strip().lower()
        who = {'player choice': 'choice', 'player comment': 'player',
               'other character': 'other'}.get(self.who.get())
        loc = getattr(self, 'loc_labels', {}).get(self.loc.get())
        out = []
        for e in self.app.entries:
            if e['file'] == 'XP00.EXE':
                continue
            if who and who_of(e) != who:
                continue
            if loc is not None and location_key(e) != loc:
                continue
            tr = e.get('translation') or ''
            if self.untranslated.get() and tr:
                continue
            if q and q not in e['source'].lower() and q not in tr.lower() and q not in e['id'].lower():
                continue
            if self.problems_only.get() and not self.app.warnings(e):
                continue
            out.append(e)
        cur = self.cur
        self.items = out
        total = sum(1 for e in self.app.entries if e['file'] != 'XP00.EXE')
        self.count_lbl.configure(text='%d / %d shown' % (len(out), total))
        self.editor.reload(reset=True)
        if keep and cur in out:
            self.editor.focus_index(out.index(cur))
        elif out:
            self.after(50, lambda: self.editor.focus_index(0))

    def goto(self, eid):
        e = self.app.by_id.get(eid)
        if e is None:
            return
        if e not in self.items:
            self.q.set('')
            self.loc.set(self.ALL)
            self.who.set('all')
            self.untranslated.set(False)
            self.problems_only.set(False)
            self.apply_filter(keep=False)
        self.editor.focus_index(self.items.index(e))

    # ------------------------------------------------------------ preview
    def _preview_soon(self):
        if getattr(self, '_pv_job', None):
            self.after_cancel(self._pv_job)
        self._pv_job = self.after(120, self.update_preview)

    def update_preview(self):
        self._pv_job = None
        c = self.pv_canvas
        c.delete('all')
        e = self.cur
        if e is None:
            self.pv_info.configure(text='')
            self.pv_problems.configure(text='')
            return
        fr = self.app.font_for(e)
        tr = e.get('translation') or ''
        original = not tr.strip()
        t = e['source'] if original else tr
        try:
            raw = dialog.from_text(t)
        except ValueError as ex:
            self.pv_info.configure(text='cannot show: %s' % ex)
            self.pv_problems.configure(text='⚠ %s' % ex, fg=C['warn'])
            return
        z = self.zoom.get()
        gpv = self.app.game_preview()
        kind, menu = self._preview_kind(e)
        lim = None
        if gpv is None:                       # fall back to the plain preview
            im, _ = render.render_bubble(fr, raw, scale=z, canvas_bg=PREVIEW_BG)
            pages = render.split_pages(raw)
            info = '%d speech bubble%s' % (len(pages), 's' if len(pages) != 1 else '')
        elif menu is not None:
            opts, sel = menu
            im, ws = gpv.menu(opts, sel, kind, scale=z)
            info = '%s menu, option %d of %d  –  wraps at 280 px' % (
                'System' if kind == 'system' else 'Choice', sel + 1, len(opts))
        else:
            im, ws = gpv.bubbles(raw, kind, scale=z)
            npages = max([p for p, _, _ in ws] or [1])
            who = {'player': 'player', 'npc': 'other character', 'system': 'system text'}[kind]
            info = '%d bubble%s (%s)  –  widths %s px (max %d)' % (
                npages, 's' if npages != 1 else '', who, ', '.join(str(w) for _, _, w in ws[:8]) +
                (', …' if len(ws) > 8 else ''), MAX_LINE_PX)
            lim = ((MAX_LINE_PX + 0x17) & ~7) * z     # widest bubble the original texts use
        self.pv_info.configure(text=('GERMAN ORIGINAL – ' if original else '') + info)
        self.preview_img = to_photo(im)
        cw = max(c.winfo_width(), im.width + 8)
        x = max(4, (cw - im.width) // 2)
        c.create_image(x, 4, anchor='nw', image=self.preview_img)
        if lim:
            x0 = max(4, (cw - lim) // 2)
            c.create_rectangle(x0, 2, x0 + lim, im.height + 6, outline=C['border'], dash=(3, 3))
        c.configure(scrollregion=(0, 0, cw, im.height + 10))
        probs = self.app.warnings(e) if not original else []
        self.pv_problems.configure(text=('⚠ ' + '\n⚠ '.join(probs)) if probs else
                                   ('No problems.' if not original else ''),
                                   fg=C['warn'] if probs else C['ok'])
        r = self.editor.row_of(self.editor.current) if self.editor.current is not None else None
        if r is not None:
            self.editor._decorate(r)

    def _preview_kind(self, e):
        """How the game shows this node: ('player'|'npc'|'system', None) for a bubble,
        or ('talk'|'system', (option texts, selected)) for a choice menu."""
        fname, bid, k = e['id'].split('/')
        k = int(k)
        system = fname == 'DIALOG.DAT' and bid in ('0', '1', '18')   # game menu, help, F10 menu (08FB:0B81)
        try:
            nodes = self.app._block(fname, bid)
            typ = nodes[k]['type']
        except Exception:
            return ('player', None)
        if typ == 0:
            for nd in nodes:
                lst = nd['list']
                if lst and k in lst and len(lst) > 1:
                    opts = []
                    for j in lst:
                        oe = self.app.by_id.get('%s/%s/%d' % (fname, bid, j))
                        t = (oe.get('translation') or oe['source']) if oe else ''
                        try:
                            opts.append(dialog.from_text(t))
                        except ValueError:
                            opts.append(b'?')
                    return ('system' if system else 'talk', (opts, lst.index(k)))
        if system:
            return ('system', None)
        return ('npc' if typ == 2 else 'player', None)

    def update_context(self):
        e = self.cur
        if e is None:
            self.ctx.delete('1.0', 'end')
            return
        fill_context(self.ctx, self.app.describe(e))


# ======================================================== Program strings tab
class ExeTab(ttk.Frame, _EntryModel):
    GROUPS = ['all'] + [g for _, _, g in EXE_GROUPS]

    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.items = []
        self.cur = None
        top = ttk.Frame(self)
        top.pack(fill='x', padx=6, pady=(6, 2))
        ttk.Label(top, text='Texts stored inside XP00.EXE. Screen texts can grow (they are moved to free space, '
                            'or into an extra data segment). DOS messages, the name prompt and the default name '
                            'have a fixed size. The layout character in front of screen and credits lines is '
                            'kept for you (choose the alignment under the preview); keep %s and {crlf}.',
                  wraplength=1100, justify='left').pack(side='left')
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=6, pady=2)
        ttk.Label(bar, text='Group:').pack(side='left')
        self.group = tk.StringVar(value='all')
        cb = ttk.Combobox(bar, textvariable=self.group, state='readonly', width=26, values=self.GROUPS)
        cb.pack(side='left', padx=4)
        cb.bind('<<ComboboxSelected>>', lambda e: self.apply_filter())
        ttk.Label(bar, text='Search:').pack(side='left', padx=(10, 0))
        self.q = tk.StringVar()
        en = ttk.Entry(bar, textvariable=self.q, width=24)
        en.pack(side='left', padx=4)
        en.bind('<KeyRelease>', lambda e: self.apply_filter())
        self.untranslated = tk.BooleanVar()
        ttk.Checkbutton(bar, text='Untranslated only', variable=self.untranslated,
                        command=self.apply_filter).pack(side='left', padx=8)
        self.count_lbl = ttk.Label(bar, text='', foreground=C['dim'])
        self.count_lbl.pack(side='right')
        pw = ttk.PanedWindow(self, orient='vertical')
        pw.pack(fill='both', expand=True, padx=6, pady=4)
        self.editor = RowEditor(pw, self, font=app.text_font)
        pw.add(self.editor, weight=4)
        cf = ttk.LabelFrame(pw, text='Preview as in the game (current line framed) and notes')
        pw.add(cf, weight=2)
        self.msg = ttk.Label(cf, text='', foreground=C['warn'])
        self.msg.pack(fill='x', padx=4)
        ab = ttk.Frame(cf)
        ab.pack(fill='x', padx=4)
        self.align_lbl = ttk.Label(ab, text='')
        self.align_lbl.pack(side='left')
        self.align = tk.StringVar()
        self.align_cb = ttk.Combobox(ab, textvariable=self.align, state='readonly', width=34,
                                     values=list(ALIGN_NAMES.values()))
        self.align_cb.bind('<<ComboboxSelected>>', lambda ev: self._set_align())
        self.pv_title = ttk.Label(ab, text='', foreground=C['dim'])
        self.pv_title.pack(side='right')
        f, self.pv = preview_canvas(cf, height=200)
        f.pack(fill='both', expand=True, padx=4, pady=2)
        self.note = ttk.Label(cf, text='', foreground=C['dim'], wraplength=1100, justify='left')
        self.note.pack(fill='x', padx=4, pady=(0, 4))

    def apply_filter(self):
        g = self.group.get()
        q = self.q.get().strip().lower()
        self.items = [e for e in self.app.entries if e['file'] == 'XP00.EXE'
                      and (g == 'all' or exe_group(e) == g)
                      and not (self.untranslated.get() and e.get('translation'))
                      and (not q or q in e['source'].lower() or q in (e.get('translation') or '').lower())]
        self.count_lbl.configure(text='%d strings' % len(self.items))
        self.editor.reload(reset=True)

    # the layout character (f/u/c, # % ^ * ?) is kept out of the editor and put back on save
    def _code(self, e):
        return project.layout_code(e)

    def _cur_code(self, e):
        c = self._code(e)
        t = e.get('translation') or ''
        if c in ('f', 'u', 'c') and t[:1] in ('f', 'u', 'c'):
            return t[:1]
        return c

    def de(self, i):
        e = self.items[i]
        return e['source'][1:] if self._code(e) else e['source']

    def en(self, i):
        e = self.items[i]
        t = e.get('translation') or ''
        if t and self._code(e):
            return t[1:] if t[:1] in ('fuc' if self._code(e) in 'fuc' else self._code(e)) else t
        return t

    def set_en(self, i, s):
        e = self.items[i]
        if s and self._code(e):
            s = self._cur_code(e) + s
        _EntryModel.set_en(self, i, s)

    def illegal_spans(self, s, i=None):
        return _EntryModel.illegal_spans(self, s, i)

    def info(self, i):
        e = self.items[i]
        t = e.get('translation') or e['source']
        try:
            n = len(project.exe_text_to_bytes(t))
        except UnicodeEncodeError:
            n = -1
        off = e['id'].split('/')[1]
        c = self._cur_code(e)
        how = ('  ' + ALIGN_SHORT.get(c, '')) if c else ''
        if e.get('max_bytes') is not None:
            s = '%s · %s\n%d / %d bytes' % (off, exe_group(e), n, e['max_bytes'])
        else:
            s = '%s · %s\n%d bytes%s' % (off, exe_group(e), n, how)
        return s, None

    def on_focus(self, i):
        self.cur = self.items[i]
        self._show()

    def _changed(self):
        self._ch_job = None
        self._show()

    def _set_align(self):
        e = self.cur
        if e is None:
            return
        code = {v: k for k, v in ALIGN_NAMES.items()}.get(self.align.get())
        if not code or code == self._cur_code(e):
            return
        body = (e.get('translation') or e['source'])[1:]
        e['translation'] = code + body
        self.app.set_dirty()
        self.editor.refresh(keep_focus=False)
        self._show()

    def _line_bytes(self, eid):
        le = self.app.by_id.get(eid)
        if le is None:
            return b''
        try:
            return project.exe_text_to_bytes(le.get('translation') or le['source'])
        except UnicodeEncodeError:
            return le['source'].encode('cp437', 'replace')

    def _show(self):
        e = self.cur
        if e is None:
            return
        p = self.app.warnings(e)
        self.msg.configure(text=('⚠ ' + '; '.join(p)) if p else '')
        code = self._code(e)
        if code in ('f', 'u', 'c'):
            self.align_lbl.configure(text='Alignment: ')
            self.align.set(ALIGN_NAMES[self._cur_code(e)])
            self.align_cb.pack(side='left', after=self.align_lbl)
        else:
            self.align_cb.pack_forget()
            self.align_lbl.configure(text=('Credits style: ' + CREDIT_NAMES[code]) if code else '')
        c = self.pv
        c.delete('all')
        self._img = None
        self.pv_title.configure(text='')
        t = e.get('translation') or e['source']
        font = project.exe_font(e)
        note = e.get('note') or ''
        if code:
            note = re.sub(r'\s*First character is .*?keep it\.', '', note).strip()
        if font == 'console':
            self.note.configure(text='Text-mode message, printed by DOS.   %s' % note)
            c.create_text(8, 6, anchor='nw', fill=C['dim'], font='TkFixedFont',
                          text=t.replace('{crlf}', '⏎') + '\n(text-mode message, printed by DOS)')
            return
        gpv = self.app.game_preview()
        pg = self.app.screen_page_of(e)
        im = None
        extra = ''
        if gpv is not None:
            try:
                if pg:
                    kind, title, ids, k = pg
                    lines = [self._line_bytes(i) for i in ids]
                    self.pv_title.configure(text=title)
                    if kind == 'page':
                        im, inf = gpv.page(lines, k)
                        extra = 'Page width %d px (set by its widest line; up to about %d px fit).' % (
                            inf['page_width'], SCREEN_LINE_PX)
                        if not inf['shown']:
                            extra += ('  This line is NOT shown by the game: its first character is not a '
                                      'layout code (c, f or u), so the game skips it - as it does with the '
                                      'German original. Put c in front to show it centred.')
                    elif kind == 'credits':
                        im = gpv.credits(lines, k)
                    else:
                        im = gpv.joystick(lines, k)
                elif e['id'] in ('XP00.EXE/0774', 'XP00.EXE/1A1E'):
                    self.pv_title.configure(text='Name prompt (title menu, new game)')
                    im = gpv.name_prompt(self._line_bytes('XP00.EXE/0774'),
                                         self._line_bytes('XP00.EXE/1A1E'),
                                         0 if e['id'].endswith('0774') else 1)
                    if e['id'].endswith('1A1E'):
                        extra = ('Starting value of the player-name variable. The game always replaces it with the typed '
                                 'name or the name from a save, so players never see it (the port shows it '
                                 'when started with --level). The preview uses it for {v0}.')
                elif e['id'] in ('XP00.EXE/1A2F', 'XP00.EXE/1A41'):
                    self.pv_title.configure(text='Game menu (Esc)')
                    gpv.music_text = self._line_bytes(e['id'])
                    opts = []
                    for j in (1, 2, 3, 4, 5):
                        oe = self.app.by_id.get('DIALOG.DAT/0/%d' % j)
                        opts.append(dialog.from_text((oe.get('translation') or oe['source']) if oe else ''))
                    im, _ = gpv.menu(opts, 3, 'system')
            except Exception:
                traceback.print_exc()
                im = None
        if im is None:
            try:
                b = project.exe_text_to_bytes(t)
            except UnicodeEncodeError as ex:
                c.create_text(8, 6, anchor='nw', fill=C['warn'], text=str(ex))
                return
            im, _ = render.render_paragraph(self.app.font_for(e), b, width=SCREEN_LINE_PX + 20, scale=2,
                                            bg=PREVIEW_BG)
        self.note.configure(text='Font: %s.   %s   %s' % (font, note, extra))
        self._img = to_photo(im)
        cw = max(c.winfo_width(), im.width + 16)
        c.create_image(max(8, (cw - im.width) // 2), 6, anchor='nw', image=self._img)
        c.configure(scrollregion=(0, 0, cw, im.height + 12))
        if pg and pg[0] == 'credits':          # scroll the current credits line into view
            c.update_idletasks()
            frac = max(0.0, pg[3] / max(1, len(pg[2])) - 0.15)
            c.yview_moveto(frac)


ALIGN_NAMES = {'f': 'justified (f)', 'u': 'left – last line of a paragraph (u)', 'c': 'centred (c)'}
ALIGN_SHORT = {'f': 'justified', 'u': 'left', 'c': 'centred', '#': 'credits heading',
               '%': 'credits LIVECLUB', '^': 'credits company', '*': 'credits name', '?': 'credits title'}
CREDIT_NAMES = {'#': 'heading (big font)', '%': 'LIVECLUB (big font)', '^': 'company name (big font)',
                '*': 'name (small font)', '?': 'small heading (small font)'}


# ================================================================ Images tab
def asset_kind(m):
    k = m['kind']
    if k == 'raw4':
        return 'screen' if (m['w'], m['h']) == (320, 200) else 'button'
    return {'raw8': 'panel', 'rle': 'sprite', 'tiles': 'tiles'}.get(k, k)


class ImageTab(ttk.Frame):
    TIPS = {
        'screen': 'Full-screen picture (320x200). Keep the size. The PNG is indexed with the game\'s own '
                  'palette: every pixel keeps exactly the palette entry you paint it with.',
        'button': 'Button or small picture. Keep the size.',
        'panel': 'Part of the bottom control panel. Keep the size.',
        'sprite': 'Sprite: the transparent palette entry (shown magenta) marks see-through pixels. Keep the '
                  'size. Pixels keep exactly the palette entry you paint them with.',
        'tiles': 'Level tile sheet: 16 tiles of 16x16 pixels per row. Signs and posters in the scenery are '
                 'here. A tile used several times changes everywhere. Below: the whole level.',
        'font': 'Glyph sheet: 16 cells per row starting at code 0x20 (CP437); the last cell is 0xE1 (ß). '
                'Magenta = outside the glyph; dark grey = transparent pixel inside the glyph box; white / blue '
                'ramp = glyph pixels. The non-magenta box gives the glyph width (advance) and height. Draw new '
                'letters into empty cells: é 0x82, è 0x8A, ê 0x88, à 0x85, â 0x83, ç 0x87, ñ 0xA4, á 0xA0, '
                'í 0xA1, ó 0xA2, ú 0xA3.',
    }
    KINDS = ['all', 'screen', 'button', 'panel', 'sprite', 'tiles', 'font']

    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.assets = []
        self.imgs = []
        pw = ttk.PanedWindow(self, orient='horizontal')
        pw.pack(fill='both', expand=True, padx=6, pady=6)
        left = ttk.Frame(pw)
        pw.add(left, weight=2)
        bar = ttk.Frame(left)
        bar.pack(fill='x')
        self.kind = tk.StringVar(value='all')
        cb = ttk.Combobox(bar, textvariable=self.kind, state='readonly', width=12, values=self.KINDS)
        cb.pack(side='left')
        cb.bind('<<ComboboxSelected>>', lambda e: self.fill())
        self.mod_only = tk.BooleanVar()
        ttk.Checkbutton(bar, text='Modified', variable=self.mod_only, command=self.fill).pack(side='left', padx=6)
        self.q = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.q, width=14)
        e.pack(side='right')
        e.bind('<KeyRelease>', lambda ev: self.fill())
        ttk.Label(bar, text='Find:').pack(side='right')
        f = ttk.Frame(left)
        f.pack(fill='both', expand=True, pady=4)
        self.tree = ttk.Treeview(f, columns=('file', 'kind', 'size', 'mod'), show='headings', selectmode='browse')
        for c, t, w in (('file', 'File', 280), ('kind', 'Kind', 80), ('size', 'Size', 70), ('mod', 'Modified', 64)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=px(w), stretch=(c == 'file'), anchor='w')
        sb = ttk.Scrollbar(f, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self.tree.tag_configure('mod', foreground=C['ok'])
        self.tree.bind('<<TreeviewSelect>>', lambda e: self.show())
        btn = ttk.Frame(left)
        btn.pack(fill='x')
        ttk.Button(btn, text='Export PNG...', command=self.export).pack(side='left')
        ttk.Button(btn, text='Import PNG...', command=self.import_one).pack(side='left', padx=4)
        ttk.Button(btn, text='Open in editor', command=self.open_editor).pack(side='left')
        ttk.Button(btn, text='Show folder', command=self.open_folder).pack(side='left', padx=4)
        ttk.Button(btn, text='Revert to original', command=self.revert).pack(side='left')
        right = ttk.Frame(pw)
        pw.add(right, weight=3)
        rb = ttk.Frame(right)
        rb.pack(fill='x')
        ttk.Button(rb, text='Reload', style='Small.TButton', command=self.show).pack(side='left')
        self.zoom = tk.IntVar(value=2)
        for z in (4, 3, 2, 1):
            ttk.Radiobutton(rb, text='%dx' % z, value=z, variable=self.zoom, command=self.show).pack(side='right')
        ttk.Label(rb, text='Zoom:').pack(side='right')
        self.info = ttk.Label(right, text='', justify='left')
        self.info.pack(fill='x', pady=2)
        right.bind('<Configure>', lambda e: self.info.configure(wraplength=max(200, e.width - 10)))
        cf = ttk.Frame(right)
        cf.pack(fill='both', expand=True)
        self.canvas = tk.Canvas(cf, bg=C['canvas'], highlightthickness=0)
        xs = ttk.Scrollbar(cf, orient='horizontal', command=self.canvas.xview)
        ys = ttk.Scrollbar(cf, orient='vertical', command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=xs.set, yscrollcommand=ys.set)
        ys.pack(side='right', fill='y')
        xs.pack(side='bottom', fill='x')
        self.canvas.pack(fill='both', expand=True)

    def load(self):
        P = self.app.proj
        self.assets = []
        mp = os.path.join(P, 'images', 'manifest.json')
        for m in (json.load(open(mp)) if os.path.exists(mp) else []):
            self.assets.append(dict(file='images/' + m['png'], kind=asset_kind(m), w=m['w'], h=m['h'],
                                    level=m['file'][:6] if m['file'].startswith('LEVL') else None))
        fp = os.path.join(P, 'fonts', 'manifest.json')
        for m in (json.load(open(fp)) if os.path.exists(fp) else []):
            self.assets.append(dict(file='fonts/' + m['png'], kind='font', w=0, h=0, level=None,
                                    font='%s/%d' % (m['file'], m['index']), json='fonts/' + m['json']))
        self.fill()

    def is_modified(self, a):
        P = self.app.proj
        try:
            cur = open(os.path.join(P, a['file']), 'rb').read()
            org = open(os.path.join(P, 'originals', a['file']), 'rb').read()
            if cur != org:
                return True
            if a.get('json'):
                return open(os.path.join(P, a['json']), 'rb').read() != \
                    open(os.path.join(P, 'originals', a['json']), 'rb').read()
        except OSError:
            return False
        return False

    def _size(self, a):
        if a['w']:
            return '%dx%d' % (a['w'], a['h'])
        try:
            with open(os.path.join(self.app.proj, a['file']), 'rb') as f:
                h = f.read(24)
            import struct
            return '%dx%d' % struct.unpack('>II', h[16:24])
        except Exception:
            return ''

    def fill(self):
        t = self.tree
        sel = t.selection()
        t.delete(*t.get_children())
        q = self.q.get().strip().lower()
        k = self.kind.get()
        for i, a in enumerate(self.assets):
            if k != 'all' and a['kind'] != k:
                continue
            mod = self.is_modified(a)
            if self.mod_only.get() and not mod:
                continue
            if q and q not in a['file'].lower():
                continue
            t.insert('', 'end', iid=str(i), values=(a['file'], a['kind'], self._size(a), 'yes' if mod else ''),
                     tags=('mod',) if mod else ())
        keep = [s for s in sel if t.exists(s)]
        if keep:
            t.selection_set(keep)
            t.see(keep[0])

    def selected(self):
        s = self.tree.selection()
        return self.assets[int(s[0])] if s else None

    def _photo(self, path, z):
        if not os.path.exists(path):
            return None
        im = Image.open(path)
        if im.mode == 'P' and 'transparency' in im.info:
            im = im.convert('RGBA')
        if im.mode == 'RGBA':                    # transparency as the canvas colour
            bg = Image.new('RGBA', im.size, (58, 60, 66, 255))
            bg.alpha_composite(im)
            im = bg
        im = im.convert('RGB')
        if z > 1:
            im = im.resize((im.width * z, im.height * z))
        return to_photo(im), im.width, im.height

    def show(self):
        c = self.canvas
        c.delete('all')
        self.imgs = []
        a = self.selected()
        if a is None:
            self.info.configure(text='')
            return
        z = self.zoom.get()
        P = self.app.proj
        cur = os.path.join(P, a['file'])
        org = os.path.join(P, 'originals', a['file'])
        mod = self.is_modified(a)
        lines = ['%s   ·   %s   ·   %s%s' % (a['file'], a['kind'], self._size(a),
                                             '   ·   MODIFIED' if mod else ''), self.TIPS.get(a['kind'], '')]
        if not os.path.exists(org):
            lines.append('⚠ No original copy in the project (made by an older version): use Project → '
                         'Refresh project to create the originals folder.')
        self.info.configure(text='\n'.join(lines))
        x, y = 8, 8
        hmax = 0
        for label, p in (('Original', org), ('Current (used for the build)', cur) if mod else (None, None)):
            if p is None:
                continue
            r = self._photo(p, z)
            if r is None:
                continue
            img, w, h = r
            self.imgs.append(img)
            c.create_text(x, y, text=label, anchor='nw', fill=C['dim'])
            c.create_image(x, y + 20, anchor='nw', image=img)
            x += w + 24
            hmax = max(hmax, h)
        y += hmax + 32
        if a['kind'] == 'font':
            fr = self.app.checker.font(a['font'])
            b = 'Ça été très bien! Übermäßig schön, 0123456789.'.encode('cp437', 'replace')
            im = Image.new('RGB', (max(320, fr.line_width(b) + 8), fr.font.height + 6), PREVIEW_BG)
            fr.draw_line(im, 4, 3, b)
            im = im.resize((im.width * z, im.height * z))
            ph = to_photo(im)
            self.imgs.append(ph)
            c.create_text(8, y, text='Sample text with the current sheet (missing letters stay invisible)',
                          anchor='nw', fill=C['dim'])
            c.create_image(8, y + 20, anchor='nw', image=ph)
            y += im.height + 28
        if a.get('level'):
            rp = os.path.join(P, 'reference', 'maps', a['level'] + '.png')
            r = self._photo(rp, 1 if z < 3 else 2)
            if r:
                img, w, h = r
                self.imgs.append(img)
                lv = int(a['level'][4:6])
                c.create_text(8, y, text='The whole level (original): %s' % LEVEL_NAMES.get(lv, ''),
                              anchor='nw', fill=C['dim'])
                c.create_image(8, y + 20, anchor='nw', image=img)
                x = max(x, w + 16)
                y += h + 28
        c.configure(scrollregion=(0, 0, x + 8, y + 8))

    def export(self):
        a = self.selected()
        if not a:
            return
        p = filedialog.asksaveasfilename(parent=self, defaultextension='.png',
                                         initialfile=os.path.basename(a['file']),
                                         filetypes=[('PNG picture', '*.png')])
        if p:
            shutil.copyfile(os.path.join(self.app.proj, a['file']), p)
            self.app.status('exported %s' % p)

    def import_one(self):
        a = self.selected()
        if not a:
            messagebox.showinfo(APP, 'Select a picture first.', parent=self)
            return
        f = filedialog.askopenfilename(parent=self, title='PNG to use for %s' % a['file'],
                                       filetypes=[('PNG picture', '*.png')])
        if not f:
            return
        try:
            new = Image.open(f)
            old = Image.open(os.path.join(self.app.proj, 'originals', a['file']))
            if a['kind'] != 'font' and new.size != old.size:
                raise ValueError('The picture must be %dx%d pixels (this one is %dx%d).' % (old.size + new.size))
        except Exception as ex:
            messagebox.showerror(APP, str(ex), parent=self)
            return
        shutil.copyfile(f, os.path.join(self.app.proj, a['file']))
        self.changed(a)

    def open_editor(self):
        a = self.selected()
        if a:
            open_path(os.path.join(self.app.proj, a['file']))

    def open_folder(self):
        a = self.selected()
        if a:
            open_path(os.path.dirname(os.path.join(self.app.proj, a['file'])))

    def revert(self):
        a = self.selected()
        if not a:
            return
        P = self.app.proj
        org = os.path.join(P, 'originals', a['file'])
        if not os.path.exists(org):
            messagebox.showerror(APP, 'No original copy available.', parent=self)
            return
        if messagebox.askyesno(APP, 'Discard your changes to %s?' % a['file'], parent=self):
            shutil.copyfile(org, os.path.join(P, a['file']))
            if a.get('json'):
                shutil.copyfile(os.path.join(P, 'originals', a['json']), os.path.join(P, a['json']))
            self.changed(a)

    def changed(self, a):
        if a['kind'] == 'font':
            self.app.reload_fonts()
        self.fill()
        self.show()
        self.app.update_progress()


# ================================================================== Music tab
class MusicTab(ttk.Frame):
    """Plays the game's music with the bundled audio library (bslib/miniaudio): the AdLib
    arrangement is synthesised by an emulated OPL chip, the Sound Blaster arrangement is
    mixed from the instrument samples."""

    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.player = None
        self.data = None
        self.songs = []
        self.cache = {}
        self.q = queue.Queue()
        top = ttk.Frame(self)
        top.pack(fill='x', padx=6, pady=(6, 2))
        ttk.Label(top, text='Every song exists twice: as AdLib (FM synthesis) and as Sound Blaster (digital '
                            'samples) arrangement. Music has no text, so it needs no translation; this tab is '
                            'for listening and for exporting WAV files. Below: the sound effects and the '
                            'instrument samples of the selected song.', wraplength=1100,
                  justify='left').pack(side='left')
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=6, pady=4)
        ttk.Button(bar, text='\u25b6  AdLib', command=lambda: self.play('adlib')).pack(side='left')
        ttk.Button(bar, text='\u25b6  Sound Blaster', command=lambda: self.play('digital')).pack(side='left', padx=4)
        ttk.Button(bar, text='\u25a0  Stop', command=self.stop).pack(side='left')
        self.loop = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text='Loop', variable=self.loop).pack(side='left', padx=10)
        ttk.Button(bar, text='Save WAV (AdLib)...', command=lambda: self.save('adlib')).pack(side='right')
        ttk.Button(bar, text='Save WAV (Sound Blaster)...',
                   command=lambda: self.save('digital')).pack(side='right', padx=4)
        pw = ttk.PanedWindow(self, orient='vertical')
        pw.pack(fill='both', expand=True, padx=6, pady=4)
        f = ttk.Frame(pw)
        pw.add(f, weight=3)
        self.tree = ttk.Treeview(f, columns=('n', 'name', 'len', 'tempo', 'ch', 'src'), show='headings',
                                 selectmode='browse')
        for c, t, w in (('n', 'Song', 50), ('name', 'Name', 300), ('len', 'Length', 70), ('tempo', 'Timer', 80),
                        ('ch', 'Digital channels', 120), ('src', 'Stored in', 300)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=px(w), stretch=(c == 'src'), anchor='w')
        sb = ttk.Scrollbar(f, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self.tree.bind('<Double-1>', lambda e: self.play('adlib'))
        self.tree.bind('<<TreeviewSelect>>', lambda e: self.fill_samples())
        sf = ttk.LabelFrame(pw, text='Sound effects and instrument samples, double-click to play')
        pw.add(sf, weight=1)
        self.smp = ttk.Treeview(sf, columns=('n', 'len', 'hz'), show='headings', selectmode='browse', height=5)
        for c, t, w in (('n', 'Sample', 300), ('len', 'Length', 90), ('hz', 'Rate', 90)):
            self.smp.heading(c, text=t)
            self.smp.column(c, width=px(w), anchor='w')
        sb = ttk.Scrollbar(sf, orient='vertical', command=self.smp.yview)
        self.smp.configure(yscrollcommand=sb.set)
        self.smp.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self.smp.bind('<Double-1>', lambda e: self.play_sample())
        ttk.Button(self, text='Save sample as WAV...', command=self.save_sample).pack(anchor='e', padx=6)
        self.info = ttk.Label(self, text='', foreground=C['dim'])
        self.info.pack(fill='x', padx=6, pady=(0, 6))

    def fill(self):
        from bslib import audio, music
        self.stop()
        self.tree.delete(*self.tree.get_children())
        self.cache = {}
        self.songs = []
        game = self.app.checker.game if self.app.checker else None
        if game is None:
            return
        try:
            self.sfx = list(music.sound_effects(game))
            for i, (label, src, s) in enumerate(music.songs(game)):
                P = music.plx_parse(s['plx'])
                M = music.mdh_parse(s['mtcv'][0x38:])
                secs = music.song_length(s)
                self.songs.append((i, label, s, secs))
                self.tree.insert('', 'end', iid=str(i), values=(
                    '%02d' % i, label, '%d:%02d' % (secs // 60, secs % 60),
                    '%.1f Hz' % (music.PIT / max(P['tempo'], 0x200)), len(M['channels']), src))
        except Exception as ex:
            self.info.configure(text='Cannot read the music: %s' % ex, foreground=C['warn'])
            return
        self.fill_samples()
        if audio.available():
            self.info.configure(text='Audio library: %s' % audio._lib_name(), foreground=C['dim'])
        else:
            self.info.configure(text='Playback not available: %s' % audio.error(), foreground=C['warn'])

    def fill_samples(self):
        from bslib import music
        self.smp.delete(*self.smp.get_children())
        sfx = getattr(self, 'sfx', [])
        self.samples = [('Sound effect · ' + l, b) for l, b in sfx]
        s = self.tree.selection()
        if s:
            i, label, song, _ = self.songs[int(s[0])]
            for k, b in enumerate(song['samples']):
                if b:
                    self.samples.append(('%s · instrument %d' % (label, k), b))
        for k, (label, b) in enumerate(self.samples):
            ln, hz = music.sm8_info(b)
            self.smp.insert('', 'end', iid=str(k), values=(label, '%.2f s' % (ln / hz), '%d Hz' % hz))

    def _song(self):
        s = self.tree.selection()
        if not s:
            messagebox.showinfo(APP, 'Select a song first.', parent=self)
            return None
        return next(x for x in self.songs if x[0] == int(s[0]))

    def _get_player(self):
        from bslib import audio
        if self.player is None:
            try:
                self.player = audio.Player()
            except RuntimeError as ex:
                messagebox.showerror(APP, str(ex), parent=self)
                return None
        return self.player

    def _digital(self, song, done):
        """mix the Sound Blaster version in a thread (takes a few seconds), then call done(wav)"""
        from bslib import music
        i = song[0]
        if i in self.cache:
            return done(self.cache[i])
        self.info.configure(text='mixing the Sound Blaster version of song %02d...' % i)
        self.app.busy(True)
        s = song[2]

        def work():
            try:
                self.q.put((i, music.mdh_to_wav(s['mtcv'], s['plx'], s['samples']), done))
            except Exception as ex:
                self.q.put((i, ex, done))
        threading.Thread(target=work, daemon=True).start()
        self._poll_q()

    def _poll_q(self):
        try:
            i, r, done = self.q.get_nowait()
        except queue.Empty:
            self.after(100, self._poll_q)
            return
        self.app.busy(False)
        if isinstance(r, Exception):
            self.info.configure(text='cannot mix song %02d: %s' % (i, r))
            return
        self.cache[i] = r
        done(r)

    def play(self, kind):
        song = self._song()
        p = song and self._get_player()
        if not p:
            return
        try:
            if kind == 'adlib':
                p.play_adlib(song[2]['plx'], loop=self.loop.get(), what='%s, AdLib' % song[1])
            else:
                self._digital(song, lambda wav: self._play_wav(wav, '%s, Sound Blaster' % song[1]))
                return
        except RuntimeError as ex:
            messagebox.showerror(APP, str(ex), parent=self)
            return
        self._tick()

    def _play_wav(self, wav, what):
        p = self._get_player()
        if p:
            try:
                p.play_wav(wav, loop=self.loop.get(), what=what)
            except RuntimeError as ex:
                messagebox.showerror(APP, str(ex), parent=self)
                return
            self._tick()

    def play_sample(self):
        from bslib import music
        s = self.smp.selection()
        p = s and self._get_player()
        if not p:
            return
        label, b = self.samples[int(s[0])]
        p.play_wav(music.sm8_to_wav(b), loop=False, what=label)
        self._tick()

    def save_sample(self):
        from bslib import music
        s = self.smp.selection()
        if not s:
            messagebox.showinfo(APP, 'Select a sample first.', parent=self)
            return
        label, b = self.samples[int(s[0])]
        name = re.sub(r'[^A-Za-z0-9]+', '_', label).strip('_') + '.wav'
        f = filedialog.asksaveasfilename(parent=self, defaultextension='.wav', initialfile=name,
                                         filetypes=[('WAV sound', '*.wav')])
        if f:
            open(f, 'wb').write(music.sm8_to_wav(b))
            self.app.status('saved %s' % f)

    def _tick(self):
        p = self.player
        if p is None:
            return
        if p.playing:
            t, n = p.position, p.length
            if n:
                t = t % n
            self.info.configure(text='\u25b6  %s   %d:%02d / %d:%02d' % (p.what, t // 60, t % 60, n // 60, n % 60),
                                foreground=C['ok'])
            self.after(200, self._tick)
        else:
            self.info.configure(text='stopped', foreground=C['dim'])

    def stop(self):
        if self.player is not None:
            self.player.stop()

    def close(self):
        if self.player is not None:
            self.player.close()
            self.player = None

    def save(self, kind):
        from bslib import music
        song = self._song()
        if not song:
            return
        f = filedialog.asksaveasfilename(parent=self, defaultextension='.wav',
                                         initialfile='backstage_%02d_%s.wav' % (song[0], kind),
                                         filetypes=[('WAV sound', '*.wav')])
        if not f:
            return
        if kind == 'adlib':
            self.app.busy(True)
            try:
                open(f, 'wb').write(music.plx_to_wav(song[2]['plx']))
            except Exception as ex:
                messagebox.showerror(APP, 'Cannot render: %s' % ex, parent=self)
                return
            finally:
                self.app.busy(False)
            self.app.status('saved %s' % f)
        else:
            def done(wav):
                open(f, 'wb').write(wav)
                self.app.status('saved %s' % f)
                self.info.configure(text='saved %s' % f)
            self._digital(song, done)


# ================================================================== Build tab
class BuildTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.q = queue.Queue()
        f = ttk.Frame(self)
        f.pack(fill='x', padx=8, pady=8)
        ttk.Label(f, text='Original game (read only):').grid(row=0, column=0, sticky='w')
        self.game_lbl = ttk.Label(f, text='')
        self.game_lbl.grid(row=0, column=1, sticky='w', padx=4)
        ttk.Label(f, text='Project folder:').grid(row=1, column=0, sticky='w')
        self.proj_lbl = ttk.Label(f, text='')
        self.proj_lbl.grid(row=1, column=1, sticky='w', padx=4)
        ttk.Label(f, text='Output folder:').grid(row=2, column=0, sticky='w', pady=4)
        self.out = tk.StringVar()
        ttk.Entry(f, textvariable=self.out, width=70).grid(row=2, column=1, sticky='we', padx=4)
        ttk.Button(f, text='Browse...', command=self.browse).grid(row=2, column=2)
        f.columnconfigure(1, weight=1)
        b = ttk.Frame(self)
        b.pack(fill='x', padx=8)
        ttk.Button(b, text='Check all translations', command=self.check_all).pack(side='left')
        ttk.Button(b, text='Build translated game  (F9)', command=self.build).pack(side='left', padx=6)
        ttk.Button(b, text='Open output folder', command=self.open_out).pack(side='left')
        ttk.Button(b, text='Run in DOSBox', command=self.run_dosbox).pack(side='left', padx=6)
        pw = ttk.PanedWindow(self, orient='vertical')
        pw.pack(fill='both', expand=True, padx=8, pady=8)
        pf = ttk.LabelFrame(pw, text='Problems (double-click to edit)')
        pw.add(pf, weight=1)
        self.probs = ttk.Treeview(pf, columns=('id', 'where', 'problem'), show='headings')
        for c, t, w in (('id', 'Line', 170), ('where', 'Text', 300), ('problem', 'Problem', 400)):
            self.probs.heading(c, text=t)
            self.probs.column(c, width=px(w), stretch=True, anchor='w')
        sb = ttk.Scrollbar(pf, orient='vertical', command=self.probs.yview)
        self.probs.configure(yscrollcommand=sb.set)
        self.probs.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self.probs.bind('<Double-1>', self._goto)
        lf = ttk.LabelFrame(pw, text='Log')
        pw.add(lf, weight=1)
        lb = ttk.Frame(lf)
        lb.pack(fill='x')
        ttk.Button(lb, text='Clear log', style='Small.TButton', command=self.clear_log).pack(side='right', pady=(0, 2))
        fr, self.log = scrolled(lf, tk.Text, height=10, font='TkFixedFont', wrap='word')
        fr.pack(fill='both', expand=True)
        make_readonly(self.log)

    def update_project(self):
        a = self.app
        self.game_lbl.configure(text=os.path.join(a.proj, 'orig') if a.proj else '')
        self.proj_lbl.configure(text=a.proj or '')
        out = a.meta.get('out_dir') if a.proj else ''
        if not out and a.proj:
            p = os.path.abspath(a.proj).rstrip('/\\')
            out = p + '_game'
        self.out.set(out or '')

    def browse(self):
        d = filedialog.askdirectory(parent=self, title='Output folder for the translated game')
        if d:
            self.out.set(d)

    def clear_log(self):
        self.log.delete('1.0', 'end')

    def write(self, s):
        self.log.insert('end', s + '\n')
        self.log.see('end')

    def check_all(self):
        if not self.app.proj:
            return 0
        self.probs.delete(*self.probs.get_children())
        n = 0
        self.app.busy(True)
        try:
            self.app.warn_cache.clear()
            for e in self.app.entries:
                for p in self.app.warnings(e):
                    self.probs.insert('', 'end', iid='%s#%d' % (e['id'], n),
                                      values=(e['id'], short(e.get('translation') or '', 60), p))
                    n += 1
        finally:
            self.app.busy(False)
        d = sum(1 for e in self.app.entries if e.get('translation'))
        self.write('Check: %d problem(s).  %d of %d texts translated.' % (n, d, len(self.app.entries)))
        return n

    def _goto(self, e):
        sel = self.probs.selection()
        if sel:
            self.app.goto(self.probs.item(sel[0], 'values')[0])

    def build(self):
        a = self.app
        if not a.proj:
            return
        out = self.out.get().strip()
        if not out:
            self.browse()
            out = self.out.get().strip()
            if not out:
                return
        bad = [os.path.abspath(os.path.join(a.proj, 'orig')), os.path.abspath(a.proj)]
        if os.path.abspath(out) in bad or os.path.abspath(out).startswith(os.path.abspath(a.proj) + os.sep):
            messagebox.showerror(APP, 'The output folder must be outside the project folder.', parent=self)
            return
        if os.path.isdir(out) and os.listdir(out) and not os.path.exists(os.path.join(out, 'XP00.EXE')):
            messagebox.showerror(APP, 'The output folder is not empty and does not look like a previous build. '
                                      'Choose an empty folder.', parent=self)
            return
        a.meta['out_dir'] = out
        a.save()
        a.nb.select(self)
        self.write('--- building %s' % out)
        proj = a.proj

        def worker():
            try:
                project.build(proj, out, log=lambda s: self.q.put(str(s)))
                self.q.put(('done', 0))
            except project.BuildError as ex:
                for m in ex.errors:
                    self.q.put('ERROR: %s' % m)
                self.q.put(('done', len(ex.errors)))
            except Exception as ex:
                self.q.put('ERROR: %s' % ex)
                self.q.put(traceback.format_exc())
                self.q.put(('done', -1))
        a.busy(True)
        threading.Thread(target=worker, daemon=True).start()
        self._poll()

    def _poll(self):
        try:
            while True:
                m = self.q.get_nowait()
                if isinstance(m, tuple):
                    self.app.busy(False)
                    n = m[1]
                    if n == 0:
                        self.write('Finished successfully.')
                        self.app.status('build finished: %s' % self.out.get())
                    else:
                        self.write('%s – see above.' % ('BUILD FAILED' if n < 0 else '%d PROBLEM(S)' % n))
                        self.app.status('build: problems, see the Build tab', warn=True)
                    return
                self.write(m)
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def open_out(self):
        d = self.out.get().strip()
        if d and os.path.isdir(d):
            open_path(d)

    def run_dosbox(self):
        d = self.out.get().strip()
        if not (d and os.path.exists(os.path.join(d, 'XP00.EXE'))):
            messagebox.showinfo(APP, 'Build the game first.', parent=self)
            return
        exe = shutil.which('dosbox') or shutil.which('dosbox-x') or shutil.which('DOSBox')
        if not exe and sys.platform.startswith('win'):
            for base in (os.environ.get('ProgramFiles(x86)', ''), os.environ.get('ProgramFiles', '')):
                for sub in ('DOSBox-0.74-3', 'DOSBox-0.74', 'DOSBox-X'):
                    for name in ('DOSBox.exe', 'dosbox-x.exe'):
                        p = os.path.join(base, sub, name)
                        if base and os.path.exists(p):
                            exe = p
        if not exe:
            messagebox.showinfo(APP, 'DOSBox was not found. Start the game yourself from:\n\n%s' % d, parent=self)
            return
        subprocess.Popen([exe, '-c', 'mount c "%s"' % d, '-c', 'c:', '-c', 'xp00.exe'])
        self.write('started DOSBox: %s' % d)


# ======================================================================== app
class App:
    def __init__(self, root, project_dir=None):
        self.root = root
        self.settings = load_settings()
        self.proj = None
        self.meta = {}
        self.entries = []
        self.by_id = {}
        self.checker = None
        self.blocks = {}
        self._gpv = None
        self._pages = None
        self.dirty = False
        self.warn_cache = {}
        root.title(APP)
        root.geometry(self.settings.get('geometry', '1360x920'))
        root.minsize(900, 600)
        from tkinter import font as tkfont
        self.text_font = ('Segoe UI', 10 + FONT_DELTA) if sys.platform.startswith('win') else 'TkTextFont'
        self.title_font = tkfont.nametofont('TkHeadingFont').copy()
        self.title_font.configure(size=14 + FONT_DELTA)
        install_edit_menus(root)
        self._menus()
        self.nb = ttk.Notebook(root)
        self.nb.pack(fill='both', expand=True)
        self.nb.bind('<<NotebookTabChanged>>', lambda e: self.status(''))
        self.text_tab = TextTab(self.nb, self)
        self.exe_tab = ExeTab(self.nb, self)
        self.img_tab = ImageTab(self.nb, self)
        self.music_tab = MusicTab(self.nb, self)
        self.build_tab = BuildTab(self.nb, self)
        self.nb.add(self.text_tab, text='  Text  ')
        self.nb.add(self.exe_tab, text='  Program strings  ')
        self.nb.add(self.img_tab, text='  Images & fonts  ')
        self.nb.add(self.music_tab, text='  Music  ')
        self.nb.add(self.build_tab, text='  Build  ')
        sb = ttk.Frame(root)
        sb.pack(fill='x', side='bottom')
        self.status_lbl = ttk.Label(sb, text='', anchor='w')
        self.status_lbl.pack(side='left', fill='x', expand=True, padx=6, pady=2)
        self.progress_lbl = ttk.Label(sb, text='', anchor='e')
        self.progress_lbl.pack(side='right', padx=6)
        root.protocol('WM_DELETE_WINDOW', self.quit)
        root.bind_all('<Control-s>', lambda e: self.save())
        root.bind_all('<Control-f>', lambda e: self.focus_search())
        root.bind_all('<F9>', lambda e: self.build_tab.build())
        root.bind_all('<F3>', lambda e: self.next_untranslated())
        root.after(50, lambda: self.startup(project_dir))

    # ------------------------------------------------------------ menus
    def _menus(self):
        mb = tk.Menu(self.root)
        m = tk.Menu(mb, tearoff=0)
        m.add_command(label='New Project from Game Folder...', command=self.new_project)
        m.add_command(label='Open Project Folder...', command=self.open_project_dialog)
        m.add_command(label='Refresh Project', command=self.refresh_project)
        m.add_separator()
        m.add_command(label='Save Project', accelerator='Ctrl+S', command=self.save)
        m.add_separator()
        m.add_command(label='Export Texts to CSV...', command=self.export_csv)
        m.add_command(label='Import Texts from CSV...', command=self.import_csv)
        m.add_separator()
        m.add_command(label='Build Translated Game', accelerator='F9', command=lambda: self.build_tab.build())
        m.add_separator()
        m.add_command(label='Quit', command=self.quit)
        mb.add_cascade(label='Project', menu=m)
        e = tk.Menu(mb, tearoff=0)
        e.add_command(label='Find', accelerator='Ctrl+F', command=self.focus_search)
        e.add_command(label='Next Untranslated Line', accelerator='F3', command=self.next_untranslated)
        e.add_command(label='Check All Translations', command=lambda: (self.nb.select(self.build_tab),
                                                                       self.build_tab.check_all()))
        mb.add_cascade(label='Edit', menu=e)
        h = tk.Menu(mb, tearoff=0)
        h.add_command(label='How to translate...', command=self.help)
        h.add_command(label='Text codes...', command=self.show_codes)
        mb.add_cascade(label='Help', menu=h)
        self.root.configure(menu=mb)

    def focus_search(self):
        self.nb.select(self.text_tab)
        self.text_tab.search_entry.focus_set()
        self.text_tab.search_entry.select_range(0, 'end')

    def next_untranslated(self):
        tab = self.nb.nametowidget(self.nb.select())
        if tab is self.exe_tab:
            self.exe_tab.next_untranslated()
        else:
            self.nb.select(self.text_tab)
            self.text_tab.next_untranslated()

    def help(self):
        messagebox.showinfo(APP, (
            'Text tab\n'
            '  Left: the German original, right: your translation. A new line in the box is a new line '
            'in the speech bubble; {p} ends a bubble (the game waits for a key) – keep the {p} at the end. '
            'Tab / Shift+Tab go to the next / previous line, Ctrl+D copies the German text, F3 jumps '
            'to the next untranslated line. Right-click for cut, copy and paste.\n'
            '  The preview draws the text with the game\'s own font; keep lines within the dashed frame '
            '(%d pixels). The panel on the right shows the whole conversation: what leads to this line '
            'and what follows.\n\n'
            'Program strings\n'
            '  Texts inside XP00.EXE: intro, help and membership screens, credits, error messages.\n\n'
            'Images & fonts\n'
            '  Export a PNG, edit it, import it again (or open it in your editor and save it). Keep the '
            'size. Revert restores the original. Letters missing from the fonts (é, à, ñ ...) can be drawn '
            'into the font sheets.\n\n'
            'Build\n'
            '  Creates a complete translated copy of the game in the output folder. The original game '
            'is never changed.' % MAX_LINE_PX), parent=self.root)

    def show_codes(self):
        messagebox.showinfo('Text codes', (
            'new line (Enter)  – next line in the same speech bubble\n'
            '{p}  – end of a speech bubble; the game waits for a key\n'
            '{c1} … {c0}  – highlighted text on / off (help texts)\n'
            '{v0}  – the player\'s name\n'
            '{v1}  – "Musik ein/ausschalten" (menu)\n'
            '{crlf}  – line break in DOS text messages\n'
            '{{  – a literal "{"\n\n'
            'Program strings: keep the first letter of screen lines (f, u, c and # * ? ^ % in the credits) '
            'and printf codes such as %s.\n\n'
            'Only characters of code page 437 that have a glyph in the game font are shown; others are '
            'marked red.'), parent=self.root)

    # ------------------------------------------------------------ project
    def startup(self, project_dir):
        last = project_dir or self.settings.get('last_project')
        if last and os.path.isdir(last) and os.path.exists(os.path.join(last, 'text', 'texts.json')):
            if self.open_project(last):
                return
        self.welcome()

    def welcome(self):
        d = tk.Toplevel(self.root, bg=C['bg'])
        d.title(APP)
        dark_title_bar(d)
        d.transient(self.root)
        d.resizable(False, False)
        ttk.Label(d, text='Backstage – Translator', font=self.title_font).pack(padx=30, pady=(20, 6))
        ttk.Label(d, text='Choose the folder of the original German game (with XP00.EXE) to start a '
                          'translation project.\nYour translation is kept in a separate project folder; '
                          'the game files are never changed.', justify='center').pack(padx=30)
        b = ttk.Frame(d)
        b.pack(pady=16)

        def go(fn):
            d.destroy()
            fn()
        ttk.Button(b, text='New Project from Game Folder...', command=lambda: go(self.new_project)).pack(
            side='left', padx=6)
        ttk.Button(b, text='Open Project Folder...', command=lambda: go(self.open_project_dialog)).pack(
            side='left', padx=6)
        d.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - d.winfo_width()) // 2
        y = self.root.winfo_rooty() + 120
        d.geometry('+%d+%d' % (max(0, x), max(0, y)))

    def new_project(self):
        if not self.confirm_discard():
            return
        g = filedialog.askdirectory(parent=self.root, title='Folder of the original German game (with XP00.EXE)')
        if not g:
            return
        if not (os.path.exists(os.path.join(g, 'XP00.EXE')) and
                os.path.exists(os.path.join(g, 'RESOURCE', 'DIALOG.DAT'))):
            messagebox.showerror(APP, 'XP00.EXE and RESOURCE/DIALOG.DAT not found in %s' % g, parent=self.root)
            return
        g = os.path.abspath(g)
        default = os.path.join(os.path.dirname(g), (os.path.basename(g.rstrip('/\\')) or 'BACKSTAGE')
                               + '_translation')
        p = default
        if not messagebox.askyesno(APP, 'Keep the translation project in\n\n%s\n\n'
                                        '(Choose No to pick another folder.)' % default, parent=self.root):
            p = filedialog.askdirectory(parent=self.root, title='Folder for the translation project')
            if not p:
                return
        if os.path.abspath(p) == g:
            messagebox.showerror(APP, 'The project folder must not be the game folder.', parent=self.root)
            return
        self.run_job('Creating project', lambda log: project.export(g, p, log=log),
                     done=lambda ok: ok and self.open_project(p))

    def refresh_project(self):
        if not self.proj:
            return
        self.save()
        d = self.proj
        self.run_job('Refreshing project', lambda log: project.export(os.path.join(d, 'orig'), d, log=log),
                     done=lambda ok: ok and self.open_project(d, force=True))

    def open_project_dialog(self):
        if not self.confirm_discard():
            return
        d = filedialog.askdirectory(parent=self.root, title='Translation project folder (with text/texts.json)')
        if d:
            self.open_project(d)

    def open_project(self, d, force=False):
        if not os.path.exists(os.path.join(d, 'text', 'texts.json')):
            messagebox.showerror(APP, 'No text/texts.json in %s' % d, parent=self.root)
            return False
        if not force and not self.confirm_discard():
            return False
        self.busy(True)
        try:
            self.proj = d
            mp = os.path.join(d, 'project.json')
            self.meta = json.load(open(mp)) if os.path.exists(mp) else {}
            self.entries = json.load(open(os.path.join(d, 'text', 'texts.json'), encoding='utf-8'))
            self.by_id = {e['id']: e for e in self.entries}
            self.checker = check.Checker(d)
            self.blocks = {}
            self._gpv = None
            self._pages = None
            self.warn_cache = {}
            self.dirty = False
        except Exception as ex:
            self.busy(False)
            traceback.print_exc()
            messagebox.showerror(APP, 'Cannot open the project:\n%s' % ex, parent=self.root)
            return False
        self.busy(False)
        self.settings['last_project'] = d
        save_settings(self.settings)
        self.root.title('%s - %s' % (APP, d))
        self.text_tab.cur = None
        self.text_tab.fill_locations()
        self.text_tab.apply_filter(keep=False)
        self.exe_tab.apply_filter()
        self.img_tab.load()
        self.music_tab.fill()
        self.build_tab.update_project()
        self.update_progress()
        if not os.path.isdir(os.path.join(d, 'originals')):
            if messagebox.askyesno(APP, 'This project was made by an older version of the toolkit and has no '
                                        'copies of the original pictures (needed to show changes and to revert).'
                                        '\n\nRefresh it now? Translations and edited pictures are kept.',
                                   parent=self.root):
                self.refresh_project()
        return True

    def font_for(self, e):
        key = project.exe_font(e) if e.get('file') == 'XP00.EXE' else (e.get('font') or 'CMBFNT.DAT/0')
        if key == 'console' or self.checker is None:
            return None
        return self.checker.font(key)

    # ------------------------------------------------------------ game-accurate previews
    def game_preview(self):
        """bslib.gamepreview renderer (fonts from the project, so edited font sheets count)."""
        if self.checker is None:
            return None
        if self._gpv is None:
            try:
                self._gpv = gamepreview.GamePreview(self.checker.game,
                                                    lambda key: self.checker.font(key).font)
            except Exception:
                traceback.print_exc()
                return None
        g = self._gpv
        g.bg = PREVIEW_BG
        g.name = self._entry_bytes('XP00.EXE/1A1E', b'Reiner Unsinn')
        g.music_text = self._entry_bytes('XP00.EXE/1A2F', b'Musik ausschalten')
        return g

    def _entry_bytes(self, eid, default):
        e = self.by_id.get(eid)
        if e is None:
            return default
        try:
            return project.exe_text_to_bytes(e.get('translation') or e['source'])
        except UnicodeEncodeError:
            return default

    def screen_page_of(self, e):
        """(kind, title, [entry ids], index of e) for help/advert pages, credits and
        joystick screens, from the pointer tables in the original executable."""
        if self._pages is None:
            self._pages = {}
            try:
                path = os.path.join(self.proj, 'orig', 'XP00_UNPACKED.EXE')
                et = exe.ExeText(open(path, 'rb').read())
                for kind, title, offs in gamepreview.screen_pages(et):
                    ids = ['XP00.EXE/%04X' % o for o in offs]
                    for k, i in enumerate(ids):
                        if i != 'XP00.EXE/096C':          # the shared empty line
                            self._pages.setdefault(i, (kind, title, ids, k))
            except Exception:
                traceback.print_exc()
        return self._pages.get(e['id'])

    def reload_fonts(self):
        if self.checker is not None:
            self._gpv = None
            self.checker.fonts = {}
            self.warn_cache = {}
            self.text_tab.update_preview()

    # ------------------------------------------------------------ conversation context
    def _block(self, fname, bid):
        k = (fname, bid)
        if k not in self.blocks:
            ents = self.checker.game.entries(fname)
            blob = ents[int(bid)] if fname == 'DIALOG.DAT' else \
                project.fgroup.parse(ents[2])[int(bid.split('.')[1])]
            self.blocks[k] = dialog.parse(blob)
        return self.blocks[k]

    def describe(self, e):
        fname, bid, node = e['id'].split('/')
        node = int(node)
        try:
            nodes = self._block(fname, bid)
        except Exception as ex:
            return [{'head': 'context not available', 'items': [('note', str(ex))]}]
        spk = {0: 'Player', 1: 'Player (thinks)', 2: 'Other'}

        def line(k):
            nd = nodes[k]
            ent = self.by_id.get('%s/%s/%d' % (fname, bid, k))
            nxt = nd['list']
            tail = ('   → #%s' % ', #'.join(map(str, nxt))) if nxt else '   ■ end'
            if ent is None:
                if nxt and len(nxt) > 1:
                    return 'note', '#%d  choice menu: the player picks one of #%s' % (k, ', #'.join(map(str, nxt)))
                return 'note', '#%d  (no text)%s' % (k, tail)
            t = ent.get('translation') or ent['source']
            t = short(t.replace('{p}', ' ¶ ').replace('\n', ' '), 110)
            act = '   [action %d]' % nd['param'] if nd['param'] else ''
            return ('this' if k == node else 'dlg'), '#%d %s: %s%s%s' % (k, spk.get(nd['type'], '?'), t, tail, act)

        before = [k for k, nd in enumerate(nodes) if nd['list'] and node in nd['list']]
        items = []
        if before:
            items.append(('cond', 'Comes after: ' + ', '.join('#%d' % k for k in before)))
        else:
            items.append(('cond', 'Start of the conversation (or reached directly by the game)'))
        items.append(('sep', ''))
        for k in range(len(nodes)):
            items.append(line(k))
        head = '%s  (%s, block %s)' % (block_title(fname, bid), fname, bid)
        return [{'head': head, 'items': items}]

    # ------------------------------------------------------------ state
    def warnings(self, e):
        key = (e['id'], e.get('translation'))
        w = self.warn_cache.get(key)
        if w is None:
            if e.get('translation') and self.checker is not None:
                errs, warns = self.checker.check(e)
                w = errs + warns
            else:
                w = []
            self.warn_cache[key] = w
        return w

    def set_dirty(self):
        if not self.dirty:
            self.dirty = True
            self.root.title('*%s - %s' % (APP, self.proj))
        self._progress_soon()

    def _progress_soon(self):
        if getattr(self, '_prog_job', None):
            return
        self._prog_job = self.root.after(500, self.update_progress)

    def update_progress(self):
        self._prog_job = None
        if not self.proj:
            self.progress_lbl.configure(text='')
            return

        def cnt(exe):
            es = [e for e in self.entries if (e['file'] == 'XP00.EXE') == exe]
            return sum(1 for e in es if e.get('translation')), len(es)
        d, n = cnt(False)
        x, xn = cnt(True)
        im = sum(1 for a in self.img_tab.assets if self.img_tab.is_modified(a))
        self.progress_lbl.configure(text='Text %d / %d (%d%%)   Program strings %d / %d   Images changed %d'
                                    % (d, n, 100 * d // max(1, n), x, xn, im))

    def status(self, s, warn=False):
        self.status_lbl.configure(text=s, foreground=C['warn'] if warn else C['fg'])

    def busy(self, on):
        try:
            self.root.configure(cursor='watch' if on else '')
            self.root.update_idletasks()
        except tk.TclError:
            pass

    def save(self):
        if not self.proj:
            return
        try:
            tmp = os.path.join(self.proj, 'text', 'texts.json.tmp')
            json.dump(self.entries, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            os.replace(tmp, os.path.join(self.proj, 'text', 'texts.json'))
            json.dump(self.meta, open(os.path.join(self.proj, 'project.json'), 'w'), indent=1)
        except OSError as ex:
            messagebox.showerror(APP, 'Cannot save: %s' % ex, parent=self.root)
            return
        self.dirty = False
        self.root.title('%s - %s' % (APP, self.proj))
        self.status('saved %s' % self.proj)

    def confirm_discard(self):
        if not self.dirty:
            return True
        r = messagebox.askyesnocancel(APP, 'Save the changes to the translation?', parent=self.root)
        if r is None:
            return False
        if r:
            self.save()
        return True

    def goto(self, eid):
        e = self.by_id.get(eid)
        if e is None:
            return
        if e['file'] != 'XP00.EXE':
            self.nb.select(self.text_tab)
            self.text_tab.goto(eid)
        else:
            self.nb.select(self.exe_tab)
            t = self.exe_tab
            if e not in t.items:
                t.group.set('all')
                t.q.set('')
                t.untranslated.set(False)
                t.apply_filter()
            t.editor.focus_index(t.items.index(e))

    # ------------------------------------------------------------ csv
    def export_csv(self):
        if not self.proj:
            return
        self.save()
        f = filedialog.asksaveasfilename(parent=self.root, defaultextension='.csv', filetypes=[('CSV', '*.csv')])
        if f:
            cmd_csv_export([self.proj, f])
            self.status('exported to %s' % f)

    def import_csv(self):
        if not self.proj:
            return
        f = filedialog.askopenfilename(parent=self.root, filetypes=[('CSV', '*.csv')])
        if not f:
            return
        self.save()
        before = {e['id']: e.get('translation') for e in self.entries}
        cmd_csv_import([self.proj, f])
        self.open_project(self.proj, force=True)
        n = sum(1 for e in self.entries if before.get(e['id']) != e.get('translation'))
        messagebox.showinfo(APP, '%d entries updated from CSV.' % n, parent=self.root)

    # ------------------------------------------------------------ jobs
    def run_job(self, title, fn, done=None):
        win = tk.Toplevel(self.root, bg=C['bg'])
        win.title(title)
        dark_title_bar(win)
        win.geometry('760x420')
        f, t = scrolled(win, tk.Text, font='TkFixedFont', wrap='word')
        f.pack(fill='both', expand=True, padx=6, pady=6)
        make_readonly(t)
        btn = ttk.Button(win, text='Close', state='disabled', command=win.destroy)
        btn.pack(pady=(0, 6))
        q = queue.Queue()

        def worker():
            ok = True
            try:
                fn(lambda s: q.put(str(s)))
                q.put('\nFinished successfully.')
            except Exception:
                q.put(traceback.format_exc())
                ok = False
            q.put(('__done__', ok))

        def poll():
            try:
                while True:
                    m = q.get_nowait()
                    if isinstance(m, tuple):
                        btn.configure(state='normal')
                        if done:
                            done(m[1])
                        return
                    t.insert('end', m + '\n')
                    t.see('end')
            except queue.Empty:
                pass
            win.after(100, poll)
        threading.Thread(target=worker, daemon=True).start()
        poll()

    def quit(self):
        if not self.confirm_discard():
            return
        try:
            self.settings['geometry'] = self.root.geometry()
            save_settings(self.settings)
        except tk.TclError:
            pass
        self.music_tab.close()
        self.root.destroy()


def enlarge_fonts(root, points=FONT_DELTA):
    """make every standard Tk font a few points bigger"""
    from tkinter import font as tkfont
    for name in ('TkDefaultFont', 'TkTextFont', 'TkFixedFont', 'TkMenuFont', 'TkHeadingFont',
                 'TkCaptionFont', 'TkSmallCaptionFont', 'TkIconFont', 'TkTooltipFont'):
        try:
            f = tkfont.nametofont(name, root=root)
        except tk.TclError:
            continue
        size = int(f.cget('size'))
        if size < 0:                                  # negative = pixels
            f.configure(size=size - round(points * root.winfo_fpixels('1p')))
        else:
            f.configure(size=(size or 9) + points)


def dark_title_bar(win):
    """ask Windows 10/11 for a dark window title bar (ignored elsewhere)"""
    if not sys.platform.startswith('win'):
        return
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        on = ctypes.c_int(1)
        for attr in (20, 19):            # DWMWA_USE_IMMERSIVE_DARK_MODE (new / old builds)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(on), 4) == 0:
                break
    except Exception:
        pass


def apply_theme(root):
    """dark theme for ttk (based on 'clam', which takes custom colours on every system)
    and for the classic Tk widgets"""
    from tkinter import font as tkfont
    st = ttk.Style(root)
    st.theme_use('clam')
    root.configure(bg=C['bg'])
    st.configure('.', background=C['bg'], foreground=C['fg'], fieldbackground=C['field'],
                 bordercolor=C['border'], darkcolor=C['bg'], lightcolor=C['border'],
                 troughcolor=C['panel'], selectbackground=C['sel'], selectforeground=C['fg'],
                 insertcolor=C['fg'], arrowcolor=C['fg'], focuscolor=C['accent'])
    st.map('.', foreground=[('disabled', C['dim'])], background=[('disabled', C['bg'])])
    st.configure('TButton', background=C['btn'], padding=(10, 4))
    st.configure('Small.TButton', padding=(6, 1), font='TkSmallCaptionFont')
    st.map('TButton', background=[('pressed', C['btn_down']), ('active', C['btn_hi'])],
           bordercolor=[('focus', C['accent'])])
    st.configure('TNotebook', background=C['bg'], bordercolor=C['border'], tabmargins=(2, 4, 2, 0))
    st.configure('TNotebook.Tab', background=C['panel'], foreground=C['dim'], padding=(12, 5),
                 bordercolor=C['border'], lightcolor=C['panel'])
    st.map('TNotebook.Tab', background=[('selected', C['bg']), ('active', C['btn_hi'])],
           foreground=[('selected', C['fg']), ('active', C['fg'])],
           lightcolor=[('selected', C['accent'])])
    line = tkfont.nametofont('TkDefaultFont').metrics('linespace')
    st.configure('Treeview', background=C['field'], fieldbackground=C['field'], foreground=C['fg'],
                 rowheight=line + 6, bordercolor=C['border'])
    st.map('Treeview', background=[('selected', C['sel'])], foreground=[('selected', '#ffffff')])
    st.configure('Treeview.Heading', background=C['panel'], foreground=C['fg'], relief='flat',
                 bordercolor=C['border'])
    st.map('Treeview.Heading', background=[('active', C['btn_hi'])])
    for w in ('TEntry', 'TCombobox', 'TSpinbox'):
        st.configure(w, fieldbackground=C['field'], foreground=C['fg'], bordercolor=C['border'],
                     lightcolor=C['field'], darkcolor=C['field'], insertcolor=C['fg'])
        st.map(w, bordercolor=[('focus', C['accent'])], lightcolor=[('focus', C['accent'])])
    st.configure('TCombobox', background=C['btn'], arrowcolor=C['fg'])
    st.map('TCombobox', fieldbackground=[('readonly', C['field'])], foreground=[('readonly', C['fg'])],
           background=[('active', C['btn_hi'])], selectbackground=[('readonly', C['field'])],
           selectforeground=[('readonly', C['fg'])])
    for w in ('TCheckbutton', 'TRadiobutton'):
        st.configure(w, background=C['bg'], foreground=C['fg'], indicatorbackground=C['field'],
                     indicatorforeground=C['fg'], indicatorcolor=C['field'])
        st.map(w, background=[('active', C['bg'])], indicatorcolor=[('selected', C['accent'])],
               indicatorbackground=[('pressed', C['btn_hi'])])
    st.configure('TScrollbar', background=C['btn'], troughcolor=C['bg'], bordercolor=C['bg'],
                 arrowcolor=C['dim'], lightcolor=C['btn'], darkcolor=C['btn'])
    st.map('TScrollbar', background=[('active', C['btn_hi'])])
    st.configure('TLabelframe', background=C['bg'], bordercolor=C['border'])
    st.configure('TLabelframe.Label', background=C['bg'], foreground=C['dim'])
    st.configure('TPanedwindow', background=C['border'])
    st.configure('Sash', sashthickness=6, gripcount=0, background=C['border'])
    st.configure('TSeparator', background=C['border'])
    # classic Tk widgets (Text, Menu, Canvas, Listbox of the combobox drop-downs ...)
    for opt, val in (('*Background', C['bg']), ('*Foreground', C['fg']),
                     ('*Text.Background', C['field']), ('*Text.Foreground', C['fg']),
                     ('*Text.insertBackground', C['fg']), ('*Text.selectBackground', C['sel']),
                     ('*Text.selectForeground', '#ffffff'), ('*Text.inactiveSelectBackground', C['sel']),
                     ('*Text.highlightBackground', C['border']), ('*Text.highlightColor', C['accent']),
                     ('*Text.relief', 'flat'),
                     ('*Menu.background', C['panel']), ('*Menu.foreground', C['fg']),
                     ('*Menu.activeBackground', C['sel']), ('*Menu.activeForeground', '#ffffff'),
                     ('*Menu.disabledForeground', C['dim']), ('*Menu.relief', 'flat'),
                     ('*Menu.selectColor', C['fg']),
                     ('*TCombobox*Listbox.background', C['field']), ('*TCombobox*Listbox.foreground', C['fg']),
                     ('*TCombobox*Listbox.selectBackground', C['sel']),
                     ('*TCombobox*Listbox.selectForeground', '#ffffff'),
                     ('*Canvas.background', C['bg']), ('*Canvas.highlightThickness', 0),
                     ('*Label.background', C['bg']), ('*Label.foreground', C['fg']),
                     ('*Frame.background', C['bg']), ('*Toplevel.background', C['bg'])):
        root.option_add(opt, val)


def run_gui(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog='bstool.py', description=APP)
    ap.add_argument('project', nargs='?', help='project folder to open')
    a = ap.parse_args(argv)
    if TK_ERROR is not None:
        sys.exit('The translator window needs Tkinter, which this Python lacks (%s).\n'
                 'On Linux install it with:  sudo apt install python3-tk\n'
                 'The commands work without it; see:  python bstool.py --help' % TK_ERROR)
    root = tk.Tk()
    enlarge_fonts(root)
    apply_theme(root)
    dark_title_bar(root)
    App(root, a.project)
    root.mainloop()


# ---------------------------------------------------------------------------------------------
# Start
# ---------------------------------------------------------------------------------------------

CMDS = {'export': (cmd_export, 2), 'build': (cmd_build, 2), 'check': (cmd_check, 1),
        'stats': (cmd_stats, 1), 'csv-export': (cmd_csv_export, 2), 'csv-import': (cmd_csv_import, 2),
        'gui': (cmd_gui, 0), 'music': (cmd_music, 2), 'unpack-exe': (cmd_unpack_exe, 2), 'decompress': (cmd_decompress, 2),
        'compress': (cmd_compress, 2), 'dump': (cmd_dump, 2)}


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if not args or (len(args) == 1 and args[0] not in CMDS and os.path.isdir(args[0])):
        run_gui(args)                       # no arguments, or just a project folder: the window
        return
    if args[0] in ('-h', '--help', 'help'):
        print(__doc__); return
    if args[0] not in CMDS:
        print(__doc__); sys.exit(2)
    fn, n = CMDS[args[0]]
    if len(args) - 1 < n:
        print(__doc__); sys.exit(2)
    fn(args[1:])


if __name__ == '__main__':
    main()
