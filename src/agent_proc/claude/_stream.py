"""Interpret Claude Code JSONL and select its final answer."""

from __future__ import annotations

from typing import cast

from ..runner import LLMRunnerStreamHandler
from ..runner._stream import _json_object, _JsonLineSession
from .types import ClaudeRunnerEvent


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
