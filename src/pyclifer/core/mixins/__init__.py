"""Mixins module providing reusable functionalities for CLI contexts."""

from .cli import HELP_ASKED_META, GlobalOptionsMixin, HelpRequestMixin, StoreInMetaMixin
from .encoding import (
    OutputEncodingMixin,
    apply_output_encoding,
    describe_encoding_error,
    discard_refused_output,
)
from .events import EventsMixin
from .output import OutputFormatMixin
from .response import HandleResponseMixin
from .rich import RichHelpersMixin

__all__ = [
    "HELP_ASKED_META",
    "EventsMixin",
    "GlobalOptionsMixin",
    "HandleResponseMixin",
    "HelpRequestMixin",
    "OutputEncodingMixin",
    "OutputFormatMixin",
    "RichHelpersMixin",
    "StoreInMetaMixin",
    "apply_output_encoding",
    "describe_encoding_error",
    "discard_refused_output",
]
