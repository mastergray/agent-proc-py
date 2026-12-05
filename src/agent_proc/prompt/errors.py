"""Structured errors for the prompt component."""

from types import MappingProxyType

from .._errors import _StructuredError


class LLMPromptError(_StructuredError):
    """Invalid prompt options or a failed construction operation."""

    TYPES = MappingProxyType({
        "INVALID_OPTIONS": 1001,
        "TEMPLATE_VALUE_NOT_FOUND": 1002,
        "READ_FAILED": 1003,
        "UNKNOWN_OPERATION": 1004,
    })
