import io
import sqlite3
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi import UploadFile

from src.exception import MyException
from src.infra.config import close_all_conns, get_conn
from src.infra.database import (
    MAX_UPLOAD_BYTES,
    claim_thread_owner,
    delete_conversation,
    delete_thread_documents,
    load_thread_mapping,
    save_file,
    save_row,
    verify_thread_owner,
)


def test_save_row_and_load_thread_mapping(tmp_path: Path) -> None:
    """Verify save_row upserts thread mappings and load_thread_mapping reads them."""
    db_file = tmp_path / "mapping.db"

    def _connect(db_path: str) -> sqlite3.Connection:
        return sqlite3.connect(str(db_file), check_same_thread=False)

    with patch("src.infra.database.get_conn", side_effect=_connect):
        save_row("thread-1", "Initial Title")
        save_row("thread-1", "Updated Title")
        mappings = load_thread_mapping()

    assert mappings == {"thread-1": "Updated Title"}


def test_save_file_sanitizes_filename(tmp_path: Path) -> None:
    """Verify save_file strips path traversal segments from uploaded filenames."""
    mock_file = MagicMock()
    mock_file.name = "../../evil.txt"
    mock_file.getbuffer.return_value = b"safe content"

    with (
        patch("src.infra.database.ROOT_DIR", tmp_path),
        patch.dict(
            "src.infra.database.PARAMS_CONFIGS",
            {"FILES": {"FILES_DIRNAME": "uploads"}, "INGESTION_PIPELINE": {"chunk_size": 100, "chunk_overlap": 20}},
        ),
        patch("src.infra.database.ingestion_pipeline", return_value={"chunks": 1}) as mock_ingest,
    ):
        save_file(mock_file, thread_id="thread-123")

    expected_path = str((tmp_path / "uploads" / "thread-123" / "evil.txt").resolve())
    mock_ingest.assert_called_once_with(
        filepath=expected_path, thread_id="thread-123", chunk_size=100, chunk_overlap=20
    )


def test_save_file_supports_fastapi_upload_file(tmp_path: Path) -> None:
    """Verify save_file supports FastAPI UploadFile (.filename and .file.read()) with sanitization."""
    upload = UploadFile(filename="../nested/report.pdf", file=io.BytesIO(b"pdf-bytes"))

    with (
        patch("src.infra.database.ROOT_DIR", tmp_path),
        patch.dict(
            "src.infra.database.PARAMS_CONFIGS",
            {"FILES": {"FILES_DIRNAME": "uploads"}, "INGESTION_PIPELINE": {"chunk_size": 100, "chunk_overlap": 20}},
        ),
        patch("src.infra.database.ingestion_pipeline", return_value={"chunks": 2}) as mock_ingest,
    ):
        result = save_file(upload, thread_id="thread-456")

    expected_path = str((tmp_path / "uploads" / "thread-456" / "report.pdf").resolve())
    assert result == {"chunks": 2}
    mock_ingest.assert_called_once_with(
        filepath=expected_path, thread_id="thread-456", chunk_size=100, chunk_overlap=20
    )


def test_delete_thread_documents_removes_dir_and_collection(tmp_path: Path) -> None:
    """Verify delete_thread_documents removes the thread upload dir and deletes the Chroma collection."""
    thread_dir = tmp_path / "uploads" / "thread-del"
    thread_dir.mkdir(parents=True)
    (thread_dir / "doc.txt").write_text("hello", encoding="utf-8")

    mock_retriever = MagicMock()

    with (
        patch("src.infra.database.ROOT_DIR", tmp_path),
        patch.dict("src.infra.database.PARAMS_CONFIGS", {"FILES": {"FILES_DIRNAME": "uploads"}}),
        patch("src.infra.database.get_retriever", return_value=mock_retriever) as mock_get_retriever,
    ):
        result = delete_thread_documents("thread-del")

    assert result is True
    assert not thread_dir.exists()
    mock_get_retriever.assert_called_once_with("thread-del")
    mock_retriever.vectorstore.delete_collection.assert_called_once()


def test_delete_conversation_cleans_checkpoints_mapping_and_docs(tmp_path: Path) -> None:
    """Verify delete_conversation deletes checkpoints, SQLite mapping row, and thread documents."""
    db_file = tmp_path / "mapping.db"

    def _connect(db_path: str) -> sqlite3.Connection:
        return sqlite3.connect(str(db_file), check_same_thread=False)

    mock_checkpointer = MagicMock()

    with (
        patch("src.infra.database.get_conn", side_effect=_connect),
        patch("src.infra.database.get_checkpointer", return_value=mock_checkpointer),
        patch("src.infra.database.delete_thread_documents", return_value=True) as mock_del_docs,
    ):
        save_row("thread-1", "Title One")
        save_row("thread-2", "Title Two")
        result = delete_conversation("thread-1")
        mappings = load_thread_mapping()

    assert result is True
    mock_checkpointer.delete_thread.assert_called_once_with("thread-1")
    mock_del_docs.assert_called_once_with("thread-1")
    assert mappings == {"thread-2": "Title Two"}


def test_get_conn_reuses_cached_connection_and_closes_on_shutdown(tmp_path: Path) -> None:
    """Verify get_conn returns the same connection instance per path and close_all_conns resets it."""
    close_all_conns()
    try:
        with patch("src.infra.config.ROOT_DIR", tmp_path):
            conn1 = get_conn("db/test_mapping.db")
            conn2 = get_conn("db/test_mapping.db")
            assert conn1 is conn2

            close_all_conns()

            conn3 = get_conn("db/test_mapping.db")
            assert conn3 is not conn1
    finally:
        close_all_conns()


def test_save_file_rejects_oversized_upload(tmp_path: Path) -> None:
    """Verify save_file rejects uploads exceeding MAX_UPLOAD_BYTES."""
    oversized = UploadFile(filename="huge.pdf", file=io.BytesIO(b"x" * (MAX_UPLOAD_BYTES + 1)))

    with (
        patch("src.infra.database.ROOT_DIR", tmp_path),
        patch.dict("src.infra.database.PARAMS_CONFIGS", {"FILES": {"FILES_DIRNAME": "uploads"}}),
        pytest.raises(MyException),
    ):
        save_file(oversized, thread_id="thread-big")


def test_thread_ownership_and_tenant_isolation(tmp_path: Path) -> None:
    """Verify claim_thread_owner, verify_thread_owner, and user-scoped load_thread_mapping."""
    db_file = tmp_path / "mapping.db"

    def _connect(db_path: str) -> sqlite3.Connection:
        return sqlite3.connect(str(db_file), check_same_thread=False)

    with patch("src.infra.database.get_conn", side_effect=_connect):
        claim_thread_owner("t-user1", "user_1")
        claim_thread_owner("t-user2", "user_2")

        assert verify_thread_owner("t-user1", "user_1") is True
        assert verify_thread_owner("t-user1", "user_2") is False
        assert verify_thread_owner("t-missing", "user_1") is False

        with pytest.raises(PermissionError):
            claim_thread_owner("t-user1", "user_2")

        save_row("t-user1", "User 1 Title", user_id="user_2")
        assert verify_thread_owner("t-user1", "user_1") is True
        assert load_thread_mapping(user_id="user_1") == {"t-user1": "User 1 Title"}
        assert load_thread_mapping(user_id="user_2") == {"t-user2": ""}


def test_legacy_mappings_table_migration(tmp_path: Path) -> None:
    """Verify _ensure_mappings_table adds user_id column to legacy mappings tables."""
    db_file = tmp_path / "legacy.db"
    legacy_conn = sqlite3.connect(str(db_file), check_same_thread=False)
    legacy_conn.execute("CREATE TABLE mappings (thread_id TEXT PRIMARY KEY, thread_name TEXT)")
    legacy_conn.execute("INSERT INTO mappings (thread_id, thread_name) VALUES ('old-t', 'Old Chat')")
    legacy_conn.commit()
    legacy_conn.close()

    def _connect(db_path: str) -> sqlite3.Connection:
        return sqlite3.connect(str(db_file), check_same_thread=False)

    with patch("src.infra.database.get_conn", side_effect=_connect):
        assert verify_thread_owner("old-t", "default_user") is True
        assert load_thread_mapping(user_id="default_user") == {"old-t": "Old Chat"}
