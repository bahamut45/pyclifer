"""Tests for the encoding policy of the standard streams."""

import io
import sys
from collections.abc import Callable
from unittest.mock import MagicMock

import pytest
from rich.console import Console

from pyclifer.core.mixins.encoding import (
    OutputEncodingMixin,
    apply_output_encoding,
    describe_encoding_error,
    discard_refused_output,
)


def _stream(encoding: str, errors: str = "strict") -> io.TextIOWrapper:
    """Return a text stream over memory with the given settings."""
    return io.TextIOWrapper(io.BytesIO(), encoding=encoding, errors=errors)


@pytest.fixture
def narrow_streams(monkeypatch) -> Callable[[], tuple[io.TextIOWrapper, io.TextIOWrapper]]:
    """Return a function that puts ascii streams in place of stdout and stderr.

    It has to be called by the test itself: pytest sets its own capture streams again when the
    test starts, over anything a fixture put there.
    """
    monkeypatch.delenv("PYTHONIOENCODING", raising=False)

    def install() -> tuple[io.TextIOWrapper, io.TextIOWrapper]:
        """Install the streams and return them."""
        stdout, stderr = _stream("ascii"), _stream("ascii", "backslashreplace")
        monkeypatch.setattr(sys, "stdout", stdout)
        monkeypatch.setattr(sys, "stderr", stderr)
        return stdout, stderr

    return install


class TestApplyOutputEncoding:
    """Tests for apply_output_encoding."""

    def test_switches_narrow_streams_and_keeps_their_error_handler(self, narrow_streams):
        stdout, stderr = narrow_streams()

        apply_output_encoding(True)

        assert (stdout.encoding, stdout.errors) == ("utf-8", "strict")
        assert (stderr.encoding, stderr.errors) == ("utf-8", "backslashreplace")

    def test_leaves_the_streams_when_not_forced(self, narrow_streams):
        streams = narrow_streams()
        apply_output_encoding(False)

        assert [stream.encoding for stream in streams] == ["ascii", "ascii"]

    def test_leaves_the_streams_when_the_user_set_the_encoding(self, narrow_streams, monkeypatch):
        streams = narrow_streams()
        monkeypatch.setenv("PYTHONIOENCODING", "ascii")

        apply_output_encoding(True)

        assert [stream.encoding for stream in streams] == ["ascii", "ascii"]

    def test_ignores_a_stream_without_reconfigure(self, narrow_streams, monkeypatch):
        streams = narrow_streams()
        monkeypatch.setattr(sys, "stdout", io.StringIO())

        apply_output_encoding(True)

        assert streams[1].encoding == "utf-8"

    def test_keeps_a_stream_that_refuses_the_new_encoding(self, narrow_streams, monkeypatch):
        stdout = narrow_streams()[0]

        def refuse(**kwargs):
            raise ValueError("refused")

        monkeypatch.setattr(stdout, "reconfigure", refuse, raising=False)

        apply_output_encoding(True)

        assert stdout.encoding == "ascii"


class TestOutputEncodingMixin:
    """Tests for OutputEncodingMixin."""

    def test_streams_changed_by_main_are_put_back(self, narrow_streams):
        streams = narrow_streams()

        class Forcing:
            def main(self):
                for stream in (sys.stdout, sys.stderr):
                    stream.reconfigure(encoding="utf-8")
                apply_output_encoding(False)
                return "done"

        class Command(OutputEncodingMixin, Forcing):
            pass

        assert Command().main() == "done"
        assert [(s.encoding, s.errors) for s in streams] == [
            ("ascii", "strict"),
            ("ascii", "backslashreplace"),
        ]


def _error(text: str) -> UnicodeEncodeError:
    """Return the error raised by writing the text in ascii."""
    with pytest.raises(UnicodeEncodeError, match="ascii") as caught:
        text.encode("ascii")
    return caught.value


class _Failing:
    """A command whose run cannot write a character."""

    def main(self, **kwargs):
        "é".encode("ascii")


class _FailingCommand(OutputEncodingMixin, _Failing):
    pass


class TestDescribeEncodingError:
    """Tests for describe_encoding_error."""

    def test_names_the_encoding_of_stdout_and_the_character(self, narrow_streams):
        narrow_streams()

        message = describe_encoding_error(_error("Hélène"))

        assert message is not None
        assert "'ascii'" in message
        assert "U+00E9" in message
        assert message.isascii()

    def test_says_nothing_when_stdout_can_write_the_character(self, monkeypatch):
        monkeypatch.setattr(sys, "stdout", _stream("utf-8"))

        assert describe_encoding_error(_error("é")) is None

    def test_says_nothing_without_a_stream(self, monkeypatch):
        monkeypatch.setattr(sys, "stdout", None)

        assert describe_encoding_error(_error("é")) is None


class TestEncodingErrorOfARun:
    """Tests for an encoding error that ends the run of a command."""

    def test_a_caller_that_wants_exceptions_gets_the_original(self, narrow_streams):
        narrow_streams()

        with pytest.raises(UnicodeEncodeError, match="ascii"):
            _FailingCommand().main(standalone_mode=False)

    def test_an_error_stdout_is_not_responsible_for_is_left_alone(self, monkeypatch):
        monkeypatch.setattr(sys, "stdout", _stream("utf-8"))

        with pytest.raises(UnicodeEncodeError, match="ascii"):
            _FailingCommand().main()

    def test_a_standalone_run_ends_with_the_message(self, narrow_streams):
        stderr = narrow_streams()[1]

        with pytest.raises(SystemExit) as caught:
            _FailingCommand().main()

        stderr.flush()
        assert caught.value.code == 1
        assert b"cannot write the character U+00E9" in stderr.buffer.getvalue()


class TestDiscardRefusedOutput:
    """Tests for discard_refused_output."""

    def test_the_refused_text_is_not_sent_again(self):
        stream = _stream("ascii")
        console = Console(file=stream)
        with pytest.raises(UnicodeEncodeError, match="ascii") as caught:
            console.print("é")

        discard_refused_output(console, caught.value)
        console.print("plain")

        stream.flush()
        assert stream.buffer.getvalue() == b"plain\n"

    def test_another_failure_leaves_the_console_alone(self):
        console = MagicMock()

        discard_refused_output(console, ValueError("other"))

        console.capture.assert_not_called()
