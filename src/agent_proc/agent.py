"""Named-agent registration and worker context on top of Hive Queue."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, MutableMapping
from dataclasses import dataclass, field
from typing import Self, TypeAlias

from hive_queue import HiveQueue, HiveQueueConfig, HiveQueueTask, HiveQueueWorkerContext

from .errors import AgentProcError
from .prompt import LLMPrompt
from .runner import LLMRunner


@dataclass(slots=True)
class AgentProcConfig(HiveQueueConfig):
    """Hive Queue dispatch options plus shared runner and prompt registries."""

    runners: MutableMapping[str, LLMRunner] = field(default_factory=dict)
    prompts: MutableMapping[str, LLMPrompt] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AgentContext:
    """Agent-specific metadata and the callbacks for its current queue task."""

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
        """Complete the current task and let the queue continue."""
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


class AgentProc(HiveQueue):
    """Bind named agents to runners and prompts, using Hive Queue for scheduling.

    Dispatch is serial by default. With concurrency enabled, callbacks get
    distinct task contexts but still share the registered runner and prompt objects.
    """

    def __init__(self, config: HiveQueueConfig | None = None) -> None:
        config = config if config is not None else AgentProcConfig()
        super().__init__(config)
        self.runners: MutableMapping[str, LLMRunner] = config.runners if isinstance(config, AgentProcConfig) else {}
        self.prompts: MutableMapping[str, LLMPrompt] = config.prompts if isinstance(config, AgentProcConfig) else {}

    def runner(self, runner_id: str, runner: LLMRunner) -> Self:
        """Register a runner by ID without replacing an existing runner."""
        if runner_id in self.runners:
            raise AgentProcError("RUNNER_ALREADY_BOUND", f"Runner {runner_id!r} is already bound", {"runner_id": runner_id})
        self.runners[runner_id] = runner
        return self

    def prompt(self, prompt_id: str, prompt: LLMPrompt) -> Self:
        """Register a prompt by ID without replacing an existing prompt."""
        if prompt_id in self.prompts:
            raise AgentProcError("PROMPT_ALREADY_BOUND", f"Prompt {prompt_id!r} is already bound", {"prompt_id": prompt_id})
        self.prompts[prompt_id] = prompt
        return self

    def get_prompt(self, prompt_id: str) -> LLMPrompt:
        """Return the original object registered under a prompt ID."""
        try:
            return self.prompts[prompt_id]
        except KeyError:
            raise AgentProcError("UNKNOWN_PROMPT", f"Unknown prompt {prompt_id!r}", {"prompt_id": prompt_id}) from None

    def agent(self, agent_id: str, runner_id: str, fn: AgentFunction) -> Self:
        """Resolve the runner and bind the agent as a Hive Queue worker."""
        try:
            runner = self.runners[runner_id]
        except KeyError:
            raise AgentProcError(
                "UNKNOWN_RUNNER", f"Unknown runner {runner_id!r}", {"runner_id": runner_id, "agent_id": agent_id}
            ) from None

        async def invoke(worker: HiveQueueWorkerContext) -> None:
            # Forward to the original context so the same completion guards apply.
            await fn(AgentContext(agent_id, runner_id, runner, worker, self.get_prompt))

        return self.worker(agent_id, invoke)
