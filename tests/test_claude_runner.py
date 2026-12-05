"""Hermetic tests for the buffered Claude Code argv profile."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import agent_proc as api


_PROFILE = ["--safe-mode", "--print", "--output-format", "text"]


class ClaudeRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_command_and_factory_use_buffered_profile(self) -> None:
        runner = api.ClaudeRunner.init()
        self.assertIsInstance(runner, api.LLMRunner)

        async def fake_capture(command: str, args: tuple[str, ...], **options: object) -> None:
            self.assertEqual(command, "claude")
            self.assertEqual(list(args), [*_PROFILE, "--", "hello"])
            capture = options["capture"]
            capture.stdout.extend(b"reply\n")
            capture.returncode = 0

        with patch("agent_proc.runners.runner.capture_process", new=fake_capture):
            result = await runner.run("hello")
        self.assertEqual(result, api.LLMRunnerResult("reply\n", ""))

    async def test_model_and_override_argv_leave_prompt_last_and_literal(self) -> None:
        script = "import json,sys; print(json.dumps(sys.argv[1:])); print('note', file=sys.stderr)"
        with TemporaryDirectory() as directory:
            runner = api.ClaudeRunner(api.ClaudeRunnerConfig(
                command=sys.executable,
                cwd=directory,
                prefix_args=("-c", script, "wrapper"),
                args=("--constructor", "value"),
                model="sonnet",
            ))
            for prompt in ("", "--model some-other-model", "quote ' and shell $ characters"):
                with self.subTest(prompt=prompt):
                    result = await runner.run(prompt, api.LLMRunnerRunConfig(args=("--run-option",)))
                    self.assertEqual(json.loads(result.result), [
                        "wrapper", *_PROFILE, "--model", "sonnet", "--constructor", "value",
                        "--run-option", "--", prompt,
                    ])
                    self.assertEqual(result.error, "note\n")

    async def test_honors_inherited_environment_directory_and_buffer_limit(self) -> None:
        script = "import os, sys; print(os.getcwd() + '/' + os.environ['MARKER']); sys.stderr.write('z'*500)"
        with TemporaryDirectory() as directory:
            runner = api.ClaudeRunner(api.ClaudeRunnerConfig(
                command=sys.executable,
                cwd=Path(directory),
                env={"MARKER": "from child config"},
                prefix_args=("-c", script),
                max_buffer_bytes=128,
            ))
            with self.assertRaises(api.LLMRunnerError) as caught:
                await runner.run("request")
        self.assertEqual(caught.exception.type, "COMMAND_FAILED")
        self.assertEqual(caught.exception.data["stderr"], "z" * 128)

    def test_invalid_explicit_model_is_rejected(self) -> None:
        for model in ("", "   ", 3):
            with self.subTest(model=model):
                with self.assertRaises(api.LLMRunnerError) as caught:
                    api.ClaudeRunner(api.ClaudeRunnerConfig(model=model))
                self.assertEqual(caught.exception.type, "INVALID_OPTIONS")
                self.assertIn("model", caught.exception.data)
