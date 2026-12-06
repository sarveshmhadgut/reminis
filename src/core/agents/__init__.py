"""
Agent chains and bound model public API exports.
"""

from typing import Any

from src.core.agents.chains import (
    get_bound_model,
    get_chat_chain,
    get_memory_chain,
    get_memory_model,
    get_summary_chain,
)

_LAZY_EXPORTS: set[str] = {
    "BOUND_MODEL",
    "CHAT_CHAIN",
    "MEMORY_CHAIN",
    "MEMORY_MODEL",
    "SUMMARY_CHAIN",
}


def __getattr__(name: str) -> Any:
    """Lazily forwards legacy agent chain/model exports without eager LLM instantiation."""
    if name in _LAZY_EXPORTS:
        from src.core.agents import chains

        return getattr(chains, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__: list[str] = [
    "get_bound_model",
    "get_chat_chain",
    "get_memory_chain",
    "get_memory_model",
    "get_summary_chain",
]
