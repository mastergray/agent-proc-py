"""One opt-in Claude Sonnet stream, using the buffered smoke test's limits."""

from __future__ import annotations

import os
import shutil
from tempfile import TemporaryDirectory
import unittest

import agent_proc as api

from test_claude_live import _LIVE_ARGS


@unittest.skipUnless(os.environ.get("AGENT_PROC_LIVE_CLAUDE_STREAM") == "1", "opt-in Claude streaming check")
class ClaudeStreamLiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_sonnet_yields_structured_events_and_final_answer(self) -> None:
        command = shutil.which(os.environ.get("AGENT_PROC_CLAUDE_COMMAND", "claude"))
        if command is None:
            self.fail("Claude Code is required when live streaming is enabled")
        events: list[api.LLMRunnerStreamEvent] = []
        with TemporaryDirectory(prefix="agent-proc-claude-stream-") as directory:
            runner = api.ClaudeRunner(api.ClaudeRunnerConfig(
                command=command,
                model=os.environ.get("AGENT_PROC_CLAUDE_MODEL", "sonnet"),
                args=_LIVE_ARGS,
                cwd=directory,
                timeout_ms=45_000,
                max_buffer_bytes=65_536,
            ))
            result = await runner.run(
                "What is 5 plus 4? Answer briefly with the number.",
                api.LLMRunnerRunConfig(stream_output=True, stream_mode="events", on_stream=events.append),
            )
        self.assertRegex(result.result, r"\b9\b")
        typed = [event for event in events if isinstance(event, api.ClaudeRunnerEvent)]
        self.assertTrue(any(event.type == "assistant" for event in typed))
        self.assertTrue(any(event.type == "result" for event in typed))
