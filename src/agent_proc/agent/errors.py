"""Structured errors for the agent component."""

from types import MappingProxyType

from .._errors import _StructuredError


class AgentProcError(_StructuredError):
    """A duplicate or missing entry in an agent's registries."""

    TYPES = MappingProxyType({
        "RUNNER_ALREADY_BOUND": 1001,
        "PROMPT_ALREADY_BOUND": 1002,
        "UNKNOWN_RUNNER": 1003,
        "UNKNOWN_PROMPT": 1004,
    })
