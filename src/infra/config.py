import os
import sqlite3
import sys
import threading
from pathlib import Path
from typing import Any, Literal

import yaml
from dotenv import load_dotenv
from langchain_core.runnables import RunnableConfig
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings
from langchain_ollama import ChatOllama

from src.exception import MyException
from src.logger import logging

ROOT_DIR = Path(__file__).resolve().parent.parent.parent

try:
    load_dotenv()
    PARAMS_CONFIGS = yaml.safe_load((ROOT_DIR / "configs/params.yaml").read_text(encoding="utf-8"))
    PROMPTS_CONFIGS = yaml.safe_load((ROOT_DIR / "configs/prompts.yaml").read_text(encoding="utf-8"))

except Exception as e:
    raise MyException(e, sys) from e


LLMSection = Literal["GENERATION", "TITLE", "SUMMARY", "MEMORY"]


def get_llm_params(
    section: LLMSection,
    mode: Literal["online", "local"] = "online",
) -> dict[str, Any]:
    """
    Retrieves LLM configuration parameters for a specific functional section and mode.

    Supports both per-section nested configs (LLM.<SECTION> / LOCAL_LLM.<SECTION>)
    and legacy flat configs (LLM / LOCAL_LLM).

    Args:
        section (LLMSection): Target section ("GENERATION", "TITLE", "SUMMARY", "MEMORY").
        mode (Literal["online", "local"], optional): Model execution mode. Defaults to "online".

    Returns:
        dict[str, Any]: Dictionary of keyword arguments for LLM initialization.

    Raises:
        MyException: If mode is unsupported or retrieving parameters fails.
    """
    try:
        if mode not in ("online", "local"):
            raise ValueError(f"Unsupported model mode: {mode}")

        root_key: str = "LOCAL_LLM" if mode == "local" else "LLM"
        block: dict[str, Any] = PARAMS_CONFIGS.get(root_key, {})
        if not isinstance(block, dict):
            return {}

        section_cfg = block.get(section)
        if isinstance(section_cfg, dict):
            return dict(section_cfg)

        if "model" in block:
            return {k: v for k, v in block.items() if k not in {"GENERATION", "TITLE", "SUMMARY", "MEMORY"}}

        return {}

    except Exception as e:
        logging.info(f"Failed to retrieve LLM params for section {section} ({mode}): {e}")
        raise MyException(e, sys) from e


def get_local_llm(params: dict[str, Any]) -> ChatOllama:
    """
    Initializes and returns the ChatOllama instance for local model inference.

    Args:
        params (dict[str, Any]): Dictionary containing local LLM configuration parameters.

    Returns:
        ChatOllama:
            - The configured local language model instance.

    Raises:
        MyException: If initializing the local LLM fails.
    """
    try:
        logging.info("Initializing local LLM...")
        res: ChatOllama = ChatOllama(**params)

        logging.info("Local LLM initialized.")
        return res

    except Exception as e:
        logging.info(f"Failed to initialize local LLM: {e}")
        raise MyException(e, sys) from e


def get_llm(
    params: dict[str, Any],
    mode: Literal["online", "local"] = "online",
) -> ChatGoogleGenerativeAI | ChatOllama:
    """
    Initializes and returns the configured language model instance.

    Args:
        params (dict[str, Any]): Dictionary containing LLM configuration parameters.
        mode (Literal["online", "local"], optional): Model execution mode. Defaults to "online".

    Returns:
        ChatGoogleGenerativeAI | ChatOllama:
            - The configured language model instance for the requested mode.

    Raises:
        MyException: If initializing the LLM fails or mode is unsupported.
    """
    try:
        if mode == "local":
            return get_local_llm(params=params)
        if mode != "online":
            raise ValueError(f"Unsupported model mode: {mode}")

        logging.info("Initializing LLM...")
        res: ChatGoogleGenerativeAI = ChatGoogleGenerativeAI(**params)

        logging.info("LLM initialized.")
        return res

    except Exception as e:
        logging.info(f"Failed to initialize LLM: {e}")
        raise MyException(e, sys) from e


def get_embeddings(params: dict[str, Any]) -> GoogleGenerativeAIEmbeddings:
    """
    Initializes and returns the GoogleGenerativeAIEmbeddings instance.

    Args:
        params (dict[str, Any]): Dictionary containing embedding configuration parameters.

    Returns:
        GoogleGenerativeAIEmbeddings:
            - The configured embeddings instance.

    Raises:
        MyException: If initializing the embeddings model fails.
    """
    try:
        logging.info("Initializing Embedding Model...")
        res: GoogleGenerativeAIEmbeddings = GoogleGenerativeAIEmbeddings(**params)

        logging.info("Embedding Model initialized.")
        return res

    except Exception as e:
        logging.info(f"Failed to initialize Embedding Model: {e}")
        raise MyException(e, sys) from e


# database
_CACHE_LOCK: threading.RLock = threading.RLock()
_CONN_CACHE: dict[Path, sqlite3.Connection] = {}
_CONN_LOCKS: dict[Path, threading.RLock] = {}


def get_conn_lock(db_path: str) -> threading.RLock:
    """
    Returns the re-entrant lock associated with a SQLite database path.

    Args:
        db_path (str): The file path to the SQLite database.

    Returns:
        threading.RLock: Lock serializing operations on the shared connection.
    """
    resolved_path: Path = (ROOT_DIR / db_path).resolve()
    with _CACHE_LOCK:
        return _CONN_LOCKS.setdefault(resolved_path, threading.RLock())


def get_conn(db_path: str) -> sqlite3.Connection:
    """
    Returns a cached, thread-safe connection to a SQLite database.

    Args:
        db_path (str): The file path to the SQLite database.

    Returns:
        sqlite3.Connection:
            - The active, reused database connection object.

    Raises:
        MyException: If connecting to the database fails.
    """
    try:
        resolved_path: Path = (ROOT_DIR / db_path).resolve()
        with _CACHE_LOCK:
            cached_conn: sqlite3.Connection | None = _CONN_CACHE.get(resolved_path)
            if cached_conn is not None:
                try:
                    cached_conn.execute("SELECT 1")
                    return cached_conn
                except sqlite3.ProgrammingError:
                    _CONN_CACHE.pop(resolved_path, None)

            logging.info(f"Connecting to database at {db_path}...")
            resolved_path.parent.mkdir(parents=True, exist_ok=True)

            conn: sqlite3.Connection = sqlite3.connect(
                database=str(resolved_path),
                check_same_thread=False,
                timeout=30.0,
            )
            conn.execute("PRAGMA journal_mode=WAL;")
            _CONN_CACHE[resolved_path] = conn
            _CONN_LOCKS.setdefault(resolved_path, threading.RLock())
            logging.info(f"Connected to database at {db_path}.")
            return conn

    except Exception as e:
        logging.info(f"Failed to connect to database at {db_path}: {e}")
        raise MyException(e, sys) from e


def close_all_conns() -> None:
    """
    Closes all cached SQLite database connections and clears the cache.

    Raises:
        MyException: If closing cached connections fails.
    """
    try:
        with _CACHE_LOCK:
            for db_path, conn in list(_CONN_CACHE.items()):
                try:
                    conn.close()
                    logging.info(f"Closed database connection for {db_path}.")
                except sqlite3.Error as exc:
                    logging.info(f"Error closing database connection for {db_path}: {exc}")
            _CONN_CACHE.clear()

    except Exception as e:
        logging.info(f"Failed to close database connections: {e}")
        raise MyException(e, sys) from e


# runnable
def get_runnable_config(
    thread_id: str,
    thread_name: str,
    user_id: str = "default_user",
    active_document: str = "None",
    model_mode: Literal["online", "local"] = "online",
    model_modes: dict[str, Literal["online", "local"]] | None = None,
) -> RunnableConfig:
    """
    Constructs a LangGraph RunnableConfig object with session metadata.

    Args:
        thread_id (str): The unique identifier for the conversation thread.
        thread_name (str): The title of the conversation thread.
        user_id (str, optional): The ID of the user. Defaults to "default_user".
        active_document (str, optional): Active uploaded document name for RAG. Defaults to "None".
        model_mode (Literal["online", "local"], optional): Selected model mode. Defaults to "online".
        model_modes (dict[str, Literal["online", "local"]] | None, optional): Per-node model mode overrides.
            Defaults to None.

    Returns:
        RunnableConfig:
            - The configuration object for LangGraph execution.

    Raises:
        MyException: If constructing the configuration fails.
    """

    try:
        logging.info(f"Configuring run context for thread {thread_id} and user {user_id}...")
        configurable: dict[str, Any] = {
            "thread_id": thread_id,
            "user_id": user_id,
            "active_document": active_document,
            "model_mode": model_mode,
        }
        if model_modes is not None:
            configurable["model_modes"] = model_modes

        res = RunnableConfig(
            configurable=configurable,
            metadata={
                "thread_id": thread_id,
                "thread_name": thread_name,
                "user_id": user_id,
                "environment": os.getenv("APP_ENV", "default"),
                "app": "reminis",
            },
            run_name="reminis_turn",
        )

        logging.info(f"Run context configured for thread {thread_id}.")
        return res

    except Exception as e:
        logging.info(f"Failed to configure run context for thread {thread_id}: {e}")
        raise MyException(e, sys) from e


__all__: list[str] = [
    "LLMSection",
    "PARAMS_CONFIGS",
    "PROMPTS_CONFIGS",
    "ROOT_DIR",
    "close_all_conns",
    "get_conn",
    "get_conn_lock",
    "get_embeddings",
    "get_llm",
    "get_llm_params",
    "get_local_llm",
    "get_runnable_config",
]
