"""Printing Chinese everywhere."""
from __future__ import annotations

import sys


def print_any_text() -> None:
    """Let print() write names and messages in any language.

    When the output goes to a file or another program, Windows uses the
    system's old code page. An English one has no Chinese characters, and
    printing a player's name would raise an error in the middle of the game.
    Such a stream is switched to UTF-8; one that can write Chinese stays as it is.
    """
    for stream in (sys.stdout, sys.stderr):
        if not hasattr(stream, "reconfigure"):      # no console at all, or one that somebody replaced
            continue
        try:
            "细胞".encode(stream.encoding or "ascii")
        except (UnicodeEncodeError, LookupError):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
