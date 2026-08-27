"""Pull text off the screen with UI Automation.

Two questions matter: *what is selected*, and *what is under this point*. Both are
answered through a TextPattern provider, found by hit-testing the point and then
walking up the tree until a provider appears. Walking up (rather than searching
down from the window) is what keeps us on the web page instead of the browser's
own UI - Vivaldi's chrome is itself a Chromium document and would otherwise win.
"""

import os
from collections import namedtuple

import comtypes.client

from . import mathspeak
from . import win32util as w

MAX_CHARS = 120000

# What the caller wants read.
MODE_AUTO = "auto"            # selection if there is one, else from the point on
MODE_SELECTION = "selection"  # only what is highlighted
MODE_POINT = "point"          # from the point to the end, ignoring any selection
MODE_DOCUMENT = "document"    # the whole page
MODE_CLIPBOARD = "clipboard"  # whatever Ctrl+C yields

Result = namedtuple("Result", "text source detail")


class TextCapture:
    """Owns the UIA client. Create and call it from one thread only."""

    def __init__(self):
        self.M = comtypes.client.GetModule("UIAutomationCore.dll")
        self.uia = comtypes.client.CreateObject(
            self.M.CUIAutomation, interface=self.M.IUIAutomation
        )
        self.walker = self.uia.RawViewWalker
        self.own_pid = os.getpid()

    # -- finding a text provider ---------------------------------------------

    def _is_ours(self, element):
        try:
            return element.CurrentProcessId == self.own_pid
        except Exception:
            return False

    def _provider_for(self, element, max_depth=30):
        """Nearest ancestor-or-self exposing TextPattern."""
        node, depth = element, 0
        while node and depth < max_depth:
            try:
                if node.GetCurrentPropertyValue(
                    self.M.UIA_IsTextPatternAvailablePropertyId
                ):
                    pattern = node.GetCurrentPattern(self.M.UIA_TextPatternId)
                    if pattern:
                        return node, pattern.QueryInterface(
                            self.M.IUIAutomationTextPattern
                        )
            except Exception:
                pass
            try:
                node = self.walker.GetParentElement(node)
            except Exception:
                return None, None
            depth += 1
        return None, None

    def provider_at(self, x, y):
        try:
            element = self.uia.ElementFromPoint(self.M.tagPOINT(int(x), int(y)))
        except Exception:
            return None, None
        if not element or self._is_ours(element):
            return None, None
        return self._provider_for(element)

    def provider_focused(self):
        try:
            element = self.uia.GetFocusedElement()
        except Exception:
            return None, None
        if not element or self._is_ours(element):
            return None, None
        return self._provider_for(element)

    # -- reading text off a provider -----------------------------------------

    def _selection_text(self, pattern):
        try:
            ranges = pattern.GetSelection()
        except Exception:
            return None
        if not ranges:
            return None
        parts = []
        try:
            count = ranges.Length
        except Exception:
            return None
        for i in range(count):
            try:
                parts.append(ranges.GetElement(i).GetText(MAX_CHARS))
            except Exception:
                continue
        text = "".join(parts)
        # A caret with nothing highlighted comes back as a degenerate range.
        return text if text.strip() else None

    def _from_point_text(self, pattern, x, y):
        try:
            found = pattern.RangeFromPoint(self.M.tagPOINT(int(x), int(y)))
        except Exception:
            return None
        if not found:
            return None
        try:
            # Start at the top of the paragraph so we never begin mid-word.
            found.ExpandToEnclosingUnit(self.M.TextUnit_Paragraph)
            found.MoveEndpointByRange(
                self.M.TextPatternRangeEndpoint_End,
                pattern.DocumentRange,
                self.M.TextPatternRangeEndpoint_End,
            )
            text = found.GetText(MAX_CHARS)
        except Exception:
            return None
        return text if text.strip() else None

    def _document_text(self, pattern):
        try:
            text = pattern.DocumentRange.GetText(MAX_CHARS)
        except Exception:
            return None
        return text if text.strip() else None

    # -- equations ------------------------------------------------------------

    def _text_leaves(self, element):
        """Every text leaf under `element` as (name, (left, top, width, height)).

        One cached call: asking for the properties individually afterwards costs
        a cross-process round trip each and is far slower.
        """
        try:
            cache = self.uia.CreateCacheRequest()
            cache.AddProperty(self.M.UIA_NamePropertyId)
            cache.AddProperty(self.M.UIA_BoundingRectanglePropertyId)
            condition = self.uia.CreatePropertyCondition(
                self.M.UIA_ControlTypePropertyId, self.M.UIA_TextControlTypeId)
            found = element.FindAllBuildCache(
                self.M.TreeScope_Descendants, condition, cache)
        except Exception:
            return []

        leaves = []
        for index in range(found.Length):
            try:
                node = found.GetElement(index)
                name = node.CachedName or ""
                box = node.CachedBoundingRectangle
                leaves.append(
                    (name, (box.left, box.top,
                            box.right - box.left, box.bottom - box.top)))
            except Exception:
                continue
        return leaves

    def _resolve_math(self, text, element):
        """Rewrite equations in `text` as speakable phrases."""
        lines = text.split("\n")
        runs = mathspeak.find_runs(lines)
        if not runs or element is None:
            return text

        leaves = self._text_leaves(element)
        names = mathspeak.index_leaves(leaves)
        # Rewrite back to front so earlier indices stay valid.
        for start, stop in reversed(runs):
            spoken = mathspeak.speak_run(lines[start:stop], leaves, names)
            if spoken:
                lines[start:stop] = [spoken]
        return "\n".join(lines)

    def _result(self, text, source, element):
        """Package captured text, resolving any equations it contains."""
        return Result(self._resolve_math(text, element), source, _describe(element))

    # -- the public entry point ----------------------------------------------

    def grab(self, mode=MODE_AUTO, point=None, allow_clipboard=True):
        """Capture text according to `mode`. Returns a Result, or None.

        `allow_clipboard` gates the Ctrl+C fallback, which the background
        selection watcher must not use - it would fire constantly.
        """
        if mode == MODE_CLIPBOARD:
            text = w.copy_selection()
            if text and text.strip():
                return Result(text, "clipboard", "copied selection")
            return None

        x, y = point if point else w.cursor_pos()

        # Chromium builds its accessibility tree lazily; poke it awake first.
        w.nudge_accessibility(w.window_at(x, y))

        at_point, pattern_point = self.provider_at(x, y)
        focused, pattern_focus = self.provider_focused()

        candidates = []
        for element, pattern in ((at_point, pattern_point), (focused, pattern_focus)):
            if pattern is not None and not any(p is pattern for _, p in candidates):
                candidates.append((element, pattern))

        if mode in (MODE_AUTO, MODE_SELECTION):
            for element, pattern in candidates:
                text = self._selection_text(pattern)
                if text:
                    return self._result(text, "selection", element)

        if mode in (MODE_AUTO, MODE_POINT) and pattern_point is not None:
            text = self._from_point_text(pattern_point, x, y)
            if text:
                return self._result(text, "point", at_point)

        if mode == MODE_DOCUMENT:
            for element, pattern in candidates:
                text = self._document_text(pattern)
                if text:
                    return self._result(text, "document", element)

        if mode in (MODE_AUTO, MODE_SELECTION) and allow_clipboard:
            # UIA came up empty; Ctrl+C still works almost everywhere.
            text = w.copy_selection()
            if text and text.strip():
                return Result(text, "clipboard", "copied selection")

        if mode == MODE_AUTO:
            for element, pattern in candidates:
                text = self._document_text(pattern)
                if text:
                    return self._result(text, "document", element)

        return None

    # -- diagnostics ----------------------------------------------------------

    def diagnose(self, point=None):
        """Human-readable report of what UIA can see right now."""
        x, y = point if point else w.cursor_pos()
        hwnd = w.window_at(x, y)
        lines = [
            f"point            : ({x}, {y})",
            f"window at point  : {w.window_title(hwnd)!r} [{w.window_class(hwnd)}]",
            f"foreground window: {w.window_title(w.foreground_window())!r}",
        ]
        w.nudge_accessibility(hwnd)

        at_point, pattern_point = self.provider_at(x, y)
        lines.append(f"provider at point: {_describe(at_point) if at_point else 'NONE'}")
        if pattern_point is not None:
            sel = self._selection_text(pattern_point)
            pt = self._from_point_text(pattern_point, x, y)
            doc = self._document_text(pattern_point)
            lines.append(f"  selection      : {_preview(sel)}")
            lines.append(f"  from point     : {_preview(pt)}")
            lines.append(f"  document       : {_preview(doc)}")

        focused, pattern_focus = self.provider_focused()
        lines.append(f"provider focused : {_describe(focused) if focused else 'NONE'}")
        if pattern_focus is not None:
            lines.append(f"  selection      : {_preview(self._selection_text(pattern_focus))}")
        return "\n".join(lines)


def _describe(element):
    if element is None:
        return "unknown"
    try:
        name = (element.CurrentName or "").strip()
    except Exception:
        name = ""
    try:
        control_type = element.CurrentControlType
    except Exception:
        control_type = 0
    kind = {50030: "document", 50004: "edit", 50020: "text",
            50033: "pane", 50032: "window"}.get(control_type, str(control_type))
    return f"{kind}: {name[:40]}" if name else kind


def _preview(text, width=70):
    if not text:
        return "-"
    flat = " ".join(text.split())
    return f"({len(text)} chars) {flat[:width]}" + ("..." if len(flat) > width else "")
