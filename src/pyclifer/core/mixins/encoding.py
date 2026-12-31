"""Encoding policy of the standard streams of an application."""

import codecs
import contextlib
import os
import sys
from contextvars import ContextVar
from typing import Any, TextIO

import click_extra
from rich.console import Console

from ..output.exit_codes import ExitCode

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


def describe_encoding_error(error: UnicodeEncodeError) -> str | None:
    """Explain an encoding error that stdout is responsible for.

    Args:
        error: The error raised while writing.

    Returns:
        A message naming the encoding of stdout and the character it cannot write, or None when
        stdout can write it, the error then coming from something else. The message is plain
        ascii, so that it can itself be written.
    """
    encoding = getattr(sys.stdout, "encoding", None)
    if not encoding:
        return None
    refused = error.object[error.start : error.end]
    try:
        refused.encode(encoding)
    except UnicodeEncodeError:
        return (
            f"stdout uses '{encoding}' and cannot write the character U+{ord(refused[0]):04X}. "
            "Set PYTHONIOENCODING=utf-8 to write it."
        )
    return None


def discard_refused_output(console: Console, error: Exception) -> None:
    """Drop what a Rich console still holds after a write its stream refused.

    Rich keeps the text it could not write and would send it again with the next print, which
    would then fail in the same way.

    Args:
        console: The console that was writing.
        error: The failure being answered. Anything but an encoding error leaves the console alone.
    """
    if isinstance(error, UnicodeEncodeError):
        # Ending a capture empties the buffer without writing it.
        with console.capture():
            pass


class OutputEncodingMixin:
    """Remember how the standard streams were before the command ran."""

    def main(self, *args: Any, **kwargs: Any) -> Any:
        """Run the command under the encoding policy of the application.

        The initial settings of the streams are kept for that policy. A character stdout cannot
        write, in a help screen for instance, ends a standalone run with a message and no
        traceback.

        Args:
            *args: Positional arguments of click's main.
            **kwargs: Keyword arguments of click's main.

        Returns:
            What click's main returns.
        """
        token = _STREAMS_BEFORE_MAIN.set(_snapshot())
        try:
            return super().main(*args, **kwargs)  # type: ignore[misc]
        except UnicodeEncodeError as error:
            explained = describe_encoding_error(error)
            # A caller that asked for the exceptions gets the original one.
            if explained is None or not kwargs.get("standalone_mode", True):
                raise
            click_extra.echo(f"Error: {explained}", err=True)
            sys.exit(ExitCode.ERROR)
        finally:
            _STREAMS_BEFORE_MAIN.reset(token)
