"""Contract checks intended to run against the release-candidate wheel."""

from importlib.metadata import distribution, version
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
import unittest

import agent_proc as api


_CONSUMER = Path(__file__).with_name("fixtures") / "release_consumer"


class ReleaseCandidateTests(unittest.TestCase):
    def test_installed_version_matches_independent_consumer_pin(self) -> None:
        metadata = tomllib.loads((_CONSUMER / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(metadata["project"]["dependencies"], ["agent-proc-py==0.9.0"])
        self.assertEqual(version("agent-proc-py"), "0.9.0")

    def test_consumer_constraint_matches_installed_git_pin(self) -> None:
        constraints = (_CONSUMER / "constraints.txt").read_text(encoding="utf-8")
        (installed_pin,) = distribution("agent-proc-py").requires or []
        self.assertEqual(constraints.strip().split(), installed_pin.split())

    def test_package_root_exports_public_contract(self) -> None:
        expected = {
            "AgentContext", "AgentFunction", "AgentProc", "AgentProcConfig", "AgentProcError",
            "ClaudeRunner", "ClaudeRunnerConfig", "ClaudeRunnerEvent",
            "CodexRunner", "CodexRunnerConfig", "CodexRunnerEvent",
            "LLMPrompt", "LLMPromptError", "LLMPromptOptions", "LLMPromptTemplate",
            "LLMPromptTemplateConfig", "LLMPromptTemplateError", "LLMPromptTemplateOptions",
            "LLMRunner", "LLMRunnerConfig", "LLMRunnerError", "LLMRunnerOutputEvent",
            "LLMRunnerOutputStream", "LLMRunnerResult", "LLMRunnerRunConfig", "LLMRunnerStreamEvent",
            "LLMRunnerStreamHandler", "LLMRunnerStreamMode", "LLMTokenMetric", "LLMTokenMetricError",
        }
        self.assertCountEqual(api.__all__, expected)
        for name in expected:
            self.assertTrue(hasattr(api, name), name)

    def test_documented_error_codes_are_class_local_and_read_only(self) -> None:
        expected = {
            api.AgentProcError: {
                "RUNNER_ALREADY_BOUND": 1001, "PROMPT_ALREADY_BOUND": 1002,
                "UNKNOWN_RUNNER": 1003, "UNKNOWN_PROMPT": 1004,
            },
            api.LLMPromptError: {
                "INVALID_OPTIONS": 1001, "TEMPLATE_VALUE_NOT_FOUND": 1002,
                "READ_FAILED": 1003, "UNKNOWN_OPERATION": 1004,
            },
            api.LLMPromptTemplateError: {"INVALID_OPTIONS": 1001, "TEMPLATE_VALUE_NOT_FOUND": 1002},
            api.LLMRunnerError: {"INVALID_OPTIONS": 1001, "COMMAND_NOT_FOUND": 1002, "COMMAND_FAILED": 1003},
            api.LLMTokenMetricError: {"INVALID_COUNT": 1001},
        }
        for cls, codes in expected.items():
            with self.subTest(error=cls.__name__):
                self.assertEqual(dict(cls.TYPES), codes)
                with self.assertRaises(TypeError):
                    cls.TYPES["NEW_ERROR"] = 9999
                for name, code in codes.items():
                    error = cls(name, "diagnostic")
                    self.assertIsInstance(error, Exception)
                    self.assertEqual((error.type, error.code, str(error)), (name, code, "diagnostic"))

    def test_consumer_runs_offline_from_a_separate_working_directory(self) -> None:
        with TemporaryDirectory(prefix="agent-proc-consumer-") as directory:
            script = Path(directory, "release_consumer.py")
            shutil.copy2(_CONSUMER / script.name, script)
            result = subprocess.run(
                [sys.executable, "-I", "-W", "error", str(script)],
                cwd=directory,
                capture_output=True,
                text=True,
                timeout=10,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "version": version("agent-proc-py"),
            "result": {"answer": "mock response to review the plan for a release", "sender": "plan"},
        })
