"""Utility functions and classes for creating and formatting rich tables."""

import dataclasses
import datetime
import enum
import json
from operator import attrgetter
from typing import Any

from rich import box
from rich.protocol import is_renderable
from rich.table import Column, Table
from rich.text import Text

from .markup import to_renderable


def convert_bool_to_emoji(value: object) -> str:
    """Convert a value to an emoji checkmark or cross.

    Args:
        value: The value to convert.

    Returns:
        Green checkmark for truthy values, red cross for falsy values.
    """
    return "[green]:heavy_check_mark:[/]" if value else "[red]:heavy_multiplication_x:[/]"


def _json_value(value: object) -> object:
    """Give what to write for a value JSON cannot write by itself."""
    if callable(getattr(value, "to_dict", None)):
        return value.to_dict()
    if isinstance(value, enum.Enum):
        return value.value
    return str(value)


def _join_cells(cells: list) -> str | Text:
    """Join the cells of a relation with commas."""
    if all(isinstance(c, str) for c in cells):
        return ",".join(cells)
    return Text(",").join(c if isinstance(c, Text) else Text.from_markup(c) for c in cells)


def _read(value: Any, name: str, column: str) -> Any:
    """Read name in a dict, a model or a dataclass met on the path of a relation column."""
    if callable(getattr(value, "to_dict", None)):
        value = value.to_dict()
    if isinstance(value, dict):
        return value.get(name)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return getattr(value, name, None)
    raise ValueError(
        f"Column '{column}' reads '{name}' in a dict, a model, a dataclass or a list of them, "
        f"got {type(value).__name__}."
    )


def _follow(value: Any, names: list[str], column: str) -> list:
    """Give what the names of a relation column reach, through each item of a list on the way."""
    if not names or value is None:
        return [value]
    if isinstance(value, (list, tuple)):
        return [reached for item in value for reached in _follow(item, names, column)]
    return _follow(_read(value, names[0], column), names[1:], column)


class CliTableColumn(Column):
    """Column definition for CLI tables with serialization support."""

    def to_dict(self) -> dict:
        """Convert the column object to a dictionary.

        Returns a dictionary of all non-private fields and their values,
        excluding fields that have default values.

        Returns:
            Dictionary representation of the column.
        """
        return dict(
            (f.name, attrgetter(f.name)(self))
            for f in dataclasses.fields(self)  # type: ignore
            if attrgetter(f.name)(self) != f.default and not f.name.startswith("_")
        )


class CliTable:
    """Create and manage tables for CLI output with custom styling.

    This class wraps the Rich library's Table to provide convenient methods
    for adding columns and rows with automatic formatting.
    """

    table_style = {
        "show_lines": True,
        "row_styles": ["none", "dim"],
        "border_style": "bright_blue",
        "header_style": "bold blue",
        "box": box.ROUNDED,
    }

    def __init__(
        self,
        fields: dict,
        rows: list | dict,
        table_style: dict | None = None,
        datetime_format: str = "%Y-%m-%d %H:%M",
        date_format: str = "%Y-%m-%d",
        row_styles: list[str | None] | None = None,
        empty_message: str | Text | None = None,
    ):
        """Initialize the CLI table with columns and rows.

        Args:
            fields: Dictionary of field names to CliTableColumn objects.
            rows: Single dictionary or list of dictionaries representing rows.
            table_style: Optional dictionary to override default table styling.
            datetime_format: strftime format string for datetime values.
            date_format: strftime format string for date values.
            row_styles: Optional per-row Rich style strings, parallel to rows.
            empty_message: Shown in place of a table without rows.
        """
        self.empty_message = empty_message or "[i]No dataset available.[/i]"
        if isinstance(table_style, dict):
            self.table_style = self.table_style | table_style
        self.datetime_format = datetime_format
        self.date_format = date_format
        # noinspection PyArgumentList
        self.table = Table(**self.table_style)
        self.update_columns(fields)
        self.update_rows(fields, rows, row_styles)

    def __rich__(self) -> Table | str | Text:
        """Return the table for rich rendering.

        Returns:
            The rich Table object or a message if no data exists.
        """
        return self.table if self.table.row_count != 0 else self.empty_message

    def update_columns(self, fields: dict) -> None:
        """Add columns to the table from field definitions.

        Args:
            fields: Dictionary of field names to CliTableColumn objects.
        """
        for field in fields.values():
            self.table.add_column(**field.to_dict())

    def update_rows(
        self,
        fields: dict,
        rows: list | dict,
        row_styles: list[str | None] | None = None,
    ) -> None:
        """Add rows to the table.

        Accepts either a single dictionary or list of dictionaries representing
        rows. Each row is processed to extract values matching field definitions.

        Args:
            fields: Dictionary of field names to column definitions.
            rows: Single dictionary or list of dictionaries for rows.
            row_styles: Optional per-row Rich style strings, parallel to rows.

        Raises:
            ValueError: When row_styles length does not match rows length.
        """
        if rows is not None:
            if isinstance(rows, dict):
                rows = [rows]
            if row_styles is not None and len(row_styles) != len(rows):
                raise ValueError(
                    f"row_styles length ({len(row_styles)}) must match rows length ({len(rows)})"
                )
            for i, row in enumerate(rows):
                columns = self._generate_columns(fields, row)
                style = row_styles[i] if row_styles is not None else None
                self.table.add_row(*columns, style=style)

    def _generate_columns(self, fields: dict, row: dict) -> list:
        """Generate column values from a row and field definition.

        A key of the row named as the column is shown as it is. Otherwise a dotted name, such
        as "relation.target", reads target in the relation: in each item when it is a list,
        whose values are joined with commas.

        Args:
            fields: Dictionary of field names to column definitions.
            row: Dictionary representing a single row of data.

        Returns:
            list: List of formatted column values for the row.

        Raises:
            ValueError: When a relation holds something target cannot be read in.
        """
        columns = []
        for field in fields:
            if field in row or "." not in field:
                columns.append(self._cell(row.get(field)))
                continue
            cells = [self._cell(value) for value in _follow(row, field.split("."), field)]
            columns.append(cells[0] if len(cells) == 1 else _join_cells(cells))
        return columns

    def _cell(self, value: Any) -> Any:
        """Format a value, then write as text what Rich cannot display."""
        # Applied to what __rich_field__ returns, so that a subclass overriding it still
        # receives the values it formats itself.
        formatted = self.__rich_field__(value)
        if formatted is value and isinstance(value, str):
            # A value of the application, not markup written by __rich_field__.
            return to_renderable(value)
        if is_renderable(formatted):
            return formatted
        try:
            if not isinstance(formatted, (dict, list, tuple)):
                formatted = _json_value(formatted)
            if not isinstance(formatted, str):
                formatted = json.dumps(formatted, default=_json_value, ensure_ascii=False)
        except (TypeError, ValueError, RecursionError):
            # TypeError: a key JSON cannot write. ValueError and RecursionError: a value that
            # holds itself, or is nested too deeply.
            formatted = str(value)
        # A Text is not read as markup nor emoji codes, which would lose parts of the content.
        return Text(formatted)

    def __rich_field__(self, field: Any) -> str | Any:
        """Format a field value for rich table output.

        Converts booleans to emoji representations, integers to strings,
        and None values to "N/A". Formats datetime and date values using
        the instance's datetime_format and date_format strings.

        Args:
            field: The field value to format.

        Returns:
            Formatted value suitable for table display.
        """
        if isinstance(field, bool):
            return convert_bool_to_emoji(field)
        if isinstance(field, int):
            return str(field)
        if field is None:
            return "N/A"
        if isinstance(field, datetime.datetime):
            return field.strftime(self.datetime_format)
        if isinstance(field, datetime.date):
            return field.strftime(self.date_format)
        return field


class ExceptionTable(CliTable):
    """Specialized table for displaying exception information.

    Displays error code, message, and traceback with red styling for
    exception visualization.
    """

    table_style = {
        "row_styles": ["none", "dim"],
        "border_style": "bright_red",
        "header_style": "bold red",
        "box": box.SQUARE_DOUBLE_HEAD,
    }

    fields = {
        "error_code": CliTableColumn(header="Error"),
        "message": CliTableColumn(header="Message"),
        "data": CliTableColumn(header="Traceback", justify="full"),
    }

    def __init__(self, columns: dict):
        """Initialize the exception table with error data.

        Args:
            columns: Dictionary containing error_code, message, and data keys.
        """
        super().__init__(fields=self.fields, rows=columns, table_style=self.table_style)
