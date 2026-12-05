# Agent Proc for Python

Agent Proc is a Python library for composing prompts, running command-line LLMs, and routing work to named agents. Use its prompt builder and runners on their own, or build serial or concurrent workflows on Hive Queue. Claude Code and Codex both support buffered and streaming output. See the [roadmap](docs/ROADMAP.md) for milestones.

## Install

Agent Proc requires Python 3.11 or newer and targets POSIX. Release checks cover Linux on Python 3.11 and 3.12. Windows launchers are outside the supported scope.

Both install paths use Git to fetch `hive-queue-py` from the GitHub commit pinned in `pyproject.toml`. You'll need Git installed and access to that repo. You don't need a separate Hive Queue checkout or a `requirements.txt`.

### Use In A Project

Install the tagged release in your project's Python environment. There's no need to clone the Agent Proc repo. The distribution is named `agent-proc-py`, and its Python import is `agent_proc`.

```sh
python -m pip install "agent-proc-py @ git+https://github.com/mastergray/agent-proc-py.git@v1.0.0"
```

You can also install a locally built `agent_proc_py-1.0.0-py3-none-any.whl`. See the [changelog](CHANGELOG.md) for release details.

When using `uv` to resolve the wheel as a dependency of another project through `--find-links`, supply the pinned Hive Queue Git source as a direct requirement or constraint. The [independent consumer fixture](tests/fixtures/release_consumer) pins Agent Proc to `1.0.0` and supplies a matching `constraints.txt`.

### Run The Examples

If you've already installed the release, skip straight to the [Quickstart](#quickstart). To try the examples while exploring or editing Agent Proc's source, clone the repo and install it in editable mode. If you've already cloned it, start from the repo root and skip the first two commands.

```sh
git clone https://github.com/mastergray/agent-proc-py.git
cd agent-proc-py
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

The `.` refers to your Agent Proc checkout. The `-e` makes the install editable, so changes to the Python source take effect without reinstalling.

## Quickstart

After either install, check that Python can import Agent Proc.

```sh
python -c "from agent_proc import AgentProc; print('Ready')"
```

Once the import check prints `Ready`, copy the [example without an LLM](#example-without-an-llm) into `example.py` and run `python example.py` in the same terminal. It runs a planner-to-reviewer workflow offline. Live requests need the corresponding authenticated Claude Code or Codex CLI.

## How This Works

For a single request, use a **prompt** and a **runner**. The prompt prepares the text you want to send. You can use an optional **template** to fill in blanks, turning `Review [[topic]]` into `Review the release notes`. Calling `await prompt.run(runner)` sends the finished text through the runner, which invokes a command such as Claude Code or Codex and returns its output.

Add **`AgentProc`** when work needs to pass between named agents. For example, a planner can create a plan and hand it off to a reviewer. `AgentProc` uses Hive Queue to route the work to the reviewer.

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

The planner receives the seed task, queues a review task, and calls `done()` to release its slot. The reviewer renders a template, runs it, and passes the answer to the halt handler. A worker returning isn't the same as finishing a task. Call `ctx.done()` to continue processing or `await ctx.halt(value)` to complete the task and stop new dispatch.

## Build a prompt without a queue

Chain operations in the order you want them applied. The example uses the Python executable to echo the rendered prompt, so it needs no LLM account.

```python
import asyncio
import sys

from agent_proc import LLMPrompt, LLMRunner, LLMRunnerConfig


async def main() -> None:
    runner = LLMRunner(LLMRunnerConfig(
        command=sys.executable,
        args=("-c", "import sys; print(sys.argv[-1])"),
        timeout_ms=3_000,
    ))
    prompt = (
        LLMPrompt("Write a short review of [[topic]].")
        .apply_template({"topic": "the release notes"})
        .append(" Give one suggestion.")
    )
    reply = await prompt.run(runner)
    print(reply.result, end="")


asyncio.run(main())
```

| Operations | What happens at render time |
| --- | --- |
| `append`, `append_file` | Add literal text or read and add a UTF-8 file. Relative paths are relative to the Python process, not the runner's `cwd`. |
| `summarize`, `summarize_text`, `summarize_file` | Replace the prompt so far with its summary, or append the summary of the supplied text or file. Summarizing uses the supplied runner and can make a separate model call. |
| `truncate`, `truncate_text`, `truncate_file` | Keep the longest prefix within the estimated token budget, either replacing the prompt so far or appending a shortened source. Zero produces an empty prefix. Custom metrics used for truncation must not report fewer tokens as a prefix grows. |
| `apply_template`, `apply_template_text`, `apply_template_file` | Replace placeholders in the prompt so far, or render and append a separate source. |
| `join(other)` | Render another prompt with the same runner and append its text. This doesn't make a separate final request for the joined prompt. |

`LLMPromptTemplate(LLMPromptTemplateConfig(...)).apply(text)` is the standalone form. Pass `values`, a literal opening and closing `delimiter` pair (default `("[[", "]]")`), and `strict` (default `True`). Missing keys raise in strict mode and remain untouched otherwise. Pipeline template methods take the values mapping and optional `LLMPromptTemplateOptions` to override the delimiters or strictness.

`LLMPromptOptions(cache=True)` reuses the rendered prompt, **not** the model response. Every call still invokes the runner with that text. Caching defaults off. After editing a cached prompt, call `reset_cache()` to use the new operations. In-progress renders keep their original operation list and cannot refill a cache that has since been reset.

## Configure runners

Pass `LLMRunnerConfig` for any executable, or use `ClaudeRunnerConfig` or `CodexRunnerConfig` for a vendor adapter. Commands run without a shell. The runner passes prefix arguments, adapter defaults, constructor arguments, and per-run arguments in that order, followed by the prompt as the final argument. The child receives EOF on stdin.

| Constructor option | Default and behavior |
| --- | --- |
| `command` | Required for `LLMRunner`; defaults to `claude` or `codex` on the adapters. |
| `cwd` | Inherit the Python process's working directory. |
| `env` | Inherit the parent environment. A supplied mapping replaces it entirely. |
| `prefix_args`, `args` | Empty sequences. Prefix arguments precede adapter flags; constructor args follow them and precede per-run args. |
| `timeout_ms` | No deadline by default. Set a positive integer for a deadline in milliseconds. Zero also disables the deadline. |
| `max_buffer_bytes` | `1_048_576` bytes (1 MiB) **per stream**, in buffered and streaming modes. |
| `token_metric` | Uses `LLMTokenMetric`, an approximation of one token per four UTF-16 code units. Supply a custom metric for your own estimate. |
| `stream_output`, `stream_mode`, `on_stream` | Streaming off; enables `raw` by default when turned on. `events` selects vendor events. The observer is optional and must be synchronous. Mode and observer options require streaming. |
| `model` | Vendor adapters only. If omitted, the CLI chooses its model. |

`LLMRunnerRunConfig` appends `args` and overrides the three stream settings for a single invocation. An explicit `stream_output=False` disables inherited streaming for that call.

On success, `LLMRunnerResult.result` is stdout or the final answer reconstructed from structured events. `LLMRunnerResult.error` is captured stderr, which can contain normal progress output. On failure, handle `LLMRunnerError` by its `type` or `code`; `data` includes any captured output and process diagnostics. Deadline and output-cap failures clean up the child before returning an error. Host cancellation cleans up the child and propagates cancellation.

## Configure agent workflows

`proc.runner(id, runner)` and `proc.prompt(id, prompt)` register the objects that agents can use. Bind an async callback with `proc.agent(agent_id, runner_id, callback)`. The runner must already be registered.

| `AgentProcConfig` option | Default and behavior |
| --- | --- |
| `runners`, `prompts` | Empty registries. Supplied mappings are kept by reference. |
| `workers`, `tasks` | Empty. Pre-register Hive Queue workers or pre-seed the FIFO with `HiveQueueTask` records. |
| `env` | Fresh empty dictionary. Agents themselves decide what to store here. |
| `is_active` | `False`. Use `start(to, data)` to activate and enqueue the seed task. Constructing an active queue does not itself dispatch seeded work. |
| `on_halt` | Prints the halt value by default. Set an async callback to handle normal results and errors or signal that the workflow ended. |
| `concurrent`, `concurrency` | `False` and `1`. Enable concurrent mode to wake on arrival. A limit above one requires concurrent mode. |

Every agent receives one `AgentContext`. Its `agent_id`, `runner_id`, and `runner` identify the binding. Its `task` gives the sender (`from_id`), destination (`to`), and payload (`data`). Use `get_prompt(id)` for registered prompts, `await send(to, data)` to delegate, and `get_env()` or `set_env(updater)` for shared state. The task's record remains readable after completion, but its queue callbacks are governed by Hive Queue's lifecycle guards.

## Run independent agents concurrently

`AgentProc` is serial by default. For independent work, opt in with `AgentProcConfig(concurrent=True, concurrency=2)`. For example, two agents can review different documents without waiting for the first model response before sending the second request. Hive Queue starts at most two unfinished tasks and keeps the rest queued. It starts tasks in FIFO order, but either task can finish first.

```python
from agent_proc import AgentProc, AgentProcConfig

proc = AgentProc(AgentProcConfig(concurrent=True, concurrency=2))
```

- **Await the work before calling `ctx.done()`.** It frees a slot immediately. When a workflow needs all results, collect them and signal completion after the last one. Halting from the first finisher would stop pending tasks from starting.
- **Separate workspaces when agents edit files.** Reusing a built-in runner keeps each invocation's output and stream callbacks separate, but it doesn't give each invocation a different working directory. Use separate runners with distinct `cwd` values for independent edits, or run agents serially when they need the same files.
- **Treat registered prompts and the environment as shared.** Each render uses the operation list it saw when it started. A shared cache can still reuse rendered text across agents, so leave caching off or use separate prompts when each agent needs different text. Update the shared environment through a synchronous `ctx.set_env()` updater.

Halt stops new dispatch and preserves pending tasks. It does not cancel agents that already started, and restart waits for them to exit. Set deadlines on CLI runners when a hung subprocess must not hold up restart indefinitely.

## Run With Real LLMs

Install and sign in to the CLI you want to use. Each example picks a model explicitly, but you can omit `model` to let the CLI choose. To use either runner in the planner-to-reviewer workflow above, register it in place of the fake runner.

### Claude Code

This example uses Claude Sonnet through Claude Code's `sonnet` alias.

```python
import asyncio

from agent_proc import ClaudeRunner, ClaudeRunnerConfig, LLMPrompt

runner = ClaudeRunner(ClaudeRunnerConfig(model="sonnet", timeout_ms=45_000))
result = asyncio.run(LLMPrompt("Explain what a task queue does in one sentence.").run(runner))
print(result.result)
```

The adapter uses `--safe-mode --print --output-format text` and sends the prompt as the final positional argument. Pass a full model ID if you need reproducibility instead of the moving `sonnet` alias. [Claude Code CLI reference](https://code.claude.com/docs/en/cli-reference)

The opt-in checks make three short calls, including a two-agent workflow. They use temporary working directories, disable tools and session persistence, and set per-call deadlines and budget caps. They can consume Claude usage. Set `AGENT_PROC_CLAUDE_MODEL` to override the default `sonnet` alias.

```sh
AGENT_PROC_LIVE_CLAUDE=1 python -m unittest discover -s tests -p 'test_claude_live.py' -v
```

### Codex CLI

This example uses GPT-6 Luna (`gpt-6-luna`) with Codex. The adapter runs `codex exec` with a read-only sandbox, no persisted session, and no ANSI color by default. [Codex non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode) · [Codex models](https://learn.chatgpt.com/docs/models?surface=cli)

```python
import asyncio

from agent_proc import CodexRunner, CodexRunnerConfig, LLMPrompt

runner = CodexRunner(CodexRunnerConfig(model="gpt-6-luna", timeout_ms=45_000))
result = asyncio.run(LLMPrompt("Explain what a task queue does in one sentence.").run(runner))
print(result.result)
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

### Source layout

Import from `agent_proc` in application code. The runner classes and their types are also available from `agent_proc.runners`. The folders below group implementation and supporting types by responsibility.

| Package | Implementation and supporting files |
| --- | --- |
| `agent/` | Agent registration in `agent.py`; configuration and context in `types.py`. |
| `runners/` | Base runner in `runner.py`; configuration, results, and common events in `types.py`; subprocess handling and stream decoding in `_process.py` and `_stream.py`. |
| `runners/claude/`, `runners/codex/` | Each adapter's command profile, configuration and event types, and private parsing rules. |
| `prompt/` | The chainable builder and cache in `prompt.py`; options and runner interface in `types.py`; deferred prompt sources and operations in `_operations.py`. |
| `template/`, `token_metric/` | Literal placeholder replacement and token-budget measurement. |

See the [spec](docs/spec.md) for exact lifecycle and error contracts.
