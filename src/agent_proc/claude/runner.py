"""Claude Code argument profiles and runner adapter."""

from __future__ import annotations

from dataclasses import replace
from typing import Self

from ..runner import (
    LLMRunner,
    LLMRunnerConfig,
    LLMRunnerError,
    LLMRunnerStreamHandler,
    LLMRunnerStreamMode,
)
from ..runner._stream import _StreamSession
from ..runner.runner import _copy_args
from ._stream import _ClaudeEventSession
from .types import ClaudeRunnerConfig


class ClaudeRunner(LLMRunner):
    """Run Claude Code in non-interactive text or structured event mode."""

    DEFAULT_ARGS = ("--safe-mode", "--print", "--output-format", "text")
    _EVENT_ARGS = ("--safe-mode", "--print", "--output-format", "stream-json", "--verbose")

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

    def _profile_args(self, mode: LLMRunnerStreamMode | None) -> tuple[str, ...]:
        return self._EVENT_ARGS if mode == "events" else super()._profile_args(mode)

    def _stream_session(
        self, mode: LLMRunnerStreamMode, handler: LLMRunnerStreamHandler | None
    ) -> _StreamSession | None:
        if mode == "events":
            return _ClaudeEventSession(self._stream_source(), handler)
        return super()._stream_session(mode, handler)

    def _prompt_args(self, prompt: str) -> tuple[str, ...]:
        # A prompt beginning with "-" must not become a CLI option.
        return "--", prompt
