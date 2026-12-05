"""Public prompt builder and rendered-text cache lifecycle."""

from __future__ import annotations

from pathlib import Path
from typing import Self

from ..runners import LLMRunnerResult, LLMRunnerRunConfig
from ..template import LLMPromptTemplateOptions
from ._operations import (
    _identity,
    _PromptOperation,
    _PromptSource,
    _summarize,
    _template_with,
    _truncate_to,
)
from .errors import LLMPromptError
from .types import LLMPromptOptions, _Path, _PromptRunner, _TemplateValues, _Transform


class LLMPrompt:
    """Record operations now and resolve them in order when run is awaited.

    The supplied runner handles any summaries or token measurements during
    rendering, then receives the finished prompt. A joined prompt renders
    with the same runner but does not make a separate final request.
    """

    def __init__(self, text: str = "", config: LLMPromptOptions | None = None) -> None:
        self._operations: list[_PromptOperation] = []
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
        return self._add(_identity, _PromptSource(text))

    def append_file(self, path: _Path) -> Self:
        """Append UTF-8 text read from a file at render time."""
        return self._add(_identity, _PromptSource(Path(path)))

    def summarize(self) -> Self:
        """Replace the prompt so far with a summary."""
        return self._add(_summarize)

    def summarize_text(self, text: str) -> Self:
        """Append a summary of the supplied text."""
        return self._add(_summarize, _PromptSource(text))

    def summarize_file(self, path: _Path) -> Self:
        """Append a summary of a file's contents."""
        return self._add(_summarize, _PromptSource(Path(path)))

    def truncate(self, max_tokens: int) -> Self:
        """Limit the accumulated prompt to the specified estimated token count."""
        return self._add(_truncate_to(max_tokens))

    def truncate_text(self, text: str, max_tokens: int) -> Self:
        """Append a prefix of the supplied text within the token budget."""
        return self._add(_truncate_to(max_tokens), _PromptSource(text))

    def truncate_file(self, path: _Path, max_tokens: int) -> Self:
        """Append a prefix of a file's contents within the token budget."""
        return self._add(_truncate_to(max_tokens), _PromptSource(Path(path)))

    def apply_template(
        self, values: _TemplateValues | None = None, options: LLMPromptTemplateOptions | None = None
    ) -> Self:
        """Apply placeholders to the prompt accumulated so far."""
        return self._add(_template_with(values, options))

    def apply_template_text(
        self, text: str, values: _TemplateValues | None = None, options: LLMPromptTemplateOptions | None = None
    ) -> Self:
        """Apply placeholders to supplied text and append it."""
        return self._add(_template_with(values, options), _PromptSource(text))

    def apply_template_file(
        self, path: _Path, values: _TemplateValues | None = None, options: LLMPromptTemplateOptions | None = None
    ) -> Self:
        """Apply placeholders to a file's text and append it."""
        return self._add(_template_with(values, options), _PromptSource(Path(path)))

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

    def _add(self, transform: _Transform, source: _PromptSource | None = None) -> Self:
        self._operations.append(_PromptOperation(transform, source))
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
