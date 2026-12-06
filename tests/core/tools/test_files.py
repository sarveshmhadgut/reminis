from pathlib import Path

import pytest

from src.core.tools.files import file_search


def test_file_search_excludes_hidden_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify file_search reads normal workspace files and skips hidden/dot files."""
    (tmp_path / "notes.txt").write_text("hello world", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=123", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    found = file_search.invoke({"filename": "notes.txt"})
    assert found["status"] == "success"
    assert "hello world" in found["contents"]

    hidden = file_search.invoke({"filename": ".env"})
    assert hidden["status"] == "success"
    assert hidden["contents"] == "No matching files found."
