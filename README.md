# ScreenReader

Reads what you point at, or what you highlight, anywhere on Windows.

Built for reading textbooks in the browser. Point at a paragraph and press a key
and it reads from there to the end of the page; highlight a passage first and it
reads only that. Verified working in **Vivaldi** and **Microsoft Edge**.

## Install

Needs Python 3.8+ on Windows. One dependency:

```
pip install -r requirements.txt
```

## Run

```
python screenreader.py
```

Or double-click **`ScreenReader.vbs`** to start it with no console window. To have
it start with Windows, press `Win+R`, type `shell:startup`, and drop a shortcut to
that `.vbs` file in the folder that opens.

## How to use it

Two ways to read, and the difference is just whether you highlighted anything:

| What you do | What it reads |
| --- | --- |
| Point the mouse at a paragraph, press `Ctrl+Alt+R` | From that paragraph to the end of the page |
| Highlight some text, press `Ctrl+Alt+R` | Only the highlighted text |

A highlight always wins over the pointer, so you never have to move the mouse
after selecting.

### Shortcuts

These work no matter which window is in front.

| Key | Action |
| --- | --- |
| `Ctrl+Alt+R` | Read (highlight if there is one, otherwise from the pointer) |
| `Ctrl+Alt+P` | Pause / resume |
| `Ctrl+Alt+X` | Stop |
| `Ctrl+Alt+,` | Previous sentence |
| `Ctrl+Alt+.` | Next sentence |
| `Ctrl+Alt+-` | Slower |
| `Ctrl+Alt+=` | Faster |
| `Ctrl+Alt+A` | Read the whole page |
| `Ctrl+Alt+V` | Copy the highlight with Ctrl+C and read that (fallback) |

If a shortcut is already claimed by another program the panel shows it in red and
marks it *(in use)*. Change it in the config file (below) and restart.

### Speed

The slider runs from 0.33x to 3x. Changes apply immediately, mid-sentence, so you
can dial in the pace while it is reading. `Ctrl+Alt+=` and `Ctrl+Alt+-` do the
same from the keyboard.

### Voices

The dropdown lists every installed voice, including the **OneCore** voices that
Windows normally hides from older speech software - that is where *Microsoft Mark*
comes from. Add more under Settings → Time & language → Speech → Manage voices;
they show up next time you start the app.

### Options

- **Speak maths symbols** - reads `∫` as "the integral of", `≤` as "is less than
  or equal to", `α` as "alpha", `x²` as "x squared", and so on. Aimed at calculus
  and differential-equations texts. Turn it off for ordinary prose.
- **Trim browser UI text** - see *Known quirks*.
- **Auto-read when I highlight** - starts reading the moment you highlight
  something, no keypress. Off by default.
- **Always on top** - keeps the panel above the browser.

## How it works

Text comes from **UI Automation**, the same accessibility layer screen readers
use, so it reads the real text rather than guessing at pixels. No OCR, and no
browser extension to install.

For a given point it hit-tests the element there and then walks *up* the tree
until it finds one that exposes text. Walking up matters: Vivaldi's own interface
is itself a Chromium document, so searching downwards from the window finds the
tab bar and address bar instead of the page.

If UI Automation comes up empty it falls back to sending `Ctrl+C` and reading the
clipboard, restoring whatever you had on the clipboard afterwards. That covers
apps with poor accessibility support.

Three threads keep it responsive: Tk owns the window and the voice, a second
thread owns the UI Automation client (a hit-test can take a few hundred
milliseconds), and a third runs the message loop that global hotkeys require.

## Known quirks

**Vivaldi appends its own status bar.** Vivaldi draws its status bar into the same
accessible document as the web page, so reading a page to the end would otherwise
finish with "Break Mode", "Zoom level", "100 %" and the clock. The **Trim browser
UI text** option drops a trailing run of short unpunctuated lines, which removes
it. Edge does not have this problem - its interface is native, not web-based. The
trim never touches a highlight, only point and whole-page reads.

**The first read in a tab can be slow or come up empty.** Chromium only builds its
accessibility tree once something asks for it. The app asks on every read, but a
cold tab occasionally needs a second press.

**PDFs are hit and miss.** Browser PDF viewers expose text inconsistently. If a
PDF will not read from the pointer, highlight the passage and use `Ctrl+Alt+V`,
which copies and reads instead.

## Configuration

Settings are saved to `%APPDATA%\ScreenReader\config.json` when you close the
panel. Shortcuts can be rebound there - use names like `ctrl+shift+space`,
`ctrl+alt+f9`, `ctrl+alt+period`. Every binding needs at least one modifier.

## Troubleshooting

```
python screenreader.py --diagnose
```

Hover over the text that will not read, and it reports what UI Automation can see
at that point: which window, which provider, and what it can extract as a
selection, from the pointer, and as a whole document.

```
python screenreader.py --voices
```

Lists installed voices and the current speed.
