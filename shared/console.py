"""Console output that survives a legacy code page.

Python encodes a redirected stdout with the system code page. On Windows that
is often cp1252, which has no Chinese, so printing a setting or a player's name
into a pipe or a log file raised UnicodeEncodeError.
"""
from __future__ import annotations

import sys


def use_utf8_output() -> None:
    """Make stdout and stderr write UTF-8; call before the first print."""
    for stream in (sys.stdout, sys.stderr):
        # None without a console (pythonw); a replaced stream may lack reconfigure.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
