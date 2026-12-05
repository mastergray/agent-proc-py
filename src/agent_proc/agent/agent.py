"""Named-agent registration on top of Hive Queue."""

from __future__ import annotations

from collections.abc import MutableMapping
from typing import Self

from hive_queue import HiveQueue, HiveQueueConfig, HiveQueueWorkerContext

from ..prompt import LLMPrompt
from ..runners import LLMRunner
from .errors import AgentProcError
from .types import AgentContext, AgentFunction, AgentProcConfig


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
