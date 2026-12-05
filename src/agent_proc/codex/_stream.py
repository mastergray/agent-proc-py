"""Interpret Codex CLI JSONL and select its final answer."""

from __future__ import annotations

from ..runner import LLMRunnerStreamHandler
from ..runner._stream import _json_object, _JsonLineSession
from .types import CodexRunnerEvent


class _CodexEventSession(_JsonLineSession):
    """Reconstruct the last completed assistant message for one turn."""

    def __init__(self, source: str, handler: LLMRunnerStreamHandler | None) -> None:
        super().__init__(source, handler)
        self._final: str | None = None

    def result(self, stdout: str) -> str:
        return self._final if self._final is not None else stdout

    def _receive_payload(self, payload: object, kind: str | None) -> None:
        # Progress updates and non-assistant items are observable, but not final answers.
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
