"""Async prompt construction tests driven by predictable runner responses."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import agent_proc as api

from support import StubRunner


class PromptTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def write_file(self, name: str, contents: str) -> Path:
        path = self.directory / name
        path.write_bytes(contents.encode("utf-8"))
        return path

    async def test_factory_chain_and_result_forwarding(self) -> None:
        class Prompt(api.LLMPrompt):
            pass

        runner = StubRunner()
        prompt = Prompt.init("Hello")
        self.assertIsInstance(prompt, Prompt)
        self.assertIs(prompt.append(", world!"), prompt)
        config = api.LLMRunnerRunConfig(args=("--test-option",))
        answer = await prompt.run(runner, config)
        self.assertEqual(runner.calls, [("Hello, world!", config)])
        self.assertIs(answer, runner.results[0])

    async def test_empty_prompt_still_calls_runner(self) -> None:
        runner = StubRunner()
        await api.LLMPrompt().run(runner)
        self.assertEqual(len(runner.calls), 1)
        self.assertEqual(runner.calls[0][0], "")

    async def test_file_is_read_at_run_time_each_time_without_cache(self) -> None:
        path = self.directory / "prompt.txt"
        runner = StubRunner()
        prompt = api.LLMPrompt("Header: ").append_file(path)
        self.write_file(path.name, "first 😀\r\n")
        await prompt.run(runner)
        self.write_file(path.name, "second é\n")
        await prompt.run(runner)
        self.assertEqual(
            [text for text, _ in runner.calls],
            ["Header: first 😀\r\n", "Header: second é\n"],
        )

    async def test_file_operations_chain_original_io_failure(self) -> None:
        path = self.directory / "missing.txt"
        operations = (
            ("append_file", (path,)),
            ("summarize_file", (path,)),
            ("truncate_file", (path, 3)),
            ("apply_template_file", (path, {"key": "value"})),
        )
        for method, args in operations:
            with self.subTest(method=method):
                runner = StubRunner()
                prompt = api.LLMPrompt("prefix")
                self.assertIs(getattr(prompt, method)(*args), prompt)
                with self.assertRaises(api.LLMPromptError) as caught:
                    await prompt.run(runner)
                self.assertEqual(caught.exception.type, "READ_FAILED")
                self.assertEqual(caught.exception.code, 1003)
                self.assertEqual(Path(caught.exception.data["path"]), path)
                self.assertIsInstance(caught.exception.__cause__, FileNotFoundError)
                self.assertEqual(runner.calls, [])

    async def test_summarize_transforms_so_far_or_appends_supplied_content(self) -> None:
        path = self.write_file("summary.txt", "from file")
        runner = StubRunner()
        prompt = api.LLMPrompt("original")
        self.assertIs(prompt.summarize(), prompt)
        self.assertIs(prompt.summarize_text("provided"), prompt)
        self.assertIs(prompt.summarize_file(path), prompt)
        self.assertEqual(runner.summaries, [])
        await prompt.run(runner)
        self.assertEqual(runner.summaries, ["original", "provided", "from file"])
        self.assertEqual(runner.calls[0][0], "summary(original)summary(provided)summary(from file)")

    async def test_summarize_and_metric_errors_propagate_without_wrapping(self) -> None:
        failure = RuntimeError("mocked runner failure")

        async def fail(_text: str) -> int:
            raise failure

        async def fail_summary(_text: str) -> str:
            raise failure

        for operation in ("summarize", "truncate"):
            with self.subTest(operation=operation):
                runner = StubRunner(summary=fail_summary, measure=fail)
                prompt = api.LLMPrompt("prefix")
                if operation == "summarize":
                    prompt.summarize()
                else:
                    prompt.truncate(1)
                with self.assertRaises(RuntimeError) as caught:
                    await prompt.run(runner)
                self.assertIs(caught.exception, failure)
                self.assertEqual(runner.calls, [])

    async def test_truncation_uses_longest_whole_character_prefix(self) -> None:
        path = self.write_file("prefix.txt", "漢字😃漢")
        runner = StubRunner()
        prompt = api.LLMPrompt("é😀abc").truncate(2).truncate_text("xyz", 1)
        self.assertIs(prompt.truncate_file(path, 3), prompt)
        await prompt.run(runner)
        self.assertEqual(runner.calls[0][0], "é😀x漢字😃")

    async def test_zero_budget_yields_empty_and_full_budget_preserves_input(self) -> None:
        runner = StubRunner()
        await api.LLMPrompt("discarded").truncate(0).run(runner)
        await api.LLMPrompt("keep me").truncate(7).run(runner)
        self.assertEqual([text for text, _ in runner.calls], ["", "keep me"])

    async def test_invalid_budgets_fail_when_registering_an_operation(self) -> None:
        path = self.directory / "not-read.txt"
        for budget in (-1, 1.5, 1.0, float("nan"), float("inf"), True, "2"):
            for method, args in (
                ("truncate", (budget,)),
                ("truncate_text", ("abc", budget)),
                ("truncate_file", (path, budget)),
            ):
                with self.subTest(budget=budget, method=method):
                    prompt = api.LLMPrompt("prefix")
                    with self.assertRaises(api.LLMPromptError) as caught:
                        getattr(prompt, method)(*args)
                    self.assertEqual(caught.exception.type, "INVALID_OPTIONS")
                    self.assertEqual(caught.exception.code, 1001)

    async def test_templates_transform_or_append_in_pipeline_order(self) -> None:
        path = self.write_file("template.txt", "[[tail]]")
        runner = StubRunner()
        prompt = api.LLMPrompt("[[name]]").apply_template({"name": "Ada"}).append("|")
        options = api.LLMPromptTemplateOptions(delimiter=("{{", "}}"), strict=False)
        prompt.apply_template_text("{{number}}:{{missing}}", {"number": 2.0}, options)
        prompt.apply_template_file(path, {"tail": "!"}).truncate(10)
        await prompt.run(runner)
        self.assertEqual(runner.calls[0][0], "Ada|2.0:{{")

    async def test_template_validation_is_deferred_and_preserves_template_error_type(self) -> None:
        runner = StubRunner()
        options = api.LLMPromptTemplateOptions(delimiter=("", ">>"))
        invalid = api.LLMPrompt("text").apply_template({}, options)
        unresolved = api.LLMPrompt("[[missing]]").apply_template({})
        for prompt, code in ((invalid, "INVALID_OPTIONS"), (unresolved, "TEMPLATE_VALUE_NOT_FOUND")):
            with self.subTest(code=code):
                with self.assertRaises(api.LLMPromptTemplateError) as caught:
                    await prompt.run(runner)
                self.assertEqual(caught.exception.type, code)
        self.assertEqual(runner.calls, [])

    async def test_join_renders_same_pipeline_twice_without_extra_final_runner_calls(self) -> None:
        runner = StubRunner()
        joined = api.LLMPrompt("nested").summarize()
        outer = api.LLMPrompt("before ").join(joined).append(" / ").join(joined)
        await outer.run(runner)
        self.assertEqual(runner.summaries, ["nested", "nested"])
        self.assertEqual(len(runner.calls), 1)
        self.assertEqual(runner.calls[0][0], "before summary(nested) / summary(nested)")

    async def test_join_preserves_the_nested_error(self) -> None:
        runner = StubRunner()
        joined = api.LLMPrompt("[[missing]]").apply_template()
        with self.assertRaises(api.LLMPromptTemplateError) as caught:
            await api.LLMPrompt().join(joined).run(runner)
        self.assertEqual(caught.exception.data["key"], "missing")
        self.assertEqual(runner.calls, [])


class PromptCacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_cache_reuses_rendered_text_but_not_runner_result(self) -> None:
        runner = StubRunner()
        prompt = api.LLMPrompt("draft", api.LLMPromptOptions(cache=True)).summarize()

        first = await prompt.run(runner)
        prompt.append(" updated")
        second = await prompt.run(runner)
        self.assertIsNot(first, second)
        self.assertEqual([text for text, _ in runner.calls], ["summary(draft)"] * 2)
        self.assertEqual(runner.summaries, ["draft"])

        self.assertIs(prompt.reset_cache(), prompt)
        await prompt.run(runner)
        self.assertEqual(runner.summaries, ["draft", "draft"])
        self.assertEqual(runner.calls[-1][0], "summary(draft) updated")

    async def test_reset_cache_with_default_disabled_fails(self) -> None:
        prompt = api.LLMPrompt("draft")
        with self.assertRaises(api.LLMPromptError) as caught:
            prompt.reset_cache()
        self.assertEqual(caught.exception.type, "INVALID_OPTIONS")

    async def test_join_uses_inner_cache_even_when_outer_cache_is_disabled(self) -> None:
        runner = StubRunner()
        joined = api.LLMPrompt("nested", api.LLMPromptOptions(cache=True)).summarize()
        outer = api.LLMPrompt("outer ").join(joined)
        await outer.run(runner)
        await outer.run(runner)
        self.assertEqual(runner.summaries, ["nested"])
        self.assertEqual([text for text, _ in runner.calls], ["outer summary(nested)"] * 2)

    async def test_failed_render_does_not_populate_cache(self) -> None:
        attempts = 0
        failure = RuntimeError("first render failed")

        async def summarize(text: str) -> str:
            nonlocal attempts
            attempts += 1
            if attempts == 2:
                raise failure
            return text.upper()

        runner = StubRunner(summary=summarize)
        prompt = api.LLMPrompt("first", api.LLMPromptOptions(cache=True))
        prompt.summarize().summarize_text("second")
        with self.assertRaises(RuntimeError) as caught:
            await prompt.run(runner)
        self.assertIs(caught.exception, failure)
        self.assertEqual(runner.calls, [])

        await prompt.run(runner)
        await prompt.run(runner)
        self.assertEqual(runner.summaries, ["first", "second"] * 2)
        self.assertEqual([text for text, _ in runner.calls], ["FIRSTSECOND"] * 2)

    async def test_runner_failure_does_not_invalidate_successfully_rendered_text(self) -> None:
        failure = RuntimeError("final invocation failed")
        failing = StubRunner(run_error=failure)
        replacement = StubRunner()
        prompt = api.LLMPrompt("reuse", api.LLMPromptOptions(cache=True)).summarize()
        with self.assertRaises(RuntimeError) as caught:
            await prompt.run(failing)
        self.assertIs(caught.exception, failure)

        await prompt.run(replacement)
        self.assertEqual(failing.summaries, ["reuse"])
        self.assertEqual(replacement.summaries, [])
        self.assertEqual(replacement.calls[0][0], "summary(reuse)")

    async def test_overlapping_first_calls_render_independently(self) -> None:
        entered = [asyncio.Event(), asyncio.Event()]
        release = asyncio.Event()
        count = 0

        async def summarize(_text: str) -> str:
            nonlocal count
            index = count
            count += 1
            entered[index].set()
            await release.wait()
            return f"render {index}"

        runner = StubRunner(summary=summarize)
        prompt = api.LLMPrompt("draft", api.LLMPromptOptions(cache=True)).summarize()
        async with asyncio.timeout(2), asyncio.TaskGroup() as tasks:
            tasks.create_task(prompt.run(runner))
            await entered[0].wait()
            tasks.create_task(prompt.run(runner))
            await entered[1].wait()
            release.set()

        self.assertCountEqual([text for text, _ in runner.calls], ["render 0", "render 1"])
        await prompt.run(runner)
        self.assertEqual(count, 2)
        self.assertIn(runner.calls[-1][0], ("render 0", "render 1"))
