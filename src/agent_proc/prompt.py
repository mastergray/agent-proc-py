"""Deferred prompt composition with optional rendered-text caching."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from os import PathLike
from pathlib import Path
from typing import Protocol, Self, TypeAlias

from .errors import LLMPromptError
from .runner import LLMRunnerResult, LLMRunnerRunConfig
from .template import LLMPromptTemplate, LLMPromptTemplateConfig, LLMPromptTemplateOptions, TemplateValue


class _PromptRunner(Protocol):
    async def run(self, prompt: str, config: LLMRunnerRunConfig | None = None) -> LLMRunnerResult: ...

    async def summarize(self, text: str) -> str: ...

    async def token_count(self, text: str) -> int: ...


_Transform: TypeAlias = Callable[[str, _PromptRunner], Awaitable[str]]
_TemplateValues: TypeAlias = Mapping[str, TemplateValue]
_Path: TypeAlias = str | PathLike[str]


@dataclass(frozen=True, slots=True)
class LLMPromptOptions:
    """Options shared across renderings of a prompt."""

    cache: bool = False


@dataclass(frozen=True, slots=True)
class _Input:
    """Literal text or a file to read when resolving the pipeline."""

    value: str | Path

    async def read(self) -> str:
        if isinstance(self.value, str):
            return self.value
        try:
            # Read bytes to preserve the file's original line endings.
            return (await asyncio.to_thread(self.value.read_bytes)).decode("utf-8")
        except (OSError, UnicodeError) as cause:
            raise LLMPromptError(
                "READ_FAILED", f"Could not read prompt file {self.value}", {"path": self.value, "cause": cause}
            ) from cause


@dataclass(frozen=True, slots=True)
class _Operation:
    transform: _Transform
    source: _Input | None

    async def resolve(self, accumulated: str, runner: _PromptRunner) -> str:
        if self.source is None:
            return await self.transform(accumulated, runner)
        return accumulated + await self.transform(await self.source.read(), runner)


async def _identity(text: str, _runner: _PromptRunner) -> str:
    return text


async def _summarize(text: str, runner: _PromptRunner) -> str:
    return await runner.summarize(text)


def _truncate_to(max_tokens: int) -> _Transform:
    if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens < 0:
        raise LLMPromptError(
            "INVALID_OPTIONS", "max_tokens must be a nonnegative integer", {"max_tokens": max_tokens}
        )

    async def truncate(text: str, runner: _PromptRunner) -> str:
        if max_tokens == 0:
            return ""
        # A prefix-monotone metric lets us binary-search on whole Python characters.
        low, high = 0, len(text)
        while low < high:
            middle = (low + high + 1) // 2
            if await runner.token_count(text[:middle]) <= max_tokens:
                low = middle
            else:
                high = middle - 1
        return text[:low]

    return truncate


def _template_with(values: _TemplateValues | None, options: LLMPromptTemplateOptions | None) -> _Transform:
    options = options if options is not None else LLMPromptTemplateOptions()
    config = LLMPromptTemplateConfig(
        values=dict(values) if values is not None else {},
        delimiter=options.delimiter,
        strict=options.strict,
    )

    async def apply_template(text: str, _runner: _PromptRunner) -> str:
        # Validate the template only when the operation runs.
        return LLMPromptTemplate(config).apply(text)

    return apply_template


class LLMPrompt:
    """Compose reusable prompt operations without binding to a runner."""

    def __init__(self, text: str = "", config: LLMPromptOptions | None = None) -> None:
        self._operations: list[_Operation] = []
        self._cache_enabled = config is not None and config.cache
        self._cached_text: str | None = None
        self._cache_generation = 0
        if text:
            self.append(text)

    @classmethod
    def init(cls, text: str = "", config: LLMPromptOptions | None = None) -> Self:
        return cls(text, config)

    def append(self, text: str) -> Self:
        """Append literal text."""
        return self._add(_identity, _Input(text))

    def append_file(self, path: _Path) -> Self:
        """Append UTF-8 text read from a file at render time."""
        return self._add(_identity, _Input(Path(path)))

    def summarize(self) -> Self:
        """Replace the prompt so far with a summary."""
        return self._add(_summarize)

    def summarize_text(self, text: str) -> Self:
        """Append a summary of the supplied text."""
        return self._add(_summarize, _Input(text))

    def summarize_file(self, path: _Path) -> Self:
        """Append a summary of a file's contents."""
        return self._add(_summarize, _Input(Path(path)))

    def truncate(self, max_tokens: int) -> Self:
        """Limit the accumulated prompt to the specified estimated token count."""
        return self._add(_truncate_to(max_tokens))

    def truncate_text(self, text: str, max_tokens: int) -> Self:
        """Append a prefix of the supplied text within the token budget."""
        return self._add(_truncate_to(max_tokens), _Input(text))

    def truncate_file(self, path: _Path, max_tokens: int) -> Self:
        """Append a prefix of a file's contents within the token budget."""
        return self._add(_truncate_to(max_tokens), _Input(Path(path)))

    def apply_template(
        self, values: _TemplateValues | None = None, options: LLMPromptTemplateOptions | None = None
    ) -> Self:
        """Apply placeholders to the prompt accumulated so far."""
        return self._add(_template_with(values, options))

    def apply_template_text(
        self, text: str, values: _TemplateValues | None = None, options: LLMPromptTemplateOptions | None = None
    ) -> Self:
        """Apply placeholders to supplied text and append it."""
        return self._add(_template_with(values, options), _Input(text))

    def apply_template_file(
        self, path: _Path, values: _TemplateValues | None = None, options: LLMPromptTemplateOptions | None = None
    ) -> Self:
        """Apply placeholders to a file's text and append it."""
        return self._add(_template_with(values, options), _Input(Path(path)))

    def join(self, other: LLMPrompt) -> Self:
        """Append another pipeline's rendered text using the same runner."""

        async def append_rendered(text: str, runner: _PromptRunner) -> str:
            return text + await other._render(runner)

        return self._add(append_rendered)

    async def run(self, runner: _PromptRunner, config: LLMRunnerRunConfig | None = None) -> LLMRunnerResult:
        """Resolve the operations and run the resulting prompt."""
        return await runner.run(await self._render(runner), config)

    def reset_cache(self) -> Self:
        """Discard cached text without cancelling renders already in progress."""
        if not self._cache_enabled:
            raise LLMPromptError("INVALID_OPTIONS", "Prompt caching is disabled")
        self._cached_text = None
        self._cache_generation += 1
        return self

    def _add(self, transform: _Transform, source: _Input | None = None) -> Self:
        self._operations.append(_Operation(transform, source))
        return self

    async def _render(self, runner: _PromptRunner) -> str:
        if self._cached_text is not None:
            return self._cached_text
        generation = self._cache_generation
        text = ""
        # Rendering may suspend between operations. Later edits belong to later renders.
        for operation in tuple(self._operations):
            text = await operation.resolve(text, runner)
        # A render started before reset can still return but cannot repopulate the cache.
        if self._cache_enabled and generation == self._cache_generation:
            self._cached_text = text
        return text
