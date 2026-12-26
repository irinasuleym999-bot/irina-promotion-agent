"""Typed errors used by the local agent and the FastAPI bridge."""


class AgentError(Exception):
    """Base class for expected agent failures."""


class ConfigurationError(AgentError):
    """Required local configuration is missing or unsafe."""


class TransientError(AgentError):
    """A temporary failure may be retried safely."""


class PermanentTaskError(AgentError):
    """A task cannot be completed without human intervention."""


class TaskConflictError(AgentError):
    """A task changed while it was being claimed or updated."""
