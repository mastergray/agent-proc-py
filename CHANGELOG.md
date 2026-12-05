# Changelog

## 1.0.0

First stable release of Agent Proc for Python.

- The public API includes prompt construction, buffered and streaming runners, and serial or concurrent agent workflows.
- The base runner, Claude Code, and Codex share the `agent_proc.runners` namespace. Package-root imports from `agent_proc` remain supported.
- Release verification covers clean wheel installs on Linux with Python 3.11 and 3.12. The optional live checks qualify Claude Code `2.1.336` with Sonnet and Codex CLI `0.172.0` with GPT-6 Luna.

## 0.9.0

Release candidate for the first stable Agent Proc Python API.

- Added lazy prompt construction, templates, approximate token budgets, and optional rendered-text caching.
- Added buffered and streaming subprocess execution with bounded output, deadline and cancellation cleanup, and typed events for Claude Code and Codex.
- Added serial and optional concurrent agent workflows on Hive Queue `0.1.0`. Concurrent renders snapshot their operations, and a render started before a cache reset cannot overwrite the new cache.
- Documented the supported wheel install, public imports, and opt-in CLI qualification. The default tests require neither a model account nor an installed vendor CLI.
