"""Unit tests for the tables module in the output package."""

import dataclasses
import datetime
import decimal
import enum
import inspect
import pathlib
import uuid
from typing import Any

import pytest
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

import pyclifer.core.output.tables as tables_module
from pyclifer import BaseModel
from pyclifer.core.output.tables import (
    CliTable,
    CliTableColumn,
    ExceptionTable,
    convert_bool_to_emoji,
)


class TestUtilityFunctions:
    """Test suite for utility functions in the tables module."""

    def test_is_bool_is_removed(self) -> None:
        """is_bool was dead code — it must not be exported from the module."""
        assert not hasattr(tables_module, "is_bool"), (
            "is_bool should have been removed; it is always shadowed by bool() cast"
        )

    def test_convert_bool_to_emoji_true(self) -> None:
        """Test that True is converted to a green checkmark emoji."""
        result = convert_bool_to_emoji(True)
        assert result == "[green]:heavy_check_mark:[/]"

    def test_convert_bool_to_emoji_false(self) -> None:
        """Test that False is converted to a red cross emoji."""
        result = convert_bool_to_emoji(False)
        assert result == "[red]:heavy_multiplication_x:[/]"

    def test_convert_bool_to_emoji_returns_str(self) -> None:
        """convert_bool_to_emoji always returns str, never the original object."""
        assert isinstance(convert_bool_to_emoji(True), str)
        assert isinstance(convert_bool_to_emoji(False), str)


class TestCliTableColumn:
    """Test suite for the CliTableColumn class."""

    def test_to_dict_includes_only_set_values(self) -> None:
        """Test that to_dict returns a dictionary without default or private values."""
        column = CliTableColumn(header="Username", justify="center", style="blue")
        col_dict = column.to_dict()

        assert "header" in col_dict
        assert col_dict["header"] == "Username"
        assert "justify" in col_dict
        assert col_dict["justify"] == "center"
        assert "style" in col_dict
        assert col_dict["style"] == "blue"

        assert "no_wrap" not in col_dict
        assert not any(key.startswith("_") for key in col_dict)


class TestCliTable:
    """Test suite for the CliTable class."""

    @pytest.fixture
    def sample_fields(self) -> dict:
        """Provide a sample dictionary of field definitions.

        Returns:
            dict: A dictionary mapping field keys to CliTableColumn instances.
        """
        return {
            "id": CliTableColumn(header="ID"),
            "name": CliTableColumn(header="Name"),
            "active": CliTableColumn(header="Active Status"),
            "roles.name": CliTableColumn(header="Roles"),
        }

    def test_table_method_is_removed(self) -> None:
        """table() method shadows the self.table attribute — it must not exist on the class."""
        assert not inspect.isfunction(CliTable.__dict__.get("table")), (
            "table() method should be removed; it is unreachable after __init__ sets self.table"
        )

    def test_initialization(self, sample_fields: dict) -> None:
        """Test that CliTable initializes correctly with given styles and columns."""
        rows = [{"id": 1, "name": "Alice", "active": True}]
        custom_style = {"border_style": "red"}

        cli_table = CliTable(fields=sample_fields, rows=rows, table_style=custom_style)

        assert isinstance(cli_table.table, Table)
        assert cli_table.table.border_style == "red"
        assert len(cli_table.table.columns) == 4
        assert len(cli_table.table.rows) == 1

    def test_rich_property_with_data(self, sample_fields: dict) -> None:
        """Test that __rich__ returns the table instance when rows are present."""
        rows = [{"id": 1, "name": "Alice"}]
        cli_table = CliTable(fields=sample_fields, rows=rows)

        assert cli_table.__rich__() is cli_table.table

    def test_rich_property_without_data(self, sample_fields: dict) -> None:
        """Test that __rich__ returns a placeholder string when no rows exist."""
        cli_table = CliTable(fields=sample_fields, rows=[])

        assert cli_table.__rich__() == "[i]No dataset available.[/i]"

    def test_rich_returns_the_empty_message_when_no_rows(self):
        """Test that __rich__ returns the given empty_message when no rows exist."""
        cli_table = CliTable({}, [], empty_message="Nothing here")
        assert cli_table.__rich__() == "Nothing here"

    def test_update_rows_with_none_is_noop(self, sample_fields: dict) -> None:
        """update_rows with rows=None skips row addition (127→exit)."""
        cli_table = CliTable(fields=sample_fields, rows=[])
        cli_table.update_rows(sample_fields, None)
        assert cli_table.table.row_count == 0

    def test_update_rows_with_single_dict(self, sample_fields: dict) -> None:
        """Test that update_rows correctly processes a single dictionary."""
        cli_table = CliTable(fields=sample_fields, rows=[])
        cli_table.update_rows(sample_fields, {"id": 2, "name": "Bob"})

        assert len(cli_table.table.rows) == 1

    def test_generate_columns_standard_fields(self, sample_fields: dict) -> None:
        """Test formatting of standard fields including booleans, integers, and strings."""
        cli_table = CliTable(fields=sample_fields, rows=[])
        row_data = {"id": 42, "name": "Charlie", "active": False}

        columns = cli_table._generate_columns(sample_fields, row_data)

        assert columns[0] == "42"
        assert columns[1] == "Charlie"
        assert columns[2] == "[red]:heavy_multiplication_x:[/]"
        assert columns[3] == "N/A"

    def test_generate_columns_dotted_relation(self, sample_fields: dict) -> None:
        """Test formatting of nested list fields using dotted notation."""
        cli_table = CliTable(fields=sample_fields, rows=[])
        row_data = {
            "id": 1,
            "name": "Diana",
            "roles": [{"name": "Admin"}, {"name": "User"}, {"other": "value"}],
        }

        columns = cli_table._generate_columns(sample_fields, row_data)

        assert columns[3] == "Admin,User,N/A"

    def test_rich_field_formatting(self, sample_fields: dict) -> None:
        """Test the __rich_field__ instance method for all supported data types."""
        t = CliTable(fields=sample_fields, rows=[])
        assert t.__rich_field__(True) == "[green]:heavy_check_mark:[/]"
        assert t.__rich_field__(False) == "[red]:heavy_multiplication_x:[/]"
        assert t.__rich_field__(123) == "123"
        assert t.__rich_field__(None) == "N/A"
        assert t.__rich_field__("Plain String") == "Plain String"
        assert t.__rich_field__(datetime.datetime(2024, 6, 1, 14, 30)) == "2024-06-01 14:30"
        assert t.__rich_field__(datetime.date(2024, 6, 1)) == "2024-06-01"

    def test_rich_field_custom_formats(self, sample_fields: dict) -> None:
        """Test that datetime_format and date_format are honoured."""
        t = CliTable(
            fields=sample_fields,
            rows=[],
            datetime_format="%d/%m/%Y %H:%M",
            date_format="%d/%m/%Y",
        )
        assert t.__rich_field__(datetime.datetime(2024, 6, 1, 14, 30)) == "01/06/2024 14:30"
        assert t.__rich_field__(datetime.date(2024, 6, 1)) == "01/06/2024"

    def test_row_style_applied_to_row(self) -> None:
        """Test that row_styles list applies Rich style strings per row."""
        table = CliTable(
            fields={"name": CliTableColumn(header="Name")},
            rows=[{"name": "ok"}, {"name": "err"}],
            row_styles=[None, "red"],
        )
        assert table.table.rows[0].style is None
        assert table.table.rows[1].style == "red"

    def test_table_style_applies_to_its_own_table_only(self) -> None:
        """A style given to one table must not show on the tables built after it."""
        fields = {"name": CliTableColumn(header="Name")}
        styled = CliTable(fields=fields, rows=[], table_style={"title": "Users"})

        following = CliTable(fields=fields, rows=[])

        assert styled.table.title == "Users"
        assert following.table.title is None

    def test_row_styles_length_mismatch_raises(self) -> None:
        """Test that mismatched row_styles length raises ValueError."""
        with pytest.raises(ValueError, match="row_styles length"):
            CliTable(
                fields={"name": CliTableColumn(header="Name")},
                rows=[{"name": "a"}, {"name": "b"}],
                row_styles=["red"],
            )


class TestExceptionTable:
    """Test suite for the ExceptionTable class."""

    def test_initialization_with_error_data(self) -> None:
        """Test that ExceptionTable initializes correctly with exception info."""
        error_data = {
            "error_code": "ConnectionError",
            "message": "Failed to connect to the server",
            "data": "Traceback details...",
        }

        exception_table = ExceptionTable(columns=error_data)

        assert isinstance(exception_table.table, Table)
        assert exception_table.table.border_style == "bright_red"

        columns = exception_table.table.columns
        assert len(columns) == 3
        assert columns[0].header == "Error"
        assert columns[1].header == "Message"
        assert columns[2].header == "Traceback"

        assert len(exception_table.table.rows) == 1

    def test_exception_table_handles_missing_fields(self) -> None:
        """Test ExceptionTable behavior when some fields are missing."""
        error_data = {
            "error_code": "ValueError",
        }

        exception_table = ExceptionTable(columns=error_data)

        assert len(exception_table.table.rows) == 1

        columns = exception_table._generate_columns(exception_table.fields, error_data)
        assert columns[0] == "ValueError"
        assert columns[1] == "N/A"
        assert columns[2] == "N/A"


class Color(enum.Enum):
    """A plain enum, which Rich cannot display."""

    RED = "r"


class Serializable:
    """An object that says what it serializes to."""

    def to_dict(self) -> dict:
        """Return the content of the object."""
        return {"id": 1}


class Named:
    """An object that says how it reads."""

    def __str__(self) -> str:
        """Return the readable form."""
        return "Named(a)"


class Plain:
    """An ordinary object, without a __str__ of its own."""


def screen(table: CliTable) -> str:
    """Return what the console shows for a table, without colours."""
    console = Console(width=300, color_system=None, force_terminal=False)
    with console.capture() as capture:
        console.print(table)
    return capture.get()


def cell(value: Any, field: str = "v", table_class: type[CliTable] = CliTable) -> str:
    """Return the text of the only cell of a one-column table holding value."""
    row = {field: value} if "." not in field else {field.split(".")[0]: value}
    shown = screen(table_class({field: CliTableColumn(header="H")}, [row]))
    return shown.splitlines()[3].strip("│").strip()


def _circular_list() -> list:
    """Return a list that holds itself, which JSON cannot write."""
    values: list = []
    values.append(values)
    return values


class TestCellValues:
    """Every value has a representation in a cell."""

    @pytest.mark.parametrize(
        ("value", "shown"),
        [
            (1.5, "1.5"),
            (float("nan"), "nan"),
            (decimal.Decimal("1.10"), "1.10"),
            (uuid.UUID(int=1), "00000000-0000-0000-0000-000000000001"),
            (pathlib.PurePosixPath("/a"), "/a"),
            (b"ab", "b'ab'"),
            ({1}, "{1}"),
            ({"a": 1}, '{"a": 1}'),
            ({}, "{}"),
            (["é", "b"], '["é", "b"]'),
            ([], "[]"),
            ((1, 2), "[1, 2]"),
            (Color.RED, "r"),
            ([Color.RED, None, True], '["r", null, true]'),
            (Serializable(), '{"id": 1}'),
            ([Serializable()], '[{"id": 1}]'),
            (Named(), "Named(a)"),
            ([Named()], '["Named(a)"]'),
            ([datetime.date(2024, 6, 1)], '["2024-06-01"]'),
            ({(1, 2): 3}, "{(1, 2): 3}"),
            (_circular_list(), "[[...]]"),
        ],
    )
    def test_value_rich_cannot_display(self, value: Any, shown: str) -> None:
        assert cell(value) == shown

    @pytest.mark.parametrize(
        ("value", "shown"),
        [
            ([True, False], "[true, false]"),
            ([None], "[null]"),
            ({"mac": "aa:ab:cd"}, '{"mac": "aa:ab:cd"}'),
        ],
    )
    def test_content_is_not_read_as_markup_or_emoji(self, value: Any, shown: str) -> None:
        assert cell(value) == shown

    @pytest.mark.parametrize("value", [Plain(), [Plain()], {"plain": Plain()}])
    def test_ordinary_object_is_written_with_str(self, value: Any) -> None:
        assert "Plain object at" in cell(value)

    @pytest.mark.parametrize(("value", "shown"), [(Text("[x]"), "[x]"), ("[b]bold[/b]", "bold")])
    def test_what_rich_displays_is_left_to_rich(self, value: Any, shown: str) -> None:
        assert cell(value) == shown

    def test_rich_renderable_is_rendered(self) -> None:
        table = CliTable({"v": CliTableColumn(header="H")}, [{"v": Panel("inside")}])

        assert "inside" in screen(table)

    @pytest.mark.parametrize(
        ("items", "shown"),
        [
            ([{"t": 1.5}, {"t": 2.5}], "1.5,2.5"),
            ([{"t": [1]}, {"t": "b"}], "[1],b"),
            ([{"t": Text("[x]")}, {"t": "[b]y[/b]"}], "[x],y"),
        ],
    )
    def test_values_of_a_relation(self, items: list[dict], shown: str) -> None:
        assert cell(items, field="r.t") == shown

    def test_subclass_still_receives_the_value_to_format(self) -> None:
        class Money(CliTable):
            """A table that writes floats as amounts."""

            def __rich_field__(self, field: Any) -> str | Any:
                """Format floats, leave the rest to CliTable."""
                value = super().__rich_field__(field)
                return f"{value:.2f} EUR" if isinstance(value, float) else value

        assert cell(1.5, table_class=Money) == "1.50 EUR"
        assert cell([{"t": 1.5}], field="r.t", table_class=Money) == "1.50 EUR"
        assert cell({"a": 1}, table_class=Money) == '{"a": 1}'


@dataclasses.dataclass
class _Owner:
    name: str


class _Role(BaseModel):
    name: str


class TestRelationColumns:
    """A relation.field column reads field in the relation, whatever holds it."""

    @pytest.mark.parametrize(
        ("value", "shown"),
        [
            ({"name": "bob"}, "bob"),
            (_Owner("bob"), "bob"),
            (_Role(name="bob"), "bob"),
            ([_Role(name="a"), _Role(name="b")], "a,b"),
            ([_Owner("a"), _Owner("b")], "a,b"),
            (({"name": "a"}, None), "a,N/A"),
        ],
    )
    def test_relation_shapes(self, value: Any, shown: str) -> None:
        assert cell(value, field="r.name") == shown

    def test_every_dot_goes_one_level_down(self) -> None:
        value = [{"b": [{"c": 1}, {"c": 2}]}, {"b": {"c": 3}}]

        assert cell(value, field="a.b.c") == "1,2,3"

    @pytest.mark.parametrize(
        ("row", "shown"),
        [({}, "N/A"), ({"r": None}, "N/A"), ({"r": []}, "")],
    )
    def test_missing_and_empty_relation(self, row: dict, shown: str) -> None:
        table = CliTable({"r.name": CliTableColumn(header="H")}, [])

        cells = table._generate_columns({"r.name": None}, row)

        assert str(cells[0]) == shown

    def test_the_exact_key_comes_first(self) -> None:
        table = CliTable(
            {"app.version": CliTableColumn(header="H")},
            [{"app.version": "1.0", "app": {"version": "2.0"}}],
        )

        assert "1.0" in screen(table)

    @pytest.mark.parametrize("value", [["admin"], "admin", 3])
    def test_unreadable_relation_names_the_expected_shape(self, value: Any) -> None:
        with pytest.raises(ValueError, match="'r.name' reads 'name' in a dict, a model"):
            cell(value, field="r.name")
