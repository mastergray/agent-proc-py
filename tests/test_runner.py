"""Exercise the buffered runner against controlled local child processes."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import agent_proc as api


def child(script: str, **options: object) -> api.LLMRunner:
    return api.LLMRunner(api.LLMRunnerConfig(command=sys.executable, args=("-c", script), **options))


async def read_marker(path: Path) -> int:
    async with asyncio.timeout(3):
        while True:
            try:
                return int(path.read_text())
            except (FileNotFoundError, ValueError):
                await asyncio.sleep(0.01)


class RunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_literal_argv_order_and_closed_stdin(self) -> None:
        class ReportingRunner(api.LLMRunner):
            DEFAULT_ARGS = ("default",)

        script = "import json, sys; print(json.dumps([sys.argv[1:], sys.stdin.read()]))"
        options = api.LLMRunnerConfig(command=sys.executable, prefix_args=("-c", script), args=("constructor",))
        runner = ReportingRunner.init(options)
        self.assertIsInstance(runner, ReportingRunner)
        for prompt in ("", "a 'quoted' $literal; value"):
            result = await runner.run(prompt, api.LLMRunnerRunConfig(args=("run",)))
            self.assertEqual(json.loads(result.result), [["default", "constructor", "run", prompt], ""])

    async def test_constructor_snapshots_argv_and_child_environment(self) -> None:
        script = "import json,os,sys; print(json.dumps([sys.argv[1:], os.getcwd(), os.getenv('MARKER'), os.getenv('PATH')]))"
        with TemporaryDirectory() as directory:
            args = ["-c", script, "original"]
            env = {"MARKER": "selected"}
            runner = api.LLMRunner(api.LLMRunnerConfig(command=sys.executable, args=args, cwd=directory, env=env))
            args[-1] = "changed"
            env["MARKER"] = "changed"
            result = await runner.run("tail")
            self.assertEqual(json.loads(result.result), [["original", "tail"], directory, "selected", None])

    async def test_both_pipes_drain_and_successful_stderr_is_not_failure(self) -> None:
        runner = child("import sys; sys.stderr.write('e'*200000); sys.stdout.write('o'*200000)")
        async with asyncio.timeout(3):
            answer = await runner.run("")
        self.assertEqual((answer.result, answer.error), ("o" * 200000, "e" * 200000))

    async def test_decodes_utf8_and_replaces_invalid_bytes(self) -> None:
        runner = child("import os; os.write(1, bytes([240,159,152,128,255]))")
        self.assertEqual((await runner.run("")).result, "😀�")

    async def test_missing_command_and_other_launch_failure_are_distinct(self) -> None:
        with TemporaryDirectory() as directory:
            missing = Path(directory, "not-an-executable")
            present = Path(directory, "not-executable")
            present.write_text("text")
            for path, expected, cause in (
                (missing, "COMMAND_NOT_FOUND", FileNotFoundError),
                (present, "COMMAND_FAILED", PermissionError),
            ):
                with self.subTest(path=path.name):
                    runner = api.LLMRunner(api.LLMRunnerConfig(command=str(path)))
                    with self.assertRaises(api.LLMRunnerError) as caught:
                        await runner.run("")
                    self.assertEqual(caught.exception.type, expected)
                    self.assertIsInstance(caught.exception.__cause__, cause)

    async def test_nonzero_exit_and_signal_keep_available_diagnostics(self) -> None:
        runner = child("import sys; print('partial'); print('reason', file=sys.stderr); sys.exit(7)")
        with self.assertRaises(api.LLMRunnerError) as caught:
            await runner.run("")
        self.assertEqual(caught.exception.type, "COMMAND_FAILED")
        self.assertEqual(caught.exception.data["exit_code"], 7)
        self.assertEqual(caught.exception.data["stdout"], "partial\n")
        self.assertEqual(caught.exception.data["stderr"], "reason\n")

        runner = child("import os,signal; os.kill(os.getpid(), signal.SIGTERM)")
        with self.assertRaises(api.LLMRunnerError) as signalled:
            await runner.run("")
        self.assertEqual(signalled.exception.data["signal"], "SIGTERM")

    async def test_default_and_custom_caps_are_per_stream_and_keep_exact_prefix(self) -> None:
        default = 1_048_576
        filled = child(f"import os; os.write(1, b'o'*{default}); os.write(2, b'e'*{default})")
        result = await filled.run("")
        self.assertEqual((len(result.result), len(result.error)), (default, default))
        for fd, label, cap in ((1, "stdout", default), (2, "stderr", 37)):
            with self.subTest(stream=label):
                options = {} if fd == 1 else {"max_buffer_bytes": cap}
                runner = child(f"import os; os.write({fd}, b'x'*{cap + 97})", **options)
                with self.assertRaises(api.LLMRunnerError) as caught:
                    await runner.run("")
                self.assertEqual(caught.exception.type, "COMMAND_FAILED")
                self.assertEqual(caught.exception.data[label], "x" * cap)

    async def test_timeout_kills_a_child_that_ignores_termination_and_reaps_it(self) -> None:
        script = "import os,signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print(os.getpid(), flush=True); time.sleep(10)"
        runner = child(script, timeout_ms=800)
        async with asyncio.timeout(4):
            with self.assertRaises(api.LLMRunnerError) as caught:
                await runner.run("")
        self.assertEqual(caught.exception.type, "COMMAND_FAILED")
        self.assertIsInstance(caught.exception.__cause__, TimeoutError)
        with self.assertRaises(ProcessLookupError):
            os.kill(int(caught.exception.data["stdout"]), 0)

    async def test_cancellation_preserves_cancelled_error_and_reaps_child(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory, "ready")
            script = "import os,sys,time; from pathlib import Path; Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(10)"
            task = asyncio.create_task(child(script).run(str(path)))
            try:
                pid = await read_marker(path)
                task.cancel()
                async with asyncio.timeout(4):
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

    async def test_timeout_cleans_up_descendant_holding_the_pipes(self) -> None:
        script = (
            "import subprocess,sys\n"
            "subprocess.Popen([sys.executable,'-c','import signal,time; "
            "signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(10)'])\n"
            "print('parent exited', flush=True)\n"
        )
        async with asyncio.timeout(4):
            with self.assertRaises(api.LLMRunnerError) as caught:
                await child(script, timeout_ms=700).run("")
        self.assertIsInstance(caught.exception.__cause__, TimeoutError)
        self.assertEqual(caught.exception.data["stdout"], "parent exited\n")

    async def test_invalid_config_fails_before_launch(self) -> None:
        invalid = (
            {"command": " "}, {"timeout_ms": -1}, {"timeout_ms": True}, {"timeout_ms": 1.0},
            {"max_buffer_bytes": 0}, {"max_buffer_bytes": True}, {"max_buffer_bytes": None},
            {"token_metric": object()}, {"args": "not a sequence of individual arguments"},
        )
        for values in invalid:
            with self.subTest(values=values):
                with self.assertRaises(api.LLMRunnerError) as caught:
                    api.LLMRunner(api.LLMRunnerConfig(**({"command": sys.executable} | values)))
                self.assertEqual(caught.exception.type, "INVALID_OPTIONS")

    async def test_summarize_calls_same_runner_once_and_returns_stdout(self) -> None:
        class SummaryRunner(api.LLMRunner):
            calls: list[str]

            def __init__(self) -> None:
                super().__init__(api.LLMRunnerConfig(command=sys.executable))
                self.calls = []

            async def run(
                self, prompt: str, config: api.LLMRunnerRunConfig | None = None
            ) -> api.LLMRunnerResult:
                self.calls.append(prompt)
                return api.LLMRunnerResult("short", "diagnostic")

        runner = SummaryRunner()
        self.assertEqual(await runner.summarize("original"), "short")
        self.assertEqual(len(runner.calls), 1)
        self.assertIn("original", runner.calls[0])


class TokenMetricTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_estimate_counts_utf16_code_units(self) -> None:
        runner = child("raise AssertionError('no subprocess expected')")
        self.assertEqual(await runner.token_count(""), 0)
        self.assertEqual(await runner.token_count("😀😀a"), 2)
        self.assertEqual(await runner.token_count("four"), 1)

    async def test_custom_metric_is_reused_and_invalid_counts_are_structured(self) -> None:
        class Metric(api.LLMTokenMetric):
            async def _measure(self, text: str) -> object:
                return True if text == "invalid" else 3

        metric = Metric.init()
        runner = child("", token_metric=metric)
        self.assertEqual(await runner.token_count("valid"), 3)
        with self.assertRaises(api.LLMTokenMetricError) as caught:
            await runner.token_count("invalid")
        self.assertEqual(caught.exception.type, "INVALID_COUNT")
        self.assertIs(caught.exception.data["measurement"], True)
