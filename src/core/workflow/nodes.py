import sys
from datetime import datetime
from typing import Any, Literal, cast

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, ToolMessage
from langchain_core.messages.utils import count_tokens_approximately
from langchain_core.runnables import RunnableConfig
from langgraph.errors import GraphInterrupt
from langgraph.graph import END
from langgraph.prebuilt import ToolNode
from langgraph.store.base import BaseStore
from langgraph.types import Command, interrupt
from langsmith import traceable

from src.core.agents.chains import (
    get_chat_chain,
    get_memory_chain,
    get_summary_chain,
)

CHAT_CHAIN: Any = None
LOCAL_CHAT_CHAIN: Any = None
MEMORY_CHAIN: Any = None
LOCAL_MEMORY_CHAIN: Any = None
SUMMARY_CHAIN: Any = None
LOCAL_SUMMARY_CHAIN: Any = None
from src.core.capabilities.memory import DecisionSchema, get_memories, get_namespace
from src.core.tools import available_tools
from src.core.workflow.state import MessagesState
from src.exception import MyException
from src.infra.config import PARAMS_CONFIGS
from src.logger import logging


def _get_model_mode(
    config: RunnableConfig,
    section: Literal["generation", "title", "summary", "memory"] = "generation",
) -> Literal["online", "local"]:
    """Extracts and validates per-section model mode from RunnableConfig, defaulting to 'online'."""
    configurable: dict[str, Any] = config.get("configurable") or {}
    model_modes: Any = configurable.get("model_modes")
    if isinstance(model_modes, dict):
        section_mode: Any = model_modes.get(section)
        if section_mode == "local":
            return "local"
        if section_mode == "online":
            return "online"
    mode: Any = configurable.get("model_mode", "online")
    return "local" if mode == "local" else "online"


@traceable(name="memory")
def memory(state: MessagesState, config: RunnableConfig, store: BaseStore) -> dict[str, Any]:
    """
    Executes the memory module to fetch and decide if memories need updating.

    Args:
        state (MessagesState): The current state of the workflow messages.
        config (RunnableConfig): Execution configuration.
        store (BaseStore): The PostgreSQL store instance for memories.

    Returns:
        dict[str, Any]:
            - Returns a dictionary with updated messages or an empty dict.

    Raises:
        MyException: If the memory logic fails to execute.
    """
    try:
        logging.info("Executing memory module...")
        user_id: str = config.get("configurable", {}).get("user_id", "")
        namespace: tuple[str, str] = get_namespace(user_id=user_id)

        recent_message: Any = next(
            message.content for message in reversed(state.get("messages", [])) if isinstance(message, HumanMessage)
        )
        current_memories: str = get_memories(
            namespace=namespace,
            store=store,
            query=recent_message,
            limit=PARAMS_CONFIGS.get("MEMORY_SEARCH_K", 5),
        )

        mode: Literal["online", "local"] = _get_model_mode(config, "memory")
        override_mem = LOCAL_MEMORY_CHAIN if mode == "local" else MEMORY_CHAIN
        memory_chain = override_mem if override_mem is not None else get_memory_chain(mode)
        try:
            res: DecisionSchema = memory_chain.invoke(
                input={
                    "current_memories": current_memories.replace("<", "&lt;").replace(">", "&gt;"),
                    "recent_message": str(recent_message).replace("<", "&lt;").replace(">", "&gt;"),
                },
                config=config,
                store=store,
            )
        except Exception as mem_err:
            if mode == "local":
                logging.info(f"Skipping local memory extraction after parse/model error: {mem_err}")
                return {}
            raise

        if res.update_memory:
            for memory in res.memories:
                store.put(
                    namespace=namespace,
                    key=memory.key,
                    value={
                        "text": memory.value,
                        "importance": memory.importance,
                        "metadata": {
                            "user_id": user_id,
                            "source": "user_message",
                            "type": getattr(memory, "type", "default"),
                            "created_at": datetime.now().isoformat(),
                        },
                    },
                )

        logging.info("Finished executing memory module.")
        return {}

    except Exception as e:
        logging.info(f"Failed to execute memory module: {e}")
        raise MyException(e, sys) from e


def _sanitize_chat_messages(raw_messages: list[Any]) -> list[Any]:
    """Strips trailing AIMessages and neutralizes unanswered tool_calls from prior rejected turns."""
    messages: list[Any] = list(raw_messages)
    while messages and isinstance(messages[-1], AIMessage):
        messages.pop()

    answered_ids: set[str] = {
        str(getattr(msg, "tool_call_id", ""))
        for msg in messages
        if isinstance(msg, ToolMessage) and getattr(msg, "tool_call_id", None)
    }

    sanitized: list[Any] = []
    for msg in messages:
        if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
            call_ids: list[str] = [
                str(tc.get("id", "") if isinstance(tc, dict) else getattr(tc, "id", "")) for tc in msg.tool_calls
            ]
            if any(cid not in answered_ids for cid in call_ids):
                if msg.content:
                    sanitized.append(AIMessage(content=msg.content, id=msg.id))
                continue
        sanitized.append(msg)

    return sanitized


@traceable(name="chat")
def chat(state: MessagesState, config: RunnableConfig, store: BaseStore) -> dict[str, Any]:
    """
    Executes the main chat logic, sending context and history to the LLM.

    Args:
        state (MessagesState): The current state of the workflow messages.
        config (RunnableConfig): Execution configuration containing thread and user IDs.
        store (BaseStore): The PostgreSQL store instance for memories.

    Returns:
        dict[str, Any]:
            - A dictionary containing the newly generated AIMessage.

    Raises:
        MyException: If the chat interaction fails.
    """
    try:
        logging.info("Processing chat interaction...")

        user_id: str = config.get("configurable", {}).get("user_id", "")

        namespace: tuple[str, str] = get_namespace(user_id=user_id)
        recent_message: str = str(
            next(
                message.content for message in reversed(state.get("messages", [])) if isinstance(message, HumanMessage)
            )
        )
        current_memories: str = get_memories(
            namespace=namespace,
            store=store,
            query=recent_message,
            limit=PARAMS_CONFIGS.get("MEMORY_SEARCH_K", 5),
        )

        active_file: str = config.get("configurable", {}).get("active_document", "None") or "None"
        messages: list[Any] = _sanitize_chat_messages(state.get("messages", []))
        if not messages:
            raise ValueError("No user or tool message available for chat.")

        gen_mode: Literal["online", "local"] = _get_model_mode(config, "generation")
        override_chat = LOCAL_CHAT_CHAIN if gen_mode == "local" else CHAT_CHAIN
        chat_chain = override_chat if override_chat is not None else get_chat_chain(gen_mode)
        res: AIMessage = chat_chain.invoke(
            input={
                "messages_summary": state.get("messages_summary", "").replace("<", "&lt;").replace(">", "&gt;"),
                "active_document": active_file.replace("<", "&lt;").replace(">", "&gt;"),
                "current_memory": current_memories.replace("<", "&lt;").replace(">", "&gt;"),
                "messages": messages,
            },
            config=config,
            store=store,
        )

        logging.info("Chat interaction processed.")
        return {"messages": [res]}

    except Exception as e:
        logging.info(f"Failed to process chat interaction: {e}")
        raise MyException(e, sys) from e


use_tools: ToolNode = ToolNode(tools=available_tools)


@traceable(name="approve_tools")
def approve_tools(state: MessagesState, config: RunnableConfig) -> Command[Literal["use_tools", "__end__"]]:
    """
    Checks for tool calls and interrupts the workflow to ask for explicit user approval.

    Args:
        state (MessagesState): The current state containing the AI's tool call requests.
        config (RunnableConfig): Execution configuration.

    Returns:
        Command[Literal["use_tools", "__end__"]]:
            - A LangGraph Command routing to the tool execution node or ending the graph.

    Raises:
        MyException: If the approval step encounters an error.
    """
    try:
        logging.info("Verifying tools execution approvals...")
        recent_message: AIMessage | None = next(
            (message for message in reversed(state.get("messages", [])) if isinstance(message, AIMessage)),
            None,
        )
        if recent_message is None:
            raise ValueError("No AI message with tool calls found for approval.")

        required_tools: list[str] = []
        for tool_call in recent_message.tool_calls:
            name: str = tool_call.get("name", "") if isinstance(tool_call, dict) else getattr(tool_call, "name", "")
            args: Any = tool_call.get("args", {}) if isinstance(tool_call, dict) else getattr(tool_call, "args", {})
            args_str: str = str(args)[:120] if args else ""
            required_tools.append(f"{name}({args_str})" if args_str else name)
        approved = interrupt(
            {
                "type": "approval",
                "reason": "The model requires tool(s) approval.",
                "required_tools": required_tools,
            }
        )

        if approved:
            logging.info("Tools execution approved.")
            use_tools_literal: Literal["use_tools"] = "use_tools"
            return Command(goto=use_tools_literal)

        logging.info("Tools execution denied.")
        return Command(goto=cast(Literal["__end__"], END), graph=Command.PARENT)

    except GraphInterrupt:
        raise
    except Exception as e:
        logging.info(f"Failed to verify tools execution approvals: {e}")
        raise MyException(e, sys) from e


@traceable(name="summarize")
def summarize(state: MessagesState, config: RunnableConfig, store: BaseStore) -> Command[tuple]:
    """
    Summarizes older messages in the conversation to conserve context length.

    Args:
        state (MessagesState): The current state of the workflow messages.
        config (RunnableConfig): Execution configuration.
        store (BaseStore): The PostgreSQL store instance.

    Returns:
        Command[tuple]:
            - A Command that deletes old messages and appends the new summary.

    Raises:
        MyException: If summarization fails.
    """
    try:
        logging.info("Summarizing message history...")
        current_summary: str = state.get("messages_summary", "")
        all_messages: list[Any] = state.get("messages", [])
        split_idx: int = max(0, len(all_messages) - 4)
        while split_idx > 0 and not isinstance(all_messages[split_idx], HumanMessage):
            split_idx -= 1
        evicted_messages: list[Any] = all_messages[:split_idx]
        if not evicted_messages:
            logging.info("Not enough messages to evict; skipping summarization.")
            return Command(graph=Command.PARENT)

        sum_mode: Literal["online", "local"] = _get_model_mode(config, "summary")
        override_sum = LOCAL_SUMMARY_CHAIN if sum_mode == "local" else SUMMARY_CHAIN
        summary_chain = override_sum if override_sum is not None else get_summary_chain(sum_mode)
        updated_summary: str = summary_chain.invoke(
            input={
                "messages": evicted_messages,
                "current_summary": current_summary.replace("<", "&lt;").replace(">", "&gt;"),
            },
            config=config,
            store=store,
        )

        logging.info("Message history summarized.")
        return Command(
            update={
                "messages_summary": updated_summary,
                "messages": [
                    RemoveMessage(id=str(message.id)) for message in evicted_messages if message.id is not None
                ],
            },
            graph=Command.PARENT,
        )

    except Exception as e:
        logging.info(f"Failed to summarize message history: {e}")
        raise MyException(e, sys) from e


@traceable(name="route_summary")
def route_summary(state: MessagesState) -> Command[Literal["summarize", "__end__"]]:
    """
    Routes the workflow to the summarize node if the conversation is getting too long.

    Args:
        state (MessagesState): The current state of the workflow messages.

    Returns:
        Command[Literal["summarize", "__end__"]]:
            - A LangGraph Command directing to "summarize" or terminating the graph.

    Raises:
        MyException: If token counting or routing fails.
    """
    try:
        logging.info("Evaluating message payload for summarization...")
        current_tokens: int = count_tokens_approximately(messages=state.get("messages", []))

        if current_tokens > PARAMS_CONFIGS.get("MAX_TOKENS", 4000):
            logging.info("Token threshold exceeded; routing to summarization module.")
            summarize_val: Literal["summarize"] = "summarize"
            return Command(goto=summarize_val)

        logging.info("Token count within limits; summarization bypassed.")
        return Command(goto=cast(Literal["__end__"], END))

    except Exception as e:
        logging.info(f"Failed to evaluate summarization requirements: {e}")
        raise MyException(e, sys) from e


__all__: list[str] = [
    "approve_tools",
    "chat",
    "memory",
    "route_summary",
    "summarize",
    "use_tools",
]
