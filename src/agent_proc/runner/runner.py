"""Resolve run options, execute the child, and map its final outcome."""

from __future__ import annotations

import os
import signal
from collections.abc import Sequence
from inspect import iscoroutinefunction
from types import MappingProxyType
from typing import Self

from ..token_metric import LLMTokenMetric
from ._process import Capture, OutputLimitExceeded, capture_process
from ._stream import _StreamSession
from .errors import LLMRunnerError
from .types import (
    LLMRunnerConfig,
    LLMRunnerResult,
    LLMRunnerRunConfig,
    LLMRunnerStreamHandler,
    LLMRunnerStreamMode,
)


class LLMRunner:
    """Run a caller-supplied command with a prompt as its final argument.

    The runner retains validated defaults. Each call gets its own capture
    buffers and stream parser, so overlapping calls don't mix their output.
    """

    DEFAULT_ARGS: tuple[str, ...] = ()

    def __init__(self, config: LLMRunnerConfig) -> None:
        if not isinstance(config.command, str) or not config.command.strip():
            raise LLMRunnerError("INVALID_OPTIONS", "Expected a nonempty command string")
        if config.timeout_ms is not None:
            _require_integer(config.timeout_ms, "timeout_ms", minimum=0)
        _require_integer(config.max_buffer_bytes, "max_buffer_bytes", minimum=1)
        if config.token_metric is not None and not isinstance(config.token_metric, LLMTokenMetric):
            raise LLMRunnerError("INVALID_OPTIONS", "Expected an LLMTokenMetric instance")
        _validate_streaming(config.stream_output, config.stream_mode, config.on_stream)
        # Take copies so later changes to caller-owned mappings or lists have no effect.
        self._command = config.command
        self._cwd = config.cwd
        self._env = None if config.env is None else MappingProxyType(dict(config.env))
        self._prefix_args = _copy_args(config.prefix_args, "prefix_args")
        self._args = _copy_args(config.args, "args")
        self._timeout = config.timeout_ms / 1_000 if config.timeout_ms else None
        self._max_buffer = config.max_buffer_bytes
        self._token_metric = config.token_metric if config.token_metric is not None else LLMTokenMetric()
        self._stream_output = config.stream_output
        self._stream_mode = config.stream_mode or "raw"
        self._on_stream = config.on_stream

    @classmethod
    def init(cls, config: LLMRunnerConfig) -> Self:
        return cls(config)

    async def run(self, prompt: str, config: LLMRunnerRunConfig | None = None) -> LLMRunnerResult:
        """Run an executable without a shell and return the final output."""
        config = config if config is not None else LLMRunnerRunConfig()
        args = _copy_args(config.args, "args")
        enabled = self._stream_output if config.stream_output is None else config.stream_output
        _validate_streaming(enabled, config.stream_mode, config.on_stream)
        mode = (config.stream_mode or self._stream_mode) if enabled else None
        handler = self._on_stream if config.on_stream is None else config.on_stream
        # Only adapters interpret their own structured output. Capture stays format-agnostic.
        session = self._stream_session(mode, handler) if mode is not None else None
        capture = Capture()
        try:
            await capture_process(
                self._command,
                (*self._prefix_args, *self._profile_args(mode), *self._args, *args, *self._prompt_args(prompt)),
                cwd=self._cwd,
                env=self._env,
                timeout=self._timeout,
                limit=self._max_buffer,
                capture=capture,
                on_output=session.receive if session is not None else None,
            )
        except FileNotFoundError as cause:
            # An invalid working directory also raises ENOENT at spawn.
            if self._cwd is not None and not os.path.isdir(self._cwd):
                raise self._command_failed(capture, cause) from cause
            raise LLMRunnerError(
                "COMMAND_NOT_FOUND", f"Command not found: {self._command!r}", self._diagnostics(capture, cause)
            ) from cause
        except (OSError, ValueError, TypeError, OutputLimitExceeded) as cause:
            raise self._command_failed(capture, cause) from cause

        if capture.returncode != 0:
            cause = RuntimeError(f"Process exited with status {capture.returncode}")
            raise self._command_failed(capture, cause) from cause
        stdout = capture.stdout.decode(errors="replace")
        return LLMRunnerResult(
            session.result(stdout) if session is not None else stdout,
            capture.stderr.decode(errors="replace"),
        )

    def _profile_args(self, mode: LLMRunnerStreamMode | None) -> tuple[str, ...]:
        """Return adapter flags between prefix args and caller overrides."""
        return self.DEFAULT_ARGS

    def _stream_source(self) -> str:
        return type(self).__name__

    def _stream_session(
        self, mode: LLMRunnerStreamMode, handler: LLMRunnerStreamHandler | None
    ) -> _StreamSession | None:
        """Create per-run decoding state only when a parser or observer needs it."""
        if mode == "raw" and handler is not None:
            return _StreamSession(self._stream_source(), handler)
        return None

    def _prompt_args(self, prompt: str) -> tuple[str, ...]:
        return (prompt,)

    async def token_count(self, text: str) -> int:
        """Return the configured metric's token estimate."""
        return await self._token_metric.count(text)

    async def summarize(self, text: str) -> str:
        """Ask this runner for a summary and return its stdout."""
        answer = await self.run(f"Summarize this text:\n\n{text}")
        return answer.result

    def _command_failed(self, capture: Capture, cause: Exception) -> LLMRunnerError:
        return LLMRunnerError(
            "COMMAND_FAILED", f"Command {self._command!r} failed", self._diagnostics(capture, cause)
        )

    def _diagnostics(self, capture: Capture, cause: Exception) -> dict[str, object]:
        # Keep original pipe output on failure, even if the adapter parsed a partial answer.
        data: dict[str, object] = {
            "command": self._command,
            "stdout": capture.stdout.decode(errors="replace"),
            "stderr": capture.stderr.decode(errors="replace"),
            "cause": cause,
        }
        if self._cwd is not None:
            data["cwd"] = os.fspath(self._cwd)
        if capture.returncode is not None:
            if capture.returncode >= 0:
                data["exit_code"] = capture.returncode
            else:
                signum = -capture.returncode
                try:
                    data["signal"] = signal.Signals(signum).name
                except ValueError:
                    data["signal"] = str(signum)
        return data


def _require_integer(value: object, field: str, *, minimum: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise LLMRunnerError("INVALID_OPTIONS", f"{field} must be an integer of at least {minimum}", {field: value})


def _copy_args(args: Sequence[str], field: str) -> tuple[str, ...]:
    if isinstance(args, (str, bytes)) or not isinstance(args, Sequence) or not all(isinstance(arg, str) for arg in args):
        raise LLMRunnerError("INVALID_OPTIONS", f"{field} must be a sequence of strings")
    return tuple(args)


def _validate_streaming(
    enabled: bool, mode: LLMRunnerStreamMode | None, handler: LLMRunnerStreamHandler | None
) -> None:
    if not isinstance(enabled, bool):
        raise LLMRunnerError("INVALID_OPTIONS", "stream_output must be a boolean")
    if mode not in (None, "raw", "events"):
        raise LLMRunnerError("INVALID_OPTIONS", "stream_mode must be 'raw' or 'events'")
    if handler is not None and (
        not callable(handler) or iscoroutinefunction(handler) or iscoroutinefunction(getattr(handler, "__call__", None))
    ):
        raise LLMRunnerError("INVALID_OPTIONS", "on_stream must be a synchronous callable")
    if not enabled and (mode is not None or handler is not None):
        raise LLMRunnerError("INVALID_OPTIONS", "Stream options require stream_output=True")
