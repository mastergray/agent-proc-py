"""Agent configuration, task context, and callback signature."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, MutableMapping
from dataclasses import dataclass, field
from typing import TypeAlias

from hive_queue import HiveQueueConfig, HiveQueueTask, HiveQueueWorkerContext

from ..prompt import LLMPrompt
from ..runners import LLMRunner


@dataclass(slots=True)
class AgentProcConfig(HiveQueueConfig):
    """Hive Queue dispatch options plus runner and prompt registries.

    The processor keeps both registries by reference. Use separate
    mappings when processors should not see each other's registrations.
    """

    runners: MutableMapping[str, LLMRunner] = field(default_factory=dict)
    prompts: MutableMapping[str, LLMPrompt] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AgentContext:
    """One invocation's metadata, runner, prompt lookup, and task callbacks.

    The callbacks forward to the original Hive Queue context. Completing
    or halting the task therefore uses the same lifecycle guards as a
    worker registered directly on Hive Queue.
    """

    agent_id: str
    runner_id: str
    runner: LLMRunner
    _worker: HiveQueueWorkerContext
    _lookup_prompt: Callable[[str], LLMPrompt]

    @property
    def task(self) -> HiveQueueTask:
        """Return the task as delivered by Hive Queue."""
        return self._worker.task

    def get_prompt(self, prompt_id: str) -> LLMPrompt:
        """Return a registered prompt by ID."""
        return self._lookup_prompt(prompt_id)

    async def send(self, to: str, data: object) -> None:
        """Delegate a new task to a named agent or worker."""
        await self._worker.send(to, data)

    def done(self) -> None:
        """Complete the task and free its slot without waiting for new work."""
        self._worker.done()

    async def halt(self, value: object) -> None:
        """Complete the current task and stop new queue dispatch."""
        await self._worker.halt(value)

    def get_env(self) -> object:
        """Read the shared queue environment."""
        return self._worker.get_env()

    def set_env(self, updater: Callable[[object], object]) -> None:
        """Replace the shared environment using a synchronous updater."""
        self._worker.set_env(updater)


AgentFunction: TypeAlias = Callable[[AgentContext], Awaitable[None]]
