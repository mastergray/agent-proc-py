"""Structured errors for runners, prompt construction, and agent registration."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import json
import sys
from types import MappingProxyType
from typing import ClassVar, Self


class _StructuredError(Exception):
    """A failure with a stable type, numeric code, and diagnostic data."""

    TYPES: ClassVar[Mapping[str, int]]

    def __init__(
        self, type_name: str, message: str, data: Mapping[str, object] | None = None
    ) -> None:
        if type_name not in self.TYPES:
            raise ValueError(f"Unknown {type(self).__name__} type: {type_name!r}")
        super().__init__(message)
        self.type = type_name
        self.code = self.TYPES[type_name]
        self.data: Mapping[str, object] = MappingProxyType(dict(data or {}))

    def log(self, formatter: Callable[[Self], str] | None = None) -> str:
        """Write the diagnostics to stderr and return the same text."""
        if formatter is not None:
            output = formatter(self)
        else:
            output = json.dumps(
                {"name": type(self).__name__, "type": self.type, "code": self.code,
                 "message": str(self), "data": dict(self.data)},
                default=str,
            )
        print(output, file=sys.stderr)
        return output


class LLMRunnerError(_StructuredError):
    """Invalid runner options or a subprocess failure."""

    TYPES = MappingProxyType({"INVALID_OPTIONS": 1001, "COMMAND_NOT_FOUND": 1002, "COMMAND_FAILED": 1003})


class LLMTokenMetricError(_StructuredError):
    """An invalid token measurement."""

    TYPES = MappingProxyType({"INVALID_COUNT": 1001})


class LLMPromptError(_StructuredError):
    """Invalid prompt options or a failed construction operation."""

    TYPES = MappingProxyType({
        "INVALID_OPTIONS": 1001,
        "TEMPLATE_VALUE_NOT_FOUND": 1002,
        "READ_FAILED": 1003,
        "UNKNOWN_OPERATION": 1004,
    })


class LLMPromptTemplateError(_StructuredError):
    """An invalid template or an unresolved placeholder."""

    TYPES = MappingProxyType({"INVALID_OPTIONS": 1001, "TEMPLATE_VALUE_NOT_FOUND": 1002})


class AgentProcError(_StructuredError):
    """A duplicate or missing entry in an agent's registries."""

    TYPES = MappingProxyType({
        "RUNNER_ALREADY_BOUND": 1001,
        "PROMPT_ALREADY_BOUND": 1002,
        "UNKNOWN_RUNNER": 1003,
        "UNKNOWN_PROMPT": 1004,
    })
