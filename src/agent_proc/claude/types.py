"""Claude Code configuration and structured event."""

from __future__ import annotations

from dataclasses import dataclass

from ..runner import LLMRunnerConfig, LLMRunnerStreamEvent


@dataclass(frozen=True, slots=True)
class ClaudeRunnerConfig(LLMRunnerConfig):
    """Claude Code options with an optional model name or alias."""

    command: str = "claude"
    model: str | None = None


@dataclass(frozen=True, slots=True)
class ClaudeRunnerEvent(LLMRunnerStreamEvent):
    """A parsed Claude Code stream-json event with its original payload."""

    payload: object
    type: str | None = None
