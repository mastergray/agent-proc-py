# Agent Proc for Python

A Python port of `ctg-ai-agent-proc` for constructing prompts, invoking command-line LLMs, and routing tasks to named agents through Hive Queue. The package supports prompt templates, buffered command execution, serial agent workflows, and a buffered Claude Code adapter. Streaming and the Codex adapter are later milestones in the [roadmap](docs/ROADMAP.md).

## Example without an LLM

This runs a planner-to-reviewer workflow with a fake runner. It uses the same agent and prompt APIs as a CLI-backed workflow, without invoking an external command.

```python
import asyncio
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


class FakeRunner(LLMRunner):
    async def run(
        self, prompt: str, config: LLMRunnerRunConfig | None = None
    ) -> LLMRunnerResult:
        return LLMRunnerResult(result=f"Mock response to {prompt}", error="")


async def plan(ctx: AgentContext) -> None:
    await ctx.send("review", f"Plan for {ctx.task.data}")
    ctx.done()  # Free this task's slot so the reviewer can start.


async def review(ctx: AgentContext) -> None:
    prompt = LLMPrompt("review this: [[plan]]").apply_template({"plan": str(ctx.task.data)})
    response = await prompt.run(ctx.runner)
    await ctx.halt(response.result)


async def main() -> None:
    finished = asyncio.Event()

    async def on_halt(value: object) -> None:
        print(value)
        finished.set()

    proc = AgentProc(AgentProcConfig(on_halt=on_halt))
    proc.runner("mock", FakeRunner(LLMRunnerConfig(command=sys.executable)))
    proc.agent("plan", "mock", plan).agent("review", "mock", review)
    await proc.start("plan", "a release")
    await finished.wait()  # Serial start awaits the first task, not the workflow.


asyncio.run(main())
```

For a real command, configure an executable and its argv with `LLMRunnerConfig`. The runner passes the prompt as the final argument without using a shell. It returns captured stdout as `result` and stderr as `error`. Output is capped at 1 MiB per stream by default. Set `timeout_ms` when a run should have a deadline. Queue halt stops dispatch but does not cancel running subprocesses.

See the [spec](docs/spec.md) for configuration, prompt caching, and error contracts.

## Run with Claude Sonnet

`ClaudeRunner` uses an installed, authenticated Claude Code CLI. Pass it to `LLMPrompt.run()` or register it with `AgentProc.runner()` in place of the fake runner.

```python
from agent_proc import ClaudeRunner, ClaudeRunnerConfig

runner = ClaudeRunner(ClaudeRunnerConfig(model="sonnet", timeout_ms=45_000))
```

The adapter uses `--safe-mode --print --output-format text` and sends the prompt as the final positional argument. If you omit `model`, Claude Code chooses it. Pass a full model ID if you need reproducibility instead of the moving `sonnet` alias. [Claude Code CLI reference](https://code.claude.com/docs/en/cli-reference)

The opt-in checks make three short calls, including a two-agent workflow. They use temporary working directories, disable tools and session persistence, and set per-call deadlines and budget caps. They can consume Claude usage. Set `AGENT_PROC_CLAUDE_MODEL` to override the default `sonnet` alias.

```sh
AGENT_PROC_LIVE_CLAUDE=1 python -m unittest discover -s tests -p 'test_claude_live.py' -v
```

## Development

Use Python 3.11 or newer. The dependency is pinned to the Hive Queue 0.1.0 release commit on GitHub. Installing from source requires Git and access to GitHub, but the default tests do not need network access, vendor CLIs, or credentials once the package is installed.

```sh
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
python -m unittest discover -s tests -v
```

The default suite uses fake runner responses and controlled local child commands. It does not send prompts to a live model.
