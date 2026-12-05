"""Codex CLI argument profiles and runner adapter."""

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
from ._stream import _CodexEventSession
from .types import CodexRunnerConfig


class CodexRunner(LLMRunner):
    """Run Codex non-interactively, with a read-only sandbox by default."""

    DEFAULT_ARGS = ("exec", "--ephemeral", "--sandbox", "read-only", "--color", "never")

    def __init__(self, config: LLMRunnerConfig | None = None) -> None:
        config = config if config is not None else CodexRunnerConfig()
        if isinstance(config, CodexRunnerConfig) and config.model is not None:
            model = config.model
            if not isinstance(model, str) or not model.strip():
                raise LLMRunnerError("INVALID_OPTIONS", "Expected a nonempty Codex model name", {"model": model})
            config = replace(config, args=("--model", model, *_copy_args(config.args, "args")))
        super().__init__(config)

    @classmethod
    def init(cls, config: LLMRunnerConfig | None = None) -> Self:
        return cls(config)

    def _profile_args(self, mode: LLMRunnerStreamMode | None) -> tuple[str, ...]:
        profile = super()._profile_args(mode)
        if mode == "events" and "--json" not in profile:
            return profile[:1] + ("--json",) + profile[1:]
        return profile

    def _stream_session(
        self, mode: LLMRunnerStreamMode, handler: LLMRunnerStreamHandler | None
    ) -> _StreamSession | None:
        if mode == "events":
            return _CodexEventSession(self._stream_source(), handler)
        return super()._stream_session(mode, handler)

    def _prompt_args(self, prompt: str) -> tuple[str, ...]:
        return "--", prompt
