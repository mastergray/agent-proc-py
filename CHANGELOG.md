# Changelog

## 0.9.0

Release candidate for the first stable Agent Proc Python API.

- Added lazy prompt construction, templates, approximate token budgets, and optional rendered-text caching.
- Added buffered and streaming subprocess execution with bounded output, deadline and cancellation cleanup, and typed events for Claude Code and Codex.
- Added serial and optional concurrent agent workflows on Hive Queue `0.1.0`. Concurrent renders snapshot their operations, and a render started before a cache reset cannot overwrite the new cache.
- Documented the supported wheel install, public imports, and opt-in CLI qualification. The default tests require neither a model account nor an installed vendor CLI.
