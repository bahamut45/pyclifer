"""A command reads the output format of the application and prints a response itself."""

from typing import Any

import pytest
import yaml

from pyclifer import (
    BaseContext,
    BaseRenderer,
    Response,
    app_group,
    make_pass_decorator,
    output_filter_option,
)
from pyclifer.testing import CliResult, invoke


class AppContext(BaseContext):
    """The context of an application, as a generated project declares it."""


pass_cli_context = make_pass_decorator(AppContext)

USERS = [{"id": 1, "name": "Alice"}]


def users() -> Response:
    """A response a command prints."""
    return Response(success=True, message="Users retrieved", data={"results": USERS})


def answer(body: Any, *args: str, **config: Any) -> CliResult:
    """Run a command whose body receives the context of the application."""

    @app_group(context_factory=AppContext, **config)
    def cli():
        """Application."""

    @cli.command()
    @output_filter_option()
    @pass_cli_context
    def run(ctx):
        """Answer."""
        return body(ctx)

    return invoke(cli, ["run", *args] if args[:1] != ("-o",) else [*args[:2], "run", *args[2:]])


def say_format(ctx: AppContext) -> None:
    """Write the format the context announces."""
    ctx.console.print(repr(ctx.output_format))


def print_users(ctx: AppContext) -> None:
    """Print the response by hand."""
    ctx.print_result_based_on_format(users())


class TestFormatInsideACommand:
    """The context announces the active output format while the command runs."""

    @pytest.mark.parametrize(
        ("args", "config", "expected"),
        [
            ((), {}, "'table'"),
            (("-o", "json"), {}, "'json'"),
            ((), {"output_format_default": "yaml"}, "'yaml'"),
        ],
    )
    def test_format_is_announced(self, args: tuple, config: dict, expected: str):
        result = answer(say_format, *args, **config)

        assert result.exit_code == 0, result.output
        assert result.output.strip() == expected

    def test_format_chosen_by_the_command_is_kept(self):
        def body(ctx):
            ctx.output_format = "yaml"
            print_users(ctx)

        result = answer(body, "-o", "json")

        assert result.exit_code == 0, result.output
        assert yaml.safe_load(result.output)["message"] == "Users retrieved"
        assert not result.output.startswith("{")

    def test_there_is_no_format_outside_a_command(self):
        assert AppContext().output_format is None


class TestManualPrint:
    """A response printed by the command follows the output options."""

    def test_output_format_is_followed(self):
        result = answer(print_users, "-o", "json")

        assert result.exit_code == 0, result.output
        assert result.json["data"]["results"] == USERS

    def test_output_filter_is_followed(self):
        result = answer(print_users, "-o", "raw", "-f", "results.0.name")

        assert result.exit_code == 0, result.output
        assert result.output == "Alice\n"

    def test_refused_path_is_answered_once(self):
        result = answer(print_users, "-o", "json", "-f", "nope")

        assert result.exit_code == 2, result.output
        assert result.json["data"]["results"][0]["available_keys"] == ["results"]

    def test_printed_exception_is_not_filtered(self):
        def body(ctx):
            ctx.print_error_based_on_format(ConnectionError("server unreachable"))

        result = answer(body, "-o", "json", "-f", "results.0.name")

        assert result.exit_code == 0, result.output
        assert result.json["message"] == "server unreachable"


class Broken(BaseRenderer):
    """A renderer that cannot serialize."""

    def serialize(self, response: Response) -> dict:
        """Fail."""
        raise RuntimeError("renderer bug")


class TestFailuresAreNotFiltered:
    """A failure the framework answers is not narrowed down by the filter of the command."""

    def test_rendering_failure_is_answered_in_full(self):
        def body(ctx):
            return Response(success=True, message="ok", data={"id": 1}, renderer=Broken())

        result = answer(body, "-o", "json", "-f", "id")

        assert result.exit_code == 1, result.output
        assert result.json["message"] == "renderer bug"


class TestDocumentedExample:
    """The manual printing example of the documentation runs as written."""

    def test_example_prints_in_the_requested_format(self):
        pass_base_context = make_pass_decorator(BaseContext, ensure=True)

        @app_group()
        def cli():
            """CLI with output management."""

        @cli.command()
        @pass_base_context
        def get_users(ctx):
            """List users."""
            ctx.print_result_based_on_format(users())

        result = invoke(cli, ["-o", "json", "get-users"])

        assert result.exit_code == 0, result.output
        assert result.json["data"]["results"] == USERS
