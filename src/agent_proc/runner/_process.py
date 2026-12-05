"""Bounded, cancellable subprocess capture for all runner modes."""

from __future__ import annotations

import asyncio
import os
import signal
from collections.abc import Mapping
from dataclasses import dataclass, field

from ._stream import _OutputSink
from .types import LLMRunnerOutputStream

_READ_SIZE = 65_536
_TERMINATION_GRACE = 0.25


@dataclass(slots=True)
class Capture:
    """Output collected so far, including bytes kept on failure."""

    stdout: bytearray = field(default_factory=bytearray)
    stderr: bytearray = field(default_factory=bytearray)
    returncode: int | None = None


class OutputLimitExceeded(Exception):
    """A child emitted more than the configured byte limit on one pipe."""


async def capture_process(
    command: str,
    args: tuple[str, ...],
    *,
    cwd: str | os.PathLike[str] | None,
    env: Mapping[str, str] | None,
    timeout: float | None,
    limit: int,
    capture: Capture,
    on_output: _OutputSink | None = None,
) -> None:
    """Launch without a shell and retain output even when execution fails.

    Both pipes drain concurrently. One deadline covers launch and output,
    and this layer signals the process group and reaps its child before
    propagating cancellation or a failure to the runner.
    """
    launch = asyncio.create_task(asyncio.create_subprocess_exec(
        command,
        *args,
        cwd=cwd,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    ))
    readers: tuple[asyncio.Task[None], ...] = ()
    try:
        async with asyncio.timeout(timeout):
            # Retain the process handle even if the host cancels while it is spawning.
            process = await asyncio.shield(launch)
            assert process.stdout is not None and process.stderr is not None
            readers = (
                asyncio.create_task(_read_output(process.stdout, capture.stdout, limit, "stdout", on_output)),
                asyncio.create_task(_read_output(process.stderr, capture.stderr, limit, "stderr", on_output)),
            )
            await asyncio.gather(*readers)
            capture.returncode = await process.wait()
    except BaseException:
        cleanup = asyncio.create_task(_cleanup(launch, readers, capture))
        await _finish_cleanup(cleanup)
        raise


async def _read_output(
    reader: asyncio.StreamReader,
    buffer: bytearray,
    limit: int,
    stream: LLMRunnerOutputStream,
    on_output: _OutputSink | None,
) -> None:
    while chunk := await reader.read(_READ_SIZE):
        remaining = limit - len(buffer)
        exceeded = len(chunk) > remaining
        retained = chunk[:remaining]
        buffer.extend(retained)
        if on_output is not None:
            # On overflow, let the decoder finish at the same byte boundary as capture.
            on_output(stream, retained, exceeded)
        if exceeded:
            raise OutputLimitExceeded(f"{stream} exceeded the {limit}-byte output limit")
    if on_output is not None:
        on_output(stream, b"", True)


async def _finish_cleanup(task: asyncio.Task[None]) -> None:
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            # Another cancellation must not interrupt child reaping.
            cancelled = True
    task.result()
    if cancelled:
        raise asyncio.CancelledError


async def _cleanup(
    launch: asyncio.Task[asyncio.subprocess.Process],
    readers: tuple[asyncio.Task[None], ...],
    capture: Capture,
) -> None:
    try:
        process = await launch
    except (OSError, ValueError, TypeError):
        return  # No process was started.

    _signal_group(process.pid, signal.SIGTERM)
    for reader in readers:
        reader.cancel()
    await asyncio.gather(*readers, return_exceptions=True)

    assert process.stdout is not None and process.stderr is not None
    # Drain without retaining more data. Otherwise a paused pipe can prevent
    # asyncio from observing subprocess completion, even after a kill.
    drained = asyncio.gather(
        _discard(process.stdout), _discard(process.stderr), process.wait()
    )
    try:
        async with asyncio.timeout(_TERMINATION_GRACE):
            await asyncio.shield(drained)
            if _signal_group(process.pid, 0):
                # The leader can exit while descendants still live in the group.
                await asyncio.Future()
    except TimeoutError:
        _signal_group(process.pid, signal.SIGKILL)
        await drained
    capture.returncode = process.returncode


async def _discard(reader: asyncio.StreamReader) -> None:
    while await reader.read(_READ_SIZE):
        pass


def _signal_group(group: int, signum: int) -> bool:
    try:
        os.killpg(group, signum)
    except ProcessLookupError:
        return False
    return True
