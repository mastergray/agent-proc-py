"""Codex CLI configuration and structured event."""

from __future__ import annotations

from dataclasses import dataclass

from ..runner import LLMRunnerConfig, LLMRunnerStreamEvent


@dataclass(frozen=True, slots=True)
class CodexRunnerConfig(LLMRunnerConfig):
    """Codex CLI options with an optional model ID."""

    command: str = "codex"
    model: str | None = None


@dataclass(frozen=True, slots=True)
class CodexRunnerEvent(LLMRunnerStreamEvent):
    """An event decoded from Codex stdout, with its original JSON payload."""

    payload: object
    type: str | None = None
