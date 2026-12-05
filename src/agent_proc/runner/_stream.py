"""Decode stdout and stderr independently and frame vendor JSON lines."""

from __future__ import annotations

import codecs
import inspect
import json
from collections.abc import Callable
from typing import TypeAlias, cast

from .types import (
    LLMRunnerOutputEvent,
    LLMRunnerOutputStream,
    LLMRunnerStreamEvent,
    LLMRunnerStreamHandler,
)

_OutputSink: TypeAlias = Callable[[LLMRunnerOutputStream, bytes, bool], None]


class _StreamSession:
    """Own both pipe decoders for one invocation, including its final result."""

    def __init__(self, source: str, handler: LLMRunnerStreamHandler | None) -> None:
        self._source = source
        self._handler = handler
        decoder = codecs.getincrementaldecoder("utf-8")
        # Pipes can split a code point independently, so they cannot share a decoder.
        self._decoders = {
            "stdout": decoder(errors="replace"),
            "stderr": decoder(errors="replace"),
        }

    def receive(self, stream: LLMRunnerOutputStream, data: bytes, final: bool) -> None:
        text = self._decoders[stream].decode(data, final=final)
        self._receive_text(stream, text, data, final)

    def result(self, stdout: str) -> str:
        return stdout

    def _receive_text(self, stream: LLMRunnerOutputStream, text: str, raw: bytes, final: bool) -> None:
        if text:
            self._emit(LLMRunnerOutputEvent(self._source, stream, text, raw=raw))

    def _emit(self, event: LLMRunnerStreamEvent) -> None:
        if self._handler is None:
            return
        try:
            # A callable wrapper can still return a coroutine despite the sync contract.
            result: object = self._handler(event)
            if inspect.iscoroutine(result):
                result.close()
        except Exception:
            # Observers must not interrupt the reader or change the captured result.
            pass


class _JsonLineSession(_StreamSession):
    """Frame newline-delimited JSON on stdout for one vendor invocation."""

    def __init__(self, source: str, handler: LLMRunnerStreamHandler | None) -> None:
        super().__init__(source, handler)
        self._pending = ""

    def _receive_text(self, stream: LLMRunnerOutputStream, text: str, raw: bytes, final: bool) -> None:
        # Stderr remains available as captured diagnostics, not structured events.
        if stream != "stdout":
            return
        lines = (self._pending + text).split("\n")
        # Keep only the incomplete tail, or parse it now if the pipe is finished.
        self._pending = "" if final else lines.pop()
        for line in lines:
            if not line.strip():
                continue
            try:
                payload: object = json.loads(line)
            except (ValueError, RecursionError):
                continue
            record = _json_object(payload)
            kind = record.get("type") if record is not None else None
            self._receive_payload(payload, kind if isinstance(kind, str) else None)

    def _receive_payload(self, payload: object, kind: str | None) -> None:
        raise NotImplementedError


def _json_object(value: object) -> dict[str, object] | None:
    """Narrow a decoded JSON value to an object with string keys."""
    return cast(dict[str, object], value) if isinstance(value, dict) else None
