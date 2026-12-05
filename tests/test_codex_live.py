"""Opt-in Codex Luna qualification in a temporary, read-only workspace."""

from __future__ import annotations

import os
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

import agent_proc as api


@unittest.skipUnless(os.environ.get("AGENT_PROC_LIVE_CODEX") == "1", "opt-in live Codex checks")
class CodexLiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_luna_buffered_and_structured_profiles(self) -> None:
        command = shutil.which(os.environ.get("AGENT_PROC_CODEX_COMMAND", "codex"))
        if command is None:
            self.fail("Codex CLI is required when live checks are explicitly enabled")
        model = os.environ.get("AGENT_PROC_CODEX_MODEL", "gpt-6-luna")
        events: list[api.LLMRunnerStreamEvent] = []
        with TemporaryDirectory(prefix="agent-proc-codex-") as directory:
            version = subprocess.run(
                [command, "--version"], cwd=directory, text=True, capture_output=True, timeout=10, check=True,
            ).stdout.strip()
            print(f"Codex CLI: {version}; requested model: {model}")
            runner = api.CodexRunner(api.CodexRunnerConfig(
                command=command,
                model=model,
                cwd=directory,
                timeout_ms=45_000,
                max_buffer_bytes=65_536,
                args=("--skip-git-repo-check", "--ignore-user-config", "-c", 'web_search="disabled"'),
            ))
            plain = await runner.run("Without using tools, what is 6 plus 5? Answer briefly with the number.")
            self.assertRegex(plain.result, r"\b11\b")
            streamed = await runner.run(
                "Without using tools, what is 2 plus 7? Answer briefly with the number.",
                api.LLMRunnerRunConfig(stream_output=True, stream_mode="events", on_stream=events.append),
            )
        self.assertRegex(streamed.result, r"\b9\b")
        typed = [event for event in events if isinstance(event, api.CodexRunnerEvent)]
        self.assertTrue(any(event.type == "item.completed" for event in typed))
        self.assertTrue(any(event.type == "turn.completed" for event in typed))
