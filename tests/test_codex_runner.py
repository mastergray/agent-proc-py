"""Hermetic checks for the Codex adapter and its JSONL result contract."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import agent_proc as api


_PROFILE = ["exec", "--ephemeral", "--sandbox", "read-only", "--color", "never"]


def codex_child(script: str, **options: object) -> api.CodexRunner:
    return api.CodexRunner(api.CodexRunnerConfig(
        command=sys.executable, prefix_args=("-c", script), **options,
    ))


class CodexRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_command_and_noninteractive_profile(self) -> None:
        runner = api.CodexRunner.init()
        self.assertIsInstance(runner, api.LLMRunner)

        async def fake_capture(command: str, args: tuple[str, ...], **options: object) -> None:
            self.assertEqual(command, "codex")
            self.assertEqual(list(args), [*_PROFILE, "--", "request"])
            capture = options["capture"]
            capture.stdout.extend(b"result")
            capture.returncode = 0

        with patch("agent_proc.runners.runner.capture_process", new=fake_capture):
            self.assertEqual(await runner.run("request"), api.LLMRunnerResult("result", ""))

    async def test_argv_order_and_literal_prompts_in_all_three_modes(self) -> None:
        script = "import json,sys; print(json.dumps({'type':'argv','args':sys.argv[1:]}))"
        runner = codex_child(script, model="gpt-6-luna", args=("--constructor", "value"))
        for mode in (None, "raw", "events"):
            for prompt in ("", "--not-an-option", "quotes ' and shell $ characters"):
                with self.subTest(mode=mode, prompt=prompt):
                    config = api.LLMRunnerRunConfig(
                        args=("--per-run",), stream_output=mode is not None, stream_mode=mode,
                    )
                    result = await runner.run(prompt, config)
                    profile = _PROFILE if mode != "events" else ["exec", "--json", *_PROFILE[1:]]
                    self.assertEqual(json.loads(result.result)["args"], [
                        *profile, "--model", "gpt-6-luna", "--constructor", "value", "--per-run", "--", prompt,
                    ])

    def test_invalid_model_is_rejected(self) -> None:
        for model in ("", " \t ", 3):
            with self.subTest(model=model):
                with self.assertRaises(api.LLMRunnerError) as caught:
                    api.CodexRunner(api.CodexRunnerConfig(model=model))
                self.assertEqual(caught.exception.type, "INVALID_OPTIONS")
                self.assertIn("model", caught.exception.data)

    async def test_raw_mode_keeps_both_pipes_visible(self) -> None:
        events: list[api.LLMRunnerStreamEvent] = []
        runner = codex_child("import sys; print('answer'); print('progress', file=sys.stderr)")
        result = await runner.run("hello", api.LLMRunnerRunConfig(stream_output=True, on_stream=events.append))
        self.assertEqual(result, api.LLMRunnerResult("answer\n", "progress\n"))
        raw = [event for event in events if isinstance(event, api.LLMRunnerOutputEvent)]
        self.assertEqual(len(raw), len(events))
        self.assertEqual({event.source for event in raw}, {"CodexRunner"})
        self.assertEqual("".join(e.chunk for e in raw if e.stream == "stdout"), "answer\n")
        self.assertEqual("".join(e.chunk for e in raw if e.stream == "stderr"), "progress\n")

    async def test_structured_fixture_handles_split_utf8_malformed_and_final_line(self) -> None:
        fixture = Path(__file__).with_name("fixtures") / "codex-stream.jsonl"
        content = fixture.read_bytes().rstrip(b"\n")
        cut = content.index("🐍".encode("utf-8")) + 2
        script = (
            "import os,sys,time\n"
            "from pathlib import Path\n"
            f"os.write(1, {content[:cut]!r})\n"
            "while not Path(sys.argv[-1]).exists(): time.sleep(.01)\n"
            f"os.write(1, {content[cut:]!r})\n"
            "os.write(2,b'notes')\n"
        )
        received: list[api.LLMRunnerStreamEvent] = []
        with TemporaryDirectory() as directory:
            gate = Path(directory, "thread-seen")

            def observe(event: api.LLMRunnerStreamEvent) -> None:
                received.append(event)
                if isinstance(event, api.CodexRunnerEvent) and event.type == "thread.started":
                    gate.touch()

            runner = codex_child(script, stream_output=True, stream_mode="events",
                                 on_stream=observe, timeout_ms=2_000)
            result = await runner.run(str(gate))
        self.assertEqual(result, api.LLMRunnerResult("final 🐍", "notes"))
        events = [event for event in received if isinstance(event, api.CodexRunnerEvent)]
        self.assertEqual(len(events), len(received))
        self.assertEqual([event.type for event in events], [
            "thread.started", "item.started", "item.completed", "item.completed", "item.completed",
            "turn.completed",
        ])
        self.assertEqual({event.source for event in events}, {"CodexRunner"})
        self.assertEqual(events[-1].payload["usage"]["output_tokens"], 3)
        self.assertIs(events[-1].raw, events[-1].payload)

    async def test_incomplete_or_nonassistant_items_do_not_replace_raw_fallback(self) -> None:
        output = '{"type":"item.updated","item":{"type":"agent_message","text":"partial"}}\n'
        runner = codex_child(f"import sys; sys.stdout.write({output!r})", stream_output=True, stream_mode="events")
        self.assertEqual((await runner.run("")).result, output)

    async def test_concurrent_runs_keep_final_results_separate_with_no_observers(self) -> None:
        script = (
            "import json,sys; "
            "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':sys.argv[-1]}}))"
        )
        runner = codex_child(script, stream_output=True, stream_mode="events")
        first, second = await asyncio.gather(runner.run("first"), runner.run("second"))
        self.assertEqual((first.result, second.result), ("first", "second"))

    async def test_structured_failure_preserves_original_output_and_exit_status(self) -> None:
        output = '{"type":"item.completed","item":{"type":"agent_message","text":"partial"}}'
        runner = codex_child(
            f"import sys; print({output!r}); print('fault', file=sys.stderr); sys.exit(7)",
            stream_output=True, stream_mode="events",
        )
        with self.assertRaises(api.LLMRunnerError) as caught:
            await runner.run("")
        self.assertEqual(caught.exception.type, "COMMAND_FAILED")
        self.assertEqual(caught.exception.data["stdout"], output + "\n")
        self.assertEqual(caught.exception.data["stderr"], "fault\n")
        self.assertEqual(caught.exception.data["exit_code"], 7)
