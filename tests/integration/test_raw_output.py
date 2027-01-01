"""The raw format writes the data as it is, with and without an output filter."""

import datetime
import enum
import json
import subprocess
import sys
from typing import Any

import pytest

from pyclifer import (
    BaseContext,
    BaseRenderer,
    OperationResult,
    Response,
    app_group,
    output_filter_option,
)
from pyclifer.testing import CliResult, invoke


class Color(enum.Enum):
    """A value JSON writes as a string."""

    RED = "red"


class Values(BaseRenderer):
    """Serialise the rows, so that a filter path can reach the value."""

    fields = ["data"]


def answer(value: Any, *args: str) -> CliResult:
    """Run a command returning value in its only row, in the raw format."""

    @app_group()
    def app() -> None:
        """An application."""

    @app.command()
    @output_filter_option()
    def show() -> Response:
        """Show the value."""
        row = OperationResult.ok("item", data={"v": value})
        return Response.from_results([row], renderer=Values())

    return invoke(app, ["-o", "raw", "show", *args])


def extract(value: Any) -> CliResult:
    """Run the command with a filter selecting the value."""
    return answer(value, "-f", "results.0.data.v")


MARKUP = ["[bold]x[/bold]", ":smile:", "[/x]"]

APP = """
from pyclifer import Response, app_group, output_filter_option

@app_group()
def app():
    '''An application.'''

@app.command()
@output_filter_option()
def show():
    '''Show.'''
    return Response(success=True, message="ok")

app()
"""


class TestFullResponse:
    """The whole response is the JSON of the data."""

    @pytest.mark.parametrize("value", [*MARKUP, [None], [True], "a\tb", "é"])
    def test_value_is_read_back_unchanged(self, value: Any) -> None:
        result = answer(value)
        assert result.exit_code == 0
        assert result.json["data"]["results"][0]["data"]["v"] == value

    def test_response_is_one_line(self) -> None:
        assert answer("x" * 500).output.count("\n") == 1


class TestExtractedString:
    """A string is written without quotes and without any rewriting."""

    @pytest.mark.parametrize(
        "value", [*MARKUP, "a\tb", "a\rb", "a\ab", "a\nb", "\x1b[31mred\x1b[0m", "é", ""]
    )
    def test_string_is_written_as_it_is(self, value: str) -> None:
        result = extract(value)
        assert result.exit_code == 0
        assert result.output == f"{value}\n"

    def test_long_string_is_not_wrapped(self) -> None:
        value = "word " * 100
        assert extract(value).output == f"{value}\n"


class TestExtractedValue:
    """Anything that is not a string is written as JSON, as jq -r does."""

    @pytest.mark.parametrize(
        "value, written",
        [
            ([None], "[null]"),
            ([True], "[true]"),
            ({"a": "[/x]"}, '{"a": "[/x]"}'),
            ([], "[]"),
            (None, "null"),
            (True, "true"),
            (False, "false"),
            (0, "0"),
            (1.5, "1.5"),
        ],
    )
    def test_value_is_written_as_json(self, value: Any, written: str) -> None:
        result = extract(value)
        assert result.exit_code == 0
        assert result.output == f"{written}\n"
        assert json.loads(result.output) == value

    @pytest.mark.parametrize(
        "value, written",
        [
            (Color.RED, "red"),
            (datetime.datetime(2027, 1, 1, 12), "2027-01-01 12:00:00"),
        ],
    )
    def test_value_json_writes_as_a_string_has_no_quotes(self, value: Any, written: str) -> None:
        assert extract(value).output == f"{written}\n"


class TestClosedPipe:
    """A reader that stops early, such as head, ends the command without a traceback."""

    # A real process: the pipe belongs to it.
    @pytest.mark.parametrize("args", [[], ["-f", "message"]], ids=["full", "filtered"])
    def test_nothing_is_reported(self, args: list[str]) -> None:
        command = [sys.executable, "-c", APP, "-o", "raw", "show", *args]
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert process.stdout is not None and process.stderr is not None
        process.stdout.close()
        error = process.stderr.read()
        assert process.wait(60) == 1
        assert error == b""


class TestConsole:
    """The console of the context handles the raw output, as it does for the other formats."""

    @staticmethod
    def _print(ctx: BaseContext) -> None:
        """Print a response in the raw format."""
        ctx.output_format = "raw"
        ctx.print_result_based_on_format(Response(success=True, message="[bold]x[/bold]"))

    def test_output_can_be_captured(self, capsys: pytest.CaptureFixture[str]) -> None:
        ctx = BaseContext()
        with ctx.console.capture() as capture:
            self._print(ctx)
        assert json.loads(capture.get())["message"] == "[bold]x[/bold]"
        assert capsys.readouterr().out == ""

    def test_quiet_console_writes_nothing(self, capsys: pytest.CaptureFixture[str]) -> None:
        ctx = BaseContext()
        ctx.console.quiet = True
        self._print(ctx)
        assert capsys.readouterr().out == ""
