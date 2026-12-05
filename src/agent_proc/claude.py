"""Claude Code adapter for buffered text and structured streaming."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Self, cast

from .errors import LLMRunnerError
from .events import (
    LLMRunnerStreamEvent, LLMRunnerStreamHandler, LLMRunnerStreamMode, _JsonLineSession, _StreamSession, _json_object,
)
from .runner import LLMRunner, LLMRunnerConfig, _copy_args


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


class _ClaudeEventSession(_JsonLineSession):
    """Incrementally parse stdout JSON lines for one Claude invocation."""

    def __init__(self, source: str, handler: LLMRunnerStreamHandler | None) -> None:
        super().__init__(source, handler)
        self._assistant: str | None = None
        self._final: str | None = None

    def result(self, stdout: str) -> str:
        if self._final is not None:
            return self._final
        return self._assistant if self._assistant is not None else stdout

    def _receive_payload(self, payload: object, kind: str | None) -> None:
        record = _json_object(payload)
        if record is not None:
            if kind == "result":
                final_text = record.get("result")
                if isinstance(final_text, str):
                    self._final = final_text
            elif kind == "assistant":
                text = _assistant_text(record.get("message"))
                if text:
                    self._assistant = text

        # Determine the final-result candidate before exposing the payload to observers.
        self._emit(ClaudeRunnerEvent(self._source, payload, kind, raw=payload))


def _assistant_text(message: object) -> str:
    if not isinstance(message, dict):
        return ""
    content = cast(dict[str, object], message).get("content")
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for entry in content:
        if isinstance(entry, dict):
            text = cast(dict[str, object], entry).get("text")
            if isinstance(text, str):
                parts.append(text)
    return "".join(parts)
