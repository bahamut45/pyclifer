"""Context class"""

import sys

import click_extra
from rich.console import Console

from pyclifer.core.mixins import OutputFormatMixin, RichHelpersMixin


class ContextException(Exception):
    """Base exception for context-specific errors in the application."""


class BaseContext(RichHelpersMixin, OutputFormatMixin):
    """BaseContext class initializes state and combines output and rich helpers for CLI commands."""

    _output_format: str | None = None

    def __init__(self) -> None:
        """Initialize the context with a console and detect TTY mode."""
        self.console = Console()
        self.is_atty = sys.stdout.isatty()
        self.output_format = None

    @property
    def output_format(self) -> str | None:
        """Return the output format of the running command.

        A value set on the context wins. Without one, this is the format given by
        --output-format, or the default format of the application.

        Returns:
            The format name, or None outside a command.
        """
        if self._output_format is not None:
            return self._output_format
        ctx = click_extra.get_current_context(silent=True)
        return ctx.meta.get("pyclifer.output_format") if ctx else None

    @output_format.setter
    def output_format(self, value: str | None) -> None:
        """Set the output format, whatever the command line says.

        Args:
            value: The format name, or None to follow the command line again.
        """
        self._output_format = value

    @property
    def click(self) -> click_extra.Context:
        """Return the current Click context.

        Provides access to the full Click context (meta, params, info_name, etc.)
        from any BaseContext subclass without importing Click in command files.

        Returns:
            The active Click context for the running command.
        """
        return click_extra.get_current_context()
