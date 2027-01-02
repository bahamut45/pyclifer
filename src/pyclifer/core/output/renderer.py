"""Renderer protocol and base class for all pyclifer output formats."""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Any, ClassVar, Protocol

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from .markup import to_printable, to_renderable
from .responses import OperationResult, is_operation_result

if TYPE_CHECKING:
    from pyclifer.core.models import BaseModel

    from .responses import Response
    from .tables import CliTable, CliTableColumn


class ResponseRenderer(Protocol):  # pragma: no cover
    """Protocol for renderer implementations.

    Renderers are the single source of truth for all output formats of a command.
    Implement this Protocol directly only when inheriting BaseRenderer is not
    appropriate. All methods called by the framework must be present.
    """

    def serialize(self, response: Response) -> dict:
        """Return a JSON-serializable dict for the response."""
        ...

    def table(self, response: Response) -> CliTable:
        """Build a CliTable from the response results."""
        ...

    def text(self, response: Response) -> str:
        """Return the response message as plain text."""
        ...

    def raw(self, response: Response) -> dict:
        """Return a serialized dict for machine-readable output."""
        ...

    def rich(self, response: Response, console: Console) -> None:
        """Print a static Rich display (panels, markdown, tables) to the console."""
        ...

    def rich_setup(self) -> Any:
        """Return the initial Rich renderable for the Live context."""
        ...

    def rich_on_item(self, result: OperationResult, all_so_far: list) -> None:
        """Update the Live renderable after each streamed item."""
        ...

    def rich_summary(self, response: Response, console: Console) -> None:
        """Print a summary after the Live context closes."""
        ...

    def get_success_message(self, results: list) -> str:
        """Return the success message for a completed batch."""
        ...

    def get_failure_message(self, results: list) -> str:
        """Return the failure message for a partially or fully failed batch."""
        ...


# Columns of a table nobody declared columns for: what every OperationResult carries.
_OUTCOME_COLUMNS = ["item", "success", "message"]


def _message_panel(message: str, console: Console, title: str) -> Panel:
    """Build the panel of a message, highlighted as Rich highlights a printed string."""
    body = to_printable(message, console)
    return Panel(body, title=to_renderable(title) if title else None)


def _title(title: str) -> Any:
    """Give the title of a table, keeping the style of a title passed as a str."""
    shown = to_renderable(title)
    if not isinstance(shown, str):
        shown.style = "table.title"
    return shown


def _payload(data: Any) -> Any:
    """Give the data of a result as a dict when it is a model or a dataclass."""
    if callable(getattr(data, "to_dict", None)):
        return data.to_dict()
    if dataclasses.is_dataclass(data) and not isinstance(data, type):
        # Not asdict(): it copies every value, and some cannot be copied.
        return {f.name: getattr(data, f.name) for f in dataclasses.fields(data)}
    return data


class _DictRow(OperationResult):
    """A plain dict row of data["results"], read as a result that carries no status."""


class BaseRenderer:
    """Declarative base class for pyclifer output renderers.

    Subclass and declare class attributes to control every output format.
    Override individual hooks for custom behavior. Override the full method
    only as a last resort.

    Class attributes:
        fields: Field names included in JSON/YAML serialization. Empty means
            all fields via the standard Response.to_json() fallback.
        columns: Column names for table output. Falls back to fields when empty. With
            neither, a table of dict rows has one column per key, and a table of results has
            the model_class fields, or item, success and message.
        rich_title: Panel title used by the default rich() and table() display.
        success_message: Static success message returned by get_success_message().
        failure_message: Static failure message returned by get_failure_message().
        datetime_format: strftime format for datetime values in table output.
        date_format: strftime format for date values in table output.

    Implementation note — class-level lists: fields and columns are ClassVar.
    Subclasses override them as plain class attributes (never mutated at runtime).
    get_fields() and get_columns() always return a copy, so callers cannot
    accidentally mutate the class-level list.
    """

    fields: ClassVar[list[str]] = []
    columns: ClassVar[list[str]] = []
    rich_title: ClassVar[str] = ""
    success_message: ClassVar[str] = ""
    failure_message: ClassVar[str] = ""
    model_class: ClassVar[type[BaseModel] | None] = None
    datetime_format: ClassVar[str] = "%Y-%m-%d %H:%M"
    date_format: ClassVar[str] = "%Y-%m-%d"
    include_row_meta: ClassVar[bool] = True

    def get_fields(self) -> list[str]:
        """Return the effective field list.

        Resolution order: explicit fields declaration, then model_class.field_names(),
        then empty list.

        Returns:
            Field name strings in declaration order.

        Raises:
            ValueError: When model_class is needed and has no field_names() method.
        """
        if self.fields:
            return list(self.fields)
        if self.model_class is None:
            return []
        field_names = getattr(self.model_class, "field_names", None)
        if not callable(field_names):
            raise ValueError(
                f"{type(self).__name__}.model_class must be a subclass of pyclifer.BaseModel, "
                f"got {getattr(self.model_class, '__name__', self.model_class)}."
            )
        return field_names()

    def get_columns(self) -> list[str]:
        """Return a copy of the declared columns list, falling back to fields."""
        return list(self.columns) or list(self.fields)

    def _result_to_row(self, result: OperationResult, columns: list[str]) -> dict:
        """Extract a row dict from an OperationResult for the given column names.

        Checks result.data first (domain payload), then falls back to top-level
        OperationResult attributes (item, success, message, error_code).
        A model is read through to_dict() and a dataclass through its fields.
        A plain dict row has no attributes to fall back to.
        For a relation column such as "roles.name", the row holds "roles" for CliTable to read.

        Args:
            result: The operation result to extract data from.
            columns: Column names to extract.

        Returns:
            Dict mapping each column name to its value.
        """
        data = _payload(result.data)
        row = {}
        for col in columns:
            relation = col.split(".")[0] if isinstance(col, str) else col
            if isinstance(data, dict) and col in data:
                row[col] = data[col]
            elif isinstance(data, dict) and relation in data:
                row[relation] = data[relation]
            elif isinstance(result, _DictRow) or not isinstance(col, str):
                row[col] = None
            else:
                row[col] = getattr(result, col, None)
        return row

    def _serialize_result(self, r: OperationResult, fields: list[str]) -> dict:
        """Serialize one OperationResult into a row dict.

        Always includes item, and success/error_code when include_row_meta is True.
        For failed results, model fields are set to None; data extraction is skipped.
        A plain dict row only carries the fields: it has no item or status to add.

        Args:
            r: The operation result to serialize.
            fields: The field names to include (from get_fields()).

        Returns:
            Dict representing one row in the serialized output.
        """
        if isinstance(r, _DictRow):
            return {f: r.data.get(f) for f in fields}
        if r.success:
            data = _payload(r.data)
            row = {
                f: data.get(f) if isinstance(data, dict) and f in data else getattr(r, f, None)
                for f in fields
            }
        else:
            row = {f: None for f in fields}

        row["item"] = r.item
        if self.include_row_meta:
            row["success"] = r.success
            row["error_code"] = r.error_code
        return row

    def serialize(self, response: Response) -> dict:
        """Return a JSON-serializable dict filtered to self.fields.

        When fields are empty, delegates to response.to_json() for full
        serialization with standard exclusions. Each row always carries item,
        and success/error_code when include_row_meta is True.

        Args:
            response: The command response to serialize.

        Returns:
            Dict suitable for JSON/YAML output.
        """
        fields = self.get_fields()
        if not fields:
            return response.to_json()

        results = self._results_of(response)
        serialized = [self._serialize_result(r, fields) for r in results]
        return {
            "success": response.success,
            "message": response.message,
            "error_code": response.error_code,
            "data": {"results": serialized},
        }

    def _row_style(self, result: OperationResult) -> str | None:
        """Return a Rich style string for a table row, or None for the default style.

        Override to customize row styles. The default marks failed rows red.

        Args:
            result: The OperationResult for the row.

        Returns:
            A Rich style string or None.
        """
        return "red" if not result.success else None

    def table(self, response: Response) -> CliTable:
        """Build a CliTable from response.data["results"] using self.columns.

        Without declared columns, the columns are the keys of the dict rows, in order of
        appearance. For OperationResult rows, they are the model_class fields when every row
        succeeded and carries data, else item, success and message.

        A response without results, or a failed one with no row, shows its message.

        Args:
            response: The command response carrying the result list.

        Returns:
            A CliTable instance ready for console.print().
        """
        # Lazy import — renderer.py and tables.py are in the same package;
        # importing at module level would create a circular dependency via
        # responses.py (which imports BaseRenderer for its renderer field).
        from .tables import CliTable, CliTableColumn  # noqa: PLC0415

        results = self._results_of(response)
        declared = self.get_columns()
        dict_rows = any(isinstance(r, _DictRow) for r in results)
        inferred = not declared and not dict_rows
        cols = declared or list(
            dict.fromkeys(key for r in results if isinstance(r, _DictRow) for key in r.data)
        )
        if inferred and all(r.success and r.data is not None for r in results):
            cols = self.get_fields()
        if inferred and results and not cols:
            cols = _OUTCOME_COLUMNS
            # Read on the result itself: a payload key named message would hide the reason.
            rows = [{col: getattr(r, col, None) for col in cols} for r in results]
        else:
            rows = [self._result_to_row(r, cols) for r in results]
        # CliTable reads a dot in a column name as a relation, which a dict key is not: derived
        # columns are handed to it by position.
        ids = cols if declared else [str(index) for index in range(len(cols))]
        if not declared:
            rows = [{i: row.get(col) for i, col in zip(ids, cols, strict=True)} for row in rows]
        # Nobody chose these columns: wrap a long identifier rather than cut it.
        overflow = "fold" if inferred else "ellipsis"
        # The dot of a declared column names a relation. A dict key keeps its own.
        separators = str.maketrans("_.", "  ") if declared else str.maketrans("_", " ")
        fields_dict: dict[str, CliTableColumn] = {
            i: CliTableColumn(header=str(col).translate(separators).title(), overflow=overflow)
            for i, col in zip(ids, cols, strict=True)
        }
        row_styles = [self._row_style(r) for r in results]
        title = self.rich_title or response.message or None
        # rich_title names what the command does, which a failure did not do.
        if inferred and not response.success:
            title = response.message or None
        empty_message = None
        no_rows_to_expect = "results" not in response.data or not response.success
        if not results and no_rows_to_expect and response.message:
            style = "" if response.success else "red"
            empty_message = to_renderable(response.message, style=style)
        return CliTable(
            fields=fields_dict,
            rows=rows,
            row_styles=row_styles,
            # table.title is the style Rich gives a title passed as a str.
            table_style={"title": _title(title)} if title else None,
            datetime_format=self.datetime_format,
            date_format=self.date_format,
            empty_message=empty_message,
        )

    # noinspection PyMethodMayBeStatic
    def text(self, response: Response) -> str:
        """Return the response message as plain text.

        Args:
            response: The command response.

        Returns:
            The response message string.
        """
        return response.message

    def raw(self, response: Response) -> dict:
        """Return a serialized dict for machine-readable output.

        Defaults to serialize() output. Override for a custom raw representation.

        Args:
            response: The command response.

        Returns:
            Serialized dict suitable for compact JSON output.
        """
        return self.serialize(response)

    @staticmethod
    def _detail_grid() -> Table:
        """Return a two-column key-value grid for detail panels.

        Returns:
            A Table configured as a key-value grid with a bold-cyan label column.
        """
        grid = Table.grid(padding=(0, 2))
        grid.add_column(style="bold cyan", no_wrap=True)
        grid.add_column()
        return grid

    @staticmethod
    def _results_of(response: Response) -> list:
        """Return response.data["results"] as results, or an empty list when the key is absent.

        A plain dict row is wrapped as a result, so that every hook reads the same type. The
        response itself is left as it is.

        Args:
            response: The command response carrying the results.

        Returns:
            The list of OperationResult objects.

        Raises:
            ValueError: When response.data is not a dict, when results is not a list or a tuple,
                or when a row is neither a result nor a dict.
        """
        if not isinstance(response.data, dict):
            raise ValueError(
                "Response.data must be a dict with a 'results' key to be rendered by "
                f"BaseRenderer, got {type(response.data).__name__}. "
                "Wrap the list: data={'results': [...]}."
            )
        results = response.data.get("results", [])
        if not isinstance(results, (list, tuple)):
            raise ValueError(
                "Response.data['results'] must be a list or tuple of OperationResult objects or "
                f"dicts, got {type(results).__name__}."
            )
        rows: list = []
        for index, row in enumerate(results):
            if isinstance(row, dict):
                rows.append(_DictRow(success=True, item="", data=row))
            elif is_operation_result(row):
                rows.append(row)
            else:
                raise ValueError(
                    "Response.data['results'] must hold OperationResult objects or dicts, got "
                    f"{type(row).__name__} at index {index}."
                )
        return rows

    def _first_result(self, response: Response, console: Console) -> OperationResult | None:
        """Return the first successful result, printing an error panel when absent.

        Args:
            response: The command response to inspect.
            console: The Rich console to print an error panel to on failure.

        Returns:
            The first OperationResult, or None when results are empty or the first
            result is a failure.
        """
        results = self._results_of(response)
        if not results or not results[0].success:
            console.print(_message_panel(response.message, console, self.rich_title))
            return None
        return results[0]

    def rich(self, response: Response, console: Console) -> None:
        """Display a panel with the response message.

        Override for panels, rules, markdown, or any static Rich display.

        Args:
            response: The command response to display.
            console: The Rich console to print to.
        """
        console.print(_message_panel(response.message, console, self.rich_title))

    def rich_setup(self) -> Any:
        """Return the initial renderable for the Live context.

        Called once before iteration starts. Override to create and store
        stateful Rich objects (Progress, Layout, etc.) as instance attributes
        so rich_on_item() can mutate them.

        Returns:
            A Rich renderable to wrap in Live().
        """
        return Panel("Working…")

    def rich_on_item(self, result: OperationResult, all_so_far: list) -> None:
        """Called after each streamed item inside the Live context.

        Override to mutate the Rich objects created in rich_setup().

        Args:
            result: The latest OperationResult.
            all_so_far: All results received so far, including a result.
        """

    def rich_summary(self, response: Response, console: Console) -> None:
        """Called after all items are processed and the Live context is closed.

        Defaults to the static rich() display. Override for a custom summary.

        Args:
            response: The fully materialized response with all results.
            console: The Rich console to print to.
        """
        self.rich(response, console)

    def get_success_message(self, results: list) -> str:
        """Return the success message for a completed batch.

        Args:
            results: All OperationResult items from the batch.

        Returns:
            Human-readable success message.
        """
        return self.success_message or f"{len(results)} operation(s) completed successfully."

    def get_failure_message(self, results: list) -> str:
        """Return the failure message for a partially or fully failed batch.

        Resolution order: static failure_message attribute, then single failed
        result message, then count string.

        Args:
            results: All OperationResult items from the batch.

        Returns:
            Human-readable failure message.
        """
        if self.failure_message:
            return self.failure_message
        if len(results) == 1 and not results[0].success:
            return results[0].message
        failed = sum(1 for r in results if not r.success)
        return f"{failed}/{len(results)} operation(s) failed."
