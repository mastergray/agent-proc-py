# Agent Proc for Python

A Python port of `ctg-ai-agent-proc` for constructing prompts, invoking command-line LLMs, and routing tasks to named agents through Hive Queue. It supports prompt templates, serial agent workflows, and buffered and streaming execution with Claude Code and Codex. See the [roadmap](docs/ROADMAP.md) for milestones.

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

## Run with Codex Luna

`CodexRunner` uses the installed, authenticated Codex CLI. It runs `codex exec` with a read-only sandbox, no persisted session, and no ANSI color by default. Use `model="gpt-6-luna"` to select GPT-6 Luna, or omit `model` to let the CLI select it. [Codex non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode) · [OpenAI model catalog](https://developers.openai.com/api/docs/models)

```python
from agent_proc import CodexRunner, CodexRunnerConfig

runner = CodexRunner(CodexRunnerConfig(model="gpt-6-luna", timeout_ms=45_000))
```

The opt-in check makes two short requests, one buffered and one structured, from a temporary directory. It can consume Codex usage and does not run by default. Set `AGENT_PROC_CODEX_MODEL` to override the test model.

```sh
AGENT_PROC_LIVE_CODEX=1 python -m unittest discover -s tests -p 'test_codex_live.py' -v
```

## Stream output

By default, `run()` waits for the subprocess to exit and returns its captured output. Set `stream_output=True` to observe progress before then. You still get a final `LLMRunnerResult`, and the same deadline and per-stream byte caps apply.

- **Raw mode** is the default when streaming is enabled. The observer receives `LLMRunnerOutputEvent` values with a `stream` name and a decoded text `chunk`. Chunk boundaries can vary.
- **Structured mode** uses `stream_mode="events"` with an adapter that supports it. Claude and Codex emit `ClaudeRunnerEvent` and `CodexRunnerEvent` values with an optional `type` and original JSON `payload`. Stderr is still captured in the final result. Codex uses the text of the last completed assistant message as `result`; if none is recognized, it returns raw stdout instead.

```python
from agent_proc import ClaudeRunner, ClaudeRunnerEvent, LLMRunnerRunConfig, LLMRunnerStreamEvent


async def review(runner: ClaudeRunner, prompt: str) -> str:
    def observe(event: LLMRunnerStreamEvent) -> None:
        if isinstance(event, ClaudeRunnerEvent) and event.type is not None:
            print(event.type)

    response = await runner.run(
        prompt,
        LLMRunnerRunConfig(stream_output=True, stream_mode="events", on_stream=observe),
    )
    return response.result
```

`on_stream` is synchronous. Keep the callback short so it doesn't delay subprocess reads. An observer exception won't stop the subprocess. To verify structured streaming with one opt-in Sonnet request, run the following command.

```sh
AGENT_PROC_LIVE_CLAUDE_STREAM=1 python -m unittest discover -s tests -p 'test_claude_stream_live.py' -v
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
