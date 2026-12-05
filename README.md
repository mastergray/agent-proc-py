# Agent Proc for Python

A Python port of `ctg-ai-agent-proc` for constructing prompts, invoking command-line LLMs, and routing tasks to named agents through Hive Queue. The [spec](docs/spec.md) describes the API and the [roadmap](docs/ROADMAP.md) tracks the release milestones.

## Development

Use Python 3.11 or newer. The dependency is pinned to the Hive Queue 0.1.0 release commit on GitHub. Installing from source requires Git and access to GitHub, but the default tests do not need network access, vendor CLIs, or credentials once the package is installed.

```sh
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
python -m unittest discover -s tests -v
```

The package is at the scaffold stage. The packaging tests should pass. Prompt and template conformance tests are expected to fail until those APIs are implemented.
