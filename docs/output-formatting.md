# Output Formatting and Responses

pyclifer provides a built-in system to standardize and format CLI output. It supports JSON, YAML,
interactive tables, Rich text, plain text, and raw values — all driven by `BaseContext`, the
`Response` dataclass, and `BaseRenderer`.

## Core Concepts

The output system is built around four parts:

1. **`BaseContext`** — Combines `OutputFormatMixin` and `RichHelpersMixin`. All commands receive
   it as their Click context and use it to dispatch output.
2. **`Response`** — A standardized dataclass for structuring command results. Carries `success`,
   `message`, `data`, `error_code`, and an optional `renderer`.
3. **`BaseRenderer`** — Controls how a `Response` is displayed for every output format. Subclass
   it and set class attributes; the framework calls the right method based on `--output-format`.
4. **Mixins** — `OutputFormatMixin` handles format dispatch; `RichHelpersMixin` provides Rich
   console helpers.

## Automatic Output Format Option

`@app_group` and `@group` automatically add `--output-format` / `-o` to the CLI. It is propagated
globally to all subcommands. The selected format is stored in `ctx.meta['pyclifer.output_format']`
and read automatically by `BaseContext` — you do not need to declare an `output_format` parameter
in your functions.

### The default format is the contract of the application

`output_format_default` sets the format the whole application answers in: normal results, failures
and usage errors alike. Declare it once and the application never answers in another format on its own.

```python
@app_group(output_format_default="json", add_output_format_option=False)
def cli():
    """Always answers in JSON."""
```

- With `--output-format` exposed (the default for `@app_group`), the option overrides the default
  for that call: `myapp -o yaml hello`.
- With `add_output_format_option=False`, nobody can change the format: every answer uses
  `output_format_default`.
- The casing is ignored, as for `--output-format`: `"JSON"` and `"json"` are the same format.
- A value that is not one of `json`, `yaml`, `table`, `rich`, `raw`, `text` raises `ValueError` when
  the group is declared, so a typo is caught at start-up.

## Automatic Response Dispatch

pyclifer provides three complementary mechanisms to print a `Response` automatically when a command
returns one, without manually calling `ctx.print_result_based_on_format(response)`.

### Level 1 — App-wide (default)

Response handling is **on by default** for `@app_group`. Every command that returns a
`Response` is automatically dispatched to the output formatter. Disable per-command with
`handle_response=False`, or app-wide with `@app_group(handle_response=False)`.

```python
from pyclifer import app_group, option, Response
import click


@app_group()
@click.pass_context
def app(ctx):
    """My CLI."""
    pass


@app.command()
@option("--name", default="world")
@click.pass_context
def hello(ctx, name):
    """Greet someone."""
    return Response(success=True, message=f"Hello {name}!", data={"name": name})
```

Per-command opt-out:

```python
@app.command(handle_response=False)
@click.pass_context
def raw_cmd(ctx):
    """This command manages its own output."""
    click.echo("custom output")
```

### Level 2 — Standalone command: `@command(handle_response=True)`

```python
from pyclifer import command, option, Response
import click


@command(handle_response=True)
@option("--name", default="world")
@click.pass_context
def hello(ctx, name):
    """Greet someone."""
    return Response(success=True, message=f"Hello {name}!", data={"name": name})


app.add_command(hello)
```

### Level 3 — Explicit decorator: `@returns_response`

Needed when the group or the command does not handle responses itself. Writing it on a command
that already does is harmless: the `Response` is printed once. A decorator placed above it can
still change the `Response` before it is printed.

```python
from pyclifer import returns_response, Response
import click


@app.command()
@returns_response
@click.pass_context
def hello(ctx):
    """Greet someone."""
    return Response(success=True, message="Hello!", data={})
```

### Output Format Resolution

All three mechanisms read the format from `ctx.meta['pyclifer.output_format']`, set by
`--output-format`, or by `output_format_default` when the option is not exposed. Explicit values
(command-line or environment variable) always take precedence.

```bash
myapp --output-format json hello --name Alice   # JSON output
myapp -o yaml hello                             # YAML output
```

## Filtering Output — `@output_filter_option()`

Add `@output_filter_option()` to expose `--output-filter` / `-f`. Works with `raw`, `json`,
and `yaml`. Accepts a **dotted key path** — single keys and nested traversal both work.

```python
from pyclifer import app_group, output_filter_option, Response
import click


@app_group()
@click.pass_context
def app(ctx):
    """My CLI."""
    pass


@app.command()
@output_filter_option()
@click.pass_context
def list_articles(ctx):
    """List articles."""
    return Response(
        success=True,
        message="2 articles retrieved",
        data={
            "results": [
                {"id": 1, "title": "Hello pyclifer", "author": "Alice"},
                {"id": 2, "title": "Advanced usage", "author": "Bob"},
            ]
        },
    )
```

Resolution order: `data["data"]` first, then top-level response fields (`success`, `message`,
`error_code`). Numeric path segments are treated as list indices. Negative indices are
supported — `results.-1.id` points to the last element.

A path goes through what `-o json` shows. An `OperationResult` row of a renderer without `fields`
is shown with its attributes, so its payload is under `data`: `results.0.data.id`. With `fields`,
the row is flat: `results.0.id`.

The output format determines how the extracted value is printed:

```bash
# raw: a string without quotes, anything else as JSON (the jq -r rule)
myapp -o raw list-articles -f results           # [{"id": 1, ...}, {"id": 2, ...}]
myapp -o raw list-articles -f results.0.title   # Hello pyclifer
myapp -o raw list-articles -f results.-1.title  # Advanced usage  (last element)
myapp -o raw list-articles -f message           # 2 articles retrieved
myapp -o raw list-articles -f success           # true

# json: value re-serialized as valid JSON
myapp -o json list-articles -f results.0        # {"id": 1, "title": "Hello pyclifer", ...}
myapp -o json list-articles -f results.0.id     # 1

# yaml: value re-serialized as valid YAML
myapp -o yaml list-articles -f results.0.title  # 'Hello pyclifer'\n
```

### Invalid filter paths

When the path cannot be resolved, pyclifer prints an error in the **active output format**
with the available keys at the last valid node, then exits with code 2. The list is empty when
that node is a list or a single value.

With `-o json`:

```bash
myapp -o json list-articles -f results.0.nonexistent
```

```json
{
  "success": false,
  "message": "filter path 'results.0.nonexistent' not found in response.",
  "error_code": 2,
  "data": {
    "results": [
      {
        "available_keys": ["author", "id", "title"],
        "item": "output-filter",
        "success": false,
        "error_code": 2
      }
    ],
    "error_type": "usage_error"
  }
}
```

Exit code is always `2` regardless of format.

## The Response Object

`Response` carries the result of a command: success state, a message, optional structured data,
and a renderer that controls the output for every format.

```python
from pyclifer import Response

# Minimal response — uses BaseRenderer defaults for all formats
response = Response(
    success=True,
    message="Operation completed successfully",
    data={"id": 1, "status": "active"},
)
```

Attach a `BaseRenderer` subclass to control table columns, JSON fields, and Rich display:

```python
from pyclifer import Response, BaseRenderer


class ArticleRenderer(BaseRenderer):
    fields = ["id", "title", "author"]   # included in JSON / YAML / raw
    columns = ["id", "title", "author"]  # shown in the table
    rich_title = "Articles"


response = Response(
    success=True,
    message="Articles retrieved",
    data={"results": [...]},
    renderer=ArticleRenderer(),
)
```

In practice, renderers are attached by `BaseInterface.respond()` automatically — you rarely
need to set `renderer=` by hand. See [Error Handling](error-handling.md) and
[Interfaces](api/interfaces.md) for the full pattern.

## Rows in `data["results"]`

A renderer reads `data["results"]` as a list (or a tuple) of rows.

**Use `OperationResult`.** It carries the status of each row: `item`, `success`, `message` and
`error_code`. A failed row is red in the table and keeps its status in JSON and YAML output.

```python
return Response.from_results(
    [
        OperationResult.ok("web-1", data={"region": "eu"}),
        OperationResult.error("web-2", "unreachable"),
    ],
    renderer=ServerRenderer(),
)
```

A plain dict is also accepted as a row, in a `Response` you build yourself, for data that has no
status of its own:

```python
return Response(
    success=True,
    message="2 users",
    data={"results": [{"id": 1, "name": "Alice"}, {"id": 2, "name": "Bob", "team": "ops"}]},
)
```

- Without `columns` or `fields`, the table has one column per key, in order of appearance. A
  row without a key shows `N/A` in its column.
- With `columns`, the table shows those keys only.
- With `fields`, JSON and YAML output keeps those keys only. A dict row gets no `item`,
  `success` or `error_code`.
- Without `fields`, JSON and YAML output writes the dicts as they are.
- `_row_style()`, `_result_to_row()`, `_serialize_result()` and `_first_result()` receive a dict
  row as a successful `OperationResult` whose `data` is the dict. Your own `rich()` reading
  `response.data["results"]` directly gets the dicts themselves.

Any other type of row, or `results` that is not a list or a tuple, raises a `ValueError` as soon
as a renderer reads the rows:

```
Response.data['results'] must hold OperationResult objects or dicts, got str at index 0.
```

`Response.from_results()` and `Response.from_stream()` take `OperationResult` objects only,
since they compute the outcome of the command from them.

## Table Columns

The columns of the `table` format come from the first rule that applies:

1. `columns` of the renderer, else its `fields`. A `relation.field` name is a
   [relation column](#relation-columns).
2. Dict rows: one column per key.
3. The fields of `model_class`, when every row succeeded and carries `data`.
4. `item`, `success` and `message` of each `OperationResult`.

With rules 3 and 4, a long value wraps instead of being cut, and a failed response is titled by
its message rather than by `rich_title`. The payload of a row is not shown by rule 4: declare
`columns` to show it.

A response without `data["results"]` has no row to show, so the table is replaced by its message,
in red for a failure. So is a failed response whose `results` is empty. A successful response with
empty `results` shows `No dataset available.`

## Brackets and Emoji Codes

Rich reads square brackets as markup and `:words:` as emoji codes. Your messages and values often
hold both as plain text, so pyclifer only reads the ones written on purpose:

- A bracket is a tag when it names a Rich style (`[green]`, `[bold red]`, `[link=...]`), and a
  closing tag when it closes one of those. Any other bracket is written as it is.
- A `:code:` is an emoji when no letter, digit or `:` touches it.

| Text | Screen |
|------|--------|
| `pip install shop[redis]` | `pip install shop[redis]` |
| `cannot write [/var/log/app]` | `cannot write [/var/log/app]` |
| `00:ab:cd:ef:01` | `00:ab:cd:ef:01` |
| `[green]ready[/green]` | `ready`, in green |
| `sent :rocket:` | `sent 🚀` |

The rules apply to cells, titles and messages in the `table`, `text` and `rich` formats, and to the
error display. `json`, `yaml` and `raw` never read markup. A Rich object such as `Text` or `Panel`,
and what your own `rich()` prints, are left to Rich.

A word that is a Rich style is still a tag: `[b]`, `[i]`, `[s]`, `[u]`, `[dim]`, `[default]` or
`[tan]`. Write `\[dim]` to keep one, knowing that the backslash stays in the `json` output.

## Supported Formats

| Format  | Renderer method called          | Description                                     | Filterable |
|---------|---------------------------------|-------------------------------------------------|------------|
| `table` | `renderer.table()`              | Rich table — **default format**                 | no         |
| `rich`  | `renderer.rich()` / Live hooks  | Rich panels / live display                      | no         |
| `text`  | `renderer.text()`               | Plain text — `response.message` only            | no         |
| `json`  | `renderer.serialize()`          | Syntax-highlighted JSON — always valid JSON     | yes        |
| `yaml`  | `renderer.serialize()`          | Syntax-highlighted YAML — always valid YAML     | yes        |
| `raw`   | `renderer.raw()`                | Compact JSON, no highlighting — machine-readable| yes        |

`table` is the default format.

`--output-filter` accepts a dotted key path (checks `data` sub-dict first, then top-level fields).
Its behaviour differs by format:

- **`raw --output-filter key`** — follows the `jq -r` rule: a string is written without quotes
  (`running`, not `"running"`), anything else is written as JSON (`true`, `null`, `[1, 2]`,
  `{"id": 1}`). A value that JSON writes as a string, such as a date or a string enum, has no quotes
  either. Use this for shell scripts where the value feeds another command.
- **`json --output-filter key`** — re-serializes the extracted value as valid JSON.
  Output is always valid JSON: `"running"`, `42`, or `{"id": 1}`.
- **`yaml --output-filter key`** — re-serializes the extracted value as valid YAML.
  Output is always valid YAML.

```bash
myapp status --output-format raw -f status    # running          (string without quotes)
myapp status --output-format json -f status   # "running"        (valid JSON string)
myapp status --output-format yaml -f status   # 'running'\n      (valid YAML)
myapp status --output-format json -f data     # {"status": "running", ...}  (valid JSON object)
```

The `raw` format writes the data as it is, with or without a filter: Rich markup (`[bold]`), emoji
codes (`:smile:`) and control characters are not interpreted.

YAML output is always readable by a safe parser (`yaml.safe_load`). An object that YAML cannot write
natively, such as an `OperationResult` in `data`, is written through its `to_dict()` or its attributes,
exactly as the JSON format does, never as a `!!python/object` tag. Subclasses of `dict`, `list` and
`tuple` (`OrderedDict`, `Counter`, `defaultdict`, named tuples) are written as plain mappings and
sequences, so JSON and YAML carry the same content. An `Enum` member is written as its value.

## Output Encoding

An application built with `@app_group` switches its standard output and error to UTF-8 when the
platform opened them with another encoding, so a value such as `é` does not stop a command.

The first line that applies wins:

| Situation | stdout and stderr |
|-----------|-------------------|
| `PYTHONIOENCODING` is set | left as Python opened them from it |
| `force_utf8_output=True`, the default | switched to UTF-8 if they use another encoding |
| `force_utf8_output=False` | left as the platform opened them |

```python
@app_group(force_utf8_output=False)
def cli():
    """My CLI."""
```

A character that the encoding cannot write then ends the command with exit code 1 and a message
that says what to change, without a traceback:

```
Error: stdout uses 'ascii' and cannot write the character U+00E9. Set PYTHONIOENCODING=utf-8 to write it.
```

The message is logged for a command, and printed as above for a help screen. With `-o json` or
`-o yaml`, stdout holds a failure response that carries it.

One case does not fail: Click writes plain help (`use_rich_help=False`) in UTF-8 on an ASCII
stream.

---

## Using BaseRenderer

`BaseRenderer` is the single source of truth for all output formats. Subclass it and set
class attributes — the framework calls the right method automatically based on `--output-format`.

### Declarative renderer

```python
from pyclifer import BaseRenderer


class ArticleRenderer(BaseRenderer):
    # Fields included in JSON / YAML / raw serialization
    fields = ["id", "title", "author", "published"]

    # Columns shown in the table (defaults to fields when empty)
    columns = ["id", "title", "author"]

    # Panel title used by the default rich() display
    rich_title = "Articles"

    # Static success / failure messages (optional — see below)
    success_message = "Articles retrieved."
    failure_message = "Failed to retrieve articles."
```

If your model is a `pyclifer.BaseModel`, set `model_class` instead of listing `fields`
manually — the framework derives the field list from the model's field names:

```python
from pyclifer import BaseRenderer, BaseModel


class Article(BaseModel):
    id: str
    title: str
    author: str
    published: str


class ArticleRenderer(BaseRenderer):
    model_class = Article  # fields derived automatically: ["id", "title", "author", "published"]
    columns = ["id", "title", "author"]
    rich_title = "Articles"
```

`model_class` is a shorthand — explicit `fields` always takes precedence if both are set. It takes
a subclass of `pyclifer.BaseModel`; another class raises a `ValueError` when its field names are
needed. A row may carry its `data` as a dict, a model or a standard `@dataclass`.

#### Date formatting in tables

`table()` formats `datetime` and `date` values using:

- `datetime_format = "%Y-%m-%d %H:%M"` (default)
- `date_format = "%Y-%m-%d"` (default)

Override per-renderer:

```python
class EventRenderer(BaseRenderer):
    fields = ["id", "name", "starts_at"]
    datetime_format = "%d/%m/%Y %H:%M"  # European style
```

`serialize()` builds a dict from the `fields` list. Every row always carries `item` (from
`OperationResult.item`), and `success` + `error_code` by default (`include_row_meta=True`).
For failed results, model fields are set to `null` so the consumer knows which resource failed.
`table()` builds a `CliTable` from the [table columns](#table-columns), with failed rows highlighted
in red by default.
Both are auto-called by the framework.

#### `failure_message` — resolution order

`get_failure_message()` uses the first rule that matches:

1. **Static `failure_message` attribute** — set on the class; always wins when present.
2. **Single failed result** — when the batch has exactly one result and it failed,
   `results[0].message` is used directly. This means renderers for single-result commands
   (add, delete, show) get the per-resource error message for free without overriding anything.
3. **Count string** — `"N/M operation(s) failed."` for mixed or multi-failure batches.

Omitting `failure_message` is safe for any renderer whose command returns a single result —
the interface-layer message propagates automatically.

#### `include_row_meta` — per-row metadata in serialized output

`include_row_meta = True` (default) injects `success` and `error_code` into every row of
`serialize()` output. This lets consumers of JSON/YAML distinguish failed rows from
successful rows with empty data:

```json
{
  "success": false,
  "message": "1/2 operation(s) failed.",
  "error_code": 3,
  "data": {
    "results": [
      {"item": "pool_01", "success": true,  "error_code": 0,  "total": 1000, "used": 400},
      {"item": "pool_02", "success": false, "error_code": 3,  "total": null, "used": null}
    ]
  }
}
```

Set `include_row_meta = False` for read-only commands that never produce failures (e.g., a
task list) to keep the output clean:

```python
class TaskListRenderer(BaseRenderer):
    fields = ["id", "title", "status"]
    include_row_meta = False  # suppress success/error_code from every row
```

#### `_serialize_result` — per-row serialization hook

Override `_serialize_result()` to customize how a single `OperationResult` is serialized,
without replacing the batch logic in `serialize()`:

```python
class StorageRenderer(BaseRenderer):
    fields = ["total", "used", "available"]

    def _serialize_result(self, r, fields):
        row = super()._serialize_result(r, fields)
        if r.success and r.data:
            row["utilization"] = round(r.data.get("used", 0) / r.data.get("total", 1) * 100, 1)
        return row
```

`item`, `success`, and `error_code` are injected by the base implementation after your
field extraction runs, so they are always authoritative — do not set them yourself.

#### `_row_style` — per-row table style hook

`_row_style()` controls the Rich style applied to each row in the table. The default marks
failed rows red:

```python
def _row_style(self, result: OperationResult) -> str | None:
    return "red" if not result.success else None
```

Override it to use different styles — for example, to colour rows by status:

```python
_STATUS_STYLE = {"done": "dim", "in_progress": "yellow", "blocked": "red bold"}

class TaskListRenderer(BaseRenderer):
    def _row_style(self, result: OperationResult) -> str | None:
        if not result.success:
            return "red"
        status = result.data.get("status") if isinstance(result.data, dict) else None
        return _STATUS_STYLE.get(status)
```

Return `None` for the default table style (alternating `none`/`dim` rows).

### Overriding individual methods

Override only what the declarative attributes cannot express:

```python
from rich.console import Console
from rich.table import Table as RichTable
from pyclifer import BaseRenderer, Response


class UserRenderer(BaseRenderer):
    fields = ["username", "email", "active"]
    columns = ["username", "email", "active"]

    def rich(self, response: Response, console: Console) -> None:
        """Colour active / inactive rows."""
        table = RichTable(title="Users")
        table.add_column("Username")
        table.add_column("Email")
        table.add_column("Active")
        for result in response.data.get("results", []):
            d = result.data or {}
            color = "green" if d.get("active") else "red"
            table.add_row(
                d.get("username", ""),
                d.get("email", ""),
                f"[{color}]{'yes' if d.get('active') else 'no'}[/{color}]",
            )
        console.print(table)
```

### Streaming support

For long-running operations that yield results one by one, override the Live context hooks.
The framework uses a `rich.live.Live` context during streaming; `rich_on_item()` is called after
each `OperationResult` arrives, and `rich_summary()` is called once the generator is exhausted.

```python
from rich.progress import Progress, SpinnerColumn, TextColumn
from pyclifer import BaseRenderer, Response, OperationResult


class DeployRenderer(BaseRenderer):
    fields = ["item", "success"]
    columns = ["item", "success"]
    success_message = "Deployment complete."
    failure_message = "Deployment failed."

    def rich_setup(self):
        """Create the Progress bar shown inside the Live context."""
        self._progress = Progress(SpinnerColumn(), TextColumn("{task.description}"))
        self._task = self._progress.add_task("Deploying…")
        return self._progress

    def rich_on_item(self, result: OperationResult, all_so_far: list) -> None:
        """Update the progress bar after each result."""
        icon = "✓" if result.success else "✗"
        self._progress.update(self._task, description=f"{icon} {result.item}")

    def rich_summary(self, response: Response, console) -> None:
        """Print a summary panel after the Live context closes."""
        status = "Success" if response.success else "Failed"
        console.print(f"[bold]{status}[/bold]: {response.message}")
```

Use `Response.from_stream()` in the command to wire a generator to this renderer:

```python
from pyclifer import Response, command, pass_context


@command()
@pass_context
def deploy(ctx) -> Response:
    """Deploy the application."""
    return Response.from_stream(
        MyInterface(ctx).deploy(),
        renderer=DeployRenderer(),
    )
```

## Unhandled Exceptions

Any exception that escapes a command is caught by the framework before output is produced.
You do not need `try`/`except` in your commands for expected failures — use
`OperationResult.error()` in the interface layer instead (see [Error Handling](error-handling.md)).

For truly unexpected exceptions (programming errors, broken invariants), the framework:

- Prints a formatted `Response(success=False, message=str(e))` to **stdout**, respecting
  `--output-format` (JSON, table, rich, raw…)
- Logs the traceback to **stderr** at the configured log level

An exception raised while the response is being rendered, for example by a bug in a custom renderer's
`serialize()` or `table()`, gets the same treatment: the failure is logged and answered in the requested
format with exit code `1`, so `--output-format json` never leaves stdout empty. With `rich` output a
live display already on screen stays, and the error panel follows it.

If the failure itself cannot be printed (a custom `BaseContext` whose `print_result_based_on_format`
always raises), `json` and `yaml` still get a minimal document written by hand on stdout,
`{"success": false, "message": ..., "error_code": 1}`. The message gives both reasons, the original
failure first and then why it could not be printed, and both failures are logged. The other formats
promise nothing parseable and keep the raw failure.

Click's own errors and exits are not unexpected exceptions. `click.UsageError`, `click.BadParameter`,
`click.ClickException`, `click.Abort` and `ctx.exit()` raised in a command keep Click's handling: the
usual message, Click's exit code (`2` for usage errors, `1` for the others, the code you gave to
`ctx.exit()`), and no traceback. See [Usage Errors in Structured Formats](#usage-errors-in-structured-formats)
for the JSON and YAML answer.

The log level is configured on `@app_group`:

```python
@app_group(
    handle_response=True,
    unhandled_exception_log_level="error",  # default — traceback always visible
)
def main():
    """My CLI."""

# Use "debug" for clean end-user output; full traces only with --log-level debug
@app_group(
    handle_response=True,
    unhandled_exception_log_level="debug",
)
def main():
    """My CLI."""
```

## Usage Errors in Structured Formats

A usage error is a mistake in the command line itself: a missing required option, an unknown
option or command, or an invalid value. With `handle_response=True` and a structured output
format (`json`, the default, or `yaml`), pyclifer answers it on **stdout** with the same schema as
any other failure, so a program that parses stdout always gets a response it can read:

```json
{
  "success": false,
  "message": "Missing option '--name'.",
  "data": {
    "results": [],
    "error_type": "usage_error",
    "command": "myapp greet"
  },
  "error_code": 2
}
```

- The process still exits with code `2` (`ExitCode.USAGE_ERROR`), the code Click uses.
- `error_code` equals the exit code. `ExitCode.ALREADY_EXISTS` also has the value `2`, so use
  `data["error_type"]` (`"usage_error"`) to tell the two apart.
- `data["command"]` is the command that failed, as typed (`myapp greet`).
- The usual Click error message stays on **stderr** for a person at a terminal.
- Other `ClickException` errors raised while the command line is parsed are answered the same
  way, with `error_type` set to `"click_error"` and their own exit code (usually `1`).
- The format written on the command line is used, wherever it is and in any of its forms (`-o json`,
  `-ojson`, `--output-format=json`), even when the error comes before click processes it, such as a
  missing required global option or an unknown option. The last one wins. Without one, the
  environment variable, then the application's `output_format_default`, decide.

Nothing changes for the `table`, `rich` and `raw` formats, for applications that do not use
`handle_response`, or for `--help` and `--version`: Click keeps printing its own text.

## BaseContext and Mixins

Commands can print a `Response` manually by calling `ctx.print_result_based_on_format()`. It
follows `--output-format` and `--output-filter`, as a returned `Response` does. `ctx.output_format`
gives the active format inside the command.

```python
from pyclifer import app_group, BaseContext, Response, make_pass_decorator

pass_cli_context = make_pass_decorator(BaseContext, ensure=True)


@app_group()
def cli():
    """CLI with output management."""


@cli.command()
@pass_cli_context
def get_users(ctx):
    """List users."""
    response = Response(
        success=True,
        message="Users retrieved",
        data={"results": [{"id": 1, "name": "Alice"}, {"id": 2, "name": "Bob"}]},
    )
    ctx.print_result_based_on_format(response)
```

In practice you rarely call this directly — `handle_response=True` or `@returns_response` handle
it automatically.

## Rich Helpers

`RichHelpersMixin` (included in `BaseContext`) gives easy access to Rich console interactions:

```python
@cli.command()
@click.pass_context
def interactive_command(ctx):
    """Interactive command."""
    ctx.obj.rich_panel("Welcome to interactive mode!", title="Hello")

    name = ctx.obj.ask_user("What is your name?", default="User")

    with ctx.obj.show_status("Processing..."):
        import time
        time.sleep(2)
```

## Table Utilities

pyclifer provides built-in table components used internally by `BaseRenderer.table()`. You can
also construct them directly for custom renderers:

- **`CliTable`**: Pre-styled Rich table for structured data.
- **`CliTableColumn`**: Column descriptor with header, style, and justify options.
- **`ExceptionTable`**: Specialized table for displaying formatted exception details.

### Custom tables

When `columns` is not enough (a header of your own, a style, a relation), describe the table in
a `CliTable` subclass and return it from `table()`:

```python
from pyclifer import BaseRenderer, CliTable, CliTableColumn, Response


class UserTable(CliTable):
    fields = {
        "username": CliTableColumn(header="User"),
        "tasks.title": CliTableColumn(header="Tasks", style="cyan"),
    }

    def __init__(self, response: Response):
        rows = [result.data for result in response.data["results"]]
        super().__init__(fields=self.fields, rows=rows)


class UserListRenderer(BaseRenderer):
    fields = ["username", "tasks"]  # JSON, YAML and raw output

    def table(self, response: Response) -> CliTable:
        return UserTable(response)
```

The rows are the dicts you hand to `CliTable`, so a row here is the `data` of a result. A table
built this way gets none of what the generated table adds: the title, failed rows in red and the
message of a failed command. Pass a title with `table_style={"title": "Users"}`.

#### Relation columns

A column named `relation.field` reads `field` in `relation`. It works in the `columns` of a
renderer and in the fields of a `CliTable`.

```python
class UserRenderer(BaseRenderer):
    columns = ["username", "tasks.title"]
```

With `{"username": "alice", "tasks": [{"title": "Write doc"}, {"title": "Fix bug"}]}`, the
"Tasks Title" column shows `Write doc,Fix bug`.

- The relation is a dict, a model, a dataclass, or a list of them. The values of a list are
  joined with commas.
- Every dot goes one level down: `owner.address.city`.
- A key of the row named as the column, such as `app.version`, is shown as it is.
- A missing relation or field shows `N/A`. An empty list gives an empty cell.
- Anything else, such as a list of strings, raises a `ValueError`.

The notation is for the table only. `fields` takes the keys of the data: write
`fields = ["username", "tasks"]` to keep the relation in JSON, YAML and raw output.

### Cell values

A cell accepts any value. A string follows the rules of
[brackets and emoji codes](#brackets-and-emoji-codes), and a Rich renderable (`Text`, `Panel`, ...)
is left to Rich. Other values are written as follows:

| Value | What the cell shows |
|-------|---------------------|
| `bool` | A green check mark or a red cross |
| `None` | `N/A` |
| `datetime`, `date` | Formatted with `datetime_format` / `date_format` |
| `list`, `tuple`, `dict`, `BaseModel` | Compact JSON, such as `["a", "b"]` |
| `Enum` | Its value |
| Anything else | `str(value)` |

## Paginated Commands — `pagination_options()` and `PaginatedResponse`

For commands that list resources, `pagination_options()` injects `--page` / `-p` and
`--limit` / `-l` in a single decorator. Values are stored in `ctx.meta` and read by the
command without being passed as function arguments.

```python
from pyclifer import app_group, command, pagination_options, PaginatedResponse, pass_context


@app_group()
@pass_context
def app(ctx):
    """My CLI."""


@app.command()
@pagination_options(default_limit=50, max_limit=200)
@pass_context
def list_articles(ctx):
    """List articles."""
    page = ctx.meta["pyclifer.page"]
    limit = ctx.meta["pyclifer.limit"]
    results, total = ArticleService.list(page=page, limit=limit)
    return PaginatedResponse(
        success=True,
        message=f"{len(results)} articles retrieved.",
        data={"results": results},
        page=page,
        limit=limit,
        total=total,
    )
```

```bash
myapp list-articles --page 2 --limit 25
myapp list-articles -p 2 -l 25
```

`PaginatedResponse` extends `Response` with a `pagination` block in JSON and YAML output:

```json
{
  "success": true,
  "message": "25 articles retrieved.",
  "pagination": {"page": 2, "limit": 25, "total": 142},
  "data": {"results": [...]}
}
```

When a renderer builds the output (`BaseRenderer`, so every `BaseInterface.respond()` answer), `data`
must be a dict with a `results` key, as in the example above. A bare list raises a `ValueError` that says so
instead of failing deep inside the renderer.

When `total` is unknown (`total=None`), it is serialized as `null`. The `table`, `rich`, and
`text` formats are unaffected — `PaginatedResponse` behaves identically to `Response` for
those formats.

`pagination_options()` parameters:

| Parameter       | Default | Description                                    |
|-----------------|---------|------------------------------------------------|
| `default_limit` | `20`    | Default value for `--limit`                    |
| `max_limit`     | `100`   | Maximum value enforced by `IntRange`           |

## See Also

- [Getting Started](getting-started.md)
- [Error Handling](error-handling.md)
- [Examples](examples.md)
- [Configuration Management](configuration.md)
- [API — Output](api/output.md)
- [API — Interfaces](api/interfaces.md)