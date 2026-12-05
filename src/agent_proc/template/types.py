"""Value, delimiter, and strictness settings for templates."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TypeAlias

TemplateValue: TypeAlias = str | int | float
_DEFAULT_DELIMITER = ("[[", "]]")


@dataclass(frozen=True, slots=True)
class LLMPromptTemplateOptions:
    """Rendering options for applying a template in a prompt pipeline."""

    delimiter: tuple[str, str] = _DEFAULT_DELIMITER
    strict: bool = True


@dataclass(frozen=True, slots=True)
class LLMPromptTemplateConfig:
    """Values and rendering options for a standalone template."""

    values: Mapping[str, TemplateValue] = field(default_factory=dict)
    delimiter: tuple[str, str] = _DEFAULT_DELIMITER
    strict: bool = True
