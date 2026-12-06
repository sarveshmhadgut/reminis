import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal, cast
from uuid import uuid4

from langchain_chroma import Chroma
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langchain_core.runnables.config import RunnableConfig
from langchain_core.vectorstores.base import VectorStoreRetriever
from langgraph.types import Command, StateSnapshot

ROOT: Path = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.schemas import ConversationDetail, ConversationSummary, DeleteResponse, MessageItem
from src.core.capabilities.rag import get_retriever, remove_document_from_collection
from src.core.capabilities.title_gen import generate_title
from src.core.workflow.graph import get_workflow
from src.exception import MyException
from src.infra.config import get_runnable_config
from src.infra.database import (
    claim_thread_owner,
    delete_conversation,
    delete_thread_documents,
    load_conversations,
    load_thread_mapping,
    verify_thread_owner,
)
from src.logger import logging


def format_sse(payload: dict[str, Any]) -> str:
    """Serializes a dictionary payload as a Server-Sent Events data frame."""
    return f"data: {json.dumps(payload)}\n\n"


def extract_text_content(content: Any) -> str:
    """Extracts plain text from a LangChain message content string or block list."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(block.get("text", "") if isinstance(block, dict) else str(block) for block in content)
    return str(content) if content else ""


def extract_interrupt_info(state: StateSnapshot) -> tuple[bool, list[str]]:
    """Extracts HITL interrupt status and required tool names from a LangGraph snapshot."""
    tasks: tuple[Any, ...] = getattr(state, "tasks", ()) or ()
    is_interrupted: bool = len(tasks) > 0 and bool(getattr(tasks[0], "interrupts", ()))
    required_tools: list[str] = []

    if is_interrupted:
        try:
            interrupt_val: Any = tasks[0].interrupts[0].value
            if isinstance(interrupt_val, dict):
                required_tools = [str(tool) for tool in interrupt_val.get("required_tools", [])]
        except IndexError, AttributeError, TypeError:
            required_tools = []

    return is_interrupted, required_tools


def get_active_documents(thread_id: str) -> list[str]:
    """Returns all unique uploaded document filenames for a thread from Chroma."""
    try:
        retriever: VectorStoreRetriever = get_retriever(thread_id)
        vector_store: Chroma = cast(Chroma, retriever.vectorstore)

        if vector_store._collection.count() > 0:
            db_data: dict[str, Any] = vector_store.get(include=["metadatas"])
            metadatas: list[Any] = db_data.get("metadatas") or []
            seen: set[str] = set()
            filenames: list[str] = []
            for meta in metadatas:
                if not isinstance(meta, dict):
                    continue
                doc_name: str = str(meta.get("doc_name", "")).strip()
                if not doc_name:
                    source: str = str(meta.get("source", "")).strip()
                    doc_name = Path(source).name if source else ""
                if doc_name and doc_name not in seen:
                    seen.add(doc_name)
                    filenames.append(doc_name)
            return filenames or ["Unknown Document"]

        return []

    except Exception as e:
        logging.info(f"Could not inspect active documents for thread {thread_id}: {e}")
        return []


def get_active_document(thread_id: str) -> str | None:
    """Returns the active uploaded document filename(s) for a thread from Chroma, if any."""
    docs: list[str] = get_active_documents(thread_id)
    return ", ".join(docs) if docs else None


def assert_thread_access(thread_id: str, user_id: str) -> None:
    """Verifies that the authenticated user owns the target conversation thread."""
    if not verify_thread_owner(thread_id=thread_id, user_id=user_id):
        raise PermissionError("Access denied for this conversation.")


def create_user_conversation(user_id: str) -> ConversationSummary:
    """Creates a new conversation thread and records its owner."""
    try:
        thread_id: str = str(uuid4())
        claim_thread_owner(thread_id=thread_id, user_id=user_id)
        return ConversationSummary(thread_id=thread_id, title="")
    except Exception as e:
        logging.info(f"Error creating conversation for user: {e}")
        raise MyException(e, sys) from e


def list_conversations(user_id: str) -> list[ConversationSummary]:
    """Lists all persisted conversation threads owned by user_id with their titles."""
    try:
        logging.info("Listing conversations...")
        threads: list[str] = load_conversations()
        mapping: dict[str, str] = load_thread_mapping(user_id=user_id)
        owned_threads: set[str] = set(mapping.keys())
        summaries: list[ConversationSummary] = [
            ConversationSummary(thread_id=thread_id, title=mapping.get(thread_id, ""))
            for thread_id in reversed(threads)
            if thread_id in owned_threads
        ]
        logging.info(f"Listed {len(summaries)} conversations.")
        return summaries

    except Exception as e:
        logging.info(f"Error listing conversations: {e}")
        raise MyException(e, sys) from e


def get_conversation_detail(thread_id: str, user_id: str) -> ConversationDetail:
    """Loads full message history, active document, and interrupt state for an owned thread."""
    assert_thread_access(thread_id=thread_id, user_id=user_id)
    try:
        logging.info(f"Loading conversation detail for {thread_id}...")
        mapping: dict[str, str] = load_thread_mapping(user_id=user_id)
        title: str = mapping.get(thread_id, "")
        active_documents: list[str] = get_active_documents(thread_id)
        active_document: str | None = ", ".join(active_documents) if active_documents else None

        config: RunnableConfig = get_runnable_config(
            thread_id=thread_id,
            thread_name=title or f"Conversation {thread_id[:8]}",
            user_id=user_id,
            active_document=active_document or "None",
        )
        state: StateSnapshot = get_workflow().get_state(config)
        state_values: dict[str, Any] = getattr(state, "values", {}) or {}

        messages: list[MessageItem] = []
        for msg in state_values.get("messages", []):
            if isinstance(msg, HumanMessage):
                messages.append(MessageItem(role="user", content=str(msg.content)))
            elif isinstance(msg, AIMessage):
                text: str = extract_text_content(msg.content)
                if text:
                    messages.append(MessageItem(role="assistant", content=text))

        awaiting_approval, required_tools = extract_interrupt_info(state)

        logging.info(f"Loaded conversation detail for {thread_id}.")
        return ConversationDetail(
            thread_id=thread_id,
            title=title,
            messages=messages,
            active_document=active_document,
            active_documents=active_documents,
            awaiting_approval=awaiting_approval,
            required_tools=required_tools,
        )

    except Exception as e:
        logging.info(f"Error loading conversation detail for {thread_id}: {e}")
        raise MyException(e, sys) from e


def stream_workflow_events(
    thread_id: str,
    user_id: str,
    message: str | None = None,
    resume: bool | None = None,
    model_mode: Literal["online", "local"] = "online",
    model_modes: (
        dict[Literal["generation", "title", "summary", "memory"], Literal["online", "local"]]
        | dict[str, Literal["online", "local"]]
        | None
    ) = None,
) -> Iterator[str]:
    """Streams LangGraph workflow execution as Server-Sent Events."""
    try:
        assert_thread_access(thread_id=thread_id, user_id=user_id)
        logging.info(f"Streaming workflow events for thread {thread_id}...")
        mapping: dict[str, str] = load_thread_mapping(user_id=user_id)
        thread_name: str = mapping.get(thread_id, f"Conversation {thread_id[:8]}")
        active_document: str | None = get_active_document(thread_id)

        config: RunnableConfig = get_runnable_config(
            thread_id=thread_id,
            thread_name=thread_name,
            user_id=user_id,
            active_document=active_document or "None",
        )
        config.setdefault("configurable", {})["model_mode"] = model_mode
        if model_modes is not None:
            config.setdefault("configurable", {})["model_modes"] = model_modes
        workflow: Any = get_workflow()

        input_data: Command[Any] | dict[str, list[HumanMessage]] = (
            Command(resume=resume)
            if resume is not None
            else {"messages": [HumanMessage(content=message or "", id=str(uuid4()))]}
        )

        accumulated_chunks: list[str] = []
        for message_chunk, metadata in workflow.stream(
            input=input_data,
            config=config,
            stream_mode="messages",
        ):
            if (
                isinstance(message_chunk, AIMessageChunk)
                and isinstance(metadata, dict)
                and metadata.get("langgraph_node") == "chat"
            ):
                text: str = extract_text_content(message_chunk.content)
                if text:
                    accumulated_chunks.append(text)
                    yield format_sse({"type": "token", "content": text})

            if isinstance(message_chunk, ToolMessage):
                tool_name: str = str(getattr(message_chunk, "name", None) or "tool")
                yield format_sse({"type": "tool", "name": tool_name})

        ai_text: str = "".join(accumulated_chunks)

        if not ai_text and resume is False:
            rejection_text = "Tool execution was rejected."
            ai_text = rejection_text
            yield format_sse({"type": "token", "content": rejection_text})
            workflow.update_state(
                config,
                {"messages": [AIMessage(content=rejection_text, id=str(uuid4()))]},
            )

        state: StateSnapshot = workflow.get_state(config)
        is_interrupted, required_tools = extract_interrupt_info(state)
        if is_interrupted:
            yield format_sse({"type": "interrupt", "required_tools": required_tools})

        if thread_id and not mapping.get(thread_id):
            history_parts: list[str] = []
            if message:
                history_parts.append(f"User: {message}")
            if ai_text:
                history_parts.append(f"Assistant: {ai_text}")
            history_text: str = "\n".join(history_parts)
            if history_text:
                modes_map: dict[str, Literal["online", "local"]] = cast(
                    dict[str, Literal["online", "local"]],
                    model_modes or {},
                )
                title_model_mode: Literal["online", "local"] = modes_map.get("title", model_mode)
                new_title: str = generate_title(
                    thread_id=thread_id,
                    conversation_history=history_text,
                    user_id=user_id,
                    model_mode=title_model_mode,
                )
                if new_title:
                    yield format_sse({"type": "title", "title": new_title})

        yield format_sse({"type": "done"})
        logging.info(f"Completed workflow stream for thread {thread_id}.")

    except Exception as e:
        logging.info(f"Error streaming workflow events for thread {thread_id}: {e}")
        yield format_sse({"type": "error", "detail": "An internal error occurred while streaming the response."})


def remove_conversation(thread_id: str, user_id: str) -> DeleteResponse:
    """Deletes an owned conversation thread, its checkpoints, title mapping, and documents."""
    assert_thread_access(thread_id=thread_id, user_id=user_id)
    try:
        logging.info(f"Deleting conversation {thread_id}...")
        delete_conversation(thread_id=thread_id)
        logging.info(f"Deleted conversation {thread_id}.")
        return DeleteResponse(status="deleted", thread_id=thread_id)

    except Exception as e:
        logging.info(f"Error deleting conversation {thread_id}: {e}")
        raise MyException(e, sys) from e


def remove_thread_documents(thread_id: str, user_id: str, filename: str | None = None) -> DeleteResponse:
    """Deletes one or all uploaded documents and vector store data for an owned thread."""
    assert_thread_access(thread_id=thread_id, user_id=user_id)
    try:
        if filename:
            logging.info(f"Deleting document '{filename}' for thread {thread_id}...")
            remove_document_from_collection(thread_id=thread_id, filename=filename)
            logging.info(f"Deleted document '{filename}' for thread {thread_id}.")
        else:
            logging.info(f"Deleting documents for thread {thread_id}...")
            delete_thread_documents(thread_id=thread_id)
            logging.info(f"Deleted documents for thread {thread_id}.")
        return DeleteResponse(status="deleted", thread_id=thread_id)

    except Exception as e:
        logging.info(f"Error deleting documents for thread {thread_id}: {e}")
        raise MyException(e, sys) from e


__all__: list[str] = [
    "assert_thread_access",
    "create_user_conversation",
    "extract_interrupt_info",
    "extract_text_content",
    "format_sse",
    "get_active_document",
    "get_active_documents",
    "get_conversation_detail",
    "list_conversations",
    "remove_conversation",
    "remove_thread_documents",
    "stream_workflow_events",
]
