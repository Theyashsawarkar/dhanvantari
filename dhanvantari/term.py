"""The terminal look: rounded corners only (╭╮╰╯), colour only for meaning
(red an error, yellow waiting on you, green fine, muted what's secondary),
no colour at all when it isn't a terminal or NO_COLOR is set."""
import os
import shutil
import sys
import unicodedata

CODES = {"red": "31", "yellow": "33", "green": "32", "muted": "2", "bold": "1", "peach": "38;5;216"}
SEV_COLOR = {"error": "red", "warn": "yellow", "info": "muted"}
SEV_MARK = {"error": "●", "warn": "●", "info": "○"}


def color_on(stream=sys.stdout):
    return stream.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb"


class Paint:
    def __init__(self, on=None):
        self.on = color_on() if on is None else on

    def __call__(self, text, color):
        if not self.on or not color:
            return text
        return f"\x1b[{CODES[color]}m{text}\x1b[0m"


def width(text):
    """Columns a string takes (wide characters count two, colour codes none)."""
    import re
    t = re.sub(r"\x1b\[[0-9;]*m", "", text)
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 0 if unicodedata.combining(c) else 1 for c in t)


def cut(text, n):
    if width(text) <= n:
        return text
    out = ""
    for c in text:
        if width(out + c + "…") > n:
            break
        out += c
    return out + "…"


def cols():
    return max(48, min(100, shutil.get_terminal_size((88, 24)).columns))


def box(title, lines, paint, right="", w=None):
    """A rounded frame: ╭─ title ─── right ─╮ … ╰───╯."""
    w = w or cols()
    inner = w - 4
    head = f"─ {title} " if title else ""
    tail = f" {right} ─" if right else ""
    fill = max(1, w - 2 - width(head) - width(tail))
    out = [paint("╭" + head, "muted") + paint("─" * fill + tail + "╮", "muted")]
    for line in lines:
        line = cut(line, inner)
        out.append(paint("│", "muted") + " " + line + " " * (inner - width(line)) + " " + paint("│", "muted"))
    out.append(paint("╰" + "─" * (w - 2) + "╯", "muted"))
    return "\n".join(out)
