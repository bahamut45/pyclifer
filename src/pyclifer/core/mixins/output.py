"""Output formatting mixin for CLI contexts."""

import enum
import json
import traceback
from typing import Any

import click_extra
import yaml
from rich.console import Console, ConsoleOptions, RenderResult
from rich.live import Live
from rich.panel import Panel
from rich.segment import Segment
from rich.syntax import Syntax

from pyclifer.core.output.exit_codes import ExitCode
from pyclifer.core.output.markup import to_printable
from pyclifer.core.output.renderer import BaseRenderer
from pyclifer.core.output.responses import (
    OperationResult,
    Response,
    require_operation_result,
)


class _FallbackEncoder(json.JSONEncoder):
    """JSON encoder that degrades gracefully for non-serializable objects.

    Resolution order for each value that the default encoder cannot handle:
    1. `to_dict()` — pyclifer / domain objects that expose a serialization method.
    2. `Enum` — its value, not the internal attributes of the member.
    3. `__dict__` — generic Python instances.
    4. `str()` — last resort; preserves readability without crashing.
    """

    def default(self, obj: Any) -> Any:
        """Encode non-serializable objects using available introspection methods."""
        if callable(getattr(obj, "to_dict", None)):
            return obj.to_dict()
        if isinstance(obj, enum.Enum):
            return obj.value
        if hasattr(obj, "__dict__"):
            return obj.__dict__
        return str(obj)


class _FallbackDumper(yaml.SafeDumper):
    """YAML dumper that writes unknown objects the way _FallbackEncoder writes them to JSON.

    The default dumper tags unknown objects with !!python/object, which no safe parser reads.
    """


def _represent_fallback(dumper: yaml.SafeDumper, obj: Any) -> yaml.Node:
    """Represent an object the dumper has no representer for, through _FallbackEncoder."""
    return dumper.represent_data(_FallbackEncoder().default(obj))


def _represent_mapping(dumper: yaml.SafeDumper, data: dict) -> yaml.Node:
    """Represent a dict subclass (OrderedDict, Counter, defaultdict) as a plain mapping."""
    return dumper.represent_dict(dict(data))


def _represent_sequence(dumper: yaml.SafeDumper, data: list | tuple) -> yaml.Node:
    """Represent a list or tuple subclass (namedtuple included) as a plain sequence."""
    return dumper.represent_list(list(data))


# SafeDumper only knows the exact builtin types. Without these, a subclass reaches the object
# fallback below, which reads __dict__ and loses the content, while JSON keeps it.
_FallbackDumper.add_multi_representer(dict, _represent_mapping)
_FallbackDumper.add_multi_representer(list, _represent_sequence)
_FallbackDumper.add_multi_representer(tuple, _represent_sequence)
_FallbackDumper.add_multi_representer(object, _represent_fallback)


class _Verbatim:
    """A line of text a Rich console writes as it is.

    A str given to the console is read as markup and emoji codes, and loses tabs and control
    characters. A segment is already rendered, so the console writes it unchanged, while capture,
    quiet and a closed pipe still apply.
    """

    def __init__(self, text: str) -> None:
        """Keep the text to write."""
        self.text = text

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        """Yield the text and the end of the line as segments."""
        yield Segment(self.text)
        yield Segment.line()


class _ExceptionRenderer(BaseRenderer):
    """Internal renderer for unhandled exceptions.

    Renders error details across all output formats. Not part of the public API.
    """

    fields = ["available_keys"]

    def _serialize_result(self, r: OperationResult, fields: list[str]) -> dict:
        """Keep the available keys of a failed row, which BaseRenderer writes as null."""
        row = super()._serialize_result(r, fields)
        if isinstance(r.data, dict) and "available_keys" in r.data:
            row["available_keys"] = r.data["available_keys"]
        return row

    def serialize(self, response: Response) -> dict:
        """Serialize the error, with the error type of a usage error.

        Args:
            response: The error response.

        Returns:
            Dict suitable for JSON/YAML output.
        """
        serialized = super().serialize(response)
        if "error_type" in response.data:
            serialized["data"]["error_type"] = response.data["error_type"]
        return serialized

    def table(self, response: Response) -> Any:
        """Build an ExceptionTable from the first result's error data."""
        # Lazy import — tables.py would create a circular import at module level
        # because tables.py → output → renderer → responses → renderer.
        from pyclifer.core.output.tables import ExceptionTable  # noqa: PLC0415

        result = response.data["results"][0]
        tb = result.data.get("traceback", "") if isinstance(result.data, dict) else ""
        return ExceptionTable({"error_code": result.item, "message": result.message, "data": tb})

    def rich(self, response: Response, console: Any) -> None:
        """Display the error message in a red panel.

        Args:
            response: The error response.
            console: The Rich console to print to.
        """
        console.print(Panel(to_printable(response.message, console), title="Error", style="red"))


class OutputFormatMixin:
    """Provide methods for printing error messages and results based on a specified format.

    This mixin expects the inheriting class to have 'console' and 'output_format' attributes.
    Every result must be a Response with a renderer attached.
    """

    def print_error_based_on_format(self, exception: Exception) -> None:
        """Format and print an unhandled exception as a structured Response.

        Creates a single-result Response from the exception and dispatches
        it through the normal renderer path using _ExceptionRenderer.

        Args:
            exception: The exception to display.
        """
        result = OperationResult(
            success=False,
            item=type(exception).__name__,
            message=str(exception),
            error_code=ExitCode.ERROR,
            data={"traceback": traceback.format_exc()},
        )
        response = Response.from_results(
            [result], message=str(exception), renderer=_ExceptionRenderer()
        )
        # Empty options: a failure is not narrowed down by the filter of the command.
        self.print_result_based_on_format(response, options={})

    @staticmethod
    def _materialise_stream(response: Response) -> None:
        """Consume a streaming Response generator and re-evaluate its fields.

        Replaces data["stream"] with data["results"], then re-computes
        success, error_code, and message from the materialized list using
        the renderer's message methods.

        Args:
            response: A Response carrying a generator in data["stream"].

        Raises:
            ValueError: When the stream yields something else than an OperationResult.
        """
        assert response.renderer is not None, "_materialise_stream requires a renderer"
        items = list(response.data.pop("stream"))
        for index, item in enumerate(items):
            require_operation_result(item, index, "Response.from_stream()")
        failed = [r for r in items if not r.success]
        response.success = not bool(failed)
        response.error_code = failed[0].error_code if failed else 0
        response.message = (
            response.renderer.get_success_message(items)
            if not failed
            else response.renderer.get_failure_message(items)
        )
        response.data["results"] = items

    def print_result_based_on_format(self, result: Response, options: dict | None = None) -> None:
        """Print a Response using its renderer.

        Streaming responses (data["stream"] present) are handled via the Live
        context for rich output, or materialized first for all other formats.

        Args:
            result: The Response to print. Must have a renderer attached.
            options: Optional dict with the filter_value key for --output-filter support.
                Without it, the filter of the running command applies.

        Raises:
            RuntimeError: When result.renderer is None — a programming error.
        """
        renderer: BaseRenderer = result.renderer or BaseRenderer()
        result.renderer = renderer

        opts: dict = self._command_options() if options is None else options
        output_format: str | None = getattr(self, "output_format", None)

        if "stream" in result.data:
            if output_format == "rich":
                renderable = renderer.rich_setup()
                items: list = []
                with Live(renderable, console=self.console):  # type: ignore[attr-defined]
                    for item in result.data.pop("stream"):
                        require_operation_result(item, len(items), "Response.from_stream()")
                        items.append(item)
                        renderer.rich_on_item(item, items)
                result.data["results"] = items
                renderer.rich_summary(result, self.console)  # type: ignore[attr-defined]
                return
            self._materialise_stream(result)
        filter_key: str | None = opts.get("filter_value")

        def _json() -> None:
            serialized = renderer.serialize(result)
            if filter_key:
                self._print_json(self._apply_output_filter(serialized, filter_key))
            else:
                self._print_json(serialized)

        def _yaml() -> None:
            serialized = renderer.serialize(result)
            if filter_key:
                self._print_yaml(self._apply_output_filter(serialized, filter_key))
            else:
                self._print_yaml(serialized)

        dispatch: dict[str, Any] = {
            "json": _json,
            "yaml": _yaml,
            "table": lambda: self.console.print(renderer.table(result)),  # type: ignore[attr-defined]
            "rich": lambda: renderer.rich(result, self.console),  # type: ignore[attr-defined]
            "raw": lambda: self._print_raw_dict(renderer.raw(result), filter_key),
            "text": lambda: self._print_text(renderer.text(result)),
        }
        dispatch.get(output_format or "table", dispatch["table"])()

    def _print_text(self, text: str) -> None:
        """Print the plain text of a response, highlighted as Rich highlights a printed string."""
        console = self.console  # type: ignore[attr-defined]
        console.print(to_printable(text, console))

    @staticmethod
    def _command_options() -> dict:
        """Return the print options the command line of the running command asks for."""
        ctx = click_extra.get_current_context(silent=True)
        filter_value = ctx.meta.get("pyclifer.output_filter") if ctx else None
        return {"filter_value": filter_value} if filter_value else {}

    @staticmethod
    def _resolve_filter_path(data: dict, path: str) -> tuple[Any, bool]:
        """Traverse a dotted path in a response, as the JSON output shows it.

        An object met on the way, such as an OperationResult or a model, is read the way
        _FallbackEncoder writes it. The value at the end of the path is returned as it is.

        Args:
            data: The dict to traverse.
            path: Dotted path — numeric segments are treated as list indices,
                  negative indices are supported (e.g. 'results.-1.id').

        Returns:
            A tuple of (resolved value, found). If the path does not exist,
            found is False and value is None.
        """
        segments = path.split(".")
        node: Any = data
        for segment in segments:
            if not isinstance(node, (dict, list, tuple)):
                node = _FallbackEncoder().default(node)
            if isinstance(node, (list, tuple)):
                if not segment.lstrip("-").isdigit():
                    return None, False
                idx = int(segment)
                if idx >= len(node) or idx < -len(node):
                    return None, False
                node = node[idx]
            elif isinstance(node, dict):
                if segment not in node:
                    return None, False
                node = node[segment]
            else:
                return None, False
        return node, True

    def _apply_output_filter(self, serialized: dict, filter_path: str) -> Any:
        """Resolve a dotted filter path in a serialized response, or exit with an error.

        Traverses data["data"] first (the structured payload), then falls back
        to the top-level dict. On failure, prints an error Response holding the keys of the
        last valid node and raises SystemExit(2).

        Args:
            serialized: Serialized response dict.
            filter_path: Dotted path to resolve (e.g. "results.0.id").

        Returns:
            The resolved value.

        Raises:
            SystemExit: With code 2 when the path cannot be resolved.
        """
        sub = serialized.get("data")
        if isinstance(sub, dict):
            value, found = self._resolve_filter_path(sub, filter_path)
            if found:
                return value

        value, found = self._resolve_filter_path(serialized, filter_path)
        if found:
            return value

        available_keys = self._available_keys(serialized, filter_path)
        message = f"filter path '{filter_path}' not found in response."
        err_result = OperationResult(
            success=False,
            item="output-filter",
            message=message,
            error_code=ExitCode.USAGE_ERROR,
            data={"available_keys": available_keys},
        )
        error_response = Response.from_results(
            [err_result], message=message, renderer=_ExceptionRenderer()
        )
        error_response.data["error_type"] = "usage_error"
        self.print_result_based_on_format(error_response, options={})
        raise SystemExit(ExitCode.USAGE_ERROR)

    def _available_keys(self, serialized: dict, filter_path: str) -> list[str]:
        """Return the keys of the last node filter_path reaches, none for a list or a value."""
        data = serialized.get("data")
        roots = [data, serialized] if isinstance(data, dict) else [serialized]
        segments = filter_path.split(".")
        for depth in range(len(segments) - 1, 0, -1):
            prefix = ".".join(segments[:depth])
            for root in roots:
                node, found = self._resolve_filter_path(root, prefix)
                if not found:
                    continue
                if not isinstance(node, (dict, list, tuple)):
                    node = _FallbackEncoder().default(node)
                return sorted(map(str, node)) if isinstance(node, dict) else []
        return sorted(map(str, roots[0]))

    def _print_raw_dict(self, data: dict, filter_key: str | None) -> None:
        """Write a serialized dict as compact JSON, or an extracted value, as jq -r does.

        With filter_key, an extracted value that JSON writes as a string is written without
        quotes, and any other value is written as JSON.

        Args:
            data: Serialized response dict from renderer.raw().
            filter_key: Dotted path to extract, or None to write the full dict.
        """
        value = self._apply_output_filter(data, filter_key) if filter_key else data
        text = json.dumps(value, cls=_FallbackEncoder)
        if filter_key and text.startswith('"'):
            text = json.loads(text)
        self.console.print(_Verbatim(text), soft_wrap=True)  # type: ignore[attr-defined]

    def _print_json(self, data: Any) -> None:
        """Print a value as syntax-highlighted JSON.

        Accepts any JSON-serializable value — dict, list, str, int, etc.
        Used for both full-response output and filtered single-value output.

        Args:
            data: Value to serialize and display as JSON.
        """
        self.console.print_json(json.dumps(data, cls=_FallbackEncoder))  # type: ignore[attr-defined]

    def _print_yaml(self, data: Any) -> None:
        """Print a value as syntax-highlighted YAML.

        Accepts any YAML-serializable value — dict, list, str, int, etc.
        Used for both full-response output and filtered single-value output.

        Args:
            data: Value to serialize and display as YAML.
        """
        yaml_content = yaml.dump(
            data, Dumper=_FallbackDumper, allow_unicode=True, indent=2, sort_keys=False
        )
        self.console.print(  # type: ignore[attr-defined]
            Syntax(yaml_content, "yaml", theme="ansi_dark"), soft_wrap=True
        )
