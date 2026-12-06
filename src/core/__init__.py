"""
Core domain public API exports for agents, capabilities, tools, and workflow.
"""

from typing import Any

from src.core.agents import (
    get_bound_model,
    get_chat_chain,
    get_memory_chain,
    get_memory_model,
    get_summary_chain,
)
from src.core.capabilities import (
    DecisionSchema,
    MemorySchema,
    generate_title,
    get_memories,
    get_namespace,
    get_retriever,
    ingestion_pipeline,
    sanitize_collection_name,
)
from src.core.tools import (
    available_tools,
    file_search,
    get_conversion_rate,
    math_eval,
    rag_tool,
    web_search,
)
from src.core.workflow import (
    MessagesState,
    approve_tools,
    chat,
    compile_workflow,
    get_checkpointer,
    get_workflow,
    memory,
    route_summary,
    summarize,
    use_tools,
)

_LAZY_AGENT_EXPORTS: set[str] = {
    "BOUND_MODEL",
    "CHAT_CHAIN",
    "MEMORY_CHAIN",
    "MEMORY_MODEL",
    "SUMMARY_CHAIN",
}


def __getattr__(name: str) -> Any:
    """Lazily forwards legacy agent chain/model exports without eager LLM instantiation."""
    if name in _LAZY_AGENT_EXPORTS:
        from src.core.agents import chains

        return getattr(chains, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__: list[str] = [
    "DecisionSchema",
    "MemorySchema",
    "MessagesState",
    "approve_tools",
    "available_tools",
    "chat",
    "compile_workflow",
    "file_search",
    "generate_title",
    "get_bound_model",
    "get_chat_chain",
    "get_checkpointer",
    "get_conversion_rate",
    "get_memories",
    "get_memory_chain",
    "get_memory_model",
    "get_namespace",
    "get_retriever",
    "get_summary_chain",
    "get_workflow",
    "ingestion_pipeline",
    "math_eval",
    "memory",
    "rag_tool",
    "route_summary",
    "sanitize_collection_name",
    "summarize",
    "use_tools",
    "web_search",
]
