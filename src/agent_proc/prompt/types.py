"""Prompt options and the typed runner and operation interfaces."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from os import PathLike
from typing import Protocol, TypeAlias

from ..runners import LLMRunnerResult, LLMRunnerRunConfig
from ..template.types import TemplateValue


class _PromptRunner(Protocol):
    """The runner methods a prompt pipeline needs, including for mocks."""

    async def run(self, prompt: str, config: LLMRunnerRunConfig | None = None) -> LLMRunnerResult: ...

    async def summarize(self, text: str) -> str: ...

    async def token_count(self, text: str) -> int: ...


_Transform: TypeAlias = Callable[[str, _PromptRunner], Awaitable[str]]
_TemplateValues: TypeAlias = Mapping[str, TemplateValue]
_Path: TypeAlias = str | PathLike[str]


@dataclass(frozen=True, slots=True)
class LLMPromptOptions:
    """Opt in to reusing rendered prompt text, never the runner's response."""

    cache: bool = False
