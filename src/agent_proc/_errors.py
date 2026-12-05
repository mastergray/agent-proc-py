"""Shared implementation for typed Agent Proc errors."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Mapping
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
