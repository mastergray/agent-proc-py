"""Opt-in, tool-free Claude Sonnet checks using a disposable working directory."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

import agent_proc as api


_LIVE_ENABLED = os.environ.get("AGENT_PROC_LIVE_CLAUDE") == "1"
_LIVE_ARGS = (
    "--tools", "",
    "--strict-mcp-config",
    "--disallowedTools", "mcp__*",
    "--no-chrome",
    "--no-session-persistence",
    "--max-budget-usd", "0.25",
)


@unittest.skipUnless(_LIVE_ENABLED, "set AGENT_PROC_LIVE_CLAUDE=1 for real Claude Sonnet calls")
class ClaudeLiveTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        command = shutil.which(os.environ.get("AGENT_PROC_CLAUDE_COMMAND", "claude"))
        if command is None:
            self.fail("Claude Code is required when live checks are explicitly enabled")

        directory = TemporaryDirectory(prefix="agent-proc-claude-")
        self.addCleanup(directory.cleanup)
        self.cwd = Path(directory.name)
        self.command = command
        self.model = os.environ.get("AGENT_PROC_CLAUDE_MODEL", "sonnet")

    def runner(self) -> api.ClaudeRunner:
        return api.ClaudeRunner(api.ClaudeRunnerConfig(
            command=self.command,
            model=self.model,
            cwd=self.cwd,
            timeout_ms=45_000,
            max_buffer_bytes=65_536,
            args=_LIVE_ARGS,
        ))

    async def test_buffered_sonnet_returns_an_answer_and_exits(self) -> None:
        version = subprocess.run(
            [self.command, "--version"], cwd=self.cwd, text=True, capture_output=True, timeout=10, check=True
        ).stdout.strip()
        print(f"Claude CLI: {version}; requested model: {self.model}")
        result = await self.runner().run("What is 3 plus 4? Answer briefly with the number.")
        self.assertRegex(result.result, r"\b7\b")

    async def test_two_agents_plan_and_review_using_sonnet(self) -> None:
        finished = asyncio.Event()
        outcomes: list[object] = []
        received: list[object] = []

        async def on_halt(value: object) -> None:
            outcomes.append(value)
            finished.set()

        async def planner(ctx: api.AgentContext) -> None:
            result = await ctx.runner.run("What is 7 plus 5? Answer briefly with the number.")
            match = re.search(r"\b12\b", result.result)
            if match is None:
                self.fail("Planner did not report the expected number")
            await ctx.send("reviewer", int(match[0]))
            ctx.done()

        async def reviewer(ctx: api.AgentContext) -> None:
            received.append(ctx.task.from_id)
            # Use the arithmetic result, not the model's surrounding prose.
            self.assertEqual(ctx.task.data, 12)
            result = await ctx.runner.run(
                f"Add 3 to the planner's result, {ctx.task.data}. Answer briefly with the number."
            )
            await ctx.halt(result.result)

        proc = api.AgentProc(api.AgentProcConfig(on_halt=on_halt))
        proc.runner("sonnet", self.runner())
        proc.agent("planner", "sonnet", planner).agent("reviewer", "sonnet", reviewer)
        async with asyncio.timeout(95):
            await proc.start("planner", None)
            await finished.wait()
        (outcome,) = outcomes
        if isinstance(outcome, Exception):
            raise outcome
        self.assertEqual(received, ["planner"])
        self.assertIsInstance(outcome, str)
        self.assertRegex(outcome, r"\b15\b")
