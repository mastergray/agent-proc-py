"""Verify raw and Claude-structured streaming without live model calls."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import agent_proc as api


def runner(script: str, *, claude: bool = False, **options: object) -> api.LLMRunner:
    args = ("-c", script)
    if claude:
        return api.ClaudeRunner(api.ClaudeRunnerConfig(command=sys.executable, prefix_args=args, **options))
    return api.LLMRunner(api.LLMRunnerConfig(command=sys.executable, prefix_args=args, **options))


class RawStreamingTests(unittest.IsolatedAsyncioTestCase):
    async def test_streams_before_subprocess_exits_and_decodes_split_utf8(self) -> None:
        script = (
            "import os, sys, time\n"
            "from pathlib import Path\n"
            "os.write(1, b'start:'+bytes([240,159]))\n"
            "while not Path(sys.argv[1]).exists(): time.sleep(.01)\n"
            "os.write(1, bytes([152,128])+b':end')\n"
            "os.write(2, b'diagnostic')\n"
        )
        with TemporaryDirectory() as directory:
            gate = Path(directory, "observed")
            events: list[api.LLMRunnerStreamEvent] = []

            def observe(event: api.LLMRunnerStreamEvent) -> None:
                events.append(event)
                if isinstance(event, api.LLMRunnerOutputEvent) and event.stream == "stdout":
                    gate.touch()

            result = await runner(script, timeout_ms=2_000).run(
                str(gate), api.LLMRunnerRunConfig(stream_output=True, on_stream=observe)
            )
        self.assertEqual(result, api.LLMRunnerResult("start:😀:end", "diagnostic"))
        self.assertTrue(all(isinstance(event, api.LLMRunnerOutputEvent) for event in events))
        self.assertTrue(all(event.source == "LLMRunner" for event in events))
        for stream, expected in (("stdout", result.result), ("stderr", result.error)):
            self.assertEqual("".join(event.chunk for event in events if event.stream == stream), expected)

    async def test_defaults_can_be_disabled_or_overridden_for_one_run(self) -> None:
        inherited: list[api.LLMRunnerStreamEvent] = []
        override: list[api.LLMRunnerStreamEvent] = []
        child = runner("print('output', end='')", stream_output=True, on_stream=inherited.append)
        result = await child.run("", api.LLMRunnerRunConfig(stream_output=False))
        self.assertEqual(result.result, "output")
        self.assertEqual(inherited, [])
        await child.run("", api.LLMRunnerRunConfig(on_stream=override.append))
        self.assertTrue(override)
        self.assertEqual(inherited, [])
        await child.run("")
        self.assertTrue(inherited)

    async def test_streaming_without_observer_preserves_result(self) -> None:
        child = runner("import sys; print('reply'); print('note', file=sys.stderr)", stream_output=True)
        self.assertEqual(await child.run(""), api.LLMRunnerResult("reply\n", "note\n"))

    async def test_invalid_options_are_rejected_without_starting_a_child(self) -> None:
        def observe(_event: api.LLMRunnerStreamEvent) -> None:
            pass

        for options in (
            {"on_stream": observe}, {"stream_mode": "raw"}, {"stream_output": 1},
            {"stream_output": True, "stream_mode": "not-a-mode"},
            {"stream_output": True, "on_stream": "not-callable"},
        ):
            with self.subTest(options=options):
                with self.assertRaises(api.LLMRunnerError) as caught:
                    api.LLMRunner(api.LLMRunnerConfig(command="/not/a/command", **options))
                self.assertEqual(caught.exception.type, "INVALID_OPTIONS")

        child = api.LLMRunner(api.LLMRunnerConfig(command="/not/a/command", stream_output=True))
        with self.assertRaises(api.LLMRunnerError) as caught:
            await child.run("", api.LLMRunnerRunConfig(stream_output=False, on_stream=observe))
        self.assertEqual(caught.exception.type, "INVALID_OPTIONS")

    async def test_observer_exception_does_not_change_child_execution(self) -> None:
        seen: list[api.LLMRunnerStreamEvent] = []

        def failing(event: api.LLMRunnerStreamEvent) -> None:
            seen.append(event)
            raise RuntimeError("observer failure")

        child = runner("print('reply')", stream_output=True, on_stream=failing)
        self.assertEqual((await child.run("")).result, "reply\n")
        self.assertTrue(seen)

    async def test_cap_keeps_same_byte_prefix_in_callbacks_and_error_data(self) -> None:
        events: list[api.LLMRunnerStreamEvent] = []
        child = runner("import os; os.write(1, b'abcdef')", stream_output=True, on_stream=events.append, max_buffer_bytes=4)
        with self.assertRaises(api.LLMRunnerError) as caught:
            await child.run("")
        self.assertEqual(caught.exception.type, "COMMAND_FAILED")
        self.assertEqual(caught.exception.data["stdout"], "abcd")
        self.assertEqual("".join(event.chunk for event in events), "abcd")

    async def test_streaming_nonzero_exit_preserves_stdout_and_stderr(self) -> None:
        events: list[api.LLMRunnerStreamEvent] = []
        child = runner(
            "import sys; print('partial'); print('reason', file=sys.stderr); sys.exit(3)",
            stream_output=True, on_stream=events.append,
        )
        with self.assertRaises(api.LLMRunnerError) as caught:
            await child.run("")
        self.assertEqual(caught.exception.type, "COMMAND_FAILED")
        self.assertEqual(caught.exception.data["exit_code"], 3)
        self.assertEqual(caught.exception.data["stdout"], "partial\n")
        self.assertEqual(caught.exception.data["stderr"], "reason\n")
        self.assertEqual({event.stream for event in events}, {"stdout", "stderr"})

    async def test_timeout_and_cancellation_preserve_streaming_semantics(self) -> None:
        script = "import time; print('started', flush=True); time.sleep(10)"
        seen = asyncio.Event()

        def observe(_event: api.LLMRunnerStreamEvent) -> None:
            seen.set()

        child = runner(script, stream_output=True, on_stream=observe, timeout_ms=500)
        with self.assertRaises(api.LLMRunnerError) as caught:
            await child.run("")
        self.assertIsInstance(caught.exception.__cause__, TimeoutError)
        self.assertEqual(caught.exception.data["stdout"], "started\n")
        self.assertTrue(seen.is_set())

        seen.clear()
        task = asyncio.create_task(runner(script, stream_output=True, on_stream=observe).run(""))
        try:
            await asyncio.wait_for(seen.wait(), 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(task, 2)
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)


class ClaudeStreamingTests(unittest.IsolatedAsyncioTestCase):
    async def test_event_profile_switches_output_format_and_keeps_prompt_last(self) -> None:
        script = "import json, sys; print(json.dumps({'type':'argv','args':sys.argv[1:]}))"
        child = runner(script, claude=True, model="sonnet")
        for mode in ("raw", "events"):
            with self.subTest(mode=mode):
                result = await child.run(
                    "--literal", api.LLMRunnerRunConfig(stream_output=True, stream_mode=mode)
                )
                args = json.loads(result.result)["args"]
                profile = ["--safe-mode", "--print", "--output-format", "text"]
                if mode == "events":
                    profile = ["--safe-mode", "--print", "--output-format", "stream-json", "--verbose"]
                self.assertEqual(args, [*profile, "--model", "sonnet", "--", "--literal"])

    async def test_parses_fixture_split_mid_character_with_unterminated_final_line(self) -> None:
        fixture = Path(__file__).with_name("fixtures") / "claude-stream.jsonl"
        data = fixture.read_bytes().rstrip(b"\n")
        split = data.index("😀".encode()) + 2
        script = (
            "import os,sys,time\n"
            "from pathlib import Path\n"
            f"os.write(1, {data[:split]!r})\n"
            "while not Path(sys.argv[-1]).exists(): time.sleep(.01)\n"
            f"os.write(1, {data[split:]!r})\n"
            "os.write(2,b'notes')\n"
        )
        received: list[api.LLMRunnerStreamEvent] = []
        with TemporaryDirectory() as directory:
            gate = Path(directory, "init-seen")

            def observe(event: api.LLMRunnerStreamEvent) -> None:
                received.append(event)
                if isinstance(event, api.ClaudeRunnerEvent) and event.type == "system":
                    gate.touch()

            child = runner(script, claude=True, stream_output=True, stream_mode="events",
                           on_stream=observe, timeout_ms=2_000)
            result = await child.run(str(gate))
        self.assertEqual(result, api.LLMRunnerResult("final 😀", "notes"))
        self.assertTrue(all(isinstance(event, api.ClaudeRunnerEvent) for event in received))
        self.assertEqual([event.type for event in received], ["system", "assistant", "result"])
        self.assertEqual([event.source for event in received], ["ClaudeRunner"] * 3)
        self.assertEqual(received[1].payload["message"]["content"][0]["text"], "draft 😀")

    async def test_result_falls_back_to_assistant_text_then_raw_stdout(self) -> None:
        assistant = '{"type":"assistant","message":{"content":[{"text":"one"},{"text":"two"}]}}'
        for output, expected in ((assistant + "\n", "onetwo"), ("unknown\n", "unknown\n")):
            with self.subTest(output=output):
                child = runner(f"import sys; sys.stdout.write({output!r})", claude=True,
                               stream_output=True, stream_mode="events")
                self.assertEqual((await child.run("")).result, expected)

    async def test_concurrent_runs_keep_events_and_final_results_separate(self) -> None:
        script = "import json,sys; print(json.dumps({'type':'result','result':sys.argv[-1]}))"
        child = runner(script, claude=True, stream_output=True, stream_mode="events")
        observers: list[list[api.LLMRunnerStreamEvent]] = [[], []]
        replies = await asyncio.gather(*(
            child.run(label, api.LLMRunnerRunConfig(on_stream=events.append))
            for label, events in zip(("one", "two"), observers)
        ))
        self.assertEqual([reply.result for reply in replies], ["one", "two"])
        for expected, (event,) in zip(("one", "two"), observers):
            self.assertEqual(event.payload["result"], expected)

    async def test_event_mode_failure_keeps_raw_capture_not_reconstructed_result(self) -> None:
        line = '{"type":"result","result":"partial answer"}'
        child = runner(f"import sys; print({line!r}); sys.exit(2)", claude=True,
                       stream_output=True, stream_mode="events")
        with self.assertRaises(api.LLMRunnerError) as caught:
            await child.run("")
        self.assertEqual(caught.exception.data["stdout"], line + "\n")
