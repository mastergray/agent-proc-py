# Agent Proc for Python roadmap

This roadmap takes the port from a tested serial workflow to a stable `1.0.0` API. The [spec](spec.md) defines behavior. The versions below define when that behavior becomes usable and what evidence is needed to move on.

| Version | Milestone | Ready when |
| --- | --- | --- |
| `v0.1.0` | Buffered runners, prompt construction, and serial `AgentProc` on `hive-queue-py` v0.1.0. | Mocked agents complete a planner-to-reviewer workflow. Fake child commands verify argv, the default 1 MiB cap per output stream, configured deadlines, error capture, cancellation, and restart settlement. A clean wheel install passes the default test suite without vendor CLIs or credentials. |
| `v0.2.0` | First real provider check with Claude Sonnet in buffered mode. | Once the mocked path is stable, run a small opt-in Claude Sonnet smoke test, then a small two-agent workflow. Record the CLI version, model ID, invocation profile, and observed behavior. Make live checks optional so the default suite stays reproducible. |
| `v0.3.0` | Raw output streaming and structured Claude events. | Recorded or synthetic fixtures pass with split chunks, invalid lines, and final-output fallback. Streaming preserves the buffered path's timeout, cancellation, and output-limit behavior. Run an opt-in Claude streaming smoke test only after the fixture suite is green. |
| `v0.4.0` | Codex adapter and structured events. | Mocked argv and JSONL fixtures pass. Qualify Codex with a separate opt-in compatibility check after the Claude path is understood. Document tested profiles without assuming all installed CLI versions behave alike. |
| `v0.5.0` | Concurrent agent workflows. | Serial remains the default. Fake runners verify overlapping requests, a hard in-flight cap, independent invocation state, and clean halt and restart after a timed-out or cancelled runner. Document where concurrent workers must not share a mutable workspace or prompt state. |
| `v0.9.0` | Release candidate. | A small consumer project can pin and install the wheel, run a mocked workflow, and use the documented API without private imports. Review renamed Python methods, error contracts, supported environments, and the first-release documentation. |
| `v1.0.0` | Stable public API. | All release-candidate checks pass on the documented Python and POSIX targets. Tag the verified commit and document compatibility, supported runner profiles, process limits, and the opt-in live-test procedure. |

## Buffered Claude qualification

Claude Code `2.1.336` passed the buffered smoke test and the two-agent planner-to-reviewer test using the requested model alias `sonnet`. The tests used the adapter's safe-mode text profile, with tools disabled, a temporary working directory, and explicit time and budget limits. Buffered text does not report the resolved model ID, so this check qualifies the alias and CLI profile rather than a specific model snapshot.

The structured streaming smoke test also passed on Claude Code `2.1.336` using `sonnet`. It verified that the CLI emitted typed assistant and result events and that the adapter returned the final answer as text. The test used the same tool restrictions and process limits as the buffered checks.

## Codex qualification

Codex CLI `0.172.0` passed buffered and structured smoke requests using the requested model ID `gpt-6-luna`. The tests ran with the read-only profile in a temporary directory, with a finite deadline. The structured check saw both a completed item and a completed turn and returned the final answer as text.

## Concurrent workflow qualification

The suite exercises overlapping agent calls with a hard two-slot limit and one shared streaming runner with isolated callbacks. It also verifies that a subprocess timeout halts dispatch, leaves its peer running, and lets the queue restart only after the peer exits following cancellation. Prompt tests cover overlapping edits and cache reset without introducing a second scheduler.

## Release candidate qualification

The independent consumer uses only package-root imports and runs a mocked planner-to-reviewer workflow from an empty working directory. It originally pinned the `0.9.0` candidate and now pins `1.0.0` for the same release gate. Clean wheel installs on Linux with Python 3.11 and 3.12 resolve Hive Queue from the exact Git commit in the package metadata, also declared as a constraint for `uv`. No live model calls are needed for this gate.

## How we test each layer

- **Mock LLM responses** to test prompt composition, runner injection, delegation, retries, and halt values without depending on model behavior.
- **Use controlled child commands** to test real subprocess I/O and cleanup. A mocked response alone can't show whether a timed-out process was reaped or whether a full stdout pipe can stall the runner.
- **Try Claude Sonnet first** once those two layers are stable. Start with a harmless, small prompt in a disposable working directory, with an explicit deadline and output cap. Check that the response arrives and the process exits. Keep exact model prose out of assertions.

## First-release boundaries

Token counts are estimates, and truncation requires a metric whose count never decreases as the text grows. Prompt caching is off by default. If enabled, it reuses rendered text, not LLM responses, and simultaneous first calls may render independently. Use ordinary Python numeric formatting in templates. Defer version-specific Claude flags and a concrete Sonnet model ID until the first opt-in live check.
