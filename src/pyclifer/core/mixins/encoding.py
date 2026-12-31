"""Encoding policy of the standard streams of an application."""

import codecs
import contextlib
import os
import sys
from contextvars import ContextVar
from typing import Any, TextIO

_Snapshot = tuple[tuple[TextIO, str, str], ...]

# Kept per execution context and not on the group: one group object serves every invocation.
_STREAMS_BEFORE_MAIN: ContextVar[_Snapshot] = ContextVar("pyclifer_streams_before_main", default=())


def _snapshot() -> _Snapshot:
    """Return the standard output streams that can be reconfigured, with their current settings."""
    return tuple(
        (stream, stream.encoding, stream.errors)
        for stream in (sys.stdout, sys.stderr)
        if hasattr(stream, "reconfigure")
    )


def apply_output_encoding(force_utf8: bool) -> None:
    """Set the encoding of stdout and stderr for the application that is starting.

    PYTHONIOENCODING wins: when the user set it, the streams are what Python made them from it.
    Otherwise a stream that does not speak UTF-8 is switched to it if force_utf8 is true, and is
    left as the platform made it if not. Streams changed since main started, which click-extra
    does, are put back first. The error handler of a stream is always kept.

    Args:
        force_utf8: Whether the application switches a stream that does not speak UTF-8.
    """
    chosen_by_user = bool(os.environ.get("PYTHONIOENCODING")) and not sys.flags.ignore_environment
    switch = force_utf8 and not chosen_by_user
    for stream, encoding, errors in _STREAMS_BEFORE_MAIN.get() or _snapshot():
        if switch and codecs.lookup(encoding).name != "utf-8":
            encoding = "utf-8"
        if (stream.encoding, stream.errors) == (encoding, errors):
            continue
        # A stream that refuses a new encoding, one already read from for instance, keeps its
        # own: the command still runs.
        with contextlib.suppress(OSError, ValueError):
            stream.reconfigure(encoding=encoding, errors=errors)  # type: ignore[union-attr]


class OutputEncodingMixin:
    """Remember how the standard streams were before the command ran."""

    def main(self, *args: Any, **kwargs: Any) -> Any:
        """Run the command, keeping the initial settings of the streams for the encoding policy.

        Args:
            *args: Positional arguments of click's main.
            **kwargs: Keyword arguments of click's main.

        Returns:
            What click's main returns.
        """
        token = _STREAMS_BEFORE_MAIN.set(_snapshot())
        try:
            return super().main(*args, **kwargs)  # type: ignore[misc]
        finally:
            _STREAMS_BEFORE_MAIN.reset(token)
