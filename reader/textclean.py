"""Normalise captured screen text into something a speech engine reads well."""

import re

# UIA uses U+FFFC as a placeholder for embedded objects (images, inputs, canvases).
OBJECT_REPLACEMENT = "￼"

# Zero-width / formatting characters that make voices stutter or pause oddly.
_INVISIBLE = dict.fromkeys(
    map(ord, "​‌‍⁠﻿­᠎؜⁡⁢⁣"), None
)

# Typography that SAPI mispronounces or reads as a literal symbol name.
_PUNCT = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "“": '"', "”": '"', "„": '"',
    "–": " - ", "—": " - ", "―": " - ",
    "…": "... ",
    " ": " ", " ": " ", " ": " ", " ": " ",
    "•": ". ", "▪": ". ", "●": ". ", "◦": ". ",
    "⁃": ". ", "·": ". ",
    "⁄": "/",
}

# Maths notation, spoken. Aimed at calculus / differential-equations texts.
_MATH = {
    # Greek lower case
    "α": " alpha ", "β": " beta ", "γ": " gamma ", "δ": " delta ",
    "ε": " epsilon ", "ζ": " zeta ", "η": " eta ", "θ": " theta ",
    "ι": " iota ", "κ": " kappa ", "λ": " lambda ", "μ": " mu ",
    "ν": " nu ", "ξ": " xi ", "π": " pi ", "ρ": " rho ",
    "σ": " sigma ", "τ": " tau ", "υ": " upsilon ", "φ": " phi ",
    "χ": " chi ", "ψ": " psi ", "ω": " omega ",
    # Greek upper case
    "Γ": " capital gamma ", "Δ": " delta ", "Θ": " capital theta ",
    "Λ": " capital lambda ", "Π": " capital pi ", "Σ": " sigma ",
    "Φ": " capital phi ", "Ψ": " capital psi ", "Ω": " omega ",
    # Operators and relations
    "±": " plus or minus ", "∓": " minus or plus ",
    "×": " times ", "÷": " divided by ", "∗": " times ",
    "−": " minus ", "≠": " is not equal to ", "≈": " is approximately ",
    "≡": " is identical to ", "∝": " is proportional to ",
    "≤": " is less than or equal to ", "≥": " is greater than or equal to ",
    "≪": " is much less than ", "≫": " is much greater than ",
    "∞": " infinity ", "√": " the square root of ",
    "∛": " the cube root of ",
    "∫": " the integral of ", "∬": " the double integral of ",
    "∭": " the triple integral of ", "∮": " the contour integral of ",
    "∑": " the sum of ", "∏": " the product of ",
    "∂": " partial ", "∇": " del ", "∆": " delta ",
    "′": " prime ", "″": " double prime ", "‴": " triple prime ",
    # Logic and sets
    "→": " goes to ", "←": " from ", "↔": " corresponds to ",
    "⇒": " implies ", "⇐": " is implied by ", "⇔": " if and only if ",
    "∈": " is in ", "∉": " is not in ", "⊂": " is a subset of ",
    "⊆": " is a subset of or equal to ", "∪": " union ", "∩": " intersect ",
    "∀": " for all ", "∃": " there exists ", "∅": " the empty set ",
    "∴": " therefore ", "∵": " because ",
    # Superscripts / subscripts
    "²": " squared ", "³": " cubed ", "¹": " to the first ",
    "⁰": " to the zero ", "⁴": " to the fourth ", "⁵": " to the fifth ",
    "⁶": " to the sixth ", "⁷": " to the seventh ", "⁸": " to the eighth ",
    "⁹": " to the ninth ", "ⁿ": " to the n ",
    "₀": " sub zero ", "₁": " sub one ", "₂": " sub two ",
    "₃": " sub three ", "₄": " sub four ", "₅": " sub five ",
    "₆": " sub six ", "₇": " sub seven ", "₈": " sub eight ",
    "₉": " sub nine ", "ₙ": " sub n ",
    # Fractions and misc
    "½": " one half ", "⅓": " one third ", "⅔": " two thirds ",
    "¼": " one quarter ", "¾": " three quarters ",
    "°": " degrees ", "℉": " degrees Fahrenheit ", "℃": " degrees Celsius ",
    "µ": " micro ", "ℓ": " ell ", "ℏ": " h bar ",
    # Plain ASCII operators, for maths written without a rendering library.
    # Hyphen-minus is deliberately absent: it is a hyphen far more often.
    "+": " plus ", "=": " equals ",
}

_MATH_TABLE = str.maketrans(_MATH)
_PUNCT_TABLE = str.maketrans(_PUNCT)
# Without the maths pass, primes still need to sound like punctuation, not symbols.
_PRIME_TABLE = str.maketrans({"′": "'", "″": "''", "‴": "'''"})


def clean(text, speak_math=True):
    """Turn raw captured text into a speakable string."""
    if not text:
        return ""
    text = text.replace(OBJECT_REPLACEMENT, " ")
    text = text.translate(_INVISIBLE)
    text = text.translate(_PUNCT_TABLE)
    text = text.translate(_MATH_TABLE if speak_math else _PRIME_TABLE)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # Collapse runs of spaces/tabs but keep newlines, which carry block structure.
    text = re.sub(r"[^\S\n]+", " ", text)
    # Symbol expansion pads with spaces, which can strand punctuation: "infinity ."
    text = re.sub(r" +([,.;:!?])", r"\1", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# Abbreviations that end in a period without ending a sentence.
_ABBREV = {
    "mr", "mrs", "ms", "dr", "prof", "st", "jr", "sr", "vs", "etc", "al",
    "fig", "figs", "eq", "eqs", "ch", "chap", "sec", "sect", "vol", "no", "nos",
    "pp", "p", "ex", "approx", "cf", "ibid", "resp", "inc", "ltd", "co",
    "e.g", "i.e", "viz", "def", "thm", "cor", "prop", "lem",
}

_CLOSERS = "\"')\\]”’"
_SENT_END = re.compile("([.!?][" + _CLOSERS + "]*)(\\s+)")
_ENDS_SENTENCE = re.compile("[.!?][" + _CLOSERS + "]*$")


def _is_false_boundary(left):
    """True when the period at the end of `left` does not end a sentence."""
    tail = re.search(r"([A-Za-z.]+)\.$", left)
    if tail:
        word = tail.group(1).lower().rstrip(".")
        if word in _ABBREV:
            return True
        # Single initials: "J. Smith", and enumerations like "a."
        if len(word) == 1:
            return True
    # Decimal numbers and numbered headings: "2.", "3.14"
    if re.search(r"\d\.$", left):
        return True
    return False


def _hard_wrap(chunk, max_len):
    """Break a chunk with no sentence punctuation into speakable pieces."""
    if len(chunk) <= max_len:
        return [chunk]
    pieces, current = [], ""
    # Prefer clause boundaries, then fall back to plain spaces.
    for part in re.split(r"(?<=[,;:])\s+", chunk):
        if current and len(current) + len(part) + 1 > max_len:
            pieces.append(current.strip())
            current = part
        else:
            current = (current + " " + part).strip()
    if current:
        pieces.append(current.strip())

    out = []
    for piece in pieces:
        while len(piece) > max_len:
            cut = piece.rfind(" ", 0, max_len)
            if cut <= 0:
                cut = max_len
            out.append(piece[:cut].strip())
            piece = piece[cut:].strip()
        if piece:
            out.append(piece)
    return [p for p in out if p]


def _split_paragraph(para, max_len):
    sentences, start = [], 0
    for match in _SENT_END.finditer(para):
        end = match.end(1)
        if _is_false_boundary(para[start:end]):
            continue
        piece = para[start:end].strip()
        if piece:
            sentences.extend(_hard_wrap(piece, max_len))
        start = match.end()
    tail = para[start:].strip()
    if tail:
        sentences.extend(_hard_wrap(tail, max_len))
    return sentences


def _join_wrapped(lines):
    """Rejoin lines a renderer broke mid-sentence.

    Chromium sometimes emits a newline per line box rather than per block, which
    would otherwise make the voice stop at every visual line break.
    """
    joined = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if joined:
            prev = joined[-1]
            # A line that opens lower-case or with a digit continues the one
            # before it - but only when that line clearly stopped mid-sentence,
            # which a trailing comma or lower-case letter shows. The digit case
            # matters for equations: "In particular," is followed by a rewritten
            # formula such as "5 x plus 3" that must not become its own sentence.
            continues = line[0].islower() or line[0].isdigit() or line[0] in ",;:)"
            if continues and not _ENDS_SENTENCE.search(prev):
                joined[-1] = prev + " " + line
                continue
        joined.append(line)
    return joined


def trim_trailing_ui(text, max_lines=25, max_len=30, min_run=3):
    """Drop a trailing cluster of short, unpunctuated lines.

    Vivaldi renders its status bar into the same accessible document as the web
    page, so reading a page to the end otherwise finishes with "Break Mode",
    "Zoom level", "100 %" and friends. Real prose ends in sentence punctuation or
    runs longer than a UI label, so a trailing run of short bare lines is chrome.

    Only applied to point/document captures - a selection is exact and never
    trimmed. Conservative by design: it needs a run of at least `min_run` lines
    and gives up after `max_lines`.
    """
    lines = text.split("\n")
    cut = len(lines)
    while cut > 0 and (len(lines) - cut) < max_lines:
        candidate = lines[cut - 1].strip()
        if not candidate:
            cut -= 1
            continue
        if len(candidate) < max_len and not _ENDS_SENTENCE.search(candidate):
            cut -= 1
            continue
        break
    return "\n".join(lines[:cut]).rstrip() if (len(lines) - cut) >= min_run else text


def split_sentences(text, max_len=350):
    """Split speakable text into chunks small enough to navigate and interrupt."""
    if not text:
        return []
    out = []
    for block in re.split(r"\n{2,}", text):
        for para in _join_wrapped(block.split("\n")):
            out.extend(_split_paragraph(para, max_len))
    # Keep anything with a letter, a digit, or a maths operator. Filtering on
    # letters alone silently swallowed lone "+" and "=" lines from equations.
    return [s for s in out if s and re.search(r"[A-Za-z0-9+=<>×÷±∫∑√]", s)]
