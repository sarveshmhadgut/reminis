import sys
from pathlib import Path
from typing import Any

from langchain_core.tools import tool

from src.exception import MyException
from src.logger import logging


@tool(name_or_callable="file_search")
def file_search(filename: str) -> dict[str, Any]:
    """
    Search for a file in the local project workspace directory tree and return its contents.
    Do NOT use this tool for user-uploaded documents or files mentioned in 'Active Document in RAG Database';
    user-uploaded files are stored in the vector database and must be queried using the 'rag' tool.

    Args:
        filename (str): Name of the file in the local workspace directory to locate.

    Returns:
        dict[str, Any]:
            - A dictionary containing the file contents if found, otherwise an error message.

    Raises:
        MyException: If the file search process fails.
    """
    try:
        logging.info(f"Executing file_search tool for {filename}...")

        current: Path = Path.cwd().resolve()
        excluded_dirs: set[str] = {"__pycache__", "node_modules", "data", "logs", "app", "src", "configs", "tests"}
        max_files: int = 10
        max_chars_per_file: int = 32_000
        contents: list[str] = []

        if not filename.strip() or any(ch in filename for ch in ("*", "?", "[")):
            raise ValueError("Wildcard patterns are not permitted.")

        for filepath in current.rglob(filename):
            if len(contents) >= max_files:
                break
            resolved: Path = filepath.resolve()
            if not resolved.is_file() or not resolved.is_relative_to(current):
                continue
            rel_parts: tuple[str, ...] = resolved.relative_to(current).parts
            if any(part.startswith(".") or part in excluded_dirs for part in rel_parts):
                continue
            try:
                text: str = resolved.read_text(encoding="utf-8")[:max_chars_per_file]
            except UnicodeDecodeError, OSError:
                continue
            contents.append(f"{filepath.name}\n{text}\n")

        logging.info(f"Finished executing file_search tool for {filename}.")
        return {
            "status": "success",
            "filename": filename,
            "contents": "\n\n".join(contents) if contents else "No matching files found.",
        }

    except Exception as e:
        logging.info(f"Failed to execute file_search tool: {e}")
        raise MyException(e, sys) from e


__all__: list[str] = ["file_search"]
