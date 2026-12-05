"""Literal placeholder substitution with optional strict lookup."""

from __future__ import annotations

import re
from collections.abc import Mapping
from types import MappingProxyType
from typing import Self

from .errors import LLMPromptTemplateError
from .types import _DEFAULT_DELIMITER, LLMPromptTemplateConfig, TemplateValue


class LLMPromptTemplate:
    """Apply a snapshot of placeholder values to any input text."""

    DEFAULT_DELIMITER = _DEFAULT_DELIMITER

    def __init__(self, config: LLMPromptTemplateConfig | None = None) -> None:
        config = config if config is not None else LLMPromptTemplateConfig()
        delimiter = config.delimiter
        if (
            not isinstance(delimiter, (tuple, list))
            or len(delimiter) != 2
            or not all(isinstance(marker, str) and marker for marker in delimiter)
            or delimiter[0] == delimiter[1]
        ):
            raise LLMPromptTemplateError(
                "INVALID_OPTIONS", "Expected two distinct, nonempty delimiter strings", {"delimiter": delimiter}
            )
        values = dict(config.values)
        for key, value in values.items():
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                raise LLMPromptTemplateError("INVALID_OPTIONS", "Invalid template value", {"key": key})
        self._values: Mapping[str, TemplateValue] = MappingProxyType(values)
        self._strict = config.strict
        opening, closing = delimiter
        # Delimiters are literals. Only the text between them is captured as a key.
        self._pattern = re.compile(re.escape(opening) + "(.*?)" + re.escape(closing), re.DOTALL)

    @classmethod
    def init(cls, config: LLMPromptTemplateConfig | None = None) -> Self:
        return cls(config)

    def apply(self, text: str) -> str:
        """Replace known placeholders without rescanning inserted values."""
        return self._pattern.sub(self._replace, text)

    def _replace(self, match: re.Match[str]) -> str:
        key = match[1]
        if key in self._values:
            return str(self._values[key])
        if self._strict:
            raise LLMPromptTemplateError("TEMPLATE_VALUE_NOT_FOUND", f"Missing template key {key!r}", {"key": key})
        return match[0]
