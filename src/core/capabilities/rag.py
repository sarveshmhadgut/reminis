import re
import sys
from pathlib import Path
from typing import Any

import chromadb
from chromadb.errors import NotFoundError
from langchain_chroma import Chroma
from langchain_community.document_loaders import PyPDFLoader, TextLoader
from langchain_core.documents.base import Document
from langchain_core.vectorstores.base import VectorStoreRetriever
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_text_splitters import Language, RecursiveCharacterTextSplitter
from langsmith import traceable

from src.exception import MyException
from src.infra.config import PARAMS_CONFIGS, ROOT_DIR, get_embeddings
from src.logger import logging

LANGUAGE_MAP: dict[str, Language] = {
    ".md": Language.MARKDOWN,
    ".py": Language.PYTHON,
    ".java": Language.JAVA,
    ".cpp": Language.CPP,
    ".js": Language.JS,
    ".ts": Language.TS,
    ".html": Language.HTML,
}

VECTOR_DB_PATH = str(ROOT_DIR / PARAMS_CONFIGS.get("FILES", {}).get("VECTOR_DB_PATH", ""))


def sanitize_collection_name(thread_id: str) -> str:
    """Sanitizes a thread ID into a safe Chroma collection name (3-63 chars, alphanumeric ends)."""
    cleaned: str = re.sub(r"[^\w-]", "", thread_id).strip("_-")[:63].rstrip("_-")
    if len(cleaned) < 3:
        return "default_thread"
    if not cleaned[0].isalnum() or not cleaned[-1].isalnum():
        return "default_thread"
    return cleaned


def get_retriever(thread_id: str) -> VectorStoreRetriever:
    """
    Configures and retrieves a VectorStoreRetriever for a specific thread.

    Args:
        thread_id (str): The unique identifier for the conversation thread.

    Returns:
        VectorStoreRetriever:
            - The configured retriever instance for the thread.

    Raises:
        MyException: If configuring the retriever fails.
    """
    try:
        logging.info(f"Configuring retriever for thread {thread_id}...")

        safe_collection: str = sanitize_collection_name(thread_id)
        embeddings: GoogleGenerativeAIEmbeddings = get_embeddings(params=PARAMS_CONFIGS.get("EMBEDDINGS", {}))
        vector_store: Chroma = Chroma(
            collection_name=safe_collection,
            embedding_function=embeddings,
            persist_directory=VECTOR_DB_PATH,
        )

        retriever: VectorStoreRetriever = vector_store.as_retriever(**PARAMS_CONFIGS.get("RETRIEVER", {}))

        logging.info(f"Retriever configured for thread {thread_id}.")
        return retriever

    except Exception as e:
        logging.info(f"Failed to configure retriever for thread {thread_id}: {e}")
        raise MyException(e, sys) from e


@traceable(name="ingestion_pipeline")
def ingestion_pipeline(
    filepath: str,
    chunk_size: int,
    chunk_overlap: int,
    thread_id: str = "default",
) -> dict[str, Any]:
    """
    Processes and ingests a document into the vector store.

    Args:
        filepath (str): The absolute path to the file being ingested.
        chunk_size (int): The maximum size of each text chunk.
        chunk_overlap (int): The number of overlapping characters between chunks.
        thread_id (str, optional): Conversation thread ID for collection isolation. Defaults to "default".

    Returns:
        dict[str, Any]:
            - Metadata describing the ingestion result, including "chunks" and "retriever".

    Raises:
        MyException: If the document ingestion process fails.
    """
    try:
        logging.info(f"Starting ingestion pipeline for {filepath}...")

        safe_collection: str = sanitize_collection_name(thread_id)
        ext: str = Path(filepath).suffix.lower()

        if ext == ".pdf":
            loader: Any = PyPDFLoader(file_path=filepath)
            documents: list[Document] = loader.load()
            splitter: RecursiveCharacterTextSplitter = RecursiveCharacterTextSplitter(
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
                separators=["\n\n", "\n", " ", ""],
            )
        else:
            loader = TextLoader(file_path=filepath, encoding="utf-8")
            try:
                documents = loader.load()
            except (UnicodeDecodeError, RuntimeError) as exc:
                raise ValueError(f"Unsupported or unreadable file '{Path(filepath).name}'.") from exc

            if ext in LANGUAGE_MAP:
                splitter = RecursiveCharacterTextSplitter.from_language(
                    language=LANGUAGE_MAP[ext],
                    chunk_size=chunk_size,
                    chunk_overlap=chunk_overlap,
                )
            else:
                splitter = RecursiveCharacterTextSplitter(
                    chunk_size=chunk_size,
                    chunk_overlap=chunk_overlap,
                    separators=["\n\n", "\n", " ", ""],
                )

        chunks: list[Document] = splitter.split_documents(documents=documents)
        if not chunks or not any(chunk.page_content.strip() for chunk in chunks):
            raise ValueError(f"No extractable text found in '{Path(filepath).name}'.")
        doc_name: str = Path(filepath).name
        for chunk in chunks:
            chunk.metadata["doc_name"] = doc_name

        embeddings: GoogleGenerativeAIEmbeddings = get_embeddings(params=PARAMS_CONFIGS.get("EMBEDDINGS", {}))

        try:
            client: chromadb.ClientAPI = chromadb.PersistentClient(path=VECTOR_DB_PATH)
            collection: Any = client.get_collection(name=safe_collection)
            existing_ids: list[str] = _matching_doc_ids(collection=collection, doc_name=doc_name)
            if existing_ids:
                collection.delete(ids=existing_ids)

        except (ValueError, NotFoundError) as e:
            logging.info(f"Bypassed document deduplication: {e}")

        vector_store: Chroma = Chroma.from_documents(
            documents=chunks,
            embedding=embeddings,
            persist_directory=VECTOR_DB_PATH,
            collection_name=safe_collection,
        )

        retriever: VectorStoreRetriever = vector_store.as_retriever(**PARAMS_CONFIGS.get("RETRIEVER", {}))

        logging.info(f"Ingestion pipeline completed for {filepath}.")
        return {
            "filepath": str(filepath),
            "docs": len(documents),
            "chunks": len(chunks),
            "retriever": retriever,
        }

    except ValueError:
        raise
    except Exception as e:
        logging.info(f"Failed to run ingestion pipeline for {filepath}: {e}")
        raise MyException(e, sys) from e


def _matching_doc_ids(collection: Any, doc_name: str) -> list[str]:
    """Returns Chroma chunk IDs matching `doc_name` via `doc_name` or `source` basename."""
    db_data: dict[str, Any] = collection.get(include=["metadatas"]) or {}
    ids: list[Any] = db_data.get("ids") or []
    metadatas: list[Any] = db_data.get("metadatas") or []
    matching: list[str] = []
    for chunk_id, meta in zip(ids, metadatas, strict=False):
        if not isinstance(meta, dict):
            continue
        meta_doc_name: str = str(meta.get("doc_name", "")).strip()
        source_path: str = str(meta.get("source", "")).strip()
        source_name: str = Path(source_path).name if source_path else ""
        if meta_doc_name == doc_name or source_name == doc_name:
            matching.append(str(chunk_id))
    return matching


def remove_document_from_collection(thread_id: str, filename: str) -> None:
    """
    Removes all vector chunks for a single uploaded document from a thread's Chroma collection.

    Args:
        thread_id (str): Conversation thread ID for collection isolation.
        filename (str): Sanitized filename (`doc_name`) to remove.

    Raises:
        MyException: If removing the document chunks fails.
    """
    try:
        safe_name: str = Path(filename).name
        if not safe_name:
            return

        safe_collection: str = sanitize_collection_name(thread_id)
        client: chromadb.ClientAPI = chromadb.PersistentClient(path=VECTOR_DB_PATH)
        collection: Any = client.get_collection(name=safe_collection)
        matching_ids: list[str] = _matching_doc_ids(collection=collection, doc_name=safe_name)
        if matching_ids:
            collection.delete(ids=matching_ids)
        if collection.count() == 0:
            client.delete_collection(name=safe_collection)
        logging.info(f"Removed document '{safe_name}' from collection {safe_collection}.")

    except (ValueError, NotFoundError) as e:
        logging.info(f"Bypassed document removal for '{filename}' in {thread_id}: {e}")

    except Exception as e:
        logging.info(f"Failed to remove document '{filename}' for thread {thread_id}: {e}")
        raise MyException(e, sys) from e


__all__: list[str] = [
    "get_retriever",
    "ingestion_pipeline",
    "remove_document_from_collection",
    "sanitize_collection_name",
]
