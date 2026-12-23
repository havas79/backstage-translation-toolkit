# Backstage Translation Toolkit: User Manual

This toolkit translates **Backstage** (LIVECLUB / The Art Department, 1993, version 1.02) into another language. It extracts every text, picture and font of the game into a project folder. You translate in a graphical editor that previews each text exactly as the game will draw it. Then it builds a complete, translated copy of the game that runs in DOSBox or in the [**Backstage Python port**](https://github.com/havas79/backstage-python-port).

What a project contains:

- **649 texts:** all dialogue, item descriptions, menus, the help, intro and advert screens, the credits and the program's messages
- **339 pictures:** full screens, menu buttons, sprites, the bottom panel and the level tile sheets
- **3 fonts** as editable glyph sheets, so you can add letters the game lacks (é, à, ç, ñ …)
- **12 songs** and the sound effects, to listen to (music needs no translation)
- **Reference material:** rendered maps of all levels and the sound samples as WAV

---

## Contents

1. [Requirements](#1-requirements)
2. [Quick start](#2-quick-start)
3. [The translator window](#3-the-translator-window)
4. [Text tab](#4-text-tab)
5. [Program strings tab](#5-program-strings-tab)
6. [Images & fonts tab](#6-images--fonts-tab)
7. [Music tab](#7-music-tab)
8. [Build tab](#8-build-tab)
9. [Command line](#9-command-line)
10. [Text rules reference](#10-text-rules-reference)
11. [Checker messages](#11-checker-messages)
12. [The project folder](#12-the-project-folder)
13. [Testing your translation](#13-testing-your-translation)
14. [Changes and fixes](#14-changes-and-fixes)
15. [Limitations](#15-limitations)

---

## 1. Requirements

| | |
|---|---|
| **Python** | 3.8 or newer. The toolkit uses only Python's standard library: nothing else to install. |
| **Tkinter** (for the window) | Included in the Python installers for Windows and macOS. On Linux: `sudo apt install python3-tk`. The commands ([section 9](#9-command-line)) work without it. |
| **Sound** (Music tab only) | The bundled library in `bslib/miniaudio/`, prebuilt for Windows (x86, x64, ARM64) and Linux (x86-64, ARM64). On macOS, build it once with `sh bslib/miniaudio/src/build_macos.sh`. Without it, everything works except AdLib playback and AdLib WAV export. |
| **DOSBox** (optional) | For the *Run in DOSBox* button. |
| **Image editor** (optional) | One that works with indexed (palette) images, if you want to edit pictures (see [section 6](#6-images--fonts-tab)). |
| **The game** | The original Backstage game folder, containing `XP00.EXE` and `RESOURCE\`. |

---

## 2. Quick start

1. Start the translator: `python bstool.py`, or double-click `bstool.py`.
2. **Project → New Project from Game Folder…** and pick the original game folder. The project is created next to it as `<folder>_translation`.
3. Translate in the **Text** tab (dialogue, items, menus) and the **Program strings** tab (screens, credits, messages). Save with **Ctrl+S**.
4. If pictures contain German text (the title screen, the menu buttons, the end screens), edit them in the **Images & fonts** tab.
5. If your language needs letters the fonts lack, draw them into the font sheets.
6. Open the **Build** tab: **Check all translations**, fix what it reports, then **Build translated game (F9)** into a new folder.
7. Play the result: **Run in DOSBox**, or start the [**Backstage Python port**](https://github.com/havas79/backstage-python-port) with that folder.

The translator remembers the last project and opens it on the next start.

---

## 3. The translator window

```
python bstool.py [PROJECT_FOLDER]
```

The whole toolkit is one program, `bstool.py`. Without arguments, or with just a project folder, it opens the translator window; followed by a command, it works on the command line instead (see [section 9](#9-command-line)). `python bstool.py gui [PROJECT_FOLDER]` also opens the window.

Without a folder, the window opens the last project, or shows a start screen with *New Project from Game Folder…* and *Open Project Folder…*.

### Menus

| Menu | Item | Effect |
|---|---|---|
| **Project** | New Project from Game Folder… | Create a project from the original game |
| | Open Project Folder… | Open an existing project |
| | Refresh Project | Export the game again into the open project, keeping your translations and every picture and font you edited. Use it after a toolkit update (e.g. to convert older projects to indexed PNGs). |
| | Save Project (Ctrl+S) | Save all translations |
| | Export Texts to CSV… / Import Texts from CSV… | Exchange texts with a spreadsheet (column `translation`) |
| | Build Translated Game (F9) | Same as the Build tab's button |
| | Quit | Close (asks to save unsaved changes) |
| **Edit** | Find (Ctrl+F) | Jump to the search field |
| | Next Untranslated Line (F3) | Go to the next empty translation |
| | Check All Translations | Run the checker (see [section 11](#11-checker-messages)) |
| **Help** | How to translate… / Text codes… | Short built-in guides |

Right-clicking a text field opens an edit menu: cut, copy, paste, undo, select all, and *Copy German original here*.

### Settings

The translator stores the last project and the window size in `translator_settings.json`, next to `bstool.py`. Delete it to reset.

---

## 4. Text tab

The Text tab holds the game's dialogue blocks: every conversation, the hero's comments, the item descriptions, the game menu, the help and the debug location menu.

### The editor

Each text is one row with two columns: the **German original** (read-only) and **your translation**. Lines are entered exactly as they will appear: a line break in the field is a line break in the speech bubble.

The label in front of each row shows where the text is and who speaks:

| Colour | Speaker |
|---|---|
| green | `player (choice/line)`: an option the player picks, or a line he says |
| blue | `player (comment)`: the hero's own monologue or an item description |
| pink | `other character`: what another person says |

Characters the game can't show are marked red as you type.

### Filters

Above the list you can filter by **search text** (in either column), **speaker**, **location** (each level, or menus, help, items and debug menu), **Untranslated only** and **With problems**.

### Preview

The preview draws the text the way the game does:

- **Speech bubbles** with the game's own frames and text colours: grey for the hero, a different frame for other characters, and the system style for the help and the game menu. Lines are left-aligned inside the bubble, as in the game. Colour codes such as `{c1}` appear in their real colours, and `{v0}` shows the default player name. Every page (`{p}`) is a separate bubble.
- **Choice menus:** when the text is one option of a choice, the whole menu is shown with that option highlighted. Long options wrap at 280 pixels, as in the game.
- **The dashed frame** shows the widest bubble the original texts use (224 px of text). The info line above the preview lists every line's width.
- **Zoom** 1x–3x with the buttons above the preview.

### Conversation panel

Shows the whole conversation the text belongs to: what leads to it and what follows. Use it to keep answers consistent with the questions.

### Keys

| Key | Action |
|---|---|
| Tab / Shift+Tab | Next / previous line |
| Ctrl+Down / Ctrl+Up | Next / previous line |
| Page Down / Page Up | One screen down / up |
| Ctrl+D | Copy the German original into the translation |
| F3 | Next untranslated line |
| Ctrl+F | Find |
| Ctrl+S | Save |
| Ctrl+Z / Ctrl+Y | Undo / redo |

---

## 5. Program strings tab

The texts inside the program file `XP00.EXE`, grouped by where they appear. A *Group* selector, a search field and *Untranslated only* filter the list; the editor, keys and right-click menu work as in the Text tab.

| Group | Content |
|---|---|
| DOS error message | Messages printed in text mode before the game starts or on errors |
| name prompt | The prompt on the name screen |
| LIVECLUB membership form | The advert pages with the membership conditions and the CD/video offers |
| intro screen | Help page 1 of the title menu |
| controls / help screen | Help page 3 of the title menu |
| joystick set-up | The joystick screens (shown by the DOS game when you start it) |
| credits | The scrolling credits |
| default player name | Starting value of the name memory (see below) |
| menu: music on/off | The game menu's music item |
| save game message | The message for a broken save file |

### Preview

The preview shows the **whole screen** the line belongs to, as the game draws it, with the current line framed in yellow:

- **Help and advert pages** on their background picture, with the black outline. Justified lines are stretched to the width of the page's widest line, and the info line shows that page width. If a justified line is much shorter than the page, it gets wide gaps, as in the game. Redistribute the words over the paragraph's lines to avoid that.
- **The credits** in their two big fonts and colours.
- **The joystick screens** and **the name prompt**.
- **The music on/off item** inside the game menu.
- **DOS messages** as plain text.

### Layout characters (handled for you)

The game expects a layout character in front of every screen and credits line. The translator **hides it in both columns and adds it back automatically**, so you never type it:

- **Page lines** (help and advert pages) get an **Alignment** selector under the preview: *justified (f)*, *left – last line of a paragraph (u)* or *centred (c)*. When you reflow an English paragraph, set the last line of each paragraph to *left*.
- **Credits lines** show their style next to the preview, which you can't change: heading, LIVECLUB, company name (big font) or name, small heading (small font).

**One line the game never shows:** the game reads the first character of every page line as a layout code. "Der Rechtsweg ist ausgeschlossen." on help page 2 has none, so the original never shows it, and the preview says so. Your translation of it is invisible too, unless you set its alignment to *centred*.

### Fixed-size strings

DOS messages, the name prompt and the default player name have a fixed number of bytes (`max_bytes`), shown in the info column as e.g. `23 / 25 bytes`. All other program texts can grow freely: if they no longer fit, the builder adds space to the EXE automatically.

### The default player name

"Reiner Unsinn" is the starting value of the memory that holds the player's name. The game always replaces it with the typed name or the name from a save, so players never see it. The translator uses it for `{v0}` in the previews, and the [**Python port**](https://github.com/havas79/backstage-python-port) shows it when started with `--level`. Translating it is optional.

---

## 6. Images & fonts tab

A list of all pictures and fonts; tick *Modified* to show only the ones you changed. Selecting one shows the original and your version side by side. For level tile sheets, it also shows the whole level; for fonts, a sample sentence.

| Button | Effect |
|---|---|
| Export PNG… | Save a copy of the picture's current PNG |
| Import PNG… | Replace it with a PNG of yours (same size) |
| Open in editor | Open the PNG in your system's image editor |
| Show folder | Open its folder |
| Revert to original | Undo all changes to this picture |
| Reload | Re-read it after you edited it outside the translator |

### Editing pictures: indexed PNGs

The pictures are **8-bit indexed PNGs**: each carries the exact 256-colour palette the game uses for it. As long as you **keep the palette unchanged**, every pixel gets exactly the palette entry you paint it with. There is no colour guessing.

- Use an editor that works with palettes and keeps their order: Aseprite, GrafX2, Pro Motion, or GIMP (*Image → Mode → Indexed*).
- **Keep the size.**
- **Transparency:** on sprites, one spare palette entry, coloured **magenta**, marks see-through pixels. Paint with it to make pixels transparent.
- Prefer the palette entries the picture already uses or owns. If you use an entry that belongs to another game file, the build log adds a note, because that colour can look different wherever another palette is loaded.
- **If an editor changes the palette or saves RGB**, the build still works: unchanged pixels keep their entry, changed pixels get the nearest allowed colour, and the build log says so. You lose the exact control, though.

Pictures that contain German text include:

- the title screen `ADLOGO.DAT/entry_03` ("präsentiert", "Freeware – frei kopierbar")
- the title-menu buttons, normal and highlighted (`BSMENU.DAT/entry_04` to `_07`)
- the `ESCAPE.DAT` advert screen and its 3 buttons
- `CDPICT`, `VDPICT`, `SOLVE1`, `SOLVE3`
- the end screens `OUTRO4`, `OUTRO5`, `OUTRO6`
- signs inside level tiles: look at `reference/maps/` to find them

**Older projects** (made before indexed PNGs) still have RGBA pictures. Use **Project → Refresh Project** once: it rewrites every unedited picture as an indexed PNG and keeps the ones you edited, which continue to use the nearest-colour fallback.

### Fonts

| Font | Used for |
|---|---|
| `CMBFNT_0` | Dialogue, menus, help and intro screens, the name prompt |
| `BIGFNT_1` | Credits headings, "LIVECLUB", "The Art Department" |
| `BIGFNT_0` | Credits names and small headings, the joystick screens |

Each font sheet has 16 cells per row, starting with character 0x20 (space); the last cell is 0xE1 (ß). In a cell:

- **Magenta** is outside the glyph.
- **Dark grey (32, 32, 32)** is a transparent pixel inside the glyph box.
- **White to blue** are the glyph's pixels (the big fonts use six shading levels).

The non-magenta area, starting at the cell's top-left corner, defines the glyph's width and height.

The fonts contain ASCII plus ü ä Ä ö Ö Ü ß, but each lacks some punctuation; for example, `BIGFNT_0` has no apostrophe. The checker reports what's missing. To add a letter, draw it into its cell at its code in DOS code page 437: é = 0x82, è = 0x8A, à = 0x85, ç = 0x87, ñ = 0xA4, and so on.

---

## 7. Music tab

For listening only: music has no text and can't be replaced.

- Play each of the 12 songs in its **AdLib** (FM) or **Sound Blaster** (digital) version, with *Loop* and *Stop*.
- **Save WAV (AdLib)… / Save WAV (Sound Blaster)…** to export a song.
- Play or save the **sound effects** and the selected song's **instrument samples** (*Save sample as WAV…*).

---

## 8. Build tab

| Control | Effect |
|---|---|
| Check all translations | Run the checker; double-click a problem to jump to it |
| Output folder / Browse… | Where the translated game goes |
| Build translated game (F9) | Build it |
| Open output folder | Show the result |
| Run in DOSBox | Start the built game in DOSBox, if DOSBox is installed |
| Clear log | Empty the log |

### What building does

The build always checks the translations first and stops if there are errors.

**First build into an empty folder:** a complete copy of the game, with the translated texts, pictures and fonts.

**Building into the same folder again** updates it **without deleting anything**:

- **The game's own files** (`XP00.EXE`, the `RESOURCE` files and so on) are replaced every time. This also repairs any game file changed since the last build.
- **Save games** (`*.SAV`) are never overwritten. A save from the original game folder is only copied in if the build folder has none of that name yet.
- **The sound set-up** (`PSMCFG3.DAT`) follows the same rule, so a sound configuration you made in the build folder is kept.
- **Every other file or folder** you keep there is left alone: notes, DOSBox configurations, extra saves.

### Safety checks

- The output folder can't be the project folder or inside it.
- It must be empty, or contain a game (a previous build).
- **A folder that holds the original, untranslated game is refused**, so your original game can't be overwritten by mistake.

---

## 9. Command line

```
python bstool.py <command> [arguments]
python bstool.py --help
```

The commands don't need Tkinter, so they also run on a machine without a display.

| Command | Effect |
|---|---|
| `export GAME_DIR PROJECT_DIR` | Create a project, or refresh an existing one (keeps translations and edited pictures and fonts) |
| `check PROJECT_DIR` | Validate all translations |
| `stats PROJECT_DIR` | Translation progress per file |
| `csv-export PROJECT_DIR FILE.csv` | Texts to a spreadsheet (UTF-8 CSV) |
| `csv-import PROJECT_DIR FILE.csv` | Spreadsheet back into the project (column `translation`) |
| `build PROJECT_DIR OUT_DIR` | Build the translated game (same rules as the Build tab) |
| `music GAME_OR_PROJECT OUT_DIR` | Every song (AdLib and Sound Blaster) and the sound effects as WAV, plus DOSBox `.dro` files |
| `gui [PROJECT_DIR]` | Start the graphical translator |

Low-level helpers:

| Command | Effect |
|---|---|
| `unpack-exe XP00.EXE OUT.EXE` | Remove the program's packing (PARSEC + LZEXE 0.91) |
| `decompress FILE.DAT OUT.BIN` | RIB-compressed file to raw data |
| `compress IN.BIN FILE.DAT` | Raw data to a RIB-compressed file |
| `dump GAME_DIR OUT_DIR` | Every container entry as a raw `.bin` file |

---

## 10. Text rules reference

### Codes in dialogue texts

| Code | Meaning |
|---|---|
| line break | New line inside a speech bubble |
| `{p}` | End of a bubble page; the game waits for a key or the time to pass. Keep the `{p}` at the end of each text. |
| `{c1}` … `{c0}` | Highlight colour on / back to normal (used in the help) |
| `{v0}` | The player's name |
| `{v1}` | The game menu's "music on/off" text |
| `{{` | A literal `{` |

### Codes in program strings

| Code | Meaning |
|---|---|
| `{crlf}` | Line break in a DOS text-mode message |
| `%s` | A value the program inserts (file name, number); keep it |

### Width and length

| Text | Limit |
|---|---|
| Speech bubble line | The original lines are at most 221 px wide; the checker warns above 224 px. Use more lines or more `{p}` pages: texts can grow freely. |
| Choice option | Wraps automatically at 280 px |
| Help / advert page line | About 300 px. Each line is its own entry, and a page can't get more lines than the original has. |
| Fixed program slots | `max_bytes` (DOS messages, the name prompt, the default name) |
| Other program texts | Can grow; the builder makes room |

### Characters

The game uses **DOS code page 437**. Only characters with a glyph in the font are visible; the editor marks the others red, and the checker reports them. Add missing letters in the font sheets (see [section 6](#fonts)).

---

## 11. Checker messages

**Errors** stop the build:

| Message | Meaning |
|---|---|
| too long: N bytes, the slot holds M | A fixed-size program string is too long |
| bad tag / `{xNN}` not allowed | A `{…}` code is misspelt or not allowed |
| character … not representable | A character that doesn't exist in DOS code page 437 |
| dialog block exceeds 64 KB | One conversation got too big (very unlikely) |

**Warnings** don't stop the build, but deserve a look:

| Message | Meaning |
|---|---|
| characters without a glyph in FONT (they will be invisible) | The font has no glyph for these characters: rephrase, or draw them into the font |
| page P, line L is N px wide | A bubble line is wider than any original line |
| line is N px wide (about 300 px fit) | A screen line may not fit on the page |
| source ends with `{p}` but the translation does not | The bubble page end is missing |
| `{v0}` / `{v1}` / `{crlf}` appears N times in the source but M times here | The player name, the music text or a DOS line break was lost or duplicated. Colour codes and `%s` aren't counted: check those yourself. |
| first character … is a layout code and should be kept | Only possible when editing `texts.json` by hand |

---

## 12. The project folder

| Path | Content |
|---|---|
| `orig/` | Untouched copy of the game, plus the unpacked `XP00_UNPACKED.EXE`. Never edit. |
| `originals/` | Untouched copies of the exported pictures and font sheets, for *Revert* and to detect changes |
| `text/texts.json` | All texts. Fill in `translation`; an empty translation keeps the original. |
| `images/<FILE>/*.png` | The editable pictures (indexed PNGs) |
| `images/manifest.json` | Bookkeeping; don't edit |
| `fonts/*.png`, `fonts/*.json` | Font glyph sheets and their metrics |
| `reference/maps/*.png` | Rendered levels, to find text painted into tiles |
| `reference/sounds/*.wav` | The game's sound samples |

### Fields in `texts.json`

| Field | Meaning |
|---|---|
| `id` | `LEVL06.DAT/2.4/7` = level file / dialogue block / node; `XP00.EXE/101D` = program string at that offset |
| `file` | The game file the text is in |
| `source` | The German original |
| `translation` | Your translation (empty = keep the original) |
| `speaker` | `player (choice/line)`, `player (comment)`, `other character`, or `program text` |
| `next` | The node(s) the conversation continues with |
| `font` | The font used for previews and the glyph check |
| `max_bytes` | Only on fixed-size program strings |
| `note` | Hints for this entry |

You can edit `texts.json` with a text editor or a script, or go through CSV. Keep the file in UTF-8.

---

## 13. Testing your translation

- **In DOSBox:** *Run in DOSBox* on the Build tab.
- **In the Python port:** `python backstage.py <build folder>`. Useful options for testing:
  - `--level N` starts directly in a location (0 subway, 1 flat, 2 garage, 3 magazine, 4 pizzeria, 5 LIVECLUB shop, 6 department store, 7 radio station, 8 concert hall, 9 swimming pool, 10–12 the three streets).
  - `--debug` enables F10, a menu that jumps to any location. Its texts are DIALOG.DAT block 18, so translate them too if you want the menu in your language.
  - `--text-speed 2` keeps bubbles twice as long, for reading.
  - The [**Backstage Python port**](https://github.com/havas79/backstage-python-port)'s *Game → Save game…* keeps any number of saves, so you can return to a scene quickly.
- **Rebuilding** into the same folder keeps your test saves (see [section 8](#8-build-tab)).
- Check that names, shops and streets are translated consistently everywhere: in dialogue, item descriptions, the destination menu and the pictures.

---

## 14. Limitations

- Pictures can't change size, and their palettes are kept.
- Music can be played and exported, but not replaced.
- The structure of conversations (who says what, the choices, what they trigger) is kept; only the texts change.
- A help or advert page can't get more lines than the original.
- Very long translations make files larger. The game runs in 640 KB of conventional memory, so keep growth reasonable; +2.2 KB in one level was tested without problems.
- Characters outside DOS code page 437, or without a glyph in the font, are invisible in the game. The translator warns about them.

