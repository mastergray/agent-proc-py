"""Structured errors for the template component."""

from types import MappingProxyType

from .._errors import _StructuredError


class LLMPromptTemplateError(_StructuredError):
    """An invalid template or an unresolved placeholder."""

    TYPES = MappingProxyType({"INVALID_OPTIONS": 1001, "TEMPLATE_VALUE_NOT_FOUND": 1002})
