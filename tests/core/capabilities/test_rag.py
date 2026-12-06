from unittest.mock import MagicMock, patch

import pytest
from chromadb.errors import NotFoundError
from langchain_core.documents.base import Document

from src.core.capabilities.rag import get_retriever, ingestion_pipeline


def test_get_retriever() -> None:
    """Test initializing and getting the RAG retriever."""
    with (
        patch("src.core.capabilities.rag.Chroma") as mock_chroma,
        patch("src.core.capabilities.rag.get_embeddings"),
    ):
        get_retriever("thread_67")

        # Verify Chroma initialization
        mock_chroma.assert_called_once()
        mock_chroma.return_value.as_retriever.assert_called_once()


def test_ingestion_pipeline_non_existent_collection() -> None:
    """Test ingestion pipeline when deleting a non-existent collection raises NotFoundError."""
    mock_doc = Document(page_content="Test cover letter content", metadata={"source": "test.pdf"})
    mock_loader = MagicMock()
    mock_loader.load.return_value = [mock_doc]

    mock_client = MagicMock()
    mock_client.get_collection.side_effect = NotFoundError("Collection [thread_test] does not exist")

    with (
        patch("src.core.capabilities.rag.PyPDFLoader", return_value=mock_loader),
        patch("src.core.capabilities.rag.get_embeddings"),
        patch("src.core.capabilities.rag.chromadb.PersistentClient", return_value=mock_client),
        patch("src.core.capabilities.rag.Chroma.from_documents") as mock_chroma_from_docs,
    ):
        result = ingestion_pipeline(filepath="test.pdf", chunk_size=1000, chunk_overlap=200, thread_id="thread_test")

        assert result["docs"] == 1
        assert result["filepath"] == "test.pdf"
        assert "retriever" in result
        mock_client.get_collection.assert_called_once_with(name="thread_test")
        mock_chroma_from_docs.assert_called_once()


def test_ingestion_pipeline_deduplicates_existing_doc() -> None:
    """Test ingestion replaces only prior chunks for the same doc_name without wiping the collection."""
    from src.core.capabilities.rag import ingestion_pipeline

    mock_doc = Document(page_content="Updated content.", metadata={"source": "/tmp/notes.pdf"})
    mock_loader = MagicMock()
    mock_loader.load.return_value = [mock_doc]

    mock_collection = MagicMock()
    mock_collection.get.return_value = {
        "ids": ["c1", "c2"],
        "metadatas": [{"doc_name": "notes.pdf"}, {"doc_name": "other.pdf"}],
    }
    mock_client = MagicMock()
    mock_client.get_collection.return_value = mock_collection

    with (
        patch("src.core.capabilities.rag.PyPDFLoader", return_value=mock_loader),
        patch("src.core.capabilities.rag.get_embeddings"),
        patch("src.core.capabilities.rag.chromadb.PersistentClient", return_value=mock_client),
        patch("src.core.capabilities.rag.Chroma.from_documents") as mock_chroma_from_docs,
    ):
        result = ingestion_pipeline(
            filepath="/tmp/notes.pdf", chunk_size=1000, chunk_overlap=200, thread_id="thread_test"
        )

        assert result["docs"] == 1
        mock_collection.delete.assert_called_once_with(ids=["c1"])
        mock_client.delete_collection.assert_not_called()
        mock_chroma_from_docs.assert_called_once()


def test_remove_document_from_collection() -> None:
    """Test removing a single document's chunks (including legacy source-only chunks) and empty collection."""
    from src.core.capabilities.rag import remove_document_from_collection

    mock_collection = MagicMock()
    mock_collection.get.return_value = {
        "ids": ["c1", "c2", "c3"],
        "metadatas": [
            {"doc_name": "notes.pdf"},
            {"source": "/tmp/uploads/notes.pdf"},
            {"doc_name": "other.pdf"},
        ],
    }
    mock_collection.count.return_value = 0
    mock_client = MagicMock()
    mock_client.get_collection.return_value = mock_collection

    with patch("src.core.capabilities.rag.chromadb.PersistentClient", return_value=mock_client):
        remove_document_from_collection(thread_id="thread_test", filename="../notes.pdf")

    mock_client.get_collection.assert_called_once_with(name="thread_test")
    mock_collection.delete.assert_called_once_with(ids=["c1", "c2"])
    mock_client.delete_collection.assert_called_once_with(name="thread_test")


def test_rag_tool() -> None:
    """Test executing the rag_tool to retrieve document content."""
    from src.core.tools.rag import rag_tool

    mock_doc = Document(page_content="Deep learning question text", metadata={"source": "test.md"})
    mock_retriever = MagicMock()
    mock_retriever.invoke.return_value = [mock_doc]

    mock_chroma = MagicMock()
    mock_chroma.as_retriever.return_value = mock_retriever

    config = {"configurable": {"thread_id": "thread_test"}}

    with (
        patch("src.core.tools.rag.Chroma", return_value=mock_chroma),
        patch("src.core.tools.rag.get_embeddings"),
    ):
        result = rag_tool.invoke({"query": "deep learning questions"}, config=config)
        assert result["status"] == "success"
        assert result["content"] == ["Deep learning question text"]
        assert result["metadata"] == [{"source": "test.md"}]


def test_ingestion_pipeline_rejects_empty_text() -> None:
    """Test ingestion raises ValueError when a document yields no extractable text."""
    mock_loader = MagicMock()
    mock_loader.load.return_value = [Document(page_content="   ", metadata={"source": "empty.pdf"})]

    with (
        patch("src.core.capabilities.rag.PyPDFLoader", return_value=mock_loader),
        pytest.raises(ValueError, match="No extractable text"),
    ):
        ingestion_pipeline(filepath="empty.pdf", chunk_size=1000, chunk_overlap=200, thread_id="thread_test")


def test_ingestion_pipeline_rejects_unreadable_text_file() -> None:
    """Test ingestion raises ValueError when TextLoader fails to decode a binary/unreadable file."""
    mock_loader = MagicMock()
    mock_loader.load.side_effect = RuntimeError("Error loading binary.png")

    with (
        patch("src.core.capabilities.rag.TextLoader", return_value=mock_loader),
        pytest.raises(ValueError, match="Unsupported or unreadable file"),
    ):
        ingestion_pipeline(filepath="binary.png", chunk_size=1000, chunk_overlap=200, thread_id="thread_test")
