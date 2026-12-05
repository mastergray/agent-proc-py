"""Buffered Claude Code adapter."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Self

from .errors import LLMRunnerError
from .runner import LLMRunner, LLMRunnerConfig, _copy_args


@dataclass(frozen=True, slots=True)
class ClaudeRunnerConfig(LLMRunnerConfig):
    """Claude Code options with an optional model name or alias."""

    command: str = "claude"
    model: str | None = None


class ClaudeRunner(LLMRunner):
    """Run Claude Code in non-interactive, buffered text mode."""

    DEFAULT_ARGS = ("--safe-mode", "--print", "--output-format", "text")

    def __init__(self, config: LLMRunnerConfig | None = None) -> None:
        config = config if config is not None else ClaudeRunnerConfig()
        if isinstance(config, ClaudeRunnerConfig) and config.model is not None:
            model = config.model
            if not isinstance(model, str) or not model.strip():
                raise LLMRunnerError("INVALID_OPTIONS", "Expected a nonempty Claude model name", {"model": model})
            # Keep constructor and per-run overrides after the selected model.
            config = replace(config, args=("--model", model, *_copy_args(config.args, "args")))
        super().__init__(config)

    @classmethod
    def init(cls, config: LLMRunnerConfig | None = None) -> Self:
        return cls(config)

    def _prompt_args(self, prompt: str) -> tuple[str, ...]:
        # A prompt beginning with "-" must not become a CLI option.
        return "--", prompt
