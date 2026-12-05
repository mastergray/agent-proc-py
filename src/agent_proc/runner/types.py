"""Runner configuration, captured results, and shared stream event types."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from os import PathLike
from typing import Literal, TypeAlias

from ..token_metric import LLMTokenMetric

LLMRunnerOutputStream: TypeAlias = Literal["stdout", "stderr"]
LLMRunnerStreamMode: TypeAlias = Literal["raw", "events"]


@dataclass(frozen=True, slots=True)
class LLMRunnerStreamEvent:
    """An event emitted by a runner invocation."""

    source: str
    raw: object = field(default=None, kw_only=True)


LLMRunnerStreamHandler: TypeAlias = Callable[[LLMRunnerStreamEvent], None]


@dataclass(frozen=True, slots=True)
class LLMRunnerOutputEvent(LLMRunnerStreamEvent):
    """An incrementally decoded text chunk from one subprocess pipe."""

    stream: LLMRunnerOutputStream
    chunk: str


_DEFAULT_MAX_BUFFER = 1_048_576


@dataclass(frozen=True, slots=True)
class LLMRunnerConfig:
    """Constructor defaults for one executable.

    A supplied environment replaces the child environment. Limits apply to
    each invocation, with the byte cap enforced separately on both pipes.
    Streaming is opt-in and defaults to raw text chunks when enabled.
    """

    command: str
    cwd: str | PathLike[str] | None = None
    env: Mapping[str, str] | None = None
    prefix_args: Sequence[str] = ()
    args: Sequence[str] = ()
    timeout_ms: int | None = None
    max_buffer_bytes: int = _DEFAULT_MAX_BUFFER
    token_metric: LLMTokenMetric | None = None
    stream_output: bool = False
    stream_mode: LLMRunnerStreamMode | None = None
    on_stream: LLMRunnerStreamHandler | None = None


@dataclass(frozen=True, slots=True)
class LLMRunnerRunConfig:
    """Append CLI arguments and override streaming for one invocation.

    A None streaming field inherits its runner default. Explicitly setting
    stream_output=False turns off inherited mode and observer settings.
    """

    args: Sequence[str] = ()
    stream_output: bool | None = None
    stream_mode: LLMRunnerStreamMode | None = None
    on_stream: LLMRunnerStreamHandler | None = None


@dataclass(frozen=True, slots=True)
class LLMRunnerResult:
    """The final answer and captured stderr from a successful invocation.

    In structured mode an adapter can reconstruct the answer from events.
    Nonempty stderr is not itself a failure.
    """

    result: str
    error: str
