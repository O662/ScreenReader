"""Turn rendered equations back into speech.

KaTeX, MathJax and bare MathML all expose an equation to the accessibility layer
as one element per symbol, so the flat text arrives as::

    x
    2
    +
    5
    x
    +
    6

which reads aloud as a list of disconnected characters, with the operators lost
entirely. Worse, the structure is gone: nothing in that text says the 2 is an
exponent rather than a factor.

The layout knows, though. A superscript is drawn smaller and higher than the
symbols around it, a subscript smaller and lower, and the two halves of a
fraction sit one above the other in the same column. So the levels are recovered
from each symbol's bounding rectangle, which works the same whichever library
rendered the maths.
"""

import re
import unicodedata

# Mathematical Alphanumeric Symbols. Renderers emit italic 𝑥 (U+1D465) rather
# than ASCII x, which speech engines either spell out or skip.
_MATH_ALPHANUMERIC = (0x1D400, 0x1D7FF)

_OPERATORS = {
    "+": "plus", "-": "minus", "−": "minus", "±": "plus or minus",
    "∓": "minus or plus", "=": "equals", "≠": "does not equal",
    "≈": "is approximately", "≡": "is identical to",
    "<": "is less than", ">": "is greater than",
    "≤": "is less than or equal to", "≥": "is greater than or equal to",
    "×": "times", "⋅": "times", "·": "times", "*": "times",
    "÷": "divided by", "/": "over",
    "(": "open bracket", ")": "close bracket",
    "[": "open bracket", "]": "close bracket",
    "→": "goes to", "⇒": "implies", "∈": "is in",
    "!": "factorial", "'": "prime", "′": "prime", ",": ",",
    "|": "bar", ":": ":",
}

# Short function names arrive as a single symbol element, like <mi>sin</mi>.
_FUNCTIONS = {"sin", "cos", "tan", "sec", "csc", "cot", "log", "ln", "exp",
              "lim", "max", "min", "det", "arg", "gcd", "sinh", "cosh", "tanh"}

_GREEK = set("αβγδεζηθικ"
             "λμνξπρστυφ"
             "χψωΓΔΘΛΠΣΦ"
             "ΨΩ∂∞√∫∑∏∇")

_OPEN, _CLOSE = {"(", "["}, {")", "]"}
_PRIMES = {"'", "′", "″", "‴"}

# MathML spells out the operators that have no glyph, so f(x) carries a FUNCTION
# APPLICATION between the f and the bracket and 5x an INVISIBLE TIMES between the
# digit and the letter. Each arrives as its own element, and unrecognised they
# split the equation in half - which is heard as a pause in the middle of it.
_INVISIBLE_OPS = {
    "⁡": "of",     # function application: f(x), sin x
    "⁢": "",       # invisible times: the 5 in 5x
    "⁣": ",",      # invisible separator: f(x, y)
    "⁤": "plus",   # invisible plus: the mixed number 3 1/2
}

# Zero-width characters left over from the markup, which say nothing at all.
_ZERO_WIDTH = set("​‌‍⁠﻿­")

# In practice Chromium rarely passes those characters through. It reports the
# element holding one as an embedded object instead, and UI Automation writes the
# object replacement character in its place - so what actually arrives between
# the f and the bracket of f(x), or between the 2 and the x of 2x, is this. It
# says nothing on its own: the bracket that follows is what means "of".
OBJECT_REPLACEMENT = "￼"


def fold_letters(text):
    """Map italic/bold maths letters onto plain ASCII: 𝑥 -> x, 𝟓 -> 5."""
    out = []
    for ch in text:
        if _MATH_ALPHANUMERIC[0] <= ord(ch) <= _MATH_ALPHANUMERIC[1]:
            folded = unicodedata.normalize("NFKC", ch)
            out.append(folded if folded else ch)
        else:
            out.append(ch)
    return "".join(out)


_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def is_atom(line):
    """True when a line looks like one symbol of an equation, not prose."""
    stripped = fold_letters(line.strip())
    if not stripped:
        return False
    # A whole number is one element: <mn>12</mn>, <mn>3.14</mn>.
    if _NUMBER.fullmatch(stripped):
        return True
    if stripped.lower() in _FUNCTIONS:
        return True
    if len(stripped) > 1:
        # Anything else multi-character is prose, not a symbol.
        return False
    return bool(stripped.isalnum()
                or stripped in _OPERATORS
                or stripped in _GREEK)


def is_spacer(line):
    """True for a line that draws nothing between two symbols.

    Invisible operators, embedded objects, zero-width characters and the empty
    spacing spans a renderer puts either side of a binary operator all land in
    the flat text as elements of their own. None of them is a symbol, and none of
    them ends the equation. A genuinely empty line is left out: that is a block
    boundary.
    """
    return bool(line) and all(
        ch.isspace() or ch == OBJECT_REPLACEMENT
        or ch in _INVISIBLE_OPS or ch in _ZERO_WIDTH for ch in line)


def find_runs(lines):
    """Index ranges of `lines` that form an equation. Returns [(start, stop)].

    A run reaches across spacers, so `5x` written as 5, INVISIBLE TIMES, x stays
    one equation. `stop` tracks the last symbol rather than the loop, which
    keeps a trailing spacer out of the run.
    """
    runs, start, stop = [], None, None
    for index, line in enumerate(lines + [""]):
        if index < len(lines):
            if is_atom(line):
                if start is None:
                    start = index
                stop = index + 1
                continue
            if start is not None and is_spacer(line):
                continue
        if start is not None:
            run = [l for l in lines[start:stop] if not is_spacer(l)]
            # Needs at least two symbols, one of which is a digit or operator -
            # otherwise a pair of short prose lines would qualify.
            interesting = any(
                fold_letters(a.strip()).isdigit() or a.strip() in _OPERATORS
                for a in run
            )
            if len(run) >= 2 and interesting:
                runs.append((start, stop))
            start, stop = None, None
    return runs


def classify(rects):
    """Label each symbol 'base', 'sup' or 'sub' from its bounding box.

    `rects` are (left, top, width, height) in screen pixels, in reading order.
    """
    heights = [h for _, _, _, h in rects if h > 0]
    if not heights:
        return ["base"] * len(rects)
    base_h = max(heights)
    baseline = [r for r in rects if r[3] >= base_h * 0.92]
    if not baseline:
        return ["base"] * len(rects)
    centres = sorted((t + h / 2.0) for _, t, _, h in baseline)
    base_centre = centres[len(centres) // 2]
    margin = max(base_h * 0.15, 2.0)

    levels = []
    for _, top, _, height in rects:
        centre = top + height / 2.0
        if height >= base_h * 0.92:
            levels.append("base")
        elif centre < base_centre - margin:
            levels.append("sup")
        elif centre > base_centre + margin:
            levels.append("sub")
        else:
            levels.append("base")
    return levels


def _spans_overlap(a, b):
    """Do two groups of rects occupy the same horizontal column?"""
    a_left = min(r[0] for r in a)
    a_right = max(r[0] + r[2] for r in a)
    b_left = min(r[0] for r in b)
    b_right = max(r[0] + r[2] for r in b)
    overlap = min(a_right, b_right) - max(a_left, b_left)
    narrower = min(a_right - a_left, b_right - b_left)
    return narrower > 0 and overlap > narrower * 0.5


def _closing_bracket(atoms, start):
    """Index of the bracket closing the one at `start`, if it is closed at all."""
    depth = 0
    for index in range(start, len(atoms)):
        atom = atoms[index].strip()
        if atom in _OPEN:
            depth += 1
        elif atom in _CLOSE:
            depth -= 1
            if depth == 0:
                return index
    return None


def _is_argument(atoms):
    """True when what is between the brackets is a plain argument list.

    f(x) and f(x, y) are safe to read as an application. f(x + 1) keeps its
    brackets: "f of x plus 1" would not say where the function stops.
    """
    inner = [fold_letters(a.strip()) for a in atoms if not is_spacer(a)]
    return bool(inner) and all(
        a.isalnum() or a == "," or a in _GREEK for a in inner)


def _apply_functions(atoms):
    """Rewrite `f ( x )` as "f of x".

    Symbol by symbol a function call comes out as "f open bracket x close
    bracket", which is punctuation where the reader is listening for a function.
    """
    out, index = [], 0
    while index < len(atoms):
        name = fold_letters(atoms[index].strip())
        # FUNCTION APPLICATION, where the renderer wrote one, sits in between,
        # as do the primes of a derivative: f'(x) is still f of x.
        opener, primes = index + 1, []
        while opener < len(atoms) and (is_spacer(atoms[opener])
                                       or atoms[opener].strip() in _PRIMES):
            if not is_spacer(atoms[opener]):
                primes.append(atoms[opener])
            opener += 1
        named = (len(name) == 1 and name.isalpha()) or name.lower() in _FUNCTIONS
        if named and opener < len(atoms) and atoms[opener].strip() in _OPEN:
            close = _closing_bracket(atoms, opener)
            if close is not None and _is_argument(atoms[opener + 1:close]):
                out.append(name)
                out.extend(primes)
                out.append("of")
                out.extend(atoms[opener + 1:close])
                index = close + 1
                continue
        out.append(atoms[index])
        index += 1
    return out


def _render_flat(atoms):
    """Render one level's symbols: merge digits into numbers, name operators."""
    parts, number = [], ""
    for atom in _apply_functions(atoms):
        spacer = is_spacer(atom)
        atom = atom.strip() if spacer else fold_letters(atom.strip())
        if not spacer and atom.isdigit():
            number += atom
            continue
        if number:
            parts.append(number)
            number = ""
        parts.append(_INVISIBLE_OPS.get(atom, "") if spacer
                     else _OPERATORS.get(atom, atom))
    if number:
        parts.append(number)
    text = " ".join(p for p in parts if p)
    return re.sub(r" +([,:])", r"\1", text)


def render(atoms, levels, rects=None):
    """Speak a run of symbols, honouring exponents, indices and fractions."""
    groups = []
    for index, (atom, level) in enumerate(zip(atoms, levels)):
        if groups and groups[-1][0] == level:
            groups[-1][1].append(atom)
            groups[-1][2].append(index)
        else:
            groups.append([level, [atom], [index]])

    parts, skip = [], -1
    for position, (level, items, indices) in enumerate(groups):
        if position == skip:
            continue
        if level == "sup" and rects and position + 1 < len(groups):
            following = groups[position + 1]
            if following[0] == "sub":
                above = [rects[i] for i in indices]
                below = [rects[i] for i in following[2]]
                # Stacked in the same column means a fraction, not an index.
                if _spans_overlap(above, below):
                    parts.append(
                        f"{_render_flat(items)} over {_render_flat(following[1])}")
                    skip = position + 1
                    continue
        inner = _render_flat(items)
        if not inner:
            continue
        if level == "sup":
            parts.append({"2": "squared", "3": "cubed"}.get(
                inner, f"to the power of {inner}"))
        elif level == "sub":
            parts.append(f"sub {inner}")
        else:
            parts.append(inner)
    return " ".join(parts).strip()


def index_leaves(leaves):
    """Reduce the leaves to their glyphs once, so matching equations stays cheap.

    An element with no name draws nothing - a spacing span, a wrapper - and is
    never a symbol, so dropping it keeps the two sequences aligned. Returns the
    names and their rectangles as two parallel lists.
    """
    kept = [(name.strip(), rect) for name, rect in leaves if name.strip()]
    return [name for name, _ in kept], [rect for _, rect in kept]


def match_run(atoms, glyphs):
    """Find this symbol sequence among the page's glyphs; return its rects.

    Matching the run's own sequence avoids having to align the whole document
    against the captured text. Where an identical equation appears more than
    once, every copy is rendered the same way, so the first match is as good as
    any other.
    """
    names, rects = glyphs
    wanted = [a.strip() for a in atoms]
    width = len(wanted)
    if not width or width > len(names):
        return None
    head = wanted[0]
    limit = len(names) - width
    for start, name in enumerate(names):
        # Cheap first-symbol guard before the slice comparison.
        if start > limit:
            break
        if name != head:
            continue
        if names[start:start + width] == wanted:
            return rects[start:start + width]
    return None


def _nearest(values, index, step):
    """The closest entry to one side of `index` that has been filled in."""
    position = index + step
    while 0 <= position < len(values):
        if values[position] is not None:
            return values[position]
        position += step
    return None


def _restore_spacers(atoms, levels, rects):
    """Put the invisible operators back among the symbols that were measured.

    They are absent from the layout, so each takes the level its neighbours
    agree on - staying up inside an exponent such as x to the power of 2y - and
    otherwise drops to the baseline, where the times in 5x belongs.
    """
    full_levels, full_rects, cursor = [], [], 0
    for atom in atoms:
        if is_spacer(atom):
            full_levels.append(None)
            full_rects.append(None)
        else:
            full_levels.append(levels[cursor])
            full_rects.append(rects[cursor] if rects else None)
            cursor += 1
    for index, level in enumerate(full_levels):
        if level is not None:
            continue
        before = _nearest(full_levels, index, -1)
        after = _nearest(full_levels, index, 1)
        full_levels[index] = before if before == after else "base"
        full_rects[index] = (_nearest(full_rects, index, -1)
                             or _nearest(full_rects, index, 1))
    return full_levels, (full_rects if rects else None)


def speak_run(atoms, glyphs=None):
    """Best-effort spoken form of one equation."""
    visible = [a for a in atoms if not is_spacer(a)]
    if not visible:
        return ""
    rects = match_run(visible, glyphs) if glyphs and glyphs[0] else None
    levels = classify(rects) if rects else ["base"] * len(visible)
    return render(atoms, *_restore_spacers(atoms, levels, rects))
