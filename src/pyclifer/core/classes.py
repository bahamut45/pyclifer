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
    EventsMixin,
    GlobalOptionsMixin,
    HandleResponseMixin,
    OutputEncodingMixin,
    StoreInMetaMixin,
)
from .mixins.events import EventHandler
from .output.exit_codes import ExitCode

_log = logging.getLogger(__name__)

CONFIG_ERROR_POLICIES = ("error", "warn")
_CONFIG_EXPLICIT = "pyclifer.config_explicit"
_CONFIG_REPORTED = "pyclifer.config_reported"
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
    OutputEncodingMixin, EventsMixin, HandleResponseMixin, GlobalOptionsMixin, click_extra.Group
):
    """Custom group extending click-extra's Group that propagates global options.

    click_extra.Group was named ExtraGroup before click-extra 8.0.0; the pyclifer name
    keeps the historical Extra prefix to stay stable for existing users.
    """


class PycliferRichGroup(
    OutputEncodingMixin, EventsMixin, HandleResponseMixin, GlobalOptionsMixin, RichGroup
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
        self, *args: Any, is_global: bool = False, config_errors: str = "error", **kwargs: Any
    ) -> None:
        """Initialize the custom config option.

        Args:
            *args: Positional arguments.
            is_global: If True, this option will be propagated to subcommands.
            config_errors: What an unusable discovered file does: "error" stops the command,
                "warn" leaves the file out with a warning. A file named directly to the option
                always stops the command. A pattern or a folder given to it takes the first
                usable file.
            **kwargs: Keyword arguments.

        Raises:
            ValueError: When config_errors is neither "error" nor "warn".
        """
        if config_errors not in CONFIG_ERROR_POLICIES:
            raise ValueError(f"config_errors must be 'error' or 'warn', got {config_errors!r}")
        self.is_global = is_global
        self.config_errors = config_errors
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
            # click-extra swallows this on a bare call: keep it for the group to report.
            ctx.meta[PENDING_ERROR_META] = error
            raise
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
        tables = self.parse_conf(content, formats=formats, location=path)
        if next(iter(tables), None) is not None:
            return None
        names = [f.name for f in formats if f is not ConfigFormat.PYPROJECT_TOML]
        cause = f"not a valid {' or '.join(names)} configuration"
        return _Failure(cause, ExitCode.INVALID_INPUT)

    @staticmethod
    def _unusable(path: Path, failure: _Failure) -> click_extra.ClickException:
        """Build the error that stops the command on a file that cannot be used."""
        message = f"Cannot read the configuration file {path}: {failure.cause}."
        error = click_extra.ClickException(message)
        error.exit_code = failure.exit_code
        return error

    def _warn_unusable(self, skipped: list[tuple[Path, _Failure]]) -> None:
        """Warn about the files left out, then forget them."""
        ctx = get_current_context(silent=True)
        meta = ctx.meta if ctx is not None else {}
        # The same file can be searched twice in one run: warn about it once.
        reported = meta.setdefault(_CONFIG_REPORTED, set())
        for path, failure in skipped:
            if path not in reported:
                reported.add(path)
                _log.warning(self._unusable(path, failure).message)
        skipped.clear()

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
