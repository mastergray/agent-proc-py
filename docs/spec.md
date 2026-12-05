# Agent Proc for Python

**Status:** Port specification. The v0.1.0 milestone covers prompt construction, buffered execution, and serial agent workflows. v0.2.0 adds buffered Claude execution. v0.3.0 adds raw streaming and Claude structured events. v0.4.0 adds buffered and structured Codex execution. v0.5.0 qualifies concurrent agent workflows and isolates overlapping prompt renders.

Port `ctg-ai-agent-proc` as a typed Python library with three layers. **Runners** invoke an LLM CLI and handle subprocess I/O. **Prompts** lazily build text for a runner. **Agent Proc** binds named agents to runners and prompts and delegates scheduling to `hive-queue-py`.

See the [roadmap](ROADMAP.md) for version milestones through `1.0.0`.

## Baseline and packaging

- The TypeScript baseline is `ctg-ai-agent-proc` 0.2.1 at `9ef51b688ccbdd62215813ed1877c9f47dc3e3dd`. Use its `docs/spec.md` for intent and its `src/` and conformance, orchestration, and streaming suites for observed behavior. Where the old export table omits the shipped stream types, use the actual package entry point and streaming tests.
- This is a Python port, not a JavaScript compatibility shim. Use `snake_case`, annotated public methods and callbacks, typed config and result records, and conventional Python docstrings. Proposed distribution name is `agent-proc-py`, import package is `agent_proc`, and minimum supported Python is 3.11. Use a `src/` layout, ship `py.typed`, and carry over the source project's MIT notice.
- Target `hive-queue-py` v0.1.0, commit `65e2b7798605651e637dffee8b236bf17f81fe6e`. Until an index release exists, install it from GitHub using this immutable commit as the dependency pin. Do not require a sibling checkout or duplicate queue internals. Otherwise use the standard library for the first release. The vendor executables are external tools, not Python package dependencies.
- First platform target is POSIX. Out of scope are a standalone CLI, service or distributed queue, durable executions, automatic agent retries, a local model runner, public prompt dry-run/rendering, and Windows shell shims. Use no live LLM calls in the default test suite.

## Public API

| Layer | Proposed public surface |
| --- | --- |
| Runner | `LLMRunner`, `ClaudeRunner`, `ClaudeRunnerConfig`, `CodexRunner`, `CodexRunnerConfig`, `LLMRunnerConfig`, `LLMRunnerRunConfig`, `LLMRunnerResult`, and `LLMRunnerError` |
| Streaming | `LLMRunnerStreamEvent`, `LLMRunnerOutputEvent`, `ClaudeRunnerEvent`, `CodexRunnerEvent`, `LLMRunnerStreamMode`, `LLMRunnerOutputStream`, and `LLMRunnerStreamHandler` |
| Token measurement | `LLMTokenMetric`, `LLMTokenMetricError` |
| Prompts | `LLMPrompt`, `LLMPromptOptions`, `LLMPromptTemplate`, `LLMPromptTemplateConfig`, `LLMPromptTemplateOptions`, and the distinct prompt and template error classes |
| Orchestration | `AgentProc`, `AgentProcConfig`, `AgentContext`, `AgentFunction`, `AgentProcError` |

Support `init(...)` class factories where the corresponding TypeScript class has one. They are equivalent to construction and preserve subclass identity. Use constructors as the ordinary Python entry point. Do not expose private prompt operations, child-process transport, or the effective runner execution context.

## Runners and subprocess lifecycle

`await runner.run(prompt, config=None)` returns `LLMRunnerResult(result: str, error: str)` on exit status zero. `error` is captured stderr, not a failure indicator. Nonzero exit, timeout, or output limits raise a structured exception. Fake runners can override `run`, `summarize`, or token measurement for offline workflows.

| Config field | Placement and behavior |
| --- | --- |
| `command` | Required for the base runner, nonempty, and resolved as an executable. Concrete runners select their own executable by default. |
| `cwd`, `env` | Constructor options. An omitted working directory uses the current directory. Omitted `env` inherits the parent environment. A provided mapping is a complete replacement, not a merge. |
| `prefix_args`, `args` | Constructor args are copied into immutable storage. Run-level `args` append to them for one invocation. |
| `timeout_ms` | Constructor option. Defaults to `None` (no deadline). Use a positive integer to set a deadline in milliseconds. Zero also means no deadline for TypeScript compatibility. Configure an explicit finite deadline for live CLI tests. |
| `max_buffer_bytes` | Constructor option. Defaults to `1_048_576` (1 MiB). Override with a positive integer. The same limit applies separately to stdout and stderr in both buffered and streaming modes. |
| `token_metric` | Constructor option. Store an `LLMTokenMetric` instance by reference, or construct a fresh default metric. |
| `stream_output`, `stream_mode`, `on_stream` | Constructor defaults, overridable per run. Streaming is off by default and its mode defaults to `raw` when enabled. Validation rejects options supplied for an effectively non-streaming invocation. An explicit per-run disable drops inherited stream-only options. |

- Invoke the executable without a shell. Preserve argv order as `prefix_args`, concrete-runner defaults, constructor args, per-run args, and the prompt as the final argument, including an empty prompt. A structured-mode adapter may insert its own flags before the prompt. Child stdin sees EOF and is not a second prompt channel. Native argument-size errors become structured launch failures. Do not silently switch transports.
- Use `asyncio` subprocesses. Drain stdout and stderr concurrently so one pipe cannot block the other. Decode UTF-8 with replacement for malformed bytes, incrementally for streamed chunks. On output-cap failure, keep at most the configured number of raw bytes per stream before decoding. Deliver only that retained prefix to stream observers and preserve captured output in the error.
- Missing executables raise `LLMRunnerError(COMMAND_NOT_FOUND)`. Other launch failures, nonzero exits, timeout, signal exits, and output-cap failures raise `COMMAND_FAILED`. Include the underlying cause and any available exit status, signal, and partial stdout/stderr. Do not turn an ordinary successful stderr message into a failure.
- Timeout, output-cap failure, and host cancellation must terminate and reap the child and clean up both reader tasks. On POSIX, supervise a process group so descendants holding pipes cannot indefinitely delay cleanup. Terminate cooperatively first, then force termination after a bounded grace period if needed. Propagate `CancelledError` after cleanup instead of wrapping it as a runner failure. This is required for Hive Queue slot release and restart settlement. Halting the queue by itself does not signal a subprocess.
- Validate options before launching anything, including nonempty command, strict integer limits (excluding `bool`), and stream mode consistency. Snapshot retained config, including argument sequences and a supplied environment mapping, so mutations by the caller cannot change a later invocation.
- `await runner.summarize(text)` runs one summary-oriented prompt and returns its stdout. Exact summary prompt wording is not contractual. The method is overridable and runner failures propagate unchanged.

### Concrete adapters and streaming

`ClaudeRunner` defaults to command `claude`. The buffered and raw profiles use `--safe-mode --print --output-format text`. Structured mode uses `--safe-mode --print --output-format stream-json --verbose`. `ClaudeRunnerConfig.model` optionally adds `--model` with a nonempty alias or ID before constructor and per-run args. Omitting it defers to CLI model selection. The adapter puts an option terminator immediately before the final prompt so prompt text starting with a hyphen stays positional.

`CodexRunner` defaults to `codex` and uses `exec --ephemeral --sandbox read-only --color never` for buffered and raw output. Structured mode adds `--json` after `exec`. `CodexRunnerConfig.model` optionally adds `--model` before constructor and per-run args. The adapter preserves the CLI's configured approval rules and puts an option terminator before the final prompt. Both adapters have separate structured-mode profiles. The source checkout's historical vendor flags are not a compatibility claim for every CLI version.

- **Raw mode** emits `LLMRunnerOutputEvent` values with source runner name, stream name (`stdout` or `stderr`), and a text chunk. Chunk boundaries and relative ordering across pipes are not contractual.
- **Events mode** lets vendor adapters select their structured CLI modes and parse newline-delimited JSON. A generic runner without a parser still returns captured output but does not synthesize events. Buffer incomplete lines across reads, account for the last line without a newline, and ignore malformed lines as events without losing raw diagnostics. Claude and Codex emit typed events with original payload and optional event type. On success, Claude prefers the result event's text, then the last assistant text, then raw stdout. Codex prefers the latest completed assistant item, then raw stdout. Failure always keeps raw captured stdout and stderr.
- Both modes retain the final result and stderr. Track parser and accumulation state per invocation so a reused runner cannot mix simultaneous runs. `source` is the concrete runner class name unless overridden by a subclass.
- Use a synchronous `on_stream(event)` observer. Observer exceptions cannot kill the subprocess or change its final output. Applications that need asynchronous work can hand off events themselves. Do not promise callback backpressure.

### Token measurement

`await runner.token_count(text)` delegates to the configured metric without wrapping its failures. `await metric.count(text)` calls an overridable async measurement hook and a validator. The default estimate is the ceiling of UTF-16 code units divided by four, retaining the reference's counting behavior for non-BMP characters. v0.1.0 promises an approximation, not exact model token counts. The base validator requires a nonnegative integer and excludes `bool`. Custom metrics may validate richer measurements themselves. Invalid results raise `LLMTokenMetricError(INVALID_COUNT)` with the rejected measurement.

## Templates and prompt construction

`LLMPromptTemplate(config=None)` is a standalone immutable applicator with `apply(text)`. Copy input values. Default to `("[[", "]]")` and strict mode. Delimiters must be nonempty, distinct literal strings. Replace every occurrence of each known key, without trimming it or recursively processing substitutions. Ignore extra values. Strict missing keys raise `TEMPLATE_VALUE_NOT_FOUND` with the key, and non-strict mode preserves the original placeholder. Support strings and numeric values, excluding booleans, and format numbers with Python's `str()` rather than emulating JavaScript coercions.

`LLMPrompt(text="", config=None)` stores operations and resolves them only when `await prompt.run(runner, config=None)` is called. Each operation mutator is chainable. The final runner call receives the assembled prompt and the per-run runner config, and its result is returned unchanged.

| Operations | Effect at run time |
| --- | --- |
| `append`, `append_file` | Append literal text or the then-current contents of a UTF-8 file. Resolve relative paths from the Python process, not the runner's child working directory. |
| `summarize`, `summarize_text`, `summarize_file` | Replace the accumulated prompt with its summary, or append a summary of the supplied text or file. |
| `truncate`, `truncate_text`, `truncate_file` | Replace the accumulated prompt or append the longest supported prefix of the input within the stated token budget. Zero yields empty text. Reject negative or noninteger budgets when adding the operation. |
| `apply_template`, `apply_template_text`, `apply_template_file` | Transform the accumulated prompt or append transformed supplied text/file, using the standalone template rules. Validate template delimiters when the deferred operation resolves. |
| `join(other)` | Resolve and append the other pipeline using the same runner and the other pipeline's cache policy. Do not invoke the final runner on the joined text separately. |

Resolve operations in insertion order. Do not block the event loop on file reads. Wrap file I/O failures as `LLMPromptError(READ_FAILED)` with the path and cause. Let template and runner errors propagate unchanged. Truncate on whole Python characters so a result does not split a Unicode code point. The first-release truncation search requires a prefix-monotone metric, meaning extending a prefix cannot reduce its count. The default approximation meets that requirement. Exact longest-prefix search for arbitrary tokenizers is out of scope for v0.1.0. Cyclic joins are outside the compatibility contract. Reusing the same prompt in an acyclic pipeline is valid.

Each render takes a snapshot of that prompt's operation sequence when it starts. Appending an operation while a render is suspended does not change that render. Joined prompts take their own snapshots when reached. File contents and the runner's external inputs are not snapshotted.

Caching defaults off. When enabled, cache only the successful **resolved text**, not the final runner output. The runner is invoked on every `run`. Appending operations after cache population takes effect only after `reset_cache()`, which raises `INVALID_OPTIONS` if cache is disabled. Failed builds never populate the cache. Overlapping first runs do not share an in-flight build. Reset clears the shared cache without cancelling outstanding renders. A render started before reset can finish its own run but cannot populate or overwrite the new cache. Use separate prompts or leave caching disabled when text must be constructed independently per runner.

## Agent orchestration on Hive Queue

`AgentProc` **subclasses** `HiveQueue`, following TypeScript's `CTGAgentProc` architecture without carrying over the CTG prefix. `AgentProcConfig` extends `HiveQueueConfig` with optional runner and prompt registries. Use independent empty registries by default. Preserve supplied mutable registry mappings by reference for source parity. All FIFO, concurrency, worker lifecycle, shared environment, and restart behavior come from Hive Queue. Do not duplicate them.

| API | Contract |
| --- | --- |
| `proc.runner(runner_id, runner)` | Register a runner by ID and return `proc`. A duplicate raises `RUNNER_ALREADY_BOUND`. |
| `proc.prompt(prompt_id, prompt)` | Register a prompt by ID and return `proc`. A duplicate raises `PROMPT_ALREADY_BOUND`. |
| `proc.get_prompt(prompt_id)` | Return the registered prompt by identity, or raise `UNKNOWN_PROMPT`. |
| `proc.agent(agent_id, runner_id, fn)` | Resolve the runner at registration. Reject an unknown runner with `UNKNOWN_RUNNER`. Register a Hive worker that calls `fn` with one typed `AgentContext` per task. Let Hive Queue reject duplicate agent IDs as duplicate worker IDs. |

The agent context exposes `agent_id`, `runner_id`, the original `runner` object, and `get_prompt(id)`. It also exposes `task`, `send(to, data)`, `done()`, `halt(value)`, `get_env()`, and `set_env(updater)` by forwarding to the original `HiveQueueWorkerContext`. Do not construct a second task context or copy its completion guards. Prompt lookup failures that escape an agent are delivered to the Hive Queue halt handler as the original error.

Default to serial mode. Opt in with `AgentProcConfig(concurrent=True, concurrency=n)`. Hive Queue starts tasks FIFO and enforces the same in-flight limit for both automatic and manual dispatch. Completion order is unrestricted. Each invocation gets its own task context. Built-in runners isolate argv, output buffers, event parsers, and per-run stream observers, even when agents share one runner instance.

Registered objects and the environment are still shared. The queue does not clone a prompt cache, custom runner state, or the filesystem. For agents that edit files concurrently, give each a separate workspace and a runner configured for it, or run them serially. Use synchronous `set_env()` updaters for shared read-modify-write steps.

`ctx.done()` releases the slot, not the worker coroutine. Call it after awaiting the work you want the cap to cover. `await ctx.halt(value)` stops new dispatch without cancelling peers, and pending tasks stay queued. An external restart waits for the previous halt handler and workers to exit. Runner timeouts and host cancellation clean up child processes before the associated workers settle. Use an application-owned workflow signal instead of treating `start()` as a drain operation.

## Structured errors

Use native `Exception` subclasses with a stable type name, numeric code, `str(error)` message, and shallow read-only diagnostic mapping. Use Python exception chaining for underlying causes. Reject unknown error types at construction. Support `isinstance` and an immutable name/code lookup rather than reproducing JavaScript's object-key coercion. `log(formatter=None)` writes to stderr and returns the formatted string. A custom formatter receives the error object. The default renders structured diagnostics, including a string representation of causes that do not serialize directly.

| Exception | Reference names and codes |
| --- | --- |
| `LLMRunnerError` | `INVALID_OPTIONS` 1001, `COMMAND_NOT_FOUND` 1002, `COMMAND_FAILED` 1003 |
| `LLMTokenMetricError` | `INVALID_COUNT` 1001 |
| `LLMPromptError` | `INVALID_OPTIONS` 1001, `TEMPLATE_VALUE_NOT_FOUND` 1002, `READ_FAILED` 1003, `UNKNOWN_OPERATION` 1004 |
| `LLMPromptTemplateError` | `INVALID_OPTIONS` 1001, `TEMPLATE_VALUE_NOT_FOUND` 1002 |
| `AgentProcError` | `RUNNER_ALREADY_BOUND` 1001, `PROMPT_ALREADY_BOUND` 1002, `UNKNOWN_RUNNER` 1003, `UNKNOWN_PROMPT` 1004 |

A missing template value raised by a prompt comes from the template error class. Hive routing and task lifecycle errors remain `HiveQueueError`; do not reclassify them as agent registration errors.

## Acceptance tests and implementation order

Write hermetic `unittest` tests before production code, using `IsolatedAsyncioTestCase` for asynchronous behavior and events or bounded waits for ordering. Use temporary files, fake runners for prompt/agent tests, and controlled Python child programs for subprocess tests. No credentials, installed vendor CLIs, or paid calls are required.

| Milestone | Acceptance tests |
| --- | --- |
| 1. Scaffold and prompts | Clean package import and typed public exports. Template literals, custom delimiters, strictness, numbers, whitespace, and repeated keys. Operation order, lazy file reads, byte/Unicode cases, budget validation, join reuse, error propagation, and cache/reset behavior. |
| 2. Buffered runner and token metric | Exact argv order, empty/quoted prompt, stdin EOF, cwd, environment replacement, both pipes drained, successful stderr, missing executable, partial output on nonzero exit, optional timeout, default and overridden per-stream byte caps, cancellation cleanup, and metric overrides. |
| 3. Agent orchestration | Run against the pinned Hive Queue wheel/dependency. Test subclass factory, registry identity/routing, agent context, duplicate IDs, planner-to-reviewer delegation, FIFO, prompt lookup errors, and an application-managed retry counter. Verify that subprocess timeout/cancellation permits worker exit and halt/restart settlement. |
| 4. Streaming and release | Feed reference fixtures in deliberately split chunks, including Unicode boundaries, malformed lines, and final unterminated lines. Verify raw/events output, stderr, final result fallback, observer exceptions, parallel state isolation, and equal failure semantics across modes. Build and install the wheel in a clean environment. |
| Opt-in CLI parity | Once the mocked suite is stable, try Claude Sonnet first in a disposable working directory. Record the CLI version, model ID, and invocation profile. Check buffered results first and structured results when streaming lands. Keep vendor availability and authentication out of the hermetic release gate. |

## Follow-ups after the first milestone

- **Streaming compatibility.** The [roadmap](ROADMAP.md#buffered-claude-qualification) records the buffered Claude qualification. Freeze structured stream fixtures separately and keep live comparisons opt-in.

### Reference verification notes

The five TypeScript orchestration checks passed at the baseline commit. The broader and streaming suites did not complete cleanly in this environment. Some subprocess-dependent assertions failed or received empty fixture output. Treat them as useful source evidence, not as a clean baseline run. No live CLI tests were run.

The TypeScript spec says buffered execution inherits Node's output default, but the implementation passes `maxBuffer: undefined` when omitted. A probe on Node 22.22.2 captured 1,100,000 bytes in either mode with no cap configured. With a 1,048,576-byte cap, both modes raised `COMMAND_FAILED`, but the streaming path retained the chunk that crossed the limit. Python deliberately uses the configured cap in both modes, including the default when omitted.
