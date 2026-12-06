import sys
from functools import lru_cache
from typing import Any, Literal

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables.base import RunnableSerializable
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_ollama import ChatOllama
from langsmith import traceable

from src.exception import MyException
from src.infra.config import PROMPTS_CONFIGS, get_llm, get_llm_params
from src.infra.database import save_row
from src.logger import logging

try:
    PARSER: StrOutputParser = StrOutputParser()
    PROMPT: ChatPromptTemplate = ChatPromptTemplate(
        [
            ("system", PROMPTS_CONFIGS.get("GENERATE_TITLE", {}).get("SYSTEM")),
            ("user", PROMPTS_CONFIGS.get("GENERATE_TITLE", {}).get("USER")),
        ]
    )
except Exception as e:
    raise MyException(e, sys) from e

CHAIN: RunnableSerializable | None = None
LOCAL_CHAIN: RunnableSerializable | None = None


@lru_cache(maxsize=2)
def get_title_chain(mode: Literal["online", "local"] = "online") -> RunnableSerializable:
    """Lazily initializes and caches the title generation chain for the given mode."""
    try:
        model: ChatGoogleGenerativeAI | ChatOllama = get_llm(
            params=get_llm_params("TITLE", mode=mode),
            mode=mode,
        )
        return PROMPT | model | PARSER
    except Exception as e:
        raise MyException(e, sys) from e


def __getattr__(name: str) -> Any:
    """Lazily resolves legacy module-level MODEL/LOCAL_MODEL attributes on first access."""
    if name == "MODEL":
        return get_llm(params=get_llm_params("TITLE", mode="online"), mode="online")
    if name == "LOCAL_MODEL":
        return get_llm(params=get_llm_params("TITLE", mode="local"), mode="local")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


@traceable(name="title_generator")
def generate_title(
    thread_id: str,
    conversation_history: str,
    user_id: str = "default_user",
    model_mode: Literal["online", "local"] = "online",
) -> str:
    """
    Generates a concise title for a given chat thread based on its early conversation history.

    Args:
        thread_id (str): The unique identifier for the conversation thread.
        conversation_history (str): A string representation of the initial conversation messages.
        user_id (str, optional): The ID of the user. Defaults to "default_user".
        model_mode (Literal["online", "local"], optional): Model execution mode. Defaults to "online".

    Returns:
        str:
            - The generated title string.

    Raises:
        MyException: If the title generation process fails.
    """
    try:
        logging.info(f"Generating title for thread {thread_id}...")

        if not conversation_history:
            logging.info(f"Empty conversation history; skipping title generation for thread {thread_id}.")
            return "New Conversation"

        override: RunnableSerializable | None = LOCAL_CHAIN if model_mode == "local" else CHAIN
        chain: RunnableSerializable = override if override is not None else get_title_chain(model_mode)
        safe_history: str = conversation_history.replace("<", "&lt;").replace(">", "&gt;")
        res: str = chain.invoke(input={"conversation_history": safe_history})
        if user_id != "default_user":
            save_row(thread_id=thread_id, thread_name=res, user_id=user_id)
        else:
            save_row(thread_id=thread_id, thread_name=res)

        logging.info(f"Generated title for thread {thread_id}: '{res}'.")
        return res

    except Exception as e:
        logging.info(f"Failed to generate title for thread {thread_id}: {e}")
        raise MyException(e, sys) from e


__all__: list[str] = ["CHAIN", "LOCAL_CHAIN", "generate_title", "get_title_chain"]
