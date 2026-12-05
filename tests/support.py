"""Runner doubles used by prompt tests without starting a subprocess."""

from collections.abc import Awaitable, Callable

import agent_proc as api


class StubRunner:
    def __init__(
        self,
        *,
        summary: Callable[[str], Awaitable[str]] | None = None,
        measure: Callable[[str], Awaitable[int]] | None = None,
        run_error: Exception | None = None,
    ) -> None:
        self.calls: list[tuple[str, object]] = []
        self.summaries: list[str] = []
        self.measurements: list[str] = []
        self._summary = summary
        self._measure = measure
        self._run_error = run_error
        self.results: list[object] = []

    async def run(self, prompt: str, config: object = None) -> object:
        self.calls.append((prompt, config))
        if self._run_error is not None:
            raise self._run_error
        result = api.LLMRunnerResult(result=f"response {len(self.calls)}", error="diagnostic")
        self.results.append(result)
        return result

    async def summarize(self, text: str) -> str:
        self.summaries.append(text)
        if self._summary is not None:
            return await self._summary(text)
        return f"summary({text})"

    async def token_count(self, text: str) -> int:
        self.measurements.append(text)
        if self._measure is not None:
            return await self._measure(text)
        # One character per token makes prefix boundaries unambiguous.
        return len(text)
