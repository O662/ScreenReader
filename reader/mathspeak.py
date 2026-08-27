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


def find_runs(lines):
    """Index ranges of `lines` that form an equation. Returns [(start, stop)]."""
    runs, start = [], None
    for index, line in enumerate(lines + [""]):
        if index < len(lines) and is_atom(line):
            if start is None:
                start = index
            continue
        if start is not None:
            run = lines[start:index]
            # Needs at least two symbols, one of which is a digit or operator -
            # otherwise a pair of short prose lines would qualify.
            interesting = any(
                fold_letters(a.strip()).isdigit() or a.strip() in _OPERATORS
                for a in run
            )
            if len(run) >= 2 and interesting:
                runs.append((start, index))
            start = None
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


def _render_flat(atoms):
    """Render one level's symbols: merge digits into numbers, name operators."""
    parts, number = [], ""
    for atom in atoms:
        atom = fold_letters(atom.strip())
        if atom.isdigit():
            number += atom
            continue
        if number:
            parts.append(number)
            number = ""
        parts.append(_OPERATORS.get(atom, atom))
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
    """Pre-strip leaf names once, so matching many equations stays cheap."""
    return [name.strip() for name, _ in leaves]


def match_run(atoms, leaves, names=None):
    """Find this symbol sequence among the page's text leaves; return its rects.

    Matching the run's own sequence avoids having to align the whole document
    against the captured text. Where an identical equation appears more than
    once, every copy is rendered the same way, so the first match is as good as
    any other.
    """
    if names is None:
        names = index_leaves(leaves)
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
            return [leaves[start + offset][1] for offset in range(width)]
    return None


def speak_run(atoms, leaves, names=None):
    """Best-effort spoken form of one equation."""
    rects = match_run(atoms, leaves, names) if leaves else None
    levels = classify(rects) if rects else ["base"] * len(atoms)
    return render(atoms, levels, rects)
