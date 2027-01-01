"""Custom Click classes for pyclifer."""

import copy
import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from time import perf_counter
from typing import Any, NamedTuple

import click_extra
from boltons.iterutils import flatten, unique
from boltons.urlutils import URL
from click_extra import TimerOption, get_app_dir, get_current_context
from click_extra.config import ConfigFormat, ConfigOption
from extra_platforms import is_linux
from rich_click import RichGroup, RichHelpConfiguration
from wcmatch import fnmatch, glob

from .events import CONFIG_LOADED, PENDING_ERROR_META
from .mixins import (
    HELP_ASKED_META,
    EventsMixin,
    GlobalOptionsMixin,
    HandleResponseMixin,
    HelpRequestMixin,
    OutputEncodingMixin,
    StoreInMetaMixin,
)
from .mixins.events import EventHandler
from .output.exit_codes import ExitCode

_log = logging.getLogger(__name__)

CONFIG_ERROR_POLICIES = ("error", "warn")
_CONFIG_EXPLICIT = "pyclifer.config_explicit"
_CONFIG_REPORTED = "pyclifer.config_reported"
_CONFIG_PROBLEMS = "pyclifer.config_problems"
_BLANK_VALUES = (None, "")
_BLANK_SECTIONS = (None, "", [])
_EXPLICIT_SOURCES = (
    click_extra.ParameterSource.COMMANDLINE,
    click_extra.ParameterSource.ENVIRONMENT,
    click_extra.ParameterSource.PROMPT,
)
# Formats read from the file itself and not from its text: they may be binary.
_BINARY_FORMATS = (ConfigFormat.SQLITE, ConfigFormat.PLIST)


class _Failure(NamedTuple):
    """Why a configuration file cannot be used, and the exit code that says so."""

    cause: str
    exit_code: int


class _Problem(NamedTuple):
    """A section or a value of a configuration file that has the wrong shape.

    A blank section has nothing to report, so it expects nothing: it is only left out.
    """

    path: tuple[str, ...]
    expected: str | None

    @property
    def is_section(self) -> bool:
        """Whether a section is wrong, not the value of an option."""
        return self.expected in (None, "a table")

    @property
    def cause(self) -> str:
        """The key and the shape it should have."""
        return f"{'.'.join(self.path)} expects {self.expected}"


class _FoundFile(str):
    """Path of a file already found, searched as is and never read as a pattern."""


class PycliferOption(StoreInMetaMixin, click_extra.Option):
    """Custom Click Option that can be marked as global for propagation."""

    def __init__(
        self,
        *args: Any,
        is_global: bool = False,
        context: bool = False,
        show_in_subcommand_help: bool = True,
        **kwargs: Any,
    ) -> None:
        """Initialize the option.

        Args:
            *args: Positional arguments for click.Option.
            is_global: If True, this option will be propagated to subcommands.
            context: If True, this option feeds ctx.obj construction and is
                accepted at any position in the command chain.
            show_in_subcommand_help: If True, this option appears in subcommand help.
            **kwargs: Keyword arguments for click.Option.
        """
        self.is_global = is_global
        self.context = context
        self.show_in_subcommand_help = show_in_subcommand_help
        super().__init__(*args, **kwargs)

    def resolve_envvar_value(self, ctx: click_extra.Context) -> str | None:
        """Find the environment variable value, a global option using the one of the root.

        A global option is the same option in every command, so it has one variable name: the one
        of the root group (CLI_REGION for an application named cli), not one built from the path of
        the command that receives it (CLI_LEAF_REGION). Without this, the variable depended on how
        the help is drawn, because click-extra writes the name of the root onto the option and
        rich-click does not.

        Args:
            ctx: The context of the command that parses this option.

        Returns:
            The value of the variable, or None when it is not set.
        """
        if self.is_global and ctx.parent is not None:
            ctx = ctx.find_root()
        return super().resolve_envvar_value(ctx)


class PycliferTimerOption(TimerOption):
    """TimerOption integrated with pyclifer output format.

    Skips the text echo in json/yaml mode — timing data is injected directly
    into the Response by returns_response instead.
    """

    def init_timer(
        self, ctx: click_extra.Context, param: click_extra.Parameter, value: bool
    ) -> None:
        """Start the timer of this invocation and print it when its context closes."""
        if not value:
            return
        start_time = perf_counter()
        ctx.meta["click_extra.start_time"] = start_time
        # The option object is shared by every invocation of the application, so the
        # state of one run is bound to its closing callback and never stored on self.
        ctx.call_on_close(partial(self.print_timer, start_time, ctx))

    def print_timer(self, start_time: float, ctx: click_extra.Context) -> None:
        """Print elapsed time unless the output format is json or yaml.

        Output format is read at close time so that eager option processing
        order does not matter — meta is fully populated by then.

        Args:
            start_time: Value of perf_counter when the invocation started.
            ctx: Context of the invocation, used to read its output format.
        """
        output_format = ctx.find_root().meta.get("pyclifer.output_format", "table")
        if output_format in ("json", "yaml"):
            return
        elapsed = perf_counter() - start_time
        click_extra.echo(f"Execution time: {elapsed:.3f} seconds.")


class PycliferExtraGroup(
    OutputEncodingMixin,
    EventsMixin,
    HandleResponseMixin,
    HelpRequestMixin,
    GlobalOptionsMixin,
    click_extra.Group,
):
    """Custom group extending click-extra's Group that propagates global options.

    click_extra.Group was named ExtraGroup before click-extra 8.0.0; the pyclifer name
    keeps the historical Extra prefix to stay stable for existing users.
    """


class PycliferRichGroup(
    OutputEncodingMixin,
    EventsMixin,
    HandleResponseMixin,
    HelpRequestMixin,
    GlobalOptionsMixin,
    RichGroup,
):
    """Custom group based on rich-click that propagates global options."""


PycliferGroup = PycliferExtraGroup


_CONFIG_LOADED_EMITTED = "pyclifer.events.config_loaded"
"""ctx.meta key holding the command paths for which config.loaded was already emitted."""


class CustomConfigOption(StoreInMetaMixin, ConfigOption):
    """Custom ConfigOption to add support for /etc/<cli_name> on Linux systems.

    This class extends the default click-extra ConfigOption to include system-wide
    configuration directories following Linux conventions while maintaining
    cross-platform compatibility.
    """

    def __init__(
        self,
        *args: Any,
        is_global: bool = False,
        config_errors: str = "error",
        config_strict: bool = False,
        **kwargs: Any,
    ) -> None:
        """Initialize the custom config option.

        Args:
            *args: Positional arguments.
            is_global: If True, this option will be propagated to subcommands.
            config_errors: What an unusable discovered file does: "error" stops the command,
                "warn" leaves the file out with a warning. A file named directly to the option
                always stops the command. A pattern or a folder given to it takes the first
                usable file.
            config_strict: What a section or a value of the wrong shape concerns. False stops the
                commands that read it. True makes the whole file unusable, handled as
                config_errors says.
            **kwargs: Keyword arguments.

        Raises:
            ValueError: When config_errors is neither "error" nor "warn".
        """
        if config_errors not in CONFIG_ERROR_POLICIES:
            raise ValueError(f"config_errors must be 'error' or 'warn', got {config_errors!r}")
        self.is_global = is_global
        self.config_errors = config_errors
        self.config_strict = config_strict
        super().__init__(*args, **kwargs)

    def load_conf(
        self, ctx: click_extra.Context, param: click_extra.Parameter, path_pattern: Any
    ) -> None:
        """Load the configuration, then emit config.loaded on the owning group.

        Args:
            ctx: The context of the group that owns this option.
            param: The parameter being processed.
            path_pattern: The configuration path pattern, or the no-config sentinel.
        """
        ctx.meta[_CONFIG_EXPLICIT] = ctx.get_parameter_source(param.name) in _EXPLICIT_SOURCES
        try:
            super().load_conf(ctx, param, path_pattern)
        except click_extra.ClickException as error:
            if ctx.meta.get(HELP_ASKED_META):
                # The help and the version are answered whatever state the file is in.
                _log.warning(error.message)
                return
            # click-extra swallows this on a bare call: keep it for the group to report.
            ctx.meta[PENDING_ERROR_META] = error
            raise
        self._guard_wrong_shapes(ctx)
        if ctx.resilient_parsing or not isinstance(ctx.command, EventsMixin):
            return
        # A bare call can visit this option twice (click-extra preloads it to read
        # default subcommands), so each command path is emitted only once.
        emitted = ctx.meta.setdefault(_CONFIG_LOADED_EMITTED, set())
        if ctx.command_path in emitted:
            return
        try:
            ctx.command.emit(CONFIG_LOADED, ctx)
        except click_extra.ClickException as error:
            # click-extra swallows this on a bare call: keep it for the group to report.
            ctx.meta[PENDING_ERROR_META] = error
            raise
        emitted.add(ctx.command_path)

    def get_default(self, ctx, call=True):
        """Override get_default to fix rich-click help rendering.

        rich-click fetches the default with call=False during help generation,
        which returns the raw bound method. We intercept this and force
        evaluation to display the actual path cleanly.
        """
        default = super().get_default(ctx, call=call)
        if not call and callable(default):
            # noinspection PyBroadException
            try:
                return default()
            except Exception:  # rich-click may pass an unresolvable callable — swallow silently
                pass
        return default

    def default_pattern(self) -> str:
        """Generate the default configuration search pattern.

        Creates search patterns for configuration files, prioritizing Linux system
        directories when running on Linux platforms. Falls back to standard
        user configuration directories on other platforms.

        Patterns are joined with "|" so that wcmatch's SPLIT flag (active on
        click-extra's ConfigOption) treats each path as a separate glob target.

        Returns:
            The pipe-separated glob pattern covering all config locations.

        Raises:
            RuntimeError: If no click, context is available to determine CLI name.
        """
        all_patterns = self._get_all_config_patterns()

        if not all_patterns:
            return self._get_fallback_pattern()

        return "|".join(all_patterns)

    def search_and_read_file(
        self, pattern: str
    ) -> Iterator[tuple[Path | str | URL, str, str | None]]:
        """Search each pipe-separated sub-pattern in order to preserve priority.

        click-extra sorts the matches of a single pattern alphabetically, which would
        override the priority order built by default_pattern (system before user).
        Searching sub-patterns one at a time keeps that order. A value given to the option
        is not split, so the file applied is the one click-extra picks. Files that cannot be
        used are reported instead of being handed to click-extra, which would crash on them
        or skip them without a word.

        Args:
            pattern: Pipe-separated glob patterns, or a single pattern or URL.

        Yields:
            Triples of location, raw content and media type, in sub-pattern order.

        Raises:
            FileNotFoundError: When no sub-pattern matches any file.
            ClickException: When a file cannot be used and that stops the command.
        """
        explicit = self._given_by_the_user()
        found = False
        for sub_pattern in [pattern] if explicit else pattern.split("|"):
            for target in self._usable_targets(sub_pattern, explicit):
                try:
                    for result in super().search_and_read_file(target):
                        found = True
                        yield result
                except FileNotFoundError:
                    # This target matched nothing; the next one may still match.
                    continue
        if not found:
            raise FileNotFoundError(f"No file found matching {pattern}")

    def parent_patterns(self, pattern: str) -> Iterator[tuple[str | None, str]]:
        """Generate the folders to search and the file pattern to look for in each.

        A file already found is looked for in its own folder, under its escaped name.
        Escaping its whole path would turn it into another path for click-extra.

        Args:
            pattern: A location pattern, or a file already found.

        Yields:
            Pairs of search folder and file pattern.
        """
        if isinstance(pattern, _FoundFile):
            path = Path(pattern)
            yield str(path.parent), glob.escape(path.name)
            return
        yield from super().parent_patterns(pattern)

    @staticmethod
    def _given_by_the_user() -> bool:
        """Tell whether the location being read is a value given to the option."""
        ctx = get_current_context(silent=True)
        return ctx is not None and ctx.meta.get(_CONFIG_EXPLICIT, False)

    def _usable_targets(self, pattern: str, explicit: bool) -> Iterator[str]:
        """Yield what click-extra can safely read for one pattern."""
        found = [] if pattern.startswith(("http://", "https://")) else self._local_files(pattern)
        if not found:
            # A URL, a stream, a folder or nothing at all: click-extra keeps its own handling.
            yield pattern
            return
        files = []
        for path in found:
            if self._is_never_read(path):
                _log.debug(f"Ignoring configuration file {path}: no format matches its name.")
            else:
                files.append(path)
        if not files:
            # Passing the pattern on would make click-extra 9 read the files left out here.
            return
        # A pattern or a folder given to the option asks for the first usable file,
        # unlike a file named directly, which is the one the user wants.
        several = explicit and files != [Path(pattern).expanduser().resolve()]
        stops = not several and (explicit or self.config_errors == "error")
        skipped: list[tuple[Path, _Failure]] = []
        usable = False
        for path in files:
            failure = self._why_unusable(path)
            if failure is None:
                usable = True
                self._warn_unusable(skipped)
                yield _FoundFile(path)
            elif stops:
                raise self._unusable(path, failure)
            else:
                skipped.append((path, failure))
        if several and not usable:
            raise self._unusable(*skipped[0])
        self._warn_unusable(skipped)

    def _local_files(self, pattern: str) -> list[Path]:
        """Return the files matching a pattern, found and ordered as click-extra does."""
        files = []
        for root_dir, file_pattern in self.parent_patterns(pattern):
            base = Path(root_dir) if root_dir else Path()
            matches = glob.iglob(file_pattern, root_dir=root_dir, flags=self.search_pattern_flags)
            for match in sorted(matches):
                path = (base / match).resolve()
                if path.is_file():
                    files.append(path)
        return files

    def _formats_matching(self, name: str) -> list[ConfigFormat]:
        """Return the formats whose file patterns match a file name."""
        return [
            file_format
            for file_format, name_patterns in self.file_format_patterns.items()
            if fnmatch.fnmatch(name, name_patterns, flags=self.file_pattern_flags)
        ]

    def _is_never_read(self, path: Path) -> bool:
        """Tell whether click-extra leaves a file alone, such as a hidden one.

        It reads no file that no format matches, unless the file is empty. The
        patterns of the formats match no name starting with a dot.
        """
        return not self._formats_matching(path.name) and path.stat().st_size > 0

    def _why_unusable(self, path: Path) -> _Failure | None:
        """Return why a file cannot be used, or None when it can."""
        formats = self._formats_matching(path.name)
        content = ""
        try:
            if any(file_format not in _BINARY_FORMATS for file_format in formats):
                content = path.read_text(encoding="utf-8")
                blank = not content.strip()
            else:
                with path.open("rb"):
                    pass
                blank = path.stat().st_size == 0
        except UnicodeDecodeError:
            return _Failure("not valid UTF-8", ExitCode.INVALID_INPUT)
        except PermissionError as error:
            return _Failure(error.strerror or str(error), ExitCode.PERMISSION_DENIED)
        except OSError as error:
            return _Failure(error.strerror or str(error), ExitCode.ERROR)
        # Parsing INI or XML needs the parameters of the running command.
        if blank or not formats or get_current_context(silent=True) is None:
            return None
        # A file holding no setting parses to an empty table, which is not a failure.
        # The parent reading keeps the wrong shapes, which this class leaves out of its own.
        table = next(iter(super().parse_conf(content, formats=formats, location=path)), None)
        if table is not None:
            found = self._shape_problems(table)[1] if self.config_strict else []
            problems = [problem for problem in found if problem.expected]
            return _Failure(problems[0].cause, ExitCode.INVALID_INPUT) if problems else None
        names = [f.name for f in formats if f is not ConfigFormat.PYPROJECT_TOML]
        cause = f"not a valid {' or '.join(names)} configuration"
        return _Failure(cause, ExitCode.INVALID_INPUT)

    @classmethod
    def _unusable(cls, path: Path | str, failure: _Failure) -> click_extra.ClickException:
        """Build the error that stops the command on a file that cannot be used."""
        message = f"Cannot read the configuration file {path}: {failure.cause}."
        return cls._refused(message, failure.exit_code)

    @staticmethod
    def _refused(message: str, exit_code: int) -> click_extra.ClickException:
        """Build a Click error with its exit code."""
        error = click_extra.ClickException(message)
        error.exit_code = exit_code
        return error

    def _warn_unusable(self, skipped: list[tuple[Any, _Failure]]) -> None:
        """Warn about the files left out, then forget them."""
        ctx = get_current_context(silent=True)
        meta = ctx.meta if ctx is not None else {}
        # The same file can be searched twice in one run: warn about it once.
        reported = meta.setdefault(_CONFIG_REPORTED, set())
        for path, failure in skipped:
            if (path, failure.cause) not in reported:
                reported.add((path, failure.cause))
                _log.warning(self._unusable(path, failure).message)
        skipped.clear()

    def parse_conf(
        self, content: str, formats: Any, location: Any = None
    ) -> Iterator[dict[str, Any] | None]:
        """Parse a configuration, leaving out the sections and values of the wrong shape.

        What is left out is remembered, for the commands that read it to report.

        Args:
            content: The raw configuration.
            formats: The formats to try.
            location: Where the content comes from.

        Yields:
            The tables the parent class reads, without what has the wrong shape.
        """
        for table in super().parse_conf(content, formats=formats, location=location):
            nested, problems = self._shape_problems(table) if table else (table, [])
            # Keys written with dots stay as written unless something has to be left out.
            table = nested if problems else table
            for problem in problems:
                if problem.expected:
                    meta = get_current_context().meta
                    meta.setdefault(_CONFIG_PROBLEMS, {})[problem.path] = (location, problem)
                table = self._without(table, problem)
            yield table

    def load_ini_config(self, content: str) -> dict[str, Any]:
        """Parse an INI configuration, keeping as text a value that is not a list.

        click-extra 10 reads an option taking several values as a JSON list, and rejects the
        whole file without naming the key when it is not one. The value is kept as text: click
        splits it for an option with nargs, and the shape check reports what does not fit.

        Args:
            content: The raw INI configuration.

        Returns:
            The configuration as nested tables.

        Raises:
            ValueError: When the file is rejected for another reason.
        """
        try:
            return super().load_ini_config(content)
        except ValueError:
            # Deferred imports: only a rejected file needs them.
            from configparser import ConfigParser, ExtendedInterpolation
            from io import StringIO

            parser = ConfigParser(interpolation=ExtendedInterpolation())
            parser.read_string(content)
            single = {}
            for section in parser.sections():
                for key, value in parser.items(section, raw=True):
                    path = (*section.split("."), key)
                    if self._takes_several(path) and not value.lstrip().startswith("["):
                        single[path] = value
                        parser.remove_option(section, key)
            if not single:
                raise
            rest = StringIO()
            parser.write(rest)
            conf = super().load_ini_config(rest.getvalue())
            for path, value in single.items():
                table = conf
                for key in path[:-1]:
                    table = table.setdefault(key, {})
                table[path[-1]] = value
            return conf

    @staticmethod
    def _subcommand(ctx: click_extra.Context, command: Any, name: str) -> Any:
        """Return a subcommand of a command, or None when it has none of that name."""
        names = getattr(command, "list_commands", None)
        return command.get_command(ctx, name) if names and name in names(ctx) else None

    def _takes_several(self, path: tuple[str, ...]) -> bool:
        """Tell whether a key of the configuration names an option taking several values."""
        ctx = get_current_context()
        command = ctx.find_root().command
        for name in path[1:-1]:
            command = self._subcommand(ctx, command, name)
        params = getattr(command, "params", []) if path[0] == ctx.find_root().command.name else []
        return any(
            param.name == path[-1] and (param.multiple or param.nargs != 1) for param in params
        )

    def _shape_problems(self, conf: dict[str, Any]) -> tuple[dict[str, Any], list[_Problem]]:
        """Check the section of the application.

        Returns the configuration with its dotted section keys nested, and what has the
        wrong shape in it.
        """
        ctx = get_current_context(silent=True)
        if ctx is None:
            return conf, []
        root = ctx.find_root().command
        nested: dict[str, Any] = {}
        for key, value in conf.items():
            head, dot, rest = str(key).partition(".")
            if dot and head == root.name:
                key, value = head, {rest: value}
            self._merge(nested, key, value)
        if root.name not in nested:
            return conf, []
        nested[root.name] = self._nest_dotted_keys(ctx, root, nested[root.name])
        return nested, list(self._check_section(ctx, root, nested[root.name], (root.name,)))

    def _nest_dotted_keys(self, ctx: click_extra.Context, command: Any, section: Any) -> Any:
        """Write the dotted keys naming a subcommand as the tables click-extra reads them as."""
        if not isinstance(section, dict):
            return section
        nested: dict[str, Any] = {}
        for key, value in section.items():
            head, dot, rest = str(key).partition(".")
            if dot and self._subcommand(ctx, command, head) is not None:
                key, value = head, {rest: value}
            self._merge(nested, key, value)
        for name, value in nested.items():
            child = self._subcommand(ctx, command, name)
            if child is not None:
                nested[name] = self._nest_dotted_keys(ctx, child, value)
        return nested

    def _merge(self, table: dict[str, Any], key: Any, value: Any) -> None:
        """Add a key to a table, joining two sections and keeping a wrong one to report."""
        current = table.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            joined = dict(current)
            for name, item in value.items():
                self._merge(joined, name, item)
            table[key] = joined
        elif current in _BLANK_SECTIONS or not isinstance(value, dict):
            table[key] = value

    def _check_section(
        self, ctx: click_extra.Context, command: Any, section: Any, path: tuple[str, ...]
    ) -> Iterator[_Problem]:
        """Check the section of one command, then those of its subcommands."""
        if section in _BLANK_SECTIONS:
            yield _Problem(path, None)
            return
        if not isinstance(section, dict):
            yield _Problem(path, "a table")
            return
        params = {param.name: param for param in command.params}
        for key, value in section.items():
            child = self._subcommand(ctx, command, key)
            if child is not None and (isinstance(value, dict) or key not in params):
                yield from self._check_section(ctx, child, value, (*path, key))
            elif key in params and (expected := self._expected_shape(params[key], value)):
                yield _Problem((*path, key), expected)

    @staticmethod
    def _expected_shape(param: Any, value: Any) -> str | None:
        """Return the shape an option expects when a value does not have it."""
        if param.param_type_name != "option":
            return None
        if param.nargs == 1:
            if not param.multiple or value in _BLANK_VALUES or isinstance(value, list | tuple):
                return None
            return "a list"

        def fits(item: Any) -> bool:
            """Tell whether an item holds the number of values the option takes."""
            return isinstance(item, list | tuple) and len(item) == param.nargs

        if param.multiple:
            if value in _BLANK_VALUES or (
                isinstance(value, list | tuple) and all(map(fits, value))
            ):
                return None
            return f"a list of lists of {param.nargs} values"
        # click splits a text into the values of an option that takes several.
        if isinstance(value, str):
            value = param.type.split_envvar_value(value)
        return None if value is None or fits(value) else f"a list of {param.nargs} values"

    @staticmethod
    def _without(table: dict[str, Any], problem: _Problem) -> dict[str, Any]:
        """Return a copy of a configuration without what has the wrong shape."""
        result = dict(table)
        node = result
        for key in problem.path[:-1]:
            node[key] = dict(node[key])
            node = node[key]
        if problem.is_section:
            # An empty section, so the file does not look like it holds no setting.
            node[problem.path[-1]] = {}
        else:
            del node[problem.path[-1]]
        return result

    def _guard_wrong_shapes(self, ctx: click_extra.Context) -> None:
        """Make the commands that read a setting of the wrong shape report it.

        click reads a default when it parses the command using it, and calls it when it is a
        function: other commands run, and so does the help.
        """
        for location, problem in ctx.meta.pop(_CONFIG_PROBLEMS, {}).values():
            command = ctx.find_root().command
            names = problem.path[1:]
            if not problem.is_section:
                for name in names[:-1]:
                    command = self._subcommand(ctx, command, name)
                node: Any = next(p for p in command.params if p.name == names[-1])
            else:
                for name in names:
                    command = self._subcommand(ctx, command, name)
                node = self._params_tree(ctx, command)
            for name in reversed(names):
                node = {name: node}
            failure = _Failure(problem.cause, ExitCode.INVALID_INPUT)
            ctx.default_map = self._guard(ctx.default_map, node, location, failure)

    def _params_tree(self, ctx: click_extra.Context, command: Any) -> dict[str, Any]:
        """Return the parameters a configuration can set for a command and its subcommands."""
        tree: dict[str, Any] = {p.name: p for p in command.params if p.expose_value}
        names = getattr(command, "list_commands", None)
        for name in names(ctx) if names else []:
            tree[name] = self._params_tree(ctx, command.get_command(ctx, name))
        return tree

    def _guard(
        self, defaults: Any, tree: dict[str, Any], location: Any, failure: _Failure
    ) -> dict[str, Any]:
        """Return the defaults with a refusal in place of each parameter of the tree."""
        guarded = dict(defaults or {})
        for name, node in tree.items():
            if isinstance(node, dict):
                guarded[name] = self._guard(guarded.get(name), node, location, failure)
            else:
                guarded[name] = self._refusal(node, guarded, location, failure)
        return guarded

    def _refusal(
        self, param: Any, defaults: dict[str, Any], location: Any, failure: _Failure
    ) -> Callable[[], Any]:
        """Build the default that reports a setting of the wrong shape when it is read."""
        configured = param.name in defaults
        value = defaults.get(param.name)

        def read() -> Any:
            """Stop the command, or warn and return what applies without the setting."""
            if self.config_errors == "error":
                raise self._unusable(location, failure)
            self._warn_unusable([(location, failure)])
            applied = value if configured else param.default
            if callable(applied):
                applied = applied()
            return None if applied is click_extra.UNSET else applied

        return read

    def _read_explicit_conf(self, pattern: str) -> tuple[Any, Any]:
        """Read the location given to the option, raising an error when nothing loads from it.

        click-extra logs a line and exits instead, which leaves nothing to answer a
        structured output format with. This is its only private method overridden here:
        the three reasons it exits for come through it, in both supported versions.

        Args:
            pattern: The value given to the option.

        Returns:
            The location read and its configuration.

        Raises:
            ClickException: When no configuration can be loaded from the location.
        """
        try:
            location, conf = super()._read_explicit_conf(pattern)
        except FileNotFoundError:
            raise self._nothing_found(pattern) from None
        except OSError as error:
            # A URL that cannot be fetched: its reason says more than the whole error.
            reason = getattr(error, "reason", error)
            cause = getattr(reason, "strerror", None) or str(reason)
            raise self._unusable(pattern, _Failure(cause, ExitCode.ERROR)) from None
        except ValueError as error:
            # click-extra names the file holding no setting in this error.
            raise self._refused(str(error), ExitCode.INVALID_INPUT) from None
        if location is None:
            message = f"No configuration can be read from {pattern}."
            raise self._refused(message, ExitCode.INVALID_INPUT)
        return location, conf

    def _nothing_found(self, pattern: str) -> click_extra.ClickException:
        """Build the error for a location nothing was read from."""
        local = [] if pattern.startswith(("http://", "https://")) else self._local_files(pattern)
        unread = next((path for path in local if self._is_never_read(path)), None)
        if unread is not None:
            failure = _Failure("no format matches its name", ExitCode.INVALID_INPUT)
            return self._unusable(unread, failure)
        return self._refused(f"No configuration file found at {pattern}.", ExitCode.NOT_FOUND)

    def read_and_parse_conf(
        self, pattern: str
    ) -> tuple[Path | str | URL | None, dict[str, Any] | None]:
        """Read every matching file and deep-merge them, the last one winning.

        Sub-patterns are read in order, from the lowest to the highest priority
        (system before user), and the files of one directory are read in
        alphabetical order. Each file overrides the keys of the previous ones.

        Args:
            pattern: Pipe-separated glob patterns, or a single pattern or URL.

        Returns:
            The location of the highest priority file and the merged configuration.

        Raises:
            FileNotFoundError: When no file matches the pattern.
        """
        # Deferred import: keeps deepmerge off the startup path of every CLI.
        from deepmerge import always_merger

        layers = []
        for sub_pattern in pattern.split("|"):
            try:
                layers.extend(self.read_and_parse_all_conf(sub_pattern))
            except FileNotFoundError:
                # This location holds no file; the next one may still match.
                continue
        if not layers:
            # Nothing parseable: let click-extra raise or report blank files itself.
            return super().read_and_parse_conf(pattern)
        merged: dict[str, Any] = {}
        for _location, conf in layers:
            merged = always_merger.merge(merged, copy.deepcopy(conf))
        return layers[-1][0], merged

    def _get_extension_pattern(self) -> str:
        """Build a file extension pattern from supported formats.

        Creates a glob-compatible extension pattern from the configured
        formats, using either single extension or brace notation for
        multiple extensions.

        Returns:
            str: Extension pattern for glob matching (e.g., 'toml' or '{toml,yaml,json}').
        """
        extensions = []

        if self.file_format_patterns:
            patterns = unique(flatten(self.file_format_patterns.values()))
            # Keep only generic extensions (e.g., "*.toml" -> "toml")
            # and ignore specific file patterns like "pyproject.toml"
            extensions.extend(pat[2:] for pat in patterns if pat.startswith("*."))

        extensions = unique([ext for ext in extensions if ext])

        if not extensions:
            return "*"

        if len(extensions) == 1:
            return extensions[0]
        return f"{{{','.join(extensions)}}}"

    def _get_all_config_patterns(self) -> list[str]:
        """Get all configuration search patterns in priority order.

        Constructs file search patterns for different configuration locations
        based on the current platform and supported file formats.

        Returns:
            List of glob patterns for configuration file search, ordered by
            priority (system-wide first, then user-specific).

        Raises:
            RuntimeError: If no click, context is available to determine CLI name.
        """
        patterns = []

        ext_pattern = self._get_extension_pattern()

        try:
            ctx = get_current_context()
            cli_name = ctx.find_root().info_name
        except RuntimeError:
            # No click context available - this can happen during testing
            # or when called outside a click command context
            return []

        if not cli_name:
            return []

        if is_linux():
            system_config_dir = Path(f"/etc/{cli_name}")
            system_pattern = str(system_config_dir / f"*.{ext_pattern}")
            patterns.append(system_pattern)

        try:
            roaming = getattr(self, "roaming", False)
            force_posix = getattr(self, "force_posix", False)
            app_dir = Path(
                get_app_dir(cli_name, roaming=roaming, force_posix=force_posix)
            ).resolve()
            user_pattern = str(app_dir / f"*.{ext_pattern}")
            patterns.append(user_pattern)
        except (OSError, ValueError, TypeError) as e:
            # Handle specific exceptions that can be raised by get_app_dir or Path operations:
            # - OSError: File system-related errors (permissions, path issues, etc.)
            # - ValueError: Invalid arguments passed to get_app_dir or Path
            # - TypeError: Type-related issues with arguments
            logger = logging.getLogger(__name__)
            logger.debug(f"Failed to get user config directory: {e}")
            # Continue without user config pattern - system config may still work

        return patterns

    def _get_fallback_pattern(self) -> str:
        """Get a fallback configuration pattern when normal detection fails.

        Provides a basic configuration search pattern for cases where
        the click context is not available or CLI name cannot be determined.

        Returns:
            str: A basic configuration file search pattern.
        """
        ext_pattern = self._get_extension_pattern()
        return f"*.{ext_pattern}"


@dataclass
class GroupConfig:
    """Configuration settings for CLI groups and applications."""

    name: str | None = None
    auto_envvar_prefix: str | None = None
    show_envvar: bool = True

    # Feature flags
    add_config_option: bool = False
    # What a configuration file that cannot be used does: "error" or "warn".
    config_errors: str = "error"
    # Whether a section or a value of the wrong shape concerns the whole file, not only the
    # commands that read it.
    config_strict: bool = False
    add_verbosity_option: bool = False
    add_log_file_option: bool = False
    add_version_option: bool = False
    add_output_format_option: bool = False

    # Logging settings
    verbosity_default_level: str = "WARNING"
    use_rich_logging: bool = True
    enable_secrets_filter: bool = True

    # Log file settings
    log_file_default_level: str = "TRACE"
    log_file_rotation_when: str = "midnight"
    log_file_rotation_interval: int = 1
    log_file_rotation_backup_count: int = 7

    # Output format settings
    output_format_default: str = "table"
    # None inherits from the parent group, True enables, False protects the whole sub-tree.
    handle_response: bool | None = None
    timer: bool = False

    # Help formatting
    use_rich_help: bool = True
    rich_help_config: dict | str | RichHelpConfiguration | None = None

    # Error handling
    unhandled_exception_log_level: str = "error"

    # Exit codes
    exit_codes_class: type[ExitCode] = ExitCode

    # Switch stdout and stderr to UTF-8 when they do not speak it, unless the user set
    # PYTHONIOENCODING. Applied by app_group only.
    force_utf8_output: bool = True

    # Security
    sensitive_fields: list[str] = field(default_factory=list)
    # Also mask key=value pairs written inside the text of a log message (off by default).
    mask_free_text: bool = False
    # Also remove the root handlers pyclifer did not create (Sentry, syslog, caplog) when it
    # configures the console. Off by default: only its own console handler is replaced.
    replace_root_handlers: bool = False

    # Context construction
    context_factory: Callable[..., Any] | None = None

    # Context options help panel
    context_options_panel: str = "Context Options (anywhere-passable)"

    # Lifecycle events: event name -> handlers attached to the group
    on: dict[str, list[EventHandler]] | None = None
