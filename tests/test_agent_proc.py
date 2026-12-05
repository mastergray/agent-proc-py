"""Integration checks against the pinned Hive Queue package."""

import asyncio
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from hive_queue import HIVE_QUEUE_CALLER, HiveQueue, HiveQueueError

import agent_proc as api

from support import read_pid_marker


class AgentProcTests(unittest.IsolatedAsyncioTestCase):
    async def test_factory_and_mocked_planner_to_reviewer(self) -> None:
        class RecordingRunner(api.LLMRunner):
            def __init__(self, label: str) -> None:
                super().__init__(api.LLMRunnerConfig(command=sys.executable))
                self.label = label
                self.calls: list[str] = []

            async def run(
                self, prompt: str, config: api.LLMRunnerRunConfig | None = None
            ) -> api.LLMRunnerResult:
                self.calls.append(prompt)
                return api.LLMRunnerResult(f"{self.label}: {prompt}", "")

        class Proc(api.AgentProc):
            pass

        finished = asyncio.Event()
        result: list[object] = []
        context_details: list[tuple[object, ...]] = []
        planner_runner = RecordingRunner("plan")
        review_runner = RecordingRunner("review")
        prompt = api.LLMPrompt("Review the plan")

        async def on_halt(value: object) -> None:
            result.append(value)
            finished.set()

        async def planner(ctx: api.AgentContext) -> None:
            context_details.append((ctx.agent_id, ctx.runner_id, ctx.runner, ctx.task.from_id))
            output = await ctx.runner.run(str(ctx.task.data))
            await ctx.send("reviewer", output.result)
            ctx.done()

        async def reviewer(ctx: api.AgentContext) -> None:
            context_details.append((ctx.agent_id, ctx.runner_id, ctx.runner, ctx.task.from_id))
            output = await ctx.get_prompt("review").run(ctx.runner)
            await ctx.halt((ctx.task.data, output.result))

        proc = Proc.init(api.AgentProcConfig(on_halt=on_halt))
        self.assertIsInstance(proc, Proc)
        self.assertIsInstance(proc, HiveQueue)
        self.assertFalse(proc.concurrent)
        proc.runner("planner-runner", planner_runner).runner("review-runner", review_runner)
        proc.prompt("review", prompt).agent("planner", "planner-runner", planner)
        proc.agent("reviewer", "review-runner", reviewer)

        await proc.start("planner", "seed")
        await asyncio.wait_for(finished.wait(), 3)
        self.assertEqual(result, [("plan: seed", "review: Review the plan")])
        self.assertEqual(context_details, [
            ("planner", "planner-runner", planner_runner, HIVE_QUEUE_CALLER),
            ("reviewer", "review-runner", review_runner, "planner"),
        ])
        self.assertEqual((planner_runner.calls, review_runner.calls), (["seed"], ["Review the plan"]))
        self.assertIs(proc.get_prompt("review"), prompt)

    async def test_registry_identity_and_duplicate_errors(self) -> None:
        runner = api.LLMRunner(api.LLMRunnerConfig(command=sys.executable))
        runners = {"main": runner}
        prompts: dict[str, api.LLMPrompt] = {}
        proc = api.AgentProc(api.AgentProcConfig(runners=runners, prompts=prompts))
        prompt = api.LLMPrompt()
        proc.prompt("hello", prompt)
        self.assertIs(prompts["hello"], prompt)
        self.assertIs(runners["main"], runner)

        async def agent(ctx: api.AgentContext) -> None:
            ctx.done()

        checks = (
            ("RUNNER_ALREADY_BOUND", lambda: proc.runner("main", runner)),
            ("PROMPT_ALREADY_BOUND", lambda: proc.prompt("hello", prompt)),
            ("UNKNOWN_RUNNER", lambda: proc.agent("agent", "missing", agent)),
            ("UNKNOWN_PROMPT", lambda: proc.get_prompt("missing")),
        )
        for expected, invoke in checks:
            with self.subTest(expected=expected):
                with self.assertRaises(api.AgentProcError) as caught:
                    invoke()
                self.assertEqual(caught.exception.type, expected)
        proc.agent("agent", "main", agent)
        with self.assertRaises(HiveQueueError) as duplicate:
            proc.agent("agent", "main", agent)
        self.assertEqual(duplicate.exception.code, 1000)

    async def test_unknown_prompt_from_agent_reaches_halt_handler(self) -> None:
        received: list[object] = []

        async def on_halt(value: object) -> None:
            received.append(value)

        async def agent(ctx: api.AgentContext) -> None:
            ctx.get_prompt("missing")

        proc = api.AgentProc(api.AgentProcConfig(on_halt=on_halt))
        proc.runner("main", api.LLMRunner(api.LLMRunnerConfig(command=sys.executable)))
        await proc.agent("agent", "main", agent).start("agent", None)
        (error,) = received
        self.assertIsInstance(error, api.AgentProcError)
        self.assertEqual(error.type, "UNKNOWN_PROMPT")

    async def test_delegated_fifo_and_application_managed_retries(self) -> None:
        visited: list[object] = []
        finished = asyncio.Event()
        outcomes: list[object] = []

        async def on_halt(value: object) -> None:
            outcomes.append(value)
            finished.set()

        async def retry(ctx: api.AgentContext) -> None:
            visited.append(ctx.task.data)
            count = ctx.get_env()
            if count == 0:
                ctx.set_env(lambda _: 1)
                await ctx.send("retry", "second")
                await ctx.send("review", "third")
            ctx.done()

        async def review(ctx: api.AgentContext) -> None:
            visited.append(ctx.task.data)
            await ctx.halt(ctx.get_env())

        proc = api.AgentProc(api.AgentProcConfig(env=0, on_halt=on_halt))
        proc.runner("main", api.LLMRunner(api.LLMRunnerConfig(command=sys.executable)))
        proc.agent("retry", "main", retry).agent("review", "main", review)
        await proc.start("retry", "first")
        await asyncio.wait_for(finished.wait(), 3)
        self.assertEqual(visited, ["first", "second", "third"])
        self.assertEqual(outcomes, [1])

    async def test_runner_timeout_is_routed_to_halt_and_restart_can_settle(self) -> None:
        outcomes: list[object] = []

        async def on_halt(value: object) -> None:
            outcomes.append(value)

        async def agent(ctx: api.AgentContext) -> None:
            if ctx.task.data == "timeout":
                await ctx.runner.run("")
            await ctx.halt("restarted")

        runner = api.LLMRunner(api.LLMRunnerConfig(
            command=sys.executable, args=("-c", "import time; time.sleep(10)"), timeout_ms=200
        ))
        proc = api.AgentProc(api.AgentProcConfig(on_halt=on_halt))
        proc.runner("main", runner).agent("agent", "main", agent)
        async with asyncio.timeout(4):
            await proc.start("agent", "timeout")
            await proc.start("agent", "success")
        error, result = outcomes
        self.assertIsInstance(error, api.LLMRunnerError)
        self.assertIsInstance(error.__cause__, TimeoutError)
        self.assertEqual(result, "restarted")

    async def test_halt_leaves_child_running_until_cancellation_settles_restart(self) -> None:
        outcomes: list[object] = []
        proc = api.AgentProc()

        async def on_halt(value: object) -> None:
            outcomes.append(value)

        async def agent(ctx: api.AgentContext) -> None:
            if ctx.task.data == "restart":
                await ctx.halt("restarted")
                return
            await ctx.runner.run(str(ctx.task.data))
            ctx.done()

        script = (
            "import os, sys, time; from pathlib import Path; "
            "Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(10)"
        )
        runner = api.LLMRunner(api.LLMRunnerConfig(command=sys.executable, args=("-c", script)))
        proc.on_halt(on_halt).runner("main", runner).agent("agent", "main", agent)
        with TemporaryDirectory() as directory:
            marker = Path(directory, "running")
            old = asyncio.create_task(proc.start("agent", str(marker)))
            new: asyncio.Task[None] | None = None
            try:
                pid = await read_pid_marker(marker)
                await proc.halt("paused")
                os.kill(pid, 0)  # Halt did not cancel the running process.
                new = asyncio.create_task(proc.start("agent", "restart"))
                await asyncio.sleep(0)
                self.assertFalse(new.done())
                self.assertEqual(outcomes, ["paused"])
                old.cancel()
                async with asyncio.timeout(4):
                    with self.assertRaises(asyncio.CancelledError):
                        await old
                    await new
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)
                self.assertEqual(outcomes, ["paused", "restarted"])
            finally:
                outstanding = [task for task in (old, new) if task is not None and not task.done()]
                for task in outstanding:
                    task.cancel()
                await asyncio.gather(*outstanding, return_exceptions=True)
