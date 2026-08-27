# ScreenReader

Reads what you point at, or what you highlight, anywhere on Windows.

Built for reading textbooks in the browser. Point at a paragraph and press a key
and it reads from there to the end of the page; highlight a passage first and it
reads only that. Verified working in **Vivaldi** and **Microsoft Edge**.

## Install

Needs Python 3.8+ on Windows. One dependency:

```
pip install -r requirements.txt
python install.py
```

`install.py` adds ScreenReader to the Start menu, so pressing the Windows key and
typing `screenreader` launches it like any other app. Add `--startup` to also
start it when Windows does, or `--uninstall` to remove both shortcuts.

Nothing is copied and no installer runs - the shortcuts point straight at this
folder, so if you move the folder, run `python install.py` again.

## Run

Press the Windows key, type **screenreader**, press Enter.

Failing that, double-click **`ScreenReader.vbs`** in this folder, or run it from a
terminal to see errors as they happen:

```
python screenreader.py
```

Only one copy runs at a time; launching it again just brings the existing panel to
the front. Close the panel with the X to quit - that is also when your settings
are saved.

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
| `Ctrl+Alt+[` | Quieter |
| `Ctrl+Alt+]` | Louder |
| `Ctrl+Alt+A` | Read the whole page |
| `Ctrl+Alt+V` | Copy the highlight with Ctrl+C and read that (fallback) |

If a shortcut is already claimed by another program the panel shows it in red and
marks it *(in use)*. Change it in the config file (below) and restart.

### Speed

The slider runs from 0.33x to 3x. Changes apply immediately, mid-sentence, so you
can dial in the pace while it is reading. `Ctrl+Alt+=` and `Ctrl+Alt+-` do the
same from the keyboard.

### Volume

The **Volume** slider sits next to Speed, and `Ctrl+Alt+]` / `Ctrl+Alt+[` move it
in steps of 10. This is the voice's own level, independent of the Windows volume -
if speech sounds quiet while everything else on the machine sounds normal, this
slider is the one to check first, not the system volume.

### Voices

The dropdown lists every installed voice, including the **OneCore** voices that
Windows normally hides from older speech software - that is where *Microsoft Mark*
comes from. Add more under Settings → Time & language → Speech → Manage voices;
they show up next time you start the app.

### Equations

Rendered maths - KaTeX, MathJax or plain MathML - is exposed to the accessibility
layer as one element per symbol, so a formula arrives as a column of single
characters with no structure:

```
x
2
+
5
x
+
6
```

Read literally that is a list of disconnected characters, and nothing in it says
the `2` is an exponent rather than a factor. The layout does know, though: a
superscript is drawn smaller and higher than its neighbours, a subscript smaller
and lower, and the two halves of a fraction sit stacked in the same column. Each
symbol's bounding rectangle is used to recover the level, which works the same
whichever library rendered the page.

| On the page | Spoken |
| --- | --- |
| x² + 5x + 6 = 0 | "x squared plus 5 x plus 6 equals 0" |
| y = Ce^{kt} | "y equals C e to the power of k t" |
| dy/dx = 3x² | "d y over d x equals 3 x squared" |
| y₁ + y₂ | "y sub 1 plus y sub 2" |
| f(x) = g(x) | "f of x equals g of x" |

Formulas are folded into the sentence around them, so the example above reads as
one continuous sentence rather than stopping at each equation.

A renderer also writes the operators that have no glyph: `f(x)` carries a
FUNCTION APPLICATION between the `f` and the bracket, and `5x` an INVISIBLE TIMES
between the digit and the letter. Chromium reports the element holding one as an
embedded object, so what arrives is an object replacement character rather than
the operator itself. Either way it is an element of its own, and an equation is
read across them rather than being cut in half at one - which was heard as a
long pause in the middle of the formula.

Renderers also emit italic 𝑥 (`U+1D465`) rather than ASCII `x`, which speech
engines spell out or skip; those are folded back to plain letters first.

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

**Complicated maths flattens out.** Exponents, indices and simple fractions are
recovered, but nested fractions, integrals with limits, matrices and radicals are
read symbol by symbol in reading order. Where the geometry cannot be matched at
all the formula still reads left to right - "d y d x" rather than "d y over d x" -
which is degraded but never silent.

**PDFs are hit and miss.** Browser PDF viewers expose text inconsistently. If a
PDF will not read from the pointer, highlight the passage and use `Ctrl+Alt+V`,
which copies and reads instead.

## Configuration

Settings are saved to `%APPDATA%\ScreenReader\config.json` when you close the
panel. Shortcuts can be rebound there - use names like `ctrl+shift+space`,
`ctrl+alt+f9`, `ctrl+alt+period`. Every binding needs at least one modifier.

If you installed Python from the Microsoft Store, Windows silently redirects that
path, and the file really lives under:

```
%LOCALAPPDATA%\Packages\PythonSoftwareFoundation.Python.3.11_qbz5n2kfra8p0\LocalCache\Roaming\ScreenReader\
```

Editing it through `%APPDATA%\ScreenReader\` still works - Windows maps it for
you - but File Explorer will not show it there.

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
