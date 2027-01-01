"""What the text of an application looks like on screen, in every format that reads it."""

from __future__ import annotations

import pytest
from rich.console import Console
from rich.panel import Panel

from pyclifer import (
    BaseContext,
    BaseRenderer,
    CliTable,
    CliTableColumn,
    OperationResult,
    Response,
    app_group,
    argument,
)
from pyclifer.testing import invoke

# Text Rich takes for markup or for an emoji code, and that an application means as text.
LITERAL = [
    "shop[redis]",
    "list[str]",
    "[prod] api",
    "[/var/log/app]",
    "done [/]",
    "00:ab:cd:ef:01",
    "host:key:on",
    "Done:smile:",
]

# Markup and emoji codes an application writes on purpose, and what the screen shows.
STYLED = [
    ("[green]ready[/green]", "ready"),
    ("[bold red]down[/]", "down"),
    ("sent :rocket:", "sent 🚀"),
    ("[green]:heavy_check_mark:[/]", "✔"),
    ("[link=https://example.com]docs[/link]", "docs"),
    ("\\[green] kept", "[green] kept"),
]


class _TitledRenderer(BaseRenderer):
    rich_title = "shop[redis] :key: 00:ab:cd"


@app_group()
def app():
    """Markup."""


@app.command()
@argument("value")
def alone(value: str) -> Response:
    """Answer with a message and no row."""
    return Response(success=False, message=value, error_code=1)


@app.command()
@argument("value")
def rows(value: str) -> Response:
    """Answer with the value as item, message and title."""
    return Response.from_results([OperationResult.error(value, value)], message=value)


@app.command()
def titled() -> Response:
    """Answer with a renderer title that holds brackets."""
    return Response.from_results([OperationResult.ok("a")], renderer=_TitledRenderer())


class TestLiteralText:
    @pytest.mark.parametrize("value", LITERAL)
    @pytest.mark.parametrize("output_format", ["table", "text", "rich"])
    def test_message_is_written_as_it_is(self, output_format: str, value: str) -> None:
        result = invoke(app, ["-o", output_format, "alone", value])
        assert value in result.output

    @pytest.mark.parametrize("value", LITERAL)
    def test_table_writes_cells_and_title_as_they_are(self, value: str) -> None:
        result = invoke(app, ["rows", value])
        assert result.output.count(value) == 3

    @pytest.mark.parametrize("output_format", ["table", "rich"])
    def test_renderer_title_is_written_as_it_is(self, output_format: str) -> None:
        result = invoke(app, ["-o", output_format, "titled"])
        screen = " ".join(result.output.split())
        assert "shop[redis]" in screen
        assert "00:ab:cd" in screen
        assert "🔑" in screen

    def test_relation_cells_follow_the_same_rules(self) -> None:
        tags = [{"name": "[prod]"}, {"name": "[green]ok[/]"}]
        table = CliTable({"tags.name": CliTableColumn(header="Tags")}, [{"tags": tags}])
        console = Console(width=80, color_system=None)
        with console.capture() as output:
            console.print(table)
        assert "[prod],ok" in output.get()

    def test_text_override_returning_a_renderable_is_printed(self) -> None:
        class _Renderable(BaseRenderer):
            def text(self, response: Response):
                return Panel("from the override")

        ctx = BaseContext()
        ctx.output_format = "text"
        with ctx.console.capture() as output:
            ctx.print_result_based_on_format(
                Response(success=True, message="ignored", renderer=_Renderable())
            )
        assert "from the override" in output.get()


class TestStyledText:
    @pytest.mark.parametrize(("value", "shown"), STYLED)
    @pytest.mark.parametrize("output_format", ["table", "text", "rich"])
    def test_message_keeps_styles_and_emoji(
        self, output_format: str, value: str, shown: str
    ) -> None:
        result = invoke(app, ["-o", output_format, "alone", value])
        assert shown in result.output
        assert value not in result.output

    @pytest.mark.parametrize(("value", "shown"), STYLED)
    def test_table_cells_keep_styles_and_emoji(self, value: str, shown: str) -> None:
        result = invoke(app, ["rows", value])
        assert result.output.count(shown) == 3
        assert value not in result.output


class TestExceptionDisplay:
    @pytest.mark.parametrize("output_format", ["table", "rich"])
    def test_exception_message_is_written_as_it_is(
        self, output_format: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("COLUMNS", "200")
        ctx = BaseContext()
        ctx.output_format = output_format
        with ctx.console.capture() as output:
            try:
                raise ValueError("cannot read [/etc/app]")
            except ValueError as error:
                ctx.print_error_based_on_format(error)
        assert "cannot read [/etc/app]" in output.get()
