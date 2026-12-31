"""Encoding of the standard streams of an application, on both help paths.

Each case runs in a real process: the encoding belongs to the process, and the stream the platform
would give is simulated by reconfiguring it before the application is called.
"""

import json
import os
import subprocess
import sys

import pytest

APP = """
import json, os, sys
from pyclifer import Response, app_group

if os.environ.get("STREAM_ENCODING"):
    sys.stdout.reconfigure(encoding=os.environ["STREAM_ENCODING"])

@app_group(**json.loads(os.environ["APP_OPTIONS"]))
def cli():
    \'\'\'Appli é.\'\'\'

@cli.command()
def show():
    \'\'\'Show a name.\'\'\'
    return Response(success=True, message="ok", data={"name": "é"})

@cli.command()
def streams():
    \'\'\'Show how the streams are set.\'\'\'
    data = {"stdout": sys.stdout.encoding, "stderr_errors": sys.stderr.errors}
    return Response(success=True, message="ok", data=data)

cli(prog_name="cli")
"""

UTF8 = "é".encode()
LATIN1 = "é".encode("latin-1")

help_paths = pytest.mark.parametrize("rich", [True, False], ids=["rich help", "plain help"])
outputs = pytest.mark.parametrize(
    "args",
    [["-o", "json", "show"], ["-o", "yaml", "show"], ["--help"]],
    ids=["json", "yaml", "help"],
)


def _run(
    args: list[str],
    rich: bool,
    force: bool | None = None,
    stream: str | None = None,
    ioencoding: str | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run the application with the given help path, setting, stream and environment."""
    options: dict[str, bool] = {"use_rich_help": rich}
    if force is not None:
        options["force_utf8_output"] = force
    env = {key: value for key, value in os.environ.items() if key != "PYTHONIOENCODING"}
    env |= {"APP_OPTIONS": json.dumps(options), "COLUMNS": "120"}
    if stream is not None:
        env["STREAM_ENCODING"] = stream
    if ioencoding is not None:
        env["PYTHONIOENCODING"] = ioencoding
    # No -I: it would make Python ignore PYTHONIOENCODING.
    return subprocess.run(
        [sys.executable, "-c", APP, *args], env=env, capture_output=True, check=False
    )


class TestStreamThatIsNotUtf8:
    """A stream the platform opened with a narrow encoding, the user having chosen none."""

    @help_paths
    @outputs
    def test_it_is_switched_to_utf8_by_default(self, rich, args):
        result = _run(args, rich, stream="ascii")

        assert result.returncode == 0, result.stderr
        assert UTF8 in result.stdout

    @help_paths
    def test_force_utf8_output_false_leaves_it_alone(self, rich):
        result = _run(["-o", "json", "show"], rich, force=False, stream="ascii")

        assert result.returncode == 1
        assert UTF8 not in result.stdout
        assert json.loads(result.stdout)["success"] is False


class TestPythonIoEncoding:
    """The encoding the user asked for wins over the setting of the application."""

    @help_paths
    @outputs
    @pytest.mark.parametrize("force", [True, False])
    def test_it_is_respected(self, rich, args, force):
        result = _run(args, rich, force=force, ioencoding="latin-1")

        assert result.returncode == 0, result.stderr
        assert LATIN1 in result.stdout
        assert UTF8 not in result.stdout

    @help_paths
    def test_an_encoding_too_narrow_for_the_value_still_fails(self, rich):
        result = _run(["-o", "json", "show"], rich, ioencoding="ascii")

        assert result.returncode == 1
        assert json.loads(result.stdout)["success"] is False

    @help_paths
    def test_the_error_handler_of_stderr_is_kept(self, rich):
        result = _run(["-o", "json", "streams"], rich, ioencoding="latin-1")

        data = json.loads(result.stdout)["data"]
        assert data == {"stdout": "iso8859-1", "stderr_errors": "backslashreplace"}
