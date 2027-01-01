# Decorators

The four main decorators are the public surface of pyclifer. They wrap Click objects with
framework features: automatic configuration, global option propagation, Rich logging, and
standardized response handling.

## app_group

Entry point decorator. Creates the root CLI group with all framework features enabled.

Key parameters:

- `context_factory` — callable that receives all `context=True` option values as keyword
  arguments and returns the `ctx.obj` instance. Enables declarative context construction
  without a manual `ctx.obj =` assignment in the group callback.
- `context_options_panel` — label for the help section that lists `context=True` options
  in subcommand `--help` output. Defaults to `"Context Options (anywhere-passable)"`.
  Set to any string to customise the heading.
- `auto_envvar_prefix` — uppercase prefix for automatic environment variable binding.
  With `auto_envvar_prefix="MYAPP"`, `--database-url` reads `MYAPP_DATABASE_URL`.
- `show_envvar` — `True` by default. Set it to `False` to stop the help from listing the environment
  variables of the automatic options (`--output-format`, `--config`, `--verbosity`, `--log-file`,
  `--time`). The variables still work. Options you declare with `@option` keep their own
  `show_envvar` argument.
- `sensitive_fields` — field names to mask in log records on top of the defaults (`password`, `token`,
  `secret`, ...). `enable_secrets_filter=False` turns the filter off.
- `mask_free_text` — `False` by default. Also masks `key=value` pairs written inside the text of a log
  message and of the exceptions it carries. See [Masking Free Text](../logging.md#masking-free-text) for what it finds and its limits.
- `replace_root_handlers` — `False` by default. pyclifer then replaces only its own console handler and
  keeps the handlers other libraries put on the root logger, except the console handler that
  `logging.basicConfig()` installs with its default arguments. Set it to `True` to remove them all.
  See [Handlers From Other Libraries](../logging.md#handlers-from-other-libraries).
- `version` — the text `--version` prints, for example `version="2.5.0"`. It needs the option: with
  `add_version_option=False`, or on a `@group` that does not set `add_version_option=True`, it raises
  `ValueError`. `add_version_option=False` removes `--version`, and `add_verbosity_option=False` removes
  `--verbosity`.
- `rich_help_config` — `RichHelpConfiguration` instance (or dict) forwarded to rich-click.
  Lets you customise colours, column widths, and panel styles in `--help` output.
- `use_rich_help` — set to `False` to disable rich-click rendering and use plain Click help.
  Defaults to `True`. It is a choice of the whole application: the subgroups and commands built by
  `group()` and `command()` print plain help too once they are attached to it, and so do their usage
  errors. It only changes how the help is drawn: the group exposes the same options either way, and
  click-extra's own default options (`--color`, `--theme`, `--show-params`, ...) are not added. Pass
  `params=[...]` to add options of your own.
- `config_errors` — `"error"` by default: a configuration file that cannot be used stops the command.
  `"warn"` leaves out a file found on its own, with a warning. A file named with `--config` always stops
  the command, and a pattern or a folder given to it takes the first usable file. It configures the option `add_config_option` adds. See
  [Files That Cannot Be Used](../configuration.md#files-that-cannot-be-used).
- `config_strict` — `False` by default: a section or a value of the wrong shape concerns only the
  commands that read it. `True` makes the whole file unusable, handled as `config_errors` says. See
  [Wrong Shape](../configuration.md#wrong-shape).
- `force_utf8_output` — `True` by default. An application then switches stdout and stderr to UTF-8 when
  they use another encoding. `PYTHONIOENCODING`, when the user set it, always wins. Only `@app_group`
  applies it. See [Output Encoding](../output-formatting.md#output-encoding).
- `handle_response` — `True` by default on an application: every command returning a `Response`
  has it printed in the output format. `False` opts the application out. See `HandleResponseMixin`
  for the three values and how a sub-group inherits or opts out.
- `on` — mapping of lifecycle event names to lists of handler functions, for example
  `on={"config.loaded": [check_config]}`. Keys are framework event names or `Event` objects; a plain
  string that is not a framework event raises `ValueError` at decoration time. See the
  [Lifecycle events](../how-to/lifecycle-events.md) guide. `group` accepts it too.

::: pyclifer.app_group

---

## group

Creates a subgroup that inherits global options from its parent. Its `handle_response` is `None`
by default: it follows the application once attached. `handle_response=False` protects its commands.

A subgroup never sets the logging up: only `@app_group` does, so the groups can be declared in any
order (`cli.py` imports its subgroups before it writes `@app_group()`). A `@group()` used without an
`@app_group` has no logging configured.

::: pyclifer.group

---

## command

Creates a CLI command. Use inside a group or app_group.

Key parameter:

- `handle_response=False` — when `True`, wraps the command with `returns_response` so any
  `Response` returned by the function is printed automatically. Equivalent to stacking
  `@returns_response` manually.

::: pyclifer.command

---

## option

Extends Click options with environment variable binding and optional global/context propagation.

- `is_global=True` — propagates this option to all subcommands (see `GlobalOptionsMixin`).
- `context=True` — marks this option as a *context option*: its value feeds `context_factory`
  and is accepted at any position in the command chain (see *Anywhere-passable options*).
  By default it also appears in subcommand `--help` under the *Context Options* panel.
- `show_in_subcommand_help=True` — when `context=True`, controls whether the option is
  shown in subcommand help. Set to `False` to hide it from subcommand help while keeping
  the anywhere-passable behaviour intact.
- `store_in_meta=False` — when `True`, stores the option value in `ctx.meta` automatically
  (key: `"pyclifer.<option-name>"`). The option is not exposed as a function parameter.
  Used internally by `pagination_options` for `--page` and `--limit`.
- `cls=...` — the option class. It defaults to `PycliferOption`. Any `click_extra.Option` subclass
  works, such as `TimerOption`; it receives only the arguments its constructor declares. Asking
  such a class for `is_global=True` raises `TypeError`, because only `PycliferOption` subclasses,
  `CustomConfigOption` and `PycliferVerbosityOption` can be propagated. A subclass of one of them
  that only forwards `**kwargs` to its parent is accepted: the constructors of the whole MRO are
  searched for `is_global`.

::: pyclifer.option

---

## output_filter_option

Adds `--output-format` to a command (JSON, YAML, Table, Rich, Raw).

::: pyclifer.output_filter_option

---

## returns_response

Decorator that intercepts a `Response` return value and dispatches it to the formatter.
Applied automatically for all commands under `@app_group` (on by default). Use `handle_response=False` on the group or individual commands to opt out.

A command prints its `Response` once, after all of its decorators, even when this decorator is
written on a command that already handles responses.

::: pyclifer.returns_response

---

## pagination_options

Injects `--page` and `--limit` options into a command. Values are stored in
`ctx.meta["pyclifer.page"]` and `ctx.meta["pyclifer.limit"]` via `store_in_meta`.

::: pyclifer.pagination_options

---
