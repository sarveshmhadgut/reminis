import os
import sys
from functools import lru_cache
from typing import Any, Literal

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables.base import Runnable, RunnableSerializable
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_ollama import ChatOllama

from src.core.capabilities.memory import DecisionSchema
from src.core.tools import available_tools
from src.exception import MyException
from src.infra.config import PROMPTS_CONFIGS, get_llm, get_llm_params

try:
    DB_URI: str | None = os.getenv(key="DB_URI")
    PARSER: StrOutputParser = StrOutputParser()

    MEMORY_PROMPT: ChatPromptTemplate = ChatPromptTemplate(
        [
            ("system", PROMPTS_CONFIGS.get("MEMORY", {}).get("SYSTEM")),
            ("user", PROMPTS_CONFIGS.get("MEMORY", {}).get("USER")),
        ]
    )
    CHAT_PROMPT: ChatPromptTemplate = ChatPromptTemplate(
        [
            ("system", PROMPTS_CONFIGS.get("CHAT", {}).get("SYSTEM")),
            ("placeholder", "{messages}"),
        ]
    )
    SUMMARY_PROMPT: ChatPromptTemplate = ChatPromptTemplate(
        [
            ("system", PROMPTS_CONFIGS.get("SUMMARIZE", {}).get("SYSTEM")),
            ("placeholder", "{messages}"),
            ("user", PROMPTS_CONFIGS.get("SUMMARIZE", {}).get("USER")),
        ]
    )
except Exception as e:
    raise MyException(e, sys) from e


@lru_cache(maxsize=2)
def get_bound_model(mode: Literal["online", "local"] = "online") -> Runnable:
    """Lazily initializes and caches the tool-bound generation model."""
    try:
        model: ChatGoogleGenerativeAI | ChatOllama = get_llm(
            params=get_llm_params("GENERATION", mode=mode),
            mode=mode,
        )
        return model.bind_tools(tools=available_tools)
    except Exception as e:
        raise MyException(e, sys) from e


@lru_cache(maxsize=2)
def get_memory_model(mode: Literal["online", "local"] = "online") -> Runnable:
    """Lazily initializes and caches the structured-output memory model."""
    try:
        model: ChatGoogleGenerativeAI | ChatOllama = get_llm(
            params=get_llm_params("MEMORY", mode=mode),
            mode=mode,
        )
        return model.with_structured_output(schema=DecisionSchema)
    except Exception as e:
        raise MyException(e, sys) from e


@lru_cache(maxsize=2)
def get_chat_chain(mode: Literal["online", "local"] = "online") -> RunnableSerializable:
    """Lazily builds and caches the chat runnable chain."""
    return CHAT_PROMPT | get_bound_model(mode)


@lru_cache(maxsize=2)
def get_memory_chain(mode: Literal["online", "local"] = "online") -> RunnableSerializable:
    """Lazily builds and caches the memory extraction runnable chain."""
    return MEMORY_PROMPT | get_memory_model(mode)


@lru_cache(maxsize=2)
def get_summary_chain(mode: Literal["online", "local"] = "online") -> RunnableSerializable:
    """Lazily builds and caches the conversation summary runnable chain."""
    try:
        model: ChatGoogleGenerativeAI | ChatOllama = get_llm(
            params=get_llm_params("SUMMARY", mode=mode),
            mode=mode,
        )
        return SUMMARY_PROMPT | model | PARSER
    except Exception as e:
        raise MyException(e, sys) from e


def __getattr__(name: str) -> Any:
    """Lazily resolves legacy module-level chain and model constants on first access."""
    lazy_map: dict[str, tuple[Any, Literal["online", "local"]]] = {
        "BOUND_MODEL": (get_bound_model, "online"),
        "LOCAL_BOUND_MODEL": (get_bound_model, "local"),
        "MEMORY_MODEL": (get_memory_model, "online"),
        "LOCAL_MEMORY_MODEL": (get_memory_model, "local"),
        "CHAT_CHAIN": (get_chat_chain, "online"),
        "LOCAL_CHAT_CHAIN": (get_chat_chain, "local"),
        "MEMORY_CHAIN": (get_memory_chain, "online"),
        "LOCAL_MEMORY_CHAIN": (get_memory_chain, "local"),
        "SUMMARY_CHAIN": (get_summary_chain, "online"),
        "LOCAL_SUMMARY_CHAIN": (get_summary_chain, "local"),
    }
    if name in lazy_map:
        factory, mode = lazy_map[name]
        return factory(mode)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__: list[str] = [
    "DB_URI",
    "get_bound_model",
    "get_chat_chain",
    "get_memory_chain",
    "get_memory_model",
    "get_summary_chain",
]
