"""Prompt operations and cache reset remain consistent across overlapping runs."""

import asyncio
import unittest

import agent_proc as api

from support import StubRunner


class PromptConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def test_in_progress_render_does_not_pick_up_later_operations(self) -> None:
        started, release = asyncio.Event(), asyncio.Event()

        async def summarize(text: str) -> str:
            started.set()
            await release.wait()
            return f"old:{text}"

        prompt = api.LLMPrompt("draft").summarize()
        old = StubRunner(summary=summarize)
        newer = StubRunner()
        async with asyncio.timeout(3), asyncio.TaskGroup() as tasks:
            tasks.create_task(prompt.run(old))
            await started.wait()
            prompt.append(" revised")
            await prompt.run(newer)
            release.set()

        self.assertEqual(old.calls[0][0], "old:draft")
        self.assertEqual(newer.calls[0][0], "summary(draft) revised")

    async def test_render_started_before_reset_cannot_overwrite_new_cache(self) -> None:
        started, release = asyncio.Event(), asyncio.Event()

        async def summarize(text: str) -> str:
            started.set()
            await release.wait()
            return f"old:{text}"

        prompt = api.LLMPrompt("draft", api.LLMPromptOptions(cache=True)).summarize()
        old = StubRunner(summary=summarize)
        fresh = StubRunner()
        later = StubRunner()
        async with asyncio.timeout(3), asyncio.TaskGroup() as tasks:
            tasks.create_task(prompt.run(old))
            await started.wait()
            prompt.reset_cache().append(" revised")
            await prompt.run(fresh)
            release.set()

        await prompt.run(later)
        self.assertEqual(old.calls[0][0], "old:draft")
        self.assertEqual(fresh.calls[0][0], "summary(draft) revised")
        self.assertEqual(later.calls[0][0], fresh.calls[0][0])
        self.assertEqual(later.summaries, [])

    async def test_reset_does_not_let_prior_render_refill_an_empty_cache(self) -> None:
        started, release = asyncio.Event(), asyncio.Event()

        async def summarize(text: str) -> str:
            started.set()
            await release.wait()
            return f"before reset:{text}"

        prompt = api.LLMPrompt("draft", api.LLMPromptOptions(cache=True)).summarize()
        old = StubRunner(summary=summarize)
        fresh = StubRunner()
        async with asyncio.timeout(3), asyncio.TaskGroup() as tasks:
            tasks.create_task(prompt.run(old))
            await started.wait()
            prompt.reset_cache()
            release.set()

        await prompt.run(fresh)
        self.assertEqual(old.calls[0][0], "before reset:draft")
        self.assertEqual(fresh.summaries, ["draft"])
        self.assertEqual(fresh.calls[0][0], "summary(draft)")
