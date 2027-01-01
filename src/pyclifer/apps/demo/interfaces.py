"""Renderer and interface for the Demo app."""

from __future__ import annotations

from pyclifer import BaseInterface, BaseRenderer, OperationResult  # noqa: F401 - for new commands

from .models import Demo


class DemoRenderer(BaseRenderer):
    """Output renderer for Demo commands."""

    model_class = Demo
    columns = ["item", "success", "message"]
    success_message = "Demo operation completed."
    failure_message = "Demo operation failed."


class DemoInterface(BaseInterface):
    """Interface for Demo business logic."""

    renderers = {
        # --- renderers --- (used by `pyclifer project add command` — do not remove)
    }

    # --- commands --- (used by `pyclifer project add command` — do not remove)
