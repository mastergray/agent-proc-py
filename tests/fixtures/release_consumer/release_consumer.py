"""A standalone Agent Proc consumer that needs neither a CLI nor credentials."""

import asyncio
from importlib.metadata import distribution
import json
from pathlib import Path
import sys

from agent_proc import (
    AgentContext,
    AgentProc,
    AgentProcConfig,
    LLMPrompt,
    LLMRunner,
    LLMRunnerConfig,
    LLMRunnerResult,
    LLMRunnerRunConfig,
)


class MockRunner(LLMRunner):
    async def run(
        self, prompt: str, config: LLMRunnerRunConfig | None = None
    ) -> LLMRunnerResult:
        return LLMRunnerResult(result=f"mock response to {prompt}", error="")


def require_wheel_install() -> None:
    from agent_proc import __file__ as package_file

    if package_file is None or not Path(package_file).resolve().is_relative_to(Path(sys.prefix).resolve()):
        raise RuntimeError("Agent Proc must be installed in this environment, not imported from its source tree")


async def main() -> None:
    finished: asyncio.Future[object] = asyncio.get_running_loop().create_future()
    prompts = {"review": LLMPrompt("review the plan for ")}

    async def on_halt(value: object) -> None:
        if isinstance(value, Exception):
            finished.set_exception(value)
        else:
            finished.set_result(value)

    async def planner(ctx: AgentContext) -> None:
        await ctx.send("review", ctx.task.data)
        ctx.done()

    async def reviewer(ctx: AgentContext) -> None:
        # Join a task-specific prompt rather than mutating the shared one.
        prompt = LLMPrompt().join(ctx.get_prompt("review")).append(str(ctx.task.data))
        answer = await prompt.run(ctx.runner, LLMRunnerRunConfig())
        await ctx.halt({"answer": answer.result, "sender": ctx.task.from_id})

    proc = AgentProc.init(AgentProcConfig(prompts=prompts, on_halt=on_halt))
    proc.runner("mock", MockRunner(LLMRunnerConfig(command=sys.executable)))
    proc.agent("plan", "mock", planner).agent("review", "mock", reviewer)
    await proc.start("plan", "a release")
    payload = await asyncio.wait_for(finished, timeout=4)
    print(json.dumps({"version": distribution("agent-proc-py").version, "result": payload}))


if __name__ == "__main__":
    if "--require-wheel" in sys.argv[1:]:
        require_wheel_install()
    asyncio.run(main())
