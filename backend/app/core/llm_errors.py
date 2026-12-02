"""Errors shared by core/llm_client.py, core/llm_connectors.py and core/llm_routing.py."""


class LLMCancelled(Exception):
    """Raised when a cancellable call is stopped because nobody is waiting for it."""


class LLMNotConfigured(RuntimeError):
    """No model is available for this workspace: no included models and no usable key of its own.

    The message is written for the user. The API answers 409 with it (see main.py).
    """
