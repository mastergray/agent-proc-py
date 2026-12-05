"""Check the installed package and its pinned dependency."""

from importlib import import_module, resources
from importlib.metadata import distribution
import unittest


class PackageSmokeTests(unittest.TestCase):
    def test_distribution_metadata_and_typed_import(self) -> None:
        project = distribution("agent-proc-py")
        self.assertEqual(project.metadata["Requires-Python"], ">=3.11")
        self.assertEqual(project.metadata["License-Expression"], "MIT")
        self.assertEqual(import_module("agent_proc").__name__, "agent_proc")
        self.assertTrue(resources.files("agent_proc").joinpath("py.typed").is_file())

    def test_runner_namespace_reexports_the_package_root_api(self) -> None:
        package = import_module("agent_proc")
        runners = import_module("agent_proc.runners")
        for name in (
            "LLMRunner", "LLMRunnerConfig", "LLMRunnerRunConfig", "LLMRunnerResult",
            "ClaudeRunner", "ClaudeRunnerConfig", "ClaudeRunnerEvent",
            "CodexRunner", "CodexRunnerConfig", "CodexRunnerEvent",
        ):
            with self.subTest(name=name):
                self.assertIs(getattr(runners, name), getattr(package, name))

    def test_hive_queue_dependency_is_the_released_revision(self) -> None:
        (dependency,) = distribution("agent-proc-py").requires or []
        name, url = map(str.strip, dependency.split("@", 1))
        self.assertEqual(name, "hive-queue-py")
        self.assertEqual(
            url,
            "git+https://github.com/mastergray/hive-queue-py.git"
            "@65e2b7798605651e637dffee8b236bf17f81fe6e",
        )
        self.assertEqual(distribution("hive-queue-py").version, "0.1.0")
        self.assertTrue(hasattr(import_module("hive_queue"), "HiveQueue"))
