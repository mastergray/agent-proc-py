"""Deferred sources and the transforms applied by a prompt pipeline."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

from ..template import (
    LLMPromptTemplate,
    LLMPromptTemplateConfig,
    LLMPromptTemplateOptions,
)
from .errors import LLMPromptError
from .types import _PromptRunner, _TemplateValues, _Transform


@dataclass(frozen=True, slots=True)
class _PromptSource:
    """Supply literal text or a path whose contents are read on each render.

    File operations convert their argument to a Path when registered. A
    string here is always literal text, even if it looks like a path.
    """

    value: str | Path

    async def read(self) -> str:
        """Resolve the source without blocking the event loop on file I/O."""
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
class _PromptOperation:
    """Either transform the prompt so far or append a transformed source.

    Without a source, the transform receives the accumulated text and
    replaces it. With a source, it receives just that source's text and
    appends the result. This covers the plain, text, and file variants of
    summarizing, truncating, and applying a template.
    """

    transform: _Transform
    source: _PromptSource | None

    async def resolve(self, accumulated: str, runner: _PromptRunner) -> str:
        """Return the accumulated prompt after applying this operation."""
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
    # Snapshot values now, but defer delimiter validation until rendering.
    config = LLMPromptTemplateConfig(
        values=dict(values) if values is not None else {},
        delimiter=options.delimiter,
        strict=options.strict,
    )

    async def apply_template(text: str, _runner: _PromptRunner) -> str:
        # Validate the template only when the operation runs.
        return LLMPromptTemplate(config).apply(text)

    return apply_template
