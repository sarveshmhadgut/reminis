import sys
from typing import Any

from langchain_chroma import Chroma
from langchain_core.documents.base import Document
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langchain_core.vectorstores.base import VectorStoreRetriever
from langchain_google_genai import GoogleGenerativeAIEmbeddings

from src.core.capabilities.rag import sanitize_collection_name
from src.exception import MyException
from src.infra.config import PARAMS_CONFIGS, ROOT_DIR, get_embeddings
from src.logger import logging

VECTOR_DB_PATH = str(ROOT_DIR / PARAMS_CONFIGS.get("FILES", {}).get("VECTOR_DB_PATH", ""))


@tool(name_or_callable="rag")
def rag_tool(query: str, config: RunnableConfig) -> dict[str, Any]:
    """
    Retrieves relevant passages, contents, and information from user-uploaded active documents in the vector database.
    Use this tool whenever the user asks questions about, requests a summary of, refers to, or wants to extract
    information from an uploaded document or active file.

    Args:
        query (str): The search query or semantic keywords to retrieve relevant information from the document.
        config (RunnableConfig): Execution configuration containing the thread ID.

    Returns:
        dict[str, Any]:
            - A dictionary containing the retrieved text or an error message.

    Raises:
        MyException: If the RAG retrieval process fails.
    """
    try:
        logging.info(f"Executing rag_tool for {query}...")

        current_thread: str = sanitize_collection_name(config.get("configurable", {}).get("thread_id", ""))
        embeddings: GoogleGenerativeAIEmbeddings = get_embeddings(params=PARAMS_CONFIGS.get("EMBEDDINGS", {}))
        vector_store: Chroma = Chroma(
            collection_name=current_thread,
            embedding_function=embeddings,
            persist_directory=VECTOR_DB_PATH,
        )
        retriever: VectorStoreRetriever = vector_store.as_retriever(**PARAMS_CONFIGS.get("RETRIEVER", {}))

        res: list[Document] = retriever.invoke(input=query)
        content: list[str] = [doc.page_content for doc in res]
        metadata: list[dict[Any, Any]] = [doc.metadata for doc in res]

        logging.info(f"Finished executing rag_tool for {query}.")
        return {
            "status": "success",
            "content": content,
            "metadata": metadata,
        }

    except Exception as e:
        logging.info(f"Failed to execute rag_tool : {e}")
        raise MyException(e, sys) from e


__all__: list[str] = ["rag_tool"]
