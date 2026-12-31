"""Tests for the encoding policy of the standard streams."""

import io
import sys
from collections.abc import Callable

import pytest

from pyclifer.core.mixins.encoding import OutputEncodingMixin, apply_output_encoding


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
