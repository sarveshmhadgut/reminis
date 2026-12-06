import inspect
import os
import re
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from sqlite3 import Connection, Cursor
from typing import Any

from src.exception import MyException
from src.infra.config import PARAMS_CONFIGS, PROMPTS_CONFIGS, ROOT_DIR, get_conn, get_conn_lock
from src.logger import logging

get_checkpointer: Callable[..., Any] | None = None
get_retriever: Callable[..., Any] | None = None
ingestion_pipeline: Callable[..., Any] | None = None

_INITIALIZED_DBS: set[tuple[int, str]] = set()


def _ensure_mappings_table(conn: Connection, cursor: Cursor) -> None:
    """Creates the mappings table and migrates the user_id column once per connection."""
    db_list_row: tuple[Any, ...] | None = cursor.execute("PRAGMA database_list").fetchone()
    db_file: str = str(db_list_row[2]) if db_list_row and len(db_list_row) > 2 else ""
    cache_key: tuple[int, str] = (id(conn), db_file)
    if cache_key not in _INITIALIZED_DBS:
        cursor.execute(PROMPTS_CONFIGS.get("CREATE_TABLE"))
        columns: set[str] = {str(row[1]) for row in cursor.execute("PRAGMA table_info(mappings)").fetchall()}
        if "user_id" not in columns:
            cursor.execute("ALTER TABLE mappings ADD COLUMN user_id TEXT NOT NULL DEFAULT 'default_user'")
        _INITIALIZED_DBS.add(cache_key)


def load_conversations() -> list[str]:
    """
    Loads a list of available conversation thread IDs from the database.


    Returns:
        list[str]:
            - A list of conversation thread IDs.

    Raises:
        MyException: If the database operation fails.
    """
    try:
        logging.info("Retrieving conversation history from database...")

        checkpointer_fn = get_checkpointer
        if checkpointer_fn is None:
            from src.core.workflow.graph import get_checkpointer as _get_checkpointer

            checkpointer_fn = _get_checkpointer

        threads: list[str] = list(
            {
                checkpoint.config.get("configurable", {}).get("thread_id", "")
                for checkpoint in checkpointer_fn().list(None)
                if checkpoint.config.get("configurable", {}).get("thread_id")
            }
        )

        logging.info("Conversation history retrieved.")
        return threads

    except Exception as e:
        logging.info(f"Failed to retrieve conversations from database: {e}")
        raise MyException(e, sys) from e


def load_thread_mapping(user_id: str | None = None) -> dict[str, str]:
    """
    Loads a mapping of thread IDs to their generated titles, optionally filtered by user_id.


    Returns:
        dict[str, str]:
            - A dictionary mapping thread IDs to title strings.

    Raises:
        MyException: If the database operation fails.
    """
    try:
        logging.info("Retrieving thread mappings from database...")
        db_path: str = str(PARAMS_CONFIGS.get("FILES", {}).get("MAPPING_DB_FILEPATH", ""))
        with get_conn_lock(db_path):
            conn: Connection = get_conn(db_path=db_path)
            cursor: Cursor = conn.cursor()
            _ensure_mappings_table(conn, cursor)
            if user_id is not None:
                cursor.execute("SELECT thread_id, thread_name FROM mappings WHERE user_id = ?", (user_id,))
            else:
                cursor.execute(PROMPTS_CONFIGS.get("LOAD_ROWS"))
            thread_mappings: dict[str, str] = dict(cursor.fetchall())
            conn.commit()
        logging.info("Thread mappings retrieved.")
        return thread_mappings

    except Exception as e:
        logging.info(f"Failed to retrieve thread mappings from database: {e}")
        raise MyException(e, sys) from e


def save_row(thread_id: str, thread_name: str, user_id: str = "default_user") -> None:
    """
    Saves or updates a conversation thread and its title in the database.

    Args:
        thread_id (str): The unique identifier for the conversation thread.
        thread_name (str): The title of the conversation thread.
        user_id (str, optional): The owning user's identifier. Defaults to "default_user".


    Raises:
        MyException: If the database save operation fails.
    """
    try:
        logging.info("Inserting thread mapping into database...")

        db_path: str = str(PARAMS_CONFIGS.get("FILES", {}).get("MAPPING_DB_FILEPATH", ""))
        with get_conn_lock(db_path):
            conn: Connection = get_conn(db_path=db_path)
            cursor: Cursor = conn.cursor()
            _ensure_mappings_table(conn, cursor)
            cursor.execute(
                PROMPTS_CONFIGS.get("INSERT_ROW"),
                (thread_id, thread_name, user_id),
            )
            conn.commit()

        logging.info("Thread mapping inserted.")

    except Exception as e:
        logging.info(f"Failed to insert thread mapping: {e}")
        raise MyException(e, sys) from e


def claim_thread_owner(thread_id: str, user_id: str) -> None:
    """
    Records ownership of a thread for user_id if unclaimed, or verifies existing ownership.

    Raises:
        PermissionError: If the thread is already owned by a different user.
        MyException: If the database operation fails.
    """
    try:
        db_path: str = str(PARAMS_CONFIGS.get("FILES", {}).get("MAPPING_DB_FILEPATH", ""))
        with get_conn_lock(db_path):
            conn: Connection = get_conn(db_path=db_path)
            cursor: Cursor = conn.cursor()
            _ensure_mappings_table(conn, cursor)
            row: tuple[Any, ...] | None = cursor.execute(
                "SELECT user_id FROM mappings WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
            if row is None:
                cursor.execute(
                    "INSERT INTO mappings (thread_id, thread_name, user_id) VALUES (?, ?, ?)",
                    (thread_id, "", user_id),
                )
                conn.commit()
            elif str(row[0]) != user_id:
                raise PermissionError("Thread belongs to another user.")

    except PermissionError:
        raise
    except Exception as e:
        logging.info(f"Failed to claim thread ownership: {e}")
        raise MyException(e, sys) from e


def verify_thread_owner(thread_id: str, user_id: str) -> bool:
    """
    Verifies whether thread_id is owned by user_id.

    Returns:
        bool: True if the thread exists and belongs to user_id, False otherwise.

    Raises:
        MyException: If the database query fails.
    """
    try:
        db_path: str = str(PARAMS_CONFIGS.get("FILES", {}).get("MAPPING_DB_FILEPATH", ""))
        with get_conn_lock(db_path):
            conn: Connection = get_conn(db_path=db_path)
            cursor: Cursor = conn.cursor()
            _ensure_mappings_table(conn, cursor)
            row: tuple[Any, ...] | None = cursor.execute(
                "SELECT user_id FROM mappings WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
            return row is not None and str(row[0]) == user_id

    except Exception as e:
        logging.info(f"Failed to verify thread ownership: {e}")
        raise MyException(e, sys) from e


def _extract_upload_filename(file: Any) -> str:
    """Extract the uploaded filename from FastAPI UploadFile (.filename) or file-like (.name) objects."""
    filename_attr = getattr(file, "filename", None)
    if isinstance(filename_attr, str) and filename_attr:
        return filename_attr
    name_attr = getattr(file, "name", None)
    if isinstance(name_attr, str) and name_attr:
        return name_attr
    raise ValueError("Uploaded filename is empty.")


MAX_UPLOAD_BYTES: int = 10 * 1024 * 1024


def _ensure_upload_size(data: bytes | bytearray | memoryview) -> bytes | bytearray | memoryview:
    """Rejects uploaded payloads exceeding MAX_UPLOAD_BYTES."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("Uploaded file exceeds maximum allowed size (10 MiB).")
    return data


def _read_upload_bytes(file: Any) -> bytes | bytearray | memoryview:
    """Read raw bytes from a FastAPI UploadFile (.file.read()), buffer (.getbuffer()), or sync .read()."""
    file_obj = getattr(file, "file", None)
    if file_obj is not None and callable(getattr(file_obj, "read", None)):
        if callable(getattr(file_obj, "seek", None)):
            file_obj.seek(0)
        data = file_obj.read(MAX_UPLOAD_BYTES + 1)
        if isinstance(data, (bytes, bytearray, memoryview)):
            return _ensure_upload_size(data)

    if callable(getattr(file, "getbuffer", None)):
        data = file.getbuffer()
        if isinstance(data, (bytes, bytearray, memoryview)):
            return _ensure_upload_size(data)

    if callable(getattr(file, "read", None)):
        data = file.read()
        if inspect.isawaitable(data):
            raise TypeError("Async UploadFile.read() is not supported in sync save_file; provide .file.")
        if isinstance(data, (bytes, bytearray, memoryview)):
            return _ensure_upload_size(data)

    raise TypeError("Unsupported uploaded file object: expected .file.read(), .getbuffer(), or .read().")


def save_file(file: Any, thread_id: str = "default") -> dict[str, Any]:
    """
    Saves an uploaded file temporarily, ingests it into the vector store, and cleans up the temp file.

    Args:
        file (Any): The uploaded file object (FastAPI UploadFile or file-like with .name/.getbuffer()).
        thread_id (str, optional): Conversation thread ID for isolation. Defaults to "default".

    Returns:
        dict[str, Any]: Ingestion result metadata (empty dict if no file provided).

    Raises:
        MyException: If saving or ingesting the file fails.
    """
    try:
        if not file:
            return {}

        raw_name: str = _extract_upload_filename(file)
        logging.info(f"Saving uploaded file locally: {raw_name}...")
        base_uploads_dir = (ROOT_DIR / PARAMS_CONFIGS.get("FILES", {}).get("FILES_DIRNAME", "")).resolve()
        thread_slug: str = re.sub(r"[^\w-]", "", thread_id) or "default"
        FILES_DIRPATH = (base_uploads_dir / thread_slug).resolve()
        FILES_DIRPATH.mkdir(parents=True, exist_ok=True)

        safe_name: str = Path(raw_name).name
        if not safe_name:
            raise ValueError("Uploaded filename is empty.")
        filepath: Path = (FILES_DIRPATH / safe_name).resolve()
        if not filepath.is_relative_to(FILES_DIRPATH):
            raise ValueError(f"Invalid upload filename: {raw_name}")

        file_bytes: bytes | bytearray | memoryview = _read_upload_bytes(file)
        with open(filepath, "wb") as f:
            f.write(file_bytes)

        ingest_fn = ingestion_pipeline
        if ingest_fn is None:
            from src.core.capabilities.rag import ingestion_pipeline as _ingestion_pipeline

            ingest_fn = _ingestion_pipeline

        try:
            results: dict[str, Any] = ingest_fn(
                filepath=str(filepath),
                thread_id=thread_id,
                **PARAMS_CONFIGS.get("INGESTION_PIPELINE", {}),
            )
        finally:
            try:
                if filepath.exists():
                    os.remove(filepath)
            except OSError as e:
                logging.info(f"Could not delete temporary file {filepath}: {e}")

        logging.info(f"File processed and saved: {safe_name}.")
        return results

    except Exception as e:
        logging.info(f"Failed to save uploaded file: {e}")
        raise MyException(e, sys) from e


def delete_thread_documents(thread_id: str) -> bool:
    """
    Deletes uploaded files and the Chroma vector collection associated with a thread.

    Args:
        thread_id (str): The unique identifier for the conversation thread.

    Returns:
        bool: True when deletion completes.

    Raises:
        MyException: If deleting thread documents fails.
    """
    try:
        logging.info(f"Deleting uploaded documents and vector collection for thread {thread_id}...")
        base_uploads_dir = (ROOT_DIR / PARAMS_CONFIGS.get("FILES", {}).get("FILES_DIRNAME", "")).resolve()
        thread_slug: str = re.sub(r"[^\w-]", "", thread_id) or "default"
        thread_dir: Path = (base_uploads_dir / thread_slug).resolve()
        if thread_dir.is_relative_to(base_uploads_dir) and thread_dir != base_uploads_dir and thread_dir.exists():
            shutil.rmtree(thread_dir)

        retriever_fn = get_retriever
        if retriever_fn is None:
            from src.core.capabilities.rag import get_retriever as _get_retriever

            retriever_fn = _get_retriever

        retriever = retriever_fn(thread_id)
        vectorstore = getattr(retriever, "vectorstore", None)
        if vectorstore is not None and callable(getattr(vectorstore, "delete_collection", None)):
            try:
                vectorstore.delete_collection()
            except Exception as exc:
                logging.info(f"No Chroma collection deleted for thread {thread_id}: {exc}")

        logging.info(f"Deleted documents for thread {thread_id}.")
        return True

    except Exception as e:
        logging.info(f"Failed to delete documents for thread {thread_id}: {e}")
        raise MyException(e, sys) from e


def delete_conversation(thread_id: str) -> bool:
    """
    Deletes a conversation's checkpoints, thread title mapping, and uploaded documents.

    Args:
        thread_id (str): The unique identifier for the conversation thread.

    Returns:
        bool: True when deletion completes.

    Raises:
        MyException: If deleting the conversation fails.
    """
    try:
        logging.info(f"Deleting conversation {thread_id}...")
        checkpointer_fn = get_checkpointer
        if checkpointer_fn is None:
            from src.core.workflow.graph import get_checkpointer as _get_checkpointer

            checkpointer_fn = _get_checkpointer

        checkpointer = checkpointer_fn()
        delete_thread_fn = getattr(checkpointer, "delete_thread", None)
        if callable(delete_thread_fn):
            try:
                delete_thread_fn(thread_id)
            except Exception as exc:
                logging.info(f"Could not delete checkpoints for thread {thread_id}: {exc}")

        db_path: str = str(PARAMS_CONFIGS.get("FILES", {}).get("MAPPING_DB_FILEPATH", ""))
        with get_conn_lock(db_path):
            conn: Connection = get_conn(db_path=db_path)
            cursor: Cursor = conn.cursor()
            _ensure_mappings_table(conn, cursor)
            cursor.execute("DELETE FROM mappings WHERE thread_id = ?", (thread_id,))
            conn.commit()

        delete_thread_documents(thread_id)
        logging.info(f"Deleted conversation {thread_id}.")
        return True

    except Exception as e:
        logging.info(f"Failed to delete conversation {thread_id}: {e}")
        raise MyException(e, sys) from e


__all__: list[str] = [
    "claim_thread_owner",
    "delete_conversation",
    "delete_thread_documents",
    "load_conversations",
    "load_thread_mapping",
    "save_file",
    "save_row",
    "verify_thread_owner",
]
