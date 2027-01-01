"""What an application answers according to the rows it puts in data['results']."""

import datetime
from dataclasses import dataclass
from typing import Any

import pytest
import yaml

from pyclifer import (
    BaseRenderer,
    OperationResult,
    Response,
    app_group,
    output_filter_option,
)
from pyclifer.testing import CliResult, invoke

DICT_ROWS = [{"id": 1, "name": "Alice"}, {"id": 2, "name": "Bob", "team": "ops"}]


class Columns(BaseRenderer):
    """Renderer that declares table columns only."""

    columns = ["name"]


class Fields(BaseRenderer):
    """Renderer that declares serialized fields."""

    fields = ["name"]


class AttributeColumns(BaseRenderer):
    """Renderer whose columns are named like attributes of OperationResult."""

    columns = ["name", "success", "error"]


class Detail(BaseRenderer):
    """Renderer that shows its first result."""

    def rich(self, response: Response, console: Any) -> None:
        """Print the name of the first result."""
        result = self._first_result(response, console)
        if result:
            console.print(f"first is {result.data['name']}")


@dataclass
class OwnResult:
    """A result class of an application, unrelated to OperationResult."""

    item: str = "own"
    success: bool = True
    data: Any = None
    message: str = ""
    error_code: int = 0


@pytest.fixture(autouse=True)
def wide_terminal(monkeypatch):
    """Keep Rich from wrapping the messages the tests look for."""
    monkeypatch.setenv("COLUMNS", "300")


def answer(build: Any, *args: str) -> CliResult:
    """Run a command that returns what build() returns, in the requested format."""

    @app_group(handle_response=True)
    def cli():
        """Application."""

    @cli.command()
    def run():
        """Answer."""
        return build()

    return invoke(cli, [*args, "run"])


def rows(results: Any, renderer: type[BaseRenderer] | None = None) -> Any:
    """A Response builder holding results, with an optional renderer."""
    return lambda: Response(
        success=True,
        message="ok",
        data={"results": results},
        renderer=renderer() if renderer else None,
    )


class TestDictRows:
    """A dict is accepted as a row."""

    def test_table_without_renderer_has_one_column_per_key(self):
        result = answer(rows(DICT_ROWS))

        assert result.exit_code == 0, result.stderr
        for text in ("Id", "Name", "Team", "Alice", "Bob", "ops", "N/A"):
            assert text in result.output
        header = next(line for line in result.output.splitlines() if "Name" in line)
        assert header.index("Id") < header.index("Name") < header.index("Team")

    def test_keys_that_are_not_column_names_are_shown(self):
        result = answer(rows([{"user.name": "Alice", "a.b.c": "deep", 7: "seven"}]))

        assert result.exit_code == 0, result.stderr
        for text in ("Alice", "deep", "seven"):
            assert text in result.output

    def test_declared_columns_are_followed(self):
        result = answer(rows(DICT_ROWS, Columns))

        assert result.exit_code == 0, result.stderr
        assert "Alice" in result.output
        assert "Team" not in result.output

    def test_column_missing_from_a_row_is_not_read_from_the_result_class(self):
        result = answer(rows([{"name": "Alice"}], AttributeColumns))

        assert result.exit_code == 0, result.stderr
        assert result.output.count("N/A") == 2

    def test_json_without_renderer_keeps_the_rows_as_written(self):
        result = answer(rows(DICT_ROWS), "-o", "json")

        assert result.json["data"]["results"] == DICT_ROWS

    @pytest.mark.parametrize("output_format", ["json", "raw"])
    def test_fields_filter_the_row_and_add_no_status(self, output_format):
        result = answer(rows(DICT_ROWS, Fields), "-o", output_format)

        assert result.exit_code == 0, result.stderr
        assert result.json["data"]["results"] == [{"name": "Alice"}, {"name": "Bob"}]

    def test_fields_keep_the_item_key_of_a_row(self):
        class ItemFields(BaseRenderer):
            fields = ["item"]

        result = answer(rows([{"item": "disk"}], ItemFields), "-o", "json")

        assert result.json["data"]["results"] == [{"item": "disk"}]

    def test_first_result_helper_reads_a_dict_row(self):
        result = answer(rows(DICT_ROWS, Detail), "-o", "rich")

        assert result.exit_code == 0, result.stderr
        assert "first is Alice" in result.output

    def test_dict_and_operation_result_rows_can_be_mixed(self):
        mixed = [OperationResult.ok("a", data={"name": "Carol"}), {"name": "Dan"}]

        result = answer(rows(mixed))

        assert result.exit_code == 0, result.stderr
        assert "Carol" in result.output
        assert "Dan" in result.output

    def test_a_result_class_of_the_application_is_still_read_as_a_result(self):
        result = answer(rows([OwnResult(data={"name": "Erin"})], Columns))

        assert result.exit_code == 0, result.stderr
        assert "Erin" in result.output


class TestRowsOfAnotherShape:
    """What cannot be read as rows is refused with the expected shape."""

    @pytest.mark.parametrize(
        ("results", "received"),
        [
            (["a"], "got str at index 0"),
            ([{"name": "a"}, 3], "got int at index 1"),
            ([None], "got NoneType at index 0"),
        ],
    )
    def test_row_of_another_type(self, results, received):
        result = answer(rows(results, Fields), "-o", "json")

        assert result.exit_code == 1
        assert result.json["message"] == (
            f"Response.data['results'] must hold OperationResult objects or dicts, {received}."
        )

    @pytest.mark.parametrize(
        ("results", "received"),
        [(None, "NoneType"), ({"id": 1}, "dict"), ("abc", "str")],
    )
    def test_results_that_are_not_a_list(self, results, received):
        result = answer(rows(results, Fields), "-o", "json")

        assert result.exit_code == 1
        assert result.json["message"] == (
            "Response.data['results'] must be a list or tuple of OperationResult objects or dicts, "
            f"got {received}."
        )

    def test_table_logs_the_same_message(self):
        result = answer(rows(["a"]))

        assert result.exit_code == 1
        assert "must hold OperationResult objects or dicts" in result.stderr

    def test_from_results_refuses_dicts(self):
        result = answer(lambda: Response.from_results(DICT_ROWS), "-o", "json")

        assert result.exit_code == 1
        assert result.json["message"] == (
            "Response.from_results() takes OperationResult objects, got dict at index 0. "
            "Pass plain dicts to Response(data={'results': [...]})."
        )

    @pytest.mark.parametrize("output_format", ["json", "rich"])
    def test_from_stream_refuses_dicts(self, output_format):
        result = answer(
            lambda: Response.from_stream(iter(DICT_ROWS), renderer=BaseRenderer()),
            "-o",
            output_format,
        )

        assert result.exit_code == 1
        assert "Response.from_stream() takes OperationResult objects, got dict" in result.stderr


class TestValuesInCells:
    """The default format shows any value a result holds."""

    @pytest.mark.parametrize(
        ("value", "shown"),
        [(1.5, "1.5"), ({"a": 1}, '{"a": 1}'), (["x", "y"], '["x", "y"]')],
    )
    def test_table_shows_the_value(self, value: Any, shown: str):
        results = [OperationResult.ok("a", data={"name": value})]

        result = answer(rows(results, Columns))

        assert result.exit_code == 0, result.stderr
        assert shown in result.output


def filtered(build: Any, output_format: str, path: str) -> CliResult:
    """Run a command that returns what build() returns, with an output filter."""

    @app_group(handle_response=True)
    def cli():
        """Application."""

    @cli.command()
    @output_filter_option()
    def run():
        """Answer."""
        return build()

    return invoke(cli, ["-o", output_format, "run", "-f", path])


DUE = datetime.datetime(2027, 1, 2, 10, 0)


def results_of(renderer: type[BaseRenderer] | None = None) -> Any:
    """A Response builder holding one OperationResult, with an optional renderer."""

    def build() -> Response:
        row = OperationResult.ok("write-doc", data={"id": 7, "due": DUE})
        return Response.from_results([row], renderer=renderer() if renderer else None)

    return build


class TestOutputFilterOnResultRows:
    """The output filter reaches what the JSON output shows of a row."""

    @pytest.mark.parametrize("renderer", [None, Columns])
    @pytest.mark.parametrize("output_format", ["raw", "json", "yaml"])
    def test_path_goes_into_a_row(self, output_format: str, renderer: Any):
        result = filtered(results_of(renderer), output_format, "results.0.data.id")

        assert result.exit_code == 0, result.output
        assert result.output.split()[0] == "7"

    def test_path_goes_into_a_tuple_of_rows(self):
        result = filtered(rows((OperationResult.ok("a"),)), "raw", "results.0.item")

        assert result.exit_code == 0, result.output
        assert result.output == "a\n"

    def test_unknown_key_of_a_row_is_still_refused(self):
        result = filtered(results_of(), "raw", "results.0.nope")

        assert result.exit_code == 2
        assert "filter path 'results.0.nope' not found" in result.output

    def test_extracted_date_is_written_as_in_the_full_yaml(self):
        result = filtered(results_of(), "yaml", "results.0.data.due")

        assert result.exit_code == 0, result.output
        assert result.output.splitlines()[0] == "2027-01-02 10:00:00"


ARTICLES = [{"id": 1, "title": "Hello pyclifer", "author": "Alice"}]


class TestOutputFilterError:
    """A path that leads nowhere is answered with the keys that could have followed."""

    @pytest.mark.parametrize("output_format", ["raw", "json", "yaml"])
    def test_answer_is_the_documented_one(self, output_format: str):
        result = filtered(rows(ARTICLES), output_format, "results.0.nonexistent")

        assert result.exit_code == 2
        assert yaml.safe_load(result.output) == {
            "success": False,
            "message": "filter path 'results.0.nonexistent' not found in response.",
            "error_code": 2,
            "data": {
                "results": [
                    {
                        "available_keys": ["author", "id", "title"],
                        "item": "output-filter",
                        "success": False,
                        "error_code": 2,
                    }
                ],
                "error_type": "usage_error",
            },
        }

    @pytest.mark.parametrize(
        ("build", "path", "keys"),
        [
            (rows(ARTICLES), "titel", ["results"]),
            (rows(ARTICLES), "results.0.title.size", []),
            (rows(ARTICLES), "results.9.title", []),
            (rows(ARTICLES), "message.size", []),
            (rows([{7: "seven", "name": "x"}]), "results.0.nope", ["7", "name"]),
            (results_of(), "results.0.nope", ["data", "error_code", "item", "message", "success"]),
            (results_of(), "results.0.data.nope", ["due", "id"]),
        ],
    )
    def test_keys_are_those_of_the_last_valid_node(self, build: Any, path: str, keys: list):
        result = filtered(build, "raw", path)

        assert result.exit_code == 2, result.output
        assert result.json["data"]["results"][0]["available_keys"] == keys
