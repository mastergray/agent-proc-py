"""Codex CLI adapter for text and structured JSONL execution."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Self

from .errors import LLMRunnerError
from .events import (
    LLMRunnerStreamEvent, LLMRunnerStreamHandler, LLMRunnerStreamMode, _JsonLineSession, _StreamSession, _json_object,
)
from .runner import LLMRunner, LLMRunnerConfig, _copy_args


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


class _CodexEventSession(_JsonLineSession):
    """Reconstruct the last completed assistant message for one turn."""

    def __init__(self, source: str, handler: LLMRunnerStreamHandler | None) -> None:
        super().__init__(source, handler)
        self._final: str | None = None

    def result(self, stdout: str) -> str:
        return self._final if self._final is not None else stdout

    def _receive_payload(self, payload: object, kind: str | None) -> None:
        record = _json_object(payload)
        if kind == "item.completed" and record is not None:
            text = _message_text(record.get("item"))
            if text is not None:
                self._final = text
        self._emit(CodexRunnerEvent(self._source, payload, kind, raw=payload))


def _message_text(value: object) -> str | None:
    item = _json_object(value)
    if item is None:
        return None
    kind = item.get("type")
    if kind == "agent_message":
        text = item.get("text")
        return text if isinstance(text, str) and text else None
    if kind != "message" or item.get("role") != "assistant":
        return None
    content = item.get("content")
    if not isinstance(content, list):
        return None
    parts: list[str] = []
    for entry in content:
        record = _json_object(entry)
        if record is not None:
            text = record.get("text")
            if isinstance(text, str):
                parts.append(text)
    return "".join(parts) or None
