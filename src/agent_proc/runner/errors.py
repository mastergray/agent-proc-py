"""Structured errors for the runner component."""

from types import MappingProxyType

from .._errors import _StructuredError


class LLMRunnerError(_StructuredError):
    """Invalid runner options or a subprocess failure."""

    TYPES = MappingProxyType({"INVALID_OPTIONS": 1001, "COMMAND_NOT_FOUND": 1002, "COMMAND_FAILED": 1003})
