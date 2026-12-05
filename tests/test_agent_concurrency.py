"""Verify concurrent Agent Proc workflows through the real Hive Queue API."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import agent_proc as api

from support import read_pid_marker


class AgentConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def test_shared_runner_overlaps_jobs_without_exceeding_hard_cap(self) -> None:
        labels = ("first", "second", "third")
        started = {label: asyncio.Event() for label in labels}
        releases = {label: asyncio.Event() for label in labels}
        entered: list[str] = []
        replies: list[tuple[str, str]] = []
        contexts: list[api.AgentContext] = []
        finished = asyncio.Event()
        halts: list[object] = []

        class GatedRunner(api.LLMRunner):
            async def run(
                self, prompt: str, config: api.LLMRunnerRunConfig | None = None
            ) -> api.LLMRunnerResult:
                entered.append(prompt)
                started[prompt].set()
                await releases[prompt].wait()
                return api.LLMRunnerResult(f"answer to {prompt}", "")

        async def work(ctx: api.AgentContext) -> None:
            contexts.append(ctx)
            label = str(ctx.task.data)
            answer = await ctx.runner.run(label)
            replies.append((label, answer.result))
            ctx.done()
            if len(replies) == len(labels):
                finished.set()

        async def on_halt(value: object) -> None:
            halts.append(value)

        runner = GatedRunner(api.LLMRunnerConfig(command=sys.executable))
        proc = api.AgentProc(api.AgentProcConfig(concurrent=True, concurrency=2, on_halt=on_halt))
        proc.runner("shared", runner).agent("work", "shared", work)
        async with asyncio.timeout(4):
            await proc.start("work", "first")
            proc.send("work", "second").send("work", "third")
            await started["second"].wait()
            await proc.next_task()
            self.assertEqual(entered, ["first", "second"])
            self.assertEqual(proc.in_flight, 2)
            self.assertEqual(proc.pending_count, 1)

            releases["second"].set()
            await started["third"].wait()
            self.assertEqual(entered, list(labels))
            self.assertEqual(proc.in_flight, 2)
            self.assertEqual(replies, [("second", "answer to second")])
            releases["third"].set()
            releases["first"].set()
            await finished.wait()
        self.assertCountEqual(replies, [(label, f"answer to {label}") for label in labels])
        self.assertEqual(len({id(ctx) for ctx in contexts}), 3)
        self.assertTrue(all(ctx.runner is runner for ctx in contexts))
        self.assertEqual(proc.in_flight, 0)
        self.assertEqual(halts, [])

    async def test_shared_streaming_runner_isolates_callbacks_and_results(self) -> None:
        # Both children must be alive before either writes output, proving overlap.
        script = (
            "import pathlib,sys,time\n"
            "gate, marker = map(pathlib.Path, sys.argv[1:3])\n"
            "marker.touch()\n"
            "while not gate.exists(): time.sleep(.01)\n"
            "print('out:' + sys.argv[-1]); print('err:' + sys.argv[-1], file=sys.stderr)\n"
        )
        with TemporaryDirectory() as directory:
            root = Path(directory)
            release = root / "release"
            labels = ("left", "right")
            markers = {label: root / label for label in labels}
            replies: dict[str, api.LLMRunnerResult] = {}
            streams: dict[str, list[api.LLMRunnerOutputEvent]] = {label: [] for label in labels}
            finished = asyncio.Event()

            async def work(ctx: api.AgentContext) -> None:
                label = str(ctx.task.data)

                def observe(event: api.LLMRunnerStreamEvent) -> None:
                    if isinstance(event, api.LLMRunnerOutputEvent):
                        streams[label].append(event)

                replies[label] = await ctx.runner.run(label, api.LLMRunnerRunConfig(
                    args=(str(release), str(markers[label])), stream_output=True, on_stream=observe,
                ))
                ctx.done()
                if len(replies) == len(labels):
                    finished.set()

            runner = api.LLMRunner(api.LLMRunnerConfig(
                command=sys.executable, args=("-c", script), timeout_ms=4_000,
            ))
            proc = api.AgentProc(api.AgentProcConfig(concurrent=True, concurrency=2))
            proc.runner("shared", runner).agent("work", "shared", work)
            try:
                async with asyncio.timeout(3):
                    await proc.start("work", labels[0])
                    proc.send("work", labels[1])
                    while not all(marker.exists() for marker in markers.values()):
                        await asyncio.sleep(0.01)
                    self.assertEqual(proc.in_flight, 2)
                    release.touch()
                    await finished.wait()
            finally:
                release.touch()

            for label in labels:
                self.assertEqual(replies[label], api.LLMRunnerResult(f"out:{label}\n", f"err:{label}\n"))
                for pipe, text in (("stdout", f"out:{label}\n"), ("stderr", f"err:{label}\n")):
                    self.assertEqual("".join(e.chunk for e in streams[label] if e.stream == pipe), text)

    async def test_timeout_stops_dispatch_and_restart_waits_for_cancelled_peer_cleanup(self) -> None:
        script = (
            "from pathlib import Path\n"
            "import os,sys,time\n"
            "Path(sys.argv[-1]).write_text(str(os.getpid()))\n"
            "time.sleep(10)\n"
        )
        seen: list[str] = []
        halts: list[object] = []
        timed_out = asyncio.Event()
        resumed = asyncio.Event()
        peers: list[asyncio.Task[object]] = []

        async def on_halt(value: object) -> None:
            halts.append(value)
            timed_out.set()

        with TemporaryDirectory() as directory:
            path = Path(directory)

            async def work(ctx: api.AgentContext) -> None:
                label = str(ctx.task.data)
                seen.append(label)
                if label == "peer":
                    owner = asyncio.current_task()
                    assert owner is not None
                    peers.append(owner)
                if label in ("timeout", "peer"):
                    await ctx.runner.run(str(path / label))
                ctx.done()
                if label == "restart":
                    resumed.set()

            proc = api.AgentProc(api.AgentProcConfig(concurrent=True, concurrency=2, on_halt=on_halt))
            proc.runner("slow", api.LLMRunner(api.LLMRunnerConfig(
                command=sys.executable, args=("-c", script), timeout_ms=1_500,
            )))
            proc.runner("long", api.LLMRunner(api.LLMRunnerConfig(
                command=sys.executable, args=("-c", script),
            )))
            proc.agent("timed", "slow", work).agent("other", "long", work)
            restart: asyncio.Task[None] | None = None
            try:
                async with asyncio.timeout(6):
                    await proc.start("timed", "timeout")
                    proc.send("other", "peer").send("other", "pending")
                    timed_pid = await read_pid_marker(path / "timeout")
                    peer_pid = await read_pid_marker(path / "peer")
                    await timed_out.wait()
                    self.assertFalse(proc.is_active)
                    self.assertEqual(proc.pending_count, 1)
                    self.assertEqual(seen, ["timeout", "peer"])
                    (error,) = halts
                    self.assertIsInstance(error, api.LLMRunnerError)
                    self.assertIsInstance(error.__cause__, TimeoutError)
                    with self.assertRaises(ProcessLookupError):
                        os.kill(timed_pid, 0)
                    os.kill(peer_pid, 0)

                    restart = asyncio.create_task(proc.start("other", "restart"))
                    await asyncio.sleep(0)
                    self.assertFalse(restart.done())
                    self.assertEqual(proc.pending_count, 1)
                    (peer,) = peers
                    peer.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await peer
                    await restart
                    await resumed.wait()
                with self.assertRaises(ProcessLookupError):
                    os.kill(peer_pid, 0)
                self.assertEqual(seen, ["timeout", "peer", "pending", "restart"])
                self.assertEqual(len(halts), 1)
                self.assertEqual(proc.in_flight, 0)
            finally:
                outstanding = [task for task in (*peers, restart) if task is not None and not task.done()]
                for task in outstanding:
                    task.cancel()
                await asyncio.gather(*outstanding, return_exceptions=True)
