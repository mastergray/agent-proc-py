"""Structured errors for the token metric component."""

from types import MappingProxyType

from .._errors import _StructuredError


class LLMTokenMetricError(_StructuredError):
    """An invalid token measurement."""

    TYPES = MappingProxyType({"INVALID_COUNT": 1001})
